"""The rules of `.github/scripts/automerge.py`: which pull requests merge themselves."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

SCRIPT = Path(__file__).parent.parent / ".github" / "scripts" / "automerge.py"
spec = importlib.util.spec_from_file_location("automerge", SCRIPT)
assert spec is not None and spec.loader is not None
automerge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(automerge)

HEAD = "ab0ef9757915da391ecf55ae7927543495ce04f7"
OLDER = "540053c03f8c018d6b887939e06351d31b96ee81"


def summary(score: int, commit: str = HEAD, *, by: str = "greptile-apps[bot]", **more: Any) -> Any:
    """Greptile's summary comment, as it writes it."""
    body = (
        "<h3>Greptile Summary</h3>\n\nIt adds a thing.\n\n"
        f'<h2>Confidence Score: {score}/5<a href="https://app.greptile.com/api/retrigger?id=1">'
        "</a></h2>\n\n- Safe to merge.\n\n"
        f"<!-- greptile_confidence_score:{score} -->\n\n"
        f'<sub>Reviews (2) · Last reviewed commit: ["What a [review] found (x)..."]'
        f"(https://github.com/me/rig/commit/{commit}) · "
        "[Reviewed by Greptile](https://www.greptile.com/?utm_source=greptile_review)</sub>"
    )
    kind = "Bot" if by.endswith("[bot]") else "User"
    return {
        "user": {"login": by, "type": kind},
        "updated_at": "2026-12-02T08:20:26Z",
        "body": body,
    } | more


def pull(**changes: Any) -> Any:
    pr = {
        "user": {"login": "me"},
        "draft": False,
        "base": {"ref": "main"},
        "head": {"sha": HEAD},
        "mergeable": True,
        "changed_files": 1,
    }
    return pr | changes


def check(name: str = "frontend", conclusion: str | None = "success") -> Any:
    status = "completed" if conclusion else "in_progress"
    return {"name": name, "status": status, "conclusion": conclusion}


def changed(name: str, was: str | None = None) -> Any:
    """A file that a pull request changes, or one that it moved from WAS, as GitHub lists it."""
    if was is None:
        return {"filename": name, "status": "modified"}
    return {"filename": name, "status": "renamed", "previous_filename": was}


def decide(
    pr: Any = None,
    comments: list[Any] | None = None,
    checks: list[Any] | None = None,
    statuses: list[Any] | None = None,
    files: list[Any] | None = None,
) -> tuple[bool, str]:
    files = [changed("rig/git.py")] if files is None else files
    return automerge.decide(
        pull(changed_files=len(files)) if pr is None else pr,
        [summary(5)] if comments is None else comments,
        [check(), check("matrix.os", "skipped")] if checks is None else checks,
        statuses or [],
        files,
        owner="me",
        repo="me/rig",
        branch="main",
    )


def test_five_out_of_five_on_the_head_with_the_checks_passed_is_merged() -> None:
    assert decide() == (True, "Greptile gave ab0ef975 5/5 and its 2 checks passed")
    # Whether it can be merged is not known at once: GitHub is asked, and may refuse.
    assert decide(pull(mergeable=None))[0]


def test_only_the_owners_that_are_ready_and_for_the_default_branch() -> None:
    assert decide(pull(user={"login": "someone"})) == (False, "it is not me's")
    assert decide(pull(draft=True)) == (False, "it is a draft")
    assert decide(pull(base={"ref": "release"})) == (False, "it is for release, not main")
    assert decide(pull(mergeable=False)) == (False, "it conflicts with main")


def test_the_score_is_greptiles_and_must_be_five() -> None:
    assert decide(comments=[]) == (False, "Greptile has not scored it")
    assert decide(comments=[summary(4)]) == (False, "Greptile's score is 4/5")
    # Anyone can write the marker in a comment: only Greptile's counts.
    assert decide(comments=[summary(5, by="someone")]) == (False, "Greptile has not scored it")
    forged = summary(5) | {"user": {"login": "greptile-apps[bot]", "type": "User"}}
    assert decide(comments=[forged]) == (False, "Greptile has not scored it")
    assert decide(comments=[summary(4), summary(5, by="someone")])[1] == "Greptile's score is 4/5"
    # Other comments of Greptile's have no score, and the summary changed last is the one.
    chat = summary(5) | {"body": "Sure, here is why.", "updated_at": "2026-12-03T00:00:00Z"}
    old = summary(5, updated_at="2026-12-01T00:00:00Z")
    assert decide(comments=[old, summary(3), chat])[1] == "Greptile's score is 3/5"
    assert decide(comments=[summary(3, updated_at="2026-12-01T00:00:00Z"), summary(5)])[0]


