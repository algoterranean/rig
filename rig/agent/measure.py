"""The numbers of a rehearsal with many sessions (doc/SUPERVISION.md 11).

A rehearsal is a run of scripted sessions that a person supervises while
doing something else.  What comes of it is three measures (doc/ACP.md 20.1):
the time to reach a session that waits, the interruptions in an hour, and
the share of changes that were accepted without a comparison being opened.

Everything here is a pure function of the record of events that
`rig/agent/attention.py` keeps and of the records of `rig/agent/review.py`.
It imports nothing of the editor's and reads no clock.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from rig.agent import review
from rig.agent.attention import (
    ANSWERED,
    ARRIVED,
    DROPPED,
    EVENTS,
    HOUR,
    INTERRUPTED,
    LOOKED,
    Event,
)

# A request whose session was looked at within this many seconds of its
# arrival arrived in a conversation that was on screen.
ON_SCREEN = 0.05
FEWEST = 3  # projects of a run
TO_A_PROJECT = 5  # sessions, in a run with many


def scripted_agent() -> Path | None:
    """The file of the scripted agent, which is a file of the tests: a
    checkout has it and an installed Rig does not."""
    top = Path(__file__).resolve().parent.parent.parent
    kit = top / "tests" / "acpkit.py"
    return kit if kit.is_file() and (top / "pyproject.toml").is_file() else None


def projects(sessions: int) -> int:
    """How many projects a run with SESSIONS sessions has: three at the
    least, so that the sessions that wait are in several, and one for every
    five sessions if that is more.  No project is without a session."""
    return max(1, min(sessions, max(FEWEST, sessions // TO_A_PROJECT)))


def quantile(values: Sequence[float], share: float) -> float | None:
    """The value below which SHARE of VALUES lie, between two of them in
    proportion if it falls between.  0.5 gives the median and 0.9 the ninth
    decile.  None if there are no values."""
    if not values:
        return None
    ordered = sorted(values)
    at = share * (len(ordered) - 1)
    below = math.floor(at)
    above = min(below + 1, len(ordered) - 1)
    return ordered[below] + (ordered[above] - ordered[below]) * (at - below)


class Spread(NamedTuple):
    """How some times are spread: how many, the median and the ninth decile."""

    number: int
    median: float | None
    ninth: float | None

    @staticmethod
    def of(values: Sequence[float]) -> Spread:
        return Spread(len(values), quantile(values, 0.5), quantile(values, 0.9))


@dataclass
class Requests:
    """What became of the requests of a record."""

    arrived: int = 0
    # For each request whose session was looked at, the seconds from its
    # arrival to the first look, and the same for each that was answered.
    looked: list[float] = field(default_factory=list[float])
    answered: list[float] = field(default_factory=list[float])
    dropped: int = 0  # they went with their turn or their agent
    on_screen: int = 0  # they arrived in a conversation that was on screen

    @property
    def waiting(self) -> int:
        """The requests that were neither answered nor dropped."""
        return self.arrived - len(self.answered) - self.dropped


def requests(events: Iterable[Event]) -> Requests:
    """Follow each request of EVENTS, which are in the order of their
    times, from its arrival.  A request is known by the label of its session
    and its number.  A second arrival with both the same is a new request,
    of a session that took the label of one that was closed."""
    found = Requests()
    # The arrival of each request that is not yet answered or dropped, and
    # whether its session has been looked at since.
    open_: dict[tuple[str, int], tuple[float, bool]] = {}
    for event in events:
        key = (event.session, event.request)
        if event.kind == ARRIVED:
            found.arrived += 1
            open_[key] = (event.at, False)
            continue
        if key not in open_:
            continue
        at, seen = open_[key]
        if event.kind == LOOKED and not seen:
            found.looked.append(event.at - at)
            found.on_screen += event.at - at <= ON_SCREEN
            open_[key] = (at, True)
        elif event.kind == ANSWERED:
            found.answered.append(event.at - at)
            del open_[key]
        elif event.kind == DROPPED:
            found.dropped += 1
            del open_[key]
    return found


@dataclass(frozen=True)
class Numbers:
    """What a rehearsal measured."""

    sessions: int
    projects: int
    seconds: float  # for how long it has run
    when: str  # the value of `agent_notify_when`
    requests: Requests
    interruptions: int
    notices: int  # that the interruptions delivered
    changed: int  # the files that changed in the turns that a later turn followed
    opened: int  # those of them whose comparison was opened
    # Whether the record may have lost events of the rehearsal: it keeps
    # the last `EVENTS` only.
    lost: bool = False

    @property
    def in_an_hour(self) -> float | None:
        """The interruptions in an hour, at the rate of this rehearsal."""
        return self.interruptions * HOUR / self.seconds if self.seconds > 0 else None

    @property
    def unopened(self) -> float | None:
        """The share of the changed files whose comparison was not opened."""
        return 1 - self.opened / self.changed if self.changed else None


def numbers(
    events: Sequence[Event],
    reviewed: Iterable[review.Record],
    *,
    labels: Iterable[str],
    start: float,
    end: float,
    projects: int,
    when: str,
) -> Numbers:
    """The numbers of a rehearsal that began at START and is measured until
    END, from the record EVENTS and the records REVIEWED of its sessions,
    whose labels are LABELS.  A request of another session is left out.  An
    interruption counts whichever session caused it: the user heard it."""
    mine = set(labels)
    during = [event for event in events if start <= event.at <= end]
    kept = [event for event in during if event.kind != INTERRUPTED and event.session in mine]
    bells = [event for event in during if event.kind == INTERRUPTED]
    records = list(reviewed)
    return Numbers(
        sessions=len(mine),
        projects=projects,
        seconds=max(0.0, end - start),
        when=when,
        requests=requests(kept),
        interruptions=len(bells),
        notices=sum(event.notices for event in bells),
        changed=sum(record.changed for record in records),
        opened=sum(record.opened for record in records),
        lost=len(events) >= EVENTS and events[0].at > start,
    )


def span(seconds: float | None) -> str:
    """SECONDS as a report writes them: "4.2 s", and "2 min 05 s" from a minute."""
    if seconds is None:
        return "-"
    if seconds < 59.95:
        return f"{seconds:.1f} s"
    whole = round(seconds)
    return f"{whole // 60} min {whole % 60:02d} s"


def count(number: int, one: str, many: str | None = None) -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def table(rows: Sequence[Sequence[str]]) -> list[str]:
    """ROWS as lines.  The first column is at the left and the others at
    the right, each as wide as its widest cell."""
    wide = [max(len(row[index]) for row in rows) for index in range(len(rows[0]))]
    lines: list[str] = []
    for row in rows:
        cells = [
            row[0].ljust(wide[0]),
            *(cell.rjust(wide[i + 1]) for i, cell in enumerate(row[1:])),
        ]
        lines.append("  ".join(cells).rstrip())
    return lines


def report(found: Numbers, *, over: bool = True) -> list[str]:
    """The lines of the report of a rehearsal.  OVER says whether it has ended."""
    asked = found.requests
    lines = [
        f"Rehearsal: {count(found.sessions, 'session')} in {count(found.projects, 'project')}, "
        f"with agent_notify_when at {found.when}.",
        f"It ran for {span(found.seconds)}."
        if over
        else f"It has run for {span(found.seconds)}, and goes on.",
        "",
        f"Requests: {asked.arrived} arrived, {len(asked.answered)} answered, "
        f"{asked.dropped} dropped, {asked.waiting} not answered at the end.",
    ]
    if asked.on_screen:
        was, they = ("was", "it") if asked.on_screen == 1 else ("were", "they")
        lines.append(f"{asked.on_screen} of them {was} on screen when {they} arrived.")
    looked, answered = Spread.of(asked.looked), Spread.of(asked.answered)
    lines += [
        "",
        *table(
            [
                ("", "Requests", "Median", "Ninth decile"),
                (
                    "From a request to a look at its session",
                    str(looked.number),
                    span(looked.median),
                    span(looked.ninth),
                ),
                (
                    "From a request to its answer",
                    str(answered.number),
                    span(answered.median),
                    span(answered.ninth),
                ),
            ]
        ),
        "",
    ]
    rate = found.in_an_hour
    if found.interruptions and rate is not None:
        lines.append(
            f"Interruptions: {found.interruptions}, which is {rate:.0f} in an hour. "
            f"They delivered {count(found.notices, 'notice')}."
        )
    else:
        lines.append("Interruptions: none.")
    share = found.unopened
    if share is None:
        lines.append("Changes: no file changed in a turn that a later turn followed.")
    else:
        lines.append(
            f"Changes: {count(found.changed, 'file')} changed in the turns that a later turn "
            f"followed, and the comparison of {found.opened} was opened. "
            f"{share:.0%} were accepted without one (doc/ACP.md 27.8)."
        )
    if found.lost:
        lines += [
            "",
            f"The record keeps the last {EVENTS} events, and the first of this rehearsal "
            "are no longer in it: the numbers are of what is left.",
        ]
    return lines
