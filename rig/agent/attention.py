"""What a session keeps of the user's attention, the queue of the sessions
that wait, what the board says of a session, the order of its lines, which
is the user's, and the budget for interruptions (doc/SUPERVISION.md 3 to 7).

Nothing of the editor's is imported here.  Every time is a reading of `now`
that is given to a function, so that the parts are pure and a unit test can
cover them.  `rig/std/agent_attention.py` is what calls them with the
sessions of an editor.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from rig.agent.transcript import Entry

# How a session waits (section 3).
BLOCKED = "blocked"  # its agent can do nothing until the user acts
FINISHED = "finished"  # a turn has ended, and the user has not looked since

# The kinds of event that the record keeps.
ARRIVED = "arrived"  # a request for the user arrived
LOOKED = "looked"  # the session of a request that waits was looked at
ANSWERED = "answered"  # the user answered the request
DROPPED = "dropped"  # the request went with its turn or its agent, and nobody answered
INTERRUPTED = "interrupted"  # an interruption was delivered: a bell with a message
EVENTS = 1000  # that the record keeps

# The kinds of notice (section 7).  A session that needs the user interrupts
# at once, and the notice of one that has finished or stopped is held.
NEEDS = "needs"  # its agent asks something, and can do nothing until it is answered
STOPPED = "stopped"  # its agent has stopped
APART = 60.0  # seconds that two interruptions are apart, at the least
HOUR = 3600.0  # seconds of which the board counts the interruptions

# The mark of urgency of a line of the board, by how its session waits.
MARKS = {BLOCKED: "!", FINISHED: "+"}
PIN = "*"  # the mark of a line that the user pinned
NOW_WIDTH = 40  # the most characters of what an agent does now that a line shows
# The statuses of a tool call that has ended, as in `rig.agent.transcript`.
ENDED = ("completed", "failed", "cancelled")


def now() -> float:
    """The clock of every time here.  It only goes forward, and its
    readings are compared with each other and with nothing else."""
    return time.monotonic()


class Waits(NamedTuple):
    """That a session waits: `kind` is BLOCKED or FINISHED, and `since` is
    when it began to.  `asks` says of a blocked session that its agent asks
    the user something, which an answer settles.  A session that needs a
    sign-in or has stopped is blocked and asks nothing."""

    kind: str
    since: float
    asks: bool = False


@dataclass
class Attention:
    """What one session keeps of the user's attention."""

    # When the user last looked at the session, or None if never.
    looked: float | None = None
    # The serial number of the last entry of the conversation at that
    # moment.  A terminal session has no conversation, and keeps 0.
    serial: int = 0
    # Since when the session is blocked by something that is not a
    # question of its agent's: a sign-in, or an agent that stopped.  A
    # question keeps its own time.
    blocked: float | None = None
    # When the last turn ended, or None while one runs and before the first.
    ended: float | None = None
    # When the session's state last changed, or None if it never has.
    changed: float | None = None
    # How many requests the session has made, which numbers them in the
    # record, and the number of the newest that the user has looked at.
    requests: int = 0
    seen: int = 0
    # The time of `blocked` at which a notice was made of the session's
    # stop, so that one stop makes one notice (section 7).
    noticed: float | None = None

    def look(self, at: float, serial: int = 0) -> int:
        """The user looks at the session at the time AT, when the last
        entry of its conversation has the serial number SERIAL.  This gives
        the number of the newest request that had been looked at before: a
        request with a higher number is looked at for the first time."""
        seen, self.seen = self.seen, self.requests
        self.looked, self.serial = at, serial
        return seen

    def waits(self, asked: float | None = None) -> Waits | None:
        """Whether the session waits, and since when.  ASKED is when the
        oldest question of its agent's that waits arrived, or None if it
        asks nothing.  A session is blocked since the earliest of what
        blocks it.  A turn that ended at the moment the user looked was seen."""
        since = [at for at in (asked, self.blocked) if at is not None]
        if since:
            return Waits(BLOCKED, min(since), asked is not None)
        if self.ended is not None and (self.looked is None or self.looked < self.ended):
            return Waits(FINISHED, self.ended)
        return None


