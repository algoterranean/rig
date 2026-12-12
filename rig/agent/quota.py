"""The limits of the plan of each agent's account (doc/ACP.md 30.4): what
the agents reported of them, and the words and the ring that show them.

The figures are of an account and not of a session (U2), so they are kept
by the name of the profile, and every conversation of one profile shows
the same ones.  They come from four places: the answer to `quota/status`,
the notification `quota/status_update`, Claude's `_claude/rateLimit` on a
`usage_update`, and the status line of a terminal session of Claude.  A
full report from the first two replaces what was kept; the others are of
one window each, and replace that window.

Nothing here knows of a session or of the editor, and no figure is made
up: a window that no agent reported is not shown (U1).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

from rig.agent.acp import Meter, Pool, Quota

# The pool that a window of Claude's goes in: Claude reports no pools.
CLAUDE = "claude"
WARNING = 0.8  # the share used from which a ring has the colour of a warning
OLD = 3600.0  # seconds after which the time of a report is said with it
# What the interface says of a plan whose limits no agent has reported: the
# same words in the ring's tooltip, its menu and a header that says the plan.
NOT_REPORTED = "Plan: not reported"

# Claude's windows, by the `rateLimitType` of its rate-limit event.
_CLAUDE_WINDOWS = {
    "five_hour": "5-hour",
    "seven_day": "Weekly, all models",
    "seven_day_opus": "Weekly, Opus",
    "seven_day_sonnet": "Weekly, Sonnet",
    "seven_day_oauth_apps": "Weekly, apps",
    "seven_day_overage_included": "Weekly, extra usage",
    "overage": "Extra usage",
}

# The length of a window, as ISO 8601 gives it, as a person says it.
_WINDOWS = {"PT5H": "5-hour", "P1D": "Daily", "P7D": "Weekly", "P1M": "Monthly"}


@dataclass
class Plan:
    """What is known of one account's limits."""

    pools: list[Pool] = field(default_factory=list[Pool])
    when: float = 0.0  # seconds since the epoch of the last report
    asks: bool = False  # whether its agent can be asked: `quota/status`, or Claude's `/usage`
    asking: bool = False  # whether Claude's `/usage` is being run for it now


_plans: dict[str, Plan] = {}
# Run with the name of a profile whose figures changed, each kept by the
# name of the module that listens, so that a module loaded again replaces
# its own.
listeners: dict[str, Callable[[str], None]] = {}


def plan(profile: str) -> Plan | None:
    """What is known of the limits of PROFILE's account, or None."""
    return _plans.get(profile)


def forget() -> None:
    """Forget every figure: for a test."""
    _plans.clear()


def _changed(profile: str) -> None:
    for listener in list(listeners.values()):
        listener(profile)


def offers(profile: str) -> None:
    """PROFILE's agent can be asked for its figures, by `quota/status` or by
    Claude's `/usage`, so "Ask again" can ask it."""
    found = _plans.setdefault(profile, Plan())
    if not found.asks:
        found.asks = True
        _changed(profile)


def take(profile: str, quota: Quota, now: float | None = None) -> None:
    """QUOTA is a full report of PROFILE's limits: it replaces what was kept."""
    found = _plans.setdefault(profile, Plan())
    found.pools = list(quota.pools)
    found.when = time.time() if now is None else now
    _changed(profile)


def note(profile: str, meter: Meter, pool: str = CLAUDE, now: float | None = None) -> None:
    """METER is one window of PROFILE's limits, in the pool POOL: it
    replaces that window, and the rest are kept."""
    found = _plans.setdefault(profile, Plan())
    pools = list(found.pools)
    at = next((i for i, p in enumerate(pools) if p.id == pool), None)
    if at is None:
        pools.append(Pool(pool, meters=(meter,)))
    else:
        meters = [m for m in pools[at].meters if m.id != meter.id]
        pools[at] = replace(pools[at], meters=(*meters, meter))
    found.pools = pools
    found.when = time.time() if now is None else now
    _changed(profile)


