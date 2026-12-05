"""The program that a vendor's hook runs (doc/ACP.md 15.2).

A vendor's agent that runs in the terminal panel runs this program at an
event: a prompt, a question, the end of a turn.  The agent writes the event
to the program's input as JSON.  The program adds the token of its terminal
session, sends one line to Rig's socket for hooks, prints what the answer
asks it to print, and exits with status 0.

It decides nothing for the agent, and it never holds one up: with no socket,
or with one that does not answer within `LIMIT` seconds, it prints nothing
and exits with status 0.  So hooks that are installed for all of a user's
sessions do nothing in a session that Rig did not start.

The agent runs this file by its path (`rig.agent.hooks.command`), and not
with `-m`, so that the package `rig` is not imported: that import is the
whole editor, and takes several times as long as this program does.  For
the same reason this file imports nothing from `rig`.
"""

import json
import os
import socket
import sys
import time

SOCKET = "RIG_AGENT_SOCKET"
TOKEN = "RIG_AGENT_TOKEN"
LIMIT = 2.0  # seconds that the socket is given, for everything
MOST = 1 << 20  # bytes of an answer that are read


def message(token: str, data: bytes) -> bytes | None:
    """The line that is sent for a hook whose input was DATA, or None if
    the input is not a JSON object.  No input is an empty object."""
    try:
        report: object = json.loads(data) if data.strip() else {}
    except ValueError:
        return None
    if not isinstance(report, dict):
        return None
    return json.dumps({"token": token, "report": report}).encode() + b"\n"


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

    answer = b""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(left())
        sock.connect(path)
        sock.settimeout(left())
        sock.sendall(line)
        while b"\n" not in answer and len(answer) < MOST:
            sock.settimeout(left())
            chunk = sock.recv(65536)
            if not chunk:
                break
            answer += chunk
    return answer.split(b"\n", 1)[0]


def shown(answer: bytes) -> str:
    """What ANSWER asks the program to print: the text of its `print`."""
    try:
        found: object = json.loads(answer) if answer.strip() else {}
    except ValueError:
        return ""
    if not isinstance(found, dict):
        return ""
    text: object = found.get("print")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    return text if isinstance(text, str) else ""


def main() -> None:
    path = os.environ.get(SOCKET)
    if not path:
        return
    line = message(os.environ.get(TOKEN, ""), sys.stdin.buffer.read())
    if line is None:
        return
    text = shown(exchange(path, line))
    if text:
        sys.stdout.buffer.write(text.encode() + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    # Whatever goes wrong, the agent sees a hook that said nothing.
    try:
        main()
    except BaseException:  # noqa: BLE001
        pass
    # Nothing that the interpreter does as it stops can change the status.
    os._exit(0)
