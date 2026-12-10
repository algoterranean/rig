# Terminals

Status: built (ALG-28), all three stages. Section 9 lists what was built,
what was verified and what was not done.

The ticket asks for a mode with full support for programs that draw the whole
screen, an item in the application menu that opens a terminal, a panel that
takes about the bottom quarter of the editing area, a way to show and hide
it, and a tab bar of terminals for each project.

## 1. What is there already

- `ed.spawn` runs a program on pipes and appends its output to a buffer
  (ENGINE 11). A program run that way has no terminal, so a shell prints no
  prompt and an editor such as `vim` refuses to start.
- A **panel** is a named container docked to a side of the frame, with a tab
  for each view in it (ENGINE 8.5). The Electron frontend draws a panel's tab
  strip, its close buttons and the edge that resizes it.
- A frame keeps one layout for each project, and the panels are part of that
  layout (WORKSPACE 4.1). A panel is therefore already specific to a project.
- A view is sent to a frontend as lines of text with faces, and the frontend
  scrolls it and draws its cursor (ENGINE 4.3).
- The engine has no dependencies, and the frontend has none at run time.

## 2. Decisions

| # | Decision | Reason |
|---|---|---|
| T1 | The terminal emulator is in the engine, written in Python: `rig/terminal/`. The frontend draws a terminal as it draws any view. | The engine owns what is shown (FRONTEND 2). The text of a terminal is then real text in a real buffer, which can be selected, searched and copied. No dependency is added. Every frontend gets terminals. |
| T2 | A terminal is a buffer in the major mode `terminal`. The text of the buffer is the lines that scrolled off the top of the screen, followed by one line for each row of the screen. | Scrolling back is ordinary scrolling of a view. A selection made with the mouse is an ordinary selection. |
| T3 | Only the terminal writes to its buffer. The buffer is read-only, has no undo history and is never marked as modified. | The text is the program's output. Typing goes to the program and not into the text. |
| T4 | Every key goes to the program, except a key held with Super and the few keys that the mode binds. `C-x`, `M-x` and `C-g` go to the program too. | A program such as `emacs -nw`, `vim` or a shell needs these keys. On macOS the editor's own commands are on Cmd, which no terminal program can receive. |
| T5 | Terminals are tabs of a panel named `terminal`, which is docked at the bottom and takes a quarter of the frame when it is first made. The role `terminal` in the `placement` option says so. | The ticket asks for the bottom quarter. A panel can already be resized, moved, hidden and shown again. |
| T6 | The panel belongs to the layout of a project, so each project has its own terminals. A new terminal starts in the directory of the project. A project that is removed takes its terminals with it. | The ticket asks for a tab bar for each project. Nothing new is needed for it (section 1). |
| T7 | Closing the tab of a terminal stops its program and kills its buffer. Hiding the panel stops nothing. | A terminal without a tab could not be reached again. |
| T8 | When the program exits without an error, its tab is closed (the option `terminal_close_on_exit`). When it exits with an error, or could not be started, the tab stays and says why, and the next key closes it. | Typing `exit` closes a terminal everywhere else. An error message that disappears at once cannot be read. |
| T9 | The frontend reports how many columns and rows a terminal's view has room for (`view.grid`), and the screen and the program are given that size. | Only the frontend can measure characters. |
| T10 | The frontend keeps the last row of a terminal in view while output arrives, unless the user has scrolled back. Typing brings the view back to the screen. | The engine's knowledge of the viewport is a moment out of date (ENGINE 8.2), so the decision cannot be made there without the view jumping. |
| T11 | The colours of the cells are faces whose attributes are computed from their names, such as `term:1::0`. The first sixteen colours come from the theme. | A program may use any of sixteen million colours, which cannot all be named in a theme. Changing the theme changes the colours of a terminal without sending its text again. |
| T12 | The program is started by a small Python helper that makes the pseudo-terminal the controlling terminal and then replaces itself with the program. | The alternative is a function that runs between `fork` and `exec`, which is unsafe in a process that has threads, and the engine has threads. |
| T13 | Windows is not supported. The commands report that the system has no pseudo-terminal. | Windows needs a different interface (ConPTY). DISTRIBUTION 5 already lists pseudo-terminals as a difference between systems. |

## 3. Words

- A **terminal** is one program, its pseudo-terminal, its screen and the
  buffer that shows it: a `rig.terminal.term.Terminal`.
- The **screen** is the grid of cells that the program draws on: a
  `rig.terminal.screen.Screen`.
- The **terminal panel** is the panel named `terminal`.
- The reference frontend that runs in a terminal (`rig --tui`) is called the
  *terminal frontend* in the other documents. It is a different thing.

## 4. The engine

### 4.1 The screen (`rig/terminal/screen.py`)

