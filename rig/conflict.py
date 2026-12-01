"""Merge conflicts in a buffer (WORKSPACE 8.6): finding git's markers, and
the minor mode that shows the parts of each conflict.

A file that git could not merge holds both versions between marker lines:
`<<<<<<<`, ours, an optional `|||||||` and the base, `=======`, theirs,
`>>>>>>>`.  The commands that resolve one are in `rig/std/conflict.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rig.keymap import Keymap
from rig.modes import Mode
from rig.text.buffer import Buffer, Change

LAYER = "conflict"
REFRESH_AFTER = 0.3  # seconds after the last edit
MARKER_SIZE = 7
# How many times a conflict that never ends is given up and the lines after
# its first marker are read again.  Past this the rest is left unread: text
# with that many false starts is not a merge.
_RESCANS = 20


@dataclass(frozen=True)
class Conflict:
    """One conflict, by the lines of its markers, counted from 0."""

    start: int  # <<<<<<<
    base: int | None  # |||||||, if the conflict shows what both began from
    middle: int  # =======
    end: int  # >>>>>>>

    @property
    def ours(self) -> tuple[int, int]:
        """The lines of our side, as [first, end)."""
        return self.start + 1, self.middle if self.base is None else self.base

    @property
    def base_lines(self) -> tuple[int, int] | None:
        """The lines of the base, as [first, end), if they are shown."""
        return None if self.base is None else (self.base + 1, self.middle)

    @property
    def theirs(self) -> tuple[int, int]:
        """The lines of their side, as [first, end)."""
        return self.middle + 1, self.end


def _kind(line: str) -> str:
    """Which marker LINE is: "<", "|", "=" or ">", or "" if it is none.  A
    marker is seven of its character and then a space or the line's end, so
    that a longer run, which git writes for a conflict inside a conflict,
    is text."""
    char = line[:1]
    if char not in "<|=>" or not char or not line.startswith(char * MARKER_SIZE):
        return ""
    return char if len(line) == MARKER_SIZE or line[MARKER_SIZE] == " " else ""


def find(lines: list[str]) -> list[Conflict]:
    """The conflicts in LINES, in order.  Only whole ones: an opening marker
    with nothing after it to end it is text."""
    found: list[Conflict] = []
    rescans = 0
    at = 0
    state = ""  # the part being read: "ours", "base", "theirs", or "" for none
    start = middle = depth = 0
    base: int | None = None
    count = len(lines)
    while at < count or (state and rescans < _RESCANS):
        if at >= count:
            # It never ended.  Its first marker was text, and what follows
            # it may hold conflicts that are whole.
            rescans += 1
            at, state = start + 1, ""
            continue
        kind = _kind(lines[at])
        if state == "base":
            # The base may hold whole conflicts of its own (the two sides
            # had several common ancestors): they are part of it.
            if kind == "<":
                depth += 1
            elif depth:
                depth -= kind == ">"
            elif kind == "=":
                middle, state = at, "theirs"
            elif kind == ">":
                state = ""  # no "=======": not a conflict
        elif kind == "<":
            # In a conflict too: the earlier marker was text, and this one begins it.
            start, base, state = at, None, "ours"
        elif state == "ours":
            if kind == "|":
                base, depth, state = at, 0, "base"
            elif kind == "=":
                middle, state = at, "theirs"
            elif kind == ">":
                state = ""
        elif state == "theirs" and kind == ">":
            found.append(Conflict(start, base, middle, at))
            state = ""
        at += 1
    return found


def may_have(text: str) -> bool:
    """Whether TEXT could hold a conflict: a cheap test before `find`."""
    opening = "<" * MARKER_SIZE
    return text.startswith(opening) or f"\n{opening}" in text


class ConflictMode(Mode):
    """Minor mode for a file that git could not merge: the two sides of each
    conflict are shown in faces of their own, and keys go between the
    conflicts and keep one side or the other."""

    name = "conflict"
    minor = True
    keymap = Keymap("conflict")

    def __init__(self) -> None:
        super().__init__()
        self.conflicts: list[Conflict] = []
        self._timer: Any = None

    def enable(self, buffer: Buffer) -> None:
        buffer.add_listener(self._changed)
        self.refresh()

    def disable(self, buffer: Buffer) -> None:
        buffer.remove_listener(self._changed)
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        buffer.layer(LAYER).clear()
        self.conflicts = []

    def note(self) -> str:
        return str(len(self.conflicts)) if self.conflicts else ""

    def refresh(self) -> None:
        """Find the conflicts as the text is now, and mark their parts."""
        buffer = self.buffer
        assert buffer is not None
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        text = buffer.text
        self.conflicts = find(text.split("\n")) if may_have(text) else []
        layer = buffer.layer(LAYER)
        layer.clear()
        for conflict in self.conflicts:
            parts = [
                ("conflict-marker", (conflict.start, conflict.start + 1)),
                ("conflict-ours", conflict.ours),
                ("conflict-marker", (conflict.middle, conflict.middle + 1)),
                ("conflict-theirs", conflict.theirs),
                ("conflict-marker", (conflict.end, conflict.end + 1)),
            ]
            if conflict.base is not None and conflict.base_lines is not None:
                parts.append(("conflict-marker", (conflict.base, conflict.base + 1)))
                parts.append(("conflict-base", conflict.base_lines))
            for face, (first, end) in parts:
                for line in range(first + 1, end + 1):
                    layer.add(buffer.line_start(line), buffer.line_end(line), line={"face": face})

    def at(self, line: int) -> Conflict | None:
        """The conflict that LINE (from 1) is in, its marker lines included."""
        return next((c for c in self.conflicts if c.start <= line - 1 <= c.end), None)

    def _changed(self, change: Change) -> None:
        if not change.text_changed:
            return  # a redraw, such as the marks themselves ask for
        from rig.editor import current

        # Not at every key: once the typing has paused.
        if self._timer is not None:
            self._timer.cancel()
        self._timer = current().after(REFRESH_AFTER, self._refresh_later)

    def _refresh_later(self) -> None:
        from rig.editor import current

        self._timer = None
        if self.buffer is not None and self in self.buffer.minor_modes:
            self.refresh()
            current().update_frames()


def count(buffer: Buffer) -> int:
    """How many conflicts BUFFER is known to have left: 0 if the mode is off."""
    mode = buffer.minor(ConflictMode)
    return len(mode.conflicts) if mode is not None else 0
