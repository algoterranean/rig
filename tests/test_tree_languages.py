"""Highlighting from a parse tree (ALG-6): the languages whose grammars load
on this Python, each against a sample that shows what a parse tree knows and
the table does not.

Loading the parser in a free-threaded Python turns the GIL on unless it is
started with `PYTHON_GIL=0`, so each sample is highlighted in a process of
its own that is.  A grammar that is not installed, or does not load, skips
its test: the table highlights that language either way (`test_languages`).
With `RIG_REQUIRE_GRAMMARS` set, as CI's job for the grammars sets it, a
pinned grammar that does not load fails its test.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from functools import cache
from typing import Any

import pytest

SCRIPT = """
import json, sys
import rig.editor
from rig import modes
from rig.text.buffer import Buffer

mode, text = sys.argv[1], sys.stdin.read()
buffer = Buffer("sample", text)
buffer.options.tree_sitter = "always"
buffer.set_mode(modes.lookup(mode))
tree = buffer.syntax.tree
highlighter = buffer.locals["_highlighter"]
lines, kinds = [], []
for line in range(1, buffer.line_count + 1):
    start, end = buffer.line_start(line), buffer.line_end(line)
    # For each character the face of the capture that wins there, which is
    # the later pattern's: this is how the view resolves them.
    top = [(None, "")] * (end - start)
    for a, b, face, priority in highlighter(buffer, start, end):
        for at in range(a - start, b - start):
            if top[at][0] is None or top[at][0] < priority:
                top[at] = (priority, face)
    runs, at = [], 0
    while at < len(top):
        face = top[at][1]
        stop = at
        while stop < len(top) and top[stop][1] == face:
            stop += 1
        if face and face != "default":
            runs.append([buffer[start + at : start + stop], face])
        at = stop
    lines.append(runs)
    # c for code, s for a string, m for a comment: what a command is told.
    kinds.append("".join({"code": "c", "string": "s", "comment": "m"}[buffer.syntax.kind_at(p)] for p in range(start, end)))
parsed = tree.ensure() if tree is not None else None
errors = parsed is None or parsed.root_node.has_error
print(json.dumps({"tree": tree is not None, "from_tree": highlighter.from_tree, "errors": errors, "lines": lines, "kinds": kinds}))
"""


@cache
def loads(grammar: str) -> bool:
    """Whether the parser and GRAMMAR can be loaded in a process started for
    it: from a library the editor built (in `$RIG_GRAMMARS_DIR`, or the
    data directory), or from the grammar's Python package."""
    probe = (
        "import tree_sitter\n"
        "from rig.syntax import tree\n"
        f"tree_sitter.Parser(tree_sitter.Language(tree._language_handle({grammar!r})))\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", probe], env={**os.environ, "PYTHON_GIL": "0"},
        capture_output=True, check=False,
    )  # fmt: skip
    return done.returncode == 0


def needs(*names: str) -> None:
    """Skip the test if one of these grammars does not load.  Where the
    pinned grammars are said to have been built (CI's job for them), a pinned
    one that does not load is a failure, not a test to pass over."""
    from rig.syntax import grammars

    for grammar in names:
        if not loads(grammar):
            if os.environ.get("RIG_REQUIRE_GRAMMARS") and grammar in grammars.pins():
                pytest.fail(f"the pinned grammar for {grammar} is required here and does not load")
            pytest.skip(f"the tree-sitter grammar for {grammar} does not load here")


def run(mode: str, grammar: str, text: str) -> dict[str, Any]:
    needs(grammar)
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT, mode], input=text, text=True, capture_output=True,
        env={**os.environ, "PYTHON_GIL": "0"}, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["tree"] is True and result["from_tree"] > 0  # it was the tree that answered
    return result


def tree_faces(mode: str, grammar: str, text: str) -> list[list[tuple[str, str]]]:
    """For each line: the runs of text that have a face, as the view shows them."""
    return [[(piece, face) for piece, face in line] for line in run(mode, grammar, text)["lines"]]


def tree_kinds(mode: str, grammar: str, text: str) -> list[str]:
    """For each line, a letter for each character: c code, s string, m comment."""
    return run(mode, grammar, text)["kinds"]


def faces_and_kinds(
    mode: str, grammar: str, text: str
) -> tuple[list[list[tuple[str, str]]], list[str]]:
    """Both of the above, from one run of a sample that parses without an
    error.  Around an error the table is asked what is a string or a comment,
    and not the tree: a sample with one would test the table's answers."""
    result = run(mode, grammar, text)
    assert result["errors"] is False, f"the sample for {grammar} does not parse"
    return [[(piece, face) for piece, face in line] for line in result["lines"]], result["kinds"]


def test_javascript_from_a_parse_tree() -> None:
    lines = tree_faces(
        "javascript",
        "javascript",
        "const half = (x) => x / 2; // a division\n"
        "const re = /ab+c/g.test(s); // a regular expression, not two divisions\n"
        "class Box extends Base { render(n) { return `a ${n + count(1)} b`; } }\n",
    )
    assert lines[0] == [
        ("const", "keyword"), ("half", "function"), ("2", "number"), ("// a division", "comment"),
    ]  # fmt: skip
    # What the table cannot know: this is one literal.
    assert ("/ab+c/g", "string") in lines[1] and ("test", "function") in lines[1]
    assert lines[2][:5] == [
        ("class", "keyword"), ("Box", "type"), ("extends", "keyword"), ("Base", "type"),
        ("render", "function"),
    ]  # fmt: skip
    # Inside a template, what is computed is code again: the string's face
    # stops at `${`, and what is in there has the faces it would have anywhere.
    assert lines[2][5:] == [
        ("return", "keyword"), ("`a ", "string"), ("count", "function"), ("1", "number"),
        (" b`", "string"),
    ]  # fmt: skip


def test_shell_from_a_parse_tree() -> None:
    lines = tree_faces(
        "shell",
        "bash",
        'name="$1" # first\ngreet() { echo "hi ${name}"; }\nif [ $# -eq 0 ]; then exit 1; fi\n'
        "cat <<EOF\nbody of $name, with a # that is no comment\nEOF\n",
    )
    assert lines[0] == [
        ("name", "type"), ('"', "string"), ("$1", "constant"), ('"', "string"), ("# first", "comment"),
    ]  # fmt: skip
    assert (
        lines[1][:2] == [("greet", "function"), ("echo", "function")]
        and ("${name}", "constant") in lines[1]
    )
    assert (
        lines[2][:2] == [("if", "keyword"), ("$#", "constant")] and ("exit", "function") in lines[2]
    )
    # What the table cannot know: the lines of a here-document are its text.
    assert lines[3] == [("cat", "function"), ("EOF", "string")]
    assert lines[4] == [
        ("body of ", "string"), ("$name", "constant"), (", with a # that is no comment", "string"),
    ]  # fmt: skip
    assert lines[5] == [("EOF", "string")]


def test_code_inside_a_string_has_its_own_faces() -> None:
    """What is computed inside a string is put back in the default face, over
    the string's and under the faces of what is in it."""
    shell = tree_faces("shell", "bash", 'echo "now $(date +%s) ok"\n')[0]
    assert shell == [
        ("echo", "function"),
        ('"now ', "string"),
        ("date", "function"),
        (' ok"', "string"),
    ]
    js = tree_faces("javascript", "javascript", "x = `${a ? f(2) : 'no'}`;\n")[0]
    assert js == [
        ("`", "string"),
        ("f", "function"),
        ("2", "number"),
        ("'no'", "string"),
        ("`", "string"),
    ]


def test_a_parse_tree_says_what_is_a_string_and_what_is_a_comment() -> None:
    """Commands ask this (a quote typed inside a string is one quote, not a
    pair), and each grammar names its strings its own way."""

    def kinds(mode: str, grammar: str, text: str, **pieces: str) -> dict[str, str]:
        """The kinds of the characters of each of PIECES of TEXT, which are in it once."""
        line = tree_kinds(mode, grammar, text + "\n")[0]
        return {
            name: line[text.index(piece) : text.index(piece) + len(piece)]
            for name, piece in pieces.items()
        }

    go = kinds(
        "go",
        "go",
        'a := `raw "q"` + "s" // c',
        raw='`raw "q"`',
        plain='"s"',
        note="// c",
        code="a :=",
    )
    assert go == {"raw": "s" * 9, "plain": "sss", "note": "mmmm", "code": "cccc"}
    js = kinds(
        "javascript", "javascript", "x = `a ${b} c` + /re/ + 'q'; /* n */",
        head="`a ", inner="${b}", tail=" c`", regex="/re/", quoted="'q'", note="/* n */",
    )  # fmt: skip
    assert js == {
        "head": "sss", "inner": "cccc", "tail": "sss", "regex": "ssss", "quoted": "sss", "note": "m" * 7,
    }  # fmt: skip
    shell = kinds(
        "shell",
        "bash",
        "echo 'raw' \"a $(ls) b\" # n",
        raw="'raw'",
        head='"a ',
        inner="$(ls)",
        note="# n",
    )
    assert shell == {"raw": "sssss", "head": "sss", "inner": "ccccc", "note": "mmm"}
    c = kinds(
        "c",
        "c",
        "char *s = \"a\"; char q = 'b'; // n",
        string='"a"',
        char="'b'",
        note="// n",
        code="char *s",
    )
    assert c == {"string": "sss", "char": "sss", "note": "mmmm", "code": "c" * 7}


def test_go_from_a_parse_tree() -> None:
    lines = tree_faces(
        "go",
        "go",
        "package main\nfunc (s *Shop) Sum(xs []int) int { return len(xs) + s.total() } // sum\n"
        "var path = `C:\\dir\\`\ntype Shop struct{ n int }\n",
    )
    assert lines[0] == [("package", "keyword"), ("main", "type")]
    assert lines[1][:3] == [("func", "keyword"), ("Shop", "type"), ("Sum", "function")]
    assert ("len", "function") in lines[1] and ("total", "function") in lines[1]
    assert lines[1][-1] == ("// sum", "comment")
    assert lines[2] == [("var", "keyword"), ("`C:\\dir\\`", "string")]
    assert lines[3][:3] == [("type", "keyword"), ("Shop", "type"), ("struct", "keyword")]


def test_c_from_a_parse_tree() -> None:
    lines = tree_faces(
        "c",
        "c",
        "#include <stdio.h>\n#define MAX 10\n"
        "static size_t count(const char *s) { /* how many */ return strlen(s) + MAX; }\n",
    )
    assert lines[0] == [("#include", "decorator"), ("<stdio.h>", "string")]
    assert lines[1] == [
        ("#define", "decorator"),
        ("MAX", "constant"),
    ]  # (the value is the macro's text)
    assert lines[2][:4] == [
        ("static", "keyword"), ("size_t", "type"), ("count", "function"), ("const", "keyword"),
    ]  # fmt: skip
    assert ("/* how many */", "comment") in lines[2] and ("strlen", "function") in lines[2]


def test_a_language_that_extends_one_with_a_grammar_does_not_borrow_it() -> None:
    import rig.editor  # noqa: F401  (the modes are registered by it)
    from rig import modes

    named = {name: modes.lookup(name).grammar for name in ("javascript", "shell", "go", "c")}
    assert named == {"javascript": "javascript", "shell": "bash", "go": "go", "c": "c"}
    for name in ("go-mod", "less", "bibtex"):
        assert modes.lookup(name).grammar is None, name
    # `go.mod` is not Go: it keeps its own words, whether or not Go has a tree.
    from langkit import faces, mode_of

    assert mode_of("go.mod") == mode_of("go.work") == "go-mod" and mode_of("main.go") == "go"
    assert faces(
        "go-mod", "module example.com/x\nrequire golang.org/x/text v0.3.0 // indirect\n"
    ) == [
        [("module", "keyword")],
        [("require", "keyword"), ("// indirect", "comment")],
        [],
    ]
    # And each grammar named has its highlights written.
    from rig.syntax.tree import QUERIES

    for mode in modes.modes.values():
        if mode.grammar:
            assert (QUERIES / mode.grammar / "highlights.scm").is_file(), mode.grammar


