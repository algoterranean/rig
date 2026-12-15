"""The table-driven highlighter (ENGINE 5.9): what a mode can say about its
language, apart from any one language."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from langkit import faces

from rig import modes
from rig.modes import MarkupMode, ProgMode
from rig.syntax.scan import CODE, Scanner, scan_line
from rig.syntax.table import Syntax
from rig.text.buffer import Buffer


@pytest.fixture
def made() -> Iterator[list[str]]:
    """Modes a test defines are taken away again after it."""
    names: list[str] = []
    yield names
    for name in names:
        modes.modes.pop(name, None)


def test_a_table_may_have_several_line_comments_and_a_block_comment_that_starts_like_one() -> None:
    php = Syntax(line_comment="//", more_line_comments=("#",), block_comment=("/*", "*/"))
    assert php.line_comments == ("//", "#")
    assert scan_line("a // b", CODE, php).segments == [(2, 6, "comment")]
    assert scan_line("a # b", CODE, php).segments == [(2, 5, "comment")]
    assert scan_line("a /* b */ c", CODE, php).segments == [(2, 9, "comment")]
    # Lua: "--[[" opens a block, though "--" alone is a line comment.
    lua = Syntax(line_comment="--", block_comment=("--[[", "]]"))
    opened = scan_line("x = 1 --[[ over", CODE, lua)
    assert opened.segments == [(6, 15, "comment")] and opened.end == ("comment", "]]")
    assert scan_line("x = 1 -- to the end", CODE, lua).end == CODE
    assert scan_line("lines ]] y", opened.end, lua).segments == [(0, 8, "comment")]


def test_a_one_character_quote_may_be_let_run_past_its_line() -> None:
    js = Syntax(quotes=("`", '"'), multiline_quotes=("`",))
    assert scan_line("x = `one", CODE, js).end == ("string", "`")
    assert scan_line('x = "one', CODE, js).end == CODE  # an ordinary quote ends with its line
    assert scan_line("two` + y", ("string", "`"), js).segments == [(0, 4, "string")]


def test_a_barrier_ends_what_was_left_open_above_it() -> None:
    table = Syntax(
        quotes=('"""', '"'), line_comment="#", block_comment=("/*", "*/"), barrier="# =="
    )
    buffer = Buffer("t", 'a = """open\nstill\n# == next\nb = 1 /* open\n# == last\nc')
    scanner = Scanner(buffer, table)
    states = [scanner.state_at(n)[0] for n in range(1, 7)]
    assert states == ["code", "string", "code", "code", "code", "code"]
    assert scanner.kind_at(buffer.position(4, 8)) == "comment"
    # Without one, the string runs to the end of the text.
    plain = Scanner(buffer, replace(table, barrier=None))
    assert [plain.state_at(n)[0] for n in range(1, 7)] == ["code"] + ["string"] * 5
    # A line that becomes the barrier, and one that stops being it, change the lines after.
    buffer.replace(buffer.line_start(2), buffer.line_end(2), "# == typed")
    assert [scanner.state_at(n)[0] for n in range(1, 4)] == ["code", "code", "code"]
    buffer.replace(buffer.line_start(2), buffer.line_end(2), "not one")
    buffer.replace(buffer.line_start(3), buffer.line_start(3) + 1, "!")
    assert [scanner.state_at(n)[0] for n in range(1, 5)] == ["code", "string", "string", "string"]


def test_what_a_mode_can_say_of_its_words(made: list[str]) -> None:
    class Sample(ProgMode):
        name = "sample-words"
        syntax = replace(ProgMode.syntax, line_comment="//", symbol_chars="-")
        keywords = frozenset({"let", "fn", "if"})
        constants = frozenset({"nil"})
        types = frozenset({"int"})
        builtins = frozenset({"print"})
        definers = {"fn": "function"}
        calls = True
        capital_types = True
        capital_constants = True
        decorator = "@"

    made.append("sample-words")
    assert faces("sample-words", "fn area(w int) Shape { if w == nil { print(w) } }")[0] == [
        ("fn", "keyword"), ("area", "function"), ("int", "type"), ("Shape", "type"),
        ("if", "keyword"), ("nil", "constant"), ("print", "function"),
    ]  # fmt: skip
    # By how a name is written: a call, a type, a constant.
    assert faces("sample-words", "let x = compute(MAX_SIZE, Widget.new, a)")[0] == [
        ("let", "keyword"), ("compute", "function"), ("MAX_SIZE", "constant"), ("Widget", "type"),
    ]  # fmt: skip
    # A keyword before "(" is still a keyword; a symbol character is part of a name.
    assert faces("sample-words", "if(x) { let-it-be(1) } // fn")[0] == [
        ("if", "keyword"), ("let-it-be", "function"), ("1", "number"), ("// fn", "comment"),
    ]  # fmt: skip
    assert faces("sample-words", "  @cached.for(3)\nfn f")[0] == [
        ("@cached.for", "decorator"),
        ("3", "number"),
    ]
    assert faces("sample-words", "x = 1.5e3 + 0xFF")[0] == [("1.5e3", "number"), ("0xFF", "number")]