`Screen(cols, rows)` is the emulator and nothing else. It has no buffer, no
process and no frontend. `feed(text)` takes what the program wrote, and the
result is read from its attributes.

- A row is a list of characters and a list of attributes of the same length.
  A wide character has its own cell and an empty cell after it. A character
  that joins the one before it, such as an accent, is added to that cell.
- An attribute is `(foreground, background, flags)`. A colour is `None` for
  the default, a number from 0 to 255, or `"#rrggbb"`. The flags are bold,
  dim, italic, underline, reverse, strike and conceal.
- `Row.render()` gives the text of a row and the parts of it that are not in
  the default colours. Blank cells at the end of a row are left out unless
  they have a background. The result is kept until the row changes.
- There are two grids, the main one and the alternate one, each with a saved
  cursor. Rows that scroll off the top of the main grid are collected in
  `scrolled` until `take_scrolled()` is called. Rows of the alternate grid,
  and rows that a program deletes, are not history.
- What a program asks is answered through `reply`: the position of the
  cursor, the kind of terminal, the size, the default colours, and whether a
  mode is set.

The sequences that are acted on are those that `xterm-256color` promises:

| Kind | What is handled |
|---|---|
| Controls | BEL, BS, HT, LF, VT, FF, CR, SO, SI |
| Cursor | CUU, CUD, CUF, CUB, CNL, CPL, CHA, HPA, VPA, CUP, HVP, save and restore (`ESC 7`, `ESC 8`, `CSI s`, `CSI u`), IND, NEL, RI, tabs (HTS, TBC, CHT, CBT) |
| Erasing and editing | ED (0 to 3), EL, ECH, ICH, DCH, IL, DL, SU, SD, REP, insert mode, DECALN |
| Scrolling region | DECSTBM, origin mode |
| Colours | SGR: the flags, the 8 and 16 colours, 256 colours and 24-bit colours, in the form with semicolons and the form with colons |
| Modes | Application cursor keys and keypad, wrapping, cursor shown and its shape (DECSCUSR), the alternate screen (47, 1047, 1049), bracketed paste (2004), the mouse (9, 1000, 1002, 1003, 1006), focus events (1004), synchronized output (2026), newline mode |
| Character sets | The DEC line-drawing set in G0 and G1 |
| Strings | OSC 0 and 2 (title), OSC 7 (directory), OSC 10 and 11 (colour queries). Every other OSC, DCS, APC, PM and SOS string is read to its end and ignored. |
| Reports | DSR 5 and 6, DA, secondary DA, DECRQM, the size (`CSI 18 t`) |
| Resets | RIS, DECSTR |

`resize(cols, rows)` keeps the cursor on the screen. When the screen gets
shorter, the rows below the cursor are removed first. The rows that still do
not fit are taken from the top, and on the main grid they become history.
Lines are not wrapped again to the new width.

### 4.2 The terminal (`rig/terminal/term.py`)

`Terminal(editor, buffer, argv, cwd=..., env=..., cols=..., rows=...)` joins
a screen to a buffer and to a program.

- **Starting.** `start()` opens a pseudo-terminal, sets its size and runs
  the helper of T12 with the pseudo-terminal as its input and output, in a
  session of its own. The work is a task in `ed.tasks`. If the engine stops,
  the task is cancelled and the program is sent SIGHUP and then SIGKILL.
- **Reading.** The loop is told when the pseudo-terminal can be read. Each
  chunk is decoded as UTF-8 and given to the screen at once. The buffer is
  brought up to date at most once every 4 ms, so a program that writes fast
  does not cause an update for each chunk. While a program has synchronized
  output on, the update waits for the program, for 150 ms at most.
- **Writing.** `write(text)` sends text to the program. If the program is
  not reading, the rest is kept and sent when there is room.
- **Flushing.** `flush()` renders the rows that scrolled off and the rows of
  the screen, compares them with what the buffer has, and replaces only the
  lines in the middle that differ. A line that scrolls off the top therefore
  costs one line added at the end. Lines whose colours changed and whose
  text did not are redisplayed without an edit.
- **The cursor.** After a flush, the cursor of every view of the buffer is
  put where the program has its cursor, and the view's cursor shape follows
  the program's (block, bar or hidden). A view in which text is selected,
  or in which the mouse is held down, is left alone, so that a selection can
  be made and copied while output arrives.
- **History.** The option `terminal_scrollback` (10,000 lines) limits the
  lines kept above the screen. `ED 3` and the command `terminal.clear`
  remove them.
- **Colours.** The decoration provider of the buffer gives each coloured
  part a face named `term:<fg>:<bg>:<flags>`. `rig.display.faces.computed`
  maps the prefix `term` to a function that gives the attributes of such a
  name under the current theme. Colours 1 to 6 are the theme's `hue-` faces,
  black and white are mixtures of the theme's text colour and background,
  and each bright colour is a step towards the text colour. Colours 16 to
  255 are the fixed xterm cube and greys.

