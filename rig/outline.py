"""The symbols of a buffer for those that list them (ENGINE 5.9): the search
of everything, and the outline in the options sidebar (WORKSPACE 5.6).

`buf.syntax.symbols()` works the symbols out from a parse tree or from the
text.  Something that knows them better, as a language server will
(ALG-42), puts a function in `buffer.locals["symbols"]` that returns them,
and is asked first.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rig.stability import provisional
from rig.syntax.outline import Symbol, depth_of
from rig.text.buffer import Buffer, Change

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.window import Frame, View

SOURCE = "symbols"  # the name, among a buffer's locals, of a function that gives its symbols


@provisional("0.1")
def symbols_of(buffer: Buffer) -> list[Symbol]:
    """BUFFER's symbols, in the order of the text."""
    source: Any = buffer.locals.get(SOURCE)
    if callable(source):
        found: Any = source()
        return list(found)
    return buffer.syntax.symbols()


def described(buffer: Buffer, symbols: list[Symbol], index: int) -> str:
    """What is said of the symbol at INDEX beside its name: its kind, what
    it is inside, and its line."""
    symbol = symbols[index]
    line = buffer.line_of(symbol.at)
    # A conversation's tool call is of a kind of its own (doc/CONSISTENCY.md stage 5).
    kind = "tool call" if symbol.kind.startswith("tool-") else symbol.kind
    if symbol.parent is not None:
        return f"{kind} in {symbols[symbol.parent].name}, line {line}"
    return f"{kind}, line {line}"


@provisional("0.1")
def go_to(view: View, pos: int) -> None:
    """Put VIEW's cursor at POS, where a symbol's name is, leaving an entry
    in its jump list and showing the place."""
    buffer = view.buffer
    pos = buffer.clamp(pos)
    view.jumps.push(buffer, view.cursor.pos)
    view.selections.extending = False
    view.selections.keep_primary()
    view.selections.primary.select(pos, pos)
    view.reveal(pos, "center")


# -- the outline in the options sidebar (WORKSPACE 5.6) ----------------------------------------

REFRESH_AFTER = 0.3  # seconds after the last edit
MAX_ROWS = 2000  # of one buffer: a longer outline is cut short

_KEY = "_outline"


class _Outlined:
    """What is kept for one buffer whose outline is on show."""

    def __init__(self, editor: Editor, buffer: Buffer) -> None:
        self.editor = editor
        self.buffer = buffer
        self.symbols: list[Symbol] = []
        # What a frontend is sent for each: [name, kind, depth, first line, last line].
        self.rows: list[list[Any]] = []
        self.version = 0  # goes up each time the symbols are read
        self.stale = False  # the text has changed since they were read
        self._timer: Any = None
        self.read()
        buffer.add_listener(self._changed)

    def read(self) -> None:
        """Read the symbols again."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self.stale = False
        buffer = self.buffer
        # Nothing is listed while a large file's first parse is running: the
        # symbols are read when the tree arrives, which changes every line.
        symbols = [] if buffer.syntax.parsing else symbols_of(buffer)[:MAX_ROWS]
        rows = [
            [
                symbol.name,
                symbol.kind,
                depth_of(symbols, index),
                buffer.line_of(symbol.start),
                buffer.line_of(symbol.end),
            ]
            for index, symbol in enumerate(symbols)
        ]
        self.symbols = symbols
        if rows != self.rows or self.version == 0:
            self.rows = rows
            self.version += 1
            self.editor.update_frames()

    def _changed(self, change: Change) -> None:
        whole = change.start == 0 and change.new_end >= len(self.buffer)
        if not change.text_changed and not whole:
            return  # a redraw of some lines: the symbols are what they were
        self.stale = True
        # Not at every key: once the typing has paused.
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self.editor.loop is not None:
            self._timer = self.editor.after(REFRESH_AFTER, self._paused)

    def _paused(self) -> None:
        self._timer = None
        # Read only for an outline that is on show.  One that is not is read
        # when it is next asked for.
        for frame in self.editor.frames.values():
            if stamp(frame, read=False) is not None and _view(frame).buffer is self.buffer:
                self.read()
                return

    @property
    def waiting(self) -> bool:
        """Whether the symbols are to be read again when the typing has paused."""
        return self._timer is not None


def _outlined(editor: Editor, buffer: Buffer) -> _Outlined:
    found = buffer.locals.get(_KEY)
    if not isinstance(found, _Outlined):
        found = buffer.locals[_KEY] = _Outlined(editor, buffer)
    return found


def _view(frame: Frame) -> View:
    from rig import workbench

    return workbench.described_view(frame)


def shown(frame: Frame) -> bool:
    """Whether FRAME shows its outline: the options sidebar is shown, and
    the outline is not folded under its heading (WORKSPACE 5.6)."""
    options = frame.regions.get("options", {})
    return bool(options.get("shown")) and not options.get("outline_folded")


def stamp(frame: Frame, *, read: bool = True) -> Any:
    """What the outline of FRAME was made from, or None while it is not on
    show or the frontend draws none: the outline is sent again when this is
    different."""
    if not frame.draws_workbench or not shown(frame):
        return None
    view = _view(frame)
    state = _outlined(frame.editor, view.buffer)
    if read and state.stale and not state.waiting:
        state.read()  # it changed while its outline was not on show
    return (view.id, view.buffer.name, id(state), state.version)


def describe(frame: Frame) -> dict[str, Any] | None:
    """The outline of FRAME as a frontend is sent it (WORKSPACE 6): the
    symbols of the buffer in the window that the status bar describes."""
    if not shown(frame):
        return None
    view = _view(frame)
    state = _outlined(frame.editor, view.buffer)
    return {"view": view.id, "name": view.buffer.name, "symbols": state.rows}


def choose(frame: Frame, index: int, name: str | None = None) -> None:
    """The user chose the row at INDEX of FRAME's outline, which reads
    NAME: go to that symbol.  The symbols are read again first if the text
    has changed since, and the row is then the nearest one of that name."""
    view = _view(frame)
    state = _outlined(frame.editor, view.buffer)
    if state.stale:
        state.read()
    symbols = state.symbols
    if not symbols:
        return
    if not 0 <= index < len(symbols) or (name is not None and symbols[index].name != name):
        named = [i for i, symbol in enumerate(symbols) if symbol.name == name]
        if not named:
            return
        index = min(named, key=lambda i: abs(i - index))
    go_to(view, symbols[index].at)
    if frame.focus is not view and view.id in frame.views:
        frame.focus_view(view)
