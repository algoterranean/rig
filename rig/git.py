"""What git says about the files of a directory (WORKSPACE 5.4, 5.5).

Git is run for this, unlike the branch name in `rig.vcs`, which is read
from a file because it is asked for on every update.  Nothing here is asked
for that often: a listing is read when the file tree is.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig import proc

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.text.buffer import Buffer

# The states a file can be in, the most pressing first: a directory takes the
# most pressing state of anything inside it.
STATES = ("conflicted", "modified", "staged", "untracked")
# The sections of the git panel, in the order it shows them (WORKSPACE 5.5).
SECTIONS = (
    "header", "conflicted", "untracked", "changes", "staged",
    "stashes", "unpulled", "unpushed", "recent",
)  # fmt: skip
_TIMEOUT = 10.0
# Looking must not write to the repository, nor wait for a prompt.
# A path given to git is that file and no other: `*.txt` is a name, not a pattern.
_ENV = {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "GIT_LITERAL_PATHSPECS": "1"}


# What the letters of git's two-letter state mean.
_LETTERS = {
    "M": "modified", "T": "modified", "A": "added", "D": "deleted", "R": "renamed", "C": "copied",
}  # fmt: skip


@dataclass
class Commit:
    """A commit as a line of a log: its abbreviated hash, its subject, and
    the refs that are at it, each a name and a kind (WORKSPACE 6)."""

    hash: str
    subject: str
    refs: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    def describe(self) -> dict[str, Any]:
        refs = [{"name": name, "kind": kind} for name, kind in self.refs]
        return {"hash": self.hash, "subject": self.subject, "refs": refs}


@dataclass
class Repository:
    """A repository as `git status` describes it.  Paths are relative to its
    top, with `/` between their parts.  A file changed both in the index and
    since is in `staged` and in `changes`."""

    top: Path
    branch: str | None = None  # None when HEAD is detached
    head: str | None = None  # the commit HEAD is at; None before the first
    upstream: str | None = None
    ahead: int = 0
    behind: int = 0
    staged: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    changes: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    untracked: list[str] = field(default_factory=list[str])
    conflicted: list[str] = field(default_factory=list[str])
    # For a staged rename or copy: the name it has now -> the name it had.
    renamed: dict[str, str] = field(default_factory=dict[str, str])
    # What `details` adds, for the git panel (WORKSPACE 5.5).  Commits are
    # newest first; `detailed` is how many recent ones were asked for.
    head_subject: str | None = None
    upstream_subject: str | None = None
    recent: list[Commit] = field(default_factory=list[Commit])
    unpulled: list[Commit] = field(default_factory=list[Commit])
    unpushed: list[Commit] = field(default_factory=list[Commit])
    stashes: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    detailed: int | None = None
    # The hunks of the files that are unfolded in the git panel, by the
    # section ("changes" or "staged") and the path, as `unfold` found them.
    hunks: dict[tuple[str, str], list[Hunk]] = field(
        default_factory=dict[tuple[str, str], list["Hunk"]]
    )

    def describe(self, limit: int = 2000) -> dict[str, Any]:
        """What a frontend is told (WORKSPACE 6).  A list longer than LIMIT is cut short."""

        def rows(found: list[tuple[str, str]], section: str = "") -> list[dict[str, Any]]:
            out: list[dict[str, Any]] = []
            for path, state in found[:limit]:
                row: dict[str, Any] = {"path": path, "state": state}
                hunks = self.hunks.get((section, path))
                if hunks is not None:
                    row["hunks"] = [hunk.describe() for hunk in hunks[:MAX_HUNKS]]
                out.append(row)
            return out

        return {
            "top": str(self.top),
            "branch": self.branch,
            "head": self.head,
            "upstream": self.upstream,
            "ahead": self.ahead,
            "behind": self.behind,
            "staged": rows(self.staged, "staged"),
            "changes": rows(self.changes, "changes"),
            "untracked": rows([(path, "untracked") for path in self.untracked]),
            "conflicted": rows([(path, "conflicted") for path in self.conflicted]),
            "head_subject": self.head_subject,
            "upstream_subject": self.upstream_subject,
            "recent": [commit.describe() for commit in self.recent],
            "unpulled": [commit.describe() for commit in self.unpulled],
            "unpushed": [commit.describe() for commit in self.unpushed],
            "stashes": [{"ref": ref, "subject": subject} for ref, subject in self.stashes],
        }


@dataclass
class Status:
    """The state of what has changed under a directory.  Paths are relative
    to it, with `/` between their parts; a directory ends in `/`."""

    states: dict[str, str] = field(default_factory=dict[str, str])
    ignored: set[str] = field(default_factory=set[str])
    # The directory itself, or one above it, is new to git or ignored by it:
    # then so is everything in it, and git lists nothing inside.
    all_untracked: bool = False
    all_ignored: bool = False
    # The repository as a whole, for the git panel (WORKSPACE 5.5).
    repository: Repository | None = None

    def _under(self, path: str, names: set[str] | dict[str, str]) -> str | None:
        """The entry of NAMES that is PATH or a directory above it."""
        parts = path.rstrip("/").split("/")
        for count in range(1, len(parts) + 1):
            above = "/".join(parts[:count])
            if count == len(parts) and above in names:
                return above
            if above + "/" in names:
                return above + "/"
        return None

    def is_ignored(self, path: str) -> bool:
        return self.all_ignored or self._under(path, self.ignored) is not None

    def of(self, path: str, directory: bool = False) -> str | None:
        """The state of the file PATH, or of the most pressing thing in the
        directory PATH; None when nothing there has changed."""
        if self.all_untracked:
            return "untracked"
        found = self._under(path, self.states)
        if found is not None:
            return self.states[found]  # itself, or a directory above that is all new
        if not directory:
            return None
        prefix = path.rstrip("/") + "/"
        inside = {state for name, state in self.states.items() if name.startswith(prefix)}
        return next((state for state in STATES if state in inside), None)


def parse(output: str, prefix: str = "", top: Path | None = None) -> Status:
    """Read `git status --porcelain=v2 --branch -z`.  Its paths are relative
    to the top of the repository.  The states of the result are of those
    under PREFIX, given relative to it; its `repository` is of all of them."""
    status = Status()
    repository = Repository(top if top is not None else Path())
    status.repository = repository
    records = output.split("\0")
    index = 0
    while index < len(records):
        record = records[index]
        index += 1
        kind = record[:1]
        if kind == "#":
            _header(repository, record)
            continue
        if kind == "1":
            fields = record.split(" ", 8)
            path, xy = fields[-1], fields[1]
        elif kind == "2":
            fields = record.split(" ", 9)
            path, xy = fields[-1], fields[1]
            if index < len(records):  # the name it had before is a record of its own
                repository.renamed[path] = records[index]
            index += 1
        elif kind == "u":
            path, xy = record.split(" ", 10)[-1], "UU"
        elif kind in ("?", "!"):
            path, xy = record[2:], kind * 2
        else:
            continue  # the empty end
        if kind == "?":
            repository.untracked.append(path)
        elif kind == "u":
            repository.conflicted.append(path)
        elif kind in ("1", "2"):
            if xy[:1] != ".":
                repository.staged.append((path, _LETTERS.get(xy[:1], "modified")))
            if xy[1:2] != ".":
                repository.changes.append((path, _LETTERS.get(xy[1:2], "modified")))
        if path.endswith("/") and prefix.startswith(path):
            # A directory at or above PREFIX, listed whole.
            if kind == "!":
                status.all_ignored = True
            elif kind == "?":
                status.all_untracked = True
            continue
        if not path.startswith(prefix):
            continue
        path = path[len(prefix) :]
        if not path:
            continue
        if kind == "!":
            status.ignored.add(path)
        elif kind == "?":
            status.states[path] = "untracked"
        elif kind == "u":
            status.states[path] = "conflicted"
        elif xy[1:2] != ".":
            status.states[path] = "modified"  # changed since it was staged, or never staged
        else:
            status.states[path] = "staged"
    return status


def _header(repository: Repository, record: str) -> None:
    words = record.split(" ")
    if words[1:2] == ["branch.head"] and len(words) > 2:
        repository.branch = None if words[2] == "(detached)" else words[2]
    elif words[1:2] == ["branch.oid"] and len(words) > 2:
        repository.head = None if words[2] == "(initial)" else words[2]
    elif words[1:2] == ["branch.upstream"] and len(words) > 2:
        repository.upstream = words[2]
    elif words[1:2] == ["branch.ab"] and len(words) > 3:
        with contextlib.suppress(ValueError):
            repository.ahead, repository.behind = int(words[2]), -int(words[3])


async def status(directory: Path) -> Status | None:
    """What has changed under DIRECTORY, or None if it is not in a repository
    (or git is not to be had)."""
    try:
        where = await git(directory, "rev-parse", "--show-prefix", "--show-toplevel")
        if where.returncode != 0:
            return None
        listed = await git(
            directory, "status", "--porcelain=v2", "--branch", "-z",
            "--ignored=matching", "--untracked-files=all",
        )  # fmt: skip
    except Exception:  # noqa: BLE001 - no git, no repository, no answer: no colours
        return None
    if listed.returncode != 0:
        return None
    prefix, _, top = where.stdout.rstrip("\n").partition("\n")
    return parse(listed.stdout, prefix, Path(top) if top else directory)


# -- the log, for the git panel (WORKSPACE 5.5) --------------------------------------

# One commit to a record: the abbreviated hash, the refs at it, the subject.
_LOG_FORMAT = "--format=%h%x1f%D%x1f%s%x1e"
_REF_ORDER = {"current": 0, "local": 1, "remote-head": 2, "remote": 2, "tag": 3}
MAX_LISTED = 100  # of unpulled or unpushed commits, and of stashes


def parse_log(
    output: str, branch: str | None = None, remote_heads: frozenset[str] = frozenset()
) -> list[Commit]:
    """Read `git log --decorate=full` in `_LOG_FORMAT`.  BRANCH is the one
    that is checked out; REMOTE_HEADS the remote branches (`origin/main`)
    that a remote's `HEAD` points at."""
    commits: list[Commit] = []
    for record in output.split("\x1e"):
        fields = record.strip("\n").split("\x1f")
        if len(fields) != 3 or not fields[0]:
            continue
        refs: list[tuple[str, str]] = []
        for word in fields[1].split(", "):
            name = word.removeprefix("HEAD -> ")
            if name.startswith("tag: refs/tags/"):
                refs.append((name.removeprefix("tag: refs/tags/"), "tag"))
            elif name.startswith("refs/heads/"):
                short = name.removeprefix("refs/heads/")
                refs.append((short, "current" if short == branch else "local"))
            elif name.startswith("refs/remotes/"):
                short = name.removeprefix("refs/remotes/")
                if short.endswith("/HEAD"):
                    continue  # said by the italics of the branch it points at
                refs.append((short, "remote-head" if short in remote_heads else "remote"))
        refs.sort(key=lambda ref: _REF_ORDER[ref[1]])  # stable: git's order within a kind
        commits.append(Commit(fields[0], fields[2], refs))
    return commits


