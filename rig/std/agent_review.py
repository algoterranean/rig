"""Standard commands: the review of a turn of an agent (doc/ACP.md 27).

`agent.review` lists the files that differ from the snapshot that was made
when the session's last turn started.  A line of the list opens the
comparison of the snapshot with the file now, and a key restores the file,
or all of them.  `agent.comment` attaches a comment to a line, and
`agent.send_comments` sends the comments together as a prompt.

The snapshots are made by `rig/agent/snapshot.py`, and what a session keeps
of them is in `rig/agent/review.py`.  This file is a part of the agent
commands of `rig/std/agent.py`, kept apart for its length, and uses what is
private to that file.
"""
# pyright: reportPrivateUsage=false

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field, replace
from typing import Any, cast

from rig import disk, filetree
from rig.agent import review as reviews
from rig.agent import snapshot
from rig.agent.review import Comment, Point
from rig.agent.session import Session, agent_session_started, agent_turn_ended
from rig.agent.snapshot import Change
from rig.agent.transcript import Entry
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import keep
from rig.live.run import SpecialMode, finish_special, open_location, special_buffer
from rig.minibuffer import Minibuffer
from rig.options import Option
from rig.std import agent as base
from rig.std import diff as diff_commands
from rig.std import files
from rig.text.buffer import Buffer, buffer_killed, decode
from rig.window import Frame, View

LAYER = "agent-comments"  # the layer of a buffer that marks the lines with a comment
FACE = "agent-comment"
SHOWN = "agent_review"  # in the locals of a list: what it shows
# In the locals of the buffer that holds the snapshot's side of a
# comparison: the session, and the file as the agent is told it.
BEFORE = "agent_review_before"
MEGABYTE = 1024 * 1024
# What the list says of a file that the snapshot holds and that is too
# large to record now.  It can be neither compared nor restored.
TOO_LARGE = f"over {snapshot.MAX_UNTRACKED // MEGABYTE} MB now"

Option(
    "agent_snapshot",
    bool,
    True,
    "Whether the working tree is recorded in git when a turn of an agent starts, so that "
    "`agent.review` can list what the turn changed and restore it. The record is a commit "
    "that no branch points to. A project's settings file cannot set it.",
    group="Agents",
)


class AgentReviewMode(SpecialMode):
    """The mode of the list of what a turn changed."""

    name = "agent-review"
    label = "Review"
    keymap = Keymap("agent-review")


_keys = cast(Keymap, AgentReviewMode.keymap)
for _key, _command in {
    "<return>": "agent.review_open",
    "r": "agent.review_restore",
    "R": "agent.review_restore_all",
    "g": "agent.review",
    "[": "agent.review_earlier",
    "]": "agent.review_later",
    "k": "agent.uncomment",
    "C-c C-c": "agent.send_comments",
    "q": "quit_window",
}.items():
    _keys.bind(_key, _command)


@dataclass
class Shown:
    """What a list shows: the files that differ from the snapshot of POINT.
    ROWS has the change or the comment of each line that has one.  ENTRIES
    are the tool calls that a turn with no snapshot is listed from, by the
    path of each.  FOLLOWS is whether the list goes to the next turn when
    that turn ends, which it does while it shows the last one."""

    session: Session
    point: Point
    changes: list[Change] = field(default_factory=list[Change])
    entries: dict[str, Entry] = field(default_factory=dict[str, Entry])
    skipped: tuple[str, ...] = ()
    # The files that the snapshot holds and that are too large to record
    # now, as paths from the top.  Git says that each was deleted, and it
    # was not.
    large: frozenset[str] = frozenset()
    note: str = ""
    follows: bool = True
    rows: dict[int, Change | Comment] = field(default_factory=dict[int, Change | Comment])


# -- the option ------------------------------------------------------------------------


def _started(session: Session) -> None:
    """The turns of SESSION have snapshots while the option is on.  It is
    the user's option and no project's: a repository must not be able to
    turn off what lets its changes be taken back."""
    session.review.wanted = lambda: bool(ed.options.agent_snapshot)


