"""Standard commands: debugging a program of the user's (doc/DEBUG.md).

A session is one debug adapter and the one program that it debugs.  Here is
what a session shows, and the commands that only a session has.  The
commands that it shares with the editor's own debugger (`debug.continue`,
`debug.step` and the rest) are in `rig/debug/ui.py`.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import shutil
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from typing import Any, cast

from rig import dap, modes, paths, project, results, trust
from rig.commands import command
from rig.completion import Candidate, FunctionCompleter, rank
from rig.dap import launch as launches
from rig.dap.adapters import Adapter
from rig.dap.client import LOG_BUFFER
from rig.dap.launch import THIS_FILE, Launch, LaunchError
from rig.dap.lines import Line, render
from rig.dap.session import Hooks, Session, SourceBreakpoint
from rig.debug import breakpoints, ui
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import keep
from rig.live import run as live
from rig.output import Writer, forget_colours
from rig.std import build, files
from rig.text.buffer import Buffer, after_save, buffer_killed
from rig.workspace import Workspace

OUTPUT = "*debug output*"
STACK = "*debug*"
TRUSTED = "trusted-launches.json"  # in the data directory (rig/trust.py)
RULE = "-" * 40  # above and below a configuration that is asked about
LAST_LOG = "debug last log"  # in `ed.kept`: the log of the session that ended last


class DebugOutputMode(live.SpecialMode):
    """The mode of the buffer that the output of a debugged program goes to."""

    name = "debug-output"
    interactive = False
    keymap = Keymap("debug-output")


assert DebugOutputMode.keymap is not None and ui.DebugBufferMode.keymap is not None
for _key, _name in [
    ("i", "debug.input"),
    ("C-c C-d", "debug.close_input"),
    ("C-c C-k", "debug.stop"),
    ("g", "debug.restart"),
]:
    DebugOutputMode.keymap.bind(_key, _name)
ui.DebugBufferMode.keymap.bind("s", "debug.set_variable")


@dataclass
class Started:
    """What a session was started with, for `debug.restart`."""

    workspace: Workspace
    root: Path
    launch: Launch  # as it was written, before its paths were made whole


def _last() -> dict[int, Started]:
    """What was last debugged in each project, by the project's id."""
    return keep("debug last", dict[int, Started])


def _writers() -> dict[int, Writer]:
    """The writer of the output buffer of each session, by the session's id."""
    return keep("debug writers", dict[int, Writer])


def _said() -> set[tuple[str, int, str]]:
    """The breakpoints that were said not to be placed, so that each is said once."""
    return keep("debug unplaced said", set[tuple[str, int, str]])


def _alive(buffer: Buffer) -> bool:
    return ed.buffers.get(buffer.name) is buffer


def _own_has_the_display() -> bool:
    """Whether the editor's own debugger is showing what it has paused,
    which comes before what a session has to show (doc/DEBUG.md 4.1)."""
    return bool(ed.debugger.status)


def _buffer_of(path: str) -> Buffer | None:
    for buffer in ed.buffers:
        if buffer.file is not None and str(buffer.file) == path:
            return buffer
    return None


# -- what a session shows (doc/DEBUG.md 9) -----------------------------------------------


def _follow(session: Session, line: Line) -> Any:
    """What following LINE of `*debug*` does.  It asks the adapter, so it is awaited."""
    if dap.session() is not session:
        raise RigError(f"{session.name} is no longer being debugged")
    if line.kind == "thread":
        return session.select_thread(int(line.key))
    if line.kind == "frame":
        return session.select_frame(int(line.key))
    return session.toggle(tuple(line.key))


def _folds(line: Line) -> bool:
    return line.kind == "scope" or (line.variable is not None and line.variable.reference != 0)


