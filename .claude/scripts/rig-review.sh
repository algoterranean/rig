#!/bin/sh
# rig-review.sh [--dry-run] [PR]: review a pull request with the rig review on
# this machine, and write the review on the pull request: a comment at each
# fault, and one summary comment with a score from 1 to 5.  Without PR it
# reviews the pull request of the current branch.  With --dry-run it prints
# what it would write, and writes nothing.
#
# This is the review of `.github/workflows/review.yml`, run here because
# GitHub does not start that workflow (`doc/REVIEW.md`, sections 9 and 12).
# The steps are the same, and so are the flags of `claude -p`: a test keeps
# the two alike.  The differences are these:
#
# - Claude Code uses the login of this machine, so no token is needed.
# - The review is written with the `gh` login of this machine, so its author
#   is the owner and not a bot.  `automerge.py` counts the owner's summary.
# - `trusted/` is `.github` of the default branch as `git fetch` brings it,
#   and `pr/` is a clone of this repository at the head of the pull request.
#
# The model reads `pr/` and `trusted/` and nothing else on this machine:
# `review.py guard` refuses every other call (`doc/REVIEW.md`, section 5).
#
# RIG_REVIEW_TRUSTED names another commit to take `.github` from.  It is for
# trying a change to the reviewer itself before that change is merged, so the
# run is then a dry run: a score that counts for a merge comes only from the
# reviewer of the default branch.
# REVIEW_MODEL names the model.  Without it the variable REVIEW_MODEL of the
# repository does, and without that the default of the login.
#
# It prints the score, the findings and the address of the pull request.  It
# exits with 0 when the review was written, or printed with --dry-run.
set -eu
dry=""
if [ "${1:-}" = "--dry-run" ]; then
  dry="--dry-run"
  shift
fi
pr="${1:-}"
[ -n "$pr" ] || pr=$(gh pr view --json number -q .number 2>/dev/null) || pr=""
case "$pr" in
  "" | *[!0-9]*)
    echo "usage: rig-review.sh [--dry-run] [PR]   (no pull request was named, and the current branch has none)" >&2
    exit 2
    ;;
esac

root=$(git rev-parse --show-toplevel)
about=$(gh repo view --json nameWithOwner,defaultBranchRef -q '.nameWithOwner + " " + .defaultBranchRef.name')
repo=${about% *}
branch=${about#* }
url=$(git -C "$root" remote get-url origin)
git -C "$root" fetch -q origin "$branch"
trusted="origin/$branch"
if [ -n "${RIG_REVIEW_TRUSTED:-}" ]; then
  trusted="$RIG_REVIEW_TRUSTED"
  [ -n "$dry" ] || echo "RIG_REVIEW_TRUSTED is set, so this is a dry run: nothing will be written" >&2
  dry="--dry-run"
fi

work=$(mktemp -d "${TMPDIR:-/tmp}/rig-review.XXXXXX")
work=$(cd "$work" && pwd -P)
# What a review left is kept when a step after its start fails, to be looked at.
reviewed=""
trap 'code=$?; if [ "$code" = 0 ] || [ -z "$reviewed" ]; then rm -rf "$work"; else echo "the review failed: its files are in $work" >&2; fi' EXIT
cd "$work"

gh api "repos/$repo/pulls/$pr" \
  --jq '{state, pull_request: {number, title, body, base: {sha: .base.sha, ref: .base.ref}, head: {sha: .head.sha}}}' > event.json
# shellcheck disable=SC2046
set -- $(python3 -c 'import json, sys
event = json.load(open(sys.argv[1]))
pull = event["pull_request"]
print(event["state"], pull["base"]["sha"], pull["base"]["ref"], pull["head"]["sha"])' event.json)
state=$1 base=$2 ref=$3 head=$4
if [ "$state" != open ] && [ -z "$dry" ]; then
  echo "#$pr is $state: a review is written only on an open pull request (--dry-run prints one)" >&2
  exit 2
fi

# The default branch's prompt, rules, settings and script.
mkdir trusted
git -C "$root" archive "$trusted" .github | tar -x -C trusted
# The pull request, to be read and never run.
git clone -q --no-hardlinks "$root" pr
git -C pr fetch -q "$url" "$ref" "pull/$pr/head"
git -C pr checkout -q --detach "$head"

git -C pr diff --name-only "$base...$head" > changed.txt
git -C pr diff "$base...$head" > pr.diff
export GITHUB_EVENT_PATH="$work/event.json" GITHUB_REPOSITORY="$repo"
python3 trusted/.github/scripts/review.py prompt --changed changed.txt > prompt.md

# The working directory is no longer the checkout, so `gh` is told the repository.
REVIEW_MODEL="${REVIEW_MODEL-$(gh variable get REVIEW_MODEL --repo "$repo" 2>/dev/null || true)}"
status=0
reviewed=yes
# A session of Claude Code that runs this script must not pass its own state to the reviewer.
env -u CLAUDECODE -u CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1 \
  claude -p --output-format stream-json --verbose \
    --json-schema "$(cat trusted/.github/review/schema.json)" \
    --settings trusted/.github/review/settings.json --setting-sources user \
    --tools "Read,Grep,Glob,Bash" --strict-mcp-config --disable-slash-commands \
    --allowedTools "Read(./pr/**),Read(./trusted/**),Grep,Glob,Bash(git -C pr log *),Bash(git -C pr diff *),Bash(git -C pr show *),Bash(git -C pr blame *)" \
    --disallowedTools "mcp__*" \
    ${REVIEW_MODEL:+--model "$REVIEW_MODEL"} \
    < prompt.md > result.jsonl 2> claude.err || status=$?
if [ "$status" != 0 ]; then
  tail -n 1 result.jsonl | head -c 2000 >&2
  head -c 1000 claude.err >&2
  exit "$status"
fi

# The login that `gh` writes as.  The summary of an earlier review is that author's.
login=$(gh api user -q .login)
post() {
  python3 trusted/.github/scripts/review.py post "$@" --changed changed.txt \
    --result result.jsonl --diff pr.diff --author "$login"
}
# Every check of the result is made before anything is written.
post --dry-run > review.txt
[ -n "$dry" ] || post

python3 - result.jsonl review.txt <<'EOF'
import json
import sys

lines = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
result = next(each for each in reversed(lines) if each.get("type") == "result")
text = open(sys.argv[2], encoding="utf-8").read()
score = text.split("## Confidence score: ")[-1].split("<!-- rig_review_score")[0].strip()
print("Confidence score: " + score.split("These are on lines")[0].strip().replace("\n\n", "\n"))
for each in result["structured_output"]["findings"]:
    body = " ".join(each["body"].split())
    print(f"- {each['path']}:{each['line']} {each['severity']}: {body[:300]}")
EOF
if [ -n "$dry" ]; then
  echo "Nothing was written: this was a dry run of #$pr at $(printf %.8s "$head")."
else
  echo "The review of $(printf %.8s "$head") is on https://github.com/$repo/pull/$pr"
fi