def queue[T](found: Iterable[tuple[T, Waits | None]]) -> list[tuple[T, Waits]]:
    """The sessions of FOUND that wait, in the order of section 5.  The
    sessions whose agents ask something come first, the one that has waited
    longest at the front.  The other blocked sessions follow, which need a
    sign-in or have stopped, and then the finished ones, each group in the
    same order.  Two that began to wait at the same moment stay in the order
    in which they were given."""

    def place(waits: Waits) -> tuple[int, float]:
        group = 2 if waits.kind != BLOCKED else 0 if waits.asks else 1
        return group, waits.since

    waiting = [(session, waits) for session, waits in found if waits is not None]
    return sorted(waiting, key=lambda pair: place(pair[1]))


def after[T](order: Sequence[T], here: T | None) -> list[T]:
    """ORDER as it is stepped through from HERE: what follows HERE, and
    then what precedes it.  HERE itself is left out, because it is where
    the user is already.  The whole of ORDER if HERE is not in it."""
    for index, session in enumerate(order):
        if session is here:
            return [*order[index + 1 :], *order[:index]]
    return list(order)


@dataclass(frozen=True)
class Event:
    """Something that happened to a request, for the measurement of section 11."""

    kind: str  # ARRIVED, LOOKED, ANSWERED, DROPPED or INTERRUPTED
    at: float
    # The label of the session.  That of an interruption is the session of
    # its notice, or empty if it delivered the notices of several sessions.
    session: str
    request: int  # the session's own number for the request, and 0 for an interruption
    notices: int = 0  # how many notices an interruption delivered


class Record:
    """The last SIZE events, oldest first.  It is in memory only (A10)."""

    def __init__(self, size: int = EVENTS) -> None:
        self._events: deque[Event] = deque(maxlen=size)

    def add(self, kind: str, at: float, session: str, request: int, notices: int = 0) -> None:
        self._events.append(Event(kind, at, session, request, notices))

    def events(self) -> list[Event]:
        return list(self._events)

    def __len__(self) -> int:
        return len(self._events)


# -- the budget for interruptions (section 7) ------------------------------------------


@dataclass(frozen=True)
class Notice:
    """That a session began to wait while the user did not look at it.
    `kind` is NEEDS, FINISHED or STOPPED, `session` is whatever stands for
    the session, which is compared by identity, and `text` is the message of
    an interruption that delivers this notice alone."""

    kind: str
    session: Any
    at: float
    text: str


class Interruption(NamedTuple):
    """What is delivered at once: one message, with one bell, for `notices`."""

    message: str
    notices: tuple[Notice, ...]


def said(notices: Sequence[Notice], key: str = "") -> str:
    """The one message for NOTICES.  A notice that is alone has its own
    text.  Several are counted by kind, as in "3 sessions finished, 1
    stopped: C-c i a goes to the oldest", where KEY is the key that goes to
    the front of the queue.  Nothing is said of the key if there is none."""
    if len(notices) == 1:
        return notices[0].text
    parts: list[str] = []
    for kind, one, many in (
        (NEEDS, "needs you", "need you"),
        (FINISHED, "finished", "finished"),
        (STOPPED, "stopped", "stopped"),
    ):
        number = sum(1 for notice in notices if notice.kind == kind)
        if not number:
            continue
        words = one if number == 1 else many
        parts.append(f"{number} {words}" if parts else f"{_count(number, 'session')} {words}")
    return ", ".join(parts) + (f": {key} goes to the oldest" if key else "")