def write(session: Session) -> None:
    """Fill `*debug*` with what SESSION has to show.  The cursor of a view
    that shows the buffer stays on its line."""
    existing = ed.buffers.get(STACK)
    held: list[tuple[Any, int, int]] = []
    if existing is not None:
        for frame in ed.frames.values():
            for view in frame.views.values():
                if view.buffer is existing:
                    line, column = existing.line_offset(view.cursor.pos)
                    held.append((view, line, column))
    buffer = live.special_buffer(STACK, ui.DebugBufferMode)
    lines = render(session.shown())
    buffer.insert(0, "".join(f"{line.text}\n" for line in lines))
    links = buffer.layer("links")
    offset = 0
    for line in lines:
        if line.kind:
            indent = len(line.text) - len(line.text.lstrip(" "))
            first = offset + (indent if line.kind in ("scope", "variable") else 2)
            props: dict[str, Any] = {"debug_line": line}
            if line.kind in ("thread", "frame") or _folds(line):
                props["run"] = partial(_follow, session, line)
            links.add(first, offset + len(line.text), **props)
        offset += len(line.text) + 1
    live.finish_special(buffer)
    for view, line, column in held:
        line = max(1, min(buffer.line_count, line))
        pos = min(buffer.line_start(line) + column, buffer.line_end(line))
        view.selections.set([(pos, pos)])


def mark(session: Session) -> tuple[Buffer, int] | None:
    """Mark the line of SESSION's chosen frame in its source buffer, in no
    window.  Returns the buffer and where the line starts, if it has a file."""
    ui._clear_marks()  # pyright: ignore[reportPrivateUsage]
    frame = session.frame
    if frame is None or not frame.path or not Path(frame.path).is_file():
        return None
    buffer = ed.buffers.visit(frame.path)
    return buffer, ui.mark_line(buffer, frame.line)


def _line_at_cursor() -> Line | None:
    """The line of `*debug*` that the cursor is on, as it was rendered."""
    view = ed.view
    buffer = view.buffer
    if buffer.name != STACK:
        return None
    line = buffer.line_of(view.cursor.pos)
    start, end = buffer.line_start(line), buffer.line_end(line)
    for span in buffer.layer("links").overlapping(start, max(end, start + 1)):
        found: Any = span.get("debug_line")
        if isinstance(found, Line):
            return found
    return None


