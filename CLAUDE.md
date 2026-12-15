# Notes for agents

## UI regions: canonical names

The Electron interface is divided into the regions below. Use these names,
exactly, in conversation, docs, code identifiers and CSS classes. "Sidebar"
alone is ambiguous: there are three, so always say which.

```
+-----------------------------------------------------------------------+
| meta bar                                                              |
+----------+----------+--------------------------------------+----------+
|          |          |                                      |          |
|          |          |                                      |          |
| project  | details  |                                      | options  |
| sidebar  | sidebar  |             (main area)              | sidebar  |
|          |          |                                      |          |
|          |          |                                      |          |
|          |          |                                      |          |
+----------+----------+--------------------------------------+----------+
| status bar                                                            |
+-----------------------------------------------------------------------+
```

| Name            | Where                                                       |
|-----------------|-------------------------------------------------------------|
| meta bar        | Thin strip across the full width, at the very top.          |
| project sidebar | Leftmost column, between the meta bar and the status bar.   |
| details sidebar | Second column from the left, right of the project sidebar.  |
| options sidebar | Rightmost column, between the meta bar and the status bar.  |
| status bar      | Thin strip across the full width, at the very bottom.       |

Notes:

- The meta bar and status bar span the whole frame; the three sidebars sit
  between them and do not reach the top or bottom edge.
- The large centre region was left unnamed in the schematic. "Main area" here
  is a placeholder, not a canonical name. It is where the window tree of
  `doc/FRONTEND.md` §5.6 goes.
- The settings view (`doc/SETTINGS.md`) is not a region. It is drawn over
  the main area while it is open, and the windows are under it.
- The terminal panel (`doc/TERMINAL.md`) is not a region either. It is a
  panel docked at the bottom of the main area, and it is not the reference
  frontend that runs in a terminal, which the documents call the terminal
  frontend.
- A key menu (`doc/KEYMENUS.md`) is not a region either. It is a panel of
  keys that floats over the main area while it is open, and it is not
  the application menu, which is the bar of menus along the top of the screen.
- The status bar is not the modeline. A modeline is the per-window strip
  inside the main area (`doc/FRONTEND.md` §5.6); the status bar is one strip
  for the whole frame.

What each region holds is in `doc/WORKSPACE.md` (section 5). In short:

| Name            | Holds                                                        |
|-----------------|--------------------------------------------------------------|
| meta bar        | A field that searches everything; toggles for the sidebars.  |
| project sidebar | The list of projects; click to switch.                       |
| details sidebar | The file tree, git status below it, then the open pull requests (with a GitHub remote) and the Linear panel's tickets (with Linear connected). |
| options sidebar | The outline: the symbols of the focused buffer, as a tree.   |
| status bar      | Project, branch and tasks; messages; position, mode, encoding. |

"Project" is the word in the interface. In engine code the class is
`Workspace`, because `rig/project.py` already means a directory's
`.rig/settings.toml`.

## Designing the interface: follow doc/INTERFACE.md

Every change to the user interface follows `doc/INTERFACE.md`. This
includes a new component, a change to how something looks, reads or
behaves, a new face, icon, key, message or label, and a change to the words
that the engine sends to a frontend.

- Read its sections 4 and 5 (the principles and the tokens) before you
  design anything, and the parts of sections 6 to 11 that your change
  touches.
- Answer the questions of its section 12 before you open a pull request.
  Cite a rule by its number ("C3", "F6") in reviews, commits and pull
  requests.
- Do not copy a pattern from the code because it is there. Section 13 lists
  the known departures from the rules.
- If a design needs to break a rule, change the rule in `doc/INTERFACE.md`
  in the same pull request, and say why. A decision that the owner recorded
  in a feature's document wins over a rule.

## Testing: run what the change touches

Run only the tests that are related to the code that you changed. The full
suite takes about two minutes on one core, and most of it has nothing to do
with any one change.

CI runs the engine's tests on Linux alone. The job `engine tests (linux)` of
`.github/workflows/ci.yml` runs the whole of pytest, one test at a time,
because tests that depend on timing fail on a shared runner under `-n auto`. The
`test` job, which ran ruff, pyright, pytest, the manifest check and the
latency benchmark on Linux, macOS and Windows, is still disabled (ALG-27).
CI also runs the frontend's tests and build, the smoke test, the grammar
tests and the wheel check. So ruff, pyright, the manifest check and the
benchmark are not run before a merge, and neither is a test on macOS: take
care that the related tests and the checks below are the right ones.

### Which tests are related

The related tests are the ones that cover the changed code and the ones that
cover the intent of the change.

- A test file is named for what it covers. A change to `rig/git.py` or
  `rig/std/git.py` is covered by `tests/test_git.py`, and a change to
  `frontend/src/renderer/gitlines.ts` by `frontend/test/gitlines.test.ts`.
