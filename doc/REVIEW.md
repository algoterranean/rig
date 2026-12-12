# The rig review: the repository's own reviewer of pull requests

Status: built (ALG-66, ALG-67, ALG-68). The rig review is the default
reviewer: its 5/5 merges a pull request, and Greptile reviews only when it is
asked (section 10). GitHub does not start the review's workflow yet (section
9), so the owner runs the review on the owner's own machine with the command
`/rig-review` (section 12). Section 8 lists what has been verified and what
has not, and section 11 has the trial that came before the owner's decision.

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
| `.github/scripts/automerge.py` | The rules of the merge. It reads the score of the reviewer that `REVIEW_ENGINE` names. |
| `.github/workflows/automerge.yml` | The workflow that runs `automerge.py`: after a run of the review's workflow, after CI, after a comment of Greptile's, and after a comment of the owner's that holds the marker of the score. |
| `greptile.json` | The setting that makes Greptile review only when it is asked. |
| `.claude/scripts/rig-review.sh` | The review on the owner's machine: the steps of the workflow, written with the owner's login. |
| `.claude/commands/rig-review.md` | The command `/rig-review`, which runs that script. |
| `tests/test_automerge.py` | The tests of `automerge.py` and of the switch. |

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
| R8 | `--json-schema` enforces the form of the result, and `parse` checks it again. | The score decides a merge when the engine is `rig`, so the script does not rely on a check that it did not make. |
| R9 | The examined files are taken from the model's tool calls, and the list in the result is ignored when the calls are known. | A model can list a file that it never opened. The calls show what it did. |
| R10 | `gate` lowers a 5 to a 4 when the result reports a `bug`, or when a changed file was not examined. | A 5 is the only score that merges. It must not stand beside a reported bug or a file that nobody read. |
| R11 | A finding goes on its line when the diff shows that line, and into the summary otherwise. | GitHub refuses a whole review when one of its comments is on a line outside the diff. |
| R12 | The summary comment ends with `<!-- rig_review_score:N -->` and `Last reviewed commit: [ab0ef975](https://github.com/OWNER/REPO/commit/SHA)`. The script takes the commit from the event. | That is the form of Greptile's summary, so `automerge.py` finds the commit of both with one rule. The script writes both after the model's words, and `automerge.py` takes the last of each, so a marker that the model quotes changes nothing. The model never supplies the commit. |
| R13 | `post` refuses to write a text that holds the start of a token, and the workflow refuses a result that holds the token itself. | Either would publish the owner's subscription. |
| R14 | `automerge.py` takes no account of the check `rig review` unless the engine is `rig`. | Under `both` the check is on the head of each pull request. A review that was still running, or that failed, would otherwise keep back a merge that Greptile's score allows. Under `rig` the check counts as every other check does: a second review of the same commit that fails keeps back the merge that the first review's summary allows. |
| R15 | One reviewer runs, not several in parallel. | Several reviewers would multiply the usage (ALG-26). They can be added if the trial shows missed faults. |

## 4. The workflow

The job runs under every value of `REVIEW_ENGINE` but `greptile` (section
10), once GitHub starts the workflow (section 9). `rig-review.sh` runs the
same steps on the owner's machine (section 12). The steps of the job are
these.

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

A `nit` does not lower the score. The owner decided this on 2026-12-09, after
the trial gave 4/5 to a pull request for a single `nit` (section 11). The
prompt and the schema say that only a `bug` or a `risk` lowers the score, and
that a pull request whose only findings are `nit`s gets the score that it
would get with no findings. They also say that a fault that lowers the
reviewer's confidence is not a `nit`: the reviewer reports it as a `bug` or
as a `risk`, however small the fix. `gate` does not enforce the rule. It only
lowers a score (R10), so a score below 5 beside nothing but `nit`s stands as
the model gave it.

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

These were established on 2026-12-05 for the switch.

