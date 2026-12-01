"""Standard commands: repeating a command, and keyboard macros (ENGINE 7.6)."""

from __future__ import annotations

from typing import Annotated

from rig import keys as keys_module
from rig import macros, paths
from rig.commands import Ask, Prefix, PrefixArg, RawPrefix, command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap, global_map

# What owns a macro named here: no module, so that evaluating one again leaves it.
OWNER = "rig.macros.named"
# Straight after `repeat`, `z` repeats again.
repeat_map = Keymap("repeat")
repeat_map.bind("z", "repeat")


@command
async def repeat(prefix: Annotated[PrefixArg | None, RawPrefix] = None) -> None:
    """Run the last command again with the same arguments.  A run of typed
    characters is one command.  A prefix argument replaces the one the command
    had.  Pressing z afterwards repeats once more."""
    frame = ed.frame
    if frame is None:
        raise RigError("No frame")
    await ed.dispatcher.repeat(frame, prefix)
    frame.transient = repeat_map


def _main_loop_only(what: str) -> None:
    if ed.dispatcher is not ed.main_dispatcher:
        raise RigError(f"A macro cannot be {what} while the debugger has paused the editor")


@command(name="macro.start")
def macro_start() -> None:
    """Begin recording a keyboard macro: the commands that run from here on,
    in this frame, until `macro.end`."""
    frame = ed.frame
    if frame is None:
        raise RigError("No frame")
    _main_loop_only("recorded")
    ed.dispatcher.start_recording(frame)
    ed.message("Recording a macro")


def _end() -> None:
    recorder = ed.dispatcher.stop_recording()
    if recorder is None:
        raise RigError("No macro is being recorded")
    count = len(recorder.steps)
    left_out = ", without what the mouse did" if recorder.pointer else ""
    if not count:
        ed.message(f"Nothing was recorded{left_out}: the last macro is kept")
        return
    ed.macros.last = tuple(recorder.steps)
    ed.macros.name = None
    ed.message(f"Macro recorded: {count} {'step' if count == 1 else 'steps'}{left_out}")


def _last() -> tuple[macros.Step | macros.Key, ...]:
    if ed.dispatcher.recorder is not None:
        raise RigError("A macro is being recorded: end it first")
    last = ed.macros.last
    if last is None:
        raise RigError("No macro has been recorded")
    return last


@command(name="macro.end")
def macro_end() -> None:
    """End the recording.  What was recorded is the last macro."""
    _end()


@command(name="macro.run")
async def macro_run(n: Annotated[int, Prefix()] = 1) -> None:
    """Run the last macro N times.  One run is one undo step.  With a prefix
    argument of zero, run it until a command fails or the buffer ends."""
    await macros.play(_last(), max(0, n))


@command(name="macro.run_to_end")
async def macro_run_to_end() -> None:
    """Run the last macro again and again: until a command in it fails, the
    cursor is at the end of the buffer, or a run changes nothing."""
    await macros.play(_last(), 0)


@command(name="macro.end_or_run")
async def macro_end_or_run(n: Annotated[int, Prefix()] = 1) -> None:
    """End the recording if there is one.  Otherwise run the last macro N times."""
    if ed.dispatcher.recorder is not None:
        _end()
    else:
        await macros.play(_last(), max(0, n))


@command(name="macro.name")
def macro_name(name: Annotated[str, Ask.string("Name for the macro: ", history="macros")]) -> None:
    """Make the last macro a command called NAME.  It can then be run by name
    and bound to a key, and it stays when another macro is recorded."""
    macros.define(name.strip(), _last(), owner=OWNER)
    ed.macros.name = name.strip()
    ed.message(f"The macro is the command {name.strip()}")


def _named() -> macros.Macro:
    name = ed.macros.name
    found = macros.defined.get(name) if name is not None else None
    if found is None or found.steps != _last():
        raise RigError("Name the macro first (macro.name)")
    return found


@command(name="macro.bind")
def macro_bind(
    key: Annotated[str, Ask.string("Bind the macro to (as C-c m): ", history="macro-keys")],
) -> None:
    """Bind the last macro, which must have a name, to the key sequence KEY."""
    macro = _named()
    try:
        sequence = keys_module.parse(key)
    except ValueError as exc:
        raise RigError(str(exc)) from None
    if not sequence:
        raise RigError("No key given")
    shown = keys_module.describe(sequence)
    for size in range(1, len(sequence) + 1):
        bound = global_map.lookup(sequence[:size])
        if isinstance(bound, str) and (size < len(sequence) or bound != macro.name):
            raise RigError(f"{keys_module.describe(sequence[:size])} runs {bound} already")
        if isinstance(bound, Keymap) and size == len(sequence):
            raise RigError(f"{shown} is the start of other keys")
    macros.define(macro.name, macro.steps, key=shown, owner=OWNER)
    ed.message(f"{shown} runs {macro.name}")


@command(name="macro.save")
def macro_save() -> None:
    """Write the last macro, which must have a name, in the init file as
    Python, with its key if it has one.  It is then defined at every start."""
    macro = _named()
    block = macros.to_python(macro.name, macro.steps, macro.key)
    file = paths.init_file()
    resolved = file.resolve()
    if any(buffer.file == resolved and buffer.modified for buffer in ed.buffers):
        # Written under it, the macro would be lost when the buffer is saved.
        raise RigError(f"{paths.abbreviate(file)} has changes that are not saved: save it first")
    try:
        source = file.read_text(encoding="utf-8") if file.exists() else ""
        file.parent.mkdir(parents=True, exist_ok=True)
        partial = file.with_name(file.name + ".partial")
        partial.write_text(macros.merge_into(source, macro.name, block), encoding="utf-8")
        partial.replace(file)
    except OSError as exc:
        raise RigError(f"Cannot write {paths.abbreviate(file)}: {exc}") from None
    ed.message(f"Wrote the macro {macro.name} in {paths.abbreviate(file)}")
