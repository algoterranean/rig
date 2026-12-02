"""Standard commands: Jupyter notebooks (doc/NOTEBOOKS.md)."""

from __future__ import annotations

from typing import Annotated

from rig.commands import Ask, command
from rig.editor import ed
from rig.errors import RigError
from rig.notebook import cells, render
from rig.notebook import notebook as notebooks
from rig.notebook.cells import KINDS, Cell
from rig.notebook.notebook import Notebook, Record
from rig.std.media import reopen
from rig.text.buffer import Buffer, after_save, buffer_killed

OUTPUT_BUFFER = "*notebook output*"


def _notebook(buffer: Buffer | None = None) -> Notebook:
    found = notebooks.of(buffer if buffer is not None else ed.buffer)
    if found is None:
        raise RigError("This buffer is not a notebook that is shown as cells")
    return found


def _cell_here(notebook: Notebook) -> tuple[int, Cell, Record | None]:
    """The cell that the primary cursor is in."""
    buffer = notebook.buffer
    assert buffer is not None
    view = ed.view
    line = buffer.line_of(view.cursor.pos) if view.buffer is buffer else 1
    index = notebook.cell_at(line)
    if index is None:
        raise RigError("There is no cell here")
    return index, notebook.cells()[index], notebook.record(index)


def _go(buffer: Buffer, line: int, offset: int = 0) -> None:
    """Put the cursor in LINE of BUFFER."""
    line = max(1, min(line, buffer.line_count))
    pos = buffer.position(line, min(offset, len(buffer.line_text(line))))
    ed.view.selections.set([(pos, pos)])


def _first_line(cell: Cell) -> int:
    """The line that the cursor is put on to be in CELL."""
    return cell.first if cell.last >= cell.first else cell.start


def _own_handle(notebook: Notebook, index: int, cell: Cell) -> str:
    """The handle on CELL's marker if it is the cell's own, and one that is
    new if the marker has none or has another cell's (doc/NOTEBOOKS.md N4)."""
    return cell.handle if notebook.record(index) is not None else notebook.new_cell(cell.kind)


def _marked(notebook: Notebook) -> tuple[int, Cell]:
    """The cell that the cursor is in, after the markers have been put in
    order for a cell command.  Text above the first marker is given a
    marker, so that a command finds every cell the same way.  A cell whose
    marker has the handle of a cell before it, which is what a cell copied
    as text has, is given a handle of its own.  A command that then moves
    or removes the first of the two would otherwise hand its outputs, its
    metadata and its `id` to the copy (doc/NOTEBOOKS.md N4)."""
    buffer = notebook.buffer
    assert buffer is not None
    _, cell, _ = _cell_here(notebook)
    if cell.marker == 0:
        buffer.insert(0, cells.marker("code", notebook.new_cell("code")) + "\n")
    for at in range(len(notebook.cells())):
        found = notebook.cells()[at]
        if found.marker and found.handle in notebook.records and notebook.record(at) is None:
            marker = cells.marker(found.kind, notebook.new_cell(found.kind))
            buffer.replace(buffer.line_start(found.marker), buffer.line_end(found.marker), marker)
    index, cell, _ = _cell_here(notebook)
    return index, cell


@command(name="notebook.as_json")
def as_json() -> None:
    """Show this notebook's file as the JSON that it is, in place of its
    cells.  What was changed must be saved first."""
    buffer = ed.buffer
    _notebook(buffer)
    if buffer.modified:
        raise RigError("Save the buffer first: the JSON that is shown is the file")
    reopen(buffer, as_text=True)


@command(name="notebook.view")
def view() -> None:
    """Show this file, a Jupyter notebook, as cells with their outputs, in
    place of its JSON.  The text must be saved first."""
    buffer = ed.buffer
    if notebooks.of(buffer) is not None:
        raise RigError("This notebook is shown as cells already")
    if buffer.file is None or buffer.file.suffix != ".ipynb":
        raise RigError("This is not the file of a notebook: its name does not end in .ipynb")
    if buffer.modified:
        raise RigError("Save the buffer first: what is shown is the file")
    if notebooks.of(reopen(buffer, as_text=False)) is None:
        raise RigError("This file cannot be shown as cells: *messages* says why")


