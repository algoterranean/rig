"""Language servers (doc/LSP.md): which run, and which buffers each is told of.

from rig import lsp

lsp.register(lsp.Server("gopls", commands=[["gopls"]], modes={"go": "go"}))
for client in lsp.clients(buffer):
    ...
client = lsp.client_for(buffer, "textDocument/hover")
answer = await client.request("textDocument/hover", params)
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.hooks import mode_enabled
from rig.lsp import positions, servers
from rig.lsp.client import (
    Client,
    Document,
    LspError,
    on_notification,
    on_request,
    path_of,
    uri_of,
)
from rig.lsp.servers import Server, register
from rig.options import options
from rig.stability import provisional
from rig.text.buffer import Buffer, after_save, buffer_killed
from rig.workspace import workspaces_changed

if TYPE_CHECKING:
    from rig.editor import Editor

__all__ = [
    "Client",
    "Document",
    "LspError",
    "Manager",
    "Server",
    "answers",
    "client_for",
    "clients",
    "diagnostics",
    "edits",
    "manager",
    "on_notification",
    "on_request",
    "path_of",
    "positions",
    "register",
    "servers",
    "uri_of",
]

MODE = "lsp"  # the minor mode of a buffer that has a server (rig/std/lsp.py)
OFF = "_lsp_off"  # in a buffer's locals: the user turned the mode off in it
ARMED = "_lsp_armed"  # in a buffer's locals: what waits for it to be drawn
# A server that dies after it has run this long is started again, once.
RESTART_AFTER = 30.0


class Manager:
    """The language servers of one editor."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        # By the server's name and the root that it runs in.
        self.running: dict[tuple[str, Path], Client] = {}
        # The projects that the clients were started for, by the same key.
        self.projects: dict[tuple[str, Path], Any] = {}
        # Servers that were found to be missing, and said to be.
        self.missing: set[str] = set()
        # True while the manager itself turns the mode on or off in a buffer,
        # which the mode must tell from the user doing so.
        self.setting_mode = False
        # A number that goes up whenever a server's diagnostics change, and
        # the counts of each project as they were when it had a given value.
        self.diagnostics_generation = 0
        self.counts: dict[int, tuple[int, tuple[int, int]]] = {}
        # The timer that will write the list of diagnostics again, if one is set.
        self.list_timer: Any = None
        # A number that goes up each time the pointer comes to rest or moves
        # away: an answer for a place that it has left is not shown.
        self.hovers = 0

    # -- which servers a buffer has ----------------------------------------------------

    def wanted(self, buffer: Buffer) -> bool:
        """Whether BUFFER is one that servers are started for."""
        return (
            buffer.file is not None
            and buffer.media is None
            and buffer.mode is not None
            and "minibuffer" not in buffer.locals
            and bool(buffer.options.get("lsp_enabled", True))
        )

    def root_of(self, buffer: Buffer) -> tuple[Path, Any]:
        """The directory that BUFFER's servers run in, and the project that
        it is the root of: None for a file that is in no project, whose
        servers run in the file's own directory."""
        assert buffer.file is not None
        project = self.editor.workspaces.containing(buffer.file)
        if project is not None and project.root is not None:
            return project.root, project
        return buffer.file.parent, None

    def clients(self, buffer: Buffer) -> list[Client]:
        """The servers that BUFFER is attached to, in the order in which they are asked."""
        return [client for client in self.running.values() if buffer in client.documents]

    def client_for(self, buffer: Buffer, method: str) -> Client | None:
        """The first of BUFFER's servers that answers METHOD."""
        return next((client for client in self.clients(buffer) if client.can(method)), None)

    # -- attaching ---------------------------------------------------------------------

    def attach(self, buffer: Buffer, *, again: bool = False) -> list[Client]:
        """Start the servers of BUFFER that are not running, and have each
        told of it.  With AGAIN, a server that had stopped is started again,
        and one that was missing is looked for again."""
        if not self.wanted(buffer):
            return []
        editor = self.editor
        root, project = self.root_of(buffer)
        chosen: Any = editor.options.lsp_servers
        commands: Any = editor.options.lsp_commands
        for server, language in servers.for_mode(buffer.mode, chosen):
            key = (server.name, root)
            client = self.running.get(key)
            if client is None:
                argv = servers.command_line(server, commands)
                if argv is None:
                    self._report_missing(server, again)
                    continue
                client = self.running[key] = Client(
                    editor, server, root, argv, on_exit=self._exited
                )
                self.projects[key] = project
                client.start()
            elif client.state == "stopped" and again:
                argv = servers.command_line(server, commands)
                if argv is None:
                    self._report_missing(server, again)
                    continue
                client.argv = argv
                client.restarts = 0
                client.start()
            client.attach(buffer, language)
        found = self.clients(buffer)
        self._set_mode(buffer, bool(found))
        editor.update_frames()
        return found

    def detach(self, buffer: Buffer) -> None:
        """Stop telling any server of BUFFER."""
        for key, client in list(self.running.items()):
            if buffer not in client.documents:
                continue
            client.detach(buffer)
            if self.projects.get(key) is None and not client.documents:
                # A server for a file that is in no project has nothing left to serve.
                self._stop(key)
        self._set_mode(buffer, False)

    def _set_mode(self, buffer: Buffer, on: bool) -> None:
        from rig import modes

        mode = modes.lookup(MODE)
        if mode is None:
            return
        was, self.setting_mode = self.setting_mode, True
        try:
            if on and buffer.minor(mode) is None:
                buffer.enable_minor(mode)
            elif not on and buffer.minor(mode) is not None:
                buffer.disable_minor(mode)
        finally:
            self.setting_mode = was

    def _report_missing(self, server: Server, again: bool) -> None:
        if server.name in self.missing and not again:
            return
        self.missing.add(server.name)
        program = server.commands[0][0] if server.commands and server.commands[0] else server.name
        how = f": {server.install}" if server.install else ""
        self.editor.message(f"The language server {program} is not installed{how}")

    # -- stopping ----------------------------------------------------------------------

    def _stop(self, key: tuple[str, Path]) -> None:
        client = self.running.pop(key, None)
        self.projects.pop(key, None)
        if client is None:
            return
        for buffer in list(client.documents):
            client.detach(buffer)
            if not self.clients(buffer):
                self._set_mode(buffer, False)
        if client.state != "stopped":
            self.editor.start_task(
                client.stop(), name=f"language server {client.name} stopping", owner="rig.lsp"
            )

    def stop_all(self) -> None:
        for key in list(self.running):
            self._stop(key)

    def forget(self, client: Client) -> None:
        """Take CLIENT, which has been stopped, out of the table, so that
        `attach` reads from the options whether and how its server is started."""
        key = (client.name, client.root)
        if self.running.get(key) is client:
            self._stop(key)

    def server_removed(self, name: str) -> None:
        """The server called NAME is no longer in the table of servers: stop
        every process of it, and tell it of no buffer."""
        for key in [key for key in self.running if key[0] == name]:
            self._stop(key)
        self.missing.discard(name)
        self.editor.update_frames()

    def server_added(self, server: Server) -> None:
        """SERVER is in the table now.  A buffer that it serves is told of it
        when the buffer is next drawn, as a buffer that is new is."""
        chosen: Any = self.editor.options.lsp_servers
        for buffer in list(self.editor.buffers):
            if buffer.mode is None or not self.wanted(buffer):
                continue
            if any(found is server for found, _ in servers.for_mode(buffer.mode, chosen)):
                self.disarm(buffer)
                self.arm(buffer)

    def projects_changed(self) -> None:
        """Stop the servers of the projects that have been closed (L4), and
        move each buffer whose root is another now, as it is when a project
        is opened around a file that was open, to the server of its root."""
        open_now = list(self.editor.workspaces)
        for key, project in list(self.projects.items()):
            if project is not None and project not in open_now:
                self._stop(key)
        for buffer in list(self.editor.buffers):
            attached = self.clients(buffer)
            if not attached or not self.wanted(buffer):
                continue
            root, _ = self.root_of(buffer)
            if any(client.root != root for client in attached):
                self.detach(buffer)
                self.attach(buffer)
        # A server that runs in a directory is the server of the project
        # whose root that directory is, also when it was started before the
        # project was opened.  Its diagnostics are then the project's, and it
        # is stopped when the project is closed and not when its last buffer is.
        by_root = {project.root: project for project in open_now if project.root is not None}
        changed = False
        for key in self.running:
            owner = by_root.get(key[1])
            if self.projects.get(key) is not owner:
                self.projects[key] = owner
                changed = True
        if changed:
            self.diagnostics_generation += 1  # the counts of each project are others now
            self.editor.update_frames()

    def _exited(self, client: Client, asked: bool) -> None:
        """CLIENT's server has exited.  One that was not asked to is started
        again once, if it had run for a while; otherwise the user is told."""
        editor = self.editor
        key = (client.name, client.root)
        if asked or self.running.get(key) is not client:
            return
        lived = time.monotonic() - client.started
        if lived >= RESTART_AFTER and client.restarts == 0:
            client.restarts = 1
            editor.message(f"The language server {client.name} stopped, and is started again")
            client.start()
            return
        editor.message(
            f"The language server {client.name} stopped ({client.failure}). "
            "lsp.restart starts it again, and lsp.log shows what it wrote",
            kind="error",
        )
        editor.update_frames()

    # -- being told of buffers ---------------------------------------------------------

    def arm(self, buffer: Buffer) -> None:
        """Attach BUFFER when it is first drawn in a window (L4)."""
        if ARMED in buffer.locals or not self.wanted(buffer) or buffer.locals.get(OFF):
            return
        if not servers.for_mode(buffer.mode, self.editor.options.lsp_servers):
            return
        editor = self.editor

        def drawn() -> None:
            self.disarm(buffer)
            # Not now: a window is working out what to send.
            editor.timers.add("after", 0, attach, "rig.lsp")

        def attach() -> None:
            if editor.buffers.get(buffer.name) is buffer and not buffer.locals.get(OFF):
                self.attach(buffer)

        buffer.locals[ARMED] = drawn
        buffer.display_preparers.append(drawn)

    def disarm(self, buffer: Buffer) -> None:
        drawn = buffer.locals.pop(ARMED, None)
        if drawn in buffer.display_preparers:
            buffer.display_preparers.remove(drawn)

    def mode_set(self, buffer: Buffer) -> None:
        """BUFFER has a major mode, perhaps another than before."""
        if self.clients(buffer):
            self.detach(buffer)
            self.attach(buffer)
        else:
            self.disarm(buffer)
            self.arm(buffer)

    def moved(self, buffer: Buffer) -> bool:
        """BUFFER's file may have another name than its servers were told:
        if it has, the document is closed under the old name and opened
        under the new one.  True if it was."""
        attached = self.clients(buffer)
        if buffer.file is None or all(
            client.documents[buffer].uri == uri_of(buffer.file) for client in attached
        ):
            return False
        self.detach(buffer)
        self.attach(buffer)
        return True

    def saved(self, buffer: Buffer) -> None:
        if self.moved(buffer):
            return  # saved under another name: it is another document
        attached = self.clients(buffer)
        for client in attached:
            client.saved(buffer)
        if not attached and not buffer.locals.get(OFF):
            self.arm(buffer)  # a new file, which has a name now

    def enabled_changed(self) -> None:
        """The option `lsp_enabled` was set."""
        for buffer in list(self.editor.buffers):
            if self.wanted(buffer):
                self.arm(buffer)
            elif self.clients(buffer) or ARMED in buffer.locals:
                self.disarm(buffer)
                self.detach(buffer)
        for key, client in list(self.running.items()):
            if not client.documents:
                self._stop(key)
        self.editor.update_frames()