def name(pool: Pool, meter: Meter) -> str:
    """What a window is called: the agent's label, or a name for its length
    or for Claude's kind of window.  A pool with a label of its own, such
    as one model's, puts it first."""
    said = meter.label
    if said is None and pool.id == CLAUDE:
        said = _CLAUDE_WINDOWS.get(meter.id)
    if said is None and meter.window is not None:
        said = _WINDOWS.get(meter.window, meter.window)
    if said is None:
        said = pool.label or meter.id
    elif pool.label and pool.label != said:
        said = f"{pool.label}, {said}"
    return said


def closest(found: Plan) -> tuple[Pool, Meter] | None:
    """The window that is closest to being used up (U3), or None when no
    window says how much of it is used."""
    best: tuple[Pool, Meter] | None = None
    for pool in found.pools:
        for meter in pool.meters:
            if meter.used is None:
                continue
            if best is None or meter.used > (best[1].used or 0.0):
                best = (pool, meter)
    return best


def when(at: str | None, now: float) -> str:
    """The time AT, of ISO 8601, as a person says it: the hour of the day
    within a day of NOW, and the weekday and the hour after that."""
    if not at:
        return ""
    try:
        moment = datetime.fromisoformat(at).astimezone()
    except ValueError:
        return ""
    clock = f"{moment.hour % 12 or 12}:{moment.minute:02d} {'AM' if moment.hour < 12 else 'PM'}"
    if moment.timestamp() - now < 86400:
        return clock
    return f"{moment.strftime('%A')} {clock}"


def line(pool: Pool, meter: Meter, now: float) -> str:
    """One window as the menu lists it: "5-hour: 42% used, resets 3:40 PM",
    or the balance of credits: "Credits: 63,090 left"."""
    said = name(pool, meter)
    if meter.used is None:
        if meter.remaining is not None:
            unit = f" {meter.unit}" if meter.unit and meter.unit != "credits" else ""
            return f"{said}: {meter.remaining:,.0f}{unit} left"
        return f"{said}: not reported"
    text = f"{said}: {meter.used:.0%} used"
    resets = when(meter.resets, now)
    return f"{text}, resets {resets}" if resets else text


def lines(found: Plan, now: float) -> list[str]:
    """Every window that is known, one line each."""
    return [line(pool, meter, now) for pool in found.pools for meter in pool.meters]


def _exhausted(pool: Pool, meter: Meter) -> bool:
    return meter.status == "exceeded" or pool.state == "exhausted" or (meter.used or 0.0) >= 1.0


def ring(profile: str, now: float | None = None) -> dict[str, object]:
    """The item of the plan ring in the input cell's row (doc/ACP.md 30.4):
    a `meter` of the share used of the window closest to being used up, its
    percentage as the `text`, a `title` that says which, a `tone` for its
    colour, and the command that a click runs.  Grey, with the tone
    `unknown` and no text, when nothing is known."""
    now = time.time() if now is None else now
    found = _plans.get(profile)
    top = closest(found) if found is not None else None
    item: dict[str, object] = {"text": "", "command": ["agent.quota"]}
    if found is None or top is None:
        item.update(meter=0.0, title=NOT_REPORTED, tone="unknown")
        return item
    pool, meter = top
    used = meter.used or 0.0
    title = line(pool, meter, now)
    if now - found.when > OLD:
        title += (
            f" (as of {when(datetime.fromtimestamp(found.when).astimezone().isoformat(), now)})"
        )
    tone = "error" if _exhausted(pool, meter) else "warning" if used >= WARNING else None
    # Its percentage beside it, so that it is read without a tooltip
    # (doc/CONSISTENCY.md stage 4, Q5).
    item.update(text=f"{used:.0%}", meter=round(used, 4), title=f"Plan: {title}")
    if tone is not None:
        item["tone"] = tone
    return item


def summary(profile: str, now: float | None = None) -> str | None:
    """What the header of a conversation says of the plan, once something
    is known: "Plan: Weekly 18% used"."""
    found = _plans.get(profile)
    top = closest(found) if found is not None else None
    if top is None:
        return None
    pool, meter = top
    return f"Plan: {name(pool, meter)} {(meter.used or 0.0):.0%} used"
