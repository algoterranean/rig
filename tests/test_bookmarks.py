"""Bookmarks: the store, finding a place again, and the commands (ENGINE 7.6)."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import bookmarks
from rig.bookmarks import Bookmark, Bookmarks, locate, make
from rig.errors import RigError
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

TEXT = "def one():\n    return 1\n\n\ndef two():\n    return 2\n"

# -- finding the place again -------------------------------------------------------------


def test_a_bookmark_keeps_the_text_on_each_side_of_its_position() -> None:
    mark = make("two", "/src/f.py", TEXT, TEXT.index("def two"))
    assert (mark.pos, mark.line) == (26, 5)
    assert mark.before == TEXT[:26] and mark.after == "def two():\n    return 2\n"
    long = "x" * 100 + "|" + "y" * 100
    mark = make("mid", "/f", long, 100)
    assert mark.before == "x" * 40 and mark.after == "|" + "y" * 39
    assert make("past", "/f", "abc", 99).pos == 3  # a position past the end is the end


def test_an_unchanged_text_is_found_at_the_stored_offset() -> None:
    mark = make("two", "/f", TEXT, TEXT.index("def two"))
    assert locate(mark, TEXT) == (26, True)
    assert locate(make("empty", "/f", "", 0), "") == (0, True)


def test_a_bookmark_keeps_its_place_when_text_is_added_or_removed_above_it() -> None:
    mark = make("two", "/f", TEXT, TEXT.index("return 2"))
    longer = "import os\nimport sys\n\n" + TEXT
    assert locate(mark, longer) == (longer.index("return 2"), True)
    shorter = TEXT.replace("    return 1\n", "")
    assert locate(mark, shorter) == (shorter.index("return 2"), True)


def test_the_text_on_one_side_is_enough() -> None:
    mark = make("two", "/f", TEXT, TEXT.index("def two"))
    above = TEXT.replace("return 1", "return 'one'")  # what was before it changed
    assert locate(mark, above) == (above.index("def two"), True)
    below = "# new\n" + TEXT.replace("return 2", "return 'two'")  # and what was after it
    assert locate(mark, below) == (below.index("def two"), True)


def test_the_nearest_of_several_places_is_taken() -> None:
    block = "    pass\n" * 6
    text = "a\n" + block + "b\n" + block + "c\n" + block
    at = text.index("b\n") + 2 + 9  # the second `pass` of the second block
    mark = Bookmark("p", "/f", at, 9, "    pass\n", "    pass\n")
    moved = "# one line more\n" + text
    pos, found = locate(mark, moved)
    # One of the places in the second block, not the first in the file.
    assert found and abs(pos - at) <= 9 and moved.startswith("    pass\n", pos)


def test_with_none_of_its_text_left_a_bookmark_goes_to_its_line() -> None:
    mark = make("two", "/f", TEXT, TEXT.index("def two"))
    other = "1\n2\n3\n4\n5\n6\n"
    assert locate(mark, other) == (8, False)
    assert locate(mark, "1\n2\n") == (4, False)  # a shorter file: its last line


# -- the store ---------------------------------------------------------------------------


def test_bookmarks_are_written_whole_and_read_back(tmp_path: Path) -> None:
    file = tmp_path / "data" / "bookmarks.json"
    held = Bookmarks(file)
    assert held.names() == [] and not file.exists()
    two = make("two", "/src/f.py", TEXT, 26)
    assert held.set(two) and held.set(make("a é", "/src/g.py", "x", 1))
    data = json.loads(file.read_text(encoding="utf-8"))
    assert data["version"] == 1 and [b["name"] for b in data["bookmarks"]] == ["a é", "two"]
    assert not list(file.parent.glob("*.partial"))
    again = Bookmarks(file)
    assert again.names() == ["a é", "two"] and again.get("two") == two
    assert again.set(make("two", "/src/f.py", TEXT, 0))  # the name is taken over
    assert Bookmarks(file).get("two").pos == 0
    assert again.delete("a é") and Bookmarks(file).names() == ["two"]
    with pytest.raises(RigError, match="No bookmark is called gone"):
        again.delete("gone")


def test_what_another_instance_wrote_is_read_before_a_change(tmp_path: Path) -> None:
    file = tmp_path / "bookmarks.json"
    mine, theirs = Bookmarks(file), Bookmarks(file)
    theirs.set(make("theirs", "/f", "abc", 1))
    mine.set(make("mine", "/f", "abc", 2))  # does not lose theirs
    assert Bookmarks(file).names() == ["mine", "theirs"]
    theirs.refresh()
    assert theirs.names() == ["mine", "theirs"]


@pytest.mark.skipif(bookmarks.fcntl is None, reason="no file locks here")
def test_a_change_waits_for_another_that_has_read_and_not_yet_written(tmp_path: Path) -> None:
    file = tmp_path / "bookmarks.json"
    mine, theirs = Bookmarks(file), Bookmarks(file)
    done = threading.Event()

    def their_change() -> None:
        theirs.set(make("theirs", "/f", "abc", 1))
        done.set()

    with mine._change():  # pyright: ignore[reportPrivateUsage]
        # Mine has read the file.  Theirs must not read it before mine is written.
        other = threading.Thread(target=their_change)
        other.start()
        assert not done.wait(0.2)
        mine.entries["mine"] = make("mine", "/f", "abc", 2)
        mine.save()
    other.join(5)
    assert done.is_set() and Bookmarks(file).names() == ["mine", "theirs"]


def test_a_file_that_is_not_ours_or_cannot_be_written_loses_nothing(tmp_path: Path) -> None:
    file = tmp_path / "bookmarks.json"
    file.write_text('{"bookmarks": [{"name": "half"}, 3, {"name": "ok", "file": "/f", '
                    '"pos": 1, "line": 1, "before": "a", "after": "b"}]}', encoding="utf-8")  # fmt: skip
    assert Bookmarks(file).names() == ["ok"]
    file.write_text("not json", encoding="utf-8")
    assert Bookmarks(file).names() == []
    blocked = Bookmarks(tmp_path / "bookmarks.json" / "under-a-file.json")
    assert blocked.set(make("kept", "/f", "abc", 1)) is False
    assert blocked.names() == ["kept"]  # for as long as the editor runs
    assert Bookmarks(None).set(make("nowhere", "/f", "abc", 1))


# -- the commands ------------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        yield path


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    (tmp_path / "f.py").write_text(TEXT, encoding="utf-8")
    with HeadlessUI(engine, rows=16, cols=70) as session:
        session.eval(
            "from rig import bookmarks as _bm\n"
            "_held = _bm.of(ed); _held.entries.clear(); _held.save()\n"
            f"_w = ed.frames[{session.frame_id}].window"
        )
        session.open(tmp_path / "f.py")
        yield session
        session.eval("[ed.buffers.kill(b) for b in list(ed.buffers) if b.file is not None]")
        session.client.notify("ui.detach")


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def wait_for(predicate: Callable[[], bool], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError
        time.sleep(0.01)


def candidates_ready(ui: HeadlessUI) -> bool:
    ui.idle()
    return value(
        ui,
        "all(m._completion is None or m._completion.done() "
        "for f in ed.frames.values() for m in f.minibuffers.values())",
    )


def test_a_bookmark_is_set_gone_to_and_deleted(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.keys("C-x", "r", "b")
    assert ui.message == "There are no bookmarks" and ui.prompt is None
    ui.keys("M->", "C-p", "C-p", "C-x", "r", "m")
    assert ui.prompt == "Set bookmark: "
    ui.type("two\n")
    assert ui.message == "Bookmark two set"
    saved = json.loads(Path(value(ui, "str(_bm.bookmarks_file())")).read_text(encoding="utf-8"))
    assert [(b["name"], b["file"], b["line"]) for b in saved["bookmarks"]] == [
        ("two", str((tmp_path / "f.py").resolve()), 5)
    ]
    ui.eval("ed.buffer.insert(0, '# a line more\\n')")  # the place moves, and is found
    ui.keys("M-<", "C-x", "r", "b")
    wait_for(lambda: candidates_ready(ui))
    assert ui.candidates() == ["two"]
    ui.keys("<return>")
    assert ui.cursors() == [(6, 0)]
    ui.call("jump_back")
    assert ui.cursors() == [(1, 0)]
    ui.call("bookmark.delete", "two")
    assert ui.message == "Bookmark two deleted" and value(ui, "_bm.of(ed).names()") == []
    ui.call("bookmark.jump", "two")
    assert ui.message == "No bookmark is called two"


def test_a_bookmark_visits_its_file_and_finds_its_place_after_the_file_changed(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "f.py"
    ui.keys("M->", "C-p", "C-p")
    ui.call("bookmark.set", "two")
    ui.eval("ed.buffers.kill(ed.buffer)")
    file.write_text("import os\n\n\n" + TEXT, encoding="utf-8")  # another program's work
    ui.call("bookmark.jump", "two")
    assert value(ui, "_w.buffer.name") == "f.py" and ui.cursors() == [(8, 0)]
    ui.eval("ed.buffers.kill(ed.buffer)")
    file.write_text("nothing\nof\nwhat\nwas\nthere\nbefore\n", encoding="utf-8")
    ui.call("bookmark.jump", "two")
    assert ui.cursors() == [(5, 0)]
    assert ui.message == "The text around bookmark two has changed: this is its line"
    ui.eval("ed.buffers.kill(ed.buffer)")
    file.unlink()
    ui.call("bookmark.jump", "two")
    assert ui.message.startswith("The file of bookmark two is gone: ")


def test_a_buffer_with_no_file_has_no_bookmarks(ui: HeadlessUI) -> None:
    ui.eval("_s = ed.buffers.new('loose'); _w.show(_s)")
    ui.call("bookmark.set", "x")
    assert ui.message == "loose has no file: a bookmark is a place in a file"
    ui.call("bookmark.set", "  ")
    assert ui.message == "A bookmark needs a name"
    ui.eval("ed.buffers.kill(_s)")


def test_search_everything_finds_a_bookmark_and_goes_to_it(ui: HeadlessUI) -> None:
    ui.keys("M->", "C-p", "C-p")
    ui.call("bookmark.set", "second-function")
    ui.keys("M-<")
    ui.client.notify("engine.call", "apropos.search", [])
    wait_for(lambda: (ui.idle(), ui.prompt is not None)[1])
    ui.type("second-fun")
    wait_for(lambda: candidates_ready(ui))
    popup = ui.model.popup
    assert popup is not None
    text, note = popup["items"][0]
    assert text == "second-function" and note.startswith("bookmark  ") and note.endswith("f.py:5")
    ui.keys("<return>")
    wait_for(lambda: (ui.idle(), ui.prompt is None)[1])
    assert ui.cursors() == [(5, 0)]


def test_the_engine_reads_bookmarks_another_instance_wrote(ui: HeadlessUI, tmp_path: Path) -> None:
    file = Path(value(ui, "str(_bm.bookmarks_file())"))
    other = bookmarks.Bookmarks(file)
    other.set(make("from-outside", tmp_path / "f.py", TEXT, TEXT.index("def two")))
    ui.call("bookmark.jump", "from-outside")
    assert ui.cursors() == [(5, 0)]


def test_a_deletion_that_could_not_be_written_says_so(ui: HeadlessUI) -> None:
    ui.call("bookmark.set", "kept")
    ui.eval("_held = _bm.of(ed); _held.save = lambda: False")
    ui.call("bookmark.delete", "kept")
    assert "could not be written: it will be back at the next start" in ui.message
    ui.eval("del _held.save")


def test_the_way_back_is_kept_by_the_window_that_the_jump_is_made_in(ui: HeadlessUI) -> None:
    ui.keys("M->", "C-p", "C-p")
    ui.call("bookmark.set", "two")
    ui.keys("M-<", "C-n", "C-x", "2")  # two windows on the file, both at line 2
    ui.eval("_s = ed.buffers.new('elsewhere'); ed.frame.focus.show(_s)")
    state = "{v.id: (v.buffer.name, v.cursor.pos) for v in ed.frame.windows()}"
    before = value(ui, state)
    here = value(ui, "ed.frame.focus.id")
    ui.call("bookmark.jump", "two")
    there = value(ui, "ed.frame.focus.id")
    assert there != here  # the window that showed the file already takes the jump
    assert value(ui, "(ed.frame.focus.buffer.name, ed.frame.focus.cursor.pos)") == ("f.py", 26)
    ui.call("jump_back")
    assert value(ui, "ed.frame.focus.id") == there
    assert value(ui, state)[there] == before[there]
    ui.eval("ed.buffers.kill(_s)")
