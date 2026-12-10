"""Standard commands: which sessions with agents the user has looked at, and
the queue of those that wait (doc/SUPERVISION.md 4 and 5).

A session is looked at when its conversation, or the tab of its terminal,
is on screen in the frame that has the keyboard.  This file notes that after
each command and whenever the windows change, keeps the record of what
happened to each request, and has `agent.next_waiting`, which goes to the
session that has waited longest, in whatever project it is.

What a session keeps, and the order of the queue, are in
`rig/agent/attention.py`, which needs no editor.  This file is a part of the
agent commands of `rig/std/agent.py`, kept apart for its length, and uses
what is private to that file.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

import asyncio
from typing import Any, cast

from rig.agent import attention, hooks
from rig.agent.session import (
    Asking,
    Session,
    agent_permission_requested,
    agent_session_changed,
    agent_turn_ended,
)
from rig.agent.transcript import one_line
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import post_command, window_changed
from rig.live import keep
from rig.std import agent as base

# A session of either kind: both have `label`, `title`, `workspace`,
# `buffer`, `attention` and `waits()`.
AnySession = Session | hooks.TerminalSession


def record() -> attention.Record:
    """What happened to each request, for the measurement of section 11."""
    return keep("agent events", attention.Record)


def name(session: AnySession) -> str:
    """What the record calls SESSION.  A terminal session says that it is
    one, because its label may be a conversation's."""
    return session.label if isinstance(session, Session) else f"{session.label} (terminal)"


def every() -> list[AnySession]:
    """Every session, of every project and of both kinds: the conversations
    and then the terminal sessions, each oldest first."""
    return [*base.sessions(), *base.terminal_sessions()]


def queue() -> list[tuple[AnySession, attention.Waits]]:
    """The sessions that wait for the user, the one to go to first at the front."""
    return attention.queue((session, session.waits()) for session in every())


# -- looking ---------------------------------------------------------------------------


def on_screen() -> set[int]:
    """The identities of the buffers that are on screen in the frame that
    has the keyboard: a session whose buffer is one of them is looked at."""
    frame = ed.last_frame
    if frame is None or frame.id not in ed.frames:
        return set()
    return {id(view.buffer) for view in frame.views_in_order()}


def _watched() -> list[AnySession]:
    """The sessions that were on screen when `look` last ran."""
    return keep("agent sessions on screen", list[AnySession])


def look() -> None:
    """Note that the user looks at each session that is on screen in the
    frame that has the keyboard.  A session that was finished waits no
    longer, which the status bar and the board then show.

    A session that was on screen the last time is looked at once more,
    though it has left the screen since.  It was on screen until the windows
    changed, and what its agent wrote until then was seen as it arrived.
    That holds only while the frame that has the keyboard is still there.
    Nothing notes a look while entries arrive, so without this the board
    would count what the user watched as new once the conversation is
    hidden, which showing the board in its window does."""
    sessions = every()
    watched = _watched()
    frame = ed.last_frame
    if frame is None or frame.id not in ed.frames:
        # Nobody watches a frame that has gone, and nothing said when it
        # went: what was on screen in it was seen until an unknown time.
        watched.clear()
        return
    shown = on_screen() if sessions else set[int]()
    if not shown and not watched:
        return
    at = attention.now()
    finished: list[AnySession] = []
    before = list(watched)
    watched[:] = [session for session in sessions if id(session.buffer) in shown]
    for session in sessions:
        if id(session.buffer) not in shown and not any(session is other for other in before):
            continue
        waits = session.waits()
        if waits is not None and waits.kind == attention.FINISHED:
            finished.append(session)
        if isinstance(session, Session):
            seen = session.attention.look(at, session.transcript.serial)
            numbers = [asking.number for asking in session.waiting()]
        else:
            seen = session.attention.look(at)
            numbers = [session.attention.requests] if session.state == hooks.ASKING else []
        for number in numbers:
            if number > seen:
                record().add(attention.LOOKED, at, name(session), number)
    if finished:
        ed.update_frames()
    for session in finished:
        agent_session_changed.run(session, "state")


