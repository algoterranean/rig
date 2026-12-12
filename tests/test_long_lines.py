"""Very long lines (ALG-41, ENGINE 8.3): a line over `long_line_limit` is sent
as the piece around the cursor, and highlighting and bracket matching stop at
the limit."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.display.faces import FaceTable
from rig.display.view import build_line, piece_of, piece_start
from rig.modes.python import PythonMode
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.text import Buffer

# -- which piece -----------------------------------------------------------------------


def test_a_line_within_the_limit_is_one_piece() -> None:
    assert piece_start(100, 100, 50) == 0
    assert piece_start(5_000, 0, 4_000) == 0  # no limit


def test_the_piece_holds_the_cursor_and_moves_in_quarters() -> None:
    limit, length = 1_000, 10_000
    for at in range(0, length + 1, 37):
        start = piece_start(length, limit, at)
        assert start % 250 == 0 and 0 <= start <= length - limit + 249
        assert start <= at <= start + limit
        if 500 <= at <= length - 500:
            # Away from the ends the cursor is past the middle of the piece
            # and not in its last quarter.
            assert 500 <= at - start < 750
    assert piece_start(length, limit, 0) == 0
    assert piece_start(length, limit, 499) == 0
    assert piece_start(length, limit, 750) == 250
    assert piece_start(length, limit, length) == 9_000  # the end of the line is in the last piece
    # A cursor that moves a little does not move the piece.
    assert len({piece_start(length, limit, at) for at in range(3_000, 3_250)}) == 1


def test_the_last_piece_reaches_the_end_of_a_line_of_any_length() -> None:
    for length in (1_001, 1_249, 1_250, 1_251, 1_999, 2_000, 12_345):
        start = piece_start(length, 1_000, length)
        assert start % 250 == 0 and start + 1_000 >= length and start < length


def test_with_the_cursor_elsewhere_the_piece_stays_where_it_was() -> None:
    assert piece_start(10_000, 1_000, None) == 0
    assert piece_start(10_000, 1_000, None, 2_250) == 2_250
    assert piece_start(1_500, 1_000, None, 9_000) == 500  # the line was shortened since


def test_the_ends_of_a_piece_do_not_divide_a_cluster() -> None:
    family = "\U0001f468‍\U0001f469‍\U0001f467"  # one cluster of five code points
    b = Buffer("t", "ab" + family * 8 + "\nshort")
    assert piece_of(b, 2, 10, 0) is None
    assert piece_of(b, 1, 100, 0) is None
    # Ten characters from the start is inside the second family: the piece ends before it.
    assert piece_of(b, 1, 10, 0) == (0, 7)
    # A piece that would start inside a family starts at that family.
    first, last = piece_of(b, 1, 10, 5) or (0, 0)
    assert (first, last) == (2, 12)
    assert b.text[first:last] == family * 2


# -- what is built ---------------------------------------------------------------------


def texts(line: list[Any]) -> list[tuple[int | None, str]]:
    return [(run[0], run[1]) for run in line[1]]


def test_a_piece_is_built_with_a_note_at_each_cut_end() -> None:
    b = Buffer("t", "0123456789" * 10 + "\nnext")
    faces = FaceTable()
    whole = build_line(b, 1, faces, [])
    assert texts(whole) == [(0, "0123456789" * 10)]
    head = build_line(b, 1, faces, [], part=(0, 20), limit=20)
    assert texts(head) == [(0, "01234567890123456789"), (None, " [… 80 characters]")]
    middle = build_line(b, 1, faces, [], part=(40, 60), limit=20)
    assert texts(middle) == [
        (None, "[40 characters …] "),
        (40, "01234567890123456789"),  # the offset is from the start of the line
        (None, " [… 40 characters]"),
    ]
    assert faces.attrs(middle[1][0][2]) == faces.attrs(faces.id_for("comment"))
    tail = build_line(b, 1, faces, [], part=(90, 100), limit=20)
    assert texts(tail) == [(None, "[90 characters …] "), (90, "0123456789")]


def test_only_the_start_of_a_long_line_is_highlighted() -> None:
    b = Buffer("t", "x" * 100)
    faces = FaceTable()
    asked: list[tuple[int, int]] = []

    def provider(buf: Buffer, start: int, end: int) -> list[tuple[int, int, str, int]]:
        asked.append((start, end))
        return [(a, a + 5, "keyword", 0) for a in range(0, end, 10)]

    # The piece is the first 40 characters, of which 30 are within the limit.
    attrs, runs = build_line(b, 1, faces, [provider], part=(0, 40), limit=30)
    assert asked == [(0, 30)]
    plain = [
        (run[0], len(run[1]))
        for run in runs
        if len(run) == 3 and run[2] == 0 and run[0] is not None
    ]
    assert plain == [(5, 5), (15, 5), (25, 15)]
    # A piece beyond the limit is not highlighted at all, and nothing is asked.
    asked.clear()
    attrs, runs = build_line(b, 1, faces, [provider], part=(50, 90), limit=30)
    assert asked == [] and texts([attrs, runs])[1] == (50, "x" * 40)
    # A piece that begins before the limit is highlighted up to it; the
    # provider is asked from the start of the line, where its state is known.
    attrs, runs = build_line(b, 1, faces, [provider], part=(20, 60), limit=30)
    assert asked == [(0, 30)]
    assert [(run[0], len(run[1])) for run in runs if run[0] is not None] == [(20, 5), (25, 35)]


def test_spans_outside_the_piece_are_left_out_and_the_gutter_is_kept() -> None:
    b = Buffer("t", "y" * 100)
    faces = FaceTable()
    layer = b.layer("x")
    layer.add(0, 0, gutter={"column": "signs", "text": "!"})
    layer.add(10, 20, face="string")
    layer.add(55, 65, face="string")
    attrs, runs = build_line(b, 1, faces, [], part=(50, 60), limit=10)
    assert attrs == {"gutter": {"signs": ["!", 0]}}  # a mark at the start of the line still shows
    assert [(run[0], len(run[1])) for run in runs if run[0] is not None] == [(50, 5), (55, 5)]


# -- the scanner and the brackets ------------------------------------------------------


def python(text: str, limit: int, *, tree: bool = False) -> Buffer:
    b = Buffer("t.py", text)
    b.set_mode(PythonMode)
    b.option_values["long_line_limit"] = limit
    # "always": a grammar that would turn the interpreter lock on is loaded all the same.
    b.option_values["tree_sitter"] = "always" if tree else "never"
    return b


def test_the_scanner_reads_only_the_start_of_a_long_line() -> None:
    b = python("x = 1  " + "(" * 30 + ' """ never closed\nprint(1)\n', 20)
    scanner = b.syntax.scanner
    scan = scanner.line(1)
    assert scan.cut and all(at < 20 for at, _ in scan.brackets)
    # The string that opens beyond the limit is not seen, so the next line is code.
    assert scanner.state_at(2) == ("code", "")
    assert not scanner.line(2).cut
    whole = python(b.text, 0)
    assert whole.syntax.scanner.state_at(2) != ("code", "")


