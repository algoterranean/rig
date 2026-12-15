"""Git (WORKSPACE.md, stage W-5): what the git panel is told, the commands
that stage, discard and commit, and the side-by-side diff.  Every repository
here is made with real git in a temporary directory."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def run_git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV},
    )  # fmt: skip
    return done.stdout


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


@pytest.fixture
def trash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    where = tmp_path / "the-trash"
    monkeypatch.setenv("RIG_TRASH_DIR", str(where))
    return where


@pytest.fixture
def ui(trash: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[HeadlessUI]:
    for name, setting in GIT_ENV.items():  # the engine's git commits as the tests' does
        monkeypatch.setenv(name, setting)
    with running_engine() as path, HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


NUMBERS = "".join(f"line {n}\n" for n in range(1, 201))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    for name, text in (("a.txt", "alpha\n"), ("b.txt", "one\ntwo\nthree\nfour\nfive\n"),
                       ("c.txt", "gamma\n"), ("long.txt", NUMBERS)):  # fmt: skip
        (root / name).write_text(text)
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    return root


def add(ui: HeadlessUI, root: Path) -> None:
    ui.call("project.add", str(root))


def told(ui: HeadlessUI) -> dict[str, Any]:
    """The repository as the frontend was last told, its lists as plain pairs."""
    git = ui.model.git
    assert git is not None
    pairs = {
        name: [(row["path"], row["state"]) for row in git[name]]
        for name in ("staged", "changes", "untracked", "conflicted")
    }
    return {"branch": git["branch"], "ahead": git["ahead"], "behind": git["behind"], **pairs}


def settled(ui: HeadlessUI, **want: Any) -> dict[str, Any]:
    """Wait until the frontend has been told a repository with these lists."""

    def there() -> bool:
        ui.idle()
        return ui.model.git is not None and all(told(ui)[k] == v for k, v in want.items())

    try:
        wait_for(there)
    except AssertionError:
        raise AssertionError(f"wanted {want}, was told {ui.model.git}") from None
    return told(ui)


def answer(ui: HeadlessUI, command: str, args: list[Any], text: str) -> str:
    ui.client.notify("engine.call", command, args)
    wait_for(lambda: (ui.idle(), ui.prompt is not None)[1], f"{command} asking")
    asked = ui.prompt
    assert asked is not None
    ui.type(text)
    ui.idle()
    if ui.prompt is not None:  # a question of one letter needs no Return
        ui.keys("<return>")
    return asked


# -- what the panel is told ----------------------------------------------------------


def test_the_frontend_is_told_what_git_says(ui: HeadlessUI, repo: Path, tmp_path: Path) -> None:
    (repo / "a.txt").write_text("alpha, changed\n")
    (repo / "c.txt").write_text("gamma, staged\n")
    run_git(repo, "add", "c.txt")
    (repo / "c.txt").write_text("gamma, staged, and changed again\n")
    (repo / "new.txt").write_text("new\n")
    (repo / "b.txt").unlink()
    add(ui, repo)
    assert settled(ui, staged=[("c.txt", "modified")]) == {
        "branch": "main", "ahead": 0, "behind": 0,
        "staged": [("c.txt", "modified")],
        "changes": [("a.txt", "modified"), ("b.txt", "deleted"), ("c.txt", "modified")],
        "untracked": [("new.txt", "untracked")],
        "conflicted": [],
    }  # fmt: skip
    assert ui.model.git is not None and ui.model.git["top"] == str(repo)
    # A project that is not in a repository: told so, with nothing.
    plain = tmp_path / "plain"
    plain.mkdir()
    add(ui, plain)
    wait_for(lambda: (ui.idle(), ui.model.git is None)[1], "being told there is no repository")
    ui.call("project.switch", "repo")
    settled(ui, untracked=[("new.txt", "untracked")])


def test_ahead_and_behind_are_told_and_shown_in_the_status_bar(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    remote = tmp_path / "remote.git"
    run_git(tmp_path, "clone", "-q", "--bare", str(repo), str(remote))
    run_git(repo, "remote", "add", "origin", str(remote))
    run_git(repo, "fetch", "-q", "origin")
    run_git(repo, "branch", "-q", "--set-upstream-to=origin/main")
    (repo / "a.txt").write_text("alpha, again\n")
    run_git(repo, "commit", "-q", "-am", "second")
    add(ui, repo)
    assert settled(ui, ahead=1)["behind"] == 0
    wait_for(
        lambda: (ui.idle(), ui.model.status[0][1]["text"].endswith("main ↑1"))[1],
        "the status bar showing it",
    )


def test_a_conflict_is_told_as_one(ui: HeadlessUI, repo: Path) -> None:
    run_git(repo, "checkout", "-q", "-b", "other")
    (repo / "a.txt").write_text("theirs\n")
    run_git(repo, "commit", "-q", "-am", "theirs")
    run_git(repo, "checkout", "-q", "main")
    (repo / "a.txt").write_text("ours\n")
    run_git(repo, "commit", "-q", "-am", "ours")
    subprocess.run(
        ["git", "-C", str(repo), "merge", "other"],
        capture_output=True, env={**os.environ, **GIT_ENV}, check=False,
    )  # fmt: skip
    add(ui, repo)
    assert settled(ui, conflicted=[("a.txt", "conflicted")])["staged"] == []


# -- staging, discarding, committing ---------------------------------------------------


def test_staging_and_unstaging(ui: HeadlessUI, repo: Path) -> None:
    (repo / "a.txt").write_text("alpha, changed\n")
    (repo / "new.txt").write_text("new\n")
    add(ui, repo)
    settled(ui, changes=[("a.txt", "modified")])
    ui.call("git.stage", "a.txt")
    assert ui.message == "Staged a.txt"
    settled(ui, staged=[("a.txt", "modified")], changes=[])
    ui.call("git.unstage", "a.txt")
    settled(ui, staged=[], changes=[("a.txt", "modified")])
    ui.call("git.stage_all")
    settled(ui, staged=[("a.txt", "modified"), ("new.txt", "added")], untracked=[])
    ui.call("git.unstage_all")
    settled(ui, staged=[], untracked=[("new.txt", "untracked")])
    # By name, with no path: the buffer's file.  A full path is taken too.
    ui.open(repo / "a.txt")
    ui.call("git.stage")
    settled(ui, staged=[("a.txt", "modified")])
    ui.call("git.stage", str(repo / "new.txt"))
    settled(ui, staged=[("a.txt", "modified"), ("new.txt", "added")])
    ui.call("git.stage", "no-such-file.txt")
    assert ui.message.startswith("git: ")


def test_discarding_asks_first(ui: HeadlessUI, repo: Path, trash: Path) -> None:
    (repo / "a.txt").write_text("alpha, changed\n")
    (repo / "new.txt").write_text("new\n")
    add(ui, repo)
    ui.open(repo / "a.txt")
    settled(ui, changes=[("a.txt", "modified")])
    asked = answer(ui, "git.discard", ["a.txt"], "n")
    assert asked == "Discard the changes to a.txt? They cannot be got back. (y or n) "
    assert (repo / "a.txt").read_text() == "alpha, changed\n" and "Nothing" in ui.message
    answer(ui, "git.discard", ["a.txt"], "y")
    assert (repo / "a.txt").read_text() == "alpha\n"
    # The buffer that was showing the file shows what the file is now.
    assert value(ui, "(ed.buffers.get('a.txt').text, ed.buffers.get('a.txt').modified)") == (
        "alpha\n", False,
    )  # fmt: skip
    settled(ui, changes=[])
    # A file git has never seen goes to the trash.
    asked = answer(ui, "git.discard", ["new.txt"], "y")
    assert asked == "Move new.txt to the trash? (y or n) "
    assert not (repo / "new.txt").exists() and (trash / "new.txt").read_text() == "new\n"
    settled(ui, untracked=[])
    ui.call("git.discard", "c.txt")
    assert ui.message == "c.txt has no changes to discard"


def test_committing(ui: HeadlessUI, repo: Path) -> None:
    add(ui, repo)
    ui.call("git.commit", "nothing to commit")
    assert ui.message == "Nothing is staged"
    (repo / "a.txt").write_text("alpha, changed\n")
    (repo / "c.txt").write_text("gamma, changed\n")
    ui.call("git.stage", "a.txt")
    settled(ui, staged=[("a.txt", "modified")])
    ui.call("git.commit", "Change alpha\n\nWith a body.")
    assert ui.message == "Committed: Change alpha"
    assert run_git(repo, "log", "-1", "--format=%B").strip() == "Change alpha\n\nWith a body."
    assert run_git(repo, "show", "--stat", "--format=", "HEAD").split()[0] == "a.txt"
    settled(ui, staged=[], changes=[("c.txt", "modified")])  # what was not staged is still there
    # Asked for when none is given.
    ui.call("git.stage", "c.txt")
    ui.client.notify("engine.call", "git.commit", [])
    wait_for(lambda: (ui.idle(), ui.prompt is not None)[1], "the message being asked for")
    assert (ui.prompt or "").startswith("Commit message (C-Return commits): ")
    ui.type("Change gamma")
    ui.keys("C-<return>")
    wait_for(lambda: run_git(repo, "log", "-1", "--format=%s").strip() == "Change gamma")
    settled(ui, staged=[], changes=[])


# -- the diff ----------------------------------------------------------------------------


def marks(ui: HeadlessUI, which: str) -> list[tuple[int, str]]:
    """(line, face) of every marked line of a side of the diff."""
    return value(
        ui,
        f"sorted((s.buffer.line_offset(s.start)[0] if hasattr(s, 'buffer') else "
        f"_f.diff.{which}_buffer.line_offset(s.start)[0], s.props['line']['face']) "
        f"for s in _f.diff.{which}_buffer.layer(_f.diff.layer) if 'line' in s.props)",
    )


def windows(ui: HeadlessUI) -> list[str]:
    return value(ui, "[w.buffer.name for w in _f.windows()]")


def test_a_diff_is_two_windows_with_what_differs_marked(ui: HeadlessUI, repo: Path) -> None:
    (repo / "b.txt").write_text("one\nTWO\nthree\nfive\nsix\nseven\n")
    add(ui, repo)
    ui.open(repo / "a.txt")
    ui.call("git.diff", "b.txt")
    assert windows(ui) == [
        "*b.txt (staged)*",
        "b.txt",
    ]  # what git has at the left, the file at the right
    assert ui.message == "b.txt: staged ↔ file. 3 changes."
    assert value(ui, "(_f.diff.old.buffer.text, _f.diff.old.buffer.read_only)") == (
        "one\ntwo\nthree\nfour\nfive\n", True,
    )  # fmt: skip
    assert value(ui, "(_f.focus is _f.diff.new, _f.diff.new.buffer.read_only)") == (True, False)
    # The marks are the lines `git diff` reports: 2 changed, 4 removed, 5 and 6 added.
    assert marks(ui, "old") == [(2, "diff-changed"), (4, "diff-removed")]
    assert marks(ui, "new") == [(2, "diff-changed"), (5, "diff-added"), (6, "diff-added")]
    hunks = [
        line for line in run_git(repo, "diff", "-U0", "b.txt").splitlines() if line[:2] == "@@"
    ]
    assert [h.split(" ")[1:3] for h in hunks] == [["-2", "+2"], ["-4", "+3,0"], ["-5,0", "+5,2"]]
    # The old version is no tab of the project's, nor a row in the sidebar:
    # it is a tab of the window that shows it, for as long as it does.  That
    # window was split off the other, so b.txt is its one other tab.
    assert value(ui, "[[b.name for b in w.tabs] for w in _f.windows()]") == [
        ["b.txt", "*b.txt (staged)*"], ["a.txt", "b.txt"],
    ]  # fmt: skip
    assert all("staged" not in b["name"] for w in ui.model.workspaces for b in w["buffers"])
    # The frontend is given a face for the whole row of a marked line.
    right = ui.model.view(value(ui, "_f.diff.new.id"))
    assert "face" in right.lines[1][0] and "face" not in right.lines[0][0]


def test_the_marks_follow_the_text(ui: HeadlessUI, repo: Path) -> None:
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\n")
    add(ui, repo)
    ui.call("git.diff", "b.txt")
    assert marks(ui, "new") == [(2, "diff-changed")]
    ui.eval("_b = _f.diff.new.buffer; _b.replace(_b.line_start(2), _b.line_end(2), 'two')")
    wait_for(lambda: marks(ui, "new") == [], "the marks going")
    ui.eval("_b.insert(len(_b), 'six\\n')")
    wait_for(lambda: marks(ui, "new") == [(6, "diff-added")], "the new line being marked")


def test_taking_a_block_puts_back_what_git_has(ui: HeadlessUI, repo: Path) -> None:
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\nsix\n")
    add(ui, repo)
    ui.call("git.diff", "b.txt")
    # Git's side is read-only: nothing is given to it, and it takes nothing.
    ui.call("diff.give")
    assert ui.message == "The other side cannot be changed: *b.txt (staged)* is read-only"
    ui.call("diff.take")  # at the first change, in the file's window
    assert value(ui, "_f.diff.new_buffer.text") == "one\ntwo\nthree\nfour\nfive\nsix\n"
    assert marks(ui, "new") == [(6, "diff-added")] and ui.message == "Took the block. 1 left."
    ui.call("undo")
    assert value(ui, "_f.diff.new_buffer.text") == "one\nTWO\nthree\nfour\nfive\nsix\n"
    ui.eval("_f.focus_view(_f.diff.old)")
    ui.call("diff.take")
    assert ui.message == "This side cannot be changed: *b.txt (staged)* is read-only"


def test_stepping_between_changes(ui: HeadlessUI, repo: Path) -> None:
    lines = NUMBERS.split("\n")
    lines[9], lines[99] = "line ten", "line one hundred"
    del lines[149]
    (repo / "long.txt").write_text("\n".join(lines))
    add(ui, repo)
    ui.call("git.diff", "long.txt")
    line = "_f.focus.buffer.line_offset(_f.focus.cursor.pos)[0]"
    assert value(ui, line) == 10  # it opens at the first
    ui.keys("C-c", "g", "n")
    assert (value(ui, line), ui.message) == (100, "Change 2 of 3")
    ui.keys("C-c", "g", "n")
    assert value(ui, line) == 150
    ui.keys("C-c", "g", "n")
    assert ui.message == "No more changes that way"
    ui.keys("C-c", "g", "p")
    assert (value(ui, line), ui.message) == (100, "Change 2 of 3")
    # From the old side too, where the lines are numbered as they were.
    ui.eval("_f.focus_view(_f.diff.old)")
    ui.call("diff.next_change")
    assert value(ui, "_f.focus is _f.diff.old") and value(ui, line) == 150


def test_scrolling_one_side_brings_the_other_along(ui: HeadlessUI, repo: Path) -> None:
    lines = NUMBERS.split("\n")
    lines[4:4] = [f"extra {n}" for n in range(1, 21)]  # twenty lines the old side lacks
    (repo / "long.txt").write_text("\n".join(lines))
    add(ui, repo)
    ui.call("git.diff", "long.txt")
    ui.eval("_d = _f.diff")
    assert value(ui, "[_d.matching_line(1, n) for n in (3, 5, 24, 25, 125)]") == [3, 5, 5, 5, 105]
    assert value(ui, "[_d.matching_line(0, n) for n in (3, 5, 105)]") == [3, 25, 125]
    time.sleep(0.35)  # past the moment in which a side is taken to be following
    # The user scrolls the file's side so that line 125 is at its top.
    ui.client.notify("view.viewport", value(ui, "_d.new.id"), 125, 136, 12)
    wait_for(
        lambda: (ui.idle(), value(ui, "_d.old.viewport[0]") == 105)[1], "the old side following"
    )
    # That the old side moved is not taken for the user scrolling it.
    assert value(ui, "_d.new.viewport[0]") == 125


def test_a_staged_diff_is_the_last_commit_against_the_index(ui: HeadlessUI, repo: Path) -> None:
    (repo / "b.txt").write_text("one\ntwo\nthree\nfour\nFIVE\n")
    run_git(repo, "add", "b.txt")
    (repo / "b.txt").write_text("one\ntwo\nthree\nfour\nFIVE\nand not staged\n")
    add(ui, repo)
    ui.call("git.diff", "b.txt", True)
    assert windows(ui) == ["*b.txt (last commit)*", "*b.txt (staged)*"]
    assert value(ui, "_f.diff.new.buffer.text") == "one\ntwo\nthree\nfour\nFIVE\n"
    assert value(ui, "_f.diff.new.buffer.read_only") is True
    assert marks(ui, "new") == [(5, "diff-changed")]
    # Another diff takes its place: the first one's buffers and window go.
    ui.call("git.diff", "b.txt")
    assert windows(ui) == ["*b.txt (staged)*", "b.txt"]
    assert marks(ui, "new") == [(6, "diff-added")]
    assert value(ui, "ed.buffers.get('*b.txt (last commit)*')") is None


def test_closing_either_window_ends_the_diff(ui: HeadlessUI, repo: Path) -> None:
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\n")
    add(ui, repo)
    ui.open(repo / "a.txt")
    ui.call("git.diff", "b.txt")
    ui.keys("C-x", "0")  # the file's window
    assert value(ui, "_f.diff") is None
    assert value(ui, "ed.buffers.get('*b.txt (staged)*')") is None
    assert (
        value(
            ui,
            "[s for l in ed.buffers.get('b.txt').layers for s in l if l.name.startswith('diff')]",
        )
        == []
    )
    ui.call("git.diff", "b.txt")
    ui.eval("_f.focus_view(_f.diff.old)")
    ui.keys("C-x", "0")  # the old side's
    assert value(ui, "_f.diff") is None and windows(ui)[-1] == "b.txt"
    assert (
        value(
            ui,
            "[s for l in ed.buffers.get('b.txt').layers for s in l if l.name.startswith('diff')]",
        )
        == []
    )
    # The command made for it leaves the file's window as it was.
    ui.open(repo / "a.txt")
    ui.open(repo / "b.txt")
    before = len(windows(ui))
    tabs = value(ui, "[b.name for b in _f.window.tabs]")
    ui.call("git.diff", "b.txt")
    assert len(windows(ui)) == before + 1
    ui.keys("C-c", "g", "q")
    assert value(ui, "_f.diff") is None and len(windows(ui)) == before
    assert value(ui, "(_f.window.buffer.name, [b.name for b in _f.window.tabs])") == (
        "b.txt", tabs,
    )  # fmt: skip
    assert "a.txt" in tabs
    # With no diff, the command goes by the marks in the gutter, and a.txt has none.
    ui.open(repo / "a.txt")
    ui.call("diff.next_change")
    assert ui.message == "No diff is on show, and no changes are marked in this buffer"


def test_what_cannot_be_compared(ui: HeadlessUI, repo: Path, tmp_path: Path) -> None:
    (repo / "new.txt").write_text("new\n")
    add(ui, repo)
    ui.call("git.diff", "new.txt")  # nothing to compare it with: just shown
    assert windows(ui) == ["new.txt"] and "nothing to compare" in ui.message
    ui.call("git.diff", "a.txt")
    assert ui.message == "a.txt: staged ↔ file. The two are the same."
    ui.call("diff.close")
    outside = tmp_path / "outside.txt"
    outside.write_text("x\n")
    ui.call("git.diff", str(outside))
    assert "is not in a git repository" in ui.message  # its own directory is asked about


# -- faults found in review ----------------------------------------------------------------


def test_a_name_is_that_file_and_not_a_pattern(ui: HeadlessUI, repo: Path) -> None:
    (repo / "*.txt").write_text("star\n")
    run_git(repo, "add", "--", ":(literal)*.txt")
    run_git(repo, "commit", "-q", "-m", "a file with a star for a name")
    (repo / "*.txt").write_text("star, changed\n")
    (repo / "a.txt").write_text("alpha, changed\n")
    add(ui, repo)
    settled(ui, changes=[("*.txt", "modified"), ("a.txt", "modified")])
    ui.call("git.stage", "*.txt")
    settled(ui, staged=[("*.txt", "modified")], changes=[("a.txt", "modified")])
    ui.call("git.unstage", "*.txt")
    settled(ui, staged=[])
    answer(ui, "git.discard", ["*.txt"], "y")
    assert (repo / "*.txt").read_text() == "star\n"
    assert (repo / "a.txt").read_text() == "alpha, changed\n"  # asked about one file: one file


def test_unstaging_a_rename_unstages_both_its_names(ui: HeadlessUI, repo: Path) -> None:
    run_git(repo, "mv", "a.txt", "renamed.txt")
    add(ui, repo)
    settled(ui, staged=[("renamed.txt", "renamed")])
    ui.call("git.unstage", "renamed.txt")
    settled(ui, staged=[], changes=[("a.txt", "deleted")], untracked=[("renamed.txt", "untracked")])
    assert run_git(repo, "diff", "--cached", "--name-only") == ""  # nothing left to commit


def test_line_endings_alone_are_not_a_difference(ui: HeadlessUI, repo: Path) -> None:
    run_git(repo, "config", "core.autocrlf", "false")
    (repo / "dos.txt").write_bytes(b"one\r\ntwo\r\nthree\r\n")
    run_git(repo, "add", "dos.txt")
    run_git(repo, "commit", "-q", "-m", "a file with CRLF line endings")
    (repo / "dos.txt").write_bytes(b"one\r\nTWO\r\nthree\r\n")
    add(ui, repo)
    ui.call("git.diff", "dos.txt")
    assert marks(ui, "old") == [(2, "diff-changed")] and marks(ui, "new") == [(2, "diff-changed")]
    assert value(ui, "_f.diff.old_buffer.text") == "one\ntwo\nthree\n"


def test_an_open_diff_does_not_go_on_comparing(ui: HeadlessUI, repo: Path) -> None:
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\n")
    add(ui, repo)
    ui.call("git.diff", "b.txt")
    ui.eval(
        "_n = [0]\n_d = _f.diff\n_real = _d.compute\n"
        "def _counting():\n    _n[0] += 1\n    _real()\n_d.compute = _counting\n"
        "import rig.diff as _dm\n_dm.RECOMPUTE_AFTER = 0.1"  # this engine is the test's own
    )
    time.sleep(0.5)  # longer than it waits after an edit, as it was when the marks were made
    assert value(ui, "_n[0]") == 0  # its own marks are not an edit
    ui.type("x")
    wait_for(lambda: value(ui, "_n[0]") == 1, "comparing after an edit")
    time.sleep(0.3)  # three times what it waits now
    assert value(ui, "_n[0]") == 1


def test_a_diff_is_not_put_away_with_its_project(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / "o.txt").write_text("o\n")
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\n")
    add(ui, repo)
    ui.call("git.diff", "b.txt")
    assert len(windows(ui)) == 2
    add(ui, other)  # which shows it
    assert value(ui, "(_f.diff, ed.buffers.get('*b.txt (staged)*'))") == (None, None)
    ui.call("project.switch", "repo")
    assert windows(ui) == ["b.txt"]  # no window left over from the diff


def test_a_frame_that_goes_takes_its_diff_and_leaves_anothers_alone(
    ui: HeadlessUI, repo: Path
) -> None:
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\n")
    add(ui, repo)
    ui.call("git.diff", "b.txt")
    second = value(ui, "ed.buffers.get('b.txt')._listeners and 0")  # the buffer is shared
    assert second == 0
    ui.eval(
        # The second frame's frontend acknowledges nothing: it is not waited two seconds for.
        "import rig.window as _w\n_w.STALL_SECONDS = 0.05\n"
        "from rig import diff as _dm\n_b = ed.buffers.get('b.txt')\n"
        "class _Conn:\n    closed = False\n    def notify(self, *a): pass\n"
        "from rig.window import Frame as _Frame\n"
        "_g = _Frame(ed.frames[next(iter(ed.frames))].editor, _Conn(), ['panels', 'workbench'])\n"
        "_g.window.show(_b)\n_left = _g.split(_g.window, 'h', focus=False)\n"
        "_old = ed.buffers.new('*theirs*', 'one\\ntwo\\nthree\\nfour\\nfive\\n')\n_left.show(_old)\n"
        "_g.diff = _dm.Diff(_g, _left, _g.window, title='t', temporary=[_old])\n_gd = _g.diff"
    )
    # Two frames comparing one file: each has marks of its own on it.
    assert value(ui, "_gd.layer != _f.diff.layer") is True
    assert value(ui, "[len(list(_b.layer(d.layer))) for d in (_f.diff, _gd)]") == [1, 1]
    ui.eval("_g.delete()")
    assert value(ui, "(_gd.ended, _gd._changed in _b._listeners)") == (True, False)
    assert value(ui, "ed.buffers.get('*theirs*')") is None
    assert marks(ui, "new") == [(2, "diff-changed")]  # the first frame's are untouched
    assert value(ui, "len(list(_b.layer(_gd.layer)))") == 0


def test_a_command_about_the_buffers_file_is_about_its_repository(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    elsewhere = (tmp_path / "elsewhere").resolve()
    elsewhere.mkdir()
    (elsewhere / "e.txt").write_text("e\n")
    run_git(elsewhere, "init", "-q", "-b", "main")
    run_git(elsewhere, "add", ".")
    run_git(elsewhere, "commit", "-q", "-m", "first")
    (elsewhere / "e.txt").write_text("e, changed\n")
    add(ui, repo)
    # A file of another repository, opened while working in this project.
    ui.eval(f"_f.window.show(ed.buffers.visit({str(elsewhere / 'e.txt')!r}))")
    assert value(ui, "(_f.workspace.name, ed.buffer.name)") == ("repo", "e.txt")
    ui.call("git.stage")
    assert ui.message == "Staged e.txt"
    assert run_git(elsewhere, "diff", "--cached", "--name-only").split() == ["e.txt"]
    ui.call("git.diff", "", True)
    assert windows(ui) == ["*e.txt (last commit)*", "*e.txt (staged)*"]


def test_the_frontend_is_told_where_head_is(ui: HeadlessUI, repo: Path) -> None:
    add(ui, repo)
    settled(ui, staged=[])
    assert ui.model.git is not None
    before = ui.model.git["head"]
    assert before == run_git(repo, "rev-parse", "HEAD").strip()
    (repo / "a.txt").write_text("alpha, changed\n")
    ui.call("git.stage", "a.txt")
    settled(ui, staged=[("a.txt", "modified")])
    assert ui.model.git["head"] == before  # staging is not committing
    ui.call("git.commit", "second")
    wait_for(lambda: (ui.idle(), (ui.model.git or {}).get("head") != before)[1], "HEAD moving")


def test_git_is_not_left_running_when_reading_a_version_is_given_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import stat

    from rig import git

    # A git that says where it is and then never finishes.
    fake = tmp_path / "bin" / "git"
    fake.parent.mkdir()
    pid_file = tmp_path / "pid"
    fake.write_text(f"#!/bin/sh\necho $$ > {pid_file}\nexec sleep 60\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")

    def running() -> bool:
        try:
            os.kill(int(pid_file.read_text()), 0)
        except ProcessLookupError:
            return False
        return True

    async def cancelled() -> None:
        task = asyncio.ensure_future(git.show(tmp_path, ":x"))
        while not pid_file.exists() or not pid_file.read_text().strip():
            await asyncio.sleep(0.01)
        assert running()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancelled())
    assert not running()
    pid_file.unlink()
    monkeypatch.setattr(git, "_TIMEOUT", 0.3)
    assert asyncio.run(git.show(tmp_path, ":x")) is None  # timed out
    assert not running()


def test_a_buffers_tab_and_its_row_in_the_sidebar_say_what_git_says_of_its_file(
    ui: HeadlessUI, repo: Path
) -> None:
    (repo / "a.txt").write_text("alpha, changed\n")
    (repo / "new.txt").write_text("new\n")
    (repo / "c.txt").write_text("gamma, staged\n")
    run_git(repo, "add", "c.txt")
    add(ui, repo)
    for name in ("a.txt", "b.txt", "c.txt", "new.txt"):
        ui.open(repo / name)

    def states() -> tuple[dict[str, Any], dict[str, Any]]:
        ui.idle()
        project = next(w for w in ui.model.workspaces if w["name"] == "repo")
        rows = {b["name"]: b.get("git") for b in project["buffers"]}
        tabs = {t["title"]: t.get("git") for t in ui.view.info["tabs"]}
        return rows, tabs

    want = {"a.txt": "modified", "b.txt": None, "c.txt": "staged", "new.txt": "untracked"}
    wait_for(lambda: states()[0] == want, "git's answer reaching the sidebar")
    assert states()[1] == want  # the tab says the same as the row
    # It follows what happens: saved with a change, then that change discarded.
    ui.open(repo / "b.txt")
    ui.type("x")
    assert states()[0]["b.txt"] is None  # not saved: git has nothing to say of it yet
    ui.keys("C-x", "C-s")
    wait_for(lambda: states() == ({**want, "b.txt": "modified"},) * 2, "the save being seen")
    answer(ui, "git.discard", ["b.txt"], "y")
    wait_for(lambda: states() == (want, want), "the discard being seen")


# -- the log, the stashes and the folds (ALG-13) --------------------------------------


def detailed(ui: HeadlessUI, ready: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """Wait until the frontend has been told a repository that READY accepts."""

    def there() -> bool:
        ui.idle()
        return ui.model.git is not None and ready(ui.model.git)

    try:
        wait_for(there)
    except AssertionError:
        raise AssertionError(f"was told {ui.model.git}") from None
    assert ui.model.git is not None
    return ui.model.git


def test_parsing_a_log_sorts_the_refs_and_names_their_kinds() -> None:
    from rig import git

    log = (
        "abc1234\x1fHEAD -> refs/heads/main, tag: refs/tags/v1, refs/remotes/origin/main, "
        "refs/remotes/origin/HEAD, refs/heads/other\x1fThe subject, with a comma\x1e\n"
        "def5678\x1f\x1fAn older one\x1e\n"
        "0123abc\x1fHEAD, refs/remotes/fork/topic\x1fDetached there\x1e\n"
    )
    commits = git.parse_log(log, "main", frozenset({"origin/main"}))
    assert [(c.hash, c.subject) for c in commits] == [
        ("abc1234", "The subject, with a comma"),
        ("def5678", "An older one"),
        ("0123abc", "Detached there"),
    ]
    assert commits[0].refs == [
        ("main", "current"), ("other", "local"), ("origin/main", "remote-head"), ("v1", "tag"),
    ]  # fmt: skip
    assert commits[1].refs == [] and commits[2].refs == [("fork/topic", "remote")]


def test_the_frontend_is_told_the_recent_commits_with_their_refs(
    ui: HeadlessUI, repo: Path
) -> None:
    for number in range(2, 5):
        (repo / "a.txt").write_text(f"alpha {number}\n")
        run_git(repo, "commit", "-q", "-am", f"commit {number}")
    run_git(repo, "branch", "side", "HEAD~1")
    run_git(repo, "tag", "v1", "HEAD~2")
    add(ui, repo)
    git = detailed(ui, lambda g: len(g["recent"]) == 4)
    assert [c["subject"] for c in git["recent"]] == ["commit 4", "commit 3", "commit 2", "first"]
    assert git["head_subject"] == "commit 4" and git["upstream_subject"] is None
    assert [c["refs"] for c in git["recent"]] == [
        [{"name": "main", "kind": "current"}],
        [{"name": "side", "kind": "local"}],
        [{"name": "v1", "kind": "tag"}],
        [],
    ]
    assert all(
        len(c["hash"]) >= 7 and git["head"].startswith(c["hash"][:7]) for c in git["recent"][:1]
    )
    assert git["stashes"] == [] and git["unpulled"] == [] and git["unpushed"] == []
    # The option says how many are listed, and takes effect without a restart.
    ui.eval("ed.options.git_recent_commits = 2")
    git = detailed(ui, lambda g: len(g["recent"]) == 2)
    assert [c["subject"] for c in git["recent"]] == ["commit 4", "commit 3"]
    ui.eval("ed.options.git_recent_commits = 0")
    assert detailed(ui, lambda g: g["recent"] == [])["head_subject"] == "commit 4"


def test_the_frontend_is_told_what_is_unpulled_unpushed_and_stashed(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    other = tmp_path / "other"
    run_git(tmp_path, "clone", "-q", str(repo), str(other))
    (repo / "a.txt").write_text("alpha, upstream\n")
    run_git(repo, "commit", "-q", "-am", "theirs")
    (other / "c.txt").write_text("gamma, here\n")
    run_git(other, "commit", "-q", "-am", "mine")
    run_git(other, "fetch", "-q")
    (other / "b.txt").write_text("put away\n")
    run_git(other, "stash", "push", "-q", "-m", "for later")
    add(ui, other)
    git = detailed(ui, lambda g: len(g["stashes"]) == 1 and len(g["unpulled"]) == 1)
    assert [c["subject"] for c in git["unpulled"]] == ["theirs"]
    assert [c["subject"] for c in git["unpushed"]] == ["mine"]
    assert git["unpulled"][0]["refs"] == [{"name": "origin/main", "kind": "remote-head"}]
    assert git["head_subject"] == "mine" and git["upstream_subject"] == "theirs"
    assert git["stashes"] == [{"ref": "stash@{0}", "subject": "On main: for later"}]


def test_a_repository_with_no_commit_yet_has_no_log(ui: HeadlessUI, tmp_path: Path) -> None:
    root = (tmp_path / "fresh").resolve()
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    (root / "new.txt").write_text("new\n")
    add(ui, root)
    settled(ui, untracked=[("new.txt", "untracked")])
    git = ui.model.git
    assert git is not None
    assert git["recent"] == [] and git["head_subject"] is None and git["head"] is None


def test_showing_a_commit_puts_what_git_shows_in_a_buffer(ui: HeadlessUI, repo: Path) -> None:
    (repo / "a.txt").write_text("alpha, changed\n")
    run_git(repo, "commit", "-q", "-am", "second, the one to show")
    add(ui, repo)
    git = detailed(ui, lambda g: len(g["recent"]) == 2)
    shown = git["recent"][0]["hash"]
    ui.call("git.show_commit", shown)
    assert value(ui, "ed.buffer.name") == f"*commit {shown}*"
    text = ui.client.eval("ed.buffer.text")
    assert "second, the one to show" in text and "+alpha, changed" in text and "-alpha" in text
    assert value(ui, "(ed.buffer.read_only, ed.buffer.modified, _f.focus.cursor.pos)") == (
        True,
        False,
        0,
    )
    # Shown again, it is the same buffer; and a stash is shown as a commit is.
    ui.call("git.show_commit", shown)
    assert value(ui, "len([b for b in ed.buffers if b.name.startswith('*commit')])") == 1
    (repo / "b.txt").write_text("put away\n")
    run_git(repo, "stash", "push", "-q")
    ui.call("git.show_commit", "stash@{0}")
    assert "+put away" in ui.client.eval("ed.buffer.text")


def test_the_same_stash_of_two_repositories_is_two_buffers(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    other = tmp_path / "elsewhere" / "repo"  # the same name, in another place
    other.parent.mkdir()
    run_git(tmp_path, "clone", "-q", str(repo), str(other))
    for root, text in ((repo, "here"), (other, "there")):
        (root / "a.txt").write_text(text + "\n")
        run_git(root, "stash", "push", "-q")
    add(ui, repo)
    settled(ui, staged=[])
    ui.call("git.show_commit", "stash@{0}")
    first = value(ui, "ed.buffer.name")
    add(ui, other)
    settled(ui, staged=[])
    ui.call("git.show_commit", "stash@{0}")
    second = value(ui, "ed.buffer.name")
    assert first == "*commit stash@{0}*" and second == "*commit stash@{0} (repo)*"
    assert "+here" in ui.client.eval(f"ed.buffers.get({first!r}).text")
    assert "+there" in ui.client.eval(f"ed.buffers.get({second!r}).text")
    # Shown again, each is found again and no third is made.
    ui.call("git.show_commit", "stash@{0}")
    assert value(ui, "ed.buffer.name") == second
    assert value(ui, "len([b for b in ed.buffers if b.name.startswith('*commit')])") == 2
    # With the first one's buffer gone, the second is still found under its own name.
    ui.eval(f"ed.buffers.kill(ed.buffers.get({first!r}))")
    ui.call("git.show_commit", "stash@{0}")
    assert value(ui, "[b.name for b in ed.buffers if b.name.startswith('*commit')]") == [second]


@pytest.mark.parametrize(
    "given", ["--output=/tmp/x", "HEAD", "main", "-p", "abc", "stash@{0}; ls", "0000000 --all"]
)
def test_only_a_hash_or_a_stash_is_shown(ui: HeadlessUI, repo: Path, given: str) -> None:
    add(ui, repo)
    settled(ui, staged=[])
    ui.call("git.show_commit", given)
    assert ui.message == f"Not a commit's hash, nor a stash: {given}"
    assert value(ui, "[b.name for b in ed.buffers if b.name.startswith('*commit')]") == []


def test_the_folded_sections_are_kept_and_told_to_frontends(ui: HeadlessUI, repo: Path) -> None:
    add(ui, repo)
    settled(ui, staged=[])
    current = next(w for w in ui.model.workspaces if w["current"])
    assert current["git_folded"] == []
    ui.client.notify("ui.git_folded", current["id"], ["recent", "stashes", "not a section", 7])
    wait_for(
        lambda: (
            (ui.idle(), next(w for w in ui.model.workspaces if w["current"])["git_folded"])[1] != []
        )
    )
    assert next(w for w in ui.model.workspaces if w["current"])["git_folded"] == [
        "recent",
        "stashes",
    ]


def test_the_keyboard_is_given_to_the_git_panel(ui: HeadlessUI, repo: Path) -> None:
    add(ui, repo)
    # The branch in the status bar is a way there too.
    wait_for(lambda: (ui.idle(), len(ui.model.status[0]) > 1)[1], "the branch in the status bar")
    assert ui.model.status[0][1]["command"] == "view.focus_git"
    ui.eval("from rig import workbench\nworkbench.set_region(_f, 'details', False)")
    ui.keys("C-c", "g", "g")
    assert value(ui, "_f.regions['details']['shown']") is True


# -- a hunk at a time (ALG-37) -----------------------------------------------------------

TWO_HUNKS = """\
diff --git a/long.txt b/long.txt
index 1111111..2222222 100644
--- a/long.txt
+++ b/long.txt
@@ -2,7 +2,7 @@ line 1
 line 2
 line 3
 line 4
