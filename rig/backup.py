"""Backups (ENGINE 11.3, ALG-41): the contents of a file before a save
replaces them.

With the `backup` option on, a save first copies the file as it is on disk,
when this engine did not write those contents itself.  That is the first save
over a file in a session, and any later save over a file that another program
wrote in the meantime.  The saves in between replace text that the engine
wrote and that undo still holds, so they are not copied.

The copies are in `backups/` in the data directory.  Each file has a
directory there, named by a hash of its path, which holds a `path` file with
the path and one copy for each backup, named by its time in UTC.  Nothing is
written inside a project.  The copies are limited by age and by total size.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from rig.options import Option
from rig.stability import provisional
from rig.text.buffer import Buffer, Stamp, after_save, before_save, stamp_of

if TYPE_CHECKING:
    from rig.editor import Editor

Option(
    "backup",
    bool,
    False,
    "Keep a copy of a file's previous contents the first time that a session saves "
    "over it, and whenever a save replaces what another program wrote. "
    "`files.restore_backup` shows the copies.",
    group="Files and session",
)
Option(
    "backup_days",
    int,
    30,
    "Days that a backup is kept.",
    minimum=1,
    group="Files and session",
)
Option(
    "backup_megabytes",
    int,
    200,
    "The most that all backups together may take on disk, in megabytes. "
    "The oldest are removed first.",
    minimum=1,
    group="Files and session",
)

PATH = "path"  # in a file's directory: the file's path, for a person who looks there
_NAME = "%Y%m%dT%H%M%S.%fZ"  # a copy's name: when it was made, in UTC
MEGABYTE = 1_000_000
DAY = 86_400.0


@provisional("0.1")
@dataclass(frozen=True)
class Copy:
    """One backup: the file `path` holds what `file` held at `time`."""

    path: Path
    file: Path
    time: float
    size: int

    @property
    def label(self) -> str:
        """When it was made, in local time, to the second."""
        return datetime.fromtimestamp(self.time).strftime("%Y-%m-%d %H:%M:%S")


def _time_of(name: str) -> float | None:
    try:
        return datetime.strptime(name, _NAME).replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None  # the `path` file, a write that was not finished, or not ours


@provisional("0.1")
class Store:
    """The backups under one directory.  It needs nothing of the editor's."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def directory(self, file: Path) -> Path:
        """Where the copies of FILE are."""
        return (
            self.root
            / hashlib.sha256(str(file).encode("utf-8", "surrogateescape")).hexdigest()[:16]
        )

    @provisional("0.1")
    def keep(self, file: Path, *, now: float | None = None) -> Copy:
        """Copy FILE as it is on disk now.  Raises OSError if that cannot be done."""
        try:
            return self._keep(file, now)
        except FileNotFoundError:
            if not file.exists():
                raise
            # Another engine removed the directory, which was empty, between
            # its making here and the copy: it is made again.
            return self._keep(file, now)

    def _keep(self, file: Path, now: float | None) -> Copy:
        directory = self.directory(file)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        directory.mkdir(mode=0o700, exist_ok=True)
        note = directory / PATH
        if not note.exists():
            fd = os.open(note, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape") as out:
                out.write(f"{file}\n")
        when = time.time() if now is None else now
        while True:  # two copies within a microsecond still get a name each
            target = directory / datetime.fromtimestamp(when, UTC).strftime(_NAME)
            if not target.exists():
                break
            when += 1e-6
        tmp = directory / f"{target.name}.{os.getpid()}.tmp"
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as out, open(file, "rb") as source:
                shutil.copyfileobj(source, out)
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return Copy(target, file, when, target.stat().st_size)

    def _copies_in(self, directory: Path, file: Path) -> list[Copy]:
        found: list[Copy] = []
        with contextlib.suppress(OSError):
            for entry in os.scandir(directory):
                when = _time_of(entry.name)
                if when is not None:
                    found.append(Copy(Path(entry.path), file, when, entry.stat().st_size))
        return found

    @provisional("0.1")
    def copies(self, file: Path) -> list[Copy]:
        """The backups of FILE, newest first."""
        return sorted(self._copies_in(self.directory(file), file), key=lambda c: -c.time)

    @provisional("0.1")
    def everything(self) -> list[Copy]:
        """Every backup of every file, oldest first."""
        found: list[Copy] = []
        with contextlib.suppress(OSError):
            for entry in os.scandir(self.root):
                if not entry.is_dir():
                    continue
                directory = Path(entry.path)
                try:
                    text = (directory / PATH).read_text("utf-8", "surrogateescape")
                    file = Path(text.removesuffix("\n"))
                except OSError:
                    file = directory  # the note is gone: the copies still count
                found += self._copies_in(directory, file)
        return sorted(found, key=lambda c: c.time)

    @provisional("0.1")
    def prune(self, days: float, megabytes: float, *, now: float | None = None) -> list[Copy]:
        """Apply the limits: remove the copies older than DAYS, then the
        oldest until all together take at most MEGABYTES.  Returns those
        removed."""
        when = time.time() if now is None else now
        kept = self.everything()
        removed = [copy for copy in kept if when - copy.time > days * DAY]
        kept = kept[len(removed) :]  # they are in order of age
        total = sum(copy.size for copy in kept)
        while kept and total > megabytes * MEGABYTE:
            total -= kept[0].size
            removed.append(kept.pop(0))
        for copy in removed:
            with contextlib.suppress(OSError):
                copy.path.unlink()
        remaining = {copy.path.parent for copy in kept}
        for directory in {copy.path.parent for copy in removed} - remaining:
            self._remove_if_empty(directory)
        return removed

    def _remove_if_empty(self, directory: Path) -> None:
        """Remove DIRECTORY if only its note is left in it.  Another engine
        shares the store and may have made a copy there since the copies
        were listed: nothing but the note is removed, and the note is put
        back if the directory turns out to hold something."""
        note = directory / PATH
        try:
            text = note.read_bytes()
        except OSError:
            text = None
        with contextlib.suppress(OSError):
            note.unlink()
        try:
            directory.rmdir()  # which fails if anything is in it
        except OSError:
            if text is not None and directory.is_dir():
                with contextlib.suppress(OSError):
                    fd = os.open(note, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "wb") as out:
                        out.write(text)


@provisional("0.1")
class Backups:
    """The backups that one editor makes."""

    def __init__(self, editor: Editor, root: Path) -> None:
        self.editor = editor
        self.store = Store(root)
        # The stamp each file had when this engine last wrote it.  A file
        # that has that stamp holds what the engine wrote.
        self._written: dict[Path, Stamp] = {}
        self._told: set[str] = set()

    def _warn(self, text: str) -> None:
        if text not in self._told:  # once, and not at every save
            self._told.add(text)
            self.editor.message(text, kind="warning")

    def before_save(self, buffer: Buffer) -> Copy | None:
        """BUFFER is about to be written: keep what its file holds, if this
        engine did not write that.  A copy that cannot be made does not stop
        the save."""
        file = buffer.file
        options = self.editor.options
        if file is None or not options.backup:
            return None
        stamp = stamp_of(file)
        if stamp is None or self._written.get(file) == stamp:
            return None
        megabytes = int(options.backup_megabytes)
        if stamp[1] > megabytes * MEGABYTE:
            self._warn(f"{file.name} is larger than all backups may be (backup_megabytes)")
            return None
        try:
            copy = self.store.keep(file)
            self.store.prune(int(options.backup_days), megabytes)
        except OSError as exc:
            self._warn(f"No backup of {file.name} could be made: {exc}")
            return None
        return copy

    def after_save(self, buffer: Buffer) -> None:
        if buffer.file is not None and buffer.disk_stamp is not None:
            self._written[buffer.file] = buffer.disk_stamp


def _backups() -> Backups | None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    return getattr(editor, "backups", None)


def _before(buffer: Buffer) -> None:
    backups = _backups()
    if backups is not None:
        backups.before_save(buffer)


def _after(buffer: Buffer) -> None:
    backups = _backups()
    if backups is not None:
        backups.after_save(buffer)


before_save.add(_before)
after_save.add(_after)
