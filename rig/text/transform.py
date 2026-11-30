"""Text in, text out: the pure parts of the small text commands (ENGINE 7.8).

Nothing here has a buffer.  The commands in `rig/std/lines.py` and
`rig/std/editing.py` find the text, call these, and put the result back.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal

from rig.text.graphemes import text_width

_NUMBER = re.compile(r"(?:(?<![\w.])-)?\d+(?:\.\d+)?")
_TRAILING = re.compile(r"[ \t]+$", re.MULTILINE)
_BREAK = re.compile(r"[ \t\n]+")


# -- joining ---------------------------------------------------------------------


def join_gap(left: str, right: str, brackets: Iterable[tuple[str, str]] = ()) -> str:
    """What goes between LEFT and RIGHT when two lines are joined.  LEFT has
    no whitespace at its end and RIGHT has none at its start.  It is one
    space, or nothing when either is empty, after an opening bracket, or
    before a closing one."""
    if not left or not right:
        return ""
    pairs = list(brackets)
    if any(left.endswith(opener) for opener, _ in pairs):
        return ""
    if any(right.startswith(closer) for _, closer in pairs):
        return ""
    return " "


# -- case ------------------------------------------------------------------------


def capitalize_words(text: str, is_word: Callable[[str], bool] = str.isalnum) -> str:
    """TEXT with the first letter of each word in upper case and the rest of
    the word in lower case.  IS_WORD says which code points are part of a word."""
    out: list[str] = []
    start = 0
    size = len(text)
    while start < size:
        end = start
        inside = is_word(text[start])
        while end < size and is_word(text[end]) == inside:
            end += 1
        run = text[start:end]
        out.append(run.capitalize() if inside else run)
        start = end
    return "".join(out)


# -- sorting ---------------------------------------------------------------------


def first_number(line: str) -> Decimal | None:
    """The first number written in LINE, or None.  A minus sign that follows
    a letter or a digit is a hyphen, not a sign.  The number is exact: a
    float cannot tell one whole number above 2**53 from the next, and
    identifiers of 64 bits are that large."""
    found = _NUMBER.search(line)
    return Decimal(found.group()) if found else None


def sort_lines(
    lines: Sequence[str],
    *,
    reverse: bool = False,
    ignore_case: bool = False,
    numeric: bool = False,
    unique: bool = False,
) -> list[str]:
    """LINES in order.  Lines that compare equal keep the order they had.

    With NUMERIC the lines are compared by the first number in each, and the
    lines that have no number come before the others.  With UNIQUE a line
    that is the same as the one before it, after sorting, is left out.
    """

    def text_key(line: str) -> str:
        return line.casefold() if ignore_case else line

    def number_key(line: str) -> tuple[int, Decimal]:
        number = first_number(line)
        return (0, Decimal(0)) if number is None else (1, number)

    ordered = sorted(lines, key=number_key if numeric else text_key, reverse=reverse)
    if not unique:
        return ordered
    kept: list[str] = []
    for line in ordered:
        if not kept or text_key(line) != text_key(kept[-1]):
            kept.append(line)
    return kept


# -- filling ---------------------------------------------------------------------


def words_of(text: str) -> list[str]:
    """The words of TEXT: what spaces, tabs and line breaks separate.  A
    no-break space does not separate words."""
    return [word for word in _BREAK.split(text) if word]


def fill(
    words: Sequence[str],
    width: int,
    first: str = "",
    rest: str | None = None,
    tab_width: int = 8,
) -> list[str]:
    """WORDS as lines no wider than WIDTH columns, with one space between
    words.  The first line begins with FIRST and the others with REST (the
    same as FIRST when it is not given).  A word that does not fit on a line
    by itself has a line to itself.  Width is counted in columns
    (`text_width`), so a wide character is two."""
    if rest is None:
        rest = first
    lines: list[str] = []
    prefix = first
    line = ""
    col = 0
    for word in words:
        size = text_width(word, tab_width)
        if line and col + 1 + size > width:
            lines.append(prefix + line)
            prefix, line = rest, ""
        if not line:
            line, col = word, text_width(prefix, tab_width) + size
        else:
            line, col = f"{line} {word}", col + 1 + size
    if line:
        lines.append(prefix + line)
    return lines


def place_after_filling(old: str, new: str, offset: int) -> int:
    """Where OFFSET in OLD is in NEW, when NEW is OLD with only its
    whitespace changed: after the same number of other characters.  A place
    at the start of a word stays at the start of that word."""
    before = old[:offset]
    count = len(before) - sum(1 for ch in before if ch in " \t\n")
    at_word_start = count > 0 and before[-1:] in (" ", "\t", "\n")
    seen = 0
    for index, ch in enumerate(new):
        if ch in " \t\n":
            continue
        if seen == count and (at_word_start or count == 0):
            return index
        seen += 1
        if seen == count and not at_word_start:
            return index + 1
    return len(new)


# -- trailing whitespace -----------------------------------------------------------


def trailing_whitespace(text: str) -> list[tuple[int, int]]:
    """The runs of spaces and tabs at the ends of the lines of TEXT, as
    (start, end) offsets, in order."""
    return [found.span() for found in _TRAILING.finditer(text)]
