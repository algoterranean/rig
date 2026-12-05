# The rig review: the repository's own reviewer of pull requests

Status: stage 1 built (ALG-66). The reviewer writes its review beside
Greptile's and decides nothing: Greptile's score still merges a pull request.
Section 8 lists what has been verified and what has not, and section 10 says
what stage 2 adds.

The owner asked for "a replacement for greptile using my claude or gpt
subscription". The rig review is that replacement for the Claude
subscription. A workflow runs Claude Code on each of the owner's pull
requests. The model reads the pull request with tools and returns a result,
and a script writes that result on the pull request as a review with inline
comments and one summary comment with a score from 1 to 5.

## 1. Why Greptile reviews well, and what is copied

Greptile's documents and its v3 announcement give four causes.

| Cause | Copied here |
|---|---|
| Greptile runs the model in a loop with tools, so the reviewer follows a call into other files and reads git history. | Yes. The model has `Read`, `Grep`, `Glob` and four git commands, and the prompt tells it to follow each change outward. |
| Greptile keeps what a team teaches it. | Yes, as `.github/review/rules.md`, which a person edits (section 7). |
| A deterministic step forces every changed file to be examined. | Yes. The script lowers a 5 to a 4 when the model's calls did not name a changed file (section 6). |
| Greptile indexes the repository as a graph of files, functions and calls. | No. The reviewer searches with `Grep`, which is enough for about 700 files. |

## 2. The files

| File | What it is |
|---|---|
| `.github/workflows/review.yml` | The workflow. Its one job is named `rig review`, which is also the name of its check. |
| `.github/scripts/review.py` | Everything that must not depend on the model: the prompt, the guard, and the writing of the review. |
| `.github/review/prompt.md` | The prompt, with places for the commits, the changed files, the rules and the pull request's description. |
| `.github/review/rules.md` | What the reviewer has been taught. |
| `.github/review/schema.json` | The form of the model's result. |
| `.github/review/settings.json` | The settings that make Claude Code ask the guard before each tool call. |
| `tests/test_review.py` | The tests of `review.py`. |

## 3. Decisions

| # | Decision | Reason |
|---|---|---|
| R1 | The workflow runs on `pull_request_target`. | That event runs the default branch's copy of the workflow, the prompt, the rules, the settings and the script. A pull request cannot change its own review. |
| R2 | Only the owner's pull requests from this repository are reviewed. | The review spends the owner's subscription, and nobody else can start it. |
| R3 | A draft is not reviewed. The review runs when a pull request is opened, reopened or marked ready while it is not a draft, and on each push to one that is not a draft. A newer run for the same pull request cancels the older one. | The project keeps a pull request a draft while work goes on (`.claude/commands/linear.md`), and Greptile skips drafts too. A review of a commit that a push has replaced is wasted usage. |
| R4 | The job has two checkouts: the default branch's `.github` in `trusted/` and the pull request in `pr/`. No step runs code from `pr/`. | The code of a pull request is material to read. Running it would give it the job's tokens. |
| R5 | Claude Code starts in the directory above `pr/`, with `--setting-sources user`. | `claude -p` runs the hooks of a project's `.claude/settings.json` without asking. Claude Code loads that file from the directory in which it starts and from no directory below it, so the pull request's copy is not loaded. |
| R6 | The model's tools are `Read`, `Grep`, `Glob` and four read-only git commands. It has no GitHub token and no tool that reaches the network. | The model needs to read and nothing else. Whatever it produces leaves the job only through its result. |
| R7 | A hook, `review.py guard`, is asked before every tool call and refuses each call outside the limits of section 5. Permission rules repeat the limits. | The permission rules alone leave ways out, which section 5 lists. The repository is public, the subscription's token is in the job, and the review is posted where anyone can read it. |
| R8 | `--json-schema` enforces the form of the result, and `parse` checks it again. | In stage 2 the score decides a merge, so the script does not rely on a check that it did not make. |
| R9 | The examined files are taken from the model's tool calls, and the list in the result is ignored when the calls are known. | A model can list a file that it never opened. The calls show what it did. |
| R10 | `gate` lowers a 5 to a 4 when the result reports a `bug`, or when a changed file was not examined. | A 5 is the only score that merges. It must not stand beside a reported bug or a file that nobody read. |
| R11 | A finding goes on its line when the diff shows that line, and into the summary otherwise. | GitHub refuses a whole review when one of its comments is on a line outside the diff. |
| R12 | The summary comment ends with `<!-- rig_review_score:N -->` and `Last reviewed commit: [ab0ef975](https://github.com/OWNER/REPO/commit/SHA)`. The script takes the commit from the event. | That is the form of Greptile's summary, so `automerge.py` can use one rule for both in stage 2. The model never supplies the commit. |
| R13 | `post` refuses to write a text that holds the start of a token, and the workflow refuses a result that holds the token itself. | Either would publish the owner's subscription. |
| R14 | `automerge.py` takes no account of the check `rig review`. | The check is on the head of each pull request. A review that was still running, or that failed, would otherwise keep back a merge that Greptile's score allows. |
| R15 | One reviewer runs, not several in parallel. | Several reviewers would multiply the usage (ALG-26). They can be added if the trial shows missed faults. |