### 4.3 The mode and the commands (`rig/std/terminal.py`)

| Command | Key | What it does |
|---|---|---|
| `terminal.toggle` | ``C-` `` | Shows the terminal panel and moves into it, opening a terminal if the project has none. From inside the panel, hides it. |
| `terminal.new` | `C-~`; in a terminal also `s-t` | Opens another terminal in a new tab. |
| `terminal.close` | `s-w` in a terminal | Closes this terminal and stops its program. |
| `terminal.next`, `terminal.previous` | `s-}`, `s-{` in a terminal | Goes to the project's next or previous terminal. |
| `terminal.paste` | `s-v`, `C-V`, `S-<insert>` in a terminal | Pastes the newest of the kill ring and the clipboard. |
| `terminal.clear` | `s-k` in a terminal | Removes the lines above the screen. |
| `terminal.send_key` | every other key | Sends the key to the program. |

- The tab of an agent's terminal session is the one terminal in which
  `C-c` is not sent at once: it begins a key of Rig's there, and `C-c C-c`
  sends the program its `C-c` (`doc/ACP.md`, section 15).
- In a terminal, `C-C` (Control, Shift and C) copies the selection, and
  `C-<tab>` and `<f6>` move to the next window or panel, as elsewhere.
- The application menu has **View/Terminal** (`terminal.toggle`) and
  **Tools/New Terminal** (`terminal.new`).
- The options are `terminal_shell` (empty for the shell that `SHELL` names),
  `terminal_shell_arguments` (`-l` on macOS, where a terminal runs a login
  shell), `terminal_scrollback` and `terminal_close_on_exit`.
- The program's environment has `TERM=xterm-256color`,
  `COLORTERM=truecolor` and `TERM_PROGRAM=rig`.
- The tab of a terminal shows the title that the program set, or else the
  name of the program, with a number when the project has several.

### 4.4 Keys, pastes and the mouse (`rig/terminal/keys.py`)

- `encode_key` turns a key in the engine's notation into what xterm sends:
  control characters, ESC before a key held with Meta, and the sequences for
  the arrow keys, the editing keys and the function keys, with their
  modifiers. The arrow keys follow the application cursor mode.
- A paste is wrapped in the bracketed-paste markers when the program asked
  for them. Otherwise its line breaks are sent as Return.
- Text from an input method, a paste that the frontend starts and files
  dropped on the view all go to the program. A dropped file is typed as its
  quoted path.
- When the program has asked for the mouse, presses, releases and drags are
  reported to it, in the SGR form if it asked for that. With Shift held, and
  when the program has not asked, the mouse selects text as in any view.
- When the program has asked for the mouse, turns of the wheel are reported
  to it. In the alternate screen without the mouse, a turn sends three arrow
  keys, which is what a pager needs. In both cases the wheel does not scroll
  the view. Otherwise the wheel scrolls back through the history.

## 5. Changes to the rest of the engine

Each of these is general, and the terminal is its first user.

- `Keymap.catch_all` names a command for every key that the keymap does not
  bind, except mouse keys and keys held with Super. The keymaps after it are
  not consulted.
- `Mode.input_commands` names the commands that a mode runs for text from an
  input method, a paste and a drop, in place of the usual ones. Text and a
  paste belong to the view that has the keyboard. A drop belongs to the view
  that the files were dropped on.
- A mouse key is looked up in the keymaps of the view that the mouse is
  over, and no longer in those of the view that has the keyboard. The wheel
  over a terminal therefore reaches its program while a window has the
  keyboard, and a click in a window is that window's while a terminal has it.
- `rig.display.faces.computed` holds functions that compute the attributes
  of a face from its name (T11).
- A buffer may set these in its `locals`: `grid` (what `win_info` says of a
  view that is a grid, section 6), `reveal_anchor` (where a view is put
  after a command, in place of the cursor), `tab_title` (what the tab of a
  panel says) and `tab_closed` (called when a tab of the buffer is closed).
- `Panel.new_tab` names the command that makes another tab of a panel. The
  `layout` event then says `new_tab: true`, and a frontend draws a button.
- `View.grid` is the size that a frontend last reported, and the hook
  `view_grid_changed` runs when it changes.

## 6. Protocol (additions; no version change)

- `win_info` may have `grid: {rows, wheel}`. The last `rows` lines of the
  view are a grid of cells. The frontend does not wrap them, keeps the last
  row in view (T10), and reports the size. With `wheel` true, the wheel is
  sent to the engine and does not scroll.
- `view.grid(view, cols, rows)` is a notification from the frontend: the
  columns and rows of the default face that the view has room for. It is
  sent when a grid is first drawn and when its size changes.
- A turn of the wheel over a view with `wheel` is sent as `input.mouse` with
  button 4 (up) or 5 (down) and the action `press`.
- A panel in `layout` may have `new_tab: true`, and `ui.panel` takes the
  action `new_tab`.
- The cursor shape in `selections` may be `hidden`.
- `reveal` may have the alignment `end`: the end of the text is brought into
  view, whatever line that is when the frontend acts on it. The line that
  the event carries is where the end was when the engine sent it, and a
  program may have written more since. The engine sends it when something
  is typed in a terminal.

A frontend that ignores all of this still shows a terminal, as text, with a
screen of 80 columns and 24 rows.

## 7. The Electron frontend

- `grid.ts` holds what can be computed without a page: the columns and rows
  that fit, the space left below the whole rows, the line at which the grid
  starts, and the turns of a wheel that small movements add up to.
- A view with `grid` reports its size after it is drawn. The space that is
  left below the whole rows is added below the last line, so that the first
  row of the screen is exactly at the top of the view when the last row is
  in view.
- While the last row is in view it stays in view when lines are added. If
  the user scrolls back, the view stays where the user put it until the
  engine reveals the screen again, which it does when something is typed.
- A hidden cursor is hidden whether or not the view has the keyboard.
- The tab strip of a panel with `new_tab` has a **+** button.

## 8. Stages

1. The emulator and the key encoding, with unit tests and no engine.
2. The terminal, the mode, the commands, the panel and the menu, with tests
   that run a real shell under `HeadlessUI`.
3. The Electron frontend: the grid, following the output, the wheel, the
   button, and checks in the smoke test.

## 9. As built

All three stages were built as designed.

Verified:

- `tests/test_terminal_screen.py` (26 tests) covers the emulator and the key
  encoding without an engine: text, wrapping, wide and joining characters,
  the line-drawing set, colours in every form, rendering of rows, erasing
  with a background, cursor movement, history, scrolling regions, inserting
  and deleting, the alternate screen, the saved cursor, the modes, the
  answers to queries, strings that are ignored, resets, both directions of
  resizing, resizing while the alternate screen is on show, keys, pastes
  and the mouse.
- `tests/test_terminal.py` (13 tests) runs `/bin/sh` on a pseudo-terminal in
  a running engine: the panel and its place; typing and output; the
  controlling terminal and its size; `C-x`, `M-x` and the arrow keys
  reaching the program while a key with Super stays the editor's; a program
  that uses the alternate screen, colours and a hidden cursor; history and
  its limit; the size reported by a frontend; tabs, the button and the close
  button; a program that fails; hiding and showing; terminals for each
  project and their removal with it; pastes, the mouse and selections;
  the request for the end of the text after a key; a terminal that is
  closed before its program has started; the wheel, a press and a drop over
  a view that does not have the keyboard.
- `frontend/test/grid.test.ts` (6 tests) covers the sizes and the wheel.
- `npm run smoke` has nine checks under `terminal.` in the real
  application: the panel at the bottom with about a quarter of the height;
  the screen having the size of its view, as `stty size` prints it; the
  first row of the screen at the top of the view after 300 lines of output;
  keys reaching the program; the **+** button; the close button; the wheel
  reaching a program that has the whole screen while a window has the
  keyboard; hiding and showing; the panel going when its terminals are
  closed.

Not done, and not verified:

- **Windows** has no terminals (T13).
- **Lines are not wrapped again** when the width changes, and a long line
  that the terminal wrapped is copied as several lines.
- **Terminals are not restored** by a session. The place and the size of the
  panel are.
- **The terminal frontend** (`rig --tui`) shows a terminal at 80 columns and
  24 rows, because it does not report a size. It was not tried.
- **Two frames that show one terminal** give it the size that was reported
  last.
- **Not handled by the emulator:** double-width and double-height lines,
  the 132-column mode, blinking, coloured and curly underlines, hyperlinks
  (OSC 8, whose text is shown), writing to the clipboard (OSC 52, left out
  on purpose), images (Sixel, Kitty), the Kitty keyboard protocol and
  `modifyOtherKeys`, and the legacy UTF-8 and urxvt mouse forms.
- **A theme cannot yet give the sixteen colours** separately from its hues.
- **Programs that draw the whole screen** were run once through a headless
  engine on macOS, and the rows of the screen were read: `vim` (open a file,
  go to its end, insert a line, quit), `less` (page forward, quit), `top`,
  `htop` (which asks for the mouse) and `emacs -nw` (`M->`, typing,
  `C-x C-c`). Each drew what it should, took the keys and closed its tab on
  exit. This is not an automated test, because the programs are not on every
  machine. None was looked at in a visible window, and `tmux` was not run.
- **Speed** was not measured. A program that writes megabytes is parsed in
  Python on the engine's main loop, one chunk of 64 KB at a time.
- Linux was not tried by hand. CI runs the smoke test there.
