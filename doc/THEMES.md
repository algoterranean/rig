# Colour themes

Status: built (ALG-14), all four stages. Section 15 says what was built in
stages 1 to 3, and section 16 what was ported in stage 4, what was left out
and what was not verified. Section 17 is the themes of VS Code (ALG-15).

The ticket: give the editor proper support for colour themes, and port the
fourteen most used theme packages of Emacs with their variants.

## 1. What is there already

- A theme is a Python dictionary from face names to attributes, in
  `rig/display/faces.py`. There are two, `dark` and `light`, of about 45
  faces each. `define_theme(name, faces, base=...)` makes another in code.
- The option `theme` chooses one for every frame at once. `theme.select`
  asks for a name and shows nothing until Return is pressed.
- The Electron frontend takes the colours of what it draws around the text
  from the faces sent as `ui_faces` (`frontend/src/renderer/theme.ts`).
- The terminal frontend writes every colour as 24-bit, whatever the terminal
  is.

What is missing, found by reading the code for this design:

- **Some surfaces have no face.** The window tabs, the text of a button, a
  field's background, muted text, a row under the pointer, each state of a
  file in git, the file tree's icons, the shadows and the backdrops of the
  media view are literal colours or an opacity in `styles.css`. Muted text
  alone is about forty opacities.
- **Three faces are defined and drawn by nothing**: `tab`, `tab-active` and
  `border`.
- **The terminal frontend draws less than it is sent.** It draws no
  selection, no face for a whole row (so a diff has no colour), no face for
  a mark in the gutter, and its popup and messages are in the default face.
- **A theme defined by code cannot be named in `settings.toml`.** The file
  is read before `init.py` and the extensions run, and the value is refused
  because the theme does not exist yet.
- **Syntax has eight faces.** A query's capture that is not one of them is
  dropped (`TREE_FACES`, `rig/syntax/highlight.py`). Emacs themes colour
  more kinds of text than that: variables, builtins, documentation,
  preprocessor lines.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| T1 | A theme is a TOML file named `<name>.toml`: a table about the theme, where it came from, a palette of named colours, and faces given in terms of the palette. | The ticket: data, not code, and TOML as the settings are. The file's name is the theme's, so the themes there are can be listed without reading one. |
| T2 | Themes are looked for in three places: `rig/themes/` in the package, the `themes` directory of each extension that declares one, and `themes/` in the config directory. A name found in more than one place is taken from the last of these that has it. | The person's own file wins, as their settings do. |
| T3 | A theme may say `extends = "<theme>"`. It then has that theme's palette and faces, with its own over them, and the faces are worked out after the palettes are merged. A theme marked `abstract = true` is only for extending and is not offered. | A family is one abstract theme with the faces, and each variant is a palette and little else. |
| T4 | A colour is `#rrggbb`, the name of a palette entry, or one of five functions of colours: `blend(a, b, t)`, `darken(c, t)`, `lighten(c, t)`, `contrast(c)`, `legible(c, ground, otherwise)`. | Doom's themes are written with the first three, so a port can say what the original says. `contrast` gives the text for a coloured button. Six hex digits are the one form that both frontends take. |
| T5 | Every theme extends `base`, directly or through what it extends. `base` is abstract. It names a standard palette (section 4.2) and gives every face in terms of it. | One place lists the faces. A theme that gives twelve colours and no face is complete and coherent, because the chrome is worked out from its own background and foreground and not from another theme's. |
| T6 | The colours of the standard palette that a theme does not give come from `base`, which has a set for dark themes and a set for light ones. The theme's `appearance` chooses. | The ticket: what is unset comes from `dark` or `light`. |
| T7 | After a theme is worked out, each face that has a foreground from one source and a background from another is measured. If the contrast is under 3 to 1, the attribute that came from `base` is replaced. What the theme itself wrote is never changed. | The ticket: never an unreadable pair. A theme's own low contrast (comments in Solarized) is its author's choice and is reported, not repaired. |
| T7a | A face that draws text to read in the interface, listed in `[check] text` (`dim`, `sidebar-heading`, `modeline-dim`, `agent-tool` and the others of `base`), is held to 4.5 to 1 on its ground, in every theme, ported or not. One under it has its foreground blended toward the theme's text colour by the least amount, in hundredths, that reaches 4.5 to 1. Where the text colour itself is under 4.5 on that ground, the face is raised to the text colour and no further, and the check reports it. This is the one exception to a port keeping its package's colours. | Decided by the owner, 2026-12-12 (doc/CONSISTENCY.md Q7, "up to 4.5:1"). WCAG 2.2 asks 4.5 of text. A secondary face is never made stronger than the body text, so that the order of what is read first stays the theme's. |
| T8 | The faces a theme is expected to set are the faces of `base` (section 5). There is no second list. | A face added to `base` is at once expected of every theme, checked for every theme, and has a value in every theme. |
| T9 | New faces are added for every surface that has none (section 5), and the stylesheet's literal colours and opacities are replaced by them. | The ticket: every surface. |
| T10 | A syntax capture may have dots in it (`function.method`). The face is the longest prefix that is a face (`function.method`, then `function`). `base` adds a small set of finer faces. | It is what tree-sitter's queries do elsewhere, and it gives the faces of Emacs's font-lock somewhere to go. The queries are not rewritten in this ticket. |
| T11 | `dark` and `light` become files that extend `base`, and look as they do now. | The ticket. |
| T12 | `define_theme` stays, for a theme made in code. It gains `appearance` and `family`. | `init.py` and one-file extensions use it; it is in the API manifest. |
| T13 | The option `theme` takes a name that no theme has yet. It keeps the name, says that there is no such theme, leaves the colours as they are, and shows the theme when one of that name appears. The settings view and `theme.select` offer only the themes there are. | `settings.toml` is read before the code that may define the theme. The option cannot tell a value from a file from one set by hand, so both are kept. |
| T14 | `theme.select` shows each theme as the highlight moves over it, and goes back to the one before if cancelled. | The ticket. The kill-ring chooser (`doc/KILLRING.md` 7.2) already works this way. |
| T15 | Following the system is three options: `theme_follows_system`, `theme_dark`, `theme_light`. The frontend reports the system's appearance. While following, `theme` is used only when no frontend has reported. | The ticket. The terminal frontend cannot tell and reports nothing. |
| T16 | A theme file saved from a buffer is read again, and if the theme in use depends on it the colours change at once. A file that is wrong leaves the colours as they were and says what is wrong and on which line. | The ticket, and the way `settings.toml` is read again already. Nothing watches the disk, here as elsewhere. |
| T17 | The terminal frontend finds out what the terminal can do in its own process: 24-bit colour where `COLORTERM` is `truecolor` or `24bit`, otherwise the nearest of the 256. `RIG_COLOURS` (`truecolor` or `256`) overrides. | The ticket. The engine may be on another machine, so its environment is not the terminal's. |
| T18 | A ported theme keeps the name of the Emacs theme (`zenburn`, `doom-one`, `sanityinc-tomorrow-night`, `modus-operandi`). | The ticket. Emacs's theme names do not collide, so ours do not, and the two Solarized ports and Doom's Gruvbox stay apart without any rule. |
| T19 | A ported theme's file is under the licence of the package it was ported from, and says so. The engine stays MIT. Decided by the user, 2026-11-29. | Nine of the fourteen packages are GPL. A port copies the package's choice of a colour for each face, which is more than a list of colours. |
| T20 | The Emacs faces are mapped to ours once, in section 8, and every port follows it. | The ticket: all the ports agree. |

## 3. Words

- A **palette** is a table from names to colours in one theme file.
- A **role** is a palette name that `base` knows and uses: `bg`, `fg-dim`,
  `accent`. A theme may have any other names beside the roles.
- A **family** is a set of themes that are shown together in the chooser:
  Solarized, Doom, Modus. It is a word in each theme's file. Usually the
  themes of a family extend one abstract theme, but nothing requires it.
- The **appearance** of a theme is `dark` or `light`.

## 4. The file

```toml
# rig/themes/zenburn.toml

[theme]
title = "Zenburn"
family = "Zenburn"
appearance = "dark"
# extends = "base"        when left out
# abstract = false

[source]
package = "zenburn-theme"
url = "https://github.com/bbatsov/zenburn-emacs"
version = "2.11.0"
commit = "ae3c4d2"
author = "Bozhidar Batsov"
copyright = "Copyright (C) 2011-2026 Bozhidar Batsov"
licence = "GPL-3.0-or-later"
ported = "2026-12-01"
notes = "After Jani Nurminen's Zenburn for Vim."

[palette]
# The package's own names, as it has them.
"zenburn-fg" = "#dcdccc"
"zenburn-bg" = "#3f3f3f"
"zenburn-bg+1" = "#4f4f4f"
"zenburn-yellow" = "#f0dfaf"
# The roles, in terms of them.
bg = "zenburn-bg"
fg = "zenburn-fg"
yellow = "zenburn-yellow"
"bg-alt" = "darken(zenburn-bg, 0.08)"

[faces]
keyword = { fg = "zenburn-yellow", weight = "bold" }
comment = { fg = "zenburn-green" }
selection = { bg = "zenburn-bg-1" }
"git-untracked" = "added"          # the same as another face
```

