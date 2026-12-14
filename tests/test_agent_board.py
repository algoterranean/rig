"""The board, which is the list of every session with an agent
(doc/SUPERVISION.md 6).  Scripted sessions are driven under `HeadlessUI`,
with the helpers of `tests/test_agent.py`.  What a line says, as text, is
tested without an engine in `tests/test_agent_attention.py`."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_agent as kit
from test_agent import send_from, start, until, value, wait_for

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

A, B, C = (f"_agent.sessions()[{index}]" for index in range(3))
LIST = "ed.buffers.get('*agents*')"
VIEW = f"next(v for v in _f.views_in_order() if v.buffer is {LIST})"
REQUEST = "Scripted agent asks: notes.txt?  a Allow  A Always allow  r Reject"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh"}
    with running_engine(env=env) as path:
        yield path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return kit.make_project(tmp_path, "alpha")


@pytest.fixture
def ui(engine: Any, project: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    """Three sessions in the project alpha, and the frame in the project
    beta, so that no conversation is on screen."""
    with HeadlessUI(engine, rows=30, cols=160, attach=kit.WORKBENCH) as session:
        kit.prepare(session)
        session.eval(
            "from rig.std import agent_attention as _attention, agent_board as _board\n"
            # Three sessions in one directory that is not a repository: nothing is asked.
            "ed.options.agent_worktree = 'never'"
        )
        session.call("project.add", str(project))
        start(session, project)
        for name in (B, C):
            session.call("agent.new", "kit")
            wait_for(session, "idle", name)
        other = kit.make_project(tmp_path, "beta")
        session.call("project.add", str(other))
        session.call("files.find", str(other / "notes.txt"))
        yield session


def lines(ui: HeadlessUI) -> list[str]:
    """The lines of the board, each with one space between its words, and
    without the time for which its session has been in its state."""
    ui.idle()
    found: list[str] = []
    for line in value(ui, f"{LIST}.text").splitlines():
        words = [word for word in line.split() if not re.fullmatch(r"\d+[smhd]", word)]
        found.append(" ".join(words))
    return found


def cursor(ui: HeadlessUI) -> tuple[int, str | None]:
    """The line of the board that the cursor is on, and the label of the
    session of that line."""
    ui.idle()
    return value(
        ui,
        f"({LIST}.line_of({VIEW}.cursor.pos), getattr(_agent.on_line({VIEW}), 'label', None))",
    )


def on_board(ui: HeadlessUI) -> bool:
    return value(ui, f"_f.focus.buffer is {LIST}")


def test_a_line_says_what_its_session_does_and_a_request_is_answered_from_it(
    ui: HeadlessUI,
) -> None:
    # The first ends a turn with a plan, the second asks about a change, and
    # the third works.  None of them is on screen.
    send_from(ui, "plan", A)
    until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
    send_from(ui, "askdiff", B)
    wait_for(ui, "asking", B)
    send_from(ui, "wait", C)
    wait_for(ui, "working", C)
    until(ui, lambda: value(ui, f"len({C}.transcript.entries) > 3"))
    ui.call("agent.list")
    assert lines(ui) == [
        "Sessions: 1 needs you, 1 done, 1 working. Interruptions in the last hour: 1.",
        "",
        "+ kit alpha done Read: notes.txt 1 turn, 1 tool 1/2",
        "! kit<2> alpha needs you Edit: notes.txt 1 tool, 1 file, 1 question",
        "kit<3> alpha working Run: sleep 600 1 tool",
    ]
    assert value(ui, f"{LIST}.mode.name") == "agent-board"
    # A time is given for each, next to its state.
    assert re.search(r"needs you +\d+s  ", value(ui, f"{LIST}.text"))
    # The cursor is on the line of the first session, which asks nothing.
    assert on_board(ui) and cursor(ui) == (3, "kit")
    assert ui.message != REQUEST
    ui.keys("a")
    assert ui.message == "Scripted agent waits for no answer"
    # On the line of a session that asks, the echo area has the whole request.
    ui.keys("n")
    assert cursor(ui) == (4, "kit<2>") and ui.message == REQUEST
    # `d` compares the change that the request is about.  Closing the
    # comparison goes back to the board, and to the line.
    ui.keys("d")
    assert value(ui, "_f.diff is not None") and not on_board(ui)
    ui.call("diff.close")
    assert value(ui, "_f.diff is None") and on_board(ui) and cursor(ui) == (4, "kit<2>")
    # `a` allows it from the line, and the agent goes on.  The frame is
    # still in the other project: nothing was shown to answer.
    ui.keys("a")
    wait_for(ui, "idle", B)
    assert "The answer was allow." in kit.text(ui, B)
    assert value(ui, "_f.workspace.name") == "beta" and on_board(ui)
    # The board is written again when its turn ends, and the cursor is
    # still on its session.
    until(ui, lambda: lines(ui)[3].startswith("+ kit<2> alpha done"))
    assert lines(ui)[0] == "Sessions: 2 done, 1 working. Interruptions in the last hour: 1."
    assert lines(ui)[3] == "+ kit<2> alpha done Edit: notes.txt 1 turn, 1 tool, 1 file, 1 question"
    assert cursor(ui) == (4, "kit<2>")
    # `v` lists what the last turn of the line's session changed.
    ui.keys("v")
    until(ui, lambda: value(ui, "_f.focus.buffer.name") == "*agent review: kit<2>*")
    # `agent.list` goes back to the board, and to the line.  A key that
    # answers says so on the line of a session that asks nothing.
    ui.call("agent.list")
    assert cursor(ui) == (4, "kit<2>")
    ui.keys("p", "r")
    assert cursor(ui) == (3, "kit") and ui.message == "Scripted agent waits for no answer"
    # The board is in a window of the main area, where thirty lines are one
    # screen, and `q` shows what that window showed before.
    assert value(ui, f"_f.window.buffer is {LIST} and _f.focus is _f.window")
    ui.keys("q")
    assert "notes.txt" in value(ui, "_f.window.buffer.name")


def test_return_shows_the_first_entry_that_was_not_seen(ui: HeadlessUI) -> None:
    # Two turns end in a conversation that is not on screen.
    seen = value(ui, f"{A}.attention.serial")
    assert seen == value(ui, f"{A}.transcript.serial")
    send_from(ui, "say one", A)
    until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
    send_from(ui, "tool", A)
    until(ui, lambda: value(ui, f"{A}.state == 'idle' and {A}.transcript.serial > {seen} + 5"))
    ui.call("agent.list")
    assert lines(ui)[2] == "+ kit alpha done Read: notes.txt 2 turns, 1 tool, 1 file"
    # <return> shows the conversation in its own project, with the cursor at
    # the first prompt that was sent since the user last looked.
    ui.keys("<return>")
    assert value(ui, "_f.workspace.name") == "alpha"
    assert value(ui, f"_f.focus.buffer is {A}.buffer and _f.focus is not {A}.cell.view")
    at = value(ui, "_f.focus.cursor.pos")
    shown = kit.text(ui, A)
    assert shown[at:].startswith("say one\n") and shown.count("say one\n") == 1
    # It has been looked at now.  The board is not on screen in this
    # project.  Shown again, its line has nothing new, and no mark.
    assert value(ui, f"{A}.attention.serial == {A}.transcript.serial")
    ui.call("project.switch", "beta")
    ui.call("agent.list")
    assert lines(ui)[2] == "kit alpha idle Read: notes.txt"
    assert lines(ui)[0] == "Sessions: 3 idle."
    # With nothing new, <return> shows the conversation as `agent.show` does.
    assert cursor(ui) == (3, "kit")
    ui.keys("<return>")
    assert value(ui, f"_f.workspace.name == 'alpha' and _f.focus is {A}.cell.view")
    # A line with no session has nothing to show.
    ui.call("agent.list")
    ui.eval(f"{VIEW}.selections.set([(0, 0)])")
    ui.keys("<return>")
    assert ui.message == "No session is on this line"


def test_the_cursor_stays_on_its_session_and_the_key_goes_to_who_waits(ui: HeadlessUI) -> None:
    ui.call("agent.list")
    assert lines(ui) == ["Sessions: 3 idle.", "", "kit alpha idle", "kit<2> alpha idle"] + [
        "kit<3> alpha idle"
    ]
    ui.keys("n", "n")
    assert cursor(ui) == (5, "kit<3>")
    # A line above changes, and the cursor is where it was.
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: lines(ui)[2].startswith("! kit alpha needs you Edit notes.txt"))
    assert cursor(ui) == (5, "kit<3>")
    # A turn of the second ends where nobody sees it.
    send_from(ui, "say done", B)
    until(ui, lambda: lines(ui)[3].startswith("+ kit<2> alpha done"))
    assert lines(ui)[0] == (
        "Sessions: 1 needs you, 1 done, 1 idle. Interruptions in the last hour: 1."
    )
    assert cursor(ui) == (5, "kit<3>")
    # `N` goes to the line of the session at the front of the queue, which
    # is the one that asks, and the echo area has its request.
    ui.keys("N")
    assert on_board(ui) and cursor(ui) == (3, "kit")
    assert ui.message.startswith("Scripted agent asks: Edit notes.txt?  a Allow")
    # From there it goes to the next that waits, and then to the front again.
    ui.keys("N")
    assert cursor(ui) == (4, "kit<2>")
    ui.keys("N")
    assert cursor(ui) == (3, "kit")
    # The request is refused from the line.
    ui.keys("r")
    wait_for(ui, "idle", A)
    assert "The answer was reject." in kit.text(ui, A)
    until(ui, lambda: lines(ui)[2].startswith("+ kit alpha done"))
    # A session that goes takes its line with it.  The cursor stays on its
    # session, which is one line higher now.
    ui.keys("n", "n")
    assert cursor(ui) == (5, "kit<3>")
    ui.eval(f"ed.buffers.kill({A}.buffer)")
    until(ui, lambda: len(lines(ui)) == 4)
    assert lines(ui)[0] == "Sessions: 1 done, 1 idle. Interruptions in the last hour: 1."
    assert cursor(ui) == (4, "kit<3>")
    # From a session that does not wait, `N` goes to the only one that does.
    ui.keys("N")
    assert cursor(ui) == (3, "kit<2>")
    ui.keys("N")
    assert cursor(ui) == (3, "kit<2>")
    assert ui.message == "Scripted agent is the only session that waits"
    # The session of the cursor's own line goes.  The line holds another
    # session now, and the cursor is not left there for the next key.
    ui.eval(f"ed.buffers.kill({A}.buffer)")
    first = "Sessions: 1 idle. Interruptions in the last hour: 1."
    until(ui, lambda: lines(ui) == [first, "", "kit<3> alpha idle"])
    assert cursor(ui) == (1, None)
    ui.keys("a")
    assert ui.message == "No session is on this line"


def test_a_tool_call_that_gains_a_file_is_counted_again(ui: HeadlessUI) -> None:
    """A tool call is announced, and a later update gives it its file.  The
    update takes no serial number, and the count must still follow it."""

    def counted() -> tuple[int, int, int, int]:
        return value(ui, f"tuple(_board.since({A})[:4])")

    ui.call("agent.list")
    ui.eval(f"{A}.transcript.apply(_acp.ToolCall('t1', 'Edit a.py', 'edit', 'pending'))")
    assert counted() == (0, 1, 0, 0)
    serial = value(ui, f"{A}.transcript.serial")
    ui.eval(
        f"{A}.transcript.apply(_acp.ToolCallUpdate('t1', locations=(_acp.Location('/p/a.py'),)))"
    )
    assert value(ui, f"{A}.transcript.serial") == serial
    assert counted() == (0, 1, 1, 0)
    # The change that a later update carries names another file.
    change = "_acp.Diff('/p/b.py', 'new', 'old')"
    ui.eval(f"{A}.transcript.apply(_acp.ToolCallUpdate('t1', content=({change},)))")
    assert counted() == (0, 1, 2, 0)
    # The board says so the next time that it is written.
    ui.keys("g")
    assert lines(ui)[2] == "kit alpha idle Edit a.py 1 tool, 2 files"


def test_a_line_says_that_its_session_asks_for_a_form_or_needs_a_sign_in(
    ui: HeadlessUI,
) -> None:
    ui.call("agent.list")
    assert cursor(ui) == (3, "kit")
    # The third session needs a sign-in, which blocks it and asks nothing.
    ui.eval(f"{C}._set_state('signed_out')")
    until(ui, lambda: lines(ui)[4] == "! kit<3> alpha sign in needs a sign-in: agent.login")
    # The agent of the first has a form filled in.  It is asked in the
    # prompt area, which takes the keyboard from the board.
    send_from(ui, "form", A)
    until(ui, lambda: "Branch name" in ui.prompt_label())
    until(ui, lambda: lines(ui)[2].startswith("! kit alpha needs you asks for a form"))
    assert lines(ui)[0] == "Sessions: 2 need you, 1 idle."
    assert not on_board(ui)
    # Back on its line, the echo area says where the form is.  No key of
    # the board answers a form.
    ui.eval(f"_f.focus_view({VIEW})")
    ui.keys("n", "p")
    assert cursor(ui) == (3, "kit")
    assert ui.message == "Scripted agent asks for a form, in the prompt area"
    ui.keys("a")
    assert ui.message == "Scripted agent waits for no answer"
    assert value(ui, f"len({A}._forms)") == 1
    # On the line of the session that needs a sign-in, nothing is asked.
    ui.keys("n", "n")
    assert cursor(ui) == (5, "kit<3>")
    assert ui.message != "Scripted agent asks for a form, in the prompt area"
    # The line follows the form when it is left.
    ui.eval("_f.focus_view(_f.prompts[-1].view)")
    ui.keys("C-g")
    until(ui, lambda: "asks for a form" not in lines(ui)[2])


def test_what_arrived_on_screen_was_seen_when_the_board_takes_its_window(ui: HeadlessUI) -> None:
    # The first conversation is in the window that has the keyboard.
    ui.call("project.switch", "alpha")
    kit.in_conversation(ui, A)
    # Its agent works while the user watches, and presses no key.
    send_from(ui, "wait", A)
    wait_for(ui, "working", A)
    until(ui, lambda: value(ui, f"len({A}.transcript.entries) > 3"))
    assert value(ui, f"{A}.attention.serial < {A}.transcript.serial")
    # The board takes the place of the conversation in that window.
    ui.call("agent.list")
    assert on_board(ui) and value(ui, f"not _agent._on_screen({A}, _f)")
    # What the user watched arrive is not new.
    assert value(ui, f"{A}.attention.serial == {A}.transcript.serial")
    assert value(ui, f"tuple(_board.since({A})[:4])") == (0, 0, 0, 0)
    ui.keys("g")
    assert lines(ui)[2] == "kit alpha working Run: sleep 600"
    # So <return> has no entry to go to, and shows it as `agent.show` does.
    ui.keys("<return>")
    assert value(ui, f"_f.focus is {A}.cell.view")
    # What arrives now that it is on screen again is seen too, when the
    # board is given the keyboard without a command.
    ui.eval(f"{A}.transcript.apply(_acp.ToolCall('t9', 'Read z.py', 'read', 'completed'))")
    ui.eval(f"_f.focus_view({VIEW})")
    ui.idle()
    assert value(ui, f"{A}.attention.serial == {A}.transcript.serial")


def test_the_comparison_on_the_board_is_of_the_request_that_the_keys_answer(
    ui: HeadlessUI,
) -> None:
    # Two requests wait in one session.  The second carries a change, and
    # the first, which the keys of the board answer, carries none.
    send_from(ui, "asktwo", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: value(ui, f"len({A}.waiting())") == 2)
    change = "_acp.Diff('other.txt', 'new', 'old')"
    ui.eval(f"{A}.transcript.apply(_acp.ToolCallUpdate('edit-2', content=({change},)))")
    ui.call("agent.list")
    assert cursor(ui) == (3, "kit")
    assert ui.message.startswith("Scripted agent asks: Edit notes.txt?")
    # `d` does not show the change of the second, which `a` would not allow.
    ui.keys("d")
    assert ui.message == "The request that waits changes no file: Edit notes.txt"
    assert value(ui, "_f.diff is None") and on_board(ui)
    # Once the first is answered, the echo area and the keys are about the second.
    ui.keys("a")
    assert value(ui, f"len({A}.waiting())") == 1
    assert ui.message.startswith("Scripted agent asks: Edit other.txt?")
    ui.keys("d")
    assert value(ui, "_f.diff is not None")
    ui.call("diff.close")
    assert on_board(ui) and cursor(ui) == (3, "kit")
    ui.keys("a")
    wait_for(ui, "idle", A)
    assert "The answers were allow and allow." in kit.text(ui, A)
    # A line with no request has no change to compare.
    ui.keys("n", "d")
    assert ui.message == "There is no change to compare here"


def test_a_board_that_nothing_shows_is_written_when_it_is_shown_again(ui: HeadlessUI) -> None:
    ui.call("agent.list")
    ui.keys("q")
    shown = f"any(v.buffer is {LIST} for f in ed.frames.values() for v in f.views.values())"
    assert not value(ui, shown)
    until(ui, lambda: value(ui, "_board._pace().timer is None"))
    written = value(ui, "_board._pace().written")
    # A session changes while no window shows the board: nothing is written.
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    ui.idle()
    assert value(ui, "(_board._pace().written, _board._pace().timer, _board._pace().stale)") == (
        written,
        None,
        True,
    )
    assert lines(ui)[2] == "kit alpha idle"
    # A command that shows the buffer has it written before the next key.
    ui.call("buffers.switch", "*agents*")
    assert value(ui, shown) and on_board(ui)
    assert lines(ui)[2].startswith("! kit alpha needs you Edit notes.txt")
    assert not value(ui, "_board._pace().stale")


def test_a_turn_that_no_agent_ended_is_not_part_of_the_next(ui: HeadlessUI) -> None:
    ui.eval("from rig.agent import attention as _pure")

    def doing() -> str | None:
        return value(ui, f"getattr(_pure.doing({A}.transcript.entries), 'title', None)")

    # A turn that the user has seen.
    send_from(ui, "say one", A)
    until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
    ui.call("project.switch", "alpha")
    ui.call("project.switch", "beta")
    seen = value(ui, f"{A}.attention.serial")
    assert seen == value(ui, f"{A}.transcript.serial") and seen > 0
    # The agent's process goes in the middle of the next turn.  That turn
    # is over, and is counted as one that ended.  The board is told after
    # the turn has its end, and not only when the state changed before it.
    ui.eval(
        "from rig.agent.session import agent_session_changed as _hook\n"
        "_ended = []\n"
        "def _note(session, what):\n"
        "    if session is _agent.sessions()[0]:\n"
        "        _ended.append(session.transcript.entries[-1].ended > 0)\n"
        "_hook.add(_note)"
    )
    send_from(ui, "die", A)
    wait_for(ui, "failed", A)
    until(ui, lambda: value(ui, f"{A}._turns") == 0)
    assert value(ui, "_ended[-1]") is True
    ui.eval("_hook.remove(_note)")
    ui.call("agent.list")
    assert lines(ui)[2] == "! kit alpha stopped Run: make 1 turn, 1 tool"
    assert doing() == "make"
    # It is started again from its line, and the agent sends the
    # conversation again.  The entries are numbered after those that the
    # user saw of the conversation that they replace.
    ui.call("agent.restart")
    wait_for(ui, "idle", A)
    # It is shown in its own project, which the frame goes to (WORKSPACE 4.1).
    assert value(ui, "_f.workspace.name") == "alpha"
    first = value(ui, f"min(e.serial for e in {A}.transcript.entries if e.serial)")
    assert first > seen
    assert doing() == "make"  # the tool call that the conversation was sent with
    # The next turn uses no tool, and names none of what was sent again.
    send_from(ui, "say hello", A)
    until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
    assert doing() is None
    # The restart showed the conversation, so its line has nothing new.
    # Counted from what the user had seen before, all of it is.
    ui.call("agent.list")
    until(ui, lambda: lines(ui)[2] == "kit alpha idle")
    counted = value(ui, f"tuple(_pure.since({A}.transcript.entries, {seen})[:4])")
    assert counted == (2, 2, 1, 0)


def test_a_request_that_arrives_on_the_line_of_the_cursor_is_shown_whole(ui: HeadlessUI) -> None:
    ui.call("agent.list")
    assert cursor(ui) == (3, "kit") and ui.message != REQUEST
    # The agent of that line begins to ask, and no key is pressed.  The
    # echo area has the whole request before a key of the board answers it.
    send_from(ui, "askdiff", A)
    until(ui, lambda: ui.message == REQUEST)
    assert lines(ui)[2].startswith("! kit alpha needs you Edit: notes.txt")
    ui.keys("r")
    wait_for(ui, "idle", A)
    assert "The answer was reject." in kit.text(ui, A)


def test_a_board_that_comes_back_has_times_that_grow_old_and_its_cursor(ui: HeadlessUI) -> None:
    def age() -> str:
        """The time on the line of the second session."""
        line = next(row for row in value(ui, f"{LIST}.text").splitlines() if "kit<2>" in row)
        return line.split()[5]

    # The second session asks, so its line has a time, and the cursor is on it.
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    ui.call("agent.list")
    ui.keys("n")
    assert cursor(ui) == (4, "kit<2>") and re.fullmatch(r"\d+s", age())
    # The board is hidden.  The time that was set for its next write comes,
    # and nothing is written.
    ui.keys("q")
    until(ui, lambda: value(ui, "_board._pace().timer is None"))
    assert value(ui, "_board._pace().stale")
    hidden = value(ui, "_board._pace().written")
    # The first session goes meanwhile, which no view of the board shows.
    ui.eval(f"ed.buffers.kill({A}.buffer)")
    time.sleep(1.2)
    assert value(ui, "_board._pace().written") == hidden
    assert len(lines(ui)) == 5
    # A command shows the buffer again, with no change of a session.  The
    # cursor is on its session, which is a line higher, and not on the line
    # that it had, which holds another session now.
    ui.call("buffers.switch", "*agents*")
    assert len(lines(ui)) == 4 and cursor(ui) == (3, "kit<2>")
    # Its times grow old again.
    shown = age()
    until(ui, lambda: age() != shown, seconds=5.0)
    # `agent.list` shows it before it writes it, with the same care.
    ui.keys("q")
    ui.eval("ed.buffers.kill(_agent.sessions()[-1].buffer)")  # the third session
    ui.idle()
    ui.call("agent.list")
    assert lines(ui)[0] == "Sessions: 1 needs you. Interruptions in the last hour: 1."
    assert cursor(ui) == (3, "kit<2>")


def test_the_cursor_of_a_window_that_does_not_show_the_board_stays_on_its_session(
    ui: HeadlessUI,
) -> None:
    # The board is shown in the project beta, with the cursor on the second session.
    ui.call("agent.list")
    ui.keys("n")
    assert cursor(ui) == (4, "kit<2>")
    # It is shown in the project alpha too, which puts the window of beta away.
    ui.call("project.switch", "alpha")
    ui.call("agent.list")
    ui.keys("n", "n")
    assert cursor(ui) == (5, "kit<3>")
    # The first session goes and the third begins to work, and one write
    # in alpha has both: the lines from the first to the last are replaced.
    ui.eval("_later = _board._later; _board._later = lambda wait: None")
    try:
        ui.eval(f"ed.buffers.kill({A}.buffer)")
        send_from(ui, "wait", "_agent.sessions()[-1]")
        wait_for(ui, "working", "_agent.sessions()[-1]")
        until(ui, lambda: value(ui, "len(_agent.sessions()[-1].transcript.entries) > 3"))
    finally:
        ui.eval("_board._later = _later")
    ui.keys("g")
    assert lines(ui)[3] == "kit<3> alpha working Run: sleep 600 1 tool"
    assert cursor(ui) == (4, "kit<3>")
    # Back in beta, the cursor is on the session that it was on, which is a
    # line higher, and a key acts on that session.
    ui.call("project.switch", "beta")
    assert on_board(ui) and cursor(ui) == (3, "kit<2>")
    ui.keys("n")
    # The window shows another buffer, and keeps its cursor in the board
    # meanwhile.  A second window goes on showing the board.
    ui.call("split_window_right")
    ui.call("buffers.switch", "notes.txt")
    assert not on_board(ui) and value(ui, f"len(_board._views({LIST}))") == 1
    ui.eval("ed.buffers.kill(_agent.sessions()[0].buffer)")  # the second session
    until(ui, lambda: len(lines(ui)) == 3)
    ui.call("buffers.switch", "*agents*")
    assert on_board(ui) and value(
        ui, f"({LIST}.line_of(_f.focus.cursor.pos), _agent.on_line(_f.focus).label)"
    ) == (3, "kit<3>")


def test_a_key_of_the_board_answers_only_the_request_that_was_shown(ui: HeadlessUI) -> None:
    send_from(ui, "asktwo", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: value(ui, f"len({A}.waiting())") == 2)
    ui.call("agent.list")
    assert cursor(ui) == (3, "kit")
    assert ui.message.startswith("Scripted agent asks: Edit notes.txt?")
    # The request that was shown is answered elsewhere, and the key comes
    # before the board is written again.  The other request is the oldest
    # now, and it was never shown.
    ui.eval("_later = _board._later; _board._later = lambda wait: None")
    try:
        ui.eval(f"{A}.answer({A}.waiting()[0], 'reject')")
        ui.keys("a")
        assert ui.message.startswith(
            "Not answered: this request is new. Scripted agent asks: Edit other.txt?"
        )
        assert value(ui, f"len({A}.waiting())") == 1
    finally:
        ui.eval("_board._later = _later")
    # It has been shown now, and the same key answers it.
    ui.keys("a")
    wait_for(ui, "idle", A)
    assert "The answers were reject and allow." in kit.text(ui, A)


# -- the order, which is the user's (decision S7) --------------------------------------


def test_a_line_stays_where_the_user_put_it(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.call("agent.list")
    ui.keys("n", "n")
    assert cursor(ui) == (5, "kit<3>")
    # `M-<up>` moves the line, and the cursor goes with it.
    ui.keys("M-<up>")
    assert lines(ui)[2:] == ["kit alpha idle", "kit<3> alpha idle", "kit<2> alpha idle"]
    assert cursor(ui) == (4, "kit<3>")
    ui.keys("M-<up>")
    assert cursor(ui) == (3, "kit<3>")
    ui.keys("M-<up>")
    assert ui.message == "kit<3> has the first line" and cursor(ui) == (3, "kit<3>")
    # The session of the last line asks, and a turn of the one above it
    # ends.  No line moves for that: urgency is a mark.
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    send_from(ui, "say done", A)
    until(ui, lambda: lines(ui)[3].startswith("+ kit alpha done"))
    until(ui, lambda: lines(ui)[4].startswith("! kit<2> alpha needs you"))
    assert lines(ui)[2] == "kit<3> alpha idle" and cursor(ui) == (3, "kit<3>")
    # `*` pins a line, which is then first.
    ui.keys("n", "*")
    assert [line.split()[:3] for line in lines(ui)[2:]] == [
        ["*", "+", "kit"],
        ["kit<3>", "alpha", "idle"],
        ["!", "kit<2>", "alpha"],
    ]
    assert cursor(ui) == (3, "kit")
    # It moves among the pinned lines only, and no other line passes it.
    ui.keys("M-<down>")
    assert ui.message == "kit has the last of the pinned lines"
    ui.keys("n", "M-<up>")
    assert ui.message == "kit<3> has the first of the lines that are not pinned"
    ui.keys("M-<down>")
    assert cursor(ui) == (5, "kit<3>")
    ui.keys("M-<down>")
    assert ui.message == "kit<3> has the last of the lines that are not pinned"
    # A new session goes to the end, whatever was moved before it came.
    kit.trust(ui, tmp_path / "beta")
    ui.call("agent.new", "kit")
    wait_for(ui, "idle", "_agent.sessions()[3]")
    ui.call("agent.list")
    assert [line.split("alpha")[0].split("beta")[0].split() for line in lines(ui)[2:]] == [
        ["*", "+", "kit"],
        ["!", "kit<2>"],
        ["kit<3>"],
        ["kit<4>"],
    ]
    # A session that is closed takes its line, and the others stay as they are.
    ui.eval(f"ed.buffers.kill({B}.buffer)")
    until(ui, lambda: len(lines(ui)) == 5)
    assert [line.split()[:2] for line in lines(ui)[2:]] == [
        ["*", "+"],
        ["kit<3>", "alpha"],
        ["kit<4>", "beta"],
    ]
    # `*` on a pinned line frees it, and it is where the order has it.
    ui.eval(f"{VIEW}.selections.set([({LIST}.line_start(3), {LIST}.line_start(3))])")
    assert cursor(ui) == (3, "kit")
    ui.keys("*")
    assert [line.split()[:2] for line in lines(ui)[2:4]] == [["+", "kit"], ["kit<3>", "alpha"]]


def test_a_note_and_a_group_and_the_lines_of_one_group(ui: HeadlessUI) -> None:
    ui.call("agent.list")
    # `;` asks for the note of the line, which the last column shows.
    ui.keys(";")
    assert ui.prompt_label() == "Note for kit: "
    ui.type("after  lunch")
    ui.keys("<return>")
    assert lines(ui)[2] == "kit alpha idle after lunch" and on_board(ui)
    # It is asked again with the note as it is.
    ui.keys(";")
    ui.type(", then merge")
    ui.keys("<return>")
    assert lines(ui)[2] == "kit alpha idle after lunch, then merge"
    # `G` gives the line a group, which is shown before it.
    ui.keys("G", "2")
    assert lines(ui)[2] == "2 kit alpha idle after lunch, then merge"
    ui.keys("G", "x")
    assert ui.message == "x is not a group: a group is a digit from 1 to 9"
    ui.keys("n", "n", "G", "2")
    assert lines(ui)[4] == "2 kit<3> alpha idle"
    # `2` shows the lines of that group only.  The cursor stays on its session.
    ui.keys("3")
    assert ui.message == "No session is in group 3: G gives the session of a line a group"
    ui.keys("2")
    assert lines(ui) == [
        "Sessions: 3 idle. Group 2 only, 2 lines: 0 shows all.",
        "",
        "2 kit alpha idle after lunch, then merge",
        "2 kit<3> alpha idle",
    ]
    assert cursor(ui) == (4, "kit<3>")
    # A session of no group that asks gets no line.  The first line counts it.
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    # Its request rang the bell, which the first line counts too.
    said = "Sessions: 1 needs you, 2 idle. Interruptions in the last hour: 1. Group 2 only"
    until(ui, lambda: lines(ui)[0].startswith(said))
    assert len(lines(ui)) == 4
    # What it gained since the last look is still counted once, and kept:
    # the first line needs its state at every write.
    assert value(ui, f"id({B}) in _board._seen()")
    ui.keys("N")
    assert ui.message == "No session of group 2 waits for you. 1 session waits: 0 shows all"
    # A move is among the lines that are shown.
    ui.keys("M-<up>")
    assert [line.split()[1] for line in lines(ui)[2:]] == ["kit<3>", "kit"]
    # `0` shows all.  The line that was moved passed the one that was hidden.
    ui.keys("0")
    assert lines(ui)[0] == "Sessions: 1 needs you, 2 idle. Interruptions in the last hour: 1."
    assert [line.split()[1] for line in lines(ui)[2:]] == ["kit<3>", "kit", "kit<2>"]
    assert cursor(ui) == (3, "kit<3>")
    # Run by its name, the command has no digit, and asks for one.
    # Until it has one, the board shows what it showed.
    ui.keys("2", "M-x")
    ui.type("agent.board_show_group")
    ui.keys("<return>")
    assert lines(ui)[0].endswith("Group 2 only, 2 lines: 0 shows all.")
    ui.keys("0")
    assert len(lines(ui)) == 5 and cursor(ui) == (3, "kit<3>")
    # The line of the cursor is not of the group that is shown: the cursor
    # goes to the first line that has a session.
    ui.keys("G", "<return>")
    assert lines(ui)[2] == "kit<3> alpha idle"
    ui.keys("2")
    assert lines(ui)[2:] == ["2 kit alpha idle after lunch, then merge"]
    assert cursor(ui) == (3, "kit")
    # An empty answer takes the note away.
    ui.call("agent.board_note", "")
    assert lines(ui)[2:] == ["2 kit alpha idle"]
    # The only session of the group that waits is not the only one that
    # waits: the session that has no line here still asks.
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: lines(ui)[2].startswith("2 ! kit alpha needs you"))
    ui.keys("N")
    assert cursor(ui) == (3, "kit")
    assert ui.message == (
        "Scripted agent is the only session of group 2 that waits. "
        "1 other session waits: 0 shows all"
    )


def gaps(ui: HeadlessUI, what: str, seconds: float) -> list[float]:
    """Say for SECONDS that something of the kind WHAT changed, many times a
    second, and give the times between the writes of the board that
    followed, as the engine's clock has them."""
    ui.eval("_writes.clear()")
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        ui.eval(
            "_before = len(_writes)\n"
            f"for _ in range(20): _board.changed(None, {what!r})\n"
            "_middle = len(_writes) - _before"
        )
        assert value(ui, "_middle") == 0  # none is written in the middle of what changes
        time.sleep(0.02)
    until(ui, lambda: value(ui, "_board._pace().timer is None"))
    times = value(ui, "list(_writes)")
    return [later - earlier for earlier, later in zip(times, times[1:], strict=False)]


