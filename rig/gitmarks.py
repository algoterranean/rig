"""Marks in the gutter for the lines of a file that differ from what git has
staged (WORKSPACE 5.5.1).

A buffer that visits a file which git tracks, and that a window shows, has
its text compared with the index's version of the file.  The comparing is
done in a worker thread, a moment after the last edit.  The index's version
is read from git once for each time the files are said to have changed
(`filetree.changed`).
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rig import git, vcs
from rig.hooks import post_command, ui_attached
from rig.options import Option
from rig.text.buffer import Buffer, Change

if TYPE_CHECKING:
    from rig.editor import Editor

LAYER = "git"
COLUMN = "changes"  # the gutter column the marks are in
# Above this many lines in the two versions together nothing is marked.
MAX_LINES = 40_000
MAX_MARKED = 5000  # lines of one buffer that get a mark; the rest of a longer change get none
RECOMPUTE_AFTER = 0.3  # seconds after the last edit

# What is put in the gutter for each kind of block, and the face it is in.
_MARKS = {
    "added": ("┃", "added"),
    "changed": ("┃", "warning"),
    "removed": ("▔", "error"),  # lines were taken out above this line
    "removed-below": ("▁", "error"),  # the last lines of the file were taken out
}

# A marked block: the first and last line of it, from 1, and its kind.
Block = tuple[int, int, str]


def marks(old: str, new: str) -> list[Block] | None:
    """The blocks of NEW that differ from OLD, in order.  A block of lines
    that are new is "added", and one that stands where other lines stood is
    "changed".  Where lines were taken out, the one line that follows them is
    "removed", or the last line of all is "removed-below".  None when the
    two are too long to compare."""
    a, b = old.split("\n"), new.split("\n")
    if len(a) + len(b) > MAX_LINES:
        return None
    # Most of a file is as it was: only what is between the first and the
    # last line that differ is compared.
    head = 0
    limit = min(len(a), len(b))
    while head < limit and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < limit - head and a[len(a) - 1 - tail] == b[len(b) - 1 - tail]:
        tail += 1
    middle_a, middle_b = a[head : len(a) - tail], b[head : len(b) - tail]
    found: list[Block] = []
    matcher = difflib.SequenceMatcher(None, middle_a, middle_b, autojunk=False)
    for tag, _a1, _a2, b1, b2 in matcher.get_opcodes():
        first, last = head + b1 + 1, head + b2
        if tag == "insert":
            found.append((first, last, "added"))
        elif tag == "replace":
            found.append((first, last, "changed"))
        elif tag == "delete":
            if first <= len(b):
                found.append((first, first, "removed"))
            else:
                found.append((len(b), len(b), "removed-below"))
    return found


@dataclass
class _State:
    """What is kept for one buffer."""

    asked: int = -1  # the `files_generation` at which git was last asked
    request: int = 0  # how many times it was decided anew what the buffer gets
    index: str | None = None  # the index's version of the file; None if git has none
    blocks: list[Block] = field(default_factory=list[Block])
    edits: int = 0  # how many times the text has changed
    marked: tuple[int, int] | None = None  # the (edits, id of index) the marks are of
    timer: Any = None
    computing: bool = False
    listening: bool = False


def _state(buffer: Buffer) -> _State:
    found = buffer.locals.get("_git_marks")
    if not isinstance(found, _State):
        found = buffer.locals["_git_marks"] = _State()
    return found


def blocks_of(buffer: Buffer) -> list[Block]:
    """The marked blocks of BUFFER, as they were last worked out."""
    found = buffer.locals.get("_git_marks")
    return list(found.blocks) if isinstance(found, _State) else []


def _alive(editor: Editor, buffer: Buffer) -> bool:
    return any(buffer is other for other in editor.buffers)


def _background(editor: Editor, where: str, work: Any) -> None:
    """Run WORK as housekeeping of the editor's own: it is not among `ed.tasks`."""
    if editor.loop is None:
        work.close()
        return
    editor.keep_task(editor.loop.create_task(editor.aguard(where, work)))


def look(editor: Editor) -> None:
    """See that every buffer a window shows is marked for what git says now.
    Cheap when nothing has changed: it is run after every command."""
    generation = editor.files_generation
    seen: set[int] = set()
    for frame in editor.frames.values():
        for view in frame.views.values():
            buffer: Buffer = view.buffer
            if buffer.file is None or id(buffer) in seen:
                continue
            seen.add(id(buffer))
            state = _state(buffer)
            if state.asked == generation:
                continue
            state.asked = generation
            state.request += 1  # an answer still on its way is to an older question
            # A file in no repository is not asked about: git is not started
            # for it.  The branch is read from a file, and costs a stat.
            if not buffer.options.git_gutter or vcs.branch(buffer.file) is None:
                _clear(editor, buffer, state)
                continue
            work = _read(editor, buffer, state, state.request)
            _background(editor, "reading git's version", work)


