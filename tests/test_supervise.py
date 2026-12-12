"""The measurement of the supervision of many sessions (doc/SUPERVISION.md
11): the script `busy` of the scripted agent, the numbers of a rehearsal,
which `rig/agent/measure.py` makes from a record of events, the counts of
`rig.tools.supervise`, and the commands `agent.rehearse` and
`agent.rehearse_report` under `HeadlessUI`."""

from __future__ import annotations

import itertools
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import acpkit
import pytest
import test_agent as kit
from test_agent import until, value

from rig.agent import measure
from rig.agent.attention import ANSWERED, ARRIVED, DROPPED, EVENTS, INTERRUPTED, LOOKED, Event
from rig.agent.review import Record
from rig.std import agent_rehearse
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.tools import supervise

NEXT = ("C-c", "i", "a")

# -- the script `busy` -----------------------------------------------------------------


def steps(seed: int, count: int) -> list[acpkit.Step]:
    return list(itertools.islice(acpkit.busy_steps(seed), count))


def test_a_seed_fixes_what_a_busy_agent_does() -> None:
    assert steps(7, 200) == steps(7, 200)
    assert steps(7, 200) != steps(8, 200)
    # The first steps of one seed, so that a change to the script shows.
    assert steps(1, 3) == [
        acpkit.Step(3.34, "say", "That went as expected."),
        acpkit.Step(6.95, "run", "pytest -q"),
        acpkit.Step(2.94, "read", "busy-1-4.txt"),
    ]


def test_a_busy_agent_does_everything_that_an_agent_at_work_does() -> None:
    found = steps(3, 2000)
    assert {step.kind for step in found} == {"read", "run", "edit", "say", "end"}
    assert all(acpkit.BUSY_SHORTEST <= step.seconds <= acpkit.BUSY_LONGEST for step in found)
    # Only a command and an edit ask, and most of them do not.
    asking = [step for step in found if step.asks]
    assert asking and {step.kind for step in asking} == {"run", "edit"}
    assert len(asking) < len(found) / 10
    # It edits a few files of its own, in its working directory.
    edited = {step.name for step in found if step.kind == "edit"}
    assert edited == {f"busy-3-{number}.txt" for number in range(1, acpkit.BUSY_FILES + 1)}
    # A turn has some steps before it ends.
    since = 0
    for step in found:
        if step.kind == "end":
            assert since >= acpkit.BUSY_FIRST
        since = 0 if step.kind == "end" else since + 1


def test_a_busy_agent_does_not_ask_after_a_cancel(capsys: pytest.CaptureFixture[str]) -> None:
    # The cancel arrived while the step before this one ended.  The client
    # answers only the requests that wait when it cancels, so a request
    # that is sent after it would wait for a person.
    agent = acpkit.Agent()
    agent._kept.append({"jsonrpc": "2.0", "method": "session/cancel", "params": {}})
    step = acpkit.Step(5.0, "run", "git push", asks=True)
    assert acpkit._busy_step(agent, step) == "cancelled"
    assert capsys.readouterr().out == "" and agent._kept == []


def test_when_a_busy_agent_waits_for_the_user() -> None:
    waits = acpkit.busy_waits(1, 4)
    assert waits == [
        (29.39, "ask", "make build"),
        (344.15, "end", ""),
        (445.84, "end", ""),
        (471.87, "end", ""),
    ]
    # A request comes before the work of its step, and the end of a turn after it.
    worked = 0.0
    for step in acpkit.busy_steps(1):
        if step.asks:
            break
        worked += step.seconds
    assert round(worked, 2) == waits[0][0]


# -- the numbers -----------------------------------------------------------------------


def test_the_median_and_the_ninth_decile() -> None:
    assert measure.quantile([], 0.5) is None
    assert measure.quantile([4.0], 0.5) == 4.0 and measure.quantile([4.0], 0.9) == 4.0
    assert measure.quantile([3.0, 1.0, 2.0], 0.5) == 2.0
    assert measure.quantile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    values = [float(number) for number in range(1, 12)]  # 1 to 11
    assert measure.quantile(values, 0.9) == 10.0
    assert measure.Spread.of(values) == measure.Spread(11, 6.0, 10.0)
    assert measure.Spread.of([]) == measure.Spread(0, None, None)


def event(kind: str, at: float, session: str = "", request: int = 0, notices: int = 0) -> Event:
    return Event(kind, at, session, request, notices)


