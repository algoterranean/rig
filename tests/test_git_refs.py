"""Git's branches, remotes and stashes (WORKSPACE.md 5.5.1, ALG-37).  Every
repository here is made with real git in a temporary directory, and a bare
repository stands as the remote."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import test_git as kit
from test_git import add, answer, run_git, settled, told, value, wait_for

from rig.git import complaint
from rig.testing.headless import HeadlessUI

# The fixtures of the other git tests: an engine with a frontend, and a repository.
ui = kit.ui
repo = kit.repo
trash = kit.trash


def said(ui: HeadlessUI, text: str) -> None:
    """Wait until the message area says TEXT."""
    try:
        wait_for(lambda: (ui.idle(), ui.message == text)[1])
    except AssertionError:
        raise AssertionError(f"wanted the message {text!r}, it is {ui.message!r}") from None


def asking(ui: HeadlessUI, command: str, *args: Any) -> str:
    """Run a command that asks, and return its question with the prompt still open."""
    ui.client.notify("engine.call", command, list(args))
    wait_for(lambda: (ui.idle(), ui.prompt is not None)[1], f"{command} asking")
    assert ui.prompt is not None
    return ui.prompt


def branches(root: Path) -> list[str]:
    return run_git(root, "branch", "--format=%(refname:short)").split()


def upstream(root: Path, branch: str) -> str:
    return run_git(root, "rev-parse", "--abbrev-ref", f"{branch}@{{upstream}}").strip()


# -- branches ----------------------------------------------------------------------------


def test_what_git_complains_of_is_the_line_that_says_so() -> None:
    said = [
        "error: Your local changes to the following files would be overwritten by checkout:",
        "\ta.txt",
        "\tsub/b.txt",
        "Please commit your changes or stash them before you switch branches.",
        "Aborting",
    ]
    assert complaint(said) == (
        "Your local changes to the following files would be overwritten by checkout:"
        " a.txt, sub/b.txt"
    )
    assert complaint(["hint: x", "fatal: not a git repository"]) == "not a git repository"
    assert complaint(["something", "the last line"]) == "the last line"
    assert complaint([]) == "failed"


@pytest.fixture
def cloned(repo: Path, tmp_path: Path) -> tuple[Path, Path]:
    """A bare repository that stands as the remote, and a clone of it to work in."""
    bare = tmp_path / "remote.git"
    work = (tmp_path / "work").resolve()
    run_git(tmp_path, "clone", "-q", "--bare", str(repo), str(bare))
    run_git(tmp_path, "clone", "-q", str(bare), str(work))
    return bare, work


def test_switching_offers_the_branches_and_reads_the_buffers_again(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    run_git(repo, "checkout", "-q", "-b", "topic")
    (repo / "a.txt").write_text("alpha on topic\n")
    run_git(repo, "commit", "-q", "-am", "on topic")
    run_git(repo, "checkout", "-q", "main")
    work = (tmp_path / "work").resolve()
    run_git(tmp_path, "clone", "-q", str(repo), str(work))
    add(ui, work)
    ui.open(work / "a.txt")
    assert asking(ui, "git.switch_branch") == "Switch to branch: "
    assert ui.candidates() == ["main", "origin/main", "origin/topic"]
    ui.type("origin/topic")
    ui.keys("<return>")
    # A remote branch got a local one that follows it, and the buffer holds the file as it
    # now is.  (The message is soon the one that says the file was read again.)
    settled(ui, branch="topic")
    assert branches(work) == ["main", "topic"] and upstream(work, "topic") == "origin/topic"
    wait_for(lambda: value(ui, "ed.buffer.text") == "alpha on topic\n", "the buffer being read")
    ui.call("git.switch_branch", "main")
    settled(ui, branch="main")
    wait_for(lambda: value(ui, "ed.buffer.text") == "alpha\n", "the buffer being read again")
    # The remote branch's name is now a way to the local branch that has it.
    ui.eval("ed.buffers.kill(ed.buffer)")
    ui.call("git.switch_branch", "origin/topic")
    assert ui.message == "Switched to topic" and branches(work) == ["main", "topic"]
    ui.call("git.switch_branch", "topic")
    assert ui.message == "Already on topic"
    ui.call("git.switch_branch", "nowhere")
    assert ui.message == "There is no branch called nowhere"


def test_git_decides_whether_a_switch_is_safe(ui: HeadlessUI, repo: Path) -> None:
    run_git(repo, "checkout", "-q", "-b", "topic")
    (repo / "a.txt").write_text("alpha on topic\n")
    run_git(repo, "commit", "-q", "-am", "on topic")
    run_git(repo, "checkout", "-q", "main")
    (repo / "a.txt").write_text("alpha, changed here\n")
    add(ui, repo)
    settled(ui, changes=[("a.txt", "modified")])
    ui.call("git.switch_branch", "topic")
    assert ui.message == (
        "git: Your local changes to the following files would be overwritten by checkout: a.txt"
    )
    assert run_git(repo, "branch", "--show-current") == "main\n"
    assert (repo / "a.txt").read_text() == "alpha, changed here\n"
    # A change that git can carry over goes with the switch, and so does an unsaved buffer.
    run_git(repo, "checkout", "--", "a.txt")
    ui.open(repo / "b.txt")
    ui.eval("ed.buffer.insert(0, 'typed ')")
    ui.call("git.switch_branch", "topic")
    assert run_git(repo, "branch", "--show-current") == "topic\n"
    assert value(ui, "(ed.buffer.text[:6], ed.buffer.modified)") == ("typed ", True)


@pytest.mark.parametrize("name", ["-D", "--orphan=x", "a..b", "two words", "HEAD", "x.lock"])
def test_a_name_that_no_branch_can_have_is_refused(ui: HeadlessUI, repo: Path, name: str) -> None:
    add(ui, repo)
    for command in ("git.switch_branch", "git.create_branch", "git.delete_branch"):
        ui.call(command, name)
        assert ui.message == f"Not a name a branch can have: {name}"
    assert branches(repo) == ["main"] and run_git(repo, "status", "--porcelain") == ""


def test_creating_and_deleting_branches(ui: HeadlessUI, repo: Path) -> None:
    add(ui, repo)
    ui.call("git.create_branch", "topic")
    assert ui.message == "Created topic and switched to it"
    settled(ui, branch="topic")
    ui.call("git.create_branch", "topic")
    assert ui.message == "There is a branch called topic already"
    ui.call("git.delete_branch", "topic")
    assert ui.message == "topic is the branch that is checked out"
    ui.call("git.switch_branch", "main")
    ui.call("git.delete_branch", "topic")
    assert ui.message == "Deleted the branch topic" and branches(repo) == ["main"]
    # A branch with commits of its own is deleted only after asking.
    ui.call("git.create_branch", "work", "main")
    run_git(repo, "commit", "-q", "--allow-empty", "-m", "work done")
    ui.call("git.switch_branch", "main")
    asked = answer(ui, "git.delete_branch", ["work"], "n")
    assert asked == "work has commits that main does not have. Delete it anyway? (y or n) "
    said(ui, "Nothing was deleted")
    assert branches(repo) == ["main", "work"]
    answer(ui, "git.delete_branch", ["work"], "y")
    said(ui, "Deleted the branch work")
    assert branches(repo) == ["main"]
    # Asked for by name, with the other branches offered.
    run_git(repo, "branch", "spare")
    assert asking(ui, "git.delete_branch") == "Delete branch: "
    assert ui.candidates() == ["spare"]
    ui.keys("C-g")
    ui.call("git.create_branch", "odd", "; rm -rf x")
    assert ui.message == "Not a branch, nor a commit's hash: ; rm -rf x"
    ui.call("git.delete_branch", "nowhere")
    assert ui.message == "There is no local branch called nowhere"


# -- remotes -----------------------------------------------------------------------------


def output(ui: HeadlessUI) -> str:
    return value(ui, "ed.buffers.get('*git*').text")


def test_fetching_pulling_and_pushing(
    ui: HeadlessUI, cloned: tuple[Path, Path], tmp_path: Path
) -> None:
    bare, work = cloned
    # Someone else pushes a commit to the remote.
    other = tmp_path / "other"
    run_git(tmp_path, "clone", "-q", str(bare), str(other))
    (other / "a.txt").write_text("alpha, theirs\n")
    run_git(other, "commit", "-q", "-am", "theirs")
    run_git(other, "push", "-q")
    add(ui, work)
    settled(ui, behind=0)
    ui.call("git.fetch")
    said(ui, "git fetch: done")
    settled(ui, behind=1)
    assert output(ui).startswith("$ git fetch\n")
    assert value(ui, "ed.buffers.get('*git*').read_only") is True
    ui.call("git.pull")
    said(ui, "git pull: done")
    settled(ui, behind=0)
    assert (work / "a.txt").read_text() == "alpha, theirs\n"
    (work / "c.txt").write_text("gamma, mine\n")
    run_git(work, "commit", "-q", "-am", "mine")
    ui.call("git.refresh")
    settled(ui, ahead=1)
    ui.call("git.push")
    said(ui, "git push: done")
    settled(ui, ahead=0)
    assert run_git(bare, "log", "-1", "--format=%s", "main") == "mine\n"
    # A remote is one that the repository has, and nothing else.
    ui.call("git.fetch", "origin")
    said(ui, "git fetch: done")
    assert output(ui).startswith("$ git fetch origin\n")
    ui.call("git.fetch", "--upload-pack=touch x")
    assert ui.message == "The repository has no remote called --upload-pack=touch x"


def test_git_for_a_remote_is_a_task_and_its_failure_shows_the_output(
    ui: HeadlessUI, cloned: tuple[Path, Path]
) -> None:
    bare, work = cloned
    # A hook that waits stands for a slow network.
    hook = work / ".git" / "hooks" / "pre-push"
    hook.write_text("#!/bin/sh\necho the hook is waiting >&2\nsleep 60\n")
    hook.chmod(0o755)
    run_git(work, "commit", "-q", "--allow-empty", "-m", "mine")
    add(ui, work)
    settled(ui, ahead=1)
    ui.call("git.push")
    assert ui.message == "git push…"
    wait_for(lambda: "the hook is waiting" in output(ui), "git writing to the buffer")
    # The status bar lists it by what it does, and the editor is not held up.
    ui.idle()
    assert "⟳ git push" in [item["text"] for item in ui.model.status[0]]
    ui.call("git.fetch")
    assert ui.message == "git is still running: see *git*"
    assert ui.model.layout["panels"] == []
    ui.eval("ed.buffers.get('*git*').locals['process'].kill()")
    said(ui, "git push failed: see *git*")
    # The output is in the bottom panel, where it can be read.
    wait_for(lambda: (ui.idle(), len(ui.model.layout["panels"]) == 1)[1], "the panel")
    assert run_git(bare, "log", "-1", "--format=%s", "main") == "first\n"
    ui.call("git.output")
    assert ui.message == "git push failed: see *git*"


def test_a_push_with_no_upstream_offers_to_set_one(
    ui: HeadlessUI, cloned: tuple[Path, Path], tmp_path: Path
) -> None:
    bare, work = cloned
    run_git(work, "checkout", "-q", "-b", "topic")
    add(ui, work)
    settled(ui, branch="topic")
    asked = answer(ui, "git.push", [], "n")
    assert asked == "topic follows no branch. Push it to origin and follow it there? (y or n) "
    said(ui, "Nothing was pushed")
    assert "topic" not in run_git(bare, "branch")
    answer(ui, "git.push", [], "y")
    said(ui, "git push: done")
    assert "topic" in run_git(bare, "branch") and upstream(work, "topic") == "origin/topic"
    ui.call("git.pull")
    said(ui, "git pull: done")
    # With more than one remote, which one is asked.
    backup = tmp_path / "backup.git"
    run_git(tmp_path, "init", "-q", "--bare", str(backup))
    run_git(work, "remote", "add", "backup", str(backup))
    run_git(work, "checkout", "-q", "-b", "second")
    ui.call("git.refresh")
    settled(ui, branch="second")
    ui.call("git.pull")
    assert ui.message == "second follows no branch to pull from"
    ui.call("git.push_force")
    assert ui.message == "second follows no branch: git.push sets one"
    assert asking(ui, "git.push") == "second follows no branch. Push it to which remote: "
    assert ui.candidates() == ["backup", "origin"]
    ui.type("backup")
    ui.keys("<return>")
    said(ui, "git push: done")
    assert upstream(work, "second") == "backup/second"
    assert "second" in run_git(backup, "branch") and "second" not in run_git(bare, "branch")


def test_force_pushing_is_a_command_of_its_own_and_asks_first(
    ui: HeadlessUI, cloned: tuple[Path, Path]
) -> None:
    bare, work = cloned
    run_git(work, "commit", "-q", "--allow-empty", "-m", "one")
    run_git(work, "push", "-q")
    run_git(work, "commit", "-q", "--amend", "--allow-empty", "-m", "one, said better")
    # Another branch that differs from the remote's, and a setting that has a bare
    # `git push` push every branch: the forced push must leave that one alone.
    run_git(work, "checkout", "-q", "-b", "other")
    run_git(work, "commit", "-q", "--allow-empty", "-m", "other")
    run_git(work, "push", "-q", "-u", "origin", "other")
    run_git(work, "commit", "-q", "--amend", "--allow-empty", "-m", "other, rewritten")
    run_git(work, "checkout", "-q", "main")
    run_git(work, "config", "push.default", "matching")
    add(ui, work)
    settled(ui, ahead=1, behind=1)
    ui.call("git.push")
    said(ui, "git push failed: see *git*")
    assert "rejected" in output(ui)
    asked = answer(ui, "git.push_force", [], "n")
    assert asked == (
        "Force push main over origin/main? The commits that are only there are thrown away."
        " (y or n) "
    )
    said(ui, "Nothing was pushed")
    assert run_git(bare, "log", "-1", "--format=%s", "main") == "one\n"
    answer(ui, "git.push_force", [], "y")
    said(ui, "git push: done")
    assert run_git(bare, "log", "-1", "--format=%s", "main") == "one, said better\n"
    # Only what was asked about was named to git, and only that was overwritten.
    assert output(ui).startswith(
        "$ git push --force-with-lease origin refs/heads/main:refs/heads/main\n"
    )
    assert run_git(bare, "log", "-1", "--format=%s", "other") == "other\n"


def test_a_repository_with_no_remote_has_nothing_to_fetch_or_push_to(
    ui: HeadlessUI, repo: Path
) -> None:
    add(ui, repo)
    for command, message in (
        ("git.fetch", "The repository has no remote"),
        ("git.pull", "main follows no branch to pull from"),
        ("git.push", "The repository has no remote to push to"),
        ("git.output", "git has not been run for a remote yet"),
    ):
        ui.call(command)
        assert ui.message == message


# -- stashes -----------------------------------------------------------------------------


def stashes(ui: HeadlessUI) -> list[str]:
    ui.idle()
    git = ui.model.git
    return [stash["subject"] for stash in git["stashes"]] if git is not None else []


def test_stashing_and_bringing_the_changes_back(ui: HeadlessUI, repo: Path) -> None:
    (repo / "a.txt").write_text("alpha, changed\n")
    add(ui, repo)
    ui.open(repo / "a.txt")
    settled(ui, changes=[("a.txt", "modified")])
    asked = answer(ui, "git.stash", [], "for later")
    assert asked == "Stash message (may be empty): "
    wait_for(lambda: stashes(ui) == ["On main: for later"], "the stash being listed")
    # The changes are out of the file, and out of the buffer that visits it.
    assert (repo / "a.txt").read_text() == "alpha\n"
    wait_for(lambda: value(ui, "ed.buffer.text") == "alpha\n", "the buffer being read again")
    ui.eval("ed.buffers.kill(ed.buffer)")
    ui.call("git.stash")
    assert ui.message == "There are no changes to stash"
    # Applying keeps the stash; popping drops it.
    ui.call("git.stash_apply")
    assert ui.message == "Applied stash@{0}"
    assert (repo / "a.txt").read_text() == "alpha, changed\n" and len(stashes(ui)) == 1
    run_git(repo, "checkout", "--", "a.txt")
    asked = answer(ui, "git.stash_drop", ["stash@{0}"], "n")
    assert asked == "Drop stash@{0}? Its changes cannot be got back. (y or n) "
    said(ui, "Nothing was dropped")
    ui.call("git.stash_pop", "stash@{0}")
    assert ui.message == "Popped stash@{0}"
    assert (repo / "a.txt").read_text() == "alpha, changed\n"
    wait_for(lambda: stashes(ui) == [], "the stash going")
    # A message given is not asked for, and an empty one is git's own.
    ui.call("git.stash", "")
    assert ui.message == "Stashed the changes"
    wait_for(lambda: len(stashes(ui)) == 1, "the second stash")
    answer(ui, "git.stash_drop", [], "y")
    said(ui, "Dropped stash@{0}")
    wait_for(lambda: stashes(ui) == [], "the second stash going")
    assert told(ui)["changes"] == []
    # A stash is `stash@{n}` and nothing else; one that is not there is git's to refuse.
    for command in ("git.stash_pop", "git.stash_apply", "git.stash_drop"):
        ui.call(command, "--index")
        assert ui.message == "Not a stash: --index"
    ui.call("git.stash_pop")
    assert ui.message.startswith("git: ")
