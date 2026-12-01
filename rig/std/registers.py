"""Standard commands: registers, and choosing from them (ENGINE 7.6)."""

from __future__ import annotations

from typing import Annotated, Any

from rig.clipboard import Entry
from rig.commands import Ask, command
from rig.completion import Candidate
from rig.editor import ed
from rig.errors import Quit, RigError
from rig.keymap import Keymap
from rig.minibuffer import Minibuffer, MinibufferMode
from rig.registers import Position
from rig.std.editing import insert_entry
from rig.std.killring import PLACE, ROW, RULE, Chooser
from rig.window import View

AROUND = (3, 8)  # lines before and after a position that its preview shows


def _there(position: Position) -> bool:
    """True if the buffer of POSITION is still one of the editor's."""
    return ed.buffers.get(position.buffer.name) is position.buffer


def _where(position: Position) -> str:
    buffer = position.buffer
    return f"{buffer.name}:{buffer.line_of(position.pos)}"


@command(name="register.copy")
def register_copy(register: Annotated[str, Ask.char("Copy to register: ")]) -> None:
    """Copy the selections to REGISTER: a piece for each one."""
    pieces = [sel.text for sel in ed.view.selections]
    if not any(pieces):
        raise RigError("Nothing is selected")
    ed.registers.set_text(register, pieces)
    ed.message(f"Copied to register {register}")


@command(name="register.save_position")
def register_save_position(
    register: Annotated[str, Ask.char("Position to register: ")],
) -> None:
    """Save where the cursor is in REGISTER.  The position moves with the text."""
    view = ed.view
    if Minibuffer.of(view) is not None:
        raise RigError("A position in a prompt cannot be saved")
    ed.registers.set_position(register, view.buffer, view.cursor.pos)
    ed.message(f"Position saved in register {register}")


def _insert(view: View, entry: Entry) -> None:
    insert_entry(view, entry)


def _jump(view: View, position: Position) -> None:
    """Go to POSITION in VIEW.  A buffer that was killed is visited again, if
    it had a file, and the cursor goes to where the marker last was."""
    buffer = position.buffer
    if not _there(position):
        if position.file is None or not position.file.exists():
            raise RigError(f"The buffer {buffer.name} is gone")
        buffer = ed.buffers.visit(position.file)
    view.jumps.push(view.buffer, view.cursor.pos)
    if view.buffer is not buffer:
        view.show(buffer)
    pos = buffer.clamp(position.pos)
    view.selections.keep_primary()
    view.selections.primary.select(pos, pos)
    view.reveal()


@command(name="register.insert")
def register_insert(register: Annotated[str, Ask.char("Insert register: ")]) -> None:
    """Insert the text of REGISTER at every cursor.  Text that was copied
    from as many selections as there are cursors goes a piece to each."""
    held = ed.registers.get(register)
    if not isinstance(held, Entry):
        raise RigError(f"Register {register} holds a position: register.jump goes to it")
    _insert(ed.view, held)


@command(name="register.jump")
def register_jump(register: Annotated[str, Ask.char("Jump to register: ")]) -> None:
    """Go to the position saved in REGISTER, in whichever buffer that was."""
    held = ed.registers.get(register)
    if not isinstance(held, Position):
        raise RigError(f"Register {register} holds text: register.insert inserts it")
    view = ed.view
    if Minibuffer.of(view) is not None:
        raise RigError("Cannot go to a register from a prompt")
    _jump(view, held)


# -- the chooser -----------------------------------------------------------------------------


class RegisterMode(MinibufferMode):
    """The mode of the registers' chooser.  What is typed narrows the list."""

    name = "registers"
    interactive = False
    keymap = Keymap("registers")


assert RegisterMode.keymap is not None
for _key, _name in [
    ("C-d", "register.remove"),
    ("C-v", "kill_ring.preview_down"),
    ("M-v", "kill_ring.preview_up"),
    ("<next>", "kill_ring.preview_down"),
    ("<prior>", "kill_ring.preview_up"),
]:
    RegisterMode.keymap.bind(_key, _name)


