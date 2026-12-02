"""One running language server (doc/LSP.md 3.2 to 3.6): its life, the
documents that it has been told of, and the questions put to it."""

from __future__ import annotations

import asyncio
import collections
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit
from urllib.request import url2pathname

from rig.errors import RigError
from rig.lsp import positions
from rig.lsp.servers import Server
from rig.lsp.shape import as_dict, as_list
from rig.lsp.transport import Transport
from rig.stability import provisional
from rig.text.buffer import Buffer, Change

if TYPE_CHECKING:
    from rig.editor import Editor

LOG_LINES = 2000
LOG_WIDTH = 2000  # characters of one message that the log keeps
START_TIMEOUT = 60.0
STOP_TIMEOUT = 2.0

# Errors of JSON-RPC that the client answers with.
METHOD_NOT_FOUND = -32601
INTERNAL_ERROR = -32603

# The capability of a server that says it answers a method.
PROVIDERS = {
    "textDocument/hover": "hoverProvider",
    "textDocument/definition": "definitionProvider",
    "textDocument/declaration": "declarationProvider",
    "textDocument/typeDefinition": "typeDefinitionProvider",
    "textDocument/implementation": "implementationProvider",
    "textDocument/references": "referencesProvider",
    "textDocument/completion": "completionProvider",
    "textDocument/signatureHelp": "signatureHelpProvider",
    "textDocument/rename": "renameProvider",
    "textDocument/formatting": "documentFormattingProvider",
    "textDocument/rangeFormatting": "documentRangeFormattingProvider",
    "textDocument/codeAction": "codeActionProvider",
    "workspace/executeCommand": "executeCommandProvider",
}


@provisional("0.1")
class LspError(RigError):
    """A language server answered with an error, did not answer, or is not running."""

    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


@provisional("0.1")
def uri_of(path: Path | str) -> str:
    """The `file:` URI of PATH."""
    return Path(os.path.abspath(path)).as_uri()


@provisional("0.1")
def path_of(uri: str) -> Path | None:
    """The file that URI names, or None if it is not a `file:` URI."""
    parts = urlsplit(uri)
    if parts.scheme != "file":
        return None
    # `url2pathname` takes the escapes out, and must be the only thing that
    # does: `a%2520b` names the file `a%20b`.
    return Path(url2pathname(parts.path))


# What is done with what a server sends unasked, by method.  A handler of a
# request returns its result; one of a notification returns nothing.
request_handlers: dict[str, Callable[[Client, Any], Any]] = {}
notification_handlers: dict[str, Callable[[Client, Any], None]] = {}
# Called with a client when it has stopped, for whatever reason.
stopped_handlers: list[Callable[[Client], None]] = []
# Called with a client and a document when the client has taken the document
# on, and when it has let it go.
attached_handlers: list[Callable[[Client, Document], None]] = []
detached_handlers: list[Callable[[Client, Document], None]] = []
# Called with the capabilities that a client is about to send, to add to them.
capability_makers: list[Callable[[dict[str, Any]], None]] = []


def on_request(
    method: str,
) -> Callable[[Callable[[Client, Any], Any]], Callable[[Client, Any], Any]]:
    def register(fn: Callable[[Client, Any], Any]) -> Callable[[Client, Any], Any]:
        request_handlers[method] = fn
        return fn

    return register


def on_notification(
    method: str,
) -> Callable[[Callable[[Client, Any], None]], Callable[[Client, Any], None]]:
    def register(fn: Callable[[Client, Any], None]) -> Callable[[Client, Any], None]:
        notification_handlers[method] = fn
        return fn

    return register


class Document:
    """A buffer that a server has been told of."""

    def __init__(self, client: Client, buffer: Buffer, language_id: str) -> None:
        self.client = client
        self.buffer = buffer
        self.language_id = language_id
        self.uri = uri_of(buffer.file) if buffer.file is not None else ""
        self.version = 0
        self.opened = False  # the server has had `didOpen` for it
        # Changes that the server has not been sent yet (L6).
        self.pending: list[dict[str, Any]] = []

    def changed(self, change: Change) -> None:
        """The buffer's listener: keep the change for the server."""
        if not change.text_changed or not self.opened:
            return
        client = self.client
        buffer = self.buffer
        if client.sync_kind == 2:
            before = buffer[buffer.line_start(change.line) : change.start]
            where = positions.change_range(change.line, before, change.removed, client.encoding)
            self.pending.append({"range": where, "text": buffer[change.start : change.new_end]})
        elif client.sync_kind == 1:
            self.pending = [{}]  # the whole text, read when it is sent
        client.changes_wait()


