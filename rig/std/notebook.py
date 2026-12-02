"""Standard commands: Jupyter notebooks (doc/NOTEBOOKS.md)."""

from __future__ import annotations

import weakref
from pathlib import Path
from typing import Annotated, Any

from rig.commands import Ask, command
from rig.completion import Candidate
from rig.editor import ed
from rig.errors import Quit, RigError
from rig.hooks import post_command
from rig.keymap import Keymap
from rig.notebook import ansi, cells, kernelspec, render
from rig.notebook import format as format_module
from rig.notebook import kernel as kernel_module
from rig.notebook import notebook as notebooks
from rig.notebook.cells import KINDS, Cell
from rig.notebook.kernel import Runner
from rig.notebook.kernelspec import Spec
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
    notebook.sweep()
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
    notebook.sweep()
    ed.update_frames()


# -- running (doc/NOTEBOOKS.md section 8) ----------------------------------------------------


def _roots(notebook: Notebook) -> list[Path]:
    """Where the environments of a notebook are likely to be: its project
    and its own directory."""
    frame = ed.frame
    root = frame.workspace.root if frame is not None else None
    found = [root] if root is not None else []
    if notebook.path.parent not in found:
        found.append(notebook.path.parent)
    return found


def _kernels(notebook: Notebook) -> list[Spec]:
    """The kernels that are installed, with the one that the notebook names first."""
    named = (format_module.obj(notebook.metadata.get("kernelspec")) or {}).get("name")
    found = kernelspec.find(_roots(notebook))
    return kernelspec.choose(found, named if isinstance(named, str) else "")


def _kernel_labels() -> list[str]:
    return [spec.label() for spec in _kernels(_notebook())]


def _writable(notebook: Notebook) -> None:
    """Refuse, before anything is started or changed, to run cells in a
    notebook that is read-only: a run replaces outputs, which undo does
    not bring back, and the choice of a kernel is written to the notebook."""
    assert notebook.buffer is not None
    notebook.buffer.check_writable()


def _runner(notebook: Notebook) -> Runner:
    if notebook.runner is None:
        notebook.runner = Runner(notebook)
    return notebook.runner


async def _with_kernel(notebook: Notebook) -> Runner:
    """The runner of NOTEBOOK with a kernel that is started or starting.
    The first time, the kernel is the one that was chosen for the file
    before, or the one that the user now chooses."""
    runner = _runner(notebook)
    if runner.kernel is None:
        spec = kernel_module.remembered(notebook.path)
        if spec is not None:
            runner.start(spec)
        else:
            await ed.dispatcher.call(ed.frame, "notebook.select_kernel", [])
        if runner.kernel is None:
            raise RigError("No kernel was chosen")
    elif runner.kernel.state == "dead":
        runner.restart()
    return runner


def _code_record(notebook: Notebook, index: int) -> Record | None:
    """The record of the cell at INDEX if it is a code cell, after its
    marker has been given a handle of its own if it had none (N4)."""
    cell = notebook.cells()[index]
    if cell.kind != "code":
        return None
    record = notebook.record(index)
    if record is None:
        buffer = notebook.buffer
        assert buffer is not None
        handle = notebook.new_cell("code")
        marker = cells.marker("code", handle)
        if cell.marker == 0:  # text above the first marker
            buffer.insert(0, marker + "\n")
        else:
            buffer.replace(buffer.line_start(cell.marker), buffer.line_end(cell.marker), marker)
        record = notebook.records[handle]
    return record


def _code_records(notebook: Notebook, stop: int | None = None) -> list[Record]:
    """The records of the code cells, of those before the cell at STOP if it is given."""
    count = len(notebook.cells()) if stop is None else stop
    found = [_code_record(notebook, index) for index in range(count)]
    return [record for record in found if record is not None]


@command(name="notebook.select_kernel")
def select_kernel(
    kernel: Annotated[str, Ask.choice("Kernel for this notebook: ", _kernel_labels)],
) -> None:
    """Choose the kernel that runs this notebook, and start it.  The choice
    is kept for the file, and written to the notebook as Jupyter writes it.
    A kernel that was running for the notebook is stopped."""
    notebook = _notebook()
    _writable(notebook)
    spec = next((spec for spec in _kernels(notebook) if kernel in (spec.label(), spec.name)), None)
    if spec is None and kernel:
        spec = kernelspec.load(Path(kernel).expanduser())  # the directory of a specification
    if spec is None:
        raise RigError(f"No kernel is called {kernel}: install ipykernel to have one for Python")
    notebook.set_kernelspec(spec.name, spec.display_name, spec.language)
    kernel_module.remember(notebook.path, spec)
    _runner(notebook).start(spec)
    ed.message(f"Starting the kernel {spec.label()}")


