"""Standard commands: the budget for interruptions (doc/SUPERVISION.md 7).

An interruption is a bell with a message in the echo area.  A session that
the user does not look at interrupts at once when its agent asks something,
because the agent can do nothing until it is answered.  The notice of a
session that has finished or stopped is held until the user finishes
something: a save that the user asked for, the end of a build, a commit, or
the sending of a prompt.
What was held together is delivered as one message, and a notice whose
session is looked at first is dropped.

Which notices are held, joined and dropped is `Budget` in
`rig/agent/attention.py`, which needs no editor.  This file gives it the
sessions, the boundaries and the clock, and rings the bell.  It is a part of
the agent commands of `rig/std/agent.py`, kept apart for its length, and
uses what is private to that file.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any

from rig.agent import attention, hooks
from rig.agent.session import Session, agent_session_changed, agent_turn_ended
from rig.editor import ed
from rig.hooks import build_ended, git_committed
from rig.keymap import global_map
from rig.live import keep
from rig.options import Option, options
from rig.std import agent as base
from rig.std import agent_attention
from rig.std.agent_attention import AnySession
from rig.window import Frame

AT_ONCE = "at_once"
SLACK = 0.01  # seconds after its time that the timer runs, so that the time has come

Option(
    "agent_notify_when",
    str,
    "boundary",
    "When you are told of a session with an agent that is not on screen. With `boundary`, "
    "a session whose agent asks something rings the bell at once, at most once a minute, "
    "and one that has finished or stopped is said when you next save, commit, send a "
    "prompt, or a build ends. With `at_once` nothing waits: every request rings the bell.",
    choices=("boundary", AT_ONCE),
    group="Agents",
)
Option(
    "agent_hold_minutes",
    float,
    5.0,
    "The longest that a session which has finished or stopped waits to be said, in "
    "minutes, when you finish nothing in that time (`agent_notify_when`).",
    minimum=0.1,
    maximum=1440.0,
    group="Agents",
)


def budget() -> attention.Budget:
    """The notices that are held, and when the last interruptions were."""
    return keep("agent budget", attention.Budget)


@dataclass
class _Timer:
    """The timer that delivers what is held when no boundary comes."""

    handle: asyncio.TimerHandle | None = None


def _timer() -> _Timer:
    return keep("agent budget timer", _Timer)


def _frame() -> Frame | None:
    """The frame that has the keyboard, which is the one that is told."""
    frame = ed.last_frame
    return frame if frame is not None and frame.id in ed.frames else None


def _key() -> str:
    """The key that goes to the front of the queue, as a message names it."""
    keys = global_map.where_is("agent.next_waiting")
    return " ".join(keys) if keys else "agent.next_waiting"


def _longest() -> float:
    """The most seconds that a notice is held."""
    return float(ed.options.agent_hold_minutes) * 60


def _where(session: AnySession) -> str:
    return getattr(session.workspace, "name", "")


def _stale(notice: attention.Notice, sessions: list[AnySession], shown: set[int]) -> bool:
    """Whether NOTICE has nothing left to say: its session has gone, is on
    screen, was looked at since, or no longer waits as the notice says."""
    session: AnySession = notice.session
    if not any(session is other for other in sessions) or id(session.buffer) in shown:
        return True
    looked = session.attention.looked
    if looked is not None and looked >= notice.at:
        return True
    waits = session.waits()
    if waits is None:
        return True
    if notice.kind == attention.NEEDS:
        return not waits.asks
    if notice.kind == attention.FINISHED:
        return waits.kind != attention.FINISHED
    return waits.kind != attention.BLOCKED


def _prune() -> None:
    """Drop the notices that have nothing left to say."""
    found = budget()
    if not found.held:
        return
    sessions, shown = agent_attention.every(), agent_attention.on_screen()
    for notice in list(found.held):
        if _stale(notice, sessions, shown):
            found.drop(notice.session)


def _deliver(frame: Frame, found: attention.Interruption | None) -> None:
    """Interrupt the user in FRAME with FOUND, and count it."""
    if found is None:
        return
    if ed.options.agent_notify:
        frame.bell()
    ed.message(found.message, frame=frame)
    alone = len(found.notices) == 1
    who = agent_attention.name(found.notices[0].session) if alone else ""
    agent_attention.record().add(attention.INTERRUPTED, attention.now(), who, 0, len(found.notices))
    from rig.std import agent_board

    agent_board.changed()  # its first line counts the interruptions


def _schedule(*, again: bool = False) -> None:
    """Set the timer for the time at which what is held is delivered though
    no boundary comes, or take it away if nothing is held.  With AGAIN that
    time has come and nobody could be told: the timer is set for the time
    between two interruptions from now."""
    timer = _timer()
    if timer.handle is not None:
        timer.handle.cancel()
        timer.handle = None
    loop = ed.loop
    due = budget().due(_longest())
    if loop is None or due is None:
        return
    wait = attention.APART if again else max(0.0, due - attention.now()) + SLACK
    timer.handle = loop.call_later(wait, ed.guard, "telling of the sessions that wait", _tick)


def _tick() -> None:
    """The time of a notice that was held is up."""
    _timer().handle = None
    _prune()  # with or without a frame: a notice must not keep a session that has gone
    frame = _frame()
    if frame is None:
        # Nobody is there to be told.  The notices stay held, and the timer
        # tries again: no frame may have the keyboard before their time is
        # long past, and nothing else would deliver them then.
        _schedule(again=True)
        return
    _deliver(frame, budget().tick(attention.now(), _longest(), key=_key()))
    _schedule()


def notify(session: AnySession, kind: str, text: str, frame: Frame | None = None) -> bool:
    """SESSION, which the user does not look at, began to wait: KIND is
    `attention.NEEDS` if its agent asks something, `attention.FINISHED` if a
    turn has ended, and `attention.STOPPED` if its agent has stopped.  TEXT
    is the message if the user is told of this session alone.  FRAME is the
    frame to tell, where it is not the one that has the keyboard.

    A session that needs the user interrupts at once, unless the last
    interruption was less than a minute ago.  It is then held with the
    others, and no more is said than the status bar says.

    False if nothing was done about it: `agent_notify_when` is `at_once`,
    and the session did not come to need the user.  The caller then says
    what it said before there was a budget."""
    ration = ed.options.agent_notify_when != AT_ONCE
    needs = kind == attention.NEEDS
    if not ration and not needs:
        return False
    frame = frame if frame is not None else _frame()
    if frame is None and needs:
        return True  # nobody is there to be interrupted
    _prune()
    now = attention.now()
    notice = attention.Notice(kind, session, now, text)
    found = budget().arrive(notice, now, key=_key(), ration=ration)
    if frame is not None:
        _deliver(frame, found)
    _schedule()
    return True


def _at_boundary() -> None:
    _prune()
    frame = _frame()
    if frame is not None:
        _deliver(frame, budget().boundary(attention.now(), key=_key()))
    _schedule()


def boundary(*_: Any) -> None:
    """The user has finished something: what was held is delivered.  The
    hooks of a build and of a commit run this, and so do the commands that
    save a buffer for the user and that send a prompt.  The hook `after_save`
    does not: a buffer is also saved unasked, and by an agent's own tool.

    It is delivered once whatever ran this lets the event loop run again.
    A command that saves or commits says so after the hook has run, and its
    message would take the place of the notice, whose bell had rung."""
    if not budget().held:
        return
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        _at_boundary()  # nothing is running that could say more
        return
    loop.call_soon(ed.guard, "telling of the sessions that wait", _at_boundary)


# -- what makes a notice ---------------------------------------------------------------


def _title(session: Session) -> str:
    return session.named or session.title


def asked(session: Session) -> None:
    """The agent of SESSION asks for a permission.  Where the frame that
    has the keyboard does not show the conversation, the user is told."""
    frame = base.asked_frame(session)
    if frame is None or base._on_screen(session, frame):
        return
    text = f"{_title(session)} needs you ({_where(session)})"
    notify(session, attention.NEEDS, text, frame)


def _turn_ended(session: Session, reason: str) -> None:
    """A turn of SESSION has ended.  If the user does not look at the
    session, it is finished now, and its notice is held.  A turn that the
    user cancelled makes no notice: the user knows of it."""
    if reason == "cancelled":
        return
    waits = session.waits()
    if waits is None or waits.kind != attention.FINISHED:
        return
    if id(session.buffer) in agent_attention.on_screen():
        return
    notify(session, attention.FINISHED, f"{_title(session)} has ended its turn ({_where(session)})")


def _changed(session: Any = None, what: str = "state") -> None:
    """The agent of SESSION may have stopped.  One stop makes one notice,
    however many times a list of the sessions is told of it."""
    if what != "state" or not isinstance(session, Session) or session.state != "failed":
        return
    kept = session.attention
    if kept.blocked is None or kept.noticed == kept.blocked:
        return
    kept.noticed = kept.blocked
    if id(session.buffer) in agent_attention.on_screen():
        return
    notify(session, attention.STOPPED, f"{_title(session)} has stopped ({_where(session)})")


def _hold_changed(_value: Any = None, _buffer: Any = None) -> None:
    """The longest time that a notice is held was set: the timer is set anew."""
    _schedule()


def _when_changed(_value: Any = None, _buffer: Any = None) -> None:
    """`agent_notify_when` was set.  With `at_once` nothing is held, so what
    is held now is settled as it would have been had the option been so
    when it arrived: a session that needs the user is told of at once, and
    one that has finished or stopped has no notice."""
    found = budget()
    if ed.options.agent_notify_when != AT_ONCE or not found.held:
        return
    _prune()
    frame = _frame()
    for notice in list(found.held):
        # With no frame, nobody is there to be interrupted, and a request
        # has no notice either: nothing is delivered, and nothing counted.
        if frame is None or notice.kind != attention.NEEDS:
            found.drop(notice.session)
    if frame is not None:
        _deliver(frame, found.flush(attention.now(), key=_key()))
    _schedule()


options["agent_hold_minutes"].on_change.add(_hold_changed)
options["agent_notify_when"].on_change.add(_when_changed)
agent_turn_ended.add(_turn_ended)
agent_session_changed.add(_changed)
build_ended.add(boundary)
git_committed.add(boundary)


def reported(session: hooks.TerminalSession, before: str) -> None:
    """A hook of SESSION's program reported, and SESSION left the state
    BEFORE.  A prompt that the user sent in its terminal is a boundary."""
    if session.state == hooks.WORKING and before in (hooks.STARTED, hooks.DONE):
        boundary()
