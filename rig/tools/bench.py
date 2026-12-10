"""The latency benchmark (ENGINE 14, Gate B of doc/IMPLEMENTATION.md).

    python -m rig.tools.bench             print the measurements
    python -m rig.tools.bench --check     also exit 1 if a 99th percentile is over the limit

It measures, inside the engine, the time from an `input.key` line arriving to
the `redraw` batch that shows its effect having been handed to the writer:
JSON parsing, dispatch, the command, the view update and JSON encoding.  It
does not include the socket or the frontend.

Keys are sent one at a time, each after the engine has gone idle, so every key
gets a batch of its own.  The buffer is a 10,000-line file with the cursor in
the middle.

    python -m rig.tools.bench --agent "python tests/acpkit.py plain"

With `--agent`, one more run types while an agent streams text into a
conversation in the window beside the file (doc/ACP.md 20.1).  The limit of
that run is the same as that of the others.  It also gives the longest that
one step of the session's took on the loop, which `--check` holds to 50 ms.
The agent is given the prompt `stream SECONDS`, which the scripted agent of
the tests answers with text in small pieces for that long.

A second run with `--agent` types while thirty sessions stream, each into a
conversation that no window shows, and the board is in the window beside
the file (doc/SUPERVISION.md 6).  Its limits are the same.
"""

from __future__ import annotations

import argparse
import json
import shlex
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, cast

from rig.testing.client import running_engine
from rig.testing.headless import HeadlessUI

LINES = 10_000
LIMIT_MS = 5.0
# The longest that one step of an agent's session may hold the loop.
AGENT_STEP_LIMIT_MS = 50.0
SESSIONS = 30  # that stream while the board is on screen

HIGHLIGHT = """
import re as _re
_words = _re.compile(r"\\b(def|return|if|else|for|in|import|from|class|self|None|True|False)\\b"
                     r"|(#.*)|(\\"[^\\"]*\\"|'[^']*')")
def _highlight(buffer, start, end):
    text = buffer[start:end]
    for m in _words.finditer(text):
        face = "keyword" if m.group(1) else "comment" if m.group(2) else "string"
        yield (start + m.start(), start + m.end(), face, 0)
_bench.providers.append(_highlight)
_bench.invalidate(0, len(_bench))
"""


def source() -> str:
    """Ten thousand lines that look like code: mixed lengths, some long enough to wrap."""
    lines: list[str] = []
    n = 0
    while len(lines) < LINES:
        n += 1
        lines.append(f"def function_{n}(self, first, second=None):")
        lines.append(f'    """Docstring number {n}, saying what the function is for."""')
        lines.append(f"    value = first.compute(second, 'literal {n}') + {n}  # a comment here")
        lines.append("    if value is None or value > self.limit:")
        lines.append(
            "        return self.fallback(value, " + ", ".join(f"arg{i}" for i in range(12)) + ")"
        )
        lines.append("    return value")
        lines.append("")
    return "\n".join(lines[:LINES]) + "\n"


def percentile(samples: list[float], q: float) -> float:
    ordered = sorted(samples)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))]


def summarise(samples: list[float]) -> dict[str, float]:
    ms = [s * 1000 for s in samples]
    return {
        "n": len(ms),
        "p50": round(statistics.median(ms), 3),
        "p90": round(percentile(ms, 0.90), 3),
        "p99": round(percentile(ms, 0.99), 3),
        "max": round(max(ms), 3),
        "mean": round(statistics.fmean(ms), 3),
    }


def measure(ui: HeadlessUI, keys: list[str], warmup: int = 50) -> dict[str, Any]:
    """Time each of KEYS twice over: inside the engine, and as this client sees it."""
    for key in keys[:warmup]:
        ui.keys(key)
    ui.client.eval("ed.latency = []")
    seen = threading.Event()
    ui.on_redraw = seen.set
    round_trips: list[float] = []
    for key in keys:
        seen.clear()
        sent = time.perf_counter()
        ui.client.notify("input.key", key)
        if seen.wait(5):
            # Send, engine, receive, and this client's own parsing and layout.
            round_trips.append(time.perf_counter() - sent)
        ui.idle()
    ui.on_redraw = None
    samples: list[float] = json.loads(ui.client.eval("__import__('json').dumps(ed.latency)")[1:-1])
    ui.client.eval("ed.latency = None")
    return {"engine": summarise(samples), "round_trip": summarise(round_trips)}


