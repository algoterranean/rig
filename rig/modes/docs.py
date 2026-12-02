"""Modes for writing: Markdown, reStructuredText, LaTeX, Org."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from rig import markdown
from rig.keymap import Keymap
from rig.modes import MarkupMode, headings
from rig.text.buffer import Buffer

_BULLET = (r"^\s*(?:[-*+]|\d+[.)])(?=\s)", "constant")  # the mark of an item in a list


class MarkdownMode(MarkupMode):
    """Major mode for Markdown."""

    name = "markdown"
    grammar = "markdown"  # with another for what is in a paragraph, and each fence's own
    label = "Markdown"
    patterns = ["*.md", "*.markdown", "*.mdown", "*.mkd", "*.mdx", "*.Rmd", "*.qmd"]
    # A fence opens text that is shown as it is, over as many lines as it takes.
    syntax = replace(
        MarkupMode.syntax, quotes=("```", "~~~"), block_comment=("<!--", "-->"),
        escape_in_code=True,
        brackets=(("(", ")"), ("[", "]"), ("{", "}")),
    )  # fmt: skip
    rules = (
        (r"^#{1,6}\s.*", "keyword"),  # a heading
        (r"^(?:=+|-+)\s*$", "keyword"),  # the line under a heading, or a rule across the page
        (r"^\s*>.*", "comment"),  # a quotation
        (r"``[^\n]+?``|`[^`\n]+`", "string"),  # code in a line
        (r"!?(\[[^\]\n]*\])(\([^)\n]*\)|\[[^\]\n]*\])", {1: "function", 2: "string"}),  # a link
        (r"^\s*\[[^\]\n]+\]:\s*\S+", "string"),  # where a link's name leads
        (r"<https?://[^>\s]+>|https?://[^\s)>\]]+", "string"),
        # (A mark with a backslash before it is the character, not the mark.)
        (r"(?<!\\)(\*\*|__)(?=\S)[^\n]+?(?<=[^\s\\])\1", "bold"),
        (r"(?<![\w*\\])\*(?=[^\s*])[^*\n]+?(?<=[^\s*\\])\*(?![\w*])", "italic"),
        (r"(?<![\w_\\])_(?=[^\s_])[^_\n]+?(?<=[^\s_\\])_(?![\w_])", "italic"),
        (r"^\s*(?:[-*_]\s*){3,}$", "comment"),  # a rule across the page
        (r"^\s*(?:[-*+]|\d+[.)])\s+\[[ xX]\]", "constant"),  # a task
        _BULLET,
        (r"^\s*\|?[\s:|-]*-{3,}[\s:|-]*$", "comment"),  # the line under a table's heading
    )
    keymap = Keymap("markdown")

    def preview(self, text: str) -> list[dict[str, Any]] | None:
        return markdown.parse(text)

    def headings(self, buffer: Buffer) -> list[tuple[int, int, str]]:
        return headings.markdown(buffer.text.split("\n"))


# The document that the text describes, in place of the text (doc/PREVIEW.md).
assert MarkdownMode.keymap is not None
MarkdownMode.keymap.bind("C-c C-c", "preview.toggle")
MarkdownMode.keymap.bind("<double-mouse-1>", "preview.show_at_click")


class RstMode(MarkupMode):
    """Major mode for reStructuredText."""

    name = "rst"
    grammar = "rst"
    label = "reStructuredText"
    patterns = ["*.rst", "*.rest"]
    syntax = replace(MarkupMode.syntax, quotes=())
    rules = (
        (r"^([=\-~^\"'`#*+:.])\1{2,}\s*$", "keyword"),  # the line over or under a heading
        (r"^\s*\.\.\s+[\w-]+::.*", "decorator"),  # a directive
        (r"^\s*\.\.\s+(?:_[^:\n]+:|\[[^\]\n]+\]).*", "function"),  # where a link leads; a footnote
        (r"^\s*\.\.(?:\s.*)?$", "comment"),
        (r"``[^\n]+?``", "string"),  # text shown as it is
        (r":[\w.-]+:`[^`\n]+`", "function"),  # a role: :ref:`there`
        (r"`[^`\n]+`_{0,2}", "function"),  # a link, or text given a meaning
        (r"^\s*:[\w -]+:(?=\s|$)", "type"),  # a field
        (r"\*\*(?=\S)[^\n]+?(?<=\S)\*\*", "bold"),
        (r"(?<![\w*])\*(?=[^\s*])[^*\n]+?(?<=[^\s*])\*(?![\w*])", "italic"),
        (r"::\s*$", "keyword"),  # what is below is shown as it is
        _BULLET,
    )

    def headings(self, buffer: Buffer) -> list[tuple[int, int, str]]:
        return headings.rst(buffer.text.split("\n"))


class LatexMode(MarkupMode):
    """Major mode for LaTeX and TeX."""

    name = "latex"
    grammar = "latex"
    label = "LaTeX"
    patterns = ["*.tex", "*.ltx", "*.sty", "*.cls", "*.dtx", "*.ins", "*.tikz"]
    syntax = replace(
        MarkupMode.syntax, quotes=(), line_comment="%", escape="\\", escape_in_code=True
    )
    rules = (
        (r"\\(?:begin|end)\s*\{([^}\n]*)\}", {1: "type"}),  # the name of an environment
        (
            r"(\\(?:(?:sub)*section|chapter|part|paragraph|title)\*?)\s*\{([^}\n]*)\}",
            {1: "keyword", 2: "function"},
        ),
        (r"\$\$[^$\n]*\$\$|(?<!\\)\$[^$\n]+\$", "string"),  # mathematics in a line
        (r"\\[A-Za-z@]+\*?", "keyword"),  # a command
        (r"\\[^A-Za-z\s]", "constant"),  # a character with a backslash before it
        (r"^\s*@[A-Za-z]+(?=\s*\{)", "keyword"),  # an entry of a bibliography
        (r"#\d", "constant"),  # an argument of a macro
    )

    def headings(self, buffer: Buffer) -> list[tuple[int, int, str]]:
        return headings.latex(buffer.text.split("\n"))


class BibtexMode(LatexMode):
    """Major mode for BibTeX's bibliographies and styles, which have TeX's
    words and not LaTeX's grammar."""

    name = "bibtex"
    grammar = None  # LaTeX's grammar does not read these
    label = "BibTeX"
    patterns = ["*.bib", "*.bst"]


