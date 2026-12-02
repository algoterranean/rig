"""Standard commands: the undo tree (ENGINE 5.5).

`undo.tree` lists the undo steps of a buffer, one line for each, with the
branches that an edit after an undo left.  Return on a line takes the text to
that step.
"""

from __future__ import annotations

import time
from typing import Any, cast

from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import run as live
from rig.text.buffer import Buffer
from rig.text.undo import UndoGroup, UndoLog

LIST = "*undo tree*"
_OF = "_undo_tree_of"  # in the list's locals: the name of the buffer whose tree it shows
CLIP = 32  # how much of a change's text a line shows


class UndoTreeMode(live.SpecialMode):
    """The mode of the list of a buffer's undo steps."""

    name = "undo-tree"
    interactive = False
    keymap = Keymap("undo-tree")


assert UndoTreeMode.keymap is not None
UndoTreeMode.keymap.bind("<return>", "undo.tree_go")
UndoTreeMode.keymap.bind("<double-mouse-1>", "undo.tree_go")
UndoTreeMode.keymap.bind("g", "undo.tree")


def _quoted(text: str) -> str:
    shown = text[:CLIP].replace("\\", "\\\\").replace("\n", "\\n").replace("\t", "\\t")
    return f'"{shown}"' + ("…" if len(text) > CLIP else "")


def summary(group: UndoGroup, now: float | None = None) -> str:
    """One line about GROUP: when it was made and the beginning of its text."""
    if group.parent is None:
        return "the text as the buffer first held it"
    inserted = "".join(edit.inserted for edit in group.edits)
    removed = "".join(edit.removed for edit in group.edits)
    parts = [f"+ {_quoted(inserted)}"] if inserted else []
    if removed:
        parts.append(f"- {_quoted(removed)}")
    today = time.localtime(time.time() if now is None else now)[:3]
    when = time.localtime(group.time)
    stamp = time.strftime("%H:%M:%S" if when[:3] == today else "%Y-%m-%d %H:%M", when)
    return f"{stamp}  {'  '.join(parts) or '(no change)'}"


def rows(log: UndoLog, now: float | None = None) -> list[tuple[str, UndoGroup | None]]:
    """The lines of the list for LOG, each with the node that it is for.

    A node with one child is followed by it.  Under a node with several,
    each child begins a branch with a line that says which.  The older
    branches are indented; the newest goes on in the column of its parent,
    so that a long history of trying something and going back does not move
    ever further to the right."""
    found: list[tuple[str, UndoGroup | None]] = []
    stack: list[tuple[UndoGroup, int, str]] = [(log.root, 0, "")]
    while stack:
        node, depth, heading = stack.pop()
        pad = "  " * depth
        if heading:
            found.append((pad + heading, None))
        mark = "*" if node is log.current else "o"
        found.append((f"{pad}{mark} {summary(node, now)}", node))
        children = node.children
        if len(children) == 1:
            stack.append((children[0], depth, ""))
            continue
        count = len(children)
        for n in reversed(range(count)):
            note = "  (redo goes here)" if n == node.branch else ""
            deeper = depth if n == count - 1 else depth + 1
            stack.append((children[n], deeper, f"branch {n + 1} of {count}{note}"))
    return found


def _write(target: Buffer) -> tuple[Buffer, int]:
    """Write the list for TARGET.  Returns it and where the current node's line starts."""
    buffer = live.special_buffer(LIST, UndoTreeMode)
    buffer.locals[_OF] = target.name
    buffer.insert(
        0,
        f"The undo steps of {target.name}.  * is where the text is now.\n"
        "Return on a line takes the text to that step; g draws the list again.\n\n",
    )
    layer = buffer.layer("links")
    here = len(buffer)
    for text, node in rows(target.undo):
        start = len(buffer)
        buffer.insert(start, text + "\n")
        if node is not None:
            layer.add(start, len(buffer) - 1, node=node)
            if node is target.undo.current:
                here = start
    live.finish_special(buffer)
    return buffer, here


def _target(listing: Buffer) -> Buffer:
    name: Any = listing.locals.get(_OF)
    target = ed.buffers.get(name) if isinstance(name, str) else None
    if target is None:
        raise RigError("The buffer of this undo tree is gone")
    return target


@command(name="undo.tree")
def undo_tree() -> None:
    """List the buffer's undo steps as a tree.  A change that was undone and
    then typed over is still there, as a branch.  Return on a line takes the
    text to that step; `g` draws the list again."""
    shown = ed.buffer
    target = _target(shown) if isinstance(shown.mode, UndoTreeMode) else shown
    buffer, here = _write(target)
    view = ed.show(buffer, "help", focus=True)
    view.selections.set([(here, here)])
    view.reveal(here, "center")


@command(name="undo.tree_go")
def undo_tree_go() -> None:
    """Take the text to the undo step on this line, by undoing and redoing."""
    view = ed.view
    listing = view.buffer
    target = _target(listing)
    line_start = listing.line_start(listing.line_of(view.cursor.pos))
    node: Any = None
    for span in listing.layer("links").at(line_start):
        node = span.get("node")
    if not isinstance(node, UndoGroup):
        raise RigError("No undo step on this line")
    try:
        last, redone = target.undo.go(node)
    except ValueError:
        raise RigError("The undo tree has changed: g draws it again") from None
    if last is not None:
        # The cursors go where the step left them, in a window that shows the text.
        saved: Any = last.after if redone else last.before
        frame = ed.frame
        shows = [v for v in frame.views.values() if v.buffer is target] if frame else []
        if shows and isinstance(saved, tuple) and saved and saved[0]:
            both = cast(tuple[list[tuple[int, int]], int], saved)
            clamp = target.clamp
            shows[0].selections.set([(clamp(a), clamp(h)) for a, h in both[0]], both[1])
            shows[0].reveal()
    _, here = _write(target)
    view.selections.set([(here, here)])
    view.reveal(here, "nearest")