# -- grammars the editor builds for itself (doc/GRAMMARS.md) ----------------------------------
#
# These are skipped unless the grammar has been built: `grammars.install`, or
# `python -m rig.syntax.grammars install NAME`, with `RIG_GRAMMARS_DIR`
# naming where if it is not the data directory.


def test_json_from_a_parse_tree() -> None:
    result = run("json", "json", '{"name": "x\\ny", "n": [1.5, true, null]} // c\n')
    assert [tuple(run) for run in result["lines"][0]] == [
        ('"name"', "type"), ('"x', "string"), ("\\n", "constant"), ('y"', "string"), ('"n"', "type"),
        ("1.5", "number"), ("true", "constant"), ("null", "constant"), ("// c", "comment"),
    ]  # fmt: skip
    assert result["kinds"][0] == "c" + "s" * 6 + "cc" + "s" * 6 + "cc" + "sss" + "c" * 21 + "mmmm"


def test_toml_from_a_parse_tree() -> None:
    lines = tree_faces(
        "toml",
        "toml",
        '[tool.ruff] # c\nname = "x # y"\n[[bin]]\nwhen = 2026-11-28T10:00:00Z\na.b = true\n',
    )
    assert lines[:5] == [
        [("tool.ruff", "keyword"), ("# c", "comment")],
        [("name", "type"), ('"x # y"', "string")],
        [("bin", "keyword")],
        [("when", "type"), ("2026-11-28T10:00:00Z", "number")],  # one date, not three numbers
        [("a.b", "type"), ("true", "constant")],
    ]


def test_yaml_from_a_parse_tree() -> None:
    text = "---\nname: neo # c\non: [push, 3]\njobs:\n  - run: &d ubuntu\n    \"q k\": 'v # w'\n    again: *d\n"
    result = run("yaml", "yaml", text)
    assert [[tuple(run) for run in line] for line in result["lines"][:7]] == [
        [("---", "keyword")],
        [("name", "type"), ("# c", "comment")],
        [("on", "type"), ("3", "number")],
        [("jobs", "type")],
        [("run", "type"), ("&d", "decorator")],
        [('"q k"', "type"), ("'v # w'", "string")],
        [("again", "type"), ("*d", "decorator")],
    ]
    # Plain text is not a string to a command; text in quotes is.
    assert result["kinds"][1] == "c" * 10 + "mmm"
    assert result["kinds"][5] == "cccc" + "sssss" + "cc" + "s" * 7


def test_css_from_a_parse_tree() -> None:
    lines = tree_faces(
        "css", "css",
        '@media (min-width: 40em) {\n  .card > a:hover, #main { /* c */\n    color: #ff00aa !important;\n'
        '    background: url("x.png") none;\n  }\n}\n',
    )  # fmt: skip
    assert lines[:4] == [
        [("@media", "keyword"), ("40em", "number")],
        [
            (".card", "function"),
            ("a", "keyword"),
            ("hover", "decorator"),
            ("#main", "function"),
            ("/* c */", "comment"),
        ],
        [("color", "type"), ("#ff00aa", "number"), ("!important", "keyword")],
        [("background", "type"), ("url", "function"), ('"x.png"', "string"), ("none", "constant")],
    ]


def test_html_from_a_parse_tree() -> None:
    result = run(
        "html",
        "html",
        '<!DOCTYPE html>\n<a href="x.html" class=\'big\' hidden>Don\'t &amp; "do"</a>\n<!-- c -->\n',
    )
    lines = [[tuple(run) for run in line] for line in result["lines"]]
    assert lines[0] == [("<!DOCTYPE html>", "decorator")]
    # What the table cannot know: a quote in the text of an element opens nothing.
    assert lines[1] == [
        ("a", "keyword"), ("href", "type"), ('"x.html"', "string"), ("class", "type"), ("'big'", "string"),
        ("hidden", "type"), ("&amp;", "constant"), ("a", "keyword"),
    ]  # fmt: skip
    assert lines[2] == [("<!-- c -->", "comment")]
    assert set(result["kinds"][1][result["kinds"][1].index("sc", 20) + 1 :]) == {"c"}


def test_rust_from_a_parse_tree() -> None:
    lines = tree_faces(
        "rust", "rust",
        "#[derive(Debug)]\npub fn area<'a>(s: &'a Shape) -> f64 { println!(\"{}\", 'x'); s.len() } // c\n"
        'let r = r#"a "q" b"#; /* x /* y */ z */\n',
    )  # fmt: skip
    assert lines[0] == [("#[derive(Debug)]", "decorator")]
    # A lifetime and a character, told apart; a macro; a method.
    assert lines[1] == [
        ("pub", "keyword"), ("fn", "keyword"), ("area", "function"), ("'a", "decorator"), ("'a", "decorator"),
        ("Shape", "type"), ("f64", "type"), ("println!", "function"), ('"{}"', "string"), ("'x'", "string"),
        ("len", "function"), ("// c", "comment"),
    ]  # fmt: skip
    # A raw string with quotes in it, and a comment inside a comment.
    assert lines[2] == [
        ("let", "keyword"),
        ('r#"a "q" b"#', "string"),
        ("/* x /* y */ z */", "comment"),
    ]


def test_typescript_from_a_parse_tree() -> None:
    result = run(
        "typescript", "typescript",
        "interface Shape { readonly sides: number; name?: string }\n"
        "abstract class Base<T> implements Shape { go(): void { f(`a ${g(1)}`); } }\n"
        "const h = (x: number) => <any>x / 2;\n",
    )  # fmt: skip
    lines = [[tuple(run) for run in line] for line in result["lines"]]
    assert lines[0] == [
        ("interface", "keyword"), ("Shape", "type"), ("readonly", "keyword"), ("number", "type"), ("string", "type"),
    ]  # fmt: skip
    assert lines[1] == [
        ("abstract", "keyword"), ("class", "keyword"), ("Base", "type"), ("T", "type"), ("implements", "keyword"),
        ("Shape", "type"), ("go", "function"), ("void", "type"), ("f", "function"), ("`a ", "string"),
        ("g", "function"), ("1", "number"), ("`", "string"),
    ]  # fmt: skip
    # A cast, and a division after it: no element, no regex.
    assert lines[2] == [
        ("const", "keyword"),
        ("h", "function"),
        ("number", "type"),
        ("any", "type"),
        ("2", "number"),
    ]
    assert set(result["kinds"][0]) == {"c"}  # the type called `string` is not a string


def test_tsx_from_a_parse_tree() -> None:
    lines = tree_faces(
        "tsx", "tsx", 'const App = (p: Props) => <div className="a">{p.n} <Item id={1} /></div>;\n'
    )
    assert lines[0] == [
        ("const", "keyword"), ("App", "function"), ("Props", "type"), ("div", "keyword"), ("className", "type"),
        ('"a"', "string"), ("Item", "keyword"), ("id", "type"), ("1", "number"), ("div", "keyword"),
    ]  # fmt: skip


def test_python_from_a_grammar_built_here() -> None:
    lines = tree_faces("python", "python", 'def f(x):\n    return f"a {x + 1}"  # c\n')
    assert lines[1] == [
        ("return", "keyword"), ('f"a ', "string"), ("1", "number"), ('"', "string"), ("# c", "comment"),
    ]  # fmt: skip


# -- folds and symbols (ALG-38) -------------------------------------------------------------------

OUTLINE_SCRIPT = """
import json, sys
import rig.editor
from rig import modes
from rig.text.buffer import Buffer

mode, text = sys.argv[1], sys.stdin.read()
buffer = Buffer("sample", text)
buffer.options.tree_sitter = "always"
buffer.set_mode(modes.lookup(mode))
tree = buffer.syntax.tree
from rig.syntax import outline
folds = outline.tree_folds(buffer, tree) if tree is not None else None
symbols = outline.tree_symbols(buffer, tree) if tree is not None else None
print(json.dumps({
    "tree": tree is not None,
    "folds": None if folds is None else [[f.first, f.last] for f in folds],
    "symbols": None if symbols is None else [
        [s.name, s.kind, buffer.line_of(s.start), buffer.line_of(s.end), buffer.line_of(s.at), s.parent]
        for s in symbols
    ],
}))
"""


def outline_of(mode: str, grammar: str, text: str) -> tuple[list[list[int]], list[list[Any]]]:
    """What the queries `folds.scm` and `textobjects.scm` of GRAMMAR give
    for TEXT: the ranges that can be folded as [first line, last line], and
    the symbols as [name, kind, first line, last line, the name's line, the
    index of its parent]."""
    needs(grammar)
    done = subprocess.run(
        [sys.executable, "-c", OUTLINE_SCRIPT, mode], input=text, text=True, capture_output=True,
        env={**os.environ, "PYTHON_GIL": "0"}, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["tree"] is True
    assert result["folds"] is not None, f"{grammar} has no folds.scm that compiles"
    assert result["symbols"] is not None, f"{grammar} has no textobjects.scm that compiles"
    return result["folds"], result["symbols"]


def test_python_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "python",
        "python",
        """\
import os

@decorate
class A:
    \"\"\"Doc
    string.\"\"\"

    def f(self, a,
          b):
        if a:
            return [
                1,
            ]
        else:
            return 2

    def g(self):
        pass


def top():
    try:
        x = {
            "a": 1,
        }
    except E:
        pass
    return x
""",
    )
    assert folds == [
        [4, 18],  # the class, from its own line and not its decorator's
        [5, 6],  # a string of more than one line
        [8, 15],  # a function; its parameters start on the same line
        [10, 13],  # an `if`, down to its `else` and not past it
        [11, 12],  # the closing bracket's line stays on show
        [14, 15],
        [17, 18],
        [21, 28],
        [22, 25],  # a `try`, down to its `except`
        [23, 24],
        [26, 27],
    ]
    assert symbols == [
        ["A", "class", 3, 18, 4, None],  # with its decorator
        ["f", "method", 8, 15, 8, 0],
        ["g", "method", 17, 18, 17, 0],
        ["top", "function", 21, 28, 21, None],
    ]


# -- one language inside another ------------------------------------------------------------------


def test_markdown_from_three_kinds_of_parse_tree() -> None:
    """Its blocks from one grammar, what is in a paragraph from another, and
    what is in a fence from the grammar of the language the fence names."""
    needs("markdown_inline", "python")
    lines = tree_faces(
        "markdown", "markdown",
        "# Title *x* and `c`\n"
        "Some **bold**, [a link](http://x.y), \\* and <b>t</b>\n"
        "\n"
        "- item *one*\n"
        "- [ ] task\n"
        "\n"
        "> quoted `q`\n"
        "\n"
        "```python\n"
        'def f(): return "s" # c\n'
        "```\n"
        "\n"
        "```nosuch\n"
        "def f(): pass\n"
        "```\n",
    )  # fmt: skip
    # A heading keeps its face around what is marked in it.
    assert lines[0] == [
        ("# Title ", "heading"),
        ("*x*", "italic"),
        (" and ", "heading"),
        ("`c`", "string"),
    ]
    assert lines[1] == [
        ("**bold**", "bold"), ("a link", "function"), ("http://x.y", "string"), ("\\*", "constant"),
        ("<b>", "keyword"), ("</b>", "keyword"),
    ]  # fmt: skip
    assert lines[3] == [("- ", "keyword"), ("*one*", "italic")]
    assert lines[4] == [("- ", "keyword"), ("[ ]", "constant")]
    assert lines[6] == [("> quoted ", "comment"), ("`q`", "string")]
    # Code in a fence, as the language it is: not one string.
    assert lines[8] == [("```", "string"), ("python", "type")]
    assert lines[9] == [
        ("def", "keyword"), ("f", "function"), ("return", "keyword"), ('"s"', "string"), ("# c", "comment"),
    ]  # fmt: skip
    assert lines[10] == [("```", "string")]
    # A fence that names nothing known is shown as it is.
    assert lines[13] == [("def f(): pass", "string")]