def test_words_may_match_whatever_their_case(made: list[str]) -> None:
    class Sample(ProgMode):
        name = "sample-case"
        keywords = frozenset({"select", "from"})
        types = frozenset({"integer"})
        ignore_case = True

    made.append("sample-case")
    assert faces("sample-case", "SELECT a From t; x INTEGER")[0] == [
        ("SELECT", "keyword"), ("From", "keyword"), ("INTEGER", "type"),
    ]  # fmt: skip


def test_rules_come_before_words_and_keep_out_of_strings_and_comments(made: list[str]) -> None:
    class Sample(MarkupMode):
        name = "sample-rules"
        syntax = replace(MarkupMode.syntax, line_comment="%", quotes=('"',))
        keywords = frozenset({"key"})
        rules = (
            (r"^#+ .*", "keyword"),  # the whole line
            (r"(\w+)(=)(\w+)", {1: "type", 3: "constant"}),  # a face for each group
            (r"\[[^\]]*", "function"),
            (r"(?P<broken", "keyword"),  # not a regular expression: left out, the rest stand
        )

    made.append("sample-rules")
    assert faces("sample-rules", "# a key heading")[0] == [("# a key heading", "keyword")]
    assert faces("sample-rules", "key name=value key")[0] == [
        ("key", "keyword"), ("name", "type"), ("value", "constant"), ("key", "keyword"),
    ]  # fmt: skip
    # What is in a string or a comment is that, and no rule's.
    assert faces("sample-rules", 'x "a=b" y % c=d')[0] == [
        ('"a=b"', "string"),
        ("% c=d", "comment"),
    ]
    # A rule that would take part of a string takes nothing.
    assert faces("sample-rules", '[one "two] three"')[0] == [('"two] three"', "string")]
    # A markup mode does nothing to the text as it is typed: no pairs, no indenting.
    from langkit import buffer_in

    buffer = buffer_in("sample-rules", "x")
    assert buffer.minor_modes == [] and "auto_indent" not in type(buffer.mode).defaults


def test_a_mode_is_named_to_the_user_by_its_label(made: list[str]) -> None:
    class Sample(ProgMode):
        name = "sample-label"
        label = "C++"

    made.append("sample-label")
    assert Sample.display() == "C++" and modes.lookup("python").display() == "Python"


def test_text_that_is_not_in_a_buffer_is_coloured_as_its_mode_would_colour_it() -> None:
    from rig.modes.shells import ShellMode
    from rig.syntax.highlight import highlight_text

    text = "cd /tmp && echo 'a b' # done"
    found = {text[start:end]: face for start, end, face in highlight_text(text, ShellMode)}
    # A parse tree, where there is one, may colour more than the table does.
    assert found["'a b'"] == "string"
    assert found["# done"] == "comment"
    runs = highlight_text(text, ShellMode)
    assert all(a[1] <= b[0] for a, b in zip(runs, runs[1:], strict=False))
    assert highlight_text("", ShellMode) == ()


def test_colouring_text_that_is_not_in_a_buffer_does_not_enable_its_mode() -> None:
    from rig.hooks import mode_enabled
    from rig.modes.shells import ShellMode
    from rig.syntax.highlight import highlight_text

    enabled: list[object] = []

    def seen(buffer: object, mode: object) -> None:
        enabled.append(mode)

    mode_enabled.add(seen)
    try:
        assert highlight_text("echo 'not enabled'", ShellMode)
    finally:
        mode_enabled.remove(seen)
    assert enabled == []
