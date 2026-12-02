"""One running debug adapter (doc/DEBUG.md 5.2): the requests put to it, its
answers, its events, and what it asks of the client."""

from __future__ import annotations

import asyncio
import collections
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.dap.connection import SocketTransport
from rig.errors import RigError
from rig.lsp.client import append
from rig.lsp.shape import as_dict
from rig.lsp.transport import Transport
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.editor import Editor

KIND = "debug adapter"
LOG_BUFFER = "*debug log*"
LOG_LINES = 2000
LOG_WIDTH = 2000  # characters of one message that the log keeps


@provisional("0.1")
class DapError(RigError):
    """A debug adapter answered with an error, did not answer, or is not running."""


def request_message(seq: int, command: str, arguments: Any = None) -> dict[str, Any]:
    message: dict[str, Any] = {"seq": seq, "type": "request", "command": command}
    if arguments is not None:
        message["arguments"] = arguments
    return message


def response_message(
    seq: int, request: Mapping[str, Any], body: Any = None, error: str | None = None
) -> dict[str, Any]:
    """The answer to REQUEST, which the adapter made of the client."""
    message: dict[str, Any] = {
        "seq": seq,
        "type": "response",
        "request_seq": request.get("seq"),
        "command": request.get("command"),
        "success": error is None,
    }
    if error is not None:
        message["message"] = error
    elif body is not None:
        message["body"] = body
    return message


def error_text(response: Mapping[str, Any]) -> str:
    """What a response that is not a success says went wrong."""
    error = as_dict(as_dict(response.get("body")).get("error"))
    text: Any = error.get("format")
    if isinstance(text, str) and text:
        for name, value in as_dict(error.get("variables")).items():
            text = text.replace("{" + str(name) + "}", str(value))
        return text
    message: Any = response.get("message")
    return message if isinstance(message, str) and message else "an error"


