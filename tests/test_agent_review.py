"""The review of a turn (doc/ACP.md 27): the list of what a turn changed,
comparing, restoring, the line that tells the agent, and comments that
become the next prompt.  The pure parts first, and then a session under
`HeadlessUI` with the scripted agent `tests/acpkit.py` in a project that is
a real git repository."""

from __future__ import annotations

import asyncio
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from test_agent import (
    WORKBENCH,
    S,
    answer,
    in_conversation,
    prepare,
    recorded,
    send,
    start,
    state,
    text,
    until,
    value,
    wait_for,
)

from rig.agent import review, snapshot
from rig.agent.context import Prompt, restored_text
from rig.agent.review import Comment, Point, Record
from rig.agent.snapshot import Change
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip
LIST = "ed.buffers.get('*agent review: kit*')"
R = f"{S}.review"


# -- the pure parts ------------------------------------------------------------------------


def test_the_lines_of_the_list() -> None:
    changes = [
        Change("rig/git.py", "M", 12, 3, new="b" * 40),
        Change("rig/agent/new.py", "A", 40, 0, new="c" * 40),
        Change("old.txt", "D", 0, 7),
        Change("logo.png", "M", None, None),
        Change("vendor/lib", "M", 1, 1, "160000", "160000"),
    ]
    names = [change.path for change in changes]
    assert review.rows(changes, names, {"rig/git.py": "b" * 40, "rig/agent/new.py": "old"}) == [
        "  ✓ M  rig/git.py        +12   -3",
        "    A  rig/agent/new.py  +40",
        "    D  old.txt                 -7",
        "    M  logo.png          binary",
        "    M  vendor/lib        submodule",
    ]
    assert review.rows([], [], {}) == []


def test_a_mark_goes_when_the_file_changes_again() -> None:
    seen = {"a.txt": "1" * 40}
    assert review.is_seen(Change("a.txt", "M", new="1" * 40), seen)
    assert not review.is_seen(Change("a.txt", "M", new="2" * 40), seen)
    assert not review.is_seen(Change("b.txt", "M", new="1" * 40), seen)


def test_the_comments_as_a_prompt() -> None:
    comments = [
        Comment("rig/git.py", 42, "    return await proc.run(\n", "Why no timeout?  "),
        Comment("old.txt", 3, "the third line", "This was needed.", before=True),
    ]
    assert review.comments_text(comments) == (
        "rig/git.py:42\n> return await proc.run(\nWhy no timeout?\n\n"
        "old.txt:3, before the change\n> the third line\nThis was needed."
    )


def test_the_share_of_changes_that_nobody_looked_at() -> None:
    assert review.share_unopened([]) is None
    assert review.share_unopened([Record(1, 0, 0)]) is None
    assert review.share_unopened([Record(1, 3, 3)]) == 0
    assert review.share_unopened([Record(1, 3, 1), Record(2, 1, 0)]) == 0.75


def test_a_point_says_what_it_is() -> None:
    assert Point(3, made=0).label.startswith("turn 3 began (")
    assert Point(1, "restore", made=0).label.startswith("the restore at ")


def test_a_prompt_names_the_files_that_were_restored(tmp_path: Path) -> None:
    prompt = Prompt("go on", restored=("a.py", "b/c.py"))
    first, second = prompt.blocks(tmp_path)
    assert first == {"type": "text", "text": restored_text(("a.py", "b/c.py"))}
    assert "no longer hold your changes: a.py, b/c.py." in first["text"]
    assert second == {"type": "text", "text": "go on"}
    assert prompt.shown(tmp_path) == "go on\n\nRestored: a.py, b/c.py"
    assert Prompt("go on").shown(tmp_path) == "go on"
    assert len(Prompt("go on").blocks(tmp_path)) == 1


# -- a session in a repository -------------------------------------------------------------


def run_git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV},
    )  # fmt: skip
    return done.stdout


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh", **GIT_ENV}
    with running_engine(env=env) as path:
        yield path


