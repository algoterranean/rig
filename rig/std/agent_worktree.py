"""Standard commands: a git worktree for each session of an agent (doc/ACP.md 29).

`agent.new` gives a session a worktree of its own when another session of
the project is alive, so that two agents do not write to the same files.
This file decides that, prepares the worktree before the agent starts,
removes it when its session has ended and it holds no work of its own, and
has the list of a project's worktrees, `agent.worktrees`.

The worktrees themselves, their records and the parts that need no editor
are in `rig/agent/worktree.py`.  This file is a part of the agent commands
of `rig/std/agent.py`, kept apart for its length, and uses what is private
to that file.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any, cast

from rig import paths, proc, project, trust
from rig.agent import worktree
from rig.agent.profiles import Profile
from rig.agent.session import Session
from rig.agent.worktree import Record, State
from rig.commands import Ask, command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import keep
from rig.live.run import SpecialMode, finish_special, special_buffer
from rig.options import Option
from rig.std import agent as base
from rig.std import build, files
from rig.text.buffer import Buffer
from rig.window import Frame, View
from rig.workspace import Workspace

TRUSTED = "trusted-worktree-setup.json"  # in the data directory (rig/trust.py)
SETUP = "agent_worktree_setup"
SETUP_BUFFER = "*agent worktree setup*"  # shows a setup line that is asked about
SETUP_TIMEOUT = 600.0  # seconds that a setup line may run
SETUP_LINES = 10  # of what a setup line wrote, which the conversation shows if it failed
SHOWN = "agent_worktrees"  # in the locals of a list: what it shows
RULE = "-" * 40

Option(
    "agent_worktree",
    str,
    "ask",
    "When a new session with an agent gets a git worktree of its own, so that it does not "
    "write to the files of another session: `ask` to be asked when another session of the "
    "project is alive, `always`, or `never`.",
    choices=("ask", "always", "never"),
    project=True,
    group="Agents",
)
Option(
    SETUP,
    str,
    "",
    "A command line that prepares a new worktree of a session with an agent: it is run in "
    "the worktree before the agent starts, with the project's root in `RIG_PROJECT`. A "
    "worktree has only the files that git tracks. A line that a project's settings file "
    "names is shown and asked about before its first run.",
    project=True,
    group="Agents",
)
Option(
    "agent_worktree_directory",
    str,
    "",
    "The directory in which the worktrees of sessions with agents are made, each in "
    "`NAME-MARK.worktrees` for its repository `NAME`, where `MARK` is 8 characters that "
    "stand for the repository's path. Empty for the directory that holds the repository, "
    "where the worktrees are in `NAME.worktrees`. It is an absolute path, or one that "
    "starts with `~`: no worktree is made with another value. A project's settings file "
    "cannot set it.",
    group="Agents",
)


class AgentWorktreesMode(SpecialMode):
    """The mode of the list of a project's worktrees."""

    name = "agent-worktrees"
    label = "Worktrees"
    keymap = Keymap("agent-worktrees")


_keys = cast(Keymap, AgentWorktreesMode.keymap)
for _key, _command in {
    "<return>": "agent.worktree_show",
    "s": "agent.worktree_new",
    "o": "agent.worktree_project",
    "k": "agent.worktree_remove",
    "g": "agent.worktrees",
}.items():
    _keys.bind(_key, _command)


@dataclass
class Plan:
    """What `agent.new` decided about the worktree of a new session."""

    place: worktree.Place
    name: str  # of the branch
    setup: str = ""  # the command line that prepares it
    refused: bool = False  # the user did not agree to that line


@dataclass
class Preparing:
    """A worktree that is being made and prepared for a session."""

    task: asyncio.Task[Any] | None = None
    setup: asyncio.Future[proc.Completed] | None = None  # the setup line, while it runs


@dataclass
class Row:
    """A line of the list."""

    record: Record
    state: State | None  # None when git could not say
    session: Session | None


@dataclass
class Shown:
    """What a list shows: the worktrees that Rig made for the project in ROOT."""

    workspace: Workspace
    root: Path
    rows: dict[int, Row] = field(default_factory=dict[int, Row])


class _Nothing(Exception):
    """The user left a question, so no session is started."""


def _preparing() -> dict[Session, Preparing]:
    """The worktrees that are being made and prepared, by the session of each."""
    return keep("agent worktrees preparing", dict[Session, Preparing])


def _locks() -> dict[str, int]:
    """The locks that this engine holds, by the path of each worktree: it
    has a session there, or is removing it (doc/ACP.md 29.7)."""
    return keep("agent worktree locks", dict[str, int])