@command(name="notebook.run_cell")
async def run_cell() -> None:
    """Run this cell.  Its outputs are shown below it as they arrive.  The
    first run asks which kernel to use."""
    notebook = _notebook()
    _writable(notebook)
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        index, _ = _marked(notebook)
        record = _code_record(notebook, index)
    if record is None:
        raise RigError("This is not a code cell")
    (await _with_kernel(notebook)).run([record])


@command(name="notebook.run_and_advance")
async def run_and_advance() -> None:
    """Run this cell and go to the next one.  After the last cell a new one is added."""
    notebook = _notebook()
    _writable(notebook)
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        index, _ = _marked(notebook)
        record = _code_record(notebook, index)
    if index + 1 < len(notebook.cells()):
        _go(buffer, _first_line(notebook.cells()[index + 1]))
    else:
        _add(below=True)
    if record is not None:
        (await _with_kernel(notebook)).run([record])


@command(name="notebook.run_all")
async def run_all() -> None:
    """Run every code cell, from the first.  An error stops the cells after it."""
    notebook = _notebook()
    _writable(notebook)
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        records = _code_records(notebook)
    if not records:
        raise RigError("This notebook has no code cell")
    (await _with_kernel(notebook)).run(records)


@command(name="notebook.run_above")
async def run_above() -> None:
    """Run every code cell above this one."""
    notebook = _notebook()
    _writable(notebook)
    buffer = notebook.buffer
    assert buffer is not None
    with buffer.undo.group():
        index, _ = _marked(notebook)
        records = _code_records(notebook, index)
    if not records:
        raise RigError("No code cell is above this one")
    (await _with_kernel(notebook)).run(records)


def _started(notebook: Notebook) -> Runner:
    runner = notebook.runner
    if runner is None or runner.kernel is None:
        raise RigError("This notebook has no kernel: a run starts one")
    return runner


@command(name="notebook.interrupt")
def interrupt() -> None:
    """Interrupt the kernel: the cell that runs is stopped, and the cells
    that wait are not run."""
    _started(_notebook()).interrupt()


@command(name="notebook.restart")
def restart() -> None:
    """Stop the kernel and start it again.  Everything that the cells
    defined is gone; the outputs stay."""
    runner = _started(_notebook())
    runner.restart()
    ed.message(f"Starting the kernel {runner.kernel.name if runner.kernel else ''} again")


@command(name="notebook.answer_input")
async def answer_input(notebook: str = "") -> None:
    """Answer the kernel's request for a line of input.  The request opens
    this prompt by itself; the command opens it again after it was closed.
    NOTEBOOK is the file of the notebook whose kernel asks.  Without it the
    notebook is this buffer's, or else the first that waits."""
    asking = [
        found.runner
        for found in (notebooks.of(buffer) for buffer in [ed.buffer, *ed.buffers])
        if found is not None and found.runner is not None and found.runner.asking is not None
    ]
    if notebook:
        asking = [runner for runner in asking if str(runner.notebook.path) == notebook]
    if not asking:
        raise RigError("No kernel is waiting for input")
    runner = asking[0]
    request = runner.asking
    assert request is not None
    try:
        value = await ed.minibuffer.read(request["prompt"] or "Input: ", masked=request["password"])
    except Quit:
        ed.message(
            "The kernel still waits for input: notebook.answer_input answers it, "
            "and notebook.interrupt stops the cell"
        )
        raise
    if runner.asking is request:
        runner.answer(value)


# -- completion and help from the kernel (doc/NOTEBOOKS.md section 8) ------------------------
#
# The list and the text are shown in the frame's popup, as a language
# server's are (doc/LSP.md 7).  The kernel knows what the cells that were run
# have defined, which a program that only reads the text cannot.

# Seconds that a question to the kernel waits for its answer.
ASK_SECONDS = 5.0
COMPLETION = "notebook-completion"  # the owner of the popup of the kernel's candidates
HELP = "notebook-help"  # and of the popup of what the kernel knows of a name
HELP_LINES = 40

