"""The working tree, recorded in git (doc/ACP.md 27.1).

A snapshot is a commit that holds the tracked files as they are on disk and
the untracked files that git does not ignore.  A reference under
`refs/rig/agent/` keeps it from being collected.  Git is run with an index
file of its own, so the user's index, `HEAD`, branches and stashes are as
they were: only the object store and that reference change.

Everything here is about a repository's top directory and knows nothing of
sessions or buffers.  `rig/agent/review.py` holds what a session keeps.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import shutil
import stat
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from rig import proc

REFS = "refs/rig/agent"
# An untracked file that is larger than this is left out of a snapshot: a
# snapshot must not copy a data file of gigabytes into the object store.
MAX_UNTRACKED = 10 * 1024 * 1024
KEEP_DAYS = 7  # a reference that nobody removed is removed after this long
_TIMEOUT = 30.0  # of one run of git: whoever waits for a snapshot has a shorter limit
# Git must not wait for a prompt, and a path that is given to it is that
# file and no other: `*.txt` is a name, not a pattern.
_ENV = {"GIT_TERMINAL_PROMPT": "0", "GIT_LITERAL_PATHSPECS": "1"}
# A commit needs an author, and a repository may have none configured.
_WHO = {
    "GIT_AUTHOR_NAME": "Rig",
    "GIT_AUTHOR_EMAIL": "rig@localhost",
    "GIT_COMMITTER_NAME": "Rig",
    "GIT_COMMITTER_EMAIL": "rig@localhost",
}

LINK = "120000"  # the mode of a symbolic link in a tree
SUBMODULE = "160000"  # of a submodule: a commit of another repository
EXECUTABLE = "100755"


class Failed(Exception):
    """Git could not do what a snapshot needs.  The text says why."""


@dataclass(frozen=True)
class Tree:
    """The working tree as a tree object.  SKIPPED are the untracked files
    that were left out because of their size, as paths from the top."""

    oid: str
    skipped: tuple[str, ...] = ()


@dataclass(frozen=True)
class Snapshot:
    """A commit that records the working tree of TOP, and the reference
    that keeps it."""

    top: Path
    ref: str
    commit: str
    tree: str
    skipped: tuple[str, ...]
    made: float  # seconds since the epoch


@dataclass(frozen=True)
class Change:
    """One file that differs between two trees.  PATH is from the top of
    the repository.  STATUS is git's letter: `A` for a file that only the
    newer tree has, `D` for one that only the older has, and `M` or `T`
    for one that both have.  ADDED and REMOVED count lines, and are None
    for a file that is not text."""

    path: str
    status: str
    added: int | None = None
    removed: int | None = None
    old_mode: str = "000000"
    new_mode: str = "000000"
    old: str = ""
    new: str = ""

    @property
    def submodule(self) -> bool:
        return SUBMODULE in (self.old_mode, self.new_mode)

    @property
    def binary(self) -> bool:
        return self.added is None and not self.submodule


async def _git(
    directory: Path,
    *args: str,
    index: Path | None = None,
    input: str | None = None,  # noqa: A002
    env: dict[str, str] | None = None,
) -> str:
    """What git prints for ARGS in DIRECTORY.  With INDEX, that file is the
    index and the user's is not touched.  Bytes that are not UTF-8 are kept,
    so that `exact` gives them back."""
    environment = {**_ENV, **(env or {})}
    if index is not None:
        environment["GIT_INDEX_FILE"] = str(index)
    try:
        done = await proc.run(
            ["git", "-C", str(directory), *args],
            input=input,
            env=environment,
            timeout=_TIMEOUT,
            errors="surrogateescape",
        )
    except (OSError, proc.ProcessError) as exc:
        raise Failed(str(exc)) from None
    if done.returncode != 0:
        lines = done.stderr.strip().splitlines()
        # The first error names the file: the last line is often "updating files failed".
        said = next((line for line in lines if line.startswith("error: ")), "")
        said = said.removeprefix("error: ") or (lines[-1] if lines else "")
        raise Failed(said or f"git {args[0]} exited with status {done.returncode}")
    return done.stdout


def exact(text: str) -> bytes:
    """The bytes that git printed, of which `_git` gave TEXT."""
    return text.encode("utf-8", errors="surrogateescape")


async def top_of(directory: Path) -> Path | None:
    """The top directory of the repository that DIRECTORY is in.  None if
    it is in none, or there is no git to ask."""
    try:
        found = (await _git(directory, "rev-parse", "--show-toplevel")).strip()
    except Failed:
        return None
    return Path(found) if found else None


def _small(top: Path, names: list[str]) -> tuple[list[str], list[str]]:
    """NAMES in two lists: the files to record, and those that are left out
    because of their size."""
    keep: list[str] = []
    skipped: list[str] = []
    for name in names:
        try:
            large = os.lstat(top / name).st_size > MAX_UNTRACKED
        except OSError:
            continue  # it has gone since it was listed
        (skipped if large else keep).append(name)
    return keep, skipped


async def tree(top: Path) -> Tree:
    """Write the working tree of TOP as a tree object: the tracked files as
    they are on disk, and the untracked files that are not ignored."""
    loop = asyncio.get_running_loop()
    scratch = Path(await loop.run_in_executor(None, tempfile.mkdtemp, "", "rig-snapshot-"))
    try:
        index = scratch / "index"
        # A copy of the user's index knows the size and the time of every
        # file, so git reads only the files that changed since.
        theirs = top / (await _git(top, "rev-parse", "--git-path", "index")).strip()
        with contextlib.suppress(FileNotFoundError):
            await loop.run_in_executor(None, shutil.copyfile, theirs, index)
        await _git(top, "add", "--update", index=index)
        listed = await _git(top, "ls-files", "--others", "--exclude-standard", "-z", index=index)
        # A name that ends in `/` is a repository of its own that is no
        # submodule.  It is left out: it has its own history.
        names = [name for name in listed.split("\0") if name and not name.endswith("/")]
        keep, skipped = await loop.run_in_executor(None, _small, top, names)
        if keep:
            # `update-index` and not `add`: a file that has gone since it was
            # listed is then no error.
            await _git(
                top, "update-index", "--add", "--remove", "-z", "--stdin",
                index=index, input="".join(f"{name}\0" for name in keep),
            )  # fmt: skip
        oid = (await _git(top, "write-tree", index=index)).strip()
    finally:
        await loop.run_in_executor(None, shutil.rmtree, scratch, True)
    return Tree(oid, tuple(skipped))


async def record(top: Path, ref: str, message: str) -> Snapshot:
    """Record the working tree of TOP as a commit that REF points to."""
    found = await tree(top)
    args = ["commit-tree", "--no-gpg-sign", found.oid, "-m", message]
    with contextlib.suppress(Failed):  # a repository with no commit has no `HEAD`
        head = (await _git(top, "rev-parse", "--quiet", "--verify", "HEAD^{commit}")).strip()
        if head:
            args += ["-p", head]
    commit = (await _git(top, *args, env=_WHO)).strip()
    await _git(top, "update-ref", ref, commit)
    return Snapshot(top, ref, commit, found.oid, found.skipped, time.time())


def parse_changes(output: str) -> list[Change]:
    """What `git diff-tree -r -z --raw --numstat --no-renames` printed, as
    changes in the order of their paths."""
    fields = output.split("\0")
    raw: dict[str, tuple[str, str, str, str, str]] = {}
    counts: dict[str, tuple[int | None, int | None]] = {}
    at = 0
    while at < len(fields):
        field = fields[at]
        at += 1
        if field.startswith(":") and at < len(fields):
            parts = field[1:].split(" ")
            if len(parts) == 5:
                raw[fields[at]] = (parts[0], parts[1], parts[2], parts[3], parts[4][:1])
            at += 1
        elif field.count("\t") >= 2:
            added, removed, path = field.split("\t", 2)
            counts[path] = (
                int(added) if added.isdigit() else None,
                int(removed) if removed.isdigit() else None,
            )
    found: list[Change] = []
    for path, (old_mode, new_mode, old, new, status) in raw.items():
        added, removed = counts.get(path, (None, None))
        found.append(Change(path, status, added, removed, old_mode, new_mode, old, new))
    return found


async def changes(top: Path, old: str, new: str) -> list[Change]:
    """The files that differ between the trees or commits OLD and NEW."""
    output = await _git(
        top, "diff-tree", "-r", "-z", "--raw", "--numstat", "--no-renames", "--no-ext-diff",
        "--no-textconv", old, new,
    )  # fmt: skip
    return parse_changes(output)


async def blob(top: Path, commit: str, change: Change) -> bytes:
    """What the file of CHANGE held in COMMIT, which is the older side, as
    a checkout would write it: with the line endings and the filters that
    the repository gives the path.  For a symbolic link it is the target."""
    if change.old_mode == LINK:
        return exact(await _git(top, "cat-file", "blob", change.old))
    return exact(await _git(top, "cat-file", "--filters", f"{commit}:{change.path}"))


async def refs(top: Path, prefix: str = REFS) -> list[tuple[str, float]]:
    """The references under PREFIX, each with the time of its commit."""
    output = await _git(
        top, "for-each-ref", "--format=%(refname) %(committerdate:unix)", f"{prefix}/"
    )
    found: list[tuple[str, float]] = []
    for line in output.splitlines():
        name, _, when = line.rpartition(" ")
        if name and when.isdigit():
            found.append((name, float(when)))
    return found


async def remove(top: Path, names: list[str]) -> None:
    """Remove the references NAMES.  Git collects their commits later."""
    if names:
        await _git(top, "update-ref", "--stdin", input="".join(f"delete {n}\n" for n in names))


async def forget(top: Path, prefix: str) -> int:
    """Remove every reference under PREFIX.  Returns how many there were."""
    names = [name for name, _ in await refs(top, prefix)]
    await remove(top, names)
    return len(names)


async def sweep(top: Path, *, keep: str = "", now: float | None = None) -> int:
    """Remove the references of sessions that are gone: those under
    `refs/rig/agent/` whose commit is older than `KEEP_DAYS`, except the
    ones under KEEP.  Returns how many were removed."""
    limit = (time.time() if now is None else now) - KEEP_DAYS * 86400
    old = [
        name
        for name, when in await refs(top)
        if when < limit and not (keep and name.startswith(f"{keep}/"))
    ]
    await remove(top, old)
    return len(old)


# -- writing a file as a snapshot has it ---------------------------------------------------


def check_inside(top: Path, path: str) -> None:
    """Raise `Failed` if a directory on the way from TOP to the file PATH
    is a symbolic link.  The file is then not in the repository: writing or
    deleting it would change a file somewhere else, which no snapshot
    holds.  An agent can make such a link in place of a directory."""
    at = top
    for part in Path(path).parts[:-1]:
        at = at / part
        if at.is_symlink():
            where = at.relative_to(top).as_posix()
            raise Failed(f"{where} is a symbolic link now, so the file is outside the repository")


def write_file(target: Path, data: bytes, mode: str) -> None:
    """Make TARGET hold DATA, with what MODE of a tree says of it: a
    symbolic link, or a file that can or cannot be run.  The file is
    written beside TARGET and renamed over it, so that no program reads a
    half of it.  This reads and writes the disk: run it in a worker."""
    target.parent.mkdir(parents=True, exist_ok=True)
    # A name that nothing has: a file of the user's is never written over.
    # Both ways of making it fail if the name is taken.  The name is short
    # and has no part of the target's, which may be as long as a name may be.
    written = target.with_name(f".rig-restore-{secrets.token_hex(8)}")
    made = False
    try:
        if mode == LINK:
            os.symlink(os.fsdecode(data), written)
            made = True
        else:
            wanted = 0o777 if mode == EXECUTABLE else 0o666
            # Made with `os.open`, so that the mode is what the user's mask allows.
            fd = os.open(written, os.O_WRONLY | os.O_CREAT | os.O_EXCL, wanted)
            made = True
            with os.fdopen(fd, "wb") as file:
                file.write(data)
            with contextlib.suppress(OSError):
                was = os.lstat(target)
                if stat.S_ISREG(was.st_mode):
                    # A file that is there keeps who may read and write it.
                    kept = stat.S_IMODE(was.st_mode) & ~0o111
                    if mode == EXECUTABLE:
                        kept |= (kept & 0o444) >> 2
                    os.chmod(written, kept)
        os.replace(written, target)
    except BaseException:
        if made:
            with contextlib.suppress(OSError):
                os.unlink(written)
        raise


def remove_file(target: Path) -> bool:
    """Delete TARGET, which a snapshot does not hold.  False if it was not
    there.  A directory is left alone."""
    try:
        os.unlink(target)
    except FileNotFoundError:
        return False
    return True
