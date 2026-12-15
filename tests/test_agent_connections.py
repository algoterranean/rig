"""The connections panel of the options sidebar (doc/WORKSPACE.md 5.6, ALG-226):
what the settings files of the agents say, and the rows that are made of it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rig.agent import connections
from rig.agent.acp import Account, AuthStatus
from rig.agent.connections import Seen, Server
from rig.agent.find import Launch
from rig.agent.profiles import Profile

TOKEN = "secret-token-123"
CLAUDE = Profile(name="claude", title="Claude", command=("claude-agent-acp",))
CODEX = Profile(name="codex", title="Codex", command=("codex-acp",))


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def seen(profile: Profile = CLAUDE, **fields: Any) -> Seen:
    made: dict[str, Any] = {
        "profile": profile,
        "auth": None,
        "launch": None,
        "passed": ("rig",),
        "has_tools": False,
        "failures": {},
    }
    made.update(fields)
    return Seen(**made)


def test_a_notice_that_a_server_did_not_start_is_known() -> None:
    assert connections.failure_of('MCP server "rig" failed to start') == ("rig", "failed")
    assert connections.failure_of('MCP server "a b" needs authentication') == ("a b", "needs-auth")
    assert connections.failure_of("Nearly out of quota") is None
    assert connections.failure_of('MCP server "rig" is fine') is None


def test_claude_s_servers_are_read_from_its_three_places(tmp_path: Path) -> None:
    home, root = tmp_path / "home", tmp_path / "project"
    secret = {"command": "x", "env": {"TOKEN": TOKEN}, "headers": {"Authorization": TOKEN}}
    write(root / ".mcp.json", json.dumps({"mcpServers": {"shared": secret, "refused": secret}}))
    user = {
        "mcpServers": {"mine": secret},
        "projects": {
            str(root): {
                "mcpServers": {"here": secret, "stopped": secret},
                "disabledMcpServers": ["stopped"],
                "disabledMcpjsonServers": ["refused"],
            },
            "/elsewhere": {"mcpServers": {"other": secret}},
        },
    }
    write(home / ".claude.json", json.dumps(user))
    found = connections.claude_servers(root, home, {})
    assert found == [
        Server("shared", "project", str(root / ".mcp.json")),
        Server("refused", "project", str(root / ".mcp.json"), off=True),
        Server("here", "local", "~/.claude.json"),
        Server("stopped", "local", "~/.claude.json", off=True),
        Server("mine", "user", "~/.claude.json"),
    ]
    # With no root, the user's own alone.
    assert [s.name for s in connections.claude_servers(None, home, {})] == ["mine"]
    # `CLAUDE_CONFIG_DIR` moves the user's file.
    write(tmp_path / "config" / ".claude.json", json.dumps({"mcpServers": {"moved": {}}}))
    env = {"CLAUDE_CONFIG_DIR": str(tmp_path / "config")}
    assert [s.name for s in connections.claude_servers(None, home, env)] == ["moved"]


def test_codex_s_servers_are_read_from_its_config(tmp_path: Path) -> None:
    home, root = tmp_path / "home", tmp_path / "project"
    write(
        home / ".codex" / "config.toml",
        f'[mcp_servers.repl]\ncommand = "node"\nenv = {{ TOKEN = "{TOKEN}" }}\n'
        '[mcp_servers.stopped]\ncommand = "x"\nenabled = false\n',
    )
    write(root / ".codex" / "config.toml", '[mcp_servers.local]\ncommand = "y"\n')
    assert connections.codex_servers(root, home, {}) == [
        Server("local", "project", str(root / ".codex" / "config.toml")),
        Server("repl", "user", "~/.codex/config.toml"),
        Server("stopped", "user", "~/.codex/config.toml", off=True),
    ]
    write(tmp_path / "ch" / "config.toml", "[mcp_servers.moved]\ncommand = 'z'\n")
    found = connections.codex_servers(None, home, {"CODEX_HOME": str(tmp_path / "ch")})
    assert [s.name for s in found] == ["moved"]


def test_a_file_that_is_missing_or_broken_names_no_server(tmp_path: Path) -> None:
    write(tmp_path / ".mcp.json", "{not json")
    write(tmp_path / ".codex" / "config.toml", "not = [toml")
    assert connections.claude_servers(tmp_path, tmp_path / "nobody", {}) == []
    assert connections.codex_servers(tmp_path, tmp_path / "nobody", {}) == []


def test_a_profile_s_settings_are_known_by_its_name_or_its_program() -> None:
    assert connections.reader_of(CLAUDE) == "claude"
    assert connections.reader_of(Profile("mine", "Mine", ("/opt/codex-acp", "-x"))) == "codex"
    assert connections.reader_of(Profile("other", "Other", ("gemini",))) is None


def test_the_rows_of_each_agent(tmp_path: Path) -> None:
    signed = AuthStatus("authenticated", (Account("me@example.com", active=True),))
    launch = Launch(argv=(), environment={}, removed=(), provider="")
    servers = {
        "claude": [
            Server("shared", "project", ".mcp.json"),
            Server("stopped", "user", "~/.claude.json", off=True),
        ],
        "codex": [Server("repl", "user", "~/.codex/config.toml")],
    }
    described = connections.describe(
        [
            seen(CLAUDE, auth=None, has_tools=False),
            seen(CODEX, auth=AuthStatus("unauthenticated"), passed=()),
            seen(CLAUDE, auth=signed, launch=launch, has_tools=True),
        ],
        lambda profile: servers[profile.name],
        tools=4,
        buffer_tools=True,
    )
    claude, codex = described["groups"]
    # A group for each agent, in the order of its oldest session.
    assert (claude["title"], codex["title"]) == ("Claude", "Codex")
    rows = [(r["name"], r["state"], r["detail"]) for r in claude["rows"]]
    assert rows == [
        ("Signed in: me@example.com", "signed-in", ""),
        ("rig", "connected", "Rig · connected · 4 tools"),
        ("shared", "configured", "project · configured"),
        ("stopped", "off", "user · off"),
    ]
    assert "cannot tell whether Claude connected" in claude["rows"][2]["title"]
    rows = [(r["name"], r["state"], r["detail"]) for r in codex["rows"]]
    assert rows == [
        ("Not signed in", "signed-out", ""),
        ("rig", "starting", "Rig · starting"),
        ("repl", "configured", "user · configured"),
    ]
    # No row takes a click but one that failed.
    assert not any("command" in row for group in (claude, codex) for row in group["rows"])


def test_a_server_that_failed_says_why_when_clicked() -> None:
    failures = {
        "rig": ("failed", "Connection closed."),
        "shared": ("needs-auth", ""),
    }
    described = connections.describe(
        [seen(failures=failures)],
        lambda profile: [Server("shared", "project", ".mcp.json")],
        tools=4,
        buffer_tools=True,
    )
    _, rig, shared = described["groups"][0]["rows"]
    assert (rig["state"], rig["detail"]) == ("failed", "Rig · failed")
    assert rig["title"].endswith("Claude said: Connection closed. Click to see it.")
    assert (rig["command"], rig["args"]) == ("agent.connections", ["rig"])
    assert (shared["state"], shared["detail"]) == ("needs-auth", "project · needs sign-in")
    assert shared["args"] == ["shared"]
    # What a click says is the row's whole tooltip.
    assert connections.lines(described, "rig") == [f"Claude: {rig['title']}"]
    assert connections.lines(described, "nothing") == []


def test_rig_s_server_is_off_with_its_option_and_the_sign_in_may_be_unknown() -> None:
    described = connections.describe(
        [seen(passed=())], lambda profile: [], tools=4, buffer_tools=False
    )
    sign_in, rig = described["groups"][0]["rows"]
    assert (sign_in["name"], sign_in["state"]) == ("Sign-in not reported", "unknown")
    assert (rig["state"], rig["detail"]) == ("off", "Rig · off")
    assert "agent_buffer_tools is off" in rig["title"]


def test_the_lines_of_the_command() -> None:
    described = connections.describe(
        [seen(has_tools=True)],
        lambda profile: [Server("shared", "project", ".mcp.json")],
        tools=1,
        buffer_tools=True,
    )
    assert connections.lines(described) == [
        "Claude: Sign-in not reported",
        "Claude: rig (Rig · connected · 1 tool)",
        "Claude: shared (project · configured)",
    ]
    empty = connections.describe([], lambda profile: [], tools=4, buffer_tools=True)
    assert empty == {"groups": [], "empty": connections.EMPTY}
    assert connections.lines(empty) == [connections.EMPTY]


def test_no_secret_of_a_settings_file_reaches_a_row(tmp_path: Path) -> None:
    home, root = tmp_path / "home", tmp_path / "project"
    secret = {
        "command": f"run --key {TOKEN}",
        "url": f"https://example.com/?key={TOKEN}",
        "env": {"API_KEY": TOKEN},
        "headers": {"Authorization": f"Bearer {TOKEN}"},
    }
    write(root / ".mcp.json", json.dumps({"mcpServers": {"s": secret}}))
    write(home / ".claude.json", json.dumps({"mcpServers": {"u": secret}}))
    write(home / ".codex" / "config.toml", f'[mcp_servers.c]\ncommand = "{TOKEN}"\n')
    described = connections.describe(
        [seen(CLAUDE), seen(CODEX)],
        lambda p: connections.READERS[p.name](root, home, {}),
        tools=4,
        buffer_tools=True,
    )
    assert TOKEN not in json.dumps(described)
    assert len(described["groups"][0]["rows"]) == 4
