"""Standard commands: a rehearsal of the supervision of many sessions
(doc/SUPERVISION.md 11).

`agent.rehearse` starts a number of sessions with the scripted agent's
script `busy`, in temporary projects, for some minutes.  Each of them uses
tools, edits files, and now and then asks for a permission or ends its turn,
as an agent at work does.  The user supervises them while doing something
else, and `agent.rehearse_report` then writes what the record of
`rig/std/agent_attention.py` says of the run: how long a request waited for
a look and for its answer, the interruptions, and the share of changes that
were accepted without a comparison.

The numbers are made in `rig/agent/measure.py`, which needs no editor.  The
scripted agent is `tests/acpkit.py`, a file of the tests, so both commands
exist only where Rig runs from a checkout.
"""

from __future__ import annotations

import contextlib
import math
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rig import proc
from rig.agent import attention, measure
from rig.agent.profiles import Profile
from rig.agent.session import Session, agent_session_started
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.live import keep
from rig.live.run import SpecialMode, finish_special, special_buffer
from rig.std import agent as base
from rig.std import agent_attention, agent_worktree
from rig.workspace import Workspace

KIT = measure.scripted_agent()
NAME = "busy"  # of the profile, which the label of each session begins with
TITLE = "Busy agent"
REPORT = "*rehearsal*"
PROMPT = "Work on this project until you are told to stop."
MOST = 60  # sessions: each is a process
LONGEST = 600.0  # minutes
_GIT_ENV = {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}
_GIT_TIMEOUT = 30.0


@dataclass
class Run:
    """One rehearsal."""

    directory: Path  # that holds its projects and their worktrees
    seconds: float  # for how long it is to run
    seed: int
    pace: float
    when: str  # the value of `agent_notify_when` when it began
    workspaces: list[Workspace] = field(default_factory=list[Workspace])
    sessions: list[Session] = field(default_factory=list[Session])
    start: float = 0.0  # a reading of `attention.now`
    end: float | None = None  # when it was over, if it is
    timer: Any = None  # that ends it

    @property
    def labels(self) -> list[str]:
        return [session.label for session in self.sessions]


@dataclass
class _Kept:
    run: Run | None = None


def _kept() -> _Kept:
    return keep("agent rehearsal", _Kept)


def seed_of(seed: int, index: int) -> int:
    """The seed of the session at INDEX of a rehearsal with SEED: no two
    sessions do the same, and a rehearsal can be repeated."""
    return seed * 1000 + index


def profile(seed: int, pace: float) -> Profile:
    """The busy agent of SEED, which works at PACE."""
    assert KIT is not None
    line = (sys.executable, str(KIT), "busy", "--seed", str(seed), "--pace", repr(float(pace)))
    return Profile(NAME, TITLE, line)


async def _git(directory: Path, *args: str) -> None:
    line = ["git", "-C", str(directory), *args]
    try:
        done = await proc.run(line, env=_GIT_ENV, timeout=_GIT_TIMEOUT)
    except (OSError, proc.ProcessError) as exc:
        raise RigError(f"git {args[0]} failed in {directory}: {exc}") from None
    if done.returncode != 0:
        raise RigError(f"git {args[0]} failed in {directory}: {done.stderr.strip()}")


async def _repository(root: Path) -> None:
    """Make ROOT a git repository with one commit, so that a turn has a
    snapshot and a session can have a worktree."""
    root.mkdir(parents=True)
    (root / "README.txt").write_text(
        f"{root.name}: a project of a rehearsal (doc/SUPERVISION.md 11).\n"
        "The sessions of the rehearsal write the other files.\n",
        encoding="utf-8",
    )
    await _git(root, "init", "--quiet")
    await _git(root, "add", "--all")
    # The commit is Rig's, whatever the user's own settings for git say.
    who = ("-c", "user.name=Rig", "-c", "user.email=rig@localhost", "-c", "commit.gpgsign=false")
    await _git(root, *who, "commit", "--quiet", "--message", "The start of a rehearsal")


