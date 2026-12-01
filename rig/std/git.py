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

from rig import diff as diffs
from rig import filetree, git, gitmarks, modes, trash
from rig.commands import command
from rig.editor import current, ed
from rig.errors import RigError
from rig.hooks import post_command
from rig.options import Option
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


async def repository_for(given: str | None = None) -> git.Repository:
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
    return await repository_at(root)


async def repository_at(root: Path) -> git.Repository:
    """The repository that the directory ROOT is in, as it is now."""
    editor = current()
    editor.files_generation += 1  # ask git now, not what it said a while ago
    found = await filetree.status(editor, root)
    if found is None or found.repository is None:
        raise RigError(f"{root} is not in a git repository")
    return found.repository


def path_of(repository: git.Repository, given: str) -> str:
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


async def run_git(
    repository: git.Repository,
    *args: str,
    input: str | None = None,  # noqa: A002
    explain: bool = False,
) -> str:
    """Run git at the top of the repository; what it says when it fails is
    the error: its last line, or with EXPLAIN the line that says what went
    wrong and the names that git lists under it."""
    try:
        done = await git.git(repository.top, *args, input=input)
    except Exception as error:
        raise RigError(f"git could not be run: {error}") from None
    if done.returncode != 0:
        said = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise RigError(f"git: {git.complaint(said) if explain else said[-1] if said else 'failed'}")
    return done.stdout


def changed() -> None:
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
    repository = await repository_for(path)
    target = path_of(repository, path)
    await run_git(repository, "add", "--", target)
    changed()
    ed.message(f"Staged {target}")


@command(name="git.unstage")
async def unstage(path: str = "") -> None:
    """Take a file's changes out of the next commit.  The file is not touched."""
    repository = await repository_for(path)
    target = path_of(repository, path)
    # A renamed file is staged under two names, the new one added and the
    # old one deleted: both go, or the next commit would still delete it.
    was = repository.renamed.get(target)
    await run_git(repository, "reset", "-q", "--", target, *([was] if was else []))
    changed()
    ed.message(f"Unstaged {target}")


@command(name="git.stage_all")
async def stage_all(which: str = "") -> None:
    """Stage every change in the repository, new files included.  WHICH may
    be "changes", for the files git knows only, or "untracked", for the new
    ones only."""
    repository = await repository_for()
    if which == "changes":
        await run_git(repository, "add", "-u")
    elif which == "untracked":
        if repository.untracked:
            await run_git(repository, "add", "--", *repository.untracked)
    elif which == "":
        await run_git(repository, "add", "-A")
    else:
        raise RigError(f"Not a kind of change: {which}")
    changed()
    said = {"changes": "Staged every change", "untracked": "Staged every new file"}
    ed.message(said.get(which, "Staged everything"))


@command(name="git.unstage_all")
async def unstage_all() -> None:
    """Take everything out of the next commit.  No file is touched."""
    repository = await repository_for()
    await run_git(repository, "reset", "-q")
    changed()
    ed.message("Unstaged everything")


@command(name="git.discard")
async def discard(path: str = "") -> None:
    """Throw away a file's changes that are not staged, after asking.  A file
    git has never seen is moved to the trash."""
    repository = await repository_for(path)
    target = path_of(repository, path)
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
        await run_git(repository, "checkout", "--", target)
        for buffer in ed.buffers:
            if buffer.file == full:
                _reload(buffer)  # unsaved changes to it are changes too, and go
    changed()
    ed.message(f"Discarded the changes to {target}" if not untracked else f"Removed {target}")


# -- a hunk at a time (WORKSPACE 5.5) -----------------------------------------------------


def _diff_at_focus() -> diffs.Diff | None:
    """The diff of git's that the focused window is a side of."""
    frame = ed.frame
    shown: diffs.Diff | None = frame.diff if frame is not None else None
    if shown is None or frame is None or not shown.alive() or shown.source is None:
        return None
    return shown if shown.side(frame.focus) is not None else None


