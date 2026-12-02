"""Standard commands: the mouse.  A mouse event is a key such as `<mouse-1>`; the
event itself is in `ed.frame.last_event`."""

from __future__ import annotations

from typing import Any, cast

from rig import folding, outline, sticky
from rig.commands import command
from rig.editor import ed
from rig.window import View


def target() -> tuple[View, int] | None:
    """The view that the mouse event now being handled is in, and the
    position in its buffer that the event is at."""
    frame = ed.frame
    event: Any = frame.last_event if frame is not None else None
    if frame is None or not isinstance(event, dict):
        return None
    event = cast(dict[str, Any], event)
    view = frame.views.get(int(event.get("view", -1)))
    if view is None:
        return None
    buf = view.buffer
    line = max(1, min(buf.line_count, int(event.get("line", 1))))
    pos = buf.position(line, int(event.get("offset", 0)))
    return view, pos if buf.is_boundary(pos) else buf.prev_boundary(pos)


@command(name="mouse.set_cursor")
def set_cursor() -> None:
    """Put the one cursor where the mouse was pressed, focusing that view."""
    found = target()
    if found is None:
        return
    view, pos = found
    view.frame.focus_view(view)
    view.selections.extending = False
    view.selections.keep_primary()
    view.selections.primary.select(pos, pos)


@command(name="mouse.drag")
def drag() -> None:
    """Extend the selection to where the mouse has been dragged."""
    found = target()
    if found is not None:
        view, pos = found
        primary = view.selections.primary
        primary.select(primary.anchor.pos, pos)


@command(name="mouse.add_cursor")
def add_cursor() -> None:
    """Add a cursor where the mouse was pressed."""
    found = target()
    if found is not None:
        view, pos = found
        view.frame.focus_view(view)
        view.selections.add(pos)


@command(name="mouse.select_word")
def select_word() -> None:
    """Select the word under the mouse."""
    found = target()
    if found is not None:
        view, pos = found
        word = view.buffer.syntax.word_at(pos)
        if word is not None:
            view.selections.keep_primary()
            view.selections.primary.select(*word)


@command(name="mouse.select_line")
def select_line() -> None:
    """Select the line under the mouse."""
    found = target()
    if found is not None:
        view, pos = found
        buf = view.buffer
        line = buf.line_of(pos)
        end = buf.line_start(line + 1) if line < buf.line_count else buf.line_end(line)
        view.selections.keep_primary()
        view.selections.primary.select(buf.line_start(line), end)


@command(name="mouse.sticky")
def sticky_row() -> None:
    """A press on a row that sticky scroll has pinned at the top of a
    window: go to the line that the row shows, at the name that opens the
    scope, and leave an entry in the jump list."""
    frame = ed.frame
    event: Any = frame.last_event if frame is not None else None
    if frame is None or not isinstance(event, dict):
        return
    event = cast(dict[str, Any], event)
    view = frame.views.get(int(event.get("view", -1)))
    if view is None:
        return
    buf = view.buffer
    line = max(1, min(buf.line_count, int(event.get("line", 1))))
    frame.focus_view(view)
    outline.go_to(view, sticky.name_on(buf, line))


@command(name="mouse.gutter")
async def gutter() -> None:
    """A press in the gutter.  On the twist of a line that can be folded it
    folds or unfolds what starts there; in any other column it sets or
    removes a breakpoint on the line."""
    frame = ed.frame
    event: Any = frame.last_event if frame is not None else None
    if frame is None or not isinstance(event, dict):
        return
    event = cast(dict[str, Any], event)
    if event.get("area") != f"gutter:{folding.COLUMN}":
        await ed.call("debug.toggle_breakpoint_at_mouse")
        return
    view = frame.views.get(int(event.get("view", -1)))
    if view is None:
        return
    from rig.std.folding import toggle_line

    buf = view.buffer
    line = max(1, min(buf.line_count, int(event.get("line", 1))))
    toggle_line(buf, line, starting=True)