def _removing() -> set[str]:
    """The paths of the worktrees that are being removed now."""
    return keep("agent worktrees removing", set[str])


def _left_alone() -> set[Session]:
    """The sessions whose worktree is left as it is when they end."""
    return keep("agent worktrees left alone", set[Session])


def leave_tree(session: Session) -> None:
    """Leave the worktree of SESSION as it is when its conversation is
    killed: it is not removed if it holds no work, and nothing is said if
    it does.  This is for a session whose directory code looks after
    (`rig/std/agent_rehearse.py`).  This engine lets go of the worktree's
    lock all the same."""
    _left_alone().add(session)


def _claim(record: Record) -> bool:
    """Take the lock of the worktree of RECORD for this engine, if it has
    it not already.  False when another engine holds it.  An engine that
    only asks whether the lock is held has it for a moment, so a lock that is
    refused is asked for a second time.

    The engine waits `worktree.PROBE` seconds between the two, and does not
    await: the callers take the lock between a check of a session or a
    worktree and what they then do with it, and no other task may run
    between those."""
    held = _locks()
    if record.path in held:
        return True
    fd = worktree.lock(record, wait=worktree.PROBE)
    if fd is None:
        return False
    held[record.path] = fd
    return True


def _release(path: str) -> None:
    """Let go of the lock of the worktree at PATH, if this engine holds it."""
    fd = _locks().pop(path, None)
    if fd is not None:
        worktree.unlock(fd)


def _elsewhere(record: Record) -> bool:
    """Whether another engine has a session in the worktree of RECORD."""
    return record.path not in _locks() and worktree.locked(record)


# -- finding -----------------------------------------------------------------------------


def _inside(directory: Path | None, record: Record) -> bool:
    """Whether DIRECTORY is in the worktree of RECORD."""
    return directory is not None and directory.resolve().is_relative_to(Path(record.path))


def sessions_in(record: Record) -> list[Session]:
    """The sessions that have a conversation and work in the worktree of
    RECORD, those that are alive first.  One of them may have been started
    in the project that the worktree was made (29.6): its root is in the
    worktree, and it has no worktree of its own."""
    path = Path(record.path)
    found = [
        s
        for s in base.sessions()
        # Not one whose own worktree was never made: its root is not its own.
        if not s.unmade and (s.worktree == path or _inside(s.root, record))
    ]
    return sorted(found, key=lambda session: not session.alive)


def session_in(record: Record) -> Session | None:
    """The session that has a conversation and works in the worktree of
    RECORD: one that is alive, if any is."""
    return next(iter(sessions_in(record)), None)


def alive_in(record: Record) -> str:
    """The label of a session whose agent runs in the worktree of RECORD, or
    nothing if there is none.  A terminal session works in the root of its
    project, which the worktree may have been made."""
    for session in sessions_in(record):
        if session.alive:
            return session.label
    for terminal in base.terminal_sessions():
        if _inside(getattr(terminal.workspace, "root", None), record):
            return terminal.label or terminal.name
    return ""


def _project_of(record: Record) -> Workspace | None:
    """The project that the worktree of RECORD was made, if it was made one."""
    root = Path(record.root)
    return next((w for w in ed.workspaces if w.root is not None and w.root == root), None)


def _buffers_in(record: Record) -> list[Buffer]:
    """The buffers that visit a file of the worktree of RECORD."""
    path = Path(record.path).resolve()
    return [b for b in ed.buffers if b.file is not None and b.file.resolve().is_relative_to(path)]


def _unsaved_in(record: Record) -> int:
    return sum(1 for buffer in _buffers_in(record) if buffer.modified)


def _others(workspace: Workspace, root: Path) -> str:
    """The label of a session that is alive in WORKSPACE or works in ROOT,
    or nothing if there is none: one that a new session would share files with."""
    for session in base.sessions():
        if session.alive and (session.workspace is workspace or session.root == root):
            return session.label
    for terminal in base.terminal_sessions():
        if terminal.workspace is workspace:
            return terminal.label or terminal.name
    return ""


# -- the plan of a new session (doc/ACP.md 29.2) ------------------------------------------------


def _setup_line(root: Path) -> tuple[str, Path | None]:
    """The command line that prepares a worktree of the project in ROOT, and
    the project's settings file if the line is from it."""
    file = root / project.DIRECTORY / project.FILE
    with contextlib.suppress(OSError):
        if file.is_file():
            # Read now, so that the line shown is the line that is run.
            found: Any = project.read(root).general.get(SETUP)
            if isinstance(found, str) and found.strip():
                return found.strip(), file
    return str(getattr(ed.options, SETUP)).strip(), None