@command(name="notebook.show_output")
def show_output() -> None:
    """Open the outputs of this cell as text in a buffer, where all of them
    can be read, searched and copied."""
    notebook = _notebook()
    _, _, record = _cell_here(notebook)
    text = render.plain(record.outputs) if record is not None else ""
    if not text:
        raise RigError("This cell has no output that is text")
    shown = ed.buffers.get(OUTPUT_BUFFER) or ed.buffers.new(OUTPUT_BUFFER)
    shown.read_only = False
    shown.replace(0, len(shown), text)
    shown.undo.clear()
    shown.saved_tick = shown.tick
    shown.read_only = True
    ed.show(shown, focus=True)


# -- the cell commands (doc/NOTEBOOKS.md section 7) ----------------------------------------
#
# Each is a change of text: a marker line put in, taken out or written again.
# Undo therefore needs nothing of its own, and a cell that comes back by undo
# finds its record by the handle on its marker.


@command(name="notebook.next_cell")
def next_cell() -> None:
    """Go to the first line of the next cell."""
    notebook = _notebook()
    index, _, _ = _cell_here(notebook)
    found = notebook.cells()
    if index + 1 >= len(found):
        raise RigError("This is the last cell")
    assert notebook.buffer is not None
    _go(notebook.buffer, _first_line(found[index + 1]))


@command(name="notebook.previous_cell")
def previous_cell() -> None:
    """Go to the first line of the cell before this one."""
    notebook = _notebook()
    index, _, _ = _cell_here(notebook)
    if index == 0:
        raise RigError("This is the first cell")
    assert notebook.buffer is not None
    _go(notebook.buffer, _first_line(notebook.cells()[index - 1]))


def _add(*, below: bool) -> None:
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        if not notebook.cells():
            buffer.insert(0, cells.marker("code", notebook.new_cell("code")) + "\n")
            _go(buffer, 2)
            return
        _, cell = _marked(notebook)
        line = cells.marker(cell.kind, notebook.new_cell(cell.kind))
        if below:
            buffer.insert(buffer.line_end(cell.end), "\n" + line + "\n")
            _go(buffer, cell.end + 2)
        else:
            buffer.insert(buffer.line_start(cell.start), line + "\n\n")
            _go(buffer, cell.start + 1)


@command(name="notebook.add_below")
def add_below() -> None:
    """Add an empty cell of the same kind below this one, and go to it."""
    _add(below=True)


@command(name="notebook.add_above")
def add_above() -> None:
    """Add an empty cell of the same kind above this one, and go to it."""
    _add(below=False)


@command(name="notebook.delete_cell")
def delete_cell() -> None:
    """Delete this cell.  Its text goes to the kill ring, marker and all, so
    that yanking it puts the cell back with its outputs."""
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        index, cell = _marked(notebook)
        start = buffer.line_start(cell.start)
        if cell.end < buffer.line_count:
            end = buffer.line_start(cell.end + 1)
        else:  # the last cell: the line break before it goes with it
            end = len(buffer)
            start = max(0, start - 1)
        # What is killed is whole lines, so that the cell can be yanked at
        # the start of the line that another cell begins on.  The line
        # break is the one between two cells.  The only cell has none: it
        # is killed as the text that it is, and comes back as it was.
        text = buffer[buffer.line_start(cell.start) : buffer.line_end(cell.end)]
        if (start, end) != (0, len(buffer)):
            text += "\n"
        ed.kill_ring.push([text], ed.frame, source="kill")
        buffer.delete(start, end)
    left = notebook.cells()
    if left:
        _go(buffer, _first_line(left[min(index, len(left) - 1)]))