def _alive(session: Session) -> bool:
    return any(session is other for other in base.sessions())


def _take_away(run: Run) -> None:
    """Close the sessions of RUN and take its projects out of the list.
    Its files stay, and so do the worktrees of its sessions: they are in a
    temporary directory, and nothing is said of each."""
    if run.timer is not None:
        run.timer.cancel()
    run.end = run.end if run.end is not None else attention.now()
    for session in run.sessions:
        if _alive(session):
            # Its worktree stays as it is, with the other files of the run.
            agent_worktree.leave_tree(session)
            ed.buffers.kill(session.buffer)
    for workspace in run.workspaces:
        # A project that the user took out already, or put an unsaved file in.
        with contextlib.suppress(RigError):
            ed.workspaces.remove(workspace)


def _take_left(but: Path | None = None) -> Path | None:
    """Take out of the list the projects that a rehearsal of an earlier run
    of Rig left there, and return the directory of the last of them, or
    None if there was none.  The session file keeps every project, and a
    rehearsal is kept in memory only, so after a restart its projects are
    in the list with no rehearsal to take away.  They are known by where
    they are: `rehearsal-N` in a directory `rig-rehearsal-*` of the
    temporary directory.  Those of the directory BUT are left."""
    temporary = Path(tempfile.gettempdir()).resolve()
    found: Path | None = None
    for workspace in list(ed.workspaces):
        root = workspace.root
        if root is None or not workspace.removable or root.parent == but:
            continue
        home = root.parent
        if (
            home.parent == temporary
            and home.name.startswith("rig-rehearsal-")
            and root.name.startswith("rehearsal-")
        ):
            # Not one that the user put an unsaved file in.
            with contextlib.suppress(RigError):
                ed.workspaces.remove(workspace)
                found = home
    return found


def _over() -> None:
    """The time of the rehearsal is up: its sessions stop, and stay to be
    looked at."""
    run = _kept().run
    if run is None or run.end is not None:
        return
    run.end = attention.now()
    for session in run.sessions:
        if _alive(session):
            session.cancel()
    ed.message("The rehearsal is over: agent.rehearse_report shows its numbers")


def _ready(session: Session) -> None:
    """A session of a rehearsal is ready for its first prompt, which
    nobody types."""
    run = _kept().run
    if run is None or run.end is not None or session.profile.name != NAME:
        return
    if any(session is other for other in run.sessions):
        session.send(PROMPT)


agent_session_started.add(_ready)


async def _number(prompt: str, given: float | str) -> float:
    text = str(given).strip() or (await ed.minibuffer.read(prompt)).strip()
    try:
        found = float(text)
    except ValueError:
        raise RigError(f"{text!r} is not a number") from None
    if not math.isfinite(found):
        raise RigError(f"{text!r} is not a number")
    return found


