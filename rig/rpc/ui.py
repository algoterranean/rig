"""RPC methods a frontend calls: attaching, viewports, acknowledgements, input (ENGINE 4.2)."""

from __future__ import annotations

import asyncio
from typing import Any

from rig import workbench
from rig.errors import RpcError
from rig.rpc.api import CAPABILITIES, PROTOCOL, method
from rig.rpc.protocol import Connection
from rig.window import Frame, Split, Window

PROTOCOL_MISMATCH = -32001
NO_SUCH_FRAME = -32002
FRAME_IN_USE = -32003


def _frame(conn: Connection) -> Frame:
    frame = conn.frame
    if not isinstance(frame, Frame):
        raise RpcError("this connection has not attached a frame")
    return frame


def _closed(conn: Connection) -> None:
    frame = conn.frame
    if isinstance(frame, Frame) and frame.conn is conn:
        frame.detach()


@method("ui.attach")
def attach(conn: Connection, options: dict[str, Any] | None = None) -> dict[str, Any]:
    """Create a frame for this connection, or reattach to one, and start sending `redraw`."""
    options = options or {}
    theirs = options.get("protocol")
    if theirs != PROTOCOL:
        raise RpcError(
            f"protocol mismatch: the engine speaks version {PROTOCOL}, the frontend {theirs}",
            code=PROTOCOL_MISMATCH,
            data={"engine": PROTOCOL, "frontend": theirs},
        )
    if conn.frame is not None:
        raise RpcError("this connection already has a frame")
    wanted: list[str] = list(options.get("capabilities") or [])
    capabilities = [c for c in wanted if c in CAPABILITIES]
    editor = conn.editor
    if "frame" in options:
        frame = editor.frames.get(options["frame"])
        if not isinstance(frame, Frame) or frame.token != options.get("token"):
            raise RpcError("no such frame; it may have expired", code=NO_SUCH_FRAME)
        if frame.attached:
            raise RpcError("that frame is attached to another connection", code=FRAME_IN_USE)
        frame.reattach(conn, capabilities)
    else:
        frame = Frame(editor, conn, capabilities)
    conn.frame = frame
    conn.on_close.append(_closed)
    places: list[Any] = options.get("places") or []
    frame.places = [str(p) for p in places]
    editor.last_frame = frame
    # An interrupt must be seen while the loop is busy, so it is spotted on the
    # reader thread before the line is queued (ENGINE 3).

    def spot_interrupt(line: bytes) -> None:
        if b'"input.interrupt"' in line:
            # Whichever loop is serving: the debugger's while it has a command paused.
            editor.dispatcher.interrupt_from_thread()

    conn.intercept = spot_interrupt
    from rig.hooks import ui_attached

    # The layout a session kept for this frame, before anything else is told
    # of the frame: what it then sees is the frame as it will be shown, and
    # what it says (unsaved text to be had back) is said last.
    session = editor.session
    if session is not None:
        editor.guard("restoring the session's windows", session.attach, frame)
    ui_attached.run(frame)
    return {
        "frame": frame.id,
        "token": frame.token,
        "protocol": PROTOCOL,
        "capabilities": capabilities,
    }


@method("ui.resync")
def resync(conn: Connection) -> None:
    """Send the full state again on this connection."""
    _frame(conn).full_sync()


@method("ui.detach")
def detach(conn: Connection) -> None:
    """Stop redraw and delete the frame."""
    frame = _frame(conn)
    conn.frame = None
    frame.delete()


@method("view.viewport")
def viewport(
    conn: Connection,
    view: int,
    first: int,
    last: int,
    page_lines: int,
    at_end: bool | None = None,
) -> None:
    """The lines now visible in a view, and whether the last line of the
    text is among them.  A frontend may leave AT_END out."""
    frame = _frame(conn)
    target = frame.views.get(view)
    if target is None:
        return
    before = target.viewport
    target.viewport = (max(1, int(first)), max(1, int(last)), max(1, int(page_lines)))
    target.at_end = None if at_end is None else bool(at_end)
    if frame.diff is not None and (before is None or before[0] != target.viewport[0]):
        frame.diff.scrolled(target)  # the other side of a diff keeps up (WORKSPACE 8)
    frame.schedule_update()


@method("view.grid")
def grid(conn: Connection, view: int, cols: int, rows: int) -> None:
    """The columns and rows of the default face that a view has room for.
    Sent for a view whose `win_info` has `grid`, when it is first drawn and
    when it changes (doc/TERMINAL.md 6)."""
    target = _frame(conn).views.get(view)
    if target is None:
        return
    size = (max(1, min(1000, int(cols))), max(1, min(500, int(rows))))
    if target.grid != size:
        target.grid = size
        from rig.hooks import view_grid_changed

        view_grid_changed.run(target)


