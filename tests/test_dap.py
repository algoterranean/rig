"""Debugging the user's programs through the Debug Adapter Protocol (doc/DEBUG.md)."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from dapkit import FakeAdapter, stack, stopped, value, variables, wait, wait_value

from rig.dap import adapters, launch, lines, model
from rig.dap.client import error_text, request_message, response_message
from rig.dap.connection import free_port
from rig.dap.launch import Launch, LaunchError
from rig.dap.lines import Shown
from rig.dap.model import Frame, Scope, Thread, Variable
from rig.modes import lookup
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- messages ---------------------------------------------------------------------------


def test_a_request_and_the_answer_to_one_that_the_adapter_made() -> None:
    assert request_message(3, "next", {"threadId": 1}) == {
        "seq": 3,
        "type": "request",
        "command": "next",
        "arguments": {"threadId": 1},
    }
    assert "arguments" not in request_message(4, "configurationDone")
    asked = {"seq": 9, "type": "request", "command": "runInTerminal"}
    assert response_message(5, asked, {"processId": 7}) == {
        "seq": 5,
        "type": "response",
        "request_seq": 9,
        "command": "runInTerminal",
        "success": True,
        "body": {"processId": 7},
    }
    refused = response_message(6, asked, error="no terminal")
    assert refused["success"] is False and refused["message"] == "no terminal"
    assert "body" not in refused


def test_what_a_failed_answer_says() -> None:
    assert error_text({"message": "cancelled"}) == "cancelled"
    assert error_text({}) == "an error"
    detailed = {
        "message": "failed",
        "body": {"error": {"format": "no file {path}", "variables": {"path": "a.py"}}},
    }
    assert error_text(detailed) == "no file a.py"


# -- configurations ---------------------------------------------------------------------


def test_a_configuration_is_read_from_its_table() -> None:
    found = launch.parse(
        "server",
        {"module": "app.server", "args": ["--port", "8000"], "cwd": "src", "env": {"A": "1"}},
    )
    assert found == Launch(
        "server", module="app.server", args=("--port", "8000"), cwd="src", env={"A": "1"}
    )
    attach = launch.parse("a", {"request": "attach", "adapter": "debugpy", "port": 5678})
    assert (attach.request, attach.port, attach.adapter) == ("attach", 5678, "debugpy")


@pytest.mark.parametrize(
    ("table", "reason"),
    [
        ("text", "a table"),
        ({}, "`program` or a `module`"),
        ({"program": "a.py", "module": "a"}, "not both"),
        ({"program": "a.py", "colour": "red"}, "no key 'colour'"),
        ({"program": "a.py", "args": "x"}, "args: the value has the wrong type"),
        ({"program": "a.py", "args": [1]}, "every argument is a string"),
        ({"program": "a.py", "env": {"A": 1}}, "every value is a string"),
        ({"program": "a.py", "port": True}, "port: the value has the wrong type"),
        ({"program": "a.py", "request": "run"}, "`launch` or `attach`"),
        ({"program": "a.py", "console": "tty"}, "`pipes` or `terminal`"),
        ({"request": "attach", "adapter": "debugpy"}, "a `port` or a `pid`"),
        ({"request": "attach", "port": 1}, "an `adapter`"),
    ],
)
def test_a_configuration_that_cannot_be_run_says_why(table: Any, reason: str) -> None:
    with pytest.raises(LaunchError, match=reason):
        launch.parse("x", table)
    assert not launch.valid({"x": table})


def test_the_option_takes_only_configurations_that_can_be_run() -> None:
    assert launch.valid({})
    assert launch.valid({"a": {"program": "a.py"}, "b": {"module": "m"}})
    assert not launch.valid({"": {"program": "a.py"}})
    assert not launch.valid({launch.THIS_FILE: {"program": "a.py"}})
    assert not launch.valid([])


def test_the_text_that_is_agreed_to_does_not_depend_on_the_order_of_the_keys() -> None:
    one = launch.text({"program": "a.py", "args": ["x"]})
    assert one == launch.text({"args": ["x"], "program": "a.py"})
    assert one != launch.text({"program": "a.py", "args": ["y"]})


def test_paths_are_made_whole_under_the_root(tmp_path: Path) -> None:
    found = launch.resolved(Launch("x", program="src/a.py", cwd="src"), tmp_path, "/usr/bin/py")
    assert found.program == str(tmp_path / "src" / "a.py")
    assert found.cwd == str(tmp_path / "src")
    assert found.python == "/usr/bin/py"
    assert launch.resolved(Launch("x", module="m"), tmp_path).cwd == str(tmp_path)
    assert launch.resolved(Launch("x", program="/abs/a.py"), tmp_path).program == "/abs/a.py"
    # A Python that is named by a path is in the project; a bare name is on PATH.
    named = launch.resolved(Launch("x", module="m", python=".venv/bin/python"), tmp_path, "other")
    assert named.python == str(tmp_path / ".venv" / "bin" / "python")
    assert launch.resolved(Launch("x", module="m", python="python3.14"), tmp_path).python == (
        "python3.14"
    )


def test_one_line_says_what_a_configuration_runs() -> None:
    assert launch.summary(Launch("x", program="a.py", args=("-v",))) == "a.py -v"
    assert launch.summary(Launch("x", module="pytest")) == "-m pytest"
    assert launch.summary(Launch("x", request="attach", port=5678)) == "attach to 127.0.0.1:5678"
    assert launch.summary(Launch("x", request="attach", pid=12)) == "attach to process 12"


TESTS = """\
import pytest

def helper():
    return 1

@pytest.mark.slow
def test_one():
    x = helper()
    assert x

class TestThing:
    value = 1

    def test_two(self):
        assert self.value

    async def test_three(self):
        pass

    def helper(self):
        pass

def test_last():
    pass
