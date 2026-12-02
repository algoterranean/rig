"""A language server's process and its pipes (doc/LSP.md 3.1, L2).  A debug
adapter that speaks on its standard streams is run the same way
(doc/DEBUG.md 5.1).

`ed.spawn` is not used: it joins standard error to standard output and
decodes both as text, and a frame is counted in bytes.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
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
# Bytes that may wait to be written.  A server that has this much unread has
# stopped reading, and is killed.
MAX_UNWRITTEN = 64 * 1024 * 1024


class Transport:
    """One program, spoken to in frames."""

    def __init__(
        self,
        editor: Editor,
        name: str,
        argv: list[str],
        cwd: Path,
        *,
        on_message: Callable[[Any], None],
        on_log: Callable[[str], None],
        on_exit: Callable[[Transport], None],
        kind: str = "language server",
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.editor = editor
        self.name = name
        # What the program is, for the names of its tasks and for messages.
        self.kind = kind
        self.env = env
        self.argv = argv
        self.cwd = cwd
        self.on_message = on_message
        self.on_log = on_log
        self.on_exit = on_exit
        self.pid: int | None = None
        self.returncode: int | None = None
        # Why it could not be started, or why it was given up.
        self.error: str | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._done = asyncio.Event()
        self._unsent: list[bytes] = []
        self._kill = False

    @property
    def running(self) -> bool:
        return not self._done.is_set()

    def start(self) -> None:
        self.editor.start_task(
            self._serve(), name=f"{self.kind} {self.name}", owner="rig.lsp.transport"
        )

    def send(self, message: Any) -> None:
        """Send MESSAGE as one frame.  Before the program has started it is kept."""
        data = framing.encode(message)
        process = self._process
        if process is None:
            if self.running:
                self._unsent.append(data)
            return
        stdin = process.stdin
        if stdin is None or stdin.is_closing():
            return
        with contextlib.suppress(OSError, RuntimeError):
            stdin.write(data)
            if stdin.transport.get_write_buffer_size() > MAX_UNWRITTEN:
                self.error = "it stopped reading what it was sent"
                self.kill()

    def close_input(self) -> None:
        process = self._process
        if process is not None and process.stdin is not None:
            with contextlib.suppress(OSError, RuntimeError):
                process.stdin.close()

    def kill(self) -> None:
        if self._process is None:
            self._kill = True
        elif self.running:
            _signal(self._process, _SIGKILL, group=True)

    async def wait(self) -> int:
        await self._done.wait()
        return self.returncode if self.returncode is not None else -1

    # -- the tasks that look after it ---------------------------------------------------

    async def _serve(self) -> None:
        editor = self.editor
        log: Any = None
        try:
            try:
                process = await asyncio.create_subprocess_exec(
                    *self.argv,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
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
            if self._kill:
                _signal(process, _SIGKILL, group=True)
            assert process.stdin is not None and process.stdout is not None
            for data in self._unsent:
                with contextlib.suppress(OSError, RuntimeError):
                    process.stdin.write(data)
            self._unsent.clear()
            log = editor.start_task(
                self._errors(process),
                name=f"{self.kind} {self.name} log",
                owner="rig.lsp.transport",
            )
            decoder = framing.Decoder()
            try:
                while True:
                    data = await process.stdout.read(CHUNK)
                    if not data:
                        break
                    try:
                        messages = decoder.feed(data)
                    except framing.FramingError as exc:
                        self._deliver(exc.messages)
                        self.error = f"it sent what is not a message ({exc})"
                        _signal(process, _SIGKILL, group=True)
                        break
                    self._deliver(messages)
                self.returncode = await process.wait()
                # Its last words, which say why it went, are wanted before
                # anyone is told that it has gone.
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(0.5):
                        await asyncio.shield(log.task)
            except BaseException:
                # The task was cancelled, or the engine is stopping: take the program with it.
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

    async def _errors(self, process: asyncio.subprocess.Process) -> None:
        """What the program writes to standard error is its log."""
        assert process.stderr is not None
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while True:
            data = await process.stderr.read(CHUNK)
            if not data:
                break
            text = decoder.decode(data)
            if text:
                self.editor.guard(f"keeping the log of {self.name}", self.on_log, text)
