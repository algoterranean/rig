"""Agents in the terminal panel (doc/ACP.md 15), under `HeadlessUI`: a
stand-in for a vendor's program (`tests/vendorkit.py`) runs in a terminal
and reports through its hooks, as `claude`, `codex` and `agy` do.  No test
needs an account, and none touches the hooks of whoever runs the tests: the
engine has a home directory of its own."""

from __future__ import annotations

import json
import os
import re
import stat
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import vendorkit

from rig.agent import hooks
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs a pseudo-terminal")

WORKBENCH = {"capabilities": ["panels", "workbench"]}
TS = "_agent.terminal_sessions()[-1]"
NO_HOOK = "'' ''"  # what a hook of Rig's printed: nothing, on either output


@pytest.fixture
def home(tmp_path: Path) -> Path:
    made = tmp_path / "home"
    made.mkdir()
    return made


@pytest.fixture
def engine(tmp_path: Path, home: Path) -> Iterator[Any]:
    env = {
        "RIG_DATA_DIR": str(tmp_path / "data"),
        "SHELL": "/bin/sh",
        "HOME": str(home),
        "KIT_API_KEY": "sk-1",
    }
    with running_engine(env=env) as path:
        yield path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = (tmp_path / "alpha").resolve()
    root.mkdir()
    return root


@pytest.fixture
def ui(engine: Any, project: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as session:
        session.eval(
            "from rig import paths; from rig.std import agent as _agent; "
            "from rig.std.terminal import terminal_of; "
            f"_f = ed.frames[{session.frame_id}]"
        )
        session.call("project.add", str(project))
        yield session


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def until(ui: HeadlessUI, test: Callable[[], bool], seconds: float = 15.0) -> None:
    deadline = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)
        ui.idle()


def define(ui: HeadlessUI, tmp_path: Path, vendor: str = "claude", **fields: Any) -> None:
    """Add an agent `kit` whose own program is the stand-in, with the hooks
    of VENDOR.  Its tab is named for the vendor's program."""
    program = {"claude": "claude", "codex": "codex", "antigravity": "agy"}[vendor]
    entry = {
        "command": ["kit-acp"],
        "title": "Kit",
        "needs": vendorkit.command(program, tmp_path / "bin"),
        "hooks": vendor,
        "remove": ["KIT_API_KEY"],
        **({"env": {"CODEX_HOME": str(tmp_path / "codex")}} if vendor == "codex" else {}),
        **fields,
    }
    root = value(ui, "str(_f.workspace.root)")
    ui.eval(
        f"ed.options.agents = {{'kit': {entry!r}}}\n"
        "from rig import trust as _trust; from pathlib import Path as _Path\n"
        f"_trust.agree('trusted-agents.json', 'agents', _Path({root!r}), 'kit', 'yes')"
    )


def screen(ui: HeadlessUI, session: str = TS) -> str:
    return value(ui, f"{session}.buffer.text")


def start(ui: HeadlessUI) -> None:
    count = value(ui, "len(_agent.terminal_sessions())")
    ui.call("agent.terminal", "kit")
    until(ui, lambda: value(ui, "len(_agent.terminal_sessions())") == count + 1)
    until(ui, lambda: "ready" in screen(ui))


def typed(ui: HeadlessUI, line: str, expect: str | None = None, session: str = TS) -> None:
    """Type LINE in the terminal of the newest session, and wait for the
    program to say that it has done it."""
    expect = expect or f"did {line.split()[-1 if line.startswith('forged') else 0]}:"
    seen = screen(ui, session).count(expect)
    ui.eval(f"terminal_of({session}.buffer).write({line + chr(10)!r})")
    until(ui, lambda: screen(ui, session).count(expect) > seen)


def state(ui: HeadlessUI, session: str = TS) -> str:
    return value(ui, f"{session}.state")


def left(ui: HeadlessUI) -> list[str]:
    ui.idle()
    return [item["text"] for item in ui.model.status[0] if item["text"].startswith("◆")]