@dataclass
class Budget:
    """Which notices are held, joined and dropped (section 7, decision S12).

    A notice of the kind NEEDS interrupts at once, and every other notice is
    held until a boundary, or for `longest` seconds at the most.  Two
    interruptions are APART seconds apart at the least, so a notice that
    would interrupt sooner is held until that time is up.  An interruption
    delivers everything that is held, as one message: the user is
    interrupted already, and one message costs no more than another.

    Every time is given, and nothing here reads a clock or rings a bell.
    The caller does what an `Interruption` says."""

    held: list[Notice] = field(default_factory=list[Notice])
    # When each interruption of the last hour was delivered, oldest first.
    delivered: list[float] = field(default_factory=list[float])

    def free(self, now: float) -> bool:
        """Whether an interruption may be delivered at the time NOW."""
        return not self.delivered or now - self.delivered[-1] >= APART

    def arrive(
        self, notice: Notice, now: float, *, key: str = "", ration: bool = True
    ) -> Interruption | None:
        """NOTICE arrives at the time NOW.  It takes the place of a notice
        that is held for the same session: a session has one notice, which
        says how it waits now.  One that says the same as the held one
        keeps the time of the held one, so that it is not held for longer.

        It is delivered at once if it is of the kind NEEDS and an
        interruption may be delivered.  Without RATION one may always be,
        which is `agent_notify_when = at_once`."""
        for index, other in enumerate(self.held):
            if other.session is notice.session:
                del self.held[index]
                if other.kind == notice.kind:
                    notice = Notice(notice.kind, notice.session, other.at, notice.text)
                break
        self.held.append(notice)
        if notice.kind == NEEDS and (not ration or self.free(now)):
            return self._deliver(now, key)
        return None

    def boundary(self, now: float, *, key: str = "") -> Interruption | None:
        """The user finishes something at the time NOW: what is held is
        delivered, unless an interruption was delivered too short a time ago."""
        return self._deliver(now, key) if self.held and self.free(now) else None

    def due(self, longest: float) -> float | None:
        """When what is held is delivered though no boundary comes, with
        LONGEST the most seconds that a notice is held.  A notice of the
        kind NEEDS waits only for the time between two interruptions.  None
        if nothing is held."""
        if not self.held:
            return None
        at = min(notice.at if notice.kind == NEEDS else notice.at + longest for notice in self.held)
        return max(at, self.delivered[-1] + APART) if self.delivered else at

    def tick(self, now: float, longest: float, *, key: str = "") -> Interruption | None:
        """What is delivered at the time NOW because its time is up."""
        due = self.due(longest)
        return self._deliver(now, key) if due is not None and due <= now else None

    def flush(self, now: float, *, key: str = "") -> Interruption | None:
        """What is delivered at the time NOW because nothing is held any
        longer, whatever the time of the last interruption."""
        return self._deliver(now, key) if self.held else None

    def drop(self, session: Any) -> None:
        """Forget the notice of SESSION: the user has looked at the session,
        or it waits no longer, or it has gone."""
        self.held = [notice for notice in self.held if notice.session is not session]

    def count(self, now: float) -> int:
        """How many interruptions were delivered in the hour before NOW."""
        return sum(1 for at in self.delivered if now - at < HOUR)

    def _deliver(self, now: float, key: str) -> Interruption:
        notices, self.held = tuple(self.held), []
        self.delivered = [at for at in self.delivered if now - at < HOUR]
        self.delivered.append(now)
        return Interruption(said(notices, key), notices)


# -- what changed since the user last looked (section 4) -------------------------------


