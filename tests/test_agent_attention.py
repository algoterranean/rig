"""What a session keeps of the user's attention, and the queue of the sessions
that wait (doc/SUPERVISION.md 4 and 5).  The first tests are of the pure
parts of `rig/agent/attention.py`.  The others drive scripted sessions in two
projects under `HeadlessUI`, with the helpers of `tests/test_agent.py`."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_agent as kit
from test_agent import send_from, start, state, until, value, wait_for

from rig.agent import attention, status
from rig.agent.attention import BLOCKED, FINISHED, Attention, Waits
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

A, B, C = (f"_agent.sessions()[{index}]" for index in range(3))
NEXT = ("C-c", "i", "a")


# -- the pure parts --------------------------------------------------------------------


def test_what_counts_as_waiting() -> None:
    mine = Attention()
    # A session in which nothing has happened does not wait.
    assert mine.waits() is None
    # A question of its agent's blocks it since the question arrived.
    assert mine.waits(asked=5.0) == Waits(BLOCKED, 5.0, asks=True)
    # So does a sign-in or an agent that stopped, which asks nothing.  The
    # earlier of the two counts.
    mine.blocked = 3.0
    assert mine.waits() == Waits(BLOCKED, 3.0, asks=False)
    assert mine.waits(asked=5.0) == Waits(BLOCKED, 3.0, asks=True)
    assert mine.waits(asked=1.0) == Waits(BLOCKED, 1.0, asks=True)
    # A turn that ended is finished until the user looks, and not before one ends.
    mine.blocked = None
    mine.ended = 10.0
    assert mine.waits() == Waits(FINISHED, 10.0)
    mine.look(9.0)
    assert mine.waits() == Waits(FINISHED, 10.0)
    mine.look(10.0)  # it ended on screen
    assert mine.waits() is None
    mine.ended = 12.0
    assert mine.waits() == Waits(FINISHED, 12.0)
    # A session that is blocked is not also finished.
    assert mine.waits(asked=11.0) == Waits(BLOCKED, 11.0, asks=True)


def test_looking_keeps_the_time_the_entry_and_the_requests_that_were_seen() -> None:
    mine = Attention()
    assert (mine.looked, mine.serial) == (None, 0)
    mine.requests = 2
    # Both requests are seen for the first time, and neither is the next time.
    assert mine.look(4.0, serial=7) == 0
    assert (mine.looked, mine.serial, mine.seen) == (4.0, 7, 2)
    assert mine.look(5.0, serial=9) == 2
    mine.requests = 3
    assert mine.look(6.0, serial=9) == 2 and mine.seen == 3


def test_the_order_of_the_queue() -> None:
    found = [
        ("done early", Waits(FINISHED, 1.0)),
        ("stopped late", Waits(BLOCKED, 7.0)),
        ("idle", None),
        ("asked late", Waits(BLOCKED, 9.0, asks=True)),
        ("done late", Waits(FINISHED, 8.0)),
        ("stopped first of all", Waits(BLOCKED, 0.5)),
        ("asked early", Waits(BLOCKED, 2.0, asks=True)),
        ("asked with it", Waits(BLOCKED, 2.0, asks=True)),
    ]
    # The sessions that ask come first, the one that has waited longest at
    # the front.  The other blocked sessions follow, however long they have
    # been blocked, and then the finished ones.  A tie keeps the order given.
    assert [name for name, _ in attention.queue(found)] == [
        "asked early",
        "asked with it",
        "asked late",
        "stopped first of all",
        "stopped late",
        "done early",
        "done late",
    ]
    assert attention.queue([("idle", None)]) == []


def test_stepping_through_the_queue_from_a_session() -> None:
    a, b, c = object(), object(), object()
    order = [a, b, c]
    # From a session that is not in the queue, the whole queue.
    assert attention.after(order, None) == order
    assert attention.after(order, object()) == order
    # From one that is, what follows it and then what precedes it.
    assert attention.after(order, a) == [b, c]
    assert attention.after(order, b) == [c, a]
    assert attention.after(order, c) == [a, b]
    assert attention.after([a], a) == []


def test_the_record_is_a_ring() -> None:
    record = attention.Record(size=3)
    for number in range(5):
        record.add(attention.ARRIVED, float(number), "kit", number)
    assert len(record) == 3
    assert [event.request for event in record.events()] == [2, 3, 4]
    assert record.events()[0] == attention.Event(attention.ARRIVED, 2.0, "kit", 2)
    assert attention.Record()._events.maxlen == 1000  # pyright: ignore[reportPrivateUsage]


def test_the_keys_for_agents_are_not_cut_short_by_the_debuggers() -> None:
    import rig.std  # which binds the keys  # noqa: F401
    from rig.debug.ui import DebugBufferMode, DebugMode
    from rig.keymap import Keymap, global_map

    names = {
        "a": "agent.next_waiting",
        "l": "agent.list",
        "n": "agent.new",
        "s": "agent.show",
        "v": "agent.review",
        "y": "agent.answer",
    }
    assert {key: global_map.lookup(["C-c", "i", key]) for key in names} == names
    # While the debugger has paused, its keymap is asked before every
    # other.  A key of its own that began one of these would end the
    # sequence early, and the last key would then be a command of its own:
    # in a conversation `a` allows a request.
    for mode in (DebugMode, DebugBufferMode):
        keys = mode.keymap
        assert isinstance(keys, Keymap)
        assert keys.lookup(["C-c"]) is not None  # it has keys that begin so
        assert keys.lookup(["C-c", "i"]) is None


def test_the_summary_leaves_out_a_count_that_is_zero() -> None:
    counts = {status.NEED: 2, status.DONE: 3, status.WORKING: 5}
    assert status.summary(counts) == "◆ 2 need you · 3 done · 5 working"
    assert status.summary({status.NEED: 1, status.WORKING: 4}) == "◆ 1 needs you · 4 working"
    assert status.summary({status.DONE: 1, status.NEED: 0}) == "◆ 1 done"


# -- scripted sessions in two projects -------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh"}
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
            "from rig.std import agent_attention as _attention\n"
            # Two sessions in one directory that is not a repository: nothing is asked.
            "ed.options.agent_worktree = 'never'"
        )
        session.call("project.add", str(project))
        yield session


def left(ui: HeadlessUI) -> list[str]:
    ui.idle()
    return [item["text"] for item in ui.model.status[0] if item["text"].startswith("◆")]


def queued(ui: HeadlessUI) -> list[tuple[str, str]]:
    """The queue: the label of each session, and how it waits."""
    return value(ui, "[(s.label, w.kind) for s, w in _attention.queue()]")


def here(ui: HeadlessUI) -> tuple[str, str | None]:
    """The project that the frame shows, and the label of the session whose
    conversation or input cell has the keyboard."""
    return value(
        ui,
        "(_f.workspace.name, getattr(_agent.session_of(_f.focus.buffer), 'label', None))",
    )


def at_request(ui: HeadlessUI, session: str) -> bool:
    """Whether the conversation of SESSION has the keyboard, with the cursor
    at the tool call that its oldest request is about."""
    return value(
        ui,
        f"_f.focus.buffer is {session}.buffer and "
        f"_f.focus.cursor.pos == {session}.place_of({session}.waiting()[0].entry)",
    )


def test_one_key_goes_to_the_session_that_has_waited_longest(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    other = kit.make_project(tmp_path, "beta")
    # Two sessions in alpha and one in beta, which is the project on screen.
    start(ui, project)
    ui.call("agent.new", "kit")
    wait_for(ui, "idle", B)
    # The window of the second is closed, so that alpha shows the first alone.
    kit.in_conversation(ui, B)
    ui.call("delete_window")
    assert value(ui, f"_agent._on_screen({A}, _f) and not _agent._on_screen({B}, _f)")
    ui.call("project.add", str(other))
    start(ui, other)
    assert value(ui, "[s.label for s in _agent.sessions()]") == ["kit", "kit<2>", "kit<3>"]
    assert queued(ui) == [] and left(ui) == []
    # The first of alpha asks, the second ends a turn that nobody sees, and
    # then the one of beta asks, in a conversation that is on screen.
    send_from(ui, "ask", A)
    wait_for(ui, "asking", A)
    send_from(ui, "say done", B)
    until(ui, lambda: value(ui, f"{B}.attention.ended is not None"))
    send_from(ui, "ask", C)
    wait_for(ui, "asking", C)
    # Blocked sessions come first, the oldest at the front, and the finished one follows.
    assert queued(ui) == [("kit", "blocked"), ("kit<3>", "blocked"), ("kit<2>", "finished")]
    # Sessions of another project are not idle, so one item counts them all.
    assert left(ui) == ["◆ 2 need you · 1 done"]
    # The list that the item links to says which sessions it counts.
    ui.call("agent.list")
    assert value(ui, "ed.buffers.get('*agents*').text") == (
        "kit     alpha  asking  needs you\n"
        "kit<2>  alpha  idle    done\n"
        "kit<3>  beta   asking  needs you\n"
    )
    ui.keys("q")
    index = [item["text"] for item in ui.model.status[0]].index(left(ui)[0])
    assert ui.model.status[0][index]["command"] == "agent.list"
    # From an ordinary buffer of beta, the key shows the oldest request, which
    # is in alpha, with the cursor at it.
    ui.call("files.find", str(other / "notes.txt"))
    assert here(ui) == ("beta", None)
    ui.keys(*NEXT)
    assert here(ui) == ("alpha", "kit") and at_request(ui, A)
    assert ui.message == "Scripted agent asks: Edit notes.txt"
    # A second press goes to the next, which is back in beta.
    ui.keys(*NEXT)
    assert here(ui) == ("beta", "kit<3>") and at_request(ui, C)
    # The finished session follows the blocked ones.  It is shown as
    # `agent.show` shows it, and once it has been looked at it waits no longer.
    ui.keys(*NEXT)
    assert here(ui) == ("alpha", "kit<2>")
    assert value(ui, f"_f.focus is {B}.cell.view")
    assert queued(ui) == [("kit", "blocked"), ("kit<3>", "blocked")]
    assert value(ui, f"{B}.attention.serial == {B}.transcript.serial > 0")
    # From a session that does not wait, the key goes to the front again.
    # The request is answered where it is shown: four keys from anywhere.
    ui.keys(*NEXT)
    assert here(ui) == ("alpha", "kit") and at_request(ui, A)
    ui.keys("a")
    wait_for(ui, "idle", A)
    assert "The answer was allow." in kit.text(ui, A)
    # Its turn ended on screen, so it is not finished.
    assert queued(ui) == [("kit<3>", "blocked")]
    # One session of another project still waits.
    assert left(ui) == ["◆ 1 needs you"]
    ui.keys(*NEXT)
    assert here(ui) == ("beta", "kit<3>") and at_request(ui, C)
    assert left(ui) == ["◆ kit<3>: needs you"]
    # From the only session that waits there is nowhere else to go.
    ui.keys(*NEXT)
    assert here(ui) == ("beta", "kit<3>") and at_request(ui, C)
    assert ui.message == "Scripted agent is the only session that waits"
    ui.keys("r")
    wait_for(ui, "idle", C)
    assert queued(ui) == [] and left(ui) == []
    ui.keys(*NEXT)
    assert ui.message == "No session with an agent waits for you"
    # The record has what happened to each request, in order.
    events = value(ui, "[(e.kind, e.session, e.request) for e in _attention.record().events()]")
    assert events == [
        ("arrived", "kit", 1),
        ("arrived", "kit<3>", 1),
        ("looked", "kit<3>", 1),  # it arrived on screen
        ("looked", "kit", 1),
        ("answered", "kit", 1),
        ("answered", "kit<3>", 1),
    ]
    times = value(ui, "[e.at for e in _attention.record().events()]")
    assert times == sorted(times)


def test_a_form_stays_open_when_the_key_goes_to_its_session(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    other = kit.make_project(tmp_path, "beta")
    start(ui, project)
    ui.call("agent.new", "kit")
    wait_for(ui, "idle", B)
    ui.call("project.add", str(other))
    # The first session of alpha has a form filled in.  It is asked in the
    # prompt area of the frame that has the keyboard, which shows beta.
    send_from(ui, "form", A)
    until(ui, lambda: "Branch name" in ui.prompt_label())
    assert queued(ui) == [("kit", "blocked")] and left(ui) == ["◆ 1 needs you"]

    def open_form() -> bool:
        return "Branch name" in ui.prompt_label() and value(ui, f"len({A}._forms)") == 1

    # From a window, the key gives the keyboard to the form's prompt.  No
    # project is switched to, which would close the prompt and leave the form.
    ui.eval("_f.focus_view(_f.window)")
    ui.keys(*NEXT)
    assert value(ui, "(_f.workspace.name, _f.focus is _f.prompts[-1].view)") == ("beta", True)
    assert open_form() and ui.message == "Scripted agent asks for a form, in the prompt area"
    # Another session of alpha asks.  Going to it would close the form, so
    # the key says so and goes nowhere.
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    assert queued(ui) == [("kit", "blocked"), ("kit<2>", "blocked")]
    ui.keys(*NEXT)
    assert "asks for a form in the prompt area, which going to alpha would close" in ui.message
    assert value(ui, "_f.workspace.name") == "beta" and open_form()
    # Once the form is left, the key goes to the request.
    ui.keys("C-g")
    until(ui, lambda: value(ui, f"len({A}._forms)") == 0)
    ui.keys(*NEXT)
    assert here(ui) == ("alpha", "kit<2>") and at_request(ui, B)


def test_a_form_in_another_frame_does_not_stop_the_key(
    engine: Any, ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    ui.call("agent.new", "kit")
    wait_for(ui, "idle", B)
    with HeadlessUI(engine, rows=24, cols=90, attach=kit.WORKBENCH) as second:
        # The form of the first session is asked in the frame that had the
        # keyboard last, which is the second one.
        ui.eval(f"ed.last_frame = ed.frames[{second.frame_id}]")
        send_from(ui, "form", A)
        until(second, lambda: "Branch name" in second.prompt_label())
        assert queued(ui) == [("kit", "blocked")]
        # From the first frame the form cannot be answered, and the key says where it is.
        ui.keys(*NEXT)
        assert ui.message == ("Scripted agent asks for a form, in the prompt area of another frame")
        # A session that asks later is reached all the same, at each press.
        send_from(ui, "ask", B)
        wait_for(ui, "asking", B)
        assert queued(ui) == [("kit", "blocked"), ("kit<2>", "blocked")]
        ui.call("files.find", str(project / "notes.txt"))
        ui.keys(*NEXT)
        assert here(ui) == ("alpha", "kit<2>") and at_request(ui, B)
        ui.call("files.find", str(project / "notes.txt"))
        ui.keys(*NEXT)
        assert here(ui) == ("alpha", "kit<2>") and at_request(ui, B)
        # From that session there is nowhere else to go, and the message
        # does not say that it is the only one that waits.
        ui.keys(*NEXT)
        assert here(ui) == ("alpha", "kit<2>") and at_request(ui, B)
        assert ui.message == ("Scripted agent asks for a form, in the prompt area of another frame")
        # The form is open still, in the frame in which it was asked.
        assert "Branch name" in second.prompt_label() and value(ui, f"len({A}._forms)") == 1
        second.keys("C-g")
        until(ui, lambda: value(ui, f"len({A}._forms)") == 0)


def test_a_turn_that_ends_off_screen_is_done_until_it_is_looked_at(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    # A turn that ends on screen leaves nothing to look at.
    send_from(ui, "say one")
    until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
    assert state(ui, A) == "idle" and queued(ui) == [] and left(ui) == []
    # While a turn runs, nothing has ended.
    ui.call("files.find", str(project / "notes.txt"))
    ui.call("delete_other_windows")
    assert value(ui, f"not _agent._on_screen({A}, _f)")
    send_from(ui, "wait", A)
    wait_for(ui, "working", A)
    assert value(ui, f"{A}.attention.ended") is None
    assert left(ui) == ["◆ kit: working"] and queued(ui) == []
    # It ends where nobody sees it: the session is finished, and its item says so.
    ui.eval(f"{A}.cancel()")
    wait_for(ui, "idle", A)
    assert queued(ui) == [("kit", "finished")]
    assert left(ui) == ["◆ kit: done"]
    # A sign-in between two turns blocks the session, and it is finished
    # still when the sign-in is done.
    ui.eval(f"{A}._set_state('signed_out')")
    assert queued(ui) == [("kit", "blocked")] and left(ui) == ["◆ kit: sign in"]
    ui.eval(f"{A}._set_state('idle')")
    assert queued(ui) == [("kit", "finished")] and left(ui) == ["◆ kit: done"]
    # So it is after a permission request that came while no turn ran.
    ui.eval(f"{A}._set_state('asking')")
    ui.eval(f"{A}._set_state('idle')")
    assert queued(ui) == [("kit", "finished")] and left(ui) == ["◆ kit: done"]
    seen = value(ui, f"{A}.attention.serial")
    assert seen < value(ui, f"{A}.transcript.serial")
    # A click on the item shows the conversation, which is then looked at.
    index = [item["text"] for item in ui.model.status[0]].index("◆ kit: done")
    ui.client.notify("ui.status", "left", index)
    until(ui, lambda: left(ui) == [])
    assert queued(ui) == []
    assert value(ui, f"{A}.attention.serial == {A}.transcript.serial")


def test_what_code_shows_and_takes_away_in_one_step_is_not_looked_at(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    ui.call("files.find", str(project / "notes.txt"))
    ui.call("delete_other_windows")
    send_from(ui, "say done", A)
    until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
    assert queued(ui) == [("kit", "finished")]
    # One step of code shows the conversation, which runs `window_changed`,
    # and removes its window before the loop runs again.  No frontend drew
    # it, so nobody looked at it.
    ui.eval(
        f"_shown = ed.show({A}.buffer, 'agent', focus=True)\n"
        f"_was = _agent._on_screen({A}, _f)\n"
        f"_f.delete_window(next(w for w in _f.windows() if w.buffer is {A}.buffer))"
    )
    assert value(ui, f"(_was, _agent._on_screen({A}, _f))") == (True, False)
    assert queued(ui) == [("kit", "finished")] and left(ui) == ["◆ kit: done"]
    # Shown and left on screen, it is looked at.
    ui.eval(f"_shown = ed.show({A}.buffer, 'agent', focus=True)")
    until(ui, lambda: queued(ui) == [])


def test_a_frame_that_gains_the_keyboard_looks_at_what_it_shows(
    engine: Any, ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    with HeadlessUI(engine, rows=24, cols=90, attach=kit.WORKBENCH) as second:
        # The second frame shows the conversation, and the first does not.
        second.call("agent.show", "kit")
        ui.call("files.find", str(project / "notes.txt"))
        ui.call("delete_other_windows")
        shown = (
            f"[_agent._on_screen({A}, ed.frames[i]) for i in ({ui.frame_id}, {second.frame_id})]"
        )
        assert value(ui, shown) == [False, True]
        # A turn ends while the first frame has the keyboard: nobody looked.
        ui.client.notify("input.focus", True)
        ui.idle()
        send_from(ui, "say done", A)
        until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
        assert value(ui, f"ed.last_frame.id == {ui.frame_id}")
        assert queued(ui) == [("kit", "finished")]
        # The user goes to the window of the second frame, with no key and no click in it.
        second.client.notify("input.focus", True)
        until(ui, lambda: queued(ui) == [])


def test_a_request_that_goes_with_its_turn_was_dropped(ui: HeadlessUI, project: Path) -> None:
    start(ui, project)
    send_from(ui, "ask")
    wait_for(ui, "asking")
    asked = value(ui, f"{A}.waiting()[0].arrived")
    assert value(ui, f"tuple({A}.waits())") == (BLOCKED, asked, True)
    ui.eval(f"{A}.cancel()")
    wait_for(ui, "idle")
    kinds = value(ui, "[(e.kind, e.request) for e in _attention.record().events()]")
    assert kinds == [("arrived", 1), ("looked", 1), ("dropped", 1)]
    # An agent that stopped blocks its session from the moment it stopped.
    send_from(ui, "die")
    wait_for(ui, "failed")
    assert queued(ui) == [("kit", "blocked")] and left(ui) == ["◆ kit: stopped"]
    assert value(ui, f"tuple({A}.waits())[1:] == ({A}.attention.blocked, False)")


def test_a_request_comes_before_a_session_that_stopped_earlier(
    ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    send_from(ui, "die")
    wait_for(ui, "failed")
    ui.call("agent.new", "kit")
    wait_for(ui, "idle", B)
    send_from(ui, "ask", B)
    wait_for(ui, "asking", B)
    # The stopped session has been blocked for longer, and the request is at the front.
    assert value(ui, f"{A}.waits().since < {B}.waits().since")
    assert queued(ui) == [("kit<2>", "blocked"), ("kit", "blocked")]
    # So the key goes from an ordinary buffer to the request, and then to
    # the session that stopped, which is shown as `agent.show` shows it.
    ui.call("files.find", str(project / "notes.txt"))
    ui.keys(*NEXT)
    assert here(ui) == ("alpha", "kit<2>") and at_request(ui, B)
    ui.keys(*NEXT)
    assert here(ui) == ("alpha", "kit")
    # Looking at a stopped session does not take it from the queue.
    assert queued(ui) == [("kit<2>", "blocked"), ("kit", "blocked")]