def attach_server(ui: HeadlessUI, argv: list[str]) -> None:
    """Have the language server that ARGV runs told of every Python buffer
    (doc/LSP.md): each key then sends it a change."""
    ui.eval(
        "from rig import lsp as _lsp; "
        f"_lsp.register(_lsp.Server('bench', commands=[{argv!r}], modes={{'python': 'python'}})); "
        "ed.options.lsp_servers = {'python': ['bench']}; ed.options.lsp_enabled = True"
    )


def wait_for_server(ui: HeadlessUI, seconds: float = 60.0) -> str:
    """Wait until the bench file's server is running; return its state."""
    deadline = time.monotonic() + seconds
    state = "'none'"
    while time.monotonic() < deadline:
        state = ui.client.eval(
            "(_lsp.clients(_bench) or [None])[0] and _lsp.clients(_bench)[0].state"
        )
        if state == "'running'":
            break
        time.sleep(0.05)
    ui.idle()
    return state.strip("'")


def start_agent(ui: HeadlessUI, argv: list[str], root: Path, seconds: float = 30.0) -> str:
    """Start a conversation with the agent that ARGV runs, in a window
    beside the one that is typed in, which keeps the keyboard.  Returns the
    state of the session once it has left `starting`."""
    ui.eval(
        "from rig.std import agent as _agent; from rig.agent.profiles import Profile as _Profile; "
        "from pathlib import Path as _Path; "
        f"_frame = ed.frames[{ui.frame_id}]; _typed_in = _frame.window; "
        f"_session = _agent.open_session(_frame, "
        f"_Profile('bench', 'Bench agent', {tuple(argv)!r}), _Path({str(root)!r})); "
        "_frame.focus_view(_typed_in)"
    )
    deadline = time.monotonic() + seconds
    state = "'starting'"
    while time.monotonic() < deadline:
        state = ui.client.eval("_session.state")
        if state != "'starting'":
            break
        time.sleep(0.05)
    ui.idle()
    return state.strip("'")


def measure_with_agent(ui: HeadlessUI, keys: list[str]) -> dict[str, Any]:
    """Time KEYS while the agent of `start_agent` streams text into its
    conversation.  The run is given enough seconds of text to last."""
    ui.client.eval("_session.slowest.clear(); _session.send('stream 3600')")
    time.sleep(0.2)  # the first pieces are there before the first key
    before = int(ui.client.eval("len(_session.buffer)"))
    result = measure(ui, keys)
    after = int(ui.client.eval("len(_session.buffer)"))
    slowest: dict[str, float] = json.loads(
        ui.client.eval("__import__('json').dumps(_session.slowest)")[1:-1]
    )
    state = ui.client.eval("_session.state").strip("'")
    # The conversation goes, and its agent with it.
    ui.eval("ed.buffers.kill(_session.buffer)")
    result["agent"] = {
        "state_while_typing": state,
        "characters_streamed": after - before,
        "slowest_step_ms": {step: round(s * 1000, 3) for step, s in slowest.items()},
    }
    return result


def start_sessions(ui: HeadlessUI, argv: list[str], root: Path, seconds: float = 60.0) -> int:
    """Start `SESSIONS` conversations with the agent that ARGV runs, none of
    them in a window, and show the board in a window beside the one that is
    typed in, which keeps the keyboard.  Returns how many of the sessions
    are ready for a prompt."""
    ui.eval(
        "from rig.std import agent as _agent; from rig.agent.profiles import Profile as _Profile; "
        "from pathlib import Path as _Path; "
        f"_frame = ed.frames[{ui.frame_id}]; _typed_in = _frame.window; "
        f"_sessions = [_agent.make_session(_frame, "
        f"_Profile('bench', 'Bench agent', {tuple(argv)!r}), _Path({str(root)!r})) "
        f"for _ in range({SESSIONS})]; "
        "[_one.start() for _one in _sessions]; "
        # The board is shown in the window that has the keyboard.
        "_beside = next((w for w in _frame.windows() if w is not _typed_in), None) "
        "or _frame.split(_typed_in, 'h', focus=False); "
        "_frame.focus_view(_beside)"
    )
    ui.call("agent.list")
    ui.eval("_frame.focus_view(_typed_in)")
    deadline = time.monotonic() + seconds
    ready = 0
    while time.monotonic() < deadline:
        ready = int(ui.client.eval("sum(1 for _one in _sessions if _one.state == 'idle')"))
        if ready == SESSIONS:
            break
        time.sleep(0.1)
    ui.idle()
    return ready


