"""Where the folds and the symbols of a buffer are (ENGINE 5.9), without a
parse tree: from indentation, brackets, the mode's definers, and a
document's headings.  What the queries of each grammar give is in
`test_tree_languages.py`."""

from __future__ import annotations

from langkit import buffer_in

from rig.modes import headings
from rig.syntax.outline import (
    Fold,
    bracket_folds,
    depth_of,
    heading_folds,
    indent_folds,
    merge,
    symbol_at,
    with_parents,
)
from rig.text.buffer import Buffer


def pairs(folds: list[Fold]) -> list[tuple[int, int]]:
    return [(fold.first, fold.last) for fold in folds]


def plain(mode: str, text: str) -> Buffer:
    """TEXT in MODE, read from the mode's table and not from a parse tree."""
    buffer = Buffer(f"sample-{mode}", text)
    buffer.options.tree_sitter = "never"
    from rig import modes

    found = modes.lookup(mode)
    assert found is not None
    buffer.set_mode(found)
    return buffer


# -- from lines alone ------------------------------------------------------------------------


def test_a_block_is_the_lines_indented_under_a_line() -> None:
    #          1  2  3  4  5     6  7
    indents = [0, 4, 4, 8, 4, None, 0]
    assert pairs(indent_folds(indents)) == [(1, 5), (3, 4)]


def test_blank_lines_inside_a_block_are_part_of_it_and_those_after_it_are_not() -> None:
    #          1  2     3  4     5  6
    indents = [0, 4, None, 4, None, 0]
    assert pairs(indent_folds(indents)) == [(1, 4)]


def test_a_block_that_runs_to_the_end_of_the_text_is_closed_there() -> None:
    assert pairs(indent_folds([0, 2, 4, None])) == [(1, 3), (2, 3)]


def test_lines_that_are_not_indented_fold_nothing() -> None:
    assert indent_folds([0, 0, None, 0]) == []
    assert indent_folds([]) == []


def test_a_bracket_folds_from_its_line_to_the_line_before_the_one_it_closes_on() -> None:
    lines = [
        ("x = [", [(4, "[")]),
        ("1,", []),
        ("]", [(0, "]")]),
    ]
    assert pairs(bracket_folds(lines, [("[", "]")])) == [(1, 2)]


def test_a_closing_bracket_with_text_before_it_is_hidden_with_its_line() -> None:
    lines = [
        ("f(a,", [(1, "(")]),
        ("  b)", [(3, ")")]),
    ]
    assert pairs(bracket_folds(lines, [("(", ")")])) == [(1, 2)]


def test_a_bracket_closed_on_its_own_line_folds_nothing() -> None:
    lines = [("f(a) + g[b]", [(1, "("), (3, ")"), (8, "["), (10, "]")])]
    assert bracket_folds(lines, [("(", ")"), ("[", "]")]) == []


def test_a_closing_bracket_that_matches_nothing_is_passed_over() -> None:
    lines = [("}", [(0, "}")]), ("{", [(0, "{")]), ("a", []), ("}", [(0, "}")])]
    assert pairs(bracket_folds(lines, [("{", "}")])) == [(2, 3)]


def test_ranges_that_start_on_one_line_are_one_range_the_longest() -> None:
    assert merge([Fold(3, 5), Fold(1, 2), Fold(3, 9), Fold(4, 4)]) == [Fold(1, 2), Fold(3, 9)]


def test_a_heading_folds_down_to_the_next_of_its_level_or_higher() -> None:
    found = [(1, 1, "A"), (3, 2, "B"), (6, 2, "C"), (8, 1, "D")]
    #        1      2      3      4     5     6      7     8      9
    blank = [False, False, False, False, True, False, True, False, False]
    assert pairs(heading_folds(found, 9, blank)) == [(1, 6), (3, 4), (8, 9)]


def test_a_symbol_has_the_nearest_symbol_that_holds_it_as_its_parent() -> None:
    symbols = with_parents(
        [
            ("g", "function", 60, 70, 64),
            ("A", "class", 0, 50, 6),
            ("f", "function", 10, 30, 14),
            ("inner", "function", 15, 25, 19),
        ]
    )
    assert [(s.name, s.kind, s.parent) for s in symbols] == [
        ("A", "class", None),
        ("f", "method", 0),
        ("inner", "function", 1),
        ("g", "function", None),
    ]
    assert [depth_of(symbols, i) for i in range(4)] == [0, 1, 2, 0]
    assert symbol_at(symbols, 20) == 2  # the innermost
    assert symbol_at(symbols, 40) == 0
    assert symbol_at(symbols, 55) == -1  # between two
    assert symbol_at(symbols, 70) == 3


# -- from a buffer with no parse tree ----------------------------------------------------------

PYTHON = '''\
import os


class Shape:
    """A shape.

class Fake:
    """

    def area(self):
        if self.w:
            return self.w * self.h

        return 0

    async def draw(self): ...


def main():
    shapes = [
        Shape(),
    ]
    return shapes
'''