FILES = {"a.txt": "alpha\n", "b.txt": "one\ntwo\nthree\n", "c.txt": "see\n", "d.txt": "dee\n"}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = (tmp_path / "alpha").resolve()
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    for name, held in FILES.items():
        (root / name).write_text(held)
    (root / ".gitignore").write_text("*.log\n")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def plain(tmp_path: Path) -> Path:
    """A project that is in no repository."""
    root = (tmp_path / "plain").resolve()
    root.mkdir()
    (root / "a.txt").write_text("alpha\n")
    return root


@pytest.fixture
def ui(engine: Any) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=30, cols=100, attach=WORKBENCH) as session:
        prepare(session)
        yield session


def begin(ui: HeadlessUI, root: Path, record: Path | None = None) -> None:
    ui.call("project.add", str(root))
    start(ui, root, record=record)


def turn(ui: HeadlessUI, prompt: str) -> None:
    """Send PROMPT from the input cell and wait for the turn to end."""
    cell = f"{S}.cell.view"
    ui.eval(f"_f.focus_view({cell})")
    send(ui, prompt)
    until(ui, lambda: prompt.split()[0] in text(ui))
    wait_for(ui, "idle")


def listed(ui: HeadlessUI) -> str:
    return value(ui, f"{LIST}.text")


def show_list(ui: HeadlessUI) -> str:
    ui.eval(f"_f.focus_view({S}.cell.view)")
    ui.call("agent.review")
    until(ui, lambda: value(ui, f"{LIST} is not None and _f.focus.buffer is {LIST}"))
    return listed(ui)


def on_row(ui: HeadlessUI, words: str) -> None:
    """Put the cursor of the list, which has the keyboard, on the line of WORDS."""
    ui.eval(f"_f.focus_view(next(v for v in _f.views.values() if v.buffer is {LIST}))")
    at = listed(ui).index(words)
    ui.eval(f"_f.focus.selections.set([({at}, {at})])")
    ui.idle()


def refs(root: Path) -> list[str]:
    return run_git(root, "for-each-ref", "--format=%(refname)", snapshot.REFS).split()


def prompts(record: Path) -> list[list[dict[str, Any]]]:
    """The content blocks of each prompt that the agent was sent."""
    found = [m for m in recorded(record) if m.get("method") == "session/prompt"]
    return [m["params"]["prompt"] for m in found]


def test_a_turn_is_listed_with_what_a_command_changed(ui: HeadlessUI, project: Path) -> None:
    begin(ui, project)
    before = run_git(project, "status", "--porcelain=v1")
    turn(ui, "change a.txt b.txt !c.txt new.txt !out.log")
    shown = show_list(ui)
    lines = shown.splitlines()
    assert lines[0].startswith("Scripted agent: changed since turn 1 began (")
    # Two files that tool calls changed, one that a command changed, and a
    # new one.  The file that git ignores is not there.
    assert lines[2:] == [
        "    M  a.txt    +1    -1",
        "    M  b.txt    +1    -3",
        "    M  c.txt    +1    -1",
        "    A  new.txt  +1",
    ]
    # The user's index is as it was: nothing is staged.
    assert before == ""
    assert run_git(project, "status", "--porcelain=v1").split() == (
        ["M", "a.txt", "M", "b.txt", "M", "c.txt", "??", "new.txt"]
    )
    assert run_git(project, "for-each-ref", "refs/heads", "refs/stash").count("\n") == 1
    assert len(refs(project)) == 1
    # A second turn has its own snapshot, and the list goes to it when it ends.
    turn(ui, "change d.txt")
    until(ui, lambda: "turn 2 began" in listed(ui))
    assert listed(ui).splitlines()[2:] == ["    M  d.txt  +1    -1"]
    assert len(refs(project)) == 2
    # What became of the first turn's changes is kept (doc/ACP.md 27.8).
    assert value(ui, f"[(r.turn, r.changed, r.opened) for r in {R}.records]") == [(1, 4, 0)]
    # `[` shows everything since the first turn began.
    on_row(ui, "d.txt")
    ui.keys("[")
    until(ui, lambda: "turn 1 began" in listed(ui))
    assert [line.split()[1] for line in listed(ui).splitlines()[2:]] == (
        ["a.txt", "b.txt", "c.txt", "d.txt", "new.txt"]
    )
    ui.keys("[")
    assert "There is no earlier snapshot" in ui.message


