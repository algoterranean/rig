"""Standard commands: git's branches, remotes and stashes (WORKSPACE 5.5.1).

A name that is given to git here is never one that git could take for an
option.  A branch's name is checked first, a remote is one of those that the
repository has, and a stash is `stash@{n}`.
"""

from __future__ import annotations

from typing import Any

from rig import git, pulls
from rig.commands import command
from rig.completion import Candidate, FunctionCompleter, rank
from rig.editor import ed
from rig.errors import RigError
from rig.live import run as live
from rig.proc import Process
from rig.std import git as base
from rig.std.shell import ProcessMode

OUTPUT = "*git*"  # where fetching, pulling and pushing write what git says


async def _yes(question: str) -> bool:
    answer = await ed.minibuffer.read(f"{question} (y or n) ", keys="yn")
    return answer.strip().lower() in ("y", "yes")


# -- branches ------------------------------------------------------------------------


async def _branches(repository: git.Repository) -> tuple[list[str], list[str]]:
    """The local branches and the remote ones (`origin/main`), each in git's order."""
    listed = await base.run_git(
        repository, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes"
    )
    local: list[str] = []
    remote: list[str] = []
    for name in listed.splitlines():
        if name.startswith("refs/heads/"):
            local.append(name.removeprefix("refs/heads/"))
        elif name.startswith("refs/remotes/") and not name.endswith("/HEAD"):
            remote.append(name.removeprefix("refs/remotes/"))
    return local, remote


async def _remotes(repository: git.Repository) -> list[str]:
    return (await base.run_git(repository, "remote")).split()


async def _setting(repository: git.Repository, name: str) -> str | None:
    """What git's configuration has for NAME, or None if it has nothing."""
    try:
        done = await git.git(repository.top, "config", "--get", name)
    except Exception as error:
        raise RigError(f"git could not be run: {error}") from None
    return done.stdout.strip() if done.returncode == 0 else None


async def _checked(repository: git.Repository, name: str) -> str:
    """NAME, if it can be a branch's name.  One that starts with `-` cannot:
    git would take it for an option."""
    name = name.strip()
    if not name:
        raise RigError("No branch was named")
    try:
        done = await git.git(repository.top, "check-ref-format", f"refs/heads/{name}")
    except Exception as error:
        raise RigError(f"git could not be run: {error}") from None
    if name.startswith("-") or name == "HEAD" or done.returncode != 0:
        raise RigError(f"Not a name a branch can have: {name}")
    return name


def _completer(candidates: list[Candidate]) -> FunctionCompleter:
    def offer(text: str) -> list[Candidate]:
        return rank(candidates, text) if text else candidates

    return FunctionCompleter(offer)


@command(name="git.switch_branch")
async def switch_branch(name: str = "") -> None:
    """Switch to another branch: a local one, or a remote one such as
    `origin/topic`, which gets a local branch that follows it if it has none.
    Git refuses when a file's changes would be overwritten."""
    repository = await base.repository_for()
    local, remote = await _branches(repository)
    if not name:
        offered = [
            Candidate(branch, "current" if branch == repository.branch else "") for branch in local
        ] + [Candidate(branch, "remote") for branch in remote]
        name = await ed.minibuffer.read(
            "Switch to branch: ",
            completer=_completer(offered),
            history="git-branches",
            submit_selects=True,
        )
    name = await _checked(repository, name)
    if name in local:
        target, args = name, ["switch", name]
    elif name in remote:
        # `origin/topic`: the local branch of that name, made to follow it if need be.
        remotes = sorted(await _remotes(repository), key=len, reverse=True)
        of = next((r for r in remotes if name.startswith(r + "/")), name.split("/", 1)[0])
        target = name[len(of) + 1 :]
        args = ["switch", target] if target in local else ["switch", "--track", name]
    else:
        raise RigError(f"There is no branch called {name}")
    if target == repository.branch:
        ed.message(f"Already on {target}")
        return
    try:
        await base.run_git(repository, *args, explain=True)
    finally:
        base.changed()  # the buffers of files that are different now are read again
    ed.message(f"Switched to {target}")


