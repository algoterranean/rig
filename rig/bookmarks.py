"""Bookmarks (ENGINE 7.6): named positions in files, kept across restarts.

A bookmark holds the text around its position as well as the offset, so it
is found again after the file has changed.  `bookmarks.json` in the data
directory holds them, and is replaced whole on each change.
"""

from __future__ import annotations

import contextlib
import json
import os
from collections.abc import Generator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig import paths
from rig.errors import RigError
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.editor import Editor

try:
    import fcntl
except ImportError:  # Windows: no lock, as for the extensions environment
    fcntl = None

FILE = "bookmarks.json"
CONTEXT = 40  # characters kept on each side of the position


@provisional("0.1")
@dataclass(frozen=True)
class Bookmark:
    name: str
    file: str  # the full path
    pos: int  # the offset when it was set
    line: int  # and the line, from 1
    before: str  # the text that ended at the position
    after: str  # the text that started there


def make(name: str, file: Path | str, text: str, pos: int) -> Bookmark:
    """A bookmark called NAME at POS of TEXT, the contents of FILE."""
    pos = max(0, min(pos, len(text)))
    return Bookmark(
        name,
        str(file),
        pos,
        text.count("\n", 0, pos) + 1,
        text[max(0, pos - CONTEXT) : pos],
        text[pos : pos + CONTEXT],
    )


def _occurrences(text: str, piece: str) -> list[int]:
    found: list[int] = []
    at = text.find(piece)
    while at >= 0:
        found.append(at)
        at = text.find(piece, at + 1)
    return found


@provisional("0.1")
def locate(bookmark: Bookmark, text: str) -> tuple[int, bool]:
    """Where BOOKMARK is in TEXT, and whether the text around it was found.

    The stored offset, if the stored text is still around it.  Otherwise the
    nearest place to that offset with the text before and after, then with
    the text after, then with the text before.  With none of them, the start
    of the stored line.
    """
    before, after = bookmark.before, bookmark.after
    pos = min(bookmark.pos, len(text))
    if text[max(0, pos - len(before)) : pos] == before and text.startswith(after, pos):
        return pos, True
    attempts = (
        (before + after, len(before)) if before and after else None,
        (after, 0) if after else None,
        (before, len(before)) if before else None,
    )
    for attempt in attempts:
        if attempt is None:
            continue
        piece, offset = attempt
        places = [at + offset for at in _occurrences(text, piece)]
        if places:
            return min(places, key=lambda place: (abs(place - bookmark.pos), place)), True
    start = 0
    for _ in range(bookmark.line - 1):
        newline = text.find("\n", start)
        if newline < 0:
            break
        start = newline + 1
    return start, False


@provisional("0.1")
class Bookmarks:
    """The bookmarks by name, and the file that holds them."""

    def __init__(self, file: Path | None = None) -> None:
        self.file = file
        self.entries: dict[str, Bookmark] = {}
        self._stamp: tuple[int, int] | None = None  # the file as last read or written
        self.load()

    def _stat(self) -> tuple[int, int] | None:
        if self.file is None:
            return None
        try:
            found = self.file.stat()
        except OSError:
            return None
        return (found.st_mtime_ns, found.st_size)

    def load(self) -> None:
        self.entries = {}
        self._stamp = self._stat()
        if self.file is None:
            return
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return  # no file yet, or not one of ours: start with none
        raw: Any = cast("dict[str, Any]", data).get("bookmarks") if isinstance(data, dict) else None
        if not isinstance(raw, list):
            return
        for item in cast("list[Any]", raw):
            with contextlib.suppress(TypeError, ValueError, KeyError):
                held = cast("dict[str, Any]", item)
                bookmark = Bookmark(
                    str(held["name"]),
                    str(held["file"]),
                    int(held["pos"]),
                    int(held["line"]),
                    str(held["before"]),
                    str(held["after"]),
                )
                if bookmark.name:
                    self.entries[bookmark.name] = bookmark

    def refresh(self) -> None:
        """Read the file again if another instance has written it."""
        if self.file is not None and self._stat() != self._stamp:
            self.load()

    def save(self) -> bool:
        """Write the file.  False if it could not be written."""
        if self.file is None:
            return True
        listed = [asdict(self.entries[name]) for name in sorted(self.entries)]
        text = json.dumps({"version": 1, "bookmarks": listed}, indent=1, ensure_ascii=False)
        partial = self.file.with_name(f"{self.file.name}.{os.getpid()}.partial")
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(text, encoding="utf-8")
            os.replace(partial, self.file)
        except OSError:
            with contextlib.suppress(OSError):
                partial.unlink()
            return False
        self._stamp = self._stat()
        return True

    def names(self) -> list[str]:
        return sorted(self.entries)

    def get(self, name: str) -> Bookmark:
        found = self.entries.get(name)
        if found is None:
            raise RigError(f"No bookmark is called {name}")
        return found

    @contextlib.contextmanager
    def _change(self) -> Generator[None]:
        """Hold the file for one change: reading it, changing what was read
        and writing it.  Two instances that each read before either wrote
        would each write without the other's bookmark."""
        fd = -1
        if self.file is not None and fcntl is not None:
            with contextlib.suppress(OSError):
                self.file.parent.mkdir(parents=True, exist_ok=True)
                fd = os.open(self.file.with_name(self.file.name + ".lock"), os.O_RDWR | os.O_CREAT)
                fcntl.flock(fd, fcntl.LOCK_EX)  # held for microseconds: wait for it
        try:
            self.refresh()
            yield
        finally:
            if fd >= 0:
                os.close(fd)

    def set(self, bookmark: Bookmark) -> bool:
        """Keep BOOKMARK, in place of one with its name.  False if the file
        could not be written: the bookmark then lasts until the editor exits."""
        with self._change():
            self.entries[bookmark.name] = bookmark
            return self.save()

    def delete(self, name: str) -> bool:
        """Forget the bookmark NAME.  False if the file could not be written."""
        with self._change():
            self.get(name)
            del self.entries[name]
            return self.save()


def bookmarks_file() -> Path:
    return paths.data_dir() / FILE


@provisional("0.1")
def of(editor: Editor) -> Bookmarks:
    """The editor's bookmarks, read when first asked for, and again when the
    file has changed since."""
    held = editor.bookmarks
    if held is None or held.file != bookmarks_file():
        held = editor.bookmarks = Bookmarks(bookmarks_file())
    else:
        held.refresh()
    return held