def _window_changed(_frame: Any) -> None:
    """Look once whatever changed the windows lets the loop run again.  No
    frontend draws anything before that, so a conversation that code showed
    and took away again in one step was never on a screen, and was not
    looked at.  For a command that waits for nothing, this is when it has
    finished.  One that waits looks where it first waits, with what is on
    screen then."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        look()  # nothing is running that could finish
        return
    loop.call_soon(ed.guard, "noting what the user looks at", look)


def _after_command(_command: Any) -> None:
    look()


def _turn_ended(_session: Session, _reason: str) -> None:
    """A turn that ends on screen has been seen.  One that ends elsewhere
    makes its session finished, which the status bar shows."""
    look()
    ed.update_frames()


def _arrived(session: Session, asking: Asking) -> None:
    """The agent of SESSION asks for a permission: the record keeps that,
    and later how the request went."""
    events, who = record(), name(session)
    events.add(attention.ARRIVED, asking.arrived, who, asking.number)

    def went(answer: asyncio.Future[dict[str, Any]]) -> None:
        chosen = False
        if not answer.cancelled() and answer.exception() is None:
            outcome: Any = answer.result().get("outcome")
            if isinstance(outcome, dict):
                chosen = cast(dict[str, Any], outcome).get("outcome") == "selected"
        kind = attention.ANSWERED if chosen else attention.DROPPED
        events.add(kind, attention.now(), who, asking.number)

    asking.answer.add_done_callback(went)
    look()
    from rig.std import agent_budget

    # After the record has the arrival, so that its events are in their order.
    agent_budget.asked(session)


def reported(session: hooks.TerminalSession, before: str) -> None:
    """A hook of SESSION's program reported, and SESSION left the state
    BEFORE.  The question of a program in a terminal is its request: it
    arrives when the program begins to ask, and it is answered when the
    program goes on or ends its turn."""
    events, who, at = record(), name(session), attention.now()
    number = session.attention.requests
    if before == hooks.ASKING:
        went = session.state in (hooks.WORKING, hooks.DONE)
        events.add(attention.ANSWERED if went else attention.DROPPED, at, who, number)
    if session.state == hooks.ASKING:
        events.add(attention.ARRIVED, at, who, number)
    look()


def gone(session: hooks.TerminalSession) -> None:
    """The program of SESSION has exited.  A question that it still asked
    was dropped: no hook reports the end of a program."""
    if session.state == hooks.ASKING:
        record().add(attention.DROPPED, attention.now(), name(session), session.attention.requests)


window_changed.add(_window_changed)
post_command.add(_after_command)
agent_turn_ended.add(_turn_ended)
agent_permission_requested.add(_arrived)


# -- the queue -------------------------------------------------------------------------


def show(session: AnySession) -> None:
    """Show SESSION in the frame of the command, in its own project.  A
    conversation whose agent asks for a permission has the cursor at the
    request, where the keys of a conversation answer it.  One whose agent
    asks for a form has the keyboard in the form's prompt, and no project
    is switched to.  Another conversation is shown as `agent.show` shows
    it, and a terminal session by its tab."""
    frame = base._frame()
    if isinstance(session, Session) and not session.waiting():
        asked = base.form_frame(session)
        if asked is not None:
            # A form is answered where it is asked, which is the prompt area
            # of the frame that had the keyboard, in whatever project.
            if asked is not frame:
                raise RigError(
                    f"{session.title} asks for a form, in the prompt area of another frame"
                )
            if frame.prompts:
                frame.focus_view(frame.prompts[-1].view)
            ed.message(f"{session.title} asks for a form, in the prompt area")
            return
    if session.workspace is not frame.workspace:
        if session.workspace not in list(ed.workspaces):
            raise RigError(f"The project of {session.title} is no longer there")
        held = base.form_in(frame)
        if held is not None:
            # A switch of projects closes what is asked in the prompt area,
            # and the agent would be told that its form was left.
            raise RigError(
                f"{held.title} asks for a form in the prompt area, which going to "
                f"{session.workspace.name} would close: fill it in, or leave it with C-g"
            )
        frame.switch(session.workspace)
    if isinstance(session, hooks.TerminalSession):
        base._show_terminal(frame, session)
        return
    view = base._show(session)
    asking = next(iter(session.waiting()), None)
    if asking is None:
        return
    # What was asked is in the buffer before the cursor is put there.
    session.flush()
    place = session.place_of(asking.entry) if asking.entry is not None else None
    if place is None:
        place = len(session.buffer)
    frame.focus_view(view)
    view.selections.set([(place, place)])
    view.reveal(place, "nearest")
    title = one_line(asking.request.tool_call.title or "") or "use a tool"
    ed.message(f"{session.title} asks: {title}")


def _form_elsewhere(session: AnySession, frame: Any) -> bool:
    """Whether SESSION waits for a form alone, which is asked in the prompt
    area of a frame that is not FRAME."""
    if not isinstance(session, Session) or session.waiting():
        return False
    asked = base.form_frame(session)
    return asked is not None and asked is not frame


@command(name="agent.next_waiting")
def agent_next_waiting() -> None:
    """Go to the session with an agent that has waited longest for you, in
    whatever project it is.  A session whose agent asks for something comes
    before one whose turn has ended.  The request is answered where it is
    shown, with the keys of a conversation.  From a session that waits,
    this goes to the one after it, so pressing it again steps through all
    that wait.  On the list of the sessions it goes to the session's line,
    where the keys of the list answer."""
    frame = base._frame()
    waiting = [session for session, _ in queue()]
    if not waiting:
        raise RigError("No session with an agent waits for you")
    if base.board_rows(frame.focus.buffer) is not None:
        from rig.std import agent_board

        # On the board, the cursor goes to the line of the session.
        agent_board.next_waiting(frame.focus, waiting)
        return
    # A form that is asked in another frame cannot be answered from this
    # one.  Its session is passed over while another session waits, so that
    # the key does not stop at it.
    far = [session for session in waiting if _form_elsewhere(session, frame)]
    order = [session for session in waiting if session not in far] or waiting
    buffer = frame.focus.buffer
    here = base.session_of(buffer) or base.terminal_session_of(buffer)
    if here is None and any(frame.focus is prompt.view for prompt in frame.prompts):
        # The keyboard is in the prompt area: a form that is asked there is
        # where the user is.
        here = base.form_in(frame)
    rest = attention.after(order, here)
    target = rest[0] if rest else order[0]
    show(target)
    if rest or (isinstance(target, Session) and base.form_frame(target) is not None):
        return
    # There was nowhere else to go, and the message says why.
    others = [session for session in far if session is not target]
    if others:
        ed.message(f"{others[0].title} asks for a form, in the prompt area of another frame")
    else:
        ed.message(f"{target.title} is the only session that waits")