RECORD = [
    event(ARRIVED, 10.0, "a", 1),
    event(INTERRUPTED, 10.0, "a", notices=1),
    event(ARRIVED, 12.0, "b", 1),
    event(LOOKED, 12.01, "b", 1),  # it arrived on screen
    event(LOOKED, 14.0, "a", 1),
    event(LOOKED, 15.0, "a", 1),  # a second look is not the time to reach it
    event(ANSWERED, 16.0, "a", 1),
    event(ANSWERED, 22.0, "b", 1),
    event(ARRIVED, 30.0, "a", 2),
    event(DROPPED, 31.0, "a", 2),  # its turn was cancelled
    event(ARRIVED, 40.0, "c", 1),
    event(INTERRUPTED, 70.0, notices=3),
    event(LOOKED, 100.0, "c", 1),
    event(ARRIVED, 110.0, "b", 2),
]


def test_what_became_of_each_request() -> None:
    found = measure.requests(RECORD)
    assert found.arrived == 5 and found.dropped == 1 and found.waiting == 2
    assert [round(seconds, 2) for seconds in found.looked] == [0.01, 4.0, 60.0]
    assert found.answered == [6.0, 10.0]
    assert found.on_screen == 1
    # What happens to a request that never arrived in the record is passed over.
    assert measure.requests([event(ANSWERED, 1.0, "a", 1)]) == measure.Requests()


def test_a_label_that_a_new_session_took_is_a_new_request() -> None:
    found = measure.requests(
        [
            event(ARRIVED, 1.0, "a", 1),
            event(DROPPED, 2.0, "a", 1),
            event(ARRIVED, 5.0, "a", 1),
            event(ANSWERED, 9.0, "a", 1),
        ]
    )
    assert found.arrived == 2 and found.dropped == 1 and found.answered == [4.0]


def numbers(**fields: Any) -> measure.Numbers:
    given: dict[str, Any] = {
        "labels": ["a", "b", "c"],
        "start": 0.0,
        "end": 600.0,
        "projects": 3,
        "when": "boundary",
        **fields,
    }
    return measure.numbers(RECORD, [Record(1, 4, 1), Record(2, 6, 2)], **given)


def test_the_numbers_of_a_rehearsal() -> None:
    found = numbers()
    assert (found.sessions, found.projects, found.seconds) == (3, 3, 600.0)
    assert found.requests.arrived == 5
    assert (found.interruptions, found.notices, found.in_an_hour) == (2, 4, 12.0)
    assert (found.changed, found.opened, found.unopened) == (10, 3, 0.7)
    assert not found.lost


def test_only_the_rehearsal_is_counted() -> None:
    # A request of another session is left out, and so is what came
    # before the rehearsal or after it.
    found = numbers(labels=["a"], start=11.0, end=50.0)
    assert found.requests.arrived == 1 and found.requests.dropped == 1
    # An interruption counts whichever session caused it.
    assert numbers(labels=["b"]).interruptions == 2
    assert numbers(start=11.0).interruptions == 1
    assert numbers(end=0.0).in_an_hour is None


def test_a_record_that_is_full_says_that_events_were_lost() -> None:
    full = [event(ARRIVED, 100.0 + index, "a", index) for index in range(EVENTS)]
    given: dict[str, Any] = {"labels": ["a"], "end": 5000.0, "projects": 1, "when": "at_once"}
    assert measure.numbers(full, [], start=50.0, **given).lost
    assert not measure.numbers(full, [], start=100.0, **given).lost
    assert not measure.numbers(full[1:], [], start=50.0, **given).lost
    assert "no longer in it" in measure.report(measure.numbers(full, [], start=50.0, **given))[-1]


