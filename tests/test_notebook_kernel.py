"""Running the cells of a notebook (ALG-44, doc/NOTEBOOKS.md section 8).

Most tests use a fake helper that replays what the real one wrote with a
real kernel (tests/data/notebooks).  One uses a real `ipykernel`, and is
skipped where there is none: RIG_TEST_KERNEL_PYTHON names a Python that has
it, when the Python of the tests does not.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.notebook import kernelspec
from rig.notebook import outputs as nboutputs
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

DATA = Path(__file__).parent / "data" / "notebooks"
FAKE = DATA / "fake_helper.py"
MESSAGES = json.loads((DATA / "kernel_messages.json").read_text(encoding="utf-8"))
HELPER = Path(kernelspec.__file__).with_name("helper.py")
WORKBENCH = {"capabilities": ["panels", "workbench", "preview"]}
REAL = os.environ.get("RIG_TEST_KERNEL_PYTHON") or (
    sys.executable if importlib.util.find_spec("ipykernel") else ""
)

RUN = "print('hello')\n1 + 1"
STREAM = next(code for code in MESSAGES["runs"] if code.startswith("import sys, time"))
ERROR = "1 / 0"
SLEEP = "import time\ntime.sleep(30)"
INPUT = "name = input('Name: ')\nprint('Hi', name)"
DISPLAY = next(code for code in MESSAGES["runs"] if code.startswith("from IPython.display"))
DIES = "import os\nos._exit(1)"


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))


# The notebook of the engine, whatever has the focus: a prompt may.
NB = "next(filter(None, map(__import__('rig.notebook.notebook').notebook.notebook.of, ed.buffers)))"


def until(ui: HeadlessUI, expr: str, timeout: float = 30.0) -> None:
    """Wait for EXPR to be true in the engine."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if value(ui, f"bool({expr})"):
            ui.idle()
            return
        time.sleep(0.03)
    raise AssertionError(
        f"never true: {expr}; the message is {ui.message!r}; the kernel: {state_of(ui)}"
    )


def state_of(ui: HeadlessUI) -> str:
    """What the engine has of the notebook's kernel, for a test that failed."""
    try:
        return ui.client.eval(
            "(lambda r: None if r is None or r.kernel is None else "
            "(r.kernel.state, r.kernel.ready, r.kernel.running, r.current and r.current.id, "
            f"len(r.waiting), r.kernel.log[-300:]))({NB}.runner)"
        )
    except Exception as error:
        return f"not known: {error}"


SETTLED = f"(lambda r: r.current is None and not r.waiting and r.kernel.ready)({NB}.runner)"


def code(source: str, ident: str) -> dict[str, Any]:
    return {
        "cell_type": "code", "execution_count": None, "id": ident, "metadata": {},
        "outputs": [], "source": source,
    }  # fmt: skip


