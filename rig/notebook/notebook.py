"""A notebook as a buffer has it: the format of the buffer
(doc/NOTEBOOKS.md sections 3 to 6).

The buffer's text is the sources of the cells with a marker line before
each (`rig/notebook/cells.py`).  A `Notebook` holds what is not text: a
record for each cell, found by the handle on its marker, with the JSON
object that the cell was read from.  It also colours each cell in its own
language and puts the outputs of a cell below the cell's last line.
"""

from __future__ import annotations

import base64
import hashlib
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.notebook import cells as cells_module
from rig.notebook import format as format_module
from rig.notebook import render
from rig.notebook.cells import Cell
from rig.notebook.format import Document, NotANotebook
from rig.options import Option

if TYPE_CHECKING:
    from rig.modes import Mode
    from rig.notebook.kernel import Runner
    from rig.text.buffer import Buffer, Change
    from rig.text.spans import Span

LAYER = "notebook"
MARKER_FACE, CELL_FACE, COUNT_FACE = "notebook-marker", "notebook-cell", "notebook-count"

Option(
    "notebook_output_rows",
    int,
    40,
    "Rows of one output of a notebook's cell that are drawn below the cell; "
    "`notebook.show_output` shows the rest.",
    minimum=1,
    group="Notebooks",
)


def tag_of(path: Path) -> str:
    """The tag of the handles of the notebook at PATH: three characters
    made from the path, so that the same file has the same handles in every
    session and two notebooks do not share any."""
    digest = hashlib.sha1(str(path).encode("utf-8", "surrogatepass")).digest()
    return base64.b32encode(digest)[:3].decode("ascii").lower()


class Record:
    """What a cell has that is not text."""

    def __init__(self, raw: dict[str, Any]) -> None:
        self.raw = raw  # the JSON object of the cell
        self.kind: str = raw["cell_type"]
        self.source = format_module.text_of(raw.get("source", ""))
        self.version = 0  # goes up when the outputs or the count change
        self.busy = False  # whether the cell runs, or waits to (section 8)
        # Whether `give` was called.  The record of a cell that the file has
        # as Markdown then has outputs: the text made the cell code.
        self.given = False
        self._blocks: tuple[int, int, list[render.Block]] | None = None

    # `kind` is the kind that the file gave the cell.  The text of the buffer
    # says what the cell is now, and whether its outputs are drawn and saved.

    @property
    def outputs(self) -> list[Any]:
        found = format_module.array(self.raw.get("outputs"))
        return found if found is not None else []

    @property
    def count(self) -> int | None:
        found = self.raw.get("execution_count")
        return (
            int(found) if isinstance(found, int | float) and not isinstance(found, bool) else None
        )

    def give(self, outputs: list[Any], count: int | None) -> None:
        """Set the outputs and the count: a run made them, or took them away."""
        self.raw["outputs"] = outputs
        self.raw["execution_count"] = count
        self.given = True


class Shadow:
    """A buffer that is never shown, with the source of one cell in the mode
    of the cell's language.  It is asked for the faces of the cell's lines."""

    def __init__(self, buffer: Buffer, mode: type[Mode]) -> None:
        self.buffer = buffer
        self.mode = mode
        self.source = ""
        self.first = 1  # the line of the notebook that the shadow's first line is


@dataclass
class Plan:
    """What a file's bytes are for a notebook that is open: its text, and
    for each cell the handle that it gets and its JSON object."""

    document: Document
    pairs: list[tuple[str, dict[str, Any]]]
    text: str
    next: int  # the number of the next new handle


def loose_id(tag: str, index: int, source: str) -> str:
    """The `id` that a save gives a cell that has no record: the same at
    every save while the cell's place and text are the same."""
    seed = f"{tag}\0{index}\0{source}".encode("utf-8", "surrogatepass")
    return hashlib.sha1(seed).hexdigest()[:8]


