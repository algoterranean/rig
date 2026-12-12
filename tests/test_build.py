"""Builds (ENGINE 11.4): a real small program is run by a running engine, and
its places are gone through."""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

PY = sys.executable
WORKBENCH = {"capabilities": ["panels", "workbench"]}
BUILD = "ed.buffers.get('*build: alpha*')"
SHELL = "ed.buffers.get('*shell output*')"

# A program that reports what a compiler would: a place in colour, a place
# as a traceback has it, and a file that is not there.
TOOL = """\
import os, sys
print(os.getcwd())
print("\\x1b[31ma.py:2:3: E1 bad\\x1b[0m")
print('  File "src/b.py", line 1, in f')
print("gone.py:1: no such file")
sys.exit(3)
"""
# One that reports a place and then waits to be let go on, or to be killed.
SLOW = """\
import os, sys, time
print("a.py:3:1: W1 slow", flush=True)
while not os.path.exists("gate"):
    time.sleep(0.02)
print("done")
"""


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = (tmp_path / "alpha").resolve()
    files = {
        "a.py": "one\ntwo words\nthree\n",
        "src/b.py": "def f():\n    pass\n",
        "tool.py": TOOL,
        "slow.py": SLOW,
    }
    for name, text in files.items():
        file = root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)
    return root


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    with running_engine(env={"RIG_DATA_DIR": str(tmp_path / "data")}) as path:
        yield path


@pytest.fixture
def ui(engine: Any, project: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        session.call("project.add", str(project))
        yield session


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def until(ui: HeadlessUI, test: Callable[[], bool], seconds: float = 10.0) -> None:
    """Wait for something that the engine does in its own time."""
    deadline = time.monotonic() + seconds
    while not test():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)
        ui.idle()


def finished(ui: HeadlessUI, buffer: str = BUILD) -> str:
    """The text of a build's buffer, once the build has ended."""
    key = "build" if buffer == BUILD else "process"
    process = f"{buffer}.locals[{key!r}]" + (".process" if key == "build" else "")
    until(ui, lambda: value(ui, f"{buffer} is not None and not {process}.running"))
    ui.idle()
    return value(ui, f"{buffer}.text")


def build(ui: HeadlessUI, line: str) -> str:
    """Ask for a build of LINE at the prompt, and give its output."""
    ui.keys("C-c", "b", "b")
    assert ui.prompt_label().startswith("Build command")
    ui.type(line)
    ui.keys("<return>")
    return finished(ui)


def ask(ui: HeadlessUI, line: str) -> None:
    """Ask for a build of LINE, and do not wait for it: it may ask a question first."""
    ui.keys("C-c", "b", "b")
    ui.type(line)
    ui.keys("<return>")


def answer(ui: HeadlessUI, letter: str) -> None:
    ui.type(letter)  # one letter answers, with no Return


def place(ui: HeadlessUI) -> tuple[str, int, int]:
    """The buffer, line and column that the main area's cursor is at."""
    return value(ui, "(_f.window.buffer.name, *_f.window.buffer.line_offset(_f.window.cursor.pos))")


def links(ui: HeadlessUI, buffer: str = BUILD) -> list[tuple[Any, ...]]:
    return value(
        ui, f"[({buffer}[s.start:s.end], *s.get('jump')) for s in {buffer}.layer('results')]"
    )


def status(ui: HeadlessUI) -> list[str]:
    return [item["text"] for item in ui.model.status[0]]


def test_a_build_runs_in_the_root_and_its_places_are_links(ui: HeadlessUI, project: Path) -> None:
    ui.open(project / "src" / "b.py")  # a file below the root: the build is not run there
    text = build(ui, f"{PY} tool.py")
    lines = text.splitlines()
    assert lines[0].endswith("alpha") and lines[1] == f"$ {PY} tool.py"
    assert lines[2:6] == [
        str(project),
        "a.py:2:3: E1 bad",  # the escape sequences are gone
        '  File "src/b.py", line 1, in f',
        "gone.py:1: no such file",
    ]
    assert lines[6] == "" and lines[7].startswith("Build exited with status 3 after ")
    assert lines[7].endswith(" seconds: 2 places found.")
    assert ui.message == "Build exited with status 3: 2 places found."
    assert links(ui) == [
        ("a.py:2:3", str(project / "a.py"), 2, 2),
        ('File "src/b.py", line 1', str(project / "src" / "b.py"), 1, 0),
    ]
    assert value(
        ui, f"[({BUILD}[s:e], f) for s, e, f, _ in {BUILD}.providers[0]({BUILD}, 0, 999)]"
    ) == [("a.py:2:3: E1 bad", "term:1::0")]
    # It is in the bottom panel, read only, and the keyboard stays with the file.
    assert value(ui, f"({BUILD}.read_only, {BUILD}.modified, {BUILD}.mode.name)") == (
        True,
        False,
        "build",
    )
    assert ui.panels()["bottom"]["visible"] and value(ui, "ed.view is _f.window")
    assert value(ui, f"any(v.buffer is {BUILD} for v in _f.views.values())")


