"""Buffers (ENGINE 5.2), their files (5.6) and grapheme boundaries (5.8)."""

from __future__ import annotations

import codecs
import contextlib
import contextvars
import os
import re
import tempfile
import weakref
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, overload

from rig import _owner
from rig.errors import ReadOnly
from rig.hooks import Hook
from rig.stability import provisional
from rig.text import graphemes
from rig.text.marker import Cursor, Marker
from rig.text.spans import SpanLayer
from rig.text.store import ChunkedStore, TextStore
from rig.text.undo import UndoLog

if TYPE_CHECKING:
    from rig.editor import Editor

before_change = Hook("before_change", "Run before a buffer changes, with (buffer, start, end).")
# A buffer that the command now running may not change, and what to say if
# it tries.  The command was run from a window that shows something in place
# of that buffer's text (doc/PREVIEW.md), so the change would not be seen.
looked_at: contextvars.ContextVar[tuple[Buffer, str] | None] = contextvars.ContextVar(
    "rig_looked_at", default=None
)
after_change = Hook(
    "after_change", "Run after a buffer changes, with (buffer, start, old_end, new_end)."
)
about_to_save = Hook(
    "about_to_save",
    "Run by the command that saves a buffer, before it writes, with (buffer).  A function "
    "may be a coroutine, which is waited for: formatting on save is one.",
)
before_save = Hook("before_save", "Run before a buffer is written to its file, with (buffer).")
after_save = Hook("after_save", "Run after a buffer is written to its file, with (buffer).")
buffer_created = Hook("buffer_created", "Run when a buffer is created, with (buffer).")
buffer_killed = Hook("buffer_killed", "Run when a buffer is killed, with (buffer).")


@dataclass(frozen=True, slots=True)
class Change:
    """One edit, as seen by internal listeners such as views.

    The text in [start, old_end) was replaced by text now in [start, new_end).
    LINE is the line START is on; the edit removed OLD_NEWLINES line breaks and
    inserted NEW_NEWLINES.  For a redisplay request that changed no text,
    old_end == new_end and both newline counts are equal.

    WHOLE_LINES means the edit began at the start of LINE and both the removed
    and the inserted text were complete lines.  Then exactly OLD_NEWLINES lines
    starting at LINE were replaced by NEW_NEWLINES lines, and the line that
    follows is untouched.  Otherwise the line the edit ends on changed too:
    OLD_NEWLINES + 1 lines became NEW_NEWLINES + 1.
    """

    start: int
    old_end: int
    new_end: int
    line: int
    old_newlines: int
    new_newlines: int
    text_changed: bool = True
    whole_lines: bool = False
    removed: str = ""  # the text that was replaced

    @property
    def lines(self) -> tuple[int, int, int]:
        """(first line, lines removed, lines inserted)."""
        if self.whole_lines:
            return self.line, self.old_newlines, self.new_newlines
        return self.line, self.old_newlines + 1, self.new_newlines + 1


Listener = Callable[[Change], None]