async def details(repository: Repository, recent: int = 10) -> None:
    """Fill in what the git panel shows beyond `git status`: the subjects of
    the head and upstream commits, the recent commits with their refs, the
    commits not yet pulled or pushed, and the stashes.  Asked once for each
    answer of `status`; what git will not say is left empty."""
    if repository.detailed == recent:
        return
    top = repository.top

    async def ask(*args: str) -> str:
        try:
            done = await git(top, *args)
        except Exception:  # noqa: BLE001 - no answer is an empty answer
            return ""
        return done.stdout if done.returncode == 0 else ""

    async def log(*args: str) -> str:
        return await ask("log", "--decorate=full", _LOG_FORMAT, *args) if repository.head else ""

    async def nothing() -> str:
        return ""

    upstream = repository.upstream is not None
    answers = await asyncio.gather(
        log("-n", str(max(0, recent))) if recent > 0 else nothing(),
        ask("for-each-ref", "--format=%(refname)%1f%(symref)", "refs/remotes"),
        ask("stash", "list", "--format=%gd%x1f%gs%x1e", "-n", str(MAX_LISTED)),
        log("-n", "1", "@{upstream}") if upstream else nothing(),
        log("-n", str(MAX_LISTED), "HEAD..@{upstream}")
        if upstream and repository.behind
        else nothing(),
        log("-n", str(MAX_LISTED), "@{upstream}..HEAD")
        if upstream and repository.ahead
        else nothing(),
        log("-n", "1"),
    )
    listed, symrefs, stashes, upstream_at, unpulled, unpushed, head_at = answers
    remote_heads = frozenset(
        target.removeprefix("refs/remotes/")
        for name, _, target in (line.partition("\x1f") for line in symrefs.splitlines())
        if name.endswith("/HEAD") and target.startswith("refs/remotes/")
    )

    def read(output: str) -> list[Commit]:
        return parse_log(output, repository.branch, remote_heads)

    repository.recent = read(listed)
    repository.unpulled = read(unpulled)
    repository.unpushed = read(unpushed)
    repository.head_subject = next((c.subject for c in read(head_at)), None)
    repository.upstream_subject = next((c.subject for c in read(upstream_at)), None)
    repository.stashes = []
    for record in stashes.split("\x1e"):
        ref, found, subject = record.strip("\n").partition("\x1f")
        if found and ref:
            repository.stashes.append((ref, subject))
    repository.detailed = recent


