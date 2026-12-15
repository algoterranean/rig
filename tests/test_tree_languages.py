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


def outline_of(
    mode: str, grammar: str, text: str
) -> tuple[list[list[int]], list[list[Any]] | None]:
    """What the queries `folds.scm` and `textobjects.scm` of GRAMMAR give
    for TEXT: the ranges that can be folded as [first line, last line], and
    the symbols as [name, kind, first line, last line, the name's line, the
    index of its parent].  The symbols are None for a grammar that has no
    `textobjects.scm`: a language with nothing that has a name."""
    needs(grammar)
    done = subprocess.run(
        [sys.executable, "-c", OUTLINE_SCRIPT, mode], input=text, text=True, capture_output=True,
        env={**os.environ, "PYTHON_GIL": "0"}, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert result["tree"] is True
    assert result["folds"] is not None, f"{grammar} has no folds.scm that compiles"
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


# The other grammars, one test each: a sample, and all that its two queries give.


def test_asm_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "asm",
        "asm",
        """\
.section .data
; A small x86-64 program.
; It prints a line and exits.
msg:
    .asciz "hello"
count:
    .long 3

.section .text
.globl main

main:
    push rbp
    mov rbp, rsp
    lea rdi, [rip + msg]
    call puts
    cmp rax, 0
    je .Lzero
    add rax, 1
    jmp .Lout
.Lzero:
    xor rax, rax
.Lout:
    pop rbp
    ret

/* A helper that returns zero.
   It touches no memory. */
helper:
    mov rax, 0x1F
    ; return to the caller
    ret

; the entry for the loader
_start:
    call main
    jmp .Ldone
.Ldone:
    ret
""",
    )
    assert folds == [
        [27, 28],  # a block comment: the only fold the grammar allows
    ]
    assert symbols == [
        ["main", "function", 12, 12, 12, None],  # the label line only: no node for the routine
        ["helper", "function", 29, 29, 29, None],  # no symbol for msg, count or .L labels
        ["_start", "function", 35, 35, 35, None],
    ]


def test_bash_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "shell",
        "bash",
        """\
#!/bin/bash
# Back up a directory.

readonly LIMIT=10

usage() {
  echo "usage: backup DIR"
  exit 1
}

function backup {
  local dir=$1
  if [ -z "$dir" ]; then
    usage
  elif [ ! -d "$dir" ]; then
    echo "no such directory"
  else
    tar -czf "$dir.tar.gz" "$dir"
  fi

  for f in "$dir"/*; do
    echo "$f"
  done

  while read -r line; do
    echo "$line"
  done < list.txt

  case "$1" in
    -v)
      echo verbose
      ;;
    *)
      echo quiet
      ;;
  esac
}

cat <<EOT
Backup finished
at $(date)
EOT

backup "$@"
""",
    )
    assert folds == [
        [6, 8],
        [11, 36],
        [13, 14],  # an `if`, down to its `elif`
        [15, 16],  # an `elif`, down to its `else`
        [17, 18],
        [21, 22],  # a loop: the `done` stays on show
        [25, 26],
        [29, 35],
        [30, 31],  # a `case` branch: the `;;` stays on show
        [33, 34],
        [39, 41],  # a here-document: its delimiter stays on show
    ]
    assert symbols == [
        ["LIMIT", "constant", 4, 4, 4, None],  # a top-level `readonly`
        ["usage", "function", 6, 9, 6, None],
        ["backup", "function", 11, 37, 11, None],
    ]


def test_c_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "c",
        "c",
        """\
#include <stdio.h>

/* A shape. */
struct shape {
    int w;
    int h;
};

enum kind {
    ROUND,
    SQUARE,
};

typedef struct {
    int x;
    int y;
} point_t;

typedef unsigned int id_t;

static const int MAX = 5;

static int area(const struct shape *s)
{
    if (s->w > 0) {
        return s->w * s->h;
    } else {
        return 0;
    }
}

static char *name_of(int kind)
{
    return kind == ROUND ? "round" : "square";
}

int main(void)
{
    int sizes[] = {
        1, 2, 3,
    };
    printf("%d %d", area(NULL),
           sizes[0]);
    return 0;
}
""",
    )
    assert folds == [
        [4, 6],
        [9, 11],
        [14, 16],
        [24, 29],
        [25, 26],  # an `if` block; the `else` block folds on its own
        [27, 28],
        [33, 34],
        [38, 44],
        [39, 40],
        [42, 43],  # a call's arguments over several lines
    ]
    assert symbols == [
        ["shape", "type", 4, 7, 4, None],
        ["kind", "type", 9, 12, 9, None],
        ["point_t", "type", 14, 17, 17, None],  # a typedef of an anonymous struct
        ["id_t", "type", 19, 19, 19, None],  # a typedef of another type
        ["MAX", "constant", 21, 21, 21, None],  # a `const` at the top level
        ["area", "function", 23, 30, 23, None],
        ["name_of", "function", 32, 35, 32, None],  # a function that returns a pointer
        ["main", "function", 37, 45, 37, None],
    ]


def test_cpp_functions_that_return_pointers_and_references_are_symbols() -> None:
    _, symbols = outline_of(
        "cpp",
        "cpp",
        """\
char *name() {
  return 0;
}
Widget &current() {
  return w;
}
char **argv_of() {
  return 0;
}
template <typename T>
T *make() {
  return new T;
}
const char *Widget::label() const {
  return 0;
}
Widget &&moved() {
  return w;
}
Node *&slot() {
  return s;
}
""",
    )
    assert symbols is not None
    assert [(name, kind, first, last) for name, kind, first, last, _, _ in symbols] == [
        ("name", "function", 1, 3),
        ("current", "function", 4, 6),
        ("argv_of", "function", 7, 9),
        ("make", "function", 10, 13),  # with its template line
        ("Widget::label", "function", 14, 16),
        ("moved", "function", 17, 19),
        ("slot", "function", 20, 22),
    ]


def test_c_sharp_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "csharp",
        "c_sharp",
        """\
using System;
using System.Collections.Generic;

namespace Geom
{
    public enum Kind { Round, Square }

    public struct Point
    {
        public int X;
        public int Y;
    }

    public class Shape
    {
        private const int Limit = 10;
        public int Width { get; set; }

        public Shape(int w)
        {
            Width = w;
        }

        public int Area()
        {
            if (Width > 0) {
                return Width * Limit;
            } else {
                return 0;
            }
        }
    }

    public static class Program
    {
        public static void Main()
        {
            var items = new List<int> {
                1,
                2,
            };
            Console.WriteLine(items.Count);
        }
    }
}
""",
    )
    assert folds == [
        [5, 44],  # a namespace body
        [9, 11],
        [15, 31],
        [20, 21],
        [25, 30],
        [26, 27],  # an `if` body, down to the `} else {` line
        [28, 29],
        [35, 43],
        [37, 42],
        [38, 40],
    ]
    assert symbols == [
        ["Geom", "module", 4, 45, 4, None],  # a namespace
        ["Kind", "type", 6, 6, 6, 0],  # an enum on one line
        ["Point", "type", 8, 12, 8, 0],
        ["Shape", "class", 14, 32, 14, 0],
        ["Limit", "constant", 16, 16, 16, 3],  # a field with the `const` modifier
        ["Width", "field", 17, 17, 17, 3],  # a property is a field
        ["Shape", "method", 19, 22, 19, 3],  # a constructor is a method
        ["Area", "method", 24, 31, 24, 3],
        ["Program", "class", 34, 44, 34, 0],
        ["Main", "method", 36, 43, 36, 8],
    ]


def test_clojure_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "clojure",
        "clojure",
        """\
(ns shapes.core
  (:require [clojure.string :as str]))

(def limit 10)

(defrecord Shape [name size])

(defprotocol Area
  (area [shape])
  (describe [shape]))

(defn clamp
  "Limit X to the limit."
  [x]
  (if (> x limit)
    limit
    x))

(defmulti scale :kind)

(defmacro twice [expr]
  `(do ~expr ~expr))

(extend-type Shape
  Area
  (area [s]
    (* (:size s) (:size s)))
  (describe [s]
    (str (:name s))))

(defn -main [& args]
  (let [shapes [(->Shape "a" 1)
                (->Shape "b" 2)]]
    (doseq [s shapes]
      (println (area s)))))
""",
    )
    assert folds == [
        [1, 2],  # every multi-line list folds
        [8, 10],
        [12, 17],
        [15, 17],  # an `if`
        [21, 22],
        [24, 29],
        [26, 27],
        [28, 29],
        [31, 35],
        [32, 35],
        [34, 35],
    ]
    assert symbols == [
        ["shapes.core", "module", 1, 2, 1, None],  # `ns`, the form only
        ["limit", "variable", 4, 4, 4, None],  # `def` is a variable
        ["Shape", "type", 6, 6, 6, None],  # `defrecord`
        ["Area", "class", 8, 10, 8, None],  # `defprotocol`: its signatures are methods
        ["area", "method", 9, 9, 9, 3],
        ["describe", "method", 10, 10, 10, 3],
        ["clamp", "function", 12, 17, 12, None],
        ["scale", "function", 19, 19, 19, None],  # `defmulti`
        ["twice", "function", 21, 22, 21, None],
        ["Shape", "class", 24, 29, 24, None],  # `extend-type`, named for the type
        ["area", "method", 26, 27, 26, 9],  # an implementation in `extend-type`
        ["describe", "method", 28, 29, 28, 9],
        ["-main", "function", 31, 35, 31, None],
    ]


