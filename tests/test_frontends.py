"""The Python frontends: monospace layout, session replay, terminal input and drawing."""

from __future__ import annotations

import fcntl
import json
import os
import pty
import select
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

import pytest

from rig.frontends.model import FrameModel, ViewModel
from rig.frontends.monolayout import MonoView
from rig.frontends.tui import parse_keys, sgr
from rig.text.graphemes import cluster_width

SESSION = Path(__file__).parent / "data" / "sessions" / "basic.json"


def view_of(lines: list[str], **info: object) -> ViewModel:
    v = ViewModel(1)
    v.info = {"line_count": len(lines), "wrap": True, "tab_width": 4, "gutter": [], **info}
    # As the engine fills a viewport: existing lines, not yet held, replaced by their content.
    v.splice(1, len(lines), [[{}, [[0, text, 0]] if text else []] for text in lines])
    return v


# -- monolayout ---------------------------------------------------------------


def test_cluster_widths() -> None:
    assert [cluster_width(c) for c in ("a", "中", "é", "é", "👍🏽", "👨‍👩‍👧")] == [
        1, 2, 1, 1, 2, 2,
    ]  # fmt: skip


def test_rows_wrap_and_tabs() -> None:
    mono = MonoView(view_of(["abcdefghij", ""]), width=4, height=5)
    rows = mono.rows(1)
    assert [("".join(c.text for c in r.cells), r.start, r.end, r.last) for r in rows] == [
        ("abcd", 0, 4, False), ("efgh", 4, 8, False), ("ij", 8, 10, True),
    ]  # fmt: skip
    assert mono.render() == ["abcd", "efgh", "ij", "", ""]
    assert [len(mono.rows(n)) for n in (1, 2, 99)] == [3, 1, 1]  # 99 is not held
    tabs = MonoView(view_of(["\tx", "ab\tc", "abcd\te"]), width=20, height=3)
    assert tabs.render() == ["    x", "ab  c", "abcd    e"]  # tab stops every 4 columns
    assert tabs.locate(2, 3) == (0, 4)
    wide = MonoView(view_of(["a中文b"]), width=3, height=3)
    assert wide.render() == ["a中", "文b", ""]  # a wide character is not split


def test_no_wrap() -> None:
    mono = MonoView(view_of(["abcdefghij"], wrap=False), width=4, height=2)
    assert len(mono.rows(1)) == 1


def test_locate_and_offset_at() -> None:
    mono = MonoView(view_of(["abcdefghij", "中文x"]), width=4, height=10)
    assert [mono.locate(1, o) for o in (0, 3, 4, 9, 10)] == [(0, 0), (0, 3), (1, 0), (2, 1), (2, 2)]
    assert mono.locate(2, 1) == (0, 2) and mono.locate(2, 2) == (1, 0)  # 'x' wraps
    rows = mono.rows(1)
    assert mono.offset_at(rows[0], 2) == 2
    assert mono.offset_at(rows[0], 99) == 3  # stays on a wrapped row
    assert mono.offset_at(rows[2], 99) == 10  # the end of the line on its last row
    assert mono.offset_at(mono.rows(2)[0], 1) == 0  # the second column of a wide character


def test_scrolling_reveal_and_viewport() -> None:
    mono = MonoView(view_of([f"line {n}" for n in range(1, 51)]), width=20, height=5)
    assert mono.viewport() == (1, 5, 5)
    mono.reveal(3, 0, "nearest")  # already visible: no movement
    assert mono.viewport() == (1, 5, 5)
    mono.reveal(20, 0, "nearest")  # below: it becomes the last row
    assert mono.viewport() == (16, 20, 5)
    mono.reveal(10, 0, "nearest")  # above: it becomes the first
    assert mono.viewport() == (10, 14, 5)
    mono.reveal(30, 0, "center")
    assert mono.viewport() == (28, 32, 5)
    mono.reveal(50, 0, "top")
    assert mono.viewport() == (50, 50, 5)
    assert mono.render()[1:] == ["", "", "", ""]
    mono.scroll_rows(-1000)
    assert mono.viewport()[0] == 1
    mono.scroll_rows(7)
    assert mono.cursor_cell(8, 2) == (0, 2) and mono.cursor_cell(1, 0) is None
    mono.resize(20, 10)
    assert mono.viewport() == (8, 17, 10)


