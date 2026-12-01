"""Keyboard macros (ENGINE 7.6): steps, recording them, replaying them, and Python for them.

A macro is a list of steps.  A step is a command with the arguments it ran
with, or a key that answered `ed.read_key()`.  The dispatcher makes the
steps (`rig.dispatch`); `Recorder` collects them and `Player` runs them
again.  The commands are in `rig.std.macros`.
"""

from __future__ import annotations

import asyncio
import json
import math
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, cast

from rig import commands as commands_module
from rig.commands import Prefix, PrefixArg
from rig.errors import RigError
from rig.keymap import global_map
from rig.ownership import caller_module
from rig.stability import provisional
from rig.text import undo

if TYPE_CHECKING:
    from rig.dispatch import Dispatcher
    from rig.window import Frame

__all__ = ["Key", "Macro", "Path", "Player", "PrefixArg", "Recorder", "Step", "define", "to_python"]

MAX_DEPTH = 20  # macros running macros: deeper than this is one that runs itself


@provisional("0.1")
@dataclass(frozen=True)
class Step:
    """One command of a macro, with the arguments it ran with."""

    name: str
    args: dict[str, Any] = field(default_factory=dict[str, Any])
    extend: bool = False  # a shifted motion key started it: it extends the selection


@provisional("0.1")
@dataclass(frozen=True)
class Key:
    """A key that answered `ed.read_key()`."""

    key: str


type Steps = list[Step | Key] | tuple[Step | Key, ...]


@provisional("0.1")
@dataclass(frozen=True)
class Macro:
    name: str
    steps: tuple[Step | Key, ...]
    key: str | None = None  # the key sequence it is bound to, if `define` bound it


class Recorder:
    """The steps of a macro that is being recorded in FRAME."""

    def __init__(self, frame: Frame) -> None:
        self.frame = frame
        self.steps: list[Step | Key] = []
        # More than zero while a recorded command waits for the answer to one
        # of its parameters: the answer is recorded, and what gives it is not.
        self.asking = 0
        self.pointer = False  # a command that the mouse started was left out

    def add(self, step: Step | Key) -> None:
        if not self.asking:
            self.steps.append(step)

    def drop(self, step: Step | Key | None) -> None:
        """Take out STEP and what was recorded after it: the command failed or
        was cancelled, and the later steps were answers to it."""
        for index, held in enumerate(self.steps):
            if held is step:
                del self.steps[index:]
                return


class Macros:
    """The editor's macros: the one recorded last, and its name once it has one."""

    def __init__(self) -> None:
        self.last: tuple[Step | Key, ...] | None = None
        self.name: str | None = None


# The macros that are commands, by name.  They outlive a re-evaluation of this module.
defined: dict[str, Macro] = globals().get("defined", {})
# The player whose step is running in this task, if one is.
playing: ContextVar[Player | None] = globals().get("playing") or ContextVar(
    "rig_macro_playing", default=None
)
# The undo invocation that commands started in this context join (ENGINE 5.5):
# one run of a macro, or one `repeat`, is one undo step.
group: ContextVar[int | None] = globals().get("group") or ContextVar(
    "rig_macro_group", default=None
)
# The step that a recorder holds for the command running in this task.
recorded: ContextVar[Step | None] = globals().get("recorded") or ContextVar(
    "rig_macro_recorded", default=None
)


def replaying() -> bool:
    """True in code that a macro's step is running."""
    player = playing.get()
    return player is not None and player.active


