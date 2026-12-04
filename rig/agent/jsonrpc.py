"""JSON-RPC 2.0 with nothing under it (doc/ACP.md 6.1).

A `Peer` is one end of a connection.  It is given the function that takes a
message away, and it is told of each message that arrives.  It runs on the
loop, uses no thread and no editor, so a test joins two of them back to back:

    left = Peer(lambda message: right.received(message))
    right = Peer(lambda message: left.received(message))

The engine's JSON-RPC for frontends (`rig/rpc/protocol.py`) is not used:
it sends parameters as a list and reads on a thread.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import time
from collections.abc import Callable
from typing import Any, cast

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

LOG_VARIABLE = "RIG_ACP_LOG"


class RemoteError(Exception):
    """The other side answered a request with an error."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(f"{message} ({code})")
        self.code = code
        self.message = message
        self.data = data


class Gone(Exception):
    """The connection closed before the request was answered."""


def _error(code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return error


class Peer:
    """One end of a JSON-RPC connection.

    `handlers[method]` is the function or coroutine function that is called
    with the parameters of a request or a notification from the other side.
    What it returns is the result of a request.  A `RemoteError` that it
    raises is the error of the request, and any other exception is the error
    -32603.  A request with no handler is answered with -32601, and a
    notification with no handler is dropped.

    A notification's handler is called before `received` returns, so
    notifications are handled in the order in which they arrive.  A handler
    that is a coroutine function runs as a task, so that a request which
    waits for a person does not stop the reading of other messages.

    FAILED, if it is given, is called with a description and the exception
    when a handler fails.  A failure in a request's handler is also sent to
    the other side as the error.
    """

    def __init__(
        self,
        send: Callable[[Any], None],
        *,
        name: str = "agent",
        failed: Callable[[str, BaseException], None] | None = None,
    ) -> None:
        self.name = name
        self.handlers: dict[str, Callable[[Any], Any]] = {}
        self.closed = False
        self._send = send
        self._failed = failed
        self._next = 0
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        self._tasks: set[asyncio.Task[None]] = set()
        self._log = os.environ.get(LOG_VARIABLE)

    # -- what this side asks ---------------------------------------------------------

    async def request(self, method: str, params: Any = None) -> Any:
        """Send a request and give its result.  Raises `RemoteError` if the
        answer is an error, and `Gone` if the connection closes first."""
        if self.closed:
            raise Gone(f"the connection to {self.name} is closed")
        self._next += 1
        ident = self._next
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[ident] = future
        try:
            self._out(_message(method, params, ident))
            return await future
        finally:
            self._waiting.pop(ident, None)

    def notify(self, method: str, params: Any = None) -> None:
        """Send a notification, which has no answer."""
        if not self.closed:
            self._out(_message(method, params, None))

    def close(self) -> None:
        """Make every waiting request fail with `Gone`, and stop the handlers
        that are still running."""
        if self.closed:
            return
        self.closed = True
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(Gone(f"the connection to {self.name} closed"))
        self._waiting.clear()
        for task in tuple(self._tasks):
            task.cancel()

    # -- what arrives ----------------------------------------------------------------

    def received(self, message: Any) -> None:
        """Take one message that the other side sent."""
        self._write_log("<", message)
        if self.closed:
            return
        if not isinstance(message, dict):
            self._answer(None, error=_error(INVALID_REQUEST, "A message must be an object"))
            return
        found = cast("dict[str, Any]", message)
        method = found.get("method")
        if isinstance(method, str):
            if "id" in found:
                self._request(found["id"], method, found.get("params"))
            else:
                self._notification(method, found.get("params"))
        elif "result" in found or "error" in found:
            self._response(found)
        else:
            self._answer(
                found.get("id"),
                error=_error(INVALID_REQUEST, "A message must have a method, a result or an error"),
            )

    def _response(self, message: dict[str, Any]) -> None:
        ident = message.get("id")
        future = self._waiting.get(ident) if isinstance(ident, int) else None
        if future is None or future.done():
            return  # an answer to a request that is no longer waited for
        if "error" in message:
            raw = message["error"]
            error = cast("dict[str, Any]", raw) if isinstance(raw, dict) else {"message": str(raw)}
            code = error.get("code")
            future.set_exception(
                RemoteError(
                    code if isinstance(code, int) else INTERNAL_ERROR,
                    str(error.get("message", "")),
                    error.get("data"),
                )
            )
        else:
            future.set_result(message.get("result"))

    def _notification(self, method: str, params: Any) -> None:
        handler = self.handlers.get(method)
        if handler is None:
            return
        try:
            found = handler(params)
        except Exception as exc:
            self._report(f"handling the notification {method}", exc)
            return
        if inspect.isawaitable(found):
            self._start(self._finish_notification(method, found))

    async def _finish_notification(self, method: str, found: Any) -> None:
        try:
            await found
        except Exception as exc:
            self._report(f"handling the notification {method}", exc)

    def _request(self, ident: Any, method: str, params: Any) -> None:
        handler = self.handlers.get(method)
        if handler is None:
            self._answer(ident, error=_error(METHOD_NOT_FOUND, f"Method not found: {method}"))
            return
        try:
            found = handler(params)
        except Exception as exc:
            self._fail(ident, method, exc)
            return
        if inspect.isawaitable(found):
            self._start(self._finish_request(ident, method, found))
        else:
            self._answer(ident, result=found)

    async def _finish_request(self, ident: Any, method: str, found: Any) -> None:
        try:
            result = await found
        except Exception as exc:
            self._fail(ident, method, exc)
        else:
            self._answer(ident, result=result)

    def _fail(self, ident: Any, method: str, exc: Exception) -> None:
        if isinstance(exc, RemoteError):
            self._answer(ident, error=_error(exc.code, exc.message, exc.data))
            return
        self._report(f"answering the request {method}", exc)
        self._answer(ident, error=_error(INTERNAL_ERROR, f"{type(exc).__name__}: {exc}"))

    def _start(self, coro: Any) -> None:
        task: asyncio.Task[None] = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _report(self, where: str, exc: BaseException) -> None:
        if self._failed is not None:
            self._failed(where, exc)

    # -- what leaves -----------------------------------------------------------------

    def _answer(
        self, ident: Any, *, result: Any = None, error: dict[str, Any] | None = None
    ) -> None:
        if self.closed:
            return
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": ident}
        if error is not None:
            message["error"] = error
        else:
            message["result"] = result
        self._out(message)

    def _out(self, message: Any) -> None:
        self._write_log(">", message)
        self._send(message)

    def _write_log(self, direction: str, message: Any) -> None:
        if not self._log:
            return
        text = json.dumps(message, ensure_ascii=False, separators=(",", ":"), default=repr)
        try:
            with open(self._log, "a", encoding="utf-8", errors="backslashreplace") as file:
                file.write(f"{time.time():.6f} {direction} {self.name} {text}\n")
        except OSError:
            self._log = None  # a log that cannot be written is given up, not the connection


def _message(method: str, params: Any, ident: int | None) -> dict[str, Any]:
    message: dict[str, Any] = {"jsonrpc": "2.0"}
    if ident is not None:
        message["id"] = ident
    message["method"] = method
    if params is not None:
        message["params"] = params
    return message
