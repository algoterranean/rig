"""The Markdown of an agent's message, drawn in its conversation (doc/ACP.md 10.7).

The text of a message stays in the buffer as the agent wrote it, so that it
is copied, searched and saved as Markdown.  What this module gives is what is
laid over that text: the marks that say how it is drawn.  The markup is
hidden, a list's mark is drawn as a bullet and a quote's as a bar, and what
the markup marked is drawn in a face: bold, italic, struck out, code, a
heading or a link.  HTML and anything else that this does not know are left
as they were written.

A table and maths in TeX are typeset by a frontend that claims `typeset`
(doc/ACP.md 10.7, M12 and M13): their marks stand an object in the place of
their text, which the frontend draws whole, and hide the lines that the
object stands for.  Such a mark has `typeset` true.  A mark with `typeset`
false is for the other frontends alone, which are shown the source: the
table in a font of fixed widths and the TeX as it was written.

`marks(text)` is a pure function of the text.  Its marks are
`(start, end, properties)` in that text, with the properties of a span
(ENGINE 5.4): `face`, `invisible`, `before_text`, `display`, `line` and
`typeset`.  A name that may be a file's, in code or as a link's address,
has the property `filelinks.FILE` too, which the session turns into a link
if the file exists (`rig.agent.filelinks`).

A message arrives in pieces, and is drawn again each time that a piece
arrives (doc/ACP.md 10.3).  Two things follow.

- The text is cut into chunks at blank lines, and each chunk is parsed on its
  own and remembered.  A piece that arrives changes only the last chunk, so
  only that one is parsed again, and a long message costs no more to draw
  at its end than at its start.
- The end of a message that is still arriving may have markup that is not
  yet closed: `**bold` before its closing `**`, or a link whose address has
  not ended.  With `streaming`, the last chunk is parsed as if what is open
  at its end were closed.  The opening markup is then hidden at once, and
  the text does not jump when the rest of it arrives.
"""

from __future__ import annotations

import bisect
import re
from collections.abc import Iterator
from typing import Any, NamedTuple, cast
from urllib.parse import unquote

from rig.agent import filelinks
from rig.markdown import parse

# The faces of what Markdown marks (doc/ACP.md 17).  The theme `base`
# defines them, so every theme has them.
FACE_STRONG = "bold"
FACE_EM = "italic"
FACE_DEL = "agent-strike"
FACE_CODE = "agent-code"
FACE_CODE_BLOCK = "agent-code-block"
FACE_HEADING = "agent-heading"
FACE_LINK = "link"
FACE_CLICKABLE = "clickable"  # a face of every theme: the pointer is a hand
FACE_QUOTE = "agent-quote"
FACE_MARK = "agent-mark"  # a bullet, the bar of a quote, a rule, a code block's language
# A table and HTML, which are left as written, in a font of fixed widths so
# that a table's columns line up (doc/ACP.md 10.8).  A frontend that
# typesets a table draws it whole instead (M12).
FACE_LITERAL = "agent-literal"

# The faces of what marks text in a line, by the parser's name for it.
_INLINE_FACES = {"code": FACE_CODE, "strong": FACE_STRONG, "em": FACE_EM, "del": FACE_DEL}

BULLET = "•"
QUOTE_BAR = "▎"
RULE = "─" * 40  # a rule across a message
TASK = {" ": "☐", "x": "☑", "X": "☑"}

type Mark = tuple[int, int, dict[str, Any]]

# A blank line, and a line that opens or closes a fenced code block.
_BLANK = re.compile(r"[ \t]*$")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})")
_ENTITY = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]{0,31});")
_BULLET_MARK = re.compile(r"[-+*](?=[ \t]|$)")
_ORDERED_MARK = re.compile(r"\d{1,9}[.)](?=[ \t]|$)")
_SETEXT = re.compile(r" {0,3}(?:=+|-+)[ \t]*$")
_HEADING_MARK = re.compile(r"#{1,6}(?:[ \t]+|$)")
_TASK_MARK = re.compile(r"\[([ xX])\](?=[ \t])")
# What is open at the end of a message that is still arriving: the start of
# a link whose address has not ended.
_OPEN_LINK = re.compile(r"\[[^\[\]\n]*\]\([^()\s]*$")