def test_layout_requests() -> None:
    mono = MonoView(view_of(["abcdefghij", "xy", "0123456789"]), width=4, height=4)
    assert mono.move([[1, 1, None]], "visual_line", 1) == [[1, 5, 1]]
    assert mono.move([[1, 5, 1], [1, 9, None]], "visual_line", 2) == [[2, 1, 1], [3, 1, 1]]
    assert mono.move([[2, 2, 3]], "visual_line", 1) == [[3, 3, 3]]  # the goal outlives a short line
    assert mono.move([[1, 0, None]], "visual_line", -5) == [[1, 0, 0]]  # stops at the top
    assert mono.move([[3, 9, None]], "visual_line", 5) == [[3, 9, 1]]  # and at the bottom
    assert mono.line_edge(1, 5, "start") == [1, 4] and mono.line_edge(1, 5, "end") == [1, 7]
    assert mono.line_edge(1, 9, "end") == [1, 10]
    assert mono.rect(1, 5) == {"x": 1, "y": 1, "width": 1, "height": 1}
    # A page is the height less one: three rows, which is all of line 1.
    assert mono.move([[1, 0, None]], "page", 1) == [[2, 0, 0]]
    assert (mono.model.top_line, mono.model.top_row) == (2, 0)  # and the view scrolled with it


def below_view() -> ViewModel:
    """Three lines, with four rows of blocks below the second (ENGINE 4.3)."""
    v = view_of(["one", "two", "three"])
    blocks = [
        {"t": "text", "rows": [[["out ", 0], ["red", 7]], [], [["abcdefghijkl", 0]]], "face": 5},
        {"t": "image", "image": 3, "alt": "image/png 8×4"},
    ]
    v.splice(2, 1, [[{"below": blocks}, [[0, "two", 0]]]])
    return v


def test_blocks_below_a_line_are_rows_that_are_not_text() -> None:
    mono = MonoView(below_view(), width=10, height=12)
    rows = mono.rows(2)
    assert [
        ("".join(c.text for c in row.cells), row.below, row.last, row.face) for row in rows
    ] == [
        ("two", False, True, 0),
        ("out red", True, False, 5),
        ("", True, False, 5),
        ("abcdefghij", True, False, 5),  # a row that is too wide is wrapped
        ("kl", True, False, 5),
        ("[image/png", True, False, 0),  # an image is a row that says what it is
    ]
    assert [c.face for c in rows[1].cells] == [0, 0, 0, 0, 7, 7, 7]
    assert all(c.offset is None and c.length == 0 for row in rows[1:] for c in row.cells)
    assert mono.render()[:7] == ["one", "two", "out red", "", "abcdefghij", "kl", "[image/png"]
    # The end of the line is on its row of text, and so is a cursor there.
    assert mono.locate(2, 3) == (0, 3) and mono.cursor_cell(2, 3) == (1, 3)
    assert mono.line_edge(2, 1, "end") == [2, 3]


def test_a_cursor_steps_over_the_rows_of_a_block() -> None:
    mono = MonoView(below_view(), width=10, height=12)
    assert mono.move([[2, 1, None]], "visual_line", 1) == [[3, 1, 1]]
    assert mono.move([[3, 1, None]], "visual_line", -1) == [[2, 1, 1]]
    assert mono.move([[1, 0, None]], "visual_line", 2) == [[3, 0, 0]]
    # A view whose last line has blocks: the cursor stops on the text.
    last = view_of(["one"])
    last.splice(
        1, 1, [[{"below": [{"t": "text", "rows": [[["a", 0]], [["b", 0]]]}]}, [[0, "one", 0]]]]
    )
    assert MonoView(last, width=10, height=5).move([[1, 2, None]], "visual_line", 3) == [[1, 2, 2]]


def test_scrolling_counts_the_rows_of_a_block_and_puts_no_cursor_on_them() -> None:
    mono = MonoView(below_view(), width=10, height=3)
    mono.scroll_rows(2)
    assert (mono.model.top_line, mono.model.top_row) == (2, 1)
    assert mono.render() == ["out red", "", "abcdefghij"]
    # Nothing in view is text: the position is left where it is.
    assert mono.scroll([2, 1, None], 0) == [2, 1, None]
    mono.scroll_rows(3)
    assert mono.render() == ["kl", "[image/png", "three"]
    # The only text in view is line 3, and the cursor goes there.
    assert mono.scroll([2, 1, None], 0) == [3, 1, 1]
    mono.reveal(2, 0, "top")
    assert mono.render()[0] == "two"


def test_layout_scroll_leaves_a_position_that_is_still_in_view() -> None:
    mono = MonoView(view_of([f"line {n}" for n in range(1, 31)]), width=20, height=5)
    assert mono.scroll([3, 2, None], 1) == [3, 2, None]
    assert mono.viewport() == (2, 6, 5)
    assert mono.scroll([3, 2, 7.0], 1) == [3, 2, 7.0]  # the goal is handed back as it came
    assert mono.viewport() == (3, 7, 5)
    assert mono.scroll([3, 2, None], -2) == [3, 2, None]
    assert mono.viewport() == (1, 5, 5)


