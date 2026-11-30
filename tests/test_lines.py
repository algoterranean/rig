"""The small text commands against a running engine (ENGINE 7.8): several
cursors, the undo step, and the option that cleans on save.  What the
commands do to text alone is in `tests/test_transform.py`."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.testing import Client, running_engine
from rig.testing.headless import HeadlessUI

SETUP = """
from rig.keymap import global_map
global_map.bind("C-c s", "sort_lines")
global_map.bind("C-c n", "sort_lines_by_number")
"""


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        with Client(path) as c:
            c.eval(SETUP)
        yield path


@pytest.fixture
def ui(engine: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=12, cols=60) as session:
        session.eval(
            f"_w = ed.frames[{session.frame_id}].window; _b = ed.buffers.new('test'); _w.show(_b)"
        )
        yield session
        session.client.notify("ui.detach")
        session.client.eval("ed.buffers.kill(_b)")


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def put(ui: HeadlessUI, text: str, *ranges: tuple[int, int]) -> None:
    """Make TEXT the buffer's text, with selections at RANGES as (anchor, head)."""
    chosen = list(ranges) or [(0, 0)]
    ui.eval(f"_b.replace(0, len(_b), {text!r}); _w.selections.set({chosen!r})")


def text(ui: HeadlessUI) -> str:
    return value(ui, "_b.text")


def ranges(ui: HeadlessUI) -> list[tuple[int, int]]:
    return value(ui, "_w.selections.ranges()")


def at(body: str, mark: str = "|") -> tuple[str, list[tuple[int, int]]]:
    """BODY without its marks, and a cursor where each mark was."""
    places: list[tuple[int, int]] = []
    while mark in body:
        index = body.index(mark)
        places.append((index, index))
        body = body[:index] + body[index + 1 :]
    return body, places


def marked(ui: HeadlessUI) -> str:
    """The buffer's text with `|` at each cursor and `[`, `]` around each selection."""
    out = text(ui)
    for anchor, head in reversed(ranges(ui)):
        if anchor == head:
            out = out[:head] + "|" + out[head:]
        else:
            low, high = sorted((anchor, head))
            out = out[:low] + "[" + out[low:high] + "]" + out[high:]
    return out


def run(ui: HeadlessUI, body: str, *keys: str) -> str:
    """Put BODY in the buffer with cursors at its marks, press KEYS, and
    return the text with the cursors marked."""
    plain, places = at(body)
    put(ui, plain, *places)
    ui.keys(*keys)
    return marked(ui)


# -- joining ---------------------------------------------------------------------


def test_join_lines_leaves_one_space_and_the_cursor_at_the_join(ui: HeadlessUI) -> None:
    assert run(ui, "on|e   \n    two\nthree", "M-^") == "one| two\nthree"
    assert run(ui, "f(\n    x,|\n    y\n)", "M-^") == "f(\n    x,| y\n)"


def test_join_lines_leaves_no_space_beside_a_bracket(ui: HeadlessUI) -> None:
    assert run(ui, "|f(\n    x\n)", "M-^", "M-^") == "f(x|)"


def test_join_lines_joins_all_the_lines_of_a_selection(ui: HeadlessUI) -> None:
    put(ui, "a\n  b\n  c\nd", (0, 7))  # from the first line into the third
    ui.keys("M-^")
    assert text(ui) == "a b c\nd"
    put(ui, "a\nb\nc\nd", (0, 4))  # ends at the start of the third line: not touched
    ui.keys("M-^")
    assert text(ui) == "a b\nc\nd"


def test_join_lines_with_several_cursors(ui: HeadlessUI) -> None:
    # Two cursors on one line join it once, and one on each of two lines joins both.
    assert run(ui, "a|a |a\nb\nc\nd", "M-^") == "aa a| b\nc\nd"
    assert run(ui, "a|\nb|\nc\nd", "M-^") == "a| b| c\nd"
    assert run(ui, "a|\nb\nc|\nd\ne", "M-^") == "a| b\nc| d\ne"


def test_join_lines_is_one_undo_step(ui: HeadlessUI) -> None:
    assert run(ui, "a|\nb\nc|\nd", "M-^") == "a| b\nc| d"
    ui.keys("C-/")
    assert marked(ui) == "a|\nb\nc|\nd"


