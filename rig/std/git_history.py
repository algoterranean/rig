"""Standard commands: git's log and blame (WORKSPACE 5.5.1).

Each puts what git says in a read-only buffer, a line for each commit or a
line for each line of the file.  `RET` on a line shows the commit that the
line is about.
"""

from __future__ import annotations

from pathlib import Path

from rig import git, modes
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import run as live
from rig.options import Option
from rig.std import git as base
from rig.text.buffer import Buffer

LAYER = "git-history"  # the spans that say which commit a line is about

log_commits = Option(
    "git_log_commits",
    int,
    500,
    "How many commits git.log and git.log_file list.",
    minimum=1,
    maximum=100_000,
    group="Git",
)


class LogMode(live.SpecialMode):
    """The mode of a buffer that lists commits, a line for each."""

    name = "git-log"
    interactive = False
    keymap = Keymap("git-log")


assert LogMode.keymap is not None
LogMode.keymap.bind("<return>", "git.show_commit_at_point")
LogMode.keymap.bind("<double-mouse-1>", "git.show_commit_at_point")

# The keys of a blame, which is in the mode of its file: they are the
# buffer's own keymap.
blame_keys = Keymap("git-blame")
blame_keys.bind("<return>", "git.show_commit_at_point")
blame_keys.bind("<double-mouse-1>", "git.show_commit_at_point")
blame_keys.bind("q", "quit_window")


@command(name="git.show_commit_at_point")
async def show_commit_at_point() -> None:
    """In a log or a blame, show the commit that the cursor's line is about."""
    view = ed.view
    buffer = view.buffer
    line = buffer.line_offset(view.cursor.pos)[0]
    spans = buffer.layer(LAYER).overlapping(buffer.line_start(line), buffer.line_end(line))
    commit = next((span.get("commit") for span in spans if span.get("commit") is not None), None)
    if commit is None:
        raise RigError("This line is about no commit")
    if not commit:
        raise RigError("This line has not been committed yet")
    # The log or the blame is of one repository, which need not be the
    # project's: its commits are there.
    top = buffer.locals.get("git_top")
    if isinstance(top, str) and Path(top).is_dir():
        repository = await base.repository_at(Path(top))
    else:
        repository = await base.repository_for()
    await base.show_commit_in(repository, str(commit))


def _name(kind: str, top: Path, target: str | None) -> str:
    """The name of the buffer that holds the log or the blame (KIND) of the
    file TARGET of the repository at TOP, or of the repository when TARGET
    is None.  A file is named by its path from the top, so two files with
    one name get a buffer each.  The same path in another repository gets a
    buffer of its own too: the one already made for this file is used again,
    and failing that the shortest name that nothing has."""
    what = f"{kind} {target}" if target is not None else kind
    names = [f"*{what}*", f"*{what} ({top.name})*", f"*{what} ({top})*"]
    of = (str(top), target)
    held = [ed.buffers.get(name) for name in names]
    for name, buffer in zip(names, held, strict=True):
        if buffer is not None and buffer.locals.get("git_of") == of:
            return name
    return next((n for n, b in zip(names, held, strict=True) if b is None), names[-1])


def _write(buffer: Buffer, text: str, top: Path, target: str | None) -> None:
    buffer.insert(0, text)
    buffer.locals["git_top"] = str(top)  # the repository that a commit shown from here is in
    buffer.locals["git_of"] = (str(top), target)  # what the buffer is of: see `_name`


def _show(buffer: Buffer) -> None:
    live.finish_special(buffer)
    view = ed.show(buffer, focus=True)
    view.selections.set([(0, 0)])


# -- log ---------------------------------------------------------------------------------

_LOG_FORMAT = "--format=%h%x1f%ad%x1f%an%x1f%D%x1f%s%x1e"
AUTHOR_WIDTH = 16