def test_layout_scroll_brings_a_position_that_left_the_view_to_the_nearest_row() -> None:
    mono = MonoView(view_of([f"line {n}" for n in range(1, 31)]), width=20, height=5)
    assert mono.scroll([1, 2, None], 1) == [2, 2, 2]  # off the top: the first row
    assert mono.scroll([2, 2, 2], 3) == [5, 2, 2]
    assert mono.scroll([9, 4, None], -2) == [7, 4, 4]  # off the bottom: the last row
    assert mono.viewport() == (3, 7, 5)
    assert mono.scroll([3, 0, None], -100) == [3, 0, None]  # stops at the top of the text
    assert mono.viewport() == (1, 5, 5)


# Sticky scroll (FRONTEND 5.7).  A class from line 1 to line 30 that holds `f`,
# lines 2 to 20, and `g`, lines 21 to 30, with ten lines after it.
STICKY = [
    "class A:",
    "    def f(self):",
    *(f"        x{n}" for n in range(3, 21)),
    "    def g(self):",
    *(f"        y{n}" for n in range(22, 31)),
    *(f"after {n}" for n in range(31, 41)),
]


def sticky_view(height: int = 12, rows: int = 5, **info: object) -> MonoView:
    model = view_of(STICKY, sticky=rows, **info)
    model.scopes = [[first, last, depth, model.line(first)] for first, last, depth in
                    ((1, 30, 1), (2, 20, 2), (21, 30, 2))]  # fmt: skip
    return MonoView(model, width=30, height=height)


def test_nothing_is_pinned_while_the_first_lines_of_the_scopes_are_in_view() -> None:
    mono = sticky_view()
    assert mono.pinned() == []
    assert mono.render()[:3] == ["class A:", "    def f(self):", "        x3"]
    assert mono.viewport() == (1, 12, 12)


def test_the_first_line_of_each_enclosing_scope_is_pinned() -> None:
    mono = sticky_view()
    mono.scroll_rows(1)
    # `class A:` has left the view, and `def f` is under the row that it is pinned in.
    assert mono.render()[:3] == ["class A:", "    def f(self):", "        x4"]
    assert [row.line for row in mono.pinned()] == [1, 2]
    mono.scroll_rows(8)
    assert mono.render()[:3] == ["class A:", "    def f(self):", "        x12"]
    # The first line that can be seen is the one below the pinned rows.
    assert mono.viewport() == (12, 21, 12)


def test_a_pinned_row_shows_its_own_number_in_the_gutter_and_is_not_wrapped() -> None:
    gutter = [{"id": "numbers", "kind": "numbers", "side": "left"}]
    mono = sticky_view(gutter=gutter)
    mono.resize(12, 12)
    mono.scroll_rows(20)
    assert mono.render()[:2] == [" 1 class A:", " 2     def f"]


def test_no_more_rows_are_pinned_than_the_limit_or_a_quarter_of_the_view() -> None:
    mono = sticky_view(rows=1)
    mono.scroll_rows(9)
    assert [row.line for row in mono.pinned()] == [1]
    small = sticky_view(height=7)  # a quarter of seven rows is one
    small.scroll_rows(9)
    assert [row.line for row in small.pinned()] == [1]
    off = sticky_view(rows=0)
    off.scroll_rows(9)
    assert off.pinned() == [] and off.viewport()[0] == 10


def test_the_text_below_a_scope_pushes_its_row_out() -> None:
    mono = sticky_view()
    mono.scroll_rows(18)  # line 19 at the top: the last line of `f` is under its row
    assert mono.render()[:3] == ["class A:", "    def f(self):", "    def g(self):"]
    mono.scroll_rows(1)  # `def g` arrives where the row of `f` was
    assert mono.render()[:3] == ["class A:", "    def g(self):", "        y22"]
    assert [row.line for row in mono.pinned()] == [1]
    mono.scroll_rows(1)  # and is pinned there as its line goes on up
    assert mono.render()[:3] == ["class A:", "    def g(self):", "        y23"]
    assert [row.line for row in mono.pinned()] == [1, 21]


def test_a_scope_that_ends_at_the_top_of_the_view_is_pinned_until_its_last_line_leaves() -> None:
    mono = sticky_view()
    mono.scroll_rows(29)  # line 30, the last of `A` and of `g`, at the top
    assert mono.render()[:2] == ["class A:", "after 31"]
    mono.scroll_rows(1)
    assert mono.pinned() == []
    assert mono.render()[0] == "after 31"


def test_a_closed_scope_pins_nothing_of_its_own() -> None:
    mono = sticky_view()
    mono.model.splice(3, 18, [[{"hidden": True}, []] for _ in range(18)])  # `f` is folded
    mono.scroll_rows(1)
    # `def f` is at the top, and its scope ends on the screen where that line ends.
    assert [row.line for row in mono.pinned()] == [1]
    assert mono.render()[:2] == ["class A:", "    def g(self):"]