class OrgMode(MarkupMode):
    """Major mode for Org files."""

    name = "org"
    label = "Org"
    patterns = ["*.org", "*.org_archive"]
    syntax = replace(MarkupMode.syntax, quotes=())
    rules = (
        (
            r"^(\*+)\s+(?:(TODO|NEXT|WAITING)|(DONE|CANCELLED|CANCELED))\b",
            {1: "keyword", 2: "warning", 3: "added"},
        ),
        (r"^\*+\s.*", "keyword"),  # a heading
        (r"^\s*#\+[A-Za-z_]+:?.*", "decorator"),  # #+TITLE:, #+BEGIN_SRC
        (r"^\s*#(?:\s.*)?$", "comment"),
        (r"^\s*:[A-Za-z_]+:(?=\s|$)", "type"),  # a drawer, or a property
        (r"\[\[[^\]\n]+\](?:\[[^\]\n]*\])?\]", "function"),  # a link
        (r"[<\[]\d{4}-\d\d-\d\d[^>\]\n]*[>\]]", "number"),  # a date
        (r"(?<![\w=~])[=~](?=\S)[^\n]+?(?<=\S)[=~](?![\w=~])", "string"),  # text shown as it is
        (r"(?<![\w*])\*(?=[^\s*])[^*\n]+?(?<=[^\s*])\*(?![\w*])", "bold"),
        (r"^\s*(?:[-+]|\d+[.)])\s+\[[ xX-]\]", "constant"),  # a task
        (r"^\s*(?:[-+]|\d+[.)])(?=\s)", "constant"),  # an item of a list
        (r"(?<=\s):[\w@:]+:\s*$", "type"),  # tags at the end of a heading
    )

    def headings(self, buffer: Buffer) -> list[tuple[int, int, str]]:
        return headings.org(buffer.text.split("\n"))
