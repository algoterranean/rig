# Projects and the workbench design

Status: draft 2, 2026-11-27. Stages W-1 (projects in the engine) and W-2
(the frame) are built; section 13 says how they differ from what is
described before it. Stages W-3 to W-6 are not built. Section 2 holds the decisions taken. Nothing is open.

This describes two things that arrive together: **projects**, each with its
own buffers, windows and layout, and the **workbench**, the frame around the
main area in the Electron frontend that makes it look and work like VS Code:
a meta bar, three sidebars and a status bar, laid out as `CLAUDE.md` names
them. It assumes ENGINE.md (4, 8) and FRONTEND.md (5, 13).

## 1. Goals and non-goals

Goals:

- Several projects open in one editor, switched from the project sidebar.
  Each keeps its own open buffers, window splits, tabs and panels, and comes
  back as it was left.
- A frame a VS Code user finds their way around: files in a tree, changes in
  a git panel, tabs over each editor, one status bar, a command palette in
  the title bar.
- Everything a sidebar does is a command, so a key or a line of Python can
  do it too.
- What was open yesterday is open today.

Non-goals, in this change (W6):

- Quick open by file name, and search across a project.
- An integrated terminal, language servers, a settings screen, a minimap,
  breadcrumbs, an extensions marketplace view.
- Watching the disk for changes (ENGINE 16 defers it).
- The workbench in the terminal frontend. It gets the project commands
  through prompts, and nothing is taken away from it.

## 2. Decisions taken

All by the user, 2026-11-27, unless a reason says otherwise.

| # | Decision | Reason |
|---|---|---|
| W1 | The sidebars are native Electron widgets, not buffers shown in regions. | Closest to how VS Code feels: rows that hover, buttons on a row, context menus. |
| W2 | The engine owns what the sidebars show and do: the project list, directory listings, git state and every action. The frontend draws and asks. | One source of truth; commands, keys and Python reach the same actions as the mouse (ENGINE D5 and D17 are the same split). |
| W3 | The details sidebar holds the file tree above and git status below it. The project sidebar lists projects. Below git are the pane of open pull requests, when the project has a remote on GitHub (W26), and then the Linear panel, when the project is connected to Linear (W20). The panes that are shown share the height (5.5.2). | It was split at half its height until ALG-221 and ALG-222 added the two panes below git. |
| W4 | Modelines stay. The status bar is one strip for the frame and shows frame-wide things. | `CLAUDE.md`: the status bar is not the modeline. |
| W5 | Editor tabs are per window, as in VS Code. | |
| W6 | In scope: tabs, git actions with side-by-side diffs, session restore. Out: section 1's non-goals. | |
| W7 | The meta bar holds a field and toggles for the sidebars. The field ran `M-x` at first; since ALG-19 it searches everything (`doc/SEARCH.md`). | |
| W8 | The options sidebar is built as a region that can be shown and hidden, and is empty. | Its contents are to be decided later. ALG-38 decided them: it holds the outline (5.6). ALG-226 added the connections panel under it. |
| W9 | One engine holds every project. The kill ring, configuration, extensions and key bindings are shared. | Proposed here. Switching is then instant and nothing has to be handed between processes. |
| W10 | The user-facing word is "project". In engine code the class is `Workspace`. | `rig/project.py` already means a directory's `.rig/settings.toml` (ENGINE D31). |
| W11 | The two sides of a diff are not kept level row for row. They scroll together by matching lines. | Level rows need filler the protocol cannot ask for yet. ALG-40 left it so: the filler is to be designed with the hidden lines of ALG-38, as one change to the `lines` event (section 8.7). |
| W12 | Each frame has its own current project. Two Electron windows can show two projects. | |
| W13 | A project with unsaved buffers cannot be removed until they are saved or killed. | |
| W14 | A panel docked at the bottom sits under the main area only; the sidebars run the full height beside it. | As VS Code has it by default. |
| W15 | The centre of the meta bar is the button that opens the search (`apropos.search`; `M-x` before ALG-19). It looks like a field: a magnifier and "Search everything". The project's name is in the window's title. | doc/CONSISTENCY.md stage 3: it showed the project's name, and looked like a title. |
| W16 | Every comparison uses the one diff view: git's, two files, two buffers, a buffer and its file. A side that is a real buffer can be edited. | Proposed in ALG-40. One view to learn, and one set of commands that work in it. |
| W17 | A conflict is resolved in the one buffer that has git's markers, with a minor mode. There is no merge view of three panes. | Proposed in ALG-40. It needs no new layout, and the file on the disk is what the buffer shows. |
| W18 | `diff.take` works in `git.diff`, where it reverts one block to git's version. `diff.give` is refused there. | Proposed in ALG-40. It is an ordinary edit that `undo` reverses. Staging by block is ALG-37. |
| W19 | The option `diff_ignore_whitespace` makes lines that differ only in blanks the same. It is off by default. | Proposed in ALG-40. A file that was indented again is otherwise one block from top to bottom. |
| W20 | A project is connected to Linear when its `.rig/settings.toml` names a Linear team in `linear_team`. The panel of its tickets is then the last pane of the details sidebar. Without a team, the panel is not shown. | By the owner, 2026-12-14 (ALG-222). A project that does not use Linear gives no space to it. |
| W21 | The API key is in the user's own settings (`linear_api_key`) or in the variable `LINEAR_API_KEY`, and never in a project's file. A project's file may not set it. | By the owner, 2026-12-14. A project's file is checked into its repository. |
| W22 | The panel lists the open tickets of the team, or of one Linear project of the team (`linear_project`), whoever they are assigned to. A ticket is open when its state is not of the type completed or canceled. | By the owner, 2026-12-14. |
| W23 | The tickets are grouped by their state, in sections that fold, as the git panel's are. A ticket's line is its identifier, its title and its priority. | By the owner, 2026-12-14. |
| W24 | A click on a ticket, or `RET`, opens the ticket's page in the browser. | By the owner, 2026-12-14. Starting work on a ticket from the panel is left for later. |
| W25 | The tickets are read again every `linear_refresh_minutes` (5), when the project changes, and by a refresh button or `g`. The engine reads them in the background and never waits for the network. | Proposed in ALG-222. Linear's limit on requests is far above one every few minutes. |
| W26 | The details sidebar has a pane below git that lists the open pull requests of the project's repository on GitHub (5.5.2). | The owner asked for it in ALG-221, 2026-12-14. |

## 3. Words

| Word | Meaning |
|---|---|
| project | What the user sees: a directory, and what is open in it. |
| `Workspace` | The engine's object for a project. |
| arrangement | One frame's layout for one project: the window tree, each window's tabs, the panels, which view has the keyboard. |
| region | A fixed part of the frame: meta bar, project sidebar, details sidebar, main area, options sidebar, status bar. The names are `CLAUDE.md`'s and are used exactly, in identifiers and CSS classes too. |
| workbench | The regions together. A capability a frontend claims (4.1). |

`layout.ts` has a class `Workspace` today, the arranger of the main area. It
is renamed `MainArea`, so the word has one meaning.

## 4. Projects

### 4.1 The model

```python
ed.workspaces  # every project, in sidebar order
ed.workspaces.add(path)  # make a directory a project
ed.workspaces.remove(ws)
ed.workspaces.of(buffer)  # the project a buffer belongs to
frame.workspace  # the project this frame is showing
frame.switch(ws)
```

A `Workspace` has an id, a name (the directory's name unless renamed), a
root directory, and for each frame an arrangement.

- **Where a buffer belongs.** A buffer visiting a file belongs to the
  project whose root is the nearest ancestor of the file. A file under no
  project's root, and a buffer with no file, belong to the project that was
  current when they were opened: opening `~/.zshrc` while working in a
  project does not take the user out of it. Buffers the editor writes
  itself (`*messages*`, `*help*`, and the rest named like that) belong to
  none and can be shown in any.
- **Opening a file that is in another project** switches to that project
  and shows it there. A buffer is only ever shown in its own project.
- **The default project.** A built-in project is always there and always
  first. Its directory is `~/.rig`, and that is what it is called.
  Buffers that belong to no other project are in it (section 4.5).
- **Membership follows the file.** Saving a buffer under a new name moves
  it to the project its new place is in. Adding a project whose root
  contains files that are already open moves those buffers into it.
- **Nested roots.** The nearest root wins, as with project settings
  (EXTENSIONS 8.1). A project's settings file and a project in this sense
  are found independently: one is a file in a directory, the other is a
  directory the user added.

### 4.2 Switching

`frame.switch(ws)`:

1. Stores the frame's window tree, panels, focused view and main window as
   the old project's arrangement for this frame.
2. Loads the new project's arrangement for this frame; if it has none, a
   single window on the project's most recent buffer, or an empty one.
3. Sends the frontend everything again (`full_sync`, ENGINE 4.6).

Consequences:

- Views of a project that is not showing stay alive. Their selections
  follow edits, as any view's do, so a buffer shared between two projects'
  arrangements (an editor buffer such as `*messages*`) is safe.
- Unsaved buffers of a project that is not showing stay open, stay unsaved,
  and stay in the recovery journal (ENGINE 11.1).
- A command running in one project that switches away keeps its pinned view
  and buffer (ENGINE 7.7); only what the frame shows changes.
- Prompts do not survive a switch: an open prompt is cancelled first.
- Timers, tasks and processes belong to the editor, not to a project, and
  carry on.

### 4.3 What narrows to the project

- `buffers.switch` offers the current project's buffers and the editor's
  own. With a prefix argument it offers every buffer; choosing one from
  another project switches to that project.
- Tabs (section 7) list only buffers of the window's project.
- `files.find` starts in the project's root, not the engine's working
  directory.
- `shell_command` runs in the project's root when the buffer has no file.
- `build.run` runs in the project's root, and each project has a build
  buffer and a last command line of its own (`doc/ENGINE.md` 11.4).

### 4.4 Commands

| Command | Does |
|---|---|
| `project.add` | Ask for a directory and make it a project; switch to it. |
| `project.switch` | Ask for a project by name, with completion. |
| `project.next`, `project.previous` | Step through the project sidebar. |
| `project.rename` | Change the name shown. |
| `project.remove` | Take a project out of the list. Refused while it has unsaved buffers (W13). Its buffers are killed; its files are not touched. |

### 4.5 The meta project and the application's settings

Decided by the user, 2026-11-28.

- **The default project** (`ed.workspaces.meta` in code) is always in the
  list, always first, not to be renamed, moved or removed. In every other
  way it is a project like any other. Its directory is `~/.rig`, and
  it is called by that: `~/.rig` is its name in the project sidebar.
  The directory is made when the engine starts. (`RIG_META_DIR` puts
  it elsewhere, which is how tests keep out of the real one.)
- **What is in it:** a file opened while it is the project showing, and
  not under another project's directory; any file under `~/.rig`; and,
  in the project sidebar, the editor's own buffers (`*scratch*`,
  `*messages*`, help), which are listed under it while they hold
  something or are on show (doc/CONSISTENCY.md stage 3). Those still
  belong to no project in the sense that matters when one is shown: it is
  shown in whatever project the frame is in, with no switch. The
  conversation of a session with an agent has a name in stars too, but it
  is the project's that the session works for (`Workspaces.assign`): it is
  listed under that project and is one of its tabs. It is never what a
  window falls back to when its buffer goes (`Workspaces.showable`),
  because to show it would be to say that it was seen.
