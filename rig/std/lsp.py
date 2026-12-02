"""Language servers (doc/LSP.md): the mode of a buffer that has one, and the
commands and keys of the client."""

from __future__ import annotations

import weakref
from pathlib import Path
from typing import Any

from rig import lsp, results
from rig import search as finding
from rig.commands import command
from rig.completion import Candidate
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import mouse_hover, post_command
from rig.keymap import Keymap
from rig.live import run as live
from rig.lsp import answers, diagnostics, edits, positions
from rig.lsp.client import Client, LspError, on_request, path_of
from rig.lsp.servers import GROUP
from rig.lsp.shape import as_dict, as_list
from rig.modes import Mode
from rig.options import Option
from rig.snippets import Snippet
from rig.text.buffer import Buffer, about_to_save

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
    # They are taken out of the table, so that which servers the buffer has,
    # and the command that runs each, are read again from the options: a
    # server that `lsp_servers` no longer names is not started.
    others = {other for client in found for other in client.documents if other is not buffer}
    for client in found:
        manager.forget(client)
    for other in others:
        manager.attach(other, again=True)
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


# A diagnostic and the column that it starts at, in characters.
type _Listed = tuple[diagnostics.Diagnostic, int]


def _listed(workspace: Any) -> list[tuple[str, str, list[_Listed]]]:
    """What the servers of WORKSPACE say, by file: the name that the file is
    listed under, its path, and its diagnostics in the order of the text."""
    lines = _Lines()
    by_file: dict[str, list[_Listed]] = {}
    for client in diagnostics.clients_of(ed, workspace):
        for uri, found in client.diagnostics.items():
            path = path_of(uri)
            if path is None:
                continue
            for sent in found:
                item = diagnostics.parse(sent, client.name)
                # A server counts into the line in its own units, which are
                # not characters where the line has one outside the BMP.
                units = int(as_dict(item.range.get("start")).get("character", 0))
                text = lines.line(path, item.line)
                column = positions.from_units(text, units, client.encoding)
                by_file.setdefault(str(path), []).append((item, column))
    root: Path | None = workspace.root
    listed: list[tuple[str, str, list[_Listed]]] = []
    for file, found in sorted(by_file.items()):
        name = file
        if root is not None and Path(file).is_relative_to(root):
            name = str(Path(file).relative_to(root))
        found.sort(key=lambda found: (found[0].line, found[0].severity))
        listed.append((name, file, found))
    return listed


def _write_diagnostics(workspace: Any) -> Buffer:
    """Write the list of WORKSPACE's diagnostics, keeping the place that
    `next_result` had come to."""
    held = ed.buffers.get(DIAGNOSTICS)
    last: Any = held.locals.get("result_at") if held is not None else None
    came_to = last.get("jump") if last is not None else None
    buffer = live.special_buffer(DIAGNOSTICS, DiagnosticsMode)
    buffer.locals["workspace"] = workspace.id
    listed = _listed(workspace)
    errors = sum(item.severity == diagnostics.ERROR for _, _, found in listed for item, _ in found)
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
                item.line, column, f"{diagnostics.NAMES[item.severity]}: {item.summary}", ()
            )
            for item, column in found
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


# -- completion (doc/LSP.md 8) ---------------------------------------------------------

Option(
    "lsp_complete_while_typing",
    bool,
    False,
    "Whether a language server's completions are listed while a name is typed, "
    "without `lsp.complete` being run.",
    group=GROUP,
)

COMPLETION = "completion"  # the owner of the popup of candidates
RESOLVE_TIMEOUT = 1.0  # seconds that accepting waits for a candidate's extra edits

completion_keymap = Keymap("lsp-completion")
for _key, _name in (
    ("<down>", "lsp.complete.next"),
    ("C-n", "lsp.complete.next"),
    ("<up>", "lsp.complete.previous"),
    ("C-p", "lsp.complete.previous"),
    ("<return>", "lsp.complete.accept"),
    ("<tab>", "lsp.complete.accept"),
    ("<escape>", "lsp.complete.cancel"),
    ("C-g", "lsp.complete.cancel"),
):
    completion_keymap.bind(_key, _name)

# Commands that change what has been typed of the name: the list is narrowed.
TYPING = ("self_insert", "delete_backward_char", "insert_text")
LIST_COMMANDS = (
    "lsp.complete",
    "lsp.complete.next",
    "lsp.complete.previous",
    "lsp.complete.accept",
    "lsp.complete.cancel",
)


