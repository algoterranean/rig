"""The cell commands of a notebook (ALG-44, doc/NOTEBOOKS.md section 7), and
editing inside a cell: each command is a change of text, so undo brings back
what it changed."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.notebook import cells as nbcells
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench", "preview"]}


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as session:
        yield session


def code(
    source: str, ident: str, outputs: list[Any] | None = None, count: int | None = None
) -> dict[str, Any]:
    return {
        "cell_type": "code", "execution_count": count, "id": ident, "metadata": {},
        "outputs": outputs or [], "source": source,
    }  # fmt: skip


def markdown(source: str, ident: str) -> dict[str, Any]:
    return {"cell_type": "markdown", "id": ident, "metadata": {}, "source": source}


def stream(text: str) -> dict[str, Any]:
    return {"name": "stdout", "output_type": "stream", "text": text}


def as_file(cells: list[dict[str, Any]], minor: int = 5) -> bytes:
    whole = {"cells": cells, "metadata": {}, "nbformat": 4, "nbformat_minor": minor}
    return (json.dumps(whole, indent=1, sort_keys=True) + "\n").encode()


THREE = [
    markdown("# Title\n\nWords.", "m"),
    code("a = 1\nprint(a)", "one", [stream("1\n")], 1),
    code("b = 2", "two", [stream("two\n")], 2),
]


@pytest.fixture
def three(ui: HeadlessUI, tmp_path: Path) -> Path:
    """A notebook of a Markdown cell and two code cells with outputs, open in the window."""
    file = tmp_path / "n.ipynb"
    file.write_bytes(as_file(THREE))
    ui.open(file)
    ui.idle()
    return file


def shape(ui: HeadlessUI) -> list[tuple[str, str]]:
    """The cells of the buffer, each (kind, source)."""
    return [(c.kind, c.source) for c in nbcells.parse(value(ui, "ed.buffer.text"))]


def saved(ui: HeadlessUI, file: Path) -> list[dict[str, Any]]:
    ui.call("files.save")
    return json.loads(file.read_bytes())["cells"]


def at(ui: HeadlessUI, text: str, offset: int = 0) -> None:
    """Put the cursor in the line that is TEXT."""
    line = value(ui, "ed.buffer.text").split("\n").index(text) + 1
    ui.eval(f"_p = ed.buffer.position({line}, {offset}); ed.view.selections.set([(_p, _p)])")


def here(ui: HeadlessUI) -> tuple[str, int]:
    """(the text of the line that the cursor is in, the offset in it)."""
    return value(
        ui,
        "(lambda b, p: (b.line_text(b.line_of(p)), b.line_offset(p)[1]))(ed.buffer, ed.view.cursor.pos)",
    )


def below_text(ui: HeadlessUI, line: int) -> list[str]:
    blocks = (ui.view.line(line) or [{}, []])[0].get("below", [])
    return [
        "".join(text for text, _ in row)
        for block in blocks
        if block["t"] == "text"
        for row in block["rows"]
    ]


# -- moving between cells ------------------------------------------------------------------------


def test_going_to_the_next_and_the_previous_cell(ui: HeadlessUI, three: Path) -> None:
    at(ui, "Words.", 3)
    ui.keys("C-c", "C-n")
    assert here(ui) == ("a = 1", 0)
    ui.keys("C-c", "C-n")
    assert here(ui) == ("b = 2", 0)
    ui.keys("C-c", "C-n")
    assert "This is the last cell" in ui.message and here(ui) == ("b = 2", 0)
    ui.keys("C-c", "C-p")
    ui.keys("C-c", "C-p")
    assert here(ui) == ("# Title", 0)
    ui.keys("C-c", "C-p")
    assert "This is the first cell" in ui.message


# -- adding and deleting -----------------------------------------------------------------------------


def test_a_cell_is_added_below_and_above_with_the_kind_of_the_cell(
    ui: HeadlessUI, three: Path
) -> None:
    at(ui, "a = 1")
    ui.keys("C-c", "C-b")
    assert shape(ui) == [
        ("markdown", "# Title\n\nWords."),
        ("code", "a = 1\nprint(a)"),
        ("code", ""),
        ("code", "b = 2"),
    ]
    assert here(ui) == ("", 0)
    ui.type("new = 0")
    at(ui, "Words.")
    ui.keys("C-c", "C-a")
    ui.type("above")
    assert shape(ui)[:2] == [("markdown", "above"), ("markdown", "# Title\n\nWords.")]
    written = saved(ui, three)
    assert [(c["cell_type"], c["source"]) for c in written] == [
        ("markdown", ["above"]), ("markdown", "# Title\n\nWords."), ("code", "a = 1\nprint(a)"),
        ("code", ["new = 0"]), ("code", "b = 2"),
    ]  # fmt: skip
    # The cells that were there are as they were, and the new ones are whole.
    assert written[1] == THREE[0] and written[2] == THREE[1] and written[4] == THREE[2]
    assert (
        written[3]["outputs"] == [] and len(written[3]["id"]) == 8 and "outputs" not in written[0]
    )
    # A cell has the id that it was given, at every save.
    ui.type(" ")
    assert [c["id"] for c in saved(ui, three)] == [c["id"] for c in written]


def test_one_undo_takes_back_a_cell_that_was_added(ui: HeadlessUI, three: Path) -> None:
    before = value(ui, "ed.buffer.text")
    at(ui, "b = 2")
    ui.keys("C-c", "C-b")
    assert len(shape(ui)) == 4
    ui.call("undo")
    assert value(ui, "ed.buffer.text") == before


def test_a_deleted_cell_comes_back_by_undo_and_by_yank_with_its_outputs(
    ui: HeadlessUI, three: Path
) -> None:
    before = value(ui, "ed.buffer.text")
    at(ui, "print(a)", 2)
    ui.keys("C-c", "C-d")
    assert shape(ui) == [("markdown", "# Title\n\nWords."), ("code", "b = 2")]
    assert here(ui) == ("b = 2", 0)
    assert [c["id"] for c in saved(ui, three)] == ["m", "two"]
    ui.call("undo")
    assert value(ui, "ed.buffer.text") == before
    assert saved(ui, three) == THREE
    # Deleted again and yanked at the top: the cell is the same cell, moved.
    at(ui, "a = 1")
    ui.keys("C-c", "C-d")
    ui.keys("M-<")
    ui.keys("C-y")
    ui.idle()
    assert saved(ui, three) == [THREE[1], THREE[0], THREE[2]]
    line = value(ui, "ed.buffer.text").split("\n").index("print(a)") + 1
    assert below_text(ui, line) == ["1"]


def test_the_last_cell_and_the_only_cell_can_be_deleted(ui: HeadlessUI, three: Path) -> None:
    at(ui, "b = 2")
    ui.keys("C-c", "C-d")
    assert shape(ui) == [("markdown", "# Title\n\nWords."), ("code", "a = 1\nprint(a)")]
    assert here(ui) == ("a = 1", 0)
    ui.keys("C-c", "C-d")
    ui.keys("C-c", "C-d")
    assert value(ui, "ed.buffer.text") == "" and shape(ui) == []
    assert saved(ui, three) == []
    # A cell is added to a notebook that has none.
    ui.keys("C-c", "C-b")
    ui.type("x = 1")
    assert shape(ui) == [("code", "x = 1")]


# -- moving, splitting, joining ------------------------------------------------------------------------


def test_a_cell_is_moved_up_and_down_with_the_cursor_in_it(ui: HeadlessUI, three: Path) -> None:
    at(ui, "print(a)", 3)
    ui.keys("C-c", "C-<up>")
    assert [c[1] for c in shape(ui)] == ["a = 1\nprint(a)", "# Title\n\nWords.", "b = 2"]
    assert here(ui) == ("print(a)", 3)
    ui.keys("C-c", "C-<up>")
    assert "This is the first cell" in ui.message
    ui.keys("C-c", "C-<down>")
    ui.keys("C-c", "C-<down>")
    assert [c[1] for c in shape(ui)] == ["# Title\n\nWords.", "b = 2", "a = 1\nprint(a)"]
    assert here(ui) == ("print(a)", 3)
    written = saved(ui, three)
    assert written == [THREE[0], THREE[2], THREE[1]]  # each whole, with its outputs
    for _ in range(3):  # one undo for each move that was made
        ui.call("undo")
    assert saved(ui, three) == THREE


def test_a_cell_is_split_at_the_cursor_and_joined_again(ui: HeadlessUI, three: Path) -> None:
    before = value(ui, "ed.buffer.text")
    at(ui, "print(a)")
    ui.keys("C-c", "C-s")
    assert shape(ui)[1:3] == [("code", "a = 1"), ("code", "print(a)")]
    assert here(ui) == ("print(a)", 0)
    # The outputs stay with the first part.
    written = saved(ui, three)
    assert written[1]["outputs"] == [stream("1\n")] and written[1]["id"] == "one"
    assert written[2]["outputs"] == [] and written[2]["id"] not in ("m", "one", "two")
    ui.keys("C-c", "C-p")
    ui.keys("C-c", "C-j")
    assert value(ui, "ed.buffer.text") == before
    # In the middle of a line: what is after the cursor is the new cell's.
    at(ui, "b = 2", 2)
    ui.keys("C-c", "C-s")
    assert shape(ui)[2:] == [("code", "b "), ("code", "= 2")]
    assert here(ui) == ("= 2", 0)
    at(ui, value(ui, "ed.buffer.line_text(1)"))
    ui.keys("C-c", "C-s")
    assert "below its marker" in ui.message


def test_joining_the_last_cell_is_refused(ui: HeadlessUI, three: Path) -> None:
    at(ui, "b = 2")
    ui.keys("C-c", "C-j")
    assert "there is none to join it with" in ui.message
    at(ui, "Words.")
    ui.keys("C-c", "C-j")
    assert shape(ui) == [("markdown", "# Title\n\nWords.\na = 1\nprint(a)"), ("code", "b = 2")]


# -- the kind of a cell, and its outputs ---------------------------------------------------------------


def test_the_kind_of_a_cell_is_changed_and_its_outputs_are_kept_for_it(
    ui: HeadlessUI, three: Path
) -> None:
    at(ui, "print(a)", 2)
    line = value(ui, "ed.buffer.line_of(ed.view.cursor.pos)")
    assert below_text(ui, line) == ["1"]
    ui.call("notebook.set_kind", "markdown")
    ui.idle()
    assert shape(ui)[1] == ("markdown", "a = 1\nprint(a)") and here(ui) == ("print(a)", 2)
    assert below_text(ui, line) == []  # a Markdown cell shows no outputs
    written = saved(ui, three)[1]
    assert written == {
        "cell_type": "markdown",
        "id": "one",
        "metadata": {},
        "source": "a = 1\nprint(a)",
    }
    ui.call("notebook.set_kind", "code")
    ui.idle()
    assert below_text(ui, line) == ["1"]
    assert saved(ui, three) == THREE
    ui.call("notebook.set_kind", "table")
    assert "A cell is one of code, markdown, raw" in ui.message


def test_the_kind_is_asked_for_with_the_three_kinds_offered(ui: HeadlessUI, three: Path) -> None:
    at(ui, "b = 2")
    ui.keys("C-c", "C-t")
    ui.idle()
    assert ui.prompt is not None and sorted(ui.candidates()) == ["code", "markdown", "raw"]
    ui.type("raw")
    ui.keys("<return>")
    assert shape(ui)[2] == ("raw", "b = 2")


def test_outputs_are_cleared_for_one_cell_and_for_all(ui: HeadlessUI, three: Path) -> None:
    at(ui, "a = 1")
    assert value(ui, "ed.buffer.modified") is False
    ui.keys("C-c", "C-o")
    ui.idle()
    line = value(ui, "ed.buffer.text").split("\n").index("print(a)") + 1
    assert below_text(ui, line) == [] and "[1]" not in ui.lines_of(ui.view)[line - 3]
    # The text is as it was, and there is something to save.
    assert value(ui, "ed.buffer.modified") is True
    written = saved(ui, three)
    assert written[1] == code("a = 1\nprint(a)", "one") and written[2] == THREE[2]
    assert value(ui, "ed.buffer.modified") is False
    ui.keys("C-c", "C-o")
    assert "This cell has no output" in ui.message
    ui.keys("C-c", "M-o")
    assert "Cleared the outputs of 1 cell" in ui.message
    assert saved(ui, three) == [THREE[0], code("a = 1\nprint(a)", "one"), code("b = 2", "two")]
    ui.keys("C-c", "M-o")
    assert "No cell has an output" in ui.message


# -- text that is not yet a cell ------------------------------------------------------------------------


def test_text_above_the_first_marker_is_given_a_marker_by_a_cell_command(
    ui: HeadlessUI, three: Path
) -> None:
    ui.eval("ed.buffer.insert(0, 'stray = 0\\n')")
    at(ui, "stray = 0")
    ui.keys("C-c", "C-b")
    assert shape(ui)[:3] == [("code", "stray = 0"), ("code", ""), ("markdown", "# Title\n\nWords.")]
    assert value(ui, "ed.buffer.line_text(1)").startswith("# %% [code] ")


def test_a_marker_that_is_another_cells_gets_a_handle_of_its_own_when_the_kind_changes(
    ui: HeadlessUI, three: Path
) -> None:
    # The second cell is copied below itself as text: two markers with one handle.
    ui.eval(
        "_b = ed.buffer; _t = _b[_b.line_start(5):_b.line_end(7)]; _b.insert(_b.line_end(7), '\\n' + _t)"
    )
    assert [c.handle for c in nbcells.parse(value(ui, "ed.buffer.text"))].count(
        value(ui, "ed.buffer.line_text(5)").split()[-1]
    ) == 2
    ui.eval("_p = ed.buffer.position(9, 0); ed.view.selections.set([(_p, _p)])")
    ui.call("notebook.set_kind", "raw")
    found = nbcells.parse(value(ui, "ed.buffer.text"))
    assert [c.kind for c in found] == ["markdown", "code", "raw", "code"]
    assert len({c.handle for c in found}) == 4
    written = saved(ui, three)
    assert written[1] == THREE[1] and written[2]["cell_type"] == "raw" and written[2]["id"] != "one"


# -- editing inside a cell -------------------------------------------------------------------------------


def test_a_new_line_in_a_code_cell_is_indented_as_in_the_language(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(
        as_file([markdown("- a list:\n  with (a bracket", "m"), code("def f(x):", "c")])
    )
    ui.open(file)
    at(ui, "def f(x):", 9)
    ui.keys("<return>")
    ui.type("return x")
    assert shape(ui)[1] == ("code", "def f(x):\n    return x")
    # Pairs are closed as in a program.
    ui.keys("<return>")
    ui.type("g(")
    assert here(ui)[0].strip() == "g()"
    # In a Markdown cell a new line is as the line above, whatever brackets that has.
    at(ui, "  with (a bracket", 17)
    ui.keys("<return>")
    ui.type("next")
    assert shape(ui)[0] == ("markdown", "- a list:\n  with (a bracket\n  next")


def test_a_string_left_open_in_one_cell_does_not_reach_the_next(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(as_file([code('text = """never closed', "a"), code("value = (1 + 2)", "b")]))
    ui.open(file)
    ui.idle()
    kinds = "[ed.buffer.syntax.kind_at(ed.buffer.position(n, 2)) for n in (2, 3, 4)]"
    # The scanner of the buffer: the marker of the next cell ends the string.
    assert value(ui, "ed.buffer.syntax.kind_at(ed.buffer.position(2, 12))") == "string"
    assert value(ui, kinds)[2] == "code"
    # So brackets in the next cell are matched.
    assert value(ui, "ed.buffer.syntax.matching_bracket(ed.buffer.position(4, 8))") == value(
        ui, "ed.buffer.position(4, 14)"
    )
    # A marker that is typed ends a string too, and one that is deleted lets it through.
    ui.eval("_b = ed.buffer; _b.delete(_b.line_start(3), _b.line_start(4))")
    assert value(ui, "ed.buffer.syntax.kind_at(ed.buffer.position(3, 2))") == "string"
    ui.call("undo")
    assert value(ui, kinds)[2] == "code"


