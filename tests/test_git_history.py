"""Git's log and blame (WORKSPACE.md 5.5.1, ALG-37).  The parsers are tested
on text, and the commands against real git in a temporary directory."""

from __future__ import annotations

from pathlib import Path

import test_git as kit
from test_git import add, run_git, value

from rig import git
from rig.testing.headless import HeadlessUI

ui = kit.ui
repo = kit.repo
trash = kit.trash


def test_a_log_is_read_into_its_commits() -> None:
    output = (
        "198eedb\x1f2026-11-29\x1fAnn Lee\x1fHEAD -> main, origin/main, tag: v1\x1fMerge it\x1e\n"
        "faaedb0\x1f2026-11-28\x1fBo\x1f\x1fThe one, before\x1e\n"
    )
    first, second = git.parse_history(output)
    assert (first.hash, first.date, first.author) == ("198eedb", "2026-11-29", "Ann Lee")
    assert (first.refs, first.subject) == ("HEAD -> main, origin/main, tag: v1", "Merge it")
    assert (second.refs, second.subject) == ("", "The one, before")
    assert git.parse_history("") == []


def history(repo: Path) -> None:
    """Three more commits: two to b.txt, one of them by another author, and a rename."""
    (repo / "b.txt").write_text("one\ntwo\nthree\nfour\nfive\nsix\n")
    run_git(repo, "commit", "-q", "-am", "a sixth line")
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\nsix\n")
    run_git(repo, "commit", "-q", "-am", "two, louder", "--author=Ann Lee <ann@example.invalid>")
    run_git(repo, "mv", "c.txt", "d.txt")
    run_git(repo, "commit", "-q", "-m", "c is d now")
    run_git(repo, "tag", "v1")


def lines(ui: HeadlessUI) -> list[str]:
    return value(ui, "ed.buffer.text").splitlines()


def test_the_log_lists_the_commits_and_return_shows_one(ui: HeadlessUI, repo: Path) -> None:
    history(repo)
    add(ui, repo)
    ui.call("git.log")
    assert ui.message == "main: 4 commits"
    assert value(ui, "(ed.buffer.name, ed.buffer.read_only, ed.buffer.modified)") == (
        "*git log*", True, False,
    )  # fmt: skip
    hashes = run_git(repo, "log", "--format=%h").split()
    shown = lines(ui)
    assert [line.split(" ")[0] for line in shown] == hashes
    assert shown[0].endswith(" (HEAD -> main, tag: v1) c is d now")
    assert shown[1].split(" ")[2:4] == ["Ann", "Lee"] and shown[1].endswith(" two, louder")
    assert shown[3].endswith(" first") and "(" not in shown[3]
    # The date is a day, and the columns stand under one another.
    assert len({line.index(" t ") for line in (shown[0], shown[2], shown[3])}) == 1
    assert all(len(line.split(" ")[1]) == 10 for line in shown)
    # The hash is in its own face.
    assert value(
        ui, "sorted({s.get('face') for s in ed.buffer.layer('faces') if s.start == 0})"
    ) == ["git-hash"]
    # RET on a line shows that commit; the log is there to come back to.
    ui.keys("<down>")
    ui.keys("<return>")
    assert value(ui, "ed.buffer.name") == f"*commit {hashes[1]}*"
    assert "two, louder" in value(ui, "ed.buffer.text") and "+TWO" in value(ui, "ed.buffer.text")
    # The option is how many are listed.
    ui.eval("ed.options.git_log_commits = 2")
    ui.call("git.log")
    assert ui.message == "main: the last 2 commits (git_log_commits)"
    assert [line.split(" ")[0] for line in lines(ui)] == hashes[:2]


def test_the_log_of_a_file_is_of_the_commits_that_changed_it(ui: HeadlessUI, repo: Path) -> None:
    history(repo)
    add(ui, repo)
    ui.call("git.log_file", "b.txt")
    assert ui.message == "b.txt: 3 commits"
    assert value(ui, "ed.buffer.name") == "*git log b.txt*"
    assert [line.rsplit(" ", 1)[-1] for line in lines(ui)] == ["louder", "line", "first"]
    # With no path it is the buffer's file, and a rename is followed.
    ui.open(repo / "d.txt")
    ui.call("git.log_file")
    assert ui.message == "d.txt: 2 commits"
    assert [line.rsplit(" ", 1)[-1] for line in lines(ui)] == ["now", "first"]
    ui.call("git.log_file", "--all")
    assert ui.message == "--all: 0 commits"  # a path, after `--`: not an option


def test_a_repository_with_no_commit_has_no_log(ui: HeadlessUI, tmp_path: Path) -> None:
    root = (tmp_path / "empty").resolve()
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    (root / "x.txt").write_text("x\n")
    add(ui, root)
    ui.call("git.log")
    assert ui.message == "There are no commits yet"
    ui.call("git.log_file", "x.txt")
    assert ui.message == "There are no commits yet"
