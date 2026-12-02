"""Undo that lasts (ENGINE 5.5, ALG-41): the undo tree of a file's buffer,
kept across a restart.

The tree is written to `undo/` in the data directory when the buffer is
saved, and read back when the file is next visited.  Each file has one JSON
file there, named by a hash of its path.  A stored tree holds the SHA-256
hash of the bytes of the file as it was saved, and it is used again only if
the file still has that hash: the edits of a tree are positions in one text,
and applied to another they would damage it.

A tree is taken on the owner thread after a save.  A worker thread hashes
the file and writes the tree, and writes nothing if the file is no longer as
the save left it.  A tree that is longer than `undo_persist_limit` is cut
(`chosen`).
"""

from __future__ import annotations

import contextlib
import hashlib
import heapq
import itertools
import json
import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig.options import Option
from rig.stability import provisional
from rig.text.buffer import Buffer, Stamp, after_save, buffer_created, stamp_of
from rig.text.undo import Edit, UndoGroup, UndoLog, invocation

if TYPE_CHECKING:
    from rig.editor import Editor

FORMAT = 1
KEEP_DAYS = 90  # a stored tree that was not written for this long is removed

Option(
    "undo_persist",
    bool,
    True,
    "Whether the undo history of a file is kept when the editor stops, so that "
    "changes made before a restart can still be undone.",
    group="Files and session",
)
Option(
    "undo_persist_limit",
    int,
    1_000_000,
    "The most characters of removed and inserted text that the stored undo history "
    "of one file holds. The oldest changes are left out first.",
    minimum=0,
    group="Files and session",
)


# -- a tree as it is written down ----------------------------------------------------


def chosen(log: UndoLog, limit: int) -> tuple[UndoGroup, list[UndoGroup]]:
    """The part of LOG's tree to store when all of it may be longer than
    LIMIT characters: (the node that becomes the root, the groups under it
    that are kept, in the order they were made).

    It starts at the node that the text is at and grows by the newest
    neighbouring group until the next one does not fit.  A neighbour is a
    child of a node already taken, or the group of the topmost node taken,
    which adds its parent.  What is kept is therefore connected, and holds
    the newest changes around where the text is."""
    top = log.current
    kept: list[UndoGroup] = []
    total = 0
    # The groups that could be added next, newest first.
    waiting: list[tuple[int, int, UndoGroup]] = []
    tie = itertools.count()

    def offer(group: UndoGroup) -> None:
        heapq.heappush(waiting, (-group.seq, next(tie), group))

    for child in top.children:
        offer(child)
    if top.parent is not None:
        offer(top)
    while waiting:
        group = heapq.heappop(waiting)[2]
        if total + group.size > limit:
            break
        total += group.size
        kept.append(group)
        if group is top:
            # Its parent is the topmost node now, with its other children.
            parent = group.parent
            assert parent is not None
            top = parent
            for child in parent.children:
                if child is not group:
                    offer(child)
            if parent.parent is not None:
                offer(parent)
        else:
            for child in group.children:
                offer(child)
    return top, sorted(kept, key=lambda group: group.seq)


def _selections(saved: Any) -> Any:
    """SAVED, a group's selections, if it is what the dispatcher keeps:
    (ranges, the index of the primary).  Anything else is not stored."""
    if not isinstance(saved, tuple):
        return None
    pair = cast(tuple[Any, ...], saved)
    if len(pair) != 2 or not isinstance(pair[0], list) or not isinstance(pair[1], int):
        return None
    ranges: list[list[int]] = []
    for item in cast(list[Any], pair[0]):
        if not isinstance(item, (tuple, list)):
            return None
        ends: tuple[Any, ...] = tuple(cast(Any, item))
        if len(ends) != 2 or not all(isinstance(end, int) for end in ends):
            return None
        ranges.append([ends[0], ends[1]])
    return [ranges, pair[1]]


def to_record(log: UndoLog, limit: int) -> dict[str, Any] | None:
    """LOG's tree as it is stored, or None if there is nothing to undo or redo
    in what is kept of it.  A node is [parent, time, edits, selections
    before, selections after, the child that redo goes to]; the first is the
    root, and a parent comes before its children."""
    found = taken(log, limit)
    return found[0] if found is not None else None


def taken(log: UndoLog, limit: int) -> tuple[dict[str, Any], list[UndoGroup]] | None:
    """What `to_record` gives, and the groups that its nodes after the root
    are of, in the same order."""
    top, kept = chosen(log, limit)
    if not kept:
        return None
    index = {id(top): 0}
    for n, group in enumerate(kept, start=1):
        index[id(group)] = n

    def branch(node: UndoGroup) -> int:
        children = node.children
        if not children:
            return -1
        preferred = children[min(max(node.branch, 0), len(children) - 1)]
        return index.get(id(preferred), -1)

    nodes: list[list[Any]] = [[-1, 0.0, [], None, None, branch(top)]]
    for group in kept:
        parent = group.parent
        assert parent is not None
        nodes.append(
            [
                index[id(parent)],
                group.time,
                [[edit.pos, edit.removed, edit.inserted] for edit in group.edits],
                _selections(group.before),
                _selections(group.after),
                branch(group),
            ]
        )
    return {"format": FORMAT, "current": index[id(log.current)], "nodes": nodes}, kept


