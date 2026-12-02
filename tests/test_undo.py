"""The undo tree and the undo that lasts across a restart (ALG-41)."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from rig import undostore
from rig.std.undotree import rows
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.text.buffer import Buffer, BufferList, stamp_of
from rig.text.undo import UndoGroup

# -- the tree --------------------------------------------------------------------------


def typed(buffer: Buffer, text: str) -> UndoGroup:
    """Put TEXT at the end of BUFFER as one undo step, and return the step."""
    buffer.insert(len(buffer), text)
    group = buffer.undo.last
    assert group is not None
    return group


def branched() -> tuple[Buffer, dict[str, UndoGroup]]:
    """A buffer whose tree is  root - a - b - c  with a second branch  a - d - e."""
    buffer = Buffer("t")
    nodes = {name: typed(buffer, name) for name in "abc"}
    buffer.undo.undo()
    buffer.undo.undo()
    nodes |= {name: typed(buffer, name) for name in "de"}
    return buffer, nodes


def test_an_edit_after_an_undo_keeps_what_was_undone() -> None:
    buffer, nodes = branched()
    log = buffer.undo
    assert buffer.text == "ade" and log.current is nodes["e"]
    assert nodes["a"].children == [nodes["b"], nodes["d"]]
    assert not log.can_redo  # as in a linear log: nothing was undone since the edit
    assert [node.seq for node in log.nodes()] == [0, 1, 2, 3, 4, 5]
    assert all(node.time > 0 for node in nodes.values())


def test_redo_goes_back_the_way_that_undo_came() -> None:
    buffer, nodes = branched()
    log = buffer.undo
    assert log.undo() is nodes["e"] and log.undo() is nodes["d"] and buffer.text == "a"
    assert log.redo() is nodes["d"] and buffer.text == "ad"  # not b, the older branch
    log.undo()
    log.undo()
    assert buffer.text == "" and not log.can_undo and log.undo() is None
    assert log.redo() is nodes["a"] and log.redo() is nodes["d"] and log.redo() is nodes["e"]
    assert log.redo() is None and buffer.text == "ade"


def test_the_text_can_be_taken_to_any_node() -> None:
    buffer, nodes = branched()
    log = buffer.undo
    assert log.path(nodes["c"]) == (2, [nodes["b"], nodes["c"]])
    assert log.go(nodes["c"]) == (nodes["c"], True) and buffer.text == "abc"
    assert log.current is nodes["c"]
    assert log.go(nodes["c"]) == (None, False)
    # Undoing from there and redoing now follows the branch that was gone to.
    log.undo()
    log.undo()
    assert log.redo() is nodes["b"]
    assert log.go(nodes["e"]) == (nodes["e"], True) and buffer.text == "ade"
    assert log.go(nodes["a"]) == (nodes["d"], False) and buffer.text == "a"
    assert log.go(log.root) == (nodes["a"], False) and buffer.text == ""
    with pytest.raises(ValueError, match="not in this buffer"):
        log.path(UndoGroup(0))


def test_a_group_that_was_undone_from_is_not_added_to() -> None:
    buffer = Buffer("t")
    with buffer.undo.group():
        buffer.insert(0, "a")
        buffer.insert(1, "b")  # the same step
        assert buffer.undo.last is not None and len(buffer.undo.last.edits) == 2
        buffer.undo.undo()
        buffer.insert(0, "c")
    assert buffer.text == "c" and len(buffer.undo.root.children) == 2


def test_clearing_leaves_an_empty_tree() -> None:
    buffer, _ = branched()
    buffer.undo.clear()
    assert not buffer.undo.can_undo and not buffer.undo.can_redo
    assert list(buffer.undo.nodes()) == [buffer.undo.root]


def test_the_list_shows_the_branches() -> None:
    buffer, nodes = branched()
    for node in nodes.values():
        node.time = 1_800_000_000.0
    buffer.undo.go(nodes["d"])
    now = 1_800_000_000.0
    stamp = time.strftime("%H:%M:%S", time.localtime(now))
    lines = [text for text, _ in rows(buffer.undo, now)]
    assert lines == [
        "o the text as the buffer first held it",
        f'o {stamp}  + "a"',
        "  branch 1 of 2",
        f'  o {stamp}  + "b"',
        f'  o {stamp}  + "c"',
        "branch 2 of 2  (redo goes here)",
        f'* {stamp}  + "d"',
        f'o {stamp}  + "e"',
    ]
    found = [node for _, node in rows(buffer.undo, now)]
    assert found[1] is nodes["a"] and found[2] is None and found[6] is nodes["d"]
    # A step of another day is given its date, and long text is cut.
    buffer.delete(0, 2)
    typed(buffer, "x" * 40 + "\n")
    lines = [text for text, _ in rows(buffer.undo, now + 3 * 86_400)]
    day = time.strftime("%Y-%m-%d %H:%M", time.localtime(now))
    assert f'  o {day}  + "b"' in lines
    assert any(line.endswith('+ "' + "x" * 32 + '"…') for line in lines)
    assert any(line.endswith('- "ad"') for line in lines)


# -- the tree as it is stored ----------------------------------------------------------


def texts(root: UndoGroup) -> list[tuple[int, str]]:
    """Every node under ROOT as (the index of its parent, its inserted text)."""
    order: list[UndoGroup] = []
    stack = [root]
    while stack:
        node = stack.pop()
        order.append(node)
        stack.extend(reversed(node.children))
    order.sort(key=lambda node: node.seq)
    index = {id(node): n for n, node in enumerate(order)}
    return [
        (index[id(node.parent)] if node.parent else -1, "".join(e.inserted for e in node.edits))
        for node in order
    ]


def test_a_tree_is_the_same_after_it_was_stored() -> None:
    buffer, nodes = branched()
    nodes["d"].before = ([(1, 1)], 0)
    nodes["d"].after = ([(2, 2), (0, 1)], 1)
    buffer.undo.undo()  # the text is at d, and redo goes to e
    record = json.loads(json.dumps(undostore.to_record(buffer.undo, 1_000)))
    root, current = undostore.from_record(record)
    assert texts(root) == [(-1, ""), (0, "a"), (1, "b"), (2, "c"), (1, "d"), (4, "e")]
    assert "".join(e.inserted for e in current.edits) == "d"
    assert current.before == ([(1, 1)], 0) and current.after == ([(2, 2), (0, 1)], 1)
    assert current.parent is not None and current.parent.branch == 1
    # Put in a buffer that holds the same text, it undoes and redoes as the first did.
    again = Buffer("again", buffer.text)
    again.undo.install(root, current)
    assert again.undo.redo() is not None and again.text == "ade"
    again.undo.go(next(n for n in again.undo.nodes() if n.edits and n.edits[0].inserted == "c"))
    assert again.text == "abc"
    assert typed(again, "!").seq == 6  # new steps are numbered after the stored ones


def test_a_long_tree_is_cut_to_the_newest_changes_around_the_text() -> None:
    buffer, nodes = branched()
    log = buffer.undo
    # Everything fits in five characters: each step holds one.
    assert len(undostore.chosen(log, 5)[1]) == 5
    # With room for three: e and d, which lead up from where the text is,
    # and then b, the newest step beside those.  c is newer than b but hangs
    # from it, and no room is left once b is taken.
    top, kept = undostore.chosen(log, 3)
    names = ["".join(e.inserted for e in group.edits) for group in kept]
    assert names == ["b", "d", "e"]
    assert top is nodes["a"]  # the step that made "a" is left out: the tree starts there
    record = undostore.to_record(log, 3)
    assert record is not None
    root, current = undostore.from_record(record)
    assert texts(root) == [(-1, ""), (0, "b"), (0, "d"), (2, "e")]
    assert current.edits[0].inserted == "e"
    again = Buffer("again", "ade")
    again.undo.install(root, current)
    again.undo.undo()
    again.undo.undo()
    assert again.text == "a" and not again.undo.can_undo
    # With room for nothing there is nothing to store.
    assert undostore.to_record(log, 0) is None
    assert undostore.to_record(Buffer("empty").undo, 100) is None


def test_what_is_not_a_stored_tree_is_refused() -> None:
    buffer, _ = branched()
    good = undostore.to_record(buffer.undo, 1_000)
    assert good is not None
    for spoil in [
        {"format": 2},
        {"current": 99},
        {"nodes": [[0, 0.0, [], None, None, -1]]},
        {"nodes": [[-1, 0.0, [], None, None, -1], [5, 0.0, [], None, None, -1]]},
        {"nodes": [[-1, 0.0, [], None, None, -1], [0, 0.0, [[0, 1, "x"]], None, None, -1]]},
        {"nodes": "text"},
    ]:
        with pytest.raises(ValueError):  # noqa: PT011
            undostore.from_record({**good, **spoil})
    with pytest.raises(ValueError):  # noqa: PT011
        undostore.from_record({})


def test_a_stored_tree_is_used_only_for_the_bytes_it_is_of(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    buffer = BufferList().visit(file)
    typed(buffer, "two\n")
    buffer.save()
    stamp = buffer.disk_stamp
    assert stamp is not None
    path = undostore.path_for(tmp_path / "undo", file)
    assert undostore.write(path, file, stamp, undostore.to_record(buffer.undo, 1_000))
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    stored = json.loads(path.read_text())
    assert stored["file"] == str(file) and len(stored["hash"]) == 64
    found = undostore.read(path, file, b"one\ntwo\n")
    assert found is not None and found[1].edits[0].inserted == "two\n"
    # Another file's tree, or one of other bytes, is not used, and goes.
    assert undostore.read(path, tmp_path / "b.txt", b"one\ntwo\n") is None
    assert not path.exists()
    assert undostore.write(path, file, stamp, undostore.to_record(buffer.undo, 1_000))
    assert undostore.read(path, file, b"one\ntwo\nthree\n") is None
    assert not path.exists()


def test_a_tree_is_not_stored_for_a_file_that_was_written_since(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    buffer = BufferList().visit(file)
    typed(buffer, "two\n")
    buffer.save()
    stamp = buffer.disk_stamp
    assert stamp is not None
    path = undostore.path_for(tmp_path / "undo", file)
    record = undostore.to_record(buffer.undo, 1_000)
    assert undostore.write(path, file, stamp, record)
    file.write_text("written by another program\n")
    assert stamp_of(file) != stamp
    assert not undostore.write(path, file, stamp, record)
    assert not path.exists()  # what was stored is of a text that the file no longer holds
    # With nothing to undo there is nothing to store either.
    assert not undostore.write(path, file, stamp, None)


def test_stored_trees_that_are_not_used_go_in_time(tmp_path: Path) -> None:
    root = tmp_path / "undo"
    root.mkdir()
    old, new = root / "old.json", root / "new.json"
    old.write_text("{}")
    new.write_text("{}")
    now = time.time()
    os.utime(old, (now - 91 * 86_400, now - 91 * 86_400))
    assert undostore.prune(root, now=now) == 1
    assert [p.name for p in root.iterdir()] == ["new.json"]
    assert undostore.prune(tmp_path / "none") == 0


# -- in a running engine ---------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@contextmanager
def engine(data: Path) -> Iterator[HeadlessUI]:
    with running_engine(env={"RIG_DATA_DIR": str(data)}) as path:
        with HeadlessUI(path, rows=20, cols=90) as ui:
            ui.eval(f"_f = ed.frames[{ui.frame_id}]")
            yield ui


def stop(ui: HeadlessUI) -> None:
    """Stop the engine as the user does, and wait until it has gone."""
    pid = value(ui, "__import__('os').getpid()")
    ui.client.notify("engine.call", "engine.exit", [])
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        listed = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, check=False
        ).stdout.strip()
        if not listed or listed.startswith("Z"):
            return
        time.sleep(0.02)
    raise AssertionError("the engine did not stop")


def steps(ui: HeadlessUI, *words: str) -> None:
    """Type each of WORDS as an undo step of its own."""
    for word in words:
        ui.type(word)
        ui.keys("C-e")  # a command that is not typing ends the run of typing


def test_the_tree_is_listed_and_a_branch_is_gone_back_to(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("")
    with engine(tmp_path / "data") as ui:
        ui.open(file)
        steps(ui, "aaa", "bbb")
        ui.keys("C-/")
        steps(ui, "ccc")
        assert value(ui, "ed.buffer.text") == "aaaccc"
        ui.keys("C-x", "u")
        listing = value(ui, "ed.buffers.get('*undo tree*').text")
        lines = listing.split("\n")
        assert lines[0] == "The undo steps of a.txt.  * is where the text is now."
        # Each step's line, without the time of day that it begins with.
        assert [re.sub(r"\d\d:\d\d:\d\d  ", "", line) for line in lines[3:-1]] == [
            "o the text as the buffer first held it",
            'o + "aaa"',
            "  branch 1 of 2",
            '  o + "bbb"',
            "branch 2 of 2  (redo goes here)",
            '* + "ccc"',
        ]
        # The list has the keyboard, with the cursor on the step that the text is at.
        assert value(ui, "ed.buffer.name") == "*undo tree*"
        assert value(ui, "ed.buffer.line_text(ed.buffer.line_of(ed.view.cursor.pos))").startswith(
            "* "
        )
        # Return on the step that was undone and typed over brings it back.
        ui.eval("_p = ed.buffer.text.index('+ \"bbb\"'); ed.view.selections.set([(_p, _p)])")
        ui.keys("<return>")
        assert value(ui, "ed.buffers.get('a.txt').text") == "aaabbb"
        relisted = value(ui, "ed.buffers.get('*undo tree*').text")
        assert "\n  * " in relisted and "  branch 1 of 2  (redo goes here)\n" in relisted
        # A line that is not a step says so, and nothing changes.
        ui.eval("_p = ed.buffer.text.index('branch 2'); ed.view.selections.set([(_p, _p)])")
        ui.keys("<return>")
        assert ui.message == "No undo step on this line"
        assert value(ui, "ed.buffers.get('a.txt').text") == "aaabbb"
        # Back in the file's window, undo and redo go on from the step gone to.
        ui.eval("ed.show(ed.buffers.get('a.txt'), focus=True)")
        ui.keys("C-/")
        assert value(ui, "ed.buffer.text") == "aaa"
        ui.keys("M-/")
        assert value(ui, "ed.buffer.text") == "aaabbb"


def test_undo_works_after_a_restart(tmp_path: Path) -> None:
    data = tmp_path / "data"
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    with engine(data) as ui:
        ui.open(file)
        steps(ui, "aaa", "bbb")
        ui.keys("C-/")
        steps(ui, "ccc")
        ui.keys("C-x", "C-s")
        saved = file.read_text()
        assert saved == "aaaoneccc\n"
        stop(ui)
    stored = list((data / "undo").glob("*.json"))
    assert len(stored) == 1 and json.loads(stored[0].read_text())["file"] == str(file)
    with engine(data) as ui:
        ui.open(file)
        assert value(ui, "(ed.buffer.text, ed.buffer.modified)") == (saved, False)
        assert value(ui, "ed.buffer.undo.can_undo") is True
        ui.keys("C-/")
        assert value(ui, "ed.buffer.text") == saved.replace("ccc", "")
        assert value(ui, "ed.buffer.modified") is True
        ui.keys("M-/")
        assert value(ui, "ed.buffer.text") == saved
        # The branch that was undone before the restart is there too.
        ui.keys("C-x", "u")
        assert '+ "bbb"' in value(ui, "ed.buffers.get('*undo tree*').text")


def test_what_a_save_changes_is_stored_with_its_cursors(tmp_path: Path) -> None:
    # Trimming as the file is saved is an undo step of the saving command,
    # and the dispatcher records its selections when the command is over.
    data = tmp_path / "data"
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    with engine(data) as ui:
        ui.eval("ed.options.trim_trailing_whitespace = True")
        ui.open(file)
        ui.keys("C-e")
        ui.type("  ")
        ui.keys("C-x", "C-s")
        assert file.read_text() == "one\n"
        stored = data / "undo"
        deadline = time.monotonic() + 10
        while not list(stored.glob("*.json")) and time.monotonic() < deadline:
            time.sleep(0.02)
        nodes = json.loads(next(stored.glob("*.json")).read_text())["nodes"]
        trim = nodes[-1]
        assert trim[2] == [[3, "  ", ""]]
        assert trim[3] == [[[5, 5]], 0] and trim[4] == [[[3, 3]], 0]
        stop(ui)
    with engine(data) as ui:
        ui.open(file)
        ui.keys("C-/")
        assert value(ui, "ed.buffer.text") == "one  \n"
        assert ui.cursors() == [(1, 5)]  # where the cursor was before the save trimmed


def test_a_file_that_changed_since_starts_with_no_undo(tmp_path: Path) -> None:
    data = tmp_path / "data"
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    with engine(data) as ui:
        ui.open(file)
        steps(ui, "aaa")
        ui.keys("C-x", "C-s")
        stop(ui)
    assert len(list((data / "undo").glob("*.json"))) == 1
    file.write_text("written by another program\n")
    with engine(data) as ui:
        ui.open(file)
        assert value(ui, "ed.buffer.undo.can_undo") is False
        ui.keys("C-/")
        assert ui.message == "Nothing to undo"
        assert value(ui, "ed.buffer.text") == "written by another program\n"
    assert list((data / "undo").glob("*.json")) == []  # the stored tree went


def test_the_option_turns_the_storing_off(tmp_path: Path) -> None:
    data = tmp_path / "data"
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    with engine(data) as ui:
        ui.eval("ed.options.undo_persist = False")
        ui.open(file)
        steps(ui, "aaa")
        ui.keys("C-x", "C-s")
        stop(ui)
    assert list((data / "undo").glob("*.json")) == []