def test_a_comparison_marks_its_line(ui: HeadlessUI, project: Path) -> None:
    begin(ui, project)
    turn(ui, "change a.txt -b.txt")
    # `v` in the conversation shows the list.
    in_conversation(ui)
    ui.keys("v")
    until(ui, lambda: value(ui, f"{LIST} is not None and _f.focus.buffer is {LIST}"))
    on_row(ui, "a.txt")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "_f.diff is not None and not _f.diff.ended"))
    # The snapshot at the left, and the file's own buffer at the right.
    assert value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)") == (
        "alpha\n",
        "changed by the agent, 1\n",
    )
    assert value(ui, "str(_f.diff.new_buffer.file)") == str(project / "a.txt")
    assert value(ui, "_f.diff.old_buffer.read_only") is True
    assert "  ✓ M  a.txt" in listed(ui)
    # The list is still in a window.
    assert value(ui, f"any(v.buffer is {LIST} for v in _f.views_in_order())") is True
    # A file that was deleted has nothing at the right.
    on_row(ui, "b.txt")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "_f.diff.old_buffer.text") == FILES["b.txt"])
    assert value(ui, "(_f.diff.new_buffer.text, _f.diff.new_buffer.file)") == ("", None)
    assert "  ✓ D  b.txt" in listed(ui)
    # The file changes again: the user has not seen that, and the mark goes.
    (project / "a.txt").write_text("changed again\n")
    on_row(ui, "a.txt")
    ui.keys("g")
    until(ui, lambda: "    M  a.txt" in listed(ui))
    assert "  ✓ D  b.txt" in listed(ui)
    # The next turn keeps how many of the changes were looked at.
    turn(ui, "say done")
    assert value(ui, f"[(r.turn, r.changed, r.opened) for r in {R}.records]") == [(1, 2, 2)]