# What opens maths in TeX (M13), the longest first: `$$` and `\[` open a
# block, `\(` and `$` maths in a line.
_MATH_OPEN = re.compile(r"\$\$|\\\[|\\\(|\$")
_MATH_CLOSE = {"$$": "$$", "\\[": "\\]", "\\(": "\\)", "$": "$"}
_TICKS = re.compile(r"`+")

# A chunk longer than this is drawn as it was written.  Parsing it takes
# about 10 ms, and a chunk at the end of a message is parsed again each time
# that a piece of the message arrives (doc/ACP.md 22, F15).
CHUNK_LIMIT = 32 * 1024

# Chunks that have been parsed, by their text and whether they were the end
# of a message that was still arriving.  Cleared when it grows past this.
_CACHE_SIZE = 2048
_cache: dict[tuple[str, bool], tuple[Mark, ...]] = {}


def marks(text: str, *, streaming: bool = False, chunks: Chunks | None = None) -> list[Mark]:
    """How TEXT, the Markdown of a message, is drawn: marks in TEXT.
    STREAMING is for a message whose end has not arrived yet.  CHUNKS is
    where the message was cut last time, kept by its entry, so that only what
    arrived since is looked at."""
    found: list[Mark] = []
    cut = (chunks or Chunks()).cut(text)
    for index, (start, end) in enumerate(cut):
        if end - start > CHUNK_LIMIT:
            continue
        open_end = streaming and index == len(cut) - 1
        key = (text[start:end], open_end)
        drawn = _cache.get(key)
        if drawn is None:
            if len(_cache) >= _CACHE_SIZE:
                _cache.clear()
            drawn = _cache[key] = tuple(_chunk_marks(key[0], open_end))
        found.extend((start + a, start + b, props) for a, b, props in drawn)
    return found


class Chunks:
    """Where the text of a message is cut into chunks that are parsed apart:
    after a blank line that is not in a fenced code block and that the next
    line does not go on from.  A line that is indented after a blank line may
    be part of a list item above it, so the chunk goes on over it.

    It remembers how far it has looked.  A message grows at its end, so the
    next text that it is given starts with the last one, and only the lines
    after those that it has looked at are looked at."""

    def __init__(self) -> None:
        self._text = ""
        self._done: list[tuple[int, int]] = []  # the chunks that have ended
        self._start = 0  # where the chunk that has not ended starts
        self._at = 0  # the end of the last whole line that was looked at
        self._fence: str | None = None  # the fence of the code block that the line is in
        self._blank = False  # whether that line was blank

    def cut(self, text: str) -> list[tuple[int, int]]:
        """The chunks of TEXT, as (start, end) in it."""
        if not text.startswith(self._text[: self._at]):
            self.__init__()
        at = self._at
        while (stop := text.find("\n", at)) >= 0:
            self._line(text[at:stop], at)
            at = stop + 1
        self._at = at
        self._text = text
        cut = list(self._done)
        start = self._start
        # The line that has not ended yet begins a chunk of its own if a
        # whole line there would.  What is known of it is not kept: more of
        # it may yet arrive.
        rest = text[at:].rstrip("\r")
        if (
            self._fence is None
            and self._blank
            and at > start
            and not _BLANK.match(rest)
            and not rest[:1].isspace()
        ):
            cut.append((start, at))
            start = at
        if len(text) > start:
            cut.append((start, len(text)))
        return cut

    def _line(self, body: str, at: int) -> None:
        """Look at the line BODY, which starts at AT."""
        body = body.rstrip("\r")
        if self._fence is not None:
            opened = _FENCE.match(body)
            fence = self._fence
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence):
                if not body[opened.end() :].strip():
                    self._fence = None
        elif _BLANK.match(body):
            self._blank = True
        else:
            if self._blank and at > self._start and not body[:1].isspace():
                self._done.append((self._start, at))
                self._start = at
            self._blank = False
            opened = _FENCE.match(body)
            if opened:
                self._fence = opened.group(1)