### 4.1 The tables

- **`[theme]`** has `title` (what the chooser shows; the name when left
  out), `family` (the title when left out), `appearance` (required, unless
  the theme extends one that has it), `extends` and `abstract`.
- **`[source]`** is where a port came from. It is not interpreted, but for
  `licence`, which the check requires of every theme in the package's
  directory (section 9). A person's own theme needs no `[source]`.
- **`[palette]`** maps a name to a colour (T4). An entry may name another
  entry. Names may have any characters that a TOML key may; a name with a
  `(`, `)` or `,` in it cannot be used inside a function.
- **`[palette-dark]`** and **`[palette-light]`** are entries for a theme of
  that appearance only, over the `[palette]` of the same file. `base` keeps
  its two sets of hues in them (T6). An abstract theme of a family that has
  dark and light variants may use them too.
- **`[check]`** has `not-text`, a list of faces whose colour is a line or a
  fill and not text. They are not repaired (T7) and not held to a contrast
  (10.1). `base` lists them; a theme with such faces of its own adds them.
  `text` is a list of faces that draw text to read in the interface: they
  are held and repaired to 4.5 to 1 (T7a). `base` lists them.
  `floor` is a contrast that every text of the theme is held to, where
  that is more than the usual: a high contrast theme has 7.
  It also has `[check.on]`, which says of a face that it is drawn on the
  ground of another: a buffer's name on the modeline's, a file's git colour
  on the sidebar's, a placeholder on a field's. The contrast of such a face
  is taken against that ground.
- **`[faces]`** maps a face to its attributes, which are those of ENGINE 4.3
  (`fg`, `bg`, `weight`, `slant`, `underline`, `strike`, `box`, `size`,
  `family`, `line_height`). `fg` and `bg` are colours (T4), and so is an
  `underline` or a `box` that is given as text and not as true. A face given as
  a string is the same as the face named. A face given as `{}` has nothing
  set and takes nothing from `base`.

A face in a theme replaces the face of what it extends whole: attributes are
not merged between the two. A theme that wants the parent's bold keyword in
another colour writes both attributes.

### 4.2 The standard palette

`base` uses these names and no others. A theme must give `bg` and `fg`. The
check warns of each other primary that it leaves to `base`.

| Role | What it is | When the theme does not give it |
|---|---|---|
| `bg`, `fg` | The text's background and foreground. | Required. |
| `red`, `orange`, `yellow`, `green`, `cyan`, `blue`, `magenta` | The theme's hues. | From `base`, by appearance (the colours `dark` and `light` have now). |
| `accent` | What is picked out: focus, the current project, a button. | `blue` |
| `bg-alt` | Sidebars, popups, the prompt. | `blend(fg, bg, 0.04)` |
| `bg-raised` | Notices, fields, a tab that is not the current one. | `blend(fg, bg, 0.10)` |
| `bg-hover` | A row under the pointer. | `blend(fg, bg, 0.08)` |
| `bg-selected` | The selection, the highlighted row of a list. | `blend(accent, bg, 0.35)` |
| `fg-dim` | Muted text: annotations, headings of sidebars. | `blend(fg, bg, 0.65)` |
| `fg-faint` | Line numbers, placeholders, ignored files. | `blend(fg, bg, 0.40)` |
| `border`, `divider` | Lines around a box; lines between regions. | `blend(fg, bg, 0.25)`, `blend(fg, bg, 0.15)` |
| `accent-fg` | Text on `accent`. | `contrast(accent)` |
| `cursor` | The cursor. | `fg` |
| `error`, `warning`, `success`, `info` | | `red`, `yellow`, `green`, `blue` |
| `diff-added-bg`, `diff-removed-bg`, `diff-changed-bg` | Rows of a diff. | `blend(green, bg, 0.20)`, and so with `red` and `yellow` |
| `diff-changed-text-bg` | The characters that differ inside a changed row. | `blend(yellow, bg, 0.45)` |
| `match-bg` | Other matches of a search. | `blend(yellow, bg, 0.30)` |
| `shadow` | Under what floats. Drawn half transparent. | `#000000` |

### 4.3 The functions

| Function | Value |
|---|---|
| `blend(a, b, t)` | `t` of `a` and `1 - t` of `b`, each channel in sRGB. It is `doom-blend`. |
| `darken(c, t)` | `blend("#000000", c, t)`. It is `doom-darken`. |
| `lighten(c, t)` | `blend("#ffffff", c, t)`. It is `doom-lighten`. |
| `contrast(c)` | `#000000` or `#ffffff`, whichever has the greater contrast with `c`. |
| `legible(c, ground, otherwise)` | `c` where its contrast with `ground` is 3 to 1 or more, and `otherwise` where it is not. `base` uses it for what is written on the modeline in a colour chosen for another ground. |

An argument is a colour in any of the three forms, so functions nest. `t` is
a number from 0 to 1.

### 4.4 Working a theme out

1. The chain of `extends` is followed to `base`. A chain that comes back to
   a theme it has passed, or that is longer than eight, is an error.
2. The palettes are merged from `base` outwards, with the dark or light set
   of `base` under them. Then each entry is evaluated; an entry that names
   itself through others is an error.
3. The faces are merged from `base` outwards, face by face (4.1). Faces
   given as a name are followed. Colours are evaluated in the merged palette
   and written as `#rrggbb`.
4. The pairs are repaired (T7). For a face with both colours, the pair is
   its own. For a face with only a foreground, the background is that of
   `default`. When the pair is under 3 to 1 and one of the two came from
   `base`: a foreground from `base` becomes whichever of the theme's `fg`
   and `bg` contrasts more with the background, and a background from
   `base` is dropped.
   Then each face of `[check] text` under 4.5 to 1 is raised (T7a).
5. The faces of `BASE` in `faces.py` (`bold`, `italic`, `underline`,
   `heading-1`), which say what text is, are put under the result as now.

The result is kept until a file it came from is read again. Working out one
theme is a few hundred small steps, and only the theme chosen is worked out:
at start-up the other files are not opened.

### 4.5 What can go wrong in a file

Each is an error with the file's name, and the line where TOML gives one:
the file does not parse; `appearance` is neither word; `extends` names no
theme; a colour is not one of the three forms; a palette name is not there;
an attribute is not one a face has. A theme with an error cannot be chosen.
Choosing it says why and leaves the colours as they are. It is still listed,
so that a person writing one can see that it was found.

A face that `base` does not have is not an error, since an extension may
have its own, but the check lists it, as a misspelling looks the same.

## 5. The faces

These are the faces of `base`. "New" faces are added by this ticket; the
others are there now. Each surface names the faces it is drawn with, so the
table is also the list of what a frontend must use.

### 5.1 Text

| Face | For | In `base` |
|---|---|---|
| `default` | Text. | `fg` on `bg` |
| `cursor` | The cursor. | `bg` on `cursor` |
| `selection` | Selected text. | bg `bg-selected` |
| `gutter` | Line numbers. | `fg-faint` |
| `placeholder` | What an empty field says. | `fg-faint` |
| `match`, `match-current` | Search. | bg `match-bg`; `bg` on `yellow` |
| `bracket-match` | The other bracket. | bg `bg-raised`, bold |
| `misspelled` (new) | A word that the dictionary does not have (`doc/TYPING.md` 5). | underlined in `error` |
| `diagnostic-error`, `diagnostic-warning`, `diagnostic-info`, `diagnostic-hint` (new) | A place that a language server says something of, by how severe it is (`doc/LSP.md` 4). | underlined in `error`, `warning`, `fg-dim` and `fg-faint` |
| `error`, `warning`, `added` | Marks and messages. | `error`, `warning`, `success` |
| `info` (new) | A message that is neither. | `fg` |
| `link` (new) | An address that can be followed. | `accent`, underlined |
| `dim` (new) | Muted text anywhere. | `fg-dim` |
| `sticky` | The ground of the rows that sticky scroll pins at the top of a window (FRONTEND 5.7). | bg `bg-alt` |
| `breakpoint`, `debug-line` | The debugger. | `error`; bg `diff-changed-bg` |
| `diff-added`, `diff-removed`, `diff-changed` | Rows of a diff. | the three `diff-*-bg` |
| `diff-changed-text` | The characters that differ inside a changed row of a diff. | `diff-changed-text-bg` |
| `conflict-ours`, `conflict-theirs`, `conflict-base`, `conflict-marker` | The rows of a merge conflict: each side, the base, and git's marker lines. | a fifth of `green` and of `blue`; `bg-raised`; `blend(fg, bg, 0.22)` |

