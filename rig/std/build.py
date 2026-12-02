"""Standard commands: builds (ENGINE 11.4).

A build is a command line run in a project's root, with its output in a
buffer of the bottom panel.  The places that the output names are links,
and `next_result` goes through them.
"""

from __future__ import annotations

import contextlib
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from rig import paths, project, results
from rig.commands import command
from rig.completion import Candidate, FunctionCompleter, rank
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import keep
from rig.live import run as live
from rig.options import Option
from rig.output import Writer, forget_colours
from rig.proc import Process, shell_argv
from rig.std import files
from rig.std.shell import ProcessMode
from rig.text.buffer import Buffer, buffer_killed
from rig.workspace import Workspace, workspaces_changed

TRUSTED = "trusted-commands.json"  # in the data directory
RULE = "-" * 40  # above and below a command line that is asked about
FORMAT = 1


def _named_lines(value: Any) -> bool:
    return all(
        isinstance(name, str) and isinstance(line, str) and name.strip() and line.strip()
        for name, line in cast(dict[Any, Any], value).items()
    )


Option(
    "build_commands",
    dict,
    {},
    "Command lines for `build.run`, each under the name it is offered by. "
    "One that a project's settings file names is shown and asked about before its first run.",
    validate=_named_lines,
    project=True,
    group="Build",
)
Option(
    "build_save",
    str,
    "ask",
    "What a build does first about the project's files with unsaved changes: "
    "`ask`, `save` them without asking, or `no` for nothing.",
    choices=("ask", "save", "no"),
    group="Build",
)


class BuildMode(ProcessMode):
    """The mode of the buffer that a build's output goes to."""

    name = "build"
    interactive = False
    keymap = Keymap("build")


assert BuildMode.keymap is not None
BuildMode.keymap.bind("g", "build.again")


@dataclass
class Build:
    """One build, while it runs and after."""

    workspace: Workspace  # the project it is the build of, in whichever one its buffer is shown
    root: Path
    line: str
    buffer: Buffer
    writer: Writer
    process: Process | None = None
    started: float = field(default_factory=time.monotonic)


@dataclass(frozen=True)
class Named:
    """A command line with a name: the line, and the project's settings
    file if that is where it is from."""

    line: str
    file: Path | None = None


def _count(number: int, what: str) -> str:
    return f"{number} {what}" if number == 1 else f"{number} {what}s"


# -- which lines a project's file may have run -------------------------------------


def _trusted_file() -> Path:
    return paths.data_dir() / TRUSTED


def _trusted() -> dict[str, dict[str, str]]:
    """Root, then name, to the line that the user agreed to."""
    try:
        data = json.loads(_trusted_file().read_text(encoding="utf-8"))
        table: Any = data["commands"] if data.get("format") == FORMAT else {}
    except OSError, ValueError, KeyError, AttributeError:
        return {}
    kept: dict[str, dict[str, str]] = {}
    if isinstance(table, dict):
        for root, lines in cast(dict[Any, Any], table).items():
            if isinstance(lines, dict):
                kept[str(root)] = {
                    str(name): str(line) for name, line in cast(dict[Any, Any], lines).items()
                }
    return kept


def _trust(root: Path, name: str, line: str) -> None:
    table = _trusted()
    table.setdefault(str(root), {})[name] = line
    path = _trusted_file()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump({"format": FORMAT, "commands": table}, out, indent=1)
    os.replace(tmp, path)


# -- what to run, and where ---------------------------------------------------------


def _where() -> tuple[Workspace, Path]:
    """The project of the frame, and the directory that its builds run in."""
    frame = ed.frame
    if frame is None:
        raise RigError("No frame to build for")
    workspace = frame.workspace
    root = workspace.root
    if workspace.meta or root is None:
        # No project of the user's: where the file being edited is.
        file = ed.buffer.file
        if file is not None and file.parent.is_dir():
            root = file.parent
    if root is None or not root.is_dir():
        raise RigError("There is no directory to build in")
    return workspace, root


def named_lines(root: Path) -> dict[str, Named]:
    """The command lines that have names for a build in ROOT: the user's
    own, and over them those of the settings file of the project there."""
    found = {
        str(name): Named(str(line))
        for name, line in cast(dict[Any, Any], ed.options.build_commands).items()
    }
    file = root / project.DIRECTORY / project.FILE
    with contextlib.suppress(OSError):
        if file.is_file():
            # Read now, so that the line shown is the line that is run.
            table: Any = project.read(root).general.get("build_commands", {})
            for name, line in cast(dict[Any, Any], table).items():
                found[str(name)] = Named(str(line), file)
    return found


def _builds() -> dict[int, Build]:
    """The last build of each project, by the project's id.  A build is
    found here and not by its buffer's name: the buffer may be killed and
    the project renamed while the program runs."""
    return keep("builds", dict[int, Build])


def _asking() -> set[int]:
    """The ids of the projects whose build buffer shows a command line that
    the user is being asked about."""
    return keep("builds asked about", set[int])


