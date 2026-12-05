"""Standard commands: terminals (doc/TERMINAL.md).

A terminal is a buffer in the mode below, shown as a tab of the panel
`terminal` at the bottom of the frame.  A panel is part of a project's
layout, so each project has its own terminals.
"""

from __future__ import annotations

import os
import shlex
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Annotated, Any, cast

from rig import panels
from rig.commands import KeyName, command, lookup
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import post_command, view_grid_changed
from rig.keymap import Keymap
from rig.modes import Mode
from rig.options import Option
from rig.panels import Panel
from rig.terminal import keys as terminal_keys
from rig.terminal.term import Terminal, supported
from rig.text.buffer import Buffer, buffer_killed
from rig.window import Frame, View
from rig.workspace import Workspace, workspaces_changed

PANEL = "terminal"
ROLE = "terminal"
WHEEL_LINES = 3  # what one turn of the wheel is, to a program that is not told of the mouse

Option(
    "terminal_shell",
    str,
    "",
    "The program a new terminal runs.  Empty for your shell, as SHELL names it.",
    group="Terminal",
)
Option(
    "terminal_shell_arguments",
    list,
    ["-l"] if sys.platform == "darwin" else [],
    "The arguments the program of a new terminal is given.",
    group="Terminal",
)
Option(
    "terminal_scrollback",
    int,
    10_000,
    "Lines kept of what has scrolled off the top of a terminal.",
    minimum=0,
    group="Terminal",
)
Option(
    "terminal_close_on_exit",
    bool,
    True,
    "Close a terminal's tab when its program exits without an error.",
    group="Terminal",
)


class TerminalMode(Mode):
    """The mode of a terminal's buffer.  Every key is the program's, but
    for the few bound here and those held with Super."""

    name = "terminal"
    interactive = False
    keymap = Keymap("terminal")
    input_commands = {
        "text": "terminal.send_text",
        "paste": "terminal.paste",
        "drop": "terminal.drop",
    }

    def status(self, buffer: Buffer) -> list[dict[str, Any]]:
        """What whoever started the program says of it: the function that
        is the buffer's `terminal_status` gives the items."""
        told: Any = buffer.locals.get("terminal_status")
        if not callable(told):
            return []
        return list(cast("Callable[[], list[dict[str, Any]]]", told)())


_keys = cast(Keymap, TerminalMode.keymap)
_keys.catch_all = "terminal.send_key"
for _key, _name in {
    # Out of the terminal, and between terminals.
    "C-`": "terminal.toggle", "C-~": "terminal.new",
    "C-<tab>": "other_view", "<f6>": "other_view",
    "s-w": "terminal.close", "s-}": "terminal.next", "s-{": "terminal.previous",
    "s-t": "terminal.new", "s-k": "terminal.clear",
    # The clipboard.  (C-c and C-v are the program's.)
    "s-v": "terminal.paste", "C-V": "terminal.paste", "S-<insert>": "terminal.paste",
    "C-C": "copy_selection",
    # The mouse, for a program that asked to be told of it.
    "<mouse-1>": "terminal.mouse", "<drag-mouse-1>": "terminal.mouse",
    "<up-mouse-1>": "terminal.mouse", "<double-mouse-1>": "terminal.mouse",
    "<triple-mouse-1>": "terminal.mouse",
    "<mouse-3>": "terminal.mouse", "<up-mouse-3>": "terminal.mouse",
    "<mouse-4>": "terminal.wheel", "<mouse-5>": "terminal.wheel",
}.items():  # fmt: skip
    _keys.bind(_key, _name)

# What a click, a drag and the rest do where the program is not told of them.
_MOUSE_ELSEWHERE = {
    "<mouse-1>": "mouse.set_cursor",
    "<drag-mouse-1>": "mouse.drag",
    "<double-mouse-1>": "mouse.select_word",
    "<triple-mouse-1>": "mouse.select_line",
}


_MOUSE_COMMANDS = {"terminal.mouse", *_MOUSE_ELSEWHERE.values()}


# -- finding ---------------------------------------------------------------------


def terminal_of(buffer: Buffer) -> Terminal | None:
    """The terminal that BUFFER shows, if it is one's."""
    found: Any = buffer.locals.get("terminal")
    return found if isinstance(found, Terminal) else None


def _here() -> Terminal:
    found = terminal_of(ed.buffer)
    if found is None:
        raise RigError("This is not a terminal")
    return found


def _frame() -> Frame:
    frame = ed.frame
    if frame is None:
        raise RigError("There is no window to show a terminal in")
    return frame