-line 5
+line five
 line 6
 line 7
 line 8
@@ -147,4 +147,5 @@ def where():
 line 147
 line 148
 line 149
+line 149 and a half
 line 150
"""


def test_a_diff_is_read_into_its_hunks() -> None:
    from rig import git

    found = git.parse_diff(TWO_HUNKS)
    assert found.header == TWO_HUNKS.split("\n")[:4]
    assert [h.ranges for h in found.hunks] == ["@@ -2,7 +2,7 @@", "@@ -147,4 +147,5 @@"]
    first, second = found.hunks
    assert (first.old_start, first.old_count, first.new_start, first.new_count) == (2, 7, 2, 7)
    assert (second.context, second.lines[3]) == ("def where():", "+line 149 and a half")
    assert found.named("@@ -147,4 +147,5 @@") is second and found.named("@@ -1 +1 @@") is None
    # By line: of the new version, or of the old one.
    assert found.at(5) is first and found.at(151) is second and found.at(151, old=True) is None
    assert found.at(100) is None
    described = second.describe()
    assert described["ranges"] == "@@ -147,4 +147,5 @@" and described["more"] == 0
    assert described["lines"][0] == " line 147"


def test_the_patch_of_one_hunk_is_the_files_header_and_that_hunk() -> None:
    from rig import git

    found = git.parse_diff(TWO_HUNKS)
    lines = TWO_HUNKS.split("\n")
    assert git.hunk_patch(found, found.hunks[1]) == "\n".join(lines[:4] + lines[13:])
    assert git.hunk_patch(found, found.hunks[0]) == "\n".join(lines[:13]) + "\n"


def test_a_hunk_at_the_end_of_a_file_with_no_newline_keeps_gits_note_of_it() -> None:
    from rig import git

    text = (
        "diff --git a/n.txt b/n.txt\n--- a/n.txt\n+++ b/n.txt\n"
        "@@ -1,2 +1,2 @@\n-one\n+ONE\n two\n"
        "@@ -8,2 +8,2 @@\n seven\n-eight\n\\ No newline at end of file\n"
        "+EIGHT\n\\ No newline at end of file\n"
    )
    found = git.parse_diff(text)
    assert [len(h.lines) for h in found.hunks] == [3, 5]
    assert git.hunk_patch(found, found.hunks[1]).endswith(
        " seven\n-eight\n\\ No newline at end of file\n+EIGHT\n\\ No newline at end of file\n"
    )
    # Where only the old version lacked the newline, the note is in the middle.
    text = "--- a/n\n+++ b/n\n@@ -1 +1 @@\n-a\n\\ No newline at end of file\n+a\n"
    assert git.parse_diff(text).hunks[0].lines == ["-a", "\\ No newline at end of file", "+a"]


def test_what_is_not_one_files_hunks_has_none() -> None:
    from rig import git

    # An empty line of context written as an empty line (diff.suppressBlankEmpty).
    text = "--- a/e\n+++ b/e\n@@ -1,3 +1,3 @@\n one\n\n-three\n+THREE\n"
    assert [h.lines for h in git.parse_diff(text).hunks] == [[" one", "", "-three", "+THREE"]]
    # Carriage returns are the file's, and stay.
    text = "--- a/e\n+++ b/e\n@@ -1 +1 @@\n-one\r\n+ONE\r\n"
    assert git.parse_diff(text).hunks[0].lines == ["-one\r", "+ONE\r"]
    two = "diff --git a/x b/x\ndeleted file mode 100644\ndiff --git a/x b/x\nnew file mode 120000\n"
    assert git.parse_diff(two + "@@ -0,0 +1 @@\n+y\n").hunks == []
    assert git.parse_diff("diff --git a/i b/i\nBinary files a/i and b/i differ\n").hunks == []
    assert git.parse_diff("").hunks == []


def two_changes(repo: Path) -> None:
    lines = NUMBERS.split("\n")
    lines[4], lines[149] = "line five", "line one hundred and fifty"
    (repo / "long.txt").write_text("\n".join(lines))


def unfolded(ui: HeadlessUI, section: str, path: str) -> list[dict[str, Any]] | None:
    """The hunks the frontend was told of a file, or None if it was told none."""
    ui.idle()
    git = ui.model.git
    rows = git[section] if git is not None else []
    return next((row.get("hunks") for row in rows if row["path"] == path), None)


def test_an_unfolded_file_is_told_with_its_hunks(ui: HeadlessUI, repo: Path) -> None:
    two_changes(repo)
    add(ui, repo)
    settled(ui, changes=[("long.txt", "modified")])
    assert unfolded(ui, "changes", "long.txt") is None
    current = next(w for w in ui.model.workspaces if w["current"])["id"]
    ui.client.notify("ui.git_unfolded", current, [["changes", "long.txt"], ["nowhere", "x"]])
    wait_for(lambda: unfolded(ui, "changes", "long.txt") is not None, "the hunks being told")
    hunks = unfolded(ui, "changes", "long.txt")
    assert hunks is not None
    assert [h["ranges"] for h in hunks] == ["@@ -2,7 +2,7 @@", "@@ -147,7 +147,7 @@"]
    assert "-line 5" in hunks[0]["lines"] and "+line five" in hunks[0]["lines"]
    # The hunks follow the file from section to section only when asked for there.
    ui.call("git.stage_hunk", "long.txt", "@@ -147,7 +147,7 @@")
    assert ui.message == "Staged lines 147 to 153 of long.txt"
    settled(ui, staged=[("long.txt", "modified")], changes=[("long.txt", "modified")])
    wait_for(lambda: len(unfolded(ui, "changes", "long.txt") or []) == 1, "one hunk being left")
    assert unfolded(ui, "staged", "long.txt") is None
    assert "+line one hundred and fifty" in run_git(repo, "diff", "--cached")
    assert "line five" not in run_git(repo, "diff", "--cached")
    # Folded again; and a file with no changes left is folded by the engine.
    ui.client.notify("ui.git_unfolded", current, [["staged", "long.txt"]])
    wait_for(lambda: unfolded(ui, "staged", "long.txt") is not None, "the staged hunks")
    assert unfolded(ui, "changes", "long.txt") is None
    ui.call("git.unstage_hunk", "long.txt", "@@ -147,7 +147,7 @@")
    settled(ui, staged=[])
    assert value(ui, "_f.workspace.git_unfolded") == set()


def test_a_hunk_is_staged_unstaged_and_discarded_by_its_ranges(ui: HeadlessUI, repo: Path) -> None:
    two_changes(repo)
    add(ui, repo)
    settled(ui, changes=[("long.txt", "modified")])
    ui.call("git.stage_hunk", "long.txt", "@@ -2,7 +2,7 @@")
    settled(ui, staged=[("long.txt", "modified")], changes=[("long.txt", "modified")])
    assert "+line five" in run_git(repo, "diff", "--cached")
    # What the panel named is not there once the file has changed again.
    ui.call("git.stage_hunk", "long.txt", "@@ -2,7 +2,7 @@")
    assert ui.message == "long.txt has changed: that hunk is not there now"
    ui.call("git.unstage_hunk", "long.txt", "@@ -2,7 +2,7 @@")
    assert ui.message == "Unstaged lines 2 to 8 of long.txt"
    settled(ui, staged=[], changes=[("long.txt", "modified")])
    # Discarding asks, and takes the one change out of the file.
    asked = answer(ui, "git.discard_hunk", ["long.txt", "@@ -2,7 +2,7 @@"], "n")
    assert asked.startswith("Discard lines 2 to 8 of the changes to long.txt?")
    assert "line five" in (repo / "long.txt").read_text()
    ui.open(repo / "long.txt")
    answer(ui, "git.discard_hunk", ["long.txt", "@@ -2,7 +2,7 @@"], "y")
    wait_for(lambda: "line five" not in (repo / "long.txt").read_text(), "the hunk going")
    assert "line one hundred and fifty" in (repo / "long.txt").read_text()
    # The buffer that visits the file holds what the file now does.
    wait_for(lambda: "line five" not in value(ui, "ed.buffer.text"), "the buffer being read again")
    assert value(ui, "ed.buffer.modified") is False
    ui.call("git.stage_hunk", "c.txt", "@@ -1 +1 @@")
    assert ui.message == "c.txt has no changes in hunks"


def test_a_hunk_is_staged_at_the_cursor_in_the_file_and_in_its_diff(
    ui: HeadlessUI, repo: Path
) -> None:
    two_changes(repo)
    add(ui, repo)
    ui.open(repo / "long.txt")
    ui.eval("_b = ed.buffer")
    ui.call("git.stage_hunk")
    assert ui.message == "There is no change at the cursor"
    ui.eval("_f.focus.selections.set([(_b.line_start(150),) * 2])")
    ui.eval("_b.insert(len(_b), 'more')")
    ui.call("git.stage_hunk")
    assert ui.message == "Save long.txt first: git compares the file, not the buffer"
    ui.call("git.discard_hunk")
    assert ui.message == "Save long.txt first: git changes the file, not the buffer"
    ui.eval("_b.delete(len(_b) - 4, len(_b)); _b.saved_tick = _b.tick")
    ui.call("git.stage_hunk")
    assert ui.message == "Staged lines 147 to 153 of long.txt"
    assert "+line one hundred and fifty" in run_git(repo, "diff", "--cached")
    # In the diff, on either side; the old side is then what the index holds.
    ui.call("git.diff", "long.txt")
    assert ui.message == "long.txt: staged ↔ file. 1 change."
    ui.call("git.unstage_hunk")
    assert ui.message == "This diff shows what is not staged: git.stage_hunk stages it"
    ui.eval("_f.focus_view(_f.diff.old)")
    ui.eval("_f.focus.selections.set([(_f.focus.buffer.line_start(5),) * 2])")
    ui.call("git.stage_hunk")
    assert ui.message == "Staged lines 2 to 8 of long.txt"
    assert value(ui, "(_f.diff.changes(), 'line five' in _f.diff.old_buffer.text)") == ([], True)
    settled(ui, staged=[("long.txt", "modified")], changes=[])
    # And out again, from the diff of what is staged.
    ui.call("git.diff", "long.txt", True)
    ui.call("git.stage_hunk")
    assert ui.message == "This diff shows what is staged: git.unstage_hunk takes it out"
    ui.call("git.unstage_hunk")
    assert ui.message == "Unstaged lines 2 to 8 of long.txt"
    assert value(ui, "len(_f.diff.changes())") == 1
    assert "line five" not in run_git(repo, "diff", "--cached")


def test_a_hunk_of_a_file_that_is_not_utf8_and_has_no_last_newline_is_staged(
    ui: HeadlessUI, repo: Path
) -> None:
    (repo / "l.txt").write_bytes(b"caf\xe9\n" + b"x\n" * 20 + b"end")
    run_git(repo, "add", "l.txt")
    run_git(repo, "commit", "-q", "-m", "latin")
    (repo / "l.txt").write_bytes(b"caf\xe9 au lait\n" + b"x\n" * 20 + b"the end")
    add(ui, repo)
    settled(ui, changes=[("l.txt", "modified")])
    ui.call("git.stage_hunk", "l.txt", "@@ -19,4 +19,4 @@")
    assert ui.message == "Staged lines 19 to 22 of l.txt"

    def staged() -> bytes:
        shown = ["git", "-C", str(repo), "show", ":l.txt"]
        return subprocess.run(shown, check=True, capture_output=True).stdout

    assert staged() == b"caf\xe9\n" + b"x\n" * 20 + b"the end"
    ui.call("git.stage_hunk", "l.txt", "@@ -1,4 +1,4 @@")
    settled(ui, staged=[("l.txt", "modified")], changes=[])
    assert staged() == (repo / "l.txt").read_bytes()


# -- marks in the gutter (ALG-37) --------------------------------------------------------


def test_the_blocks_that_differ_are_added_changed_or_removed() -> None:
    from rig.gitmarks import marks

    old = "one\ntwo\nthree\nfour\nfive\n"
    assert marks(old, old) == []
    assert marks(old, "one\nTWO\nthree\nfour\nfive\n") == [(2, 2, "changed")]
    assert marks(old, "one\ntwo\nnew\nnewer\nthree\nfour\nfive\n") == [(3, 4, "added")]
    # Lines taken out: the mark is on the line that now stands where they stood.
    assert marks(old, "one\nfour\nfive\n") == [(2, 2, "removed")]
    assert marks(old, "two\nthree\nfour\nfive\n") == [(1, 1, "removed")]
    assert marks("one\ntwo\nthree", "one") == [(1, 1, "removed-below")]
    # Several at once, each numbered as the new text numbers its lines.
    assert marks(old, "zero\none\nthree\nfour\nFIVE\nsix\n") == [
        (1, 1, "added"), (3, 3, "removed"), (5, 6, "changed"),
    ]  # fmt: skip
    assert marks("", "all\nnew\n") == [(1, 2, "added")]
    # Lines that are the same many times over are still compared quickly and rightly.
    blank = "\n" * 3000
    assert marks(blank + "x\n" + blank, blank + "y\n" + blank) == [(3001, 3001, "changed")]
    assert marks("a\n" * 30_000, "b\n" * 30_000) is None  # too long to compare


def gutter_marks(ui: HeadlessUI, name: str = "") -> list[tuple[int, str, str]]:
    """(line, text, face) of every mark of the changes in a buffer's gutter."""
    buffer = f"ed.buffers.get({name!r})" if name else "ed.buffer"
    return value(
        ui,
        f"sorted(({buffer}.line_offset(s.start)[0], s.props['gutter']['text'], "
        f"s.props['gutter']['face']) for s in {buffer}.layer('git'))",
    )


