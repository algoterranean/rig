"""Comparing two texts (WORKSPACE.md section 8): the blocks and what differs
inside a line, the commands that compare files and buffers, and the copying
of a block from one side to the other.  The diff against git is in
`test_git.py`."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import diff
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- the comparison, with no engine ------------------------------------------------------


def changed(old: str, new: str, **how: Any) -> list[diff.Block]:
    return [block for block in diff.compare(old, new, **how) if block[0] != "equal"]


def test_blanks_can_be_ignored() -> None:
    old, new = "if x:\n    go()\nend\n", "if x:\n\tgo( )\nend  \n"
    assert changed(old, new) == [("replace", 1, 3, 1, 3)]
    # Indentation and blanks at the end are nothing; a blank where there was none is.
    assert changed(old, new, ignore_blanks=True) == [("replace", 1, 2, 1, 2)]
    assert changed("a  b\n", " a b\n", ignore_blanks=True) == []
    assert changed("ab\n", "a b\n", ignore_blanks=True) == [("replace", 0, 1, 0, 1)]


def marked(old: str, new: str) -> tuple[list[str], list[str]]:
    """The pieces of OLD and of NEW that `inline` says differ."""
    ours, theirs = diff.inline(old, new)
    return [old[a:b] for a, b in ours], [new[a:b] for a, b in theirs]


def test_the_characters_that_differ_inside_a_line() -> None:
    assert marked("total = count_a + 1", "total = count_b + 1") == (["a"], ["b"])
    assert marked("call(one, two)", "call(one, three, two)") == ([], ["three, "])
    assert marked("return the value", "return value") == (["the "], [])
    assert marked("x = 10", "x = 25") == (["10"], ["25"])
    # What begins or ends both alike is not marked: a word that only grew
    # has what was added to it.
    assert marked("name", "names") == ([], ["s"])
    assert marked("x = 10", "x = 250") == (["1"], ["25"])


def test_what_differs_in_a_block_of_several_lines() -> None:
    old = "def area(w, h):\n    return w * h"
    new = "def area(width, h):\n    return width * h"
    assert marked(old, new) == ([], ["idth", "idth"])
    assert marked("a = 1\nb = 2", "a = 1\nc = 3\nb = 2") == ([], ["c = 3\n"])


def test_two_different_texts_have_nothing_marked_inside() -> None:
    # The indentation and the blanks are all they share, which is nothing.
    assert diff.inline("    alpha beta gamma", "    delta epsilon zeta") == ([], [])
    assert diff.inline("one", "two") == ([], [])
    # Blanks alone can differ.
    assert marked("a  b", "a b") == ([" "], [])
    long = "word " * (diff.INLINE_MAX_CHARS // 5)
    assert diff.inline(long + "x", long + "y") == ([], [])


def test_a_text_of_one_word_over_and_over_is_not_looked_into() -> None:
    # Every piece of one side is the same as thousands of the other's, and
    # finding what matches would take seconds.
    old, new = "x," * 4900 + "a", "x," * 4900 + "b"
    assert len(old) + len(new) < diff.INLINE_MAX_CHARS
    started = time.monotonic()
    assert diff.inline(old, new) == ([], [])
    assert time.monotonic() - started < 0.5
    # A few hundred repeats are few enough.
    assert marked("x," * 300 + "a", "x," * 300 + "b") == (["a"], ["b"])


# -- against a running engine ------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=14, cols=90) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


OLD = "one\ntwo\nthree\nfour\nfive\n"
NEW = "one\nTWO and two\nthree\nfive\nsix\nseven\n"


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    old, new = tmp_path / "old.txt", tmp_path / "new.txt"
    old.write_text(OLD)
    new.write_text(NEW)
    return old.resolve(), new.resolve()


def marks(ui: HeadlessUI, which: str) -> list[tuple[int, str]]:
    """(line, face) of every marked line of a side of the diff."""
    return value(
        ui,
        f"sorted((_f.diff.{which}_buffer.line_offset(s.start)[0], s.props['line']['face']) "
        f"for s in _f.diff.{which}_buffer.layer(_f.diff.layer) if 'line' in s.props)",
    )


def inside(ui: HeadlessUI, which: str) -> list[str]:
    """The text of every range marked inside a line of a side of the diff."""
    return value(
        ui,
        f"[_f.diff.{which}_buffer[s.start:s.end] for s in "
        f"_f.diff.{which}_buffer.layer(_f.diff.layer) if s.props.get('face')]",
    )


def texts(ui: HeadlessUI) -> tuple[str, str]:
    return value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)")


def at_line(ui: HeadlessUI, which: str, line: int) -> None:
    ui.eval(
        f"_v = _f.diff.{which}; _f.focus_view(_v); _p = _v.buffer.line_start({line}); "
        "_v.selections.set([(_p, _p)])"
    )


def test_two_files_are_compared_and_both_can_be_edited(
    ui: HeadlessUI, pair: tuple[Path, Path]
) -> None:
    ui.call("diff.files", str(pair[0]), str(pair[1]))
    assert value(ui, "[w.buffer.name for w in _f.windows()]") == ["old.txt", "new.txt"]
    assert value(ui, "(_f.focus is _f.diff.new, _f.diff.temporary)") == (True, [])
    assert value(ui, "(_f.diff.old_buffer.read_only, _f.diff.new_buffer.read_only)") == (
        False,
        False,
    )
    assert marks(ui, "old") == [(2, "diff-changed"), (4, "diff-removed")]
    assert marks(ui, "new") == [(2, "diff-changed"), (5, "diff-added"), (6, "diff-added")]
    assert ui.message == "old.txt ↔ new.txt. 3 changes."
    # Inside the changed line, what differs has a face of its own.
    assert (inside(ui, "old"), inside(ui, "new")) == ([], ["TWO and "])
    # An edit to the left side is seen, as one to the right side is.
    ui.eval("_b = _f.diff.old_buffer; _b.replace(_b.line_start(4), _b.line_start(5), '')")
    wait_for(lambda: marks(ui, "old") == [(2, "diff-changed")], "the left side's edit being seen")
    ui.eval("_b = _f.diff.new_buffer; _b.replace(_b.line_start(2), _b.line_end(2), 'two')")
    wait_for(lambda: marks(ui, "new") == [(5, "diff-added"), (6, "diff-added")], "the right's")
    ui.call("diff.close")
    assert value(ui, "(_f.diff, [w.buffer.name for w in _f.windows()])") == (None, ["new.txt"])
    # Both files are still open: neither buffer was made for the diff.
    assert value(ui, "[ed.buffers.get(n) is not None for n in ('old.txt', 'new.txt')]") == [
        True,
        True,
    ]


def test_what_files_cannot_be_compared(ui: HeadlessUI, pair: tuple[Path, Path]) -> None:
    ui.call("diff.files", str(pair[0]), str(pair[0]))
    assert ui.message == "That is the same file twice"
    ui.call("diff.files", str(pair[0]), str(pair[0].parent))
    assert ui.message.endswith("is a directory")
    ui.call("diff.files", str(pair[0]), str(pair[0].parent / "none.txt"))
    assert ui.message.endswith("none.txt does not exist")
    assert value(ui, "_f.diff") is None


def test_two_buffers_are_compared(ui: HeadlessUI) -> None:
    ui.eval("ed.buffers.new('left', 'a\\nb\\nc\\n'); ed.buffers.new('right', 'a\\nB\\nc\\nd\\n')")
    ui.call("diff.buffers", "left", "right")
    assert marks(ui, "old") == [(2, "diff-changed")]
    assert marks(ui, "new") == [(2, "diff-changed"), (4, "diff-added")]
    ui.call("diff.buffers", "left", "left")
    assert ui.message == "That is the same buffer twice"
    ui.call("diff.buffers", "left", "nobody")
    assert ui.message == "There is no buffer called nobody"


def test_a_buffer_against_its_file_shows_what_is_unsaved(
    ui: HeadlessUI, pair: tuple[Path, Path]
) -> None:
    ui.open(pair[0])
    ui.eval("_b = ed.buffers.get('old.txt'); _b.insert(_b.line_start(3), 'new line\\n')")
    ui.call("diff.with_file")
    assert texts(ui) == (OLD, "one\ntwo\nnew line\nthree\nfour\nfive\n")
    assert value(ui, "(_f.diff.old_buffer.name, _f.diff.old_buffer.read_only)") == (
        "*old.txt (on disk)*",
        True,
    )
    assert marks(ui, "new") == [(3, "diff-added")] and marks(ui, "old") == []
    # The disk's side cannot be given to; the buffer can take from it.
    ui.call("diff.give")
    assert ui.message == "The other side cannot be changed: *old.txt (on disk)* is read-only"
    ui.call("diff.take")
    assert texts(ui)[1] == OLD and ui.message == "Took the block. The two are now the same."
    # The disk's side can be compared with another buffer.  It was made for
    # this diff, and it is kept for the next one and goes with that.
    ui.eval("ed.buffers.new('other', 'one\\nthree\\n')")
    ui.call("diff.buffers", "*old.txt (on disk)*", "other")
    assert value(ui, "ed.buffers.get('*old.txt (on disk)*') is _f.diff.old_buffer")
    assert texts(ui) == (OLD, "one\nthree\n")
    assert value(ui, "[w.buffer.name for w in _f.windows()]") == ["*old.txt (on disk)*", "other"]
    ui.call("diff.close")
    assert value(ui, "ed.buffers.get('*old.txt (on disk)*')") is None
    ui.eval("ed.buffers.new('scratch', 'x')")
    ui.call("buffers.switch", "scratch")
    ui.call("diff.with_file")
    assert ui.message == "The buffer has no file"


def test_a_block_is_taken_and_undone_in_one_step(ui: HeadlessUI, pair: tuple[Path, Path]) -> None:
    ui.call("diff.files", str(pair[0]), str(pair[1]))
    # It opens at the first change, in the new side.
    ui.call("diff.take")
    assert texts(ui) == (OLD, "one\ntwo\nthree\nfive\nsix\nseven\n")
    assert ui.message == "Took the block. 2 left."
    assert marks(ui, "new") == [(5, "diff-added"), (6, "diff-added")]  # compared at once
    ui.call("undo")
    assert texts(ui) == (OLD, NEW)
    # A block that this side has no lines of: the cursor is on the line after it.
    ui.call("diff.next_change")
    assert value(ui, "_f.focus.buffer.line_offset(_f.focus.cursor.pos)[0]") == 4
    ui.call("diff.take")
    assert texts(ui)[1] == "one\nTWO and two\nthree\nfour\nfive\nsix\nseven\n"
    # A block that the other side has no lines of goes.
    ui.call("diff.next_change")
    ui.call("diff.take")
    assert texts(ui)[1] == "one\nTWO and two\nthree\nfour\nfive\n"
    ui.call("undo")
    ui.call("undo")
    assert texts(ui) == (OLD, NEW)
    at_line(ui, "new", 1)
    ui.call("diff.take")
    assert ui.message == "The two sides are the same here" and texts(ui) == (OLD, NEW)


def test_a_block_is_given_to_the_other_side(ui: HeadlessUI, pair: tuple[Path, Path]) -> None:
    ui.call("diff.files", str(pair[0]), str(pair[1]))
    ui.call("diff.give")
    assert texts(ui) == ("one\nTWO and two\nthree\nfour\nfive\n", NEW)
    assert ui.message == "Gave the block. 2 left."
    # It is the other buffer's edit: undone there, in one step.
    assert value(ui, "_f.focus is _f.diff.new")
    ui.eval("_f.focus_view(_f.diff.old)")
    ui.call("undo")
    assert texts(ui) == (OLD, NEW)
    # Undo puts back the selections that the other window had, and redo the cursor at the block.
    ui.eval("_v = _f.diff.old; _v.selections.set([(1, 3), (9, 9)])")
    ui.eval("_f.focus_view(_f.diff.new)")
    at_line(ui, "new", 2)
    ui.call("diff.give")
    ui.eval("_f.focus_view(_f.diff.old)")
    ui.call("undo")
    assert texts(ui) == (OLD, NEW)
    assert value(ui, "_f.diff.old.selections.ranges()") == [(1, 3), (9, 9)]
    # From the old side, giving is what taking is from the new.
    at_line(ui, "old", 4)
    ui.call("diff.give")
    assert texts(ui) == (OLD, "one\nTWO and two\nthree\nfour\nfive\nsix\nseven\n")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("a\nb", "a\nb\nc"),  # lines added after a last line that has no line end
        ("a\nb\nc", "a"),  # lines removed up to the end
        ("a\nb", "a\nB"),  # the last line changed
        ("a", "b\nc"),  # everything
        ("a\nb\n", "b\n"),  # the first line removed
        ("", "a\nb\n"),  # from nothing
    ],
)
def test_taking_and_giving_at_the_ends_of_a_text(ui: HeadlessUI, old: str, new: str) -> None:
    for command, result in (("diff.take", (old, old)), ("diff.give", (new, new))):
        ui.eval(f"ed.buffers.new('l', {old!r}); ed.buffers.new('r', {new!r})")
        ui.call("diff.buffers", "l", "r")
        ui.call(command)
        assert texts(ui) == result, command
        assert value(ui, "_f.diff.changes()") == []
        ui.call("diff.close")
        ui.eval("ed.buffers.kill(ed.buffers.get('l')); ed.buffers.kill(ed.buffers.get('r'))")


def test_an_edit_not_yet_compared_is_compared_before_a_block_is_taken(ui: HeadlessUI) -> None:
    ui.eval("ed.buffers.new('l', 'a\\nb\\nc\\n'); ed.buffers.new('r', 'a\\nB\\nc\\n')")
    ui.call("diff.buffers", "l", "r")
    # Two lines go in above the block, and the command comes before the pause is over.
    ui.eval("_f.diff.new_buffer.insert(0, 'x\\ny\\n')")
    at_line(ui, "new", 4)
    ui.call("diff.take")
    assert texts(ui) == ("a\nb\nc\n", "x\ny\na\nb\nc\n")


def test_the_option_to_ignore_blanks_compares_again(ui: HeadlessUI) -> None:
    ui.eval("ed.buffers.new('l', 'a\\n  b\\nc\\n'); ed.buffers.new('r', 'a\\n\\tb\\nC\\n')")
    ui.call("diff.buffers", "l", "r")
    assert marks(ui, "new") == [(2, "diff-changed"), (3, "diff-changed")]
    ui.eval("ed.options.diff_ignore_whitespace = True")
    assert marks(ui, "new") == [(3, "diff-changed")]
    at_line(ui, "new", 2)
    ui.call("diff.take")
    assert ui.message == "The two sides are the same here"


def test_the_old_names_of_the_commands_still_work(ui: HeadlessUI) -> None:
    ui.eval("ed.buffers.new('l', 'a\\nb\\nc\\n'); ed.buffers.new('r', 'a\\nB\\nc\\nd\\n')")
    ui.call("diff.buffers", "l", "r")
    ui.call("git.next_change")
    assert ui.message == "Change 2 of 2"
    ui.call("git.previous_change")
    assert ui.message == "Change 1 of 2"
    ui.call("git.close_diff")
    assert value(ui, "_f.diff") is None
