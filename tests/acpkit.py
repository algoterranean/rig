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

A prompt plays the turn that its first word names, so that one agent can be
asked for a turn of each kind: `say one two` streams words, `tool` uses a
tool, `ask` asks for a permission, `asktwo` asks for two at once, `wait`
works until it is cancelled, `die`
exits in the middle, `refuse` refuses, `fail` answers with an error,
`stream SECONDS` streams text for that long, and `big MEGABYTES` sends one
message of that size.  Any other prompt is said back.

The turns of stage 3: `askdiff` asks about a change to a file, `plan` sends
a plan and changes it, `think` reasons before it answers, `notice` sends a
notice and a compaction, `output` uses a tool that gives twelve lines,
`usage` says how much of the context is used, `title` names the session,
and `form` has a form filled in.

The turn of stage 5: `edit NAME` writes the file NAME in its working
directory, as an agent's own tool does, says so with a tool call, and then
works until it is cancelled.

The turn of the review (doc/ACP.md 27): `change NAME...` changes each file
that it names and ends.  A file is written as an agent's own tool writes
it, with a tool call that sends the change.  A name after `!` is written by
a command that the agent runs, which sends no change, and a name after `-`
is deleted by one.

The buffer tools (doc/ACP.md 28): the script `tools` starts each MCP server
that `session/new` names, as a vendor's agent does, and asks it for its
tools.  Its turn `call NAME ARGUMENTS` calls the tool NAME of the first
server with the JSON object ARGUMENTS, says so with a tool call, and says
the texts of the answer.

Continuing a session, of stage 5: `session/list` gives three sessions on two
pages, one of them another directory's.  `session/load` sends a short
conversation again, which names the session, and `session/resume` sends
nothing.  The script `resumes` is an agent that cannot send a conversation
again, and `forgets` is one that can neither list nor continue.

The login of stage 4: the script `signin` is signed in while the file that
`ACPKIT_STATE` names is there.  `acpkit signin --login` makes the file and
exits, as a vendor's sign-in in a terminal does, `authenticate` makes it
too, and `logout` removes it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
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
        # The options that the session has, and the value of each.
        self.offered: list[dict[str, Any]] = list(OPTIONS)
        self.values: dict[str, Any] = {}
        self.session = SESSION  # the session that updates are about
        self.changes = 1  # the turns of `change` that were played, and this one
        self.servers: list[Any] = []  # the MCP servers that were started, as processes
        self._requests = 0  # the MCP requests that were sent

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

    def update(self, update: dict[str, Any], session: str | None = None) -> None:
        self.notify("session/update", {"sessionId": session or self.session, "update": update})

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

    def ask_all(self, method: str, several: list[Any]) -> list[dict[str, Any]]:
        """Send several requests at once, as an agent does whose tools run
        in parallel, and wait for every answer.  The answers are in the
        order of the requests."""
        idents: list[str] = []
        for params in several:
            self._next += 1
            idents.append(f"agent-{self._next}")
            self.send({"id": idents[-1], "method": method, "params": params})
        answers: dict[str, dict[str, Any]] = {}
        while len(answers) < len(idents):
            message = self._line()
            if message is None:
                raise SystemExit(0)
            if message.get("id") in idents and "method" not in message:
                answers[message["id"]] = message
            else:
                self._kept.append(message)
        return [answers[ident] for ident in idents]

    def wait_for(self, method: str) -> dict[str, Any]:
        """The next notification or request of METHOD.  What arrives before
        it is kept."""
        for index, message in enumerate(self._kept):
            if message.get("method") == method:
                return self._kept.pop(index)
        while True:
            message = self._line()
            if message is None:
                raise SystemExit(0)
            if message.get("method") == method:
                return message
            self._kept.append(message)


Handler = Callable[[Agent, dict[str, Any]], None]

MODES = {
    "currentModeId": "default",
    "availableModes": [
        {"id": "default", "name": "Default", "description": "Asks before it changes a file"},
        {"id": "plan", "name": "Plan"},
        {"id": "yolo", "name": "No questions", "description": "Asks nothing"},
    ],
}

