"""The debugger's interface (ENGINE 10.4, 10.5): where it shows the pause, and its commands.

The commands act on the editor's own debugger while it is paused or
inspecting, and otherwise on the session that debugs a program of the
user's (doc/DEBUG.md 4.1).  What a session shows is in `rig/std/debugging.py`.
"""

from __future__ import annotations

import reprlib
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any

from rig import dap
from rig.commands import RawPrefix, command
from rig.debug import breakpoints
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap, global_map
from rig.live import run as live
from rig.live import source
from rig.modes import Mode
from rig.options import Option, options

if TYPE_CHECKING:
    from rig.dap import Session
    from rig.debug.pause import Debugger
    from rig.text.buffer import Buffer

LINE_LAYER = "debug-line"
_repr = reprlib.Repr(maxstring=80, maxother=80, maxlist=8, maxdict=8, maxtuple=8)

Option(
    "debug_on_raise",
    str,
    "",
    "Pause where an exception of this type is raised, caught or not.  Several "
    "names may be given, separated by spaces.  Empty for never.",
    group="Debugging",
)


class DebugMode(Mode):
    """A minor mode on the buffers that show paused code.  Its keys step and continue."""

    name = "debug"
    minor = True
    interactive = False
    keymap = Keymap("debug")


class DebugBufferMode(live.SpecialMode):
    name = "debug-stack"
    keymap = Keymap("debug-stack")


assert DebugMode.keymap is not None and DebugBufferMode.keymap is not None
for _key, _name in [
    ("<f5>", "debug.continue"),
    ("<f10>", "debug.next"),
    ("<f11>", "debug.step"),
    ("S-<f11>", "debug.out"),
    ("C-c u", "debug.up"),
    ("C-c d", "debug.down"),
    ("C-c s", "debug.show"),
    ("C-c a", "debug.abort"),
]:
    DebugMode.keymap.bind(_key, _name)
    DebugBufferMode.keymap.bind(_key, _name)
global_map.bind("<f9>", "debug.toggle_breakpoint")
# A press in the gutter is `mouse.gutter`'s, which runs this for every column
# but the folds' (rig/std/mouse.py).


def _debugger() -> Debugger:
    return ed.debugger


def _session() -> Session | None:
    """The session that a command acts on: there is one, and the editor's
    own debugger, which comes first, has nothing paused."""
    return None if ed.debugger.status else dap.session()


def _on_raise_changed(value: Any, buffer: Any = None) -> None:
    debugger = _debugger()
    debugger.on_raise = tuple(str(value).split())
    debugger.apply()


options["debug_on_raise"].on_change.add(_on_raise_changed)


# -- showing where we are ---------------------------------------------------------


def _buffer_for(filename: str) -> Buffer | None:
    name = source.buffer_name(filename)
    if name is not None:
        return ed.buffers.get(name)
    return ed.buffers.visit(filename) if Path(filename).exists() else None


def _clear_marks(debugger: Debugger | None = None) -> None:
    for buffer in ed.buffers:
        if buffer.locals.pop("_debug_shown", None):
            buffer.layer(LINE_LAYER).clear()
            buffer.minor_modes[:] = [m for m in buffer.minor_modes if not isinstance(m, DebugMode)]


def mark_line(buffer: Buffer, line: int) -> int:
    """Mark LINE of BUFFER as the line that what is paused is at, and
    return where the line starts.  `_clear_marks` takes the mark away."""
    line = max(1, min(buffer.line_count, line))
    start = buffer.line_start(line)
    buffer.layer(LINE_LAYER).add(
        start,
        buffer.line_end(line),
        priority=50,
        face="debug-line",
        gutter={"column": "signs", "text": "▶", "face": "warning", "priority": 60},
    )
    buffer.locals["_debug_shown"] = True
    buffer.minor_modes.append(DebugMode())
    return start


def show_frame(debugger: Debugger) -> None:
    """Show the selected stack frame's line, marked, in the window."""
    _clear_marks(debugger)
    write_stack(debugger)
    if not debugger.stack:
        return
    frame, line = debugger.stack[debugger.selected]
    code = frame.f_code
    where = f"{Path(code.co_filename).name}, line {line}, in {code.co_name}"
    buffer = _buffer_for(code.co_filename)
    state = "Paused" if debugger.paused else "Inspecting"
    if buffer is None:
        ed.message(f"{state} ({debugger.reason}) at {where}; its source is not available")
        return
    start = mark_line(buffer, line)
    view = ed.show(buffer, focus=True)
    view.selections.set([(start, start)])
    view.reveal(start, "center")
    ed.message(f"{state} ({debugger.reason}) at {where}")