def test_cmake_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "cmake",
        "cmake",
        """\
cmake_minimum_required(VERSION 3.20)
project(rig LANGUAGES CXX)

set(SOURCES
  src/main.cpp
  src/util.cpp
)

function(add_tool name)
  add_executable(${name} src/${name}.cpp)
  target_link_libraries(${name} PRIVATE rig)
endfunction()

macro(use_warnings target)
  if(MSVC)
    target_compile_options(${target} PRIVATE /W4)
  elseif(APPLE)
    target_compile_options(${target} PRIVATE -Wall)
  else()
    target_compile_options(${target} PRIVATE -Wall -Wextra)
  endif()
endmacro()

add_library(rig ${SOURCES})
use_warnings(rig)

foreach(tool IN ITEMS fmt lint)
  add_tool(${tool})
endforeach()

#[[ A block comment
   over two lines. ]]
install(TARGETS rig)
""",
    )
    assert folds == [
        [4, 6],  # a command with its arguments over several lines
        [9, 11],
        [14, 21],  # a macro: the endmacro line stays on show
        [15, 16],  # an if, down to its elseif
        [17, 18],  # an elseif
        [19, 20],  # an else
        [27, 28],
        [31, 32],  # a bracket comment
    ]
    assert symbols == [
        ["add_tool", "function", 9, 12, 9, None],  # named by its first argument
        ["use_warnings", "function", 14, 22, 14, None],
    ]


def test_commonlisp_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "common-lisp",
        "commonlisp",
        """\
;;;; Shapes and their areas.
(defpackage :shapes
  (:use :cl)
  (:export #:area))

(in-package :shapes)

(defvar *limit* 10
  "The largest size.")

(defconstant +pi+ 3.14)

#| A block
   comment. |#

(defstruct shape
  name
  (size 0))

(defclass circle ()
  ((radius :initarg :radius :accessor radius)
   (name :initarg :name)))

(defgeneric area (s)
  (:documentation "The area of S."))

(defmethod area ((s circle))
  (* +pi+ (radius s) (radius s)))

(defun clamp (x)
  (if (> x *limit*)
      *limit*
      x))

(defmacro twice (expr)
  `(progn ,expr ,expr))

(defun main ()
  (let ((shapes (list (make-shape :name "a" :size 1)
                      (make-shape :name "b" :size 2))))
    (dolist (s shapes)
      (print (shape-size s)))))
""",
    )
    assert folds == [
        [2, 4],  # every multi-line list folds
        [8, 9],
        [13, 14],  # a block comment
        [16, 18],
        [20, 22],
        [21, 22],
        [24, 25],  # the grammar's `defun` node covers `defgeneric`
        [27, 28],
        [30, 33],
        [31, 33],
        [35, 36],
        [38, 42],
        [39, 42],
        [41, 42],
    ]
    assert symbols == [
        ["shapes", "module", 2, 4, 2, None],  # `defpackage`, named by its keyword
        ["*limit*", "variable", 8, 9, 8, None],  # `defvar`
        ["+pi+", "constant", 11, 11, 11, None],  # `defconstant`
        ["shape", "type", 16, 18, 16, None],  # `defstruct`
        ["circle", "class", 20, 22, 20, None],  # `defclass`
        ["area", "function", 24, 25, 24, None],
        ["area", "function", 27, 28, 27, None],  # `defmethod`
        ["clamp", "function", 30, 33, 30, None],
        ["twice", "function", 35, 36, 35, None],
        ["main", "function", 38, 42, 38, None],
    ]


def test_cpp_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "cpp",
        "cpp",
        """\
#include <vector>

namespace geom {
const int kLimit = 10;
enum class Kind { Round, Square };

struct Point {
    int x;
    int y;
};

class Shape {
public:
    static const int kSides = 4;
    Shape(int w, int h) : w_(w), h_(h) {}
    int area() const {
        if (w_ > 0) {
            return w_ * h_;
        } else {
            return 0;
        }
    }
private:
    int w_;
    int h_;
};

template <typename T>
T clamp(T v) {
    return v < kLimit ? v : kLimit;
}

}  // namespace geom

using Id = int;

int main() {
    std::vector<int> items = {
        1,
        2,
    };
    /* a block
       comment */
    return geom::clamp(items.size());
}
""",
    )
    assert folds == [
        [3, 32],  # a namespace body, down to the line before its closing brace
        [7, 9],
        [12, 25],
        [16, 21],
        [17, 18],  # an `if` body, down to the `} else {` line
        [19, 20],
        [29, 30],
        [37, 44],
        [38, 40],
        [42, 43],  # a block comment
    ]
    assert symbols == [
        ["geom", "module", 3, 33, 3, None],  # a namespace
        ["kLimit", "constant", 4, 4, 4, 0],
        ["Kind", "type", 5, 5, 5, 0],
        ["Point", "type", 7, 10, 7, 0],
        ["Shape", "class", 12, 26, 12, 0],
        ["kSides", "constant", 14, 14, 14, 4],  # a constant in a class
        ["Shape", "method", 15, 15, 15, 4],  # a constructor is a method
        ["area", "method", 16, 22, 16, 4],
        ["clamp", "function", 28, 31, 29, 0],  # a template is one unit with its function
        ["Id", "type", 35, 35, 35, None],
        ["main", "function", 37, 45, 37, None],
    ]


def test_css_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "css",
        "css",
        """\
@charset "utf-8";
@import url("base.css");

/* The page:
   its variables. */
:root {
  --gap: 8px;
  --accent: #36c;
}

body,
html {
  margin: 0;
  font-family: "Helvetica Neue", Arial,
    sans-serif;
}

.card > .title:hover {
  color: var(--accent);
  padding: calc(var(--gap) * 2);
}

@media (max-width: 600px) {
  .card {
    display: block;
  }

  #nav li a {
    color: red;
  }
}

@keyframes fade {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

@font-face {
  font-family: "Mono";
  src: url("mono.woff");
}
""",
    )
    assert folds == [
        [4, 5],  # a multi-line comment
        [6, 8],
        [11, 15],  # a rule set folds from its first selector
        [14, 15],  # a declaration over two lines
        [18, 20],
        [23, 30],  # an `@media` block
        [24, 25],  # a rule set inside it
        [28, 29],
        [33, 39],
        [34, 35],
        [37, 38],
        [42, 44],
    ]
    assert symbols == [
        [":root", "section", 6, 9, 6, None],
        ["body, html", "section", 11, 16, 11, None],  # named for its selectors
        [".card > .title:hover", "section", 18, 21, 18, None],
        [".card", "section", 24, 26, 24, None],
        ["#nav li a", "section", 28, 30, 28, None],  # inside `@media`, which is not a symbol
        ["fade", "section", 33, 40, 33, None],  # `@keyframes`
    ]


def test_diff_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "diff",
        "diff",
        """\
diff --git a/src/app.py b/src/app.py
index 3b18e51..a4f2c07 100644
--- a/src/app.py
+++ b/src/app.py
@@ -1,7 +1,8 @@
 import os
+import sys
 }
 def main():
-    print("hello")
+    print("hello, world")
     return 0
 }
@@ -20,6 +21,7 @@ def helper():
     x = 1
     y = 2
+    z = 3
     return x + y
 }
 # end
diff --git a/README.md b/README.md
index 1111111..2222222 100644
--- a/README.md
+++ b/README.md
@@ -1,3 +1,3 @@
 # Rig
-An editor.
+A Python-native editor.
 }
""",
    )
    assert folds == [
        [1, 20],  # a file's block, down to the line before the next file's
        [5, 13],  # a hunk
        [14, 20],
        [21, 29],
        [25, 29],
    ]
    assert symbols == [
        ["b/src/app.py", "section", 1, 21, 4, None],  # named by the +++ path, which is on line 4
        ["b/README.md", "section", 21, 30, 24, None],
    ]


def test_dockerfile_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "dockerfile",
        "dockerfile",
        r"""# syntax=docker/dockerfile:1
ARG PYTHON=3.13

FROM python:${PYTHON} AS build
WORKDIR /src
COPY pyproject.toml ./
RUN pip install --upgrade pip && \
    pip wheel --wheel-dir /wheels . && \
    echo done
COPY . .

FROM python:${PYTHON}-slim AS runtime
ENV APP_HOME=/app \
    APP_PORT=8080
WORKDIR $APP_HOME
COPY --from=build /wheels /wheels
RUN <<SCRIPT
set -e
pip install /wheels/*.whl
rm -rf /wheels
SCRIPT
HEALTHCHECK --interval=30s \
    CMD curl -f http://localhost:8080/ || exit 1
EXPOSE 8080
CMD ["python", "-m", "rig"]
""",
    )
    assert folds == [
        [7, 9],  # a RUN continued with backslashes
        [13, 14],
        [17, 21],  # a RUN with a here-document
        [22, 23],
    ]
    assert symbols == [
        ["build", "section", 4, 4, 4, None],  # a stage: only its FROM line (no node for more)
        ["runtime", "section", 12, 12, 12, None],  # no symbol for a stage without AS
    ]