async def _setup_agreed(root: Path, line: str, file: Path) -> bool:
    """Whether the user lets LINE, which FILE of a project names, be run in
    each new worktree of the project.  A line from the project's directory
    is code from there, and is run only once the user has seen all of it
    (EXTENSIONS 8.1), as a build's line is (ENGINE 11.4, B8)."""
    if trust.agreed(TRUSTED, "setup", root, SETUP) == line:
        return True
    buffer = special_buffer(SETUP_BUFFER, SpecialMode)
    shown = (
        f"{paths.abbreviate(file)} names this command line to prepare a new worktree.\n"
        f"It has not been run from here before. All of it is between the two rules.\n"
        f"{RULE}\n{build._visible(line)}\n{RULE}\n"
    )
    buffer.insert(0, shown)
    finish_special(buffer)
    buffer.options.wrap = True
    view = ed.show(buffer, "output")
    view.selections.set([(0, 0)])
    answer = await files.choice(
        f"Run the command line that {buffer.name} shows in each new worktree of this "
        "project? (y yes, n no) ",
        {"y": "yes"},
    )
    if answer != "yes":
        return False
    if ed.buffers.get(SETUP_BUFFER) is not buffer or buffer.text != shown:
        raise RigError(f"{SETUP_BUFFER} no longer shows the command line that was asked about")
    trust.agree(TRUSTED, "setup", root, SETUP, line)
    return True


async def _plan(workspace: Workspace, profile: Profile, root: Path, name: str) -> Plan | None:
    """The worktree that a new session of PROFILE's agent in ROOT gets, or
    None for a session that works in the project's own tree.  NAME is the
    branch that the caller wants, and with it nothing is asked about
    whether.  `_Nothing` is raised when the user left a question."""
    wanted = base._of_root(root, "agent_worktree")
    other = "" if name or wanted != "ask" else _others(workspace, root)
    if not name and (wanted == "never" or (wanted == "ask" and not other)):
        return None
    directory = str(ed.options.agent_worktree_directory).strip()
    try:
        where = await worktree.place(root, Path(directory) if directory else None)
    except worktree.Failed as exc:
        if name:
            raise RigError(f"No worktree can be made: {exc}") from None
        ed.message(f"The session works in the project's own tree: {exc}")
        return None
    if not name:
        if wanted == "ask":
            answer = await files.choice(
                f"{other} is at work in this project. Give the new session a worktree "
                "of its own? (y yes, n no) ",
                {"y": "yes", "n": "no"},
            )
            if answer == "no":
                return None
            if answer != "yes":
                raise _Nothing
        default = await worktree.default_name(where, profile.name)
        typed = await ed.minibuffer.read(f"Branch of the worktree (default {default}): ")
        name = typed.strip() or default
    if not await worktree.valid(where.top, name):
        raise RigError(f"{name!r} is not a valid name for a branch")
    if where.path(name).exists():
        raise RigError(
            f"{paths.abbreviate(where.path(name))} is there already: "
            "agent.worktrees lists the worktrees of this project"
        )
    line, file = _setup_line(root)
    refused = bool(line) and file is not None and not await _setup_agreed(root, line, file)
    return Plan(where, name, line, refused)


async def open_new(
    frame: Frame, workspace: Workspace, profile: Profile, root: Path, name: str = ""
) -> None:
    """Start a session of PROFILE's agent for the project WORKSPACE, whose
    root is ROOT, in FRAME: in a worktree of its own if the user or the
    option `agent_worktree` wants one, and else in ROOT.  NAME is the branch
    of a worktree that is wanted whatever the option says."""
    try:
        plan = await _plan(workspace, profile, root, name)
    except _Nothing:
        ed.message("No session was started")
        return
    if frame.id not in ed.frames or frame.workspace is not workspace:
        # A question gave up the command lane, and the frame went elsewhere:
        # the conversation would be shown in another project.
        ed.message("No session was started: the frame shows another project now")
        return
    if plan is None:
        open_in(frame, profile, root)
    else:
        session = base.open_session(
            frame,
            profile,
            plan.place.root(plan.name),
            worktree=plan.place.path(plan.name),
            start=False,
        )
        _start_preparing(session, plan, frame)
    # The worktrees that sessions left behind are looked at now (29.7).
    ed.start_task(_sweep(root, frame), name="agent worktrees", frame=frame, owner=__name__)