@provisional("0.1")
class Client:
    """A language server that is running, or was."""

    def __init__(
        self,
        editor: Editor,
        server: Server,
        root: Path,
        argv: list[str],
        *,
        on_exit: Callable[[Client, bool], None] | None = None,
    ) -> None:
        self.editor = editor
        self.server = server
        self.name = server.name
        self.root = root
        self.argv = argv
        self.on_exit = on_exit
        # "starting", "running", "stopping" or "stopped".
        self.state = "stopped"
        # Why it stopped, if it did not stop because it was asked to.
        self.failure = ""
        self.capabilities: dict[str, Any] = {}
        self.registered: dict[str, dict[str, Any]] = {}  # by the id of the registration
        self.encoding = positions.UTF16
        self.documents: dict[Buffer, Document] = {}
        # What the server last said is wrong with each file, by its URI (doc/LSP.md 4).
        self.diagnostics: dict[str, list[Any]] = {}
        self.log: collections.deque[str] = collections.deque(maxlen=LOG_LINES)
        self.log_buffer: Buffer | None = None
        self.started = 0.0  # `time.monotonic()` when it was started
        self.restarts = 0
        self.transport: Transport | None = None
        self._ready = asyncio.Event()
        self._next_id = 0
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        self._flush_waits = False
        self._partial_log = ""

    def __repr__(self) -> str:
        return f"<Client {self.name} {self.root} {self.state}>"

    # -- what it can do -----------------------------------------------------------------

    @provisional("0.1")
    def can(self, method: str) -> bool:
        """Whether the server said that it answers METHOD."""
        if self.state != "running":
            return False
        provider = PROVIDERS.get(method)
        # An empty object says that it does, with nothing more to say about it.
        if provider is not None and self.capabilities.get(provider) not in (None, False):
            return True
        return any(found.get("method") == method for found in self.registered.values())

    @property
    def sync_kind(self) -> int:
        """How the server takes changes: 0 not at all, 1 as the whole text, 2 as ranges."""
        sync: Any = self.capabilities.get("textDocumentSync")
        if isinstance(sync, dict):
            sync = as_dict(sync).get("change", 0)
        return sync if sync in (1, 2) else 0

    def _sync_option(self, name: str) -> Any:
        sync: Any = self.capabilities.get("textDocumentSync")
        if isinstance(sync, dict):
            return as_dict(sync).get(name)
        # A number says how changes are taken.  One that is not 0 also means
        # that opening, closing and saving are told of, as other clients take it.
        return bool(sync) if name in ("openClose", "save") else None

    # -- its life -----------------------------------------------------------------------

    def start(self) -> None:
        """Start the program and greet it.  Returns at once."""
        if self.state != "stopped":
            return
        self.state = "starting"
        self.failure = ""
        self.capabilities = {}
        self.registered = {}
        self._ready = asyncio.Event()
        self.started = time.monotonic()
        self.transport = Transport(
            self.editor,
            self.name,
            self.argv,
            self.root,
            on_message=self._on_message,
            on_log=self._on_stderr,
            on_exit=self._on_exit,
        )
        self.note(f"starting: {' '.join(self.argv)}  (in {self.root})")
        self.transport.start()
        self.editor.start_task(
            self._greet(), name=f"language server {self.name} starting", owner="rig.lsp.client"
        )

    async def _greet(self) -> None:
        root = uri_of(self.root)
        capabilities: dict[str, Any] = {
            "general": {"positionEncodings": list(positions.ENCODINGS)},
            "textDocument": {
                "synchronization": {"didSave": True, "dynamicRegistration": False},
            },
            "workspace": {"configuration": True, "workspaceFolders": True},
            "window": {"workDoneProgress": True},
        }
        for make in capability_makers:
            make(capabilities)
        params = {
            "processId": os.getpid(),
            "clientInfo": {"name": "Rig"},
            "rootUri": root,
            "rootPath": str(self.root),
            "workspaceFolders": [{"uri": root, "name": self.root.name or str(self.root)}],
            "capabilities": capabilities,
            "initializationOptions": dict(self.server.initialization_options) or None,
        }
        try:
            result = await self._call("initialize", params, START_TIMEOUT)
        except LspError as exc:
            if self.state == "starting":
                self.failure = str(exc)
                self.note(f"it could not be started: {exc}")
                if self.transport is not None:
                    self.transport.kill()
            return
        if self.state != "starting":
            return
        self.capabilities = as_dict(as_dict(result).get("capabilities"))
        encoding = self.capabilities.get("positionEncoding")
        self.encoding = encoding if encoding in positions.ENCODINGS else positions.UTF16
        self._send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        self.state = "running"
        if self.server.settings:
            self.notify(
                "workspace/didChangeConfiguration", {"settings": dict(self.server.settings)}
            )
        for document in list(self.documents.values()):
            self._open(document)
        self.note("running")
        self._ready.set()
        self.editor.update_frames()

    async def ready(self) -> bool:
        """Wait until the server has been greeted; False if it did not start."""
        if self.state == "starting":
            await self._ready.wait()
        return self.state == "running"

    async def stop(self) -> None:
        """Ask the server to exit, and kill it if it does not."""
        transport = self.transport
        if transport is None or self.state == "stopped":
            return
        if self.state != "stopping":
            was, self.state = self.state, "stopping"
            if was == "running":
                self._send_changes()
                try:
                    await self._call("shutdown", None, STOP_TIMEOUT)
                except LspError:
                    pass
                self._send({"jsonrpc": "2.0", "method": "exit"})
            transport.close_input()
        try:
            async with asyncio.timeout(STOP_TIMEOUT):
                await transport.wait()
        except TimeoutError:
            transport.kill()
            await transport.wait()

    def _on_exit(self, transport: Transport) -> None:
        if transport is not self.transport:
            return
        asked = self.state == "stopping"
        self.state = "stopped"
        status = transport.returncode
        if not asked:
            self.failure = transport.error or f"it exited with status {status}"
        self.note("stopped" if asked else f"stopped: {self.failure}")
        waiting, self._waiting = self._waiting, {}
        for future in waiting.values():
            if not future.done():
                future.set_exception(LspError(f"{self.name} has stopped"))
        for document in self.documents.values():
            document.opened = False
            document.pending.clear()
        self._ready.set()
        for handler in list(stopped_handlers):
            self.editor.guard(f"when the language server {self.name} stopped", handler, self)
        if self.on_exit is not None:
            self.on_exit(self, asked)

    # -- messages -----------------------------------------------------------------------

    def _send(self, message: dict[str, Any]) -> None:
        if self.transport is None:
            return
        if self.editor.options.lsp_log_messages:
            self.note("--> " + repr(message)[:LOG_WIDTH])
        self.transport.send(message)

    @provisional("0.1")
    def notify(self, method: str, params: Any = None) -> None:
        """Tell the server something that it does not answer."""
        if self.state != "running":
            return
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    @provisional("0.1")
    async def request(
        self, method: str, params: Any = None, *, timeout: float | None = None
    ) -> Any:
        """Ask the server METHOD and return its answer.

        The changes that it has not been sent are sent first.  `LspError` is
        raised if it answers with an error, if it stops, or if it has not
        answered in TIMEOUT seconds, which is the option `lsp_timeout` if
        none is given.  If the caller is cancelled, the server is told to
        give the question up.
        """
        if not await self.ready():
            raise LspError(
                f"{self.name} is not running" + (f": {self.failure}" if self.failure else "")
            )
        self._send_changes()
        limit = float(self.editor.options.lsp_timeout) if timeout is None else timeout
        return await self._call(method, params, limit)

    async def _call(self, method: str, params: Any, limit: float) -> Any:
        self._next_id += 1
        number = self._next_id
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[number] = future
        self._send({"jsonrpc": "2.0", "id": number, "method": method, "params": params})
        try:
            async with asyncio.timeout(limit):
                return await future
        except TimeoutError:
            self._give_up(number)
            raise LspError(f"{self.name} did not answer {method} in {limit:g} seconds") from None
        except BaseException:
            self._give_up(number)
            raise

    def _give_up(self, number: int) -> None:
        """Stop waiting for the answer to request NUMBER, and say so to the server."""
        if self._waiting.pop(number, None) is not None and self.state in ("running", "starting"):
            self._send({"jsonrpc": "2.0", "method": "$/cancelRequest", "params": {"id": number}})

    def _on_message(self, received: Any) -> None:
        if not isinstance(received, dict):
            return
        message = as_dict(received)
        if self.editor.options.lsp_log_messages:
            self.note("<-- " + repr(message)[:LOG_WIDTH])
        method: Any = message.get("method")
        number: Any = message.get("id")
        if isinstance(method, str):
            params: Any = message.get("params")
            if number is None:
                handler = notification_handlers.get(method)
                if handler is not None:
                    handler(self, params)
                return
            self._answer(number, method, params)
            return
        future = self._waiting.pop(number, None) if isinstance(number, int) else None
        if future is None or future.done():
            return
        if isinstance(message.get("error"), dict):
            error = as_dict(message.get("error"))
            code: Any = error.get("code")
            future.set_exception(
                LspError(
                    f"{self.name}: {error.get('message') or 'an error'}",
                    code if isinstance(code, int) else 0,
                )
            )
        else:
            future.set_result(message.get("result"))

    def _answer(self, number: Any, method: str, params: Any) -> None:
        """Answer a request that the server made of the client."""
        handler = request_handlers.get(method)
        reply: dict[str, Any] = {"jsonrpc": "2.0", "id": number}
        if handler is None:
            reply["error"] = {"code": METHOD_NOT_FOUND, "message": f"Rig does not do {method}"}
        else:
            try:
                reply["result"] = handler(self, params)
            except Exception as exc:
                reply["error"] = {"code": INTERNAL_ERROR, "message": f"{type(exc).__name__}: {exc}"}
                self.editor.report_exception(f"answering {method} of {self.name}", exc)
        self._send(reply)

    # -- documents ----------------------------------------------------------------------

    def attach(self, buffer: Buffer, language_id: str) -> Document | None:
        """Keep the server told of BUFFER from now on."""
        if buffer.file is None:
            return None
        document = self.documents.get(buffer)
        if document is None:
            document = self.documents[buffer] = Document(self, buffer, language_id)
            buffer.add_listener(document.changed)
            if self.state == "running":
                self._open(document)
            for handler in list(attached_handlers):
                self.editor.guard(
                    "attaching a buffer to a language server", handler, self, document
                )
        return document

    def detach(self, buffer: Buffer) -> None:
        document = self.documents.pop(buffer, None)
        if document is None:
            return
        buffer.remove_listener(document.changed)
        if document.opened and self.state == "running":
            self.notify("textDocument/didClose", {"textDocument": {"uri": document.uri}})
        document.opened = False
        for handler in list(detached_handlers):
            self.editor.guard("detaching a buffer from a language server", handler, self, document)

    def document(self, buffer: Buffer) -> Document | None:
        return self.documents.get(buffer)

    def _open(self, document: Document) -> None:
        if not self._sync_option("openClose"):
            return
        document.version += 1
        document.pending.clear()
        document.opened = True
        self.notify(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": document.uri,
                    "languageId": document.language_id,
                    "version": document.version,
                    "text": document.buffer.text,
                }
            },
        )

    def saved(self, buffer: Buffer) -> None:
        """BUFFER has been written to its file."""
        document = self.documents.get(buffer)
        save = self._sync_option("save")
        if document is None or not document.opened or not save:
            return
        self._send_changes()
        params: dict[str, Any] = {"textDocument": {"uri": document.uri}}
        if as_dict(save).get("includeText"):
            params["text"] = buffer.text
        self.notify("textDocument/didSave", params)

    def changes_wait(self) -> None:
        """A document has changes to send: send them once what is being done is done."""
        if not self._flush_waits:
            self._flush_waits = True
            self.editor.timers.add("after", 0, self._flush, "rig.lsp.client")

    def _flush(self) -> None:
        self._flush_waits = False
        self._send_changes()

    def _send_changes(self) -> None:
        """Send every document's waiting changes, each as one `didChange` (L6)."""
        if self.state != "running":
            return
        for document in self.documents.values():
            if not document.pending or not document.opened:
                continue
            changes, document.pending = document.pending, []
            if self.sync_kind != 2:
                changes = [{"text": document.buffer.text}]
            document.version += 1
            self.notify(
                "textDocument/didChange",
                {
                    "textDocument": {"uri": document.uri, "version": document.version},
                    "contentChanges": changes,
                },
            )

    @provisional("0.1")
    def flush(self) -> None:
        """Send the changes that wait now.  `request` does this itself."""
        self._send_changes()

    # -- the log ------------------------------------------------------------------------

    def note(self, text: str) -> None:
        """Add TEXT to the server's log."""
        stamp = time.strftime("%H:%M:%S")
        lines = [f"{stamp} {line}" for line in text.rstrip("\n").split("\n")]
        self.log.extend(lines)
        buffer = self.log_buffer
        if buffer is not None:
            if self.editor.buffers.get(buffer.name) is buffer:
                append(self.editor, buffer, "".join(f"[{self.name}] {line}\n" for line in lines))
            else:
                self.log_buffer = None

    def _on_stderr(self, text: str) -> None:
        text = self._partial_log + text.replace("\r\n", "\n")
        whole, newline, self._partial_log = text.rpartition("\n")
        if newline:
            self.note(whole)


