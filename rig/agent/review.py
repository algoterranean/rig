"""What a session keeps for the review of its turns (doc/ACP.md 27).

A `Review` holds the snapshots of a session's turns, the comparisons that
were opened, the files that were restored since the last prompt, and the
comments that wait to be sent.  All of it is in memory (decision A10).  The
snapshots themselves are commits in the project's repository
(`rig/agent/snapshot.py`).

The commands that show the list, restore files and take comments are in
`rig/std/agent_review.py`.  Nothing here touches a buffer or a window.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rig.agent import snapshot
from rig.agent.snapshot import Change, Snapshot, Tree

KEEP = 20  # the snapshots that a session keeps: an older one is removed
LIMIT = 5.0  # seconds that a turn waits for its snapshot
CLOSE_LIMIT = 3.0  # seconds that closing a session waits for its references to go

SEEN = "✓"  # before a file whose comparison was opened


@dataclass
class Point:
    """A moment at which the working tree was recorded, or was to be: the
    start of a turn, or just before files were restored."""

    number: int  # of the turn that it was made before; of the restore, for a restore
    kind: str = "turn"  # or "restore"
    snapshot: Snapshot | None = None
    why: str = ""  # why there is no snapshot, where there is none
    made: float = 0.0  # seconds since the epoch
    # The serial number of the prompt's entry in the transcript.  The tool
    # calls after it are the turn's, which a turn with no snapshot is
    # listed from.
    first: int = 0
    # The files whose comparison was opened, each with the object name that
    # the file had then.  A file that changed again has another name.
    seen: dict[str, str] = field(default_factory=dict[str, str])

    @property
    def label(self) -> str:
        """`turn 3 began (14:02)`, to follow "changed since"."""
        clock = time.strftime("%H:%M", time.localtime(self.made))
        if self.kind == "restore":
            return f"the restore at {clock}"
        return f"turn {self.number} began ({clock})"


@dataclass(frozen=True)
class Record:
    """What became of a turn's changes (doc/ACP.md 27.8): how many files
    differed when the next turn began, and for how many of those a
    comparison had been opened."""

    turn: int
    changed: int
    opened: int


@dataclass
class Comment:
    """Words of the user's about one line of a file.  NAME is the file as
    the agent is told it, from the project's root.  TEXT is the text of the
    line.  BEFORE is whether the line is of the snapshot's side of a
    comparison, which the file no longer has."""

    name: str
    line: int
    text: str
    words: str
    before: bool = False
    # The span that marks the line in its buffer, while that buffer lives.
    span: Any = None
    buffer: Any = None


class Review:
    """The snapshots, the restored files and the comments of one session."""

    def __init__(self, root: Path, title: str) -> None:
        self.root = root
        self.title = title
        # What tells this session's references from every other's.
        self.key = secrets.token_hex(4)
        # The top of the repository that the root is in, once it is known.
        self.top: Path | None = None
        self.points: list[Point] = []
        self.records: list[Record] = []
        # The files that were restored since the last prompt, as the agent
        # is told them (doc/ACP.md 27.5).
        self.restored: list[str] = []
        self.comments: list[Comment] = []
        # Whether a turn is to have a snapshot: the option `agent_snapshot`.
        self.wanted: Callable[[], bool] = lambda: True
        self._made = 0  # the snapshots that were made, which numbers their references
        self._closed = False

    @property
    def prefix(self) -> str:
        """What every reference of this session begins with."""
        return f"{snapshot.REFS}/{self.key}"

    # -- names ---------------------------------------------------------------------------

    def file(self, path: str) -> Path:
        """The file that a change calls PATH, which is from the top."""
        return (self.top or self.root) / path

    def name(self, path: str) -> str:
        """What the user and the agent are told for PATH: the file from the
        project's root."""
        return os.path.relpath(self.file(path), self.root).replace(os.sep, "/")

    # -- snapshots -----------------------------------------------------------------------

    def last(self, kind: str | None = None) -> Point | None:
        """The newest point, or the newest of KIND."""
        return next((p for p in reversed(self.points) if kind in (None, p.kind)), None)

    async def _top(self) -> Path | None:
        if self.top is None:
            self.top = await snapshot.top_of(self.root)
            if self.top is not None:
                # The first snapshot in a repository: what sessions that are
                # gone left there is removed (doc/ACP.md 27.7).
                with contextlib.suppress(snapshot.Failed):
                    await snapshot.sweep(self.top, keep=self.prefix)
        return self.top

    async def _record(self, point: Point, message: str) -> None:
        top = await self._top()
        if top is None:
            raise snapshot.Failed("the project is not in a git repository")
        if self._closed:
            raise snapshot.Failed("the session was closed")
        self._made += 1
        found = await snapshot.record(top, f"{self.prefix}/{self._made}", message)
        if self._closed:
            # The session was closed while git worked, and its references
            # were removed before this one was made.
            with contextlib.suppress(snapshot.Failed):
                await snapshot.remove(top, [found.ref])
            raise snapshot.Failed("the session was closed")
        point.snapshot = found

    async def begin(self, turn: int, first: int = 0) -> Point:
        """Record the working tree before turn number TURN, and return the
        point, which has no snapshot when none could be made.  This never
        raises, and takes no longer than `LIMIT`.  FIRST is the serial
        number of the prompt's entry."""
        previous = self.last("turn")
        point = Point(turn, made=time.time(), first=first)
        self.points.append(point)
        try:
            wanted = self.wanted()
        except Exception:  # noqa: BLE001 - a settings file that cannot be read turns nothing off
            wanted = True
        if not wanted:
            point.why = "the option agent_snapshot is off"
            return point
        try:
            async with asyncio.timeout(LIMIT):
                message = f"Rig: the working tree before turn {turn} of {self.title}"
                await self._record(point, message)
                await self._count(previous, point)
                await self._trim()
        except TimeoutError:
            if point.snapshot is None:
                point.why = f"the snapshot took longer than {LIMIT:g} seconds"
        except (snapshot.Failed, OSError) as exc:
            if point.snapshot is None:
                point.why = str(exc)
        return point

    async def before_restore(self) -> Point:
        """Record the working tree before files are restored, so that the
        restore can be taken back.  `snapshot.Failed` if it could not be."""
        number = 1 + sum(1 for point in self.points if point.kind == "restore")
        point = Point(number, "restore", made=time.time())
        await self._record(point, f"Rig: the working tree before a restore, for {self.title}")
        self.points.append(point)
        with contextlib.suppress(snapshot.Failed):
            await self._trim()
        return point

    async def _count(self, previous: Point | None, point: Point) -> None:
        """Keep what became of the changes of the turn before this one."""
        if previous is None or previous.snapshot is None or point.snapshot is None:
            return
        top = point.snapshot.top
        found = await snapshot.changes(top, previous.snapshot.commit, point.snapshot.commit)
        opened = sum(1 for change in found if change.path in previous.seen)
        self.records.append(Record(previous.number, len(found), opened))

    async def _trim(self) -> None:
        """Remove the oldest points beyond `KEEP`, and their references."""
        extra = self.points[: max(0, len(self.points) - KEEP)]
        if not extra:
            return
        del self.points[: len(extra)]
        names = [point.snapshot.ref for point in extra if point.snapshot is not None]
        if names and self.top is not None:
            await snapshot.remove(self.top, names)

    async def changes(self, point: Point) -> tuple[list[Change], Tree]:
        """The files that differ from the snapshot of POINT now, and the
        working tree that they were compared with.  `snapshot.Failed` if
        git could not say."""
        found = point.snapshot
        if found is None:
            raise snapshot.Failed(point.why or "there is no snapshot")
        now = await snapshot.tree(found.top)
        return await snapshot.changes(found.top, found.commit, now.oid), now

    async def close(self) -> None:
        """Remove the references of the session.  This never raises.  A
        snapshot that is being made removes its own reference when it is done."""
        self._closed = True
        top = self.top
        if top is None or not self._made:
            return
        with contextlib.suppress(snapshot.Failed, TimeoutError):
            async with asyncio.timeout(CLOSE_LIMIT):
                await snapshot.forget(top, self.prefix)
        for point in self.points:
            if point.snapshot is not None:
                point.snapshot, point.why = None, "the session was closed"

    # -- what the next prompt carries ----------------------------------------------------------

    def take_restored(self) -> tuple[str, ...]:
        """The files that were restored since the last prompt, which that
        prompt names.  They are then forgotten."""
        found = tuple(dict.fromkeys(self.restored))
        self.restored.clear()
        return found


