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

from rig.agent import acp, attention, status
from rig.agent.attention import BLOCKED, FINISHED, Attention, Place, Row, Since, Waits
from rig.agent.transcript import Transcript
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


def tool(ident: str, title: str, kind: str, status: str, *files: str) -> acp.ToolCall:
    places = tuple(acp.Location(file) for file in files)
    return acp.ToolCall(ident, title, kind, status, locations=places)


OPTIONS = (acp.PermissionOption("yes", "Allow", "allow_once"),)


def test_what_a_conversation_gained_since_the_user_looked() -> None:
    transcript = Transcript("Kit")
    transcript.header(["Kit"])
    entries = transcript.entries
    assert attention.since(entries, 0) == Since()
    prompt = transcript.user("change two files")
    first = transcript.apply(tool("t1", "Edit a.py", "edit", "completed", "/p/a.py"))
    seen = transcript.serial
    # Nothing is after what was seen last.
    assert attention.since(entries, seen) == Since()
    # A user who never looked has seen nothing: the first entry is the prompt.
    assert attention.since(entries, 0) == Since(tools=1, files=1, first=prompt)
    second = transcript.apply(tool("t2", "Edit a.py again", "edit", "completed", "/p/a.py"))
    change = acp.Diff("/p/b.py", "new\n", "old\n")
    transcript.apply(acp.ToolCall("t3", "Edit b.py", "edit", "pending", (change,)))
    said = transcript.apply(acp.AgentMessageChunk(acp.Text("Both are changed.")))
    # One tool call names a file, and the change of the other names another.
    assert attention.since(entries, seen) == Since(tools=2, files=2, first=second)
    # A permission that is asked for a tool call is after what was seen,
    # though the tool call itself was seen.
    seen = transcript.serial
    transcript.ask(acp.ToolCallUpdate("t1"), OPTIONS)
    assert attention.since(entries, seen) == Since(questions=1, first=first)
    # So is the end of a turn, at the entry that was the last.
    seen = transcript.serial
    assert transcript.end_turn() is said
    assert attention.since(entries, seen) == Since(turns=1, first=said)
    # Two of the three tool calls name one file, which is counted once.
    assert attention.since(entries, 0) == Since(1, 3, 2, 1, prompt)
    # The plan is after every entry, and is not something that was not seen.
    transcript.apply(acp.Plan((acp.PlanEntry("One", status="completed"), acp.PlanEntry("Two"))))
    assert attention.since(entries, transcript.serial) == Since()
    # A second turn: what the first gained was seen, and is not counted again.
    seen = transcript.serial
    again = transcript.user("and a third")
    transcript.apply(tool("t4", "Read c.py", "read", "completed", "/p/c.py"))
    transcript.end_turn()
    assert attention.since(entries, seen) == Since(turns=1, tools=1, files=1, first=again)
    assert attention.since(entries, 0).turns == 2


def test_what_changed_since_in_words() -> None:
    assert Since().words() == ""
    assert Since(turns=2, tools=14, files=5).words() == "2 turns, 14 tools, 5 files"
    assert Since(turns=1, tools=1, files=1, questions=1).words() == (
        "1 turn, 1 tool, 1 file, 1 question"
    )
    assert Since(tools=2, questions=2).words() == "2 tools, 2 questions"


def test_the_tool_call_that_says_what_an_agent_does() -> None:
    transcript = Transcript("Kit")
    transcript.header(["Kit"])
    entries = transcript.entries
    assert attention.doing(entries) is None
    transcript.user("go")
    assert attention.doing(entries) is None  # the turn has used no tool
    done = transcript.apply(tool("t1", "Read a.py", "read", "completed"))
    assert attention.doing(entries) is done
    # A tool call that has not ended comes before a newer one that has.
    runs = transcript.apply(tool("t2", "Run the tests", "execute", "in_progress"))
    late = transcript.apply(tool("t3", "Read b.py", "read", "completed"))
    assert attention.doing(entries) is runs
    # The tool call that a request waits on comes before both.
    assert attention.doing(entries, done) is done
    transcript.apply(acp.ToolCallUpdate("t2", status="completed"))
    assert attention.doing(entries) is late
    # After the turn has ended it is still the last tool call of that turn.
    transcript.apply(acp.AgentMessageChunk(acp.Text("Done.")))
    transcript.end_turn()
    assert attention.doing(entries) is late
    # A note that is added between two turns leaves it so.
    transcript.note("Context compacted")
    assert attention.doing(entries) is late
    # A turn that uses no tool has none, whatever the turn before it used.
    transcript.user("thanks")
    transcript.apply(acp.AgentMessageChunk(acp.Text("Any time.")))
    assert attention.doing(entries) is None
    # A turn that was cancelled ends at the note that says so.
    transcript.end_turn()
    transcript.user("run them")
    ran = transcript.apply(tool("t4", "Run the tests", "execute", "cancelled"))
    transcript.note("stopped: cancelled", "warning")
    transcript.end_turn()
    assert attention.doing(entries) is ran
    transcript.user("never mind")
    assert attention.doing(entries) is None


