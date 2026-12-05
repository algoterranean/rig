"""A stand-in for a vendor's own program in a terminal: `claude`, `codex` or
`agy` (doc/ACP.md 15).  It talks to no model and needs no account.

It finds its hooks where the vendor's program finds them, and runs them as
that program does: each command with a shell, and the event as JSON on the
command's input.

- With `--settings FILE` it is Claude: the hooks and the status line are in
  FILE.
- With `CODEX_HOME` set it is Codex: the hooks are in `hooks.json` there.
- Otherwise it is the Antigravity CLI: the hooks are in
  `~/.gemini/config/hooks.json`, as named sets.

It then reads lines from its terminal.  A line is the name of an event,
which it reports through its hooks, or one of these:

    status          run the status line command, and print what it prints
    forged EVENT    report EVENT with a token that is not this session's
    env NAME        print the value of a variable
    quit            exit with status 0

After each line it prints what the hooks printed, so a test can wait for it.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

# What Claude gives its status line command, once a session has had an answer.
STATUS = {
    "session_id": "s1",
    "model": {"id": "kit-1", "display_name": "Kit 1"},
    "context_window": {"context_window_size": 200000, "used_percentage": 11.6},
    "rate_limits": {
        "five_hour": {"used_percentage": 41.6, "resets_at": 1738425600},
        "seven_day": {"used_percentage": 18.2, "resets_at": 1738857600},
    },
}


def command(name: str, directory: Path) -> str:
    """A program NAME in DIRECTORY that runs this file with the Python that
    runs the tests, and its path."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{__file__}" "$@"\n', encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def grouped(table: Any) -> dict[str, list[str]]:
    """The commands of each event, where an event has groups of handlers."""
    return {
        event: [item["command"] for group in groups for item in group["hooks"]]
        for event, groups in table.items()
    }


def configured(argv: list[str]) -> tuple[str, dict[str, list[str]], str | None]:
    """The name of the field that names an event, the commands of each
    event, and the status line command."""
    if "--settings" in argv:
        settings = json.loads(Path(argv[argv.index("--settings") + 1]).read_text())
        line = settings.get("statusLine", {}).get("command")
        return "hook_event_name", grouped(settings.get("hooks", {})), line
    home = os.environ.get("CODEX_HOME")
    if home:
        file = Path(home) / "hooks.json"
        table = json.loads(file.read_text()).get("hooks", {}) if file.is_file() else {}
        return "hook_event_name", grouped(table), None
    file = Path.home() / ".gemini" / "config" / "hooks.json"
    sets = json.loads(file.read_text()) if file.is_file() else {}
    found: dict[str, list[str]] = {}
    for entry in sets.values():
        for event, handlers in entry.items():
            if isinstance(handlers, list):
                found.setdefault(event, []).extend(item["command"] for item in handlers)
    return "hookEventName", found, None


def run(text: str, report: dict[str, Any], env: dict[str, str] | None = None) -> str:
    done = subprocess.run(  # noqa: S602 - a vendor runs a hook's command with a shell
        text, shell=True, input=json.dumps(report).encode(), capture_output=True, env=env
    )
    return f"{done.returncode} {done.stdout.decode()!r} {done.stderr.decode()!r}"


def main() -> None:
    key, events, line = configured(sys.argv[1:])
    print("ready", flush=True)
    for typed in sys.stdin:
        words = typed.split()
        if not words:
            continue
        if words[0] == "quit":
            return
        if words[0] == "env":
            print(f"{words[1]} is {os.environ.get(words[1], 'not set')}", flush=True)
            continue
        if words[0] == "status":
            said = run(line, STATUS) if line else "no status line"
            print(f"status line: {said}", flush=True)
            continue
        env = None
        if words[0] == "forged":
            env = {**os.environ, "RIG_AGENT_TOKEN": "0" * 32}
            words = words[1:]
        event = words[0]
        report = {key: event, "session_id": "s1", "cwd": os.getcwd()}
        if len(words) > 1:
            report["notification_type"] = words[1]
        ran = [run(text, report, env) for text in events.get(event, [])]
        print(f"did {event}: {'; '.join(ran) if ran else 'no hook'}", flush=True)


if __name__ == "__main__":
    main()