def write(file: Path, sources: list[str], metadata: dict[str, Any] | None = None) -> None:
    whole = {
        "cells": [code(source, f"c{n}") for n, source in enumerate(sources)],
        "metadata": metadata or {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    file.write_bytes((json.dumps(whole, indent=1, sort_keys=True) + "\n").encode())


def spec_dir(tmp_path: Path, argv: list[str], name: str = "testkernel") -> Path:
    directory = tmp_path / "jupyter" / "kernels" / name
    directory.mkdir(parents=True)
    spec = {"argv": argv, "display_name": "Test kernel", "language": "python"}
    (directory / "kernel.json").write_text(json.dumps(spec), encoding="utf-8")
    return directory


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    """The environment of an engine that finds one kernel, the test's."""
    spec_dir(tmp_path, [sys.executable, "-c", "pass"])
    return {
        "JUPYTER_PATH": str(tmp_path / "jupyter"),
        "JUPYTER_DATA_DIR": str(tmp_path / "none"),
        "VIRTUAL_ENV": "",
        "CONDA_PREFIX": "",
    }


@pytest.fixture
def ui(env: dict[str, str]) -> Iterator[HeadlessUI]:
    with (
        running_engine(env=env) as path,
        HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as session,
    ):
        fake(session)
        yield session


def fake(ui: HeadlessUI) -> None:
    """Have the engine start the fake helper, with the Python of the tests."""
    ui.eval(
        f"import rig.notebook.kernel as _k; _k.HELPER = __import__('pathlib').Path({str(FAKE)!r})"
    )
    ui.eval(f"ed.options.notebook_python = {sys.executable!r}")


def opened(ui: HeadlessUI, tmp_path: Path, sources: list[str], **metadata: Any) -> Path:
    file = tmp_path / "work" / "n.ipynb"
    file.parent.mkdir(exist_ok=True)
    write(file, sources, metadata)
    ui.open(file)
    ui.idle()
    return file


def start(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.call("notebook.select_kernel", str(tmp_path / "jupyter" / "kernels" / "testkernel"))
    until(ui, f"{NB}.runner.kernel.ready")


def at(ui: HeadlessUI, text: str) -> None:
    line = value(ui, "ed.buffer.text").split("\n").index(text) + 1
    ui.eval(f"_p = ed.buffer.position({line}, 0); ed.view.selections.set([(_p, _p)])")


def below(ui: HeadlessUI, text: str) -> list[str]:
    """The rows of text that are drawn below the cell that ends with the line TEXT."""
    line = value(ui, "ed.buffer.text").split("\n").index(text) + 1
    blocks = (ui.view.line(line) or [{}, []])[0].get("below", [])
    return [
        "".join(part for part, _ in row)
        for block in blocks
        if block["t"] == "text"
        for row in block["rows"]
    ]


def marker_of(ui: HeadlessUI, number: int) -> str:
    """What the window shows of the marker line of cell NUMBER, from 0."""
    lines = value(ui, "ed.buffer.text").split("\n")
    markers = [n for n, line in enumerate(lines) if line.startswith("# %% [")]
    return ui.lines_of(ui.view)[markers[number]]


def status(ui: HeadlessUI) -> list[str]:
    return [item["text"] for item in ui.model.status[1]]


def saved(ui: HeadlessUI, file: Path) -> dict[str, Any]:
    ui.call("files.save")
    return json.loads(file.read_bytes())


# -- the outputs of a run, from the messages of a kernel ------------------------------------------


def outputs_of(source: str) -> nboutputs.Collector:
    collector = nboutputs.Collector()
    for part in MESSAGES["runs"][source]:
        for event in part:
            if event["ev"] == "output":
                collector.add(event["type"], event["content"])
    return collector


def test_a_run_is_collected_in_the_form_that_jupyter_writes() -> None:
    collector = outputs_of(RUN)
    collector.finish()
    assert collector.outputs == [
        {"name": "stdout", "output_type": "stream", "text": ["hello\n"]},
        {
            "data": {"text/plain": ["2"]},
            "execution_count": 1,
            "metadata": {},
            "output_type": "execute_result",
        },
    ]
    # The keys are in order, as Jupyter writes them.
    assert all(list(output) == sorted(output) for output in collector.outputs)


def test_messages_of_one_stream_are_one_output_and_the_other_stream_is_another() -> None:
    collector = outputs_of(STREAM)
    assert [(o["name"], o["text"]) for o in collector.outputs] == [
        ("stdout", "0\n1\n2\n"),
        ("stderr", "warn\n"),
    ]
    collector.finish()
    assert collector.outputs[0]["text"] == ["0\n", "1\n", "2\n"]


def test_an_error_keeps_its_name_its_value_and_its_traceback() -> None:
    collector = outputs_of(ERROR)
    (error,) = collector.outputs
    assert (error["output_type"], error["ename"], error["evalue"]) == (
        "error",
        "ZeroDivisionError",
        "division by zero",
    )
    assert any("ZeroDivisionError" in line for line in error["traceback"])


def test_a_clear_that_waits_takes_the_outputs_away_when_the_next_one_comes() -> None:
    collector = nboutputs.Collector()
    collector.add("display_data", {"data": {"text/plain": "one"}, "metadata": {}})
    collector.add("clear_output", {"wait": True})
    assert len(collector.outputs) == 1  # still there: nothing has taken its place
    collector.add("stream", {"name": "stdout", "text": "after\n"})
    assert [o["output_type"] for o in collector.outputs] == ["stream"]
    collector.add("clear_output", {"wait": False})
    assert collector.outputs == []
    # The recording of a real kernel does the same.
    assert [o["text"] for o in outputs_of(DISPLAY).outputs] == ["after\n"]


def test_only_text_is_split_into_lines_as_jupyter_splits_it() -> None:
    collector = nboutputs.Collector()
    data = {
        "text/html": "<b>a</b>\n<i>b</i>",
        "image/png": "iVBORw0KGgo=\n",
        "application/json": {"b": 1, "a": "x\ny"},
        "image/svg+xml": "<svg>\n</svg>",
    }
    collector.add("display_data", {"data": data, "metadata": {}, "transient": {"display_id": "d"}})
    collector.finish()
    (output,) = collector.outputs
    assert output == {
        "data": {
            "application/json": {"a": "x\ny", "b": 1},
            "image/png": "iVBORw0KGgo=\n",
            "image/svg+xml": ["<svg>\n", "</svg>"],
            "text/html": ["<b>a</b>\n", "<i>b</i>"],
        },
        "metadata": {},
        "output_type": "display_data",
    }


def test_the_oldest_text_of_a_stream_is_dropped_over_the_limit() -> None:
    collector = nboutputs.Collector(limit=100)
    for number in range(100):
        collector.add("stream", {"name": "stdout", "text": f"line {number}\n"})
    text = collector.outputs[0]["text"]
    assert text.startswith(nboutputs.DROPPED + "line ")
    assert text.endswith("line 99\n") and "line 0\n" not in text
    assert len(text) <= len(nboutputs.DROPPED) + 125
    everything = nboutputs.Collector()
    for number in range(100):
        everything.add("stream", {"name": "stdout", "text": f"line {number}\n"})
    assert everything.outputs[0]["text"].startswith("line 0\n")


# -- the kernels that are installed ---------------------------------------------------------------


def test_kernels_are_found_where_jupyter_keeps_them(tmp_path: Path) -> None:
    project = tmp_path / "project"
    venv = project / ".venv"
    python = kernelspec.python_of(venv)
    python.parent.mkdir(parents=True)
    python.write_text("")
    own = venv / "share" / "jupyter" / "kernels" / "python3"
    own.mkdir(parents=True)
    (own / "kernel.json").write_text(
        json.dumps(
            {
                "argv": ["python", "-m", "ipykernel_launcher", "-f", "{connection_file}"],
                "display_name": "Python 3 (ipykernel)",
                "language": "python",
                "metadata": {"debugger": True},
            }
        )
    )
    other = tmp_path / "path" / "kernels" / "ir"
    other.mkdir(parents=True)
    (other / "kernel.json").write_text(
        json.dumps({"argv": ["R", "--slave"], "display_name": "R", "interrupt_mode": "message"})
    )
    broken = tmp_path / "path" / "kernels" / "broken"
    broken.mkdir()
    (broken / "kernel.json").write_text("{not json")
    environ = {"JUPYTER_PATH": str(tmp_path / "path"), "JUPYTER_DATA_DIR": str(tmp_path / "no")}
    found = kernelspec.find([project], environ=environ, home=tmp_path)
    ours = [spec for spec in found if tmp_path in spec.directory.parents]
    assert [spec.name for spec in ours] == ["python3", "ir"]
    first, second = ours
    # `python` in an environment's own specification is that environment's Python.
    assert first.argv[0] == str(python) and first.python == str(python)
    assert first.prefix == venv and first.label() == f"Python 3 (ipykernel) ({venv})"
    assert second.argv == ("R", "--slave") and second.python is None
    assert second.interrupt_mode == "message" and second.language == ""
    assert first.for_helper()["argv"][1:] == ["-m", "ipykernel_launcher", "-f", "{connection_file}"]
    # The kernel that a notebook names is offered first.
    assert [spec.name for spec in kernelspec.choose(ours, "ir")] == ["ir", "python3"]
    assert [spec.name for spec in kernelspec.choose(ours, "")] == ["python3", "ir"]


def test_the_python_that_runs_the_editor_is_one_of_the_environments(tmp_path: Path) -> None:
    # An editor that was started from an environment, with nothing in its
    # variables to say so, finds the kernels that are installed there.
    own = tmp_path / "env"
    spec = own / "share" / "jupyter" / "kernels" / "python3"
    spec.mkdir(parents=True)
    (spec / "kernel.json").write_text(json.dumps({"argv": ["python"], "display_name": "Own"}))
    python = kernelspec.python_of(own)
    python.parent.mkdir(parents=True)
    python.write_text("")
    environ = {"JUPYTER_DATA_DIR": str(tmp_path / "no")}
    found = kernelspec.find([], environ=environ, home=tmp_path, own=own)
    ours = [spec for spec in found if tmp_path in spec.directory.parents]
    assert [(spec.display_name, spec.prefix, spec.argv[0]) for spec in ours] == [
        ("Own", own, str(python))
    ]
    assert (Path(sys.prefix) / "share" / "jupyter" / "kernels", Path(sys.prefix)) in (
        kernelspec.places([], environ=environ, home=tmp_path)
    )


class _Wire:
    """What a helper would send, kept."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.log = ""

    def send(self, event: str, **fields: Any) -> None:
        self.sent.append({"ev": event, **fields})


def test_the_helper_forgets_a_run_when_it_has_ended() -> None:
    from rig.notebook import helper as helper_module

    wire: Any = _Wire()
    helper = helper_module.Helper({}, wire)
    helper.runs = {"message-1": "r1", "message-2": "r2"}
    helper.pending = {"r1": {"reply": True, "idle": True, "status": "ok", "count": 3}, "r2": {}}
    helper._maybe_done("r1")  # pyright: ignore[reportPrivateUsage]
    assert wire.sent == [{"ev": "done", "id": "r1", "status": "ok", "count": 3}]
    # A notebook that is open for days runs thousands of cells.
    assert helper.runs == {"message-2": "r2"} and helper.pending == {"r2": {}}


def test_the_helper_is_a_program_that_an_older_python_can_run() -> None:
    source = HELPER.read_text(encoding="utf-8")
    ast.parse(source, feature_version=(3, 9))
    # It runs where the editor is not installed.
    imported = {
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }
    assert not any(str(name).split(".")[0] == "rig" for name in imported)


# -- a run, with the fake helper -----------------------------------------------------------------


def test_a_cell_is_run_and_its_outputs_are_drawn_and_saved(ui: HeadlessUI, tmp_path: Path) -> None:
    file = opened(ui, tmp_path, [RUN, "pass"])
    start(ui, tmp_path)
    assert "Test kernel: idle" in status(ui)
    # The kernel is not also listed with the tasks that run.
    assert not any("⟳" in item["text"] for item in ui.model.status[0])
    at(ui, "1 + 1")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "1 + 1") == ["hello", "2"]
    assert marker_of(ui, 0).endswith("[1]") and "[" not in marker_of(ui, 1).split("]", 1)[1]
    assert value(ui, "ed.buffer.modified") is True
    whole = saved(ui, file)
    assert whole["cells"][0]["execution_count"] == 1
    assert whole["cells"][0]["outputs"] == [
        {"name": "stdout", "output_type": "stream", "text": ["hello\n"]},
        {
            "data": {"text/plain": ["2"]},
            "execution_count": 1,
            "metadata": {},
            "output_type": "execute_result",
        },
    ]
    assert whole["cells"][1] == code("pass", "c1")
    # The kernel and its language are written as Jupyter writes them.
    assert whole["metadata"]["kernelspec"] == {
        "display_name": "Test kernel",
        "language": "python",
        "name": "testkernel",
    }
    assert whole["metadata"]["language_info"]["name"] == "python"
    assert whole["metadata"]["language_info"]["file_extension"] == ".py"


def test_the_first_run_asks_which_kernel_and_the_choice_is_kept(
    env: dict[str, str], tmp_path: Path
) -> None:
    file = tmp_path / "work" / "n.ipynb"
    file.parent.mkdir()
    write(file, [RUN], {"kernelspec": {"name": "testkernel", "display_name": "x", "language": "y"}})
    spec_dir(tmp_path, ["other"], name="another")
    label = f"Test kernel ({tmp_path / 'jupyter'})"
    with running_engine(env=env) as path:
        with HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as ui:
            fake(ui)
            ui.open(file)
            ui.keys("C-<return>")
            ui.idle()
            assert ui.prompt is not None and "Kernel" in ui.prompt
            # The kernel that the notebook names is the first that is offered.
            assert ui.candidates()[0] == label and len(ui.candidates()) >= 2
            ui.type("Test kernel")
            ui.keys("<return>")
            until(ui, SETTLED)
            assert below(ui, "1 + 1") == ["hello", "2"]
            # The kernel is started where the notebook is.
            assert value(ui, f"str({NB}.runner.kernel.directory)") == str(file.parent)
            ui.call("buffers.kill")
            # The file is opened again: the run asks nothing.
            ui.open(file)
            ui.keys("C-c", "C-c")
            ui.idle()
            assert ui.prompt is None
            until(ui, SETTLED)
            assert value(ui, f"{NB}.runner.kernel.name") == "Test kernel"


def test_outputs_are_drawn_as_they_arrive_and_the_last_run_stays_until_then(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, [SLEEP, "pass"])
    start(ui, tmp_path)
    ui.eval(
        f"_r = {NB}.records[next(iter({NB}.records))]; "
        "_r.raw['outputs'] = [{'name': 'stdout', 'output_type': 'stream', 'text': 'before\\n'}]; "
        f"_r.raw['execution_count'] = 7; {NB}.changed(_r)"
    )
    ui.idle()
    assert below(ui, "time.sleep(30)") == ["before"] and marker_of(ui, 0).endswith("[7]")
    at(ui, "time.sleep(30)")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.kernel.state == 'busy'")
    # It runs: the marker says so, and what the last run showed is still there.
    assert marker_of(ui, 0).endswith("[*]") and below(ui, "time.sleep(30)") == ["before"]
    assert "Test kernel: busy" in status(ui)
    ui.keys("C-c", "C-k")
    until(ui, SETTLED)
    rows = below(ui, "time.sleep(30)")
    assert "before" not in rows and any("KeyboardInterrupt" in row for row in rows)
    assert marker_of(ui, 0).endswith("[4]") and "Test kernel: idle" in status(ui)


def test_cells_wait_in_order_and_an_error_stops_those_that_wait(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = opened(ui, tmp_path, [RUN, STREAM, "", ERROR, DISPLAY])
    start(ui, tmp_path)
    ui.keys("C-c", "C-r")
    until(ui, SETTLED)
    cells = saved(ui, file)["cells"]
    assert [cell["execution_count"] for cell in cells] == [1, 2, None, 3, None]
    assert [len(cell["outputs"]) for cell in cells] == [2, 2, 0, 1, 0]
    assert cells[1]["outputs"][0]["text"] == ["0\n", "1\n", "2\n"]
    assert cells[1]["outputs"][1] == {"name": "stderr", "output_type": "stream", "text": ["warn\n"]}
    assert cells[3]["outputs"][0]["ename"] == "ZeroDivisionError"
    # The cell after the error did not run, and no cell is left marked as waiting.
    assert not any("[*]" in marker_of(ui, number) for number in range(5))
    # The cells above the last one are run by their own command.
    at(ui, DISPLAY.split("\n")[-1])
    ui.keys("C-c", "C-u")
    until(ui, SETTLED)
    assert [cell["execution_count"] for cell in saved(ui, file)["cells"]][:2] == [1, 2]


def test_run_and_advance_goes_to_the_next_cell_and_adds_one_after_the_last(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, [RUN, ERROR])
    start(ui, tmp_path)
    at(ui, "1 + 1")
    ui.keys("S-<return>")
    until(ui, SETTLED)
    assert value(ui, "ed.buffer.line_text(ed.buffer.line_of(ed.view.cursor.pos))") == ERROR
    assert below(ui, "1 + 1") == ["hello", "2"]
    ui.keys("S-<return>")
    until(ui, SETTLED)
    lines = value(ui, "ed.buffer.text").split("\n")
    assert len([line for line in lines if line.startswith("# %% [code]")]) == 3
    assert value(ui, "ed.buffer.line_of(ed.view.cursor.pos)") == len(lines)


def test_a_cell_that_was_typed_gets_a_handle_of_its_own_and_runs(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = opened(ui, tmp_path, ["pass"])
    start(ui, tmp_path)
    ui.eval("ed.buffer.insert(len(ed.buffer), '\\n# %% [code]\\n' + " + repr(RUN) + ")")
    at(ui, "1 + 1")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "1 + 1") == ["hello", "2"]
    cells = saved(ui, file)["cells"]
    assert cells[1]["source"] == ["print('hello')\n", "1 + 1"] and len(cells[1]["outputs"]) == 2
    assert cells[1]["id"] and cells[1]["id"] != cells[0]["id"]


def test_text_above_the_first_marker_is_run_with_the_rest(ui: HeadlessUI, tmp_path: Path) -> None:
    file = opened(ui, tmp_path, [ERROR])
    start(ui, tmp_path)
    ui.eval("ed.buffer.insert(0, " + repr(RUN + "\n") + ")")
    at(ui, ERROR)  # the cursor is not in the text that has no marker
    ui.keys("C-c", "C-r")
    until(ui, SETTLED)
    assert value(ui, "ed.buffer.line_text(1)").startswith("# %% [code] ")
    cells = saved(ui, file)["cells"]
    assert [cell["source"] for cell in cells] == [["print('hello')\n", "1 + 1"], ERROR]
    assert [len(cell["outputs"]) for cell in cells] == [2, 1]


def test_no_cell_is_run_and_no_kernel_is_chosen_in_a_notebook_that_is_read_only(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = opened(ui, tmp_path, [RUN])
    before = file.read_bytes()
    ui.eval("ed.buffer.read_only = True")
    ui.call("notebook.select_kernel", str(tmp_path / "jupyter" / "kernels" / "testkernel"))
    assert "read-only" in ui.message and value(ui, f"{NB}.runner is None")
    ui.eval("ed.buffer.read_only = False")
    start(ui, tmp_path)
    ui.call("files.save")
    kept = file.read_bytes()
    ui.eval("ed.buffer.read_only = True")
    for keys in (("C-c", "C-c"), ("S-<return>",), ("C-c", "C-r"), ("C-c", "C-u")):
        ui.keys(*keys)
        ui.idle()
        assert "read-only" in ui.message, keys
    assert value(ui, f"{NB}.runner.current is None and not {NB}.runner.waiting")
    assert below(ui, "1 + 1") == [] and value(ui, "ed.buffer.modified") is False
    assert file.read_bytes() == kept != before


def test_a_request_for_input_opens_a_prompt(ui: HeadlessUI, tmp_path: Path) -> None:
    opened(ui, tmp_path, [INPUT])
    start(ui, tmp_path)
    at(ui, "print('Hi', name)")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.asking is not None")
    ui.idle()
    assert ui.prompt is not None and ui.prompt.startswith("Name: ")
    ui.type("Ada")
    ui.keys("<return>")
    until(ui, SETTLED)
    assert below(ui, "print('Hi', name)") == ["Hi Ada"]
    ui.call("notebook.answer_input")
    assert "No kernel is waiting for input" in ui.message


def test_a_prompt_that_is_closed_can_be_opened_again(ui: HeadlessUI, tmp_path: Path) -> None:
    opened(ui, tmp_path, [INPUT])
    start(ui, tmp_path)
    at(ui, "print('Hi', name)")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.asking is not None")
    ui.idle()
    ui.keys("C-g")
    ui.idle()
    assert ui.prompt is None and value(ui, f"{NB}.runner.asking is not None")
    ui.eval("ed.start_task(ed.dispatcher.call(ed.frame, 'notebook.answer_input', []))")
    ui.idle()
    assert ui.prompt is not None and ui.prompt.startswith("Name: ")
    ui.type("Ada")
    ui.keys("<return>")
    until(ui, SETTLED)
    assert below(ui, "print('Hi', name)") == ["Hi Ada"]


SCRIPTED = """
import json, sys
def send(**event):
    sys.stdout.write(json.dumps(event) + "\\n")
    sys.stdout.flush()
answers = json.load(open(sys.argv[0] + ".json"))
send(ev="ready", info={"name": "python"}, pid=None)
send(ev="status", state="idle")
run = None
for line in sys.stdin:
    request = json.loads(line)
    if request["op"] == "shutdown":
        break
    if request["op"] == "execute":
        run = request["id"]
    for event in answers.pop(0):
        send(**{**event, "id": run} if event["ev"] in ("output", "done") else event)
"""


def scripted(ui: HeadlessUI, tmp_path: Path, answers: list[list[dict[str, Any]]]) -> None:
    """Have the engine start a helper that answers each operation with the
    next list of ANSWERS, for messages that the recording does not have."""
    script = tmp_path / "scripted.py"
    script.write_text(SCRIPTED)
    Path(str(script) + ".json").write_text(json.dumps(answers))
    ui.eval(
        f"import rig.notebook.kernel as _k; _k.HELPER = __import__('pathlib').Path({str(script)!r})"
    )


def output(kind: str, **content: Any) -> dict[str, Any]:
    return {"ev": "output", "type": kind, "content": content}


DONE = {"ev": "done", "status": "ok", "count": 1}


def test_a_display_is_changed_by_a_later_run_of_another_cell(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = opened(ui, tmp_path, ["show()", "change()"])
    shown = output(
        "display_data", data={"text/plain": "first"}, metadata={}, transient={"display_id": "d1"}
    )
    changed = output(
        "update_display_data",
        data={"text/plain": "second"},
        metadata={},
        transient={"display_id": "d1"},
    )
    scripted(ui, tmp_path, [[shown, DONE], [changed, DONE]])
    start(ui, tmp_path)
    at(ui, "show()")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "show()") == ["first"]
    at(ui, "change()")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "show()") == ["second"] and below(ui, "change()") == []
    cells = saved(ui, file)["cells"]
    assert cells[0]["outputs"] == [
        {"data": {"text/plain": ["second"]}, "metadata": {}, "output_type": "display_data"}
    ]
    assert cells[1]["outputs"] == []


def test_a_request_for_a_password_is_asked_for_masked(ui: HeadlessUI, tmp_path: Path) -> None:
    opened(ui, tmp_path, ["secret()"])
    asks = {"ev": "input_request", "prompt": "Password: ", "password": True}
    said = output("stream", name="stdout", text="thanks\n")
    scripted(ui, tmp_path, [[asks], [said, DONE]])
    start(ui, tmp_path)
    at(ui, "secret()")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.asking is not None")
    ui.idle()
    assert ui.prompt is not None and ui.prompt.startswith("Password: ")
    assert value(ui, "[m.masked for m in ed.frame.prompts]") == [True]
    ui.type("hunter2")
    ui.keys("<return>")
    until(ui, SETTLED)
    assert below(ui, "secret()") == ["thanks"]
    assert "hunter2" not in value(ui, "ed.buffers.get('*messages*').text")


READY = [
    {"ev": "status", "state": "starting"},
    {"ev": "ready", "info": {"name": "python"}, "pid": None},
    {"ev": "status", "state": "idle"},
]


def test_a_display_of_the_kernel_before_is_not_changed_after_a_restart(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, ["show()", "change()"])
    shown = output(
        "display_data", data={"text/plain": "first"}, metadata={}, transient={"display_id": "d1"}
    )
    # The kernel that was started again uses the name that the old one used.
    changed = output(
        "update_display_data",
        data={"text/plain": "second"},
        metadata={},
        transient={"display_id": "d1"},
    )
    scripted(ui, tmp_path, [[shown, DONE], READY, [changed, DONE]])
    start(ui, tmp_path)
    at(ui, "show()")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "show()") == ["first"]
    ui.keys("C-c", "C-z")
    until(ui, SETTLED)
    at(ui, "change()")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "show()") == ["first"]


def step(ui: HeadlessUI) -> None:
    """Have the scripted helper send its next answers.  It sends them for
    any operation, and an answer to a request for input is one."""
    ui.eval(f"{NB}.runner.answer('')")


def said(text: str) -> dict[str, Any]:
    return output("stream", name="stdout", text=text)


def printed(*lines: str) -> list[dict[str, Any]]:
    return [{"name": "stdout", "output_type": "stream", "text": list(lines)}]


SHOWN = f"(lambda run: run is not None and run.shown)({NB}.runner.current)"


def test_a_cell_that_was_made_code_shows_what_its_run_gave(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "work" / "n.ipynb"
    file.parent.mkdir(exist_ok=True)
    markdown = {
        "attachments": {"a.png": {"image/png": "AAAA"}},
        "cell_type": "markdown", "id": "m0", "metadata": {}, "source": "show()",
    }  # fmt: skip
    whole = {
        "cells": [markdown, code("pass", "c1")],
        "metadata": {},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    file.write_bytes((json.dumps(whole, indent=1, sort_keys=True) + "\n").encode())
    ui.open(file)
    ui.idle()
    scripted(ui, tmp_path, [[said("ran\n"), DONE]])
    start(ui, tmp_path)
    at(ui, "show()")
    ui.call("notebook.set_kind", "code")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "show()") == ["ran"] and marker_of(ui, 0).endswith("[1]")
    cell = saved(ui, file)["cells"][0]
    assert cell == {
        "cell_type": "code", "execution_count": 1, "id": "m0", "metadata": {},
        "outputs": printed("ran\n"), "source": "show()",
    }  # fmt: skip
    assert list(cell) == sorted(cell)
    # The change of kind is undone: the file has the Markdown cell that it had.
    ui.call("undo")
    ui.idle()
    assert below(ui, "show()") == []
    assert saved(ui, file)["cells"][0] == markdown
    # It is made code again: what the run gave is there again.
    ui.call("redo")
    ui.idle()
    assert below(ui, "show()") == ["ran"]
    ui.call("notebook.clear_output")
    ui.idle()
    assert below(ui, "show()") == [] and saved(ui, file)["cells"][0]["outputs"] == []


def test_a_run_goes_on_in_the_cells_of_a_file_that_is_read_again(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = opened(ui, tmp_path, ["first()", "second()"])
    answers = [[said("one\n")], [said("two\n"), DONE], [said("next\n"), {**DONE, "count": 2}]]
    scripted(ui, tmp_path, answers)
    start(ui, tmp_path)
    ui.keys("C-c", "C-r")
    until(ui, SHOWN)
    assert below(ui, "first()") == ["one"]
    ui.call("files.revert")
    ui.idle()
    # The records are new ones, of the file.  The run is theirs from now on,
    # and so is the cell that waits.
    assert below(ui, "first()") == ["one"]
    assert marker_of(ui, 0).endswith("[*]") and marker_of(ui, 1).endswith("[*]")
    step(ui)
    until(ui, SETTLED)
    assert below(ui, "first()") == ["one", "two"] and below(ui, "second()") == ["next"]
    assert marker_of(ui, 0).endswith("[1]") and marker_of(ui, 1).endswith("[2]")
    cells = saved(ui, file)["cells"]
    assert [cell["execution_count"] for cell in cells] == [1, 2]
    assert cells[0]["outputs"] == printed("one\n", "two\n")
    assert cells[1]["outputs"] == printed("next\n")


def test_outputs_that_are_cleared_while_their_cell_runs_do_not_come_back(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = opened(ui, tmp_path, ["show()"])
    scripted(ui, tmp_path, [[said("one\n")], [said("two\n"), DONE]])
    start(ui, tmp_path)
    at(ui, "show()")
    ui.keys("C-c", "C-c")
    until(ui, SHOWN)
    assert below(ui, "show()") == ["one"]
    ui.call("notebook.clear_output")
    ui.idle()
    assert below(ui, "show()") == []
    step(ui)
    until(ui, SETTLED)
    # What the run printed after the clearing is shown, and nothing from before it.
    assert below(ui, "show()") == ["two"]
    assert saved(ui, file)["cells"][0]["outputs"] == printed("two\n")


def test_each_notebook_that_asks_for_input_gets_its_own_prompt(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, [INPUT])
    start(ui, tmp_path)
    other = tmp_path / "work" / "other.ipynb"
    write(other, ["ask()"])
    at(ui, "print('Hi', name)")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.asking is not None")
    ui.idle()
    assert ui.prompt is not None and ui.prompt.startswith("Name: ")
    # While that prompt is open, a second notebook's kernel asks too.
    asks = {"ev": "input_request", "prompt": "Second: ", "password": False}
    said = output("stream", name="stdout", text="second answered\n")
    scripted(ui, tmp_path, [[asks], [said, DONE]])
    directory = str(tmp_path / "jupyter" / "kernels" / "testkernel")
    ui.eval(
        "from rig.notebook import kernel as _nk, kernelspec as _nks, notebook as _nn; "
        f"_ob = ed.buffers.visit({str(other)!r}); _on = _nn.of(_ob); _on.runner = _nk.Runner(_on); "
        f"_on.runner.start(_nks.load(__import__('pathlib').Path({directory!r}))); "
        "_on.runner.run([_on.record(0)])"
    )
    until(ui, "_on.runner.asking is not None")
    ui.idle()
    assert value(ui, "[m.label for m in ed.frame.prompts]") == ["Name: ", "Second: "]
    ui.type("two")
    ui.keys("<return>")
    until(ui, "_on.runner.current is None")
    assert value(ui, "_on.record(0).outputs[0]['text']") == ["second answered\n"]
    # The first notebook still waits, with its own prompt, and gets its own answer.
    assert value(ui, f"{NB}.runner.asking is not None")
    assert ui.prompt is not None and ui.prompt.startswith("Name: ")
    ui.type("Ada")
    ui.keys("<return>")
    until(ui, f"{NB}.runner.current is None")
    assert value(ui, f"{NB}.record(0).outputs[0]['text']") == ["Hi Ada\n"]


def test_a_restart_ends_the_run_and_the_kernel_answers_again(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, [SLEEP, "'name' in dir()"])
    start(ui, tmp_path)
    at(ui, "time.sleep(30)")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.kernel.state == 'busy'")
    ui.keys("C-c", "C-z")
    until(ui, SETTLED)
    assert "[*]" not in marker_of(ui, 0) and "Test kernel: idle" in status(ui)
    at(ui, "'name' in dir()")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "'name' in dir()") == ["False"]


def test_a_kernel_that_dies_is_said_to_and_a_run_starts_it_again(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, [DIES, RUN])
    start(ui, tmp_path)
    ui.keys("C-c", "C-r")
    until(ui, f"{NB}.runner.kernel.state == 'dead'")
    ui.idle()
    assert "The kernel Test kernel stopped" in ui.message
    assert "Test kernel: dead" in status(ui)
    # Neither the cell that ran nor the one that waited is left marked.
    assert not any("[*]" in marker_of(ui, number) for number in range(2))
    at(ui, "1 + 1")
    ui.keys("C-c", "C-c")
    until(ui, SETTLED)
    assert below(ui, "1 + 1") == ["hello", "2"]


def test_a_python_without_the_client_is_passed_over_and_none_is_an_error(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, [RUN])
    stub = tmp_path / "stub.py"
    stub.write_text("import sys\nsys.exit(3)\n")
    ui.eval(
        f"import rig.notebook.kernel as _k; _k.HELPER = __import__('pathlib').Path({str(stub)!r})"
    )
    # Two Pythons to try: the option's, and the one that the kernel names.
    link = tmp_path / "python"
    link.symlink_to(Path(sys.executable).resolve())
    ui.eval(f"ed.options.notebook_python = {str(link)!r}")
    ui.call("notebook.select_kernel", str(tmp_path / "jupyter" / "kernels" / "testkernel"))
    until(ui, f"{NB}.runner.kernel.state == 'dead'")
    ui.idle()
    assert "jupyter_client" in ui.message and "notebook_python" in ui.message
    assert value(ui, f"{NB}.runner.kernel._try") >= 1  # more than one Python was tried


def test_the_kernel_is_stopped_when_the_buffer_is_killed(
    env: dict[str, str], tmp_path: Path
) -> None:
    note = tmp_path / "cwd"
    file = tmp_path / "work" / "n.ipynb"
    file.parent.mkdir()
    write(file, [RUN])
    more = {**env, "FAKE_KERNEL_CHILD": "1", "FAKE_KERNEL_NOTE": str(note)}
    with running_engine(env=more) as path:
        with HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as ui:
            fake(ui)
            ui.open(file)
            start(ui, tmp_path)
            pid = value(ui, f"{NB}.runner.kernel.pid")
            helper = value(ui, f"{NB}.runner.kernel.process.pid")
            assert alive(pid) and alive(helper)
            # The helper, and so the kernel, is started where the notebook is.
            assert Path(note.read_text()).resolve() == file.parent.resolve()
            ui.call("buffers.kill")
            gone(pid)
            gone(helper)


def test_the_kernel_is_stopped_when_the_engine_stops(env: dict[str, str], tmp_path: Path) -> None:
    file = tmp_path / "work" / "n.ipynb"
    file.parent.mkdir()
    write(file, [SLEEP])
    with running_engine(env={**env, "FAKE_KERNEL_CHILD": "1"}) as path:
        with HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as ui:
            fake(ui)
            ui.open(file)
            start(ui, tmp_path)
            pid = value(ui, f"{NB}.runner.kernel.pid")
            helper = value(ui, f"{NB}.runner.kernel.process.pid")
            assert alive(pid) and alive(helper)
    gone(helper)
    gone(pid)


STARTING = """
import json, subprocess, sys
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"], start_new_session=True)
sys.stdout.write(json.dumps({"ev": "status", "state": "starting"}) + "\\n")
sys.stdout.write(json.dumps({"ev": "started", "pid": child.pid}) + "\\n")
sys.stdout.flush()
for line in sys.stdin:  # the kernel never answers
    pass
"""


def test_a_kernel_that_has_not_answered_yet_is_stopped_when_the_engine_stops(
    env: dict[str, str], tmp_path: Path
) -> None:
    file = tmp_path / "work" / "n.ipynb"
    file.parent.mkdir()
    write(file, [RUN])
    stub = tmp_path / "starting.py"
    stub.write_text(STARTING)
    with running_engine(env=env) as path:
        with HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as ui:
            fake(ui)
            ui.eval(
                f"import rig.notebook.kernel as _k; _k.HELPER = __import__('pathlib').Path({str(stub)!r})"
            )
            ui.open(file)
            ui.call("notebook.select_kernel", str(tmp_path / "jupyter" / "kernels" / "testkernel"))
            # The kernel's process is known as soon as there is one.
            until(ui, f"{NB}.runner.kernel.pid is not None")
            assert value(ui, f"{NB}.runner.kernel.ready") is False
            pid = value(ui, f"{NB}.runner.kernel.pid")
            assert alive(pid)
    gone(pid)


# -- completion and help from the kernel -----------------------------------------------------------


def end_of(ui: HeadlessUI, text: str) -> None:
    """Put the cursor at the end of the line that is TEXT."""
    line = value(ui, "ed.buffer.text").split("\n").index(text) + 1
    ui.eval(f"_p = ed.buffer.line_end({line}); ed.view.selections.set([(_p, _p)])")


def listed(ui: HeadlessUI) -> list[list[str]]:
    popup = ui.model.popup
    return popup["items"] if popup else []


def line_here(ui: HeadlessUI) -> str:
    return value(ui, "ed.buffer.line_text(ed.buffer.line_of(ed.view.cursor.pos))")


def test_the_kernels_completions_are_listed_narrowed_and_taken(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, ["x = 1\nvalue_", "pass"])
    start(ui, tmp_path)
    end_of(ui, "value_")
    ui.keys("C-M-i")
    until(ui, "ed.frame.popup is not None")
    # Each candidate has beside it what the kernel says that it is, where it says.
    assert listed(ui) == [["value_one", "instance"], ["value_two", ""]]
    assert ui.model.popup is not None and ui.model.popup["selected"] == 0
    ui.type("t")
    ui.idle()
    assert listed(ui) == [["value_two", ""]]
    ui.keys("<backspace>")
    ui.idle()
    assert [item[0] for item in listed(ui)] == ["value_one", "value_two"]
    ui.keys("C-n")
    ui.keys("<return>")
    ui.idle()
    assert line_here(ui) == "value_two" and ui.model.popup is None
    assert value(
        ui, "ed.view.cursor.pos == ed.buffer.line_end(ed.buffer.line_of(ed.view.cursor.pos))"
    )
    # Taking a candidate is one change.
    ui.call("undo")
    assert line_here(ui) == "value_"


def test_a_completion_goes_in_place_of_the_part_of_the_name_that_the_kernel_says(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, ["os.pa"])
    start(ui, tmp_path)
    end_of(ui, "os.pa")
    ui.keys("C-M-i")
    until(ui, "ed.frame.popup is not None")
    assert [item[0] for item in listed(ui)][:2] == ["pardir", "path"]
    assert ["pathconf", "function"] in listed(ui)
    ui.type("t")
    ui.idle()
    assert [item[0] for item in listed(ui)] == ["path", "pathconf", "pathconf_names", "pathsep"]
    ui.keys("<tab>")
    ui.idle()
    assert line_here(ui) == "os.path"


def test_the_list_closes_when_the_cursor_leaves_the_name_or_another_command_runs(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, ["x = 1\nvalue_"])
    start(ui, tmp_path)
    for keys in (("<escape>",), ("C-a",), ("<space>",)):
        end_of(ui, "value_")
        ui.keys("C-M-i")
        until(ui, "ed.frame.popup is not None")
        ui.keys(*keys)
        ui.idle()
        assert ui.model.popup is None, keys
        if keys == ("<space>",):
            ui.keys("<backspace>")
    assert "value_" in value(ui, "ed.buffer.text")
    # What nothing matches closes it too.
    end_of(ui, "value_")
    ui.keys("C-M-i")
    until(ui, "ed.frame.popup is not None")
    ui.type("z")
    ui.idle()
    assert ui.model.popup is None


def test_what_the_kernel_knows_of_a_name_is_shown_and_any_command_closes_it(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, ["os.getcwd"])
    start(ui, tmp_path)
    ui.eval("_p = ed.buffer.line_start(2) + 7; ed.view.selections.set([(_p, _p)])")
    ui.keys("C-c", "C-h")
    until(ui, "ed.frame.popup is not None")
    popup = ui.model.popup
    assert popup is not None and popup["items"] == []
    # The colours that the kernel sent are taken out: the popup draws text.
    assert popup["doc"].split("\n")[0] == "Signature: os.getcwd()" and "\x1b" not in popup["doc"]
    assert "Docstring: Return a unicode string" in popup["doc"]
    ui.keys("C-f")
    ui.idle()
    assert ui.model.popup is None


def test_a_kernel_that_cannot_answer_says_why(ui: HeadlessUI, tmp_path: Path) -> None:
    opened(ui, tmp_path, [SLEEP, "x = 1\nvalue_", "# words"])
    end_of(ui, "value_")
    ui.keys("C-M-i")
    ui.idle()
    assert "This notebook has no kernel" in ui.message
    start(ui, tmp_path)
    # The marker of a cell is not its text.
    ui.eval("_p = ed.buffer.line_start(4); ed.view.selections.set([(_p, _p)])")
    ui.keys("C-M-i")
    ui.idle()
    assert "on the marker of the cell" in ui.message
    # The fake kernel has no recording of this place, as a kernel has no answer for some.
    end_of(ui, "# words")
    ui.keys("C-c", "C-h")
    ui.idle()
    assert "had no answer" in ui.message and ui.model.popup is None
    # A kernel that runs a cell is not asked: it would answer when the cell has run.
    at(ui, "time.sleep(30)")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.kernel.state == 'busy'")
    end_of(ui, "value_")
    ui.keys("C-M-i")
    ui.idle()
    assert "is busy" in ui.message and ui.model.popup is None
    ui.keys("C-c", "C-k")
    until(ui, SETTLED)


def test_a_completion_replaces_the_part_of_the_name_after_the_cursor_too(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, ["pa = 1"])
    # The kernel says that the name is from 0 to 2: the cursor is at 1.
    answer = {
        "ev": "completions", "status": "ok", "matches": ["path", "pathlib"],
        "start": 0, "end": 2, "types": [],
    }  # fmt: skip
    scripted(ui, tmp_path, [[{**answer, "id": "q1"}], [{**answer, "id": "q2"}]])
    start(ui, tmp_path)
    end_of(ui, "pa = 1")
    ui.eval("_p = ed.view.cursor.pos - 5; ed.view.selections.set([(_p, _p)])")
    ui.keys("C-M-i")
    until(ui, "ed.frame.popup is not None")
    assert [item[0] for item in listed(ui)] == ["path", "pathlib"]
    ui.keys("<return>")
    ui.idle()
    assert line_here(ui) == "path = 1"
    ui.call("undo")
    assert line_here(ui) == "pa = 1"
    # What is typed before the end of the name is part of the name.
    ui.eval("_p = ed.buffer.line_start(2) + 1; ed.view.selections.set([(_p, _p)])")
    ui.keys("C-M-i")
    until(ui, "ed.frame.popup is not None")
    ui.type("a")
    ui.idle()
    assert line_here(ui) == "paa = 1"
    ui.keys("C-n")
    ui.keys("<return>")
    ui.idle()
    assert line_here(ui) == "pathlib = 1"


def test_a_cell_that_was_sent_to_run_makes_the_kernel_busy_before_the_kernel_says_so(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    opened(ui, tmp_path, ["run()", "x = 1\nvalue_"])
    # The kernel never says that it is busy, as one has not said yet for a
    # moment after it was sent a cell.
    scripted(ui, tmp_path, [[], [DONE]])
    start(ui, tmp_path)
    at(ui, "run()")
    ui.keys("C-c", "C-c")
    until(ui, f"{NB}.runner.current is not None")
    assert value(ui, f"{NB}.runner.kernel.state") == "idle"
    end_of(ui, "value_")
    for keys in (("C-M-i",), ("C-c", "C-h")):
        ui.keys(*keys)
        ui.idle()
        assert "is busy" in ui.message and ui.model.popup is None
    step(ui)
    until(ui, SETTLED)


def test_a_question_that_is_not_answered_is_given_up(ui: HeadlessUI, tmp_path: Path) -> None:
    opened(ui, tmp_path, ["x = 1\nvalue_"])
    scripted(ui, tmp_path, [[]])  # the helper says nothing to the question
    start(ui, tmp_path)
    ui.eval("import rig.std.notebook as _sn; _sn.ASK_SECONDS = 0.3")
    end_of(ui, "value_")
    ui.keys("C-M-i")
    until(ui, f"not {NB}.runner.kernel._asks")
    ui.idle()
    assert "did not answer in 0.3 seconds" in ui.message and ui.model.popup is None
    assert line_here(ui) == "value_"


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    # A process that has ended and that nobody has waited for is still listed.
    done, _ = (0, 0)
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass
    return done == 0


def gone(pid: int, timeout: float = 15.0) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if not alive(pid):
            return
        time.sleep(0.05)
    raise AssertionError(f"process {pid} is still running")


# -- a real kernel ---------------------------------------------------------------------------------


@pytest.mark.skipif(not REAL, reason="no Python with ipykernel: RIG_TEST_KERNEL_PYTHON names one")
def test_a_real_kernel_runs_a_cell_is_interrupted_and_is_stopped(tmp_path: Path) -> None:
    argv = [REAL, "-m", "ipykernel_launcher", "-f", "{connection_file}"]
    directory = spec_dir(tmp_path, argv)
    file = tmp_path / "work" / "n.ipynb"
    file.parent.mkdir()
    write(file, ["import os\nprint(os.getcwd())\n6 * 7", SLEEP, "import os\nos.getpid()"])
    with running_engine() as path:
        with HeadlessUI(path, rows=30, cols=90, attach=WORKBENCH) as ui:
            ui.open(file)
            ui.call("notebook.select_kernel", str(directory))
            at(ui, "6 * 7")
            ui.keys("C-c", "C-c")
            until(ui, SETTLED, timeout=90)
            rows = below(ui, "6 * 7")
            # The code ran in the kernel, in the notebook's directory.
            assert Path(rows[0]).resolve() == file.parent.resolve() and rows[1] == "42"
            assert marker_of(ui, 0).endswith("[1]")
            at(ui, "os.getpid()")
            ui.keys("C-c", "C-c")
            until(ui, SETTLED, timeout=30)
            kernel = int(below(ui, "os.getpid()")[0])
            assert kernel != value(ui, "__import__('os').getpid()")  # not the engine's process
            assert kernel == value(ui, f"{NB}.runner.kernel.pid")
            at(ui, "time.sleep(30)")
            ui.keys("C-c", "C-c")
            until(ui, f"{NB}.runner.kernel.state == 'busy'", timeout=30)
            time.sleep(0.5)
            ui.keys("C-c", "C-k")
            until(ui, SETTLED, timeout=30)
            assert any("KeyboardInterrupt" in row for row in below(ui, "time.sleep(30)"))
            assert alive(kernel)
            # The kernel completes a name of a module that a cell imported,
            # and says what it knows of it.
            ui.eval("ed.buffer.insert(len(ed.buffer), '\\n# %% [code]\\nos.getp')")
            end_of(ui, "os.getp")
            ui.keys("C-M-i")
            until(ui, "ed.frame.popup is not None", timeout=30)
            assert "getpid" in [item[0] for item in listed(ui)]
            ui.type("i")
            ui.keys("<return>")
            ui.idle()
            assert line_here(ui) == "os.getpid" and ui.model.popup is None
            ui.keys("C-c", "C-h")
            until(ui, "ed.frame.popup is not None", timeout=30)
            assert ui.model.popup is not None and "getpid" in ui.model.popup["doc"]
            ui.call("buffers.kill")
            gone(kernel, timeout=30)
