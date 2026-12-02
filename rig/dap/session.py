"""A session (doc/DEBUG.md 5.3): one adapter and the one program that it
debugs, from its start until the program ends or the session is stopped.

Nothing here shows anything.  What a session has to show is told to its
`Hooks`, which `rig/debug/sessions.py` gives it.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.dap import model
from rig.dap.adapters import Adapter
from rig.dap.client import KIND, Client, DapError
from rig.dap.connection import free_port
from rig.dap.launch import Launch
from rig.dap.lines import Shown
from rig.dap.model import Frame, Scope, Thread, Variable, VariablePath
from rig.lsp.shape import as_dict, as_list
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.editor import Editor, TaskInfo
    from rig.proc import Process

START_TIMEOUT = 60.0  # seconds that an adapter is given to start the program
STOP_TIMEOUT = 2.0
OUTPUT_TIMEOUT = 2.0  # seconds that the debuggee's last output is waited for
STACK_LEVELS = 200  # frames of a stack that are asked for

# What a debugger command is called in the protocol.
RESUMES = {"continue": "continue", "next": "next", "step": "stepIn", "out": "stepOut"}


@dataclass(frozen=True)
class SourceBreakpoint:
    """A breakpoint as a buffer has it: the line, and what limits it."""

    line: int
    condition: str | None = None
    hits: str | None = None


@dataclass(frozen=True)
class Placed:
    """What the adapter did with a breakpoint."""

    verified: bool
    message: str = ""
    line: int = 0  # the line that it was put on, if the adapter says


class Hooks:
    """What a session tells the interface.  Each does nothing here."""

    def changed(self, session: Session) -> None:
        """The state, or what is stopped, is not what it was."""

    def stopped(self, session: Session) -> None:
        """The program has stopped, and its stack has been fetched."""

    def output(self, session: Session, category: str, text: str) -> None:
        """The program, or the adapter about the program, wrote TEXT."""

    def ended(self, session: Session) -> None:
        """The session is over."""

    def breakpoints(self, session: Session) -> dict[str, list[SourceBreakpoint]]:
        """The breakpoints to send, by the path of the file."""
        return {}

    def placed(self, session: Session, path: str) -> None:
        """The adapter has said what it did with the breakpoints of PATH."""

    def terminal(
        self, session: Session, argv: list[str], cwd: str, env: Mapping[str, str]
    ) -> Callable[[], None]:
        """Run ARGV, the debuggee, on a terminal of the editor.  What is
        returned stops the program, and is called when the session ends."""
        raise DapError("There is no terminal to run the program in")


@provisional("0.1")
class Session:
    """One program under one adapter."""

    def __init__(
        self,
        editor: Editor,
        launch: Launch,
        adapter: Adapter,
        argv: list[str] | None,
        root: Path,
        hooks: Hooks,
    ) -> None:
        """ARGV is the adapter's command line.  It is None when the program
        to attach to speaks the protocol on its own port (`Adapter.connects`)."""
        self.editor = editor
        self.launch = launch  # with whole paths
        self.adapter = adapter
        self.root = root
        self.hooks = hooks
        self.name = launch.name
        port = 0
        host = "127.0.0.1"
        if argv is None:
            port, host = launch.port, launch.host or host
        elif adapter.listens:
            port = free_port()
            argv = [arg.replace("{port}", str(port)) for arg in argv]
        self.client = Client(
            editor,
            adapter.name,
            argv,
            root,
            port=port,
            host=host,
            on_event=self._on_event,
            on_request=self._on_request,
            on_exit=self._on_exit,
        )
        # "starting", "running", "paused" or "ended".
        self.state = "starting"
        self.capabilities: dict[str, Any] = {}
        self.failure = ""  # why it ended, if it did not end as it should
        self.exit_code: int | None = None
        self.task: TaskInfo | None = None
        # The debuggee, when the client runs it on pipes.
        self.process: Process | None = None
        # What is stopped.
        self.reason = ""
        # True from a stop until its threads, stack and variables have been
        # asked for: the program is paused, and not all of it is shown yet.
        self.fetching = False
        self.threads: list[Thread] = []
        self.thread: int | None = None
        self.frames: list[Frame] = []
        self.selected = 0
        self.scopes: list[Scope] = []
        self.children: dict[VariablePath, list[Variable]] = {}
        # What the user unfolded, and the scopes that they folded.  These
        # last from one stop to the next.
        self.unfolded: set[VariablePath] = set()
        self.folded: set[VariablePath] = set()
        # Breakpoints: what was last sent for each file, and the answers.
        self._sent: dict[str, list[SourceBreakpoint]] = {}
        self.placed: dict[str, dict[int, Placed]] = {}
        self._unsupported_said: set[str] = set()
        self._breakpoints = asyncio.Lock()
        self._initialized = asyncio.Event()
        self._configured = False
        # A breakpoint changed before the adapter had been configured.
        self._changed_early = False
        # Stops the debuggee's terminal, when the debuggee runs on one.
        self._stop_terminal: Callable[[], None] | None = None
        self._ended = asyncio.Event()
        self._finished = asyncio.Event()
        # Goes up whenever the program stops or runs on, so that what was
        # being fetched for an earlier stop is given up.
        self._epoch = 0
        # Goes up whenever the stack or a frame's variables are asked for.
        self._fetches = 0

    def __repr__(self) -> str:
        return f"<Session {self.name} ({self.adapter.name}): {self.state}>"

    # -- what it is ---------------------------------------------------------------------

    @property
    def paused(self) -> bool:
        return self.state == "paused"

    @property
    def ended(self) -> bool:
        return self.state == "ended"

    @property
    def frame(self) -> Frame | None:
        """The chosen frame of the stopped program."""
        if self.paused and 0 <= self.selected < len(self.frames):
            return self.frames[self.selected]
        return None

    @property
    def stop_number(self) -> int:
        """A number that is another one whenever the program stops or runs
        on.  What the adapter said of one stop, such as the reference of a
        variable, means nothing at another."""
        return self._epoch

    def can(self, capability: str) -> bool:
        return self.capabilities.get(capability) is True

    def shown(self) -> Shown:
        """What `*debug*` shows of the session."""
        if self.paused:
            title = f"{self.name} ({self.adapter.name}) is paused: {self.reason}"
        else:
            title = f"{self.name} ({self.adapter.name}) is {self.state}"
        if not self.paused:
            return Shown(title)
        return Shown(
            title,
            self.threads,
            self.thread,
            self.frames,
            self.selected,
            self.scopes,
            self.children,
            self._open(),
        )

    def _open(self) -> set[VariablePath]:
        """The paths that are unfolded: the user's, and the scopes that are
        cheap to fetch and that the user did not fold."""
        found = set(self.unfolded)
        for scope in self.scopes:
            path = (scope.name,)
            if not scope.expensive and path not in self.folded:
                found.add(path)
        return found

    def _set_state(self, state: str) -> None:
        if self.state == "ended":
            return
        self.state = state
        if self.task is not None:
            self.task.progress = state
        self.hooks.changed(self)
        self.editor.update_frames()

    # -- its life -----------------------------------------------------------------------

    def start(self) -> None:
        self.task = self.editor.start_task(
            self._run(), name=f"debug {self.name}", owner="rig.dap.session"
        )
        self.task.progress = self.state

    async def _run(self) -> None:
        client = self.client
        launching: asyncio.Task[Any] | None = None
        try:
            try:
                client.start()
                self.capabilities = await client.request(
                    "initialize",
                    {
                        "clientID": "rig",
                        "clientName": "Rig",
                        "adapterID": self.adapter.name,
                        "linesStartAt1": True,
                        "columnsStartAt1": True,
                        "pathFormat": "path",
                        "supportsVariableType": True,
                        "supportsRunInTerminalRequest": True,
                    },
                    timeout=START_TIMEOUT,
                )
                arguments = {**self.adapter.launch_arguments(self.launch), **self.launch.extra}
                # Some adapters answer this only once they have been configured,
                # so it is not waited for yet.
                launching = asyncio.get_running_loop().create_task(
                    client.request(self.launch.request, arguments, timeout=START_TIMEOUT)
                )
                # Its failure is read below if the session gets that far, and here
                # in any case, so that one that is never awaited is not reported.
                launching.add_done_callback(lambda task: task.cancelled() or task.exception())
                waits = [
                    asyncio.ensure_future(self._initialized.wait()),
                    asyncio.ensure_future(self._ended.wait()),
                ]
                try:
                    await asyncio.wait([launching, *waits], return_when=asyncio.FIRST_COMPLETED)
                    if launching.done() and launching.exception() is None:
                        # It was launched before it said that it can be configured.
                        await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for wait in waits:
                        wait.cancel()
                if launching.done() and launching.exception() is not None:
                    await launching  # raises what the adapter said
                if self._initialized.is_set() and not self._ended.is_set():
                    await self._configure()
                    await launching
                    if self.state == "starting":
                        self._set_state("running")
                await self._ended.wait()
                if client.running:
                    with contextlib.suppress(DapError):
                        await client.request("disconnect", self._disconnect(), timeout=STOP_TIMEOUT)
            except DapError as exc:
                if not self._ended.is_set():
                    self.failure = str(exc)
            await self._last_output()
        finally:
            if launching is not None and not launching.done():
                launching.cancel()
            self._ended.set()
            client.kill()
            self._end_debuggee()
            self.state = "ended"
            if self.task is not None:
                self.task.progress = "ended"
            self._finished.set()
            self.editor.guard("ending a debugging session", self.hooks.ended, self)
            self.editor.update_frames()

    async def _last_output(self) -> None:
        """Wait for the debuggee on pipes to have been read to its end.  The
        adapter and the debuggee speak on separate pipes, so the adapter can
        say that the program has ended before the program's last output has
        been read."""
        process = self.process
        if process is None or not process.running:
            return
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(OUTPUT_TIMEOUT):
                await process.wait()

    def _end_debuggee(self) -> None:
        """Stop the debuggee that the client itself runs.  The adapter stops
        it when it is asked to, and this is for when it does not or cannot.
        A program that the session was attached to is not the client's."""
        if self.process is not None:
            self.process.kill()
        stop, self._stop_terminal = self._stop_terminal, None
        if stop is not None:
            self.editor.guard("stopping the terminal of a debugged program", stop)

    def _disconnect(self) -> dict[str, Any]:
        # A program that the session started ends with it.  One that it was
        # attached to carries on.
        return {"restart": False, "terminateDebuggee": self.launch.request == "launch"}

    async def _configure(self) -> None:
        await self.send_breakpoints()
        filters = [
            str(as_dict(found).get("filter"))
            for found in as_list(self.capabilities.get("exceptionBreakpointFilters"))
            if as_dict(found).get("default") is True
        ]
        if "exceptionBreakpointFilters" in self.capabilities:
            await self.client.request("setExceptionBreakpoints", {"filters": filters})
        # A breakpoint that was set or removed while the adapter was
        # answering the above is not in what it was sent.  It is sent before
        # the program is let run.  From here on a change is sent as it is made.
        while self._changed_early:
            self._changed_early = False
            await self.send_breakpoints()
        self._configured = True
        if self.can("supportsConfigurationDoneRequest"):
            await self.client.request("configurationDone")

    async def stop(self) -> None:
        """End the session, and the program if the session started it."""
        if self._finished.is_set():
            return
        if self.client.running and not self._ended.is_set():
            with contextlib.suppress(DapError):
                await self.client.request("disconnect", self._disconnect(), timeout=STOP_TIMEOUT)
        self._ended.set()
        self.client.kill()
        self._end_debuggee()  # it is not waited for: the user has ended it
        await self._finished.wait()

    async def wait(self) -> None:
        await self._finished.wait()

    def _on_exit(self, client: Client) -> None:
        if not self._ended.is_set():
            # It went without saying that the program had ended.
            if self.exit_code is None:
                self.failure = f"{client.name} stopped: {client.failure}"
            self._ended.set()

    # -- what the adapter says ----------------------------------------------------------

    def _background(self, coro: Any, what: str) -> None:
        self.editor.start_task(
            coro, name=f"{KIND} {self.adapter.name} {what}", owner="rig.dap.session"
        )

    def _on_event(self, event: str, body: dict[str, Any]) -> None:
        if event == "initialized":
            self._initialized.set()
        elif event == "stopped":
            self._epoch += 1
            self._background(self._stopped(body, self._epoch), "stopped")
        elif event == "continued":
            if self.paused:
                self._runs_on()
        elif event == "output":
            category = str(body.get("category") or "console")
            text: Any = body.get("output")
            if isinstance(text, str) and text and category != "telemetry":
                self.hooks.output(self, category, text)
        elif event == "exited":
            code: Any = body.get("exitCode")
            self.exit_code = code if isinstance(code, int) else None
        elif event == "terminated":
            self._ended.set()
        elif event == "breakpoint":
            self._breakpoint_event(as_dict(body.get("breakpoint")))
        elif event == "capabilities":
            self.capabilities.update(as_dict(body.get("capabilities")))

    def _on_request(self, command: str, arguments: dict[str, Any]) -> Any:
        if command == "runInTerminal":
            return self._run_debuggee(arguments)
        raise DapError(f"Rig does not do {command}")

    def _run_debuggee(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """Run the command line that the adapter gives for the debuggee
        (doc/DEBUG.md 8)."""
        argv = [str(arg) for arg in as_list(arguments.get("args"))]
        if not argv:
            raise DapError("No command line was given for the program")
        cwd = str(arguments.get("cwd") or self.launch.cwd or self.root)
        # A variable whose value is null is one to take away, which the
        # programs that are run here cannot be asked for: it is left as it is.
        env = {
            str(name): str(value)
            for name, value in as_dict(arguments.get("env")).items()
            if value is not None
        }
        if self.launch.console == "terminal":
            self._stop_terminal = self.hooks.terminal(self, argv, cwd, env)
            return {}
        self.process = self.editor.spawn(
            argv,
            on_output=lambda text: self.hooks.output(self, "stdout", text),
            cwd=cwd,
            env=env,
            input=True,
            name=f"debuggee {self.name}",
        )
        return {}

    def write_input(self, text: str) -> None:
        """Send TEXT to the standard input of the program."""
        if self.process is None or not self.process.running:
            raise DapError(
                f"{self.name} takes no input here: its adapter runs it, or it runs in a terminal"
            )
        self.process.write(text)

    def close_input(self) -> None:
        if self.process is None or not self.process.running:
            raise DapError(f"{self.name} takes no input here")
        self.process.close_input()

    # -- stopping and going on ----------------------------------------------------------

    async def _stopped(self, body: dict[str, Any], epoch: int) -> None:
        reason = str(body.get("description") or body.get("reason") or "stopped")
        text: Any = body.get("text")
        if isinstance(text, str) and text and text not in reason:
            reason += f": {text}"
        # The program has stopped whatever can be found out about where.  It
        # is paused from now, so that it can be stepped and let go on even
        # if the adapter fails to say what its threads or variables are.
        stopped: Any = body.get("threadId")
        if isinstance(stopped, int):
            self.thread = stopped
        self.reason = reason
        self.selected = 0
        self.frames, self.scopes, self.children = [], [], {}
        self.state = "paused"
        self.fetching = True
        if self.task is not None:
            self.task.progress = "paused"
        self.hooks.changed(self)
        problem: DapError | None = None
        try:
            threads = model.threads(await self.client.request("threads"))
            if epoch != self._epoch:
                return
            self.threads = threads
            known = {thread.id for thread in threads}
            if self.thread not in known and threads and not isinstance(stopped, int):
                self.thread = threads[0].id
            await self._fetch_stack(epoch)
        except DapError as exc:
            problem = exc
        if epoch != self._epoch or self._ended.is_set():
            return
        self.fetching = False
        if problem is not None:
            self.editor.message(str(problem), kind="error")
        self.hooks.stopped(self)
        self.editor.update_frames()

    def _begin_fetch(self) -> int:
        """The number of a fetch that starts now.  A stop can be looked at
        while its details are still arriving, so two fetches of one stop can
        be under way: for the frame that was chosen first, and for the one
        chosen after it.  Only the newest may write what it finds."""
        self._fetches += 1
        return self._fetches

    def _newest(self, epoch: int, fetch: int) -> bool:
        return epoch == self._epoch and fetch == self._fetches

    async def _fetch_stack(self, epoch: int) -> None:
        fetch = self._begin_fetch()
        self.frames = []
        self.scopes = []
        self.children = {}
        if self.thread is None:
            return
        found = model.frames(
            await self.client.request(
                "stackTrace", {"threadId": self.thread, "startFrame": 0, "levels": STACK_LEVELS}
            )
        )
        if not self._newest(epoch, fetch):
            return
        self.frames = found
        self.selected = max(0, min(self.selected, len(found) - 1))
        await self._fetch_frame(epoch)

    async def _fetch_frame(self, epoch: int) -> None:
        """Fetch the scopes of the chosen frame, and the variables of what is unfolded."""
        fetch = self._begin_fetch()
        if not 0 <= self.selected < len(self.frames):
            self.scopes, self.children = [], {}
            return
        frame = self.frames[self.selected]
        scopes = model.scopes(await self.client.request("scopes", {"frameId": frame.id}))
        if not self._newest(epoch, fetch):
            return
        children: dict[VariablePath, list[Variable]] = {}
        self.scopes = scopes
        unfolded = self._open()
        try:
            for scope in scopes:
                if (scope.name,) in unfolded:
                    await self._fetch_children((scope.name,), scope.reference, children, unfolded)
                if not self._newest(epoch, fetch):
                    return
        finally:
            # What was fetched before a failure is still what there is to
            # show, unless another frame has been chosen since: then it is
            # the variables of a frame that is no longer the one on show.
            if self._newest(epoch, fetch):
                self.children = children

    async def _fetch_children(
        self,
        path: VariablePath,
        reference: int,
        into: dict[VariablePath, list[Variable]],
        unfolded: set[VariablePath],
    ) -> None:
        if reference == 0:
            into[path] = []
            return
        found = model.variables(
            await self.client.request("variables", {"variablesReference": reference})
        )
        into[path] = found
        for variable in found:
            below = (*path, variable.name)
            if variable.reference and below in unfolded:
                await self._fetch_children(below, variable.reference, into, unfolded)

    def _runs_on(self) -> None:
        """The program is running again: nothing of it is stopped."""
        self._epoch += 1
        self.frames, self.scopes, self.children = [], [], {}
        self._set_state("running")

    def _need_pause(self) -> None:
        if not self.paused:
            raise DapError(f"{self.name} is {self.state}, and not paused")

    async def resume(self, action: str) -> None:
        """Let the stopped program go on: `continue`, `next`, `step` or `out`."""
        self._need_pause()
        if self.thread is None:
            raise DapError(f"{self.name} has no thread to resume")
        # It is taken to be running from before the request is sent.  The
        # next stop can come with the answer, and what is fetched for that
        # stop must not be thrown away as if it were of the stop before.
        held = (self.frames, self.scopes, self.children, self.selected, self.reason)
        self._runs_on()
        epoch = self._epoch
        try:
            await self.client.request(RESUMES[action], {"threadId": self.thread})
        except DapError:
            if epoch == self._epoch and self.state == "running":
                # It did not go on: it is where it was.
                self.frames, self.scopes, self.children, self.selected, self.reason = held
                self.state = "paused"
                if self.task is not None:
                    self.task.progress = "paused"
                self.hooks.stopped(self)
            raise

    async def pause(self) -> None:
        """Stop the running program where it is."""
        if self.state != "running":
            raise DapError(f"{self.name} is {self.state}, and not running")
        thread = self.thread
        if thread is None:
            threads = model.threads(await self.client.request("threads"))
            thread = threads[0].id if threads else 0
        await self.client.request("pause", {"threadId": thread})

    async def select_frame(self, index: int) -> None:
        self._need_pause()
        if not self.frames:
            raise DapError(f"{self.name} has no stack to look at")
        self.selected = max(0, min(len(self.frames) - 1, index))
        await self._fetch_frame(self._epoch)
        self.hooks.stopped(self)

    async def select_thread(self, number: int) -> None:
        self._need_pause()
        if all(thread.id != number for thread in self.threads):
            raise DapError("There is no such thread")
        self.thread = number
        self.selected = 0
        await self._fetch_stack(self._epoch)
        self.hooks.stopped(self)

    async def toggle(self, path: VariablePath) -> None:
        """Unfold the scope or the variable at PATH, or fold it."""
        self._need_pause()
        scope = next((s for s in self.scopes if (s.name,) == path), None)
        if path in self._open():
            self.unfolded.discard(path)
            if scope is not None:
                self.folded.add(path)
        else:
            reference = scope.reference if scope is not None else self._reference(path)
            if scope is None and not reference:
                raise DapError("There is nothing under this to show")
            self.unfolded.add(path)
            self.folded.discard(path)
            if path not in self.children:
                await self._fetch_children(path, reference, self.children, self._open())
        self.hooks.changed(self)

    def _reference(self, path: VariablePath) -> int:
        for variable in self.children.get(path[:-1], []):
            if variable.name == path[-1]:
                return variable.reference
        return 0

    async def evaluate(self, expression: str) -> str:
        """Evaluate EXPRESSION in the chosen frame of the stopped program."""
        self._need_pause()
        arguments: dict[str, Any] = {"expression": expression, "context": "repl"}
        frame = self.frame
        if frame is not None:
            arguments["frameId"] = frame.id
        body = await self.client.request("evaluate", arguments)
        # What was evaluated may have changed what is on show.
        await self._fetch_frame(self._epoch)
        self.hooks.changed(self)
        return str(body.get("result", ""))

    async def set_variable(
        self, holder: int, name: str, value: str, stop: int | None = None
    ) -> str:
        """Give the variable NAME, which the scope or variable with the
        reference HOLDER holds, the value that the text VALUE stands for.
        STOP is the `stop_number` at which HOLDER was read: at another stop
        the reference is no longer that variable's, and nothing is set."""
        self._need_pause()
        if stop is not None and stop != self._epoch:
            raise DapError(f"{self.name} has moved on since {name} was shown: nothing was set")
        if not self.can("supportsSetVariable"):
            raise DapError(f"{self.adapter.name} cannot set a variable")
        body = await self.client.request(
            "setVariable", {"variablesReference": holder, "name": name, "value": value}
        )
        await self._fetch_frame(self._epoch)
        self.hooks.changed(self)
        return str(body.get("value", value))

    # -- breakpoints (doc/DEBUG.md 7) -----------------------------------------------------

    def breakpoints_changed(self) -> None:
        """A breakpoint was set, removed or moved: send what changed.  This
        may be called from the debug loop, where the adapter cannot be
        written to (doc/DEBUG.md 4.1): the sending waits for the main loop."""
        loop = self.editor.main_loop
        if loop is not None and not self._ended.is_set():
            loop.call_soon_threadsafe(self._send_soon)

    def _send_soon(self) -> None:
        if self._ended.is_set():
            return
        if self._configured:
            self._background(self._send_guarded(), "breakpoints")
        else:
            self._changed_early = True  # `_configure` sends it

    async def _send_guarded(self) -> None:
        try:
            await self.send_breakpoints()
        except DapError as exc:
            if not self._ended.is_set():
                self.editor.message(str(exc), kind="error")

    def _source_breakpoint(self, found: SourceBreakpoint) -> dict[str, Any]:
        sent: dict[str, Any] = {"line": found.line}
        for value, key, capability, what in (
            (found.condition, "condition", "supportsConditionalBreakpoints", "conditions"),
            (found.hits, "hitCondition", "supportsHitConditionalBreakpoints", "hit counts"),
        ):
            if not value:
                continue
            if self.can(capability):
                sent[key] = value
            elif what not in self._unsupported_said:
                self._unsupported_said.add(what)
                self.editor.message(
                    f"{self.adapter.name} does not support {what}: "
                    "such a breakpoint stops every time",
                    kind="warning",
                )
        return sent

    async def send_breakpoints(self) -> None:
        """Send the adapter the breakpoints of each file whose breakpoints
        are not what it was last sent."""
        async with self._breakpoints:
            wanted = self.hooks.breakpoints(self)
            for path in sorted({*wanted, *self._sent}):
                found = wanted.get(path, [])
                if found == self._sent.get(path, []):
                    continue
                body = await self.client.request(
                    "setBreakpoints",
                    {
                        "source": {"path": path, "name": os.path.basename(path)},
                        "breakpoints": [self._source_breakpoint(each) for each in found],
                        "sourceModified": False,
                    },
                )
                if found:
                    self._sent[path] = found
                else:
                    self._sent.pop(path, None)
                answers = as_list(body.get("breakpoints"))
                placed: dict[int, Placed] = {}
                for index, each in enumerate(found):
                    answer = as_dict(answers[index]) if index < len(answers) else {}
                    line: Any = answer.get("line")
                    placed[each.line] = Placed(
                        answer.get("verified") is not False,
                        str(answer.get("message") or ""),
                        line if isinstance(line, int) else 0,
                    )
                self.placed[path] = placed
                self.hooks.placed(self, path)

    def _breakpoint_event(self, changed: dict[str, Any]) -> None:
        """The adapter has changed its mind about one breakpoint, which it
        names by the line: one that waited for its code to be loaded, say."""
        path: Any = as_dict(changed.get("source")).get("path")
        line: Any = changed.get("line")
        if not isinstance(path, str) or not isinstance(line, int):
            return
        placed = self.placed.get(path)
        if placed is None:
            return
        # The adapter gives the line that it chose, which is the line that
        # was asked for unless it moved the breakpoint.
        asked = next((n for n, each in placed.items() if each.line == line or n == line), None)
        if asked is not None:
            placed[asked] = Placed(
                changed.get("verified") is not False, str(changed.get("message") or ""), line
            )
            self.hooks.placed(self, path)