def test_elisp_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "emacs-lisp",
        "elisp",
        """\
;;; shapes.el --- Shapes and their areas  -*- lexical-binding: t -*-

(require 'cl-lib)

(defgroup shapes nil
  "Shapes."
  :group 'tools)

(defvar shapes-limit 10
  "The largest size.")

(defconst shapes-pi 3.14)

(defcustom shapes-name "none"
  "The default name."
  :type 'string)

(cl-defstruct shape
  name
  (size 0))

(defun shapes-clamp (x)
  "Limit X to the limit."
  (if (> x shapes-limit)
      shapes-limit
    x))

(defmacro shapes-twice (expr)
  `(progn ,expr ,expr))

(cl-defun shapes-area (s)
  (cond
   ((eq (shape-name s) 'round)
    (* shapes-pi (shape-size s)))
   (t
    (* (shape-size s) (shape-size s)))))

(defun shapes-main ()
  (let ((shapes (list (make-shape :name "a" :size 1)
                      (make-shape :name "b" :size 2))))
    (dolist (s shapes)
      (message "%d" (shapes-area s)))))

(provide 'shapes)
""",
    )
    assert folds == [
        [5, 7],  # every multi-line list folds
        [9, 10],  # a `defvar` is a special form of the grammar
        [14, 16],
        [18, 20],
        [22, 26],
        [24, 26],
        [28, 29],
        [31, 36],
        [32, 36],
        [33, 34],
        [35, 36],
        [38, 42],
        [39, 42],
        [41, 42],
    ]
    assert symbols == [
        ["shapes", "variable", 5, 7, 5, None],  # `defgroup`
        ["shapes-limit", "variable", 9, 10, 9, None],  # `defvar`
        ["shapes-pi", "constant", 12, 12, 12, None],  # `defconst`
        ["shapes-name", "variable", 14, 16, 14, None],
        ["shape", "type", 18, 20, 18, None],  # `cl-defstruct`
        ["shapes-clamp", "function", 22, 26, 22, None],  # `defun`, the grammar's own node
        ["shapes-twice", "function", 28, 29, 28, None],
        ["shapes-area", "function", 31, 36, 31, None],  # `cl-defun`, found by its head symbol
        ["shapes-main", "function", 38, 42, 38, None],
    ]


def test_elixir_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "elixir",
        "elixir",
        """\
defmodule Shapes do
  defstruct [:name, :size]

  @type t :: %__MODULE__{name: atom()}

  defmodule Util do
    def clamp(x) do
      if x > 10 do
        10
      else
        x
      end
    end
  end

  def area(%{name: :round, size: s}) do
    3.14 * s * s
  end

  defmacro square(s), do: s * s

  defp describe(shape) do
    case shape do
      :round -> "round"
      _ -> "other"
    end
  end

  defprotocol Sized do
    def size(shape)
  end

  def all do
    shapes = [
      %{name: :round, size: 1},
      %{name: :square, size: 2}
    ]

    Enum.map(shapes, &describe/1)
  end
end
""",
    )
    assert folds == [
        [1, 40],  # a `do` block folds down to the line before its `end`
        [6, 13],
        [7, 12],
        [8, 9],  # an `if`, down to its `else`
        [10, 11],  # an `else` block
        [16, 17],
        [22, 26],
        [23, 25],
        [29, 30],
        [33, 39],
        [34, 36],
    ]
    assert symbols == [
        ["Shapes", "module", 1, 41, 1, None],
        ["t", "type", 4, 4, 4, 0],
        ["Util", "module", 6, 14, 6, 0],
        ["clamp", "function", 7, 13, 7, 2],
        ["area", "function", 16, 18, 16, 0],
        ["square", "function", 20, 20, 20, 0],
        ["describe", "function", 22, 27, 22, 0],
        ["Sized", "class", 29, 31, 29, 0],
        ["size", "method", 30, 30, 30, 7],
        ["all", "function", 33, 40, 33, 0],
    ]


def test_elixir_clauses_of_one_function_are_one_symbol() -> None:
    _, symbols = outline_of(
        "elixir",
        "elixir",
        "defmodule M do\n  def f(0), do: 0\n  def f(n), do: n\n\n  def g(x), do: x\nend\n",
    )
    assert symbols == [
        ["M", "module", 1, 6, 1, None],
        ["f", "function", 2, 3, 2, 0],  # two clauses that follow one another
        ["g", "function", 5, 5, 5, 0],
    ]


def test_elixir_a_block_folds_whatever_its_last_expression_is_called() -> None:
    folds, _ = outline_of(
        "elixir",
        "elixir",
        """\
defmodule Work do
  def run(job) do
    before_work(job)
    after_work()
  end

  def safe(job) do
    try do
      run(job)
      else_case(job)
    rescue
      error ->
        log(error)
    after
      rescue_all()
      cleanup()
    end
  end
end
""",
    )
    assert folds == [
        [1, 18],
        [2, 4],  # its last line is a call whose name starts as `after` does
        [7, 17],
        [8, 10],  # down to the first of the two parts, and not to the second
        [11, 13],
        [12, 13],
        [14, 16],
    ]


def test_erlang_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "erlang",
        "erlang",
        """\
-module(shapes).
-export([area/1, describe/1, main/0]).

-record(shape, {name, size}).

-type kind() :: round | square.

-define(LIMIT, 10).

%% The area of a shape.
area(#shape{name = round, size = S}) ->
    3.14 * S * S;
area(#shape{size = S}) ->
    S * S.

describe(Shape) ->
    case Shape#shape.name of
        round ->
            "round";
        _ ->
            "other"
    end.

clamp(X) when X > ?LIMIT ->
    ?LIMIT;
clamp(X) ->
    X.

main() ->
    Shapes = [
        #shape{name = round, size = 1},
        #shape{name = square, size = 2}
    ],
    F = fun(S) -> area(S) end,
    if
        length(Shapes) > 1 ->
            lists:map(F, Shapes);
        true ->
            []
    end.
""",
    )
    assert folds == [
        [11, 12],  # a clause is a `fun_decl` of its own
        [13, 14],
        [16, 22],
        [17, 21],  # a `case`: the `end` line stays on show
        [18, 19],
        [20, 21],
        [24, 25],
        [26, 27],
        [29, 40],
        [30, 32],
        [35, 39],  # an `if` expression
        [36, 37],
        [38, 39],
    ]
    assert symbols == [
        ["shape", "type", 4, 4, 4, None],
        ["kind", "type", 6, 6, 6, None],
        ["LIMIT", "constant", 8, 8, 8, None],
        ["area", "function", 11, 14, 11, None],  # two clauses, and one symbol
        ["describe", "function", 16, 22, 16, None],
        ["clamp", "function", 24, 27, 24, None],
        ["main", "function", 29, 40, 29, None],
    ]


def test_fish_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "fish",
        "fish",
        """\
# Helpers for a project.
set -gx PROJECT_ROOT $HOME/src/project
set -l names round square

function describe --description 'Print a shape'
    set -l shape $argv[1]
    if test -z "$shape"
        echo "no shape"
        return 1
    else if test "$shape" = round
        echo "round"
    else
        echo $shape
    end
end

function fish_greeting
    echo "hello"
end

for name in $names
    describe $name
end

while true
    break
end

switch $argv[1]
    case start
        echo "starting"
    case stop
        echo "stopping"
    case '*'
        echo "unknown"
end

begin
    set -l tmp (mktemp)
    echo $tmp
end
""",
    )
    assert folds == [
        [5, 14],  # the closing `end` stays on show
        [7, 9],  # an `if` folds down to its `else if`
        [10, 11],  # an `else if`, down to its `else`
        [12, 13],
        [17, 18],
        [21, 22],
        [25, 26],
        [29, 35],  # a `switch`
        [30, 31],  # a `case`
        [32, 33],
        [34, 35],
        [38, 40],  # a `begin` block
    ]
    assert symbols == [
        ["describe", "function", 5, 15, 5, None],  # a function has no braces: `end` closes it
        ["fish_greeting", "function", 17, 19, 17, None],
    ]


def test_go_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "go",
        "go",
        """\
package main

import (
	"fmt"
	"os"
)

const Limit = 10

// Shape has an area.
type Shape interface {
	Area() int
}

type Rect struct {
	W, H int
}

type ID int

func (r Rect) Area() int {
	if r.W > 0 {
		return r.W * r.H
	} else {
		return 0
	}
}

func clamp(x int) int {
	switch {
	case x > Limit:
		return Limit
	default:
		return x
	}
}

func main() {
	shapes := []Shape{
		Rect{W: 1, H: 2},
	}
	fmt.Println(len(shapes), os.Args)
}
""",
    )
    assert folds == [
        [3, 5],  # an import group
        [11, 12],  # an interface's methods
        [15, 16],
        [21, 26],
        [22, 23],  # an `if` block; the `else` block folds on its own
        [24, 25],
        [29, 35],
        [30, 34],
        [31, 32],
        [33, 34],
        [38, 42],
        [39, 40],
    ]
    assert symbols == [
        ["Limit", "constant", 8, 8, 8, None],
        ["Shape", "class", 11, 13, 11, None],  # an interface is a class
        ["Rect", "type", 15, 17, 15, None],  # a struct is a type
        ["ID", "type", 19, 19, 19, None],
        ["Area", "function", 21, 27, 21, None],  # a method: a function beside its type
        ["clamp", "function", 29, 36, 29, None],
        ["main", "function", 38, 43, 38, None],
    ]