def test_a_file_is_restored_through_its_buffer_and_the_agent_is_told(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    ui.call("project.add", str(project))
    ui.call("files.find", str(project / "a.txt"))
    ui.eval(f"_a = ed.buffers.find_file({str(project / 'a.txt')!r})")
    start(ui, project, record=record)
    turn(ui, "change a.txt b.txt")
    until(ui, lambda: value(ui, "_a.text") == "changed by the agent, 1\n")
    show_list(ui)
    on_row(ui, "a.txt")
    ui.keys("r")
    until(ui, lambda: "a.txt" not in listed(ui))
    assert "Restored 1 file" in ui.message
    assert (project / "a.txt").read_text() == "alpha\n"
    assert (project / "b.txt").read_text() == "changed by the agent, 1\n"
    assert value(ui, "(_a.text, _a.modified)") == ("alpha\n", False)
    # The restore is one step to undo.
    ui.eval("ed.show(_a, focus=True)")
    ui.call("undo")
    assert value(ui, "(_a.text, _a.modified)") == ("changed by the agent, 1\n", True)
    ui.call("redo")
    ui.call("files.save")
    # The next prompt begins with the files that were restored, and says so.
    turn(ui, "say thanks")
    first, second = prompts(record)[-1]
    assert first["text"].startswith("I restored these files to an earlier state")
    assert "your changes: a.txt. Read" in first["text"]
    assert second["text"] == "say thanks"
    assert "say thanks\n\nRestored: a.txt\n" in text(ui)
    # It is said once.
    turn(ui, "say more")
    assert [block["text"] for block in prompts(record)[-1]] == ["say more"]


def test_everything_is_restored_and_the_restore_is_taken_back(
    ui: HeadlessUI, project: Path
) -> None:
    (project / "tool.sh").write_text("#!/bin/sh\n")
    (project / "tool.sh").chmod(0o755)
    run_git(project, "add", ".")
    run_git(project, "commit", "-q", "-m", "second")
    begin(ui, project)
    turn(ui, "change a.txt -b.txt !tool.sh new.txt")
    (project / "tool.sh").chmod(0o644)
    show_list(ui)
    ui.keys("R")
    until(ui, lambda: ui.prompt is not None)
    assert ui.prompt.startswith("Restore 4 files to how they were before turn 1 began (")
    assert "This also takes back what you changed in them since." in ui.prompt
    answer(ui, "n")
    until(ui, lambda: ui.message == "Nothing was restored")
    assert not (project / "b.txt").exists()
    ui.keys("R")
    until(ui, lambda: ui.prompt is not None)
    answer(ui, "y")
    until(ui, lambda: "No file has changed." in listed(ui))
    assert "Restored 4 files" in ui.message
    assert (project / "a.txt").read_text() == "alpha\n"
    assert (project / "b.txt").read_text() == FILES["b.txt"]
    assert (project / "tool.sh").read_text() == "#!/bin/sh\n"
    assert os.access(project / "tool.sh", os.X_OK)
    assert not (project / "new.txt").exists()
    assert run_git(project, "status", "--porcelain=v1") == ""
    assert value(ui, f"sorted({R}.restored)") == ["a.txt", "b.txt", "new.txt", "tool.sh"]
    # What the files held was recorded first: `]` shows it, and restoring
    # from there takes the restore back.
    ui.keys("]")
    until(ui, lambda: "changed since the restore at" in listed(ui))
    assert [line.split()[:2] for line in listed(ui).splitlines()[2:]] == [
        ["M", "a.txt"],
        ["A", "b.txt"],
        ["D", "new.txt"],
        ["M", "tool.sh"],
    ]
    ui.keys("R")
    until(ui, lambda: ui.prompt is not None)
    answer(ui, "y")
    until(ui, lambda: (project / "new.txt").exists())
    assert (project / "a.txt").read_text() == "changed by the agent, 1\n"
    assert not (project / "b.txt").exists()
    assert not os.access(project / "tool.sh", os.X_OK)


def test_a_file_behind_a_link_that_took_a_directorys_place_is_not_restored(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    (project / "sub").mkdir()
    (project / "sub" / "x.txt").write_text("in the repository\n")
    run_git(project, "add", ".")
    run_git(project, "commit", "-q", "-m", "second")
    begin(ui, project)
    turn(ui, "say hello")
    # What an agent's command can do: the directory becomes a link to another place.
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "x.txt").write_text("somebody else's file\n")
    (project / "sub" / "x.txt").unlink()
    (project / "sub").rmdir()
    os.symlink(elsewhere, project / "sub")
    assert "    D  sub/x.txt" in show_list(ui)
    on_row(ui, "sub/x.txt")
    ui.keys("r")
    until(ui, lambda: "Not restored: sub/x.txt: sub is a symbolic link now" in ui.message)
    assert (elsewhere / "x.txt").read_text() == "somebody else's file\n"
    # Its comparison does not show the other place's file as the file.
    ui.keys("<return>")
    until(ui, lambda: value(ui, "_f.diff is not None and not _f.diff.ended"))
    assert value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)") == (
        "in the repository\n",
        "",
    )
    # Restoring everything takes the link away first, and then writes the file.
    on_row(ui, "sub/x.txt")
    ui.keys("R")
    until(ui, lambda: ui.prompt is not None)
    answer(ui, "y")
    until(ui, lambda: "No file has changed." in listed(ui))
    assert not (project / "sub").is_symlink()
    assert (project / "sub" / "x.txt").read_text() == "in the repository\n"
    assert (elsewhere / "x.txt").read_text() == "somebody else's file\n"


