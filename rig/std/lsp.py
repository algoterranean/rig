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
from rig.hooks import mouse_hover, post_command
from rig.keymap import Keymap
from rig.live import run as live
from rig.lsp import answers, diagnostics, positions
from rig.lsp.client import Client, LspError, path_of
from rig.lsp.shape import as_dict
from rig.modes import Mode
from rig.text.buffer import Buffer

LOG = "*lsp-log*"
DIAGNOSTICS = "*diagnostics*"
REFERENCES = "*references*"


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


# -- asking about the place at the cursor ------------------------------------------------


async def _client_for(buffer: Buffer, method: str, what: str) -> Client:
    """The server of BUFFER that is asked METHOD, which is to WHAT.  One that
    is starting is waited for."""
    found = lsp.clients(buffer)
    if not found:
        raise RigError(_why_none(buffer))
    for client in found:
        if client.state == "starting":
            await client.ready()
    client = lsp.client_for(buffer, method)
    if client is None:
        stopped = [client.name for client in found if client.state != "running"]
        if stopped:
            raise RigError(f"The language server {stopped[0]} is not running (lsp.restart)")
        raise RigError(f"No language server of this buffer can {what}")
    return client


def _at(client: Client, buffer: Buffer, pos: int) -> dict[str, Any]:
    """The parameters that name position POS of BUFFER to CLIENT's server."""
    return {
        "textDocument": {"uri": client.documents[buffer].uri},
        "position": positions.position(buffer, pos, client.encoding),
    }


class _Lines:
    """The lines of files, by path: from the buffer of a file that is open,
    and from the file otherwise.  A place that a server names is a count of
    its units into a line, so the line is needed to say where that is."""

    def __init__(self) -> None:
        self._texts: dict[Path, list[str] | Buffer] = {}

    def line(self, path: Path, number: int) -> str:
        found = self._texts.get(path)
        if found is None:
            found = next((b for b in ed.buffers if b.file is not None and b.file == path), None)
            if found is None:
                found = (finding.read_text(path) or "").split("\n")
            self._texts[path] = found
        if isinstance(found, Buffer):
            return found.line_text(number) if 1 <= number <= found.line_count else ""
        return found[number - 1] if 1 <= number <= len(found) else ""


# A place in a file: its path, its line from 1, where in the line it starts
# and ends in characters, and the text of the line.
type _Place = tuple[Path, int, int, int, str]


def _places(client: Client, found: list[tuple[str, dict[str, Any]]]) -> list[_Place]:
    lines = _Lines()
    places: list[_Place] = []
    for uri, where in found:
        path = path_of(uri)
        if path is None:
            continue
        start, end = as_dict(where.get("start")), as_dict(where.get("end"))
        number = int(start.get("line", 0)) + 1
        text = lines.line(path, number)
        column = positions.from_units(text, int(start.get("character", 0)), client.encoding)
        last = len(text)
        if end.get("line", start.get("line")) == start.get("line"):
            last = positions.from_units(text, int(end.get("character", 0)), client.encoding)
        places.append((path, number, column, max(column, last), text))
    return places


class ReferencesMode(live.SpecialMode):
    """The mode of the buffer that lists the places a language server found."""

    name = "references"
    interactive = False
    keymap = Keymap("references")