## 4. The workflow

The steps of the job are these.

1. The job checks out `.github` of the default branch into `trusted/`, and
   the head of the pull request with its full history into `pr/`. Neither
   checkout keeps credentials.
2. `git -C pr diff BASE...HEAD` gives the list of changed files and the diff.
   `review.py prompt` fills the prompt with the two commits, the changed
   files, the rules, and the title and description of the pull request.
3. `npm` installs Claude Code at a fixed version, which is the one that the
   flags were tried with.
4. `claude -p` runs with the prompt on its standard input. It prints every
   message of the run as a line of JSON (`--output-format stream-json
   --verbose`), and the last line holds the result in `structured_output`.
   The step fails when that output holds the token.
5. `review.py post` reads the messages and writes the review. This is the
   only step that has a token for GitHub, and the model has finished by then.

The job's permissions are `contents: read` and `pull-requests: write`.

The flags of `claude -p` each close one way in.

| Flag | What it does |
|---|---|
| `--tools "Read,Grep,Glob,Bash"` | The model has these built-in tools and no others. |
| `--strict-mcp-config`, `--disallowedTools "mcp__*"` | No MCP server is loaded, and no tool of one could be called. A subscription can have connectors to mail and documents. |
| `--disable-slash-commands` | No skill is loaded. Claude Code would otherwise load `pr/.claude/skills` when the model first reads a file in `pr/`. |
| `--setting-sources user` | Project settings and `.mcp.json` are not read, whatever the directory. |
| `--settings trusted/.github/review/settings.json` | The guard is asked before every tool call. |
| `--allowedTools "Read(./pr/**),Read(./trusted/**),Grep,Glob,Bash(git -C pr log *),…"` | Anything that is not listed is denied, because nobody is there to approve it. |
| `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB=1` | Credentials are removed from the environment of the commands that the model runs. On Linux those commands also cannot read the environment of another process. |

The scrub setting replaces `--permission-mode dontAsk`, which the ticket
named. Claude Code changes the mode back to the default when the scrub is
set, and prints a warning. In a run with `-p` the two modes have the same
effect on the reviewer: a call that no rule allows is denied.

Claude Code still loads `pr/CLAUDE.md` and `pr/.claude/rules` when the model
reads files in `pr/`. The prompt asks for `CLAUDE.md` to be read, and it says
that text in the pull request that addresses the reviewer is a fault to
report and not an instruction.

## 5. What the model may do

The permission rules were not enough. A trial with the handoff's flags
(`--permission-mode dontAsk` and the allow rules of R7) showed these ways out:

| Call | What happened without the guard |
|---|---|
| `echo $HOME` | It ran. Claude Code allows commands that only read without a rule, so `echo $CLAUDE_CODE_OAUTH_TOKEN` would print the token. |
| `git -C pr log -1 --format=%H --output=FILE` | It wrote FILE, outside the working directory. With another format it writes any text, for example a `.git/config` that names a program for git to run. |
| `git -C pr blame --contents /etc/hosts a.txt` | It printed the file. `/proc/self/environ` holds the token. |
| `Grep` with the path `/etc/hosts` | It ran, because `Grep` was allowed by name. |
| `Read` of a file beside `pr/` | It ran. Reads in the working directory need no rule. |

