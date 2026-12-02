"""A language server for the tests (doc/LSP.md 11): it answers what its
script says, and writes down what it was sent.

    python fake_server.py SCRIPT.json

The script is read again for every message, so a test can change it while
the server runs.  Its keys, all optional:

    capabilities   what `initialize` answers
    answers        method -> the result of a request of that method
    errors         method -> the error {"code", "message"} that it gets instead
    ignore         methods that are never answered
    delay          method -> seconds to wait before one of that method is answered
    after          method -> messages to send once one of that method has come
    die_on         a method whose arrival ends the process, with status 3
    stderr         text to write to standard error at the start
    record         a file that gets a line of JSON for each message received

In an answer or a message, the string "$uri" stands for the URI of the
document that the message in hand was about.  The server keeps the text of
each open document, applying the changes it is sent, and writes the text
after each change to the record as {"document", "version", "text"}.

Nothing of Rig is imported here: the arithmetic of positions is done again,
so that the two can disagree.
"""

from __future__ import annotations

import json
import sys
import time
from typing import Any


def read_message(stream: Any) -> Any:
    length = None
    while True:
        line = stream.readline()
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
    return json.loads(stream.read(length))


def write_message(message: Any) -> None:
    body = json.dumps(message).encode("utf-8")
    sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
    sys.stdout.buffer.flush()


def offset_of(text: str, position: dict[str, int], encoding: str) -> int:
    """The index in TEXT of POSITION, counted as ENCODING says."""
    lines = text.split("\n")
    line = position["line"]
    if line >= len(lines):
        return len(text)
    start = sum(len(part) + 1 for part in lines[:line])
    here = lines[line]
    if encoding == "utf-32":
        return start + min(position["character"], len(here))
    units = 0
    for index, ch in enumerate(here):
        if units >= position["character"]:
            return start + index
        units += len(ch.encode("utf-16-le")) // 2
    return start + len(here)


def substitute(value: Any, uri: str) -> Any:
    if value == "$uri":
        return uri
    if isinstance(value, dict):
        return {key: substitute(item, uri) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, uri) for item in value]
    return value


def main() -> None:
    path = sys.argv[1]
    documents: dict[str, str] = {}
    encoding = "utf-16"
    started = False
    next_id = 1000
    while True:
        message = read_message(sys.stdin.buffer)
        if message is None:
            break
        with open(path, encoding="utf-8") as handle:
            script = json.load(handle)
        if not started:
            started = True
            if script.get("stderr"):
                sys.stderr.write(script["stderr"])
                sys.stderr.flush()
        record = script.get("record")

        def note(entry: Any, record: Any = record) -> None:
            if record:
                with open(record, "a", encoding="utf-8") as out:
                    out.write(json.dumps(entry) + "\n")

        note(message)
        method = message.get("method")
        params = message.get("params") or {}
        document = params.get("textDocument") if isinstance(params, dict) else None
        uri = document.get("uri", "") if isinstance(document, dict) else ""
        if method is not None and method == script.get("die_on"):
            sys.exit(3)
        if method == "textDocument/didOpen":
            documents[uri] = document["text"]
            note({"document": uri, "version": document["version"], "text": documents[uri]})
        elif method == "textDocument/didChange":
            text = documents.get(uri, "")
            for change in params["contentChanges"]:
                if "range" in change:
                    start = offset_of(text, change["range"]["start"], encoding)
                    end = offset_of(text, change["range"]["end"], encoding)
                    text = text[:start] + change["text"] + text[end:]
                else:
                    text = change["text"]
            documents[uri] = text
            note({"document": uri, "version": document["version"], "text": text})
        elif method == "textDocument/didClose":
            documents.pop(uri, None)
        if method in script.get("delay", {}):
            time.sleep(script["delay"][method])
        if method is not None and "id" in message and method not in script.get("ignore", []):
            reply: dict[str, Any] = {"jsonrpc": "2.0", "id": message["id"]}
            if method in script.get("errors", {}):
                reply["error"] = script["errors"][method]
            elif method == "initialize":
                capabilities = script.get("capabilities", {"textDocumentSync": 2})
                offered = params.get("capabilities", {}).get("general", {}).get("positionEncodings")
                wanted = capabilities.get("positionEncoding")
                if wanted and offered and wanted in offered:
                    encoding = wanted
                reply["result"] = {"capabilities": capabilities}
            else:
                reply["result"] = substitute(script.get("answers", {}).get(method), uri)
            write_message(reply)
        for extra in script.get("after", {}).get(method, []) if method else []:
            extra = substitute(extra, uri)
            if extra.get("id") == "$next":
                next_id += 1
                extra["id"] = next_id
            write_message({"jsonrpc": "2.0", **extra})
        if method == "exit":
            break


if __name__ == "__main__":
    main()