def test_a_fence_inside_a_quotation_is_read_without_the_quotations_marks() -> None:
    needs("markdown", "javascript")
    lines = tree_faces(
        "markdown", "markdown", "> ```js\n> let x = `a ${f(1)}`; /* c\n> d */\n> ```\n"
    )
    assert lines[1][1:] == [
        ("let", "keyword"), ("`a ", "string"), ("f", "function"), ("1", "number"), ("`", "string"),
        ("/* c", "comment"),
    ]  # fmt: skip
    assert lines[2] == [("> d */", "comment")]  # the comment goes on, over the mark


def test_a_script_and_a_style_sheet_inside_html() -> None:
    needs("html", "javascript", "css")
    lines = tree_faces(
        "html",
        "html",
        "<script>let x = /re/;</script>\n<style>\na { color: red }\n</style>\n<p>let y</p>\n",
    )
    assert lines[0] == [
        ("script", "keyword"),
        ("let", "keyword"),
        ("/re/", "string"),
        ("script", "keyword"),
    ]
    assert lines[2] == [("a", "keyword"), ("color", "type"), ("red", "constant")]
    assert lines[4] == [("p", "keyword"), ("p", "keyword")]  # `let` in a paragraph is a word


EDITING = """
import json
import rig.editor
from rig import modes
from rig.text.buffer import Buffer

buffer = Buffer("sample", "para\\n\\n```js\\nlet a = 1;\\nlet b = 2;\\n// */\\n```\\n\\nafter `x`\\n")
buffer.options.tree_sitter = "always"
buffer.set_mode(modes.lookup("markdown"))
tree, highlighter = buffer.syntax.tree, buffer.locals["_highlighter"]

def faces(line):
    start, end = buffer.line_start(line), buffer.line_end(line)
    top = {}
    for a, b, face, priority in highlighter(buffer, start, end):
        for at in range(a, b):
            if at not in top or top[at][0] < priority:
                top[at] = (priority, face)
    return sorted({face for _, face in top.values()} - {"default"})

seen = []
buffer.invalidate_lines = lambda a, b, real=buffer.invalidate_lines: (seen.append([a, b]), real(a, b))[1]
before = [faces(4), faces(5), faces(9)]
parses = tree.inner_parses
again = [faces(4), faces(5), faces(9)]
kept = tree.inner_parses == parses
buffer.insert(buffer.line_start(4), "/* ")
tree.ensure()
after = [faces(4), faces(5), faces(9)]
# The fence is said to hold another language: its lines, whose text and
# place in the tree are as they were, are to be drawn again.
del seen[:]
buffer.replace(buffer.line_start(3) + 3, buffer.line_end(3), "py")
tree.ensure()
print(json.dumps({"before": before, "kept": kept, "after": after, "seen": seen, "renamed": faces(6)}))
"""


def test_an_edit_inside_a_fence_is_seen_by_the_rest_of_the_fence() -> None:
    needs("markdown", "markdown_inline", "javascript")
    done = subprocess.run(
        [sys.executable, "-c", EDITING], text=True, capture_output=True,
        env={**os.environ, "PYTHON_GIL": "0"}, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["before"] == [["keyword", "number"], ["keyword", "number"], ["string"]]
    assert result["kept"] is True  # asked again of the same text, nothing is parsed again
    # A comment opened on one line takes the next, whose text did not change...
    assert result["after"] == [["comment"], ["comment"], ["string"]]
    # ...and that line was said to need drawing again.
    assert any(first <= 5 <= last for first, last in result["seen"][:-1] or result["seen"])
    # Its language changed on the line above it: all of it is drawn again, as Python.
    assert any(first <= 4 and last >= 6 for first, last in result["seen"])
    assert result["renamed"] == []  # `// */` is no comment in Python


# -- the languages added by ALG-7 -------------------------------------------------------------
#
# One sample for each, and all that the editor makes of it: which runs of each
# line have a face, and, for a line or two, which characters are in a string
# (s) or a comment (m).  A query that stops fitting its grammar when the
# grammar's version is moved shows here.


def test_cpp_from_a_parse_tree() -> None:
    text = (
        "#include <vector>\n"
        "// a line\n"
        "template <typename T> class Box : public Base {\n"
        " public:\n"
        "  explicit Box(T v) : value_(v) {}\n"
        "  auto get() const -> T { return value_; }\n"
        "  static int count(const std::string& s) { return std::max<int>(s.size(), 0x1F); }\n"
        "};\n"
        'auto text = R"(raw "quoted" text)"; /* block */\n'
        "namespace app { bool ok = nullptr == this->find('a'); }\n"
    )
    lines, kinds = faces_and_kinds("cpp", "cpp", text)
    assert lines[:10] == [
        [("#include", "decorator"), ("<vector>", "string")],
        [("// a line", "comment")],
        [
            ("template", "keyword"),
            ("typename", "keyword"),
            ("T", "type"),
            ("class", "keyword"),
            ("Box", "type"),
            ("public", "keyword"),
            ("Base", "type"),
        ],
        [("public", "keyword")],
        [("explicit", "keyword"), ("Box", "function"), ("T", "type")],
        [
            ("auto", "type"),
            ("get", "function"),
            ("const", "keyword"),
            ("T", "type"),
            ("return", "keyword"),
        ],
        [
            ("static", "keyword"),
            ("int", "type"),
            ("count", "function"),
            ("const", "keyword"),
            ("std", "type"),
            ("string", "type"),
            ("return", "keyword"),
            ("std", "type"),
            ("max", "function"),
            ("int", "type"),
            ("size", "function"),
            ("0x1F", "number"),
        ],
        [],
        [("auto", "type"), ('R"(raw "quoted" text)"', "string"), ("/* block */", "comment")],
        [
            ("namespace", "keyword"),
            ("app", "type"),
            ("bool", "type"),
            ("nullptr", "constant"),
            ("this", "constant"),
            ("find", "function"),
            ("'a'", "string"),
        ],
    ]
    assert kinds[0] == "cccccccccssssssss"
    assert kinds[8] == "ccccccccccccssssssssssssssssssssssccmmmmmmmmmmm"


def test_java_from_a_parse_tree() -> None:
    text = (
        "package app.core;\n"
        "import java.util.List;\n"
        "/** A box. */\n"
        "@Entity public final class Box<T> extends Base implements Shape {\n"
        "  private static final int LIMIT = 0x1F; // a limit\n"
        "  @Override public String name(List<T> items) { return \"box \" + items.size() + '\\n'; }\n"
        "  Box() { super(); this.value = null; var x = 1.5f; }\n"
        "}\n"
    )
    lines, kinds = faces_and_kinds("java", "java", text)
    assert lines[:7] == [
        [("package", "keyword")],
        [("import", "keyword")],
        [("/** A box. */", "comment")],
        [
            ("@Entity", "decorator"),
            ("public", "keyword"),
            ("final", "keyword"),
            ("class", "keyword"),
            ("Box", "type"),
            ("T", "type"),
            ("extends", "keyword"),
            ("Base", "type"),
            ("implements", "keyword"),
            ("Shape", "type"),
        ],
        [
            ("private", "keyword"),
            ("static", "keyword"),
            ("final", "keyword"),
            ("int", "type"),
            ("0x1F", "number"),
            ("// a limit", "comment"),
        ],
        [
            ("@Override", "decorator"),
            ("public", "keyword"),
            ("String", "type"),
            ("name", "function"),
            ("List", "type"),
            ("T", "type"),
            ("return", "keyword"),
            ('"box "', "string"),
            ("size", "function"),
            ("'\\n'", "string"),
        ],
        [
            ("Box", "function"),
            ("super", "constant"),
            ("this", "constant"),
            ("null", "constant"),
            ("var", "type"),
            ("1.5f", "number"),
        ],
    ]
    assert kinds[4] == "cccccccccccccccccccccccccccccccccccccccccmmmmmmmmmm"
    assert (
        kinds[5]
        == "cccccccccccccccccccccccccccccccccccccccccccccccccccccccssssssccccccccccccccccccssssccc"
    )


def test_c_sharp_from_a_parse_tree() -> None:
    text = (
        "using System.Linq;\n"
        "namespace App { // a space\n"
        "  [Serializable] public sealed class Box<T> : Base, IShape {\n"
        "    private readonly int limit = 0x1F;\n"
        '    public string Name(List<T> items) => $"box {items.Count() + 1} of {limit}";\n'
        '    public async Task<bool> Run() { var s = @"c:\\dir"; await Task.Delay(10); return s is null; }\n'
        "  }\n"
        "}\n"
    )
    lines, kinds = faces_and_kinds("csharp", "c_sharp", text)
    assert lines[:6] == [
        [("using", "keyword")],
        [("namespace", "keyword"), ("App", "type"), ("// a space", "comment")],
        [
            ("[Serializable]", "decorator"),
            ("public", "keyword"),
            ("sealed", "keyword"),
            ("class", "keyword"),
            ("Box", "type"),
            ("Base", "type"),
            ("IShape", "type"),
        ],
        [("private", "keyword"), ("readonly", "keyword"), ("int", "type"), ("0x1F", "number")],
        [
            ("public", "keyword"),
            ("string", "type"),
            ("Name", "function"),
            ("List", "type"),
            ('$"box ', "string"),
            ("Count", "function"),
            ("1", "number"),
            (" of ", "string"),
            ('"', "string"),
        ],
        [
            ("public", "keyword"),
            ("async", "keyword"),
            ("Task", "type"),
            ("bool", "type"),
            ("Run", "function"),
            ("var", "type"),
            ('@"c:\\dir"', "string"),
            ("await", "keyword"),
            ("Delay", "function"),
            ("10", "number"),
            ("return", "keyword"),
            ("is", "keyword"),
            ("null", "constant"),
        ],
    ]
    assert kinds[1] == "ccccccccccccccccmmmmmmmmmm"
    assert (
        kinds[4]
        == "cccccccccccccccccccccccccccccccccccccccccsssssscccccccccccccccccccsssscccccccsc"
    )


def test_ruby_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        'require "set"\n'
        "module App\n"
        "  class Box < Base\n"
        "    LIMIT = 0x1F\n"
        "    def initialize(value) = @value = value\n"
        '    def name(items) "box #{items.size + 1} of #{LIMIT}" end\n'
        "    def self.build(*args) new(*args) unless args.empty? end\n"
        "  end\n"
        "end\n"
        "list.each { |x| puts x.to_s, :sym, key: 1.5, re: /ab+c/i }\n"
        "text = <<~EOS\n"
        "  body with a # that is no comment\n"
        "EOS\n"
    )
    lines, kinds = faces_and_kinds("ruby", "ruby", text)
    assert lines[:14] == [
        [("# a comment", "comment")],
        [("require", "function"), ('"set"', "string")],
        [("module", "keyword"), ("App", "type")],
        [("class", "keyword"), ("Box", "type"), ("Base", "type")],
        [("LIMIT", "type"), ("0x1F", "number")],
        [("def", "keyword"), ("initialize", "function"), ("@value", "decorator")],
        [
            ("def", "keyword"),
            ("name", "function"),
            ('"box ', "string"),
            ("size", "function"),
            ("1", "number"),
            (" of ", "string"),
            ("LIMIT", "type"),
            ('"', "string"),
            ("end", "keyword"),
        ],
        [
            ("def", "keyword"),
            ("self", "constant"),
            ("build", "function"),
            ("new", "function"),
            ("unless", "keyword"),
            ("empty?", "function"),
            ("end", "keyword"),
        ],
        [("end", "keyword")],
        [("end", "keyword")],
        [
            ("each", "function"),
            ("puts", "function"),
            ("to_s", "function"),
            (":sym", "constant"),
            ("key", "constant"),
            ("1.5", "number"),
            ("re", "constant"),
            ("/ab+c/i", "string"),
        ],
        [("<<~EOS", "string")],
        [("  body with a # that is no comment", "string")],
        [("EOS", "string")],
    ]
    assert kinds[1] == "ccccccccsssss"
    assert kinds[6] == "ccccccccccccccccccccssssscccccccccccccccccssssccccccccscccc"


