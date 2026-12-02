"""Helpers for tests of the language server client: a fake server
(`tests/data/lsp/fake_server.py`) and what a test asks of it."""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rig.testing.headless import HeadlessUI

FAKE = Path(__file__).parent / "data" / "lsp" / "fake_server.py"


class FakeServer:
    """The script of a fake server, and the record of what it was sent."""

    def __init__(self, directory: Path, name: str = "fake", **script: Any) -> None:
        self.name = name
        self.path = directory / f"{name}-script.json"
        self.record = directory / f"{name}-record.jsonl"
        self.script: dict[str, Any] = {"record": str(self.record), **script}
        self.write()

    def write(self) -> None:
        self.path.write_text(json.dumps(self.script), encoding="utf-8")

    def set(self, **script: Any) -> None:
        """Change the script, for the messages that come from now on."""
        self.script.update(script)
        self.write()

    @property
    def argv(self) -> list[str]:
        return [sys.executable, str(FAKE), str(self.path)]

    def install(self, ui: HeadlessUI, modes: dict[str, str] | None = None) -> None:
        """Put the server in the engine's table, for MODES, and turn the client on."""
        modes = modes or {"python": "python"}
        ui.eval(
            "from rig import lsp as _lsp; "
            f"_lsp.register(_lsp.Server({self.name!r}, commands=[{self.argv!r}], modes={modes!r}))"
        )
        chosen = {mode: [self.name] for mode in modes}
        ui.eval(f"ed.options.lsp_servers = {{**ed.options.lsp_servers, **{chosen!r}}}")
        ui.eval("ed.options.lsp_enabled = True")

    # -- what it was sent ---------------------------------------------------------------

    def entries(self) -> list[dict[str, Any]]:
        if not self.record.exists():
            return []
        lines = self.record.read_text(encoding="utf-8").splitlines()
        return [json.loads(line) for line in lines if line.strip()]

    def received(self, method: str) -> list[Any]:
        """The parameters of each message of METHOD that has come, in order."""
        return [e.get("params") for e in self.entries() if e.get("method") == method]

    def methods(self) -> list[str]:
        return [e["method"] for e in self.entries() if "method" in e]

    def text(self, uri: str | None = None) -> str | None:
        """The text that the server has for the document, by its own
        reckoning: the last one written, or the last of URI."""
        found = [e for e in self.entries() if "document" in e and uri in (None, e["document"])]
        return found[-1]["text"] if found else None

    def version(self) -> int | None:
        found = [e for e in self.entries() if "document" in e]
        return found[-1]["version"] if found else None

    def wait_for(self, method: str, count: int = 1, timeout: float = 10.0) -> list[Any]:
        """Wait until COUNT messages of METHOD have come, and return them."""
        return wait(lambda: self.received(method) if len(self.received(method)) >= count else None,
                    timeout=timeout, what=f"{count} of {method}")  # fmt: skip


def wait[T](check: Callable[[], T | None], timeout: float = 10.0, what: str = "it") -> T:
    """Call CHECK until it gives something that is true, and return that."""
    deadline = time.monotonic() + timeout
    while True:
        found = check()
        if found:
            return found
        if time.monotonic() > deadline:
            raise AssertionError(f"waited {timeout:g} seconds for {what}")
        time.sleep(0.02)


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def wait_value(ui: HeadlessUI, expr: str, timeout: float = 10.0) -> Any:
    """Wait until EXPR, evaluated in the engine, is true, and return its value."""
    found = wait(lambda: value(ui, expr), timeout=timeout, what=expr)
    ui.idle()
    return found
