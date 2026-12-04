"""Git's log and blame (WORKSPACE.md 5.5.1, ALG-37).  The parsers are tested
on text, and the commands against real git in a temporary directory."""

from __future__ import annotations

from pathlib import Path

import test_git as kit
from test_git import add, run_git, value, wait_for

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


def test_a_log_of_a_file_elsewhere_shows_its_commits_and_the_panel_keeps_the_project(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    other = (tmp_path / "other").resolve()
    other.mkdir()
    run_git(other, "init", "-q", "-b", "main")
    for text in ("one\n", "one\ntwo\n"):
        (other / "notes.txt").write_text(text)
        run_git(other, "add", ".")
        run_git(other, "commit", "-q", "-m", f"notes of {len(text)} characters")
    add(ui, repo)
    ui.open(other / "notes.txt")
    ui.call("git.log_file")
    assert ui.message == "notes.txt: 2 commits"
    # RET shows a commit that only the other repository has.
    ui.keys("<return>")
    assert "notes of 8 characters" in value(ui, "ed.buffer.text")
    assert value(ui, "ed.buffer.locals['git_top']") == str(other)
    # A command that is about everything is still about the project's repository,
    # whichever buffer the cursor is in: the git panel runs its commands like this.
    ui.call("git.log")
    assert ui.message == "main: 1 commit" and lines(ui)[0].endswith(" first")
    ui.call("git.create_branch", "topic")
    assert run_git(repo, "branch", "--show-current") == "topic\n"
    assert run_git(other, "branch", "--show-current") == "main\n"


def test_two_files_of_one_name_have_a_log_each(ui: HeadlessUI, repo: Path) -> None:
    (repo / "sub").mkdir()
    (repo / "sub" / "b.txt").write_text("another b\n")
    run_git(repo, "add", ".")
    run_git(repo, "commit", "-q", "-m", "a second b")
    add(ui, repo)
    ui.call("git.log_file", "b.txt")
    assert (value(ui, "ed.buffer.name"), ui.message) == ("*git log b.txt*", "b.txt: 1 commit")
    ui.call("git.log_file", "sub/b.txt")
    assert value(ui, "ed.buffer.name") == "*git log sub/b.txt*"
    assert lines(ui)[0].endswith(" a second b")
    # The first is as it was, and is used again for the same file.
    assert value(ui, "ed.buffers.get('*git log b.txt*').text").rstrip().endswith(" first")
    ui.call("git.log_file", "b.txt")
    assert value(ui, "ed.buffer.name") == "*git log b.txt*"
    ui.call("git.blame", "sub/b.txt")
    ui.call("git.blame", "b.txt")
    assert value(ui, "ed.buffer.name") == "*blame b.txt*"
    assert value(ui, "ed.buffers.get('*blame sub/b.txt*').text") == "another b"
    ui.call("git.blame", "sub/b.txt")
    assert value(ui, "ed.buffer.name") == "*blame sub/b.txt*"
    assert value(ui, "sorted(b.name for b in ed.buffers if 'b.txt*' in b.name)") == [
        "*blame b.txt*", "*blame sub/b.txt*", "*git log b.txt*", "*git log sub/b.txt*",
    ]  # fmt: skip


# -- blame ------------------------------------------------------------------------------

BLAME = "\n".join(
    [
        f"{'a' * 40} 1 1 2",
        "author Ann Lee",
        "author-mail <ann@example.invalid>",
        "author-time 1795908600",  # 00:30 on the 29th there, the 28th in UTC
        "author-tz +0100",
        "committer C",
        "summary The first of them",
        "filename b.txt",
        "\tone",
        f"{'a' * 40} 2 2",
        "\t\tindented with a tab",
        f"{'b' * 40} 3 3 1",
        "author Bo",
        "author-time 1796022000",  # 23:00 on the 29th there, the 30th in UTC
        "author-tz -0800",
        "summary A second",
        "previous " + "a" * 40 + " b.txt",
        "filename b.txt",
        "\t",
        f"{'0' * 40} 4 4 1",
        "author Not Committed Yet",
        "author-time 1796083200",
        "author-tz +0000",
        "summary Version of b.txt from b.txt",
        "filename b.txt",
        "\tnew here",
        "",
    ]
)


def test_a_blame_is_read_into_a_line_for_each_line_of_the_file() -> None:
    lines = git.parse_blame(BLAME)
    assert [line.text for line in lines] == ["one", "\tindented with a tab", "", "new here"]
    # Who made a commit is said once, and holds for every line of that commit.
    assert [line.author for line in lines] == ["Ann Lee", "Ann Lee", "Bo", "Not Committed Yet"]
    assert lines[1].summary == "The first of them" and lines[0].hash == "a" * 40
    # The day is the one that the author's clock had.
    assert [line.date for line in lines[1:3]] == ["2026-11-29", "2026-11-29"]
    assert [line.committed for line in lines] == [True, True, True, False]
    assert git.parse_blame("") == []


def test_blame_says_who_changed_each_line(ui: HeadlessUI, repo: Path) -> None:
    history(repo)
    (repo / "b.txt").write_text("one\nTWO\nthree\nfour\nfive\nsix\nseven\n")
    add(ui, repo)
    ui.open(repo / "b.txt")
    ui.call("git.blame")
    assert ui.message == "b.txt: who changed each line"
    assert value(ui, "(ed.buffer.name, ed.buffer.read_only, ed.buffer.modified)") == (
        "*blame b.txt*", True, False,
    )  # fmt: skip
    # The buffer holds the file's text, and the note before each line is not part of it.
    assert lines(ui) == ["one", "TWO", "three", "four", "five", "six", "seven"]
    notes = value(
        ui,
        "[(s.get('commit'), s.get('before_text')) for s in sorted(ed.buffer.layer('git-history'),"
        " key=lambda s: s.start) if s.get('before_text')]",
    )
    full = run_git(repo, "log", "--format=%H", "--", "b.txt").split()
    louder, sixth, first = (name[:8] for name in full)
    today = run_git(repo, "log", "-1", "--format=%ad", "--date=short").strip()
    # The commit is kept in full: eight characters can be the start of two commits.
    assert [commit for commit, _ in notes] == [
        full[2], full[0], full[2], full[2], full[2], full[1], "",
    ]  # fmt: skip
    assert notes[0][1] == f"{first} t            {today} │ "
    assert notes[1][1] == f"{louder} Ann Lee      {today} │ "
    # A line of the same commit as the line above says so by saying nothing.
    assert notes[3][1].strip() == "│" and len(notes[3][1]) == len(notes[0][1])
    assert notes[6][1].startswith("not committed yet ") and len(notes[6][1]) == len(notes[0][1])
    # The frontend is given the note as text that is drawn and is not the buffer's.
    ui.idle()
    # (The row begins with the number of the line.  It is split off as a
    # word, and not stripped as characters: a commit's name may begin with 2.)
    assert ui.text_rows_shown()[1].split(None, 1)[1].startswith(f"{louder} Ann Lee")
    # RET on a line shows that line's commit.
    ui.keys("<down>")
    ui.keys("<return>")
    assert value(ui, "ed.buffer.name") == f"*commit {full[0]}*"
    assert "two, louder" in value(ui, "ed.buffer.text")
    ui.eval("_v = ed.show(ed.buffers.get('*blame b.txt*'), focus=True)")
    ui.eval("_v.selections.set([(len(_v.buffer),) * 2])")
    ui.keys("<return>")
    assert ui.message == "This line has not been committed yet"
    # With unsaved changes, it is the file as it was saved that git was asked about.
    ui.eval("_b = ed.buffers.get('b.txt'); _b.insert(0, 'typed ')")
    ui.call("git.blame", "b.txt")
    assert ui.message == "b.txt: who changed each line, as it was last saved"
    assert lines(ui)[0] == "one"
    wait_for(lambda: value(ui, "ed.buffer.name") == "*blame b.txt*")


def test_a_file_that_git_has_never_seen_has_no_blame(ui: HeadlessUI, repo: Path) -> None:
    (repo / "new.txt").write_text("new\n")
    add(ui, repo)
    ui.call("git.blame", "new.txt")
    assert ui.message == "new.txt is new: git has no history of it"
    assert value(ui, "ed.buffers.get('*blame new.txt*')") is None