def right(ui: HeadlessUI) -> list[str]:
    ui.idle()
    return [item["text"] for item in ui.model.status[1]]


def ask(ui: HeadlessUI, command: str, agent: str = "kit") -> None:
    """Run COMMAND as a person does, so that what it asks can be answered.
    It is typed in a window: in a terminal every key is the program's."""
    ui.eval("_f.focus_view(_f.window)")
    ui.keys("M-x")
    ui.type(command)
    ui.keys("<return>")
    ui.type(agent)
    ui.keys("<return>")


def answer(ui: HeadlessUI, text: str) -> None:
    ui.type(text)
    ui.keys("<return>")


def hide(ui: HeadlessUI) -> None:
    """Hide the terminal panel, which has the keyboard."""
    ui.call("terminal.toggle")
    assert not ui.panels()["terminal"]["visible"]


# -- the state, the status bar and the bell --------------------------------------------


def test_an_agent_in_the_terminal_panel_reports_its_state(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path)
    start(ui)
    # It is a tab of the terminal panel, which has the keyboard.
    panel = ui.panels()["terminal"]
    assert panel["visible"] and [tab["title"] for tab in panel["tabs"]] == ["claude"]
    assert value(ui, f"_f.focus.buffer is {TS}.buffer")
    assert value(ui, f"({TS}.label, {TS}.title, {TS}.state, {TS}.workspace.name)") == (
        "claude",
        "Kit",
        "started",
        "alpha",
    )
    assert left(ui) == [] and ui.message == "Not passed to Kit: KIT_API_KEY"
    # The program has the socket and its token, and not the API key.
    typed(ui, "env KIT_API_KEY", "KIT_API_KEY is not set")
    typed(ui, "env RIG_AGENT_SOCKET", "RIG_AGENT_SOCKET is /")
    socket_path = Path(value(ui, "str(_agent.hook_server().path)"))
    assert socket_path.name == f"agent-{value(ui, '__import__("os").getpid()')}.sock"
    assert stat.S_IMODE(socket_path.stat().st_mode) == 0o600
    typed(ui, "env RIG_AGENT_TOKEN", f"RIG_AGENT_TOKEN is {value(ui, f'{TS}.token')}")
    # Each event of the vendor's is a state, and an item in the status bar.
    typed(ui, "SessionStart")
    assert state(ui) == "started" and left(ui) == []
    typed(ui, "UserPromptSubmit")
    assert state(ui) == "working" and left(ui) == ["◆ claude: working"]
    bells = ui.model.bells
    typed(ui, "PermissionRequest")
    assert state(ui) == "asking" and left(ui) == ["◆ claude: needs you"]
    typed(ui, "PostToolUse")
    assert left(ui) == ["◆ claude: working"]
    typed(ui, "Notification permission_prompt")
    assert left(ui) == ["◆ claude: needs you"]
    typed(ui, "Stop")
    # The terminal is on screen, so nothing is rung and nothing is left to see.
    assert state(ui) == "done" and left(ui) == [] and ui.model.bells == bells
    # A hook of Rig's printed nothing each time, so it decided nothing.
    for event in ("SessionStart", "UserPromptSubmit", "PermissionRequest", "Stop"):
        assert f"did {event}: 0 {NO_HOOK}" in screen(ui).replace("\n", "")
    # The list of sessions has it, and it goes when the program does.  Its
    # turn ended on screen, so it does not wait.
    ui.call("agent.list")
    assert value(ui, "ed.buffers.get('*agents*').text") == (
        "Sessions: 1 idle.\n\n      claude  alpha  idle   in the terminal panel\n"
    )
    ui.eval(f"terminal_of({TS}.buffer).write('quit\\n')")
    until(ui, lambda: value(ui, "len(_agent.terminal_sessions())") == 0)
    until(ui, lambda: value(ui, "ed.buffers.get('*agents*').text") == "No sessions.\n\n")