- **The application's settings** are `~/.rig/settings.toml`: options
  for everything, as data, in the form of a project's settings file. Its
  `[options]` table gives each option its global value; a
  `[mode.NAME.options]` table gives values to every buffer in that mode.
  It is the user's own file, so it may set any option, and one not
  declared yet (an extension's) is kept for when it is.
- **Nothing about the project makes those settings global.** The file is
  the application's settings because of where it is; it comes to hand
  because that place is the meta project's directory, where the file tree
  shows it. `settings.open_file` visits it, making it if need be;
  `settings.open` shows the settings editor over it and a project's
  (`doc/SETTINGS.md`).
- **Order.** The file is read before the user's code, so `init.py` has
  the last word over it. A project's own `.rig/settings.toml` still
  comes first for that project's buffers, over both.
- **Saving the file applies it.** A value it set and no longer gives is
  unset again, unless something else has set it since. A file that cannot
  be read changes nothing and says why.
- **Only this file is in `~/.rig` so far.** `init.py`, extensions, the
  session and the journal are where they were (DISTRIBUTION 5).

## 5. The workbench

### 5.1 Regions

```
+-----------------------------------------------------------------------+
| meta bar                                                              |
+----------+----------+--------------------------------------+----------+
|          | files    |  tab  tab  tab                       |          |
|          | files    |  tab  tab  tab                       |          |
| project  +----------+                                      | options  |
| sidebar  | git      |             main area                | sidebar  |
|          +----------+                                      |          |
|          | pull     |                                      |          |
|          | requests +--------------------------------------+          |
|          +----------+  bottom panel                        |          |
|          | Linear   |                                      |          |
+----------+----------+--------------------------------------+----------+
| status bar                                                            |
+-----------------------------------------------------------------------+
```

- The main area is what the frame is today: the window tree and the panels
  docked around it (ENGINE 8.5). A panel docked at the bottom is under the
  main area only, between the sidebars (W14).
- Each sidebar has a width, kept in ems, and can be hidden. Dragging its
  inner edge resizes it. Hidden sidebars give their space to the main area.
- The engine holds which regions are shown and how wide, per frame, so that
  a command or a key can toggle one: `view.toggle_project_sidebar`,
  `view.toggle_details_sidebar`, `view.toggle_options_sidebar`,
  `view.toggle_bottom_panel`. The frontend reports a drag.

### 5.2 Meta bar

- On macOS it is the window's title bar: the native bar is hidden, the
  traffic lights sit inset at its left, and the bar drags the window. On
  other platforms it is a strip under the native frame.
- Centre: a field with a magnifier and "Search everything". Clicking it, or `s-p`, opens
  the search of everything (`apropos.search`, `doc/SEARCH.md`). `s-P` and
  `M-x` open the command palette (`execute_command`), which the field
  opened before ALG-19.
- Right: a toggle button for each sidebar and for the bottom panel, lit
  when the region is shown.

### 5.3 Project sidebar

- One row for each project: its name, and a dot when it has unsaved
  buffers. The current one is marked. The default project, `~/.rig`, is
  first. The others follow in the order of their names, whatever their
  case: `endures`, `pnp`, `Rig`. A project that is added or renamed takes
  its place by its name. The owner asked for this on 2026-12-14: "projects
  in the project side bar should always be listed alphabetically, except
  for the ~/.rig project, which should always be at the top of the list".
- At the right of a row is the number of the project's sessions with agents
  that wait for the user (`doc/SUPERVISION.md`, section 8). A session waits
  when it is blocked or finished, so the number is how many of the
  project's sessions are in the queue. A project with none shows nothing.
  The number is bold and in the face `agent-asking`. A number above 99 is
  drawn as "99+", and its tooltip gives the exact number.
- Click switches. A "+" at the bottom opens the system's directory dialog
  and runs `project.add`. A row's context menu has Rename, Remove, and
  Reveal in the file manager.
- Rows are not dragged to another place, and there is no `project.move`:
  the order is the names'. Until 2026-12-14 a row could be dragged to
  reorder the list.

### 5.4 Details sidebar: files

- A tree of the project's root, read a directory at a time as it is
  expanded. Which directories are expanded is remembered for each project.
- Directories first, then files, by name. Names matched by `.gitignore` are
  shown dimmed; `.git` is not shown.
- A file takes the colour of its git state (modified, untracked, staged,
  conflicted), and a directory that of the most pressing state inside it.
- Each row has an icon for what it is, between the twist and the name
  (ALG-11; `frontend/src/renderer/icons.ts`). Which is decided by the name
  alone, in the frontend: the whole name first (`Dockerfile`, `.gitignore`,
  `package-lock.json`), then its ending. A file of a language has that
  language's letters in a colour of its own (`py`, `ts`, `rs`); other files
  have a small picture (an image, a sound, a film, an archive, settings, a
  lock, a shell, a table, a database); a folder is a folder, open or shut;
  what is not known is a blank page. The icons are drawn in the frontend,
  each a few strokes, and none is taken from an icon set. An icon keeps its
  own colour whatever the git state, which colours the name.
- Click opens the file in the focused window. Up, down, left, right, Return
  and typing a name's first letters work when the tree has the keyboard,
  which `view.focus_files` (`s-E`) gives it and Escape takes away.
- Context menu: New File, New Folder, Rename, Delete, Copy Path, Reveal.
  On a file also Select for Compare and, once a file is selected, Compare
  with Selected (section 8.2).
  Delete moves to the system trash where there is one and asks first.
- The tree is read again after a save, a file action, a git action, when
  the window regains focus, and by a refresh button. Nothing watches the
  disk for the tree. The files that buffers visit are polled every two
  seconds and at those same moments (ENGINE 11.2).

### 5.5 Details sidebar: git

The panel is laid out as Magit's status buffer is: lines of text in
sections that fold, with colour saying what each piece of a line is. It
replaced a panel in the style of VS Code (ALG-13).

- Shown when the project's root is in a git repository; otherwise it says
  so and offers nothing.
- **The sections**, in this order. A section with nothing in it is not
  shown, and a heading carries a count where the section is a list.

  | Section | A line of it |
  |---|---|
  | The header | `Head:` the branch and the subject of the commit it is at. `Merge:` the upstream branch and the subject of its commit, when the branch has an upstream. |
  | Merge conflicts | the state and the path |
  | Untracked files | the path |
  | Unstaged changes | the state (`modified`, `deleted`, ...) and the path |
  | Staged changes | the state and the path |
  | Stashes | `stash@{0}` and what it was called |
  | Unpulled from *upstream* | the short hash and the subject |
  | Unpushed to *upstream* | the short hash and the subject |
  | Recent commits | the short hash, the refs at that commit, the subject |

- **Refs** stand before a commit's subject: local branches, then remote
  branches, then tags. The current branch has a box around it. A remote
  branch that the remote's `HEAD` points at is in italics.
- **The files of a section are a tree**, as the file tree is
  (doc/CONSISTENCY.md stage 5): a line for each directory, with ▸ or ▾,
  before what is in it, and at each level the directories before the
  files. A file under a directory is its name, indented. `TAB`, `RET` or a
  click on a directory's line folds it; `s`, `u` and `k` do nothing there.
  A directory's fold is kept by the frontend for the session; the engine
  keeps the sections' folds alone. The head line's branch is "⎇ main".
- **A line is never wrapped.** Text that does not fit is cut at the edge of
  the panel. A file's or a directory's name is cut in its middle, so that
  its end shows.
- **Folding.** Each heading has a twist at its left. A click on the heading,
  or `TAB` with the keyboard on any line of the section, folds and unfolds
  it. Which sections are folded is kept for each project, and for the next
  time the editor starts, as the file tree's open folders are.
- **Colours** come from named faces, so a theme sets them: `git-heading`,
  `git-hash`, `git-branch-local`, `git-branch-remote`, `git-branch-current`,
  `git-tag`.
- **The keyboard.** `view.focus_git` (`C-c g g`) gives the panel the
  keyboard, as does a click in it; `Escape` gives it back to the text.
  While the panel has it, these keys are the panel's:

  | Key | Does |
  |---|---|
  | `n`, `p`, the arrows | move to the next or previous line |
  | `TAB` | fold or unfold the section |
  | `s` | stage the file at point; on the heading of Untracked or Unstaged, all of that section |
  | `u` | unstage the file at point; on the heading of Staged, all of it |
  | `S`, `U` | stage everything; unstage everything |
  | `k` | discard the changes to the file at point, after asking |
  | `c` | commit what is staged |
  | `g` | ask git again |
  | `RET` | show what is at point: a file's diff (section 8), a file with conflicts at its first conflict (section 8.6), a commit, a stash |

  Each key that changes anything runs a command that can also be run by
  name. Moving and folding are the panel's own, as they are in the file
  tree.
- **The mouse.** A click on a file opens its diff; on a commit or a stash,
  shows it. When the pointer is on a file's line, buttons to stage or
  unstage it and to discard it appear at the right; a heading has one for
  the whole section.
- **Committing.** There is no message box in the panel. `c`, or the Commit
  button beside the panel's heading, runs `git.commit`, which asks for the
  message in a prompt of several lines.
- **Showing a commit.** `git.show_commit` puts the commit's message and its
  diff, as `git show` writes them, in a read-only buffer in the main area.
- The option `git_recent_commits` (10) is how many recent commits are
  listed.
- Read again at the same moments as the file tree.

Section 5.5.1 adds staging by hunk, marks in the gutter, branches, remotes,
stashes, the log and blame (ALG-37).

Left for later: Magit's menus of keys; an askpass helper that asks for a
password in a prompt; rebasing, cherry-picking and merging; the resolving of
conflicts (ALG-40).

#### 5.5.1 Hunks, branches, remotes, stashes, log and blame (ALG-37)

The work has seven stages, in the order of use. Each stage can be merged
alone.

**Decisions taken before the code**

- **A name given to git cannot be an option.** A branch's name is refused
  when it starts with `-`, and git checks it as `refs/heads/NAME` with
  `git check-ref-format`. A remote is chosen from the remotes that
  `git remote` lists, and a name that is not in that list is refused. A
  stash is `stash@{n}` and a commit is a hash, as `git.show_commit` already
  requires. A path always comes after `--`.
- **Git never waits for a password.** Every git process has
  `GIT_TERMINAL_PROMPT=0`, no input, and a session of its own with no
  terminal, so neither git nor `ssh` can ask on a terminal. A credential
  helper, an agent for `ssh`, and a `GIT_ASKPASS` or `SSH_ASKPASS` program
  that the user has set all work as they do elsewhere. When none of them
  answers, git fails and its message is in the output. An askpass helper
  that opens a prompt in the editor is left for later.
- **Blame is drawn as virtual text** before each line (`before_text`), in a
  read-only buffer that holds the file's text. A gutter column for marks is
  one cell wide in the protocol, and blame needs about thirty cells. Virtual
  text needs no change to the protocol and is drawn by both frontends.
- **The panel gets single keys and no menus.** `b`, `f`, `F`, `P`, `l` and
  `z` each run the one command that is used most. The other commands are
  run by name. Magit's menus can be added later without changing these
  keys.
- **The gutter marks are computed off the main thread.** The buffer's text
  is compared with the index's version in a worker thread, 0.3 seconds
  after the last edit, as `rig/disk.py` compares texts. The index's version
  is read from git once for each time that the files are said to have
  changed. A buffer of more than 40,000 lines gets no marks.

**Stage 1: staging by hunk**

- `TAB` on a file's line under Unstaged changes or Staged changes unfolds
  the file to its hunks, and `TAB` again folds it. `TAB` on a hunk folds
  its file. On every other line `TAB` folds the section, as before.
- A hunk is drawn as its heading (`@@ -2,7 +2,7 @@` and the function that
  git names) with its lines under it, the added and removed lines in
  colour. The point moves from hunk to hunk, not from line to line.
- `s` on a hunk stages it, `u` unstages it, and `k` discards it after
  asking. `RET` opens the file's diff.
- The frontend sends `ui.git_unfolded` with the files that are unfolded,
  and the engine answers with the repository again, where the row of each
  such file has `hunks` (section 6). The engine keeps the unfolded files
  for the session. A file that has no changes left is folded by the engine.
- `git.stage_hunk`, `git.unstage_hunk` and `git.discard_hunk` take a path
  and the ranges of a hunk, which is how the panel runs them. With no
  argument they act on the hunk at the cursor: in the file's buffer, or on
  either side of its diff. A buffer with unsaved changes is refused,
  because git counts the lines of the file.
- The patch is git's own diff of the file, cut down to the file's header
  and the one hunk, and given to `git apply --cached` (staging),
  `git apply --cached --reverse` (unstaging) or `git apply --reverse`
  (discarding). The hunk's line numbers are correct without a change: the
  other hunks are either on both sides of what the patch is applied to, or
  on neither. The diff is read and written byte for byte, so a file that is
  not UTF-8 can be staged by hunk.
- A hunk here is git's hunk, with three lines of context. Two changes that
  are closer than seven lines are one hunk, and they are staged together.

**Stage 2: marks in the gutter**

- Every buffer that visits a file which git tracks gets a gutter column
  named `changes`, after the line numbers. A line that was added or changed
  since the index has a bar in it, and the line that follows removed lines
  has a short mark. The faces are those of a diff's marks: `added`,
  `warning` and `error`.
- The marks are spans with a `gutter` property in the layer `git`.
- `git.next_change` and `git.previous_change` move between the marked
  blocks when no diff is on show.
- The option `git_gutter` (on) turns the marks off.

**Stage 3: branches**

- `git.switch_branch` offers the local branches and then the remote ones.
  A remote branch with no local branch of its name gets one that tracks it.
- `git.create_branch` asks for a name, makes the branch at `HEAD` and
  switches to it. `git.delete_branch` deletes a branch that is merged, and
  asks before it deletes one that is not.
- Git decides whether a switch is safe. When git refuses, because a file's
  changes would be overwritten, its message is shown and nothing is done.
  After a switch the buffers are read again by `rig/disk.py`. A buffer with
  unsaved changes is kept as it is, with the warning that `disk.py` gives
  for a file that changed on the disk.

**Stage 4: remotes**

- `git.fetch`, `git.pull` and `git.push` each run git as a task. The status
  bar shows the task, and the output goes to the buffer `*git*` in the
  bottom panel. The panel is shown when git fails.
- `git.push` on a branch with no upstream asks whether to push to a remote
  and set it as the upstream. With more than one remote it asks which.
- `git.push_force` is a separate command. It asks first, and it uses
  `--force-with-lease`.

**Stage 5: stashes**

- `git.stash` asks for a message, which may be empty, and stashes the
  changes. `git.stash_pop`, `git.stash_apply` and `git.stash_drop` take
  `stash@{n}`, and the newest stash when none is given. Dropping asks
  first.
- On the panel `z` runs `git.stash`. On a stash's line `a` applies it, `A`
  pops it and `k` drops it.

**Stage 6: log**

- `git.log` shows the history of the current branch, and `git.log_file`
  the history of a file, in a read-only buffer with one line for each
  commit: the short hash, the date, the author, the refs and the subject.
- `RET` on a line runs `git.show_commit` for that commit. The option
  `git_log_commits` (500) is how many commits are listed.

**Stage 7: blame**

- `git.blame` shows the file in a read-only buffer named `*blame PATH*`,
  with the short hash, the author and the date before each line. They come
  from `git blame --porcelain`. A line that follows a line of the same
  commit shows the hash only as blank space of the same width.
- `RET` on a line shows that line's commit.

**The panel's new keys**

| Key | Does |
|---|---|
| `TAB` | on a file: unfold it to its hunks, or fold it; on a hunk: fold its file |
| `s`, `u`, `k` | on a hunk: stage, unstage, or discard that hunk |
| `b` | switch branch |
| `f`, `F`, `P` | fetch; pull; push |
| `l` | show the log |
| `z` | stash the changes |
| `a`, `A` | on a stash: apply it; pop it |
| `k` | on a stash: drop it, after asking |

#### 5.5.2 Pull requests (ALG-221)

A pane of the details sidebar, below the git panel and above the Linear
panel (5.8), lists the open pull requests of the project's repository on GitHub. It is the first part
of Rig that uses the network and an account.

**Decisions taken by the owner, 2026-12-14**

| # | Decision |
|---|---|
| PR1 | A line shows the pull request's number, its title, and whether it is a draft. The checks, the reviews and the rig review's score are not shown. |
| PR2 | A click on a line, or `RET`, opens the pull request's page on GitHub in the browser. |
| PR3 | Rig reads GitHub with the `gh` program and the user's own sign-in. Rig keeps no token. |
| PR4 | The three panes of the details sidebar share its height, and the lines between them can be dragged. The pane of pull requests folds to its heading. The heights and the fold are kept for each project. |
| PR5 | GitHub is the only host. A remote on another host is treated as no remote. |
| PR6 | Every open pull request of the repository is listed, and not only the user's own. The pull request of the branch that is checked out is marked. |
| PR7 | The list is read in the background, at the moments in "When it is read" below, and by a refresh button. |

PR5 to PR7 were proposed in the ticket and taken as proposed.

- **When it is shown.** The pane is shown when the project is in a git
  repository with a remote on `github.com`. That remote is `origin` if
  `origin` is on GitHub, and otherwise the first remote by name that is.
  Without such a remote the pane is not drawn at all, and the file tree
  and the git panel share the height. A pane that only said "this remote is
  not on GitHub" would take room for good to say what Rig cannot do.
- **A line** is the number, then the word `draft` for a draft, then the
  title. The number and `draft` are in `dim`, because they are secondary to
  the title (C5), and a draft is told by a word, not by a colour (C2). The
  title is cut at its end, and the tooltip gives the whole of it (T6). The
  lines are in GitHub's order, newest first, and at most 100 are listed.
- **The current pull request** is the one whose head is the branch that is
  checked out, in the same repository, so not a fork's branch of the same
  name. Its line is the list's current row (`list-selected`, C3), as the
  current project is in the project sidebar, and has `aria-current`.
- **The heading** is "Pull requests", with the twist of X2 at its left and
  the count after it. A refresh button at its right runs `pulls.refresh`.
  A click on the heading or its twist folds and unfolds the pane.
- **A message takes the place of the list** when there is no list to show.
  The engine makes each message (W1):

  | When | The message |
  |---|---|
  | GitHub has not answered yet | Asking GitHub |
  | There are none | No open pull requests |
  | `gh` is not found | Install gh, GitHub's command line tool, to list pull requests |
  | `gh` is not signed in | Sign in with gh auth login in a terminal, then refresh |
  | Anything else went wrong | GitHub did not answer: and the last line that `gh` wrote |

  The refresh button is the way to try again (F3).
- **The keyboard.** `view.focus_pulls` (`C-c g r`) gives the pane the
  keyboard, as does a click in it, and `Escape` gives it back. While the
  pane has it, the arrows, `n` and `p` move between the lines, `Home` and
  `End` go to the first and the last, `RET` opens the pull request, `g`
  reads the list again and `TAB` folds the pane. Moving and folding are the
  pane's own, as they are in the git panel.
- **The commands.** `pulls.open` opens a pull request's page in the
  browser: the one with the number that it is given, or else the one of
  the branch that is checked out. `pulls.refresh` reads the list again.
- **When it is read.** The list is read with `gh pr list` in a task, and the
  engine never waits for it. It is read when the pane is first shown for a
  project, by the refresh button and `g`, and after a push that succeeds.
  It is also read again at the moments when the file tree is (5.4), if the
  last read is a minute old or more: after a save, after a file or git
  command, and when the window gets the focus back. Nothing is read while
  the details sidebar is hidden or the pane is folded (L3). `gh` is given 30
  seconds.
- **Finding `gh`.** The engine looks for `gh` on its `PATH`, and then in
  `/opt/homebrew/bin` and `/usr/local/bin`, because an app that is started
  from the Finder does not get the `PATH` of the user's shell.
- **The heights.** The panes have shares of the height, the same for each
  at first: thirds, or quarters when the Linear panel is shown too. Dragging
  the line between two panes moves height from one to the other, and no
  pane is made lower than three lines. A folded pane, and one that is not
  shown, is its heading alone or nothing, and the others share the rest by
  their shares. The
  shares are kept for each project, as the git panel's folds are, and for
  the next time the editor starts (section 9).
- **The terminal frontend** has no sidebars and shows nothing of this
  (PL2). `pulls.open` works there too, by name.

### 5.6 Options sidebar

The options sidebar holds the outline (ALG-38): the symbols of the buffer in
the focused window, as a tree. Under it is the panel of background tasks
(ALG-227, `doc/ACP.md` 32.4), while an agent's session is alive, and at the
bottom the connections panel (ALG-226), which comes after the outline below.
It is hidden by default.

- The symbols are those of `buf.syntax.symbols()` (ENGINE 5.9): the
  functions, classes and types of code, and the headings of a document. A
  row shows a symbol's name with a small letter for its kind, and is
  indented under its parent.
- The row of the symbol that holds the cursor is marked, and is kept in
  view. It is the innermost symbol whose lines hold the cursor's line.
- A click on a row, or `RET` on it, puts the cursor on the symbol's name,
  leaves an entry in the window's jump list, and gives the keyboard back to
  the window.
- A row with rows under it has a twist. A click on the twist, or `<left>`
  and `<right>` on the row, folds and unfolds it in the outline. This is the
  outline's own folding and not the text's. The frontend keeps it for each
  buffer, by name, for the 64 buffers outlined last: a buffer that is
  outlined again, as when a conversation is gone back to from another, has
  the same rows folded. It is not kept in the session.
- The outline follows the focused window. While a prompt has the keyboard it
  stays with the window that last had it, as the right-hand end of the
  status bar does.
- The symbols are read when the outline first shows a buffer, and again 0.3
  seconds after the last edit. Between the two, the marked row can be a line
  or two out of place.
- A buffer with no symbols gets the heading and the words "No symbols".
- The heading has a twist at its left, ▾ while the outline is shown and ▸
  while it is folded under the heading, as a row that folds has (INTERFACE
  X2). A click on the heading, or `view.toggle_outline`, folds and unfolds
  it. The heading stays, and so does the context panel above it. Folded,
  the outline is not worked out, as when the sidebar is hidden (INTERFACE
  L3). The engine keeps the fold for each frame, as `outline_folded` of the
  options sidebar's region, and for the next time the editor starts, as it
  keeps which regions are shown (INTERFACE L7). `view.toggle_outline` with
  the sidebar hidden shows the sidebar and the outline in it, and
  `view.focus_outline` unfolds the outline too.
- A button at the right of the heading folds every row at the top of the
  outline that has rows under it, so that only those rows are shown: the
  turns of a conversation, without their tool calls. Once they are all
  folded, the button unfolds them. Its icon is the file tree's "Close every
  folder" box with a bar, and a box with a cross once it unfolds, and its
  tooltip is "Fold every row" or "Unfold every row". The folds of rows
  further down are kept both ways. Which rows are folded is the frontend's
  own, as above, so the button runs `view.fold_outline_rows`, which shows
  the outline and tells the frontend with `ui.fold_outline_rows` (section
  6). Where no row has rows under it, the button is disabled, and its
  tooltip says "No row has rows under it" (INTERFACE X4). While the outline
  is folded, the button is hidden. The owner asked for both on 2026-12-14:
  "there should be an arrow to toggle visibility of the entire OUTLINE
  panel, and to hide subchildren (i.e. toggle collapse of all top-level
  conversations)".
- `view.focus_outline` (`C-c f s`) shows the sidebar and gives the keyboard
  to the outline, where `<up>` and `<down>` move, `RET` jumps and `<escape>`
  goes back to the text. `view.toggle_options_sidebar` shows and hides the
  sidebar as before.

The outline is drawn by the frontend from an event (section 6), as the file
tree and the git panel are, and is not a buffer in a panel. A tree of rows
to click and fold is a widget. The terminal frontend has no sidebars: there
the same symbols are listed by `symbol.search` (`doc/SEARCH.md` 4).

Nothing is worked out for the outline while the options sidebar is hidden.

#### Background tasks (ALG-227)

Under the outline, the panel of background tasks lists what the agents'
commands still run, in every project, with the CPU, the memory and the time
of each, a bar where Rig can tell how far a task has come, and a button
that stops it. `doc/ACP.md` section 32 designs it. It is shown while any
session is alive or a task that Rig has seen still runs, and is as tall as
its rows, up to a third of the sidebar. The processes are read every two
seconds while a session is alive, whether or not the sidebar is shown,
because the time left is guessed from how long each command took before
(ACP BT3), and a run that is not seen is not counted.

#### The connections panel (ALG-226)

At the bottom of the options sidebar, under the outline, the connections
panel lists what the agents of the current project are connected to: each
agent's sign-in, and its MCP servers. The owner decided these on 2026-12-14:

- "API connections" means the agent's sign-in only, and not Rig's own
  connections to services such as GitHub and Linear.
- The panel lists the servers of every session of the project, and not only
  those of the conversation on show.
- Rig reads the agent's servers from the agent's settings files. It
  therefore shows what is configured, and not what has connected.
- A server's row shows its name, where it is configured, its state, and how
  many tools it gives.

So the options sidebar holds something of the project, where INTERFACE L1
keeps it for the focused buffer. L1 records the exception.

- The panel has a group for each agent that has a session in the current
  project, in the order of each agent's oldest session. The group's heading
  is the agent's name. With no session, the panel says "No conversation
  with an agent in this project" (INTERFACE X5).
- The first row of a group is the agent's sign-in, in the words of the
  conversation's header (`login.billing`): "Signed in: …", "Not signed in",
  "Billed through …", or "Sign-in not reported" when the agent has not said.
  No key is ever shown.
- After it comes a row for each MCP server, with a dot in the colour of its
  state, its name, and a line that gives its source, its state in words
  (INTERFACE C2), and its tools where Rig knows how many there are.

| Source | Where the server is configured | Agent |
|---|---|---|
| Rig | Rig's own server of buffer tools (doc/ACP.md 28). | Every agent. |
| project | `.mcp.json` at the project's root; `.codex/config.toml` there. | Claude; Codex. |
| local | The project's entry in `~/.claude.json`. | Claude. |
| user | `mcpServers` in `~/.claude.json`; `[mcp_servers]` in `~/.codex/config.toml`. | Claude; Codex. |

| State | Face | Means |
|---|---|---|
| connected | `added` | Rig's server: an agent of the group asked it for its tools (doc/ACP.md 28.6). |
| starting | `dim` | Rig's server: passed to the agent, which has not asked for its tools yet. |
| failed | `error` | The agent said that the server did not start. |
| needs sign-in | `warning` | The agent said that the server needs to be authenticated. |
| configured | `dim` | In a settings file. Rig cannot tell whether it connected, because ACP does not say. |
| off | `dim` | Turned off in its settings file, or `agent_buffer_tools` is off for Rig's. |

- The agent says that a server failed or needs sign-in in a notice (ACP's
  `notice` update), whose title names the server: `MCP server "rig" failed
  to start`. `claude-agent-acp` sends one only for the servers that Rig
  passes, so in practice only Rig's own server can be failed. For the other
  servers, the panel says only what the settings files say.
- Rig's server is connected if any session of the group has its tools,
  failed if none has them and one failed, and starting otherwise. Its tools
  are counted, and no other server's are, because Rig does not know them.
- Rig reads only a server's name and whether it is turned off. It never
  reads the command, the address, the environment or the headers into a
  row, because they can hold a token.
- A server that is in none of these files is not listed. That includes the
  connectors of claude.ai, which are kept by Anthropic and not in a file,
  and the servers of plugins.
- A click on a server that failed, or that needs sign-in, says in a message
  what the agent said of it. Other rows take no click.
- `agent.connections` lists every row: in a menu of lines in the Electron
  frontend, and as a message in the terminal frontend, which has no
  sidebars (INTERFACE P2, PL2). Given a server's name, it says that row
  alone, which is what a click runs.
- The settings files are read at most once in 5 seconds, and only while the
  sidebar is shown (INTERFACE L3). A change to one of them shows within
  that time.
- The panel is as tall as its rows, up to a third of the sidebar, and
  scrolls beyond that. It stays at the bottom while the outline is folded.

### 5.7 Status bar

One strip across the bottom of the frame.

| Left | Middle | Right |
|---|---|---|
| project name; branch with ahead and behind; running tasks with their progress | the latest message; keys typed so far | line and column; selection count; mode; what the mode adds (`Mode.status`: the kernel of a notebook); the tree-sitter icon, for code; encoding; line ending |

- The right-hand part describes the focused window. The same facts stay in
  that window's modeline (W4): the modeline is what tells two windows apart
  when both are in view.
- The message strip under the main area today goes: its text is the middle
  of the status bar. Warnings and errors still raise a toast.
- Clicking the branch focuses the git panel; clicking the position runs
  `goto_line`; clicking the mode runs a prompt to choose one.
- The tree-sitter icon follows the mode when the buffer is of source code
  (its mode is a `ProgMode`, or names a grammar). It is a small parse tree:
  in colour while the buffer is read from a tree-sitter parse tree, and
  greyed while it is read from the mode's syntax table. Clicking it runs
  `syntax.toggle_tree_sitter`, which changes which for that buffer. Its
  tooltip says why a tree is off. Where the mode names no grammar there is
  nothing to turn on: it is greyed and is not a button.

### 5.8 Details sidebar: Linear (ALG-222)

The Linear panel lists the open tickets of the project's Linear team, each
with its state, below the git panel. It is shown only for a project that
names a team (W20).

- **The connection** is made by two settings in the project's
  `.rig/settings.toml`, and by the key in the user's own settings:

  ```toml
  [options]
  linear_team = "ALG"     # the team's key or its name
  linear_project = "rig"  # optional: one Linear project of the team
  ```

  `linear_team` and `linear_project` are options that a project may set.
  Set in the user's own file, they apply to every project that does not
  set them. `linear_api_key` is the user's personal API key. A project's
  file may not set it (W21). When it is empty, the engine uses the
  variable `LINEAR_API_KEY` of its own environment. The settings view
  draws the key's field as a field of a password, and the help of an
  option does not show its value.
- **What is listed** is every ticket of the team (or of the Linear
  project, when `linear_project` is set) whose state is not of the type
  completed or canceled, whoever it is assigned to (W22). At most 250
  tickets are read. When there are more, the panel says that the first
  250 are listed.
- **The sections** are the states, one section for each state that has a
  ticket in it. They are in the order of the work: the states of the type
  started (In Progress, In Review), then unstarted (Todo), then backlog,
  then triage. States of one type are in Linear's own order. A heading is
  the state's name and the number of its tickets, as the git panel's
  headings are (W23).
- **A ticket's line** is its identifier, its title, and its priority at
  the right. The identifier is in `dim`, because it is secondary to the
  title (C5). The priority is the word that Linear uses ("Urgent",
  "High", "Medium", "Low"), and a ticket without a priority has none.
  "Urgent" is in the face `warning`, because such a ticket needs
  attention soon (C4); the word itself tells it apart without the colour
  (C2). The other priorities are in `dim`. Within a section, the tickets
  are in the order of their priority, urgent first and those without one
  last, and then by their number, newest first. The tooltip of a line
  gives the whole title, the state, the priority and the assignee.
- **A line is never wrapped.** A title that does not fit is cut at its
  end, and the priority stays at the right.
- **Folding.** A click on a heading, or `TAB` on any line of its section,
  folds it, as in the git panel. Which sections are folded is kept by the
  frontend for each project for the session.
- **The keyboard.** `view.focus_linear` gives the panel the keyboard, as
  does a click in it. It has no key by default. `Escape` gives the keyboard
  back to the text. While the panel has it, these keys are the panel's:

  | Key | Does |
  |---|---|
  | `n`, `p`, `<up>`, `<down>` | move to the next or previous line |
  | `<home>`, `<end>` | move to the first or last line |
  | `<right>`, `<left>` | on a heading, unfold or fold its section; `<left>` on a ticket goes to its heading (X3) |
  | `TAB` | fold or unfold the section |
  | `RET` | open the ticket in the browser; on a heading, fold or unfold it |
  | `g` | read the tickets again |

- **Opening a ticket.** `linear.open` takes a ticket's identifier and
  opens the ticket's page in the browser, as `browse_url` opens a link
  (W24). A click on a line runs it.
- **Reading.** The engine asks Linear's GraphQL API
  (`https://api.linear.app/graphql`) for the tickets, in a thread, so that
  nothing waits for the network (W25). It asks again every
  `linear_refresh_minutes` (5) while a frame shows the project, when a
  frame changes to the project and its list is older than that, when the
  team, the Linear project or the key changes, and when `linear.refresh`
  runs: the refresh button beside the pane's heading, or `g`. While a read
  is under way, the list that is there stays, and the refresh button is
  disabled with the tooltip "Reading the tickets".
- **What the panel says instead of tickets.** Each says what to do, with a
  button where there is one (F3):

  | When | The panel says | Button |
  |---|---|---|
  | No key is set | "No Linear API key. Set one in your user settings." | Open settings, which opens the settings view at `linear_api_key` |
  | The first read is under way | "Reading the tickets…" | |
  | Linear refused the key | "Linear refused the API key. Set another in your user settings." | Open settings |
  | Linear could not be reached, or gave an error | "Linear could not be reached: *what was said*." The old list stays under it, if there is one. | Try again (`linear.refresh`) |
  | The team is not found | "Linear has no team called *ALG*." | Open settings, at `linear_team` |
  | No ticket is open | "No open tickets." | |

- **The key is kept to the engine.** It is sent to Linear in the header
  `Authorization` and nowhere else. It is not written to the log or in a
  message, and an error from Linear is shown without the request.
- **The terminal frontend** has no panel (PL2). `linear.open` and
  `linear.refresh` work in it as commands.

Left for later: starting work on a ticket from the panel, as `/linear`
does (a worktree and a session with an agent); a ticket's branch, pull
request (ALG-221) or session on its line; folding the whole pane under its
heading; keeping the folds for the next time that the editor starts.

## 6. Protocol

A frontend that draws the workbench claims the capability `workbench` when
it attaches. Everything below is sent only to a frontend that claimed it
(STABILITY 5.1), so the terminal frontend sees none of it.

Engine to frontend, in `redraw`:

| Event | Meaning |
|---|---|
| `["regions", {name: {"shown": bool, "width": ems}}]` | Which regions are shown: `meta`, `project`, `details`, `options`, `status`, and `bottom` for the bottom panel. The sidebars have a width. `options` also has `outline_folded`, whether the outline is folded under its heading (5.6). |
| `["workspaces", [{"id", "name", "root", "current", "unsaved", "waiting", "folders", "git_folded", "pulls_folded", "details_split"}]]` | The project list, in order. `waiting` is how many of the project's sessions with agents wait for the user (5.3). It was added without a new protocol version (STABILITY 5.2), so a frontend takes a project that has no `waiting` as one with none. `folders` is the directories open in the project's file tree, as a frontend last reported them: a frontend that has not shown the project yet opens those. `git_folded` is the sections folded in its git panel, kept in the same way. `pulls_folded` is whether its pane of pull requests is folded, and `details_split` is the shares of the details sidebar's height that its four panes have, files first, then git, the pull requests and Linear (5.5.2). Both were added without a new protocol version: a frontend takes a project without them as unfolded, with equal shares. `buffers` is the project's rows of buffers, each `{"name", "modified", "active", "path", "git", "kind"}`, where `kind` is `agent` for the conversation of a session with an agent, which the sidebar shows in the accent's colour. |
| `["status", left, right]` | The status bar's items at each end: `{"text", "command", "title"}`, the last two optional. Clicking an item with a `command` runs it. An item may also have `icon`, the name of a picture to draw in place of the text (`tree-sitter` is the only one), and with it `on`: in colour if true, greyed if not. A frontend that draws no pictures shows the text. An item may have `face`, the name of a face for its text where that is not the status bar's own (`agent-unguarded`, doc/ACP.md 11.3). The engine may keep `args` in an item, which it passes to the item's command. The middle of the bar is the `message` events there have always been. |
| `["git", {"top", "branch", "head", "upstream", "ahead", "behind", "staged", "changes", "untracked", "conflicted", "head_subject", "upstream_subject", "recent", "stashes", "unpulled", "unpushed"} or null]` | The repository the current project is in; `null` when it is in none, or git has not answered yet. Each of the first four lists is of `{"path", "state"}`, the path from the repository's `top`; a state is `modified`, `added`, `deleted`, `renamed`, `copied`, `untracked` or `conflicted`. `recent`, `unpulled` and `unpushed` are lists of commits, newest first: `{"hash", "subject", "refs"}`, where `hash` is abbreviated and each of `refs` is `{"name", "kind"}` with a kind of `current`, `local`, `remote`, `remote-head` or `tag`. `stashes` is a list of `{"ref", "subject"}`. |
| `["pulls", {"repository", "pulls", "message"} or null]` | The pane of pull requests of the current project (5.5.2); `null` when the pane is not shown, because the project has no remote on GitHub. `repository` is `owner/name`. `pulls` is a list of `{"number", "title", "draft", "url", "current"}`, newest first, where `current` marks the pull request of the branch that is checked out. `message` is what the pane shows in place of the list, or `null`. |
| `["linear", {"team", "reading", "hint", "action", "groups", "more"} or null]` | The Linear panel of the current project (5.8); `null` when the project names no Linear team, and the panel is not shown. `reading` is true while the tickets are read. `hint` is what the panel says, or null: in place of the tickets when `groups` is empty, and above them when a read failed and the old list stays. `action` is the button under the hint, `{"label", "command", "args"}`, or null. `groups` is a list of `{"name", "type", "tickets"}`, one for each state, in order; each ticket is `{"id", "title", "priority", "priority_label", "state", "assignee"}`, where `id` is the identifier (`ALG-222`), `priority` is 0 (none) to 4 (low), `priority_label` is Linear's word for it and `assignee` may be null. A ticket has no address: `linear.open` takes its `id`. `more` is true when there were more open tickets than the 250 listed. |
| `["files_changed", workspace]` | Listings the frontend holds for this project may be out of date: ask again. |
| `["outline", {"view", "name", "symbols"} or null]` | The outline of the options sidebar (5.6). `view` is the window that is outlined and `name` its buffer's name. `symbols` is a list of `[name, kind, depth, first, last]` in the order of the text, where `depth` is 0 for a symbol with no parent, and `first` and `last` are the lines of the whole symbol. `null` while the options sidebar is hidden or the outline is folded under its heading. Sent again when the window, the buffer or the symbols change. The frontend marks the row that holds the cursor itself: it has the cursor's line from `selections`, so that moving the cursor sends nothing more. |
| `["context", {"title", "used", "size", "parts", "cost"} or null]` | The context panel at the top of the options sidebar (`doc/ACP.md` 30.5): how full the context of the conversation in the described window is. `null` while the options sidebar is hidden, and for a buffer that is not a conversation. Sent again when the figures change. |
| `["background", {"heading", "count", "gpu", "gpu_title", "groups", "empty"} or null]` | The panel of background tasks under the outline (`doc/ACP.md` 32.4 and 32.7): each task of each agent, grouped by session, with its figures and its bar. `null` while the options sidebar is hidden, and while no session is alive and no task is followed. Sent again when a sample changes it, at most every two seconds. |
| `["connections", {"groups": [{"title", "rows": [{"name", "state", "detail", "title", "command", "args"}]}], "empty"} or null]` | The connections panel at the bottom of the options sidebar (5.6). `state` is one of `signed-in`, `signed-out`, `unknown`, `connected`, `starting`, `failed`, `needs-auth`, `configured` and `off`, and gives only the dot's colour: the words are in `name` and `detail`. `title` is the row's tooltip. A row that takes a click has `command` and `args`, which the frontend runs with `engine.call`. `empty` is what the panel says when there is no group. `null` while the options sidebar is hidden. Sent again when a row changes. |

Two notifications outside `redraw`. `ui.focus("files")` asks the frontend
to give the keyboard to its file tree, `ui.focus("git")` to its git panel,
`ui.focus("pulls")` to its pane of pull requests, `ui.focus("outline")` to
its outline, and `ui.focus("linear")` to its Linear panel (5.8).
`ui.fold_outline_rows()` asks it
to fold the rows at the top of its outline, or to unfold them if they are
all folded (5.6).

`win_info` gains `tabs`: `[{"title", "modified", "active", "path"}]`, the last
only for a buffer with a file (section 7). It is absent when the `tabs`
option is off.

Frontend to engine:

| Method | Kind | Purpose |
|---|---|---|
| `files.list(workspace, directory)` | request | The entries of a directory, given relative to the project's root (`""` is the root): `[{"name", "kind", "git", "ignored"}]`. `kind` is `directory` or `file`; `git` is `conflicted`, `modified`, `staged`, `untracked` or null. |
| `ui.region(name, shown, width)` | notification | The user hid, showed or resized a region. Either of the last two may be `null` for "as it is". |
| `ui.status(side, index)` | notification | The user clicked an item of the status bar. The engine runs the command it put there, in the view the bar describes; the frontend names no command. |
| `ui.folders(workspace, open)` | notification | The directories now open in a project's file tree, each from its root. The engine keeps them for the session and does nothing else with them. |
| `ui.git_folded(workspace, sections)` | notification | The sections now folded in a project's git panel, by name. The engine keeps them for the session, as it keeps the folders. |
| `ui.git_unfolded(workspace, files)` | notification | The files now unfolded to their hunks in a project's git panel, each `[section, path]` with a section of `changes` or `staged`. The engine sends `git` again, and the row of each such file has `hunks`: a list of `{"ranges", "context", "lines", "more"}`. `ranges` is the hunk's heading up to the second `@@` and is the hunk's name. `context` is what git wrote after it. `lines` is the hunk's lines, each with the character that git put first, and `more` is how many lines were left out of a hunk of more than 400. |
| `ui.pulls_folded(workspace, folded)` | notification | The user folded or unfolded a project's pane of pull requests. The engine keeps it for the session. |
| `ui.details_split(workspace, shares)` | notification | The user dragged a line between the panes of a project's details sidebar. `shares` is four numbers, files first, then git, the pull requests and Linear. The engine keeps them for the session. |
| `ui.outline(index, name)` | notification | The user chose a row of the outline. The engine goes to the symbol at `index` of the outline that it last sent; the frontend names no position. `name` is what the row reads. If the text has changed since the outline was sent, the engine reads the symbols again and goes to the nearest one of that name. |
| `ui.tab(view, action, index, to)` | notification | `activate`, `close`, or `move` (to the place `to`) the tab at `index` of the window `view`. |
| `engine.call(command, args)` | request | Everything else: `project.switch`, `git.stage`, `files.rename` and the rest are commands. |

The protocol version does not change: all of this belongs to a new
capability.

## 7. Editor tabs

Changed by the user on 2026-11-28: tabs were each window's own history of
what it had shown (W5); they were then the project's open buffers, the same
in every window.

Changed by the user on 2026-12-12, for a buffer that is a tab in more than
one window: "closing the tab anywhere closes the tabs for that buffer in
all windows. I don't want this. just close the tab view in the window that
was clicked".

Changed by the user on 2026-12-14 (ALG-218): "tabs are being duplicated in
windows when they should only be present in one". A buffer is a tab of the
windows that showed it, not of every window of the project. The user chose
these answers to the ticket's questions:

- A buffer that is opened is a tab of the window that has the keyboard.
- A buffer that is a tab of one window and is then shown in another is a
  tab of both.
- A window that is split off another has one tab: the buffer it shows.
- When the last window that has a buffer's tab closes it, the buffer is
  closed, as before.

The rules:

- A window's tabs are the buffers of its project that were shown in it and
  have not been closed in it since, in an order of its own. A window shows
  one of its tabs. Showing a buffer in a window makes it a tab of that
  window, the last, if it was not one already: whether it is opened, chosen
  from a row in the project sidebar, or shown by a program.
- Every open buffer of the project is a tab of at least one window. One
  that no window has as a tab, such as one opened by a program and shown
  nowhere, or a tab of a window that was closed, is given to the window
  with the keyboard.
- The project sidebar lists all of the project's open buffers, in the
  order they were opened in, whichever windows have them as tabs.
- The default project's list has the editor's own buffers too (scratch,
  messages, help), each while it holds something or is on show. A row and
  a tab say a buffer's `tab_title` where it has one (a conversation's
  session title), and its name is the tooltip. In another project's window, one of those is a tab only
  while that window shows it, and comes last.
