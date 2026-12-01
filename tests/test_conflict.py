"""Merge conflicts (WORKSPACE.md section 8.6): finding git's markers in a
text, and resolving conflicts in a real repository that is in the middle of
a merge."""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import conflict
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- finding them, with no engine --------------------------------------------------------


def found(text: str) -> list[tuple[int, int | None, int, int]]:
    return [(c.start, c.base, c.middle, c.end) for c in conflict.find(text.split("\n"))]


def test_a_conflict_is_its_four_markers() -> None:
    text = "a\n<<<<<<< HEAD\nours\nmore\n=======\ntheirs\n>>>>>>> other\nb\n"
    assert found(text) == [(1, None, 4, 6)]
    (one,) = conflict.find(text.split("\n"))
    assert (one.ours, one.base_lines, one.theirs) == ((2, 4), None, (5, 6))
    # Two of them, and one at the very end of a text with no line end.
    assert found(text + "<<<<<<< HEAD\n=======\n>>>>>>> other") == [
        (1, None, 4, 6),
        (8, None, 9, 10),
    ]
    assert found("no markers\nhere\n") == [] and found("") == []


def test_the_three_part_style_shows_the_base() -> None:
    text = "<<<<<<< HEAD\nours\n||||||| base\nwas\n=======\ntheirs\n>>>>>>> other\n"
    assert found(text) == [(0, 2, 4, 6)]
    (one,) = conflict.find(text.split("\n"))
    assert (one.ours, one.base_lines, one.theirs) == ((1, 2), (3, 4), (5, 6))


def test_conflicts_inside_the_base_are_part_of_it() -> None:
    # What git writes when the two sides have several common ancestors: the
    # base is itself a merge that did not go through.
    inner = "<<<<<<< Temporary merge branch 1\nx\n||||||| base\n=======\ny\n>>>>>>> Temporary merge branch 2\n"
    text = (
        "<<<<<<< HEAD\nours\n||||||| merged common ancestors\n"
        f"{inner}=======\ntheirs\n>>>>>>> other\n"
    )
    assert found(text) == [(0, 2, 9, 11)]
    # Newer versions of git write the inner markers longer: those are text.
    longer = inner.replace("<" * 7, "<" * 9).replace(">" * 7, ">" * 9)
    longer = longer.replace("|" * 7, "|" * 9).replace("=" * 7, "=" * 9)
    text = f"<<<<<<< HEAD\nours\n||||||| merged common ancestors\n{longer}=======\ntheirs\n>>>>>>> other\n"
    assert found(text) == [(0, 2, 9, 11)]
    # Two inside, one after the other.
    text = f"<<<<<<< HEAD\n||||||| base\n{inner}between\n{inner}=======\n>>>>>>> other\n"
    assert found(text) == [(0, 1, 15, 16)]


def test_what_is_not_a_whole_conflict_is_text() -> None:
    # A marker is seven of its character, then a space or the line's end.
    assert found("<<<<<<<<\no\n=======\nt\n>>>>>>>\n") == []
    assert found("<<<<<<<HEAD\no\n=======\nt\n>>>>>>> x\n") == []
    assert found("<<<<<<< a\no\n=======x\nt\n>>>>>>> b\n") == []
    assert found(" <<<<<<< a\no\n=======\nt\n>>>>>>> b\n") == []
    # One that never ends, and one whose parts are out of order.
    assert found("<<<<<<< HEAD\no\n=======\nt\n") == []
    assert found("<<<<<<< HEAD\no\n>>>>>>> other\n=======\n") == []
    # A line of equals signs inside their side, as under a heading.
    assert found("<<<<<<< a\nTitle\n=======\nTitle\n=======\n>>>>>>> b\n") == [(0, None, 2, 5)]


