"""Dispatch (ENGINE 7.1, 8.1): keys to commands, command tasks, the lane, cancellation."""

from __future__ import annotations

import _thread
import asyncio
import inspect
import threading
import time
import weakref
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig import commands as commands_module
from rig import keys as keys_module
from rig import macros
from rig import preview as preview_module
from rig.commands import Ask, Command, KeyName, KeyText, Prefix, PrefixArg, RawPrefix
from rig.debug import status as debug_status
from rig.errors import NoFrame, Quit, ReadOnly, RigError, RpcError
from rig.hooks import post_command, pre_command
from rig.keymap import Keymap, global_map
from rig.modes import Mode
from rig.text import buffer as buffer_module
from rig.text import undo

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.window import Frame, View

INTERRUPT_FALLBACK = 0.2  # seconds before a command that never awaits is interrupted
SWALLOW_QUIT = 0.3  # a C-g key this soon after a cancel belongs to that cancel


class Dispatcher:
    """Input from every frame, handled in order; foreground commands one at a time."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self.lane = asyncio.Lock()
        self._queue: (
            asyncio.Queue[tuple[int, Frame, str, Any, asyncio.Future[Any] | None]] | None
        ) = None
        self._epoch = 0  # bumped by a cancel: input queued before it is discarded
        # What commands that gave up the lane are waiting for.
        self._answers: set[asyncio.Future[Any]] = set()
        self._holder: asyncio.Task[Any] | None = None  # the task that holds the lane
        self._running = 0  # commands begun and not finished, including ones waiting for input
        self._taking = False
        self._swallow_until = 0.0
        # Fallback interrupt state, shared with the reader thread.
        self._interrupt_seq = 0
        self._interrupt_handled = 0
        self.want_interrupt = False
        self.worker: asyncio.Task[None] | None = None
        # Set while the debugger is handing the editor to the other loop:
        # input is set aside for that loop instead of being started here.
        self.parked = False
        self._set_aside: list[tuple[int, Frame, str, Any, asyncio.Future[Any] | None]] = []
        # The macro that is being recorded, if one is (ENGINE 7.6).
        self.recorder: macros.Recorder | None = None
        # The tasks whose command was `repeat`: it leaves the frame's entry as it was.
        self._repeated: weakref.WeakSet[asyncio.Task[Any]] = weakref.WeakSet()

    def start(self) -> None:
        loop = self.editor.loop
        assert loop is not None
        self.lane = asyncio.Lock()
        self._queue = asyncio.Queue()
        self.worker = loop.create_task(self._worker())
        self.editor.keep_task(self.worker)

    def put(self, frame: Frame, kind: str, value: Any) -> None:
        if self._queue is not None:
            self._queue.put_nowait((self._epoch, frame, kind, value, None))

    def take_pending(self) -> list[Any]:
        """Remove and return the input that has not been started (the debugger's hand-over)."""
        items: list[Any] = list(self._set_aside)
        self._set_aside = []
        while self._queue is not None and not self._queue.empty():
            items.append(self._queue.get_nowait())
        return items

    def give(self, items: list[Any]) -> None:
        """Queue input that another dispatcher set aside."""
        if self._queue is not None:
            for _, frame, kind, value, future in items:
                self._queue.put_nowait((self._epoch, frame, kind, value, future))

    @property
    def busy(self) -> bool:
        queued = self._queue is not None and not self._queue.empty() and not self.parked
        return queued or self._taking or self._holder is not None

    # -- the lane -----------------------------------------------------------

    async def wait[T](self, future: asyncio.Future[T]) -> T:
        """Await the user's answer, giving up the lane meanwhile.

        The keys that answer can then run their own commands.  Once the answer
        has arrived, the waiting command takes the lane back ahead of any input
        typed after it, so keys still apply in the order they were typed.
        """
        task = asyncio.current_task()
        held = task is not None and self._holder is task
        if held:
            self._holder = None
            self._answers.add(future)
            self.lane.release()
        # A step of a macro does not hold the lane: `macro.run` does, and it
        # runs the next step while this one waits (ENGINE 7.6).
        player = macros.playing.get() if not held and task is not None else None
        if player is not None and task is not None and player.active:
            player.park(task, future)
        else:
            player = None
        try:
            return await future
        finally:
            if player is not None and task is not None:
                player.unpark(task)
            if held:
                await self.lane.acquire()
                self._holder = task
                self._answers.discard(future)

    async def _worker(self) -> None:
        assert self._queue is not None
        while True:
            epoch, frame, kind, value, future = await self._queue.get()
            if self.parked:
                self._set_aside.append((epoch, frame, kind, value, future))
                continue
            self._taking = True
            try:
                await self.lane.acquire()
                while any(answer.done() for answer in self._answers):
                    # A command has its answer and is about to resume: it goes first.
                    self.lane.release()
                    await asyncio.sleep(0)
                    await self.lane.acquire()
                started = False
                try:
                    if self.parked:
                        # The command ahead of this input ended the pause: the
                        # input belongs to whichever loop serves next.
                        self._set_aside.append((epoch, frame, kind, value, future))
                    elif epoch != self._epoch:
                        # Typed ahead of a command that was then cancelled.
                        if future is not None and not future.done():
                            future.set_exception(Quit("cancelled"))
                    else:
                        started = await self._begin(frame, kind, value, future)
                except Exception as exc:
                    self.editor.report_exception(f"handling {kind} {value!r}", exc)
                    if future is not None and not future.done():
                        future.set_exception(exc)
                if not started:
                    self.lane.release()
                    self.editor.update_frames()
            finally:
                self._taking = False

    @staticmethod
    def _view_of(frame: Frame, event: Any) -> View | None:
        """The view that a mouse event or a drop names, if the frame has it."""
        if not isinstance(event, dict):
            return None
        found: Any = cast(dict[str, Any], event).get("view")
        return frame.views.get(found) if isinstance(found, int) else None

    async def _begin(
        self,
        frame: Frame,
        kind: str,
        value: Any,
        future: asyncio.Future[Any] | None,
        over: View | None = None,
    ) -> bool:
        """Turn one input event into a command.  True if a task now holds the
        lane.  OVER is the view a mouse key was pressed in."""
        if frame.id not in self.editor.frames:
            return False
        if kind in ("mouse", "drop"):
            frame.last_event = value
        if kind == "key":
            key = str(value)
            if key == "C-g" and time.monotonic() < self._swallow_until:
                return False
            if frame.key_waiters:
                frame.key_waiters.pop(0).set_result(key)
                recorder = self.recorder
                if recorder is not None and recorder.frame is frame:
                    recorder.add(macros.Key(key))
                return False
            if (
                frame.key_menu is not None
                and "mouse-" not in key
                and frame.focus.id not in frame.minibuffers
            ):
                # A key menu is open, and its keys come first (doc/KEYMENUS.md).
                picked = self.editor.key_menus.feed(frame, key)
                if not isinstance(picked, tuple):
                    if picked is None:
                        frame.transient = None  # the keys of a count are over, as after any key
                        return False
                else:
                    frame.transient = None
                    command, item = picked
                    return self._launch(frame, command, key=key, args=item.args)
            found = self._resolve(frame, key, over)
            if found is None:
                return False
            command, extend = found
            return self._launch(frame, command, key=key, extend=extend, pointer="mouse-" in key)
        if kind == "mouse":
            # A mouse key is looked up in the keymaps of the view the mouse
            # is over, which need not be the one with the keyboard.
            return await self._begin(frame, "key", value["key"], None, self._view_of(frame, value))
        if (
            kind == "text"
            and frame.key_menu is not None
            and not frame.key_waiters
            and frame.focus.id not in frame.minibuffers
        ):
            # Text that an input method committed is the open key menu's, as
            # a key is: one character is that key, and more is no key of it.
            typed = keys_module.from_text(str(value))
            if typed is not None:
                return await self._begin(frame, "key", typed, future)
            if self.editor.key_menus.feed_text(frame, str(value)) is None:
                frame.transient = None
                return False
        names = {"text": "insert_text", "paste": "paste", "drop": "drop"}
        if kind in names:
            # A mode may take these itself: in a terminal they go to the
            # program.  What is typed or pasted is the focused view's, and
            # what is dropped is for the view it was dropped on.
            target = self._view_of(frame, value) if kind == "drop" else None
            mode = (target or frame.focus).buffer.mode
            if isinstance(mode, Mode):
                names |= type(mode).input_commands
            command = commands_module.lookup(names[kind])
            if command is None:
                return False
            args = (value,) if kind == "text" else (value["text"],) if kind == "paste" else ()
            return self._launch(frame, command, args=args, pointer=kind == "drop")
        if kind == "call":
            name, args = value
            command = commands_module.lookup(name)
            if command is None:
                raise RpcError(f"no such command: {name}")
            return self._launch(frame, command, args=tuple(args), future=future)
        return False

    def _launch(
        self,
        frame: Frame,
        command: Command,
        *,
        key: str | None = None,
        args: tuple[Any, ...] = (),
        extend: bool = False,
        future: asyncio.Future[Any] | None = None,
        pointer: bool = False,
    ) -> bool:
        loop = self.editor.loop
        assert loop is not None
        origin = "pointer" if pointer else "input"
        coro = self._run(frame, command, key, args, extend, future, not command.background, origin)
        if command.background:
            info = self.editor.start_task(coro, name=command.name, frame=frame)
            info.task.add_done_callback(lambda done: self._ended(done, frame, future, False))
            return False
        task = loop.create_task(coro)
        self._holder = task
        self.editor.keep_task(task)
        task.add_done_callback(lambda done: self._ended(done, frame, future, True))
        return True

    def _ended(
        self,
        task: asyncio.Task[Any],
        frame: Frame,
        future: asyncio.Future[Any] | None,
        foreground: bool,
    ) -> None:
        """What is owed when a command's task is over, however it ended.

        `_run` sees to all of it in the ordinary case, and this finds nothing
        to do.  But a task cancelled before its first step (C-g's interrupt,
        landing just after the launch) never runs a line of `_run`, its
        `finally` included: the lane would stay taken, and every command after
        it would wait for ever.
        """
        if future is not None and not future.done():
            future.set_exception(Quit("cancelled"))
        if foreground and self._holder is task:
            self._holder = None
            self.lane.release()
            if frame.id in self.editor.frames:
                # As any cancelled command: a count typed for it does not
                # pass to the next one.
                self._quit(frame)
            self.editor.update_frames()

    # -- keys ---------------------------------------------------------------

    def active_keymaps(self, frame: Frame, view: View | None = None) -> list[Keymap]:
        """The keymaps consulted for a key, in order (ENGINE 7.2)."""
        view = view or frame.focus
        buffer = view.buffer
        maps: list[Keymap] = []
        if frame.transient is not None:
            maps.append(frame.transient)
        popup = frame.popup
        if popup is not None and isinstance(popup.keymap, Keymap) and popup.live(view):
            # A list at the cursor has the keys that move through it (TYPING 3.5).
            maps.append(popup.keymap)
        if view.preview:
            # The text is not what is seen: the keys are the document's first.
            maps.append(preview_module.keymap)
        pos = view.cursor.pos
        spans = [s for layer in buffer.layers for s in layer.at(pos) if s.get("keymap")]
        spans.sort(key=lambda s: -s.priority)
        maps.extend(s.get("keymap") for s in spans if isinstance(s.get("keymap"), Keymap))
        for mode in reversed([*self.editor.global_modes, *buffer.minor_modes]):
            if isinstance(mode, Mode):
                maps.extend(type(mode).keymaps())
        debug_keys = self.editor.debugger.keymap
        if debug_keys is not None and debug_status.stepping(self.editor):
            maps.append(debug_keys)  # stepping keys, in every buffer while paused
        if isinstance(buffer.keymap, Keymap):
            maps.append(buffer.keymap)
        if isinstance(buffer.mode, Mode):
            maps.extend(type(buffer.mode).keymaps())
        maps.append(global_map)
        return maps

    def _lookup(self, maps: list[Keymap], keys: list[str]) -> str | Keymap | None:
        for keymap in maps:
            found = keymap.lookup(keys)
            if found is not None:
                return found
            if keymap.catch_all is not None and len(keys) == 1:
                key = keys[0]
                if "mouse-" not in key and "s" not in keys_module.split(key)[0]:
                    return keymap.catch_all
        return None

    def _resolve(
        self, frame: Frame, key: str, view: View | None = None
    ) -> tuple[Command, bool] | None:
        """Feed KEY to the frame's pending sequence.  A command when it
        completes one.  The keymaps are those of VIEW, or of the focused view."""
        frame.pending_keys.append(key)
        pending = frame.pending_keys
        maps = self.active_keymaps(frame, view)
        frame.transient = None
        binding = self._lookup(maps, pending)
        extend = False
        if binding is None and len(pending) == 1:
            mods, base = keys_module.split(key)
            if "S" in mods and len(base) > 1:
                # A shifted motion key with no binding of its own extends the selection.
                plain = "".join(f"{m}-" for m in mods if m != "S") + base
                binding = self._lookup(maps, [plain])
                extend = isinstance(binding, str)
            if binding is None and keys_module.text_of(key) is not None:
                binding = next((m.default for m in maps if m.default), None)
        if isinstance(binding, Keymap):
            frame.show_keys(keys_module.describe(pending) + "-", delay=True)
            return None
        described = keys_module.describe(pending)
        frame.pending_keys = []
        frame.clear_keys()
        if binding is None:
            frame.prefix = None
            if "mouse-" not in key:  # an unbound mouse event is not worth a message
                self.editor.message(f"{described} is undefined", frame=frame)
            return None
        command = commands_module.lookup(binding)
        if command is None:
            frame.prefix = None
            self.editor.message(f"{described} runs {binding}, which is not defined", frame=frame)
            return None
        return command, extend

    # -- running ------------------------------------------------------------

    async def _run(
        self,
        frame: Frame,
        command: Command,
        key: str | None,
        args: tuple[Any, ...],
        extend: bool,
        future: asyncio.Future[Any] | None,
        foreground: bool,
        origin: str,
    ) -> None:
        self._running += 1
        try:
            result = await self.invoke(
                frame, command, key=key, args=args, extend=extend, origin=origin
            )
            if future is not None and not future.done():
                future.set_result(result)
        except BaseException as exc:
            if future is not None and not future.done():
                future.set_exception(exc if isinstance(exc, Exception) else Quit("cancelled"))
            if not isinstance(exc, Exception):
                raise
        finally:
            self._running -= 1
            task = asyncio.current_task()
            if foreground and self._holder is task:
                self._holder = None
                self.lane.release()
            self.editor.update_frames()

    async def invoke(
        self,
        frame: Frame,
        command: Command,
        *,
        key: str | None = None,
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
        extend: bool = False,
        origin: str = "",
    ) -> Any:
        """Run COMMAND for FRAME: context, arguments, hooks, undo, selections.

        ORIGIN says what started it: "input" (a key, text, a frontend's call),
        "pointer" (a mouse key or a drop), "replay" (a macro's step), or
        nothing for a command that another command called.  Only a command
        with an origin has a step (ENGINE 7.6).
        """
        from rig import editor as editor_module

        editor = self.editor
        view = frame.focus
        buffer = view.buffer
        prefix = frame.prefix
        if not command.prefix:
            # Taken by this command.  Left in place it would also apply to the
            # keys that answer a prompt the command opens.
            frame.prefix = None
        last = frame.last_command
        # One run of a macro, or one `repeat`, is one undo step: its commands
        # share an invocation.
        joined = macros.group.get()
        # Typing is undone a run of characters at a time, not one by one.
        continues = (
            command.amalgamate
            and last is not None
            and last[0] == command.name
            and frame.typing_run[0] == (view.id, buffer.tick)
            and frame.typing_run[1] < int(editor.options.typing_undo_limit)
        )
        if continues:
            invocation = joined or frame.typing_run[2]
            frame.typing_run = (frame.typing_run[0], frame.typing_run[1] + 1, invocation)
        else:
            invocation = joined or undo.new_invocation()
            frame.typing_run = ((view.id, buffer.tick), 1, invocation)
        # The macro being recorded takes the commands that input started in its frame.
        recorder = self.recorder if origin in ("input", "pointer") else None
        if recorder is not None and (recorder.frame is not frame or command.prefix):
            recorder = None
        step: macros.Step | None = None
        marked: Any = None
        tokens = (
            undo.invocation.set(invocation),
            editor_module.frame_var.set(frame),
            editor_module.pins_var.set((view, frame.window, buffer)),
            # From a window that shows a document in place of the text, the
            # text is not changed: nobody would see it happen (PREVIEW P8).
            buffer_module.looked_at.set((buffer, preview_module.REFUSAL) if view.preview else None),
        )
        before = (view.selections.ranges(), view.selections.primary_index)
        tick = buffer.tick
        was_extending = view.selections.extending
        if extend:
            view.selections.extending = True
        result: Any = None
        try:
            await pre_command.arun(command)
            # Positional arguments go to the parameters after the selection, by name.
            plain = [p.name for p in command.params if not p.is_selection]
            if len(args) > len(plain):
                raise RigError(f"{command.name} takes at most {len(plain)} arguments")
            resolved = dict(zip(plain, args, strict=False))
            resolved.update(kwargs or {})
            kept = dict(resolved)
            if recorder is not None:
                recorder.asking += 1  # the answers are recorded, not the keys that give them
            try:
                asked = await self._arguments(command, frame, prefix, key, (), resolved)
            finally:
                if recorder is not None:
                    recorder.asking -= 1
            resolved.update(asked)
            if origin and not command.prefix:
                # A prefix's value is part of the step only if a prefix was typed.
                specs = {p.name: p.spec for p in command.params}
                kept.update(
                    (name, value)
                    for name, value in asked.items()
                    if prefix is not None
                    or not (isinstance(specs[name], Prefix) or specs[name] is RawPrefix)
                )
                step = macros.Step(command.name, kept, extend)
            if recorder is not None and step is not None:
                if origin == "pointer":
                    recorder.pointer = True  # it acts where the pointer was: left out
                else:
                    recorder.add(step)
                    marked = macros.recorded.set(step)
            if command.per_selection:
                name = next(p.name for p in command.params if p.is_selection)
                for selection in list(view.selections):
                    if selection.head.buffer is not view.buffer:
                        break
                    result = command.fn(**{name: selection, **resolved})
                    if inspect.isawaitable(result):
                        result = await result
            else:
                result = command.fn(**resolved)
                if inspect.isawaitable(result):
                    result = await result
            await post_command.arun(command)
        except Quit:
            self._quit(frame)
            self._failed(command, "cancelled", recorder, step)
        except asyncio.CancelledError:
            task = asyncio.current_task()
            if task is not None:
                task.uncancel()
            self._quit(frame)
            self._failed(command, "cancelled", recorder, step)
        except RigError as exc:
            if isinstance(exc, ReadOnly) and view.buffer is buffer and view.preview:
                # A command that was refused part of the way through leaves
                # the cursors of the text, which is not seen, where they were.
                view.selections.set(*before)
            editor.message(str(exc), kind="error", frame=frame)
            self._failed(command, str(exc), recorder, step)
        except Exception as exc:
            editor.report_exception(f"in {command.name}", exc, frame=frame, keep=True)
            self._failed(command, f"{type(exc).__name__}: {exc}", recorder, step)
        finally:
            if marked is not None:
                macros.recorded.reset(marked)
            for token, var in zip(
                tokens,
                (
                    undo.invocation,
                    editor_module.frame_var,
                    editor_module.pins_var,
                    buffer_module.looked_at,
                ),
                strict=True,
            ):
                var.reset(token)  # pyright: ignore[reportArgumentType]
            if extend and view.selections.extending:
                view.selections.extending = was_extending
            self._finish(frame, command, view, before, tick, invocation, args)
            if step is not None:
                task = asyncio.current_task()
                if task is not None and task in self._repeated:
                    self._repeated.discard(task)  # `repeat` ran: what it repeats stays
                elif continues and frame.repeatable:
                    frame.repeatable.append(step)  # a run of typing is repeated whole
                    frame.repeat_times = 1
                else:
                    frame.repeatable, frame.repeat_times = [step], 1
        return result

    def _failed(
        self,
        command: Command,
        reason: str,
        recorder: macros.Recorder | None,
        step: macros.Step | None,
    ) -> None:
        """COMMAND raised or was cancelled: a macro that is running stops, and
        one that is being recorded loses the command (ENGINE 7.6)."""
        if recorder is not None and step is not None and not command.background:
            recorder.drop(step)
        player = macros.playing.get()
        if player is not None and player.active:
            player.fail(command.name, reason)

    # -- repeating and recording (ENGINE 7.6) ---------------------------------

    async def repeat(self, frame: Frame, prefix: PrefixArg | None = None) -> None:
        """Run the frame's last command again.  PREFIX replaces the prefix
        argument it had, or is how many times a run of typing is typed again."""
        steps = list(frame.repeatable)
        if not steps:
            raise RigError("Nothing to repeat")
        task = asyncio.current_task()
        if task is not None:
            self._repeated.add(task)  # the command that this is does not become the entry
        times = frame.repeat_times
        if prefix is not None:
            if len(steps) > 1:
                times = max(0, prefix.value)
            else:
                steps = [self._with_prefix(steps[0], prefix)]
        token = macros.group.set(macros.group.get() or undo.new_invocation())
        try:
            for _ in range(times):
                for step in steps:
                    command = commands_module.lookup(step.name)
                    if command is None:
                        raise RigError(f"no such command: {step.name}")
                    await self.invoke(frame, command, kwargs=dict(step.args), extend=step.extend)
        finally:
            macros.group.reset(token)
            if frame.id in self.editor.frames:
                # A question in the command's body was answered by commands
                # of their own: they are not what the next `repeat` repeats.
                frame.repeatable, frame.repeat_times = steps, times

    @staticmethod
    def _with_prefix(step: macros.Step, prefix: PrefixArg) -> macros.Step:
        command = commands_module.lookup(step.name)
        args = dict(step.args)
        for param in command.params if command is not None else ():
            if isinstance(param.spec, Prefix):
                args[param.name] = prefix.value
            elif param.spec is RawPrefix:
                args[param.name] = prefix
        return macros.Step(step.name, args, step.extend)

    def start_recording(self, frame: Frame) -> None:
        if self.recorder is not None:
            raise RigError("A macro is being recorded already")
        self.recorder = macros.Recorder(frame)

    def stop_recording(self) -> macros.Recorder | None:
        """End the recording and return it.  The command that ends it is not
        part of it."""
        recorder, self.recorder = self.recorder, None
        if recorder is not None:
            recorder.drop(macros.recorded.get())
        return recorder

    def _quit(self, frame: Frame) -> None:
        frame.prefix = None
        frame.pending_keys = []
        frame.transient = None
        self.editor.message("Quit", frame=frame)

    def _finish(
        self,
        frame: Frame,
        command: Command,
        view: View,
        before: tuple[list[tuple[int, int]], int],
        tick: int,
        invocation: int,
        args: tuple[Any, ...],
    ) -> None:
        if frame.owns(view):  # on screen, or put away with its project by this command
            buffer = view.buffer
            view.selections.normalize()
            if buffer.tick != tick:
                group = buffer.undo.last
                if group is not None and group.invocation == invocation:
                    if group.before is None:
                        group.before = before
                    group.after = (view.selections.ranges(), view.selections.primary_index)
                frame.typing_run = (
                    (view.id, buffer.tick),
                    frame.typing_run[1],
                    frame.typing_run[2],
                )
        if not command.prefix:
            frame.prefix = None
            frame.clear_keys()
            frame.last_command = (command.name, args)
        focused = frame.focus
        if focused.id in frame.views:
            focused.reveal()
        store = self.editor.undo_store
        if store is not None:
            store.settle()  # the selections of what the command changed are recorded now

    async def _arguments(
        self,
        command: Command,
        frame: Frame,
        prefix: PrefixArg | None,
        key: str | None,
        args: tuple[Any, ...],
        given: dict[str, Any],
    ) -> dict[str, Any]:
        """Values for the parameters that were not supplied (ENGINE 7.1)."""
        values: dict[str, Any] = {}
        positional = [p for p in command.params if not p.is_selection]
        for index, param in enumerate(positional):
            if index < len(args) or param.name in given:
                continue
            spec = param.spec
            if isinstance(spec, Prefix):
                values[param.name] = prefix.value if prefix is not None else spec.default
            elif spec is RawPrefix:
                values[param.name] = prefix
            elif spec is KeyText:
                values[param.name] = keys_module.text_of(key or "") or ""
            elif spec is KeyName:
                values[param.name] = key or ""
            elif isinstance(spec, Ask):
                values[param.name] = await self._ask(spec, param.convert)
            elif param.required:
                raise RigError(f"{command.name} needs a value for {param.name}")
        return values

    async def _ask(self, ask: Ask, convert: Any) -> Any:
        from rig import completion

        completer = {
            "file": completion.files_completer,
            "buffer": completion.buffers_completer,
            "command": completion.commands_completer,
        }.get(ask.kind)
        if ask.kind == "char":
            return await self._ask_char(ask.prompt)
        if ask.kind == "choice":
            choices = ask.choices() if callable(ask.choices) else ask.choices
            completer = completion.choices(choices)
        initial = ask.initial
        if ask.kind == "file" and not initial:
            # A file name starts where the project is, not where the engine
            # happened to be started (WORKSPACE 4.3).
            frame = self.editor.frame
            root = frame.workspace.root if frame is not None else None
            if root is not None:
                home = str(Path.home())
                initial = str(root) + "/"
                if initial.startswith(home + "/"):
                    initial = "~" + initial[len(home) :]
        text = await self.editor.minibuffer.read(
            ask.prompt,
            completer=completer,
            history=ask.history,
            initial=initial,
            submit_selects=ask.kind in ("buffer", "command", "choice"),
        )
        if ask.kind == "file" and not text.strip():
            raise RigError("No file name given")
        if ask.kind == "file" or convert is Path:
            return Path(text).expanduser()
        if ask.kind == "integer" or convert is int:
            try:
                return int(text)
            except ValueError:
                raise RigError(f"not a number: {text}") from None
        return text

    async def _ask_char(self, prompt: str) -> str:
        """The character of the next key.  C-g and Escape cancel."""
        frame = self.editor.frame
        if frame is None:
            raise NoFrame("nothing is attached to ask")
        frame.show_keys(prompt)
        try:
            key = await self.editor.read_key()
        finally:
            frame.clear_keys()
        if key in ("C-g", "<escape>"):
            raise Quit("cancelled")
        text = keys_module.text_of(key)
        if text is None or len(text) != 1:
            raise RigError(f"{keys_module.describe([key])} is not a character")
        return text

    async def call(self, frame: Frame, name: str, args: list[Any] | tuple[Any, ...] = ()) -> Any:
        """Run the command NAME as if a key had invoked it, and return its result.

        From inside a running command it runs at once, as part of that command.
        Otherwise it takes its turn in the lane behind any input already queued.
        """
        command = commands_module.lookup(name)
        if command is None:
            raise RpcError(f"no such command: {name}")
        task = asyncio.current_task()
        if task is not None and (self._holder is task or macros.replaying()):
            return await self.invoke(frame, command, args=tuple(args))
        loop = asyncio.get_running_loop()
        future: asyncio.Future[Any] = loop.create_future()
        assert self._queue is not None
        self._queue.put_nowait((self._epoch, frame, "call", (name, list(args)), future))
        return await future

    # -- cancelling (ENGINE 3) ----------------------------------------------

    def cancel_foreground(self) -> bool:
        """Cancel the foreground command, if one holds the lane.  True if it did."""
        task = self._holder
        if task is None or task.done():
            return False
        task.cancel()
        self._swallow_until = time.monotonic() + SWALLOW_QUIT
        self._epoch += 1  # whatever was typed ahead of the cancel is dropped
        return True

    def interrupt_from_thread(self) -> None:
        """Called on a reader thread when `input.interrupt` arrives."""
        loop = self.editor.loop
        if loop is None:
            return
        self._interrupt_seq += 1
        seq = self._interrupt_seq
        try:
            loop.call_soon_threadsafe(self._interrupt_on_loop, seq)
        except RuntimeError:
            return
        timer = threading.Timer(INTERRUPT_FALLBACK, self._interrupt_fallback, [seq])
        timer.daemon = True
        timer.start()

    def _interrupt_on_loop(self, seq: int) -> None:
        self._interrupt_handled = seq
        self.cancel_foreground()

    def _interrupt_fallback(self, seq: int) -> None:
        # The loop has not picked up the request: something is computing without
        # awaiting.  Raise in the main thread; the handler there decides whether
        # that something is a command (Editor._on_sigint).
        if self._interrupt_handled < seq and self._interrupt_seq == seq:
            self.want_interrupt = True
            _thread.interrupt_main()

    def in_foreground_command(self) -> bool:
        """True if the code now running on the loop thread is the lane's holder."""
        try:
            if self._holder is None:
                return False
            # A macro's step runs for the holder, in a task of its own.
            return asyncio.current_task() is self._holder or macros.replaying()
        except RuntimeError:
            return False