def test_the_score_must_be_for_the_head_commit() -> None:
    assert decide(comments=[summary(5, OLDER)]) == (
        False,
        "Greptile's 5/5 is for 540053c0, and the head is now ab0ef975",
    )
    # A summary that does not say what was reviewed, or names a commit somewhere else.
    bare = summary(5) | {"body": "<!-- greptile_confidence_score:5 -->"}
    why = "Greptile's summary does not name the commit that it reviewed"
    assert decide(comments=[bare]) == (False, why)
    elsewhere = summary(5)
    elsewhere["body"] = elsewhere["body"].replace("github.com/me/rig/", "github.com/me/other/")
    assert decide(comments=[elsewhere]) == (False, why)


def test_the_rig_reviews_check_decides_nothing() -> None:
    # The review may still run, or have failed, when Greptile's 5/5 and the other checks are in.
    for conclusion in (None, "failure", "cancelled", "success"):
        merge, why = decide(checks=[check(), check("rig review", conclusion)])
        assert (merge, why) == (True, "Greptile gave ab0ef975 5/5 and its 1 checks passed")
    assert decide(checks=[check("rig review")]) == (False, "no check has run on ab0ef975")
    assert not decide(checks=[check("smoke", "failure"), check("rig review")])[0]


def test_the_checks_must_have_finished_and_passed() -> None:
    assert decide(checks=[]) == (False, "no check has run on ab0ef975")
    assert decide(checks=[check(), check("smoke", None)]) == (
        False,
        "checks have not finished: smoke",
    )
    assert decide(checks=[check("smoke", "failure"), check(), check("wheel", "cancelled")]) == (
        False,
        "checks failed: smoke, wheel",
    )
    assert decide(statuses=[{"context": "deploy", "state": "pending"}]) == (
        False,
        "checks have not finished: deploy",
    )
    assert decide(statuses=[{"context": "deploy", "state": "error"}]) == (
        False,
        "checks failed: deploy",
    )
    assert decide(statuses=[{"context": "deploy", "state": "success"}])[0]


def test_a_change_under_dot_github_is_merged_by_hand() -> None:
    earned = "so merge it by hand: Greptile gave ab0ef975 5/5 and its 2 checks passed"
    # The rules of the merge themselves, with 5/5 and the checks passed.
    assert decide(files=[changed("rig/git.py"), changed(".github/scripts/automerge.py")]) == (
        False,
        f"it changes .github/scripts/automerge.py, {earned}",
    )
    workflows = [changed(".github/workflows/ci.yml"), changed(".github/workflows/automerge.yml")]
    assert decide(files=workflows) == (
        False,
        f"it changes .github/workflows/automerge.yml and 1 more under .github/, {earned}",
    )
    # A file that is moved out of the directory is taken from it.
    assert decide(files=[changed("scripts/automerge.py", was=".github/scripts/automerge.py")]) == (
        False,
        f"it changes .github/scripts/automerge.py, {earned}",
    )
    # Only other files, and names that only look like the directory's.
    others = [changed("rig/git.py"), changed("doc/.github/x.md"), changed(".githubx/y.py")]
    assert decide(files=others) == (True, "Greptile gave ab0ef975 5/5 and its 2 checks passed")
    assert decide(files=[changed("tests/b.py", was="tests/a.py")])[0]
    # What keeps any pull request back is said first: this one is not ready to merge by hand.
    assert decide(comments=[summary(4)], files=workflows) == (False, "Greptile's score is 4/5")


def test_a_list_of_files_that_is_not_whole_is_merged_by_hand() -> None:
    # GitHub lists 3000 files at most, and one under `.github/` could be past the end.
    listed = [changed(f"rig/{n}.py") for n in range(3)]
    assert decide(pull(changed_files=3001), files=listed) == (
        False,
        "GitHub listed 3 of the 3001 files that it changes, so merge it by hand: "
        "Greptile gave ab0ef975 5/5 and its 2 checks passed",
    )
    assert not decide(pull(), files=[])[0]


def test_the_label_of_the_score() -> None:
    relabel = automerge.relabel
    assert relabel(["bug"], 4) == ("greptile 4/5", [])
    assert relabel(["greptile 4/5", "bug"], 4) == (None, [])
    # A new score takes the place of the old one.
    assert relabel(["greptile 4/5", "bug"], 5) == ("greptile 5/5", ["greptile 4/5"])
    assert relabel(["greptile 1/5", "greptile 5/5", "greptile 3/5"], 5) == (
        None,
        ["greptile 1/5", "greptile 3/5"],
    )
    # No score: no label, and other people's labels are left alone.
    assert relabel(["greptile 2/5", "greptile", "greptile 2/5 maybe"], None) == (
        None,
        ["greptile 2/5"],
    )
    assert relabel([], None) == (None, [])