def test_an_opening_marker_with_no_end_does_not_hide_what_follows() -> None:
    whole = "<<<<<<< HEAD\no\n=======\nt\n>>>>>>> other\n"
    # Before its "=======": the later marker begins the conflict.
    assert found("<<<<<<< stray\ntext\n" + whole) == [(2, None, 4, 6)]
    # In their side: the first never ended.
    assert found("<<<<<<< a\no\n=======\n" + whole) == [(3, None, 5, 7)]
    # In a base that never ends: what follows the first marker is read again.
    assert found("<<<<<<< a\no\n||||||| base\n<<<<<<< b\nx\n" + whole) == [(5, None, 7, 9)]


def test_many_false_starts_are_given_up() -> None:
    lines = ["<<<<<<< a", "||||||| base", "<<<<<<< b"] * 2000
    started = time.monotonic()
    assert conflict.find(lines) == []
    assert time.monotonic() - started < 2.0


# -- in a repository that is in the middle of a merge -------------------------------------

WORKBENCH = {"capabilities": ["panels", "workbench"]}
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip
BASE = [f"line {n}" for n in range(1, 13)]


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def run_git(root: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        check=check, capture_output=True, text=True, env={**os.environ, **GIT_ENV},
    )  # fmt: skip
    return done.stdout


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


def changed(lines: list[str], who: str) -> str:
    """BASE with its lines 2 and 10 changed by WHO, far enough apart to be two conflicts."""
    mine = list(lines)
    mine[1], mine[9] = f"line 2, {who}", f"line 10, {who}"
    return "\n".join(mine) + "\n"


def merging(tmp_path: Path, *options: str) -> Path:
    """A repository where merging `other` into `main` stopped at two conflicts in a.txt."""
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    (root / "a.txt").write_text("\n".join(BASE) + "\n")
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    run_git(root, "checkout", "-q", "-b", "other")
    (root / "a.txt").write_text(changed(BASE, "theirs"))
    run_git(root, "commit", "-q", "-am", "theirs")
    run_git(root, "checkout", "-q", "main")
    (root / "a.txt").write_text(changed(BASE, "ours"))
    run_git(root, "commit", "-q", "-am", "ours")
    run_git(root, *options, "merge", "other", check=False)
    assert (root / "a.txt").read_text().count("<<<<<<< ") == 2
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return merging(tmp_path)