def test_graphql_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "graphql",
        "graphql",
        """\
# Schema and queries for the shop.
directive @cached(ttl: Int = 60) on FIELD_DEFINITION

interface Node {
  id: ID!
}

type User implements Node {
  id: ID!
  name: String!
  orders(first: Int = 10, after: String): [Order!]!
}

enum Status {
  OPEN
  SHIPPED
}

input OrderFilter {
  status: Status
  minTotal: Float
}

type Order implements Node {
  id: ID!
  status: Status!
  total: Float
}

union Result = User | Order

scalar Date

extend type Query {
  me: User
}

query GetUser($id: ID!, $first: Int = 5) {
  user(id: $id) {
    ...UserFields
    orders(first: $first) {
      id
    }
  }
}

fragment UserFields on User {
  id
  name
}
""",
    )
    assert folds == [
        [4, 5],  # a type's fields: the closing brace stays on show
        [8, 11],
        [14, 16],
        [19, 21],
        [24, 27],
        [34, 35],
        [38, 44],  # a selection set, and the ones inside it
        [39, 43],
        [41, 42],
        [47, 49],
    ]
    assert symbols == [
        ["Node", "type", 4, 6, 4, None],
        ["User", "type", 8, 12, 8, None],
        ["Status", "type", 14, 17, 14, None],
        ["OrderFilter", "type", 19, 22, 19, None],
        ["Order", "type", 24, 28, 24, None],
        ["Result", "type", 30, 30, 30, None],  # a union on one line
        ["Date", "type", 32, 32, 32, None],
        ["Query", "type", 34, 36, 34, None],  # extend type
        ["GetUser", "function", 38, 45, 38, None],  # an operation is a function
        ["UserFields", "type", 47, 50, 47, None],  # a fragment is a type
    ]


def test_haskell_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "haskell",
        "haskell",
        """\
module Shapes where

import Data.List (sortBy)

-- | A shape.
data Shape
  = Circle Double
  | Square Double
  deriving (Show, Eq)

newtype Name = Name String

type Area = Double

class HasArea a where
  area :: a -> Double

instance HasArea Shape where
  area (Circle r) = pi * r * r
  area (Square s) = s * s

sign :: Int -> Int
sign 0 = 0
sign n =
  if n > 0
    then 1
    else -1

describe :: Shape -> String
describe s = case s of
  Circle _ -> "round"
  Square _ -> "square"

main :: IO ()
main = do
  let shapes =
        [ Circle 1
        , Square 2
        ]
  mapM_ (putStrLn . describe) shapes
""",
    )
    assert folds == [
        [6, 9],
        [15, 16],
        [18, 20],
        [24, 27],
        [25, 27],  # an `if`, with its `then` and `else`
        [30, 32],
        [35, 40],
        [36, 39],
        [37, 38],
    ]
    assert symbols == [
        ["Shape", "type", 6, 9, 6, None],
        ["Name", "type", 11, 11, 11, None],
        ["Area", "type", 13, 13, 13, None],
        ["HasArea", "class", 15, 16, 15, None],
        ["area", "method", 16, 16, 16, 3],
        ["Shape", "class", 18, 20, 18, None],
        ["area", "method", 19, 20, 19, 5],
        ["sign", "function", 23, 27, 23, None],  # three equations, and one symbol
        ["describe", "function", 30, 32, 30, None],
        ["main", "function", 35, 40, 35, None],
    ]


def test_html_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "html",
        "html",
        """\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Notes</title>
  <style>
    body {
      margin: 0;
    }
  </style>
</head>
<body>
  <!-- The page:
       a list and a form. -->
  <div id="main" class="wide">
    <h1>Notes</h1>
    <ul>
      <li>One</li>
      <li>Two</li>
    </ul>
    <form action="/save"
          method="post">
      <input type="text" name="q">
      <textarea name="body">
Some
text
      </textarea>
      <button type="submit">Save</button>
    </form>
  </div>
  <script>
    function go() {
      return 1;
    }
  </script>
</body>
</html>
""",
    )
    assert folds == [
        [2, 36],  # an element folds down to its last child: `</html>` stays on show
        [3, 10],
        [6, 10],  # but a `<style>` hides its end tag: the text ends on that line
        [12, 35],
        [13, 14],  # a comment
        [15, 29],
        [17, 19],
        [21, 28],  # a start tag over two lines
        [24, 26],
        [31, 35],
    ]
    assert symbols is None


def test_java_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "java",
        "java",
        """\
package geom;

import java.util.List;

/**
 * A shape.
 */
public class Shape {
    private static final int LIMIT = 10;
    private int width;

    public Shape(int w) {
        this.width = w;
    }

    public int area() {
        if (width > 0) {
            return width * LIMIT;
        } else {
            return 0;
        }
    }

    public static void main(String[] args) {
        List<Integer> items = List.of(
            1,
            2
        );
        System.out.println(items.size());
    }
}

interface Area {
    int area();
}

enum Kind {
    ROUND,
    SQUARE
}

record Point(int x, int y) {
}
""",
    )
    assert folds == [
        [5, 7],  # a block comment
        [8, 30],
        [12, 13],
        [16, 21],
        [17, 18],  # an `if` body, down to the `} else {` line
        [19, 20],
        [24, 29],
        [25, 27],
        [33, 34],
        [37, 39],
    ]
    assert symbols == [
        ["geom", "module", 1, 1, 1, None],  # a package
        ["Shape", "class", 8, 31, 8, None],
        ["LIMIT", "constant", 9, 9, 9, 1],  # a `static final` field
        ["Shape", "method", 12, 14, 12, 1],
        ["area", "method", 16, 22, 16, 1],
        ["main", "method", 24, 30, 24, 1],
        ["Area", "class", 33, 35, 33, None],  # an interface
        ["area", "method", 34, 34, 34, 6],
        ["Kind", "type", 37, 40, 37, None],
        ["Point", "type", 42, 43, 42, None],  # a record
    ]


def test_javascript_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "javascript",
        "javascript",
        """\
import { readFile } from "fs";

/* A point on a plane. */
class Point {
  static ORIGIN = new Point(0, 0);

  scale = (k) => {
    return new Point(this.x * k, this.y * k);
  };

  constructor(x, y) {
    this.x = x;
    this.y = y;
  }

  get length() {
    if (this.x === 0) {
      return Math.abs(this.y);
    } else {
      return Math.hypot(this.x, this.y);
    }
  }
}

const LIMIT = 10;

const double = (n) => {
  return n * 2;
};

function* ids() {
  yield 1;
}

async function load(path) {
  const config = {
    name: path,
    retries: [1, 2, 3],
  };
  return readFile(path, config);
}

export default Point;
""",
    )
    assert folds == [
        [4, 22],
        [7, 8],  # an arrow function in a class field
        [11, 13],
        [16, 21],
        [17, 18],  # an `if`, down to its `else`
        [19, 20],
        [27, 28],
        [31, 32],
        [35, 40],
        [36, 38],
    ]
    assert symbols == [
        ["Point", "class", 4, 23, 4, None],
        ["ORIGIN", "constant", 5, 5, 5, 0],  # a static field
        ["scale", "method", 7, 9, 7, 0],  # an arrow function in a class field
        ["constructor", "method", 11, 14, 11, 0],
        ["length", "method", 16, 22, 16, 0],
        ["LIMIT", "constant", 25, 25, 25, None],
        ["double", "function", 27, 29, 27, None],  # an arrow function in a `const`
        ["ids", "function", 31, 33, 31, None],
        ["load", "function", 35, 41, 35, None],
    ]


def test_json_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "json",
        "json",
        """\
{
  "name": "rig",
  "version": "1.2.0",
  "private": true,
  "scripts": {
    "build": "tsc",
    "test": "node --test"
  },
  "files": [
    "dist",
    "README.md"
  ],
  "dependencies": {
    "left-pad": "^1.3.0",
    "lodash": {
      "version": "4.17.21",
      "tags": ["a", "b"]
    }
  },
  "matrix": [
    {
      "os": "linux",
      "node": [18, 20]
    },
    {
      "os": "mac",
      "node": []
    }
  ],
  "empty": {},
  "note": null
}
""",
    )
    assert folds == [
        [5, 7],  # an object: the root object, the whole file, has no fold
        [9, 11],  # an array
        [13, 18],
        [15, 17],
        [20, 28],
        [21, 23],  # an object that is an element of an array
        [25, 27],
    ]
    assert symbols == [
        ["scripts", "section", 5, 8, 5, None],
        ["files", "section", 9, 12, 9, None],
        ["dependencies", "section", 13, 19, 13, None],  # a key whose value is an object
        ["lodash", "section", 15, 18, 15, 2],  # a section inside a section
        ["tags", "section", 17, 17, 17, 3],
        ["matrix", "section", 20, 29, 20, None],
        ["node", "section", 23, 23, 23, 5],  # a section on one line
        ["node", "section", 27, 27, 27, 5],
        ["empty", "section", 30, 30, 30, None],  # `{}` is an object too
    ]