agent_session_started.add(_started)


# -- finding -----------------------------------------------------------------------------


def _list_name(session: Session) -> str:
    return f"*agent review: {session.label}*"


def _list_of(session: Session) -> tuple[Buffer, Shown] | None:
    """The list of SESSION and what it shows, if there is one."""
    buffer = ed.buffers.get(_list_name(session))
    found: Any = buffer.locals.get(SHOWN) if buffer is not None else None
    if buffer is None or not isinstance(found, Shown) or found.session is not session:
        return None
    return buffer, found


def _shown_here() -> tuple[View, Shown] | None:
    """The view that has the keyboard and what it shows, if it shows a list."""
    view = base._frame().focus
    found: Any = view.buffer.locals.get(SHOWN)
    return (view, found) if isinstance(found, Shown) else None


def _need_list() -> tuple[View, Shown]:
    found = _shown_here()
    if found is None:
        raise RigError("This is for the list that agent.review shows")
    return found


def _row() -> tuple[Shown, Change | Comment]:
    """The list that has the keyboard, and what its cursor is on."""
    view, shown = _need_list()
    row = shown.rows.get(view.buffer.line_of(view.cursor.pos))
    if row is None:
        raise RigError("No file is on this line")
    return shown, row


def _views(buffer: Buffer) -> list[View]:
    return [v for frame in ed.frames.values() for v in frame.views.values() if v.buffer is buffer]


def _others(session: Session) -> bool:
    """Whether another session works in the directory of SESSION.  A
    snapshot cannot tell its changes from this session's (doc/ACP.md 27.1).
    A terminal session works in the root of its project.  A session in a
    worktree of its own shares its tree with no session of its project
    (doc/ACP.md 29.6), and does share it with a terminal session of the
    project that the worktree was made."""
    for other in base.sessions():
        if other is not session and other.root == session.root and other.alive:
            return True
    tree = session.worktree
    for other in base.terminal_sessions():
        if tree is None:
            if other.workspace is session.workspace:
                return True
            continue
        root = getattr(other.workspace, "root", None)
        if root is not None and root.resolve().is_relative_to(tree):
            return True
    return False


# -- the list ----------------------------------------------------------------------------


def _replaced(session: Session, point: Point) -> bool:
    """Whether the turn of POINT was of the conversation as it was before
    the agent sent it again.  The entries of that turn are not there any
    more, and those that were sent again have other serial numbers."""
    base = session.transcript.base
    return bool(base) and point.first <= base


def _told(session: Session, point: Point) -> dict[str, Entry]:
    """The tool calls of the turn of POINT that sent a change, by the path
    of each: the last one for a path.  A turn with no snapshot is listed
    from them.  None, for a turn of a conversation that was sent again
    since: which of the tool calls that were sent again are that turn's is
    not known."""
    if _replaced(session, point):
        return {}
    later = [p.first for p in session.review.points if p.kind == "turn" and p.first > point.first]
    end = min(later, default=None)
    found: dict[str, Entry] = {}
    for entry in session.transcript.entries:
        if entry.kind != "tool" or entry.serial <= point.first or entry.diff is None:
            continue
        if end is not None and entry.serial >= end:
            continue
        found[entry.diff.path] = entry
    return found


def _told_changes(entries: dict[str, Entry]) -> list[Change]:
    found: list[Change] = []
    for path, entry in entries.items():
        change = entry.diff
        assert change is not None
        added, removed = entry.counts or (0, 0)
        found.append(Change(path, "A" if change.old_text is None else "M", added, removed))
    return found


def _name(shown: Shown, change: Change) -> str:
    """What the list calls the file of CHANGE: its path from the project's root."""
    session = shown.session
    if shown.point.snapshot is None:
        # As the agent named it, which may be from the root or from `/`.
        file = session.path(change.path)
        with contextlib.suppress(ValueError):
            return file.relative_to(session.root).as_posix()
        return str(file)
    return session.review.name(change.path)


