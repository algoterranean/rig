"""Files that change on disk under the buffers that visit them (ALG-25).

Nothing tells the editor that a file was written: it looks.  Each buffer
keeps the stamp its file had when the text was read or written
(`Buffer.disk_stamp`), and a file whose stamp is another has changed.  The
looking is done every `auto_revert_interval` seconds, and at once when the
user comes back to the window, when a frame shows another project, and after
a file or git action.  Only the files of the projects that are on screen are
looked at: a project's files are looked at when it is switched to.

A buffer with nothing unsaved is made to hold what the file holds now.  Only
the lines that differ are changed, so a cursor or a window's first line that
is in text which did not change stays where it is.  A buffer with unsaved
changes is left alone, and the user is told once.

The stamps are taken and the file is read and compared in a worker thread,
so a slow disk or a long file holds nothing up.
"""

from __future__ import annotations

import contextvars
import difflib
import time
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.hooks import Hook
from rig.options import Option
from rig.stability import provisional
from rig.text.buffer import Buffer, Stamp, decode, stamp_of
from rig.text.undo import invocation
from rig.workspace import workspace_changed

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.timers import Timer

Option(
    "auto_revert",
    bool,
    True,
    "Read a file again when it changes on disk and its buffer has nothing unsaved.",
    group="Files and session",
)
Option(
    "auto_revert_interval",
    float,
    2.0,
    "Seconds between looks at the disk for files that have changed.",
    minimum=0.1,
    group="Files and session",
)

after_revert = Hook(
    "after_revert", "Run after a buffer's text was read again from its file, with (buffer)."
)

# Up to this many lines, in the old text and the new together, are compared
# as they are.  Longer texts are first divided at the lines that are once in
# each (`_anchors`), and a stretch between two of those that is still longer
# than this is replaced whole: comparing takes the square of the length.
SMALL = 2_000
# More separate changes than this are made as one, from the first to the
# last: every change is announced to whatever listens to the buffer.
MAX_HUNKS = 200
# A file found empty is not believed for this many seconds: a program that
# writes a file in place empties it first, and a buffer emptied and filled
# again would lose its cursors and its place.
EMPTY_WAIT = 1.0

_SEEN = "_disk_seen"  # in a buffer's locals: the stamp the user was last told of
_EMPTY = "_disk_empty"  # likewise: (the stamp of an empty file, when it was first seen)

# One change: the text in [start, end) of the old text becomes this.
Hunk = tuple[int, int, str]
# Lines that differ: lines [a1, a2) of the old text become lines [b1, b2) of the new.
Run = tuple[int, int, int, int]


def _pieces(text: str) -> list[str]:
    """TEXT as its lines, each with the newline that ends it."""
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _alike(a: str, b: str) -> int:
    """How many characters A and B begin with that are the same."""
    low, high = 0, min(len(a), len(b))
    while low < high:  # a[:low] == b[:low] throughout
        middle = (low + high + 1) // 2
        if a[low:middle] == b[low:middle]:
            low = middle
        else:
            high = middle - 1
    return low


def _trimmed(old: str, new: str, start: int) -> Hunk | None:
    """The one change that makes NEW of OLD, which is at START, without what
    the two begin and end with alike.  None if they are the same."""
    if old == new:
        return None
    head = _alike(old, new)
    tail = _alike(old[head:][::-1], new[head:][::-1])
    return (start + head, start + len(old) - tail, new[head : len(new) - tail])


def _compared(a: list[str], b: list[str], i: int, j: int) -> list[Run]:
    """The runs that differ between A, which is at line I, and B, at line J."""
    if not a or not b:
        return [(i, i + len(a), j, j + len(b))] if a or b else []
    blocks = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    return [(i + a1, i + a2, j + b1, j + b2) for tag, a1, a2, b1, b2 in blocks if tag != "equal"]


