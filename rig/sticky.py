"""Sticky scroll (ENGINE 4.3, FRONTEND 5.7): the scopes of a buffer, of
which a frontend pins the first lines at the top of a window.

A scope is a symbol that covers more than one line.  The engine sends the
scopes and the frontend chooses the rows, because the frontend scrolls
without asking.

The scopes need every symbol of the buffer.  They are worked out when a view
first asks for them and again a moment after the last edit, and in between
they keep their lines by counting the lines that edits add and remove, as
the twists of the folds do (`rig/folding.py`).
"""

from __future__ import annotations

import bisect
from typing import TYPE_CHECKING, Any

from rig.options import Option
from rig.stability import provisional
from rig.text.buffer import Buffer, Change

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.syntax.outline import Symbol
    from rig.window import View

Option(
    "sticky_scroll",
    bool,
    True,
    "Whether a window that is scrolled into a function, a class or a section keeps "
    "the line that opens it at the top, with the lines of what it is inside.",
    project=True,
    group="Editor",
)
Option(
    "sticky_scroll_lines",
    int,
    5,
    "The most lines that sticky scroll keeps at the top of a window.",
    minimum=1,
    maximum=20,
    project=True,
    group="Editor",
)

FACE = "sticky"  # the ground of the pinned rows
REFRESH_AFTER = 0.3  # seconds after the last edit
# A buffer of more lines than this has no scopes: its symbols are too many
# to read at a pause in the typing.
MAX_LINES = 50_000

_KEY = "_scopes"

# (first line, last line, depth): the first is the line of the scope's name.
Scope = tuple[int, int, int]


def scopes_of(buffer: Buffer, symbols: list[Symbol]) -> list[Scope]:
    """The scopes that SYMBOLS, which are BUFFER's, make: those that cover
    more than one line, in the order of their first lines, an outer one
    before those inside it, and one at most for each first line."""
    spans: dict[int, int] = {}
    for symbol in symbols:
        first = buffer.line_of(symbol.at)
        last = buffer.line_of(symbol.end)
        if last > first and symbol.end == buffer.line_start(last):
            last -= 1  # it ends with the line break before LAST
        if last > first and last > spans.get(first, 0):
            spans[first] = last  # of two that start on one line, the longer
    found: list[Scope] = []
    inside: list[int] = []  # the last lines of the scopes that hold the place reached
    for first in sorted(spans):
        while inside and inside[-1] < first:
            inside.pop()
        inside.append(spans[first])
        found.append((first, spans[first], len(inside)))
    return found


def moved(scopes: list[Scope], first: int, removed: int, inserted: int) -> list[Scope]:
    """SCOPES after an edit that made the REMOVED lines at FIRST into
    INSERTED lines.  A scope whose first line was among them is gone until
    the symbols are read again, and one that ended among them ends with them."""
    if removed == inserted:
        return scopes
    delta = inserted - removed
    gone_to = first + removed
    kept: list[Scope] = []
    for start, end, depth in scopes:
        if first <= start < gone_to:
            continue
        if start >= gone_to:
            start += delta
        if end >= gone_to:
            end += delta
        elif end >= first:
            end = max(start, first + inserted - 1)
        if end > start:
            kept.append((start, end, depth))
    return kept


@provisional("0.1")
class Scopes:
    """The scopes of one buffer."""

    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        self._found: list[Scope] | None = None  # None until a view has asked
        self._firsts: list[int] = []
        self._stale = False
        self._timer: Any = None
        buffer.add_listener(self._changed)

    def _changed(self, change: Change) -> None:
        if self._found is None:
            return
        if not change.text_changed:
            # A redraw of some lines.  When it is of every line, a parse tree
            # has arrived or the mode is another, and the symbols may be others.
            if change.start == 0 and change.new_end >= len(self.buffer):
                self._schedule()
            return
        first, removed, inserted = change.lines
        if not change.whole_lines:
            # The line that the edit began on is still there, and so is a
            # scope that starts on it: the lines after it are what came and went.
            first, removed, inserted = first + 1, removed - 1, inserted - 1
        self._set(moved(self._found, first, removed, inserted))
        self._schedule()

    def _set(self, found: list[Scope]) -> None:
        self._found = found
        self._firsts = [first for first, _, _ in found]

    def _schedule(self) -> None:
        """Read the symbols again once the typing has paused."""
        from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

        self._stale = True
        editor: Editor | None = _current.get(None)
        if editor is None or editor.loop is None:
            return  # nothing to wait with: they are read when next asked for
        if self._timer is not None:
            self._timer.cancel()
        self._timer = editor.after(REFRESH_AFTER, self._paused)

    def _paused(self) -> None:
        from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

        self._timer = None
        before = self._found
        self.refresh()
        editor: Editor | None = _current.get(None)
        if editor is not None and self._found != before:
            editor.update_frames()  # the views send the scopes again

    @provisional("0.1")
    def refresh(self) -> None:
        """Read the symbols of the buffer again."""
        from rig import outline

        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._stale = False
        buffer = self.buffer
        if buffer.line_count > MAX_LINES or buffer.syntax.parsing:
            # While a large file's first parse runs, nothing is read: the
            # tree's arrival has every line drawn again, and they are read then.
            self._set([])
        else:
            self._set(scopes_of(buffer, outline.symbols_of(buffer)))

    @provisional("0.1")
    def all(self) -> list[Scope]:
        """Every scope of the buffer, as last worked out."""
        if self._found is None or (self._stale and self._timer is None):
            self.refresh()
        return list(self._found or ())

    @provisional("0.1")
    def overlapping(self, first: int, last: int) -> list[Scope]:
        """The scopes that have a line among FIRST to LAST: those inside
        that range and those that enclose it."""
        if self._found is None or (self._stale and self._timer is None):
            self.refresh()
        found = self._found or []
        upto = bisect.bisect_right(self._firsts, last)
        return [scope for scope in found[:upto] if scope[1] >= first]


@provisional("0.1")
def of(buffer: Buffer) -> Scopes:
    """BUFFER's scopes."""
    found = buffer.locals.get(_KEY)
    if not isinstance(found, Scopes):
        found = buffer.locals[_KEY] = Scopes(buffer)
    return found


@provisional("0.1")
def limit(view: View) -> int:
    """The most rows that a frontend may pin in VIEW, or 0 where sticky
    scroll is off: by the option, for a buffer that is neither code nor a
    document, in a view that shows a preview or a media file, and in the two
    sides of a comparison (FRONTEND 5.7)."""
    from rig.modes import MarkupMode, ProgMode

    buffer = view.buffer
    if not buffer.options.get("sticky_scroll", True):
        return 0
    if not isinstance(buffer.mode, ProgMode | MarkupMode):
        return 0
    if buffer.media is not None or view.preview:
        return 0
    diff: Any = view.frame.diff
    if diff is not None and diff.side(view) is not None:
        return 0
    return max(0, int(buffer.options.get("sticky_scroll_lines", 5)))


def name_on(buffer: Buffer, line: int) -> int:
    """Where a press on the pinned row of LINE goes: the name of the symbol
    that is named on that line, or the line's first character that is not a blank."""
    from rig import outline

    start, end = buffer.line_start(line), buffer.line_end(line)
    for symbol in outline.symbols_of(buffer):
        if start <= symbol.at <= end:
            return symbol.at
    text = buffer.store.slice(start, end)
    return start + len(text) - len(text.lstrip())