def _plan(
    document: Document,
    known: list[tuple[str, Any, str, str]],
    tag: str,
    number: int,
    loose: Sequence[tuple[int, str, str, str]] = (),
) -> Plan:
    """Give each cell of DOCUMENT a handle.  KNOWN is the records that there
    are, each (handle, id, kind, source).  Those of the cells that the file
    last had come first, in the file's order, with the kind and the source
    that it had for them.  A cell that has an `id` gets the handle of the
    record with that id.  A cell without one gets the handle of the first
    record with the same kind and source that no cell before it took.  Any
    other cell gets a new handle.

    A cell without an `id` is not matched by the text that the buffer has
    now.  Two cells whose texts were exchanged in the buffer would each be
    given the other's record, and so its outputs.

    LOOSE is the cells of the buffer that have no record, each (index, the
    handle on its marker, kind, source).  A cell of the file that is one of
    these as a save wrote it gets the same marker again and no record, so
    that a buffer that was saved is the text of its file.

    This is a pure function, so that it can run in a worker thread."""
    by_id: dict[str, str] = {}
    by_text: dict[tuple[str, str], list[str]] = {}
    taken = {handle for handle, _, _, _ in known}
    for handle, ident, kind, source in known:
        if isinstance(ident, str):
            by_id.setdefault(ident, handle)
        else:
            by_text.setdefault((kind, source), []).append(handle)
    with_ids = format_module.has_ids(document.top)
    free_by_id = {loose_id(tag, index, source): index for index, _, _, source in loose}
    free = {index: (marker, kind, source) for index, marker, kind, source in loose}
    used: set[str] = set()
    pairs: list[tuple[str, dict[str, Any]]] = []
    parts: list[tuple[str, str, str]] = []
    for raw in document.top["cells"]:
        kind, source = raw["cell_type"], format_module.text_of(raw.get("source", ""))
        if cells_module.has_marker(source):
            raise NotANotebook("a cell has a line that would be taken for the start of a cell")
        ident = raw.get("id")
        if isinstance(ident, str):
            handle = by_id.get(ident)
        else:
            handle = next((h for h in by_text.get((kind, source), ()) if h not in used), None)
        if handle is None or handle in used:
            # A cell of the buffer that has no record, as a save wrote it:
            # with the id that the save gave it, or with its kind and text
            # in a notebook that has no ids.
            if isinstance(ident, str):
                index = free_by_id.get(ident) if with_ids else None
            else:
                index = next((i for i, cell in free.items() if cell[1:] == (kind, source)), None)
            if index is not None and free.get(index, ("", "", ""))[1:] == (kind, source):
                parts.append((kind, free.pop(index)[0], source))
                continue
            handle = f"{tag}.{number}"
            while handle in taken:
                number += 1
                handle = f"{tag}.{number}"
            number += 1
        used.add(handle)
        pairs.append((handle, raw))
        parts.append((kind, handle, source))
    return Plan(document, pairs, cells_module.text_of(parts), number)