# The modes as an option, for an agent that has its modes among its options.
MODE_OPTION = {
    "id": "mode",
    "name": "Mode",
    "category": "mode",
    "type": "select",
    "currentValue": "default",
    "options": [{"value": mode["id"], "name": mode["name"]} for mode in MODES["availableModes"]],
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
    agent.values = {option["id"]: option["currentValue"] for option in agent.offered}
    agent.result(message, {"sessionId": SESSION, "modes": MODES, "configOptions": OPTIONS})
    agent.update({"sessionUpdate": "available_commands_update", "availableCommands": COMMANDS})
    agent.update({"sessionUpdate": "made_up_update", "text": "a kind that no client has"})
    # The vendors' agents send notifications that are extensions, as this one is.
    agent.notify("auth/status_update", {"state": "authenticated", "accounts": []})


def close_session(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {})


# The sessions that can be continued: what each is called, and when it was last used.
SESSIONS = {
    "session-1": ("The first talk", "2026-12-01T10:00:00Z"),
    "session-2": ("Fix the tests", "2026-12-03T09:30:00Z"),
}
RESOURCE_NOT_FOUND = -32002


def list_sessions(agent: Agent, message: dict[str, Any]) -> None:
    """Several sessions to list, on two pages.  The second page has a
    session of another directory, as an agent may that lists them all."""
    params = message.get("params") or {}
    cwd = params.get("cwd", "")
    found = [
        {"sessionId": ident, "cwd": cwd, "title": title, "updatedAt": when}
        for ident, (title, when) in SESSIONS.items()
    ]
    if params.get("cursor") is None:
        agent.result(message, {"sessions": found[:1], "nextCursor": "page-2"})
        return
    elsewhere = {"sessionId": "session-9", "cwd": "/somewhere/else", "title": "Not this project's"}
    agent.result(message, {"sessions": [*found[1:], elsewhere]})


def _continue(agent: Agent, message: dict[str, Any]) -> str | None:
    """The session that MESSAGE continues, if it is one that there is."""
    ident = message["params"]["sessionId"]
    if ident not in SESSIONS:
        agent.error(message, RESOURCE_NOT_FOUND, f"There is no session {ident}")
        return None
    agent.session = ident
    agent.values = {option["id"]: option["currentValue"] for option in agent.offered}
    return ident


def load_session(agent: Agent, message: dict[str, Any]) -> None:
    """A load that sends the conversation again, as updates, before it answers."""
    ident = _continue(agent, message)
    if ident is None:
        return
    title = SESSIONS[ident][0]
    agent.update(
        {
            "sessionUpdate": "user_message_chunk",
            "content": {"type": "text", "text": f"What is {ident} about?"},
        }
    )
    tool(
        agent, "edit-0", title="notes.txt", kind="edit", status="completed",
        locations=[{"path": "notes.txt", "line": 1}],
    )  # fmt: skip
    # A tool call that was running when the earlier process stopped.
    tool(agent, "run-0", title="make", kind="execute", status="in_progress")
    say(agent, f"It is about: {title}.")
    agent.result(message, {"modes": MODES, "configOptions": OPTIONS})
    agent.update({"sessionUpdate": "available_commands_update", "availableCommands": COMMANDS})


def resume_session(agent: Agent, message: dict[str, Any]) -> None:
    """Continues a session and sends nothing of it."""
    if _continue(agent, message) is not None:
        agent.result(message, {"modes": MODES, "configOptions": OPTIONS})


def set_mode(agent: Agent, message: dict[str, Any]) -> None:
    """An agent that has only modes says the new one in an update as well."""
    mode = message["params"]["modeId"]
    if mode not in [item["id"] for item in MODES["availableModes"]]:
        agent.error(message, -32602, f"There is no mode {mode}")
        return
    agent.result(message, {})
    agent.update({"sessionUpdate": "current_mode_update", "currentModeId": mode})


def _options(agent: Agent) -> list[dict[str, Any]]:
    """The options of the session, each with the value that it was last given."""
    return [{**option, "currentValue": agent.values[option["id"]]} for option in agent.offered]


def set_config_option(agent: Agent, message: dict[str, Any]) -> None:
    params = message["params"]
    if params["configId"] not in agent.values:
        agent.error(message, -32602, f"There is no option {params['configId']}")
        return
    agent.values[params["configId"]] = params["value"]
    agent.result(message, {"configOptions": _options(agent)})


# -- turns ----------------------------------------------------------------------------------


class Failed(Exception):
    """A turn that the agent answers with an error."""


def say(agent: Agent, text: str, ident: str | None = None) -> None:
    """Send TEXT as a piece of the agent's answer."""
    update: dict[str, Any] = {
        "sessionUpdate": "agent_message_chunk",
        "content": {"type": "text", "text": text},
    }
    if ident is not None:
        update["messageId"] = ident
    agent.update(update)


def tool(agent: Agent, ident: str, **fields: Any) -> None:
    """Announce the tool call IDENT when FIELDS has a title, and change it otherwise."""
    kind = "tool_call" if "title" in fields else "tool_call_update"
    agent.update({"sessionUpdate": kind, "toolCallId": ident, **fields})


def _turn_echo(agent: Agent, text: str) -> str:
    say(agent, "You said: ")
    say(agent, text)
    return "end_turn"


def _turn_say(agent: Agent, rest: str) -> str:
    """Each word is a chunk of one message, which has an identifier."""
    for word in rest.split(" "):
        say(agent, word + " ", "message-1")
    return "end_turn"


def _turn_tool(agent: Agent, rest: str) -> str:
    say(agent, "I will read it.")
    tool(agent, "read-1", title="notes.txt", kind="read", status="pending")
    tool(agent, "read-1", status="in_progress")
    tool(agent, "read-1", status="completed", locations=[{"path": "notes.txt", "line": 1}])
    say(agent, "It says hello.")
    return "end_turn"


def _turn_wait(agent: Agent, rest: str) -> str:
    say(agent, "Working on it.")
    tool(agent, "run-1", title="sleep 600", kind="execute", status="in_progress")
    agent.wait_for("session/cancel")
    return "cancelled"


PERMISSION_OPTIONS = [
    {"optionId": "allow", "name": "Allow", "kind": "allow_once"},
    {"optionId": "always", "name": "Always allow", "kind": "allow_always"},
    {"optionId": "reject", "name": "Reject", "kind": "reject_once"},
    {"optionId": "other", "name": "Allow for this file", "kind": "allow_once"},
]


def _turn_ask(agent: Agent, rest: str) -> str:
    tool(agent, "edit-1", title="Edit notes.txt", kind="edit", status="pending")
    answer = agent.ask(
        "session/request_permission",
        {
            "sessionId": SESSION,
            "toolCall": {"toolCallId": "edit-1", "title": "Edit notes.txt", "kind": "edit"},
            "options": PERMISSION_OPTIONS,
        },
    )
    outcome = (answer.get("result") or {}).get("outcome") or {}
    if outcome.get("outcome") != "selected":
        return "cancelled"
    chosen = outcome.get("optionId")
    tool(agent, "edit-1", status="failed" if chosen == "reject" else "completed")
    say(agent, f"The answer was {chosen}.")
    return "end_turn"


def _turn_ask_two(agent: Agent, rest: str) -> str:
    """Two tools that run in parallel each ask, so two requests wait at once."""
    names = ("notes.txt", "other.txt")
    for number, name in enumerate(names, 1):
        tool(agent, f"edit-{number}", title=f"Edit {name}", kind="edit", status="pending")
    answers = agent.ask_all(
        "session/request_permission",
        [
            {
                "sessionId": SESSION,
                "toolCall": {"toolCallId": f"edit-{number}", "title": f"Edit {name}"},
                "options": PERMISSION_OPTIONS,
            }
            for number, name in enumerate(names, 1)
        ],
    )
    outcomes = [(answer.get("result") or {}).get("outcome") or {} for answer in answers]
    if any(outcome.get("outcome") != "selected" for outcome in outcomes):
        return "cancelled"
    for number, outcome in enumerate(outcomes, 1):
        chosen = outcome.get("optionId")
        tool(agent, f"edit-{number}", status="failed" if chosen == "reject" else "completed")
    say(agent, "The answers were " + " and ".join(str(o.get("optionId")) for o in outcomes) + ".")
    return "end_turn"


OLD_TEXT = "hello\n"
NEW_TEXT = "hello\nand more\nand more still\n"


def _turn_ask_diff(agent: Agent, rest: str) -> str:
    """Asks about a change to a file, which the request carries whole."""
    change = {"type": "diff", "path": "notes.txt", "oldText": OLD_TEXT, "newText": NEW_TEXT}
    call = {
        "toolCallId": "edit-1",
        "title": "notes.txt",
        "kind": "edit",
        "content": [change],
        "locations": [{"path": "notes.txt", "line": 1}],
    }
    tool(agent, "edit-1", title="notes.txt", kind="edit", status="pending")
    answer = agent.ask(
        "session/request_permission",
        {"sessionId": SESSION, "toolCall": call, "options": PERMISSION_OPTIONS[:3]},
    )
    outcome = (answer.get("result") or {}).get("outcome") or {}
    if outcome.get("outcome") != "selected":
        return "cancelled"
    chosen = outcome.get("optionId")
    tool(agent, "edit-1", status="failed" if chosen == "reject" else "completed")
    say(agent, f"The answer was {chosen}.")
    return "end_turn"


def _turn_edit(agent: Agent, rest: str) -> str:
    """Writes the file that REST names, as an agent's own tool does, and
    then works until it is cancelled, so that a test sees what the client
    does about the file before the turn ends."""
    name = rest or "notes.txt"
    path = Path(name)
    tool(
        agent, "edit-1", title=name, kind="edit", status="in_progress",
        locations=[{"path": name, "line": 2}],
    )  # fmt: skip
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    # The file is replaced whole, so that a client that reads it now reads
    # what it held or what it holds, and never a file that is half written.
    written = path.with_name(f".{path.name}.acpkit")
    written.write_text(NEW_TEXT, encoding="utf-8")
    os.replace(written, path)
    change = {"type": "diff", "path": name, "oldText": old, "newText": NEW_TEXT}
    tool(agent, "edit-1", status="completed", content=[change])
    say(agent, "It is written.")
    agent.wait_for("session/cancel")
    return "cancelled"


def _write(path: Path, text: str) -> None:
    written = path.with_name(f".{path.name}.acpkit")
    written.write_text(text, encoding="utf-8")
    os.replace(written, path)


def _turn_change(agent: Agent, rest: str) -> str:
    """Changes each file that REST names and ends the turn.  `!NAME` is
    written by a command, which sends no change, and `-NAME` is deleted by
    one.  What is written says which change of the agent's it was."""
    for index, word in enumerate(rest.split()):
        ident = f"change-{agent.changes}-{index}"
        name = word.lstrip("!-")
        path = Path(name)
        text = f"changed by the agent, {agent.changes}\n"
        if word.startswith(("!", "-")):
            command = f"rm {name}" if word.startswith("-") else f"generate {name}"
            tool(agent, ident, title=command, kind="execute", status="in_progress")
            if word.startswith("-"):
                os.unlink(path)
            else:
                _write(path, text)
            tool(agent, ident, status="completed")
            continue
        tool(agent, ident, title=name, kind="edit", status="in_progress")
        old = path.read_text(encoding="utf-8") if path.is_file() else None
        _write(path, text)
        change = {"type": "diff", "path": name, "oldText": old, "newText": text}
        tool(agent, ident, status="completed", content=[change])
    agent.changes += 1
    say(agent, "Changed.")
    return "end_turn"


def _plan(agent: Agent, *entries: tuple[str, str]) -> None:
    agent.update(
        {
            "sessionUpdate": "plan",
            "entries": [
                {"content": content, "priority": "medium", "status": status}
                for content, status in entries
            ],
        }
    )


def _turn_plan(agent: Agent, rest: str) -> str:
    """A plan, then a tool call and an answer, then the plan as it is afterwards."""
    _plan(agent, ("Find the file", "in_progress"), ("Change it", "pending"))
    tool(agent, "read-1", title="notes.txt", kind="read", status="completed")
    say(agent, "Found it.")
    _plan(agent, ("Find the file", "completed"), ("Change it", "in_progress"))
    return "end_turn"


def _turn_think(agent: Agent, rest: str) -> str:
    for piece in ("The user wants ", "an answer.\nI will give one."):
        agent.update(
            {"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": piece}}
        )
    say(agent, "Here it is.")
    return "end_turn"


