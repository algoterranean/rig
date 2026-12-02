"""Helpers for tests of the debug adapter client: a fake adapter
(`tests/data/dap/fake_adapter.py`) and what a test asks of it."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

from lspkit import value, wait, wait_value

from rig.testing.headless import HeadlessUI

__all__ = ["FakeAdapter", "stopped", "value", "wait", "wait_value"]

FAKE = Path(__file__).parent / "data" / "dap" / "fake_adapter.py"

CAPABILITIES = {
    "supportsConfigurationDoneRequest": True,
    "supportsConditionalBreakpoints": True,
    "supportsHitConditionalBreakpoints": True,
    "supportsSetVariable": True,
}


def stopped(reason: str = "breakpoint", thread: int = 1) -> dict[str, Any]:
    """The event that says the program has stopped."""
    return {
        "event": "stopped",
        "body": {"reason": reason, "threadId": thread, "allThreadsStopped": True},
    }


def stack(*frames: tuple[str, str, int]) -> dict[str, Any]:
    """The answer to `stackTrace`: each frame is its name, its file and its line."""
    return {
        "stackFrames": [
            {"id": 100 + index, "name": name, "line": line, "column": 1,
             "source": {"name": Path(path).name, "path": path}}
            for index, (name, path, line) in enumerate(frames)
        ]
    }  # fmt: skip


def variables(*found: tuple[str, str, int]) -> dict[str, Any]:
    """The answer to `variables`: each is its name, its value and its reference."""
    return {
        "variables": [
            {"name": name, "value": text, "type": "int", "variablesReference": reference}
            for name, text, reference in found
        ]
    }


class FakeAdapter:
    """The script of a fake adapter, and the record of what it was sent."""

    def __init__(self, directory: Path, name: str = "fake", **script: Any) -> None:
        self.name = name
        self.path = directory / f"{name}-script.json"
        self.record = directory / f"{name}-record.jsonl"
        self.script: dict[str, Any] = {
            "record": str(self.record),
            "capabilities": dict(CAPABILITIES),
            "answers": {"threads": {"threads": [{"id": 1, "name": "MainThread"}]}},
            "after": {"initialize": [{"event": "initialized"}]},
        }
        self.set(**script)

    def write(self) -> None:
        self.path.write_text(json.dumps(self.script), encoding="utf-8")

    def set(self, **script: Any) -> None:
        """Change the script, for the messages that come from now on.  The
        tables `answers` and `after` are added to, and the rest replaced."""
        for key, found in script.items():
            if key in ("answers", "after") and isinstance(self.script.get(key), dict):
                self.script[key] = {**self.script[key], **found}
            else:
                self.script[key] = found
        self.write()

    @property
    def argv(self) -> list[str]:
        return [sys.executable, str(FAKE), str(self.path)]

    def install(
        self, ui: HeadlessUI, modes: list[str] | None = None, listens: bool = False
    ) -> None:
        """Put the adapter in the engine's table, for MODES."""
        argv = [*self.argv, "--listen", "{port}"] if listens else self.argv
        ui.eval(
            "from rig import dap as _dap; "
            f"_dap.register(_dap.Adapter({self.name!r}, commands=[{argv!r}], "
            f"modes={modes or ['text']!r}, listens={listens!r}))"
        )

    # -- what it was sent ---------------------------------------------------------------

    def entries(self) -> list[dict[str, Any]]:
        if not self.record.exists():
            return []
        lines = self.record.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def received(self, command: str) -> list[Any]:
        """The arguments of each request of COMMAND that has come, in order."""
        return [
            e.get("arguments")
            for e in self.entries()
            if e.get("type") == "request" and e.get("command") == command
        ]

    def commands(self) -> list[str]:
        return [e["command"] for e in self.entries() if e.get("type") == "request"]

    def responses(self) -> list[dict[str, Any]]:
        """The answers that the client gave to what the adapter asked of it."""
        return [e for e in self.entries() if e.get("type") == "response"]

    def wait_for(self, command: str, count: int = 1, timeout: float = 10.0) -> list[Any]:
        """Wait until COUNT requests of COMMAND have come, and return them."""
        return wait(
            lambda: self.received(command) if len(self.received(command)) >= count else None,
            timeout=timeout,
            what=f"{count} of {command}",
        )