def test_php_from_a_parse_tree() -> None:
    text = (
        "<p>before</p>\n"
        "<?php\n"
        "namespace App\\Core; // a line\n"
        "use App\\Shape;\n"
        "#[Entity] final class Box extends Base implements Shape {\n"
        "  private const LIMIT = 0x1F;\n"
        '  public function name(array $items): string { return "box {$this->count($items)} of " . self::LIMIT; }\n'
        "  public static function make(?int $n = null) { return new Box($n ?? 1.5); }\n"
        "}\n"
        "echo strlen('raw $x'), PHP_EOL; /* block */\n"
    )
    lines, kinds = faces_and_kinds("php", "php", text)
    assert lines[:10] == [
        [],
        [("<?php", "decorator")],
        [("namespace", "keyword"), ("// a line", "comment")],
        [("use", "keyword")],
        [
            ("#[Entity]", "decorator"),
            ("final", "keyword"),
            ("class", "keyword"),
            ("Box", "type"),
            ("extends", "keyword"),
            ("Base", "type"),
            ("implements", "keyword"),
            ("Shape", "type"),
        ],
        [("private", "keyword"), ("const", "keyword"), ("0x1F", "number")],
        [
            ("public", "keyword"),
            ("function", "keyword"),
            ("name", "function"),
            ("array", "type"),
            ("$items", "decorator"),
            ("string", "type"),
            ("return", "keyword"),
            ('"box {', "string"),
            ("$this", "decorator"),
            ("count", "function"),
            ("$items", "decorator"),
            ('} of "', "string"),
        ],
        [
            ("public", "keyword"),
            ("static", "keyword"),
            ("function", "keyword"),
            ("make", "function"),
            ("int", "type"),
            ("$n", "decorator"),
            ("null", "constant"),
            ("return", "keyword"),
            ("new", "keyword"),
            ("Box", "type"),
            ("$n", "decorator"),
            ("1.5", "number"),
        ],
        [],
        [
            ("echo", "keyword"),
            ("strlen", "function"),
            ("'raw $x'", "string"),
            ("/* block */", "comment"),
        ],
    ]
    assert kinds[2] == "ccccccccccccccccccccmmmmmmmmm"
    assert kinds[9] == "ccccccccccccssssssssccccccccccccmmmmmmmmmmm"


def test_lua_from_a_parse_tree() -> None:
    text = (
        "-- a comment\n"
        "local M = {}\n"
        "local limit <const> = 0x1F\n"
        "function M.name(items, ...) return \"box \" .. #items .. '\\n' end\n"
        "function M:size() if self.n == nil then return 1.5 else return self.n end end\n"
        "for i, v in ipairs(list) do print(v) break end\n"
        "--[[ a long\n"
        'comment ]] local s = [[long "string" here]]\n'
        "goto done ::done::\n"
    )
    lines, kinds = faces_and_kinds("lua", "lua", text)
    assert lines[:9] == [
        [("-- a comment", "comment")],
        [("local", "keyword")],
        [("local", "keyword"), ("<const>", "decorator"), ("0x1F", "number")],
        [
            ("function", "keyword"),
            ("name", "function"),
            ("...", "constant"),
            ("return", "keyword"),
            ('"box "', "string"),
            ("'", "string"),
            ("\\n", "constant"),
            ("'", "string"),
            ("end", "keyword"),
        ],
        [
            ("function", "keyword"),
            ("size", "function"),
            ("if", "keyword"),
            ("nil", "constant"),
            ("then", "keyword"),
            ("return", "keyword"),
            ("1.5", "number"),
            ("else", "keyword"),
            ("return", "keyword"),
            ("end", "keyword"),
            ("end", "keyword"),
        ],
        [
            ("for", "keyword"),
            ("in", "keyword"),
            ("ipairs", "function"),
            ("do", "keyword"),
            ("print", "function"),
            ("break", "keyword"),
            ("end", "keyword"),
        ],
        [("--[[ a long", "comment")],
        [("comment ]]", "comment"), ("local", "keyword"), ('[[long "string" here]]', "string")],
        [("goto", "keyword"), ("::done::", "decorator")],
    ]
    assert kinds[3] == "cccccccccccccccccccccccccccccccccccssssssccccccccccccccsssscccc"
    assert kinds[7] == "mmmmmmmmmmcccccccccccssssssssssssssssssssss"


def test_a_makefile_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "CC := gcc\n"
        "OBJS = $(patsubst %.c,%.o,$(wildcard *.c))\n"
        ".PHONY: all clean\n"
        "all: $(OBJS) | dirs\n"
        "\t$(CC) -o app $^ # link\n"
        "include rules.mk\n"
        "ifeq ($(OS),Linux)\n"
        "export PATH\n"
        "endif\n"
    )
    lines, kinds = faces_and_kinds("makefile", "make", text)
    assert lines[:10] == [
        [("# a comment", "comment")],
        [("CC", "type")],
        [("OBJS", "type"), ("$(patsubst %.c,%.o,$(wildcard *.c))", "constant")],
        [(".PHONY", "decorator")],
        [("all", "function"), ("$(OBJS)", "constant")],
        [("$(CC)", "constant"), ("$^", "constant")],
        [("include", "keyword")],
        [("ifeq", "keyword"), ("$(OS)", "constant")],
        [("export", "keyword")],
        [("endif", "keyword")],
    ]
    assert kinds[0] == "mmmmmmmmmmm"


def test_a_dockerfile_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "ARG VERSION=3.12\n"
        "FROM python:${VERSION}-slim AS build\n"
        'ENV APP_HOME="/app" MODE=prod\n'
        "COPY --from=base /src ./src\n"
        'RUN pip install -r requirements.txt && echo "done"\n'
        "EXPOSE 8080/tcp\n"
        'CMD ["python", "-m", "app"]\n'
    )
    lines, kinds = faces_and_kinds("dockerfile", "dockerfile", text)
    assert lines[:8] == [
        [("# a comment", "comment")],
        [("ARG", "keyword"), ("VERSION", "type")],
        [
            ("FROM", "keyword"),
            ("python", "type"),
            (":${VERSION}-slim", "constant"),
            ("AS", "keyword"),
            ("build", "function"),
        ],
        [("ENV", "keyword"), ("APP_HOME", "type"), ('"/app"', "string"), ("MODE", "type")],
        [("COPY", "keyword"), ("--from=base", "decorator")],
        [("RUN", "keyword")],
        [("EXPOSE", "keyword"), ("8080/tcp", "number")],
        [("CMD", "keyword"), ('"python"', "string"), ('"-m"', "string"), ('"app"', "string")],
    ]
    assert kinds[3] == "cccccccccccccsssssscccccccccc"
    assert kinds[7] == "cccccssssssssccssssccsssssc"


def test_xml_from_a_parse_tree() -> None:
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<!-- a comment -->\n"
        "<root xmlns:x=\"urn:x\" id='r1'>\n"
        '  <x:item count="2">a &amp; b &#169;</x:item>\n'
        '  <empty flag="yes"/>\n'
        "  <![CDATA[ raw <text> ]]>\n"
        "</root>\n"
    )
    lines, kinds = faces_and_kinds("xml", "xml", text)
    assert lines[:7] == [
        [
            ('<?xml version="', "decorator"),
            ("1.0", "string"),
            ('" encoding="', "decorator"),
            ("UTF-8", "string"),
            ('"?>', "decorator"),
        ],
        [("<!-- a comment -->", "comment")],
        [
            ("root", "keyword"),
            ("xmlns:x", "type"),
            ('"urn:x"', "string"),
            ("id", "type"),
            ("'r1'", "string"),
        ],
        [
            ("x:item", "keyword"),
            ("count", "type"),
            ('"2"', "string"),
            ("&amp;", "constant"),
            ("&#169;", "constant"),
            ("x:item", "keyword"),
        ],
        [("empty", "keyword"), ("flag", "type"), ('"yes"', "string")],
        [("<![CDATA[ raw <text> ]]>", "string")],
        [("root", "keyword")],
    ]
    assert kinds[2] == "ccccccccccccccsssssssccccssssc"
    assert kinds[3] == "ccccccccccccccccssscccccccccccccccccccccccccc"


def test_scss_from_a_parse_tree() -> None:
    text = (
        "// a line\n"
        '@use "sass:math";\n'
        "$gap: 4px;\n"
        "@mixin pad($n: 2) { padding: $n * $gap; }\n"
        ".box { /* block */\n"
        "  color: #ff0000; margin: math.div(10px, 2);\n"
        '  &:hover { @include pad(3); font: "Fira Code", serif !important; }\n'
        '  #main > a::before { content: "x"; }\n'
        "}\n"
    )
    lines, kinds = faces_and_kinds("scss", "scss", text)
    assert lines[:8] == [
        [("// a line", "comment")],
        [("@use", "keyword"), ('"sass:math"', "string")],
        [("$gap", "type"), ("4px", "number")],
        [
            ("@mixin", "keyword"),
            ("pad", "function"),
            ("$n", "constant"),
            ("2", "number"),
            ("padding", "type"),
            ("$n", "constant"),
            ("$gap", "constant"),
        ],
        [(".box", "function"), ("/* block */", "comment")],
        [
            ("color", "type"),
            ("#ff0000", "number"),
            ("margin", "type"),
            ("math.div", "function"),
            ("10px", "number"),
            ("2", "number"),
        ],
        [
            ("&", "keyword"),
            ("hover", "decorator"),
            ("@include", "keyword"),
            ("pad", "function"),
            ("3", "number"),
            ("font", "type"),
            ('"Fira Code"', "string"),
            ("serif", "constant"),
            ("!important", "keyword"),
        ],
        [
            ("#main", "function"),
            ("a", "keyword"),
            ("before", "decorator"),
            ("content", "type"),
            ('"x"', "string"),
        ],
    ]
    assert kinds[1] == "cccccsssssssssssc"
    assert kinds[4] == "cccccccmmmmmmmmmmm"


def test_a_diff_from_a_parse_tree() -> None:
    text = (
        "diff --git a/app.py b/app.py\n"
        "index 83db48f..bf2a1c9 100644\n"
        "--- a/app.py\n"
        "+++ b/app.py\n"
        "@@ -1,4 +1,4 @@ def main():\n"
        " context line\n"
        '-old = "one"\n'
        '+new = "two"\n'
    )
    lines, kinds = faces_and_kinds("diff", "diff", text)
    assert lines[:8] == [
        [("diff --git a/app.py b/app.py", "keyword")],
        [("index 83db48f..bf2a1c9 100644", "comment")],
        [("--- a/app.py", "type")],
        [("+++ b/app.py", "type")],
        [("@@ -1,4 +1,4 @@ def main():", "decorator")],
        [],
        [('-old = "one"', "constant")],
        [('+new = "two"', "string")],
    ]


