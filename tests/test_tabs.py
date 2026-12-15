"""Editor tabs (WORKSPACE.md section 7): a window's tabs are the buffers of
its project that were shown in it, in an order of its own.  A buffer is a tab
of the windows that showed it, not of every window of the project."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.client import RemoteError
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=14, cols=70, attach=WORKBENCH) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


@pytest.fixture
def files(ui: HeadlessUI, tmp_path: Path) -> list[Path]:
    """Four files in a project, which is the one showing."""
    root = tmp_path / "proj"
    root.mkdir()
    made: list[Path] = []
    for name in ("a.txt", "b.txt", "c.txt", "d.txt"):
        file = root / name
        file.write_text(f"{name}\n")
        made.append(file)
    ui.call("project.add", str(root))
    return made


def tabs(ui: HeadlessUI, window: int = 0) -> list[str]:
    """The window's tabs as the engine has them, the one showing in brackets."""
    return value(
        ui,
        f"[(f'[{{b.name}}]' if b is w.buffer else b.name) "
        f"for w in [_f.windows()[{window}]] for b in w.tabs]",
    )


def sent(ui: HeadlessUI) -> list[dict[str, Any]]:
    """The tabs of the focused window as the frontend was told."""
    return ui.view.info["tabs"]


def sidebar(ui: HeadlessUI, project: str = "proj") -> list[str]:
    """The rows under a project in the project sidebar, as the frontend was told."""
    found = next(w for w in ui.model.workspaces if w["name"] == project)
    return [(f"[{b['name']}]" if b["active"] else b["name"]) for b in found["buffers"]]


def test_a_windows_tabs_are_its_projects_open_buffers(ui: HeadlessUI, files: list[Path]) -> None:
    # Nothing of the project's is open: the window shows the scratch buffer,
    # which is not the project's, and that is its one tab.
    assert tabs(ui) == ["[*scratch*]"] and sidebar(ui) == []
    for file in files[:3]:
        ui.open(file)
    assert tabs(ui) == ["a.txt", "b.txt", "[c.txt]"]
    assert sidebar(ui) == tabs(ui)  # the same list, in the same order
    ui.open(files[0])  # shown again: the same tab, in the same place
    assert tabs(ui) == ["[a.txt]", "b.txt", "c.txt"] and sidebar(ui) == tabs(ui)
    assert sent(ui) == [
        {
            "title": "a.txt",
            "name": "a.txt",
            "modified": False,
            "active": True,
            "path": str(files[0].resolve()),
        },
        {
            "title": "b.txt",
            "name": "b.txt",
            "modified": False,
            "active": False,
            "path": str(files[1].resolve()),
        },
        {
            "title": "c.txt",
            "name": "c.txt",
            "modified": False,
            "active": False,
            "path": str(files[2].resolve()),
        },
    ]
    ui.type("x")
    assert [tab["modified"] for tab in sent(ui)] == [True, False, False]
    ui.keys("C-x", "C-s")
    assert [tab["modified"] for tab in sent(ui)] == [False, False, False]
    # A buffer opened by a program, and shown nowhere, is a tab all the same:
    # of the window with the keyboard.
    ui.eval(f"ed.buffers.visit({str(files[3])!r})")
    assert tabs(ui) == ["[a.txt]", "b.txt", "c.txt", "d.txt"] and sidebar(ui) == tabs(ui)


def test_a_buffer_is_a_tab_of_the_windows_that_showed_it(ui: HeadlessUI, files: list[Path]) -> None:
    ui.open(files[0])
    ui.open(files[1])
    ui.keys("C-x", "3")
    # A window split off another has one tab: the buffer it shows, which is
    # a tab of both (the owner's decision, WORKSPACE 7).
    assert tabs(ui, 0) == ["a.txt", "[b.txt]"] and tabs(ui, 1) == ["[b.txt]"]
    ui.open(files[2])  # in the new window, which has the keyboard: a tab of it alone
    assert tabs(ui, 0) == ["a.txt", "[b.txt]"] and tabs(ui, 1) == ["b.txt", "[c.txt]"]
    # The sidebar lists every buffer of the project, and marks the one the
    # window with the keyboard is showing.
    assert sidebar(ui) == ["a.txt", "b.txt", "[c.txt]"]
    ui.open(files[0])  # a tab of the other window, shown here: now a tab of both
    assert tabs(ui, 0) == ["a.txt", "[b.txt]"] and tabs(ui, 1) == ["b.txt", "c.txt", "[a.txt]"]
    ui.keys("C-x", "o")
    assert sidebar(ui) == ["a.txt", "[b.txt]", "c.txt"]
    # One opened by a program goes to the window with the keyboard alone.
    ui.eval(f"ed.buffers.visit({str(files[3])!r})")
    assert tabs(ui, 0) == ["a.txt", "[b.txt]", "d.txt"]
    assert tabs(ui, 1) == ["b.txt", "c.txt", "[a.txt]"]
    # A window that goes gives the tabs that no other window has to the one
    # with the keyboard, so that every open buffer is a tab somewhere.
    ui.eval("_f.delete_window(_f.windows()[0])")
    assert tabs(ui, 0) == ["b.txt", "c.txt", "[a.txt]", "d.txt"]