def test_julia_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "julia",
        "julia",
        """\
module Geometry

const LIMIT = 10

abstract type Figure end

struct Shape <: Figure
    w::Int
    h::Int
end

function area(s::Shape)
    if s.w > 0
        return s.w * s.h
    elseif s.h > 0
        return 0
    else
        return -1
    end
end

clamp(x) = min(x, LIMIT)

macro twice(ex)
    return :($ex; $ex)
end

function describe(names)
    items = [
        "round",
        "square",
    ]
    for name in names
        println(name)
    end
    try
        println(join(items, ", "))
    catch e
        println(e)
    end
end

end
""",
    )
    assert folds == [
        [1, 42],  # a module; the closing `end` stays on show
        [7, 9],
        [12, 19],
        [13, 14],  # an `if` folds down to its `elseif`
        [15, 16],  # an `elseif`, down to its `else`
        [17, 18],
        [24, 25],
        [28, 40],
        [29, 31],  # an array over several lines
        [33, 34],
        [36, 37],  # a `try`, down to its `catch`
        [38, 39],
    ]
    assert symbols == [
        ["Geometry", "module", 1, 43, 1, None],
        ["LIMIT", "constant", 3, 3, 3, 0],  # a `const` in a module
        ["Figure", "type", 5, 5, 5, 0],  # an abstract type
        ["Shape", "type", 7, 10, 7, 0],  # a struct is a type; its name comes before `<:`
        ["area", "function", 12, 20, 12, 0],  # no classes in Julia: never a method
        ["clamp", "function", 22, 22, 22, 0],  # the short form of a function
        ["twice", "function", 24, 26, 24, 0],  # a macro
        ["describe", "function", 28, 41, 28, 0],
    ]


def test_kotlin_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "kotlin",
        "kotlin",
        """\
package geom

import kotlin.math.max

const val LIMIT = 10

enum class Kind {
    ROUND,
    SQUARE
}

interface Area {
    fun area(): Int
}

data class Point(val x: Int, val y: Int)

class Shape(val width: Int) : Area {
    val height = 2

    override fun area(): Int {
        if (width > 0) {
            return width * height
        } else {
            return 0
        }
    }

    companion object {
        fun unit(): Shape = Shape(1)
    }
}

object Registry {
    val items = mutableListOf(
        1,
        2,
    )
}

fun main() {
    println(max(1, 2))
}
""",
    )
    assert folds == [
        [7, 9],
        [12, 13],
        [18, 31],
        [21, 26],
        [22, 23],  # an `if` body, down to the `} else {` line
        [24, 25],
        [29, 30],  # a companion object body
        [34, 38],
        [35, 37],
        [41, 42],
    ]
    assert symbols == [
        ["geom", "module", 1, 1, 1, None],  # a package
        ["LIMIT", "constant", 5, 5, 5, None],  # a `const val`
        ["Kind", "type", 7, 10, 7, None],  # an enum class is a type
        ["Area", "class", 12, 14, 12, None],  # an interface
        ["area", "method", 13, 13, 13, 3],
        ["Point", "class", 16, 16, 16, None],  # a data class
        ["Shape", "class", 18, 32, 18, None],
        ["area", "method", 21, 27, 21, 6],
        ["unit", "method", 30, 30, 30, 6],  # a function in a companion object
        ["Registry", "class", 34, 39, 34, None],
        ["main", "function", 41, 43, 41, None],
    ]


def test_lua_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "lua",
        "lua",
        """\
local json = require("json")

local LIMIT = 10

local Shape = {}
Shape.__index = Shape

function Shape.new(w, h)
  local self = setmetatable({}, Shape)
  self.w = w
  self.h = h
  return self
end

function Shape:area()
  if self.w > 0 then
    return self.w * self.h
  elseif self.h > 0 then
    return 0
  else
    return -1
  end
end

local function describe(shape)
  local names = {
    "round",
    "square",
  }
  for _, name in ipairs(names) do
    print(name)
  end
  return table.concat(names, ", ")
end

local clamp = function(x)
  return math.min(x, LIMIT)
end

return Shape
""",
    )
    assert folds == [
        [8, 12],  # the closing `end` stays on show
        [15, 22],
        [16, 17],  # an `if` folds down to its `elseif`
        [18, 19],  # an `elseif`, down to its `else`
        [20, 21],
        [25, 33],
        [26, 28],  # a table over several lines
        [30, 31],
        [36, 37],
    ]
    assert symbols == [
        ["Shape.new", "function", 8, 13, 8, None],  # a function in a table is named with the table
        ["Shape:area", "function", 15, 23, 15, None],  # a method defined with a colon
        ["describe", "function", 25, 34, 25, None],
        ["clamp", "function", 36, 38, 36, None],  # a function value assigned to a local name
    ]


def test_make_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "makefile",
        "make",
        r"""# Build the project.
CC := gcc
CFLAGS := -O2 -Wall

SRCS := main.c util.c \
	parse.c \
	emit.c

define compile
	$(CC) $(CFLAGS) -c $(1) -o $(2)
	@echo built $(2)
endef

all: prog docs

prog: $(SRCS:.c=.o)
	$(CC) -o $@ $^

%.o: %.c
	$(call compile,$<,$@)

docs:
ifeq ($(DOCS),yes)
	doxygen
else
	@echo no docs
endif

clean:
	rm -f prog *.o

.PHONY: all clean docs
""",
    )
    assert folds == [
        [5, 7],  # a value continued with backslashes
        [9, 11],  # a define: the endef line stays on show
        [16, 17],
        [19, 20],
        [22, 27],  # a rule that ends in a conditional, down to its endif
        [23, 26],  # a conditional, down to the line before endif
        [25, 26],  # an else
        [29, 30],
    ]
    assert symbols == [
        ["compile", "function", 9, 14, 9, None],  # a define is a function
        ["all", "section", 14, 16, 14, None],
        ["prog", "section", 16, 19, 16, None],
        ["%.o", "section", 19, 22, 19, None],
        ["docs", "section", 22, 29, 22, None],
        ["clean", "section", 29, 32, 29, None],
        [".PHONY", "section", 32, 33, 32, None],  # every rule is a section, named by its targets
    ]


def test_objc_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "objc",
        "objc",
        """\
#import <Foundation/Foundation.h>

static const int LIMIT = 10;
typedef struct {
    int x;
    int y;
} Point;
enum Kind {
    KindRound,
    KindSquare,
};

@protocol Area <NSObject>
- (int)area;
@end

@interface Shape : NSObject
@property (nonatomic) int width;
- (instancetype)initWithWidth:(int)w;
@end

@implementation Shape
- (instancetype)initWithWidth:(int)w {
    self = [super init];
    if (self) {
        _width = w;
    } else {
        return nil;
    }
    return self;
}

+ (int)clamp:(int)v {
    return v < LIMIT ? v : LIMIT;
}

@end

int main(void) {
    NSArray *items = @[
        @"one",
        @"two",
    ];
    return (int)[items count];
}
""",
    )
    assert folds == [
        [4, 6],
        [8, 10],
        [13, 14],
        [17, 19],
        [22, 36],  # an implementation, down to the line before its `@end`
        [23, 30],
        [25, 26],  # an `if` body, down to the `} else {` line
        [27, 28],
        [33, 34],
        [39, 44],
        [40, 42],
    ]
    assert symbols == [
        ["LIMIT", "constant", 3, 3, 3, None],  # a `const` at the top level
        ["Point", "type", 4, 7, 7, None],  # named by its typedef
        ["Kind", "type", 8, 11, 8, None],
        ["Area", "class", 13, 15, 13, None],  # a protocol
        ["area", "method", 14, 14, 14, 3],  # a method declaration in a protocol
        ["Shape", "class", 17, 20, 17, None],
        ["width", "field", 18, 18, 18, 5],  # a property
        ["initWithWidth", "method", 19, 19, 19, 5],
        ["Shape", "class", 22, 37, 22, None],
        ["initWithWidth", "method", 23, 31, 23, 8],  # named for the first part of its selector
        ["clamp", "method", 33, 35, 33, 8],  # a class method
        ["main", "function", 39, 45, 39, None],
    ]


def test_ocaml_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "ocaml",
        "ocaml",
        """\
(* Shapes and their areas. *)
open Printf

type kind =
  | Round
  | Square

type shape = { name : string; size : float }

module Util = struct
  let limit = 10

  let clamp x =
    if x > limit then limit
    else x
end

module type Area = sig
  val area : shape -> float
end

class counter = object
  val mutable n = 0
  method incr = n <- n + 1
end

let area s =
  match s.name with
  | "round" -> 3.14 *. s.size *. s.size
  | _ -> s.size *. s.size

let rec fact n =
  if n <= 1 then 1
  else
    n * fact (n - 1)

let () =
  let shapes = [
    { name = "round"; size = 1.0 };
  ] in
  List.iter (fun s -> printf "%f" (area s)) shapes
""",
    )
    assert folds == [
        [4, 6],
        [10, 15],  # `struct` .. `end`: the `end` line stays on show
        [13, 15],
        [18, 19],
        [22, 24],
        [27, 30],
        [28, 30],
        [32, 35],
        [34, 35],  # an `else` clause folds by itself
        [37, 41],
        [38, 41],
    ]
    assert symbols == [
        ["kind", "type", 4, 6, 4, None],  # a variant type
        ["shape", "type", 8, 8, 8, None],
        ["Util", "module", 10, 16, 10, None],  # a module
        ["clamp", "function", 13, 15, 13, 2],
        ["Area", "module", 18, 20, 18, None],
        ["area", "function", 19, 19, 19, 4],  # a `val` of a signature
        ["counter", "class", 22, 25, 22, None],
        ["incr", "method", 24, 24, 24, 6],  # a method of a class
        ["area", "function", 27, 30, 27, None],
        ["fact", "function", 32, 35, 32, None],
    ]


