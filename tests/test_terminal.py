"""Terminals (doc/TERMINAL.md): a real program on a pseudo-terminal, shown in
a buffer of a running engine."""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="needs a pseudo-terminal")

T = "ed.frames[{frame}].panels['terminal']"


def wait_for(predicate: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError
        time.sleep(0.01)


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        yield path


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=24, cols=60) as session:
        # A shell that is the same everywhere, with a prompt that can be waited for.
        session.eval(
            "ed.options.terminal_shell = '/bin/sh'; ed.options.terminal_shell_arguments = []\n"
            "import os; os.environ['PS1'] = 'ready> '; os.environ['ENV'] = ''\n"
            f"_fr = ed.frames[{session.frame_id}]\n"
            "from rig.std.terminal import terminal_of, open_terminal"
        )
        yield session
        session.eval(
            "for _b in list(ed.buffers):\n    if terminal_of(_b) is not None: ed.buffers.kill(_b)"
        )
        session.client.notify("ui.detach")


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def term(ui: HeadlessUI) -> str:
    """An expression for the terminal that the frame's focus is in."""
    return "terminal_of(_fr.focus.buffer)"


def shown(ui: HeadlessUI) -> str:
    return value(ui, "_fr.focus.buffer.text")


def wait_text(ui: HeadlessUI, text: str) -> None:
    wait_for(lambda: text in shown(ui))


def wait_flat(ui: HeadlessUI, text: str) -> None:
    """Wait for TEXT, which may be longer than a row of the screen."""
    wait_for(lambda: text in shown(ui).replace("\n", ""))