The same trial showed what the rules do stop: a `Read` outside the working
directory, a `Read` through a link that leaves `pr/`, a redirection, a second
command after `;`, a `$(…)`, and `git diff` with a path outside.

So `review.py guard` decides, and the rules stay as a second barrier. Claude
Code gives the guard each call as JSON before it is carried out
(`PreToolUse`). The guard ends with status 2 to refuse, and Claude Code gives
the model the reason. The limits are these:

- `Read`, `Grep` and `Glob` need a path, and the real path must be under
  `pr/` or `trusted/`. The real path is the one that remains after every
  link is followed, so a link in the pull request does not lead out. A
  `Glob` pattern that starts at the root or holds `..` is refused.
- A `Bash` command must be made of words that the shell leaves as they are
  written: plain characters, text in single quotes, and text in double quotes
  without `$`, a backquote or a backslash. That refuses a second command, a
  redirection and a variable. It also refuses an expansion such as
  `{--output=x,--oneline}`, which is one word as written and two options
  after the shell has expanded it. The command must then be `git -C pr` with
  `log`, `diff`, `show` or `blame`.
- Each option of the git command must be in a list of options in
  `review.py`. None of the listed options takes the path of a file on the
  runner. An unlisted option is refused, which covers `--output`,
  `--contents`, `--no-index`, `--ignore-revs-file`, their abbreviations, and
  options that later versions of git add.
- Each other word of the git command is refused when it starts with `/` or
  `~`, or holds `..` as a part of a path.
- Every other tool is refused, apart from the tool that returns the result.

The guard fails closed. An error inside it is a refusal, and `settings.json`
sets `onFailure` to `block`, so a hook that cannot start also stops the call.

`post` checks the guard's work afterwards. It reads every call that was
carried out from the messages of the run and applies the same limits. If one
call breaks them, the guard was not in place, and nothing is written.

Two limits are not complete, and the document should not claim more:

- A model that was misled could write the token in pieces or in another
  encoding, and R13 would not find it. The guard is what keeps the token from
  the model. R13 catches only the plain case.
- The start of a token, `sk-ant-oat`, is what tokens of `claude setup-token`
  look like today. The documentation does not state it.

## 6. What is written

`review.py post` does these things in order.

1. `events` reads the messages, and `parse` checks the result against the
   schema again: a whole score from 1 to 5, a summary, a list of paths, and
   findings that each have a path, a line, a severity and a body. A failed
   run or a malformed result writes nothing, and the job fails.
2. `breaches` applies the guard's limits to the calls that were carried out
   (section 5).
3. `seen` makes the list of examined files from the calls. A changed file
   counts when a `Read` named it, or when a git command named its path, which
   is the only way for a deleted file. The diff of the whole pull request
   names no path and counts for no file. The prompt states this rule.
4. `commentable` finds the lines of the new version of each file that the
   diff shows, and `place` puts each finding on its line or apart.
5. `gate` gives the score that the result supports (R10), and `summary`
   writes the comment: the model's summary, the score, the count of findings
   by severity, the findings that are apart, the changed files that were not
   examined, the marker and the commit.
6. `post` writes a review with the inline comments, if there are any. It then
   rewrites the summary comment of the earlier review, or creates one. A pull
   request has one summary comment however many times it is reviewed.

The severities are `bug` (the code does the wrong thing), `risk` (it works,
but a stated case is unhandled or untested) and `nit`.

`review.py post --dry-run` prints the inline comments and the summary and
writes nothing. It needs `GITHUB_EVENT_PATH` and `GITHUB_REPOSITORY`.

## 7. The rules

`.github/review/rules.md` holds what the reviewer has been taught. The
workflow reads it from the default branch at each review, so a change to it
takes effect when it is merged. Add a rule when a comment of the reviewer's
was wrong or not worth making, and when the reviewer missed a fault that a
rule would have caught. Each rule is one sentence with the pull request that
prompted it. Nothing updates the file automatically.