### 5.2 Syntax

The eight there are now, and the finer ones of T10. A finer face that a
theme does not set is the same as the face before its last dot, and those
with no dot are as the table says.

| Face | For | In `base` |
|---|---|---|
| `keyword`, `string`, `comment`, `function`, `type`, `number`, `constant`, `decorator` | As now. | `magenta`, `green`, `fg-dim` italic, `blue`, `cyan`, `orange`, `orange`, `yellow` |
| `variable` (new) | A name being defined. | no colour |
| `builtin` (new) | What the language provides. | the same as `constant` |
| `preprocessor` (new) | Lines for a preprocessor; a macro. | the same as `keyword` |
| `operator`, `punctuation` (new) | | no colour |
| `property`, `attribute` (new) | A member; an attribute of a tag. | the same as `variable` |
| `tag` (new) | The name of a tag in markup. | the same as `keyword` |
| `heading` (new) | A heading in a document. | the same as `keyword`, bold |
| `comment.doc` (new) | Documentation. | `comment` |
| `string.escape`, `string.regexp` (new) | | `constant`; `string` |

`dark` and `light` set the eight to their present colours.

The queries under `rig/syntax/queries` emit the eight names, `bold`,
`italic` and `embedded`. In stage 2 the Markdown query's headings become
`@heading`, so that one new face is seen to work. Bringing the other queries
to the finer names is not part of this ticket (section 12).

### 5.3 The modeline