- A tab is moved with `tabs.move_left`, `tabs.move_right`, or by dragging
  it. A move is of that window's order alone: the other windows and the
  project sidebar keep theirs.
- `tabs.close` (`s-w`, or the close button of a tab) closes the tab in the
  window where it was closed. When another window of the frame has the
  buffer as a tab, the buffer stays open, and is still that window's tab
  and a row in the sidebar. When no other window has it, the buffer is
  closed; one with changes that are not saved is asked about first.
- A window that is split off another shows the same buffer, which is then
  a tab of both, and has no other tab.
- After a tab is closed, the window shows the tab to the left. When it was the
  window's last tab and there are other windows, the window is closed and
  the rest share the main area evenly (`Frame.balance`, `balance_windows`,
  `C-x +`). The only window is never closed: with nothing left to show, it
  shows the scratch buffer, as any other window that showed the tab does.
- `tabs.close_others` closes the rest, `tabs.close_left` and
  `tabs.close_right` those to one side of a tab, `tabs.close_saved` those
  with nothing to save, and `tabs.close_all` every one (ALG-229). Each
  closes a tab as `tabs.close` does, from this window alone when another
  has it, but asks nothing: a tab with unsaved changes is kept, and the
  message says how many were. Pinned tabs and the editor's own buffers are
  kept too. A window that `tabs.close_all` leaves with none of the user's
  tabs is closed, as one is when its last tab closes.