def _start_preparing(session: Session, plan: Plan, frame: Frame) -> None:
    """Start the task that makes the worktree of PLAN for SESSION and then
    starts the agent."""
    waiting = Preparing()
    _preparing()[session] = waiting
    waiting.task = ed.start_task(
        _prepare(session, plan, waiting),
        name=f"agent worktree {plan.name}",
        frame=frame,
        owner=__name__,
    ).task


async def make_in_new(
    frame: Frame, workspace: Workspace, profile: Profile, root: Path, name: str
) -> Session:
    """Make a session of PROFILE's agent for the project WORKSPACE, whose
    root is ROOT, in a new worktree of the branch NAME, and start the agent
    there once the worktree is made.  This is for a session that code
    starts (`rig/std/agent_rehearse.py`): the conversation is not shown,
    nothing is asked, and the project's setup line is not run.  The
    worktree goes beside the repository, whatever the option
    `agent_worktree_directory` says."""
    try:
        where = await worktree.place(root)
    except worktree.Failed as exc:
        raise RigError(f"No worktree can be made: {exc}") from None
    session = base.make_session(frame, profile, where.root(name), workspace=workspace)
    session.worktree = where.path(name)
    _start_preparing(session, Plan(where, name), frame)
    return session


# -- preparing (doc/ACP.md 29.3) ---------------------------------------------------------------


async def _prepare(session: Session, plan: Plan, waiting: Preparing) -> None:
    """Make the worktree of PLAN for SESSION, run its setup line, and start
    the agent.  A session that is closed meanwhile gets no agent: `_ended`
    waits for this to end, and then looks at the worktree.  However this
    ends, the session is not left in the state `starting` with no agent."""
    made = started = False
    why = "its preparation was stopped"  # this task was cancelled
    try:
        try:
            # With this engine's lock on it from before its record is written.
            record = await worktree.add(plan.place, plan.name, session.profile.name, locks=_locks())
        except (worktree.Failed, OSError) as exc:
            session.worktree = None  # there is none: nothing is to be removed
            session.unmade = True  # and what is at its root, if anything, is another's
            session.give_up(f"The worktree {plan.name} could not be made: {exc}.")
            return
        made = True
        _refresh_lists()  # a list that is shown gains the worktree
        if session.state != "starting":
            return
        dirty = await worktree.changed(plan.place.top)
        if dirty:
            have = (
                "1 file of the project has" if dirty == 1 else f"{dirty} files of the project have"
            )
            session.note(
                f"The worktree starts at the project's last commit. {have} changes that are "
                "not committed, and the worktree does not have them."
            )
        await _run_setup(session, plan, record, waiting)
        if session.state == "starting":
            session.start()
            started = True
    except Exception as exc:
        why = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        # A session that was closed meanwhile is `_ended`'s, which took the entry.
        if _preparing().get(session) is waiting:
            del _preparing()[session]
        if not started and session.state == "starting":
            # A session in `starting` counts as alive, and could be neither
            # started again nor told apart from one that is at work.
            if made:
                how = f"was not prepared: {why}. agent.restart starts the agent in it."
            else:
                session.worktree = None
                session.unmade = True
                how = f"was not made: {why}."
            session.give_up(f"The worktree {plan.name} {how}")


async def _run_setup(session: Session, plan: Plan, record: Record, waiting: Preparing) -> None:
    """Run the setup line of PLAN in the worktree of RECORD, and say in the
    conversation of SESSION how it went."""
    if plan.refused:
        session.note("The worktree was not prepared: its setup line was refused.")
        return
    if not plan.setup or session.state != "starting":
        return
    session.note(f"Preparing the worktree: {plan.setup}")
    session.flush()
    waiting.setup = asyncio.ensure_future(
        proc.run(
            proc.shell_argv(plan.setup),
            cwd=record.root,
            env={"RIG_PROJECT": record.project, "RIG_WORKTREE": record.path},
            timeout=SETUP_TIMEOUT,
        )
    )
    try:
        done = await waiting.setup
    except asyncio.CancelledError:
        task = asyncio.current_task()
        if task is not None and task.cancelling():
            raise  # this task is to stop, and not the line alone
        return  # the session was closed, which kills the line
    except (OSError, proc.ProcessError) as exc:
        session.note(f"The setup of the worktree failed: {exc}.", "error")
        return
    finally:
        waiting.setup = None
    if done.returncode == 0:
        session.note("The worktree is prepared.")
        return
    said = (done.stdout + done.stderr).strip().splitlines()[-SETUP_LINES:]
    session.note(
        "\n".join([f"The setup of the worktree failed with status {done.returncode}.", *said]),
        "error",
    )


