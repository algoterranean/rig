"""The Markdown of an agent's message, drawn in its conversation (doc/ACP.md 10.7).

The text of a message stays in the buffer as the agent wrote it, so that it
is copied, searched and saved as Markdown.  What this module gives is what is
laid over that text: the marks that say how it is drawn.  The markup is
hidden, a list's mark is drawn as a bullet and a quote's as a bar, and what
the markup marked is drawn in a face: bold, italic, struck out, code, a
heading or a link.  A table, HTML and anything else that this does not know
are left as they were written.

`marks(text)` is a pure function of the text.  Its marks are
`(start, end, properties)` in that text, with the properties of a span
(ENGINE 5.4): `face`, `invisible`, `before_text` and `line`.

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

import re
from collections.abc import Iterator
from typing import Any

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
# that a table's columns line up (doc/ACP.md 10.8).
FACE_LITERAL = "agent-literal"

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


def _chunk_marks(text: str, open_end: bool) -> Iterator[Mark]:
    """The marks of one chunk of a message."""
    source = _closed(text) if open_end else text
    try:
        blocks = parse(source)
    except Exception:  # noqa: BLE001 - a text that the parser fails on is drawn as it is
        return
    lines = text.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    drawn = _Drawn(lines, starts)
    for block in blocks:
        drawn.block(block, ())
    yield from drawn.finish()


class _Drawn:
    """The marks of one chunk, as its blocks are walked."""

    def __init__(self, lines: list[str], starts: list[int]) -> None:
        self.lines = lines
        self.starts = starts
        self.marks: list[Mark] = []
        # For each line that has text in a paragraph or a heading: where
        # that text is, as (start, end) in the line, and what replaces a
        # piece whose text is not that of the source (an entity).
        self.covered: dict[int, list[tuple[int, int]]] = {}
        self.heading_lines: set[int] = set()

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
            rows: list[dict[str, Any]] = block.get("rows") or []
            last: int = rows[-1]["line"] if rows else block["line"] + 1
            self.literal(range(block["line"], last + 1))
        elif kind == "html":
            count = len(block["text"].split("\n")) if block["text"] else 1
            self.literal(range(block["line"], block["line"] + count))
        # A table, HTML and front matter are left as they were written.

    def literal(self, lines: range) -> None:
        """LINES are left as they were written, in a font of fixed widths."""
        for line in lines:
            if line <= len(self.lines):
                start = self.pos(line, 0)
                self.marks.append((start, start, {"line": {"face": FACE_LITERAL}}))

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
            self.marks.append((start, stop, {"help": link, "face": FACE_CLICKABLE}))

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