# -- the pure parts ----------------------------------------------------------------------


def counts(change: Change) -> str:
    """What the list says of the size of CHANGE: `+12  -3`."""
    if change.submodule:
        return "submodule"
    if change.binary:
        return "binary"
    added = f"+{change.added}" if change.added else ""
    removed = f"-{change.removed}" if change.removed else ""
    return f"{added:<5} {removed}".rstrip()


def rows(
    changes: Sequence[Change],
    names: Sequence[str],
    seen: dict[str, str],
    said: dict[str, str] | None = None,
) -> list[str]:
    """The lines of the list, one for each of CHANGES, which NAMES names.
    A file whose comparison was opened, and which has not changed since,
    is marked.  SAID has what a line says in place of the counts, by the
    path of the change."""
    width = max((len(name) for name in names), default=0)
    found: list[str] = []
    for change, name in zip(changes, names, strict=True):
        mark = SEEN if is_seen(change, seen) else " "
        size = (said or {}).get(change.path) or counts(change)
        found.append(f"  {mark} {change.status}  {name:<{width}}  {size}".rstrip())
    return found


def is_seen(change: Change, seen: dict[str, str]) -> bool:
    """Whether the comparison of CHANGE was opened when the file was as it
    is now."""
    return change.path in seen and seen[change.path] == change.new


def comment_place(comment: Comment) -> str:
    """`rig/git.py:42`, and what side of the comparison the line is of."""
    place = f"{comment.name}:{comment.line}"
    return f"{place}, before the change" if comment.before else place


def comments_text(comments: Sequence[Comment]) -> str:
    """The comments as a prompt: each with its file and its line, the text
    of that line, and the words (doc/ACP.md 27.6)."""
    parts = [
        f"{comment_place(comment)}\n> {comment.text.strip()}\n{comment.words.strip()}"
        for comment in comments
    ]
    return "\n\n".join(parts)


def share_unopened(records: Sequence[Record]) -> float | None:
    """The share of the changed files whose comparison was not opened
    before the next turn began (doc/ACP.md 20.1).  None if no file changed."""
    changed = sum(record.changed for record in records)
    if not changed:
        return None
    return 1 - sum(record.opened for record in records) / changed