"""


@pytest.mark.parametrize(
    ("line", "found"),
    [
        (1, ""),
        (4, ""),  # in a function that is not a test
        (6, "test_one"),  # on its decorator
        (8, "test_one"),
        (11, "TestThing"),
        (12, "TestThing"),
        (15, "TestThing::test_two"),
        (18, "TestThing::test_three"),
        (21, "TestThing"),  # in a method that is not a test
        (24, "test_last"),
    ],
)
def test_the_test_at_a_line(line: int, found: str) -> None:
    assert launch.test_at(TESTS, line) == found


def test_no_test_is_found_in_what_is_not_python() -> None:
    assert launch.test_at("def broken(:\n", 1) is None


# -- adapters ---------------------------------------------------------------------------


def test_the_table_names_an_adapter_for_a_mode() -> None:
    table = adapters.adapters
    assert adapters.for_mode(lookup("python")) is table["debugpy"]
    for name in ("c", "cpp", "rust"):
        mode = lookup(name)
        if mode is not None:
            assert adapters.for_mode(mode) is table["lldb-dap"]
    assert adapters.for_mode(lookup("text")) is None
    # The user's choice for a mode comes before the table's.
    assert adapters.for_mode(lookup("python"), {"python": "dlv"}) is table["dlv"]
    assert adapters.for_mode(lookup("python"), {"python": "nothing"}) is None


def test_the_command_line_of_an_adapter() -> None:
    debugpy = adapters.adapters["debugpy"]
    assert adapters.command_line(debugpy, {}, sys.executable) == [
        sys.executable,
        "-m",
        "debugpy.adapter",
    ]
    assert adapters.command_line(debugpy, {}, "") is None  # no Python has it
    missing = replace(debugpy, commands=[["no-such-program-anywhere"]])
    assert adapters.command_line(missing) is None
    own = {"debugpy": [sys.executable, "-X", "dev"]}
    assert adapters.command_line(debugpy, own) == [sys.executable, "-X", "dev"]


def test_the_arguments_that_each_adapter_is_launched_with() -> None:
    table = adapters.adapters
    run = Launch(
        "x", program="/p/a.py", args=("1",), cwd="/p", env={"A": "b"}, python="/venv/python"
    )
    python = table["debugpy"].launch_arguments(run)
    assert python["program"] == "/p/a.py" and python["python"] == "/venv/python"
    assert python["args"] == ["1"] and python["cwd"] == "/p" and python["env"] == {"A": "b"}
    assert python["console"] == "integratedTerminal"  # the client runs the program
    module = table["debugpy"].launch_arguments(Launch("x", module="pytest"))
    assert module["module"] == "pytest" and "program" not in module and "python" not in module
    attach = Launch("x", request="attach", port=5678)
    assert table["debugpy"].launch_arguments(attach)["connect"] == {
        "host": "127.0.0.1",
        "port": 5678,
    }
    assert table["debugpy"].launch_arguments(replace(attach, pid=9))["processId"] == 9
    native = table["lldb-dap"].launch_arguments(run)
    assert native["env"] == ["A=b"] and native["program"] == "/p/a.py"
    assert table["lldb-dap"].launch_arguments(replace(attach, pid=9)) == {"pid": 9}
    go = table["dlv"].launch_arguments(run)
    assert go["mode"] == "debug" and go["env"] == {"A": "b"}
    assert table["dlv"].listens and "{port}" in "".join(table["dlv"].commands[0])
    # A program that waits on a port for debugpy or dlv has its adapter with it.
    assert table["debugpy"].connects(attach) and table["dlv"].connects(attach)
    assert not table["debugpy"].connects(replace(attach, port=0, pid=9))
    assert not table["debugpy"].connects(run) and not table["lldb-dap"].connects(attach)
    # "This file" is for an adapter that runs a source file as it is.
    assert table["debugpy"].runs_source and table["dlv"].runs_source
    assert not table["lldb-dap"].runs_source


# -- what an adapter says -----------------------------------------------------------------


def test_the_stack_and_the_variables_are_read_from_whatever_is_sent() -> None:
    assert model.threads({"threads": [{"id": 1, "name": "Main"}, {"name": "no id"}, 7]}) == [
        Thread(1, "Main")
    ]
    assert model.threads(None) == []
    found = model.frames(
        {
            "stackFrames": [
                {"id": 4, "name": "f", "line": 3, "source": {"path": "/p/a.py", "name": "a.py"}},
                {"id": 5, "name": "g", "line": 9, "column": 2, "source": {"path": "/p/b.py"}},
                {"id": "x"},
            ]
        }
    )
    assert found == [
        Frame(4, "f", "/p/a.py", 3, 1, "a.py"),
        Frame(5, "g", "/p/b.py", 9, 2, "b.py"),
        Frame(0, "?", "", 0, 1, ""),
    ]
    assert model.scopes({"scopes": [{"name": "Locals", "variablesReference": 2}]}) == [
        Scope("Locals", 2, False)
    ]
    assert model.variables({"variables": [{"name": "x", "value": "1"}, "junk"]}) == [
        Variable("x", "1", "", 0),
        Variable("?", "", "", 0),
    ]


# -- the lines of `*debug*` ---------------------------------------------------------------


def shown() -> Shown:
    return Shown(
        "run (fake) is paused: breakpoint",
        [Thread(1, "MainThread"), Thread(2, "worker")],
        1,
        [Frame(100, "area", "/p/shapes.py", 12, 1, "shapes.py"), Frame(101, "main", "", 30, 1, "")],
        0,
        [Scope("Locals", 1, False), Scope("Globals", 2, True)],
        {
            ("Locals",): [
                Variable("self", "<Shape>", "Shape", 3),
                Variable("width", "3", "int", 0),
            ],
            ("Locals", "self"): [Variable("name", "'a'", "str", 0)],
        },
        {("Locals",), ("Locals", "self")},
    )


def test_the_lines_of_a_stopped_program() -> None:
    found = lines.render(shown())
    assert [line.text for line in found] == [
        "run (fake) is paused: breakpoint",
        "",
        "Threads:",
        "> MainThread",
        "  worker",
        "",
        "Stack of MainThread, innermost first:",
        "> area  shapes.py:12",
        "  main  (no source)",
        "",
        "▾ Locals",
        "  ▾ self = <Shape>",
        "      name = 'a'",
        "    width = 3",
        "▸ Globals",
    ]
    by_text = {line.text.strip(): line for line in found}
    assert (by_text["worker"].kind, by_text["worker"].key) == ("thread", 2)
    assert (by_text["main  (no source)"].kind, by_text["main  (no source)"].key) == ("frame", 1)
    assert by_text["▸ Globals"].key == ("Globals",)
    inner = by_text["name = 'a'"]
    # What holds a variable is what `setVariable` is told: the reference of `self`.
    assert (inner.key, inner.holder, inner.variable) == (
        ("Locals", "self", "name"),
        3,
        Variable("name", "'a'", "str", 0),
    )
    assert by_text["width = 3"].holder == 1


def test_what_is_folded_or_not_fetched_or_long() -> None:
    state = shown()
    state.unfolded = {("Locals",), ("Globals",)}
    state.children[("Locals",)] = [Variable("text", "a\nb" + "x" * 300, "str", 0)]
    state.children[("Globals",)] = []
    found = [line.text for line in lines.render(state)]
    assert found[-4] == "▾ Locals"
    assert found[-3].startswith("    text = a\\nb") and found[-3].endswith("…")
    assert len(found[-3]) == len("    text = ") + lines.VALUE_WIDTH
    assert found[-2:] == ["▾ Globals", "    (nothing)"]
    state.unfolded = {("Locals",), ("Locals", "self")}
    state.children = {("Locals",): [Variable("self", "<S>", "S", 3)]}
    assert [line.text for line in lines.render(state)][-3:] == [
        "  ▾ self = <S>",
        "      (not fetched)",
        "▸ Globals",
    ]


def test_a_program_that_runs_has_one_line() -> None:
    assert [line.text for line in lines.render(Shown("run (fake) is running"))] == [
        "run (fake) is running"
    ]


# -- against a running engine, with a fake adapter ----------------------------------------

WORKBENCH = {"capabilities": ["panels", "workbench"]}
PROGRAM = "one\ntwo\nthree\nfour\nfive\n"

SETUP = """
from rig import dap as _dap
from rig import workbench as _wb
from rig.debug import breakpoints as _bp
def _state():
    s = _dap.session()
    if s is None:
        return None
    # A stop counts once what there is to show of it has been fetched.
    return ('fetching' if s.fetching else s.state, s.frames[s.selected].line if s.frames else None)
def _marked():
    return [(b.name, b.line_of(sp.start)) for b in ed.buffers for sp in b.layer('debug-line')]
def _signs(buffer):
    return {buffer.line_of(sp.start): sp.get('gutter')['text'] for sp in buffer.layer('debug')}
def _text(name):
    b = ed.buffers.get(name)
    return b.text if b is not None else None
def _goto(view, text):
    b = view.buffer
    line = next(n for n in range(1, b.line_count + 1) if text in b.line_text(n))
    pos = b.line_start(line) + (len(b.line_text(line)) - len(b.line_text(line).lstrip()))
    view.selections.set([(pos, pos)])