async def git(
    directory: Path,
    *args: str,
    input: str | None = None,  # noqa: A002
    exact: bool = False,
) -> proc.Completed:
    """Run git in DIRECTORY and return what it did.  It never waits for the
    user: a question it would ask is a failure.  With EXACT, output that is
    not UTF-8 is kept so that it can be given back as INPUT byte for byte."""
    return await proc.run(
        ["git", "-C", str(directory), *args],
        input=input,
        env=_ENV,
        timeout=_TIMEOUT,
        errors="surrogateescape" if exact else "replace",
    )


# Git run for a remote may merge: it takes the message it proposes, and
# opens no editor to ask for another.
_REMOTE_ENV = {**_ENV, "GIT_MERGE_AUTOEDIT": "no"}


def start(
    editor: Editor,
    directory: Path,
    *args: str,
    buffer: Buffer | None = None,
    on_exit: Callable[[proc.Process], Any] | None = None,
) -> proc.Process:
    """Start git in DIRECTORY and return at once: for a fetch, a pull or a
    push, which take as long as the network does.  What git writes goes to
    the end of BUFFER.  Git has no terminal and no input, so neither it nor
    `ssh` can wait for a password (WORKSPACE 5.5.1)."""
    argv = ["git", "-C", str(directory), *args]
    return editor.spawn(argv, buffer=buffer, on_exit=on_exit, env=_REMOTE_ENV)