def _write(buffer: Buffer, shown: Shown) -> None:
    """Write the list that SHOWN describes into BUFFER.  The cursor of each
    window stays on its line."""
    session, point = shown.session, shown.point
    views = _views(buffer)
    lines = [buffer.line_of(view.cursor.pos) for view in views]
    buffer.read_only = False
    for layer in buffer.layers:
        layer.clear()
    text = [f"{session.title}: changed since {point.label}"]
    if shown.note:
        text.append(shown.note)
    if _others(session):
        text.append(
            "Another session works in this directory. The list cannot tell whose changes these are."
        )
    text.append("")
    rows: dict[int, Change | Comment] = {}
    names = [_name(shown, change) for change in shown.changes]
    said = dict.fromkeys(shown.large, TOO_LARGE)
    lines_of = reviews.rows(shown.changes, names, point.seen, said)
    for change, line in zip(shown.changes, lines_of, strict=True):
        rows[len(text) + 1] = change
        text.append(line)
    if not shown.changes:
        text.append("  No file has changed.")
    if shown.skipped:
        limit = snapshot.MAX_UNTRACKED // MEGABYTE
        text += ["", f"Not recorded, because each is over {limit} MB: {', '.join(shown.skipped)}"]
    comments = session.review.comments
    if comments:
        text += ["", "Comments, which C-c C-c sends:"]
        for comment in comments:
            _place(comment)
            rows[len(text) + 1] = comment
            text.append(f"  {reviews.comment_place(comment)}  {comment.words.strip()}")
    shown.rows = rows
    buffer.replace(0, len(buffer), "\n".join(text) + "\n")
    finish_special(buffer)
    for view, line in zip(views, lines, strict=True):
        at = buffer.line_start(max(1, min(line, buffer.line_count)))
        view.selections.set([(at, at)])
    ed.update_frames()


async def _list(session: Session, point: Point, *, follows: bool | None = None) -> Buffer:
    """Make the list of SESSION for POINT, in its buffer, which is made if
    it is not there."""
    review = session.review
    shown = Shown(session, point)
    was = _list_of(session)
    if follows is None:
        follows = point is review.last("turn")
    shown.follows = follows
    found = point.snapshot
    if found is not None:
        try:
            changes, now = await review.changes(point)
            shown.large = frozenset(now.skipped) & {change.path for change in changes}
            shown.changes = [
                replace(change, status="M") if change.path in shown.large else change
                for change in changes
            ]
            shown.skipped = tuple(dict.fromkeys((*found.skipped, *now.skipped)))
        except snapshot.Failed as exc:
            shown.note = f"Git could not list the changes: {exc}."
    else:
        shown.entries = _told(session, point)
        shown.changes = _told_changes(shown.entries)
        if _replaced(session, point):
            shown.note = (
                f"This turn has no snapshot: {point.why}. The agent has sent the "
                "conversation again since, and the tool calls of this turn are not known."
            )
        else:
            shown.note = (
                f"This turn has no snapshot: {point.why}. The list holds the files of the "
                "tool calls that sent a change, and nothing can be restored."
            )
    buffer = was[0] if was is not None else special_buffer(_list_name(session), AgentReviewMode)
    buffer.locals[SHOWN] = shown
    _write(buffer, shown)
    return buffer


def _rewrite(session: Session) -> None:
    """Write the list of SESSION again from what it holds, with no look at
    the files: a mark or a comment changed."""
    found = _list_of(session)
    if found is not None:
        _write(*found)


def _refresh(session: Session) -> None:
    """Make the list of SESSION again, if it has one, without waiting."""
    found = _list_of(session)
    if found is None:
        return
    shown = found[1]
    review = session.review
    point = shown.point
    last = review.last("turn")
    if (shown.follows and last is not None) or point not in review.points:
        point = last or point
    ed.start_task(
        _list(session, point, follows=shown.follows),
        name=f"agent {session.label} review",
        frame=session.frame,
        owner="rig.agent",
    )