class Notebook:
    # What the text of a buffer with this format is of its file.  A stored
    # undo history is of a text in one form (`rig/undostore.py`).
    form = "notebook"
    # A save never takes the spaces from the ends of lines, whatever the
    # options say: two of them break a line in Markdown, and taking them
    # away changes cells that nobody edited (`rig/std/lines.py`).
    trims = False

    def __init__(self, path: Path, document: Document) -> None:
        self.path = path
        self.document = document
        self.tag = tag_of(path)
        self.records: dict[str, Record] = {}
        # The cells that the file has, in its order, each (handle, kind,
        # source): as it was read, and after a save as it was written.
        self._disk: list[tuple[str, str, str]] = []
        self.buffer: Buffer | None = None
        self.version = 0  # goes up when any record's outputs change
        self._next = 1
        self._parsed: tuple[int, list[Cell], list[Record | None]] | None = None
        self._shadows: dict[str, Shadow] = {}
        self._images: dict[bytes, int] = {}
        self._spans: list[Span] = []
        self._shown: tuple[int, int, int] | None = None
        self.runner: Runner | None = None  # made by the first run (section 8)

    # -- the file -----------------------------------------------------------

    @property
    def top(self) -> dict[str, Any]:
        return self.document.top

    def handle(self) -> str:
        """A handle that no cell has had."""
        while True:
            found = f"{self.tag}.{self._next}"
            self._next += 1
            if found not in self.records:
                return found

    def planner(self, *, loose: bool = False) -> Callable[[bytes], Plan]:
        """A function that reads the bytes of a file as this notebook would
        show them.  It touches nothing of the notebook's, so it may be called
        in a worker thread.  It raises `NotANotebook`.

        With LOOSE, a cell of the buffer that has no record keeps its marker
        as it is, where the file has that cell as a save wrote it.  That is
        for a comparison.  Without it every cell of the file gets a handle
        and a record, which is for text that the buffer is to hold."""
        # The cells that the file has come first, in the file's order.  The
        # records that are kept for cells that it has no more (a cell that
        # was deleted may come back by undo) never take the place of one.
        known: list[tuple[str, Any, str, str]] = []
        listed: set[str] = set()
        for handle, kind, source in self._disk:
            record = self.records.get(handle)
            if record is not None and handle not in listed:
                listed.add(handle)
                known.append((handle, record.raw.get("id"), kind, source))
        for handle, record in self.records.items():
            if handle not in listed:
                known.append((handle, record.raw.get("id"), record.kind, record.source))
        free: list[tuple[int, str, str, str]] = []
        if loose and self.buffer is not None:
            _, found, owners = self._parse()
            for index, (cell, record) in enumerate(zip(found, owners, strict=True)):
                if record is None and cell.marker:
                    free.append((index, cell.handle, cell.kind, cell.source))
        tag, number = self.tag, self._next

        def plan(data: bytes) -> Plan:
            return _plan(format_module.read(data), known, tag, number, free)

        return plan

    def decode(self, data: bytes, *, learn: bool = False) -> str:
        """The text of a buffer for DATA, the bytes of a file.  The handles
        are those of the cells that this notebook has, where the file has the
        same cells.  Nothing of the notebook's is changed, unless LEARN: then
        a record is kept for each cell that the notebook did not have, so
        that such a cell has its outputs when its text is taken into the
        buffer.  Raises `NotANotebook`."""
        plan = self.planner(loose=True)(data)
        if learn:
            self.adopt(plan, new_only=True)
        return plan.text

    def reload(self, data: bytes) -> bool:
        """Make the buffer hold DATA, the bytes that its file now has, and
        take the records of that file.  False if DATA is not a notebook that
        can be shown as cells: nothing is done then."""
        buffer = self.buffer
        assert buffer is not None
        try:
            plan = self.planner()(data)
        except NotANotebook:
            return False
        if plan.text != buffer.text:
            read_only, buffer.read_only = buffer.read_only, False
            try:
                buffer.replace(0, len(buffer), plan.text)
            finally:
                buffer.read_only = read_only
        self.adopt(plan)
        buffer.newline = plan.document.style.newline
        return True

    def adopt(self, plan: Plan, *, new_only: bool = False) -> None:
        """Take the records of PLAN: the buffer's text has been made the
        plan's.  With NEW_ONLY, only those of cells that had none."""
        replaced: dict[Record, Record] = {}
        for handle, raw in plan.pairs:
            old = self.records.get(handle)
            if old is None or not new_only:
                record = Record(raw)
                record.version = old.version + 1 if old is not None else 0
                self.records[handle] = record
                if old is not None:
                    replaced[old] = record
        if self.runner is not None:
            # A cell that runs or waits goes on in the record that it has now.
            self.runner.adopted(replaced)
        language = self.language
        if not new_only:
            self.document = plan.document
            self._disk = [
                (handle, raw["cell_type"], format_module.text_of(raw.get("source", "")))
                for handle, raw in plan.pairs
            ]
        self._next = max(self._next, plan.next)
        self.version += 1
        self._parsed = None
        if self.language != language:
            self._language_changed()

    def _language_changed(self) -> None:
        """The file that was read again names another language: the cells
        are coloured in it, and the buffer's brackets, comments and words
        are its."""
        buffer = self.buffer
        if buffer is not None:
            buffer.set_mode(self.mode())  # which draws the whole buffer again

    def saved(self) -> None:
        """The buffer has just been written to its file.  Remember which
        cells the file now has, in order, each with its kind and its text.
        A cell without an `id` is found by them when the file is read again."""
        _, found, owners = self._parse()
        self._disk = [
            (cell.handle, cell.kind, cell.source)
            for cell, record in zip(found, owners, strict=True)
            if record is not None
        ]

    def encode(self, text: str) -> bytes:
        """The bytes of the file for TEXT, the text of a buffer.  A cell that
        is as its record has it is written as the JSON object that it was
        read from (doc/NOTEBOOKS.md section 4)."""
        style = self.document.style
        written: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, cell in enumerate(cells_module.parse(text)):
            record = self.records.get(cell.handle) if cell.handle not in seen else None
            seen.add(cell.handle)
            written.append(self._cell_json(index, cell, record))
        top = dict(self.top)
        top["cells"] = written
        return format_module.write(top, style)

    def _cell_json(self, index: int, cell: Cell, record: Record | None) -> dict[str, Any]:
        style = self.document.style
        if record is None:
            raw: dict[str, Any] = {"cell_type": cell.kind, "metadata": {}, "source": []}
            if format_module.has_ids(self.top):
                # A cell with no record has no id that is kept: it is given
                # one that is the same at every save while its text is.
                raw["id"] = loose_id(self.tag, index, cell.source)
        elif (
            record.kind == cell.kind
            and record.source == cell.source
            and not (record.given and cell.kind != "code")
        ):
            return record.raw
        else:
            raw = dict(record.raw)
        format_module.put(
            raw, "source", format_module.in_form_of(raw.get("source", []), cell.source), style
        )
        other = raw.get("cell_type") != cell.kind or record is None
        raw["cell_type"] = cell.kind
        if cell.kind == "code":
            if other:
                raw.pop("attachments", None)
                # What a run gave the cell while the text said that it was
                # code is kept, each key where the order of the keys puts it.
                for key in ("execution_count", "outputs"):
                    empty: Any = [] if key == "outputs" else None
                    format_module.put(raw, key, raw.pop(key, empty), style)
        elif other or (record is not None and record.given):
            raw.pop("execution_count", None)
            raw.pop("outputs", None)
        if record is None and style.sorted_keys:
            raw = dict(sorted(raw.items()))
        return raw

    @property
    def language(self) -> str:
        for key, field in (("language_info", "name"), ("kernelspec", "language")):
            found = (format_module.obj(self.metadata.get(key)) or {}).get(field)
            if isinstance(found, str) and found:
                return found
        return "python"

    @property
    def metadata(self) -> dict[str, Any]:
        """The metadata of the notebook, or an empty object if it has none."""
        return format_module.obj(self.top.get("metadata")) or {}

    def mode(self) -> type[Mode]:
        """The mode of the buffer: the notebook mode, made for the language
        of the code cells (`rig/modes/notebook.py`)."""
        from rig.modes.notebook import for_language

        return for_language(self.mode_of("code"))

    def mode_of(self, kind: str) -> type[Mode] | None:
        """The mode that a cell of KIND is coloured by, or None."""
        from rig import modes

        if kind == "markdown":
            return modes.lookup("markdown")
        if kind != "code":
            return None
        found = modes.lookup(self.language.lower())
        if found is None:
            info = format_module.obj(self.metadata.get("language_info")) or {}
            ending = info.get("file_extension")
            if isinstance(ending, str) and ending.startswith(".") and "/" not in ending:
                found = modes.mode_for("cell" + ending)
        return found if found is not None and getattr(found, "highlight", False) else None

    # -- the cells of the text ------------------------------------------------

    def attach(self, buffer: Buffer) -> None:
        self.buffer = buffer
        buffer.format = self
        buffer.providers.append(self._faces)
        buffer.display_preparers.append(self._prepare)

    def detach(self) -> None:
        """Let go of what was made for the buffer: it has been killed."""
        if self.runner is not None:
            self.runner.close()
        for shadow in self._shadows.values():
            _close(shadow)
        self._shadows.clear()
        for number in self._images.values():
            _forget_image(number)
        self._images.clear()

    def _parse(self) -> tuple[int, list[Cell], list[Record | None]]:
        buffer = self.buffer
        assert buffer is not None
        if self._parsed is None or self._parsed[0] != buffer.tick:
            found = cells_module.parse(buffer.text)
            owners: list[Record | None] = []
            seen: set[str] = set()
            for cell in found:
                # A handle that is used twice is its first cell's (N4).
                owners.append(self.records.get(cell.handle) if cell.handle not in seen else None)
                seen.add(cell.handle)
            self._parsed = (buffer.tick, found, owners)
        return self._parsed

    def cells(self) -> list[Cell]:
        """The cells of the buffer's text as it is now."""
        return self._parse()[1]

    def record(self, index: int) -> Record | None:
        """The record of the cell at INDEX in `cells()`, or None for a cell
        that has none yet."""
        owners = self._parse()[2]
        return owners[index] if 0 <= index < len(owners) else None

    def cell_at(self, line: int) -> int | None:
        return cells_module.cell_at(self.cells(), line)

    def changed(self, record: Record) -> None:
        """Say that RECORD's outputs or count changed: they are drawn again,
        and the buffer has something to save."""
        record.version += 1
        self.version += 1
        if self.buffer is not None:
            self.buffer.touch()

    def redraw(self) -> None:
        """Say that what is drawn of the cells changed, though nothing that
        a save would write did: a cell began to wait, or stopped."""
        from rig.editor import ed

        self.version += 1
        ed.update_frames()

    def set_kernelspec(self, name: str, display_name: str, language: str) -> None:
        """Write which kernel runs the notebook to its metadata, as Jupyter does."""
        wanted = {"display_name": display_name, "language": language, "name": name}
        self._set_metadata("kernelspec", wanted)

    def set_language_info(self, info: dict[str, Any]) -> None:
        """Write what the kernel says of its language to the metadata, as
        Jupyter does, and colour the cells in that language."""
        before = self.language
        self._set_metadata("language_info", info)
        if self.language != before:
            self._language_changed()

    def _set_metadata(self, key: str, value: dict[str, Any]) -> None:
        metadata = format_module.obj(self.top.get("metadata"))
        if metadata is None:
            metadata = {}
            format_module.put(self.top, "metadata", metadata, self.document.style)
        if metadata.get(key) == value:
            return
        if self.document.style.sorted_keys:
            value = {name: value[name] for name in sorted(value)}
        format_module.put(metadata, key, value, self.document.style)
        if self.buffer is not None:
            self.buffer.touch()

    def sweep(self) -> None:
        """Forget the images that no cell draws any more.  A cell that is
        run again leaves the pictures of its last run behind."""
        if self.buffer is None:
            return
        used: set[int] = set()
        _, found, owners = self._parse()
        shown = {
            id(record)
            for cell, record in zip(found, owners, strict=True)
            if record is not None and cell.kind == "code"
        }
        for record in self.records.values():
            if id(record) in shown:
                found = self.blocks(record)
                used.update(block["image"] for block in found if block.get("t") == "image")
            else:
                # A cell that is not in the text draws nothing.  If undo
                # brings it back, its pictures are registered again.
                record._blocks = None  # pyright: ignore[reportPrivateUsage]
        for key in [key for key, number in self._images.items() if number not in used]:
            _forget_image(self._images.pop(key))

    def new_cell(self, kind: str) -> str:
        """Make a record for a cell of KIND that a command is about to put
        in the text, and return its handle.  The cell has its `id` from now
        on, where the format has ids."""
        raw: dict[str, Any] = {"cell_type": kind, "metadata": {}, "source": []}
        if kind == "code":
            raw["execution_count"] = None
            raw["outputs"] = []
        if format_module.has_ids(self.top):
            raw["id"] = uuid.uuid4().hex[:8]
        if self.document.style.sorted_keys:
            raw = dict(sorted(raw.items()))
        handle = self.handle()
        self.records[handle] = Record(raw)
        return handle

    def clear(self, record: Record) -> bool:
        """Remove RECORD's outputs and the count of its last run.  Returns
        whether there was anything to remove.  This is not a change of text,
        so undo does not bring them back."""
        if not (record.outputs or record.count is not None):
            return False
        if self.buffer is not None:
            # Before anything is changed: a notebook that is read-only keeps
            # its outputs, which undo could not bring back.
            self.buffer.check_writable()
        record.give([], None)
        if self.runner is not None:
            self.runner.cleared(record)
        self.changed(record)
        return True

    # -- colour ---------------------------------------------------------------

    def _key(self, index: int, cell: Cell) -> str:
        return cell.handle if self.record(index) is not None else f"#{index}"

    def _shadow(self, index: int, cell: Cell) -> Shadow | None:
        mode = self.mode_of(cell.kind)
        key = self._key(index, cell)
        shadow = self._shadows.get(key)
        if shadow is not None and shadow.mode is not mode:
            _close(shadow)
            del self._shadows[key]
            shadow = None
        if mode is None:
            return None
        if shadow is None:
            from rig.text.buffer import Buffer

            shadow = Shadow(Buffer(f" cell {key}"), mode)
            shadow.buffer.set_mode(mode)
            shadow.buffer.add_listener(lambda change, shadow=shadow: self._heard(shadow, change))
            self._shadows[key] = shadow
        self._sync(shadow, cell)
        return shadow

    def _sync(self, shadow: Shadow, cell: Cell) -> None:
        """Make SHADOW's text the source of CELL, by the smallest change."""
        shadow.first = cell.first
        old, new = shadow.source, cell.source
        if old is new or old == new:
            return
        shadow.source = new
        limit = min(len(old), len(new))
        head = 0
        while head < limit and old[head] == new[head]:
            head += 1
        tail = 0
        while tail < limit - head and old[len(old) - 1 - tail] == new[len(new) - 1 - tail]:
            tail += 1
        shadow.buffer.replace(head, len(old) - tail, new[head : len(new) - tail])
        shadow.buffer.undo.clear()
        for prepare in tuple(shadow.buffer.display_preparers):
            prepare()

    def _heard(self, shadow: Shadow, change: Change) -> None:
        """A shadow asks for lines to be drawn again though their text is the
        same: a string was opened above them, or a parse ended."""
        buffer = self.buffer
        if change.text_changed or buffer is None:
            return
        first = shadow.first + change.line - 1
        buffer.invalidate_lines(first, first + change.new_newlines)

    def _faces(self, buffer: Buffer, start: int, end: int) -> list[tuple[int, int, Any, int]]:
        """The decoration provider of a notebook buffer: the faces of one
        line, which are those of the same line in the shadow of its cell."""
        line = buffer.line_of(start)
        found = self.cells()
        index = cells_module.cell_at(found, line)
        if index is None:
            return []
        cell = found[index]
        if line < cell.first or line > cell.last:
            return []
        shadow = self._shadow(index, cell)
        if shadow is None:
            return []
        offset = buffer.line_start(cell.first)
        inner = shadow.buffer
        low, high = start - offset, min(end - offset, len(inner))
        decorations: list[tuple[int, int, Any, int]] = []
        for provider in inner.providers:
            for a, b, face, priority in provider(inner, low, high):
                decorations.append((a + offset, b + offset, face, priority))
        return decorations

    # -- what is drawn that is not text -------------------------------------------

    def _image(self, data: bytes, mime: str) -> int:
        from rig.editor import ed

        key = hashlib.sha1(mime.encode("ascii", "replace") + b"\0" + data).digest()
        found = self._images.get(key)
        if found is None:
            found = self._images[key] = ed.resources.image(data=data, mime=mime)
        return found

    def blocks(self, record: Record) -> list[render.Block]:
        """The blocks that are drawn below the cell of RECORD."""
        buffer = self.buffer
        assert buffer is not None
        rows = int(buffer.options.get("notebook_output_rows", 40))
        kept = record._blocks  # pyright: ignore[reportPrivateUsage]
        if kept is None or kept[:2] != (record.version, rows):
            kept = (
                record.version,
                rows,
                render.blocks(record.outputs, rows=rows, images=self._image),
            )
            record._blocks = kept  # pyright: ignore[reportPrivateUsage]
        return kept[2]

    def note(self, record: Record | None) -> str:
        """What is shown after the marker of a cell: the count of its last run."""
        if record is None:
            return ""
        if record.busy:
            return "[*]"
        return f"[{record.count}]" if record.count is not None else ""

    def _prepare(self) -> None:
        """Before a view sends lines: bring the shadows and the spans of the
        layer up to date with the text and the outputs."""
        buffer = self.buffer
        assert buffer is not None
        stamp = (buffer.tick, self.version, int(buffer.options.get("notebook_output_rows", 40)))
        if stamp == self._shown:
            return
        _, found, owners = self._parse()
        live: set[str] = set()
        for index, cell in enumerate(found):
            key = self._key(index, cell)
            shadow = self._shadows.get(key)
            if shadow is not None:
                live.add(key)
                if shadow.mode is self.mode_of(cell.kind):
                    self._sync(shadow, cell)
        for key in [key for key in self._shadows if key not in live]:
            _close(self._shadows.pop(key))

        # The spans that there should be, each (start, end, tag) with its properties.
        wanted: dict[tuple[int, int, Any], dict[str, Any]] = {}
        for cell, record in zip(found, owners, strict=True):
            if cell.marker:
                start, end = buffer.line_start(cell.marker), buffer.line_end(cell.marker)
                wanted[(start, end, "marker")] = {"face": MARKER_FACE, "line": {"face": CELL_FACE}}
                note = self.note(record) if cell.kind == "code" else ""
                if note:
                    wanted[(end, end, ("note", note))] = {
                        "after_text": "  " + note,
                        "face": COUNT_FACE,
                    }
            # A cell that the text now says is Markdown shows no outputs,
            # though its record keeps them in case the kind is put back.
            if cell.kind == "code" and record is not None and record.outputs:
                blocks = self.blocks(record)
                if blocks:
                    at = buffer.line_start(cell.end)
                    wanted[(at, at, ("below", id(record), record.version, stamp[2]))] = {
                        "line": {"below": blocks}
                    }
        layer = buffer.layer(LAYER)
        kept: list[Span] = []
        for span in self._spans:
            key = (span.start, span.end, span.get("tag"))
            if key in wanted:
                del wanted[key]
                kept.append(span)
            else:
                span.remove()
        for (start, end, tag), props in wanted.items():
            kept.append(layer.add(start, end, tag=tag, **props))
        self._spans = kept
        self._shown = stamp