def test_join_lines_on_the_last_line_says_so(ui: HeadlessUI) -> None:
    assert run(ui, "a\nb|", "M-^") == "a\nb|"
    assert ui.message == "There is no line below to join"


# -- moving and copying ------------------------------------------------------------


def test_move_line_down_and_up(ui: HeadlessUI) -> None:
    assert run(ui, "o|ne\ntwo\nthree", "M-S-<down>") == "two\no|ne\nthree"
    ui.keys("M-S-<down>")
    assert marked(ui) == "two\nthree\no|ne"  # the last line has no line break after it
    ui.keys("M-S-<down>")
    assert marked(ui) == "two\nthree\no|ne" and ui.message == "There is no line to move past"
    ui.keys("M-S-<up>", "M-S-<up>")
    assert marked(ui) == "o|ne\ntwo\nthree"
    ui.keys("M-S-<up>")
    assert marked(ui) == "o|ne\ntwo\nthree"


def test_move_line_moves_every_line_that_a_selection_touches(ui: HeadlessUI) -> None:
    put(ui, "a\nbb\ncc\nd\n", (3, 6))  # from inside "bb" to inside "cc"
    ui.keys("M-S-<down>")
    assert marked(ui) == "a\nd\nb[b\nc]c\n"
    ui.keys("M-S-<up>", "M-S-<up>")
    assert marked(ui) == "b[b\nc]c\na\nd\n"
    put(ui, "a\nbb\ncc\nd", (2, 5))  # whole of "bb": the selection ends at the start of "cc"
    ui.keys("M-S-<down>")
    assert marked(ui) == "a\ncc\n[bb\n]d"


def test_move_line_with_several_cursors(ui: HeadlessUI) -> None:
    # Two cursors on one line move it once.
    assert run(ui, "a\n|b|b\nc", "M-S-<up>") == "|b|b\na\nc"
    # Lines next to one another move as one block, so they keep their order.
    assert run(ui, "a\nb|\nc|\nd", "M-S-<up>") == "b|\nc|\na\nd"
    assert run(ui, "a|\nb|\nc", "M-S-<up>") == "a|\nb|\nc"  # at the top already
    # Lines apart from one another each move.
    assert run(ui, "a|\nb\nc|\nd\ne", "M-S-<down>") == "b\na|\nd\nc|\ne"


def test_move_line_is_one_undo_step(ui: HeadlessUI) -> None:
    assert run(ui, "a|\nb\nc|\nd\ne", "M-S-<down>") == "b\na|\nd\nc|\ne"
    ui.keys("C-/")
    assert marked(ui) == "a|\nb\nc|\nd\ne"


def test_duplicate_line_copies_below_and_the_cursor_goes_to_the_copy(ui: HeadlessUI) -> None:
    assert run(ui, "on|e\ntwo", "C-c", "d") == "one\non|e\ntwo"
    assert run(ui, "one\ntw|o", "C-c", "d") == "one\ntwo\ntw|o"
    assert run(ui, "on|e\ntwo", "C-u", "3", "C-c", "d") == "one\none\none\non|e\ntwo"


def test_duplicate_line_copies_the_lines_of_a_selection(ui: HeadlessUI) -> None:
    put(ui, "a\nbb\ncc\nd", (3, 6))
    ui.keys("C-c", "d")
    assert marked(ui) == "a\nbb\ncc\nb[b\nc]c\nd"


def test_duplicate_line_with_several_cursors(ui: HeadlessUI) -> None:
    assert run(ui, "|a|a\nb", "C-c", "d") == "aa\n|a|a\nb"  # one copy of the line
    assert run(ui, "a|\nb|\nc", "C-c", "d") == "a\na|\nb\nb|\nc"  # each line below itself
    ui.keys("C-/")
    assert marked(ui) == "a|\nb|\nc"


def test_duplicate_line_leaves_the_kill_ring_alone(ui: HeadlessUI) -> None:
    put(ui, "killed\nkept", (0, 0))
    ui.keys("C-k")
    assert run(ui, "kep|t", "C-c", "d", "C-y") == "kept\nkepkilled|t"