def test_a_terminal_opens_in_its_panel_and_runs_the_shell(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    panel = ui.panels()["terminal"]
    assert panel["visible"] and panel["side"] == "bottom" and panel["size"] == 0.25
    assert panel["new_tab"] is True and [t["title"] for t in panel["tabs"]] == ["sh"]
    assert value(ui, "_fr.focus.buffer.mode.name") == "terminal"
    # What is typed is the program's, and what it writes is the buffer's text.
    ui.type("echo one-$((1+1))")
    ui.keys("<return>")
    wait_text(ui, "one-2")
    assert value(ui, "(_fr.focus.buffer.read_only, _fr.focus.buffer.modified)") == (True, False)
    # The view's cursor is where the program has its own.
    wait_for(lambda: shown(ui).rstrip().endswith("ready>"))
    line, offset = value(ui, "_fr.focus.buffer.line_offset(_fr.focus.cursor.pos)")
    assert (line, offset) == value(
        ui, f"({term(ui)}.base + {term(ui)}.screen.y + 1, {term(ui)}.screen.x)"
    )
    # It has a terminal for its controlling terminal, of the screen's size.
    ui.type("stty size; tty")
    ui.keys("<return>")
    wait_text(ui, "/dev/")
    assert "24 80" in shown(ui)


def test_keys_that_are_the_editors_elsewhere_go_to_the_program(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    ui.type("cat -v")
    ui.keys("<return>", "C-x", "C-f", "M-x", "<up>", "<f5>", "<return>")
    wait_text(ui, "^X^F^[x^[[A^[[15~")
    assert ui.prompt is None  # nothing was opened by them
    ui.keys("C-c")
    wait_for(lambda: shown(ui).rstrip().endswith("ready>"))
    # A key held with Super is the editor's all the same.
    ui.keys("s-P")
    assert ui.prompt is not None
    ui.keys("C-g")


def test_a_program_that_draws_the_whole_screen(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    program = (
        r"printf '\033[?1049h\033[2J\033[3;5H\033[1;32mgreen\033[0m\033[5;1H\033[?25l';"
        r" read x; printf '\033[?1049l\033[?25h'"
    )
    ui.type(program)
    ui.keys("<return>")
    wait_for(lambda: value(ui, f"{term(ui)}.screen.alternate") is True)
    wait_text(ui, "    green")
    base = value(ui, f"{term(ui)}.base")
    lines = shown(ui).split("\n")
    assert lines[base + 2] == "    green" and len(lines) == base + 24
    # Its colours are faces of the text, and its cursor is hidden.
    faces = value(
        ui,
        "[n for _, _, n, _ in _fr.focus.buffer.providers[0](_fr.focus.buffer, 0, len(_fr.focus.buffer))]",
    )
    assert faces == ["term:2::1"]
    assert value(ui, "ed.faces.attrs(ed.faces.id_for('term:2::1'))['weight']") == "bold"
    assert value(ui, "_fr.focus.shape") == "hidden"
    assert value(ui, "_fr.focus.info()['grid']") == {"rows": 24, "wheel": True}
    ui.keys("<return>")
    wait_for(lambda: value(ui, f"{term(ui)}.screen.alternate") is False)
    wait_for(lambda: "    green" not in shown(ui).split("\n"))
    wait_for(lambda: value(ui, "_fr.focus.shape") == "block")


def test_what_scrolls_off_is_kept_above_the_screen(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    ui.type("i=0; while [ $i -lt 100 ]; do echo line-$i; i=$((i+1)); done")
    ui.keys("<return>")
    wait_text(ui, "line-99")
    wait_for(lambda: shown(ui).rstrip().endswith("ready>"))
    lines = shown(ui).split("\n")
    assert [f"line-{n}" for n in range(100)] == [x for x in lines if x.startswith("line-")]
    base = value(ui, f"{term(ui)}.base")
    assert base >= 78 and len(lines) == base + 24
    assert value(ui, f"len({term(ui)}.attrs)") == len(lines)
    # No more than the option says is kept.
    ui.eval("ed.options.terminal_scrollback = 20")
    ui.type("i=0; while [ $i -lt 200 ]; do echo more-$i; i=$((i+1)); done")
    ui.keys("<return>")
    wait_text(ui, "more-199")
    wait_for(lambda: value(ui, f"{term(ui)}.base") <= 72)
    ui.keys("s-k")
    assert value(ui, f"{term(ui)}.base") == 0 and shown(ui).count("\n") == 23
    ui.eval("ed.options.terminal_scrollback = 10000")


def test_typing_brings_a_view_back_to_the_screen(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    ui.idle()
    # A command that sends nothing leaves the view where the user scrolled it.
    assert value(ui, "(_fr.focus.reveal(), _fr.focus._reveal)[1]") is None
    # After a key the frontend is asked for the end of the text, not for a
    # line: more may be written before it hears.
    ui.eval(f"{term(ui)}.snap.add(_fr.focus.id); _fr.focus.reveal()")
    assert value(ui, "_fr.focus._reveal") is None  # sent already
    asked = value(
        ui,
        f"({term(ui)}.snap.add(_fr.focus.id), {term(ui)}._anchor(_fr.focus), {term(ui)}._anchor(_fr.focus))[1:]",
    )
    assert asked == ((value(ui, f"{term(ui)}.base") + 1, "end"), None)


def test_the_frontend_says_how_big_the_screen_is(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    view = value(ui, "_fr.focus.id")
    ui.client.notify("view.grid", view, 100, 10)
    ui.type("stty size")
    ui.keys("<return>")
    wait_text(ui, "10 100")
    assert value(ui, f"({term(ui)}.screen.cols, {term(ui)}.screen.rows)") == (100, 10)
    assert shown(ui).count("\n") == value(ui, f"{term(ui)}.base") + 9
    # The next one starts at that size.
    ui.keys("C-~")
    wait_for(lambda: value(ui, "_fr.focus.id") != view)
    assert value(ui, f"({term(ui)}.screen.cols, {term(ui)}.screen.rows)") == (100, 10)


def test_tabs_of_terminals_and_closing_them(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    first = value(ui, "_fr.focus.id")
    ui.call("terminal.new")
    wait_text(ui, "ready> ")
    second = value(ui, "_fr.focus.id")
    panel = ui.panels()["terminal"]
    assert [t["title"] for t in panel["tabs"]] == ["sh", "sh 2"] and panel["active"] == second
    ui.keys("s-}")
    assert value(ui, "_fr.focus.id") == first
    ui.keys("s-{")
    assert value(ui, "_fr.focus.id") == second
    # The frontend's button makes another, and its close button closes one.
    ui.client.call("ui.panel", panel["id"], "new_tab")
    wait_for(lambda: len(ui.panels()["terminal"]["tabs"]) == 3)
    wait_text(ui, "ready> ")
    third = value(ui, "_fr.focus.id")
    pid = value(ui, f"{term(ui)}.pid")
    ui.client.call("ui.panel", panel["id"], "close_tab", third)
    ui.idle()
    assert len(ui.panels()["terminal"]["tabs"]) == 2
    assert value(ui, "sum(1 for b in ed.buffers if terminal_of(b) is not None)") == 2
    wait_for(lambda: _gone(pid))  # its program was stopped
    # A program that exits closes its tab; the last one hides the panel.
    ui.type("exit")
    ui.keys("<return>")
    wait_for(lambda: len(ui.panels()["terminal"]["tabs"]) == 1)
    ui.keys("s-w")
    ui.idle()
    assert not ui.panels()["terminal"]["visible"]
    assert value(ui, "sum(1 for b in ed.buffers if terminal_of(b) is not None)") == 0
    assert value(ui, "_fr.focus is _fr.window") is True


def _gone(pid: int) -> bool:
    import os

    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False
    return False


def test_a_program_that_fails_leaves_its_tab_until_a_key(ui: HeadlessUI) -> None:
    ui.eval("open_terminal(_fr, ['/bin/sh', '-c', 'echo bye; exit 3'])")
    wait_text(ui, "exited with status 3")
    assert "bye" in shown(ui) and len(ui.panels()["terminal"]["tabs"]) == 1
    ui.keys("x")
    ui.idle()
    assert not ui.panels()["terminal"]["visible"]
    ui.eval("open_terminal(_fr, ['/no/such/program'])")
    wait_text(ui, "Any key closes this")
    assert "Could not run /no/such/program" in shown(ui) or "exited with status" in shown(ui)
    ui.keys("<return>")
    ui.idle()
    assert not ui.panels()["terminal"]["visible"]


def test_whoever_started_a_program_is_told_its_exit_status(ui: HeadlessUI) -> None:
    ui.eval("_seen = []")
    ui.eval("open_terminal(_fr, ['/bin/sh', '-c', 'exit 3'], on_exit=_seen.append)")
    wait_for(lambda: value(ui, "_seen") == [3])
    ui.eval("open_terminal(_fr, ['/bin/sh', '-c', 'exit 0'], on_exit=_seen.append)")
    wait_for(lambda: value(ui, "_seen") == [3, 0])
    # A program that could not be run has a status that is not 0.
    ui.eval("open_terminal(_fr, ['/no/such/program'], on_exit=_seen.append)")
    wait_for(lambda: len(value(ui, "_seen")) == 3)
    assert value(ui, "_seen")[2] > 0
    # A program whose tab is closed was stopped by a signal, and that is said too.
    ui.eval("_t = open_terminal(_fr, ['/bin/sh', '-c', 'echo up; sleep 30'], on_exit=_seen.append)")
    wait_text(ui, "up")
    ui.eval("ed.buffers.kill(_t.buffer)")
    wait_for(lambda: len(value(ui, "_seen")) == 4)
    assert value(ui, "_seen")[3] < 0
    # A function that fails is reported, and the terminal is as it would have been.
    ui.eval(
        "open_terminal(_fr, ['/bin/sh', '-c', 'echo bye; exit 4'], on_exit=lambda status: 1 / 0)"
    )
    wait_text(ui, "exited with status 4")


def test_a_program_that_is_given_a_whole_environment(ui: HeadlessUI) -> None:
    ui.eval("import os; os.environ['RIG_TEST_KEY'] = 'sk-1'")
    show = 'echo "key=${RIG_TEST_KEY:-none} only=$ONLY more=$MORE term=$TERM"; exit 3'
    ui.eval(
        f"open_terminal(_fr, ['/bin/sh', '-c', {show!r}], env={{'MORE': '2'}}, "
        "environment={'PATH': os.defpath, 'ONLY': '1'})"
    )
    # It has what it was given and the terminal's own variables, and nothing of the editor's.
    wait_text(ui, "key=none only=1 more=2 term=xterm-256color")
    ui.keys("x")
    ui.eval(f"open_terminal(_fr, ['/bin/sh', '-c', {show!r}])")
    wait_text(ui, "key=sk-1 only= more= term=xterm-256color")
    ui.eval("del os.environ['RIG_TEST_KEY']")


def test_the_panel_is_shown_and_hidden_and_keeps_its_terminals(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    ui.type("echo kept")
    ui.keys("<return>")
    wait_text(ui, "kept\n")
    inside = value(ui, "_fr.focus.id")
    ui.keys("C-`")
    assert not ui.panels()["terminal"]["visible"]
    assert value(ui, "_fr.focus is _fr.window") is True
    ui.keys("C-`")
    assert ui.panels()["terminal"]["visible"] and value(ui, "_fr.focus.id") == inside
    assert "kept\n" in shown(ui)
    # From a window, with the panel on show, the key goes into it.
    ui.keys("C-<tab>")
    assert value(ui, "_fr.focus is _fr.window") is True
    ui.keys("C-`")
    assert value(ui, "_fr.focus.id") == inside


def test_each_project_has_its_own_terminals(ui: HeadlessUI, tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    ui.eval(
        f"_a = ed.workspaces.add({str(tmp_path / 'a')!r}); _b2 = ed.workspaces.add({str(tmp_path / 'b')!r})\n"
        "_fr.switch(_a)"
    )
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    ui.type("pwd")
    ui.keys("<return>")
    wait_flat(ui, str((tmp_path / "a").resolve()))  # it starts in the project's directory
    ui.eval("_fr.switch(_b2)")
    ui.idle()
    assert "terminal" not in ui.panels() or not ui.panels()["terminal"]["tabs"]
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    ui.type("pwd")
    ui.keys("<return>")
    wait_flat(ui, str((tmp_path / "b").resolve()))
    assert [t["title"] for t in ui.panels()["terminal"]["tabs"]] == ["sh"]
    ui.eval("_fr.switch(_a)")
    ui.idle()
    assert len(ui.panels()["terminal"]["tabs"]) == 1
    # A project that is removed takes its terminals with it.
    pid = value(
        ui,
        "[terminal_of(b).pid for b in ed.buffers if b.locals.get('terminal_workspace') is _b2][0]",
    )
    ui.eval("ed.workspaces.remove(_b2)")
    wait_for(lambda: _gone(pid))
    assert value(ui, "sum(1 for b in ed.buffers if terminal_of(b) is not None)") == 1
    ui.eval("_fr.switch(ed.workspaces.meta); ed.workspaces.remove(_a)")
    assert value(ui, "sum(1 for b in ed.buffers if terminal_of(b) is not None)") == 0


def test_a_terminal_closed_before_its_program_starts_never_starts_it(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    mark = tmp_path / "ran"
    ui.eval(
        f"_t = open_terminal(_fr, ['/bin/sh', '-c', 'touch {mark}; sleep 30'])\n"
        "ed.buffers.kill(_t.buffer)"
    )
    wait_for(lambda: value(ui, "_t.running") is False)
    assert value(ui, "_t.pid") is None and not mark.exists()
    assert not ui.panels()["terminal"]["visible"]


def test_the_mouse_and_drops_are_for_the_view_they_are_over(ui: HeadlessUI, tmp_path: Path) -> None:
    dropped = tmp_path / "a file.txt"
    dropped.write_text("in the file")
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    view = value(ui, "_fr.focus.id")
    window = value(ui, "_fr.window.id")
    t = f"terminal_of(_fr.views[{view}].buffer)"
    text = lambda: value(ui, f"{t}.buffer.text")  # noqa: E731
    ui.type("cat -v")
    ui.keys("<return>")
    ui.eval(f"{t}.feed('\\x1b[?1000h\\x1b[?1006h')")
    ui.keys("C-<tab>")  # the keyboard is the window's now
    assert value(ui, "_fr.focus is _fr.window") is True
    base = value(ui, f"{t}.base")
    # The wheel over the terminal is its program's, though the window has the keyboard.
    ui.client.notify("input.mouse", 5, "press", 1, "", view, "text", base + 1, 0)
    ui.idle()
    assert value(ui, "_fr.focus is _fr.window") is True
    # A file dropped on it is typed there, and is not opened.
    ui.client.notify("input.drop", [str(dropped)], view, base + 1, 0)
    ui.idle()
    assert value(ui, "_fr.focus is _fr.window") is True
    # A press goes to the program too, and gives the terminal the keyboard.
    ui.client.notify("input.mouse", 1, "press", 1, "", view, "text", base + 2, 3)
    ui.client.notify("input.mouse", 1, "release", 1, "", view, "text", base + 2, 3)
    ui.idle()
    assert value(ui, "_fr.focus.id") == view
    ui.keys("<return>")
    wait_for(
        lambda: (
            "^[[<65;1;1M" in text()
            and "a file.txt' ^[[<0;4;2M^[[<0;4;2m" in text().replace("\n", "")
        )
    )
    assert value(ui, "any(b.name == 'a file.txt' for b in ed.buffers)") is False
    # With the terminal focused, a file dropped on the window is opened, and a
    # click in the window is the window's.
    ui.client.notify("input.drop", [str(dropped)], window, 1, 0)
    ui.idle()
    assert value(ui, "_fr.window.buffer.text") == "in the file"
    ui.keys("C-`")
    assert value(ui, "_fr.focus.id") == view
    ui.client.notify("input.mouse", 1, "press", 1, "", window, "text", 1, 3)
    ui.client.notify("input.mouse", 1, "release", 1, "", window, "text", 1, 3)
    ui.idle()
    assert value(ui, "(_fr.focus is _fr.window, _fr.window.cursor.pos)") == (True, 3)
    ui.eval("ed.buffers.kill(_fr.window.buffer)")


def test_pasting_and_the_mouse(ui: HeadlessUI) -> None:
    ui.keys("C-`")
    wait_text(ui, "ready> ")
    view = value(ui, "_fr.focus.id")
    ui.type("cat -v")
    ui.keys("<return>")
    ui.client.notify("input.paste", "two\nlines")
    wait_text(ui, "two\nlines")
    # A program that asked is told where a paste begins and ends, and of the mouse.
    ui.eval(f"{term(ui)}.feed('\\x1b[?2004h\\x1b[?1000h\\x1b[?1006h')")
    ui.client.notify("input.paste", "marked")
    wait_text(ui, "^[[200~marked^[[201~")
    base = value(ui, f"{term(ui)}.base")
    ui.client.notify("input.mouse", 1, "press", 1, "", view, "text", base + 3, 4)
    ui.client.notify("input.mouse", 1, "release", 1, "", view, "text", base + 3, 4)
    ui.client.notify("input.mouse", 4, "press", 1, "", view, "text", base + 1, 0)
    ui.keys("<return>")
    wait_text(ui, "^[[<0;5;3M^[[<0;5;3m^[[<64;1;1M")
    # With Shift, and when the program has not asked, the mouse selects text.
    ui.client.notify("input.mouse", 1, "press", 1, "S", view, "text", base + 1, 0)
    ui.eval(f"{term(ui)}.feed('\\x1b[?1000l')")
    ui.client.notify("input.mouse", 1, "press", 1, "", view, "text", 1, 0)
    ui.client.notify("input.mouse", 1, "drag", 1, "", view, "text", 1, 5)
    ui.idle()
    assert value(ui, "_fr.focus.selections.primary.text") == "ready"
    # What is selected stays while the program writes, and goes when a key is typed.
    ui.eval(f"{term(ui)}.feed('more')")
    ui.idle()
    assert value(ui, "_fr.focus.selections.primary.text") == "ready"
    ui.keys("C-c")
    wait_for(lambda: value(ui, "_fr.focus.selections.primary.empty") is True)