def _turn_ended(session: Session, _reason: str) -> None:
    _refresh(session)


agent_turn_ended.add(_turn_ended)


@command(name="agent.review")
async def agent_review() -> None:
    """List the files that the last turn of an agent changed, with the
    lines that each gained and lost.  <return> on a line compares the file
    with how it was when the turn started, `r` restores the file to that,
    and `R` restores them all.  `[` and `]` go to an earlier and a later
    turn.  Run in the list, it makes the list again."""
    here = _shown_here()
    if here is not None:
        session, point = here[1].session, here[1].point
        if point not in session.review.points:
            point = session.review.last("turn") or point
        await _list(session, point, follows=here[1].follows)
        return
    session = base._here()
    last = session.review.last("turn")
    if last is None:
        raise RigError(f"{session.title} has had no turn to review")
    buffer = await _list(session, last)
    ed.show(buffer, "output", focus=True)


def _step(direction: int) -> tuple[Session, Point]:
    _, shown = _need_list()
    points = shown.session.review.points
    at = points.index(shown.point) if shown.point in points else len(points) - 1
    to = at + direction
    if not 0 <= to < len(points):
        raise RigError("There is no earlier snapshot" if direction < 0 else "This is the newest")
    return shown.session, points[to]


@command(name="agent.review_earlier")
async def agent_review_earlier() -> None:
    """Show what has changed since an earlier turn of the agent started,
    or since an earlier restore."""
    await _list(*_step(-1))


@command(name="agent.review_later")
async def agent_review_later() -> None:
    """Show what has changed since a later turn of the agent started, or
    since a later restore."""
    await _list(*_step(1))


# -- comparing (doc/ACP.md 27.3) -------------------------------------------------------


def _leave(frame: Frame, buffer: Buffer, session: Session | None = None) -> None:
    """Give the keyboard to a window of the main area that does not show
    BUFFER, if there is one, so that what is shown next leaves BUFFER in
    sight.  A window that does not show the conversation of SESSION either
    is taken first."""
    if frame.focus.buffer is not buffer:
        return
    others = [w for w in frame.windows() if w.buffer is not buffer]
    apart = [w for w in others if session is None or w.buffer is not session.buffer]
    for other in (apart or others)[:1]:
        frame.focus_view(other)


@command(name="agent.review_open")
async def agent_review_open() -> None:
    """Compare the file of this line with how it was when the turn started:
    the snapshot at the left, the file at the right.  On a comment, go to
    its line."""
    shown, row = _row()
    session, point = shown.session, shown.point
    frame = base._frame()
    listing = frame.focus.buffer
    if isinstance(row, Comment):
        _go_to(row)
        return
    name = _name(shown, row)
    found = point.snapshot
    if found is None:
        # A turn with no snapshot: the change that the tool call carries.
        _leave(frame, listing, session)
        base._compare(session, shown.entries[row.path])
        return
    if row.submodule:
        raise RigError(f"{name} is a submodule, which is not compared")
    if row.path in shown.large:
        raise RigError(f"{name} is {TOO_LARGE}, and is not compared")
    if row.binary:
        raise RigError(f"{name} is not text")
    file = session.review.file(row.path)
    short = file.name
    before = ""
    if row.status != "A":
        try:
            before = decode(await snapshot.blob(found.top, found.commit, row))[0]
        except snapshot.Failed as exc:
            raise RigError(f"Git could not give {name} as it was: {exc}") from None
    diff_commands.close_last()  # which frees the names of its buffers
    old = diff_commands.temporary(f"*{short}: before*", before, short)
    old.locals[BEFORE] = (session, name)
    made = [old]
    inside = True
    try:
        snapshot.check_inside(found.top, row.path)
    except snapshot.Failed:
        inside = False  # a file somewhere else, which a link leads to, is not this file
    if inside and file.is_file():
        new = ed.buffers.visit(file)
    else:
        new = diff_commands.temporary(f"*{short}: deleted*", "", short)
        made.append(new)
    _leave(frame, listing, session)
    title = f"{session.title}: {name} since {point.label}"
    diff_commands.open_diff(old, new, title=title, made=made)
    point.seen[row.path] = row.new
    _rewrite(session)