completion_keymap = Keymap("notebook-completion")
for _key, _name in (
    ("<down>", "notebook.complete.next"),
    ("C-n", "notebook.complete.next"),
    ("<up>", "notebook.complete.previous"),
    ("C-p", "notebook.complete.previous"),
    ("<return>", "notebook.complete.accept"),
    ("<tab>", "notebook.complete.accept"),
    ("<escape>", "notebook.complete.cancel"),
    ("C-g", "notebook.complete.cancel"),
):
    completion_keymap.bind(_key, _name)

# Commands that change what has been typed of the name: the list is narrowed.
TYPING = ("self_insert", "delete_backward_char", "insert_text")
LIST_COMMANDS = (
    "notebook.complete",
    "notebook.complete.next",
    "notebook.complete.previous",
    "notebook.complete.accept",
    "notebook.complete.cancel",
)


class _Completing:
    """The list of the kernel's candidates, while it is shown in a view."""

    def __init__(self, view: Any, anchor: int, end: int, matches: list[tuple[str, str]]) -> None:
        buffer: Buffer = view.buffer
        self.view = view
        self.buffer = buffer
        # Where what is being completed starts.  Text typed there stays after it.
        self.anchor = buffer.marker(anchor)
        # Where it ends.  The kernel may say that the name goes on after the
        # cursor: a candidate that is taken replaces that part too.
        self.end = buffer.marker(end)
        self.matches = matches  # each (the text, what the kernel says that it is)
        self.shown: list[tuple[str, str]] = []
        self.popup: Any = None


# The list of each view that has one.  Evaluating this module again must not lose it.
_completing: weakref.WeakKeyDictionary[Any, _Completing] = (
    globals().get("_completing") or weakref.WeakKeyDictionary()
)


def _close_completion(view: Any) -> None:
    session = _completing.pop(view, None)
    if session is None:
        return
    popup, session.popup = session.popup, None
    if popup is not None:
        view.frame.hide_popup(popup)
    session.anchor.detach()
    session.end.detach()


def _show_candidates(session: _Completing) -> None:
    """Show the candidates that begin with what is typed, or close the list
    if none does, or if the only one is what is typed already."""
    view = session.view
    typed = session.buffer[session.anchor.pos : view.cursor.pos]
    session.shown = [match for match in session.matches if match[0].startswith(typed)]
    if not session.shown or [match[0] for match in session.shown] == [typed]:
        _close_completion(view)
        return
    items = [Candidate(text, note) for text, note in session.shown]
    popup = session.popup
    if popup is None or view.frame.popup is not popup:
        session.popup = view.frame.show_popup(
            view, session.anchor.pos, items, 0, keymap=completion_keymap, owner=COMPLETION
        )
    else:
        popup.items = items
        popup.selected = 0
        view.frame.popup_changed()


def _asked_about(notebook: Notebook) -> tuple[Runner, str, int, int]:
    """What a question to the kernel is about: the runner that asks it, the
    text of the cell that the cursor is in, the place of the cursor in that
    text, and where that text starts in the buffer."""
    runner = _started(notebook)
    buffer = notebook.buffer
    assert buffer is not None
    _, cell, _ = _cell_here(notebook)
    cursor = ed.view.cursor.pos
    if cell.kind != "code":
        raise RigError("This is not a code cell")
    if buffer.line_of(cursor) < cell.first:
        raise RigError("The cursor is on the marker of the cell, not in its text")
    base = buffer.line_start(cell.first)
    return runner, cell.source, cursor - base, base


