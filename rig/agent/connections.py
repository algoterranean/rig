"""The connections panel of the options sidebar (doc/WORKSPACE.md 5.6, ALG-226).

For each agent that has a session in a project, the panel says how the agent
is signed in and which MCP servers it has.  Rig's own server of buffer tools
(doc/ACP.md 28) is known from the sessions.  The agent's own servers are
read from its settings files, because ACP does not tell a client which of
them the agent has loaded: the panel says that they are configured, and not
that they connected.

Only a server's name, and whether it is turned off, are read.  Its command,
address, environment and headers can hold a token, and none of them is ever
put in a row.

Everything here but `of_project` is a function of what it is given, so that
a test needs no editor.
"""

from __future__ import annotations

import json
import os
import re
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.agent import login

if TYPE_CHECKING:
    from rig.agent.acp import AuthStatus
    from rig.agent.find import Launch
    from rig.agent.profiles import Profile
    from rig.editor import Editor
    from rig.workspace import Workspace

RIG = "rig"  # the name of Rig's own server, as `tools.NAME`
EVERY = 5.0  # seconds for which what a settings file says is kept
EMPTY = "No conversation with an agent in this project"
COMMAND = "agent.connections"

# What the words of a state are, in the line under a server's name.
STATES = {
    "connected": "connected",
    "starting": "starting",
    "failed": "failed",
    "needs-auth": "needs sign-in",
    "configured": "configured",
    "off": "off",
}

# The title of the notice in which `claude-agent-acp` says that a server
# that Rig passed did not start (its `mcpServerStartupNotice`).
_FAILURE = re.compile(r'^MCP server "(?P<name>.+)" (?P<what>failed to start|needs authentication)$')


@dataclass(frozen=True)
class Server:
    """An MCP server in a settings file of an agent."""

    name: str
    source: str  # "project", "local" or "user" (doc/WORKSPACE.md 5.6)
    where: str  # the file, as the user would write it
    off: bool = False


@dataclass(frozen=True)
class Seen:
    """What one session tells of its connections."""

    profile: Profile
    auth: AuthStatus | None
    launch: Launch | None
    passed: tuple[str, ...]  # the servers that Rig passed to the agent
    has_tools: bool  # whether the agent asked Rig's server for its tools
    failures: Mapping[str, tuple[str, str]]  # name -> (state, what the agent said)


def failure_of(title: str) -> tuple[str, str] | None:
    """The server that a notice with TITLE says did not start, and its state:
    `failed` or `needs-auth`.  None for any other notice."""
    found = _FAILURE.match(title.strip())
    if found is None:
        return None
    return found["name"], "failed" if found["what"] == "failed to start" else "needs-auth"


# -- the settings files -----------------------------------------------------------------------


def _table(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}  # pyright: ignore[reportUnknownVariableType]


def _names(value: Any) -> set[str]:
    if not isinstance(value, list):
        return set()
    return {item for item in value if isinstance(item, str)}  # pyright: ignore[reportUnknownVariableType]


def _read_json(path: Path) -> dict[str, Any]:
    try:
        return _table(json.loads(path.read_text(encoding="utf-8")))
    except OSError, ValueError:
        return {}


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        return _table(tomllib.loads(path.read_text(encoding="utf-8")))
    except OSError, ValueError:
        return {}


def _shown(path: Path, home: Path) -> str:
    """PATH as the user would write it: under `~` when it is in HOME."""
    return f"~/{path.relative_to(home)}" if path.is_relative_to(home) else str(path)


def claude_servers(root: Path | None, home: Path, env: Mapping[str, str]) -> list[Server]:
    """The MCP servers that Claude Code is configured with for the project
    at ROOT: those of its `.mcp.json`, those of its entry in `~/.claude.json`,
    and the user's own in that file.  A server of `.mcp.json` that the user
    turned down, and one that the project's entry turns off, is off.  With
    no ROOT, the user's own alone."""
    base = Path(env["CLAUDE_CONFIG_DIR"]) if env.get("CLAUDE_CONFIG_DIR") else home
    user_file = base / ".claude.json"
    user = _read_json(user_file)
    entry = _table(_table(user.get("projects")).get(str(root))) if root is not None else {}
    off = _names(entry.get("disabledMcpServers"))
    refused = _names(entry.get("disabledMcpjsonServers"))
    found: list[Server] = []
    project_file = root / ".mcp.json" if root is not None else None
    listed = _read_json(project_file).get("mcpServers") if project_file is not None else None
    for name in _table(listed):
        off_here = name in off or name in refused
        assert project_file is not None
        found.append(Server(name, "project", _shown(project_file, home), off_here))
    where = _shown(user_file, home)
    for name in _table(entry.get("mcpServers")):
        found.append(Server(name, "local", where, name in off))
    for name in _table(user.get("mcpServers")):
        found.append(Server(name, "user", where, name in off))
    return found


