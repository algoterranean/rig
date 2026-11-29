"""What the language modes share: word lists from a line of words, and the
syntax tables that many languages have in common."""

from __future__ import annotations

from dataclasses import replace

from rig.modes import ProgMode
from rig.syntax.table import Syntax


def words(*lists: str) -> frozenset[str]:
    """The words of LISTS, which are separated by spaces."""
    return frozenset(word for words in lists for word in words.split())


# `// to the end of the line` and `/* between these */`: C and what came of it.
C_LIKE: Syntax = replace(ProgMode.syntax, line_comment="//", block_comment=("/*", "*/"))
# `# to the end of the line`: shells, and most languages for configuration.
HASH: Syntax = replace(ProgMode.syntax, line_comment="#")
# Lisps: `; to the end of the line`, names with nearly anything in them, and
# a quote that is not the start of a string.
LISP: Syntax = replace(
    ProgMode.syntax,
    line_comment=";",
    block_comment=("#|", "|#"),
    quotes=('"',),
    symbol_chars="-+*/<>=!?$%&~^.:",
    symbol_start=True,
    nested_comments=True,
    auto_pairs=(("(", ")"), ("[", "]"), ("{", "}"), ('"', '"')),
)
