"""Standard commands: git's log and blame (WORKSPACE 5.5.1).

Each puts what git says in a read-only buffer, a line for each commit or a
line for each line of the file.  `RET` on a line shows the commit that the
line is about.
"""

from __future__ import annotations

from pathlib import Path

from rig import git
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
    await base.show_commit(str(commit))


def _write(buffer: Buffer, text: str, top: Path) -> None:
    buffer.insert(0, text)
    buffer.locals["git_top"] = str(top)  # the repository that a commit shown from here is in


def _show(buffer: Buffer) -> None:
    live.finish_special(buffer)
    view = ed.show(buffer, focus=True)
    view.selections.set([(0, 0)])


# -- log ---------------------------------------------------------------------------------

_LOG_FORMAT = "--format=%h%x1f%ad%x1f%an%x1f%D%x1f%s%x1e"
AUTHOR_WIDTH = 16


async def _log(repository: git.Repository, name: str, *what: str) -> int:
    """List commits in the buffer NAME, as `git log WHAT` finds them, and
    show it.  Returns how many there are."""
    limit = max(1, int(ed.options.git_log_commits))
    listed = await base.run_git(
        repository, "log", "-n", str(limit), "--date=short", _LOG_FORMAT, *what, explain=True
    )
    commits = git.parse_history(listed)
    buffer = live.special_buffer(name, LogMode)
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
    _write(buffer, "\n".join(lines) + ("\n" if lines else ""), repository.top)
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
    count = await _log(repository, "*git log*")
    ed.message(f"{repository.branch or 'HEAD'}: {_counted(count)}")


@command(name="git.log_file")
async def log_file(path: str = "") -> None:
    """Show the history of a file: the commits that changed it, the newest
    first, through its renames.  With no PATH, the buffer's file."""
    repository = await base.repository_for(path)
    target = base.path_of(repository, path)
    if repository.head is None:
        raise RigError("There are no commits yet")
    name = Path(target).name
    count = await _log(repository, f"*git log {name}*", "--follow", "--", target)
    ed.message(f"{target}: {_counted(count)}")
