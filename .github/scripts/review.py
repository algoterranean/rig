#!/usr/bin/env python3
"""The parts of the rig review that are not the model's: its prompt, its limits and its comments.

`.github/workflows/review.yml` runs this, and `doc/REVIEW.md` says why the
review is built this way.

    review.py prompt --changed FILE              print the prompt for the model
    review.py guard                              allow or refuse one tool call of the model's
    review.py post --result FILE --changed FILE --diff FILE   write the review

The model reads the code and returns a result (`.github/review/schema.json`).
It is given no token for GitHub.  `guard` is the hook that Claude Code runs
before each tool call (`.github/review/settings.json`): it refuses every call
that is not a read under `pr/` or `trusted/`, or one of four git commands.
`post` checks the result, lowers a score that the result does not support, and
writes two things on the pull request: a review with a comment at each fault,
and one summary comment that it rewrites at each review.  The summary names
the score and the commit in the form that `automerge.py` looks for.

`post` needs the `gh` command and a token in `GH_TOKEN`.  With `--dry-run` it
prints what it would write.  `.claude/scripts/rig-review.sh` runs the same
three steps on the owner's machine, and gives `post` the owner's login as
`--author`, because the review is then written with the owner's own token.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent.parent / "review"
# The directory that holds `pr/` and `trusted/`: this file is `trusted/.github/scripts/review.py`.
ROOT = Path(__file__).resolve().parents[3]
BOT = "github-actions[bot]"
# The end of each comment on a line.  The owner writes other comments under the same name
# as a review that is run on the owner's machine, and this tells the review's apart.
MARK = "<!-- rig_review -->"
# How the summary comment starts.  `automerge.py` knows this too (`HEADING`).
HEADING = "### Rig review"
SEVERITIES = ("bug", "risk", "nit")
# GitHub refuses a comment body longer than 65536 characters.
LONGEST = 60000
# How a token of `claude setup-token` starts.  A text that holds this is never written.
TOKEN = "sk-ant-" + "oat"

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


# -- What the model may do ---------------------------------------------------------------

# The model's tools that take a path, and the name of the path in each one's input.
READS = {"Read": "file_path", "Grep": "path", "Glob": "path"}
# Tools that touch nothing: the result itself, and the model's own list of what is left to do.
HARMLESS = ("StructuredOutput", "TodoWrite")
GIT = ("log", "diff", "show", "blame")
# The options of git that the model may use.  An option that is not here is refused, so that
# the ones that read or write a file of the runner's (`--output`, `--contents`, `--no-index`,
# `--ignore-revs-file`) stay out, with their abbreviations and whatever git adds later.
FLAGS = frozenset(
    """
    --abbrev-commit --all --all-match --cached --cc --check --color-words --date-order
    --extended-regexp --first-parent --fixed-strings --follow --full-history
    --function-context --graph --histogram --ignore-all-space --ignore-blank-lines
    --ignore-space-change --invert-grep --line-porcelain --merge-base --merges --minimal
    --name-only --name-status --no-color --no-ext-diff --no-merges --no-patch --no-renames
    --no-textconv --numstat --oneline --patch --patience --perl-regexp --pickaxe-all
    --pickaxe-regex --porcelain --raw --regexp-ignore-case --reverse --root --shortstat
    --show-email --show-name --show-number --staged --summary --topo-order
    """.split()
)
# Options that may be followed by `=` and a value.  None of the values is a file's path.
VALUED = frozenset(
    """
    --abbrev --after --author --before --color --committer --date --decorate
    --diff-algorithm --diff-filter --find-copies --find-renames --format --grep
    --inter-hunk-context --max-count --pretty --since --skip --stat --unified --until
    --word-diff
    """.split()
)
SHORT = re.compile(r"-(\d+|[mnpsqwbWMCRiletcfz]+|[UnMC]\S+)")
# A command whose words the shell leaves as they are written: plain characters, text in
# single quotes, and text in double quotes that holds no `$`, `` ` `` or `\\`.  Any other
# command is refused whole, because the shell would act on it before git is run: a second
# command after `;`, a redirection, `$VAR`, or `{--output=x,--oneline}`, which is one word
# here and two options once the shell has expanded it.
PLAIN = re.compile(r"""(?:[ \t]+|[A-Za-z0-9_@%+=:,./^~-]+|'[^'\n\r]*'|"[^"\\$`\n\r]*")*""")


