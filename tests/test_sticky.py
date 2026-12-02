"""Sticky scroll (ENGINE 4.3, FRONTEND 5.7): the scopes of a buffer, and
what a frontend is sent of them."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import modes, outline, sticky
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.text.buffer import Buffer

CODE = """\
import os


class A:
    def f(self):
        if self:
            return 1
        return 2

    def g(self):
        pass


def top():
    return 3
"""
# The scopes of CODE: (first line, last line, depth).
CLASS, F, G, TOP = (4, 11, 1), (5, 8, 2), (10, 11, 2), (14, 15, 1)


def buffer_of(name: str, text: str, mode: str) -> Buffer:
    buffer = Buffer(name, text)
    buffer.options.tree_sitter = "never"
    found = modes.lookup(mode)
    assert found is not None
    buffer.set_mode(found)
    return buffer


def python(text: str = CODE) -> Buffer:
    return buffer_of("sample.py", text, "python")


def scopes(buffer: Buffer) -> list[sticky.Scope]:
    return sticky.scopes_of(buffer, outline.symbols_of(buffer))


# -- the scopes of a buffer --------------------------------------------------------------------


def test_the_scopes_are_the_symbols_of_more_than_one_line() -> None:
    assert scopes(python()) == [CLASS, F, G, TOP]


def test_a_symbol_of_one_line_is_no_scope() -> None:
    assert scopes(python("def one(): return 1\n\n\ndef two():\n    return 2\n")) == [(4, 5, 1)]


def test_the_line_of_the_name_stands_for_a_scope() -> None:
    text = (
        "@decorated\nclass A:\n    @property\n    def f(\n        self,\n    ):\n        return 1\n"
    )
    buffer = python(text)
    assert [first for first, _, _ in scopes(buffer)] == [2, 4]


def test_the_headings_of_a_document_are_scopes() -> None:
    text = "# One\n\ntext\n\n## Two\n\nmore\n\n# Three\n\nend\n"
    found = scopes(buffer_of("notes.md", text, "markdown"))
    assert [(first, depth) for first, _, depth in found] == [(1, 1), (5, 2), (9, 1)]
    assert found[0][1] >= found[1][1] >= 7  # `One` holds `Two`, which holds its text


def test_of_two_symbols_that_start_on_one_line_the_longer_is_the_scope() -> None:
    buffer = python()
    symbols = outline.symbols_of(buffer)
    inner = [s for s in symbols if s.name == "f"][0]
    # A symbol that starts where `A` does and ends where `f` does.
    twin = type(inner)("B", "class", symbols[0].start, inner.end, symbols[0].at, None)
    assert sticky.scopes_of(buffer, [*symbols, twin]) == [CLASS, F, G, TOP]


def test_lines_added_above_a_scope_move_it() -> None:
    assert sticky.moved([CLASS, F, G, TOP], 1, 0, 2) == [(6, 13, 1), (7, 10, 2), (12, 13, 2), (16, 17, 1)]  # fmt: skip


def test_lines_added_inside_a_scope_make_it_longer() -> None:
    assert sticky.moved([CLASS, F, G, TOP], 7, 0, 1) == [(4, 12, 1), (5, 9, 2), (11, 12, 2), (15, 16, 1)]  # fmt: skip


def test_a_scope_whose_first_line_is_removed_is_gone() -> None:
    assert sticky.moved([CLASS, F, G, TOP], 5, 4, 0) == [(4, 7, 1), (6, 7, 2), (10, 11, 1)]


def test_a_scope_that_ended_in_removed_lines_ends_where_they_were() -> None:
    # Lines 8 to 12 go: `f` ends at 7, `A` ends at 7, `g` is gone.
    assert sticky.moved([CLASS, F, G, TOP], 8, 5, 0) == [(4, 7, 1), (5, 7, 2), (9, 10, 1)]


def test_the_scopes_keep_their_lines_until_the_symbols_are_read_again() -> None:
    buffer = python()
    found = sticky.of(buffer)
    assert found.all() == [CLASS, F, G, TOP]
    buffer.insert(0, "# a comment\n")
    # There is no loop to wait with, so they are marked stale and read when asked.
    assert found.overlapping(15, 16) == [(15, 16, 1)]
    assert found.overlapping(7, 7) == [(5, 12, 1), (6, 9, 2)]


def test_typing_on_the_first_line_of_a_scope_keeps_it() -> None:
    buffer = python()
    found = sticky.of(buffer)
    found.all()
    change = _edit(buffer, buffer.line_end(5), "\n        pass")
    assert sticky.moved([CLASS, F, G, TOP], *change) == [(4, 12, 1), (5, 9, 2), (11, 12, 2), (15, 16, 1)]  # fmt: skip


def _edit(buffer: Buffer, pos: int, text: str) -> tuple[int, int, int]:
    """Insert TEXT at POS, and return the lines that came and went after
    the line that the edit began on, as `Scopes` counts them."""
    seen: list[Any] = []
    buffer.add_listener(seen.append)
    buffer.insert(pos, text)
    buffer.remove_listener(seen.append)
    first, removed, inserted = seen[0].lines
    assert not seen[0].whole_lines
    return first + 1, removed - 1, inserted - 1


# -- what a frontend is sent -------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        yield path


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    file = tmp_path / "sample.py"
    file.write_text(CODE)
    with HeadlessUI(engine, rows=20, cols=60) as session:
        session.eval("ed.options.tree_sitter = 'never'")
        session.eval("ed.options.sticky_scroll = True")
        session.open(file)
        session.eval("_b = ed.buffer")
        yield session
        session.client.notify("ui.detach")
        session.client.eval("ed.buffers.kill(_b)")


def sent(ui: HeadlessUI) -> list[tuple[int, int, int]]:
    """The scopes that the frontend has, without the lines they came with."""
    return [(first, last, depth) for first, last, depth, _ in ui.view.scopes]


def text_of(line: list[Any]) -> str:
    return "".join(run[1] for run in line[1] if isinstance(run[1], str))


def test_the_scopes_of_nested_code_are_sent_with_their_first_lines(ui: HeadlessUI) -> None:
    assert ui.view.info["sticky"] == 5
    assert sent(ui) == [CLASS, F, G, TOP]
    assert [text_of(scope[3]) for scope in ui.view.scopes] == [
        "class A:",
        "    def f(self):",
        "    def g(self):",
        "def top():",
    ]
    # The first line of a scope is highlighted as the same line of the text is.
    assert ui.view.scopes[0][3][1] == ui.view.line(4)[1]  # pyright: ignore[reportOptionalSubscript]


def test_an_edit_moves_the_scopes_in_the_batch_that_carries_it(ui: HeadlessUI) -> None:
    ui.eval("_b.insert(0, 'import sys\\n')")
    assert sent(ui) == [(5, 12, 1), (6, 9, 2), (11, 12, 2), (15, 16, 1)]
    assert text_of(ui.view.scopes[0][3]) == "class A:"


def test_the_scopes_are_read_again_when_the_typing_has_paused(ui: HeadlessUI) -> None:
    ui.eval("_b.insert(len(_b), '\\n\\ndef last():\\n    return 4\\n')")
    assert (18, 19, 1) not in sent(ui)  # nothing has read the symbols yet
    time.sleep(sticky.REFRESH_AFTER + 0.3)
    ui.idle()
    assert sent(ui) == [CLASS, F, G, TOP, (18, 19, 1)]


def test_an_edit_to_the_first_line_of_a_scope_sends_it_again(ui: HeadlessUI) -> None:
    ui.eval("_b.insert(_b.line_end(5), '  # here')")
    assert text_of(ui.view.scopes[1][3]) == "    def f(self):  # here"


def test_nothing_is_sent_with_the_option_off(ui: HeadlessUI) -> None:
    ui.call("view.toggle_sticky_scroll")
    assert ui.message == "Sticky scroll is off"
    assert "sticky" not in ui.view.info
    assert ui.view.scopes == []
    ui.call("view.toggle_sticky_scroll")
    assert ui.view.info["sticky"] == 5
    assert sent(ui) == [CLASS, F, G, TOP]


def test_the_toggle_changes_a_buffer_that_has_a_value_of_its_own(ui: HeadlessUI) -> None:
    # As a project's value does, the buffer's own goes before the user's.
    ui.eval("_b.options.sticky_scroll = True")
    ui.call("view.toggle_sticky_scroll")
    assert ui.message == "Sticky scroll is off in sample.py"
    assert "sticky" not in ui.view.info and ui.view.scopes == []
    assert ui.eval("ed.options.sticky_scroll") == "True"  # the user's value is as it was
    ui.call("view.toggle_sticky_scroll")
    assert ui.message == "Sticky scroll is on in sample.py"
    assert sent(ui) == [CLASS, F, G, TOP]


def test_the_largest_number_of_rows_is_an_option(ui: HeadlessUI) -> None:
    ui.eval("_b.options.sticky_scroll_lines = 2")
    assert ui.view.info["sticky"] == 2


def test_a_scope_that_starts_inside_a_closed_fold_is_not_sent(ui: HeadlessUI) -> None:
    ui.eval("__import__('rig.folding').folding.of(_b).close(_b.syntax.folds()[:1])")  # the class
    assert sent(ui) == [CLASS, TOP]
    assert text_of(ui.view.scopes[0][3]).startswith("class A:")


def test_a_scope_that_encloses_the_held_lines_is_sent_with_a_line_that_is_not_held(
    engine: Path, tmp_path: Path
) -> None:
    body = "".join(f"        x{n} = {n}\n" for n in range(600))
    file = tmp_path / "long.py"
    file.write_text(f"class Long:\n    def method(self):\n{body}\n\ndef after():\n    return 1\n")
    with HeadlessUI(engine, rows=10, cols=40) as session:
        session.eval("ed.options.tree_sitter = 'never'")
        session.open(file)
        session.eval("_long = ed.buffer")
        session.call("goto_line", 300)
        held = session.view.held
        assert held is not None and held[0] > 2 and held[1] < 600
        assert sent(session) == [(1, 602, 1), (2, 602, 2)]
        assert [text_of(scope[3]) for scope in session.view.scopes] == [
            "class Long:",
            "    def method(self):",
        ]
        # The reference layout pins them over the top of the view, and the
        # cursor's line is below them.
        # A pinned row has the marks of its line: here the twist of its fold.
        assert session.screen()[:2] == ["  1 ▾ class Long:", "  2 ▾     def method(self):"]
        assert session.view.selections[0][2] == 300
        assert session.mono.cursor_cell(300, 0) is not None
        session.client.notify("ui.detach")
        session.client.eval("ed.buffers.kill(_long)")


def test_a_buffer_that_is_not_code_has_no_sticky_scroll(engine: Path, tmp_path: Path) -> None:
    file = tmp_path / "plain.txt"
    file.write_text("one\ntwo\n")
    with HeadlessUI(engine, rows=10, cols=40) as session:
        session.open(file)
        session.eval("_plain = ed.buffer")
        assert "sticky" not in session.view.info
        assert session.view.scopes == []
        session.client.notify("ui.detach")
        session.client.eval("ed.buffers.kill(_plain)")


def test_a_press_on_a_pinned_row_goes_to_the_name_and_leaves_a_jump(ui: HeadlessUI) -> None:
    ui.call("goto_line", 15)
    ui.mouse(5, 0, area="sticky")
    assert ui.view.selections == [[5, 8, 5, 8]]  # on the `f` of `def f`
    ui.call("jump_back")
    assert ui.view.selections[0][2] == 15