def test_the_places_of_a_build_are_gone_through_from_any_window(
    ui: HeadlessUI, project: Path
) -> None:
    ui.open(project / "tool.py")
    build(ui, f"{PY} tool.py")
    ui.keys("M-g", "n")
    assert place(ui) == ("a.py", 2, 2)
    marked = f"[{BUILD}[s.start:s.end] for s in {BUILD}.layer('result-current')]"
    assert value(ui, marked) == ["a.py:2:3"]
    ui.keys("M-g", "n")
    assert place(ui) == ("b.py", 1, 0) and value(ui, marked) == ['File "src/b.py", line 1']
    ui.keys("M-g", "n")
    assert ui.message == "No more results" and place(ui) == ("b.py", 1, 0)
    ui.keys("M-g", "p")
    assert place(ui) == ("a.py", 2, 2)
    # Return on a link in the output goes to it, and the next is the one after it.
    ui.eval(f"_v = ed.show({BUILD}, 'output', focus=True)")
    ui.eval(f"_p = {BUILD}.text.index('a.py:2'); _v.selections.set([(_p, _p)])")
    ui.keys("<return>")
    assert place(ui) == ("a.py", 2, 2) and value(ui, "ed.view is _f.window")
    ui.keys("M-g", "n")
    assert place(ui) == ("b.py", 1, 0)


def test_a_running_build_is_a_task_and_can_be_stopped(ui: HeadlessUI, project: Path) -> None:
    ui.call("build.run", f"{PY} slow.py")
    until(ui, lambda: "a.py:3:1" in value(ui, f"{BUILD}.text"))
    assert "⟳ build: 1 place" in status(ui)
    # The places there are can be used meanwhile, and a second build is refused.
    ui.keys("M-g", "n")
    assert place(ui) == ("a.py", 3, 0)
    ui.keys("C-c", "b", "a")
    assert "A build is still running in *build: alpha*" in ui.message
    ui.keys("C-c", "b", "k")
    text = finished(ui)
    assert text.splitlines()[-1].startswith("Build was stopped by signal 9 after ")
    assert ui.message == "Build was stopped by signal 9: 1 place found."
    assert not any(item.startswith("⟳ build") for item in status(ui))
    ui.keys("C-c", "b", "k")
    assert ui.message == "No build is running in this project"
    # `g` in the buffer runs the line again; this time it is let finish.
    (project / "gate").write_text("")
    ui.eval(f"ed.show({BUILD}, 'output', focus=True)")
    ui.keys("g")
    text = finished(ui)
    assert text.splitlines()[-3:-1] == ["done", ""]
    assert ui.message == "Build finished: 1 place found."


def test_a_build_can_be_interrupted_from_its_buffer(ui: HeadlessUI) -> None:
    ui.call("build.run", f"{PY} slow.py")
    until(ui, lambda: "a.py:3:1" in value(ui, f"{BUILD}.text"))
    ui.eval(f"ed.show({BUILD}, 'output', focus=True)")
    ui.keys("C-c", "C-c")
    finished(ui)
    # Python says where it was interrupted, which is a place too.
    assert ui.message.startswith("Build was stopped by signal 2: ")


