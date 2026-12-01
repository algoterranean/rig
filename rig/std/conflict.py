"""Standard commands: resolving merge conflicts in the buffer that has
git's markers (WORKSPACE 8.6).

The minor mode `conflict` is turned on for a file that is visited with a
conflict in it.  Its commands go from one conflict to the next and replace
a conflict with one of its sides, with both, or with the base.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from rig import conflict as conflicts
from rig.commands import Ask, command
from rig.conflict import Conflict, ConflictMode
from rig.disk import after_revert
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import global_map
from rig.text.buffer import Buffer, after_save, buffer_created

assert ConflictMode.keymap is not None
for _key, _name in [
    ("C-c ^ n", "conflict.next"),
    ("C-c ^ p", "conflict.previous"),
    ("C-c ^ o", "conflict.keep_ours"),
    ("C-c ^ t", "conflict.keep_theirs"),
    ("C-c ^ a", "conflict.keep_both"),
    ("C-c ^ b", "conflict.keep_base"),
]:
    ConflictMode.keymap.bind(_key, _name)


# -- when the mode is on ---------------------------------------------------------------


@buffer_created.add
@after_revert.add
def _look(buffer: Buffer) -> None:
    """Turn the mode on in a file's buffer that has a conflict in it."""
    if buffer.file is None or buffer.minor(ConflictMode) is not None:
        return
    text = buffer.text
    if conflicts.may_have(text) and conflicts.find(text.split("\n")):
        buffer.enable_minor(ConflictMode)


@after_save.add
def _saved(buffer: Buffer) -> None:
    # Kept on until now, so that undoing a choice shows the conflict again.
    mode = buffer.minor(ConflictMode)
    if mode is not None:
        mode.refresh()
        if not mode.conflicts:
            buffer.disable_minor(ConflictMode)


def _mode() -> ConflictMode:
    """The buffer's mode, its conflicts found as the text is now.  It is
    turned on if the buffer has a conflict and the mode was off."""
    buffer = ed.buffer
    mode: ConflictMode | None = buffer.minor(ConflictMode)
    if mode is None:
        text = buffer.text
        if not (conflicts.may_have(text) and conflicts.find(text.split("\n"))):
            raise RigError("There are no conflicts in this buffer")
        mode = buffer.enable_minor(ConflictMode)
    assert mode is not None
    mode.refresh()
    return mode


def _line() -> int:
    view: Any = ed.frame.focus
    return view.buffer.line_offset(view.cursor.pos)[0]


def _go(found: Conflict) -> None:
    view: Any = ed.frame.focus
    start = view.buffer.line_start(found.start + 1)
    view.selections.set([(start, start)])
    view.reveal(start, "center")


# -- going between them ----------------------------------------------------------------


def _step(direction: int) -> None:
    mode = _mode()
    found = mode.conflicts
    if not found:
        raise RigError("No conflicts are left")
    here = _line() - 1
    if direction > 0:
        index = next((i for i, c in enumerate(found) if c.start > here), None)
    else:
        index = next((i for i in reversed(range(len(found))) if found[i].start < here), None)
    if index is None:
        raise RigError("No more conflicts that way")
    _go(found[index])
    ed.message(f"Conflict {index + 1} of {len(found)}")


@command(name="conflict.next")
def next_conflict() -> None:
    """Go to the next merge conflict in the buffer."""
    _step(1)


@command(name="conflict.previous")
def previous_conflict() -> None:
    """Go to the previous merge conflict in the buffer."""
    _step(-1)


@command(name="conflict.visit")
def visit(path: Annotated[Path, Ask.file("File with conflicts: ")]) -> None:
    """Visit PATH and put the cursor at its first merge conflict."""
    target = Path(path).expanduser()
    if target.is_dir():
        raise RigError(f"{target} is a directory")
    buffer = ed.buffers.visit(target)
    ed.show(buffer, focus=True)
    _look(buffer)  # a buffer that was open before the merge wrote the markers
    mode: ConflictMode | None = buffer.minor(ConflictMode)
    if mode is not None:
        mode.refresh()
    if mode is None or not mode.conflicts:
        ed.message(f"{buffer.name} has no conflict markers")
        return
    _go(mode.conflicts[0])
    count = len(mode.conflicts)
    ed.message(f"{buffer.name}: {count} conflict{'s' if count != 1 else ''}")


# -- resolving one ---------------------------------------------------------------------

_KEPT = {"ours": "ours", "theirs": "theirs", "both": "both sides", "base": "the base"}


def _keep(which: str) -> None:
    mode = _mode()
    found = mode.at(_line())
    if found is None:
        raise RigError("The cursor is not in a conflict")
    if which == "base" and found.base_lines is None:
        raise RigError(
            "This conflict does not show the base. Git writes it when merge.conflictStyle is diff3"
        )
    view: Any = ed.frame.focus
    buffer: Buffer = view.buffer
    lines = buffer.text.split("\n")
    ranges = {
        "ours": [found.ours],
        "theirs": [found.theirs],
        "both": [found.ours, found.theirs],
        "base": [found.base_lines or (0, 0)],
    }[which]
    kept = [line for first, end in ranges for line in lines[first:end]]
    start = buffer.line_start(found.start + 1)
    if found.end + 1 < buffer.line_count:
        # Each line that goes, and each that is kept, has its line end after it.
        end, text = buffer.line_start(found.end + 2), "".join(line + "\n" for line in kept)
    else:
        # The last marker ends the text, with no line end after it.
        end, text = len(buffer), "\n".join(kept)
        if not kept and start > 0:
            start -= 1  # nothing is kept: the line end before the conflict goes too
    buffer.replace(start, end, text)
    start = min(start, len(buffer))
    view.selections.set([(start, start)])
    view.reveal(start)
    mode.refresh()
    left = len(mode.conflicts)
    if left:
        ed.message(f"Kept {_KEPT[which]}. {left} conflict{'s' if left != 1 else ''} left.")
        return
    keys = global_map.where_is("git.stage")
    how = f"{' '.join(keys)} (git.stage)" if keys else "git.stage"
    offer = f" Save it, and {how} stages it." if buffer.file is not None else ""
    ed.message(f"Kept {_KEPT[which]}. No conflicts are left in {buffer.name}.{offer}")


@command(name="conflict.keep_ours")
def keep_ours() -> None:
    """Resolve the merge conflict at the cursor with our side: the lines
    above its "=======" line."""
    _keep("ours")


@command(name="conflict.keep_theirs")
def keep_theirs() -> None:
    """Resolve the merge conflict at the cursor with their side: the lines
    below its "=======" line."""
    _keep("theirs")


@command(name="conflict.keep_both")
def keep_both() -> None:
    """Resolve the merge conflict at the cursor with both sides: ours, then theirs."""
    _keep("both")


@command(name="conflict.keep_base")
def keep_base() -> None:
    """Resolve the merge conflict at the cursor with the base: what both
    sides began from, where the conflict shows it."""
    _keep("base")
