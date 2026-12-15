"""Projects (WORKSPACE.md): several directories open in one editor, each with
its own buffers, windows and layout.

"Project" is the word in the interface.  Here the class is `Workspace`,
because `rig.project` already means a directory's settings file.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig import paths
from rig.errors import RigError
from rig.hooks import Hook
from rig.stability import provisional
from rig.text.buffer import Buffer, after_save, buffer_created, buffer_killed

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.window import Frame, View, Window

_ids = itertools.count(1)
_OWNER = "_workspace"  # in a buffer's locals: the project it was opened in

# The shares of the details sidebar's height that the file tree, the git panel
# and the pane of pull requests have at first: a third each (WORKSPACE 5.5.2).
# The shares of the details sidebar's height at first: the file tree, the
# git panel, the pane of pull requests and the Linear panel (WORKSPACE 5.5.2).
DETAILS_SPLIT = (1.0, 1.0, 1.0, 1.0)


def details_split(value: Any) -> list[float]:
    """VALUE as the shares of the details sidebar's height, one for each of
    its panes, files first; the shares of DETAILS_SPLIT if it is not that
    many numbers above nothing."""
    try:
        shares = [float(share) for share in value]
    except TypeError, ValueError:
        return list(DETAILS_SPLIT)
    if len(shares) != len(DETAILS_SPLIT) or not all(0.0 < share < 1e6 for share in shares):
        return list(DETAILS_SPLIT)
    total = sum(shares)
    return [round(share * len(shares) / total, 4) for share in shares]


workspace_changed = Hook(
    "workspace_changed", "Run when a frame shows another project, with (frame)."
)
workspaces_changed = Hook("workspaces_changed", "Run when a project is added, removed or renamed.")


@dataclass
class Arrangement:
    """One frame's layout for one project, while that project is not showing."""

    root: Any  # the window tree
    window: Window
    focus: View
    panels: dict[str, Any]
    views: dict[int, View] = field(default_factory=dict[int, "View"])


@provisional("0.1")
class Workspace:
    """A project: a directory, and what is open in it."""

    def __init__(self, name: str, root: Path | None, *, meta: bool = False) -> None:
        self.id = next(_ids)
        self.name = name
        self.root = root
        # The one project that is always there, first in the list: what
        # belongs to no other is in it (WORKSPACE 4.5).  It is a project like
        # any other but for that, and for not being one that can be removed.
        self.meta = meta
        # Frame id -> how that frame had it laid out when it last showed it.
        self.arrangements: dict[int, Arrangement] = {}
        # The directories open in the file tree, from the root, as a frontend
        # last said (WORKSPACE 5.4).  Kept here so that a session can keep them.
        self.folders: set[str] = set()
        # The sections folded in its git panel, as a frontend last reported them.
        self.git_folded: set[str] = set()
        # The files unfolded to their hunks there: a section and a path each.
        self.git_unfolded: set[tuple[str, str]] = set()
        self.git_unfolds = 0  # how many times that was said
        # Whether its pane of pull requests is folded to its heading, and the
        # shares of the details sidebar's height that the file tree, the git
        # panel and that pane have (WORKSPACE 5.5.2).
        self.pulls_folded = False
        self.details_split: list[float] = list(DETAILS_SPLIT)
        # Its buffers in the order they are listed under it in the project
        # sidebar.  (A window's tabs have an order of their own, WORKSPACE 7.)
        # A buffer not in this yet comes after those that are, in the order
        # it was opened.
        self.order: list[Buffer] = []
        # Its pinned buffers (WORKSPACE 7): first in that order, in the order
        # they were pinned, and left alone by the commands that close many tabs.
        self.pinned: list[Buffer] = []
        # The command line of its last build (ENGINE 11.4).
        self.build_line = ""

    @property
    def removable(self) -> bool:
        return not self.meta

    def __repr__(self) -> str:
        return f"<Workspace {self.name!r} {self.root}>"


def _editors_own(buffer: Buffer) -> bool:
    """Whether BUFFER is one the editor writes itself, which belongs to no
    project.  One that `assign` gave a project, such as the conversation of
    a session with an agent, is that project's."""
    return buffer.file is None and buffer.name.startswith("*") and _OWNER not in buffer.locals


