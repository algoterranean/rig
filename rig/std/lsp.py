"""Language servers (doc/LSP.md): the mode of a buffer that has one, and the
commands and keys of the client."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rig import lsp, results
from rig import search as finding
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import post_command
from rig.keymap import Keymap
from rig.live import run as live
from rig.lsp import diagnostics
from rig.lsp.client import Client, path_of
from rig.lsp.shape import as_dict
from rig.modes import Mode
from rig.text.buffer import Buffer

LOG = "*lsp-log*"
DIAGNOSTICS = "*diagnostics*"


class LspMode(Mode):
    """This buffer has a language server, which is told of its text.  Turning
    the mode off detaches the buffer, and turning it on attaches it again."""

    name = "lsp"
    minor = True
    keymap = Keymap("lsp")

    def enable(self, buffer: Buffer) -> None:
        manager = lsp.manager()
        if manager.setting_mode:
            return
        # The user turned it on: look again for what was missing or had stopped.
        buffer.locals.pop(lsp.OFF, None)
        if not manager.attach(buffer, again=True):
            if self in buffer.minor_modes:
                buffer.minor_modes.remove(self)
            raise RigError(_why_none(buffer))

    def disable(self, buffer: Buffer) -> None:
        manager = lsp.manager()
        if manager.setting_mode:
            return
        buffer.locals[lsp.OFF] = True
        manager.disarm(buffer)
        manager.detach(buffer)

    def note(self) -> str:
        """The servers that are not running, each with its state."""
        if self.buffer is None:
            return ""
        return " ".join(
            f"{client.name} {client.state}"
            for client in lsp.clients(self.buffer)
            if client.state != "running"
        )


def _why_none(buffer: Buffer) -> str:
    """Why BUFFER has no language server, for the user."""
    if buffer.file is None:
        return "A buffer without a file has no language server"
    if not buffer.options.get("lsp_enabled", True):
        return "Language servers are turned off (the option lsp_enabled)"
    mode = buffer.mode
    title = mode.display() if mode is not None else "this"
    if not lsp.servers.for_mode(mode, ed.options.lsp_servers):
        return f"No language server is known for {title} mode"
    return f"No language server for {title} mode is installed"


def _clients() -> list[Client]:
    """The servers of the buffer in hand, of which there must be one."""
    buffer = ed.buffer
    found = lsp.clients(buffer)
    if not found:
        raise RigError(_why_none(buffer) if buffer.minor(LspMode) is None else "No language server")
    return found


@command(name="lsp.restart")
async def lsp_restart() -> None:
    """Stop this buffer's language servers and start them again.  One that was
    missing is looked for again."""
    buffer = ed.buffer
    manager = lsp.manager()
    found = manager.clients(buffer)
    for client in found:
        await client.stop()
    for client in found:
        client.restarts = 0
        client.start()
    buffer.locals.pop(lsp.OFF, None)
    now = manager.attach(buffer, again=True)
    if not now:
        raise RigError(_why_none(buffer))
    ed.message("Started " + ", ".join(client.name for client in now))


@command(name="lsp.stop")
async def lsp_stop() -> None:
    """Stop this buffer's language servers.  `lsp.restart` starts them again."""
    found = _clients()
    for client in found:
        await client.stop()
    ed.message("Stopped " + ", ".join(client.name for client in found))


@command(name="lsp.status")
def lsp_status() -> None:
    """Say which language servers this buffer has, and the state of each."""
    said: list[str] = []
    for client in _clients():
        why = f" ({client.failure})" if client.failure and client.state == "stopped" else ""
        said.append(f"{client.name}: {client.state}{why}, in {client.root}")
    ed.message("; ".join(said))


@command(name="lsp.log")
def lsp_log() -> None:
    """Show what this buffer's language servers have written: their errors,
    their log messages, and with the option `lsp_log_messages` every message
    sent and received.  The buffer grows as they write."""
    found = _clients()
    buffer = live.special_buffer(LOG, live.SpecialMode)
    lines = sorted(
        (line[:8], number, f"[{client.name}] {line}\n")
        for client in found
        for number, line in enumerate(client.log)
    )
    buffer.insert(0, "".join(text for _, _, text in lines))
    live.finish_special(buffer)
    for client in lsp.manager().running.values():
        client.log_buffer = buffer if client in found else None
    view = ed.show(buffer, "output", focus=True)
    view.selections.set([(len(buffer), len(buffer))])
    view.reveal(len(buffer), "bottom")


# -- diagnostics (doc/LSP.md 4) --------------------------------------------------------


class DiagnosticsMode(live.SpecialMode):
    """The mode of the buffer that lists what the language servers say is wrong."""

    name = "diagnostics"
    interactive = False
    keymap = Keymap("diagnostics")


assert DiagnosticsMode.keymap is not None
DiagnosticsMode.keymap.bind("g", "lsp.diagnostics")


@post_command.add
def _say_diagnostic(_command: Any) -> None:
    """Show the message of the diagnostic that the cursor has come to."""
    frame = ed.frame
    if frame is None:
        return
    view = frame.focus
    buffer: Buffer = view.buffer
    if not buffer.locals.get(diagnostics.MARKED):
        return
    found = diagnostics.at(buffer, view.cursor.pos)
    said = (view.id, found.line, found.message) if found is not None else None
    if said == buffer.locals.get("_lsp_said"):
        return
    buffer.locals["_lsp_said"] = said
    if found is not None:
        kind = "error" if found.severity == diagnostics.ERROR else "info"
        frame.show_message(f"{diagnostics.NAMES[found.severity]}: {found.summary}", kind)


