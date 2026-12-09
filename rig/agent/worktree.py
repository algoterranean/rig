"""A git worktree for a session (doc/ACP.md 29): making one, the record that
tells Rig's worktrees from the user's, what a worktree holds, and removing it.

Nothing here knows of a session or of the editor.  `rig/std/agent_worktree.py`
decides when a worktree is made and when it is removed, and this file runs
git and holds the parts that need no git: the names, the words for what a
worktree holds, and the lines of the list.

The record of a worktree is the file `rig.json` in git's own directory for
that worktree (`.git/worktrees/ID`).  Git deletes that directory with the
worktree, so a record cannot name a worktree that is gone, and a worktree
with no record is the user's own, which Rig never removes.

An engine that has a session in a worktree holds a lock on the file
`rig.lock` beside the record.  The system lets go of the lock when the
engine ends, however it ends, so an engine that was killed leaves no claim,
and no process is asked whether it is alive.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, cast

from rig import proc

try:
    import fcntl
except ImportError:  # no file locks on this system
    fcntl = None

RECORD = "rig.json"
LOCK = "rig.lock"  # beside the record: held by an engine that has a session in the worktree
NO_LOCK = -1  # what `lock` gives where nothing can be held
# Seconds that a refused lock is waited for: far longer than `locked` holds it.
# The wait is a plain sleep, and it is meant to be: the engine does nothing
# else for that time.  A caller takes the lock between a check and the act
# that the check allows, such as starting an agent or marking a worktree as
# being removed, and a wait that let other tasks run would part the two.  It
# happens once for each refused lock, which is when another process holds it.
PROBE = 0.02
FORMAT = 1
SUFFIX = ".worktrees"  # after the name of the repository's top directory
_TIMEOUT = 10.0
# A checkout writes every tracked file, which takes as long as the repository is large.
_ADD_TIMEOUT = 300.0
_ENV = {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}


class Failed(Exception):
    """Git could not do what was asked.  The text is what it said."""


@dataclass(frozen=True)
class Place:
    """Where the worktrees of a project go, and what a new one starts at."""

    project: Path  # the project's root
    top: Path  # the top directory of the tree that the project is in
    home: Path  # the directory that holds the worktrees: `TOP.worktrees` beside the repository
    head: str  # the commit that the project's tree had checked out when this was asked

    def path(self, name: str) -> Path:
        """The top directory of the worktree NAME."""
        return self.home / directory_name(name)

    def root(self, name: str) -> Path:
        """The directory of the worktree NAME that corresponds to the project's root."""
        return self.path(name) / self.project.relative_to(self.top)


@dataclass(frozen=True)
class Record:
    """What Rig keeps about a worktree that it made."""

    project: str  # the root of the project that it was made for
    path: str  # its top directory
    root: str  # the directory in it that corresponds to the project's root
    branch: str  # the branch that it was made with
    new_branch: bool  # whether Rig made that branch
    start: str  # the commit that it started at
    agent: str  # the name of the profile of its first session
    made: float  # when, in seconds since the epoch
    admin: str = ""  # git's directory for it, where this record is: not written

    @property
    def name(self) -> str:
        """The name of its directory."""
        return Path(self.path).name


@dataclass(frozen=True)
class State:
    """What a worktree holds now."""

    branch: str | None  # None when HEAD is detached
    head: str | None
    changed: int  # the files with changes that are not committed
    ahead: int  # the commits that the project's branch lacks
    upstream: str | None = None  # the branch that its branch follows
    unpushed: int = 0  # the commits that the upstream lacks
    loose: bool = False  # HEAD is detached at commits that no branch holds


# -- the pure parts ------------------------------------------------------------------------


def directory_name(name: str) -> str:
    """The name of the directory of the worktree whose branch is NAME."""
    return name.replace("/", "-")


def stem(agent: str) -> str:
    """The name of AGENT as the start of a branch's name.  An agent's name
    is any key of the user's table, and a branch's name may not hold a
    space, `~`, `^`, `:` and more, begin with `-` or `.`, or hold `..`.
    Letters, digits, `.`, `_` and `-` are kept, and `-` stands for a run of
    anything else.  `agent` for a name of which nothing is left."""
    kept = "".join(c if c.isalnum() or c in "._-" else "-" for c in agent)
    kept = re.sub(r"-{2,}", "-", re.sub(r"\.{2,}", ".", kept))
    return kept.strip("-.") or "agent"


