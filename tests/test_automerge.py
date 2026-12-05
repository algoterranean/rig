"""The rules of `.github/scripts/automerge.py`: which pull requests merge themselves."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / ".github" / "scripts" / "automerge.py"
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


def rig_summary(score: int, commit: str = HEAD, *, by: str = "github-actions[bot]") -> Any:
    """The rig review's summary comment, in the form that `review.py` writes."""
    body = (
        f"### Rig review\n\nIt adds a thing.\n\n## Confidence score: {score}/5\n\n"
        f"The review found no faults.\n\n<!-- rig_review_score:{score} -->\n\n"
        f"<sub>Last reviewed commit: [{commit[:8]}](https://github.com/me/rig/commit/{commit})"
        " · `doc/REVIEW.md`</sub>"
    )
    return summary(0, by=by) | {"body": body}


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
    **more: Any,
) -> tuple[bool, str]:
    files = [changed("rig/git.py")] if files is None else files
    # Greptile is the engine of the tests that name none.  The repository's default is the
    # rig review (`chosen`).
    more.setdefault("engine", automerge.BY_GREPTILE)
    return automerge.decide(
        pull(changed_files=len(files)) if pr is None else pr,
        [summary(5)] if comments is None else comments,
        [check(), check("matrix.os", "skipped")] if checks is None else checks,
        statuses or [],
        files,
        owner="me",
        repo="me/rig",
        branch="main",
        **more,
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


# -- the switch --------------------------------------------------------------------------

BOTH = [summary(5), rig_summary(5)]


@pytest.mark.parametrize("value", ["greptile", "Greptile", "both", "BOTH"])
def test_greptiles_score_merges_under_greptile_and_both(value: str) -> None:
    engine = automerge.chosen(value)
    assert engine is automerge.BY_GREPTILE
    assert decide(comments=BOTH, engine=engine) == (
        True,
        "Greptile gave ab0ef975 5/5 and its 2 checks passed",
    )
    # The rig review's score counts for nothing, whether it is higher or lower.
    assert decide(comments=[summary(5), rig_summary(2)], engine=engine)[0]
    assert decide(comments=[summary(4), rig_summary(5)], engine=engine) == (
        False,
        "Greptile's score is 4/5",
    )
    assert decide(comments=[rig_summary(5)], engine=engine) == (False, "Greptile has not scored it")
    # Neither does a rig review that the owner ran.
    assert decide(comments=[rig_summary(5, by="me")], engine=engine) == (
        False,
        "Greptile has not scored it",
    )


# The rig review is the default: no value, and every value that is not Greptile's.
@pytest.mark.parametrize("value", [None, "", "rig", "RIG", "rgi", " greptile", "greptile,both"])
def test_the_rig_reviews_score_merges_under_every_other_value(value: str | None) -> None:
    engine = automerge.chosen(value)
    assert engine is automerge.BY_RIG
    assert decide(comments=BOTH, engine=engine) == (
        True,
        "the rig reviewer gave ab0ef975 5/5 and its 2 checks passed",
    )
    # Greptile's score counts for nothing, whether it is higher or lower.
    assert decide(comments=[summary(2), rig_summary(5)], engine=engine)[0]
    assert decide(comments=[summary(5), rig_summary(4)], engine=engine) == (
        False,
        "the rig reviewer's score is 4/5",
    )
    assert decide(comments=[summary(5)], engine=engine) == (
        False,
        "the rig reviewer has not scored it",
    )
    assert decide(comments=[summary(5), rig_summary(5, OLDER)], engine=engine) == (
        False,
        "the rig reviewer's 5/5 is for 540053c0, and the head is now ab0ef975",
    )
    bare = rig_summary(5) | {"body": "<!-- rig_review_score:5 -->"}
    assert decide(comments=[bare], engine=engine) == (
        False,
        "the rig reviewer's summary does not name the commit that it reviewed",
    )


def test_a_rig_review_that_the_owner_ran_counts() -> None:
    # `rig-review.sh` writes with the owner's own login.  The owner of the tests is `me`.
    rig = automerge.BY_RIG
    earned = "the rig reviewer gave ab0ef975 5/5 and its 2 checks passed"
    assert decide(comments=[rig_summary(5, by="me")], engine=rig) == (True, earned)
    assert decide(comments=[rig_summary(3, by="me")], engine=rig) == (
        False,
        "the rig reviewer's score is 3/5",
    )
    # The summary changed last counts, whichever of the two wrote it.
    late = {"updated_at": "2026-12-06T00:00:00Z"}
    assert decide(comments=[rig_summary(5), rig_summary(4, by="me") | late], engine=rig) == (
        False,
        "the rig reviewer's score is 4/5",
    )
    assert decide(comments=[rig_summary(4, by="me"), rig_summary(5) | late], engine=rig)[0]
    # A comment of the owner's that only quotes the marker is not a summary, though it is newer.
    quoted = rig_summary(5, by="me") | late
    quoted["body"] = "The summary ends with this:\n\n" + quoted["body"]
    assert decide(comments=[rig_summary(4, by="me"), quoted], engine=rig) == (
        False,
        "the rig reviewer's score is 4/5",
    )
    assert automerge.HEADING == "### Rig review" and rig_summary(5)["body"].startswith("### Rig")
    # Without the owner's name no person's summary counts.
    assert automerge.review([rig_summary(5, by="me")], "me/rig", rig) is None
    assert automerge.review([rig_summary(5, by="me")], "me/rig", rig, "me") == (5, HEAD)


def test_a_forged_marker_of_the_rig_review_is_not_counted() -> None:
    rig = automerge.BY_RIG
    why = "the rig reviewer has not scored it"
    # Anyone can write the marker in a comment: only the bot's and the owner's count.
    assert decide(comments=[rig_summary(5, by="someone")], engine=rig) == (False, why)
    # Greptile quotes what it reviews, so its comment could hold the marker.
    assert decide(comments=[rig_summary(5, by="greptile-apps[bot]")], engine=rig) == (False, why)
    person = rig_summary(5) | {"user": {"login": "github-actions[bot]", "type": "User"}}
    assert decide(comments=[person], engine=rig) == (False, why)
    # Greptile's own marker in the bot's comment, or in the owner's, is not the rig review's score.
    for by in ("github-actions[bot]", "me"):
        wrong = rig_summary(5, by=by) | {"body": summary(5)["body"]}
        assert decide(comments=[wrong], engine=rig) == (False, why)
    forged = [rig_summary(4), rig_summary(5, by="someone"), rig_summary(5, by="greptile-apps[bot]")]
    assert decide(comments=forged, engine=rig) == (False, "the rig reviewer's score is 4/5")
    # And the other way: neither the rig review's bot nor the owner can give Greptile's score.
    for by in ("github-actions[bot]", "me"):
        assert decide(comments=[summary(5, by=by)]) == (False, "Greptile has not scored it")


def test_the_rig_reviews_check_counts_only_under_rig() -> None:
    rig = automerge.BY_RIG
    passed = [check(), check("rig review")]
    assert decide(comments=BOTH, checks=passed, engine=rig) == (
        True,
        "the rig reviewer gave ab0ef975 5/5 and its 2 checks passed",
    )
    # A second review of the same commit that still runs, or that failed, keeps the merge back.
    assert decide(comments=BOTH, checks=[check(), check("rig review", None)], engine=rig) == (
        False,
        "checks have not finished: rig review",
    )
    for conclusion in ("failure", "cancelled"):
        failed = [check(), check("rig review", conclusion)]
        assert decide(comments=BOTH, checks=failed, engine=rig) == (
            False,
            "checks failed: rig review",
        )
        # Under `both` the same failure keeps nothing back.
        assert decide(comments=BOTH, checks=failed, engine=automerge.chosen("both")) == (
            True,
            "Greptile gave ab0ef975 5/5 and its 1 checks passed",
        )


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


def relabel(labels: list[str], score: int | None, engine: Any = None) -> Any:
    return automerge.relabel(labels, score, engine or automerge.BY_GREPTILE)


def test_the_label_of_the_score() -> None:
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


def test_the_label_names_the_engine() -> None:
    rig = automerge.BY_RIG
    assert relabel(["bug"], 4, rig) == ("rig 4/5", [])
    assert relabel(["rig 4/5"], 4, rig) == (None, [])
    assert relabel(["rig 3/5"], 5, rig) == ("rig 5/5", ["rig 3/5"])
    # A change of engine takes the other engine's label off, with a score or without one.
    assert relabel(["greptile 5/5", "bug"], 4, rig) == ("rig 4/5", ["greptile 5/5"])
    assert relabel(["greptile 5/5"], None, rig) == (None, ["greptile 5/5"])
    assert relabel(["rig 5/5", "greptile 4/5"], 4) == (None, ["rig 5/5"])
    assert relabel(["rig 5/5"], None) == (None, ["rig 5/5"])
    assert relabel(["rig 5/5 maybe", "rig", "trig 5/5"], None) == (None, [])


def flags(text: str) -> list[str]:
    """The flags of `claude -p` in TEXT: all of them, up to the file that it reads."""
    found = re.search(r"claude -p (--output-format.*?)<", text, re.S)
    assert found is not None
    return found.group(1).replace("\\\n", " ").split()


def test_the_files_agree_on_the_switch_and_on_the_reviewers_flags() -> None:
    # Greptile reads `greptile.json` from the branch of the pull request.  It reviews only
    # when it is asked: the rig review is the default.
    told = json.loads((ROOT / "greptile.json").read_text(encoding="utf-8"))
    assert told == {"autoReview": [], "skipReview": "AUTOMATIC"}
    workflows = ROOT / ".github" / "workflows"
    review = (workflows / "review.yml").read_text(encoding="utf-8")
    assert f"name: {automerge.REVIEW_CHECK}\n" in review
    # The review's workflow runs under every value for which the rig review is the engine.
    assert "vars.REVIEW_ENGINE != 'greptile'\n" in review
    merge = (workflows / "automerge.yml").read_text(encoding="utf-8")
    assert "REVIEW_ENGINE: ${{ vars.REVIEW_ENGINE }}" in merge
    # A comment that a workflow's token writes starts no workflow, so the end of a review does.
    assert "workflows: [CI, Review]" in merge and "name: Review\n" in review
    # A review that the owner ran is a comment of the owner's with the marker.
    assert "github.event.comment.user.login == github.repository_owner" in merge
    assert "contains(github.event.comment.body, 'rig_review_score:')" in merge
    assert automerge.BY_RIG.score.search("<!-- rig_review_score:5 -->")
    # The owner's machine runs the reviewer with the flags of the workflow, the guard among them.
    local = (ROOT / ".claude" / "scripts" / "rig-review.sh").read_text(encoding="utf-8")
    assert flags(local) == flags(review)
    assert "--settings trusted/.github/review/settings.json" in " ".join(flags(local))
    assert flags(local)[-4:] == [
        "--disallowedTools",
        '"mcp__*"',
        "${REVIEW_MODEL:+--model",
        '"$REVIEW_MODEL"}',
    ]
    # After `cd "$work"` the script is outside the checkout, so `gh` is told the repository.
    assert 'gh variable get REVIEW_MODEL --repo "$repo"' in local
    # A reviewer that is not the default branch's writes nothing.
    assert 'if [ -n "${RIG_REVIEW_TRUSTED:-}" ]' in local and 'dry="--dry-run"\nfi' in local
    assert (
        "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB" in local and "CLAUDE_CODE_SUBPROCESS_ENV_SCRUB" in review
    )