def test_a_closed_scope_at_the_end_of_the_text_pins_nothing_either() -> None:
    model = view_of(STICKY[:30], sticky=5)  # the text ends with `g`
    model.scopes = [[first, last, depth, model.line(first)] for first, last, depth in
                    ((1, 30, 1), (2, 20, 2), (21, 30, 2))]  # fmt: skip
    model.splice(22, 9, [[{"hidden": True}, []] for _ in range(9)])  # `g` is folded
    mono = MonoView(model, width=30, height=12)
    mono.scroll_rows(20)  # `def g` at the top, and no line on screen after it
    assert [row.line for row in mono.pinned()] == [1]
    assert mono.render()[:2] == ["class A:", ""]


def test_reveal_does_not_leave_a_line_under_the_pinned_rows() -> None:
    mono = sticky_view()
    mono.scroll_rows(9)  # lines 10 and 11 are under the rows of `A` and `f`
    assert mono.cursor_cell(11, 0) is None
    mono.reveal(11, 0, "nearest")
    assert mono.cursor_cell(11, 0) == (2, 0)
    assert mono.viewport()[0] == 11
    mono.reveal(12, 0, "nearest")  # in view already: nothing moves
    assert mono.viewport()[0] == 11
    mono.reveal(25, 0, "top")  # `top` is directly below the pinned rows
    assert mono.render()[:3] == ["class A:", "    def g(self):", "        y25"]


def test_reveal_of_the_first_line_of_a_scope_shows_it_as_text() -> None:
    mono = sticky_view()
    mono.scroll_rows(9)
    mono.reveal(2, 0, "nearest")
    # Nothing is above `class A:` to pin, so the view goes to the top.
    assert mono.pinned() == []
    assert mono.render()[:2] == ["class A:", "    def f(self):"]
    mono.scroll_rows(22)
    mono.reveal(21, 0, "nearest")  # `def g`, with the last line of `f` under the row of `f`
    assert mono.render()[:3] == ["class A:", "    def f(self):", "    def g(self):"]
    assert mono.cursor_cell(21, 0) == (2, 0)


def test_a_page_is_shorter_by_the_pinned_rows() -> None:
    mono = sticky_view()
    assert mono.move([[1, 0, None]], "page", 1) == [[12, 0, 0]]  # nothing pinned: eleven rows
    assert mono.model.top_line == 12
    assert len(mono.pinned()) == 2
    assert mono.move([[14, 0, None]], "page", 1) == [[23, 0, 0]]  # two pinned: nine rows
    assert mono.model.top_line == 21


def test_layout_scroll_puts_no_cursor_under_the_pinned_rows() -> None:
    mono = sticky_view()
    mono.scroll_rows(4)
    # Line 7 is the first below the two pinned rows.  One row on, it is under them.
    assert mono.scroll([7, 3, None], 0) == [7, 3, None]
    assert mono.scroll([7, 3, None], 1) == [8, 3, 3]


def test_layout_scroll_counts_the_rows_of_a_wrapped_line() -> None:
    mono = MonoView(view_of(["abcdefghij", "xy", "0123456789", "z"]), width=4, height=3)
    # Line 1 is three rows.  One row down, its second row is the first on screen.
    assert mono.scroll([1, 5, None], 1) == [1, 5, None]
    assert (mono.model.top_line, mono.model.top_row) == (1, 1)
    assert mono.scroll([1, 1, None], 0) == [1, 5, 1]  # from the row that left, same column
    assert mono.scroll([1, 5, None], 1) == [1, 9, 1]


def test_gutter() -> None:
    v = view_of(["one", "two"], gutter=[{"id": "signs", "kind": "marks", "width": 1},
                                         {"id": "numbers", "kind": "numbers"}])  # fmt: skip
    v.lines[1][0]["gutter"] = {"signs": ["●", 3]}
    mono = MonoView(v, width=12, height=2)
    assert mono.gutter_width == 5 and mono.text_width == 7
    assert mono.render() == ["   1 one", "●  2 two"]
    assert mono.cursor_cell(2, 1) == (1, 6)


# -- conformance replay ---------------------------------------------------------


def test_recorded_session_replays_to_the_recorded_state() -> None:
    recording = json.loads(SESSION.read_text(encoding="utf-8"))
    assert recording["protocol"] == 1
    model = FrameModel()
    seqs: list[int] = []
    for batch in recording["batches"]:
        seqs.extend(model.apply(batch))
    assert seqs == sorted(seqs) and len(seqs) == len(recording["batches"])
    final = recording["final"]
    assert {str(k): v for k, v in sorted(model.faces.items())} == final["faces"]
    assert model.ui_faces == final["ui_faces"]
    assert model.layout == final["layout"] and model.focus == final["focus"]
    for view_id, expected in final["views"].items():
        view = model.views[int(view_id)]
        assert view.info == expected["info"]
        assert (view.first, view.lines) == (expected["first"], expected["lines"])
        assert view.selections == expected["selections"]
        assert view.modeline == expected["modeline"]