class Client:
    """A debug adapter's process and the conversation with it."""

    def __init__(
        self,
        editor: Editor,
        name: str,
        argv: list[str] | None,
        cwd: Path,
        *,
        env: Mapping[str, str] | None = None,
        port: int = 0,
        host: str = "127.0.0.1",
        on_event: Callable[[str, dict[str, Any]], None],
        on_request: Callable[[str, dict[str, Any]], Any],
        on_exit: Callable[[Client], None],
    ) -> None:
        self.editor = editor
        self.name = name
        self.on_event = on_event
        self.on_request = on_request
        self.on_exit = on_exit
        self.log: collections.deque[str] = collections.deque(maxlen=LOG_LINES)
        self._partial_log: str = ""
        self._last_words: str = ""  # the last line that it wrote to standard error
        self._seq = 0
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        self.transport: Transport | SocketTransport
        # With a port the adapter is spoken to there: one that is started
        # with ARGV and then listens, or with no ARGV one that is listening
        # already.  With no port it is ARGV, and speaks on its standard streams.
        if port or argv is None:
            self.transport = SocketTransport(
                editor,
                name,
                argv,
                cwd,
                port=port,
                host=host,
                on_message=self._on_message,
                on_log=self._on_stderr,
                on_exit=self._on_exit,
                kind=KIND,
                env=env,
            )
        else:
            self.transport = Transport(
                editor,
                name,
                argv,
                cwd,
                on_message=self._on_message,
                on_log=self._on_stderr,
                on_exit=self._on_exit,
                kind=KIND,
                env=env,
            )

    @property
    def running(self) -> bool:
        return self.transport.running

    def start(self) -> None:
        argv = self.transport.argv
        if argv is None:
            assert isinstance(self.transport, SocketTransport)
            self.note(f"connecting to {self.transport.host}:{self.transport.port}")
        else:
            self.note(f"starting: {' '.join(argv)}")
        self.transport.start()

    def kill(self) -> None:
        self.transport.kill()

    async def wait(self) -> int:
        return await self.transport.wait()

    @property
    def failure(self) -> str:
        """Why the adapter is not running, as far as it is known."""
        transport = self.transport
        if transport.error:
            return transport.error
        if transport.argv is None:
            return "the connection was closed"
        last = self._last_words
        status = transport.returncode
        text = f"it exited with status {status}" if status is not None else "it is not running"
        return f"{text}: {last}" if last else text

    # -- messages -----------------------------------------------------------------------

    def _send(self, message: dict[str, Any]) -> None:
        if self.editor.options.debug_log_messages:
            self.note("--> " + repr(message)[:LOG_WIDTH])
        self.transport.send(message)

    async def request(
        self, command: str, arguments: Any = None, *, timeout: float | None = None
    ) -> dict[str, Any]:
        """Send the request COMMAND and return the body of its answer.

        `DapError` is raised if the adapter answers that it failed, if it
        exits, or if it has not answered in TIMEOUT seconds, which is the
        option `debug_timeout` if none is given.
        """
        if not self.running:
            raise DapError(f"{self.name} is not running: {self.failure}")
        limit = float(self.editor.options.debug_timeout) if timeout is None else timeout
        self._seq += 1
        number = self._seq
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[number] = future
        self._send(request_message(number, command, arguments))
        try:
            async with asyncio.timeout(limit):
                return await future
        except TimeoutError:
            raise DapError(f"{self.name} did not answer {command} in {limit:g} seconds") from None
        finally:
            self._waiting.pop(number, None)

    def _on_message(self, received: Any) -> None:
        if not isinstance(received, dict):
            return
        message = as_dict(received)
        if self.editor.options.debug_log_messages:
            self.note("<-- " + repr(message)[:LOG_WIDTH])
        kind: Any = message.get("type")
        if kind == "event":
            event: Any = message.get("event")
            if isinstance(event, str):
                self.on_event(event, as_dict(message.get("body")))
        elif kind == "request":
            self._answer(message)
        elif kind == "response":
            number: Any = message.get("request_seq")
            future = self._waiting.pop(number, None) if isinstance(number, int) else None
            if future is None or future.done():
                return
            if message.get("success") is False:
                future.set_exception(DapError(f"{self.name}: {error_text(message)}"))
            else:
                future.set_result(as_dict(message.get("body")))

    def _answer(self, request: dict[str, Any]) -> None:
        """Answer a request that the adapter made of the client."""
        command: Any = request.get("command")
        body: Any = None
        error: str | None = None
        try:
            body = self.on_request(str(command), as_dict(request.get("arguments")))
        except RigError as exc:
            error = str(exc)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            self.editor.report_exception(f"answering {command} of {self.name}", exc)
        self._seq += 1
        self._send(response_message(self._seq, request, body, error))

    def _on_exit(self, transport: Any) -> None:
        self.note(f"exited: {self.failure}")
        waiting, self._waiting = self._waiting, {}
        for future in waiting.values():
            if not future.done():
                future.set_exception(DapError(f"{self.name} stopped: {self.failure}"))
        self.on_exit(self)

    # -- the log ------------------------------------------------------------------------

    def note(self, text: str) -> None:
        """Add TEXT to the adapter's log."""
        stamp = time.strftime("%H:%M:%S")
        lines = [f"{stamp} {line}" for line in text.rstrip("\n").split("\n")]
        self.log.extend(lines)
        buffer = self.editor.buffers.get(LOG_BUFFER)
        if buffer is not None:
            append(self.editor, buffer, "".join(f"[{self.name}] {line}\n" for line in lines))

    def _on_stderr(self, text: str) -> None:
        text = self._partial_log + text.replace("\r\n", "\n")
        whole, newline, self._partial_log = text.rpartition("\n")
        if newline:
            self._last_words = whole.rstrip("\n").rsplit("\n", 1)[-1].strip() or self._last_words
            self.note(whole)