def test_the_report_of_a_rehearsal() -> None:
    assert measure.report(numbers()) == [
        "Rehearsal: 3 sessions in 3 projects, with agent_notify_when at boundary.",
        "It ran for 10 min 00 s.",
        "",
        "Requests: 5 arrived, 2 answered, 1 dropped, 2 not answered at the end.",
        "1 of them was on screen when it arrived.",
        "",
        "                                         Requests  Median  Ninth decile",
        "From a request to a look at its session         3   4.0 s        48.8 s",
        "From a request to its answer                    2   8.0 s         9.6 s",
        "",
        "Interruptions: 2, which is 12 in an hour. They delivered 4 notices.",
        "Changes: 10 files changed in the turns that a later turn followed, and the "
        "comparison of 3 was opened. 70% were accepted without one (doc/ACP.md 27.8).",
    ]
    quiet = measure.numbers([], [], labels=["a"], start=0.0, end=90.0, projects=1, when="at_once")
    assert measure.report(quiet, over=False) == [
        "Rehearsal: 1 session in 1 project, with agent_notify_when at at_once.",
        "It has run for 1 min 30 s, and goes on.",
        "",
        "Requests: 0 arrived, 0 answered, 0 dropped, 0 not answered at the end.",
        "",
        "                                         Requests  Median  Ninth decile",
        "From a request to a look at its session         0       -             -",
        "From a request to its answer                    0       -             -",
        "",
        "Interruptions: none.",
        "Changes: no file changed in a turn that a later turn followed.",
    ]


def test_a_time_as_the_report_writes_it() -> None:
    assert [measure.span(seconds) for seconds in (None, 0.0, 4.25, 59.9, 59.96, 125.4)] == [
        "-",
        "0.0 s",
        "4.2 s",
        "59.9 s",
        "1 min 00 s",
        "2 min 05 s",
    ]


def test_a_rehearsal_has_several_projects_and_a_seed_for_each_session() -> None:
    assert [measure.projects(count) for count in (1, 2, 3, 10, 30, 60)] == [
        1,
        2,
        3,
        3,
        6,
        12,
    ]
    seeds = [agent_rehearse.seed_of(seed, index) for seed in (1, 2) for index in range(30)]
    assert len(set(seeds)) == 60


# -- the counts ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("sessions", "when"),
    [(sessions, when) for sessions in supervise.SESSIONS for when in supervise.WHEN],
)
def test_the_keys_to_a_request_do_not_grow_with_the_sessions(sessions: int, when: str) -> None:
    kit_file = measure.scripted_agent()
    assert kit_file is not None
    found = supervise.count(sessions, when, kit_file)
    asking, done = found["asking"], found["done"]
    assert asking == (sessions + 2) // 3 and asking + done + found["working"] == sessions
    # Going to the request that has waited longest and allowing it is four
    # keys from an ordinary buffer, and so is answering it in the prompt
    # area, however many sessions there are (section 5).
    assert found["keys"]["queue"] == [4] * asking
    assert found["keys"]["prompt"] == [4] * asking
    # On the board it is four when the cursor is on the line already, and
    # one more for `N` when it is not.  No answer had to be pressed twice.
    assert found["keys"]["board"] == [4] + [5] * (asking - 1)
    assert found["board_steps"] == [0] + [1] * (asking - 1)
    assert found["board_again"] == [0] * asking
    assert found["keys_to_done"] == [3] * done
    if when == "boundary":
        # One request rang, and every other notice was held (section 7).
        assert (found["delivered"], found["held"]) == (1, asking - 1 + done)
    else:
        # Each request rang, and nothing is said of a turn that ended.
        assert (found["delivered"], found["held"]) == (asking, 0)


def test_the_table_of_the_counts() -> None:
    row = {
        "when": "boundary", "sessions": 10, "projects": 3, "asking": 4, "done": 3, "working": 3,
        "keys": {"queue": [4, 4, 4, 4], "prompt": [4, 4, 4, 4], "board": [4, 5, 5, 5]},
        "keys_to_done": [3, 3, 3], "delivered": 1, "held": 6,
    }  # fmt: skip
    none = {**row, "when": "at_once", "keys": {way: [] for way in supervise.WAYS}, "held": 0}
    assert supervise.table([row, none]) == [
        "agent_notify_when  Sessions  Projects  Ask  Done  Work  Keys: queue  prompt   board"
        "  to done  Delivered  Held",
        "boundary                 10         3    4     3     3            4       4  4 to 5"
        "        3          1     6",
        "at_once                  10         3    4     3     3            -       -       -"
        "        3          1     0",
    ]


# -- the commands ----------------------------------------------------------------------


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh"}
    with running_engine(env=env) as path:
        yield path


@pytest.fixture
def ui(engine: Any, tmp_path: Path) -> Iterator[HeadlessUI]:
    """A frame whose keyboard is in an ordinary buffer of a project of its own."""
    own = kit.make_project(tmp_path, "own")
    with HeadlessUI(engine, rows=30, cols=110, attach=kit.WORKBENCH) as session:
        kit.prepare(session)
        session.eval(
            "from rig.std import agent_attention as _attention, agent_rehearse as _rehearse"
        )
        session.call("project.add", str(own))
        session.call("files.find", str(own / "notes.txt"))
        yield session


