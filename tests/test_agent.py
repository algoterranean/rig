"""A conversation with an agent (doc/ACP.md 9 and 10): the session, the
buffer, the input cell and the commands, under `HeadlessUI` with the scripted
agent `tests/acpkit.py`.  No test needs an account."""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import time
from collections.abc import Callable, Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import acpkit
import pytest

from rig.agent import acp
from rig.std.agent import option_keys
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}
S = "_agent.sessions()[-1]"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    # `/bin/sh` is asked for its PATH, and not the shell of whoever runs the tests.
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh"}
    with running_engine(env=env) as path:
        yield path


def make_project(tmp_path: Path, name: str) -> Path:
    root = (tmp_path / name).resolve()
    root.mkdir()
    (root / "notes.txt").write_text("hello\n")
    return root


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return make_project(tmp_path, "alpha")


@pytest.fixture
def ui(engine: Any, project: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as session:
        prepare(session)
        session.call("project.add", str(project))
        yield session


def prepare(ui: HeadlessUI) -> None:
    ui.eval(
        "from rig import paths; from rig.agent import acp as _acp; "
        f"from rig.std import agent as _agent; _f = ed.frames[{ui.frame_id}]"
    )


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def until(ui: HeadlessUI, test: Callable[[], bool], seconds: float = 10.0) -> None:
    """Wait for something that the engine does in its own time."""
    deadline = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)
        ui.idle()


def state(ui: HeadlessUI, session: str = S) -> str:
    return value(ui, f"{session}.state")


def wait_for(ui: HeadlessUI, wanted: str, session: str = S) -> None:
    until(ui, lambda: state(ui, session) == wanted)
    ui.eval(f"{session}.flush()")


def text(ui: HeadlessUI, session: str = S) -> str:
    return value(ui, f"{session}.buffer.text")


def define(
    ui: HeadlessUI,
    script: str = "plain",
    name: str = "kit",
    record: Path | None = None,
    **fields: Any,
) -> None:
    """Add the scripted agent that plays SCRIPT to the agents, as NAME.
    FIELDS are further fields of its profile."""
    argv = list(acpkit.command(script, *(["--record", str(record)] if record else [])))
    entry = {"command": argv, "title": "Scripted agent", "unguarded": ["yolo"], **fields}
    ui.eval(f"ed.options.agents = {{**ed.options.agents, {name!r}: {entry!r}}}")


def trust(ui: HeadlessUI, root: Path, name: str = "kit") -> None:
    """Agree to the agent NAME in ROOT, as a person who was asked would have."""
    ui.eval(
        "from rig import trust as _trust; from pathlib import Path as _Path; "
        f"_trust.agree('trusted-agents.json', 'agents', _Path({str(root)!r}), {name!r}, 'yes')"
    )


def start(
    ui: HeadlessUI, root: Path, script: str = "plain", *, record: Path | None = None,
    wanted: str = "idle", **fields: Any,
) -> None:  # fmt: skip
    define(ui, script, record=record, **fields)
    trust(ui, root)
    ui.call("agent.new", "kit")
    wait_for(ui, wanted)


def send(ui: HeadlessUI, prompt: str) -> None:
    """Type PROMPT in the input cell, which has the keyboard, and send it."""
    ui.type(prompt)
    ui.keys("<return>")


def in_conversation(ui: HeadlessUI, session: str = S) -> None:
    """Give the keyboard to the window that shows the conversation, where a
    plain key is a command."""
    ui.eval(f"_f.focus_view(next(w for w in _f.windows() if w.buffer is {session}.buffer))")
    ui.idle()


def go_to(ui: HeadlessUI, words: str, session: str = S) -> None:
    """Put the cursor of the conversation's window at the start of WORDS."""
    in_conversation(ui, session)
    at = text(ui, session).index(words)
    ui.eval(f"_f.focus.selections.set([({at}, {at})])")
    ui.idle()


def click(ui: HeadlessUI, words: str, session: str = S) -> None:
    """Press the mouse on the first character of WORDS in the conversation."""
    shown = text(ui, session)
    at = shown.index(words)
    line = shown.count("\n", 0, at) + 1
    offset = len(shown[shown.rfind("\n", 0, at) + 1 : at].encode())
    view = value(ui, f"next(w.id for w in _f.windows() if w.buffer is {session}.buffer)")
    ui.client.notify("input.mouse", 1, "press", 1, "", view, "text", line, offset)
    ui.idle()


def answers(record: Path) -> list[Any]:
    """What the client answered to each request of the agent, in order."""
    found = [
        m for m in recorded(record) if "method" not in m and str(m.get("id")).startswith("agent-")
    ]
    return [m.get("result", m.get("error")) for m in sorted(found, key=lambda m: int(m["id"][6:]))]


def asked(ui: HeadlessUI) -> str:
    """The question that waits for one key, as the prompt area shows it."""
    return ui.model.keys or ""


