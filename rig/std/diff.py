"""Standard commands: comparing two texts side by side (WORKSPACE 8).

Two files, two buffers, or a buffer and its file; stepping between the
blocks that differ; and copying a block from one side to the other.  The
diff that git's commands open (`rig/std/git.py`) is the same view, and
these commands work in it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from rig import diff as diffs
from rig import gitmarks, modes
from rig.commands import Ask, alias, command
from rig.editor import current, ed
from rig.errors import RigError
from rig.hooks import post_command
from rig.options import Option
from rig.text.buffer import Buffer


def _compare_again(_value: Any, buffer: Any) -> None:
    if buffer is not None:
        return  # set for one buffer: a diff has two, and goes by the editor's
    for frame in list(current().frames.values()):
        if frame.diff is not None and not frame.diff.ended:
            frame.diff.compute()


ignore_whitespace = Option(
    diffs.OPTION,
    bool,
    False,
    "Whether a comparison takes two lines for the same when they differ only in "
    "their spaces and tabs.",
    group="Diff",
)
ignore_whitespace.on_change.add(_compare_again)


def temporary(name: str, text: str, like: str) -> Buffer:
    """A read-only buffer holding TEXT, a version of the file called LIKE."""
    buffer = ed.buffers.new(name, text)
    buffer.set_mode(modes.mode_for(like, text.split("\n", 1)[0]))
    buffer.undo.clear()
    buffer.saved_tick = buffer.tick
    buffer.read_only = True
    buffer.locals["unlisted"] = True  # not a tab of anything, nor a row in the sidebar
    return buffer


def close_last() -> None:
    """End the diff on show, if there is one, with its buffers and its
    window: there is one at a time in a frame."""
    frame = ed.frame
    if frame is not None and frame.diff is not None:
        frame.diff.end(close=True)


def open_diff(old: Buffer, new: Buffer, *, title: str, made: list[Buffer]) -> diffs.Diff:
    """Show OLD at the left of NEW, as a diff called TITLE.  MADE are the
    buffers that were made for it, which go when it does."""
    frame = ed.frame
    assert frame is not None
    close_last()
    # The new side goes in the window as any buffer would, so that window
    # keeps its tabs; the old side gets a window of its own at its left.
    ed.show(new, focus=True)
    right = frame.window
    left = frame.split(right, "h", focus=False)
    parent: Any = frame._parent_of(left)  # pyright: ignore[reportPrivateUsage]
    if parent is not None:
        a, b = parent.children.index(right), parent.children.index(left)
        parent.children[a], parent.children[b] = left, right
    left.show(old)
    shown = diffs.Diff(frame, left, right, title=title, temporary=made)
    frame.diff = shown
    changes = shown.changes()
    if shown.too_big:
        ed.message(f"{title}. Too long to mark what differs.")
    elif not changes:
        ed.message(f"{title}. The two are the same.")
    else:
        _go(shown, right, changes[0])
        count = len(changes)
        ed.message(f"{title}. {count} change{'s' if count != 1 else ''}.")
    return shown


# -- what is compared (WORKSPACE 8.2) ------------------------------------------------


def _text_file(path: Path) -> Path:
    from rig import media

    path = Path(path).expanduser()
    if path.is_dir():
        raise RigError(f"{path} is a directory")
    if not path.is_file():
        raise RigError(f"{path} does not exist")
    if media.of(path.resolve()) is not None:
        raise RigError(f"{path} is not text")
    return path.resolve()


@command(name="diff.files")
def compare_files(
    old: Annotated[Path, Ask.file("Compare file: ")],
    new: Annotated[Path, Ask.file("With file: ")],
) -> None:
    """Compare two files side by side: OLD at the left, NEW at the right.
    Both are visited, and both sides can be edited."""
    first, second = _text_file(old), _text_file(new)
    if first == second:
        raise RigError("That is the same file twice")
    left, right = ed.buffers.visit(first), ed.buffers.visit(second)
    open_diff(left, right, title=f"{left.name} ↔ {right.name}", made=[])


@command(name="diff.buffers")
def compare_buffers(
    old: Annotated[str, Ask.buffer("Compare buffer: ")],
    new: Annotated[str, Ask.buffer("With buffer: ")],
) -> None:
    """Compare two buffers side by side: OLD at the left, NEW at the right."""
    found: list[Buffer] = []
    for name in (old, new):
        buffer = ed.buffers.get(name)
        if buffer is None:
            raise RigError(f"There is no buffer called {name}")
        found.append(buffer)
    if found[0] is found[1]:
        raise RigError("That is the same buffer twice")
    # A buffer that was made for the diff on show (the file as it is on the
    # disk, say) would go with that diff: it is this one's now.
    frame = ed.frame
    last: diffs.Diff | None = frame.diff if frame is not None else None
    made = [buffer for buffer in found if last is not None and buffer in last.temporary]
    if last is not None:
        last.temporary = [buffer for buffer in last.temporary if buffer not in made]
    open_diff(found[0], found[1], title=f"{old} ↔ {new}", made=made)


@command(name="diff.with_file")
def compare_with_file() -> None:
    """Compare the buffer with its file as it is on the disk, which shows
    what has not been saved: the file at the left, the buffer at the right."""
    frame = ed.frame
    assert frame is not None
    shown: diffs.Diff | None = frame.diff
    # Run in a diff, it is about the side that is somebody's file.
    buffer = shown.new_buffer if shown is not None and shown.side(frame.focus) == 0 else ed.buffer
    with_file(buffer)


def with_file(buffer: Buffer) -> diffs.Diff:
    """Show the file of BUFFER as it is on the disk at the left of BUFFER."""
    if buffer.file is None:
        raise RigError("The buffer has no file")
    if not buffer.file.is_file():
        raise RigError(f"{buffer.file} is not there to compare with")
    try:
        # With `learn`: a cell that only the file has may be taken into the
        # buffer from this comparison, and must come with what it has there.
        text = buffer.text_of(buffer.file.read_bytes(), learn=True)
    except ValueError as error:
        name = buffer.file.name
        raise RigError(f"{name} on disk cannot be compared with the buffer: {error}") from None
    name = buffer.file.name
    old = temporary(f"*{name} (on disk)*", text, name)
    return open_diff(old, buffer, title=f"{name}: on disk ↔ buffer", made=[old])


# -- moving between the blocks (WORKSPACE 8.3) -----------------------------------------


def _go(shown: diffs.Diff, view: Any, block: diffs.Block) -> None:
    """Put VIEW's cursor at BLOCK, and bring the other side to match."""
    side = shown.side(view)
    line = (block[1] if side == 0 else block[3]) + 1
    line = max(1, min(view.buffer.line_count, line))
    start = view.buffer.line_start(line)
    view.selections.set([(start, start)])
    view.reveal(start, "center")
    other = shown.new if side == 0 else shown.old
    there = max(1, min(other.buffer.line_count, (block[3] if side == 0 else block[1]) + 1))
    start = other.buffer.line_start(there)
    other.selections.set([(start, start)])
    other.reveal(start, "center")