def arrived(ui: HeadlessUI) -> list[tuple[str, int]]:
    """The requests that arrived since the rehearsal began, in their order."""
    return value(
        ui,
        "[(e.session, e.request) for e in _attention.record().events() "
        "if e.kind == 'arrived' and e.at >= _rehearse._kept().run.start]",
    )


def asked(ui: HeadlessUI) -> dict[str, str]:
    """What each session that asks is asked about, by its label."""
    return value(
        ui,
        "{s.label: s.waiting()[0].request.tool_call.title for s in _agent.sessions() "
        "if s.waiting()}",
    )


# Answer every request that waits and start the next turn of every session
# whose turn has ended, as a person who supervises does.  `_asked` keeps what
# each session was asked about, in the order of its requests.
DRIVE = """
def _drive():
    for session in _agent.sessions():
        for asking in session.waiting():
            _asked.setdefault(session.label, []).append(asking.request.tool_call.title)
            session.answer(asking, "allow")
        if not session.busy and session.attention.ended is not None:
            session.send("Go on.")
    return _asked
"""


def test_each_busy_session_asks_the_same_in_the_same_order_twice(ui: HeadlessUI) -> None:
    seed, pace, count = 116, 0.01, 3
    # What each of the three agents of this seed asks about first.  Two of
    # them end a turn between two requests, and go on at the next prompt.
    waits = [acpkit.busy_waits(agent_rehearse.seed_of(seed, index), 6) for index in range(3)]
    wanted = {
        label: [title for _, kind, title in found if kind == "ask"][:count]
        for label, found in zip(("busy", "busy<2>", "busy<3>"), waits, strict=True)
    }
    assert wanted == {
        "busy": ["Edit busy-116000-4.txt", "Edit busy-116000-4.txt", "ruff check ."],
        "busy<2>": ["Edit busy-116001-2.txt", "Edit busy-116001-4.txt", "Edit busy-116001-4.txt"],
        "busy<3>": ["Edit busy-116002-1.txt", "Edit busy-116002-4.txt", "make build"],
    }
    assert [kind for _, kind, _ in waits[0][:3]] == ["ask", "end", "ask"]
    ui.eval(DRIVE)

    def driven() -> dict[str, list[str]]:
        found: dict[str, list[str]] = value(ui, "_drive()")
        return {label: titles[:count] for label, titles in found.items()}

    for _ in range(2):
        ui.eval("_asked = {}")
        ui.call("agent.rehearse", 3, 5, seed, pace)
        # The order of one agent's requests is its script's, whatever the
        # clock does: each is answered before the agent goes on.  The order
        # in which the three processes ask is the machine's, and is not
        # compared.
        until(
            ui,
            lambda: [len(titles) for titles in driven().values()] == [count] * 3,
            seconds=60.0,
        )
        assert driven() == wanted


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def answered(ui: HeadlessUI) -> list[str]:
    return value(ui, "[e.session for e in _attention.record().events() if e.kind == 'answered']")


def report(ui: HeadlessUI) -> list[str]:
    ui.call("agent.rehearse_report")
    return value(ui, "ed.buffers.get('*rehearsal*').text").splitlines()


REQUESTS = r"Requests: (\d+) arrived, 1 answered, 0 dropped, (\d+) not answered at the end\."
OVER = "The rehearsal is over: agent.rehearse_report shows its numbers"