@method("preview.viewport")
def preview_viewport(conn: Connection, view: int, first: int, last: int) -> None:
    """The lines of the text that a view's preview now shows (doc/PREVIEW.md)."""
    target = _frame(conn).views.get(view)
    if target is not None and target.preview:
        target.preview_viewport = (max(1, int(first)), max(int(first), int(last)))


@method("view.ack")
def ack(conn: Connection, seq: int) -> None:
    """The batch whose `flush` carried SEQ has been applied."""
    _frame(conn).ack(seq)


def _input(conn: Connection, kind: str, value: Any) -> None:
    frame = _frame(conn)
    conn.editor.last_frame = frame
    conn.editor.timers.activity()
    conn.editor.dispatcher.put(frame, kind, value)


@method("input.key")
def key(conn: Connection, key: str) -> None:
    """One key, in the engine's key notation."""
    if conn.editor.latency is not None and conn.received_at:
        _frame(conn).key_times.append(conn.received_at)
    _input(conn, "key", key)


@method("input.hover")
def hover(conn: Connection, view: int, line: int = 0, offset: int = 0) -> None:
    """The pointer has rested on the text of a view, at LINE and OFFSET; or,
    with LINE 0, it has moved away again.  This is not input: no command
    runs, and nothing that waits for a key is told of it.  Whatever shows
    something for a place under the pointer is told, through the hook
    `mouse_hover` (doc/LSP.md 6)."""
    from rig.hooks import mouse_hover

    frame = _frame(conn)
    found = frame.views.get(int(view))
    if found is None:
        return
    pos: int | None = None
    if 1 <= int(line) <= found.buffer.line_count:
        pos = found.buffer.position(int(line), max(0, int(offset)))
    mouse_hover.run(found, pos)
    conn.editor.update_frames()


@method("input.text")
def text(conn: Connection, text: str) -> None:
    """Committed text from an input method."""
    _input(conn, "text", text)


@method("input.paste")
def paste(conn: Connection, text: str, which: str = "clipboard") -> None:
    """A paste the frontend started itself: a menu item, a middle click."""
    _input(conn, "paste", {"text": text, "which": which})


@method("input.mouse")
def mouse(
    conn: Connection,
    button: int,
    action: str,
    clicks: int,
    mods: str,
    view: int,
    area: str,
    line: int,
    offset: int = 0,
) -> None:
    """A mouse event, already hit-tested by the frontend.  It becomes a key such as
    `<mouse-1>`, `M-<drag-mouse-1>`, `<gutter-mouse-1>` or `<sticky-mouse-1>`
    (ENGINE 4.2)."""
    name = f"mouse-{int(button)}"
    if action == "drag":
        name = "drag-" + name
    elif action == "release":
        name = "up-" + name
    elif clicks >= 3:
        name = "triple-" + name
    elif clicks == 2:
        name = "double-" + name
    if area.startswith("gutter"):
        name = "gutter-" + name
    elif area == "modeline":
        name = "modeline-" + name
    elif area == "sticky":
        # A press on a row that sticky scroll has pinned (FRONTEND 5.7).  Its
        # line is the one that the row shows, not the text underneath.
        name = "sticky-" + name
    elif area == "preview":
        # A press in a buffer drawn as a document (doc/PREVIEW.md).  Its line
        # and offset are those of the text that the place was made from.
        name = "preview-" + name
    prefix = "".join(f"{m}-" for m in "CMSs" if m in mods)
    event = {
        "key": f"{prefix}<{name}>",
        "view": view,
        "area": area,
        "line": line,
        "offset": offset,
        "clicks": clicks,
        "button": button,
        "action": action,
    }
    _input(conn, "mouse", event)


@method("input.drop")
def drop(conn: Connection, paths: list[str], view: int, line: int = 1, offset: int = 0) -> None:
    """Files were dropped on a view."""
    _input(conn, "drop", {"paths": paths, "view": view, "line": line, "offset": offset})


@method("ui.appearance")
def appearance(conn: Connection, which: str) -> None:
    """The system the frontend is on is set to dark or to light (doc/THEMES.md T15).
    Sent after attaching and when it changes; a frontend that cannot tell sends nothing."""
    if which not in ("dark", "light"):
        return
    editor = conn.editor
    if editor.system_appearance != which:
        editor.system_appearance = which
        from rig.hooks import system_appearance_changed

        system_appearance_changed.run(which)
        editor.update_frames()