| Claim | How it was established |
|---|---|
| GitHub has not started the workflow once. Each of its three runs ended in `startup_failure` with no job. | Read from GitHub's API and from the page of a run, which says: "GitHub restricts `pull_request_target` on public repositories by default. To allow the event trigger, configure an Actions policy." GitHub's documentation says that this default was enforced from 2026-12-02. The repository has no Actions policy (`GET /repos/OWNER/REPO/actions/policies`). |
| `automerge.review` finds the score and the commit in a summary that `review.summary` wrote, and takes the script's marker when the model's words hold another. | Tests in `tests/test_review.py`. |
| `watch-pr.sh` prints the score that a reviewer gave the last commit when that reviewer wrote no review of the commit. | Its requests were run on pull request #39 with the waits taken out. Greptile had scored the head commit 5/5 in its summary and had written no review of that commit. |
| `gh variable get REVIEW_ENGINE` fails when the variable is not set, and `watch-pr.sh` then takes the rig review for the engine and waits for the checks alone. | Run locally. |
| `rig-review.sh` writes a review on a pull request with the owner's login: a review with a comment on each line, and one summary comment. | Run on pull request #43, which is the change that added the script. The review had five comments on lines and a summary with 4/5. Its six findings were right, and the same pull request acts on them. |
| `"autoReview": []` alone does not stop Greptile. | Pull request #43 was opened with a `greptile.json` that held only that setting. Greptile reviewed it three minutes later, unasked, and gave it 4/5. |

These have not been verified. The first review that the workflow runs
settles most of them.

- The workflow has never run on GitHub. That covers the two checkouts, the
  installation, and the writing of the review with the job's token. It also
  covers the start of `automerge.yml` after a review, and the name and type
  that GitHub gives the author of the summary comment (`github-actions[bot]`,
  `Bot`).
- Greptile's documentation says that the settings of `greptile.json` "are
  read from the source branch of the PR and override dashboard settings". It
  does not say whether a file that sets one field leaves the other fields as
  the dashboard has them.
- Greptile's documentation says of `autoReview` that "`[]` means never", and
  Greptile reviewed pull request #43 all the same. `greptile.json` now also
  holds `"skipReview": "AUTOMATIC"`, which the documentation calls the legacy
  form of the same setting. No pull request has been opened with both, so it
  is not known whether Greptile then stays away. If it does not, the owner
  turns Greptile off in its dashboard. Under the default a review of
  Greptile's decides nothing, so the cost of this is a review that was not
  wanted.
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

The review on the owner's machine needs none of these steps: it needs `gh`
and `claude` logged in there (section 12). The steps are for the review on
GitHub, which then runs by itself on each pull request.

1. Allow the workflow to start. GitHub blocks every workflow that runs on
   `pull_request_target` in a public repository until the repository has an
   Actions policy that allows the event (section 8). In the repository's
   settings, under Actions, open Policies and create a policy that targets
   the workflow path `.github/workflows/review.yml`, with a rule that
   restricts events and allows `pull_request_target`. GitHub's documentation
   also describes `POST /repos/OWNER/REPO/actions/policies` for this, with a
   rule of the type `restrict_action_events`. That request was not tried.
2. Run `claude setup-token` and save the token as the repository secret
   `CLAUDE_CODE_OAUTH_TOKEN`. The token spends the owner's own subscription.
   Without the secret the check `rig review` fails on each pull request, and
   under the default that failure keeps the pull request from merging (R14).
   So do this step before the first one, or together with it.
3. Optionally name a model: `gh variable set REVIEW_MODEL --body opus`.
4. Read the first review that the workflow writes, with the job's log.

A pull request that changes a file under `.github/` is merged by hand:
`automerge.py` leaves it, whatever its score (ALG-65). The rules of the merge,
the workflows, and the reviewer's prompt and rules are in that directory, so a
pull request cannot weaken them and then be merged by the ones that it
replaces.

## 10. The switch between the rig review and Greptile