def test_kotlin_from_a_parse_tree() -> None:
    text = (
        "package app.core\n"
        "import kotlin.math.max\n"
        "// a line\n"
        "@Entity data class Box<T>(private val value: T) : Base(), Shape {\n"
        '    override fun name(items: List<T>): String = "box ${items.size + 1} of $LIMIT"\n'
        "    companion object {\n"
        "        const val LIMIT = 0x1F\n"
        "    }\n"
        "    fun run(): Boolean? {\n"
        "        val c = 'a'\n"
        "        return if (value == null) null else max(1, 2) > 1.5\n"
        "    }\n"
        "} /* block */\n"
    )
    lines, kinds = faces_and_kinds("kotlin", "kotlin", text)
    assert lines[:13] == [
        [("package", "keyword")],
        [("import", "keyword")],
        [("// a line", "comment")],
        [
            ("@Entity", "decorator"),
            ("data", "keyword"),
            ("class", "keyword"),
            ("Box", "type"),
            ("T", "type"),
            ("private", "keyword"),
            ("val", "keyword"),
            ("T", "type"),
            ("Base", "type"),
            ("Shape", "type"),
        ],
        [
            ("override", "keyword"),
            ("fun", "keyword"),
            ("name", "function"),
            ("List", "type"),
            ("T", "type"),
            ("String", "type"),
            ('"box ${', "string"),
            ("1", "number"),
            ("} of $", "string"),
            ("LIMIT", "constant"),
            ('"', "string"),
        ],
        [("companion", "keyword"), ("object", "keyword")],
        [("const", "keyword"), ("val", "keyword"), ("0x1F", "number")],
        [],
        [("fun", "keyword"), ("run", "function"), ("Boolean", "type")],
        [("val", "keyword"), ("'a'", "string")],
        [
            ("return", "keyword"),
            ("if", "keyword"),
            ("null", "constant"),
            ("null", "constant"),
            ("else", "keyword"),
            ("max", "function"),
            ("1", "number"),
            ("2", "number"),
            ("1.5", "number"),
        ],
        [],
        [("/* block */", "comment")],
    ]
    assert (
        kinds[4]
        == "ccccccccccccccccccccccccccccccccccccccccccccccccsssssssccccccccccccccssssssssssss"
    )
    assert kinds[9] == "ccccccccccccccccsss"


def test_scala_from_a_parse_tree() -> None:
    text = (
        "package app.core\n"
        "import scala.util.Try\n"
        "// a line\n"
        '@main def run(args: String*): Unit = println(s"box ${args.size + 1} of $Limit")\n'
        "case class Box[T](value: T) extends Base with Shape {\n"
        "  val Limit: Int = 0x1F /* block */\n"
        "  override def name(items: List[T]): String = if (items.isEmpty) \"none\" else 'c'.toString\n"
        "  def half(x: Double) = x match { case 1.5 => null; case _ => true }\n"
        "}\n"
    )
    lines, kinds = faces_and_kinds("scala", "scala", text)
    assert lines[:8] == [
        [("package", "keyword")],
        [("import", "keyword")],
        [("// a line", "comment")],
        [
            ("@main", "decorator"),
            ("def", "keyword"),
            ("run", "function"),
            ("String", "type"),
            ("Unit", "type"),
            ("println", "function"),
            ('s"box ', "string"),
            ("1", "number"),
            (" of ", "string"),
            ('"', "string"),
        ],
        [
            ("case", "keyword"),
            ("class", "keyword"),
            ("Box", "type"),
            ("T", "type"),
            ("extends", "keyword"),
            ("Base", "type"),
            ("with", "keyword"),
            ("Shape", "type"),
        ],
        [("val", "keyword"), ("Int", "type"), ("0x1F", "number"), ("/* block */", "comment")],
        [
            ("override", "keyword"),
            ("def", "keyword"),
            ("name", "function"),
            ("List", "type"),
            ("T", "type"),
            ("String", "type"),
            ("if", "keyword"),
            ('"none"', "string"),
            ("else", "keyword"),
            ("'c'", "string"),
        ],
        [
            ("def", "keyword"),
            ("half", "function"),
            ("Double", "type"),
            ("match", "keyword"),
            ("case", "keyword"),
            ("1.5", "number"),
            ("null", "constant"),
            ("case", "keyword"),
            ("true", "constant"),
        ],
    ]
    assert (
        kinds[3]
        == "cccccccccccccccccccccccccccccccccccccccccccccssssssccccccccccccccccssssccccccsc"
    )
    assert kinds[5] == "ccccccccccccccccccccccccmmmmmmmmmmm"


def test_zig_from_a_parse_tree() -> None:
    text = (
        'const std = @import("std");\n'
        "// a line\n"
        "pub fn add(comptime T: type, a: T, b: T) !T {\n"
        "    var total: u32 = 0x1F;\n"
        "    if (a == null) return error.Empty;\n"
        '    defer std.debug.print("sum {d}\\n", .{total});\n'
        "    return a + b;\n"
        "}\n"
        "const Box = struct { value: f64 = 1.5, ok: bool = true, c: u8 = 'x' };\n"
    )
    lines, kinds = faces_and_kinds("zig", "zig", text)
    assert lines[:9] == [
        [("const", "keyword"), ("@import", "decorator"), ('"std"', "string")],
        [("// a line", "comment")],
        [
            ("pub", "keyword"),
            ("fn", "keyword"),
            ("add", "function"),
            ("comptime", "keyword"),
            ("type", "type"),
        ],
        [("var", "keyword"), ("u32", "type"), ("0x1F", "number")],
        [("if", "keyword"), ("null", "constant"), ("return", "keyword"), ("error", "keyword")],
        [
            ("defer", "keyword"),
            ("print", "function"),
            ('"sum {d}', "string"),
            ("\\n", "constant"),
            ('"', "string"),
        ],
        [("return", "keyword")],
        [],
        [
            ("const", "keyword"),
            ("struct", "keyword"),
            ("f64", "type"),
            ("1.5", "number"),
            ("bool", "type"),
            ("true", "constant"),
            ("u8", "type"),
            ("'x'", "string"),
        ],
    ]
    assert kinds[0] == "ccccccccccccccccccccssssscc"
    assert kinds[5] == "ccccccccccccccccccccccccccssssssssssscccccccccccc"


def test_haskell_from_a_parse_tree() -> None:
    text = (
        "{-# LANGUAGE OverloadedStrings #-}\n"
        "module App.Core (name, Box(..)) where\n"
        "import qualified Data.Map as M\n"
        "-- a line\n"
        "data Box a = Box { value :: a } | Empty deriving (Show, Eq)\n"
        "name :: [a] -> String\n"
        'name items = "box " ++ show (length items + 1) {- block -}\n'
        "half x = if x > 1.5 then 'c' else let y = 0x1F in pure y\n"
        "class Shape s where area :: s -> Double\n"
    )
    lines, kinds = faces_and_kinds("haskell", "haskell", text)
    assert lines[:9] == [
        [("{-# LANGUAGE OverloadedStrings #-}", "decorator")],
        [
            ("module", "keyword"),
            ("App", "type"),
            ("Core", "type"),
            ("Box", "type"),
            ("where", "keyword"),
        ],
        [
            ("import", "keyword"),
            ("qualified", "keyword"),
            ("Data", "type"),
            ("Map", "type"),
            ("as", "keyword"),
            ("M", "type"),
        ],
        [("-- a line", "comment")],
        [
            ("data", "keyword"),
            ("Box", "type"),
            ("Box", "type"),
            ("Empty", "type"),
            ("deriving", "keyword"),
            ("Show", "type"),
            ("Eq", "type"),
        ],
        [("name", "function"), ("String", "type")],
        [("name", "function"), ('"box "', "string"), ("1", "number"), ("{- block -}", "comment")],
        [
            ("half", "function"),
            ("if", "keyword"),
            ("1.5", "number"),
            ("then", "keyword"),
            ("'c'", "string"),
            ("else", "keyword"),
            ("let", "keyword"),
            ("0x1F", "number"),
            ("in", "keyword"),
        ],
        [
            ("class", "keyword"),
            ("Shape", "type"),
            ("where", "keyword"),
            ("area", "function"),
            ("Double", "type"),
        ],
    ]
    assert kinds[6] == "cccccccccccccssssssccccccccccccccccccccccccccccmmmmmmmmmmm"
    assert kinds[7] == "cccccccccccccccccccccccccssscccccccccccccccccccccccccccc"


def test_ocaml_from_a_parse_tree() -> None:
    text = (
        "(* a comment *)\n"
        "open Printf\n"
        "module Box = struct\n"
        "  type 'a t = Box of 'a | Empty\n"
        "  let limit = 0x1F\n"
        '  let name items = sprintf "box %d" (List.length items + 1)\n'
        "  let rec half x = if x > 1.5 then 'c' else match x with Some y -> y | None -> true\n"
        "end\n"
    )
    lines, kinds = faces_and_kinds("ocaml", "ocaml", text)
    assert lines[:8] == [
        [("(* a comment *)", "comment")],
        [("open", "keyword"), ("Printf", "type")],
        [("module", "keyword"), ("Box", "type"), ("struct", "keyword")],
        [
            ("type", "keyword"),
            ("'a", "type"),
            ("t", "type"),
            ("Box", "type"),
            ("of", "keyword"),
            ("'a", "type"),
            ("Empty", "type"),
        ],
        [("let", "keyword"), ("0x1F", "number")],
        [
            ("let", "keyword"),
            ("name", "function"),
            ("sprintf", "function"),
            ('"box ', "string"),
            ("%d", "constant"),
            ('"', "string"),
            ("List", "type"),
            ("length", "function"),
            ("1", "number"),
        ],
        [
            ("let", "keyword"),
            ("rec", "keyword"),
            ("half", "function"),
            ("if", "keyword"),
            ("1.5", "number"),
            ("then", "keyword"),
            ("'c'", "string"),
            ("else", "keyword"),
            ("match", "keyword"),
            ("with", "keyword"),
            ("Some", "type"),
            ("None", "type"),
            ("true", "constant"),
        ],
        [("end", "keyword")],
    ]
    assert kinds[5] == "cccccccccccccccccccccccccccsssssssscccccccccccccccccccccccc"
    assert (
        kinds[6]
        == "cccccccccccccccccccccccccccccccccccsssccccccccccccccccccccccccccccccccccccccccccccc"
    )


def test_julia_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "module App\n"
        "using LinearAlgebra: norm\n"
        "const LIMIT = 0x1F\n"
        "struct Box{T} <: Shape\n"
        "    value::T\n"
        "end\n"
        "function name(items::Vector{T}) where T\n"
        '    return "box $(length(items) + 1) of $LIMIT"\n'
        "end\n"
        "half(x) = x > 1.5 ? 'c' : nothing #= block =#\n"
        "@show map(x -> x^2, [1, 2]) :sym true\n"
        "end\n"
    )
    lines, kinds = faces_and_kinds("julia", "julia", text)
    assert lines[:13] == [
        [("# a comment", "comment")],
        [("module", "keyword")],
        [("using", "keyword")],
        [("const", "keyword"), ("0x1F", "number")],
        [("struct", "keyword"), ("Box", "type"), ("T", "type"), ("Shape", "type")],
        [("T", "type")],
        [("end", "keyword")],
        [
            ("function", "keyword"),
            ("name", "function"),
            ("Vector", "type"),
            ("T", "type"),
            ("where", "keyword"),
        ],
        [
            ("return", "keyword"),
            ('"box ', "string"),
            ("length", "function"),
            ("1", "number"),
            (" of ", "string"),
            ('"', "string"),
        ],
        [("end", "keyword")],
        [("half", "function"), ("1.5", "number"), ("'c'", "string"), ("#= block =#", "comment")],
        [
            ("@show", "decorator"),
            ("map", "function"),
            ("2", "number"),
            ("1", "number"),
            ("2", "number"),
            (":sym", "constant"),
            ("true", "constant"),
        ],
        [("end", "keyword")],
    ]
    assert kinds[8] == "cccccccccccsssssccccccccccccccccccccssssccccccs"
    assert kinds[10] == "ccccccccccccccccccccssscccccccccccmmmmmmmmmmm"