def _count(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"


class Since(NamedTuple):
    """What a conversation gained after what the user saw of it last: the
    turns that ended, the tool calls, the files that those tool calls named,
    and the questions that were asked.  `first` is the first entry that was
    not seen, or None if there is none."""

    turns: int = 0
    tools: int = 0
    files: int = 0
    questions: int = 0
    first: Entry | None = None

    def words(self) -> str:
        """As the board writes it: "2 turns, 14 tools, 5 files".  A count
        that is zero is left out, so nothing new is the empty string."""
        counts = (
            (self.turns, "turn"),
            (self.tools, "tool"),
            (self.files, "file"),
            (self.questions, "question"),
        )
        return ", ".join(_count(number, word) for number, word in counts if number)


def since(entries: Sequence[Entry], serial: int) -> Since:
    """What ENTRIES gained after the serial number SERIAL, which is that of
    the conversation when the user last looked at it.

    An entry is after SERIAL if its own number is.  So is what happened to
    an entry later, whatever its own number: a permission that was asked
    for a tool call, and the end of a turn at its last entry.  The first
    entry that was not seen is the first that is after SERIAL in either way.

    The entries are read from the end, back to the last entry of a turn
    whose end was seen.  Nothing before it can be after SERIAL: a turn ends
    at an entry of its own, and a permission is asked for a tool call of
    the turn that asks."""
    turns = tools = questions = 0
    files: set[str] = set()
    first: Entry | None = None
    for entry in reversed(entries):
        if entry.kind in ("header", "plan"):
            continue
        new = entry.serial > serial
        asked = sum(1 for at in entry.asked if at > serial)
        ended = entry.ended > serial
        if new or asked or ended:
            first = entry
        turns += ended
        questions += asked
        if new and entry.kind == "tool":
            tools += 1
            files.update(place.path for place in entry.locations)
            found = entry.diff
            if found is not None:
                files.add(found.path)
        if 0 < entry.ended <= serial:
            break
    return Since(turns, tools, len(files), questions, first)


def doing(entries: Sequence[Entry], asked: Entry | None = None) -> Entry | None:
    """The tool call that says what an agent does now: ASKED, which a
    request waits on, or else the newest tool call of the last turn that has
    not ended, or else the newest of that turn.  None if the turn has used
    no tool.  The last turn is what follows the last entry of the turn
    before it, which is the newest entry but the last at which a turn ended.
    A note that was added after a turn ended, such as a notice, is passed
    over: the last turn is still the one before it."""
    if asked is not None:
        return asked
    newest: Entry | None = None
    last = True
    for entry in reversed(entries):
        if entry.kind == "plan":
            continue
        if entry.ended and not last:
            break
        if entry.kind == "note" and not entry.ended:
            continue
        last = False
        if entry.kind != "tool":
            continue
        if entry.status not in ENDED:
            return entry
        if newest is None:
            newest = entry
    return newest


# -- the user's order of the board (section 6, decision S7) ----------------------------

GROUPS = range(1, 10)  # the groups that a line can be given


@dataclass
class Place:
    """Where the user put the line of a session on the board, and what the
    user said of the session.  Rig changes none of it by itself (S7)."""

    # The place of the line in the user's order: a line with a lower number
    # is above.  None for a session that has had no line yet, which is new
    # and goes to the end.
    rank: int | None = None
    pinned: bool = False  # pinned lines are first
    note: str = ""  # the user's own words about the session
    group: int | None = None  # one of GROUPS, or None for no group

    def kept(self) -> dict[str, Any]:
        """What the session file keeps of this, beside what continues the
        session.  What the user never set is left out."""
        found: dict[str, Any] = {}
        if self.rank is not None:
            found["place"] = self.rank
        if self.pinned:
            found["pin"] = True
        if self.note:
            found["note"] = self.note
        if self.group is not None:
            found["group"] = self.group
        return found

    @staticmethod
    def of(state: Mapping[str, Any]) -> Place:
        """The place that the session file kept in STATE.  The file can be
        written by anything, so a value of the wrong kind is passed over."""

        def whole(value: Any) -> int | None:
            """VALUE if it is a whole number.  True and False are not,
            though they are of the type `int`."""
            return value if isinstance(value, int) and not isinstance(value, bool) else None

        rank, group = whole(state.get("place")), whole(state.get("group"))
        note = state.get("note")
        return Place(
            rank,
            state.get("pin") is True,
            " ".join(note.split()) if isinstance(note, str) else "",
            group if group in GROUPS else None,
        )


def _index[T](order: Sequence[T], session: T) -> int | None:
    """Where SESSION itself is in ORDER, and not one that is equal to it."""
    return next((index for index, other in enumerate(order) if other is session), None)


def in_order[T](sessions: Iterable[T], place: Callable[[T], Place]) -> list[T]:
    """SESSIONS in the user's order, which takes no account of the pins.
    PLACE gives the place of a session.  A session that has no place yet
    follows those that have one, and two such stay in the order in which
    they were given, as do two with the same place."""

    def key(session: T) -> tuple[bool, int]:
        rank = place(session).rank
        return rank is None, rank or 0

    return sorted(sessions, key=key)


def arranged[T](
    sessions: Iterable[T], place: Callable[[T], Place], show: int | None = None
) -> list[T]:
    """The sessions of the lines of the board, the top line first: SESSIONS
    in the user's order, with those that are pinned before the others.  With
    SHOW, only the sessions of that group have a line.  Nothing else decides
    the order: not the state of a session, and not the time."""
    found = [s for s in in_order(sessions, place) if show is None or place(s).group == show]
    return sorted(found, key=lambda session: not place(session).pinned)


def moved[T](
    sessions: Iterable[T],
    place: Callable[[T], Place],
    session: T,
    by: int,
    show: int | None = None,
) -> list[T] | None:
    """The user's order of all of SESSIONS after the line of SESSION has
    moved by one line: up if BY is -1, and down if it is 1.  The line goes
    to the other side of the line that is next to it on the board, as
    `arranged` gives the lines with SHOW.  It passes the lines between the
    two that the board does not show, and no other line changes its place
    among the others.

    None if there is no such line: SESSION has the first or the last of the
    pinned lines or of the others, or it has no line."""
    order = in_order(sessions, place)
    lines = arranged(order, place, show)
    at = _index(lines, session)
    if at is None or not 0 <= at + by < len(lines):
        return None
    other = lines[at + by]
    if place(other).pinned != place(session).pinned:
        return None
    order = [found for found in order if found is not session]
    beside = _index(order, other)
    assert beside is not None
    order.insert(beside + (by > 0), session)
    return order


# -- the lines of the board (section 6) ------------------------------------------------


def age(seconds: float) -> str:
    """For how long, as the board writes it: `40s`, `2m`, `3h`, `5d`."""
    whole = max(0, int(seconds))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if whole >= size:
            return f"{whole // size}{unit}"
    return f"{whole}s"


def until_older(seconds: float) -> float:
    """How many seconds from now `age` says something else of a time that
    is SECONDS long now."""
    seconds = max(0.0, seconds)
    step = next((size for size in (86400, 3600, 60) if seconds >= size), 1)
    return step - seconds % step


def cut(text: str, width: int) -> str:
    """TEXT on one line, and no longer than WIDTH: what is cut ends in `…`."""
    text = " ".join(text.split())
    return text if len(text) <= width else f"{text[: max(0, width - 1)]}…"


@dataclass(frozen=True)
class Row:
    """What the board says of one session.

    `waits` is BLOCKED or FINISHED for a session that waits, and None for
    another.  `age` is for how many seconds the session has been in its
    state, or None where the board gives no time.  `plan` is the steps of
    the agent's plan that are done and those that it has, or None for a
    session with no plan.  `pinned`, `group` and `note` are the user's,
    as a `Place` has them."""

    session: str  # its label, as its tab has it
    project: str  # and the branch after `·` when the session has a worktree
    state: str  # as a word
    waits: str | None = None
    age: float | None = None
    now: str = ""  # what the agent does
    since: str = ""  # what changed since the user last looked
    plan: tuple[int, int] | None = None
    note: str = ""  # the user's own words about the session
    pinned: bool = False
    group: int | None = None

    def cells(self) -> tuple[str, ...]:
        """The columns as text, in the order in which a line has them."""
        return (
            PIN if self.pinned else "",
            "" if self.group is None else str(self.group),
            MARKS.get(self.waits or "", ""),
            self.session,
            self.project,
            self.state,
            "" if self.age is None else age(self.age),
            cut(self.now, NOW_WIDTH),
            self.since,
            "" if self.plan is None else f"{self.plan[0]}/{self.plan[1]}",
            cut(self.note, 10_000),
        )


def widths(rows: Iterable[Row]) -> tuple[int, ...]:
    """The width of each column of ROWS: that of its longest text."""
    found = [0] * 11
    for row in rows:
        found = [max(width, len(cell)) for width, cell in zip(found, row.cells(), strict=True)]
    return tuple(found)


def line(row: Row, wide: Sequence[int]) -> str:
    """The line of ROW, with each column as wide as WIDE says, which is what
    `widths` gives for the rows of one board.  The pin, the group and the
    mark have a column of one character each, on every board, so that a line
    does not shift when the first line is pinned.  The time is next to the
    state that it is the time of, and it and the plan are set to the right."""
    pin, group, mark, session, project, state, time_, now_, changed, plan, note = row.cells()
    parts = (
        f"{pin:<1} {group:<1} {mark:<1} {session:<{wide[3]}}",
        f"{project:<{wide[4]}}",
        f"{state:<{wide[5]}} {time_:>{wide[6]}}",
        f"{now_:<{wide[7]}}",
        f"{changed:<{wide[8]}}",
        f"{plan:>{wide[9]}}",
        note,
    )
    return "  ".join(parts).rstrip()


def head(
    counts: Mapping[str, int], group: tuple[int, int] | None = None, interruptions: int = 0
) -> str:
    """The first line of the board, which counts the sessions by state:
    "Sessions: 2 need you, 3 done, 5 working."  COUNTS has the number of
    each state by its words, in the order in which they are said.  A count
    that is zero is left out.  The counts are of every session.

    INTERRUPTIONS is how many interruptions were delivered in the last
    hour, which the line says unless there were none (section 7).  When the
    board shows the lines of one group only, GROUP is that group and how
    many lines it has, and the line says so and names the key that shows
    all."""
    parts = [
        f"{number} {'needs you' if words == 'need you' and number == 1 else words}"
        for words, number in counts.items()
        if number
    ]
    line = f"Sessions: {', '.join(parts)}." if parts else "No sessions."
    if interruptions:
        line += f"  Interruptions in the last hour: {interruptions}."
    if group is None:
        return line
    return f"{line}  Group {group[0]} only, {_count(group[1], 'line')}: 0 shows all."