@method("input.focus")
def focus(conn: Connection, gained: bool) -> None:
    """The frontend's window gained or lost focus."""
    if gained:
        frame = _frame(conn)
        editor = conn.editor
        editor.last_frame = frame
        from rig.hooks import window_changed

        # The view that has the keyboard is this frame's now.
        window_changed.run(frame)
        # The user has been somewhere else, and may have copied something
        # there: look, without anything waiting on the answer (KILLRING 5.2).
        editor.start_task(editor.kill_ring.capture(frame), name="clipboard", frame=frame)
        if frame.draws_workbench:
            # Files may have been made, changed or removed meanwhile too.
            from rig import filetree

            filetree.changed(editor)  # which looks at the files of buffers as well
        elif editor.disk is not None:
            editor.disk.look()  # a file in a buffer may have been written meanwhile
    elif conn.editor.autosave is not None:
        conn.editor.autosave.focus_lost()  # which saves if `auto_save` says so


@method("files.list")
async def files_list(conn: Connection, workspace: int, directory: str = "") -> Any:
    """The entries of a directory of a project, for the file tree (WORKSPACE
    6).  DIRECTORY is relative to the project's root, "" for the root."""
    from rig import filetree

    found = conn.editor.workspaces.get(int(workspace))
    if found is None or found.root is None:
        raise RpcError(f"no such project: {workspace}")
    try:
        return await filetree.list_directory(conn.editor, found, str(directory))
    except (OSError, ValueError) as error:
        raise RpcError(str(error)) from None


@method("settings.set")
def settings_set(conn: Connection, scope: str, name: str, value: Any) -> None:
    """Write a value for a setting into the file of a scope, "user" or
    "project", and have it apply (doc/SETTINGS.md 4).  An error says why not."""
    from rig import settings

    try:
        settings.set_value(_frame(conn), str(scope), str(name), value)
    except settings.SettingsError as error:
        raise RpcError(str(error)) from None


@method("settings.unset")
def settings_unset(conn: Connection, scope: str, name: str) -> None:
    """Take a setting out of the file of a scope, so that it has the value
    it would have without it."""
    from rig import settings

    try:
        settings.unset(_frame(conn), str(scope), str(name))
    except settings.SettingsError as error:
        raise RpcError(str(error)) from None


@method("ui.git_folded")
def git_folded(conn: Connection, workspace: int, sections: list[str]) -> None:
    """The sections now folded in the git panel of a project (WORKSPACE 6).
    Kept for the session; nothing is done with them."""
    from rig import git

    found = conn.editor.workspaces.get(int(workspace))
    if found is None:
        return
    kept = {str(name) for name in list(sections)[:50]} & set(git.SECTIONS)
    if kept != found.git_folded:
        found.git_folded = kept
        conn.editor.update_frames()


@method("ui.pulls_folded")
def pulls_folded(conn: Connection, workspace: int, folded: bool) -> None:
    """Whether a project's pane of pull requests is now folded (WORKSPACE 6).
    Kept for the session.  Unfolded, it is read if it is out of date."""
    from rig import pulls

    found = conn.editor.workspaces.get(int(workspace))
    if found is None or bool(folded) == found.pulls_folded:
        return
    found.pulls_folded = bool(folded)
    conn.editor.update_frames()
    if not found.pulls_folded:
        pulls.schedule(conn.editor)


@method("ui.details_split")
def details_split(conn: Connection, workspace: int, shares: list[float]) -> None:
    """The shares of the details sidebar's height that a project's file tree,
    git panel and pane of pull requests now have (WORKSPACE 6).  Kept for
    the session; nothing is done with them."""
    from rig.workspace import details_split as kept_split

    found = conn.editor.workspaces.get(int(workspace))
    if found is None:
        return
    kept = kept_split(shares)
    if kept != found.details_split:
        found.details_split = kept
        conn.editor.update_frames()


@method("ui.git_unfolded")
def git_unfolded(conn: Connection, workspace: int, files: list[list[str]]) -> None:
    """The files now unfolded to their hunks in the git panel of a project,
    each `[section, path]` with a section of "changes" or "staged"
    (WORKSPACE 6).  The engine answers with the repository again, those
    files' rows with their hunks."""
    from rig import filetree

    found = conn.editor.workspaces.get(int(workspace))
    if found is None:
        return
    kept = {
        (str(file[0]), str(file[1]))
        for file in list(files)[:50]
        if len(file) == 2 and file[0] in ("changes", "staged")
    }
    filetree.unfold(conn.editor, found, kept)