def open_at_end(text: str) -> bool:
    """Whether TEXT, the Markdown of a message, ends in markup that is
    open, which `marks` with `streaming` draws as if it were closed."""
    last = text[text.rfind("\n\n") + 1 :] if "\n\n" in text else text
    return _closed(last) != last


def _closed(text: str) -> str:
    """TEXT with what is open at its end closed, as it would be once the
    rest of the message arrives: code, strong or struck-out text, and a
    link's address.  Only the last line is looked at, and nothing in a
    fenced code block."""
    last = text.rsplit("\n", 1)[-1]
    if _FENCE.match(last):
        return text
    fences = sum(1 for line in text.split("\n") if _FENCE.match(line))
    if fences % 2:
        return text  # the end is in a code block that is still open
    if last.count("`") % 2:
        return text + "`"  # what is after an open backtick is code, and nothing else
    added = ")" if _OPEN_LINK.search(last) else ""
    if last.count("**") % 2:
        added += "**"
    if last.count("~~") % 2:
        added += "~~"
    return text + added


class Math(NamedTuple):
    """Maths in TeX in a text: where it is, with what opens and closes it,
    the TeX between those, and whether it is a block, as `$$` and `\\[`
    make it, and not in a line."""

    start: int
    end: int
    tex: str
    block: bool


def find_math(text: str) -> list[Math]:
    """The maths in TEXT, the Markdown of a message (M13).  `$$` and `\\[`
    open a block, which may go on over lines, and `\\(` and `$` maths in a
    line.  As in Pandoc, a `$` that opens is not before a space, and one
    that closes is not after a space nor before a digit.  Maths in a line
    has no `$` in it, so that "$5 and $10" is not maths.  Nothing in code
    is maths, and neither is an opener after a backslash, such as `\\$`."""
    found: list[Math] = []
    code = _code_ranges(text)
    at = 0
    while (opened := _MATH_OPEN.search(text, at)) is not None:
        start = opened.start()
        inside = next((end for a, end in code if a <= start < end), None)
        if inside is not None:
            at = inside
            continue
        opener = opened.group()
        if _escaped(text, start):
            at = start + 1
            continue
        closer = _MATH_CLOSE[opener]
        body = opened.end()
        close = _inline_close(text, body) if opener == "$" else text.find(closer, body)
        if close < 0:
            at = body
            continue
        tex = text[body:close].strip()
        if tex:
            found.append(Math(start, close + len(closer), tex, opener in ("$$", "\\[")))
        at = close + len(closer)
    return found


def _inline_close(text: str, body: int) -> int:
    """Where the `$` is that closes maths whose TeX starts at BODY, or -1.
    It is the next `$` that is not escaped, on the same line.  If that one
    cannot close, nothing does: maths in a line has no `$` in it."""
    if body >= len(text) or text[body].isspace():
        return -1
    at = body
    while (close := text.find("$", at)) >= 0 and _escaped(text, close):
        at = close + 1
    if close < 0 or "\n" in text[body:close] or text[close - 1].isspace():
        return -1
    if close + 1 < len(text) and text[close + 1].isdigit():
        return -1
    return close


def _escaped(text: str, at: int) -> bool:
    """Whether the character at AT is after an odd number of backslashes."""
    count = 0
    while at - count - 1 >= 0 and text[at - count - 1] == "\\":
        count += 1
    return count % 2 == 1


def _code_ranges(text: str) -> list[tuple[int, int]]:
    """Where TEXT has code, as (start, end): the lines of a fenced code
    block, and code in a line between runs of backticks of one length."""
    ranges: list[tuple[int, int]] = []
    fence: str | None = None
    at = 0
    for line in text.split("\n"):
        end = at + len(line) + 1
        opened = _FENCE.match(line)
        if fence is not None:
            ranges.append((at, end))
            if opened and opened.group(1)[0] == fence[0] and len(opened.group(1)) >= len(fence):
                if not line[opened.end() :].strip():
                    fence = None
        elif opened:
            fence = opened.group(1)
            ranges.append((at, end))
        else:
            open_run: re.Match[str] | None = None
            for run in _TICKS.finditer(line):
                if open_run is None:
                    open_run = run
                elif len(run.group()) == len(open_run.group()):
                    ranges.append((at + open_run.start(), at + run.end()))
                    open_run = None
        at = end
    return ranges


