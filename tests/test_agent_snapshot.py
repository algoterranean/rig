"""Snapshots of the working tree in git (doc/ACP.md 27.1): what one holds,
what it leaves as it was, the list of changes, writing a file back, and the
references.  Every repository here is made with real git in a temporary
directory, and no engine runs."""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path

import pytest

from rig.agent import snapshot

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip
REF = f"{snapshot.REFS}/key/1"


def run_git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV},
    )  # fmt: skip
    return done.stdout


@pytest.fixture(autouse=True)
def _own_git(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, setting in GIT_ENV.items():  # the user's settings do not reach these tests
        monkeypatch.setenv(name, setting)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    run_git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("alpha\n")
    (root / "b.txt").write_text("one\ntwo\nthree\n")
    (root / "tool.sh").write_text("#!/bin/sh\n")
    (root / "tool.sh").chmod(0o755)
    (root / ".gitignore").write_text("*.log\n")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    return root


def state(root: Path) -> tuple[str, ...]:
    """What a snapshot must leave as it was: the index, `HEAD`, the
    branches, the stashes and what `git status` says."""
    return (
        (root / ".git" / "index").read_bytes().hex(),
        run_git(root, "rev-parse", "HEAD"),
        run_git(root, "for-each-ref", "refs/heads", "refs/tags", "refs/stash"),
        run_git(root, "stash", "list"),
        run_git(root, "status", "--porcelain=v1", "--untracked-files=all"),
        run_git(root, "symbolic-ref", "HEAD"),
    )


def files(root: Path, what: str) -> dict[str, str]:
    """The files of the commit or tree WHAT, each with its text."""
    names = run_git(root, "ls-tree", "-r", "--name-only", what).split()
    return {name: run_git(root, "cat-file", "blob", f"{what}:{name}") for name in names}


def test_a_snapshot_holds_the_working_tree_and_changes_nothing_of_the_users(repo: Path) -> None:
    (repo / "a.txt").write_text("alpha\nbeta\n")  # changed, not staged
    (repo / "b.txt").write_text("one\n")
    run_git(repo, "add", "b.txt")  # changed and staged
    (repo / "b.txt").write_text("one\nlater\n")  # and changed again
    os.unlink(repo / "tool.sh")  # deleted
    (repo / "new.txt").write_text("untracked\n")
    (repo / "sub").mkdir()
    (repo / "sub" / "deep.txt").write_text("in a new directory\n")
    (repo / "build.log").write_text("ignored\n")
    run_git(repo, "stash", "store", "-m", "kept", run_git(repo, "stash", "create").strip())
    before = state(repo)

    found = asyncio.run(snapshot.record(repo, REF, "before turn 1"))

    assert state(repo) == before
    assert files(repo, found.commit) == {
        ".gitignore": "*.log\n",
        "a.txt": "alpha\nbeta\n",
        "b.txt": "one\nlater\n",
        "new.txt": "untracked\n",
        "sub/deep.txt": "in a new directory\n",
    }
    assert run_git(repo, "rev-parse", REF).strip() == found.commit
    assert run_git(repo, "rev-parse", f"{found.commit}^").strip() == before[1].strip()
    assert run_git(repo, "log", "-1", "--format=%an <%ae> %s", found.commit).strip() == (
        "Rig <rig@localhost> before turn 1"
    )
    assert found.skipped == ()


def test_a_snapshot_of_a_repository_with_no_commit(tmp_path: Path) -> None:
    root = (tmp_path / "fresh").resolve()
    root.mkdir()
    run_git(root, "init", "-q")
    (root / "only.txt").write_text("text\n")
    found = asyncio.run(snapshot.record(root, REF, "first"))
    assert files(root, found.commit) == {"only.txt": "text\n"}
    assert run_git(root, "status", "--porcelain=v1").strip() == "?? only.txt"


def test_a_large_untracked_file_is_left_out_and_named(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(snapshot, "MAX_UNTRACKED", 10)
    (repo / "big.bin").write_text("more than ten bytes\n")
    (repo / "small.txt").write_text("tiny\n")
    (repo / "a.txt").write_text("a tracked file is recorded whatever its size\n")
    found = asyncio.run(snapshot.record(repo, REF, "m"))
    assert found.skipped == ("big.bin",)
    assert "big.bin" not in files(repo, found.commit)
    assert files(repo, found.commit)["small.txt"] == "tiny\n"
    assert files(repo, found.commit)["a.txt"].startswith("a tracked file")


def test_a_repository_inside_the_project_is_left_out(repo: Path) -> None:
    inner = repo / "vendor"
    inner.mkdir()
    run_git(inner, "init", "-q")
    (inner / "x.txt").write_text("x\n")
    found = asyncio.run(snapshot.record(repo, REF, "m"))
    assert not any(name.startswith("vendor") for name in files(repo, found.commit))


def test_no_repository_and_no_snapshot(tmp_path: Path) -> None:
    assert asyncio.run(snapshot.top_of(tmp_path)) is None
    with pytest.raises(snapshot.Failed):
        asyncio.run(snapshot.record(tmp_path, REF, "m"))


def test_the_top_is_found_from_a_directory_inside(repo: Path) -> None:
    (repo / "sub").mkdir()
    assert asyncio.run(snapshot.top_of(repo / "sub")) == repo


def test_the_changes_since_a_snapshot(repo: Path) -> None:
    async def play() -> list[snapshot.Change]:
        first = await snapshot.record(repo, REF, "m")
        (repo / "a.txt").write_text("alpha\nbeta\ngamma\n")
        os.unlink(repo / "b.txt")
        (repo / "new.txt").write_text("1\n2\n")
        (repo / "data.bin").write_bytes(b"\x00\x01\x02")
        (repo / "tool.sh").chmod(0o644)
        (repo / "run.log").write_text("ignored\n")
        now = await snapshot.tree(repo)
        return await snapshot.changes(repo, first.commit, now.oid)

    found = {change.path: change for change in asyncio.run(play())}
    assert sorted(found) == ["a.txt", "b.txt", "data.bin", "new.txt", "tool.sh"]
    assert (found["a.txt"].status, found["a.txt"].added, found["a.txt"].removed) == ("M", 2, 0)
    assert (found["b.txt"].status, found["b.txt"].added, found["b.txt"].removed) == ("D", 0, 3)
    assert (found["new.txt"].status, found["new.txt"].added) == ("A", 2)
    assert found["data.bin"].binary and not found["a.txt"].binary
    assert (found["tool.sh"].old_mode, found["tool.sh"].new_mode) == ("100755", "100644")


def test_parse_changes() -> None:
    zero = "0" * 40
    output = "\0".join([
        f":100644 100644 {'a' * 40} {'b' * 40} M", "dir/a file.py",
        f":000000 100644 {zero} {'c' * 40} A", "new.png",
        f":160000 160000 {'d' * 40} {'e' * 40} M", "vendor/lib",
        "3\t1\tdir/a file.py", "-\t-\tnew.png", "1\t1\tvendor/lib", "",
    ])  # fmt: skip
    found = snapshot.parse_changes(output)
    assert [(c.path, c.status, c.added, c.removed) for c in found] == [
        ("dir/a file.py", "M", 3, 1),
        ("new.png", "A", None, None),
        ("vendor/lib", "M", 1, 1),
    ]
    assert found[1].binary and not found[1].submodule
    assert found[2].submodule and not found[2].binary
    assert (found[0].old, found[0].new) == ("a" * 40, "b" * 40)
    assert snapshot.parse_changes("") == []


def test_a_file_is_written_back_as_the_snapshot_has_it(repo: Path) -> None:
    os.symlink("a.txt", repo / "link")
    (repo / "bytes.bin").write_bytes(b"\xff\xfe\x00latin\xe9\n")

    async def play() -> None:
        first = await snapshot.record(repo, REF, "m")
        (repo / "a.txt").write_text("changed\n")
        os.unlink(repo / "tool.sh")
        os.unlink(repo / "link")
        (repo / "link").write_text("no link any more\n")
        (repo / "bytes.bin").write_bytes(b"other")
        (repo / "added.txt").write_text("made since\n")
        now = await snapshot.tree(repo)
        for change in await snapshot.changes(repo, first.commit, now.oid):
            if change.status == "A":
                assert snapshot.remove_file(repo / change.path)
                continue
            data = await snapshot.blob(repo, first.commit, change)
            snapshot.write_file(repo / change.path, data, change.old_mode)
        again = await snapshot.tree(repo)
        assert await snapshot.changes(repo, first.commit, again.oid) == []

    (repo / "a.txt").chmod(0o600)
    asyncio.run(play())
    assert (repo / "a.txt").read_text() == "alpha\n"
    assert (repo / "a.txt").stat().st_mode & 0o777 == 0o600  # who may read it is kept
    assert os.access(repo / "tool.sh", os.X_OK)
    assert os.readlink(repo / "link") == "a.txt"
    assert (repo / "bytes.bin").read_bytes() == b"\xff\xfe\x00latin\xe9\n"
    assert not (repo / "added.txt").exists()
    assert not snapshot.remove_file(repo / "added.txt")
    assert not list(repo.glob(".rig-restore-*"))


def test_writing_a_file_back_leaves_every_other_file_alone(repo: Path) -> None:
    # A file with the name that a restore once wrote to is somebody's file.
    other = repo / ".a.txt.rig-restore"
    other.write_text("mine\n")
    snapshot.write_file(repo / "a.txt", b"restored\n", "100644")
    assert (repo / "a.txt").read_text() == "restored\n"
    assert other.read_text() == "mine\n"
    assert sorted(path.name for path in repo.glob(".*rig-restore*")) == [".a.txt.rig-restore"]


def test_a_file_with_the_longest_name_is_written_back(repo: Path) -> None:
    # 255 bytes is the longest name on the usual filesystems: the file that
    # is written beside the target must not need a longer one.
    name = "n" * 251 + ".txt"
    snapshot.write_file(repo / name, b"restored\n", "100644")
    assert (repo / name).read_text() == "restored\n"
    assert not list(repo.glob(".rig-restore-*"))


def test_a_directory_that_became_a_link_is_outside_the_repository(
    repo: Path, tmp_path: Path
) -> None:
    (repo / "sub" / "deep").mkdir(parents=True)
    snapshot.check_inside(repo, "sub/deep/x.txt")
    snapshot.check_inside(repo, "a.txt")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (repo / "sub" / "deep").rmdir()
    os.symlink(elsewhere, repo / "sub" / "deep")
    with pytest.raises(snapshot.Failed, match="sub/deep is a symbolic link now"):
        snapshot.check_inside(repo, "sub/deep/x.txt")
    # A link that is the file itself is the repository's: it is replaced, not followed.
    snapshot.check_inside(repo, "sub/deep")


def test_a_file_gets_the_line_endings_of_a_checkout(repo: Path) -> None:
    (repo / ".gitattributes").write_text("*.txt text eol=crlf\n")
    (repo / "dos.txt").write_bytes(b"one\r\ntwo\r\n")

    async def play() -> bytes:
        first = await snapshot.record(repo, REF, "m")
        (repo / "dos.txt").write_bytes(b"gone\r\n")
        now = await snapshot.tree(repo)
        (change,) = await snapshot.changes(repo, first.commit, now.oid)
        return await snapshot.blob(repo, first.commit, change)

    assert asyncio.run(play()) == b"one\r\ntwo\r\n"


def test_references_are_forgotten_and_old_ones_swept(repo: Path) -> None:
    async def play() -> None:
        await snapshot.record(repo, f"{snapshot.REFS}/mine/1", "m")
        await snapshot.record(repo, f"{snapshot.REFS}/mine/2", "m")
        await snapshot.record(repo, f"{snapshot.REFS}/other/1", "m")
        await snapshot.record(repo, f"{snapshot.REFS}/gone/1", "m")
        names = [name for name, _ in await snapshot.refs(repo)]
        assert len(names) == 4

        # Nothing is old yet.
        assert await snapshot.sweep(repo) == 0
        # Eight days on, every reference is old: the caller's own are kept.
        later = time.time() + 8 * 86400
        assert await snapshot.sweep(repo, keep=f"{snapshot.REFS}/mine", now=later) == 2
        assert [name for name, _ in await snapshot.refs(repo)] == [
            f"{snapshot.REFS}/mine/1",
            f"{snapshot.REFS}/mine/2",
        ]
        assert await snapshot.forget(repo, f"{snapshot.REFS}/mine") == 2
        assert await snapshot.refs(repo) == []
        assert await snapshot.forget(repo, f"{snapshot.REFS}/mine") == 0

    before = run_git(repo, "for-each-ref", "refs/heads")
    asyncio.run(play())
    assert run_git(repo, "for-each-ref").strip() == before.strip()


def test_a_file_that_cannot_be_read_gives_no_snapshot_and_says_which(repo: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("root reads every file")
    (repo / "b.txt").write_text("changed\n")
    (repo / "b.txt").chmod(0o000)
    try:
        with pytest.raises(snapshot.Failed, match=r"b\.txt"):
            asyncio.run(snapshot.record(repo, REF, "m"))
    finally:
        (repo / "b.txt").chmod(0o644)
    assert asyncio.run(snapshot.refs(repo)) == []