def _terminal_views(frame: Frame) -> list[View]:
    """The terminals of the project FRAME shows, in the order of their tabs."""
    panel = frame.panels.get(PANEL)
    if panel is not None:
        return [tab for tab in panel.tabs if terminal_of(tab.buffer) is not None]
    # A frontend that draws no panels shows a terminal in its one window.
    return [v for v in frame.views.values() if terminal_of(v.buffer) is not None]


def _title(buffer: Buffer) -> str:
    """What the tab of a terminal says: what the program calls itself, or
    the program's name."""
    terminal = terminal_of(buffer)
    if terminal is None:
        return buffer.name
    title = terminal.title.strip()
    if title:
        return title if len(title) <= 32 else "…" + title[-31:]
    return str(buffer.locals.get("terminal_label", buffer.name))


# -- making and closing --------------------------------------------------------------


def _directory(frame: Frame) -> Path:
    """Where a new terminal starts: the project's directory."""
    root = frame.workspace.root
    if root is not None and root.is_dir():
        return root
    return Path.home()


def _size(frame: Frame) -> tuple[int, int]:
    """The size a new terminal starts with: that of one already on show,
    because it is drawn in the same place."""
    for view in _terminal_views(frame):
        if view.grid is not None:
            return view.grid
    return 80, 24


def open_terminal(
    frame: Frame,
    argv: list[str] | None = None,
    *,
    cwd: Path | None = None,
    focus: bool = True,
    env: Mapping[str, str] | None = None,
    environment: Mapping[str, str] | None = None,
    on_exit: Callable[[int], Any] | None = None,
) -> Terminal:
    """Start a program on a terminal of its own, in a new tab of FRAME's
    terminal panel.  Without ARGV it is the user's shell.  ENV is variables
    for the program, over the editor's and the terminal's own.  ENVIRONMENT
    is a whole environment, which the program is given in place of the
    editor's.  ON_EXIT is called with the exit status when the program has
    gone, however it went: the status of a program that a signal stopped is
    the signal's number, negative, and that of one that could not be run is
    not 0."""
    if not supported():
        raise RigError("Terminals need a pseudo-terminal, which this system does not have")
    options = ed.options
    if argv is None:
        shell = str(options.terminal_shell) or os.environ.get("SHELL") or "/bin/sh"
        argv = [shell, *(str(arg) for arg in options.terminal_shell_arguments)]
    workspace = frame.workspace
    label = Path(argv[0]).name
    taken = {
        str(b.locals.get("terminal_label"))
        for b in ed.buffers
        if b.locals.get("terminal_workspace") is workspace
    }
    number = 1
    while (label if number == 1 else f"{label} {number}") in taken:
        number += 1
    label = label if number == 1 else f"{label} {number}"
    buffer = ed.buffers.new(f"*terminal: {label}*")
    buffer.set_mode(TerminalMode)
    buffer.option_values.update({"wrap": False, "gutter_columns": [], "line_numbers": "off"})
    buffer.read_only = True
    # It is listed nowhere but in the panel: it is no file of the project's.
    buffer.locals.update(
        {"unlisted": True, "terminal_label": label, "terminal_workspace": workspace}
    )
    buffer.locals["tab_title"] = _title
    buffer.locals["tab_closed"] = _tab_closed
    cols, rows = _size(frame)
    where = cwd if cwd is not None else _directory(frame)
    terminal = Terminal(
        ed,
        buffer,
        argv,
        cwd=str(where),
        env={
            "TERM": "xterm-256color",
            "COLORTERM": "truecolor",
            "TERM_PROGRAM": "rig",
            **(env or {}),
        },
        environment=environment,
        cols=cols,
        rows=rows,
        on_exit=_exited,
    )
    if on_exit is not None:
        buffer.locals["terminal_exited"] = on_exit
    buffer.saved_tick = buffer.tick
    view = panels.place(frame, buffer, ROLE, focus=focus)
    panel = frame.panels.get(PANEL)
    if panel is not None:
        panel.new_tab = "terminal.new"
        panel.activate(view)
    terminal.snap.add(view.id)
    terminal.start()
    terminal.flush()
    return terminal


def _close(buffer: Buffer) -> None:
    """Close a terminal: its program is stopped, and its buffer and its tabs go."""
    if buffer in list(ed.buffers):
        ed.buffers.kill(buffer)


def _tab_closed(view: View) -> None:
    """A tab of a terminal was closed (`Panel.close`).  A terminal with no
    tab left could not be reached again, so it is closed too."""
    buffer = view.buffer
    terminal = terminal_of(buffer)
    if terminal is None or any(other is not view for other in terminal.views()):
        return
    if buffer in list(ed.buffers):
        ed.buffers.kill(buffer)