def _clear(editor: Editor, buffer: Buffer, state: _State) -> None:
    state.index = None
    state.marked = None
    if state.blocks or len(buffer.layer(LAYER)):
        state.blocks = []
        buffer.layer(LAYER).clear()
        editor.update_frames()


async def _read(editor: Editor, buffer: Buffer, state: _State, request: int) -> None:
    """Ask git for the index's version of BUFFER's file, and mark the buffer by it."""
    file = buffer.file
    if file is None:
        return
    # From the file's own directory, so that the repository need not be found first.
    text = await git.show(file.parent, f":./{file.name}")
    if state.request != request or not _alive(editor, buffer) or buffer.file != file:
        # Decided again since (the files changed, the option was set), or the buffer has gone.
        return
    if text is not None and buffer.format is not None:
        # The index holds the file, and the buffer holds what its format
        # makes of the file (a notebook's cells): that is what is compared.
        try:
            text = buffer.text_of(text.encode("utf-8"))
        except ValueError:
            text = None  # what is in the index cannot be shown as the buffer is
    if text is None:
        _clear(editor, buffer, state)  # git does not track it
        return
    state.index = text
    _column(buffer)
    _listen(editor, buffer, state)
    await _compute(editor, buffer, state)


def _column(buffer: Buffer) -> None:
    """Give BUFFER the gutter column the marks are in, after the line numbers."""
    columns = list(buffer.options.gutter_columns)
    if COLUMN not in columns:
        at = columns.index("numbers") + 1 if "numbers" in columns else len(columns)
        columns.insert(at, COLUMN)
        buffer.options.gutter_columns = columns


def _listen(editor: Editor, buffer: Buffer, state: _State) -> None:
    if state.listening:
        return
    state.listening = True

    def changed(change: Change) -> None:
        if not change.text_changed:
            return  # a redraw, such as the marks themselves ask for
        state.edits += 1
        # Not at every key: once the typing has paused.
        if state.timer is not None:
            state.timer.cancel()
        state.timer = editor.after(RECOMPUTE_AFTER, paused)

    def paused() -> None:
        state.timer = None
        if _alive(editor, buffer):
            _background(editor, "marking what git has not", _compute(editor, buffer, state))

    buffer.add_listener(changed)


async def _compute(editor: Editor, buffer: Buffer, state: _State) -> None:
    """Compare BUFFER with the index's version, in a worker thread, and mark it."""
    if state.computing:
        return  # the one that is running looks again before it ends
    state.computing = True
    try:
        while state.index is not None and _alive(editor, buffer):
            index = state.index
            of = (state.edits, id(index))
            if state.marked == of:
                return
            found = await editor.in_thread(marks, index, buffer.text)
            if (state.edits, id(state.index)) != of:
                continue  # typed in, or staged, while it was compared
            state.marked = of
            _mark(editor, buffer, state, found or [])
            return
    finally:
        state.computing = False


def _mark(editor: Editor, buffer: Buffer, state: _State, found: list[Block]) -> None:
    layer = buffer.layer(LAYER)
    layer.clear()
    state.blocks = found
    left = MAX_MARKED
    for first, last, kind in found:
        text, face = _MARKS[kind]
        last = min(last, buffer.line_count, first + left - 1)
        left -= max(0, last - first + 1)
        for line in range(first, last + 1):
            layer.add(
                buffer.line_start(line),
                buffer.line_end(line),
                gutter={"column": COLUMN, "text": text, "face": face},
            )
    editor.update_frames()


def _option_changed(_value: Any, _buffer: Any) -> None:
    from rig.editor import current

    editor = current()
    for buffer in editor.buffers:
        found = buffer.locals.get("_git_marks")
        if isinstance(found, _State):
            found.asked = -1  # looked at again, whichever way the option now is
    look(editor)


git_gutter = Option(
    "git_gutter",
    bool,
    True,
    "Mark, in the gutter, the lines of a file that differ from what git has staged.",
    group="Git",
)
git_gutter.on_change.add(_option_changed)


@post_command.add
def _after_command(_command: Any) -> None:
    from rig.editor import current

    look(current())  # a buffer may have been shown that was not on show before


@ui_attached.add
def _attached(frame: Any) -> None:
    look(frame.editor)