@method("ui.folders")
def folders(conn: Connection, workspace: int, open_folders: list[str]) -> None:
    """The directories now open in the file tree of a project, each from the
    project's root (WORKSPACE 6).  Kept for the session; nothing is done with them."""
    from rig import filetree

    found = conn.editor.workspaces.get(int(workspace))
    if found is None or found.root is None:
        return
    kept: set[str] = set()
    for folder in list(open_folders)[:2000]:
        try:
            filetree.inside(found.root, str(folder))
        except ValueError:
            continue
        kept.add(str(folder))
    if kept != found.folders:
        found.folders = kept
        conn.editor.update_frames()


@method("ui.region")
def region(
    conn: Connection, name: str, shown: bool | None = None, width: float | None = None
) -> None:
    """The user showed, hid or resized a region of the workbench (WORKSPACE 6)."""
    from rig import workbench

    frame = _frame(conn)
    if name in frame.regions:
        workbench.set_region(frame, name, shown, width)


@method("ui.status")
async def status(conn: Connection, side: str, index: int) -> None:
    """The user clicked an item of the status bar (WORKSPACE 6)."""
    from rig import workbench

    await workbench.run_status_item(_frame(conn), str(side), int(index))


@method("ui.outline")
def outline_row(conn: Connection, index: int, name: str | None = None) -> None:
    """The user chose a row of the outline (WORKSPACE 6): the engine goes to
    the symbol at INDEX of the outline that it sent.  NAME is what the row
    reads, by which the symbol is found if the text has changed since."""
    from rig import outline, workbench

    frame = _frame(conn)
    workbench.give_up_questions(frame)
    outline.choose(frame, int(index), None if name is None else str(name))
    frame.schedule_update()


@method("input.interrupt")
def interrupt(conn: Connection) -> None:
    """Out-of-band cancel.  It is acted on from the reader thread (see `attach`);
    by the time it is dispatched here there is nothing left to do."""


@method("ui.panel")
def panel(conn: Connection, panel: int, action: str, arg: Any = None) -> None:
    """The user acted on a panel in the frontend: `activate_tab` or `close_tab`
    (ARG is the tab's view), `new_tab` (for a panel whose `layout` says it
    has one), `hide`, `dock` (ARG is a side), `float`, or `resize` (ARG is
    the fraction of the frame it should take).  The engine stays the
    authority and answers with a new `layout`."""
    frame = _frame(conn)
    target = next((p for p in frame.panels.values() if p.id == panel), None)
    if target is None:
        raise RpcError(f"no such panel: {panel}")
    if action in ("activate_tab", "close_tab"):
        view = frame.views.get(int(arg))
        if view is None or view not in target.tabs:
            raise RpcError(f"panel {target.name} has no tab {arg}")
        if action == "activate_tab":
            target.activate(view)
            frame.focus_view(view)
        else:
            target.close(view)
    elif action == "new_tab":
        if target.new_tab is None:
            raise RpcError(f"panel {target.name} has no way to make a tab")
        # As the command's key would: in its turn, after what was typed before it.
        conn.editor.dispatcher.put(frame, "call", (target.new_tab, []))
    elif action == "hide":
        target.hide()
    elif action == "dock":
        target.dock(str(arg))
    elif action == "float":
        target.float(arg or "center")
    elif action == "resize":
        try:
            target.size = max(0.08, min(0.9, float(arg)))
        except TypeError, ValueError:
            raise RpcError(f"not a size: {arg!r}") from None
        frame.schedule_update()
    else:
        raise RpcError(f"unknown panel action: {action}")
    conn.editor.last_frame = frame