def outside(word: str) -> bool:
    """Whether WORD, as a path that git is given, could name a file outside the checkout."""
    return bool(re.search(r"(^|[:=])[/~]", word)) or ".." in re.split(r"[/:]", word)


def git_refusal(command: str) -> str:
    """Why COMMAND is not a git command that the model may run, or ""."""
    if not PLAIN.fullmatch(command):
        return (
            "a command is one git command of plain words: put single quotes around a word"
            " that holds anything but letters, digits and _@%+=:,./^~-"
        )
    words = shlex.split(command)
    if len(words) < 4 or words[:3] != ["git", "-C", "pr"] or words[3] not in GIT:
        return "the only commands are `git -C pr log`, `diff`, `show` and `blame`"
    for word in words[4:]:
        if not word.startswith("-") or word == "--":
            if outside(word):
                return f"`{word}` is not a path inside the checkout"
            continue
        name, _, value = word.partition("=")
        if (name in FLAGS and not value) or name in VALUED or SHORT.fullmatch(word):
            continue
        # `-S`, `-G` and `-L` with what they look for.  `git blame -S` names a file to read.
        if word[:2] in ("-G", "-L") or (word[:2] == "-S" and words[3] != "blame"):
            if word[:2] == "-L" and outside(word[2:].rpartition(":")[2]):
                return f"`{word}` is not a range inside the checkout"
            continue
        return f"the option `{word}` is not one that the reviewer may use"
    return ""


def refusal(tool: str, given: Json, root: Path) -> str:
    """Why the model may not make this call of TOOL with the input GIVEN, or "".

    ROOT is the directory that holds `pr/` and `trusted/`.  Nothing outside
    those two is read, whatever a link in the pull request points to.
    """
    if tool in HARMLESS:
        return ""
    if tool == "Bash":
        return git_refusal(str(given.get("command", "")))
    if tool not in READS:
        return f"the reviewer has no tool `{tool}`: it has Read, Grep, Glob and four git commands"
    path = given.get(READS[tool])
    if not isinstance(path, str) or not path:
        return f"give {tool} a path under `pr/`"
    real = Path(os.path.realpath(root / path))
    if not any(real.is_relative_to(os.path.realpath(root / top)) for top in ("pr", "trusted")):
        return f"`{path}` is outside `pr/` and `trusted/`"
    pattern = str(given.get("pattern", ""))
    if tool == "Glob" and (pattern.startswith(("/", "~")) or ".." in pattern.split("/")):
        return f"the pattern `{pattern}` leaves the directory that it is given"
    return ""


def guard(call: Json, root: Path) -> str:
    """What the hook answers for CALL, the JSON that Claude Code gives a `PreToolUse` hook."""
    given = call.get("tool_input")
    return refusal(str(call.get("tool_name")), given if isinstance(given, dict) else {}, root)


# -- What the model did ------------------------------------------------------------------


def events(text: str) -> list[Json]:
    """The messages of a run, from what `claude -p` printed.

    `--output-format stream-json` prints one JSON object to a line, and
    `--output-format json` prints the last of them alone.
    """
    try:
        found = [json.loads(text)]
    except ValueError:
        found = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [each for each in found if isinstance(each, dict)]