def append(editor: Editor, buffer: Buffer, text: str) -> None:
    """Add TEXT at the end of BUFFER, which is one that the user only reads.
    A view whose cursor was at the end stays at the end."""
    end = len(buffer)
    following = [
        view
        for frame in editor.frames.values()
        for view in frame.views.values()
        if view.buffer is buffer and view.cursor.pos == end
    ]
    read_only, buffer.read_only = buffer.read_only, False
    try:
        buffer.insert(end, text)
    finally:
        buffer.read_only = read_only
    buffer.undo.clear()
    buffer.saved_tick = buffer.tick
    for view in following:
        view.selections.set([(len(buffer), len(buffer))])
        view.reveal(len(buffer), "bottom")
    editor.update_frames()


# -- what a server asks of the client (doc/LSP.md 3.2) ----------------------------------


def _setting(settings: Any, section: Any) -> Any:
    """The part of SETTINGS that the dotted name SECTION names, or None."""
    found = settings
    for part in str(section).split(".") if section else []:
        if not isinstance(found, dict) or part not in found:
            return None
        found = as_dict(found)[part]
    return found


@on_request("workspace/configuration")
def _configuration(client: Client, params: Any) -> Any:
    settings = dict(client.server.settings)
    return [
        _setting(settings, as_dict(item).get("section"))
        for item in as_list(as_dict(params).get("items"))
    ]


