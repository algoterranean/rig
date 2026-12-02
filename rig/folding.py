"""Folding (ENGINE 5.9): the closed folds of a buffer, and what a view shows
for them.

A buffer's closed folds are kept here, each as two markers, so that a fold
stays on its text through edits.  The ranges that *can* be folded are not
kept: `buffer.syntax.folds()` works them out.  A hidden line keeps its
number; a view sends it with nothing in it (`hidden_line`).

The twists in the gutter column `fold` need every range of the buffer.
They are worked out when a view first shows the buffer and again a moment
after the last edit, and in between they keep their lines by counting the
lines that edits add and remove above them.
"""

from __future__ import annotations

import bisect
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, Any

from rig.options import Option
from rig.stability import provisional
from rig.syntax.outline import Fold
from rig.text.buffer import Buffer, Change
from rig.text.marker import Marker

if TYPE_CHECKING:
    from rig.display.faces import FaceTable
    from rig.editor import Editor
    from rig.window import View

Option(
    "fold_gutter",
    bool,
    True,
    "Whether a window on code or on a document has a column in its gutter "
    "with a twist on each line that can be folded.  A click on one folds and unfolds.",
    group="Editor",
)

COLUMN = "fold"  # the gutter column the twists are in
FACE = "dim"
OPEN, CLOSED = "▾", "▸"
ELLIPSIS = " … "  # after the first line of a closed fold
REFRESH_AFTER = 0.3  # seconds after the last edit
# A buffer of more lines than this gets twists only on its closed folds.
MAX_LINES = 50_000
# More lines than this whose twist changed are drawn again as one range.
MAX_REDRAWN = 200

_KEY = "_folds"


def hidden_line() -> list[Any]:
    """What a view sends for a line inside a closed fold (ENGINE 4.3)."""
    return [{"hidden": True}, []]


class _Closed:
    """One closed fold: from the start of its first line to the end of its last."""

    __slots__ = ("end", "start")

    def __init__(self, buffer: Buffer, fold: Fold) -> None:
        # Text typed at the very start of the first line is part of that
        # line, and a line put in above it moves the fold down.
        self.start = Marker(buffer, buffer.line_start(fold.first), advance=True)
        self.end = Marker(buffer, buffer.line_end(fold.last))

    def lines(self, buffer: Buffer) -> Fold:
        return Fold(buffer.line_of(self.start.pos), buffer.line_of(self.end.pos))

    def detach(self) -> None:
        self.start.detach()
        self.end.detach()