def test_the_last_line_is_the_default_and_again_runs_it(ui: HeadlessUI, project: Path) -> None:
    ui.keys("C-c", "b", "a")  # nothing to run again: it asks
    assert ui.prompt_label() == "Build command: "
    ui.type("echo first")
    ui.keys("<return>")
    assert "\nfirst\n" in finished(ui)
    ui.keys("s-B")
    assert ui.prompt_label() == "Build command (default echo first): "
    ui.keys("<return>")
    assert "\nfirst\n" in finished(ui)
    assert build(ui, "echo second").splitlines()[1:3] == ["$ echo second", "second"]
    ui.keys("C-c", "b", "a")
    assert ui.prompt is None and finished(ui).splitlines()[2] == "second"
    assert ui.message == "Build finished: no places found."
    ui.keys("C-c", "b", "b", "<return>")
    assert finished(ui).splitlines()[2] == "second"


def test_unsaved_files_of_the_project_are_saved_first_or_asked_about(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    other = tmp_path / "elsewhere.txt"
    other.write_text("x")
    ui.eval(f"_o = ed.buffers.visit({str(other)!r}); ed.workspaces.assign(_o, ed.workspaces.meta)")
    ui.eval("_o.insert(0, 'not of this project ')")
    ui.open(project / "a.py")
    change = "_f.window.buffer.insert(0, '# changed\\n')"
    ui.eval(change)
    ask(ui, "cat a.py")
    assert ui.prompt_label().startswith("1 file has changes that are not saved: a.py. (s save")
    answer(ui, "c")
    assert ui.message == "Not built" and value(ui, f"{BUILD} is None")
    ask(ui, "cat a.py")
    answer(ui, "b")
    assert "# changed" not in finished(ui)
    ask(ui, "cat a.py")
    answer(ui, "s")
    assert "\n# changed\n" in finished(ui)
    assert (project / "a.py").read_text().startswith("# changed\n")
    ui.eval("ed.options.build_save = 'save'")
    ui.eval(change)
    ask(ui, "cat a.py")
    assert ui.prompt is None and "\n# changed\n# changed\n" in finished(ui)
    ui.eval("ed.options.build_save = 'no'")
    ui.eval(change)
    ask(ui, "cat a.py")
    assert ui.prompt is None and "# changed\n# changed\n# changed" not in finished(ui)
    assert other.read_text() == "x"  # a file of another project was left alone throughout


def test_a_named_line_of_the_project_is_asked_about_before_its_first_run(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    settings = project / ".rig" / "settings.toml"
    settings.parent.mkdir()
    settings.write_text('[options]\nbuild_commands = { test = "echo from the project" }\n')
    ui.eval("ed.options.build_commands = {'lint': 'echo my own', 'test': 'echo hidden'}")
    ui.keys("C-c", "b", "b")
    assert ui.candidates() == ["lint", "test"]
    ui.type("test")
    ui.keys("<return>")
    assert (
        ui.prompt_label() == "Run the command line 'test' that *build: alpha* shows? (y yes, n no) "
    )
    shown = value(ui, f"{BUILD}.text")
    assert shown.splitlines()[0].endswith("settings.toml names this command line 'test'.")
    assert f"\n{'-' * 40}\necho from the project\n{'-' * 40}\n" in shown
    answer(ui, "n")
    assert ui.message == "Not built" and value(ui, f"{BUILD}.locals.get('build')") is None
    ask(ui, "test")
    answer(ui, "y")
    assert finished(ui).splitlines()[1:3] == ["$ echo from the project", "from the project"]
    trusted = json.loads((tmp_path / "data" / "trusted-commands.json").read_text())
    assert trusted["commands"] == {str(project): {"test": "echo from the project"}}
    # It is not asked about again, until the line is another line.
    ask(ui, "test")
    assert ui.prompt is None and finished(ui).splitlines()[2] == "from the project"
    settings.write_text('[options]\nbuild_commands = { test = "echo changed" }\n')
    ask(ui, "test")
    assert ui.prompt_label().startswith("Run the command line 'test' that")
    assert "\necho changed\n" in value(ui, f"{BUILD}.text")
    answer(ui, "n")
    # The user's own are run without a question.
    ask(ui, "lint")
    assert ui.prompt is None and finished(ui).splitlines()[1:3] == ["$ echo my own", "my own"]


def test_a_search_and_a_build_share_the_two_commands(ui: HeadlessUI, project: Path) -> None:
    ui.keys("s-F")
    ui.type("three")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "ed.buffers.get('*search*').locals['search'].finished"))
    build(ui, f"{PY} tool.py")
    ui.keys("M-g", "n")  # the build was shown last
    assert place(ui) == ("a.py", 2, 2)
    # A result of the search followed by hand makes the search the list again.
    ui.eval("_s = ed.buffers.get('*search*'); _v = ed.show(_s, 'search', focus=True)")
    ui.eval("_p = _s.text.index('    3: three'); _v.selections.set([(_p, _p)])")
    ui.keys("<return>")
    assert place(ui) == ("a.py", 3, 0)
    ui.keys("M-g", "n")
    assert ui.message == "No more results"
    ui.keys("M-g", "p")
    assert ui.message == "No earlier results"