def test_the_board_is_written_at_most_four_times_a_second(ui: HeadlessUI) -> None:
    ui.call("agent.list")
    # No session works or waits, so no line has a time that grows old, and
    # nothing writes the board but what the test says has changed.
    assert lines(ui)[0] == "Sessions: 3 idle."
    until(ui, lambda: value(ui, "_board._pace().timer is None"))
    ui.eval(
        "_writes = []\n"
        "_write = _board.write\n"
        "def _counted(buffer):\n"
        "    _writes.append(ed.loop.time())\n"
        "    _write(buffer)\n"
        "_board.write = _counted"
    )
    try:
        # States that change all the time are written every quarter of a second.
        between = gaps(ui, "state", 1.2)
        assert 2 <= len(between) <= 5 and min(between) >= 0.25
        # What the agents do is written once a second.
        between = gaps(ui, "activity", 2.3)
        assert 1 <= len(between) <= 2 and min(between) >= 0.99
        # A change of state does not wait for that second.
        ui.eval(
            "_writes.clear(); _asked = ed.loop.time(); "
            "_board.changed(None, 'activity'); _board.changed(None, 'state')"
        )
        until(ui, lambda: value(ui, "len(_writes)") == 1)
        assert value(ui, "_writes[0] - _asked") < 0.9
        assert value(ui, "_board._pace().timer is None")
    finally:
        ui.eval("_board.write = _write")