The owner asked for "a way to toggle between our review engine and greptile".
The repository variable `REVIEW_ENGINE` is that switch (ALG-67). The rig
review is the default, by the owner's decision (section 11), so the variable
need not be set. `gh variable set REVIEW_ENGINE --body greptile` changes the
engine, and `gh variable delete REVIEW_ENGINE` changes it back. Each workflow
uses the new value from its next run.

| Value | Who reviews | Whose 5/5 merges a pull request |
|---|---|---|
| `rig`, or not set | The rig review. The owner runs it with `/rig-review` (section 12). GitHub also runs it on each pull request once the owner has allowed the workflow (section 9). | The rig review's |
| `greptile` | Greptile. When `greptile.json` keeps it from starting by itself, a comment on the pull request that mentions `@greptileai` asks for a review. | Greptile's |
| `both` | Both, each started as above. | Greptile's, so that the two can be compared at no risk |

A value that is none of these is treated as `rig`.

Greptile is meant to review only when it is asked, whatever the value.
`greptile.json` holds `"autoReview": []` and `"skipReview": "AUTOMATIC"`.
Greptile's documentation says of the first that "`[]` means never", and calls
the second the legacy form of it. The first alone did not stop Greptile
(section 8), and the two together have not been tried. Nothing in the
repository runs when a pull request opens, so nothing could tell Greptile in
time to leave one pull request and review another. To have Greptile review
every pull request again, take both settings out of `greptile.json` as well
as changing the variable. Greptile reads the file from the branch of the
pull request, so a branch that was made before the change still has the old
file.

Each part of the review uses the value in its own way.

| Part | What it does with the value |
|---|---|
| `review.yml` | The job runs under every value but `greptile`. |
| `.claude/scripts/rig-review.sh` | It does not read the value. The owner runs it when a review of the rig review's is wanted. |
| `automerge.yml` | It passes the value to the script. It runs when Greptile writes a comment, when the owner writes a comment that holds the marker `rig_review_score`, when a run of `Review` ends and when a run of CI ends. |
| `automerge.py` | Under `greptile` and `both` Greptile's summary counts, the check `rig review` is left out, and the label of the score is `greptile 4/5`. Under every other value the summary with the marker `rig_review_score` counts when its author is `github-actions[bot]`, of the type `Bot`, or the owner of the repository. The check `rig review` then counts, and the label is `rig 4/5`. The first line of each run names the value and the reviewer whose 5/5 merges. |
| `.claude/scripts/watch-pr.sh` | It waits for Greptile when Greptile's score merges, and its account has what both reviewers wrote. |

These decisions continue the list of section 3.

| # | Decision | Reason |
|---|---|---|
| R16 | The rig review's score merges under every value but `greptile` and `both`, whatever the case of the letters. | The owner decided that the rig review is the default. A value with a mistake in it then changes nothing. The first line of a run of `automerge.py` says when the value is not a known one. |
| R17 | The job of `review.yml` runs under every value but `greptile`. | The value says who reviews. |
| R18 | A summary counts only when its author and its marker are both the engine's. The rig review has two authors: `github-actions[bot]`, and the owner of the repository. | Anyone can write a marker in a comment, and Greptile quotes the text that it reviews. A marker of the rig review in a comment of Greptile's, or of another person, is not a score. The owner is an author because `rig-review.sh` writes with the owner's login. |
| R19 | The label of the score names the engine, and the script removes a label of the score that names the other engine. | The list of pull requests then shows whose score it is, and a change of engine leaves no label of the old engine behind. |
| R20 | Withdrawn. The label `review: rig` asked Greptile to leave a pull request, and a step of `review.yml` put it on. | No workflow runs when a pull request opens, so the label could not be on before Greptile started. `"autoReview": []` takes its place. |
| R21 | `watch-pr.sh` waits for Greptile only when Greptile's score merges, and it never waits for the rig review. | The owner starts the rig review by hand, and on GitHub the rig review is one of the checks. Under `both` the wait must not end before Greptile's comments, because Greptile's score decides. |
| R22 | A comment of the owner's starts `automerge.yml` only when it holds the marker of the score. | The owner writes many comments, and each one would otherwise start a run that finds nothing new. |

