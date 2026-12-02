"""Positions of the Language Server Protocol (doc/LSP.md 3.4).

A position is a line, counted from 0, and a count of units into the line.
What a unit is depends on the encoding that the server and the client agreed
on: a code point with "utf-32", and a UTF-16 code unit with "utf-16", where a
character outside the Basic Multilingual Plane counts as two.  A buffer
counts in code points, and its lines from 1.

The functions of the first part take strings and are pure.  Those of the
second part take anything that has the line methods of a buffer.
"""

from __future__ import annotations

from typing import Any

UTF16 = "utf-16"
UTF32 = "utf-32"
ENCODINGS = (UTF32, UTF16)  # in the order in which they are asked for

Position = dict[str, int]
Range = dict[str, Position]


def units(text: str, encoding: str = UTF16) -> int:
    """The length of TEXT in units."""
    if encoding == UTF32 or text.isascii():
        return len(text)
    return len(text) + sum(1 for ch in text if ch > "￿")


def to_units(line: str, offset: int, encoding: str = UTF16) -> int:
    """The units before the character OFFSET code points into LINE."""
    return units(line[: max(0, offset)], encoding)


def from_units(line: str, count: int, encoding: str = UTF16) -> int:
    """The offset in code points of the character COUNT units into LINE.  A
    count inside a character is the start of that character, and one past
    the end of the line is the end of the line."""
    if count <= 0:
        return 0
    if encoding == UTF32 or line.isascii():
        return min(count, len(line))
    used = 0
    for index, ch in enumerate(line):
        used += 2 if ch > "￿" else 1
        if used > count:
            return index
    return len(line)


def change_range(line: int, before: str, removed: str, encoding: str = UTF16) -> Range:
    """The range that a change replaced, in the text as it was.

    LINE is the buffer's line that the change began on, BEFORE is the text of
    that line up to the change, and REMOVED is the text that the change took
    out.  None of these is moved by the change itself.
    """
    start = {"line": line - 1, "character": units(before, encoding)}
    newlines = removed.count("\n")
    if newlines == 0:
        end = {"line": line - 1, "character": start["character"] + units(removed, encoding)}
    else:
        last = removed[removed.rfind("\n") + 1 :]
        end = {"line": line - 1 + newlines, "character": units(last, encoding)}
    return {"start": start, "end": end}


# -- with a buffer --------------------------------------------------------------------


def position(buffer: Any, pos: int, encoding: str = UTF16) -> Position:
    """Where POS of BUFFER is, as the protocol says it."""
    line, _ = buffer.line_offset(pos)
    return {"line": line - 1, "character": units(buffer[buffer.line_start(line) : pos], encoding)}


def offset(buffer: Any, where: Any, encoding: str = UTF16) -> int:
    """The position in BUFFER that WHERE, a position of the protocol, names.
    A line past the last is the end of the text."""
    line = int(where.get("line", 0)) + 1
    if line < 1:
        return 0
    if line > buffer.line_count:
        return len(buffer)
    count = int(where.get("character", 0))
    return buffer.line_start(line) + from_units(buffer.line_text(line), count, encoding)


def range_of(buffer: Any, start: int, end: int, encoding: str = UTF16) -> Range:
    return {"start": position(buffer, start, encoding), "end": position(buffer, end, encoding)}


def span(buffer: Any, where: Any, encoding: str = UTF16) -> tuple[int, int]:
    """The start and the end in BUFFER of WHERE, a range of the protocol."""
    start = offset(buffer, where.get("start", {}), encoding)
    end = offset(buffer, where.get("end", {}), encoding)
    return start, max(start, end)


class Then:
    """The places of an answer, in a text that was typed in after the question.

    A server's answer names places in the text as it was when the server was
    asked.  This is made when a question is asked about position POS of
    BUFFER.  While all that has changed since is what was typed at POS, with
    no line break in it, a place of the answer is still a place in the text,
    and `offset` and `span` say which.  After any other change `valid` is
    false, and the places of the answer are not known.
    """

    def __init__(self, buffer: Any, pos: int, encoding: str = UTF16) -> None:
        self.buffer = buffer
        self.encoding = encoding
        # What has been typed since the question is in [start, end).
        self.start = pos
        self.end = pos
        self.valid = True
        buffer.add_listener(self.changed)

    def changed(self, change: Any) -> None:
        """The buffer's listener."""
        if not change.text_changed:
            return
        inside = self.start <= change.start and change.old_end <= self.end
        if self.valid and inside and not change.new_newlines:
            self.end += change.new_end - change.old_end
        else:
            self.close()

    def close(self) -> None:
        """Stop following the buffer: the places are not asked for again."""
        self.valid = False
        self.buffer.remove_listener(self.changed)

    def offset(self, where: Any, *, after: bool) -> int:
        """The position in the buffer of WHERE, a position of the protocol in
        the text as it was.  The place of the question itself is now the end
        of what was typed there if AFTER, and its start if not."""
        buffer = self.buffer
        line, column = buffer.line_offset(self.start)
        if int(where.get("line", 0)) + 1 != line:
            return offset(buffer, where, self.encoding)  # a line that has not changed
        typed = self.end - self.start
        text = buffer.line_text(line)
        was = text[:column] + text[column + typed :]
        found = from_units(was, int(where.get("character", 0)), self.encoding)
        if found > column or (found == column and after):
            found += typed
        return buffer.line_start(line) + found

    def span(self, where: Any, *, typed_inside: bool) -> tuple[int, int]:
        """The start and the end in the buffer of WHERE, a range of the
        protocol in the text as it was.  A range that starts or ends at the
        place of the question has what was typed there in it if TYPED_INSIDE,
        which is so for the range that a candidate replaces, and not for a
        range of an edit to something else."""
        start = self.offset(where.get("start", {}), after=not typed_inside)
        end = self.offset(where.get("end", {}), after=typed_inside)
        return (start, end) if start <= end else (start, start)
