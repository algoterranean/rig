# Rules for the interface

Status: in force, 2026-12-12. Every change to the Electron interface follows
these rules, and so does every change to the words that the engine gives
the interface. `CLAUDE.md` points here.

This document holds the rules that apply to every part of the interface.
The documents of each feature (WORKSPACE, KEYMENUS, SETTINGS, ACP and the
others) say what a feature does. This one says how anything in the
interface looks, reads and behaves.

The rules have numbers, such as C3 or K5, so that a review, a pull request
or a commit can cite the rule that it follows or breaks. A rule's number is
never given to another rule. A rule that is withdrawn keeps its number and
is marked as withdrawn.

## 1. How to use this document

- **Read sections 4 and 5 before you design any part of the interface.**
  They hold the principles and the tokens. Then read the parts of sections
  6 to 11 that your change touches: the layout, the components, input,
  words, accessibility and platforms.
- **Use section 12 as the check before a pull request.** It lists the
  questions that a reviewer asks.
- **The owner's decisions win.** Where a feature's document records a
  decision of the owner that differs from a rule here, the decision holds,
  and the feature's document says so. doc/CONSISTENCY.md section 6 holds
  such decisions. One example is Q2: a conversation in the project sidebar
  keeps the accent's colour, against C3.
- **A rule that does not fit is changed here first.** Do not break a rule
  quietly. If a design needs to break one, propose the change to this
  document in the same pull request, and say why.
- **The interface of today does not yet follow every rule.** Section 13
  lists the known departures. Do not copy a pattern because it is already
  in the code. Copy it because a rule here asks for it.

## 2. Who the interface is for

The user is a programmer who spends the whole working day in Rig. Two kinds
of work fill that day.

- **Editing.** The user writes and reads code and prose, mostly with the
  keyboard, with the habits of Emacs. The layout of the frame is that of VS
  Code (WORKSPACE 1), so that a user of VS Code finds their way around.
- **Supervising agents.** The user runs many conversations with agents at
  once, answers their requests, and reviews what they changed
  (doc/SUPERVISION.md). Attention is the scarce resource here, and the
  interface must spend it carefully.

So the interface is a professional tool for long sessions, used by an
expert. It favours density, speed and predictability over decoration and
guidance. It still lets a user find what they do not know: a menu, a
palette or a key menu shows every command, so that nobody has to remember
one (KEYMENUS 1).

## 3. Sources

These are the guidelines that the rules come from. A source that is marked
"fetched" was read on 2026-12-12 for this document. The others are cited as
they are generally known.

| Source | What the rules take from it | |
|---|---|---|
| Nielsen, "10 usability heuristics for user interface design" (1994, revised 2020) | Visibility of status, consistency, recognition rather than recall, error recovery, minimalism. | |
| Nielsen, "Response times: the 3 important limits" (1993), and NN/g, "Progress indicators make a slow system less insufferable" | 0.1, 1 and 10 seconds; when to show which kind of progress. | fetched |
| NN/g, "Error-message guidelines" | What an error message must say, and where it goes. | fetched |
| NN/g, "UI accelerators" | Keys for the frequent actions, shown where the action is. | fetched |
| W3C, WCAG 2.2, and "What's new in WCAG 2.2" | Contrast, colour, keyboard access, focus, the size of targets. Level AA is the floor. | fetched |
| W3C, ARIA Authoring Practices Guide: tree view, listbox, tabs, menu | The keys and roles of trees and lists. | fetched |
| Microsoft, "UX guidelines" for VS Code extensions: sidebars, views, status bar, notifications, command palette | Where a thing goes in a VS Code frame; how loud a notice may be. | fetched |
| Apple, Human Interface Guidelines for macOS: sidebars, motion, menus, symbols | Disclosure triangles, title case in menus, the ellipsis, Reduce Motion. | fetched in part |
| Raskin, "The humane interface" (2000), and Raskin, "Never use a warning when you mean undo" (A List Apart, 2007) | Habituation; undo in place of a confirmation; modes. | fetched |
| Adamczyk and Bailey, "If not now, when?" (CHI 2004); Iqbal and Bailey (CHI 2005, 2006) | An interruption at the boundary of a task costs less. | fetched |
| The Gestalt principles of grouping | Proximity, similarity, common region. | |
| Fitts's law | A target that is used often should be large or at an edge. | |
| Bringhurst, "The elements of typographic style" | The length of a line of prose. | |
| Tufte, "The visual display of quantitative information" | Spend ink on data, not on decoration. | |

## 4. Principles

The principles come first because the rules after them apply them. When
two rules seem to disagree, the principle that comes earlier in this list
decides.