def codex_servers(root: Path | None, home: Path, env: Mapping[str, str]) -> list[Server]:
    """The MCP servers that Codex is configured with for the project at
    ROOT: those of its `.codex/config.toml`, and the user's own.  A server
    with `enabled = false` is off.  With no ROOT, the user's own alone."""
    base = Path(env["CODEX_HOME"]) if env.get("CODEX_HOME") else home / ".codex"
    found: list[Server] = []
    files = [("user", base / "config.toml")]
    if root is not None:
        files.insert(0, ("project", root / ".codex" / "config.toml"))
    for source, path in files:
        for name, table in _table(_read_toml(path).get("mcp_servers")).items():
            off = _table(table).get("enabled") is False
            found.append(Server(name, source, _shown(path, home), off))
    return found


READERS: dict[str, Callable[[Path | None, Path, Mapping[str, str]], list[Server]]] = {
    "claude": claude_servers,
    "codex": codex_servers,
}

# The program of each adapter, for a profile of another name that runs it.
_PROGRAMS = {"claude-agent-acp": "claude", "codex-acp": "codex"}


def reader_of(profile: Profile) -> str | None:
    """The key in READERS of the settings that PROFILE's agent reads."""
    if profile.name in READERS:
        return profile.name
    return _PROGRAMS.get(Path(profile.command[0]).name) if profile.command else None


# -- the rows ---------------------------------------------------------------------------------


def _row(name: str, state: str, detail: str, title: str) -> dict[str, Any]:
    return {"name": name, "state": state, "detail": detail, "title": title}


def sign_in_row(title: str, seen: Sequence[Seen]) -> dict[str, Any]:
    """The row of an agent's sign-in, from the newest session that knows it."""
    known = [one for one in seen if one.auth is not None] or list(seen)
    newest = known[-1]
    said = login.sign_in(newest.auth, newest.launch)
    auth = newest.auth
    if auth is not None and auth.state == "authenticated":
        state = "signed-in"
    elif auth is not None and auth.state == "unauthenticated":
        state = "signed-out"
    else:
        state = "unknown"
    text = " · ".join(said) if said else "Sign-in not reported"
    return _row(text, state, "", f"{title}: {text}")


def _tools(count: int) -> str:
    return f"{count} tool" if count == 1 else f"{count} tools"


def _failure(seen: Sequence[Seen], name: str) -> tuple[str, str] | None:
    for one in reversed(seen):
        if name in one.failures:
            return one.failures[name]
    return None


def _said(title: str, failure: tuple[str, str]) -> str:
    """What the agent of TITLE said of a server that did not start."""
    text = failure[1].strip().rstrip(".") or STATES[failure[0]]
    return f"{title} said: {text}. Click to see it."


def _clickable(row: dict[str, Any], name: str) -> dict[str, Any]:
    row["command"], row["args"] = COMMAND, [name]
    return row


def rig_row(title: str, seen: Sequence[Seen], tools: int, buffer_tools: bool) -> dict[str, Any]:
    """The row of Rig's own server, which the agent of each of SEEN was
    passed unless the option `agent_buffer_tools` is off."""
    passed = [one for one in seen if RIG in one.passed]
    failure = _failure(passed, RIG)
    if any(one.has_tools for one in passed):
        state = "connected"
    elif failure is not None:
        state = failure[0]
    elif passed or buffer_tools:
        state = "starting"
    else:
        state = "off"
    detail = f"Rig · {STATES[state]}"
    if state == "connected":
        detail += f" · {_tools(tools)}"
    about = "Rig's server of buffer tools, which gives the agent the text of unsaved files"
    if state == "off":
        tip = f"{about}. The option agent_buffer_tools is off."
    elif state == "connected":
        tip = f"{about}. {title} asked it for its tools."
    elif failure is not None:
        tip = f"{about}. {_said(title, failure)}"
    else:
        tip = f"{about}. {title} has not asked it for its tools yet."
    row = _row(RIG, state, detail, tip)
    return _clickable(row, RIG) if state in ("failed", "needs-auth") else row