def test_the_board_has_both_kinds_of_session_in_the_order_in_which_they_started(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    # A terminal session, then a conversation, then a terminal session, and
    # the board is shown for the first time after all three.  A session has
    # its place from when it starts, and not from when its line is written.
    define(ui, tmp_path)
    start(ui)
    root = value(ui, "str(_f.workspace.root)")
    ui.eval(f"_agent._brought_back(_f, {{'agent': 'kit', 'session': 's', 'root': {root!r}}})")
    start(ui)
    ui.call("agent.list")
    listed = value(ui, "ed.buffers.get('*agents*').text").splitlines()
    assert [line.split()[:2] for line in listed[2:]] == [
        ["claude", "alpha"],
        ["kit", "alpha"],
        ["claude", "2"],
    ]


def test_a_turn_that_ends_in_a_terminal_is_said_when_the_user_finishes_something(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path)
    start(ui)
    ui.eval(f"_ts = {TS}\nfrom rig.std import agent_budget as _budget")
    hide(ui)
    typed(ui, "UserPromptSubmit", session="_ts")
    bells = ui.model.bells
    ui.eval("ed.message('quiet')")
    # The turn ends while nobody looks: the status bar says so, and no more.
    typed(ui, "Stop", session="_ts")
    until(ui, lambda: left(ui) == ["◆ claude: done"])
    assert ui.message == "quiet" and ui.model.bells == bells
    assert value(ui, "[(n.session is _ts, n.kind) for n in _budget.budget().held]") == [
        (True, "finished")
    ]
    # A prompt that is sent in the terminal of another session is a boundary.
    start(ui)
    assert value(ui, f"{TS} is not _ts and _f.focus.buffer is {TS}.buffer")
    assert left(ui) == ["◆ claude: done"]
    typed(ui, "UserPromptSubmit")
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Kit has ended its turn (alpha)"
    assert value(ui, "_budget.budget().held") == []
    # A turn that ends while no frame has the keyboard is held too, as a
    # conversation's is, and nobody is told until a frame has it again.
    ui.eval(f"_other = {TS}\n_last, ed.last_frame = ed.last_frame, None")
    hide(ui)
    ui.eval("ed.last_frame = None")
    typed(ui, "Stop", session="_other")
    until(ui, lambda: value(ui, "_other.state") == "done")
    assert value(ui, "ed.last_frame") is None
    assert value(ui, "[(n.session is _other, n.kind) for n in _budget.budget().held]") == [
        (True, "finished")
    ]
    assert ui.model.bells == bells + 1
    ui.eval("ed.last_frame = _last")


def test_an_agent_that_is_not_on_screen_rings_when_it_wants_an_answer(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path)
    start(ui)
    # Nothing is held and no bell is left out: the budget has tests of its own.
    ui.eval(f"_ts = {TS}\ned.options.agent_notify_when = 'at_once'")
    hide(ui)
    typed(ui, "UserPromptSubmit", session="_ts")
    bells = ui.model.bells
    typed(ui, "PermissionRequest", session="_ts")
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Kit needs you in its terminal (alpha)"
    assert left(ui) == ["◆ claude: needs you"]
    # The same question, said again by another event, rings nothing more.
    typed(ui, "Notification permission_prompt", session="_ts")
    assert ui.model.bells == bells + 1
    # The item is a link to the tab of the terminal panel.
    index = [item["text"] for item in ui.model.status[0]].index("◆ claude: needs you")
    assert ui.model.status[0][index]["title"] == "Kit: show its terminal"
    ui.client.notify("ui.status", "left", index)
    until(ui, lambda: ui.panels()["terminal"]["visible"])
    assert value(ui, "_f.focus.buffer is _ts.buffer")
    # A turn that ends while nobody looks is said, and stays until somebody does.
    hide(ui)
    typed(ui, "Stop", session="_ts")
    until(ui, lambda: left(ui) == ["◆ claude: done"])
    assert ui.message == "Kit has ended its turn (alpha)" and ui.model.bells == bells + 1
    ui.call("agent.show_terminal")
    assert value(ui, "_f.focus.buffer is _ts.buffer") and left(ui) == []
    # With `agent_notify` off the message is shown and the bell is not rung.
    ui.eval("ed.options.agent_notify = False")
    hide(ui)
    typed(ui, "UserPromptSubmit", session="_ts")
    typed(ui, "PermissionRequest", session="_ts")
    until(ui, lambda: ui.message == "Kit needs you in its terminal (alpha)")
    assert ui.model.bells == bells + 1 and left(ui) == ["◆ claude: needs you"]
    # The board has a line for it, with the mark of a session that is
    # blocked.  A key of the board answers nothing in a terminal, and
    # <return> shows its tab.
    ui.call("agent.list")
    listed = value(ui, "ed.buffers.get('*agents*').text").splitlines()
    # The two messages that said so are counted, the one without a bell too.
    assert listed[0] == "Sessions: 1 needs you.  Interruptions in the last hour: 2."
    assert re.sub(r" +\d+s", "", listed[2]) == (
        "    ! claude  alpha  needs you  in the terminal panel"
    )
    assert ui.message == "Kit asks in its terminal: <return> shows it"
    ui.keys("a")
    assert ui.message == "Kit runs in a terminal, and is answered there: <return> shows it"
    # Its line takes a pin, a group and a note as any other does.
    ui.keys("*", "G", "5")
    ui.call("agent.board_note", "by hand")
    listed = value(ui, "ed.buffers.get('*agents*').text").splitlines()
    assert re.sub(r" +\d+s", "", listed[2]) == (
        "* 5 ! claude  alpha  needs you  in the terminal panel      by hand"
    )
    ui.keys("<return>")
    until(ui, lambda: ui.panels()["terminal"]["visible"])
    assert value(ui, "_f.focus.buffer is _ts.buffer")


def test_a_terminal_session_is_in_the_queue_of_sessions_that_wait(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    """doc/SUPERVISION.md 5: a terminal session waits as a conversation
    does, and `agent.next_waiting` shows its tab from another project."""
    define(ui, tmp_path)
    start(ui)
    ui.eval(f"_ts = {TS}; from rig.std import agent_attention as _attention")

    def queued() -> list[tuple[str, str]]:
        return value(ui, "[(s.label, w.kind) for s, w in _attention.queue()]")

    def events() -> list[tuple[str, str, int]]:
        return value(ui, "[(e.kind, e.session, e.request) for e in _attention.record().events()]")

    typed(ui, "UserPromptSubmit", session="_ts")
    assert queued() == []
    # Its program asks while another project is on screen.
    other = (tmp_path / "beta").resolve()
    other.mkdir()
    ui.call("project.add", str(other))
    typed(ui, "PermissionRequest", session="_ts")
    until(ui, lambda: state(ui, "_ts") == "asking")
    assert queued() == [("claude", "blocked")]
    assert value(ui, "_ts.asked is not None and _ts.attention.looked is not None")
    assert value(ui, "tuple(_ts.waits()) == ('blocked', _ts.asked, True)")
    # A session of another project has no item of its own: one item counts it.
    assert left(ui) == ["◆ 1 needs you"]
    # The key goes to its project and shows its tab, which has the keyboard.
    ui.keys("C-c", "i", "a")
    assert value(ui, "_f.workspace.name") == "alpha"
    assert ui.panels()["terminal"]["visible"] and value(ui, "_f.focus.buffer is _ts.buffer")
    assert left(ui) == ["◆ claude: needs you"]
    assert events() == [
        ("arrived", "claude (terminal)", 1),
        ("interrupted", "claude (terminal)", 0),  # the bell, which is of no one request
        ("looked", "claude (terminal)", 1),
    ]
    # In its tab, C-c begins a key of Rig's and is not the program's: the
    # same key is a command there, and the program is sent nothing.
    before = screen(ui, "_ts")
    ui.keys("C-c", "i", "a")
    assert ui.message == "Kit is the only session that waits"
    assert value(ui, "_f.focus.buffer is _ts.buffer") and state(ui, "_ts") == "asking"
    assert screen(ui, "_ts") == before
    # The program goes on when its question is answered, in its terminal.
    typed(ui, "PostToolUse", session="_ts")
    assert queued() == [] and events()[-1] == ("answered", "claude (terminal)", 1)
    # A turn that ends where nobody looks makes it finished, until somebody looks.
    hide(ui)
    typed(ui, "Stop", session="_ts")
    until(ui, lambda: queued() == [("claude", "finished")])
    ui.keys("C-c", "i", "a")
    assert value(ui, "_f.focus.buffer is _ts.buffer")
    assert queued() == [] and left(ui) == []
    assert value(ui, "_ts.attention.looked >= _ts.attention.ended")
    # C-c C-c sends the program its C-c, which ends the stand-in.
    ui.keys("C-c", "C-c")
    until(ui, lambda: value(ui, "len(_agent.terminal_sessions())") == 0)


def test_a_tab_that_a_command_only_passes_is_not_looked_at(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    """A switch of projects brings the panel back with the tab that it
    showed, and the session that was asked for is then shown in its place.
    The tab that was replaced was not looked at."""
    define(ui, tmp_path)
    start(ui)
    start(ui)
    ui.eval(
        "_t1, _t2 = _agent.terminal_sessions(); from rig.std import agent_attention as _attention"
    )

    def queued() -> list[tuple[str, str]]:
        return value(ui, "[(s.label, w.kind) for s, w in _attention.queue()]")

    # The tab of the second session is the one that the panel shows.
    first, second = value(ui, "(_t1.label, _t2.label)")
    assert value(ui, "_f.focus.buffer is _t2.buffer")
    typed(ui, "UserPromptSubmit", session="_t1")
    typed(ui, "UserPromptSubmit", session="_t2")
    other = (tmp_path / "beta").resolve()
    other.mkdir()
    ui.call("project.add", str(other))
    # While beta is on screen, the second ends its turn and the first asks.
    typed(ui, "Stop", session="_t2")
    typed(ui, "PermissionRequest", session="_t1")
    until(ui, lambda: queued() == [(first, "blocked"), (second, "finished")])
    # The key goes to the first, whose tab takes the place of the second's.
    ui.keys("C-c", "i", "a")
    assert value(ui, "_f.workspace.name") == "alpha"
    assert value(ui, "_f.focus.buffer is _t1.buffer")
    assert value(ui, "all(v.buffer is not _t2.buffer for v in _f.views_in_order())")
    # Nobody saw the tab of the second, so it is finished still.
    assert queued() == [(first, "blocked"), (second, "finished")]
    # The next press shows it, and then it has been looked at.
    ui.keys("C-c", "i", "a")
    assert value(ui, "_f.focus.buffer is _t2.buffer")
    assert queued() == [(first, "blocked")]


def test_a_question_is_dropped_when_its_program_exits(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path)
    start(ui)
    ui.eval(f"_ts = {TS}; from rig.std import agent_attention as _attention")
    typed(ui, "UserPromptSubmit", session="_ts")
    typed(ui, "PermissionRequest", session="_ts")
    until(ui, lambda: state(ui, "_ts") == "asking")
    # No hook reports that a program has exited: the record has it all the same.
    assert value(ui, "_ts.buffer.keymap is not None")
    ui.eval("terminal_of(_ts.buffer).write('quit\\n')")
    until(ui, lambda: value(ui, "len(_agent.terminal_sessions())") == 0)
    # The tab is still there, and C-c is a key like any other in it again.
    assert value(ui, "_ts.buffer.keymap") is None
    assert value(ui, "[(e.kind, e.request) for e in _attention.record().events()]") == [
        ("arrived", 1),
        ("looked", 1),
        ("dropped", 1),
    ]


def test_a_report_with_a_wrong_token_is_dropped(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path)
    start(ui)
    typed(ui, "UserPromptSubmit")
    assert state(ui) == "working"
    # The hook's program still succeeds and still says nothing.
    typed(ui, "forged Stop")
    assert f"did Stop: 0 {NO_HOOK}" in screen(ui).replace("\n", "")
    assert state(ui) == "working" and left(ui) == ["◆ claude: working"]
    typed(ui, "Stop")
    assert state(ui) == "done"


def test_two_sessions_report_each_for_itself(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    define(ui, tmp_path)
    start(ui)
    start(ui)
    assert value(ui, "[s.label for s in _agent.terminal_sessions()]") == ["claude", "claude 2"]
    typed(ui, "UserPromptSubmit")
    assert value(ui, "[s.state for s in _agent.terminal_sessions()]") == ["started", "working"]
    assert left(ui) == ["◆ claude 2: working"]
    # The first one's tab is shown by its name.
    ui.call("agent.show_terminal", "claude")
    assert value(ui, "_f.focus.buffer is _agent.terminal_sessions()[0].buffer")
    # Killing the buffer of a terminal ends its session.
    ui.eval(f"ed.buffers.kill({TS}.buffer)")
    until(ui, lambda: value(ui, "[s.label for s in _agent.terminal_sessions()]") == ["claude"])
    assert left(ui) == []


# -- the plan's limit, for Claude (15.4) ------------------------------------------------


def test_the_status_line_of_claude_reports_the_plans_limit(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path)
    start(ui)
    # Claude is given a settings file for this run, which is the user's alone.
    argv = value(ui, f"terminal_of({TS}.buffer).argv")
    assert argv[1] == "--settings" and len(argv) == 3
    settings = Path(argv[2])
    assert settings.parent == Path(value(ui, "str(paths.runtime_dir())"))
    assert stat.S_IMODE(settings.stat().st_mode) == 0o600
    assert json.loads(settings.read_text()) == hooks.claude_settings(
        value(ui, "_agent.hooks.command()"), status_line=True
    )
    assert not any("5h" in item for item in right(ui))
    typed(ui, "status", "status line: 0")
    # Claude shows the model and the context, and Rig shows the limits.
    assert "status line: 0 'Kit 1 · ctx 12%\\n' ''" in screen(ui).replace("\n", "")
    assert value(ui, f"{TS}.limits") == {"5h": 41.6, "7d": 18.2}
    until(ui, lambda: "5h 42% · 7d 18%" in right(ui))
    # The status line says nothing of what the agent is doing.
    assert state(ui) == "started" and left(ui) == []
    # With the option off, a status line of the user's own is left in place.
    ui.eval("ed.options.agent_claude_status_line = False")
    start(ui)
    plain = Path(value(ui, f"terminal_of({TS}.buffer).argv")[2])
    assert "statusLine" not in json.loads(plain.read_text())
    # The file of the program that is running already is as it was.
    assert plain != settings and "statusLine" in json.loads(settings.read_text())
    typed(ui, "status", "status line: no status line")
    assert value(ui, f"{TS}.limits") == {} and not any("5h" in item for item in right(ui))


# -- the hooks of the other vendors (15.3) ---------------------------------------------


def test_the_hooks_of_codex_are_installed_when_the_user_agrees(
    ui: HeadlessUI, project: Path, tmp_path: Path, home: Path
) -> None:
    define(ui, tmp_path, "codex")
    file = tmp_path / "codex" / "hooks.json"
    file.parent.mkdir()
    theirs = {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "echo mine"}]}]}}
    before = json.dumps(theirs, indent=4) + "\n"
    file.write_text(before)
    file.chmod(0o640)
    # Without Rig's hooks the program runs, and says nothing to Rig.
    start(ui)
    assert ui.message == (
        "Not passed to Kit: KIT_API_KEY. "
        "Kit does not report its state to Rig: agent.install_hooks adds the hooks"
    )
    assert value(ui, f"terminal_of({TS}.buffer).argv[1:]") == []
    typed(ui, "UserPromptSubmit")
    assert "did UserPromptSubmit: no hook" in screen(ui) and state(ui) == "started"
    # The file and the lines are shown, and a no writes nothing.
    ask(ui, "agent.install_hooks")
    until(ui, lambda: "Add these lines to" in ui.prompt_label())
    assert ui.prompt_label() == f"Add these lines to {file}? (y yes, n no) "
    shown = value(ui, "ed.buffers.get('*agent hooks*').text")
    assert shown.startswith(f"Rig's hooks for Kit, in {file}\n\n")
    added = [line for line in shown.splitlines() if line.startswith("+")]
    assert added and not any(line.startswith("-") for line in shown.splitlines())
    assert sum(hooks.MARK in line for line in added) == len(hooks.VENDORS["codex"].events)
    answer(ui, "n")
    assert ui.message == f"{file} was not changed" and file.read_text() == before
    # A yes writes them, beside the hooks that were there.
    ask(ui, "agent.install_hooks")
    until(ui, lambda: "Add these lines to" in ui.prompt_label())
    answer(ui, "y")
    until(ui, lambda: ui.message.startswith("Rig's hooks are in"))
    assert ui.message == f"Rig's hooks are in {file}. {hooks.VENDORS['codex'].trust}"
    command = value(ui, "_agent.hooks.command()")
    assert hooks.has_hooks(file.read_text(), hooks.VENDORS["codex"], command)
    assert json.loads(file.read_text())["hooks"]["Stop"][0] == theirs["hooks"]["Stop"][0]
    assert [path.name for path in file.parent.iterdir()] == ["hooks.json"]
    # The file keeps who may read it.
    assert stat.S_IMODE(file.stat().st_mode) == 0o640
    ask(ui, "agent.install_hooks")
    until(ui, lambda: ui.message == f"{file} has Rig's hooks already")
    # A program that is started now reports, and the user's own hook still runs.
    start(ui)
    assert ui.message == "Not passed to Kit: KIT_API_KEY"
    typed(ui, "UserPromptSubmit")
    assert state(ui) == "working" and left(ui) == ["◆ codex 2: working"]
    typed(ui, "PermissionRequest")
    assert state(ui) == "asking"
    typed(ui, "Stop")
    assert state(ui) == "done"
    assert f"did Stop: 0 'mine\\n' ''; 0 {NO_HOOK}" in screen(ui).replace("\n", "")
    # Taking them out gives back the file as it was.
    ask(ui, "agent.remove_hooks")
    until(ui, lambda: "Take these lines out of" in ui.prompt_label())
    shown = value(ui, "ed.buffers.get('*agent hooks*').text")
    assert any(line.startswith("-") and hooks.MARK in line for line in shown.splitlines())
    answer(ui, "y")
    until(ui, lambda: ui.message == f"Rig's hooks are out of {file}")
    assert file.read_text() == before
    ask(ui, "agent.remove_hooks")
    until(ui, lambda: ui.message == f"{file} has no hooks of Rig's")
    # Nothing of the user's own home directory was touched.
    assert list(home.iterdir()) == []