def first_free(agent: str, taken: set[str]) -> str:
    """The default name of a worktree for AGENT: its name, as `stem` gives
    it, and the lowest number that is in TAKEN neither as a branch nor as a
    directory."""
    start = stem(agent)
    number = 1
    while f"{start}-{number}" in taken:
        number += 1
    return f"{start}-{number}"


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def work(state: State) -> str:
    """Where the work of a worktree is, for a line of the list."""
    said: list[str] = []
    if state.ahead:
        said.append(_count(state.ahead, "commit", "commits"))
        if state.upstream is not None:
            said.append("pushed" if not state.unpushed else f"{state.unpushed} not pushed")
    if state.loose:
        said.append("on no branch")
    if state.changed:
        said.append(_count(state.changed, "file", "files") + " not committed")
    return ", ".join(said) or "nothing of its own"


def kept_because(state: State, unsaved: int = 0) -> str | None:
    """Why Rig does not remove a worktree by itself: the work of its own
    that it holds.  None when it holds none.  UNSAVED is the number of
    buffers of its files with changes that are not saved."""
    if state.changed:
        has = "file has" if state.changed == 1 else "files have"
        return f"{state.changed} {has} changes that are not committed"
    if unsaved:
        has = "buffer has" if unsaved == 1 else "buffers have"
        return f"{unsaved} {has} changes that are not saved"
    if state.ahead:
        are = "commit is" if state.ahead == 1 else "commits are"
        return f"{state.ahead} {are} not in the project's branch"
    return None


def lost(state: State, unsaved: int = 0) -> str | None:
    """What removing a worktree would lose, for the question that is asked
    first.  None when nothing would be lost: commits on a branch are kept."""
    said: list[str] = []
    if state.changed:
        has = "file has" if state.changed == 1 else "files have"
        said.append(f"{state.changed} {has} changes that are not committed")
    if unsaved:
        has = "buffer has" if unsaved == 1 else "buffers have"
        said.append(f"{unsaved} {has} changes that are not saved")
    if state.loose:
        said.append("its commits are on no branch")
    return ", and ".join(said) or None


def label(record: Record, state: State | None) -> str:
    """What the list calls a worktree: its branch as it is now, and the
    name of its directory when the branch has another name."""
    if state is None:
        return record.name
    branch = state.branch or "(no branch)"
    return branch if directory_name(branch) == record.name else f"{branch} [{record.name}]"


def lines(rows: list[tuple[str, str, str, str]]) -> list[str]:
    """The lines of the list.  Each of ROWS has the worktree, its session,
    that session's state, and where its work is."""
    widths = [max((len(row[column]) for row in rows), default=0) for column in range(3)]
    return [
        "  " + "  ".join([*(f"{row[c]:<{widths[c]}}" for c in range(3)), row[3]]).rstrip()
        for row in rows
    ]


def parse_status(output: str) -> tuple[str | None, str | None, str | None, int, int]:
    """The branch, the commit, the upstream, the commits that the upstream
    lacks and the number of changed files, from what `git status
    --porcelain=v2 --branch` printed."""
    branch = head = upstream = None
    unpushed = changed = 0
    for line in output.splitlines():
        if line.startswith("# branch.head "):
            found = line.split(" ", 2)[2]
            branch = None if found == "(detached)" else found
        elif line.startswith("# branch.oid "):
            found = line.split(" ", 2)[2]
            head = None if found == "(initial)" else found
        elif line.startswith("# branch.upstream "):
            upstream = line.split(" ", 2)[2]
        elif line.startswith("# branch.ab "):
            with contextlib.suppress(IndexError, ValueError):
                unpushed = int(line.split()[2].lstrip("+"))
        elif line and not line.startswith("#"):
            changed += 1
    return branch, head, upstream, unpushed, changed


# -- the record ----------------------------------------------------------------------------


