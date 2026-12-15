# The settings editor

Status: built (ALG-9), both stages. Section 9 says what was built and what
was not.

The ticket: let the user browse, search and edit the application's
settings, in a view like VS Code's, with a control suited to each setting's
type, and set a value for everything or for one project.

## 1. What is there already

- A setting is an `Option` (ENGINE 6): a name, a type, a default, a line of
  documentation, and a check.
- Values come from, in the order they are looked in: the buffer, its
  project's `.rig/settings.toml`, its mode, the global value, the
  default. The global value comes from `~/.rig/settings.toml`
  (WORKSPACE 4.5) and from `init.py`, which has the last word.
- Both files are TOML with an `[options]` table. They are read when the
  editor starts and when they are saved from a buffer.

So there is nothing to store that is not stored already. The settings
editor is another way to write those two files.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| S1 | The settings editor writes the two `settings.toml` files and nothing else. There is no second store. | One place a value lives. What the editor shows and what a text editor shows are the same file. |
| S2 | Two scopes, as two tabs: **User** (`~/.rig/settings.toml`) and **Project** (`<root>/.rig/settings.toml` of the frame's project). The default project, whose directory is `~/.rig`, has no Project tab. | The ticket; and the precedence that is there already: a project's value comes first for its files. |
| S3 | The Project tab lists only settings a project may set (`project=True`). | A project's file is read without asking, from a directory that may have come from anywhere. It was never allowed to set the rest, and a tab that offered them would write lines that are skipped. |
| S4 | More settings are made ones a project may set: `wrap`, `line_numbers`, `auto_pair`, `auto_indent`, `show_matching_bracket`. | Each is how one buffer's text is shown or typed, as `tab_width` is. None reaches outside the buffer. Without them the Project tab would hold three settings. |
| S5 | A write changes one line of the file and keeps the rest: comments, order, other tables, the `[mode.NAME.options]` tables. | The file is the user's and is also edited by hand. |
| S6 | A file the writer cannot be sure of is not written: one that does not parse, or that gives `options` in a form other than an `[options]` table. The view says so and offers to open the file. | Guessing at a file's layout loses the user's text. |
| S7 | If the file is open in a buffer with unsaved changes, the write is refused. If it is open and unchanged, the buffer is edited and saved. | The buffer's text and the file must not come apart; the user's unsaved text is not saved for them. |
| S8 | An option says more about itself, optionally: `choices`, `minimum`, `maximum`, `group`. These also take part in its check. | A drop-down needs to know the choices, and a check written as a lambda cannot be asked. |
| S9 | The engine describes the settings and does the writing. The frontend draws the description and sends what was asked. | As everywhere else (WORKSPACE 2). A terminal frontend, with no view to draw, opens the file. |
| S10 | The view is in the main area, over the window tree, one to a frame. It is not a buffer and not a tab. | It is a form, not text. A tab is a buffer of the project (WORKSPACE 7). |
| S11 | A change is written as it is made: a box when it is ticked, a number or a text when the field is left or Enter is pressed. There is no Save. | As VS Code. |
| S12 | Settings for one mode (`[mode.NAME.options]`) are kept and not shown. | A third axis in the view; left for later. |
| S13 | An option may be `secret`, as `linear_api_key` is (WORKSPACE 5.8). Its field in the view is a field of a password, and the help of an option says only whether it is set. | ALG-222. A key that is shown in full can be read over the user's shoulder, or copied with the help's text. |

## 3. What an option says of itself

```python
Option(
    "line_numbers",
    str,
    "absolute",
    "Line numbers in the gutter.",
    choices=("off", "absolute", "relative"),
    group="Editor",
    project=True,
)
Option(
    "tab_width",
    int,
    8,
    "Width of a tab stop, in columns.",
    minimum=1,
    maximum=64,
    group="Editor",
    project=True,
)
```

- `choices`: the values it may have, or a function that returns them (the
  themes there are now). With `strict=False` another value is not refused:
  the choices are what is offered. `choice_info` gives each choice what it
  is called and a heading, and the drop-down then lists the choices under
  their headings (`choices_shown` in the description; `doc/THEMES.md` 7).
- `minimum`, `maximum`: for a number.
- `secret`: its value is a password or a key. The view hides it as it is
  typed (S13).
- `group`: the heading it is listed under. One an extension declares
  without a group is under "Extensions".

The control is chosen from the type and these:

| Option | Control |
|---|---|
| `bool` | A tick box, with the documentation beside it. |
| has `choices` | A drop-down. |
| `int`, `float` | A number field, with the limits. |
| `str` | A text field. |
| `list` of strings | A list: each item with a remove button, and a field to add one. |
| anything else (`dict`) | No control: "Edit in settings.toml". |

## 4. The engine

`rig/settings.py`.

- `describe(frame)`: the scopes there are (each with its file, and why it
  cannot be written if it cannot), and for every option its name, title,
  group, documentation, kind, default, limits, whether a project may set
  it, the value each file gives it, and the value code (`init.py`) gave it
  if that differs from the User file's.
- `set_value(frame, scope, name, value)` and `unset(frame, scope, name)`:
  check the value against the option, edit the file's text (S5 to S7),
  write it, and have it read again, which applies it.
- `edit(text, name, value)`: the text with one key of `[options]` set or
  removed. Pure, and where the care is: it walks the file a statement at a
  time, finds the extent of a value that runs over several lines by asking
  the TOML parser, and checks at the end that the new text parses and says
  what was meant.

A frame has `settings_open`. While it is, the description is sent to the
frame whenever it changes, as the regions and the project list are.

### Protocol (additions; no version change)

| Direction | Message | Meaning |
|---|---|---|
| engine → frontend | `["settings", description]` or `["settings", null]` | The settings view is open, with this in it; or it is closed. |
| | `description["find"]`: `[name, count]` | Present when the view was opened to show one setting (`doc/SEARCH.md`): the view searches for `name`, once for each new `count`. |
| frontend → engine | `settings.set(scope, name, value)` | Write a value. Answers when applied; an error says why not. |
| frontend → engine | `settings.unset(scope, name)` | Remove the value the scope's file gives. |

### Commands

| Command | Key | Does |
|---|---|---|
| `settings.open` | `s-,` | Show the settings view; in a frontend that draws none, visit the User file. With the name of a setting, show that setting, as the search of everything does (`doc/SEARCH.md` 7). |
| `settings.close` | | Hide it. |
| `settings.open_file` | | Visit the User file, or with the argument `project` the project's. |

## 5. The view

In the Electron frontend, `frontend/src/renderer/settings.ts`. Laid out as
VS Code's:

```
+--------------------------------------------------------------+
| [ Search settings                              ]  12 found   |
| User | Project (rig)                Open settings.toml    x  |
+--------------+-----------------------------------------------+
| Editor       |  Editor                                       |
| Appearance   |  | Tab Width                         (reset)  |
| Workbench    |  | Width of a tab stop, in columns.           |
| Files        |  | [ 8    ]                                   |
| ...          |                                               |
+--------------+-----------------------------------------------+
```

- **Search** narrows by name, title, group and documentation, every word
  having to be found. `@modified` shows only what the tab's file sets.
- **A setting the tab's file sets** has a bar at its left and a reset
  button, which removes the line. One the other file also sets says so.
  One `init.py` has overridden says so, since the file's value is then not
  the one in force.
- **A value the engine refuses** is said under its control, and the control
  goes back to what is in force.
- **Keys.** While the view is open the keyboard is its own: Tab moves
  between controls as in any form, and Escape closes it. A gear in the
  meta bar opens it.
- Colours are the theme's (FRONTEND 5.10), and every control is labelled.

## 6. Stages

1. The engine: what an option says of itself, the description, the writer,
   the protocol and the commands. Usable from a test and from `M-x`.
2. The view in the Electron frontend.

## 7. Verification

- The writer, on its own: setting, replacing and removing a key in files
  with comments, other tables, values over several lines, quoted keys, no
  `[options]` table, no final newline; every kind of value read back by the
  TOML parser; the forms it must refuse.
- The engine through `HeadlessUI`: the description; a value set for User
  takes effect and is in the file; one set for a project applies to that
  project's buffers only; a value the option refuses; a project asked to
  set what it may not; a file open and modified; the events a frame is sent.
- The view, in `npm run smoke`: opening by key, each kind of control
  changing the file, search, the two tabs, reset, a refused value, Escape.

## 8. Risks

- **Writing the user's file.** S5 to S7, and the check after every edit.
  The write is to a temporary file moved into place.
- **A project made able to set more (S4).** Each added setting was read for
  what it can reach.

## 9. As built

Both stages, as designed, with these differences and additions:

- **`settings.open` was there already**, visiting the User file. It now
  shows the view where a frontend draws one, and what it did is
  `settings.open_file`. The menu has both.
- **Enter in a number or text field writes it without leaving the field.**
  The page asks for that itself; a browser's own `change` comes only when
  the field is left.
- **Escape in the search field clears a search first**, and closes the view
  when there is none.
- **A chord is the engine's while the view has the keyboard** (`s-,`,
  `M-x`, `s-b`), but for the five every text field has (select all, copy,
  cut, paste, undo). While the engine is asking something, every key is
  the question's.
