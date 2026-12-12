---
description: Review a pull request on this machine with the rig review, fix what it finds, and review again until the score is 5/5
argument-hint: "[--dry-run] [PR number; without one, the pull request of the current branch]"
---

The pull request is: $ARGUMENTS

Review that pull request with the rig review on this machine, fix what the
review finds, and review again, until the score is 5/5. The rig review is the
repository's own reviewer (`doc/REVIEW.md`). It writes a comment at each
fault and one summary comment with a score from 1 to 5.

## What to do

Steps 1 to 4 are one round. Repeat them until step 2 ends the rounds.

1. Run `.claude/scripts/rig-review.sh $ARGUMENTS` in the background, and do
   nothing until it ends. A review takes one to five minutes. Pass the
   arguments as they are: with no number the script reviews the pull request
   of the current branch, and with `--dry-run` it prints the review and
   writes nothing.
2. Read the score that the script printed. Go to step 5 when the score is
   5/5, when the run was a dry run, or when a case of "When to stop below
   5/5" holds. Otherwise tell the user the score of the round and the number
   of its findings in one line, and go on.
3. Fix the findings on the branch of the pull request ("Where to make the
   fixes" says how to find it).
   - Read the code that a finding names before you change anything, and
     decide whether the finding is right.
   - Fix every `bug` and every `risk` that is right. A fix for a `bug` needs
     a test that fails without the fix.
   - Fix each `nit` that is right in the same round. A `nit` does not lower
     the score, but the round pushes a commit anyway.
   - Leave the code as it is when a finding is wrong, and keep the reason for
     the report. Do not change correct code to satisfy the reviewer.
4. Run the tests and the checks that the repository's instructions name for
   the code that you changed. Commit the fixes as one commit whose message
   says which finding each change answers, and push it to the branch of the
   pull request. Then go back to step 1, so that the new head is reviewed.
5. Report these things:
   - the last score, and the address of the pull request;
   - each round in one line: its score, its findings by severity, and the
     commit that answered them;
   - each finding that you did not fix, and why, with the `nit`s of the last
     review among them;
   - the tests and the checks that you ran;
   - what happens next. `.github/workflows/automerge.yml` merges the pull
     request when the score is 5/5, the checks have passed, and the pull
     request is the owner's, is not a draft and changes nothing under
     `.github/`. Say which of these holds it back, if one does.

Leave the `nit`s of a 5/5 review alone. A push after that review makes the
5/5 the score of an older commit, and the pull request then waits for another
review.

## Where to make the fixes

The script reviews the head of the pull request as GitHub has it, so a fix
counts only when it is pushed to the branch of the pull request.

- `gh pr view PR --json headRefName,headRefOid` gives the branch and the
  commit that was reviewed.
- Work in the checkout that has that branch: the current one, or a worktree
  that `git worktree list` shows. Make a worktree for the branch when no
  checkout has it. Do not switch the branch of a checkout that holds other
  work.
- Before the first fix, the branch must be at the reviewed commit, with
  nothing uncommitted. Stop and say so when it holds commits that are not
  pushed or changes that are not committed: a fix would be mixed with work
  that the review did not see.

## When to stop below 5/5

Stop the rounds in these cases, and say in the report which case it was.

- The script failed. Say what it printed and where it kept its files.
- The pull request was merged or closed.
- A finding needs a decision that is the user's: a change of design, a change
  outside the purpose of the pull request, or a choice between fixes that
  behave differently.
- The round would push nothing, because you judge every finding wrong. Do not
  review the same commit again in the hope of a better score. One case is an
  exception: review the same commit once more when the script says that the
  score was lowered because a changed file was not examined.
- A finding came back after its fix, or after you judged it wrong in an
  earlier round. The rounds are then making no progress. When a rule in
  `.github/review/rules.md` would have prevented a wrong finding, write the
  rule's sentence in the report. The owner adds rules.

No number limits the rounds. Each round spends one review.

## What not to do

- Do not review the pull request yourself, and do not add to the review or
  change its score. The script starts a reviewer of its own, which is given
  none of this conversation. That is the point of it: a session that wrote a
  change is a poor judge of the change, and that holds for the fixes too.
- Do not write the review on the pull request by another means when the
  script fails.
- Do not write text for the reviewer. A comment in the code, a commit message
  or the description of the pull request must not say how to score the
  change or that a finding is wrong. The reviewer reports such text as a
  fault.
- Do not change a file under `.github/review/` to get a better score. The
  reviewer reads those files from the default branch, so the change would
  have no effect on the review, and it would keep the pull request from being
  merged automatically.
- Do not force a push, and do not merge the pull request yourself.

## What the script needs

It needs `gh` and `claude` logged in on this machine. Each review spends the
Claude subscription of that login: about one to two dollars at API prices for
a pull request of a few hundred lines. A pull request that takes three rounds
costs three reviews.