def _exited(terminal: Terminal) -> None:
    """The program of a terminal has exited."""
    buffer = terminal.buffer
    status = terminal.returncode
    # Whoever started the program is told, also when the tab was closed first.
    told: Any = buffer.locals.pop("terminal_exited", None)
    if callable(told):
        ed.guard(f"when {terminal.argv[0]} exited", told, -1 if status is None else status)
    if terminal_of(buffer) is not terminal:
        return  # closed already
    if status == 0 and terminal.error is None and ed.options.terminal_close_on_exit:
        _close(buffer)
        return
    if terminal.error is None:
        how = f"signal {-status}" if status is not None and status < 0 else f"status {status}"
        terminal.screen.feed(f"\r\n[The program exited with {how}.  Any key closes this.]")
    else:
        terminal.screen.feed("\r\n[Any key closes this.]")
    terminal.flush()


def _killed(buffer: Buffer) -> None:
    """The buffer of a terminal is being killed, by whatever means: its
    program is stopped, and the tabs that showed it are closed."""
    terminal = terminal_of(buffer)
    if terminal is None:
        return
    del buffer.locals["terminal"]
    terminal.kill()
    for frame in list(ed.frames.values()):
        for view in list(frame.views.values()):
            panel: Any = getattr(view, "panel", None)
            if view.buffer is buffer and isinstance(panel, Panel):
                panel.close(view)


def _workspaces_changed() -> None:
    """A project that is no longer there has no terminals."""
    present = list(ed.workspaces)
    for buffer in list(ed.buffers):
        owner: Any = buffer.locals.get("terminal_workspace")
        if isinstance(owner, Workspace) and owner not in present:
            ed.buffers.kill(buffer)


def _grid_changed(view: View) -> None:
    terminal = terminal_of(view.buffer)
    if terminal is not None and view.grid is not None:
        terminal.resize(*view.grid)


def _after_command(done: Any) -> None:
    """A click puts the cursor where it was pressed, as in any text.  In a
    terminal the cursor is the program's, but for a selection being made:
    so while the mouse is held down the cursor is left where the mouse put
    it, and it goes back when the mouse is let go with nothing selected."""
    frame = ed.frame
    if frame is None:
        return
    view = frame.focus
    terminal = terminal_of(view.buffer)
    if terminal is None:
        return
    event: Any = frame.last_event
    name = str(getattr(done, "name", ""))
    if name in _MOUSE_COMMANDS and isinstance(event, dict):
        action = cast(dict[str, Any], event).get("action")
        if action in ("press", "drag"):
            terminal.held.add(view.id)
            return
    terminal.held.discard(view.id)
    terminal.place_cursors()


buffer_killed.add(_killed)
post_command.add(_after_command)
workspaces_changed.add(_workspaces_changed)
view_grid_changed.add(_grid_changed)


# -- commands ------------------------------------------------------------------------


@command(name="terminal.new")
def terminal_new() -> None:
    """Open another terminal in the project's directory, in a tab of the terminal panel."""
    open_terminal(_frame())


@command(name="terminal.toggle")
def terminal_toggle() -> None:
    """Show the terminal panel and type in it, opening a terminal if the
    project has none; from inside it, hide it."""
    frame = _frame()
    views = _terminal_views(frame)
    if not views:
        open_terminal(frame)
        return
    panel = frame.panels.get(PANEL)
    if panel is None:
        frame.focus_view(views[0])
        return
    if panel.visible and frame.focus in panel.tabs:
        panel.hide()
        return
    panel.reveal()
    target = panel.active if panel.active is not None else views[0]
    frame.focus_view(target)
    terminal = terminal_of(target.buffer)
    if terminal is not None:
        terminal.snap.add(target.id)


@command(name="terminal.close")
def terminal_close() -> None:
    """Close this terminal.  Its program is stopped."""
    _close(_here().buffer)


def _cycle(step: int) -> None:
    frame = _frame()
    views = _terminal_views(frame)
    if len(views) < 2:
        raise RigError("There is no other terminal")
    here = views.index(frame.focus) if frame.focus in views else 0
    target = views[(here + step) % len(views)]
    panel: Any = getattr(target, "panel", None)
    if isinstance(panel, Panel):
        panel.activate(target)
    frame.focus_view(target)


@command(name="terminal.next")
def terminal_next() -> None:
    """Go to the project's next terminal."""
    _cycle(1)


@command(name="terminal.previous")
def terminal_previous() -> None:
    """Go to the project's previous terminal."""
    _cycle(-1)


def _send(terminal: Terminal, text: str) -> None:
    """Send TEXT to the program, and have the view show the screen again."""
    view = ed.view
    terminal.snap.add(view.id)
    terminal.held.discard(view.id)
    if not all(s.empty for s in view.selections):
        view.selections.collapse()
    if not terminal.running:
        _close(terminal.buffer)
        return
    terminal.write(text)
    terminal.flush()  # the cursor is put back where the program has it


