"""The MCP server that an agent starts for Rig's buffer tools (doc/ACP.md 28.2).

Rig names this program in the list of MCP servers of a session.  The agent
starts it and speaks the Model Context Protocol to it: one JSON message to a
line, on the program's input and output.  The program holds no tool.  It
adds the token of its session to each request, sends the request as one line
to Rig's socket for these tools, and writes the line that answers it.  A
notification needs no answer, so it is not sent on.

With no socket, or with one that does not answer within `LIMIT` seconds, the
program answers the request with an error itself, so that the agent is never
left waiting.

The agent runs this file by its path (`rig.agent.tools.command`), and not
with `-m`, so that the package `rig` is not imported: that import is the
whole editor.  For the same reason this file imports nothing from `rig`.
"""

import json
import os
import socket
import sys
import time

SOCKET = "RIG_MCP_SOCKET"
TOKEN = "RIG_MCP_TOKEN"
LIMIT = 60.0  # seconds that the socket is given for one request
MOST = 1 << 26  # bytes of one message, in either direction
INTERNAL_ERROR = -32603  # of JSON-RPC


def request_of(line: bytes) -> dict[str, object] | None:
    """The request that LINE holds.  None if LINE is not a JSON object, or
    is a notification or an answer, which have no `id` or no `method`."""
    try:
        found: object = json.loads(line) if line.strip() else None
    except ValueError:
        return None
    if not isinstance(found, dict) or "id" not in found or "method" not in found:
        return None
    return found  # pyright: ignore[reportUnknownVariableType]


def failure(ident: object, text: str) -> dict[str, object]:
    """The answer to the request IDENT that says that it failed."""
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": INTERNAL_ERROR, "message": text}}


def exchange(path: str, line: bytes, limit: float = LIMIT) -> bytes:
    """Send LINE to the socket at PATH and give the line that it answers
    with, without its end.  Raises OSError if that takes more than LIMIT
    seconds in all, or cannot be done."""
    deadline = time.monotonic() + limit

    def left() -> float:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        return remaining

    pieces: list[bytes] = []
    size = 0
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(left())
        sock.connect(path)
        sock.settimeout(left())
        sock.sendall(line)
        while size < MOST:
            sock.settimeout(left())
            chunk = sock.recv(1 << 16)
            if not chunk:
                break
            pieces.append(chunk)
            size += len(chunk)
            if b"\n" in chunk:
                break
    return b"".join(pieces).split(b"\n", 1)[0]


def answer(path: str, token: str, request: dict[str, object]) -> dict[str, object]:
    """What the socket at PATH answers to REQUEST for the session of TOKEN,
    or an error of this program's if it answers nothing."""
    ident = request.get("id")
    if not path:
        return failure(ident, "Rig's tools are not available: this program was not started by Rig")
    line = json.dumps({"token": token, "request": request}).encode() + b"\n"
    try:
        found: object = json.loads(exchange(path, line))
    except OSError, ValueError:
        found = None
    if not isinstance(found, dict):
        return failure(ident, "Rig did not answer: the session may have ended")
    return found  # pyright: ignore[reportUnknownVariableType]


def main() -> None:
    path = os.environ.get(SOCKET, "")
    token = os.environ.get(TOKEN, "")
    for line in sys.stdin.buffer:
        request = request_of(line)
        if request is None:
            continue
        sys.stdout.buffer.write(json.dumps(answer(path, token, request)).encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt, BrokenPipeError:
        pass  # the agent has gone