@on_request("client/registerCapability")
def _register(client: Client, params: Any) -> Any:
    for found in as_list(as_dict(params).get("registrations")):
        client.registered[str(as_dict(found).get("id"))] = as_dict(found)
    return None


@on_request("client/unregisterCapability")
def _unregister(client: Client, params: Any) -> Any:
    # The protocol spells the name of this list wrongly, and servers follow it.
    for found in as_list(as_dict(params).get("unregisterations")):
        client.registered.pop(str(as_dict(found).get("id")), None)
    return None


@on_request("window/workDoneProgress/create")
def _progress_create(client: Client, params: Any) -> Any:
    return None


@on_request("workspace/workspaceFolders")
def _folders(client: Client, params: Any) -> Any:
    return [{"uri": uri_of(client.root), "name": client.root.name or str(client.root)}]


@on_request("window/showMessageRequest")
def _message_request(client: Client, params: Any) -> Any:
    _show_message(client, params)
    return None  # none of the actions that it offered was chosen


@on_notification("window/showMessage")
def _show_message(client: Client, params: Any) -> None:
    text = str(as_dict(params).get("message", ""))
    kind = as_dict(params).get("type", 3)
    client.note(text)
    if kind in (1, 2, 3):  # an error, a warning, or something to be told; 4 is for the log
        client.editor.message(f"{client.name}: {text}", kind="error" if kind == 1 else "info")


@on_notification("window/logMessage")
def _log_message(client: Client, params: Any) -> None:
    client.note(str(as_dict(params).get("message", "")))