- `tabs.toggle_pin` pins a tab, or unpins it (ALG-229). Pinned tabs come
  first, in the order they were pinned; one that is unpinned goes first
  among the rest. A pin is the project's, as the order is: its other
  windows and the project sidebar follow. A pinned tab moves only among the
  pinned, and the others only after them. `tabs.close` still closes a
  pinned tab. Pins are not kept from one session to the next, and neither
  is the order.
- `tabs.next`, `tabs.previous` (`s-}`, `s-{`).
- A buffer made for a moment's use (a side of a diff) is not listed: it is
  a tab of the window showing it and nowhere else.
- Panels keep their own tab strips (ENGINE 8.5), unchanged.
- In Electron: a strip above each window. A tab has its name, a dot when
  modified, and a close button; a middle click closes; tabs drag to reorder
  within their strip. A pinned tab has a pin in place of the close button,
  and a click on the pin unpins it.
- A right click on a tab shows its context menu (ALG-229), which has the
  items of VS Code's: Close, Close Others, Close to the Left, Close to the
  Right, Close Saved and Close All; Copy Path and Copy Relative Path for a
  file; and Pin or Unpin. The engine makes it (`tabs.menu`, sent with
  `ui.context_menu`): each item is one of the commands above, with its key
  beside it, and one that has nothing to act on, such as Close to the Left
  on the first tab, is greyed. Reveal in File Manager and VS Code's
  splitting items are not in it.

