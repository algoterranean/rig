"""What the status bar says of the sessions with agents (doc/ACP.md 9.1, 13
and 15, and doc/SUPERVISION.md 5).

The display asks often, so nothing here is imported that a frame with no
agent would not have: the sessions are read from where `rig/std/agent.py`
keeps them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from rig.agent import hooks
from rig.agent.attention import BLOCKED, FINISHED
from rig.agent.transcript import FACE_UNGUARDED, NO_APPROVALS

if TYPE_CHECKING:
    from rig.agent import acp
    from rig.editor import Editor
    from rig.workspace import Workspace

KEY = "agent sessions"  # as in `rig.std.agent`
SIGN = "◆"
# What is said of a session in each state.  A session that is `ended` has no
# item, and one that is `idle` has one only while it is finished: "done".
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
# The counts of the item that stands for the sessions of all projects, in the
# order in which it gives them (doc/SUPERVISION.md 5).
NEED = "need you"  # blocked: its agent can do nothing until the user acts
DONE = "done"  # finished: a turn has ended that the user has not looked at
WORKING = "working"
# The count that a session in each state is part of.
COUNTS = {
    "starting": WORKING,
    "signed_out": NEED,
    "working": WORKING,
    "asking": NEED,
    "failed": NEED,
}
TERMINAL_COUNTS = {hooks.WORKING: WORKING, hooks.ASKING: NEED, hooks.DONE: DONE}
# What is said of a session that waits, by how it waits.
WAITS = {BLOCKED: "needs you", FINISHED: DONE}
OWN_ITEMS = 2  # the most sessions that are not idle while each has an item of its own


def _conversation(session: Any) -> tuple[str, str] | None:
    """What is said of a session that has a conversation, and the count
    that it is part of.  None for a session that is idle or has ended."""
    waits = session.waits()
    if waits is not None and waits.kind == FINISHED:
        return "done", DONE
    words = WORDS.get(session.state)
    if waits is not None and COUNTS.get(session.state) != NEED:
        # A form is being filled in for its agent, in whatever state: an
        # agent may ask for one while no turn runs.
        return WORDS["asking"], NEED
    if words is None:
        return None
    return words, COUNTS[session.state]


def _terminal(session: Any) -> tuple[str, str] | None:
    """The same for a terminal session.  None for one in which no turn has
    run, and for one whose last turn the user has looked at."""
    words = TERMINAL_WORDS.get(session.state)
    if words is None or (session.state == hooks.DONE and session.waits() is None):
        return None
    return words, TERMINAL_COUNTS[session.state]


def busy(editor: Editor) -> list[tuple[Any, bool, str, str]]:
    """Every session of every project that is not idle: the session, whether
    it is a terminal session, what is said of it, and the count that it is
    part of.  The conversations come first, and each kind is oldest first."""
    found: list[tuple[Any, bool, str, str]] = []
    sessions: Any = editor.kept.get(KEY) or ()
    for session in sessions:
        said = _conversation(session)
        if said is not None:
            found.append((session, False, *said))
    server: Any = editor.kept.get(SERVER)
    sessions = server.sessions.values() if server is not None else ()
    for session in sessions:
        said = _terminal(session)
        if said is not None:
            found.append((session, True, *said))
    return found


def waiting(editor: Editor) -> dict[int, int]:
    """How many sessions of each project wait for the user, by the project's
    id (doc/SUPERVISION.md 8): the sessions that the queue holds, blocked
    and finished, of both kinds.  A project with none is left out.  A session
    in a worktree of its own counts for the project that it was started
    from, which is the one that it keeps."""
    counts: dict[int, int] = {}
    conversations: Any = editor.kept.get(KEY) or ()
    server: Any = editor.kept.get(SERVER)
    terminals: Any = server.sessions.values() if server is not None else ()
    for sessions in (conversations, terminals):
        for session in sessions:
            # A terminal session that was started in no project has none.
            if session.workspace is not None and session.waits() is not None:
                counts[session.workspace.id] = counts.get(session.workspace.id, 0) + 1
    return counts


def summary(counts: Mapping[str, int]) -> str:
    """What the one item says of the sessions of all projects: "◆ 2 need
    you · 3 done · 5 working".  A count that is zero is left out."""
    parts: list[str] = []
    for count in (NEED, DONE, WORKING):
        number = counts.get(count, 0)
        if number:
            parts.append(f"{number} {'needs you' if count == NEED and number == 1 else count}")
    return f"{SIGN} {' · '.join(parts)}"


def items(editor: Editor, workspace: Workspace) -> list[dict[str, Any]]:
    """What the status bar says of the sessions (doc/SUPERVISION.md 5).

    While at most `OWN_ITEMS` sessions of all projects are not idle, and
    all of them are in WORKSPACE, each has an item of its own, and a click
    on it shows its conversation or its terminal.  Otherwise one item counts
    the sessions of all projects, and a click on it shows the list."""
    found = busy(editor)
    if len(found) > OWN_ITEMS or any(row[0].workspace is not workspace for row in found):
        counts: dict[str, int] = {}
        for _, _, _, count in found:
            counts[count] = counts.get(count, 0) + 1
        item: dict[str, Any] = {
            "text": summary(counts),
            "command": "agent.list",
            "title": "The sessions with agents of all projects: list them",
        }
        if any(getattr(session, "unguarded", False) for session, _, _, _ in found):
            # One of them will not ask before it acts: the item that stands
            # for its own says so, as its own would (11.3).
            item["text"] += f" · {NO_APPROVALS}"
            item["face"] = FACE_UNGUARDED
        return [item]
    return [
        _terminal_item(session, words) if terminal else _item(session, words)
        for session, terminal, words, _ in found
    ]


def _item(session: Any, words: str) -> dict[str, Any]:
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
    return item


def _terminal_item(session: Any, words: str) -> dict[str, Any]:
    """A click shows the session's tab in the terminal panel: a terminal
    session has no conversation."""
    return {
        "text": f"{SIGN} {session.label}: {words}",
        "command": "agent.show_terminal",
        "args": [session.label],
        "title": f"{session.title}: show its terminal",
    }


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
    """COUNT as every part of the interface writes a number of tokens:
    `950`, `37.4k`, `200k`, `1.2M` (doc/CONSISTENCY.md, stage 1)."""
    if count < 1000:
        return str(count)
    if count < 100_000:
        return f"{count / 1000:.1f}".removesuffix(".0") + "k"
    if count < 1_000_000:
        return f"{round(count / 1000)}k"
    return f"{count / 1_000_000:.1f}".removesuffix(".0") + "M"


# What a cost is said to be where it is shown: the agent's own figure, and
# not a bill.  It is said once, in a tooltip, and not after each figure.
COST_TITLE = "Cost, as the agent reports it"


def money(cost: acp.Cost) -> str:
    """COST as it is written: `$0.42`, or the amount and its currency."""
    amount = f"{cost.amount:.2f}"
    if cost.currency.upper() == "USD":
        return f"${amount}"
    return f"{amount} {cost.currency}".strip()


def usage_items(usage: acp.Usage | None) -> list[dict[str, Any]]:
    """What the status bar says of a conversation's use: its cost, if the
    agent sent one.  The context is the input cell's ring and the context
    panel's, and not the status bar's (doc/CONSISTENCY.md, Q1)."""
    if usage is None or usage.cost is None:
        return []
    return [{"text": f"Cost {money(usage.cost)}", "title": COST_TITLE}]