@method("ui.tab")
async def tab(conn: Connection, view: int, action: str, index: Any, to: Any = None) -> None:
    """The user acted on a tab of a window (WORKSPACE 7): `activate` it,
    `close` it, `move` it to the place TO, `pin` or unpin it, or asked for
    its context `menu`.  INDEX is the tab's place in the strip the frontend
    was last sent."""
    frame = _frame(conn)
    window = frame.views.get(view)
    if not isinstance(window, Window) or window not in frame.windows():
        raise RpcError(f"no such window: {view}")
    tabs = window.tabs
    if not isinstance(index, int) or not 0 <= index < len(tabs):
        raise RpcError(f"window {view} has no tab {index}")
    conn.editor.last_frame = frame
    if action == "activate":
        # The keyboard goes to the window: a question left open could not be answered.
        workbench.give_up_questions(frame)
        had = frame.focus is window
        window.show(tabs[index])
        frame.focus_view(window)
        if had:
            from rig.hooks import window_changed

            # The window had the keyboard already, so `focus_view` said
            # nothing, and what the focused view shows is another buffer.
            window_changed.run(frame)
    elif action == "close":
        # Closing a tab closes the buffer, which is asked about if it has
        # changes not saved: the command does that, as it does by its key.
        workbench.give_up_questions(frame)
        await conn.editor.dispatcher.call(frame, "tabs.close", [tabs[index].name, window.id])
    elif action == "move":
        if not isinstance(to, int) or not 0 <= to < len(tabs):
            raise RpcError(f"window {view} has no place {to}")
        window.move_tab(index, to)
    elif action in ("pin", "menu"):
        # Each is a command (INTERFACE P2), run as its key would run it.
        name = "tabs.toggle_pin" if action == "pin" else "tabs.menu"
        await conn.editor.dispatcher.call(frame, name, [tabs[index].name, window.id])
    else:
        raise RpcError(f"unknown tab action: {action}")


@method("view.split_resized")
def split_resized(conn: Connection, split: int, ratios: list[float]) -> None:
    """The user dragged a divider: the children of SPLIT now share its space
    in RATIOS.  The engine answers with a new `layout`."""
    frame = _frame(conn)

    def find(node: Any) -> Any:
        if not isinstance(node, Split):
            return None
        if node.id == split:
            return node
        for child in node.children:
            found = find(child)
            if found is not None:
                return found
        return None

    target = find(frame.root)
    if target is None:
        raise RpcError(f"no such split: {split}")
    try:
        values = [float(r) for r in ratios]
    except TypeError, ValueError:
        raise RpcError("ratios must be numbers") from None
    if len(values) != len(target.children) or any(v <= 0 for v in values):
        raise RpcError(f"split {split} needs {len(target.children)} positive ratios")
    total = sum(values)
    target.ratios = [v / total for v in values]
    frame.schedule_update()


class IdleRequest:
    """An `engine.idle` request that has not been answered.  The loop that
    took it may be frozen by the debugger before it can answer; the loop that
    takes over answers it instead."""

    def __init__(self, conn: Connection, msgid: Any, timeout: float) -> None:
        self.conn = conn
        self.msgid = msgid
        self.timeout = timeout
        self.answered = False


async def _settled(editor: Any, request: IdleRequest) -> bool | None:
    """Wait until the editor is idle.  None means this loop is being parked
    by the debugger and the other one must answer."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + request.timeout
    quiet = 0
    debugger = editor.debugger
    while quiet < 3 and not request.answered:
        await asyncio.sleep(0.001 if quiet == 0 else 0)
        if debugger.resuming and loop is not editor.main_loop:
            return None
        busy = (
            debugger.resuming
            or editor.dispatcher.busy
            or any(f.busy for f in editor.frames.values())
        )
        quiet = 0 if busy else quiet + 1
        if loop.time() > deadline:
            return False
    return True


async def _answer_idle(editor: Any, request: IdleRequest) -> None:
    ok = await _settled(editor, request)
    if ok is not None and not request.answered:
        request.answered = True
        if request in editor.idle_requests:
            editor.idle_requests.remove(request)
        request.conn.answer(request.msgid, ok)


def adopt_idle_requests(editor: Any) -> None:
    """Answer, from the loop that has just taken over, the requests the other loop left."""
    loop = asyncio.get_running_loop()
    for request in list(editor.idle_requests):
        editor.keep_task(loop.create_task(_answer_idle(editor, request)))


@method("engine.idle")
def idle(conn: Connection, timeout: float = 10.0) -> Any:
    """Return once input has been handled and every responsive frame is up to date.

    For tests and scripts.  Returns False if that did not happen within TIMEOUT.
    While the debugger has a command paused, "handled" means paused.
    """
    # Registered at once, not when the coroutine first runs: the loop may be
    # frozen by the debugger before it gets that far.
    request = IdleRequest(conn, conn.current_id, timeout)
    conn.editor.idle_requests.append(request)
    return _idle(conn.editor, request)


async def _idle(editor: Any, request: IdleRequest) -> Any:
    from rig.rpc.api import NO_REPLY

    ok = await _settled(editor, request)
    if ok is None or request.answered:
        return NO_REPLY  # the loop that takes over, or took over, answers
    request.answered = True
    editor.idle_requests.remove(request)
    return ok