@provisional("0.1")
class Folds:
    """The folds of one buffer."""

    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        self._closed: list[_Closed] = []
        # The closed folds as lines, in order, and the lines they hide as
        # ranges that do not touch.  Right for the text as it is now: they
        # are worked out again at the end of every change.
        self._ranges: list[Fold] = []
        self._hidden: list[tuple[int, int]] = []
        self._hidden_starts: list[int] = []
        # The first line of every range that can be folded, for the twists;
        # None until a view has asked for them.
        self._starts: set[int] | None = None
        self._stale = False
        self._timer: Any = None
        self._refreshing = False
        buffer.add_listener(self._changed)
        buffer.display_preparers.append(self.show_cursors)

    # -- what is closed ---------------------------------------------------------------

    @property
    @provisional("0.1")
    def closed(self) -> list[Fold]:
        """The closed folds, in the order of their first lines."""
        return list(self._ranges)

    def _recount(self) -> None:
        buffer = self.buffer
        kept: list[_Closed] = []
        ranges: list[Fold] = []
        for held in self._closed:
            fold = held.lines(buffer)
            if fold.last > fold.first:
                kept.append(held)
                ranges.append(fold)
            else:
                held.detach()  # its text has gone
        order = sorted(range(len(kept)), key=lambda i: (ranges[i].first, -ranges[i].last))
        self._closed = [kept[i] for i in order]
        self._ranges = [ranges[i] for i in order]
        hidden: list[tuple[int, int]] = []
        for fold in self._ranges:
            if hidden and fold.first + 1 <= hidden[-1][1] + 1:
                hidden[-1] = (hidden[-1][0], max(hidden[-1][1], fold.last))
            else:
                hidden.append((fold.first + 1, fold.last))
        self._hidden = hidden
        self._hidden_starts = [first for first, _ in hidden]

    @provisional("0.1")
    def hidden(self, line: int) -> bool:
        """Whether LINE is inside a closed fold, and so not on show."""
        at = bisect.bisect_right(self._hidden_starts, line) - 1
        return at >= 0 and line <= self._hidden[at][1]

    @provisional("0.1")
    def closed_at(self, line: int) -> Fold | None:
        """The closed fold whose first line is LINE: the longest, if several are."""
        at = bisect.bisect_left(self._ranges, line, key=lambda fold: fold.first)
        if at < len(self._ranges) and self._ranges[at].first == line:
            return self._ranges[at]
        return None

    @provisional("0.1")
    def step(self, line: int, count: int) -> int:
        """The line COUNT lines on show away from LINE: hidden lines are not counted."""
        total = self.buffer.line_count
        step = 1 if count > 0 else -1
        for _ in range(abs(count)):
            target = line + step
            while 1 <= target <= total and self.hidden(target):
                target += step
            if not 1 <= target <= total:
                break
            line = target
        return line

    # -- closing and opening ----------------------------------------------------------

    @provisional("0.1")
    def close(self, folds: Iterable[Fold]) -> int:
        """Close each of FOLDS that is not closed already.  A selection end
        inside one goes to the end of its first line.  Returns how many were closed."""
        buffer = self.buffer
        have = set(self._ranges)
        added: list[Fold] = []
        for fold in folds:
            last = min(fold.last, buffer.line_count)
            fold = Fold(fold.first, last)
            if fold.first < 1 or last <= fold.first or fold in have:
                continue
            have.add(fold)
            self._closed.append(_Closed(buffer, fold))
            added.append(fold)
        if not added:
            return 0
        self._recount()
        self._move_cursors_out()
        self._redraw(added)
        return len(added)

    @provisional("0.1")
    def open(self, folds: Iterable[Fold]) -> int:
        """Open each of FOLDS that is closed.  Returns how many were opened."""
        wanted = set(folds)
        gone = [i for i, fold in enumerate(self._ranges) if fold in wanted]
        if not gone:
            return 0
        opened = [self._ranges[i] for i in gone]
        for i in reversed(gone):
            self._closed.pop(i).detach()
        self._recount()
        self._redraw(opened)
        return len(opened)

    @provisional("0.1")
    def open_all(self) -> int:
        return self.open(list(self._ranges))

    @provisional("0.1")
    def open_around(self, line: int) -> int:
        """Open every closed fold that hides LINE."""
        return self.open([f for f in self._ranges if f.first < line <= f.last])

    def _redraw(self, folds: Sequence[Fold]) -> None:
        """Have the lines of FOLDS sent again: they are shown, or hidden, now."""
        buffer = self.buffer
        if len(folds) > MAX_REDRAWN:
            buffer.invalidate_lines(min(f.first for f in folds), max(f.last for f in folds))
            return
        for fold in folds:
            buffer.invalidate_lines(fold.first, fold.last)

    def _views(self) -> list[View]:
        from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

        editor = _current.get(None)
        if editor is None:
            return []
        return [
            view
            for frame in editor.frames.values()
            for view in frame.views.values()
            if view.buffer is self.buffer
        ]

    def _move_cursors_out(self) -> None:
        """A selection end on a hidden line goes to the end of the first
        line of the fold that hides it (ENGINE 5.9, F4)."""
        buffer = self.buffer
        for view in self._views():
            for selection in view.selections:
                for end in (selection.anchor, selection.head):
                    line = buffer.line_of(end.pos)
                    if not self.hidden(line):
                        continue
                    at = bisect.bisect_right(self._hidden_starts, line) - 1
                    end.pos = buffer.line_end(self._hidden[at][0] - 1)

    def show_cursors(self) -> None:
        """Open every closed fold that has the head of a selection on one of
        its hidden lines (ENGINE 5.9, F4 and F5).  Run before a view of the
        buffer is brought up to date."""
        if not self._hidden:
            return
        buffer = self.buffer
        for view in self._views():
            for selection in view.selections:
                line = buffer.line_of(selection.head.pos)
                if self.hidden(line):
                    self.open_around(line)

    # -- keeping up with the text -----------------------------------------------------

    def _changed(self, change: Change) -> None:
        if not change.text_changed:
            # Everything is to be drawn again: a parse tree has arrived, or
            # the mode is another.  The ranges may be other ranges now.
            if self._starts is not None and not self._refreshing:
                if change.start == 0 and change.new_end >= len(self.buffer):
                    self._schedule()
            return
        first, removed, inserted = change.lines
        if self._ranges:
            # The lines that the edit touched, as they were numbered before
            # it.  A fold with one of its hidden lines among them is opened:
            # what was changed must be seen (F6).
            reach = first + removed if change.whole_lines else first + removed - 1
            touched = [f for f in self._ranges if reach > f.first and first <= f.last]
            if touched:
                wanted = set(touched)
                gone = [i for i, fold in enumerate(self._ranges) if fold in wanted]
                for i in reversed(gone):
                    self._closed.pop(i).detach()
                # Their lines are drawn again, from the first line of the
                # first of them: it has a closed fold's marks, and the lines
                # between it and the edit were hidden.  A line above the edit
                # has the number it had; those below are other lines now, so
                # everything down to the end is drawn.
                top = min(first, *(fold.first for fold in touched))
                last = self.buffer.line_count
                self.buffer.after_notify(lambda: self.buffer.invalidate_lines(top, last))
            self._recount()
        if self._starts is not None:
            if inserted != removed:
                delta = inserted - removed
                gone_to = first + removed
                self._starts = {
                    line if line < first else line + delta
                    for line in self._starts
                    if line < first or line >= gone_to
                }
            self._schedule()

    def _schedule(self) -> None:
        """Work the twists out again once the typing has paused."""
        from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

        self._stale = True
        editor: Editor | None = _current.get(None)
        if editor is None or editor.loop is None:
            return  # nothing to wait with: they are worked out when next asked for
        if self._timer is not None:
            self._timer.cancel()
        self._timer = editor.after(REFRESH_AFTER, self.refresh)

    @provisional("0.1")
    def refresh(self) -> None:
        """Work out again which lines start a range that can be folded, and
        have those whose twist is another now drawn again."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._stale = False
        buffer = self.buffer
        if buffer.line_count > MAX_LINES or buffer.syntax.parsing:
            # A large file's first parse is still running: reading the
            # indentation of every line meanwhile would hold up the thread
            # that the parse was taken off.  The twists are worked out when
            # the tree arrives, which has everything drawn again.
            new: set[int] = set()
        else:
            new = {fold.first for fold in buffer.syntax.folds()}
        old, self._starts = self._starts, new
        if old is None:
            return
        different = sorted(old ^ new)
        self._refreshing = True
        try:
            if len(different) > MAX_REDRAWN:
                buffer.invalidate_lines(different[0], different[-1])
            else:
                for line in different:
                    buffer.invalidate_lines(line, line)
        finally:
            self._refreshing = False

    def watch(self) -> None:
        """A view shows the buffer with the twists' column: have them worked out."""
        if self._starts is None:
            self.refresh()

    @provisional("0.1")
    def starts(self, line: int) -> bool:
        """Whether a range that can be folded starts on LINE, as last worked out."""
        if self._starts is None:
            return False
        if self._stale and self._timer is None:
            self.refresh()
        return line in self._starts

    # -- what a view shows ------------------------------------------------------------

    def decorate(self, number: int, line: list[Any], faces: FaceTable) -> None:
        """Add to LINE, which is line NUMBER as it was built, what its folds
        show: a twist in the gutter, and after the first line of a closed
        fold a mark that more is there."""
        closed = self.closed_at(number) is not None
        if not closed and not self.starts(number):
            return
        face = faces.id_for(FACE)
        attrs: dict[str, Any] = line[0]
        attrs.setdefault("gutter", {})[COLUMN] = [CLOSED if closed else OPEN, face]
        if closed:
            line[1].append([None, ELLIPSIS, face])


