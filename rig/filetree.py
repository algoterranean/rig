"""The files of a project, as the file tree of the details sidebar asks for
them (WORKSPACE 5.4): a directory at a time, each entry with its git state.

Nothing watches the disk.  What a frontend holds is said to be stale, by
`changed`, at the moments it is likely to be: after a save, after a file
command, when the window gets the keyboard back, and when the user asks.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from rig import git
from rig.hooks import ui_attached
from rig.text.buffer import Buffer, after_save
from rig.workspace import workspace_changed

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.workspace import Workspace

HIDDEN = (".git",)  # never listed
MAX_ENTRIES = 5000  # of one directory; one with more is cut short


def changed(editor: Editor, *, buffers: bool = True) -> None:
    """Listings that frontends hold may be out of date: have them ask again.
    The files that buffers visit may have changed too, and with BUFFERS they
    are looked at (rig/disk.py)."""
    editor.files_generation += 1
    editor.update_frames()
    schedule_git(editor)
    from rig import pulls

    pulls.schedule(editor)  # if the last read is a minute old
    disk = getattr(editor, "disk", None)
    if buffers and disk is not None:
        disk.look()
    # The index may have changed too: the marks in the gutter go by it.
    from rig import gitmarks

    gitmarks.look(editor)


def inside(root: Path, directory: str) -> Path:
    """The directory DIRECTORY names under ROOT.  It is given relative to the
    root with `/` between its parts, "" for the root itself; ValueError if it
    is anything that could name a place outside."""
    relative = PurePosixPath(directory or ".")
    if relative.is_absolute() or ".." in relative.parts or "\\" in directory or "\0" in directory:
        raise ValueError(f"not a directory of the project: {directory!r}")
    return root.joinpath(*relative.parts)


async def status(editor: Editor, root: Path) -> git.Status | None:
    """The git state under ROOT, asked of git once for each time the files
    changed.  A tree with many folders open asks for them all at once: they
    share the one question, answered or not yet."""
    cache: dict[Path, tuple[int, asyncio.Future[git.Status | None]]] = editor.files_status
    held = cache.get(root)
    generation = editor.files_generation
    loop = asyncio.get_running_loop()
    if held is not None and held[0] == generation and held[1].get_loop() is loop:
        asked = held[1]
        if not (asked.done() and (asked.cancelled() or asked.exception() is not None)):
            # Shielded: one asker giving up does not take the answer from the rest.
            return await asyncio.shield(asked)
    asked = loop.create_task(git.status(root))
    cache[root] = (generation, asked)
    found = await asyncio.shield(asked)
    # Kept for what is drawn without waiting: the colour of a buffer's name.
    editor.git_known[root] = found
    return found


def state_of(editor: Editor, buffer: Buffer) -> str | None:
    """What git last said of BUFFER's file: one of `git.STATES`, or None if
    it has not changed, has no file, is in no project's directory, or git has
    not been asked yet.  It does not ask: this is for what is drawn at every
    update (a tab, a row of the project sidebar)."""
    file = buffer.file
    if file is None:
        return None
    workspace = editor.workspaces.containing(file)
    root = workspace.root if workspace is not None else None
    if root is None:
        return None
    known = editor.git_known.get(root)
    if known is None:
        return None
    # Worked out once for each answer of git's, not at every update.
    held = buffer.locals.get("_git_state")
    if held is not None and held[0] is known and held[1] == file:
        return held[2]
    try:
        state = known.of(file.relative_to(root).as_posix())
    except ValueError:
        state = None
    buffer.locals["_git_state"] = (known, file, state)
    return state


async def list_directory(
    editor: Editor, workspace: Workspace, directory: str = ""
) -> list[dict[str, Any]]:
    """The entries of DIRECTORY in WORKSPACE: directories first, then files,
    each by name.  An entry is `{"name", "kind", "git", "ignored"}`: the kind
    is "directory" or "file", the git state one of `git.STATES` or None."""
    root = workspace.root
    if root is None:
        return []
    target = inside(root, directory)
    state = await status(editor, root)
    prefix = "" if directory in ("", ".") else directory.strip("/") + "/"
    entries: list[dict[str, Any]] = []
    with os.scandir(target) as found:
        for entry in found:
            if entry.name in HIDDEN:
                continue
            try:
                is_directory = entry.is_dir()
            except OSError:
                is_directory = False
            path = prefix + entry.name
            entries.append(
                {
                    "name": entry.name,
                    "kind": "directory" if is_directory else "file",
                    "git": state.of(path, is_directory) if state is not None else None,
                    "ignored": state.is_ignored(path) if state is not None else False,
                }
            )
            if len(entries) >= MAX_ENTRIES:
                break
    entries.sort(key=lambda e: (e["kind"] != "directory", e["name"].casefold(), e["name"]))
    return entries


def schedule_git(editor: Editor) -> None:
    """See that what git says of each project on show is asked for again, if
    the files have changed since it last was (WORKSPACE 5.5)."""
    generation = editor.files_generation
    frames = [frame for frame in editor.frames.values() if frame.draws_workbench]
    if not frames:
        return
    # The project each frame shows, for its git panel and file tree; and
    # every project with a file open, for the colours of its buffers' names
    # in the project sidebar.
    wanted = {frame.workspace.id: frame.workspace for frame in frames}
    for buffer in editor.buffers:
        if buffer.file is not None:
            owner = editor.workspaces.containing(buffer.file)
            if owner is not None:
                wanted.setdefault(owner.id, owner)
    for workspace in wanted.values():
        if editor.git_asked.get(workspace.id) == generation:
            continue
        editor.git_asked[workspace.id] = generation
        if workspace.root is None:
            editor.git_states[workspace.id] = None
            continue
        task = _ask_git(editor, workspace, generation)
        editor.start_task(task, name="git status", frame=frames[0])


def unfold(editor: Editor, workspace: Workspace, files: set[tuple[str, str]]) -> None:
    """Have the git panel of WORKSPACE show the hunks of FILES, each a section
    and a path, and of no other file (WORKSPACE 5.5).  Git is asked for the
    hunks; what it said of the files stands."""
    if files == workspace.git_unfolded:
        return
    workspace.git_unfolded = files
    workspace.git_unfolds += 1
    editor.git_asked.pop(workspace.id, None)
    schedule_git(editor)


def _recent_commits(editor: Editor) -> int:
    try:
        return max(0, min(200, int(editor.options.git_recent_commits)))
    except AttributeError, TypeError, ValueError:
        return 10


async def _ask_git(editor: Editor, workspace: Workspace, generation: int) -> None:
    root = workspace.root
    if root is None:
        return
    unfolds = workspace.git_unfolds

    def stale() -> bool:
        # Asked again since: that answer is the one to show, not this.
        return editor.git_asked.get(workspace.id) != generation or workspace.git_unfolds != unfolds

    found = await status(editor, root)
    if stale():
        return
    repository = found.repository if found is not None else None
    if repository is not None:
        # What the panel shows beyond the files: the log, the stashes.
        await git.details(repository, _recent_commits(editor))
        if stale():
            return
        # The hunks of the files that are unfolded in the panel.
        unfolded = set(workspace.git_unfolded)
        if unfolded or repository.hunks:
            hunks = await git.unfold(repository, unfolded)
            if stale():
                return
            repository.hunks = hunks
            workspace.git_unfolded = set(hunks)  # a file with no changes now is folded
    described = repository.describe() if repository is not None else None
    if editor.git_states.get(workspace.id, 0) != described:
        editor.git_states[workspace.id] = described
    editor.update_frames()  # the panel, and the colours of names that go by git's answer


def _shown(frame: Any) -> None:
    schedule_git(frame.editor)


def _saved(buffer: Buffer) -> None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    if editor is not None and hasattr(editor, "files_generation"):
        changed(editor)


after_save.add(_saved)
workspace_changed.add(_shown)
ui_attached.add(_shown)