class Interface(Hooks):
    """What a session tells the interface (rig/dap/session.py)."""

    def __init__(self, started: Started) -> None:
        # What the session was started with.  `debug.restart` runs this
        # again, and not what another project last ran under the same name.
        self.started = started

    def changed(self, session: Session) -> None:
        if _own_has_the_display():
            return
        if session.paused:
            mark(session)
        else:
            ui._clear_marks()  # pyright: ignore[reportPrivateUsage]
        if ed.buffers.get(STACK) is not None:
            write(session)
        ed.update_frames()

    def stopped(self, session: Session) -> None:
        if _own_has_the_display():
            return  # it is shown when the editor's own code is no longer paused
        found = mark(session)
        write(session)
        frame = session.frame
        where = "nowhere that it names"
        if frame is not None:
            where = f"{frame.source_name or '?'}, line {frame.line}, in {frame.name}"
        said = f"{session.name} is paused ({session.reason}) at {where}"
        window = ed.frame
        if found is None:
            ed.message(f"{said}; its source is not available" if frame is not None else said)
        elif window is not None:
            buffer, start = found
            # The editor has not stopped (doc/DEBUG.md 4.3): the user may be
            # answering a prompt, and the focus is not taken from one.
            view = ed.show(buffer, focus=not window.prompts)
            view.selections.set([(start, start)])
            view.reveal(start, "center")
            ed.message(said)
        stack = ed.buffers.get(STACK)
        if stack is not None and window is not None and window.draws_panels:
            ed.show(stack, "debug")  # the stack and variables, beside the source
        ed.update_frames()

    def output(self, session: Session, category: str, text: str) -> None:
        writer = _writers().get(id(session))
        if writer is not None and _alive(writer.buffer):
            writer.write(text)
            ed.update_frames()

    def ended(self, session: Session) -> None:
        if ed.kept.get(dap.KEY) is session:
            del ed.kept[dap.KEY]
        # Why it ended is in its log, which `debug.log` shows afterwards too.
        ed.kept[LAST_LOG] = [f"[{session.client.name}] {line}\n" for line in session.client.log]
        writer = _writers().pop(id(session), None)
        if session.failure:
            how = f"failed: {session.failure}"
        elif session.exit_code is not None:
            how = f"ended: the program exited with status {session.exit_code}"
        else:
            how = "ended"
        if writer is not None and _alive(writer.buffer):
            writer.close()
            writer.note(f"\n{session.name} {how}.\n")
        for buffer in ed.buffers:
            for line in breakpoints.limits_in(buffer):
                breakpoints.mark_placed(buffer, line, True)
        _said().clear()
        if not _own_has_the_display():
            ui._clear_marks()  # pyright: ignore[reportPrivateUsage]
            if ed.buffers.get(STACK) is not None:
                write(session)
        failed = bool(session.failure) or session.exit_code not in (None, 0)
        ed.message(f"{session.name} {how}", kind="warning" if failed else "info")

    def breakpoints(self, session: Session) -> dict[str, list[SourceBreakpoint]]:
        found = breakpoints.for_adapter(ed.debugger, bool(ed.options.debug_own_code))
        return {
            path: [
                SourceBreakpoint(line, condition, hits)
                for line, (condition, hits) in sorted(lines.items())
            ]
            for path, lines in found.items()
        }

    def placed(self, session: Session, path: str) -> None:
        buffer = _buffer_of(path)
        if buffer is None:
            return
        said = _said()
        for line, placed in session.placed.get(path, {}).items():
            breakpoints.mark_placed(buffer, line, placed.verified)
            key = (path, line, placed.message)
            if not placed.verified and key not in said:
                said.add(key)
                why = f": {placed.message}" if placed.message else ""
                ed.message(
                    f"{session.adapter.name} could not place the breakpoint at "
                    f"line {line} of {buffer.name}{why}",
                    kind="warning",
                )
        ed.update_frames()

    def terminal(
        self, session: Session, argv: list[str], cwd: str, env: Mapping[str, str]
    ) -> Callable[[], None]:
        from rig.std import terminal

        frame = ed.frame
        if frame is None or not terminal.supported():
            raise RigError("There is no terminal here to run the program in")
        # The terminal has a process group of its own, so what ends the
        # adapter does not end the program: the session ends it with this.
        return terminal.open_terminal(frame, argv, cwd=Path(cwd), focus=False, env=env).kill


def _breakpoints_changed() -> None:
    session = dap.session()
    if session is not None:
        session.breakpoints_changed()


def _saved(buffer: Buffer) -> None:
    # The lines of its breakpoints may not be the lines that the adapter has.
    if breakpoints.limits_in(buffer):
        _breakpoints_changed()


def _killed(buffer: Buffer) -> None:
    """A program does not go on with no buffer to stop it from: killing the
    output buffer of a session ends the session."""
    if buffer.name != OUTPUT:
        if buffer.file is not None and breakpoints.limits_in(buffer):
            # Its breakpoints go with it (ENGINE 10.7), and the adapter is
            # told so, once the buffer is no longer among the buffers.  One
            # that the adapter kept would stop the program at a line that
            # shows no mark when the file is opened again.
            _breakpoints_changed()
        return
    session = dap.session()
    writer = _writers().get(id(session)) if session is not None else None
    if session is not None and writer is not None and writer.buffer is buffer:
        ed.start_task(session.stop(), name=f"debug adapter {session.adapter.name} stop")


breakpoints.changed.add(_breakpoints_changed)
after_save.add(_saved)
buffer_killed.add(_killed)


# -- what to run, and where (doc/DEBUG.md 6) ----------------------------------------------