`modeline` (the terminal's one-face modeline), `modeline-bar`,
`modeline-name`, `modeline-dim`, `modeline-modified`, `modeline-alert`, as
now. In `base`: `bg` on `fg-dim`; `fg` on `bg-raised`; `fg` bold; `fg-dim`;
`warning`; `orange` bold.

### 5.4 The workbench

| Face | For | In `base` |
|---|---|---|
| `metabar` | The meta bar. | `fg` on `bg-raised` |
| `sidebar` | The three sidebars. | `fg` on `bg-alt` |
| `sidebar-heading` (new) | A heading in a sidebar. | `fg-dim` |
| `statusbar` | The status bar. | `fg` on `bg-raised` |
| `tabbar` (new) | The strip the tabs are in. | `fg-dim` on `bg-alt` |
| `tab`, `tab-active` | A tab; the current one. Used now for the first time. | `fg-dim` on `bg-alt`; `fg` on `bg`, bold |
| `hover` (new) | A row or a button under the pointer. | bg `bg-hover` |
| `list-selected` (new) | The current row of a sidebar: the project, the file. | bg `bg-selected` |
| `input` (new) | A field: the palette field, the commit message, a setting. | `fg` on `bg-raised` |
| `button` (new) | A button that does the main thing: Commit, Add. | `accent-fg` on `accent` |
| `accent` | Focus rings, the grip of a divider, the current tab's edge. | `accent` |
| `chrome-border`, `divider` | Lines. | `border`; `divider` |
| `scrollbar` | | `border` |
| `git-modified`, `git-staged`, `git-untracked`, `git-conflicted`, `git-deleted`, `git-renamed`, `git-ignored` (new) | A file's state, in the file tree, the project sidebar, the tabs and the git panel. | `warning`; `success`; `success`; `error`; `error`; `warning`; `fg-faint` |
| `git-heading`, `git-hash`, `git-branch-local`, `git-branch-remote`, `git-branch-current`, `git-tag` | The pieces of a line of the git panel (WORKSPACE 5.5): a section's heading, a commit's hash, the names of branches and tags. | `fg` bold; `yellow`; `blue`; `magenta`; `blue`; `orange` |
| `hue-red`, `hue-orange`, `hue-yellow`, `hue-green`, `hue-cyan`, `hue-blue`, `hue-magenta`, `hue-grey` (new) | The file tree's icons. | the seven hues; `fg-dim` |

`border`, which nothing draws, is removed.

### 5.5 Prompts, popups and notices

| Face | For | In `base` |
|---|---|---|
| `popup` | The prompt, a list, a box that floats. | `fg` on `bg-alt` |
| `popup-selected` | The highlighted row. | bg `bg-selected` |
| `popup-note` (new) | A candidate's annotation. | `fg-dim` |
| `prompt` (new) | The prompt's label. | `accent`, bold |
| `toast` | A notice. | `fg` on `bg-raised` |
| `shadow` (new) | Under what floats. | fg `shadow` |

A conversation with an agent (doc/ACP.md 17) has eight faces. In `base`
each but `agent-reference` is the same as another face, so a theme that
defines none of them shows its own colours. `agent-reference` adds no hue:
it is bold, on a tint worked out from the theme's own colours.

| Face | For | In `base` |
|---|---|---|
| `agent-user` | The heading of the user's prompt. | the same as `keyword` |
| `agent-agent` | The heading of the agent's answer, of the plan, and of a question of a form. | the same as `heading` |
| `agent-thought` | The agent's reasoning. | the same as `comment` |
| `agent-tool` | A tool call and its output. | the same as `dim` |
| `agent-tool-name` | The tool of a tool call's line: its verb, or the tool's own name where the verb is "Used"; and each verb of the line of a group of tool calls. | bold, in the colour of the text around it |
| `agent-asking` | The status of a tool call that a permission request waits on, and of the question of a form that is asked, and the number of sessions that wait on a project's row of the project sidebar. | the same as `warning` |
| `agent-notice` | A notice, and a line that is neither side's words. | the same as `warning` |
| `agent-unguarded` | The header and the status bar's item of an agent that does not ask before it acts. | the same as `error` |
| `agent-reference` (new) | A command of the agent's and a reference to a file or a selection, in the input cell, the prompt area and the user's message (ACP 10.4). | bold, bg `blend(fg, bg-raised, 0.12)` |

### 5.6 The settings view and the media view

The settings view is drawn with `default`, `dim`, `input`, `button`, `link`,
`accent`, `hover`, `chrome-border`, `warning` and `error`. It needs no face
of its own.

The media view has one: `media-backdrop` (new), behind a picture, a video
or a page of a PDF. In `base` it is bg `bg-alt`. The squares behind a
transparent picture are worked out from it by the frontend.

### 5.7 How a frontend is told

`ui_faces` carries every face of 5.1 and 5.3 to 5.6 that a frontend draws on
its own account. It is a map, so the additions need no new protocol version
(STABILITY 5.2). In the Electron frontend each becomes a custom property as
now (`--rig-hover`, `--rig-git-modified`, `--rig-button`, `--rig-button-fg`).
The fallback of each property in the stylesheet is removed: the engine
always sends every face, and a second set of colours in the stylesheet is
one that can disagree, as it does now in three places.

## 6. The engine

`rig/display/themes.py`, new.

- `catalogue()`: the names there are, each with the file it would be read
  from. It lists directories and reads no file. The title, family and
  appearance of a theme are read when they are asked for, and kept by the
  file's time and size.
- `resolve(name)`: the theme worked out (4.4): its faces, and how each
  attribute came about (the theme, what it extends, `base`, or a repair).
- `check(name)`: what the check reports (section 10.1).
- `define_theme` in `faces.py` enters a theme made in code into the same
  catalogue. Its faces go over `base` as a file's do, with `base="light"` or
  `appearance="light"` choosing the light set.

`FaceTable.load_theme(name)` asks `resolve`. `faces.themes`, the dictionary,
stays as the themes defined in code. A theme made in code may write a colour
as a file does; one that is not a colour of ours (`"rebeccapurple"`) is
passed to the frontends as it is, as it always was.

**Extensions.** A packaged extension says `themes = "themes"` in its
`rig_extension.toml`: a directory inside the package. It is read without
importing the package, as the autoload table is, and is in the autoload
index, so a theme can be chosen before the extension is loaded. The themes
are recorded as the extension's (`ownership.record`), and disabling it takes
them away. If the theme in use is taken away, the editor goes to `dark` or
`light`, whichever the theme was. A one-file extension or `init.py` uses
`define_theme`, or `themes.add_directory(path)`.

**Reading again (T16).** An `after_save` function, beside those for the two
settings files. If the file saved is in a theme directory, what was kept for
it is dropped. If the theme in use is that file or extends it, it is worked
out again and the frames are sent the faces. A new file in the config
directory's `themes/` is in the catalogue the next time it is asked for.

**The option (T13).** `theme` offers the catalogue's names without the
abstract ones, and does not refuse another: `Option` gains `strict`, which
is false for it. A name that no theme has is kept and said ("There is no
theme called NAME"), to whoever is attached or, at start-up, to the first
frame that attaches. `themes.changed`, a hook, runs when a theme is defined,
a directory is added or a file is read again, and the theme that the option
names is then shown if it is there. The settings view refuses a value that
is not one of the choices, since it offers only those.

**Following the system (T15).**

| Option | Type | Default | |
|---|---|---|---|
| `theme_follows_system` | bool | off | Use `theme_dark` or `theme_light`, by the system's appearance. |
| `theme_dark` | choice | `dark` | |
| `theme_light` | choice | `light` | |

The theme in force is worked out in one place from the four options and
what was last reported. `theme.select`, while following, sets the member of
the pair for the present appearance, so that what was chosen stays chosen.

### Protocol (additions; no version change)

| Direction | Message | Meaning |
|---|---|---|
| frontend → engine | `ui.appearance(which)`, a notification | The system is `"dark"` or `"light"`. Sent after attaching and when it changes. A frontend that cannot tell sends nothing. |
| engine → frontend | `ui_faces` | More names (5.7). |
| engine → frontend | `["settings", description]` | An entry with choices may have `choices_shown`: for each choice, its label and its group. |

The Electron frontend reads `matchMedia("(prefers-color-scheme: dark)")` in
the page, which follows the system whatever `color-scheme` the page sets.
The window's colour before the first paint, which is fixed at `#1e1e1e` now,
is taken from the system's appearance.

## 7. Choosing

`theme.select`:

```
+----------------------------------------------------+
| Theme: sol                                         |
|----------------------------------------------------|
|   solarized-dark                  Solarized · dark |
| > solarized-light                Solarized · light |
|   solarized-dark-high-contrast    Solarized · dark |
|   sanityinc-solarized-dark    Solarized (sanityinc) · dark |
|   doom-solarized-dark                  Doom · dark |
+----------------------------------------------------+
```

- The candidates are the themes that are not abstract, in order of family
  and then of name, with the family and the appearance as the annotation.
  Typing narrows by name, family and appearance, so `light` lists the light
  ones. All are listed: the limit of 50 candidates is lifted for this
  prompt.
- The theme under the highlight is shown at once, in every frame
  (`on_select`, with `submit_selects`). Showing does not touch the option.
- Return sets the option (or the member of the pair, T15), and writes it to
  the User settings file as the settings view would, so that the theme
  chosen is the theme next time. `C-g` or Escape shows the theme there was
  before, and writes nothing.
- With an argument (`theme.select NAME`, from the palette field or a key)
  it sets it without asking.
- The terminal's popup shows eight rows and does not scroll now. It is made
  to keep the highlighted row in view, or the chooser is no use there.

`theme.next` and `theme.previous` go through the same list without a prompt,
and write nothing: they are for looking. `theme.check` says the check's
report for the theme in use.

**The settings view.** The three theme options are drop-downs whose entries
are grouped by family (`<optgroup>`) and say dark or light. A change is
written as it is made, as every setting is, so choosing there is its own
preview. `Option` gains `choice_info`, a function from a choice to its label
and group; the description carries the result as `choices_shown`.

## 8. From Emacs's faces to ours

A port sets each of our faces from the Emacs face in the second column, as
the package defines it for a graphical display with full colour. Where the
package does not set that face, the next one listed is used; where it sets
none of them, our face is left to `base`. An attribute that we do not have
(`:inherit` is followed; `:extend`, `:overline` and `:distant-foreground`
are dropped) is left out. A `:box` becomes `box`. Colours the package works
out (`doom-darken`) are written with the function, not the result.

| Ours | Emacs's |
|---|---|
| `default` | `default` |
| `cursor` | `cursor` (its background is our background; our foreground is `default`'s background) |
| `selection` | `region` |
| `gutter` | `line-number`, then `linum`, then `fringe` |
| `placeholder`, `dim` | `shadow` |
| `match` | `lazy-highlight` |
| `match-current` | `isearch` |
| `bracket-match` | `show-paren-match` |
| `error`, `warning`, `added` | `error`, `warning`, `success` |
| `link` | `link` |
| `keyword` | `font-lock-keyword-face` |
| `string` | `font-lock-string-face` |
| `comment` | `font-lock-comment-face` |
| `comment.doc` | `font-lock-doc-face` |
| `function` | `font-lock-function-name-face` |
| `variable` | `font-lock-variable-name-face` |
| `type` | `font-lock-type-face` |
| `constant` | `font-lock-constant-face` |
| `number` | `font-lock-number-face`, then `highlight-numbers-number`, then as `constant` |
| `builtin` | `font-lock-builtin-face` |
| `preprocessor`, `decorator` | `font-lock-preprocessor-face` |
| `operator` | `font-lock-operator-face` |
| `punctuation` | `font-lock-punctuation-face` |
| `property` | `font-lock-property-name-face` |
| `string.escape` | `font-lock-escape-face`, then `font-lock-regexp-grouping-backslash` |
| `string.regexp` | `font-lock-regexp-face`, then `font-lock-regexp-grouping-construct` |
| `tag`, `attribute` | `web-mode-html-tag-face` and `web-mode-html-attr-name-face`, then `nxml-element-local-name` and `nxml-attribute-local-name` |
| `heading` | `outline-1`, then `markdown-header-face-1`, then `org-level-1` (colour and weight; not the size) |
| `modeline`, `modeline-bar` | `mode-line` |
| `modeline-name` | `mode-line-buffer-id` |
| `modeline-dim` | not taken from the package, which has no colour for dim text on the active modeline: `base` mixes the modeline's two colours. The port gives the roles `modeline-fg` and `modeline-bg` the colours of `mode-line`. |
| `modeline-modified` | the package's colour for a warning on the modeline where it has one (Modus's `modeline-warning`). Otherwise not set: `base` uses the theme's warning where it can be read on the modeline. |
| `modeline-alert` | the package's colour for an error on the modeline where it has one. Otherwise not set, as `modeline-modified`. |
| `statusbar` | `mode-line-inactive`: its background, and its foreground where that can be read on it (`legible`), else the text's own colour. The status bar is read all the time, and a package's inactive modeline is often meant not to be. |
| `metabar` | `header-line` |
| `tabbar`, `tab`, `tab-active` | `tab-line`, `tab-line-tab-inactive`, `tab-line-tab-current`; then `tab-bar`, `tab-bar-tab-inactive`, `tab-bar-tab` |
| `sidebar` | `solaire-default-face`, then `treemacs-window-background-face`, then the role `bg-alt` |
| `hover` | the background of `hl-line` |
| `list-selected` | `treemacs-hl-line-face`, then `highlight` |
| `accent` | the package's highlight colour where it names one (Doom's `highlight`), then the foreground of `link` |
| `input` | `widget-field` |
| `button` | `custom-button` |
| `chrome-border`, `divider` | `window-divider`, then `vertical-border` |
| `popup`, `toast` | `company-tooltip`, then `corfu-default`, then `tooltip` |
| `popup-selected` | `company-tooltip-selection`, then `corfu-current` |
| `popup-note` | `company-tooltip-annotation`, then `completions-annotations` |
| `prompt` | `minibuffer-prompt` |
| `diff-added`, `diff-removed`, `diff-changed` | `diff-added`, `diff-removed`, `diff-changed`. Ours are backgrounds of whole rows: where the package gives only a foreground, ours is `blend` of it and `bg` at 0.20. |
| `git-modified`, `git-staged`, `git-untracked`, `git-conflicted`, `git-renamed`, `git-ignored` | `treemacs-git-modified-face`, `-added-`, `-untracked-`, `-conflict-`, `-renamed-`, `-ignored-`; then `diff-hl-change`, `diff-hl-insert`, `diff-hl-delete` for modified, staged and deleted |
| `git-deleted` | `diff-hl-delete`, then `error` |
| `breakpoint` | `dap-ui-breakpoint-verified-fringe`, then `error` |
| `debug-line` | `dap-ui-marker-face`, then `base` |
| `git-heading`, `git-hash`, `git-tag` | `magit-section-heading`, `magit-hash`, `magit-tag` |
| `git-branch-local`, `git-branch-remote`, `git-branch-current` | `magit-branch-local`, `magit-branch-remote`, `magit-branch-current` (then as `git-branch-local`, where the package gives the current branch only a box) |
| `hue-red` and the rest | `ansi-color-red` and the rest, then `term-color-red`; `hue-orange` from the palette's orange, `hue-grey` from `shadow` |

Four rules go with the table, each from a port that needed it:

- **A highlighted row must show.** `popup-selected` and `list-selected` are
  taken from the first face of their row that gives a background (after an
  `:inverse-video` is turned round). A face that is only bold is passed over.
  A foreground the face gives is kept: both frontends draw it.
- **The current tab must differ from the others.** Where the package tells
  `tab-line-tab-current` from `tab-line-tab-inactive` only by the style of a
  box, the `tab-bar` faces are used, and where those say nothing either the
  three tab faces are left to `base`.
- **A face whose two colours are the same** in the package, and which we
  write on (a tab bar that the package never writes on), is not taken: it
  is left to `base`. A mark whose one colour is its meaning (`diff-hl-*`,
  `ansi-color-*`) is taken, and that colour is ours.
- **A name in the git panel must be readable.** Where the package draws a
  branch or a tag as a chip (dark text on a bright ground), the text's
  colour alone cannot be read on the sidebar, and the face is left to
  `base`.
- **`prompt` keeps a background** where `minibuffer-prompt` has one. The
  label is drawn on it.

The roles of 4.2 are set in each port from the same faces: `bg` and `fg`
from `default`, the hues from the `ansi-color-*` faces, `bg-alt` from the
sidebar's background, `accent` as above. A port therefore gets from `base`
only what the package says nothing about.

## 9. Licences

The packages, as each states its licence in its source on 2026-11-29:

| Package | Licence | Notes |
|---|---|---|
| doom-themes | MIT | Stated in `LICENSE` only. Each theme has its own author. |
| zenburn-theme | GPL-3.0-or-later | |
| solarized-theme | GPL-3.0-or-later | No `LICENSE` file; stated in each file. Bundles palettes that are others' (Selenized, Everforest, Flexoki, Kanagawa, Nightfox, Carbon, Apple) with no word on their licences. |
| color-theme-sanityinc-tomorrow | GPL-3.0-or-later | Palette by Chris Kempson, MIT. |
| modus-themes | GPL-3.0-or-later | Copyright of the Free Software Foundation. |
| spacemacs-theme | GPL-3.0-or-later | |
| monokai-theme | GPL-3.0-or-later | Copyright line names no holder. |
| color-theme-sanityinc-solarized | GPL-3.0-or-later | Palette by Ethan Schoonover, MIT. |
| leuven-theme | GPL-3.0-or-later | Copyright of the Free Software Foundation. |
| gruvbox-theme | MIT | |
| dracula-theme | MIT | |
| material-theme | MIT | |
| moe-theme | GPL-3.0-or-later | |
| cyberpunk-theme | GPL-2.0-or-later | The file says version 2 or later; the `LICENSE` file is version 3. The file's statement is the broader and is the one recorded. |

What a port takes from a package is its palette and its choice of a colour
for each face. A palette alone is a short list of values. The choice for
several hundred faces is the substance of the package, and a port follows it
face by face. This design therefore treats every port as a work derived from
the package, and does not rest on an argument that colours cannot be owned.

What follows from that (T19):

- **The file is under the package's licence.** `[source]` records the
  package, the address, the version and commit ported, the author, the
  copyright line as the package has it, the licence as an SPDX identifier,
  the date of the port, and that it is a port (which is the statement of
  change that the GPL asks for).
- **The licences' texts are shipped.** `rig/themes/licences/` holds
  `GPL-3.0.txt`, `GPL-2.0.txt`, and for each MIT package its own notice with
  its copyright line, which is what MIT asks to be kept.
- **The engine stays MIT.** A theme file is data that the engine reads. It
  is not linked with the engine, and the engine runs without it. The two are
  distributed together as an aggregate, which the GPL allows without the
  rest taking its licence. The source of a theme file is the file.
- **The repository says so.** `LICENSE` gains a paragraph: the files under
  `rig/themes/` are under the licence each one states. The wheel holds
  those files, so `pyproject.toml`'s licence becomes the SPDX expression
  `MIT AND GPL-3.0-or-later AND GPL-2.0-or-later`.
- **The check enforces it.** A theme in the package's directory with no
  `licence`, or with one whose text is not shipped, fails the test.

Left out for licence reasons until each has been looked at:

- The palettes that solarized-theme bundles from other projects. The four
  Solarized variants are ported; the other 25 are listed as to do.
- Doom's `monokai-pro`, `-machine`, `-octagon`, `-ristretto` and
  `-spectrum`, which follow Monokai Pro, a product that is sold.
  `doom-monokai-classic` is ported.

This section is a reading of the licences by the author of the design, who
is not a lawyer. The alternative, if the user would rather the wheel were
MIT alone, is to ship the GPL themes as an extension package of their own
(`rig-themes-emacs`, GPL), which T2 already provides for. It costs a
second package to build and install, and the fourteen are then not all in
the chooser of a fresh installation.

## 10. Checking

### 10.1 The check

`python -m rig.tools.themes check [NAME...]` and `theme.check` report,
for a theme:

- every error of 4.5;
- each primary of the palette that it leaves to `base`;
- each face of `base` that it does not set itself, and whether the value
  came from what it extends or from `base`;
- each face it sets that `base` does not have;
- each pair that was repaired (T7), and each face of text that was raised
  (T7a), with the contrast before and after;
- each face whose text is under the floor against its background: 4.5 to 1
  for `default` and for the faces of `[check] text`, 3 to 1 for every other
  face with a foreground. Contrast is
  that of WCAG 2.

`list` prints the catalogue: name, family, appearance, where it is from.

### 10.2 Tests

- `tests/test_theme_format.py`: the format on its own, with files the test
  writes. Palettes that refer to each other, the four functions, `extends`
  to three levels, a variant that is only a palette, faces given as a name,
  each error of 4.5 with its message, the repair of T7 in both directions,
  and the dotted fallback of T10.
- `tests/test_theme_files.py`: for every theme in the package's directory,
  that it has no error, that its licence is one that is shipped, that every
  face of `base` has a value, that nothing was repaired (a shipped theme
  should need no repair), and that every face meets the floor. The known
  exceptions are in `tests/data/theme_contrast.toml`, each with the theme,
  the face, the contrast it has and the reason ("comments, as the original
  has them"). An exception that is no longer needed fails the test, so the
  list stays true.
- `tests/test_themes.py`, which is there: `dark` and `light` face by face
  against the values they have now, so that T11 is seen to hold; the
  chooser's preview, Return and cancel through `HeadlessUI`; two frames
  changing together; a person's file in the config directory found, chosen,
  saved with a change and seen to change, saved with an error and seen not
  to; the pair and `ui.appearance`; a name from `settings.toml` applied when
  `init.py` defines the theme; an extension's themes listed before it is
  loaded and gone when it is disabled.
- `tests/test_frontends.py`: the nearest of 256 for a table of colours, the
  choice by `COLORTERM`, and the selection, a diff's rows, the gutter's
  marks, the popup and a message each in its face.
- `frontend/test`: the custom properties for the new faces, and the grouped
  choices of the settings view.

### 10.3 Pictures

`npm run smoke`, when `RIG_SMOKE_SHOTS` names a directory, ends with a
pass over every theme. It opens a fixed sample: a window of Python, one of
TypeScript and one of Markdown, the workbench with the file tree and the git
panel showing a modified, a staged and an untracked file, and the prompt of
`theme.select` open. It saves `theme-<name>.png` for each. With no
directory named it does the same for `dark`, `light` and one ported theme
and checks, by reading computed styles, that the text, the three sidebars,
both bars and the popup changed colour and that no element was replaced.

The pictures are looked at by whoever adds the theme, beside a picture of
the same theme in Emacs where there is any doubt, and the PR says that they
were.

For the terminal frontend the same sample is drawn to a recorded screen and
the escape sequences are checked in a test; a picture is taken by hand.

## 11. Stages

Each ends in something that runs and is committed.

1. **This document.**
2. **The format and the faces.**
   - 2a. `themes.py`: the format, the catalogue, working out, the check and
     its tool; `base`, `dark` and `light` as files; `define_theme` over it;
     T13; reading again on save; extensions' themes. No new face yet: `dark`
     and `light` are shown to be what they were.
   - 2b. The new faces of section 5 in the engine and the Electron frontend:
     `ui_faces`, the custom properties, and the stylesheet's literals and
     opacities replaced. The dotted captures and `@heading`.
   - 2c. The terminal frontend: 256 colours, and the surfaces it does not
     draw in their faces now.
3. **Choosing.** The chooser with its preview, `theme.next`, the settings
   view's grouped drop-downs, the pair and `ui.appearance`, the pass of
   pictures in the smoke test.
4. **The themes**, each PR with its pictures and its licences' texts:
   - 4a. zenburn, monokai, dracula, leuven, cyberpunk, material, spacemacs,
     moe.
   - 4b. solarized-theme (four variants), sanityinc-solarized,
     sanityinc-tomorrow (five), gruvbox (seven), modus (eight).
   - 4c. doom-themes: the abstract `doom`, then one, one-light, dracula,
     gruvbox, gruvbox-light, nord, nord-light, solarized-dark,
     solarized-light, tokyo-night, monokai-classic. The other 66 are listed
     in this document as to do.

Stages 1 to 3 are one PR. Stage 4 is three.

## 12. Not part of this

- A theme editor in the interface; reading a `*-theme.el` or a VS Code
  theme at run time; themes not in the ticket's list. (The ticket.)
- Rewriting the queries to emit the finer capture names (T10). The faces
  are there and the ports set them; a query takes them up when it is next
  revised.
- Telling light from dark in a terminal (OSC 11). `theme` is used there.
- A face for the current line, or for the current line's number. Nothing
  draws either yet, so there is nothing to colour.
- Watching the disk for a theme changed by another program.

## 13. For the user to decide

1. **Licences (T19, section 9).** Decided, 2026-11-29: the GPL theme files
   are in this repository and its wheel, each under its own licence, and
   the wheel's licence expression says so.
2. **Whether a face replaces or merges (4.1).** The design replaces, which
   is simpler to reason about and makes a variant say all of a face that it
   changes.
3. **The 25 other palettes of solarized-theme and the 66 other Doom
   themes** are to do. Say if any should be in the first round.

## 14. Risks

- **`dark` and `light` moving by a shade** when they become files. They are
  compared face by face with the present values in a test (T11).
- **The stylesheet.** Replacing some forty opacities by faces touches every
  surface. The smoke test's checks of colours, and pictures of `dark` and
  `light` before and after, are the guard.
- **Start-up.** Only the chosen theme's files are read, and the catalogue is
  a listing of two or three directories. The benchmark of start-up is run
  before and after stage 2a.
- **A preview at every move of the highlight** sends every face in use to
  every frame. A theme worked out once is kept, so the cost is the sending:
  some hundreds of small messages. It is measured in stage 3, and delayed by
  a few milliseconds if it has to be.
- **Fidelity.** A port is made by reading a package's source, and a mistake
  in it looks like a matter of taste. The pictures, and the mapping written
  once, are what there is against it.

## 15. As built

Stages 1 to 3, as designed, with these differences and additions:

- **A name that no theme has is kept however it was set** (T13 was changed
  to say so). The option cannot tell a file's value from one set by hand.
- **`theme.select` writes the choice to the User settings file.** The
  design had it set the option only, which a restart forgot. If the file
  cannot be written (it is open with unsaved changes, or does not parse)
  the theme is still shown, and the message says why it was not kept.
- **The chooser opens on the theme in use**, so opening it changes nothing.
- **A theme that cannot be read is in the chooser**, marked "cannot be
  read". Moving to it shows nothing new, and Return says what is wrong.
- **What is still an opacity in the stylesheet is a state**: a button that
  cannot be pressed, a tab being dragged, the toggles of the meta bar that
  are off, the modeline of a window without the keyboard, and four or five
  texts at 85%. Text that was muted by an opacity is in `dim`,
  `sidebar-heading`, `popup-note` or `prompt` now.
- **A row that is selected by the pointer in the file tree is in `hover`**,
  and `list-selected` is for the row the keyboard is on and for the current
  project.
- **The terminal frontend's popup scrolls** to keep the highlighted row in
  view, and shows a candidate's annotation in `popup-note`.
- **Working out `dark` takes 1.2 ms** the first time and listing the themes
  0.4 ms (macOS arm64, 2026-11-29), so nothing was done about start-up.

Verified:

- `tests/test_theme_format.py` (30): the format on its own, each error
  with its message, the repair of T7, the check, the dotted captures.
- `tests/test_theme_files.py`: every shipped theme whole, readable and
  licensed; `dark` and `light` face by face against what they were.
- `tests/test_themes.py` (13): the chooser's preview, cancelling, keeping;
  the pair and `ui.appearance`; a person's file found, chosen, saved with a
  change, saved with a mistake, put right; a name from `settings.toml` that
  `init.py` defines, and one that nothing defines.
- `tests/test_ext_loading.py`: an extension's themes chosen before it is
  loaded, gone when it is disabled, back when it is enabled.
- `tests/test_frontends.py`: the terminal's colour depth, the nearest of
  256, the selection, a diff's row and its mark, and in a pseudo-terminal
  the 256-colour output and the popup's face.
- `npm test` (54) and `npm run smoke`, with two checks under `themes.`:
  the chooser open over the sample of 10.3, each theme checked on six
  surfaces against what the engine says of it as the highlight moves, with
  no element rebuilt, Escape going back; and the pair following
  `nativeTheme`. Pictures of the sample in `dark` and `light`, and of the
  workbench, the git panel, the tabs and the settings view after the
  stylesheet lost its own colours, were saved and looked at.

Not done, and not verified:

- **Stage 4** was not part of that PR: section 16.
- **The Markdown heading as `@heading`** is tested by
  `tests/test_tree_languages.py`, which is skipped where the grammar is not
  built, and it was not built here.
- **The settings view's grouped drop-down** is tested as a function
  (`choiceGroups`); the system's own list was not clicked in the smoke test.
- **The terminal frontend by eye.** Its escape sequences are tested; no
  picture of it under a theme was taken.
- **`theme.check` says its report as a message**, which a long report
  overflows. The tool at a shell prints all of it.
- **Preview speed with many themes and frames** (section 14) was not
  measured: there are two themes.
- **By eye in a visible window**, by a person: not done here.

## 16. Stage 4, as built

The fourteen packages are ported: 51 themes, in 59 files with the eight
abstract themes that the families share. With `dark` and `light` the
chooser has 53.

| Family | Themes | Package, at | Licence |
|---|---|---|---|
| Zenburn | `zenburn`, `zenburn-light`, `zenburn-high-contrast` | zenburn-theme, `1e19072` | GPL-3.0-or-later |
| Monokai | `monokai` | monokai-theme, `dacd9d8` | GPL-3.0-or-later |
| Dracula | `dracula` | dracula-theme, `538b8d2` | MIT |
| Leuven | `leuven`, `leuven-dark` | leuven-theme, `da162cd` | GPL-3.0-or-later |
| Cyberpunk | `cyberpunk` | cyberpunk-theme, `1fd5350` | GPL-2.0-or-later |
| Material | `material`, `material-light` | material-theme, `6823009` | MIT |
| Spacemacs | `spacemacs-dark`, `spacemacs-light` | spacemacs-theme, `b24b756` | GPL-3.0-or-later |
| Moe | `moe-dark`, `moe-light` | moe-theme, `6a5c85c` | GPL-3.0-or-later |
| Solarized | `solarized-dark`, `-light`, `-dark-high-contrast`, `-light-high-contrast` | solarized-theme, `b213a83` | GPL-3.0-or-later |
| Solarized (sanityinc) | `sanityinc-solarized-dark`, `-light` | color-theme-sanityinc-solarized, `f424318` | GPL-3.0-or-later |
| Tomorrow (sanityinc) | `sanityinc-tomorrow-day`, `-night`, `-blue`, `-bright`, `-eighties` | color-theme-sanityinc-tomorrow, `3b7af32` | GPL-3.0-or-later |
| Gruvbox | `gruvbox`, `gruvbox-dark-soft`, `-medium`, `-hard`, `gruvbox-light-soft`, `-medium`, `-hard` | gruvbox-theme, `ba1f46d` | MIT |
| Modus | `modus-operandi` and `modus-vivendi`, each plain, `-tinted`, `-deuteranopia`, `-tritanopia` | modus-themes, `7827434` | GPL-3.0-or-later |
| Doom | `doom-one`, `-one-light`, `-dracula`, `-gruvbox`, `-gruvbox-light`, `-nord`, `-nord-light`, `-solarized-dark`, `-solarized-light`, `-tokyo-night`, `-monokai-classic` | doom-themes, `a592029` | MIT |

Each was ported from the head of the package's default branch as it was on
2026-11-29, at the commit shown, which each file records with the package's
version, author and copyright line.

How it was done:

- Each package was read and ported by an agent working from one written
  guide and the mapping of section 8, and then a second time when reading
  the first reports together showed gaps in the mapping. The rules added
  then are in section 8: a highlighted row must show, the current tab must
  differ, a bar that is one flat colour is not written on, a name in the
  git panel must be readable, and what is written on the modeline is
  derived from the modeline's own colours.
- Palette values were copied, and for Doom, Modus and Gruvbox pulled out
  of the package's text by a script and compared with it by a script.
- `gruvbox` is not `gruvbox-dark-medium` in the package (its faded colours
  differ), so it has a palette of its own.

What changed outside the theme files, because the ports needed it:

- **The check measures a face against the ground it is drawn on**
  (`[check.on]`, 4.1). Before, a buffer's name on the modeline was measured
  against the text's background.
- **`legible(c, ground, otherwise)`** (4.3), with which `base` keeps a
  warning, an error and dim text on the modeline readable in every theme.
  The roles `modeline-fg` and `modeline-bg` are new.
- **The colour of a `box` or an `underline`** may be a palette colour.
- **The frontends draw** the ground of `prompt`, and the text colour of
  `popup-selected` and `list-selected`: some packages draw the prompt as a
  chip, or a highlighted row in a strong colour with dark text on it.
- **A box on a modeline face is not drawn** in the Electron frontend, where
  it would be around each item of the line.
- **`placeholder` in `dark` and `light`** is a little stronger: it is read
  on a field's ground, and was faint there.

Verified:

- `tests/test_theme_files.py` over all 62 files: every theme without an
  error, every face of `base` with a value, no pair repaired, every licence
  stated and its text shipped, the source recorded.
- The contrast floor, with 368 known exceptions over 40 themes in
  `tests/data/theme_contrast.toml`, each with the Emacs face or the
  package's colour that it comes from. Most are a light variant's yellow,
  orange or cyan on its pale ground, a package's muted grey for comments,
  line numbers and `shadow`, and the canonical Solarized Light, whose own
  body text is 4.1 to 1. 13 themes have none.
- `npm run smoke` with pictures: the chooser walked over all 53, each
  checked on the text, the keyword colour, the sidebars, both bars and the
  popup against what the engine says of it. The 53 pictures were looked at,
  which found three faults in the stylesheet (the text of the current row
  of a sidebar, an annotation on a highlighted popup row, boxes around the
  items of a modeline), since fixed.

Not done, and not verified:

- **No port was compared with the theme running in Emacs.** There is no
  Emacs here. The ports were made by reading each package's source, and
  what was checked is that values agree with that source and that the
  result is whole and readable. A wrong reading of which face a package
  means looks like a matter of taste and would not be caught.
- **Two colours of each solarized-theme variant are computed** (`s-line`,
  and the sidebar's ground), by a reimplementation of the package's blend
  in LAB space. They were not checked against Emacs.
- **Five Doom themes use a colour that Emacs chooses at run time**
  (`:distant-foreground`, for search matches, and for one field in
  `doom-tokyo-night`). Which colour Emacs shows was worked out from memory
  of its rule, and the two cases in `doom-tokyo-night` are near its
  threshold.
- **The 66 other Doom themes**: 1337, acario-dark, acario-light, ayu-dark,
  ayu-light, ayu-mirage, badger, bluloco-dark, bluloco-light,
  challenger-deep, city-lights, dark+, earl-grey, ephemeral, fairy-floss,
  feather-dark, feather-light, flatwhite, henna, homage-black,
  homage-white, horizon, Iosvkem, ir-black, lantern, laserwave, manegarm,
  material-dark, material, meltbus, miramare, molokai, monokai-machine,
  monokai-octagon, monokai-pro, monokai-ristretto, monokai-spectrum,
  moonlight, nord-aurora, nova, oceanic-next, oksolar-dark, oksolar-light,
  old-hope, opera-light, opera, outrun-electric, palenight, peacock, pine,
  plain-dark, plain, rouge, shades-of-purple, snazzy,
  solarized-dark-high-contrast, sourcerer, spacegrey, tomorrow-day,
  tomorrow-night, vibrant, wilmersdorf, winter-is-coming-dark-blue,
  winter-is-coming-light, xcode, zenburn. With `doom-base` there, each is a
  palette, a few names and a few faces. The five that follow Monokai Pro
  wait on its licence (section 9).
- **The 25 other themes of solarized-theme**, whose palettes are other
  projects' and whose licences were not looked at (section 9).
- **Moe's accent flavours** (`moe-theme-flavours.el`).
- **The terminal frontend under the ported themes** was not looked at. Its
  drawing is tested with `dark`.
- **The finer syntax faces** that the ports set (`variable`, `builtin`,
  `comment.doc`, `preprocessor`) are drawn only where a query emits them,
  and the queries still emit the eight (section 12).

## 17. The themes of VS Code (ALG-15)

The themes of VS Code's chooser, in the format of section 4. They are made
by a converter and checked in; the editor does not read a VS Code theme when
it runs.

### 17.1 The converter

`python -m rig.tools.vscode_theme THEME.json --title "Dark+" --type dark
-o rig/themes/vscode-dark-plus.toml`, with `--source KEY=VALUE` for each
entry of `[source]`. `--type` is the theme's `uiTheme` in its extension's
`package.json`: `dark`, `light`, `hc-dark` or `hc-light`.

- **A VS Code theme is JSON with comments.** `colors` gives the workbench's
  colours by name, `tokenColors` the colours of text by TextMate scope, and
  `include` the theme it is built on (Dark Modern on Dark+, and Dark+ on
  Dark (Visual Studio)). An included theme is read first and the theme's own
  goes over it.
- **A theme gives only what it changes.** The rest are VS Code's defaults
  for a theme of its type. They are in `rig/tools/vscode_defaults.json`:
  134 colours, each with a value for the four types, taken from VS Code's
  source by a script. A value is a colour, nothing, a reference to another
  colour, or one of VS Code's own functions of colours (`transparent`,
  `lighten`, `darken`, `oneOf`, `lessProminent`), which the converter works
  out as VS Code does.
- **Many of VS Code's colours are partly transparent.** We have no
  transparency (T4), so each is laid over the ground it is drawn on: a
  selection over the text's ground, a hovered row over the sidebar's.
- **What it writes is hex.** A VS Code theme has no palette of names. The
  `[palette]` holds the roles of 4.2, and each face has its colours written
  out.
- It says, to standard error, each face it could give no colour and left to
  `base`, and each kind of text that the theme has no rule for.

### 17.2 From VS Code's colours to our faces

The first colour of a row that the theme or VS Code's defaults give is used.

| Ours | VS Code's |
|---|---|
| `default` | `editor.foreground` on `editor.background` |
| `cursor` | `editorCursor.foreground` (its ground), `editor.background` (the character under it) |
| `selection` | `editor.selectionBackground`, and `editor.selectionForeground` where there is one |
| `gutter` | `editorLineNumber.foreground` |
| `placeholder` | `input.placeholderForeground` |
| `match`, `match-current` | `editor.findMatchHighlightBackground`, `editor.findMatchBackground`, each with its `...Foreground` and its `...Border` as a box |
| `bracket-match` | `editorBracketMatch.background`, with `editorBracketMatch.border` as a box |
| `error`, `warning`, `info` | `editorError.foreground`, `editorWarning.foreground`, `editorInfo.foreground` |
| `added` | `gitDecoration.addedResourceForeground`, then `editorGutter.addedBackground` |
| `link` | `textLink.foreground` |
| `dim` | `descriptionForeground` |
| `sticky` | `editorStickyScroll.background`, then the text's ground, which is VS Code's default for it |
| `breakpoint`, `debug-line` | `debugIcon.breakpointForeground`, `editor.stackFrameHighlightBackground` |
| `diff-added`, `diff-removed` | `diffEditor.insertedLineBackground` then `insertedTextBackground`; `removedLineBackground` then `removedTextBackground` |
| `diff-changed` | a fifth of `editorGutter.modifiedBackground`: VS Code has no row of this kind |
| `modeline` (the terminal's) | `statusBar.foreground` on `statusBar.background`: the terminal has no other bar |
| `modeline-fg`, `modeline-bg` (roles) | `tab.activeForeground` and `editorGroupHeader.tabsBackground`. VS Code has no strip of a window's own, and the strip its tabs are in is the nearest thing. |
| `metabar` | `titleBar.activeForeground` on `titleBar.activeBackground` |
| `sidebar` | `sideBar.foreground` (then `foreground`) on `sideBar.background` |
| `sidebar-heading` | `sideBarSectionHeader.foreground`, then `sideBarTitle.foreground` |
| `statusbar` | `statusBar.foreground` on `statusBar.background` |
| `tabbar`, `tab`, `tab-active` | `editorGroupHeader.tabsBackground`; `tab.inactiveForeground` on `tab.inactiveBackground`; `tab.activeForeground` on `tab.activeBackground` |
| `hover` | `list.hoverBackground` |
| `list-selected` | `list.activeSelectionForeground` on `list.activeSelectionBackground` |
| `input` | `input.foreground` on `input.background`, with `input.border` as a box |
| `button` | `button.foreground` on `button.background`, with `button.border` as a box |
| `accent` | `focusBorder` |
| `chrome-border` | `contrastBorder`, then `editorWidget.border`, `widget.border`, `input.border` |
| `divider` | `contrastBorder`, then `sideBar.border`, `editorGroup.border`, `panel.border` |
| `scrollbar` | `scrollbarSlider.background` |
| `git-modified`, `git-staged`, `git-untracked`, `git-conflicted`, `git-deleted`, `git-renamed`, `git-ignored` | `gitDecoration.modifiedResourceForeground`, `added...`, `untracked...`, `conflicting...`, `deleted...`, `renamed...`, `ignored...` |
| the hues (roles) and `hue-red` and the rest | `charts.red`, `charts.orange`, `charts.yellow`, `charts.green`, `charts.blue`, `charts.purple`, which VS Code has for coloured things in its workbench; `terminal.ansiCyan`, since it has no cyan of that kind; `icon.foreground` for grey |
| `popup` | `quickInput.foreground` on `quickInput.background`, then the `editorWidget` pair |
| `popup-selected` | `quickInputList.focusForeground` on `quickInputList.focusBackground`, then the `list.activeSelection` pair |
| `popup-note` | `descriptionForeground` |
| `prompt` | the popup's text colour, bold. VS Code's quick input has no label before what is typed. |
| `toast` | `notifications.foreground` on `notifications.background` |
| `shadow` | `widget.shadow` |

The ground of a region falls back to `editor.background`: a high contrast
theme gives most regions none of their own.

Left to `base`: the faces of the git panel (`git-heading`, `git-hash`, the
branches and tags), which `base` draws in the roles; `media-backdrop`; and
the three written on the modeline, which `base` keeps readable (section 16).

### 17.3 From TextMate scopes to our faces

Each face of text is asked of the scopes in its row, and takes the first
that a rule of the theme matches. A rule matches a scope that its selector
is, or is the start of at a dot. Of several rules, the one with the longer
selector gives the colour, and the later of two alike, as in VS Code. Bold,
italic and underline come the same way.

| Ours | Scopes |
|---|---|
| `keyword` | `keyword.control`, `keyword`, `storage.type` |
| `string` | `string` |
| `comment`, `comment.doc` | `comment`; `comment.block.documentation`, `comment` |
| `function` | `entity.name.function`, `support.function` |
| `type` | `entity.name.type`, `support.type`, `support.class`, `storage.type` |
| `number` | `constant.numeric` |
| `constant` | `constant.language`, `constant` |
| `decorator` | `entity.name.function.decorator`, `meta.decorator`, `entity.name.function` |
| `variable` | `variable` |
| `builtin` | `support.function`, `support` |
| `preprocessor` | `meta.preprocessor`, `keyword.control.directive` |
| `operator`, `punctuation` | `keyword.operator`; `punctuation` |
| `property`, `attribute`, `tag` | `variable.other.property`, `support.type.property-name`, `meta.object-literal.key`; `entity.other.attribute-name`; `entity.name.tag` |
| `heading` | `markup.heading`, `entity.name.section` |
| `string.escape`, `string.regexp` | `constant.character.escape`; `string.regexp` |

A rule with no scope gives its colour and style to text of any scope, under
every rule that matches; its colour is the colour of the theme's text where
the theme names no `editor.foreground`. Text that the theme has no rule for
has that, or the text's own colour, as it does in VS Code, and not `base`'s.

Where this falls short: we have one face for a keyword, and VS Code's themes
often have two colours. In Dark+ `if` and `return` are purple
(`keyword.control`) and `def` and `class` are blue (`storage.type`); ours
are all the first. A selector that needs a parent scope (`meta.embedded
string`) is matched on its last scope alone. `semanticTokenColors` are not
read.

### 17.4 High contrast

A high contrast theme tells things apart by a line around them where another
theme tells them apart by their ground. VS Code has `contrastBorder` and
`contrastActiveBorder` for it, which are nothing in any other theme.

- No face was missing. What was missing was the drawing of a face's `box`
  outside the text: the Electron frontend now draws the box of `tab`,
  `tab-active`, `hover`, `list-selected`, `popup-selected`, `input` and
  `button` as a line just inside the edge of the thing.
- `contrastBorder` is the `box` of the tabs, fields and buttons, and the
  colour of `chrome-border` and `divider`, so the regions have lines between
  them. `contrastActiveBorder` is the `box` of `hover`, `list-selected`,
  `popup-selected` and the current tab, which has the same colours as the
  other tabs and is told from them by that line alone. The focused window's edge was already `accent`, which is
  `focusBorder`.
- A high contrast theme has `[check] floor = 7` (4.1), so the check holds
  all its text to 7 to 1, where it holds another theme's to 3.

### 17.5 What was added

All in the family "VS Code", each under a name that starts `vscode-` and
with VS Code's name for it as its title. The chooser shows the title beside
the name and finds a theme by either, so typing `dark+` finds it.

| Name | Title | From |
|---|---|---|
| `vscode-light-2026`, `vscode-dark-2026` | Light 2026, Dark 2026 | VS Code |
| `vscode-light-modern`, `vscode-dark-modern` | Light Modern, Dark Modern | VS Code |
| `vscode-light-plus`, `vscode-dark-plus` | Light+, Dark+ | VS Code |
| `vscode-light-vs`, `vscode-dark-vs` | Light (Visual Studio), Dark (Visual Studio) | VS Code |
| `vscode-hc-dark`, `vscode-hc-light` | Dark High Contrast, Light High Contrast | VS Code |
| `vscode-quiet-light`, `vscode-abyss`, `vscode-kimbie-dark`, `vscode-monokai-dimmed`, `vscode-red` | Quiet Light, Abyss, Kimbie Dark, Monokai Dimmed, Red | VS Code, which copied them from colorsublime.com |
| `vscode-monokai`, `vscode-solarized-dark`, `vscode-solarized-light`, `vscode-tomorrow-night-blue` | Monokai, Solarized Dark, Solarized Light, Tomorrow Night Blue | VS Code, likewise; see 17.6 |
| `vscode-cpp-light`, `vscode-cpp-dark`, `vscode-cpp-light-2017`, `vscode-cpp-dark-2017` | Light and Dark (Visual Studio - C/C++), and the 2017 pair | Microsoft's C/C++ extension |

Sources and licences:

- **VS Code**, 1.149.0 at `0364381`, MIT, Copyright (c) Microsoft
  Corporation.
- **The nine from colorsublime.com.** VS Code records them as copied from
  Colorsublime-Themes (`c10fdd8b`) and ships that project's MIT notice,
  Copyright (c) 2015 Colorsublime.com, in its `ThirdPartyNotices.txt`. Both
  notices are in `rig/themes/licences/vscode.txt`. VS Code's own record
  for the Abyss theme still carries the note "TODO check the licenses, we
  can easily drop the themes": Colorsublime collected themes by many
  authors, and neither it nor VS Code names a licence for each. We rely on
  what VS Code ships them under, as VS Code does.
- **Microsoft's C/C++ extension**, `Themes` 2.1.0 at `9e3516f`, MIT,
  Copyright (c) Microsoft Corporation: `licences/vscode-cpptools.txt`.

### 17.6 The five that ALG-14 was thought to provide

Each was converted and put beside its Emacs counterpart, face by face.

| VS Code's | Beside | What differs | Outcome |
|---|---|---|---|
| Monokai | `monokai` | The palette is the same. Types are green where the Emacs port has them blue, variables are plain where it has them orange, and the bars and popups are another grey. | Added |
| Solarized Dark, Solarized Light | `solarized-dark`, `solarized-light` | The palette is the same. A selection is a quiet tint where the Emacs port turns the text round; types are orange and constants yellow where it has yellow and blue; the cursor is red in the dark one. | Added |
| Tomorrow Night Blue | `sanityinc-tomorrow-blue` | The ground and the palette are the same, and nearly every kind of text has another colour of it: keywords are purple, not green; strings green, not aqua; functions blue, not orange. | Added |
| Nord | `doom-nord` | Seven of the eight kinds of text are the same colour, and the grounds differ by a shade. | Not added |

Someone used to the first four in VS Code would notice at once, and the
converter makes each a file, so they are in under VS Code's family. Nord
comes from the Nord project's own extension, not from VS Code.

### 17.7 As built, and what was not verified

- `tests/test_vscode_theme.py` (10): the converter with themes made up for
  the tests, and the table of defaults against the mapping.
- `tests/test_theme_files.py` over the 23: no error, every face of `base`
  with a value, nothing repaired, the licence and its text.
- 109 faces of the 23 are under the floor and are in
  `tests/data/theme_contrast.toml`, each with the VS Code colour it comes
  from and whether the theme or VS Code's default gave it. 32 of them are
  the two high contrast themes at their floor of 7: VS Code's own colours
  for an error, a keyword or a git state are between 4 and 7 to 1 there.
  Six themes have none.
- `npm run smoke` with pictures: the 23 walked in the chooser with the rest,
  each checked on six surfaces. The pictures were looked at.
- The exact commands that made the files are not in the repository: each is
  the converter with the title, type and `[source]` that the file records.

Not done, and not verified:

- **No theme was looked at beside VS Code.** There is no VS Code here. The
  values agree with VS Code's files and its defaults; whether a surface of
  ours is the one a VS Code user would expect that colour on is a judgement
  in the table of 17.2.
- **The defaults table** was taken from VS Code's source by a script and 68
  of its 133 entries were compared with the source by eye. The converter's
  arithmetic for `lighten`, `darken` and `lessProminent` follows VS Code's
  code as read, and was not run against VS Code.
- **One keyword face** (17.3), so the two-colour keywords of the Visual
  Studio themes are one colour.
- **Nord** is not added (17.6).
- **The terminal frontend** draws no box outside the text, so a high
  contrast theme has its colours there and not its lines.
