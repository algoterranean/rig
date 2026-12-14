"""The workbench, as the engine describes it to a frontend (WORKSPACE.md, stage W-2)."""

from __future__ import annotations

import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import test_agent as kit

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=14, cols=70, attach=WORKBENCH) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


def pn(workspace: dict[str, Any]) -> str:
    """A project's name; "meta" for the default one, which is called by its
    directory, and that is a different one of the test's own each run."""
    return "meta" if workspace["meta"] else workspace["name"]


def texts(items: list[dict[str, Any]]) -> list[str]:
    return [item["text"] for item in items]


def shown(ui: HeadlessUI) -> dict[str, bool]:
    return {name: region["shown"] for name, region in ui.model.regions.items()}


def test_a_frontend_that_draws_the_workbench_is_told_what_is_in_it(ui: HeadlessUI) -> None:
    assert shown(ui) == {
        "meta": True, "project": True, "details": True, "options": False, "status": True,
        "bottom": False,
    }  # fmt: skip
    assert ui.model.regions["project"]["width"] == 11.0 and "width" not in ui.model.regions["meta"]
    assert len(ui.model.workspaces) == 1
    meta = ui.model.workspaces[0]
    # It is called by its directory (`~/.rig`, but for the test's own).
    assert meta["name"] == meta["root"] == value(ui, "str(ed.workspaces.meta.root)")
    assert (meta["meta"], meta["current"], meta["unsaved"]) == (True, True, 0)
    assert Path(meta["root"]).name == "meta" and meta["folders"] == []
    # The editor's own buffers are listed under it.
    assert [(b["name"], b["active"]) for b in meta["buffers"]] == [
        ("*scratch*", True), ("*messages*", False),
    ]  # fmt: skip
    left, right = ui.model.status
    assert texts(left) == [meta["name"]] and left[0]["command"] == "project.switch"
    # `*scratch*` is Python: after its mode is the tree-sitter item, as text here.
    assert texts(right) == ["Ln 1, Col 1", "Python", "TS", "UTF-8", "LF"]
    assert right[0]["command"] == "goto_line"


def test_one_that_does_not_is_told_none_of_it() -> None:
    with running_engine() as path, HeadlessUI(path, rows=10, cols=60) as plain:
        assert plain.model.regions == {} and plain.model.workspaces == []
        assert plain.model.status == ([], [])
        plain.keys("M-x")
        plain.type("view.toggle_details_sidebar")
        plain.keys("<return>")
        assert plain.message == "This frontend draws no sidebars or bars"


def test_regions_are_shown_hidden_and_resized_by_commands_and_by_the_frontend(
    ui: HeadlessUI,
) -> None:
    ui.keys("s-b")
    assert shown(ui)["details"] is False and ui.message == "The details sidebar is hidden"
    ui.call("view.toggle_options_sidebar")
    assert shown(ui)["options"] is True
    # The frontend reports what the user dragged or clicked.
    ui.client.notify("ui.region", "project", None, 14.256)
    ui.client.notify("ui.region", "details", True, None)
    ui.client.notify("ui.region", "options", None, 500)
    ui.client.notify("ui.region", "no-such-region", True, 3)
    ui.idle()
    regions = ui.model.regions
    assert (regions["project"]["width"], regions["details"]["shown"]) == (14.26, True)
    assert regions["options"]["width"] == 60.0  # kept within reason
    ui.call("view.toggle_workbench")
    assert not any(v for name, v in shown(ui).items()) and ui.message == "Only the text is shown"
    ui.call("view.toggle_workbench")
    assert shown(ui) == {
        "meta": True, "project": True, "details": True, "options": False, "status": True,
        "bottom": False,
    }  # fmt: skip
    assert ui.model.regions["project"]["width"] == 14.26  # a width is kept while hidden


def test_the_bottom_panel_has_a_toggle_too(ui: HeadlessUI) -> None:
    ui.keys("M-x")
    ui.type("view.toggle_bottom_panel")
    ui.keys("<return>")
    assert ui.message == "There is nothing in the bottom panel"
    ui.eval("ed.show(ed.buffers.get('*messages*'), 'messages')")
    assert shown(ui)["bottom"] is True
    ui.call("view.toggle_bottom_panel")
    assert shown(ui)["bottom"] is False
    ui.call("view.toggle_bottom_panel")
    assert shown(ui)["bottom"] is True