def test_one_of_the_editors_own_buffers_shown_in_a_project_comes_last(
    ui: HeadlessUI, files: list[Path]
) -> None:
    ui.open(files[0])
    ui.call("buffers.switch", "*scratch*")  # no project's: shown where the frame is
    assert tabs(ui) == ["a.txt", "[*scratch*]"]
    assert "path" not in sent(ui)[1]
    assert sidebar(ui) == ["a.txt"]  # it is listed under the default project, not this one
    ui.open(files[1])
    assert tabs(ui) == ["a.txt", "[b.txt]"]  # and is a tab here only while it is showing


def test_the_default_project_has_the_editors_own_buffers_as_tabs(ui: HeadlessUI) -> None:
    default = value(ui, "ed.workspaces.meta.name")
    assert tabs(ui) == ["[*scratch*]", "*messages*"]
    assert sidebar(ui, default) == tabs(ui)


def test_stepping_through_the_tabs_and_moving_one(ui: HeadlessUI, files: list[Path]) -> None:
    for file in files[:3]:
        ui.open(file)
    ui.keys("s-}")
    assert tabs(ui) == ["[a.txt]", "b.txt", "c.txt"]  # after the last, the first
    ui.keys("s-{")
    assert tabs(ui) == ["a.txt", "b.txt", "[c.txt]"]
    ui.keys("s-{")
    assert tabs(ui) == ["a.txt", "[b.txt]", "c.txt"]
    ui.call("tabs.move_left")
    assert tabs(ui) == ["[b.txt]", "a.txt", "c.txt"]
    assert [tab["title"] for tab in sent(ui)] == ["b.txt", "a.txt", "c.txt"]
    assert sidebar(ui) == ["a.txt", "[b.txt]", "c.txt"]  # the order is the window's own
    ui.call("tabs.move_left")
    assert ui.message == "The tab is at the end already"
    ui.call("tabs.move_right")
    ui.call("tabs.move_right")
    assert tabs(ui) == ["a.txt", "c.txt", "[b.txt]"] and sidebar(ui) == [
        "a.txt",
        "[b.txt]",
        "c.txt",
    ]
    # One opened afterwards goes at the end of the order as it now is.
    ui.open(files[3])
    assert tabs(ui) == ["a.txt", "c.txt", "b.txt", "[d.txt]"]


def test_a_tab_keeps_the_cursor_it_had(ui: HeadlessUI, files: list[Path]) -> None:
    ui.open(files[0])
    ui.keys("C-e")
    ui.open(files[1])
    ui.keys("s-{")
    assert tabs(ui) == ["[a.txt]", "b.txt"] and value(ui, "_f.window.cursor.pos") == 5


def test_a_tab_closed_in_one_window_stays_in_the_others(ui: HeadlessUI, files: list[Path]) -> None:
    for file in files[:3]:
        ui.open(file)
    ui.keys("C-x", "3")  # both show c.txt; the new one, at the right, has the keyboard
    ui.open(files[0])
    assert tabs(ui, 1) == ["c.txt", "[a.txt]"]
    ui.keys("s-w")
    # The tab goes from this window alone (the owner's decision, WORKSPACE 7),
    # and the buffer stays open: the other window still has it.
    assert tabs(ui, 1) == ["[c.txt]"] and tabs(ui, 0) == ["a.txt", "b.txt", "[c.txt]"]
    assert value(ui, "ed.buffers.get('a.txt') is not None") is True
    # Shown here again, it is a tab here again, the last.
    ui.eval("_f.windows()[1].show(ed.buffers.get('a.txt'))")
    assert tabs(ui, 1) == ["c.txt", "[a.txt]"]
    ui.keys("s-w")
    # A tab that no other window has closes the buffer.
    ui.eval("_f.focus_view(_f.windows()[0])")
    ui.keys("s-{", "s-w")
    assert tabs(ui, 0) == ["[a.txt]", "c.txt"] and tabs(ui, 1) == ["[c.txt]"]
    assert value(ui, "ed.buffers.get('b.txt') is None") is True
    assert sidebar(ui) == ["[a.txt]", "c.txt"]  # gone from the sidebar with its tab
    # The window's last tab closes the window, and the buffer stays for the other.
    ui.eval("_f.focus_view(_f.windows()[1])")
    ui.keys("s-w")
    assert value(ui, "len(_f.windows())") == 1
    assert tabs(ui, 0) == ["[a.txt]", "c.txt"]
    # With one window, closing a tab closes the buffer, and the last leaves the scratch buffer.
    ui.keys("s-w", "s-w")
    assert tabs(ui, 0) == ["[*scratch*]"] and sidebar(ui) == []