def _contents(held: Any) -> str:
    """What a register holds, as the preview shows it."""
    if isinstance(held, Entry):
        return f"\n{RULE}\n".join(held.pieces)
    if isinstance(held, Position):
        buffer = held.buffer
        line = buffer.line_of(held.pos)
        first = max(1, line - AROUND[0])
        last = min(buffer.line_count, line + AROUND[1])
        end = buffer.line_start(last + 1) if last < buffer.line_count else len(buffer)
        return buffer[buffer.line_start(first) : end]
    return ""


def _row(name: str, held: Entry | Position) -> Candidate:
    if isinstance(held, Position):
        note = "position" if _there(held) else "position, buffer gone"
        return Candidate(f"{name}  {_where(held)}", note, name)
    lines = held.text.split("\n")
    shown = next((line for line in lines if line.strip()), "").strip().replace("\t", " ")
    if len(shown) > ROW:
        shown = shown[: ROW - 1] + "…"
    if len(held.pieces) > 1:
        note = f"{len(held.pieces)} pieces"
    else:
        note = f"{len(lines)} lines" if len(lines) > 1 else ""
    return Candidate(f"{name}  {shown or '(blank)'}", note, name)


class _Held:
    """The registers as candidates, in the order of their names.  A register
    is found by its name, typed alone, or by text that it holds."""

    async def candidates(self, text: str, pos: int) -> list[Candidate]:
        entries = ed.registers.entries
        if len(text) == 1 and text in entries:
            return [_row(text, entries[text])]
        fold = text == text.lower()
        found: list[Candidate] = []
        for name in ed.registers.names():
            held = entries[name]
            whole = held.text if isinstance(held, Entry) else _where(held)
            if text in (whole.lower() if fold else whole):
                found.append(_row(name, held))
        return found


def _preview(value: Any) -> str:
    return _contents(ed.registers.entries.get(value)) if isinstance(value, str) else ""


@command(name="register.choose")
async def register_choose() -> None:
    """List the registers with what they hold, and use the one chosen: its
    text is inserted, or its position gone to.

    Typing narrows the list to a register's name or to text that one holds.
    Return chooses, C-d empties the register, and C-g leaves everything as
    it was."""
    view = ed.view
    frame = ed.frame
    assert frame is not None
    if Minibuffer.of(view) is not None:
        raise RigError("Cannot use a register in a prompt")
    registers = ed.registers
    if not registers.entries:
        ed.message("No register holds anything")
        return
    box = Minibuffer(frame, "Register: ", completer=_Held(), submit_selects=True)
    box.max_candidates = None
    box.buffer.set_mode(RegisterMode)
    chooser = Chooser(box, view.buffer, _preview)
    box.buffer.locals["chooser"] = chooser
    frame.place(box, PLACE)
    frame.focus_view(box.view)
    box.refresh_candidates()
    answer = box.answer()
    try:
        await ed.dispatcher.wait(answer)
    except Quit:
        if registers.entries:
            raise
        ed.message("No register holds anything")  # the last one was emptied in the chooser
        return
    finally:
        chooser.close()
        box.close()
        if answer.done() and not answer.cancelled():
            answer.exception()  # seen: nothing is left to warn about
    chosen = box.chosen
    held = registers.entries.get(chosen.value) if chosen is not None else None
    if held is None or view.id not in frame.views:
        return
    with ed.using(view):
        if isinstance(held, Entry):
            _insert(view, held)
        else:
            _jump(view, held)


@command(name="register.remove")
def register_remove() -> None:
    """Empty the highlighted register."""
    box = Minibuffer.of(ed.view)
    if box is None or not isinstance(box.buffer.mode, RegisterMode):
        raise RigError("Not choosing a register")
    candidate = box.highlighted
    name: Any = candidate.value if candidate is not None else None
    if not isinstance(name, str):
        raise RigError("No register is highlighted")
    at = box.selected
    ed.registers.remove(name)
    if not ed.registers.entries:
        box.cancel()  # nothing left to choose from; `register.choose` says so
        return
    box.candidates = [c for c in box.candidates if c.value != name]
    box.selected = max(0, min(at, len(box.candidates) - 1))
    box.frame.popup_changed()
    box.on_select.run(box.highlighted)