class _Completing:
    """The list of a server's candidates, while it is shown in a view."""

    def __init__(self, view: Any, client: Client, anchor: int, then: positions.Then) -> None:
        buffer: Buffer = view.buffer
        self.view = view
        self.buffer = buffer
        self.client = client
        # The text as it was when the server was asked for `items`, whose
        # ranges are places in that text.
        self.then: positions.Then | None = then
        # Where what is being completed starts.  Text typed there stays after it.
        self.anchor = buffer.marker(anchor)
        self.items: list[answers.Completion] = []
        self.shown: list[answers.Completion] = []
        self.incomplete = False
        self.popup: Any = None
        self.asked = 0  # goes up with each question about the candidate that is chosen
        self.asking = False  # the server is being asked for the list again

    @property
    def typed(self) -> str:
        return self.buffer[self.anchor.pos : self.view.cursor.pos]

    @property
    def chosen(self) -> answers.Completion | None:
        at = self.popup.selected if self.popup is not None else -1
        return self.shown[at] if 0 <= at < len(self.shown) else None


# The list of each view that has one, and the views whose list is being
# asked for without a command having asked.  Evaluating this module again
# must not lose either.
_completing: weakref.WeakKeyDictionary[Any, _Completing] = (
    globals().get("_completing") or weakref.WeakKeyDictionary()
)
# The question that each view waits for an answer to: an object that no other
# question has.  A view is taken out when the user does something other than
# typing, and the answer to its question is then not shown.
_unasked: weakref.WeakKeyDictionary[Any, object] = (
    globals().get("_unasked") or weakref.WeakKeyDictionary()
)


def _close_completion(view: Any) -> None:
    session = _completing.pop(view, None)
    if session is None:
        return
    session.asked += 1
    popup, session.popup = session.popup, None
    if popup is not None:
        view.frame.hide_popup(popup)
    session.anchor.detach()
    if session.then is not None:
        session.then.close()
        session.then = None


def _word_start(buffer: Buffer, pos: int) -> int:
    """Where the name that ends at POS starts: POS itself, if none does."""
    is_word = buffer.syntax.table.is_word
    start = pos
    while start > 0 and is_word(buffer[start - 1]):
        start -= 1
    return start


def _anchor_of(buffer: Buffer, then: positions.Then, found: list[answers.Completion]) -> int:
    """Where what the candidates complete starts: where the first of them
    that names a range says, and else the start of the name before the place
    that the server was asked about."""
    pos = then.start
    for item in found:
        where = answers.insertion(item.item)[2]
        if where is not None:
            start = then.span(where, typed_inside=True)[0]
            if buffer.line_of(start) == buffer.line_of(pos) and start <= pos:
                return start
            break
    return _word_start(buffer, pos)


def _show_candidates(session: _Completing, *, keep: bool = False, wait: bool = False) -> bool:
    """Show the candidates that match what is typed, with the best of them
    chosen; or, with KEEP, with the one that was chosen still chosen.  False,
    and the list is closed, if none matches, or if the only one is what is
    typed already.  With WAIT, which is for when the server is being asked
    again, a list that none matches is hidden and not closed."""
    view = session.view
    typed = session.typed
    was = session.chosen
    session.shown = answers.matching(session.items, typed)
    done = len(session.shown) == 1 and answers.insertion(session.shown[0].item)[0] == typed
    if done or not (session.shown or wait):
        _close_completion(view)
        return False
    if not session.shown:
        session.asked += 1
        popup, session.popup = session.popup, None
        if popup is not None:
            view.frame.hide_popup(popup)
        return True
    items = [Candidate(item.label, item.note) for item in session.shown]
    selected = session.shown.index(was) if keep and was in session.shown else 0
    popup = session.popup
    if popup is None or view.frame.popup is not popup:
        session.popup = view.frame.show_popup(
            view, session.anchor.pos, items, selected, keymap=completion_keymap, owner=COMPLETION
        )
    else:
        popup.items = items
        popup.selected = selected
        view.frame.popup_changed()
    _describe_chosen(session)
    return True


def _describe_chosen(session: _Completing) -> None:
    """Put what is known of the chosen candidate beside the list, asking the
    server for it if it did not come with the list."""
    chosen = session.chosen
    popup = session.popup
    if chosen is None or popup is None:
        return
    session.asked += 1
    popup.doc = answers.documentation(chosen.item)
    session.view.frame.popup_changed()
    provider = as_dict(session.client.capabilities.get("completionProvider"))
    if "documentation" in chosen.item or not provider.get("resolveProvider"):
        return
    if chosen.item.get("_resolved"):
        return
    ed.start_task(
        _resolve_chosen(session, chosen, session.asked),
        name="language server completion",
        frame=session.view.frame,
    )


async def _resolve(client: Client, item: dict[str, Any], limit: float) -> None:
    """Ask the server for the rest of ITEM, and add it to ITEM."""
    if item.get("_resolved"):
        return
    sent = {key: value for key, value in item.items() if key != "_resolved"}
    try:
        more = as_dict(await client.request("completionItem/resolve", sent, timeout=limit))
    except LspError:
        return
    item.update(more)
    item["_resolved"] = True


