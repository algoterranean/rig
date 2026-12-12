# Key menus

Status: built (ALG-46), all three stages. Section 11 says what was built and
what was not.

The ticket: look at how the menus of bitmacs work, and design something
similar for Rig. It need not be as complete. The skeleton must be there, and
a user must be able to change the menus as much as they like, in the
settings or in `init.py`.

## 1. What bitmacs has

Bitmacs is the user's Emacs configuration. Its menus are hydras, defined
with `pretty-hydra-define`, one file for each menu in `src/menus/`.

- `C-;` opens the main menu. The menu is a panel of keys in columns, and
  each column has a heading.
- A key of the panel runs the command that is written beside it. Some keys
  open another menu: files, buffers, windows, projects, git and others.
- A menu closes after a key by default. A menu or one item can be made to
  stay open, so that a key can be pressed again and again. The windows menu
  and the keys that change the size of the text work that way.
- `q` closes a menu. A key that the menu does not have gives a warning.
- An item of the toggle menu shows whether its mode is on.
- A title can be worked out when the menu is drawn. The projects menu shows
  the name of the current project.
- A major mode can have a menu of its own, and `m` in the main menu opens
  the menu of the current buffer's mode.

Nobody has to remember a binding to use these menus. The panel shows every
key, so a user finds a command by reading.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| K1 | The feature is called a **key menu**. In code it is `rig/keymenu.py`, `ed.key_menus`, the commands `keymenu.*` and the redraw event `keymenu`. | "Menu" alone already means the application menu (`rig/menu.py`, ENGINE 8.6), which is the bar that the frontend draws along the top. |
| K2 | A menu is data in the engine. The engine handles the keys, and a frontend only draws what the engine describes. | The same division as everywhere else (WORKSPACE 2). The terminal frontend and the Electron frontend then behave the same way. |
| K3 | An item names a command or another menu. It holds the name and not the function. | A keymap does the same (ENGINE 7.2). A command that is defined again needs no change to a menu, and a settings file can name a command. |
| K4 | A menu closes after a key unless the menu or the item has `stay`. | These are the blue and red heads of a hydra, with one word in place of the colours. |
| K5 | The open menu takes every key of the keyboard. `C-g` and `<escape>` always close it. `q` closes it and `<backspace>` goes back to the menu before, unless an item has that key. | A menu whose keys sometimes go to the text is hard to predict. The two keys that always close are the two that cancel everywhere else. |
| K6 | A key that the menu does not have gives a warning and the menu stays open. The option `key_menu_foreign_keys = "run"` closes the menu instead and lets the key do what it does elsewhere. | The first is what bitmacs does (`:foreign-keys warn`). The second is the other common choice, and one option covers it. |
| K7 | A menu can be opened wherever the keyboard is, a prompt or the input cell of a conversation included, and then takes the keys there. It is hidden and takes no key while another prompt has the keyboard, or while a command waits for one key (`Ask.char`). | The key that opens the main menu must work everywhere, or the menu is no way to find a command. An item that stays open can run a command that asks a question: the answer must go to the question, and a click on an item of a visible menu would be taken as the answer. |
| K8 | Menus are changed in two places: the `[menus]` table of `~/.rig/settings.toml`, and Python (`ed.key_menus`) in `init.py` or an extension. | The ticket asks for either, and both are cheap. The file is for a user who wants one more key, and Python is for a title that is worked out or a menu that an extension brings. |
| K9 | The `[menus]` table is a list of changes that is applied over the menus that code defined, each time a menu is used. Code never sees the changes. | The file is read again whenever it is saved. With the changes kept apart, reading it again cannot leave anything of the earlier version behind. |
| K10 | A project's `.rig/settings.toml` may not change menus. | That file is read without asking from a directory that may have come from anywhere (SETTINGS S3). A menu says which command a key runs. |
| K11 | Opening a menu is not recorded in a keyboard macro and is not replayed. The command that a key of the menu ran is recorded. | A replay runs commands and presses no keys, so a menu that a replay opened would be left open at the end. |
| K12 | A count typed before `keymenu.main` goes to the command that a key of the menu runs. A menu that is dismissed with nothing run (`q`, `C-g`, `<escape>`, the timeout) ends the count. | A hydra passes the prefix argument on too. `C-u 3 C-; ...` then means what `C-u 3` means before the command's own key. A count that outlived a dismissed menu would apply to an unrelated command later. |
| K13 | A mode's menu is the menu called `NAME-mode`, for example `python-mode`. `keymenu.mode` opens the menu of the buffer's mode, or of the nearest mode that it is made from. | A name is the whole convention. A settings file can define a mode's menu with nothing more than the right name. |
| K14 | The standard menus are a start and not a catalogue: main, files, buffers, windows, projects, search, git, agents, code, toggle, help and `python-mode`. | The ticket asks for the skeleton. A test checks that every item names a command that exists. |