- **A setting with no control cannot be set through the protocol either**:
  `settings.set` refuses a kind the view would not offer.
- **The description is read from the files' own state**, cached by each
  file's time and size, so asking for it at every update costs two `stat`s.
- A gear at the right of the meta bar opens and closes the view.

Verified:

- `tests/test_settings.py` (29): the writer (S5, S6) on its own; what an
  option says of itself; and the engine through `HeadlessUI`.
- `frontend/test/settings.test.ts` (5): search, what a tab lists and
  shows, and what is said of a value set elsewhere.
- `npm run smoke`, eleven checks under `settings.`, with real keys and
  clicks: opening by key and by the gear, search, a number, a refused
  value, a tick box, a list, the project's tab and file, the file a click
  away, Escape, the themes, labels. Pictures were saved and looked at in
  the dark and the light theme.

Not done, and not verified:

- **Settings for one mode** (S12) are kept in the file and not shown.
- **A drop-down's own list** is the system's and was not clicked in the
  smoke test: its handler was run instead.
- **A comment at the end of a line that is replaced is lost**
  (`tab_width = 4  # mine` becomes `tab_width = 3`). Comments on lines of
  their own are kept.
- **An extension's options** appear under "Extensions" with whatever they
  declare; none was tried with the view.
- **By eye in a visible window**, by a person: not done here.
- The terminal frontend opens the file; it has no view.