def _step_diagnostic(delta: int) -> None:
    view = ed.view
    places = diagnostics.places(view.buffer)
    if not places:
        raise RigError("No diagnostics in this buffer")
    pos = view.cursor.pos
    if delta > 0:
        target = next((start for start, _ in places if start > pos), None)
    else:
        target = next((start for start, _ in reversed(places) if start < pos), None)
    if target is None:
        raise RigError("No more diagnostics" if delta > 0 else "No earlier diagnostics")
    view.selections.keep_primary()
    view.selections.primary.move_to(target)
    view.reveal(target)


@command(name="lsp.next_diagnostic")
def lsp_next_diagnostic() -> None:
    """Go to the next place in this buffer that a language server says something of."""
    _step_diagnostic(1)


@command(name="lsp.previous_diagnostic")
def lsp_previous_diagnostic() -> None:
    """Go to the place before the cursor that a language server says something of."""
    _step_diagnostic(-1)


def _listed(workspace: Any) -> list[tuple[str, str, list[diagnostics.Diagnostic]]]:
    """What the servers of WORKSPACE say, by file: the name that the file is
    listed under, its path, and its diagnostics in the order of the text."""
    by_file: dict[str, list[diagnostics.Diagnostic]] = {}
    for client in diagnostics.clients_of(ed, workspace):
        for uri, found in client.diagnostics.items():
            path = path_of(uri)
            if path is not None:
                by_file.setdefault(str(path), []).extend(
                    diagnostics.parse(item, client.name) for item in found
                )
    root: Path | None = workspace.root
    listed: list[tuple[str, str, list[diagnostics.Diagnostic]]] = []
    for file, found in sorted(by_file.items()):
        name = file
        if root is not None and Path(file).is_relative_to(root):
            name = str(Path(file).relative_to(root))
        found.sort(key=lambda item: (item.line, item.severity))
        listed.append((name, file, found))
    return listed


def _column(item: diagnostics.Diagnostic) -> int:
    return int(as_dict(item.range.get("start")).get("character", 0))


def _write_diagnostics(workspace: Any) -> Buffer:
    """Write the list of WORKSPACE's diagnostics, keeping the place that
    `next_result` had come to."""
    held = ed.buffers.get(DIAGNOSTICS)
    last: Any = held.locals.get("result_at") if held is not None else None
    came_to = last.get("jump") if last is not None else None
    buffer = live.special_buffer(DIAGNOSTICS, DiagnosticsMode)
    buffer.locals["workspace"] = workspace.id
    listed = _listed(workspace)
    errors = sum(item.severity == diagnostics.ERROR for _, _, found in listed for item in found)
    total = sum(len(found) for _, _, found in listed)
    said = {0: "Nothing is wrong", 1: "1 diagnostic"}.get(total, f"{total} diagnostics")
    if total:
        said += f", of which {errors} {'is an error' if errors == 1 else 'are errors'}"
    buffer.insert(0, f"{said} in {workspace.name}\n")
    layer = buffer.layer(results.LAYER)
    for name, file, found in listed:
        buffer.insert(len(buffer), "\n")
        base = len(buffer)
        hits = [
            finding.Hit(
                item.line, _column(item), f"{diagnostics.NAMES[item.severity]}: {item.summary}", ()
            )
            for item in found
        ]
        text, marks = finding.group(name, file, hits)
        buffer.insert(base, text)
        for start, end, props in marks:
            layer.add(base + start, base + end, **props)
    live.finish_special(buffer)
    if came_to is not None:
        again = next((s for s in results.results(buffer) if s.get("jump") == came_to), None)
        if again is not None and results.buffer() is buffer:
            results.visited(buffer, again)
    return buffer


@command(name="lsp.diagnostics")
def lsp_diagnostics() -> None:
    """List what the language servers say is wrong in the project, by file.
    `next_result` and `previous_result` then go through the places."""
    frame = ed.frame
    if frame is None:
        return
    shown = frame.focus.buffer
    workspace = frame.workspace
    if shown.name == DIAGNOSTICS:
        workspace = ed.workspaces.get(shown.locals.get("workspace", -1)) or workspace
    elif shown.file is not None:
        workspace = ed.workspaces.of(shown) or workspace
    buffer = _write_diagnostics(workspace)
    results.use(buffer)
    view = ed.show(buffer, "search", focus=True)
    view.selections.set([(0, 0)])
    view.reveal(0, "top")


def _list_is_stale() -> None:
    """Write the list again, if it is on show: what it lists has changed."""
    kept = lsp.manager()
    kept.list_timer = None
    buffer = ed.buffers.get(DIAGNOSTICS)
    if buffer is None:
        return
    shown = any(
        view.buffer is buffer for frame in ed.frames.values() for view in frame.views.values()
    )
    workspace = ed.workspaces.get(buffer.locals.get("workspace", -1))
    if shown and workspace is not None:
        _write_diagnostics(workspace)
        ed.update_frames()


@diagnostics.diagnostics_changed.add
def _diagnostics_changed(_client: Client, _uri: str) -> None:
    kept = lsp.manager()
    if kept.list_timer is None and ed.buffers.get(DIAGNOSTICS) is not None:
        kept.list_timer = ed.after(0.2, _list_is_stale)


assert LspMode.keymap is not None
for _key, _name in (
    ("C-c l n", "lsp.next_diagnostic"),
    ("C-c l p", "lsp.previous_diagnostic"),
    ("C-c l d", "lsp.diagnostics"),
):
    LspMode.keymap.bind(_key, _name)
