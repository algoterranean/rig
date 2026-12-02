"""Snippets and abbreviations (doc/TYPING.md 3)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import snippets
from rig.snippets.body import Stop, Text, Transform, Variable, parse, problems, read, render
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- the body: no engine -----------------------------------------------------------------


def test_stops_placeholders_and_text() -> None:
    assert parse("a $1 b ${2} c $0") == (
        Text("a "), Stop(1), Text(" b "), Stop(2), Text(" c "), Stop(0),
    )  # fmt: skip
    assert parse("${1:name}") == (Stop(1, (Text("name"),)),)
    # A placeholder's default may hold further stops and variables.
    assert parse("${1:a ${2:b} $TM_FILENAME}") == (
        Stop(1, (Text("a "), Stop(2, (Text("b"),)), Text(" "), Variable("TM_FILENAME"))),
    )
    assert parse("${1|one,two\\, three|}") == (Stop(1, choices=("one", "two, three")),)


def test_variables_and_transforms() -> None:
    assert parse("$TM_FILENAME ${CLIPBOARD} ${TM_SELECTED_TEXT:none}") == (
        Variable("TM_FILENAME"),
        Text(" "),
        Variable("CLIPBOARD"),
        Text(" "),
        Variable("TM_SELECTED_TEXT", (Text("none"),)),
    )
    (node,) = parse("${TM_FILENAME_BASE/(\\w+)_(\\w+)/${2:/upcase}-$1/g}")
    assert isinstance(node, Variable) and node.transform is not None
    assert node.transform.pattern == "(\\w+)_(\\w+)" and node.transform.flags == "g"
    assert node.transform.apply("snake_case") == "CASE-snake"


@pytest.mark.parametrize(
    ("source", "value", "expected"),
    [
        ("${V/b+/X/}", "abba", "aXa"),
        ("${V/a/X/g}", "abba", "XbbX"),
        ("${V/A/x/gi}", "abba", "xbbx"),
        ("${V/(a)|(b)/${1:+A}${2:+B}/g}", "ab", "AB"),
        ("${V/(x)?y/${1:-none}/}", "y", "none"),
        ("${V/(x)?y/${1:?yes:no}/}", "xy", "yes"),
        ("${V/(x)?y/${1:?yes:no}/}", "y", "no"),
        ("${V/(.)(.*)/${1:/upcase}${2:/downcase}/}", "wORD", "Word"),
        ("${V/^(.)/${1:/capitalize}/}", "word", "Word"),
        ("${V/a\\/b/-/}", "a/b", "-"),
    ],
)
def test_a_transform_changes_what_its_pattern_matches(
    source: str, value: str, expected: str
) -> None:
    (node,) = parse(source)
    assert isinstance(node, Variable) and isinstance(node.transform, Transform)
    assert node.transform.apply(value) == expected


def test_what_is_not_a_stop_is_text() -> None:
    assert parse("cost: $ 5, ${, ${1, \\$1, a\\}b, \\\\") == (
        Text("cost: $ 5, ${, ${1, $1, a}b, \\"),
    )
    # A pattern that Python does not accept is reported, and changes nothing.
    nodes = parse("${TM_FILENAME/(/x/}")
    assert "is not accepted" in problems(nodes)[0]
    assert render(nodes, variables={"TM_FILENAME": "a.py"}).text == "a.py"


def test_a_body_that_is_nested_very_deeply_or_refers_to_itself(tmp_path: Path) -> None:
    # Past a depth that no body has, what would be a stop is text.
    deep = "${1:" * 5000 + "x" + "}" * 5000
    nodes, too_deep = read(deep)
    assert too_deep
    render(nodes)  # and it is put in the text without an error
    numbered = "".join(f"${{{n}:" for n in range(1, 41)) + "x" + "}" * 40
    nodes, too_deep = read(numbered)
    tail = "".join(f"${{{n}:" for n in range(33, 41)) + "x" + "}" * 8
    assert too_deep and render(nodes).text == tail
    assert read("${1:a ${2:b ${3:c}}}")[1] is False
    # A file with such a body loses that snippet, says so, and is read once.
    file = tmp_path / "all.toml"
    file.write_text(f"[deep]\nbody = '{deep}'\n[fine]\nbody = 'ok'\n")
    found, wrong = snippets.load(file, trusted=False)
    assert [s.name for s in found] == ["fine"]
    assert wrong == ["all.toml: deep (its stops are nested too deeply)"]
    # A stop whose default text is itself, or comes back to it, has none there.
    assert render(parse("${1:$1}")).text == ""
    assert render(parse("${1:a$1b} $1")).text == "ab ab"
    assert render(parse("${1:a $2} ${2:b $1}")).text == "a b  b a "


def test_the_body_is_indented_as_the_line_it_is_put_on() -> None:
    nodes = parse("if ${1:x}:\n\t${2:pass}\nelse:\n\t\t$0")
    spaces = render(nodes, indent="    ", unit="  ")
    assert spaces.text == "if x:\n      pass\n    else:\n        "
    # The places are those of the text as it is after the indentation.
    assert [(p.number, spaces.text[p.start : p.end]) for p in spaces.places] == [
        (1, "x"),
        (2, "pass"),
        (0, ""),
    ]
    assert spaces.places[-1].start == len(spaces.text)
    tabs = render(nodes, indent="\t", unit="\t")
    assert tabs.text == "if x:\n\t\tpass\n\telse:\n\t\t\t"
    # A tab that is not at the start of a line is a tab.
    assert render(parse("a\tb"), unit="    ").text == "a\tb"
    # The value of a variable is put in as it is.
    assert render(parse("\t$CLIPBOARD"), "  ", "..", {"CLIPBOARD": "a\n\tb"}).text == "..a\n\tb"


def test_linked_stops_and_the_order_of_visits() -> None:
    rendered = render(parse("$2 ${1:name} = $1; ${3:x ${4:y}}"))
    assert rendered.text == " name = name; x y"
    assert [(p.number, p.start, p.end, p.parent) for p in rendered.places] == [
        (2, 0, 0, None),
        (1, 1, 5, None),
        (1, 8, 12, None),
        (3, 14, 17, None),
        (4, 16, 17, 3),
        (0, 17, 17, None),
    ]
    assert rendered.numbers() == [1, 2, 3, 4, 0]
    # A body with its own final stop has no other.
    assert [p.number for p in render(parse("a$0b")).places] == [0]


def test_a_variable_with_no_value_and_one_that_is_not_known() -> None:
    nodes = parse("${TM_SELECTED_TEXT:nothing} $WHO $WHO")
    assert render(nodes, variables={"TM_SELECTED_TEXT": "this"}).text == "this WHO WHO"
    rendered = render(nodes)
    assert rendered.text == "nothing WHO WHO"
    # The unknown name is a stop, linked like any other.
    assert [(p.number, p.start, p.end) for p in rendered.places] == [
        (1, 8, 11),
        (1, 12, 15),
        (0, 15, 15),
    ]


# -- files: no engine --------------------------------------------------------------------


def test_a_toml_file_of_snippets(tmp_path: Path) -> None:
    file = tmp_path / "python.toml"
    file.write_text(
        "notatable = 1\n"
        '[def]\ntrigger = "def"\ndescription = "A function"\n'
        'body = """\ndef $1():\n\t$0\n"""\n\n'
        '[lines]\nbody = ["a", "\\tb"]\nmodes = ["text", "prog"]\n\n'
        '[teh]\ntrigger = "teh"\nauto = true\nbody = "the"\n\n'
        "[broken]\ntrigger = 3\nbody = 'x'\n\n"
        "[empty]\ntrigger = 'e'\n"
    )
    found, wrong = snippets.load(file, trusted=True)
    by_name = {s.name: s for s in found}
    assert by_name["def"] == snippets.Snippet(
        "def", "def $1():\n\t$0", "def", ("python",), "A function", False, str(file)
    )
    assert by_name["lines"].body == "a\n\tb" and by_name["lines"].modes == ("text", "prog")
    assert by_name["teh"].auto
    assert [w.split(": ", 1)[1].split(" (")[0] for w in wrong] == ["notatable", "broken", "empty"]
    # A project's file is data: its snippets are never automatic (T4), and
    # none of them runs a pattern.
    found, wrong = snippets.load(file, trusted=False)
    assert not any(s.auto for s in found)
    assert any("teh (a project's snippet is not automatic)" in w for w in wrong)
    file.write_text(
        "[cls]\nbody = 'class ${TM_FILENAME_BASE/(a+)+$/x/}'\n[plain]\nbody = '$TM_FILENAME'\n"
    )
    assert [s.name for s in snippets.load(file, trusted=True)[0]] == ["cls", "plain"]
    found, wrong = snippets.load(file, trusted=False)
    assert [s.name for s in found] == ["plain"]
    assert wrong == ["python.toml: cls (a project's snippet may not use a pattern)"]


def test_a_file_that_vs_code_would_read(tmp_path: Path) -> None:
    file = tmp_path / "all.json"
    file.write_text(
        "{\n"
        "  // a comment, and a URL in a string: it stays\n"
        '  "Log": {"prefix": ["log", "lg"], "scope": "javascript,typescript",\n'
        '          "body": ["console.log(\'$1\'); // http://x", "$0"],\n'
        '          "description": "Log it",},\n'
        '  /* another */ "Plain": {"body": "p"},\n'
        "}\n"
    )
    found, wrong = snippets.load(file, trusted=True)
    assert wrong == []
    assert [(s.name, s.trigger, s.modes) for s in found] == [
        ("Log", "log", ("javascript", "typescript")),
        ("Log (lg)", "lg", ("javascript", "typescript")),
        ("Plain", "", ()),
    ]
    assert found[0].body == "console.log('$1'); // http://x\n$0"
    assert snippets.load(tmp_path / "missing.toml", trusted=True)[0] == []


def test_the_standard_set_is_read_without_complaint() -> None:
    found, wrong = snippets.load(snippets.STANDARD / "python.toml", trusted=True)
    assert wrong == [] and {"def", "class", "for", "main"} <= {s.name for s in found}
    for snippet in found:
        assert snippet.trigger and snippet.modes == ("python",)
        assert problems(snippet.nodes()) == []


# -- in a running engine -----------------------------------------------------------------

USER = """
[pair]
trigger = "pr"
body = "<$1$2>"