def test_the_headings_of_markdown_cells_are_the_outline(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(
        as_file(
            [
                markdown("# One\n\ntext\n\n## Two", "m"),
                code("# Not a heading", "c"),
                markdown("# Three", "n"),
            ]
        )
    )
    ui.open(file)
    ui.idle()
    assert value(ui, "ed.buffer.mode.headings(ed.buffer)") == [
        (2, 1, "One"),
        (6, 2, "Two"),
        (10, 1, "Three"),
    ]
    assert value(ui, "[(s.name, ed.buffer.line_of(s.at)) for s in ed.buffer.syntax.symbols()]") == [
        ("One", 2),
        ("Two", 6),
        ("Three", 10),
    ]


# -- what a buffer has anyway --------------------------------------------------------------------


def test_a_search_several_cursors_and_one_undo_reach_across_the_cells(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "n.ipynb"
    file.write_bytes(
        as_file(
            [code("total = 1", "one"), markdown("The total.", "m"), code("print(total)", "two")]
        )
    )
    ui.open(file)
    ui.idle()
    # A search finds the word in every cell, and puts a selection on each match.
    ui.keys("C-s")
    ui.type("total")
    ui.keys("M-a")
    assert value(ui, "len(ed.view.selections)") == 3
    ui.type("sum")
    assert shape(ui) == [("code", "sum = 1"), ("markdown", "The sum."), ("code", "print(sum)")]
    assert [cell["source"] for cell in saved(ui, file)] == ["sum = 1", "The sum.", "print(sum)"]
    # The typing at the three cursors is one change, which one undo takes back.
    ui.call("undo")
    assert shape(ui) == [
        ("code", "total = 1"),
        ("markdown", "The total."),
        ("code", "print(total)"),
    ]


# -- points from the review of this stage ---------------------------------------------------------


def test_the_outputs_of_a_notebook_that_is_read_only_are_not_cleared(
    ui: HeadlessUI, three: Path
) -> None:
    at(ui, "a = 1")
    line = value(ui, "ed.buffer.text").split("\n").index("print(a)") + 1
    ui.eval("ed.buffer.read_only = True")
    ui.keys("C-c", "C-o")
    ui.idle()
    assert "read-only" in ui.message
    assert below_text(ui, line) == ["1"] and value(ui, "ed.buffer.modified") is False
    ui.keys("C-c", "M-o")
    ui.idle()
    assert "read-only" in ui.message
    assert below_text(ui, line) == ["1"] and value(ui, "ed.buffer.modified") is False
    ui.eval("ed.buffer.read_only = False")
    assert saved(ui, three) == THREE


def copy_second_cell_below_itself(ui: HeadlessUI) -> None:
    """Copy the first code cell as text, marker and all, and change the copy's text."""
    ui.eval(
        "_b = ed.buffer; _t = _b[_b.line_start(5):_b.line_end(7)]; "
        "_b.insert(_b.line_end(7), '\\n' + _t.replace('a = 1', 'copy = 1'))"
    )


def test_a_copy_that_is_moved_above_its_original_does_not_take_its_outputs(
    ui: HeadlessUI, three: Path
) -> None:
    copy_second_cell_below_itself(ui)
    at(ui, "copy = 1")
    ui.keys("C-c", "C-<up>")
    assert [source for _, source in shape(ui)][1:3] == ["copy = 1\nprint(a)", "a = 1\nprint(a)"]
    assert len({c.handle for c in nbcells.parse(value(ui, "ed.buffer.text"))}) == 4
    written = saved(ui, three)
    # The original is as it was, and the copy is a new cell.
    assert written[2] == THREE[1]
    assert written[1]["outputs"] == [] and written[1]["execution_count"] is None
    assert written[1]["id"] not in ("one", "")
    # One undo takes back the move and the handle that the copy was given.
    ui.call("undo")
    assert [source for _, source in shape(ui)][1:3] == ["a = 1\nprint(a)", "copy = 1\nprint(a)"]


def test_a_copy_does_not_take_the_outputs_of_an_original_that_is_deleted(
    ui: HeadlessUI, three: Path
) -> None:
    copy_second_cell_below_itself(ui)
    at(ui, "a = 1")
    ui.keys("C-c", "C-d")
    assert [source for _, source in shape(ui)][1] == "copy = 1\nprint(a)"
    written = saved(ui, three)
    assert written[1]["outputs"] == [] and written[1]["id"] != "one"
    # The original comes back from the kill ring with what it had.
    ui.keys("M-<")
    ui.keys("C-y")
    ui.idle()
    assert saved(ui, three)[0] == THREE[1]


def test_the_only_cell_is_deleted_and_yanked_as_it_was(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "n.ipynb"
    only = code("x", "one", [stream("out\n")], 3)
    file.write_bytes(as_file([only]))
    ui.open(file)
    ui.idle()
    before = value(ui, "ed.buffer.text")
    at(ui, "x")
    ui.keys("C-c", "C-d")
    assert value(ui, "ed.buffer.text") == ""
    ui.keys("C-y")
    ui.idle()
    assert value(ui, "ed.buffer.text") == before
    assert saved(ui, file) == [only]