def test_perl_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "perl",
        "perl",
        r"""use strict;
use warnings;

package Shape;

use constant SIDES => 4;

sub new {
    my ($class, $w, $h) = @_;
    my $self = { w => $w, h => $h };
    return bless $self, $class;
}

sub area {
    my ($self) = @_;
    if ($self->{w} > 0) {
        return $self->{w} * $self->{h};
    } elsif ($self->{h} > 0) {
        return 0;
    } else {
        return -1;
    }
}

package main;

sub describe {
    my @names = (
        "round",
        "square",
    );
    foreach my $name (@names) {
        print "$name";
    }
    return join(", ", @names);
}

print describe(), "\n";
""",
    )
    assert folds == [
        [8, 11],
        [14, 22],
        [16, 17],  # an `if` block, down to the `} elsif` line
        [18, 19],  # an `elsif` block
        [20, 21],  # an `else` block
        [27, 35],
        [28, 30],  # a multi-line list in parentheses
        [32, 33],
    ]
    assert symbols == [
        ["Shape", "module", 4, 4, 4, None],  # `package Foo;` has no block, so its range is its line
        ["new", "function", 8, 12, 8, None],  # a sub of a package is a function, not a method
        ["area", "function", 14, 23, 14, None],
        ["main", "module", 25, 25, 25, None],
        ["describe", "function", 27, 36, 27, None],
    ]


def test_php_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "php",
        "php",
        """\
<?php

namespace Geometry;

use InvalidArgumentException;

const LIMIT = 10;

interface Area
{
    public function area(): int;
}

class Shape implements Area
{
    const SIDES = 4;

    public function __construct(private int $w, private int $h)
    {
    }

    public function area(): int
    {
        if ($this->w > 0) {
            return $this->w * $this->h;
        } else {
            return 0;
        }
    }
}

function describe(Shape $shape): string
{
    $names = [
        "round",
        "square",
    ];
    return implode(", ", $names);
}
""",
    )
    assert folds == [
        [10, 11],  # an interface's body
        [15, 29],
        [23, 28],
        [24, 25],  # an `if` body: the braces stay on show
        [26, 27],
        [33, 38],
        [34, 36],
    ]
    assert symbols == [
        ["Geometry", "module", 3, 3, 3, None],  # a namespace without a body covers one line
        ["LIMIT", "constant", 7, 7, 7, None],  # a top-level `const`
        ["Area", "class", 9, 12, 9, None],
        ["area", "method", 11, 11, 11, 2],
        ["Shape", "class", 14, 30, 14, None],
        ["SIDES", "constant", 16, 16, 16, 4],  # a class constant
        ["__construct", "method", 18, 20, 18, 4],
        ["area", "method", 22, 29, 22, 4],
        ["describe", "function", 32, 39, 32, None],
    ]


def test_powershell_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "powershell",
        "powershell",
        """\
enum Kind {
    Round
    Square
}

class Shape {
    [int] $Width
    [int] $Height

    Shape([int] $w, [int] $h) {
        $this.Width = $w
        $this.Height = $h
    }

    [int] Area() {
        if ($this.Width -gt 0) {
            return $this.Width * $this.Height
        } elseif ($this.Height -gt 0) {
            return 0
        } else {
            return -1
        }
    }
}

function Get-Description {
    param(
        [string] $Name,
        [int] $Count = 1
    )
    $names = @(
        "round",
        "square"
    )
    foreach ($item in $names) {
        Write-Output $item
    }
    try {
        Write-Output $Name
    } catch {
        Write-Error $_
    }
}
""",
    )
    assert folds == [
        [1, 3],  # an enum
        [6, 23],  # a class body
        [10, 12],  # a constructor: the closing brace stays on show
        [15, 22],
        [16, 17],  # an `if` block, down to the `} elseif` line
        [18, 19],  # an `elseif` block
        [20, 21],  # an `else` block
        [26, 42],
        [27, 29],  # a `param` block
        [31, 33],  # an array over several lines
        [35, 36],
        [38, 39],  # a `try` block, down to the `} catch` line
        [40, 41],
    ]
    assert symbols == [
        ["Kind", "type", 1, 4, 1, None],
        ["Shape", "class", 6, 24, 6, None],
        ["Shape", "method", 10, 13, 10, 1],  # a constructor is a method named for its class
        ["Area", "method", 15, 23, 15, 1],
        ["Get-Description", "function", 26, 43, 26, None],  # a function: its name has a hyphen
    ]


def test_r_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "r",
        "r",
        """\
library(stats)

LIMIT <- 10

area <- function(w, h) {
  w * h
}

describe = function(shape) {
  if (shape$w > 0) {
    print("wide")
  } else if (shape$h > 0) {
    print("tall")
  } else {
    print("flat")
  }
  names <- c(
    "round",
    "square"
  )
  for (name in names) {
    print(name)
  }
  while (TRUE) {
    break
  }
  invisible(names)
}

make_shape <- function(
    w,
    h
) {
  list(w = w, h = h)
}

setClass("Shape", representation(w = "numeric"))

clamp <- function(x) min(x, LIMIT)
""",
    )
    assert folds == [
        [5, 6],
        [9, 27],
        [10, 11],  # an `if` folds down to its `else`: the `}` before it stays on show
        [12, 13],
        [14, 15],
        [17, 19],  # a call over several lines
        [21, 22],
        [24, 25],
        [30, 32],  # a parameter list
        [33, 34],  # a function body
    ]
    assert symbols == [
        ["area", "function", 5, 7, 5, None],  # the unit is the whole assignment
        ["describe", "function", 9, 28, 9, None],  # an assignment with `=` is a symbol too
        ["make_shape", "function", 30, 35, 30, None],
        ["clamp", "function", 39, 39, 39, None],  # a function with no braces
    ]


def test_ruby_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "ruby",
        "ruby",
        """\
require "json"

# A shape.
module Geometry
  LIMIT = 10

  class Shape
    attr_reader :w, :h

    def initialize(w, h)
      @w = w
      @h = h
    end

    def area
      if @w > 0
        @w * @h
      elsif @h > 0
        0
      else
        -1
      end
    end

    def self.unit
      new(1, 1)
    end
  end
end

def describe(shape)
  names = [
    "round",
    "square",
  ]
  begin
    puts names.join(", ")
  rescue StandardError => e
    puts e.message
  end
  shape.each do |item|
    puts item
  end
end
""",
    )
    assert folds == [
        [4, 28],
        [7, 27],
        [10, 12],
        [15, 22],
        [16, 17],  # an `if` folds down to its `elsif`
        [18, 19],  # an `elsif`, down to its `else`
        [20, 21],
        [25, 26],
        [31, 43],
        [32, 34],
        [36, 37],  # a `begin` folds down to its `rescue`
        [38, 39],
        [41, 42],  # a `do` block
    ]
    assert symbols == [
        ["Geometry", "module", 4, 29, 4, None],
        ["LIMIT", "constant", 5, 5, 5, 0],  # a constant assigned in a module
        ["Shape", "class", 7, 28, 7, 0],
        ["initialize", "method", 10, 13, 10, 2],
        ["area", "method", 15, 23, 15, 2],
        ["unit", "method", 25, 27, 25, 2],  # a `def self.` method
        ["describe", "function", 31, 44, 31, None],
    ]


def test_rust_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "rust",
        "rust",
        """\
use std::fmt;

/// A shape.
pub struct Shape {
    w: u32,
    h: u32,
}

enum Kind {
    Round,
    Square,
}

pub trait Area {
    fn area(&self) -> u32;
}

impl Area for Shape {
    fn area(&self) -> u32 {
        if self.w > 0 {
            self.w * self.h
        } else {
            0
        }
    }
}

mod util {
    pub const LIMIT: u32 = 10;

    pub fn clamp(x: u32) -> u32 {
        match x {
            0 => 1,
            _ => x.min(LIMIT),
        }
    }
}

fn main() {
    let shapes = vec![
        Shape { w: 1, h: 2 },
    ];
    println!("{}", shapes.len());
}
""",
    )
    assert folds == [
        [4, 6],  # a struct's fields: the closing brace's line stays on show
        [9, 11],
        [14, 15],
        [18, 25],
        [19, 24],
        [20, 21],  # an `if`, down to its `else`
        [22, 23],
        [28, 36],
        [31, 35],
        [32, 34],
        [39, 43],
        [40, 41],  # a macro's arguments over several lines
    ]
    assert symbols == [
        ["Shape", "type", 4, 7, 4, None],
        ["Kind", "type", 9, 12, 9, None],
        ["Area", "class", 14, 16, 14, None],
        ["area", "method", 15, 15, 15, 2],
        ["Shape", "class", 18, 26, 18, None],  # an `impl`, named for its type
        ["area", "method", 19, 25, 19, 4],
        ["util", "module", 28, 37, 28, None],
        ["LIMIT", "constant", 29, 29, 29, 6],
        ["clamp", "function", 31, 36, 31, 6],
        ["main", "function", 39, 44, 39, None],
    ]