def test_a_file_that_grew_too_large_to_record_is_not_restored(
    ui: HeadlessUI, project: Path
) -> None:
    (project / "data.txt").write_text("small\n")  # not tracked
    begin(ui, project)
    ui.eval("from rig.agent import snapshot as _snap; _snap.MAX_UNTRACKED = 40")
    turn(ui, "say hello")
    large = "a line of the large file\n" * 4
    (project / "data.txt").write_text(large)
    shown = show_list(ui)
    # The file is there: it is not listed as deleted.
    assert "    M  data.txt  over 10 MB now" in shown
    on_row(ui, "data.txt")
    ui.keys("r")
    until(ui, lambda: "Not restored: data.txt: it is over 10 MB now" in ui.message)
    assert (project / "data.txt").read_text() == large
    ui.keys("<return>")
    until(ui, lambda: "data.txt is over 10 MB now, and is not compared" in ui.message)
    ui.keys("R")
    until(ui, lambda: ui.prompt is not None)
    answer(ui, "y")
    until(ui, lambda: "Not restored: data.txt" in ui.message)
    assert (project / "data.txt").read_text() == large


def test_a_session_that_is_closed_while_a_snapshot_is_made_leaves_no_reference(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name, setting in GIT_ENV.items():
        monkeypatch.setenv(name, setting)

    async def play() -> Point:
        mine = review.Review(project, "Scripted agent")
        first = await mine.begin(1)
        assert first.snapshot is not None
        starting = asyncio.ensure_future(mine.begin(2))
        await asyncio.sleep(0)  # the second snapshot is being made
        await mine.close()
        return await starting

    point = asyncio.run(play())
    assert (point.snapshot, point.why) == (None, "the session was closed")
    assert refs(project) == []


def test_comments_become_the_next_prompt(ui: HeadlessUI, project: Path, tmp_path: Path) -> None:
    record = tmp_path / "record"
    begin(ui, project, record)
    turn(ui, "change a.txt b.txt")
    show_list(ui)
    # A comment on the file's side of a comparison that the list opened.
    on_row(ui, "b.txt")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "_f.diff is not None and not _f.diff.ended"))
    ui.eval("_f.focus_view(_f.diff.new)")
    ui.keys("C-c", "=", "c")
    until(ui, lambda: ui.prompt == "Comment on b.txt:1: ")
    answer(ui, "Say which change this was.")
    until(ui, lambda: "1 comment for Scripted agent" in ui.message)
    # And one on the snapshot's side, about a line that the file has lost.
    ui.eval("_f.focus_view(_f.diff.old); _f.focus.selections.set([(4, 4)])")
    ui.keys("C-c", "=", "c")
    until(ui, lambda: ui.prompt == "Comment on b.txt:2: ")
    answer(ui, "This line was still needed.")
    until(ui, lambda: "2 comments for Scripted agent" in ui.message)
    # The line has a face, and the list shows the comments under the files.
    assert value(ui, "[s.get('face') for s in _f.diff.new_buffer.layer('agent-comments')]") == [
        "agent-comment"
    ]
    assert listed(ui).splitlines()[-3:] == [
        "Comments, which C-c C-c sends:",
        "  b.txt:1  Say which change this was.",
        "  b.txt:2, before the change  This line was still needed.",
    ]
    # A comment keeps its line when the file is edited above it.
    ui.eval("_b = _f.diff.new_buffer; _b.insert(0, 'a new first line\\n'); _b.save()")
    # Run again on the line, it changes the comment.
    ui.eval("_f.focus_view(_f.diff.new); _f.focus.selections.set([(18, 18)])")
    ui.keys("C-c", "=", "c")
    # The prompt area holds the words, to be changed.
    until(ui, lambda: ui.prompt == "Comment on b.txt:2: Say which change this was.")
    ui.type(" Please.")
    ui.keys("<return>")
    until(ui, lambda: "b.txt:2  Say which change this was. Please." in listed(ui))
    # They are sent together, after what the input cell holds.
    ui.eval(f"{S}.cell.text = 'Two things:'")
    on_row(ui, "Comments, which")
    ui.keys("C-c", "C-c")
    wait_for(ui, "idle")
    until(ui, lambda: len(prompts(record)) == 2)
    assert [block["text"] for block in prompts(record)[-1]] == [
        "Two things:\n\n"
        "b.txt:2\n> changed by the agent, 1\nSay which change this was. Please.\n\n"
        "b.txt:2, before the change\n> two\nThis line was still needed."
    ]
    # The comments and their marks are gone, and the cell is empty.
    assert value(ui, f"({R}.comments, {S}.cell.text)") == ([], "")
    assert value(ui, "list(_b.layer('agent-comments'))") == []
    assert "Comments" not in listed(ui)
    ui.call("agent.send_comments")
    assert "There are no comments for Scripted agent" in ui.message