def test_closing_a_tab_with_unsaved_changes_asks_first(ui: HeadlessUI, files: list[Path]) -> None:
    ui.open(files[0])
    ui.open(files[1])
    ui.type("precious ")
    ui.client.notify("input.key", "s-w")
    ui.idle()
    assert ui.prompt == "b.txt has changes that are not saved. Close it anyway? (y or n) "
    ui.type("n")
    assert tabs(ui) == ["a.txt", "[b.txt]"] and ui.message == "Nothing was closed"
    assert value(ui, "ed.buffer.text") == "precious b.txt\n"
    ui.client.notify("input.key", "s-w")
    ui.idle()
    ui.type("y")
    assert tabs(ui) == ["[a.txt]"] and files[1].read_text() == "b.txt\n"
    # Closing the others keeps one that has changes, and says so.
    ui.open(files[2])
    ui.open(files[3])
    ui.type("z")
    ui.open(files[0])
    ui.call("tabs.close_others")
    assert tabs(ui) == ["[a.txt]", "d.txt"] and "1 with unsaved changes was kept" in ui.message


def test_closing_the_last_tab_of_a_window_closes_the_window(
    ui: HeadlessUI, files: list[Path]
) -> None:
    ui.open(files[0])
    # Four windows: one at the left, and at the right one above two.
    ui.eval(
        "_w0 = _f.window\n_w1 = _f.split(_w0, 'h')\n"
        "_w2 = _f.split(_w1, 'v')\n_w3 = _f.split(_w2, 'h')"
    )
    assert tabs(ui, 1) == ["[a.txt]"]
    top_right = value(ui, "_w1.id")
    ui.client.notify("ui.tab", top_right, "close", 0)  # its only tab
    ui.idle()
    assert value(ui, "_w1 in _f.windows()") is False and value(ui, "len(_f.windows())") == 3
    # The three left share the width evenly, though two are in a split of their own.
    assert value(ui, "[round(r, 4) for r in _f.root.ratios]") == [0.3333, 0.6667]
    assert value(ui, "[round(r, 4) for r in _f.root.children[1].ratios]") == [0.5, 0.5]
    # A window with another tab stays, and so does the only window.
    ui.open(files[1])
    ui.open(files[2])
    ui.keys("s-w")
    ui.idle()
    assert value(ui, "len(_f.windows())") == 3
    ui.keys("C-x", "1")
    ui.keys("s-w")
    ui.keys("s-w")
    ui.idle()
    assert value(ui, "len(_f.windows())") == 1


def test_killing_a_buffer_takes_its_tab_from_every_window(
    ui: HeadlessUI, files: list[Path]
) -> None:
    for file in files[:3]:
        ui.open(file)
    ui.keys("C-x", "3")
    ui.open(files[0])
    ui.open(files[1])
    assert tabs(ui, 0) == ["a.txt", "b.txt", "[c.txt]"]
    assert tabs(ui, 1) == ["c.txt", "a.txt", "[b.txt]"]
    ui.keys("C-x", "k")  # b.txt: the window showing it shows the tab to its left
    assert tabs(ui, 0) == ["a.txt", "[c.txt]"] and tabs(ui, 1) == ["c.txt", "[a.txt]"]
    ui.eval("ed.buffers.kill(ed.buffers.get('a.txt'))")  # by a program, not the command
    assert tabs(ui, 0) == ["[c.txt]"] and tabs(ui, 1) == ["[c.txt]"]