@provisional("0.1")
class Workspaces:
    """`ed.workspaces`: every project, in the order of the project sidebar."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        # The default project: always there, always first, and called by its
        # directory, `~/.rig`.  (`none` is what it was called when it was
        # the absence of a project, and is still its name here; `meta` is too.)
        root = paths.meta_dir()
        self.none = Workspace(paths.abbreviate(root), root, meta=True)
        # The projects that the user added, by name (WORKSPACE 5.3).
        self._items: list[Workspace] = []

    @property
    def meta(self) -> Workspace:
        """The `meta` project."""
        return self.none

    def __iter__(self):  # noqa: ANN204
        """`meta`, then the projects the user added, in the order of their
        names, whatever their case (WORKSPACE 5.3)."""
        return iter([self.none, *self._items])

    def __len__(self) -> int:
        return len(self._items) + 1

    # -- finding ---------------------------------------------------------------

    @provisional("0.1")
    def get(self, key: int | str) -> Workspace | None:
        """The project with this id or this name."""
        for workspace in self:
            if key in (workspace.id, workspace.name):
                return workspace
        return None

    @provisional("0.1")
    def containing(self, path: Path) -> Workspace | None:
        """The project whose root is the nearest directory above PATH, if any is."""
        best: Workspace | None = None
        # The default project's directory is a root like the rest: a file in
        # it is its own even when a directory above it is a project too.
        for workspace in self:
            root = workspace.root
            if root is None or not (path == root or root in path.parents):
                continue
            if best is None or best.root is None or len(root.parts) > len(best.root.parts):
                best = workspace
        return best

    @provisional("0.1")
    def of(self, buffer: Buffer) -> Workspace | None:
        """The project BUFFER belongs to; None for one of the editor's own
        buffers, which belongs to no project and can be shown in any.

        A file under a project's root belongs to that project.  Anything else
        belongs to the project it was opened in."""
        if _editors_own(buffer):
            return None
        if buffer.file is not None:
            found = self.containing(buffer.file)
            if found is not None:
                return found
        owner: Any = buffer.locals.get(_OWNER)
        return owner if isinstance(owner, Workspace) and owner in list(self) else self.none

    @provisional("0.1")
    def buffers(self, workspace: Workspace) -> list[Buffer]:
        """The buffers that belong to WORKSPACE, oldest first."""
        return [b for b in self.editor.buffers if self.of(b) is workspace]

    @provisional("0.1")
    def showable(self, workspace: Workspace) -> list[Buffer]:
        """WORKSPACE's buffers that a window may show when it has to show
        something else, oldest first.  Not one whose name is in stars, such
        as the conversation of a session with an agent, which is shown when
        it is asked for: to show it would be to say that it was seen."""
        return [
            b for b in self.buffers(workspace) if b.file is not None or not b.name.startswith("*")
        ]

    @provisional("0.1")
    def listed(self, workspace: Workspace) -> list[Buffer]:
        """WORKSPACE's buffers as they are listed, in order: the rows under
        it in the project sidebar.  Each is a tab of one or more of its
        windows, in the order of each.  The editor's own buffers (scratch,
        messages, help), which are no project's, are listed under the
        default project."""
        found: list[Buffer] = []
        for buffer in self.editor.buffers:
            if buffer.locals.get("unlisted"):
                continue  # one made for a moment's use, such as a side of a diff
            owner = self.of(buffer)
            if owner is workspace or (owner is None and workspace.meta):
                found.append(buffer)
        if workspace.order:
            workspace.order = [b for b in workspace.order if b in found]
            placed = {id(b): place for place, b in enumerate(workspace.order)}
            found.sort(
                key=lambda b: placed.get(id(b), len(placed))
            )  # stable: the rest stay as opened
        if workspace.pinned:
            workspace.pinned = [b for b in workspace.pinned if b in found]
            pinned = {id(b) for b in workspace.pinned}
            found.sort(key=lambda b: id(b) not in pinned)  # stable: pinned first
        return found

    @provisional("0.1")
    def move_listed(self, workspace: Workspace, buffer: Buffer, to: int) -> None:
        """Move BUFFER to the place TO among WORKSPACE's listed buffers."""
        order = self.listed(workspace)
        if buffer not in order or not 0 <= to < len(order):
            raise IndexError(f"no such place among {workspace.name}'s buffers: {to}")
        # A pinned buffer stays among the pinned, and any other after them.
        pins = len(workspace.pinned)
        to = min(to, pins - 1) if buffer in workspace.pinned else max(to, pins)
        order.remove(buffer)
        order.insert(to, buffer)
        workspace.order = order
        self.editor.update_frames()

    @provisional("0.1")
    def pin(self, workspace: Workspace, buffer: Buffer, pinned: bool = True) -> None:
        """Pin BUFFER among WORKSPACE's listed buffers, or unpin it when
        PINNED is false.  A buffer that is pinned goes after those pinned
        before it; one that is unpinned goes first among the rest."""
        order = self.listed(workspace)
        if buffer not in order:
            raise ValueError(f"{buffer.name} is not one of {workspace.name}'s buffers")
        if (buffer in workspace.pinned) == pinned:
            return
        order.remove(buffer)
        if pinned:
            workspace.pinned.append(buffer)
        else:
            workspace.pinned.remove(buffer)
        order.insert(len(workspace.pinned) - 1 if pinned else len(workspace.pinned), buffer)
        workspace.order = order
        if not pinned:
            # It goes first among the rest in each window that has it.
            for frame in self.editor.frames.values():
                for window in frame.windows():
                    tabs = window._tabs  # pyright: ignore[reportPrivateUsage]
                    if buffer in tabs:
                        tabs.remove(buffer)
                        tabs.insert(0, buffer)
        self.editor.update_frames()

    def pinned(self, buffer: Buffer) -> bool:
        """Whether BUFFER is pinned in the project it is listed under."""
        owner = self.of(buffer) or self.meta
        return buffer in owner.pinned

    @provisional("0.1")
    def unsaved(self, workspace: Workspace) -> list[Buffer]:
        """WORKSPACE's buffers that have changes not saved, with a file or without."""
        return [b for b in self.buffers(workspace) if b.modified]

    # -- changing --------------------------------------------------------------

    def _name(self, wanted: str, but: Workspace | None = None) -> str:
        taken = {w.name for w in self if w is not but}
        if wanted not in taken:
            return wanted
        n = 2
        while f"{wanted} ({n})" in taken:
            n += 1
        return f"{wanted} ({n})"

    @provisional("0.1")
    def add(self, path: Path | str, name: str | None = None) -> Workspace:
        """Make the directory PATH a project.  One that is a project already
        is returned as it is."""
        root = Path(path).expanduser().resolve()
        if not root.is_dir():
            raise RigError(f"{root} is not a directory")
        for existing in self:  # the default project's directory is a project already
            if existing.root is not None and existing.root.resolve() == root:
                return existing
        workspace = Workspace(self._name(name or root.name or str(root)), root)
        self._items.append(workspace)
        self._sort()
        self._evict(workspace)
        workspaces_changed.run()
        self.editor.update_frames()
        return workspace

    @provisional("0.1")
    def rename(self, workspace: Workspace, name: str) -> None:
        name = name.strip()
        if not name:
            raise RigError("A project needs a name")
        if not workspace.removable:
            raise RigError(f"{workspace.name} cannot be renamed")
        workspace.name = self._name(name, workspace)
        self._sort()
        workspaces_changed.run()
        self.editor.update_frames()

    def _sort(self) -> None:
        """Keep the projects that the user added in the order of their names:
        `endures`, `pnp`, `Rig`.  Two names that differ only in case keep
        the order of their case."""
        self._items.sort(key=lambda workspace: (workspace.name.casefold(), workspace.name))

    @provisional("0.1")
    def remove(self, workspace: Workspace) -> None:
        """Take WORKSPACE out of the list.  Its buffers are killed; its files
        are not touched.  Refused while any of its buffers is unsaved (W13)."""
        if not workspace.removable or workspace not in self._items:
            raise RigError(f"{workspace.name} cannot be removed")
        unsaved = self.unsaved(workspace)
        if unsaved:
            names = ", ".join(b.name for b in unsaved)
            raise RigError(
                f"{workspace.name} has unsaved buffers ({names}); save or kill them first"
            )
        editor = self.editor
        mine = self.buffers(workspace)
        for frame in list(editor.frames.values()):
            if frame.workspace is workspace:
                frame.switch(self.none)
        self._items.remove(workspace)
        for frame in list(editor.frames.values()):
            self._discard(frame, workspace)
        for buffer in mine:
            # Nothing should be showing one by now, but a window that is must
            # not be left on a buffer that has gone.
            for frame in list(editor.frames.values()):
                for view in list(frame.views.values()):
                    panel: Any = getattr(view, "panel", None)
                    if panel is None:
                        view.forget(buffer, self._instead(frame.workspace, buffer))
                    elif view.buffer is buffer:
                        panel.close(view)
            editor.buffers.kill(buffer)
        workspaces_changed.run()
        editor.update_frames()

    def _evict(self, workspace: Workspace) -> None:
        """WORKSPACE has just been added, and files that were open already are
        under its root.  They are its buffers now: a window of another project
        that shows one shows something else."""
        mine = set(self.buffers(workspace))
        if not mine:
            return
        scratch = self.editor.buffers.get("*scratch*")

        def clear(views: Any, owner: Workspace) -> None:
            for view in list(views):
                # A window may have one of them as a tab without showing it.
                held = [b for b in getattr(view, "tabs", ()) if b in mine]
                if view.buffer not in mine and not held:
                    continue
                others = [b for b in self.showable(owner) if b not in mine]
                replacement = others[-1] if others else scratch
                if replacement is None:
                    continue
                panel: Any = getattr(view, "panel", None)
                if panel is not None and view in panel.tabs and view.id in view.frame.views:
                    panel.close(view)
                elif panel is not None:
                    view.show(replacement)
                else:
                    for buffer in held or [view.buffer]:
                        view.forget(buffer, replacement)

        for frame in list(self.editor.frames.values()):
            clear(frame.views.values(), frame.workspace)
        for other in self:
            for arrangement in other.arrangements.values():
                clear(arrangement.views.values(), other)

    def _discard(self, frame: Frame, workspace: Workspace) -> None:
        """Forget how FRAME had WORKSPACE laid out, and close the views it kept for it."""
        arrangement = workspace.arrangements.pop(frame.id, None)
        if arrangement is None:
            return
        for view in arrangement.views.values():
            # `close` takes a view out of the frame's table, where these are not.
            view.buffer.remove_listener(view._on_change)  # pyright: ignore[reportPrivateUsage]
            view.selections.detach()

    def forget_frame(self, frame: Frame) -> None:
        """FRAME has gone: so have the layouts it kept for projects it was not showing."""
        for workspace in self:
            self._discard(frame, workspace)

    # -- what the rest of the editor tells this --------------------------------

    def adopt(self, buffer: Buffer, workspace: Workspace | None = None) -> None:
        """Note the project BUFFER was opened in, if it has not one already."""
        if _OWNER in buffer.locals or _editors_own(buffer):
            return
        if workspace is None:
            frame = self.editor.frame
            workspace = frame.workspace if frame is not None else self.none
        buffer.locals[_OWNER] = workspace

    def assign(self, buffer: Buffer, workspace: Workspace) -> None:
        """Say that BUFFER was opened in WORKSPACE, whatever was noted before.
        (A file under a project's root is that project's all the same.)  A
        buffer of the editor's own, whose name is in stars, becomes the
        project's too: it is listed under it, and is one of its tabs."""
        buffer.locals[_OWNER] = workspace

    def _fallback(self, but: Buffer) -> Buffer:
        """A buffer any window can show: the scratch buffer, or another like
        it if that is the one going."""
        buffers = self.editor.buffers
        for candidate in buffers:
            if candidate is not but and candidate.name.startswith("*scratch*"):
                return candidate
        return buffers.new("*scratch*")

    def _instead(self, workspace: Workspace, buffer: Buffer) -> Buffer:
        """What a window of WORKSPACE shows when it can no longer show BUFFER."""
        others = [b for b in self.showable(workspace) if b is not buffer]
        return others[-1] if others else self._fallback(buffer)

    def _stored_away(self, arrangement: Arrangement, workspace: Workspace, buffer: Buffer) -> None:
        """Take BUFFER out of a layout that is not on screen: a window that
        shows it shows something else, and a panel tab that shows it is closed,
        as each would be were the layout on show."""
        for view in list(arrangement.views.values()):
            panel: Any = getattr(view, "panel", None)
            if panel is None:
                # A window loses the tab, whether or not it was the one showing.
                view.forget(buffer, self._instead(workspace, buffer))
                continue
            if view.buffer is not buffer:
                continue
            if view in panel.tabs:
                index = panel.tabs.index(view)
                panel.tabs.pop(index)
                if panel.active is view:
                    panel.active = (
                        panel.tabs[min(index, len(panel.tabs) - 1)] if panel.tabs else None
                    )
                if not panel.tabs:
                    panel.visible = False
            if arrangement.focus is view:
                arrangement.focus = panel.active if panel.active is not None else arrangement.window
            del arrangement.views[view.id]
            # `close` takes a view out of the frame's table, where this one is not.
            view.buffer.remove_listener(view._on_change)  # pyright: ignore[reportPrivateUsage]
            view.selections.detach()

    def replace_killed(self, buffer: Buffer) -> None:
        """BUFFER is being killed: see to the layouts that are not on screen,
        and to the tabs of the windows that are."""
        for frame in list(self.editor.frames.values()):
            for view in list(frame.views.values()):
                if getattr(view, "panel", None) is None and buffer in getattr(view, "tabs", ()):
                    view.forget(buffer, self._instead(frame.workspace, buffer))
        for workspace in self:
            for arrangement in workspace.arrangements.values():
                self._stored_away(arrangement, workspace, buffer)

    def rehome(self, buffer: Buffer) -> None:
        """BUFFER was saved, perhaps under a name that puts it in another
        project.  If so, the windows of the project it has left stop showing
        it, and a frame that was working in it follows it to its new one."""
        owner = self.of(buffer)
        if owner is None:
            return
        # For each frame that was working in the buffer: the view it was
        # working in, and where its selections were.
        following: list[tuple[Frame, View, list[tuple[int, int]], int]] = []
        for frame in list(self.editor.frames.values()):
            if frame.workspace is owner:
                continue
            for view in list(frame.views.values()):
                panel: Any = getattr(view, "panel", None)
                if view.buffer is not buffer:
                    if panel is None:
                        view.forget(buffer, buffer)  # a tab that was not showing
                    continue
                if view is frame.focus:
                    selections = view.selections
                    following.append((frame, view, selections.ranges(), selections.primary_index))
                if panel is not None:
                    panel.close(view)
                else:
                    view.forget(buffer, self._instead(frame.workspace, buffer))
        for workspace in self:
            if workspace is owner:
                continue
            for arrangement in workspace.arrangements.values():
                self._stored_away(arrangement, workspace, buffer)
        from rig import panels
        from rig.editor import pins_var

        for frame, left, ranges, primary in following:
            frame.switch(owner)
            view = panels.place(frame, buffer, "document", focus=True)
            # The cursor and what was selected go with the text.
            view.selections.set(ranges, primary)
            # A command doing this is still working on the buffer it saved,
            # which is now in this view: what it has pinned moves with it.
            pins: Any = pins_var.get()
            if pins is not None and pins[0] is left:
                pins_var.set((view, frame.window, buffer))


def _workspaces() -> Workspaces | None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    return getattr(editor, "workspaces", None) if editor is not None else None


def _created(buffer: Buffer) -> None:
    workspaces = _workspaces()
    if workspaces is not None:
        workspaces.adopt(buffer)


def _killed(buffer: Buffer) -> None:
    workspaces = _workspaces()
    if workspaces is not None:
        workspaces.replace_killed(buffer)


def _saved(buffer: Buffer) -> None:
    workspaces = _workspaces()
    if workspaces is not None:
        workspaces.rehome(buffer)


buffer_created.add(_created)
buffer_killed.add(_killed)
after_save.add(_saved)