def test_a_tracked_files_buffer_has_marks_where_it_differs_from_the_index(
    ui: HeadlessUI, repo: Path
) -> None:
    (repo / "b.txt").write_text("one\nTWO\nthree\nfive\nsix\n")
    (repo / "new.txt").write_text("new\n")
    add(ui, repo)
    ui.open(repo / "b.txt")
    want = [(2, "┃", "warning"), (4, "▔", "error"), (5, "┃", "added")]
    wait_for(lambda: gutter_marks(ui) == want, "the marks")
    # The column is after the line numbers, and the frontend is given a mark for the row.
    assert value(ui, "list(ed.buffer.options.gutter_columns)") == ["numbers", "changes"]
    ui.idle()
    view = ui.model.view(value(ui, "_f.focus.id"))
    assert view.lines[1][0]["gutter"]["changes"][0] == "┃"
    assert "gutter" not in view.lines[0][0] or "changes" not in view.lines[0][0]["gutter"]
    # They follow the text, a moment after it is typed.
    ui.eval("_b = ed.buffer; _b.replace(_b.line_start(2), _b.line_end(2), 'two')")
    wait_for(lambda: gutter_marks(ui) == want[1:], "the mark of the line put back going")
    ui.eval("_b.insert(0, 'zero\\n')")
    wait_for(
        lambda: gutter_marks(ui) == [(1, "┃", "added"), (5, "▔", "error"), (6, "┃", "added")],
        "a mark for the new line",
    )
    # They are against the index: staging what the file holds leaves the unsaved edits.
    ui.call("git.stage", "b.txt")
    wait_for(lambda: gutter_marks(ui) == [(1, "┃", "added"), (3, "┃", "warning")], "staged")
    # A file git does not track has no marks, and no column for them.
    ui.open(repo / "new.txt")
    ui.eval("ed.buffer.insert(0, 'more\\n')")
    time.sleep(0.5)
    assert gutter_marks(ui) == []
    assert value(ui, "list(ed.buffer.options.gutter_columns)") == ["numbers"]
    # For a file in no repository git is not started at all.
    ui.eval(
        "from rig import git as _git\n_asked = []\n_show = _git.show\n"
        "async def _counting(directory, what):\n"
        "    _asked.append(what)\n    return await _show(directory, what)\n"
        "_git.show = _counting"
    )
    outside = repo.parent / "outside.txt"
    outside.write_text("in no repository\n")
    ui.open(outside)
    ui.open(repo / "c.txt")
    wait_for(lambda: value(ui, "_asked") == [":./c.txt"], "git being asked of the tracked file")
    assert value(ui, "list(ed.buffers.get('outside.txt').options.gutter_columns)") == ["numbers"]
    ui.eval("_git.show = _show")


