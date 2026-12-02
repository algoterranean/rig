"""A debug adapter that is spoken to on a port (doc/DEBUG.md 5.1): one that
is started here and then listens, or one that is listening already because
the program to attach to started it.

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
CONNECT_TIMEOUT = 10.0  # seconds that an adapter that was started is given to listen
ATTACH_TIMEOUT = 3.0  # seconds that one that should be listening already is tried for
CONNECT_EVERY = 0.05
HOST = "127.0.0.1"


def free_port() -> int:
    """A port of this machine that nothing listens on now."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((HOST, 0))
        return int(probe.getsockname()[1])


class SocketTransport:
    """One program that is spoken to in frames over a port.  With an ARGV
    it is started first, and it ends with the connection.  With none it is
    running already, at HOST, and it is left running."""

    def __init__(
        self,
        editor: Editor,
        name: str,
        argv: list[str] | None,
        cwd: Path,
        *,
        port: int,
        host: str = HOST,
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
        self.host = host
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
        self._kill = True
        if self._process is not None and self.running:
            _signal(self._process, _SIGKILL, group=True)
        # With no process of its own, closing the connection is all that ends it.
        self.close_input()

    async def wait(self) -> int:
        await self._done.wait()
        return self.returncode if self.returncode is not None else -1

    # -- the tasks that look after it ---------------------------------------------------

    async def _connect(
        self, process: asyncio.subprocess.Process | None
    ) -> tuple[asyncio.StreamReader, asyncio.StreamWriter] | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + (CONNECT_TIMEOUT if process is not None else ATTACH_TIMEOUT)
        while (process is None or process.returncode is None) and not self._kill:
            try:
                return await asyncio.open_connection(self.host, self.port)
            except OSError as exc:
                if loop.time() > deadline:
                    if process is None:
                        self.error = f"nothing answers at {self.host}:{self.port} ({exc})"
                    break
                await asyncio.sleep(CONNECT_EVERY)
        return None

    async def _converse(self, reader: asyncio.StreamReader) -> None:
        """Read messages until the other end has no more to say."""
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

    async def _serve(self) -> None:
        editor = self.editor
        process: asyncio.subprocess.Process | None = None
        log: Any = None
        try:
            if self.argv is not None:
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
                    if process is not None and process.returncode is None and not self._kill:
                        self.error = f"it did not listen on port {self.port}"
                else:
                    reader, self._writer = found
                    for data in self._unsent:
                        self._writer.write(data)
                    self._unsent.clear()
                    await self._converse(reader)
                    self.close_input()
                if process is None:
                    self.returncode = 0 if self.error is None else 1
                else:
                    # It has nothing more to say, so it has nothing more to do.
                    _signal(process, _SIGKILL, group=True)
                    self.returncode = await process.wait()
                    with contextlib.suppress(TimeoutError):
                        async with asyncio.timeout(0.5):
                            await asyncio.shield(log.task)
            except BaseException:
                self.close_input()
                if process is not None:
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