def test_a_click_on_a_tab(ui: HeadlessUI, files: list[Path]) -> None:
    for file in files[:3]:
        ui.open(file)
    ui.keys("C-x", "3")
    first, second = value(ui, "[w.id for w in _f.windows()]")
    assert value(ui, "_f.focus.id") == second
    ui.eval(
        "_w = _f.windows()[1]; _w.show(ed.buffers.get('a.txt')); _w.show(ed.buffers.get('c.txt'))"
    )
    assert tabs(ui, 1) == ["[c.txt]", "a.txt"]
    ui.client.notify("ui.tab", first, "activate", 0)
    ui.idle()
    assert tabs(ui, 0) == ["[a.txt]", "b.txt", "c.txt"]
    assert value(ui, "_f.focus.id") == first  # the keyboard goes to the window clicked in
    # A question that was open is given up, not left without the keyboard.
    ui.keys("C-x", "C-f")
    assert ui.prompt is not None
    ui.client.notify("ui.tab", first, "activate", 1)
    ui.idle()
    assert ui.prompt is None and ui.model.minibuffers == {}
    assert tabs(ui, 0) == ["a.txt", "[b.txt]", "c.txt"] and value(ui, "_f.focus.id") == first
    # The hook `window_changed` is run when the window that has the keyboard
    # shows another buffer at a click, although the keyboard stays where it is.
    ui.eval(
        "from rig.hooks import window_changed as _changed\n_shown = []\n"
        "def _note(frame):\n    _shown.append(frame.focus.buffer.name)\n"
        "_changed.add(_note)"
    )
    ui.client.notify("ui.tab", first, "activate", 2)
    ui.idle()
    assert value(ui, "(_f.focus.id, _shown)") == (first, ["c.txt"])
    ui.eval("_changed.remove(_note)")
    ui.client.notify("ui.tab", first, "activate", 1)
    ui.idle()
    ui.client.notify("ui.tab", first, "move", 0, 2)
    ui.idle()
    assert tabs(ui, 0) == ["[b.txt]", "c.txt", "a.txt"]
    # The order is the window's own: the other window and the sidebar keep theirs.
    assert tabs(ui, 1) == ["[c.txt]", "a.txt"] and sidebar(ui) == ["a.txt", "[b.txt]", "c.txt"]
    ui.client.notify("ui.tab", first, "close", 2)  # one this window is not showing
    ui.idle()
    # It goes from this window, and stays the other's, which has it too.
    assert tabs(ui, 0) == ["[b.txt]", "c.txt"] and tabs(ui, 1) == ["[c.txt]", "a.txt"]
    assert value(ui, "ed.buffers.get('a.txt') is not None") is True
    # With the other window gone, its tab comes to this one; and one with
    # changes is asked about, as it is by the key.
    ui.eval("_f.delete_window(_f.windows()[1])")
    assert tabs(ui, 0) == ["[b.txt]", "c.txt", "a.txt"]
    ui.type("x")
    ui.client.notify("ui.tab", first, "close", 0)
    ui.idle()
    assert (ui.prompt or "").startswith("b.txt has changes that are not saved.")
    ui.type("y")
    assert tabs(ui, 0) == ["[c.txt]", "a.txt"]
    for params in (
        (first, "close", 5),
        (first, "move", 0, 9),
        (first, "burn", 0),
        (999, "close", 0),
    ):
        with pytest.raises(RemoteError):
            ui.client.call("ui.tab", *params)
    assert tabs(ui, 0) == ["[c.txt]", "a.txt"]


def test_tabs_are_told_only_to_a_frontend_that_draws_them(tmp_path: Path) -> None:
    for name in ("a.txt", "b.txt"):
        (tmp_path / name).write_text("x\n")
    with running_engine() as path, HeadlessUI(path, rows=14, cols=70) as plain:
        plain.eval(f"_f = ed.frames[{plain.frame_id}]")
        plain.call("project.add", str(tmp_path))
        plain.open(tmp_path / "a.txt")
        plain.open(tmp_path / "b.txt")
        assert "tabs" not in plain.view.info
        plain.keys("s-{")  # the commands work all the same
        assert tabs(plain) == ["[a.txt]", "b.txt"]
        with HeadlessUI(path, rows=14, cols=70, attach=WORKBENCH) as second:
            assert [tab["title"] for tab in second.view.info["tabs"]] == ["*scratch*", "*messages*"]
            second.call("view.toggle_tabs")
            assert "tabs" not in second.view.info and second.message == "Tabs are hidden"
            second.call("view.toggle_tabs")
            assert "tabs" in second.view.info