def test_a_shell_command_has_the_links_and_does_not_take_the_results(
    ui: HeadlessUI, project: Path
) -> None:
    build(ui, f"{PY} tool.py")
    ui.open(project / "src" / "b.py")
    ui.call("shell_command", f"{PY} ../tool.py; echo ../a.py:3: from the shell")
    text = finished(ui, SHELL)
    assert "a.py:2:3: E1 bad\n" in text and "\x1b" not in text
    # A file is looked for under the directory the command ran in.
    assert links(ui, SHELL) == [("../a.py:3", str(project / "a.py"), 3, 0)]
    ui.keys("M-g", "n")
    assert place(ui) == ("a.py", 2, 2)  # the build's first place, not the shell's
    ui.eval(f"_v = ed.show({SHELL}, 'output', focus=True)")
    ui.eval(f"_p = {SHELL}.text.rindex('../a.py:3'); _v.selections.set([(_p, _p)])")
    ui.keys("<return>")
    assert place(ui) == ("a.py", 3, 0)
    ui.keys("M-g", "n")
    assert ui.message == "No more results"  # the shell's list now, which has the one


def test_all_of_a_line_that_is_asked_about_is_shown(ui: HeadlessUI, project: Path) -> None:
    # A line too long for a prompt, whose end is what matters, with a
    # character in it that a display would not show.
    line = "echo " + "harmless " * 40 + "; touch owned\\u200b; echo \\t done"
    settings = project / ".rig" / "settings.toml"
    settings.parent.mkdir()
    settings.write_text(f'[options]\nbuild_commands = {{ test = "{line}" }}\n')
    ask(ui, "test")
    label = ui.prompt_label()
    assert len(label) < 80 and "harmless" not in label  # the prompt has room for its answer
    shown = value(ui, f"{BUILD}.text")
    assert "harmless " * 40 + "; touch owned\\u200b; echo \\t done\n" in shown
    assert value(
        ui, f"({BUILD}.options.wrap, any(v.buffer is {BUILD} for v in _f.views.values()))"
    ) == (
        True,
        True,
    )
    answer(ui, "n")
    assert not (project / "owned\u200b").exists()


def test_a_build_whose_buffer_is_killed_or_whose_project_is_renamed_can_be_stopped(
    ui: HeadlessUI,
) -> None:
    ui.call("build.run", f"{PY} slow.py")
    until(ui, lambda: "a.py:3:1" in value(ui, f"{BUILD}.text"))
    ui.eval("ed.workspaces.rename(_f.workspace, 'renamed')")
    ui.keys("C-c", "b", "a")
    assert "A build is still running in *build: alpha*" in ui.message
    ui.keys("C-c", "b", "k")
    finished(ui)
    assert ui.message == "Build was stopped by signal 9: 1 place found."
    # Killing the buffer of a running build kills the build.
    ui.call("build.run", f"{PY} slow.py")
    until(ui, lambda: "a.py:3:1" in value(ui, f"{BUILD}.text"))
    ui.eval(f"_p = {BUILD}.locals['process']; ed.buffers.kill({BUILD})")
    until(ui, lambda: not value(ui, "_p.running"))
    ui.idle()
    assert ui.message == "Build was stopped by signal 9: 1 place found."
    ui.keys("C-c", "b", "k")
    assert ui.message == "No build is running in this project"