def test_a_comment_in_any_file_of_the_project_and_its_removal(
    ui: HeadlessUI, project: Path
) -> None:
    begin(ui, project)
    turn(ui, "say hello")
    ui.call("files.find", str(project / "b.txt"))
    ui.eval("_f.focus.selections.set([(4, 4)])")
    ui.keys("C-c", "=", "c")
    until(ui, lambda: ui.prompt == "Comment on b.txt:2: ")
    answer(ui, "Why two?")
    until(ui, lambda: value(ui, f"len({R}.comments)") == 1)
    # An empty answer on the same line removes it.
    ui.keys("C-c", "=", "c")
    until(ui, lambda: ui.prompt == "Comment on b.txt:2: Why two?")
    ui.eval("_f.focus.buffer.replace(0, len(_f.focus.buffer), '')")
    ui.keys("<return>")
    until(ui, lambda: ui.message == "The comment was removed")
    assert value(ui, f"len({R}.comments)") == 0
    ui.call("agent.uncomment")
    assert "No comment is on this line" in ui.message
    # A buffer with no file has no line to comment on.
    ui.call("agent.list")
    ui.keys("C-c", "=", "c")
    assert "A comment is for a line of a file" in ui.message


def test_a_project_with_no_repository_lists_the_tool_calls(ui: HeadlessUI, plain: Path) -> None:
    begin(ui, plain)
    turn(ui, "change a.txt !b.txt")
    shown = show_list(ui)
    lines = shown.splitlines()
    assert lines[1] == (
        "This turn has no snapshot: the project is not in a git repository. The list holds "
        "the files of the tool calls that sent a change, and nothing can be restored."
    )
    # Only the file whose tool call sent a change: what a command wrote is not known.
    assert lines[3:] == ["    M  a.txt  +1    -1"]
    on_row(ui, "a.txt")
    ui.keys("r")
    until(ui, lambda: "Nothing can be restored" in ui.message)
    assert (plain / "a.txt").read_text() == "changed by the agent, 1\n"
    # <return> shows the change that the tool call carries.
    ui.keys("<return>")
    until(ui, lambda: value(ui, "_f.diff is not None and not _f.diff.ended"))
    assert value(ui, "(_f.diff.old_buffer.text, _f.diff.new_buffer.text)") == (
        "alpha\n",
        "changed by the agent, 1\n",
    )


