"""The scripted agent: a program that speaks ACP on its standard input and
output and plays the script that its argument names (doc/ACP.md 20).

    python tests/acpkit.py plain
    python tests/acpkit.py asks --record FILE

Every automated test of the agent mode uses it, because a vendor's agent
needs an account and uses a plan.  It imports nothing of Rig's, so that it
starts quickly and shows what the client does and not what the client thinks.

A script is a table from a method to the function that handles it, laid
over `BASE`.  A later stage adds its scripts to `SCRIPTS`.  With `--record`
every message that arrives is appended to a file, one to a line, so that a
test can read what the client sent.
"""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

VERSION = "1.2.3"
SESSION = "session-1"

AUTH_REQUIRED = -32000
METHOD_NOT_FOUND = -32601


def command(script: str, *arguments: str) -> tuple[str, ...]:
    """The command line that runs SCRIPT, for a test's profile."""
    return (sys.executable, str(Path(__file__).resolve()), script, *arguments)


class Agent:
    """The agent's end of the connection."""

    def __init__(self, record: str | None = None) -> None:
        self.record = record
        self.client: dict[str, Any] = {}  # the parameters of `initialize`
        self._kept: list[dict[str, Any]] = []  # read while an answer was waited for
        self._next = 0

    def write(self, text: str) -> None:
        sys.stdout.write(text)
        sys.stdout.flush()

    def send(self, message: dict[str, Any]) -> None:
        self.write(json.dumps({"jsonrpc": "2.0", **message}, separators=(",", ":")) + "\n")

    def _line(self) -> dict[str, Any] | None:
        while True:
            line = sys.stdin.readline()
            if not line:
                return None
            if not line.strip():
                continue
            if self.record:
                with open(self.record, "a", encoding="utf-8") as file:
                    file.write(line if line.endswith("\n") else line + "\n")
            return json.loads(line)

    def read(self) -> dict[str, Any] | None:
        """The next message, or None when the input has closed."""
        return self._kept.pop(0) if self._kept else self._line()

    def result(self, request: dict[str, Any], result: Any) -> None:
        self.send({"id": request["id"], "result": result})

    def error(self, request: dict[str, Any], code: int, message: str, data: Any = None) -> None:
        error: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        self.send({"id": request["id"], "error": error})

    def notify(self, method: str, params: Any) -> None:
        self.send({"method": method, "params": params})

    def update(self, update: dict[str, Any], session: str = SESSION) -> None:
        self.notify("session/update", {"sessionId": session, "update": update})

    def ask(self, method: str, params: Any) -> dict[str, Any]:
        """Send a request to the client and wait for its answer, which is
        the whole message.  What arrives before the answer is kept."""
        self._next += 1
        ident = f"agent-{self._next}"
        self.send({"id": ident, "method": method, "params": params})
        while True:
            message = self._line()
            if message is None:
                raise SystemExit(0)
            if message.get("id") == ident and "method" not in message:
                return message
            self._kept.append(message)


Handler = Callable[[Agent, dict[str, Any]], None]

MODES = {
    "currentModeId": "default",
    "availableModes": [
        {"id": "default", "name": "Default", "description": "Asks before it changes a file"},
        {"id": "plan", "name": "Plan"},
    ],
}

OPTIONS = [
    {
        "id": "model",
        "name": "Model",
        "category": "model",
        "type": "select",
        "currentValue": "large",
        "options": [{"value": "large", "name": "Large"}, {"value": "small", "name": "Small"}],
    },
    {"id": "fast", "name": "Fast", "type": "boolean", "currentValue": False},
]

COMMANDS = [
    {"name": "review", "description": "Review the changes", "input": {"hint": "what to review"}},
    {"name": "compact", "description": "Make the conversation shorter"},
]