def _show_places(heading: str, places: list[_Place]) -> None:
    """List PLACES by file in the references buffer, which becomes the one
    that `next_result` and `previous_result` go through."""
    frame = ed.frame
    root: Path | None = frame.workspace.root if frame is not None else None
    by_file: dict[Path, list[_Place]] = {}
    for place in places:
        by_file.setdefault(place[0], []).append(place)
    buffer = live.special_buffer(REFERENCES, ReferencesMode)
    buffer.insert(0, heading + "\n")
    layer = buffer.layer(results.LAYER)
    for path, found in by_file.items():
        name = (
            str(path.relative_to(root))
            if root is not None and path.is_relative_to(root)
            else str(path)
        )
        hits: list[finding.Hit] = []
        for _, number, column, last, text in sorted(found, key=lambda place: place[1:3]):
            # The line as it is but for its indentation, and no longer than a result may be.
            lead = len(text) - len(text.lstrip())
            shown = text[lead : lead + finding.MAX_LINE]
            a, b = (min(max(0, at - lead), len(shown)) for at in (column, last))
            hits.append(finding.Hit(number, column, shown, ((a, b),) if b > a else ()))
        buffer.insert(len(buffer), "\n")
        base = len(buffer)
        text, marks = finding.group(name, str(path), hits)
        buffer.insert(base, text)
        for start, end, props in marks:
            layer.add(base + start, base + end, **props)
    live.finish_special(buffer)
    results.use(buffer)
    view = ed.show(buffer, "search", focus=True)
    view.selections.set([(0, 0)])
    view.reveal(0, "top")


def _name_at(buffer: Buffer, pos: int) -> str:
    """The word at POS, to say what was asked about."""
    found = buffer.syntax.word_at(pos) or (buffer.syntax.word_at(pos - 1) if pos > 0 else None)
    return buffer[found[0] : found[1]] if found is not None else ""


def _count(number: int, what: str) -> str:
    return f"{number} {what}" if number == 1 else f"{number} {what}s"


async def _go_to(method: str, what: str) -> None:
    """Ask METHOD about the name at the cursor, and go to the place that is
    answered; or list the places, if there are several."""
    view = ed.view
    buffer, pos = view.buffer, view.cursor.pos
    client = await _client_for(buffer, method, f"find a {what}")
    answer = await client.request(method, _at(client, buffer, pos))
    places = _places(client, answers.locations(answer))
    name = _name_at(buffer, pos)
    if not places:
        raise RigError(f"No {what} of {name} was found" if name else f"No {what} was found")
    if len(places) == 1:
        path, line, column, _, _ = places[0]
        live.open_location(str(path), line, column)
    else:
        _show_places(f"{_count(len(places), what)} of {name}", places)


@command(name="lsp.definition")
async def lsp_definition() -> None:
    """Go to the definition of the name at the cursor.  `jump_back` returns."""
    await _go_to("textDocument/definition", "definition")


@command(name="lsp.declaration")
async def lsp_declaration() -> None:
    """Go to the declaration of the name at the cursor."""
    await _go_to("textDocument/declaration", "declaration")


@command(name="lsp.type_definition")
async def lsp_type_definition() -> None:
    """Go to the definition of the type of the name at the cursor."""
    await _go_to("textDocument/typeDefinition", "type definition")


@command(name="lsp.implementation")
async def lsp_implementation() -> None:
    """Go to what implements the name at the cursor."""
    await _go_to("textDocument/implementation", "implementation")


@command(name="lsp.references")
async def lsp_references() -> None:
    """List every use of the name at the cursor, in a buffer that
    `next_result` and `previous_result` go through."""
    view = ed.view
    buffer, pos = view.buffer, view.cursor.pos
    client = await _client_for(buffer, "textDocument/references", "find references")
    params = {**_at(client, buffer, pos), "context": {"includeDeclaration": True}}
    answer = await client.request("textDocument/references", params)
    places = _places(client, answers.locations(answer))
    name = _name_at(buffer, pos)
    if not places:
        raise RigError(f"No reference to {name} was found" if name else "No reference was found")
    files = len({place[0] for place in places})
    _show_places(f"{_count(len(places), 'reference')} to {name} in {_count(files, 'file')}", places)


# -- hover (doc/LSP.md 6) --------------------------------------------------------------

HOVER = "hover"  # the owner of a popup that `lsp.hover` showed
MOUSE_HOVER = "hover-mouse"  # and of one that the pointer brought
HOVER_LINES = 40