def write_stack(debugger: Debugger) -> None:
    """Fill the `*debug*` buffer: the stack, and the selected frame's variables."""
    if not debugger.status:
        session = dap.session(debugger.editor)
        if session is not None:
            from rig.std import debugging

            debugging.write(session)  # a program of the user's is what there is to show
            return
    buffer = live.special_buffer("*debug*", DebugBufferMode)
    state = "Paused" if debugger.paused else "Inspecting" if debugger.inspecting else "Not paused"
    buffer.insert(0, f"{state}: {debugger.reason}\n\nStack, innermost first:\n")
    links = buffer.layer("links")
    for index, (frame, line) in enumerate(debugger.stack):
        code = frame.f_code
        start = len(buffer)
        mark = ">" if index == debugger.selected else " "
        buffer.insert(start, f"{mark} {code.co_name}  {Path(code.co_filename).name}:{line}\n")
        links.add(start + 2, len(buffer) - 1, run=lambda index=index: select(index))
    frame = debugger.frame
    if frame is not None:
        buffer.insert(len(buffer), f"\nVariables of {frame.f_code.co_name}:\n")
        for name, value in frame.f_locals.items():
            try:
                shown = _repr.repr(value)
            except Exception as exc:
                shown = f"<repr failed: {type(exc).__name__}>"
            buffer.insert(len(buffer), f"  {name} = {shown}\n")
    live.finish_special(buffer)


def entered(debugger: Debugger) -> None:
    """Called on the debug loop when a pause begins."""
    frame = debugger.ui_frame
    if frame is not None and frame.id in ed.frames:
        # The paused command expects its window to show the buffer it was
        # working on; that is put back when it resumes.
        frame.locals_before_pause = (frame.window, frame.window.buffer, frame.focus)
    show_frame(debugger)
    stack = ed.buffers.get("*debug*")
    if stack is not None and frame is not None and frame.id in ed.frames and frame.draws_panels:
        ed.show(stack, "debug")  # the stack and variables, beside the source


def left(debugger: Debugger) -> None:
    """Called on the debug loop when a pause ends."""
    _clear_marks(debugger)
    frame = debugger.ui_frame
    before = getattr(frame, "locals_before_pause", None)
    if frame is not None and before is not None and frame.id in ed.frames:
        window, buffer, focus = before
        if window.id in frame.views and ed.buffers.get(buffer.name) is buffer:
            window.show(buffer)
        if focus.id in frame.views:
            frame.focus_view(focus)
        frame.locals_before_pause = None
    session = dap.session()
    if session is not None:
        # The program of the user's that is being debugged is what is left to
        # show.  Its line is marked again, in no window: the command that
        # resumes has its own back.
        from rig.std import debugging

        debugging.mark(session)
        debugging.write(session)
    for prompt_frame in list(ed.frames.values()):
        prompt_frame.schedule_update()


def select(index: int) -> None:
    debugger = _debugger()
    if not debugger.stack:
        raise RigError("Nothing is paused")
    debugger.selected = max(0, min(len(debugger.stack) - 1, index))
    show_frame(debugger)


# -- commands -------------------------------------------------------------------------


async def _resume(action: str) -> None:
    debugger = _debugger()
    if debugger.paused:
        debugger.resume(action)
    elif debugger.inspecting:
        if action != "continue":
            raise RigError("This code has finished running; it can be looked at, not stepped")
        debugger.stop_inspecting()
        _clear_marks(debugger)
        write_stack(debugger)
        session = dap.session()
        if session is not None:
            from rig.std import debugging

            debugging.mark(session)
        ed.message("Stopped inspecting")
    else:
        session = dap.session()
        if session is None:
            raise RigError("Nothing is paused")
        if action == "abort":
            raise RigError(
                "debug.abort unwinds a command of the editor's own; debug.stop ends a program"
            )
        await session.resume(action)


