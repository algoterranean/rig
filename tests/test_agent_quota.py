"""The limits of a plan (doc/ACP.md 30.4): how they are read from what an
agent sends, how they are kept for each account, and what the ring and
the menu say of them."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest

from rig.agent import acp, quota
from rig.agent.acp import Meter, Pool, Quota

# What `codex-acp` 2.14.1 answered to `quota/status` for an account signed in
# with ChatGPT, on 2026-12-12 (F23).
CODEX = {
    "pools": [
        {
            "poolId": "codex",
            "state": "available",
            "meters": [
                {
                    "meterId": "primary",
                    "usedPercent": 1,
                    "window": "PT5H",
                    "resetsAt": "2026-12-12T22:31:16.000Z",
                },
                {
                    "meterId": "secondary",
                    "usedPercent": 0,
                    "window": "P7D",
                    "resetsAt": "2026-12-19T17:31:16.000Z",
                },
            ],
        },
        {
            "poolId": "credits",
            "label": "Credits",
            "state": "available",
            "meters": [{"meterId": "balance", "remaining": 63090.26265, "unit": "credits"}],
        },
    ]
}
NOW = datetime(2026, 12, 12, 18, 0, tzinfo=UTC).timestamp()


@pytest.fixture(autouse=True)
def fresh() -> Iterator[None]:
    """No figures, and none of the editor's listeners, which want an editor."""
    quota.forget()
    kept = dict(quota.listeners)
    quota.listeners.clear()
    yield
    quota.listeners.update(kept)
    quota.forget()


def test_an_answer_to_quota_status_is_read_into_pools_and_meters() -> None:
    found = acp.quota(CODEX)
    assert [p.id for p in found.pools] == ["codex", "credits"]
    five, week = found.pools[0].meters
    assert (five.id, five.used, five.window, five.resets) == (
        "primary",
        0.01,
        "PT5H",
        "2026-12-12T22:31:16.000Z",
    )
    assert week.used == 0.0 and week.window == "P7D"
    assert found.pools[1].meters[0] == Meter("balance", remaining=63090.26265, unit="credits")
    # A pool or a meter with no identifier is left out; a figure that is not a
    # number is none; a share past 100% is held there.
    odd = {
        "pools": [
            {"label": "no id", "meters": []},
            {"poolId": "p", "meters": [{"usedPercent": 5}, {"meterId": "m", "usedPercent": 250}]},
            {"poolId": "q", "meters": [{"meterId": "n", "usedPercent": "half"}]},
        ]
    }
    read = acp.quota(odd)
    assert [p.id for p in read.pools] == ["p", "q"]
    assert read.pools[0].meters == (Meter("m", used=1.0),)
    assert read.pools[1].meters == (Meter("n"),)
    assert acp.quota(None) == Quota()


def test_the_quota_capability_and_claudes_rate_limit_are_read() -> None:
    assert acp.capabilities({"quota": {}}).quota is True
    assert acp.capabilities({}).quota is False
    usage = acp.session_update(
        {
            "sessionId": "s",
            "update": {
                "sessionUpdate": "usage_update",
                "used": 10,
                "size": 100,
                "_meta": {
                    "_claude/rateLimit": {
                        "status": "allowed_warning",
                        "rateLimitType": "seven_day_opus",
                        "utilization": 0.62,
                        "resetsAt": 1_766_000_000,
                    }
                },
            },
        }
    ).update
    assert isinstance(usage, acp.Usage) and len(usage.rate_limits) == 1
    meter = usage.rate_limits[0]
    assert (meter.id, meter.used, meter.status) == ("seven_day_opus", 0.62, "warning")
    assert meter.resets is not None and meter.resets.startswith("2025-12-17T")
    # A figure past 1 is taken for a percentage.
    plain = {"sessionUpdate": "usage_update", "used": 1, "size": 2}
    meta = {"_claude/rateLimit": {"rateLimitType": "five_hour", "utilization": 42}}
    percent = acp.session_update({"sessionId": "s", "update": {**plain, "_meta": meta}}).update
    assert isinstance(percent, acp.Usage) and percent.rate_limits == (
        Meter("five_hour", used=0.42),
    )
    bare = acp.session_update({"sessionId": "s", "update": plain}).update
    assert isinstance(bare, acp.Usage) and bare.rate_limits == ()


# What claude-agent-acp 0.114.0 sent after a turn on a Max plan, on
# 2026-12-12, when its `/usage` said "Weekly · all models 11%": the window
# that it names has no `utilization` of its own, and its use is in
# `unifiedWindows`, as a share from 0 to 1.
CLAUDE = {
    "status": "allowed",
    "resetsAt": 1797516000,
    "rateLimitType": "seven_day",
    "overageStatus": "rejected",
    "overageDisabledReason": "org_level_disabled",
    "isUsingOverage": False,
    "unifiedWindows": {
        "seven_day": {"utilization": 0.1, "resetsAt": 1797516000, "status": "allowed"}
    },
}