def refresh(record: dict[str, Any], groups: list[UndoGroup]) -> None:
    """Put in RECORD the selections that GROUPS have now.  A group that a
    command made has them only once that command is over."""
    nodes: list[list[Any]] = record["nodes"]
    for node, group in zip(nodes[1:], groups, strict=True):
        node[3], node[4] = _selections(group.before), _selections(group.after)


def _restored(saved: Any) -> Any:
    if saved is None:
        return None
    ranges, primary = saved
    return ([(int(a), int(h)) for a, h in ranges], int(primary))


def from_record(record: Any) -> tuple[UndoGroup, UndoGroup]:
    """(the root, the node that the text is at) of the tree that RECORD
    holds.  Raises ValueError if it is not a tree as `to_record` writes one."""
    try:
        if record["format"] != FORMAT:
            raise ValueError("another format")
        made: list[UndoGroup] = []
        preferred: list[int] = []
        for n, (parent, when, edits, before, after, branch) in enumerate(record["nodes"]):
            group = UndoGroup(0, seq=n, time=float(when))
            for pos, removed, inserted in edits:
                if not (isinstance(pos, int) and isinstance(removed, str)):
                    raise ValueError("not an edit")
                if not isinstance(inserted, str) or pos < 0:
                    raise ValueError("not an edit")
                group.edits.append(Edit(pos, removed, inserted))
            group.before, group.after = _restored(before), _restored(after)
            if n == 0:
                if parent != -1 or edits:
                    raise ValueError("no root")
            else:
                if not (isinstance(parent, int) and 0 <= parent < n):
                    raise ValueError("a node before its parent")
                group.parent = made[parent]
                made[parent].children.append(group)
            made.append(group)
            preferred.append(int(branch))
        for group, branch in zip(made, preferred, strict=True):
            if 0 <= branch < len(made) and made[branch] in group.children:
                group.branch = group.children.index(made[branch])
        current = record["current"]
        if not (isinstance(current, int) and 0 <= current < len(made)):
            raise ValueError("no current node")
        return made[0], made[current]
    except (KeyError, TypeError, IndexError) as exc:
        raise ValueError(f"not a stored undo tree: {exc}") from None


# -- the files -------------------------------------------------------------------------


def path_for(root: Path, file: Path) -> Path:
    """Where the tree of FILE is stored under ROOT."""
    name = hashlib.sha256(str(file).encode("utf-8", "surrogateescape")).hexdigest()[:32]
    return root / f"{name}.json"