@provisional("0.1")
class Buffer:
    """Text, with markers, spans, undo and an optional file.

    Positions are 0-based code point offsets and ranges are half open.  Lines
    are numbered from 1.
    """

    def __init__(self, name: str, text: str = "", *, file: Path | None = None) -> None:
        self.name = name
        self.file = file
        self.store: TextStore = ChunkedStore(text)
        self.tick = 0
        self.saved_tick = 0
        self.read_only = False
        # What the buffer shows in place of its text, if its file is one that
        # is looked at and not edited (doc/MEDIA.md): a `rig.media.Media`.
        self.media: Any = None
        # What turns the bytes of the file into this text, when the text is
        # not simply the file's: a `rig.notebook.notebook.Notebook`
        # (doc/NOTEBOOKS.md section 4).
        self.format: Any = None
        self.locals: dict[str, Any] = {}
        # Decoration providers: callables that compute faces on demand (ENGINE 5.4).
        self.providers: list[Any] = []
        self.mode: Any = None  # the major mode instance, once modes exist
        self.minor_modes: list[Any] = []
        self.keymap: Any = None  # the buffer's local keymap, if it has one
        self.option_values: dict[str, Any] = {}
        self.project_values: dict[str, Any] = {}
        self.project_file: Path | None = None  # the settings file they came from
        # Applied to all inserted text; a single-line minibuffer uses it to keep newlines out.
        self.text_filter: Callable[[str], str] | None = None
        # Work that listeners asked to be done once every listener has heard
        # about the change in hand.
        self._after_notify: list[Callable[[], None]] = []
        self.in_notify = False  # listeners are being told about a change
        # Called by a view before it works out what to send (a parse tree
        # catches up with the text here).
        self.display_preparers: list[Callable[[], None]] = []
        self.undo = UndoLog(self)
        # How the text is written back to its file.
        self.encoding = "utf-8"
        self.bom = False
        self.newline = "\n"
        self.decode_fallback = False
        # What the file was when the text was last read from it or written to
        # it (`stamp_of`): None if there was no file.  The file has changed on
        # disk when its stamp is another (rig/disk.py).
        self.disk_stamp: Stamp | None = None
        self._markers: weakref.WeakSet[Marker] = weakref.WeakSet()
        self._layers: dict[str, SpanLayer] = {}
        self._listeners: list[Listener] = []
        self._cluster_cache: tuple[int, int, int, list[int] | None] | None = None

    # -- reading ------------------------------------------------------------

    def __len__(self) -> int:
        return len(self.store)

    def __bool__(self) -> bool:
        return True  # an empty buffer is still a buffer

    @overload
    def __getitem__(self, index: int) -> str: ...
    @overload
    def __getitem__(self, index: slice) -> str: ...
    def __getitem__(self, index: int | slice) -> str:
        if isinstance(index, slice):
            start, end, step = index.indices(len(self.store))
            if step != 1:
                return self.store.snapshot()[index]
            return self.store.slice(start, max(start, end))
        if index < 0:
            index += len(self.store)
        if not 0 <= index < len(self.store):
            raise IndexError("buffer position out of range")
        return self.store.slice(index, index + 1)

    @property
    @provisional("0.1")
    def text(self) -> str:
        """The whole text."""
        return self.store.snapshot()

    @property
    @provisional("0.1")
    def modified(self) -> bool:
        return self.tick != self.saved_tick

    @provisional("0.1")
    def changed_since(self, tick: int) -> bool:
        """True if the text has changed since `tick` was read from `buf.tick`."""
        return self.tick != tick

    @property
    @provisional("0.1")
    def options(self) -> Any:
        """This buffer's view of the options: `buf.options.tab_width`."""
        from rig.options import OptionView

        return OptionView(self)

    @property
    @provisional("0.1")
    def syntax(self) -> Any:
        """What is a word, a string, a comment or a bracket here (ENGINE 5.9)."""
        from rig.syntax.buffer import BufferSyntax

        found = self.locals.get("_syntax")
        if not isinstance(found, BufferSyntax):
            found = self.locals["_syntax"] = BufferSyntax(self)
        return found

    @provisional("0.1")
    def clamp(self, pos: int) -> int:
        return max(0, min(len(self.store), int(pos)))

    # -- lines --------------------------------------------------------------

    @property
    @provisional("0.1")
    def line_count(self) -> int:
        return self.store.line_count()

    @provisional("0.1")
    def line_start(self, line: int) -> int:
        """Position of the first character of 1-based LINE."""
        return self.store.line_start(line)

    @provisional("0.1")
    def line_end(self, line: int) -> int:
        """Position just after the last character of LINE, before its newline."""
        if line >= self.store.line_count():
            if line > self.store.line_count():
                raise IndexError(f"line {line} out of range")
            return len(self.store)
        return self.store.line_start(line + 1) - 1

    @provisional("0.1")
    def line_of(self, pos: int) -> int:
        return self.store.line_of(pos)

    @provisional("0.1")
    def line_text(self, line: int) -> str:
        """The text of LINE, without its newline."""
        return self.store.slice(self.line_start(line), self.line_end(line))

    @provisional("0.1")
    def position(self, line: int, offset: int = 0) -> int:
        """The position OFFSET code points into LINE, clamped to the line."""
        start = self.line_start(line)
        return max(start, min(start + offset, self.line_end(line)))

    @provisional("0.1")
    def line_offset(self, pos: int) -> tuple[int, int]:
        """(line, offset within line) for POS."""
        line = self.line_of(pos)
        return line, pos - self.line_start(line)

    # -- changing -----------------------------------------------------------

    @provisional("0.1")
    def insert(self, pos: int, text: str) -> None:
        self.replace(pos, pos, text)

    @provisional("0.1")
    def delete(self, start: int, end: int) -> str:
        """Delete [START, END) and return the text removed."""
        removed = self.store.slice(start, end)
        self.replace(start, end, "")
        return removed

    def check_writable(self) -> None:
        """Raise `ReadOnly` if the text may not be changed now.  For what has
        something to lose by finding that out part of the way through."""
        if self.read_only:
            raise ReadOnly(f"buffer {self.name} is read-only")
        guarded = looked_at.get()
        if guarded is not None and guarded[0] is self:
            raise ReadOnly(guarded[1])

    @provisional("0.1")
    def replace(self, start: int, end: int, text: str) -> None:
        """Replace [START, END) with TEXT.  Every change to the text goes through here."""
        _owner.check()
        size = len(self.store)
        if not 0 <= start <= end <= size:
            raise IndexError(f"range {start}..{end} out of bounds 0..{size}")
        if "\r" in text:
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        if self.text_filter is not None and text:
            text = self.text_filter(text)
        if start == end and not text:
            return
        self.check_writable()
        before_change.run(self, start, end, buffer=self)
        removed = self.store.slice(start, end)
        self.undo.record(start, removed, text)
        line = self.store.line_of(start)
        whole_lines = (
            (start == 0 or self.store.slice(start - 1, start) == "\n")
            and (not removed or removed.endswith("\n"))
            and (not text or text.endswith("\n"))
        )
        self.store.replace(start, end, text)
        inserted = len(text)
        for marker in tuple(self._markers):
            marker._adjust(start, end, inserted)  # pyright: ignore[reportPrivateUsage]
        self.tick += 1
        self._cluster_cache = None
        change = Change(
            start,
            end,
            start + inserted,
            line,
            removed.count("\n"),
            text.count("\n"),
            whole_lines=whole_lines,
            removed=removed,
        )
        self.in_notify = True
        try:
            for listener in tuple(self._listeners):
                listener(change)
        finally:
            self.in_notify = False
        self.run_after_notify()
        after_change.run(self, start, end, start + inserted, buffer=self)

    def after_notify(self, fn: Callable[[], None]) -> None:
        """Call FN once every listener has been told about the change being
        announced.  A listener that wants to announce something itself (that
        more lines need redisplay, say) must wait until then, or the others
        would hear the two out of order."""
        self._after_notify.append(fn)

    def run_after_notify(self) -> None:
        while self._after_notify:
            pending, self._after_notify = self._after_notify, []
            for fn in pending:
                fn()

    # -- modes (ENGINE 7.3) ------------------------------------------------------

    @provisional("0.1")
    def set_mode(self, mode: Any) -> Any:
        """Make MODE, a mode class or the name of one, this buffer's major mode."""
        from rig import modes
        from rig.hooks import mode_enabled
        from rig.live.patch import kept

        cls = modes.lookup(mode) if isinstance(mode, str) else kept(mode)
        if cls is None:
            raise KeyError(f"no mode called {mode}")
        old = self.mode
        if old is not None:
            if type(old) is cls:
                return old
            old.disable(self)
        instance = cls()
        instance.buffer = self
        self.mode = instance
        # Another table and perhaps another grammar: the scanner and the tree start again.
        syntax = self.locals.pop("_syntax", None)
        if syntax is not None:
            syntax.close()
        instance.enable(self)
        mode_enabled.run(self, instance, buffer=self)
        self.invalidate(0, len(self))
        return instance

    @provisional("0.1")
    def minor(self, mode: Any) -> Any:
        """This buffer's instance of the minor mode MODE, or None if it is off."""
        from rig.live.patch import kept

        mode = kept(mode)
        return next((m for m in self.minor_modes if type(m) is mode), None)

    @provisional("0.1")
    def enable_minor(self, mode: Any) -> Any:
        from rig.hooks import mode_enabled
        from rig.live.patch import kept

        existing = self.minor(mode)
        if existing is not None:
            return existing
        instance = kept(mode)()
        instance.buffer = self
        self.minor_modes.append(instance)
        instance.enable(self)
        mode_enabled.run(self, instance, buffer=self)
        return instance

    @provisional("0.1")
    def disable_minor(self, mode: Any) -> None:
        instance = self.minor(mode)
        if instance is not None:
            self.minor_modes.remove(instance)
            instance.disable(self)

    @provisional("0.1")
    def invalidate(self, start: int, end: int) -> None:
        """Ask for [START, END) to be redisplayed although its text has not changed."""
        if not self._listeners:
            return
        start, end = self.clamp(start), self.clamp(end)
        line = self.store.line_of(start)
        newlines = self.store.line_of(end) - line
        change = Change(start, end, end, line, newlines, newlines, text_changed=False)
        for listener in tuple(self._listeners):
            listener(change)

    @provisional("0.1")
    def invalidate_lines(self, first: int, last: int) -> None:
        """Ask for lines FIRST to LAST to be redisplayed."""
        last = min(last, self.line_count)
        if first <= last:
            self.invalidate(self.line_start(first), self.line_end(last))

    def add_listener(self, listener: Listener) -> None:
        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener: Listener) -> None:
        with contextlib.suppress(ValueError):
            self._listeners.remove(listener)

    # -- markers, cursors, spans --------------------------------------------

    @provisional("0.1")
    def marker(self, pos: int, *, advance: bool = False) -> Marker:
        return Marker(self, pos, advance=advance)

    @provisional("0.1")
    def cursor(self, pos: int = 0) -> Cursor:
        return Cursor(self, pos)

    @provisional("0.1")
    def layer(self, name: str) -> SpanLayer:
        """The span layer called NAME, created on first use."""
        layer = self._layers.get(name)
        if layer is None:
            layer = self._layers[name] = SpanLayer(self, name)
        return layer

    @property
    def layers(self) -> list[SpanLayer]:
        return list(self._layers.values())

    # -- searching ----------------------------------------------------------

    @provisional("0.1")
    def search(
        self,
        pattern: str | re.Pattern[str],
        start: int = 0,
        end: int | None = None,
        *,
        backward: bool = False,
    ) -> re.Match[str] | None:
        """Search for a regular expression in [START, END).

        Forward, return the first match.  Backward, return the last match that
        ends at or before END.  Match offsets are buffer positions.
        """
        compiled = re.compile(pattern) if isinstance(pattern, str) else pattern
        text = self.store.snapshot()
        stop = len(text) if end is None else end
        if not backward:
            return compiled.search(text, start, stop)
        last: re.Match[str] | None = None
        for match in compiled.finditer(text, start, stop):
            last = match
        return last

    # -- grapheme clusters --------------------------------------------------

    def _clusters_of_line(self, pos: int) -> tuple[int, int, list[int] | None]:
        """(line start, line end, cluster boundaries or None if ASCII) for the line at POS."""
        cache = self._cluster_cache
        if cache is not None and cache[0] <= pos <= cache[1] and cache[2] == self.tick:
            return cache[0], cache[1], cache[3]
        line = self.store.line_of(pos)
        start, end = self.line_start(line), self.line_end(line)
        bounds = graphemes.boundaries(self.store.slice(start, end))
        self._cluster_cache = (start, end, self.tick, bounds)
        return start, end, bounds

    @provisional("0.1")
    def next_boundary(self, pos: int) -> int:
        """The nearest grapheme cluster boundary after POS."""
        size = len(self.store)
        if pos >= size:
            return size
        start, end, bounds = self._clusters_of_line(pos)
        if pos >= end:
            return pos + 1  # the newline is a cluster of its own
        if bounds is None:
            return pos + 1
        return start + bounds[bisect_right(bounds, pos - start)]

    @provisional("0.1")
    def prev_boundary(self, pos: int) -> int:
        """The nearest grapheme cluster boundary before POS."""
        if pos <= 0:
            return 0
        pos = min(pos, len(self.store))
        start, _, bounds = self._clusters_of_line(pos)
        if pos == start:
            return pos - 1
        if bounds is None:
            return pos - 1
        return start + bounds[bisect_left(bounds, pos - start) - 1]

    @provisional("0.1")
    def is_boundary(self, pos: int) -> bool:
        if pos <= 0 or pos >= len(self.store):
            return True
        start, _, bounds = self._clusters_of_line(pos)
        if bounds is None:
            return True
        offset = pos - start
        i = bisect_left(bounds, offset)
        return i < len(bounds) and bounds[i] == offset

    @provisional("0.1")
    def column(self, pos: int) -> int:
        """How many grapheme clusters lie between the start of POS's line and POS."""
        start, _, bounds = self._clusters_of_line(pos)
        if bounds is None:
            return pos - start
        return bisect_left(bounds, pos - start)

    @provisional("0.1")
    def clusters(self, start: int, end: int) -> Iterator[tuple[int, int]]:
        """The grapheme clusters in [START, END), as (start, end) pairs."""
        pos = start
        while pos < end:
            nxt = min(self.next_boundary(pos), end)
            yield pos, nxt
            pos = nxt

    # -- files --------------------------------------------------------------

    @provisional("0.1")
    def encoded(self) -> bytes:
        """The bytes that a save would write now: the text with the buffer's
        line endings, in its encoding, after its byte order mark if it has one."""
        text = self.store.snapshot()
        if self.format is not None:
            return self.format.encode(text)
        if self.newline != "\n":
            text = text.replace("\n", self.newline)
        data = text.encode(self.encoding, errors="surrogateescape")
        if self.bom:
            data = codecs.BOM_UTF8 + data
        return data

    def touch(self) -> None:
        """Say that what a save would write has changed though the text has
        not: the buffer is modified until it is saved.  A notebook does this
        when the outputs of a cell change (doc/NOTEBOOKS.md section 4)."""
        _owner.check()
        self.tick += 1

    def text_of(self, data: bytes, *, learn: bool = False) -> str:
        """The text that this buffer would have for DATA, the bytes of a
        file: what is compared with the buffer, or put in it.  For most
        buffers it is the bytes decoded.  A buffer with a format (a notebook
        shown as cells: doc/NOTEBOOKS.md section 4) has the format make it,
        and with LEARN the format keeps what it read that is not text, for
        text that is then taken into the buffer.

        Raises ValueError if the buffer has a format that cannot read DATA."""
        if self.format is not None:
            return self.format.decode(data, learn=learn)
        return decode(data)[0]

    @provisional("0.1")
    def save(self, path: Path | None = None) -> None:
        """Write the buffer to PATH, or to its file."""
        if self.media is not None:
            # Its text is a note about the file, not the file's contents.
            # (Before anything is changed: it goes on visiting what it visits.)
            raise ReadOnly(f"{self.name} is shown, not edited: there is nothing to save")
        if path is not None:
            self.file = Path(path)
        if self.file is None:
            raise ValueError(f"buffer {self.name} has no file")
        before_save.run(self, buffer=self)
        data = self.encoded()
        target = self.file
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{target.name}.", dir=target.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            with contextlib.suppress(OSError):
                os.chmod(tmp, target.stat().st_mode & 0o7777)
            os.replace(tmp, target)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        self.saved_tick = self.tick
        self.disk_stamp = stamp_of(target)
        after_save.run(self, buffer=self)

    @provisional("0.1")
    def changed_on_disk(self) -> bool:
        """Whether the file is there and is not as the buffer last read or
        wrote it: a save now would write over what another program wrote.
        A file that is gone has not changed in this sense."""
        if self.file is None or self.media is not None:
            return False
        stamp = stamp_of(self.file)
        return stamp is not None and stamp != self.disk_stamp

    def __repr__(self) -> str:
        return f"<Buffer {self.name!r} {len(self.store)} chars>"


