"""The syntax table: a small declarative description every mode has."""

from __future__ import annotations

from dataclasses import dataclass

from rig.stability import provisional


@provisional("0.1")
@dataclass(frozen=True)
class Syntax:
    word_chars: str = "_"  # word characters besides Unicode letters and digits
    symbol_chars: str = ""  # further characters allowed in an identifier, e.g. "-"
    # Whether a name may begin with a symbol character, or be nothing else:
    # a Lisp's `+` and `*global*`.
    symbol_start: bool = False
    brackets: tuple[tuple[str, str], ...] = (("(", ")"), ("[", "]"), ("{", "}"))
    quotes: tuple[str, ...] = ('"', "'")  # string delimiters, longest first
    escape: str | None = "\\"
    # Quotes whose strings have no escape character: a shell's single quote,
    # Go's backtick.  A backslash before their closing quote is a backslash.
    raw_quotes: tuple[str, ...] = ()
    line_comment: str | None = None  # e.g. "#"
    # Further openers of a comment that runs to the end of its line, for a
    # language with more than one (PHP has "//" and "#").  `line_comment` is
    # the one a command that comments lines out writes.
    more_line_comments: tuple[str, ...] = ()
    block_comment: tuple[str, str] | None = None  # e.g. ("/*", "*/")
    # Whether a block comment may have another inside it, and ends when
    # each that was opened has been closed: OCaml's `(* a (* b *) c *)`.
    nested_comments: bool = False
    # A regular expression for what, before a block comment's opener on its
    # line, makes it not one: HTML's `<!--` inside the quotes of an attribute.
    comment_guard: str | None = None
    # Whether a line comment's opener is one only at the start of a line or
    # after a space: a shell's `#` is not a comment in `$#` or `a#b`.
    spaced_comments: bool = False
    # Whether the escape character before a quote or a comment's opener, in
    # code, makes it an ordinary character: LaTeX's `50\%`, a shell's `\"`.
    escape_in_code: bool = False
    # One-character quotes whose strings may run past the end of a line (the
    # backtick of a JavaScript template).  Longer delimiters always may.
    multiline_quotes: tuple[str, ...] = ()
    comment_padding: str = " "
    auto_pairs: tuple[tuple[str, str], ...] | None = None  # default: brackets and quotes
    # What a line begins with that ends everything left open above it: a
    # string or a comment does not run past such a line.  The marker line of
    # a notebook's cell is one (doc/NOTEBOOKS.md section 6), so that one cell
    # cannot change what the scanner makes of the next.
    barrier: str | None = None

    @provisional("0.1")
    def is_word(self, ch: str) -> bool:
        """True if the code point CH is part of a word."""
        return ch.isalnum() or ch in self.word_chars

    @provisional("0.1")
    def is_symbol(self, ch: str) -> bool:
        """True if CH can be part of an identifier."""
        return ch.isalnum() or ch in self.word_chars or ch in self.symbol_chars

    @property
    def line_comments(self) -> tuple[str, ...]:
        """Every opener of a comment that runs to the end of its line."""
        first = (self.line_comment,) if self.line_comment else ()
        return (*first, *self.more_line_comments)

    @property
    def pairs(self) -> tuple[tuple[str, str], ...]:
        """The pairs to close automatically."""
        if self.auto_pairs is not None:
            return self.auto_pairs
        return (*self.brackets, *((q, q) for q in self.quotes))


DEFAULT = Syntax()