class Player:
    """One run of a macro in a frame (ENGINE 7.6, the replay)."""

    def __init__(self, dispatcher: Dispatcher, frame: Frame) -> None:
        self.dispatcher = dispatcher
        self.frame = frame
        self.active = False
        self.failure: tuple[str, str] | None = None  # the command, and why
        self._live: list[asyncio.Task[Any]] = []
        self._waiting: dict[asyncio.Task[Any], asyncio.Future[Any]] = {}
        self._stir = asyncio.Event()
        self._closing = False
        outer = playing.get()
        self.depth = outer.depth + 1 if outer is not None and outer.active else 1

    # -- what the dispatcher reports -----------------------------------------

    def park(self, task: asyncio.Task[Any], future: asyncio.Future[Any]) -> None:
        """TASK, a step, is waiting for the user: the next step may run."""
        self._waiting[task] = future
        self._stir.set()

    def unpark(self, task: asyncio.Task[Any]) -> None:
        self._waiting.pop(task, None)

    def fail(self, name: str, reason: str) -> None:
        if self.failure is None and not self._closing:
            self.failure = (name, reason)
        self._stir.set()

    # -- running ---------------------------------------------------------------

    async def run(self, steps: Steps) -> None:
        """Run STEPS once.  Raises RigError where a step fails."""
        if self.depth > MAX_DEPTH:
            raise RigError("The macro runs itself")
        tokens = (playing.set(self), group.set(group.get() or undo.new_invocation()))
        self.active = True
        try:
            for step in steps:
                self._start(step)
                await self._settle()
                if self.failure is not None:
                    name, reason = self.failure
                    raise RigError(f"The macro stopped at {name}: {reason}")
        finally:
            try:
                await self._close()
            finally:
                self.active = False
                group.reset(tokens[1])
                playing.reset(tokens[0])

    def _start(self, step: Step | Key) -> None:
        frame = self.frame
        if isinstance(step, Key):
            if not frame.key_waiters:
                self.fail(step.key, "nothing was waiting for a key")
                return
            frame.key_waiters.pop(0).set_result(step.key)
            return
        command = commands_module.lookup(step.name)
        if command is None:
            self.fail(step.name, "no such command")
            return
        editor = self.dispatcher.editor
        coro = self.dispatcher.invoke(
            frame, command, kwargs=dict(step.args), extend=step.extend, origin="replay"
        )
        if command.background:
            editor.start_task(coro, name=command.name, frame=frame)
            return
        assert editor.loop is not None
        task = editor.loop.create_task(coro)
        editor.keep_task(task)
        self._live.append(task)

    def _busy(self) -> list[asyncio.Future[Any]]:
        """What the next step must wait for: a step that is neither finished
        nor waiting for the user, and a prompt still collecting its candidates."""
        self._live = [task for task in self._live if not task.done()]
        busy: list[asyncio.Future[Any]] = []
        for task in self._live:
            answer = self._waiting.get(task)
            if answer is None or answer.done():
                busy.append(task)
        for box in self.frame.minibuffers.values():
            completion: Any = getattr(box, "_completion", None)
            if completion is not None and not completion.done():
                busy.append(completion)
        return busy

    async def _settle(self) -> None:
        while busy := self._busy():
            self._stir.clear()
            stirred = asyncio.ensure_future(self._stir.wait())
            try:
                await asyncio.wait([*busy, stirred], return_when=asyncio.FIRST_COMPLETED)
            finally:
                stirred.cancel()

    async def _close(self) -> None:
        """Cancel the steps that are still waiting: nothing is left to answer them."""
        self._closing = True
        live = [task for task in self._live if not task.done()]
        for task in live:
            task.cancel()
        if live:
            await asyncio.gather(*live, return_exceptions=True)
        self._live = []


# -- macros that are commands --------------------------------------------------------------


async def play(steps: Steps, times: int = 1) -> None:
    """Run STEPS in the current frame, TIMES times.  Zero is until a run fails
    or the buffer ends, as `macro.run_to_end` does."""
    from rig.editor import ed

    frame = ed.frame
    if frame is None:
        raise RigError("No frame")
    dispatcher = ed.dispatcher
    if dispatcher is not ed.main_dispatcher:
        raise RigError("A macro cannot be run while the debugger has paused the editor")
    if not steps:
        raise RigError("The macro is empty")
    if times > 0:
        for _ in range(times):
            await Player(dispatcher, frame).run(steps)
        return
    runs, why = 0, ""
    while True:
        view = frame.focus
        before = (view.id, view.buffer.tick, view.selections.ranges())
        try:
            await Player(dispatcher, frame).run(steps)
        except RigError as exc:
            why = str(exc)
            break
        runs += 1
        view = frame.focus
        if (view.id, view.buffer.tick, view.selections.ranges()) == before:
            why = "a run changed nothing"
            break
        if view.cursor.pos >= len(view.buffer):
            why = "the buffer ended"
            break
    ed.message(f"Ran the macro {runs} {'time' if runs == 1 else 'times'}: {why}")