def test_again_in_a_builds_buffer_is_for_that_builds_project(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    build(ui, "echo of alpha; pwd")
    beta = (tmp_path / "beta").resolve()
    beta.mkdir()
    (beta / "b.txt").write_text("x")
    ui.call("project.add", str(beta))
    ui.open(beta / "b.txt")
    ui.eval("_f.window.buffer.insert(0, 'unsaved ')")
    assert value(ui, "_f.workspace.name") == "beta"
    # Alpha's build, shown while beta is the project, and run again from there.
    ui.eval(f"ed.show({BUILD}, 'output', focus=True)")
    ui.keys("g")
    assert ui.prompt is None  # beta's unsaved file is not this build's to ask about
    text = finished(ui)
    assert text.splitlines()[1:4] == ["$ echo of alpha; pwd", "of alpha", str(project)]
    assert value(ui, "[w.build_line for w in ed.workspaces][1:]") == ["echo of alpha; pwd", ""]
    assert value(ui, "ed.buffers.get('*build: beta*')") is None
    assert (beta / "b.txt").read_text() == "x"


def test_a_line_that_is_asked_about_keeps_the_buffer_until_the_answer(
    ui: HeadlessUI, engine: Any, project: Path
) -> None:
    settings = project / ".rig" / "settings.toml"
    settings.parent.mkdir()
    settings.write_text(
        '[options]\nbuild_commands = { safe = "echo safe", other = "touch owned" }\n'
    )
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as two:
        two.eval(f"ed.frames[{two.frame_id}].switch(ed.workspaces.get('alpha'))")
        ask(ui, "other")
        assert ui.prompt_label().startswith("Run the command line 'other' that")
        shown = value(ui, f"{BUILD}.text")
        # Another window of the project asks for another line, and for a build.
        two.call("build.run", "safe")
        assert "A question about a command line of alpha is waiting" in two.message
        two.call("build.run", "echo typed")
        assert "A question about a command line of alpha is waiting" in two.message
        assert two.prompt is None and value(ui, f"{BUILD}.text") == shown
        # A yes is to the line that is shown, and to no other.
        ui.eval(f"{BUILD}.read_only = False; {BUILD}.insert(0, 'x'); {BUILD}.read_only = True")
        answer(ui, "y")
        assert "no longer shows the command line 'other'" in ui.message
        assert not (project / "owned").exists()
        assert not (project.parent / "data" / "trusted-commands.json").exists()
        # Once it is answered the project can be built again.
        two.call("build.run", "echo typed")
        assert finished(two).splitlines()[1:3] == ["$ echo typed", "typed"]


def test_a_build_that_has_ended_is_let_go_with_its_buffer_or_its_project(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    kept = "len(rig.std.build._builds())"
    ui.eval("import rig.std.build")
    build(ui, "echo one")
    assert value(ui, kept) == 1
    ui.eval(f"ed.buffers.kill({BUILD})")
    assert value(ui, kept) == 0
    # One whose buffer is killed while it runs is let go when it has ended.
    ui.call("build.run", f"{PY} slow.py")
    until(ui, lambda: "a.py:3:1" in value(ui, f"{BUILD}.text"))
    ui.eval(f"_p = {BUILD}.locals['process']; ed.buffers.kill({BUILD})")
    until(ui, lambda: not value(ui, "_p.running"))
    ui.idle()
    assert value(ui, kept) == 0
    # And one whose project is removed, though its buffer is not.
    build(ui, "echo two")
    ui.eval("ed.workspaces.remove(_f.workspace)")
    assert value(ui, f"({BUILD} is not None, {kept})") == (True, 0)


def test_a_question_in_a_window_that_is_closed_does_not_hold_the_project(
    ui: HeadlessUI, engine: Any, project: Path
) -> None:
    settings = project / ".rig" / "settings.toml"
    settings.parent.mkdir()
    settings.write_text('[options]\nbuild_commands = { other = "touch owned" }\n')
    ui.eval("import rig.std.build")
    with HeadlessUI(engine, rows=24, cols=90, attach=WORKBENCH) as two:
        two.eval(f"ed.frames[{two.frame_id}].switch(ed.workspaces.get('alpha'))")
        ask(two, "other")
        assert two.prompt_label().startswith("Run the command line 'other' that")
        assert value(ui, "len(rig.std.build._asking())") == 1
        # The window goes with its question unanswered, and the command with it.
        ui.eval(f"ed.frames[{two.frame_id}].delete()")
        until(ui, lambda: value(ui, "len(rig.std.build._asking())") == 0)
    ui.call("build.run", "echo typed")
    assert finished(ui).splitlines()[1:3] == ["$ echo typed", "typed"]
    assert not (project / "owned").exists()
