"""Standard commands: the tabs of a window (WORKSPACE 7).

A window's tabs are the buffers of its project that were shown in it, in an
order of its own: a buffer is a tab of the windows that showed it, not of
every window.  A frontend that draws the workbench shows them as a strip
above the window; the commands work in any frontend.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.menu import key_of
from rig.std import files, links
from rig.window import Window

if TYPE_CHECKING:
    from rig.text.buffer import Buffer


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


def _target(name: str, window_id: int) -> tuple[Window, Buffer]:
    """The window WINDOW_ID, or the current one, and its tab for the buffer
    called NAME, or the one it shows."""
    window: Window = ed.window
    if window_id:
        found = window.frame.views.get(window_id)
        if not isinstance(found, Window) or found not in found.frame.windows():
            raise RigError(f"No window {window_id}")
        window = found
    buffer = ed.buffers.get(name) if name else window.buffer
    if buffer is None:
        raise RigError(f"No buffer called {name}")
    return window, buffer


def _scratch() -> Buffer:
    return ed.buffers.get("*scratch*") or ed.buffers.new("*scratch*")


def _unsaved(buffer: Buffer) -> bool:
    """Whether closing BUFFER would lose changes: an empty buffer with no
    file loses nothing."""
    return bool(buffer.modified) and (buffer.file is not None or len(buffer) > 0)


def _editors_own(buffer: Buffer) -> bool:
    """Scratch, messages: not something the user opened."""
    return buffer.file is None and buffer.name.startswith("*")


def _elsewhere(window: Window, buffer: Buffer) -> bool:
    """Whether another window of the frame has BUFFER as a tab."""
    return any(buffer in other.tabs for other in window.frame.windows() if other is not window)


@command(name="tabs.close")
async def close_tab(name: str = "", window_id: int = 0) -> None:
    """Close a tab: the window's own, or the one for the buffer called NAME.
    WINDOW_ID is the window whose tab it is, when that is not the current
    one.  When another window has the buffer as a tab, the tab goes from
    this window alone, and the buffer stays open.  Otherwise the buffer is
    closed; one with changes that are not saved is asked about first.  A
    window whose last tab this was is closed too, when it is not the only
    one, and the windows left share the main area evenly."""
    window, buffer = _target(name, window_id)
    frame = window.frame
    last = window.tabs == [buffer] and len(frame.windows()) > 1
    if _elsewhere(window, buffer):
        # Open in another window too: the tab goes from this one alone (the owner's decision).
        window.close_tab(buffer, _scratch())
        _after_last(window, last)
        return
    if _unsaved(buffer):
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


def _close_many(window: Window, doomed: list[Buffer], keep: Buffer | None = None) -> int:
    """Close WINDOW's tabs of DOOMED, each as `tabs.close` would but with no
    question: one with changes that are not saved is kept, and so is a
    pinned tab and one of the editor's own buffers.  If the window shows a
    tab that goes, it shows KEEP first, when one is given.  It gives
    how many went."""
    closing = [
        b
        for b in doomed
        if not ed.workspaces.pinned(b)
        and not _editors_own(b)
        and (_elsewhere(window, b) or not _unsaved(b))
    ]
    kept = sum(1 for b in doomed if b not in closing and _unsaved(b) and not _editors_own(b))
    if keep is not None and window.buffer in closing:
        window.show(keep)
    for buffer in closing:
        if _elsewhere(window, buffer):
            window.close_tab(buffer, _scratch())
        else:
            files.kill(buffer)
    if kept:
        ed.message(f"{kept} with unsaved changes {'was' if kept == 1 else 'were'} kept")
    return len(closing)


@command(name="tabs.close_others")
def close_other_tabs(name: str = "", window_id: int = 0) -> None:
    """Close every tab of the window but the one it shows, or the one for
    the buffer called NAME.  One with changes that are not saved is kept,
    and so are pinned tabs and the editor's own buffers.  WINDOW_ID is the
    window, when that is not the current one."""
    window, buffer = _target(name, window_id)
    others = [b for b in window.tabs if b is not buffer]
    if not others:
        raise RigError("The window has no other tab")
    _close_many(window, others, buffer)


def _close_side(name: str, window_id: int, right: bool) -> None:
    window, buffer = _target(name, window_id)
    tabs = window.tabs
    if buffer not in tabs:
        raise RigError(f"{buffer.name} is not a tab of the window")
    here = tabs.index(buffer)
    doomed = tabs[here + 1 :] if right else tabs[:here]
    if not doomed:
        raise RigError(f"The window has no tab to the {'right' if right else 'left'}")
    _close_many(window, doomed, buffer)


@command(name="tabs.close_left")
def close_tabs_left(name: str = "", window_id: int = 0) -> None:
    """Close the tabs to the left of the window's own, or of the one for the
    buffer called NAME.  The tabs kept are those that `tabs.close_others`
    keeps."""
    _close_side(name, window_id, right=False)


@command(name="tabs.close_right")
def close_tabs_right(name: str = "", window_id: int = 0) -> None:
    """Close the tabs to the right of the window's own, or of the one for
    the buffer called NAME.  The tabs kept are those that `tabs.close_others`
    keeps."""
    _close_side(name, window_id, right=True)


@command(name="tabs.close_saved")
def close_saved_tabs(window_id: int = 0) -> None:
    """Close the window's tabs that have no changes to save, but for pinned
    tabs and the editor's own buffers.  WINDOW_ID is the window, when that
    is not the current one."""
    window, _ = _target("", window_id)
    _close_many(window, [b for b in window.tabs if not _unsaved(b)])


@command(name="tabs.close_all")
def close_all_tabs(window_id: int = 0) -> None:
    """Close all of the window's tabs.  One with changes that are not saved
    is kept, and so are pinned tabs and the editor's own buffers.  A window
    left with none of the user's tabs is closed, when it is not the only
    one.  WINDOW_ID is the window, when that is not the current one."""
    window, _ = _target("", window_id)
    closed = _close_many(window, list(window.tabs))
    if closed and not [b for b in window.tabs if not _editors_own(b)]:
        _after_last(window, len(window.frame.windows()) > 1)


@command(name="tabs.toggle_pin")
def toggle_pin(name: str = "", window_id: int = 0) -> None:
    """Pin the window's tab, or the one for the buffer called NAME, or unpin
    it if it is pinned.  Pinned tabs come first, and the commands that close
    many tabs leave them open.  A pin is the project's: its other windows
    and the project sidebar follow."""
    window, buffer = _target(name, window_id)
    frame = window.frame
    workspace = frame.workspace_of(window)
    if buffer not in ed.workspaces.listed(workspace):
        raise RigError(f"{buffer.name} is not one of the project's tabs")
    ed.workspaces.pin(workspace, buffer, buffer not in workspace.pinned)


def menu_items(window: Window, buffer: Buffer) -> list[tuple[str, str, list[Any], bool] | None]:
    """The context menu of BUFFER's tab in WINDOW (WORKSPACE 7), as VS Code
    has it: each item a label, the command it runs, its arguments, and
    whether it can run now.  None stands between groups."""
    tabs = window.tabs
    here = tabs.index(buffer) if buffer in tabs else 0
    tab: list[Any] = [buffer.name, window.id]
    workspace = window.frame.workspace_of(window)
    items: list[tuple[str, str, list[Any], bool] | None] = [
        ("Close", "tabs.close", tab, True),
        ("Close Others", "tabs.close_others", tab, len(tabs) > 1),
        ("Close to the Left", "tabs.close_left", tab, here > 0),
        ("Close to the Right", "tabs.close_right", tab, here < len(tabs) - 1),
        ("Close Saved", "tabs.close_saved", [window.id], True),
        ("Close All", "tabs.close_all", [window.id], True),
    ]
    if buffer.file is not None:
        items.append(None)
        items.append(("Copy Path", "files.copy_path", [str(buffer.file)], True))
        if ed.workspaces.containing(buffer.file) is not None:
            relative = ("Copy Relative Path", "files.copy_relative_path", [str(buffer.file)], True)
            items.append(relative)
    if buffer in ed.workspaces.listed(workspace):
        pinned = buffer in workspace.pinned
        items.append(None)
        items.append(("Unpin" if pinned else "Pin", "tabs.toggle_pin", tab, True))
    return items


@command(name="tabs.menu")
async def tab_menu(name: str = "", window_id: int = 0) -> None:
    """Show the context menu of a tab at the pointer, and run what is chosen
    from it: the window's own tab, or the one for the buffer called NAME.
    Each of its items is a command of its own.  Only a frontend that draws
    such menus shows it."""
    window, buffer = _target(name, window_id)
    items = menu_items(window, buffer)
    keymaps = ed.dispatcher.active_keymaps(window.frame)
    offered: list[dict[str, Any]] = []
    for index, item in enumerate(items):
        if item is None:
            offered.append({"separator": True})
            continue
        label, run, _, enabled = item
        shown: dict[str, Any] = {"id": str(index), "label": label}
        key = key_of(run, keymaps)
        if key:
            shown["key"] = key
        if not enabled:
            shown["enabled"] = False
        offered.append(shown)
    chosen = await links.menu(window.frame, offered)
    if chosen is None or not chosen.isdigit() or int(chosen) >= len(items):
        return
    picked = items[int(chosen)]
    if picked is not None and picked[3]:
        await ed.call(picked[1], *picked[2])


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
