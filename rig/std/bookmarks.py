"""Standard commands: bookmarks (ENGINE 7.6)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from rig import bookmarks, paths
from rig.commands import Ask, command
from rig.editor import current, ed
from rig.errors import RigError


def _names() -> list[str]:
    names = bookmarks.of(current()).names()
    if not names:
        raise RigError("There are no bookmarks")
    return names


@command(name="bookmark.set")
def bookmark_set(name: Annotated[str, Ask.string("Set bookmark: ", history="bookmarks")]) -> None:
    """Give the cursor's position in this file the name NAME.  The bookmark
    is kept across restarts, and is found again after the file changes."""
    name = name.strip()
    if not name:
        raise RigError("A bookmark needs a name")
    buffer = ed.buffer
    if buffer.file is None:
        raise RigError(f"{buffer.name} has no file: a bookmark is a place in a file")
    mark = bookmarks.make(name, buffer.file, buffer.text, ed.window.cursor.pos)
    if bookmarks.of(current()).set(mark):
        ed.message(f"Bookmark {name} set")
    else:
        file = paths.abbreviate(bookmarks.bookmarks_file())
        ed.message(f"Bookmark {name} set, but {file} could not be written", kind="warning")


def go(name: str) -> None:
    """Show the file of the bookmark NAME with the cursor at its place."""
    mark = bookmarks.of(current()).get(name)
    file = Path(mark.file)
    if not file.is_file():
        raise RigError(f"The file of bookmark {name} is gone: {paths.abbreviate(file)}")
    origin = ed.window
    left = (origin.buffer, origin.cursor.pos)
    buffer = ed.buffers.visit(file)
    view = ed.show(buffer, focus=True)
    # The way back is kept by the window that the jump is made in.  Another
    # window that showed the file already keeps where its own cursor was.
    view.jumps.push(*(left if view is origin else (view.buffer, view.cursor.pos)))
    pos, found = bookmarks.locate(mark, buffer.text)
    view.selections.keep_primary()
    view.selections.primary.select(pos, pos)
    view.reveal()
    if not found:
        ed.message(f"The text around bookmark {name} has changed: this is its line")


@command(name="bookmark.jump")
def bookmark_jump(
    name: Annotated[str, Ask.choice("Jump to bookmark: ", _names, history="bookmarks")],
) -> None:
    """Go to the bookmark NAME, visiting its file if it is not open."""
    go(name)


@command(name="bookmark.delete")
def bookmark_delete(name: Annotated[str, Ask.choice("Delete bookmark: ", _names)]) -> None:
    """Forget the bookmark NAME."""
    if bookmarks.of(current()).delete(name):
        ed.message(f"Bookmark {name} deleted")
    else:
        file = paths.abbreviate(bookmarks.bookmarks_file())
        ed.message(
            f"Bookmark {name} deleted, but {file} could not be written: "
            "it will be back at the next start",
            kind="warning",
        )