def _admin_of(path: Path) -> Path | None:
    """Git's directory for the worktree whose top is PATH, as the file
    `.git` there names it.  None if PATH is no linked worktree."""
    try:
        text = (path / ".git").read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return None  # a directory, as in the main tree, or nothing
    if not text.startswith("gitdir: "):
        return None
    admin = Path(text[len("gitdir: ") :].strip())
    return admin if admin.is_absolute() else (path / admin).resolve()


def _read(file: Path) -> Record | None:
    try:
        data: Any = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        table = cast(dict[str, Any], data)
        if table.get("format") != FORMAT:
            return None
        return Record(
            project=str(table["project"]),
            path=str(table["path"]),
            root=str(table["root"]),
            branch=str(table["branch"]),
            new_branch=bool(table["new_branch"]),
            start=str(table["start"]),
            agent=str(table["agent"]),
            made=float(table["made"]),
            admin=str(file.parent),
        )
    except OSError, ValueError, KeyError, TypeError:
        return None


def read(path: Path) -> Record | None:
    """The record of the worktree whose top directory is PATH.  None for a
    worktree that Rig did not make, and for a directory that is none."""
    admin = _admin_of(path)
    return _read(admin / RECORD) if admin is not None else None


def containing(directory: Path) -> Record | None:
    """The record of the worktree that DIRECTORY is in, if Rig made that
    worktree: a session may work in a directory of one."""
    for found in (directory, *directory.parents):
        if (found / ".git").exists():
            return read(found)  # the top of a tree: Rig's worktree, or not one
    return None


