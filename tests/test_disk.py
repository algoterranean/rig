"""Files that change on disk under their buffers (ALG-25): what is changed in
a buffer to make it the file again, and when the disk is looked at."""

from __future__ import annotations

import os
import random
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import disk
from rig.disk import hunks, patched
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.text.buffer import Buffer, BufferList, stamp_of

# -- what is changed -------------------------------------------------------------------


def test_the_same_text_needs_no_change() -> None:
    assert hunks("", "") == []
    assert hunks("a\nb\n", "a\nb\n") == []


def test_only_what_differs_is_changed() -> None:
    old = "one\nfoo = 1\nthree\n"
    # A changed line keeps what it begins and ends with, and lines that are
    # in both are in no change.
    assert hunks(old, "one\nfoo = 2\nthree\n") == [(10, 11, "2")]
    assert hunks(old, "one\nfoo = 1\nthree\nfour\n") == [(18, 18, "four\n")]
    assert hunks(old, "zero\none\nfoo = 1\n") == [(0, 0, "zero\n"), (12, 18, "")]
    assert hunks("no newline", "no newline\n") == [(10, 10, "\n")]
    assert hunks("a\nb\n", "") == [(0, 4, "")]


def test_a_marker_in_text_that_did_not_change_stays_on_it() -> None:
    lines = [f"line {n}" for n in range(1, 101)]
    buffer = Buffer("t", "\n".join(lines) + "\n")
    marker = buffer.marker(buffer.position(50, 3))
    new = ["a new first line", *lines[:9], "LINE TEN", *lines[10:79], *lines[80:]]
    for start, end, text in reversed(hunks(buffer.text, "\n".join(new) + "\n")):
        buffer.replace(start, end, text)
    assert buffer.text == "\n".join(new) + "\n"
    assert buffer.line_offset(marker.pos) == (51, 3)  # one line was put in above it
    assert buffer.line_text(51) == "line 50"


def _fuzz(seed: int, rounds: int) -> None:
    rng = random.Random(seed)
    words = ["a", "b", "", "x = 1", "}", "é𝄞", "tab\there", "only-1", "only-2", "only-3"]

    def text() -> str:
        body = "\n".join(rng.choice(words) for _ in range(rng.randrange(0, 14)))
        return body + rng.choice(["", "\n"])

    for _ in range(rounds):
        old, new = text(), text()
        changes = hunks(old, new)
        assert patched(old, changes) == new, (old, new, changes)
        assert all(a[1] <= b[0] for a, b in zip(changes, changes[1:], strict=False)), changes