## 8. Diffs and conflicts

### 8.1 The view

A diff is two windows side by side, the old text at the left and the new
text at the right. Every comparison uses this one view.

- Lines that differ are marked with a face on each side: removed, added,
  changed. The marks are recomputed when the buffer of either side changes.
- Scrolling either side reveals the matching line on the other.
- Closing either window ends the diff and removes the marks.
- A frame shows one diff at a time. A new diff takes the place of the last.

### 8.2 What can be compared

| Command | Left | Right |
|---|---|---|
| `git.diff(path)` | The version in the index, in a read-only buffer. | The file's own buffer. |
| `git.diff(path, staged)` | The version in `HEAD`, read-only. | The version in the index, read-only. |
| `diff.files(a, b)` | The buffer that visits file `a`. | The buffer that visits file `b`. |
| `diff.buffers(a, b)` | Buffer `a`. | Buffer `b`. |
| `diff.with_file()` | The buffer's file as it is on the disk, read-only. | The buffer, which shows what is unsaved. |

`git.diff` is also what a click in the git panel runs. `diff.files` and
`diff.buffers` ask for the two names in the prompt when they are not given.
A side that is a real buffer can be edited as ever, so both sides of
`diff.files` and `diff.buffers` can be edited. A buffer cannot be compared
with itself.

The context menu of the file tree has "Select for Compare" on a file. Once
a file is selected, the menu of any other file has "Compare with Selected",
which runs `diff.files` with the selected file at the left.

### 8.3 Moving between changes and moving them across

These commands work in whichever side has the keyboard. When neither side
has it, they work in the right side.

| Command | Key | Does |
|---|---|---|
| `diff.next_change` | `C-c = n`, `C-c g n` | Goes to the next block where the sides differ. |
| `diff.previous_change` | `C-c = p`, `C-c g p` | Goes to the previous block. |
| `diff.take` | `C-c = t` | Replaces the block at the cursor with the other side's lines. |
| `diff.give` | `C-c = g` | Replaces the other side's block with this side's lines. |
| `diff.close` | `C-c = q`, `C-c g q` | Ends the diff and closes the left window. |

`git.next_change`, `git.previous_change` and `git.close_diff` remain as
aliases of the three commands that were renamed.

The block at the cursor is the changed block that holds the cursor's line.
A block that has no lines on this side lies between two lines, and the
cursor is at it when it is on the line that follows, which is where
`diff.next_change` puts it.

`diff.take` and `diff.give` each make one edit, so each is one undo step in
the buffer that they change. For `diff.give` that buffer is the other
side's, and `undo` is run in that window. A side that is read-only refuses
the change with a message. The marks are recomputed at once.

`diff.take` is offered in `git.diff` (W18). With the cursor in the file's
window it replaces the block with git's lines, which reverts one block of
changes, and `undo` brings them back. `diff.give` is refused there, because
git's side is read-only. Staging by block is a different thing and belongs
to ALG-37.

### 8.4 Changes inside a line

In a changed block, the characters that differ have a stronger face than
the rest of the line: `diff-changed-text`, over the row's `diff-changed`.

The two texts of the block are cut into words, runs of blanks and single
other characters, and these pieces are compared. Where a run of pieces was
replaced by another, the characters that begin and end both runs alike are
left out, so that `count_a` against `count_b` marks the last letter only.
Nothing inside the lines is marked when less than a third of the block is
the same on both sides, because the two are then different texts and marks
all over them would say nothing. A block of more than 200 lines or 20,000
characters is not looked into. Neither is a block whose pieces repeat so
much that matching them would hold the editor up, such as one word a
thousand times over, and one comparison has a limit for all its blocks
together.

### 8.5 Ignoring blanks

The option `diff_ignore_whitespace` (off) makes two lines the same when
they differ only in their spaces and tabs: in how a line is indented, in
blanks at its end, or in how many blanks stand between its words. Lines
that are the same in this way are not a block, so `diff.take` does not
copy them. Changing the option compares again in every diff on show.

### 8.6 Conflicts

A file that git could not merge has both versions in it, between markers:

```
<<<<<<< HEAD
ours
||||||| base
what both began from (written when merge.conflictStyle is diff3)
=======
theirs
>>>>>>> other
```

Conflicts are resolved in that one buffer, as in Emacs's `smerge-mode`
(W17). The minor mode `conflict` is turned on when a file with a whole
conflict in it is visited or read again, and `conflict_mode` turns it on
and off by hand.

- **Finding them.** A marker is a line that begins with exactly seven of
  its character, followed by a space or by the end of the line. A conflict
  is `<<<<<<<`, an optional `|||||||`, `=======` and `>>>>>>>`, in that
  order. The base part may hold whole conflicts of its own, which git
  writes when the two sides have more than one common ancestor. They are
  part of the base and are not conflicts to resolve. A `<<<<<<<` that is
  followed by another before its `=======` is taken for text, and the later
  one begins the conflict. A conflict with no end is not one.
- **Faces.** The lines of our side have the face `conflict-ours`, the
  lines of their side `conflict-theirs`, the base `conflict-base`, and the
  marker lines `conflict-marker`. They are found again after a pause in
  typing.
- **Commands**, with their keys while the mode is on:

  | Command | Key | Does |
  |---|---|---|
  | `conflict.next` | `C-c ^ n` | Goes to the next conflict. |
  | `conflict.previous` | `C-c ^ p` | Goes to the previous conflict. |
  | `conflict.keep_ours` | `C-c ^ o` | Keeps the lines above `=======` (or above `\|\|\|\|\|\|\|`). |
  | `conflict.keep_theirs` | `C-c ^ t` | Keeps the lines below `=======`. |
  | `conflict.keep_both` | `C-c ^ a` | Keeps ours, then theirs. |
  | `conflict.keep_base` | `C-c ^ b` | Keeps the base, if the conflict shows it. |

  A `keep` command works on the conflict that holds the cursor, replaces
  the whole of it, markers included, with the lines kept, and is one undo
  step.
- **How many remain.** The status bar has an item with the count ("2
  conflicts"), and a click on it goes to the next one. A modeline shows the
  count after the mode's name.
- **When none remain**, a message says so and names the key that stages
  the file: `git.stage` saves nothing, so the buffer is saved first. The
  mode stays on until then, so that `undo` brings a conflict back with its
  faces, and it is turned off when the buffer is saved with no conflict in
  it.
- **From the git panel.** `RET` or a click on a file under "Merge
  conflicts" runs `conflict.visit`, which visits the file and puts the
  cursor at its first conflict.

### 8.7 Not in this change

- **Level rows (W11).** The two sides are still not kept level row for row.
  Lines wrap to different heights and one side has lines that the other
  lacks, so level rows need filler rows that the `lines` event cannot
  describe. ALG-38 (folding) changes the same thing from the other
  direction: there a row stands for lines that are not shown, and here a
  row would stand for no line. Both change how rows map to lines for line
  numbers, vertical motion and `layout.move`, so the two are to be designed
  as one change to the event, in ALG-38, and filler is not built before it.
- A merge view of three panes, comparing directories, and applying a patch
  file.

## 9. Session restore

- `session.json` in the data directory (DISTRIBUTION 5) holds: the
  projects in order; for each, the files open with their cursor positions,
  and each frame's arrangement (window tree with ratios, tabs and which is
  active, panels); the regions' state; which project was current.
- It is written a moment after any of that changes, and when the engine
  stops, by the pattern of the recovery journal: decided on the owner
  thread, written in a worker thread, replaced whole.
- At startup it is read before any frontend is served. Projects and buffers
  are made then; an arrangement is applied to the first frame that attaches
  (and the second to the second, for as many as there were).
- A file that has gone is left out, with one message naming them all.
- It holds no text. Unsaved text is the journal's, and `recover` still
  offers it; the two do not depend on each other.
- The `session_restore` option, on by default, turns reading it off.
  `--safe` does not: a session is data, not code.
- Editor buffers and buffers with no file are not restored.
- For each project it also holds the folders open in its file tree, the
  sections folded in its git panel, and whether its pane of pull requests
  is folded and the shares of the details sidebar's height (5.5.2).

## 10. Implementation stages

Each is one branch and one pull request, and ends in something usable.

**W-1: projects in the engine.** `Workspace`, membership, arrangements,
`frame.switch`, the commands of 4.4, the narrowing of 4.3. *Runnable:* in
the terminal frontend, add two directories as projects, open files and
split windows in each, and switch back and forth.

**W-2: the frame.** The capability, `regions`, `workspaces` and `status`;
in Electron the six regions, the meta bar, the status bar, the toggles, and
the project sidebar working. The other sidebars are empty. *Runnable:*
click between projects in the Electron window.

**W-3: editor tabs.** Section 7.

**W-4: the file tree.** `files.list`, the file commands, the tree widget.

**W-5: git.** The status model, the panel, stage, unstage, discard and
commit, and the diff view.

**W-6: session restore.** Section 9.

## 11. Verification

- **Projects:** switching swaps the window tree and the buffers offered,
  and back again with every cursor where it was; an unsaved buffer in a
  project that is not showing is still journalled; save-as moves a buffer
  between projects; a nested root wins.
- **Tabs:** open, close, reorder, split; closing the last; killing a buffer
  shown in two windows.
- **Files:** `files.list` and each file command against a temporary
  directory, including names that are not valid Unicode and a directory
  that cannot be read.
- **Git:** against a repository made with real `git` in a temporary
  directory: status in each state, stage, unstage, discard, commit; the
  lines a diff marks are the lines `git diff` reports.
- **Session:** an engine writes one, a second engine restores it; a deleted
  file is skipped; a session file that is damaged is ignored with a message.
- **Electron** (`npm run smoke`, with real keys and clicks, and pictures
  saved and looked at): the regions where `CLAUDE.md` puts them; each
  sidebar toggles and resizes; a click on a project switches the main
  area; the tree expands and opens a file; staging moves a row, and a
  commit clears the panel; a diff shows two windows; tabs close and
  reorder; after the engine is restarted the projects, tabs and splits are
  back.
- **Standing:** the whole suite, strict type checking, the manifest, Gate
  D, the latency benchmark, and the renderer budgets of FRONTEND 11 with
  the workbench on screen.
- **Not verifiable without the user:** how it looks and feels in a visible
  window.

## 12. Risks

| Risk | Consequence | Mitigation |
|---|---|---|
| A second kind of interface beside buffers (W1) | Sidebars are not scriptable as buffers are, and the terminal frontend has none | Every action is a command (W2); the terminal gets them through prompts. |
| Git on a large repository | `git status` takes seconds; the panel lags | It runs as a background task, never on the lane; a refresh under way is not started twice. |
| Nothing watches the disk | The tree and the git panel are stale after work in a terminal | Refreshed on focus, which is when the user comes back from one. Open files are polled and read again (ENGINE 11.2). |
| A full sync on every switch | A visible flash on a large layout | Measured in W-2; if it shows, only what differs is sent. |
| The session file and the journal disagree | A restored buffer and a recovered one for the same file | Recovering replaces the text of the buffer that is already visiting the file, which is what `recover` does today. |

## 13. As built

### W-1: projects in the engine

Built as sections 4.1 to 4.4 describe, with these details.

- **Where things are.** `rig/workspace.py` has `Workspace`,
  `Workspaces` (`ed.workspaces`) and the hooks `workspace_changed` and
  `workspaces_changed`. `Frame.workspace` and `Frame.switch` are in
  `rig/window.py`. The commands are in `rig/std/projects.py`.
- **Keys.** `C-c p p` switches, `C-c p a` adds, `C-c p n` and `C-c p b` go
  to the next and the previous. `C-x p` was taken by panels.
- **`ed.show` is where a buffer is kept to its own project.** Showing a
  buffer as a document switches the frame to the buffer's project first.
  Opening a file, choosing a buffer, following a link in a traceback and
  recovering unsaved text all go through it, so all of them behave alike.
  Showing a buffer in a panel (help, messages, output) does not switch.