async def _resolve_chosen(session: _Completing, chosen: answers.Completion, asked: int) -> None:
    await _resolve(session.client, chosen.item, float(ed.options.lsp_timeout))
    if session.asked == asked and session.popup is not None and session.chosen is chosen:
        session.popup.doc = answers.documentation(chosen.item)
        session.view.frame.popup_changed()
        ed.update_frames()


async def _complete(
    view: Any, *, trigger: str = "", quiet: bool = False, question: object = None
) -> None:
    """Ask for the candidates at VIEW's cursor and list them.  With QUIET,
    which is how the list comes while a name is typed, nothing is said if
    there are none, and typing on while the server answers does no harm.
    QUESTION is then what `_unasked` has for the view while the answer is
    still wanted."""
    buffer: Buffer = view.buffer
    pos = view.cursor.pos
    if quiet:
        client = lsp.client_for(buffer, "textDocument/completion")
        if client is None:
            return
    else:
        client = await _client_for(buffer, "textDocument/completion", "complete a name")
    params = _at(client, buffer, pos)
    params["context"] = (
        {"triggerKind": 2, "triggerCharacter": trigger} if trigger else {"triggerKind": 1}
    )
    then = positions.Then(buffer, pos, client.encoding)
    kept = False
    try:
        try:
            answer = await client.request("textDocument/completion", params)
        except LspError:
            if quiet:
                return
            raise
        if quiet and _unasked.get(view) is not question:
            return  # the user has done something else since: the list is not wanted
        now = view.cursor.pos
        is_word = buffer.syntax.table.is_word
        if (
            view.buffer is not buffer
            or not then.valid
            or not then.start <= now <= then.end
            or not all(is_word(ch) for ch in buffer[then.start : then.end])
        ):
            return  # the cursor has gone elsewhere: the answer is of another place
        found, incomplete = answers.completions(answer)
        if not found:
            if not quiet:
                raise RigError("No completions")
            return
        _close_completion(view)
        session = _Completing(view, client, _anchor_of(buffer, then, found), then)
        kept = True
        session.items, session.incomplete = found, incomplete
        _completing[view] = session
        if not _show_candidates(session) and not quiet:
            raise RigError("No completions")
    finally:
        if not kept:
            then.close()


@command(name="lsp.complete")
async def lsp_complete() -> None:
    """List the language server's completions of what is before the cursor.
    Typing narrows the list, `<return>` or `<tab>` accepts the chosen one,
    and `<escape>` closes the list."""
    await _complete(ed.view)


def _move_choice(delta: int) -> None:
    session = _completing.get(ed.view)
    if session is None or session.popup is None:
        return
    session.popup.selected = (session.popup.selected + delta) % len(session.shown)
    ed.view.frame.popup_changed()
    _describe_chosen(session)


@command(name="lsp.complete.next")
def lsp_complete_next() -> None:
    """Choose the next candidate of the list."""
    _move_choice(1)


@command(name="lsp.complete.previous")
def lsp_complete_previous() -> None:
    """Choose the candidate before this one."""
    _move_choice(-1)


@command(name="lsp.complete.cancel")
def lsp_complete_cancel() -> None:
    """Close the list of candidates, and leave the text as it is."""
    _close_completion(ed.view)


def _edits_as_was(
    then: positions.Then | None, sent: list[Any], main: tuple[int, int]
) -> list[edits.Edit] | None:
    """SENT, the edits that a candidate needs elsewhere, as edits to the
    text as it is now: None if they cannot be made, which is so if the text
    has changed in a way that leaves their places unknown, or if one of them
    is in MAIN, the range that the candidate itself replaces."""
    if then is None or not then.valid:
        return None
    found: list[edits.Edit] = []
    for sent_edit in sent:
        edit = as_dict(sent_edit)
        start, end = then.span(as_dict(edit.get("range")), typed_inside=False)
        if start < main[1] and end > main[0]:
            return None
        found.append((start, end, str(edit.get("newText", ""))))
    return found


def _free(edit: edits.Edit, others: list[edits.Edit]) -> bool:
    """Whether EDIT changes nothing that one of OTHERS changes."""
    return all(edit[1] <= other[0] or other[1] <= edit[0] for other in others)