# -- restoring (doc/ACP.md 27.4) ---------------------------------------------------------


def _put(buffer: Buffer, text: str) -> None:
    """Make BUFFER hold TEXT.  Only the lines that differ are replaced, and
    it is one step to undo."""
    changes = disk.hunks(buffer.text, text)
    was, buffer.read_only = buffer.read_only, False
    try:
        with buffer.undo.group():
            for start, end, new in reversed(changes):  # from the end: positions hold
                buffer.replace(start, end, new)
    finally:
        buffer.read_only = was


async def _restore_one(session: Session, found: snapshot.Snapshot, change: Change) -> None:
    """Make the file of CHANGE what it was in the snapshot FOUND."""
    file = session.review.file(change.path)
    await ed.in_thread(snapshot.check_inside, found.top, change.path)
    if change.status == "A":
        # The snapshot does not hold it: it was made since.
        await ed.in_thread(snapshot.remove_file, file)
        return
    data = await snapshot.blob(found.top, found.commit, change)
    buffer = ed.buffers.find_file(file)
    through = buffer is not None and buffer.media is None and change.old_mode != snapshot.LINK
    if not through or change.status == "D" or change.old_mode != change.new_mode:
        # Written here even where a buffer then saves over it, so that the
        # file has the mode that the snapshot records.
        await ed.in_thread(snapshot.write_file, file, data, change.old_mode)
    if buffer is not None and through:
        _put(buffer, buffer.text_of(data))
        buffer.save()


async def _restore(shown: Shown, wanted: list[Change]) -> None:
    session, point = shown.session, shown.point
    review = session.review
    found = point.snapshot
    if found is None:
        raise RigError(f"Nothing can be restored: {point.why or 'this turn has no snapshot'}")
    changes = [change for change in wanted if not change.submodule]
    if not changes:
        raise RigError("A submodule is not restored")
    try:
        # What the files hold now is kept, so that the restore can be taken back.
        kept = (await review.before_restore()).snapshot
    except snapshot.Failed as exc:
        raise RigError(
            f"Nothing was restored, because the files as they are now could not be recorded: {exc}"
        ) from None
    # A file that was too large to record would be lost by the restore.
    unkept = set(kept.skipped) if kept is not None else set[str]()
    done: list[str] = []
    failed: list[str] = []
    for change in changes:
        name = review.name(change.path)
        if change.path in unkept:
            failed.append(f"{name}: it is {TOO_LARGE} and could not be recorded first")
            continue
        try:
            await _restore_one(session, found, change)
        except (snapshot.Failed, OSError, ValueError) as exc:
            failed.append(f"{name}: {exc}")
        else:
            done.append(name)
    review.restored += done
    filetree.changed(ed)
    await _list(session, point)
    count = "1 file" if len(done) == 1 else f"{len(done)} files"
    if failed:
        raise RigError(f"Restored {count}. Not restored: {'; '.join(failed)}")
    ed.message(f"Restored {count} to how they were before {point.label}. ] shows the restore.")


@command(name="agent.review_restore")
async def agent_review_restore() -> None:
    """Make the file of this line what it was when the turn started.  A
    file that a buffer visits is restored through the buffer, as one step
    to undo.  What the file holds now is recorded first, and `]` in the
    list shows that record, from which the restore can be taken back."""
    shown, row = _row()
    if isinstance(row, Comment):
        raise RigError("No file is on this line")
    await _restore(shown, [row])


