"""Standard commands: running programs (ENGINE 11)."""

from __future__ import annotations

from typing import Annotated, Any

from rig.commands import Ask, command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import run as live
from rig.output import Writer
from rig.proc import Process, shell_argv
from rig.text.buffer import Buffer, buffer_killed

OUTPUT = "*shell output*"


class ProcessMode(live.SpecialMode):
    """The mode of a buffer a program's output goes to."""

    name = "process"
    interactive = False
    keymap = Keymap("process")


assert ProcessMode.keymap is not None
ProcessMode.keymap.bind("C-c C-c", "process.interrupt")
ProcessMode.keymap.bind("C-c C-k", "process.kill")


def _killed(buffer: Buffer) -> None:
    """A program does not go on with no buffer to stop it from: killing the
    buffer of one that is running kills it."""
    found: Any = buffer.locals.get("process")
    if isinstance(buffer.mode, ProcessMode) and isinstance(found, Process) and found.running:
        found.kill()


buffer_killed.add(_killed)


def _process() -> Process:
    found: Any = ed.buffer.locals.get("process")
    if not isinstance(found, Process) or not found.running:
        raise RigError("No program is running here")
    return found


@command
def shell_command(
    line: Annotated[str, Ask.string("Shell command: ", history="shell")],
) -> None:
    """Run a command line in the shell.  Its output appears in a buffer as it
    is written, and the editor can be used meanwhile."""
    if not line.strip():
        raise RigError("No command given")
    origin = ed.buffer
    previous: Any = None
    existing = ed.buffers.get(OUTPUT)
    if existing is not None:
        previous = existing.locals.get("process")
    if isinstance(previous, Process) and previous.running:
        raise RigError(f"A command is still running in {OUTPUT}; C-c C-k there kills it")
    # Where the file being edited is, as a shell started there would be.
    cwd = origin.file.parent if origin.file is not None and origin.file.parent.is_dir() else None
    if cwd is None:
        cwd = ed.frame.workspace.root  # the project's directory, if it has one
    buffer = live.special_buffer(OUTPUT, ProcessMode)
    buffer.insert(0, f"$ {line}\n")
    live.finish_special(buffer)
    # The colours of the output and the places that it names (ENGINE 11.4).
    writer = Writer(buffer, cwd)

    def finished(process: Process) -> None:
        if ed.buffers.get(buffer.name) is buffer and buffer.locals.get("process") is process:
            writer.close()
        status = process.returncode
        if process.error is not None:
            ed.message(f"Could not run the shell: {process.error}", kind="error")
        elif status == 0:
            ed.message(f"Finished: {line}")
        elif status is not None and status < 0:
            ed.message(f"Stopped by signal {-status}: {line}", kind="warning")
        else:
            ed.message(f"Exited with status {status}: {line}", kind="warning")

    buffer.locals["process"] = ed.spawn(
        shell_argv(line), on_output=writer.write, cwd=cwd, on_exit=finished, name="shell"
    )
    view = ed.show(buffer, "output")
    view.selections.set([(len(buffer), len(buffer))])


@command(name="process.interrupt")
def interrupt_process() -> None:
    """Interrupt the program running in this buffer, as Ctrl-C would in a terminal."""
    _process().interrupt()


@command(name="process.kill")
def kill_process() -> None:
    """Kill the program running in this buffer."""
    _process().kill()