def calls(run: list[Json]) -> list[tuple[str, Json]]:
    """The tool calls of RUN that were carried out, as the name and the input of each."""

    def blocks(kind: str, by: str) -> list[Json]:
        return [
            block
            for each in run
            if each.get("type") == by and isinstance(each.get("message"), dict)
            for block in each["message"].get("content") or []
            if isinstance(block, dict) and block.get("type") == kind
        ]

    done = {b.get("tool_use_id") for b in blocks("tool_result", "user") if not b.get("is_error")}
    return [
        (str(b.get("name")), b["input"] if isinstance(b.get("input"), dict) else {})
        for b in blocks("tool_use", "assistant")
        if b.get("id") in done
    ]


def breaches(run: list[Json], root: Path) -> list[str]:
    """The calls that were carried out although `refusal` refuses them.

    There are none while the hook is in place.  A run that has one was not
    held to its limits, so nothing of its result is written.
    """
    return [f"{tool}: {why}" for tool, given in calls(run) if (why := refusal(tool, given, root))]


def seen(run: list[Json], changed: list[str], root: Path) -> list[str] | None:
    """The changed files that the model looked at, from its own calls.

    A file counts when a Read named it, or a git command named its path.
    None when RUN is the last message alone, which does not hold the calls.
    """
    if len(run) < 2:
        return None
    named: set[str] = set()
    checkout = os.path.realpath(root / "pr")
    for tool, given in calls(run):
        if tool == "Read" and isinstance(given.get("file_path"), str):
            named.add(os.path.relpath(os.path.realpath(root / given["file_path"]), checkout))
        elif tool == "Bash":
            for word in shlex.split(str(given.get("command", "")))[4:]:
                named.update((word, word.rpartition(":")[2]))
    return [path for path in changed if path in named]


