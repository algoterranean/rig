"""Standard commands: folding ranges of the text away (ENGINE 5.9)."""

from __future__ import annotations

from typing import Annotated

from rig import folding
from rig.commands import Prefix, command
from rig.editor import ed
from rig.errors import RigError
from rig.text.buffer import Buffer


def toggle_line(buffer: Buffer, line: int, *, starting: bool = False) -> bool | None:
    """Open the closed fold that LINE is the first line of, or close the
    innermost range that holds LINE: with STARTING, only one that starts on
    it.  True if a fold was closed, False if one was opened, None if there
    was nothing to fold."""
    folds = folding.of(buffer)
    closed = [fold for fold in folds.closed if fold.first == line]
    if closed:
        folds.open(closed)
        return False
    found = folding.fold_at(buffer, line)
    if found is None or (starting and found.first != line):
        return None
    folds.close([found])
    return True


@command(name="fold.toggle")
def toggle() -> None:
    """Fold away the innermost range that the cursor is in (a function, a
    block, a section), or open the closed fold that the cursor is on."""
    view = ed.view
    buffer = view.buffer
    done = toggle_line(buffer, buffer.line_of(view.cursor.pos))
    if done is None:
        raise RigError("Nothing to fold here")


@command(name="fold.close_all")
def close_all() -> None:
    """Fold away everything that can be folded, the ranges inside others too."""
    buffer = ed.buffer
    found = buffer.syntax.folds()
    if not found:
        raise RigError("Nothing to fold in this buffer")
    folding.of(buffer).close(found)


@command(name="fold.open_all")
def open_all() -> None:
    """Open every closed fold of the buffer."""
    folds = folding.existing(ed.buffer)
    if folds is None or not folds.open_all():
        ed.message("Nothing is folded")


@command(name="fold.close_to_level")
def close_to_level(n: Annotated[int, Prefix()] = 1) -> None:
    """Fold away every range that is N deep or deeper, and open those above:
    with 1, or no prefix argument, everything at the top is closed; with 2,
    each class is open and its methods are closed."""
    buffer = ed.buffer
    found = buffer.syntax.folds()
    if not found:
        raise RigError("Nothing to fold in this buffer")
    level = max(1, n)
    wanted = [
        fold for fold, depth in zip(found, folding.depths(found), strict=True) if depth >= level
    ]
    folds = folding.of(buffer)
    keep = set(wanted)
    folds.open([fold for fold in folds.closed if fold not in keep])
    folds.close(wanted)
