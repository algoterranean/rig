"""A debug adapter that listens on a port (doc/DEBUG.md 5.1).

It has the interface of `rig.lsp.transport.Transport`, which runs an adapter
that speaks on its standard streams.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import socket
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.lsp import framing
from rig.proc import (
    _GROUP,  # pyright: ignore[reportPrivateUsage]
    _SIGKILL,  # pyright: ignore[reportPrivateUsage]
    _environment,  # pyright: ignore[reportPrivateUsage]
    _signal,  # pyright: ignore[reportPrivateUsage]
)

if TYPE_CHECKING:
    from rig.editor import Editor

CHUNK = 65536
CONNECT_TIMEOUT = 10.0  # seconds that the adapter is given to listen
CONNECT_EVERY = 0.05
HOST = "127.0.0.1"


def free_port() -> int:
    """A port of this machine that nothing listens on now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((HOST, 0))
        return int(probe.getsockname()[1])


class SocketTransport:
    """One program that is started and then spoken to in frames over a port."""

    def __init__(
        self,
        editor: Editor,
        name: str,
        argv: list[str],
        cwd: Path,
        *,
        port: int,
        on_message: Callable[[Any], None],
        on_log: Callable[[str], None],
        on_exit: Callable[[Any], None],
        kind: str = "debug adapter",
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.editor = editor
        self.name = name
        self.argv = argv
        self.cwd = cwd
        self.port = port
        self.on_message = on_message
        self.on_log = on_log
        self.on_exit = on_exit
        self.kind = kind
        self.env = env
        self.pid: int | None = None
        self.returncode: int | None = None
        self.error: str | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._done = asyncio.Event()
        self._unsent: list[bytes] = []
        self._kill = False

    @property
    def running(self) -> bool:
        return not self._done.is_set()

    def start(self) -> None:
        self.editor.start_task(
            self._serve(), name=f"{self.kind} {self.name}", owner="rig.dap.connection"
        )

    def send(self, message: Any) -> None:
        data = framing.encode(message)
        writer = self._writer
        if writer is None:
            if self.running:
                self._unsent.append(data)
            return
        if not writer.is_closing():
            with contextlib.suppress(OSError, RuntimeError):
                writer.write(data)

    def close_input(self) -> None:
        if self._writer is not None:
            with contextlib.suppress(OSError, RuntimeError):
                self._writer.close()

    def kill(self) -> None:
        if self._process is None:
            self._kill = True
        elif self.running:
            _signal(self._process, _SIGKILL, group=True)

    async def wait(self) -> int:
        await self._done.wait()
        return self.returncode if self.returncode is not None else -1

    # -- the tasks that look after it ---------------------------------------------------

    async def _connect(
        self, process: asyncio.subprocess.Process
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + CONNECT_TIMEOUT
        while process.returncode is None and not self._kill:
            try:
                return await asyncio.open_connection(HOST, self.port)
            except OSError:
                if loop.time() > deadline:
                    break
                await asyncio.sleep(CONNECT_EVERY)
        return None

    async def _serve(self) -> None:
        editor = self.editor
        try:
            try:
                process = await asyncio.create_subprocess_exec(
                    *self.argv,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                    cwd=self.cwd,
                    env=_environment(self.env),
                    **_GROUP,
                )
            except (OSError, ValueError) as exc:
                self.error = f"could not run {self.argv[0]}: {exc}"
                self.returncode = 127
                return
            self._process = process
            self.pid = process.pid
            log = editor.start_task(
                self._log(process),
                name=f"{self.kind} {self.name} log",
                owner="rig.dap.connection",
            )
            try:
                found = await self._connect(process)
                if found is None:
                    if process.returncode is None and not self._kill:
                        self.error = f"it did not listen on port {self.port}"
                    _signal(process, _SIGKILL, group=True)
                else:
                    reader, self._writer = found
                    for data in self._unsent:
                        self._writer.write(data)
                    self._unsent.clear()
                    decoder = framing.Decoder()
                    while True:
                        try:
                            data = await reader.read(CHUNK)
                        except OSError:
                            break
                        if not data:
                            break
                        try:
                            messages = decoder.feed(data)
                        except framing.FramingError as exc:
                            self._deliver(exc.messages)
                            self.error = f"it sent what is not a message ({exc})"
                            break
                        self._deliver(messages)
                    # It has nothing more to say, so it has nothing more to do.
                    self.close_input()
                    _signal(process, _SIGKILL, group=True)
                self.returncode = await process.wait()
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(0.5):
                        await asyncio.shield(log.task)
            except BaseException:
                _signal(process, _SIGKILL, group=True)
                with contextlib.suppress(BaseException):
                    self.returncode = await asyncio.shield(process.wait())
                raise
        finally:
            if self.returncode is None:
                self.returncode = -1
            self._done.set()
            editor.guard(f"when the {self.kind} {self.name} exited", self.on_exit, self)
            editor.update_frames()

    def _deliver(self, messages: list[Any]) -> None:
        for message in messages:
            self.editor.guard(
                f"handling a message of the {self.kind} {self.name}", self.on_message, message
            )

    async def _log(self, process: asyncio.subprocess.Process) -> None:
        assert process.stdout is not None
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while True:
            data = await process.stdout.read(CHUNK)
            if not data:
                break
            text = decoder.decode(data)
            if text:
                self.editor.guard(f"keeping the log of {self.name}", self.on_log, text)
