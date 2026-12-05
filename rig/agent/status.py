"""What the status bar says of the sessions with agents (doc/ACP.md 9.1, 13
and 15).

The display asks often, so nothing here is imported that a frame with no
agent would not have: the sessions are read from where `rig/std/agent.py`
keeps them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rig.agent import hooks
from rig.agent.transcript import FACE_UNGUARDED, NO_APPROVALS

if TYPE_CHECKING:
    from rig.agent import acp
    from rig.editor import Editor
    from rig.workspace import Workspace

KEY = "agent sessions"  # as in `rig.std.agent`
SIGN = "◆"
# What is said of a session in each state.  A session that is `idle` or
# `ended` has no item.
WORDS = {
    "starting": "starting",
    "signed_out": "sign in",
    "working": "working",
    "asking": "needs you",
    "failed": "stopped",
}
SERVER = "agent hook server"  # as in `rig.std.agent`
TOOLS = "agent tool server"  # likewise
# What is said of a terminal session in each state.  One in which no turn
# has run has no item.
TERMINAL_WORDS = {hooks.WORKING: "working", hooks.ASKING: "needs you", hooks.DONE: "done"}


def items(editor: Editor, workspace: Workspace) -> list[dict[str, Any]]:
    """An item for each session of WORKSPACE that is not idle.  A click on
    one shows its conversation."""
    found: list[dict[str, Any]] = []
    sessions: Any = editor.kept.get(KEY) or ()
    for session in sessions:
        words = WORDS.get(session.state)
        if session.workspace is not workspace or words is None:
            continue
        item: dict[str, Any] = {
            "text": f"{SIGN} {session.label}: {words}",
            "command": "agent.show",
            "args": [session.label],
            "title": f"{session.title}: show the conversation",
        }
        if session.unguarded:
            # An agent that will not ask before it acts says so here too (11.3).
            item["text"] += f" · {NO_APPROVALS}"
            item["face"] = FACE_UNGUARDED
        found.append(item)
    found.extend(terminal_items(editor, workspace))
    return found


def terminal_items(editor: Editor, workspace: Workspace) -> list[dict[str, Any]]:
    """An item for each terminal session of WORKSPACE in which a turn runs,
    or has ended since the user last looked.  A click on one shows its tab
    in the terminal panel: a terminal session has no conversation."""
    found: list[dict[str, Any]] = []
    server: Any = editor.kept.get(SERVER)
    sessions: Any = server.sessions.values() if server is not None else ()
    for session in sessions:
        words = TERMINAL_WORDS.get(session.state)
        if session.workspace is not workspace or words is None:
            continue
        if session.state == hooks.DONE and session.seen:
            continue
        found.append(
            {
                "text": f"{SIGN} {session.label}: {words}",
                "command": "agent.show_terminal",
                "args": [session.label],
                "title": f"{session.title}: show its terminal",
            }
        )
    return found


def limit_items(session: hooks.TerminalSession) -> list[dict[str, Any]]:
    """The share of the plan's limits that SESSION's program reports as
    used (doc/ACP.md 15.4), or nothing if it reports none."""
    if not session.limits:
        return []
    return [
        {
            "text": hooks.limit_text(session.limits),
            "title": f"{session.title}: how much of the plan's limits is used, "
            "for 5 hours and for 7 days",
        }
    ]


def short(count: int) -> str:
    """COUNT as the status bar writes a number of tokens: `53k`, `1.2M`."""
    if count < 1000:
        return str(count)
    if count < 1_000_000:
        return f"{count / 1000:.0f}k"
    return f"{count / 1_000_000:.1f}M".replace(".0M", "M")


def usage_items(usage: acp.Usage | None) -> list[dict[str, Any]]:
    """How much of the context is used, and the cost if the agent sent one.
    The cost is the agent's own figure and not a bill, so it is labelled."""
    if usage is None:
        return []
    found: list[dict[str, Any]] = [
        {
            "text": f"ctx {short(usage.used)}/{short(usage.size)}",
            "title": "Tokens in the context, of the size of the context",
        }
    ]
    if usage.cost is not None:
        amount = f"{usage.cost.amount:.2f}"
        money = (
            f"${amount}"
            if usage.cost.currency.upper() == "USD"
            else (f"{amount} {usage.cost.currency}".strip())
        )
        found.append({"text": f"{money} as reported", "title": "The cost that the agent reports"})
    return found