def _where() -> tuple[Workspace, Path]:
    """The project of the frame, and the directory that its programs run in."""
    frame = ed.frame
    if frame is None:
        raise RigError("No frame to debug in")
    workspace = frame.workspace
    root = workspace.root
    if workspace.meta or root is None:
        # No project of the user's: where the file being edited is.
        file = ed.buffer.file
        if file is not None and file.parent.is_dir():
            root = file.parent
    if root is None or not root.is_dir():
        raise RigError("There is no directory to debug in")
    return workspace, root


@dataclass(frozen=True)
class Offered:
    """A configuration that `debug.start` offers: what it runs, and the
    text of it that is shown and agreed to if a project's file names it."""

    launch: Launch
    text: str = ""


def configurations(root: Path) -> dict[str, Offered]:
    """The configurations that have names for a session in ROOT: the user's
    own, and over them those of the settings file of the project there."""
    found: dict[str, Offered] = {}
    own = cast(dict[Any, Any], ed.options.debug_configurations)
    for name, table in own.items():
        with contextlib.suppress(LaunchError):
            found[str(name)] = Offered(launches.parse(str(name), table))
    file = root / project.DIRECTORY / project.FILE
    with contextlib.suppress(OSError):
        if file.is_file():
            # Read now, so that what is shown is what is run.
            tables: Any = project.read(root).general.get("debug_configurations", {})
            for name, table in cast(dict[Any, Any], tables).items():
                with contextlib.suppress(LaunchError):
                    found[str(name)] = Offered(
                        launches.parse(str(name), table, file), launches.text(table)
                    )
    return found


def _this_file(buffer: Buffer) -> Launch | None:
    """The configuration that runs BUFFER's file, if its mode has an adapter."""
    if buffer.file is None:
        return None
    adapter = dap.for_mode(buffer.mode, ed.options.debug_adapters)
    if adapter is None or not adapter.runs_source:
        return None
    return Launch(THIS_FILE, adapter=adapter.name, program=str(buffer.file))


def _adapter_for(launch: Launch) -> Adapter:
    if launch.adapter:
        found = dap.adapters.adapters.get(launch.adapter)
        if found is None:
            raise RigError(f"There is no debug adapter named {launch.adapter}")
        return found
    if launch.module:
        mode: Any = modes.lookup("python")
    else:
        mode = modes.mode_for(launch.program)
    found = dap.for_mode(mode, ed.options.debug_adapters) if mode is not None else None
    if found is None:
        what = launch.program or launch.module
        raise RigError(f"No debug adapter is known for {what}; name one as `adapter`")
    return found


def _python(root: Path) -> str:
    """The Python that runs a debuggee whose configuration names none."""
    chosen = str(ed.options.debug_python)
    if chosen:
        return os.path.expanduser(chosen)
    name = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    for directory in (root / ".venv", os.environ.get("VIRTUAL_ENV")):
        if directory:
            found = Path(directory) / name
            if found.is_file():
                return str(found)
    return shutil.which("python3") or shutil.which("python") or sys.executable


async def _python_with(module: str, debuggee: str) -> str:
    """A Python that has MODULE, which is a debug adapter: the extensions
    environment's, the engine's own, or the one that runs the debuggee.
    Empty if none has it."""
    from rig.ext.environment import Environment

    environment = Environment()
    packages = environment.site_packages()
    if packages is not None and (packages / module).is_dir() and environment.python.is_file():
        return str(environment.python)
    with contextlib.suppress(ImportError, ValueError):
        spec = importlib.util.find_spec(module)
        inside = packages is not None and spec is not None and str(packages) in str(spec.origin)
        if spec is not None and not inside:
            return sys.executable
    if debuggee:
        with contextlib.suppress(OSError, RigError):
            done = await ed.run([debuggee, "-c", f"import {module}"], timeout=20)
            if done.returncode == 0:
                return debuggee
    return ""


def _output_buffer() -> Buffer:
    buffer = live.special_buffer(OUTPUT, DebugOutputMode)
    forget_colours(buffer)
    return buffer