def test_a_bracket_beyond_the_limit_is_not_matched() -> None:
    b = python("f(a)" + " " * 30 + "g(b)\n", 20)
    assert b.syntax.matching_bracket(1) == 3 and b.syntax.matching_bracket(3) == 1
    assert b.syntax.matching_bracket(35) is None and b.syntax.matching_bracket(37) is None
    assert python(b.text, 0).syntax.matching_bracket(35) == 37


def test_the_search_for_a_partner_gives_up_at_a_line_that_is_cut() -> None:
    # The partner of the first bracket is beyond the limit of its line.  The
    # bracket on the next line is not it.
    b = python("f(" + "a" * 30 + ")\n)\n", 20)
    assert b.syntax.matching_bracket(1) is None
    assert python(b.text, 0).syntax.matching_bracket(1) == 32
    # And backward: a long line lies between a closer and what looks like its opener.
    c = python("(\n" + "b" * 30 + "(\n)\n", 20)
    closer = c.text.rindex(")")
    assert c.syntax.matching_bracket(closer) is None
    assert python(c.text, 0).syntax.matching_bracket(closer) == c.text.rindex("(")
    assert c.syntax.scanner.enclosing_brackets(closer, closer) is None


def test_a_parse_tree_does_not_give_a_partner_beyond_the_limit() -> None:
    text = "f(" + "a" * 30 + ")\nx = (\n" + "b" * 30 + "\n)\n"
    b = python(text, 20, tree=True)
    if b.syntax.tree is None or b.syntax.tree.ensure() is None:
        pytest.skip("the tree-sitter grammar for python does not load here")
    # The closing bracket of the first line is beyond the limit of its line.
    assert b.syntax.matching_bracket(1) is None
    assert python(text, 0, tree=True).syntax.matching_bracket(1) == 32
    # The tree has read all of the cut line that is between these two, so
    # its answer is right and is given.
    opener, closer = text.index("(", 34), text.rindex(")")
    assert b.syntax.matching_bracket(opener) == closer
    assert b.syntax.matching_bracket(closer) == opener


# -- in a running engine ---------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@pytest.fixture
def ui(tmp_path: Path) -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=12, cols=60) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]\ned.options.long_line_limit = 400")
        yield session


LONG = "".join(f"<{n:04d}>" for n in range(500))  # 3,000 characters, each place can be told


def shown(ui: HeadlessUI, number: int = 1) -> list[tuple[int | None, str]]:
    line = ui.view.lines[number - 1 - ((ui.view.held or (1, 1))[0] - 1)]
    return [(run[0], run[1]) for run in line[1]]


