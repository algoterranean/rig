"""Session restore (WORKSPACE.md, stage W-6): what was open comes back when
the engine is started again on the same data directory."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


@contextmanager
def engine(
    data: Path, *, attach: dict[str, Any] | None = None, env: dict[str, str] | None = None
) -> Iterator[HeadlessUI]:
    """An engine keeping its session under DATA, with a frontend attached."""
    settings = {"RIG_DATA_DIR": str(data), **(env or {})}
    with running_engine(env=settings) as path:
        with HeadlessUI(path, rows=14, cols=90, attach=attach or WORKBENCH) as ui:
            ui.eval(f"_f = ed.frames[{ui.frame_id}]; ed.options.session_delay = 0.05")
            # The first look was set for the two seconds that are the default: set it again.
            ui.eval("ed.session._timer.cancel(); ed.session._schedule()")
            yield ui


def stop(ui: HeadlessUI) -> None:
    """Stop the engine as the user does, and wait until it has gone."""
    pid = value(ui, "__import__('os').getpid()")
    ui.client.notify("engine.call", "engine.exit", [])
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        # It is this process's child: once it has exited it is listed as a
        # zombie until it is waited for, which is the context manager's to do.
        listed = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
        ).stdout.strip()
        if not listed or listed.startswith("Z"):
            return
        time.sleep(0.02)
    raise AssertionError("the engine did not stop")


def saved(data: Path) -> dict[str, Any]:
    return json.loads((data / "session.json").read_text())


def state(ui: HeadlessUI) -> dict[str, Any]:
    """What the frame shows.  A buffer goes by its file's name: two files of
    one name in two projects are told apart in buffer names by the order
    they were opened in, which is not what is being kept."""
    ui.eval("_n = lambda b: b.file.name if b.file else b.name")
    # The default project is called by its directory, a different one each run: "meta" here.
    ui.eval("_pn = lambda w: 'meta' if w.meta else w.name")
    return value(
        ui,
        "{'project': _pn(_f.workspace), 'projects': [_pn(w) for w in ed.workspaces], "
        "'windows': [([_n(b) for b in w.tabs], _n(w.buffer), "
        "w.buffer.line_offset(w.cursor.pos)) for w in _f.windows()], "
        "'focus': _n(_f.focus.buffer)}",
    )


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    for project in ("alpha", "beta"):
        for name in ("one.txt", "two.txt", "three.txt"):
            file = tmp_path / project / name
            file.parent.mkdir(exist_ok=True)
            file.write_text("".join(f"{project} {name} line {n}\n" for n in range(1, 31)))
    return tmp_path.resolve()


def lay_out(ui: HeadlessUI, tree: Path) -> None:
    """Two projects: alpha with two windows side by side, beta with one."""
    ui.call("project.add", str(tree / "alpha"))
    ui.open(tree / "alpha" / "one.txt")
    ui.open(tree / "alpha" / "two.txt")
    ui.eval("_f.window.selections.set([(_f.window.buffer.position(7, 3),) * 2])")
    ui.keys("C-x", "3")
    ui.open(tree / "alpha" / "three.txt")
    ui.eval("_f.window.selections.set([(_f.window.buffer.position(20, 0),) * 2])")
    ui.call("project.add", str(tree / "beta"))
    ui.open(tree / "beta" / "one.txt")
    ui.eval("_f.window.selections.set([(_f.window.buffer.position(3, 5),) * 2])")
    ui.call("project.switch", "alpha")


# Each window has its own tabs: the left the two shown in it, the right the
# one it was split off with and the one shown in it after.
LEFT = ["one.txt", "two.txt"]
RIGHT = ["two.txt", "three.txt"]
ALPHA = [(LEFT, "two.txt", (7, 3)), (RIGHT, "three.txt", (20, 0))]


def test_projects_files_windows_tabs_and_cursors_come_back(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        lay_out(ui, tree)
        before = state(ui)
        assert before["windows"] == ALPHA and before["project"] == "alpha"
        ui.eval("_f.root.ratios = [0.3, 0.7]; _f.schedule_update()")
        ui.client.notify("ui.region", "details", None, 23.5)
        ui.call("view.toggle_project_sidebar")
        ui.call("view.toggle_outline")  # shows the options sidebar
        ui.call("view.toggle_outline")  # and folds its outline
        stop(ui)
    with engine(data) as ui:
        after = state(ui)
        assert after == before
        assert after["projects"] == ["meta", "alpha", "beta"]
        assert value(ui, "[round(r, 2) for r in _f.root.ratios]") == [0.3, 0.7]
        assert ui.model.regions["details"]["width"] == 23.5
        assert ui.model.regions["project"]["shown"] is False
        assert ui.model.regions["options"]["outline_folded"] is True
        # The frontend was told of it as of any layout: two windows, with their tabs.
        assert [tab["title"] for tab in ui.view.info["tabs"]] == RIGHT
        # A tab that was not showing has the cursor it had: the split gave
        # the new window the place the old one was at.
        ui.keys("s-{")
        assert state(ui)["windows"][1] == (RIGHT, "two.txt", (7, 3))
        ui.eval("_f.focus_view(_f.windows()[0])")
        ui.keys("s-{")
        assert state(ui)["windows"][0] == (LEFT, "one.txt", (1, 0))
        # The project that was not showing has its layout too.
        ui.call("project.switch", "beta")
        assert state(ui)["windows"] == [(["one.txt"], "one.txt", (3, 5))]
        # Nothing of this was text: every buffer is as its file is.
        assert value(ui, "[b.name for b in ed.buffers if b.modified]") == []


def test_it_is_written_as_things_change_not_only_at_the_end(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        lay_out(ui, tree)
        wait_for(lambda: (data / "session.json").exists(), "the session being written")
        wait_for(lambda: [p["name"] for p in saved(data)["projects"]][1:] == ["alpha", "beta"])
        assert saved(data)["projects"][0]["root"] is None  # the default project, wherever it is
        wait_for(lambda: saved(data)["frames"][0]["current"] == 1, "the layout being written")
        alpha = saved(data)["frames"][0]["arrangements"]["1"]
        assert alpha["tree"]["split"] == "h" and len(alpha["tree"]["children"]) == 2
        assert alpha["tree"]["children"][1]["active"] == str(tree / "alpha" / "three.txt")
        assert "text" not in json.dumps(saved(data))  # no text is kept, only where things are
        assert (data / "session.json").stat().st_mode & 0o777 == 0o600
        # Killed outright, with no chance to write: what was last written stands.
        os.kill(value(ui, "__import__('os').getpid()"), signal.SIGKILL)
        time.sleep(0.2)
    with engine(data) as ui:
        assert state(ui)["windows"] == ALPHA


def test_what_has_gone_is_left_out_and_named_once(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        lay_out(ui, tree)
        stop(ui)
    (tree / "alpha" / "three.txt").unlink()
    for file in (tree / "beta").iterdir():
        file.unlink()
    (tree / "beta").rmdir()
    with engine(data) as ui:
        now = state(ui)
        assert now["projects"] == ["meta", "alpha"]
        # The tab whose file went is not made; the window that was showing it
        # shows the first of those there are.
        assert now["windows"] == [
            (["one.txt", "two.txt"], "two.txt", (7, 3)),
            (["two.txt"], "two.txt", (7, 3)),
        ]
        assert ui.message.startswith("No longer there, and not opened again: ")
        assert str(tree / "beta") in ui.message and str(tree / "alpha" / "three.txt") in ui.message


def test_the_option_turns_it_off_and_safe_does_not(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    config = tmp_path / "config"
    config.mkdir()
    with engine(data) as ui:
        lay_out(ui, tree)
        stop(ui)
    (config / "init.py").write_text("from rig import ed\ned.options.session_restore = False\n")
    with engine(data, env={"RIG_CONFIG_DIR": str(config)}) as ui:
        assert state(ui)["projects"] == ["meta"]
        ui.eval("ed.session._closed = True")  # leave what is written as it is
        os.kill(value(ui, "__import__('os').getpid()"), signal.SIGKILL)
        time.sleep(0.2)
    # --safe runs none of the user's code; a session is not code.
    with running_engine(env={"RIG_DATA_DIR": str(data)}, args=["--safe"]) as path:
        with HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as ui:
            ui.eval(f"_f = ed.frames[{ui.frame_id}]")
            assert state(ui)["windows"] == ALPHA


def test_a_frontend_with_one_window_gets_the_one_that_had_the_keyboard(
    tmp_path: Path, tree: Path
) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        lay_out(ui, tree)
        stop(ui)
    with engine(data, attach={"capabilities": []}) as ui:
        # one.txt was a tab of the other window alone: it is given to this one.
        assert state(ui)["windows"] == [(["two.txt", "three.txt", "one.txt"], "three.txt", (20, 0))]


def test_each_frame_gets_its_own_layout_back(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with running_engine(env={"RIG_DATA_DIR": str(data)}) as path:
        with (
            HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as first,
            HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as second,
        ):
            first.eval(f"_f = ed.frames[{first.frame_id}]")
            lay_out(first, tree)
            second.eval(f"_g = ed.frames[{second.frame_id}]")
            second.call("project.switch", "beta")
            second.open(tree / "beta" / "two.txt")
            stop(first)
    with running_engine(env={"RIG_DATA_DIR": str(data)}) as path:
        with (
            HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as first,
            HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as second,
            HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as third,
        ):
            first.eval(f"_f = ed.frames[{first.frame_id}]")
            assert state(first)["windows"] == ALPHA
            second.eval(f"_f = ed.frames[{second.frame_id}]")
            assert state(second)["project"] == "beta"
            assert state(second)["windows"] == [(["one.txt", "two.txt"], "two.txt", (1, 0))]
            # A third had nothing kept for it: it starts as any new frame does.
            third.eval(f"_f = ed.frames[{third.frame_id}]")
            assert state(third)["windows"] == [(["*scratch*", "*messages*"], "*scratch*", (1, 0))]


def test_the_folders_open_in_the_file_tree_are_kept(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    (tree / "alpha" / "src" / "deep").mkdir(parents=True)
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        workspace = value(ui, "_f.workspace.id")
        ui.client.notify("ui.folders", workspace, ["src", "src/deep", "../outside", "/etc"])
        ui.idle()
        assert ui.model.workspaces[1]["folders"] == ["src", "src/deep"]  # only its own
        stop(ui)
    with engine(data) as ui:
        assert ui.model.workspaces[1]["folders"] == ["src", "src/deep"]


def test_the_closed_folds_of_a_file_are_kept(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    code = tree / "alpha" / "code.py"
    code.write_text("def f():\n    a = 1\n    return a\n\n\ndef g():\n    return 2\n")
    other = tree / "alpha" / "other.py"
    other.write_text("def h():\n    return 3\n")
    folds = "[[f.first, f.last] for f in __import__('rig.folding').folding.of(_b).closed]"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        ui.open(other)
        ui.call("fold.close_all")
        ui.open(code)
        ui.call("fold.close_all")

        def written() -> bool:
            try:
                return len(saved(data)["projects"][1].get("folds", {})) == 2
            except OSError, ValueError, IndexError:
                return False  # not written yet, or being written

        wait_for(written, "writing the folds")
        assert saved(data)["projects"][1]["folds"] == {
            str(other): [[1, 2, "def h():"]],
            str(code): [[1, 3, "def f():"], [6, 7, "def g():"]],
        }
        stop(ui)
    # One file is changed while the editor is not running: a fold whose first
    # line is another line now is left open, and the one that is as it was is closed.
    code.write_text("import os\ndef f():\n    a = 1\n    return a\n\ndef g():\n    return 2\n")
    with engine(data) as ui:
        ui.eval(f"_b = ed.buffers.find_file({str(code)!r})")
        assert value(ui, folds) == [[6, 7]]
        ui.eval(f"_b = ed.buffers.find_file({str(other)!r})")
        assert value(ui, folds) == [[1, 2]]


def test_the_sections_folded_in_the_git_panel_are_kept(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        workspace = value(ui, "_f.workspace.id")
        ui.client.notify("ui.git_folded", workspace, ["recent", "untracked", "no such section"])
        ui.idle()
        assert ui.model.workspaces[1]["git_folded"] == ["recent", "untracked"]
        stop(ui)
    with engine(data) as ui:
        assert ui.model.workspaces[1]["git_folded"] == ["recent", "untracked"]


def test_the_fold_and_the_heights_of_the_details_sidebar_are_kept(
    tmp_path: Path, tree: Path
) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        workspace = value(ui, "_f.workspace.id")
        assert ui.model.workspaces[1]["pulls_folded"] is False
        assert ui.model.workspaces[1]["details_split"] == [1.0, 1.0, 1.0, 1.0]
        ui.client.notify("ui.pulls_folded", workspace, True)
        ui.client.notify("ui.details_split", workspace, [2.5, 0.5, 0.5, 0.5])
        ui.idle()
        assert ui.model.workspaces[1]["pulls_folded"] is True
        assert ui.model.workspaces[1]["details_split"] == [2.5, 0.5, 0.5, 0.5]
        stop(ui)
    with engine(data) as ui:
        assert ui.model.workspaces[1]["pulls_folded"] is True
        assert ui.model.workspaces[1]["details_split"] == [2.5, 0.5, 0.5, 0.5]


def test_a_damaged_file_is_passed_over(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    for text in ("not json at all", '{"format": 99, "projects": 3}', '{"format": 1, "projects": 3}',
                 '{"format": 1, "projects": [], "frames": [{"current": 5, "arrangements": {"9": 1}}]}'):  # fmt: skip
        (data / "session.json").write_text(text)
        with engine(data) as ui:
            assert state(ui)["projects"] == ["meta"]
            assert state(ui)["windows"] == [(["*scratch*", "*messages*"], "*scratch*", (1, 0))]
            stop(ui)


# -- faults found in review --------------------------------------------------------------


def test_a_file_outside_every_project_comes_back_in_the_one_it_was_opened_in(
    tmp_path: Path, tree: Path
) -> None:
    data = tmp_path / "data"
    stray = tmp_path / "elsewhere" / "stray.txt"
    stray.parent.mkdir()
    stray.write_text("stray\n")
    owner = "ed.workspaces.of(ed.buffers.get('stray.txt')).name"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        ui.eval(f"_f.window.show(ed.buffers.visit({str(stray)!r}))")
        assert value(ui, owner) == "alpha"
        stop(ui)
    with engine(data) as ui:
        assert value(ui, owner) == "alpha"
        assert state(ui)["windows"] == [(["stray.txt"], "stray.txt", (1, 0))]
        stop(ui)
    with engine(data) as ui:  # and it is written back as alpha's, not as nobody's
        assert value(ui, owner) == "alpha"


def test_the_keyboard_goes_back_to_its_window_though_a_file_has_gone(
    tmp_path: Path, tree: Path
) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        for name in ("one.txt", "two.txt", "three.txt"):
            ui.open(tree / "alpha" / name)
            if name != "three.txt":
                ui.keys("C-x", "3")
        # Each window has the three as its tabs, and shows its own.
        ui.eval(
            "_bs = [ed.buffers.get(n) for n in ('one.txt', 'two.txt', 'three.txt')]\n"
            "for _w, _b in zip(_f.windows(), _bs):\n"
            "    for _t in _bs:\n"
            "        _w.show(_t)\n"
            "    _w.show(_b)"
        )
        ui.eval("_f.focus_view(_f.windows()[1])")
        assert [w[1] for w in state(ui)["windows"]] == ["one.txt", "two.txt", "three.txt"]
        assert state(ui)["focus"] == "two.txt"
        stop(ui)
    (tree / "alpha" / "one.txt").unlink()  # what the first window was showing
    with engine(data) as ui:
        now = state(ui)
        # Every window is made, with the tabs there still are; the one whose
        # file went shows the first of them.  The keyboard is where it was.
        assert [w[1] for w in now["windows"]] == ["two.txt", "two.txt", "three.txt"]
        assert value(ui, "_f.focus is _f.windows()[1]") is True
        stop(ui)
    (tree / "alpha" / "two.txt").unlink()  # what the window with the keyboard was showing
    with engine(data) as ui:
        assert [w[1] for w in state(ui)["windows"]] == ["three.txt"] * 3
        assert value(ui, "_f.focus is _f.windows()[1]") is True


def test_a_restored_cursor_is_in_view(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        ui.open(tree / "alpha" / "one.txt")
        ui.eval("_f.window.selections.set([(_f.window.buffer.position(28, 2),) * 2])")
        stop(ui)
    with engine(data) as ui:
        assert state(ui)["windows"] == [(["one.txt"], "one.txt", (28, 2))]
        first, last, _ = value(ui, "_f.window.viewport")
        assert first > 1 and first <= 28 <= last  # one window, one tab: still brought into view


def test_a_write_decided_earlier_does_not_replace_a_later_one(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        wait_for(lambda: (data / "session.json").exists(), "the session being written")
        ui.eval(
            "_s = ed.session; _s._closed = True\n"
            "_early, _late = next(_s._order), next(_s._order)\n"
            "_s._replace('the later state', _late)\n_s._replace('an earlier state', _early)"
        )
        assert (data / "session.json").read_text() == "the later state"


def test_tabs_do_not_open_more_files_than_the_limit(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        path = str(tree / "alpha" / "one.txt")
        ui.eval("ed.session._visits_left = 1")
        assert value(ui, f"ed.session._buffer({path!r}).name") == "one.txt"
        other = str(tree / "alpha" / "two.txt")
        assert value(ui, f"ed.session._buffer({other!r})") is None  # none left to make
        assert value(ui, f"ed.session._buffer({path!r}).name") == "one.txt"  # open already
        assert value(ui, "ed.session.missing") == []  # it is there; it was only not opened


def test_the_tab_that_is_showing_is_kept_when_tabs_are_over_the_limit(
    tmp_path: Path, tree: Path
) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        for name in ("one.txt", "two.txt", "three.txt"):
            ui.open(tree / "alpha" / name)
        ui.open(tree / "alpha" / "one.txt")  # the first tab is the one showing
        ui.eval("import rig.session as _sm; _sm.MAX_FILES = 2")
        kept = value(ui, "ed.session.take()['frames'][0]['arrangements']['1']['tree']")
        assert [Path(tab[0]).name for tab in kept["tabs"]] == ["one.txt", "three.txt"]
        assert Path(kept["active"]).name == "one.txt"
        ui.open(tree / "alpha" / "three.txt")  # one of the latest: nothing special to do
        kept = value(ui, "ed.session.take()['frames'][0]['arrangements']['1']['tree']")
        assert [Path(tab[0]).name for tab in kept["tabs"]] == ["two.txt", "three.txt"]


def test_the_last_build_line_of_a_project_is_kept(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        ui.eval("_f.workspace.build_line = 'make -k test'")
        stop(ui)
    with engine(data) as ui:
        assert value(ui, "[w.build_line for w in ed.workspaces]") == ["", "make -k test"]


# -- a buffer with no file that says what it is (doc/ACP.md 14 and 17) ---------------------


def agent_settings(tmp_path: Path, record: Path) -> dict[str, str]:
    """The environment of an engine whose settings define the scripted
    agent as `kit`: an option that is set in a running engine is not kept."""
    import acpkit

    config = tmp_path / "config"
    config.mkdir()
    entry = {"command": list(acpkit.command("plain", "--record", str(record))), "title": "Kit"}
    (config / "init.py").write_text(
        f"from rig import ed\n\ned.options.agents = {{'kit': {entry!r}}}\n"
    )
    return {"RIG_CONFIG_DIR": str(config), "SHELL": "/bin/sh"}


def sent(record: Path, method: str) -> list[dict[str, Any]]:
    found = [json.loads(line) for line in record.read_text().splitlines()]
    return [message for message in found if message.get("method") == method]


def test_a_conversation_with_an_agent_is_kept_and_continues_when_rig_starts_again(
    tmp_path: Path, tree: Path
) -> None:
    data, record = tmp_path / "data", tmp_path / "record"
    env = agent_settings(tmp_path, record)
    root = tree / "alpha"
    last = "_agent.sessions()[-1]"
    with engine(data, env=env) as ui:
        ui.call("project.add", str(root))
        ui.open(root / "one.txt")
        ui.eval(
            "from rig.std import agent as _agent; from rig import trust as _trust; "
            "from pathlib import Path as _Path; "
            f"_trust.agree('trusted-agents.json', 'agents', _Path({str(root)!r}), 'kit', 'yes')"
        )
        ui.call("agent.new", "kit")
        wait_for(lambda: value(ui, f"{last}.state") == "idle", "the agent to start")
        ui.type("title Fix the tests")  # the scripted agent gives the session a title
        ui.keys("<return>")
        wait_for(lambda: value(ui, f"{last}.named") is not None, "the title")
        wait_for(lambda: value(ui, f"{last}.state") == "idle", "the turn to end")
        ui.eval(f"ed.loop.create_task({last}.set_option('model', 'small'))")
        wait_for(lambda: value(ui, f"{last}.model") == ("small", "Small"), "the model")
        title = value(ui, f"{last}.named")
        pid = value(ui, f"{last}.pid")
        stop(ui)
    # The file has what continues the session, and none of the conversation's text:
    # with the model and the effort that it is set back to (doc/ACP.md 14), and the
    # place of its line on the board, which is the first.
    written = (data / "session.json").read_text()
    kept = {
        "agent": "kit",
        "session": "session-1",
        "root": str(root),
        "title": title,
        "model": "small",
        "effort": "medium",
        "place": 0,
    }
    index = str(saved(data)["frames"][0]["current"])
    windows = saved(data)["frames"][0]["arrangements"][index]["tree"]["children"]
    assert [tab[0] for tab in windows[1]["tabs"] if isinstance(tab[0], dict)] == [
        {"kind": "agent", "state": kept}
    ]
    assert windows[1]["active"] is None and "active_at" in windows[1]
    assert "title Fix the tests" not in written and "The session was named" not in written
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)  # the agent stopped with the engine
    assert len(sent(record, "initialize")) == 1
    # Until its agent is agreed to in the project, a conversation that is
    # brought back waits for <return>, which asks.
    trusted = data / "trusted-agents.json"
    assert trusted.is_file()
    trusted.unlink()
    with engine(data, env=env) as ui:
        ui.eval("from rig.std import agent as _agent")
        # The window shows a conversation of one line, and no process was started.
        assert value(ui, "[w.buffer.name for w in _f.windows()]") == ["one.txt", "*agent: kit*"]
        assert value(ui, f"({last}.state, {last}.resting, {last}.pid, {last}.task)") == (
            "ended",
            True,
            None,
            None,
        )
        head, rest = value(ui, f"{last}.buffer.text").split("\n", 1)
        assert head.startswith(f"Kit · {title} · ")
        assert rest.startswith(
            "\nThis session stopped when Rig stopped. Press <return> to continue it.\n"
        )
        assert value(ui, f"{last}.buffer.locals['tab_title']") == title
        ui.idle()
        time.sleep(0.3)
        assert len(sent(record, "initialize")) == 1
        assert value(ui, "[t.name for t in ed.tasks if t.name.startswith('agent ')]") == []
        # It is written again as it is, so a second restart brings it back too.
        ui.eval("_f.schedule_update()")
        time.sleep(0.2)
        assert json.dumps(kept) in json.dumps(saved(data))
        # <return> in the conversation is the asking: the agent starts and loads the session.
        assert value(ui, f"_f.focus.buffer is {last}.buffer") is True
        ui.keys("<return>")
        wait_for(lambda: (ui.prompt or "").startswith("Start Kit in"), "the question")
        ui.keys("y")
        wait_for(lambda: value(ui, f"{last}.state") == "idle", "the session to be continued")
        assert len(sent(record, "initialize")) == 2
        assert [m["params"]["sessionId"] for m in sent(record, "session/load")] == ["session-1"]
        assert len(sent(record, "session/new")) == 1
        ui.eval(f"{last}.flush()")
        shown = value(ui, f"{last}.buffer.text")
        assert "What is session-1 about?" in shown and "Rig stopped" not in shown
        assert value(ui, f"_f.focus is {last}.cell.view") is True
        stop(ui)
    # Agreed to, it continues as soon as Rig is back, with no <return>.
    with engine(data, env=env) as ui:
        ui.eval("from rig.std import agent as _agent")
        wait_for(lambda: value(ui, f"{last}.state") == "idle", "the session to continue by itself")
        # It has its input cell, which has the keyboard, as after <return>.
        assert value(ui, f"{last}.cell is not None and not {last}.cell.closed") is True
        assert value(ui, f"_f.focus is {last}.cell.view") is True
        assert len(sent(record, "initialize")) == 3
        assert [m["params"]["sessionId"] for m in sent(record, "session/load")] == ["session-1"] * 2
        ui.eval(f"{last}.flush()")
        assert "Rig stopped" not in value(ui, f"{last}.buffer.text")
        # The agent opened it with its own model, and it is set back to the one that it had.
        assert value(ui, f"{last}.model") == ("small", "Small")
        chosen = [m["params"]["value"] for m in sent(record, "session/set_config_option")]
        assert chosen == ["small"] * 3  # chosen, then set back after each of two restarts


def test_the_users_order_of_the_board_is_kept_with_what_continues_a_session(
    tmp_path: Path, tree: Path
) -> None:
    """The place, the pin, the note and the group of a session's line on
    the board (doc/SUPERVISION.md 6)."""
    data = tmp_path / "data"
    env = agent_settings(tmp_path, tmp_path / "record")
    root = tree / "alpha"
    board = "ed.buffers.get('*agents*').text"

    def marks(ui: HeadlessUI) -> list[list[str]]:
        """Of each line of the board, the pin and the group, and the note."""
        lines = value(ui, board).splitlines()[2:]
        return [[*line[:4].split(), line.split()[-1]] for line in lines]

    with engine(data, env=env) as ui:
        ui.call("project.add", str(root))
        ui.eval(
            "from rig.std import agent as _agent; from rig import trust as _trust; "
            "from pathlib import Path as _Path; ed.options.agent_worktree = 'never'; "
            f"_trust.agree('trusted-agents.json', 'agents', _Path({str(root)!r}), 'kit', 'yes')"
        )
        for count in (1, 2, 3):
            ui.call("agent.new", "kit")
            wait_for(
                lambda count=count: (
                    value(ui, "[s.state for s in _agent.sessions()]") == ["idle"] * count
                ),
                "the agent to start",
            )
        # Each line gets a note, which tells the sessions apart afterwards.
        ui.call("agent.list")
        for note in ("one", "two", "three"):
            ui.call("agent.board_note", note)
            ui.keys("n")
        # The third is moved to the top, the first gets a group, and the
        # second is pinned.
        ui.keys("p", "M-<up>", "M-<up>", "n", "G", "4", "n", "*")
        ui.idle()
        assert marks(ui) == [["*", "two"], ["three"], ["4", "one"]]
        # The board took the place of the third conversation in its window.
        # `q` shows the conversation again: only one that is a tab is kept.
        ui.keys("q")
        stop(ui)
    index = str(saved(data)["frames"][0]["current"])
    found: dict[str, dict[str, Any]] = {}

    def walk(node: dict[str, Any]) -> None:
        for tab in node.get("tabs", []):
            if isinstance(tab[0], dict) and tab[0]["kind"] == "agent":
                state = tab[0]["state"]
                found[state.get("note", "")] = {
                    key: state[key] for key in ("place", "pin", "group") if key in state
                }
        for child in node.get("children", []):
            walk(child)

    walk(saved(data)["frames"][0]["arrangements"][index]["tree"])
    assert found == {
        "one": {"place": 1, "group": 4},
        "two": {"place": 2, "pin": True},
        "three": {"place": 0},
    }
    with engine(data, env=env) as ui:
        ui.eval("from rig.std import agent as _agent")
        # The sessions continue by themselves, and their lines are as they were.
        wait_for(
            lambda: value(ui, "[s.state for s in _agent.sessions()]") == ["idle"] * 3,
            "the sessions to continue",
        )
        ui.call("agent.list")
        assert marks(ui) == [["*", "two"], ["three"], ["4", "one"]]
        # A session that is started now goes to the end.
        ui.call("agent.new", "kit")
        wait_for(lambda: value(ui, "_agent.sessions()[-1].state") == "idle", "the agent to start")
        ui.call("agent.list")
        ui.idle()
        assert [line.split()[-1] for line in value(ui, board).splitlines()[2:]] == [
            "two",
            "three",
            "one",
            "idle",
        ]


def test_a_showing_tab_with_no_file_is_kept_when_tabs_are_over_the_limit(
    tmp_path: Path, tree: Path
) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        for name in ("one.txt", "two.txt", "three.txt"):
            ui.open(tree / "alpha" / name)
        ui.eval("_b = ed.buffers.new('*made up*'); _f.window.show(_b)")
        ui.eval("_b.locals['session_kind'] = 'made-up'; _b.locals['session_state'] = {'n': 1}")
        ui.eval("import rig.session as _sm; _sm.MAX_FILES = 2")
        # The tabs that are left out do not make the window forget which one shows.
        kept = value(ui, "ed.session.take()['frames'][0]['arrangements']['1']['tree']")
        assert [
            tab[0] if isinstance(tab[0], dict) else Path(tab[0]).name for tab in kept["tabs"]
        ] == [
            "three.txt",
            {"kind": "made-up", "state": {"n": 1}},
        ]
        assert (kept["active"], kept["active_at"]) == (None, 1)


def test_a_buffer_with_no_file_is_kept_if_it_says_what_it_is(tmp_path: Path, tree: Path) -> None:
    data = tmp_path / "data"
    with engine(data) as ui:
        ui.call("project.add", str(tree / "alpha"))
        ui.open(tree / "alpha" / "one.txt")
        ui.eval("_b = ed.buffers.new('*made up*'); _f.window.show(_b)")
        ui.eval("_f.schedule_update()")
        time.sleep(0.2)
        assert "made" not in (data / "session.json").read_text()
        # The state is a table, or a function that gives one when the session is taken.
        ui.eval(
            "_b.locals['session_kind'] = 'made-up'; _b.locals['session_state'] = lambda: {'n': 1}"
        )
        wait_for(lambda: "made-up" in (data / "session.json").read_text(), "it to be written")
        stop(ui)
    # A module registers the function that makes a buffer of the kind again.
    config = tmp_path / "config"
    config.mkdir()
    (config / "init.py").write_text(
        "from rig import ed, session\n\n\n"
        "def make(frame, state):\n"
        "    buffer = ed.buffers.new('*made again*', f'state {state[\"n\"]} in frame {frame.id}')\n"
        "    buffer.locals['session_kind'] = 'other'\n"
        "    buffer.locals['session_state'] = {}\n"
        "    return buffer\n\n\n"
        "session.register('made-up', make)\n"
    )
    with engine(data, env={"RIG_CONFIG_DIR": str(config)}) as ui:
        # It is a tab of the window that it was a tab of, and it is the one that shows.
        assert value(ui, "[[b.name for b in w.tabs] for w in _f.windows()]") == [
            ["one.txt", "*made again*"]
        ]
        assert value(ui, "_f.window.buffer.text") == f"state 1 in frame {ui.frame_id}"
        wait_for(lambda: '"other"' in (data / "session.json").read_text(), "it to be written")
        stop(ui)
    with engine(data) as ui:
        # Nothing has registered that kind: the window shows the file that was its other tab.
        assert value(ui, "[w.buffer.name for w in _f.windows()]") == ["one.txt"]
        assert value(ui, "[b.name for b in ed.buffers if 'made' in b.name]") == []