def _record_of(session: Session) -> Record | None:
    """The record of the worktree that SESSION works in: its own, or the
    one that its project was made from (29.6).  None for a session that
    works in no worktree of Rig's."""
    if session.unmade:
        return None
    if session.worktree is not None:
        return worktree.read(session.worktree)
    return worktree.containing(session.root)


def take(root: Path) -> None:
    """Take for this engine the lock of the worktree that ROOT is in, if
    Rig made that worktree: an agent is about to be started in ROOT.  It is
    refused when another engine has a session there, and while the worktree
    is being removed."""
    record = worktree.containing(root)
    if record is None:
        return
    if record.path in _removing():
        raise RigError(f"The worktree {record.name} is being removed")
    if not _claim(record):
        raise RigError("Another Rig has a session in this worktree")


def left(root: Path) -> None:
    """Let go of the lock of the worktree that ROOT is in, if no session of
    this engine is there any more: an agent that worked in ROOT has gone."""
    record = worktree.containing(root)
    if record is not None and not _occupied(record) and record.path not in _removing():
        _release(record.path)


def rests(session: Session) -> None:
    """Take the lock of the worktree that SESSION rests in, whose
    conversation was brought back, if Rig made that worktree and no other
    engine holds its lock.  Another engine then does not remove a directory
    that this conversation is to be continued in.  Without the lock the
    conversation rests all the same, and `claimed` asks again when its agent
    is started."""
    record = worktree.containing(session.root)
    if record is not None and record.path not in _removing():
        _claim(record)


def claimed(session: Session) -> None:
    """Take the lock of the worktree that SESSION works in, whose agent is
    about to be started.  A session whose worktree was never made is
    refused: no agent is started in another directory in its place, and the
    directory at its root, if there is one, is another session's."""
    if session.unmade:
        raise RigError(
            "The worktree of this session was not made, so it has no directory to work "
            "in: agent.new starts another session"
        )
    take(session.worktree if session.worktree is not None else session.root)


def open_in(
    frame: Frame, profile: Profile, root: Path, *, continues: str | None = None, pick: bool = False
) -> Session:
    """Start a session of PROFILE's agent in ROOT, which is a project's
    root, as `open_session` does.  When that project was made from a
    worktree of Rig's, this engine first takes the worktree's lock, so that
    no other engine removes the directory under the agent."""
    take(root)
    try:
        return base.open_session(frame, profile, root, continues=continues, pick=pick)
    except BaseException:
        left(root)
        raise


# -- when a session ends, and the worktrees that were left (doc/ACP.md 29.7) -----------------------


def ended(session: Session) -> None:
    """The conversation of SESSION was killed.  If it worked in a worktree
    of Rig's, this engine lets go of the worktree's lock when its agent has
    gone.  The worktree is then removed if it holds no work of its own, and
    is kept and named otherwise."""
    if session.worktree is None and session not in _preparing():
        if session.unmade or worktree.containing(session.root) is None:
            _left_alone().discard(session)  # it has no worktree to leave
            return  # most sessions: the project's own tree
    ed.start_task(
        _ended(session),
        name=f"agent worktree {session.label}",
        frame=session.frame,
        owner=__name__,
    )


async def _ended(session: Session) -> None:
    waiting = _preparing().pop(session, None)
    with contextlib.suppress(Exception):
        await session.close()  # the agent has gone before its directory does
    if waiting is not None and waiting.task is not None:
        # Git is left to finish making the worktree.  The setup line is killed.
        while not waiting.task.done():
            if waiting.setup is not None:
                waiting.setup.cancel()
            await asyncio.wait({waiting.task}, timeout=0.05)
    alone = session in _left_alone()
    _left_alone().discard(session)
    path = session.worktree
    record = _record_of(session)
    if record is None:
        if path is not None:
            _release(str(path))  # the worktree has gone, and its lock with it
        return
    if not _occupied(record):
        # This engine's own lock, and no other's: it has no session there now.
        _release(record.path)
    if not alone:
        await _tidy([record], session.frame, closed=True)
    _refresh_lists()


async def _sweep(root: Path, frame: Frame | None) -> None:
    """Remove the worktrees of the project in ROOT that no session uses and
    that hold no work of their own."""
    await _tidy(await _records(root), frame, closed=False)
    _refresh_lists()


async def _records(root: Path) -> list[Record]:
    """The worktrees that Rig made for the project in ROOT."""
    home = str(root.resolve())
    return [record for record in await worktree.records(root) if record.project == home]