def test_elixir_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "defmodule App.Box do\n"
        '  @moduledoc "A box."\n'
        "  @limit 0x1F\n"
        "  defstruct [:value, count: 1.5]\n"
        '  def name(items) when is_list(items), do: "box #{length(items) + 1} of #{@limit}"\n'
        "  defp half(x), do: if(x > 1.5, do: ?c, else: nil)\n"
        "  def run(%__MODULE__{value: v}), do: Enum.map(v, &String.upcase/1) |> IO.inspect(label: ~s(out))\n"
        "end\n"
    )
    lines, kinds = faces_and_kinds("elixir", "elixir", text)
    assert lines[:9] == [
        [("# a comment", "comment")],
        [("defmodule", "keyword"), ("App.Box", "type"), ("do", "keyword")],
        [("@moduledoc", "decorator"), ('"A box."', "string")],
        [("@limit", "decorator"), ("0x1F", "number")],
        [
            ("defstruct", "keyword"),
            (":value", "constant"),
            ("count: ", "constant"),
            ("1.5", "number"),
        ],
        [
            ("def", "keyword"),
            ("name", "function"),
            ("when", "keyword"),
            ("is_list", "function"),
            ("do: ", "constant"),
            ('"box ', "string"),
            ("length", "function"),
            ("1", "number"),
            (" of ", "string"),
            ("@limit", "decorator"),
            ('"', "string"),
        ],
        [
            ("defp", "keyword"),
            ("half", "function"),
            ("do: ", "constant"),
            ("if", "keyword"),
            ("1.5", "number"),
            ("do: ", "constant"),
            ("?c", "string"),
            ("else: nil", "constant"),
        ],
        [
            ("def", "keyword"),
            ("run", "function"),
            ("value: ", "constant"),
            ("do: ", "constant"),
            ("Enum", "type"),
            ("map", "function"),
            ("String", "type"),
            ("upcase", "function"),
            ("1", "number"),
            ("IO", "type"),
            ("inspect", "function"),
            ("label: ", "constant"),
            ("~s(out)", "string"),
        ],
        [("end", "keyword")],
    ]
    assert kinds[2] == "cccccccccccccssssssss"
    assert (
        kinds[5]
        == "cccccccccccccccccccccccccccccccccccccccccccsssssccccccccccccccccccccsssscccccccccs"
    )


def test_erlang_from_a_parse_tree() -> None:
    text = (
        "%% a comment\n"
        "-module(box).\n"
        "-export([name/1, half/1]).\n"
        "-define(LIMIT, 16#1F).\n"
        "-record(box, {value, count = 1.5}).\n"
        'name(Items) when is_list(Items) -> io_lib:format("box ~p of ~p", [length(Items) + 1, ?LIMIT]).\n'
        "half(X) -> case X > 1.5 of true -> $c; false -> undefined end.\n"
        'run(#box{value = V}) -> lists:map(fun(E) -> <<"bin">> end, V).\n'
    )
    lines, kinds = faces_and_kinds("erlang", "erlang", text)
    assert lines[:8] == [
        [("%% a comment", "comment")],
        [("-module(box).", "decorator")],
        [
            ("-export", "decorator"),
            ("name", "function"),
            ("1", "number"),
            ("half", "function"),
            ("1", "number"),
        ],
        [("-define", "decorator"), ("LIMIT", "type"), ("16#1F", "number")],
        [
            ("-record", "decorator"),
            ("box", "constant"),
            ("value", "constant"),
            ("count", "constant"),
            ("1.5", "number"),
        ],
        [
            ("name", "function"),
            ("Items", "type"),
            ("when", "keyword"),
            ("is_list", "function"),
            ("Items", "type"),
            ("io_lib", "type"),
            ("format", "function"),
            ('"box ~p of ~p"', "string"),
            ("length", "function"),
            ("Items", "type"),
            ("1", "number"),
            ("?LIMIT", "decorator"),
        ],
        [
            ("half", "function"),
            ("X", "type"),
            ("case", "keyword"),
            ("X", "type"),
            ("1.5", "number"),
            ("of", "keyword"),
            ("true", "constant"),
            ("$c", "string"),
            ("false", "constant"),
            ("undefined", "constant"),
            ("end", "keyword"),
        ],
        [
            ("run", "function"),
            ("#box", "type"),
            ("value", "constant"),
            ("V", "type"),
            ("lists", "type"),
            ("map", "function"),
            ("fun", "keyword"),
            ("E", "type"),
            ('"bin"', "string"),
            ("end", "keyword"),
            ("V", "type"),
        ],
    ]
    assert (
        kinds[5]
        == "cccccccccccccccccccccccccccccccccccccccccccccccccssssssssssssssccccccccccccccccccccccccccccccc"
    )
    assert kinds[6] == "cccccccccccccccccccccccccccccccccccssccccccccccccccccccccccccc"


def test_clojure_from_a_parse_tree() -> None:
    text = (
        "; a comment\n"
        "(ns app.core (:require [clojure.string :as str]))\n"
        "(def ^:const limit 0x1F)\n"
        '(defn name [items] (str "box " (+ (count items) 1) " of " limit))\n'
        "(defn half [x] (if (> x 1.5) \\c nil))\n"
        '(let [m {:value true, :re #"ab+c"}] (map #(str/upper-case %) (:value m)))\n'
        "#_(ignored form) 'quoted\n"
    )
    lines, kinds = faces_and_kinds("clojure", "clojure", text)
    assert lines[:7] == [
        [("; a comment", "comment")],
        [("ns", "keyword"), (":require", "constant"), (":as", "constant")],
        [("def", "keyword"), ("^:const", "decorator"), ("0x1F", "number")],
        [
            ("defn", "keyword"),
            ("name", "function"),
            ("str", "function"),
            ('"box "', "string"),
            ("+", "function"),
            ("count", "function"),
            ("1", "number"),
            ('" of "', "string"),
        ],
        [
            ("defn", "keyword"),
            ("half", "function"),
            ("if", "keyword"),
            (">", "function"),
            ("1.5", "number"),
            ("\\c", "string"),
            ("nil", "constant"),
        ],
        [
            ("let", "keyword"),
            (":value", "constant"),
            ("true", "constant"),
            (":re", "constant"),
            ('#"ab+c"', "string"),
            ("map", "function"),
            (":value", "constant"),
        ],
        [("#_(ignored form)", "comment")],
    ]
    assert kinds[3] == "ccccccccccccccccccccccccsssssscccccccccccccccccccccsssssscccccccc"
    assert kinds[4] == "cccccccccccccccccccccccccccccsscccccc"


def test_cmake_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "cmake_minimum_required(VERSION 3.20)\n"
        "project(app LANGUAGES CXX)\n"
        'set(SRCS main.cpp "${CMAKE_SOURCE_DIR}/box.cpp")\n'
        "if(WIN32 AND NOT ${BUILD_SHARED})\n"
        "  add_executable(app ${SRCS})\n"
        "else()\n"
        '  message(STATUS "skipping $ENV{HOME}")\n'
        "endif()\n"
        "function(pad target) #[[ a bracket comment ]]\n"
        "  target_link_libraries(${target} PRIVATE m)\n"
        "endfunction()\n"
    )
    lines, kinds = faces_and_kinds("cmake", "cmake", text)
    assert lines[:12] == [
        [("# a comment", "comment")],
        [("cmake_minimum_required", "function")],
        [("project", "function")],
        [
            ("set", "function"),
            ('"', "string"),
            ("${CMAKE_SOURCE_DIR}", "constant"),
            ('/box.cpp"', "string"),
        ],
        [
            ("if", "keyword"),
            ("AND", "keyword"),
            ("NOT", "keyword"),
            ("${BUILD_SHARED}", "constant"),
        ],
        [("add_executable", "function"), ("${SRCS}", "constant")],
        [("else", "keyword")],
        [
            ("message", "function"),
            ("STATUS", "keyword"),
            ('"skipping ', "string"),
            ("$ENV{HOME}", "constant"),
            ('"', "string"),
        ],
        [("endif", "keyword")],
        [("function", "keyword"), ("#[[ a bracket comment ]]", "comment")],
        [("target_link_libraries", "function"), ("${target}", "constant"), ("PRIVATE", "keyword")],
        [("endfunction", "keyword")],
    ]
    assert kinds[3] == "ccccccccccccccccccsssssssssssssssssssssssssssssc"
    assert kinds[7] == "cccccccccccccccccsssssssssssssssssssssc"


def test_graphql_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "query Boxes($first: Int = 10, $ok: Boolean!) @cached {\n"
        '  boxes(first: $first, kind: LARGE, name: "box") { id ...Parts @include(if: $ok) }\n'
        "}\n"
        "fragment Parts on Box { size(unit: 1.5) }\n"
        '"""A box."""\n'
        "type Box implements Shape { id: ID! tags: [String!] }\n"
        "enum Kind { LARGE SMALL }\n"
    )
    lines, kinds = faces_and_kinds("graphql", "graphql", text)
    assert lines[:8] == [
        [("# a comment", "comment")],
        [
            ("query", "keyword"),
            ("Boxes", "function"),
            ("$first", "constant"),
            ("Int", "type"),
            ("10", "number"),
            ("$ok", "constant"),
            ("Boolean", "type"),
            ("@cached", "decorator"),
        ],
        [
            ("boxes", "function"),
            ("first", "type"),
            ("$first", "constant"),
            ("kind", "type"),
            ("LARGE", "constant"),
            ("name", "type"),
            ('"box"', "string"),
            ("id", "function"),
            ("Parts", "function"),
            ("@include(if: $ok)", "decorator"),
        ],
        [],
        [
            ("fragment", "keyword"),
            ("Parts", "function"),
            ("on", "keyword"),
            ("Box", "type"),
            ("size", "function"),
            ("unit", "type"),
            ("1.5", "number"),
        ],
        [('"""A box."""', "comment")],
        [
            ("type", "keyword"),
            ("Box", "type"),
            ("implements", "keyword"),
            ("Shape", "type"),
            ("id", "function"),
            ("ID", "type"),
            ("tags", "function"),
            ("String", "type"),
        ],
        [("enum", "keyword"), ("Kind", "type"), ("LARGE", "constant"), ("SMALL", "constant")],
    ]
    assert (
        kinds[2]
        == "ccccccccccccccccccccccccccccccccccccccccccsssssccccccccccccccccccccccccccccccccccc"
    )


def test_fish_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "set -l limit 31\n"
        "function name --argument-names items\n"
        "    echo \"box $items of $limit\" 'raw $x' (count $argv)\n"
        "end\n"
        "if test -n \"$HOME\"; and not string match -q '*.txt' $file\n"
        "    for f in *.txt; cat $f | grep -v x; end\n"
        "else\n"
        "    return 1\n"
        "end\n"
    )
    lines, kinds = faces_and_kinds("fish", "fish", text)
    assert lines[:10] == [
        [("# a comment", "comment")],
        [("set", "function"), ("-l", "decorator"), ("31", "number")],
        [
            ("function", "keyword"),
            ("name", "function"),
            ("--argument-names", "decorator"),
            ("items", "decorator"),
        ],
        [
            ("echo", "function"),
            ('"box ', "string"),
            ("$items", "constant"),
            (" of ", "string"),
            ("$limit", "constant"),
            ('"', "string"),
            ("'raw $x'", "string"),
            ("count", "function"),
            ("$argv", "constant"),
        ],
        [("end", "keyword")],
        [
            ("if", "keyword"),
            ("test", "function"),
            ("-n", "decorator"),
            ('"', "string"),
            ("$HOME", "constant"),
            ('"', "string"),
            ("and", "keyword"),
            ("not", "keyword"),
            ("string", "function"),
            ("-q", "decorator"),
            ("'*.txt'", "string"),
            ("$file", "constant"),
        ],
        [
            ("for", "keyword"),
            ("in", "keyword"),
            ("cat", "function"),
            ("$f", "constant"),
            ("grep", "function"),
            ("-v", "decorator"),
            ("end", "keyword"),
        ],
        [("else", "keyword")],
        [("return", "keyword"), ("1", "number")],
        [("end", "keyword")],
    ]
    assert kinds[3] == "cccccccccsssssssssssssssssssssscsssssssscccccccccccccc"
    assert kinds[5] == "cccccccccccsssssssccccccccccccccccccccccccccssssssscccccc"