def complaint(said: list[str]) -> str:
    """What went wrong, from the lines git wrote when it failed: the first
    line that starts `error:` or `fatal:`, with the names that git lists
    under it, each on a line set in by a tab.  Failing that, the last line."""
    for index, line in enumerate(said):
        for start in ("error: ", "fatal: "):
            if line.startswith(start):
                names: list[str] = []
                for after in said[index + 1 :]:
                    if not after.startswith("\t"):
                        break
                    names.append(after.strip())
                return (line.removeprefix(start) + " " + ", ".join(names)).strip()
    return said[-1].strip() if said else "failed"


# -- history: the log and blame (WORKSPACE 5.5.1) ----------------------------------------


@dataclass
class HistoryCommit:
    """A commit as a line of `git.log`: `refs` is as git writes them,
    such as `HEAD -> main, origin/main, tag: v1`."""

    hash: str
    date: str
    author: str
    refs: str
    subject: str


def parse_history(output: str) -> list[HistoryCommit]:
    """Read `git log --format=%h%x1f%ad%x1f%an%x1f%D%x1f%s%x1e`."""
    commits: list[HistoryCommit] = []
    for record in output.split("\x1e"):
        fields = record.strip("\n").split("\x1f")
        if len(fields) == 5 and fields[0]:
            commits.append(HistoryCommit(*fields))
    return commits


