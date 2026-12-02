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