def test_the_project_list_follows_what_happens(ui: HeadlessUI, tmp_path: Path) -> None:
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    for root in (alpha, beta):
        root.mkdir()
        (root / "file.txt").write_text("x\n")
    ui.call("project.add", str(alpha))
    ui.call("project.add", str(beta))
    listed = [(pn(w), w["current"], w["unsaved"]) for w in ui.model.workspaces]
    assert listed == [("meta", False, 0), ("alpha", False, 0), ("beta", True, 0)]  # meta is first
    assert ui.model.workspaces[1]["root"] == str(alpha.resolve())
    assert ui.model.title == "beta - Rig"
    # A click in the sidebar is the command, given the project's id.
    ui.call("project.switch", ui.model.workspaces[1]["id"])
    assert [w["current"] for w in ui.model.workspaces] == [False, True, False]
    assert texts(ui.model.status[0])[0] == "alpha"
    ui.open(alpha / "file.txt")
    ui.type("unsaved")
    assert ui.model.workspaces[1]["unsaved"] == 1
    ui.call("project.switch", "beta")
    assert [(w["name"], w["unsaved"]) for w in ui.model.workspaces][1] == ("alpha", 1)
    ui.call("project.switch", "alpha")
    ui.keys("C-x", "C-s")
    assert ui.model.workspaces[1]["unsaved"] == 0
    # Renamed and removed from the sidebar's menu, by id.  A project that is
    # renamed takes its place among the others by its new name.
    ident = ui.model.workspaces[2]["id"]
    ui.call("project.rename", ident, "aardvark")
    assert [pn(w) for w in ui.model.workspaces] == ["meta", "aardvark", "alpha"]
    ui.call("project.remove", ident)
    assert [pn(w) for w in ui.model.workspaces] == ["meta", "alpha"]
    ui.call("project.next")
    assert ui.model.title == "Rig"