Under the default a score is trusted because of who wrote it, and both
authors of the rig review can be imitated. The owner should know both limits.

- Every workflow of the repository writes as `github-actions[bot]`. Someone
  who can push a branch to the repository can put a workflow on that branch
  that runs on the push and writes a summary with 5/5 on another pull
  request. The rule of ALG-65 does not stop this: it keeps a pull request
  that changes `.github/` from being merged, and the forged score is on a
  different pull request.
- Every program that has the owner's `gh` login writes as the owner, and
  each agent session on the owner's machine has it. A session that wrote a
  pull request could write a summary with 5/5 on it. The same session could
  also merge the pull request directly, so the score gives it nothing that
  the login does not give. Its instructions keep a session from doing either
  (`.claude/commands/linear.md`, `.claude/commands/rig-review.md`), and
  nothing else does.

A workflow cannot write as Greptile, and neither can a session, so the engine
`greptile` has neither limit.

## 11. The trial on three merged pull requests

Stage 3 (ALG-68) asked for both reviewers on the next ten pull requests,
with `REVIEW_ENGINE` set to `both`. The owner asked for three in place of
ten. The rig review cannot start on GitHub yet (section 9), so the owner
chose a trial on this machine: the rig review of three merged pull requests,
compared with the review that Greptile wrote of the same commit.

### How it was run

The trial was run on 2026-12-05. Each review ran in a directory laid out as
the workflow lays it out: `.github` of `main` in `trusted/`, and a clone at
the commit in `pr/`. The commands and flags were those of `review.yml`, with
Claude Code 2.1.334, and `review.py post --dry-run` printed what would have
been written. Nothing was written on GitHub. The commit is the one that
Greptile reviewed first, so both reviewers saw the same code.

Three things differ from a run on GitHub, and each limits what the trial
shows.

- The model was `claude-fable-5-2`, which is the default of the owner's login
  on this machine. The same model wrote all three pull requests. No
  `REVIEW_MODEL` is set, so a run on GitHub uses the default of the
  subscription, which may be another model.
- Claude Code loaded the owner's own user settings, which a runner does not
  have.
- The clone in `pr/` held the later history of `main`, and `trusted/` held
  the guard as it is after the fixes of #38. The calls of each review were
  read afterwards: no review read a file under `trusted/` or asked git for a
  later commit.

### The scores and the findings

| Pull request | Commit | Greptile | Rig review | Found by both | Only Greptile | Only the rig review |
|---|---|---|---|---|---|---|
| #38, stage 1 of the rig review | `4d67e07d` | 3/5, 2 findings | 3/5, 3 findings | 2 | 0 | 1 `nit` |
| #39, `.github/` is merged by hand | `acdfaae1` | 5/5, no findings | 4/5, 1 finding | 0 | 0 | 1 `nit` |
| #40, the switch | `ce66c42a` | 5/5, no findings | 4/5, 3 findings | 0 | 0 | 2 `risk`, 1 `nit` |

Greptile made two findings, and the rig review made both of them. The rig
review made five more. This table says what became of each finding.