def _visible(text: str) -> str:
    """TEXT with every character that would not be seen written as its escape."""
    return "".join(
        ch if ch.isprintable() or ch == "\n" else ch.encode("unicode_escape").decode("ascii")
        for ch in text
    )


def _asking() -> set[str]:
    """Not empty while the output buffer shows a configuration that the user
    is being asked about."""
    return keep("debug asked about", set[str])


async def _agreed(root: Path, offered: Offered) -> bool:
    """Whether the user lets the configuration, which a project's file
    names, be run.  It names a program, so it is code from the project's
    directory, and it is run only once the user has seen all of it
    (doc/DEBUG.md 6.2)."""
    launch = offered.launch
    assert launch.file is not None
    if trust.agreed(TRUSTED, "launches", root, launch.name) == offered.text:
        return True
    buffer = _output_buffer()
    shown = (
        f"{paths.abbreviate(launch.file)} names this configuration {launch.name!r}.\n"
        f"It has not been run from here before. All of it is between the two rules.\n"
        f"{RULE}\n{_visible(offered.text)}\n{RULE}\n"
    )
    buffer.insert(0, shown)
    live.finish_special(buffer)
    buffer.options.wrap = True
    view = ed.show(buffer, "output")
    view.selections.set([(0, 0)])
    asking = _asking()
    asking.add(launch.name)
    try:
        answer = await files.choice(
            f"Debug the configuration {launch.name!r} that {buffer.name} shows? (y yes, n no) ",
            {"y": "yes"},
        )
    finally:
        asking.discard(launch.name)
    if answer != "yes":
        ed.message("Not debugged")
        return False
    if not _alive(buffer) or buffer.text != shown:
        raise RigError(
            f"Not debugged: {buffer.name} no longer shows the configuration {launch.name!r}"
        )
    trust.agree(TRUSTED, "launches", root, launch.name, offered.text)
    return True


def _refuse_while_the_editor_is_paused() -> None:
    """A session's adapter is read and written on the main loop, which is
    frozen while the editor's own code is paused (doc/DEBUG.md 4.1): what
    needs an answer from the adapter would wait for one that cannot come."""
    if ed.debugger.paused:
        raise RigError(
            "The editor's own code is paused: continue or abort it first, "
            "and then the program's debugger can be asked"
        )


def _refuse_if_busy() -> None:
    _refuse_while_the_editor_is_paused()
    session = dap.session()
    if session is not None:
        raise RigError(f"{session.name} is being debugged; debug.stop ends it")
    if _asking():
        raise RigError("A question about a configuration is waiting; answer it first")


async def start(workspace: Workspace, root: Path, offered: Offered) -> Session:
    """Start a session that runs the configuration in ROOT."""
    _refuse_if_busy()
    launch = offered.launch
    adapter = _adapter_for(launch)
    if launch.file is not None and not await _agreed(root, offered):
        raise RigError("Not debugged")
    if not await build.save_first(workspace, "debug", "debugged"):
        raise RigError("Not debugged")
    whole = launches.resolved(launch, root, _python(root) if adapter.module else "")
    if launch.request == "launch" and whole.program and not Path(whole.program).is_file():
        raise RigError(f"There is no file {paths.abbreviate(Path(whole.program))} to debug")
    if not Path(whole.cwd).is_dir():
        raise RigError(f"There is no directory {paths.abbreviate(Path(whole.cwd))} to debug in")
    argv: list[str] | None = None
    if not adapter.connects(launch):
        # Otherwise the program to attach to speaks the protocol itself, on
        # its port, and no adapter is started.
        python = await _python_with(adapter.module, whole.python) if adapter.module else ""
        if python or not adapter.module or ed.options.debug_adapter_commands.get(adapter.name):
            argv = dap.adapters.command_line(adapter, ed.options.debug_adapter_commands, python)
        if argv is None:
            raise RigError(f"{adapter.name} is not installed: {adapter.install}")
    _refuse_if_busy()  # again: a question above gave up the command lane
    buffer = _output_buffer()
    buffer.insert(
        0,
        f"{paths.abbreviate(Path(whole.cwd))}\n$ debug {launch.name}: {launches.summary(launch)}\n",
    )
    live.finish_special(buffer)
    started = Started(workspace, root, replace(launch))
    session = Session(ed, whole, adapter, argv, root, Interface(started))
    _writers()[id(session)] = Writer(buffer, whole.cwd)
    results.use(buffer)
    ed.kept[dap.KEY] = session
    _last()[workspace.id] = started
    session.start()
    view = ed.show(buffer, "output")
    view.selections.set([(len(buffer), len(buffer))])
    ed.message(f"Debugging {launch.name} with {adapter.name}")
    return session


