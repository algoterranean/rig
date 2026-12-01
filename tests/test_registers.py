"""Registers and their chooser (ENGINE 7.6)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.clipboard import Entry
from rig.errors import RigError
from rig.macros import Step
from rig.registers import Position, Registers
from rig.testing.headless import HeadlessUI
from rig.text.buffer import Buffer

# -- the store ---------------------------------------------------------------------------


def test_a_register_holds_text_in_pieces_or_a_position_that_moves() -> None:
    registers = Registers()
    buffer = Buffer("t", "one\ntwo\nthree")
    entry = registers.set_text("a", ["one", "two"])
    assert isinstance(entry, Entry) and entry.pieces == ["one", "two"]
    assert registers.get("a") is entry and entry.text == "one\ntwo"
    position = registers.set_position("é", buffer, 4)
    assert isinstance(position, Position) and position.pos == 4 and position.file is None
    buffer.file = Path("/somewhere/renamed.txt")  # saved under a name, or renamed
    assert position.file == Path("/somewhere/renamed.txt")
    buffer.insert(0, "zero\n")
    assert position.pos == 9  # a marker: it moved with the text
    registers.set_text("é", ["over"])  # a register holds one thing
    assert registers.names() == ["a", "é"]
    registers.remove("a")
    registers.remove("a")
    assert registers.names() == ["é"]


def test_a_register_is_named_by_one_character_and_an_empty_one_says_so() -> None:
    registers = Registers()
    for name in ("", "ab", " "):
        with pytest.raises(RigError, match="named by one character"):
            registers.set_text(name, ["x"])
    with pytest.raises(RigError, match="Register q is empty"):
        registers.get("q")


# -- the commands ------------------------------------------------------------------------


@pytest.fixture
def ui(engine_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine_path, rows=16, cols=70) as session:
        session.eval(
            f"_w = ed.frames[{session.frame_id}].window; _b = ed.buffers.new('work'); "
            "_w.show(_b); ed.registers.entries.clear(); ed.main_dispatcher.recorder = None"
        )
        yield session
        session.client.notify("ui.detach")
        session.client.eval("ed.buffers.kill(_b)")


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr), {"Step": Step})  # noqa: S307 - a repr from our own engine


def fill(ui: HeadlessUI, content: str) -> None:
    ui.eval(f"_b.insert(0, {content!r}); _w.selections.set([(0, 0)])")


def text(ui: HeadlessUI) -> str:
    return value(ui, "_b.text")


def rows(ui: HeadlessUI) -> list[tuple[str, str]]:
    return value(ui, "[(c.text, c.annotation) for c in ed.frame.prompts[-1].candidates]")


def preview(ui: HeadlessUI) -> str:
    return value(ui, "ed.frame.prompts[-1].buffer.locals['chooser'].buffer.text")


def test_text_is_copied_to_a_register_and_inserted_from_it(ui: HeadlessUI) -> None:
    fill(ui, "alpha beta\n")
    ui.keys("C-x", "r", "s")
    assert ui.model.keys == "Copy to register: "
    ui.keys("a")
    assert ui.message == "Nothing is selected" and ui.model.keys == ""
    ui.keys("C-<space>", "M-f", "C-x", "r", "s", "a")
    assert ui.message == "Copied to register a"
    ui.keys("C-g", "C-e", "C-x", "r", "i", "a")
    assert text(ui) == "alpha betaalpha\n"
    ui.keys("C-x", "r", "i", "z")
    assert ui.message == "Register z is empty"
    ui.keys("C-x", "r", "i", "C-g")  # the question is given up
    assert ui.message == "Quit" and text(ui) == "alpha betaalpha\n"
    ui.keys("C-x", "r", "j", "a")
    assert ui.message == "Register a holds text: register.insert inserts it"


def test_text_copied_with_several_cursors_goes_a_piece_to_each(ui: HeadlessUI) -> None:
    fill(ui, "one 1\ntwo 2\n")
    ui.keys("C-M-n", "C-<space>", "M-f", "C-x", "r", "s", "w")
    assert value(ui, "ed.registers.get('w').pieces") == ["one", "two"]
    ui.keys("C-g", "C-e", "C-x", "r", "i", "w")  # C-g stops selecting
    assert text(ui) == "one 1one\ntwo 2two\n"
    ui.keys("C-g", "M->", "C-x", "r", "i", "w")  # one cursor: the whole of it
    assert text(ui) == "one 1one\ntwo 2two\none\ntwo"


def test_a_position_is_saved_and_gone_back_to(ui: HeadlessUI) -> None:
    fill(ui, "one\ntwo\nthree\n")
    ui.keys("C-n", "C-f", "C-x", "r", "<space>", "p")
    assert ui.message == "Position saved in register p"
    ui.eval("_b.insert(0, 'zero\\n')")  # the position moves with the text
    ui.keys("M->", "C-x", "r", "j", "p")
    assert ui.cursors() == [(3, 1)]
    ui.call("jump_back")  # the jump left an entry behind
    assert ui.cursors() == [(5, 0)]
    ui.keys("C-x", "r", "i", "p")
    assert ui.message == "Register p holds a position: register.jump goes to it"
    ui.eval("_o = ed.buffers.new('other'); _w.show(_o)")
    ui.keys("C-x", "r", "j", "p")  # from another buffer
    assert value(ui, "_w.buffer.name") == "work" and ui.cursors() == [(3, 1)]
    ui.eval("ed.buffers.kill(_o)")


def test_a_position_in_a_killed_buffer_is_found_in_its_file_again(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "kept.txt"
    file.write_text("first\nsecond\nthird\n", encoding="utf-8")
    ui.open(file)
    ui.keys("C-n", "C-n", "C-f", "C-x", "r", "<space>", "k")
    ui.eval("ed.buffers.kill(ed.buffers.get('kept.txt')); _w.show(_b)")
    ui.keys("C-x", "r", "j", "k")
    assert value(ui, "_w.buffer.name") == "kept.txt" and ui.cursors() == [(3, 1)]
    ui.eval("ed.buffers.kill(ed.buffers.get('kept.txt')); _w.show(_b)")
    file.unlink()
    ui.keys("C-x", "r", "j", "k")
    assert ui.message == "The buffer kept.txt is gone"


def test_the_chooser_lists_the_registers_and_uses_the_one_chosen(ui: HeadlessUI) -> None:
    fill(ui, "one\ntwo\nthree\nfour\n")
    ui.keys("C-x", "r", "r")
    assert ui.message == "No register holds anything" and ui.prompt is None
    ui.eval(
        "ed.registers.set_text('b', ['def f():\\n    return 1\\n'])\n"
        "ed.registers.set_text('a', ['p1', 'p2'])\n"
        "ed.registers.set_position('m', _b, 8)"
    )
    ui.keys("C-x", "r", "r")
    assert ui.prompt == "Register: "
    assert rows(ui) == [
        ("a  p1", "2 pieces"),
        ("b  def f():", "3 lines"),
        ("m  work:3", "position"),
    ]
    assert preview(ui) == "p1\n" + "─" * 24 + "\np2"
    ui.keys("<down>", "<down>")
    assert preview(ui) == "one\ntwo\nthree\nfour\n"  # the lines around the position
    ui.keys("r", "e", "t")  # text that a register holds
    assert rows(ui) == [("b  def f():", "3 lines")]
    ui.keys("<backspace>", "<backspace>", "<backspace>", "m")  # a name, typed alone
    assert rows(ui) == [("m  work:3", "position")]
    ui.keys("<return>")
    assert ui.prompt is None and ui.cursors() == [(3, 0)]
    ui.keys("C-x", "r", "r", "<down>", "<return>")
    assert text(ui) == "one\ntwo\ndef f():\n    return 1\nthree\nfour\n"


def test_the_chooser_empties_a_register_and_closes_with_the_last(ui: HeadlessUI) -> None:
    ui.eval("ed.registers.set_text('a', ['x']); ed.registers.set_text('b', ['y'])")
    ui.keys("C-x", "r", "r", "C-d")
    assert rows(ui) == [("b  y", "")] and preview(ui) == "y"
    ui.keys("C-d")
    assert ui.prompt is None and ui.message == "No register holds anything"
    assert value(ui, "ed.registers.names()") == [] and text(ui) == ""


def test_the_register_is_an_argument_to_a_macro_and_to_repeat(ui: HeadlessUI) -> None:
    ui.eval("ed.registers.set_text('a', ['ab'])")
    ui.keys("<f3>", "C-x", "r", "i", "a", "<f4>")
    assert value(ui, "list(ed.macros.last)") == [Step("register.insert", {"register": "a"})]
    ui.keys("<f4>", "C-x", "z")
    assert text(ui) == "ababab" and ui.model.keys == ""