# -- the languages added by ALG-8 -------------------------------------------------------------
#
# As those of ALG-7: one sample for each, and all that the editor makes of it.


def test_swift_from_a_parse_tree() -> None:
    text = (
        "import Foundation\n"
        "// a line\n"
        "@MainActor final class Box<T>: Base, Shape {\n"
        "    private let limit = 0x1F /* block */\n"
        '    func name(_ items: [T]) -> String { return "box \\(items.count + 1) of \\(limit)" }\n'
        "    static func make(n: Int? = nil) -> Box? {\n"
        "        guard let n = n, n > 1.5 else { return nil }\n"
        "        return try? Box(value: true)\n"
        "    }\n"
        "}\n"
    )
    lines, kinds = faces_and_kinds("swift", "swift", text)
    assert lines[:8] == [
        [("import", "keyword")],
        [("// a line", "comment")],
        [
            ("@MainActor", "decorator"),
            ("final", "keyword"),
            ("class", "keyword"),
            ("Box", "type"),
            ("T", "type"),
            ("Base", "type"),
            ("Shape", "type"),
        ],
        [
            ("private", "keyword"),
            ("let", "keyword"),
            ("0x1F", "number"),
            ("/* block */", "comment"),
        ],
        [
            ("func", "keyword"),
            ("name", "function"),
            ("T", "type"),
            ("String", "type"),
            ("return", "keyword"),
            ('"box \\(', "string"),
            ("1", "number"),
            (") of \\(", "string"),
            (')"', "string"),
        ],
        [
            ("static", "keyword"),
            ("func", "keyword"),
            ("make", "function"),
            ("Int", "type"),
            ("nil", "constant"),
            ("Box", "type"),
        ],
        [
            ("guard", "keyword"),
            ("let", "keyword"),
            ("1.5", "number"),
            ("else", "keyword"),
            ("return", "keyword"),
            ("nil", "constant"),
        ],
        [("return", "keyword"), ("try?", "keyword"), ("Box", "function"), ("true", "constant")],
    ]
    assert kinds[3] == "cccccccccccccccccccccccccccccmmmmmmmmmmm"
    assert (
        kinds[4]
        == "cccccccccccccccccccccccccccccccccccccccccccccccssssssscccccccccccccccssssssscccccsscc"
    )


def test_perl_from_a_parse_tree() -> None:
    text = (
        "#!/usr/bin/perl\n"
        "use strict; # a comment\n"
        "package App::Box;\n"
        "my $limit = 0x1F;\n"
        'sub name { my ($self, @items) = @_; return "box ${\\ scalar @items} of $limit\\n"; }\n'
        "my %h = (key => 'raw $x', n => 1.5);\n"
        'if ($text =~ m/ab+c/i) { print STDERR join(",", sort keys %h); }\n'
        "=pod\n"
        "A document.\n"
        "=cut\n"
    )
    lines, kinds = faces_and_kinds("perl", "perl", text)
    assert lines[:10] == [
        [("#!/usr/bin/perl", "comment")],
        [("use", "keyword"), ("strict", "type"), ("# a comment", "comment")],
        [("package", "keyword"), ("App::Box", "type")],
        [("my", "keyword"), ("$limit", "decorator"), ("0x1F", "number")],
        [
            ("sub", "keyword"),
            ("name", "function"),
            ("my", "keyword"),
            ("$self", "decorator"),
            ("@items", "decorator"),
            ("@_", "decorator"),
            ("return", "keyword"),
            ('"box ', "string"),
            ("${\\ scalar @items}", "decorator"),
            (" of ", "string"),
            ("$limit", "decorator"),
            ("\\n", "constant"),
            ('"', "string"),
        ],
        [
            ("my", "keyword"),
            ("%h", "decorator"),
            ("key", "constant"),
            ("'raw $x'", "string"),
            ("n", "constant"),
            ("1.5", "number"),
        ],
        [
            ("if", "keyword"),
            ("$text", "decorator"),
            ("m/ab+c/i", "string"),
            ("print", "function"),
            ("STDERR", "type"),
            ("join", "function"),
            ('","', "string"),
            ("sort", "function"),
            ("keys", "function"),
            ("%h", "decorator"),
        ],
        [("=pod", "comment")],
        [("A document.", "comment")],
        [("=cut", "comment")],
    ]
    assert kinds[1] == "ccccccccccccmmmmmmmmmmm"
    assert (
        kinds[4]
        == "cccccccccccccccccccccccccccccccccccccccccccssssssssssssssssssssssssssssssssssssccc"
    )


def test_sql_from_a_parse_tree() -> None:
    text = (
        "-- a comment\n"
        "CREATE TABLE boxes (id INT PRIMARY KEY, name VARCHAR(40) NOT NULL, size FLOAT DEFAULT 1.5);\n"
        "SELECT b.name, COUNT(*) AS n /* block */\n"
        "FROM boxes AS b JOIN shapes s ON s.id = b.id\n"
        "WHERE b.name LIKE 'box%' AND b.size > 31 OR b.ok IS NULL\n"
        "GROUP BY b.name ORDER BY n DESC LIMIT 10;\n"
        "INSERT INTO boxes (id, name) VALUES (1, 'it''s');\n"
    )
    lines, kinds = faces_and_kinds("sql", "sql", text)
    assert lines[:7] == [
        [("-- a comment", "comment")],
        [
            ("CREATE", "keyword"),
            ("TABLE", "keyword"),
            ("boxes", "type"),
            ("id", "decorator"),
            ("INT", "keyword"),
            ("PRIMARY", "keyword"),
            ("KEY", "keyword"),
            ("name", "decorator"),
            ("VARCHAR", "keyword"),
            ("40", "number"),
            ("NOT", "keyword"),
            ("NULL", "keyword"),
            ("size", "decorator"),
            ("FLOAT", "keyword"),
            ("DEFAULT", "keyword"),
            ("1.5", "number"),
        ],
        [
            ("SELECT", "keyword"),
            ("b", "type"),
            ("COUNT", "function"),
            ("AS", "keyword"),
            ("/* block */", "comment"),
        ],
        [
            ("FROM", "keyword"),
            ("boxes", "type"),
            ("AS", "keyword"),
            ("JOIN", "keyword"),
            ("shapes", "type"),
            ("ON", "keyword"),
            ("s", "type"),
            ("b", "type"),
        ],
        [
            ("WHERE", "keyword"),
            ("b", "type"),
            ("LIKE", "keyword"),
            ("'box%'", "string"),
            ("AND", "keyword"),
            ("b", "type"),
            ("31", "number"),
            ("OR", "keyword"),
            ("b", "type"),
            ("IS", "keyword"),
            ("NULL", "keyword"),
        ],
        [
            ("GROUP", "keyword"),
            ("BY", "keyword"),
            ("b", "type"),
            ("ORDER", "keyword"),
            ("BY", "keyword"),
            ("DESC", "keyword"),
            ("LIMIT", "keyword"),
            ("10", "number"),
        ],
        [
            ("INSERT", "keyword"),
            ("INTO", "keyword"),
            ("boxes", "type"),
            ("VALUES", "keyword"),
            ("1", "number"),
            ("'it''s'", "string"),
        ],
    ]
    assert kinds[2] == "cccccccccccccccccccccccccccccmmmmmmmmmmm"
    assert kinds[4] == "ccccccccccccccccccsssssscccccccccccccccccccccccccccccccc"


def test_latex_from_a_parse_tree() -> None:
    text = (
        "% a comment\n"
        "\\documentclass[11pt]{article}\n"
        "\\usepackage{amsmath}\n"
        "\\newcommand{\\half}[1]{\\frac{#1}{2}}\n"
        "\\begin{document}\n"
        "\\section{A box} \\label{sec:box}\n"
        "Text with \\emph{stress}, $x^2 + 1$ and \\ref{sec:box}.\n"
        "\\begin{equation} a = \\half{b} \\end{equation}\n"
        "\\end{document}\n"
    )
    lines, kinds = faces_and_kinds("latex", "latex", text)
    assert lines[:9] == [
        [("% a comment", "comment")],
        [("\\documentclass", "keyword"), ("11pt", "decorator"), ("{article}", "string")],
        [("\\usepackage", "keyword"), ("{amsmath}", "string")],
        [
            ("\\newcommand", "keyword"),
            ("\\half", "function"),
            ("\\frac", "function"),
            ("#1", "constant"),
        ],
        [("\\begin", "keyword"), ("document", "type")],
        [("\\section", "keyword"), ("{A box}", "bold"), ("\\label", "keyword")],
        [
            ("\\emph", "function"),
            ("$x^2 + 1$", "string"),
            ("\\ref", "keyword"),
            ("{sec:box}", "constant"),
        ],
        [("\\begin{equation} a = \\half{b} \\end{equation}", "string")],
        [("\\end", "keyword"), ("document", "type")],
    ]
    assert kinds[0] == "mmmmmmmmmmm"


def test_emacs_lisp_from_a_parse_tree() -> None:
    text = (
        ";; a comment\n"
        "(require 'cl-lib)\n"
        '(defvar box-limit 31 "The limit.")\n'
        "(defun box-name (items &optional n)\n"
        '  "Name ITEMS."\n'
        '  (format "box %d of %d" (1+ (length items)) box-limit))\n'
        "(let ((c ?a) (v [1 2.5]) (k :key)) (if (> c 1.5) nil t))\n"
        "`(quoted ,box-limit ,@items)\n"
    )
    lines, kinds = faces_and_kinds("emacs-lisp", "elisp", text)
    assert lines[:8] == [
        [(";; a comment", "comment")],
        [("require", "keyword")],
        [("defvar", "keyword"), ("31", "number"), ('"The limit."', "string")],
        [("defun", "keyword"), ("box-name", "function"), ("&optional", "decorator")],
        [('"Name ITEMS."', "string")],
        [('"box %d of %d"', "string")],
        [
            ("let", "keyword"),
            ("?a", "string"),
            ("1", "number"),
            ("2.5", "number"),
            (":key", "constant"),
            ("if", "keyword"),
            ("1.5", "number"),
            ("nil", "constant"),
            ("t", "constant"),
        ],
        [(",box-limit", "decorator"), (",@items", "decorator")],
    ]
    assert kinds[2] == "cccccccccccccccccccccssssssssssssc"
    assert kinds[4] == "ccsssssssssssss"


