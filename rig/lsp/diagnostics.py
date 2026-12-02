"""Diagnostics (doc/LSP.md 4): what a language server says is wrong with a
file, as spans in the file's buffer and as counts for the status bar."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rig.hooks import Hook
from rig.lsp import client as client_module
from rig.lsp import positions
from rig.lsp.client import Client, Document, on_notification
from rig.lsp.shape import as_dict, as_list
from rig.stability import provisional
from rig.text.buffer import Buffer

if TYPE_CHECKING:
    from rig.editor import Editor

LAYER = "diagnostics"  # the span layer, and the gutter column
MARKED = "_lsp_diagnostics"  # in a buffer's locals: it has had diagnostics
MAX_SHOWN = 2000  # of one server in one buffer; the most severe are kept

ERROR, WARNING, INFORMATION, HINT = 1, 2, 3, 4
NAMES = {ERROR: "error", WARNING: "warning", INFORMATION: "info", HINT: "hint"}
FACES = {
    ERROR: "diagnostic-error",
    WARNING: "diagnostic-warning",
    INFORMATION: "diagnostic-info",
    HINT: "diagnostic-hint",
}
# The face of the mark in the gutter.  A hint has none.
MARK_FACES = {ERROR: "error", WARNING: "warning", INFORMATION: "info"}
MARK = "●"

diagnostics_changed = Hook(
    "diagnostics_changed",
    "Run when a language server has said what is wrong with a file, with (client, uri).",
)


@provisional("0.1")
@dataclass(frozen=True)
class Diagnostic:
    """One thing that a server says of a place in a file."""

    range: dict[str, Any]
    severity: int
    message: str
    source: str = ""
    code: str = ""
    # As it was sent, which is what a server is given back when it is asked
    # what can be done about it.
    sent: dict[str, Any] = field(default_factory=dict[str, Any], compare=False)

    @property
    def line(self) -> int:
        """The line that it starts on, from 1."""
        return int(as_dict(self.range.get("start")).get("line", 0)) + 1

    @property
    def summary(self) -> str:
        """Its message on one line, with where it came from."""
        first = self.message.strip().split("\n", 1)[0]
        origin = " ".join(part for part in (self.source, self.code) if part)
        return f"{first}  ({origin})" if origin else first

    @property
    def help(self) -> str:
        origin = " ".join(part for part in (self.source, self.code) if part)
        return f"{self.message.strip()}\n({origin})" if origin else self.message.strip()


def parse(found: Any, server: str = "") -> Diagnostic:
    """A diagnostic as the protocol sends it.  One with no severity is an
    error, and one with no source has the server's name for it."""
    item = as_dict(found)
    severity = item.get("severity")
    code = item.get("code")
    return Diagnostic(
        as_dict(item.get("range")),
        severity if severity in NAMES else ERROR,
        str(item.get("message", "")),
        str(item.get("source") or server),
        "" if code is None else str(code),
        item,
    )


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def widen(line: str, offset: int) -> tuple[int, int]:
    """Where in LINE to mark a diagnostic whose range is empty and is at
    OFFSET: the word there, or else one character, so that it can be seen.
    At the end of a line the last character is marked.  An empty line has
    nothing to mark."""
    if not line:
        return 0, 0
    offset = max(0, min(offset, len(line)))
    word = _is_word
    start = end = offset
    while end < len(line) and word(line[end]):
        end += 1
    while start > 0 and word(line[start - 1]) and end > offset:
        start -= 1
    if end > start:
        return start, end
    if offset >= len(line):
        return len(line) - 1, len(line)
    return offset, offset + 1


def spans(buffer: Any, found: list[Diagnostic], encoding: str) -> list[tuple[int, int, Diagnostic]]:
    """Where each of FOUND is in BUFFER: (start, end, diagnostic), the most
    severe first, and no more than MAX_SHOWN of them."""
    placed: list[tuple[int, int, Diagnostic]] = []
    for item in sorted(found, key=lambda d: d.severity)[:MAX_SHOWN]:
        start, end = positions.span(buffer, item.range, encoding)
        if start == end:
            line, offset = buffer.line_offset(start)
            first = buffer.line_start(line)
            a, b = widen(buffer.line_text(line), offset)
            start, end = first + a, first + b
        placed.append((start, end, item))
    return placed


# -- in a buffer ----------------------------------------------------------------------


def _column(buffer: Buffer) -> None:
    """Give BUFFER the gutter column that the marks are in, after the line numbers."""
    columns = list(buffer.options.gutter_columns)
    if LAYER not in columns and "numbers" in columns:
        columns.insert(columns.index("numbers") + 1, LAYER)
        buffer.options.gutter_columns = columns