**P1. The engine says what, and the frontend says how.** The engine owns
every fact, every word, every number and every action. The frontend draws
them, and it chooses the icons, the sizes and the colours (CONSISTENCY 4,
WORKSPACE W2, KEYMENUS K2). A word that a frontend makes up is a word that
the terminal frontend does not say, and the two then disagree.

**P2. Every action is a command.** A button, a row's context menu, a drag
and a key all run a named command in the engine. Anything that the mouse
can do, a key and a line of Python can do too (WORKSPACE 1). A feature that
works only with the mouse is not finished.

**P3. One signal has one meaning.** A colour, a sign, an icon, a word and a
position each mean one thing everywhere. A user learns a signal once and
then trusts it everywhere (CONSISTENCY 1).

**P4. Each fact is said once, in one place, in one form.** If two places
show the same fact, one of them is removed, or the two are given different
jobs: a summary and its detail. Each form of a fact, such as a count of
tokens, is made by one function.

**P5. The content comes first, and the chrome recedes.** The text, the
conversation and the diff are what the user came for. The bars, the
sidebars and the borders are quiet: low contrast against each other,
little colour, and no motion. Colour and weight are saved for what needs
attention.

**P6. Speed is part of the design.** A keystroke shows its result within
one display frame (FRONTEND 1). Anything that answers within 0.1 seconds
feels direct. A design that needs a slower round trip for every key is the
wrong design.

**P7. Undo is better than a question.** Do the action, and make it easy to
undo. Ask before an action only when it cannot be undone (F6).

**P8. Attention is spent carefully.** A quiet mark that is always up to
date comes before a loud one. A loud one, such as a bell, a toast or a
change of focus, is rationed (SUPERVISION 7).

**P9. Recognition, without slowing the expert.** Every command can be
found by reading: in a menu, the palette or a key menu, each with its key
beside it. The keys themselves are never slowed down by help that the
expert does not need.

**P10. Accessibility is the floor, not a feature.** WCAG 2.2 at level AA is
the minimum for the chrome. Section 10 lists the criteria that matter most
here.

## 5. Tokens

