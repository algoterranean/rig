# What this directory does about usage

These settings and instructions exist to lower Claude Code usage on this
project without lowering the quality of the code (ALG-26). Each entry says
what it does, what it costs, and how to undo it.

## What the usage was

The figures are from one day's usage report, and the shares overlap.

| Share | What the report said | What answers it here |
|---|---|---|
| 87% | Sessions that went on across many tasks. | `/linear` stops in a session that already holds other work, and asks for `/clear`. |
| 66% | Sessions active over eight or more hours. | The same, and earlier compaction with instructions for what to keep. |
| 36% | `/linear` ran on the most expensive model. | Lower effort for the project. The model is left to you: see the end of this file. |
| 34% | Subagents ran on the session's model. | Subagents run on Sonnet. |

A session reads its whole conversation again at every turn. The tenth
ticket of one session therefore pays for the nine before it at each step,
and that is why one ticket to a session saves more than everything else
here together.

## `settings.json`

| Setting | Does | Costs | To undo |
|---|---|---|---|
| `effortLevel: "high"` | Sets how long the model reasons before it acts. The user's own setting was `xhigh`. | Less reasoning on each turn. This is the one setting here that trades depth for usage. | Remove the line, or run `/effort xhigh` for a hard task. |
| `CLAUDE_CODE_SUBAGENT_MODEL: "sonnet"` | Runs subagents (a search of the code, a question about the documentation) on Sonnet and not on the session's model. | Nothing for a lookup. A subagent given real design work would do it less well, so that work stays in the main session. | Remove the line. |
| `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE: "50"` | Summarises the conversation when the context is half full and not when it is nearly full, so later turns read less. | Detail from early in a long session is summarised sooner. `CLAUDE.md` says what a summary must keep. | Remove the line, or raise the number. |
| `BASH_MAX_OUTPUT_LENGTH: "15000"` | Cuts a command's output at 15,000 characters, where the default is 30,000. | A long log is cut. The command file says to send long output to a file and print the lines that matter. | Remove the line. |

A project's settings take precedence over a user's own, so these apply to
every session in this repository.

## `commands/linear.md`

- **One ticket to a session.** The command looks at the conversation first
  and stops if it holds other work. Tell it to go on if you want it to.
- **Keeping the session small.** Rules for what is printed into the
  conversation: use the scripts, bound a command's output, read part of a
  file, run the related tests, wait in the background, report once.

## `commands/rig-review.md`

`/rig-review PR` runs `scripts/rig-review.sh`, which reviews a pull request
on this machine with the rig review and writes the review on it. A review
spends the Claude subscription of this machine's login, so nothing starts one
but this command. When the score is below 5/5 the command tells the session
to fix the findings, push the fixes and review again, until the score is 5/5
(`doc/REVIEW.md`, section 12). Each round spends one review. The session
never adds to a review and never writes a score.

## `scripts/`

Each script replaces a block of shell that was written out again for every
ticket, and prints a short account in place of a long log.

| Script | Does |
|---|---|
| `linear_ticket.py TICKET` | Prints a ticket. With `--file URL PATH` it saves an attached image. It reads the key from the environment and never prints it. |
| `watch-pr.sh PR` | Waits for a pull request's checks, and for Greptile's review of the last commit when Greptile's score merges (`doc/REVIEW.md`, section 10). It then prints the score of each reviewer, the outcome of each check, the first failing lines of each failed job, and the new review comments of the rig review and of Greptile. |
| `smoke.sh` | Runs the Electron smoke test and prints the result and the failed checks. |
| `rig-review.sh [--dry-run] [PR]` | Reviews a pull request with the rig review on this machine and writes the review on the pull request (`doc/REVIEW.md`, section 12). It prints the score and each finding in one line. |

## `CLAUDE.md`

- **Compact instructions** say what a summary of the conversation must keep
  and what it may drop.
- **Testing: run what the change touches** (ALG-16) already keeps test runs
  to the tests that a change is related to.

## What is left to you

- **Run `/clear` between tasks.** No setting or hook can clear a session,
  so this is a habit and not a configuration. The guard in `/linear` is a
  reminder at the moment it matters.
- **The model for `/linear`.** The report's third line suggests a cheaper
  model for the command. That is a trade of quality for usage, so it is not
  made here. To make it, add `model: opus` to the header of
  `commands/linear.md`: the command's turn then runs on Opus whatever the
  session's model is. `model: opusplan` plans on Opus and writes code on
  Sonnet.
- **`context: fork`** in the same header runs each ticket in a subagent with
  a context of its own, which makes "one ticket to a session" automatic. It
  is not used here because the work can then not be watched or answered as
  it runs, and a later request ("address the review") reaches a session
  that does not hold the details.
