"""Markdown, parsed into a document that a frontend can draw (doc/PREVIEW.md).

`parse(text)` returns a list of blocks, each a dictionary that can be sent as
JSON.  Every block has the line of the source that it starts on, and every
run of text has the line and the offset that it starts at, so that a place in
the drawn document can be turned back into a place in the text and the other
way about.

Nothing in the text is passed on as markup.  HTML in a Markdown file is shown
as the text that it is, except that a comment is left out and `<br>` breaks a
line.

A block is one of these (``c`` is what it contains):

    {"t": "heading", "level": 1..6, "line": n, "id": slug, "c": inlines}
    {"t": "p", "line": n, "c": inlines}
    {"t": "code", "line": n, "first": n, "text": str, "cols": [..], "lang"?: str}
    {"t": "html", ...}, {"t": "front", ...}      (as "code")
    {"t": "quote", "line": n, "c": blocks}
    {"t": "list", "line": n, "ordered": bool, "tight": bool, "start"?: n, "c": items}
    {"t": "item", "line": n, "task"?: bool, "c": blocks}
    {"t": "rule", "line": n}
    {"t": "table", "line": n, "align": [..], "head": [inlines, ..],
     "rows": [{"line": n, "c": [inlines, ..]}, ..]}

The text of a "code" block is lines `first`, `first + 1` and so on of the
source, and `cols` has the offset in its line at which each begins.

An inline is one of these:

    ["t", text, line, offset]            text, as it is in the source from there
    ["code", inlines]                    of "t" only: one for each line it is on
    ["em" | "strong" | "del", inlines]
    ["a", destination, title, inlines]
    ["img", source, description, title, line, offset]
    ["br"]
"""

from __future__ import annotations

import html
import re
import unicodedata
from bisect import bisect_right
from collections.abc import Callable
from typing import Any

# A line of the source as what contains it sees it: its number, what is left
# of it inside the container, and the offset in the whole line where that begins.
type _Line = tuple[int, str, int]

_FENCE = re.compile(r"( {0,3})(`{3,}|~{3,})(.*)$")
_ATX = re.compile(r" {0,3}(#{1,6})(?:[ \t]+|$)(.*)$")
_ATX_CLOSE = re.compile(r"(?:^|[ \t]+)#+[ \t]*$")
_SETEXT = re.compile(r" {0,3}(=+|-+)[ \t]*$")
_RULE = re.compile(r" {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_QUOTE = re.compile(r" {0,3}>[ \t]?")
_BULLET = re.compile(r" {0,3}(?P<mark>[-+*])(?P<space>[ \t]+|$)")
_ORDERED = re.compile(r" {0,3}(?P<number>\d{1,9})(?P<mark>[.)])(?P<space>[ \t]+|$)")
_TASK = re.compile(r"\[([ xX])\][ \t]+")
_HTML = re.compile(
    r" {0,3}<(?:[A-Za-z][A-Za-z0-9-]*(?=[\s/>]|$)|/[A-Za-z][A-Za-z0-9-]*\s*>"
    r"|!--|\?|![A-Z]|!\[CDATA\[)"
)
_DELIMITER_ROW = re.compile(r"[ \t]*\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
_REFERENCE = re.compile(
    r" {0,3}\[((?:[^\[\]\\]|\\.)+)\]:[ \t]*(?:<([^<>\n]*)>|(\S+))"
    r"(?:[ \t]+(?:\"([^\"]*)\"|'([^']*)'|\(([^()]*)\)))?[ \t]*$"
)

_PUNCTUATION = "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
# Where something other than plain text may begin.
_SPECIAL = re.compile(r"[\\`<&\n\[\]*_~]|!\[|https?://|www\.")
_TICKS = re.compile(r"`+")
_AUTOLINK = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]{1,31}:[^\s<>]*)>")
_EMAIL = re.compile(r"<([\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)>")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_BREAK = re.compile(r"<br[ \t]*/?>", re.IGNORECASE)
_ENTITY = re.compile(r"&(?:#[xX][0-9A-Fa-f]{1,6}|#[0-9]{1,7}|[A-Za-z][A-Za-z0-9]{1,31});")
_BARE = re.compile(r"(?:https?://|www\.)[^\s<]+")
_LINK_TAIL = re.compile(
    r"\(\s*(?:<((?:[^<>\n\\]|\\.)*)>|((?:[^\s()\\]|\\.|\((?:[^\s()\\]|\\.)*\))*))"
    r"(?:\s+(?:\"((?:[^\"\\]|\\.)*)\"|'((?:[^'\\]|\\.)*)'|\(((?:[^()\\]|\\.)*)\)))?\s*\)"
)
_REFERENCE_TAIL = re.compile(r"\[((?:[^\[\]\\]|\\.)*)\]")


