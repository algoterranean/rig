"""Claude's figures of its plan from its `/usage` (doc/ACP.md 30.12)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rig.agent import usage
from rig.agent.acp import Meter
from rig.agent.profiles import BUILTIN

# What claude-agent-acp 0.114.0 answered on 2026-12-12, on a Max plan.
TEXT = """## Usage

> Claude max subscription usage

### Limits

**Weekly · all models** — **11%** · Resets Dec 17, 8:00 AM CST

`██░░░░░░░░░░░░░░░░░░`

**Weekly · Fable** — **17%** · Resets Dec 17, 8:00 AM CST

`███░░░░░░░░░░░░░░░░░`

---

### This session

| Cost | API time | Active |
|:--|:--|:--|
| $0.00 | 0s | 2s |

### What’s using your limits?

- **74%** Start fresh when you switch tasks · run /clear
"""

CST = timezone(timedelta(hours=-6))
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=CST)


def test_each_window_of_the_limits_is_a_meter() -> None:
    found = usage.meters(TEXT, NOW)
    assert [(m.id, m.label, m.used) for m in found] == [
        ("seven_day", "Weekly, all models", 0.11),
        ("seven_day_fable", "Weekly, Fable", 0.17),
    ]
    # The time is of the zone that the adapter writes in, which is NOW's here.
    assert found[0].resets == "2026-12-17T08:00:00-06:00"


def test_the_five_hour_window_and_a_reset_in_the_new_year() -> None:
    text = "**5-hour limit** — **42.5%** · Resets Jan 2, 3:00 PM PST\n**Weekly · Opus** — **3%**"
    found = usage.meters(text, NOW)
    assert [(m.id, m.label, m.used) for m in found] == [
        ("five_hour", "5-hour", 0.425),
        ("seven_day_opus", "Weekly, Opus", 0.03),
    ]
    assert found[0].resets == "2027-01-02T15:00:00-06:00"
    assert found[1].resets is None


def test_what_is_not_a_window_gives_nothing() -> None:
    # The recommendations, an escaped label, and an answer in another shape.
    assert usage.meters("- **74%** Start fresh when you switch tasks", NOW) == ()
    assert usage.meters("Usage: 11% of the week", NOW) == ()
    escaped = usage.meters(r"**Weekly · Model\_X** — **5%**", NOW)
    assert escaped == (Meter("seven_day_model_x", label="Weekly, Model_X", used=0.05),)


def test_only_claudes_adapter_is_asked() -> None:
    assert usage.runs(BUILTIN["claude"])
    assert not usage.runs(BUILTIN["codex"]) and not usage.runs(BUILTIN["antigravity"])
