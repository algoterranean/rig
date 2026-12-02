"""Frames of the Language Server Protocol (doc/LSP.md 3.1).

A frame is a header that gives the length of its body in bytes, a blank
line, and the body, which is JSON in UTF-8.  Nothing here knows of a process
or of an editor.
"""

from __future__ import annotations

import json
from typing import Any

SEPARATOR = b"\r\n\r\n"
MAX_HEADER = 8192  # bytes of header without a blank line before it is given up
MAX_BODY = 1 << 30


class FramingError(ValueError):
    """What arrived is not a frame.  `messages` are those that were complete
    before it, which are still good."""

    def __init__(self, text: str, messages: list[Any] | None = None) -> None:
        super().__init__(text)
        self.messages: list[Any] = messages or []


def encode(message: Any) -> bytes:
    """The bytes of one frame that holds MESSAGE."""
    # Escaped to ASCII: text that holds half of a surrogate pair cannot be
    # written as UTF-8, and it can be written as an escape.
    body = json.dumps(message, separators=(",", ":")).encode("ascii")
    return b"Content-Length: %d\r\n\r\n%b" % (len(body), body)


def _length(header: bytes) -> int:
    """The length that the lines of HEADER give for the body."""
    for line in header.split(b"\r\n"):
        name, colon, value = line.partition(b":")
        if not colon:
            raise FramingError(f"a header line without a colon: {line[:60]!r}")
        if name.strip().lower() == b"content-length":
            try:
                length = int(value.strip())
            except ValueError:
                raise FramingError(f"a length that is not a number: {value[:60]!r}") from None
            if not 0 <= length <= MAX_BODY:
                raise FramingError(f"a length out of range: {length}")
            return length
    raise FramingError("a header without Content-Length")


class Decoder:
    """Takes bytes as they arrive and gives the messages that are complete."""

    def __init__(self) -> None:
        self._data = bytearray()
        self._length: int | None = None  # of the body awaited, once its header is read

    def feed(self, data: bytes) -> list[Any]:
        """The messages that DATA completes, in order.  A frame may come in
        several pieces, and several frames in one."""
        self._data += data
        found: list[Any] = []
        while True:
            if self._length is None:
                end = self._data.find(SEPARATOR)
                if end < 0:
                    if len(self._data) > MAX_HEADER:
                        raise FramingError("no end to the header", found)
                    break
                try:
                    self._length = _length(bytes(self._data[:end]))
                except FramingError as exc:
                    exc.messages = found
                    raise
                del self._data[: end + len(SEPARATOR)]
            if len(self._data) < self._length:
                break
            body = bytes(self._data[: self._length])
            del self._data[: self._length]
            self._length = None
            try:
                found.append(json.loads(body))
            except ValueError as exc:
                raise FramingError(f"a body that is not JSON: {exc}", found) from None
        return found
