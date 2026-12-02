"""Standard commands: files that are looked at, not edited (doc/MEDIA.md)."""

from __future__ import annotations

from rig import media
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.text.buffer import Buffer


def _act(action: str, *kinds: str) -> None:
    """Have ACTION done to the viewer of the focused window."""
    window = ed.window
    shown = window.buffer.media
    if shown is None or (kinds and shown.kind not in kinds):
        what = " or ".join(kinds) if kinds else "file that is shown"
        raise RigError(f"This is not a{'n' if what[:1] in 'aeiou' else ''} {what}")
    window._media_actions.append(action)  # pyright: ignore[reportPrivateUsage]
    ed.update_frames()


@command(name="media.zoom_in")
def zoom_in() -> None:
    """Draw the image larger."""
    _act("zoom_in", "image")


@command(name="media.zoom_out")
def zoom_out() -> None:
    """Draw the image smaller."""
    _act("zoom_out", "image")


@command(name="media.zoom_fit")
def zoom_fit() -> None:
    """Draw the image as large as fits the window, and no larger than it is."""
    _act("zoom_fit", "image")


@command(name="media.zoom_actual")
def zoom_actual() -> None:
    """Draw the image at its own size."""
    _act("zoom_actual", "image")


@command(name="media.play_pause")
def play_pause() -> None:
    """Play what is paused, and pause what is playing."""
    _act("play_pause", "audio", "video")


def reopen(buffer: Buffer, *, as_text: bool) -> Buffer:
    """Show BUFFER's file the other way, in every view that shows it: the
    windows, and the tabs of panels.  The focus stays where it is.  Returns
    the buffer that the file now has."""
    file = buffer.file
    assert file is not None
    views = [
        view
        for frame in ed.frames.values()
        for view in list(frame.views.values())
        if view.buffer is buffer
    ]
    ed.buffers.kill(buffer)
    again = ed.buffers.visit(file, as_text=as_text)
    for view in views:
        view.show(again)
    if not views:
        ed.show(again, focus=True)
    ed.update_frames()
    return again


@command(name="media.as_text")
def as_text() -> None:
    """Open this file's contents as text, in place of the view of it."""
    buffer = ed.buffer
    if buffer.media is None:
        raise RigError("This buffer is text already")
    reopen(buffer, as_text=True)


@command(name="media.view")
def view() -> None:
    """Show this file as what it is (an image, a PDF, audio, video), in
    place of its text.  The text must be saved first."""
    buffer = ed.buffer
    if buffer.media is not None:
        raise RigError("This file is shown already")
    if buffer.file is None or media.of(buffer.file) is None:
        raise RigError("This is not a file that can be shown: an image, a PDF, audio or video")
    if buffer.modified:
        raise RigError("Save the buffer first: what is shown is the file")
    reopen(buffer, as_text=False)