def initialize(agent: Agent, message: dict[str, Any]) -> None:
    agent.client = message.get("params") or {}
    agent.result(
        message,
        {
            "protocolVersion": 1,
            "agentInfo": {"name": "acpkit", "title": "Scripted agent", "version": VERSION},
            "agentCapabilities": {
                "loadSession": True,
                "promptCapabilities": {"image": True, "embeddedContext": True},
                "sessionCapabilities": {"list": {}, "resume": {}, "close": {}},
                "auth": {"logout": {}},
            },
            "authMethods": [
                {"id": "browser", "name": "Sign in with a browser"},
                {
                    "id": "login",
                    "type": "terminal",
                    "name": "Sign in here",
                    "description": "Runs the login in a terminal",
                    "args": ["--login"],
                    "env": {"ACPKIT_LOGIN": "1"},
                },
            ],
            # The names of its variables and never their values: a test
            # looks here for a variable that must not have been passed on.
            "_meta": {"environment": sorted(os.environ)},
        },
    )


def new_session(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {"sessionId": SESSION, "modes": MODES, "configOptions": OPTIONS})
    agent.update({"sessionUpdate": "available_commands_update", "availableCommands": COMMANDS})
    agent.update({"sessionUpdate": "made_up_update", "text": "a kind that no client has"})
    # The vendors' agents send notifications that are extensions, as this one is.
    agent.notify("auth/status_update", {"state": "authenticated", "accounts": []})


def close_session(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {})


BASE: dict[str, Handler] = {
    "initialize": initialize,
    "session/new": new_session,
    "session/close": close_session,
}


def _bare_initialize(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {"protocolVersion": 1})


def _bare_session(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {"sessionId": SESSION})


def _newer_version(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {"protocolVersion": 2})


def _wants_login(agent: Agent, message: dict[str, Any]) -> None:
    agent.error(message, AUTH_REQUIRED, "Authentication required", {"hint": "run the login"})


def _garbage(agent: Agent, message: dict[str, Any]) -> None:
    initialize(agent, message)
    agent.write("this line is not JSON\n")


def _silent(agent: Agent, message: dict[str, Any]) -> None:
    pass


def _crash(agent: Agent, message: dict[str, Any]) -> None:
    sys.stderr.write("acpkit: it broke\n")
    sys.stderr.flush()
    raise SystemExit(3)


def _asks(agent: Agent, message: dict[str, Any]) -> None:
    """Asks for a permission before the session starts, as an agent might
    that wants a folder trusted, and reads a file if the client offered that."""
    cwd = message["params"]["cwd"]
    agent.ask(
        "session/request_permission",
        {
            "sessionId": SESSION,
            "toolCall": {"toolCallId": "trust", "title": f"Trust the files in {cwd}?"},
            "options": [
                {"optionId": "yes", "name": "Trust", "kind": "allow_always"},
                {"optionId": "no", "name": "Do not trust", "kind": "reject_once"},
            ],
        },
    )
    if agent.client.get("clientCapabilities", {}).get("fs", {}).get("readTextFile"):
        for name in ("notes.txt", "../outside.txt"):
            path = os.path.join(cwd, name)
            agent.ask("fs/read_text_file", {"sessionId": SESSION, "path": path, "limit": 1})
    agent.ask("made/up", {})
    agent.result(message, {"sessionId": SESSION})


SCRIPTS: dict[str, dict[str, Handler]] = {
    # An agent that has everything.
    "plain": {},
    # An agent that sends only what the protocol requires.
    "bare": {"initialize": _bare_initialize, "session/new": _bare_session},
    "newer": {"initialize": _newer_version},
    "login": {"session/new": _wants_login},
    "garbage": {"initialize": _garbage},
    "silent": {"initialize": _silent},
    "crash": {"initialize": _crash},
    "asks": {"session/new": _asks},
}


def serve(agent: Agent, handlers: dict[str, Handler]) -> None:
    while True:
        message = agent.read()
        if message is None:
            return
        method = message.get("method")
        handler = handlers.get(method) if isinstance(method, str) else None
        if handler is not None:
            handler(agent, message)
        elif "id" in message and method is not None:
            agent.error(message, METHOD_NOT_FOUND, f"Method not found: {method}")


def main(argv: list[str]) -> int:
    if argv == ["--version"]:
        print(f"acpkit {VERSION}")
        return 0
    if not argv or argv[0] not in SCRIPTS:
        sys.stderr.write(f"acpkit: the scripts are {', '.join(SCRIPTS)}\n")
        return 2
    record = argv[argv.index("--record") + 1] if "--record" in argv else None
    # ACP is UTF-8 whatever the locale is.
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]
    serve(Agent(record), {**BASE, **SCRIPTS[argv[0]]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
