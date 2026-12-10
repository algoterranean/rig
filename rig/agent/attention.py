"""What a session keeps of the user's attention, and the queue of the
sessions that wait (doc/SUPERVISION.md 3 to 5).

Nothing of the editor's is imported here.  Every time is a reading of `now`
that is given to a function, so that the parts are pure and a unit test can
cover them.  `rig/std/agent_attention.py` is what calls them with the
sessions of an editor.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import NamedTuple

# How a session waits (section 3).
BLOCKED = "blocked"  # its agent can do nothing until the user acts
FINISHED = "finished"  # a turn has ended, and the user has not looked since

# The kinds of event that the record keeps.
ARRIVED = "arrived"  # a request for the user arrived
LOOKED = "looked"  # the session of a request that waits was looked at
ANSWERED = "answered"  # the user answered the request
DROPPED = "dropped"  # the request went with its turn or its agent, and nobody answered
EVENTS = 1000  # that the record keeps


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
    # How many requests the session has made, which numbers them in the
    # record, and the number of the newest that the user has looked at.
    requests: int = 0
    seen: int = 0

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

    kind: str  # ARRIVED, LOOKED, ANSWERED or DROPPED
    at: float
    session: str  # the label of the session
    request: int  # the session's own number for the request


class Record:
    """The last SIZE events, oldest first.  It is in memory only (A10)."""

    def __init__(self, size: int = EVENTS) -> None:
        self._events: deque[Event] = deque(maxlen=size)

    def add(self, kind: str, at: float, session: str, request: int) -> None:
        self._events.append(Event(kind, at, session, request))

    def events(self) -> list[Event]:
        return list(self._events)

    def __len__(self) -> int:
        return len(self._events)