async def agent_rehearse(
    sessions: int | str = "", minutes: float | str = "", seed: int = 1, pace: float = 1.0
) -> None:
    """Rehearse the supervision of many sessions.  SESSIONS scripted agents
    start in temporary projects and work for MINUTES: they use tools, edit
    files, and now and then ask for a permission or end a turn.  Supervise
    them while you do something else, and then run `agent.rehearse_report`.
    SEED fixes what the agents do, and PACE multiplies the time of each
    step.  With 0 sessions the last rehearsal is taken away: its sessions
    are closed and its projects leave the list.  Its files and its
    worktrees stay where they are."""
    if KIT is None:
        raise RigError("A rehearsal needs the scripted agent, which only a checkout of Rig has")
    count = await _number("Sessions to rehearse with (0 takes the last rehearsal away): ", sessions)
    if count != int(count) or not 0 <= count <= MOST:
        raise RigError(f"A rehearsal has from 1 to {MOST} sessions, or 0 to take the last one away")
    count = int(count)
    kept = _kept()
    if count == 0:
        if kept.run is None:
            # One of an earlier run of Rig has no sessions, and its projects
            # came back with the session file.
            left = _take_left()
            if left is None:
                raise RigError("There is no rehearsal to take away")
            ed.message(
                f"The projects of an earlier rehearsal are taken out of the list. "
                f"Their files are in {left}"
            )
            return
        where = kept.run.directory
        _take_away(kept.run)
        kept.run = None
        ed.message(f"The rehearsal is taken away. Its files are in {where}")
        return
    length = await _number("Minutes: ", minutes)
    if not 0 < length <= LONGEST or not pace > 0:
        raise RigError(f"A rehearsal runs for up to {LONGEST:g} minutes, at a pace above 0")
    frame = ed.frame
    if frame is None:
        raise RigError("There is no window to rehearse in")
    directory = Path(tempfile.mkdtemp(prefix="rig-rehearsal-")).resolve()
    roots = [directory / f"rehearsal-{number + 1}" for number in range(measure.projects(count))]
    try:
        for root in roots:
            await _repository(root)
    except BaseException:
        # Nothing but what was just made is in it, and no run would name it.
        shutil.rmtree(directory, ignore_errors=True)
        raise
    # The last rehearsal goes only now that this one can be made.
    if kept.run is not None:
        _take_away(kept.run)
        kept.run = None
    _take_left(but=directory)
    run = Run(directory, length * 60, int(seed), float(pace), str(ed.options.agent_notify_when))
    run.workspaces = [ed.workspaces.add(root) for root in roots]
    kept.run = run
    # From before the first session is started: one that is ready is
    # prompted while the later ones are still being made, and may ask at once.
    run.start = attention.now()
    # The minutes are counted from then too, however long git takes to
    # place the worktrees of the later sessions.
    run.timer = ed.after(run.seconds, _over)
    try:
        for index in range(count):
            which = index % len(roots)
            busy = profile(seed_of(run.seed, index), run.pace)
            if index < len(roots):
                # The first session of a project works in the project's tree.
                session = base.make_session(
                    frame, busy, roots[which], workspace=run.workspaces[which]
                )
                run.sessions.append(session)
                session.start()
            else:
                # Every other has a worktree of its own (doc/ACP.md 29).
                session = await agent_worktree.make_in_new(
                    frame, run.workspaces[which], busy, roots[which], f"rehearsal-{index + 1}"
                )
                run.sessions.append(session)
    except BaseException as exc:
        _take_away(run)
        kept.run = None
        if isinstance(exc, Exception):
            # No run names the directory any more, so the message does.
            raise RigError(
                f"The rehearsal could not be started: {exc}. Its files are in {directory}"
            ) from exc
        raise
    ed.message(
        f"{measure.count(count, 'session')} in {measure.count(len(roots), 'project')} for "
        f"{length:g} minutes: agent.rehearse_report shows the numbers"
    )


def agent_rehearse_report() -> None:
    """Show what the last rehearsal measured: for how long a request waited
    for a look at its session and for its answer, as a median and a ninth
    decile, the interruptions in an hour, and the share of changed files
    that were accepted without a comparison being opened.  While the
    rehearsal runs, the numbers are of the run so far."""
    run = _kept().run
    if run is None:
        raise RigError("No rehearsal has run: agent.rehearse starts one")
    found = measure.numbers(
        agent_attention.record().events(),
        [record for session in run.sessions for record in session.review.records],
        labels=run.labels,
        start=run.start,
        end=run.end if run.end is not None else attention.now(),
        projects=len(run.workspaces),
        when=run.when,
    )
    lines = measure.report(found, over=run.end is not None)
    lines.insert(
        2, f"The seed is {run.seed} and the pace {run.pace:g}. Its files are in {run.directory}"
    )
    buffer = special_buffer(REPORT, SpecialMode)
    buffer.insert(0, "\n".join(lines) + "\n")
    finish_special(buffer)
    ed.show(buffer, "output", focus=True)


if KIT is not None:
    command(name="agent.rehearse")(agent_rehearse)
    command(name="agent.rehearse_report")(agent_rehearse_report)