- **A frame's table of views holds only the project on show.** The views
  of a project that is put away are kept with its arrangement and are not
  sent to the frontend. They stay attached to their buffers, so their
  cursors follow edits made meanwhile.
- **Killing a buffer** that a put-away window shows gives that window
  another buffer of its own project, or a scratch buffer; a put-away panel
  tab that shows it is closed. Both are what happens to one on screen.
- **Saving a buffer into another project** takes it out of the windows of
  the project it has left, and a frame that was working in it follows it
  to its new project.
- **A command that switches projects keeps its pinned view and buffer**
  (ENGINE 7.7): a view put away with its project still counts as the
  frame's (`Frame.owns`).
- **Unsaved means any modified buffer of the project,** with a file or
  without, for the purpose of W13.
- **A frame that goes** takes its arrangements with it.
- **Names are kept distinct:** a second project whose directory has the
  same name is called `name (2)`.
- **`project.switch` lists the projects in the sidebar's order** until
  something is typed, and then by how well they match.
- **Not in W-1:** nothing of a project is remembered across a restart
  (that is W-6), and the frame's title does not name the project (W-2).
- **Verified:** 19 tests through the reference frontend, which lays out as
  the terminal frontend does: the list; membership, with nested roots and
  save-as; each project's windows, cursors and panels coming back; unsaved
  work in a project that is not showing; prompts; killing and removing; two
  frames with a project and a layout each. It was not run by hand in a real
  terminal.

### W-2: the frame

Built as sections 5.1 to 5.3, 5.6 and 5.7 describe, with these differences.

- **Where things are.** Engine: `rig/workbench.py` (what the frontend
  is told), `rig/std/workbench.py` (the toggles). Electron:
  `frontend/src/renderer/workbench.ts`.
- **The meta bar and the status bar can be hidden too,** not only the
  sidebars: `view.toggle_meta_bar`, `view.toggle_status_bar`. With the
  status bar hidden its strip is still there for messages, as the message
  strip was. `view.toggle_workbench` hides everything around the main
  area, or brings the default back.
- **The `workbench` option** says whether a new window starts with the
  regions shown. It is on by default.
- **Status items are objects, not runs,** and the middle of the bar is not
  in the `status` event: it is the message and the pending keys, which
  arrive as they always have (section 6 is corrected).
- **Clicks are notifications.** A click on a project or a toggle sends
  `engine.call` without waiting for an answer, since a command that asks
  the user something does not answer until they have. A click on a status
  item sends `ui.status`.
- **The right-hand end of the status bar is about the view with the
  keyboard,** a panel's tab included; while a prompt has the keyboard, about
  the window that last had it. A click on an item there gives up any open
  prompt, gives that view the keyboard, and runs the command in it.
- **A click on the frame gives the browser's focus back to the text,** so
  that an input method goes on working.
- **Keys.** `s-b` toggles the details sidebar and `s-P` opens the command
  palette.
- **Colours** are three new faces, `metabar`, `sidebar` and `statusbar`,
  in both themes.
- **The details and options sidebars are empty.** The details sidebar has
  its two halves and their headings.
- **Ahead and behind** are not in the status bar yet: they need git, which
  is W-5. The branch is there.
- **A fault this exposed, now fixed.** A geometry request that needed lines
  the page did not hold asked for them and waited. Any update that arrived
  meanwhile caused a render, which reported the real viewport again, and
  the engine then did not send the lines. Updates were rare before the
  status bar; with it they are not. A view now reports no viewport of its
  own while such a request is waiting.
- **Verified:** 8 engine tests through the reference frontend claiming the
  capability; 10 checks in `npm run smoke` with real clicks and keys in the
  Electron window (where each region is, switching by a click, the unsaved
  mark, toggles by key and by button, resizing by dragging an edge, the
  palette field and a status item running their commands, both themes,
  labels). Pictures of the page in both themes were saved and looked at.
- **Not verified:** the system dialog for adding a project, the context
  menu on a project and dragging a project to reorder it are written and
  were not exercised: the smoke test cannot drive native dialogs and menus.
  The title-bar arrangement on macOS (hidden title bar, the window's
  buttons inset) was not seen in a visible window; off screen there are no
  such buttons. Nothing was tried on Linux or Windows.

### W-3: editor tabs

Built as section 7 describes, with these details.

- **Where things are.** Engine: `Window.tabs`, `Window.move_tab` and
  `Window.close_tab` in `rig/window.py`; the commands in
  `rig/std/tabs.py`; `ui.tab` in `rig/rpc/ui.py`. Electron: the
  strip is drawn by `MainArea` in `frontend/src/renderer/layout.ts`.
- **Commands and keys.** `tabs.next` (`s-}`, `C-x t n`), `tabs.previous`
  (`s-{`, `C-x t p`), `tabs.close` (`s-w`, `C-x t k`), `tabs.move_left` and
  `tabs.move_right` (`C-x t <left>`, `C-x t <right>`), `tabs.close_others`.
  There is no single `tabs.move`. They work in every frontend: the terminal
  draws no strip, but its windows have tabs all the same.
- **The untouched scratch buffer is a stand-in.** A window that has nothing
  but the empty, unmodified `*scratch*` gives that tab up to the first
  buffer shown in it, so a new window or project does not start with a
  scratch tab beside the first file. Once typed in, it is a tab like any
  other.
- **Closing the last tab of the only window** shows `*scratch*`. If that
  is the tab being closed, nothing happens and a message says so.
- **A buffer that goes loses its tab everywhere:** killed by the command or
  by a program, in windows on screen and in the layouts of projects put
  away. A window that was showing it shows the tab to its left. The same
  when a buffer is saved into another project, or a new project takes in
  files that were open.
- **The `tabs` option** (on by default) says whether the strips are drawn;
  `view.toggle_tabs` flips it. With it off `win_info` carries no `tabs`.
- **A tab also carries `path`** when its buffer has a file, shown when the
  pointer rests on it.
- **In the strip,** a tab shows a dot in place of its close button while
  its buffer is unsaved, and the button when the pointer is over it. More
  tabs than fit can be scrolled along, and the one showing is kept in
  sight. A click on a tab gives its window the keyboard.
- **The frontend names a tab by its place** in the strip it was last sent.
  A click that crosses with a change to the strip can therefore act on the
  wrong tab; nothing guards against that yet.
- **Verified:** 11 engine tests through the reference frontend (order,
  the stand-in, stepping, moving, closing, splits, killing, `ui.tab`, the
  capability and the option, projects, save-as); 6 checks in `npm run
  smoke` with real clicks and keys in the Electron window (the strip and
  where it is, a click, the unsaved mark, dragging to reorder, the close
  button, a middle click, `s-w`, a strip per window, hiding). A picture of
  the strip was saved and looked at.
- **Not verified:** the strip with more tabs than fit, and the look in a
  visible window. Nothing was tried on Linux or Windows, where `s-w` and
  the others need the Super key.

### W-4: the file tree

Built as section 5.4 describes, with these details.

- **Where things are.** Engine: `rig/filetree.py` (listings, and
  saying when they are stale), `rig/git.py` (what git says has
  changed), `rig/trash.py`, the commands in `rig/std/filetree.py`,
  `files.list` in `rig/rpc/ui.py`. Electron:
  `frontend/src/renderer/filetree.ts`.
- **Commands.** `files.new_file`, `files.new_folder`, `files.rename`,
  `files.delete`, `files.copy_path`, `files.refresh`, `view.focus_files`.
  Each takes the path it is about, which is how the tree runs them; run by
  name they are about the buffer's file or the directory it is in. Names
  are asked for in the prompt area, not typed into the tree.
- **Renaming** takes along the buffers visiting the file, or files under a
  directory: they keep their text, unsaved changes included, and take the
  new name. **Deleting** kills the buffers visiting what went, but keeps
  any with unsaved changes.
- **The trash** is `~/.Trash` on macOS and the freedesktop.org home trash
  elsewhere on POSIX. A file trashed on macOS this way has no "Put Back" in
  the Finder. Windows has no trash that can be reached without its shell:
  there the question is "Delete ... for good?".
- **Git state** comes from `git status --porcelain=v2`, run once for each
  time the listings are said to be stale and shared by every directory
  asked for. Staged and untracked files share one colour (a new face,
  `added`); a directory shows a dot in the colour of the most pressing
  state inside it.
- **Only a project's own directories can be listed:** a path with `..` in
  it, or an absolute one, is refused. Links are followed.
- **A directory is cut short at 5000 entries,** and nothing says so.
- **A click never gives the tree the keyboard:** it opens the file or the
  folder and the text keeps it, as with every other click on the frame.
  `view.focus_files` (`s-E`) gives the tree the keyboard; Escape, Return
  on a file, any key with a modifier, or a press of the mouse gives it
  back. While the tree has it the engine is not told of bare keys.
- **Which folders are open** is kept by the frontend for each project,
  for as long as the window lives, and reported to the engine, which
  keeps it for the session (W-6).
- **Stale** is said after a save, after a file command, when the window
  gets the keyboard back, and by `files.refresh`. Not after a shell
  command, nor a git one: there are none of those yet (W-5).
- **Double-click to keep a tab** is not built: there are no preview tabs.
- **Verified:** 12 engine tests (the order of a listing, what may be
  listed, git state against a real repository made with `git`, a project
  below the top of its repository, reading git's output, when stale is
  said, each command against a temporary directory and a trash of the
  test's own); 6 checks in `npm run smoke` (the tree and where it is,
  reading again, colours, a click on a folder and on a file, the keyboard
  in the tree with the engine hearing none of it, a tree for each
  project, the new-file button). A picture was saved and looked at.
- **Not verified:** the context menu, which is native and cannot be driven
  off screen; the real trash on any system (the tests use a directory of
  their own); the look in a visible window; anything on Linux or Windows.

### W-5: git

Built as sections 5.5 and 8 describe, with these details.

- **Where things are.** Engine: `rig/git.py` (reading `git status`,
  running git), `rig/diff.py` (the two sides of a diff), the commands
  in `rig/std/git.py`; `rig/filetree.py` asks git and keeps the
  answer for the tree and the panel both. Electron:
  `frontend/src/renderer/gitpanel.ts`.
- **Commands and keys.** `git.stage` (`C-c g s`), `git.unstage`
  (`C-c g u`), `git.stage_all`, `git.unstage_all`, `git.discard`,
  `git.commit` (`C-c g c`), `git.refresh`, `git.diff` (`C-c g d`),
  `git.next_change` (`C-c g n`), `git.previous_change` (`C-c g p`),
  `git.close_diff` (`C-c g q`). Run by name they are about the buffer's
  file. They work in every frontend. ALG-40 renamed the last three to
  `diff.next_change`, `diff.previous_change` and `diff.close`.
- **The panel is about the whole repository** the project's root is in,
  not only the part under the root, since a commit is of everything
  staged. Paths are from the repository's top.
- **One `git status` serves the tree and the panel.** It is run in the
  background whenever the file listings are said to be stale, and the
  frontend is sent the answer when it differs. Until git has answered, the
  panel is told `null`, as for no repository.
- **A fourth group, Merge Conflicts,** is shown above Staged when there
  are any. A click on one opens the file; staging it marks it resolved.
- **Discarding** a file git knows runs `git checkout -- path`, and a
  buffer visiting it takes the file's text, its unsaved changes going
  too. A file git has never seen goes to the trash, as `files.delete`
  sends it.
- **Committing** runs `git commit -F -` with the message. Git is never
  let ask a question: one it would ask (a passphrase, an editor) is a
  failure, and what it said is the message shown. Nothing is pushed or
  pulled; there are no commands for that.