@command(name="git.create_branch")
async def create_branch(name: str = "", start: str = "") -> None:
    """Make a branch and switch to it.  It starts at the commit that is
    checked out, or at START: a branch, or a commit's hash."""
    repository = await base.repository_for()
    if not name:
        name = await ed.minibuffer.read("Create branch: ", history="git-branches")
    name = await _checked(repository, name)
    local, remote = await _branches(repository)
    if name in local:
        raise RigError(f"There is a branch called {name} already")
    args = ["switch", "-c", name]
    if start:
        start = start.strip()
        if start not in local and start not in remote and not base.COMMIT.fullmatch(start):
            raise RigError(f"Not a branch, nor a commit's hash: {start}")
        args.append(start)
    try:
        await base.run_git(repository, *args, explain=True)
    finally:
        base.changed()
    ed.message(f"Created {name} and switched to it")


@command(name="git.delete_branch")
async def delete_branch(name: str = "") -> None:
    """Delete a local branch.  One with commits that the branch checked out
    does not have is deleted only after asking."""
    repository = await base.repository_for()
    local, _ = await _branches(repository)
    if not name:
        offered = [Candidate(branch) for branch in local if branch != repository.branch]
        name = await ed.minibuffer.read(
            "Delete branch: ",
            completer=_completer(offered),
            history="git-branches",
            submit_selects=True,
        )
    name = await _checked(repository, name)
    if name not in local:
        raise RigError(f"There is no local branch called {name}")
    if name == repository.branch:
        raise RigError(f"{name} is the branch that is checked out")
    try:
        merged = await git.git(
            repository.top, "merge-base", "--is-ancestor", f"refs/heads/{name}", "HEAD"
        )
    except Exception as error:
        raise RigError(f"git could not be run: {error}") from None
    if merged.returncode != 0:
        where = repository.branch or "the commit that is checked out"
        question = f"{name} has commits that {where} does not have. Delete it anyway?"
        if not await _yes(question):
            ed.message("Nothing was deleted")
            return
    await base.run_git(repository, "branch", "-D", name, explain=True)
    base.changed()
    ed.message(f"Deleted the branch {name}")


# -- remotes ---------------------------------------------------------------------------


def _start(repository: git.Repository, what: str, args: list[str]) -> None:
    """Run `git ARGS` as a task.  What git writes goes to the buffer `*git*`,
    which is shown in the bottom panel if git fails."""
    existing = ed.buffers.get(OUTPUT)
    previous: Any = existing.locals.get("process") if existing is not None else None
    if isinstance(previous, Process) and previous.running:
        raise RigError(f"git is still running: see {OUTPUT}")
    buffer = live.special_buffer(OUTPUT, ProcessMode)
    buffer.insert(0, f"$ git {' '.join(args)}\n")
    live.finish_special(buffer)

    def finished(process: Process) -> None:
        base.changed()  # what is ahead and behind, and the files after a pull
        status = process.returncode
        if process.error is not None:
            ed.message(f"git could not be run: {process.error}", kind="error")
        elif status == 0:
            ed.message(f"git {what}: done")
            if what == "push":
                pulls.schedule(ed, now=True)  # a pull request may have changed
        else:
            ed.message(f"git {what} failed: see {OUTPUT}", kind="error")
            ed.show(buffer, "output")

    process = git.start(ed, repository.top, *args, buffer=buffer, on_exit=finished)
    buffer.locals["process"] = process
    # Named for what it does, where the status bar lists the tasks.
    for info in reversed(ed.tasks):
        if info.name == "process git":
            info.name = f"git {what}"
            break
    ed.message(f"git {what}…")
    ed.update_frames()


@command(name="git.output")
def output() -> None:
    """Show what git wrote when it last fetched, pulled or pushed."""
    buffer = ed.buffers.get(OUTPUT)
    if buffer is None:
        raise RigError("git has not been run for a remote yet")
    ed.show(buffer, "output")


@command(name="git.fetch")
async def fetch(remote: str = "") -> None:
    """Fetch from a remote: the one that the branch follows, or REMOTE."""
    repository = await base.repository_for()
    remotes = await _remotes(repository)
    if not remotes:
        raise RigError("The repository has no remote")
    if remote and remote not in remotes:
        raise RigError(f"The repository has no remote called {remote}")
    _start(repository, "fetch", ["fetch", remote] if remote else ["fetch"])


@command(name="git.pull")
async def pull() -> None:
    """Pull from the branch that the current branch follows."""
    repository = await base.repository_for()
    if repository.upstream is None:
        raise RigError(f"{repository.branch or 'HEAD'} follows no branch to pull from")
    _start(repository, "pull", ["pull"])