@command(name="terminal.send_key")
def terminal_send_key(key: Annotated[str, KeyName] = "") -> None:
    """Send the key that was pressed to the program in this terminal."""
    terminal = _here()
    sent = terminal_keys.encode_key(key, app_cursor=terminal.screen.app_cursor)
    if sent is None:
        ed.message(f"{key} is not a key a terminal can be sent")
        return
    _send(terminal, sent)


@command(name="terminal.send_text")
def terminal_send_text(text: str) -> None:
    """Send TEXT to the program in this terminal, as if it were typed."""
    _send(_here(), text)


@command(name="terminal.paste")
async def terminal_paste(text: str = "") -> None:
    """Paste into this terminal: the text given, or else the newest of the
    kill ring and the clipboard."""
    terminal = _here()
    if not text:
        entry = await ed.kill_ring.current(ed.frame)
        if entry is None:
            ed.message("The kill ring is empty")
            return
        text = entry.text
    _send(terminal, terminal_keys.encode_paste(text, bracketed=terminal.screen.bracketed_paste))


@command(name="terminal.drop")
def terminal_drop() -> None:
    """Type the names of the files that were dropped on a terminal, which
    need not be the view with the keyboard."""
    event = _event()
    frame = _frame()
    view = frame.views.get(int(event.get("view", 0)))
    terminal = terminal_of(view.buffer) if view is not None else None
    if terminal is None or view is None:
        raise RigError("This is not a terminal")
    paths: list[Any] = event.get("paths", [])
    if paths and terminal.running:
        terminal.snap.add(view.id)
        terminal.write(" ".join(shlex.quote(str(path)) for path in paths) + " ")


@command(name="terminal.clear")
def terminal_clear() -> None:
    """Forget what has scrolled off the top of this terminal."""
    terminal = _here()
    terminal.screen.clear_history = True
    terminal.flush()


def _event() -> dict[str, Any]:
    event: Any = ed.frame.last_event if ed.frame is not None else None
    return cast(dict[str, Any], event) if isinstance(event, dict) else {}


@command(name="terminal.mouse")
async def terminal_mouse(key: Annotated[str, KeyName] = "") -> None:
    """A press, a drag or a release of the mouse in a terminal.  It goes to
    the program if the program asked for the mouse; otherwise it does what
    it does in any text.  With Shift held it is never the program's."""
    event = _event()
    frame = _frame()
    view = frame.views.get(int(event.get("view", 0)))
    terminal = terminal_of(view.buffer) if view is not None else None
    wanted = terminal.screen.mouse if terminal is not None else None
    held, _, plain = key.rpartition("<")
    if "S-" in held:
        wanted = None
    key = "<" + plain
    action = str(event.get("action", "press"))
    if terminal is not None and view is not None and wanted is not None:
        if frame.focus is not view:
            frame.focus_view(view)
        if action == "drag" and wanted == "press":
            return
        cell = terminal.cell_at(int(event.get("line", 0)), int(event.get("offset", 0)))
        if cell is None:
            return
        mods = held.replace("-", "")
        sent = terminal_keys.encode_mouse(
            int(event.get("button", 1)), action, cell[0], cell[1], mods,
            sgr=terminal.screen.sgr_mouse,
        )  # fmt: skip
        if sent is not None:
            terminal.write(sent)
        return
    elsewhere = lookup(_MOUSE_ELSEWHERE.get(key, ""))
    if elsewhere is not None:
        result = elsewhere.fn()
        if hasattr(result, "__await__"):
            await result


@command(name="terminal.wheel")
def terminal_wheel(key: Annotated[str, KeyName] = "") -> None:
    """The wheel was turned over a terminal whose program has the whole
    screen.  A program that asked for the mouse is told; another is sent
    the arrow keys, as a pager wants."""
    event = _event()
    frame = _frame()
    view = frame.views.get(int(event.get("view", 0)))
    terminal = terminal_of(view.buffer) if view is not None else None
    if terminal is None:
        return
    screen = terminal.screen
    button = int(event.get("button", 4))
    if screen.mouse is not None:
        cell = terminal.cell_at(int(event.get("line", 0)), int(event.get("offset", 0))) or (0, 0)
        sent = terminal_keys.encode_mouse(
            button, "press", cell[0], cell[1], "", sgr=screen.sgr_mouse
        )
        if sent is not None:
            terminal.write(sent)
    elif screen.alternate:
        arrow = terminal_keys.encode_key(
            "<up>" if button == 4 else "<down>", app_cursor=screen.app_cursor
        )
        terminal.write((arrow or "") * WHEEL_LINES)
