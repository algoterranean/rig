"""Backups (ALG-41): the store of copies and its limits, and what a save keeps."""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.backup import DAY, PATH, Copy, Store
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.text.buffer import stamp_of

NOW = 1_800_000_000.0


def test_a_copy_holds_the_file_as_it_was(tmp_path: Path) -> None:
    store = Store(tmp_path / "backups")
    file = tmp_path / "a.txt"
    file.write_bytes(b"one\r\n\xff")
    copy = store.keep(file, now=NOW)
    file.write_bytes(b"two\n")
    assert copy.path.read_bytes() == b"one\r\n\xff"  # the bytes, whatever they are
    assert (copy.file, copy.time, copy.size) == (file, NOW, 6)
    assert copy.path.parent == store.directory(file)
    assert (copy.path.parent / PATH).read_text() == f"{file}\n"
    assert store.copies(file) == [copy]
    assert store.copies(tmp_path / "other.txt") == []


def test_copies_are_private(tmp_path: Path) -> None:
    store = Store(tmp_path / "backups")
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    copy = store.keep(file)
    for path, mode in [(store.root, 0o700), (copy.path.parent, 0o700), (copy.path, 0o600)]:
        assert stat.S_IMODE(path.stat().st_mode) == mode
    assert [p.name for p in copy.path.parent.iterdir() if p.name.endswith(".tmp")] == []


def test_the_copies_of_a_file_are_listed_newest_first(tmp_path: Path) -> None:
    store = Store(tmp_path / "backups")
    file = tmp_path / "a.txt"
    made = []
    for n in range(3):
        file.write_text(f"version {n}\n")
        made.append(store.keep(file, now=NOW + 60 * n))
    assert store.copies(file) == made[::-1]
    assert [c.path.read_text() for c in store.copies(file)][0] == "version 2\n"
    # Two copies at the same moment are still two.
    again = store.keep(file, now=NOW)
    assert again.path != made[0].path and len(store.copies(file)) == 4


def test_old_copies_are_removed(tmp_path: Path) -> None:
    store = Store(tmp_path / "backups")
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("a\n")
    b.write_text("b\n")
    old = store.keep(a, now=NOW - 31 * DAY)
    recent = store.keep(a, now=NOW - 29 * DAY)
    gone = store.keep(b, now=NOW - 40 * DAY)
    assert store.prune(30, 200, now=NOW) == [gone, old]
    assert store.everything() == [recent]
    assert not store.directory(b).exists()  # nothing was left in it but its note
    assert store.prune(30, 200, now=NOW) == []


def test_the_oldest_copies_go_when_the_total_is_too_large(tmp_path: Path) -> None:
    store = Store(tmp_path / "backups")
    files = [tmp_path / f"{n}.bin" for n in range(4)]
    copies = []
    for n, file in enumerate(files):
        file.write_bytes(b"x" * 400_000)
        copies.append(store.keep(file, now=NOW + n))
    removed = store.prune(30, 1, now=NOW + 10)  # one megabyte holds two of them
    assert removed == copies[:2]
    assert store.everything() == copies[2:]
    assert sum(c.size for c in store.everything()) <= 1_000_000


def test_what_is_not_a_copy_is_left_alone(tmp_path: Path) -> None:
    store = Store(tmp_path / "backups")
    file = tmp_path / "a.txt"
    file.write_text("a\n")
    copy = store.keep(file, now=NOW)
    stray = copy.path.parent / "20270115T000000.000000Z.123.tmp"
    stray.write_text("half written")
    (store.root / "note.txt").write_text("not a directory")
    assert store.everything() == [copy]
    assert store.prune(1, 200, now=NOW + 2 * DAY) == [copy]
    # The directory is not emptied of what pruning did not choose to remove.
    assert stray.read_text() == "half written"
    assert (stray.parent / PATH).read_text() == f"{file}\n"


def test_pruning_leaves_a_copy_that_another_engine_made_meanwhile(tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    file.write_text("old\n")
    late: list[Copy] = []

    class Shared(Store):
        """A store in which a second engine makes a copy just after the copies were listed."""

        def everything(self) -> list[Copy]:
            found = super().everything()
            if not late:
                file.write_text("new\n")
                late.append(Store(self.root).keep(file, now=NOW))
            return found

    store = Shared(tmp_path / "backups")
    old = Store(store.root).keep(file, now=NOW - 40 * DAY)
    assert store.prune(30, 200, now=NOW) == [old]
    assert not old.path.exists()
    assert late[0].path.read_text() == "new\n"  # within both limits, and still there
    assert Store(store.root).copies(file) == late
    assert (late[0].path.parent / PATH).read_text() == f"{file}\n"


def test_a_copy_is_made_though_its_directory_was_removed_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "backups")
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    real = os.open
    removed: list[Path] = []

    def racing(path: Any, *args: Any, **kwargs: Any) -> int:
        # Another engine prunes the directory, which is empty but for its
        # note, just before the copy is written into it.
        if str(path).endswith(".tmp") and not removed:
            directory = Path(path).parent
            (directory / PATH).unlink()
            directory.rmdir()
            removed.append(directory)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", racing)
    copy = store.keep(file, now=NOW)
    assert removed and copy.path.read_text() == "one\n"