# -- the terminal frontend ------------------------------------------------------


def test_parse_keys() -> None:
    assert parse_keys(b"a B\r\t\x7f") == (
        ["a", "<space>", "B", "<return>", "<tab>", "<backspace>"],
        b"",
    )
    assert parse_keys(b"\x01\x05\x1f\x00") == (["C-a", "C-e", "C-_", "C-<space>"], b"")
    assert parse_keys(b"\x1b[A\x1b[B\x1b[C\x1b[D\x1b[H\x1b[F") == (
        ["<up>", "<down>", "<right>", "<left>", "<home>", "<end>"], b"",
    )  # fmt: skip
    assert parse_keys(b"\x1b[5~\x1b[6~\x1b[3~\x1bOA") == (
        ["<prior>", "<next>", "<delete>", "<up>"],
        b"",
    )
    assert parse_keys(b"\x1b[1;5C\x1b[1;2A\x1b[1;3D") == (["C-<right>", "S-<up>", "M-<left>"], b"")
    assert parse_keys(b"\x1bf\x1b<\x1b\x7f") == (["M-f", "M-<", "M-<backspace>"], b"")
    assert parse_keys("é中👍".encode()) == (["é", "中", "👍"], b"")
    assert parse_keys(b"\x1b") == (["<escape>"], b"")
    # Input split in the middle of a character or an escape sequence is kept for the next read.
    keys, rest = parse_keys("中".encode()[:2])
    assert keys == [] and parse_keys(rest + "中".encode()[2:]) == (["中"], b"")
    keys, rest = parse_keys(b"x\x1b[1;")
    assert keys == ["x"] and parse_keys(rest + b"5C") == (["C-<right>"], b"")


def test_sgr() -> None:
    base = {"fg": "#d4d4d4", "bg": "#1e1e1e"}
    assert sgr({}, base) == "\x1b[0;38;2;212;212;212;48;2;30;30;30m"
    assert sgr({"fg": "#ff0000", "weight": "bold", "slant": "italic", "underline": True}, base) == (
        "\x1b[0;38;2;255;0;0;48;2;30;30;30;1;3;4m"
    )


def read_until(fd: int, needle: str, timeout: float = 10.0) -> str:
    seen = ""
    deadline = time.monotonic() + timeout
    while needle not in seen:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(f"{needle!r} never appeared in:\n{seen[-2000:]}")
        ready, _, _ = select.select([fd], [], [], remaining)
        if ready:
            try:
                seen += os.read(fd, 65536).decode("utf-8", errors="replace")
            except OSError:
                break
    return seen


@pytest.mark.skipif(sys.platform == "win32", reason="needs a pseudo-terminal")
def test_tui_in_a_pseudo_terminal(tmp_path: Path) -> None:
    path = tmp_path / "poem.txt"
    path.write_text("first line\nsecond line\n")
    fd, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
    proc = subprocess.Popen(
        [sys.executable, "-m", "rig", "--tui", str(path)],
        stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
        env={**os.environ, "TERM": "xterm-256color", "RIG_COLOURS": "256"},
    )  # fmt: skip
    os.close(slave)
    try:
        out = read_until(fd, "poem.txt")  # the modeline is drawn last
        assert "\x1b[?1049h" in out and "first line" in out and "second line" in out
        # In a terminal of 256 colours: the nearest of them to the theme's, and no other kind.
        assert "\x1b[0;38;5;188;48;5;234m" in out and "38;2;" not in out
        os.write(fd, b"\x1b[B\x1b[F")  # down, end
        os.write(fd, b" edited in a terminal")
        read_until(fd, "second line edited in a terminal")
        os.write(fd, b"\x1f")  # C-_ undoes the last short run of typing: one character here
        read_until(fd, "L2 C31")
        os.write(fd, b"\x1bx")  # M-x: a prompt, with completion
        read_until(fd, "M-x")
        os.write(fd, b"buffer_st")
        listed = read_until(fd, "buffer_start")
        assert "48;5;235m buffer_start" in listed  # a candidate, on the popup's ground
        os.write(fd, b"\r")
        read_until(fd, "L1 C0")
        os.write(fd, b"\x15" + b"3x")  # C-u 3 x
        read_until(fd, "xxxfirst line")
        os.write(fd, b"\x18\x13")  # C-x C-s
        read_until(fd, "Wrote ")
        os.write(fd, b"\x11")  # C-q quits
        tail = read_until(fd, "\x1b[?1049l")
        assert "\x1b[?25h" in tail
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        os.close(fd)
    assert path.read_text() == "xxxfirst line\nsecond line edited in a termina\n"


