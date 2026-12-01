"""Git's branches, remotes and stashes (WORKSPACE.md 5.5.1, ALG-37).  Every
repository here is made with real git in a temporary directory, and a bare
repository stands as the remote."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import test_git as kit
from test_git import add, answer, run_git, settled, value, wait_for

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