def _forget_image(number: int) -> None:
    from rig.editor import ed

    ed.resources.forget(number)
    for frame in ed.frames.values():
        frame.forget_resource(number)


def _close(shadow: Shadow) -> None:
    syntax = shadow.buffer.locals.get("_syntax")
    if syntax is not None:
        syntax.close()


def of(buffer: Buffer) -> Notebook | None:
    """The notebook that BUFFER shows as cells, or None."""
    found = getattr(buffer, "format", None)
    return found if isinstance(found, Notebook) else None


def read(path: Path, data: bytes) -> tuple[Notebook, str]:
    """The notebook in DATA, the bytes of the file at PATH, and the text of
    its buffer.  Raises `NotANotebook` when the file cannot be shown as cells."""
    notebook = Notebook(path, format_module.read(data))
    plan = _plan(notebook.document, [], notebook.tag, 1)
    notebook.adopt(plan)
    return notebook, plan.text


def unfaithful(path: Path) -> None:
    """Say that the first save of the notebook at PATH will lay the file out again."""
    from rig.editor import ed

    ed.message(
        f"{path.name} is not laid out as Jupyter writes a notebook: "
        "saving it will write the whole file again, and not only what was changed",
        "warning",
    )


def refused(path: Path, reason: str) -> None:
    """Say why the file at PATH is shown as JSON and not as cells."""
    from rig.editor import ed

    ed.message(f"{path.name} is shown as JSON, not as cells: {reason}", "warning")