def test_objective_c_from_a_parse_tree() -> None:
    text = (
        "#import <Foundation/Foundation.h>\n"
        "// a line\n"
        "@interface Box : Base <Shape>\n"
        "@property (nonatomic, copy) NSString *name;\n"
        "- (NSString *)nameFor:(NSArray *)items;\n"
        "@end\n"
        "@implementation Box\n"
        '- (NSString *)nameFor:(NSArray *)items { return [NSString stringWithFormat:@"box %lu", items.count + 0x1F]; }\n'
        "+ (BOOL)ok { return self == nil ? NO : YES; } /* block */\n"
        "@end\n"
    )
    lines, kinds = faces_and_kinds("objc", "objc", text)
    assert lines[:10] == [
        [("#import", "decorator"), ("<Foundation/Foundation.h>", "string")],
        [("// a line", "comment")],
        [("@interface", "keyword"), ("Box", "type"), ("Shape", "type")],
        [
            ("@property", "keyword"),
            ("nonatomic", "decorator"),
            ("copy", "decorator"),
            ("NSString", "type"),
        ],
        [("NSString", "type"), ("nameFor", "function"), ("NSArray", "type")],
        [("@end", "keyword")],
        [("@implementation", "keyword"), ("Box", "type")],
        [
            ("NSString", "type"),
            ("nameFor", "function"),
            ("NSArray", "type"),
            ("return", "keyword"),
            ("stringWithFormat", "function"),
            ('@"box %lu"', "string"),
            ("0x1F", "number"),
        ],
        [
            ("BOOL", "type"),
            ("ok", "function"),
            ("return", "keyword"),
            ("self", "constant"),
            ("nil", "constant"),
            ("NO", "constant"),
            ("YES", "constant"),
            ("/* block */", "comment"),
        ],
        [("@end", "keyword")],
    ]
    assert kinds[0] == "ccccccccsssssssssssssssssssssssss"
    assert (
        kinds[7]
        == "cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccsssssssssscccccccccccccccccccccccc"
    )


def test_r_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        "library(stats)\n"
        "limit <- 0x1F\n"
        "name <- function(items, n = 1.5) { paste0(\"box \", length(items) + 1L, ' of ', limit) }\n"
        "half <- \\(x) if (is.null(x) || x > TRUE) NA else x / 2\n"
        "for (i in seq_len(3)) print(df$col[i] %in% c(NULL, Inf))\n"
    )
    lines, kinds = faces_and_kinds("r", "r", text)
    assert lines[:6] == [
        [("# a comment", "comment")],
        [("library", "function")],
        [("0x1F", "number")],
        [
            ("name", "function"),
            ("function", "keyword"),
            ("items", "decorator"),
            ("n", "decorator"),
            ("1.5", "number"),
            ("paste0", "function"),
            ('"box "', "string"),
            ("length", "function"),
            ("1L", "number"),
            ("' of '", "string"),
        ],
        [
            ("half", "function"),
            ("\\", "keyword"),
            ("x", "decorator"),
            ("if", "keyword"),
            ("is.null", "function"),
            ("TRUE", "constant"),
            ("NA", "constant"),
            ("else", "keyword"),
            ("2", "number"),
        ],
        [
            ("for", "keyword"),
            ("in", "keyword"),
            ("seq_len", "function"),
            ("3", "number"),
            ("print", "function"),
            ("c", "function"),
            ("NULL", "constant"),
            ("Inf", "constant"),
        ],
    ]
    assert (
        kinds[3]
        == "ccccccccccccccccccccccccccccccccccccccccccssssssccccccccccccccccccccccsssssscccccccccc"
    )


def test_powershell_from_a_parse_tree() -> None:
    text = (
        "# a comment\n"
        'param([string]$Name = "box", [int]$Limit = 0x1F)\n'
        "function Get-Name {\n"
        "    param($Items)\n"
        '    return "box $($Items.Count + 1) of $Limit"\n'
        "}\n"
        "<# a block\n"
        "comment #>\n"
        "if ($null -eq $Name -and $Limit -gt 1.5) { Write-Host 'raw $x' -ForegroundColor Red }\n"
        "foreach ($i in 1..3) { Get-ChildItem -Path . | Where-Object { $_.Length -gt 10 } }\n"
        "[System.Math]::Max(1, $TRUE)\n"
    )
    lines, kinds = faces_and_kinds("powershell", "powershell", text)
    assert lines[:11] == [
        [("# a comment", "comment")],
        [
            ("param", "keyword"),
            ("[string]", "type"),
            ("$Name", "decorator"),
            ('"box"', "string"),
            ("[int]", "type"),
            ("$Limit", "decorator"),
            ("0x1F", "number"),
        ],
        [("function", "keyword"), ("Get-Name", "function")],
        [("param", "keyword"), ("$Items", "decorator")],
        [
            ("return", "keyword"),
            ('"box ', "string"),
            ("$Items", "decorator"),
            ("1", "number"),
            (" of ", "string"),
            ("$Limit", "decorator"),
            ('"', "string"),
        ],
        [],
        [("<# a block", "comment")],
        [("comment #>", "comment")],
        [
            ("if", "keyword"),
            ("$null", "constant"),
            ("-eq", "keyword"),
            ("$Name", "decorator"),
            ("-and", "keyword"),
            ("$Limit", "decorator"),
            ("-gt", "keyword"),
            ("1.5", "number"),
            ("Write-Host", "function"),
            ("'raw $x'", "string"),
            ("-ForegroundColor", "decorator"),
        ],
        [
            ("foreach", "keyword"),
            ("$i", "decorator"),
            ("in", "keyword"),
            ("1..3", "function"),
            ("Get-ChildItem", "function"),
            ("-Path", "decorator"),
            ("Where-Object", "function"),
            ("$_", "decorator"),
            ("-gt", "keyword"),
            ("10", "number"),
        ],
        [("[System.Math]", "type"), ("Max", "function"), ("1", "number"), ("$TRUE", "constant")],
    ]
    assert kinds[1] == "ccccccccccccccccccccccsssssccccccccccccccccccccc"
    assert kinds[4] == "cccccccccccssssscccccccccccccccccccsssssssssss"


def test_restructured_text_from_a_parse_tree() -> None:
    text = (
        "=====\n"
        "A box\n"
        "=====\n"
        "\n"
        ".. a comment\n"
        "\n"
        "Some *stress*, **strong** text and ``code``, a `link <https://example.org>`_ and :ref:`a role`.\n"
        "\n"
        "- item one\n"
        "- item two\n"
        "\n"
        ".. code-block:: python\n"
        "\n"
        '   print("box")\n'
        "\n"
        ".. note:: A note.\n"
    )
    lines, kinds = faces_and_kinds("rst", "rst", text)
    assert lines[:16] == [
        [("=====", "keyword")],
        [("A box", "bold")],
        [("=====", "keyword")],
        [],
        [(".. a comment", "comment")],
        [],
        [
            ("*stress*", "italic"),
            ("**strong**", "bold"),
            ("``code``", "string"),
            ("`link <https://example.org>`_", "constant"),
            (":ref:", "function"),
            ("`a role`", "constant"),
        ],
        [],
        [("-", "keyword")],
        [("-", "keyword")],
        [],
        [("..", "keyword"), ("code-block", "function")],
        [],
        [('print("box")', "string")],
        [],
        [("..", "keyword"), ("note", "function")],
    ]
    assert kinds[4] == "mmmmmmmmmmmm"


def test_common_lisp_from_a_parse_tree() -> None:
    text = (
        ";; a comment\n"
        "(defpackage :app (:use :cl))\n"
        '(defparameter *limit* #x1F "The limit.")\n'
        "(defun name (items &optional (n 1.5))\n"
        '  "Name ITEMS."\n'
        '  (format nil "box ~a of ~a" (1+ (length items)) *limit*))\n'
        "(let ((c #\\a) (k :key)) (if (> n 1) nil t)) #| block |#\n"
        "(loop for x in '(1 2) collect (* x x))\n"
        "(LET ((x 1)) (IF x T NIL))\n"
    )
    lines, kinds = faces_and_kinds("common-lisp", "commonlisp", text)
    assert lines[:9] == [
        [(";; a comment", "comment")],
        [
            ("defpackage", "keyword"),
            (":app", "constant"),
            (":use", "constant"),
            (":cl", "constant"),
        ],
        [
            ("defparameter", "keyword"),
            ("*limit*", "decorator"),
            ("#x1F", "number"),
            ('"The limit."', "string"),
        ],
        [("defun", "keyword"), ("name", "function"), ("&optional", "decorator"), ("1.5", "number")],
        [('"Name ITEMS."', "string")],
        [
            ("nil", "constant"),
            ('"box ', "string"),
            ("~a", "constant"),
            (" of ", "string"),
            ("~a", "constant"),
            ('"', "string"),
            ("*limit*", "decorator"),
        ],
        [
            ("let", "keyword"),
            ("#\\a", "string"),
            (":key", "constant"),
            ("if", "keyword"),
            ("1", "number"),
            ("nil", "constant"),
            ("t", "constant"),
            ("#| block |#", "comment"),
        ],
        [
            ("loop", "keyword"),
            ("for", "keyword"),
            ("in", "keyword"),
            ("1", "number"),
            ("2", "number"),
            ("collect", "keyword"),
        ],
        [
            ("LET", "keyword"),
            ("1", "number"),
            ("IF", "keyword"),
            ("T", "constant"),
            ("NIL", "constant"),
        ],
    ]
    assert kinds[2] == "cccccccccccccccccccccccccccssssssssssssc"
    assert kinds[6] == "cccccccccsssccccccccccccccccccccccccccccccccmmmmmmmmmmm"


def test_scheme_from_a_parse_tree() -> None:
    text = (
        "; a comment\n"
        "(define limit #x1F)\n"
        '(define (name items) (string-append "box " (number->string (+ (length items) 1))))\n'
        "(let ((c #\\a) (ok #t)) (if (> 1.5 1) 'sym #f)) #| block |#\n"
        "(lambda (x) (cond ((null? x) '()) (else (car x))))\n"
    )
    lines, kinds = faces_and_kinds("scheme", "scheme", text)
    assert lines[:5] == [
        [("; a comment", "comment")],
        [("define", "keyword"), ("limit", "function"), ("#x1F", "number")],
        [("define", "keyword"), ("name", "function"), ('"box "', "string"), ("1", "number")],
        [
            ("let", "keyword"),
            ("#\\a", "string"),
            ("#t", "constant"),
            ("if", "keyword"),
            ("1.5", "number"),
            ("1", "number"),
            ("#f", "constant"),
            ("#| block |#", "comment"),
        ],
        [("lambda", "keyword"), ("cond", "keyword"), ("else", "keyword")],
    ]
    assert (
        kinds[2]
        == "ccccccccccccccccccccccccccccccccccccsssssscccccccccccccccccccccccccccccccccccccccc"
    )
    assert kinds[3] == "cccccccccssscccccccccccccccccccccccccccccccccccmmmmmmmmmmm"


def test_assembly_from_a_parse_tree() -> None:
    text = (
        ".section .text\n"
        "; a comment\n"
        ".globl main\n"
        "main:\n"
        "    push rbp            ; saved\n"
        "    mov rax, 0x1F\n"
        "    lea rdi, [rip + msg]\n"
        "    call printf\n"
        "    jmp .done\n"
        "msg:\n"
        '    .asciz "box %d\\n"\n'
    )
    lines, kinds = faces_and_kinds("asm", "asm", text)
    assert lines[:11] == [
        [(".section", "decorator")],
        [("; a comment", "comment")],
        [(".globl", "decorator"), ("main", "type")],
        [("main:", "function")],
        [("push", "keyword"), ("rbp", "type"), ("; saved", "comment")],
        [("mov", "keyword"), ("rax", "type"), ("0x1F", "number")],
        [("lea", "keyword"), ("rdi", "type"), ("rip", "type"), ("msg", "type")],
        [("call", "keyword"), ("printf", "type")],
        [("jmp", "keyword")],
        [("msg:", "function")],
        [(".asciz", "decorator"), ('"box %d\\n"', "string")],
    ]
    assert kinds[4] == "ccccccccccccccccccccccccmmmmmmm"
    assert kinds[10] == "cccccccccccssssssssss"
