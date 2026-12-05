#!/usr/bin/env python3
"""Merge the owner's pull requests that the reviewer has given 5/5.

`.github/workflows/automerge.yml` runs this, and says when.  A run looks at
every open pull request, so it does not matter which event started it or
whether an earlier run was cancelled.  A pull request is merged when all of
these hold:

- the owner of the repository opened it, it is not a draft, and it is for
  the default branch;
- the last score in the reviewer's summary comment is 5;
- the commit that the summary names as the last one reviewed is the head of
  the pull request, so that a push after the review is not merged unreviewed;
- every check on the head has finished and none failed;
- it does not conflict with the default branch;
- it changes no file under `.github/`.

A pull request that changes a file under `.github/` is merged by hand.  The
rules of the merge, the workflows and what the reviewer is told are there.  A
pull request that weakens them would otherwise be judged by the old ones and
then merged by them.

The reviewer is the rig review or Greptile (`doc/REVIEW.md`).  The variable
`REVIEW_ENGINE` of the repository says whose score counts, and the workflow
passes it in the environment:

- `rig`, no value, or any value that is not one of the two below: the rig
  review's score counts.  Its summary counts when the bot of GitHub Actions
  wrote it, and when the owner of the repository did: a review that is run
  on the owner's machine (`.claude/scripts/rig-review.sh`) writes as the
  owner.  The check `rig review` is then a check like any other.
- `greptile` or `both`: Greptile's score counts.  The check `rig review` is
  left out, so that a rig review that is still running, or that failed,
  keeps nothing back.

Each of the owner's pull requests that the reviewer has scored also gets a
label, `rig 4/5` or `greptile 4/5`, so that the score is in the list of pull
requests.  The label is the last score that the reviewer gave, even when a
push has come since.  A pull request that is merged by hand gets the label
too.

It needs the `gh` command and a token in `GH_TOKEN`.  With `--dry-run` it
says what it would do, and merges and labels nothing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from typing import Any, NamedTuple
from urllib.parse import quote

WANTED = 5
# What a finished check may conclude with.  A job that an `if` left out is "skipped".
PASSED = {"success", "skipped", "neutral"}
# The check of the rig review, which is the name of the job in `review.yml`.  It counts
# only when the rig review's score does.
REVIEW_CHECK = "rig review"
# A pull request that changes a file under this directory is merged by hand.
GUARDED = ".github/"


class Engine(NamedTuple):
    """A reviewer whose score can merge a pull request."""

    label: str  # the word in the label of the score, `greptile 4/5`
    name: str  # what the reasons call it
    author: str  # the bot that writes its summary comment
    score: re.Pattern[str]  # the marker of the score in that comment
    checked: bool  # whether the check REVIEW_CHECK counts
    local: bool  # whether a summary that the owner of the repository wrote counts too


GREPTILE = "greptile-apps[bot]"
SCORE = re.compile(r"<!--\s*greptile_confidence_score:\s*(\d+)\s*-->")
BY_GREPTILE = Engine("greptile", "Greptile", GREPTILE, SCORE, checked=False, local=False)
# `review.py` writes the rig review's summary (`marker`).  In the workflow it writes with the
# workflow's token (`BOT`), and on the owner's machine with the owner's own login.
BY_RIG = Engine(
    "rig",
    "the rig reviewer",
    "github-actions[bot]",
    re.compile(r"<!--\s*rig_review_score:\s*(\d+)\s*-->"),
    checked=True,
    local=True,
)
# How `review.py` starts the rig review's summary (`HEADING` there).  A comment of the
# owner's is a summary only when it starts so: the owner writes other comments, and one of
# them may quote the marker.
HEADING = "### Rig review"
# The values of `REVIEW_ENGINE` that have a meaning.  `greptile` and `both` make Greptile's
# score the one that counts.
VALUES = ("greptile", "rig", "both")

# The foot of the summary: `Last reviewed commit: ["title"](https://github.com/o/r/commit/SHA)`.
REVIEWED = (
    r"Last reviewed commit:\s*\[[^\n]*?\]\(https://github\.com/{repo}/commit/([0-9a-f]{{40}})\)"
)

# The labels that show the score, and their colours, from red to green.
LABEL = re.compile(r"(?:greptile|rig) \d+/5")
COLOURS = {1: "b60205", 2: "d93f0b", 3: "fbca04", 4: "bfd4a0", 5: "0e8a16"}

Json = dict[str, Any]


def chosen(value: str | None) -> Engine:
    """The engine that the value of `REVIEW_ENGINE` names.

    The rig review is the default: it is the engine for every value but
    `greptile` and `both`, so that a value with a mistake in it changes
    nothing.  GitHub compares the value without regard to case in
    `review.yml`, and so does this.
    """
    return BY_GREPTILE if (value or "").lower() in ("greptile", "both") else BY_RIG


def wrote(comment: Json, engine: Engine, owner: str) -> bool:
    """Whether COMMENT is by an author whose summary counts for ENGINE.

    That is the engine's bot.  For an engine that is also run on the owner's
    machine it is OWNER too, the owner of the repository, in a comment that
    starts as a summary starts.
    """
    user = comment["user"]
    if user["login"] == engine.author and user["type"] == "Bot":
        return True
    mine = engine.local and bool(owner) and user["login"] == owner
    return mine and comment["body"].startswith(HEADING)


def review(
    comments: list[Json], repo: str, engine: Engine, owner: str = ""
) -> tuple[int, str] | None:
    """The score and the reviewed commit in the summary of ENGINE on a pull request.

    None when the engine has not scored it.  The commit is "" when the summary
    does not name one.  A reviewer keeps one summary and rewrites it at each
    review; if there are several, the one changed last is the one that counts.
    The last score and the last commit in the summary count: a reviewer writes
    them at the end, after any text that it quotes.  OWNER is the owner of
    the repository, whose summary counts for the rig review (`wrote`).
    """
    scored = [c for c in comments if wrote(c, engine, owner) and engine.score.search(c["body"])]
    if not scored:
        return None
    body = max(scored, key=lambda c: c["updated_at"])["body"]
    commits = re.findall(REVIEWED.format(repo=re.escape(repo)), body)
    return int(engine.score.findall(body)[-1]), commits[-1] if commits else ""


def relabel(labels: list[str], score: int | None, engine: Engine) -> tuple[str | None, list[str]]:
    """The score's label to add to a pull request that has LABELS, and the ones to remove.

    A pull request has one label of the score at most, which names ENGINE, and
    none when there is no score.  The label to add is None when it is there
    already.
    """
    wanted = None if score is None else f"{engine.label} {score}/5"
    stale = [name for name in labels if LABEL.fullmatch(name) and name != wanted]
    return (None if wanted in labels else wanted), stale


def guarded(pr: Json, files: list[Json]) -> str | None:
    """Why PR, which changes FILES, is merged by hand, or None when it need not be.

    FILES is GitHub's list of the files that the pull request changes.  A file
    that was moved counts under both of its names, so that one moved out of
    `.github/` counts.  GitHub lists 3000 files at most.  A pull request with
    more is merged by hand, because a file under `.github/` could be among the
    ones that are not listed.
    """
    names = {f["filename"] for f in files} | {f.get("previous_filename") or "" for f in files}
    found = sorted(name for name in names if name.startswith(GUARDED))
    if found:
        more = f" and {len(found) - 1} more under {GUARDED}" if len(found) > 1 else ""
        return f"it changes {found[0]}{more}"
    if pr.get("changed_files") != len(files):
        return f"GitHub listed {len(files)} of the {pr.get('changed_files')} files that it changes"
    return None


def decide(
    pr: Json,
    comments: list[Json],
    checks: list[Json],
    statuses: list[Json],
    files: list[Json],
    *,
    owner: str,
    repo: str,
    branch: str,
    engine: Engine,
) -> tuple[bool, str]:
    """Whether to merge PR, and the reason, which is for a person to read.

    ENGINE is the reviewer whose score counts.
    """
    head = pr["head"]["sha"]
    if pr["user"]["login"] != owner:
        return False, f"it is not {owner}'s"
    if pr["draft"]:
        return False, "it is a draft"
    if pr["base"]["ref"] != branch:
        return False, f"it is for {pr['base']['ref']}, not {branch}"
    who = engine.name
    found = review(comments, repo, engine, owner)
    if found is None:
        return False, f"{who} has not scored it"
    score, commit = found
    if score != WANTED:
        return False, f"{who}'s score is {score}/5"
    if not commit:
        return False, f"{who}'s summary does not name the commit that it reviewed"
    if commit != head:
        return False, f"{who}'s 5/5 is for {commit[:8]}, and the head is now {head[:8]}"
    if not engine.checked:
        checks = [c for c in checks if c["name"] != REVIEW_CHECK]
    if not checks:
        return False, f"no check has run on {head[:8]}"
    running = sorted({c["name"] for c in checks if c["status"] != "completed"})
    running += sorted({s["context"] for s in statuses if s["state"] == "pending"})
    if running:
        return False, "checks have not finished: " + ", ".join(running)
    failed = sorted({c["name"] for c in checks if c["conclusion"] not in PASSED})
    failed += sorted({s["context"] for s in statuses if s["state"] != "success"})
    if failed:
        return False, "checks failed: " + ", ".join(failed)
    if pr.get("mergeable") is False:
        return False, f"it conflicts with {branch}"
    earned = f"{who} gave {head[:8]} 5/5 and its {len(checks)} checks passed"
    by_hand = guarded(pr, files)
    if by_hand:
        return False, f"{by_hand}, so merge it by hand: {earned}"
    return True, earned


# -- GitHub ------------------------------------------------------------------------------


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def rows(path: str, each: str = ".[]") -> list[Json]:
    """Every item of a list that GitHub gives a page at a time."""
    out = gh("api", "--paginate", path, "--jq", each)
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def say(line: str) -> None:
    print(line, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as file:
            file.write(f"- {line}\n")


def label(repo: str, pr: Json, score: int | None, engine: Engine, dry_run: bool) -> None:
    """Make the label of ENGINE's score the one that PR has."""
    number = pr["number"]
    add, remove = relabel([each["name"] for each in pr["labels"]], score, engine)
    if dry_run:
        changes = ([f"gain the label {add}"] if add else []) + [f"lose {name}" for name in remove]
        if changes:
            say(f"#{number} would {' and '.join(changes)}")
        return
    for name in remove:
        gh("api", "-X", "DELETE", f"repos/{repo}/issues/{number}/labels/{quote(name, safe='')}")
    if add and score is not None:
        who = engine.name[0].upper() + engine.name[1:]
        about = f"{who}'s confidence score for the pull request is {score} of 5"
        colour = COLOURS.get(score, "ededed")
        # `--force` gives a label that is there already this colour and description.
        gh("label", "create", add, "--repo", repo, "--color", colour, "-d", about, "--force")
        gh("api", "-X", "POST", f"repos/{repo}/issues/{number}/labels", "-f", f"labels[]={add}")
        say(f"#{number} labelled {add}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY"), required=False)
    parser.add_argument("--dry-run", action="store_true", help="say what would be merged")
    args = parser.parse_args()
    repo: str = args.repo or parser.error("no --repo and no GITHUB_REPOSITORY")
    about = json.loads(gh("api", f"repos/{repo}"))
    owner, branch = about["owner"]["login"], about["default_branch"]
    value = os.environ.get("REVIEW_ENGINE", "")
    engine = chosen(value)
    known = "" if not value or value.lower() in VALUES else ", which is not a value that is known"
    say(f"REVIEW_ENGINE is {value or 'not set'}{known}: {engine.name}'s 5/5 merges")

    merged = failed = 0
    for listed in rows(f"repos/{repo}/pulls?state=open&per_page=100"):
        number = listed["number"]
        if listed["user"]["login"] != owner:
            say(f"#{number} left: it is not {owner}'s")
            continue
        pr = json.loads(gh("api", f"repos/{repo}/pulls/{number}"))
        head = pr["head"]["sha"]
        comments = rows(f"repos/{repo}/issues/{number}/comments?per_page=100")
        found = review(comments, repo, engine, owner)
        try:
            label(repo, pr, found[0] if found else None, engine, args.dry_run)
        except subprocess.CalledProcessError as error:  # the label is not worth a merge
            failed += 1
            say(f"#{number} not labelled: {error.stderr.strip()}")
        merge, why = decide(
            pr,
            comments,
            rows(f"repos/{repo}/commits/{head}/check-runs?per_page=100", ".check_runs[]"),
            rows(f"repos/{repo}/commits/{head}/status?per_page=100", ".statuses[]"),
            rows(f"repos/{repo}/pulls/{number}/files?per_page=100"),
            owner=owner,
            repo=repo,
            branch=branch,
            engine=engine,
        )
        if not merge:
            say(f"#{number} left: {why}")
        elif args.dry_run:
            say(f"#{number} would be merged: {why}")
        else:
            # `sha` makes GitHub refuse if the head has moved since it was looked at.
            done = subprocess.run(
                ["gh", "api", "-X", "PUT", f"repos/{repo}/pulls/{number}/merge"]
                + ["-f", "merge_method=merge", "-f", f"sha={head}"],
                capture_output=True,
                text=True,
            )
            if done.returncode == 0:
                merged += 1
                say(f"#{number} merged: {why}")
            else:
                failed += 1
                say(f"#{number} NOT merged, though {why}: {(done.stdout + done.stderr).strip()}")

    if merged:
        # A push that the workflow's own token makes starts no workflow, so the
        # checks of the default branch are asked for by name.
        done = subprocess.run(
            ["gh", "workflow", "run", "ci.yml", "--repo", repo, "--ref", branch],
            capture_output=True,
            text=True,
        )
        if done.returncode != 0:
            failed += 1
            say(f"the checks of {branch} were not started: {done.stderr.strip()}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
