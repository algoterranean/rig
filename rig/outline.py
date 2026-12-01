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
from rig.syntax.outline import Symbol

if TYPE_CHECKING:
    from rig.text.buffer import Buffer
    from rig.window import View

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
    if symbol.parent is not None:
        return f"{symbol.kind} in {symbols[symbol.parent].name}, line {line}"
    return f"{symbol.kind}, line {line}"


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
