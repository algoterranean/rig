#!/usr/bin/env python3
"""The parts of the rig review that are not the model's: its prompt and its comments.

`.github/workflows/review.yml` runs this twice, and `doc/REVIEW.md` says why
the review is built this way.

    review.py prompt --changed FILE              print the prompt for the model
    review.py post --result FILE --changed FILE --diff FILE   write the review

The model reads the code and returns a result (`.github/review/schema.json`).
It is given no token for GitHub.  This script checks the result, lowers a
score that the result does not support, and writes two things on the pull
request: a review with a comment at each fault, and one summary comment that
it rewrites at each review.  The summary names the score and the commit in
the form that `automerge.py` looks for.

It needs the `gh` command and a token in `GH_TOKEN`.  With `--dry-run`, `post`
prints what it would write.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent.parent / "review"
BOT = "github-actions[bot]"
SEVERITIES = ("bug", "risk", "nit")
# GitHub refuses a comment body longer than 65536 characters.
LONGEST = 60000

Json = dict[str, Any]


def prompt(template: str, rules: str, event: Json, changed: list[str]) -> str:
    """The prompt for the model, from the template and the pull request of EVENT."""
    pr = event["pull_request"]
    values = {
        "{base}": pr["base"]["sha"],
        "{head}": pr["head"]["sha"],
        "{changed}": "\n".join(f"  - `{path}`" for path in changed),
        "{rules}": rules.strip(),
        "{title}": pr.get("title") or "",
        "{body}": pr.get("body") or "(none)",
    }
    # One pass, so that a placeholder in the title or the text of the pull request stays as it is.
    return re.sub("|".join(map(re.escape, values)), lambda found: values[found.group()], template)


def parse(payload: Json) -> Json:
    """The model's result from what `claude -p --output-format json` printed.

    Raises ValueError when the run failed or the result is not what the schema
    asks for.  The schema is enforced where the model runs, and checked again
    here because the score decides a merge.
    """
    if payload.get("is_error"):
        raise ValueError(f"the run failed: {str(payload.get('result'))[:300]}")
    result = payload.get("structured_output")
    if not isinstance(result, dict):
        raise ValueError("the run ended without a result")
    score = result.get("score")
    if type(score) is not int or not 1 <= score <= 5:
        raise ValueError(f"the score is {score!r}, not a whole number from 1 to 5")
    if not isinstance(result.get("summary"), str):
        raise ValueError("there is no summary")
    examined = result.get("examined")
    if not isinstance(examined, list) or not all(isinstance(path, str) for path in examined):
        raise ValueError("the list of examined files is not a list of paths")
    findings = result.get("findings")
    if not isinstance(findings, list):
        raise ValueError("the findings are not a list")
    for each in findings:
        if (
            not isinstance(each, dict)
            or not isinstance(each.get("path"), str)
            or type(each.get("line")) is not int
            or each.get("severity") not in SEVERITIES
            or not isinstance(each.get("body"), str)
        ):
            raise ValueError(f"a finding is malformed: {str(each)[:200]}")
    return result


def tidy(path: str) -> str:
    """PATH from the root of the repository, however the model wrote it."""
    path = path.strip().removeprefix("./")
    return path.removeprefix("pr/")


def unexamined(result: Json, changed: list[str]) -> list[str]:
    """The changed files that the model does not say it examined."""
    seen = {tidy(path) for path in result["examined"]}
    return [path for path in changed if path not in seen]


def gate(result: Json, changed: list[str]) -> tuple[int, str]:
    """The score that the result supports, and why it is lower than the model's, or "".

    The model's score is kept unless it is 5 and the result itself speaks
    against a 5: a fault of severity `bug`, or a changed file left unexamined.
    """
    score = result["score"]
    if score < 5:
        return score, ""
    bugs = sum(1 for each in result["findings"] if each["severity"] == "bug")
    if bugs:
        return 4, f"lowered from 5, because the review reports {bugs} of severity `bug`"
    missing = unexamined(result, changed)
    if missing:
        return 4, f"lowered from 5, because {len(missing)} changed files were not examined"
    return 5, ""


def commentable(diff: str) -> dict[str, set[int]]:
    """The lines of each file that a review comment can be put on.

    DIFF is a unified diff.  GitHub takes a comment on a line of the new
    version of a file only when a hunk of the diff shows that line, and
    refuses the whole review otherwise.
    """
    lines: dict[str, set[int]] = {}
    path: str | None = None
    at = 0
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path = None
        elif line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@"):
            found = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            at = int(found.group(1)) if found else 0
        elif path is not None and at:
            if line.startswith(("+", " ")):
                lines.setdefault(path, set()).add(at)
                at += 1
            elif not line.startswith(("-", "\\")):
                at = 0  # the hunk has ended
    return lines


def place(findings: list[Json], lines: dict[str, set[int]]) -> tuple[list[Json], list[Json]]:
    """FINDINGS as comments on lines of the diff, and the ones that fit no such line."""
    inline, apart = [], []
    for each in findings:
        path = tidy(each["path"])
        body = f"**{each['severity']}**: {each['body']}"[:LONGEST]
        if each["line"] in lines.get(path, ()):
            inline.append({"path": path, "line": each["line"], "side": "RIGHT", "body": body})
        else:
            apart.append({"path": path, "line": each["line"], "body": body})
    return inline, apart


def marker(score: int) -> str:
    return f"<!-- rig_review_score:{score} -->"


def summary(
    result: Json, changed: list[str], apart: list[Json], *, repo: str, head: str, cost: str = ""
) -> str:
    """The summary comment: the score, the reasons, and the commit that was reviewed."""
    score, lowered = gate(result, changed)
    counts = {
        name: sum(1 for f in result["findings"] if f["severity"] == name) for name in SEVERITIES
    }
    found = ", ".join(f"{count} `{name}`" for name, count in counts.items() if count) or "no faults"
    parts = [
        "### Rig review",
        result["summary"].strip()[: LONGEST // 2],
        f"## Confidence score: {score}/5",
        f"The review found {found}." + (f" The score was {lowered}." if lowered else ""),
    ]
    if apart:
        parts.append("These are on lines that the diff does not show:")
        parts.append(
            "\n".join(f"- `{f['path']}:{f['line']}` {f['body']}" for f in apart)[: LONGEST // 3]
        )
    missing = unexamined(result, changed)
    if missing:
        listed = ", ".join(f"`{path}`" for path in missing[:20])
        parts.append(f"These changed files were not examined: {listed}.")
    parts.append(marker(score))
    foot = f"<sub>Last reviewed commit: [{head[:8]}](https://github.com/{repo}/commit/{head})"
    parts.append(foot + (f" · {cost}" if cost else "") + " · `doc/REVIEW.md`</sub>")
    return "\n\n".join(parts)


# -- GitHub ------------------------------------------------------------------------------


def gh(*args: str, send: Json | None = None) -> str:
    data = None if send is None else json.dumps(send)
    more = ["--input", "-"] if send is not None else []
    done = subprocess.run(["gh", *args, *more], input=data, capture_output=True, text=True)
    if done.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])}: {(done.stdout + done.stderr).strip()[:500]}")
    return done.stdout


def post(repo: str, number: int, head: str, inline: list[Json], body: str) -> None:
    """Write the review of HEAD and make BODY the one summary comment."""
    review = {
        "commit_id": head,
        "event": "COMMENT",
        "body": f"Rig review of {head[:8]}: {len(inline)} comments on the diff.",
        "comments": inline,
    }
    gh("api", "-X", "POST", f"repos/{repo}/pulls/{number}/reviews", send=review)
    old = gh(
        "api",
        "--paginate",
        f"repos/{repo}/issues/{number}/comments?per_page=100",
        "--jq",
        f'.[] | select(.user.login == "{BOT}" and (.body | contains("rig_review_score:"))) | .id',
    ).split()
    if old:
        gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{old[-1]}", send={"body": body})
    else:
        gh("api", "-X", "POST", f"repos/{repo}/issues/{number}/comments", send={"body": body})


def listed(path: str) -> list[str]:
    return [line for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=["prompt", "post"])
    parser.add_argument(
        "--changed", required=True, help="a file of the changed paths, one to a line"
    )
    parser.add_argument("--result", help="what `claude -p --output-format json` printed")
    parser.add_argument("--diff", help="the unified diff of the pull request")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    changed = listed(args.changed)

    if args.action == "prompt":
        template = (HERE / "prompt.md").read_text(encoding="utf-8")
        rules = (HERE / "rules.md").read_text(encoding="utf-8")
        sys.stdout.write(prompt(template, rules, event, changed))
        return 0

    if not args.result or not args.diff:
        parser.error("post needs --result and --diff")
    payload = json.loads(Path(args.result).read_text(encoding="utf-8"))
    try:
        result = parse(payload)
    except ValueError as error:
        print(f"no review was written: {error}", file=sys.stderr)
        return 1
    repo = os.environ["GITHUB_REPOSITORY"]
    pr = event["pull_request"]
    head = pr["head"]["sha"]
    inline, apart = place(result["findings"], commentable(Path(args.diff).read_text("utf-8")))
    turns, spent = payload.get("num_turns"), payload.get("total_cost_usd")
    cost = f"{turns} turns" if turns else ""
    if isinstance(spent, (int, float)):
        cost += f", about ${spent:.2f} at API prices"
    body = summary(result, changed, apart, repo=repo, head=head, cost=cost.strip(", "))
    if args.dry_run:
        print(json.dumps(inline, indent=2))
        print(body)
        return 0
    post(repo, pr["number"], head, inline, body)
    print(f"#{pr['number']} reviewed at {head[:8]}: {gate(result, changed)[0]}/5")
    return 0


if __name__ == "__main__":
    sys.exit(main())