def _masked(text: str, maths: list[Math]) -> str:
    """TEXT with each character of its maths that is not space made an `x`,
    so that the parser takes the maths for plain text: `_` and `*` in TeX
    are not emphasis, nor `|` the edge of a cell, and `\\[` is not an
    escaped bracket.  Every place in the text stays where it was."""
    if not maths:
        return text
    pieces: list[str] = []
    at = 0
    for math in maths:
        pieces.append(text[at : math.start])
        pieces.append(re.sub(r"\S", "x", text[math.start : math.end]))
        at = math.end
    pieces.append(text[at:])
    return "".join(pieces)


def _chunk_marks(text: str, open_end: bool) -> Iterator[Mark]:
    """The marks of one chunk of a message."""
    closed = _closed(text) if open_end else text
    maths = [m for m in find_math(closed) if m.end <= len(text)]
    source = _masked(closed, maths)
    try:
        blocks = parse(source)
    except Exception:  # noqa: BLE001 - a text that the parser fails on is drawn as it is
        return
    lines = source[: len(text)].split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    drawn = _Drawn(lines, starts, text, maths)
    # A name on the last line of a message that is still arriving may not
    # have ended: it is not a file's name until its line has (M5).
    drawn.names_from = len(lines) if open_end else len(lines) + 1
    for block in blocks:
        drawn.block(block, ())
    drawn.math()
    yield from drawn.finish()