def _state(buffer: Buffer | None) -> Build | None:
    found: Any = buffer.locals.get("build") if buffer is not None else None
    return found if isinstance(found, Build) else None


def _alive(buffer: Buffer) -> bool:
    return ed.buffers.get(buffer.name) is buffer


def _buffer_name(workspace: Workspace) -> str:
    """The name of the buffer for WORKSPACE's builds: the one it has, or one
    that no other project's build has."""
    last = _builds().get(workspace.id)
    if last is not None and _alive(last.buffer) and _state(last.buffer) is last:
        return last.buffer.name
    name = f"*build: {workspace.name}*"
    number = 1
    while True:
        other = _state(ed.buffers.get(name))
        if other is None or other.workspace is workspace:
            return name
        number += 1  # a project that was renamed has a buffer of this name
        name = f"*build: {workspace.name}<{number}>*"


def _running(workspace: Workspace) -> Build | None:
    """The build of WORKSPACE that has not ended, if there is one."""
    state = _builds().get(workspace.id)
    if state is not None and state.process is not None and state.process.running:
        return state
    return None


def _refuse_if_busy(workspace: Workspace) -> None:
    """A project has one buffer for its builds, so one build at a time, and
    none while that buffer shows a command line that is being asked about:
    a build would put its own text where the line is."""
    state = _running(workspace)
    if state is not None:
        raise RigError(f"A build is still running in {state.buffer.name}; build.stop kills it")
    if workspace.id in _asking():
        raise RigError(
            f"A question about a command line of {workspace.name} is waiting; answer it first"
        )


def _forget_ended() -> None:
    """Let go of the builds that nothing can ask for again: those that have
    ended and whose buffer was killed or whose project was removed."""
    builds = _builds()
    for key, state in list(builds.items()):
        if state.process is None or state.process.running:
            continue
        shown = _alive(state.buffer) and _state(state.buffer) is state
        if not shown or not any(state.workspace is found for found in ed.workspaces):
            del builds[key]


def _killed(buffer: Buffer) -> None:
    state = _state(buffer)
    if state is not None and (state.process is None or not state.process.running):
        builds = _builds()
        if builds.get(state.workspace.id) is state:
            del builds[state.workspace.id]


buffer_killed.add(_killed)
workspaces_changed.add(_forget_ended)


def _empty_buffer(workspace: Workspace) -> Buffer:
    """The buffer for WORKSPACE's builds, with nothing in it."""
    buffer = live.special_buffer(_buffer_name(workspace), BuildMode)
    forget_colours(buffer)
    buffer.locals.pop("build", None)
    buffer.locals.pop("process", None)
    return buffer


def _visible(line: str) -> str:
    """LINE with every character that would not be seen written as its
    escape, so that what is agreed to is all of what is run."""
    return "".join(
        ch if ch.isprintable() or ch == "\n" else ch.encode("unicode_escape").decode("ascii")
        for ch in line
    )


async def _agreed(workspace: Workspace, root: Path, name: str, line: str, file: Path) -> bool:
    """Whether the user lets LINE, which FILE of a project names NAME, be
    run.  A line from the project's directory is code from there, and is run
    only once the user has seen all of it (EXTENSIONS 8.1).  A prompt shows
    one line and cuts what does not fit, so the line is shown in the build's
    buffer, which wraps and scrolls, and the prompt only asks."""
    if _trusted().get(str(root), {}).get(name) == line:
        return True
    buffer = _empty_buffer(workspace)
    shown = (
        f"{paths.abbreviate(file)} names this command line {name!r}.\n"
        f"It has not been run from here before. All of it is between the two rules.\n"
        f"{RULE}\n{_visible(line)}\n{RULE}\n"
    )
    buffer.insert(0, shown)
    live.finish_special(buffer)
    buffer.options.wrap = True
    view = ed.show(buffer, "output")
    view.selections.set([(0, 0)])
    # The question gives up the command lane.  Until it is answered no other
    # build of the project may have the buffer, or the answer would be about
    # a line that is no longer the one shown.
    asking = _asking()
    asking.add(workspace.id)
    try:
        answer = await files.choice(
            f"Run the command line {name!r} that {buffer.name} shows? (y yes, n no) ",
            {"y": "yes"},
        )
    finally:
        asking.discard(workspace.id)
    if answer != "yes":
        ed.message("Not built")
        return False
    if not _alive(buffer) or buffer.text != shown:
        raise RigError(f"Not built: {buffer.name} no longer shows the command line {name!r}")
    _trust(root, name, line)
    return True


async def _save_first(workspace: Workspace) -> bool:
    """Do what `build_save` says about the unsaved files of WORKSPACE.
    False if the user gave the build up."""
    how = str(ed.options.build_save)
    unsaved = [b for b in files.unsaved_files() if ed.workspaces.of(b) is workspace]
    if how == "no" or not unsaved:
        return True
    if how == "ask":
        names = ", ".join(buffer.name for buffer in unsaved[:3])
        if len(unsaved) > 3:
            names += f" and {len(unsaved) - 3} more"
        what = "1 file has" if len(unsaved) == 1 else f"{len(unsaved)} files have"
        answer = await files.choice(
            f"{what} changes that are not saved: {names}. "
            "(s save and build, b build without saving, c cancel) ",
            {"s": "save", "b": "build"},
        )
        if answer == "build":
            return True
        if answer != "save":
            ed.message("Not built")
            return False
    for buffer in unsaved:
        if not buffer.modified or buffer.file is None:
            continue  # saved while the question waited
        if buffer.changed_on_disk():
            raise RigError(
                f"Not built: {buffer.file.name} changed on disk since it was read. Save it first."
            )
        buffer.save()
    return True