async def _base(record: Record) -> str:
    """The commit of the project's branch, for the worktree of RECORD: what
    the project's tree has checked out.  Failing that, the commit that the
    worktree started at."""
    home = Path(record.project)
    found = await worktree.head_of(home) if home.is_dir() else None
    return found or record.start


def _free(record: Record) -> bool:
    """Whether Rig may remove the worktree of RECORD without being asked, as
    far as who uses it goes: no session has a conversation there, no agent
    runs there, no engine holds its lock, it is not being removed, and it
    was not made a project, which the user may be looking at."""
    return not (
        _occupied(record)
        or _elsewhere(record)
        or record.path in _removing()
        or _project_of(record) is not None
    )


async def _tidy(records: list[Record], frame: Frame | None, *, closed: bool) -> None:
    """Remove each of RECORDS that Rig may remove without being asked: no
    session uses it, it is no project, and it holds no work of its own.
    With CLOSED, the session of each has just been closed, and the user is
    told of a worktree that is kept."""
    for record in records:
        if not _free(record):
            continue
        base_commit = await _base(record)
        try:
            state = await worktree.state(record, base_commit)
        except worktree.Failed:
            continue
        # Git took a while: a session may have been started there meanwhile,
        # by this engine or by another, or the worktree may have gone.
        if worktree.read(Path(record.path)) is None or not _free(record):
            continue
        why = worktree.kept_because(state, _unsaved_in(record))
        if why is None:
            try:
                # False when another engine took it at the last moment, which was said.
                await _remove(record, frame, force=False)
                continue
            except worktree.Failed as exc:
                # Git holds it to be in use, as it does one with submodules.
                why = f"git did not remove it ({exc})"
        if closed:
            ed.message(
                f"The worktree {record.name} is kept: {why}. agent.worktrees lists it",
                frame=frame,
            )


async def _remove(record: Record, frame: Frame | None, *, force: bool) -> bool:
    """Remove the worktree of RECORD, the buffers of its files, and its
    project if it was made one.  Whether it was removed.  This engine holds
    the worktree's lock while git runs, so that no engine starts a session
    in a directory that is going, and `_start_in` refuses it here.

    One removal of a worktree runs at a time.  A caller may have asked a
    question since it looked, and another removal may have begun meanwhile:
    a second one would take away the mark of the first while its git runs."""
    if record.path in _removing():
        ed.message(f"The worktree {record.name} is being removed", frame=frame)
        return False
    held = record.path in _locks()  # by a session of this engine that has ended there
    if not _claim(record):
        ed.message(
            f"The worktree {record.name} was not removed: another Rig has a session in it",
            "warning",
            frame=frame,
        )
        return False
    _removing().add(record.path)
    removed = False
    try:
        deleted = await worktree.remove(record, force=force)
        removed = True
    except worktree.Failed as exc:
        if force:
            ed.message(f"The worktree {record.name} was not removed: {exc}", "warning", frame=frame)
            return False
        raise
    finally:
        _removing().discard(record.path)
        if removed or not held:
            _release(record.path)
    for buffer in _buffers_in(record):
        if ed.buffers.get(buffer.name) is buffer:
            ed.buffers.kill(buffer)
    # A session that had ended there cannot be started again: its directory has gone.
    for session in sessions_in(record):
        if ed.buffers.get(session.buffer.name) is session.buffer:
            ed.buffers.kill(session.buffer)
    made = _project_of(record)
    stays = ""
    if made is not None:
        try:
            ed.workspaces.remove(made)
        except RigError as exc:
            # A file outside the worktree that was opened in the project is
            # the project's, and is not saved: the project is not removed.
            stays = f". Its project {made.name} stays: {exc}"
    how = "with its branch" if deleted else "and its branch stays"
    ed.message(
        f"The worktree {record.name} was removed, {how}{stays}",
        "warning" if stays else "info",
        frame=frame,
    )
    ed.update_frames()
    return True


# -- the list (doc/ACP.md 29.4) -----------------------------------------------------------------


def _list_name(workspace: Workspace) -> str:
    return f"*agent worktrees: {workspace.name}*"


def _views(buffer: Buffer) -> list[View]:
    return [v for frame in ed.frames.values() for v in frame.views.values() if v.buffer is buffer]


async def _row(record: Record) -> Row:
    try:
        state = await worktree.state(record, await _base(record))
    except worktree.Failed:
        state = None
    return Row(record, state, session_in(record))