def test_a_rehearsal_and_its_report(ui: HeadlessUI) -> None:
    seed, pace = 1, 0.04
    # Three of the five agents ask before they end a turn, so requests
    # arrive whatever the order is in which the machine starts them.
    first = [acpkit.busy_waits(agent_rehearse.seed_of(seed, index), 1)[0] for index in range(5)]
    assert [kind for _, kind, _ in first] == ["ask", "end", "ask", "ask", "end"]
    ui.call("agent.rehearse_report")
    assert ui.message == "No rehearsal has run: agent.rehearse starts one"
    ui.call("agent.rehearse", 5, 5, seed, pace)
    assert ui.message == (
        "5 sessions in 3 projects for 5 minutes: agent.rehearse_report shows the numbers"
    )
    # The projects are in the list, and the frame stays in its own.
    names = value(ui, "[w.name for w in ed.workspaces if w.removable]")
    assert names == ["own", "rehearsal-1", "rehearsal-2", "rehearsal-3"]
    assert value(ui, "(_f.workspace.name, _f.focus.buffer.name)") == ("own", "notes.txt")
    # Five sessions, none on screen.  The first of each project works in
    # the project's tree, and every other in a worktree of its own.
    where = value(
        ui,
        "[(s.label, s.workspace.name, s.root.name, s.worktree is not None) "
        "for s in _agent.sessions()]",
    )
    assert where == [
        ("busy", "rehearsal-1", "rehearsal-1", False),
        ("busy<2>", "rehearsal-2", "rehearsal-2", False),
        ("busy<3>", "rehearsal-3", "rehearsal-3", False),
        ("busy<4>", "rehearsal-1", "rehearsal-4", True),
        ("busy<5>", "rehearsal-2", "rehearsal-5", True),
    ]
    directory = Path(value(ui, "str(_rehearse._kept().run.directory)"))
    assert git(directory / "rehearsal-1", "log", "--format=%s") == "The start of a rehearsal"
    # A request arrives, of whichever session, and rings: it is not on screen.
    until(ui, lambda: len(arrived(ui)) >= 1, seconds=30.0)
    assert ui.model.bells == 1
    assert "rehearsal-4" in git(directory / "rehearsal-1", "worktree", "list")
    # The key of the queue goes to the request that has waited longest,
    # and it is answered where it is shown.
    front = value(ui, "_attention.queue()[0][0].label")
    assert front == arrived(ui)[0][0]
    ui.keys(*NEXT)
    assert value(ui, "_agent.session_of(_f.focus.buffer).label") == front
    ui.keys("a")
    until(ui, lambda: answered(ui) == [front])
    # While the rehearsal runs, the report is of the run so far.
    lines = report(ui)
    assert lines[0] == "Rehearsal: 5 sessions in 3 projects, with agent_notify_when at boundary."
    assert lines[1].startswith("It has run for ") and lines[1].endswith(", and goes on.")
    assert lines[2] == f"The seed is 1 and the pace 0.04. Its files are in {directory}"
    found = re.fullmatch(REQUESTS, lines[4])
    assert found is not None and int(found[1]) - 1 == int(found[2])
    # One request was answered, so one time is the median of the answers.
    # The lines after it are one further down if the request was looked at
    # so soon that it counts as one that arrived on screen.
    rest = "\n".join(lines[5:])
    time = r"\d+\.\d s"
    assert re.search(rf"^From a request to a look at its session +\d+ +{time} +{time}$", rest, re.M)
    assert re.search(rf"^From a request to its answer +1 +{time} +{time}$", rest, re.M)
    assert re.search(r"^Interruptions: 1, which is \d+ in an hour\. They delivered", rest, re.M)
    # An agent of the rehearsal edits a file of its own in its directory.
    until(ui, lambda: any(directory.glob("**/busy-*.txt")), seconds=30.0)
    # Another request waits when the time of the rehearsal is up.  The
    # agents then stop, and the sessions stay.
    until(ui, lambda: len(arrived(ui)) >= 2, seconds=30.0)
    ui.eval("_rehearse._over()")
    assert ui.message == OVER
    until(ui, lambda: value(ui, "all(s.state == 'idle' for s in _agent.sessions())"))
    lines = report(ui)
    assert re.fullmatch(r"It ran for \d+\.\d s\.", lines[1])
    # The requests that still waited were not answered: the end dropped none.
    found = re.fullmatch(REQUESTS, lines[4])
    assert found is not None and int(found[1]) - 1 == int(found[2]) >= 1
    # With 0 sessions the rehearsal is taken away, and its files stay.
    ui.call("agent.rehearse", 0)
    assert ui.message == f"The rehearsal is taken away. Its files are in {directory}"
    assert value(ui, "len(_agent.sessions())") == 0
    assert value(ui, "[w.name for w in ed.workspaces if w.removable]") == ["own"]
    assert (directory / "rehearsal-1" / "README.txt").is_file()
    # The worktrees stay too, whether they hold work or not, and nothing
    # is said of them once their sessions have gone.
    until(ui, lambda: value(ui, "not any(t.name.startswith('agent worktree') for t in ed.tasks)"))
    assert "rehearsal-4" in git(directory / "rehearsal-1", "worktree", "list")
    assert "rehearsal-5" in git(directory / "rehearsal-2", "worktree", "list")
    for number in (4, 5):
        project = directory / f"rehearsal-{1 + (number - 1) % 3}"
        home = project / ".rig" / "worktrees" / f"rehearsal-{number}"
        assert (home / "README.txt").is_file()
    ui.idle()
    assert ui.message == f"The rehearsal is taken away. Its files are in {directory}"
    # No session is kept for the sake of a worktree that it never had.
    ui.eval("from rig.std import agent_worktree as _worktree")
    assert value(ui, "len(_worktree._left_alone())") == 0
    ui.call("agent.rehearse", 0)
    assert ui.message == "There is no rehearsal to take away"