def server_row(title: str, server: Server, seen: Sequence[Seen]) -> dict[str, Any]:
    """The row of a SERVER that a settings file of the agent names."""
    failure = _failure(seen, server.name)
    if server.off:
        state = "off"
    elif failure is not None:
        state = failure[0]
    else:
        state = "configured"
    detail = f"{server.source} · {STATES[state]}"
    if state == "off":
        tip = f"{server.name}: turned off in {server.where}."
    elif failure is not None:
        tip = f"{server.name}, in {server.where}. {_said(title, failure)}"
    else:
        tip = f"{server.name}, in {server.where}. Rig cannot tell whether {title} connected to it."
    row = _row(server.name, state, detail, tip)
    return _clickable(row, server.name) if state in ("failed", "needs-auth") else row


def describe(
    seen: Iterable[Seen],
    servers: Callable[[Profile], list[Server]],
    *,
    tools: int,
    buffer_tools: bool,
) -> dict[str, Any]:
    """The event `connections` for the sessions of one project, SEEN oldest
    first: a group for each agent, in the order of its oldest session.
    SERVERS gives what the settings of an agent name."""
    by_agent: dict[str, list[Seen]] = {}
    for one in seen:
        by_agent.setdefault(one.profile.name, []).append(one)
    groups: list[dict[str, Any]] = []
    for group in by_agent.values():
        profile = group[-1].profile
        title = profile.title
        rows = [sign_in_row(title, group), rig_row(title, group, tools, buffer_tools)]
        rows += [server_row(title, server, group) for server in servers(profile)]
        groups.append({"title": title, "rows": rows})
    return {"groups": groups, "empty": EMPTY}


def lines(described: Mapping[str, Any], name: str | None = None) -> list[str]:
    """The rows of DESCRIBED as lines of text, for `agent.connections`:
    every row, or with NAME the rows of that server alone."""
    said: list[str] = []
    for group in described.get("groups", []):
        for index, row in enumerate(group["rows"]):
            if name is not None and (index == 0 or row["name"] != name):
                continue
            if index == 0:
                said.append(f"{group['title']}: {row['name']}")
            elif name is not None:
                said.append(f"{group['title']}: {row['title']}")
            else:
                said.append(f"{group['title']}: {row['name']} ({row['detail']})")
    if not said and name is None:
        said.append(described.get("empty", EMPTY))
    return said


# -- what an editor holds ---------------------------------------------------------------------

_KEPT = "agent connections"  # what the settings files said, in `editor.kept`


def seen_of(session: Any) -> Seen:
    """What SESSION, a `Session`, tells of its connections."""
    return Seen(
        profile=session.profile,
        auth=session.auth,
        launch=session.launch,
        passed=tuple(session.mcp_names),
        has_tools=bool(session.has_tools),
        failures=dict(session.mcp_failures),
    )


def of_project(editor: Editor, workspace: Workspace) -> dict[str, Any]:
    """The event `connections` for WORKSPACE, from the sessions that EDITOR
    has.  What a settings file says is read again after `EVERY` seconds."""
    sessions: Any = editor.kept.get("agent sessions") or []
    seen = [seen_of(session) for session in sessions if session.workspace is workspace]
    if not seen:
        return {"groups": [], "empty": EMPTY}
    cache: dict[tuple[str, str], tuple[float, list[Server]]] = editor.kept.setdefault(_KEPT, {})
    root, now = workspace.root, time.monotonic()

    def servers(profile: Profile) -> list[Server]:
        reader = reader_of(profile)
        if reader is None:
            return []
        key = (reader, str(root))
        kept = cache.get(key)
        if kept is None or now - kept[0] >= EVERY:
            kept = (now, READERS[reader](root, Path.home(), os.environ))
            cache[key] = kept
        return kept[1]

    from rig.agent import tools

    buffer_tools = bool(getattr(editor.options, "agent_buffer_tools", True))
    return describe(seen, servers, tools=len(tools.TOOLS), buffer_tools=buffer_tools)