def test_for_how_long_as_the_board_writes_it() -> None:
    said = [attention.age(seconds) for seconds in (0, 40.9, 60, 119, 3599, 3600, 86399, 200_000)]
    assert said == ["0s", "40s", "1m", "1m", "59m", "1h", "23h", "2d"]
    # When the text of a time changes next.
    assert attention.until_older(40.25) == 0.75
    assert attention.until_older(61) == 59
    assert attention.until_older(3600 + 1800) == 1800
    assert attention.age(61 + attention.until_older(61)) == "2m"


def test_the_lines_of_the_board() -> None:
    rows = [
        # A line that the user pinned, and one with a group.
        Row("claude", "rig", "needs you", BLOCKED, 125, "Run: git push origin main",
            "14 tools, 5 files", (3, 7), pinned=True),
        Row("codex<2>", "rig·alg-61", "needs you", BLOCKED, 40, "Edit rig/window.py",
            "2 tools, 1 file", group=2),
        Row("claude<3>", "notes", "done", FINISHED, 370, "Read notes.md", "1 turn, 9 tools",
            (5, 5), "after\n  lunch", pinned=True, group=9),
        # A session in a terminal says its state and since when, and no more.
        Row("claude", "site", "working", None, 60, "in the terminal panel"),
        # A session with no plan, and nothing new, that does not wait.
        Row("agy", "rig·alg-62", "idle"),
    ]  # fmt: skip
    wide = attention.widths(rows)
    assert [attention.line(row, wide) for row in rows] == [
        "*   ! claude     rig         needs you  2m  Run: git push origin main  14 tools, 5 files"
        "  3/7",
        "  2 ! codex<2>   rig·alg-61  needs you 40s  Edit rig/window.py         2 tools, 1 file",
        "* 9 + claude<3>  notes       done       6m  Read notes.md              1 turn, 9 tools  "
        "  5/5  after lunch",
        "      claude     site        working    1m  in the terminal panel",
        "      agy        rig·alg-62  idle",
    ]
    # One line is one line, whatever a tool call is called.
    long = Row("kit", "alpha", "working", now="Run: make\n  " + "x" * 80)
    said = attention.line(long, attention.widths([long]))
    assert "\n" not in said and said.endswith("…")
    assert len(said) == len("      kit  alpha  working   ") + attention.NOW_WIDTH


def test_the_first_line_of_the_board_counts_the_sessions() -> None:
    counts = {status.NEED: 2, status.DONE: 3, status.WORKING: 5, "idle": 0}
    assert attention.head(counts) == "Sessions: 2 need you, 3 done, 5 working."
    assert attention.head({status.NEED: 1, "idle": 4}) == "Sessions: 1 needs you, 4 idle."
    assert attention.head({status.NEED: 0}) == "No sessions."
    # A board that shows one group says so, and still counts every session.
    assert attention.head(counts, (2, 3)) == (
        "Sessions: 2 need you, 3 done, 5 working.  Group 2 only, 3 lines: 0 shows all."
    )
    assert attention.head(counts, (7, 1)).endswith("  Group 7 only, 1 line: 0 shows all.")


# The user's order of the board.  A session is a letter here, and `places`
# has what the user gave each.


def board(places: dict[str, Place], show: int | None = None) -> str:
    return "".join(attention.arranged(places, places.__getitem__, show))


def move(places: dict[str, Place], session: str, by: int, show: int | None = None) -> bool:
    """Move the line of SESSION as the board does: the sessions are numbered
    as the new order has them.  False if there is nowhere to move it."""
    found = attention.moved(places, places.__getitem__, session, by, show)
    for rank, other in enumerate(found or ()):
        places[other].rank = rank
    return found is not None


def test_a_line_moves_by_one_and_stops_at_either_end() -> None:
    places = {name: Place(rank) for rank, name in enumerate("abcd")}
    assert board(places) == "abcd"
    assert move(places, "c", -1) and board(places) == "acbd"
    assert move(places, "c", -1) and board(places) == "cabd"
    # At either end there is nowhere to go, and nothing changes.
    assert not move(places, "c", -1) and board(places) == "cabd"
    assert not move(places, "d", 1) and board(places) == "cabd"
    assert move(places, "c", 1) and board(places) == "acbd"
    # A session that has no line is not moved.
    assert attention.moved(places, places.__getitem__, "z", 1) is None