def _indent(text: str) -> int:
    """How many columns of white space TEXT begins with.  A tab reaches the
    next column that is a multiple of four."""
    width = 0
    for ch in text:
        if ch == " ":
            width += 1
        elif ch == "\t":
            width += 4 - width % 4
        else:
            break
    return width


def _strip(line: _Line, columns: int) -> _Line:
    """LINE without its first COLUMNS columns of white space, or as many as it has."""
    number, text, col = line
    width = taken = 0
    while taken < len(text) and width < columns:
        ch = text[taken]
        if ch == " ":
            width += 1
        elif ch == "\t":
            width += 4 - width % 4
        else:
            break
        taken += 1
    return (number, text[taken:], col + taken)


def _marker(text: str) -> tuple[str, int | None, int, int] | None:
    """If TEXT begins an item of a list: the character that says which list
    it is of, the number it has (None for a bullet), the column at which
    the item's content begins, and how many characters come before that
    content on this line."""
    m = _BULLET.match(text)
    number: int | None = None
    if m is None:
        m = _ORDERED.match(text)
        if m is None:
            return None
        number = int(m.group("number"))
    width = m.end("mark")
    space = m.group("space")
    if not text[m.end() :].strip() or _indent(space) >= 5:
        # Nothing after the mark, or code: the content is one column after it.
        return m.group("mark"), number, width + 1, min(len(text), width + 1)
    return m.group("mark"), number, width + _indent(space), m.end()


def _cells(line: _Line) -> list[_Line]:
    """The cells of a row of a table, each with where it is in the source."""
    number, text, col = line
    parts: list[tuple[int, int]] = []
    start = i = 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "|":
            parts.append((start, i))
            start = i + 1
        i += 1
    parts.append((start, len(text)))
    # A bar at either end of the row is its edge, not an empty cell.
    if parts and not text[parts[0][0] : parts[0][1]].strip():
        parts.pop(0)
    if parts and not text[parts[-1][0] : parts[-1][1]].strip():
        parts.pop()
    cells: list[_Line] = []
    for a, b in parts:
        raw = text[a:b]
        cells.append((number, raw.strip(), col + a + len(raw) - len(raw.lstrip())))
    return cells


def _code(kind: str, chunk: list[_Line], line: int, first: int) -> dict[str, Any]:
    return {
        "t": kind,
        "line": line,
        "first": first,
        "text": "\n".join(text for _, text, _ in chunk),
        "cols": [col for _, _, col in chunk],
    }


def _label(text: str) -> str:
    """The name of a link's reference, as two spellings of it are compared."""
    return " ".join(text.split()).casefold()


def _unescape(text: str) -> str:
    return html.unescape(_ESCAPED.sub(r"\1", text))


def _is_punctuation(ch: str) -> bool:
    return ch in _PUNCTUATION or unicodedata.category(ch)[0] in "PS"


class _Delimiter:
    """A run of `*`, `_` or `~` that may open or close emphasis."""

    __slots__ = ("ch", "closes", "count", "opens", "src")

    def __init__(self, ch: str, count: int, src: int, opens: bool, closes: bool) -> None:
        self.ch = ch
        self.count = count
        self.src = src
        self.opens = opens
        self.closes = closes

    def text(self) -> list[Any]:
        return ["t", self.ch * self.count, self.src]


def _literal(nodes: list[Any]) -> list[Any]:
    return [node.text() if isinstance(node, _Delimiter) else node for node in nodes]