def recorded(record: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in record.read_text().splitlines()]


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def gone(pid: int, timeout: float = 15.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not alive(pid):
            return
        time.sleep(0.05)
    raise AssertionError(f"process {pid} is still running")


# -- a turn ----------------------------------------------------------------------------------


def test_a_turn_streams_into_the_conversation(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    assert value(ui, f"{S}.buffer.name") == "*agent: kit*"
    assert value(ui, f"({S}.buffer.read_only, {S}.buffer.mode.name)") == (True, "agent")
    # The conversation is in a window beside the one that was there, and
    # the input cell at its end has the keyboard.
    assert value(ui, "len(_f.windows())") == 2
    assert value(ui, f"_f.focus is {S}.cell.view") is True
    assert text(ui).endswith("\n\n")
    # The session's task is the editor's own business: the status bar does not list it.
    assert "agent kit" in value(ui, "[info.name for info in ed.tasks]")
    send(ui, "say one two three")
    wait_for(ui, "idle")
    assert text(ui) == (
        # The mode, the model and the plan are the input cell's to say, and
        # not the header's (doc/CONSISTENCY.md, stage 1).
        f"Scripted agent · {value(ui, f'paths.abbreviate({S}.root)')}\n"
        # The scripted agent says that it is signed in.
        "Signed in\n"
        "\nsay one two three\n"
        "\none two three \n"
        f"\n"
    )
    # Nothing is undone in a conversation, and the cell is empty again.
    assert value(ui, f"({S}.buffer.undo.can_undo, {S}.cell.text)") == (False, "")
    sent = [m for m in recorded(record) if m.get("method") == "session/prompt"]
    assert [m["params"]["prompt"] for m in sent] == [
        [{"type": "text", "text": "say one two three"}]
    ]
    new = next(m for m in recorded(record) if m.get("method") == "session/new")
    # The agent is told of Rig's server for the buffer tools (doc/ACP.md 28).
    assert new["params"]["cwd"] == str(project)
    assert [server["name"] for server in new["params"]["mcpServers"]] == ["rig"]
    # No dot begins a message, and what the user said is on a ground of its own.
    dots = value(ui, f"[s.get('face') for s in {S}.buffer.layer('agent') if s.get('before_text')]")
    assert dots == []
    rows = value(ui, f"[s.get('line') for s in {S}.buffer.layer('agent') if s.get('line')]")
    assert [row["face"] for row in rows if "face" in row] == ["agent-user-message"]


def test_a_conversation_is_its_projects_and_a_new_project_shows_none(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    start(ui, project)
    listed = "[(w.name, [b.name for b in ed.workspaces.listed(w)]) for w in ed.workspaces]"
    # Listed under the project it was started in, and not the default one,
    # although its name is in stars as the editor's own buffers' are.
    assert value(ui, listed)[1] == ("alpha", ["*agent: kit*"])
    assert "*agent: kit*" not in value(ui, listed)[0][1]
    assert value(ui, "[b.name for b in _f.window.tabs]") == ["*agent: kit*"]
    # Its row in the project sidebar says that it is a conversation, which is coloured.
    ui.idle()
    rows = {b["name"]: b.get("kind") for w in ui.model.workspaces for b in w["buffers"]}
    assert rows["*agent: kit*"] == "agent" and rows["*messages*"] is None
    # Its row and its tab say what the conversation says of itself, as the
    # terminal panel's tabs do, and not the buffer's name, which is the
    # tooltip's (doc/CONSISTENCY.md stage 3).
    titles = {b["name"]: b["title"] for w in ui.model.workspaces for b in w["buffers"]}
    assert titles["*agent: kit*"] == "Scripted agent" and titles["*messages*"] == "*messages*"
    tabs = value(ui, "[(t['title'], t['name']) for t in _f.window.info()['tabs']]")
    assert tabs == [("Scripted agent", "*agent: kit*")]
    # A project that is added has nothing of alpha's on show: one window, on
    # the scratch buffer.
    ui.call("project.add", str(make_project(tmp_path, "beta")))
    ui.idle()
    assert value(ui, "(_f.workspace.name, [w.buffer.name for w in _f.windows()])") == (
        "beta",
        ["*scratch*"],
    )


def test_the_hook_of_a_session_that_is_ready(ui: HeadlessUI, project: Path) -> None:
    ui.eval(
        "from rig.agent.session import agent_session_started as _started; _begun = []\n"
        "_started.add(lambda session: _begun.append((session.label, session.state)))"
    )
    start(ui, project)
    assert value(ui, "_begun") == [("kit", "idle")]
    # An agent that wants a login is not ready, so the hook does not run for it.
    define(ui, "login", name="other")
    trust(ui, project, "other")
    ui.call("agent.new", "other")
    wait_for(ui, "signed_out")
    assert value(ui, "_begun") == [("kit", "idle")]


def test_a_tool_call_is_drawn_again_in_place(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "tool")
    wait_for(ui, "idle")
    assert text(ui).split("\n\n", 1)[1] == (
        "tool\n\nI will read it.\n\nRead notes.txt\n\nIt says hello.\n\n"
    )
    # A second turn goes after the first.
    send(ui, "again")
    wait_for(ui, "idle")
    assert text(ui).endswith("\nagain\n\nYou said: again\n\n")


def test_return_sends_and_shift_return_starts_a_line(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    ui.type("first")
    ui.keys("S-<return>")
    ui.type("second")
    ui.keys("C-j")
    assert value(ui, f"{S}.cell.text") == "first\nsecond\n"
    ui.type("third")
    ui.keys("<return>")
    wait_for(ui, "idle")
    assert "first\nsecond\nthird\n" in text(ui)
    # An empty cell sends nothing.
    ui.keys("<return>")
    users = f"sum(e.kind == 'user' for e in {S}.transcript.entries)"
    assert state(ui) == "idle" and value(ui, users) == 1
    # The earlier prompt comes back with M-p.
    ui.keys("M-p")
    assert value(ui, f"{S}.cell.text") == "first\nsecond\nthird"


def test_a_prompt_is_kept_in_memory_and_not_in_the_file(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "a secret plan")
    wait_for(ui, "idle")
    assert value(ui, "ed.histories['agent']") == ["a secret plan"]
    ui.eval("ed.histories.setdefault('files', []).append('kept.txt')")
    written = json.loads(value(ui, "ed.kept_histories.take()"))
    assert "agent" not in written["histories"] and written["histories"]["files"] == ["kept.txt"]
    assert "a secret plan" not in value(ui, "ed.kept_histories.take()")


def test_a_turn_that_does_not_end_as_a_turn_does(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "refuse")
    wait_for(ui, "idle")
    assert text(ui).endswith("refuse\n\nstopped: refused\n\n")
    send(ui, "fail")
    wait_for(ui, "idle")
    assert "Scripted agent answered with an error: The model is overloaded (-32603)" in text(ui)
    # The hook says how each turn ended.
    ui.eval(
        "from rig.agent.session import agent_turn_ended as _ended; _reasons = []\n"
        "_ended.add(lambda session, reason: _reasons.append((session.label, reason)))"
    )
    send(ui, "hello")
    wait_for(ui, "idle")
    send(ui, "refuse")
    wait_for(ui, "idle")
    assert value(ui, "_reasons") == [("kit", "end_turn"), ("kit", "refusal")]


# -- cancelling ------------------------------------------------------------------------------


def test_cancelling_a_turn(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "wait")
    wait_for(ui, "working")
    until(ui, lambda: "sleep 600  running" in text(ui))
    ui.keys("C-c", "C-c")
    wait_for(ui, "idle")
    assert text(ui).split("\n\n", 1)[1] == (
        "wait\n\nWorking on it.\n\nRun sleep 600  cancelled\n\nstopped: cancelled\n\n"
    )
    assert any(m.get("method") == "session/cancel" for m in recorded(record))
    # With no turn to stop, the command says so.
    ui.keys("C-c", "C-c")
    assert "is not working" in ui.message


OPTIONS_LINE = "    a Allow   A Always allow   r Reject   Allow for this file\n"


def test_a_permission_request_is_drawn_under_its_tool_call(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "ask")
    wait_for(ui, "asking")
    # The options are under the tool call, and nothing is asked in the
    # prompt area: what is typed next is text.
    assert f"Edit notes.txt  needs you\n{OPTIONS_LINE}" in text(ui)
    assert asked(ui) == "" and value(ui, "_f.key_waiters") == []
    assert "Scripted agent asks: Edit notes.txt" in ui.message
    ui.type("a")
    assert value(ui, f"{S}.cell.text") == "a" and state(ui) == "asking"
    # C-c C-a answers from the input cell, and the draft stays.
    ui.keys("C-c", "C-a")
    wait_for(ui, "idle")
    assert "The answer was allow." in text(ui) and value(ui, f"{S}.cell.text") == "a"
    assert "\nEdited notes.txt\n\nThe answer was allow." in text(ui)
    assert OPTIONS_LINE not in text(ui)
    assert answers(record)[-1] == {"outcome": {"outcome": "selected", "optionId": "allow"}}
    # In the conversation a plain key is a command: A always allows, r rejects.
    ui.eval(f"{S}.cell.text = ''")
    for key, chosen in (("A", "always"), ("r", "reject")):
        send_from(ui, "ask")
        wait_for(ui, "asking")
        in_conversation(ui)
        ui.keys(key)
        wait_for(ui, "idle")
        assert answers(record)[-1]["outcome"]["optionId"] == chosen
    # No option of the kind: the command says what is offered, and nothing is answered.
    send_from(ui, "ask")
    wait_for(ui, "asking")
    in_conversation(ui)
    ui.keys("R")
    assert "offers no way to always reject" in ui.message and state(ui) == "asking"
    ui.call("agent.cancel")
    wait_for(ui, "idle")
    ui.keys("a")
    assert "waits for no answer" in ui.message


def send_from(ui: HeadlessUI, prompt: str, session: str = S) -> None:
    """Send PROMPT as the session would for a prompt that was typed."""
    ui.eval(f"{session}.send({prompt!r})")
    ui.idle()


def test_each_option_is_a_link(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    # A click on an option answers with it: this one has no key of its own.
    send(ui, "ask")
    wait_for(ui, "asking")
    click(ui, "Allow for this file")
    wait_for(ui, "idle")
    assert answers(record)[-1] == {"outcome": {"outcome": "selected", "optionId": "other"}}
    # <return> on an option does the same.
    send_from(ui, "ask")
    wait_for(ui, "asking")
    go_to(ui, "r Reject")
    ui.keys("<return>")
    wait_for(ui, "idle")
    assert answers(record)[-1]["outcome"]["optionId"] == "reject"
    # A click that is on no link is a click: the cursor goes there.
    click(ui, "The answer was reject.")
    assert value(ui, "_f.focus.cursor.pos") == text(ui).index("The answer was reject.")
    assert state(ui) == "idle" and len(answers(record)) == 2
    # The spans of the options went with them.
    assert (
        value(
            ui,
            f"[s.get('agent_link') for s in {S}.buffer.layer('agent') "
            "if s.get('agent_link') and s.get('agent_link')[0] == 'answer']",
        )
        == []
    )


def test_two_requests_at_once_are_answered_oldest_first(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "asktwo")
    until(ui, lambda: value(ui, f"len({S}.requests)") == 2)
    ui.eval(f"{S}.flush()")
    # Each is under its own tool call.
    assert text(ui).count(OPTIONS_LINE) == 2
    assert (
        f"Edited 2 files  needs you\nEdit notes.txt  needs you\n{OPTIONS_LINE}"
        f"Edit other.txt  needs you\n{OPTIONS_LINE}"
    ) in text(ui)
    ui.keys("C-c", "C-a")
    until(ui, lambda: value(ui, f"len({S}.requests)") == 1)
    ui.eval(f"{S}.flush()")
    assert state(ui) == "asking" and text(ui).count(OPTIONS_LINE) == 1
    assert "Edit notes.txt  waiting\nEdit other.txt  needs you\n" in text(ui)
    ui.keys("C-c", "C-r")
    wait_for(ui, "idle")
    assert "The answers were allow and reject." in text(ui)
    # Nothing wants the user now: the group is closed again, as one line.
    assert "\nEdited 2 files  failed\n" in text(ui) and "Edit other.txt" not in text(ui)
    assert [a["outcome"]["optionId"] for a in answers(record)] == ["allow", "reject"]
    # The second may be answered first, by its own link.
    send_from(ui, "asktwo")
    until(ui, lambda: value(ui, f"len({S}.requests)") == 2)
    ui.eval(f"{S}.flush()")
    shown = text(ui)
    second = shown.rindex("A Always allow")
    ui.eval(f"_agent._follow({S}, {second})")
    until(ui, lambda: value(ui, f"len({S}.requests)") == 1)
    assert value(ui, f"{S}.waiting()[0].request.tool_call.id") == "edit-1"
    ui.keys("C-c", "C-a")
    wait_for(ui, "idle")
    assert "The answers were allow and always." in text(ui)


def test_cancelling_answers_every_waiting_request(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "asktwo")
    until(ui, lambda: value(ui, f"len({S}.requests)") == 2)
    ui.call("agent.cancel")
    wait_for(ui, "idle")
    assert value(ui, f"{S}.requests") == [] and OPTIONS_LINE not in text(ui)
    assert text(ui).endswith("\nEdited 2 files  cancelled\n\nstopped: cancelled\n\n")
    assert answers(record) == [{"outcome": {"outcome": "cancelled"}}] * 2
    # The next key is a key again.
    ui.type("ok")
    assert value(ui, f"{S}.cell.text") == "ok"


def test_a_request_is_never_answered_without_a_person(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "ask")
    wait_for(ui, "asking")
    # Nothing answers for the user: no timer runs, and a function of the hook
    # that returns an answer answers nothing.
    assert value(ui, f"{S}._timer") is None
    time.sleep(0.5)
    ui.idle()
    assert state(ui) == "asking" and value(ui, f"len({S}.waiting())") == 1
    # The death of the process drops the request.
    pid = value(ui, f"{S}.pid")
    os.kill(pid, 9)
    wait_for(ui, "failed")
    assert value(ui, f"{S}.requests") == [] and OPTIONS_LINE not in text(ui)
    assert "\nEdit notes.txt  cancelled\n" in text(ui)


def test_a_request_for_a_conversation_that_is_not_on_screen(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    ui.eval(
        "from rig.agent import session as _session\n_seen = []\n"
        "_session.agent_permission_requested.add(lambda s, a: _seen.append((s.label, a.request.tool_call.id)))"
    )
    ui.call("project.add", str(make_project(tmp_path, "beta")))
    assert value(ui, "_f.workspace.name") == "beta"
    # Every request rings: `tests/test_agent_budget.py` has the bell that is rationed.
    ui.eval("ed.options.agent_notify_when = 'at_once'")
    bells = ui.model.bells
    send_from(ui, "ask")
    wait_for(ui, "asking")
    # The bell is rung, and a message says who waits and in which project.
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent needs you (alpha)"
    assert value(ui, "_seen") == [("kit", "edit-1")]
    # `agent.answer` asks in the prompt area, from any buffer.
    ui.keys("M-x")
    ui.type("agent.answer")
    ui.keys("<return>")
    until(ui, lambda: "Scripted agent asks" in asked(ui))
    assert asked(ui) == (
        "Scripted agent asks: Edit notes.txt?  "
        "a Allow  A Always allow  r Reject  4 Allow for this file"
    )
    # A key that is no answer asks again, and C-g leaves the request waiting.
    ui.keys("x")
    assert asked(ui).startswith("Answer with one of the keys.") and state(ui) == "asking"
    ui.keys("C-g")
    assert asked(ui) == "" and value(ui, f"(len({S}.requests), _f.key_waiters)") == (1, [])
    ui.keys("M-x")
    ui.type("agent.answer")
    ui.keys("<return>")
    until(ui, lambda: "Scripted agent asks" in asked(ui))
    ui.keys("4")
    wait_for(ui, "idle")
    assert answers(record)[-1] == {"outcome": {"outcome": "selected", "optionId": "other"}}
    assert value(ui, "(_f.key_waiters, _agent._questions())") == ([], set())
    # With `agent_notify` off the message is shown and the bell is not rung.
    ui.eval("ed.options.agent_notify = False")
    send_from(ui, "ask")
    wait_for(ui, "asking")
    until(ui, lambda: ui.message == "Scripted agent needs you (alpha)")
    assert ui.model.bells == bells + 1
    # A request that is cancelled while it is asked takes the question away.
    ui.keys("M-x")
    ui.type("agent.answer")
    ui.keys("<return>")
    until(ui, lambda: "Scripted agent asks" in asked(ui))
    ui.eval(f"{S}.cancel()")
    wait_for(ui, "idle")
    assert asked(ui) == "" and value(ui, "_f.key_waiters") == []


def test_a_request_before_the_session_has_started(ui: HeadlessUI, project: Path) -> None:
    start(ui, project, "asks", wanted="asking")
    assert "\nTool Trust the files in" in text(ui) and "    A Trust   r Do not trust\n" in text(ui)
    ui.keys("C-c", "C-r")
    wait_for(ui, "idle")


def test_the_key_of_each_option() -> None:
    def option(ident: str, kind: str) -> acp.PermissionOption:
        return acp.PermissionOption(ident, ident.title(), kind)

    found = option_keys(
        (
            option("yes", "allow_once"),
            option("yes-file", "allow_once"),
            option("never", "reject_always"),
            option("odd", "made_up"),
        )
    )
    assert {key: chosen.id for key, chosen in found.items()} == {
        "a": "yes",
        "2": "yes-file",
        "R": "never",
        "4": "odd",
    }


# -- the end of a session --------------------------------------------------------------------


def test_closing_ends_the_session_and_stops_the_process(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    pid = value(ui, f"{S}.pid")
    assert alive(pid)
    ui.eval(f"_s = {S}")
    ui.call("agent.close")
    gone(pid)
    until(ui, lambda: value(ui, "_s._closing.done()"))
    assert value(ui, "(_s.state, _agent.sessions(), ed.buffers.get('*agent: kit*'))") == (
        "ended",
        [],
        None,
    )
    assert any(m.get("method") == "session/close" for m in recorded(record))
    # What an agent writes to its error output as it stops, after its
    # conversation was closed, makes no log that nothing would remove.
    ui.eval("_s._logged('a last word\\n')")
    assert value(ui, "(_s.log, ed.buffers.get('*agent log: kit*'))") == (None, None)
    # The keyboard is in a window again, and the cell has gone with the conversation.
    assert value(ui, "(_f.focus is _f.window, _s.cell, len(_f.minibuffers))") == (True, None, 0)
    assert value(ui, "[info.name for info in ed.tasks if info.name.startswith('agent ')]") == []


def test_killing_the_buffer_cancels_the_turn_and_stops_the_process(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "wait")
    wait_for(ui, "working")
    pid = value(ui, f"{S}.pid")
    ui.eval(f"_s = {S}; ed.buffers.kill(_s.buffer)")
    gone(pid)
    until(ui, lambda: value(ui, "_s._closing.done()"))
    methods = [m.get("method") for m in recorded(record)]
    assert methods.index("session/cancel") < methods.index("session/close")
    assert value(ui, "_s.state") == "ended"


def test_a_process_that_dies_in_the_middle_of_a_turn(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    pid = value(ui, f"{S}.pid")
    send(ui, "die")
    wait_for(ui, "failed")
    gone(pid)
    assert text(ui).split("\n\n", 1)[1] == (
        "die\n"
        "\nBefore it broke.\n"
        "\nRun make  cancelled\n"
        "\nScripted agent stopped: its process exited with status 3.\n"
        "The last of what it wrote:\n"
        "acpkit: it broke\n"
        "agent.restart starts it again and continues the session.\n"
        "\n"
    )
    assert "Scripted agent stopped" in ui.message
    # The log has what the agent wrote, and no prompt can be sent.
    ui.call("agent.log")
    assert value(ui, "ed.buffers.get('*agent log: kit*').text") == "acpkit: it broke\n"
    ui.eval(f"_f.focus_view({S}.cell.view)")
    send(ui, "hello")
    assert "has stopped: agent.restart starts it again" in ui.message and state(ui) == "failed"
    # The conversation stays to be read, until it is closed.
    ui.call("agent.close")
    assert value(ui, "(_agent.sessions(), ed.buffers.get('*agent log: kit*'))") == ([], None)


def test_an_agent_that_wants_a_login(ui: HeadlessUI, project: Path) -> None:
    start(ui, project, "login", wanted="signed_out")
    # The conversation lists the ways to sign in, which `agent.login` chooses among.
    assert text(ui).endswith(
        "\nNot signed in to Scripted agent. agent.login signs in, by one of:\n"
        "  Sign in here (in a terminal)\n"
        "  Sign in with a browser (by the agent)\n"
        "\n"
    )
    send(ui, "hello")
    assert "Not signed in to Scripted agent: agent.login signs in" in ui.message
    assert "hello" not in text(ui) and value(ui, f"{S}.cell.text") == "hello"


# -- signing in and out (doc/ACP.md 8) ---------------------------------------------------


def signin(ui: HeadlessUI, project: Path, tmp_path: Path, **fields: Any) -> Path:
    """Start the scripted agent that can be signed in to, signed out.  The
    file that is given back is its login: it is there while it is signed in."""
    login = tmp_path / "login.json"
    env = {"ACPKIT_STATE": str(login), **fields.pop("env", {})}
    wanted = fields.pop("wanted", "signed_out")
    start(ui, project, "signin", record=tmp_path / "record", wanted=wanted, env=env, **fields)
    return login


def header(ui: HeadlessUI) -> list[str]:
    return text(ui).split("\n\n", 1)[0].split("\n")


def cell_says(ui: HeadlessUI, session: str = S) -> str:
    """What the input cell's row says, its items' words in order: the
    mode, the model and the effort (doc/CONSISTENCY.md, stage 1)."""
    ui.idle()
    words = value(ui, f"[i['text'] for side in {session}.cell_info for i in side if i.get('text')]")
    return " · ".join(words)


def methods(tmp_path: Path) -> list[str]:
    return [m["method"] for m in recorded(tmp_path / "record") if "method" in m]


def test_signing_in_in_a_terminal_starts_the_agent_again(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    # An API key that the engine was started with is not the agent's, and
    # not the sign-in's either.
    ui.eval("import os; os.environ['KIT_API_KEY'] = 'sk-1'")
    command = list(acpkit.command("signin", "--login"))
    login = signin(ui, project, tmp_path, remove=["KIT_API_KEY"], sign_in=command)
    assert header(ui)[1:] == [
        "Not passed to Scripted agent: KIT_API_KEY",
        "Not signed in",
    ]
    # The ways, in the order in which they are offered: a way that is
    # billed per token is last, and says so.
    assert value(ui, f"[(w.ident, w.note) for w in {S}.ways()]") == [
        ("login", "in a terminal"),
        ("browser", "by the agent"),
        ("refused", "by the agent"),
        ("command", "in a terminal"),
        ("api-key", "by the agent, billed per token"),
    ]
    assert "  Use an API key (by the agent, billed per token)\n" in text(ui)
    pid = value(ui, f"{S}.pid")
    ui.call("agent.login", "login")
    # The vendor's program runs in a tab of the terminal panel.  When it has
    # exited with status 0, the agent's process is started again.
    until(ui, login.exists)
    wait_for(ui, "idle")
    made = json.loads(login.read_text())
    # It was given the method's variable, and the agent's environment: no key.
    assert (made["way"], made["login"]) == ("terminal", "1")
    assert "KIT_API_KEY" not in made["environment"] and "TERM" in made["environment"]
    gone(pid)
    assert value(ui, f"{S}.pid") not in (None, pid)
    assert methods(tmp_path).count("initialize") == 2
    assert "The sign-in has finished. Scripted agent is starting again." in text(ui)
    # The header says what the agent calls the login, and nothing that ACP does not carry.
    until(ui, lambda: header(ui)[-1] == "Signed in: Kit plan")
    assert "someone@example.com" not in text(ui)
    # The tab of a sign-in that finished is closed, and a prompt can be sent.
    assert not ui.panels()["terminal"]["tabs"]
    ui.call("agent.show", "kit")
    send(ui, "say signed in")
    wait_for(ui, "idle")
    assert "\nsigned in \n" in text(ui)
    # Signed in, there is nothing for `agent.login` to do.
    ui.call("agent.login")
    assert "Scripted agent is signed in already: agent.logout signs out" in ui.message


def test_a_sign_in_that_fails_leaves_the_session_signed_out(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    command = list(acpkit.command("signin", "--login"))
    login = signin(ui, project, tmp_path, sign_in=command, env={"ACPKIT_LOGIN_EXIT": "3"})
    pid = value(ui, f"{S}.pid")
    # The vendor's command, which is the profile's.
    ui.call("agent.login", "command")
    until(ui, lambda: "The sign-in did not finish" in text(ui))
    name = " ".join(command)
    assert f"{name} exited with status 3. agent.login tries again." in text(ui).replace("\n", " ")
    assert state(ui) == "signed_out" and value(ui, f"{S}.pid") == pid and not login.exists()
    assert value(ui, f"{S}.signing_in") is False
    # The tab stays, so that what the program said can be read.
    assert len(ui.panels()["terminal"]["tabs"]) == 1


def test_signing_in_by_the_agent(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    login = signin(ui, project, tmp_path)
    pid = value(ui, f"{S}.pid")
    # A way that the agent refuses changes nothing, and the conversation says why.
    ui.call("agent.login", "refused")
    until(ui, lambda: "The sign-in did not finish" in text(ui))
    assert "The sign-in did not finish: The passkey was not accepted (-32603)" in text(ui)
    assert state(ui) == "signed_out" and value(ui, f"{S}.signing_in") is False
    # With no way named, it asks which.
    ui.keys("M-x")
    ui.type("agent.login")
    ui.keys("<return>")
    until(ui, lambda: (ui.prompt or "").startswith("Sign in: "))
    assert ui.candidates() == [
        "Sign in here",
        "Sign in with a browser",
        "Sign in with a passkey",
        "Use an API key",
    ]
    ui.type("Sign in with a browser")
    ui.keys("<return>")
    wait_for(ui, "idle")
    # The agent did the signing in, and the same process then opened a session.
    assert json.loads(login.read_text())["way"] == "browser"
    assert value(ui, f"{S}.pid") == pid
    sent = [m for m in recorded(tmp_path / "record") if "method" in m]
    assert [m["params"] for m in sent if m["method"] == "authenticate"] == [
        {"methodId": "refused"},
        {"methodId": "browser"},
    ]
    assert [m["method"] for m in sent].count("session/new") == 2
    until(ui, lambda: header(ui)[-1] == "Signed in: Kit plan")
    assert "Signed in to Scripted agent" in ui.message


def test_one_sign_in_at_a_time(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    # The agent has signed the user in, and is slow to say so.  Until the
    # session is open, another sign-in cannot be started.
    login = signin(ui, project, tmp_path, env={"ACPKIT_SLOW_STATUS": "1.5"})
    ui.call("agent.login", "browser")
    until(ui, login.exists)
    assert state(ui) == "signed_out"
    ui.call("agent.login", "browser")
    assert "Scripted agent is signing in already" in ui.message
    wait_for(ui, "idle")
    sent = methods(tmp_path)
    assert (sent.count("authenticate"), sent.count("session/new")) == (1, 2)
    assert value(ui, f"{S}.signing_in") is False


def test_an_agent_that_refuses_with_an_error_of_its_own(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    # An agent that says it is signed out, and then refuses a session with
    # another error than the protocol's, wants a login all the same (F4).
    signin(ui, project, tmp_path, env={"ACPKIT_REFUSAL": "Please run the login"})
    assert state(ui) == "signed_out" and "Not signed in to Scripted agent." in text(ui)


def test_signing_out(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    (tmp_path / "login.json").write_text("{}")  # signed in from the start
    login = signin(ui, project, tmp_path, wanted="idle")
    until(ui, lambda: header(ui)[-1] == "Signed in: Kit plan")
    assert methods(tmp_path)[:3] == ["initialize", "auth/status", "session/new"]
    ui.call("agent.mode", "plan")
    until(ui, lambda: cell_says(ui).startswith("Plan · Large"))
    ui.call("agent.logout")
    wait_for(ui, "signed_out")
    assert "logout" in methods(tmp_path) and not login.exists()
    assert "Signed out of Scripted agent" in ui.message
    assert "\nSigned out of Scripted agent. agent.login signs in again.\n" in text(ui)
    assert header(ui)[-1] == "Not signed in"
    # What the session that has gone was set to is not the new session's.
    assert value(ui, f"({S}.session_id, {S}.mode, {S}.commands, {S}.unguarded)") == (
        None,
        None,
        (),
        False,
    )
    assert not cell_says(ui).startswith("Plan")
    # Signing in again opens a new session with the same process.
    ui.call("agent.login", "browser")
    wait_for(ui, "idle")
    assert value(ui, f"{S}.mode") == ("default", "Default")
    assert cell_says(ui).startswith("Default · Large")
    send(ui, "say back")
    wait_for(ui, "idle")
    assert "\nback \n" in text(ui)


def test_an_agent_that_cannot_be_told_to_sign_out(ui: HeadlessUI, project: Path) -> None:
    # The agent does not advertise `logout`, so Rig says which command of
    # the vendor's signs out, and runs nothing.
    start(ui, project, "bare", sign_out=["kit", "auth", "logout"])
    ui.call("agent.logout")
    assert ui.message == (
        "Scripted agent cannot be told to sign out: `kit auth logout` in a terminal signs out"
    )
    assert state(ui) == "idle" and "terminal" not in ui.panels()
    start(ui, project, "bare", sign_out=[])
    ui.call("agent.logout")
    assert ui.message == "Scripted agent cannot be told to sign out: its own program signs out"


def test_a_session_that_is_billed_through_a_cloud_provider(ui: HeadlessUI, project: Path) -> None:
    ui.eval("import os; os.environ.update(KIT_USE_CLOUD='1', KIT_API_KEY='sk-1')")
    start(
        ui, project, remove=["KIT_API_KEY"], keep=["KIT_API_KEY"],
        providers={"KIT_USE_CLOUD": "Bedrock"},
    )  # fmt: skip
    until(ui, lambda: len(header(ui)) == 3)
    assert header(ui)[1:] == [
        "Passed to Scripted agent: KIT_API_KEY",
        "Signed in · Billed through Bedrock",
    ]


def test_refreshing_reads_the_path_of_the_shell_again(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    bin = tmp_path / "bin"
    bin.mkdir()
    entry = {"command": ["late-agent"], "title": "Late", "install": "npm i late"}
    ui.eval(f"ed.options.agents = {{'kit': {entry!r}}}")
    trust(ui, project)
    ui.call("agent.new", "kit")
    wait_for(ui, "failed")
    assert "late-agent is not installed, or is not on the PATH.\nTo install it: npm i late" in text(
        ui
    )
    # The agent is installed, in a directory that the shell's settings now name.
    argv = " ".join(acpkit.command("plain"))
    for name, body in (
        ("late-agent", f"exec {argv}"),
        ("shell", f"printf '__RIG_PATH__%s__RIG_PATH__' '{bin}:/usr/bin:/bin'"),
    ):
        (bin / name).write_text(f"#!/bin/sh\n{body}\n")
        (bin / name).chmod(0o755)
    ui.eval(f"import os; os.environ['SHELL'] = {str(bin / 'shell')!r}")
    # Until `agent.refresh`, the PATH that was read first is the one that is used.
    ui.call("agent.new", "kit")
    wait_for(ui, "failed")
    ui.call("agent.refresh")
    until(ui, lambda: "Late: ready" in ui.message)
    ui.call("agent.new", "kit")
    wait_for(ui, "idle")
    # It says what is missing, too.
    ui.eval("ed.options.agents = {'gone': {'command': ['no-such-agent-program'], 'title': 'Gone'}}")
    ui.call("agent.refresh")
    until(ui, lambda: "Gone: no-such-agent-program is not installed" in ui.message)


def test_an_agent_that_is_not_installed(ui: HeadlessUI, project: Path) -> None:
    entry = {"command": ["no-such-agent-program"], "title": "Absent", "install": "npm i absent"}
    ui.eval(f"ed.options.agents = {{'kit': {entry!r}}}")
    trust(ui, project)
    ui.call("agent.new", "kit")
    wait_for(ui, "failed")
    assert (
        "Absent cannot be started: no-such-agent-program is not installed, or is not on the "
        "PATH.\nTo install it: npm i absent\n"
    ) in text(ui)
    assert value(ui, f"{S}.pid") is None
    # There is nothing to sign in to.
    ui.call("agent.login")
    assert "Absent cannot be started: no-such-agent-program is not installed" in ui.message


def test_the_process_is_stopped_with_the_engine(tmp_path: Path) -> None:
    root = make_project(tmp_path, "alpha")
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh"}
    with running_engine(env=env) as path:
        with HeadlessUI(path, rows=24, cols=90, attach=WORKBENCH) as ui:
            prepare(ui)
            ui.call("project.add", str(root))
            start(ui, root)
            send(ui, "wait")
            wait_for(ui, "working")
            pid = value(ui, f"{S}.pid")
            assert alive(pid)
    gone(pid)


# -- the question about the project ----------------------------------------------------------


def test_the_first_start_in_a_project_is_asked_about_once(ui: HeadlessUI, project: Path) -> None:
    define(ui)

    def ask_for(agent: str) -> None:
        ui.keys("M-x")
        ui.type("agent.new")
        ui.keys("<return>")
        ui.type(agent)
        ui.keys("<return>")

    ask_for("kit")
    question = ui.prompt_label()
    assert question.startswith("Start Scripted agent in ") and str(project.name) in question
    assert "It follows the instructions in this project's files." in question
    # No: no session, no process, and nothing is kept.
    ui.type("n")
    assert value(ui, "_agent.sessions()") == [] and "was not started" in ui.message
    assert not (Path(value(ui, "str(paths.data_dir())")) / "trusted-agents.json").exists()
    # It is asked again, and a yes is kept.
    ask_for("kit")
    assert ui.prompt_label().startswith("Start Scripted agent in ")
    ui.type("y")
    wait_for(ui, "idle")
    # A second conversation of the same agent in the same project is not asked about.
    ask_for("kit")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 2)
    assert ui.prompt_label() == ""
    assert value(ui, "[s.buffer.name for s in _agent.sessions()]") == [
        "*agent: kit*",
        "*agent: kit<2>*",
    ]


# -- the conversation's buffer ---------------------------------------------------------------


def test_what_is_typed_is_not_disturbed_while_text_arrives(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "stream 0.8")
    wait_for(ui, "working")
    until(ui, lambda: "word3 " in text(ui))
    cell = value(ui, f"{S}.cell.view.id")
    for word in ("the", "next", "question"):
        ui.type(word + " ")
        ui.keys("S-<return>")
        assert state(ui) == "working"
        time.sleep(0.05)
    wait_for(ui, "idle")
    assert value(ui, f"{S}.cell.text") == "the \nnext \nquestion \n"
    assert value(ui, f"(_f.focus.id, {S}.cell.view.cursor.pos)") == (cell, 21)
    shown = text(ui)
    assert shown.endswith("\nThe end.\n\n") and shown.count("word1 ") == 1
    # The cell is still at the end of the conversation, after the rule, and
    # is drawn at the bottom of the window, whatever is scrolled into view (ALG-240).
    assert value(ui, f"{S}.cell.host[2].start") == len(shown)
    conversation = ui.view_showing(value(ui, f"{S}.buffer.name"))
    assert conversation is not None and conversation.info["dock"]["minibuffer"] == cell
    # Undo in the cell undoes what was typed there, and nothing of the conversation.
    ui.keys("C-/")
    assert value(ui, f"{S}.cell.text") != "the \nnext \nquestion \n" and text(ui) == shown


def test_a_view_at_the_end_follows_and_one_scrolled_back_stays(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    send(ui, "stream 0.5")
    wait_for(ui, "idle")
    view = f"next(v for v in _f.windows() if v.buffer is {S}.buffer)"
    last = value(ui, f"{S}.buffer.line_count")
    assert last > 30 and value(ui, f"{view}.viewport[1]") >= last  # it followed the text down
    # Scrolled back, it stays where it is while more arrives.
    ui.eval(f"_v = {view}; _v.selections.set([(0, 0)]); _v.reveal(0, 'top')")
    top = value(ui, "_v.viewport[0]")
    assert top == 1
    ui.eval(f"{S}.send('stream 0.3')")
    wait_for(ui, "idle")
    assert value(ui, "_v.viewport[0]") == top and value(ui, f"{S}.buffer.line_count") > last


def test_a_view_follows_two_writes_that_the_frontend_has_not_answered_between(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    send(ui, "stream 0.3")
    wait_for(ui, "idle")
    view = f"next(v for v in _f.windows() if v.buffer is {S}.buffer)"
    last = value(ui, f"{S}.buffer.line_count")
    assert last > 30 and value(ui, f"{view}.viewport[1]") >= last
    # Two writes with no word from the frontend between them: after the
    # first, the view still has the viewport that it had before it.
    ui.eval(f"{S}.note('one\\ntwo\\nthree'); {S}.flush(); {S}.note('four\\nfive'); {S}.flush()")
    ui.idle()
    more = value(ui, f"{S}.buffer.line_count")
    assert more > last + 4 and value(ui, f"{view}.viewport[1]") >= more


def test_a_view_follows_when_its_frontend_answers_an_older_write(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    send(ui, "stream 0.3")
    wait_for(ui, "idle")
    view = f"next(v for v in _f.windows() if v.buffer is {S}.buffer)"
    assert value(ui, f"{view}.viewport[1]") >= value(ui, f"{S}.buffer.line_count")
    # Writes come faster than the frontend draws them.  Its answer to the
    # first of two writes comes after the second: it is at the end of the
    # text that it had then, which is not the end of the buffer by now.
    ui.eval(
        f"_v = {view}\n{S}.note('one\\ntwo\\nthree'); {S}.flush(); _seen = {S}.buffer.line_count\n"
        f"{S}.note('four\\nfive'); {S}.flush()\n"
        f"_v.viewport = (_seen - 10, _seen, 15); _v.at_end = True\n"
        f"{S}.note('six\\nseven'); {S}.flush()"
    )
    ui.idle()
    more = value(ui, f"{S}.buffer.line_count")
    assert more > value(ui, "_seen") + 4 and value(ui, f"{view}.viewport[1]") >= more
    # One that says that it is not at its end has been scrolled back: it stays.
    ui.eval("_v.reveal(0, 'top')")
    ui.idle()
    top = value(ui, "_v.viewport")
    assert value(ui, "_v.at_end") is False and top[0] == 1
    ui.eval(f"{S}.note('eight\\nnine'); {S}.flush()")
    ui.idle()
    assert value(ui, "_v.viewport") == top


def test_a_long_conversation_loses_its_oldest_entries(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    ui.eval("ed.options.process_output_limit = 1000")
    header = text(ui).split("\n\n")[0]
    for number in range(8):
        ui.eval(f"{S}.send('say turn{number} ' + 'x' * 200)")
        wait_for(ui, "idle")
    shown = text(ui)
    assert len(shown) <= 1250 and shown.startswith(header + "\n\n")
    assert "turn0" not in shown and "say turn7" in shown and shown.endswith("\n\n")
    # What is left is what the session thinks is there: a later change lands in its place.
    send(ui, "tool")
    wait_for(ui, "idle")
    assert text(ui).endswith("\nRead notes.txt\n\nIt says hello.\n\n")


def test_a_message_of_megabytes_is_written_in_pieces(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    ui.eval("ed.options.process_output_limit = 50_000_000")
    line = "a line of sixty-four characters, with its line break at the end\n"
    count = 2 * 1024 * 1024 // len(line)
    send(ui, "big 2")
    wait_for(ui, "idle")
    # The turn has ended, and the text is still on its way into the buffer:
    # no write is larger than a turn of the loop has time for.
    assert value(ui, f"len({S}.buffer)") < len(line) * count
    ui.type("meanwhile")
    until(ui, lambda: value(ui, f"len({S}.buffer)") > len(line) * count, 30)
    shown = text(ui)
    assert shown.count(line) == count and value(ui, f"{S}.cell.text") == "meanwhile"
    assert shown.endswith("at the end\n\n") and "\na line of" in shown
    assert value(ui, f"len({S}.transcript.take_changed())") == 0
    # What comes after it goes after it.
    ui.keys("C-a", "C-k")
    send(ui, "tool")
    wait_for(ui, "idle")
    assert text(ui).endswith("\nIt says hello.\n\n")
    assert text(ui).count(line) == count


def test_the_cell_is_made_again_when_its_frame_has_gone(engine: Any, project: Path) -> None:
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as first:
        prepare(first)
        first.call("project.add", str(project))
        start(first, project)
        first.type("a draft")
        first.eval("_f.delete()")
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as ui:
        prepare(ui)
        ui.call("project.switch", "alpha")
        assert value(ui, f"({S}.cell.closed, {S}.state)") == (True, "idle")
        ui.call("agent.show")
        assert value(ui, f"({S}.cell.closed, {S}.cell.text, _f.focus is {S}.cell.view)") == (
            False,
            "a draft",
            True,
        )
        ui.type(" and more")
        ui.keys("C-a", "C-k")
        send(ui, "hello")
        wait_for(ui, "idle")
        assert text(ui).endswith("\nYou said: hello\n\n")


def test_the_prompt_area_where_there_is_no_input_cell(ui: HeadlessUI, project: Path) -> None:
    ui.eval("ed.options.agent_input = 'prompt'")
    start(ui, project)
    assert value(ui, f"({S}.cell, _f.focus.buffer is {S}.buffer)") == (None, True)
    assert not text(ui).endswith("\n\n")
    ui.keys("i")
    assert ui.prompt_label() == "Scripted agent: "
    ui.type("hello there")
    ui.keys("<return>")
    wait_for(ui, "idle")
    assert text(ui).endswith("hello there\n\nYou said: hello there\n")
    # <return> in the conversation asks too, and the prompt is in the same history.
    ui.keys("<return>")
    ui.keys("M-p")
    assert value(ui, "_f.prompts[-1].text") == "hello there"
    ui.keys("C-g")


def test_a_frontend_that_cannot_draw_the_cell_asks_in_the_prompt_area(
    engine: Any, project: Path
) -> None:
    with HeadlessUI(engine, rows=24, cols=90) as ui:  # as the terminal frontend attaches
        prepare(ui)
        ui.call("project.add", str(project))
        start(ui, project)
        assert value(ui, f"{S}.cell") is None and not text(ui).endswith("\n\n")
        ui.keys("i")
        assert ui.prompt_label() == "Scripted agent: "
        ui.keys("C-g")


# -- several sessions ------------------------------------------------------------------------


def test_two_sessions_in_two_projects(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    other = make_project(tmp_path, "beta")
    records = [tmp_path / "record-a", tmp_path / "record-b"]
    start(ui, project, record=records[0])
    ui.type("a draft")
    ui.call("project.add", str(other))
    assert value(ui, "_f.workspace.name") == "beta"
    # The input cell is put away with its window, and not closed as a prompt is.
    assert value(ui, f"({S}.cell.closed, {S}.cell.text)") == (False, "a draft")
    start(ui, other, record=records[1])
    a, b = "_agent.sessions()[0]", "_agent.sessions()[1]"
    assert value(ui, f"({a}.label, {b}.label)") == ("kit", "kit<2>")
    assert value(ui, f"({a}.workspace.name, {b}.workspace.name)") == ("alpha", "beta")
    assert value(ui, f"{a}.pid != {b}.pid") is True
    cwds = [
        next(m for m in recorded(record) if m.get("method") == "session/new")["params"]["cwd"]
        for record in records
    ]
    assert cwds == [str(project), str(other)]
    # A turn in one says nothing in the other.
    send(ui, "say from beta")
    wait_for(ui, "idle", b)
    assert "from beta" in text(ui, b) and "from beta" not in text(ui, a)
    ui.call("agent.list")
    assert value(ui, "ed.buffers.get('*agents*').text") == (
        "Sessions: 2 idle.\n\n      kit     alpha  idle\n      kit<2>  beta   idle\n"
    )
    # `agent.show` shows the conversation of the project that the frame is in.
    ui.call("project.switch", "alpha")
    ui.call("agent.show")
    assert value(ui, f"(_f.focus is {a}.cell.view, {a}.cell.text)") == (True, "a draft")
    # A project that is removed takes its session with it.
    pid = value(ui, f"{b}.pid")
    ui.call("project.remove", "beta")
    gone(pid)
    assert value(ui, "[s.label for s in _agent.sessions()]") == ["kit"]


def test_agent_show_starts_the_default_agent(ui: HeadlessUI, project: Path) -> None:
    define(ui)
    trust(ui, project)
    ui.eval("ed.options.agent_default = 'kit'")
    ui.call("agent.show")
    wait_for(ui, "idle")
    assert value(ui, f"{S}.label") == "kit"
    # Shown again from another window, it is the same conversation.
    ui.keys("C-x", "o")
    assert value(ui, "_agent.session_of(_f.focus.buffer) is None")
    ui.call("agent.show")
    assert value(ui, f"(len(_agent.sessions()), _f.focus is {S}.cell.view)") == (1, True)
    assert value(ui, "len(_f.windows())") == 2


def test_an_agent_that_is_not_known(ui: HeadlessUI, project: Path) -> None:
    ui.call("agent.new", "nobody")
    assert "There is no agent 'nobody': the agents are antigravity, claude, codex" in ui.message
    ui.call("agent.cancel")
    assert "This project has no conversation with an agent" in ui.message
    assert value(ui, "_agent.sessions()") == []


# -- what else an agent sends (doc/ACP.md 10.2, 11.2 and 13) ---------------------------------


def test_a_change_is_seen_before_it_is_allowed(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "askdiff")
    wait_for(ui, "asking")
    # The counts of the lines added and removed are on the tool call's line.
    assert (
        "Edit notes.txt  +2  needs you\n    a Allow   A Always allow   r Reject   d diff\n"
    ) in text(ui)
    # C-c C-d in the cell compares what the file holds with what it would hold.
    ui.keys("C-c", "C-d")
    assert value(ui, "_f.diff is not None and not _f.diff.ended") is True
    left, right = value(ui, "(_f.diff.old_buffer.name, _f.diff.new_buffer.name)")
    assert (left, right) == ("*notes.txt: before*", "*notes.txt: after*")
    assert value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)") == (
        "hello\n",
        "hello\nand more\nand more still\n",
    )
    # Each side is read-only, and in the mode of the file's name.
    assert value(ui, "(_f.diff.old_buffer.read_only, _f.diff.new_buffer.read_only)") == (
        True,
        True,
    )
    assert value(ui, "_f.diff.new_buffer.mode.name") == value(
        ui, f"ed.buffers.visit({str(project / 'notes.txt')!r}).mode.name"
    )
    assert state(ui) == "asking"
    # `diff.close` goes back to the conversation, and the request still waits.
    ui.call("diff.close")
    assert value(ui, "_f.diff") is None
    assert value(ui, f"any(w.buffer is {S}.buffer for w in _f.windows())") is True
    assert (
        value(ui, "[b.name for b in ed.buffers if 'before' in b.name or 'after' in b.name]") == []
    )
    # A comparison that ends because the user shows a file in its window
    # leaves the file there, and the keyboard with it.
    ui.keys("C-c", "C-d")
    assert value(ui, "_f.diff is not None") is True
    ui.call("files.find", str(project / "notes.txt"))
    assert value(ui, "_f.diff") is None
    assert value(ui, "(_f.focus.buffer.file.name, _f.focus is _f.window)") == ("notes.txt", True)
    ui.call("agent.show")
    # `d` on the tool call, and the link, do the same; a second comparison takes the first's place.
    go_to(ui, "Edit notes.txt")
    ui.keys("d")
    assert value(ui, "_f.diff.new_buffer.name") == "*notes.txt: after*"
    ui.eval(f"_agent._follow({S}, {text(ui).index('d diff')})")
    ui.idle()
    assert value(ui, "_f.diff.new_buffer.name") == "*notes.txt: after*"
    ui.call("diff.close")
    in_conversation(ui)
    ui.keys("a")
    wait_for(ui, "idle")
    assert "\nEdited notes.txt  +2\n" in text(ui)
    assert answers(record)[-1]["outcome"]["optionId"] == "allow"
    # A tool call that carries no change has nothing to compare.
    send_from(ui, "tool")
    wait_for(ui, "idle")
    go_to(ui, "Read notes.txt")
    ui.keys("d")
    assert "no change to compare" in ui.message


def test_moving_among_tool_calls_and_opening_one(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    for prompt in ("tool", "output", "askdiff"):
        send_from(ui, prompt)
        until(ui, lambda: state(ui) in ("idle", "asking"))
    ui.eval(f"{S}.cancel()")
    wait_for(ui, "idle")
    shown = text(ui)
    places = [shown.index(line) + 1 for line in ("\nRead notes.txt", "\nRan ", "\nEdit notes.txt")]
    # n and p go from one tool call to the next, from wherever the cursor is.
    in_conversation(ui)
    ui.eval("_f.focus.selections.set([(0, 0)])")
    seen = []
    for _ in places:
        ui.keys("n")
        seen.append(value(ui, "_f.focus.cursor.pos"))
    assert seen == places
    ui.keys("n")
    assert "No more tool calls" in ui.message
    ui.keys("p")
    assert value(ui, "_f.focus.cursor.pos") == places[1]
    # From inside the line of a tool call, p goes to the one before it.
    ui.eval(f"_f.focus.selections.set([({places[1] + 2}, ) * 2])")
    ui.keys("p")
    assert value(ui, "_f.focus.cursor.pos") == places[0]
    ui.keys("p")
    assert "No earlier tool calls" in ui.message
    # <return> on a tool call opens it.  Its details say where it worked, and
    # <return> there opens the file at its line, in the other window.
    ui.keys("<return>")
    ui.eval(f"{S}.flush()")
    shown = text(ui)
    assert shown.index("\n    ", places[0]) < shown.index("\nRan ")
    ui.eval(f"_f.focus.selections.set([({shown.index(chr(10) + '    ', places[0]) + 5}, ) * 2])")
    ui.keys("<return>")
    assert value(ui, "_f.focus.buffer.file.name") == "notes.txt"
    assert value(ui, f"any(w.buffer is {S}.buffer for w in _f.windows())") is True
    # The output of an open tool call shows its first lines, and <return>
    # below them shows all of it, there.
    ui.eval("ed.options.agent_tool_output_lines = 3")
    in_conversation(ui)
    click(ui, "\nRan "[1:])
    ui.eval(f"{S}.flush()")
    shown = text(ui)
    assert "    line 3\n    … 9 more lines\n" in shown and "line 4" not in shown
    go_to(ui, "… 9 more lines")
    ui.keys("<return>")
    ui.eval(f"{S}.flush()")
    opened = "".join(f"    line {n}\n" for n in range(1, 13)) + "    show less\n"
    assert opened in text(ui) and "more lines" not in text(ui)
    # "show less" folds it again.
    go_to(ui, "show less")
    ui.keys("<return>")
    ui.eval(f"{S}.flush()")
    assert "    line 3\n    … 9 more lines\n" in text(ui) and "line 4" not in text(ui)
    # A click on one of its lines opens it too.
    click(ui, "line 2")
    ui.eval(f"{S}.flush()")
    assert opened in text(ui)
    # A press on an open output's lines leaves it open, so they can be selected.
    click(ui, "line 7")
    ui.eval(f"{S}.flush()")
    assert opened in text(ui)
    # All of it is in a buffer when it is more than an open output shows.
    ui.eval("import rig.agent.transcript as _t; _t.OPEN_LINES = 10")
    ui.eval(f"{S}.transcript.touch_all(); {S}.flush()")
    go_to(ui, "… 2 more lines, in a buffer")
    ui.keys("<return>")
    assert value(ui, "_f.focus.buffer.name") == "*agent output: kit*"
    assert value(ui, "_f.focus.buffer.text") == "".join(f"line {n}\n" for n in range(1, 13))
    ui.eval("_t.OPEN_LINES = 500")
    in_conversation(ui)
    go_to(ui, "show less")
    ui.keys("<return>")
    # The option says how many lines, for every conversation.
    ui.eval("ed.options.agent_tool_output_lines = 2")
    ui.eval(f"{S}.flush()")
    assert "    line 2\n    … 10 more lines\n" in text(ui) and "line 3" not in text(ui)
    # <return> anywhere else moves to the input cell.
    go_to(ui, text(ui).split("\n", 1)[0])  # the header
    ui.keys("<return>")
    assert value(ui, f"_f.focus is {S}.cell.view") is True


def test_the_plan_stays_above_the_input_cell(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "plan")
    wait_for(ui, "idle")
    plan = "\n▍Plan\n  ✓ Find the file\n  ▸ Change it\n"
    assert text(ui).endswith(f"\nFound it.\n{plan}\n")
    assert text(ui).count("▍Plan") == 1
    # What is said later goes above the plan.
    send(ui, "say more")
    wait_for(ui, "idle")
    assert text(ui).endswith(f"\nsay more\n\nmore \n{plan}\n")
    # A new plan replaces the old one, whole.
    send(ui, "plan")
    wait_for(ui, "idle")
    assert text(ui).count("▍Plan") == 1 and text(ui).endswith(f"Found it.\n{plan}\n")
    spans = value(ui, f"[(s.start, s.end, s.get('face')) for s in {S}.buffer.layer('agent')]")
    assert [(text(ui)[a:b], face) for a, b, face in spans if text(ui)[a:b] == "▍Plan"] == [
        ("▍Plan", "agent-agent")
    ]


def test_thoughts_notices_and_compaction(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "think")
    wait_for(ui, "idle")
    assert "\nThinking\n\nHere it is.\n" in text(ui)
    assert "The user wants" not in text(ui)
    ui.eval("ed.options.agent_show_thoughts = True")
    ui.eval(f"{S}.flush()")
    assert "\nThinking\nThe user wants an answer.\nI will give one.\n\n" in text(ui)
    spans = value(
        ui,
        f"[(s.start, s.end) for s in {S}.buffer.layer('agent') if s.get('face') == 'agent-thought']",
    )
    assert [text(ui)[a:b] for a, b in spans] == [
        "Thinking\nThe user wants an answer.\nI will give one."
    ]
    # A notice is a line of the conversation, and a message of its severity.
    send(ui, "notice")
    wait_for(ui, "idle")
    assert (
        "\nNearly out of quota: Three requests are left\n\nContext compacted\n\nDone.\n"
    ) in text(ui)
    assert ("Scripted agent: Nearly out of quota", "warning") in ui.model.messages


def test_a_fence_that_nothing_closes_leaves_the_rest_in_its_faces(
    ui: HeadlessUI, project: Path
) -> None:
    """A fence in a prompt, a command or a tool's output, with no fence after
    it, is not a code block that runs to the end of the conversation
    (ALG-225): its text and all that follows are in their own faces."""
    start(ui, project)
    send(ui, "think about ```sh")
    wait_for(ui, "idle")
    ui.idle()
    view = ui.view_showing("*agent: kit*")
    assert view is not None
    faces: dict[str, set[int]] = {}
    for line in view.lines:
        runs = [run for run in line[1] if isinstance(run[1], str)]
        faces["".join(run[1] for run in runs)] = {run[2] for run in runs}
    assert faces["think about ```sh"] == {0}
    assert faces["Here it is."] == {0}


def test_the_agents_markdown_is_drawn_as_it_arrives(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "say **one** two `three`")
    wait_for(ui, "idle")
    # The text is the agent's Markdown, and its markup is hidden.
    assert "\n**one** two `three` \n" in text(ui)
    spans = f"{S}.buffer.layer('agent')"
    hidden = value(ui, f"[{S}.buffer[s.start:s.end] for s in {spans} if s.get('invisible')]")
    assert [piece.strip() for piece in hidden] == ["**", "**", "`", "`"]
    faced = value(ui, f"[({S}.buffer[s.start:s.end], s.get('face')) for s in {spans}]")
    assert ("one", "bold") in faced and ("three", "agent-code") in faced
    ui.idle()
    view = ui.view_showing("*agent: kit*")
    # It begins with no dot (doc/ACP.md 10.8).
    assert view is not None and "one two three" in ui.lines_of(view)
    # The conversation is in a font of varying widths, and code is not.
    face = ui.model.faces[view.info["face"]]
    assert face["family"] == "system-ui"
    code = next(run[2] for line in view.lines for run in line[1] if run[1] == "three")
    assert "monospace" in ui.model.faces[code]["family"]

    # The address of a link is said when the pointer rests on it.
    ui.eval(
        f"from rig.agent import acp as _a; _t = {S}.transcript\n"
        "_t.apply(_a.AgentMessageChunk(_a.Text('See [the docs](https://example.com/d).'), 'm8'))\n"
        f"{S}.flush()"
    )
    view_id = value(
        ui,
        f"_f.window.id if _f.window.buffer is {S}.buffer else "
        f"next(w.id for w in _f.windows() if w.buffer is {S}.buffer)",
    )
    line, offset = value(
        ui,
        f"(lambda b, p: (b.line_of(p), p - b.line_start(b.line_of(p))))"
        f"({S}.buffer, {S}.buffer.text.index('the docs') + 2)",
    )
    ui.client.notify("input.hover", view_id, line, offset)
    until(ui, lambda: ui.message == "https://example.com/d")

    # A piece that arrives at the end of a message leaves the spans before
    # it as they were: only what is after the change is made again.
    ui.eval(
        f"from rig.agent import acp as _a; _t = {S}.transcript\n"
        "_m = _t.apply(_a.AgentMessageChunk(_a.Text('A **first** line.'), 'm9'))\n"
        f"{S}.flush()\n_at = {S}.buffer.text.index('A **first**')\n"
        f"_before = [s for s in {spans} if _at <= s.start < _at + 17]"
    )
    assert value(ui, f"sorted({S}.buffer[s.start:s.end] for s in _before)") == [
        "**",
        "**",
        "first",
    ]
    ui.eval(f"_t.apply(_a.AgentMessageChunk(_a.Text(' And **more'), 'm9')); {S}.flush()")
    assert value(ui, f"all(s in list({spans}) for s in _before)") is True
    assert value(
        ui, f"[{S}.buffer[s.start:s.end] for s in {spans} if s.get('face') == 'bold'][-2:]"
    ) == [
        "first",
        "more",
    ]


def test_a_double_click_in_a_conversation_selects_a_word(engine: Any, project: Path) -> None:
    # A frame that can draw a Markdown preview, where a double click in a
    # Markdown buffer shows one (doc/PREVIEW.md P6).
    drawing = {"capabilities": [*WORKBENCH["capabilities"], "preview"]}
    with HeadlessUI(engine, rows=24, cols=90, attach=drawing) as ui:
        prepare(ui)
        ui.call("project.add", str(project))
        start(ui, project)
        send(ui, "say hello there")
        wait_for(ui, "idle")
        # In a conversation it selects the word, as in any text, and the
        # window still shows the conversation's text.
        shown = text(ui)
        at = shown.index("hello")
        line = shown.count("\n", 0, at) + 1
        offset = at - shown.rfind("\n", 0, at) - 1
        view = value(ui, f"next(w.id for w in _f.windows() if w.buffer is {S}.buffer)")
        ui.client.notify("input.mouse", 1, "press", 2, "", view, "text", line, offset + 1)
        ui.idle()
        window = f"next(w for w in _f.windows() if w.buffer is {S}.buffer)"
        assert value(ui, f"{window}.preview") is False
        assert value(ui, f"{window}.selections.primary.text") == "hello"


def test_a_link_in_an_agents_message_opens_in_the_browser(engine: Any, project: Path) -> None:
    drawing = {"capabilities": [*WORKBENCH["capabilities"], "context_menu"]}
    with HeadlessUI(engine, rows=24, cols=90, attach=drawing) as ui:
        prepare(ui)
        ui.call("project.add", str(project))
        start(ui, project)
        # The browser is a recorder here.
        ui.eval("from rig.std import links as _links; _opened = []; _links.opener = _opened.append")
        ui.eval(
            f"_t = {S}.transcript\n"
            "_t.apply(_acp.AgentMessageChunk(_acp.Text("
            "'See [the **docs**](https://example.com/d) or [this](file:///etc/passwd).'), 'm1'))\n"
            f"{S}.flush()"
        )
        in_conversation(ui)
        # The pointer over a link is a hand: its face says so to the frontend.
        ui.idle()
        view = ui.view_showing("*agent: kit*")
        assert view is not None
        runs = [run for line in view.lines for run in line[1] if isinstance(run[1], str)]
        assert ui.model.faces[next(run[2] for run in runs if run[1].startswith("the "))].get(
            "pointer"
        )
        assert not ui.model.faces[next(run[2] for run in runs if run[1].startswith("See "))].get(
            "pointer"
        )
        # A click on a link opens its address.
        click(ui, "the **docs**")
        assert value(ui, "_opened") == ["https://example.com/d"]
        assert ui.message == "Opened https://example.com/d"
        # An address that is not on the web is not opened: the agent chose it.
        click(ui, "this](")
        assert value(ui, "_opened") == ["https://example.com/d"]
        assert ui.message == "Not opened: file:///etc/passwd is not a web address"

        # A right click on a link shows its menu, and does what is chosen.
        asked: list[Any] = []
        answers = iter(["copy", "copy_text", "open", None])

        def answer(items: Any) -> Any:
            asked.append(items)
            return next(answers)

        ui.client.request_handlers["ui.context_menu"] = answer

        def right_click(words: str) -> None:
            shown = text(ui)
            at = shown.index(words)
            line = shown.count("\n", 0, at) + 1
            offset = at - shown.rfind("\n", 0, at) - 1
            view = value(ui, f"next(w.id for w in _f.windows() if w.buffer is {S}.buffer)")
            ui.client.notify("input.mouse", 3, "press", 1, "", view, "text", line, offset + 1)
            ui.idle()

        top = "ed.kill_ring.top.text"
        right_click("docs")
        assert [item["label"] for item in asked[0]] == [
            "Open link in browser",
            "Copy link address",
            "Copy link text",
        ]
        assert value(ui, top) == "https://example.com/d"
        right_click("the **docs**")  # the text as it is shown, without its markup
        assert value(ui, top) == "the docs"
        right_click("docs")
        assert value(ui, "_opened") == ["https://example.com/d"] * 2
        right_click("docs")  # nothing chosen: nothing is done
        assert value(ui, "_opened") == ["https://example.com/d"] * 2 and len(asked) == 4
        # Elsewhere there is no menu.
        right_click("See")
        assert len(asked) == 4


def test_a_file_named_in_an_agents_message_opens_in_rig(engine: Any, project: Path) -> None:
    (project / "doc").mkdir()
    (project / "doc" / "a.md").write_text("one\ntwo\nthree\n")
    drawing = {"capabilities": [*WORKBENCH["capabilities"], "context_menu"]}
    with HeadlessUI(engine, rows=24, cols=90, attach=drawing) as ui:
        prepare(ui)
        ui.call("project.add", str(project))
        start(ui, project)
        ui.eval(
            f"_t = {S}.transcript\n"
            "_t.apply(_acp.AgentMessageChunk(_acp.Text("
            "'Read `doc/a.md:2`, not `doc/none.md`, or [the doc](doc/a.md).\\nAnd'), 'm1'))\n"
            f"{S}.flush()"
        )
        in_conversation(ui)

        def opens(words: str) -> Any:
            at = text(ui).index(words)
            spans = f"{S}.buffer.layer('agent').at({at})"
            return value(
                ui, f"next((s.get('agent_link') for s in {spans} if s.get('agent_link')), None)"
            )

        # The files are looked for away from the loop once the names' line
        # has ended, and the message is drawn again when the answer comes: a
        # name of a file that exists is a link, and one that names no file is
        # not (doc/ACP.md 10.7, M5).
        until(ui, lambda: opens("doc/a.md:2") is not None)
        file = str(project / "doc" / "a.md")
        assert opens("doc/a.md:2") == ("file", file, 2, 0)
        assert opens("the doc") == ("file", file, 0, 0)
        assert opens("doc/none.md") is None
        # A click opens the file, at its line.
        click(ui, "doc/a.md:2")
        assert value(ui, "(_f.focus.buffer.file.name, _f.focus.cursor.pos)") == ("a.md", 4)

        # A right click shows the menu of a file, and does what is chosen.
        ui.call("agent.show")
        asked: list[Any] = []
        answers = iter(["copy", "copy_text"])

        def answer(items: Any) -> Any:
            asked.append(items)
            return next(answers)

        ui.client.request_handlers["ui.context_menu"] = answer
        shown = text(ui)
        at = shown.index("the doc")
        line, offset = shown.count("\n", 0, at) + 1, at - shown.rfind("\n", 0, at) - 1
        view = value(ui, f"next(w.id for w in _f.windows() if w.buffer is {S}.buffer)")
        right_click = ("input.mouse", 3, "press", 1, "", view, "text", line, offset + 1)
        ui.client.notify(*right_click)
        ui.idle()
        assert [item["label"] for item in asked[0]] == ["Open file", "Copy path", "Copy link text"]
        assert value(ui, "ed.kill_ring.top.text") == file
        ui.client.notify(*right_click)
        ui.idle()
        assert value(ui, "ed.kill_ring.top.text") == "the doc"
        # What the menu does, a command does at the cursor (doc/INTERFACE.md X16).
        ui.eval(
            f"_w = next(w for w in _f.windows() if w.buffer is {S}.buffer)\n"
            f"_f.focus_view(_w); _w.selections.set([({at}, {at})])"
        )
        ui.call("agent.copy_link_address")
        assert value(ui, "ed.kill_ring.top.text") == file
        ui.call("agent.copy_link_text")
        assert value(ui, "ed.kill_ring.top.text") == "the doc"


def test_below_a_turn_is_how_long_it_took_and_when_it_ended(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "say one")
    wait_for(ui, "idle")
    ui.idle()
    view = ui.view_showing("*agent: kit*")
    assert view is not None
    # Under the reply's last line, and not in the text.
    under = [
        row[0][0]
        for line in view.lines
        if line[0].get("below")
        for row in line[0]["below"][0]["rows"]
    ]
    assert len(under) == 1 and re.fullmatch(
        r"✻ Worked for \d+s · done \d{1,2}:\d\d [AP]M", under[0]
    )
    assert "Worked for" not in text(ui)
    # With room above it, and a button at its right that copies the answer.
    block = next(line[0]["below"][0] for line in view.lines if line[0].get("below"))
    assert block["space"] == 0.5
    button = block["rows"][0][1]
    assert button[0] == "Copy" and button[2]["icon"] == "copy"
    assert button[2]["command"][:2] == ["agent.copy_answer", "kit"]
    ui.call(*button[2]["command"])
    assert value(ui, "_f.last_clipboard") == "one"
    assert value(ui, "ed.kill_ring.entries[-1].text") == "one"
    assert ui.message == "Copied the answer"


def test_a_click_on_the_sign_before_a_group_opens_it(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    ui.eval(
        f"_t = {S}.transcript\n"
        "for _gi, _gtitle in enumerate(('date', 'uname -m')):\n"
        "    _t.apply(_acp.ToolCall(f'g{_gi}', _gtitle, kind='execute', status='completed'))\n"
        f"{S}.flush()"
    )
    in_conversation(ui)

    def press_sign(words: str) -> None:
        """Press the mouse on the sign before the line that WORDS begins,
        which is drawn at the line's start (doc/CONSISTENCY.md stage 2)."""
        shown = text(ui)
        at = shown.index(words)
        line = shown.count("\n", 0, at) + 1
        view = value(ui, f"next(w.id for w in _f.windows() if w.buffer is {S}.buffer)")
        ui.client.notify("input.mouse", 1, "press", 1, "", view, "text", line, 0)
        ui.idle()
        ui.eval(f"{S}.flush()")

    press_sign("Ran 2 commands")
    assert "\nRan date\nRan uname -m\n" in text(ui)
    press_sign("Ran date")  # a tool call's sign opens its details
    assert value(ui, f"{S}.transcript.entries[-2].open") is True
    press_sign("Ran 2 commands")
    assert "Ran date" not in text(ui)


def test_folding_a_group_with_a_click_selects_nothing(ui: HeadlessUI, project: Path) -> None:
    """The lines move under the pointer as a group opens or folds, and the
    frontend says that the mouse was dragged to where it now is."""
    start(ui, project)
    send(ui, "say Some words before the tools.")
    wait_for(ui, "idle")
    ui.eval(
        f"_t = {S}.transcript\n"
        "for _gi, _gtitle in enumerate(('date', 'uname -m')):\n"
        "    _t.apply(_acp.ToolCall(f'g{_gi}', _gtitle, kind='execute', status='completed'))\n"
        f"{S}.flush()"
    )
    in_conversation(ui)
    view = value(ui, f"next(w.id for w in _f.windows() if w.buffer is {S}.buffer)")

    def mouse(action: str, words: str) -> None:
        shown = text(ui)
        at = shown.index(words)
        line = shown.count("\n", 0, at) + 1
        length = len(shown[at : shown.index("\n", at)])
        ui.client.notify("input.mouse", 1, action, 1, "", view, "text", line, length)
        ui.idle()
        ui.eval(f"{S}.flush()")

    def selected() -> bool:
        return (
            value(
                ui,
                f"next(w for w in _f.windows() if w.buffer is {S}.buffer).selections.primary.empty",
            )
            is False
        )

    mouse("press", "Ran 2 commands")  # opens it
    mouse("drag", "Some words")
    mouse("release", "Some words")
    assert "Ran date" in text(ui) and not selected()
    mouse("press", "Ran 2 commands")  # folds it
    mouse("drag", "Some words")
    mouse("release", "Some words")
    assert "Ran date" not in text(ui) and not selected()
    # A press on text that is no link is the start of a drag, as in any text.
    mouse("press", "Some words")
    mouse("drag", "Ran 2 commands")
    assert selected()


def test_the_input_cell_says_how_it_is_drawn(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)

    def told() -> Any:
        ui.idle()
        view = ui.view_showing("*agent: kit*")
        assert view is not None
        return view.lines[-1][1][-1][1]  # the object of the line that the cell is in

    # The plan's ring, last in the row: grey, with no figure, until the plan is known.
    plan = {
        "text": "",
        "command": ["agent.quota"],
        "meter": 0.0,
        "title": "Plan: not reported",
        "tone": "unknown",
    }

    def row(mode: str, model: str, effort: str) -> list[Any]:
        def item(text: str, what: str) -> dict[str, Any]:
            return {"text": text, "command": ["agent.choose", what]}

        attach = {
            "text": "",
            "symbol": "plus",
            "title": "Attach files",
            "command": ["agent.attach"],
        }
        return [[attach, item(mode, "mode")], [item(model, "model"), item(effort, "effort"), plan]]

    # Two lines while it holds fewer, as wide as the conversation's column, and
    # a row under what is typed: the button that attaches files (doc/ACP.md
    # AT1) and the mode at the left, and the model and the
    # effort at the right, each of which a click chooses, and the plan's ring.
    # Nothing is under the cell's border (doc/CONSISTENCY.md stage 4).
    cell = value(ui, f"{S}.cell.view.id")
    assert told() == {
        "minibuffer": cell,
        "dock": "bottom",  # drawn under the conversation, in view as it scrolls (ALG-240)
        "lines": [2, 12],
        "width": 90,  # the column (doc/CONSISTENCY.md stage 4)
        "info": row("Default", "Large", "Medium"),
        "covers": 0,
    }
    # The row follows the session, as the header does.
    ui.call("agent.mode", "plan")
    until(ui, lambda: told()["info"] == row("Plan", "Large", "Medium"))
    assert value(ui, f"_f.focus is {S}.cell.view") is True
    # Once the agent says how full the context is, a ring at the right shows it.
    send(ui, "usage free")
    wait_for(ui, "idle")
    # Its percentage is beside it, and the plan's ring stays last.
    ring = {"text": "26%", "meter": 0.265, "title": "Context: 53k of 200k tokens (26%)"}
    until(ui, lambda: told()["info"][1][-2] == ring)
    mine = row("Plan", "Large", "Medium")[1]
    assert told()["info"][1][:-2] == mine[:-1] and told()["info"][1][-1] == plan


def test_the_plan_ring_in_the_cells_row_shows_what_is_left_of_the_plan(
    engine: Any, project: Path
) -> None:
    drawing = {"capabilities": [*WORKBENCH["capabilities"], "context_menu"]}
    with HeadlessUI(engine, rows=24, cols=90, attach=drawing) as ui:
        prepare(ui)
        ui.call("project.add", str(project))

        def ring() -> dict[str, Any]:
            ui.idle()
            view = ui.view_showing("*agent: kit*")
            assert view is not None
            return view.lines[-1][1][-1][1]["info"][1][-1]  # last in the cell's row

        # The agent offers `quota`: Rig asks it, and the ring shows the window
        # that is closest to being used up, which is the weekly one.
        start(ui, project, "quota")
        until(ui, lambda: ring().get("meter") == 0.4)
        assert ring()["title"] == "Plan: Weekly: 40% used" and ring()["command"] == ["agent.quota"]
        assert ring()["text"] == "40%"  # beside the ring (doc/CONSISTENCY.md stage 4)
        assert "Plan:" not in text(ui)  # the cell's ring says it, and the header does not
        # The agent says that the figures changed.
        send(ui, "quota 85")
        wait_for(ui, "idle")
        until(ui, lambda: ring().get("meter") == 0.85)
        assert ring()["tone"] == "warning" and ring()["text"] == "85%"
        # A click shows every window that is known, and "Ask again" asks.
        asked: list[Any] = []
        answers = iter(["again", None])

        def answer(items: Any) -> Any:
            asked.append(items)
            return next(answers)

        ui.client.request_handlers["ui.context_menu"] = answer
        ui.call("agent.quota")
        assert [item["label"] for item in asked[0]] == ["Weekly: 85% used", "Ask again"]
        until(ui, lambda: ring().get("meter") == 0.4)  # what the agent answers when asked


def test_the_plan_ring_is_grey_until_the_agent_says_and_claude_says_one_window(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)

    def ring() -> dict[str, Any]:
        ui.idle()
        view = ui.view_showing("*agent: kit*")
        assert view is not None
        return view.lines[-1][1][-1][1]["info"][1][-1]  # last in the cell's row

    assert ring() == {
        "text": "",
        "command": ["agent.quota"],
        "meter": 0.0,
        "title": "Plan: not reported",
        "tone": "unknown",
    }
    assert "not reported" not in text(ui)  # the cell's ring says it, and the header does not
    # A usage update that carries Claude's last rate-limit event.
    send(ui, "ratelimit seven_day_opus")
    wait_for(ui, "idle")
    until(ui, lambda: ring().get("meter") == 0.3)
    assert ring()["title"] == "Plan: Weekly, Opus: 30% used"
    ui.call("agent.quota")  # a frontend that shows no menu is told in a message
    assert ui.message == "Weekly, Opus: 30% used"


def test_claudes_usage_fills_the_plan_ring_when_its_first_conversation_starts(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    """Claude's `/usage` is run in a process of its own (doc/ACP.md 30.12)."""
    # The scripted agent, under the name of Claude's adapter.
    adapter = tmp_path / "bin" / "claude-agent-acp"
    adapter.parent.mkdir()
    kit = shlex.join(acpkit.command("plain")[:2])
    adapter.write_text(f'#!/bin/sh\nexec {kit} "$@"\n')
    adapter.chmod(0o755)
    record = tmp_path / "record"
    define(ui, record=record, command=[str(adapter), "plain", "--record", str(record)])
    trust(ui, project)
    ui.call("agent.new", "kit")
    wait_for(ui, "idle")

    def ring() -> dict[str, Any]:
        ui.idle()
        view = ui.view_showing("*agent: kit*")
        assert view is not None
        return view.lines[-1][1][-1][1]["info"][1][-1]  # last in the cell's row

    def asked() -> list[str]:
        """Each time that `/usage` was sent."""
        return [
            m["params"]["sessionId"]
            for m in recorded(record)
            if m.get("method") == "session/prompt"
            and m["params"]["prompt"][0].get("text") == "/usage"
        ]

    def opened() -> list[Path]:
        """The directory of each session that was opened."""
        return [
            Path(m["params"]["cwd"]) for m in recorded(record) if m.get("method") == "session/new"
        ]

    # The window closest to being used up, of the three that it lists.
    until(ui, lambda: ring().get("meter") == 0.17)
    assert ring()["title"].startswith("Plan: Weekly, Fable: 17% used")
    # In a directory of its own, and not in the project.
    assert len(asked()) == 1
    assert [where.name for where in opened()].count("usage") == 1 and project in opened()
    # It is not shown in the conversation.
    assert "Usage" not in value(ui, f"{S}.buffer.text")
    # A second conversation of the profile does not run it again...
    ui.call("agent.new", "kit")
    until(ui, lambda: value(ui, "[s.state for s in _agent.sessions()]") == ["idle", "idle"])
    time.sleep(0.3)
    ui.idle()
    assert len(asked()) == 1
    # ...and "Ask again" does.
    ui.call("agent.quota")
    until(ui, lambda: len(asked()) == 2)
    assert "Weekly, Fable: 17% used" in ui.message


def test_a_conversation_that_continued_in_a_tab_not_on_show_has_its_cell_when_shown(
    ui: HeadlessUI, project: Path
) -> None:
    """As one that Rig continued at startup in a tab behind another
    (doc/ACP.md 14): it has no input cell until its tab is shown."""
    start(ui, project)
    ui.eval(f"{S}.cell.close(); {S}.cell = None")
    ui.eval("_f.window.show(ed.buffers.new('other.txt', 'x'))")
    ui.idle()
    assert value(ui, f"{S}.cell") is None
    # Its tab is clicked: the window shows it, and has the keyboard.
    ui.eval(f"from rig.hooks import window_changed as _wc; _f.window.show({S}.buffer); _wc.run(_f)")
    ui.idle()
    assert value(ui, f"{S}.cell is not None and not {S}.cell.closed") is True
    # The keyboard stays where the click put it.
    assert value(ui, f"_f.focus.buffer is {S}.buffer") is True


def test_a_conversation_that_continued_in_a_project_not_on_show_has_its_cell_when_shown(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    """As one that Rig continued at startup in a project other than the one
    on show: switching to its project shows it, and its input cell is made
    then.  A switch of project brings windows back without any view gaining
    the keyboard."""
    start(ui, project)
    ui.eval(f"{S}.cell.close(); {S}.cell = None")
    other = tmp_path / "other"
    other.mkdir()
    ui.eval(
        f"_home = _f.workspace; _f.switch(ed.workspaces.add(__import__('pathlib').Path({str(other)!r})))"
    )
    ui.idle()
    assert value(ui, f"{S}.cell") is None
    ui.eval("_f.switch(_home)")
    ui.idle()
    assert value(ui, f"{S}.cell is not None and not {S}.cell.closed") is True


def test_a_conversation_of_another_project_is_shown_in_its_own_with_its_cell(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    """`agent.show NAME`, as the board and the status bar run it, takes the
    frame to the conversation's project: a window of another would show it
    with no input cell, whose view is with its own project's windows."""
    start(ui, project)
    other = make_project(tmp_path, "beta")
    ui.call("project.add", str(other))
    start(ui, other)
    first, second = value(ui, "[s.label for s in _agent.sessions()]")
    for label, home in ((first, "alpha"), (second, "beta"), (first, "alpha")):
        ui.call("agent.show", label)
        ui.idle()
        found = f"next(s for s in _agent.sessions() if s.label == {label!r})"
        assert value(ui, "_f.workspace.name") == home
        assert value(ui, f"{found}.cell.view.id in _f.views") is True
        assert value(ui, f"_f.focus is {found}.cell.view") is True
        # Only its own project's windows show it.
        assert value(ui, f"sum(w.buffer is {found}.buffer for w in _f.windows())") == 1


def test_an_input_cell_whose_conversation_is_shown_in_another_project_is_drawn(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    """The view of a cell stays with the frame when it switches projects, so
    that a window of any project that shows the conversation draws it."""
    start(ui, project)
    other = make_project(tmp_path, "beta")
    ui.call("project.add", str(other))
    ui.eval(f"_s0 = {S}; _f.switch(ed.workspaces.add(__import__('pathlib').Path({str(other)!r})))")
    ui.eval("_f.window.show(_s0.buffer)")
    ui.idle()
    assert value(ui, "_s0.cell.view.id in _f.views") is True
    assert value(ui, "_s0.cell.view.id") in ui.model.views


def test_the_options_sidebar_says_how_full_the_conversations_context_is(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    ui.idle()
    # Nothing while the options sidebar is hidden.
    assert ui.model.context is None
    ui.call("view.toggle_options_sidebar")
    ui.idle()
    # Shown, before the agent has said anything: the panel says so.
    assert ui.model.context is not None
    assert (ui.model.context["used"], ui.model.context["size"]) == (None, None)
    send(ui, "usage")
    wait_for(ui, "idle")
    until(ui, lambda: (ui.model.context or {}).get("used") == 53_000)
    context = ui.model.context
    assert context is not None
    assert (context["size"], context["parts"]) == (200_000, [])
    assert context["title"] == value(ui, f"{S}.title") and context["cost"] == "$0.42"
    # Nothing for a window that shows another buffer.
    ui.eval(f"_f.focus_view(next(w for w in _f.windows() if w.buffer is not {S}.buffer))")
    ui.idle()
    assert ui.model.context is None


def test_the_options_sidebar_lists_an_agents_background_tasks_and_stops_one(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    ui.idle()
    assert ui.model.background is None  # the options sidebar is hidden
    ui.call("view.toggle_options_sidebar")
    until(ui, lambda: ui.model.background is not None)
    assert ui.model.background["empty"] == "No background tasks"
    send(ui, "background 30")
    wait_for(ui, "idle")
    until(ui, lambda: bool((ui.model.background or {}).get("groups")))
    panel = ui.model.background
    assert panel is not None and panel["count"] == "1" and panel["empty"] is None
    group = panel["groups"][0]
    assert group["title"] == value(ui, f"{S}.label")
    row = group["rows"][0]
    assert (row["name"], row["tool"], row["stop"]) == ("sleep 30", "bg-1", "Stop sleep 30")
    assert row["detail"].startswith("CPU ") and row["bar"] is None
    pid = row["id"]
    os.kill(pid, 0)  # it runs
    # Below its tool call, the conversation says that it runs (doc/ACP.md 32.6).
    until(ui, lambda: value(ui, f"{S}.transcript.tool('bg-1').running") is not None)
    # A click on the row shows the tool call that started it.
    ui.call("agent.show_background_task", pid)
    ui.idle()
    assert value(ui, f"{S}.entry_at(_f.focus.cursor.pos).ident") == "bg-1"
    ui.call("agent.stop_background_task", pid)
    assert "Stopped sleep 30" in ui.model.message
    until(ui, lambda: (ui.model.background or {}).get("empty") == "No background tasks")
    # It has ended.  The scripted agent does not wait for it, as a vendor's
    # does, so it may be left as a zombie until the agent ends.
    state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    assert state.stdout.strip() in ("", "Z") or state.stdout.startswith("Z")
    assert value(ui, f"{S}.transcript.tool('bg-1').running") is None
    # Its length is kept, for the time left of its next run.
    assert value(ui, "_agent.background_tasks().runs.get('sleep 30')")


def test_the_mode_model_and_effort_are_chosen_from_a_menu(engine: Any, project: Path) -> None:
    drawing = {"capabilities": [*WORKBENCH["capabilities"], "context_menu"]}
    with HeadlessUI(engine, rows=24, cols=90, attach=drawing) as ui:
        prepare(ui)
        ui.call("project.add", str(project))
        start(ui, project)
        asked: list[Any] = []
        answers = iter(["small", "high", "large", None, "plan"])

        def answer(items: Any) -> Any:
            asked.append(items)
            return next(answers)

        ui.client.request_handlers["ui.context_menu"] = answer
        # A click on the model shows its choices, with a mark at the one it is.
        ui.call("agent.choose", "model")
        until(ui, lambda: value(ui, f"{S}.model") == ("small", "Small"))
        assert [item["label"] for item in asked[0]] == ["✓  Large", "     Small"]
        assert "Scripted agent: model Small" in ui.message
        # The effort is the agent's option of the category `thought_level`.
        ui.call("agent.choose", "effort")
        until(ui, lambda: value(ui, f"{S}.effort") == ("high", "High"))
        assert [item["id"] for item in asked[1]] == ["low", "medium", "high"]
        ui.call("agent.choose", "model")
        until(ui, lambda: value(ui, f"{S}.model") == ("large", "Large"))
        # Nothing chosen: nothing changes.
        ui.call("agent.choose", "model")
        ui.idle()
        assert value(ui, f"{S}.model") == ("large", "Large") and len(asked) == 4
        ui.call("agent.choose", "mode")
        until(ui, lambda: value(ui, f"{S}.mode") == ("plan", "Plan"))
        # Shift+Tab goes to the next mode, and after the last to the first.  A
        # mode in which the agent does not ask is passed over.
        in_conversation(ui)
        ui.eval(f"_f.focus_view({S}.cell.view)")
        ui.keys("S-<tab>")
        until(ui, lambda: value(ui, f"{S}.mode") == ("default", "Default"))
        ui.keys("S-<tab>")
        until(ui, lambda: value(ui, f"{S}.mode") == ("plan", "Plan"))
        assert "Scripted agent: mode Plan" in ui.message


def test_modes_and_options(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    where = value(ui, f"paths.abbreviate({S}.root)")
    assert text(ui).startswith(f"Scripted agent · {where}\n")
    assert cell_says(ui).startswith("Default · Large")
    # An agent that has modes and no option for them is told with `session/set_mode`.
    ui.call("agent.mode", "plan")
    until(ui, lambda: cell_says(ui).startswith("Plan · Large"))
    assert "Scripted agent: mode Plan" in ui.message
    assert [m["params"] for m in recorded(record) if m.get("method") == "session/set_mode"] == [
        {"sessionId": "session-1", "modeId": "plan"}
    ]
    # The model is an option, and is chosen from the prompt area by its name.
    in_conversation(ui)
    ui.keys("M")
    ui.type("Small")
    ui.keys("<return>")
    until(ui, lambda: "Small" in cell_says(ui))
    ui.call("agent.set", "Fast", "on")
    sent = [m["params"] for m in recorded(record) if m.get("method") == "session/set_config_option"]
    assert sent == [
        {"sessionId": "session-1", "configId": "model", "value": "small"},
        {"sessionId": "session-1", "configId": "fast", "value": True, "type": "boolean"},
    ]
    assert value(ui, f"[(o.id, o.current) for o in {S}.options]") == [
        ("model", "small"),
        ("effort", "medium"),
        ("fast", True),
    ]
    # What the agent refuses is said, and nothing changes.
    ui.eval(
        f"import dataclasses; {S}.modes = dataclasses.replace({S}.modes, available=({S}.modes.available + (acp.Mode('odd', 'Odd'),)))".replace(
            "acp.", "_acp."
        )
    )
    ui.call("agent.mode", "odd")
    assert "Scripted agent refused: There is no mode odd" in ui.message
    assert cell_says(ui).startswith("Plan")
    ui.call("agent.mode", "nothing")
    assert "There is no mode 'nothing'" in ui.message
    # A title from the agent is in the header, and is what the tab says.
    assert value(ui, f"{S}.buffer.locals['tab_title']") == "Scripted agent"
    send_from(ui, "title Fix the marker line")
    wait_for(ui, "idle")
    assert text(ui).startswith(f"Scripted agent · Fix the marker line · {where}\n")
    assert value(ui, f"{S}.buffer.locals['tab_title']") == "Fix the marker line"
    send_from(ui, "title")
    wait_for(ui, "idle")
    assert text(ui).startswith(f"Scripted agent · {where}\n")
    assert value(ui, f"{S}.buffer.locals['tab_title']") == "Scripted agent"


def test_modes_that_are_an_option(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    start(ui, project, "options", record=record)
    assert cell_says(ui).startswith("Default · Large")
    in_conversation(ui)
    ui.keys("m")
    ui.type("Plan")
    ui.keys("<return>")
    until(ui, lambda: cell_says(ui).startswith("Plan · Large"))
    sent = [m for m in recorded(record) if m.get("method", "").startswith("session/set")]
    assert [m["method"] for m in sent] == ["session/set_config_option"]
    # A mode that does not ask is asked about by whichever command selects it:
    # `agent.set` reaches the same option as `agent.mode`.
    for command in (("agent.set", "Mode", "No questions"), ("agent.mode", "yolo")):
        ui.client.notify("engine.call", command[0], list(command[1:]))
        until(ui, lambda: "will not ask before it acts. Use this mode?" in ui.prompt_label())
        ui.type("n")
        until(ui, lambda: "The mode was not changed" in ui.message)
        assert value(ui, f"{S}.unguarded") is False
        ui.eval("ed.message('')")
    ui.client.notify("engine.call", "agent.set", ["Mode", "No questions"])
    until(ui, lambda: "Use this mode?" in ui.prompt_label())
    ui.type("y")
    until(ui, lambda: value(ui, f"{S}.unguarded") is True)
    # Any other option is set with no question.
    ui.call("agent.set", "Fast", "on")
    assert value(ui, f"dict((o.id, o.current) for o in {S}.options)['fast']") is True
    assert [
        m["method"] for m in recorded(record) if m.get("method", "").startswith("session/set")
    ] == ["session/set_config_option"] * 3


def test_a_mode_that_does_not_ask(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    # `agent.mode` asks before it selects such a mode, each time.
    in_conversation(ui)
    ui.keys("m")
    ui.type("No questions")
    ui.keys("<return>")
    until(ui, lambda: "will not ask before it acts. Use this mode?" in ui.prompt_label())
    ui.type("n")
    assert "The mode was not changed" in ui.message and value(ui, f"{S}.unguarded") is False
    assert not [m for m in recorded(record) if m.get("method") == "session/set_mode"]
    ui.keys("m")
    ui.type("No questions")
    ui.keys("<return>")
    until(ui, lambda: "Use this mode?" in ui.prompt_label())
    ui.type("y")
    until(ui, lambda: value(ui, f"{S}.unguarded") is True)
    ui.eval(f"{S}.flush()")
    # The header says so, in a face of its own.
    first = text(ui).split("\n", 1)[0]
    assert first.endswith(" · no approvals") and cell_says(ui).startswith("No questions")
    spans = value(
        ui,
        f"[(s.start, s.end) for s in {S}.buffer.layer('agent') if s.get('face') == 'agent-unguarded']",
    )
    assert spans == [(0, len(first))]
    # So does the item of the status bar, while the session is not idle.
    send_from(ui, "wait")
    wait_for(ui, "working")
    items = [item for item in ui.model.status[0] if item["text"].startswith("◆")]
    assert items == [
        {
            "text": "◆ kit: working · no approvals",
            "command": "agent.show",
            "args": ["kit"],
            "title": "Scripted agent: show the conversation",
            "face": "agent-unguarded",
        }
    ]
    ui.eval(f"{S}.cancel()")
    wait_for(ui, "idle")
    # Going back to a mode that asks takes the words away.
    ui.call("agent.mode", "default")
    until(ui, lambda: cell_says(ui).startswith("Default · Large"))
    until(ui, lambda: not text(ui).split("\n", 1)[0].endswith("no approvals"))
    assert (
        value(ui, f"[s for s in {S}.buffer.layer('agent') if s.get('face') == 'agent-unguarded']")
        == []
    )


def test_the_arrows_go_through_the_earlier_prompts(ui: HeadlessUI, project: Path) -> None:
    # ALG-232: <up> on the first row of the cell goes back through the
    # prompts sent before, and <down> on its last row comes forward again.
    start(ui, project)
    ui.eval("ed.histories['agent'] = ['/compact', 'one\\ntwo', 'three']")

    def cell() -> tuple[str, int]:
        return value(ui, f"({S}.cell.text, {S}.cell.view.cursor.pos)")

    ui.type("draft")
    ui.keys("<up>")
    assert cell() == ("three", 5)
    # An entry of several lines is gone into at the end of its first line,
    # so that the next <up> goes on to the entry before it.
    ui.keys("<up>")
    assert cell() == ("one\ntwo", 3)
    ui.keys("<up>")
    assert cell() == ("/compact", 8)
    # It has candidates, as the command is offered after the slash, but the
    # arrows go on through the prompts while it is as it was brought back.
    until(ui, lambda: ui.model.popup is not None)
    ui.keys("<up>")  # there is no prompt before the first
    assert cell() == ("/compact", 8)
    ui.keys("<down>")
    assert cell() == ("one\ntwo", 7)
    # Inside an entry of several lines, the arrows move by a line.
    ui.keys("<up>")
    assert cell() == ("one\ntwo", 3)
    ui.keys("<down>")
    assert cell() == ("one\ntwo", 7)
    ui.keys("<down>")
    assert cell() == ("three", 5)
    # Past the last prompt is what was being typed, which is kept.
    ui.keys("<down>")
    assert cell() == ("draft", 5)
    ui.keys("<down>")
    assert cell() == ("draft", 5)
    ui.keys("C-j")
    ui.type("more")
    ui.keys("<up>")
    assert cell() == ("draft\nmore", 4)
    # A recalled prompt that is changed is the user's: its candidates take
    # the arrows again.
    ui.keys("<up>", "<up>", "<up>", "<up>")
    assert cell()[0] == "/compact"
    ui.type("x")
    ui.keys("C-a", "C-k")
    ui.type("/")
    until(ui, lambda: ui.model.popup is not None and len(ui.model.popup["items"]) == 2)
    ui.keys("<down>")
    assert ui.model.popup["selected"] == 0 and cell()[0] == "/"


def test_the_completer_of_the_input_cell(ui: HeadlessUI, project: Path) -> None:
    (project / "src").mkdir()
    (project / "src" / "marker.py").write_text("x = 1\n")
    start(ui, project)

    def offered() -> list[list[str]]:
        popup = ui.model.popup
        return [list(item) for item in popup["items"]] if popup else []

    # The agent's commands after a slash at the start, each with what it says of it.
    ui.type("/")
    until(ui, lambda: len(offered()) == 2)
    assert offered() == [
        ["/review", "Review the changes  (what to review)"],
        ["/compact", "Make the conversation shorter"],
    ]
    ui.type("c")
    until(ui, lambda: offered() == [["/compact", "Make the conversation shorter"]])
    ui.keys("<tab>")
    assert value(ui, f"{S}.cell.text") == "/compact "
    # A slash that is not at the start offers nothing.
    ui.type("and /")
    until(ui, lambda: offered() == [])
    # The project's files after an @, wherever it is; the rest of the prompt stays.
    ui.eval(f"{S}.cell.text = 'look at  first'")
    ui.eval(f"{S}.cell.view.selections.set([(8, 8)])")
    ui.type("@mark")
    until(ui, lambda: offered() == [["@src/marker.py", ""]])
    ui.keys("<down>")
    ui.keys("<tab>")
    assert value(ui, f"{S}.cell.text") == "look at @src/marker.py  first"
    assert value(ui, f"{S}.cell.view.cursor.pos") == len("look at @src/marker.py ")
    # <return> on a highlighted candidate takes it, and sends nothing yet.
    ui.eval(f"{S}.cell.text = 'explain @mark'")
    until(ui, lambda: offered() == [["@src/marker.py", ""]])
    ui.keys("<down>", "<return>")
    assert value(ui, f"({S}.cell.text, {S}.state)") == ("explain @src/marker.py ", "idle")
    until(ui, lambda: offered() == [])
    ui.keys("<return>")
    wait_for(ui, "idle")
    assert "explain @src/marker.py \n" in text(ui)
    # With nothing offered, the arrow keys move by a line.
    ui.eval(f"{S}.cell.text = 'one\\ntwo'")
    until(ui, lambda: offered() == [])
    ui.keys("<up>")
    assert value(ui, f"{S}.cell.view.cursor.line") == 1
    ui.keys("<down>")
    assert value(ui, f"{S}.cell.view.cursor.line") == 2


def test_a_command_and_a_reference_are_drawn_as_they_are_typed(
    ui: HeadlessUI, project: Path
) -> None:
    # What stands for something is in a face of its own while it is typed,
    # and in the message that it becomes; what names nothing is words
    # (doc/ACP.md 10.4).
    (project / "src").mkdir()
    (project / "src" / "marker.py").write_text("x = 1\n")
    start(ui, project)
    until(ui, lambda: value(ui, f"len({S}.commands)") == 2)

    def drawn(where: str) -> list[str]:
        return value(
            ui,
            f"sorted(({where}).buffer[s.start:s.end] for b in [({where}).buffer] "
            f"for layer in b.layers for s in layer if s.get('face') == 'agent-reference')",
        )

    ui.type("/review @src/mark")
    assert drawn(f"{S}.cell") == ["/review"]
    ui.type("er.py, not @nothing")
    assert drawn(f"{S}.cell") == ["/review", "@src/marker.py"]
    # A command that the agent does not offer is words.
    ui.eval(f"{S}.cell.text = '/nothing @src/marker.py'")
    assert drawn(f"{S}.cell") == ["@src/marker.py"]
    ui.eval(f"{S}.cell.text = '/review @src/marker.py, not @nothing'")
    ui.keys("<return>")
    wait_for(ui, "idle")
    assert drawn(S) == ["/review", "@src/marker.py"]
    assert drawn(f"{S}.cell") == []


def test_the_prompt_area_draws_a_reference_as_the_cell_does(ui: HeadlessUI, project: Path) -> None:
    ui.eval("ed.options.agent_input = 'prompt'")
    (project / "notes.txt").write_text("hello\n")
    start(ui, project)
    ui.keys("i")
    ui.type("read @notes.txt and @nothing")
    found = value(
        ui,
        "[(s.start, s.end) for s in _f.prompts[-1].buffer.layer('minibuffer-faces') "
        "if s.get('face') == 'agent-reference']",
    )
    assert found == [(5, 15)]
    ui.keys("C-g")


def test_the_cost_is_at_the_right_of_the_status_bar(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)

    def right() -> list[dict[str, Any]]:
        return list(ui.model.status[1])

    def words() -> list[str]:
        return [item["text"] for item in right()]

    in_conversation(ui)
    # A conversation has no line to go to, so no "Ln, Col".
    assert not any(item.startswith("Ln ") for item in words()), words()
    # The context is the cell's ring and the panel's, and not the status
    # bar's (doc/CONSISTENCY.md, Q1).
    send_from(ui, "usage free")
    wait_for(ui, "idle")
    ui.idle()
    assert not any("53k" in item or item.startswith("Cost") for item in words())
    # A cost is the agent's own figure, and its tooltip says so.
    send_from(ui, "usage")
    wait_for(ui, "idle")
    until(ui, lambda: "Cost $0.42" in words())
    cost = next(item for item in right() if item["text"] == "Cost $0.42")
    assert cost["title"] == "Cost, as the agent reports it"
    # It is said of the window that shows the conversation, and of no other.
    ui.call("files.find", str(project / "notes.txt"))
    assert not any(item.startswith("Cost") for item in words())
    assert any(item.startswith("Ln ") for item in words())


def test_the_status_bar_has_an_item_for_a_session_that_is_not_idle(
    ui: HeadlessUI, project: Path
) -> None:
    def items() -> list[str]:
        return [item["text"] for item in ui.model.status[0] if item["text"].startswith("◆")]

    start(ui, project)
    assert items() == []
    send(ui, "ask")
    wait_for(ui, "asking")
    until(ui, lambda: items() == ["◆ kit: needs you"])
    ui.keys("C-c", "C-a")
    wait_for(ui, "idle")
    until(ui, lambda: items() == [])
    send(ui, "wait")
    wait_for(ui, "working")
    until(ui, lambda: items() == ["◆ kit: working"])
    # The item is a link to the conversation, from wherever the keyboard is.
    ui.call("files.find", str(project / "notes.txt"))
    index = [item["text"] for item in ui.model.status[0]].index("◆ kit: working")
    ui.client.notify("ui.status", "left", index)
    until(ui, lambda: value(ui, f"_f.focus is {S}.cell.view") is True)
    ui.call("agent.cancel")
    wait_for(ui, "idle")
    # A session that stopped says so until its conversation is closed.
    send(ui, "die")
    wait_for(ui, "failed")
    until(ui, lambda: items() == ["◆ kit: stopped"])
    ui.call("agent.close")
    until(ui, lambda: items() == [])


def test_a_form_is_asked_field_by_field(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    sent = next(m for m in recorded(record) if m.get("method") == "initialize")
    assert sent["params"]["clientCapabilities"]["elicitation"] == {"form": {}}
    send(ui, "form")
    until(ui, lambda: "Branch name" in ui.prompt_label())
    assert (
        ui.prompt_label() == "Branch name (1 of 5, <left> and <right> go between the questions): "
    )
    # A field that must be filled in is asked again while it is empty.
    ui.keys("<return>")
    until(ui, lambda: "Branch name wants something" in ui.message)
    ui.type("alg-49")
    ui.keys("<return>")
    # A number has its default, and what is not a number is asked again.
    until(
        ui,
        lambda: (
            ui.prompt_label() == "How many (2 of 5, <left> and <right> go between the questions): "
        ),
    )
    ui.keys("C-a", "C-k")
    ui.type("many")
    ui.keys("<return>")
    until(ui, lambda: "How many wants a number" in ui.message)
    ui.keys("C-a", "C-k")
    ui.type("3")
    ui.keys("<return>")
    until(
        ui,
        lambda: (
            ui.prompt_label()
            == "Push it (3 of 5, yes or no, <left> and <right> go between the questions): "
        ),
    )
    ui.type("no")
    ui.keys("<return>")
    # A value is chosen by what it is called.
    until(
        ui,
        lambda: ui.prompt_label() == "Kind (4 of 5, <left> and <right> go between the questions): ",
    )
    ui.type("A feature")
    ui.keys("<return>")
    until(
        ui,
        lambda: (
            ui.prompt_label()
            == "Note (5 of 5, may be empty, <left> and <right> go between the questions): "
        ),
    )
    ui.keys("<return>")
    wait_for(ui, "idle")
    wanted = {
        "action": "accept",
        "content": {"name": "alg-49", "count": 3, "push": False, "kind": "feat"},
    }
    assert answers(record)[-1] == wanted
    assert f"The form gave {json.dumps(wanted, sort_keys=True)}." in text(ui)
    # A question that must be answered may be passed with <next>, and is
    # asked again when the last one is answered.
    send(ui, "form")
    until(ui, lambda: "Branch name" in ui.prompt_label())
    ui.keys("<next>")
    until(ui, lambda: "How many" in ui.prompt_label())
    ui.keys("<next>", "<next>")
    until(ui, lambda: "Kind" in ui.prompt_label())
    ui.type("A feature")
    ui.keys("<next>")
    until(ui, lambda: "Note" in ui.prompt_label())
    ui.keys("<return>")
    until(ui, lambda: ui.prompt_label().startswith("Branch name"))
    assert "Branch name wants something" in ui.message
    ui.keys("C-g")
    wait_for(ui, "idle")
    assert answers(record)[-1] == {"action": "cancel"}
    # A form that is left is answered as cancelled, and nothing is made up.
    send(ui, "form")
    until(ui, lambda: "Branch name" in ui.prompt_label())
    ui.keys("C-g")
    wait_for(ui, "idle")
    assert answers(record)[-1] == {"action": "cancel"}
    # A form goes with its turn: cancelling the turn takes the question away.
    send(ui, "form")
    until(ui, lambda: "Branch name" in ui.prompt_label())
    # A session whose agent has a form filled in is blocked, since the form
    # came (doc/SUPERVISION.md 3).
    assert value(ui, f"tuple({S}.waits()) == ('blocked', min({S}._forms.values()), True)")
    ui.eval(f"{S}.cancel()")
    until(ui, lambda: ui.prompt_label() == "")
    wait_for(ui, "idle")
    assert answers(record)[-1] == {"action": "cancel"}
    assert value(ui, f"({S}._forms, [i.name for i in ed.tasks if 'form' in i.name])") == ({}, [])
    # A mode that was not offered is refused with the error of the protocol.
    send(ui, "form url")
    wait_for(ui, "idle")
    assert answers(record)[-1]["code"] == -32602


def test_the_questions_of_a_form_are_shown_whole(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    """ALG-228: each question of a form is in the conversation, whole and
    numbered, with what the agent says of each choice, and stays there with
    its answer.  The prompt says the question whole, where the user looks
    while answering, and counts the questions."""
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "questions")
    window = (
        "Which window should the ring of the input cell show?  "
        "Window (1 of 2, may be empty, <left> and <right> go between the questions): "
    )
    until(ui, lambda: ui.prompt_label() == window)
    # The conversation is on screen, and the prompt still says the question.
    assert value(ui, f"any(v.buffer is {S}.buffer for v in _f.views_in_order())") is True
    # The prompt is drawn just above the conversation's input cell.
    assert value(ui, f"_f.prompts[-1].options().get('anchor') == {S}.cell.view.id") is True
    ui.eval(f"{S}.flush()")
    shown = text(ui)
    assert (
        "Please answer the following questions.\n\n"
        "1 of 2  Window  needs you\n"
        "Which window should the ring of the input cell show?\n"
        "  · The shortest window\n"
        "  · Closest to running out  The window that is nearest its limit\n"
        "  · Your own words\n"
        "\n"
        "2 of 2  Figures\n"
        "Which figures should its tooltip give?\n"
        "  · Percent\n"
        "  · Reset  When it resets\n"
        "  · Your own words\n"
    ) in shown
    # Each choice has what the agent says of it beside it in the prompt too.
    assert value(ui, "[(c.text, c.annotation) for c in _f.prompts[-1].candidates]") == [
        ("The shortest window", ""),
        ("Closest to running out", "The window that is nearest its limit"),
    ]
    ui.type("The shortest window")
    ui.keys("<return>")
    figures = (
        "Which figures should its tooltip give?  "
        "Figures (2 of 2, may be empty, several: <return> adds one, <return> again sends, "
        "<left> and <right> go between the questions): "
    )
    until(ui, lambda: ui.prompt_label() == figures)
    ui.eval(f"{S}.flush()")
    shown = text(ui)
    assert "1 of 2  Window\n" in shown and "2 of 2  Figures  needs you\n" in shown

    # A question of several answers offers its choices too, for the one that
    # is being typed after the last comma, but for those already given.
    def offered() -> list[list[str]]:
        return value(ui, "[[c.text, c.annotation] for c in _f.prompts[-1].candidates]")

    until(ui, lambda: offered() == [["Reset", "When it resets"], ["Percent", ""]])
    # <left> at the start of the input goes back to the question before, with
    # its answer, which can be changed; elsewhere it moves the cursor.
    # <right> at the end comes back, and what was typed here is kept.
    ui.type("Perc")
    ui.keys("<left>")
    assert value(ui, "(_f.prompts[-1].text, _f.prompts[-1].view.cursor.pos)") == ("Perc", 3)
    ui.keys("C-a", "<left>")
    until(ui, lambda: ui.prompt_label() == window)
    until(ui, lambda: value(ui, "_f.prompts[-1].text") == "The shortest window")
    ui.keys("C-a", "C-k")
    ui.type("Closest to running out")
    ui.keys("<right>")
    until(ui, lambda: ui.prompt_label() == figures)
    until(ui, lambda: value(ui, "_f.prompts[-1].text") == "Perc")
    # There is no question after the last.  <prior> and <next> (and M-<up>
    # and M-<down>) go between the questions from anywhere in the input.
    ui.keys("<prior>")
    until(ui, lambda: ui.prompt_label() == window)
    ui.keys("M-<down>")
    until(ui, lambda: ui.prompt_label() == figures)
    ui.keys("<next>")
    until(ui, lambda: "This is the last question" in ui.message)
    assert ui.prompt_label() == figures
    ui.keys("C-a", "C-k")
    until(ui, lambda: offered() == [["Reset", "When it resets"], ["Percent", ""]])
    # <return> on a highlighted choice adds it, and the prompt stays open for
    # the next, which is chosen from the choices that are left.
    ui.keys("<down>", "<return>")
    until(ui, lambda: value(ui, "_f.prompts[-1].text") == "Reset, ")
    assert ui.prompt_label() == figures
    until(ui, lambda: offered() == [["Percent", ""]])
    # What names no choice is the answer in the user's own words, and
    # <return> with no choice highlighted sends the answer.
    ui.type("the hour too")
    ui.keys("<return>")
    wait_for(ui, "idle")
    wanted = {
        "action": "accept",
        "content": {
            "question_0": "Closest to running out",
            "question_1": ["Reset"],
            "question_1_custom": "the hour too",
        },
    }
    assert answers(record)[-1] == wanted
    # The questions stay, each with what the user answered under it.
    shown = text(ui)
    assert "  · Your own words\nClosest to running out\n\n2 of 2  Figures\n" in shown
    assert "  · Your own words\nReset, the hour too\n" in shown
    assert "needs you" not in shown
    # A form that is left says so at the question that was asked.
    send(ui, "questions")
    until(ui, lambda: "Window" in ui.prompt_label())
    ui.keys("C-g")
    wait_for(ui, "idle")
    assert answers(record)[-1] == {"action": "cancel"}
    assert text(ui).count("1 of 2  Window  cancelled\n") == 1


def test_the_outline_of_a_conversation(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)

    def symbols() -> list[tuple[str, str, int | None]]:
        ui.eval(f"{S}.flush()")
        return value(
            ui,
            "from rig import outline as _outline; "
            f"[(s.name, s.kind, s.parent) for s in _outline.symbols_of({S}.buffer)]",
        )

    assert symbols() == []
    send(ui, "plan")
    wait_for(ui, "idle")
    assert symbols() == [
        ("plan", "heading", None),
        ("Read notes.txt", "tool-read", 0),
        ("Plan", "section", None),
    ]
    # A symbol is where its line is, and a turn holds its tool calls.
    found = value(ui, f"[(s.start, s.end, s.at) for s in _outline.symbols_of({S}.buffer)]")
    shown = text(ui)
    assert [shown[at:].split("\n", 1)[0] for _, _, at in found] == [
        "plan",
        "Read notes.txt",
        "▍Plan",
    ]
    assert found[0][0] <= found[1][0] and found[1][1] <= found[0][1] <= found[2][0]
    # They change when an entry is added, and the plan is still the last.
    send(ui, "output")
    wait_for(ui, "idle")
    assert symbols() == [
        ("plan", "heading", None),
        ("Read notes.txt", "tool-read", 0),
        ("output", "heading", None),
        ("Ran seq 12", "tool-execute", 2),
        ("Plan", "section", None),
    ]
    # The options sidebar is told of them as it is of any buffer's.
    in_conversation(ui)
    ui.call("view.toggle_options_sidebar")
    described = value(ui, "_outline.describe(_f)")
    assert [row[0] for row in described["symbols"]] == [name for name, _, _ in symbols()]


# -- what a prompt carries (doc/ACP.md 12.1) ---------------------------------------------------


def prompts(record: Path) -> list[Any]:
    """The content blocks of each prompt that the agent was sent, in order."""
    return [m["params"]["prompt"] for m in recorded(record) if m.get("method") == "session/prompt"]


def open_notes(ui: HeadlessUI, project: Path, selected: tuple[int, int] | None = None) -> None:
    """Visit the project's file in the window that has the keyboard, and
    select a part of it."""
    ui.call("files.find", str(project / "notes.txt"))
    if selected is not None:
        ui.eval(f"_f.window.selections.set([{selected!r}])")
    ui.idle()


def test_a_file_and_a_selection_are_attached(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    open_notes(ui, project, (0, 5))
    start(ui, project, record=record)
    ui.type("Read this ")
    # A file is attached with no token in the words: a preview shows it (doc/ACP.md 31.6).
    ui.call("agent.add_file", "notes.txt")
    assert value(ui, f"{S}.cell.text") == "Read this "
    assert value(ui, f"[str(p) for p in {S}.attachments]") == [str(project / "notes.txt")]
    ui.call("agent.add_selection")
    assert value(ui, f"{S}.cell.text") == "Read this @notes.txt:1 "
    assert value(ui, f"_f.focus is {S}.cell.view") is True
    ui.type("please")
    ui.keys("<return>")
    wait_for(ui, "idle")
    address = (project / "notes.txt").as_uri()
    assert prompts(record) == [
        [
            # What was attached comes first.
            {"type": "resource_link", "uri": address, "name": "notes.txt"},
            {"type": "text", "text": "Read this "},
            # The scripted agent takes whole resources.
            {"type": "resource", "resource": {"uri": f"{address}#L1-L1", "text": "hello"}},
            {"type": "text", "text": " please"},
        ]
    ]
    # The conversation shows what was typed and what was attached, and neither
    # the selection nor the file is kept any longer.
    assert "\nRead this @notes.txt:1 please\n\nAttached: notes.txt\n" in text(ui)
    assert value(ui, f"{S}.attached") == {}
    assert value(ui, f"{S}.attachments") == []
    # A file that is not there is not attached, and neither is no selection.
    ui.eval("_f.windows()[0].selections.set([(2, 2)])")
    ui.call("agent.add_file", "missing.txt")
    assert "There is no file" in ui.message
    ui.call("agent.add_selection")
    assert "Nothing is selected in notes.txt" in ui.message


def test_the_option_attaches_the_file_and_the_selection(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    open_notes(ui, project, (0, 5))
    # An agent that sends only what the protocol requires takes no resources.
    start(ui, project, "bare", record=record)
    send(ui, "one")
    wait_for(ui, "idle")
    ui.eval("ed.options.agent_context = 'file'")
    send(ui, "two")
    wait_for(ui, "idle")
    ui.eval("ed.options.agent_context = 'selection'")
    send(ui, "three")
    wait_for(ui, "idle")
    link = {"type": "resource_link", "uri": (project / "notes.txt").as_uri(), "name": "notes.txt"}
    fenced = {"type": "text", "text": "\nnotes.txt, line 1:\n```\nhello\n```\n"}
    assert prompts(record) == [
        [{"type": "text", "text": "one"}],  # nothing is attached unasked by default (A11)
        [{"type": "text", "text": "two"}, link],
        [{"type": "text", "text": "three"}, link, fenced],
    ]
    shown = text(ui)
    assert "\none\n\n" in shown
    assert "\ntwo\n\nAttached: notes.txt\n" in shown
    assert "\nthree\n\nAttached: notes.txt, line 1 of notes.txt\n" in shown


def test_a_file_is_attached_where_there_is_no_input_cell(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    ui.eval("ed.options.agent_input = 'prompt'")
    start(ui, project, record=record)
    # The file is kept for the next prompt, which the prompt area asks for.
    ui.call("agent.add_file", "notes.txt")
    assert ui.message == "Attached notes.txt: agent.prompt asks for the prompt"
    assert value(ui, f"{S}.draft") == ""
    ui.keys("i")
    ui.type("is short")
    ui.keys("<return>")
    wait_for(ui, "idle")
    assert [block["type"] for block in prompts(record)[0]] == ["resource_link", "text"]
    assert value(ui, f"{S}.attachments") == []


# -- attaching files and pictures, and pasting them (doc/ACP.md 31) ------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16


def picture_block(path: Path) -> dict[str, Any]:
    import base64

    data = base64.b64encode(PNG).decode("ascii")
    return {"type": "image", "data": data, "mimeType": "image/png", "uri": path.as_uri()}


def above(ui: HeadlessUI) -> list[dict[str, Any]]:
    """The previews over the input cell, as the frontend is told them."""
    ui.idle()
    view = ui.view_showing("*agent: kit*")
    assert view is not None
    return view.lines[-1][1][-1][1].get("above", [])  # the object of the cell's line


def miniatures(ui: HeadlessUI) -> list[dict[str, Any]]:
    """The pictures in miniature in the conversation, as the frontend is told them."""
    ui.idle()
    view = ui.view_showing("*agent: kit*")
    assert view is not None
    return [
        run[1]
        for line in view.lines
        for run in line[1]
        if len(run) == 2 and isinstance(run[1], dict) and run[1].get("miniature")
    ]


def test_the_button_attaches_the_files_chosen_in_the_dialog(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    picture = tmp_path / "shot.png"
    picture.write_bytes(PNG)
    start(ui, project, record=record)
    asked: list[Any] = []

    def choose(options: Any) -> Any:
        asked.append(options)
        return [str(project / "notes.txt"), str(picture)]

    ui.client.request_handlers["ui.choose_files"] = choose
    ui.eval("_f.capabilities.append('choose_files')")
    ui.call("agent.attach")
    assert asked == [{"title": "Attach files for Scripted agent"}]
    # Nothing is put in the words: a preview over the cell shows each (doc/ACP.md 31.6).
    assert value(ui, f"{S}.cell.text") == ""
    assert [item["name"] for item in above(ui)] == ["notes.txt", "shot.png"]
    assert ui.message == f"Attached notes.txt, {picture}"
    send(ui, "please")
    wait_for(ui, "idle")
    # The scripted agent takes pictures, so the picture is sent with its bytes.
    assert prompts(record) == [
        [
            {"type": "resource_link", "uri": (project / "notes.txt").as_uri(), "name": "notes.txt"},
            picture_block(picture),
            {"type": "text", "text": "please"},
        ]
    ]
    # Once sent, nothing is attached, and the conversation says what was:
    # the picture in miniature, and the rest by name (doc/ACP.md AT16).
    assert above(ui) == []
    assert "\nplease\n\nAttached: notes.txt\n[shot.png]\n" in text(ui)
    (drawn,) = miniatures(ui)
    assert drawn["alt"] == "shot.png" and drawn["miniature"] is True
    # Shown from a copy: the file may change or go.
    assert value(ui, f"ed.resources.describe({drawn['image']})[1]['path']") != str(picture)

    # To choose nothing attaches nothing.
    def choose_nothing(options: Any) -> Any:
        return None

    ui.client.request_handlers["ui.choose_files"] = choose_nothing
    ui.call("agent.attach")
    assert value(ui, f"{S}.attachments") == []


def test_without_a_dialog_the_button_asks_in_the_prompt_area(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    start(ui, project)
    # A click on the button runs the command (`engine.call`), which asks.
    ui.client.eval("ed.loop.create_task(ed.call('agent.attach'))")
    until(ui, lambda: (ui.prompt or "").startswith("Attach file: "))
    ui.keys("C-a", "C-k")
    ui.type("notes.txt")
    ui.keys("<return>")
    until(ui, lambda: value(ui, f"[p.name for p in {S}.attachments]") == ["notes.txt"])
    assert value(ui, f"{S}.cell.text") == ""


def test_c_y_in_the_cell_pastes_files_then_a_picture_then_text(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    ui.clipboard_files = [str(project / "notes.txt"), str(tmp_path / "missing.txt")]
    ui.clipboard_image = PNG  # a file manager puts a file's icon there too
    ui.clipboard = "notes.txt"
    ui.keys("C-y")
    # A file that is not there is passed over, and nothing is put in the words.
    assert value(ui, f"[p.name for p in {S}.attachments]") == ["notes.txt"]
    assert value(ui, f"{S}.cell.text") == ""
    ui.clipboard_files = []
    ui.keys("C-y")
    assert value(ui, f"[p.name for p in {S}.attachments]") == ["notes.txt", "pasted-1.png"]
    pasted = Path(value(ui, f"str({S}.attachments[1])"))
    assert pasted.read_bytes() == PNG
    assert [item["title"] for item in above(ui)] == ["notes.txt", "pasted-1.png"]
    ui.clipboard_image = None
    ui.clipboard = "what are these"
    ui.keys("C-y")
    assert value(ui, f"{S}.cell.text") == "what are these"
    ui.keys("<return>")
    wait_for(ui, "idle")
    # A pasted picture is called by its name, not by its path.
    assert prompts(record) == [
        [
            {"type": "resource_link", "uri": (project / "notes.txt").as_uri(), "name": "notes.txt"},
            picture_block(pasted),
            {"type": "text", "text": "what are these"},
        ]
    ]
    assert "\nwhat are these\n\nAttached: notes.txt\n[pasted-1.png]\n" in text(ui)
    (drawn,) = miniatures(ui)
    assert drawn["alt"] == "pasted-1.png"
    # A click on it, or RET, shows it enlarged (doc/ACP.md I6).
    ui.eval("_f.capabilities.append('show_media')")
    at = text(ui).index("[pasted-1.png]")
    assert value(ui, f"_agent._follow({S}, {at})") is True
    ui.idle()
    assert ui.model.media_shown == [(drawn["image"], "pasted-1.png")]
    # A picture alone may be sent, with no words.
    ui.clipboard_image = PNG
    ui.keys("C-y", "<return>")
    wait_for(ui, "idle")
    second = Path(value(ui, "str(_agent.sessions()[-1]._pasted[-1])"))
    assert second.name == "pasted-2.png"
    assert prompts(record)[-1] == [picture_block(second)]
    # The pictures that were pasted go with the session.
    ui.eval(f"_s = {S}")
    ui.call("agent.close")
    until(ui, lambda: value(ui, "_s._closing.done()"))
    assert not pasted.exists()


def test_m_y_in_the_cell_yanks_what_is_chosen_from_the_ring(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    for text in ("older", "newer"):
        ui.eval(f"ed.kill_ring.push([{text!r}], ed.frames[{ui.frame_id}])")
    ui.keys("M-y")
    until(ui, lambda: value(ui, "ed.buffers.get('*kill ring*') is not None"))
    # The preview does not take the mode of the cell, which is for typing in.
    assert value(ui, "ed.buffers.get('*kill ring*').mode") is None
    ui.keys("<down>", "<return>")
    until(ui, lambda: value(ui, f"{S}.cell.text") == "older")
    assert value(ui, f"ed.frame.focus is {S}.cell.view") is True


def test_previews_over_the_cell_show_what_is_attached_and_an_x_removes_each(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    assert above(ui) == []
    ui.call("agent.add_file", "notes.txt")
    ui.clipboard_image = PNG
    ui.keys("C-y")
    ui.type("compare these")
    shown = above(ui)
    # A picture's preview is the picture, as a resource that the frame was sent.
    picture = shown[1].pop("image")
    assert isinstance(picture, int) and picture in ui.model.resources
    # A click on it shows it enlarged (doc/ACP.md 10.10, I6).
    assert shown[1].pop("show") == ["media.enlarge", str(picture), "pasted-1.png"]
    pasted = value(ui, f"str({S}.attachments[1])")
    assert shown == [
        {
            "name": "notes.txt",
            "title": "notes.txt",
            "command": ["agent.detach", str(project / "notes.txt")],
        },
        {"name": "pasted-1.png", "title": "pasted-1.png", "command": ["agent.detach", pasted]},
    ]
    # The x of a preview takes the file out, and the preview goes.
    ui.call("agent.detach", str(project / "notes.txt"))
    assert [item["name"] for item in above(ui)] == ["pasted-1.png"]
    assert value(ui, f"{S}.cell.text") == "compare these"
    # A file that the words name has a preview too, whose x takes the token out.
    ui.type(" with @notes.txt")
    assert [item["command"] for item in above(ui)] == [
        ["agent.detach", pasted],
        ["agent.detach", "@notes.txt"],
    ]
    ui.call("agent.detach", "@notes.txt")
    assert value(ui, f"{S}.cell.text") == "compare these with "
    ui.call("agent.detach", pasted)
    assert above(ui) == []


def test_a_picture_in_a_conversation_is_shown_enlarged_where_the_frontend_can(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    # (doc/ACP.md 10.10, I6.)
    start(ui, project)
    picture = tmp_path / "plot.png"
    picture.write_bytes(PNG)
    ui.eval("from rig.agent import acp as _acp")
    read = f"_acp.ToolCall('t1', 'Read plot.png', kind='read', status='completed', locations=(_acp.Location({str(picture)!r}),))"
    ui.eval(f"{S}.transcript.apply({read}); {S}.flush()")
    at = text(ui).index("[plot.png]")
    number = value(ui, f"next(e for e in {S}.transcript.entries if e.shown).shown[0].resource")
    # A frontend that cannot show it is not asked to: RET on the row opens
    # the file that the tool read, as it did before.
    assert value(ui, f"_agent._follow({S}, {at})") is False
    ui.call("media.enlarge", str(number), "plot.png")
    assert ui.message == "This frontend cannot show pictures"
    assert ui.model.media_shown == []
    # One that can is told which, with its name, and has been sent the
    # resource.  A click after the picture, on its row, is on it too.
    ui.eval("_f.capabilities.append('show_media')")
    assert value(ui, f"_agent._follow({S}, {at + len('[plot.png]')})") is True
    ui.idle()
    assert ui.model.media_shown == [(number, "plot.png")] and number in ui.model.resources
    # A resource that is not a picture or a PDF is refused.
    ui.call("media.enlarge", "99999")
    assert ui.message == "There is no picture or PDF to show"
    ui.call("media.enlarge", "x")
    assert ui.message == "There is no picture 'x'"
    assert ui.model.media_shown == [(number, "plot.png")]


def test_a_prompt_taken_back_brings_its_attachments(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    start(ui, project)
    send(ui, "wait")
    until(ui, lambda: "sleep 600  running" in text(ui))
    ui.call("agent.add_file", "notes.txt")
    send(ui, "second")
    assert value(ui, f"{S}.attachments") == []
    ui.call("agent.unqueue")
    assert value(ui, f"{S}.cell.text") == "second"
    assert [item["name"] for item in above(ui)] == ["notes.txt"]


def test_the_button_of_a_queued_prompt_takes_that_prompt_out_of_the_queue(
    ui: HeadlessUI, project: Path
) -> None:
    # (doc/ACP.md 9.3, ALG-219.)
    start(ui, project)
    send(ui, "wait")
    until(ui, lambda: "sleep 600  running" in text(ui))
    send(ui, "second")
    send(ui, "third")
    send(ui, "fourth")
    ui.eval(f"{S}.flush()")
    ui.idle()
    view = ui.view_showing("*agent: kit*")
    assert view is not None
    buttons = [line[0]["button"] for line in view.lines if line[0].get("button")]
    assert [b["icon"] for b in buttons] == ["stop"] * 3
    commands = [b["command"] for b in buttons]
    assert [c[:2] for c in commands] == [["agent.unqueue", "kit"]] * 3
    # A click takes out the prompt that it is on, which need not be the last.
    ui.call(*commands[0])
    assert value(ui, f"{S}.cell.text") == "second"
    assert value(ui, f"[p.text for p in {S}.queued]") == ["third", "fourth"]
    ui.eval(f"{S}.flush()")
    ui.idle()
    assert "\nsecond\n" not in text(ui)
    view = ui.view_showing("*agent: kit*")
    assert view is not None
    assert [line[0]["button"]["command"] for line in view.lines if line[0].get("button")] == (
        commands[1:]
    )
    # A button that is clicked after its prompt has gone says so.
    ui.call(*commands[0])
    assert ui.message == "That prompt is no longer queued: it has been sent"
    assert value(ui, f"[p.text for p in {S}.queued]") == ["third", "fourth"]
    # The key takes the prompt that the cursor is on in the conversation.
    go_to(ui, "third")
    ui.call("agent.unqueue")
    assert value(ui, f"[p.text for p in {S}.queued]") == ["fourth"]
    assert value(ui, f"{S}.cell.text") == "third\nsecond"
    # And the last, where the cursor is on none.
    ui.call("agent.unqueue")
    assert value(ui, f"{S}.queued") == [] and value(ui, f"{S}.queued_keys") == []
    assert value(ui, f"{S}.cell.text") == "fourth\nthird\nsecond"


# -- unsaved buffers, and the files that an agent changes (doc/ACP.md 12.2 and 12.3) -----------

NOTES = "ed.buffers.find_file(_notes)"
QUESTION = "changes that Scripted agent will not see: s save all, i ignore, q cancel "


def type_in_notes(ui: HeadlessUI, project: Path) -> None:
    """Visit the project's file and leave a change in its buffer unsaved."""
    open_notes(ui, project)
    ui.eval(f"_notes = {str(project / 'notes.txt')!r}; {NOTES}.insert(0, 'new ')")
    ui.idle()


def answer(ui: HeadlessUI, key: str) -> None:
    ui.type(key)
    ui.idle()
    if ui.prompt is not None:  # a question of one letter needs no Return
        ui.keys("<return>")


def test_unsaved_buffers_are_asked_about(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    type_in_notes(ui, project)
    start(ui, project, record=record)
    send(ui, "one")
    assert ui.prompt_label() == f"1 buffer has {QUESTION}"
    # `q`, and anything that is not an answer, sends nothing: the prompt stays in the cell.
    answer(ui, "q")
    assert "The prompt was not sent" in ui.message
    assert value(ui, f"({S}.cell.text, {S}.state)") == ("one", "idle")
    assert prompts(record) == []
    # `i` sends the prompt, and the buffer is as it was.
    ui.keys("<return>")
    answer(ui, "i")
    wait_for(ui, "idle")
    assert prompts(record) == [[{"type": "text", "text": "one"}]]
    assert value(ui, f"{NOTES}.modified") is True
    assert (project / "notes.txt").read_text() == "hello\n"
    # `s` saves, and then sends.
    send(ui, "two")
    answer(ui, "s")
    wait_for(ui, "idle")
    assert (project / "notes.txt").read_text() == "new hello\n"
    assert value(ui, f"{NOTES}.modified") is False
    # With nothing unsaved, nothing is asked.
    send(ui, "three")
    wait_for(ui, "idle")
    assert [blocks[0]["text"] for blocks in prompts(record)] == ["one", "two", "three"]


def test_unsaved_buffers_are_saved_or_ignored_as_the_option_says(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    type_in_notes(ui, project)
    ui.eval("ed.options.agent_unsaved = 'ignore'")
    start(ui, project, record=record)
    send(ui, "one")
    wait_for(ui, "idle")
    assert (project / "notes.txt").read_text() == "hello\n"
    # The project's settings file says more than the user's option does.
    (project / ".rig").mkdir()
    (project / ".rig" / "settings.toml").write_text('[options]\nagent_unsaved = "save"\n')
    send(ui, "two")
    wait_for(ui, "idle")
    assert (project / "notes.txt").read_text() == "new hello\n"
    assert value(ui, f"{NOTES}.modified") is False
    assert len(prompts(record)) == 2
    # A file that another program wrote since is not written over, and nothing is sent.
    ui.eval(f"{NOTES}.insert(0, 'newer ')")
    (project / "notes.txt").write_text("written by another program, and longer\n")
    send(ui, "three")
    assert "notes.txt changed on disk and was not saved. The prompt was not sent" in ui.message
    assert value(ui, f"({S}.cell.text, {S}.state)") == ("three", "idle")
    assert len(prompts(record)) == 2


def test_a_file_that_is_written_while_a_save_waits_is_not_written_over(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    type_in_notes(ui, project)
    ui.eval("ed.options.agent_unsaved = 'save'")
    # What runs before a save may wait, and another program writes the file meanwhile.
    ui.eval(
        "from rig.text.buffer import about_to_save as _ats; from pathlib import Path as _P\n"
        "def _late(buffer):\n"
        "    _P(_notes).write_text('written while the save waited\\n')\n"
        "_ats.add(_late)"
    )
    start(ui, project, record=record)
    send(ui, "one")
    assert "notes.txt changed on disk and was not saved. The prompt was not sent" in ui.message
    assert (project / "notes.txt").read_text() == "written while the save waited\n"
    assert value(ui, f"({S}.cell.text, {NOTES}.modified)") == ("one", True)
    assert prompts(record) == []
    ui.eval("_ats.remove(_late)")


def test_a_prompt_of_the_prompt_area_is_kept_when_it_is_not_sent(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    type_in_notes(ui, project)
    ui.eval("ed.options.agent_input = 'prompt'")
    start(ui, project, record=record)
    ui.keys("i")
    ui.type("a long prompt")
    ui.keys("<return>")
    assert ui.prompt_label() == f"1 buffer has {QUESTION}"
    answer(ui, "q")
    assert value(ui, f"{S}.draft") == "a long prompt" and prompts(record) == []
    # The prompt area starts with it the next time, and it is kept no longer once it is sent.
    in_conversation(ui)
    ui.keys("i")
    assert value(ui, "_f.prompts[-1].text") == "a long prompt"
    ui.keys("<return>")
    answer(ui, "i")
    wait_for(ui, "idle")
    assert value(ui, f"{S}.draft") == "" and len(prompts(record)) == 1


def no_poll(ui: HeadlessUI) -> None:
    """Have the disk looked at only when something asks, and not every two
    seconds, so that a test sees who asked."""
    ui.eval("ed.options.auto_revert_interval = 600\ned.disk._timer.cancel()\ned.disk._arm()")


def test_a_buffer_comes_up_to_date_when_the_agent_has_written_its_file(
    ui: HeadlessUI, project: Path
) -> None:
    open_notes(ui, project)
    ui.eval(f"_notes = {str(project / 'notes.txt')!r}")
    no_poll(ui)
    start(ui, project)
    send(ui, "edit notes.txt")
    # The tool call has ended and the turn has not: the buffer is read again now.
    until(ui, lambda: value(ui, f"{NOTES}.text") == acpkit.NEW_TEXT)
    assert value(ui, f"({S}.state, {NOTES}.modified)") == ("working", False)
    ui.eval(f"{S}.flush()")
    assert "\nEdited notes.txt  +2\n" in text(ui)
    assert "differs from your unsaved text" not in text(ui)
    # The agent's edit is one step to undo (doc/ACP.md 21, item 3).
    ui.eval("_f.focus_view(_f.windows()[0])")
    ui.call("undo")
    assert value(ui, f"({NOTES}.text, {NOTES}.modified)") == ("hello\n", True)
    ui.call("agent.cancel")
    wait_for(ui, "idle")


def test_the_disk_is_looked_at_when_a_turn_ends(ui: HeadlessUI, project: Path) -> None:
    open_notes(ui, project)
    ui.eval(f"_notes = {str(project / 'notes.txt')!r}")
    no_poll(ui)
    start(ui, project)
    # The agent says nothing of the file: it was written by something that it ran.
    (project / "notes.txt").write_text("written during the turn\n")
    send(ui, "say done")
    until(ui, lambda: value(ui, f"{NOTES}.text") == "written during the turn\n")


def test_an_edit_that_collides_with_unsaved_text(ui: HeadlessUI, project: Path) -> None:
    type_in_notes(ui, project)
    no_poll(ui)
    ui.eval("ed.options.agent_unsaved = 'ignore'")
    start(ui, project)
    send(ui, "edit notes.txt")
    until(ui, lambda: "It is written." in text(ui))
    # The buffer is left alone, and the conversation says so under the tool call.
    assert value(ui, f"({NOTES}.text, {NOTES}.modified)") == ("new hello\n", True)
    assert (
        "Edited notes.txt  +2\n    notes.txt\n    differs from your unsaved text: notes.txt\n"
    ) in text(ui)
    # The line is a link to a comparison: the file on disk at the left of the buffer.
    click(ui, "differs from your unsaved text")
    assert value(ui, "_f.diff is not None and not _f.diff.ended") is True
    assert value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)") == (
        acpkit.NEW_TEXT,
        "new hello\n",
    )
    assert value(ui, f"_f.diff.new_buffer is {NOTES}") is True
    # The conversation is still on screen beside it.
    assert value(ui, f"any(w.buffer is {S}.buffer for w in _f.windows())") is True
    ui.call("diff.close")
    # <return> on the line does the same.
    go_to(ui, "differs from your unsaved text")
    ui.keys("<return>")
    assert value(ui, f"_f.diff is not None and _f.diff.new_buffer is {NOTES}") is True
    ui.call("diff.close")
    ui.call("agent.cancel")
    wait_for(ui, "idle")


def test_following_the_agent(ui: HeadlessUI, project: Path) -> None:
    (project / "other.txt").write_text("one\ntwo\nthree\n")
    ui.call("files.find", str(project / "other.txt"))
    start(ui, project)
    # The option is off unless it is set: the window keeps what it shows.
    send(ui, "tool")
    wait_for(ui, "idle")
    assert value(ui, "_f.windows()[0].buffer.name") == "other.txt"
    ui.eval("ed.options.agent_follow = True")
    # The file holds what the agent will write, so that the cursor is not
    # moved by the lines that change when the buffer is read again.
    (project / "notes.txt").write_text(acpkit.NEW_TEXT)
    send(ui, "edit notes.txt")
    until(ui, lambda: value(ui, "_f.windows()[0].buffer.name") == "notes.txt")
    # The cursor is at the tool call's line, and the keyboard stays in the cell.
    assert value(ui, "_f.windows()[0].buffer.line_of(_f.windows()[0].cursor.pos)") == 2
    assert value(ui, f"_f.focus is {S}.cell.view") is True
    ui.call("agent.cancel")
    wait_for(ui, "idle")


# -- a prompt that clears the context (doc/ACP.md 9.3) --------------------------------------------


def test_a_prompt_that_clears_the_context_clears_the_conversation(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project, clears=["clear"])
    send(ui, "say one two")
    wait_for(ui, "idle")
    send(ui, "plan")
    wait_for(ui, "idle")
    assert "one two" in text(ui)
    header = text(ui).split("\n\n", 1)[0]
    send(ui, "/clear")
    wait_for(ui, "idle")
    ui.eval(f"{S}.flush()")
    # The agent remembers none of it, so none of it is shown: the header
    # stays, and the prompt that cleared it is what follows.
    assert text(ui) == f"{header}\n\n/clear\n\n"
    assert value(ui, f"[e.kind for e in {S}.transcript.entries]") == ["header", "user"]
    assert value(ui, f"{S}.transcript.plan") == ()
    # The outline has the one turn that is left.
    assert value(ui, f"[s.name for s in {S}.symbols()]") == ["/clear"]
    # A turn after it is shown as ever.
    send(ui, "say three")
    wait_for(ui, "idle")
    assert "three" in text(ui) and "one two" not in text(ui)


def test_only_the_command_alone_clears_the_conversation(ui: HeadlessUI, project: Path) -> None:
    start(ui, project, clears=["clear"])
    send(ui, "say one two")
    wait_for(ui, "idle")
    # With words after it, or as a word in a prompt, it is a prompt like another.
    for prompt in ("/clear now", "say /clear"):
        send(ui, prompt)
        wait_for(ui, "idle")
        assert "one two" in text(ui)


def test_an_agent_whose_profile_names_no_such_command_keeps_the_conversation(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    send(ui, "say one two")
    wait_for(ui, "idle")
    send(ui, "/clear")
    wait_for(ui, "idle")
    assert "one two" in text(ui)


# -- a prompt while a turn runs (doc/ACP.md 9.3) -----------------------------------------------


def test_a_prompt_that_is_sent_while_a_turn_runs_is_queued(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)  # the `busy` of a profile is `queue` unless it says
    send(ui, "wait")
    until(ui, lambda: "sleep 600  running" in text(ui))
    send(ui, "say later")
    assert "Queued until Scripted agent has finished" in ui.message
    ui.eval(f"{S}.flush()")
    # It is shown as queued, above the input cell, and the agent has not been sent it.
    assert text(ui).endswith("sleep 600  running\n\nsay later\n\n")
    assert value(ui, f"({S}.cell.text, {S}.state)") == ("", "working")
    assert len(prompts(record)) == 1
    send(ui, "a third")
    ui.eval(f"{S}.flush()")
    assert text(ui).endswith("\nsay later\n\na third\n\n")
    # C-c C-u takes the last one back into the cell, in front of what is typed there.
    ui.type("typed since")
    ui.keys("C-c", "C-u")
    assert value(ui, f"{S}.cell.text") == "a third\ntyped since"
    ui.keys("C-c", "C-u")
    assert value(ui, f"{S}.cell.text") == "say later\na third\ntyped since"
    ui.eval(f"{S}.flush()")
    assert "queued" not in text(ui)
    ui.keys("C-c", "C-u")
    assert "No prompt is queued for Scripted agent" in ui.message
    # A prompt that is still queued when the turn ends is sent then.
    ui.eval(f"{S}.cell.text = ''")
    send(ui, "say later")
    ui.keys("C-c", "C-c")
    until(ui, lambda: len(prompts(record)) == 2)
    wait_for(ui, "idle")
    assert text(ui).split("\n\n", 1)[1] == (
        "wait\n"
        "\nWorking on it.\n"
        "\nRun sleep 600  cancelled\n"
        "\nstopped: cancelled\n"
        "\nsay later\n"
        "\nlater \n"
        "\n"
    )
    assert value(ui, f"{S}.queued") == []


def test_what_a_turn_still_says_goes_above_a_queued_prompt(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "stream 0.5")
    wait_for(ui, "working")
    send(ui, "after")
    wait_for(ui, "idle")
    shown = text(ui)
    assert "queued" not in shown
    assert shown.index("The end.") < shown.index("after\n") < shown.index("You said: after")


def test_a_prompt_is_sent_at_once_to_an_agent_that_takes_one(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record, busy="send")
    send(ui, "wait")
    until(ui, lambda: "sleep 600  running" in text(ui))
    send(ui, "hello")
    # The agent has the second prompt while the first turn runs.
    until(ui, lambda: len(prompts(record)) == 2)
    ui.eval(f"{S}.flush()")
    assert state(ui) == "working" and "queued" not in text(ui)
    assert text(ui).endswith("\nhello\n\n")
    # The session works until the last of the two has been answered.
    ui.keys("C-c", "C-c")
    wait_for(ui, "idle")
    assert "\nstopped: cancelled\n" in text(ui)
    assert "\nhello\n\nYou said: hello\n" in text(ui)


def steered(ui: HeadlessUI) -> list[tuple[str, bool]]:
    """The user's messages, each with whether it steered a turn."""
    return value(ui, f"[(e.text, e.steered) for e in {S}.transcript.entries if e.kind == 'user']")


def steers(record: Path) -> list[Any]:
    """The parameters of each `_session/steering` that the agent was sent."""
    return [m["params"] for m in recorded(record) if m.get("method") == "_session/steering"]


def test_a_prompt_that_is_sent_while_a_turn_runs_steers_it(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, "steers", record=record, busy="steer")
    send(ui, "steer")
    until(ui, lambda: "Working on it." in text(ui))
    send(ui, "use the other file")
    until(ui, lambda: "Steered: use the other file" in text(ui))
    # The turn took it in: no turn was started for it, and nothing is queued.
    assert len(prompts(record)) == 1 and value(ui, f"{S}.queued") == []
    assert state(ui) == "working" and "Queued" not in ui.message
    (params,) = steers(record)
    assert params["prompt"] == [{"type": "text", "text": "use the other file"}]
    assert params["_meta"] == {"steering": {"idleBehavior": "promptRequired"}}
    # It is shown in its place among what the turn says, marked as having steered it.
    assert text(ui).split("\n\n", 1)[1] == (
        "steer\n\nWorking on it.\n\nuse the other file\n\nSteered: use the other file\n\n"
    )
    assert steered(ui) == [("steer", False), ("use the other file", True)]
    # The turn goes on, and ends as its own prompt's turn.
    send(ui, "end")
    wait_for(ui, "idle")
    assert len(prompts(record)) == 1 and len(steers(record)) == 2


def test_a_prompt_that_the_turn_did_not_take_in_starts_the_next_turn(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, "steers", record=record, busy="steer")
    # This turn reads nothing until it ends, so the agent gives the prompt
    # back, and Rig sends it as the next turn's, which has its own snapshot.
    send(ui, "stream 0.5")
    wait_for(ui, "working")
    send(ui, "after")
    until(ui, lambda: len(prompts(record)) == 2)
    wait_for(ui, "idle")
    assert len(steers(record)) == 1
    shown = text(ui)
    assert shown.index("The end.") < shown.index("after\n") < shown.index("You said: after")
    assert steered(ui) == [("stream 0.5", False), ("after", False)]
    assert value(ui, f"{S}.turn") == 2


def test_a_prompt_can_wait_for_the_turn_instead_of_steering_it(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, "steers", record=record, busy="steer")
    send(ui, "steer")
    until(ui, lambda: "Working on it." in text(ui))
    # M-<return> queues it, whatever the profile says.
    ui.type("say later")
    ui.keys("M-<return>")
    assert "Queued until Scripted agent has finished" in ui.message
    assert value(ui, f"len({S}.queued)") == 1 and steers(record) == []
    # A prompt that the agent refuses to take in waits for the turn too.
    send(ui, "fail")
    until(ui, lambda: value(ui, f"len({S}.queued)") == 2)
    ui.eval(f"{S}.flush()")
    assert "did not take the prompt into the turn: The turn cannot take it" in text(ui)
    # In the order in which they were submitted.
    assert value(ui, f"[p.text for p in {S}.queued]") == ["say later", "fail"]
    # Both are sent when the turn ends, each as a turn of its own.
    send(ui, "end")
    until(ui, lambda: len(prompts(record)) == 3)
    wait_for(ui, "idle")
    assert steered(ui)[-2:] == [("say later", False), ("fail", False)]


def test_a_prompt_is_queued_for_an_agent_that_cannot_be_steered(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record, busy="steer")  # `plain` offers no steering
    send(ui, "wait")
    until(ui, lambda: "sleep 600  running" in text(ui))
    send(ui, "say later")
    assert "Queued until Scripted agent has finished" in ui.message
    assert steers(record) == []


# -- continuing a session (doc/ACP.md 14) ------------------------------------------------------


def local(stamp: str) -> str:
    """When an agent says that a session was last used, as it is offered."""
    return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")


def methods_sent(record: Path) -> list[str]:
    """The requests of the protocol about sessions that the agent was sent."""
    found = [str(m.get("method")) for m in recorded(record)]
    return [name for name in found if name.startswith("session/") and name != "session/close"]


LOADED = "\nWhat is {0} about?\n\nEdited notes.txt, ran a command  cancelled\n\nIt is about: {1}.\n"


def test_resuming_lists_the_sessions_and_loads_the_one_that_is_chosen(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    define(ui, record=record)
    trust(ui, project)
    ui.eval("ed.options.agent_follow = True")
    ui.call("agent.resume", "kit")
    until(ui, lambda: ui.prompt_label() == "Continue Scripted agent: ")
    # The sessions of this project, newest first, each with its title and its date.
    assert value(ui, "[(c.text, c.annotation) for c in _f.prompts[-1].candidates]") == [
        ("Fix the tests", local("2026-12-03T09:30:00Z")),
        ("The first talk", local("2026-12-01T10:00:00Z")),
    ]
    assert state(ui) == "starting"
    ui.type("first")
    ui.keys("<return>")
    wait_for(ui, "idle")
    # Both pages of the list were asked for, with the project's root, and no new session.
    assert methods_sent(record) == ["session/list", "session/list", "session/load"]
    asked_for = [m["params"] for m in recorded(record) if m.get("method") == "session/list"]
    assert asked_for == [{"cwd": str(project)}, {"cwd": str(project), "cursor": "page-2"}]
    load = next(m for m in recorded(record) if m.get("method") == "session/load")
    assert (load["params"]["sessionId"], load["params"]["cwd"]) == ("session-1", str(project))
    assert [server["name"] for server in load["params"]["mcpServers"]] == ["rig"]
    # The agent sent the conversation again, and the buffer is filled from that.
    # A tool call that the earlier process left running is not running now.
    assert value(ui, f"{S}.session_id") == "session-1"
    head, rest = text(ui).split("\n", 1)
    assert head.startswith("Scripted agent · The first talk · ")
    # The agent says nothing of a sign-in, and the cell says the plan: the header is one line.
    assert rest == LOADED.format("session-1", "The first talk") + "\n"
    # What was sent again happened before: nothing follows it.
    assert value(ui, "_f.windows()[0].buffer.file") is None
    # The session goes on from there.
    send(ui, "say on")
    wait_for(ui, "idle")
    assert text(ui).endswith("\nsay on\n\non \n\n")
    sent = next(m for m in recorded(record) if m.get("method") == "session/prompt")
    assert sent["params"]["sessionId"] == "session-1"


def test_resuming_with_no_session_chosen_leaves_nothing(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    define(ui, record=record)
    trust(ui, project)
    ui.call("agent.resume", "kit")
    until(ui, lambda: ui.prompt_label() == "Continue Scripted agent: ")
    pid = value(ui, f"{S}.pid")
    ui.keys("C-g")
    until(ui, lambda: value(ui, "_agent.sessions()") == [])
    assert "No session was continued" in ui.message
    assert value(ui, "ed.buffers.get('*agent: kit*')") is None
    gone(pid)
    assert methods_sent(record) == ["session/list", "session/list"]
    # An agent that keeps no list has nothing to continue either.
    define(ui, "forgets", "other")
    trust(ui, project, "other")
    ui.call("agent.resume", "other")
    until(ui, lambda: "Scripted agent does not list its earlier sessions" in ui.message)
    until(ui, lambda: value(ui, "_agent.sessions()") == [])


def test_resuming_with_an_agent_that_does_not_send_the_conversation_again(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    define(ui, "resumes", record=record)
    trust(ui, project)
    # A session that is named is continued with no question.
    ui.call("agent.resume", "kit", "session-2")
    wait_for(ui, "idle")
    assert methods_sent(record) == ["session/resume"]
    assert value(ui, f"{S}.session_id") == "session-2"
    assert text(ui).split("\n", 1)[1] == (
        "\nEarlier messages are kept by Scripted agent and are not shown here.\n\n"
    )
    # A session that the agent does not have is said, and nothing is started in its place.
    ui.call("agent.close")
    ui.call("agent.resume", "kit", "session-7")
    wait_for(ui, "failed")
    assert "answered with an error: There is no session session-7 (-32002)" in text(ui)
    assert "session/new" not in methods_sent(record)


def test_restarting_after_the_process_stopped_continues_the_session(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    ui.call("agent.restart")
    assert "Scripted agent is running: agent.close ends the session" in ui.message
    first = value(ui, f"{S}.pid")
    send(ui, "die")
    wait_for(ui, "failed")
    gone(first)
    assert "agent.restart starts it again and continues the session." in text(ui)
    ui.call("agent.restart")
    wait_for(ui, "idle")
    assert methods_sent(record) == ["session/new", "session/prompt", "session/load"]
    assert value(ui, f"{S}.pid") != first and alive(value(ui, f"{S}.pid"))
    # The conversation is what the agent sent again, and not what was there.
    shown = text(ui)
    assert shown.split("\n", 1)[1] == LOADED.format("session-1", "The first talk") + "\n"
    assert "Before it broke." not in shown
    assert value(ui, "len(_agent.sessions())") == 1
    send(ui, "say on")
    wait_for(ui, "idle")
    assert text(ui).endswith("\nsay on\n\non \n\n")


def test_a_session_that_is_continued_is_set_back_to_its_model_and_effort(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    # (doc/ACP.md 14.)  The scripted agent, as Codex does, opens every
    # session that it continues with its own model and effort.
    record = tmp_path / "record"
    start(ui, project, record=record)
    ui.call("agent.set", "Model", "Small")
    ui.call("agent.set", "Effort", "High")
    assert value(ui, f"{S}.kept()['model'], {S}.kept()['effort']") == ("small", "high")
    ui.eval(f"{S}._transport.kill()")
    wait_for(ui, "failed")
    ui.call("agent.restart")
    wait_for(ui, "idle")
    sent = [m["params"] for m in recorded(record) if m.get("method") == "session/set_config_option"]
    # Set back once the session is open, and before it takes a prompt: the
    # model first, since the efforts that an agent offers depend on it.
    assert [(p["configId"], p["value"]) for p in sent[2:]] == [
        ("model", "small"),
        ("effort", "high"),
    ]
    assert methods_sent(record)[-3:] == ["session/load"] + ["session/set_config_option"] * 2
    assert value(ui, f"[(o.id, o.current) for o in {S}.options][:2]") == [
        ("model", "small"),
        ("effort", "high"),
    ]
    said = "Set the model back to Small and the effort back to High, as this conversation had them"
    assert f"\n{said}\n" in text(ui)
    # A model that the agent no longer offers is left as the agent has it.
    ui.eval(f"{S}._transport.kill()")
    wait_for(ui, "failed")
    ui.eval(
        "import dataclasses as _dc; "
        f"{S}.options = tuple(_dc.replace(o, current='gone') if o.id == 'model' else o"
        f" for o in {S}.options)"
    )
    ui.call("agent.restart")
    wait_for(ui, "idle")
    assert value(ui, f"{S}.option('model').current, {S}.option('thought_level').current") == (
        "large",
        "high",
    )
    assert value(ui, f"{S}.wanted") == {}
    assert "\nSet the effort back to High, as this conversation had it\n" in text(ui)


def test_restarting_an_agent_that_cannot_continue(ui: HeadlessUI, project: Path) -> None:
    start(ui, project, "bare")
    ui.eval(f"{S}._transport.kill()")
    wait_for(ui, "failed")
    ui.call("agent.restart")
    wait_for(ui, "idle")
    assert "\nScripted agent cannot continue a session. This is a new one.\n" in text(ui)
    send(ui, "hello")
    wait_for(ui, "idle")
    assert text(ui).endswith("\nYou said: hello\n\n")


def test_the_menu_has_the_agents(ui: HeadlessUI) -> None:
    tools = next(item for item in ui.model.menu if item["label"] == "Tools")
    agents = next(item for item in tools["children"] if item["label"] == "Agents")
    assert [(item["label"], item["command"]) for item in agents["children"]] == [
        ("New Conversation", "agent.new"),
        ("Show Conversation", "agent.show"),
        ("Sessions", "agent.list"),
        ("Next Waiting", "agent.next_waiting"),
        ("Cancel", "agent.cancel"),
        ("Review Changes", "agent.review"),
        ("Worktrees", "agent.worktrees"),
        ("Agent in Terminal", "agent.terminal"),
    ]