def test_scala_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "scala",
        "scala",
        """\
package geom

import scala.collection.mutable

trait Area {
  def area: Int
}

sealed trait Kind
case object Round extends Kind
case class Point(x: Int, y: Int)

class Shape(val width: Int) extends Area {
  val Limit = 10
  var count = 0
  type Id = Int

  def area: Int = {
    if (width > 0) {
      width * Limit
    } else {
      0
    }
  }

  def label(n: Int): String = n match {
    case 0 => "zero"
    case _ => "many"
  }
}

object Registry {
  val items = List(
    1,
    2,
  )

  def main(args: Array[String]): Unit = {
    println(items.size)
  }
}

enum Color {
  case Red, Green
}
""",
    )
    assert folds == [
        [5, 6],
        [13, 29],
        [18, 23],
        [19, 20],  # an `if` body, down to the `} else {` line
        [21, 22],
        [26, 28],  # the cases of a `match`
        [32, 40],
        [33, 35],
        [38, 39],
        [43, 44],
    ]
    assert symbols == [
        ["geom", "module", 1, 1, 1, None],  # a package
        ["Area", "class", 5, 7, 5, None],  # a trait
        ["area", "method", 6, 6, 6, 1],
        ["Kind", "class", 9, 9, 9, None],
        ["Round", "class", 10, 10, 10, None],  # an object
        ["Point", "class", 11, 11, 11, None],
        ["Shape", "class", 13, 30, 13, None],
        ["Id", "type", 16, 16, 16, 6],  # a type alias
        ["area", "method", 18, 24, 18, 6],
        ["label", "method", 26, 29, 26, 6],
        ["Registry", "class", 32, 41, 32, None],
        ["items", "constant", 33, 36, 33, 10],  # a `val` in an object
        ["main", "method", 38, 40, 38, 10],
        ["Color", "type", 43, 45, 43, None],  # a Scala 3 enum
    ]


def test_scheme_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "scheme",
        "scheme",
        """\
;;; Shapes and their areas.
(define-library (shapes)
  (export area)
  (import (scheme base))
  (begin
    (define limit 10)))

#| A block
   comment. |#

(define pi 3.14)

(define-record-type shape
  (make-shape name size)
  shape?
  (name shape-name)
  (size shape-size))

(define (clamp x)
  (if (> x limit)
      limit
      x))

(define-syntax twice
  (syntax-rules ()
    ((_ expr) (begin expr expr))))

(define (area s)
  (cond
    ((eq? (shape-name s) 'round)
     (* pi (shape-size s) (shape-size s)))
    (else
     (* (shape-size s) (shape-size s)))))

(define (main)
  (let ((shapes (list (make-shape 'round 1)
                      (make-shape 'square 2))))
    (for-each (lambda (s) (display (area s))) shapes)))
""",
    )
    assert folds == [
        [2, 6],  # every multi-line list folds
        [5, 6],
        [8, 9],  # a block comment
        [13, 17],
        [19, 22],
        [20, 22],
        [24, 26],
        [25, 26],
        [28, 33],
        [29, 33],
        [30, 31],  # a `cond` clause
        [32, 33],
        [35, 38],
        [36, 38],
    ]
    assert symbols == [
        ["shapes", "module", 2, 6, 2, None],  # `define-library`
        ["pi", "variable", 11, 11, 11, None],  # `(define name value)`
        ["shape", "type", 13, 17, 13, None],  # `define-record-type`
        ["clamp", "function", 19, 22, 19, None],  # `(define (name args) ...)`
        ["twice", "function", 24, 26, 24, None],  # `define-syntax`
        ["area", "function", 28, 33, 28, None],
        ["main", "function", 35, 38, 35, None],
    ]


def test_scss_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "scss",
        "scss",
        """\
$gap: 8px;
$sizes: 4px, 8px,
  16px;

@mixin card($pad: $gap) {
  padding: $pad;
  @if $pad > 10px {
    margin: 0;
  } @else {
    margin: $pad;
  }
}

@function double($n) {
  @return $n * 2;
}

%base {
  color: black;
}

.card {
  @include card(4px);
  width: double(10px);

  &:hover {
    color: lighten(red, 10%);
  }

  .title {
    font-size: 12px;
  }
}

@each $s in $sizes {
  .pad-#{$s} {
    padding: $s;
  }
}

@media (min-width: 600px) {
  .card {
    float: left;
  }
}
""",
    )
    assert folds == [
        [2, 3],
        [5, 11],
        [7, 8],
        [9, 10],
        [14, 15],
        [18, 19],
        [22, 32],
        [26, 27],
        [30, 31],
        [35, 38],
        [36, 37],
        [41, 44],
        [42, 43],
    ]
    assert symbols == [
        ["card", "function", 5, 12, 5, None],
        ["double", "function", 14, 16, 14, None],
        ["%base", "section", 18, 20, 18, None],
        [".card", "section", 22, 33, 22, None],
        ["&:hover", "section", 26, 28, 26, 3],
        [".title", "section", 30, 32, 30, 3],
        [".pad-#{$s}", "section", 36, 38, 36, None],  # inside an `@each`: that is not a symbol
        [".card", "section", 42, 44, 42, None],
    ]


def test_sql_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "sql",
        "sql",
        """\
-- Schema for the shop.
CREATE TABLE customers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT UNIQUE
);

CREATE TABLE orders (
    id INTEGER PRIMARY KEY,
    customer_id INTEGER REFERENCES customers (id),
    total NUMERIC(10, 2) DEFAULT 0
);

CREATE VIEW big_orders AS
SELECT o.id, c.name, o.total
FROM orders o
JOIN customers c ON c.id = o.customer_id
WHERE o.total > 1000;

CREATE FUNCTION order_count(cid INTEGER) RETURNS INTEGER AS $$
    SELECT COUNT(*) FROM orders WHERE customer_id = cid;
$$ LANGUAGE sql;

INSERT INTO customers (id, name, email)
VALUES (1, 'Ada', 'ada@example.com'),
       (2, 'Grace', 'grace@example.com');

SELECT name,
       CASE WHEN total > 100 THEN 'big'
            ELSE 'small'
       END AS size
FROM big_orders;
""",
    )
    assert folds == [
        [2, 5],  # a column list: the line with the closing parenthesis stays on show
        [8, 11],
        [14, 18],  # a statement
        [20, 22],
        [24, 26],
        [28, 32],
        [29, 31],  # a CASE inside a SELECT
    ]
    assert symbols == [
        ["customers", "type", 2, 6, 2, None],  # a table is a type
        ["orders", "type", 8, 12, 8, None],
        ["big_orders", "type", 14, 18, 14, None],  # a view too
        ["order_count", "function", 20, 22, 20, None],
    ]


def test_swift_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "swift",
        "swift",
        """\
let limit = 10
enum Kind {
    case round
    case square
}

struct Point {
    var x: Int
    var y: Int
}

protocol Area {
    func area() -> Int
}

class Shape: Area {
    static let sides = 4
    var width: Int

    init(width: Int) {
        self.width = width
    }

    func area() -> Int {
        if width > 0 {
            return width * limit
        } else {
            return 0
        }
    }
}

extension Shape {
    func describe() -> String {
        return "shape"
    }
}

func main() {
    let items = [
        1,
        2,
    ]
    print(items.count)
}
""",
    )
    assert folds == [
        [2, 4],
        [7, 9],
        [12, 13],
        [16, 30],
        [20, 21],
        [24, 29],
        [25, 26],  # an `if` body, down to the `} else {` line
        [27, 28],  # an `else` branch, from the `else`
        [33, 36],
        [34, 35],
        [39, 44],
        [40, 42],
    ]
    assert symbols == [
        ["limit", "constant", 1, 1, 1, None],  # a top-level `let`
        ["Kind", "type", 2, 5, 2, None],  # an enum is a type
        ["Point", "type", 7, 10, 7, None],
        ["Area", "class", 12, 14, 12, None],  # a protocol
        ["area", "method", 13, 13, 13, 3],
        ["Shape", "class", 16, 31, 16, None],
        ["sides", "constant", 17, 17, 17, 5],  # a `static let` in a type
        ["init", "method", 20, 22, 20, 5],  # an initializer
        ["area", "method", 24, 30, 24, 5],
        ["Shape", "class", 33, 37, 33, None],  # an extension is a class
        ["describe", "method", 34, 36, 34, 9],
        ["main", "function", 39, 45, 39, None],
    ]


def test_toml_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "toml",
        "toml",
        """\
# Project settings.
title = "Rig"
version = "0.1.0"

[package]
name = "rig"
authors = [
  "Ada",
  "Grace",
]
license = "MIT"

[dependencies]
serde = { version = "1", features = ["derive"] }

[dependencies.tokio]
version = "1"
features = [
  "rt",
  "macros",
]

[[bin]]
name = "rig"
path = "src/main.rs"

[[bin]]
name = "rig-tool"
path = "src/tool.rs"

[profile.release]
opt-level = 3
lto = true
notes = '''
Built for speed.
Not for size.
'''
""",
    )
    assert folds == [
        [5, 12],  # a table, with the blank line after it
        [7, 9],
        [13, 15],
        [16, 22],
        [18, 20],
        [23, 26],
        [27, 30],
        [31, 37],
        [34, 37],  # a multi-line string: no node for its closing quotes
    ]
    assert symbols == [
        ["package", "section", 5, 13, 5, None],
        ["dependencies", "section", 13, 16, 13, None],
        ["dependencies.tokio", "section", 16, 23, 16, None],
        ["bin", "section", 23, 27, 23, None],  # an array of tables
        ["bin", "section", 27, 31, 27, None],  # an array of tables
        ["profile.release", "section", 31, 38, 31, None],  # a dotted header: the whole key
    ]


