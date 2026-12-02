"""Saving unasked (ENGINE 11.3, ALG-41).

With the `auto_save` option set, the buffers that have unsaved changes are
written to their files without a command: when the frontend's window loses
focus (`focus`), or a moment after the last change (`delay`).  Only a file
that is still as the buffer last read or wrote it is written.  One that
changed on disk, was removed, or was never written is left to `files.save`,
which asks or creates.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from rig.options import Option
from rig.stability import provisional
from rig.text.buffer import Buffer, after_change, stamp_of

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.timers import Timer

Option(
    "auto_save",
    str,
    "off",
    "When files are saved without being asked: `off` for never, `focus` for when "
    "the window loses focus, `delay` for `auto_save_delay` seconds after the last change.",
    choices=("off", "focus", "delay"),
    group="Files and session",
)
Option(
    "auto_save_delay",
    float,
    1.0,
    "Seconds after the last change before files are saved, when `auto_save` is `delay`.",
    minimum=0.1,
    group="Files and session",
)

# In a buffer's locals while a save that nobody asked for is writing it.  A
# `before_save` hook that changes text the user is typing looks for it.
SAVING = "auto_saving"
_FAILED = "_auto_save_failed"  # likewise: the failure the user was told of


def savable(buffer: Buffer) -> bool:
    """Whether BUFFER is one that is saved unasked: it has unsaved changes,
    and its file is on disk as the buffer last read or wrote it."""
    if buffer.file is None or buffer.media is not None or not buffer.modified:
        return False
    stamp = buffer.disk_stamp
    return stamp is not None and stamp_of(buffer.file) == stamp


@provisional("0.1")
class AutoSave:
    """The saving that one editor does unasked."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self._timer: Timer | None = None
        self._due = 0.0  # when the pause after the last change is over

    @provisional("0.1")
    def save_all(self) -> list[Buffer]:
        """Save every buffer that `savable` allows.  Returns those written."""
        editor = self.editor
        saved: list[Buffer] = []
        for buffer in list(editor.buffers):
            if not savable(buffer):
                continue
            buffer.locals[SAVING] = True
            try:
                buffer.save()
            except Exception as exc:  # noqa: BLE001 - a hook's fault must not stop the others
                said = f"{buffer.name} could not be saved unasked: {exc}"
                if buffer.locals.get(_FAILED) != said:  # once, not at every pause
                    buffer.locals[_FAILED] = said
                    editor.message(said, kind="warning")
            else:
                buffer.locals.pop(_FAILED, None)
                saved.append(buffer)
            finally:
                buffer.locals.pop(SAVING, None)
        if saved:
            names = ", ".join(buffer.name for buffer in saved)
            editor.message(f"Saved unasked: {names}", kind="log")
            editor.update_frames()
        return saved

    def focus_lost(self) -> None:
        """The frontend's window lost focus."""
        if self.editor.options.auto_save == "focus":
            self.save_all()

    def changed(self, buffer: Buffer) -> None:
        """BUFFER changed: with `delay`, the pause before the save starts again."""
        editor = self.editor
        if buffer.file is None or editor.options.auto_save != "delay":
            return
        delay = float(editor.options.auto_save_delay)
        self._due = time.monotonic() + delay
        if self._timer is None:
            self._timer = editor.timers.add("after", delay, self._fire, __name__)

    def _fire(self) -> None:
        self._timer = None
        editor = self.editor
        if editor.options.auto_save != "delay":
            return
        left = self._due - time.monotonic()
        if left > 0.005:
            # There were changes since the timer was set: wait out the rest.
            self._timer = editor.timers.add("after", left, self._fire, __name__)
            return
        self.save_all()


def _changed(buffer: Buffer, start: int, old_end: int, new_end: int) -> None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    saver: AutoSave | None = getattr(editor, "autosave", None)
    if saver is not None:
        saver.changed(buffer)


after_change.add(_changed)