def test_the_projects_are_listed_by_name_after_the_default_one(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    # (WORKSPACE 5.3.)  Whatever the order in which they were added, and
    # whatever the case of their names.
    for name in ("rig", "pnp", "Endures", "aardvark"):
        (tmp_path / name).mkdir()
        ui.call("project.add", str(tmp_path / name))
    assert [pn(w) for w in ui.model.workspaces] == ["meta", "aardvark", "Endures", "pnp", "rig"]
    # The default project stays first, though its name, `~/.rig`, comes after
    # a letter's; `project.next` and `project.switch` go by the same order.
    assert value(ui, "[w.name for w in ed.workspaces][1:]") == ["aardvark", "Endures", "pnp", "rig"]
    ui.call("project.switch", "pnp")
    ui.call("project.next")
    assert texts(ui.model.status[0])[0] == "rig"
    # There is no order of one's own to put a project in.
    assert value(ui, "__import__('rig.commands').commands.lookup('project.move')") is None


def test_the_status_bar_describes_the_frame_and_the_focused_window(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    try:
        subprocess.run(
            ["git", "init", "-q", "-b", "trunk", str(repo)], check=True, capture_output=True
        )
    except OSError, subprocess.CalledProcessError:
        pytest.skip("no git that can make a repository here")
    (repo / "notes.txt").write_bytes(b"one\r\ntwo\r\nthree\r\n")
    ui.call("project.add", str(repo))
    ui.open(repo / "notes.txt")
    left, right = ui.model.status
    assert texts(left) == ["repo", "⎇ trunk"]
    assert texts(right) == ["Ln 1, Col 1", "Text", "UTF-8", "CRLF"]
    ui.keys("<down>", "C-f", "C-f")
    assert texts(ui.model.status[1])[0] == "Ln 2, Col 3"
    ui.keys("C-M-n")  # a second cursor
    assert texts(ui.model.status[1])[:2] == ["Ln 3, Col 3", "2 selections"]
    ui.keys("C-g")
    # The right-hand part stays the window's while a prompt has the keyboard.
    ui.keys("M-x")
    assert texts(ui.model.status[1])[0].startswith("Ln ")
    ui.keys("C-g")
    # A task that is running is named, with what it is doing.
    ui.eval(
        "async def _long():\n    await asyncio.sleep(30)\n"
        "_t = ed.start_task(_long(), name='indexing'); _t.progress = 'half way'"
    )
    ui.eval("ed.update_frames()")
    assert "⟳ indexing: half way" in texts(ui.model.status[0])
    # The task of a session with an agent lasts as long as its conversation
    # (doc/ACP.md 9.2): it is the editor's own business, and is not named.
    ui.eval("_a = ed.start_task(_long(), name='agent claude'); ed.update_frames()")
    assert not any("agent claude" in text for text in texts(ui.model.status[0]))
    ui.eval("_a.cancel(); _t.cancel()")
    deadline = time.monotonic() + 5
    while "⟳ indexing: half way" in texts(ui.model.status[0]):
        assert time.monotonic() < deadline
        ui.idle()
        time.sleep(0.02)


def test_the_status_bar_has_the_sessions_with_agents(ui: HeadlessUI) -> None:
    """One item for each session that is not idle, while there are at most
    two of them in all projects and all are in the frame's project
    (doc/ACP.md 9.1 and 13).  Otherwise one item counts the sessions of all
    projects (doc/SUPERVISION.md 5)."""
    # A stand-in for a session: `done` is idle with a turn that nobody has
    # looked at, and `form` is working while a form is filled in for its agent.
    # `asked` is idle while a form is filled in, and `yolo` is working in a
    # mode in which its agent does not ask before it acts.
    stands = {
        "done": ("idle", "finished"),
        "form": ("working", "blocked"),
        "asked": ("idle", "blocked"),
        "yolo": ("working", None),
    }
    ui.eval(
        "from types import SimpleNamespace as _ns\n"
        "from rig.agent.attention import Waits as _Waits\n"
        "_other = _ns(name='elsewhere', id=-1)"
    )

    def sessions(*states: str, elsewhere: tuple[str, ...] = ()) -> None:
        made: list[str] = []
        for number, name in enumerate((*states, *elsewhere), 1):
            state, kind = stands.get(name, (name, None))
            waits = f"_Waits({kind!r}, 1.0)" if kind else "None"
            project = "_f.workspace" if number <= len(states) else "_other"
            made.append(
                f"_ns(label='kit<{number}>', title='Kit', state={state!r}, buffer=None, "
                f"workspace={project}, unguarded={name == 'yolo'}, waits=lambda: {waits})"
            )
        ui.eval(f"ed.kept['agent sessions'] = [{', '.join(made)}]\ned.update_frames()")
        ui.idle()

    def left() -> list[str]:
        return texts(ui.model.status[0])

    name = left()[0]
    # What each state says.  A session that is idle or has ended says nothing.
    sessions("starting", "idle", "ended", "signed_out")
    assert left() == [name, "◆ kit<1>: starting", "◆ kit<4>: sign in"]
    sessions("working", "asking")
    assert left() == [name, "◆ kit<1>: working", "◆ kit<2>: needs you"]
    sessions("failed", "done")
    assert left() == [name, "◆ kit<1>: stopped", "◆ kit<2>: done"]
    sessions("form", "asked")
    assert left() == [name, "◆ kit<1>: needs you", "◆ kit<2>: needs you"]
    sessions("form")
    # An item is a link to its conversation: the engine keeps what a click runs.
    item = ui.model.status[0][1]
    assert (item["command"], item["args"]) == ("agent.show", ["kit<1>"])
    assert "face" not in item
    # A third session that is not idle is one too many for items: one item
    # counts them, and a count that is zero is left out.
    sessions("working", "asking", "idle", "working")
    assert left() == [name, "◆ 1 needs you · 2 working"]
    sessions("starting", "signed_out", "idle", "working", "asking", "ended", "failed", "done")
    assert left() == [name, "◆ 3 need you · 1 done · 2 working"]
    sessions("form", "done", "done", "asked")
    assert left() == [name, "◆ 2 need you · 2 done"]
    # A click on it lists the sessions of all projects.
    item = ui.model.status[0][1]
    assert item["command"] == "agent.list" and not item.get("args")
    assert "face" not in item
    # An agent that will not ask before it acts says so on its own item, and
    # on the item that counts it.
    sessions("yolo")
    item = ui.model.status[0][1]
    assert (item["text"], item["face"]) == ("◆ kit<1>: working · no approvals", "agent-unguarded")
    sessions("working", "asking", elsewhere=("yolo",))
    item = ui.model.status[0][1]
    assert item["text"] == "◆ 1 needs you · 2 working · no approvals"
    assert item["face"] == "agent-unguarded"
    # So does one session of another project that is not idle, whatever
    # this project has.  An idle one elsewhere changes nothing.
    sessions(elsewhere=("working",))
    assert left() == [name, "◆ 1 working"]
    sessions("asking", elsewhere=("done",))
    assert left() == [name, "◆ 1 needs you · 1 done"]
    sessions("asking", "working", elsewhere=("idle", "ended"))
    assert left() == [name, "◆ kit<1>: needs you", "◆ kit<2>: working"]
    # The items at the left share a limit of five, and a task comes after the sessions.
    ui.eval(
        "async def _long():\n    await asyncio.sleep(30)\n"
        "_t = ed.start_task(_long(), name='indexing')"
    )
    sessions("working")
    assert left() == [name, "◆ kit<1>: working", "⟳ indexing"]
    ui.eval("ed.kept['agent sessions'] = []; _t.cancel()")


def waiting(ui: HeadlessUI) -> dict[str, int]:
    """How many sessions of each project wait, as the frontend was told."""
    ui.idle()
    return {pn(workspace): workspace["waiting"] for workspace in ui.model.workspaces}


def test_each_project_says_how_many_of_its_sessions_wait(ui: HeadlessUI, tmp_path: Path) -> None:
    """The count of the project sidebar (doc/SUPERVISION.md 8): the sessions
    of the project that are in the queue, of both kinds."""
    for name in ("alpha", "beta"):
        (tmp_path / name).mkdir()
        ui.call("project.add", str(tmp_path / name))
    # The field is there for every project, with no session anywhere.
    assert waiting(ui) == {"meta": 0, "alpha": 0, "beta": 0}
    ui.eval(
        "from types import SimpleNamespace as _ns\n"
        "from rig.agent.attention import Waits as _Waits\n"
        "_p = {w.name: w for w in ed.workspaces}\n"
        "def _s(project, kind, state='idle'):\n"
        "    waits = _Waits(kind, 1.0) if kind else None\n"
        "    return _ns(label='kit', title='Kit', state=state, buffer=None, unguarded=False,\n"
        "               workspace=_p.get(project), waits=lambda: waits)"
    )

    def sessions(conversations: list[tuple[str, str | None]], terminals: str = "") -> None:
        made = ", ".join(f"_s({project!r}, {kind!r})" for project, kind in conversations)
        ui.eval(
            f"ed.kept['agent sessions'] = [{made}]\n"
            f"ed.kept['agent hook server'] = _ns(sessions=dict(enumerate([{terminals}])))\n"
            "ed.update_frames()"
        )

    # A session that is blocked and one that is finished both wait, and one
    # that works or is idle does not.  Each counts for its own project, the
    # one on screen or not.
    sessions([("alpha", "blocked"), ("alpha", "finished"), ("alpha", None), ("beta", "blocked")])
    assert waiting(ui) == {"meta": 0, "alpha": 2, "beta": 1}
    assert [pn(w) for w in ui.model.workspaces if w["current"]] == ["beta"]
    # A terminal session is in the queue too.  One that was started in no
    # project counts for none.
    sessions(
        [("alpha", "finished")],
        "_s('beta', 'blocked', 'asking'), _s('beta', 'finished', 'done'), "
        "_s('beta', None, 'working'), _s(None, 'blocked', 'asking')",
    )
    assert waiting(ui) == {"meta": 0, "alpha": 1, "beta": 2}
    # The frontend is told when a number changes, and when the last goes.
    sessions([("alpha", None)])
    assert waiting(ui) == {"meta": 0, "alpha": 0, "beta": 0}
    ui.eval("del ed.kept['agent hook server']; ed.kept['agent sessions'] = []")


def test_the_count_of_a_project_follows_its_sessions(tmp_path: Path) -> None:
    """A scripted session asks, is answered, and ends a turn that nobody
    sees: the count of its project changes each time (doc/SUPERVISION.md 8)."""
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh"}
    alpha, beta = kit.make_project(tmp_path, "alpha"), kit.make_project(tmp_path, "beta")
    with (
        running_engine(env=env) as path,
        HeadlessUI(path, rows=24, cols=90, attach=WORKBENCH) as ui,
    ):
        kit.prepare(ui)
        ui.eval("ed.options.agent_worktree = 'never'")
        ui.call("project.add", str(alpha))
        kit.start(ui, alpha)
        assert waiting(ui) == {"meta": 0, "alpha": 0}
        # Its agent asks for a permission: the session is blocked.
        kit.send(ui, "ask")
        kit.wait_for(ui, "asking")
        assert waiting(ui) == {"meta": 0, "alpha": 1}
        # The request is answered and the turn ends on screen: it waits no longer.
        kit.in_conversation(ui)
        ui.keys("a")
        kit.wait_for(ui, "idle")
        assert waiting(ui) == {"meta": 0, "alpha": 0}
        # A turn that ends while another project is on screen was not seen.
        ui.call("project.add", str(beta))
        assert waiting(ui) == {"meta": 0, "alpha": 0, "beta": 0}
        kit.send_from(ui, "say done")
        kit.until(ui, lambda: waiting(ui) == {"meta": 0, "alpha": 1, "beta": 0})
        assert [pn(w) for w in ui.model.workspaces if w["current"]] == ["beta"]
        # Going to the project shows the conversation, which is looking at it.
        ui.call("project.switch", "alpha")
        kit.until(ui, lambda: waiting(ui) == {"meta": 0, "alpha": 0, "beta": 0})


def test_a_new_window_starts_plain_when_the_option_says_so(ui: HeadlessUI) -> None:
    ui.eval("ed.options.workbench = False")
    path, token = value(ui, "(str(ed.listen_path), ed.listen_token)")
    with HeadlessUI(path, rows=10, cols=60, attach=WORKBENCH, token=token) as second:
        assert not any(region["shown"] for region in second.model.regions.values())
        second.call("view.toggle_status_bar")
        assert second.model.regions["status"]["shown"] is True
        second.client.notify("ui.detach")
    assert shown(ui)["meta"] is True  # the window that was open is as it was


def test_everything_is_sent_again_after_a_resync(ui: HeadlessUI, tmp_path: Path) -> None:
    (tmp_path / "alpha").mkdir()
    ui.call("project.add", str(tmp_path / "alpha"))
    before = (ui.model.regions, ui.model.workspaces, ui.model.status)
    ui.model.regions, ui.model.workspaces, ui.model.status = {}, [], ([], [])
    ui.client.call("ui.resync")
    ui.idle()
    assert (ui.model.regions, ui.model.workspaces, ui.model.status) == before


def test_the_bar_describes_the_view_with_the_keyboard_and_a_click_acts_there(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    (tmp_path / "long.txt").write_text("".join(f"line {i}\n" for i in range(1, 41)))
    ui.open(tmp_path / "long.txt")
    ui.eval("ed.show(ed.buffers.get('*messages*'), 'messages', focus=True)")
    ui.eval("ed.frame.focus.selections.set([(0, 0)])")
    # A panel has the keyboard: the bar is about the panel's buffer.
    assert value(ui, "ed.frame.focus.buffer.name") == "*messages*"
    assert texts(ui.model.status[1])[0] == "Ln 1, Col 1"
    ui.eval("_f.focus_view(_f.window); _f.window.selections.set([(12, 12)])")
    assert texts(ui.model.status[1])[0] == "Ln 2, Col 6"
    # A prompt has it: the bar stays the window's, and a click on the
    # position asks about that window, not the prompt.
    ui.keys("M-x")
    assert texts(ui.model.status[1])[0] == "Ln 2, Col 6"
    ui.client.notify("ui.status", "right", 0)
    ui.idle()
    assert ui.prompt == "Go to line: "
    ui.type("30")
    ui.keys("<return>")
    assert value(ui, "(_f.window.buffer.name, _f.window.buffer.line_of(_f.window.cursor.pos))") == (
        "long.txt", 30,
    )  # fmt: skip
    # The question that was open before the click was given up, not left behind.
    assert ui.prompt is None and value(ui, "_f.focus is _f.window") is True
    # Which item, not which command: one that is not there, or has none, does nothing.
    for side, index in (("right", 99), ("right", 2), ("left", -1), ("nowhere", 0)):
        ui.client.notify("ui.status", side, index)
    ui.idle()
    assert ui.prompt is None


def tree_item(ui: HeadlessUI) -> dict[str, Any] | None:
    ui.idle()
    found = [item for item in ui.model.status[1] if item.get("icon") == "tree-sitter"]
    return found[0] if found else None


def test_a_buffer_of_code_has_a_tree_sitter_item_in_the_status_bar(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    for name in ("notes.txt", "setup.ini", "code.py"):
        (tmp_path / name).write_text("x = 1\n")
    # Text that is not code has no such item.
    ui.open(tmp_path / "notes.txt")
    assert tree_item(ui) is None
    # Code in a mode that names no grammar: the item is there, off, and is
    # not a button, since there is nothing to turn on.
    ui.open(tmp_path / "setup.ini")
    item = tree_item(ui)
    assert item == {
        "text": "TS",
        "title": "Tree-sitter: not available (its mode has no grammar)",
        "icon": "tree-sitter",
        "on": False,
    }
    assert texts(ui.model.status[1])[-4:-2] == ["INI", "TS"]  # it follows the mode
    ui.client.notify("ui.status", "right", ui.model.status[1].index(item))
    ui.idle()
    assert value(ui, "_f.window.buffer.option_values") == {}
    # A mode that names one, with the parser turned off: off, and a button.
    ui.eval("ed.options.tree_sitter = 'never'")
    ui.open(tmp_path / "code.py")
    item = tree_item(ui)
    assert item is not None
    assert (item["on"], item["command"]) == (False, "syntax.toggle_tree_sitter")
    assert item["title"] == (
        "Tree-sitter: off (the option tree_sitter is 'never'). Click to turn it on"
    )

    def click() -> None:
        found = tree_item(ui)
        assert found is not None
        ui.client.notify("ui.status", "right", ui.model.status[1].index(found))
        ui.idle()

    # A click turns it on for this buffer alone.
    click()
    ui.eval("from rig.syntax import tree as _tm")
    kept = "auto"
    if value(ui, "_tm.why_not('auto') is not None"):
        # On a Python whose lock is off, loading the parser would turn it on
        # again for the whole editor: that is asked, and "no" loads nothing.
        assert ui.prompt is not None and ui.prompt.startswith("Loading tree-sitter turns")
        ui.type("n")
        assert ui.message == "Tree-sitter was not loaded"
        item = tree_item(ui)
        assert item is not None and item["on"] is False and "command" in item
        assert "global interpreter lock" in item["title"]
        assert value(ui, "'tree_sitter' in __import__('sys').modules") is False
        click()
        ui.type("y")
        kept = "always"
    assert ui.prompt is None
    assert value(ui, "_f.window.buffer.option_values") == {"tree_sitter": kept}
    loaded = value(ui, "_f.window.buffer.syntax.tree is not None")
    item = tree_item(ui)
    assert item is not None and item["on"] is loaded
    # On or off, it stays a button: a parser that did not load may be tried again.
    assert item["command"] == "syntax.toggle_tree_sitter"
    if loaded:
        assert item["title"] == "Tree-sitter: on. Click to use the mode's syntax table"
        click()
        item = tree_item(ui)
        assert item is not None and item["on"] is False
        assert value(ui, "_f.window.buffer.option_values") == {"tree_sitter": "never"}


def test_a_parser_loaded_for_a_grammar_that_fails_still_serves_the_other_buffers(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    ui.eval("from rig.syntax import tree as _tm")
    if not value(ui, "_tm.why_not('auto') is not None"):
        pytest.skip("needs a Python whose lock is off, where the parser waits to be asked for")
    # Without the binding, loading fails before any grammar is asked for, and
    # the message is that of the import.
    if value(ui, "__import__('importlib.util').util.find_spec('tree_sitter') is None"):
        pytest.skip("tree-sitter is not installed")
    (tmp_path / "code.py").write_text("import os\n")
    (tmp_path / "data.json").write_text("{}\n")
    ui.open(tmp_path / "code.py")
    ui.eval("_py = _f.window.buffer")
    assert value(ui, "_py.syntax.tree is None")  # waiting on the lock
    # JSON's grammar is not to be had, whatever is installed here.
    ui.eval(
        "_real = _tm._language_handle\n"
        "def _no_json(grammar):\n"
        "    if grammar == 'json':\n"
        "        raise LookupError('its grammar is not built')\n"
        "    return _real(grammar)\n"
        "_tm._language_handle = _no_json"
    )
    ui.open(tmp_path / "data.json")
    item = tree_item(ui)
    assert item is not None
    ui.client.notify("ui.status", "right", ui.model.status[1].index(item))
    ui.idle()
    assert ui.prompt is not None and ui.prompt.startswith("Loading tree-sitter turns")
    ui.type("y")
    assert ui.message == "No parse tree for json: LookupError: its grammar is not built"
    if not value(ui, "'tree_sitter' in __import__('sys').modules"):
        pytest.skip("tree-sitter is not installed")
    # The parser is loaded and the lock is back: the Python buffer has no
    # reason left to do without its tree, and looked again.
    state, why = value(ui, "_py.syntax.tree_state()")
    assert state == "on" or "global interpreter lock" not in why


def test_a_click_on_the_bar_gives_up_a_search_in_a_place_of_its_own(tmp_path: Path) -> None:
    """A box in a named place is not among the frame's prompts; it is given
    up all the same, or it would stay open with the keyboard elsewhere."""
    (tmp_path / "long.txt").write_text("".join(f"line {i}\n" for i in range(1, 41)))
    attach = {**WORKBENCH, "places": ["search"]}
    with running_engine() as path, HeadlessUI(path, rows=14, cols=70, attach=attach) as ui:
        ui.eval(f"_f = ed.frames[{ui.frame_id}]")
        ui.open(tmp_path / "long.txt")
        ui.keys("C-s")
        ui.type("line")
        assert ui.prompt is None and len(ui.model.minibuffers) == 1
        assert value(ui, "[m.host[0] for m in _f.minibuffers.values()]") == ["place"]
        ui.client.notify("ui.status", "right", 0)
        ui.idle()
        # The search has gone; the only question open is the one the click asked.
        assert ui.prompt == "Go to line: "
        assert value(ui, "[m.host[0] for m in _f.minibuffers.values()]") == ["prompt"]
        ui.type("30")
        ui.keys("<return>")
        assert value(ui, "_f.window.buffer.line_of(_f.window.cursor.pos)") == 30
        assert ui.model.minibuffers == {} and value(ui, "_f.focus is _f.window") is True
        ui.type("x")  # the keyboard is the window's again
        assert value(ui, "_f.window.buffer.text.splitlines()[29]") == "xline 30"


def test_the_modeline_is_sent_as_items_each_in_a_face_of_its_own(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    """A frontend that draws the workbench sets the modeline out as it does
    its status bar: it is given a run for each thing said, with no padding."""
    file = tmp_path / "m.py"
    file.write_text("x = 1\ny = 2\n")
    ui.open(file)
    ui.keys("C-n", "C-f")
    # Not unless it is asked for: the status bar and the tab say what it would.
    assert ui.view.modeline is None
    ui.call("view.toggle_modeline")
    assert ui.message == "Modelines are shown"

    def items() -> list[tuple[str, str]]:
        names = value(ui, "{ed.faces.id_for(n): n for n in ('modeline-bar', 'modeline-name', "
                          "'modeline-dim', 'modeline-modified', 'modeline-alert')}")  # fmt: skip
        return [(run[1], names[run[2]]) for run in ui.view.modeline or []]

    assert items()[:3] == [
        ("m.py", "modeline-name"), ("Ln 2, Col 2", "modeline-bar"), ("Python", "modeline-dim"),
    ]  # fmt: skip
    assert all(text == text.strip() for text, _ in items())
    ui.type("z")
    assert items()[:2] == [("●", "modeline-modified"), ("m.py", "modeline-name")]
    ui.eval("ed.buffer.read_only = True")
    ui.keys("C-f")
    assert ("Read-only", "modeline-dim") in items()
    ui.call("view.toggle_modeline")
    assert ui.view.modeline is None  # and the frontend is told it has gone
    # A frontend that does not draw the workbench has the line it always had.
    with running_engine() as path, HeadlessUI(path, rows=14, cols=70) as plain:
        assert plain.modeline.startswith(" - *scratch*   L1 C0 ")


def test_each_project_lists_its_open_buffers_and_meta_the_editors_own(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    """The rows under each project in the project sidebar."""
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    for root in (alpha, beta):
        root.mkdir()
        for name in ("b.txt", "A.txt"):
            (root / name).write_text("x\n")
    stray = tmp_path / "stray.txt"
    stray.write_text("x\n")

    def rows() -> dict[str, list[tuple[str, bool, bool]]]:
        return {
            pn(w): [
                (b["name"], b["active"], b["modified"])
                for b in w["buffers"]
                if not b["name"].startswith("*")  # the editor's own are looked at below
            ]
            for w in ui.model.workspaces
        }

    ui.open(stray)  # a file in no project
    assert rows() == {"meta": [("stray.txt", True, False)]}
    assert ui.model.workspaces[0]["buffers"][-1]["path"] == str(stray.resolve())
    ui.call("project.add", str(alpha))
    ui.open(alpha / "b.txt")
    ui.open(alpha / "A.txt")
    ui.type("z")
    # In the order they were opened in; the one the window shows is marked.
    assert rows() == {
        "meta": [("stray.txt", False, False)],
        "alpha": [("b.txt", False, False), ("A.txt", True, True)],
    }
    assert [tab["title"] for tab in ui.view.info["tabs"]] == ["b.txt", "A.txt"]
    ui.call("tabs.move_left")
    # A window's tabs have an order of their own: the rows keep theirs.
    assert rows()["alpha"] == [("b.txt", False, False), ("A.txt", True, True)]
    assert [tab["title"] for tab in ui.view.info["tabs"]] == ["A.txt", "b.txt"]
    ui.call("project.add", str(beta))
    assert rows()["beta"] == [] and rows()["alpha"][1] == ("A.txt", False, True)
    # A click on a row: the buffer is shown, in its own project.
    ui.call("buffers.switch", "b.txt")
    assert value(ui, "(_f.workspace.name, _f.window.buffer.name)") == ("alpha", "b.txt")
    assert rows()["alpha"] == [("b.txt", True, False), ("A.txt", False, True)]
    # meta is always there, and always first, with or without a file in it;
    # and the editor's own buffers are always under it, whatever the frame shows.
    ui.eval("ed.buffers.kill(ed.buffers.get('stray.txt'))")
    assert list(rows()) == ["meta", "alpha", "beta"] and rows()["meta"] == []
    # Of those, one that holds nothing is not listed, unless it is on show
    # (doc/CONSISTENCY.md stage 3, Q3): `*scratch*` is empty, `*messages*` is not.

    def own() -> list[tuple[str, bool]]:
        ui.idle()
        return [(b["name"], b["active"]) for b in ui.model.workspaces[0]["buffers"]]

    assert value(ui, "len(ed.buffers.get('*scratch*'))") == 0
    assert own() == [("*messages*", False)]
    ui.call("buffers.switch", "*scratch*")  # shown where the frame is: no project is switched to
    assert value(ui, "(_f.workspace.name, _f.window.buffer.name)") == ("alpha", "*scratch*")
    assert own() == [("*scratch*", True), ("*messages*", False)]
    # It stays listed once it holds something, and goes again when it is emptied.
    ui.type("note")
    ui.call("buffers.switch", "b.txt")
    assert own() == [("*scratch*", False), ("*messages*", False)]
    ui.eval("_sb = ed.buffers.get('*scratch*'); _sb.delete(0, len(_sb))")
    assert own() == [("*messages*", False)]


# -- the outline in the options sidebar (WORKSPACE 5.6, ALG-38) -----------------------------------

OUTLINED = """\
import os


class Shape:
    def area(self):
        return 0

    def draw(self):
        pass


def main():
    return Shape()
"""


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


def outlined(ui: HeadlessUI) -> list[list[Any]]:
    ui.idle()
    outline = ui.model.outline
    return outline["symbols"] if outline is not None else []


def test_the_outline_is_sent_while_the_options_sidebar_is_shown(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "shapes.py"
    file.write_text(OUTLINED)
    ui.eval("ed.options.tree_sitter = 'never'")
    ui.open(file)
    assert ui.model.outline is None  # the sidebar is hidden at first, and nothing is worked out
    ui.call("view.toggle_options_sidebar")
    outline = ui.model.outline
    assert outline is not None
    assert outline["view"] == ui.view.id and outline["name"] == "shapes.py"
    # [name, kind, depth, first line, last line]
    assert outline["symbols"] == [
        ["Shape", "class", 0, 4, 9],
        ["area", "method", 1, 5, 6],
        ["draw", "method", 1, 8, 9],
        ["main", "function", 0, 12, 13],
    ]
    ui.call("view.toggle_options_sidebar")
    assert ui.model.outline is None


def test_the_outline_folds_under_its_heading_and_is_not_worked_out_while_it_is(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    # (WORKSPACE 5.6.)
    file = tmp_path / "shapes.py"
    file.write_text(OUTLINED)
    ui.eval("ed.options.tree_sitter = 'never'")
    ui.open(file)
    ui.call("view.toggle_options_sidebar")
    assert ui.model.regions["options"]["outline_folded"] is False
    assert ui.model.outline is not None
    ui.call("view.toggle_outline")
    assert ui.model.regions["options"] == {"shown": True, "width": 17.0, "outline_folded": True}
    assert ui.model.outline is None
    # Folded, an edit does not have the symbols read again.
    ui.eval(f"_v = ed.frames[{ui.frame_id}].window; _v.buffer.insert(0, 'def first(): pass\\n')")
    ui.idle()
    time.sleep(0.4)
    assert value(ui, "_v.buffer.locals['_outline'].stale") is True
    ui.call("view.toggle_outline")
    assert ui.model.regions["options"]["outline_folded"] is False
    assert outlined(ui)[0][0] == "first"
    # With the sidebar hidden, the command shows it with the outline unfolded,
    # and so does `view.focus_outline`.
    ui.call("view.toggle_outline")
    ui.call("view.toggle_options_sidebar")
    ui.call("view.toggle_outline")
    assert ui.model.regions["options"]["shown"] is True
    assert ui.model.regions["options"]["outline_folded"] is False
    ui.call("view.toggle_outline")
    ui.call("view.focus_outline")
    assert ui.model.regions["options"]["outline_folded"] is False


def test_the_rows_at_the_top_of_the_outline_are_folded_by_the_frontend(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    # Which rows are folded is the frontend's own (WORKSPACE 5.6): the command
    # tells it, and shows the outline first.
    file = tmp_path / "shapes.py"
    file.write_text(OUTLINED)
    ui.open(file)
    ui.call("view.toggle_options_sidebar")
    ui.call("view.toggle_outline")
    ui.call("view.toggle_options_sidebar")
    ui.call("view.fold_outline_rows")
    wait_for(lambda: ui.outline_rows_folded == 1)
    assert ui.model.regions["options"]["shown"] is True
    assert ui.model.regions["options"]["outline_folded"] is False


def test_the_outline_follows_the_window_and_is_read_again_after_a_pause(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "shapes.py"
    file.write_text(OUTLINED)
    notes = tmp_path / "notes.md"
    notes.write_text("# One\n\ntext\n\n## Two\n\nmore\n")
    ui.eval("ed.options.tree_sitter = 'never'")
    ui.call("view.toggle_options_sidebar")
    ui.open(file)
    assert [row[0] for row in outlined(ui)] == ["Shape", "area", "draw", "main"]
    ui.open(notes)
    assert outlined(ui) == [["One", "heading", 0, 1, 7], ["Two", "heading", 1, 5, 7]]
    ui.keys("C-x", "b")
    ui.type("shapes.py")
    ui.keys("<return>")
    assert [row[0] for row in outlined(ui)] == ["Shape", "area", "draw", "main"]
    # Something typed: the outline is as it was until the typing has paused.
    ui.keys("M->")
    ui.type("def last(): pass")
    wait_for(lambda: [row[0] for row in outlined(ui)][-1] == "last", "reading the symbols again")
    assert outlined(ui)[-1] == ["last", "function", 0, 14, 14]
    # A buffer with no symbols has an outline with none.
    ui.keys("C-x", "b")
    ui.type("*scratch*")
    ui.keys("<return>")
    assert ui.model.outline is not None and ui.model.outline["symbols"] == []


def test_choosing_a_row_of_the_outline_goes_to_the_symbol(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "shapes.py"
    file.write_text(OUTLINED)
    ui.eval("ed.options.tree_sitter = 'never'")
    ui.open(file)
    ui.call("view.toggle_options_sidebar")
    ui.eval(f"_w = ed.frames[{ui.frame_id}].window")
    ui.client.notify("ui.outline", 2, "draw")
    ui.idle()
    assert ui.cursors() == [(8, 8)]  # on the name
    ui.keys("M-,")
    assert ui.cursors() == [(1, 0)]  # the place that was left is in the jump list
    # The text has changed since the outline was sent, and the symbols have
    # not been read again: the row is found by what it reads.
    ui.eval("_w.buffer.insert(0, 'def first(): pass\\n\\n')")
    ui.client.notify("ui.outline", 3, "main")
    ui.idle()
    assert ui.cursors() == [(14, 4)]
    # A row that is no longer there goes nowhere.
    ui.client.notify("ui.outline", 9, "gone")
    ui.idle()
    assert ui.cursors() == [(14, 4)]


def test_a_frontend_that_draws_no_workbench_is_sent_no_outline(tmp_path: Path) -> None:
    with running_engine() as path, HeadlessUI(path, rows=10, cols=60) as plain:
        plain.call("view.focus_outline")
        assert "draws no sidebars" in plain.message
        assert plain.model.outline is None