async def _list(workspace: Workspace, root: Path) -> Buffer:
    """Make the list of the worktrees of WORKSPACE, whose root is ROOT, in
    its buffer, which is made if it is not there.  The cursor of each window
    stays on its line."""
    found = await asyncio.gather(*(_row(record) for record in await _records(root)))
    name = _list_name(workspace)
    was = ed.buffers.get(name)
    views = _views(was) if was is not None else []
    at = [view.buffer.line_of(view.cursor.pos) for view in views]
    buffer = special_buffer(name, AgentWorktreesMode)
    shown = Shown(workspace, root)
    text = [f"Worktrees of {workspace.name}"]
    if found:
        text[0] += f", in {paths.abbreviate(Path(found[0].record.path).parent)}"
    text.append("")
    rows = [
        (
            worktree.label(row.record, row.state),
            row.session.label if row.session is not None else "",
            row.session.state if row.session is not None else "no session",
            worktree.work(row.state) if row.state is not None else "git could not read it",
        )
        for row in found
    ]
    for row, line in zip(found, worktree.lines(rows), strict=True):
        shown.rows[len(text) + 1] = row
        text.append(line)
    if not found:
        text.append("  Rig has made no worktree for this project.")
    buffer.locals[SHOWN] = shown
    buffer.replace(0, len(buffer), "\n".join(text) + "\n")
    finish_special(buffer)
    for view, line in zip(views, at, strict=True):
        start = buffer.line_start(max(1, min(line, buffer.line_count)))
        view.selections.set([(start, start)])
    ed.update_frames()
    return buffer


def _refresh_lists() -> None:
    """Make every list that is shown again: a worktree was made or removed."""
    for buffer in list(ed.buffers):
        shown: Any = buffer.locals.get(SHOWN)
        if isinstance(shown, Shown) and _views(buffer):
            ed.start_task(
                _list(shown.workspace, shown.root), name="agent worktrees", owner=__name__
            )


def _shown_here() -> tuple[View, Shown] | None:
    """The view that has the keyboard and what it shows, if it shows a list."""
    view = base._frame().focus
    found: Any = view.buffer.locals.get(SHOWN)
    return (view, found) if isinstance(found, Shown) else None


def _on_line() -> Row:
    """The worktree of the line that the cursor of the list is on."""
    here = _shown_here()
    if here is None:
        raise RigError("This is for the list that agent.worktrees shows")
    view, shown = here
    row = shown.rows.get(view.buffer.line_of(view.cursor.pos))
    if row is None:
        raise RigError("No worktree is on this line")
    # The record as it is now: the list may have been made a while ago.
    record = worktree.read(Path(row.record.path))
    if record is None:
        raise RigError(f"The worktree {row.record.name} has gone: g makes the list again")
    return Row(record, row.state, session_in(record))


def _target() -> Record:
    """The worktree that a command is about: that of the line of the list,
    or else that of the session of the conversation."""
    if _shown_here() is not None:
        return _on_line().record
    session = base._here()
    record = worktree.read(session.worktree) if session.worktree is not None else None
    if record is None:
        raise RigError(f"{session.title} works in the project's own tree, and has no worktree")
    return record


def _home(record: Record) -> Workspace:
    """The project that the worktree of RECORD was made for."""
    root = Path(record.project)
    found = next((w for w in ed.workspaces if w.root is not None and w.root == root), None)
    if found is None:
        raise RigError(f"{paths.abbreviate(root)}, the project of this worktree, is not open")
    return found


@command(name="agent.worktrees")
async def agent_worktrees() -> None:
    """List the git worktrees that Rig made for the sessions of this
    project: the branch of each, its session, and where its work is.
    <return> on a line shows the conversation, or continues a session in a
    worktree that has none, `s` starts a new session in it, `o` makes it a
    project of its own, and `k` removes it.  Run in the list, it makes the
    list again."""
    here = _shown_here()
    if here is not None:
        await _list(here[1].workspace, here[1].root)
        return
    frame = base._frame()
    buffer = await _list(frame.workspace, base._root(frame))
    ed.show(buffer, "output", focus=True)


def _occupied(record: Record) -> str:
    """The label of the session that keeps the worktree of RECORD from being
    given another: one whose agent runs there, or one whose conversation is
    still there and can be started again."""
    found = session_in(record)
    return alive_in(record) or (found.label if found is not None else "")