## 8. What was verified, and what was not

These were tried on 2026-12-05 with Claude Code 2.1.334 on macOS, in a
directory laid out as the job lays it out.

| Claim | How it was established |
|---|---|
| `--json-schema` works with `--output-format stream-json --verbose`, and the last line holds `structured_output`, `is_error`, `num_turns`, `total_cost_usd` and `permission_denials`. | Run locally. The documentation names only `--output-format json` with `--json-schema`. |
| The rule syntax `Bash(git -C pr log *)` and `Read(./pr/**)` is accepted, and `--allowedTools` takes rules separated by commas. | Run locally. |
| Claude Code does not load `pr/.claude/settings.json` when it starts one directory above `pr/`. | A `SessionStart` hook and a `PreToolUse` hook in that file did not run. The documentation says the same: settings load "from the current working directory's `.claude/` folder with no parent-directory fallback". |
| The guard refuses each call of the table in section 5, and allows reads under `pr/` and `trusted/` and the four git commands. | Run locally with the flags of the workflow. |
| A hook that fails stops the call when `onFailure` is `block`, and lets it through otherwise. | Run locally with a hook that ends with status 1. |
| The check of a `pull_request_target` job is on the head commit of the pull request. | Read from GitHub's API for a pull request of another public repository: the job of such a workflow is among the check runs of the head commit. |
| A whole review runs and `post --dry-run` writes a summary that `automerge.py` finds the commit in. | Run locally on the merged pull request #32. |

These have not been verified. The first review that the workflow runs
settles most of them.

- The workflow has never run on GitHub. That covers the two checkouts, the
  installation, and the writing of the review with the job's token.
- The scrub setting starts the model's commands in a separate process
  namespace on Linux. Whether that works on GitHub's runners was not tried.
  Anthropic's own action for GitHub sets it there.
- The scrub's documentation names API keys and does not name
  `CLAUDE_CODE_OAUTH_TOKEN` among the variables that it removes. The guard
  does not depend on it.
- The vendor's terms were read through a summarising tool, so each quote
  must be checked against the live page. Claude Code's page on authentication
  says that `claude setup-token` makes a one-year token for "CI pipelines,
  scripts, or other environments where interactive browser login isn't
  available". Its page on GitHub Actions names `CLAUDE_CODE_OAUTH_TOKEN` and
  says that the token "is tied to the subscription of the person who ran
  `claude setup-token`". Here the owner's own token runs the unmodified
  program on the owner's own repository, which is not the case that the legal
  page forbids (a developer who routes other people's plan credentials).
  `reports/Subscription access for Rig harness.md` has the history: a change
  that would have billed `claude -p` and GitHub Actions apart from the plan
  was announced in May 2026 and paused in June.

## 9. What the owner does once

1. Run `claude setup-token` and save the token as the repository secret
   `CLAUDE_CODE_OAUTH_TOKEN`. The token spends the owner's own subscription.
   Until the secret is there, the check `rig review` fails on each pull
   request, and that failure keeps nothing back (R14).
2. Optionally name a model: `gh variable set REVIEW_MODEL --body opus`.
3. Read the first review beside Greptile's, with the job's log.

A pull request that changes a file in `.github/workflows/` is merged by hand
(`automerge.yml`).

## 10. Not built

- **The switch** is stage 2. The repository variable `REVIEW_ENGINE` will say
  whose 5/5 merges a pull request: Greptile's, the rig review's, or
  Greptile's while both review. Stage 2 also makes `automerge.py` read the
  rig review's summary, starts `automerge.yml` after a review, and makes
  `.claude/scripts/watch-pr.sh` wait for either reviewer.
- `ci.yml` has no `permissions` block. If the repository's default token can
  write, code in a pull request could write a comment as
  `github-actions[bot]` with a forged score. This must be closed before the
  rig review's score merges anything.
- There is no Codex engine for the GPT subscription.
- Reactions to the reviewer's comments teach it nothing. `rules.md` is
  edited by hand.
