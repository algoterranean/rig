"""Undo (ENGINE 5.5): the groups of changes of a buffer, as a tree.

Each group is a node, and its parent is the state of the text that the group
changed.  The root is the text as the buffer first held it.  `undo` goes to
the parent and `redo` to the child that the text was last at, so the two
behave as a linear log with a redo stack does.  An edit after an undo adds a
second child, and the groups that were undone stay as another branch.
"""

from __future__ import annotations

import contextlib
import contextvars
import itertools
import time
from collections.abc import Generator, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from rig.stability import provisional

if TYPE_CHECKING:
    from rig.text.buffer import Buffer

# The command invocation in progress, if any.  Changes made under one
# invocation form one undo group per buffer.
invocation: contextvars.ContextVar[int | None] = contextvars.ContextVar(
    "rig_invocation", default=None
)
_ids = itertools.count(1)


def new_invocation() -> int:
    return next(_ids)


@dataclass
class Edit:
    pos: int
    removed: str
    inserted: str


@dataclass(eq=False)
class UndoGroup:
    """One undo step: a node of the tree.  The root has no edits."""

    invocation: int
    edits: list[Edit] = field(default_factory=list[Edit])
    # Whatever the view layer wants restored: selections before and after.
    before: Any = None
    after: Any = None
    parent: UndoGroup | None = None
    children: list[UndoGroup] = field(default_factory=list["UndoGroup"])
    # Which child `redo` goes to: the one that the text was last at.
    branch: int = 0
    # The order in which the groups were made, and when this one was.
    seq: int = 0
    time: float = 0.0

    @property
    def size(self) -> int:
        """The characters of text that the group holds."""
        return sum(len(edit.removed) + len(edit.inserted) for edit in self.edits)


@provisional("0.1")
class UndoLog:
    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        self.root = UndoGroup(0)
        self.current = self.root  # the node that the text is at
        self._seq = itertools.count(1)
        self._replaying = False

    def record(self, pos: int, removed: str, inserted: str) -> None:
        """Called by the buffer for every change."""
        if self._replaying:
            return
        inv = invocation.get()
        group = self.current
        # A group that has been undone from has children, and is not added to.
        continues = (
            inv is not None
            and group is not self.root
            and group.invocation == inv
            and not group.children
        )
        if not continues:
            parent = group
            group = UndoGroup(
                inv if inv is not None else new_invocation(),
                parent=parent,
                seq=next(self._seq),
                time=time.time(),
            )
            parent.children.append(group)
            parent.branch = len(parent.children) - 1
            self.current = group
        group.edits.append(Edit(pos, removed, inserted))

    @contextlib.contextmanager
    @provisional("0.1")
    def group(self) -> Generator[None]:
        """Make every change in the block one undo step."""
        if invocation.get() is not None:
            yield
            return
        token = invocation.set(new_invocation())
        try:
            yield
        finally:
            invocation.reset(token)

    @property
    @provisional("0.1")
    def can_undo(self) -> bool:
        return self.current is not self.root

    @property
    @provisional("0.1")
    def can_redo(self) -> bool:
        return bool(self.current.children)

    @property
    def last(self) -> UndoGroup | None:
        """The most recent group, for attaching selections to."""
        return self.current if self.current is not self.root else None

    @provisional("0.1")
    def undo(self) -> UndoGroup | None:
        """Undo the group that the text is at.  Returns it, or None if there is nothing to undo."""
        group = self.current
        parent = group.parent
        if parent is None:
            return None
        # Refused before anything is changed: the tree is as it was.
        self.buffer.check_writable()
        self._replaying = True
        try:
            for edit in reversed(group.edits):
                self.buffer.replace(edit.pos, edit.pos + len(edit.inserted), edit.removed)
        finally:
            self._replaying = False
        parent.branch = parent.children.index(group)  # `redo` comes back this way
        self.current = parent
        return group

    @provisional("0.1")
    def redo(self) -> UndoGroup | None:
        """Make again the changes of the child that the text was last at."""
        children = self.current.children
        if not children:
            return None
        self.buffer.check_writable()
        group = children[min(max(self.current.branch, 0), len(children) - 1)]
        self._replaying = True
        try:
            for edit in group.edits:
                self.buffer.replace(edit.pos, edit.pos + len(edit.removed), edit.inserted)
        finally:
            self._replaying = False
        self.current = group
        return group

    @provisional("0.1")
    def clear(self) -> None:
        self.root = UndoGroup(0)
        self.current = self.root

    # -- the tree ---------------------------------------------------------------------

    @provisional("0.1")
    def nodes(self) -> Iterator[UndoGroup]:
        """Every node, a parent before its children and the children in the
        order they were made."""
        stack = [self.root]
        while stack:
            node = stack.pop()
            yield node
            stack.extend(reversed(node.children))

    @provisional("0.1")
    def path(self, target: UndoGroup) -> tuple[int, list[UndoGroup]]:
        """How to take the text to TARGET: how many groups to undo, and then
        the groups to redo, in order.  The undoing ends at the nearest node
        that is above both.  Raises ValueError if TARGET is not in the tree."""
        above: dict[int, int] = {}  # a node above the current one -> how many undos reach it
        node: UndoGroup | None = self.current
        steps = 0
        while node is not None:
            above[id(node)] = steps
            node, steps = node.parent, steps + 1
        down: list[UndoGroup] = []
        node = target
        while node is not None and id(node) not in above:
            down.append(node)
            node = node.parent
        if node is None:
            raise ValueError("the group is not in this buffer's undo tree")
        return above[id(node)], down[::-1]

    @provisional("0.1")
    def go(self, target: UndoGroup) -> tuple[UndoGroup | None, bool]:
        """Take the text to TARGET by undoing and redoing.  Returns the last
        group that was undone or redone and whether it was redone, or (None,
        False) if the text was there already."""
        undos, down = self.path(target)
        last: UndoGroup | None = None
        for _ in range(undos):
            last = self.undo()
        for group in down:
            parent = group.parent
            assert parent is not None
            parent.branch = parent.children.index(group)
            last = self.redo()
        return last, bool(down)

    def install(self, root: UndoGroup, current: UndoGroup) -> None:
        """Replace the tree with one that was stored (rig/undostore.py).
        The text must be the text of CURRENT."""
        self.root, self.current = root, current
        self._seq = itertools.count(max(node.seq for node in self.nodes()) + 1)