def test_a_rehearsal_ends_when_its_minutes_are_up(ui: HeadlessUI) -> None:
    # A rehearsal of a second and a half, whatever its agents do in it.
    ui.call("agent.rehearse", 3, 0.025, 1, 0.04)
    assert value(ui, "_rehearse._kept().run.end") is None
    until(ui, lambda: value(ui, "_rehearse._kept().run.end is not None"), seconds=30.0)
    assert OVER in value(ui, "ed.buffers.get('*messages*').text")
    ran = value(ui, "_rehearse._kept().run.end - _rehearse._kept().run.start")
    assert ran >= 1.5
    # No agent works on, and one that was not ready by then gets no prompt.
    until(ui, lambda: value(ui, "all(s.state == 'idle' for s in _agent.sessions())"), seconds=30.0)
    assert re.fullmatch(r"It ran for \d+\.\d s\.", report(ui)[1])


def test_a_request_of_the_first_moment_is_of_the_rehearsal(ui: HeadlessUI) -> None:
    seed = 9
    # The agent of the first session asks before it does anything else.
    assert acpkit.busy_waits(agent_rehearse.seed_of(seed, 0), 1) == [
        (0.0, "ask", "Edit busy-9000-3.txt")
    ]
    # The sessions after the third each wait for git, which places their
    # worktrees, and the first session asks meanwhile.
    ui.call("agent.rehearse", 12, 5, seed, 0.02)
    until(ui, lambda: value(ui, "bool(_agent.sessions()[0].waiting())"))
    assert ("busy", 1) in arrived(ui)
    # The report counts it.  Other agents go on asking, so the report has
    # no more requests than have arrived by a later moment.
    counted = int(report(ui)[4].split()[1])
    assert 1 <= counted <= len(arrived(ui))


FAILING = """
async def _failing(root):
    root.mkdir(parents=True)
    raise RigError(f"git init failed in {root}: no git")
"""


def test_a_rehearsal_that_cannot_be_made_leaves_nothing(ui: HeadlessUI, tmp_path: Path) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    ui.eval(f"import tempfile; from rig.errors import RigError; tempfile.tempdir = {str(runs)!r}")
    ui.call("agent.rehearse", 3, 5)
    first = [path.name for path in runs.iterdir()]
    assert len(first) == 1 and value(ui, "len(_agent.sessions())") == 3
    # Git fails when the second project of another rehearsal is made.
    ui.eval(FAILING)
    ui.eval("_made = _rehearse._repository; _rehearse._repository = _failing")
    ui.call("agent.rehearse", 3, 5)
    assert re.fullmatch(r"git init failed in .*/rehearsal-1: no git", ui.message)
    # Its directory has gone, and the rehearsal before it is as it was.
    assert [path.name for path in runs.iterdir()] == first
    assert value(ui, "_rehearse._kept().run.directory.name") == first[0]
    assert value(ui, "len(_agent.sessions())") == 3
    names = value(ui, "[w.name for w in ed.workspaces if w.removable]")
    assert names == ["own", "rehearsal-1", "rehearsal-2", "rehearsal-3"]
    ui.eval("_rehearse._repository = _made")
    ui.call("agent.rehearse", 0)
    assert value(ui, "len(_agent.sessions())") == 0


NO_WORKTREE = """
async def _no_worktree(frame, workspace, profile, root, name):
    raise RigError("No worktree can be made: no git")
"""