def parse(payload: Json) -> Json:
    """The model's result from the last message that `claude -p` printed.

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


ESCAPES = {
    b"a": b"\a",
    b"b": b"\b",
    b"f": b"\f",
    b"n": b"\n",
    b"r": b"\r",
    b"t": b"\t",
    b"v": b"\v",
}


def unquoted(path: str) -> str:
    """PATH as it is, when git wrote it in quotes with escapes.

    Git does that for a name with a character outside ASCII, a quote, a
    backslash or a control character: `"caf\\303\\251.py"` is `café.py`.
    """
    if len(path) < 2 or not path[0] == path[-1] == '"':
        return path

    def one(found: re.Match[bytes]) -> bytes:
        code = found.group(1)
        return bytes([int(code, 8)]) if len(code) == 3 else ESCAPES.get(code, code)

    raw = re.sub(rb"\\([0-7]{3}|.)", one, path[1:-1].encode("utf-8"))
    return raw.decode("utf-8", "replace")


def tidy(path: str) -> str:
    """PATH from the root of the repository, however the model wrote it."""
    path = path.strip().removeprefix("./")
    return path.removeprefix("pr/")


def unexamined(result: Json, changed: list[str]) -> list[str]:
    """The changed files that are not among the examined ones of RESULT."""
    examined = {tidy(path) for path in result["examined"]}
    return [path for path in changed if path not in examined]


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
    # The next line of the new file, and how many lines of each side the hunk still has.
    # The counts say where a hunk ends, so that an added line `++ x` is not taken for `+++ x`.
    at = old = new = 0
    for line in diff.splitlines():
        if old > 0 or new > 0:
            if line.startswith("-"):
                old -= 1
            elif not line.startswith("\\"):
                old -= not line.startswith("+")
                new -= 1
                if path is not None:
                    lines.setdefault(path, set()).add(at)
                at += 1
        elif line.startswith("+++ "):
            # A name with a space in it is followed by a tab.
            name = unquoted(line[4:].rstrip("\t"))
            path = name[2:] if name.startswith("b/") else None
        elif found := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line):
            old, at, new = (1 if n is None else int(n) for n in found.groups())
        elif line.startswith("diff --git "):
            path = None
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
        HEADING,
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


def post(
    repo: str, number: int, head: str, inline: list[Json], body: str, author: str = BOT
) -> None:
    """Write the review of HEAD, if it has comments, and make BODY the one summary comment.

    AUTHOR is the login that the token writes as.  The summary of an earlier
    review is looked for among that author's comments.  It is one that starts
    as `summary` starts and holds a whole marker: the owner, who is the author
    on the owner's machine, writes other comments, and one of them may quote
    the marker.

    Raises ValueError, and writes nothing, when a text to be written holds
    the start of a token: anyone can read the pull request.
    """
    if TOKEN in body or TOKEN in json.dumps(inline):
        raise ValueError("the review holds the start of a token: revoke the token")
    if not re.fullmatch(r"[A-Za-z0-9-]+(\[bot\])?", author):
        raise ValueError(f"`{author}` is not a login")
    if inline:
        review = {
            "commit_id": head,
            "event": "COMMENT",
            "body": f"Rig review of {head[:8]}: {len(inline)} comments on the diff.",
            "comments": [each | {"body": f"{each['body']}\n\n{MARK}"} for each in inline],
        }
        gh("api", "-X", "POST", f"repos/{repo}/pulls/{number}/reviews", send=review)
    old = gh(
        "api",
        "--paginate",
        f"repos/{repo}/issues/{number}/comments?per_page=100",
        "--jq",
        f'.[] | select(.user.login == "{author}" and (.body | startswith("{HEADING}"))'
        ' and (.body | test("<!-- rig_review_score:[0-9]+ -->"))) | .id',
    ).split()
    if old:
        gh("api", "-X", "PATCH", f"repos/{repo}/issues/comments/{old[-1]}", send={"body": body})
    else:
        gh("api", "-X", "POST", f"repos/{repo}/issues/{number}/comments", send={"body": body})


def listed(path: str) -> list[str]:
    """The paths in the file PATH, which is what `git diff --name-only` printed."""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    return [unquoted(line) for line in lines if line.strip()]


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("action", choices=["prompt", "guard", "post"])
    parser.add_argument("--changed", help="a file of the changed paths, one to a line")
    parser.add_argument("--result", help="what `claude -p --output-format stream-json` printed")
    parser.add_argument("--diff", help="the unified diff of the pull request")
    parser.add_argument("--author", default=BOT, help="the login that the token writes as")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.action == "guard":
        # Claude Code takes the status 2 as a refusal and gives the model what was printed.
        # Any other failure would let the call through, so every failure is made a refusal.
        try:
            why = guard(json.load(sys.stdin), ROOT)
        except Exception as error:
            why = f"the guard failed: {error!r}"
        if why:
            print(f"Refused: {why}.", file=sys.stderr)
        return 2 if why else 0

    if not args.changed:
        parser.error(f"{args.action} needs --changed")
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    changed = listed(args.changed)

    if args.action == "prompt":
        template = (HERE / "prompt.md").read_text(encoding="utf-8")
        rules = (HERE / "rules.md").read_text(encoding="utf-8")
        sys.stdout.write(prompt(template, rules, event, changed))
        return 0

    if not args.result or not args.diff:
        parser.error("post needs --result and --diff")
    try:
        run = events(Path(args.result).read_text(encoding="utf-8"))
        payload = next((each for each in reversed(run) if each.get("type") == "result"), {})
        result = parse(payload)
        if broken := breaches(run, ROOT):
            raise ValueError("the model was not held to its limits: " + "; ".join(broken)[:500])
    except ValueError as error:
        print(f"no review was written: {error}", file=sys.stderr)
        return 1
    # What the model did counts, and not what it says that it did.
    looked = seen(run, changed, ROOT)
    if looked is not None:
        result = {**result, "examined": looked}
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
    try:
        post(repo, pr["number"], head, inline, body, args.author)
    except ValueError as error:
        print(f"no review was written: {error}", file=sys.stderr)
        return 1
    print(f"#{pr['number']} reviewed at {head[:8]}: {gate(result, changed)[0]}/5")
    return 0


if __name__ == "__main__":
    sys.exit(main())