async def _known_of(buffer: Buffer, pos: int, *, quiet: bool = False) -> tuple[str, int]:
    """What is known of position POS: what is wrong there, then what the
    server says of the name there.  With it, where the popup is anchored.
    With QUIET, a server that cannot be asked is not an error."""
    parts: list[str] = []
    wrong = diagnostics.at(buffer, pos)
    if wrong is not None:
        parts.append(f"{diagnostics.NAMES[wrong.severity]}: {wrong.help}")
    anchor = pos
    word = buffer.syntax.word_at(pos)
    if word is not None:
        anchor = word[0]
    answer: Any = None
    if quiet:
        client = lsp.client_for(buffer, "textDocument/hover")
        if client is not None:
            try:
                answer = await client.request("textDocument/hover", _at(client, buffer, pos))
            except LspError:
                answer = None
    elif wrong is None or lsp.client_for(buffer, "textDocument/hover") is not None:
        client = await _client_for(buffer, "textDocument/hover", "say what a name is")
        answer = await client.request("textDocument/hover", _at(client, buffer, pos))
    else:
        client = None
    found = as_dict(answer)
    said = answers.plain(found.get("contents")) if found else ""
    if said:
        lines = said.split("\n")
        if len(lines) > HOVER_LINES:
            lines = [*lines[:HOVER_LINES], "…"]
        parts.append("\n".join(lines))
        if client is not None and found.get("range"):
            anchor = positions.span(buffer, found["range"], client.encoding)[0]
    return "\n\n".join(parts), anchor


@command(name="lsp.hover")
async def lsp_hover() -> None:
    """Show what is known of the name at the cursor, in a popup there: its
    documentation, and what a language server says is wrong with it."""
    view = ed.view
    buffer, pos = view.buffer, view.cursor.pos
    tick = buffer.tick
    said, anchor = await _known_of(buffer, pos)
    if not said:
        raise RigError("Nothing is known of this place")
    if buffer.changed_since(tick) or view.buffer is not buffer:
        return
    view.frame.show_popup(view, anchor, [], -1, doc=said, owner=HOVER)


@post_command.add
def _close_hover(command: Any) -> None:
    """Any command but `lsp.hover` closes what hover showed."""
    frame = ed.frame
    popup = frame.popup if frame is not None else None
    if frame is None or popup is None or popup.owner not in (HOVER, MOUSE_HOVER):
        return
    if getattr(command, "name", "") != "lsp.hover" or popup.owner == MOUSE_HOVER:
        frame.hide_popup(popup)


async def _hover_by_mouse(view: Any, pos: int, asked: int) -> None:
    buffer: Buffer = view.buffer
    frame = view.frame
    tick = buffer.tick
    said, anchor = await _known_of(buffer, pos, quiet=True)
    if (
        not said
        or lsp.manager().hovers != asked
        or buffer.changed_since(tick)
        or view.buffer is not buffer
        or frame.focus is not view
        or frame.popup is not None  # a list that a command opened is not replaced
    ):
        return
    frame.show_popup(view, anchor, [], -1, doc=said, owner=MOUSE_HOVER)
    ed.update_frames()


@mouse_hover.add
def _mouse_hover(view: Any, pos: int | None) -> None:
    """The pointer has come to rest at POS of VIEW, or (None) has moved away."""
    kept = lsp.manager()
    kept.hovers += 1
    frame = view.frame
    popup = frame.popup
    if popup is not None and popup.owner == MOUSE_HOVER:
        frame.hide_popup(popup)
    buffer: Buffer = view.buffer
    if pos is None or frame.popup is not None or frame.focus is not view:
        return
    if not lsp.clients(buffer) or pos >= len(buffer):
        return
    if diagnostics.at(buffer, pos) is None and buffer.syntax.word_at(pos) is None:
        return  # nothing is asked about a space
    ed.start_task(
        _hover_by_mouse(view, pos, kept.hovers), name="language server hover", frame=frame
    )


for _key, _name in (
    ("M-.", "lsp.definition"),
    ("M-?", "lsp.references"),
    ("C-c l h", "lsp.hover"),
    ("C-c l t", "lsp.type_definition"),
    ("C-c l i", "lsp.implementation"),
    ("C-c l D", "lsp.declaration"),
):
    LspMode.keymap.bind(_key, _name)