async def _hunk_file(path: str, staged: bool) -> tuple[git.Repository, str, diffs.Diff | None]:
    """The repository and the file that a command about a hunk is about, and
    the diff it was run in, if it was run in one with no PATH given."""
    shown = None if path else _diff_at_focus()
    if shown is not None and shown.source is not None:
        top, target, shown_staged = shown.source
        if shown_staged and not staged:
            raise RigError("This diff shows what is staged: git.unstage_hunk takes it out")
        if staged and not shown_staged:
            raise RigError("This diff shows what is not staged: git.stage_hunk stages it")
        path = str(Path(top) / target)
    repository = await repository_for(path)
    return repository, path_of(repository, path), shown


async def _hunk(
    repository: git.Repository, target: str, ranges: str, staged: bool, shown: diffs.Diff | None
) -> tuple[git.FileDiff, git.Hunk]:
    """The hunk a command is about: the one with RANGES, as the git panel
    names it, or the one at the cursor."""
    found = await git.diff(repository.top, target, staged=staged)
    if found is None:
        raise RigError(f"git would not say what has changed in {target}")
    if not found.hunks:
        raise RigError(f"{target} has no {'staged ' if staged else ''}changes in hunks")
    if ranges:
        hunk = found.named(ranges)
        if hunk is None:
            changed()  # what the panel shows is out of date
            raise RigError(f"{target} has changed: that hunk is not there now")
        return found, hunk
    frame = ed.frame
    assert frame is not None
    view = frame.focus
    full = repository.top / target
    if shown is None:
        if staged:
            raise RigError("Run this in a diff of what is staged, or from the git panel")
        if ed.buffer.file is None or ed.buffer.file.resolve() != full.resolve():
            raise RigError(f"The cursor is not in {target}")
    # The lines git counts are the file's, which an unsaved buffer's are not.
    if not staged and _unsaved(full):
        raise RigError(f"Save {target} first: git compares the file, not the buffer")
    line = view.buffer.line_offset(view.cursor.pos)[0]
    hunk = found.at(line, old=shown is not None and shown.side(view) == 0)
    if hunk is None:
        raise RigError("There is no change at the cursor")
    return found, hunk


def _unsaved(full: Path) -> bool:
    return any(buffer.file == full and buffer.modified for buffer in ed.buffers)


def _set_text(buffer: Buffer, text: str) -> None:
    """Make a read-only BUFFER hold TEXT."""
    read_only, buffer.read_only = buffer.read_only, False
    try:
        if buffer.text != text:
            buffer.replace(0, len(buffer), text)
    finally:
        buffer.read_only = read_only
    buffer.undo.clear()
    buffer.saved_tick = buffer.tick


async def _refresh_diffs(repository: git.Repository, target: str) -> None:
    """Bring the diffs on show of TARGET up to date with the index, which a
    hunk was just put into or taken out of."""
    top = str(repository.top)
    for frame in list(ed.frames.values()):
        shown: diffs.Diff | None = frame.diff
        if shown is None or shown.source is None or shown.source[:2] != (top, target):
            continue
        index = await git.show(repository.top, f":{target}")
        if shown.ended:
            continue
        if index is None:
            shown.end(close=True)  # the file is in the index no more
            continue
        _set_text(shown.new_buffer if shown.source[2] else shown.old_buffer, index)
        shown.compute()


def _lines(hunk: git.Hunk) -> str:
    return f"lines {hunk.new_start} to {hunk.new_start + max(hunk.new_count, 1) - 1}"


@command(name="git.stage_hunk")
async def stage_hunk(path: str = "", hunk: str = "") -> None:
    """Stage one hunk of a file's changes: the one at the cursor, in the
    file's buffer or in its diff.  HUNK names another by its ranges, such as
    `@@ -1,3 +1,4 @@`, which is how the git panel runs this."""
    repository, target, shown = await _hunk_file(path, False)
    found, picked = await _hunk(repository, target, hunk, False, shown)
    patch = git.hunk_patch(found, picked)
    await run_git(repository, "apply", "--cached", "--whitespace=nowarn", "-", input=patch)
    changed()
    await _refresh_diffs(repository, target)
    ed.message(f"Staged {_lines(picked)} of {target}")


