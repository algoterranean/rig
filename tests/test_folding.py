"""Folding (ENGINE 5.9): the closed folds of a buffer, what a frontend is
sent for them, and the commands."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import folding, modes
from rig.display.faces import FaceTable
from rig.syntax.buffer import BufferSyntax
from rig.syntax.outline import Fold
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
# The ranges of CODE that can be folded, by indentation.
CLASS, F, IF, G, TOP = Fold(4, 11), Fold(5, 8), Fold(6, 7), Fold(10, 11), Fold(14, 15)


def python(text: str = CODE) -> Buffer:
    buffer = Buffer("sample.py", text)
    buffer.options.tree_sitter = "never"
    found = modes.lookup("python")
    assert found is not None
    buffer.set_mode(found)
    return buffer


# -- the closed folds of a buffer --------------------------------------------------------------


def test_the_ranges_of_the_sample() -> None:
    assert python().syntax.folds() == [CLASS, F, IF, G, TOP]


def test_a_closed_fold_hides_the_lines_after_its_first() -> None:
    folds = folding.of(python())
    assert folds.close([F]) == 1
    assert [line for line in range(1, 16) if folds.hidden(line)] == [6, 7, 8]
    assert folds.closed_at(5) == F and folds.closed_at(6) is None
    assert folds.close([F]) == 0  # closed already
    assert folds.open([F]) == 1
    assert not any(folds.hidden(line) for line in range(1, 16))


def test_a_fold_inside_a_closed_fold_is_hidden_with_it() -> None:
    folds = folding.of(python())
    folds.close([IF, CLASS, TOP])
    assert folds.closed == [CLASS, IF, TOP]
    assert [line for line in range(1, 16) if folds.hidden(line)] == [5, 6, 7, 8, 9, 10, 11, 15]
    folds.open([CLASS])
    assert [line for line in range(1, 16) if folds.hidden(line)] == [
        7,
        15,
    ]  # the inner one is still closed


def test_stepping_by_lines_passes_over_what_is_hidden() -> None:
    folds = folding.of(python())
    folds.close([CLASS])
    assert folds.step(4, 1) == 12
    assert folds.step(12, -1) == 4
    assert folds.step(1, 5) == 13
    assert folds.step(14, 10) == 16  # no further than the last line, which is empty
    assert folds.step(2, -10) == 1


def test_a_fold_stays_on_its_text_when_lines_are_put_in_above_it() -> None:
    buffer = python()
    folds = folding.of(buffer)
    folds.close([F])
    buffer.insert(0, "# one\n# two\n")
    assert folds.closed == [Fold(7, 10)]
    buffer.insert(buffer.line_start(7), "    ")  # typed at the start of its first line
    assert folds.closed == [Fold(7, 10)]
    buffer.insert(buffer.line_end(7), "  # note")  # and at the end of it
    assert folds.closed == [Fold(7, 10)]


def test_an_edit_to_a_hidden_line_opens_the_fold() -> None:
    buffer = python()
    folds = folding.of(buffer)
    folds.close([F, TOP])
    buffer.insert(buffer.line_start(7), "#")
    assert folds.closed == [TOP]


def test_joining_the_first_line_to_the_next_opens_the_fold() -> None:
    buffer = python()
    folds = folding.of(buffer)
    folds.close([F])
    end = buffer.line_end(5)
    buffer.delete(end, end + 1)
    assert folds.closed == []


def test_deleting_the_lines_of_a_fold_forgets_it() -> None:
    buffer = python()
    folds = folding.of(buffer)
    folds.close([F, TOP])
    buffer.delete(buffer.line_start(4), buffer.line_start(12))
    assert folds.closed == [Fold(6, 7)]  # `top`, which has moved up


def test_an_edit_after_a_fold_or_before_it_leaves_it_closed() -> None:
    buffer = python()
    folds = folding.of(buffer)
    folds.close([F])
    buffer.insert(buffer.line_start(9), "    # after\n")  # a whole line, just after it
    buffer.insert(buffer.line_start(5), "    # before\n")  # and one just before it
    assert folds.closed == [Fold(6, 9)]


def test_how_deep_each_range_is() -> None:
    assert folding.depths([CLASS, F, IF, G, TOP]) == [1, 2, 3, 2, 1]


def test_the_innermost_range_that_holds_a_line() -> None:
    buffer = python()
    assert folding.fold_at(buffer, 7) == IF
    assert folding.fold_at(buffer, 8) == F
    assert folding.fold_at(buffer, 9) == CLASS
    assert folding.fold_at(buffer, 4) == CLASS
    assert folding.fold_at(buffer, 2) is None


def test_a_line_gets_a_twist_and_a_closed_fold_a_mark_after_its_first_line() -> None:
    buffer = python()
    folds = folding.of(buffer)
    folds.watch()
    faces = FaceTable()
    dim = faces.id_for("dim")

    def decorated(number: int) -> list[Any]:
        line: list[Any] = [{}, [[0, buffer.line_text(number), 0]]]
        folds.decorate(number, line, faces)
        return line

    assert decorated(5)[0] == {"gutter": {"fold": ["▾", dim]}}
    assert decorated(8)[0] == {}  # nothing starts here
    folds.close([F])
    line = decorated(5)
    assert line[0] == {"gutter": {"fold": ["▸", dim]}}
    assert line[1][-1] == [None, " … ", dim]


def test_the_twists_keep_their_lines_until_they_are_worked_out_again() -> None:
    buffer = python()
    folds = folding.of(buffer)
    folds.watch()
    assert [n for n in range(1, 20) if folds.starts(n)] == [4, 5, 6, 10, 14]
    buffer.insert(0, "x = 1\n")
    assert [n for n in range(1, 20) if folds.starts(n)] == [5, 6, 7, 11, 15]


def test_the_twists_wait_for_a_first_parse_that_is_still_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    buffer = python()
    folds = folding.of(buffer)
    read: list[int] = []
    indentation = BufferSyntax.indentation
    monkeypatch.setattr(
        BufferSyntax, "indentation", lambda self, n: read.append(n) or indentation(self, n)
    )
    monkeypatch.setattr(BufferSyntax, "parsing", property(lambda self: True))
    folds.watch()
    # No line has a twist yet, and no line's indentation was read to find one.
    assert [n for n in range(1, 20) if folds.starts(n)] == [] and read == []
    # The tree arrives: everything is drawn again, and the twists are worked out.
    monkeypatch.setattr(BufferSyntax, "parsing", property(lambda self: False))
    buffer.invalidate(0, len(buffer))
    assert [n for n in range(1, 20) if folds.starts(n)] == [4, 5, 6, 10, 14]


# -- against a running engine ------------------------------------------------------------------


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
        session.open(file)
        session.eval("_b = ed.buffer")
        yield session
        session.client.notify("ui.detach")
        session.client.eval("ed.buffers.kill(_b)")


def closed(ui: HeadlessUI) -> list[list[int]]:
    return json.loads(
        ui.client.eval(
            "__import__('json').dumps([[f.first, f.last] for f in"
            " __import__('rig.folding').folding.of(_b).closed])"
        )[1:-1]
    )


def held(ui: HeadlessUI) -> list[Any]:
    """The lines that the frontend holds of the main view, from the first."""
    assert ui.view.first == 1
    return ui.view.lines


def goto(ui: HeadlessUI, line: int) -> None:
    ui.call("goto_line", line)


def test_the_window_on_code_has_a_column_for_the_twists(ui: HeadlessUI) -> None:
    columns = [column["id"] for column in ui.view.info["gutter"]]
    assert columns[-1] == "fold"
    lines = held(ui)
    assert lines[3][0]["gutter"]["fold"][0] == "▾"  # `class A:`
    assert "gutter" not in lines[0][0]  # `import os`


def test_a_closed_fold_is_sent_as_hidden_lines_with_their_numbers(ui: HeadlessUI) -> None:
    goto(ui, 6)
    ui.keys("C-c", "f", "f")  # the `if`
    assert closed(ui) == [[6, 7]]
    lines = held(ui)
    assert len(lines) == 16  # every line has its place still
    assert lines[6] == [{"hidden": True}, []]
    assert lines[5][0]["gutter"]["fold"][0] == "▸"
    assert lines[5][1][-1][:2] == [None, " … "]
    assert ui.view.info["line_count"] == 16
    # The terminal frontend shows the line after the fold under its first line.
    rows = ui.text_rows_shown()
    at = next(i for i, row in enumerate(rows) if "if self:" in row)
    assert "return 2" in rows[at + 1]
    assert rows[at].startswith(" 6 ▸") and rows[at + 1].startswith(
        " 8 "
    )  # the numbers are the buffer's
    ui.keys("C-c", "f", "f")
    assert closed(ui) == []
    assert "".join(run[1] for run in held(ui)[6][1]).strip() == "return 1"


def test_folding_with_the_cursor_inside_puts_it_on_the_first_line(ui: HeadlessUI) -> None:
    goto(ui, 7)
    ui.call("fold.close_all")
    assert closed(ui) == [[4, 11], [5, 8], [6, 7], [10, 11], [14, 15]]
    assert ui.cursors() == [(4, len("class A:"))]


def test_moving_down_and_up_steps_over_a_closed_fold(ui: HeadlessUI) -> None:
    ui.eval("__import__('rig.folding').folding.of(_b).close(_b.syntax.folds()[:1])")  # the class
    goto(ui, 4)
    ui.keys("C-n")
    assert ui.cursors() == [(12, 0)]
    ui.keys("C-n", "C-p", "C-p")
    assert ui.cursors() == [(4, 0)]
    assert closed(ui) == [[4, 11]]


def test_going_to_a_hidden_line_opens_the_fold(ui: HeadlessUI) -> None:
    ui.call("fold.close_all")
    goto(ui, 7)
    assert ui.cursors() == [(7, 0)]
    # Every fold that hid the line is open, and the others are not.
    assert closed(ui) == [[10, 11], [14, 15]]


def test_a_search_that_arrives_in_a_fold_opens_it(ui: HeadlessUI) -> None:
    ui.call("fold.close_all")
    ui.keys("M-<")
    ui.keys("C-s")
    ui.type("pass")
    ui.keys("<return>")
    assert ui.cursors()[0][0] == 11
    assert [10, 11] not in closed(ui) and [4, 11] not in closed(ui)
    assert [5, 8] in closed(ui)


def test_an_edit_inside_a_fold_shows_every_line_of_it_again(ui: HeadlessUI) -> None:
    ui.eval("__import__('rig.folding').folding.of(_b).close(_b.syntax.folds()[1:2])")  # `f`: 5 to 8
    assert held(ui)[5] == [{"hidden": True}, []]
    assert held(ui)[4][0]["gutter"]["fold"][0] == "▸"
    # An edit to its third line, made by a program: the lines above the edit
    # that were hidden are sent again too, and its first line loses its mark.
    ui.eval("_b.insert(_b.line_start(7), '#')")
    assert closed(ui) == []
    lines = held(ui)
    assert not any(line[0].get("hidden") for line in lines)
    assert "".join(run[1] for run in lines[5][1]).strip() == "if self:"
    assert lines[4][0]["gutter"]["fold"][0] == "▾"
    assert all(run[1] != " … " for run in lines[4][1])
    ui.keys("C-/")


def test_moving_right_off_the_first_line_opens_the_fold(ui: HeadlessUI) -> None:
    goto(ui, 14)
    ui.keys("C-c", "f", "f")
    assert closed(ui) == [[14, 15]]
    ui.keys("C-e", "C-f")
    assert ui.cursors() == [(15, 0)]
    assert closed(ui) == []


def test_typing_on_the_first_line_leaves_the_fold_closed(ui: HeadlessUI) -> None:
    goto(ui, 14)
    ui.keys("C-c", "f", "f", "C-e")
    ui.type("  # x")
    assert closed(ui) == [[14, 15]]
    ui.keys("C-/")


def test_closing_to_a_level(ui: HeadlessUI) -> None:
    ui.keys("C-u", "2", "C-c", "f", "l")
    assert closed(ui) == [[5, 8], [6, 7], [10, 11]]
    ui.keys("C-c", "f", "l")  # without a prefix argument: everything
    assert closed(ui) == [[4, 11], [5, 8], [6, 7], [10, 11], [14, 15]]
    ui.keys("C-c", "f", "o")
    assert closed(ui) == []
    ui.keys("C-c", "f", "o")
    assert ui.message == "Nothing is folded"


def test_nothing_to_fold_is_said(ui: HeadlessUI) -> None:
    goto(ui, 2)
    ui.keys("C-c", "f", "f")
    assert ui.message == "Nothing to fold here"


def test_a_press_on_a_twist_folds_what_starts_on_that_line(ui: HeadlessUI) -> None:
    ui.mouse(5, 0, area="gutter:fold")
    assert closed(ui) == [[5, 8]]
    ui.mouse(5, 0, area="gutter:fold")
    assert closed(ui) == []
    ui.mouse(7, 0, area="gutter:fold")  # nothing starts there: the range around it is left
    assert closed(ui) == []


def test_the_lines_around_a_long_fold_are_sent_with_what_is_after_it(
    engine: Path, tmp_path: Path
) -> None:
    file = tmp_path / "long.py"
    body = "".join(f"    x{n} = {n}\n" for n in range(600))
    file.write_text(f"def long():\n{body}\n\nafter = 1\n")
    with HeadlessUI(engine, rows=10, cols=40) as session:
        session.eval("ed.options.tree_sitter = 'never'")
        session.open(file)
        session.keys("C-c", "f", "f")
        view = session.view
        assert (
            view.first == 1 and len(view.lines) >= 604
        )  # held through the fold, to the text after it
        assert view.lines[300] == [{"hidden": True}, []]
        rows = session.text_rows_shown()
        assert "def long():" in rows[0] and "after = 1" in rows[3]
        session.client.notify("ui.detach")
