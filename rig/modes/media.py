"""Modes for files that are looked at, not edited (doc/MEDIA.md).

A buffer has one of these by being opened as such a file, not by the pattern
of its name: the same SVG opened as text is XML.  Each is where the keys of
its viewer are, and the name the status bar shows.
"""

from __future__ import annotations

from rig.keymap import Keymap
from rig.modes import Mode


class MediaMode(Mode):
    """What the modes for files that are looked at have in common."""

    name = "media"
    positions = False  # its text is not what is shown
    label = "Media"
    interactive = False
    keymap = Keymap("media")


assert MediaMode.keymap is not None
MediaMode.keymap.bind("C-c C-c", "media.as_text")


class ImageMode(MediaMode):
    """Major mode for an image."""

    name = "image"
    label = "Image"
    interactive = False
    keymap = Keymap("image")


assert ImageMode.keymap is not None
for _key, _command in {
    "+": "media.zoom_in", "=": "media.zoom_in", "-": "media.zoom_out",
    "0": "media.zoom_fit", "1": "media.zoom_actual",
}.items():  # fmt: skip
    ImageMode.keymap.bind(_key, _command)


class PdfMode(MediaMode):
    """Major mode for a PDF."""

    name = "pdf"
    label = "PDF"
    interactive = False


class AudioMode(MediaMode):
    """Major mode for a sound."""

    name = "audio"
    label = "Audio"
    interactive = False
    keymap = Keymap("audio")


class VideoMode(MediaMode):
    """Major mode for a film."""

    name = "video"
    label = "Video"
    interactive = False
    keymap = Keymap("video")


for _mode in (AudioMode, VideoMode):
    assert _mode.keymap is not None
    _mode.keymap.bind("<space>", "media.play_pause")