@command(name="lsp.complete.accept")
async def lsp_complete_accept() -> None:
    """Put the chosen candidate in the text: its own edit, and whatever
    else it needs elsewhere, such as an import."""
    view = ed.view
    session = _completing.get(view)
    chosen = session.chosen if session is not None else None
    if session is None or chosen is None:
        _close_completion(view)
        return
    buffer, client, item = session.buffer, session.client, chosen.item
    typed = session.typed
    anchor = buffer.marker(session.anchor.pos)
    # The ranges of the candidate are places in the text as it was when the
    # list was asked for, and more may have been typed since.
    then, session.then = session.then, None
    _close_completion(view)
    try:
        provider = as_dict(client.capabilities.get("completionProvider"))
        if "additionalTextEdits" not in item and provider.get("resolveProvider"):
            tick = buffer.tick
            await _resolve(client, item, RESOLVE_TIMEOUT)
            if buffer.changed_since(tick):
                item = {**item, "additionalTextEdits": None}  # of text that has changed (L7)
        if view.buffer is not buffer:
            return
        text, is_snippet, where = answers.insertion(item)
        cursor = view.cursor.pos
        # What the candidate replaces: the range that the server named, both
        # ends of it, or else what has been typed of the name.
        first, last = min(anchor.pos, cursor), cursor
        if where is not None and then is not None and then.valid:
            first, last = then.span(where, typed_inside=True)
            first, last = min(first, cursor), max(last, cursor)
        changes: list[edits.Edit] = []
        extra = as_list(item.get("additionalTextEdits"))
        if extra:
            found = _edits_as_was(then, extra, (first, last))
            try:
                changes = edits.ordered(found) if found is not None else []
            except edits.EditError:
                found = None
            if found is None:
                ed.message(
                    "The text has changed since the list was asked for: "
                    "what the candidate needs elsewhere was not added"
                )
        # The other cursors that have the same thing typed before them, and
        # after them what the candidate replaces after this one, get the
        # candidate's text.  A snippet is filled in at the primary cursor only.
        from rig.snippets import body

        plain = body.plain(body.parse(text)) if is_snippet else text
        after = buffer[cursor:last]
        for sel in view.selections:
            head = sel.head.pos
            if sel is view.selections.primary or not sel.empty or not typed:
                continue
            if buffer[max(0, head - len(typed)) : head] != typed:
                continue
            end = head + len(after) if buffer[head : head + len(after)] == after else head
            other = (head - len(typed), end, plain)
            if _free(other, [(first, last, ""), *changes]):
                changes.append(other)
        # From the end of the text to its start, so that no change moves the
        # place of one that is still to be made.  Those before the candidate
        # move the candidate.
        moved = 0
        for start, end, new in edits.ordered(changes):
            size = len(buffer)
            buffer.replace(start, end, new)
            if end <= first:
                moved += len(buffer) - size
        first, last = first + moved, last + moved
        if is_snippet:
            from rig.std.snippets import expand

            expand(view, Snippet("completion", text), first, last)
        else:
            size = len(buffer)
            buffer.replace(first, last, text)
            view.selections.primary.move_to(last + len(buffer) - size)
    finally:
        anchor.detach()
        if then is not None:
            then.close()


def _narrow(view: Any, session: _Completing) -> None:
    """What is typed of the name has changed: narrow the list, or close it.
    The server is asked again if it said that its list was not all of them,
    and if the places of its answer are no longer known."""
    buffer = session.buffer
    cursor = view.cursor.pos
    is_word = buffer.syntax.table.is_word
    left = cursor < session.anchor.pos or buffer.line_of(cursor) != buffer.line_of(
        session.anchor.pos
    )
    if left or (cursor > session.anchor.pos and not is_word(buffer[cursor - 1])):
        _close_completion(view)
        return
    again = session.incomplete or session.then is None or not session.then.valid
    if not _show_candidates(session, wait=again):
        return
    if again and not session.asking:
        session.asking = True
        ed.start_task(_ask_again(view, session), name="language server completion")


async def _ask_again(view: Any, session: _Completing) -> None:
    """Ask the server for the list again, for what is typed now, until it
    has answered for what is typed when its answer comes."""
    buffer, client = session.buffer, session.client
    try:
        while _completing.get(view) is session:
            typed = session.typed
            then = positions.Then(buffer, view.cursor.pos, client.encoding)
            params = _at(client, buffer, then.start)
            # 3 is for a list that was incomplete.
            params["context"] = {"triggerKind": 3 if session.incomplete else 1}
            try:
                answer = await client.request("textDocument/completion", params)
            except LspError:
                then.close()
                break
            if _completing.get(view) is not session:
                then.close()
                return
            if not then.valid:
                continue  # the text changed elsewhere meanwhile: its places are not known
            if session.then is not None:
                session.then.close()
            session.then = then
            session.items, session.incomplete = answers.completions(answer)
            stale = session.incomplete and session.typed != typed
            _show_candidates(session, keep=True, wait=stale)
            ed.update_frames()
            if not stale:
                return
    finally:
        session.asking = False
    if _completing.get(view) is session and session.popup is None:
        _close_completion(view)  # nothing is shown, and nothing more is asked
        ed.update_frames()