def _shown() -> tuple[diffs.Diff, Any, int]:
    """The diff on show, and the side these commands work in: the one with
    the keyboard, or the new side when neither has it."""
    frame = ed.frame
    shown: diffs.Diff | None = frame.diff if frame is not None else None
    if shown is None or not shown.alive():
        raise RigError("No diff is on show")
    assert frame is not None
    view: Any = frame.focus if shown.side(frame.focus) is not None else shown.new
    side = shown.side(view)
    assert side is not None
    return shown, view, side


def _step_marks(direction: int) -> None:
    """With no diff on show: go to the next block that the gutter marks as
    differing from what git has staged (WORKSPACE 5.5.1)."""
    frame = ed.frame
    assert frame is not None
    view = frame.focus
    blocks = gitmarks.blocks_of(view.buffer)
    if not blocks:
        raise RigError("No diff is on show, and no changes are marked in this buffer")
    here = view.buffer.line_offset(view.cursor.pos)[0]
    starts = [first for first, _, _ in blocks]
    if direction > 0:
        index = next((i for i, start in enumerate(starts) if start > here), None)
    else:
        index = next((i for i in reversed(range(len(starts))) if starts[i] < here), None)
    if index is None:
        raise RigError("No more changes that way")
    line = max(1, min(view.buffer.line_count, starts[index]))
    start = view.buffer.line_start(line)
    view.selections.set([(start, start)])
    view.reveal(start, "center")
    ed.message(f"Change {index + 1} of {len(blocks)}")