## 3. A menu

A menu has a name, a title, a default for `stay`, and columns. A column is
a heading with items under it, and both are kept in the order in which they
were added.

An item has these parts.

| Part | Meaning |
|---|---|
| `keys` | A key or a sequence of keys in key notation (ENGINE 4.7): `f`, `<space>`, `g o`. |
| `command` or `menu` | What the keys do: run the command of this name, or open the menu of this name. An item has exactly one of the two. |
| `label` | The text beside the keys. Without one, the label is made from the name: `git.stage_all` gives "stage all". |
| `stay` | Whether the menu stays open afterwards. Without one, the menu's own `stay` decides. |
| `args` | Arguments for the command, as `engine.call` would pass them. |
| `option` | The name of an option. Its value in the focused buffer is shown beside the label: `[on]`, `[off]`, or the value as text. |

An item takes the place of every item that its keys would reach. Adding an
item on `c` removes an older item on `c` and an older item on `c x`, because
`c x` could never be typed again. No menu can therefore hold two items that
one key sequence leads to, and adding an item never fails for that reason.

`C-g` and `<escape>` cannot be the first key of an item.

## 4. Changing the menus

### 4.1 In `settings.toml`

The `[menus]` table of `~/.rig/settings.toml` has one table for each menu.

```toml
[menus.main]
title = "Main"            # optional
stay = false              # optional
remove = ["z", "g"]       # keys whose items are taken out
replace = false           # true: start from nothing, not from the menu as it was

[menus.main.columns.Mine]
e = "eval_buffer"                                      # a key and a command
k = { command = "buffers.kill", label = "kill this buffer" }
n = { menu = "notes" }                                 # a key that opens another menu
w = { command = "option.toggle", args = ["wrap"], option = "wrap", stay = true }

[menus.notes.columns.Notes]                            # a new menu
m = "show_messages"
```

- A table for a menu that exists changes that menu. The title and `stay` are
  set, the keys in `remove` are taken out, and then the items are added.
- A table for a name that no menu has defines a new menu.
- A column that exists gets the new items at its end. A new column is added
  after the others.
- The file is read when the editor starts and whenever it is saved from a
  buffer. Anything that is wrong in the table is skipped and reported in one
  warning, with the place and the reason, as for options.

The changes are kept apart from the menus (K9). `KeyMenus.resolved(name)`
gives a copy of the menu with the changes applied, and that copy is what is
drawn and what the keys are looked up in.

### 4.2 In Python

```python
from rig import ed

main = ed.key_menus.menu("main")  # the menu, or a new empty one
main.add("Mine", "e", "eval_buffer")
main.add("Mine", "n", menu="notes", label="my notes")
main.add("Mine", "+", "view.scale_up", stay=True)
main.remove("z")

ed.key_menus.define(  # a whole menu, replacing any of that name
    "notes",
    lambda: f"Notes ({len(ed.buffers)} buffers)",  # a title can be a function
    stay=False,
    columns={
        "Notes": [
            ("m", "show_messages"),
            ("s", "files.save", "save"),
            {"key": "w", "command": "option.toggle", "args": ("wrap",), "option": "wrap"},
        ],
    },
)
```

`define`, `menu` and `add` record what they registered under the module that
called them (EXTENSIONS 5). Evaluating `init.py` again removes the items and
menus that it no longer adds, and keeps a menu that `menu` made there and
still asks for. An item that replaced a standard item is not
put back when it is removed. A key binding behaves the same way.

Where the file and Python both change one key of one menu, the file's change
is the one that is used, because it is applied last (K9).

## 5. The engine

### 5.1 The open menu

A frame has `key_menu`, which is `None` or an `Open`: the name of the open
menu, the names of the menus that led to it, and the keys typed so far of an
item with more than one key.