@command(name="notebook.complete")
async def complete() -> None:
    """List the kernel's completions of the name at the cursor.  The kernel
    knows what the cells that were run have defined.  Typing narrows the
    list, `<return>` and `<tab>` take the chosen one, and `<escape>` closes it."""
    view = ed.view
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    runner, code, place, base = _asked_about(notebook)
    _close_completion(view)
    tick, cursor = buffer.tick, view.cursor.pos
    answer = await runner.ask("complete", code, place, timeout=ASK_SECONDS)
    if buffer.changed_since(tick) or view.buffer is not buffer or view.cursor.pos != cursor:
        return  # the answer is about text that is no longer there
    kinds: dict[str, str] = {}
    for item in format_module.array(answer.get("types")) or []:
        found = format_module.obj(item) or {}
        kind = found.get("type")
        if isinstance(kind, str) and not kind.startswith("<"):
            kinds[str(found.get("text", ""))] = kind
    matches = [
        (text, kinds.get(text, ""))
        for text in format_module.array(answer.get("matches")) or []
        if isinstance(text, str) and text
    ]
    start = answer.get("start")
    if not isinstance(start, int) or not 0 <= start <= place:
        start = place
    # The name may go on after the cursor, to the end of the line at most.
    end = answer.get("end")
    if not isinstance(end, int) or end < place:
        end = place
    end = min(base + end, buffer.line_end(buffer.line_of(cursor)))
    if not matches:
        raise RigError("The kernel has no completion here")
    session = _completing[view] = _Completing(view, base + start, end, matches)
    _show_candidates(session)
    if view not in _completing:
        ed.message("The kernel has no other completion here")


def _move_choice(delta: int) -> None:
    session = _completing.get(ed.view)
    if session is not None and session.popup is not None and session.shown:
        session.popup.selected = (session.popup.selected + delta) % len(session.shown)
        ed.view.frame.popup_changed()


@command(name="notebook.complete.next")
def complete_next() -> None:
    """Choose the next of the kernel's completions."""
    _move_choice(1)


@command(name="notebook.complete.previous")
def complete_previous() -> None:
    """Choose the completion before this one."""
    _move_choice(-1)


@command(name="notebook.complete.cancel")
def complete_cancel() -> None:
    """Close the list of the kernel's completions, and take none."""
    _close_completion(ed.view)


@command(name="notebook.complete.accept")
def complete_accept() -> None:
    """Put the chosen completion in place of what was typed of the name."""
    view = ed.view
    session = _completing.get(view)
    if session is None or session.popup is None:
        return
    at = int(session.popup.selected)
    text = session.shown[at][0] if 0 <= at < len(session.shown) else ""
    start = session.anchor.pos
    end = max(view.cursor.pos, session.end.pos)
    _close_completion(view)
    if not text:
        return
    buffer: Buffer = view.buffer
    buffer.replace(start, end, text)
    view.selections.set([(start + len(text), start + len(text))])


@post_command.add
def _watch_completion(command: Any) -> None:
    """After each command: narrow the list if the command typed, and close
    it if the command did anything else."""
    if not _completing:
        return
    frame = ed.frame
    name = getattr(command, "name", "")
    for view, session in list(_completing.items()):
        buffer = session.buffer
        cursor = view.cursor.pos
        anchor = session.anchor.pos
        if (
            view.frame is not frame
            or frame.focus is not view
            or view.buffer is not buffer
            or frame.popup is not session.popup
            or name not in (*TYPING, *LIST_COMMANDS)
            or cursor < anchor
            or buffer.line_of(cursor) != buffer.line_of(anchor)
        ):
            _close_completion(view)
        elif name in TYPING:
            _show_candidates(session)


@command(name="notebook.help")
async def kernel_help() -> None:
    """Show what the kernel knows of the name at the cursor, in a popup
    there: its signature, its documentation and its type."""
    view = ed.view
    notebook = _notebook()
    buffer = notebook.buffer
    assert buffer is not None
    runner, code, place, _ = _asked_about(notebook)
    tick, cursor = buffer.tick, view.cursor.pos
    answer = await runner.ask("inspect", code, place, timeout=ASK_SECONDS)
    if buffer.changed_since(tick) or view.buffer is not buffer or view.cursor.pos != cursor:
        return
    said = ansi.strip(str(answer.get("text") or "")).strip("\n")
    if not answer.get("found") or not said:
        raise RigError("The kernel knows nothing of this place")
    lines = said.split("\n")
    if len(lines) > HELP_LINES:
        lines = [*lines[:HELP_LINES], "…"]
    view.frame.show_popup(view, cursor, [], -1, doc="\n".join(lines), owner=HELP)


@post_command.add
def _close_help(command: Any) -> None:
    """Any command but `notebook.help` closes what it showed."""
    frame = ed.frame
    popup = frame.popup if frame is not None else None
    if frame is None or popup is None or popup.owner != HELP:
        return
    if getattr(command, "name", "") != "notebook.help":
        frame.hide_popup(popup)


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