def _anchors(a: list[str], b: list[str]) -> list[tuple[int, int]]:
    """Lines to hold on to in comparing two long texts: (line of A, line of
    B) for lines that are once in A and once in B, as many as are in the same
    order in both.  This is what a patience diff begins with, and it takes
    time in proportion to the length, where comparing takes its square."""
    count_a, count_b = Counter(a), Counter(b)
    where = {line: j for j, line in enumerate(b) if count_b[line] == 1}
    pairs = [(i, where[line]) for i, line in enumerate(a) if count_a[line] == 1 and line in where]
    # The longest run of pairs whose lines of B go up as their lines of A do.
    ends: list[int] = []  # ends[k]: the least line of B that a run of k + 1 pairs ends at
    last: list[int] = []  # and which pair that is
    before = [-1] * len(pairs)
    for n, (_, j) in enumerate(pairs):
        k = bisect_left(ends, j)
        if k == len(ends):
            ends.append(j)
            last.append(n)
        else:
            ends[k], last[k] = j, n
        before[n] = last[k - 1] if k else -1
    found: list[tuple[int, int]] = []
    n = last[-1] if last else -1
    while n >= 0:
        found.append(pairs[n])
        n = before[n]
    found.reverse()
    return found


def _runs(a: list[str], b: list[str]) -> list[Run]:
    """The runs of lines that differ between A and B, in order."""
    if len(a) + len(b) <= SMALL:
        return _compared(a, b, 0, 0)
    found: list[Run] = []
    i = j = 0
    for i2, j2 in [*_anchors(a, b), (len(a), len(b))]:
        if i2 - i + j2 - j <= SMALL:
            found += _compared(a[i:i2], b[j:j2], i, j)
        else:
            found.append((i, i2, j, j2))  # too long to compare: all of it is replaced
        i, j = i2 + 1, j2 + 1
    return found


def hunks(old: str, new: str) -> list[Hunk]:
    """The changes that make NEW of OLD, in order, as positions in OLD.

    Lines that are in both are left out of every change, and so is what a
    changed line begins and ends with as it did before.  A marker in text
    that no change covers is therefore not moved by making them."""
    if old == new:
        return []
    a, b = _pieces(old), _pieces(new)
    limit = min(len(a), len(b))
    head = 0
    while head < limit and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < limit - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    start = sum(len(line) for line in a[:head])  # where in OLD the lines that differ begin
    a, b = a[head : len(a) - tail], b[head : len(b) - tail]
    starts = list(accumulate((len(line) for line in a), initial=start))
    found: list[Hunk] = []
    for a1, a2, b1, b2 in _runs(a, b):
        hunk = _trimmed("".join(a[a1:a2]), "".join(b[b1:b2]), starts[a1])
        if hunk is not None:
            found.append(hunk)
    if len(found) > MAX_HUNKS:
        whole = _trimmed(old, new, 0)
        assert whole is not None
        return [whole]
    return found


def patched(old: str, changes: list[Hunk]) -> str:
    """OLD with CHANGES made: what `hunks` is the inverse of."""
    for start, end, text in reversed(changes):
        old = old[:start] + text + old[end:]
    return old


@dataclass(frozen=True)
class _Read:
    """A file as it was read, and what makes a buffer's text of it."""

    stamp: Stamp
    encoding: str
    bom: bool
    newline: str
    fallback: bool
    changes: list[Hunk]
    # What the buffer's format made of the file, for the format to take when
    # the changes have been made (a notebook's records: doc/NOTEBOOKS.md).
    plan: Any = None


def _stamps(files: list[Path]) -> list[Stamp | None]:
    return [stamp_of(file) for file in files]


def _read(file: Path, old: str, planner: Callable[[bytes], Any] | None = None) -> _Read | None:
    """Read FILE and compare it with OLD.  None if it is not there, cannot be
    read, or was written while it was being read: it is looked at again later.
    This runs in a worker thread, so it touches nothing of the editor's.

    PLANNER is given for a buffer whose text is not simply its file's: it
    turns the bytes into what the buffer's format makes of them, which has
    the text.  A file that the format cannot read is not read at all."""
    stamp = stamp_of(file)
    if stamp is None:
        return None
    try:
        data = file.read_bytes()
    except OSError:
        return None
    if stamp_of(file) != stamp:
        return None
    if planner is not None:
        try:
            plan = planner(data)
        except ValueError:
            return None
        return _Read(
            stamp, "utf-8", False, plan.document.style.newline, False, hunks(old, plan.text), plan
        )
    text, encoding, bom, newline, fallback = decode(data)
    return _Read(stamp, encoding, bom, newline, fallback, hunks(old, text))