- **The message** is asked for in a prompt of several lines, by
  `git.commit` however it is run. (The panel had a message box of its own
  until it was laid out as Magit's is; see W-5b.)
- **The diff.** The file stays in the window it was shown in, which keeps
  its tabs, and the old version gets a window of its own at its left,
  holding a read-only buffer (`*name (staged)*`, `*name (last commit)*`)
  in the file's mode. One diff at a time in a frame: another takes its
  place. `git.close_diff` removes the old side's window.
- **Marks** are a face for the whole row (`diff-added`, `diff-removed`,
  `diff-changed`), which is a new line attribute, `face`, that a frontend
  may ignore; and a sign in the `signs` gutter column where one is shown.
  They are worked out again 0.3 s after the last edit. Two sides of more
  than 40,000 lines together are not compared.
- **A changed block is marked whole:** which words within a line differ
  is not shown. ALG-40 shows them (section 8.4).
- **Scrolling** one side brings the other to the matching line at its
  top. A side that has just been brought along is not taken to be the
  user scrolling for 0.3 s.
- **The diff ends** when either window is closed or shows another buffer.
  That is noticed after the next command, so a tab closed with the mouse
  ends it only once a key is pressed.
- **Ahead and behind** are beside the branch in the status bar. In the
  panel they are the counts of the unpushed and unpulled commits.
- **A file that was deleted** has no diff: there is no file to put at the
  right.
- **Verified:** 13 engine tests, every repository made with real git: what
  the panel is told (staged, changed, deleted, untracked, a merge
  conflict, ahead of an upstream), each command, a commit's message and
  contents read back with `git log` and `git show`, the diff's marks
  against the hunks `git diff -U0` reports, stepping, scrolling, the
  staged diff, and what ends one. 5 checks in `npm run smoke` with real
  clicks and keys: the panel's lists, a row's stage and unstage buttons, a
  click opening the diff with its rows coloured, the two sides keeping
  together, typing a message and committing. Pictures were saved and
  looked at.
- **Not verified:** the discard button and the stage-all buttons in the
  Electron window (their commands are tested in the engine); a commit
  that needs signing, or hooks; very large repositories; the look in a
  visible window; anything on Linux or Windows.

### W-5b: the git panel in Magit's style (ALG-13)

Built as section 5.5 describes, with these details.

- **Where things are.** Engine: `git.details` in `rig/git.py` asks for
  the log and the stashes, and `rig/filetree.py` calls it after each
  `git status`. Electron: `frontend/src/renderer/gitlines.ts` works out the
  lines and what a key does on each, with no page under it, and
  `gitpanel.ts` draws them.
- **Git is asked more.** Besides `git status`: the recent commits, the
  remotes' `HEAD`s, the stashes, the head commit, and, when the branch has
  an upstream, the upstream's commit and the commits on one side and not
  the other. They run together, in the background. At most 100 unpulled
  commits, 100 unpushed and 100 stashes are listed.
- **The header's twist folds the `Merge:` line away**, which is all the
  header has beside `Head:`. With HEAD detached, `Head:` shows the
  abbreviated hash in place of a branch.
- **"Nothing has changed."** stands under the header when no file has.
- **An untracked file's line is its path alone**, in the colour of new
  files: the section says what it is.
- **A click gives the panel the keyboard and acts**, so after a click on a
  file its diff is open and `n` moves to the next line of the panel. A
  press of the mouse outside the panel, a key with Control, Meta or Alt,
  or `Escape` gives the keyboard back.
- **While the engine is asking** (whether to discard, for a commit's
  message) the keys are the answer's, and the panel has the keyboard again
  when the prompt has gone.
- **The point keeps its place.** When the line it was on goes, because
  its file was staged, it is on the line now at that place.
- **A shown commit** is in a buffer named `*commit <hash>*`, read-only, in
  the mode a `.diff` file has. Showing it again reuses the buffer. Text
  beyond 2,000,000 characters is left out, and said to be.
- **`git.show_commit` takes a hash or `stash@{n}` and nothing else.** A
  branch name is refused: what is given is passed to git, and must not be
  able to be an option.
- **The branch in the status bar** runs `view.focus_git` when clicked.
- **The terminal frontend** has no git panel, as before. The new commands
  work in it, and `git.show_commit` asks for the hash.
- **Verified:** 9 engine tests more, every repository made with real git:
  reading a log's refs, the recent commits with a branch and a tag at
  them, the option, unpulled and unpushed commits and a stash against a
  clone, a repository with no commit, showing a commit and a stash, what
  `git.show_commit` refuses, the folds kept, the key that gives the panel
  the keyboard. 11 tests of the lines and the keys' actions. In `npm run
  smoke`, with real keys and clicks: the sections and the header, a row's
  buttons, moving, staging, unstaging and folding by key with the engine
  hearing none of the moving, `c` and the Commit button asking and
  committing, the recent commits' hash, refs, box, colours and cutting, a
  click and `RET` showing a commit and a stash. A picture was saved and
  looked at.
- **Not verified:** a `Merge:` line, remote branches and the unpulled and
  unpushed sections in the Electron window (the engine's side of them is
  tested); `k` and `S`, `U` in the Electron window; the light theme's
  colours by eye; very large repositories; anything on Linux or Windows.

### W-5c: hunks, branches, remotes, stashes, log and blame (ALG-37)

Built as section 5.5.1 describes, a stage at a time.

**Stage 1: staging by hunk.**

- **Where things are.** `rig/git.py` reads a diff into its hunks
  (`parse_diff`), builds the patch of one hunk (`hunk_patch`), and asks git
  for a file's diff (`diff`). `rig/std/git.py` has the three commands.
  `gitlines.ts` makes a line for each hunk and says what `TAB`, `s`, `u`
  and `k` do on it.
- **Git writes the diff in one fixed form.** The options that a user's
  configuration can change are set on the command line: three lines of
  context, the prefixes `a/` and `b/`, no colour, no external diff
  program, no text conversion and no detection of renames.
- **A hunk is named by its ranges.** The panel sends `@@ -2,7 +2,7 @@` and
  the engine asks git for the diff again. When no hunk has those ranges,
  the file has changed since the panel was drawn. The command then says so
  and asks git for the status again.
- **A diff on show follows the index.** After a hunk is staged or unstaged,
  the side of the diff that shows the index is given the index's new text.
- **`proc.run` takes `errors`.** With `surrogateescape`, output that is not
  UTF-8 can be given back as input byte for byte. `git.git(..., exact=True)`
  uses it for diffs.
- **A click on a file's twist** unfolds the file. A click elsewhere on the
  line opens the diff, as before.
- **A hunk of more than 400 lines** is told to the frontend with its first
  400 lines and a count of the others. At most 200 hunks of a file are
  told. The commands are not limited in this way.
- **Not built:** staging a part of a hunk, or a selection of lines.
- **Verified:** 9 engine tests more. Four are of the parser and the patch,
  with no git: two hunks, a file with no newline at its end, an empty
  line of context, carriage returns, a diff of two files, a binary file.
  Five use real git: the hunks that a frontend is told, each command by
  ranges, each command at the cursor in the file and on both sides of a
  diff, the refusals, and a file in Latin-1 with no last newline. 3 tests
  more of the panel's lines and keys. In `npm run smoke`, with real keys:
  `TAB` unfolds a file to two hunks, `s` on the second stages it alone, and
  `TAB` on a hunk folds the file.
- **Not verified:** `u` and `k` on a hunk in the Electron window (the
  commands are tested in the engine); a click on a twist; a file with
  `core.autocrlf` set; anything on Linux or Windows.

**Stage 2: marks in the gutter.**

- **Where things are.** `rig/gitmarks.py` holds all of it: the comparing
  (`marks`, a pure function), the reading of the index's version, and the
  spans. `filetree.changed` calls `gitmarks.look`, and so does a hook that
  runs after every command, because a command can show a buffer that was
  not on show before.
- **Only buffers that a window shows are marked.** A buffer that is open
  and not shown is marked when a window shows it.
- **The index's version is read with `git show :./NAME`** in the file's
  own directory, so the repository is not looked for first. A file that
  git does not track gets no marks and no column. For a file in no
  repository git is not started: `rig/vcs.py` finds that out from the
  disk.
- **The column is added once**, when git first has a version of the
  buffer's file. The text of a buffer therefore moves two cells to the
  right one time, shortly after the file is opened, and not when the first
  mark appears.
- **The comparing leaves out the lines that are the same** at the start
  and at the end of the two texts, so an edit in a long file is compared
  quickly.
- **At most 5,000 lines of a buffer get a mark.** The rest of a longer
  change get none.
- **The marks:** `┃` in the face `added` for an added line, `┃` in the
  face `warning` for a changed line, `▔` in the face `error` on the line
  that follows removed lines, and `▁` on the last line when the end of the
  file was removed.
- **`git.next_change` and `git.previous_change`** move between the marked
  blocks of the focused buffer when no diff is on show.
- **Verified:** 3 engine tests more: the blocks that `marks` finds; the
  marks of a file with a changed, a removed and an added line, as the
  frontend is given them, after typing, after staging, and for a file that
  git does not track; the option and the two commands. The whole Python
  suite, Gate D and the latency benchmark (0.26 ms for each key) were run,
  because a hook now runs after every command. In `npm run smoke`: a mark
  beside a changed line, none beside its neighbour, at the right of the
  line numbers. A picture was saved and looked at.
- **Not verified:** the marks in the terminal frontend by eye (it draws
  any gutter column, which `tests/test_frontends.py` covers); a file of
  tens of thousands of lines.

**Stage 3: branches.**

- **Where things are.** `rig/std/git_refs.py` has the commands of this
  stage and of the next two. `rig/std/git.py` shares its helpers with it
  under public names (`repository_for`, `path_of`, `run_git`, `changed`).
- **`git.switch_branch` (`C-c g b`)** offers the local branches and then
  the remote ones. For `origin/topic` it switches to the local branch
  `topic` when there is one, and otherwise runs `git switch --track`.
- **`git.create_branch`** takes a second argument, the branch or the hash
  to start at. It is not asked for.
- **`git.delete_branch`** asks when the branch has commits that the
  checked-out commit does not have, which `git merge-base --is-ancestor`
  answers. The question does not depend on the language of git's messages.
- **A refusal by git is said in one line.** `git.complaint` takes the line
  that starts `error:` or `fatal:` and the names that git lists under it:
  "Your local changes to the following files would be overwritten by
  checkout: a.txt".
- **The message after a switch can be replaced** by the message of
  `rig/disk.py` that a file was read again. The status bar shows the
  branch.
- **Verified:** 10 engine tests more with real git: switching by a prompt
  with the candidates, to a remote branch that gets a local one, and back,
  with the buffer read again each time; a switch that git refuses; an
  unsaved buffer kept; six names that no branch can have, each refused by
  all three commands; creating, deleting, the question for an unmerged
  branch; and what `git.complaint` takes from git's output.
- **Not verified:** a remote whose name has a `/` in it; a repository with
  hundreds of branches.

**Stage 4: remotes.**

- **`git.fetch` (`C-c g f`), `git.pull` (`C-c g F`), `git.push`
  (`C-c g P`) and `git.push_force`** start git with `git.start` and return
  at once. The task is listed as `git fetch`, `git pull` or `git push`.
  When git exits, the message is "git push: done" or "git push failed: see
  \*git\*", and the panel's lists are read again.
- **`git.output`** shows the buffer `*git*` in the bottom panel at any
  time. The buffer is in the mode of a program's output, so `C-c C-c`
  interrupts git and `C-c C-k` kills it.
- **One at a time.** A second command while git is running for a remote
  is refused.
- **`git.fetch` takes a remote**, which must be one that `git remote`
  lists. With none it fetches as `git fetch` does.
- **`git.pull` runs `git pull`** as the user's configuration has it. Git
  is run with `GIT_MERGE_AUTOEDIT=no`, so a merge takes the message that
  git proposes and no editor is opened.
- **`git.push_force` names the remote and the branch** that the question
  was about (`origin refs/heads/main:refs/heads/main`), from
  `branch.NAME.remote` and `branch.NAME.merge`. A bare `git push --force`
  can push more branches when `push.default` is `matching`.
- **`git.push` with no upstream** pushes
  `refs/heads/BRANCH:refs/heads/BRANCH` with `--set-upstream`. With one
  remote it asks "y or n". With several it asks which remote, and that
  choice is the consent.
- **Verified:** 5 engine tests more, with a bare repository as the remote:
  fetch, pull and push with the counts of ahead and behind following; a
  push held by a hook, listed in the status bar as a task, a second
  command refused while it runs, and its failure showing the bottom panel;
  a push with no upstream, with one remote and with two; a rejected push
  and the forced one after the question; a repository with no remote.
- **Not verified:** a remote over `ssh` or `https`; a remote that asks
  for a password (git is expected to fail with its own message); a pull
  that ends in a conflict.

**Stage 5: stashes.**

- **`git.stash` (`C-c g z`)** stashes the changes to tracked files with
  `git stash push`. Untracked files are left where they are. An empty
  message gives git's own name for the stash.
- **`git.stash_apply`, `git.stash_pop` and `git.stash_drop`** take
  `stash@{n}` and nothing else. After each of them the buffers are read
  again by `rig/disk.py`.
- **Verified:** 1 engine test more: stashing with a message from the
  prompt, the file and its buffer going back, applying, the question
  before dropping, popping, stashing with an empty message given,
  dropping, and what is refused as not a stash.
- **Not verified:** a pop that ends in a conflict (git's message is
  shown, and the stash is kept by git).

**Stage 6: log.**

- **Where things are.** `rig/std/git_history.py` has the commands of this
  stage and the next. `git.parse_history` reads git's output.
- **`git.log` (`C-c g l`) and `git.log_file` (`C-c g L`)** write the
  buffers `*git log*` and `*git log PATH*`, where the path is from the top
  of the repository, so two files with one name have a log each. The same
  path in a second repository gets a buffer with the repository's name
  added. A line is the short hash, the
  day, the author cut to 16 characters, the refs in brackets as git writes
  them, and the subject. `git.log_file` follows renames (`--follow`).
- **`RET` or a double click runs `git.show_commit_at_point`**, which reads
  the commit from a span on the line. The buffer keeps the top of its
  repository, and that command looks for the commit there. Every other
  command that is about the whole repository is about the project's, in
  whichever buffer the cursor is, because the git panel runs its commands
  in that way.
- **Verified:** 4 tests more: the parser; the log of a branch with the
  hashes, a tag, another author, the columns, the face of the hash, `RET`
  and the option; the log of a file by path and for the buffer's file
  through a rename; a repository with no commit.
- **Not verified:** a history of tens of thousands of commits with the
  option raised.

**Stage 7: blame.**

- **`git.blame` (`C-c g B`)** writes the buffer `*blame PATH*`, named as
  a file's log is. It is in the mode of the file, so its text is
  highlighted as the file's is.
  The note before a line is the hash cut to 8 characters, the author cut
  to 12, and the day on the author's clock. The span keeps the hash in
  full, and `RET` shows the commit by that. The note is on an empty span
  at the start of the line, in the face `dim`.
- **The keys are the buffer's own keymap:** `RET` and a double click show
  the line's commit, and `q` closes the window.
- **A line that is not committed** has "not committed yet" as its note,
  and `RET` there says so.
- **Git is asked about the file as it was saved.** When a buffer of the
  file has unsaved changes, the message says that.
- **Verified:** 3 tests more: the parser, with a commit that covers two
  lines, an empty line, a line that starts with a tab, an uncommitted line
  and two time zones; and the command against real git with two authors,
  the notes, the text that the frontend is given, `RET` on a committed and
  on an uncommitted line, and unsaved changes; and a file that git has
  never seen. In `npm run smoke`: the
  note is drawn before the line's text in another colour, and the buffer's
  text does not hold it. A picture was saved and looked at.
- **Not verified:** a file of many thousands of lines (git has ten
  seconds to answer); blame in the terminal frontend by eye.

**The panel's keys.** `b`, `f`, `F`, `P`, `l` and `z` are a table in
`gitlines.ts` (`PANEL_COMMANDS`), and `a`, `A` and `k` on a stash are
functions there, with 2 unit tests more. They were not pressed in the
Electron window.

### W-6: session restore

Built as section 9 describes, with these details.

- **Where things are.** `rig/session.py`. The file is `session.json`
  in the data directory, readable by its owner only.
- **What is kept.** The projects in order, with the files open in each
  and the folders open in each one's file tree. For each frame: which
  project it was showing, its regions (shown, and how wide), and for
  every project it had laid out, the window tree with its ratios, each
  window's tabs in order with the cursor's line and column in each, which
  tab was showing, and which window had the keyboard.
- **What is not.** Text. Buffers without a file (the scratch buffer,
  help, messages): a tab for one is not made again, and a window that had
  nothing else shows the scratch buffer. Selections beyond the cursor,
  extra cursors, how far a window was scrolled (it is shown with the
  cursor in view). A diff. A panel's tabs, since they are the editor's
  own buffers; where each panel was docked and how big comes back when
  something is next shown in it. The size and place of the Electron
  window itself.
- **When it is written.** The engine looks every `session_delay` seconds
  (2 by default) and writes if what it would write has changed, and
  writes once more as it stops. An engine that is killed leaves what it
  last wrote.
- **A layout is applied before anything else is told of a new frame,** so
  that what is said then (unsaved text to be had back) is said last and
  is what the user is left looking at.
- **With no frame attached nothing is known of windows:** the layouts
  last taken with one are kept as they were.
- **What has gone.** A file that is no longer there is left out of the
  tabs; a window with no tab left is not made, and its neighbours have
  its room; a project whose directory has gone is left out with its
  files. One message names them, to the first frame.
- **A frontend that shows one window** (the terminal) is given the window
  that had the keyboard, with its tabs.
- **A file that cannot be read as a session** (damaged, or of a format
  this version does not know) is passed over, and the editor starts as
  if there were none.
- **Two engines on one data directory** each write the one file; the last
  to write is what the next start reads. Nothing guards against that.
- **`session_restore`** off stops the reading. The file is still written.
- **Verified:** 8 engine tests, each starting an engine a second time on
  the first one's data directory: projects, files, two windows with
  their tabs, cursors and ratios, the regions, the project not showing;
  written while running, and read after a kill; files and a project that
  have gone; the option, and `--safe`; a frontend with one window; two
  frames each getting its own, and a third getting none; the folders of
  the file tree; four damaged files. In `npm run smoke`, one new check
  (the tree reports its open folders and opens the ones the engine
  kept), and the existing check that kills the engine now finds the
  window's files restored in the engine that replaces it.
- **Not verified:** quitting and starting the real application by hand;
  a session of many hundreds of files; anything on Linux or Windows.

### The tree-sitter icon (ALG-24)

- **What the engine says.** `workbench.describe_status` adds one item
  after the mode: `{"text": "TS", "icon": "tree-sitter", "on": bool}`, with
  a `command` if the mode names a grammar. The three cases come from
  `BufferSyntax.tree_state`: `on`; `off`, with the reason (the option
  `tree_sitter` is `never`, the lock, or what went wrong when the grammar
  was loaded); and `none`, for a mode with no grammar.
- **The toggle** is `syntax.toggle_tree_sitter`. Off sets the buffer's own
  `tree_sitter` to `never`. On takes that value away again, so that the
  buffer follows the wider setting; if that is `never` too, it sets the
  buffer's own to `auto`. If there is still no tree, the error says why
  (a grammar that is not built names `grammars.install`).
- **The lock is asked about.** On a free-threaded Python whose lock is
  off, `auto` does not load the parser (ENGINE 5.9), so the icon is greyed
  from the start. A click there asks first, since the lock comes back for
  the whole editor until it is restarted. "Yes" sets the buffer's own
  `tree_sitter` to `always`, and the other buffers that were waiting on
  the lock get their trees too: nothing is saved by their doing without.
  "No" loads nothing.
- **Off is still a button,** whatever the reason. A reason may have gone
  since it was recorded (a grammar was built, the parser was loaded for
  another buffer), and a click finds out.
- **The colour** is the theme's green hue mixed a quarter of the way
  towards the status bar's text, so that it shows on a bar of any colour.
  Greyed is the bar's text at 45%.
- **Nothing is said in `*messages*` for `never`.** A buffer whose tree is
  off by the option used to log "No parse tree for … ()" with no reason
  in the brackets. It logs nothing now: the user asked for it.

### Compare and conflicts (ALG-40)

Built as section 8 describes, with these details.

- **Where things are.** Engine: `rig/diff.py` (the comparison, the marks
  inside a line, the copying of a block), `rig/std/diff.py` (the `diff.*`
  commands and the option, moved from `rig/std/git.py`), `rig/conflict.py`
  (finding the conflicts, and the mode), `rig/std/conflict.py` (the
  `conflict.*` commands, and the hooks that turn the mode on and off).
  Electron: `frontend/src/renderer/treemenu.ts` holds the items of the file
  tree's menu apart from the page, so that a unit test covers them.
- **Both sides are listened to.** A diff used to compare again only when
  its right side changed, because the left side was always read-only.
- **Comparing two files visits both,** so each is an ordinary buffer with
  its tab, and both stay open when the diff is closed. `diff.files` refuses
  a directory, a file that is not there, a file that is shown and not
  edited (an image), and the same file twice.
- **`diff.with_file` in a diff** is about the right side when the left
  side has the keyboard, since the left side is often a buffer with no
  file.
- **An edit that has not been compared yet** is compared before
  `diff.take`, `diff.give` or a step, because they go by the blocks.
- **A text with no line end after its last line** keeps none. A block
  that reaches the end of such a text is copied with the line end before
  each line and not after it.
- **The marks inside a line** are spans with the face `diff-changed-text`
  at priority 10, over the syntax faces and under a search's matches. The
  face is in `base.toml` as a stronger mix of the theme's yellow. A theme
  that sets `diff-changed` to another colour and does not set
  `diff-changed-text` has yellow marks on its own row colour.
- **`Mode.note()`** is new in the public API: what a mode has to say of
  its buffer, which both modelines show after the mode's name
  ("conflict:2"). The status bar's item comes from `conflict.count`.
- **The offer to stage is a message,** not a question: "No conflicts are
  left in a.txt. Save it, and C-c g s (git.stage) stages it." A question
  after the last `keep` would have to be answered before `undo` could be
  run.
- **A conflict that never ends** costs one more reading of the lines after
  its first marker, at most 20 times in a text. Past that the rest is not
  read, so that a text of nothing but opening markers cannot hold the
  editor up.
- **`conflict.visit`** also turns the mode on in a buffer that was open
  before the merge and has been read again since.
- **The compare selection** of the file tree is kept by the Electron
  frontend, as the tree's own selection is. The engine is told of it only
  when `diff.files` is run.
- **What the marks inside a line may cost** is counted before the pieces
  are matched: the number of pairs, one piece from each side, that are the
  same piece. A block is looked into up to 500,000 pairs, which is about
  30 ms, and all the blocks of one comparison up to 2,000,000.
- **`diff.buffers` with a side of the diff on show** (the file as it is on
  the disk, say) keeps that buffer for the new diff. It goes when the new
  diff does.
- **`diff.give` keeps the other window's selections** in the undo step, as
  the dispatcher keeps those of the window that a command is run in, so
  that `undo` there puts them back.
- **Not built:** the filler rows of W11 (section 8.7), a question that
  stages the file, and keys in the file tree for the two menu items.
- **Verified:** 19 tests in `tests/test_diff.py` (the comparison and the
  marks inside a line with no engine; against a running engine, two files
  and two buffers compared and edited, a buffer against its file, a block
  taken and given with `undo`, the ends of a text, the option, the old
  names), 19 in `tests/test_conflict.py` (the finding of conflicts,
  including the three-part style and conflicts inside the base; in a real
  repository in the middle of a merge, the mode, the faces, each way of
  resolving, `undo`, the count, and staging), and one more in
  `tests/test_git.py` (`diff.take` in `git.diff`). In the frontend, unit
  tests of the menu's items and of the panel's `RET`, and one check in
  `npm run smoke`: a right click on one file and then on another compares
  the two. The test answers the native menu in place of the user
  (`Shell.answerContextMenu`), so the menu itself is not drawn.

### The outline (ALG-38)

Built as section 5.6 says, with these details.

- **Where things are.** `rig/outline.py` holds the symbols of a buffer for
  those that list them: `symbols_of`, the cached rows of an outline that is
  on show, `describe` and `stamp` for `workbench.sync`, and `choose` for
  `ui.outline`. `view.focus_outline` is in `rig/std/workbench.py`. In the
  Electron frontend, `outlinerows.ts` has the rows, the row of the cursor
  and what a key does, as functions of the symbols alone, and `outline.ts`
  draws them with the file tree's classes.
- **The cursor's row is marked by the frontend.** Section 6 first had a
  `current` index in the event. The event would then have been sent again,
  whole, each time the cursor crossed into another symbol. The frontend has
  the cursor's line from `selections`, so the symbols carry their first and
  last lines and nothing is sent when the cursor moves.
- **A row is chosen by its index and its name.** `ui.outline(index, name)`
  names both. If the text changed after the outline was sent, the engine
  reads the symbols again and goes to the nearest symbol of that name.
- **The outline is sent again only when its stamp changes**: the window,
  the buffer's name, and a count that goes up when the symbols are read and
  are different. `workbench.sync` does not compare the rows at each update.
- **A buffer that is not outlined is not read.** After an edit, the symbols
  are read 0.3 seconds later only if a frame's outline shows that buffer.
  Otherwise they are read when its outline is next asked for.
- **An outline of more than 2,000 symbols is cut short** at 2,000.
- **Folded rows are kept by name**, as the names from the top of the tree
  down to the row. A folded row stays folded when symbols are added above
  it, and two symbols of one name under one parent fold together.
- **Verification.** `tests/test_workbench.py` has four tests of the event:
  sent while the sidebar is shown and not otherwise, following the window,
  read again after a pause, a row chosen by index and by name, and nothing
  sent to a frontend that draws no workbench. `frontend/test/outlinerows.test.ts`
  has eight tests of the rows and keys. The smoke test has five checks:
  the tree with its kinds and indentation, the marked row and a click, a
  twist folding rows, the keyboard, and the outline going with the sidebar.
- **Not done:** the outline's folded rows are not kept in the session; the
  kinds have letters and not icons; a row cannot be searched by typing.

### Tabs of one window (ALG-218)

Built as section 7 describes, with these details.

- **Where things are.** Each `Window` keeps its own list of tabs
  (`Window._tabs`); `Window.show` adds to it, and `Window.forget` and
  `Window.close_tab` take from it. `Window.tabs` keeps only the buffers that
  are still its project's. `Frame.place_tabs` gives an open buffer that no
  window of the main area has to the window with the keyboard; it is done
  each time a window's tabs are asked for, so a buffer opened by a program
  is a tab before the next redraw. A window put away with its project is
  left as it is until the project is shown again.
- **Gone:** `Window.closed_tabs`, which hid a tab of the project's list in
  one window. A window now has no tab it was not given.
- **The project's order** (`Workspace.order`, `Workspaces.move_listed`) is
  the order of the project sidebar alone. Nothing in the interface moves a
  row yet.
- **The session** already kept each window's tabs in order, and makes each
  window again with the tabs it had. A window none of whose files are left
  is not made.
- **Verified:** the engine tests through the reference frontend in
  `tests/test_tabs.py` (a tab of the windows that showed it, a split, a
  buffer opened by a program, a closed window's tabs, moving in one window,
  closing in one window, killing, a click, save-as), and the session tests,
  which restore two windows with different tabs.

### The Linear panel (ALG-222)

Built as section 5.8 describes, with these details.

- **Where things are.** Engine: `rig/linear.py` reads the tickets, groups
  them and describes the panel; `rig/std/linear.py` declares the four
  options and the commands `linear.refresh`, `linear.open` and
  `view.focus_linear`. Electron: `frontend/src/renderer/linearlines.ts`
  has the lines and what a key does, as functions of the tickets alone, and
  `linearpanel.ts` draws them.
- **No new dependency.** The request is sent with `urllib`, in a thread
  (`asyncio.to_thread`). One GraphQL query asks for the team, the Linear
  project when one is named, and 100 tickets at a time. Asking for the
  team and the project in the same query is how the panel can say that
  one is missing, which an empty list of tickets cannot tell apart from a
  team with no open tickets.
- **The settings are read for the project, not for a buffer.**
  `Projects.general(root)` gives what a project's file says, read once and
  again when the file is saved. A value there comes before the global
  value, so `linear_team` in the user's file connects every project that
  does not name a team of its own.
- **When the tickets are read.** `workbench.sync` describes the panel at
  each update, and a read starts there when the list is due: never read,
  read with another team, Linear project or key, or older than
  `linear_refresh_minutes`. A timer looks every minute. The read is the
  engine's own housekeeping, as the disk's is, so it is not listed among
  the tasks of the status bar. An answer that comes after the settings
  changed is dropped.
- **What a failure keeps.** A refused key and a missing team empty the
  list, because the list is not that project's any more. A network
  failure keeps the old list under the message, with Try again.
- **The key.** It is read from `linear_api_key`, then from
  `LINEAR_API_KEY`. It is in the header `Authorization` of the request to
  `https://api.linear.app/graphql` and nowhere else. An error is made from
  what Linear or the network said, never from the request, and is raised
  without its cause, so that a traceback in the log does not hold the
  request either. An option can now be `secret` (SETTINGS S13): the
  settings view draws a field of a password for it, and the help of an
  option says "(set, not shown)".
- **`settings.open` takes a setting's name**, and then shows that setting,
  as the search of everything does. The panel's buttons use it.
- **Folds are the frontend's**, for each project for the session, and are
  not sent to the engine.
- **Verification.** `tests/test_linear.py` has 24 tests. The unit tests
  cover the grouping and its order, the query's variables, reading page
  after page up to 250, what each failure says, and that the key is in no
  failure and is sent in the one header. The integration tests drive an
  engine through `HeadlessUI` with Linear's answers made up in the engine:
  no panel without a team, the hint without a key, the tickets told by
  state, a refused key, a missing team, a failure that keeps the list, a
  change of team, a project's file that tries to set the key, `linear.open`,
  and the key hidden in the settings and the help. `frontend/test/linearlines.test.ts`
  has six tests of the lines and the keys. The smoke test has three checks:
  the third pane with its lines, its colours and its height; a real click
  and the keys; and the hint without a key.
- **Not verified:** a real read from Linear inside the running editor (the
  query was tried against Linear's API from Python while it was written);
  a team with more than 250 open tickets; the look in a visible window by a
  person; Linux and Windows.