def _emphasis(nodes: list[Any]) -> list[Any]:
    """NODES with each pair of delimiter runs that match replaced by what
    they mark, and every run left over by its characters."""
    i = 0
    while i < len(nodes):
        closer = nodes[i]
        if not isinstance(closer, _Delimiter) or not closer.closes:
            i += 1
            continue
        found = -1
        for j in range(i - 1, -1, -1):
            opener = nodes[j]
            if not isinstance(opener, _Delimiter) or not opener.opens or opener.ch != closer.ch:
                continue
            if closer.ch == "~":
                matches = opener.count == closer.count
            else:
                # A run that both opens and closes does not pair with one
                # whose length makes the sum a multiple of three.
                matches = not (
                    (opener.closes or closer.opens)
                    and (opener.count + closer.count) % 3 == 0
                    and not (opener.count % 3 == 0 and closer.count % 3 == 0)
                )
            if matches:
                found = j
                break
        if found < 0:
            if not closer.opens:
                nodes[i] = closer.text()
            i += 1
            continue
        opener = nodes[found]
        if closer.ch == "~":
            use, kind = closer.count, "del"
        else:
            use = 2 if opener.count >= 2 and closer.count >= 2 else 1
            kind = "strong" if use == 2 else "em"
        inner = _literal(nodes[found + 1 : i])
        opener.count -= use
        closer.count -= use
        closer.src += use
        replacement: list[Any] = [opener] if opener.count else []
        replacement.append([kind, inner])
        if closer.count:
            replacement.append(closer)
        nodes[found : i + 1] = replacement
        # What is left of the closer, if anything, may close something earlier.
        i = found + (2 if opener.count else 1)
    return _literal(nodes)


def _plain(nodes: list[Any]) -> str:
    """The text of NODES without what marks it."""
    parts: list[str] = []
    for node in nodes:
        kind = node[0]
        if kind == "t" or (kind == "code" and isinstance(node[1], str)):
            parts.append(node[1].replace("\n", " "))
        elif kind in ("em", "strong", "del", "code"):  # code, once it is in pieces
            parts.append(_plain(node[1]))
        elif kind == "a":
            parts.append(_plain(node[3]))
        elif kind == "img":
            parts.append(node[2])
        elif kind == "br":
            parts.append(" ")
    return "".join(parts)


def _emit(nodes: list[Any], where: Callable[[int], tuple[int, int]]) -> list[Any]:
    """NODES as they are sent: each place in the paragraph is a line and an
    offset, and pieces of text that follow one another in the source are one."""
    out: list[Any] = []
    last: list[Any] | None = None  # the text that could be added to, and where it ends
    for node in nodes:
        kind = node[0]
        if kind == "t":
            text, src = node[1], node[2]
            if len(node) > 3:  # an entity: its text is not as long as what it was written as
                out.append(["t", text, *where(src)])
                last = None
                continue
            if last is not None and last[1] == src and text != "\n":
                last[0][1] += text
                last[1] += len(text)
                continue
            item = ["t", text, *where(src)]
            out.append(item)
            last = None if text == "\n" else [item, src + len(text)]
            continue
        last = None
        if kind == "code":
            # Code that goes over the end of a line is a piece for each line,
            # so that each has its own place in the source.
            pieces: list[Any] = []
            at = node[2]
            for index, part in enumerate(node[1].split("\n")):
                if index:
                    pieces.append(["t", " ", *where(at - 1)])
                if part:
                    pieces.append(["t", part, *where(at)])
                at += len(part) + 1
            out.append(["code", pieces])
        elif kind in ("em", "strong", "del"):
            out.append([kind, _emit(node[1], where)])
        elif kind == "a":
            out.append(["a", node[1], node[2], _emit(node[3], where)])
        elif kind == "img":
            out.append(["img", node[1], node[2], node[3], *where(node[4])])
        else:
            out.append(["br"])
    return out