def _write(path: Path, record: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(record, out, separators=(",", ":"))
    os.replace(tmp, path)


def write(path: Path, file: Path, stamp: Stamp, record: dict[str, Any] | None) -> bool:
    """Store RECORD as the tree of FILE, which the save left with STAMP.  The
    file is hashed here, in a worker thread.  With no record, or if the file
    is no longer as the save left it, nothing is stored and what was stored
    is removed: it would be of a text that the file does not hold.  Returns
    whether a tree was stored."""
    if record is not None and stamp_of(file) == stamp:
        with contextlib.suppress(OSError):
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            if stamp_of(file) == stamp:
                _write(path, {**record, "file": str(file), "hash": digest})
                return True
    with contextlib.suppress(OSError):
        path.unlink()
    return False


def form_of(buffer: Buffer) -> str:
    """What the text of BUFFER is of its file: "" when it is the file's own
    text, and the name of the buffer's format when it is not (a notebook
    shown as cells: doc/NOTEBOOKS.md).  A tree is of a text in one form."""
    return str(getattr(buffer.format, "form", "")) if buffer.format is not None else ""


def read(path: Path, file: Path, data: bytes, form: str = "") -> tuple[UndoGroup, UndoGroup] | None:
    """The stored tree of FILE, whose bytes are DATA: (root, current).  None
    if there is none, or it is of other bytes; one of other bytes is removed.

    FORM is what the buffer's text is of the file (`form_of`).  A tree that
    was stored for the file in another form is of another text though the
    bytes are the same: it is not used, and it is left for the buffer that
    it is of."""
    try:
        record: Any = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        return None
    except ValueError:
        record = None
    try:
        if not isinstance(record, dict):
            raise ValueError("not a record")
        fields = cast(dict[str, Any], record)
        if fields.get("file") != str(file):
            raise ValueError("another file")
        if fields.get("form", "") != form:
            return None  # before the bytes are compared: in another form they may differ
        if fields.get("hash") != hashlib.sha256(data).hexdigest():
            raise ValueError("other contents")
        return from_record(fields)
    except ValueError:
        with contextlib.suppress(OSError):
            path.unlink()
        return None


def prune(root: Path, days: float = KEEP_DAYS, *, now: float | None = None) -> int:
    """Remove the stored trees that were not written for DAYS.  Returns how many."""
    limit = (time.time() if now is None else now) - days * 86_400
    removed = 0
    with contextlib.suppress(OSError):
        for entry in os.scandir(root):
            with contextlib.suppress(OSError):
                if entry.is_file() and entry.stat().st_mtime < limit:
                    os.unlink(entry.path)
                    removed += 1
    return removed


@provisional("0.1")
class UndoStore:
    """The stored undo trees of one editor."""

    def __init__(self, editor: Editor, root: Path) -> None:
        self.editor = editor
        self.root = root
        self._io = threading.Lock()
        # Writes are numbered in the order they were decided on the owner
        # thread.  One is passed over if a later one for the same file has
        # been done already.
        self._order = itertools.count(1)
        self._done: dict[Path, int] = {}
        # Decided and not yet done: by the stored file, (number, file, stamp, record).
        self._waiting: dict[Path, tuple[int, Path, Stamp, dict[str, Any] | None]] = {}
        # Taken while a command was running, and not written until it is
        # over: (the stored file, number, record, the groups of its nodes).
        self._unsettled: list[tuple[Path, int, dict[str, Any], list[UndoGroup]]] = []

    def start(self) -> None:
        """Remove, in a worker thread, the trees that have not been used for long."""
        editor = self.editor
        if editor.loop is not None:
            work = editor.aguard("tidying the stored undo", editor.in_thread(prune, self.root))
            editor.keep_task(editor.loop.create_task(work))

    def saved(self, buffer: Buffer) -> None:
        """BUFFER was written to its file: store its tree as it is now."""
        editor = self.editor
        file, stamp = buffer.file, buffer.disk_stamp
        if file is None or stamp is None or buffer.media is not None:
            return
        if not editor.options.undo_persist:
            return
        found = taken(buffer.undo, int(editor.options.undo_persist_limit))
        record = found[0] if found is not None else None
        if record is not None and form_of(buffer):
            record["form"] = form_of(buffer)
        path = path_for(self.root, file)
        order = next(self._order)
        self._waiting[path] = (order, file, stamp, record)
        if found is not None and invocation.get() is not None and editor.loop is not None:
            # A command is saving.  What it changed as it saved (trailing
            # whitespace, say) is a group whose selections the dispatcher
            # records when the command is over: `settle` writes it then.
            self._unsettled.append((path, order, found[0], found[1]))
            return
        self._start(path)

    def _start(self, path: Path) -> None:
        editor = self.editor
        if editor.loop is None:
            self._flush(path)
            return
        work = editor.aguard("storing the undo history", editor.in_thread(self._flush, path))
        editor.keep_task(editor.loop.create_task(work))

    def _refresh_unsettled(self) -> list[Path]:
        """Bring the records that waited for a command up to date.  Returns
        the stored files that are still to be written from them."""
        unsettled, self._unsettled = self._unsettled, []
        ready: list[Path] = []
        for path, order, record, groups in unsettled:
            waiting = self._waiting.get(path)
            if waiting is not None and waiting[0] == order:  # not replaced by a later save
                refresh(record, groups)
                ready.append(path)
        return ready

    def settle(self) -> None:
        """A command is over (the dispatcher says so, after it has recorded
        the selections): write the trees that were taken while it ran."""
        if self._unsettled:
            for path in self._refresh_unsettled():
                self._start(path)

    def _flush(self, path: Path) -> None:
        """Do the write that is waiting for PATH, if it has not been done."""
        with self._io:
            waiting = self._waiting.pop(path, None)
            if waiting is None:
                return
            order, file, stamp, record = waiting
            if order <= self._done.get(path, 0):
                return
            self._done[path] = order
            write(path, file, stamp, record)

    def close(self) -> None:
        """The engine is stopping: do the writes that are still waiting."""
        self._refresh_unsettled()
        for path in list(self._waiting):
            self._flush(path)

    def visited(self, buffer: Buffer) -> bool:
        """BUFFER was made for its file: give it the stored tree, if the file
        still holds the bytes that the tree is of.  Returns whether it did."""
        file = buffer.file
        if file is None or buffer.media is not None or not self.editor.options.undo_persist:
            return False
        path = path_for(self.root, file)
        if not path.exists():
            return False
        # The bytes of the text that was read, and not the file read again:
        # the file may have been written since.
        found = read(path, file, buffer.encoded(), form_of(buffer))
        if found is None:
            return False
        buffer.undo.install(*found)
        return True


def _store() -> UndoStore | None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    return getattr(editor, "undo_store", None)


def _saved(buffer: Buffer) -> None:
    store = _store()
    if store is not None:
        store.saved(buffer)


def _created(buffer: Buffer) -> None:
    store = _store()
    if store is not None and buffer.file is not None:
        store.visited(buffer)


after_save.add(_saved)
buffer_created.add(_created)
