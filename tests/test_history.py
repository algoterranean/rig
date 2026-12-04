"""Histories that last (ALG-41): what the file holds, and that the histories
of prompts and searches are there again after a restart."""

from __future__ import annotations

import json
import stat
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from rig.history import parse, trimmed
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- the file --------------------------------------------------------------------------


def test_a_list_keeps_its_newest_entries() -> None:
    assert trimmed(["a", "b", "c"], 2) == ["b", "c"]
    assert trimmed(["a"], 2) == ["a"]
    assert trimmed([], 2) == []


def test_only_lists_of_strings_are_read() -> None:
    text = json.dumps(
        {
            "format": 1,
            "histories": {
                "files": ["a", "", 3, "b", None, "c"],
                "search": "not a list",
                "empty": [],
                "eval": ["1 + 1"],
            },
        }
    )
    assert parse(text, 2) == {"files": ["b", "c"], "eval": ["1 + 1"]}
    for other in ["", "not json", "[]", '{"histories": []}', '{"format": 1}']:
        assert parse(other, 10) == {}


# -- across a restart ------------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def wait_for(condition: Callable[[], bool], what: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


@contextmanager
def engine(data: Path) -> Iterator[HeadlessUI]:
    with running_engine(env={"RIG_DATA_DIR": str(data)}) as path:
        with HeadlessUI(path, rows=14, cols=90) as ui:
            yield ui


def stop(ui: HeadlessUI) -> None:
    """Stop the engine as the user does, and wait until it has gone."""
    pid = value(ui, "__import__('os').getpid()")
    ui.client.notify("engine.call", "engine.exit", [])
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        listed = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
        ).stdout.strip()
        if not listed or listed.startswith("Z"):
            return
        time.sleep(0.02)
    raise AssertionError("the engine did not stop")


def kept(data: Path) -> dict[str, list[str]]:
    return json.loads((data / "history.json").read_text())["histories"]


def test_prompts_and_searches_are_remembered_after_a_restart(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.keys("M-x")
        ui.type("eval_expression")
        ui.keys("<return>")
        ui.type("21 * 2")
        ui.keys("<return>")
        ui.type("needle in a haystack")
        ui.keys("C-a", "C-s")
        ui.type("haystack")
        ui.keys("<return>")
        assert value(ui, "ed.histories['search']") == ["haystack"]
        stop(ui)
    assert kept(data)["eval"] == ["21 * 2"] and kept(data)["search"] == ["haystack"]
    assert stat.S_IMODE((data / "history.json").stat().st_mode) == 0o600
    with engine(data) as ui:
        assert value(ui, "ed.histories['eval']") == ["21 * 2"]
        ui.keys("M-x")
        ui.type("eval_expression")
        ui.keys("<return>")
        ui.keys("M-p")  # the entry of the engine before is the one stepped back to
        assert ui.prompt is not None and ui.prompt.endswith("21 * 2")
        ui.keys("C-g", "C-s", "M-p")
        assert ui.prompt is not None and ui.prompt.endswith("haystack")
        ui.keys("C-g")


def test_the_histories_are_written_as_they_change(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.eval("ed.options.session_delay = 0.05")
        ui.eval("ed.kept_histories._timer.cancel(); ed.kept_histories._schedule()")
        assert not (data / "history.json").exists()  # nothing to write yet
        ui.keys("M-x")
        ui.type("eval_expression")
        ui.keys("<return>")
        ui.type("1 + 1")
        ui.keys("<return>")
        # The list of commands is written first, when the write falls between
        # the two prompts, so the file is not enough: wait for this list.
        wait_for(
            lambda: (data / "history.json").exists() and "eval" in kept(data),
            "the write of the evaluation",
        )
        assert kept(data)["eval"] == ["1 + 1"]


def test_each_list_has_a_limit(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.eval("ed.options.history_limit = 3")
        for n in range(5):
            ui.keys("M-x")
            ui.type("eval_expression")
            ui.keys("<return>")
            ui.type(f"{n}")
            ui.keys("<return>")
        assert value(ui, "ed.histories['eval']") == ["2", "3", "4"]
        # A list that was longer before the limit was lowered is cut in the file.
        ui.eval("ed.histories['files'] = [str(n) for n in range(10)]")
        stop(ui)
    assert kept(data)["eval"] == ["2", "3", "4"] and kept(data)["files"] == ["7", "8", "9"]


def test_a_prompt_that_hides_what_is_typed_keeps_no_history(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.eval(
            "async def _ask():\n"
            "    await ed.minibuffer.read('Password: ', masked=True, history='secrets')\n"
            "ed.start_task(_ask(), name='ask', frame=ed.frame)"
        )
        ui.type("hunter2")
        ui.keys("<return>")
        assert value(ui, "ed.histories.get('secrets')") is None
        stop(ui)
    assert (
        not (data / "history.json").exists() or "hunter2" not in (data / "history.json").read_text()
    )


def test_a_history_that_is_kept_in_memory_only_is_not_written(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.eval(
            "from rig import history as _history; _history.in_memory(ed).add('private')\n"
            "async def _ask(name):\n"
            "    await ed.minibuffer.read('Say: ', history=name)\n"
        )
        for name, said in (("private", "between us"), ("public", "for everyone")):
            ui.eval(f"ed.start_task(_ask({name!r}), name='ask', frame=ed.frame)")
            ui.type(said)
            ui.keys("<return>")
        # It is a history all the same: M-p brings the entry back.
        assert value(ui, "ed.histories['private']") == ["between us"]
        ui.eval("ed.start_task(_ask('private'), name='ask', frame=ed.frame)")
        ui.keys("M-p")
        assert ui.prompt == "Say: between us"
        ui.keys("C-g")
        assert "between us" not in value(ui, "ed.kept_histories.take()")
        stop(ui)
    assert kept(data) == {"public": ["for everyone"]}
    assert "between us" not in (data / "history.json").read_text()


def test_the_option_turns_it_off(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data).mkdir()
    (data / "history.json").write_text(json.dumps({"format": 1, "histories": {"eval": ["old"]}}))
    (data.parent / "config").mkdir()
    init = data.parent / "config" / "init.py"
    init.write_text("from rig import ed\n\ned.options.history_persist = False\n")
    with running_engine(
        env={"RIG_DATA_DIR": str(data), "RIG_CONFIG_DIR": str(init.parent)}
    ) as path:
        with HeadlessUI(path, rows=14, cols=90) as ui:
            assert value(ui, "ed.options.history_persist") is False
            assert value(ui, "ed.histories.get('eval')") is None  # not read
            ui.keys("M-x")
            ui.type("eval_expression")
            ui.keys("<return>")
            ui.type("new")
            ui.keys("<return>")
            stop(ui)
    assert kept(data) == {"eval": ["old"]}  # and not written