"""

SCOPES = {
    "$by": "frameId",
    "100": {
        "scopes": [
            {"name": "Locals", "variablesReference": 1, "expensive": False},
            {"name": "Globals", "variablesReference": 2, "expensive": True},
        ]
    },
    "101": {"scopes": [{"name": "Locals", "variablesReference": 5, "expensive": False}]},
}
VARIABLES = {
    "$by": "variablesReference",
    "1": variables(("count", "3", 0), ("items", "[1, 2]", 3)),
    "2": variables(("VERSION", "'1'", 0)),
    "3": variables(("0", "1", 0), ("1", "2", 0)),
    "5": variables(("depth", "0", 0)),
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = (tmp_path / "alpha").resolve()
    root.mkdir()
    (root / "prog.txt").write_text(PROGRAM)
    (root / "other.txt").write_text(PROGRAM)
    return root


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    with running_engine(env={"RIG_DATA_DIR": str(tmp_path / "data")}) as path:
        yield path


@pytest.fixture
def ui(engine: Any, project: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=30, cols=100, attach=WORKBENCH) as session:
        session.eval(SETUP)
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        session.call("project.add", str(project))
        session.open(project / "prog.txt")
        yield session
        session.eval("ed.debugger.paused and ed.debugger.resume_from_anywhere('abort')")


def script(project: Path, **more: Any) -> dict[str, Any]:
    """A program that stops at line 2 of `prog.txt` as soon as it is configured."""
    prog = str(project / "prog.txt")
    found: dict[str, Any] = {
        "answers": {
            "stackTrace": stack(("inner", prog, 2), ("outer", prog, 5)),
            "scopes": SCOPES,
            "variables": VARIABLES,
        },
        "after": {"configurationDone": [stopped()]},
    }
    for key, table in more.items():
        found[key] = {**found.get(key, {}), **table} if isinstance(table, dict) else table
    return found


@pytest.fixture
def fake(ui: HeadlessUI, project: Path, tmp_path: Path) -> FakeAdapter:
    adapter = FakeAdapter(tmp_path, **script(project))
    adapter.install(ui)
    return adapter


def start(ui: HeadlessUI, name: str = "this file") -> None:
    ui.call("debug.start", name)


def paused_at(ui: HeadlessUI, line: int) -> None:
    wait_value(ui, f"_state() == ('paused', {line})")


def modeline(ui: HeadlessUI) -> str:
    """What the modeline of the main area's window says, where one is drawn."""
    return value(ui, "' '.join(run[1] for run in _f.window._modeline_items())")


def status_bar(ui: HeadlessUI) -> list[str]:
    """The texts at the left of the status bar."""
    return value(ui, "[item['text'] for item in _wb.describe_status(_f)[0]]")


def debug_text(ui: HeadlessUI) -> str:
    return value(ui, "_text('*debug*')")


def follow(ui: HeadlessUI, text: str) -> None:
    """Follow the link on the line of `*debug*` that has TEXT."""
    ui.call("debug.show")
    ui.eval(f"_goto(ed.frames[{ui.frame_id}].focus, {text!r})")
    ui.keys("<return>")


