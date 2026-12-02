"""The program that stands between the engine and a Jupyter kernel
(doc/NOTEBOOKS.md section 8).

The engine starts this file with a Python that has `jupyter_client`, in the
notebook's directory, with the kernel specification as JSON in its one
argument.  It starts the kernel and then exchanges one JSON object for each
line: operations on standard input, events on standard output.

This file imports nothing from `rig`: it runs in whatever Python has
`jupyter_client`, which need not have the editor.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import json
import os
import queue
import sys
import threading
from typing import Any, cast

# How long a kernel has to answer after it is started, in seconds.
READY_SECONDS = 60.0
# How long it waits before it asks a kernel again whether it is there.
KNOCK_SECONDS = 0.25
# How long one wait for a message of the kernel lasts before it is begun again.
POLL_SECONDS = 0.1
# The exit status when `jupyter_client` cannot be imported: the engine then
# tries the next Python that it knows.
NO_CLIENT = 3
# The messages of a kernel that are the outputs of a cell.
OUTPUTS = frozenset(
    ("stream", "execute_result", "display_data", "update_display_data", "error", "clear_output")
)
# How much of what the kernel wrote to its own output is kept to say why it died.
LOG_KEPT = 4000


class Wire:
    """The events that go to the engine.  Nothing else writes to that pipe:
    what the kernel prints to its own standard output arrives here as text
    and leaves as `log` events."""

    def __init__(self) -> None:
        self._out = os.dup(1)
        self._lock = threading.Lock()
        self.log = ""
        read_end, write_end = os.pipe()
        os.dup2(write_end, 1)
        os.dup2(write_end, 2)
        os.close(write_end)
        threading.Thread(target=self._copy, args=(read_end,), daemon=True).start()

    def send(self, event: str, **fields: Any) -> None:
        data = (json.dumps({"ev": event, **fields}) + "\n").encode("utf-8")
        with self._lock:
            while data:
                try:
                    data = data[os.write(self._out, data) :]
                except OSError:
                    return  # the engine has gone

    def _copy(self, read_end: int) -> None:
        while True:
            try:
                data = os.read(read_end, 65536)
            except OSError:
                return
            if not data:
                return
            text = data.decode("utf-8", errors="replace")
            self.log = (self.log + text)[-LOG_KEPT:]
            self.send("log", text=text)


class Helper:
    def __init__(self, spec: dict[str, Any], wire: Wire) -> None:
        self.spec = spec
        self.wire = wire
        self.manager: Any = None
        self.client: Any = None
        self.ready = False
        self.alive = False
        self.runs: dict[str, str] = {}  # the kernel's message id -> the engine's id
        self.pending: dict[str, dict[str, Any]] = {}  # the engine's id -> what has arrived
        # The questions about a place in a cell that have no answer yet: the
        # kernel's message id -> (the engine's id, the event that answers it).
        self.asks: dict[str, tuple[str, str]] = {}
        # Readiness: the requests sent since the kernel was started, the
        # answer to one of them, and whether its outputs can be heard yet.
        self.knocks: set[str] = set()
        self.info: dict[str, Any] | None = None
        self.hearing = False
        self.tasks: list[asyncio.Task[Any]] = []

    # -- the kernel -------------------------------------------------------------------------

    def _manager(self) -> Any:
        kernelspecs: Any = importlib.import_module("jupyter_client.kernelspec")
        managers: Any = importlib.import_module("jupyter_client.manager")
        spec = self.spec

        def get_kernel_spec(_self: Any, kernel_name: str, **_more: Any) -> Any:
            # The specification is the one that the engine chose, as it gave it.
            return kernelspecs.KernelSpec(
                resource_dir=spec.get("dir", ""),
                argv=spec["argv"],
                env=spec.get("env") or {},
                display_name=spec.get("display_name", kernel_name),
                language=spec.get("language", ""),
                interrupt_mode=spec.get("interrupt_mode", "signal"),
                metadata=spec.get("metadata") or {},
            )

        one: Any = type(
            "OneSpec", (kernelspecs.KernelSpecManager,), {"get_kernel_spec": get_kernel_spec}
        )
        return managers.AsyncKernelManager(
            kernel_name=spec.get("name", "kernel"), kernel_spec_manager=one()
        )

    async def start(self) -> None:
        self.wire.send("status", state="starting")
        try:
            self.manager = self._manager()
            await self.manager.start_kernel(cwd=os.getcwd())
            self._started()
            self.client = self.manager.client()
            self.client.start_channels()
        except Exception as error:
            self._died(f"the kernel could not be started: {error}")
            return
        self.alive = True
        self.tasks = [
            asyncio.ensure_future(self._pump(self.client.get_iopub_msg, self._iopub)),
            asyncio.ensure_future(self._pump(self.client.get_shell_msg, self._shell)),
            asyncio.ensure_future(self._pump(self.client.get_stdin_msg, self._stdin)),
            asyncio.ensure_future(self._watch()),
        ]
        self._knock()

    def _pid(self) -> Any:
        return getattr(getattr(self.manager, "provisioner", None), "pid", None)

    def _started(self) -> None:
        """Say which process the kernel is, as soon as there is one.  The
        engine ends that process if this helper is killed, and it may be
        killed before the kernel has answered."""
        self.wire.send("started", pid=self._pid())

    def _knock(self) -> None:
        """Ask the kernel who it is until it is ready.  It is ready when it
        has answered and a message about one of these requests has come on
        the channel that outputs come on.  That channel drops what is sent
        before it is connected, so a run that was started on the answer
        alone could lose its outputs and never be seen to end."""
        self.ready = self.hearing = False
        self.info = None
        self.knocks = set()
        self.tasks.append(asyncio.ensure_future(self._knocking()))

    async def _knocking(self) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + READY_SECONDS
        while not self.ready and self.alive:
            if loop.time() > end:
                self._died(f"the kernel did not answer in {READY_SECONDS:.0f} seconds")
                return
            self.knocks.add(self.client.kernel_info())
            await asyncio.sleep(KNOCK_SECONDS)

    async def _pump(self, get: Any, handle: Any) -> None:
        """Pass each message of one channel to HANDLE.

        The wait for a message has a limit, and is then begun again.  A
        request is sent through another handle on the channel's socket, and
        a send can take the wake-up for a message that has just arrived.  A
        wait with no limit then never ends, though the message is there: a
        run that was started the moment the kernel was ready was not seen
        to end, about one time in four.  Beginning the wait again looks at
        the socket itself."""
        while True:
            try:
                message = await get(timeout=POLL_SECONDS)
            except asyncio.CancelledError:
                raise
            except queue.Empty:
                continue
            except Exception:
                await asyncio.sleep(0.1)
                continue
            try:
                handle(message)
            except Exception as error:  # one bad message must not end the helper
                self.wire.send("log", text=f"helper: {type(error).__name__}: {error}\n")

    async def _watch(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            if self.alive and not await self.manager.is_alive():
                self._died("the kernel stopped")

    def _died(self, reason: str) -> None:
        self.alive = self.ready = False
        self._abort()
        last = self.wire.log.strip().rsplit("\n", 1)[-1].strip()
        self.wire.send("status", state="dead")
        self.wire.send("died", reason=f"{reason} ({last})" if last else reason)

    def _abort(self) -> None:
        """End every run that has not ended: its kernel will not answer."""
        for run in list(self.pending):
            self.wire.send("done", id=run, status="aborted", count=None)
        self.pending.clear()
        self.runs.clear()
        for ask, event in self.asks.values():
            self.wire.send(event, id=ask, status="aborted")
        self.asks.clear()

    # -- what the kernel says ---------------------------------------------------------------

    def _run_of(self, message: dict[str, Any]) -> str | None:
        return self.runs.get(_parent(message))

    def _iopub(self, message: dict[str, Any]) -> None:
        kind = message["header"]["msg_type"]
        content: dict[str, Any] = message.get("content") or {}
        run = self._run_of(message)
        if not self.ready and _parent(message) in self.knocks:
            self.hearing = True
            self._maybe_ready()
        if kind == "status":
            state: Any = content.get("execution_state")
            if run is not None and state == "idle" and run in self.pending:
                self.pending[run]["idle"] = True
                self._maybe_done(run)
            if self.ready and state in ("busy", "idle"):
                self.wire.send("status", state=state)
        elif kind in OUTPUTS and run is not None:
            self.wire.send("output", id=run, type=kind, content=content)

    def _shell(self, message: dict[str, Any]) -> None:
        kind = message["header"]["msg_type"]
        content: dict[str, Any] = message.get("content") or {}
        if kind == "kernel_info_reply":
            if not self.ready and _parent(message) in self.knocks:
                self.info = content
                self._maybe_ready()
        elif kind == "complete_reply":
            ask = self.asks.pop(_parent(message), None)
            if ask is not None:
                metadata: dict[str, Any] = content.get("metadata") or {}
                self.wire.send(
                    ask[1],
                    id=ask[0],
                    status=content.get("status", "ok"),
                    matches=content.get("matches") or [],
                    start=content.get("cursor_start"),
                    end=content.get("cursor_end"),
                    # What each match is (a function, a module), where the kernel says.
                    types=metadata.get("_jupyter_types_experimental") or [],
                )
        elif kind == "inspect_reply":
            ask = self.asks.pop(_parent(message), None)
            if ask is not None:
                data: dict[str, Any] = content.get("data") or {}
                self.wire.send(
                    ask[1],
                    id=ask[0],
                    status=content.get("status", "ok"),
                    found=bool(content.get("found")),
                    text=str(data.get("text/plain") or ""),
                )
        elif kind == "execute_reply":
            run = self._run_of(message)
            if run is not None and run in self.pending:
                self.pending[run].update(
                    reply=True,
                    status=content.get("status", "ok"),
                    count=content.get("execution_count"),
                )
                self._maybe_done(run)

    def _maybe_ready(self) -> None:
        if self.ready or not self.alive or self.info is None or not self.hearing:
            return
        self.ready = True
        # What it wrote while it started says nothing of why it stops later.
        self.wire.log = ""
        self.wire.send("ready", info=self.info.get("language_info") or {}, pid=self._pid())
        self.wire.send("status", state="idle")

    def _maybe_done(self, run: str) -> None:
        """A run has ended when the kernel has answered it and has said that
        it is idle again: every output of the run is before both."""
        state = self.pending[run]
        if state.get("reply") and state.get("idle"):
            del self.pending[run]
            # The engine drops what comes for a run that has ended, so the
            # kernel's name for the run is not needed any more.
            for message in [message for message, ended in self.runs.items() if ended == run]:
                del self.runs[message]
            self.wire.send("done", id=run, status=state["status"], count=state["count"])

    def _stdin(self, message: dict[str, Any]) -> None:
        if message["header"]["msg_type"] == "input_request":
            content: dict[str, Any] = message.get("content") or {}
            self.wire.send(
                "input_request",
                prompt=content.get("prompt", ""),
                password=bool(content.get("password")),
            )

    # -- what the engine asks ---------------------------------------------------------------

    async def obey(self, request: dict[str, Any]) -> bool:
        """Do what REQUEST asks.  Returns False when the helper is to end."""
        op = request.get("op")
        if op == "execute":
            run = str(request.get("id", ""))
            if not self.alive:
                self.wire.send("done", id=run, status="aborted", count=None)
                return True
            self.pending[run] = {}
            message = self.client.execute(str(request.get("code", "")), allow_stdin=True)
            self.runs[message] = run
        elif op in ("complete", "inspect"):
            ask = str(request.get("id", ""))
            event = "completions" if op == "complete" else "inspection"
            if not (self.alive and self.ready):
                self.wire.send(event, id=ask, status="aborted")
                return True
            code, place = str(request.get("code", "")), int(request.get("pos") or 0)
            if op == "complete":
                message = self.client.complete(code, place)
            else:
                message = self.client.inspect(code, place)
            self.asks[message] = (ask, event)
        elif op == "input":
            if self.alive:
                self.client.input(str(request.get("value", "")))
        elif op == "interrupt":
            if self.alive:
                with contextlib.suppress(Exception):
                    await self.manager.interrupt_kernel()
        elif op == "restart":
            await self._restart()
        elif op == "shutdown":
            return False
        return True

    async def _restart(self) -> None:
        self.wire.send("status", state="starting")
        self.alive = self.ready = False
        self._abort()
        if self.client is None:
            await self.start()  # it was never started: start it now
            return
        try:
            await self.manager.restart_kernel(now=True)
        except Exception as error:
            self._died(f"the kernel could not be started again: {error}")
            return
        self._started()
        self.alive = True
        self._knock()

    async def stop(self, *, now: bool) -> None:
        for task in self.tasks:
            task.cancel()
        if self.client is not None:
            with contextlib.suppress(Exception):
                self.client.stop_channels()
        if self.manager is not None:
            with contextlib.suppress(Exception):
                await self.manager.shutdown_kernel(now=now)


def _parent(message: dict[str, Any]) -> str:
    """The id of the request that MESSAGE is about, or ""."""
    header: dict[str, Any] = message.get("parent_header") or {}
    return str(header.get("msg_id", ""))


async def serve(spec: dict[str, Any], wire: Wire) -> int:
    loop = asyncio.get_running_loop()
    requests: asyncio.Queue[bytes | None] = asyncio.Queue()

    def read() -> None:
        # The input is read on a thread, because a pipe cannot be awaited on
        # Windows.  It is read with `os.read`: a thread that waits inside
        # `sys.stdin` when the program ends makes Python abort.
        rest = b""
        while True:
            try:
                data = os.read(0, 65536)
            except OSError:
                data = b""
            if not data:
                break
            *lines, rest = (rest + data).split(b"\n")
            for line in lines:
                loop.call_soon_threadsafe(requests.put_nowait, line)
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(requests.put_nowait, None)

    threading.Thread(target=read, daemon=True).start()
    helper = Helper(spec, wire)
    await helper.start()
    asked = False
    while True:
        line = await requests.get()
        if line is None:
            break  # the engine closed the pipe, or is gone
        try:
            request: Any = json.loads(line)
        except ValueError:
            continue
        if isinstance(request, dict) and not await helper.obey(cast("dict[str, Any]", request)):
            asked = True
            break
    # Asked to, the kernel is given time to end by itself.  With the engine
    # gone there is nobody to wait.
    await helper.stop(now=not asked)
    return 0


def main(argv: list[str]) -> int:
    wire = Wire()
    try:
        spec = json.loads(argv[1])
    except (IndexError, ValueError):
        wire.send("died", reason="the helper was given no kernel specification")
        return 2
    try:
        importlib.import_module("jupyter_client")
    except ImportError:
        wire.send("died", reason=f"{sys.executable} does not have jupyter_client")
        return NO_CLIENT
    return asyncio.run(serve(spec, wire))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