async def _complete_unasked(view: Any, trigger: str, question: object) -> None:
    try:
        await _complete(view, trigger=trigger, quiet=True, question=question)
    finally:
        if _unasked.get(view) is question:
            del _unasked[view]
    ed.update_frames()


@post_command.add
def _watch_completion(command: Any) -> None:
    """After each command: narrow the list if the command typed, close it if
    the command did anything else, and open it if the option says to."""
    frame = ed.frame
    if frame is None:
        return
    name = getattr(command, "name", "")
    if name not in TYPING:
        # The user has turned to something else, or has said to stop: a
        # list that typing asked for is not shown when it comes.
        for view in [view for view in _unasked if view.frame is frame]:
            del _unasked[view]
    for view, session in list(_completing.items()):
        if (
            view.frame is not frame
            or frame.focus is not view
            or view.buffer is not session.buffer
            or frame.popup is not session.popup
            or name not in (*TYPING, *LIST_COMMANDS)
        ):
            _close_completion(view)
        elif name in TYPING:
            _narrow(view, session)
    view = frame.focus
    buffer: Buffer = view.buffer
    if name != "self_insert" or view in _completing or view in _unasked or frame.popup is not None:
        return
    if not buffer.options.get("lsp_complete_while_typing", False):
        return
    client = lsp.client_for(buffer, "textDocument/completion")
    pos = view.cursor.pos
    if client is None or pos == 0:
        return
    typed = buffer[pos - 1]
    provider = as_dict(client.capabilities.get("completionProvider"))
    triggers = as_list(provider.get("triggerCharacters"))
    if typed in triggers or buffer.syntax.table.is_word(typed):
        question = _unasked[view] = object()
        ed.start_task(
            _complete_unasked(view, typed if typed in triggers else "", question),
            name="language server completion",
            frame=frame,
        )


# -- signature help ---------------------------------------------------------------------

SIGNATURE = "signature"  # the owner of the popup that shows a call's parameters

# The views in which a call is being written, and where the popup is anchored in each.
_signing: weakref.WeakKeyDictionary[Any, Any] = (
    globals().get("_signing") or weakref.WeakKeyDictionary()
)


# The question about a call that each view waits for an answer to, as
# `_unasked` is for the list of candidates.
_signature_asked: weakref.WeakKeyDictionary[Any, object] = (
    globals().get("_signature_asked") or weakref.WeakKeyDictionary()
)


def _close_signature(view: Any) -> None:
    _signature_asked.pop(view, None)
    anchor = _signing.pop(view, None)
    if anchor is not None:
        anchor.detach()
    popup = view.frame.popup
    if popup is not None and popup.owner == SIGNATURE:
        view.frame.hide_popup(popup)


async def _signature(view: Any, *, trigger: str = "", quiet: bool = True) -> None:
    """Ask which call is being written at VIEW's cursor, and show it."""
    buffer: Buffer = view.buffer
    frame = view.frame
    if quiet:
        client = lsp.client_for(buffer, "textDocument/signatureHelp")
        if client is None:
            return
    else:
        client = await _client_for(buffer, "textDocument/signatureHelp", "say what a call takes")
    pos = view.cursor.pos
    tick = buffer.tick
    params = _at(client, buffer, pos)
    again = view in _signing
    params["context"] = {
        "triggerKind": 2 if trigger else (3 if again else 1),
        "isRetrigger": again,
        **({"triggerCharacter": trigger} if trigger else {}),
    }
    question = _signature_asked[view] = object()
    try:
        answer = await client.request("textDocument/signatureHelp", params)
    except LspError:
        if quiet:
            return
        raise
    if _signature_asked.get(view) is not question:
        return  # asked again since, or the user said to stop
    del _signature_asked[view]
    if buffer.changed_since(tick) or view.buffer is not buffer or view.cursor.pos != pos:
        return  # asked again by the command that moved on
    said = answers.signature(answer, client.encoding)
    if not said:
        _close_signature(view)
        if not quiet:
            raise RigError("No call is being written here")
        return
    if view not in _signing:
        _signing[view] = buffer.marker(pos)
    popup = frame.popup
    if popup is not None and popup.owner not in (SIGNATURE, HOVER, MOUSE_HOVER):
        return  # the list of candidates has the frame's one popup: it is shown when that closes
    if popup is not None and popup.owner == SIGNATURE:
        popup.doc = said
        frame.popup_changed()
    else:
        frame.show_popup(view, _signing[view].pos, [], -1, doc=said, owner=SIGNATURE)
    ed.update_frames()


@command(name="lsp.signature")
async def lsp_signature() -> None:
    """Show the parameters of the call that the cursor is in, with the one
    that is being written marked.  It is shown by itself when `(` is typed."""
    await _signature(ed.view, quiet=False)