# -- case ------------------------------------------------------------------------


def test_case_of_the_word_after_the_cursor(ui: HeadlessUI) -> None:
    assert run(ui, "|one two three", "M-u") == "ONE| two three"
    ui.keys("M-c", "M-l")
    assert marked(ui) == "ONE Two three|"
    assert run(ui, "on|E TWO", "M-c") == "onE| TWO"  # from the cursor, as in Emacs
    assert run(ui, "|one two three", "C-u", "2", "M-u") == "ONE TWO| three"
    assert run(ui, "one two| three", "M--", "M-u") == "one TWO| three"


def test_case_of_a_selection_keeps_it_selected(ui: HeadlessUI) -> None:
    put(ui, "one two three", (4, 13))
    ui.keys("M-u")
    assert marked(ui) == "one [TWO THREE]"
    ui.keys("M-c")
    assert marked(ui) == "one [Two Three]"
    put(ui, "one two", (7, 4))  # selected backwards: the cursor stays at the start
    ui.keys("M-u")
    assert ranges(ui) == [(7, 4)] and text(ui) == "one TWO"


def test_case_that_changes_the_length_leaves_the_cursors_right(ui: HeadlessUI) -> None:
    # Upper case of the sharp s is two letters.
    put(ui, "straße straße end", (0, 6), (7, 13))
    ui.keys("M-u")
    assert marked(ui) == "[STRASSE] [STRASSE] end"
    ui.keys("C-/")
    assert marked(ui) == "[straße] [straße] end"
    assert run(ui, "|straße |straße x|", "M-u") == "STRASSE| STRASSE| x|"
    # Lower case of the dotted capital I is a letter and a combining dot.
    put(ui, "İİ x", (0, 2))
    ui.keys("M-l")
    assert ranges(ui) == [(0, 4)] and text(ui) == "i̇i̇ x"


# -- sorting ---------------------------------------------------------------------


def test_sort_lines_sorts_the_lines_of_the_selection(ui: HeadlessUI) -> None:
    put(ui, "head\npear\nfig\napple\ntail", (7, 14))  # from inside "pear" to the end of "fig"
    ui.call("sort_lines")
    assert marked(ui) == "head\n[fig\npear]\napple\ntail"
    put(ui, "c\nb\na\n", (0, 6))  # ends at the start of the empty last line
    ui.call("sort_lines")
    assert marked(ui) == "[a\nb\nc]\n"


def test_sort_lines_in_reverse_with_a_prefix_argument(ui: HeadlessUI) -> None:
    put(ui, "b\nc\na", (0, 5))
    ui.keys("C-u", "C-c", "s")
    assert text(ui) == "c\nb\na"
    put(ui, "x 10\nx 9\nx 100", (0, 14))
    ui.keys("C-c", "n")
    assert text(ui) == "x 9\nx 10\nx 100"
    ui.keys("C-u", "C-c", "n")
    assert text(ui) == "x 100\nx 10\nx 9"


def test_sort_lines_variants(ui: HeadlessUI) -> None:
    put(ui, "b\nA\na\nB", (0, 7))
    ui.call("sort_lines_ignoring_case")
    assert text(ui) == "A\na\nb\nB"
    put(ui, "b\na\nb\na", (0, 7))
    ui.call("sort_lines_unique")
    assert marked(ui) == "[a\nb]"


def test_sort_lines_sorts_each_selection_by_itself(ui: HeadlessUI) -> None:
    put(ui, "b\na\n--\nd\nc", (0, 3), (7, 10))
    ui.call("sort_lines")
    assert marked(ui) == "[a\nb]\n--\n[c\nd]"
    ui.keys("C-/")
    assert marked(ui) == "[b\na]\n--\n[d\nc]"


def test_sort_lines_needs_a_selection(ui: HeadlessUI) -> None:
    put(ui, "b\na", (0, 0))
    ui.keys("C-c", "s")
    assert text(ui) == "b\na" and ui.message == "Select the lines to sort"


# -- filling ---------------------------------------------------------------------