def test_the_order_is_the_users_whatever_is_given_first() -> None:
    # The places decide, and not the order in which the sessions are given:
    # the conversations are given before the terminal sessions.
    places = {"a": Place(2), "b": Place(0), "c": Place(1)}
    assert board(places) == "bca"
    # A new session has no place yet, and goes to the end.  Two new ones
    # stay as they were given.
    places |= {"x": Place(), "y": Place()}
    assert board(places) == "bcaxy"
    # A session that is closed leaves the others as they are.
    del places["c"]
    assert board(places) == "baxy"
    # A line can be moved past a new session, which then has a place too.
    assert move(places, "y", -1) and board(places) == "bayx"
    assert [places[name].rank for name in "bayx"] == [0, 1, 2, 3]


def test_pinned_lines_are_first_in_the_users_order() -> None:
    places = {name: Place(rank) for rank, name in enumerate("abcd")}
    places["c"].pinned = True
    assert board(places) == "cabd"
    places["b"].pinned = True
    assert board(places) == "bcad"
    # A pinned line moves among the pinned ones, and no further.
    assert move(places, "c", -1) and board(places) == "cbad"
    assert not move(places, "c", -1) and not move(places, "b", 1)
    # A line that is not pinned does not pass a pinned one.
    assert not move(places, "a", -1) and board(places) == "cbad"
    assert move(places, "a", 1) and board(places) == "cbda"
    # A line that is freed is where the user's order has it.
    places["c"].pinned = False
    assert board(places) == "bcda"


def test_a_group_that_is_shown_has_its_lines_only() -> None:
    places = {name: Place(rank) for rank, name in enumerate("abcde")}
    for name in "ace":
        places[name].group = 2
    places["e"].pinned = True
    assert board(places, 2) == "eac" and board(places, 3) == "" and board(places) == "eabcd"
    # A move is by one line of those that are shown.  The line passes the
    # line between the two that is hidden, and no other line moves.
    assert move(places, "c", -1, 2) and board(places, 2) == "eca"
    assert board(places) == "ecabd"
    assert not move(places, "c", -1, 2)  # the line above it is pinned
    assert move(places, "c", 1, 2) and board(places) == "eacbd"
    # A session of another group has no line to move.
    assert not move(places, "b", 1, 2)


def test_what_the_session_file_keeps_of_a_place() -> None:
    assert Place().kept() == {}
    mine = Place(3, True, "after lunch", 4)
    assert mine.kept() == {"place": 3, "pin": True, "note": "after lunch", "group": 4}
    assert Place.of(mine.kept()) == mine
    assert Place.of({"agent": "kit", "place": 0}) == Place(0)
    # The file may hold anything: what is not of the right kind is passed over.
    wrong = {"place": "2", "pin": "yes", "note": 5, "group": 12}
    assert Place.of(wrong) == Place()
    assert Place.of({"place": True, "group": 0, "note": "two\n lines"}) == Place(note="two lines")
    # True is a whole number to Python, and it is no group and no place.
    assert Place.of({"place": True, "group": True}) == Place()
    assert Place.of({"group": True}).group is None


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
    # The board that the item links to says which sessions it counts.
    ui.call("agent.list")
    listed = value(ui, "ed.buffers.get('*agents*').text").splitlines()
    # The request of the first rang the bell: it was not on screen.
    assert listed[0] == "Sessions: 2 need you, 1 done.  Interruptions in the last hour: 1."
    assert [line.split()[:3] for line in listed[2:]] == [
        ["!", "kit", "alpha"],
        ["+", "kit<2>", "alpha"],
        ["!", "kit<3>", "beta"],
    ]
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
        ("interrupted", "kit", 0),  # it arrived off screen, and the bell is of no one request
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


def test_a_turn_that_ends_after_its_frame_went_was_not_seen(
    engine: Any, ui: HeadlessUI, project: Path
) -> None:
    start(ui, project)
    with HeadlessUI(engine, rows=24, cols=90, attach=kit.WORKBENCH) as second:
        # The second frame shows the conversation and has the keyboard, and
        # the first shows a file.
        second.call("agent.show", "kit")
        ui.call("files.find", str(project / "notes.txt"))
        ui.call("delete_other_windows")
        second.client.notify("input.focus", True)
        second.idle()
        send_from(ui, "ask", A)
        wait_for(ui, "asking", A)
        assert value(ui, f"ed.last_frame.id == {second.frame_id}")
        assert value(ui, f"{A}.attention.serial == {A}.transcript.serial")
        # That frame goes, and nothing says so to whoever notes the looks.
        ui.eval(f"ed.frames[{second.frame_id}].delete()")
        assert value(ui, f"{second.frame_id} not in ed.frames")
        # The request is answered from the frame that is left, and the turn
        # ends where nobody sees it.
        ui.eval(f"{A}.answer({A}.waiting()[0], 'allow')")
        until(ui, lambda: value(ui, f"{A}.attention.ended is not None"))
        assert queued(ui) == [("kit", "finished")]
        assert value(ui, f"{A}.attention.serial < {A}.transcript.serial")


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