- Search the tests for the names that you changed (a function, a command, an
  option, an RPC method) and run every file that uses them.
- Run the tests that you wrote or changed for this work. They state what the
  change is meant to do, so they must pass before the work is done.
- A bug fix needs a test that fails without the fix. Run it both ways.

Run them by file or by name, never as the whole suite:

```sh
python -m pytest -q tests/test_git.py tests/test_workbench.py
python -m pytest -q tests/test_commands.py -k "cancelled"
cd frontend && node --test test/gitlines.test.ts
```

Add `-n auto` to a pytest run of more than a few seconds. It runs the tests
on every core (`pytest-xdist`, which the `dev` extra installs), so
`tests/test_git.py` takes 4 seconds, not 18. Starting the workers costs about
a second, so leave it out for one small file or one test, and for `--pdb`
and `-s`, which do not work with it.

### The test pyramid

Write and run tests as a pyramid: many small tests at the bottom, fewer in
the middle, and very few at the top.

| Level | What it is here | Cost | Share |
|---|---|---|---|
| Unit | A function or a class with no engine process and no browser: parsing, text, data structures, `frontend/test/*.test.ts`. | Milliseconds each. | Most tests. |
| Integration | One engine driven over RPC by `HeadlessUI`, or a real `git` in a temporary directory. | About a second each. | Fewer. |
| End to end | The Electron app against a real engine: `npm run smoke`. | Two minutes for the run. | A handful of checks for each feature. |

**Writing tests.** Put each test at the lowest level that can show the
behaviour. Logic that can be a pure function should be one, so that a unit
test can cover it: `gitlines.ts` holds the git panel's lines and key actions
apart from the page for that reason. Use an integration test for what only a
running engine shows, such as a command's effect or what a frontend is told.
Use the smoke test only for what needs a real window: layout, real keys and
clicks, and the look of something. Do not repeat at a higher level what a
lower level already proves.

**Running tests.** Work from the bottom up, and stop at the level that the
change reaches.

1. Run the related unit tests first, and often, while you work.
2. Run the related integration tests when the units pass.
3. Run `npm run smoke` only when the change touches the Electron frontend
   (`frontend/src/`), the protocol between the engine and a frontend, or
   something that the smoke test drives. Run it once, when the work is done.

### The other checks

These checks are fast or narrow. Run each one when its condition holds.

| Check | Run it when |
|---|---|
| `ruff check .` and `ruff format .` | Any Python changed. They take about a second for the whole repository. |
| `npx --yes pyright` | Any Python changed. |
| `npm run typecheck` in `frontend/` | Any TypeScript changed. |
| `python -m rig.tools.manifest --write` | A command, an option, or anything in the public API was added, removed or changed. |
| `python -m rig.tools.reevaluate` (Gate D) | Module-level state or the way that a module is loaded changed. |
| `python -m rig.tools.bench --keys 2000 --check` | The path from a key press to a redraw changed: dispatch, the buffer, highlighting, the display. |
| Tests in `tests/test_tree_languages.py` | A grammar, a query or `rig/syntax/` changed. They need the grammars built (`doc/GRAMMARS.md`). |

### When to run more

Run a wider set of tests in these cases, and say in your report that you did.

- The change is to code that most of the engine depends on, such as
  `rig/dispatch.py`, `rig/text/buffer.py`, `rig/window.py` or
  `rig/rpc/`. Run the tests of everything that uses it.
- You cannot tell which tests are related. Run the directory, not a guess.
- The user asks for the full suite.

Run a wide set with `-n auto`: the whole suite is then about a quarter of a
minute (`python -m pytest -q -n auto`).

Report which tests you ran, which you left to CI, and which neither ran. Do
not say that "the tests pass" when you ran only some of them: say which ones
passed.

## Compact instructions

When this conversation is summarised to make room, keep these, exactly:

- the ticket being worked on, its branch, its worktree's path, and the
  number and state of its pull request;
- decisions the user made, in their words, and anything they approved or
  refused (what may be compiled, what may be pushed or merged);
- review comments not yet answered, with their ids, and checks known to fail
  for reasons that are not this change's;
- what has been verified and what has not.

Leave out the output of commands that have been acted on, the text of files
that can be read again, and the steps that led to a decision already taken.

## Linear tickets

File every Linear ticket in the project `rig`, and assign it to the owner of
the repository. This holds for every ticket, whoever asks for it and
whatever it is about: a stage of a design, a fault found in a review, or a
follow-up to a merged pull request. An existing ticket, such as ALG-57,
shows the project and the assignee to copy.

## Keeping usage down

One task to a session: run `/clear` before starting something unrelated.
`.claude/README.md` says what the project's settings do about usage, and
why each is set as it is.