@post_command.add
def _watch_signature(command: Any) -> None:
    """After each command: ask again while a call is being written, and ask
    for the first time when what the server said opens a call is typed."""
    frame = ed.frame
    if frame is None:
        return
    name = getattr(command, "name", "")
    view = frame.focus
    for other in list(_signing):
        if other is not view or other.buffer is not _signing[other].buffer:
            _close_signature(other)
    if name in ("keyboard_quit", "lsp.complete.cancel"):
        # Also when nothing is shown yet: the answer that is on its way is not wanted.
        _close_signature(view)
        return
    buffer: Buffer = view.buffer
    trigger = ""
    if name == "self_insert" and view.cursor.pos > 0:
        client = lsp.client_for(buffer, "textDocument/signatureHelp")
        provider = as_dict(client.capabilities.get("signatureHelpProvider")) if client else {}
        typed = buffer[view.cursor.pos - 1]
        if typed in as_list(provider.get("triggerCharacters")):
            trigger = typed
    if trigger or (view in _signing and name != "lsp.signature"):
        ed.start_task(
            _signature(view, trigger=trigger), name="language server signature", frame=frame
        )


for _key, _name in (("C-M-i", "lsp.complete"), ("C-c l s", "lsp.signature")):
    LspMode.keymap.bind(_key, _name)


# -- edits to several files (doc/LSP.md 9.2) -----------------------------------------------


def _buffer_of(path: Path) -> Buffer | None:
    return next((b for b in ed.buffers if b.file is not None and b.file == path), None)


def _apply_workspace_edit(client: Client, edit: Any) -> tuple[int, int, int]:
    """Make the changes of a `WorkspaceEdit` from CLIENT's server.  Returns
    how many places changed, in how many buffers, and how many of those
    buffers were opened for it and are left unsaved (L10).

    Everything is checked before anything is changed: if one document
    cannot be edited, none is.
    """
    client.flush()
    plan: list[tuple[Buffer, list[Any]]] = []
    opened: list[Buffer] = []
    try:
        for uri, version, changes in edits.documents(edit):
            path = path_of(uri)
            if path is None:
                raise edits.EditError(
                    f"The language server asked to change {uri}, which is no file"
                )
            buffer = _buffer_of(path)
            if buffer is None:
                if not path.is_file():
                    raise edits.EditError(
                        f"The language server asked to change {path}, which is not there"
                    )
                buffer = ed.buffers.visit(path)
                opened.append(buffer)
            document = client.documents.get(buffer)
            if version is not None and document is not None and document.opened:
                if version != document.version:
                    raise edits.EditError(
                        f"{buffer.name} has changed since the language server looked at it"
                    )
            buffer.check_writable()
            edits.ordered(edits.spans(buffer, changes, client.encoding))  # refused if they overlap
            plan.append((buffer, changes))
    except Exception:
        for buffer in opened:
            ed.buffers.kill(buffer)
        raise
    places = touched = 0
    for buffer, changes in plan:
        with buffer.undo.group():
            made = edits.apply(buffer, changes, client.encoding)
        places += made
        touched += made > 0
    unsaved = sum(1 for buffer in opened if buffer.modified)
    for buffer in opened:
        if not buffer.modified:
            ed.buffers.kill(buffer)  # nothing in it changed after all
    ed.update_frames()
    return places, touched, unsaved


def _changed(places: int, touched: int, unsaved: int) -> str:
    said = f"{_count(places, 'place')} in {_count(touched, 'buffer')}"
    if unsaved:
        opened = (
            "1 was opened for it and is"
            if unsaved == 1
            else f"{unsaved} were opened for it and are"
        )
        said += f"; {opened} not saved"
    return said


@on_request("workspace/applyEdit")
def _apply_edit_asked(client: Client, params: Any) -> Any:
    """The server asks for an edit to be made: what a command of its does."""
    sent = as_dict(params)
    try:
        places, touched, unsaved = _apply_workspace_edit(client, sent.get("edit"))
    except RigError as exc:
        ed.message(str(exc), kind="error")
        return {"applied": False, "failureReason": str(exc)}
    label = str(sent.get("label") or client.name)
    ed.message(f"{label}: {_changed(places, touched, unsaved)}")
    return {"applied": True}


# -- rename (doc/LSP.md 9.3) -----------------------------------------------------------