def test_each_project_has_its_own_tabs(ui: HeadlessUI, tmp_path: Path) -> None:
    for name in ("alpha", "beta"):
        (tmp_path / name).mkdir()
        for file in ("one.txt", "two.txt"):
            (tmp_path / name / f"{name[0]}-{file}").write_text("text\n")
        ui.call("project.add", str(tmp_path / name))
        ui.open(tmp_path / name / f"{name[0]}-one.txt")
        ui.open(tmp_path / name / f"{name[0]}-two.txt")
    assert tabs(ui) == ["b-one.txt", "[b-two.txt]"] and sidebar(ui, "beta") == tabs(ui)
    # Switching to a project, the strip is that project's buffers.
    ui.call("project.switch", "alpha")
    assert tabs(ui) == ["a-one.txt", "[a-two.txt]"] and sidebar(ui, "alpha") == tabs(ui)
    assert [tab["title"] for tab in sent(ui)] == ["a-one.txt", "a-two.txt"]
    # A row in the sidebar under another project: to that project, and its tabs.
    ui.call("buffers.switch", "b-one.txt")
    assert value(ui, "_f.workspace.name") == "beta"
    assert tabs(ui) == ["[b-one.txt]", "b-two.txt"] and sidebar(ui, "beta") == tabs(ui)
    # A buffer killed while its project is put away is gone when it comes back.
    ui.eval("ed.buffers.kill(ed.buffers.get('a-two.txt'))")
    ui.call("project.switch", "alpha")
    assert tabs(ui) == ["[a-one.txt]"]