def _step(direction: int) -> None:
    frame = ed.frame
    on_show: diffs.Diff | None = frame.diff if frame is not None else None
    if on_show is None or not on_show.alive():
        _step_marks(direction)
        return
    shown, view, side = _shown()
    shown.fresh()
    changes = shown.changes()
    if not changes:
        raise RigError("The two are the same")
    here = view.buffer.line_offset(view.cursor.pos)[0] - 1
    starts = [block[1] if side == 0 else block[3] for block in changes]
    if direction > 0:
        index = next((i for i, start in enumerate(starts) if start > here), None)
    else:
        index = next((i for i in reversed(range(len(starts))) if starts[i] < here), None)
    if index is None:
        raise RigError("No more changes that way")
    _go(shown, view, changes[index])
    ed.message(f"Change {index + 1} of {len(changes)}")


@command(name="diff.next_change")
def next_change() -> None:
    """In a diff, go to the next place the two sides differ.  With no diff
    on show, go to the next block of the buffer that the gutter marks."""
    _step(1)


@command(name="diff.previous_change")
def previous_change() -> None:
    """In a diff, go to the previous place the two sides differ.  With no
    diff on show, go to the previous block of the buffer that the gutter marks."""
    _step(-1)


@command(name="diff.close")
def close_diff() -> None:
    """End the diff on show: its marks go, and the window at the left."""
    frame = ed.frame
    if frame is None or frame.diff is None:
        raise RigError("No diff is on show")
    frame.diff.end(close=True)


# -- moving a block across (WORKSPACE 8.3) ---------------------------------------------


def _copy(take: bool) -> None:
    shown, view, side = _shown()
    shown.fresh()
    line = view.buffer.line_offset(view.cursor.pos)[0]
    block = shown.block_at(side, line)
    if block is None:
        raise RigError("The two sides are the same here")
    to = side if take else 1 - side
    target = shown.buffers[to]
    if target.read_only:
        which = "This side" if take else "The other side"
        raise RigError(f"{which} cannot be changed: {target.name} is read-only")
    changed: Any = view if take else (shown.new if side == 0 else shown.old)
    before = (changed.selections.ranges(), changed.selections.primary_index)
    start = shown.copy(block, to)
    changed.selections.set([(start, start)])
    changed.reveal(start, "center")
    if not take:
        # The edit is in a window that the command was not run in, so its
        # selections are kept here for undo to put back, as the dispatcher
        # keeps those of the window that the command was run in.
        group = target.undo.last
        if group is not None:
            if group.before is None:
                group.before = before
            group.after = (changed.selections.ranges(), changed.selections.primary_index)
    left = len(shown.changes())
    rest = "The two are now the same." if not left else f"{left} left."
    ed.message(f"{'Took' if take else 'Gave'} the block. {rest}")


@command(name="diff.take")
def take() -> None:
    """In a diff, replace the block at the cursor with the other side's
    lines.  In the diff of a file against git, that puts back what git has."""
    _copy(take=True)


@command(name="diff.give")
def give() -> None:
    """In a diff, replace the other side's block with this side's lines.
    The edit is the other buffer's, and is undone there."""
    _copy(take=False)


alias("git.next_change", "diff.next_change")
alias("git.previous_change", "diff.previous_change")
alias("git.close_diff", "diff.close")


@post_command.add
def _after_command(_command: Any) -> None:
    # Closing either window, or showing something else in one, ends the diff.
    for frame in list(ed.frames.values()):
        if frame.diff is not None:
            diffs.check(frame)