@pytest.fixture
def ui(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[HeadlessUI]:
    monkeypatch.setenv("RIG_TRASH_DIR", str(tmp_path / "the-trash"))
    for name, setting in GIT_ENV.items():  # the engine's git commits as the tests' does
        monkeypatch.setenv(name, setting)
    with running_engine() as path, HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as session:
        session.eval(f"_f = ed.frames[{session.frame_id}]")
        yield session


def text(ui: HeadlessUI) -> str:
    return value(ui, "ed.buffers.get('a.txt').text")


def line(ui: HeadlessUI) -> int:
    return value(ui, "_f.focus.buffer.line_offset(_f.focus.cursor.pos)[0]")


def faces(ui: HeadlessUI) -> list[tuple[int, str]]:
    """(line, face) of every marked line of a.txt."""
    return value(
        ui,
        "sorted((_b.line_offset(s.start)[0], s.props['line']['face']) "
        "for _b in [ed.buffers.get('a.txt')] for s in _b.layer('conflict'))",
    )


def status(ui: HeadlessUI) -> list[str]:
    ui.idle()
    return [item["text"] for item in ui.model.status[1]]


def resolved(who: str | None, second: str | None = None) -> str:
    """a.txt with its first conflict resolved to WHO's line ("both" for the
    two), and its second, if SECOND says how, likewise."""

    def lines(at: int, how: str | None) -> list[str]:
        ours, theirs = f"line {at}, ours", f"line {at}, theirs"
        if how is None:
            return ["<<<<<<< HEAD", ours, "=======", theirs, ">>>>>>> other"]
        return {"ours": [ours], "theirs": [theirs], "both": [ours, theirs]}[how]

    return "\n".join([BASE[0], *lines(2, who), *BASE[2:9], *lines(10, second), *BASE[10:]]) + "\n"


def test_a_file_with_conflicts_gets_the_mode_and_its_faces(ui: HeadlessUI, repo: Path) -> None:
    ui.call("project.add", str(repo))
    ui.open(repo / "a.txt")
    assert text(ui) == resolved(None)
    assert value(ui, "[m.name for m in ed.buffers.get('a.txt').minor_modes]") == ["conflict"]
    assert faces(ui)[:5] == [
        (2, "conflict-marker"), (3, "conflict-ours"), (4, "conflict-marker"),
        (5, "conflict-theirs"), (6, "conflict-marker"),
    ]  # fmt: skip
    assert len(faces(ui)) == 10
    # The status bar says how many are left, and a click on that goes to the next.
    assert "2 conflicts" in status(ui)
    item = status(ui).index("2 conflicts")
    assert ui.model.status[1][item]["command"] == "conflict.next"
    # A file without them does not get the mode.
    (repo / "plain.txt").write_text("<<<<<<< not a conflict\n")
    ui.open(repo / "plain.txt")
    assert value(ui, "ed.buffers.get('plain.txt').minor_modes") == []
    assert not any("conflict" in item for item in status(ui))


def test_a_modeline_shows_how_many_remain(tmp_path: Path) -> None:
    repo = merging(tmp_path)
    with running_engine() as path, HeadlessUI(path, rows=14, cols=90) as plain:
        plain.open(repo / "a.txt")
        assert "(Text conflict:2)" in plain.modeline or "conflict:2" in plain.modeline


def test_going_between_conflicts(ui: HeadlessUI, repo: Path) -> None:
    ui.open(repo / "a.txt")
    ui.keys("C-c", "^", "n")
    assert (line(ui), ui.message) == (2, "Conflict 1 of 2")
    ui.keys("C-c", "^", "n")
    assert (line(ui), ui.message) == (14, "Conflict 2 of 2")
    ui.keys("C-c", "^", "n")
    assert ui.message == "No more conflicts that way"
    ui.keys("C-c", "^", "p")
    assert (line(ui), ui.message) == (2, "Conflict 1 of 2")
    ui.call("conflict.previous")
    assert ui.message == "No more conflicts that way"


@pytest.mark.parametrize("which", ["ours", "theirs", "both"])
def test_each_way_of_resolving_a_conflict(ui: HeadlessUI, repo: Path, which: str) -> None:
    ui.open(repo / "a.txt")
    ui.call("conflict.next")
    ui.keys("<down>", "<down>")  # anywhere in the conflict will do
    ui.call(f"conflict.keep_{which}")
    assert text(ui) == resolved(which)
    said = {"ours": "ours", "theirs": "theirs", "both": "both sides"}[which]
    assert ui.message == f"Kept {said}. 1 conflict left."
    assert line(ui) == 2 and "1 conflict" in status(ui) and len(faces(ui)) == 5
    # One step of undo brings the whole conflict back, with its faces.
    ui.call("undo")
    assert text(ui) == resolved(None)
    wait_for(lambda: len(faces(ui)) == 10, "the conflict being marked again")
    assert "2 conflicts" in status(ui)


def test_keeping_needs_a_conflict_at_the_cursor_and_a_base_to_keep(
    ui: HeadlessUI, repo: Path
) -> None:
    ui.open(repo / "a.txt")
    ui.call("conflict.keep_ours")
    assert ui.message == "The cursor is not in a conflict" and text(ui) == resolved(None)
    ui.call("conflict.next")
    ui.call("conflict.keep_base")
    assert ui.message.startswith("This conflict does not show the base")
    assert text(ui) == resolved(None)
    ui.eval("ed.buffers.new('scratch', 'x')")
    ui.call("buffers.switch", "scratch")
    ui.call("conflict.next")
    assert ui.message == "There are no conflicts in this buffer"


def test_the_base_is_kept_where_git_wrote_it(ui: HeadlessUI, tmp_path: Path) -> None:
    repo = merging(tmp_path, "-c", "merge.conflictStyle=diff3")
    ui.open(repo / "a.txt")
    assert "||||||| " in text(ui)
    assert [face for _, face in faces(ui)[:7]] == [
        "conflict-marker", "conflict-ours", "conflict-marker", "conflict-base",
        "conflict-marker", "conflict-theirs", "conflict-marker",
    ]  # fmt: skip
    ui.call("conflict.next")
    ui.call("conflict.keep_base")
    assert text(ui).split("\n")[:3] == BASE[:3] and ui.message == "Kept the base. 1 conflict left."
    ui.call("conflict.next")
    ui.call("conflict.keep_theirs")
    assert text(ui) == "\n".join([*BASE[:9], "line 10, theirs", *BASE[10:]]) + "\n"


def test_when_none_remain_the_file_can_be_staged(ui: HeadlessUI, repo: Path) -> None:
    ui.call("project.add", str(repo))
    ui.open(repo / "a.txt")
    ui.call("conflict.next")
    ui.call("conflict.keep_ours")
    ui.call("conflict.next")
    ui.call("conflict.keep_theirs")
    assert text(ui) == resolved("ours", "theirs")
    assert ui.message == (
        "Kept theirs. No conflicts are left in a.txt. Save it, and C-c g s (git.stage) stages it."
    )
    assert not any("conflict" in item for item in status(ui))
    # The mode is on until the file is saved, so that undo shows the conflict again.
    assert value(ui, "[m.name for m in ed.buffers.get('a.txt').minor_modes]") == ["conflict"]
    ui.call("files.save")
    assert value(ui, "ed.buffers.get('a.txt').minor_modes") == []
    assert "UU a.txt" in run_git(repo, "status", "--porcelain")
    ui.keys("C-c", "g", "s")
    wait_for(lambda: "M  a.txt" in run_git(repo, "status", "--porcelain"), "git staging it")
    assert (repo / "a.txt").read_text() == resolved("ours", "theirs")


def test_markers_removed_by_hand_are_seen(ui: HeadlessUI, repo: Path) -> None:
    ui.open(repo / "a.txt")
    ui.eval("_b = ed.buffers.get('a.txt'); _b.delete(_b.line_start(2), _b.line_start(3))")
    wait_for(lambda: "1 conflict" in status(ui), "the count going down")
    assert len(faces(ui)) == 5


def test_a_conflict_at_the_end_of_a_text_with_no_line_end(ui: HeadlessUI, tmp_path: Path) -> None:
    file = tmp_path / "a.txt"
    for which, result in (("ours", "top\no"), ("theirs", "top\nt"), ("both", "top\no\nt")):
        file.write_text("top\n<<<<<<< a\no\n=======\nt\n>>>>>>> b")
        ui.open(file)
        ui.call("files.revert")
        ui.call("conflict.next")
        ui.call(f"conflict.keep_{which}")
        assert text(ui) == result, which
    # A side with nothing in it: the line end before the conflict goes too.
    file.write_text("top\n<<<<<<< a\n=======\nt\n>>>>>>> b")
    ui.call("files.revert")
    ui.call("conflict.next")
    ui.call("conflict.keep_ours")
    assert text(ui) == "top"


def test_visiting_a_file_at_its_first_conflict(ui: HeadlessUI, repo: Path) -> None:
    # What RET on a file under "Merge conflicts" in the git panel runs.
    ui.call("conflict.visit", str(repo / "a.txt"))
    assert (line(ui), ui.message) == (2, "a.txt: 2 conflicts")
    assert value(ui, "_f.focus.buffer.name") == "a.txt"
    (repo / "plain.txt").write_text("nothing\n")
    ui.call("conflict.visit", str(repo / "plain.txt"))
    assert ui.message == "plain.txt has no conflict markers"


def test_a_buffer_open_before_the_merge_gets_the_mode_when_it_is_read_again(
    ui: HeadlessUI, tmp_path: Path
) -> None:
    file = tmp_path / "a.txt"
    file.write_text("one\n")
    ui.open(file)
    assert value(ui, "ed.buffers.get('a.txt').minor_modes") == []
    file.write_text("<<<<<<< a\no\n=======\nt\n>>>>>>> b\n")
    ui.call("files.revert")
    assert value(ui, "[m.name for m in ed.buffers.get('a.txt').minor_modes]") == ["conflict"]
