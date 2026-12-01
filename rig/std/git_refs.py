"""Standard commands: git's branches, remotes and stashes (WORKSPACE 5.5.1).

A name that is given to git here is never one that git could take for an
option.  A branch's name is checked first, a remote is one of those that the
repository has, and a stash is `stash@{n}`.
"""

from __future__ import annotations

from rig import git
from rig.commands import command
from rig.completion import Candidate, FunctionCompleter, rank
from rig.editor import ed
from rig.errors import RigError
from rig.std import git as base


async def _yes(question: str) -> bool:
    answer = await ed.minibuffer.read(f"{question} (y or n) ")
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
