"""Standard commands: the board, which is the list of every session with an
agent (doc/SUPERVISION.md 6).

`agent.list` shows it.  It has one line for each session, of every project
and of both kinds.  A line says what its agent is doing and what has changed
since the user last looked at the session, and the keys of the board act on
the session of the line that the cursor is on: they show it, answer its
request, or compare its change.

The order of the lines is the user's (decision S7).  A new session goes to
the end, and a line moves only when the user moves it or pins it.  The user
can also give a line a note and a group, and have the board show the lines
of one group only.  What the order is, given the moves, the pins and the
group that is shown, is in `rig/agent/attention.py`.

The board is written again as the sessions change, at most four times a
second, and the cursor of a window stays on its session.

What a line says is in `rig/agent/attention.py`, which needs no editor.  This
file is a part of the agent commands of `rig/std/agent.py`, kept apart for
its length, and uses what is private to that file.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from typing import Annotated, Any, cast

from rig.agent import attention, hooks, status
from rig.agent.session import Session, agent_session_changed
from rig.agent.transcript import FACE_ASKING, KINDS, Entry, difference, one_line
from rig.commands import KeyText, command
from rig.editor import ed
from rig.errors import Quit, RigError
from rig.hooks import post_command, window_changed
from rig.keymap import Keymap
from rig.live import keep
from rig.live.run import SpecialMode, finish_special
from rig.selection import SelectionSet
from rig.std import agent as base
from rig.std import agent_attention, agent_budget
from rig.std.agent_attention import AnySession
from rig.text.buffer import Buffer
from rig.window import View

LAYER = "agent-board"  # the faces of the board
STATE_EVERY = 0.25  # seconds between two writes when a session changed state
NOW_EVERY = 1.0  # the same when what an agent does changed, and nothing else
IDLE = "idle"  # what is said of a session that neither works nor waits
# What the Now column says of a session that has no tool call to name.
IN_TERMINAL = "in the terminal panel"
FORM = "asks for a form"
SIGN_IN = "needs a sign-in: agent.login"
# In the locals of the board: the group whose lines alone are shown.
SHOWN = "agent_board_group"


class AgentBoardMode(SpecialMode):
    positions = False  # a list of the sessions, not text to go to a line of
    """The mode of the board.  Only Rig writes there, so a plain key is a
    command, and it is about the session of the line."""

    name = "agent-board"
    label = "Sessions"
    keymap = Keymap("agent-board")


_keys = cast(Keymap, AgentBoardMode.keymap)
for _key, _command in {
    "<return>": "agent.board_open",
    "a": "agent.allow",
    "A": "agent.allow_always",
    "r": "agent.reject",
    "R": "agent.reject_always",
    "d": "agent.diff",
    "v": "agent.review",
    "N": "agent.next_waiting",
    "M-<up>": "agent.board_move_up",
    "M-<down>": "agent.board_move_down",
    "*": "agent.board_pin",
    ";": "agent.board_note",
    "G": "agent.board_group",
    **{str(digit): "agent.board_show_group" for digit in range(10)},
    "n": "next_line",
    "p": "previous_line",
    "g": "agent.list",
    "q": "quit_window",
}.items():
    _keys.bind(_key, _command)


# -- what a line says ------------------------------------------------------------------


def _seen() -> dict[int, tuple[tuple[int, int, int], attention.Since]]:
    """What each conversation gained since the user last looked, by the
    identity of its session, with the three numbers that it was counted at:
    the serial number of the conversation, that of the last look, and how
    many times a tool call has changed.  The count reads the entries of a
    turn or more, and nothing that it counts changes while the three stay
    as they are.  A tool call that changes may name a file that it did not
    name before, and takes no serial number."""
    return keep("agent board since", dict[int, tuple[tuple[int, int, int], attention.Since]])


def since(session: Session, shown: set[int] | None = None) -> attention.Since:
    """What the conversation of SESSION gained since the user last looked
    at it.  Nothing, while the user looks at it: what is on screen in the
    frame that has the keyboard is seen as it arrives.  SHOWN is what
    `agent_attention.on_screen` gives, for a caller that has it already."""
    if id(session.buffer) in (agent_attention.on_screen() if shown is None else shown):
        return attention.Since()
    transcript = session.transcript
    key = (transcript.serial, session.attention.serial, transcript.tool_changes)
    found = _seen().get(id(session))
    if found is None or found[0] != key:
        counted = attention.since(transcript.entries, session.attention.serial)
        found = _seen()[id(session)] = (key, counted)
    return found[1]


def _tool(entry: Entry) -> str:
    """A tool call as the Now column names it: its kind as a word and its
    title, such as "Run: git push".  A title that begins with the word is
    not given it twice."""
    title = one_line(entry.title)
    if entry.tool_kind == "other" and title:
        return title
    kind = KINDS.get(entry.tool_kind, entry.tool_kind)
    if not title or title.lower().startswith(kind.lower()):
        return title or kind
    return f"{kind}: {title}"


def _now(session: Session) -> str:
    """What the agent of SESSION does now: the request that waits, the tool
    call that runs, or the last one that ended."""
    asking = next(iter(session.waiting()), None)
    if asking is None:
        if base.form_frame(session) is not None:
            return FORM
        if session.state == "signed_out":
            return SIGN_IN
    found = attention.doing(session.transcript.entries, asking.entry if asking else None)
    if found is not None:
        return _tool(found)
    # A request for a tool call that the conversation does not show.
    return one_line(asking.request.tool_call.title or "") or "use a tool" if asking else ""


def row(session: AnySession, at: float, shown: set[int] | None = None) -> tuple[attention.Row, str]:
    """What the board says of SESSION at the time AT, and the count of the
    first line that the session is part of.  SHOWN is as for `since`."""
    waits = session.waits()
    if isinstance(session, Session):
        said = status._conversation(session)
        project = base.project_and_branch(session)
    else:
        said = status._terminal(session)
        project = str(getattr(session.workspace, "name", ""))
    # A session that neither works nor waits is idle, or has ended.
    state = session.state if isinstance(session, Session) and session.state == "ended" else IDLE
    words, count = said if said is not None else (state, state)
    since_when = waits.since if waits is not None else None
    if since_when is None and count == status.WORKING:
        since_when = session.attention.changed
    kind = waits.kind if waits is not None else None
    age = at - since_when if since_when is not None else None
    mine = session.board
    found = attention.Row(
        session.label,
        project,
        words,
        kind,
        age,
        IN_TERMINAL,  # a terminal has no conversation that Rig can read (section 4)
        note=mine.note,
        pinned=mine.pinned,
        group=mine.group,
    )
    if isinstance(session, Session):
        steps = session.transcript.plan
        done = sum(1 for step in steps if step.status == "completed")
        found = replace(
            found,
            now=_now(session),
            since=since(session, shown).words(),
            plan=(done, len(steps)) if steps else None,
        )
    return found, count


# -- the order, which is the user's ----------------------------------------------------


def _place(session: AnySession) -> attention.Place:
    return session.board


def order() -> list[AnySession]:
    """Every session, in the user's order.  A session that has no place yet
    is given the one after the last, here: it is new, and goes to the end.
    It keeps that place whatever is started after it.  `changed` calls
    this when a session starts, whether the board is shown or not, so the
    sessions of both kinds are in the order in which they were started."""
    found = attention.in_order(agent_attention.every(), _place)
    last = max((s.board.rank for s in found if s.board.rank is not None), default=-1)
    for session in found:
        if session.board.rank is None:
            last += 1
            session.board.rank = last
    return found


def shown_group(buffer: Buffer) -> int | None:
    """The group whose lines alone the board BUFFER shows, or None if it
    shows every line."""
    found: Any = buffer.locals.get(SHOWN)
    return found if isinstance(found, int) else None


@dataclass
class Text:
    """The board as text.  `rows` has the session of each line that has
    one, by the number of the line.  `blocked` are the lines of the
    sessions that are blocked.  `ages` are the times that the lines give,
    in seconds."""

    text: str
    rows: dict[int, AnySession]
    blocked: list[int]
    ages: list[float]


def text(at: float, show: int | None = None) -> Text:
    """The board at the time AT: a line that counts the sessions by state,
    and a line for each session, in the user's order with the pinned lines
    first.  With SHOW, only the sessions of that group have a line.  The
    first line counts every session all the same."""
    shown = agent_attention.on_screen()
    every = order()
    counts = {status.NEED: 0, status.DONE: 0, status.WORKING: 0, IDLE: 0}
    said: dict[int, attention.Row] = {}
    for session in every:
        said[id(session)], count = row(session, at, shown)
        counts[count] = counts.get(count, 0) + 1
    found = [(session, said[id(session)]) for session in attention.arranged(every, _place, show)]
    wide = attention.widths(told for _, told in found)
    group = None if show is None else (show, len(found))
    lines = [attention.head(counts, group, agent_budget.budget().count(at)), ""]
    rows: dict[int, AnySession] = {}
    blocked: list[int] = []
    for session, told in found:
        number = len(lines) + 1
        rows[number] = session
        if told.waits == attention.BLOCKED:
            blocked.append(number)
        lines.append(attention.line(told, wide))
    ages = [told.age for _, told in found if told.age is not None]
    return Text("\n".join(lines) + "\n", rows, blocked, ages)


# -- writing ---------------------------------------------------------------------------


def board() -> Buffer | None:
    """The board, if it has been made."""
    buffer = ed.buffers.get(base.LIST)
    return buffer if buffer is not None and base.board_rows(buffer) is not None else None


def _views(buffer: Buffer) -> list[View]:
    """The views that show BUFFER on a screen."""
    return [v for frame in ed.frames.values() for v in frame.views.values() if v.buffer is buffer]


def _cursors(buffer: Buffer) -> list[SelectionSet]:
    """Every cursor that there is in BUFFER: that of each view that shows
    it, on a screen or put away with a project that is not showing, and the
    one that a view keeps there while it shows another buffer.  Each of
    them is a place that a key may act at when its view shows the board
    again, so each is kept on its session."""
    found = [view.selections for view in _views(buffer)]
    for workspace in ed.workspaces:
        for arrangement in workspace.arrangements.values():
            found += [v.selections for v in arrangement.views.values() if v.buffer is buffer]
    remembered: Any = buffer.locals.get("_view_selections")
    if isinstance(remembered, dict):
        kept = cast(dict[int, SelectionSet], remembered)
        found += [selections for selections in kept.values() if selections not in found]
    return found


def _line_of(rows: dict[int, AnySession], session: AnySession) -> int | None:
    return next((number for number, other in rows.items() if other is session), None)


def write(buffer: Buffer) -> None:
    """Write the board again.  Only what differs is written.  The cursor of
    each window stays on its session, wherever the line of that session now
    is, and at its place in the line.  That holds for a window that does
    not show the board now, too (`_cursors`).  When its session has gone, the
    cursor goes to the first line, which has no session: the line that it
    was on may hold another session now, and a key that was meant for the
    one that went must not answer that one."""
    pace = _pace()
    if pace.timer is not None:
        pace.timer.cancel()
        pace.timer = None
    pace.stale = False
    loop = ed.loop
    if loop is not None:
        pace.written = loop.time()
    found = text(attention.now(), shown_group(buffer))
    was = base.board_rows(buffer) or {}
    cursors: list[tuple[SelectionSet, AnySession | None, int, int]] = []
    for selections in _cursors(buffer):
        line, column = buffer.line_offset(selections.primary.head.pos)
        cursors.append((selections, was.get(line), line, column))
    # Every session is counted, with a line or without: the first line
    # needs the state of each, whichever group is shown.
    live = {id(session) for session in agent_attention.every()}
    for key in [key for key in _seen() if key not in live]:
        del _seen()[key]  # of a session that has gone
    buffer.locals[base.BOARD] = found.rows
    start, end, new = difference(buffer.text, found.text)
    if start != end or new:
        buffer.read_only = False
        buffer.replace(start, end, new)
        finish_special(buffer)
        layer = buffer.layer(LAYER)
        layer.clear()
        for line in found.blocked:
            layer.add(buffer.line_start(line), buffer.line_end(line), face=FACE_ASKING)
        for selections, session, line, column in cursors:
            if session is not None:
                line = _line_of(found.rows, session) or 1
            line = max(1, min(line, buffer.line_count))
            at = min(buffer.line_start(line) + column, buffer.line_end(line))
            if selections.primary.head.pos != at:
                selections.set([(at, at)])
        ed.update_frames()
    if loop is not None and found.ages and _views(buffer):
        # A time that a line gives grows old while nothing else changes.
        wait = min(attention.until_older(age) for age in found.ages)
        _later(max(wait, STATE_EVERY))
    for frame in list(ed.frames.values()):
        # A request that arrived on the line of the cursor is shown whole
        # before a key of the board can answer it.
        if frame.focus.buffer is buffer:
            _echo_in(frame)


@dataclass
class _Pace:
    """When the board was last written, on the loop's clock, and the timer
    of the write that is to come, with the time that it is set for.  `stale`
    is whether something has changed that was not written, because no view
    showed the board."""

    written: float = 0.0
    timer: asyncio.TimerHandle | None = None
    due: float = 0.0
    stale: bool = False


def _pace() -> _Pace:
    return keep("agent board pace", _Pace)


def _write_now() -> None:
    """The time of a write has come.  A board that no view shows is not
    written, whatever set the time: its times would stop growing old with
    that write, and the cursor that its window comes back with is kept for
    the text that the window last showed."""
    pace = _pace()
    pace.timer = None
    buffer = board()
    if buffer is None:
        return
    if not _views(buffer):
        pace.stale = True
        return
    write(buffer)


def _later(wait: float) -> None:
    """Have the board written in WAIT seconds, unless it is to be written
    before that already."""
    loop = ed.loop
    if loop is None:
        return
    pace = _pace()
    due = loop.time() + wait
    if pace.timer is not None:
        if pace.due <= due:
            return
        pace.timer.cancel()
    pace.due = due
    pace.timer = loop.call_later(wait, ed.guard, "writing the list of sessions", _write_now)


def changed(_session: Any = None, what: str = "state") -> None:
    """Something that the board says of a session has changed.  The board
    is written again a quarter of a second after it was last written, or at
    once if that is past.  When only what an agent does has changed, it is
    written a second after it was last written.  A board that no window
    or panel shows is not written: it is when it is shown again.

    A session that has just started has no place in the user's order, and
    gets the last one now.  Its line would otherwise wait for its place
    until the board is next written, and a conversation would then come
    before a terminal session that was started before it."""
    if isinstance(_session, (Session, hooks.TerminalSession)) and _session.board.rank is None:
        order()
    buffer = board()
    if buffer is None:
        return
    if not _views(buffer):
        _pace().stale = True
        return
    loop = ed.loop
    if loop is None:
        _write_now()  # nothing runs that could write it later
        return
    every = STATE_EVERY if what == "state" else NOW_EVERY
    _later(max(0.0, _pace().written + every - loop.time()))


def _window_changed(_frame: Any) -> None:
    """The board may be on screen now, with what changed while it was not
    and with times that have grown old.  Or the user may look at another
    session, whose line then has nothing new."""
    changed()


agent_session_changed.add(changed)
window_changed.add(_window_changed)


# -- the request of the line ---------------------------------------------------------------


def _said() -> dict[int, tuple[Any, int]]:
    """For each view of the board, the session and the number of the
    request that the echo area was last given there."""
    return keep("agent board requests", dict[int, tuple[Any, int]])


def _echo(_command: Any = None) -> None:
    """After a command, show the request of the line that the cursor of
    the board is on, if the board has the keyboard."""
    frame = ed.frame
    if frame is None or base.board_rows(frame.focus.buffer) is None:
        return
    if _pace().stale:
        # A command showed the board, which was not written while no view
        # showed it.
        write(frame.focus.buffer)  # which shows the request too
    else:
        _echo_in(frame)


def _echo_in(frame: Any) -> None:
    """Show the whole request of the line that the cursor is on in the echo
    area of FRAME, in which the board has the keyboard.  It is shown once
    for each request: the line has room for its start only.  A key of the
    board then answers it.  This runs after each command there, and each
    time the board is written, which is when a request arrives."""
    view = frame.focus
    said = _said()
    live = {key for other in ed.frames.values() for key in other.views}
    for key in [key for key in said if key not in live]:
        said.pop(key)  # of a view that has gone
    session = base.on_line(view)
    number = 0
    words = ""
    if isinstance(session, Session):
        asking = next(iter(session.waiting()), None)
        if asking is not None:
            number, words = asking.number, base._question(session, asking)
        elif base.form_frame(session) is not None:
            number, words = -1, f"{session.title} asks for a form, in the prompt area"
    elif session is not None and session.state == hooks.ASKING:
        number = session.attention.requests
        words = f"{session.title} asks in its terminal: <return> shows it"
    now = (session, number)
    if said.get(view.id) == now:
        return
    said[view.id] = now
    if words:
        ed.message(words, frame=frame)


post_command.add(_echo)


def check_shown(frame: Any, session: Session, asking: Any) -> None:
    """A key of the board is about to answer ASKING, the oldest request of
    SESSION.  Refuse unless the echo area of FRAME has shown that request.
    The board is written a moment after a request arrives, so the oldest
    request may be another than the one that the line and the echo area
    showed when the key was pressed.  That one is shown now, and the next
    key answers it."""
    view = frame.focus
    shown = (session, asking.number)
    if _said().get(view.id) == shown:
        return
    _said()[view.id] = shown
    raise RigError(f"Not answered: this request is new. {base._question(session, asking)}")


# -- commands --------------------------------------------------------------------------


@command(name="agent.list")
def agent_list() -> None:
    """Show the board: every session with an agent on one line, with its
    project, its state and since when, what its agent does now, what has
    changed since you last looked at it, and how far its plan is.  `!`
    marks a session that needs you, and `+` one whose turn has ended.

    <return> shows the session of the line, at the first thing that you
    have not seen.  `a`, `A`, `r` and `R` answer its request, `d` compares
    the change that it asks about, and `v` lists what its last turn changed.
    `N` goes to the line of the session that has waited longest, and `g`
    writes the board again.

    The order of the lines is yours: a new session goes to the end, and no
    line moves by itself.  `M-<up>` and `M-<down>` move the line, `*` pins
    it above the others, `;` gives it a note, and `G` a group.  `1` to `9`
    show the lines of that group only, and `0` shows all."""
    if not agent_attention.every():
        raise RigError("There are no sessions with an agent")
    buffer = ed.buffers.get(base.LIST) or ed.buffers.new(base.LIST)
    if not isinstance(buffer.mode, AgentBoardMode):
        buffer.set_mode(AgentBoardMode)
        buffer.option_values.update({"wrap": False, "line_numbers": "off"})
    first = base.board_rows(buffer) is None
    was_shown = any(view.buffer is buffer for view in base._frame().views_in_order())
    # It is shown before it is written.  A window that shows it again has
    # the cursor where it was in the text that it last showed, and the
    # write then keeps that cursor on its session.
    view = ed.show(buffer, base.BOARD_ROLE, focus=True)
    write(buffer)
    if first or (not was_shown and base.on_line(view) is None):
        # On the line of the first session, where the keys of the board act.
        at = buffer.line_start(min(3, buffer.line_count))
        view.selections.set([(at, at)])


def _board_view() -> View:
    view = base._frame().focus
    if base.board_rows(view.buffer) is None:
        raise RigError("This is for the list that agent.list shows")
    return view


@command(name="agent.board_open")
def agent_board_open() -> None:
    """Show the session of this line of the board.  A conversation has the
    cursor at the first thing in it that you have not seen, and if you have
    seen it all it is shown as `agent.show` shows it.  A session in a
    terminal is shown by its tab."""
    session = base.on_line(_board_view())
    if session is None:
        raise RigError("No session is on this line")
    # What was not seen is found before the conversation is shown, and seen.
    first = since(session).first if isinstance(session, Session) else None
    agent_attention.show(session)
    if first is None or not isinstance(session, Session):
        return
    if not session.waiting() and base.form_frame(session) is not None:
        return  # the keyboard is in the form that its agent asks for
    frame = base._frame()
    view = next((w for w in frame.windows() if w.buffer is session.buffer), None)
    session.flush()  # the entry is in the buffer before the cursor is put there
    place = session.place_of(first)
    if view is None or place is None:
        return
    frame.focus_view(view)
    view.selections.set([(place, place)])
    view.reveal(place, "top")


def _line() -> tuple[View, AnySession]:
    """The board's view that has the keyboard, and the session of the line
    that its cursor is on."""
    view = _board_view()
    session = base.on_line(view)
    if session is None:
        raise RigError("No session is on this line")
    return view, session


def _written() -> None:
    """Write the board at once, after the user changed something of a line.
    The cursor of each window stays on its session, so the cursor of the
    line that moved goes with it."""
    buffer = board()
    if buffer is not None:
        write(buffer)
        frame = ed.frame
        if frame is not None and frame.focus.buffer is buffer:
            frame.focus.reveal(frame.focus.cursor.pos, "nearest")


def _move(by: int) -> None:
    view, session = _line()
    show = shown_group(view.buffer)
    every = order()
    found = attention.moved(every, _place, session, by, show)
    if found is None:
        end = "first" if by < 0 else "last"
        pins = {other.board.pinned for other in attention.arranged(every, _place, show)}
        if len(pins) < 2:
            raise RigError(f"{session.label} has the {end} line")
        kind = "pinned lines" if session.board.pinned else "lines that are not pinned"
        raise RigError(f"{session.label} has the {end} of the {kind}")
    for rank, other in enumerate(found):
        other.board.rank = rank
    _written()


@command(name="agent.board_move_up")
def agent_board_move_up() -> None:
    """Move this line of the board up by one line.  The order of the lines
    is yours, and it is kept.  A pinned line moves among the pinned lines,
    and another line among the others."""
    _move(-1)


@command(name="agent.board_move_down")
def agent_board_move_down() -> None:
    """Move this line of the board down by one line.  The order of the
    lines is yours, and it is kept.  A pinned line moves among the pinned
    lines, and another line among the others."""
    _move(1)


@command(name="agent.board_pin")
def agent_board_pin() -> None:
    """Pin this line of the board, or free it if it is pinned.  Pinned
    lines are first, in the order that you gave them, and `*` marks them.
    A line that is freed goes back to its place among the others."""
    _, session = _line()
    session.board.pinned = not session.board.pinned
    _written()


@command(name="agent.board_note")
async def agent_board_note(note: str | None = None) -> None:
    """Ask for your note about the session of this line of the board, which
    the last column shows.  An empty answer takes the note away."""
    _, session = _line()
    said = note
    if said is None:
        said = await ed.minibuffer.read(f"Note for {session.label}: ", initial=session.board.note)
    session.board.note = one_line(said)
    _written()


async def _ask_group(question: str) -> str:
    """The key that answers QUESTION, which asks for a group.  Nothing for
    a key that means no group."""
    frame = base._frame()
    frame.show_keys(question)
    try:
        key = await ed.read_key()
    finally:
        frame.clear_keys()
    if key in ("C-g", "<escape>"):
        raise Quit("cancelled")
    return "" if key in ("<return>", "<backspace>", "<delete>") else key


def _group(given: str) -> int | None:
    """The group that GIVEN names: a digit from 1 to 9, or nothing or 0 for
    no group."""
    given = given.strip()
    if given in ("", "0"):
        return None
    if len(given) == 1 and given.isascii() and given.isdigit():
        return int(given)
    raise RigError(f"{given} is not a group: a group is a digit from 1 to 9")


@command(name="agent.board_group")
async def agent_board_group(group: str | None = None) -> None:
    """Give the session of this line of the board a group, which is a digit
    from 1 to 9, or take its group away with <return>.  The digit is shown
    before the line.  On the board, the key of a group then shows the lines
    of that group only, and `0` shows all."""
    _, session = _line()
    if group is None:
        group = await _ask_group(f"Group of {session.label}, 1 to 9, or <return> for none: ")
    session.board.group = _group(group)
    _written()


@command(name="agent.board_show_group")
async def agent_board_show_group(group: Annotated[str, KeyText] = "") -> None:
    """Show on the board only the lines of the group whose digit was
    pressed, from 1 to 9.  `0` shows the lines of every session again.  The
    first line of the board says which group is shown.  Run by its name,
    the command has no digit, and asks for one."""
    view = _board_view()
    if not group.strip():
        group = await _ask_group("Show the group, 1 to 9, or <return> for all: ")
    buffer = view.buffer
    session = base.on_line(view)
    show = _group(group)
    if show is not None and not any(s.board.group == show for s in agent_attention.every()):
        raise RigError(f"No session is in group {show}: G gives the session of a line a group")
    buffer.locals[SHOWN] = show
    write(buffer)
    if session is None or _line_of(base.board_rows(buffer) or {}, session) is None:
        # The line that the cursor was on is not shown now, or had no
        # session: the cursor goes to the first line that has one.
        at = buffer.line_start(min(3, buffer.line_count))
        view.selections.set([(at, at)])
    view.reveal(view.cursor.pos, "nearest")


def next_waiting(view: View, waiting: list[AnySession]) -> None:
    """`agent.next_waiting` on the board: the cursor of VIEW goes to the
    line of the session at the front of WAITING, which is the queue.  From
    the line of a session that waits, it goes to the session after it.
    While the board shows one group only, the sessions of the other groups
    have no line to go to, and are passed over.  A message that there is
    nowhere else to go then says how many of them wait."""
    buffer = view.buffer
    write(buffer)  # a session that has just begun to wait has its line
    show = shown_group(buffer)
    hidden = 0  # the sessions that wait and have no line
    if show is not None:
        every = len(waiting)
        waiting = [session for session in waiting if session.board.group == show]
        hidden = every - len(waiting)
        if not waiting:
            others = "1 session waits" if every == 1 else f"{every} sessions wait"
            raise RigError(f"No session of group {show} waits for you. {others}: 0 shows all")
    rest = attention.after(waiting, base.on_line(view))
    target = rest[0] if rest else waiting[0]
    line = _line_of(base.board_rows(buffer) or {}, target)
    if line is None:
        raise RigError(f"{target.title} has no line here")
    at = buffer.line_start(line)
    view.selections.set([(at, at)])
    view.reveal(at, "nearest")
    if rest:
        return
    if hidden:
        others = "1 other session waits" if hidden == 1 else f"{hidden} other sessions wait"
        ed.message(
            f"{target.title} is the only session of group {show} that waits. {others}: 0 shows all"
        )
    else:
        ed.message(f"{target.title} is the only session that waits")