def test_the_marks_can_be_turned_off_and_stepped_over(ui: HeadlessUI, repo: Path) -> None:
    lines = NUMBERS.split("\n")
    lines[9], lines[99] = "line ten", "line one hundred"
    del lines[149]
    (repo / "long.txt").write_text("\n".join(lines))
    add(ui, repo)
    ui.open(repo / "long.txt")
    wait_for(lambda: len(gutter_marks(ui)) == 3, "the marks")
    line = "_f.focus.buffer.line_offset(_f.focus.cursor.pos)[0]"
    # With no diff on show, the commands of a diff go from marked block to marked block.
    ui.keys("C-c", "g", "n")
    assert (value(ui, line), ui.message) == (10, "Change 1 of 3")
    ui.keys("C-c", "g", "n")
    ui.keys("C-c", "g", "n")
    assert (value(ui, line), ui.message) == (150, "Change 3 of 3")
    ui.keys("C-c", "g", "n")
    assert ui.message == "No more changes that way"
    ui.keys("C-c", "g", "p")
    assert (value(ui, line), ui.message) == (100, "Change 2 of 3")
    ui.eval("ed.options.git_gutter = False")
    wait_for(lambda: gutter_marks(ui) == [], "the marks going")
    ui.call("git.next_change")
    assert ui.message == "No diff is on show, and no changes are marked in this buffer"
    ui.eval("ed.options.git_gutter = True")
    wait_for(lambda: len(gutter_marks(ui)) == 3, "the marks coming back")
    # Turned off while git is still being asked: the answer does not bring the marks back.
    ui.eval(
        "import asyncio\nfrom rig import git as _git\n_show = _git.show\n"
        "async def _slow(directory, what):\n"
        "    await asyncio.sleep(0.4)\n    return await _show(directory, what)\n"
        "_git.show = _slow"
    )
    ui.call("git.refresh")  # git is asked again, and takes its time
    ui.eval("ed.options.git_gutter = False")
    assert gutter_marks(ui) == []
    time.sleep(0.8)
    assert gutter_marks(ui) == []
    ui.eval("_git.show = _show")