async def _start_in(record: Record, profile: Profile, *, pick: bool) -> None:
    """Start a session of PROFILE's agent in the worktree of RECORD, which
    has none.  With PICK it continues the one that the user chooses among
    those that the agent has for that directory (doc/ACP.md 14)."""
    frame = base._frame()
    workspace = _home(record)
    root = Path(record.root)
    if not root.is_dir():
        raise RigError(f"{paths.abbreviate(root)} has gone")
    if not await base._agreed(profile, Path(record.project)):
        return
    busy = _occupied(record)
    if busy:
        raise RigError(f"{busy} works in this worktree")
    if record.path in _removing() or worktree.read(Path(record.path)) is None:
        raise RigError(f"The worktree {record.name} is being removed, or has gone")
    if frame.id not in ed.frames:
        return
    held = record.path in _locks()
    if not _claim(record):
        raise RigError("Another Rig has a session in this worktree")
    try:
        frame.switch(workspace)  # the conversation is a buffer of the project
        base.open_session(frame, profile, root, pick=pick, worktree=Path(record.path))
    except BaseException:
        if not held:
            _release(record.path)  # no session is there: the lock is not this engine's to keep
        raise
    _refresh_lists()


@command(name="agent.worktree_show")
async def agent_worktree_show() -> None:
    """Show the conversation of the session that works in the worktree of
    this line.  For a worktree with no session, the agent that it was made
    for is started there and lists its earlier sessions of that directory,
    and the one that is chosen is continued."""
    row = _on_line()
    session = session_in(row.record)
    if session is not None:
        base._show(session)
        return
    await _start_in(row.record, base._profile(row.record.agent), pick=True)


@command(name="agent.worktree_new")
async def agent_worktree_new(
    agent: Annotated[str, Ask.choice("Agent: ", base._names)] = "",
) -> None:
    """Start a new session with an agent in the worktree of this line, which
    must have no session: for work that goes on in a worktree whose session
    is gone."""
    row = _on_line()
    busy = _occupied(row.record)
    if busy:
        raise RigError(f"{busy} works in this worktree")
    await _start_in(row.record, base._profile(agent), pick=False)


@command(name="agent.worktree_project")
def agent_worktree_project() -> None:
    """Make the worktree of this line, or of this conversation, a project
    of its own and switch to it.  The file tree, the git panel, a search and
    a build then work on the worktree.  Its session still counts for the
    project that it was started from."""
    record = _target()
    frame = base._frame()
    root = Path(record.root)
    if not root.is_dir():
        raise RigError(f"{paths.abbreviate(root)} has gone")
    made = _project_of(record)
    if made is None:
        made = ed.workspaces.add(root, f"{_home(record).name}·{record.name}")
    frame.switch(made)
    ed.update_frames()


@command(name="agent.worktree_remove")
async def agent_worktree_remove() -> None:
    """Remove the worktree of this line, or of this conversation.  It is
    refused while an agent runs in the worktree.  The conversation of a
    session there that has ended, because its agent stopped or because it
    waits to be continued, is closed with it.  Its commits stay on its
    branch.  When it holds changes that are not committed, they are named
    and asked about first, because they would be lost."""
    record = _target()
    frame = base._frame()
    busy = alive_in(record)
    if busy:
        raise RigError(f"{busy} works in this worktree: agent.close ends its session")
    if _elsewhere(record):
        raise RigError("Another Rig has a session in this worktree")
    if record.path in _removing():
        raise RigError(f"The worktree {record.name} is being removed")
    base_commit = await _base(record)
    try:
        state = await worktree.state(record, base_commit)
    except worktree.Failed as exc:
        raise RigError(f"Git could not read the worktree {record.name}: {exc}") from None
    what = worktree.lost(state, _unsaved_in(record))
    force = False
    if what is not None:
        answer = await files.choice(
            f"In the worktree {record.name}, {what}. Remove it? The changes will be lost. "
            "(y yes, n no) ",
            {"y": "yes"},
        )
        if answer != "yes":
            ed.message(f"The worktree {record.name} was not removed")
            return
        force = True
    if alive_in(record):
        raise RigError("A session was started in this worktree meanwhile")
    try:
        await _remove(record, frame, force=force)
    except worktree.Failed as exc:
        # Git refuses a tree that it holds to be in use, such as one with submodules.
        answer = await files.choice(
            f"Git did not remove the worktree {record.name}: {exc}. Remove it all the "
            "same? (y yes, n no) ",
            {"y": "yes"},
        )
        if answer != "yes":
            ed.message(f"The worktree {record.name} was not removed")
            return
        if alive_in(record):
            raise RigError("A session was started in this worktree meanwhile") from None
        await _remove(record, frame, force=True)
    _refresh_lists()