def test_a_turn_with_no_snapshot_is_not_listed_from_a_conversation_that_was_sent_again(
    ui: HeadlessUI, plain: Path
) -> None:
    begin(ui, plain)
    turn(ui, "change a.txt")
    assert show_list(ui).splitlines()[3:] == ["    M  a.txt  +1    -1"]
    # The agent's process goes, and it is started again.  It sends the
    # conversation again, with a tool call that sent a change.
    ui.eval(f"_f.focus_view({S}.cell.view)")
    send(ui, "die")
    wait_for(ui, "failed")
    ui.call("agent.restart")
    wait_for(ui, "idle")
    change = "_acp.Diff('b.txt', 'new', 'old')"
    ui.eval(
        f"{S}.transcript.apply(_acp.ToolCall('e9', 'Edit b.txt', 'edit', 'completed', ({change},)))"
    )
    # That tool call is of neither turn from before: nothing says whose it is.
    ui.eval("from rig.std import agent_review as _review")
    told = value(ui, f"[sorted(_review._told({S}, p)) for p in {R}.points if p.kind == 'turn']")
    assert told == [[], []]
    lines = show_list(ui).splitlines()
    assert lines[1] == (
        "This turn has no snapshot: the project is not in a git repository. The agent has "
        "sent the conversation again since, and the tool calls of this turn are not known."
    )
    assert lines[3:] == ["  No file has changed."]
    # A turn after that is listed from its own tool calls.
    turn(ui, "change a.txt")
    lines = show_list(ui).splitlines()
    assert "The list holds the files of the tool calls that sent a change" in lines[1]
    assert [line.split()[:2] for line in lines[3:]] == [["M", "a.txt"]]


def test_the_option_turns_the_snapshots_off(ui: HeadlessUI, project: Path) -> None:
    ui.eval("ed.options.agent_snapshot = False")
    begin(ui, project)
    turn(ui, "change a.txt")
    assert refs(project) == []
    assert "This turn has no snapshot: the option agent_snapshot is off." in show_list(ui)


def test_the_references_go_when_the_session_is_closed(ui: HeadlessUI, project: Path) -> None:
    begin(ui, project)
    turn(ui, "change a.txt")
    turn(ui, "change b.txt")
    assert len(refs(project)) == 2
    show_list(ui)
    ui.eval(f"_s = {S}; _f.focus_view({S}.cell.view)")
    ui.call("agent.close")
    until(ui, lambda: refs(project) == [])
    # The list goes with the conversation.
    until(ui, lambda: value(ui, f"{LIST} is None"))
    # What the agent changed is as it was: closing restores nothing.
    assert (project / "a.txt").read_text() == "changed by the agent, 1\n"


def test_there_is_nothing_to_review_before_a_turn(ui: HeadlessUI, project: Path) -> None:
    begin(ui, project)
    ui.call("agent.review")
    assert "Scripted agent has had no turn to review" in ui.message


SLOW = (
    "import asyncio as _aio\n"
    "from rig.agent import review as _rv, snapshot as _snap\n"
    "async def _slow(*args, **kw):\n"
    "    await _aio.sleep(60)\n"
    "_snap.record = _slow\n"
)


def test_a_snapshot_that_takes_too_long_is_given_up(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    begin(ui, project, record)
    ui.eval(SLOW + "_rv.LIMIT = 0.2")
    turn(ui, "say hello")
    assert "hello" in text(ui)
    assert value(ui, f"{R}.points[-1].why") == "the snapshot took longer than 0.2 seconds"
    assert len(prompts(record)) == 1


def test_a_turn_that_is_cancelled_while_it_waits_sends_no_prompt(
    ui: HeadlessUI, project: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    begin(ui, project, record)
    ui.eval(SLOW + f"_rv.LIMIT = 1.0; {R}.restored.append('a.txt')")
    send(ui, "say hello")
    until(ui, lambda: state(ui) == "working")
    ui.call("agent.cancel")
    wait_for(ui, "idle")
    assert "stopped: cancelled" in text(ui)
    assert prompts(record) == []
    # The agent was not told of the file that was restored: the next prompt tells it.
    assert value(ui, f"{R}.restored") == ["a.txt"]
    ui.eval("_rv.LIMIT = 0.1")
    turn(ui, "say again")
    assert "your changes: a.txt." in prompts(record)[-1][0]["text"]
    assert value(ui, f"{R}.restored") == []
