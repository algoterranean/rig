"""Count what the supervision of many sessions costs (doc/SUPERVISION.md 11).

    python -m rig.tools.supervise --count
    python -m rig.tools.supervise --count --sessions 3 10 --json

For 3, 10 and 30 scripted sessions in several projects, of which a third ask
for a permission, a third have ended a turn that nobody saw and a third
work, this counts the keys from an ordinary buffer of another project to
the answer of each request, by each of three ways:

    queue    `C-c i a` goes to the oldest request, and `a` allows it
    prompt   `C-c i y` asks about it in the prompt area, and `a` allows it
    board    `C-c i l` shows the board, `N` goes to the line, and `a` allows it

The first two are the same keys every time.  On the board `N` steps from
the line that the cursor is on, if the session of that line waits, so it is
pressed until the cursor is on the request that has waited longest, and the
presses are counted.

It also counts the keys to a session that is done, and the interruptions
that were delivered and the notices that were held once every session of
the three kinds was as it is, with `agent_notify_when` at `boundary` and at
`at_once`.  The design claims that no count of keys grows with the number of
sessions.  A key is counted only when it did what the design says: the tool
fails when a key goes anywhere but to the request that has waited longest.

The sessions are of the scripted agent `tests/acpkit.py`, so this runs only
in a checkout.  The times of a person are not counted here: `agent.rehearse`
is for those.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from rig.agent import measure
from rig.testing.client import running_engine
from rig.testing.headless import HeadlessUI

SESSIONS = (3, 10, 30)
WHEN = ("boundary", "at_once")
WORKBENCH = {"capabilities": ["panels", "workbench"]}
# The keys that reach a request by each way, and the key that allows it.
WAYS = {
    "queue": (("C-c", "i", "a"), "a"),
    "prompt": (("C-c", "i", "y"), "a"),
    "board": (("C-c", "i", "l"), "a"),
}
STEP = "N"  # on the board: to the line of the session that waits, or of the next
NEXT = WAYS["queue"][0]


class Wrong(Exception):
    """The keys did not do what the design says."""


def _value(ui: HeadlessUI, expr: str) -> Any:
    return ast.literal_eval(ui.client.eval(expr))


def _until(ui: HeadlessUI, expr: str, seconds: float = 60.0) -> None:
    """Wait until EXPR is true in the engine."""
    deadline = time.monotonic() + seconds
    while not _value(ui, f"bool({expr})"):
        if time.monotonic() > deadline:
            raise Wrong(f"timed out waiting for {expr}")
        time.sleep(0.02)
        ui.idle()


def _home(ui: HeadlessUI) -> None:
    """Give the keyboard to the ordinary buffer again, in its own project.
    Going back is not a part of any count."""
    if _value(ui, "_agent.board_rows(_frame.focus.buffer) is not None"):
        ui.keys("q")  # the board gives its window back to the buffer that it had
    ui.eval(
        "_frame.switch(_own); "
        "_frame.focus_view(next(w for w in _frame.windows() if w.buffer is _task))"
    )
    ui.idle()
    if not _value(ui, "_frame.focus.buffer is _task and _frame.workspace is _own"):
        raise Wrong("the ordinary buffer did not get the keyboard back")


def _front(ui: HeadlessUI) -> tuple[str, str]:
    """The label of the session at the front of the queue, and how it waits."""
    return _value(ui, "[(s.label, w.kind) for s, w in _attention.queue()][0]")


def _answered(ui: HeadlessUI) -> list[str]:
    return _value(ui, "[e.session for e in _attention.record().events() if e.kind == 'answered']")


def _reached(ui: HeadlessUI, way: str) -> str | None:
    """The label of the session whose request the keys of WAY have reached."""
    if way == "queue":
        return _value(
            ui,
            "(lambda s: s.label if s is not None and s.waiting() and _frame.focus.cursor.pos "
            "== s.place_of(s.waiting()[0].entry) else None)"
            "(_agent.session_of(_frame.focus.buffer))",
        )
    if way == "prompt":
        # The prompt area asks about the oldest request, and the keyboard
        # has not left the ordinary buffer.
        _until(ui, "_frame.id in _agent._questions()", 5.0)
        asked = ui.model.keys or ""
        if not _value(ui, "_frame.focus.buffer is _task"):
            return None
        return _value(
            ui,
            f"next((s.label for s in _agent.sessions() if s.waiting() and "
            f"{asked!r}.startswith(_agent._question(s, s.waiting()[0]))), None)",
        )
    return _value(ui, "getattr(_agent.on_line(_frame.focus), 'label', None)")


def _count_answered(ui: HeadlessUI) -> int:
    ui.idle()
    return _value(ui, "sum(1 for e in _attention.record().events() if e.kind == 'answered')")


def _answer(ui: HeadlessUI, way: str) -> tuple[int, int, int]:
    """Answer the request that has waited longest by WAY, from the ordinary
    buffer.  Returns the keys that it took, and how many of them were
    presses of `N` on the board and how many an answer that was pressed
    again."""
    reach, allow = WAYS[way]
    wanted, kind = _front(ui)
    if kind != "blocked":
        raise Wrong(f"no request waits: the front of the queue is {wanted}, which is {kind}")
    before = _answered(ui)
    ui.keys(*reach)
    pressed, steps, again = len(reach), 0, 0
    found = _reached(ui, way)
    if way == "board":
        # `N` steps from the line that the cursor is on, if the session of
        # that line waits: it is pressed until the cursor is on the request.
        waiting = _value(ui, "len(_attention.queue())")
        if _value(ui, "_agent.board_rows(_frame.focus.buffer) is None"):
            raise Wrong(f"{' '.join(reach)} did not show the board")
        while found != wanted and pressed < len(reach) + waiting:
            ui.keys(STEP)
            pressed += 1
            steps += 1
            found = _reached(ui, way)
    if found != wanted:
        raise Wrong(f"{' '.join(reach)} reached {found}, and {wanted} has waited longest")
    ui.keys(allow)
    pressed += 1
    if way == "board" and _count_answered(ui) == len(before):
        # The key showed a request that the echo area had not shown, and
        # answered nothing: the next one answers it.
        ui.keys(allow)
        pressed += 1
        again += 1
    _until(
        ui, f"{len(before)} < sum(1 for e in _attention.record().events() if e.kind == 'answered')"
    )
    if _answered(ui)[len(before) :] != [wanted]:
        raise Wrong(f"{allow} after {' '.join(reach)} did not answer the request of {wanted}")
    _home(ui)
    return pressed, steps, again


def _ask(ui: HeadlessUI, asking: list[int]) -> None:
    """Have each of the sessions ASKING ask, one after another, so that
    they wait in that order."""
    for index in asking:
        _until(ui, f"_sessions[{index}].state == 'idle'")
        ui.eval(f"_sessions[{index}].send('ask')")
        _until(ui, f"_sessions[{index}].state == 'asking'")


def count(sessions: int, when: str, kit: Path) -> dict[str, Any]:
    """Run SESSIONS scripted sessions with `agent_notify_when` at WHEN, and
    count.  KIT is the file of the scripted agent."""
    projects = measure.projects(sessions)
    asking = [index for index in range(sessions) if index % 3 == 0]
    done = [index for index in range(sessions) if index % 3 == 1]
    working = [index for index in range(sessions) if index % 3 == 2]
    argv = (sys.executable, str(kit), "plain")
    with tempfile.TemporaryDirectory() as tmp, running_engine() as path:
        top = Path(tmp).resolve()
        roots = [top / f"project-{number + 1}" for number in range(projects)]
        for root in [*roots, top / "own"]:
            root.mkdir()
            (root / "notes.txt").write_text("hello\n", encoding="utf-8")
        names = [str(root) for root in roots]
        with HeadlessUI(path, rows=40, cols=120, attach=WORKBENCH) as ui:
            ui.eval(
                "from rig.std import agent as _agent, agent_attention as _attention, "
                "agent_budget as _budget; "
                "from rig.agent.profiles import Profile as _Profile; "
                "from pathlib import Path as _Path; "
                f"_frame = ed.frames[{ui.frame_id}]; "
                f"ed.options.agent_notify_when = {when!r}; "
                f"_spaces = [ed.workspaces.add(_Path(root)) for root in {names!r}]; "
                f"_profile = _Profile('kit', 'Scripted agent', {argv!r}); "
                f"_sessions = [_agent.make_session(_frame, _profile, "
                f"_spaces[index % {projects}].root, workspace=_spaces[index % {projects}]) "
                f"for index in range({sessions})]; "
                "[one.start() for one in _sessions]"
            )
            # The ordinary task is in a project of its own, which has no session.
            ui.call("project.add", str(top / "own"))
            ui.call("files.find", str(top / "own" / "notes.txt"))
            ui.eval("_own = _frame.workspace; _task = _frame.focus.buffer")
            _until(ui, "all(one.state == 'idle' for one in _sessions)")
            # A third ask, a third end a turn that nobody sees, a third work.
            _ask(ui, asking)
            for index in done:
                ui.eval(f"_sessions[{index}].send('say done')")
            for index in working:
                ui.eval(f"_sessions[{index}].send('wait')")
            _until(ui, f"all(_sessions[i].attention.ended is not None for i in {done!r})")
            _until(ui, f"all(_sessions[i].state == 'working' for i in {working!r})")
            ui.idle()
            delivered = _value(
                ui, "sum(1 for e in _attention.record().events() if e.kind == 'interrupted')"
            )
            held = _value(ui, "len(_budget.budget().held)")
            keys: dict[str, list[int]] = {}
            board_steps: list[int] = []
            board_again: list[int] = []
            to_done: list[int] = []
            for way in WAYS:
                if way != "queue":
                    _ask(ui, asking)
                answers = [_answer(ui, way) for _ in asking]
                keys[way] = [pressed for pressed, _, _ in answers]
                if way == "board":
                    board_steps = [steps for _, steps, _ in answers]
                    board_again = [again for _, _, again in answers]
                if way != "queue":
                    continue
                # With no request left, the same key goes to each session
                # that is done, the one that has waited longest first.
                for _ in done:
                    wanted, kind = _front(ui)
                    ui.keys(*NEXT)
                    found = _value(
                        ui, "getattr(_agent.session_of(_frame.focus.buffer), 'label', None)"
                    )
                    if kind != "finished" or found != wanted:
                        raise Wrong(f"{' '.join(NEXT)} reached {found}, and {wanted} is next")
                    to_done.append(len(NEXT))
                    _home(ui)
            ui.eval("[ed.buffers.kill(one.buffer) for one in _sessions]")
    return {
        "when": when,
        "sessions": sessions,
        "projects": projects,
        "asking": len(asking),
        "done": len(done),
        "working": len(working),
        "keys": keys,
        # Of the keys on the board: the presses of `N` for each request, and
        # the answers that were pressed again because the first showed a
        # request that the echo area had not shown.
        "board_steps": board_steps,
        "board_again": board_again,
        "keys_to_done": to_done,
        "delivered": delivered,
        "held": held,
    }


def _keys(found: list[int]) -> str:
    """The keys of each request as one cell: one number if all are the same."""
    if not found:
        return "-"
    low, high = min(found), max(found)
    return str(low) if low == high else f"{low} to {high}"


def table(results: list[dict[str, Any]]) -> list[str]:
    """The counts as the lines of a table."""
    head = (
        "agent_notify_when", "Sessions", "Projects", "Ask", "Done", "Work",
        "Keys: queue", "prompt", "board", "to done", "Delivered", "Held",
    )  # fmt: skip
    rows: list[tuple[str, ...]] = [head]
    for found in results:
        rows.append(
            (
                found["when"],
                *(
                    str(found[name])
                    for name in ("sessions", "projects", "asking", "done", "working")
                ),
                *(_keys(found["keys"][way]) for way in WAYS),
                _keys(found["keys_to_done"]),
                str(found["delivered"]),
                str(found["held"]),
            )
        )
    return measure.table(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rig.tools.supervise")
    parser.add_argument("--count", action="store_true", required=True, help="print the counts")
    parser.add_argument("--sessions", type=int, nargs="+", default=list(SESSIONS))
    parser.add_argument("--json", action="store_true", help="print the counts as JSON")
    args = parser.parse_args(argv)
    kit = measure.scripted_agent()
    if kit is None:
        print("the scripted agent is a file of the tests: run this in a checkout", file=sys.stderr)
        return 2
    try:
        results = [count(number, when, kit) for number in args.sessions for when in WHEN]
    except Wrong as exc:
        print(f"the count failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(results, indent=1) if args.json else "\n".join(table(results)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