def test_geometry_comparison_against_the_reference_frontend() -> None:
    """The tool behind Gate C, run against a frontend that is the reference layout itself."""
    import time

    from rig.testing import running_engine
    from rig.testing.headless import HeadlessUI
    from rig.tools import geometry_check

    assert max(len(line) for line in geometry_check.sample_text().split("\n")) > 500
    with running_engine() as path, HeadlessUI(path, rows=24, cols=63) as ui:
        ui.eval(
            "from rig.tools import geometry_check as _gc\n"
            f"_g = ed.buffers.new('geometry', _gc.sample_text()); ed.frames[{ui.frame_id}].window.show(_g)\n"
            "_geo = None"
        )
        gutter = ui.mono.gutter_width
        ui.client.eval(
            "async def _run():\n"
            "    global _geo\n"
            f"    _geo = await _gc.compare(ed.frames[{ui.frame_id}], {63 - gutter}, {ui.text_rows}, 1, 1, {gutter})\n"
            "ed.start_task(_run())"
        )
        deadline = time.monotonic() + 60
        while ui.client.eval("_geo is None") == "True":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        report = eval(ui.client.eval("_geo"))  # noqa: S307 - a repr from our own engine
        assert report["mismatched"] == 0, report["mismatches"][:5]
        assert report["total"] > 3000 and report["checked"]["move"] > 2500
        assert report["checked"]["line_edge"] > 100 and report["checked"]["rect"] > 20
        # And it does notice a frontend that lays out differently: one column narrower.
        ui.client.eval(
            "_geo = None\n"
            "async def _run():\n"
            "    global _geo\n"
            f"    _geo = await _gc.compare(ed.frames[{ui.frame_id}], {63 - gutter - 1}, {ui.text_rows}, 1, 1, {gutter})\n"
            "ed.start_task(_run())"
        )
        while ui.client.eval("_geo is None") == "True":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert eval(ui.client.eval("_geo['mismatched']")) > 500  # noqa: S307
        ui.client.notify("ui.detach")


def test_a_frontend_that_cannot_get_the_lines_gives_up_and_the_engine_falls_back() -> None:
    from rig.testing import NotReady, running_engine
    from rig.testing.headless import HeadlessUI

    def never(*args: object) -> object:
        raise NotReady("never")

    with running_engine() as path, HeadlessUI(path, rows=10, cols=40) as ui:
        ui.eval(
            f"_f = ed.buffers.new('f', 'one\\ntwo\\nthree'); ed.frames[{ui.frame_id}].window.show(_f)"
        )
        ui.client.defer_seconds = 0.05
        ui.client.request_handlers["layout.move"] = never
        started = time.monotonic()
        ui.keys("<down>")
        assert ui.cursors() == [(2, 0)]  # moved by logical line instead
        assert time.monotonic() - started < 2.0
        ui.client.notify("ui.detach")


# -- scrolling without the cursor (ENGINE 7.8) ----------------------------------


@pytest.fixture
def tall(engine_path: Path):  # noqa: ANN201
    """A view of five rows on a buffer of thirty lines."""
    from rig.testing.headless import HeadlessUI

    with HeadlessUI(engine_path, rows=7, cols=40) as ui:
        lines = "\\n".join(f"line {n}" for n in range(1, 31))
        ui.eval(
            f"_w = ed.frames[{ui.frame_id}].window; _s = ed.buffers.new('scroll', '{lines}');"
            " _w.show(_s)"
        )
        assert ui.mono.height == 5
        yield ui
        ui.client.notify("ui.detach")
        ui.client.eval("ed.buffers.kill(_s)")


def test_scroll_line_commands_leave_the_cursor_until_it_would_leave_the_view(tall) -> None:  # noqa: ANN001
    ui = tall
    ui.keys("<down>", "<down>", "<right>", "<right>")
    assert ui.cursors() == [(3, 2)] and ui.mono.viewport()[:2] == (1, 5)
    ui.keys("C-<down>", "C-<down>")
    assert ui.cursors() == [(3, 2)] and ui.mono.viewport()[:2] == (3, 7)
    ui.keys("C-<down>")  # the cursor's row leaves: it goes to the first row, in its column
    assert ui.cursors() == [(4, 2)] and ui.mono.viewport()[:2] == (4, 8)
    ui.keys("C-<up>")
    assert ui.cursors() == [(4, 2)] and ui.mono.viewport()[:2] == (3, 7)
    ui.keys("C-u", "4", "C-<down>")
    assert ui.cursors() == [(7, 2)] and ui.mono.viewport()[:2] == (7, 11)
    ui.keys("C-u", "9", "C-<up>")  # as far as the top, and the cursor to the last row
    assert ui.cursors() == [(5, 2)] and ui.mono.viewport()[:2] == (1, 5)


