---
description: Look up a Linear ticket and implement it in a new worktree, through to a reviewed PR
argument-hint: <ticket, e.g. ALG-123>
---

The ticket is: $ARGUMENTS

## One ticket to a session

Before anything else, look at this conversation. If it already holds work on
another task (an earlier ticket, a long discussion, a summary of earlier
work), stop. Tell the user in one or two sentences that a ticket costs far
less in a fresh session, and ask them to run `/clear` and then this command
again. Go on in this session only if they say to.

The reason is cost. Every turn of a session reads the whole conversation
again, so the tenth ticket of a session pays for the nine before it at each
step. Nothing from an earlier ticket is needed for the next one: the ticket,
the repository and `CLAUDE.md` hold what the work needs.

When a ticket's pull request has been merged, end the report by saying that
the next task should start with `/clear`.

## The work

Access Linear and look up the given ticket. Then, in a new worktree made from
main (of this repo), implement the ticket. If it requires multiple stages,
break it into stages and commit after each one. Otherwise, when you're
finished and the tests pass, push the branch and cut a PR. Then wait for the
checks, and report.

No review starts by itself. The reviewer is the rig review, unless the
repository variable `REVIEW_ENGINE` is `greptile` or `both` (`doc/REVIEW.md`,
section 10). The owner starts the rig review with `/rig-review PR`, which also
fixes what the review finds and reviews again until the score is 5/5. Say in
the report that the pull request waits for that. Do not start the review
yourself unless the owner asks, and never write a score yourself. When the
owner asks for the review's comments to be addressed,
`.claude/scripts/watch-pr.sh PR` prints them. When Greptile is the reviewer,
ask it for a review with a comment that mentions `@greptileai`, wait for the
review and address its comments.

A pull request can merge without anyone merging it. `.github/workflows/automerge.yml`
merges one that the owner of the repository opened once that reviewer gives its
head commit 5/5 and the checks pass, even if that review left comments. Make
the pull request a draft to keep it from being merged while work goes on. If
it was merged with comments not yet addressed, say so in the report: the
fixes need a pull request of their own.

A pull request that changes a file under `.github/` is never merged that way,
whatever its score: the owner merges it by hand. Say in the report that it
waits for the owner, and do not merge it yourself.

## Reaching Linear

`.claude/scripts/linear_ticket.py` does this: it prints a ticket, and with
`--file` saves an image attached to one. Use it, and do not write another.

Use Linear's tools if this session has them. Otherwise use its GraphQL API
(`https://api.linear.app/graphql`) with the key in `LINEAR_API_KEY`, which is
in the `.env` file of the main checkout (it is not in a worktree: the file is
not tracked). The key belongs to one workspace, which is the one the ticket
is looked up in: no workspace is named here. Load it into the environment of
the one command that needs it (`set -a; . /path/to/main/checkout/.env; set +a`);
never print it, never write it anywhere else, and never commit `.env`.

If no ticket was given, or the ticket cannot be found, say so and stop.

## The worktree

Do the work in a worktree of its own, not in the main checkout, which is left
on whatever branch it is on with whatever is in it.

- Fetch first, and make the worktree from `origin/main` with a new branch
  named for the ticket, in `.rig/worktrees` of the main checkout, where
  every worktree of the project goes (doc/ACP.md 29.2, W1). From the main
  checkout: `git fetch origin`, then
  `git worktree add .rig/worktrees/<ticket> -b <ticket>-<a-few-words> origin/main`
  (lower case, for example `.rig/worktrees/alg-123` and
  `alg-123-fix-tab-order`). If `.rig/worktrees/.gitignore` is not there,
  write it first with the one line `*`, as Rig does, so that git ignores
  the worktrees in the main checkout. If that directory or branch is there
  already, the ticket was started before: go on in it, and do not make
  another.
- Every command, edit, commit and push for the ticket is run in the worktree.
- A new worktree has only what is tracked. It has no `.venv` and no
  `frontend/node_modules`:
  - Python: use the main checkout's interpreter on the worktree's code, with
    `PYTHONPATH` set to the worktree, for example
    `PYTHONPATH="$PWD" /path/to/main/checkout/.venv/bin/python -m pytest -q`.
    The same goes for ruff and the `rig.tools` checks.
  - Frontend: run `npm ci` in the worktree's `frontend/` before `npm run
    typecheck`, `npm test` or `npm run smoke`.
- Leave the worktree in place when the PR is open: review comments are
  addressed in it. Say where it is in the final report. It is removed
  (`git worktree remove`) only once the PR has been merged, or when asked.

## Keeping the session small

What is printed into the conversation is read again at every later turn, so
print what is needed and no more. None of this is a reason to check less:
the checks are the same, and only what they print is shorter.

- **Use the scripts that are here** for the steps that every ticket has, and
  do not write them out again each time:
  - `.claude/scripts/linear_ticket.py TICKET` looks the ticket up.
  - `.claude/scripts/watch-pr.sh PR` waits for the checks, and for Greptile
    when Greptile's score merges. It prints a short account of what the rig
    review and Greptile wrote. Run it in the
    background from the main checkout, once after each push, and do nothing
    until it reports.
  - `.claude/scripts/smoke.sh` runs the smoke test and prints the result and
    the failed checks only.
- **Bound what a command prints.** Send a long log to a file in the
  scratchpad and print the lines that matter (`grep`, `tail`, `cut -c1-200`).
  A passing test run needs its last line, not its dots.
- **Read the part of a file that is needed**, by line range or by search,
  and not the whole of a long file to find one function.
- **Run the tests that the change touches**, as `CLAUDE.md` says, and the
  smoke test once at the end, when the change reaches the frontend.
- **Wait in the background.** One background command that ends when there is
  something to read costs nothing while it waits. Do not poll, and do not
  report that nothing has happened yet.
- **Hand a wide search to the `Explore` agent** and keep its answer. Do not
  spawn an agent for a lookup that one `grep` answers.
- **Write the report once**, at the end of a stage, and keep it short. The
  pull request's description holds the detail.