def test_a_buffer_saved_into_another_project_is_a_tab_of_that_one(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    for name in ("alpha", "beta"):
        (tmp_path / name).mkdir()
        ui.call("project.add", str(tmp_path / name))
    (tmp_path / "alpha" / "keep.txt").write_text("keep\n")
    (tmp_path / "alpha" / "move.txt").write_text("move\n")
    ui.call("project.switch", "alpha")
    ui.open(tmp_path / "alpha" / "keep.txt")
    ui.open(tmp_path / "alpha" / "move.txt")
    ui.keys("C-x", "3")
    ui.open(tmp_path / "alpha" / "keep.txt")
    assert tabs(ui, 0) == ["keep.txt", "[move.txt]"] and tabs(ui, 1) == ["move.txt", "[keep.txt]"]
    # Saved from a program, while one window shows it and the other does not.
    ui.eval(f"_b = ed.buffers.get('move.txt'); _b.save({str(tmp_path / 'beta' / 'moved.txt')!r})")
    assert value(ui, "ed.workspaces.of(_b).name") == "beta"
    ui.call("project.switch", "alpha")
    assert tabs(ui, 0) == ["[keep.txt]"] and tabs(ui, 1) == ["[keep.txt]"]
    assert sidebar(ui, "alpha") == ["[keep.txt]"] and sidebar(ui, "beta") == ["move.txt"]


def test_closing_to_either_side_saved_and_all(ui: HeadlessUI, files: list[Path]) -> None:
    for file in files:
        ui.open(file)
    ui.call("tabs.close_right", "b.txt")
    # The window showed d.txt, which went: it shows the tab that was asked about.
    assert tabs(ui) == ["a.txt", "[b.txt]"]
    ui.call("tabs.close_right")
    assert ui.message == "The window has no tab to the right"
    for file in files[2:]:
        ui.open(file)
    ui.call("tabs.close_left", "c.txt")
    assert tabs(ui) == ["c.txt", "[d.txt]"]  # what the window showed stays
    ui.open(files[0])
    ui.type("z")
    ui.call("tabs.close_saved")
    assert tabs(ui) == ["[a.txt]"] and value(ui, "ed.buffers.get('c.txt') is None") is True
    ui.open(files[1])
    ui.call("tabs.close_all")
    # One with unsaved changes is kept, and says so; the window shows it.
    assert tabs(ui) == ["[a.txt]"] and "1 with unsaved changes was kept" in ui.message


def test_closing_many_in_one_window_leaves_the_others_tabs(
    ui: HeadlessUI, files: list[Path]
) -> None:
    for file in files[:3]:
        ui.open(file)
    ui.keys("C-x", "3")
    ui.call("tabs.close_others")
    # The other window still has them: they go from this window alone.
    assert tabs(ui, 1) == ["[c.txt]"] and tabs(ui, 0) == ["a.txt", "b.txt", "[c.txt]"]
    # Closing all of a window's tabs closes the window, as closing its last does.
    ui.call("tabs.close_all")
    assert value(ui, "len(_f.windows())") == 1 and tabs(ui, 0) == ["a.txt", "b.txt", "[c.txt]"]


def test_a_pinned_tab_comes_first_and_stays_open(ui: HeadlessUI, files: list[Path]) -> None:
    for file in files:
        ui.open(file)
    ui.call("tabs.toggle_pin", "c.txt")
    assert tabs(ui) == ["c.txt", "a.txt", "b.txt", "[d.txt]"] and sidebar(ui) == tabs(ui)
    assert [tab.get("pinned", False) for tab in sent(ui)] == [True, False, False, False]
    ui.call("tabs.toggle_pin")
    assert tabs(ui) == ["c.txt", "[d.txt]", "a.txt", "b.txt"]  # after those pinned before it
    # A tab moves among its own kind: a pinned one stays before the rest, and
    # the rest after the pinned.
    window = value(ui, "_f.window.id")
    ui.client.notify("ui.tab", window, "move", 0, 3)
    ui.idle()
    assert tabs(ui) == ["[d.txt]", "c.txt", "a.txt", "b.txt"]
    ui.client.notify("ui.tab", window, "move", 3, 0)
    ui.idle()
    assert tabs(ui) == ["[d.txt]", "c.txt", "b.txt", "a.txt"]
    # The commands that close many tabs leave a pinned one open.
    ui.call("tabs.close_all")
    assert tabs(ui) == ["[d.txt]", "c.txt"]
    # The pin button of a tab unpins it; it goes first among the rest.
    ui.client.notify("ui.tab", window, "pin", 0)
    ui.idle()
    assert tabs(ui) == ["c.txt", "[d.txt]"] and "pinned" not in sent(ui)[1]
    ui.call("tabs.close_others", "c.txt")
    assert tabs(ui) == ["[c.txt]"]
    # The editor's own buffers are no project's tabs to pin.
    ui.call("tabs.toggle_pin", "*scratch*")
    assert ui.message == "*scratch* is not one of the project's tabs"


def test_the_context_menu_of_a_tab(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    for name in ("a.txt", "b.txt", "c.txt"):
        (root / name).write_text(f"{name}\n")
    drawing = {"capabilities": [*WORKBENCH["capabilities"], "context_menu"]}
    with running_engine() as path, HeadlessUI(path, rows=14, cols=70, attach=drawing) as ui:
        ui.eval(f"_f = ed.frames[{ui.frame_id}]")
        ui.call("project.add", str(root))
        for name in ("a.txt", "b.txt", "c.txt"):
            ui.open(root / name)
        asked: list[Any] = []
        answers = iter(["Close to the Left", "Pin", "Copy Relative Path", None])

        def answer(items: Any) -> Any:
            asked.append(items)
            wanted = next(answers)
            return next((i["id"] for i in items if i.get("label") == wanted), None)

        ui.client.request_handlers["ui.context_menu"] = answer
        window = value(ui, "_f.window.id")
        ui.client.notify("ui.tab", window, "menu", 1)
        ui.idle()
        # The items are VS Code's, each a command with its key beside it.
        labels = [i.get("label", "-") for i in asked[0]]
        assert labels == [
            "Close",
            "Close Others",
            "Close to the Left",
            "Close to the Right",
            "Close Saved",
            "Close All",
            "-",
            "Copy Path",
            "Copy Relative Path",
            "-",
            "Pin",
        ]
        assert asked[0][0]["key"] == "s-w" and asked[0][6] == {"separator": True}
        assert tabs(ui) == ["b.txt", "[c.txt]"]
        ui.client.notify("ui.tab", window, "menu", 0)
        ui.idle()
        # Nothing is to the left of the first tab.
        assert (
            next(i for i in asked[1] if i.get("label") == "Close to the Left")["enabled"] is False
        )
        assert tabs(ui) == ["b.txt", "[c.txt]"] and sent(ui)[0]["pinned"] is True
        ui.client.notify("ui.tab", window, "menu", 0)
        ui.idle()
        assert [i.get("label") for i in asked[2]][-1] == "Unpin"
        assert value(ui, "ed.kill_ring.entries[-1].text") == "b.txt"
        ui.client.notify("ui.tab", window, "menu", 1)
        ui.idle()
        assert tabs(ui) == ["b.txt", "[c.txt]"]  # nothing chosen, nothing done