def _move(step: int) -> None:
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        index, cell = _marked(notebook)
        found = notebook.cells()
        other = index + step
        if not 0 <= other < len(found):
            raise RigError("This is the first cell" if step < 0 else "This is the last cell")
        upper, lower = (found[other], cell) if step < 0 else (cell, found[other])
        line, offset = buffer.line_offset(ed.view.cursor.pos)
        within = line - cell.start
        start, end = buffer.line_start(upper.start), buffer.line_end(lower.end)
        upper_text = buffer[start : buffer.line_end(upper.end)]
        lower_text = buffer[buffer.line_start(lower.start) : end]
        buffer.replace(start, end, lower_text + "\n" + upper_text)
        moved = upper.start if step < 0 else upper.start + (lower.end - lower.start + 1)
    _go(buffer, moved + within, offset)


@command(name="notebook.move_up")
def move_up() -> None:
    """Exchange this cell with the one above it."""
    _move(-1)


@command(name="notebook.move_down")
def move_down() -> None:
    """Exchange this cell with the one below it."""
    _move(1)


@command(name="notebook.split_cell")
def split_cell() -> None:
    """Start a new cell of the same kind at the cursor: what is after the
    cursor is the new cell's, and the outputs stay with what is before it."""
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        _, cell = _marked(notebook)
        pos = ed.view.cursor.pos
        line = buffer.line_of(pos)
        if line < cell.first:
            raise RigError("Put the cursor in the source of the cell, below its marker")
        marker = cells.marker(cell.kind, notebook.new_cell(cell.kind))
        if pos == buffer.line_start(line):
            buffer.insert(pos, marker + "\n")
            _go(buffer, line + 1)
        else:
            buffer.insert(pos, "\n" + marker + "\n")
            _go(buffer, line + 2)


@command(name="notebook.join_cell")
def join_cell() -> None:
    """Join this cell with the next one.  The cell that is made has this
    cell's kind and outputs."""
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    index, _, _ = _cell_here(notebook)
    found = notebook.cells()
    if index + 1 >= len(found):
        raise RigError("This is the last cell: there is none to join it with")
    marker = found[index + 1].marker
    cursor = ed.view.cursor.pos
    if marker < buffer.line_count:
        buffer.delete(buffer.line_start(marker), buffer.line_start(marker + 1))
    else:  # a marker with nothing after it, at the end of the text
        buffer.delete(buffer.line_end(marker - 1), buffer.line_end(marker))
    ed.view.selections.set([(min(cursor, len(buffer)), min(cursor, len(buffer)))])


@command(name="notebook.set_kind")
def set_kind(kind: Annotated[str, Ask.choice("Kind of cell: ", list(KINDS))]) -> None:
    """Make this cell a code cell, a Markdown cell or a raw cell.  The
    outputs of a code cell are kept, and are shown if it is made code again."""
    if kind not in KINDS:
        raise RigError(f"A cell is one of {', '.join(KINDS)}, not {kind}")
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        index, cell = _marked(notebook)
        if cell.kind == kind:
            return
        line, offset = buffer.line_offset(ed.view.cursor.pos)
        marker = cells.marker(kind, _own_handle(notebook, index, cell))
        buffer.replace(buffer.line_start(cell.marker), buffer.line_end(cell.marker), marker)
    _go(buffer, line, offset)


@command(name="notebook.clear_output")
def clear_output() -> None:
    """Remove the outputs of this cell.  Undo does not bring them back."""
    notebook = _notebook()
    _, _, record = _cell_here(notebook)
    if record is None or not notebook.clear(record):
        raise RigError("This cell has no output")
    ed.update_frames()


@command(name="notebook.clear_all_outputs")
def clear_all_outputs() -> None:
    """Remove the outputs of every cell.  Undo does not bring them back."""
    notebook = _notebook()
    records = [notebook.record(index) for index in range(len(notebook.cells()))]
    cleared = sum(notebook.clear(record) for record in records if record is not None)
    if not cleared:
        raise RigError("No cell has an output")
    ed.message(f"Cleared the outputs of {cleared} cell{'s' if cleared != 1 else ''}")
    ed.update_frames()


@buffer_killed.add
def _killed(buffer: Buffer) -> None:
    found = notebooks.of(buffer)
    if found is not None:
        found.detach()


@after_save.add
def _saved(buffer: Buffer) -> None:
    found = notebooks.of(buffer)
    if found is not None:
        found.saved()