# -- what a save keeps -----------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def write(file: Path, text: str) -> None:
    """Write FILE as another program would, at a time that is not the one it had."""
    before = stamp_of(file)
    file.write_bytes(text.encode())
    if before is not None and stamp_of(file) == before:
        os.utime(file, ns=(before[0] + 1_000_000, before[0] + 1_000_000))


@pytest.fixture
def data(tmp_path: Path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def ui(data: Path) -> Iterator[HeadlessUI]:
    with running_engine(env={"RIG_DATA_DIR": str(data)}) as path:
        with HeadlessUI(path, rows=14, cols=100) as session:
            session.eval(f"_f = ed.frames[{session.frame_id}]\ned.options.auto_revert = False")
            yield session


def kept(data: Path) -> list[str]:
    return [c.path.read_text() for c in Store(data / "backups").everything()]


def test_nothing_is_kept_unless_the_option_is_on(
    ui: HeadlessUI, data: Path, tmp_path: Path
) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    ui.type("x")
    ui.keys("C-x", "C-s")
    assert file.read_text() == "xone\n" and kept(data) == []
    ui.keys("M-x")
    ui.type("files.restore_backup")
    ui.keys("<return>")
    assert ui.message == "There are no backups of a.txt"


def test_the_first_save_keeps_what_the_file_held(
    ui: HeadlessUI, data: Path, tmp_path: Path
) -> None:
    ui.eval("ed.options.backup = True")
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    ui.type("x")
    ui.keys("C-x", "C-s")
    assert kept(data) == ["one\n"]
    # A later save replaces what this engine wrote, which undo still has.
    ui.type("y")
    ui.keys("C-x", "C-s")
    assert file.read_text() == "xyone\n" and kept(data) == ["one\n"]
    # A save over what another program wrote is asked about (ENGINE 11.2), and keeps that.
    time.sleep(0.002)
    write(file, "theirs\n")
    ui.type("z")
    ui.keys("C-x", "C-s")
    ui.type("o")
    ui.keys("<return>")
    assert file.read_text() == "xyzone\n" and kept(data) == ["one\n", "theirs\n"]
    # A file that is not there yet has nothing to keep.
    ui.open(tmp_path / "new.txt")
    ui.type("n")
    ui.keys("C-x", "C-s")
    assert len(kept(data)) == 2


def test_saving_under_another_name_keeps_the_file_that_is_replaced(
    ui: HeadlessUI, data: Path, tmp_path: Path
) -> None:
    ui.eval("ed.options.backup = True")
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("a\n")
    b.write_text("b\n")
    ui.open(a)
    ui.call("files.save_as", str(b))
    assert b.read_text() == "a\n" and kept(data) == ["b\n"]


def test_the_limits_are_applied_when_a_copy_is_made(
    ui: HeadlessUI, data: Path, tmp_path: Path
) -> None:
    ui.eval("ed.options.backup = True")
    old = tmp_path / "old.txt"
    old.write_text("old\n")
    Store(data / "backups").keep(old, now=time.time() - 40 * DAY)
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    ui.type("x")
    ui.keys("C-x", "C-s")
    assert kept(data) == ["one\n"]
    # A file larger than all the backups may be is not copied, and the save is made.
    big = tmp_path / "big.txt"
    big.write_text("b" * 1_200_000)
    ui.eval("ed.options.backup_megabytes = 1")
    ui.open(big)
    ui.type("x")
    ui.keys("C-x", "C-s")
    assert big.read_text().startswith("xbb") and kept(data) == ["one\n"]
    assert "larger than all backups may be" in ui.message or value(
        ui, "any('larger than all backups' in str(m) for m in ed.messages)"
    )


def test_a_backup_is_shown_beside_the_buffer(ui: HeadlessUI, data: Path, tmp_path: Path) -> None:
    ui.eval("ed.options.backup = True")
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    ui.type("x")
    ui.keys("C-x", "C-s")
    ui.type("y")
    ui.keys("M-x")
    ui.type("files.restore_backup")
    ui.keys("<return>")
    assert ui.prompt == "Backup of a.txt from: "
    label = Store(data / "backups").copies(file)[0].label
    first = ui.candidates()[0]
    assert first == label
    ui.keys("<return>")  # the newest is the one offered first
    assert value(ui, "(_f.diff.old_buffer.text, _f.diff.old_buffer.read_only)") == ("one\n", True)
    assert value(ui, "(_f.diff.new_buffer.name, _f.diff.new_buffer.text)") == ("a.txt", "xyone\n")
    assert file.read_text() == "xone\n"  # nothing is written by looking
