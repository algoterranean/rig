"""A debug adapter for the tests (doc/DEBUG.md 11): it answers what its
script says, and writes down what it was sent.

    python fake_adapter.py SCRIPT.json [--listen PORT]

With `--listen` it speaks on a connection to PORT of this machine, and not
on its standard streams.  The script is read again for every message, so a
test can change it while the adapter runs.  Its keys, all optional:

    capabilities   the body of the answer to `initialize`
    answers        command -> the body of the answer to a request of it.  A
                   list is given one item at a time, and its last item
                   again after that.  A table with the key "$by" is asked by
                   the argument that "$by" names: {"$by": "frameId", "1": ...}
    errors         command -> the message of the failure that it gets instead
    ignore         commands that are never answered
    hold           command -> the command whose answer its own answer waits for
    delay          command -> seconds to wait before one of it is answered.
                   The requests that come meanwhile are answered first.  A
                   table with the key "$by" gives the seconds by an argument,
                   as for `answers`
    after          command -> messages to send once one of it has been answered
    die_on         a command whose arrival ends the process, with status 3
    stderr         text to write to standard error at the start
    record         a file that gets a line of JSON for each message received

A message of `after` is {"event": NAME, "body": ...} or
{"request": COMMAND, "arguments": ...}.

Nothing of Rig is imported here.
"""

from __future__ import annotations

import json
import socket
import sys
import threading
from typing import Any


class Stream:
    def __init__(self, reader: Any, writer: Any) -> None:
        self.reader = reader
        self.writer = writer
        self.seq = 0
        self.lock = threading.Lock()

    def read(self) -> Any:
        length = None
        while True:
            line = self.reader.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                break
            name, _, value = line.partition(b":")
            if name.lower() == b"content-length":
                length = int(value)
        if length is None:
            return None
        return json.loads(self.reader.read(length))

    def write(self, message: dict[str, Any]) -> None:
        with self.lock:  # an answer that was delayed is written by another thread
            self.seq += 1
            body = json.dumps({"seq": self.seq, **message}).encode("utf-8")
            self.writer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
            self.writer.flush()


def load(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def answer_for(script: dict[str, Any], message: dict[str, Any], counts: dict[str, int]) -> Any:
    command = message["command"]
    if command == "initialize":
        return script.get("capabilities", {})
    found = script.get("answers", {}).get(command, {})
    if isinstance(found, list):
        index = min(counts.get(command, 0), len(found) - 1)
        counts[command] = counts.get(command, 0) + 1
        return found[index] if found else {}
    if isinstance(found, dict) and "$by" in found:
        key = str((message.get("arguments") or {}).get(found["$by"]))
        return found.get(key, {})
    return found


def main() -> None:
    path = sys.argv[1]
    if "--listen" in sys.argv:
        port = int(sys.argv[sys.argv.index("--listen") + 1])
        server = socket.create_server(("127.0.0.1", port))
        print(f"listening on {port}", flush=True)
        connection, _ = server.accept()
        stream = Stream(connection.makefile("rb"), connection.makefile("wb"))
    else:
        stream = Stream(sys.stdin.buffer, sys.stdout.buffer)
    script = load(path)
    if script.get("stderr"):
        sys.stderr.write(script["stderr"])
        sys.stderr.flush()
    counts: dict[str, int] = {}
    held: dict[str, list[dict[str, Any]]] = {}  # by the command that lets them go
    while True:
        message = stream.read()
        if message is None:
            return
        script = load(path)
        if script.get("record"):
            with open(script["record"], "a", encoding="utf-8") as record:
                record.write(json.dumps(message) + "\n")
        if message.get("type") != "request":
            continue
        command = message["command"]
        if command == script.get("die_on"):
            sys.stderr.write("the fake adapter was told to die\n")
            sys.stderr.flush()
            sys.exit(3)
        if command in script.get("ignore", []):
            continue
        response: dict[str, Any] = {
            "type": "response",
            "request_seq": message["seq"],
            "command": command,
            "success": True,
        }
        error = script.get("errors", {}).get(command)
        if error is not None:
            response.update(success=False, message=error)
        else:
            response["body"] = answer_for(script, message, counts)
        sending = [response]
        for extra in script.get("after", {}).get(command, []):
            if "event" in extra:
                sending.append(
                    {"type": "event", "event": extra["event"], "body": extra.get("body", {})}
                )
            else:
                sending.append(
                    {
                        "type": "request",
                        "command": extra["request"],
                        "arguments": extra.get("arguments", {}),
                    }
                )
        waits_for = script.get("hold", {}).get(command)
        if waits_for is not None:
            held.setdefault(waits_for, []).extend(sending)
            continue
        sending += held.pop(command, [])
        delay = script.get("delay", {}).get(command, 0)
        if isinstance(delay, dict):
            delay = delay.get(str((message.get("arguments") or {}).get(delay["$by"])), 0)
        if delay:

            def later(messages: list[dict[str, Any]] = sending) -> None:
                for each in messages:
                    stream.write(each)

            threading.Timer(delay, later).start()
            continue
        for each in sending:
            stream.write(each)
        if command == "disconnect":
            return


if __name__ == "__main__":
    main()