def test_fill_paragraph_reflows_to_the_fill_column(ui: HeadlessUI) -> None:
    ui.eval("_b.options.fill_column = 20")
    body = "before\n\nthe quick brown fox jumps over\nthe lazy\ndog\n\nafter"
    assert run(ui, body.replace("jumps", "ju|mps"), "M-q") == (
        "before\n\nthe quick brown fox\nju|mps over the lazy\ndog\n\nafter"
    )
    ui.keys("C-/")
    assert marked(ui) == body.replace("jumps", "ju|mps")


def test_fill_paragraph_keeps_the_indentation(ui: HeadlessUI) -> None:
    ui.eval("_b.options.fill_column = 16")
    assert run(ui, "    |one two three\n  four five six seven", "M-q") == (
        "    |one two\n  three four\n  five six seven"
    )


def test_fill_paragraph_counts_wide_characters_as_two(ui: HeadlessUI) -> None:
    ui.eval("_b.options.fill_column = 12")
    assert run(ui, "|中文中文 中文 中", "M-q") == "|中文中文\n中文 中"


def test_fill_paragraph_fills_each_paragraph_of_the_selection(ui: HeadlessUI) -> None:
    ui.eval("_b.options.fill_column = 9")
    put(ui, "one two three\n\nfour five six\n\nseven eight nine", (2, 20))
    ui.keys("M-q")
    assert text(ui) == "one two\nthree\n\nfour five\nsix\n\nseven eight nine"
    assert ranges(ui) == [(2, 20)]


def test_fill_paragraph_with_several_cursors(ui: HeadlessUI) -> None:
    ui.eval("_b.options.fill_column = 9")
    assert run(ui, "one two th|ree\n\nfour five s|ix", "M-q") == (
        "one two\nth|ree\n\nfour five\ns|ix"
    )


def test_fill_paragraph_in_source_code_reflows_only_the_comment(ui: HeadlessUI) -> None:
    ui.eval("_b.set_mode('python'); _b.options.fill_column = 24")
    body = (
        "def f():\n"
        "    # one two three four |five six\n"
        "    # seven\n"
        "    #\n"
        "    # another paragraph\n"
        "    x = 1  # not this\n"
    )
    assert run(ui, body, "M-q") == (
        "def f():\n"
        "    # one two three four\n"
        "    # |five six seven\n"
        "    #\n"
        "    # another paragraph\n"
        "    x = 1  # not this\n"
    )
    plain, places = at("def f():\n    x| = 1  # a comment after code\n")
    put(ui, plain, *places)
    ui.keys("M-q")
    assert text(ui) == plain and ui.message == "No comment here to fill"


def test_fill_paragraph_does_not_take_a_marker_in_a_string_for_a_comment(ui: HeadlessUI) -> None:
    ui.eval("_b.set_mode('python'); _b.options.fill_column = 12")
    plain, places = at('s = """\n# |one two three four\n"""\n')
    put(ui, plain, *places)
    ui.keys("M-q")
    assert text(ui) == plain


# -- trailing whitespace -----------------------------------------------------------


def test_delete_trailing_whitespace_cleans_the_buffer(ui: HeadlessUI) -> None:
    put(ui, "one  \n\ttwo\t\n\n   \nthree", (4, 4))  # the cursor is in the spaces after "one"
    ui.call("delete_trailing_whitespace")
    assert marked(ui) == "one|\n\ttwo\n\n\nthree" and ui.message == "Cleaned 3 lines"
    ui.keys("C-/")
    assert text(ui) == "one  \n\ttwo\t\n\n   \nthree"
    ui.call("delete_trailing_whitespace")
    ui.call("delete_trailing_whitespace")
    assert ui.message == "No trailing whitespace"


def test_delete_trailing_whitespace_cleans_only_the_lines_of_a_selection(ui: HeadlessUI) -> None:
    put(ui, "a \nb \nc \nd ", (3, 7))
    ui.call("delete_trailing_whitespace")
    assert text(ui) == "a \nb\nc\nd "