class _Drawn:
    """The marks of one chunk, as its blocks are walked.  LINES are those of
    the text that was parsed, in which maths is masked; TEXT is the chunk as
    it was written."""

    def __init__(self, lines: list[str], starts: list[int], text: str, maths: list[Math]) -> None:
        self.lines = lines
        self.starts = starts
        self.source = text
        self.maths = maths
        self.tables: list[tuple[int, int]] = []  # where the tables are, as (start, end)
        self.marks: list[Mark] = []
        # For each line that has text in a paragraph or a heading: where
        # that text is, as (start, end) in the line, and what replaces a
        # piece whose text is not that of the source (an entity).
        self.covered: dict[int, list[tuple[int, int]]] = {}
        self.heading_lines: set[int] = set()
        # The lines from which a name is not marked as a file's.
        self.names_from = len(lines) + 1

    def pos(self, line: int, offset: int) -> int:
        return self.starts[line - 1] + offset

    def text_of(self, line: int) -> str:
        return self.lines[line - 1] if 0 < line <= len(self.lines) else ""

    # -- blocks ---------------------------------------------------------------------

    def block(self, block: dict[str, Any], faces: tuple[str, ...]) -> None:
        kind = block["t"]
        if kind in ("p", "heading"):
            if kind == "heading":
                self.heading_lines.add(block["line"])
                faces = (*faces, FACE_HEADING)
            self.inlines(block["c"], faces, None)
            if kind == "heading":
                self.underline(block)
        elif kind == "quote":
            for child in block["c"]:
                self.block(child, (*faces, FACE_QUOTE))
        elif kind == "list":
            for item in block["c"]:
                for child in item["c"]:
                    self.block(child, faces)
        elif kind == "code":
            self.code(block)
        elif kind == "rule":
            line = block["line"]
            body = self.text_of(line)
            if body.strip():
                start = self.pos(line, 0)
                self.marks.append(
                    (
                        start,
                        start + len(body),
                        {"invisible": True, "before_text": RULE, "face": FACE_MARK},
                    )
                )
        elif kind == "table":
            self.table(block)
        elif kind == "html":
            count = len(block["text"].split("\n")) if block["text"] else 1
            self.literal(range(block["line"], block["line"] + count))
        # HTML and front matter are left as they were written.

    def literal(self, lines: range, typeset: bool | None = None) -> None:
        """LINES are left as they were written, in a font of fixed widths:
        for the frontends that do not typeset if TYPESET is false."""
        for line in lines:
            if line <= len(self.lines):
                start = self.pos(line, 0)
                props: dict[str, Any] = {"line": {"face": FACE_LITERAL}}
                if typeset is not None:
                    props["typeset"] = typeset
                self.marks.append((start, start, props))

    def hide_line(self, line: int) -> None:
        """LINE is not shown by a frontend that typesets: an object on a
        line above stands for it."""
        start = self.pos(line, 0)
        self.marks.append((start, start, {"line": {"hidden": True}, "typeset": True}))

    def table(self, block: dict[str, Any]) -> None:
        """A table (M12).  A frontend that typesets it is given the table,
        cell by cell, as an object in the place of its first line, and its
        other lines are hidden.  The others are shown its lines as they
        were written, in a font of fixed widths, so that its columns line
        up."""
        rows: list[dict[str, Any]] = block.get("rows") or []
        first: int = block["line"]
        last: int = rows[-1]["line"] if rows else first + 1
        last = min(last, len(self.lines))
        self.literal(range(first, last + 1), typeset=False)
        head = cast("list[Any]", block.get("head") or [])
        cells = [[self.cell(c) for c in head]]
        cells += [[self.cell(c) for c in cast("list[Any]", row["c"])] for row in rows]
        table = {"align": list(block.get("align") or []), "rows": cells}
        start = self.pos(first, 0)
        end = start + len(self.text_of(first))
        self.tables.append((start, self.pos(last, len(self.text_of(last)))))
        self.marks.append((start, end, {"display": {"table": table}, "typeset": True}))
        for line in range(first + 1, last + 1):
            self.hide_line(line)

    def cell(self, nodes: list[Any]) -> list[Any]:
        """The pieces of a cell of a table: `[text, faces]`, with a third
        item `{"command", "title"}` for a link, or `{"math": tex}`."""
        pieces: list[Any] = []
        self.cell_pieces(nodes, (), None, pieces)
        return pieces

    def cell_pieces(
        self, nodes: list[Any], faces: tuple[str, ...], link: str | None, out: list[Any]
    ) -> None:
        for node in nodes:
            kind = node[0]
            if kind == "t":
                self.cell_text(node, faces, link, out)
            elif kind in _INLINE_FACES:
                self.cell_pieces(node[1], (*faces, _INLINE_FACES[kind]), link, out)
            elif kind == "a":
                self.cell_pieces(node[3], (*faces, FACE_LINK), str(node[1]), out)
            elif kind == "img":
                out.append([f"[{node[2] or 'picture'}]", [*faces, FACE_LINK]])

    def cell_text(
        self, node: list[Any], faces: tuple[str, ...], link: str | None, out: list[Any]
    ) -> None:
        """A piece of text in a cell.  What of it is maths, masked when the
        cell was parsed, is the maths."""
        text, line, offset = node[1], node[2], node[3]
        action = {"command": ["browse_url", link], "title": link} if link else None

        def add(shown: str) -> None:
            if shown:
                piece: list[Any] = [shown, [*faces, FACE_CLICKABLE] if link else list(faces)]
                if action:
                    piece.append(action)
                out.append(piece)

        if not 0 < line <= len(self.lines):
            add(text)
            return
        start = self.pos(line, offset)
        end = start + len(text)
        inside = [m for m in self.maths if m.start < end and m.end > start]
        if not inside or not self.text_of(line).startswith(text, offset):
            add(text)
            return
        at = start
        for math in inside:
            add(self.source[at : max(at, math.start)])
            if math.start >= start:
                out.append({"math": math.tex})
            at = max(at, math.end)
        add(self.source[at:end])

    def math(self) -> None:
        """Maths in TeX (M13).  A frontend that typesets it is given an
        object in its place.  Maths over several lines is an object on its
        first line, and its other lines are hidden, but for a line that has
        text after the maths."""
        for math in self.maths:
            if any(start <= math.start < end for start, end in self.tables):
                continue  # in a cell of a table, which has it
            first = bisect.bisect_right(self.starts, math.start)
            last = bisect.bisect_right(self.starts, math.end - 1)
            shown: dict[str, Any] = {"math": math.tex}
            if math.block:
                shown["block"] = True
            if first == last:
                self.marks.append((math.start, math.end, {"display": shown, "typeset": True}))
                continue
            line_end = self.pos(first, len(self.text_of(first)))
            self.marks.append((math.start, line_end, {"display": shown, "typeset": True}))
            for line in range(first + 1, last):
                self.hide_line(line)
            start = self.pos(last, 0)
            if self.text_of(last)[math.end - start :].strip():
                self.marks.append((start, math.end, {"invisible": True, "typeset": True}))
            else:
                self.hide_line(last)

    def underline(self, block: dict[str, Any]) -> None:
        """Hide the line under a heading that is made by underlining it."""
        lines = {line for line, _ in self.covered.items() if line >= block["line"]}
        after = max(lines, default=block["line"]) + 1
        body = self.text_of(after)
        if _SETEXT.match(body):
            start = self.pos(after, 0)
            self.marks.append((start, start + len(body), {"invisible": True}))

    def code(self, block: dict[str, Any]) -> None:
        """A code block: its lines have a ground of their own, and the fences
        around it are hidden, but for the name of its language."""
        first, opening = block["first"], block["line"]
        count = len(block["text"].split("\n")) if block["text"] else 0
        rows = list(range(first, first + count))
        if opening < first:  # fenced: the line that opens it is above its text
            rows.insert(0, opening)
            body = self.text_of(opening)
            fence = _FENCE.match(body)
            if fence:
                start = self.pos(opening, 0)
                lang = body[fence.end() :].strip()
                self.marks.append((start, start + fence.end(), {"invisible": True}))
                if lang:
                    at = body.index(lang, fence.end())
                    self.marks.append((start + at, start + at + len(lang), {"face": FACE_MARK}))
            closing = first + count
            fence = _FENCE.match(self.text_of(closing))
            if fence and not self.text_of(closing)[fence.end() :].strip():
                rows.append(closing)
                start = self.pos(closing, 0)
                self.marks.append((start, start + len(self.text_of(closing)), {"invisible": True}))
        for line in rows:
            if line <= len(self.lines):
                start = self.pos(line, 0)
                self.marks.append((start, start, {"line": {"face": FACE_CODE_BLOCK}}))

    # -- inlines --------------------------------------------------------------------

    def inlines(self, nodes: list[Any], faces: tuple[str, ...], link: str | None) -> None:
        for node in nodes:
            kind = node[0]
            if kind == "t":
                self.text(node, faces, link)
            elif kind == "code":
                self.inlines(node[1], (*faces, FACE_CODE), link)
                if link is None:
                    self.file_name(node[1])
            elif kind == "strong":
                self.inlines(node[1], (*faces, FACE_STRONG), link)
            elif kind == "em":
                self.inlines(node[1], (*faces, FACE_EM), link)
            elif kind == "del":
                self.inlines(node[1], (*faces, FACE_DEL), link)
            elif kind == "a":
                self.inlines(node[3], (*faces, FACE_LINK), str(node[1]))
            elif kind == "img":
                # A picture is not drawn here: its description stands for it.
                line, offset = node[4], node[5]
                if 0 < line <= len(self.lines) and offset <= len(self.text_of(line)):
                    self.covered.setdefault(line, []).append((offset, offset))
                    at = self.pos(line, offset)
                    said = node[2] or "picture"
                    self.marks.append((at, at, {"before_text": f"[{said}]", "face": FACE_LINK}))

    def file_name(self, nodes: list[Any]) -> None:
        """Mark the code of NODES as a name that may be a file's, if it is in
        one piece of one line and looks like one (`filelinks.target`)."""
        if len(nodes) != 1 or nodes[0][0] != "t":
            return
        name, line, offset = nodes[0][1], nodes[0][2], nodes[0][3]
        if not 0 < line < self.names_from or not self.text_of(line).startswith(name, offset):
            return
        if filelinks.target(name) is not None:
            start = self.pos(line, offset)
            self.marks.append((start, start + len(name), {filelinks.FILE: name}))

    def text(self, node: list[Any], faces: tuple[str, ...], link: str | None) -> None:
        text, line, offset = node[1], node[2], node[3]
        if text == "\n" or not 0 < line <= len(self.lines):
            return
        body = self.text_of(line)
        if offset >= len(body):
            return  # the space that joins two lines of code, at the end of the first
        start = self.pos(line, offset)
        if body.startswith(text, offset):
            end = offset + len(text)
            props: list[dict[str, Any]] = []
        else:
            # An entity, such as `&copy;`: what it stands for is drawn in its place.
            entity = _ENTITY.match(body, offset)
            if entity is None:
                return
            end = entity.end()
            props = [{"invisible": True, "before_text": text}]
        self.covered.setdefault(line, []).append((offset, end))
        stop = self.pos(line, end)
        for extra in props:
            self.marks.append((start, stop, {**extra, **({"face": faces[-1]} if faces else {})}))
        for face in faces:
            self.marks.append((start, stop, {"face": face}))
        if link is not None:
            # The pointer over a link is a hand (doc/ACP.md 10.7, M5).
            followed: dict[str, Any] = {"help": link, "face": FACE_CLICKABLE}
            # An address that is a file's name opens the file, if there is one.
            name = unquote(link)
            if line < self.names_from and filelinks.target(name) is not None:
                followed[filelinks.FILE] = name
            self.marks.append((start, stop, followed))

    # -- what is hidden -------------------------------------------------------------

    def finish(self) -> Iterator[Mark]:
        """The marks, with what hides the markup of each line that has text:
        the markup before its text, between its pieces and after them."""
        for line, pieces in self.covered.items():
            pieces.sort()
            body = self.text_of(line)
            base = self.pos(line, 0)
            first = pieces[0][0]
            self.prefix(line, body[:first], base)
            at = first
            for start, end in pieces:
                if start > at:
                    self.hide(base, body, at, start)
                at = max(at, end)
            self.hide(base, body, at, len(body))
        return iter(sorted(self.marks, key=lambda mark: (mark[0], mark[1])))

    def hide(self, base: int, body: str, start: int, end: int) -> None:
        """Hide what is from START to END of a line, which is markup.  Space
        and nothing else, such as the two spaces that break a line, shows
        nothing, so no span is made for it."""
        if body[start:end].strip():
            self.marks.append((base + start, base + end, {"invisible": True}))

    def prefix(self, line: int, prefix: str, base: int) -> None:
        """What is before the text of LINE: the space that indents it is
        kept, a quote's mark is a bar, a list's mark is a bullet and its
        number is kept, a task's box is drawn as one, and a heading's marks
        and the markup that opens the text are hidden."""
        at = 0
        while at < len(prefix):
            ch = prefix[at]
            if ch in " \t":
                at += 1
                continue
            if ch == ">":  # text is never before its own markup, so this is a quote's
                self.marks.append(
                    (
                        base + at,
                        base + at + 1,
                        {"invisible": True, "before_text": QUOTE_BAR, "face": FACE_MARK},
                    )
                )
                at += 1
                continue
            bullet = _BULLET_MARK.match(prefix, at)
            if bullet:
                # The item of a task list has its box, and no bullet as well.
                after = prefix[bullet.end() :]
                box = bullet.end() + len(after) - len(after.lstrip(" \t"))
                if _TASK_MARK.match(prefix, box):
                    # The item of a task list has its box, and no bullet as well.
                    self.marks.append((base + at, base + box, {"invisible": True}))
                    at = box
                    continue
                drawn = {"invisible": True, "before_text": BULLET, "face": FACE_MARK}
                self.marks.append((base + at, base + at + 1, drawn))
                at = bullet.end()
                continue
            ordered = _ORDERED_MARK.match(prefix, at)
            if ordered:
                self.marks.append((base + at, base + ordered.end(), {"face": FACE_MARK}))
                at = ordered.end()
                continue
            task = _TASK_MARK.match(prefix, at)
            if task:
                box = TASK[task.group(1)]
                self.marks.append(
                    (
                        base + at,
                        base + task.end(),
                        {"invisible": True, "before_text": box, "face": FACE_MARK},
                    )
                )
                at = task.end()
                continue
            heading = _HEADING_MARK.match(prefix, at) if line in self.heading_lines else None
            if heading:
                self.marks.append((base + at, base + heading.end(), {"invisible": True}))
                at = heading.end()
                continue
            # The markup that opens the text, such as `**` or `[`.
            self.marks.append((base + at, base + len(prefix), {"invisible": True}))
            return