@command(name="lsp.rename")
async def lsp_rename() -> None:
    """Rename what the cursor is on, wherever the language server finds it.
    The new name is asked for.  A file that is changed and was not open is
    opened, and is left unsaved."""
    view = ed.view
    buffer: Buffer = view.buffer
    client = await _client_for(buffer, "textDocument/rename", "rename")
    here = buffer.marker(view.cursor.pos)
    try:
        name = _name_at(buffer, here.pos)
        if as_dict(client.capabilities.get("renameProvider")).get("prepareProvider"):
            prepared = await client.request(
                "textDocument/prepareRename", _at(client, buffer, here.pos)
            )
            if prepared is None:
                raise RigError("What the cursor is on cannot be renamed")
            found = as_dict(prepared)
            where = as_dict(found.get("range")) or (found if "start" in found else {})
            if found.get("placeholder"):
                name = str(found["placeholder"])
            elif where:
                start, end = positions.span(buffer, where, client.encoding)
                name = buffer[start:end]
        if not name:
            raise RigError("There is no name at the cursor to rename")
        new = await ed.minibuffer.read(f"Rename {name} to: ", history="lsp-rename", initial=name)
        if not new.strip() or new == name:
            ed.message("Not renamed")
            return
        tick = buffer.tick
        params = {**_at(client, buffer, here.pos), "newName": new}
        answer = await client.request("textDocument/rename", params)
        if buffer.changed_since(tick):
            raise RigError(
                "The text changed while the language server was asked; nothing was renamed"
            )
        if not answer:
            raise RigError(f"The language server found nothing to rename for {name}")
        places, touched, unsaved = _apply_workspace_edit(client, answer)
        if not places:
            raise RigError(f"The language server found nothing to rename for {name}")
        ed.message(f"Renamed {name} to {new}: {_changed(places, touched, unsaved)}")
    finally:
        here.detach()


# -- formatting ------------------------------------------------------------------------

Option(
    "lsp_format_on_save",
    bool,
    False,
    "Whether a buffer is formatted by its language server before `files.save` writes it.",
    project=True,
    group=GROUP,
)
SAVE_TIMEOUT = 2.0  # seconds that a save waits for a formatter


async def _format(
    buffer: Buffer, region: tuple[int, int] | None = None, *, limit: float | None = None
) -> int | None:
    """Have a language server format BUFFER, or only REGION of it if a
    server can do that.  Returns how many places changed, or None if no
    server of the buffer formats."""
    client = lsp.client_for(buffer, "textDocument/rangeFormatting") if region else None
    method = "textDocument/rangeFormatting"
    if client is None:
        client = lsp.client_for(buffer, "textDocument/formatting")
        method = "textDocument/formatting"
        region = None
    if client is None:
        return None
    params: dict[str, Any] = {
        "textDocument": {"uri": client.documents[buffer].uri},
        "options": {
            "tabSize": int(buffer.options.tab_width),
            "insertSpaces": not buffer.options.indent_with_tabs,
        },
    }
    if region is not None:
        params["range"] = positions.range_of(buffer, region[0], region[1], client.encoding)
    tick = buffer.tick
    answer = await client.request(method, params, timeout=limit)
    if buffer.changed_since(tick):
        raise RigError("The text changed while it was being formatted; nothing was changed")
    with buffer.undo.group():
        return edits.apply(buffer, as_list(answer), client.encoding)


@command(name="lsp.format")
async def lsp_format() -> None:
    """Have the language server format the selection, if there is one and
    the server can format a part, and the whole buffer otherwise."""
    view = ed.view
    buffer: Buffer = view.buffer
    for client in lsp.clients(buffer):
        if client.state == "starting":
            await client.ready()
    primary = view.selections.primary
    region = None if primary.empty else (primary.start, primary.end)
    made = await _format(buffer, region)
    if made is None:
        if not lsp.clients(buffer):
            raise RigError(_why_none(buffer))
        raise RigError("No language server of this buffer can format")
    ed.message(f"Formatted: {_count(made, 'place')} changed" if made else "Already formatted")


@about_to_save.add
async def _format_before_save(buffer: Buffer) -> None:
    """`files.save` is about to write BUFFER: format it first, if the option
    says to.  A server that is slow is not waited for."""
    if not buffer.options.get("lsp_format_on_save", False) or not lsp.clients(buffer):
        return
    try:
        await _format(buffer, limit=SAVE_TIMEOUT)
    except RigError as exc:
        ed.message(f"Saved without formatting: {exc}")


# -- code actions ------------------------------------------------------------------------

ACTIONS = "actions"  # the owner of the popup of actions

actions_keymap = Keymap("lsp-actions")
for _key, _name in (
    ("<down>", "lsp.code_action.next"),
    ("C-n", "lsp.code_action.next"),
    ("<up>", "lsp.code_action.previous"),
    ("C-p", "lsp.code_action.previous"),
    ("<return>", "lsp.code_action.accept"),
    ("<escape>", "lsp.code_action.cancel"),
    ("C-g", "lsp.code_action.cancel"),
):
    actions_keymap.bind(_key, _name)

ACTION_COMMANDS = (
    "lsp.code_action",
    "lsp.code_action.next",
    "lsp.code_action.previous",
    "lsp.code_action.accept",
    "lsp.code_action.cancel",
)