def test_a_long_line_is_sent_as_the_piece_around_the_cursor(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "long.txt"
    file.write_text(f"{LONG}\nshort\n")
    ui.open(file)
    assert shown(ui) == [(0, LONG[:400]), (None, " [… 2,600 characters]")]
    assert shown(ui, 2) == [(0, "short")]
    assert "has lines longer than 400 characters (long_line_limit)" in ui.message
    # The cursor moves through the line as through any other, and the piece follows.
    ui.eval("ed.view.selections.set([(1500, 1500)])")
    runs = shown(ui)
    assert runs[0] == (None, "[1,300 characters …] ") and runs[-1] == (
        None,
        " [… 1,300 characters]",
    )
    assert runs[1] == (1300, LONG[1300:1700])
    assert ui.cursors() == [(1, 1500)]
    said = value(ui, "len(ed.messages)")
    # A small move sends nothing again; the end of the line is the real end.
    held = ui.view.lines[0]
    ui.keys("C-f", "C-f")
    assert ui.view.lines[0] is held
    ui.keys("C-e")
    assert ui.cursors() == [(1, 3000)]
    assert shown(ui) == [(None, "[2,600 characters …] "), (2600, LONG[2600:])]
    ui.keys("C-a")
    assert shown(ui)[0] == (0, LONG[:400])
    assert value(ui, "len(ed.messages)") == said  # the user is told once for a buffer


def test_a_search_finds_a_match_anywhere_in_a_long_line(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "long.txt"
    file.write_text(f"{LONG}\n")
    ui.open(file)
    ui.keys("C-s")
    ui.type("<0333>")
    ui.keys("<return>")
    at = LONG.index("<0333>")
    assert value(ui, "ed.view.cursor.pos") in (at, at + 6)
    text = "".join(run[1] for run in shown(ui) if run[0] is not None)
    assert "<0333>" in text and len(text) == 400


def test_typing_in_a_long_line_edits_the_whole_text(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "long.txt"
    file.write_text(f"{LONG}\n")
    ui.open(file)
    ui.keys("C-e")
    ui.type("END")
    assert value(ui, "ed.buffer.text") == f"{LONG}END\n"
    runs = shown(ui)
    assert runs[-1][1].endswith("<0499>END") and runs[0][0] is None
    # A new line above it gives it another number: the piece is still the cursor's.
    ui.eval("ed.buffer.insert(0, 'top\\n')")
    assert shown(ui, 2)[-1][1].endswith("<0499>END")
    ui.keys("C-x", "C-s")
    assert file.read_text() == f"top\n{LONG}END\n"


def test_a_line_that_is_shortened_is_sent_whole_again(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "long.txt"
    file.write_text(f"{LONG}\n")
    ui.open(file)
    ui.eval("ed.buffer.delete(100, 3000)")
    assert shown(ui) == [(0, LONG[:100])]


def test_a_change_of_the_limit_is_taken_up_by_what_was_scanned_and_sent(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "long.py"
    body = "x = [" + "1, " * 200 + '"""'  # a string opens beyond the limit of 400
    file.write_text(f"{body}\nstill = 'in the string'\n")
    ui.open(file)
    ui.eval("ed.buffer.options.tree_sitter = 'never'\n_s = ed.buffer.syntax.scanner")
    assert value(ui, "(_s.line(1).cut, _s.state_at(2)[0])") == (True, "code")
    assert len(shown(ui)) > 1 and shown(ui)[-1][0] is None
    ui.eval("ed.options.long_line_limit = 0")
    # The whole line is read now: it is not cut, and the next line is in its string.
    assert value(ui, "(_s.line(1).cut, _s.state_at(2)[0])") == (False, "string")
    assert "".join(text for offset, text in shown(ui) if offset is not None) == body
    assert all(offset is not None for offset, _ in shown(ui))
    ui.eval("ed.options.long_line_limit = 100")
    assert value(ui, "(_s.line(1).cut, _s.state_at(2)[0])") == (True, "code")
    assert shown(ui)[-1] == (None, f" [… {len(body) - 100:,} characters]")


def test_no_limit(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.eval("ed.options.long_line_limit = 0")
    file = tmp_path / "long.txt"
    file.write_text(f"{LONG}\n")
    ui.open(file)
    assert shown(ui) == [(0, LONG)]


# -- what only a frontend that typesets is sent (ENGINE 4.3) --------------------------


def test_a_span_for_a_frontend_that_typesets_is_used_only_where_it_does() -> None:
    b = Buffer("t", "| a |\n|---|\n")
    faces = FaceTable()
    layer = b.layer("agent")
    table = {"align": [None], "rows": [[[["a", ["bold"]]]], [[{"math": "x"}]]]}
    layer.add(0, 5, display={"table": table}, typeset=True)
    layer.add(6, 6, line={"hidden": True}, typeset=True)
    layer.add(6, 6, line={"face": "agent-literal"}, typeset=False)
    # One that typesets: the table, with the faces of its cells as ids, and a hidden line.
    first = build_line(b, 1, faces, [], typeset=True)
    sent = first[1][0][1]
    assert sent["covers"] == 5
    assert sent["table"]["rows"] == [[[["a", faces.id_for(("bold",))]]], [[{"math": "x"}]]]
    assert build_line(b, 2, faces, [], typeset=True)[0] == {"hidden": True}
    # One that does not: the text as it was written, in a font of fixed widths.
    assert texts(build_line(b, 1, faces, [])) == [(0, "| a |")]
    assert build_line(b, 2, faces, [])[0] == {"face": faces.id_for("agent-literal")}