def measure_with_sessions(ui: HeadlessUI, keys: list[str]) -> dict[str, Any]:
    """Time KEYS while the sessions of `start_sessions` stream, and the
    board says of each that it works."""
    ui.client.eval(
        "[(_one.slowest.clear(), _one.send('stream 3600')) for _one in _sessions]; "
        "_board_buffer = ed.buffers.get(_agent.LIST); _board_tick = _board_buffer.tick"
    )
    time.sleep(0.5)  # the first pieces are there before the first key
    before = int(ui.client.eval("sum(len(_one.buffer) for _one in _sessions)"))
    result = measure(ui, keys)
    after = int(ui.client.eval("sum(len(_one.buffer) for _one in _sessions)"))
    slowest: dict[str, float] = json.loads(
        ui.client.eval(
            "__import__('json').dumps({_step: max(_one.slowest.get(_step, 0) "
            "for _one in _sessions) for _step in ('read', 'message', 'write')})"
        )[1:-1]
    )
    working = int(ui.client.eval("sum(1 for _one in _sessions if _one.state == 'working')"))
    lines = int(ui.client.eval("len(_agent.board_rows(_board_buffer))"))
    shown = ui.client.eval(
        "any(_view.buffer is _board_buffer for _view in _frame.views_in_order())"
    )
    changes = int(ui.client.eval("_board_buffer.tick - _board_tick"))
    # The conversations go, and their agents with them.
    ui.eval("[ed.buffers.kill(_one.buffer) for _one in _sessions]")
    result["sessions"] = {
        "working_while_typing": working,
        "lines_of_the_board": lines,
        "board_on_screen": shown == "True",
        "changes_to_the_board": changes,
        "characters_streamed": after - before,
        "slowest_step_ms": {step: round(s * 1000, 3) for step, s in slowest.items()},
    }
    return result