| # | Pull request | Engine | Finding | Was it right, and was it acted on |
|---|---|---|---|---|
| 1 | #38 | Both | The guard judged a command before the shell expanded `{a,b}`, so `{--output=x,--format=y}` got through. | Right, and acted on in #38 after Greptile reported it. The rig review named three more commands that got through the same way. |
| 2 | #38 | Both | Git writes a name with a special character in quotes, so such a file never counted as examined. | Right, and acted on in #38 after Greptile reported it. Greptile also said that the file lost its inline comments. The rig review said that those findings go into the summary. |
| 3 | #38 | Rig | The guard refuses a value that starts with `/` when it is a word of its own, as in `-L '/re/,+9:file'`. | Right: `main` still refuses these forms. A pull request of its own adds a sentence to the prompt, which says to attach such a value to its option. |
| 4 | #39 | Rig | A comment in `ci.yml` said that `automerge.yml` merges on a score that `github-actions[bot]` writes. Only Greptile's score counted then. | Right when it was made, and not acted on. Stage 2 made the comment true. |
| 5 | #40 | Rig | A change of the variable away from `rig` does not take the label `review: rig` off, because nothing runs `automerge.py` then. | Right, and acted on with this section: section 10 now says to run `automerge.yml` by hand. |
| 6 | #40 | Rig | `greptile.json` takes effect on every pull request whatever the switch says. The review asked for proof, before the merge, that Greptile's score still comes. | Right. The author had done this without the review: the second commit of #40 records that Greptile reviewed and scored the first. |
| 7 | #40 | Rig | `watch-pr.sh` could print a comment of Greptile's under the heading of the rig review's summary. | Right, and acted on with this section: the script now asks for the rig review's own bot. |

A finding that was acted on counts for its engine. Greptile has two such
findings. The rig review has the same two and three of its own (3, 5 and 7).
No comment of the rig review's was wrong, and neither was one of Greptile's.

The rig review was the stricter of the two. It gave 4/5 to both pull requests
that Greptile gave 5/5, once for a single `nit`. Under `rig` neither would
have merged without another push and another review. The prompt says that the
score is the confidence that the pull request is safe to merge as it is, and
a pull request with one `nit` is safe to merge. Whether a `nit` should keep a
pull request from 5 was the owner's choice, and no rule was added for it at
the time. The owner has since decided that it should not (section 6).

### What neither reviewer found

Two faults of #38 turned up later, and neither reviewer reported either.

- GitHub refuses to start `review.yml`, because the repository has no policy
  that allows `pull_request_target` (section 8). GitHub's documentation gives
  2026-12-02 as the day from which this is enforced, which is three days
  before the pull request. The author did not say that the trigger might not
  start, and neither did Greptile or the rig review. A rule was written for
  this.
- A comment in `review.yml` named section 7 of this document where section 8
  was meant.

The handoff of stage 1 says that Greptile is built on the Claude Agent SDK.
That was not checked. If it is so, all three parties to #38 used one family
of models, and the first fault above is the kind that such parties share: a
change to GitHub that came after the model was trained.

### What each review cost

| Pull request | Size of the change | Time | Turns | Price at API rates | Greptile's time from opening to score |
|---|---|---|---|---|---|
| #38 | 10 files, 1621 lines added | 147 s | 18 | $1.72 | about 3.5 minutes |
| #39 | 6 files, 106 lines added | 58 s | 16 | $1.14 | about 2 minutes |
| #40 | 10 files, 521 lines added | 168 s | 22 | $2.07 | about 3 minutes |

The three reviews took 373 seconds and would have cost $4.93 at API prices.
Claude Code reports that price for each run, and the subscription is charged
in usage and not in money. The usage page of the subscription was not read,
so what three reviews take from the weekly allowance is not known. A run on
GitHub also spends time on two checkouts and on the installation of Claude
Code, which the trial did not measure.

### What the rules gained

One rule and one sentence of the prompt came from the trial. A pull request
of their own adds them, and the owner merges it by hand because it changes
`.github/`.