def test_the_hooks_of_antigravity_are_working_and_done(
    ui: HeadlessUI, project: Path, tmp_path: Path, home: Path
) -> None:
    define(ui, tmp_path, "antigravity")
    file = home / ".gemini" / "config" / "hooks.json"
    # Whatever the engine's mask for new files is, the file is the user's alone.
    ui.eval("__import__('os').umask(0o022)")
    ask(ui, "agent.install_hooks")
    until(ui, lambda: "Add these lines to" in ui.prompt_label())
    shown = value(ui, "ed.buffers.get('*agent hooks*').text")
    assert shown.startswith(
        "Rig's hooks for Kit, in ~/.gemini/config/hooks.json, which does not exist yet\n"
    )
    assert not file.exists()
    answer(ui, "y")
    until(ui, lambda: ui.message == "Rig's hooks are in ~/.gemini/config/hooks.json")
    assert sorted(json.loads(file.read_text())) == ["rig"]
    # A file that Rig makes is the user's alone.
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    start(ui)
    typed(ui, "SessionStart")
    typed(ui, "PreInvocation")
    assert state(ui) == "working" and left(ui) == ["◆ agy: working"]
    typed(ui, "Stop")
    assert state(ui) == "done"
    assert f"did Stop: 0 {NO_HOOK}" in screen(ui).replace("\n", "")
    # The file was Rig's alone, so it goes with the hooks.
    ask(ui, "agent.remove_hooks")
    until(ui, lambda: "Take these lines out of" in ui.prompt_label())
    assert "which will be removed: nothing else is in it" in value(
        ui, "ed.buffers.get('*agent hooks*').text"
    )
    answer(ui, "y")
    until(ui, lambda: ui.message == "Rig's hooks are out of ~/.gemini/config/hooks.json")
    assert not file.exists()