@command(name="git.unstage_hunk")
async def unstage_hunk(path: str = "", hunk: str = "") -> None:
    """Take one hunk of a file's staged changes out of the next commit: the
    one at the cursor in a diff of what is staged, or the one HUNK names by
    its ranges.  The file is not touched."""
    repository, target, shown = await _hunk_file(path, True)
    found, picked = await _hunk(repository, target, hunk, True, shown)
    patch = git.hunk_patch(found, picked)
    await run_git(
        repository, "apply", "--cached", "--reverse", "--whitespace=nowarn", "-", input=patch
    )
    changed()
    await _refresh_diffs(repository, target)
    ed.message(f"Unstaged {_lines(picked)} of {target}")


@command(name="git.discard_hunk")
async def discard_hunk(path: str = "", hunk: str = "") -> None:
    """Throw away one hunk of a file's changes that are not staged, after
    asking: the one at the cursor, or the one HUNK names by its ranges."""
    repository, target, shown = await _hunk_file(path, False)
    full = repository.top / target
    if _unsaved(full):
        raise RigError(f"Save {target} first: git changes the file, not the buffer")
    found, picked = await _hunk(repository, target, hunk, False, shown)
    question = f"Discard {_lines(picked)} of the changes to {target}? They cannot be got back."
    answer = await ed.minibuffer.read(f"{question} (y or n) ")
    if answer.strip().lower() not in ("y", "yes"):
        ed.message("Nothing was discarded")
        return
    if _unsaved(full):  # typed in while the question stood
        raise RigError(f"Save {target} first: git changes the file, not the buffer")
    patch = git.hunk_patch(found, picked)
    await run_git(repository, "apply", "--reverse", "--whitespace=nowarn", "-", input=patch)
    for buffer in ed.buffers:
        if buffer.file == full:
            _reload(buffer)
    changed()
    ed.message(f"Discarded {_lines(picked)} of the changes to {target}")


@command(name="git.commit")
async def commit(message: str = "") -> None:
    """Commit what is staged.  The message is asked for unless one is given."""
    repository = await repository_for()
    if not repository.staged:
        raise RigError("Nothing is staged")
    if not message:
        message = await ed.minibuffer.read(
            "Commit message (C-Return commits): ", multiline=True, history="commits"
        )
    if not message.strip():
        raise RigError("A commit needs a message")
    await run_git(repository, "commit", "-q", "-F", "-", input=message.strip() + "\n")
    changed()
    ed.message(f"Committed: {message.strip().splitlines()[0]}")


@command(name="git.refresh")
def refresh() -> None:
    """Ask git again what has changed."""
    changed()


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
COMMIT = re.compile(r"[0-9a-fA-F]{4,64}")
STASH = re.compile(r"stash@\{\d{1,6}\}")
MAX_SHOWN = 2_000_000  # characters of a commit: more than this is cut short


@command(name="git.show_commit")
async def show_commit(commit: str = "") -> None:
    """Show a commit: its message and what it changed, as `git show` writes
    them.  COMMIT is a hash, or a stash (`stash@{0}`); asked for if not given."""
    repository = await repository_for()
    if not commit:
        commit = (
            await ed.minibuffer.read("Show commit (a hash): ", history="commits-shown")
        ).strip()
    await show_commit_in(repository, commit)


async def show_commit_in(repository: git.Repository, commit: str) -> None:
    """Show COMMIT of REPOSITORY, which need not be the project's: a log or a
    blame of a file elsewhere shows its commits from where they are."""
    if STASH.fullmatch(commit):
        text = await run_git(repository, "stash", "show", "--stat", "--patch", commit)
    elif COMMIT.fullmatch(commit):
        text = await run_git(
            repository, "show", "--stat", "--patch", "--format=fuller", commit, "--"
        )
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