- The rule in `rules.md` is to report as a `risk` a workflow that is new, or
  that has a new trigger, when nothing shows that GitHub has started it
  (#38).
- The sentence in `prompt.md` is to attach a value that starts with `/` to
  its option (finding 3).

### What the trial did not settle

The trial did not run on GitHub, so the points that stages 1 and 2 left for
a real pull request are still open (section 8): that the check is on the head
commit, that `pr/.claude/settings.json` is not loaded on a runner, and what
Greptile does with the label `review: rig`. One more point came up. Greptile
had not reviewed the second commit of #40 five minutes after the push, when
the pull request was merged. That is too short a time to show that
`greptile.json` stops Greptile from reviewing a later push, and it does not
show the opposite.

Three pull requests are few, and they are alike: the same model wrote all
three, two of them are about the reviewer itself, and none changes the
editor's own code. The findings of both reviewers were judged by a session of
the same model, which is also the session that wrote #40.

### What the engine `rig` removes

Under `rig` an agent on the owner's subscription writes a change, a reviewer
on the same subscription gives it a score, and `automerge.py` merges it. No
person reads the change, and no second company does. In this trial the
reviewer was also the same model as the author. These are the things that
Greptile gives and that `rig` removes.

- Greptile is a reviewer that the author's vendor did not build. It has its
  own prompts, its own index of the repository and its own failures, so a
  fault in the rig review's prompt or guard does not reach it.
- Greptile writes under a name that no workflow of this repository can use.
  Under `rig` the score is trusted because `github-actions[bot]` wrote it
  (section 10).
- Greptile is a second account. To merge a harmful change under `greptile`,
  an attacker has to mislead the author's agent and Greptile. Under `rig` one
  text in a pull request that misleads the model can do both, and the guard
  and the gate of the score are the only barriers that are not the model.

The trial also shows what `rig` keeps. A review in a fresh context found
faults that the same model had left in its own pull request (findings 5 and
7), and it found both faults that Greptile found.

### The decision

The owner decided on 2026-12-05, after reading this section: the rig review
is the default reviewer, and its 5/5 merges a pull request. In the owner's
words: "I want it to default to our greptile clone." The owner also decided
these three things.

- The review is run on the owner's machine with a slash command and writes
  its comments on the pull request (section 12). The owner did not do the
  setup that lets GitHub start the workflow.
- `automerge.py` counts the summary of a review that the owner ran, which the
  owner's own account writes.
- Greptile stops reviewing unless it is asked (section 10). The setting for
  this did not stop Greptile on the first pull request that had it (section
  8).

Both reviewers reviewed pull request #43, which made these changes, and each
gave it 4/5. The rig review made six findings and Greptile made two. One
finding was made by both. Greptile alone found that the script asked `gh` for
the repository's variable from a directory outside the checkout, so the
chosen model was ignored. The rig review alone found five faults, among them
that `RIG_REVIEW_TRUSTED` let a pull request supply the reviewer that scores
it. All seven findings were right and were acted on in that pull request.
Greptile's finding is the first in this document that the rig review missed.

The points that the trial left open are still open (section 8).

## 12. The review on the owner's machine

GitHub does not start `review.yml` (section 9), and the owner decided to run
the review on the owner's own machine (section 11). `/rig-review` is the
command for it in a session of Claude Code, and it runs
`.claude/scripts/rig-review.sh`.

| Command | What it does |
|---|---|
| `/rig-review 43` | Reviews pull request 43 and writes the review on it. When the score is below 5/5 it fixes the findings, pushes the fixes and reviews again, until the score is 5/5. |
| `/rig-review` | Does the same for the pull request of the current branch. |
| `/rig-review --dry-run 43` | Prints one review and writes nothing. It fixes nothing and does not review again. It also reviews a pull request that is merged or closed. |

The script can be run without a session: `.claude/scripts/rig-review.sh 43`.
It prints the score, each finding in one line, and the address of the pull
request. The script reviews once and fixes nothing: the rounds are the
command's ("The command fixes what the review finds", at the end of this
section).

The script does the steps of the workflow (section 4) in a temporary
directory, with the same flags of `claude -p`. A test compares the flags in
the two files. The session that runs the command takes no part in the review:
the script starts a reviewer of its own, which is given none of the
conversation. These things differ from a run on GitHub.

