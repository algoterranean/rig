"""A conversation with an agent (doc/ACP.md 9 and 10): the session, the
buffer, the input cell and the commands, under `HeadlessUI` with the scripted
agent `tests/acpkit.py`.  No test needs an account."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Iterator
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
RULE = "─" * 40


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
        f"from rig import paths; from rig.std import agent as _agent; _f = ed.frames[{ui.frame_id}]"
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
    ui: HeadlessUI, script: str = "plain", name: str = "kit", record: Path | None = None
) -> None:
    """Add the scripted agent that plays SCRIPT to the agents, as NAME."""
    argv = list(acpkit.command(script, *(["--record", str(record)] if record else [])))
    entry = {"command": argv, "title": "Scripted agent"}
    ui.eval(f"ed.options.agents = {{**ed.options.agents, {name!r}: {entry!r}}}")


def trust(ui: HeadlessUI, root: Path, name: str = "kit") -> None:
    """Agree to the agent NAME in ROOT, as a person who was asked would have."""
    ui.eval(
        "from rig import trust as _trust; from pathlib import Path as _Path; "
        f"_trust.agree('trusted-agents.json', 'agents', _Path({str(root)!r}), {name!r}, 'yes')"
    )


def start(
    ui: HeadlessUI, root: Path, script: str = "plain", *, record: Path | None = None,
    wanted: str = "idle",
) -> None:  # fmt: skip
    define(ui, script, record=record)
    trust(ui, root)
    ui.call("agent.new", "kit")
    wait_for(ui, wanted)


def send(ui: HeadlessUI, prompt: str) -> None:
    """Type PROMPT in the input cell, which has the keyboard, and send it."""
    ui.type(prompt)
    ui.keys("<return>")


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
    assert text(ui).endswith(f"\n\n{RULE}\n")
    # The session's task is the editor's own business: the status bar does not list it.
    assert "agent kit" in value(ui, "[info.name for info in ed.tasks]")
    send(ui, "say one two three")
    wait_for(ui, "idle")
    assert text(ui) == (
        f"Scripted agent · {value(ui, f'paths.abbreviate({S}.root)')}\n"
        "\n▍You\nsay one two three\n"
        "\n▍Scripted agent\none two three \n"
        f"\n{RULE}\n"
    )
    # Nothing is undone in a conversation, and the cell is empty again.
    assert value(ui, f"({S}.buffer.undo.can_undo, {S}.cell.text)") == (False, "")
    sent = [m for m in recorded(record) if m.get("method") == "session/prompt"]
    assert [m["params"]["prompt"] for m in sent] == [
        [{"type": "text", "text": "say one two three"}]
    ]
    new = next(m for m in recorded(record) if m.get("method") == "session/new")
    assert new["params"] == {"cwd": str(project), "mcpServers": []}
    # The faces of the headings.
    spans = value(ui, f"[(s.start, s.end, s.get('face')) for s in {S}.buffer.layer('agent')]")
    shown = text(ui)
    assert sorted((shown[a:b], face) for a, b, face in spans)[1:] == [
        ("▍Scripted agent", "heading"),
        ("▍You", "keyword"),
    ]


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
    assert text(ui).split("\n", 2)[2] == (
        "▍You\ntool\n"
        "\n▍Scripted agent\nI will read it.\n"
        "\n  ● Read   notes.txt  done\n"
        "\n▍Scripted agent\nIt says hello.\n"
        f"\n{RULE}\n"
    )
    # A second turn goes after the first.
    send(ui, "again")
    wait_for(ui, "idle")
    assert text(ui).endswith(f"\n▍You\nagain\n\n▍Scripted agent\nYou said: again\n\n{RULE}\n")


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
    assert "▍You\nfirst\nsecond\nthird\n" in text(ui)
    # An empty cell sends nothing.
    ui.keys("<return>")
    assert state(ui) == "idle" and text(ui).count("▍You") == 1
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
    assert text(ui).endswith(f"▍You\nrefuse\n\nstopped: refused\n\n{RULE}\n")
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
    # A prompt cannot be sent while the agent works, and stays in the cell.
    ui.type("more")
    ui.keys("<return>")
    assert "still working" in ui.message and value(ui, f"{S}.cell.text") == "more"
    ui.keys("C-c", "C-c")
    wait_for(ui, "idle")
    assert text(ui).split("\n", 2)[2] == (
        "▍You\nwait\n"
        "\n▍Scripted agent\nWorking on it.\n"
        "\n  ⊘ Run    sleep 600  cancelled\n"
        "\nstopped: cancelled\n"
        f"\n{RULE}\n"
    )
    assert any(m.get("method") == "session/cancel" for m in recorded(record))
    # With no turn to stop, the command says so.
    ui.keys("C-c", "C-c")
    assert "is not working" in ui.message


def test_a_permission_request_is_answered_with_one_key(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "ask")
    wait_for(ui, "asking")
    # The question is in the prompt area, with a key for each option.
    until(ui, lambda: "Scripted agent asks" in asked(ui))
    assert asked(ui) == (
        "Scripted agent asks: Edit notes.txt?  "
        "a Allow  A Always allow  r Reject  4 Allow for this file"
    )
    assert "  ○ Edit   Edit notes.txt  waiting" in text(ui)
    # A key that is no answer asks again, and nothing was typed into the cell.
    ui.keys("x")
    assert asked(ui).startswith("Answer with one of the keys.") and state(ui) == "asking"
    ui.keys("A")
    wait_for(ui, "idle")
    assert "The answer was always." in text(ui) and value(ui, f"{S}.cell.text") == ""
    answers = [m for m in recorded(record) if "result" in m and "method" not in m]
    assert answers[-1]["result"] == {"outcome": {"outcome": "selected", "optionId": "always"}}


def test_two_requests_at_once_are_asked_one_at_a_time(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "asktwo")
    until(ui, lambda: value(ui, f"len({S}.requests)") == 2)
    # One question is on the screen, and one key is waited for: the key
    # answers the question that the user sees.
    assert asked(ui).startswith("Scripted agent asks: Edit notes.txt?")
    assert value(ui, "len(_f.key_waiters)") == 1
    ui.keys("a")
    until(ui, lambda: asked(ui).startswith("Scripted agent asks: Edit other.txt?"))
    assert value(ui, f"(len({S}.requests), len(_f.key_waiters))") == (1, 1)
    ui.keys("r")
    wait_for(ui, "idle")
    assert "The answers were allow and reject." in text(ui)
    assert "  ● Edit   Edit notes.txt  done\n  ✗ Edit   Edit other.txt  failed\n" in text(ui)
    answers = {
        m["id"]: m["result"]["outcome"]
        for m in recorded(record)
        if "result" in m and "method" not in m and isinstance(m.get("id"), str)
    }
    assert [answers[ident].get("optionId") for ident in sorted(answers)] == ["allow", "reject"]
    assert value(ui, "(_f.key_waiters, _agent._questions())") == ([], set())
    # C-g at the first of two leaves both waiting, and `agent.answer` asks again.
    send(ui, "asktwo")
    until(ui, lambda: value(ui, f"len({S}.requests)") == 2)
    ui.keys("C-g")
    assert asked(ui) == "" and value(ui, f"(len({S}.requests), _f.key_waiters)") == (2, [])
    ui.keys("M-x")
    ui.type("agent.answer")
    ui.keys("<return>")
    until(ui, lambda: asked(ui).startswith("Scripted agent asks: Edit notes.txt?"))
    ui.keys("A")
    until(ui, lambda: asked(ui).startswith("Scripted agent asks: Edit other.txt?"))
    ui.keys("A")
    wait_for(ui, "idle")
    assert "The answers were always and always." in text(ui)


def test_cancelling_answers_a_waiting_permission_request(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    start(ui, project, record=record)
    send(ui, "ask")
    wait_for(ui, "asking")
    until(ui, lambda: "Scripted agent asks" in asked(ui))
    # C-g leaves the request waiting, and `agent.answer` asks again.
    ui.keys("C-g")
    assert state(ui) == "asking" and value(ui, f"len({S}.requests)") == 1
    ui.keys("M-x")
    ui.type("agent.answer")
    ui.keys("<return>")
    until(ui, lambda: "Scripted agent asks" in asked(ui))
    ui.call("agent.cancel")
    wait_for(ui, "idle")
    assert value(ui, f"{S}.requests") == [] and value(ui, "_f.key_waiters") == []
    assert text(ui).endswith(
        f"\n  ⊘ Edit   Edit notes.txt  cancelled\n\nstopped: cancelled\n\n{RULE}\n"
    )
    answers = [m for m in recorded(record) if "result" in m and "method" not in m]
    assert answers[-1]["result"] == {"outcome": {"outcome": "cancelled"}}
    # The next key is a key again.
    ui.type("ok")
    assert value(ui, f"{S}.cell.text") == "ok"


def test_a_request_does_not_take_a_key_that_is_being_typed(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send(ui, "ask")
    wait_for(ui, "asking")
    until(ui, lambda: "Scripted agent asks" in asked(ui))
    ui.keys("C-g")
    ui.call("agent.cancel")
    wait_for(ui, "idle")
    # A second request arrives while a prompt is being typed: it is said, and not asked.
    ui.type("a draft")
    ui.eval(f"{S}.send('ask')")
    wait_for(ui, "asking")
    until(ui, lambda: "needs you" in ui.message)
    ui.type(" and more")
    assert value(ui, f"{S}.cell.text") == "a draft and more" and state(ui) == "asking"
    ui.call("agent.cancel")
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
    assert text(ui).split("\n", 2)[2] == (
        "▍You\ndie\n"
        "\n▍Scripted agent\nBefore it broke.\n"
        "\n  ⊘ Run    make  cancelled\n"
        "\nScripted agent stopped: its process exited with status 3.\n"
        "The last of what it wrote:\n"
        "acpkit: it broke\n"
        f"\n{RULE}\n"
    )
    assert "Scripted agent stopped" in ui.message
    # The log has what the agent wrote, and no prompt can be sent.
    ui.call("agent.log")
    assert value(ui, "ed.buffers.get('*agent log: kit*').text") == "acpkit: it broke\n"
    ui.eval(f"_f.focus_view({S}.cell.view)")
    send(ui, "hello")
    assert "has ended" in ui.message and state(ui) == "failed"
    # The conversation stays to be read, until it is closed.
    ui.call("agent.close")
    assert value(ui, "(_agent.sessions(), ed.buffers.get('*agent log: kit*'))") == ([], None)


def test_an_agent_that_wants_a_login(ui: HeadlessUI, project: Path) -> None:
    start(ui, project, "login", wanted="signed_out")
    assert text(ui).endswith(f"\nNot signed in to Scripted agent\n\n{RULE}\n")
    send(ui, "hello")
    assert "Not signed in to Scripted agent" in ui.message
    assert "▍You" not in text(ui) and value(ui, f"{S}.cell.text") == "hello"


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
    ui.keys("<return>")
    assert value(ui, "_agent.sessions()") == [] and "was not started" in ui.message
    assert not (Path(value(ui, "str(paths.data_dir())")) / "trusted-agents.json").exists()
    # It is asked again, and a yes is kept.
    ask_for("kit")
    assert ui.prompt_label().startswith("Start Scripted agent in ")
    ui.type("y")
    ui.keys("<return>")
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
    assert shown.endswith(f"\nThe end.\n\n{RULE}\n") and shown.count("word1 ") == 1
    # The cell is still at the end of the conversation, after the rule.
    assert value(ui, f"{S}.cell.host[2].start") == len(shown)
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


def test_a_long_conversation_loses_its_oldest_entries(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    ui.eval("ed.options.process_output_limit = 1000")
    header = text(ui).split("\n")[0]
    for number in range(8):
        ui.eval(f"{S}.send('say turn{number} ' + 'x' * 200)")
        wait_for(ui, "idle")
    shown = text(ui)
    assert len(shown) <= 1250 and shown.startswith(header + "\n\n▍")
    assert "turn0" not in shown and "say turn7" in shown and shown.endswith(f"\n\n{RULE}\n")
    # What is left is what the session thinks is there: a later change lands in its place.
    send(ui, "tool")
    wait_for(ui, "idle")
    assert text(ui).endswith(
        f"\n  ● Read   notes.txt  done\n\n▍Scripted agent\nIt says hello.\n\n{RULE}\n"
    )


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
    assert shown.endswith(f"at the end\n\n{RULE}\n") and "\n▍Scripted agent\na line of" in shown
    assert value(ui, f"len({S}.transcript.take_changed())") == 0
    # What comes after it goes after it.
    ui.keys("C-a", "C-k")
    send(ui, "tool")
    wait_for(ui, "idle")
    assert text(ui).endswith(f"\n▍Scripted agent\nIt says hello.\n\n{RULE}\n")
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
        assert text(ui).endswith(f"\n▍Scripted agent\nYou said: hello\n\n{RULE}\n")


def test_the_prompt_area_where_there_is_no_input_cell(ui: HeadlessUI, project: Path) -> None:
    ui.eval("ed.options.agent_input = 'prompt'")
    start(ui, project)
    assert value(ui, f"({S}.cell, _f.focus.buffer is {S}.buffer)") == (None, True)
    assert not text(ui).endswith(f"{RULE}\n")
    ui.keys("i")
    assert ui.prompt_label() == "Scripted agent: "
    ui.type("hello there")
    ui.keys("<return>")
    wait_for(ui, "idle")
    assert text(ui).endswith("▍You\nhello there\n\n▍Scripted agent\nYou said: hello there\n")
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
        assert value(ui, f"{S}.cell") is None and not text(ui).endswith(f"{RULE}\n")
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
        "kit     alpha  idle\nkit<2>  beta   idle\n"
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