def test_the_option_cleans_a_buffer_as_it_is_saved(ui: HeadlessUI, tmp_path: Path) -> None:
    path = tmp_path / "notes.txt"
    path.write_text("kept  \n")
    ui.open(path)
    ui.keys("M->")
    ui.type("more  ")
    ui.keys("C-x", "C-s")
    assert path.read_text() == "kept  \nmore  "  # the option is off unless it is set
    ui.eval("ed.buffer.options.trim_trailing_whitespace = True")
    ui.type(" ")
    ui.keys("C-x", "C-s")
    assert path.read_text() == "kept\nmore"
    assert value(ui, "(ed.buffer.text, ed.buffer.modified)") == ("kept\nmore", False)
    ui.keys("C-/")  # the cleaning is undone with the command that saved
    assert value(ui, "ed.buffer.text") == "kept  \nmore   "
    ui.eval("ed.buffers.kill(ed.buffer)")


def test_a_project_can_set_the_option(ui: HeadlessUI, tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / ".rig").mkdir(parents=True)
    (root / ".rig" / "settings.toml").write_text("[options]\ntrim_trailing_whitespace = true\n")
    (root / "in.txt").write_text("x \n")
    (tmp_path / "out.txt").write_text("x \n")
    for path, cleaned in ((root / "in.txt", "x\ny\n"), (tmp_path / "out.txt", "x \ny \n")):
        ui.open(path)
        ui.keys("M->")
        ui.type("y \n")
        ui.keys("C-x", "C-s")
        assert path.read_text() == cleaned
        ui.eval("ed.buffers.kill(ed.buffer)")


# -- transposing -------------------------------------------------------------------


def test_transpose_words(ui: HeadlessUI) -> None:
    assert run(ui, "one |two three", "M-t") == "two one| three"
    assert run(ui, "one t|wo three", "M-t") == "one three two|"
    assert run(ui, "one, two|; three", "M-t") == "one, three; two|"  # what is between stays
    assert run(ui, "one two|", "M-t") == "two one|"  # at the end, the two words before
    assert run(ui, "one|", "M-t") == "one|"


def test_transpose_expressions(ui: HeadlessUI) -> None:
    assert run(ui, "f(a, b)| [1, 2]", "C-M-t") == "f[1, 2] (a, b)|"
    assert run(ui, "foo.bar| (x y)", "C-M-t") == "foo.(x y) bar|"
    assert run(ui, "(a |b)", "C-M-t") == "(b a|)"
    assert run(ui, "(a b|)", "C-M-t") == "(a b|)"  # nothing after it inside the brackets
    assert run(ui, "(|a b)", "C-M-t") == "(|a b)"  # and nothing before it


def test_transpose_lines(ui: HeadlessUI) -> None:
    assert run(ui, "one\ntw|o\nthree", "C-x", "C-t") == "two\none\n|three"
    ui.keys("C-x", "C-t")
    assert marked(ui) == "two\nthree\none|"  # the line before is carried down
    assert run(ui, "o|ne\ntwo\nthree", "C-x", "C-t") == "two\none\n|three"
    assert run(ui, "only|", "C-x", "C-t") == "only|"


def test_two_cursors_on_one_unit_transpose_it_once(ui: HeadlessUI) -> None:
    assert run(ui, "1\n2|2|\n3", "C-x", "C-t") == "22\n1\n|3"
    assert run(ui, "o|n|e two three", "M-t") == "two one| three"
    assert run(ui, "f|o|o (x) y", "C-M-t") == "(x) foo| y"
    # Cursors on lines next to one another carry the line above past both.
    assert run(ui, "1\n2|\n3|\n4", "C-x", "C-t") == "2\n3\n|1\n|4"
    ui.keys("C-/")
    assert marked(ui) == "1\n2|\n3|\n4"
    # A pair that overlaps one already taken is left alone.
    assert run(ui, "a |b |c d", "M-t") == "b a| |c d"


def test_transposing_with_several_cursors(ui: HeadlessUI) -> None:
    assert run(ui, "a |b\nc |d", "M-t") == "b a|\nd c|"
    ui.keys("C-/")
    assert marked(ui) == "a |b\nc |d"
    assert run(ui, "1\n2|\n3\n4\n5|\n6", "C-x", "C-t") == "2\n1\n|3\n5\n4\n|6"