@provisional("0.1")
def define(name: str, steps: Steps, *, key: str | None = None, owner: str | None = None) -> Macro:
    """Make the macro STEPS a command called NAME, and bind KEY to it.

    This is what `macro.name` calls, and what `macro.save` writes in the init
    file.  A prefix argument to the command is how many times it runs.  OWNER
    is the module that the command belongs to: the caller's, if not given.
    """
    if not name or any(ch.isspace() for ch in name):
        raise RigError("A macro's name is one word")
    existing = commands_module.commands.get(name)
    if existing is not None and name not in defined:
        raise RigError(f"{name} is a command already")
    macro = Macro(name, tuple(steps), key)

    async def run(n: Annotated[int, Prefix()] = 1) -> None:
        await play(macro.steps, n)

    count = len(macro.steps)
    run.__name__ = run.__qualname__ = name
    run.__doc__ = f"The keyboard macro {name}: {count} {'step' if count == 1 else 'steps'}."
    # The module that defined it owns the command: taken out of the init file,
    # it goes when the file is evaluated again.
    run.__module__ = owner or caller_module()
    commands_module.command(name=name)(run)
    defined[name] = macro
    if key:
        global_map.bind(key, name, owner=run.__module__)  # the key goes with the command
    return macro


# -- as Python -----------------------------------------------------------------------------


class Unwritable(RigError):
    """A step holds an argument that has no Python literal."""


def _literal(value: Any) -> str:
    if isinstance(value, str):
        # With double quotes, as the rest of an init file is likely to be.
        return json.dumps(value, ensure_ascii=False)
    if value is None or isinstance(value, (bool, int)):
        return repr(value)
    if isinstance(value, float) and math.isfinite(value):
        return repr(value)
    if isinstance(value, PrefixArg):
        return (
            f"macros.PrefixArg({value.value}, {value.explicit}, {value.universal}, "
            f"{value.negative})"
        )
    if isinstance(value, Path):
        return f"macros.Path({_literal(str(value))})"
    if isinstance(value, (list, tuple)):
        items = [_literal(item) for item in cast("list[Any]", value)]
        if isinstance(value, tuple):
            return "(" + ", ".join(items) + ("," if len(items) == 1 else "") + ")"
        return "[" + ", ".join(items) + "]"
    if isinstance(value, dict):
        pairs = cast("dict[Any, Any]", value).items()
        return "{" + ", ".join(f"{_literal(k)}: {_literal(v)}" for k, v in pairs) + "}"
    raise Unwritable(f"{type(value).__name__} cannot be written as Python")


def _header(name: str) -> str:
    return f"# The keyboard macro {name}, written by macro.save."


@provisional("0.1")
def to_python(name: str, steps: Steps, key: str | None = None) -> str:
    """The Python that defines the macro STEPS as the command NAME (ENGINE 7.6)."""
    lines = [_header(name), "from rig import macros", "", "macros.define("]
    lines += [f"    {_literal(name)},", "    ["]
    for number, step in enumerate(steps, 1):
        try:
            if isinstance(step, Key):
                lines.append(f"        macros.Key({_literal(step.key)}),")
                continue
            parts = [_literal(step.name)]
            if step.args:
                parts.append(_literal(step.args))
            if step.extend:
                parts.append("extend=True")
            lines.append(f"        macros.Step({', '.join(parts)}),")
        except Unwritable as exc:
            what = step.name if isinstance(step, Step) else step.key
            raise Unwritable(f"Step {number} ({what}): {exc}") from None
    lines.append("    ],")
    if key:
        lines.append(f"    key={_literal(key)},")
    lines.append(")")
    return "\n".join(lines) + "\n"


def merge_into(source: str, name: str, block: str) -> str:
    """SOURCE, an init file, with BLOCK as its definition of the macro NAME:
    in place of the one that `macro.save` wrote before, or at the end."""
    lines = source.split("\n")
    header = _header(name)
    if header in lines:
        start = lines.index(header)
        end = next((i for i in range(start, len(lines)) if lines[i] == ")"), None)
        if end is not None:
            lines[start : end + 1] = block.rstrip("\n").split("\n")
            return "\n".join(lines)
    body = source if not source or source.endswith("\n") else source + "\n"
    return body + ("\n" if body else "") + block