async def _log(repository: git.Repository, target: str | None, *what: str) -> int:
    """List commits as `git log WHAT` finds them, in the buffer of the log of
    TARGET (of the branch, if None), and show it.  Returns how many there are."""
    limit = max(1, int(ed.options.git_log_commits))
    listed = await base.run_git(
        repository, "log", "-n", str(limit), "--date=short", _LOG_FORMAT, *what, explain=True
    )
    commits = git.parse_history(listed)
    buffer = live.special_buffer(_name("git log", repository.top, target), LogMode)
    lines: list[str] = []
    pieces: list[tuple[int, int, str, str]] = []  # line, column, text, face
    for number, commit in enumerate(commits, 1):
        author = commit.author[:AUTHOR_WIDTH].ljust(AUTHOR_WIDTH)
        refs = f"({commit.refs}) " if commit.refs else ""
        column = 0
        for text, face in (
            (commit.hash, "git-hash"),
            (commit.date, "dim"),
            (author, ""),
            (refs, "git-branch-local"),
        ):
            if text and face:
                pieces.append((number, column, text.rstrip(), face))
            column += len(text) + (1 if text is not refs else 0)
        lines.append(f"{commit.hash} {commit.date} {author} {refs}{commit.subject}")
    _write(buffer, "\n".join(lines) + ("\n" if lines else ""), repository.top, target)
    faces = buffer.layer("faces")
    history = buffer.layer(LAYER)
    for number, commit in enumerate(commits, 1):
        history.add(buffer.line_start(number), buffer.line_end(number), commit=commit.hash)
    for number, column, text, face in pieces:
        start = buffer.line_start(number) + column
        faces.add(start, start + len(text), face=face)
    _show(buffer)
    return len(commits)


def _counted(count: int) -> str:
    limit = max(1, int(ed.options.git_log_commits))
    if count >= limit:
        return f"the last {count} commits (git_log_commits)"
    return f"{count} commit{'s' if count != 1 else ''}"


@command(name="git.log")
async def log() -> None:
    """Show the history of the branch that is checked out: a line for each
    commit, the newest first.  `RET` on a line shows that commit."""
    repository = await base.repository_for()
    if repository.head is None:
        raise RigError("There are no commits yet")
    count = await _log(repository, None)
    ed.message(f"{repository.branch or 'HEAD'}: {_counted(count)}")


@command(name="git.log_file")
async def log_file(path: str = "") -> None:
    """Show the history of a file: the commits that changed it, the newest
    first, through its renames.  With no PATH, the buffer's file."""
    repository = await base.repository_for(path)
    target = base.path_of(repository, path)
    if repository.head is None:
        raise RigError("There are no commits yet")
    count = await _log(repository, target, "--follow", "--", target)
    ed.message(f"{target}: {_counted(count)}")


# -- blame ---------------------------------------------------------------------------------

HASH_WIDTH = 8
BLAME_AUTHOR_WIDTH = 12


@command(name="git.blame")
async def blame(path: str = "") -> None:
    """Show who last changed each line of a file: the commit's short hash,
    its author and its date stand before the line.  With no PATH, the
    buffer's file.  It is the file as it was saved that git is asked about.
    `RET` on a line shows that line's commit."""
    repository = await base.repository_for(path)
    target = base.path_of(repository, path)
    if target in repository.untracked:
        raise RigError(f"{target} is new: git has no history of it")
    said = await base.run_git(repository, "blame", "--porcelain", "--", target, explain=True)
    lines = git.parse_blame(said)
    text = "\n".join(line.text for line in lines)
    name = _name("blame", repository.top, target)
    buffer = ed.buffers.get(name) or ed.buffers.new(name)
    buffer.read_only = False
    for layer in buffer.layers:
        layer.clear()
    buffer.replace(0, len(buffer), "")
    mode = modes.mode_for(Path(target).name, text.split("\n", 1)[0])
    if not isinstance(buffer.mode, mode):
        buffer.set_mode(mode)
    _write(buffer, text, repository.top, target)
    buffer.keymap = blame_keys
    history = buffer.layer(LAYER)
    blank = " " * (HASH_WIDTH + 1 + BLAME_AUTHOR_WIDTH + 1 + 10)
    before: git.BlameLine | None = None
    for number, line in enumerate(lines, 1):
        start = buffer.line_start(number)
        if before is not None and before.hash == line.hash:
            note = blank  # the commit of the line above: said once
        elif line.committed:
            author = line.author[:BLAME_AUTHOR_WIDTH].ljust(BLAME_AUTHOR_WIDTH)
            note = f"{line.hash[:HASH_WIDTH]} {author} {line.date}"
        else:
            note = "not committed yet".ljust(len(blank))
        # An empty span at the start of the line: its face is the note's, not the text's.
        history.add(
            start,
            start,
            commit=line.hash if line.committed else "",  # in full: a short one can be two commits
            before_text=note + " │ ",
            face="dim",
            help=line.summary,
        )
        before = line
    _show(buffer)
    unsaved = any(b.file == repository.top / target and b.modified for b in ed.buffers)
    ed.message(f"{target}: who changed each line" + (", as it was last saved" if unsaved else ""))
