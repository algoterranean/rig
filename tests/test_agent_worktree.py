"""A git worktree for each session (doc/ACP.md 29).  The pure parts first,
then the worktrees themselves with a real git in a temporary directory and
no engine, and then sessions under `HeadlessUI` with the scripted agent
`tests/acpkit.py` in a project that is a real git repository."""

from __future__ import annotations

import asyncio
import errno
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import test_session as kept
import vendorkit
from test_agent import (
    WORKBENCH,
    S,
    define,
    prepare,
    recorded,
    send,
    text,
    trust,
    until,
    value,
    wait_for,
)
from test_agent_tools import call

from rig.agent import worktree
from rig.agent.worktree import Record, State
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip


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


def make_repo(root: Path) -> Path:
    root.mkdir(parents=True)
    run_git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("alpha\n")
    (root / "sub").mkdir()
    (root / "sub" / "b.txt").write_text("one\ntwo\n")
    (root / ".gitignore").write_text("*.log\n.env\n")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return make_repo((tmp_path / "alpha").resolve())


def branches(root: Path) -> list[str]:
    return run_git(root, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()


def commit(root: Path, name: str, text: str) -> str:
    (root / name).write_text(text)
    run_git(root, "add", name)
    run_git(root, "commit", "-q", "-m", f"change {name}")
    return run_git(root, "rev-parse", "HEAD").strip()


# -- the pure parts ------------------------------------------------------------------------


def test_the_default_name_is_the_agent_and_the_lowest_free_number() -> None:
    assert worktree.first_free("claude", set()) == "claude-1"
    assert worktree.first_free("claude", {"claude-1", "claude-2", "codex-3"}) == "claude-3"
    # A name that is taken as a directory is taken, whatever branch is in it.
    assert worktree.first_free("claude", {"claude-1", "main"}) == "claude-2"
    assert worktree.first_free("", set()) == "agent-1"
    # An agent's name is any key of the user's table, and a branch's name is not.
    assert worktree.first_free("my agent", {"my-agent-1"}) == "my-agent-2"
    assert worktree.first_free("team/claude", set()) == "team-claude-1"
    assert worktree.stem(" -a~b^c:d?e*f[g\\h..i@{j}.lock. ") == "a-b-c-d-e-f-g-h.i-j-.lock"
    assert worktree.stem("größer.2") == "größer.2"
    assert worktree.stem("~^:") == "agent"


def test_the_default_name_of_any_agent_is_a_name_that_git_takes(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        for agent in (
            "my agent",
            "-x",
            ".hidden",
            "a..b",
            "a~b^c:d",
            "x@{y}",
            "end.",
            "a\\b",
            "?*[",
        ):
            name = await worktree.default_name(where, agent)
            assert await worktree.valid(repo, name), (agent, name)
        record = await worktree.add(
            where, await worktree.default_name(where, "my agent"), "my agent"
        )
        assert (record.branch, Path(record.path).name) == ("my-agent-1", "my-agent-1")
        assert await worktree.default_name(where, "my agent") == "my-agent-2"

    asyncio.run(go())


def test_the_directory_of_a_branch_with_a_slash() -> None:
    assert worktree.directory_name("alg-61-the-board") == "alg-61-the-board"
    assert worktree.directory_name("fix/tab/order") == "fix-tab-order"


def test_the_words_for_where_the_work_is() -> None:
    assert worktree.work(State("b", "1", 0, 0)) == "nothing of its own"
    assert worktree.work(State("b", "1", 3, 2)) == "2 commits, 3 files not committed"
    assert (
        worktree.work(State("b", "1", 1, 1, "origin/b", 0))
        == "1 commit, pushed, 1 file not committed"
    )
    assert worktree.work(State("b", "1", 0, 5, "origin/b", 2)) == "5 commits, 2 not pushed"
    assert worktree.work(State(None, "1", 0, 1, loose=True)) == "1 commit, on no branch"


def test_why_a_worktree_is_kept_and_what_removing_it_would_lose() -> None:
    clean = State("b", "1", 0, 0)
    assert worktree.kept_because(clean) is None
    assert worktree.lost(clean) is None
    # Commits on a branch keep a worktree, and are not lost with it.
    ahead = State("b", "1", 0, 2)
    assert worktree.kept_because(ahead) == "2 commits are not in the project's branch"
    assert worktree.lost(ahead) is None
    changed = State("b", "1", 1, 2)
    assert worktree.kept_because(changed) == "1 file has changes that are not committed"
    assert worktree.lost(changed) == "1 file has changes that are not committed"
    assert worktree.kept_because(clean, unsaved=2) == "2 buffers have changes that are not saved"
    assert worktree.lost(State(None, "1", 2, 1, loose=True), unsaved=1) == (
        "2 files have changes that are not committed, and "
        "1 buffer has changes that are not saved, and its commits are on no branch"
    )


def test_the_lines_of_the_list() -> None:
    assert worktree.lines(
        [
            ("claude-2", "claude<2>", "working", "2 commits, 3 files not committed"),
            ("alg-61-board", "", "no session", "5 commits, pushed"),
        ]
    ) == [
        "  claude-2      claude<2>  working     2 commits, 3 files not committed",
        "  alg-61-board             no session  5 commits, pushed",
    ]
    assert worktree.lines([]) == []


def test_what_a_worktree_is_called_in_the_list() -> None:
    record = Record(
        "/p", "/p.worktrees/claude-1", "/p.worktrees/claude-1", "claude-1", True, "1", "claude", 0.0
    )
    assert worktree.label(record, State("claude-1", "1", 0, 0)) == "claude-1"
    assert worktree.label(record, State("alg-61", "1", 0, 0)) == "alg-61 [claude-1]"
    assert worktree.label(record, State(None, "1", 0, 0)) == "(no branch) [claude-1]"
    assert worktree.label(record, None) == "claude-1"


def test_what_git_status_says_of_a_worktree() -> None:
    said = (
        "# branch.oid 1234\n# branch.head claude-1\n# branch.upstream origin/claude-1\n"
        "# branch.ab +2 -0\n1 .M N... 100644 100644 100644 a b a.txt\n? new.txt\n"
    )
    assert worktree.parse_status(said) == ("claude-1", "1234", "origin/claude-1", 2, 2)
    assert worktree.parse_status("# branch.oid (initial)\n# branch.head (detached)\n") == (
        None, None, None, 0, 0,
    )  # fmt: skip


# -- with a real git -----------------------------------------------------------------------


def test_a_worktree_is_made_on_a_new_branch_beside_the_repository(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        assert where.home == repo.parent / "alpha.worktrees"
        assert await worktree.default_name(where, "claude") == "claude-1"
        record = await worktree.add(where, "claude-1", "claude")
        path = Path(record.path)
        assert path == repo.parent / "alpha.worktrees" / "claude-1"
        assert record.root == record.path and record.new_branch
        assert (path / "a.txt").read_text() == "alpha\n"
        # The branch starts at the project's commit, and the project is as it was.
        head = run_git(repo, "rev-parse", "HEAD").strip()
        assert record.start == head == run_git(path, "rev-parse", "HEAD").strip()
        assert run_git(path, "symbolic-ref", "--short", "HEAD").strip() == "claude-1"
        assert run_git(repo, "symbolic-ref", "--short", "HEAD").strip() == "main"
        assert run_git(repo, "status", "--porcelain").strip() == ""
        # The record is read back from git's own directory for the worktree.
        assert worktree.read(path) == record
        assert await worktree.records(repo) == [record]
        # A second session gets a second name.
        assert await worktree.default_name(where, "claude") == "claude-2"
        second = await worktree.add(where, "claude-2", "claude")
        assert [r.name for r in await worktree.records(repo)] == ["claude-1", "claude-2"]
        assert Path(second.path).is_dir()

    asyncio.run(go())


def test_what_is_not_committed_in_the_project_is_not_in_the_worktree(repo: Path) -> None:
    (repo / "a.txt").write_text("alpha\nnot committed\n")
    (repo / "new.txt").write_text("untracked\n")
    (repo / "x.log").write_text("ignored\n")

    async def go() -> None:
        assert await worktree.changed(repo) == 2
        record = await worktree.add(await worktree.place(repo), "kit-1", "kit")
        path = Path(record.path)
        assert (path / "a.txt").read_text() == "alpha\n"
        assert not (path / "new.txt").exists()
        assert (repo / "a.txt").read_text() == "alpha\nnot committed\n"

    asyncio.run(go())


def test_a_project_inside_its_repository_gets_the_matching_directory(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo / "sub")
        assert where.top == repo and where.project == repo / "sub"
        record = await worktree.add(where, "kit-1", "kit")
        assert Path(record.root) == repo.parent / "alpha.worktrees" / "kit-1" / "sub"
        assert (Path(record.root) / "b.txt").is_file()
        assert record.project == str(repo / "sub")

    asyncio.run(go())


def test_a_slash_in_the_branch_and_another_directory_for_the_worktrees(
    repo: Path, tmp_path: Path
) -> None:
    async def go() -> None:
        where = await worktree.place(repo, tmp_path / "elsewhere")
        # The directory is for many repositories, so its name tells this one from
        # another `alpha`: by 8 characters that stand for its path.
        assert where.home.parent == tmp_path.resolve() / "elsewhere"
        assert re.fullmatch(r"alpha-[0-9a-f]{8}\.worktrees", where.home.name)
        assert (await worktree.place(repo, tmp_path / "elsewhere")).home == where.home
        record = await worktree.add(where, "fix/tab-order", "kit")
        assert Path(record.path) == where.home / "fix-tab-order"
        assert "fix/tab-order" in branches(repo)
        assert worktree.label(record, await worktree.state(record)) == "fix/tab-order"

    asyncio.run(go())


def test_a_worktree_starts_at_the_commit_that_is_checked_out_when_it_is_made(
    repo: Path,
) -> None:
    async def go() -> None:
        # The place is asked for before the questions, which may stay open.
        where = await worktree.place(repo)
        new = commit(repo, "a.txt", "alpha\nbeta\n")
        record = await worktree.add(where, "kit-1", "kit")
        assert record.start == new != where.head
        assert (Path(record.path) / "a.txt").read_text() == "alpha\nbeta\n"
        assert (await worktree.state(record, new)).ahead == 0

    asyncio.run(go())


def test_no_worktree_is_made_of_a_commit_or_a_branch_that_lacks_the_projects_directory(
    repo: Path,
) -> None:
    async def go() -> None:
        run_git(repo, "branch", "old")
        (repo / "new").mkdir()
        commit(repo, "new/c.txt", "c\n")
        where = await worktree.place(repo / "new")
        # A branch that was made before the directory was.
        with pytest.raises(worktree.Failed, match="the branch old does not hold new"):
            await worktree.add(where, "old", "kit")
        assert not where.home.exists() and branches(repo) == ["main", "old"]
        # The directory is taken out of the project after the place was asked for.
        run_git(repo, "rm", "-rq", "new")
        run_git(repo, "commit", "-q", "-m", "without new")
        with pytest.raises(worktree.Failed, match="the last commit does not hold new"):
            await worktree.add(where, "kit-1", "kit")
        assert not where.home.exists() and branches(repo) == ["main", "old"]
        assert await worktree.records(repo) == []

    asyncio.run(go())


def test_a_relative_directory_for_the_worktrees_is_refused(repo: Path) -> None:
    async def go() -> None:
        with pytest.raises(worktree.Failed, match="worktrees, is not an absolute path"):
            await worktree.place(repo, Path("worktrees"))
        where = await worktree.place(repo, Path("~/trees"))
        assert where.home.parent == Path.home().resolve() / "trees"

    asyncio.run(go())


def test_two_repositories_of_one_name_do_not_share_a_directory_for_their_worktrees(
    repo: Path, tmp_path: Path
) -> None:
    async def go() -> None:
        other = make_repo((tmp_path / "elsewhere" / "alpha").resolve())
        trees = tmp_path / "trees"
        first, second = await worktree.place(repo, trees), await worktree.place(other, trees)
        assert first.home != second.home and first.home.parent == second.home.parent
        # Each has its own names: the same one is free in both.
        one = await worktree.add(first, "kit-1", "kit")
        assert await worktree.default_name(second, "kit") == "kit-1"
        two = await worktree.add(second, "kit-1", "kit")
        assert Path(one.path).parent == first.home and Path(two.path).parent == second.home
        assert await worktree.records(repo) == [one] and await worktree.records(other) == [two]
        # Beside a repository its name is its own, and the directory has no mark.
        assert (await worktree.place(other)).home == other.parent / "alpha.worktrees"

    asyncio.run(go())


def test_an_existing_branch_is_checked_out_and_never_deleted(repo: Path) -> None:
    run_git(repo, "branch", "earlier")

    async def go() -> None:
        where = await worktree.place(repo)
        record = await worktree.add(where, "earlier", "kit")
        assert not record.new_branch
        assert run_git(Path(record.path), "symbolic-ref", "--short", "HEAD").strip() == "earlier"
        # The branch that the project's own tree has checked out is refused by git.
        with pytest.raises(worktree.Failed, match="already"):
            await worktree.add(where, "main", "kit")
        assert not (where.home / "main").exists()
        assert not await worktree.remove(record)
        assert "earlier" in branches(repo)

    asyncio.run(go())


def test_a_first_worktree_that_git_refuses_leaves_no_directory(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        # The project's own tree has `main` checked out, so git refuses it.
        with pytest.raises(worktree.Failed, match="already"):
            await worktree.add(where, "main", "kit")
        assert not where.home.exists()
        assert await worktree.records(repo) == []

    asyncio.run(go())


def slow_checkout(repo: Path) -> Path:
    """Make git wait at the end of a checkout in REPO, when the worktree, its
    branch and git's entry for it are all made.  The hook is returned."""
    hook = repo / ".git" / "hooks" / "post-checkout"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nsleep 30\n")
    hook.chmod(0o755)
    return hook


def nothing_left(repo: Path, where: worktree.Place) -> bool:
    """Whether a worktree that was not finished left nothing behind."""
    listed = run_git(repo, "worktree", "list", "--porcelain").count("worktree ")
    entries = repo / ".git" / "worktrees"
    return (
        not where.home.exists()
        and branches(repo) == ["main"]
        and listed == 1
        and not (entries.is_dir() and any(entries.iterdir()))
    )


def test_a_worktree_that_git_did_not_finish_in_time_is_taken_away(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = slow_checkout(repo)
    monkeypatch.setattr(worktree, "_ADD_TIMEOUT", 1.0)

    async def go() -> None:
        where = await worktree.place(repo)
        # Git is killed at the time limit, with the worktree half made.
        with pytest.raises(worktree.Failed, match="did not finish"):
            await worktree.add(where, "kit-1", "kit")
        assert nothing_left(repo, where)
        # The name is free again.
        hook.unlink()
        record = await worktree.add(where, "kit-1", "kit")
        assert await worktree.records(repo) == [record]

    asyncio.run(go())


def test_a_worktree_whose_making_is_cancelled_is_taken_away(repo: Path) -> None:
    slow_checkout(repo)

    async def go() -> None:
        where = await worktree.place(repo)
        making = asyncio.ensure_future(worktree.add(where, "kit-1", "kit"))
        while not ((where.path("kit-1") / "a.txt").exists() and "kit-1" in branches(repo)):
            await asyncio.sleep(0.02)
        making.cancel()
        with pytest.raises(asyncio.CancelledError):
            await making
        assert nothing_left(repo, where)

    asyncio.run(go())


def test_two_worktrees_of_one_name_at_once_make_one_and_leave_it(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        # Both ask before either has made anything, as two engines may.
        made = await asyncio.gather(
            worktree.add(where, "kit-1", "kit"),
            worktree.add(where, "kit-1", "kit"),
            return_exceptions=True,
        )
        records = [found for found in made if isinstance(found, Record)]
        refused = [found for found in made if isinstance(found, worktree.Failed)]
        assert len(records) == 1 and len(refused) == 1
        assert "is there already" in str(refused[0])
        # The one that was refused took nothing of the other's away.
        path = Path(records[0].path)
        assert (path / "a.txt").read_text() == "alpha\n"
        assert worktree.read(path) == records[0]
        assert await worktree.records(repo) == records
        assert run_git(path, "symbolic-ref", "--short", "HEAD").strip() == "kit-1"

    asyncio.run(go())


def test_the_lock_of_a_new_worktree_is_held_before_its_record_is_written(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[bool] = []
    write = worktree.write

    def watched(record: Record) -> None:
        # What another engine would find at the moment that the record appears.
        seen.append(worktree.locked(record))
        write(record)

    monkeypatch.setattr(worktree, "write", watched)

    async def go() -> None:
        mine: dict[str, int] = {}
        record = await worktree.add(await worktree.place(repo), "kit-1", "kit", locks=mine)
        assert seen == [True] and list(mine) == [record.path]
        assert worktree.locked(record)
        worktree.unlock(mine.pop(record.path))
        assert not worktree.locked(record)

    asyncio.run(go())


def test_a_file_system_with_no_locks_is_not_another_engine(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def go() -> None:
        record = await worktree.add(await worktree.place(repo), "kit-1", "kit")

        def unsupported(fd: int, how: int) -> None:
            raise OSError(errno.ENOLCK, "No locks available")

        # As some network mounts answer: nothing can be held, and nothing is held.
        monkeypatch.setattr(worktree.fcntl, "flock", unsupported)
        assert worktree.lock(record) == worktree.NO_LOCK
        assert not worktree.locked(record)

        def busy(fd: int, how: int) -> None:
            raise BlockingIOError(errno.EWOULDBLOCK, "Resource temporarily unavailable")

        monkeypatch.setattr(worktree.fcntl, "flock", busy)
        assert worktree.lock(record) is None and worktree.locked(record)

    asyncio.run(go())


def test_names_that_cannot_be_used(repo: Path, tmp_path: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        for name in ("", "two words", "bad..name", "-x"):
            with pytest.raises(worktree.Failed, match="not a valid name"):
                await worktree.add(where, name, "kit")
        where.path("taken").mkdir(parents=True)
        with pytest.raises(worktree.Failed, match="is there already"):
            await worktree.add(where, "taken", "kit")
        assert branches(repo) == ["main"]
        # A directory that is in no repository, and a repository with no commit.
        plain = tmp_path / "plain"
        plain.mkdir()
        with pytest.raises(worktree.Failed, match="not in a git repository"):
            await worktree.place(plain)
        run_git(plain, "init", "-q")
        with pytest.raises(worktree.Failed, match="no commit yet"):
            await worktree.place(plain)
        # Git takes `@{-1}` for the branch that was checked out before, which is no name.
        run_git(repo, "switch", "-q", "-c", "other")
        run_git(repo, "switch", "-q", "main")
        assert run_git(repo, "check-ref-format", "--branch", "@{-1}").strip() == "other"
        assert not await worktree.valid(repo, "@{-1}") and await worktree.valid(repo, "other")
        with pytest.raises(worktree.Failed, match="not a valid name"):
            await worktree.add(where, "@{-1}", "kit")
        assert branches(repo) == ["main", "other"] and not where.path("@{-1}").exists()

    asyncio.run(go())


def test_a_worktree_whose_record_cannot_be_written_is_not_left_behind(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full(record: Record) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(worktree, "write", full)

    async def go() -> None:
        where = await worktree.place(repo)
        # Without a record the worktree would be one that Rig never lists or removes.
        with pytest.raises(worktree.Failed, match="record .* could not be written: No space left"):
            await worktree.add(where, "kit-1", "kit")
        assert not where.home.exists() and branches(repo) == ["main"]
        assert run_git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
        # A branch that was there before is checked out no longer, and stays.
        run_git(repo, "branch", "earlier")
        with pytest.raises(worktree.Failed, match="could not be written"):
            await worktree.add(where, "earlier", "kit")
        assert branches(repo) == ["earlier", "main"]

    asyncio.run(go())


def test_a_commit_of_the_worktree_is_on_its_branch_in_the_project(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        record = await worktree.add(where, "kit-1", "kit")
        path = Path(record.path)
        made = commit(path, "a.txt", "alpha\nbeta\n")
        # The work came back as a branch: the project's repository has the commit.
        assert run_git(repo, "rev-parse", "kit-1").strip() == made
        assert run_git(repo, "show", "kit-1:a.txt") == "alpha\nbeta\n"
        assert (repo / "a.txt").read_text() == "alpha\n"
        found = await worktree.state(record, where.head)
        assert (found.branch, found.changed, found.ahead, found.loose) == ("kit-1", 0, 1, False)
        assert worktree.kept_because(found) == "1 commit is not in the project's branch"

    asyncio.run(go())


def test_what_a_worktree_holds(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        record = await worktree.add(where, "kit-1", "kit")
        path = Path(record.path)
        assert worktree.kept_because(await worktree.state(record, where.head)) is None
        # A file that git ignores is not work.
        (path / ".env").write_text("SECRET=1\n")
        (path / "x.log").write_text("log\n")
        assert (await worktree.state(record, where.head)).changed == 0
        (path / "a.txt").write_text("changed\n")
        (path / "new.txt").write_text("untracked\n")
        found = await worktree.state(record, where.head)
        assert (found.changed, found.ahead) == (2, 0)
        # A detached HEAD with a commit that no branch holds.
        run_git(path, "checkout", "-q", "--detach")
        commit(path, "new.txt", "committed\n")
        run_git(path, "checkout", "-q", "--", "a.txt")
        found = await worktree.state(record, where.head)
        assert (found.branch, found.changed, found.ahead, found.loose) == (None, 0, 1, True)
        assert worktree.lost(found) == "its commits are on no branch"
        assert worktree.label(record, found) == "(no branch) [kit-1]"

    asyncio.run(go())


def test_a_worktree_with_work_is_not_removed_unless_forced(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        record = await worktree.add(where, "kit-1", "kit")
        path = Path(record.path)
        (path / "new.txt").write_text("untracked\n")
        with pytest.raises(worktree.Failed, match="modified or untracked"):
            await worktree.remove(record)
        assert (path / "new.txt").read_text() == "untracked\n"
        assert worktree.read(path) == record
        # With the user's say-so it goes, and its branch with it: nothing was committed.
        assert await worktree.remove(record, force=True)
        assert not path.exists() and not where.home.exists()
        assert branches(repo) == ["main"]
        assert await worktree.records(repo) == []

    asyncio.run(go())


def test_removing_keeps_a_branch_that_holds_commits(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        first = await worktree.add(where, "kit-1", "kit")
        second = await worktree.add(where, "kit-2", "kit")
        made = commit(Path(first.path), "a.txt", "alpha\nbeta\n")
        (Path(first.path) / ".env").write_text("ignored, and gone with the directory\n")
        # The branch is the work: it stays, and the directory of the other worktree too.
        assert not await worktree.remove(first)
        assert not Path(first.path).exists() and Path(second.path).is_dir()
        assert run_git(repo, "rev-parse", "kit-1").strip() == made
        # Once the project's branch has the commit, the branch goes with the worktree.
        run_git(repo, "merge", "-q", "--ff-only", "kit-1")
        third = await worktree.add(where, "kit-3", "kit")
        merged = await worktree.head_of(repo)
        assert merged == made
        assert worktree.kept_because(await worktree.state(third, merged)) is None
        assert await worktree.remove(third)
        assert await worktree.remove(second)
        assert branches(repo) == ["kit-1", "main"]
        assert not where.home.exists()

    asyncio.run(go())


def test_a_branch_that_another_tree_has_checked_out_is_not_deleted(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        record = await worktree.add(where, "kit-1", "kit")
        path = Path(record.path)
        made = commit(path, "a.txt", "alpha\nbeta\n")
        # The worktree leaves its branch, and the user checks the branch out
        # in the project's tree to look at the work.
        run_git(path, "switch", "-q", "--detach")
        run_git(repo, "checkout", "-q", "kit-1")
        base = await worktree.head_of(repo)
        assert base == made
        # The project's branch holds every commit, so the worktree may go.
        assert worktree.kept_because(await worktree.state(record, base)) is None
        # Its branch stays: the project's tree is on it.
        assert not await worktree.remove(record)
        assert not path.exists() and "kit-1" in branches(repo)
        assert run_git(repo, "symbolic-ref", "--short", "HEAD").strip() == "kit-1"
        assert run_git(repo, "rev-parse", "HEAD").strip() == made
        assert run_git(repo, "status", "--porcelain").strip() == ""

    asyncio.run(go())


def test_a_branch_is_not_deleted_when_the_project_is_detached_at_its_tip(repo: Path) -> None:
    async def go() -> None:
        where = await worktree.place(repo)
        record = await worktree.add(where, "kit-1", "kit")
        made = commit(Path(record.path), "a.txt", "alpha\nbeta\n")
        # The user looks at the work in the project's tree, which git lets
        # them do only with a detached HEAD while the worktree has the branch.
        run_git(repo, "checkout", "-q", "--detach", "kit-1")
        base = await worktree.head_of(repo)
        assert base == made
        # The commit that the project's tree is at holds every commit, so the
        # worktree may go.  No other branch holds them, so the branch stays.
        assert worktree.kept_because(await worktree.state(record, base)) is None
        assert not await worktree.remove(record)
        assert run_git(repo, "rev-parse", "kit-1").strip() == made
        run_git(repo, "checkout", "-q", "main")
        assert run_git(repo, "branch", "--contains", made, "--format=%(refname:short)").split() == [
            "kit-1"
        ]

    asyncio.run(go())


def test_a_project_whose_directory_the_last_commit_lacks_gets_no_worktree(repo: Path) -> None:
    (repo / "fresh").mkdir()
    (repo / "fresh" / "notes.txt").write_text("not committed\n")

    async def go() -> None:
        # A worktree would not have the directory that the session is to work in.
        with pytest.raises(worktree.Failed, match="the last commit does not hold fresh"):
            await worktree.place(repo / "fresh")
        assert (await worktree.place(repo / "sub")).project == repo / "sub"

    asyncio.run(go())


def test_a_worktree_of_the_users_own_has_no_record(repo: Path, tmp_path: Path) -> None:
    own = tmp_path / "own"
    run_git(repo, "worktree", "add", "-q", "-b", "mine", str(own))

    async def go() -> None:
        assert worktree.read(own) is None
        assert worktree.read(repo) is None
        assert worktree.read(tmp_path / "nothing") is None
        record = await worktree.add(await worktree.place(repo), "kit-1", "kit")
        assert await worktree.records(repo) == [record]
        # The same list from inside a worktree, and none outside a repository.
        assert await worktree.records(own) == [record]
        assert await worktree.records(tmp_path) == []

    asyncio.run(go())


HOLD = (
    "import fcntl, os, sys, time\n"
    "fd = os.open(sys.argv[1], os.O_RDWR | os.O_CREAT, 0o600)\n"
    "fcntl.flock(fd, fcntl.LOCK_EX)\nprint('held', flush=True)\ntime.sleep(60)\n"
)


def another_engine(tree: Path) -> subprocess.Popen[str]:
    """A process that holds the lock of the worktree at TREE, as an engine
    with a session in it does."""
    record = worktree.read(tree)
    assert record is not None
    file = Path(record.admin) / worktree.LOCK
    child = subprocess.Popen(
        [sys.executable, "-c", HOLD, str(file)], stdout=subprocess.PIPE, text=True
    )
    assert child.stdout is not None and child.stdout.readline().strip() == "held"
    return child


def gone(child: subprocess.Popen[str]) -> None:
    """Kill CHILD, as an engine is killed: it tidies nothing up."""
    child.kill()
    child.wait()
    if child.stdout is not None:
        child.stdout.close()


def test_an_engine_holds_the_lock_of_a_worktree_and_a_dead_one_leaves_none(repo: Path) -> None:
    async def go() -> None:
        record = await worktree.add(await worktree.place(repo), "kit-1", "kit")
        tree = Path(record.path)
        assert not worktree.locked(record)
        fd = worktree.lock(record)
        assert fd is not None and fd != worktree.NO_LOCK
        # A second descriptor is refused, in this process as in another.
        assert worktree.lock(record) is None and worktree.locked(record)
        worktree.unlock(fd)
        assert not worktree.locked(record)
        # Another process holds it.  When that process is killed, nothing is left
        # of its claim: no number of a process is kept, and none is asked about.
        child = another_engine(tree)
        try:
            assert worktree.locked(record) and worktree.lock(record) is None
        finally:
            gone(child)
        assert not worktree.locked(record)
        assert "pid" not in json.loads((Path(record.admin) / worktree.RECORD).read_text())
        # The lock is in git's directory for the worktree, and goes with it.
        assert await worktree.remove(record)
        assert worktree.lock(record) == worktree.NO_LOCK

    asyncio.run(go())


def test_a_question_about_the_lock_keeps_no_session_out(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def go() -> None:
        record = await worktree.add(await worktree.place(repo), "kit-1", "kit")
        # What `locked` holds for a moment in another engine that lists the worktrees.
        asking = os.open(Path(record.admin) / worktree.LOCK, os.O_RDWR | os.O_CREAT, 0o600)
        worktree.fcntl.flock(asking, worktree.fcntl.LOCK_SH | worktree.fcntl.LOCK_NB)
        # Two engines that ask at once: neither takes the other for a session.
        assert not worktree.locked(record)
        # Asked for once, the lock is refused.  With a wait it is asked for a
        # second time, and the question is over by then.
        assert worktree.lock(record) is None
        waits: list[float] = []

        def over(seconds: float) -> None:
            waits.append(seconds)
            os.close(asking)

        monkeypatch.setattr(worktree.time, "sleep", over)
        fd = worktree.lock(record, wait=worktree.PROBE)
        assert waits == [worktree.PROBE] and fd is not None and fd != worktree.NO_LOCK
        assert worktree.locked(record)
        # The lock of a session is refused after the wait as before it.
        monkeypatch.setattr(worktree.time, "sleep", waits.append)
        assert worktree.lock(record, wait=worktree.PROBE) is None
        assert waits == [worktree.PROBE, worktree.PROBE]
        worktree.unlock(fd)
        assert not worktree.locked(record)

    asyncio.run(go())


# -- sessions, under HeadlessUI with the scripted agent -------------------------------------

FIRST = "_agent.sessions()[0]"
LIST = "ed.buffers.get('*agent worktrees: alpha*')"


@pytest.fixture
def engine(tmp_path: Path) -> Iterator[Any]:
    env = {"RIG_DATA_DIR": str(tmp_path / "data"), "SHELL": "/bin/sh", **GIT_ENV}
    with running_engine(env=env) as path:
        yield path


@pytest.fixture
def ui(engine: Any, repo: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=30, cols=110, attach=WORKBENCH) as session:
        prepare(session)
        session.call("project.add", str(repo))
        define(session)
        trust(session, repo)
        yield session


def home(repo: Path) -> Path:
    return repo.parent / "alpha.worktrees"


def held(tree: Path) -> bool:
    """Whether an engine holds the lock of the worktree at TREE."""
    record = worktree.read(tree)
    return record is not None and worktree.locked(record)


def ask_for(ui: HeadlessUI, *words: str) -> None:
    """Run `agent.new` as a person does, so that its questions are asked."""
    ui.keys("M-x")
    ui.type("agent.new")
    ui.keys("<return>")
    for word in words:
        ui.type(word)
        ui.keys("<return>")


def asked(ui: HeadlessUI, question: str) -> None:
    """Wait for QUESTION in the prompt area: git may run before it is asked."""
    until(ui, lambda: bool(ui.prompt_label()))
    assert ui.prompt_label() == question


def new_in_worktree(ui: HeadlessUI, name: str) -> None:
    """Start a session in a new worktree whose branch is NAME, and wait for its agent."""
    count = value(ui, "len(_agent.sessions())")
    ui.call("agent.new", "kit", name)
    until(ui, lambda: value(ui, "len(_agent.sessions())") == count + 1)
    wait_for(ui, "idle")


def turn(ui: HeadlessUI, prompt: str, session: str = S) -> None:
    """Send PROMPT from the input cell of SESSION and wait for the turn to end."""
    ui.eval(f"_agent._show({session})")
    ui.eval(f"_f.focus_view({session}.cell.view)")
    send(ui, prompt)
    until(ui, lambda: prompt.split()[0] in text(ui, session))
    wait_for(ui, "idle", session)


def close(ui: HeadlessUI, session: str = S) -> None:
    ui.eval(f"ed.buffers.kill({session}.buffer)")
    ui.idle()


def review(ui: HeadlessUI, session: str) -> str:
    """The list of what the last turn of SESSION changed."""
    ui.eval(f"_agent._show({session})")
    ui.eval(f"_f.focus_view({session}.cell.view)")
    ui.call("agent.review")
    name = value(ui, f"'*agent review: ' + {session}.label + '*'")
    until(ui, lambda: value(ui, f"_f.focus.buffer.name == {name!r}"))
    return value(ui, "_f.focus.buffer.text")


def show_list(ui: HeadlessUI) -> str:
    ui.call("agent.worktrees")
    until(ui, lambda: value(ui, f"{LIST} is not None and _f.focus.buffer is {LIST}"))
    return value(ui, f"{LIST}.text")


def on_row(ui: HeadlessUI, words: str) -> None:
    """Put the cursor of the list, which has the keyboard, on the line of WORDS."""
    ui.eval(f"_f.focus_view(next(v for v in _f.views.values() if v.buffer is {LIST}))")
    at = value(ui, f"{LIST}.text").index(words)
    ui.eval(f"_f.focus.selections.set([({at}, {at})])")
    ui.idle()


def test_a_second_session_is_offered_a_worktree_and_neither_sees_the_others_edit(
    ui: HeadlessUI, repo: Path
) -> None:
    # The first session of a project works in the project's own tree, and nothing is asked.
    ui.call("agent.new", "kit")
    wait_for(ui, "idle")
    assert value(ui, f"(str({S}.root), {S}.worktree)") == (str(repo), None)
    # A second one is asked about.  `n` shares the tree, and anything else starts nothing.
    ask_for(ui, "kit")
    asked(
        ui,
        "kit is at work in this project. Give the new session a worktree of its own? (y yes, n no) ",
    )
    ui.type("q")
    ui.keys("<return>")
    assert "No session was started" in ui.message
    assert value(ui, "len(_agent.sessions())") == 1
    ask_for(ui, "kit")
    until(ui, lambda: bool(ui.prompt_label()))
    ui.type("y")
    ui.keys("<return>")
    asked(ui, "Branch of the worktree (default kit-1): ")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 2)
    wait_for(ui, "idle")
    tree = home(repo) / "kit-1"
    assert value(ui, f"(str({S}.root), str({S}.worktree))") == (str(tree), str(tree))
    # It is a session of the project that it was started from, on a branch of its own.
    assert value(ui, f"{S}.workspace is {FIRST}.workspace and {S}.workspace.name") == "alpha"
    assert value(ui, f"_agent.project_and_branch({S})") == "alpha·kit-1"
    assert run_git(tree, "symbolic-ref", "--short", "HEAD").strip() == "kit-1"
    assert str(tree) in text(ui).splitlines()[0].replace("~", str(Path.home()))
    # Each agent changes the same file, and neither sees what the other wrote.
    turn(ui, "change a.txt")
    turn(ui, "change a.txt sub/b.txt")
    assert (tree / "a.txt").read_text() == "changed by the agent, 2\n"
    assert (repo / "a.txt").read_text() == "alpha\n"
    turn(ui, "change a.txt new.txt", FIRST)
    assert (repo / "a.txt").read_text() == "changed by the agent, 1\n"
    assert (tree / "a.txt").read_text() == "changed by the agent, 2\n"
    assert not (tree / "new.txt").exists()
    # The review of each lists its own changes, and no session shares a tree.
    mine = review(ui, FIRST)
    assert [line.split()[:2] for line in mine.splitlines()[2:]] == [
        ["M", "a.txt"],
        ["A", "new.txt"],
    ]
    theirs = review(ui, S)
    assert [line.split()[:2] for line in theirs.splitlines()[2:]] == (
        [["M", "a.txt"], ["M", "sub/b.txt"]]
    )
    assert "Another session works" not in mine + theirs
    # A buffer with unsaved text is asked about by the session whose tree it is in.
    ui.open(repo / "sub" / "b.txt")
    ui.type("x")
    assert value(ui, f"[b.name for b in _agent.unsaved({FIRST})]") == ["b.txt"]
    assert value(ui, f"_agent.unsaved({S})") == []
    ui.open(tree / "sub" / "b.txt")
    ui.type("y")
    assert value(ui, f"[str(b.file) for b in _agent.unsaved({S})]") == [str(tree / "sub" / "b.txt")]
    assert value(ui, f"[b.name for b in _agent.unsaved({FIRST})]") == ["b.txt"]
    # The file of the worktree is a buffer of the project.
    assert value(ui, "ed.workspaces.of(_f.focus.buffer).name") == "alpha"


def test_a_shared_tree_is_said_in_the_review(ui: HeadlessUI, repo: Path) -> None:
    ui.call("agent.new", "kit")
    wait_for(ui, "idle")
    ask_for(ui, "kit")
    until(ui, lambda: bool(ui.prompt_label()))
    ui.type("n")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 2)
    wait_for(ui, "idle")
    assert value(ui, f"(str({S}.root), {S}.worktree)") == (str(repo), None)
    turn(ui, "change a.txt")
    assert "Another session works in this directory." in review(ui, S)
    assert not home(repo).exists()


def test_the_option_says_whether_a_worktree_is_made(ui: HeadlessUI, repo: Path) -> None:
    ui.eval("ed.options.agent_worktree = 'always'")
    ask_for(ui, "kit")
    asked(ui, "Branch of the worktree (default kit-1): ")
    ui.type("alg-61/the-board")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    assert value(ui, f"str({S}.worktree)") == str(home(repo) / "alg-61-the-board")
    assert "alg-61/the-board" in branches(repo)
    # With `never` a second session shares the tree, and nothing is asked.
    ui.eval("ed.options.agent_worktree = 'never'")
    ui.call("agent.new", "kit")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 2)
    wait_for(ui, "idle")
    assert value(ui, f"(str({S}.root), {S}.worktree)") == (str(repo), None)
    # A branch that is named makes a worktree whatever the option says.
    new_in_worktree(ui, "kit-7")
    assert value(ui, f"str({S}.worktree)") == str(home(repo) / "kit-7")
    # A name that cannot be a branch, and one whose directory is taken.
    ui.call("agent.new", "kit", "bad..name")
    assert "'bad..name' is not a valid name for a branch" in ui.message
    ui.call("agent.new", "kit", "kit-7")
    assert "is there already" in ui.message
    assert value(ui, "len(_agent.sessions())") == 3


def test_a_project_with_no_repository_gets_no_worktree(ui: HeadlessUI, tmp_path: Path) -> None:
    plain = (tmp_path / "plain").resolve()
    plain.mkdir()
    ui.call("project.add", str(plain))
    ui.call("project.switch", "plain")
    trust(ui, plain)
    ui.eval("ed.options.agent_worktree = 'always'")
    ui.call("agent.new", "kit")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    assert value(ui, f"(str({S}.root), {S}.worktree)") == (str(plain), None)
    ui.call("agent.new", "kit", "kit-1")
    assert "No worktree can be made: plain is not in a git repository" in ui.message
    assert value(ui, "len(_agent.sessions())") == 1


def test_the_setup_line_of_a_project_is_asked_about_and_run(ui: HeadlessUI, repo: Path) -> None:
    line = 'cp "$RIG_PROJECT/.env" .env && echo "$RIG_WORKTREE" > made.log'
    (repo / ".rig").mkdir()
    (repo / ".rig" / "settings.toml").write_text(
        f"[options]\nagent_worktree = 'always'\nagent_worktree_setup = '{line}'\n"
    )
    run_git(repo, "add", ".rig")
    run_git(repo, "commit", "-q", "-m", "settings")
    (repo / ".env").write_text("SECRET=1\n")
    question = (
        "Run the command line that *agent worktree setup* shows in each new worktree "
        "of this project? (y yes, n no) "
    )

    def ask_with_default_branch() -> None:
        ask_for(ui, "kit")
        until(ui, lambda: ui.prompt_label().startswith("Branch of the worktree"))
        ui.keys("<return>")
        until(ui, lambda: not ui.prompt_label().startswith("Branch of the worktree"))
        asked(ui, question)

    ask_with_default_branch()
    shown = value(ui, "ed.buffers.get('*agent worktree setup*').text")
    assert line in shown and "/.rig/settings.toml names this command line" in shown
    # A line that is refused is not run, and the session starts in the bare worktree.
    ui.type("n")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    first = home(repo) / "kit-1"
    assert "The worktree was not prepared: its setup line was refused." in text(ui)
    assert (first / "a.txt").is_file() and not (first / ".env").exists()
    # It is asked again, and a yes is kept for the project and the line.
    ask_with_default_branch()
    ui.type("y")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 2)
    wait_for(ui, "idle")
    second = home(repo) / "kit-2"
    assert (second / ".env").read_text() == "SECRET=1\n"
    assert (second / "made.log").read_text().strip() == str(second)
    said = text(ui)
    assert f"Preparing the worktree: {line}" in said and "The worktree is prepared." in said
    new_in_worktree(ui, "kit-3")
    assert (home(repo) / "kit-3" / ".env").is_file()
    # What the setup made is ignored by git, so the worktree holds no work of its own.
    close(ui)
    until(ui, lambda: not (home(repo) / "kit-3").exists())


def test_a_session_in_a_worktree_counts_for_the_project_that_it_was_started_from(
    ui: HeadlessUI, repo: Path
) -> None:
    """The count of the project sidebar (doc/SUPERVISION.md 8)."""
    new_in_worktree(ui, "one")
    assert value(ui, f"str({S}.worktree)") == str(home(repo) / "one")
    send(ui, "ask")
    wait_for(ui, "asking")
    ui.idle()
    # The worktree is no project: its session waits in the one that it came from.
    counts = [(w["name"], w["waiting"]) for w in ui.model.workspaces if not w["meta"]]
    assert counts == [("alpha", 1)]


def test_a_setup_line_that_fails_does_not_stop_the_session(ui: HeadlessUI, repo: Path) -> None:
    (repo / "a.txt").write_text("not committed\n")
    ui.eval("ed.options.agent_worktree_setup = 'echo one; echo two >&2; exit 3'")
    new_in_worktree(ui, "kit-1")
    said = text(ui)
    assert "The setup of the worktree failed with status 3.\none\ntwo" in said
    assert (
        "The worktree starts at the project's last commit. 1 file of the project has "
        "changes that are not committed, and the worktree does not have them."
    ) in said
    assert (home(repo) / "kit-1" / "a.txt").read_text() == "alpha\n"


def test_a_session_that_is_closed_while_its_worktree_is_prepared(
    ui: HeadlessUI, repo: Path
) -> None:
    ui.eval("ed.options.agent_worktree_setup = 'sleep 30'")
    ui.call("agent.new", "kit", "kit-1")
    until(ui, lambda: "Preparing the worktree: sleep 30" in text(ui))
    assert value(ui, f"{S}.state") == "starting"
    close(ui)
    # The line is killed, no agent was started, and the worktree goes with its branch.
    until(ui, lambda: not home(repo).exists(), seconds=10.0)
    assert branches(repo) == ["main"]
    assert value(ui, "_agent.sessions()") == []


def test_a_session_that_did_nothing_leaves_no_worktree_and_one_with_work_leaves_it(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    assert (home(repo) / "kit-1").is_dir()
    close(ui)
    until(ui, lambda: not home(repo).exists())
    assert "The worktree kit-1 was removed, with its branch" in ui.message
    assert branches(repo) == ["main"]
    # A session that changed a file leaves its worktree, and the user is told.
    new_in_worktree(ui, "kit-2")
    turn(ui, "change a.txt")
    close(ui)
    until(ui, lambda: "is kept" in ui.message)
    assert ui.message == (
        "The worktree kit-2 is kept: 1 file has changes that are not committed. "
        "agent.worktrees lists it"
    )
    tree = home(repo) / "kit-2"
    assert (tree / "a.txt").read_text() == "changed by the agent, 1\n"
    # The list shows it with no session.  `k` asks before it removes one with changes.
    shown = show_list(ui)
    assert shown.splitlines()[0].startswith("Worktrees of alpha, in ")
    assert shown.splitlines()[2].split() == (
        ["kit-2", "no", "session", "1", "file", "not", "committed"]
    )
    on_row(ui, "kit-2")
    ui.keys("k")
    assert ui.prompt_label() == (
        "In the worktree kit-2, 1 file has changes that are not committed. Remove it? "
        "The changes will be lost. (y yes, n no) "
    )
    ui.type("n")
    ui.keys("<return>")
    assert "The worktree kit-2 was not removed" in ui.message and tree.is_dir()
    on_row(ui, "kit-2")
    ui.keys("k")
    ui.type("y")
    ui.keys("<return>")
    until(ui, lambda: not home(repo).exists())
    assert branches(repo) == ["main"]
    until(ui, lambda: "Rig has made no worktree for this project." in value(ui, f"{LIST}.text"))


def test_a_worktree_with_commits_stays_until_the_projects_branch_has_them(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    made = commit(tree, "a.txt", "alpha\nbeta\n")  # as an agent commits its work
    # While its session lives, a worktree is not removed, by the command or otherwise.
    shown = show_list(ui)
    assert shown.splitlines()[2].split() == ["kit-1", "kit", "idle", "1", "commit"]
    on_row(ui, "kit-1")
    ui.keys("k")
    assert "kit works in this worktree: agent.close ends its session" in ui.message
    close(ui)
    until(ui, lambda: "is kept" in ui.message)
    assert "1 commit is not in the project's branch" in ui.message
    # Work goes on in it: `s` starts a new session there.
    on_row(ui, "kit-1")
    ui.keys("s")
    ui.type("kit")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    assert value(ui, f"(str({S}.root), {S}.workspace.name)") == (str(tree), "alpha")
    assert held(tree)  # by the engine, whose session works there
    close(ui)
    until(ui, lambda: not held(tree))
    assert tree.is_dir()
    # The branch is merged into the project's.  The next session that is started
    # in the project is when Rig looks, and the worktree goes with its branch.
    run_git(repo, "merge", "-q", "--ff-only", "kit-1")
    ui.call("agent.new", "kit")
    until(ui, lambda: not home(repo).exists())
    assert branches(repo) == ["main"]
    assert run_git(repo, "rev-parse", "HEAD").strip() == made


def test_a_worktree_is_made_a_project(ui: HeadlessUI, repo: Path) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    show_list(ui)
    on_row(ui, "kit-1")
    ui.keys("o")
    assert value(ui, "(_f.workspace.name, str(_f.workspace.root))") == ("alpha·kit-1", str(tree))
    # The session still counts for the project that it was started from.
    assert value(ui, f"{S}.workspace.name") == "alpha"
    ui.call("agent.list")
    listed = value(ui, "ed.buffers.get('*agents*').text").splitlines()
    assert listed[2].split() == ["kit", "alpha·kit-1", "idle"]
    # A worktree that is a project is not removed when its session is closed.
    close(ui)
    until(ui, lambda: not held(tree))
    ui.idle()
    assert tree.is_dir()
    # `k` removes it, and its project with it.
    ui.call("project.switch", "alpha")
    show_list(ui)
    on_row(ui, "kit-1")
    ui.keys("k")
    until(ui, lambda: not home(repo).exists())
    assert value(ui, "[w.name for w in ed.workspaces if not w.meta]") == ["alpha"]


def test_return_continues_a_session_in_a_worktree_that_has_none(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    record = tmp_path / "record"
    define(ui, record=record)
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    commit(tree, "a.txt", "alpha\nbeta\n")
    # On the line of a worktree whose session lives, <return> shows the conversation.
    ui.open(repo / "a.txt")
    show_list(ui)
    on_row(ui, "kit-1")
    ui.keys("<return>")
    assert value(ui, f"_f.focus is {S}.cell.view") is True
    close(ui)
    until(ui, lambda: "is kept" in ui.message)
    # With no session, the agent lists its sessions of that directory, and one is continued.
    on_row(ui, "kit-1")
    ui.keys("<return>")
    until(ui, lambda: ui.prompt_label() == "Continue Scripted agent: ")
    ui.type("first")
    ui.keys("<return>")
    wait_for(ui, "idle")
    listed = [m["params"] for m in recorded(record) if m.get("method") == "session/list"]
    assert listed[0] == {"cwd": str(tree)}
    load = next(m for m in recorded(record) if m.get("method") == "session/load")
    assert (load["params"]["sessionId"], load["params"]["cwd"]) == ("session-1", str(tree))
    assert value(ui, f"(str({S}.root), str({S}.worktree), {S}.workspace.name)") == (
        str(tree),
        str(tree),
        "alpha",
    )


def test_a_conversation_is_brought_back_into_its_worktree(tmp_path: Path, repo: Path) -> None:
    data, record = tmp_path / "data", tmp_path / "record"
    env = {**kept.agent_settings(tmp_path, record), **GIT_ENV}
    last = "_agent.sessions()[-1]"
    tree = home(repo) / "kit-1"
    with kept.engine(data, env=env) as ui:
        ui.call("project.add", str(repo))
        ui.eval("from rig.std import agent as _agent")
        trust(ui, repo)
        ui.call("agent.new", "kit", "kit-1")
        kept.wait_for(
            lambda: value(ui, f"len(_agent.sessions()) == 1 and {last}.state") == "idle",
            "the agent to start",
        )
        kept.stop(ui)
    # Rig stopped, and the worktree stays: its session can be continued.
    assert tree.is_dir() and worktree.read(tree) is not None
    state = {
        "agent": "kit",
        "session": "session-1",
        "root": str(tree),
        "title": "",
        "project": str(repo),
        "worktree": str(tree),
        "place": 0,  # of its line on the board (doc/SUPERVISION.md 6)
    }
    assert json.dumps(state) in json.dumps(kept.saved(data))
    found = f"({last}.resting, str({last}.root), str({last}.worktree), {last}.workspace.name)"
    with kept.engine(data, env=env) as ui:
        ui.eval("from rig.std import agent as _agent")
        # The conversation is in its project again, and no process was started.
        assert value(ui, found) == (True, str(tree), str(tree), "alpha")
        # It has the lock of its worktree while it rests, so that another
        # engine does not remove the directory that it is to be continued in.
        assert held(tree)
        kept.stop(ui)
    # Another engine starts a session in the worktree while Rig is stopped.
    # The conversation is brought back all the same, and is not continued there.
    assert not held(tree)
    child = another_engine(tree)
    try:
        with kept.engine(data, env=env) as ui:
            ui.eval("from rig.std import agent as _agent")
            assert value(ui, found) == (True, str(tree), str(tree), "alpha")
            ui.eval(f"_f.focus_view(next(w for w in _f.windows() if w.buffer is {last}.buffer))")
            ui.keys("<return>")
            assert "Another Rig has a session in this worktree" in ui.message
            assert value(ui, f"({last}.resting, {last}.pid)") == (True, None)
            gone(child)
            ui.keys("<return>")
            kept.wait_for(
                lambda: value(ui, f"{last}.state") == "idle", "the session to be continued"
            )
            load = kept.sent(record, "session/load")[-1]["params"]
            assert (load["sessionId"], load["cwd"]) == ("session-1", str(tree))
            assert held(tree)  # by this engine, now that its agent runs there
            kept.stop(ui)
    finally:
        gone(child)
    # A worktree that was removed by hand: its conversation is not brought back.
    run_git(repo, "worktree", "remove", "--force", str(tree))
    with kept.engine(data, env=env) as ui:
        ui.eval("from rig.std import agent as _agent")
        assert value(ui, "_agent.sessions()") == []


def test_agent_show_follows_the_option_when_it_starts_a_session(ui: HeadlessUI, repo: Path) -> None:
    ui.eval("ed.options.agent_worktree = 'always'; ed.options.agent_default = 'kit'")
    ui.keys("M-x")
    ui.type("agent.show")
    ui.keys("<return>")
    asked(ui, "Branch of the worktree (default kit-1): ")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    assert value(ui, f"str({S}.worktree)") == str(home(repo) / "kit-1")


def test_a_worktree_that_git_will_not_remove_is_kept_and_asked_about(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    said = "working trees containing submodules cannot be moved or removed"
    # Git refuses a worktree with submodules unless it is forced.
    ui.eval(
        "from rig.agent import worktree as _w\n_real = _w.remove\n"
        "async def _refuse(record, *, force=False):\n"
        f"    if not force:\n        raise _w.Failed({said!r})\n"
        "    return await _real(record, force=True)\n"
        "_w.remove = _refuse"
    )
    close(ui)
    until(ui, lambda: "is kept" in ui.message)
    assert ui.message == (
        f"The worktree kit-1 is kept: git did not remove it ({said}). agent.worktrees lists it"
    )
    show_list(ui)
    on_row(ui, "kit-1")
    ui.keys("k")
    asked(
        ui,
        f"Git did not remove the worktree kit-1: {said}. Remove it all the same? (y yes, n no) ",
    )
    ui.type("y")
    ui.keys("<return>")
    until(ui, lambda: not home(repo).exists())
    assert branches(repo) == ["main"]


def test_removing_from_a_conversation_whose_session_has_ended(ui: HeadlessUI, repo: Path) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    # While the agent is alive, the command refuses.
    ui.call("agent.worktree_remove")
    assert "kit works in this worktree: agent.close ends its session" in ui.message
    # The agent's process stops in the middle of a turn that changed a file.
    (tree / "new.txt").write_text("untracked\n")
    send(ui, "die")
    wait_for(ui, "failed")
    assert tree.is_dir() and value(ui, "len(_agent.sessions())") == 1
    # The session has ended and its conversation is still there: the command
    # works in it, and asks about what would be lost.
    ui.eval(f"_f.focus_view(next(w for w in _f.windows() if w.buffer is {S}.buffer))")
    ui.keys("M-x")
    ui.type("agent.worktree_remove")
    ui.keys("<return>")
    asked(
        ui,
        "In the worktree kit-1, 1 file has changes that are not committed. Remove it? "
        "The changes will be lost. (y yes, n no) ",
    )
    ui.type("y")
    ui.keys("<return>")
    until(ui, lambda: not home(repo).exists())
    # The conversation of the session went with its directory.
    until(ui, lambda: value(ui, "_agent.sessions()") == [])
    assert value(ui, "ed.buffers.get('*agent: kit*')") is None
    assert branches(repo) == ["main"]


def test_a_session_that_was_started_in_a_worktree_that_is_a_project_uses_it(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    ui.call("agent.worktree_project")
    assert value(ui, "_f.workspace.name") == "alpha·kit-1"
    close(ui)
    until(ui, lambda: not held(tree))
    # A session that is started in that project works in the worktree, and
    # is a session of that project with no worktree of its own.
    trust(ui, tree)
    ui.call("agent.new", "kit")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    assert value(ui, f"(str({S}.root), {S}.worktree, {S}.workspace.name)") == (
        str(tree),
        None,
        "alpha·kit-1",
    )
    # This engine holds the worktree's lock for it, so that no other engine removes it.
    assert held(tree)
    # The list of the project that the worktree was made for shows it, and
    # the worktree is neither removed nor given a second session.
    ui.call("project.switch", "alpha")
    shown = show_list(ui)
    assert shown.splitlines()[2].split() == ["kit-1", "kit", "idle", "nothing", "of", "its", "own"]
    on_row(ui, "kit-1")
    ui.keys("k")
    assert "kit works in this worktree: agent.close ends its session" in ui.message
    ui.keys("s")
    ui.type("kit")
    ui.keys("<return>")
    assert "kit works in this worktree" in ui.message
    assert tree.is_dir() and value(ui, "len(_agent.sessions())") == 1
    assert value(ui, f"{S}.state") == "idle"
    # The lock is let go when that session is closed, and not before.
    close(ui)
    until(ui, lambda: not held(tree))
    assert tree.is_dir()
    # Another engine has a session there: none is started in that project.
    child = another_engine(tree)
    try:
        ui.call("project.switch", "alpha·kit-1")
        ui.call("agent.new", "kit")
        assert "Another Rig has a session in this worktree" in ui.message
        assert value(ui, "_agent.sessions()") == []
    finally:
        gone(child)


def swept(ui: HeadlessUI) -> None:
    """Wait until Rig has looked at the worktrees that sessions left behind."""
    until(ui, lambda: value(ui, "[t.name for t in ed.tasks if t.name == 'agent worktrees']") == [])


def test_a_worktree_that_another_engine_uses_is_left_alone(ui: HeadlessUI, repo: Path) -> None:
    # A worktree of this project with no session here, and nothing of its own:
    # Rig would remove it when a session is next started in the project.
    record = asyncio.run(worktree.add(asyncio.run(worktree.place(repo)), "kit-1", "kit"))
    tree = Path(record.path)
    child = another_engine(tree)
    try:
        ui.eval("ed.options.agent_worktree = 'never'")
        ui.call("agent.new", "kit")
        wait_for(ui, "idle")
        swept(ui)
        assert tree.is_dir()
        # It is neither removed nor given a session on command.
        show_list(ui)
        on_row(ui, "kit-1")
        ui.keys("k")
        assert "Another Rig has a session in this worktree" in ui.message
        ui.keys("s")
        ui.type("kit")
        ui.keys("<return>")
        until(ui, lambda: "Another Rig has a session in this worktree" in ui.message)
        assert tree.is_dir() and value(ui, "len(_agent.sessions())") == 1
    finally:
        gone(child)
    # The other engine was killed, and left no claim: the worktree goes.
    on_row(ui, "kit-1")
    ui.keys("k")
    until(ui, lambda: not home(repo).exists())
    assert branches(repo) == ["main"]


def test_a_worktree_that_is_taken_while_git_is_asked_about_it_is_not_removed(
    ui: HeadlessUI, repo: Path
) -> None:
    record = asyncio.run(worktree.add(asyncio.run(worktree.place(repo)), "kit-1", "kit"))
    tree = Path(record.path)
    # While git says what the worktree holds, another engine starts a session in it.
    ui.eval(
        "from rig.agent import worktree as _w\n_real = _w.state\n_taken = []\n"
        "async def _slow(record, base=None):\n"
        "    found = await _real(record, base)\n"
        "    _taken.append(_w.lock(record))\n"
        "    return found\n"
        "_w.state = _slow"
    )
    ui.eval("ed.options.agent_worktree = 'never'")
    ui.call("agent.new", "kit")
    wait_for(ui, "idle")
    swept(ui)
    assert value(ui, "len(_taken)") == 1 and tree.is_dir()
    assert "was not removed" not in ui.message
    # When that session has gone, the next look removes the worktree.
    ui.eval("_w.unlock(_taken[0]); _w.state = _real")
    ui.call("agent.new", "kit")
    until(ui, lambda: not home(repo).exists())


def test_closing_a_conversation_that_rests_leaves_another_engines_worktree(
    tmp_path: Path, repo: Path
) -> None:
    data, record = tmp_path / "data", tmp_path / "record"
    env = {**kept.agent_settings(tmp_path, record), **GIT_ENV}
    last = "_agent.sessions()[-1]"
    tree = home(repo) / "kit-1"
    with kept.engine(data, env=env) as ui:
        ui.call("project.add", str(repo))
        ui.eval("from rig.std import agent as _agent")
        trust(ui, repo)
        ui.call("agent.new", "kit", "kit-1")
        kept.wait_for(
            lambda: value(ui, f"len(_agent.sessions()) == 1 and {last}.state") == "idle",
            "the agent to start",
        )
        kept.stop(ui)
    # The engine has gone, and its lock with it.  Another engine starts a
    # session in the worktree, which holds nothing of its own.
    assert tree.is_dir() and not held(tree)
    child = another_engine(tree)
    try:
        with kept.engine(data, env=env) as ui:
            ui.eval("from rig.std import agent as _agent")
            assert value(ui, f"{last}.resting") is True
            # Closing the conversation that rests here takes nothing from the other engine.
            ui.eval(f"ed.buffers.kill({last}.buffer)")
            kept.wait_for(lambda: value(ui, "_agent.sessions()") == [], "the conversation to go")
            kept.wait_for(
                lambda: value(ui, "[t.name for t in ed.tasks if 'worktree' in t.name]") == [],
                "Rig to look at the worktree",
            )
            assert tree.is_dir() and held(tree)
            kept.stop(ui)
    finally:
        gone(child)
    assert tree.is_dir() and not held(tree)


def test_a_session_is_not_started_again_in_a_worktree_that_is_being_removed(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    send(ui, "die")
    wait_for(ui, "failed")
    # Git is removing the worktree of the session that has ended.
    ui.eval(f"from rig.std import agent_worktree as _aw; _aw._removing().add(str({S}.worktree))")
    stopped = value(ui, f"{S}.pid")  # of the process that has gone
    ui.call("agent.restart")
    assert "The worktree kit-1 is being removed" in ui.message
    # No process was started: the session is as it was.
    assert value(ui, f"({S}.state, {S}.pid)") == ("failed", stopped)
    ui.eval(f"_aw._removing().discard(str({S}.worktree))")
    ui.call("agent.restart")
    wait_for(ui, "idle")


def test_a_worktree_that_cannot_be_recorded_fails_the_session(ui: HeadlessUI, repo: Path) -> None:
    ui.eval(
        "from rig.agent import worktree as _w\n"
        "def _full(record):\n    raise OSError(28, 'No space left on device')\n"
        "_w.write = _full"
    )
    ui.call("agent.new", "kit", "kit-1")
    wait_for(ui, "failed")
    assert "The worktree kit-1 could not be made: the record of the worktree" in text(ui)
    assert not home(repo).exists() and branches(repo) == ["main"]
    assert value(ui, f"{S}.worktree") is None


def test_a_terminal_session_in_a_worktree_that_is_a_project_shares_its_tree(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    session = "_agent.sessions()[0]"
    turn(ui, "change a.txt")
    assert "Another session works" not in review(ui, session)
    # The worktree is made a project, and an agent's own program runs in a
    # terminal of that project: in the directory of the session.
    ui.eval(f"_agent._show({session})")
    ui.call("agent.worktree_project")
    ui.eval("_t = _agent.hook_server().add('kit', 'Kit', None, _f.workspace)")
    assert value(ui, "_t.workspace.name") == "alpha·kit-1"
    ui.call("project.switch", "alpha")
    assert "Another session works in this directory." in review(ui, session)
    # A terminal session of the project that the worktree was made for is in another tree.
    ui.eval(
        "_agent.hook_server().remove(_t); _t = _agent.hook_server().add('kit', 'Kit', None, _f.workspace)"
    )
    assert value(ui, "_t.workspace.name") == "alpha"
    ui.keys("g")
    until(ui, lambda: "Another session works" not in value(ui, "_f.focus.buffer.text"))


def test_a_preparation_that_is_stopped_fails_the_session(ui: HeadlessUI, repo: Path) -> None:
    ui.eval("ed.options.agent_worktree_setup = 'sleep 30'")
    ui.call("agent.new", "kit", "kit-1")
    until(ui, lambda: "Preparing the worktree: sleep 30" in text(ui))
    # The task that prepares the worktree is cancelled, and not the session.
    ui.eval("[t.task.cancel() for t in ed.tasks if t.name == 'agent worktree kit-1']")
    wait_for(ui, "failed")
    assert (
        "The worktree kit-1 was not prepared: its preparation was stopped. "
        "agent.restart starts the agent in it."
    ) in text(ui)
    # The session is not left in `starting`: it can be started again, in the worktree.
    ui.eval("ed.options.agent_worktree_setup = ''")
    ui.call("agent.restart")
    wait_for(ui, "idle")
    assert value(ui, f"str({S}.root)") == str(home(repo) / "kit-1") and held(home(repo) / "kit-1")


def test_a_preparation_that_fails_in_a_way_of_its_own_fails_the_session(
    ui: HeadlessUI, repo: Path
) -> None:
    ui.eval(
        "from rig.agent import worktree as _w\n"
        "async def _bad(directory):\n    raise RuntimeError('no such thing')\n"
        "_w.changed = _bad"
    )
    ui.call("agent.new", "kit", "kit-1")
    wait_for(ui, "failed")
    assert "The worktree kit-1 was not prepared: RuntimeError: no such thing." in text(ui)


def test_a_session_that_cannot_be_opened_in_a_worktree_leaves_its_lock(
    ui: HeadlessUI, repo: Path
) -> None:
    record = asyncio.run(worktree.add(asyncio.run(worktree.place(repo)), "kit-1", "kit"))
    tree = Path(record.path)
    ui.eval(
        "from rig.errors import RigError as _E\n_open = _agent.open_session\n"
        "def _closed(*args, **kwargs):\n    raise _E('no window for it')\n"
        "_agent.open_session = _closed"
    )
    show_list(ui)
    on_row(ui, "kit-1")
    ui.keys("s")
    ui.type("kit")
    ui.keys("<return>")
    until(ui, lambda: "no window for it" in ui.message)
    # No session is there, so this engine holds nothing: another may use the worktree.
    assert value(ui, "_agent.sessions()") == [] and not held(tree)
    ui.eval("_agent.open_session = _open")
    on_row(ui, "kit-1")
    ui.keys("s")
    ui.type("kit")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    assert held(tree)


def test_two_sessions_in_a_worktree_that_is_a_project_are_both_asked_about_its_buffers(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    first = "_agent.sessions()[0]"
    ui.call("agent.worktree_project")
    # A second session in that project shares the tree with the first.
    trust(ui, tree)
    ui.eval("ed.options.agent_worktree = 'never'")
    ui.call("agent.new", "kit")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 2)
    wait_for(ui, "idle")
    assert value(ui, f"(str({S}.root), {S}.worktree, str({first}.worktree))") == (
        str(tree),
        None,
        str(tree),
    )
    # Both agents read the files of the worktree, so both are asked about its buffers.
    ui.open(tree / "a.txt")
    ui.type("x")
    assert value(ui, f"[str(b.file) for b in _agent.unsaved({S})]") == [str(tree / "a.txt")]
    assert value(ui, f"[str(b.file) for b in _agent.unsaved({first})]") == [str(tree / "a.txt")]


def test_a_new_worktree_whose_lock_cannot_be_taken_fails_the_session(
    ui: HeadlessUI, repo: Path
) -> None:
    ui.eval("from rig.agent import worktree as _w; _lock = _w.lock; _w.lock = lambda record: None")
    ui.call("agent.new", "kit", "kit-1")
    wait_for(ui, "failed")
    # The session does not run without the lock, and the worktree is taken away again.
    assert (
        "The worktree kit-1 could not be made: another process holds the lock of the new worktree."
    ) in text(ui)
    assert not home(repo).exists() and branches(repo) == ["main"]
    ui.eval("_w.lock = _lock")
    new_in_worktree(ui, "kit-1")
    assert held(home(repo) / "kit-1")


def test_a_project_that_cannot_go_with_its_worktree_is_said(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    ui.call("agent.worktree_project")
    # A file outside the worktree that was opened in its project is that project's.
    outside = tmp_path.resolve() / "outside.txt"
    outside.write_text("notes\n")
    ui.open(outside)
    ui.type("x")
    assert value(ui, "ed.workspaces.of(_f.focus.buffer).name") == "alpha·kit-1"
    ui.eval("ed.buffers.kill(_agent.sessions()[0].buffer)")
    until(ui, lambda: not held(home(repo) / "kit-1"))
    ui.call("project.switch", "alpha")
    show_list(ui)
    on_row(ui, "kit-1")
    ui.keys("k")
    until(ui, lambda: not home(repo).exists())
    # The worktree has gone.  Its project could not be removed, and that is said.
    until(ui, lambda: "Its project alpha·kit-1 stays" in ui.message)
    assert "has unsaved buffers" in ui.message
    assert value(ui, "[w.name for w in ed.workspaces if not w.meta]") == ["alpha", "alpha·kit-1"]


def test_a_session_whose_worktree_was_not_made_is_not_started_in_anothers(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    first = "_agent.sessions()[0]"
    # A second session asks for the same name at the same moment: its plan was
    # made while the path was free, and the first then made the directory.
    head = run_git(repo, "rev-parse", "HEAD").strip()
    ui.eval(
        "from pathlib import Path as _P\nfrom rig.agent import worktree as _w\n"
        "from rig.std import agent_worktree as _aw\n_plan = _aw._plan\n"
        "async def _raced(workspace, profile, root, name):\n"
        f"    where = _w.Place(_P({str(repo)!r}), _P({str(repo)!r}), _P({str(home(repo))!r}), {head!r})\n"
        "    return _aw.Plan(where, 'kit-1')\n"
        "_aw._plan = _raced"
    )
    ui.call("agent.new", "kit", "kit-1")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 2)
    wait_for(ui, "failed")
    assert "The worktree kit-1 could not be made:" in text(ui) and "is there already" in text(ui)
    ui.eval("_aw._plan = _plan")
    # It is not a session of the first one's worktree, and is not started there.
    there = f"[s.label for s in _aw.sessions_in(_w.read(_P({str(tree)!r})))]"
    assert value(ui, there) == ["kit"]
    ui.eval(f"_agent._show({S})")
    ui.call("agent.restart")
    assert "The worktree of this session was not made" in ui.message
    assert ui.prompt_label() == "" and value(ui, f"{S}.state") == "failed"
    # Closing it leaves the first session and its worktree as they were.
    close(ui)
    ui.idle()
    assert tree.is_dir() and held(tree) and value(ui, f"{first}.state") == "idle"


def test_a_session_in_the_projects_tree_is_not_asked_about_a_worktree_that_was_kept(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    turn(ui, "change a.txt")
    close(ui)
    until(ui, lambda: "is kept" in ui.message)
    # The worktree has no session now.  Its files are still not the project's tree.
    ui.call("agent.new", "kit")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    assert value(ui, f"(str({S}.root), {S}.worktree)") == (str(repo), None)
    ui.open(tree / "sub" / "b.txt")
    ui.type("x")
    assert value(ui, "ed.workspaces.of(_f.focus.buffer).name") == "alpha"
    assert value(ui, f"[str(b.file) for b in _agent.unsaved({S})]") == []
    ui.open(repo / "sub" / "b.txt")
    ui.type("y")
    assert value(ui, f"[str(b.file) for b in _agent.unsaved({S})]") == [str(repo / "sub" / "b.txt")]


def test_the_tool_names_the_unsaved_buffers_of_a_worktree_that_is_a_project(
    ui: HeadlessUI, repo: Path
) -> None:
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    ui.call("agent.worktree_project")
    ui.eval("from rig.agent import tools as _tools")
    assert call(ui, "unsaved_buffers") == (
        False,
        ["No file of the project has unsaved changes in Rig."],
    )
    # The buffer is the new project's, and the session's project is still the old one.
    ui.open(tree / "a.txt")
    ui.type("x")
    assert value(ui, f"(ed.workspaces.of(_f.focus.buffer).name, {S}.workspace.name)") == (
        "alpha·kit-1",
        "alpha",
    )
    # A buffer that was made for a moment's use, such as a side of a diff, is not named.
    ui.open(tree / "sub" / "b.txt")
    ui.type("y")
    ui.eval("_f.focus.buffer.locals['unlisted'] = True")
    # Neither is a buffer of the project's own tree, which the agent does not work in.
    ui.open(repo / "a.txt")
    ui.type("z")
    assert call(ui, "unsaved_buffers") == (
        False,
        [
            "These files have changes in Rig that are not saved. read_buffer gives their text:",
            "a.txt",
        ],
    )


def test_a_session_in_a_worktree_follows_the_unsaved_option_of_the_projects_settings(
    ui: HeadlessUI, repo: Path
) -> None:
    # The settings file is not committed, so the worktree has no copy of it.
    (repo / ".rig").mkdir()
    (repo / ".rig" / "settings.toml").write_text('[options]\nagent_unsaved = "save"\n')
    new_in_worktree(ui, "kit-1")
    tree = home(repo) / "kit-1"
    assert not (tree / ".rig").exists()
    ui.open(tree / "a.txt")
    ui.type("x")
    # No question is asked: the buffer is saved, as the project's settings say.
    turn(ui, "one")
    assert (tree / "a.txt").read_text() == "xalpha\n"
    assert value(ui, f"_agent.unsaved({S})") == []


def test_a_session_is_started_in_a_worktree_while_another_engine_asks_about_it(
    ui: HeadlessUI, repo: Path
) -> None:
    record = asyncio.run(worktree.add(asyncio.run(worktree.place(repo)), "kit-1", "kit"))
    tree = Path(record.path)
    # Another engine asks whether the worktree is used, and has its lock for
    # that moment: here, until this engine waits for it.
    ui.eval(
        "import fcntl as _fcntl, os as _os, time as _time\n"
        "from rig.std import agent_worktree as _aw\n"
        f"_fd = _os.open({str(Path(record.admin) / worktree.LOCK)!r}, _os.O_RDWR | _os.O_CREAT, 0o600)\n"
        "_fcntl.flock(_fd, _fcntl.LOCK_SH | _fcntl.LOCK_NB)\n"
        "def _over(seconds, fd=_fd, real=_time.sleep, time=_time, os=_os):\n"
        "    os.close(fd)\n    time.sleep = real\n"
        "_time.sleep = _over\n"
        f"_aw.take(_Path({str(tree)!r}))"
    )
    assert value(ui, "_time.sleep is not _over") is True
    assert held(tree)
    ui.eval(f"_aw.left(_Path({str(tree)!r}))")
    assert not held(tree)


def test_a_terminal_session_that_cannot_be_added_leaves_the_lock_of_its_worktree(
    ui: HeadlessUI, repo: Path, tmp_path: Path
) -> None:
    record = asyncio.run(worktree.add(asyncio.run(worktree.place(repo)), "kit-1", "kit"))
    tree = Path(record.path)
    show_list(ui)
    on_row(ui, "kit-1")
    ui.keys("o")
    until(ui, lambda: value(ui, "_f.workspace.name") == "alpha·kit-1")
    entry = {
        "command": ["kit-acp"],
        "title": "Term",
        "needs": vendorkit.command("claude", tmp_path / "bin"),
        "hooks": "claude",
    }
    ui.eval(f"ed.options.agents = {{**ed.options.agents, 'term': {entry!r}}}")
    trust(ui, tree, "term")
    ui.eval(
        "from rig.errors import RigError as _E\n_hooks = _agent.hook_server()\n"
        "def _full(*args, **kwargs):\n    raise _E('no place for it')\n"
        "_hooks.add = _full"
    )
    ui.keys("M-x")
    ui.type("agent.terminal")
    ui.keys("<return>")
    ui.type("term")
    ui.keys("<return>")
    until(ui, lambda: "no place for it" in ui.message)
    # No program runs in the worktree, so this engine holds nothing.
    assert value(ui, "_agent.terminal_sessions()") == [] and not held(tree)


def test_a_commit_that_is_made_while_a_question_is_open_is_in_the_worktree(
    ui: HeadlessUI, repo: Path
) -> None:
    ui.eval("ed.options.agent_worktree = 'always'")
    ask_for(ui, "kit")
    until(ui, lambda: ui.prompt_label().startswith("Branch of the worktree"))
    new = commit(repo, "a.txt", "alpha\nbeta\n")
    ui.keys("<return>")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    wait_for(ui, "idle")
    tree = home(repo) / "kit-1"
    assert run_git(tree, "rev-parse", "HEAD").strip() == new
    assert (tree / "a.txt").read_text() == "alpha\nbeta\n"


def test_a_relative_directory_for_the_worktrees_makes_none(ui: HeadlessUI, repo: Path) -> None:
    ui.eval("ed.options.agent_worktree_directory = 'trees'")
    ui.call("agent.new", "kit", "kit-1")
    until(ui, lambda: "No worktree can be made" in ui.message)
    assert "the directory for the worktrees, trees, is not an absolute path" in ui.message
    assert value(ui, "_agent.sessions()") == [] and branches(repo) == ["main"]
    # With no branch named, the session works in the project's tree, and a message says why.
    ui.eval("ed.options.agent_worktree = 'always'")
    ui.call("agent.new", "kit")
    until(ui, lambda: value(ui, "len(_agent.sessions())") == 1)
    assert "trees, is not an absolute path" in ui.message
    assert value(ui, f"(str({S}.root), {S}.worktree)") == (str(repo), None)


def test_a_second_removal_of_a_worktree_leaves_the_first_one_at_work(
    ui: HeadlessUI, repo: Path
) -> None:
    record = asyncio.run(worktree.add(asyncio.run(worktree.place(repo)), "kit-1", "kit"))
    tree = Path(record.path)
    # Git takes a while over the first removal.
    ui.eval(
        "import asyncio as _asyncio\nfrom rig.agent import worktree as _w\n"
        "from rig.std import agent_worktree as _aw\n_real = _w.remove\n_go = _asyncio.Event()\n"
        "async def _slow(record, *, force=False):\n"
        "    await _go.wait()\n    return await _real(record, force=force)\n"
        "_w.remove = _slow\n"
        f"_rec = _w.read(_Path({str(tree)!r}))\n"
        "_first = _asyncio.ensure_future(_aw._remove(_rec, _f, force=False))"
    )
    until(ui, lambda: value(ui, "_rec.path in _aw._removing()"))
    # A second removal, which was asked for before the first began and was
    # answered after it: `agent.worktree_remove` after its question.
    ui.eval("_second = _asyncio.ensure_future(_aw._remove(_rec, _f, force=True))")
    until(ui, lambda: value(ui, "_second.done()"))
    assert value(ui, "_second.result()") is False
    assert "The worktree kit-1 is being removed" in ui.message
    # The first is still at work, so no session is started in the directory.
    assert value(ui, "_rec.path in _aw._removing()") is True and tree.is_dir()
    ui.eval("_go.set()")
    until(ui, lambda: value(ui, "_first.done()"))
    assert value(ui, "_first.result()") is True and not tree.exists()
    assert value(ui, "(_aw._removing(), _aw._locks())") == (set(), {})