def _candidates(offered: dict[str, Offered], default: str) -> FunctionCompleter:
    # The default is first, so that it is what is chosen when nothing is typed.
    listed = [
        Candidate(
            name,
            launches.summary(found.launch)
            + (f"  ({found.launch.file.name})" if found.launch.file is not None else ""),
        )
        for name, found in sorted(offered.items(), key=lambda item: (item[0] != default, item[0]))
    ]
    return FunctionCompleter(lambda text: rank(listed, text))


# -- commands -------------------------------------------------------------------------


def _need_session() -> Session:
    _refuse_while_the_editor_is_paused()
    session = dap.session()
    if session is None:
        raise RigError("No program is being debugged; debug.start starts one")
    return session


@command(name="debug.start")
async def debug_start(name: str = "") -> None:
    """Run a program of the project under a debugger.  The configurations
    of the option `debug_configurations` are offered by name, and "this
    file" for a file whose language has a debug adapter.  With nothing
    typed, what was last debugged in this project is debugged again.  The
    output goes to the bottom panel, and the debugger's commands and keys
    act on the program while it is paused."""
    workspace, root = _where()
    _refuse_if_busy()
    offered = configurations(root)
    here = _this_file(ed.buffer)
    if here is not None:
        offered[THIS_FILE] = Offered(here)
    last = _last().get(workspace.id)
    if last is not None and last.launch.file is None and last.launch.name != THIS_FILE:
        # What no file names can still be debugged again: a test.
        offered.setdefault(last.launch.name, Offered(last.launch))
    default = last.launch.name if last is not None else ""
    if default not in offered:
        default = THIS_FILE if here is not None else ""
    if not name:
        if not offered:
            raise RigError(
                "There is nothing to debug here: the project has no `debug_configurations`, "
                "and this file's language has no debug adapter that runs a source file"
            )
        label = f"Debug (default {default}): " if default else "Debug: "
        name = await ed.minibuffer.read(
            label,
            completer=_candidates(offered, default),
            history="debug",
            submit_selects=True,  # the names are all there is to choose from
        )
    name = name.strip() or default
    found = offered.get(name)
    if found is None:
        raise RigError(f"There is no configuration named {name!r}" if name else "Nothing to debug")
    await start(workspace, root, found)


@command(name="debug.start_test")
async def debug_start_test() -> None:
    """Debug the test that the cursor is in, for Python: pytest runs it
    under the debugger.  In a class and in no test, the tests of the class
    are run; in neither, those of the file."""
    buffer = ed.buffer
    python = modes.lookup("python")
    if buffer.file is None or python is None or not isinstance(buffer.mode, python):
        raise RigError("debug.start_test is for a Python file")
    workspace, root = _where()
    found = launches.test_at(buffer.text, buffer.line_of(ed.view.cursor.pos))
    if found is None:
        raise RigError("This file cannot be parsed as Python, so its tests cannot be found")
    target = str(buffer.file) + (f"::{found}" if found else "")
    launch = Launch(
        f"test {found or buffer.file.name}",
        adapter="debugpy",
        module="pytest",
        # With `-s` what the test prints is seen as it is printed, and the
        # test can be given input.
        args=(target, "-s"),
    )
    await start(workspace, root, Offered(launch))