def test_a_rehearsal_whose_sessions_cannot_be_made_names_its_files(ui: HeadlessUI) -> None:
    ui.eval("from rig.errors import RigError; from rig.std import agent_worktree as _worktree")
    ui.eval(NO_WORKTREE)
    ui.eval("_made = _worktree.make_in_new; _worktree.make_in_new = _no_worktree")
    # The fourth session is the first that needs a worktree.
    ui.call("agent.rehearse", 4, 5)
    found = re.fullmatch(
        r"The rehearsal could not be started: No worktree can be made: no git\. "
        r"Its files are in (.*/rig-rehearsal-\w+)",
        ui.message,
    )
    assert found is not None and (Path(found[1]) / "rehearsal-1" / "README.txt").is_file()
    # The three sessions that were made are closed, and no run is left.
    assert value(ui, "len(_agent.sessions())") == 0
    assert value(ui, "[w.name for w in ed.workspaces if w.removable]") == ["own"]
    assert value(ui, "_rehearse._kept().run") is None
    ui.eval("_worktree.make_in_new = _made")


def test_the_projects_that_a_rehearsal_left_at_a_restart_are_taken_away(ui: HeadlessUI) -> None:
    ui.call("agent.rehearse", 3, 5)
    directory = value(ui, "str(_rehearse._kept().run.directory)")
    # What a restart leaves: the session file brings the projects back,
    # and the sessions and the rehearsal, which were in memory, have gone.
    ui.eval(
        "[ed.buffers.kill(s.buffer) for s in list(_agent.sessions())]; "
        "_rehearse._kept().run.timer.cancel(); _rehearse._kept().run = None"
    )
    names = value(ui, "[w.name for w in ed.workspaces if w.removable]")
    assert names == ["own", "rehearsal-1", "rehearsal-2", "rehearsal-3"]
    ui.call("agent.rehearse", 0)
    assert ui.message == (
        f"The projects of an earlier rehearsal are taken out of the list. "
        f"Their files are in {directory}"
    )
    assert value(ui, "[w.name for w in ed.workspaces if w.removable]") == ["own"]
    assert (Path(directory) / "rehearsal-1" / "README.txt").is_file()
    ui.call("agent.rehearse", 0)
    assert ui.message == "There is no rehearsal to take away"
    # A new rehearsal takes them away too, and its projects have their names.
    ui.call("agent.rehearse", 3, 5)
    ui.eval(
        "[ed.buffers.kill(s.buffer) for s in list(_agent.sessions())]; "
        "_rehearse._kept().run.timer.cancel(); _rehearse._kept().run = None"
    )
    ui.call("agent.rehearse", 3, 5)
    names = value(ui, "[(w.name, w.root.parent.name) for w in ed.workspaces if w.removable]")
    new = value(ui, "_rehearse._kept().run.directory.name")
    assert names == [("own", names[0][1]), *((f"rehearsal-{n}", new) for n in (1, 2, 3))]
    ui.call("agent.rehearse", 0)
    assert value(ui, "[w.name for w in ed.workspaces if w.removable]") == ["own"]


def test_what_a_rehearsal_refuses(ui: HeadlessUI) -> None:
    for sessions, minutes in ((61, 1), (-1, 1), (2.5, 1)):
        ui.call("agent.rehearse", sessions, minutes)
        assert ui.message == (
            "A rehearsal has from 1 to 60 sessions, or 0 to take the last one away"
        )
    for minutes, pace in ((0, 1.0), (601, 1.0), (1, 0.0)):
        ui.call("agent.rehearse", 3, minutes, 1, pace)
        assert ui.message == "A rehearsal runs for up to 600 minutes, at a pace above 0"
    for text in ("many", "inf", "nan"):
        ui.call("agent.rehearse", text, 1)
        assert ui.message == f"'{text}' is not a number"
        ui.call("agent.rehearse", 3, text)
        assert ui.message == f"'{text}' is not a number"
    # Run by its name, the command asks for the sessions and then the minutes.
    ui.keys("M-x")
    ui.type("agent.rehearse")
    ui.keys("<return>")
    assert ui.prompt == "Sessions to rehearse with (0 takes the last rehearsal away): "
    ui.type("3")
    ui.keys("<return>")
    assert ui.prompt == "Minutes: "
    ui.type("0")
    ui.keys("<return>")
    assert ui.message == "A rehearsal runs for up to 600 minutes, at a pace above 0"
    assert value(ui, "len(_agent.sessions())") == 0
    assert value(ui, "[w.name for w in ed.workspaces if w.removable]") == ["own"]