@dataclass
class BlameLine:
    """A line of a file, and the commit that it is from."""

    hash: str  # in full; all zeros for a line that is not committed
    author: str
    date: str  # the day, as the author's clock had it: 2026-11-29
    summary: str
    text: str

    @property
    def committed(self) -> bool:
        return self.hash.strip("0") != ""


_BLAME_HEAD = re.compile(r"([0-9a-f]{40,64}) \d+ \d+(?: \d+)?")


def _day(seconds: str, zone: str) -> str:
    """The day of a time that git gives as seconds and a zone such as `+0130`."""
    try:
        minutes = int(zone[1:3]) * 60 + int(zone[3:5])
        offset = timedelta(minutes=-minutes if zone.startswith("-") else minutes)
        return datetime.fromtimestamp(int(seconds), timezone(offset)).strftime("%Y-%m-%d")
    except ValueError, IndexError, OverflowError, OSError:
        return ""


def parse_blame(output: str) -> list[BlameLine]:
    """Read `git blame --porcelain`: a line for each line of the file.  Git
    says who made a commit only where the commit first appears."""
    known: dict[str, dict[str, str]] = {}
    lines: list[BlameLine] = []
    current = ""
    for line in output.split("\n"):
        if line.startswith("\t"):
            about = known.get(current, {})
            day = _day(about.get("author-time", ""), about.get("author-tz", "+0000"))
            lines.append(
                BlameLine(
                    current,
                    about.get("author", ""),
                    day,
                    about.get("summary", ""),
                    line[1:].rstrip("\r"),
                )
            )
            continue
        head = _BLAME_HEAD.fullmatch(line)
        if head is not None:
            current = head[1]
            known.setdefault(current, {})
        elif current:
            key, _, value = line.partition(" ")
            known[current].setdefault(key, value)
    return lines


async def show(directory: Path, what: str) -> str | None:
    """The text of WHAT, as `git show` names things: `:path` is the index's
    version of a file, `HEAD:path` the last commit's.  None if there is none."""
    try:
        process = await asyncio.create_subprocess_exec(
            "git", "-C", str(directory), "show", what,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={**os.environ, **_ENV},
        )  # fmt: skip
    except Exception:  # noqa: BLE001 - no git to run
        return None
    try:
        data, _ = await asyncio.wait_for(process.communicate(), _TIMEOUT)
    except TimeoutError:
        return None
    finally:
        # Timed out, or the command waiting was cancelled: git does not outlive it.
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            with contextlib.suppress(Exception):
                await asyncio.shield(process.wait())
    if process.returncode != 0:
        return None
    # Read as a file's bytes are, so that the two sides of a diff differ
    # only where the text does: line endings, a byte-order mark and the
    # encoding are treated alike.
    from rig.text.buffer import decode

    return decode(data)[0]


# -- hunks: the parts of a file's changes (WORKSPACE 5.5) ---------------------------------

_HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@ ?(.*)")
MAX_HUNKS = 200  # of one file that a frontend is told
MAX_HUNK_LINES = 400  # of one hunk that a frontend is told


@dataclass
class Hunk:
    """One hunk of a diff, as git wrote it.  `ranges` is its heading up to
    the second `@@`, which says which lines it is of and is its name among
    the hunks of one diff.  `lines` is its body, each line with the character
    git put before it: a space, `+`, `-`, or a backslash for "\\ No newline at
    end of file"."""

    heading: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    context: str = ""  # what git put after the ranges: the function the hunk is in
    lines: list[str] = field(default_factory=list[str])

    @property
    def ranges(self) -> str:
        return self.heading[: self.heading.index(" @@", 3) + 3]

    def describe(self) -> dict[str, Any]:
        """What a frontend is told (WORKSPACE 6)."""
        shown = [_printable(line.rstrip("\r")) for line in self.lines[:MAX_HUNK_LINES]]
        return {
            "ranges": self.ranges,
            "context": _printable(self.context),
            "lines": shown,
            "more": len(self.lines) - len(shown),
        }


def _printable(text: str) -> str:
    """TEXT with the bytes that were not UTF-8, kept for a patch, replaced."""
    return text.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