def test_a_breakpoint_is_sent_and_the_program_stops_at_it(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    ui.eval("_goto(_f.window, 'two')")
    ui.keys("<f9>")
    assert ui.message == "Breakpoint at line 2"
    start(ui)
    paused_at(ui, 2)
    # The session's life, in the order that the protocol gives it.
    commands = fake.commands()
    assert commands[:2] == ["initialize", "launch"]
    assert commands.index("setBreakpoints") < commands.index("configurationDone")
    assert fake.received("initialize")[0]["linesStartAt1"] is True
    launched = fake.received("launch")[0]
    assert launched["program"] == str(project / "prog.txt") and launched["cwd"] == str(project)
    sent = fake.received("setBreakpoints")[0]
    assert sent["source"]["path"] == str(project / "prog.txt")
    assert sent["breakpoints"] == [{"line": 2}]
    # What is shown: the line, the stack and the variables, and what is paused.
    assert value(ui, "_marked()") == [("prog.txt", 2)]
    assert value(ui, "(_f.window.buffer.name, _f.window.buffer.line_of(_f.window.cursor.pos))") == (
        "prog.txt",
        2,
    )
    text = debug_text(ui)
    assert text.startswith("this file (fake) is paused: breakpoint\n")
    assert "> MainThread\n" in text
    assert "> inner  prog.txt:2\n  outer  prog.txt:5\n" in text
    assert "▾ Locals\n    count = 3\n  ▸ items = [1, 2]\n▸ Globals\n" in text
    assert "[this file paused]" in modeline(ui) and "[paused]" not in modeline(ui)
    assert "this file is paused (breakpoint) at prog.txt, line 2, in inner" in ui.message
    assert "*debug*" in [tab["title"] for tab in ui.panels()["bottom"]["tabs"]]
    assert value(ui, "[t.progress for t in ed.tasks if t.name == 'debug this file']") == ["paused"]
    bar = status_bar(ui)
    assert "[this file paused]" in bar and "⟳ debug this file: paused" in bar
    assert not any("debug adapter" in text for text in bar)  # the adapter is not the user's task
    # The expensive scope was not asked for.
    assert [each["variablesReference"] for each in fake.received("variables")] == [1]


def test_each_step_asks_the_adapter_and_the_line_follows(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    prog = str(project / "prog.txt")
    start(ui)
    paused_at(ui, 2)
    for key, command, line in (
        (("<f10>",), "next", 3),
        (("<f11>",), "stepIn", 4),
        (("S-<f11>",), "stepOut", 5),
    ):
        fake.set(
            answers={"stackTrace": stack(("inner", prog, line))}, after={command: [stopped("step")]}
        )
        ui.keys(*key)
        fake.wait_for(command)
        paused_at(ui, line)
        assert fake.received(command) == [{"threadId": 1}]
        assert value(ui, "_marked()") == [("prog.txt", line)]
    # Continue: nothing is paused, and the display says so.
    ui.keys("<f5>")
    fake.wait_for("continue")
    wait_value(ui, "_state() == ('running', None)")
    assert value(ui, "_marked()") == []
    assert "paused]" not in modeline(ui)
    assert debug_text(ui) == "this file (fake) is running\n"
    assert value(ui, "[t.progress for t in ed.tasks if t.name == 'debug this file']") == ["running"]
    # The stepping keys are the debugger's only while something is paused.
    ui.call("debug.next")
    assert "this file is running, and not paused" in ui.message
    # The program can be stopped where it is.
    fake.set(after={"pause": [stopped("pause")]})
    ui.call("debug.pause")
    paused_at(ui, 5)
    assert "this file (fake) is paused: pause" in debug_text(ui)


def test_a_variable_unfolds_and_stays_unfolded(ui: HeadlessUI, fake: FakeAdapter) -> None:
    start(ui)
    paused_at(ui, 2)
    follow(ui, "items")
    fake.wait_for("variables", 2)
    wait_value(ui, "'▾ items' in _text('*debug*')")
    assert "  ▾ items = [1, 2]\n      0 = 1\n      1 = 2\n" in debug_text(ui)
    assert fake.received("variables")[1] == {"variablesReference": 3}
    # The cursor is still on the line that was followed.
    assert value(ui, "ed.buffers.get('*debug*').line_text(ed.buffers.get('*debug*').line_of("
                     f"ed.frames[{ui.frame_id}].focus.cursor.pos))").strip() == "▾ items = [1, 2]"  # fmt: skip
    # A step fetches it again, because it is unfolded.
    fake.set(after={"next": [stopped("step")]})
    ui.keys("<f10>")
    fake.wait_for("variables", 4)
    wait_value(ui, "_state() == ('paused', 2) and '0 = 1' in _text('*debug*')")
    # Following it again folds it, and asks nothing.
    follow(ui, "items")
    wait_value(ui, "'▸ items' in _text('*debug*')")
    assert "0 = 1" not in debug_text(ui)
    # A scope that is expensive is fetched when it is asked for.
    follow(ui, "Globals")
    wait_value(ui, "'VERSION' in _text('*debug*')")
    assert "▾ Globals\n    VERSION = '1'\n" in debug_text(ui)


def test_the_frames_and_the_threads_are_chosen(ui: HeadlessUI, fake: FakeAdapter) -> None:
    fake.set(
        answers={"threads": {"threads": [{"id": 1, "name": "Main"}, {"id": 2, "name": "worker"}]}}
    )
    start(ui)
    paused_at(ui, 2)
    ui.keys("C-c", "u")
    paused_at(ui, 5)
    assert fake.received("scopes")[-1] == {"frameId": 101}
    assert "  inner  prog.txt:2\n> outer  prog.txt:5\n" in debug_text(ui)
    assert "▾ Locals\n    depth = 0\n" in debug_text(ui)
    assert value(ui, "_marked()") == [("prog.txt", 5)]
    ui.keys("C-c", "d")
    paused_at(ui, 2)
    follow(ui, "outer")  # the same, by its line in the buffer
    paused_at(ui, 5)
    follow(ui, "worker")
    wait_value(ui, "_dap.session().thread == 2")
    assert fake.received("stackTrace")[-1]["threadId"] == 2
    assert "  Main\n> worker\n" in debug_text(ui)
    ui.keys("<f10>")
    assert fake.wait_for("next") == [{"threadId": 2}]


def test_evaluating_and_setting_a_variable_in_the_program(
    ui: HeadlessUI, fake: FakeAdapter
) -> None:
    fake.set(answers={"evaluate": {"result": "42"}, "setVariable": {"value": "7"}})
    start(ui)
    paused_at(ui, 2)
    ui.keys("C-c", "u")
    paused_at(ui, 5)
    ui.keys("M-:")
    ui.type("count * 14")
    ui.keys("<return>")
    wait(lambda: fake.received("evaluate"))
    ui.idle()
    assert ui.message == "42"
    assert fake.received("evaluate") == [
        {"expression": "count * 14", "context": "repl", "frameId": 101}
    ]
    ui.keys("C-c", "d")
    paused_at(ui, 2)
    ui.call("debug.show")
    ui.eval(f"_goto(ed.frames[{ui.frame_id}].focus, 'count = 3')")
    ui.keys("s")
    assert (ui.prompt or "").startswith("Set count to:")
    ui.type("7")
    ui.keys("<return>")
    assert fake.wait_for("setVariable") == [
        {"variablesReference": 1, "name": "count", "value": "7"}
    ]
    wait(lambda: ui.message == "count = 7")
    # A step while the value is being asked for: the reference that the
    # line had is of a stop that is over, and it is not sent.
    fake.set(after={"next": [stopped("step")]})
    ui.eval(f"_goto(ed.frames[{ui.frame_id}].focus, 'count = 3')")
    ui.keys("s")
    assert (ui.prompt or "").startswith("Set count to:")
    ui.keys("<f10>")
    fake.wait_for("next")
    paused_at(ui, 2)
    ui.type("9")
    ui.keys("<return>")
    wait(lambda: ui.message == "this file has moved on since count was shown: nothing was set")
    assert len(fake.received("setVariable")) == 1
    # On a line that is no variable's it says where to be.
    ui.eval(f"_goto(ed.frames[{ui.frame_id}].focus, 'Threads')")
    ui.call("debug.set_variable", "1")
    assert "Put the cursor on a variable's line" in ui.message


def test_an_adapter_that_cannot_set_a_variable_is_not_asked(
    ui: HeadlessUI, fake: FakeAdapter
) -> None:
    fake.set(capabilities={"supportsConfigurationDoneRequest": True})
    start(ui)
    paused_at(ui, 2)
    ui.call("debug.show")
    ui.eval(f"_goto(ed.frames[{ui.frame_id}].focus, 'count = 3')")
    ui.call("debug.set_variable", "7")
    assert ui.message == "fake cannot set a variable"
    assert fake.received("setVariable") == []


def test_conditions_and_hit_counts_go_where_the_adapter_supports_them(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    ui.eval("_goto(_f.window, 'two')")
    ui.keys("C-u", "<f9>")
    ui.type("x > 1")
    ui.keys("<return>")
    ui.eval("_goto(_f.window, 'four')")
    ui.call("debug.breakpoint_hits", "3")
    assert ui.message == "Breakpoint at line 4 stops at hit 3"
    start(ui)
    paused_at(ui, 2)
    assert fake.received("setBreakpoints")[0]["breakpoints"] == [
        {"line": 2, "condition": "x > 1"},
        {"line": 4, "hitCondition": "3"},
    ]
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    # An adapter that supports neither is sent the lines, and the user is told.
    fake.set(capabilities={"supportsConfigurationDoneRequest": True})
    start(ui)
    paused_at(ui, 2)
    assert fake.received("setBreakpoints")[-1]["breakpoints"] == [{"line": 2}, {"line": 4}]
    log = value(ui, "_text('*messages*') or ''")
    assert "fake does not support conditions" in log and "fake does not support hit counts" in log


def test_breakpoints_that_change_while_the_program_runs(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    prog = str(project / "prog.txt")
    start(ui)
    paused_at(ui, 2)
    assert fake.received("setBreakpoints") == []  # there were none to send
    ui.eval(f"_f.window.show(ed.buffers.visit({prog!r})); _goto(_f.window, 'three')")
    ui.keys("<f9>")
    sent = fake.wait_for("setBreakpoints")
    assert sent[0]["source"]["path"] == prog and sent[0]["breakpoints"] == [{"line": 3}]
    # One in another file is that file's.
    ui.open(project / "other.txt")
    ui.eval("_goto(_f.window, 'five')")
    ui.keys("<f9>")
    sent = fake.wait_for("setBreakpoints", 2)
    assert sent[1]["source"]["path"] == str(project / "other.txt")
    # Removing the last one of a file sends that it has none.
    ui.keys("<f9>")
    sent = fake.wait_for("setBreakpoints", 3)
    assert sent[2]["source"]["path"] == str(project / "other.txt") and sent[2]["breakpoints"] == []
    # A buffer that is killed takes its breakpoints with it, and the adapter is told.
    ui.keys("<f9>")
    assert fake.wait_for("setBreakpoints", 4)[3]["breakpoints"] == [{"line": 5}]
    ui.eval("ed.buffers.kill(_f.window.buffer)")
    sent = fake.wait_for("setBreakpoints", 5)
    assert sent[4]["source"]["path"] == str(project / "other.txt") and sent[4]["breakpoints"] == []
    # An edit moves a breakpoint, and saving sends where it is now.
    ui.eval(f"_b = ed.buffers.visit({prog!r}); _b.insert(0, 'zero\\n'); _b.save()")
    sent = fake.wait_for("setBreakpoints", 6)
    assert sent[5]["source"]["path"] == prog and sent[5]["breakpoints"] == [{"line": 4}]


def test_a_breakpoint_that_the_adapter_cannot_place_is_marked(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    fake.set(
        answers={
            "setBreakpoints": {
                "breakpoints": [
                    {"verified": True, "line": 2},
                    {"verified": False, "message": "no code here"},
                ]
            }
        }
    )
    ui.eval(
        "_bp.toggle(ed.debugger, _f.window.buffer, 2); _bp.toggle(ed.debugger, _f.window.buffer, 4)"
    )
    start(ui)
    paused_at(ui, 2)
    assert value(ui, "_signs(_f.window.buffer)") == {2: "●", 4: "○"}
    log = value(ui, "_text('*messages*')")
    assert "fake could not place the breakpoint at line 4 of prog.txt: no code here" in log
    # The adapter may place it later, and says so.
    fake.set(
        after={
            "next": [
                {
                    "event": "breakpoint",
                    "body": {
                        "reason": "changed",
                        "breakpoint": {
                            "verified": True,
                            "line": 4,
                            "source": {"path": str(project / "prog.txt")},
                        },
                    },
                }
            ]
        }
    )
    ui.keys("<f10>")
    wait_value(ui, "_signs(_f.window.buffer) == {2: '●', 4: '●'}")
    # When the session is over, no mark says what an adapter thought.
    fake.set(
        answers={"setBreakpoints": {"breakpoints": [{"verified": False}, {"verified": False}]}}
    )
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    assert value(ui, "_signs(_f.window.buffer)") == {2: "●", 4: "●"}


def test_the_editors_own_code_is_not_the_adapters(ui: HeadlessUI, fake: FakeAdapter) -> None:
    import rig.keys

    own = rig.keys.__file__
    ui.eval(f"_own = ed.buffers.visit({own!r}); _bp.toggle(ed.debugger, _own, 3)")
    ui.eval("_s = ed.buffers.get('*scratch*'); _s.replace(0, len(_s), 'x = 1\\n')")
    ui.eval("_bp.toggle(ed.debugger, _s, 1)")
    ui.eval("_bp.toggle(ed.debugger, _f.window.buffer, 2)")
    start(ui)
    paused_at(ui, 2)
    assert [each["source"]["path"] for each in fake.received("setBreakpoints")] == [
        value(ui, "str(_f.window.buffer.file)")
    ]
    # With the option, the files that the editor runs are sent too.
    ui.eval("ed.options.debug_own_code = True; _bp.toggle(ed.debugger, _own, 5)")
    sent = fake.wait_for("setBreakpoints", 2)
    assert sent[1]["source"]["path"] == own
    assert sent[1]["breakpoints"] == [{"line": 3}, {"line": 5}]
    ui.eval("ed.options.debug_own_code = False; ed.buffers.kill(_own)")


def test_a_session_that_dies_says_so_and_leaves_nothing_paused(
    ui: HeadlessUI, fake: FakeAdapter
) -> None:
    fake.set(die_on="next")
    start(ui)
    paused_at(ui, 2)
    pid = value(ui, "_dap.session().client.transport.pid")
    ui.keys("<f10>")
    wait_value(ui, "_dap.session() is None")
    assert "this file failed: fake stopped: it exited with status 3" in ui.message
    assert "the fake adapter was told to die" in ui.message
    assert value(ui, "_marked()") == []
    assert "paused]" not in modeline(ui)
    assert debug_text(ui) == "this file (fake) is ended\n"
    assert "this file failed" in value(ui, "_text('*debug output*')")
    assert value(ui, "[t.name for t in ed.tasks if t.name.startswith('debug')]") == []
    # Why it went is still in its log.
    ui.call("debug.log")
    assert "the fake adapter was told to die" in value(ui, "_text('*debug log*')")
    ui.keys("<f10>")  # the key is no longer the debugger's
    ui.call("debug.next")
    assert ui.message == "Nothing is paused"
    wait(lambda: not alive(pid))


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_an_adapter_that_refuses_the_launch(ui: HeadlessUI, fake: FakeAdapter) -> None:
    fake.set(errors={"launch": "the program is not executable"})
    start(ui)
    wait_value(ui, "_dap.session() is None")
    assert ui.message == "this file failed: fake: the program is not executable"
    assert "this file failed: fake: the program is not executable." in value(
        ui, "_text('*debug output*')"
    )


def test_an_adapter_that_answers_the_launch_only_when_it_is_configured(
    ui: HeadlessUI, fake: FakeAdapter
) -> None:
    # As debugpy does.  The session must not wait for the answer first.
    fake.set(hold={"launch": "configurationDone"})
    start(ui)
    paused_at(ui, 2)
    assert fake.commands()[:3] == ["initialize", "launch", "configurationDone"]


def test_an_adapter_that_is_not_installed(ui: HeadlessUI, fake: FakeAdapter) -> None:
    ui.eval(
        "_dap.register(_dap.Adapter('fake', commands=[['no-such-adapter-anywhere']], "
        "modes=['text'], install='get it from somewhere'))"
    )
    start(ui)
    assert ui.message == "fake is not installed: get it from somewhere"
    assert value(ui, "_dap.session()") is None


def test_stop_and_restart(ui: HeadlessUI, fake: FakeAdapter) -> None:
    ui.call("debug.stop")
    assert ui.message == "No program is being debugged; debug.start starts one"
    start(ui)
    paused_at(ui, 2)
    pid = value(ui, "_dap.session().client.transport.pid")
    start(ui)  # one program at a time
    assert ui.message == "this file is being debugged; debug.stop ends it"
    ui.keys("S-<f5>")
    wait_value(ui, "_dap.session() is None")
    assert fake.received("disconnect") == [{"restart": False, "terminateDebuggee": True}]
    assert ui.message == "this file ended"
    assert value(ui, "_marked()") == []
    wait(lambda: not alive(pid))
    # Again, with nothing asked: what was last debugged in this project.
    ui.call("debug.restart")
    paused_at(ui, 2)
    again = value(ui, "_dap.session().client.transport.pid")
    assert again != pid
    ui.call("debug.restart")  # and while it runs: it is ended first
    wait_value(ui, f"_dap.session() is not None and _dap.session().client.transport.pid != {again}")
    paused_at(ui, 2)
    assert len(fake.received("launch")) == 3
    wait(lambda: not alive(again))


def test_the_program_ends_by_itself(ui: HeadlessUI, fake: FakeAdapter) -> None:
    fake.set(
        after={
            "configurationDone": [
                {"event": "output", "body": {"category": "stdout", "output": "prog.txt:3: seen\n"}},
                {"event": "output", "body": {"category": "telemetry", "output": "secret\n"}},
                {"event": "exited", "body": {"exitCode": 2}},
                {"event": "terminated"},
            ]
        }
    )
    start(ui)
    wait_value(ui, "_dap.session() is None")
    assert ui.message == "this file ended: the program exited with status 2"
    text = value(ui, "_text('*debug output*')")
    assert text.splitlines()[1] == "$ debug this file: " + value(ui, "str(_f.window.buffer.file)")
    assert "prog.txt:3: seen\n" in text and "secret" not in text
    assert text.endswith("this file ended: the program exited with status 2.\n")
    # The place that the output names is a link, as in a build's output.
    ui.call("next_result")
    assert value(ui, "(_f.window.buffer.name, _f.window.buffer.line_of(_f.window.cursor.pos))") == (
        "prog.txt",
        3,
    )


ECHO = "import sys; print('name?', flush=True); print('hello ' + sys.stdin.readline().strip())"


def test_the_client_runs_the_program_and_gives_it_input(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    asked = {
        "request": "runInTerminal",
        "arguments": {
            "kind": "integrated",
            "cwd": str(project),
            "args": [sys.executable, "-c", ECHO],
            "env": {"RIG_TEST_VARIABLE": "1", "RIG_TEST_REMOVED": None},
        },
    }
    fake.set(after={"configurationDone": [asked]})
    start(ui)
    wait_value(ui, "'name?' in (_text('*debug output*') or '')")
    assert fake.responses()[0]["success"] is True
    ui.eval(
        f"ed.frames[{ui.frame_id}].focus_view(ed.show(ed.buffers.get('*debug output*'), 'output'))"
    )
    ui.keys("i")
    assert (ui.prompt or "").startswith("Input for this file:")
    ui.type("Ada")
    ui.keys("<return>")
    wait_value(ui, "'hello Ada' in _text('*debug output*')")
    assert "name?\nAda\nhello Ada\n" in value(ui, "_text('*debug output*')")
    # The program is the session's: it ends with it.
    fake.set(after={"configurationDone": [{**asked, "arguments": {
        **asked["arguments"], "args": [sys.executable, "-c", "import time; time.sleep(60)"]}}]})  # fmt: skip
    ui.call("debug.restart")
    wait_value(ui, "_dap.session() is not None and _dap.session().process is not None "
                   "and _dap.session().process.pid is not None")  # fmt: skip
    pid = value(ui, "_dap.session().process.pid")
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    wait(lambda: not alive(pid))


def test_input_is_refused_when_the_adapter_runs_the_program(
    ui: HeadlessUI, fake: FakeAdapter
) -> None:
    start(ui)
    paused_at(ui, 2)
    ui.call("debug.input", "x")
    assert "this file takes no input here" in ui.message


def test_a_program_that_needs_a_terminal_runs_in_one(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    program = "import os, sys; print('tty', sys.stdin.isatty(), os.environ['RIG_TEST_VARIABLE'])"
    asked = {
        "request": "runInTerminal",
        "arguments": {
            "kind": "integrated",
            "cwd": str(project),
            "args": [sys.executable, "-c", program + "; import time; time.sleep(60)"],
            "env": {"RIG_TEST_VARIABLE": "set"},
        },
    }
    fake.set(after={"configurationDone": [asked]})
    ui.eval(
        "ed.options.debug_configurations = {'tty': {'program': 'prog.txt', 'adapter': 'fake', "
        "'console': 'terminal'}}"
    )
    start(ui, "tty")
    found = "[b.name for b in ed.buffers if b.name.startswith('*terminal') and 'tty True set' in b.text]"
    assert wait_value(ui, found) == [f"*terminal: {Path(sys.executable).name}*"]
    assert fake.responses()[0]["success"] is True
    # It is not on pipes, so there is nothing to send a line to.
    ui.call("debug.input", "x")
    assert "this file takes no input here" not in ui.message and "takes no input" in ui.message
    # The program is the session's, though no adapter of this test would end
    # it: it has a process group of its own, and the session stops it.
    pid = wait_value(ui, "[__import__('rig.std.terminal').std.terminal.terminal_of(b).pid "
                         "for b in ed.buffers if b.name.startswith('*terminal')][0]")  # fmt: skip
    assert alive(pid)
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    wait(lambda: not alive(pid), what="the program on the terminal to be gone")
    ui.eval("[ed.buffers.kill(b) for b in list(ed.buffers) if b.name.startswith('*terminal')]")


def test_the_test_at_the_cursor_is_debugged(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    # The fake stands in for debugpy, under its name.
    adapter = FakeAdapter(tmp_path, name="debugpy", **script(project))
    adapter.install(ui, modes=["python"])
    file = project / "test_things.py"
    file.write_text(TESTS)
    ui.call("debug.start_test")
    assert ui.message == "debug.start_test is for a Python file"
    ui.open(file)
    ui.eval("_goto(_f.window, 'assert self.value')")
    ui.call("debug.start_test")
    launched = adapter.wait_for("launch")[0]
    assert launched["args"] == [f"{file}::TestThing::test_two", "-s"]
    assert launched["cwd"] == str(project)
    wait_value(ui, "_state() is not None and _state()[0] == 'paused'")
    assert "[test TestThing::test_two paused]" in status_bar(ui)
    # It is what `debug.restart` runs again, and what `debug.start` offers first.
    ui.call("debug.restart")
    assert adapter.wait_for("launch", 2)[1]["args"] == launched["args"]
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    ui.keys("<f5>")
    assert (ui.prompt or ui.message).startswith("Debug (default test TestThing::test_two):")
    ui.keys("C-g")


def test_restart_runs_what_this_session_ran_and_not_another_projects(
    ui: HeadlessUI, fake: FakeAdapter, project: Path, tmp_path: Path
) -> None:
    start(ui)  # "this file" of the first project
    paused_at(ui, 2)
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    other = (tmp_path / "beta").resolve()
    other.mkdir()
    (other / "main.txt").write_text(PROGRAM)
    ui.call("project.add", str(other))
    ui.open(other / "main.txt")
    start(ui)  # and of the second, under the same name
    paused_at(ui, 2)
    assert fake.received("launch")[-1]["program"] == str(other / "main.txt")
    ui.call("debug.restart")
    launched = fake.wait_for("launch", 3)
    assert launched[2]["program"] == str(other / "main.txt")
    assert launched[2]["cwd"] == str(other)
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")


def test_a_stop_whose_details_cannot_be_fetched_is_still_a_stop(
    ui: HeadlessUI, fake: FakeAdapter
) -> None:
    # The program has stopped whether or not the adapter can say where.
    fake.set(errors={"scopes": "the frame has gone"}, after={"next": [stopped("step")]})
    start(ui)
    paused_at(ui, 2)
    assert "fake: the frame has gone" in value(ui, "_text('*messages*')")
    assert "> inner  prog.txt:2" in debug_text(ui)  # the stack that was fetched is kept
    # With no stack at all it can still be stepped and let go on.
    fake.set(errors={"stackTrace": "no stack"})
    ui.keys("<f10>")
    assert fake.wait_for("next") == [{"threadId": 1}]
    wait_value(ui, "_state() == ('paused', None)")
    wait(lambda: "this file is paused (step) at nowhere that it names" in ui.message)
    assert "[this file paused]" in status_bar(ui)
    ui.keys("<f5>")
    assert fake.wait_for("continue") == [{"threadId": 1}]
    wait_value(ui, "_dap.session().state == 'running'")


def test_a_frame_chosen_while_the_first_variables_are_awaited_shows_its_own(
    ui: HeadlessUI, fake: FakeAdapter
) -> None:
    # The variables of the innermost frame are slow to come.  Those of its
    # caller, asked for after them, come first.
    fake.set(delay={"variables": {"$by": "variablesReference", "1": 1.0}})
    start(ui)
    fake.wait_for("variables")
    assert value(ui, "(_dap.session().state, _dap.session().fetching)") == ("paused", True)
    ui.call("debug.up")
    assert fake.received("variables")[-1] == {"variablesReference": 5}
    assert "▾ Locals\n    depth = 0\n" in debug_text(ui)
    # The slow answer is of a frame that is no longer the one on show.
    paused_at(ui, 5)
    wait(lambda: len(fake.received("variables")) == 2, timeout=3)
    time.sleep(1.2)
    assert value(ui, "[v.name for v in _dap.session().children[('Locals',)]]") == ["depth"]
    text = debug_text(ui)
    assert "> outer  prog.txt:5" in text and "depth = 0" in text and "count = 3" not in text


def test_a_breakpoint_set_while_the_adapter_is_being_configured_is_sent(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    fake.set(delay={"setBreakpoints": 1.0})
    ui.eval("_bp.toggle(ed.debugger, _f.window.buffer, 2)")
    start(ui)
    # The adapter has been sent line 2 and has not answered yet, and the
    # user sets another.
    fake.wait_for("setBreakpoints")
    assert value(ui, "_dap.session()._configured") is False
    ui.eval("_bp.toggle(ed.debugger, _f.window.buffer, 4)")
    sent = fake.wait_for("setBreakpoints", 2)
    assert [each["breakpoints"] for each in sent] == [[{"line": 2}], [{"line": 2}, {"line": 4}]]
    # Both were sent before the program was let run.
    fake.wait_for("configurationDone")
    commands = fake.commands()
    assert commands.count("setBreakpoints") == 2
    assert commands.index("configurationDone") > max(
        index for index, command in enumerate(commands) if command == "setBreakpoints"
    )


def test_the_last_output_is_read_before_the_session_is_over(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    # The adapter and the program speak on separate pipes: the adapter can
    # say that the program has ended before its last output has been read.
    program = "import time; print('first', flush=True); time.sleep(0.8); print('the last line')"
    asked = {
        "request": "runInTerminal",
        "arguments": {
            "kind": "integrated",
            "cwd": str(project),
            "args": [sys.executable, "-c", program],
        },
    }
    fake.set(
        after={
            "configurationDone": [
                asked,
                {"event": "exited", "body": {"exitCode": 0}},
                {"event": "terminated"},
            ]
        }
    )
    start(ui)
    wait_value(ui, "_dap.session() is None")
    text = value(ui, "_text('*debug output*')")
    assert "first\nthe last line\n" in text
    assert text.endswith("this file ended: the program exited with status 0.\n")


def settings(project: Path, text: str) -> None:
    (project / ".rig").mkdir(exist_ok=True)
    (project / ".rig" / "settings.toml").write_text(text)


CONFIGURED = """\
[options.debug_configurations.run]
program = "prog.txt"
args = ["--fast"]
env = { MODE = "test" }
adapter = "fake"
"""


def answer(ui: HeadlessUI, letter: str) -> None:
    ui.type(letter)  # one letter answers, with no Return


def ask(ui: HeadlessUI, name: str) -> None:
    """Ask for NAME at the prompt of `debug.start`, without waiting for what follows."""
    ui.keys("<f5>")
    assert (ui.prompt or "").startswith("Debug")
    ui.type(name)
    ui.keys("<return>")


def test_a_configuration_from_the_projects_file_is_asked_about(
    ui: HeadlessUI, fake: FakeAdapter, project: Path, tmp_path: Path
) -> None:
    settings(project, CONFIGURED)
    ui.keys("<f5>")
    assert (ui.prompt or "").startswith("Debug (default this file):")
    ui.type("ru")
    assert ui.candidates() == ["run"]
    ui.keys("<return>")
    # All of it is shown, and nothing has been started.
    assert (ui.prompt or "").startswith("Debug the configuration 'run' that *debug output* shows?")
    shown = value(ui, "_text('*debug output*')")
    assert "names this configuration 'run'" in shown
    for part in ('"program": "prog.txt"', '"--fast"', '"MODE": "test"', '"adapter": "fake"'):
        assert part in shown
    assert fake.commands() == []
    answer(ui, "n")
    assert ui.message == "Not debugged"
    assert fake.commands() == [] and value(ui, "_dap.session()") is None
    # Agreed to, it runs, with what the file says.
    ask(ui, "run")
    answer(ui, "y")
    paused_at(ui, 2)
    launched = fake.received("launch")[0]
    assert launched["program"] == str(project / "prog.txt")
    assert launched["args"] == ["--fast"] and launched["env"] == {"MODE": "test"}
    assert "[run paused]" in modeline(ui)
    trusted = json.loads((tmp_path / "data" / "trusted-launches.json").read_text())
    assert list(trusted["launches"]) == [str(project)]
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    # It is not asked about twice.
    ask(ui, "run")
    paused_at(ui, 2)
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    # Changed, it is another program, and is asked about again.
    settings(project, CONFIGURED.replace("--fast", "--delete-everything"))
    ask(ui, "run")
    assert (ui.prompt or "").startswith("Debug the configuration 'run'")
    assert "--delete-everything" in value(ui, "_text('*debug output*')")
    answer(ui, "n")
    assert len(fake.received("launch")) == 2


def test_the_users_own_configurations_are_not_asked_about(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    ui.eval(
        "ed.options.debug_configurations = {'mine': {'program': 'other.txt', 'adapter': 'fake', "
        "'stop_on_entry': True, 'extra': {'justMyCode': False}}}"
    )
    ui.keys("<f5>")
    ui.type("mi")
    assert ui.candidates() == ["mine"]
    ui.keys("<return>")
    paused_at(ui, 2)
    launched = fake.received("launch")[0]
    assert launched["program"] == str(project / "other.txt")
    assert launched["stopOnEntry"] is True and launched["justMyCode"] is False
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    ui.call("debug.start", "nothing of that name")
    assert ui.message == "There is no configuration named 'nothing of that name'"
    # A project cannot name the adapter's program or the debuggee's Python.
    settings(
        project, "[options]\ndebug_adapter_commands = { fake = ['sh'] }\ndebug_python = 'sh'\n"
    )
    ui.eval("ed.projects.reload()")
    log = value(ui, "_text('*messages*')")
    assert "options.debug_adapter_commands (not an option a project may set)" in log
    assert "options.debug_python (not an option a project may set)" in log


def test_unsaved_files_are_asked_about_first(ui: HeadlessUI, fake: FakeAdapter) -> None:
    ui.eval("_f.window.buffer.insert(0, 'new\\n')")
    ask(ui, "this file")
    assert "(s save and debug, d debug without saving, c cancel)" in (ui.prompt or "")
    answer(ui, "c")
    assert ui.message == "Not debugged" and fake.commands() == []
    ask(ui, "this file")
    answer(ui, "s")
    paused_at(ui, 2)
    assert value(ui, "_f.window.buffer.modified") is False


def test_a_file_with_no_adapter_and_a_file_that_is_not_there(
    ui: HeadlessUI, fake: FakeAdapter, project: Path
) -> None:
    ui.eval(
        "ed.options.debug_configurations = {'gone': {'program': 'gone.txt', 'adapter': 'fake'}}"
    )
    ui.call("debug.start", "gone")
    assert ui.message.startswith("There is no file ") and "gone.txt to debug" in ui.message
    (project / "notes.unknown-ending").write_text("x\n")
    ui.open(project / "notes.unknown-ending")
    ui.call("debug.start", "this file")
    assert ui.message == "There is no configuration named 'this file'"


def test_an_adapter_that_listens_on_a_port(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    adapter = FakeAdapter(tmp_path, name="porty", **script(project))
    adapter.install(ui, listens=True)
    start(ui)
    paused_at(ui, 2)
    assert "this file (porty) is paused" in debug_text(ui)
    pid = value(ui, "_dap.session().client.transport.pid")
    ui.keys("<f10>")
    assert adapter.wait_for("next") == [{"threadId": 1}]
    ui.call("debug.stop")
    wait_value(ui, "_dap.session() is None")
    wait(lambda: not alive(pid))


def test_attaching_to_a_program_that_speaks_on_its_own_port(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    # As `python -m debugpy --listen` is: the program has its adapter with it.
    adapter = FakeAdapter(tmp_path, name="own", **script(project))
    ui.eval(
        "_dap.register(_dap.Adapter('own', commands=[['no-such-adapter-anywhere']], "
        "modes=[], attach_connects=True))"
    )
    port = free_port()
    program = subprocess.Popen([*adapter.argv, "--listen", str(port)], stdout=subprocess.PIPE)
    try:
        assert program.stdout is not None and program.stdout.readline().startswith(b"listening")
        ui.eval(
            "ed.options.debug_configurations = {'att': {'request': 'attach', 'adapter': 'own', "
            f"'port': {port}}}}}"
        )
        start(ui, "att")
        paused_at(ui, 2)
        assert adapter.commands()[:2] == ["initialize", "attach"]
        assert adapter.received("attach") == [{"host": "127.0.0.1", "port": port}]
        assert value(ui, "_dap.session().client.transport.pid") is None  # nothing was started
        ui.call("debug.stop")
        wait_value(ui, "_dap.session() is None")
        # The program is not the session's: it is told to go on, and not to end.
        assert adapter.received("disconnect") == [{"restart": False, "terminateDebuggee": False}]
        assert ui.message == "att ended"
    finally:
        program.kill()
        program.wait()
        if program.stdout is not None:
            program.stdout.close()
    # With nothing listening there, it says so and does not wait long.
    start(ui, "att")
    wait_value(ui, "_dap.session() is None")
    assert f"att failed: own stopped: nothing answers at 127.0.0.1:{port}" in ui.message


def test_the_log_of_the_adapter(ui: HeadlessUI, fake: FakeAdapter) -> None:
    fake.set(stderr="the adapter is warming up\n")
    ui.eval("ed.options.debug_log_messages = True")
    start(ui)
    paused_at(ui, 2)
    ui.call("debug.log")
    log = value(ui, "_text('*debug log*')")
    assert "[fake] " in log and "the adapter is warming up" in log
    assert "--> {'seq': 1, 'type': 'request', 'command': 'initialize'" in log
    assert "<-- " in log and "'event': 'stopped'" in log
    ui.eval("ed.options.debug_log_messages = False")


OWN = """
@command
def own_demo() -> None:
    first = 1
    second = first + 1
    log.append(second)
log = []
"""


def test_both_debuggers_one_after_the_other(ui: HeadlessUI, fake: FakeAdapter) -> None:
    start(ui)
    paused_at(ui, 2)
    # The editor's own code now stops at a breakpoint of its own.
    ui.eval(
        f"_s = ed.buffers.get('*scratch*'); _s.replace(0, len(_s), {OWN!r}); "
        "_prog = _f.window.buffer; _f.window.show(_s)"
    )
    ui.call("eval_buffer")
    ui.eval("_f.window.show(_prog); _bp.toggle(ed.debugger, _s, 4)")
    ui.eval("ed.start_task(ed.call('own_demo'))")
    wait_value(ui, "ed.debugger.paused")
    # Both are paused, and the modeline names both.  The editor's own comes first.
    assert "[paused]" in modeline(ui) and "[this file paused]" in modeline(ui)
    assert value(ui, "_marked()") == [("*scratch*", 4)]
    assert debug_text(ui).startswith("Paused: breakpoint\n")
    # The keys act on the editor's own debugger: the adapter is asked nothing.
    ui.keys("<f10>")
    assert value(ui, "ed.debugger.stack[0][1]") == 5
    assert fake.received("next") == []
    ui.keys("M-:")
    ui.type("first + 41")
    ui.keys("<return>")
    assert ui.message == "42" and fake.received("evaluate") == []
    # What needs the adapter's answer waits until the editor's own code runs on.
    for command in ("debug.stop", "debug.restart", "debug.pause", "debug.start"):
        ui.call(command)
        assert ui.message.startswith("The editor's own code is paused: continue or abort it"), (
            command
        )
    assert fake.received("disconnect") == [] and value(ui, "_dap.session().state") == "paused"
    # A breakpoint set now is sent when the editor's own code runs on.
    ui.eval("_bp.toggle(ed.debugger, _prog, 4)")
    assert fake.received("setBreakpoints") == []
    ui.keys("<f5>")
    wait_value(ui, "not ed.debugger.paused and log == [2]")
    assert fake.wait_for("setBreakpoints")[0]["breakpoints"] == [{"line": 4}]
    # The program is what is paused now, and it is shown again.
    assert "[paused]" not in modeline(ui) and "[this file paused]" in modeline(ui)
    assert value(ui, "_marked()") == [("prog.txt", 2)]
    assert debug_text(ui).startswith("this file (fake) is paused: breakpoint\n")
    ui.keys("<f10>")
    assert fake.wait_for("next") == [{"threadId": 1}]
    ui.call("debug.abort")
    assert "debug.stop ends a program" in ui.message


def test_the_engine_ends_the_session_when_it_stops(project: Path, tmp_path: Path) -> None:
    adapter = FakeAdapter(tmp_path, **script(project))
    with running_engine(env={"RIG_DATA_DIR": str(tmp_path / "data")}) as path:
        with HeadlessUI(path, rows=30, cols=100, attach=WORKBENCH) as ui:
            ui.eval(SETUP)
            adapter.install(ui)
            ui.call("project.add", str(project))
            ui.open(project / "prog.txt")
            start(ui)
            paused_at(ui, 2)
            pid = value(ui, "_dap.session().client.transport.pid")
            assert alive(pid)
    wait(lambda: not alive(pid), what="the adapter to be gone")


# -- a real adapter -------------------------------------------------------------------------

REAL = """\
def area(width, height):
    result = width * height
    return result


shape = {"width": 3, "height": 4}
print("area is", area(shape["width"], shape["height"]), flush=True)
name = input()
print("hello " + name, flush=True)
"""


@pytest.mark.skipif(importlib.util.find_spec("debugpy") is None, reason="debugpy is not installed")
def test_a_real_debugpy_runs_a_small_program(ui: HeadlessUI, project: Path) -> None:
    (project / "shapes.py").write_text(REAL)
    ui.open(project / "shapes.py")
    ui.eval(f"ed.options.debug_python = {sys.executable!r}")
    ui.eval("_goto(_f.window, 'result = width')")
    ui.keys("<f9>")
    start(ui)
    wait_value(ui, "_state() == ('paused', 2)", timeout=60)
    text = debug_text(ui)
    assert "this file (debugpy) is paused: breakpoint" in text
    assert "> area  shapes.py:2\n" in text and "<module>  shapes.py:7" in text
    assert "    height = 4\n" in text and "    width = 3\n" in text
    ui.keys("M-:")
    ui.type("width + height")
    ui.keys("<return>")
    wait(lambda: ui.message == "7")
    ui.keys("<f10>")
    wait_value(ui, "_state() == ('paused', 3)", timeout=30)
    assert "    result = 12\n" in debug_text(ui)
    ui.keys("C-c", "u")
    wait_value(ui, "_state() == ('paused', 7)", timeout=30)
    follow(ui, "shape = ")
    wait_value(
        ui, "\"'width': 3\" in _text('*debug*') and '▾ shape' in _text('*debug*')", timeout=30
    )
    ui.keys("<f5>")
    wait_value(ui, "'area is 12' in (_text('*debug output*') or '')", timeout=30)
    ui.call("debug.input", "Ada")
    wait_value(ui, "_dap.session() is None", timeout=30)
    assert "hello Ada\n" in value(ui, "_text('*debug output*')")
    assert ui.message == "this file ended: the program exited with status 0"
