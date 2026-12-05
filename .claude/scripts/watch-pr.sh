#!/bin/sh
# watch-pr.sh PR [MINUTES]: wait until the checks of a pull request have
# finished and its last commit has been reviewed, then print a short account:
# what each reviewer made of the commit, the checks by outcome, the first
# failing lines of each failed job, and the reviewers' comments on the commit.
# Run it in the background, from the main checkout (a worktree may be removed
# while it waits), once for each push.  It prints nothing while it waits, so
# it costs nothing to wait for.
#
# There are two reviewers: the rig review (`doc/REVIEW.md`) and Greptile.
# The variable REVIEW_ENGINE of the repository says whose score merges:
# Greptile's when it is `greptile` or `both`, and the rig review's otherwise.
# Greptile is waited for when its score merges.  The rig review is not waited
# for: someone runs it by hand (`/rig-review`), or it is one of the checks.
# The account has what both wrote.
#
# It exits 0 with an account that is whole, and 1 when GitHub could not be
# asked for part of it: an account with a part missing is said to be one.
set -u
pr="${1:?usage: watch-pr.sh PR [MINUTES]}"
minutes="${2:-40}"
repo=$(gh repo view --json nameWithOwner -q .nameWithOwner) || exit 1
sha=$(gh pr view "$pr" --json headRefOid -q .headRefOid) || exit 1

# A variable that is not set, or that cannot be read, leaves the rig review.
engine=$(gh variable get REVIEW_ENGINE 2>/dev/null | tr '[:upper:]' '[:lower:]') || engine=""
case "$engine" in greptile | both) decides="Greptile" ;; *) decides="the rig review" ;; esac

# Parts of the questions that are put to GitHub (jq): what the two reviewers
# wrote, the name of the one that wrote it, and the score in a summary comment.
# The rig review writes as the bot of GitHub Actions, or as the owner of the
# repository when it is run on the owner's machine.  The owner writes other
# comments too, so a text of the rig review's is known by a mark in it.
owner=${repo%%/*}
greptile='(.user.type=="Bot" and (.user.login|test("^greptile-apps\\[")))'
rig="((.user.login==\"github-actions[bot]\" or .user.login==\"$owner\") and (.body|test(\"<!-- rig_review(_score: *[0-9]+)? -->|^Rig review of \")))"
bots="select($greptile or $rig)"
name="(if $greptile then \"Greptile\" else \"the rig review\" end)"
marker='(?:greptile_confidence_score|rig_review_score): *([0-9]+)'

# What each reviewer has made of the last commit, one fact to a line, such as
# "Greptile scored it 4/5".  A reviewer has reviewed the commit when it wrote
# a review of it, or when its summary comment names it as the last commit
# reviewed: the rig review writes no review when it has no comment on a line.
# Every page is read: a pull request with many reviews has more than one.
# Fails if GitHub does.
reviews() {
  made=$(gh api --paginate "repos/$repo/pulls/$pr/reviews" \
    --jq ".[] | $bots | select(.commit_id==\"$sha\") | $name + \" reviewed it\"") || return 1
  scored=$(gh api --paginate "repos/$repo/issues/$pr/comments" \
    --jq ".[] | $bots | select(.body|test(\"$marker\")) | select(.body|contains(\"/commit/$sha\"))
      | $name + \" scored it \" + ([.body|scan(\"$marker\")]|last|.[0]) + \"/5\"") || return 1
  # (`grep` exits with 1 when it finds no line, which is an answer here.)
  printf '%s\n%s\n' "$scored" "$made" | grep . | sort -u || true
}

# The checks, one to a line.  `gh pr checks` exits with 1 when a check has
# failed and 8 when one is pending, and those are answers; anything else, or
# nothing printed, is a failure to ask.
checks() {
  listed=$(gh pr checks "$pr" 2>/dev/null)
  code=$?
  case "$code" in 0 | 1 | 8) ;; *) return 1 ;; esac
  [ -n "$listed" ] || return 1
  printf '%s\n' "$listed"
}

sleep 90
tries=$((minutes * 2))
i=0
while [ "$i" -lt "$tries" ]; do
  i=$((i + 1))
  # A request that fails is asked again at the next turn, and never taken for "nothing pending".
  if listed=$(checks) && found=$(reviews); then
    pending=$(printf '%s\n' "$listed" | awk -F'\t' '$2=="pending"' | grep -c . || true)
    if [ "$pending" = "0" ]; then
      # The rig review is run by hand or is one of the checks, so there is nothing more to wait for.
      [ "$decides" = Greptile ] || break
      # Greptile does not review every push: after a third of the wait, the checks alone are enough.
      if printf '%s\n' "$found" | grep -q '^Greptile' || [ "$i" -gt $((tries / 3)) ]; then break; fi
    fi
  fi
  sleep 30
done

status=0
echo "commit $(printf %.8s "$sha"), and the score that merges is the one of $decides:"
if found=$(reviews); then
  printf '%s\n' "${found:-no reviewer has reviewed it}" | sed 's/^/  /'
else
  echo "THE REVIEWS COULD NOT BE READ: this account is not whole"
  status=1
fi
if listed=$(checks); then
  printf '%s\n' "$listed" | awk -F'\t' '{print $1 ": " $2}' | sort | uniq -c
  printf '%s\n' "$listed" | awk -F'\t' '$2=="fail" {print $1 "\t" $4}' | while IFS="$(printf '\t')" read -r name url; do
    job=$(printf %s "$url" | grep -o 'job/[0-9]*' | cut -d/ -f2)
    [ -n "$job" ] || continue
    echo "FAILED JOB $name:"
    gh run view --job "$job" --log-failed 2>/dev/null | cut -f3- \
      | grep -E "FAILED|p99 over|SMOKE-RESULT \{\"ok\"|^.{29}E  |error:" | cut -c30-260 | head -5
  done
else
  echo "THE CHECKS COULD NOT BE READ: this account is not whole"
  status=1
fi
echo "REVIEW COMMENTS ON THIS COMMIT:"
if comments=$(gh api --paginate "repos/$repo/pulls/$pr/comments" \
  --jq ".[] | $bots | select(.original_commit_id==\"$sha\") | \"#\(.id) [\" + $name + \"] \(.path):\(.line) \(.body)\""); then
  printf '%s\n' "$comments" | cut -c1-2000
else
  echo "THE COMMENTS COULD NOT BE READ: this account is not whole"
  status=1
fi
# The rig review puts a finding in its summary when the diff does not show the line.
# Only its own authors are asked for: Greptile quotes what it reviews, so a comment of
# Greptile's can hold the marker.
if summary=$(gh api --paginate "repos/$repo/issues/$pr/comments" \
  --jq ".[] | select($rig)
    | select(.body|contains(\"rig_review_score:\")) | select(.body|contains(\"/commit/$sha\"))
    | .body | split(\"## Confidence score: \")[-1] | split(\"<!-- rig_review_score\")[0]"); then
  if [ -n "$summary" ]; then
    echo "THE RIG REVIEW'S SUMMARY OF THIS COMMIT:"
    printf '%s\n' "$summary" | grep . | cut -c1-2000 | head -40
  fi
else
  echo "THE RIG REVIEW'S SUMMARY COULD NOT BE READ: this account is not whole"
  status=1
fi
[ "$i" -lt "$tries" ] || echo "THE WAIT RAN OUT after $minutes minutes: checks may still be pending"
exit $status
