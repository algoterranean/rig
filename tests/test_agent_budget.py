"""The budget for interruptions (doc/SUPERVISION.md 7).  The first tests are
of `Budget` in `rig/agent/attention.py`, which decides what is held, joined
and dropped from the notices and the clock alone.  The others drive scripted
sessions under `HeadlessUI`, with the helpers of `tests/test_agent.py`."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_agent as kit
import test_agent_tools as toolkit
import test_git as gitkit
from test_agent import send_from, start, until, value, wait_for

from rig.agent import attention
from rig.agent.attention import FINISHED, NEEDS, STOPPED, Budget, Notice
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

A, B, C = (f"_agent.sessions()[{index}]" for index in range(3))
KEY = "C-c i a"
HOLD = 300.0  # seconds: five minutes


def notice(kind: str, session: str, at: float) -> Notice:
    words = {NEEDS: "needs you", FINISHED: "has ended its turn", STOPPED: "has stopped"}
    return Notice(kind, session, at, f"{session} {words[kind]}")


# -- the pure part ---------------------------------------------------------------------


def test_a_request_rings_at_once_and_a_second_within_a_minute_does_not() -> None:
    budget = Budget()
    found = budget.arrive(notice(NEEDS, "a", 10.0), 10.0, key=KEY)
    assert found is not None and found.message == "a needs you" and budget.held == []
    # Within the minute nothing rings: the notice is held until the minute is up.
    assert budget.arrive(notice(NEEDS, "b", 40.0), 40.0, key=KEY) is None
    assert [held.session for held in budget.held] == ["b"]
    assert budget.due(HOLD) == 70.0
    assert budget.tick(69.0, HOLD, key=KEY) is None
    # Not even a boundary rings before then.
    assert budget.boundary(69.0, key=KEY) is None
    found = budget.tick(70.0, HOLD, key=KEY)
    assert found is not None and found.message == "b needs you" and budget.held == []
    # A minute after that, a request rings at once again.
    assert budget.arrive(notice(NEEDS, "c", 130.0), 130.0, key=KEY) is not None


def test_a_finished_turn_is_held_until_a_boundary() -> None:
    budget = Budget()
    assert budget.arrive(notice(FINISHED, "a", 10.0), 10.0, key=KEY) is None
    assert budget.arrive(notice(STOPPED, "b", 11.0), 11.0, key=KEY) is None
    assert budget.tick(100.0, HOLD, key=KEY) is None and len(budget.held) == 2
    found = budget.boundary(100.0, key=KEY)
    assert found is not None and [n.session for n in found.notices] == ["a", "b"]
    assert budget.held == [] and budget.due(HOLD) is None
    # A boundary with nothing held is nothing.
    assert budget.boundary(500.0, key=KEY) is None and budget.count(500.0) == 1


def test_what_was_held_together_is_one_message() -> None:
    budget = Budget()
    for at, (kind, session) in enumerate(
        [(FINISHED, "a"), (STOPPED, "b"), (FINISHED, "c"), (FINISHED, "d")]
    ):
        assert budget.arrive(notice(kind, session, float(at)), float(at), key=KEY) is None
    found = budget.boundary(9.0, key=KEY)
    assert found is not None
    assert found.message == "3 sessions finished, 1 stopped: C-c i a goes to the oldest"
    assert len(found.notices) == 4 and budget.count(9.0) == 1
    # The words, for other mixes.
    assert attention.said([notice(FINISHED, "a", 0.0)], KEY) == "a has ended its turn"
    two = [notice(FINISHED, "a", 0.0), notice(NEEDS, "b", 0.0)]
    assert attention.said(two, KEY) == "1 session needs you, 1 finished: C-c i a goes to the oldest"
    two = [notice(STOPPED, "a", 0.0), notice(STOPPED, "b", 0.0)]
    assert attention.said(two) == "2 sessions stopped"
    three = [notice(NEEDS, "a", 0.0), notice(NEEDS, "b", 0.0), notice(STOPPED, "c", 0.0)]
    assert attention.said(three, "N") == "2 sessions need you, 1 stopped: N goes to the oldest"


def test_a_request_delivers_what_is_held_with_it() -> None:
    budget = Budget()
    assert budget.arrive(notice(FINISHED, "a", 1.0), 1.0, key=KEY) is None
    found = budget.arrive(notice(NEEDS, "b", 2.0), 2.0, key=KEY)
    assert found is not None
    assert found.message == "1 session needs you, 1 finished: C-c i a goes to the oldest"
    assert budget.held == []


def test_a_held_notice_is_delivered_after_the_longest_time() -> None:
    budget = Budget()
    assert budget.arrive(notice(FINISHED, "a", 10.0), 10.0, key=KEY) is None
    assert budget.arrive(notice(FINISHED, "b", 200.0), 200.0, key=KEY) is None
    # The oldest notice sets the time, and the other goes with it.
    assert budget.due(HOLD) == 310.0
    assert budget.tick(309.0, HOLD, key=KEY) is None
    found = budget.tick(310.0, HOLD, key=KEY)
    assert found is not None and len(found.notices) == 2
    # After an interruption, the longest time is not sooner than a minute later.
    assert budget.arrive(notice(FINISHED, "c", 20.0), 320.0, key=KEY) is None
    assert budget.due(HOLD) == 370.0


def test_a_notice_is_dropped_when_its_session_is_looked_at() -> None:
    budget = Budget()
    a, b = object(), object()
    assert budget.arrive(Notice(FINISHED, a, 1.0, "a"), 1.0) is None
    assert budget.arrive(Notice(FINISHED, b, 2.0, "b"), 2.0) is None
    budget.drop(a)
    found = budget.boundary(5.0)
    assert found is not None and found.message == "b" and found.notices[0].session is b
    budget.arrive(Notice(STOPPED, a, 6.0, "a"), 6.0)
    budget.drop(a)
    assert budget.due(HOLD) is None and budget.boundary(100.0) is None


def test_a_session_has_one_notice_which_says_how_it_waits_now() -> None:
    budget = Budget()
    budget.arrive(notice(NEEDS, "x", 0.0), 0.0)  # the minute begins
    # The same again keeps the time of the first.
    assert budget.arrive(notice(FINISHED, "a", 10.0), 10.0) is None
    assert budget.arrive(notice(FINISHED, "a", 20.0), 20.0) is None
    assert [(held.kind, held.at) for held in budget.held] == [(FINISHED, 10.0)]
    # Another kind takes its place, with its own time.
    assert budget.arrive(notice(NEEDS, "a", 30.0), 30.0) is None
    assert [(held.kind, held.at) for held in budget.held] == [(NEEDS, 30.0)]


def test_at_once_nothing_is_rationed() -> None:
    budget = Budget()
    for at in (1.0, 2.0, 3.0):
        found = budget.arrive(notice(NEEDS, "a", at), at, ration=False)
        assert found is not None and found.message == "a needs you"
    assert budget.count(3.0) == 3
    # What was held before is delivered whatever the time, and then nothing is.
    assert budget.arrive(notice(NEEDS, "b", 4.0), 4.0) is None
    found = budget.flush(5.0)
    assert found is not None and found.message == "b needs you"
    assert budget.held == [] and budget.flush(6.0) is None and budget.count(6.0) == 4


def test_the_interruptions_of_the_last_hour_are_counted() -> None:
    budget = Budget()
    for at in (0.0, 100.0, 3000.0):
        budget.arrive(notice(NEEDS, "a", at), at)
    assert budget.count(3000.0) == 3
    assert budget.count(3600.0) == 2 and budget.count(3700.0) == 1 and budget.count(7000.0) == 0
    # What is older than an hour is forgotten at the next interruption.
    budget.arrive(notice(NEEDS, "a", 7000.0), 7000.0)
    assert budget.delivered == [7000.0]
    # The first line of the board says the number, unless it is zero.
    counts = {"need you": 2, "done": 1}
    assert attention.head(counts, None, 4) == (
        "Sessions: 2 need you, 1 done.  Interruptions in the last hour: 4."
    )
    assert attention.head(counts, (2, 1), 1) == (
        "Sessions: 2 need you, 1 done.  Interruptions in the last hour: 1."
        "  Group 2 only, 1 line: 0 shows all."
    )
    assert attention.head(counts, None, 0) == "Sessions: 2 need you, 1 done."


def test_an_interruption_is_an_event_of_the_record() -> None:
    record = attention.Record()
    record.add(attention.INTERRUPTED, 5.0, "", 0, 3)
    assert record.events() == [attention.Event(attention.INTERRUPTED, 5.0, "", 0, notices=3)]


# -- with an engine --------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    # The engine's git commits as the tests' does.
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh", **gitkit.GIT_ENV}
    with running_engine(env=env) as path:
        yield path


@pytest.fixture
def project(tmp_path: Path) -> Path:
    return kit.make_project(tmp_path, "alpha")


@pytest.fixture
def ui(engine: Any, project: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=24, cols=90, attach=kit.WORKBENCH) as session:
        kit.prepare(session)
        session.eval(
            "from rig.std import agent_budget as _budget\n"
            "from rig.std import agent_attention as _attention\n"
            "from rig.agent import attention as _pure\n"
            "from rig.agent import session as _session\n"
            "from rig.agent import tools as _tools\n"
            "from rig import hooks as _hooks\n"
            "from rig.text import buffer as _buffer\n"
            # Several sessions in one directory that is not a repository: nothing is asked.
            "ed.options.agent_worktree = 'never'"
        )
        session.call("project.add", str(project))
        yield session


def held(ui: HeadlessUI) -> list[tuple[str, str]]:
    """The notices that are held: the label of each session, and the kind."""
    return value(ui, "[(n.session.label, n.kind) for n in _budget.budget().held]")


def interruptions(ui: HeadlessUI) -> list[tuple[str, int]]:
    """The interruptions that the record keeps: the session and the notices of each."""
    return value(
        ui,
        "[(e.session, e.notices) for e in _attention.record().events() if e.kind == 'interrupted']",
    )


def sessions(ui: HeadlessUI, project: Path, count: int) -> None:
    """Start COUNT scripted sessions in PROJECT, and show a file alone, so
    that no conversation is on screen."""
    start(ui, project)
    for index in range(1, count):
        ui.call("agent.new", "kit")
        wait_for(ui, "idle", f"_agent.sessions()[{index}]")
    ui.call("files.find", str(project / "notes.txt"))
    ui.call("delete_other_windows")
    assert value(ui, "not any(_agent._on_screen(s, _f) for s in _agent.sessions())")


def finish(ui: HeadlessUI, session: str) -> None:
    """Have SESSION end a turn."""
    before = value(ui, f"{session}.attention.ended")
    send_from(ui, "say done", session)
    until(ui, lambda: value(ui, f"{session}.attention.ended") not in (None, before))


def save(ui: HeadlessUI) -> None:
    """Change the file that has the keyboard, and save it."""
    ui.type("x")
    ui.call("files.save")


def test_a_turn_that_ends_off_screen_rings_nothing_until_a_buffer_is_saved(
    ui: HeadlessUI, project: Path
) -> None:
    sessions(ui, project, 3)
    bells = ui.model.bells
    finish(ui, A)
    assert held(ui) == [("kit", "finished")]
    assert ui.model.bells == bells and "ended its turn" not in ui.message
    # A save that Rig makes unasked is no boundary: the user finished nothing.
    ui.type("y")
    assert value(ui, "[b.name for b in ed.autosave.save_all()]") == ["notes.txt"]
    ui.idle()
    assert held(ui) == [("kit", "finished")] and ui.model.bells == bells
    # The save is a boundary: one bell, and a message that names the session.
    save(ui)
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent has ended its turn (alpha)"
    assert held(ui) == [] and interruptions(ui) == [("kit", 1)]
    # Two that finish within the minute of that bell are held past a save,
    # and are one message with one bell when the minute is up.
    finish(ui, B)
    finish(ui, C)
    save(ui)
    assert ui.model.bells == bells + 1 and len(held(ui)) == 2
    ui.eval("_budget.budget().delivered[-1] -= 60")
    save(ui)
    until(ui, lambda: ui.model.bells == bells + 2)
    assert ui.message == "2 sessions finished: C-c i a goes to the oldest"
    assert interruptions(ui) == [("kit", 1), ("", 2)]
    # The board counts the interruptions of the last hour on its first line.
    ui.call("agent.list")
    listed = value(ui, "ed.buffers.get('*agents*').text").splitlines()
    assert listed[0] == "Sessions: 3 done.  Interruptions in the last hour: 2."


def test_a_notice_is_dropped_when_its_session_is_looked_at_first(
    ui: HeadlessUI, project: Path
) -> None:
    sessions(ui, project, 2)
    bells = ui.model.bells
    finish(ui, A)
    finish(ui, B)
    assert held(ui) == [("kit", "finished"), ("kit<2>", "finished")]
    # The first is looked at, and the save tells of the other alone.
    ui.eval(f"_agent._show({A})")
    ui.idle()
    ui.call("files.find", str(project / "notes.txt"))
    ui.call("delete_other_windows")
    save(ui)
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent has ended its turn (alpha)"
    assert interruptions(ui) == [("kit<2>", 1)]
    # A turn that the user cancelled makes no notice.
    send_from(ui, "wait", A)
    wait_for(ui, "working", A)
    ui.eval(f"{A}.cancel()")
    wait_for(ui, "idle", A)
    assert held(ui) == []


def test_a_notice_is_delivered_when_its_time_is_up(ui: HeadlessUI, project: Path) -> None:
    sessions(ui, project, 1)
    bells = ui.model.bells
    finish(ui, A)
    assert held(ui) == [("kit", "finished")] and ui.model.bells == bells
    # The timer is set for the longest time, which the option gives in minutes.
    wait = value(ui, "_budget._timer().handle.when() - ed.loop.time()")
    assert 290 < wait <= 300.1
    ui.eval("ed.options.agent_hold_minutes = 2")
    assert 110 < value(ui, "_budget._timer().handle.when() - ed.loop.time()") <= 120.1
    # No boundary comes.  When the notice has been held for that long, the
    # timer delivers it.  Two minutes are taken off every time that is kept.
    ui.eval(
        "_n = _budget.budget().held[0]\n"
        "_n.session.attention.looked -= 120\n"
        "_budget.budget().held[0] = _pure.Notice(_n.kind, _n.session, _n.at - 120, _n.text)\n"
        "_budget._schedule()"
    )
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent has ended its turn (alpha)" and held(ui) == []
    assert value(ui, "_budget._timer().handle") is None


def test_a_request_rings_at_once_and_at_most_once_a_minute(ui: HeadlessUI, project: Path) -> None:
    sessions(ui, project, 2)
    bells = ui.model.bells
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent needs you (alpha)" and held(ui) == []
    # The second, within the minute, rings nothing and says nothing.
    ui.eval("ed.message('quiet')")
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    ui.idle()
    assert ui.model.bells == bells + 1 and ui.message == "quiet"
    assert held(ui) == [("kit<2>", "needs")]
    # It is delivered when the minute is up, without a boundary.
    ui.eval("_budget.budget().delivered[-1] -= 60\n_budget._schedule()")
    until(ui, lambda: ui.model.bells == bells + 2)
    assert ui.message == "Scripted agent needs you (alpha)"
    assert interruptions(ui) == [("kit", 1), ("kit<2>", 1)]


def test_a_request_that_is_answered_first_is_not_told_of(ui: HeadlessUI, project: Path) -> None:
    sessions(ui, project, 2)
    bells = ui.model.bells
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: ui.model.bells == bells + 1)
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    assert held(ui) == [("kit<2>", "needs")]
    # Its request goes with its turn before the minute is up.
    ui.eval(f"{B}.cancel()")
    wait_for(ui, "idle", B)
    ui.eval("_budget.budget().delivered[-1] -= 60\n_budget._schedule()")
    until(ui, lambda: held(ui) == [])
    assert ui.model.bells == bells + 1


def test_at_once_every_request_rings_and_nothing_is_held(ui: HeadlessUI, project: Path) -> None:
    sessions(ui, project, 2)
    ui.eval("ed.options.agent_notify_when = 'at_once'")
    bells = ui.model.bells
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: ui.model.bells == bells + 1)
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    until(ui, lambda: ui.model.bells == bells + 2)
    assert ui.message == "Scripted agent needs you (alpha)"
    # A turn that ends is not held, and rings nothing, as before the budget.
    ui.eval(f"{A}.cancel()")
    wait_for(ui, "idle", A)
    finish(ui, A)
    save(ui)
    ui.idle()
    assert held(ui) == [] and ui.model.bells == bells + 2
    assert interruptions(ui) == [("kit", 1), ("kit<2>", 1)]


def test_nothing_stays_held_when_the_option_is_set_to_at_once(
    ui: HeadlessUI, project: Path
) -> None:
    sessions(ui, project, 3)
    bells = ui.model.bells
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    until(ui, lambda: ui.model.bells == bells + 1)
    # Within the minute of that bell, one session finishes and one asks.
    finish(ui, B)
    send_from(ui, "ask", C)
    wait_for(ui, "asking", C)
    assert held(ui) == [("kit<2>", "finished"), ("kit<3>", "needs")]
    assert value(ui, "_budget._timer().handle is not None")
    # The option is set: the request rings now, as it would have, and the
    # turn that ended has no notice, as it would have had none.
    ui.eval("ed.options.agent_notify_when = 'at_once'")
    until(ui, lambda: ui.model.bells == bells + 2)
    assert ui.message == "Scripted agent needs you (alpha)"
    assert held(ui) == [] and value(ui, "_budget._timer().handle") is None
    assert interruptions(ui) == [("kit", 1), ("kit<3>", 1)]
    save(ui)
    ui.idle()
    assert ui.model.bells == bells + 2
    # Set back, it holds again, and nothing is told of by the setting.
    ui.eval("ed.options.agent_notify_when = 'boundary'")
    finish(ui, B)
    assert held(ui) == [("kit<2>", "finished")] and ui.model.bells == bells + 2
    # Set while no frame has the keyboard, nobody is told: what is held is
    # dropped, and no interruption is counted that never was.
    ui.eval(f"{C}.cancel()")
    wait_for(ui, "idle", C)
    send_from(ui, "ask", C)
    wait_for(ui, "asking", C)
    assert held(ui) == [("kit<2>", "finished"), ("kit<3>", "needs")]
    counted = value(ui, "len(_budget.budget().delivered)")
    ui.eval(
        "_last, ed.last_frame = ed.last_frame, None\n"
        "ed.options.agent_notify_when = 'at_once'\n"
        "ed.last_frame = _last"
    )
    assert held(ui) == [] and value(ui, "_budget._timer().handle") is None
    assert value(ui, "len(_budget.budget().delivered)") == counted
    assert len(interruptions(ui)) == 2 and ui.model.bells == bells + 2


def test_an_agent_that_stops_is_held_and_sending_a_prompt_is_a_boundary(
    ui: HeadlessUI, project: Path
) -> None:
    sessions(ui, project, 3)
    bells = ui.model.bells
    finish(ui, A)
    # The process of the second goes: one stop is one notice.
    os.kill(value(ui, f"{B}.pid"), 9)
    wait_for(ui, "failed", B)
    assert held(ui) == [("kit", "finished"), ("kit<2>", "stopped")]
    # A list of the sessions is told of the stop once more: no second notice.
    ui.eval(f"_budget.budget().drop({B})\n_session.agent_session_changed.run({B}, 'state')")
    assert held(ui) == [("kit", "finished")]
    ui.eval(f"{B}.attention.noticed = None\n_session.agent_session_changed.run({B}, 'state')")
    assert held(ui) == [("kit", "finished"), ("kit<2>", "stopped")]
    assert ui.model.bells == bells
    # A prompt that is sent to the third is a boundary.
    ui.eval("_agent._send(_agent.sessions()[2], _agent.Prompt('say more'))")
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "1 session finished, 1 stopped: C-c i a goes to the oldest"
    # With the bell off, the message is all there is.
    ui.eval("ed.options.agent_notify = False\n_budget.budget().delivered.clear()")
    until(ui, lambda: value(ui, f"{C}.attention.ended is not None"))
    until(ui, lambda: held(ui) == [("kit<3>", "finished")])
    save(ui)
    until(ui, lambda: ui.message == "Scripted agent has ended its turn (alpha)")
    assert ui.model.bells == bells + 1


def test_the_end_of_a_build_is_a_boundary(ui: HeadlessUI, project: Path) -> None:
    sessions(ui, project, 1)
    # The hook of a build is run when its program has ended, with its status.
    ui.eval("_seen = []\n_hooks.build_ended.add(lambda w, s: _seen.append((w.name, s)))")
    bells = ui.model.bells
    finish(ui, A)
    ui.call("build.run", "exit 3")
    until(ui, lambda: value(ui, "_seen") == [("alpha", 3)])
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent has ended its turn (alpha)"


@pytest.fixture
def repo(project: Path) -> Path:
    """PROJECT as a git repository with one commit."""
    gitkit.run_git(project, "init", "-q", "-b", "main")
    gitkit.run_git(project, "add", ".")
    gitkit.run_git(project, "commit", "-q", "-m", "first")
    return project


def test_a_commit_is_a_boundary(repo: Path, ui: HeadlessUI) -> None:
    sessions(ui, repo, 1)
    # The hook of a commit is run when `git.commit` has made one, with the repository.
    ui.eval("_seen = []\n_hooks.git_committed.add(lambda r: _seen.append(r.top.name))")
    bells = ui.model.bells
    finish(ui, A)
    (repo / "notes.txt").write_text("changed\n")
    ui.call("git.stage", "notes.txt")
    gitkit.settled(ui, staged=[("notes.txt", "modified")])
    # A commit that is not made is no boundary.
    ui.call("git.commit", " ")
    assert ui.message == "A commit needs a message"
    ui.idle()
    assert value(ui, "_seen") == [] and held(ui) == [("kit", "finished")]
    assert ui.model.bells == bells
    ui.call("git.commit", "Change the notes")
    assert gitkit.run_git(repo, "log", "-1", "--format=%s").strip() == "Change the notes"
    assert value(ui, "_seen") == ["alpha"]
    until(ui, lambda: ui.model.bells == bells + 1)
    # The notice is said after the commit's own message, which is in `*messages*`.
    assert ui.message == "Scripted agent has ended its turn (alpha)"
    said = value(ui, "ed.messages[-2:]")
    assert said == ["Committed: Change the notes", "Scripted agent has ended its turn (alpha)"]


def test_a_save_that_the_user_did_not_ask_for_is_no_boundary(ui: HeadlessUI, project: Path) -> None:
    sessions(ui, project, 2)
    bells = ui.model.bells
    finish(ui, B)
    assert held(ui) == [("kit<2>", "finished")]
    # The agent of the first session edits the buffer with Rig's tool, which
    # saves it.  The user finished nothing.
    error, _ = toolkit.call(ui, "edit_buffer", path="notes.txt", old_text="hello", new_text="bye")
    assert not error and (project / "notes.txt").read_text() == "bye\n"
    ui.idle()
    assert held(ui) == [("kit<2>", "finished")] and ui.model.bells == bells
    # Nor is a save that code makes, with no command.
    ui.type("z")
    ui.eval("_f.focus.buffer.save()")
    ui.idle()
    assert held(ui) == [("kit<2>", "finished")] and ui.model.bells == bells
    # `files.save_as` is the user's, as `files.save` is.
    ui.call("files.save_as", str(project / "other.txt"))
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent has ended its turn (alpha)"


def test_the_timer_tries_again_while_no_frame_has_the_keyboard(
    ui: HeadlessUI, project: Path
) -> None:
    sessions(ui, project, 2)
    bells = ui.model.bells
    finish(ui, A)
    finish(ui, B)
    assert held(ui) == [("kit", "finished"), ("kit<2>", "finished")]
    ui.eval(f"ed.buffers.kill({B}.buffer)")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    # The time of the notices comes while no frame has the keyboard: nobody
    # is told, the notice of the session that is still there stays, and the
    # timer is set for a minute later.  The session that has gone is not
    # kept by its notice.
    ui.eval(
        "_last, ed.last_frame = ed.last_frame, None\n"
        "_budget._tick()\n"
        "_wait = _budget._timer().handle.when() - ed.loop.time()\n"
        "ed.last_frame = _last"
    )
    assert 59 < value(ui, "_wait") <= 60
    assert held(ui) == [("kit", "finished")] and ui.model.bells == bells
    # With a frame again, that timer delivers what is due.
    ui.eval(
        "_n = _budget.budget().held[0]\n"
        "_n.session.attention.looked -= 300\n"
        "_budget.budget().held[0] = _pure.Notice(_n.kind, _n.session, _n.at - 300, _n.text)\n"
        "_budget._tick()"
    )
    until(ui, lambda: ui.model.bells == bells + 1)
    assert ui.message == "Scripted agent has ended its turn (alpha)" and held(ui) == []