`Dispatcher._begin` gives a key to `KeyMenus.feed` before it looks in any
keymap, when all of these hold: the frame has an open menu, the key is not a
mouse key, no command is waiting for a key (`Ask.char`), and the focused
view is not a minibuffer, or is the one the menu was opened from
(`KeyMenus.takes_keys`). `Open.over` is that minibuffer. A command of the
menu runs as its own key would in that view. `feed` then does one of these
things.

| Key | What happens |
|---|---|
| `C-g`, `<escape>` | The menu closes. |
| The start of an item's keys | The key is kept, and the panel shows the keys typed so far. |
| An item with a menu | That menu opens, and the menu before is where `<backspace>` leads. |
| An item with a command | The menu closes unless it stays, and the command runs as if its own key had been pressed. |
| `q`, with no item on it | The menu closes. |
| `<backspace>`, with no item on it | The menu before opens again. |
| Any other key | A warning, or with `key_menu_foreign_keys = "run"` the menu closes and the key is looked up in the keymaps. |

Text that an input method committed (`input.text`) goes the same way. One
character is handled as that key. Longer text is no key of a menu, so it
gets the warning, or with `"run"` the menu closes and the text is inserted.

The command is started with `Dispatcher._launch`, like the command of any
key. It therefore has an undo step, is recorded in a macro, becomes what
`repeat` repeats, and takes the pending count.

`keymenu.main` and `keymenu.mode` are prefix commands (ENGINE 7.6), which is
how K11 and K12 are met: a prefix command keeps the pending count, is not
recorded, and does not become the last command. `keymenu.open` asks for a
name, so it is an ordinary command, and all three do nothing during a
replay.

### 5.2 Protocol (an addition; no version change)

| Direction | Message | Meaning |
|---|---|---|
| engine → frontend | `["keymenu", description]` or `["keymenu", null]` | The key menu to draw, or none. |

```json
{
  "name": "git",
  "title": "Git",
  "back": ["Main"],
  "pending": ["g"],
  "columns": [
    {"heading": "Stage", "items": [
      {"keys": ["s"], "label": "stage", "kind": "command", "stay": false, "enabled": true},
      {"keys": ["g", "o"], "label": "other", "kind": "menu", "stay": false, "enabled": true},
      {"keys": ["w"], "label": "wrap", "kind": "command", "stay": true, "enabled": true, "value": "on"}
    ]}
  ]
}
```

`back` holds the titles of the menus that led to this one, the first one
first. `enabled` is false for an item whose command or menu does not exist.
The event is sent when the description differs from the last one sent, so a
changed option value or a changed title reaches the frontend with the next
redraw.

A frontend sends nothing new. A click on an item sends the item's keys as
ordinary key input. When some keys of a longer item are already typed, the
click sends only the keys that are left, and a click on an item that the
typed keys do not lead to sends nothing.

### 5.3 Commands, keys and options

| Command | Key | Does |
|---|---|---|
| `keymenu.main` | `C-;`, `C-c <space>` | Opens the main menu. A terminal cannot send `C-;`. |
| `keymenu.mode` | `C-c <return>`, `m` in the main menu | Opens the menu of the buffer's mode (K13). |
| `keymenu.open` | `m` in the help menu | Asks for a menu by name and opens it. |
| `keymenu.close` | | Closes the open menu. |
| `option.toggle` | | Turns an on-or-off option the other way for everything. Asks for the option, or takes its name as an argument. |

`option.toggle` exists so that an item of a menu can switch any option that
is on or off. The toggle menu uses it for `wrap` and four others.

| Option | Default | Meaning |
|---|---|---|
| `key_menu_foreign_keys` | `"warn"` | What a key that the menu does not have does: `"warn"` or `"run"` (K6). |
| `key_menu_timeout` | `0` | Seconds without a key after which an open menu closes. 0 means never. The time does not run out while a prompt or a command that waits for one key has the keyboard: it starts again. |

Both are in the group "Keys" of the settings view.

The application menu has "Help / Key Menu".

## 6. The frontends

**The terminal frontend** draws the menu over the last rows of the main
area, across the whole width. `rig/frontends/keymenu.py` holds the layout as
a pure function, `rows(description, width, height)`. The first row has the
titles, joined by `›`, and the keys typed so far. The columns follow side by
side. Columns that do not fit the width start a new band below, and rows
that do not fit the height are cut with an ellipsis. The rows use the popup
faces, with the accent face for keys. The cursor is not shown while it is
under the menu.

