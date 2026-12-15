# The consistency of the interface

Status: built. Every stage is built (section 9). It was written on 2026-12-12 from a review of
a screenshot of the Electron frontend: two conversations side by side, with
all three sidebars shown, in a light theme. Section 3 lists what the review
found. Section 5 is the plan, in six stages, each of which ends in
something that runs. Section 6 holds the owner's answers to the questions
that the plan asked, which the stages follow.

## 1. The aim

Rig's interface grew one feature at a time. Each feature chose its own
colours, signs, words and spacing, and the whole no longer reads as one
design. The aim is that a person learns a signal once and can trust it
everywhere: one colour means one thing, one sign does one thing, and one
fact is said in one place, in one way.

## 2. The guidelines that this plan follows

These are the guidelines that the review used. They are cited from the
sources as they are generally known; none was fetched for this plan.

| Guideline | Source | What it asks here |
|---|---|---|
| Consistency and standards | Nielsen, "10 usability heuristics" (1994, revised 2020) | One meaning for each signal; the platform's conventions where they exist. |
| Recognition rather than recall | Nielsen | A button or a label in place of a command to remember (`M-x recover`). |
| Aesthetic and minimalist design | Nielsen | Each fact once; nothing that the user cannot act on. |
| Visibility of system status | Nielsen | The focused window, the state of a session and the use of the plan, each plainly shown. |
| Similarity and proximity | The Gestalt principles | What looks alike is read as alike; what is near is read as one group. |
| Use of colour (1.4.1) | WCAG 2.2 | Colour is never the only way to tell a state. |
| Contrast, minimum (1.4.3) | WCAG 2.2 | 4.5:1 for text, 3:1 for large text. |
| Contrast of what is not text (1.4.11) | WCAG 2.2 | 3:1 for icons and the edges of controls. |
| Size of a target, minimum (2.5.8) | WCAG 2.2 | 24 by 24 CSS pixels for what a click hits, or room around it. |
| Disclosure triangles, sidebars, symbols | Apple, Human Interface Guidelines for macOS | A triangle at the left of what it folds; one family of icons, at one weight. |
| The length of a line | Bringhurst, "The Elements of Typographic Style" | 45 to 75 characters for running text; up to about 90 is still easy to read. |
| The time to hit a target | Fitts's law | A small target that is used often costs time; make its area larger. |

## 3. What the review found

The numbers are those of the list given to the owner on 2026-12-12. Each
item says what is on the screen, and what in the code makes it so.

### One meaning for each signal

1. **The accent colour has at least six meanings.** It marks the current
   project (`.rig-project.rig-current`), a conversation's name in the
   project sidebar (`.rig-agent-buffer`), the tabs that are not active,
   the headings of the git panel, the branch's name and the outline's
   current row (`.rig-outline-current`). `styles.css` uses
   `--rig-accent` twenty times.
2. **Folding has three conventions, and one sign also opens menus.** The
   file tree, the git panel and the outline put ▸ and ▾ at the left
   (`filetree.ts`, `gitpanel.ts`, `outline.ts`). A conversation puts › and
   ⌄ at the right of a line (`CLOSED, OPENED` in `rig/agent/transcript.py`).
   The input cell draws the same ⌄ after a choice that opens a menu
   (`.rig-inline-info-choice::after`).
3. **Dim grey means both "secondary" and "disabled".** The line of a group
   of tool calls ("Read 2 files, ran 8 commands ›") is in `dim`, as the
   header and "Worked for" are, but a click on it opens the group.
4. **The file tree's dots tell a file's state by colour alone.** The git
   panel says "modified" in words.

### Each fact in one place

5. **The use of the context is said four times**, in four forms: the ring
   beside the effort ("Context: 37k of 1M tokens (3%)"), the context panel
   ("3% used", "37.4k / 1M"), the status bar ("ctx 37k/1M"), and, for the
   cost, both the panel ("Cost: $0.01 as reported") and the status bar
   ("$0.01 as reported"). The mode, the model and the plan are each in the
   header and in the input cell. The engine shortens a number with
   `status.short` and the frontend with `tokens` in `contextpanel.ts`, and
   the two do not agree.
6. **The words differ.** "Plan: Weekly, Fable 17% used", "Plan limit: not
   reported" and "Plan limits: not reported"; "Context" and "ctx"; "mode:
   Auto review" in the header and "Auto review" in the cell.
7. **The status bar says what does not apply.** "Ln 45, Col 50" is said of
   a conversation (`rig/workbench.py`, `rig/window.py`).

### The names and the words of Emacs

8. **The tabs and the project sidebar show the buffers' own names**:
   "\*agent: claude<2>\*", "\*scratch\*", "\*messages\*". A conversation
   keeps a better name in its local `tab_title` (the session's title, or
   "Claude 2"), but only the tabs of the terminal panel read it
   (`rig/panels.py`). The tabs of the main area and the sidebar do not.
9. **The status bar asks the user to remember a command**: "Unsaved text
   from 2 buffers was kept when the editor last stopped: M-x recover"
   (`rig/journal.py`).
10. **The search field of the meta bar looks like a title.** It shows the
    project's name, with no sign that it is a field.

### Reading a conversation

11. **The lines of a conversation are as wide as the window**: about 180
    characters on the screenshot. The input cell is 80 columns wide
    (`CELL_WIDTH`) and centred, so its left edge is not the messages'.
12. **The user's messages are heavier than the answers.** Their ground,
    `agent-user-message`, turns the theme's colours round (doc/ACP.md
    10.8), which on a light theme is a near-black bar across the window.
13. **The spacing has no scale.** The room after a user's message (0.35),
    above "Worked for" (0.6), around a tool's box and between paragraphs are
    each chosen alone.
14. **The rings need their tooltips.** The ring of the context and the ring
    of the plan look alike and have no label. The ring of the plan is under
    the cell's border, and at the bottom of a window it is cut off.

### The frame

15. **The focused window is hard to tell.** Two windows show the same two
    tabs, and only the active tab of each is marked.
16. **The sidebars' tools differ.** The projects have "+", the files four
    icons, and the git panel ✓ and ⟳, which are glyphs of the font.
17. **The outline of a conversation repeats itself.** It lists "# hi"
    three times, "Read Read CLAUDE.md" (the kind's word, and then the
    agent's title, which begins with the same word: `outline()` in
    `transcript.py`), and an "f" for a tool call, which is the sign of a
    function in a source file.
18. **The git panel cuts off the part that differs.** Twenty untracked
    files whose names begin alike end in "…", and look the same.

### Accessibility

19. **The owner's theme draws secondary text far below any floor.** The
    screenshot is of `doom-nord-light`, whose `dim` is #aebacf on #e5e9f0:
    1.61:1. WCAG asks 4.5:1 of text. Every line in `dim` on the screenshot
    is drawn so: the header of a conversation, "Worked for", the line of a
    group of tool calls (`agent-tool` is `dim`), the note of the context
    panel. The theme checker measures it, and fourteen faces of this theme
    are under its floor of 3:1 (`Report.low`): `dim` and `agent-tool` at
    1.61, `placeholder` at 1.26, `gutter` at 1.38, `comment` and
    `agent-thought` at 2.48, `git-untracked` at 2.52, `git-hash` at 2.24,
    `prompt` at 2.77, and others. The checker reports them and repairs none,
    because the ported themes keep their source's colours (doc/THEMES.md).
    The built-in `dark` and `light` pass: `dim` is 4.96:1 and 4.55:1. The
    checker holds `default` to 4.5:1 and every other face to 3:1
    (`DEFAULT_FLOOR` and `FACE_FLOOR` in `rig/display/themes.py`).