# What says whether a file is the one that was read: (time written in
# nanoseconds, size, inode).  A file written again within one tick of its
# file system's clock, at the same size, is still told apart if it was
# replaced and not written in place.
Stamp = tuple[int, int, int]


def stamp_of(path: Path) -> Stamp | None:
    """PATH's stamp now; None if it is not there or cannot be looked at."""
    try:
        status = path.stat()
    except OSError:
        return None
    return (status.st_mtime_ns, status.st_size, status.st_ino)


def decode(data: bytes) -> tuple[str, str, bool, str, bool]:
    """Decode file contents: (text, encoding, bom, newline, used_fallback)."""
    bom = data.startswith(codecs.BOM_UTF8)
    if bom:
        data = data[len(codecs.BOM_UTF8) :]
    fallback = False
    try:
        text = data.decode("utf-8")
        encoding = "utf-8"
    except UnicodeDecodeError:
        text = data.decode("latin-1")
        encoding = "latin-1"
        fallback = True
    newline = "\n"
    if "\r\n" in text:
        newline = "\r\n"
        text = text.replace("\r\n", "\n")
    if "\r" in text:
        if "\n" not in text:
            newline = "\r"
        text = text.replace("\r", "\n")
    return text, encoding, bom, newline, fallback


@provisional("0.1")
class BufferList:
    """The editor's buffers, by name."""

    def __init__(self, editor: Editor | None = None) -> None:
        self.editor = editor
        self._buffers: dict[str, Buffer] = {}

    def _unique(self, name: str) -> str:
        if name not in self._buffers:
            return name
        n = 2
        while f"{name}<{n}>" in self._buffers:
            n += 1
        return f"{name}<{n}>"

    @provisional("0.1")
    def new(self, name: str, text: str = "") -> Buffer:
        """Create a buffer.  NAME is made unique if it is taken."""
        buffer = Buffer(self._unique(name), text)
        buffer.undo.clear()
        self._buffers[buffer.name] = buffer
        buffer_created.run(buffer, buffer=buffer)
        return buffer

    @provisional("0.1")
    def get(self, name: str) -> Buffer | None:
        return self._buffers.get(name)

    @provisional("0.1")
    def find_file(self, path: Path | str) -> Buffer | None:
        """The buffer already visiting PATH, if any."""
        resolved = Path(path).expanduser().resolve()
        for buffer in self._buffers.values():
            if buffer.file is not None and buffer.file == resolved:
                return buffer
        return None

    @provisional("0.1")
    def visit(self, path: Path | str, *, as_text: bool = False) -> Buffer:
        """The buffer visiting PATH, reading the file if it is not open yet.

        A file that is looked at and not edited (an image, a PDF, audio,
        video: doc/MEDIA.md) is not read: its buffer says what it is, and a
        frontend draws it.  With AS_TEXT it is read as any file is."""
        resolved = Path(path).expanduser().resolve()
        existing = self.find_file(resolved)
        if existing is not None:
            return existing
        if not as_text:
            from rig import media

            found = media.of(resolved)
            if found is not None:
                return self._visit_media(found)
            if resolved.suffix == ".ipynb":
                shown = self._visit_notebook(resolved)
                if shown is not None:
                    return shown
        text, encoding, bom, newline, fallback = "", "utf-8", False, "\n", False
        # Taken before the file is read: if it is written meanwhile, the stamp
        # is the older one, and the file is seen to have changed.
        stamp = stamp_of(resolved)
        if resolved.exists():
            text, encoding, bom, newline, fallback = decode(resolved.read_bytes())
        buffer = Buffer(self._unique(resolved.name), text, file=resolved)
        buffer.encoding, buffer.bom, buffer.newline = encoding, bom, newline
        buffer.decode_fallback = fallback
        buffer.disk_stamp = stamp
        self._buffers[buffer.name] = buffer
        from rig import modes

        buffer.set_mode(modes.mode_for(resolved.name, text.split("\n", 1)[0]))
        buffer_created.run(buffer, buffer=buffer)
        return buffer

    def _visit_media(self, found: Any) -> Buffer:
        from rig import media, modes

        buffer = Buffer(self._unique(found.path.name), media.description(found), file=found.path)
        buffer.media = found
        buffer.read_only = True
        buffer.disk_stamp = stamp_of(found.path)
        self._buffers[buffer.name] = buffer
        mode = modes.lookup(found.kind)
        if mode is not None:
            buffer.set_mode(mode)
        buffer_created.run(buffer, buffer=buffer)
        return buffer

    def _visit_notebook(self, resolved: Path) -> Buffer | None:
        """A buffer that shows the notebook at RESOLVED as cells
        (doc/NOTEBOOKS.md), or None for a file that cannot be shown so."""
        from rig.notebook import notebook as notebooks

        stamp = stamp_of(resolved)
        try:
            found, text = notebooks.read(resolved, resolved.read_bytes())
        except OSError:
            return None
        except notebooks.NotANotebook as error:
            notebooks.refused(resolved, str(error))
            return None
        buffer = Buffer(self._unique(resolved.name), text, file=resolved)
        buffer.newline = found.document.style.newline
        buffer.disk_stamp = stamp
        self._buffers[buffer.name] = buffer
        if not found.document.faithful:
            notebooks.unfaithful(resolved)
        found.attach(buffer)
        buffer.set_mode(found.mode())
        buffer_created.run(buffer, buffer=buffer)
        return buffer

    @provisional("0.1")
    def rename(self, buffer: Buffer, name: str) -> None:
        """Call BUFFER NAME, made unique if another has it."""
        if self._buffers.get(buffer.name) is not buffer or name == buffer.name:
            return
        del self._buffers[buffer.name]
        buffer.name = self._unique(name)
        self._buffers[buffer.name] = buffer

    @provisional("0.1")
    def kill(self, buffer: Buffer) -> None:
        if self._buffers.get(buffer.name) is buffer:
            buffer_killed.run(buffer, buffer=buffer)
            del self._buffers[buffer.name]

    def __iter__(self) -> Iterator[Buffer]:
        return iter(list(self._buffers.values()))

    def __len__(self) -> int:
        return len(self._buffers)

    def __contains__(self, name: object) -> bool:
        return name in self._buffers