| | On GitHub | On the owner's machine |
|---|---|---|
| What starts a review | The opening of a pull request, and each push to it. | The owner, with the command, which then reviews each commit that it pushes. Nothing reviews any other push until the owner runs the command again. |
| The login of Claude Code | The secret `CLAUDE_CODE_OAUTH_TOKEN`. | The login of the machine. |
| `trusted/` | A checkout of `.github` of the default branch. | `.github` of the default branch as `git fetch` has just brought it. |
| `pr/` | A checkout of the head. | A clone of the repository on the machine, with the base and the head fetched from GitHub. |
| The author of the review | `github-actions[bot]`. | The owner (R18). |
| What starts `automerge.yml` | The end of the run. | The summary comment (R22). |
| The check `rig review` | It is on the head commit. | There is none. |
| Claude Code's user settings | A runner has none. | The owner's own settings are loaded. |

The guard matters more on the owner's machine than on a runner. A runner
holds one token and is thrown away. The machine holds the owner's files and
keys. The limits of section 5 are the same: the model reads under `pr/` and
`trusted/` and nowhere else, it has no tool that reaches the network, and the
result is the only thing that leaves the run. The result is written on a
pull request that anyone can read, and `post` refuses only a text that holds
the start of a token (R13).

After a push the summary still names the commit that was reviewed, so
`automerge.py` leaves the pull request and says that the 5/5 is for an older
commit. Run the command again to review the new head. Each inline comment of
the review ends with `<!-- rig_review -->`. The owner's other comments are
written under the same name, and `watch-pr.sh` uses that mark to find the
review's comments.

Two variables of the environment change a run. `REVIEW_MODEL` names the
model. Without it the repository's variable of that name does, and without
that the default of the login does. `RIG_REVIEW_TRUSTED` names another commit
to take `.github` from, and it is for trying a change to the reviewer before
that change is merged. A run with it is a dry run. A review that is written
comes only from the reviewer of the default branch, so that a pull request
cannot supply the reviewer that scores it (R1).

A summary is a comment that starts with `### Rig review` and holds a whole
marker. `post` rewrites only such a comment, and `automerge.py` counts only
such a comment of the owner's. A comment of the owner's that quotes the
marker is neither rewritten nor counted.

The three reviews of the trial (section 11) took one to three minutes each,
and each would have cost between one and two dollars at API prices.

### The command fixes what the review finds

The owner decided on 2026-12-09 that `/rig-review` goes on until the score is
5/5. A round is one review, the fixes for its findings, and one push. The
session that runs the command makes the fixes. A new reviewer, which is given
none of the conversation, reviews each new head. The session still takes no
part in a review, and it never writes a score.

In a round the session reads the code that each finding names and decides
whether the finding is right. It fixes each `bug` and each `risk` that is
right, and each `nit` too, because the round pushes a commit anyway. It runs
the related tests before it pushes. It leaves correct code as it is when a
finding is wrong. It leaves the `nit`s of a 5/5 review alone, because a push
after that review would make the 5/5 the score of an older commit.

The command stops below 5/5 in these cases, and its report says which one.

- The script failed, or the pull request was merged or closed.
- A finding needs a decision that is the owner's: a change of design, a
  change outside the purpose of the pull request, or a choice between fixes
  that behave differently.
- The round would push nothing, because the session judges every finding
  wrong. The command does not review the same commit again in the hope of a
  better score. It does so once when the score was lowered only because a
  changed file was not examined.
- A finding came back after its fix, or after the session judged it wrong.
  The report then holds the sentence of a rule for `rules.md` (section 7),
  when a rule would have prevented the finding.

No number limits the rounds, and each round costs one review. The session
must not write text for the reviewer, in the code or in the description of
the pull request: the prompt makes such text a fault. It must not change
`.github/review/` to get a better score. The reviewer comes from the default
branch (R1), so that change would have no effect on the review.

## 13. Not built

- **The trial on GitHub** is not done. Section 11 has a trial on this machine,
  and the points that need a real pull request are still open.
- Nothing proves that a summary of the rig review came from a run of
  `review.yml` or of `rig-review.sh` (section 10).
- Nothing reviews a pull request by itself. On GitHub that needs the setup of
  section 9, and on the owner's machine it needs the owner.
- There is no Codex engine for the GPT subscription.
- Reactions to the reviewer's comments teach it nothing. `rules.md` is
  edited by hand.