20. **Some targets are small**: the copy button, the rings, the "×" of a
    tab and the sidebars' toggles are under 24 pixels.
21. **The context panel says what the user cannot act on**: "Claude does
    not say what the context holds".

## 4. Principles for the work

- **One stage, one commit, on the branch `key-menu-floats`**, with no
  ticket and no worktree (Q6). The stages are numbered by their subject,
  and are done in the order 1, 6, 2, 3, 4, 5: stage 6 comes second,
  because the owner's own theme draws the secondary text of every screen
  at 1.61:1, and the stages after it are judged on screenshots that must be
  readable. Each stage is shown to the owner on a screenshot before it is
  committed, because what it changes is how things look.
- **Tokens before uses.** A colour, a sign, a space or a word is defined
  once, as a face, a CSS variable, a constant or an entry of the glossary,
  and every use refers to it. A stage that adds a use adds no literal.
- **The engine says what, the frontend says how.** Words and numbers are
  made in the engine, so that the terminal frontend says the same; icons,
  sizes and colours are the frontend's.
- **Tests at the lowest level** (CLAUDE.md): a unit test for a function
  that makes words or rows, an integration test for what a frontend is
  told, and a smoke check only for what needs a window: a colour, a size,
  a place.

## 5. The stages

### Stage 1: one fact, one form (items 5, 6, 7, 21)

1. A glossary, in this document (section 7), of the words that the
   interface uses for the agents' figures: "Context", "Plan", "Cost",
   "Mode", "Model", "Effort". A label is the glossary's word, with a
   capital, and no abbreviation such as "ctx".
2. One function for a count of tokens, in `rig/agent/status.py`, which the
   ring, the panel and the status bar all use. The context panel is sent
   its words by the engine (`describe_context` sends `"used_text"` and
   `"size_text"`), and `tokens()` leaves `contextpanel.ts`.
3. Where each fact is said:
   - The **header** of a conversation says what does not change in a
     turn: the agent, the session's title, the directory and the sign-in.
     The mode, the model and the plan leave it, because the cell shows
     them.
   - The **input cell** shows the mode, the model, the effort, the ring of
     the context and the ring of the plan.
   - The **context panel** shows the detail of the context and the cost.
   - The **status bar** shows, for a conversation, its state and the cost
     of the session, and not the context, which the cell's ring and the
     panel show (Q1: the owner said "no" to keeping it).
4. "as reported" is said once, in the cost's tooltip, and not after each
   figure.
5. The status bar's right side depends on the buffer: "Ln, Col" for text
   that has lines to go to; nothing of the kind for a conversation, a
   board or an image.
6. The note "Claude does not say what the context holds" becomes the
   tooltip of the free space's row.

Tests: unit tests of the counting function and of the header's lines; the
tests of `tests/test_agent.py` that read the header, the cell and the
status bar change with it; `frontend/test/contextpanel.test.ts` loses its
test of `tokens()` and gains one of the words that it is sent.

### Stage 2: one meaning for each signal (items 1, 2, 3, 4)

1. **The accent.** It is kept for the keyboard's focus, the selection, and
   the current place in a list (the current project, the current row of
   the outline, the active tab of the focused window). Everything else
   that uses it today gets another means:
   - A conversation in the project sidebar gets the agent's icon before
     its name, and keeps the accent's colour as well: the owner chose
     "icon + color" (Q2). It is the one use of the accent that is neither
     focus nor selection, and it is kept because the owner asked for it.
   - The headings of the git panel are in `sidebar-heading`.
   - The tabs that are not active are in `dim`, and not in the accent.
   - The branch's name is in the text's colour, after the branch's icon.
2. **Folding.** Every line that folds has its triangle at the left,
   before its text: ▸ when closed and ▾ when open, as the file tree has.
   In a conversation that is the line of a group of tool calls, the line
   of one tool call, and a tool's output. The sign is drawn as
   `before_text`, so that the text of the buffer does not change, and a
   click on it does what a click on the sign at the right does today
   (`_link_at`). `CLOSED, OPENED` go. The ⌄ is kept for a choice that
   opens a menu.
3. **What can be clicked.** A line that a click opens is in the text's
   colour, with its triangle; `dim` is kept for what is only said. The
   face `agent-tool`, which the line of a tool uses, gets the colour of
   `default`, and its verb stays dim ("Ran" dim, "date" not).
4. **The file tree's states.** After the dot, a letter that says the
   state: M for modified, A for added, U for untracked, D for deleted, as
   the git panel's words say. The dot's colour stays, and the tooltip says
   the word.

Tests: the transcript's tests of a tool call's and a group's lines
(`tests/test_agent_transcript.py`), the click tests of `tests/test_agent.py`
(the sign has moved to the start of the line), `frontend/test/filetree`
for the letters, and a smoke check that no element but those listed above
has the accent's colour. The smoke checks that press at the end of a
group's line (`press_after`) are changed to press on the triangle.

### Stage 3: names and words of the interface (items 8, 9, 10)

1. **Names.** The main area's tabs and the project sidebar show a
   buffer's `tab_title` where it has one, as the terminal panel's tabs do
   (`_tab_title` in `rig/panels.py` moves to a function that all three
   use). A conversation's is the session's title, or "Claude 2" before it
   has one. The buffer's own name is the tooltip.
2. **Internal buffers.** `*scratch*` and `*messages*` are listed under a
   project only while they hold something: a buffer with no text is not
   listed (Q3). A buffer of the kind that is shown again as soon as it
   holds text, and leaves the list when it is emptied, so the list is told
   again when its length goes from 0 or to 0. The rule is for the buffers
   whose names begin and end with a star and that visit no file; a
   conversation, a terminal and a board are always listed.
3. **The recovery.** The message of `rig/journal.py` becomes a notice with
   a button, "Recover…", that runs `recover`, and a button that dismisses
   it. A frontend that draws no notice is told the message as today.
4. **The search field** shows a magnifier and, when it is empty, the
   placeholder "Search everything". The project's name, which it shows
   today, is in the window's title.

Tests: `tests/test_workspace*.py` and `tests/test_workbench.py` for what
the sidebar is told; `tests/test_journal.py` for the notice; smoke checks
that a tab of a conversation says the session's title, and that the
field has its placeholder. Many smoke checks find a view by its tab's
text ("\*agent: kit\*"); they are changed to find it by its buffer.

### Stage 4: reading a conversation (items 11, 12, 13, 14)

1. **The column.** A conversation's buffer sets `max_width` (ENGINE,
   `win_info`) to 90 columns of its font, centred, so that a line of an
   answer has at most about 90 characters. The input cell is as wide as
   the column, and its left edge is the column's: `CELL_WIDTH` becomes the
   same number, in one constant.