A token is a named value: a colour, a size, a space, an icon or a word.
Every use of such a value refers to its token (CONSISTENCY 4: "tokens
before uses").

**TK1. A literal value in a use is a defect.** The stylesheet holds no hex
colour, and a renderer module holds no colour at all. Sizes and spaces come
from the scales below. A word that the interface shows comes from the
engine, or from a constant that is named once.

**TK2. A new token is added in one place, with its meaning.** A colour is a
face in `rig/themes/base.toml`, with a row in THEMES 5. A space or a size
is a CSS custom property in `styles.css`. A word is an entry of the
glossary (section 9). A token is added only when no existing token already
means the same thing.

### 5.1 Colour

The theme gives every colour (doc/THEMES.md). The frontend receives each
face as a CSS custom property (`--rig-<face>`, THEMES 5.7) and uses only
those.

**C1. A colour comes from a face whose meaning fits the use.** Pick the
face whose row in THEMES 5 describes the thing you draw. Do not pick a face
because its colour looks right in one theme: in another theme it will
not.

**C2. A colour is never the only way to tell a state** (WCAG 1.4.1). A
state that a colour shows is also shown by a letter, a word, a shape or a
position. The file tree's dots get a letter (M, A, U, D) as well as their
colour (CONSISTENCY stage 2). A tooltip does not count as the second means,
because a user of the keyboard cannot open it.

**C3. The accent means "here".** It is used for the keyboard's focus, the
selection, and the current place in a list: the current project, the
current row of the outline, and the active tab of the focused window
(CONSISTENCY stage 2). It is not used for headings, for links in the
chrome, for names, or to make something look important. Q2 of CONSISTENCY
is the one recorded exception.

**C4. The colours of state have fixed meanings.**

| Face | Means | Never means |
|---|---|---|
| `error` | Something failed, or something will be lost. | Removed lines that are not a fault: use `diff-removed`. |
| `warning` | Something needs the user's attention soon. | A file that has changed: use `git-modified`. |
| `added` | Something new, or something that worked. | |
| `info` | A message that is neither good nor bad. | |
| `agent-asking` | An agent waits for the user. | |
| `agent-unguarded` | An agent acts without asking. | |

The faces of git (`git-modified` and the others) mean a file's state in git
and nothing else. The hues (`hue-red` and the others) are only for telling
kinds apart, such as the icons of the file tree, and never mean a state.

**C5. Dim means secondary, and never disabled.** `dim` is for what is said
but is less important: a header, a time, a count, a note. Something that
the user can click or open is drawn in the text's colour, not in `dim`
(CONSISTENCY stage 2, item 3). A control that cannot be used now is shown
as disabled (X4), which is a different treatment.

**C6. Text that the user reads is at least 4.5:1 against its ground** (WCAG
1.4.3). An icon, the edge of a control, a focus ring and any other mark that
is not text is at least 3:1 (WCAG 1.4.11). The theme checker enforces both
(`rig/display/themes.py`). A new face that draws text to read is added to
`[check] text` in `base.toml`, and a new face that only marks or fills is
added to `[check] not-text`. The checker then holds the face to its floor
in every theme.

**C7. A surface uses the faces of its region.** A sidebar's ground is
`sidebar`, a floating box's is `popup`, and a field's is `input`. A
component that sits inside a region does not bring a ground of its own,
unless it is raised above the region (X1).

**C8. Every change of colour is checked in four themes**: `dark`, `light`,
`doom-nord-light` (which the owner uses), and one high-contrast theme
(`vscode-hc-dark` or `vscode-hc-light`). A design that works in one theme
only is not finished.

### 5.2 Type

**T1. Two families.** Text that the user edits or reads as content (buffers,
conversations, the modeline's runs, code anywhere) is in the font of face
0, which is monospaced by default. The chrome (the meta bar, the sidebars,
the status bar, the tabs, toasts and notices, buttons and labels) is in
the system's font, `system-ui`. A third family is not added. Typeset maths
(doc/ACP.md M13) is the one exception: it is in the system's font for
maths, because no font of text has the symbols and the sizes that maths
needs.

**T2. Sizes are relative, and they come from one scale.** A size is a
multiple of face 0 (`em`), never a number of pixels, so that
`interface_scale` and the theme's size work on everything (FRONTEND 8.5).

| Step | Size | For |
|---|---|---|
| small | 0.85em | Secondary text in the chrome: counts, times, notes, the status bar. |
| body | 0.9em | The chrome's own text: rows of a sidebar, tabs, buttons, fields. |
| text | 1em | The content: buffers and conversations. |
| heading | 1.15em | A heading inside a view, such as a section of the settings view. |

A new size outside the scale needs a rule here first. Today the stylesheet
has several sizes between these steps (section 13). When you touch one of
them, move it to the nearest step.

**T3. Two weights.** Regular is for everything. Bold is for headings, the
active tab, a count that needs attention (WORKSPACE 5.3), and the tool of
a conversation's line of a tool call, and the verbs of a group's line
(ACP 10.9): what a reader scans a run of tool calls for. Weight is not
used for emphasis in the chrome otherwise, and italic is used only for the
theme's own faces, such as `comment`.

**T4. Numbers that change use tabular figures** (`font-variant-numeric:
tabular-nums`): counts, times, percentages and positions. A number then
does not make the text around it move as it changes.

**T5. Prose has a column.** Prose that the user reads, such as an agent's
answer, is at most 90 characters wide and centred in its window
(CONSISTENCY stage 4). Code is never wrapped to a column by the
interface.

**T6. A name that is too long is cut where it is least needed, and the
whole name is still available.** A path is cut in the middle, so that its
end shows (`src/…/gitlines.ts`). A title is cut at its end. The whole text
goes in the tooltip, and in the accessible name of the row.

### 5.3 Space

**S1. One scale of space, in em.** Every padding, margin and gap comes from
this scale.

| Token | Value | For |
|---|---|---|
| `--rig-space-1` | 0.25em | Between an icon and its label; inside a small control. |
| `--rig-space-2` | 0.5em | Between items of a row; the padding of a row; between paragraphs of a message. |
| `--rig-space-3` | 1em | Between groups; the padding of a floating box. |
| `--rig-space-4` | 2em | Between sections of a large view, such as the settings view. |

The tokens are custom properties of `:root` in `styles.css`, added with
the typeset tables of doc/ACP.md M12. Later changes move the values that
they touch onto the scale. The conversation's own scale (0.25, 0.5 and 1, CONSISTENCY stage
4) is the same scale.

**S2. Space shows what belongs together** (the Gestalt principle of
proximity). The space inside a group is smaller than the space between
groups. A border is added only where space alone cannot show the
grouping.

**S3. A row has a fixed height.** Rows of one list are all the same height,
so that the eye can scan them and the keys move by whole rows. A row is a
target for a click, so it is at least 24 pixels tall at a scale of 100
(K7).

**S4. Widths of regions are in em and are remembered.** A sidebar's width
is kept in em, per frame, by the engine (WORKSPACE 5.1), and a drag of its
edge changes it.

### 5.4 Shape

**SH1. Three radii.** 0 for the regions and anything that touches an edge
of a region; 3px for controls and rows (buttons, fields, chips, tabs); 6px
for floating boxes (popups, the prompt area, key menus, toasts). The
stylesheet has other radii today (section 13).

**SH2. Lines are one pixel, in `chrome-border` or `divider`.** A region is
divided from the next by one line. Lines are not doubled, so a box that
sits against a region's edge does not draw its own line there.

**SH3. Only what floats has a shadow.** A popup, the prompt area, a key
menu and a toast have the shadow of `shadow`. Nothing in a region has a
shadow.

### 5.5 Icons

**I1. One set of icons, drawn for Rig.** Icons are SVG paths in a 16 by 16
box, with one width of stroke, in `frontend/src/renderer/icons.ts`. They are
drawn for Rig in the manner of Apple's symbols, and none is copied from
another product (CONSISTENCY stage 5). A glyph of the font, such as ✓ or ⟳,
is not used as an icon in the chrome. The signs of folding, ▸ and ▾, are
an exception, because the terminal frontend draws them too.

**I2. An icon has one meaning in the whole interface.** Before you draw a
new icon, look in `icons.ts` for one that already means the same thing.
Do not give an existing icon a second meaning.

**I3. An icon in the chrome takes the colour of the text around it.** An
icon is coloured by a hue only where the hue tells kinds apart (the file
tree), or by a state face where it shows a state, with a second means
(C2).

**I4. An icon alone is a button only when it has an accessible name and a
tooltip.** The tooltip gives the name of the action and its key: "Toggle
the details sidebar (s-b)". An action that is not obvious from its icon
gets a label of words as well.

### 5.6 Motion

**M1. The interface does not move unless motion says something.** Motion is
allowed only for these purposes: to show where something came from or went
to (a panel that opens), to draw the eye to a change that is out of the way
(a row that was revealed, `rig-preview-here`), and to show that work goes on
(progress). Decoration does not move.

**M2. Motion is short.** A change of state, such as hover or a row that
opens, takes at most 150 ms. A box that appears or goes takes at most 200
ms. Nothing that the user waits on is slowed by an animation.

**M3. Text that the user types or reads is never animated.** The cursor
blinks, and nothing else in a buffer moves by itself. Scrolling follows the
user's own wheel and keys, and the frontend does not smooth it.

**M4. With Reduce Motion, nothing moves** (`prefers-reduced-motion:
reduce`, WCAG 2.3.3, Apple's HIG). Every animation and transition has a
rule in the stylesheet's block for that query that turns it off. The
change of state still happens, at once.

**M5. Nothing flashes more than three times in a second** (WCAG 2.3.1). The
visual bell flashes once.

## 6. Layout

The regions of the frame and their names are in `CLAUDE.md` and in
WORKSPACE 5. Use the names exactly, in words, identifiers and CSS
classes.

**L1. Each region has a job, and a thing goes in the region whose job it
is.**

| Region | Holds | Does not hold |
|---|---|---|
| meta bar | The search of everything; the toggles of the regions. | Status; messages; the tools of one view. |
| project sidebar | The projects, each with its own marks (unsaved buffers, sessions that wait). | Files; anything of one buffer. |
| details sidebar | What belongs to the project: the file tree, git, the open pull requests and the Linear tickets. | What belongs to the focused buffer. |
| options sidebar | What belongs to the focused buffer: the outline. | What belongs to the project, except two panels that the owner put there on 2026-12-14: the background tasks of the agents (ACP 32.4), which are of every project, and the connections panel (WORKSPACE 5.6). |
| status bar | At the left, what belongs to the frame and the project. In the middle, the latest message. At the right, what belongs to the focused window. | A long message; a control that is used often. |
| modeline | What belongs to one window, so that two windows can be told apart. | What belongs to the frame. |
| main area | The windows and the panels. | Chrome that is always on. |

The left and right halves of the status bar follow VS Code's rule: the left
is the whole workspace and the right is the active file.

**L2. A sidebar holds few views.** The details sidebar has its four views:
the file tree, git, the open pull requests (ALG-221, WORKSPACE 5.5.2) and
the Linear panel (ALG-222, WORKSPACE 5.8), the last two added by the owner.
No fifth view is added there without a decision of the owner. VS Code's
guidelines advise three to five views at most, and Rig has less room
because it has three sidebars. A new view of the project goes in a panel
or a buffer.

**L3. A hidden region costs nothing.** Nothing is worked out for a region
while it is hidden (WORKSPACE 5.6), and its room goes to the main area.

**L4. The status bar says only what applies.** An item that does not apply
to the focused buffer is left out, not shown as empty or as zero
(CONSISTENCY stage 1). An item has a short label of words. An icon is used
only where its meaning is plain, as VS Code's guidelines ask. A background
of `warning` or `error` on an item is a last resort, for a state that will
lose work.

**L5. What floats does not hide what it is about.** A popup that belongs to
a place in the text is placed beside that place, and is flipped when there
is no room (`popupplace.ts`). A floating box never covers the cursor of the
view that has the keyboard, or the element that has the focus (WCAG
2.4.11).

**L6. Floating things have one order.** From the back to the front: the
main area's windows, the docked panels, the settings view, a popup of the
text, the prompt area, a key menu, an enlarged picture (doc/ACP.md 10.10
I6), toasts. A thing that is in front takes
the keys while it is open (K3).

**L7. The layout is kept.** What is open, the widths of the regions, which
regions are shown, and which directories of the tree are expanded come back
as they were after a restart (WORKSPACE 9).

## 7. Components

### 7.1 Rows, lists and trees

The project sidebar, the file tree, the git panel, the outline, the lists
of the prompt area and popups are all lists of rows.

**X1. A row has four states, each with its own face.** Rest; hover
(`hover`); current, which is where the user is (C3: `list-selected`); and
focused, when the list has the keyboard and the row is the one that keys
act on (a focus ring in `accent`). The states combine: a row can be current
and focused.

**X2. A row that folds has its triangle at the left, before its text**: ▸
when closed and ▾ when open (Apple's HIG; CONSISTENCY stage 2). A click on
the triangle folds; a click on the rest of the row selects or opens it. The
⌄ sign is kept for a choice that opens a menu, and means nothing else.

**X3. The keys of a list follow the ARIA Authoring Practices.**

| Key | In a list | In a tree |
|---|---|---|
| `<up>`, `<down>` (and `C-p`, `C-n`) | The row before, the row after. | The same. |
| `<home>`, `<end>` | The first row, the last row. | The same. |
| `<right>` | | Opens a closed row; on an open row, goes to its first child. |
| `<left>` | | Closes an open row; on a closed row, goes to its parent. |
| `<return>` | Opens the row. | The same. |
| A printable character | Goes to the next row whose name begins with it. | The same. |
| `<escape>` | Gives the keyboard back to the window that had it. | The same. |

A list is one stop of the keyboard's focus. Inside it, the keys move. The
list keeps track of the row with `aria-activedescendant`, or with a roving
`tabindex`, and has the role `tree`, `listbox` or `grid`.

**X4. A control that cannot be used is shown as disabled, and says why.**
It is drawn at half its opacity, it takes no click, and its tooltip says
why it cannot be used ("Nothing is staged"). A control that can never be
used in a context is hidden, not disabled. The tree-sitter icon is the
model (WORKSPACE 5.7).

**X5. An empty list says that it is empty, and what fills it.** "No
symbols". "No changes". "No projects: add one with +". An empty region is
never blank.

### 7.2 Buttons and fields

**X6. One main button in a place.** A button in `button` (the accent's
colour) is the main action of a surface: Commit, Add. A surface has at most
one. The other buttons are plain: the text's colour, a border in
`chrome-border`, and `hover` under the pointer.

**X7. A button's label is a verb, or a verb and its object.** "Commit",
"Stage all", "Recover…". It is never "OK", "Yes" or "Submit". A label
that opens something that asks for more ends in an ellipsis (…), as the
application menu does: "Rename…".

**X8. A field looks like a field.** It has the `input` ground and a border,
and a placeholder in `placeholder` that says what to type, when it is
empty. A field that searches has the magnifier at its left (CONSISTENCY
stage 3). A field with an error has its border in `error`, and the words of
the error under it.

### 7.3 Tabs

**X9. A tab says the name that the user knows.** A tab shows the buffer's
`tab_title` where it has one, and its buffer name only otherwise. The
buffer's name, or the file's path, is the tooltip (CONSISTENCY stage 3).
The names of Emacs, such as `*scratch*` and `*agent: claude<2>*`, are not
shown to the user where a better name exists.

**X10. Only the focused window's active tab has the accent's line.** An
active tab of another window has a line in `border`. The focused window can
then be told at a glance (CONSISTENCY stage 5).

**X11. A tab's close button is a target of 24 by 24 pixels** (WCAG 2.5.8).
An unsaved buffer shows a dot where the × is, and the × replaces the dot
under the pointer.

### 7.4 The prompt area, the palette and popups

**X12. A list of commands shows each command's key.** The palette, the
search of everything, the application menu and a key menu each show the
key that runs a command, beside the command. This is how a user learns the
keys (NN/g, "UI accelerators"). The key is written in the notation of
ENGINE 4.7 (`C-c f s`). The application menu shows it in the platform's
own notation, because the system draws it.

**X13. A list of choices is ordered so that the likely choice is first.**
A prompt that has a history puts the recent choices first. A prompt shows
its first candidates at once, before anything is typed.

**X14. `C-g` and `<escape>` close whatever is in front**: a popup, the
prompt area, a key menu, the settings view (KEYMENUS K5). The keyboard then
goes back to where it was before the thing opened.

### 7.5 Messages, notices and progress

There are five ways to tell the user something. Use the quietest one that
is enough (P8, and VS Code's rule: if the user does not need to be told,
show nothing).

| Channel | For | Example |
|---|---|---|
| A mark in place | A state that the user can look at when they want. | The dot of an unsaved buffer; the count of sessions that wait. |
| The status bar's message | The result of what the user just did. | "Saved rig/window.py". |
| A toast | A warning or an error that the user must see, but that does not stop work. | "Could not push: the remote has new commits." |
| A notice with buttons | Something that the user can act on, now or later. | "Unsaved text from 2 buffers was kept. Recover…" |
| The bell | A session that cannot go on until the user acts. | An agent asks for a permission. |

**F1. A loud channel is rationed.** The bell and the toasts that arrive
when the user did nothing follow the budget of SUPERVISION 7: at most one
bell a minute, and a notice that is not urgent is held until the next
boundary of the user's task (Adamczyk and Bailey; Iqbal and Bailey).

**F2. The interface never takes the keyboard from the user.** No message,
notice, agent or process moves the focus, opens a window or scrolls the
view that the user is in, unless the user's own command asked for it. A
notice waits until the user goes to it.

**F3. An error message says what happened, why, and what to do** (NN/g).
It is in plain words, it names the thing (the file, the branch, the
command), and it does not blame the user. It offers the action that fixes
the error as a button or as a key, not as a command to remember: "Recover…"
and not "M-x recover" (CONSISTENCY stage 3). It does not show a traceback,
which goes to `*messages*`.

**F4. A message appears where the user looks.** An error in a field goes
under the field. An error of a command that the user ran from a view goes
to a toast. A message about a row goes on the row.

**F5. Progress is shown by how long the wait is** (Nielsen; NN/g).

| Wait | Shown |
|---|---|
| Under 1 second | Nothing. |
| 1 to 10 seconds | An indicator that work goes on, in place: a spinner on the row, the button or the status bar's item. |
| Over 10 seconds | How far it has come (a count or a percentage, where the engine knows it), and a way to cancel. |

An indicator appears only after the first second, so that a fast answer
does not flash it. `C-g` cancels a command that waits (FRONTEND 8.1).

**F6. Ask before an action only when it cannot be undone.** An action that
can be undone is done at once, and the message that follows offers the
undo where it is not the ordinary `undo`. A question before an action is
for loss that cannot be undone: deleting a branch that is not merged,
discarding changes that git does not keep, closing a session that is
working. Such a question names the loss ("Discard the changes to 3
files?"), and its button names the action ("Discard"), not "OK". A question
that the user answers the same way every time is a question to remove
(Raskin: habituation).

### 7.6 Tooltips and context menus

**X15. A tooltip adds to a control. It does not hold the only copy of
something.** A tooltip gives the whole of a name that is cut short, the
exact number behind a short one, the key of a command, or why a control is
disabled. Something that the user needs to work is never only in a tooltip,
because a user of the keyboard cannot open one. The rings of the input cell
show their percentage for that reason (CONSISTENCY stage 4).

**X16. A context menu holds commands that are also elsewhere.** Each of its
items is a command, with its key, that can also be reached from the
palette. A context menu is a shortcut, never the only way to an action.

### 7.7 Conversations with agents

A conversation is a buffer, so the rules of text apply. These rules apply
in addition (doc/ACP.md, CONSISTENCY stage 4).

**X17. A conversation is read as one column**, at most 90 characters wide
(T5), and the input cell has the same left edge and width.

**X18. The user's messages and the agent's answers have the same weight.**
The user's message has a light ground (`bg-raised`), not a heavy bar.

**X19. A group of tool calls is folded by default**, and its line says what
it holds: "Read 2 files, ran 8 commands". It folds with the triangle at
the left (X2).

**X20. The state of a session is always visible, in words.** Working,
needs you, done, stopped: in the board, in the status bar's item, and in
the conversation's header, in the same words (SUPERVISION 3).

## 8. Input and focus

**K1. Everything works from the keyboard** (WCAG 2.1.1, and P2). Every
control can be reached and used from the keyboard. A view of the chrome
that takes the keyboard, such as the outline, has a command that gives it
the keyboard (`view.focus_outline`) and gives the keyboard back with
`<escape>`.

**K2. The keyboard's focus is always visible** (WCAG 2.4.7). A control
that has the focus has a ring of 2 pixels in `accent`, outside its box. The
ring's pixels differ from the same pixels without the focus by at least
3:1 (WCAG 2.4.13, at level AAA, which Rig takes as its rule). The ring is drawn for `:focus-visible`, so that a click does not
leave it. A row of a list shows the focus as X1 says.

**K3. One thing has the keyboard at a time, and the user can see which.**
The focused window has the accent's line on its active tab (X10). A list
that has the keyboard shows its focused row. A floating thing that takes the
keys is in front of everything else (L6).

**K4. Focus goes back where it came from.** When a popup, a prompt, a key
menu or the settings view closes, the keyboard goes back to the element
that had it before.

**K5. A new key does not take a key that already means something.** Check
the keymaps for the key before you bind it, and do not take a key of the
platform (Cmd-Q, Cmd-W, Cmd-C) or a key that the user types text with. VS
Code's guidelines ask the same. Keys of the user's own settings win over
the standard ones.

**K6. A frequent action gets a key, and a rare action gets a name.** A key
is for an action that the user repeats many times a day (NN/g). A rare
action is a command that the palette finds by name, and it may have no
key.

**K7. A target that a click hits is at least 24 by 24 pixels** (WCAG
2.5.8). Where the icon is smaller, its box is padded. The smoke tests
measure the controls (CONSISTENCY stage 6). A target that is used often is
larger, or sits at an edge of the frame (Fitts's law).

**K8. The mouse does what the platform does.** A double click opens a row;
a right click opens the context menu; a drag of a region's edge resizes the
region; a drag of a tab moves it. Hover shows the tools of a row, but a
tool that only hover shows can also be reached from the row's context menu
and from a key.

## 9. Words

**W1. The words come from the engine** (P1). The frontend draws the words
that it is sent. The only words that the frontend makes are those of its own
widgets that the engine does not know of, such as the tooltip of a sidebar's
toggle.

**W2. One word for one thing.** The glossary of CONSISTENCY section 7 holds
the words for the agents' figures ("Context", "Plan", "Cost", "Mode",
"Model", "Effort"). The names of the regions are in `CLAUDE.md`. A new word
for a concept that the user sees is added to the glossary before it is
used.

| Use | Not |
|---|---|
| project | workspace (in the interface; `Workspace` is the class) |
| conversation, session | chat, thread |
| key | shortcut, hotkey, keybinding (in the interface) |
| command | action (in a label) |
| the meta bar, the status bar | the title bar, the footer |
| ticket (of Linear, WORKSPACE 5.8) | issue, task |

**W3. Labels are in sentence case.** "Stage all", "Search everything",
"No symbols". The application menu and the native context menus are the
exception: they use title case, as each platform's menus do ("Save As…",
"Revert File", "Close to the Right"). A context menu that the page draws
itself is not native, and uses sentence case.

**W4. A label is short, and says what the user gets.** A button is a verb
(X7). A heading is a noun ("Changes", "Staged"). A label does not repeat
the words of the heading above it.

**W5. Numbers are made by one function for each kind.** A count of tokens
is made by `status.short` ("37.4k"). A time since an event is short ("40s",
"2m", "3h"), and its tooltip gives the time of day. A number that is cut
short has the exact number in its tooltip.

**W6. Messages are plain and calm.** They have no exclamation marks, no
"please", no "successfully", and no "invalid" or "illegal". They say what
happened in a sentence that ends with a full stop, or as a short phrase
without one in a label. A message refers to a command by the key or button
that runs it, not by its name for `M-x`.

**W7. The interface speaks of the user's things, not of its own workings.**
It says "the file", "the branch" and "the session", not "the buffer", "the
ref" or "the ACP process", unless the user is at a place where those are
the subject, such as the list of buffers.

## 10. Accessibility

WCAG 2.2 at level AA is the floor for the chrome (P10). The editor's
virtualised text is not yet usable with a screen reader (FRONTEND 1), but
the chrome around it must be.

| Criterion | What it asks here | Rule |
|---|---|---|
| 1.4.1 Use of colour | A second means for every state. | C2 |
| 1.4.3 Contrast (minimum) | 4.5:1 for text. | C6 |
| 1.4.4 Resize text | `interface_scale` from 50 to 300. Nothing is cut off or overlaps at 200. | T2 |
| 1.4.11 Contrast of what is not text | 3:1 for icons, edges of controls and focus rings. | C6, K2 |
| 1.4.13 Content on hover or focus | A tooltip can be dismissed with `<escape>`, stays while the pointer is on it, and does not hide what it is about. | X15 |
| 2.1.1 Keyboard | Every action from the keyboard. | K1 |
| 2.3.3 Animation from interactions | Reduce Motion turns animation off. | M4 |
| 2.4.7 Focus visible | A ring on what has the focus. | K2 |
| 2.4.11 Focus not obscured (minimum) | Nothing floats over the focus. | L5 |
| 2.5.8 Target size (minimum) | 24 by 24 pixels. | K7 |
| 4.1.2 Name, role, value | Every control has an accessible name and a role: an icon button has `aria-label`; a sidebar's list has `tree` or `listbox`; the tabs have `tablist` and `tab`; a toggle has `aria-pressed`. | I4, X3 |
| 4.1.3 Status messages | The status bar's message and toasts are in a live region, so that a screen reader says them (FRONTEND 1, stage F5). | F4 |

## 11. Platforms and frontends

**PL1. Follow the platform where it has a convention.** On macOS the meta
bar is the title bar, the window's buttons are inset at its left, the
application menu has the system's items (FRONTEND 8.4), and `s-` keys are
the Command key. On Windows and Linux the meta bar is a strip under the
native frame. The About window uses the system's colours (FRONTEND 8.5).

**PL2. The terminal frontend is told the same words.** A feature that the
Electron frontend draws as a widget is a command, a prompt or a buffer in
the terminal frontend, with the same words and the same facts (WORKSPACE 1,
CONSISTENCY 8). Before you design a widget, decide what the terminal
frontend shows in its place. The terminal frontend draws ▸ and ▾ as text,
and has no icons.

**PL3. A frontend claims what it can draw.** A feature that only a
graphical frontend can show is sent under a capability that the frontend
claims at attach (`workbench`, `scale`; STABILITY 5.1). Nothing is sent to
a frontend that cannot draw it.

## 12. The check before a pull request

Ask each question of a change to the interface. A "no" is either fixed or
explained in the pull request, with the rule's number.

1. Does every colour come from a face that means what it is used for, and
   is no state told by colour alone? (C1 to C5)
2. Is every size, space and radius on its scale, and are there no literal
   colours, pixels or words? (TK1, T2, S1, SH1)
3. Does the accent mean "here" and nothing else? (C3)
4. Is each fact shown once, with the glossary's words? (P4, W2)
5. Can everything be done from the keyboard, is the focus visible, and does
   it go back where it came from? (K1 to K4)
6. Is every target that a click hits at least 24 by 24 pixels? (K7)
7. Does the change take the keyboard, ring the bell or raise a toast when
   the user did nothing? If so, is that within the budget? (F1, F2)
8. Does every error say what to do, with a button or a key? (F3)
9. Is there a question before an action that could be undone instead? (F6)
10. Was it looked at in `dark`, `light`, `doom-nord-light` and a
    high-contrast theme, at a scale of 100 and of 200, and with Reduce
    Motion on if anything moves? (C8, T2, M4)
11. What does the terminal frontend show in its place? (PL2)

The tests follow `CLAUDE.md`: a unit test for a function that makes words
or rows, an integration test for what a frontend is told, and a smoke check
only for what needs a window, such as a colour, a size, a place or a key. A
change to how something looks is shown on a screenshot in the pull request,
before and after.

## 13. Known departures

The interface of today breaks these rules in the places below.
doc/CONSISTENCY.md plans the repair of most of them, and its stage is
named. Do not copy these patterns. When a change touches one of them, it
fixes it, or leaves it as it is, but it does not spread it.

| Rule | Where | Repair |
|---|---|---|
| T2 | The stylesheet has the sizes 0.8, 0.85, 0.9, 0.92, 0.95 and 1.2em, and some sizes in pixels. | When touched (T2) |
| S1 | Paddings and gaps are chosen one by one: 0.2, 0.3, 0.4, 0.6, 0.7, 0.75 and 0.8em, and others. | When touched (S1) |
| SH1 | The stylesheet has the radii 2, 3, 4, 5, 6 and 8px. | When touched (SH1) |
| K2 | Most controls of the chrome have no ring for `:focus-visible`; only the settings view has one. | Not planned yet |
| M4 | Only one animation (`rig-preview-here`) is turned off by Reduce Motion; the bell's flash is not. | Not planned yet |
