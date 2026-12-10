"""Agents in the terminal panel, with no engine (doc/ACP.md 15): the program
that a vendor's hook runs, the socket that it reports to, what each vendor's
events say of a session, and the lines of a vendor's hooks file."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.agent import hook, hooks
from rig.agent.attention import BLOCKED, FINISHED, Waits
from rig.agent.hooks import ASKING, DONE, STARTED, VENDORS, WORKING

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs a Unix socket")

CLAUDE, CODEX, AGY = VENDORS["claude"], VENDORS["codex"], VENDORS["antigravity"]
COMMAND = hooks.command()

# What each vendor's program gives a hook, with the fields that it documents.
REPORTS: dict[str, dict[str, Any]] = {
    "claude": {
        "session_id": "78cc68d4",
        "transcript_path": "/h/.claude/projects/x/78cc68d4.jsonl",
        "cwd": "/h/project",
        "hook_event_name": "UserPromptSubmit",
        "permission_mode": "default",
        "prompt": "Why does the test fail — and where?",
    },
    "codex": {
        "session_id": "019b",
        "transcript_path": None,
        "cwd": "/h/project",
        "hook_event_name": "UserPromptSubmit",
        "model": "gpt-5.5",
        "turn_id": "t1",
        "prompt": "fix it",
    },
    "antigravity": {
        "conversationId": "c-1",
        "workspacePaths": ["/h/project"],
        "modelName": "gemini-3-pro",
        "lastUserInput": "fix it",
        "hookEventName": "PreInvocation",
        "cwd": "/h/.gemini/config",
        "invocationNum": 0,
    },
}


@pytest.fixture
def short_dir() -> Iterator[Path]:
    """A directory whose path is short enough for a socket."""
    with tempfile.TemporaryDirectory(prefix="rig", dir="/tmp") as made:
        yield Path(made)


class Listener:
    """A socket that takes one line from each program that connects, and
    answers with what ANSWER makes of it.  With no answer it says nothing
    and keeps the connection."""

    def __init__(self, path: Path, answer: Callable[[bytes], bytes | None]) -> None:
        self.path, self.answer = path, answer
        self.lines: list[bytes] = []
        self.kept: list[socket.socket] = []
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(str(path))
        self.sock.listen()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            line = conn.makefile("rb").readline()
            self.lines.append(line)
            reply = self.answer(line)
            if reply is None:
                self.kept.append(conn)
                continue
            conn.sendall(reply)
            conn.close()

    def close(self) -> None:
        self.sock.close()
        for conn in self.kept:
            conn.close()


def run_hook(
    report: Any, *, path: Path | None = None, token: str = "t0", text: str | None = None
) -> subprocess.CompletedProcess[bytes]:
    """Run the hook's command as a vendor does: with a shell, and with the
    event on its input."""
    env = {k: v for k, v in os.environ.items() if k not in (hook.SOCKET, hook.TOKEN)}
    if path is not None:
        env |= {hook.SOCKET: str(path), hook.TOKEN: token}
    data = text if text is not None else json.dumps(report)
    return subprocess.run(  # noqa: S602 - the command is ours, and a vendor runs it so
        COMMAND, shell=True, input=data.encode(), capture_output=True, env=env, timeout=30
    )


# -- the program that a hook runs ---------------------------------------------------------


def test_the_command_is_the_same_text_every_time() -> None:
    assert hooks.command("/opt/py thon/bin/python") == (
        f"'/opt/py thon/bin/python' -I {hooks.HOOK} 2>/dev/null || true"
    )
    assert hooks.command() == hooks.command() and hooks.ours(hooks.command())
    assert str(hooks.HOOK).replace(os.sep, "/").endswith(hooks.MARK)
    assert not hooks.ours("python3 ~/.codex/hooks/mine.py") and not hooks.ours(None)


@pytest.mark.parametrize("vendor", sorted(REPORTS))
def test_the_hook_sends_what_the_vendor_gave_with_the_token(vendor: str, short_dir: Path) -> None:
    listener = Listener(short_dir / "s", lambda line: b"{}\n")
    try:
        done = run_hook(REPORTS[vendor], path=listener.path, token="abc")
    finally:
        listener.close()
    # It says nothing to the agent, so it decides nothing for it.
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")
    assert [json.loads(line) for line in listener.lines] == [
        {"token": "abc", "report": REPORTS[vendor]}
    ]
    assert listener.lines[0].count(b"\n") == 1


def test_the_hook_prints_what_the_answer_asks_for(short_dir: Path) -> None:
    listener = Listener(short_dir / "s", lambda line: b'{"print": "Fable \xc2\xb7 ctx 12%"}\n')
    try:
        done = run_hook({"model": {"display_name": "Fable"}}, path=listener.path)
    finally:
        listener.close()
    assert (done.returncode, done.stdout.decode()) == (0, "Fable · ctx 12%\n")


def test_with_no_socket_the_hook_does_nothing() -> None:
    started = time.monotonic()
    done = run_hook(REPORTS["claude"])
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")
    # Fact F12: it must cost an agent nothing to speak of.  The limit here
    # is loose, for a machine that is busy with other tests.
    assert time.monotonic() - started < 2.0


def test_with_a_socket_that_is_not_there_the_hook_does_nothing(short_dir: Path) -> None:
    done = run_hook(REPORTS["codex"], path=short_dir / "none")
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")


def test_a_socket_that_does_not_answer_is_given_up(short_dir: Path) -> None:
    listener = Listener(short_dir / "s", lambda line: None)
    try:
        started = time.monotonic()
        with pytest.raises(OSError):  # noqa: PT011 - a timeout is one
            hook.exchange(str(listener.path), b"{}\n", limit=0.2)
        assert 0.15 < time.monotonic() - started < 1.5
    finally:
        listener.close()


def test_the_whole_program_gives_up_a_socket_that_does_not_answer(short_dir: Path) -> None:
    listener = Listener(short_dir / "s", lambda line: None)
    try:
        started = time.monotonic()
        done = run_hook(REPORTS["claude"], path=listener.path)
        taken = time.monotonic() - started
    finally:
        listener.close()
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")
    assert hook.LIMIT - 0.2 < taken < hook.LIMIT + 3


@pytest.mark.parametrize("text", ["not json", "[1, 2]", '"text"'])
def test_input_that_is_no_event_is_not_sent(text: str, short_dir: Path) -> None:
    listener = Listener(short_dir / "s", lambda line: b'{"print": "x"}\n')
    try:
        done = run_hook(None, path=listener.path, text=text)
    finally:
        listener.close()
    assert (done.returncode, done.stdout, listener.lines) == (0, b"", [])


def test_an_answer_that_is_not_what_was_agreed_prints_nothing() -> None:
    assert hook.shown(b'{"print": "a"}') == "a"
    for answer in (b"", b"{}", b"nonsense", b"[1]", b'{"print": 3}', b'{"decision": "block"}'):
        assert hook.shown(answer) == ""
    assert hook.message("t", b"") == b'{"token": "t", "report": {}}\n'


def test_a_command_whose_program_is_gone_still_succeeds_and_says_nothing() -> None:
    # A hook that is left in a vendor's file after Rig has gone must not
    # stop the vendor's program: status 2 would block what it was doing.
    for gone in (hooks.command("/nonexistent/python"), COMMAND.replace("hook.py", "gone.py")):
        done = subprocess.run(  # noqa: S602
            gone, shell=True, input=b"{}", capture_output=True, timeout=30
        )
        assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")


def test_the_hook_imports_nothing_of_rig() -> None:
    code = (
        "import runpy, sys; sys.argv = ['hook']\n"
        "try:\n    runpy.run_path(sys.argv[1] if False else HOOK, run_name='hook')\n"
        "finally:\n    print(sorted(m for m in sys.modules if m.split('.')[0] == 'rig'))\n"
    ).replace("HOOK", repr(str(hooks.HOOK)))
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, timeout=30, check=True
    )
    assert done.stdout.strip() == b"[]"


# -- what the events say -------------------------------------------------------------------


def after(vendor: hooks.Vendor, *events: str | dict[str, Any], state: str = STARTED) -> str:
    for event in events:
        report = {vendor.key: event} if isinstance(event, str) else event
        state = hooks.advance(vendor, state, report)
    return state


def test_the_states_of_claude() -> None:
    assert after(CLAUDE, "SessionStart") == STARTED
    assert after(CLAUDE, "UserPromptSubmit") == WORKING
    assert after(CLAUDE, "UserPromptSubmit", "PermissionRequest") == ASKING
    # A tool that has run says that the question was answered.
    assert after(CLAUDE, "UserPromptSubmit", "PermissionRequest", "PostToolUse") == WORKING
    assert after(CLAUDE, "UserPromptSubmit", "PostToolUse", "Stop") == DONE
    # A tool that ends after the turn does not start it again.
    assert after(CLAUDE, "UserPromptSubmit", "Stop", "PostToolUse") == DONE
    assert after(CLAUDE, "UserPromptSubmit", "Stop", "SessionStart") == STARTED
    # Compacting the context in the middle of a turn starts a session too.
    compacted = {"hook_event_name": "SessionStart", "source": "compact"}
    assert after(CLAUDE, "UserPromptSubmit", compacted) == WORKING
    # An event that Rig does not hook, or does not know, changes nothing.
    assert after(CLAUDE, "UserPromptSubmit", "PreToolUse", "SubagentStop", {}) == WORKING
    assert after(CLAUDE, {"hook_event_name": 3}, {"hookEventName": "Stop"}) == STARTED


def test_the_notifications_of_claude() -> None:
    def notified(kind: str, state: str) -> str:
        report = {"hook_event_name": "Notification", "notification_type": kind}
        return hooks.advance(CLAUDE, state, report)

    for kind in ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog"):
        assert notified(kind, WORKING) == ASKING
    # A minute with no prompt is the only sign of a turn that the user stopped.
    assert notified("idle_prompt", WORKING) == DONE and notified("idle_prompt", ASKING) == DONE
    assert notified("idle_prompt", STARTED) == STARTED and notified("idle_prompt", DONE) == DONE
    assert notified("auth_success", WORKING) == WORKING


def test_the_states_of_codex() -> None:
    assert after(CODEX, "SessionStart", "UserPromptSubmit") == WORKING
    assert after(CODEX, "UserPromptSubmit", "PermissionRequest") == ASKING
    assert after(CODEX, "UserPromptSubmit", "PermissionRequest", "PostToolUse") == WORKING
    assert after(CODEX, "UserPromptSubmit", "Stop") == DONE
    # A turn that the user stopped is not announced as one that ended.
    assert after(CODEX, "UserPromptSubmit", "Interrupt") == STARTED
    assert after(CODEX, "UserPromptSubmit", "Notification") == WORKING


def test_antigravity_is_working_or_done() -> None:
    assert after(AGY, "SessionStart") == STARTED
    assert after(AGY, "PreInvocation") == WORKING
    assert after(AGY, "PreInvocation", "PreToolUse", "PostToolUse") == WORKING
    assert after(AGY, "PreInvocation", "Stop") == DONE
    # It has no event for a question, and its field has another name.
    assert ASKING not in AGY.events.values()
    assert after(AGY, {"hook_event_name": "Stop"}, state=WORKING) == WORKING


# -- the plan's limit (15.4) ---------------------------------------------------------------

STATUS = {
    "session_id": "78cc68d4",
    "model": {"id": "claude-fable-5-2", "display_name": "Fable 5.2"},
    "context_window": {"context_window_size": 1000000, "used_percentage": 11.6},
    "rate_limits": {
        "five_hour": {"used_percentage": 41.6, "resets_at": 1738425600},
        "seven_day": {"used_percentage": 18.2, "resets_at": 1738857600},
    },
}


def test_the_share_of_the_limits_that_is_used() -> None:
    assert hooks.limits(STATUS) == {"5h": 41.6, "7d": 18.2}
    assert hooks.limit_text({"5h": 41.6, "7d": 18.2}) == "5h 42% · 7d 18%"
    # Each window may be missing, and so may all of it: an account with no
    # plan, or a session that has had no answer yet.
    only = {"rate_limits": {"seven_day": {"used_percentage": 3}}}
    assert hooks.limits(only) == {"7d": 3.0} and hooks.limit_text({"7d": 3.0}) == "7d 3%"
    assert hooks.limits({"rate_limits": {"five_hour": {"used_percentage": None}}}) == {}
    assert hooks.limits({"model": {}}) is None and hooks.limits({"rate_limits": "?"}) is None


def test_the_line_that_claude_shows() -> None:
    assert hooks.status_text(STATUS) == "Fable 5.2 · ctx 12%"
    early = {"model": {"id": "claude-fable-5-2"}, "context_window": {"used_percentage": None}}
    assert hooks.status_text(early) == "claude-fable-5-2"
    assert hooks.status_text({}) == "" and hooks.status_text({"model": "x"}) == ""


# -- the sessions and the socket ------------------------------------------------------------


def sent(session: hooks.TerminalSession, report: dict[str, Any]) -> bytes:
    return json.dumps({"token": session.token, "report": report}).encode() + b"\n"


def test_a_report_changes_the_state_and_answers_with_nothing() -> None:
    server = hooks.Server()
    seen: list[tuple[str, str, str]] = []
    server.reported = lambda session, before: seen.append((session.name, before, session.state))
    session = server.add("claude", "Claude", CLAUDE)
    assert len(bytes.fromhex(session.token)) == 16 and session.state == STARTED
    assert server.answer(sent(session, REPORTS["claude"])) == b"{}\n"
    # A hook of Rig's returns no decision, whatever the event.
    for event in ("PermissionRequest", "Stop", "SessionStart"):
        assert server.answer(sent(session, {"hook_event_name": event})) == b"{}\n"
    assert seen == [
        ("claude", STARTED, WORKING),
        ("claude", WORKING, ASKING),
        ("claude", ASKING, DONE),
        ("claude", DONE, STARTED),
    ]


def test_a_session_keeps_since_when_it_waits() -> None:
    """doc/SUPERVISION.md 4: when its program began to ask, and when its
    last turn ended."""
    session = hooks.Server().add("claude", "Claude", CLAUDE)
    mine = session.attention

    def report(event: str, **more: Any) -> None:
        session.take({"hook_event_name": event, **more})

    report("UserPromptSubmit")
    assert (session.asked, mine.ended, mine.requests) == (None, None, 0)
    assert session.waits() is None
    # A question blocks the session since it was asked, and is one request.
    report("PermissionRequest")
    asked = session.asked
    assert asked is not None and mine.requests == 1
    assert session.waits() == Waits(BLOCKED, asked, asks=True)
    # The same question, said again by another event, is the same request.
    report("Notification", notification_type="permission_prompt")
    assert (session.asked, mine.requests) == (asked, 1)
    # The program goes on: it asks nothing.
    report("PostToolUse")
    assert session.asked is None and session.waits() is None
    # A turn that ends is finished until the user looks, and a new prompt
    # leaves nothing that has ended.
    report("Stop")
    ended = mine.ended
    assert ended is not None and session.waits() == Waits(FINISHED, ended)
    mine.look(ended)
    assert session.waits() is None
    report("UserPromptSubmit")
    assert mine.ended is None and session.waits() is None
    report("PermissionRequest")
    assert mine.requests == 2


def test_a_report_with_a_token_that_no_session_has_is_dropped() -> None:
    server = hooks.Server()
    server.reported = lambda session, before: pytest.fail("a report was taken")
    session = server.add("claude", "Claude", CLAUDE)
    report = {"hook_event_name": "Stop"}
    for line in (
        json.dumps({"token": "0" * 32, "report": report}).encode(),
        json.dumps({"token": None, "report": report}).encode(),
        json.dumps({"report": report}).encode(),
        json.dumps({"token": session.token, "report": "Stop"}).encode(),
        json.dumps([session.token, report]).encode(),
        b"not json",
        b"",
        # Nothing but a report is taken: this is not the engine's socket.
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eval", "params": ["1"]}).encode(),
    ):
        assert server.answer(line) is None
    assert session.state == STARTED
    # A session that has gone is one that no token names.
    server.remove(session)
    assert server.answer(sent(session, report)) is None and session.state == STARTED


def test_each_session_has_a_token_of_its_own() -> None:
    server = hooks.Server()
    one, two = server.add("claude", "Claude", CLAUDE), server.add("codex", "Codex", CODEX)
    assert one.token != two.token
    server.answer(sent(two, {"hook_event_name": "UserPromptSubmit"}))
    assert (one.state, two.state) == (STARTED, WORKING)


def test_the_status_line_of_claude_reports_the_limits() -> None:
    server = hooks.Server()
    session = server.add("claude", "Claude", CLAUDE)
    assert json.loads(server.answer(sent(session, STATUS)) or b"") == {
        "print": "Fable 5.2 · ctx 12%"
    }
    assert session.limits == {"5h": 41.6, "7d": 18.2} and session.state == STARTED
    # A run of the status line that says nothing of the limits keeps them.
    early = {"model": {"display_name": "Fable 5.2"}}
    assert json.loads(server.answer(sent(session, early)) or b"") == {"print": "Fable 5.2"}
    assert session.limits == {"5h": 41.6, "7d": 18.2}
    # The other vendors have no such command, and nothing is printed for them.
    other = server.add("codex", "Codex", CODEX)
    assert server.answer(sent(other, STATUS)) == b"{}\n" and other.limits == {}
    unknown = server.add("x", "X", None)
    assert server.answer(sent(unknown, {"hook_event_name": "Stop"})) == b"{}\n"
    assert unknown.state == STARTED


def test_the_socket_is_the_users_alone_and_answers_the_hook(short_dir: Path) -> None:
    path = short_dir / "agent-1.sock"
    path.write_text("left by a process that had this number before")
    keep = short_dir / "agent-1-claude.json"
    keep.write_text("{}")

    async def scene() -> tuple[int, bytes, bytes, bytes]:
        server = hooks.Server()
        session = server.add("claude", "Claude", CLAUDE)
        await server.start(path)
        await server.start(path)  # served already: nothing is done
        server.files.add(keep)
        mode = stat.S_IMODE(path.stat().st_mode)
        good = await asyncio.to_thread(hook.exchange, str(path), sent(session, STATUS))
        wrong = json.dumps({"token": "f" * 32, "report": STATUS}).encode() + b"\n"
        dropped = await asyncio.to_thread(hook.exchange, str(path), wrong)
        long = await asyncio.to_thread(hook.exchange, str(path), b"x" * (hook.MOST + 10) + b"\n")
        server.close()
        return mode, good, dropped, long

    mode, good, dropped, long = asyncio.run(scene())
    assert mode == 0o600
    assert json.loads(good) == {"print": "Fable 5.2 · ctx 12%"}
    # A report that is dropped is not answered: the connection is closed.
    assert (dropped, long) == (b"", b"")
    assert not path.exists() and not keep.exists()


# -- the hooks, as a vendor's settings hold them ------------------------------------------

MINE = "python3 ~/.codex/hooks/mine.py"
OLD = "/old/python -I /old/site-packages/rig/agent/hook.py 2>/dev/null || true"


def test_the_settings_that_claude_is_given_for_one_run() -> None:
    made = hooks.claude_settings(COMMAND, status_line=True)
    assert sorted(made) == ["hooks", "statusLine"]
    assert sorted(made["hooks"]) == [
        "Notification",
        "PermissionRequest",
        "PostToolUse",
        "SessionStart",
        "Stop",
        "UserPromptSubmit",
    ]
    for groups in made["hooks"].values():
        assert groups == [{"hooks": [{"type": "command", "command": COMMAND, "timeout": 3}]}]
    assert made["statusLine"] == {"type": "command", "command": COMMAND}
    assert "statusLine" not in hooks.claude_settings(COMMAND, status_line=False)


def test_where_each_vendor_keeps_the_users_hooks() -> None:
    home = Path("/h")
    assert hooks.hooks_file(CLAUDE, {}, home) is None  # given for each run
    assert hooks.hooks_file(CODEX, {}, home) == Path("/h/.codex/hooks.json")
    assert hooks.hooks_file(CODEX, {"CODEX_HOME": "/c"}, home) == Path("/c/hooks.json")
    assert hooks.hooks_file(AGY, {"CODEX_HOME": "/c"}, home) == Path("/h/.gemini/config/hooks.json")


def test_hooks_for_codex_in_a_file_that_does_not_exist() -> None:
    made = hooks.with_hooks(None, CODEX, COMMAND, "~/.codex/hooks.json")
    data = json.loads(made)
    assert list(data) == ["hooks"] and sorted(data["hooks"]) == sorted(CODEX.events)
    assert data["hooks"]["Stop"] == [
        {"hooks": [{"type": "command", "command": COMMAND, "timeout": 3}]}
    ]
    assert made.endswith("}\n") and hooks.has_hooks(made, CODEX, COMMAND)
    # Adding them again changes nothing, and taking them out leaves nothing.
    assert hooks.with_hooks(made, CODEX, COMMAND, "f") is made
    assert hooks.without(made, CODEX, "f") is None
    assert not hooks.has_hooks(None, CODEX, COMMAND) and not hooks.has_hooks("", CODEX, COMMAND)


def test_hooks_for_codex_beside_hooks_that_are_there_already() -> None:
    theirs = {
        "description": "my hooks",
        "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": MINE}]}],
            "Stop": [{"hooks": [{"type": "command", "command": MINE, "timeout": 30}]}],
            "PostCompact": [],
        },
    }
    before = json.dumps(theirs, indent=4)
    made = hooks.with_hooks(before, CODEX, COMMAND, "f")
    data = json.loads(made)
    # What was there is as it was, and Rig's hook is after it.
    assert data["description"] == "my hooks"
    assert data["hooks"]["PreToolUse"] == theirs["hooks"]["PreToolUse"]
    assert data["hooks"]["Stop"] == [
        *theirs["hooks"]["Stop"],
        {"hooks": [{"type": "command", "command": COMMAND, "timeout": 3}]},
    ]
    assert hooks.has_hooks(made, CODEX, COMMAND) and not hooks.has_hooks(before, CODEX, COMMAND)
    # The lines that are shown before anything is written are the new ones.
    lines = hooks.changes(before, made)
    assert any(line.startswith("+") and hooks.MARK in line for line in lines)
    assert all(MINE not in line for line in lines if line.startswith(("+", "-")))
    # Taking Rig's hooks out gives back what the user had, an empty list too.
    assert json.loads(hooks.without(made, CODEX, "f") or "") == theirs
    # A file with none of Rig's hooks is not written again.
    assert hooks.without(before, CODEX, "f") is before


def test_hooks_that_an_older_command_made_are_replaced() -> None:
    old = hooks.with_hooks(None, CODEX, OLD, "f")
    assert hooks.ours(OLD) and not hooks.has_hooks(old, CODEX, COMMAND)
    made = json.loads(hooks.with_hooks(old, CODEX, COMMAND, "f"))
    assert made == json.loads(hooks.with_hooks(None, CODEX, COMMAND, "f"))
    # A hook of Rig's in a group with a hook of the user's goes, and the group stays.
    mixed = {"hooks": {"Stop": [{"hooks": [hooks.handler(MINE), hooks.handler(OLD)]}]}}
    assert json.loads(hooks.without(json.dumps(mixed), CODEX, "f") or "") == {
        "hooks": {"Stop": [{"hooks": [hooks.handler(MINE)]}]}
    }


def test_hooks_for_antigravity_are_a_named_set() -> None:
    theirs = {"lint": {"enabled": True, "Stop": [{"command": "~/bin/lint.sh"}]}}
    made = hooks.with_hooks(json.dumps(theirs), AGY, COMMAND, "f")
    data = json.loads(made)
    assert data["lint"] == theirs["lint"] and sorted(data["rig"]) == sorted(AGY.events)
    assert data["rig"]["PreInvocation"] == [{"type": "command", "command": COMMAND, "timeout": 3}]
    assert hooks.has_hooks(made, AGY, COMMAND)
    assert hooks.with_hooks(made, AGY, COMMAND, "f") is made
    assert json.loads(hooks.without(made, AGY, "f") or "") == theirs
    assert hooks.without(hooks.with_hooks(None, AGY, COMMAND, "f"), AGY, "f") is None
    # A set that an older command made is replaced.
    old = hooks.with_hooks(None, AGY, OLD, "f")
    assert json.loads(hooks.with_hooks(old, AGY, COMMAND, "f"))["rig"] == data["rig"]


def test_what_a_user_added_to_rigs_set_for_antigravity_stays() -> None:
    mine = {"command": "~/bin/rig-build.sh"}
    group = {"matcher": "run_command", "hooks": [mine]}
    added = json.loads(hooks.with_hooks(None, AGY, OLD, "f"))
    added["rig"]["Stop"].append(mine)
    added["rig"]["PreToolUse"] = [group]
    added["rig"]["enabled"] = True
    text = json.dumps(added)
    # Installing again replaces Rig's hooks and nothing else.
    again = json.loads(hooks.with_hooks(text, AGY, COMMAND, "f"))["rig"]
    assert again["Stop"] == [mine, hooks.handler(COMMAND)]
    assert again["PreToolUse"] == [group] and again["enabled"] is True
    assert again["PreInvocation"] == [hooks.handler(COMMAND)]
    # Taking Rig's hooks out leaves the set with what the user added.
    assert json.loads(hooks.without(text, AGY, "f") or "") == {
        "rig": {"Stop": [mine], "PreToolUse": [group], "enabled": True}
    }
    # A set of the user's that has Rig's name gains Rig's hooks, and loses only them.
    named = json.dumps({"rig": {"Stop": [mine]}})
    assert hooks.without(named, AGY, "f") is named
    both = hooks.with_hooks(named, AGY, COMMAND, "f")
    assert json.loads(both)["rig"]["Stop"] == [mine, hooks.handler(COMMAND)]
    assert json.loads(hooks.without(both, AGY, "f") or "") == json.loads(named)
    for text, said in (
        ('{"rig": []}', "f has `rig` that is not a table"),
        ('{"rig": {"Stop": {}}}', "f has `rig.Stop` that is not a list"),
    ):
        with pytest.raises(hooks.HooksError, match=said):
            hooks.with_hooks(text, AGY, COMMAND, "f")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("{not json", "f is not JSON, so it is left alone"),
        ("[]", "f does not hold a JSON object"),
        ('{"hooks": []}', "f has `hooks` that are not a table"),
        ('{"hooks": {"Stop": {}}}', "f has `hooks.Stop` that is not a list"),
    ],
)
def test_a_file_that_is_not_what_the_vendor_reads_is_left_alone(text: str, said: str) -> None:
    with pytest.raises(hooks.HooksError, match=said):
        hooks.with_hooks(text, CODEX, COMMAND, "f")
    assert not hooks.has_hooks(text, CODEX, COMMAND)


def test_the_lines_that_change() -> None:
    assert hooks.changes(None, '{\n  "a": 1\n}\n') == ["+{", '+  "a": 1', "+}"]
    assert hooks.changes('{\n  "a": 1\n}\n', None) == ["-{", '-  "a": 1', "-}"]
    assert hooks.changes("a\nb\n", "a\nb\n") == []


def test_every_vendor_that_a_profile_may_name_is_known() -> None:
    from rig.agent import profiles

    assert sorted(VENDORS) == sorted(profiles.HOOKS)
    made = profiles.from_option(
        "mine", {"command": ["mine-acp"], "needs": "mine", "hooks": "codex"}
    )
    assert made.hooks == "codex" and profiles.from_option("x", {"command": ["x"]}).hooks == ""