**The Electron frontend** draws a panel that floats over the main area and
the windows, where the palette of a prompt such as `C-x C-f` is: in the
middle of the main area's width, and 12% of its height from its top. The
panel is not a region (`CLAUDE.md`), and the windows keep their size under
it. `frontend/src/renderer/keymenu.ts` holds the panel. The panel is as wide
as the palette, and wider when its columns need it, up to 86% of the main
area. The columns are laid out by CSS and wrap when the main area is narrow,
and the panel scrolls when it would be taller than 80% of the main area. An item that opens a menu has `›` after its label, and the key of an
item that stays open has a dotted line under it. An item is dimmed when it
cannot run, or when the keys typed so far no longer lead to it. A
click on an item sends its keys.

## 7. The standard menus

`rig/std/keymenus.py` holds them as data (`MENUS`), and `install` defines
them in an editor's registry when the editor is made.

| Menu | Holds |
|---|---|
| `main` | The other menus, `m` for the mode's menu, and a few commands: run a command, evaluate, shell command, terminal, find a file, switch buffer, symbols, themes, the size of the text. |
| `files` | Find, new, revert, save, rename, delete, copy the path, and the configuration files. |
| `buffers` | Switch, next and previous tab, messages, save, revert, kill, close tabs. |
| `windows` | Split, delete, other window, panels and sidebars. It stays open. |
| `projects` | Switch, next and previous, add, rename, remove, the file tree, search, build. |
| `search` | Search and replace in the buffer, search in the project, results, search everything. |
| `git` | Stage, commit, stash, status, diff, log, blame, branches, fetch, pull, push. |
| `agents` | The session that has waited longest, answering a request, the list of sessions, a new conversation, showing one, and the review of a turn. The keys are those of the prefix `C-c i`. |
| `code` | The language server's commands, comments, and starting the debugger. |
| `toggle` | Options and parts of the interface, each with its value where it has one. It stays open. |
| `help` | Describe a key, a command or an option; find commands and source; messages. |
| `python-mode` | Evaluate, debug, and go to a symbol or a definition. |

## 8. Stages

1. The engine: `rig/keymenu.py`, the dispatcher, the frame, the settings
   file, the commands, the standard menus, and the terminal frontend.
2. The Electron frontend: the panel, its styles, and clicks.
3. The smoke test, this document's "as built" section, and the manifest.

## 9. Verification

- Unit tests in `tests/test_keymenu.py` cover a menu's items, the `[menus]`
  table and what is skipped in it, the changes applied over code's menus, the
  standard menus naming commands that exist, and the terminal layout.
- Integration tests in the same file drive one engine with `HeadlessUI`.
  They cover opening, other menus and going back, closing, staying open, keys
  of more than one key, foreign keys under both settings, the count, a prompt
  opened from a menu that stays, option values, missing commands, the mode's
  menu, a macro, the timeout, a title that is a function, and the grid that
  the terminal frontend draws. One more engine checks a settings file and an
  `init.py` together, and the file being saved again.
- `frontend/test/keymenu.test.ts` covers the panel's pure parts.
- The smoke test opens the main menu in the real window, checks where the
  panel is and what it holds, opens another menu with a key, runs an item
  with a click, and closes the menu.

## 10. Risks

- A user can lose a key by adding an item with a longer sequence that starts
  with it (section 3). The panel shows what the menu holds, so the loss is
  visible at once.
- The standard menus name about 150 commands. A renamed command would leave
  an item that cannot run. The unit test of section 9 fails when that
  happens.
- A menu that stays open hides the last rows of the text in a terminal. `q`
  or `C-g` closes it.

## 11. As built

Everything in sections 3 to 7 was built. These things were left out.

- The settings view has no editor for menus. The two options are in it, and
  the menus themselves are edited in `settings.toml`. A table of items needs
  a control that the view does not have (SETTINGS section 3, "anything
  else").
- Icons in titles, which bitmacs has, were left out.
- A menu cannot yet be opened with the keys of a count inside it: digits and
  `C-u` are foreign keys while a menu is open. The count is typed before the
  menu is opened (K12).
- `keymenu.mode` run from the main menu closes the main menu first, so
  `<backspace>` in a mode's menu does not lead back to the main menu.
