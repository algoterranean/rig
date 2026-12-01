"""Standard commands: git (WORKSPACE 5.5 and 8).

Staging, unstaging, discarding and committing, showing a commit, and the
side-by-side diff.
Each takes the path it is about, relative to the top of the repository or
in full, which is how the git panel runs them; run by name they are about
the buffer's file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from rig import filetree, git, modes, trash
from rig.commands import command
from rig.editor import current, ed
from rig.errors import RigError
from rig.options import Option
from rig.std.diff import close_last, open_diff, temporary
from rig.text.buffer import Buffer, decode


def _recent_changed(_value: Any, buffer: Any) -> None:
    if buffer is None:
        filetree.changed(current())  # the panel lists that many when git is next asked


recent_commits = Option(
    "git_recent_commits",
    int,
    10,
    "How many recent commits the git panel lists. 0 leaves the section out.",
    minimum=0,
    maximum=200,
    group="Git",
)
recent_commits.on_change.add(_recent_changed)


async def _repository(given: str | None = None) -> git.Repository:
    """The repository a command is about, as it is now.  For one about a
    file: the repository that file is in, which for the buffer's own file
    need not be the project's.  For one about everything (GIVEN is None), or
    a path from the top of the repository: the project's."""
    frame = ed.frame
    root = frame.workspace.root if frame is not None else None
    file = ed.buffer.file
    if given == "" and file is not None:
        root = file.parent
    elif given and Path(given).is_absolute():
        root = Path(given).parent
    elif root is None and file is not None:
        root = file.parent
    if root is None:
        raise RigError("There is no project, and the buffer has no file")
    editor = current()
    editor.files_generation += 1  # ask git now, not what it said a while ago
    found = await filetree.status(editor, root)
    if found is None or found.repository is None:
        raise RigError(f"{root} is not in a git repository")
    return found.repository


def _path(repository: git.Repository, given: str) -> str:
    """The path a command is about, relative to the top of the repository."""
    if given:
        path = Path(given)
        if not path.is_absolute():
            return path.as_posix()
    elif ed.buffer.file is not None:
        path = ed.buffer.file
    else:
        raise RigError("The buffer has no file")
    top = repository.top.resolve()
    full = path.parent.resolve() / path.name
    if not full.is_relative_to(top):
        raise RigError(f"{path} is not in the repository at {top}")
    return full.relative_to(top).as_posix()


async def _git(repository: git.Repository, *args: str, input: str | None = None) -> str:  # noqa: A002
    """Run git at the top of the repository; what it says when it fails is the error."""
    try:
        done = await git.git(repository.top, *args, input=input)
    except Exception as error:
        raise RigError(f"git could not be run: {error}") from None
    if done.returncode != 0:
        said = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise RigError(f"git: {said[-1] if said else 'failed'}")
    return done.stdout


def _changed() -> None:
    filetree.changed(current())


def _reload(buffer: Buffer) -> None:
    """Make BUFFER's text what its file now holds."""
    file = buffer.file
    if file is None or not file.is_file():
        return
    text = decode(file.read_bytes())[0]
    if text != buffer.text:
        read_only, buffer.read_only = buffer.read_only, False
        try:
            buffer.replace(0, len(buffer), text)
        finally:
            buffer.read_only = read_only
    buffer.saved_tick = buffer.tick


@command(name="git.stage")
async def stage(path: str = "") -> None:
    """Stage a file's changes for the next commit."""
    repository = await _repository(path)
    target = _path(repository, path)
    await _git(repository, "add", "--", target)
    _changed()
    ed.message(f"Staged {target}")


@command(name="git.unstage")
async def unstage(path: str = "") -> None:
    """Take a file's changes out of the next commit.  The file is not touched."""
    repository = await _repository(path)
    target = _path(repository, path)
    # A renamed file is staged under two names, the new one added and the
    # old one deleted: both go, or the next commit would still delete it.
    was = repository.renamed.get(target)
    await _git(repository, "reset", "-q", "--", target, *([was] if was else []))
    _changed()
    ed.message(f"Unstaged {target}")


@command(name="git.stage_all")
async def stage_all(which: str = "") -> None:
    """Stage every change in the repository, new files included.  WHICH may
    be "changes", for the files git knows only, or "untracked", for the new
    ones only."""
    repository = await _repository()
    if which == "changes":
        await _git(repository, "add", "-u")
    elif which == "untracked":
        if repository.untracked:
            await _git(repository, "add", "--", *repository.untracked)
    elif which == "":
        await _git(repository, "add", "-A")
    else:
        raise RigError(f"Not a kind of change: {which}")
    _changed()
    said = {"changes": "Staged every change", "untracked": "Staged every new file"}
    ed.message(said.get(which, "Staged everything"))


@command(name="git.unstage_all")
async def unstage_all() -> None:
    """Take everything out of the next commit.  No file is touched."""
    repository = await _repository()
    await _git(repository, "reset", "-q")
    _changed()
    ed.message("Unstaged everything")


@command(name="git.discard")
async def discard(path: str = "") -> None:
    """Throw away a file's changes that are not staged, after asking.  A file
    git has never seen is moved to the trash."""
    repository = await _repository(path)
    target = _path(repository, path)
    full = repository.top / target
    untracked = target in repository.untracked
    if not untracked and target not in [name for name, _ in repository.changes]:
        raise RigError(f"{target} has no changes to discard")
    has_trash = trash.trash_dir() is not None
    if untracked:
        question = f"Move {target} to the trash?" if has_trash else f"Delete {target} for good?"
    else:
        question = f"Discard the changes to {target}? They cannot be got back."
    answer = await ed.minibuffer.read(f"{question} (y or n) ")
    if answer.strip().lower() not in ("y", "yes"):
        ed.message("Nothing was discarded")
        return
    if untracked:
        try:
            if has_trash:
                trash.move_to_trash(full)
            else:
                trash.delete_for_good(full)
        except OSError as error:
            raise RigError(f"Could not delete {target}: {error}") from None
    else:
        await _git(repository, "checkout", "--", target)
        for buffer in ed.buffers:
            if buffer.file == full:
                _reload(buffer)  # unsaved changes to it are changes too, and go
    _changed()
    ed.message(f"Discarded the changes to {target}" if not untracked else f"Removed {target}")


