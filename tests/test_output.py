"""The output of programs (ENGINE 11.4): the escape sequences, the patterns
that find places, and the writer that puts both in a buffer."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from rig import output
from rig.output import Ansi, Place, find_places
from rig.terminal.screen import BOLD, DEFAULT, UNDERLINE
from rig.testing import Client

# -- escape sequences: no engine ---------------------------------------------------


def fed(*chunks: str) -> list[tuple[str, Any]]:
    ansi = Ansi()
    return [piece for chunk in chunks for piece in ansi.feed(chunk)]


def test_plain_text_is_one_piece_in_the_default_colours() -> None:
    assert fed("hello\n\tworld\n") == [("hello\n\tworld\n", DEFAULT)]


def test_colour_sequences_give_each_part_its_attributes() -> None:
    pieces = fed("a \x1b[31mred\x1b[0m b \x1b[1;4;92mloud\x1b[m\n")
    assert pieces == [
        ("a ", DEFAULT),
        ("red", (1, None, 0)),
        (" b ", DEFAULT),
        ("loud", (10, None, BOLD | UNDERLINE)),
        ("\n", DEFAULT),
    ]


def test_the_256_colours_and_24_bit_colours_are_taken() -> None:
    pieces = fed("\x1b[38;5;208mx\x1b[48;2;1;2;3my\x1b[39;49mz")
    assert pieces == [("x", (208, None, 0)), ("y", (208, "#010203", 0)), ("z", DEFAULT)]


def test_a_colour_is_kept_from_one_chunk_to_the_next() -> None:
    assert fed("\x1b[32mgreen ", "still\x1b[0m") == [
        ("green ", (2, None, 0)),
        ("still", (2, None, 0)),
    ]


@pytest.mark.parametrize(
    "sequence",
    [
        "\x1b[2K",  # erase the line
        "\x1b[1A",  # the cursor up
        "\x1b[?25l",  # hide the cursor
        "\x1b[>4m",  # a private sequence that ends as a colour does
        "\x1b]0;a title\x07",  # an OSC ended by a bell
        "\x1b]8;;http://example.com\x1b\\",  # an OSC ended by ST
        "\x1bPq#0;2;0;0;0\x1b\\",  # a device control string
        "\x1b(B",  # a character set
        "\x1b=",  # an escape of two characters
        "\x07",
        "\x00",
        "\x7f",
    ],
)
def test_the_other_sequences_are_removed(sequence: str) -> None:
    assert fed(f"before{sequence}after") == [("beforeafter", DEFAULT)]


@pytest.mark.parametrize("cut", range(1, 12))
def test_a_sequence_cut_by_the_end_of_a_chunk_is_held(cut: int) -> None:
    data = "a\x1b[1;31mb\x1b]0;t\x07c"
    pieces = fed(data[:cut], data[cut:])
    assert "".join(text for text, _ in pieces) == "abc"
    assert {attr for text, attr in pieces if text != "a"} == {(1, None, BOLD)}


def test_an_escape_that_starts_no_sequence_is_dropped() -> None:
    assert fed("a\x1b[31\nb\n") == [("a[31\nb\n", DEFAULT)]
    assert fed("a\x1b", "\x1b[1mb") == [("a", DEFAULT), ("b", (None, None, BOLD))]


def test_a_carriage_return_is_a_piece_of_its_own() -> None:
    assert fed("10%\r20%\r\n") == [
        ("10%", DEFAULT),
        ("\r", DEFAULT),
        ("20%", DEFAULT),
        ("\r", DEFAULT),
        ("\n", DEFAULT),
    ]


def test_a_backspace_removes_the_character_before_it() -> None:
    assert fed("N\bNA\bA\n") == [("NA\n", DEFAULT)]
    assert fed("\n\bx") == [("\nx", DEFAULT)]  # not back over the end of a line


# -- the patterns: recorded output of each tool, no engine --------------------------


def places(line: str) -> list[tuple[str, str, int, int]]:
    """Each place of LINE: the text that is the link, the file, the line, the column."""
    return [(line[p.start : p.end], p.file, p.line, p.column) for p in find_places(line)]


RECORDED = [
    # Python: a traceback, and a syntax error.
    ('  File "/proj/app/main.py", line 12, in <module>', "/proj/app/main.py", 12, 0),
    ('  File "my app/util.py", line 3, in run', "my app/util.py", 3, 0),
    ('  File "bad.py", line 1', "bad.py", 1, 0),
    # pytest.
    ("tests/test_a.py:5: AssertionError", "tests/test_a.py", 5, 0),
    ("tests/test_a.py:9: in test_two", "tests/test_a.py", 9, 0),
    ("/proj/tests/conftest.py:31: in engine_path", "/proj/tests/conftest.py", 31, 0),
    # ruff: the concise form, and the line of the full form that names the place.
    ("src/a.py:1:8: F401 [*] `os` imported but unused", "src/a.py", 1, 7),
    (" --> src/a.py:1:8", "src/a.py", 1, 7),
    # pyright.
    (
        '  /proj/src/a.py:3:5 - error: "x" is not defined (reportUndefinedVariable)',
        "/proj/src/a.py",
        3,
        4,
    ),
    # tsc, plain and with --pretty.
    ("src/a.ts(12,5): error TS2322: Type 'string' is not assignable.", "src/a.ts", 12, 4),
    ("src/a.ts:12:5 - error TS2322: Type 'string' is not assignable.", "src/a.ts", 12, 4),
    # gcc.
    ("main.c:4:5: error: 'x' undeclared (first use in this function)", "main.c", 4, 4),
    ("In file included from main.c:1:", "main.c", 1, 0),
    ("                 from lib/b.h:2,", "lib/b.h", 2, 0),
    ("Makefile:3: *** missing separator.  Stop.", "Makefile", 3, 0),
    # clang.
    ("./lib/a.h:7:1: note: previous definition is here", "./lib/a.h", 7, 0),
    ("main.c:4:5: error: use of undeclared identifier 'x'", "main.c", 4, 4),
    # rustc, and a panic.
    ("  --> src/main.rs:2:5", "src/main.rs", 2, 4),
    ("thread 'main' panicked at src/main.rs:2:5:", "src/main.rs", 2, 4),
    # go: the compiler, a test, and a line of a panic.
    ("./main.go:5:2: undefined: x", "./main.go", 5, 1),
    ("    main_test.go:10: got 1, want 2", "main_test.go", 10, 0),
    ("\t/proj/main.go:12 +0x1d", "/proj/main.go", 12, 0),
    # MSVC, and a path with a drive.
    (r"C:\src\a.cpp(12): error C2065: 'x': undeclared identifier", r"C:\src\a.cpp", 12, 0),
    (r"C:\src\a.cpp:12:5: error: expected ';'", r"C:\src\a.cpp", 12, 4),
    # Others that the general pattern takes.
    ("    at run (/proj/lib/x.js:12:5)", "/proj/lib/x.js", 12, 4),
    ("~/notes/todo.txt:3:fix this", "~/notes/todo.txt", 3, 0),
]


@pytest.mark.parametrize(("line", "file", "number", "column"), RECORDED)
def test_a_place_is_found_in_the_output_of_each_tool(
    line: str, file: str, number: int, column: int
) -> None:
    assert [found[1:] for found in places(line)] == [(file, number, column)]


def test_the_link_is_the_text_that_names_the_place() -> None:
    assert places("x.c:1:2: error")[0][0] == "x.c:1:2"
    assert places('  File "a b.py", line 3, in f')[0][0] == 'File "a b.py", line 3'
    assert places("a.ts(1,2): error")[0][0] == "a.ts(1,2)"
    assert places("see (lib/a.py:4) and lib/b.py:5.") == [
        ("lib/a.py:4", "lib/a.py", 4, 0),
        ("lib/b.py:5", "lib/b.py", 5, 0),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "FAILED tests/test_a.py::test_one - assert 1 == 2",
        "fetching http://localhost:8080/index.html",
        "error: aborting due to 2 previous errors",
        "  call(12, 5): done",
        "",
    ],
)
def test_a_line_that_names_no_place_has_none(line: str) -> None:
    assert places(line) == []


def test_a_pattern_can_be_added_and_is_tried_before_the_general_one() -> None:
    before = list(output.patterns)
    try:
        output.add_pattern("at-line", r"(?P<file>[\w./]+) at line (?P<line>\d+)")
        names = [pattern.name for pattern in output.patterns]
        assert names.index("at-line") == names.index("file-line-column") - 1
        assert find_places("oops in lib/a.q at line 7") == [Place(8, 25, "lib/a.q", 7, 0)]
        # Adding the name again replaces the pattern where it is.
        output.add_pattern("at-line", r"(?P<file>\S+) @ (?P<line>\d+)(?:,(?P<column>\d+))?")
        assert [pattern.name for pattern in output.patterns] == names
        assert find_places("lib/a.q @ 7,3") == [Place(0, 13, "lib/a.q", 7, 2)]
        with pytest.raises(ValueError, match="no group called line"):
            output.add_pattern("bad", r"(?P<file>\S+)")
    finally:
        output.patterns[:] = before


def test_the_earlier_pattern_has_the_text_that_two_match() -> None:
    table = [
        output.Pattern("first", re.compile(r"(?P<file>\w+\.c):(?P<line>\d+)")),
        output.Pattern("second", re.compile(r"(?P<file>[\w/]+\.c):(?P<line>\d+)")),
    ]
    assert find_places("src/a.c:3 b.c:4", table) == [
        Place(4, 9, "a.c", 3, 0),
        Place(10, 15, "b.c", 4, 0),
    ]


def test_a_relative_file_is_under_the_directory_the_program_ran_in(tmp_path: Path) -> None:
    assert output.resolve("src/a.py", tmp_path) == str(tmp_path / "src" / "a.py")
    assert output.resolve("./src/../a.py", tmp_path) == str(tmp_path / "a.py")
    assert output.resolve("/abs/a.py", tmp_path) == "/abs/a.py"
    assert output.resolve("~/a.py", tmp_path) == str(Path("~/a.py").expanduser())


# -- the writer: a buffer of a running engine ---------------------------------------


def value(client: Client, expr: str) -> Any:
    return eval(client.eval(expr))  # noqa: S307 - a repr from our own engine


LINKS = "[(_b[s.start:s.end], *s.get('jump')) for s in _b.layer('results')]"
COLOURS = "[(_b[s:e], face) for s, e, face, _ in _w.colours(_b, 0, len(_b))]"


@pytest.fixture
def writer(client: Client, tmp_path: Path) -> Client:
    """`_w`, a writer to the buffer `_b`, for a program run in a directory
    that has `a.py` and `src/b.c` in it."""
    root = tmp_path.resolve()
    (root / "src").mkdir()
    (root / "a.py").write_text("one\ntwo\nthree\n")
    (root / "src" / "b.c").write_text("int x;\n")
    client.eval(
        "from rig.output import Writer\n"
        "_old = ed.buffers.get('*out*')\n"
        "if _old is not None: ed.buffers.kill(_old)\n"
        "_b = ed.buffers.new('*out*')\n"
        f"_w = Writer(_b, {str(root)!r})"
    )
    return client


def test_the_writer_adds_text_without_the_sequences(writer: Client) -> None:
    writer.eval(
        "_w.write('plain \\x1b[31mred\\x1b[0m\\n\\x1b[1mbold'); _w.write(' more\\x1b[0m\\n')"
    )
    assert value(writer, "_b.text") == "plain red\nbold more\n"
    assert value(writer, COLOURS) == [("red", "term:1::0"), ("bold more", "term:::1")]
    assert value(writer, "_b.modified") is False  # output is not an edit


def test_places_whose_files_exist_become_links(writer: Client, tmp_path: Path) -> None:
    root = tmp_path.resolve()
    writer.eval(
        "_w.write('a.py:2:3: E1 bad\\n12:30:45 gone.py:1: no such file\\n')\n"
        "_w.write('  File \"src/b.c\", line 1\\nsrc/b.')\n"
    )
    assert value(writer, LINKS) == [
        ("a.py:2:3", str(root / "a.py"), 2, 2),
        ('File "src/b.c", line 1', str(root / "src" / "b.c"), 1, 0),
    ]
    assert value(writer, "_w.places") == 2
    # A line is searched when it is whole, and a last line with no end at the close.
    writer.eval("_w.write('c:1: x')")
    assert value(writer, "_w.places") == 2
    writer.eval("_w.close()")
    assert value(writer, LINKS)[-1] == ("src/b.c:1", str(root / "src" / "b.c"), 1, 0)
    assert value(writer, "(_w.places, _b.text.endswith('src/b.c:1: x\\n'))") == (3, True)
    assert value(writer, "[s.get('result') for s in _b.layer('results')]") == [True] * 3


def test_a_carriage_return_starts_the_line_again(writer: Client) -> None:
    writer.eval("_w.write('start\\n10%\\r\\x1b[32m20%')")
    assert value(writer, "_b.text") == "start\n20%"
    writer.eval(
        "_w.write('\\r'); _w.write('done\\r\\n'); _w.write('next\\r'); _w.write('\\nend\\n')"
    )
    assert value(writer, "_b.text") == "start\ndone\nnext\nend\n"
    assert value(writer, COLOURS) == [("done\nnext\nend\n", "term:2::0")]


def test_the_oldest_output_is_dropped_with_its_links_and_colours(writer: Client) -> None:
    writer.eval(
        "_limit = ed.options.process_output_limit\n"
        "ed.options.process_output_limit = 1000\n"
        "try:\n"
        "    for _i in range(100):\n"
        "        _w.write(f'\\x1b[31m{_i:03}\\x1b[0m a.py:{_i + 1}: ' + 'x' * 20 + '\\n')\n"
        "finally:\n"
        "    ed.options.process_output_limit = _limit"
    )
    text = value(writer, "_b.text")
    lines = text.splitlines()
    assert 1000 <= len(text) <= 1250 + 40 and lines[-1].startswith("099 a.py:100: ")
    links = value(writer, LINKS)
    assert [link[0] for link in links] == [line.split(" ")[1][:-1] for line in lines]
    assert value(writer, COLOURS) == [(line[:3], "term:1::0") for line in lines]
    assert value(writer, "_w.places") == 100


def test_only_so_many_places_are_made_links(writer: Client) -> None:
    writer.eval(
        "ed.options.output_place_limit = 3\n"
        "try:\n"
        "    _w.write(''.join(f'a.py:{i}: x\\n' for i in range(1, 6)))\n"
        "finally:\n"
        "    ed.options.output_place_limit = 2000"
    )
    assert value(writer, "(_w.places, len(_b.layer('results')))") == (5, 3)


def test_a_new_writer_takes_the_place_of_the_last_one(writer: Client) -> None:
    writer.eval("_w.write('\\x1b[31mred\\x1b[0m\\n'); _w2 = Writer(_b, '/')")
    assert value(writer, "[p.__self__ is _w2 for p in _b.providers]") == [True]


def test_a_file_that_is_made_later_is_linked_from_then_on(writer: Client, tmp_path: Path) -> None:
    writer.eval("_w.write('made.py:1: not there yet\\n')")
    assert value(writer, "_w.places") == 0
    (tmp_path.resolve() / "made.py").write_text("x\n")
    writer.eval("_w.write('made.py:1: there now\\n')")
    assert value(writer, "(_w.places, [l[0] for l in " + LINKS + "])") == (1, ["made.py:1"])


def test_a_note_is_not_searched_and_keeps_the_colours_where_they_are(writer: Client) -> None:
    writer.eval(
        "_limit = ed.options.process_output_limit\n"
        "ed.options.process_output_limit = 1000\n"
        "try:\n"
        "    for _i in range(48):\n"
        "        _w.write(f'\\x1b[31m{_i:03}\\x1b[0m ' + 'x' * 20 + '\\n')\n"
        "    _before = len(_b)\n"
        "    _w.note('a.py:1: said by the editor ' + 'y' * 100 + '\\n')\n"
        "finally:\n"
        "    ed.options.process_output_limit = _limit"
    )
    # The note took the buffer past the limit, so the oldest lines went.
    assert value(writer, "len(_b) < _before")
    lines = value(writer, "_b.text").splitlines()
    assert value(writer, COLOURS) == [(line[:3], "term:1::0") for line in lines[:-1]]
    assert value(writer, "(_w.places, len(_b.layer('results')))") == (0, 0)