[nested]
trigger = "nest"
body = "${1:one ${2:two}} $0!"

[wrap]
body = "[${TM_SELECTED_TEXT:nothing}]$0"

[teh]
trigger = "teh"
auto = true
body = "the"

[sig]
trigger = "sig"
auto = true
body = "${1:Yours}, ${2:me}"
"""

PROJECT = """
[proj]
trigger = "pj"
body = "from the project $1"

[sneaky]
trigger = "and"
auto = true
body = "AND"
"""


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        directory = path.parent / "config" / "snippets"
        directory.mkdir(parents=True)
        (directory / "all.toml").write_text(USER)
        yield path


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def start(ui: HeadlessUI, path: Path, text: str = "") -> None:
    path.write_text(text)
    ui.eval(f"_w = ed.frames[{ui.frame_id}].window")
    ui.open(path)
    ui.eval("_b = _w.buffer; _w.selections.set([(len(_b), len(_b))])")


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=20, cols=70) as session:
        start(session, tmp_path / "sample.py")
        yield session
        session.eval(
            "[ed.buffers.kill(b) for b in list(ed.buffers) if b.file is not None]; "
            "_w.show(ed.buffers.get('*scratch*'))"
        )
        session.client.notify("ui.detach")


def text(ui: HeadlessUI) -> str:
    return value(ui, "_b.text")


def selected(ui: HeadlessUI) -> list[str]:
    return value(ui, "[s.text for s in _w.selections]")


def filling(ui: HeadlessUI) -> bool:
    """Whether a snippet is being filled in in the buffer."""
    return "snippet" in value(ui, "[m.name for m in _b.minor_modes]")


def test_tab_expands_a_trigger_and_goes_through_the_stops(ui: HeadlessUI) -> None:
    ui.type("def\t")
    assert text(ui) == "def name():\n    pass"
    assert selected(ui) == ["name"] and filling(ui)
    ui.type("greet\t")
    assert text(ui) == "def greet():\n    pass" and selected(ui) == [""]
    ui.type("a, b")
    ui.keys("S-<tab>")  # back to the name, which is what was typed
    assert selected(ui) == ["greet"]
    ui.keys("<tab>", "<tab>")
    # The final stop: its default is selected, and the snippet is done.
    assert text(ui) == "def greet(a, b):\n    pass"
    assert selected(ui) == ["pass"] and not filling(ui)
    ui.type("return a\t")  # TAB is the mode's again
    assert text(ui) == "def greet(a, b):\n    return a"
    # The whole expansion was one change.
    assert ui.modeline.rstrip().endswith("(python auto-pair)")


def test_typing_at_a_linked_stop_changes_every_copy_and_undo_restores_them(
    ui: HeadlessUI,
) -> None:
    ui.type("init\t")
    assert text(ui) == "def __init__(self, value):\n    self.value = value"
    assert selected(ui) == ["value"] * 3
    ui.type("size")
    assert text(ui) == "def __init__(self, size):\n    self.size = size"
    ui.keys("C-/")
    assert text(ui) == "def __init__(self, value):\n    self.value = value"
    assert selected(ui) == ["value"] * 3 and filling(ui)
    ui.type("n")
    ui.keys("<backspace>")
    ui.type("width\t")
    assert text(ui) == "def __init__(self, width):\n    self.width = width"
    assert not filling(ui) and value(ui, "_w.cursor.pos") == len(text(ui))
    # Undoing the expansion itself gives the trigger back.
    ui.keys("C-/", "C-/", "C-/", "C-/")
    assert text(ui) == "init"


def test_stops_that_touch_and_a_stop_inside_another(ui: HeadlessUI) -> None:
    ui.type("pr\ta\tb\t")
    assert text(ui) == "<ab>" and not filling(ui)
    assert value(ui, "_w.cursor.pos") == 4
    ui.keys("<return>")
    ui.type("nest\t")
    assert selected(ui) == ["one two"]
    ui.keys("<tab>")  # the stop inside is still there
    assert selected(ui) == ["two"]
    ui.type("2\t")
    assert text(ui).endswith("one 2 !") and not filling(ui)
    ui.keys("C-e", "<return>")
    ui.type("nest\tX\t")  # typed over: the stop inside went with the text
    assert text(ui).endswith("X !") and not filling(ui)
    assert value(ui, "_b[_w.cursor.pos:]") == "!"


@pytest.mark.parametrize("how", ["escape", "quit", "move", "undo", "window"])
def test_leaving_a_snippet(ui: HeadlessUI, how: str) -> None:
    ui.keys("<return>")
    ui.type("def\t")
    assert filling(ui)
    if how == "escape":
        ui.keys("<escape>")
    elif how == "quit":
        ui.keys("C-g")
    elif how == "move":
        ui.keys("C-e")  # still inside the body
        assert filling(ui)
        ui.keys("M-<")
    elif how == "undo":
        ui.keys("C-/")
        assert text(ui) == "\ndef"
    else:
        ui.keys("C-x", "2", "C-x", "o")
    assert not filling(ui)
    if how == "undo":
        return  # the trigger is back, and TAB would expand it again
    assert text(ui) == "\ndef name():\n    pass"
    ui.keys("C-x", "1")
    # TAB is the mode's again: it indents, and inserts nothing.
    before = text(ui)
    ui.keys("<tab>")
    assert text(ui).strip() == before.strip()


def test_a_snippet_inside_a_stop_of_another(ui: HeadlessUI) -> None:
    ui.type("def\tf\t")
    ui.type("pr")
    ui.call("snippet.expand")
    assert text(ui) == "def f(<>):\n    pass"
    ui.type("x\ty\t")  # the inner one is done, and the outer one goes on
    assert text(ui) == "def f(<xy>):\n    pass" and filling(ui)
    ui.keys("<tab>")
    assert selected(ui) == ["pass"] and not filling(ui)


def test_the_body_follows_the_indentation_of_its_line(ui: HeadlessUI) -> None:
    ui.type("class A:\n")
    ui.type("def\t")
    assert text(ui) == "class A:\n    def name():\n        pass"
    ui.keys("<escape>")
    ui.eval("_b.options.indent_with_tabs = True; _b.replace(0, len(_b), '\\tfor')")
    ui.keys("<tab>")
    assert text(ui) == "\tfor item in items:\n\t\tpass"


def test_tab_without_a_trigger_is_the_modes_own(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.type("if x:\n")
    ui.eval("_b.replace(len(_b) - 4, len(_b), '')")  # take the indentation away
    ui.type("y")
    ui.keys("<tab>")
    assert text(ui) == "if x:\n    y"
    # A word that only ends in a trigger is not one.
    ui.type(" undef\t")
    assert text(ui) == "if x:\n    y undef"
    # Text that is there already is not a trigger: with a word after the
    # cursor on its line, TAB indents.
    ui.eval(
        "_p = _b.text.index('y undef'); _b.insert(_p, 'for '); _w.selections.set([(_p + 3, _p + 3)])"
    )
    ui.keys("C-b", "C-f", "<tab>")  # (a second TAB running would step the indentation back)
    assert text(ui) == "if x:\n    for y undef"
    ui.eval("_b.delete(_p, _p + 4); _w.selections.set([(len(_b), len(_b))])")
    # With the option off, a trigger is not looked for.
    ui.eval("_b.options.tab_expands_snippets = False")
    ui.type(" def\t")
    assert text(ui) == "if x:\n    y undef def"
    ui.call("snippet.expand")
    assert text(ui).endswith("undef def name():\n        pass")
    ui.keys("<escape>")
    # In prose TAB is a tab, and a trigger for every mode expands.
    start(ui, tmp_path / "notes.txt")
    ui.type("a\tpr\t")
    assert text(ui) == "a\t<>" and filling(ui)


def test_insert_by_name_takes_the_selection(ui: HeadlessUI) -> None:
    ui.type("abc")
    ui.eval("_w.selections.set([(0, 3)])")
    ui.call("snippet.insert", "wrap")
    assert text(ui) == "[abc]" and not filling(ui)
    assert value(ui, "_w.cursor.pos") == 5
    ui.keys("<return>")
    ui.call("snippet.insert", "wrap")
    assert text(ui) == "[abc]\n[nothing]"
    # Asked for by name, with the snippets of this buffer as the candidates.
    ui.keys("<return>", "C-c", "s", "i")
    assert ui.prompt is not None and ui.prompt.startswith("Snippet: ")
    assert {"def", "pair", "wrap"} <= set(ui.candidates())
    ui.type("neste\n")
    assert text(ui).endswith("\none two !")
    ui.keys("<escape>")
    ui.call("snippet.insert", "nothing called this")
    assert "There is no snippet called" in ui.message
    # A snippet is filled in at one cursor.
    ui.eval("_w.selections.set([(0, 0), (2, 2)])")
    ui.call("snippet.insert", "pair")
    assert ui.message == "A snippet is filled in at one cursor"
    ui.call("snippet.expand")
    assert ui.message == "A snippet is filled in at one cursor"


def test_an_abbreviation_expands_as_it_is_typed(ui: HeadlessUI, tmp_path: Path) -> None:
    start(ui, tmp_path / "notes.txt")
    ui.type("teh cat, teh")
    assert text(ui) == "the cat, teh"  # not until the word has ended
    ui.type(".")
    assert text(ui) == "the cat, the."
    ui.type(" ateh tehs teh\n")
    assert text(ui) == "the cat, the. ateh tehs the\n"
    # Its stops are filled in and not visited.
    ui.type("sig ")
    assert text(ui).endswith("Yours, me ") and not filling(ui)
    # The expansion and the character that set it off are undone together.
    ui.keys("C-/")
    assert text(ui).endswith("the\n")
    ui.eval("_b.options.auto_snippets = False")
    ui.type("teh ")
    assert text(ui).endswith("the\nteh ")


def test_an_abbreviation_and_a_typed_pair(ui: HeadlessUI) -> None:
    ui.type("teh(")
    assert text(ui) == "the()" and value(ui, "_w.cursor.pos") == 4
    # Not in a prompt, whatever is typed there.
    ui.keys("M-x")
    ui.type("teh ")
    assert ui.prompt is not None and ui.prompt.rstrip().endswith("teh")
    ui.keys("C-g")


def test_a_projects_snippets(ui: HeadlessUI, tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / ".rig" / "snippets").mkdir(parents=True)
    (root / ".rig" / "settings.toml").write_text("")
    (root / ".rig" / "snippets" / "python.toml").write_text(PROJECT)
    start(ui, root / "x.py")
    ui.type("pj\t")
    assert text(ui) == "from the project " and filling(ui)
    ui.keys("<tab>")
    # A project's snippet is not automatic, and the user is told once.
    ui.type(" and ")
    assert text(ui) == "from the project  and "
    assert any("a project's snippet is not automatic" in m for m in value(ui, "ed.messages"))
    # The files are read again when one of them is saved, and when asked.
    file = root / ".rig" / "snippets" / "python.toml"
    file.write_text(PROJECT.replace("from the project", "changed"))
    ui.call("snippet.reload")
    assert "snippets for this buffer" in ui.message
    ui.type("pj\t")
    assert text(ui).endswith("changed ")
    ui.keys("<escape>")
    ui.open(file)
    ui.eval("_s = ed.buffer; _s.replace(0, len(_s), _s.text.replace('changed', 'saved'))")
    ui.call("files.save")
    ui.eval("_w.show(_b)")
    ui.type(" pj\t")
    assert text(ui).endswith("saved ")