@command(name="agent.review_restore_all")
async def agent_review_restore_all() -> None:
    """Make every file of the list what it was when the turn started,
    after a question.  This also takes back what the user changed in those
    files since then.  What the files hold now is recorded first, and `]`
    in the list shows that record, from which the restore can be taken back."""
    _, shown = _need_list()
    changes = [change for change in shown.changes if not change.submodule]
    if shown.point.snapshot is None or not changes:
        await _restore(shown, changes)  # which says why not
        return
    count = "1 file" if len(changes) == 1 else f"{len(changes)} files"
    answer = await files.choice(
        f"Restore {count} to how they were before {shown.point.label}? "
        "This also takes back what you changed in them since. y or n ",
        {"y": "yes"},
    )
    if answer != "yes":
        ed.message("Nothing was restored")
        return
    await _restore(shown, changes)


# -- comments (doc/ACP.md 27.6) --------------------------------------------------------


def _commented() -> list[Session]:
    """The sessions that have comments, whose marks go when the session does."""
    return keep("agent commented", list[Session])


def _alive(buffer: Any) -> bool:
    return isinstance(buffer, Buffer) and ed.buffers.get(buffer.name) is buffer


def _place(comment: Comment) -> None:
    """Bring the line and the text of COMMENT up to date with its buffer,
    in which the line may have moved since the comment was made."""
    buffer, span = comment.buffer, comment.span
    if span is None or not _alive(buffer):
        return
    comment.line = buffer.line_of(min(span.start, len(buffer)))
    comment.text = buffer.line_text(comment.line)


def _unmark(comment: Comment) -> None:
    if comment.span is not None and _alive(comment.buffer):
        with contextlib.suppress(ValueError, KeyError):
            comment.span.remove()
    comment.span = comment.buffer = None


def _drop(session: Session, comments: list[Comment]) -> None:
    """Remove COMMENTS of SESSION, and their marks."""
    kept = session.review.comments
    for comment in comments:
        _unmark(comment)
        with contextlib.suppress(ValueError):
            kept.remove(comment)
    if not kept:
        with contextlib.suppress(ValueError):
            _commented().remove(session)
    ed.update_frames()


def _session_for(buffer: Buffer) -> tuple[Session, str, bool]:
    """The session that a comment in BUFFER is for, the file as the agent
    is told it, and whether BUFFER is the snapshot's side of a comparison."""
    side: Any = buffer.locals.get(BEFORE)
    if side is not None:
        session, name = side
        if session.detached:
            raise RigError("The session of this comparison has ended")
        return session, name, True
    file = buffer.file
    if file is None:
        raise RigError("A comment is for a line of a file")
    frame = base._frame()
    shown: Any = frame.diff
    if shown is not None and not shown.ended and shown.new_buffer is buffer:
        # The file's side of a comparison that the list opened.
        side = shown.old_buffer.locals.get(BEFORE)
        if side is not None and not side[0].detached:
            return side[0], side[1], False
    file = file.resolve()
    mine = [s for s in base.sessions() if file.is_relative_to(s.root.resolve())]
    here = [s for s in mine if s.workspace is frame.workspace]
    found = (here or mine)[-1:]
    if not found:
        raise RigError("No session with an agent works in the project of this file")
    session = found[0]
    return session, file.relative_to(session.root.resolve()).as_posix(), False


def _comment_at(session: Session, buffer: Buffer, line: int) -> Comment | None:
    for comment in session.review.comments:
        if comment.buffer is buffer:
            _place(comment)
            if comment.line == line:
                return comment
    return None