@command(name="debug.continue")
async def continue_() -> None:
    """Let what is paused run on, to the next breakpoint if it meets one:
    the editor's own command, or the program that is being debugged."""
    await _resume("continue")


@command(name="debug.step")
async def step() -> None:
    """Run to the next line, going into any function that is called."""
    await _resume("step")


@command(name="debug.next")
async def next_() -> None:
    """Run to the next line of this function, stepping over calls."""
    await _resume("next")


@command(name="debug.out")
async def out() -> None:
    """Run until this function returns to its caller."""
    await _resume("out")


@command(name="debug.abort")
async def abort() -> None:
    """Abandon the paused command: an exception unwinds it from where it stopped."""
    await _resume("abort")


async def _move(delta: int) -> None:
    session = _session()
    if session is not None:
        await session.select_frame(session.selected + delta)
    else:
        select(_debugger().selected + delta)


@command(name="debug.up")
async def up() -> None:
    """Select the caller of the selected stack frame."""
    await _move(1)


@command(name="debug.down")
async def down() -> None:
    """Select the frame that the selected one called."""
    await _move(-1)


@command(name="debug.show")
def show() -> None:
    """Show the stack and the selected frame's variables."""
    debugger = _debugger()
    write_stack(debugger)
    buffer = ed.buffers.get("*debug*")
    assert buffer is not None
    view = ed.show(buffer, "debug", focus=True)
    view.selections.set([(0, 0)])


@command(name="debug.toggle_breakpoint")
async def toggle_breakpoint(prefix: Annotated[Any, RawPrefix] = None) -> None:
    """Set or remove a breakpoint on the cursor's line.  With a prefix
    argument, ask for a condition: the breakpoint stops only when it is true."""
    buffer = ed.buffer
    line = buffer.line_of(ed.view.cursor.pos)
    condition: str | None = None
    if prefix is not None:
        condition = await ed.minibuffer.read("Stop when: ", history="conditions") or None
    _toggle(buffer, line, condition)


@command(name="debug.toggle_breakpoint_at_mouse")
def toggle_breakpoint_at_mouse() -> None:
    """Set or remove a breakpoint on the line whose gutter was clicked."""
    frame = ed.frame
    event: Any = frame.last_event if frame is not None else None
    if not isinstance(event, dict) or frame is None:
        return
    view = frame.views.get(event.get("view", -1))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    if view is not None:
        _toggle(view.buffer, int(event.get("line", 1)), None)  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]


def _toggle(buffer: Buffer, line: int, condition: str | None) -> None:
    debugger = _debugger()
    if not debugger.available and breakpoints.own_code(debugger, buffer):
        raise RigError("Breakpoints are unavailable: another debugger is attached")
    if breakpoints.toggle(debugger, buffer, line, condition):
        ed.message(breakpoints.describe(debugger, buffer, line))
    else:
        ed.message(f"Breakpoint removed from line {line}")


@command(name="debug.breakpoint_hits")
async def breakpoint_hits(hits: str = "") -> None:
    """Ask for a hit count for the breakpoint on the cursor's line, in a
    file of a program of the user's.  The program stops there only when the
    count is met.  A debug adapter reads the count, so its form is the
    adapter's: `3`, or for some `>= 3` or `% 2`.  Nothing typed removes it."""
    buffer = ed.buffer
    debugger = _debugger()
    if breakpoints.own_code(debugger, buffer) and not ed.options.debug_own_code:
        raise RigError("A hit count is for a program that a debug adapter runs")
    line = buffer.line_of(ed.view.cursor.pos)
    if not hits:
        hits = await ed.minibuffer.read("Stop at hit: ", history="hit counts")
    hits = hits.strip()
    breakpoints.set_hits(debugger, buffer, line, hits or None)
    ed.message(
        f"Breakpoint at line {line} stops at hit {hits}"
        if hits
        else f"Breakpoint at line {line} stops every time"
    )


@command(name="debug.inspect")
def inspect_error() -> None:
    """Look around the frames of the last error: the stack and variables as
    they were when it was raised.  Evaluation works in them; stepping does not."""
    debugger = _debugger()
    if debugger.paused:
        raise RigError("A command is paused; continue or abort it first")
    exc = ed.last_error
    if exc is None or not debugger.inspect(exc):
        raise RigError("There is no error to inspect")
    show_frame(debugger)
