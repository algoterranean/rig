"""The pane of pull requests below the git panel (WORKSPACE 5.5.2): what is
made of a remote's URL and of what `gh` writes, and what a frontend is told.
GitHub is a fake `gh` on the engine's PATH, and the browser a fake BROWSER."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from rig import proc, pulls
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI
from rig.workspace import details_split

WORKBENCH = {"capabilities": ["panels", "workbench"]}
GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip


def pull(number: int, title: str, branch: str, **more: Any) -> dict[str, Any]:
    return {
        "number": number,
        "title": title,
        "isDraft": False,
        "url": f"https://github.com/owner/repo/pull/{number}",
        "headRefName": branch,
        "isCrossRepository": False,
        **more,
    }


# -- unit ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "repository"),
    [
        ("git@github.com:owner/repo.git", "owner/repo"),
        ("git@github.com:owner/repo", "owner/repo"),
        ("https://github.com/owner/repo.git", "owner/repo"),
        ("https://github.com/owner/repo/", "owner/repo"),
        ("https://user@github.com/owner/repo", "owner/repo"),
        ("ssh://git@github.com/owner/my.repo.git", "owner/my.repo"),
        ("ssh://git@github.com:22/owner/repo.git", "owner/repo"),
        ("https://gitlab.com/owner/repo.git", None),
        ("git@github.example.com:owner/repo.git", None),
        ("https://github.com/owner/repo/extra", None),
        ("/srv/git/repo.git", None),
        ("https://github.com/owner/..", None),
    ],
)
def test_a_remote_is_on_github_or_not(url: str, repository: str | None) -> None:
    assert pulls.github_repository(url) == repository


def test_origin_is_chosen_and_then_the_first_remote_by_name() -> None:
    both = (
        "fork\tgit@github.com:me/repo.git (fetch)\n"
        "fork\tgit@github.com:me/repo.git (push)\n"
        "origin\thttps://github.com/owner/repo.git (fetch)\n"
        "origin\thttps://github.com/owner/repo.git (push)\n"
    )
    assert pulls.choose(both) == "owner/repo"
    others = (
        "origin\thttps://gitlab.com/owner/repo.git (fetch)\n"
        "zeta\tgit@github.com:z/repo.git (fetch)\n"
        "beta\tgit@github.com:b/repo.git (fetch)\n"
    )
    assert pulls.choose(others) == "b/repo"
    assert pulls.choose("origin\t/srv/git/repo.git (fetch)\n") is None
    assert pulls.choose("") is None


def test_what_gh_writes_is_made_into_lines() -> None:
    text = json.dumps(
        [
            pull(7, "Fix the tabs", "fix-tabs", isDraft=True),
            pull(6, "From a fork", "main", isCrossRepository=True),
            pull(5, "Elsewhere", "x", url="https://example.com/pull/5"),
            {"number": "four"},
            "not a pull request",
        ]
    )
    assert pulls.parse(text) == [
        {
            "number": 7,
            "title": "Fix the tabs",
            "draft": True,
            "url": "https://github.com/owner/repo/pull/7",
            "branch": "fix-tabs",
        },
        {
            "number": 6,
            "title": "From a fork",
            "draft": False,
            "url": "https://github.com/owner/repo/pull/6",
            "branch": None,
        },
    ]
    assert pulls.parse("") == []
    with pytest.raises(ValueError):
        pulls.parse("not json")


def test_a_failure_of_gh_says_what_to_do() -> None:
    def done(code: int, stderr: str) -> proc.Completed:
        return proc.Completed(("gh",), code, "", stderr)

    assert pulls.failure(done(4, "")) == pulls.SIGNED_OUT
    assert pulls.failure(done(1, "To get started with GitHub CLI, run: gh auth login")) == (
        pulls.SIGNED_OUT
    )
    said = pulls.failure(done(1, "warning\nerror connecting to api.github.com\n"))
    assert said == f"{pulls.FAILED} error connecting to api.github.com"
    assert pulls.failure(done(2, "")) == f"{pulls.FAILED} gh exited with status 2"


def test_gh_is_looked_for_where_homebrew_puts_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    monkeypatch.setattr(pulls, "_PLACES", (str(tmp_path),))
    assert pulls.find_gh() is None
    program = tmp_path / "gh"
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755)
    assert pulls.find_gh() == str(program)


def test_the_shares_of_the_height_are_four_numbers_above_nothing() -> None:
    # One for each pane of the details sidebar: files, git, pull requests, Linear.
    assert details_split([2, 1, 1, 0]) == [1.0, 1.0, 1.0, 1.0]
    assert details_split([5, 1, 1, 1]) == [2.5, 0.5, 0.5, 0.5]
    assert details_split([1, 1, 1, 1]) == [1.0, 1.0, 1.0, 1.0]
    for wrong in (None, [1, 1, 1], [1, 0, 1, 1], [1, -1, 1, 1], ["a", 1, 1, 1], 5):
        assert details_split(wrong) == [1.0, 1.0, 1.0, 1.0]
    assert details_split([float("inf"), 1, 1, 1]) == [1.0, 1.0, 1.0, 1.0]


# -- integration -----------------------------------------------------------------------


def run_git(root: Path, *args: str) -> None:
    env = {**os.environ, **GIT_ENV}
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, env=env)


def wait_for(condition: Callable[[], bool], what: str = "it", timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError(f"{what} did not happen")
        time.sleep(0.02)


class GitHub:
    """A fake `gh`: it writes what `answer` holds, or fails with `status`
    and `stderr`, and keeps the arguments of each call in `calls`."""

    def __init__(self, where: Path) -> None:
        self.where = where
        self.answer_file = where / "answer.json"
        self.calls_file = where / "calls"
        self.answer([])
        script = where / "bin" / "gh"
        script.parent.mkdir()
        script.write_text(
            f"#!{sys.executable}\n"
            "import json, sys\n"
            f"open({str(self.calls_file)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            f"state = json.load(open({str(self.answer_file)!r}))\n"
            "sys.stderr.write(state['stderr'])\n"
            "sys.stdout.write(json.dumps(state['pulls']))\n"
            "sys.exit(state['status'])\n"
        )
        script.chmod(0o755)
        self.bin = script.parent

    def answer(self, pulls: list[dict[str, Any]], status: int = 0, stderr: str = "") -> None:
        state = {"pulls": pulls, "status": status, "stderr": stderr}
        self.answer_file.write_text(json.dumps(state))

    @property
    def calls(self) -> list[list[str]]:
        if not self.calls_file.exists():
            return []
        return [json.loads(line) for line in self.calls_file.read_text().splitlines()]


@pytest.fixture
def github(tmp_path: Path) -> GitHub:
    where = tmp_path / "github"
    where.mkdir()
    return GitHub(where)


@pytest.fixture
def opened(tmp_path: Path) -> Path:
    return tmp_path / "opened"


@pytest.fixture
def ui(
    github: GitHub, opened: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[HeadlessUI]:
    for name, setting in GIT_ENV.items():
        monkeypatch.setenv(name, setting)
    browser = tmp_path / "browser"
    browser.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$1\" >> {opened}\n")
    browser.chmod(0o755)
    env = {"PATH": f"{github.bin}{os.pathsep}{os.environ['PATH']}", "BROWSER": str(browser)}
    with (
        running_engine(env=env) as path,
        HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as session,
    ):
        yield session


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = (tmp_path / "repo").resolve()
    root.mkdir()
    (root / "a.txt").write_text("alpha\n")
    run_git(root, "init", "-q", "-b", "main")
    run_git(root, "add", ".")
    run_git(root, "commit", "-q", "-m", "first")
    run_git(root, "remote", "add", "origin", "git@github.com:owner/repo.git")
    return root


def told(ui: HeadlessUI, condition: Callable[[dict[str, Any] | None], bool], what: str) -> None:
    wait_for(lambda: (ui.idle(), condition(ui.model.pulls))[1], what)


def test_the_frontend_is_told_the_open_pull_requests(
    ui: HeadlessUI, repo: Path, github: GitHub
) -> None:
    github.answer([pull(9, "Draft work", "other", isDraft=True), pull(8, "This branch", "main")])
    ui.call("project.add", str(repo))
    told(ui, lambda p: p is not None and p["message"] is None, "being told the list")
    assert ui.model.pulls == {
        "repository": "owner/repo",
        "pulls": [
            {
                "number": 9,
                "title": "Draft work",
                "draft": True,
                "url": "https://github.com/owner/repo/pull/9",
                "current": False,
            },
            {
                "number": 8,
                "title": "This branch",
                "draft": False,
                "url": "https://github.com/owner/repo/pull/8",
                "current": True,
            },
        ],
        "message": None,
    }
    assert github.calls[-1][:6] == ["pr", "list", "--repo", "owner/repo", "--state", "open"]
    # Asked again by the refresh button, it says what GitHub says now.
    github.answer([])
    ui.call("pulls.refresh")
    told(ui, lambda p: p is not None and p["message"] == pulls.NONE, "being told there are none")
    assert ui.model.pulls is not None and ui.model.pulls["pulls"] == []


def test_a_project_with_no_remote_on_github_has_no_pane(
    ui: HeadlessUI, repo: Path, github: GitHub
) -> None:
    run_git(repo, "remote", "set-url", "origin", "https://gitlab.com/owner/repo.git")
    ui.call("project.add", str(repo))
    wait_for(lambda: (ui.idle(), ui.model.git is not None)[1], "being told of the repository")
    ui.idle()
    assert ui.model.pulls is None
    assert github.calls == []


def test_a_signed_out_gh_says_how_to_sign_in(ui: HeadlessUI, repo: Path, github: GitHub) -> None:
    github.answer([], status=4, stderr="To get started with GitHub CLI, run: gh auth login\n")
    ui.call("project.add", str(repo))
    told(ui, lambda p: p is not None and p["message"] == pulls.SIGNED_OUT, "being told to sign in")
    assert ui.model.pulls is not None and ui.model.pulls["pulls"] == []


def test_nothing_is_read_while_the_pane_is_folded(
    ui: HeadlessUI, repo: Path, github: GitHub
) -> None:
    ui.call("project.add", str(repo))
    told(ui, lambda p: p is not None and p["message"] == pulls.NONE, "the first read")
    current = next(w for w in ui.model.workspaces if w["current"])
    ui.client.notify("ui.pulls_folded", current["id"], True)
    wait_for(
        lambda: (ui.idle(), next(w for w in ui.model.workspaces if w["current"]))[1]["pulls_folded"]
    )
    asked = len(github.calls)
    ui.call("pulls.refresh")
    ui.idle()
    assert len(github.calls) == asked
    # Unfolded, the list is read again only if it is out of date: it is not.
    ui.client.notify("ui.pulls_folded", current["id"], False)
    ui.idle()
    assert len(github.calls) == asked


def test_a_pull_request_is_opened_in_the_browser(
    ui: HeadlessUI, repo: Path, github: GitHub, opened: Path
) -> None:
    github.answer([pull(9, "Other", "other"), pull(8, "This branch", "main")])
    ui.call("project.add", str(repo))
    told(ui, lambda p: p is not None and p["message"] is None, "being told the list")
    ui.call("pulls.open", 9)
    wait_for(lambda: opened.exists(), "the browser being started")
    # With no number, the pull request of the branch that is checked out.
    ui.call("pulls.open")
    wait_for(lambda: len(opened.read_text().splitlines()) == 2, "the browser started again")
    assert opened.read_text().splitlines() == [
        "https://github.com/owner/repo/pull/9",
        "https://github.com/owner/repo/pull/8",
    ]
    ui.call("pulls.open", 3)
    wait_for(lambda: (ui.idle(), ui.message)[1] == "No open pull request is numbered 3")
