"""The headings of a document, from its lines (ENGINE 5.9).

Each function takes the lines of a text and returns its headings in order:
the line a heading is on (from 1), its level (from 1) and its text.  They
are what `Mode.headings` answers with for the modes of `rig/modes/docs.py`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

Heading = tuple[int, int, str]

_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)$")
_ATX = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*?))??(?:[ \t]+#+)?[ \t]*$")
_SETEXT = re.compile(r" {0,3}(=+|-+)[ \t]*$")
# What cannot be the text of a heading with a line under it: the start of
# an item, a quotation, a table's row, or text indented as code.
_NOT_A_PARAGRAPH = re.compile(r" {0,3}(?:[-*+>|]|\d+[.)]|#{1,6}(?:\s|$))|\t| {4}")


def markdown(lines: Sequence[str]) -> list[Heading]:
    """Markdown's headings: a line that starts with one to six `#`, and a
    line of text with a line of `=` or `-` under it.  What is inside a fence
    or the front matter is not looked at."""
    found: list[Heading] = []
    fence: tuple[str, int] | None = None
    start = 0
    if lines and lines[0].rstrip() == "---":
        # Front matter: up to the next line of three dashes or dots.
        for index in range(1, len(lines)):
            if lines[index].rstrip() in ("---", "..."):
                start = index + 1
                break
    previous = ""  # the line before, if it could be a heading's text
    for index in range(start, len(lines)):
        text = lines[index]
        opened = _FENCE.match(text)
        if fence is not None:
            if opened and opened[1][0] == fence[0] and len(opened[1]) >= fence[1]:
                if not opened[2].strip():
                    fence = None
            previous = ""
            continue
        if opened and not (opened[1][0] == "`" and "`" in opened[2]):
            fence = (opened[1][0], len(opened[1]))
            previous = ""
            continue
        atx = _ATX.match(text)
        if atx:
            title = (atx[2] or "").strip()
            if title:
                found.append((index + 1, len(atx[1]), title))
            previous = ""
            continue
        under = _SETEXT.match(text)
        if under and previous:
            found.append((index, 1 if under[1][0] == "=" else 2, previous.strip()))
            previous = ""
            continue
        previous = text if text.strip() and not _NOT_A_PARAGRAPH.match(text) else ""
    return found


_ORG = re.compile(r"(\*+)[ \t]+(.*\S)[ \t]*$")
_ORG_BLOCK = re.compile(r"[ \t]*#\+(begin|end)_", re.IGNORECASE)


def org(lines: Sequence[str]) -> list[Heading]:
    """Org's headings: a line that starts with stars and a space.  What is
    inside a `#+begin_` block is not looked at."""
    found: list[Heading] = []
    inside = False
    for index, text in enumerate(lines):
        block = _ORG_BLOCK.match(text)
        if block:
            inside = block[1].lower() == "begin"
            continue
        match = None if inside else _ORG.match(text)
        if match:
            found.append((index + 1, len(match[1]), match[2]))
    return found


_ADORNMENT = re.compile(r"([!-/:-@\[-`{-~])\1+[ \t]*$")


def rst(lines: Sequence[str]) -> list[Heading]:
    """reStructuredText's headings: a line of text with a line of one
    punctuation character under it, at least as long, and perhaps the same
    line over it.  A level is a way of marking: the first way that the
    document uses is level 1, the next is level 2."""
    found: list[Heading] = []
    styles: list[tuple[str, bool]] = []
    index = 0
    while index < len(lines):
        text = lines[index].rstrip()
        over = _ADORNMENT.match(text)
        title_at = index
        if over and index + 2 < len(lines):
            # A line over the title, and the same line under it.
            title, under = lines[index + 1].rstrip(), lines[index + 2].rstrip()
            if title.strip() and not _ADORNMENT.match(title) and under == text:
                if len(text) >= len(title):
                    style = (text[0], True)
                    if style not in styles:
                        styles.append(style)
                    found.append((index + 1, styles.index(style) + 1, title.strip()))
                    index += 3
                    continue
        if text.strip() and not over and index + 1 < len(lines):
            under = lines[index + 1].rstrip()
            before_blank = title_at == 0 or not lines[title_at - 1].strip()
            if _ADORNMENT.match(under) and len(under) >= len(text) and before_blank:
                if len(under) >= 3 or len(under) == len(text):
                    style = (under[0], False)
                    if style not in styles:
                        styles.append(style)
                    found.append((index + 1, styles.index(style) + 1, text.strip()))
                    index += 2
                    continue
        index += 1
    return found


_LATEX_LEVELS = {
    "part": 1, "chapter": 2, "section": 3, "subsection": 4, "subsubsection": 5,
    "paragraph": 6, "subparagraph": 7,
}  # fmt: skip
_LATEX = re.compile(
    r"\\(part|chapter|section|subsection|subsubsection|paragraph|subparagraph)\*?"
    r"\s*(?:\[[^\]]*\])?\s*\{(.*)"
)


def _braced(text: str) -> str:
    """TEXT up to the brace that closes the one before it."""
    depth = 1
    for at, ch in enumerate(text):
        if ch == "{" and (at == 0 or text[at - 1] != "\\"):
            depth += 1
        elif ch == "}" and (at == 0 or text[at - 1] != "\\"):
            depth -= 1
            if depth == 0:
                return text[:at]
    return text


def latex(lines: Sequence[str]) -> list[Heading]:
    """LaTeX's headings: `\\part` down to `\\subparagraph`, with the level
    that the command has in a book.  A command in a comment is not one."""
    found: list[Heading] = []
    for index, text in enumerate(lines):
        match = _LATEX.search(text)
        if match is None:
            continue
        before = text[: match.start()]
        if re.search(r"(?<!\\)%", before):
            continue
        title = _braced(match[2]).strip()
        if title:
            found.append((index + 1, _LATEX_LEVELS[match[1]], title))
    return found