def test_python_without_a_tree_folds_by_indentation_and_brackets() -> None:
    buffer = plain("python", PYTHON)
    assert buffer.syntax.tree is None
    # The lines of the docstring are not indented under anything, and the
    # class is not ended by the one that is at the left edge.
    assert pairs(buffer.syntax.folds()) == [(4, 16), (10, 14), (11, 12), (19, 23), (20, 21)]


def test_python_without_a_tree_lists_what_def_and_class_name() -> None:
    buffer = plain("python", PYTHON)
    found = [
        (s.name, s.kind, buffer.line_of(s.start), buffer.line_of(s.end), s.parent)
        for s in buffer.syntax.symbols()
    ]
    assert found == [
        ("Shape", "class", 4, 16, None),
        ("area", "method", 10, 14, 0),
        ("draw", "method", 16, 16, 0),  # after a keyword, and with nothing under it
        ("main", "function", 19, 23, None),
    ]
    # A jump goes to the name, not to the start of the line.
    area = buffer.syntax.symbols()[1]
    assert buffer.text[area.at : area.at + 4] == "area"


C = """\
#include <stdio.h>

struct point {
    int x;
};

int main(void)
{
    /* a brace in a comment: { */
    if (x) {
        return "}";
    }
    return 0;
}
"""


def test_c_without_a_tree_folds_at_braces_that_are_not_in_strings_or_comments() -> None:
    buffer = plain("c", C)
    # `int main(void)` has nothing indented under it: the brace on the next
    # line is what opens the block.
    assert pairs(buffer.syntax.folds()) == [(3, 4), (8, 13), (10, 11)]
    assert [(s.name, s.kind) for s in buffer.syntax.symbols()] == [("point", "type")]


def test_folds_and_symbols_are_worked_out_again_after_an_edit() -> None:
    buffer = plain("python", "def f():\n    pass\n")
    assert pairs(buffer.syntax.folds()) == [(1, 2)]
    assert [s.name for s in buffer.syntax.symbols()] == ["f"]
    buffer.insert(0, "def g():\n    pass\n\n")
    assert pairs(buffer.syntax.folds()) == [(1, 2), (4, 5)]
    assert [s.name for s in buffer.syntax.symbols()] == ["g", "f"]


def test_a_mode_with_no_definers_has_no_symbols() -> None:
    buffer = buffer_in("fundamental", "one\n  two\nthree\n")
    assert pairs(buffer.syntax.folds()) == [(1, 2)]
    assert buffer.syntax.symbols() == []


# -- headings ------------------------------------------------------------------------------

MARKDOWN = """\
---
title: x
---
# Title

Text.

## First

```sh
# not a heading
```

Second
------

text
- item
---

### Deep ###

# Last
"""


def test_markdown_headings() -> None:
    assert headings.markdown(MARKDOWN.split("\n")) == [
        (4, 1, "Title"),
        (8, 2, "First"),
        (14, 2, "Second"),
        (21, 3, "Deep"),
        (23, 1, "Last"),
    ]


def test_a_markdown_buffer_folds_at_its_headings_and_lists_them() -> None:
    buffer = plain("markdown", MARKDOWN)
    assert pairs(buffer.syntax.folds()) == [(4, 21), (8, 12), (14, 21)]
    found = [(s.name, s.kind, s.parent) for s in buffer.syntax.symbols()]
    assert found == [
        ("Title", "heading", None),
        ("First", "heading", 0),
        ("Second", "heading", 0),
        ("Deep", "heading", 2),
        ("Last", "heading", None),
    ]


def test_org_headings() -> None:
    text = "* One\ntext\n** TODO Two\n#+begin_src c\n* not one\n#+end_src\n*bold* text\n* Three"
    assert headings.org(text.split("\n")) == [(1, 1, "One"), (3, 2, "TODO Two"), (8, 1, "Three")]


def test_rst_headings_take_their_levels_from_the_order_of_their_marks() -> None:
    text = (
        "=====\nTitle\n=====\n\nIntro\n-----\n\ntext\n\nPart\n~~~~\n\n"
        "More\n-----\n\nnot a heading\n--\n"
    )
    assert headings.rst(text.split("\n")) == [
        (1, 1, "Title"),
        (5, 2, "Intro"),
        (10, 3, "Part"),
        (13, 2, "More"),
    ]


def test_latex_headings() -> None:
    text = (
        "\\chapter{One}\n% \\section{no}\n\\section*{Two {\\em x}} text\n"
        "\\subsection[short]{Three}\n50\\% \\paragraph{Four}\n"
    )
    assert headings.latex(text.split("\n")) == [
        (1, 2, "One"),
        (3, 3, "Two {\\em x}"),
        (4, 4, "Three"),
        (5, 6, "Four"),
    ]