@pytest.mark.parametrize("small", [2_000, 6, 0])
def test_the_changes_make_the_new_text_of_the_old(
    small: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # With a low limit every text is "long", and goes by the lines that are once in each.
    monkeypatch.setattr(disk, "SMALL", small)
    _fuzz(small, 1500)


def test_a_long_text_is_compared_piece_by_piece() -> None:
    rng = random.Random(7)
    lines = [f"line {n} " + rng.choice(["", "}", "x"]) for n in range(30_000)]
    new = list(lines)
    new[5] = "changed"
    new[15_000:15_002] = ["one", "two", "three"]
    del new[29_990]
    old_text, new_text = "\n".join(lines), "\n".join(new)
    began = time.perf_counter()
    changes = hunks(old_text, new_text)
    assert time.perf_counter() - began < 5  # it takes a fraction of a second
    assert len(changes) == 3  # and finds the three places, not one change from first to last
    assert patched(old_text, changes) == new_text


def test_very_many_changes_are_made_as_one() -> None:
    old = "".join(f"{n}\nsame\n" for n in range(disk.MAX_HUNKS + 50))
    new = "".join(f"{n}!\nsame\n" for n in range(disk.MAX_HUNKS + 50))  # every other line
    assert len(hunks(old, new)) == 1
    assert patched(old, hunks(old, new)) == new


# -- the stamp a buffer keeps ------------------------------------------------------------


def test_a_buffer_knows_its_file_as_it_read_it_and_as_it_wrote_it(tmp_path: Path) -> None:
    file = tmp_path / "f.txt"
    file.write_text("one\n")
    buffers = BufferList()
    buffer = buffers.visit(file)
    assert buffer.disk_stamp == stamp_of(file) is not None
    buffer.insert(0, "zero\n")
    buffer.save()
    assert buffer.disk_stamp == stamp_of(file)
    assert buffers.visit(tmp_path / "not-there.txt").disk_stamp is None
    assert Buffer("no file").disk_stamp is None


# -- a running editor --------------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def wait_for(predicate: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError(f"waited {timeout} s for {what}")
        time.sleep(0.01)


def write(file: Path, text: str) -> None:
    """Write FILE as another program would, at a time that is not the one it had."""
    before = stamp_of(file)
    file.write_bytes(text.encode())
    if before is not None and stamp_of(file) == before:  # a coarse clock, and the same size
        os.utime(file, ns=(before[0] + 1_000_000, before[0] + 1_000_000))


@pytest.fixture
def ui() -> Iterator[HeadlessUI]:
    with running_engine() as path, HeadlessUI(path, rows=14, cols=70) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


def no_timer(ui: HeadlessUI) -> None:
    """Stop the looking that goes by the clock, so that a test sees what else looks."""
    ui.eval("ed.options.auto_revert_interval = 3600.0\ned.disk._timer.cancel()\ned.disk._arm()")


def look(ui: HeadlessUI) -> None:
    """Look at the disk, and wait until that is done."""
    ui.eval("ed.disk.look()")
    wait_for(lambda: not value(ui, "ed.disk._looking"), "the look at the disk")
    ui.idle()


def text(ui: HeadlessUI, name: str) -> str:
    return value(ui, f"ed.buffers.get({name!r}).text")


def test_a_file_that_changes_is_read_again_unasked(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\ntwo\n")
    ui.open(file)
    # The first look was set for the default interval: set it again for this one.
    ui.eval("ed.options.auto_revert_interval = 0.1\ned.disk._timer.cancel()\ned.disk._arm()")
    write(file, "one\ntwo\nthree\n")
    wait_for(lambda: text(ui, "a.txt") == "one\ntwo\nthree\n", "the buffer to be read again")
    ui.idle()
    assert value(ui, "ed.buffer.modified") is False
    assert "a.txt changed on disk" in ui.message
    assert ui.lines_of(ui.view)[:3] == ["one", "two", "three"]
    # It is one step to undo, and what is undone is then unsaved.
    ui.call("undo")
    assert value(ui, "(ed.buffer.text, ed.buffer.modified)") == ("one\ntwo\n", True)


def test_the_cursor_and_the_lines_on_screen_stay_where_they_were(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    lines = [f"line {n}" for n in range(1, 301)]
    file = tmp_path / "long.txt"
    file.write_text("\n".join(lines) + "\n")
    ui.open(file)
    no_timer(ui)
    ui.call("goto_line", 150)
    ui.keys("C-f", "C-f")
    first = value(ui, "_f.window.viewport[0]")
    assert first > 100 and ui.cursors() == [(150, 2)]
    # Three lines go in above what is on screen, one is taken out below it,
    # and a line on screen changes after the cursor.
    new = [
        "new 1",
        "new 2",
        "new 3",
        *lines[:149],
        "line 150 changed",
        *lines[150:279],
        *lines[280:],
    ]
    write(file, "\n".join(new) + "\n")
    look(ui)
    assert text(ui, "long.txt") == "\n".join(new) + "\n"
    assert ui.cursors() == [(153, 2)]
    assert value(ui, "_f.window.viewport[0]") == first + 3  # the same lines are on screen
    shown = ui.lines_of(ui.view)
    assert "line 150 changed" in shown and f"line {first}" in shown


def test_a_buffer_with_unsaved_changes_is_left_alone(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    ui.type("mine ")
    write(file, "theirs\n")
    look(ui)
    assert text(ui, "a.txt") == "mine one\n"
    assert "has changes that are not saved" in ui.message
    said = value(ui, "len(ed.messages)")
    look(ui)
    assert value(ui, "len(ed.messages)") == said  # it is said once for each change to the file
    # Asked for, the file is read again whatever is unsaved, and that can be undone.
    ui.call("files.revert")
    assert value(ui, "(ed.buffer.text, ed.buffer.modified)") == ("theirs\n", False)
    ui.call("undo")
    assert text(ui, "a.txt") == "mine one\n"


def test_saving_is_not_taken_for_a_change_on_disk(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    ui.type("x")
    ui.keys("C-x", "C-s")
    said = value(ui, "len(ed.messages)")
    look(ui)
    assert value(ui, "len(ed.messages)") == said
    assert text(ui, "a.txt") == "xone\n"
    assert value(ui, "ed.buffer.undo.can_undo") is True


def test_only_the_project_that_is_showing_is_looked_at(ui: HeadlessUI, tmp_path: Path) -> None:
    alpha, beta = tmp_path / "alpha", tmp_path / "beta"
    for root in (alpha, beta):
        root.mkdir()
        (root / f"{root.name}.txt").write_text("old\n")
    ui.call("project.add", str(alpha))
    ui.open(alpha / "alpha.txt")
    ui.call("project.add", str(beta))
    ui.open(beta / "beta.txt")
    no_timer(ui)
    assert value(ui, "[b.name for b in ed.disk.watched()]") == ["beta.txt"]
    write(alpha / "alpha.txt", "new\n")
    write(beta / "beta.txt", "new\n")
    look(ui)
    assert (text(ui, "alpha.txt"), text(ui, "beta.txt")) == ("old\n", "new\n")
    # Switching to a project looks at its files.
    ui.call("project.switch", "alpha")
    wait_for(lambda: text(ui, "alpha.txt") == "new\n", "the project's file to be read again")


def test_coming_back_to_the_window_looks_at_the_disk(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    write(file, "two\n")
    ui.client.notify("input.focus", True)
    wait_for(lambda: text(ui, "a.txt") == "two\n", "the buffer to be read again")


def test_it_can_be_turned_off(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    ui.eval("ed.options.auto_revert = False")
    write(file, "two\n")
    look(ui)
    assert text(ui, "a.txt") == "one\n"
    ui.call("files.revert")  # by hand it is still read
    assert text(ui, "a.txt") == "two\n"


def test_a_file_that_goes_leaves_its_buffer_as_it_is(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    file.unlink()
    look(ui)
    assert text(ui, "a.txt") == "one\n"
    assert "no longer on disk" in ui.message
    said = value(ui, "len(ed.messages)")
    look(ui)
    assert value(ui, "len(ed.messages)") == said
    write(file, "back\n")
    look(ui)
    assert text(ui, "a.txt") == "back\n"


def test_a_file_found_empty_is_not_believed_at_once(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\ntwo\n")
    ui.open(file)
    no_timer(ui)
    ui.keys("C-n")
    # A program that writes in place empties the file first.
    write(file, "")
    look(ui)
    assert text(ui, "a.txt") == "one\ntwo\n"
    write(file, "one\ntwo\nthree\n")
    look(ui)
    assert text(ui, "a.txt") == "one\ntwo\nthree\n"
    assert ui.cursors() == [(2, 0)]
    # One that stays empty is believed after a while.
    ui.eval("import rig.disk\nrig.disk.EMPTY_WAIT = 0.05")
    write(file, "")
    look(ui)
    assert text(ui, "a.txt") == "one\ntwo\nthree\n"
    time.sleep(0.06)
    look(ui)
    assert text(ui, "a.txt") == ""


def test_how_the_file_is_written_is_read_again_too(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\ntwo\n")
    ui.open(file)
    no_timer(ui)
    write(file, "one\r\ntwo\r\nthree\r\n")
    look(ui)
    assert value(ui, "(ed.buffer.text, ed.buffer.newline)") == ("one\ntwo\nthree\n", "\r\n")


def test_a_picture_that_is_written_again_is_shown_again(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "pic.png"
    file.write_bytes(b"\x89PNG" + b"0" * 10)
    ui.open(file)
    no_timer(ui)
    before = value(ui, "_f.window.info()['media']['version']")
    assert "14 bytes" in text(ui, "pic.png")
    file.write_bytes(b"\x89PNG" + b"0" * 96)
    look(ui)
    assert "100 bytes" in text(ui, "pic.png")
    assert value(ui, "_f.window.info()['media']['version']") != before
    assert value(ui, "(ed.buffer.modified, ed.buffer.read_only)") == (False, True)


def test_a_save_while_the_file_is_being_read_wins(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    # The reading waits, as it would for a long file, until the test lets it go on.
    ui.eval(
        "import threading, rig.disk as _d\n"
        "_was_read, _go, _real = threading.Event(), threading.Event(), _d._read\n"
        "def _slow(file, old):\n"
        "    found = _real(file, old)\n"
        "    _was_read.set()\n"
        "    _go.wait(10)\n"
        "    return found\n"
        "_d._read = _slow"
    )
    write(file, "theirs\n")
    tick = value(ui, "ed.buffer.tick")
    ui.eval("ed.disk.look()")
    # The save comes after the file was read: one that came before would make
    # what is read the saved text, which this is not about.
    wait_for(lambda: value(ui, "_was_read.is_set()"), "the file to be read")
    ui.keys("C-x", "C-s")
    ui.type("o")  # asked, because the file changed: the buffer is written over it
    ui.keys("<return>")  # the file is the buffer's text again
    ui.eval("_go.set()")
    wait_for(lambda: not value(ui, "ed.disk._looking"), "the look at the disk")
    # What was read is older than the save, and is not put in the buffer.
    assert file.read_text() == "one\n"
    assert value(ui, "(ed.buffer.text, ed.buffer.modified)") == ("one\n", False)
    assert value(ui, "ed.buffer.tick") == tick  # not even for a moment


def test_a_file_emptied_after_it_was_looked_at_is_not_believed_either(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\ntwo\n")
    ui.open(file)
    no_timer(ui)
    # Between the look that finds the file changed and the reading of it, a
    # program begins to write it again.
    ui.eval(
        "import rig.disk as _d\n"
        "_real = _d._read\n"
        "def _emptied(file, old):\n"
        "    file.write_bytes(b'')\n"
        "    return _real(file, old)\n"
        "_d._read = _emptied"
    )
    write(file, "one\ntwo\nthree\n")
    look(ui)
    assert text(ui, "a.txt") == "one\ntwo\n"
    ui.eval("_d._read = _real")
    look(ui)
    assert text(ui, "a.txt") == "one\ntwo\n"  # empty, and not for long enough yet
    write(file, "one\ntwo\nthree\n")
    look(ui)
    assert text(ui, "a.txt") == "one\ntwo\nthree\n"


def test_a_picture_replaced_by_one_of_the_same_size_and_time_is_shown_again(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "pic.png"
    file.write_bytes(b"\x89PNG" + b"0" * 10)
    ui.open(file)
    no_timer(ui)
    before = value(ui, "_f.window.info()['media']['version']")
    was = file.stat()
    other = tmp_path / "other.png"
    other.write_bytes(b"\x89PNG" + b"1" * 10)
    os.utime(other, ns=(was.st_atime_ns, was.st_mtime_ns))
    os.replace(other, file)
    now = file.stat()
    assert (now.st_mtime_ns, now.st_size) == (was.st_mtime_ns, was.st_size)
    look(ui)
    assert value(ui, "_f.window.info()['media']['version']") != before


# -- a save over a file that changed (ALG-41) ------------------------------------------


def changed_under(ui: HeadlessUI, file: Path) -> None:
    """Visit FILE, type in its buffer, and have another program write the file."""
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    ui.type("mine ")
    write(file, "theirs\n")


def answer(ui: HeadlessUI, typed: str) -> None:
    ui.keys("C-x", "C-s")
    assert ui.prompt is not None and "a.txt changed on disk since it was read" in ui.prompt
    ui.type(typed)
    ui.keys("<return>")


def test_a_buffer_knows_that_its_file_changed(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    buffer = BufferList().visit(file)
    assert not buffer.changed_on_disk()
    write(file, "two\n")
    assert buffer.changed_on_disk()
    buffer.save()
    assert not buffer.changed_on_disk()
    file.unlink()
    assert not buffer.changed_on_disk()  # nothing is there to write over
    absent = BufferList().visit(tmp_path / "new.txt")
    assert not absent.changed_on_disk()
    (tmp_path / "new.txt").write_text("made by another program\n")
    assert absent.changed_on_disk()
    assert not Buffer("no file").changed_on_disk()


def test_a_save_over_a_changed_file_can_overwrite_it(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    changed_under(ui, file)
    answer(ui, "o")
    assert file.read_text() == "mine one\n"
    assert value(ui, "ed.buffer.modified") is False
    assert ui.message.startswith("Wrote ")
    ui.type("x")
    ui.keys("C-x", "C-s")  # the file is the buffer's again: nothing is asked
    assert ui.prompt is None and file.read_text() == "mine xone\n"


def test_a_save_over_a_changed_file_can_be_cancelled(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    changed_under(ui, file)
    answer(ui, "q")
    assert file.read_text() == "theirs\n" and ui.message == "Not saved"
    assert value(ui, "ed.buffer.modified") is True
    answer(ui, "what")  # an answer that is none of them writes nothing either
    assert file.read_text() == "theirs\n"
    ui.keys("C-x", "C-s")
    ui.keys("C-g")
    assert ui.prompt is None and file.read_text() == "theirs\n"
    assert text(ui, "a.txt") == "mine one\n"


def test_a_save_over_a_changed_file_can_compare_first(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    changed_under(ui, file)
    answer(ui, "compare")  # the word is taken as its letter is
    assert file.read_text() == "theirs\n"
    assert value(ui, "ed.buffer.modified") is True
    # The file as it is on disk is at the left, and the buffer at the right.
    assert value(ui, "_f.diff is not None and _f.diff.old_buffer.text") == "theirs\n"
    assert value(ui, "_f.diff.new_buffer.name") == "a.txt"
    assert "Not saved" in ui.message
    # The file is still not the one the buffer read, so the next save asks again.
    answer(ui, "o")
    assert file.read_text() == "mine one\n"


def test_a_save_is_not_asked_about_when_the_file_is_gone_or_the_same(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    ui.type("a")
    ui.keys("C-x", "C-s")
    assert ui.prompt is None and file.read_text() == "aone\n"
    file.unlink()
    ui.type("b")
    ui.keys("C-x", "C-s")
    assert ui.prompt is None and file.read_text() == "abone\n"


def test_a_change_that_no_look_has_seen_is_asked_about_too(ui: HeadlessUI, tmp_path: Path) -> None:
    # The stamp is compared at the time of the save, not at the last poll,
    # and a buffer with nothing unsaved is asked about as well.
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    ui.eval("ed.options.auto_revert = False")
    write(file, "theirs\n")
    answer(ui, "q")
    assert file.read_text() == "theirs\n"


# -- saving unasked (ALG-41) -----------------------------------------------------------


def test_which_buffers_are_saved_unasked(tmp_path: Path) -> None:
    from rig.autosave import savable

    file = tmp_path / "a.txt"
    file.write_text("one\n")
    buffers = BufferList()
    buffer = buffers.visit(file)
    assert not savable(buffer)  # nothing in it is unsaved
    buffer.insert(0, "x")
    assert savable(buffer)
    write(file, "theirs\n")
    assert not savable(buffer)  # the file changed: `files.save` asks about that
    file.unlink()
    assert not savable(buffer)  # the file is gone
    new = buffers.visit(tmp_path / "new.txt")
    new.insert(0, "x")
    assert not savable(new)  # the first save of a new file is the user's
    loose = buffers.new("loose", "text")
    loose.insert(0, "x")
    assert not savable(loose)


def test_files_are_saved_when_the_window_loses_focus(ui: HeadlessUI, tmp_path: Path) -> None:
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    for file in (a, b):
        file.write_text("one\n")
        ui.open(file)
        ui.type("x")
    no_timer(ui)
    ui.client.notify("input.focus", False)
    ui.idle()
    assert a.read_text() == "one\n"  # the option is off unless it is set
    ui.eval("ed.options.auto_save = 'focus'")
    write(b, "theirs\n")
    ui.client.notify("input.focus", False)
    ui.idle()
    assert a.read_text() == "xone\n"
    assert b.read_text() == "theirs\n"  # not written over
    assert value(ui, "[b.modified for b in ed.buffers if b.file]") == [False, True]


def test_files_are_saved_after_a_pause_in_the_changes(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    ui.eval("ed.options.auto_save = 'delay'\ned.options.auto_save_delay = 0.3")
    began = time.monotonic()
    ui.type("abc")
    time.sleep(0.15)
    ui.type("d")  # the pause starts again at each change
    last = time.monotonic()
    if last - began < 0.28:
        assert file.read_text() == "one\n"
    wait_for(lambda: file.read_text() == "abcdone\n", "the save")
    assert time.monotonic() - last > 0.2
    assert value(ui, "ed.buffer.modified") is False


def test_a_save_that_was_not_asked_for_does_not_trim(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    no_timer(ui)
    ui.eval("ed.options.trim_trailing_whitespace = True\ned.options.auto_save = 'focus'")
    ui.keys("C-e")
    ui.type("  ")
    ui.client.notify("input.focus", False)
    ui.idle()
    assert file.read_text() == "one  \n"  # the spaces just typed are still there
    ui.type(" ")
    ui.keys("C-x", "C-s")
    assert file.read_text() == "one\n"