# The actions that are listed in each view that lists some: the popup, and
# for each line of it the server and the action.
_acting: weakref.WeakKeyDictionary[Any, tuple[Any, list[tuple[Client, dict[str, Any]]]]] = (
    globals().get("_acting") or weakref.WeakKeyDictionary()
)


def _close_actions(view: Any) -> None:
    found = _acting.pop(view, None)
    if found is not None:
        view.frame.hide_popup(found[0])


@command(name="lsp.code_action")
async def lsp_code_action() -> None:
    """List what the language servers offer to do about the selection, or
    about the place of the cursor and what is wrong there.  `<return>` does
    the chosen one."""
    view = ed.view
    buffer: Buffer = view.buffer
    primary = view.selections.primary
    start, end = primary.start, primary.end
    # A server that is starting is waited for, and then they are looked at
    # again: what a server can do is not known until it has started.
    await _client_for(buffer, "textDocument/codeAction", "offer actions")
    asked = [c for c in lsp.clients(buffer) if c.can("textDocument/codeAction")]
    tick = buffer.tick
    offered: list[tuple[Client, str, str, dict[str, Any]]] = []
    for client in asked:
        wrong = [
            span.get("sent")
            for span in buffer.layer(diagnostics.LAYER).overlapping(start, max(end, start + 1))
            if span.get("server") == client.name and span.get("sent")
        ]
        params = {
            "textDocument": {"uri": client.documents[buffer].uri},
            "range": positions.range_of(buffer, start, end, client.encoding),
            "context": {"diagnostics": wrong, "triggerKind": 1},
        }
        try:
            answer = await client.request("textDocument/codeAction", params)
        except LspError as exc:
            ed.message(str(exc), kind="log")
            continue
        offered.extend((client, *found) for found in answers.actions(answer))
    if buffer.changed_since(tick) or view.buffer is not buffer:
        return
    if not offered:
        raise RigError("No actions are offered here")
    several = len(asked) > 1
    items = [
        Candidate(title, f"{kind}  {client.name}".strip() if several else kind)
        for client, title, kind, _ in offered
    ]
    popup = view.frame.show_popup(
        view, view.cursor.pos, items, 0, keymap=actions_keymap, owner=ACTIONS
    )
    _acting[view] = (popup, [(client, action) for client, _, _, action in offered])


def _move_action(delta: int) -> None:
    found = _acting.get(ed.view)
    if found is not None:
        found[0].selected = (found[0].selected + delta) % len(found[1])
        ed.view.frame.popup_changed()


@command(name="lsp.code_action.next")
def lsp_code_action_next() -> None:
    """Choose the next action of the list."""
    _move_action(1)


@command(name="lsp.code_action.previous")
def lsp_code_action_previous() -> None:
    """Choose the action before this one."""
    _move_action(-1)


@command(name="lsp.code_action.cancel")
def lsp_code_action_cancel() -> None:
    """Close the list of actions, and do none of them."""
    _close_actions(ed.view)


@command(name="lsp.code_action.accept")
async def lsp_code_action_accept() -> None:
    """Do the chosen action: make its edit, and then have the server run its command."""
    view = ed.view
    found = _acting.get(view)
    if found is None:
        return
    popup: Any = found[0]
    client, action = found[1][int(popup.selected)]
    buffer: Buffer = view.buffer
    _close_actions(view)
    tick = buffer.tick
    provider = as_dict(client.capabilities.get("codeActionProvider"))
    if (
        "edit" not in action
        and answers.command_of(action) is None
        and provider.get("resolveProvider")
    ):
        action = as_dict(await client.request("codeAction/resolve", action))
    if buffer.changed_since(tick):
        raise RigError("The text changed while the language server was asked; nothing was done")
    title = str(action.get("title") or "The action")
    said = ""
    if action.get("edit"):
        said = ": " + _changed(*_apply_workspace_edit(client, action["edit"]))
    run = answers.command_of(action)
    if run is not None:
        await client.request("workspace/executeCommand", {"command": run[0], "arguments": run[1]})
    if not said and run is None:
        raise RigError(f"{title} has nothing to do")
    ed.message(f"{title}{said}")


@post_command.add
def _watch_actions(command: Any) -> None:
    """Any command but those of the list of actions closes it."""
    if not _acting:
        return
    name = getattr(command, "name", "")
    for view, (popup, _) in list(_acting.items()):
        frame = view.frame
        if (
            name not in ACTION_COMMANDS
            or ed.frame is not frame
            or frame.popup is not popup
            or frame.focus is not view
        ):
            _close_actions(view)


for _key, _name in (
    ("C-c l r", "lsp.rename"),
    ("<f2>", "lsp.rename"),
    ("C-c l f", "lsp.format"),
    ("C-c l a", "lsp.code_action"),
):
    LspMode.keymap.bind(_key, _name)