@provisional("0.1")
class Disk:
    """The looking at the disk that one editor does."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self._looking = False
        self._again = False
        self._timer: Timer | None = None
        self._arm()

    # -- when ---------------------------------------------------------------

    def _arm(self) -> None:
        # Set anew at each look, so that a change to the interval is taken up.
        seconds = float(self.editor.options.auto_revert_interval)
        self._timer = self.editor.timers.add("after", seconds, self._tick, __name__)

    def _tick(self) -> None:
        self._arm()
        if not self._looking:  # a look that takes longer than the interval is not doubled
            self._start()

    def _start(self) -> None:
        """Run a look in the background.  It is the editor's own housekeeping,
        so it is not among `ed.tasks`, where the user's work is listed."""
        editor = self.editor
        if editor.loop is None:
            return
        context = contextvars.copy_context()
        context.run(invocation.set, None)  # what it changes is an undo step of its own
        work = editor.aguard("looking at the disk", self._run())
        editor.keep_task(editor.loop.create_task(work, context=context))

    @provisional("0.1")
    def look(self) -> None:
        """Look at the disk soon.  Nothing waits for the answer."""
        if not self.editor.options.auto_revert:
            return
        if self._looking:
            self._again = True  # what is being looked at may be out of date already
            return
        self._start()

    async def _run(self) -> None:
        if self._looking:
            self._again = True
            return
        self._looking = True
        try:
            while self.editor.options.auto_revert:
                self._again = False
                await self.check()
                if not self._again:
                    break
        finally:
            self._looking = False

    # -- which buffers --------------------------------------------------------

    @provisional("0.1")
    def watched(self) -> list[Buffer]:
        """The buffers whose files are looked at: those of the projects that
        frames show now, and any other that is in a window."""
        editor = self.editor
        frames = list(editor.frames.values())
        active = [frame.workspace for frame in frames]
        shown = {id(view.buffer) for frame in frames for view in frame.views.values()}
        found: list[Buffer] = []
        for buffer in editor.buffers:
            if buffer.file is None:
                continue
            if id(buffer) in shown:
                found.append(buffer)
                continue
            owner = editor.workspaces.of(buffer)
            if any(owner is workspace for workspace in active):
                found.append(buffer)
        return found

    def _visits(self, buffer: Buffer, file: Path) -> bool:
        return self.editor.buffers.get(buffer.name) is buffer and buffer.file == file

    # -- looking --------------------------------------------------------------

    @provisional("0.1")
    async def check(self, buffers: Iterable[Buffer] | None = None) -> list[Buffer]:
        """Look at the files of BUFFERS (default: the watched ones) and read
        again those that have changed.  Returns the buffers that were."""
        editor = self.editor
        pairs = [
            (buffer, buffer.file)
            for buffer in (self.watched() if buffers is None else buffers)
            if buffer.file is not None
        ]
        if not pairs:
            return []
        stamps = await editor.in_thread(_stamps, [file for _, file in pairs])
        reverted: list[Buffer] = []
        for (buffer, file), stamp in zip(pairs, stamps, strict=True):
            if not self._visits(buffer, file):
                continue  # killed, or visiting another file, since it was asked about
            if stamp == buffer.disk_stamp:
                buffer.locals.pop(_SEEN, None)
                buffer.locals.pop(_EMPTY, None)
            elif await self._changed(buffer, file, stamp):
                reverted.append(buffer)
        if reverted:
            from rig import filetree

            # The tree's colours and the git panel go by the same files.
            filetree.changed(editor, buffers=False)
        return reverted

    async def _changed(self, buffer: Buffer, file: Path, stamp: Stamp | None) -> bool:
        """FILE is not as BUFFER last knew it.  True if the buffer was read again."""
        said = buffer.locals.get(_SEEN, "nothing")
        if stamp is None:
            if said is not None:
                buffer.locals[_SEEN] = None
                self._tell(buffer, f"{buffer.name}: its file is no longer on disk", "warning")
            return False
        if buffer.media is not None:
            self._revert_media(buffer, stamp)
            return True
        if buffer.modified:
            if said != stamp:
                buffer.locals[_SEEN] = stamp
                self._tell(
                    buffer,
                    f"{buffer.name} changed on disk, and has changes that are not saved: "
                    "files.revert reads the file again",
                    "warning",
                )
            return False
        if stamp[1] == 0 and len(buffer):
            first = buffer.locals.get(_EMPTY)
            if first is None or first[0] != stamp:
                buffer.locals[_EMPTY] = (stamp, time.monotonic())
                return False
            if time.monotonic() - first[1] < EMPTY_WAIT:
                return False
        if not await self._revert(buffer, stamp):
            return False
        self._tell(buffer, f"{buffer.name} changed on disk: read again", "info")
        return True

    @provisional("0.1")
    async def revert(self, buffer: Buffer) -> bool:
        """Make BUFFER hold what its file holds now, whether or not the file
        has changed and whatever in the buffer is unsaved.  It is one step to
        undo.  False if the file could not be read, or the buffer was changed
        while it was: nothing is done then."""
        return await self._revert(buffer, None)

    async def _revert(self, buffer: Buffer, expected: Stamp | None) -> bool:
        """Do what `revert` does.  With EXPECTED, which is the stamp that the
        look found, it is done only if the file that was read has that stamp:
        one that was written again since is left to the next look, which
        decides about it as about any file (an empty one is not believed)."""
        file = buffer.file
        if file is None or buffer.media is not None:
            return False
        tick, known = buffer.tick, buffer.disk_stamp
        form = buffer.format
        planner = form.planner() if form is not None else None
        old = buffer.store.snapshot()
        if planner is None:
            read = await self.editor.in_thread(_read, file, old)
        else:
            read = await self.editor.in_thread(_read, file, old, planner)
        if read is None or not self._visits(buffer, file):
            return False
        # Typing changes the tick and saving changes the stamp: either way
        # what was read was compared with a text that is no longer the buffer's,
        # or is older than what the buffer has written since.
        if buffer.tick != tick or buffer.disk_stamp != known:
            return False
        if expected is not None and read.stamp != expected:
            return False
        was = buffer.read_only
        buffer.read_only = False
        try:
            with buffer.undo.group():
                for start, end, text in reversed(read.changes):  # from the end: positions hold
                    buffer.replace(start, end, text)
        finally:
            buffer.read_only = was
        if read.plan is not None and form is not None and buffer.format is form:
            form.adopt(read.plan)
        buffer.encoding, buffer.bom, buffer.newline = read.encoding, read.bom, read.newline
        buffer.decode_fallback = read.fallback
        buffer.saved_tick = buffer.tick
        buffer.disk_stamp = read.stamp
        buffer.locals.pop(_SEEN, None)
        buffer.locals.pop(_EMPTY, None)
        journal = self.editor.journal
        if journal is not None:
            journal.forget(buffer)  # nothing in it is unsaved now
        after_revert.run(buffer, buffer=buffer)
        self.editor.update_frames()
        return True

    def _revert_media(self, buffer: Buffer, stamp: Stamp) -> None:
        """A file that is looked at was written again: a frontend that draws
        it is told of the new one when its view is next sent (the view's
        `version`), and the text that says how large it is is put right."""
        from rig import media

        shown = media.current(buffer)
        text = media.description(shown) if shown is not None else buffer.text
        if text != buffer.text:
            buffer.read_only = False
            try:
                buffer.replace(0, len(buffer), text)
            finally:
                buffer.read_only = True
            buffer.undo.clear()
            buffer.saved_tick = buffer.tick
        buffer.disk_stamp = stamp
        after_revert.run(buffer, buffer=buffer)
        self.editor.update_frames()

    def _tell(self, buffer: Buffer, text: str, kind: str) -> None:
        """Say TEXT in the frames that show BUFFER, and only note it if none does."""
        editor = self.editor
        frames = [
            frame
            for frame in editor.frames.values()
            if any(view.buffer is buffer for view in frame.views.values())
        ]
        if not frames:
            editor.message(text, kind="log")
            return
        editor.message(text, kind, frame=frames[0])
        for frame in frames[1:]:
            frame.show_message(text, kind)
        editor.update_frames()


def _shown(frame: Any) -> None:
    """A frame shows another project: its files may have changed while it was away."""
    disk: Disk | None = getattr(frame.editor, "disk", None)
    if disk is not None:
        disk.look()


workspace_changed.add(_shown)
