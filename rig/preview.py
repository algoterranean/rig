"""A buffer drawn as a document in place of its text (doc/PREVIEW.md).

A window shows either the text of its buffer or, for a mode that has one, a
preview of it: the document that the text describes.  `View.preview` says
which, and `View.show_preview` and `View.hide_preview` change it.  Here are
the document of a buffer, the pictures that it names, and the keys of a
window that shows one.
"""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlsplit

from rig import media
from rig.keymap import Keymap
from rig.modes import Mode

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.text.buffer import Buffer

# What is said when something would change the text from a window that does not show it.
REFUSAL = "The preview is not for editing: C-c C-c shows the text"

# A number for each document made, so that a frontend that holds one can be
# seen to hold the current one, whichever buffer it is of.
_versions = itertools.count(1)


@dataclass
class Document:
    """What a buffer's text describes, as it was when the text was at `tick`."""

    version: int
    blocks: list[dict[str, Any]]
    resources: list[int]  # the pictures in it, for a frame to be told of
    tick: int
    mode: type
    file: Path | None  # what the names of its pictures were looked for beside


def available(buffer: Buffer) -> bool:
    """Whether BUFFER's mode can draw it as a document."""
    mode = buffer.mode
    return isinstance(mode, Mode) and type(mode).preview is not Mode.preview


def document(editor: Editor, buffer: Buffer) -> Document | None:
    """BUFFER as a document, parsed again only when its text has changed."""
    mode = buffer.mode
    if not isinstance(mode, Mode):
        return None
    cached = buffer.locals.get("_preview")
    if (
        isinstance(cached, Document)
        and cached.tick == buffer.tick
        and cached.mode is type(mode)
        and cached.file == buffer.file
    ):
        return cached
    blocks = mode.preview(buffer.text)
    if blocks is None:
        return None
    resources: list[int] = []
    for image in _images(blocks):
        path = _picture(buffer, str(image[1]))
        if path is None:
            image.extend([None, ""])
        else:
            kind = media.kind_of(path)
            assert kind is not None
            resource = editor.resources.file(path, "image", kind[1])
            resources.append(resource)
            image.extend([resource, media.version_of(path)])
    made = Document(next(_versions), blocks, resources, buffer.tick, type(mode), buffer.file)
    buffer.locals["_preview"] = made
    return made


def _images(blocks: list[dict[str, Any]]) -> Iterator[list[Any]]:
    """Every picture in BLOCKS, as the list that it is in the document."""

    def within(inlines: list[Any]) -> Iterator[list[Any]]:
        for node in inlines:
            kind = node[0]
            if kind == "img":
                yield node
            elif kind in ("em", "strong", "del"):
                yield from within(node[1])
            elif kind == "a":
                yield from within(node[3])

    for block in blocks:
        kind = block["t"]
        if kind in ("heading", "p"):
            yield from within(block["c"])
        elif kind == "table":
            for cell in block["head"]:
                yield from within(cell)
            for row in block["rows"]:
                for cell in row["c"]:
                    yield from within(cell)
        elif kind in ("quote", "list", "item"):
            yield from _images(block["c"])


def _picture(buffer: Buffer, source: str) -> Path | None:
    """The file that SOURCE names, if it is a picture on this machine.  An
    address anywhere else is not fetched (PREVIEW P10)."""
    try:
        parts = urlsplit(source)
    except ValueError:
        return None
    if len(parts.scheme) == 1:  # a drive, not a scheme: `C:\pictures\one.png`
        name = source
    elif parts.scheme not in ("", "file") or parts.netloc not in ("", "localhost"):
        return None
    else:
        name = unquote(parts.path)
    if not name:
        return None
    path = Path(name).expanduser()
    if not path.is_absolute():
        if buffer.file is None:
            return None
        path = Path(buffer.file).parent / path
    shown = media.of(path)
    return path if shown is not None and shown.kind == "image" else None


# The keys of a window that shows a preview.  They come before the keys of
# the buffer's mode, and a key that would type a character is refused.
keymap = Keymap("preview")
keymap.default = "preview.read_only"
for _key, _command in {
    "C-v": "preview.scroll_down", "<next>": "preview.scroll_down",
    "<space>": "preview.scroll_down",
    "M-v": "preview.scroll_up", "<prior>": "preview.scroll_up",
    "S-<space>": "preview.scroll_up",
    "C-n": "preview.line_down", "<down>": "preview.line_down",
    "C-p": "preview.line_up", "<up>": "preview.line_up",
    "M-<": "preview.top", "<home>": "preview.top", "C-<home>": "preview.top",
    "M->": "preview.bottom", "<end>": "preview.bottom", "C-<end>": "preview.bottom",
}.items():  # fmt: skip
    keymap.bind(_key, _command)