@command(name="git.commit")
async def commit(message: str = "") -> None:
    """Commit what is staged.  The message is asked for unless one is given."""
    repository = await _repository()
    if not repository.staged:
        raise RigError("Nothing is staged")
    if not message:
        message = await ed.minibuffer.read(
            "Commit message (C-Return commits): ", multiline=True, history="commits"
        )
    if not message.strip():
        raise RigError("A commit needs a message")
    await _git(repository, "commit", "-q", "-F", "-", input=message.strip() + "\n")
    _changed()
    ed.message(f"Committed: {message.strip().splitlines()[0]}")


@command(name="git.refresh")
def refresh() -> None:
    """Ask git again what has changed."""
    _changed()


@command(name="view.focus_git")
def focus_git() -> None:
    """Move the keyboard to the git panel.  Escape gives it back to the text."""
    frame = ed.frame
    if frame is None or not frame.draws_workbench or frame.conn is None:
        raise RigError("This frontend has no git panel")
    from rig import workbench

    workbench.set_region(frame, "details", True)
    frame.conn.notify("ui.focus", "git")


# What `git.show_commit` will show: a hash, in full or abbreviated, or a stash.
# Nothing else is passed to git, so nothing given can be taken for an option.
_COMMIT = re.compile(r"[0-9a-fA-F]{4,64}")
_STASH = re.compile(r"stash@\{\d{1,6}\}")
MAX_SHOWN = 2_000_000  # characters of a commit: more than this is cut short


@command(name="git.show_commit")
async def show_commit(commit: str = "") -> None:
    """Show a commit: its message and what it changed, as `git show` writes
    them.  COMMIT is a hash, or a stash (`stash@{0}`); asked for if not given."""
    repository = await _repository()
    if not commit:
        commit = (
            await ed.minibuffer.read("Show commit (a hash): ", history="commits-shown")
        ).strip()
    if _STASH.fullmatch(commit):
        text = await _git(repository, "stash", "show", "--stat", "--patch", commit)
    elif _COMMIT.fullmatch(commit):
        text = await _git(repository, "show", "--stat", "--patch", "--format=fuller", commit, "--")
    else:
        raise RigError(f"Not a commit's hash, nor a stash: {commit}")
    if len(text) > MAX_SHOWN:
        text = text[:MAX_SHOWN] + "\n[The rest is not shown: the commit is too long.]\n"
    # A buffer for each commit of each repository: `stash@{0}`, and an
    # abbreviated hash, can be a different thing in another one.
    top = str(repository.top)
    names = (
        f"*commit {commit}*",
        f"*commit {commit} ({repository.top.name})*",
        f"*commit {commit} ({top})*",
    )
    held = [ed.buffers.get(candidate) for candidate in names]
    # The one this repository has already, under whichever name; failing
    # that, the first name that nothing has.
    buffer = next((b for b in held if b is not None and b.locals.get("git_top") == top), None)
    name = next((n for n, b in zip(names, held, strict=True) if b is None), names[-1])
    if buffer is None:
        buffer = ed.buffers.new(name, "")
        buffer.set_mode(modes.mode_for("commit.diff"))
        buffer.locals["git_top"] = top
    buffer.read_only = False
    try:
        if buffer.text != text:
            buffer.replace(0, len(buffer), text)
    finally:
        buffer.read_only = True
    buffer.undo.clear()
    buffer.saved_tick = buffer.tick
    ed.show(buffer, focus=True)
    frame = ed.frame
    if frame is not None:
        frame.focus.selections.set([(0, 0)])  # from its top, each time it is shown


# -- the diff (WORKSPACE 8) -----------------------------------------------------------


@command(name="git.diff")
async def diff(path: str = "", staged: bool = False) -> None:
    """Show what has changed in a file, side by side: at the left what git
    has, at the right the file.  With STAGED, the last commit at the left and
    what is staged at the right."""
    repository = await _repository(path)
    target = _path(repository, path)
    full = repository.top / target
    if target in repository.untracked:
        ed.show(ed.buffers.visit(full), focus=True)
        ed.message(f"{target} is new: there is nothing to compare it with")
        return
    name = Path(target).name
    close_last()  # one at a time, and its buffers go before others of the same names are made
    made: list[Buffer] = []
    if staged:
        before = await git.show(repository.top, f"HEAD:{target}")
        after = await git.show(repository.top, f":{target}")
        if after is None:
            raise RigError(f"{target} is not staged")
        old = temporary(f"*{name} (last commit)*", before or "", name)
        new = temporary(f"*{name} (staged)*", after, name)
        made = [old, new]
        title = f"{target}: last commit ↔ staged"
    else:
        before = await git.show(repository.top, f":{target}")
        if before is None:
            raise RigError(f"git has no version of {target} to compare with")
        if not full.is_file():
            raise RigError(f"{target} has been deleted: there is no file to show")
        old = temporary(f"*{name} (staged)*", before, name)
        made = [old]
        new = ed.buffers.visit(full)
        title = f"{target}: staged ↔ file"
    open_diff(old, new, title=title, made=made)