def test_scrolling_keeps_a_selection_and_the_other_cursors(tall) -> None:  # noqa: ANN001
    ui = tall
    ui.eval("_w.selections.set([(7, 9), (14, 14)], 0)")  # "li[ne]" on line 2, a cursor on line 3
    ui.keys("C-<down>")
    assert ui.mono.viewport()[:2] == (2, 6)
    assert eval(ui.client.eval("_w.selections.ranges()")) == [(7, 9), (14, 14)]  # noqa: S307


def test_scrolling_the_head_of_a_selection_out_of_view_keeps_its_anchor(tall) -> None:  # noqa: ANN001
    ui = tall
    ui.eval("_w.selections.set([(_s.line_start(4) + 2, 2)])")  # from line 4 back to line 1
    ui.keys("C-<down>", "C-<down>")  # line 1 leaves the view, and the head goes to line 3
    assert ui.mono.viewport()[:2] == (3, 7)
    assert eval(
        ui.client.eval("_w.selections.ranges() == [(_s.line_start(4) + 2, _s.line_start(3) + 2)]")
    )  # noqa: S307
    ui.eval("_w.selections.set([(2, _s.line_start(8) + 2)])")  # from line 1 on to line 8
    ui.keys("C-<up>")  # line 8 is below the view now, and the head goes to line 6
    assert ui.mono.viewport()[:2] == (2, 6)
    assert eval(ui.client.eval("_w.selections.ranges() == [(2, _s.line_start(6) + 2)]"))  # noqa: S307


def test_scrolling_changes_no_text_and_makes_no_undo_step(tall) -> None:  # noqa: ANN001
    ui = tall
    ui.type("x")
    ui.keys("C-<down>", "C-<down>", "C-/")
    assert ui.client.eval("_s.line_text(1)") == "'line 1'"


def test_a_frontend_that_cannot_scroll_is_told_so(tall) -> None:  # noqa: ANN001
    ui = tall
    del ui.client.request_handlers["layout.scroll"]
    ui.keys("<down>", "C-<down>")
    assert ui.cursors() == [(2, 0)] and ui.mono.viewport()[:2] == (1, 5)
    assert ui.message == "This frontend did not scroll the view"


def test_recenter_puts_the_cursor_line_in_the_middle_then_the_top_then_the_bottom(tall) -> None:  # noqa: ANN001
    ui = tall
    ui.eval("_w.selections.set([(_s.line_start(15), _s.line_start(15))])")
    assert ui.cursors() == [(15, 0)]
    ui.keys("C-l")
    assert ui.mono.viewport()[:2] == (13, 17)
    ui.keys("C-l")
    assert ui.mono.viewport()[:2] == (15, 19)
    ui.keys("C-l")
    assert ui.mono.viewport()[:2] == (11, 15)
    ui.keys("C-l")
    assert ui.mono.viewport()[:2] == (13, 17)
    ui.keys("C-l", "<right>", "C-l")  # another command between: the middle again
    assert ui.mono.viewport()[:2] == (13, 17)
    assert ui.cursors() == [(15, 1)]


# -- colours in a terminal (doc/THEMES.md T17) --------------------------------


def test_the_terminal_says_what_colours_it_has() -> None:
    from rig.frontends.tui import colour_depth

    assert colour_depth({"COLORTERM": "truecolor"}) == "truecolor"
    assert colour_depth({"COLORTERM": "24bit"}) == "truecolor"
    assert colour_depth({"TERM": "xterm-256color"}) == "256"
    assert colour_depth({}) == "256"
    # What the user says comes before what the terminal says.
    assert colour_depth({"COLORTERM": "truecolor", "RIG_COLOURS": "256"}) == "256"
    assert colour_depth({"RIG_COLOURS": "truecolor"}) == "truecolor"
    assert colour_depth({"RIG_COLOURS": "nonsense", "COLORTERM": "truecolor"}) == "truecolor"


def test_the_nearest_of_256_colours() -> None:
    from rig.frontends.tui import nearest_256

    assert nearest_256(0, 0, 0) == 16 and nearest_256(255, 255, 255) == 231
    assert nearest_256(255, 0, 0) == 196 and nearest_256(0, 0, 255) == 21
    assert nearest_256(95, 135, 175) == 67  # a colour of the cube is itself
    # A grey is one of the greys, which are finer than the cube's.
    assert nearest_256(30, 30, 30) == 234 and nearest_256(128, 128, 128) == 244
    assert nearest_256(212, 212, 212) == 188  # here the cube's (215) is the nearer
    assert nearest_256(63, 63, 63) == 237  # Zenburn's ground
    assert all(
        16 <= nearest_256(r, g, b) <= 255 for r in (0, 77, 200) for g in (3, 140) for b in (9, 250)
    )