def run(
    count: int, server: list[str] | None = None, agent: list[str] | None = None
) -> dict[str, Any]:
    typing = [("abcdefghij klmnop"[i % 17]) for i in range(count)]
    typing = ["<space>" if k == " " else k for k in typing]
    mixed = [(k if i % 9 else "<return>") for i, k in enumerate(typing)]
    results: dict[str, Any] = {}
    with tempfile.TemporaryDirectory() as tmp, running_engine() as path:
        file = Path(tmp) / "bench.py"
        file.write_text(source(), encoding="utf-8")
        with HeadlessUI(path, rows=50, cols=120) as ui:
            if server:
                attach_server(ui, server)
            ui.call("files.find", str(file))
            ui.eval(
                f"_bench = ed.buffers.find_file({str(file)!r}); ed.options.typing_undo_limit = 20"
            )
            if server:
                results["language_server"] = f"{server[0]}: {wait_for_server(ui)}"
            ui.call("goto_line", LINES // 2)
            ui.keys("C-e")
            results["gil_enabled"] = ui.client.eval("__import__('sys')._is_gil_enabled()")
            results["self_insert"] = measure(ui, typing)
            results["self_insert_and_newlines"] = measure(ui, mixed)
            ui.keys("C-M-n", "C-M-n")
            results["three_cursors"] = measure(ui, typing)
            ui.keys("C-g")
            ui.eval(HIGHLIGHT)
            # Type on a line of code that has keywords, a string and a comment,
            # in a part of the file the earlier scenarios did not fill with letters.
            ui.call("goto_line", 2103)
            ui.keys("C-e")
            shown = [len((ui.view.line(n) or [{}, []])[1]) for n in range(2100, 2114)]
            results["highlighted_runs_per_line"] = round(sum(shown) / len(shown), 1)
            results["highlighted_runs_on_typed_line"] = shown[3]
            results["with_simulated_highlighting"] = measure(ui, typing)
            ui.keys("M-<")
            results["at_top_of_file"] = measure(ui, typing)
            ui.eval("_bench.insert(0, 'x = [' + ', '.join(str(n) for n in range(600)) + ']\\n')")
            ui.keys("M-<", "C-e")
            results["in_a_3000_character_line"] = measure(ui, typing)
            if agent:
                # In a part of the file that the other runs left as it was.
                ui.call("goto_line", 7001)
                ui.keys("C-e")
                # The agent runs in another directory, so a file that its
                # command line names from here is named in full.
                agent = [
                    str(Path(part).absolute()) if Path(part).exists() else part for part in agent
                ]
                state = start_agent(ui, agent, Path(tmp))
                results["agent"] = f"{agent[0]}: {state}"
                if state == "idle":
                    results["with_an_agent_streaming"] = measure_with_agent(ui, typing)
                    ready = start_sessions(ui, agent, Path(tmp))
                    results["sessions"] = f"{ready} of {SESSIONS} started"
                    if ready == SESSIONS:
                        results["with_thirty_sessions_and_the_board"] = measure_with_sessions(
                            ui, typing
                        )
            # A burst: keys sent without waiting, as held-down key repeat would.
            started = time.perf_counter()
            batches = ui.batches
            for key in typing:
                ui.client.notify("input.key", key)
            ui.idle(timeout=60)
            elapsed = time.perf_counter() - started
            results["burst"] = {
                "keys": len(typing),
                "seconds": round(elapsed, 3),
                "ms_per_key": round(elapsed * 1000 / len(typing), 3),
                "batches": ui.batches - batches,
            }
            ui.client.notify("ui.detach")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rig.tools.bench")
    parser.add_argument("--keys", type=int, default=1000, help="keys per scenario")
    parser.add_argument("--check", action="store_true", help="fail if a p99 exceeds the limit")
    parser.add_argument("--limit-ms", type=float, default=LIMIT_MS)
    parser.add_argument(
        "--server",
        default="",
        help="the command line of a language server to attach to the file that is typed in",
    )
    parser.add_argument(
        "--agent",
        default="",
        help="the command line of an agent that speaks ACP and answers `stream SECONDS` "
        "with text for that long, which then streams into a conversation while keys are typed",
    )
    args = parser.parse_args(argv)
    results = run(args.keys, shlex.split(args.server) or None, shlex.split(args.agent) or None)
    print(json.dumps(results, indent=1))
    if not args.check:
        return 0
    over: list[str] = []
    for name, result in results.items():
        if isinstance(result, dict) and "engine" in result:
            engine = cast(dict[str, dict[str, float]], result)["engine"]
            if engine["p99"] > args.limit_ms:
                over.append(name)
    streaming: Any = results.get("with_an_agent_streaming")
    if args.agent and streaming is None:
        print(f"the agent did not start ({results.get('agent')})", file=sys.stderr)
        return 1
    if isinstance(streaming, dict):
        told = cast(dict[str, Any], streaming)["agent"]
        steps = cast(dict[str, float], told["slowest_step_ms"])
        slow = [f"{step} {ms} ms" for step, ms in steps.items() if ms > AGENT_STEP_LIMIT_MS]
        if slow:
            print(
                f"a step of the agent's session held the loop for more than "
                f"{AGENT_STEP_LIMIT_MS:g} ms: {', '.join(slow)}",
                file=sys.stderr,
            )
            return 1
        if told["state_while_typing"] != "working" or told["characters_streamed"] <= 0:
            print("the agent did not stream while the keys were typed", file=sys.stderr)
            return 1
    many: Any = results.get("with_thirty_sessions_and_the_board")
    if isinstance(streaming, dict) and many is None:
        print(f"the sessions did not start ({results.get('sessions')})", file=sys.stderr)
        return 1
    if isinstance(many, dict):
        told = cast(dict[str, Any], many)["sessions"]
        steps = cast(dict[str, float], told["slowest_step_ms"])
        slow = [f"{step} {ms} ms" for step, ms in steps.items() if ms > AGENT_STEP_LIMIT_MS]
        if slow:
            print(
                f"with {SESSIONS} sessions, a step of a session held the loop for more than "
                f"{AGENT_STEP_LIMIT_MS:g} ms: {', '.join(slow)}",
                file=sys.stderr,
            )
            return 1
        if told["working_while_typing"] != SESSIONS or told["characters_streamed"] <= 0:
            print("the sessions did not all stream while the keys were typed", file=sys.stderr)
            return 1
        if not told["board_on_screen"] or told["lines_of_the_board"] != SESSIONS:
            print("the board did not show every session while the keys were typed", file=sys.stderr)
            return 1
    if over:
        print(f"p99 over {args.limit_ms} ms in: {', '.join(over)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