@command(name="agent.comment")
async def agent_comment() -> None:
    """Attach a comment for an agent to the line of the cursor: in a file
    of a project that has a session, or in either side of a comparison that
    agent.review opened.  On a line that has a comment, change it: an empty
    answer removes it.  agent.send_comments sends the comments together."""
    view = base._frame().focus
    buffer = view.buffer
    session, name, before = _session_for(buffer)
    line = buffer.line_of(view.cursor.pos)
    found = _comment_at(session, buffer, line)
    words = await ed.minibuffer.read(
        f"Comment on {name}:{line}: ", initial=found.words if found is not None else ""
    )
    if not _alive(buffer) or session.detached:
        return
    if found is not None and found not in session.review.comments:
        found = None  # it was sent or removed while the question was open
    if not words.strip():
        if found is not None:
            _drop(session, [found])
            _rewrite(session)
            ed.message("The comment was removed")
        return
    if found is not None:
        found.words = words
    else:
        line = min(line, buffer.line_count)
        start = buffer.line_start(line)
        span = buffer.layer(LAYER).add(start, buffer.line_end(line), face=FACE)
        text = buffer.line_text(line)
        session.review.comments.append(Comment(name, line, text, words, before, span, buffer))
        if session not in _commented():
            _commented().append(session)
    _rewrite(session)
    ed.update_frames()
    count = len(session.review.comments)
    ed.message(
        f"{count} comment{'s' if count != 1 else ''} for {session.title}: "
        "agent.send_comments sends them"
    )


def _go_to(comment: Comment) -> None:
    """Show the line of COMMENT."""
    _place(comment)
    buffer = comment.buffer
    if not _alive(buffer):
        raise RigError(f"The buffer of this comment has gone: it was on line {comment.line}")
    if buffer.file is not None:
        frame = base._frame()
        _leave(frame, frame.focus.buffer)
        open_location(str(buffer.file), comment.line)
        return
    view = ed.show(buffer, focus=True)
    at = buffer.line_start(comment.line)
    view.selections.set([(at, at)])


@command(name="agent.uncomment")
def agent_uncomment() -> None:
    """Remove the comment for an agent at the cursor: in the list that
    agent.review shows, or on a line that has one."""
    here = _shown_here()
    if here is not None:
        shown, row = _row()
        if not isinstance(row, Comment):
            raise RigError("No comment is on this line")
        _drop(shown.session, [row])
        _rewrite(shown.session)
        return
    view = base._frame().focus
    buffer = view.buffer
    line = buffer.line_of(view.cursor.pos)
    for session in list(_commented()):
        found = _comment_at(session, buffer, line)
        if found is not None:
            _drop(session, [found])
            _rewrite(session)
            ed.message("The comment was removed")
            return
    raise RigError("No comment is on this line")


def _killed(buffer: Buffer) -> None:
    """A buffer is being killed.  A comment in it keeps its line and its
    text.  The comments and the list of a session go with its conversation."""
    try:
        commented = list(_commented())
    except LookupError:
        return  # no editor runs: a buffer of a test, which no session knows
    for session in commented:
        if session.buffer is buffer:
            _drop(session, list(session.review.comments))
            continue
        for comment in session.review.comments:
            if comment.buffer is buffer:
                _place(comment)
                comment.span = comment.buffer = None
    if not isinstance(buffer.mode, base.AgentMode):
        return
    for other in list(ed.buffers):
        shown: Any = other.locals.get(SHOWN)
        if isinstance(shown, Shown) and shown.session.buffer is buffer:
            ed.buffers.kill(other)


buffer_killed.add(_killed)


@command(name="agent.send_comments")
async def agent_send_comments() -> None:
    """Send the comments of a session to its agent as one prompt: each with
    its file and its line, the text of that line, and the words.  What the
    input cell holds goes before them."""
    here = _shown_here()
    session = here[1].session if here is not None else base._here()
    comments = list(session.review.comments)
    if not comments:
        raise RigError(f"There are no comments for {session.title}: agent.comment makes one")
    session.check_ready()
    if not await base._settled(session):
        return
    session.check_ready()
    comments = [comment for comment in comments if comment in session.review.comments]
    if not comments:
        return
    for comment in comments:
        _place(comment)
    cell = session.cell
    typed = cell.text if isinstance(cell, Minibuffer) and not cell.closed else session.draft
    text = reviews.comments_text(comments)
    if typed.strip():
        text = f"{typed.strip()}\n\n{text}"
    prompt = base._as_prompt(session, text)
    if isinstance(cell, Minibuffer) and not cell.closed:
        cell.text = ""
    session.draft = ""
    session.attached.clear()
    base._send(session, prompt)
    _drop(session, comments)
    _rewrite(session)
