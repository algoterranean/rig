# The consistency of the interface

Status: being built. Stage 1 is built (section 9). It was written on 2026-12-12 from a review of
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