# -- for a buffer ------------------------------------------------------------------------------


@provisional("0.1")
def of(buffer: Buffer) -> Folds:
    """BUFFER's folds."""
    found = buffer.locals.get(_KEY)
    if not isinstance(found, Folds):
        found = buffer.locals[_KEY] = Folds(buffer)
    return found


def existing(buffer: Buffer) -> Folds | None:
    """BUFFER's folds, if anything has asked for them yet."""
    found = buffer.locals.get(_KEY)
    return found if isinstance(found, Folds) else None


def has_column(buffer: Buffer) -> bool:
    """Whether a window on BUFFER gets the twists' column: the option is on,
    and the buffer is code or a document."""
    from rig.modes import MarkupMode, ProgMode

    if not buffer.options.get("fold_gutter", True):
        return False
    return isinstance(buffer.mode, ProgMode | MarkupMode)


@provisional("0.1")
def fold_at(buffer: Buffer, line: int) -> Fold | None:
    """The innermost range that can be folded and holds LINE."""
    found: Fold | None = None
    for fold in buffer.syntax.folds():
        if fold.first > line:
            break
        if line <= fold.last:
            found = fold
    return found


@provisional("0.1")
def depths(folds: Sequence[Fold]) -> list[int]:
    """How deep each of FOLDS is, which are in order: 1 for a range that is
    inside no other."""
    found: list[int] = []
    inside: list[int] = []  # the last lines of the ranges that hold the place reached
    for fold in folds:
        while inside and inside[-1] < fold.first:
            inside.pop()
        inside.append(fold.last)
        found.append(len(inside))
    return found