def test_sgr_in_256_colours() -> None:
    base = {"fg": "#d4d4d4", "bg": "#1e1e1e"}
    assert sgr({}, base, "256") == "\x1b[0;38;5;188;48;5;234m"
    assert sgr({"fg": "#f00", "weight": "bold"}, base, "256") == "\x1b[0;38;5;196;48;5;234;1m"
    assert sgr({"fg": "#f00"}, base) == "\x1b[0;38;2;255;0;0;48;2;30;30;30m"  # three digits too


def test_the_selection_a_rows_face_and_a_gutter_mark_are_drawn(engine_path: Path) -> None:
    from rig.testing.headless import HeadlessUI

    with HeadlessUI(engine_path, rows=8, cols=40) as ui:
        ui.eval(
            f"_w = ed.frames[{ui.frame_id}].window; _b = ed.buffers.new('faces.txt'); "
            "_b.insert(0, 'one two\\nthree\\nfour\\n'); _w.show(_b); ed.options.theme = 'dark'"
        )
        ui.keys("C-a", "S-<right>", "S-<right>", "S-<right>")
        selection = ui.model.faces[ui.model.ui_faces["selection"]]
        assert selection == {"bg": "#264f78"}
        row = ui.compose()[0]
        drawn = [(text, ui.face_attrs(face).get("bg")) for text, face in row]
        # The line number in the gutter's face, then "one" on the selection's ground.
        assert [text for text, _ in drawn[:10]] == list(" 1 one two")
        assert [bg for _, bg in drawn[3:6]] == ["#264f78"] * 3
        assert [bg for _, bg in drawn[6:10]] == ["#1e1e1e"] * 4  # the default face's
        assert ui.face_attrs(row[1][1]) == ui.model.faces[ui.model.ui_faces["gutter"]]
        # An empty line that is selected shows it: the end of a line is a cell.
        ui.eval("_b.insert(_b.line_end(1), '\\n'); ed.update_frames()")
        ui.keys("C-a", "S-<down>", "S-<down>")
        ui.idle()
        first, blank, after = (
            [(text, ui.face_attrs(face).get("bg")) for text, face in line]
            for line in ui.compose()[:3]
        )
        assert first[10] == (" ", "#264f78") and first[11][1] == "#1e1e1e"  # after "one two"
        assert blank[3] == (" ", "#264f78") and blank[4][1] == "#1e1e1e"
        assert after[3] == ("t", "#1e1e1e")  # the cursor's line, not selected
        ui.eval("_b.delete(_b.line_end(1), _b.line_end(1) + 1); ed.update_frames()")
        ui.keys("C-a")
        # A row of a diff: its face is under the text and runs to the edge of
        # the window, and the mark in the gutter is in its own face.
        ui.eval(
            "ed.options.gutter_columns = ['signs', 'numbers']\n"
            "_b.layer('test').add(_b.line_start(2), _b.line_end(2), line={'face': 'diff-added'},"
            " gutter={'column': 'signs', 'text': '+', 'face': 'added'})\ned.update_frames()"
        )
        ui.idle()
        row = ui.compose()[1]
        texts = "".join(text for text, _ in row)
        assert texts.rstrip() == "+  2 three"
        assert ui.face_attrs(row[0][1]) == {"fg": "#73c991"}
        at = texts.index("three")
        assert all(ui.face_attrs(face).get("bg") == "#203a26" for _, face in row[at:])
        assert ui.face_attrs(ui.compose()[2][at][1]).get("bg") != "#203a26"
        ui.eval("ed.options.gutter_columns = ['numbers']; _b.layer('test').clear()")
        ui.client.notify("ui.detach")


def test_faces_laid_over_one_another() -> None:
    from rig.frontends.session import Session

    session = Session.__new__(Session)
    session._combined, session._parts = {}, {}  # pyright: ignore[reportPrivateUsage]

    class Model:
        faces = {
            0: {"fg": "#000000"},
            1: {"bg": "#111111"},
            2: {"fg": "#222222"},
            3: {"bg": "#333333"},
        }

    session.model = Model()  # type: ignore[assignment]
    assert session.combine(0, 2, 0) == 2 and session.combine(0, 0) == 0
    both = session.combine(1, 2, 3)
    assert both < -99 and session.combine(1, 2, 3) == both and session.combine(1, 2) != both
    assert session.face_attrs(both) == {"bg": "#333333", "fg": "#222222"}
    assert session.face_attrs(2) == {"fg": "#222222"}
