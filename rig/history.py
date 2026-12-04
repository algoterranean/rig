"""Histories that last (ENGINE 7.5, ALG-41).

The histories of prompts and of searches (`ed.histories`) are kept in
`history.json` in the data directory, by the pattern of `session.json`: looked
at every little while and written whole when they have changed, taken on the
owner thread and written in a worker thread, and written once more when the
engine stops.  The file is read at startup, before any frontend is served.

Each list holds at most `history_limit` entries.  A prompt that hides what is
typed keeps no history (rig/minibuffer.py), so no password reaches the file.
A history that `in_memory` names is not written either: it is there until the
engine stops, and what was typed into it reaches no file (doc/ACP.md 10.4).
Two engines that run at once do not merge their lists: the one that stops
last writes the file.
"""

from __future__ import annotations

import contextlib
import itertools
import json
import os
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig.options import Option
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.editor import Editor

FORMAT = 1
FILE = "history.json"

Option(
    "history_persist",
    bool,
    True,
    "Whether the histories of prompts and searches are kept when the editor stops "
    "and are there again when it starts.",
    group="Files and session",
)
Option(
    "history_limit",
    int,
    200,
    "The most entries that the history of one prompt holds. The oldest are dropped first.",
    minimum=1,
    group="Files and session",
)


_IN_MEMORY = "histories in memory"  # in `ed.kept`, so that it survives re-evaluation


@provisional("0.1")
def in_memory(editor: Editor) -> set[str]:
    """The names of the histories that are kept in memory only.  Add a name
    to it before anything is put in that history: the file is written every
    little while, and a list that is not named here yet is written with it."""
    return editor.kept.setdefault(_IN_MEMORY, set[str]())


def trimmed(entries: list[str], limit: int) -> list[str]:
    """The newest LIMIT of ENTRIES, which are in order of age."""
    return entries[-limit:] if limit > 0 else []


def parse(text: str, limit: int) -> dict[str, list[str]]:
    """The histories that TEXT, the contents of the file, holds.  Whatever in
    it is not a list of strings under a name is left out: the file may have
    been written by hand, or by a later version."""
    try:
        record: Any = json.loads(text)
    except ValueError:
        return {}
    if not isinstance(record, dict):
        return {}
    lists: Any = cast(dict[str, Any], record).get("histories")
    if not isinstance(lists, dict):
        return {}
    found: dict[str, list[str]] = {}
    for name, entries in cast(dict[Any, Any], lists).items():
        if isinstance(name, str) and isinstance(entries, list):
            kept = [entry for entry in cast(list[Any], entries) if isinstance(entry, str) and entry]
            if kept:
                found[name] = trimmed(kept, limit)
    return found


def _write(path: Path, text: str) -> None:
    """Replace the file.  Runs in a worker thread: it touches nothing of the editor's."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)
    os.replace(tmp, path)


@provisional("0.1")
class Histories:
    """The histories as they are written down and as they were read."""

    def __init__(self, editor: Editor, path: Path) -> None:
        self.editor = editor
        self.path = path
        self._written: str | None = None
        self._timer: Any = None
        self._io = threading.Lock()
        self._busy = False
        self._closed = False
        # Writes are numbered in the order they were decided on the owner
        # thread; one is passed over if a later one has been done already.
        self._order = itertools.count(1)
        self._done = 0

    def _limit(self) -> int:
        return int(self.editor.options.history_limit)

    @provisional("0.1")
    def take(self) -> str:
        """The histories as the text of the file.  One that is kept in
        memory only (`in_memory`) is passed over."""
        limit = self._limit()
        unwritten = in_memory(self.editor)
        lists = {
            name: trimmed(entries, limit)
            for name, entries in sorted(self.editor.histories.items())
            if entries and name not in unwritten
        }
        return json.dumps({"format": FORMAT, "histories": lists}, indent=1, ensure_ascii=False)

    @provisional("0.1")
    def restore(self) -> None:
        """Read the file.  What it holds goes before anything that a list
        holds already, which the user's own code may have put there."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError, UnicodeDecodeError:
            return
        limit = self._limit()
        histories = self.editor.histories
        for name, entries in parse(text, limit).items():
            histories[name] = trimmed(entries + histories.get(name, []), limit)
        self._written = self.take()  # nothing to write until something is added

    # -- writing ---------------------------------------------------------------------

    def start(self) -> None:
        """Begin looking, every little while, at whether there is something to write."""
        self._schedule()

    def _schedule(self) -> None:
        loop = self.editor.loop
        if loop is not None and not self._closed:
            # The session's own interval: both are what is kept of a session.
            delay = float(self.editor.options.session_delay)
            self._timer = loop.call_later(delay, self._tick)

    def _tick(self) -> None:
        loop = self.editor.loop
        if loop is None or self._closed:
            return
        self.editor.keep_task(loop.create_task(self.save()))
        self._schedule()

    async def save(self) -> None:
        """Write the histories if they are not what was last written."""
        if self._busy or not self.editor.options.history_persist:
            return
        self._busy = True
        try:
            text = self.take()
            if text != self._written:
                await self.editor.in_thread(self._replace, text, next(self._order))
        except OSError as exc:
            self.editor.note_once(f"The histories could not be written: {exc}")
        finally:
            self._busy = False

    def _replace(self, text: str, order: int) -> None:
        with self._io:
            if order < self._done:
                return
            self._done = order
            _write(self.path, text)
            self._written = text

    def close(self) -> None:
        """The engine is stopping: write the histories as they stand."""
        self._closed = True
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if not self.editor.options.history_persist:
            return
        text = self.take()
        if text == self._written:
            return
        with contextlib.suppress(OSError):
            # Numbered last: a write still under way in a worker thread is of
            # an older state, and is passed over when it gets here.
            self._replace(text, next(self._order))