class _Parser:
    def __init__(self) -> None:
        # What each named reference of a link leads to: (destination, title).
        self.references: dict[str, tuple[str, str]] = {}
        self._slugs: dict[str, int] = {}

    # -- blocks -------------------------------------------------------------

    def blocks(self, lines: list[_Line], *, top: bool = False) -> list[dict[str, Any]]:
        """The blocks that LINES are.  What is written in them is parsed
        later (`finish`), when every reference in the document is known."""
        out: list[dict[str, Any]] = []
        i = self._front_matter(lines, out) if top else 0
        while i < len(lines):
            if not lines[i][1].strip():
                i += 1
                continue
            block, j = self._block(lines, i)
            if block is not None:
                last = j - 1
                while last > i and not lines[last][1].strip():
                    last -= 1
                block["_end"] = lines[last][0]
                out.append(block)
            i = j
        return out

    def _front_matter(self, lines: list[_Line], out: list[dict[str, Any]]) -> int:
        """Settings between two lines of `---` at the very top are shown as they are."""
        if len(lines) < 3 or lines[0][1].rstrip() != "---" or not lines[1][1].strip():
            return 0
        for j in range(1, len(lines)):
            if lines[j][1].rstrip() in ("---", "..."):
                block = _code("front", lines[1:j], lines[0][0], lines[1][0])
                block["_end"] = lines[j][0]
                out.append(block)
                return j + 1
        return 0

    def _interrupts(self, text: str) -> bool:
        """Whether a line of TEXT ends the paragraph before it."""
        if _ATX.match(text) or _FENCE.match(text) or _RULE.match(text) or _QUOTE.match(text):
            return True
        marker = _marker(text)
        if marker is None:
            return False
        _, number, _, chars = marker
        return bool(text[chars:].strip()) and number in (None, 1)

    def _is_table(self, lines: list[_Line], i: int) -> bool:
        if i + 1 >= len(lines) or "|" not in lines[i][1]:
            return False
        if not _DELIMITER_ROW.match(lines[i + 1][1]):
            return False
        head = _cells(lines[i])
        return bool(head) and len(head) == len(_cells(lines[i + 1]))

    def _block(self, lines: list[_Line], i: int) -> tuple[dict[str, Any] | None, int]:
        """The block that begins at LINES[I], and the index of the line after it."""
        number, text, col = lines[i]
        n = len(lines)
        if _indent(text) >= 4:
            j = i
            while j < n and (_indent(lines[j][1]) >= 4 or not lines[j][1].strip()):
                j += 1
            chunk = [_strip(line, 4) for line in lines[i:j]]
            while not chunk[-1][1].strip():
                chunk.pop()
            return _code("code", chunk, number, number), j
        m = _FENCE.match(text)
        if m and not (m.group(2)[0] == "`" and "`" in m.group(3)):
            fence = m.group(2)
            close = re.compile(rf" {{0,3}}{re.escape(fence[0])}{{{len(fence)},}}[ \t]*$")
            j = i + 1
            while j < n and not close.match(lines[j][1]):
                j += 1
            chunk = [_strip(line, len(m.group(1))) for line in lines[i + 1 : j]]
            block = _code("code", chunk, number, number + 1)
            info = _unescape(m.group(3).strip())
            if info:
                block["lang"] = info.split()[0]
            return block, min(j + 1, n)
        m = _ATX.match(text)
        if m:
            content = _ATX_CLOSE.sub("", m.group(2)).rstrip()
            raw = [(number, content, col + m.start(2))]
            return {"t": "heading", "level": len(m.group(1)), "line": number, "_raw": raw}, i + 1
        if _RULE.match(text):
            return {"t": "rule", "line": number}, i + 1
        if _QUOTE.match(text):
            return self._quote(lines, i)
        marker = _marker(text)
        if marker is not None:
            return self._list(lines, i, marker[0], marker[1])
        if _HTML.match(text):
            return self._html(lines, i)
        if self._is_table(lines, i):
            return self._table(lines, i)

        j = i
        while j < n and (m := _REFERENCE.match(lines[j][1])):
            title = next((g for g in m.groups()[3:] if g is not None), "")
            destination = m.group(2) if m.group(2) is not None else m.group(3)
            self.references.setdefault(
                _label(m.group(1)), (_unescape(destination), _unescape(title))
            )
            j += 1
        if j > i:
            return None, j
        paragraph: list[_Line] = []
        while j < n:
            line = lines[j][1]
            if not line.strip():
                break
            if paragraph:
                if _SETEXT.match(line):
                    level = 1 if "=" in line else 2
                    block = {"t": "heading", "level": level, "line": number, "_raw": paragraph}
                    return block, j + 1
                if self._interrupts(line) or self._is_table(lines, j):
                    break
            lead = len(line) - len(line.lstrip())
            paragraph.append((lines[j][0], line[lead:], lines[j][2] + lead))
            j += 1
        return {"t": "p", "line": number, "_raw": paragraph}, j

    def _quote(self, lines: list[_Line], i: int) -> tuple[dict[str, Any], int]:
        inner: list[_Line] = []
        fenced = False
        j = i
        while j < len(lines):
            number, text, col = lines[j]
            m = _QUOTE.match(text)
            if m:
                rest = text[m.end() :]
                if _FENCE.match(rest):
                    fenced = not fenced
                inner.append((number, rest, col + m.end()))
            elif (
                # A paragraph of the quotation may go on without the mark.
                text.strip()
                and not fenced
                and inner[-1][1].strip()
                and _indent(inner[-1][1]) < 4
                and not _ATX.match(inner[-1][1])
                and not _RULE.match(inner[-1][1])
                and not self._interrupts(text)
            ):
                inner.append(lines[j])
            else:
                break
            j += 1
        return {"t": "quote", "line": lines[i][0], "c": self.blocks(inner)}, j

    def _list(
        self, lines: list[_Line], i: int, kind: str, start: int | None
    ) -> tuple[dict[str, Any], int]:
        n = len(lines)
        items: list[dict[str, Any]] = []
        loose = False
        j = i
        while j < n:
            marker = _marker(lines[j][1])
            if marker is None or marker[0] != kind or _RULE.match(lines[j][1]):
                break
            _, _, content, chars = marker
            number, text, col = lines[j]
            own: list[_Line] = [(number, text[chars:], col + chars)]
            j += 1
            blank = False  # whether the line before was blank
            while j < n:
                line = lines[j][1]
                if not line.strip():
                    if len(own) == 1 and not own[0][1].strip():
                        break  # an item that begins with a blank line is no more than that
                    blank = True
                    own.append((lines[j][0], "", lines[j][2]))
                elif _indent(line) >= content:
                    blank = False
                    own.append(_strip(lines[j], content))
                elif (
                    # A paragraph of the item may go on without the indentation.
                    not blank
                    and own[-1][1].strip()
                    and not self._interrupts(line)
                    and _marker(line) is None
                ):
                    own.append(lines[j])
                else:
                    break
                j += 1
            trailing = False
            while len(own) > 1 and not own[-1][1].strip():
                own.pop()
                trailing = True
            children = self.blocks(own)
            item: dict[str, Any] = {"t": "item", "line": number, "c": children}
            if children and children[0]["t"] == "p":
                first = children[0]["_raw"][0]
                task = _TASK.match(first[1])
                if task:
                    item["task"] = task.group(1) != " "
                    children[0]["_raw"][0] = (
                        first[0],
                        first[1][task.end() :],
                        first[2] + task.end(),
                    )
            blanks = [line[0] for line in own if not line[1].strip()]
            for a, b in zip(children, children[1:], strict=False):
                if any(a["_end"] < at < b["line"] for at in blanks):
                    loose = True
            items.append(item)
            if trailing and j < n:
                following = _marker(lines[j][1])
                if following is not None and following[0] == kind and not _RULE.match(lines[j][1]):
                    loose = True
        block: dict[str, Any] = {
            "t": "list",
            "line": lines[i][0],
            "ordered": start is not None,
            "tight": not loose,
            "c": items,
        }
        if start is not None and start != 1:
            block["start"] = start
        return block, j

    def _html(self, lines: list[_Line], i: int) -> tuple[dict[str, Any] | None, int]:
        n = len(lines)
        j = i
        if lines[i][1].lstrip().startswith("<!--"):
            while j < n and "-->" not in lines[j][1]:
                j += 1
            j = min(j + 1, n)
            if "\n".join(text for _, text, _ in lines[i:j]).rstrip().endswith("-->"):
                return None, j  # a comment and nothing more: there is nothing to draw
        else:
            while j < n and lines[j][1].strip():
                j += 1
        return _code("html", list(lines[i:j]), lines[i][0], lines[i][0]), j

    def _table(self, lines: list[_Line], i: int) -> tuple[dict[str, Any], int]:
        head = _cells(lines[i])
        align: list[str | None] = []
        for _, mark, _ in _cells(lines[i + 1]):
            left, right = mark.startswith(":"), mark.endswith(":")
            align.append(
                "center" if left and right else "left" if left else "right" if right else None
            )
        rows: list[dict[str, Any]] = []
        j = i + 2
        while j < len(lines) and lines[j][1].strip() and not self._interrupts(lines[j][1]):
            number, _, col = lines[j]
            cells = _cells(lines[j])
            cells += [(number, "", col + len(lines[j][1]))] * (len(head) - len(cells))
            rows.append({"line": number, "_cells": cells[: len(head)]})
            j += 1
        return {"t": "table", "line": lines[i][0], "align": align, "_head": head, "rows": rows}, j

    # -- what is written in a block ---------------------------------------------

    def finish(self, block: dict[str, Any]) -> None:
        """Parse what is written in BLOCK and in the blocks inside it."""
        block.pop("_end", None)
        kind = block["t"]
        if "_raw" in block:
            block["c"] = self.inlines(block.pop("_raw"))
            if kind == "heading":
                block["id"] = self._slug(_plain(block["c"]))
        elif kind == "table":
            block["head"] = [self.inlines([cell]) for cell in block.pop("_head")]
            for row in block["rows"]:
                row["c"] = [self.inlines([cell]) for cell in row.pop("_cells")]
        elif kind in ("quote", "list", "item"):
            for child in block["c"]:
                self.finish(child)

    def _slug(self, text: str) -> str:
        """The name by which a link in the document reaches a heading, made as GitHub makes it."""
        base = slug = re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")
        # A name that was made for an earlier heading is taken, whether it
        # was that heading's own text or its text with a number added.
        count = self._slugs.get(base, 0)
        while slug in self._slugs:
            count += 1
            slug = f"{base}-{count}"
        self._slugs[base] = count
        self._slugs.setdefault(slug, 0)
        return slug

    def inlines(self, raw: list[_Line]) -> list[Any]:
        starts: list[tuple[int, int, int]] = []
        at = 0
        for number, text, col in raw:
            starts.append((at, number, col))
            at += len(text) + 1
        source = "\n".join(text for _, text, _ in raw).rstrip()
        offsets = [start for start, _, _ in starts]

        def where(src: int) -> tuple[int, int]:
            start, number, col = starts[max(0, bisect_right(offsets, src) - 1)]
            return number, col + src - start

        return _emit(_emphasis(self._scan(source)), where)

    def _scan(self, s: str) -> list[Any]:
        """S as text, code, links, breaks and delimiter runs, in order."""
        nodes: list[Any] = []
        brackets: list[dict[str, Any]] = []
        n = len(s)
        i = 0
        while i < n:
            m = _SPECIAL.search(s, i)
            if m is None:
                nodes.append(["t", s[i:], i])
                break
            if m.start() > i:
                nodes.append(["t", s[i : m.start()], i])
            i = m.start()
            ch = s[i]
            if ch == "\\":
                if i + 1 < n and s[i + 1] == "\n":
                    nodes.append(["br"])
                    i += 2
                elif i + 1 < n and s[i + 1] in _PUNCTUATION:
                    nodes.append(["t", s[i + 1], i + 1])
                    i += 2
                else:
                    nodes.append(["t", "\\", i])
                    i += 1
            elif ch == "\n":
                # Two spaces or more at the end of a line break it.
                hard = False
                if nodes and not isinstance(nodes[-1], _Delimiter) and nodes[-1][0] == "t":
                    text: str = nodes[-1][1]
                    kept = text.rstrip(" ")
                    hard = len(text) - len(kept) >= 2
                    if kept:
                        nodes[-1][1] = kept
                    else:
                        nodes.pop()
                nodes.append(["br"] if hard else ["t", "\n", i])
                i += 1
            elif ch == "`":
                i = self._code_span(s, i, nodes)
            elif ch == "<":
                i = self._angle(s, i, nodes)
            elif ch == "&":
                m = _ENTITY.match(s, i)
                decoded = html.unescape(m.group()) if m else ""
                if m and decoded != m.group():
                    # Marked as not being the source's own characters, so that
                    # it is not joined to the text on either side of it.
                    nodes.append(["t", decoded, i, True])
                    i = m.end()
                else:
                    nodes.append(["t", "&", i])
                    i += 1
            elif ch == "[":
                nodes.append(["t", "[", i])
                brackets.append({"index": len(nodes) - 1, "image": False, "active": True, "src": i})
                i += 1
            elif ch == "!":
                nodes.append(["t", "![", i])
                brackets.append(
                    {"index": len(nodes) - 1, "image": True, "active": True, "src": i + 1}
                )
                i += 2
            elif ch == "]":
                i = self._close_bracket(s, i, nodes, brackets)
            elif ch in "*_~":
                end = i
                while end < n and s[end] == ch:
                    end += 1
                count = end - i
                if ch == "~" and count > 2:
                    nodes.append(["t", s[i:end], i])
                else:
                    nodes.append(self._delimiter(s, i, end))
                i = end
            else:  # an address written out with nothing around it
                i = self._bare_link(s, i, nodes)
        return nodes

    def _delimiter(self, s: str, start: int, end: int) -> _Delimiter:
        before = s[start - 1] if start > 0 else "\n"
        after = s[end] if end < len(s) else "\n"
        space_before, space_after = before.isspace(), after.isspace()
        mark_before, mark_after = _is_punctuation(before), _is_punctuation(after)
        left = not space_after and (not mark_after or space_before or mark_before)
        right = not space_before and (not mark_before or space_after or mark_after)
        ch = s[start]
        if ch == "_":
            # An underscore inside a word marks nothing.
            opens = left and (not right or mark_before)
            closes = right and (not left or mark_after)
        else:
            opens, closes = left, right
        return _Delimiter(ch, end - start, start, opens, closes)

    def _code_span(self, s: str, i: int, nodes: list[Any]) -> int:
        opening = _TICKS.match(s, i)
        assert opening is not None
        for closing in _TICKS.finditer(s, opening.end()):
            if len(closing.group()) != len(opening.group()):
                continue
            # The ends of lines are kept until the pieces are given their places.
            content = s[opening.end() : closing.start()]
            src = opening.end()
            if (
                len(content) > 1
                and content[0] in " \n"
                and content[-1] in " \n"
                and content.strip()
            ):
                content = content[1:-1]
                src += 1
            nodes.append(["code", content, src])
            return closing.end()
        nodes.append(["t", opening.group(), i])
        return opening.end()

    def _angle(self, s: str, i: int, nodes: list[Any]) -> int:
        m = _AUTOLINK.match(s, i)
        if m:
            nodes.append(["a", m.group(1), "", [["t", m.group(1), i + 1]]])
            return m.end()
        m = _EMAIL.match(s, i)
        if m:
            nodes.append(["a", "mailto:" + m.group(1), "", [["t", m.group(1), i + 1]]])
            return m.end()
        m = _COMMENT.match(s, i)
        if m:
            return m.end()
        m = _BREAK.match(s, i)
        if m:
            nodes.append(["br"])
            return m.end()
        nodes.append(["t", "<", i])
        return i + 1

    def _bare_link(self, s: str, i: int, nodes: list[Any]) -> int:
        m = _BARE.match(s, i)
        url = m.group() if m and (i == 0 or not (s[i - 1].isalnum() or s[i - 1] in "/:.")) else ""
        # What ends a sentence, or closes brackets the address did not open, is not part of it.
        while url and (
            url[-1] in "?!.,:;*_~'\"" or (url[-1] == ")" and url.count(")") > url.count("("))
        ):
            url = url[:-1]
        prefix = 4 if url.startswith("www.") else url.find("://") + 3
        if len(url) <= prefix:
            nodes.append(["t", s[i], i])
            return i + 1
        href = "http://" + url if url.startswith("www.") else url
        nodes.append(["a", href, "", [["t", url, i]]])
        return i + len(url)

    def _close_bracket(
        self, s: str, i: int, nodes: list[Any], brackets: list[dict[str, Any]]
    ) -> int:
        """A `]` at I: if it ends a link or an image, make that of what came
        after the bracket that opened it.  Return where to go on from."""
        opener = brackets.pop() if brackets else None
        if opener is None or not opener["active"]:
            nodes.append(["t", "]", i])
            return i + 1
        m = _LINK_TAIL.match(s, i + 1)
        if m:
            destination = _unescape(m.group(1) if m.group(1) is not None else m.group(2))
            title = _unescape(next((g for g in m.groups()[2:] if g is not None), ""))
            end = m.end()
        else:
            # By name: `[text][name]`, `[name][]` or `[name]`.
            m = _REFERENCE_TAIL.match(s, i + 1)
            name = m.group(1) if m and m.group(1).strip() else s[opener["src"] + 1 : i]
            found = self.references.get(_label(name))
            if found is None:
                nodes.append(["t", "]", i])
                return i + 1
            destination, title = found
            end = m.end() if m else i + 1
        children = _emphasis(nodes[opener["index"] + 1 :])
        del nodes[opener["index"] :]
        if opener["image"]:
            nodes.append(["img", destination, _plain(children), title, opener["src"] - 1])
        else:
            nodes.append(["a", destination, title, children])
            for other in brackets:  # a link is not inside a link
                if not other["image"]:
                    other["active"] = False
        return end


def parse(text: str) -> list[dict[str, Any]]:
    """TEXT, which is Markdown, as the blocks of a document to draw."""
    parser = _Parser()
    lines: list[_Line] = [(number, line, 0) for number, line in enumerate(text.split("\n"), 1)]
    blocks = parser.blocks(lines, top=True)
    for block in blocks:
        parser.finish(block)
    return blocks