2. **The user's messages.** Their ground is a tint that is lighter than
   the dark bar of today, `bg-raised`, with the text in the text's colour,
   the rounded corners that it has, and as wide as the column. The owner
   chose "lighter than the dark bar" (Q4). This changes doc/ACP.md 10.8,
   whose "theme's colours turned round" is rewritten when the stage is
   done. The ground is held to the floor of stage 6: the text on it at
   4.5:1.
3. **The spacing.** One scale of room, in ems, defined once in
   `transcript.py` and used everywhere: 0.25, 0.5, 1. A message has 0.5
   above it; a tool's box 0.25 inside; "Worked for" 0.5 above. The values
   of today map to the nearest step.
4. **The rings.** Each ring has its percentage beside it, in the cell's
   row, as the owner chose ("percent + ring", Q5): "3%" beside the ring of
   the context, and the ring of the plan, with "17%", moves into the same
   row at its right, so that nothing is under the border and nothing is
   cut off. A tooltip still says the whole. The cell's `below` is then
   unused by a conversation; it stays in the protocol.

Tests: the tests of the cell's `info` and `below` in `tests/test_agent.py`;
the transcript's tests of spacing (`spacing_before`, `space`); smoke checks
that a line of an answer is at most 90 characters wide, that the cell's
left edge is the column's, and that the rings are inside the cell.

### Stage 5: the frame (items 15, 16, 17, 18)

1. **The focused window.** Only the focused window's active tab has the
   accent's line; another window's active tab has a line in `border`. The
   other windows' text is not dimmed, so that two conversations can be
   read side by side.
2. **Icons.** One set of icons, drawn as SVG paths in a 16 by 16 box with
   one stroke width, in a new module `frontend/src/renderer/icons.ts`. The
   sidebars' tools, the toggles of the meta bar, the copy button and the
   signs of the file tree use it. Glyphs of the font (✓, ⟳) leave the
   chrome. The set is drawn for Rig, in the manner of Apple's symbols; it
   copies no one's icons.
3. **The outline of a conversation.**
   - A tool call's row is its kind's word and its target, and the word is
     not said twice: when the agent's title begins with the kind's word, it
     is the title alone.
   - A tool call's sign is the icon of its kind, not "f".
   - A turn's row is the first words of what the user said, and, when two
     turns begin alike, the time at which each was sent.
4. **The git panel.** Untracked and changed files are grouped by their
   directory, as a tree that folds, as the file tree is; a name that is cut
   short is cut in the middle, so that its end shows.

Tests: `frontend/test/outline*.test.ts` and the transcript's `outline()`
tests; `frontend/test/gitlines.test.ts` for the grouping; a smoke check of
the focused window's line.

### Stage 6: accessibility (items 19, 20)

Done second (section 4). It repairs a ported theme too, up to 4.5:1, as
the owner chose (Q7).

1. **Contrast.** The theme checker holds a face that draws text to read to
   4.5:1, and keeps 3:1 for a face that marks or fills (the faces of the
   `[check] not-text` list, and the large text of headings). The faces that
   draw text to read are listed in `base.toml`, as `not-text` is: `dim`,
   `agent-tool`, `sidebar-heading`, `modeline-dim` and the others that the
   review of the themes finds. A theme, ported or not, whose face draws
   text under 4.5:1 is repaired when it is resolved: the face's colour is
   blended toward the theme's `default` foreground by the least amount that
   reaches 4.5:1 against the ground that it is drawn on. In
   `doom-nord-light`, `dim` becomes #60687a (4.59:1) in place of #aebacf
   (1.61:1). A theme is told the repairs in its `Report.repairs`, as today,
   and the list of every repaired face of every built-in theme, with the
   contrast before and after, is written in this document when the stage is
   done, so that the owner can see what moved. doc/THEMES.md's rule that a
   ported theme keeps its source's colours gets this exception.
2. **Targets.** Every control that a click hits has a box of at least 24
   by 24 pixels, made of padding where the icon is smaller: the copy
   button, the rings, the "×" of a tab, the toggles of the meta bar and the
   sidebars' tools. A CSS rule for the class that each control has, and no
   change to how they look at rest.

Tests: `tests/test_theme_files.py` and `tests/test_themes.py` for the
floor; a smoke check that measures the boxes of the controls listed.

## 6. The owner's answers

The plan asked seven questions, and the owner answered them on 2026-12-12.
The stages follow the answers; the owner's words are quoted.

| # | Question | Answer |
|---|---|---|
| Q1 | Should the status bar keep the context of a conversation ("ctx 37k/1M")? | "no" |
| Q2 | Is the agent's icon enough to mark a conversation in the project sidebar, in place of the accent's colour? | "icon + color": both. |
| Q3 | Should `*scratch*` and `*messages*` be listed under a project, hidden, or shown only when they hold something? | "only shown when they hold something" |
| Q4 | Should the user's messages, on the theme's colours turned round, become a light tint? | "lighter than the dark bar" |
| Q5 | Should the rings have their figures beside them? | "yes, percent + ring" |
| Q6 | Should each stage be a Linear ticket done in a worktree, or be done on this branch? | "do everything on this branch. no tickets." |
| Q7 | Should Rig repair a ported theme's faces that draw text up to 4.5:1, only to 3:1, or leave them? | "up to 4.5:1" |

## 7. The glossary

The words that the interface uses for an agent's figures. Code that writes
one of them uses the word as it is here.

| Word | Means | Not |
|---|---|---|
| Context | The tokens of the conversation that the model reads, out of the most that it can. | ctx, context window |
| Plan | The limits of the subscription that the agent is signed in with. | plan limit, quota |
| Cost | What the agent says that the session has cost. | price, spend |
| Mode | How the agent asks before it acts. | permission mode |
| Model | The model that answers. | — |
| Effort | How hard the model thinks. | reasoning, thinking level |
| Background task | A command that an agent started and that still runs, with every program that it started (ACP 32). | job, process (in the interface), terminal |
| Connections | The agents' sign-ins and MCP servers, in the options sidebar (WORKSPACE 5.6). | integrations, API connections |
| queued | Said of a prompt that waits for the turn that runs to end. | pending, waiting |
| steered | Said of a prompt that the turn that ran took in. | injected, interrupted |

## 8. Risks

- **Screenshots and smoke checks.** Many smoke checks find things by their
  text ("\*agent: kit\*", the sign " ›") or their colour. Each stage
  changes the checks that it breaks, and says which in its pull request.
- **Ported themes.** Raising the floor of stage 6 may change the look of a
  ported theme. Each change is listed, with the contrast before and after,
  so that the owner can see what moved.
- **Muscle memory.** Moving the folding sign to the left (stage 2) and the
  ring of the plan into the cell (stage 4) changes where the user clicks.
  The tooltip of the old place is not kept; the change is said in the
  pull request.
- **The terminal frontend** draws neither icons nor triangles of its own.
  It is told the same words, and draws ▸ and ▾ as text.

## 9. As built

### Stage 1

- `status.short` writes every count of tokens, as the ring, the panel and
  the menu say it: `950`, `37.4k`, `200k`, `1.2M`. The context panel is
  sent `used_text`, `size_text` and `free_text`, and the frontend's own
  `tokens()` is gone.
- A conversation with an input cell has a header of the agent, the
  session's title, the directory and the sign-in. The mode and the model
  ("Mode: …", "Model: …", now with capitals, as the glossary has them) and
  the plan are in its header only where it has no cell, which is so in the
  terminal frontend. A header line with nothing left to say is left out,
  so a header can be one line.
