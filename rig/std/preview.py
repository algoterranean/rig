"""Standard commands: a file drawn as the document that it describes (doc/PREVIEW.md)."""

from __future__ import annotations

from rig import preview
from rig.commands import command
from rig.editor import ed
from rig.errors import ReadOnly, RigError
from rig.std import mouse


@command(name="preview.toggle")
def toggle() -> None:
    """Show this file as the document that it describes, in place of its
    text.  In a window that shows the document, show the text again."""
    window = ed.window
    if window.preview:
        window.hide_preview()
    else:
        window.show_preview()


@command(name="preview.show_at_click")
def show_at_click() -> None:
    """Show the document at the place in the text where the mouse is.  Where
    there is no document to show, select the word under the mouse."""
    found = mouse.target()
    if found is None:
        return
    view, pos = found
    if not view.frame.draws_preview or not preview.available(view.buffer):
        mouse.select_word()
        return
    view.frame.focus_view(view)
    view.selections.extending = False
    view.selections.keep_primary()
    view.selections.primary.select(pos, pos)
    view.show_preview(pos)


@command(name="preview.set_cursor")
def set_cursor() -> None:
    """Put the cursor at the place in the text that the mouse is over in
    the document, focusing that window."""
    mouse.set_cursor()


@command(name="preview.text_at_click")
def text_at_click() -> None:
    """Show the text again, with the cursor at the place that the mouse is
    over in the document."""
    found = mouse.target()
    if found is None:
        return
    view, pos = found
    mouse.set_cursor()
    if view.preview:
        view.hide_preview(pos)


def _scroll(action: str) -> None:
    window = ed.window
    if not window.preview:
        raise RigError("This window shows no preview")
    window.scroll_preview(action)


@command(name="preview.scroll_down")
def scroll_down() -> None:
    """Show the next page of the document."""
    _scroll("page_down")


@command(name="preview.scroll_up")
def scroll_up() -> None:
    """Show the page of the document before this one."""
    _scroll("page_up")


@command(name="preview.line_down")
def line_down() -> None:
    """Move the document up by a line."""
    _scroll("line_down")


@command(name="preview.line_up")
def line_up() -> None:
    """Move the document down by a line."""
    _scroll("line_up")


@command(name="preview.top")
def top() -> None:
    """Show the start of the document."""
    _scroll("top")


@command(name="preview.bottom")
def bottom() -> None:
    """Show the end of the document."""
    _scroll("bottom")


@command(name="preview.read_only")
def read_only() -> None:
    """Say that what is typed in a preview goes nowhere."""
    raise ReadOnly(preview.REFUSAL)