def _temporary(name: str, text: str, like: str) -> Buffer:
    """A read-only buffer holding TEXT, a version of the file called LIKE."""
    buffer = ed.buffers.new(name, text)
    buffer.set_mode(modes.mode_for(like, text.split("\n", 1)[0]))
    buffer.undo.clear()
    buffer.saved_tick = buffer.tick
    buffer.read_only = True
    buffer.locals["unlisted"] = True  # not a tab of anything, nor a row in the sidebar
    return buffer


@command(name="git.diff")
async def diff(path: str = "", staged: bool = False) -> None:
    """Show what has changed in a file, side by side: at the left what git
    has, at the right the file.  With STAGED, the last commit at the left and
    what is staged at the right."""
    repository = await repository_for(path)
    target = path_of(repository, path)
    full = repository.top / target
    frame = ed.frame
    assert frame is not None
    if target in repository.untracked:
        ed.show(ed.buffers.visit(full), focus=True)
        ed.message(f"{target} is new: there is nothing to compare it with")
        return
    name = Path(target).name
    if frame.diff is not None:
        frame.diff.end(close=True)  # one at a time: the last one's buffers and window go
    made: list[Buffer] = []
    if staged:
        before = await git.show(repository.top, f"HEAD:{target}")
        after = await git.show(repository.top, f":{target}")
        if after is None:
            raise RigError(f"{target} is not staged")
        old = _temporary(f"*{name} (last commit)*", before or "", name)
        new = _temporary(f"*{name} (staged)*", after, name)
        made = [old, new]
        title = f"{target}: last commit ↔ staged"
    else:
        before = await git.show(repository.top, f":{target}")
        if before is None:
            raise RigError(f"git has no version of {target} to compare with")
        if not full.is_file():
            raise RigError(f"{target} has been deleted: there is no file to show")
        old = _temporary(f"*{name} (staged)*", before, name)
        made = [old]
        new = ed.buffers.visit(full)
        title = f"{target}: staged ↔ file"
    # The file's side goes in the window as any buffer would, so that window
    # keeps its tabs; the old side gets a window of its own at its left.
    ed.show(new, focus=True)
    right = frame.window
    left = frame.split(right, "h", focus=False)
    parent: Any = frame._parent_of(left)  # pyright: ignore[reportPrivateUsage]
    if parent is not None:
        a, b = parent.children.index(right), parent.children.index(left)
        parent.children[a], parent.children[b] = left, right
    left.show(old)
    source = (str(repository.top), target, staged)
    shown = diffs.Diff(frame, left, right, title=title, temporary=made, source=source)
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


def _step(direction: int) -> None:
    frame = ed.frame
    shown: diffs.Diff | None = frame.diff if frame is not None else None
    if shown is None or not shown.alive():
        _step_marks(direction)
        return
    assert frame is not None
    view: Any = frame.focus if shown.side(frame.focus) is not None else shown.new
    side = shown.side(view)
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


def _step_marks(direction: int) -> None:
    """With no diff on show: go to the next block that the gutter marks as
    differing from what is staged (WORKSPACE 5.5.1)."""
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


@command(name="git.next_change")
def next_change() -> None:
    """Go to the next place the two sides of a diff differ.  With no diff on
    show, go to the next block of the buffer that the gutter marks."""
    _step(1)


@command(name="git.previous_change")
def previous_change() -> None:
    """Go to the previous place the two sides of a diff differ.  With no
    diff on show, go to the previous block of the buffer that the gutter marks."""
    _step(-1)


@command(name="git.close_diff")
def close_diff() -> None:
    """End the diff on show: its marks go, and the window with the old version."""
    frame = ed.frame
    if frame is None or frame.diff is None:
        raise RigError("No diff is on show")
    frame.diff.end(close=True)


@post_command.add
def _after_command(_command: Any) -> None:
    # Closing either window, or showing something else in one, ends the diff.
    for frame in list(ed.frames.values()):
        if frame.diff is not None:
            diffs.check(frame)