@command(name="git.push")
async def push() -> None:
    """Push the current branch to the branch that it follows.  When it
    follows none, offer to push it to a remote and to follow the branch made
    there."""
    repository = await base.repository_for()
    branch = repository.branch
    if branch is None:
        raise RigError("No branch is checked out, so there is none to push")
    if repository.upstream is not None:
        _start(repository, "push", ["push"])
        return
    remotes = await _remotes(repository)
    if not remotes:
        raise RigError("The repository has no remote to push to")
    if len(remotes) == 1:
        remote = remotes[0]
        question = f"{branch} follows no branch. Push it to {remote} and follow it there?"
        if not await _yes(question):
            ed.message("Nothing was pushed")
            return
    else:
        remote = await ed.minibuffer.read(
            f"{branch} follows no branch. Push it to which remote: ",
            completer=_completer([Candidate(name) for name in remotes]),
            submit_selects=True,
        )
        remote = remote.strip()
        if remote not in remotes:
            raise RigError(f"The repository has no remote called {remote}")
    refspec = f"refs/heads/{branch}:refs/heads/{branch}"
    _start(repository, "push", ["push", "--set-upstream", remote, refspec])


@command(name="git.push_force")
async def push_force() -> None:
    """Push the current branch over the branch that it follows, after asking.
    Git refuses if that branch has commits that were never fetched
    (`--force-with-lease`)."""
    repository = await base.repository_for()
    branch = repository.branch
    if branch is None:
        raise RigError("No branch is checked out, so there is none to push")
    if repository.upstream is None:
        raise RigError(f"{branch} follows no branch: git.push sets one")
    question = (
        f"Force push {branch} over {repository.upstream}? "
        "The commits that are only there are thrown away."
    )
    # The remote and the branch that were asked about, and no other: with
    # nothing named, git's configuration can have it push more branches.
    remote = (await _setting(repository, f"branch.{branch}.remote")) or ""
    theirs = (await _setting(repository, f"branch.{branch}.merge")) or ""
    if remote not in await _remotes(repository) or not theirs.startswith("refs/heads/"):
        raise RigError(f"{repository.upstream} is not a branch of a remote")
    if not await _yes(question):
        ed.message("Nothing was pushed")
        return
    refspec = f"refs/heads/{branch}:{theirs}"
    _start(repository, "push", ["push", "--force-with-lease", remote, refspec])


# -- stashes ---------------------------------------------------------------------------


def _stash(given: str) -> str:
    stash = given.strip() or "stash@{0}"
    if not base.STASH.fullmatch(stash):
        raise RigError(f"Not a stash: {stash}")
    return stash


async def _stashing(repository: git.Repository, *args: str) -> None:
    """Run `git stash ARGS`, which changes files: the buffers are read again."""
    try:
        await base.run_git(repository, "stash", *args, explain=True)
    finally:
        base.changed()


@command(name="git.stash")
async def stash(message: str | None = None) -> None:
    """Put the changes to tracked files away in a stash, and take them out
    of the files.  The message is asked for, and may be left empty."""
    repository = await base.repository_for()
    if not repository.staged and not repository.changes:
        raise RigError("There are no changes to stash")
    said: str = (
        await ed.minibuffer.read("Stash message (may be empty): ", history="stashes")
        if message is None
        else message
    ).strip()
    await _stashing(repository, "push", "-q", *(["-m", said] if said else []))
    ed.message(f"Stashed: {said}" if said else "Stashed the changes")


@command(name="git.stash_apply")
async def stash_apply(stash: str = "") -> None:
    """Put a stash's changes back into the files and keep the stash: the
    newest stash, or STASH (`stash@{1}`)."""
    repository = await base.repository_for()
    which = _stash(stash)
    await _stashing(repository, "apply", "-q", which)
    ed.message(f"Applied {which}")


@command(name="git.stash_pop")
async def stash_pop(stash: str = "") -> None:
    """Put a stash's changes back into the files and drop the stash: the
    newest stash, or STASH (`stash@{1}`)."""
    repository = await base.repository_for()
    which = _stash(stash)
    await _stashing(repository, "pop", "-q", which)
    ed.message(f"Popped {which}")


@command(name="git.stash_drop")
async def stash_drop(stash: str = "") -> None:
    """Throw a stash away, after asking: the newest stash, or STASH (`stash@{1}`)."""
    repository = await base.repository_for()
    which = _stash(stash)
    if not await _yes(f"Drop {which}? Its changes cannot be got back."):
        ed.message("Nothing was dropped")
        return
    await _stashing(repository, "drop", "-q", which)
    ed.message(f"Dropped {which}")