def _turn_notice(agent: Agent, rest: str) -> str:
    agent.update(
        {
            "sessionUpdate": "notice",
            "severity": "warning",
            "title": "Nearly out of quota",
            "description": "Three requests are left",
        }
    )
    agent.update({"sessionUpdate": "compaction_update", "compactionId": "c1", "status": "running"})
    agent.update(
        {"sessionUpdate": "compaction_update", "compactionId": "c1", "status": "completed"}
    )
    say(agent, "Done.")
    return "end_turn"


def _turn_output(agent: Agent, rest: str) -> str:
    """A tool whose output has twelve lines."""
    text = "".join(f"line {number}\n" for number in range(1, 13))
    tool(agent, "run-1", title="seq 12", kind="execute", status="in_progress")
    tool(
        agent,
        "run-1",
        status="completed",
        content=[{"type": "content", "content": {"type": "text", "text": text}}],
    )
    return "end_turn"


def _turn_usage(agent: Agent, rest: str) -> str:
    update: dict[str, Any] = {"sessionUpdate": "usage_update", "used": 53_000, "size": 200_000}
    if rest != "free":
        update["cost"] = {"amount": 0.4172, "currency": "USD"}
    agent.update(update)
    say(agent, "Counted.")
    return "end_turn"


def _turn_title(agent: Agent, rest: str) -> str:
    agent.update({"sessionUpdate": "session_info_update", "title": rest or None})
    say(agent, "Named.")
    return "end_turn"


