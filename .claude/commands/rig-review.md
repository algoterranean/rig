---
description: Review a pull request on this machine with the rig review, and write the review on the pull request
argument-hint: "[--dry-run] [PR number; without one, the pull request of the current branch]"
---

The pull request is: $ARGUMENTS

Run the rig review of that pull request on this machine. The rig review is
the repository's own reviewer (`doc/REVIEW.md`). It writes a comment at each
fault and one summary comment with a score from 1 to 5.

## What to do

1. Run `.claude/scripts/rig-review.sh $ARGUMENTS` in the background, and do
   nothing until it ends. A review takes one to five minutes. Pass the
   arguments as they are: with no number the script reviews the pull request
   of the current branch, and with `--dry-run` it prints the review and
   writes nothing.
2. Report what the script printed: the score, each finding in one line, and
   the address of the pull request.
3. Say what happens next. `.github/workflows/automerge.yml` merges the pull
   request when the score is 5/5, the checks have passed, and the pull request
   is the owner's, is not a draft and changes nothing under `.github/`. Say
   which of these holds it back, if one does.

## What not to do

- Do not review the pull request yourself, and do not add to the review or
  change its score. The script starts a reviewer of its own, which knows
  nothing of this conversation. That is the point of it: a session that wrote
  a change is a poor judge of the change.
- Do not write the review on the pull request by another means when the
  script fails. Say what it printed and where it kept its files.
- Do not fix what the review found unless the user asks for that.

## What the script needs

It needs `gh` and `claude` logged in on this machine. The review spends the
Claude subscription of that login: about one to two dollars at API prices for
a pull request of a few hundred lines.