@command(name="debug.stop")
async def debug_stop() -> None:
    """End the program that is being debugged, and its debugger.  A program
    that the debugger was attached to is left running."""
    session = _need_session()
    await session.stop()


@command(name="debug.restart")
async def debug_restart() -> None:
    """End the program that is being debugged and start it again; with none
    running, start what was last debugged in this project."""
    _refuse_while_the_editor_is_paused()
    session = dap.session()
    if session is not None:
        hooks = session.hooks
        started = hooks.started if isinstance(hooks, Interface) else None
        await session.stop()
    else:
        workspace, _ = _where()
        started = _last().get(workspace.id)
    if started is None:
        raise RigError("Nothing has been debugged here; debug.start starts a program")
    if started.launch.file is None:
        offered = Offered(started.launch)  # the user's own, "this file", or a test
    else:
        # A project's file names it: what the file says now is what is run,
        # and is asked about if it is not what was agreed to.
        offered = configurations(started.root).get(started.launch.name)
        if offered is None:
            raise RigError(f"There is no longer a configuration named {started.launch.name!r}")
    await start(started.workspace, started.root, offered)


@command(name="debug.pause")
async def debug_pause() -> None:
    """Stop the program that is being debugged where it is now."""
    await _need_session().pause()


@command(name="debug.input")
async def debug_input(text: str = "") -> None:
    """Send a line to the standard input of the program that is being debugged."""
    session = _need_session()
    if session.process is None or not session.process.running:
        session.write_input("")  # says why not
    if not text:
        text = await ed.minibuffer.read(f"Input for {session.name}: ", history="debug input")
    session.write_input(text + "\n")
    writer = _writers().get(id(session))
    if writer is not None and _alive(writer.buffer):
        writer.note(text + "\n")  # what was typed, where a terminal would show it


@command(name="debug.close_input")
def debug_close_input() -> None:
    """Tell the program that is being debugged that it has no more input."""
    _need_session().close_input()


@command(name="debug.set_variable")
async def debug_set_variable(value: str = "") -> None:
    """Give the variable on the cursor's line of `*debug*` another value,
    in the program that is being debugged.  The program's debugger reads the
    value, as the program's language."""
    if _own_has_the_display():
        raise RigError(
            "The editor's own code is what is shown: assign to its variables with eval_expression"
        )
    session = _need_session()
    line = _line_at_cursor()
    if line is None or line.variable is None:
        raise RigError(f"Put the cursor on a variable's line in {STACK}")
    name = line.variable.name
    # The prompt gives up the command lane, and the stepping keys work in
    # it.  The line's reference is of this stop, and is not sent at another.
    stop = session.stop_number
    if not value:
        value = await ed.minibuffer.read(f"Set {name} to: ", history="debug values")
    if not value.strip():
        raise RigError("No value given")
    if dap.session() is not session:
        raise RigError(f"{session.name} is no longer being debugged: nothing was set")
    ed.message(f"{name} = {await session.set_variable(line.holder, name, value, stop)}")


@command(name="debug.log")
def debug_log() -> None:
    """Show the log of the debug adapter: what it wrote to standard error,
    and with the option `debug_log_messages` every message both ways."""
    buffer = ed.buffers.get(LOG_BUFFER)
    if buffer is None:
        buffer = live.special_buffer(LOG_BUFFER, live.SpecialMode)
        session = dap.session()
        lines: Any = ed.kept.get(LAST_LOG, [])  # of the session that ended last
        if session is not None:
            name = session.client.name
            lines = [f"[{name}] {line}\n" for line in session.client.log]
        buffer.insert(0, "".join(lines))
        live.finish_special(buffer)
    view = ed.show(buffer, "output", focus=True)
    view.selections.set([(len(buffer), len(buffer))])