def test_a_file_that_changes_while_the_user_is_asked_is_not_written(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path, "codex")
    file = tmp_path / "codex" / "hooks.json"
    ask(ui, "agent.install_hooks")
    until(ui, lambda: "Add these lines to" in ui.prompt_label())
    file.parent.mkdir()
    file.write_text('{"hooks": {}}\n')
    answer(ui, "y")
    until(ui, lambda: "changed while you were asked" in ui.message)
    assert file.read_text() == '{"hooks": {}}\n'
    # A file that is not what the vendor reads is left alone, and so says the message.
    file.write_text("{not json")
    ask(ui, "agent.install_hooks")
    until(ui, lambda: f"{file} is not JSON, so it is left alone" in ui.message)
    assert file.read_text() == "{not json" and ui.prompt_label() == ""


def test_claude_has_no_hooks_to_install(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    define(ui, tmp_path)
    # It is not among the agents that the command offers, and naming it says why.
    assert value(ui, "_agent._hook_names()") == ["antigravity", "codex"]
    assert value(ui, "_agent._own_names()") == ["antigravity", "claude", "codex", "kit"]
    ask(ui, "agent.install_hooks")
    until(
        ui, lambda: "Kit is given its hooks each time that agent.terminal starts it" in ui.message
    )


# -- what is not an agent's terminal -----------------------------------------------------


def test_a_terminal_that_the_user_opened_keeps_every_variable(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path)
    start(ui)
    ui.eval(
        "ed.options.terminal_shell = '/bin/sh'; ed.options.terminal_shell_arguments = []\n"
        "from rig.std.terminal import open_terminal\n"
        "_own = open_terminal(_f)"
    )
    ui.eval(
        "_own.write('echo key=$KIT_API_KEY socket=${RIG_AGENT_SOCKET:-none} "
        "token=${RIG_AGENT_TOKEN:-none}\\n')"
    )
    until(ui, lambda: "key=sk-1 socket=none token=none" in value(ui, "_own.buffer.text"))
    # It is no session, and has nothing to say in the status bar.
    assert value(ui, "_agent.terminal_session_of(_own.buffer)") is None
    assert value(ui, "len(_agent.terminal_sessions())") == 1


def test_an_agent_whose_program_is_not_installed(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    define(ui, tmp_path, needs="kit-that-is-not-there", needs_install="brew install kit")
    ask(ui, "agent.terminal")
    until(ui, lambda: "cannot be started" in ui.message)
    assert ui.message == (
        "Kit cannot be started: kit-that-is-not-there is not installed, or is not on the PATH. "
        "To install it: brew install kit"
    )
    assert value(ui, "len(_agent.terminal_sessions())") == 0 and "terminal" not in ui.panels()
    # An agent with no program of its own is not offered.
    ui.eval("ed.options.agents = {'bare': {'command': ['bare-acp']}}")
    assert "bare" not in value(ui, "_agent._own_names()")
    assert os.environ.get("RIG_AGENT_SOCKET") is None