- The plan is "Plan: not reported" everywhere that it is not known
  (`quota.NOT_REPORTED`): the ring's tooltip, its menu, and a header that
  says the plan.
- The status bar's right side has "Cost $0.42", whose tooltip is "Cost, as
  the agent reports it" (`status.COST_TITLE`), and no context. The context
  panel's cost has the same tooltip, and "as reported" is said nowhere
  else.
- `Mode.positions` says whether the status bar and the modeline say "Ln,
  Col". A conversation, the board, and an image or a video (`MediaMode`)
  have none.
- The context panel's note is the tooltip of its free space's row.
- Tests: `tests/test_agent.py` reads the mode and the model from the
  cell (`cell_says`), and its test of the status bar is now
  `test_the_cost_is_at_the_right_of_the_status_bar`;
  `tests/test_agent_login.py` has the header without the plan;
  `frontend/test/contextpanel.test.ts` has the engine's words and the
  tooltips.

### Stage 2

- **The accent.** A conversation in the project sidebar has a speech
  bubble before its name (`agentIcon` in `workbench.ts`), and both are in
  the accent's colour, as the owner chose (Q2). The headings of the git
  panel are in `sidebar-heading`, and the branch of its `Head:` line is
  "⎇ main" in the text's colour, as the status bar has it. A smoke check
  finds no text of the chrome (the meta bar, the sidebars, the status bar
  and the strips of tabs) in the accent's colour, other than the
  conversation's name, the outline's current row, the key menu, the
  search box's switches and the settings view.
- **The tabs that are not active were not in the accent.** The review took
  them to be, from the screenshot. A smoke run in doom-nord-light shows
  them in the theme's `tab` colour, and a tab's name is in a git colour only
  where git says something of its file, as its row in the file tree is.
  They are left as they are.
- **Folding.** The signs of a conversation are ▸ and ▾, drawn before the
  line as `before_text` (`CLOSED, OPENED` in `rig/agent/transcript.py`):
  the group's line, each tool call's row, and an output that opens and
  folds, whose sign is drawn over the end of its first line's indent. The
  text of the buffer is as it was. A click on the sign is a click at the
  line's start, which the line's link covers. The input cell's ⌄ is still
  the sign of a choice that opens a menu.
- **What can be clicked.** The group's line and the file of a tool call,
  which a click opens, are in the text's colour. The verb of a tool call
  ("Ran"), its status and its output stay dim. The face `agent-tool` is
  unchanged: the words that a click opens no longer have it.
- **The file tree's states.** A file has a letter, as before: M modified,
  S staged, U untracked, and C conflicted, which was "!". A directory has
  its dot and then the letter of what it holds ("● M"). The tooltip says
  the word: "Modified", or "Holds files that are modified". The plan's A
  and D were not used: the tree is told four states, and "staged" is not
  "added".
- Tests: `tests/test_agent_transcript.py` has the signs before the line
  and the output's sign; `tests/test_agent.py` presses on the sign
  (`test_a_click_on_the_sign_before_a_group_opens_it`);
  `frontend/test/filetree.test.ts` has the letters and the words; the
  smoke checks `consistency.the_accent_is_on_focus_and_selection_only`
  and `consistency.a_conversation_in_the_project_sidebar_has_its_sign`
  are new, and `agent.a_group_of_tool_calls_opens` clicks on the sign.

### Stage 3

- **Names.** `tab_title(buffer)` in `rig/window.py` is what a tab and a
  row of the project sidebar say: the buffer's local `tab_title`, a text
  or a function of the buffer, or its name. The terminal panel's tabs, the
  main area's tabs and the project sidebar use it; `_tab_title` of
  `rig/panels.py` is gone. A tab is sent `name` as well as `title`, and a
  row `title` as well as `name`, which stays what `buffers.switch` is
  given. The name is the tooltip, where the buffer has no file.
- **Internal buffers.** A buffer whose name begins and ends with a star,
  that visits no file, holds nothing, and is not a conversation, a
  terminal or one that names itself (`_empty_and_internal` in
  `rig/workbench.py`) is not listed, unless the focused window shows it.
  The rows are worked out at each sync and sent when they change, so one
  that fills or empties comes or goes with no other signal.
- **The recovery.** `Frame.show_message` takes buttons, each a label and a
  command, sent as a fourth element of `message`. The Electron frontend
  draws such a message as a notice: a toast that a click reaches, with a
  button for each and "Dismiss", which stays until one is pressed. The
  journal's offer is "Unsaved text from 2 buffers was kept when the
  editor last stopped." with "Recover…", to a frontend that draws the
  workbench, and the old message with ": M-x recover" to another.
- **The search field** has a magnifier and "Search everything" in `dim`,
  which stage 6 holds to 4.5:1 (the `placeholder` face is not). The
  window's title had the project's name already ("alpha - Rig").
- Not done: the modeline still says the buffer's name; the plan did not
  ask for it.