def write(record: Record) -> None:
    """Write RECORD in git's directory for its worktree."""
    data = {"format": FORMAT, **asdict(record)}
    del data["admin"]
    file = Path(record.admin) / RECORD
    tmp = file.with_name(f"{RECORD}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, file)


def _flock(record: Record, *, shared: bool, wait: float) -> int | None:
    """A descriptor that holds the lock of the worktree of RECORD, shared
    with other holders or not.  None when the lock is refused, also after
    WAIT seconds and a second try.  `NO_LOCK` where nothing can be held."""
    if fcntl is None:
        return NO_LOCK
    try:
        fd = os.open(Path(record.admin) / LOCK, os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return NO_LOCK
    how = (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB
    for last in (wait <= 0, True):
        try:
            fcntl.flock(fd, how)
        except BlockingIOError:
            if last:
                break
            time.sleep(wait)
        except OSError:
            # Not held by another: this file system has no locks, as some network
            # mounts have none.  Every worktree would else seem to be another engine's.
            os.close(fd)
            return NO_LOCK
        else:
            return fd
    os.close(fd)
    return None


def lock(record: Record, *, wait: float = 0.0) -> int | None:
    """Take the lock of the worktree of RECORD for this process, which then
    has a session in it.  The descriptor that holds the lock is returned,
    for `unlock`.  None when another process holds it.  `NO_LOCK` where
    nothing can be held: the system has no file locks, the file system of
    the repository has none, or the worktree has gone.

    With WAIT, a lock that is refused is asked for once more after that many
    seconds.  `PROBE` is the wait for a caller that has a right to the lock:
    another process that asks `locked` holds the lock for a moment, and that
    moment is not a session.

    The lock belongs to the descriptor and not to the process, so a second
    call in one process is refused like another's: the caller keeps count
    of what it holds."""
    return _flock(record, shared=False, wait=wait)


def unlock(fd: int) -> None:
    """Let go of a lock that `lock` gave."""
    if fd != NO_LOCK:
        with contextlib.suppress(OSError):
            os.close(fd)


def locked(record: Record) -> bool:
    """Whether a process holds the lock of the worktree of RECORD.  For a
    caller that does not hold it itself: its own lock would be counted.

    The question is asked with a shared lock, which the lock of a session
    refuses and which the question of another process does not: two
    processes that ask at once both get the true answer."""
    fd = _flock(record, shared=True, wait=0.0)
    if fd is None:
        return True
    unlock(fd)
    return False


# -- git -----------------------------------------------------------------------------------


async def _git(directory: Path, *args: str, timeout: float = _TIMEOUT) -> str:
    """What git prints for ARGS in DIRECTORY."""
    try:
        done = await proc.run(["git", "-C", str(directory), *args], env=_ENV, timeout=timeout)
    except (OSError, proc.ProcessError) as exc:
        raise Failed(str(exc)) from None
    if done.returncode != 0:
        said = [line for line in done.stderr.strip().splitlines() if line.strip()]
        first = next((line for line in said if line.startswith(("fatal: ", "error: "))), "")
        text = first.split(": ", 1)[1] if first else (said[-1] if said else "")
        raise Failed(text or f"git {args[0]} exited with status {done.returncode}")
    return done.stdout


async def _has(directory: Path, *args: str) -> bool:
    """Whether git answers ARGS with success."""
    try:
        await _git(directory, *args)
    except Failed:
        return False
    return True


async def head_of(directory: Path) -> str | None:
    """The commit that the tree of DIRECTORY has checked out, if any."""
    try:
        return (await _git(directory, "rev-parse", "--verify", "-q", "HEAD^{commit}")).strip()
    except Failed:
        return None


async def place(project: Path, directory: Path | None = None) -> Place:
    """Where the worktrees of the project in PROJECT go: `TOP.worktrees` in
    the directory that holds the repository.  With DIRECTORY they go in
    `TOP-MARK.worktrees` in that directory, where the mark stands for the
    repository's path.  `Failed` says why the project can have none."""
    project = project.resolve()
    try:
        found = (await _git(project, "rev-parse", "--show-toplevel")).strip()
    except Failed:
        raise Failed(f"{project.name} is not in a git repository") from None
    top = Path(found).resolve()
    if not project.is_relative_to(top):
        raise Failed(f"{project.name} is not inside {top}")
    head = await _start(project, top)
    if directory is None:
        return Place(project, top, top.parent / f"{top.name}{SUFFIX}", head)
    parent = directory.expanduser()
    if not parent.is_absolute():
        # Not made relative to the directory that the engine was started in,
        # which has nothing to do with the project.
        raise Failed(f"the directory for the worktrees, {directory}, is not an absolute path")
    # Beside a repository, its name is its own.  In a directory for the
    # worktrees of many, two repositories of one name would share a directory,
    # and each would find the other's names taken: the path tells them apart.
    mark = hashlib.sha256(str(top).encode()).hexdigest()[:8]
    return Place(project, top, parent.resolve() / f"{top.name}-{mark}{SUFFIX}", head)


async def _holds(top: Path, commit: str, inside: str) -> bool:
    """Whether COMMIT holds the directory INSIDE of the tree at TOP."""
    if inside == ".":
        return True
    try:
        return (await _git(top, "cat-file", "-t", f"{commit}:{inside}")).strip() == "tree"
    except Failed:
        return False


async def _start(project: Path, top: Path) -> str:
    """The commit that a new worktree for PROJECT, in the tree at TOP, starts
    at: the one that is checked out now.  `Failed` when there is none, and
    when a worktree of it would lack the directory that the session is to
    work in."""
    head = await head_of(top)
    if head is None:
        raise Failed(f"the repository of {project.name} has no commit yet")
    inside = project.relative_to(top).as_posix()
    if not await _holds(top, head, inside):
        raise Failed(f"the last commit does not hold {inside}, the directory of the project")
    return head


async def valid(directory: Path, name: str) -> bool:
    """Whether NAME can be the name of a branch.  Git takes `@{-1}` for the
    branch that was checked out before this one, and answers with the name
    of that branch.  Only a name that git gives back as it is, is a name."""
    if not name:
        return False
    try:
        said = await _git(directory, "check-ref-format", "--branch", name)
    except Failed:
        return False
    return said.rstrip("\n") == name


async def default_name(where: Place, agent: str) -> str:
    """The name that a new worktree for AGENT has unless the user gives one."""
    listed = await _git(where.top, "for-each-ref", "--format=%(refname:short)", "refs/heads")
    taken = {directory_name(line) for line in listed.splitlines()}
    with contextlib.suppress(OSError):
        taken |= {entry.name for entry in where.home.iterdir()}
    return first_free(agent, taken)


async def changed(directory: Path) -> int:
    """How many files of the tree of DIRECTORY have changes that are not committed."""
    try:
        said = await _git(directory, "status", "--porcelain=v2", "--untracked-files=all")
    except Failed:
        return 0
    return parse_status(said)[4]


async def add(
    where: Place, name: str, agent: str, *, locks: dict[str, int] | None = None
) -> Record:
    """Make the worktree NAME for a session of AGENT, and its record.  Its
    branch is made at the commit that the project's tree has checked out
    now, or is checked out if there is a branch of that name already.  The
    commit of WHERE is not used: the user may have committed since it was
    read, while a question was open.

    LOCKS is the caller's table of the locks that it holds, by the path of
    each worktree.  With it, the lock of the new worktree is taken and put
    there before the record is written.  A worktree with no record is one
    that no engine lists or removes, so there is no moment at which another
    engine sees this one and finds it free."""
    path = where.path(name)
    if not await valid(where.top, name):
        raise Failed(f"{name!r} is not a valid name for a branch")
    # The directory is made here, before git runs, and it must not be there:
    # of two sessions that ask for one name at once, by one engine or by two,
    # one makes it and the other is refused.  Git accepts a directory that is
    # empty.  What is at the path from here on is this worktree's.
    try:
        where.home.mkdir(parents=True, exist_ok=True)
        path.mkdir()
    except FileExistsError:
        raise Failed(f"{path} is there already") from None
    except OSError as exc:
        raise Failed(f"{path} cannot be made: {exc.strerror or exc}") from None
    ref = f"refs/heads/{name}"
    try:
        exists = await _has(where.top, "rev-parse", "--verify", "-q", ref)
        if not exists:
            where = replace(where, head=await _start(where.project, where.top))
        inside = where.project.relative_to(where.top).as_posix()
        if exists and not await _holds(where.top, ref, inside):
            raise Failed(f"the branch {name} does not hold {inside}, the directory of the project")
    except BaseException:
        await _undo(where, path, ref, branch=False)
        raise
    if exists:
        args = ["worktree", "add", str(path), name]
    else:
        args = ["worktree", "add", "-b", name, str(path), where.head]
    try:
        await _git(where.top, *args, timeout=_ADD_TIMEOUT)
        admin = _admin_of(path)
        if admin is None:
            raise Failed(f"git made no worktree at {path}")
        start = await head_of(path) or where.head
        record = Record(
            project=str(where.project),
            path=str(path),
            root=str(where.root(name)),
            branch=name,
            new_branch=not exists,
            start=start,
            agent=agent,
            made=time.time(),
            admin=str(admin),
        )
        if locks is not None:
            held = lock(record)
            if held is None:
                # Nothing asks about a worktree that has no record yet.
                raise Failed("another process holds the lock of the new worktree")
            locks[record.path] = held
        try:
            write(record)
        except OSError as exc:
            why = exc.strerror or str(exc)
            raise Failed(f"the record of the worktree could not be written: {why}") from None
    except BaseException:
        # Git refused, was killed at the time limit or with this task, or the
        # record could not be written.  A worktree with no record is one that
        # Rig never lists or removes, so what was made is taken away again.
        if locks is not None:
            held = locks.pop(str(path), None)
            if held is not None:
                unlock(held)
        await _undo(where, path, ref, branch=not exists)
        raise
    return record


async def _undo(where: Place, path: Path, ref: str, *, branch: bool) -> None:
    """Take away what a `git worktree add` at PATH left behind: the
    directory, git's entry for it, with BRANCH the branch REF that was made
    for it, and the directory for the worktrees if nothing else is in it.
    The caller made the directory at PATH itself, so all of it is this
    worktree's.  What cannot be taken away is left: the caller has its own
    failure to report."""
    with contextlib.suppress(Failed):
        await _git(where.top, "worktree", "remove", "--force", str(path), timeout=_ADD_TIMEOUT)
    with contextlib.suppress(Failed, OSError):
        if path.exists():
            # Git does not know a tree that it had not finished making.
            await asyncio.to_thread(shutil.rmtree, path, True)
        found = await _git(where.top, "rev-parse", "--path-format=absolute", "--git-common-dir")
        for entry in (Path(found.strip()) / "worktrees").glob("*/gitdir"):
            if Path(entry.read_text(encoding="utf-8").strip()) == path / ".git":
                shutil.rmtree(entry.parent, True)  # its entry, and no other worktree's
    if branch:
        with contextlib.suppress(Failed):
            # Only at the commit that it was made at: it holds nothing of its own.
            await _git(where.top, "update-ref", "-d", ref, where.head)
    with contextlib.suppress(OSError):
        where.home.rmdir()


async def records(directory: Path) -> list[Record]:
    """The worktrees that Rig made in the repository of DIRECTORY, oldest
    first.  A worktree of the user's own has no record and is not among them."""
    try:
        found = await _git(directory, "rev-parse", "--path-format=absolute", "--git-common-dir")
    except Failed:
        return []
    listed: list[Record] = []
    with contextlib.suppress(OSError):
        for file in (Path(found.strip()) / "worktrees").glob(f"*/{RECORD}"):
            record = _read(file)
            # A directory that was deleted by hand has its record until git prunes it.
            if record is not None and _admin_of(Path(record.path)) == file.parent:
                listed.append(record)
    return sorted(listed, key=lambda record: (record.made, record.path))


async def state(record: Record, base: str | None = None) -> State:
    """What the worktree of RECORD holds now.  BASE is the commit of the
    project's branch, and without it the commit that the worktree started at."""
    path = Path(record.path)
    said = await _git(path, "status", "--porcelain=v2", "--branch", "--untracked-files=all")
    branch, head, upstream, unpushed, files = parse_status(said)
    ahead = 0
    loose = False
    if head is not None:
        counted = await _git(path, "rev-list", "--count", f"{base or record.start}..{head}")
        ahead = int(counted.strip() or 0)
        if branch is None and ahead:
            holders = await _git(
                path, "for-each-ref", "--count=1", "--contains", head, "refs/heads", "refs/remotes"
            )
            loose = not holders.strip()
    return State(branch, head, files, ahead, upstream, unpushed, loose)


async def _checked_out(directory: Path, ref: str) -> bool:
    """Whether a tree of the repository of DIRECTORY has the branch REF
    checked out.  Yes when git cannot say."""
    try:
        listed = await _git(directory, "worktree", "list", "--porcelain")
    except Failed:
        return True
    return f"branch {ref}" in listed.splitlines()


async def remove(record: Record, *, force: bool = False) -> bool:
    """Remove the worktree of RECORD.  Without FORCE, git refuses one that
    has changed or untracked files.  The branch that Rig made for it is
    deleted when another branch holds every commit of it and no tree has it
    checked out, so that no commit is left on no branch: whether it was
    deleted is returned."""
    path, admin = Path(record.path), Path(record.admin)
    common = admin.parent.parent  # `.git/worktrees/ID` is in `.git`
    args = ["worktree", "remove", *(["--force"] if force else []), str(path)]
    await _git(common, *args, timeout=_ADD_TIMEOUT)
    deleted = False
    ref = f"refs/heads/{record.branch}"
    if record.new_branch:
        with contextlib.suppress(Failed):
            tip = (await _git(common, "rev-parse", "--verify", "-q", ref)).strip()
            # A commit that a tree is at is not a branch: the project's tree
            # may be detached at this tip, and the commits must stay on a branch.
            holders = await _git(
                common, "for-each-ref", "--contains", tip, "--format=%(refname)", "refs/heads"
            )
            merged = tip and any(holder != ref for holder in holders.splitlines())
            # `update-ref` does not refuse a branch that a tree is on, as `git
            # branch -d` does: the project's tree may have checked it out.
            if merged and not await _checked_out(common, ref):
                # With the commit that was checked: a branch that moved meanwhile stays.
                await _git(common, "update-ref", "-d", ref, tip)
                deleted = True
    with contextlib.suppress(OSError):
        path.parent.rmdir()  # `TOP.worktrees`, when this was the last one in it
    return deleted