FORM = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "title": "Branch name"},
        "count": {"type": "integer", "title": "How many", "default": 2},
        "push": {"type": "boolean", "title": "Push it"},
        "kind": {
            "type": "string",
            "title": "Kind",
            "oneOf": [{"const": "fix", "title": "A fix"}, {"const": "feat", "title": "A feature"}],
        },
        "note": {"type": "string", "title": "Note"},
    },
    "required": ["name", "count", "push", "kind"],
}


def _turn_form(agent: Agent, rest: str) -> str:
    """Has a form filled in, and says what came back."""
    answer = agent.ask(
        "elicitation/create",
        {
            "sessionId": SESSION,
            "mode": rest or "form",
            "message": "Name the branch",
            "requestedSchema": FORM,
        },
    )
    said = answer.get("result") if "result" in answer else answer.get("error", {}).get("code")
    say(agent, f"The form gave {json.dumps(said, sort_keys=True)}.")
    return "end_turn"


def _turn_die(agent: Agent, rest: str) -> str:
    say(agent, "Before it broke.")
    tool(agent, "run-1", title="make", kind="execute", status="in_progress")
    sys.stderr.write("acpkit: it broke\n")
    sys.stderr.flush()
    raise SystemExit(3)


def _turn_refuse(agent: Agent, rest: str) -> str:
    return "refusal"