- Tests: `tests/test_agent.py` (a conversation's row and tab say
  "Scripted agent"), `tests/test_workbench.py` (`*scratch*` comes and
  goes), `tests/test_tabs.py` (a tab's `name`), `tests/test_journal.py`
  (`test_a_frontend_that_draws_the_workbench_is_offered_a_button`); the
  smoke checks `consistency.a_conversations_row_says_its_title`,
  `consistency.the_search_field_has_its_placeholder` and
  `consistency.a_notice_has_its_buttons_and_is_dismissed`, and
  `step11.unsaved_text_is_offered_after_the_engine_dies` now expects the
  notice. No smoke check found a view by its tab's text, so none needed
  changing.

### Stage 4

- **The column.** `COLUMN = 90` in `rig/std/agent.py`. A conversation's
  buffer has the local `max_columns`, which `win_info` sends beside
  `max_width`: the same cap, in `ch` of the window's face, since `max_width`
  is in ems and a conversation's font has varying widths. `CELL_WIDTH` is
  `COLUMN`, for the terminal frontend; in the Electron frontend the cell,
  in a view whose text is capped, is as wide as the column and has its
  left edge (`.rig-capped .rig-inline-centred`).
- **The user's messages** are `{ fg = "fg", bg = "bg-raised" }`, and the
  face is one of `[check] text`. In eight themes the theme's own text
  colour is under 4.5:1 on that ground (the Solarized ports, Tokyo Night,
  Abyss), and `tests/data/theme_contrast.toml` lists them with the figure.
- **The room** is `ROOM_SMALL, ROOM, ROOM_LARGE = 0.25, 0.5, 1.0` in
  `rig/agent/transcript.py`. The values moved to the nearest step: the
  box's indent 0.7 and the message's 0.6 to 0.5; the room inside the box,
  0.3, and inside a message, 0.35, to 0.25; "Worked for", 0.6, to 0.5.
  `ROOM_LARGE` is not used yet.
- **The rings.** Each has its percentage as its text, drawn after the ring
  ("◔ 26%"). The plan's ring is the last item of the cell's row, and the
  cell's `below` is empty in a conversation. A grey ring has no figure.
- Tests: `tests/test_agent.py` (the cell's row and width, and the plan's
  ring in the row, in three tests), `tests/test_agent_quota.py` (the
  percentage), `tests/test_agent_transcript.py` (the room); the smoke
  checks `agent.a_grey_ring_of_the_plan_is_last_in_the_cells_row` (in
  place of the one under the cell) and
  `agent.the_conversation_is_a_column_of_90_and_the_cell_is_its_width`.
  The smoke's window is narrower than 90 columns, so the check measures
  the cap that is set, not a line that it stops. `agent.input_cell_is_in_the_middle_of_its_line` is
  now `agent.input_cell_is_as_wide_as_its_line`. A side of the cell's row
  clips what it holds, for its ellipsis; it clips 6 pixels outside its box,
  with padding and a margin that cancel, so that the plan's ring, at the
  row's right edge, keeps its box of 24 by 24 pixels.

### Stage 5

- **The focused window.** Every window's active tab has a line along its
  top: the accent's in the window that holds the focused view
  (`.rig-window:has(.rig-view.rig-focused)`), which a conversation's cell
  is too, and the border's in the others. Their text was not dimmed, and
  is not.
- **Icons.** `SYMBOLS` and `symbolElement` in `icons.ts`, beside the
  file icons that were there: strokes in a 16 by 16 box, one width (1.3),
  drawn for Rig. The tools of the file tree (new file, new folder, read
  again, fold all) and of the git panel (commit, ask again), the project
  sidebar's +, a panel's tools and a tab's ×, the copy button, the field's
  magnifier and a conversation's bubble are symbols of the set, and the
  meta bar's toggles, which were drawn already, have its width of stroke.
  The file tree's twists stay ▸ and ▾, as a conversation's are.
- **The outline of a conversation.** A turn is its first words, and the
  time it was sent where two begin alike (`Entry.sent`, set by
  `Transcript.user`). A tool call is the words of its line, and its kind is
  `tool-read`, `tool-execute` and so on, which the outline draws as the
  kind's symbol. `outline.described` calls it a "tool call".
- **The git panel** lists the files of a section as a tree (`treeOf` in
  `gitlines.ts`): a line for each directory, directories before files, a
  file under one by its name and indented. A directory folds with `TAB`,
  `RET` or a click; its fold is the frontend's for the session, as the
  engine keeps only the sections'. `s`, `u` and `k` do nothing on a
  directory: `git add -- dir` would stage the untracked files of a
  directory as well as its changes. A name is cut in its middle, with CSS:
  the start gives way, and the last ten characters stay.
- Tests: `frontend/test/gitlines.test.ts` (the tree, its order, its folds),
  `frontend/test/icons.test.ts` (every tool kind has a symbol),
  `tests/test_agent_transcript.py` and `tests/test_agent.py` (the
  outline's rows and kinds); the smoke checks
  `consistency.only_the_focused_windows_tab_has_the_accent` and
  `consistency.the_sidebars_tools_are_drawn_symbols`. Two git checks
  changed with the tree: the check of the panel's keys moves onto the
  first file's line, past its directories, and the check of a commit
  brings the commit's row into view before it clicks, as the panel is two
  lines longer.

### Stage 6

- `base.toml` has `[check] text`: the faces that draw text to read in the
  interface. They are `dim`, `info`, `sidebar-heading`, `modeline-name`,
  `modeline-dim`, the text of the bars and the popups (`metabar`,
  `sidebar`, `statusbar`, `tabbar`, `tab`, `tab-active`, `popup`,
  `popup-note`, `toast`, `input`), `hue-grey`, the conversation's
  `agent-tool`, `agent-thought`, `agent-quote` and `agent-mark`, and the
  notebook's notes, markers and counts. The faces of the code, such as
  `comment`, and the gutter are left to the theme.
- A face of that list under 4.5 to 1 is blended toward the theme's text
  colour by the least amount, in hundredths, that reaches 4.5
  (`themes.toward_legible`; THEMES T7a). A face is raised no further than
  the text colour, so where that is itself under 4.5 on the face's ground
  (Solarized's body text is 4.13), the face stops there and the check
  reports it. Such a repair has `kind == "text"` in `Report.repairs`; a
  shipped theme still needs no repair of a pair (T7).
- In doom-nord-light, `dim` is #60687a (4.59 to 1), in place of #aebacf
  (1.61 to 1), as the plan said.
- `tests/data/theme_contrast.toml` no longer lists the faces that are now
  raised. It lists 48 faces that are text and could be raised only as far
  as the theme's text colour.
- Every control that a click hits takes a click over a box of at least 24
  by 24 pixels, centred on it: the copy button, the rings and the menus of
  the cell, a tab's × and its tools, the meta bar's toggles, the sidebars'
  tools, the media tools and the settings' ×. The box is a `::before` that
  draws nothing and takes no room. A control looks as it did, and a line
  with a button in it is no taller, which the view's fixed line height
  needs. Two things did change, where a box alone was not enough: the
  sidebars' tools and a panel's tab tools, which stand side by side, are
  each at least 24 pixels wide, so that one's box is not under the next;
  a tab's × and tools are 24 pixels tall themselves, because a strip of
  tabs clips what is outside it, so both strips of tabs are a few pixels
  taller; and a panel at the bottom has 3 pixels of padding at the top of
  its strip, where the grip that resizes it lies.
- Tests: `tests/test_theme_format.py` has the raise and its limit;
  `tests/test_theme_files.py` allows the text repairs in shipped themes;
  three smoke checks (`a11y.the_cells_controls_are_24_by_24`,
  `a11y.a_tabs_close_button_is_24_by_24` and
  `a11y.the_meta_bars_toggles_are_24_by_24`) hit each control that is
  shown 11.5 pixels from its middle, in each of the four directions.

The faces that were raised, with the contrast before and after on the
ground that each is drawn on. 19 themes needed none:
modus-operandi, modus-operandi-deuteranopia, modus-operandi-tinted, modus-operandi-tritanopia, modus-vivendi, modus-vivendi-deuteranopia, modus-vivendi-tinted, modus-vivendi-tritanopia, vscode-cpp-dark, vscode-cpp-dark-2017, vscode-dark-2026, vscode-dark-modern, vscode-dark-plus, vscode-dark-vs, vscode-hc-dark, vscode-hc-light, vscode-light-2026, vscode-monokai-dimmed, vscode-red.

| Theme | Faces | Before | After |
|---|---|---|---|
| cyberpunk | `hue-grey`, `sidebar-heading`, `tab`, `tabbar` | #898989 (4.05) | #929292 (4.55) |
| cyberpunk | `modeline-dim`, `modeline-name` | #4c83ff (3.61) | #7099f3 (4.54) |
| cyberpunk | `popup`, `toast` | #ffff00 (3.24) | #242400 (4.55) |
| dark | `modeline-dim` | #8c8c8c (3.75) | #9b9b9b (4.54) |
| doom-dracula | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #6272a4 (3.03) | #8491b6 (4.55) |
| doom-dracula | `hue-grey` | #6272a4 (3.45) | #7886b0 (4.51) |
| doom-dracula | `statusbar` | #6272a4 (3.15) | #808db4 (4.51) |
| doom-gruvbox | `agent-mark`, `agent-tool`, `dim` | #7c6f64 (3.03) | #9b8d7a (4.55) |
| doom-gruvbox | `agent-quote`, `agent-thought`, `notebook-count`, `notebook-marker`, `notebook-note` | #928374 (4.02) | #9b8c7a (4.51) |
| doom-gruvbox | `hue-grey` | #7c6f64 (3.37) | #928574 (4.55) |
| doom-gruvbox | `sidebar-heading` | #928374 (4.47) | #938475 (4.53) |
| doom-gruvbox-light | `agent-thought` | #a89984 (2.45) | #756c5f (4.55) |
| doom-gruvbox-light | `popup-note` | #79740e (3.87) | #6e6912 (4.53) |
| doom-monokai-classic | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #555556 (2.00) | #8e8e8d (4.53) |
| doom-monokai-classic | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #767679 (3.28) | #8f8f90 (4.60) |
| doom-monokai-classic | `hue-grey` | #555556 (2.25) | #868685 (4.60) |
| doom-monokai-classic | `sidebar-heading` | #767679 (3.70) | #868688 (4.62) |
| doom-monokai-classic | `tab` | #556172 (2.67) | #7e8792 (4.61) |
| doom-nord | `agent-mark`, `agent-tool`, `dim` | #4c566a (1.69) | #969ca9 (4.53) |
| doom-nord | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #9099ab (4.36) | #939cad (4.52) |
| doom-nord | `agent-thought` | #707888 (2.81) | #959ca8 (4.52) |
| doom-nord | `hue-grey` | #4c566a (1.90) | #8c93a1 (4.54) |
| doom-nord | `popup-note` | #5d80ae (3.44) | #7895bb (4.54) |
| doom-nord | `tab` | #5e81ac (3.47) | #7895b9 (4.53) |
| doom-nord-light | `agent-mark`, `agent-tool`, `dim` | #aebacf (1.61) | #60687a (4.59) |
| doom-nord-light | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #60728c (4.03) | #5a6a83 (4.51) |
| doom-nord-light | `agent-thought` | #8b95a6 (2.48) | #616979 (4.53) |
| doom-nord-light | `hue-grey` | #aebacf (1.45) | #5a6274 (4.53) |
| doom-nord-light | `modeline-dim` | #6d7380 (3.73) | #606674 (4.51) |
| doom-nord-light | `sidebar-heading` | #60728c (3.63) | #55637a (4.50) |
| doom-one | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #5b6268 (2.26) | #8c939d (4.52) |
| doom-one | `hue-grey`, `tab` | #5b6268 (2.51) | #848b94 (4.51) |
| doom-one-light | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #9ca0a4 (2.52) | #707379 (4.55) |
| doom-one-light | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #85888b (3.41) | #707377 (4.56) |
| doom-one-light | `hue-grey` | #9ca0a4 (2.31) | #6a6d73 (4.55) |
| doom-one-light | `modeline-dim` | #6c6e74 (4.12) | #66686e (4.50) |
| doom-one-light | `popup-note` | #b751b6 (3.49) | #964b98 (4.52) |
| doom-one-light | `sidebar-heading` | #85888b (3.13) | #6b6d72 (4.54) |
| doom-one-light | `tab` | #c6c7c7 (1.49) | #6b6d72 (4.54) |
| doom-solarized-dark | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #405a61 (2.04) | #7f9193 (4.56) |
| doom-solarized-dark | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #788484 (3.88) | #809091 (4.52) |
| doom-solarized-dark | `hue-grey` | #405a61 (2.28) | #75888b (4.51) |
| doom-solarized-dark | `modeline-dim` | #5c7378 (3.13) | #7a8d8f (4.52) |
| doom-solarized-dark | `popup-note` | #6c71c4 (3.83) | #7883ad (4.51) |
| doom-solarized-dark | `sidebar-heading` | #788484 (4.34) | #7a8787 (4.51) |
| doom-solarized-dark | `tab` | #657b83 (3.76) | #74888c (4.51) |
| doom-solarized-light | `agent-mark`, `agent-tool`, `dim` | #d6d6d6 (1.35) | #5f747a (4.56) |
| doom-solarized-light | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #788484 (3.58) | #627479 (4.53) |
| doom-solarized-light | `agent-thought` | #96a7a9 (2.32) | #5f757b (4.51) |
| doom-solarized-light | `hue-grey` | #d6d6d6 (1.19) | #566c73 (4.52) |
| doom-solarized-light | `popup-note` | #6c71c4 (3.57) | #576b79 (4.53) |
| doom-solarized-light | `sidebar-heading` | #788484 (3.15) | #576c73 (4.51) |
| doom-solarized-light | `tab` | #7b8787 (3.03) | #576c73 (4.51) |
| doom-tokyo-night | `agent-thought` | #51587a (2.46) | #7a82a5 (4.53) |
| dracula | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #6272a4 (3.03) | #8491b6 (4.55) |
| dracula | `hue-grey` | #6272a4 (2.49) | #95a0bf (4.50) |
| dracula | `tabbar` | #bd93f9 (3.79) | #c9a7f8 (4.52) |
| gruvbox | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #7c6f64 (3.03) | #9b8d7a (4.55) |
| gruvbox | `hue-grey` | #7c6f64 (2.70) | #a49680 (4.53) |
| gruvbox | `modeline-dim`, `modeline-name` | #d5c4a1 (3.80) | #e6d6ae (4.53) |
| gruvbox | `statusbar` | #a89984 (4.17) | #afa089 (4.53) |
| gruvbox-dark-hard | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #7c6f64 (3.37) | #928574 (4.55) |
| gruvbox-dark-hard | `hue-grey` | #7c6f64 (2.70) | #a49680 (4.53) |
| gruvbox-dark-hard | `modeline-dim`, `modeline-name` | #d5c4a1 (3.80) | #e6d6ae (4.53) |
| gruvbox-dark-hard | `statusbar` | #a89984 (4.17) | #afa089 (4.53) |
| gruvbox-dark-medium | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #7c6f64 (3.03) | #9b8d7a (4.55) |
| gruvbox-dark-medium | `hue-grey` | #7c6f64 (2.70) | #a49680 (4.53) |
| gruvbox-dark-medium | `modeline-dim`, `modeline-name` | #d5c4a1 (3.80) | #e6d6ae (4.53) |
| gruvbox-dark-medium | `statusbar` | #a89984 (4.17) | #afa089 (4.53) |
| gruvbox-dark-soft | `agent-mark`, `agent-thought`, `agent-tool`, `dim`, `hue-grey` | #7c6f64 (2.70) | #a49680 (4.53) |
| gruvbox-dark-soft | `modeline-dim`, `modeline-name` | #d5c4a1 (3.80) | #e6d6ae (4.53) |
| gruvbox-dark-soft | `statusbar` | #a89984 (4.17) | #afa089 (4.53) |
| gruvbox-light-hard | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #a89984 (2.52) | #786e62 (4.53) |
| gruvbox-light-hard | `hue-grey` | #a89984 (2.21) | #6e655a (4.55) |
| gruvbox-light-hard | `modeline-dim`, `modeline-name` | #504945 (4.05) | #48423f (4.53) |
| gruvbox-light-hard | `popup-note` | #79740e (3.55) | #686319 (4.52) |
| gruvbox-light-hard | `statusbar` | #7c6f64 (3.55) | #695f57 (4.54) |
| gruvbox-light-medium | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #a89984 (2.45) | #766c60 (4.53) |
| gruvbox-light-medium | `hue-grey` | #a89984 (2.21) | #6e655a (4.55) |
| gruvbox-light-medium | `modeline-dim`, `modeline-name` | #504945 (4.05) | #48423f (4.53) |
| gruvbox-light-medium | `popup-note` | #79740e (3.55) | #686319 (4.52) |
| gruvbox-light-medium | `statusbar` | #7c6f64 (3.55) | #695f57 (4.54) |
| gruvbox-light-soft | `agent-mark`, `agent-thought`, `agent-tool`, `dim`, `hue-grey` | #a89984 (2.21) | #6e655a (4.55) |
| gruvbox-light-soft | `modeline-dim`, `modeline-name` | #504945 (4.05) | #48423f (4.53) |
| gruvbox-light-soft | `popup-note` | #79740e (3.55) | #686319 (4.52) |
| gruvbox-light-soft | `statusbar` | #7c6f64 (3.55) | #695f57 (4.54) |
| leuven | `agent-thought` | #a0a1a7 (2.58) | #75767a (4.54) |
| leuven | `modeline-dim` | #85ceeb (3.64) | #b3e1f3 (4.53) |
| leuven | `popup-note` | #818181 (3.64) | #717171 (4.56) |
| leuven-dark | `agent-mark`, `agent-quote`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #848088 (4.11) | #8b878f (4.52) |
| leuven-dark | `agent-thought` | #767283 (3.42) | #8a8795 (4.53) |
| leuven-dark | `hue-grey`, `sidebar-heading`, `tab`, `tabbar` | #848088 (3.46) | #98959c (4.54) |
| leuven-dark | `modeline-dim` | #7e311e (3.81) | #672d21 (4.52) |
| light | `hue-grey`, `sidebar-heading` | #6e7781 (4.13) | #68717b (4.50) |
| light | `modeline-dim` | #6e7781 (3.53) | #5e666f (4.52) |
| light | `popup-note`, `tabbar` | #6e7781 (4.27) | #6a737d (4.52) |
| material | `popup-note` | #b0bec5 (1.76) | #263238 (3.93) |
| material-light | `agent-mark`, `agent-quote`, `agent-thought`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #607d8b (4.19) | #5c7785 (4.54) |
| material-light | `hue-grey`, `sidebar-heading`, `tab`, `tabbar` | #607d8b (3.92) | #59737f (4.51) |
| material-light | `popup`, `popup-note`, `toast` | #607d8b (3.02) | #4c606a (4.55) |
| moe-dark | `agent-mark`, `agent-quote`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #929292 (4.24) | #979797 (4.52) |
| moe-dark | `agent-thought` | #6c6c6c (2.51) | #979797 (4.52) |
| moe-dark | `hue-grey`, `sidebar-heading` | #929292 (3.66) | #a3a3a3 (4.51) |
| moe-dark | `popup`, `toast` | #5fafd7 (3.41) | #b2c2c9 (4.54) |
| moe-dark | `popup-note` | #ef2929 (2.72) | #d49292 (4.51) |
| moe-dark | `tab` | #b2b2b2 (3.92) | #bfbfbf (4.53) |
| moe-light | `agent-mark`, `agent-quote`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #767676 (4.45) | #757575 (4.51) |
| moe-light | `agent-thought` | #b2b2b2 (2.08) | #757575 (4.51) |
| moe-light | `hue-grey`, `sidebar-heading` | #767676 (3.08) | #5f5f5f (4.33) |
| moe-light | `modeline-dim` | #ffffff (2.44) | #5f5f5f (2.61) |
| moe-light | `popup-note` | #ef2929 (1.46) | #fad7d1 (4.56) |
| moe-light | `tab` | #8a8a8a (2.34) | #5f5f5f (4.33) |
| moe-light | `tabbar` | #87875f (2.51) | #5f5f5f (4.33) |
| monokai | `agent-mark`, `agent-thought`, `agent-tool`, `dim`, `statusbar` | #75715e (3.03) | #928f7f (4.57) |
| monokai | `hue-grey` | #75715e (2.61) | #9c9a8a (4.51) |
| monokai | `sidebar-heading`, `tab`, `tabbar` | #8f908a (3.97) | #9a9a94 (4.52) |
| sanityinc-solarized-dark | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #586e75 (2.79) | #7f9093 (4.51) |
| sanityinc-solarized-dark | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note`, `tab` | #657b83 (3.37) | #7e9093 (4.50) |
| sanityinc-solarized-dark | `hue-grey`, `tabbar` | #586e75 (2.42) | #839496 (4.11) |
| sanityinc-solarized-dark | `modeline-dim` | #698184 (3.14) | #839496 (4.11) |
| sanityinc-solarized-dark | `modeline-name` | #d33682 (2.86) | #839496 (4.11) |
| sanityinc-solarized-dark | `popup`, `toast` | #839496 (2.93) | #5c7479 (4.60) |
| sanityinc-solarized-dark | `popup-note` | #859900 (2.97) | #607a0f (4.54) |
| sanityinc-solarized-dark | `sidebar-heading` | #657b83 (2.92) | #839496 (4.11) |
| sanityinc-solarized-light | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #93a1a1 (2.48) | #657b83 (4.13) |
| sanityinc-solarized-light | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note`, `tab` | #839496 (2.93) | #657b83 (4.13) |
| sanityinc-solarized-light | `hue-grey`, `tabbar` | #93a1a1 (2.18) | #657b83 (3.64) |
| sanityinc-solarized-light | `metabar` | #2aa198 (2.58) | #657b83 (3.64) |
| sanityinc-solarized-light | `popup`, `toast` | #657b83 (3.37) | #7f9093 (4.51) |
| sanityinc-solarized-light | `sidebar-heading` | #839496 (2.58) | #657b83 (3.64) |
| sanityinc-tomorrow-blue | `agent-mark`, `agent-quote`, `agent-thought`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #7285b7 (4.20) | #798bbb (4.54) |
| sanityinc-tomorrow-blue | `hue-grey`, `sidebar-heading` | #7285b7 (3.77) | #8394c0 (4.56) |
| sanityinc-tomorrow-blue | `statusbar`, `tab`, `tabbar` | #7285b7 (3.35) | #8e9dc5 (4.53) |
| sanityinc-tomorrow-bright | `modeline-name`, `tab-active` | #c397d8 (4.18) | #c7a0da (4.53) |
| sanityinc-tomorrow-day | `agent-mark`, `agent-quote`, `agent-thought`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #8e908c (3.22) | #767774 (4.51) |
| sanityinc-tomorrow-day | `hue-grey`, `sidebar-heading` | #8e908c (3.01) | #71726f (4.52) |
| sanityinc-tomorrow-day | `metabar` | #3e999f (3.13) | #447a7d (4.53) |
| sanityinc-tomorrow-day | `modeline-dim` | #767675 (3.13) | #5d5d5c (4.54) |
| sanityinc-tomorrow-day | `modeline-name`, `tab-active` | #8959a8 (3.56) | #6d537e (4.53) |
| sanityinc-tomorrow-day | `popup-note` | #718c00 (2.65) | #596134 (4.54) |
| sanityinc-tomorrow-day | `tab`, `tabbar` | #8e908c (2.80) | #6c6d6b (4.52) |
| sanityinc-tomorrow-eighties | `hue-grey`, `sidebar-heading` | #999999 (4.43) | #9b9b9b (4.55) |
| sanityinc-tomorrow-eighties | `modeline-dim` | #a7a7a7 (3.30) | #c3c3c3 (4.50) |
| sanityinc-tomorrow-eighties | `modeline-name`, `tab-active` | #cc99cc (3.40) | #ccc0cc (4.53) |
| sanityinc-tomorrow-eighties | `popup-note` | #99cc99 (4.33) | #aaccaa (4.51) |
| sanityinc-tomorrow-eighties | `statusbar`, `tab`, `tabbar` | #999999 (4.05) | #a2a2a2 (4.52) |
| sanityinc-tomorrow-night | `modeline-dim` | #9a9e9e (4.16) | #a1a5a4 (4.52) |
| sanityinc-tomorrow-night | `modeline-name`, `tab-active` | #b294bb (4.21) | #b59cbd (4.54) |
| solarized-dark | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #586e75 (2.79) | #7f9093 (4.51) |
| solarized-dark | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #657b83 (3.37) | #7e9093 (4.50) |
| solarized-dark | `hue-grey` | #586e75 (2.62) | #839496 (4.45) |
| solarized-dark | `sidebar-heading` | #657b83 (3.16) | #839496 (4.45) |
| solarized-dark | `tab` | #586e75 (2.42) | #839496 (4.11) |
| solarized-dark-high-contrast | `agent-mark`, `agent-thought`, `agent-tool`, `dim`, `statusbar` | #637a81 (3.50) | #788c91 (4.51) |
| solarized-dark-high-contrast | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #5f757d (3.27) | #788c91 (4.51) |
| solarized-dark-high-contrast | `hue-grey` | #637a81 (3.31) | #7d9195 (4.54) |
| solarized-dark-high-contrast | `modeline-dim` | #647f84 (3.26) | #839699 (4.50) |
| solarized-dark-high-contrast | `sidebar-heading` | #5f757d (3.09) | #7e9195 (4.55) |
| solarized-dark-high-contrast | `tab` | #637a81 (3.07) | #839699 (4.50) |
| solarized-light | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #93a1a1 (2.48) | #657b83 (4.13) |
| solarized-light | `hue-grey` | #93a1a1 (2.33) | #657b83 (3.88) |
| solarized-light | `popup-note` | #2aa198 (2.58) | #657b83 (3.64) |
| solarized-light | `tab` | #93a1a1 (2.18) | #657b83 (3.64) |
| solarized-light-high-contrast | `agent-mark`, `agent-thought`, `agent-tool`, `dim` | #99a7a7 (2.43) | #65787f (4.51) |
| solarized-light-high-contrast | `hue-grey` | #99a7a7 (2.29) | #60747b (4.52) |
| solarized-light-high-contrast | `modeline-name`, `popup`, `toast` | #5e747b (4.29) | #5b7078 (4.53) |
| solarized-light-high-contrast | `popup-note` | #0a9189 (3.37) | #467479 (4.53) |
| solarized-light-high-contrast | `tab` | #99a7a7 (2.16) | #5c7078 (4.52) |
| spacemacs-dark | `agent-mark`, `agent-tool`, `dim` | #686868 (2.55) | #919191 (4.50) |
| spacemacs-dark | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #909091 (4.45) | #919192 (4.51) |
| spacemacs-dark | `agent-thought` | #2aa1ae (4.44) | #31a2ae (4.50) |
| spacemacs-dark | `hue-grey`, `tab` | #686868 (2.90) | #888888 (4.56) |
| spacemacs-dark | `modeline-dim` | #878788 (4.42) | #89898a (4.54) |
| spacemacs-dark | `popup-note` | #ce537a (3.08) | #bc8f9d (4.52) |
| spacemacs-light | `agent-mark`, `agent-tool`, `dim` | #a094a2 (2.73) | #7d6d84 (4.50) |
| spacemacs-light | `agent-quote`, `notebook-count`, `notebook-marker`, `notebook-note` | #8a7c90 (3.68) | #7d6d84 (4.50) |
| spacemacs-light | `agent-thought` | #2aa1ae (2.73) | #4d7389 (4.50) |
| spacemacs-light | `hue-grey`, `tab` | #a094a2 (2.43) | #74647d (4.56) |
| spacemacs-light | `modeline-dim` | #8c7f95 (3.01) | #71617c (4.54) |
| spacemacs-light | `popup`, `toast` | #8c799f (3.01) | #705d7d (4.53) |
| spacemacs-light | `popup-note` | #ba2f59 (4.42) | #b5315a (4.53) |
| spacemacs-light | `sidebar-heading` | #8a7c90 (3.28) | #75647d (4.55) |
| vscode-abyss | `agent-thought` | #384887 (2.29) | #5a78bb (4.54) |
| vscode-cpp-light | `popup-note` | #717171 (4.40) | #6f6f6f (4.53) |
| vscode-cpp-light-2017 | `popup-note` | #717171 (4.40) | #6f6f6f (4.53) |
| vscode-kimbie-dark | `agent-thought` | #a57a4c (4.49) | #a57b4d (4.53) |
| vscode-light-modern | `modeline-dim` | #747474 (4.40) | #727272 (4.53) |
| vscode-light-plus | `popup-note` | #717171 (4.40) | #6f6f6f (4.53) |
| vscode-light-vs | `popup-note` | #717171 (4.40) | #6f6f6f (4.53) |
| vscode-monokai | `agent-thought` | #88846f (3.95) | #928e7b (4.51) |
| vscode-quiet-light | `agent-mark`, `agent-quote`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #717171 (4.48) | #707070 (4.54) |
| vscode-quiet-light | `agent-thought` | #aaaaaa (2.13) | #707070 (4.54) |
| vscode-quiet-light | `popup-note` | #717171 (4.40) | #6f6f6f (4.53) |
| vscode-solarized-dark | `agent-thought` | #586e75 (2.79) | #7f9093 (4.51) |
| vscode-solarized-light | `agent-thought` | #93a1a1 (2.48) | #657b83 (4.13) |
| vscode-tomorrow-night-blue | `agent-thought` | #7285b7 (4.20) | #798bbb (4.54) |
| zenburn | `agent-mark`, `agent-quote`, `agent-tool`, `dim`, `notebook-count`, `notebook-marker`, `notebook-note` | #989890 (3.63) | #ababa1 (4.55) |
| zenburn | `agent-thought` | #7f9f7f (3.59) | #99b095 (4.51) |
| zenburn | `modeline-dim` | #718a71 (3.76) | #829780 (4.51) |
| zenburn | `popup-note` | #dfaf8f (4.16) | #deba9e (4.53) |
| zenburn-high-contrast | `statusbar` | #5f7f5f (4.04) | #6a8769 (4.55) |
| zenburn-light | `agent-thought` | #487549 (4.06) | #466d45 (4.50) |
| zenburn-light | `modeline-dim` | #718f6c (3.09) | #5e7157 (4.55) |
| zenburn-light | `popup-note` | #93421c (4.08) | #85401f (4.51) |