def test_claudes_windows_are_read_from_the_windows_that_its_event_lists() -> None:
    update = {
        "sessionUpdate": "usage_update",
        "used": 1,
        "size": 2,
        "_meta": {"_claude/rateLimit": CLAUDE},
    }
    usage = acp.session_update({"sessionId": "s", "update": update}).update
    assert isinstance(usage, acp.Usage)
    assert [(m.id, m.used, m.status) for m in usage.rate_limits] == [("seven_day", 0.1, "ok")]
    # Each window that it lists is a meter, and one that it names with no
    # use known is left out unless it is over its limit.
    both = {
        "rateLimitType": "five_hour",
        "status": "allowed_warning",
        "unifiedWindows": {"five_hour": {"utilization": 0.85}, "seven_day": {"utilization": 0.2}},
    }
    usage = acp.session_update(
        {"sessionId": "s", "update": {**update, "_meta": {"_claude/rateLimit": both}}}
    ).update
    assert isinstance(usage, acp.Usage)
    assert [(m.id, m.used, m.status) for m in usage.rate_limits] == [
        ("five_hour", 0.85, "warning"),
        ("seven_day", 0.2, None),
    ]
    unsaid = {"_claude/rateLimit": {"rateLimitType": "seven_day_opus", "status": "allowed"}}
    usage = acp.session_update({"sessionId": "s", "update": {**update, "_meta": unsaid}}).update
    assert isinstance(usage, acp.Usage) and usage.rate_limits == ()
    over = {"_claude/rateLimit": {"rateLimitType": "seven_day_opus", "status": "rejected"}}
    usage = acp.session_update({"sessionId": "s", "update": {**update, "_meta": over}}).update
    assert isinstance(usage, acp.Usage) and usage.rate_limits == (
        Meter("seven_day_opus", status="exceeded"),
    )


def test_the_ring_is_grey_until_something_is_known() -> None:
    assert quota.ring("codex", NOW) == {
        "text": "",
        "command": ["agent.quota"],
        "meter": 0.0,
        "title": "Plan: not reported",
        "tone": "unknown",
    }
    assert quota.summary("codex") is None
    # An agent that answers `quota/status` but has said nothing yet is still grey.
    quota.offers("codex")
    assert quota.ring("codex", NOW)["tone"] == "unknown"


def test_the_ring_shows_the_window_closest_to_being_used_up() -> None:
    quota.take("codex", acp.quota(CODEX), now=NOW)
    ring = quota.ring("codex", NOW)
    assert ring["meter"] == 0.01 and "tone" not in ring
    assert ring["text"] == "1%"  # beside the ring (doc/CONSISTENCY.md stage 4)
    assert str(ring["title"]).startswith("Plan: 5-hour: 1% used, resets ")
    found = quota.plan("codex")
    assert found is not None
    lines = quota.lines(found, NOW)
    assert lines[0].startswith("5-hour: 1% used, resets ")
    assert lines[1].startswith("Weekly: 0% used, resets Saturday ")
    assert lines[2] == "Credits: 63,090 left"
    assert quota.summary("codex") == "Plan: 5-hour 1% used"
    # A full report replaces what was kept; a window used up has the colour of an error.
    used_up = Pool("codex", meters=(Meter("primary", used=1.0, window="PT5H"),))
    quota.take("codex", Quota((used_up,)), now=NOW)
    assert quota.ring("codex", NOW)["tone"] == "error"
    near = Pool("codex", meters=(Meter("secondary", used=0.85, window="P7D"),))
    quota.take("codex", Quota((near,)), now=NOW)
    assert quota.ring("codex", NOW)["tone"] == "warning"


def test_claudes_windows_are_kept_one_at_a_time() -> None:
    quota.note("claude", Meter("five_hour", used=0.42), now=NOW)
    quota.note("claude", Meter("seven_day_opus", used=0.62), now=NOW)
    quota.note("claude", Meter("five_hour", used=0.5), now=NOW)  # replaces the first
    found = quota.plan("claude")
    assert found is not None
    assert quota.lines(found, NOW) == ["Weekly, Opus: 62% used", "5-hour: 50% used"]
    assert quota.ring("claude", NOW)["title"] == "Plan: Weekly, Opus: 62% used"
    # The figures are of the account: another profile has none of them.
    assert quota.ring("codex", NOW)["tone"] == "unknown"


def test_an_old_report_says_when_it_was_made() -> None:
    quota.note("claude", Meter("five_hour", used=0.3), now=NOW - 2 * quota.OLD)
    assert "(as of " in str(quota.ring("claude", NOW)["title"])


def test_a_listener_hears_of_each_change() -> None:
    heard: list[str] = []
    quota.listeners["test"] = heard.append
    try:
        quota.offers("codex")
        quota.take("codex", Quota(), now=NOW)
        quota.note("claude", Meter("five_hour", used=0.1), now=NOW)
    finally:
        del quota.listeners["test"]
    assert heard == ["codex", "codex", "claude"]


def test_a_window_is_named_by_its_label_its_length_or_its_kind() -> None:
    assert quota.name(Pool("p"), Meter("m", label="Monthly spend limit")) == "Monthly spend limit"
    assert quota.name(Pool("codex"), Meter("primary", window="P7D")) == "Weekly"
    assert quota.name(Pool("spark", label="GPT-Spark"), Meter("primary", window="PT5H")) == (
        "GPT-Spark, 5-hour"
    )
    assert quota.name(Pool("claude"), Meter("seven_day")) == "Weekly, all models"
    assert quota.name(Pool("x", label="Credits"), Meter("balance")) == "Credits"