async def _start(
    workspace: Workspace, root: Path, line: str, name: str = "", file: Path | None = None
) -> None:
    """Run LINE in ROOT as the build of WORKSPACE.  NAME is the name it was
    chosen by, and FILE the project's settings file if the line is from it."""
    _refuse_if_busy(workspace)
    if file is not None and not await _agreed(workspace, root, name, line, file):
        return
    if not await _save_first(workspace):
        return
    _refuse_if_busy(workspace)  # again: a question above gave up the command lane
    buffer = _empty_buffer(workspace)
    buffer.insert(0, f"{paths.abbreviate(root)}\n$ {line}\n")
    live.finish_special(buffer)
    state = Build(workspace, root, line, buffer, Writer(buffer, root))
    buffer.locals["build"] = state
    _builds()[workspace.id] = state
    workspace.build_line = line
    results.use(buffer)

    def output(text: str) -> None:
        if not _alive(buffer):
            return  # killed, and the program with it: what it still writes goes nowhere
        state.writer.write(text)
        task = state.process.task if state.process is not None else None
        if task is not None and state.writer.places:
            task.progress = _count(state.writer.places, "place")

    def finished(process: Process) -> None:
        writer = state.writer
        shown = _alive(buffer) and _state(buffer) is state
        if shown:
            writer.close()
        status = process.returncode
        if process.error is not None:
            how = "could not be run"
        elif status == 0:
            how = "finished"
        elif status is not None and status < 0:
            how = f"was stopped by signal {-status}"
        else:
            how = f"exited with status {status}"
        found = f"{_count(writer.places, 'place')} found" if writer.places else "no places found"
        limit = int(ed.options.output_place_limit)
        if writer.places > limit:
            found += f", of which the first {limit} are links"
        seconds = time.monotonic() - state.started
        if shown:
            # Through the writer, which keeps count of the text that is dropped.
            writer.note(f"\nBuild {how} after {seconds:.1f} seconds: {found}.\n")
        _forget_ended()
        ed.message(f"Build {how}: {found}.", kind="info" if status == 0 else "warning")

    state.process = ed.spawn(
        shell_argv(line), on_output=output, on_exit=finished, cwd=root, name="build"
    )
    buffer.locals["process"] = state.process
    view = ed.show(buffer, "output")
    view.selections.set([(len(buffer), len(buffer))])


def _candidates(named: dict[str, Named]) -> FunctionCompleter:
    listed = [
        Candidate(
            name,
            found.line if found.file is None else f"{found.line}  ({found.file.name})",
        )
        for name, found in sorted(named.items())
    ]
    return FunctionCompleter(lambda text: rank(listed, text))


@command(name="build.run")
async def build_run(line: str = "") -> None:
    """Run a command line in the project's root, with its output in the
    bottom panel.  The places that the output names are links, and
    next_result goes through them.  With nothing typed, the last line that
    was run for this project is run again.  A name from the option
    `build_commands` runs the line of that name."""
    workspace, root = _where()
    _refuse_if_busy(workspace)
    named = named_lines(root)
    last = str(workspace.build_line)
    if not line:
        label = f"Build command (default {last}): " if last else "Build command: "
        line = await ed.minibuffer.read(label, completer=_candidates(named), history="build")
    line = line.strip() or last
    if not line:
        raise RigError("No command given")
    if line in named:
        await _start(workspace, root, named[line].line, line, named[line].file)
    else:
        await _start(workspace, root, line)


def _here() -> Build | None:
    """The build whose buffer the command is run in, if it is run in one
    and that build's project is still a project."""
    state = _state(ed.buffer)
    if state is not None and any(state.workspace is found for found in ed.workspaces):
        return state
    return None


@command(name="build.again")
async def build_again() -> None:
    """Run the last build of this project again, without asking for the
    command line.  In a build's buffer it is that build which is run again,
    for its own project, whichever project the buffer is shown in."""
    here = _here()
    if here is not None:
        await _start(here.workspace, here.root, here.line)
        return
    workspace, root = _where()
    if not workspace.build_line:
        await ed.call("build.run")
        return
    await _start(workspace, root, str(workspace.build_line))


@command(name="build.stop")
def build_stop() -> None:
    """Kill the build of this project that is running; in a build's buffer,
    that build."""
    here = _here()
    frame = ed.frame
    workspace = here.workspace if here is not None else frame.workspace if frame else None
    state = _running(workspace) if workspace is not None else None
    if state is None or state.process is None:
        raise RigError("No build is running in this project")
    state.process.kill()
