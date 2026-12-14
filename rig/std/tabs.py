"""Standard commands: the tabs of a window (WORKSPACE 7).

A window's tabs are the buffers of its project that were shown in it, in an
order of its own: a buffer is a tab of the windows that showed it, not of
every window.  A frontend that draws the workbench shows them as a strip
above the window; the commands work in any frontend.
"""

from __future__ import annotations

from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.std import files
from rig.window import Window


def _step(delta: int) -> None:
    window: Window = ed.window
    if len(window.tabs) < 2:
        raise RigError("The window has no other tab")
    here = window.tabs.index(window.buffer)
    window.show(window.tabs[(here + delta) % len(window.tabs)])


@command(name="tabs.next")
def next_tab() -> None:
    """Show the window's next tab; after the last, the first."""
    _step(1)


@command(name="tabs.previous")
def previous_tab() -> None:
    """Show the window's previous tab; before the first, the last."""
    _step(-1)


@command(name="tabs.close")
async def close_tab(name: str = "", window_id: int = 0) -> None:
    """Close a tab: the window's own, or the one for the buffer called NAME.
    WINDOW_ID is the window whose tab it is, when that is not the current
    one.  When another window has the buffer as a tab, the tab goes from
    this window alone, and the buffer stays open.  Otherwise the buffer is
    closed; one with changes that are not saved is asked about first.  A
    window whose last tab this was is closed too, when it is not the only
    one, and the windows left share the main area evenly."""
    window: Window = ed.window
    if window_id:
        found = window.frame.views.get(window_id)
        if not isinstance(found, Window) or found not in found.frame.windows():
            raise RigError(f"No window {window_id}")
        window = found
    buffer = ed.buffers.get(name) if name else window.buffer
    if buffer is None:
        raise RigError(f"No buffer called {name}")
    frame = window.frame
    last = window.tabs == [buffer] and len(frame.windows()) > 1
    if any(buffer in other.tabs for other in frame.windows() if other is not window):
        # Open in another window too: the tab goes from this one alone (the owner's decision).
        window.close_tab(buffer, ed.buffers.get("*scratch*") or ed.buffers.new("*scratch*"))
        _after_last(window, last)
        return
    if buffer.modified and (buffer.file is not None or len(buffer) > 0):
        answer = await ed.minibuffer.read(
            f"{buffer.name} has changes that are not saved. Close it anyway? (y or n) ",
            keys="yn",
        )
        if answer.strip().lower() not in ("y", "yes"):
            ed.message("Nothing was closed")
            return
    files.kill(buffer)
    _after_last(window, last)


def _after_last(window: Window, last: bool) -> None:
    """When LAST, the tab that was closed was the window's last: the
    window goes, and the windows left share the main area evenly."""
    frame = window.frame
    if last and window in frame.windows() and len(frame.windows()) > 1:
        frame.delete_window(window)
        frame.balance()


@command(name="tabs.close_others")
def close_other_tabs() -> None:
    """Close every tab of the window but the one it shows.  A buffer that
    another window has as a tab stays open there; the rest are closed.  One
    with changes that are not saved is kept, and so are the editor's own
    buffers."""
    window: Window = ed.window
    others = [b for b in window.tabs if b is not window.buffer]
    if not others:
        raise RigError("The window has no other tab")
    kept = 0
    scratch = ed.buffers.get("*scratch*") or ed.buffers.new("*scratch*")
    elsewhere = [other for other in window.frame.windows() if other is not window]
    for buffer in others:
        if any(buffer in other.tabs for other in elsewhere):
            # Open in another window: the tab goes from here alone.
            window.close_tab(buffer, scratch)
            continue
        if buffer.file is None and buffer.name.startswith("*"):
            continue  # scratch, messages: not something the user opened
        if buffer.modified:
            kept += 1
            continue
        files.kill(buffer)
    if kept:
        ed.message(f"{kept} with unsaved changes {'was' if kept == 1 else 'were'} kept")


def _move(delta: int) -> None:
    window: Window = ed.window
    tabs = window.tabs
    here = tabs.index(window.buffer)
    to = here + delta
    if not 0 <= to < len(tabs):
        raise RigError("The tab is at the end already")
    window.move_tab(here, to)


@command(name="tabs.move_left")
def move_tab_left() -> None:
    """Move the window's tab one place to the left.  The order is the
    window's own: the other windows and the project sidebar keep theirs."""
    _move(-1)


@command(name="tabs.move_right")
def move_tab_right() -> None:
    """Move the window's tab one place to the right."""
    _move(1)


@command(name="view.toggle_modeline")
def toggle_modeline() -> None:
    """Show or hide the modeline along the bottom of each window.  (Only a
    frontend with a status bar can do without it.)"""
    shown = not ed.options.get("modeline", False)
    ed.options.modeline = shown
    ed.update_frames()
    ed.message("Modelines are shown" if shown else "Modelines are hidden")


@command(name="view.toggle_tabs")
def toggle_tabs() -> None:
    """Show or hide the strip of tabs above each window."""
    shown = not ed.options.get("tabs", True)
    ed.options.tabs = shown
    ed.update_frames()
    ed.message("Tabs are shown" if shown else "Tabs are hidden")