@dataclass
class FileDiff:
    """What `git diff` says of one file: the lines before the first hunk,
    which name the file, and the hunks."""

    header: list[str] = field(default_factory=list[str])
    hunks: list[Hunk] = field(default_factory=list[Hunk])

    def named(self, ranges: str) -> Hunk | None:
        """The hunk with these ranges, such as `@@ -1,3 +1,4 @@`."""
        return next((hunk for hunk in self.hunks if hunk.ranges == ranges), None)

    def at(self, line: int, *, old: bool = False) -> Hunk | None:
        """The hunk that LINE (from 1) of the new version is in, or of the old
        one with OLD.  A hunk that leaves no line on that side, having only
        taken lines away, is at the line it took them from after."""
        for hunk in self.hunks:
            start, count = (
                (hunk.old_start, hunk.old_count) if old else (hunk.new_start, hunk.new_count)
            )
            if (count == 0 and line in (start, start + 1)) or start <= line < start + count:
                return hunk
        return None


def parse_diff(output: str) -> FileDiff:
    """Read what `git diff` wrote of one file.  A diff of more than one file
    (a file that became a link is two) has no hunks here: none of them could
    be applied alone."""
    lines = output.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    found = FileDiff()
    index = 0
    while index < len(lines) and not lines[index].startswith("@@ "):
        if lines[index].startswith("diff --git ") and found.header:
            return FileDiff(found.header)
        found.header.append(lines[index])
        index += 1
    while index < len(lines):
        match = _HUNK.fullmatch(lines[index].rstrip("\r"))
        if match is None:
            return FileDiff(found.header)  # another file's diff, or nothing we know
        old_count = int(match[2]) if match[2] is not None else 1
        new_count = int(match[4]) if match[4] is not None else 1
        hunk = Hunk(lines[index], int(match[1]), old_count, int(match[3]), new_count, match[5])
        index += 1
        # By the counts, not by how a line starts: git can be set to write an
        # empty line of context as an empty line.
        old_left, new_left = old_count, new_count
        while index < len(lines) and (old_left > 0 or new_left > 0):
            line = lines[index]
            kind = line[:1]
            if kind == "-":
                old_left -= 1
            elif kind == "+":
                new_left -= 1
            elif kind != "\\":
                old_left -= 1
                new_left -= 1
            hunk.lines.append(line)
            index += 1
        if index < len(lines) and lines[index].startswith("\\"):
            hunk.lines.append(lines[index])  # the last line has no newline at its end
            index += 1
        found.hunks.append(hunk)
    return found


def hunk_patch(diff: FileDiff, hunk: Hunk) -> str:
    """A patch that makes the one change HUNK is, for `git apply`.  The
    hunk's line numbers are right as they stand: the other hunks are on both
    sides of what the patch is applied to, or on neither."""
    return "\n".join([*diff.header, hunk.heading, *hunk.lines]) + "\n"


_DIFF_ARGS = (
    "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "-U3",
    "--src-prefix=a/", "--dst-prefix=b/",
)  # fmt: skip


async def diff(directory: Path, path: str, *, staged: bool = False) -> FileDiff | None:
    """The changes to PATH, given from the top of the repository at
    DIRECTORY: the file against the index, or with STAGED the index against
    the last commit.  None if git will not say."""
    cached = ["--cached"] if staged else []
    try:
        done = await git(directory, *_DIFF_ARGS, *cached, "--", path, exact=True)
    except Exception:  # noqa: BLE001 - no answer
        return None
    return parse_diff(done.stdout) if done.returncode == 0 else None


async def unfold(
    repository: Repository, files: set[tuple[str, str]]
) -> dict[tuple[str, str], list[Hunk]]:
    """The hunks of FILES, each a section ("changes" or "staged") and a
    path, for the git panel.  A file that is not in its section now is left
    out."""
    listed = {
        "changes": {path for path, _ in repository.changes},
        "staged": {path for path, _ in repository.staged},
    }
    wanted = sorted(file for file in files if file[1] in listed.get(file[0], ()))
    found = await asyncio.gather(
        *(diff(repository.top, path, staged=section == "staged") for section, path in wanted)
    )
    return {
        file: (answer.hunks if answer is not None else [])
        for file, answer in zip(wanted, found, strict=True)
    }
