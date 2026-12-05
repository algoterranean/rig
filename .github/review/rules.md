# What the rig reviewer has been taught

The rig reviewer reads this file from the default branch before each review.
Add a rule when a comment of the reviewer's was wrong or was not worth making,
and when it missed a fault that a rule would have caught. Each rule is one
sentence that says what to do, with the pull request that prompted it.

## Do not comment on

- Formatting and import order, because `ruff format` and `ruff check` decide them.
- A missing test for code that the pull request only moved.

## Always check

- A bug fix has a test that fails without the fix (`CLAUDE.md`, "Testing").
- A changed command, option or public name has the manifest updated
  (`python -m rig.tools.manifest --write`).
- Names of the regions of the interface are the canonical ones of `CLAUDE.md`.
- A workflow that is new, or that has a new trigger, has been started by
  GitHub: report it as a `risk` when nothing in the pull request shows a run,
  because GitHub can refuse to start a workflow before any job runs (#38).
- A command that finds its repository from the working directory, such as
  `gh` or `git`, still finds it after a `cd`: check each one that follows a
  `cd` in a script (#43).