def test_tsx_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "tsx",
        "tsx",
        """\
import React from "react";

interface Props {
  title: string;
  items: string[];
}

type State = { count: number };

export const MAX = 3;

export function List({ title, items }: Props) {
  if (items.length === 0) {
    return <p>Nothing</p>;
  } else {
    return (
      <ul className="list">
        <li>{title}</li>
        {items.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ul>
    );
  }
}

export const Counter = ({ title }: Props) => {
  const [n, setN] = React.useState(0);
  return (
    <button
      onClick={() => setN(n + 1)}
      disabled={n >= MAX}
    >
      {title}
    </button>
  );
};

export class Box extends React.Component<Props, State> {
  state: State = { count: 0 };

  render() {
    return <div>{this.props.title}</div>;
  }
}
""",
    )
    assert folds == [
        [3, 5],
        [12, 24],
        [13, 14],
        [15, 23],
        [16, 22],  # a parenthesised `return`
        [17, 21],  # a JSX element: its closing tag stays on show
        [19, 21],
        [27, 36],
        [29, 35],
        [30, 34],  # an element with its attributes on several lines
        [39, 44],
        [42, 43],
    ]
    assert symbols == [
        ["Props", "class", 3, 6, 3, None],  # an interface
        ["State", "type", 8, 8, 8, None],
        ["MAX", "constant", 10, 10, 10, None],
        ["List", "function", 12, 25, 12, None],
        ["Counter", "function", 27, 37, 27, None],  # an arrow function kept in a `const`
        ["Box", "class", 39, 45, 39, None],
        ["render", "method", 42, 44, 42, 5],
    ]


def test_typescript_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "typescript",
        "typescript",
        """\
/** A point. */
export interface Point {
  area(): number;
}
type Id = string | number;
enum Color {
  Red,
  Green,
}
export const LIMIT = 10;

export class Shape {
  static readonly SIDES = 4;
  constructor(private name: string) {}

  area(w: number, h: number): number {
    if (w > 0) {
      return w * h;
    } else {
      return 0;
    }
  }

  scale = (k: number): number => {
    return k * 2;
  };
}

namespace Util {
  export function clamp(x: number): number {
    return Math.min(x, LIMIT);
  }
}

const run = function (items: string[]) {
  const opts = {
    a: 1,
    b: [1, 2],
  };
  return items.map((s) => s + opts.a);
};

function main(): void {
  console.log(run(["a"]));
}
""",
    )
    assert folds == [
        [2, 3],  # an interface body
        [6, 8],
        [12, 26],
        [16, 21],  # a method: its closing brace stays on show
        [17, 18],  # an `if` block: the `} else {` line stays on show
        [19, 20],
        [24, 25],
        [29, 32],
        [30, 31],
        [35, 40],
        [36, 38],
        [43, 44],
    ]
    assert symbols == [
        ["Point", "class", 2, 4, 2, None],
        ["area", "method", 3, 3, 3, 0],  # a signature in an interface
        ["Id", "type", 5, 5, 5, None],
        ["Color", "type", 6, 9, 6, None],
        ["LIMIT", "constant", 10, 10, 10, None],  # a top-level `const`, not a function
        ["Shape", "class", 12, 27, 12, None],
        ["SIDES", "constant", 13, 13, 13, 5],  # `static readonly`
        ["constructor", "method", 14, 14, 14, 5],
        ["area", "method", 16, 22, 16, 5],
        ["scale", "method", 24, 26, 24, 5],  # an arrow function in a class field
        ["Util", "module", 29, 33, 29, None],
        ["clamp", "function", 30, 32, 30, 10],  # in a namespace: not a method
        ["run", "function", 35, 41, 35, None],  # a function expression kept in a `const`
        ["main", "function", 43, 45, 43, None],
    ]


def test_xml_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "xml",
        "xml",
        """\
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE catalog SYSTEM "catalog.dtd">
<!-- A small catalog:
     books and a note. -->
<catalog xmlns="http://example.com/ns"
         version="2">
  <book id="b1" lang="en">
    <title>Trees</title>
    <author>
      <name>A. Writer</name>
    </author>
    <price currency="USD">12.50</price>
    <blurb><![CDATA[
      Some <b>text</b> that
      is not parsed.
    ]]></blurb>
  </book>
  <book id="b2" lang="fr">
    <title>Arbres</title>
    <empty/>
    <note>
      Text over
      several lines.
    </note>
  </book>
  <?render fast?>
</catalog>
""",
    )
    assert folds == [
        [3, 4],  # a comment
        [5, 26],  # the root: it ends at its last child, so `</catalog>` stays on show
        [7, 16],
        [9, 10],
        [13, 16],  # an element that holds only text hides its end tag too
        [18, 24],
        [21, 24],  # so does this one
    ]
    assert symbols is None


def test_yaml_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "yaml",
        "yaml",
        """\
# Settings for the service.
name: rig
version: "1.2"
debug: false

server:
  host: localhost
  ports:
    - 80
    - 443
  tls:
    enabled: true
    cert: /etc/cert.pem

jobs:
  - name: build
    steps:
      - run: make
      - run: make test
  - name: deploy
    needs: [build]
    env: { A: 1, B: 2 }

tags:
- a
- b

note: |
  A block of text
  over lines.

empty: {}
""",
    )
    assert folds == [
        [6, 13],  # a key folds with the block under it
        [8, 10],
        [11, 13],
        [15, 22],
        [16, 19],  # an item of a sequence
        [17, 19],
        [20, 22],
        [24, 26],
        [28, 30],  # a block scalar folds, but is not a symbol
    ]
    assert symbols == [
        ["server", "section", 6, 13, 6, None],
        ["ports", "section", 8, 10, 8, 0],  # a key whose value is a sequence
        ["tls", "section", 11, 13, 11, 0],
        ["jobs", "section", 15, 22, 15, None],
        ["steps", "section", 17, 19, 17, 3],
        ["needs", "section", 21, 21, 21, 3],  # a flow sequence
        ["env", "section", 22, 22, 22, 3],  # a flow mapping
        ["tags", "section", 24, 26, 24, None],  # a sequence that is not indented
        ["empty", "section", 32, 32, 32, None],
    ]


def test_zig_folds_and_symbols() -> None:
    folds, symbols = outline_of(
        "zig",
        "zig",
        """\
const std = @import("std");
pub const limit: u32 = 10;

pub const Kind = enum {
    round,
    square,
};

const Point = struct {
    x: u32,
    y: u32,

    pub fn area(self: Point) u32 {
        if (self.x > 0) {
            return self.x * self.y;
        } else {
            return 0;
        }
    }
};

const Result = union(enum) { ok: u32, err: u8 };

fn clamp(v: u32) u32 {
    return switch (v) {
        0 => 1,
        else => @min(v, limit),
    };
}

pub fn main() void {
    const items = [_]u32{
        1,
        2,
    };
    for (items) |item| {
        std.debug.print("{}", .{item});
    }
}

test "clamp" {
    _ = clamp(3);
}
""",
    )
    assert folds == [
        [4, 6],
        [9, 19],
        [13, 18],
        [14, 15],  # an `if` body, down to the `} else {` line
        [16, 17],
        [24, 28],
        [25, 27],  # the cases of a `switch`
        [31, 38],
        [32, 34],
        [36, 37],
        [41, 42],
    ]
    assert symbols == [
        ["limit", "constant", 2, 2, 2, None],  # a `const` with a type
        ["Kind", "type", 4, 7, 4, None],  # a type is a constant that holds an `enum`
        ["Point", "type", 9, 20, 9, None],
        ["area", "function", 13, 19, 13, 2],  # a function in a struct, which is a type here
        ["Result", "type", 22, 22, 22, None],  # a union
        ["clamp", "function", 24, 29, 24, None],
        ["main", "function", 31, 39, 31, None],
        ["clamp", "function", 41, 43, 41, None],  # a `test` is named by its string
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


CONVERSATION = """
import json
import rig.editor
from rig import modes
from rig.agent.markup import FACE_CODE_BLOCK
from rig.std.agent import LAYER, code_colours
from rig.text.buffer import Buffer

def faces(text, code):
    buffer = Buffer("conversation", text)
    buffer.options.tree_sitter = "always"
    buffer.set_mode(modes.lookup("markdown"))
    for line in code:  # the lines that the session says are an answer's code block
        at = buffer.line_start(line)
        buffer.layer(LAYER).add(at, at, line={"face": FACE_CODE_BLOCK})
    assert buffer.syntax.tree is not None and buffer.syntax.tree.ensure() is not None
    return [
        sorted({d[2] for d in code_colours(buffer, buffer.line_start(n), buffer.line_end(n))})
        for n in range(1, buffer.line_count)
    ]

answer = "# Words\\n\\nWith `c`.\\n\\n```python\\ndef f(): pass\\n```\\n\\n> quoted\\n"
# A tool's output that holds a fence that nothing closes.
output = "```sh\\nmake\\n\\nThe answer.\\n"
print(json.dumps({"answer": faces(answer, (5, 6, 7)), "output": faces(output, ())}))
"""


def test_a_conversation_is_coloured_by_the_grammar_in_its_code_blocks_alone() -> None:
    """Its answers' code is coloured as its language (doc/ACP.md 10.7), and
    nothing else is: a fence in a tool's output does not make all that
    follows it a string (ALG-225)."""
    needs("markdown", "markdown_inline", "python")
    done = subprocess.run(
        [sys.executable, "-c", CONVERSATION], text=True, capture_output=True,
        env={**os.environ, "PYTHON_GIL": "0"}, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-2000:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    answer = result["answer"]
    assert answer[0] == answer[2] == answer[8] == []  # the session's faces draw these
    assert {"keyword", "function"} <= set(answer[5])
    assert all(line == [] for line in result["output"])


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
