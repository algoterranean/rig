"""Language servers (doc/LSP.md): the mode of a buffer that has one, and the
commands and keys of the client."""

from __future__ import annotations

from rig import lsp
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import run as live
from rig.lsp.client import Client
from rig.modes import Mode
from rig.text.buffer import Buffer

LOG = "*lsp-log*"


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