def show(client: Client, document: Document) -> None:
    """Mark in the document's buffer what CLIENT's server last said of it."""
    buffer = document.buffer
    found = [parse(item, client.name) for item in client.diagnostics.get(document.uri, [])]
    layer = buffer.layer(LAYER)
    for span in list(layer):
        if span.get("server") == client.name:
            span.remove()
    if not found:
        return
    buffer.locals[MARKED] = True
    for start, end, item in spans(buffer, found, client.encoding):
        props: dict[str, Any] = {
            "face": FACES[item.severity],
            "help": item.help,
            "server": client.name,
            "diagnostic": item,
            "sent": item.sent,
        }
        face = MARK_FACES.get(item.severity)
        if face is not None:
            props["gutter"] = {
                "column": LAYER,
                "text": MARK,
                "face": face,
                "priority": 10 - item.severity,
            }
        layer.add(start, end, priority=10 - item.severity, **props)


def at(buffer: Buffer, pos: int) -> Diagnostic | None:
    """The most severe diagnostic at POS of BUFFER, or just before it."""
    if not buffer.locals.get(MARKED):
        return None
    found = [
        span
        for span in buffer.layer(LAYER).overlapping(max(0, pos - 1), pos + 1)
        if span.start <= pos <= span.end and span.get("diagnostic") is not None
    ]
    if not found:
        return None
    best = max(found, key=lambda span: span.priority)
    return best.get("diagnostic")


def places(buffer: Buffer) -> list[tuple[int, Diagnostic]]:
    """Where each diagnostic of BUFFER starts, in the order of the text."""
    if not buffer.locals.get(MARKED):
        return []
    found = [
        (span.start, span.get("diagnostic"))
        for span in buffer.layer(LAYER)
        if span.get("diagnostic") is not None
    ]
    return sorted(found, key=lambda place: (place[0], place[1].severity))


# -- of a project ---------------------------------------------------------------------


def _manager(editor: Editor) -> Any:
    from rig import lsp

    return lsp.manager(editor)


def clients_of(editor: Editor, workspace: Any) -> list[Client]:
    """The servers whose diagnostics are WORKSPACE's.  Those of files that
    are in no project count with the project that such files are opened in."""
    manager = _manager(editor)
    none = editor.workspaces.none
    return [
        client
        for key, client in manager.running.items()
        if (manager.projects.get(key) or none) is workspace
    ]


def counts(editor: Editor, workspace: Any) -> tuple[int, int]:
    """How many errors and how many warnings WORKSPACE has."""
    manager = _manager(editor)
    cached = manager.counts.get(workspace.id)
    if cached is not None and cached[0] == manager.diagnostics_generation:
        return cached[1]
    errors = warnings = 0
    for client in clients_of(editor, workspace):
        for found in client.diagnostics.values():
            for item in found:
                severity = as_dict(item).get("severity", ERROR)
                errors += severity == ERROR
                warnings += severity == WARNING
    manager.counts[workspace.id] = (manager.diagnostics_generation, (errors, warnings))
    return errors, warnings


# -- being told ------------------------------------------------------------------------


def _changed(client: Client, uri: str) -> None:
    manager = _manager(client.editor)
    manager.diagnostics_generation += 1
    diagnostics_changed.run(client, uri)
    client.editor.update_frames()


@on_notification("textDocument/publishDiagnostics")
def _publish(client: Client, params: Any) -> None:
    sent = as_dict(params)
    uri = str(sent.get("uri", ""))
    found = as_list(sent.get("diagnostics"))
    document = next((d for d in client.documents.values() if d.uri == uri), None)
    version = sent.get("version")
    if document is not None and isinstance(version, int) and version < document.version:
        return  # of text that has changed since: what it says of the present text will follow
    if found:
        client.diagnostics[uri] = found
    else:
        client.diagnostics.pop(uri, None)
    if document is not None:
        show(client, document)
    _changed(client, uri)


def _attached(client: Client, document: Document) -> None:
    _column(document.buffer)
    if document.uri in client.diagnostics:
        show(client, document)


def _detached(client: Client, document: Document) -> None:
    for span in list(document.buffer.layer(LAYER)):
        if span.get("server") == client.name:
            span.remove()


def _stopped(client: Client) -> None:
    uris = list(client.diagnostics)
    client.diagnostics.clear()
    for document in client.documents.values():
        _detached(client, document)
    for uri in uris[:1] or [""]:
        _changed(client, uri)


def _capabilities(capabilities: dict[str, Any]) -> None:
    capabilities["textDocument"]["publishDiagnostics"] = {
        "relatedInformation": False,
        "versionSupport": True,
    }


for _list, _fn in (
    (client_module.attached_handlers, _attached),
    (client_module.detached_handlers, _detached),
    (client_module.stopped_handlers, _stopped),
    (client_module.capability_makers, _capabilities),
):
    if _fn not in _list:
        _list.append(_fn)  # pyright: ignore[reportArgumentType]
