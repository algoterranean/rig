"""One JSON message to a line, which is how ACP is carried over the standard
streams (doc/ACP.md 6.1).

It has the shape of `rig/lsp/framing.py`, so that `rig.transport.Transport`
can be given either.  Nothing here uses a process or an editor.
"""

from __future__ import annotations

import json
from typing import Any

# A message may carry a whole file or an image, so a line may be long.
MAX_LINE = 32 * 1024 * 1024


class FramingError(ValueError):
    """What arrived is not a message.  `messages` are those that were complete
    before it, which are still good."""

    def __init__(self, text: str, messages: list[Any] | None = None) -> None:
        super().__init__(text)
        self.messages: list[Any] = messages or []


def encode(message: Any) -> bytes:
    """MESSAGE as one line of UTF-8, with its line break and none inside it."""
    # `json.dumps` writes a line break inside a string as an escape, and with
    # these separators it writes none between the values.
    text = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        # Half of a surrogate pair cannot be written as UTF-8.  It can be
        # written as an escape.
        data = json.dumps(message, separators=(",", ":")).encode("ascii")
    return data + b"\n"


class Decoder:
    """Takes bytes as they arrive and gives the messages that are complete."""

    def __init__(self, limit: int = MAX_LINE) -> None:
        self.limit = limit
        self._data = bytearray()
        self._searched = 0  # how much of `_data` is known to hold no line break

    def feed(self, data: bytes) -> list[Any]:
        """The messages that DATA completes, in order.  A message may come in
        several pieces, and several messages in one."""
        self._data += data
        found: list[Any] = []
        while True:
            end = self._data.find(b"\n", self._searched)
            if end < 0:
                self._searched = len(self._data)
                if self._searched > self.limit:
                    raise FramingError(f"a line longer than {self.limit} bytes", found)
                break
            line = bytes(self._data[:end])
            del self._data[: end + 1]
            self._searched = 0
            if len(line) > self.limit:
                raise FramingError(f"a line longer than {self.limit} bytes", found)
            if not line.strip():
                continue  # a blank line between two messages says nothing
            try:
                found.append(json.loads(line))
            except ValueError as exc:
                start = line[:60].decode("utf-8", errors="replace")
                raise FramingError(f"a line that is not JSON ({exc}): {start!r}", found) from None
        return found
