"""Standard commands: Jupyter notebooks (doc/NOTEBOOKS.md)."""

from __future__ import annotations

from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.notebook import notebook as notebooks
from rig.notebook import render
from rig.notebook.cells import Cell
from rig.notebook.notebook import Notebook, Record
from rig.text.buffer import Buffer, buffer_killed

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
    line = buffer.line_of(ed.window.cursor.pos) if ed.window.buffer is buffer else 1
    index = notebook.cell_at(line)
    if index is None:
        raise RigError("There is no cell here")
    return index, notebook.cells()[index], notebook.record(index)


def _reopen(buffer: Buffer, *, as_text: bool) -> None:
    """Show BUFFER's file the other way, in every window that shows it."""
    file = buffer.file
    assert file is not None
    windows = [w for frame in ed.frames.values() for w in frame.windows() if w.buffer is buffer]
    ed.buffers.kill(buffer)
    again = ed.buffers.visit(file, as_text=as_text)
    for window in windows:
        window.show(again)
    if not windows:
        ed.show(again, focus=True)
    ed.update_frames()


@command(name="notebook.as_json")
def as_json() -> None:
    """Show this notebook's file as the JSON that it is, in place of its
    cells.  What was changed must be saved first."""
    buffer = ed.buffer
    _notebook(buffer)
    if buffer.modified:
        raise RigError("Save the buffer first: the JSON that is shown is the file")
    _reopen(buffer, as_text=True)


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
    _reopen(buffer, as_text=False)
    if notebooks.of(ed.buffer) is None:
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


@buffer_killed.add
def _killed(buffer: Buffer) -> None:
    found = notebooks.of(buffer)
    if found is not None:
        found.detach()