def _current() -> Editor | None:
    from rig.editor import _current as current_editor  # pyright: ignore[reportPrivateUsage]

    return current_editor.get(None)


@provisional("0.1")
def manager(editor: Editor | None = None) -> Manager:
    """The language servers of the editor."""
    if editor is None:
        from rig.editor import current

        editor = current()
    found = editor.kept.get("lsp")
    if not isinstance(found, Manager):
        found = editor.kept["lsp"] = Manager(editor)
    return found


@provisional("0.1")
def clients(buffer: Buffer) -> list[Client]:
    """The running servers that BUFFER is attached to, in the order in which they are asked."""
    return manager().clients(buffer)


@provisional("0.1")
def client_for(buffer: Buffer, method: str) -> Client | None:
    """The first of BUFFER's servers that answers METHOD, or None."""
    return manager().client_for(buffer, method)


# -- hooks ----------------------------------------------------------------------------


@mode_enabled.add
def _mode_enabled(buffer: Buffer, mode: Any) -> None:
    if getattr(mode, "minor", False) or _current() is None:
        return
    manager().mode_set(buffer)


@buffer_killed.add
def _buffer_killed(buffer: Buffer) -> None:
    if _current() is None:
        return
    found = manager()
    found.disarm(buffer)
    found.detach(buffer)


@after_save.add
def _after_save(buffer: Buffer) -> None:
    if _current() is not None:
        manager().saved(buffer)


@workspaces_changed.add
def _workspaces_changed() -> None:
    if _current() is not None:
        manager().projects_changed()


def _server_removed(name: str) -> None:
    if _current() is not None:
        manager().server_removed(name)


def _server_added(server: Server) -> None:
    if _current() is not None:
        manager().server_added(server)


servers.removed_handlers.append(_server_removed)
servers.added_handlers.append(_server_added)


def _enabled_changed(_value: Any, _buffer: Any) -> None:
    if _current() is not None:
        manager().enabled_changed()


options["lsp_enabled"].on_change.add(_enabled_changed)

from rig.lsp import answers, diagnostics, edits  # noqa: E402 - they register what they do with a client
