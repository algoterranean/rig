"""Files that are looked at, not edited (doc/MEDIA.md): images, PDFs, audio
and video.

Such a file is opened as a buffer whose file is not read.  What a window on
it shows is for the frontend to draw, from the file itself; the buffer's
text is a line or two saying what the file is, for a frontend that draws
nothing.
"""

from __future__ import annotations

import mimetypes
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# The kinds, and for each the endings of the names of its files with the
# type each is served as.  These are what the browser in the Electron
# frontend can show; what it cannot (TIFF, HEIC) is not here.
KINDS: dict[str, dict[str, str]] = {
    "image": {
        "png": "image/png", "apng": "image/apng", "jpg": "image/jpeg", "jpeg": "image/jpeg",
        "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp", "ico": "image/x-icon",
        "avif": "image/avif", "svg": "image/svg+xml",
    },
    "pdf": {"pdf": "application/pdf"},
    "audio": {
        "mp3": "audio/mpeg", "wav": "audio/wav", "ogg": "audio/ogg", "oga": "audio/ogg",
        "flac": "audio/flac", "m4a": "audio/mp4", "aac": "audio/aac", "opus": "audio/ogg",
        "weba": "audio/webm",
    },
    "video": {
        "mp4": "video/mp4", "m4v": "video/mp4", "webm": "video/webm", "mov": "video/quicktime",
        "ogv": "video/ogg", "mkv": "video/x-matroska",
    },
}  # fmt: skip
NAMES = {"image": "Image", "pdf": "PDF", "audio": "Audio", "video": "Video"}


@dataclass(frozen=True)
class Media:
    """What a media buffer shows."""

    kind: str  # "image", "pdf", "audio" or "video"
    path: Path
    mime: str


def kind_of(path: Path | str) -> tuple[str, str] | None:
    """(kind, type) for a file with PATH's name, or None if it is one to read as text."""
    ending = Path(path).suffix.lower().lstrip(".")
    if not ending:
        return None
    for kind, endings in KINDS.items():
        if ending in endings:
            return kind, endings[ending]
    return None


def of(path: Path) -> Media | None:
    """PATH as something to look at, if its name says it is and it is a file."""
    found = kind_of(path)
    try:
        if found is None or not path.is_file():
            return None
    except OSError:
        return None
    return Media(found[0], path, found[1])


def current(buffer: Any) -> Media | None:
    """What BUFFER shows, at the file it visits now: a buffer whose file was
    renamed shows the file under its new name."""
    shown: Media | None = buffer.media
    file: Path | None = buffer.file
    if shown is None or file is None or shown.path == file:
        return shown
    found = kind_of(file)
    # Renamed to a name that says nothing of what it is, it is still what it was.
    moved = (
        Media(found[0], file, found[1])
        if found is not None
        else Media(shown.kind, file, shown.mime)
    )
    buffer.media = moved
    return moved


def size_of(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def readable_size(size: int | None) -> str:
    """1536 as "1.5 KiB"."""
    if size is None:
        return "size unknown"
    amount = float(size)
    for unit in ("bytes", "KiB", "MiB", "GiB"):
        if amount < 1024 or unit == "GiB":
            return f"{int(amount)} {unit}" if unit == "bytes" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{size} bytes"


def description(media: Media) -> str:
    """The text of a media buffer: what the file is, for a frontend that
    draws no viewer.  Nothing in it comes from inside the file."""
    kind = NAMES.get(media.kind, media.kind)
    return (
        f"{media.path.name}\n"
        f"{kind} ({media.mime}), {readable_size(size_of(media.path))}\n"
        "\n"
        "This file is shown, not edited.  A frontend that draws it shows it here;\n"
        "this one does not.  `media.as_text` opens its contents as text.\n"
    )


def version_of(path: Path) -> str:
    """Something that changes when the file is written again."""
    try:
        status = path.stat()
        # The inode too: a file put in the place of another can have the
        # time and the size of the one it replaced.
        return f"{status.st_mtime_ns:x}-{status.st_size:x}-{status.st_ino:x}"
    except OSError:
        return "0"


mimetypes.add_type("image/avif", ".avif")