def _turn_fail(agent: Agent, rest: str) -> str:
    raise Failed("The model is overloaded")


def _turn_stream(agent: Agent, rest: str) -> str:
    """Text in small pieces for REST seconds, as a model writes it."""
    end = time.monotonic() + float(rest or 1)
    count = 0
    while time.monotonic() < end:
        count += 1
        say(agent, f"word{count} and some more words" + ("\n" if count % 2 == 0 else " "))
        time.sleep(0.005)
    say(agent, "\nThe end.")
    return "end_turn"


def _turn_big(agent: Agent, rest: str) -> str:
    """One message of REST megabytes, which is the largest that a client must take."""
    line = "a line of sixty-four characters, with its line break at the end\n"
    say(agent, line * (int(float(rest or 1) * 1024 * 1024) // len(line)))
    return "end_turn"


def _mcp(agent: Agent, server: Any, method: str, params: dict[str, Any]) -> Any:
    """The result of an MCP request to SERVER, which is a process that
    speaks MCP on its input and output."""
    agent._requests += 1  # pyright: ignore[reportPrivateUsage]
    ident = agent._requests  # pyright: ignore[reportPrivateUsage]
    message = {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
    server.stdin.write(json.dumps(message).encode() + b"\n")
    server.stdin.flush()
    answer = json.loads(server.stdout.readline() or b"{}")
    if answer.get("id") != ident or "result" not in answer:
        raise Failed(f"The server answered {method} with {answer}")
    return answer["result"]


def _tools_session(agent: Agent, message: dict[str, Any]) -> None:
    """Start the MCP servers of the session, each with the variables that
    it was given, and ask each for its tools."""
    for entry in message["params"].get("mcpServers") or []:
        given = {item["name"]: item["value"] for item in entry.get("env") or []}
        server = subprocess.Popen(
            [entry["command"], *entry["args"]],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env={**os.environ, **given},
        )
        agent.servers.append(server)
        client = {"name": "acpkit", "version": VERSION}
        params = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": client}
        _mcp(agent, server, "initialize", params)
        assert server.stdin is not None
        server.stdin.write(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}\n')
        _mcp(agent, server, "tools/list", {})
    new_session(agent, message)


def _turn_call(agent: Agent, rest: str) -> str:
    name, _, arguments = rest.partition(" ")
    tool(agent, "mcp-1", title=f"rig: {name}", kind="other", status="in_progress")
    result = _mcp(
        agent,
        agent.servers[0],
        "tools/call",
        {"name": name, "arguments": json.loads(arguments or "{}")},
    )
    tool(agent, "mcp-1", status="failed" if result.get("isError") else "completed")
    say(agent, "\n".join(block["text"] for block in result["content"]))
    return "end_turn"


TURNS: dict[str, Callable[[Agent, str], str]] = {
    "call": _turn_call,
    "say": _turn_say,
    "tool": _turn_tool,
    "wait": _turn_wait,
    "ask": _turn_ask,
    "asktwo": _turn_ask_two,
    "askdiff": _turn_ask_diff,
    "edit": _turn_edit,
    "change": _turn_change,
    "plan": _turn_plan,
    "think": _turn_think,
    "notice": _turn_notice,
    "output": _turn_output,
    "usage": _turn_usage,
    "title": _turn_title,
    "form": _turn_form,
    "die": _turn_die,
    "refuse": _turn_refuse,
    "fail": _turn_fail,
    "stream": _turn_stream,
    "big": _turn_big,
}


def prompt(agent: Agent, message: dict[str, Any]) -> None:
    """Play the turn that the first word of the prompt names."""
    blocks = message["params"].get("prompt") or []
    text = "".join(block.get("text", "") for block in blocks if block.get("type") == "text")
    word, _, rest = text.partition(" ")
    turn = TURNS.get(word)
    try:
        reason = turn(agent, rest) if turn is not None else _turn_echo(agent, text)
    except Failed as exc:
        agent.error(message, -32603, str(exc))
        return
    agent.result(message, {"stopReason": reason})


BASE: dict[str, Handler] = {
    "initialize": initialize,
    "session/new": new_session,
    "session/list": list_sessions,
    "session/load": load_session,
    "session/resume": resume_session,
    "session/close": close_session,
    "session/prompt": prompt,
    "session/set_mode": set_mode,
    "session/set_config_option": set_config_option,
}


def _options_session(agent: Agent, message: dict[str, Any]) -> None:
    """An agent whose modes are one of its options, and which has no `modes`."""
    agent.offered = [MODE_OPTION, *OPTIONS]
    agent.values = {option["id"]: option["currentValue"] for option in agent.offered}
    agent.result(message, {"sessionId": SESSION, "configOptions": agent.offered})


def _bare_initialize(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {"protocolVersion": 1})


def _bare_session(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {"sessionId": SESSION})


def _newer_version(agent: Agent, message: dict[str, Any]) -> None:
    agent.result(message, {"protocolVersion": 2})


# The scripted login.  The file that `ACPKIT_STATE` names is the login: the
# agent is signed in while the file is there.  It holds how the login was
# made, so that a test can read what the program that made it was given.
STATE = "ACPKIT_STATE"
INTERNAL_ERROR = -32603


def _signed_in() -> bool:
    return bool(os.environ.get(STATE)) and os.path.exists(os.environ[STATE])


def _sign_in(way: str) -> None:
    made = {"way": way, "login": os.environ.get("ACPKIT_LOGIN"), "environment": sorted(os.environ)}
    Path(os.environ[STATE]).write_text(json.dumps(made), encoding="utf-8")


def login(argv: list[str]) -> int:
    """What `acpkit SCRIPT --login` does, which a terminal runs: it signs in
    and exits.  With `ACPKIT_LOGIN_EXIT` it exits with that status, signed
    in only if the status is 0."""
    status = int(os.environ.get("ACPKIT_LOGIN_EXIT", "0"))
    if status == 0:
        _sign_in("terminal")
        print("acpkit: signed in")
    else:
        print("acpkit: the login was refused")
    return status


def _wants_login(agent: Agent, message: dict[str, Any]) -> None:
    if _signed_in():
        new_session(agent, message)
    elif os.environ.get("ACPKIT_REFUSAL"):
        # An agent that does not use the protocol's error for it (F4).
        agent.error(message, INTERNAL_ERROR, os.environ["ACPKIT_REFUSAL"])
    else:
        agent.error(message, AUTH_REQUIRED, "Authentication required", {"hint": "run the login"})


def _signin_initialize(agent: Agent, message: dict[str, Any]) -> None:
    """An agent that says whether it is signed in, and has a way that
    reads an API key, which it lists first."""
    agent.client = message.get("params") or {}
    agent.result(
        message,
        {
            "protocolVersion": 1,
            "agentInfo": {"name": "acpkit", "version": VERSION},
            "agentCapabilities": {
                "sessionCapabilities": {"close": {}},
                "auth": {"logout": {}, "status": {}},
            },
            "authMethods": [
                {"id": "api-key", "name": "Use an API key"},
                {"id": "browser", "name": "Sign in with a browser"},
                {"id": "refused", "name": "Sign in with a passkey"},
                {
                    "id": "login",
                    "type": "terminal",
                    "name": "Sign in here",
                    "args": ["--login"],
                    "env": {"ACPKIT_LOGIN": "1"},
                },
            ],
        },
    )


def _status() -> dict[str, Any]:
    if not _signed_in():
        return {"state": "unauthenticated", "accounts": []}
    # An account as Claude's agent describes one (doc/ACP.md 26.1).
    account = {
        "label": "Kit plan",
        "active": True,
        "email": "someone@example.com",
        "organization": "Example",
        "_meta": {"kit": {"kind": "account"}},
    }
    return {"state": "authenticated", "accounts": [account]}


def _auth_status(agent: Agent, message: dict[str, Any]) -> None:
    if _signed_in() and os.environ.get("ACPKIT_SLOW_STATUS"):
        # An agent that takes its time to say who is signed in.
        time.sleep(float(os.environ["ACPKIT_SLOW_STATUS"]))
    agent.result(message, _status())


def _signin_session(agent: Agent, message: dict[str, Any]) -> None:
    signed_in = _signed_in()
    _wants_login(agent, message)
    if signed_in:
        # The vendors' agents send the notification under this name too.
        agent.notify("_auth/status_update", _status())


def _authenticate(agent: Agent, message: dict[str, Any]) -> None:
    way = (message.get("params") or {}).get("methodId")
    if way == "refused":
        agent.error(message, INTERNAL_ERROR, "The passkey was not accepted")
        return
    _sign_in(str(way))
    agent.result(message, {})


def _logout(agent: Agent, message: dict[str, Any]) -> None:
    if os.environ.get(STATE) and os.path.exists(os.environ[STATE]):
        os.remove(os.environ[STATE])
    agent.result(message, {})
    agent.notify("auth/status_update", {"state": "unauthenticated", "accounts": []})


def _resumes_initialize(agent: Agent, message: dict[str, Any]) -> None:
    """An agent that continues a session and cannot send it again."""
    agent.client = message.get("params") or {}
    capabilities = {"sessionCapabilities": {"list": {}, "resume": {}, "close": {}}}
    agent.result(message, {"protocolVersion": 1, "agentCapabilities": capabilities})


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
    # An agent whose modes are among its options.
    "options": {"session/new": _options_session},
    # An agent that sends only what the protocol requires.
    "bare": {"initialize": _bare_initialize, "session/new": _bare_session},
    "newer": {"initialize": _newer_version},
    "login": {"session/new": _wants_login},
    # An agent that can be signed in to and out of.
    "signin": {
        "initialize": _signin_initialize,
        "session/new": _signin_session,
        "auth/status": _auth_status,
        "authenticate": _authenticate,
        "logout": _logout,
    },
    # An agent that continues a session without sending it again.
    "resumes": {"initialize": _resumes_initialize},
    # An agent that keeps no session: `bare` says that it can do none of it.
    "forgets": {"initialize": _bare_initialize},
    "garbage": {"initialize": _garbage},
    "silent": {"initialize": _silent},
    "crash": {"initialize": _crash},
    "asks": {"session/new": _asks},
    # An agent that starts the MCP servers that it is told of.
    "tools": {"session/new": _tools_session, "session/load": _tools_session},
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
    if "--login" in argv:
        return login(argv)
    record = argv[argv.index("--record") + 1] if "--record" in argv else None
    # ACP is UTF-8 whatever the locale is.
    for stream in (sys.stdin, sys.stdout):
        stream.reconfigure(encoding="utf-8")  # pyright: ignore[reportAttributeAccessIssue]
    serve(Agent(record), {**BASE, **SCRIPTS[argv[0]]})
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
