# Engine core design

Status: draft 26, 2026-11-27. Stages 0 to 6 are implemented; see
IMPLEMENTATION.md for what exists. The decisions in
section 2 are confirmed; section 16 lists what was deferred.

This describes the backend ("engine") of Rig, a new, Python-native
editor. It is not a modification of Emacs and shares no
code with it. Emacs is a source of ideas and reference material only.
The project and its Python package are named `rig`. Companion documents:
FRONTEND.md, EXTENSIONS.md, DISTRIBUTION.md and STABILITY.md. It is MIT licensed, so
no code or documentation text may be copied from Emacs, which is GPL; Emacs
is a source of ideas only.

## 1. Goals and non-goals

Goals:

- The editor is a live Python image. Any definition (command, mode, key
  binding, core function) can be re-evaluated from a buffer and takes effect
  immediately, without restart, including for code Emacs-style "held" by
  keymaps, hooks and timers.
- No private core. The engine is written in the same Python, against the same
  API, that users extend. Every command is inspectable and its source is one
  jump away.
- The engine owns all editor state. The UI is a separate process that lays
  out and draws the content it is given, forwards input, and answers
  questions about geometry, over a Neovim-style RPC protocol.
- Rich display: proportional fonts, mixed font sizes, inline images.
- A slow command never freezes the editor.
- The Emacs data model is kept where it is proven: buffers, markers, layered
  keymaps with prefix keys, major and minor modes, buffer-local options,
  hooks, a minibuffer with pluggable completion, text annotations.

Non-goals (for this document):

- Running Elisp, or API compatibility with Emacs. ELISP.md is a report on
  what an Elisp interpreter would cost, and it recommends against one.
- Macros or any change to Python syntax.
- Sandboxing extensions. Extension code is fully trusted, as in Emacs.
- Collaborative editing, remote/multi-user operation.
- The Electron frontend's internals. Only the protocol it must speak is
  specified here (section 4); the frontend gets its own document.

## 2. Decisions taken

| # | Decision | Reason |
|---|---|---|
| D1 | One engine process. All editor state is read and written by one *owner* thread at a time. Normally that is the main thread, running an asyncio loop; the only hand-over is to the debug loop while the main thread is paused at a breakpoint (section 10). | Same model as Emacs: no locking, and evaluated code sees a consistent world. |
| D2 | Commands are coroutines (`async def`) by default and run as asyncio tasks. Foreground commands run one at a time, in input order; a command waiting for user input gives up its turn; a command may be declared background. Text mutation is synchronous and never awaits. | A slow command must not freeze the editor, but keys typed ahead must still apply in order to a consistent state. |
| D3 | No nested event loop. A prompt is an `await`. | Follows from D2; replaces Emacs's recursive edit. |
| D4 | Transport is JSON-RPC 2.0, one message per line, over stdio or a Unix socket. | Readable on the wire while the protocol is still changing, and the same machinery serves the LSP client. The codec sits behind the transport and can be replaced. |
| D5 | The frontend owns layout and measurement: fonts, wrapping, line heights, images, scrolling. The engine sends logical lines of styled runs and inline objects, never sees pixels, and asks the frontend when a command needs geometry. | Required for proportional fonts, mixed sizes and inline images. Only the frontend has a text shaping and rendering stack. |
| D6 | Buffer positions are 0-based code point offsets; ranges are half-open, like Python slices. | Python convention. Avoids a permanent off-by-one against `str`. |
| D7 | No implicit "current buffer and point" in the text API. Edits take explicit positions, or go through a `Cursor` object. The selected window, its buffer and its selections are available as context for commands. | Explicit is the Python norm, and removes the need for `save-excursion`. |
| D8 | Keymaps, hooks and timers refer to commands by name where possible, and re-evaluation patches function and class objects in place. | Two independent mechanisms, so stale references are rare (section 9). |
| D9 | A reference terminal frontend, written in Python, is built before the Electron one. It does its own monospace layout and degrades rich content. | Every stage is runnable early, and the protocol is exercised by two clients. |
| D10 | Text storage sits behind a small interface; the first implementation is pure Python. | Lets it be replaced by a native rope if profiling requires. |
| D11 | Several frontends may be attached to one engine at once. Each is a *frame* with its own window tree, minibuffers, focused view and selections; buffers and everything else are shared. | Same model as Emacs frames. Needed anyway for the terminal and Electron frontends to coexist. |
| D12 | Line numbers are 1-based everywhere: the Python API, the protocol and the display. Offsets within a line, like buffer positions, are 0-based. | Matches what the user sees, tracebacks and `ast`. One convention on both sides of the protocol. |
| D13 | Runs on the most recent stable CPython, free-threaded build, as of the start of stage 0, and no older than 3.15. | Worker threads run Python in parallel. Does not change D1: editor state still belongs to one owner thread. 3.15 is the floor because it provides grapheme segmentation (D20). |
| D14 | Command names are flat, with a dotted prefix by convention. Undo is linear with a redo stack. State that survives re-evaluation is declared with an explicit `keep(...)`. | Simplest option in each case; none blocks a later change. |
| D15 | MIT licence. | |
| D16 | A window holds a list of selections, each an anchor and a head; the head is the cursor. Multiple cursors are part of the model from the start. There is no Emacs-style mark: the selection and the jump list are separate things, and there is no inactive region. | Retrofitting multiple cursors means revisiting every command. Splitting the mark's two jobs removes its confusing inactive state. |
| D17 | The system clipboard belongs to the frontend and the kill ring to the engine; the protocol carries clipboard text both ways. | Only the frontend can reach the OS clipboard, and with several frontends each has its own. |
| D18 | The debugger pauses the main thread inside the paused frame and services the editor from a second event loop on another thread. | The paused code's stack lives on the main thread, and asyncio cannot run a nested loop there. Uses only public APIs. |
| D19 | A frame survives its connection. A frontend can resynchronise on a live connection or reattach to its frame on a new one, and receives the full state. | An Electron reload or a dropped socket must not lose window layout, cursors or a pending prompt. |
| D20 | Positions stay in code points, but everything the user perceives as a character is a grapheme cluster: character motion, deletion, selection ends, displayed columns. Segmentation is `unicodedata.iter_graphemes` from the standard library. | An emoji, a flag or an accented letter can be several code points. The standard library does the segmentation, so there is no dependency. |
| D21 | Syntax information has two layers behind one interface, `buf.syntax`: a small declarative table that every mode has, and tree-sitter where a grammar loads. Tree-sitter is optional; every command works without it. | The table covers what a parse tree cannot (words, what to insert, buffers with no grammar) and what it gets wrong (the line being typed). Tree-sitter does not currently load cleanly on the free-threaded build. |
| D22 | The gutter is a list of columns per window. Marks in it travel with each line; line numbers are drawn by the frontend. Margins and widths are given in ems of the default face. Tabs are sent as tab characters, and tab stops are multiples of the default face's space width. | The engine has no pixels (D5), so everything it specifies about horizontal space must be in font-relative units the frontend can resolve. |
| D23 | Display updates are paced per frame: at most one unacknowledged `redraw` batch is in flight, and while one is outstanding the engine only marks things dirty. Intermediate states are never generated. Input is never dropped. | A slow frontend must make the display skip ahead, not fall behind. Skipping generation is safe where discarding messages is not, because `lines` events are splices. |
| D24 | A minibuffer is any text input that is not a document buffer. It behaves exactly as a buffer does (editing commands, selections, keymaps, modes, undo) and differs only in where it is shown: a frame's prompt area, inline within a buffer, or another part of the UI. It may be single-line or multi-line. Windows and minibuffers are both *views*. | One editing model everywhere text is typed. A prompt, a search field and a commit message box are the same thing in different places. |
| D25 | Prefix arguments are supported: a numeric or universal argument typed before a command, delivered through the command's declared parameters. | An Emacs feature worth keeping; cheap once commands declare their parameters. |
| D26 | Where a buffer appears is decided by role. A command says what kind of thing it is showing; a table maps roles to places. Places are the main window tree and *panels*: containers that are docked or floating and hold several views as tabs. | Replaces Emacs's display rules. Each case has a default, no command hardcodes a location, and a user changes placement in one table. |
| D27 | Code always has a frame if any is attached. A command's view, window and buffer are pinned when it starts; everywhere else they are looked up from the frame at the moment of use. | Timers, tasks and callbacks outlive the window they started in. A pinned window can go stale; a frame rarely does. |
| D28 | The application menu is defined in the engine and sent to the frontend. | Extensions add items through the same registry as everything else, and labels show the keys actually bound. |
| D29 | One engine per app instance, started by and exiting with it. | See DISTRIBUTION.md P8. Settles who starts the engine; what happens to unsaved buffers on exit is still deferred. |
| D30 | Every registration records the module that made it. | Needed to disable, reload and upgrade extensions in a running editor (EXTENSIONS.md X5). |
| D31 | Options have a project layer between buffer-local and mode default, filled from a project's `.rig/settings.toml`. Only options declared with `project=True` can be set there. | Per-project formatting settings without running project code (EXTENSIONS.md X13). |

## 3. Process model

```
 Electron (or TUI)                         Engine (python -m rig)
┌──────────────────┐    JSON-RPC     ┌───────────────────────────────────┐
│ lay out and draw │◄── redraw ──────│ reader thread ─► input queue      │
│ translate keys   │─── input ──────►│                    │              │
│ own scrolling    │─── interrupt ──►│ main thread: asyncio loop         │
│ answer geometry  │◄── layout.* ───►│   dispatcher ─► command tasks     │
└──────────────────┘                 │   view updates, timers, processes │
                                     └───────────────────────────────────┘
```

- **Main thread.** Runs the asyncio loop. Command tasks, timers, subprocess
  callbacks and RPC handlers all run here and can interleave only at an
  `await`.
- **Reader thread.** Reads and decodes frames from the transport and posts
  them to the loop with `call_soon_threadsafe`. It exists so that an
  interrupt can be seen while the main thread is computing.
- **Worker threads.** `await ed.in_thread(fn, *args)` runs CPU-heavy work in a
  pool. Worker code must not touch editor state; in debug builds every buffer
  mutator asserts it is on the owner thread (D1).

**Cancelling (the `C-g` path).** The UI sends `C-g` as a normal key and, in
addition, an out-of-band `input.interrupt` notification. There are two
levels:

1. The reader thread posts a cancel request to the loop. If a foreground
   command is running, its task is cancelled, which raises `CancelledError`
   at the `await` it is suspended on; queued input is discarded and "Quit" is
   reported. If no foreground command is running, the request is dropped and
   the `C-g` key is dispatched normally to `keyboard_quit`.
2. If the loop has not picked up the request within 200 ms, a command is
   computing without awaiting. The reader thread then calls
   `_thread.interrupt_main()`. That runs the engine's SIGINT handler on the
   main thread, and the handler decides: if the code running at that instant
   is the foreground command, it raises `CancelledError` there, which the
   command runner treats as a cancel; otherwise it does nothing. Deciding on
   the main thread, at the moment of delivery, means an interrupt can never
   land in the event loop's own code. A real Ctrl-C, with no interrupt
   pending, stops the engine.

Input typed ahead of a cancel is discarded: every queued event carries the
number of cancels so far, and one from before the latest cancel is dropped
when its turn comes. A `C-g` key arriving within 0.3 s of a cancel belongs
to it and is dropped too.

`C-g` does not cancel background tasks; they are listed and cancelled
individually (section 7.1).

**Error isolation.** Every command, hook function, timer callback and RPC
handler is called through one wrapper that catches `Exception`, logs the
traceback to the `*messages*` buffer and shows a one-line summary as a message
(7.5). Nothing a user evaluates may take the engine down.

## 4. RPC protocol

### 4.1 Framing and transport

JSON-RPC 2.0, three message shapes:

```
request       {"jsonrpc": "2.0", "id": 7, "method": "engine.eval", "params": ["1 + 1"]}
response      {"jsonrpc": "2.0", "id": 7, "result": "2"}
              {"jsonrpc": "2.0", "id": 7, "error": {"code": -32000, "message": "...", "data": {...}}}
notification  {"jsonrpc": "2.0", "method": "input.key", "params": ["C-x"]}
```

Framing is newline-delimited: each message is one line of UTF-8 JSON with no
raw newline inside it, terminated by `\n`. Parameters are positional arrays.
Either side may send requests (section 4.4), so each side numbers its own
ids. An error's `data` carries the Python exception type and traceback.

Integers on the wire stay below 2^53 so that a JavaScript frontend reads
them exactly; buffer positions and ticks are far inside that range.

Transports: stdio (the frontend spawns `python -m rig --stdio`), or a Unix
socket created with mode 0600 (`python -m rig --listen PATH`), which lets a
frontend, a test client or a script attach to a running engine. A connection
on the socket must present the engine's token before anything else, as "The
socket's token" below describes. There is no TCP listener, because the
protocol can evaluate arbitrary code.

When it starts with `--listen` the engine prints one line,
`RIG-LISTENING <path> <token>`, on standard output once the socket is ready.
A parent process waits for that line before connecting, and takes the token
from it: the token is the text after the last space of the line. With
`--exit-with-parent` the engine exits when the process that started it goes
away.

Setting `RIG_RPC_LOG=path` copies every message, with a direction and a
timestamp, to a file for debugging. The line that presents the token is read
before the connection has a dispatcher, so that file never holds it.

#### The socket's token

The file mode 0600 keeps other users out and does nothing more. Every
program that runs as the same user can open the socket: a build, a debuggee,
a language server, a program in the terminal panel, an agent (`doc/ACP.md`).
The path is not a secret, because it is made from a process number. A
program that connected could evaluate any code in the engine. The engine
therefore asks every connection on the socket for a token. This is the
*socket token*. It is not the reattach token of 4.6, which belongs to one
frame and guards nothing.

**The handshake.** These rules were decided for ALG-54.

- The engine makes the token with `secrets.token_urlsafe(32)` each time it
  starts to listen. The token is held in memory, as `ed.listen_token`, and it
  is gone when the engine stops.
- The first line of a connection is `RIG-TOKEN <token>`, ended by a newline,
  before any JSON-RPC message. A field of the first request was the other
  choice. A first line was chosen because a connection that has not presented
  the token then has no dispatcher, so no code that handles requests is given
  a byte from it.
- The engine sends nothing in answer to a right token. A client may send its
  first request directly after the line, without waiting.
- The engine refuses a connection whose first line is anything else, whose
  token is wrong, whose first line is longer than 256 bytes, or that has not
  sent a whole line within 5 seconds. It sends one line, a JSON-RPC error
  with a null `id` and the code -32004, and closes the connection. No request
  from that connection is handled and nothing is evaluated.
- The comparison is `hmac.compare_digest`. The engine tells the user of each
  refusal in a message that gives the reason. The message holds no part of
  the token and no part of what the connection sent.
- Each connection is checked on a thread of its own, so a connection that
  sends nothing does not keep others waiting. At most 32 connections are
  checked at one time. A connection that comes while 32 are waiting is
  refused at once, so that connections which send nothing cannot use up the
  engine's threads or stop it from accepting.
- A connection that is still being checked when the engine stops listening
  is closed, and is not served even if its token then proves right.
- The stdio transport has no token. Its two pipes belong to the one process
  that started the engine.

**How a client gets the token.** No client finds the token for itself: it is
given the token by the engine that it started, or by the person.

| Client | Where its token comes from |
|---|---|
| The frontend that started the engine: Electron's main process, or `rig --tui` | The `RIG-LISTENING` line. The engine's standard output is a pipe that only its parent reads. Electron's main process keeps the token and does not give it to a renderer. |
| `rig --tui --attach PATH` | The variable `RIG_TOKEN` in its own environment. Without the variable it asks for the token on the terminal, and does not show what is typed. |
| A script of the user's | The person gives it the token in the same two ways. `rig.testing.Client(path, token=...)` presents it. |
| A test | `running_engine` reads the line and yields the path with the token on it, as `path.token`. `Client` and `HeadlessUI` take it from there. |

The command `engine.show_token` shows the socket's path and the token in the
echo area of the frame that it is run in. It does not put them in
`*messages*`. Someone who can run a command in a frontend is already past
the token, so the command gives away nothing to them.

**Where the token never is.** These rules keep the token from the programs
that the engine starts.

- The token is never in an argument list, where `ps` shows it. No flag of
  `rig` takes a token.
- The token is never in the environment of a program that the engine
  starts: a terminal, a build, a language server, a debug adapter, a kernel,
  an agent. The engine does not put it in its own environment. It also
  removes `RIG_TOKEN` from its environment when it starts, so that the token
  of another engine, which a person exported in a shell, is not passed on.
- The engine writes the token to no file. An engine that is started by hand
  prints the line with the token like any other, because an engine whose
  token nobody holds cannot be used, and a flag for printing it would be
  given every time. The engine refuses to start when its standard output is
  an ordinary file, because the line would put the token in that file.

**What the token does not protect against.** The token turns "connect to a
file at a known path" into "obtain a secret that no file holds and that no
program which the engine starts is given". It is not a sandbox, and these
ways around it remain.

- A program of the same user that can read the memory of the engine or of
  the frontend can take the token. A debugger that attaches to either
  process is such a program.
- A client that was given the token in `RIG_TOKEN` holds it in its
  environment for as long as it runs. Other programs of the same user can
  read that environment, with `ps -E` on macOS and from
  `/proc/PID/environ` on Linux. Typing the token at the question of
  `rig --tui --attach` avoids this.
- A program that can read the screen sees the token while
  `engine.show_token` shows it. A program that can send keys to a frontend
  needs no token, because it can run commands there.
- A token that is copied to the clipboard can be read by every program until
  something else is copied.
- Code that runs inside the engine, such as an extension or the init file,
  can read `ed.listen_token`. That code is trusted already.
- With `RIG_RPC_LOG` set, the log holds what `engine.show_token` sent to the
  frontend, and so holds the token.

### 4.2 Client to engine

| Method | Kind | Purpose |
|---|---|---|
| `engine.api_info()` | request | Protocol version and the list of methods, generated from the Python signatures and docstrings. |
| `engine.eval(source, mode="auto")` | request | Evaluate Python in the scratch module; returns `repr` or an error. Used by scripts and tests. |
| `engine.call(command, args)` | request | Run a named command. |
| `engine.about()` | request | The name, version, commit and copyright line of Rig, and `notices`: the licences of everything that the Python package contains, each with a title and a text. A frontend shows them in its About window (FRONTEND.md section 8.5). |
| `engine.exit()` | notification | Ask the engine to exit. It stops at once, with no question. Sent by the app when it quits (DISTRIBUTION.md section 7). |
| `engine.unsaved()` | request | The names of the buffers that visit a file and have unsaved changes: what the `engine.exit` command would ask about (11.1). Empty when `confirm_exit` is off. The app asks this before it closes its last window. |
| `engine.idle(timeout)` | request | Returns once all input has been handled and every responsive frame is up to date. For tests and scripts. |
| `ui.attach(options)` | request | Carries the frontend's protocol version and capabilities, which must be compatible (STABILITY.md section 5). Create a frame for this connection and start receiving `redraw` for it. Options name the UI's capabilities, e.g. `{"rich_text": true, "images": true}`. Returns the frame id and a reattach token. With `{"frame": id, "token": ...}` it reattaches to an existing frame instead (4.6). |
| `ui.resync()` | request | Ask for the full state again on this connection (4.6). |
| `ui.detach()` | notification | Stop redraw and delete the frame. |
| `view.viewport(win, first_line, last_line, page_lines, at_end?)` | notification | The lines now visible in a window, after the UI scrolled, resized or re-wrapped. The engine makes sure the UI holds those lines plus a margin. `at_end`, which a UI may leave out, says whether the last line of the text that the UI has is in view: a conversation whose writes come faster than the UI draws them knows by it that the window follows its end (`doc/ACP.md` 26.2). |
| `view.split_resized(split, ratios)` | notification or request | The user dragged a divider: the children of that split now share its space in these ratios. The engine normalises them and answers with a new `layout`. Sent as a request, bad ratios or an unknown split come back as an error. |
| `view.grid(win, cols, rows)` | notification | The columns and rows of the default face that a view has room for. Sent for a view whose `win_info` has `grid`, such as a terminal's (`doc/TERMINAL.md` 6). |
| `ui.panel(panel, action, arg)` | request | The user acted on a panel in the frontend: `activate_tab` or `close_tab` (`arg` is the tab's view), `new_tab` (for a panel whose `layout` says `new_tab`), `hide`, `dock` (a side), `float`, or `resize` (the fraction of the frame it should take). The engine stays the authority and answers with a new `layout`. |
| `view.ack(seq)` | notification | The batch whose `flush` carried `seq` has been applied (4.8). |
| `input.key(key)` | notification | One key in canonical notation (4.7). |
| `input.text(text)` | notification | Committed text from an input method. |
| `input.paste(text, which)` | notification | A paste the frontend started itself: a menu item, a drop, a middle click. Handled by the `paste` command as one undo step. |
| `input.mouse(button, action, clicks, mods, win, area, line, offset)` | notification | Mouse event. `action` is `press`, `release` or `drag`. `clicks` is 1, 2 or 3, counted by the UI, which knows the system's double-click interval; it becomes `<double-mouse-1>` and `<triple-mouse-1>`. The UI does the hit test and reports where it landed, not pixels: `area` is `"text"`, `"modeline"`, or `"gutter:<column>"`, with the buffer line and, in text, the offset. The engine turns it into a key such as `<mouse-1>`, `M-<drag-mouse-1>` or `<gutter-mouse-1>` and looks it up in the keymaps like any other, so click, drag, add-cursor-on-click and toggling a breakpoint in the gutter are ordinary commands. A press on a row that sticky scroll has pinned (4.3) has the area `"sticky"` and the line that the row shows, and is the key `<sticky-mouse-1>`. |
| `input.drop(paths, win, line, offset)` | notification | Files were dropped on a view. Handled by the `drop` command. |
| `input.hover(win, line, offset)` | notification | The pointer has rested on the text of a view for a while, at that line and offset. With `line` 0, it has moved away again. This is not input: no command runs. The engine runs the hook `mouse_hover`, and a language server's documentation for the place is shown in a popup (LSP.md 6). A UI without a pointer does not send it. |
| `input.focus(gained)` | notification | Focus change. |
| `input.interrupt()` | notification | Out-of-band cancel, handled on the reader thread. |
| `ui.appearance(which)` | notification | The system the frontend is on is set to `"dark"` or `"light"`. Sent after attaching and when it changes, for a theme that follows the system (`doc/THEMES.md` T15). A frontend that cannot tell sends nothing. |

### 4.3 Engine to client: redraw

Wherever an event or request below takes `win`, the id is that of a *view*:
a window or a minibuffer (7.5). Both are drawn and addressed the same way.

One notification, `redraw`, whose parameter is a list of events applied in
order. The UI repaints only on `flush`, and then acknowledges the batch (4.8).

The unit of display is the **logical line**: one buffer line, however many
visual rows it wraps to. The engine sends what each line contains; the UI
decides how it looks on screen.

| Event | Meaning |
|---|---|
| `["face_define", id, attrs]` | `attrs` may have `family` (names separated by commas; a generic family such as `system-ui` or `monospace` is the system's font of that kind), `size` (a multiple of the base size, or points), `weight`, `slant`, `fg`, `bg`, `underline`, `strike`, `box`, `line_height`, and `pointer` (true: the mouse pointer over the text is a hand, for text that a click follows). Ids are small integers; 0 is the default face. |
| `["resource_define", id, kind, source]` | An image or other binary resource. `source` is `{"path": ...}` when the UI can read the file itself, otherwise `{"mime": ..., "data": base64}`. Local frontends should always get a path. |
| `["resource_forget", id]` | The resource is no longer defined: the UI lets go of what it kept for it. The id is not used again. A notebook sends this for the pictures of a cell that was run again (doc/NOTEBOOKS.md). |
| `["layout", {"main": tree, "panels": panels}]` | `tree` is the window tree: `["split", id, "h" or "v", ratios, children]` and `["win", id]`. The UI turns ratios into pixels. `panels` is described below. |
| `["win_info", win, info]` | Per-window facts the UI needs: `line_count` (for the scroll bar), `wrap` mode, buffer name, and the presentation settings described below: `gutter`, `margins`, `max_width`, `tab_width`, and `face`, a face for all of the text under the faces of its runs, which a buffer sets in its locals (doc/ACP.md 10.8). `dock`, when the buffer has a minibuffer docked at the bottom of its views, is the object that the line of that minibuffer has (4.3). |
| `["lines", win, first, removed, lines]` | Splice: replace `removed` lines starting at line `first` with `lines`, which is either a list of lines or, when the frontend is not to hold them, just a count. See "What a frontend holds" below. |
| `["held", win, first, last]` | Keep only lines `first` to `last` of what is held and forget the rest; `first` greater than `last` means forget everything. Sent when the view shows another buffer, jumps far away, or is holding far more than it needs. |
| `["selections", win, primary, ranges, shape]` | Every selection in the window as `[anchor_line, anchor_offset, head_line, head_offset]`, in buffer order. The UI draws a cursor of the given shape (`block`, `bar`, `hollow`, `hidden`) at each head and highlights from anchor to head. `primary` is the index of the primary selection. Sent separately from `lines`, so moving or selecting does not re-send text. |
| `["scopes", win, scopes]` | The scopes that sticky scroll pins rows for (below). Sent when they are different from the ones last sent. |
| `["reveal", win, line, offset, align]` | Scroll so the position, normally the primary cursor, is visible. `align` is `nearest`, `center`, `top` or `bottom`, or `end` for the end of the text whatever line that is by then (`doc/TERMINAL.md` 6). |
| `["modeline", win, runs, right]` | The window's status line. `right`, which may be left out, is runs drawn at its right-hand end; where the two do not both fit, `runs` is cut short. |
| `["popup_show", items, selected, win, line, offset, more?]`, `["popup_hide"]` | A completion or menu popup anchored to a buffer position. The UI draws and places it. It is sent for the candidates of a prompt, with the prompt's view, and for a list that a command shows at a place in a view's text (`Frame.show_popup`, TYPING.md 4.3). `selected` is -1 when no item is highlighted. `more`, when it is sent, is a dict. Its `doc` is text to draw beside the list, such as the documentation of the highlighted item. With no items, `doc` is drawn alone at the place (LSP.md 7). |
| `["minibuffer_show", view, host, options]`, `["minibuffer_hide", view]` | Display or remove a minibuffer that is not inline. `host` is `{"kind": "prompt"}` for the frame's prompt area, or `{"kind": "place", "name": ...}` for a named part of the UI. `options` has `label` (runs), `multiline`, `min_lines`, `max_lines`, `placeholder`, `masked`, and optionally `preview`: the id of a view to draw beside the minibuffer's candidates, showing the whole of the highlighted one (the place `chooser`; KILLRING.md 7.2). Its text arrives through `lines` like any view's. Optionally also `switches`: a list of what is on or off in this minibuffer, each with `name`, `text` (a few characters to show it by), `title`, `command` (the command that changes it) and `on`. A frontend draws them as it likes (SEARCH.md 10.3). Optionally also `anchor`: the id of a view that the prompt is drawn just above, as wide as it, where the frontend can and that view is on screen; elsewhere the prompt is where a prompt goes. The questions of an agent's form name the input cell of its conversation (`doc/ACP.md` 26.3). The key was added without a new protocol version (STABILITY 5.2), and a frontend that does not read it draws the prompt where it always does. |
| `["menu", items]` | The application menu (8.6): a tree of `{"label", "command", "key", "enabled", "children"}`. Choosing an item sends `engine.call` with its command. Sent on attach and whenever it changes. |
| `["focus", view]` | Which view has keyboard focus. |
| `["message", runs, kind]` | A transient message for the user. `kind` is `info`, `warning`, `error`, or `keys` for a pending key sequence or prefix argument. The UI chooses where to show it. |
| `["title", text]`, `["bell"]`, `["busy", bool]` | Window title, alert, busy indicator. |
| `["media_show", resource, name]` | Show the picture or the PDF `resource`, called `name`, as large as the window allows, in front of everything, until the user closes it (`media.enlarge`, `doc/ACP.md` 10.10 I6). Sent only to a frontend with the capability `show_media`, after the resource's definition. |
| `["reset"]` | Discard everything held for this frame: faces, resources, layout, lines. First event of a full state sync (4.6). |
| `["ui_faces", names]` | The face ids for what the frontend draws on its own account: `selection`, `cursor`, `gutter`, `placeholder`, `modeline`, and for what a graphical frontend draws around the text: the regions of the workbench, tabs, lists, fields and buttons, the states of a file in git, popups and notices. The names are `UI_FACES` in `rig/display/faces.py`, and what each is for is in `doc/THEMES.md` 5. Sent on attach and when the theme changes. A frontend uses the ones it has a use for. |
| `["flush", seq]` | End of batch. `seq` increases by one per batch, per frame. |

A line is `[attrs, runs]`. `attrs` holds paragraph-level properties
(`align`, `indent`, `indent_right`, `spacing_before`, `spacing_after`, and
`corners`, which is `top`, `bottom` or `all` and rounds those corners of
the ground of a row's face, `rule`, which is `top` and draws a rule
across the top of the row, and `fit`, which is `true` where the ground of
the row's face is as wide as its text and not the row: the rows of one
block, from the row with `corners` at its top to the one with them at its
bottom, are then as wide as the widest of them, and `button`, which is
`{"command": [name, args...], "title": ..., "icon": ...}` and is a button
at the right of the row, inside its ground and after its text, that a
click runs the command on: the button of a queued prompt, doc/ACP.md 9.3;
a frontend that draws no buttons leaves it out) and the line's gutter
marks (`gutter`, below). Each run is one of:

- `[offset, text, face_id]`: text. `offset` is where the run's text starts
  within the buffer line, or `null` for virtual text that is not in the
  buffer. The UI needs it to map a click back to a buffer position, because
  invisible text is simply left out of the runs.
- `[offset, object]`: an inline object standing for the buffer text at
  `offset`, e.g. `{"image": resource_id, "width": ..., "height": ...,
  "alt": ..., "covers": n}` (an image may have `"miniature": true`, and
  the frontend then draws it small, as a preview: `doc/ACP.md` AT17), or `{"minibuffer": view_id, "covers": n}` for a
  minibuffer embedded in the text (7.5). A multi-line one also has
  `"lines": [fewest, most]`, which is how many lines of it are shown. It
  may have `"width": columns`, the most columns that it takes: the frontend
  then draws it narrower than its line, in the middle of it. It may have
  `"info": [left, right]`, what a row inside the field under what is typed
  says at its left and its right. Each side is a text, or a list of items,
  each `{"text": ..., "command": [name, ...args]}`: the command is optional,
  and a click on an item that has one runs it (`engine.call`). An item may
  also have `"title"`, which the pointer over it shows, and `"meter"`, a
  share from 0 to 1 that the frontend draws as a ring filled that far. A
  meter's text may be empty. The ring of a conversation's context is such
  an item (`doc/ACP.md` 30.3). An item may have `"symbol"`, the name of an
  icon of the frontend's set, which is drawn in place of its text; its
  text may then be empty, and its title is its name for a screen reader.
  The button that attaches files to a prompt is such an item (`doc/ACP.md`
  AT1). A field may also have `"above"`, a list of previews that the
  frontend draws over the field's border at its left, each `{"name": ...,
  "title": ..., "command": [name, ...args], "image": resource}`: a file
  that what is typed attaches, drawn as its picture where it has `image`
  and otherwise as its icon and name, with an x that runs `command`
  (`doc/ACP.md` 31.5). A picture's preview may have `"show"`, the command
  that a click on the picture runs: it shows it enlarged (`doc/ACP.md`
  10.10 I6). A frame is sent each `image` resource as it is sent
  one in a line. An item's `"tone"` gives a meter another
  colour: `unknown` (grey, with no arc), `warning` or `error`. A field may
  also have `"below"`, a side of items as `info` has, which the frontend
  draws under the field's border at its right: the ring of a plan's limits
  is there (`doc/ACP.md` 30.4). A field may have `"dock": "bottom"`: it is
  embedded at the end of the text, but drawn at the bottom of the view,
  under the text, so that it stays in view however the text is scrolled
  (`View.embed` with `dock`; the input cell of a conversation, `doc/ACP.md`
  10.4). Its line then draws nothing in its place, and `win_info.dock` says
  the same of it, so that a frontend can draw it when its line is not held.
  Sent only to a frontend that claims the
  capability `typeset` are `{"math": tex}`, maths in TeX, with `"block":
  true` for maths that is a block of its own, and `{"table": {"align",
  "rows"}}`, a table whose first row is its header (`doc/ACP.md` M12 and
  M13). `{"pdf": resource_id, "name": ..., "covers": n}` is a PDF, which
  the Electron frontend shows in the browser's viewer (`doc/ACP.md` 10.10);
  a frontend that cannot shows the name. Its `"show"`, if it has one, is the
  command that a button over the viewer runs, to show it enlarged, since a
  click inside the viewer is the viewer's. A cell of a table is a list of pieces: `[text, face_id]`, with a
  third item `{"command", "title"}` that a click runs, as in a block below
  a line, or `{"math": tex}`.

The engine keeps every selection end on a grapheme cluster boundary (5.8),
so a cursor is never placed inside a cluster.

**Hidden lines.** A line inside a closed fold (5.9) is sent as
`[{"hidden": true}, []]`: it has its place in the numbering and nothing to
show. A frontend gives it no height, draws nothing for it, and steps over it
in `layout.move` and `layout.scroll` (4.4). Line numbers are the buffer's
throughout, so a `numbers` column shows a gap across a closed fold, as it
should, and `selections`, `reveal` and `view.viewport` mean what they meant.
The engine never puts a cursor on a hidden line.

A line is hidden too, for a frontend that claims `typeset`, where an object
on a line above stands for it: the lines of a typeset table under its
first, and the lines of a block of maths. Such a line comes from a span
whose `line` property has `hidden`, and it is sent with its runs, which the
frontend does not draw. Such lines are in a conversation, whose text the
user does not edit. A search can still find text in one, and the cursor is
then on a line that is not shown.

**What a frontend that typesets is sent.** A span whose property `typeset`
is `true` is used only in the lines that are sent to a frontend that claims
`typeset`, and one whose `typeset` is `false` only in the lines that are
sent to the others (`rig/display/view.py`, `build_line`). The Markdown of an
agent's answer has both: a table as an object and as lines of a font of
fixed widths.

**Scopes, for sticky scroll.** A frontend pins the first line of each scope
that encloses the top of the view (`doc/FRONTEND.md` 5.7). The engine does
not know where a view is scrolled to within the lines that the frontend
holds, so it sends the scopes and the frontend chooses. `win_info.sticky` is
the largest number of rows to pin. It is absent when sticky scroll is off
for the view, and no scopes are sent then.

Each entry of `scopes` is `[first, last, depth, line]`:

- `first` and `last` are the scope's first and last lines. The first is the
  line that holds the scope's name, which for a decorated function is not
  the line that the definition starts on.
- `depth` is 1 for a scope that is inside no other.
- `line` is line `first` as `[attrs, runs]`, built as a line of `lines` is.
  It is sent here because `first` may lie outside the lines that the
  frontend holds.

The scopes are the symbols of the buffer (5.9) that cover more than one
line, in the order of their first lines, an outer scope before the ones
inside it. No two start on the same line. The event carries every scope
that overlaps the held lines, so it has the scopes that enclose them too. A
scope whose first line is inside a closed fold is left out.

The event replaces what was sent before, and is sent in the batch that
makes it true: with the `lines` of an edit that moves a scope, and with the
`lines` that extend the held range. Between an edit and the next reading of
the symbols, which waits until the typing has paused, the scopes keep their
places by counting the lines that the edit added and removed, as the twists
of the folds do. Sticky scroll is off for a view that shows a preview or a
media file, for the sides of a comparison, and where the buffer's mode has
no symbols. The options are `sticky_scroll` and `sticky_scroll_lines`, and
the command `view.toggle_sticky_scroll` changes the first.

**Blocks below a line.** A line's `attrs` may have `below`: a list of blocks
that are drawn under the line's own rows, in order. They are how the outputs
of a notebook's cell are shown (`doc/NOTEBOOKS.md` section 5).

| Block | Fields |
|---|---|
| `{"t": "text", "rows": [...]}` | Each row is a list of `[text, face_id]`. A run may have a third item, `{"command", "title", "icon"}`: it is a button, and a click on it runs `command`, a list of the command's name and its arguments, as `engine.call` does. `title` is what the pointer is told, and `icon`, such as `copy`, is drawn in place of the text by a frontend that has that icon. A press on such a run is not a press in the text. A frontend that cannot click leaves it out. `face`, if given, is a face for the whole of each row. `space`, if given, is the room above the block in ems, from 0 to 4. The frontend wraps a row that is too wide. |
| `{"t": "image", "image": id}` | A resource, as for an image inside a line, with `width`, `height` and `alt` when the engine has them. |

A line that has blocks has the `face` of its paragraph attributes on its
text alone, and not on its blocks: the blocks are drawn on the view's own
ground, in its own font. A block is not text of the buffer, so no position is in one. `selections`,
`reveal`, `layout.move` and `layout.scroll` deal in lines and offsets as
before: a cursor that moves by rows steps over the blocks, and `reveal`
shows the rows of the line's text, not its blocks. A press on a block is a
press at the end of the line. A frontend that draws no blocks ignores
`below`, and one that meets a block of a kind that it does not know leaves
that block out. On the engine side the blocks come from a span whose `line`
property has `below`, with faces given by name.

All offsets are in code points. A JavaScript frontend must convert to and
from UTF-16 indices.

The text runs of a line need not start at offset 0 or reach the end of the
buffer line. A line that is longer than `long_line_limit` is sent as one
piece of its text, with virtual text at each cut end that says how much is
not shown (8.3). A frontend draws a position that is outside the runs at
the nearest end of them, as it does for invisible text.

**What a frontend holds.** For each view the frontend holds one contiguous
range of lines, and the engine always knows which. Three rules keep the two
in step, and they are all a frontend needs to implement:

- A `lines` event carrying a list touches the held range or lies inside it,
  never leaving a gap. Afterwards the frontend holds the new lines together
  with whatever it held on either side of the replaced range. The engine
  uses this both for edits and to supply lines the frontend has not seen: a
  fill replaces existing, unheld lines next to the held range with their
  content, so `removed` equals the number of lines sent. When nothing is
  held, the list becomes the held range.
- A `lines` event carrying a count never overlaps the held range. If it
  lies above, the held lines keep their content and are renumbered by the
  difference; if below, nothing held changes.
- `held` shrinks the range.

An edit that would insert more than a few hundred lines into the held range
is not sent as a list. The engine first shrinks the held range to end just
above the edit, sends a count, and then fills in whatever the viewport
needs.

The frontend also keeps its scroll position on the same text: when lines are
added or removed above the first visible line, that line's number changes by
the difference and what is on screen does not move. The one exception is a
viewport at the very top of the buffer, which stays at the top, so text
inserted at the start of a file being viewed from its start is seen.

For that to work the engine must say exactly which lines changed. An edit
that begins at the start of a line and removes and inserts only whole lines
is reported as those lines alone: a line inserted directly above the first
visible line is a splice that ends before it, not a replacement of it. And
one batch may carry several `lines` events for one view, one per separate
range of changed lines, in order from the bottom of the buffer to the top,
so that each one's line numbers are the ones the frontend has when it
applies it.

**Panels.** Each entry of `layout.panels` is:

```
{"id": 3, "name": "bottom", "visible": true,
 "mode": "docked", "side": "bottom", "size": 0.3,
 "tabs": [{"view": 41, "title": "*traceback*"}, {"view": 44, "title": "*messages*"}],
 "active": 41}
```

For a floating panel, `mode` is `"floating"` and in place of `side` there is
an `anchor`: `"center"`, an edge or corner name, or `{"view": id, "line": n,
"offset": k}` to float beside a position in the text. `transient` marks one
that closes when focus leaves it. `size` is a fraction of the frame and only
a starting point; the user resizes panels in the frontend. Each tab's view
receives `lines`, `selections` and the rest like any other view.

When the user acts on a panel directly, the frontend reports it and the
engine, which stays the authority, answers with a new `layout`:
`ui.panel(panel, action, arg)`, where `action` is `activate_tab`,
`close_tab`, `hide`, `dock` (with a side) or `float`.

**Gutter.** The gutter is the strip beside the text that holds per-line
information. `win_info.gutter` is an ordered list of columns:

```
"gutter": [
  {"id": "signs",   "kind": "marks",   "side": "left", "width": 1},
  {"id": "numbers", "kind": "numbers", "side": "left", "mode": "absolute"},
  {"id": "fold",    "kind": "marks",   "side": "left", "width": 1}
]
```

- A `numbers` column is drawn entirely by the frontend, which already knows
  each line's number and, from `selections`, the primary cursor's line.
  `mode` is `absolute` or `relative`. Scrolling and cursor motion therefore
  re-send nothing.
- A `marks` column shows what the engine puts in it. A line's
  `attrs.gutter` maps a column id to `[text, face_id]`, for example
  `{"signs": ["●", 12]}`. `width` is in ems. A mark can also name an image
  resource: `[{"image": resource_id}, face_id]`.
- `side` may be `right`.
- A wrapped line shows its gutter content on its first visual row only.

On the engine side, marks come from spans that carry a `gutter` property
(column, text, face, priority) and from decoration providers. The column
`fold` is the engine's own: it holds a twist on each line that starts a
range that can be folded, `▾` while it is open and `▸` while it is closed
(5.9), and a press in it is the key `<gutter-mouse-1>` with the area
`gutter:fold`. If several
compete for one column on one line, the highest priority wins. Which columns
a window has is the buffer-local option `gutter_columns`, a list of column
ids that is `["numbers"]` by default; `line_numbers` is `off`, `absolute` or
`relative`.

**Margins.** `win_info.margins` is `{"left": n, "right": n}`: blank space
between the window edge and the gutter or text. `win_info.max_width`, if
set, caps the width of the text column and centres it. All three are in ems
of the default face, because the engine does not know pixel sizes.

**Tab stops.** The engine sends a tab as a tab character inside a text run
and never expands it. `win_info.tab_width` is the buffer's `tab_width`
option. The frontend places tab stops at multiples of `tab_width` times the
width of a space in the window's default face, measured from the left edge
of the text column, and a tab advances to the next stop. With a monospaced
default face this is the usual behaviour. With a proportional one, leading
tabs still align with each other, though not with runs of spaces.

Where the engine itself needs an indentation width, for the indentation
commands, `buf.indentation(line)` counts the line's leading whitespace with a
tab advancing to the next multiple of `tab_width` columns. That is a property
of the text, defined without reference to layout, and is only ever applied to
leading whitespace.

There is no echo area. Messages are `message` events, and prompts are
minibuffers. Scrolling belongs to the UI: it scrolls on its own for wheel
and scroll bar input and tells the engine with `view.viewport`; the engine
scrolls by sending `reveal`.

### 4.4 Engine to client: geometry requests

The protocol is bidirectional. When a command needs to know something only
layout can answer, the engine sends a request and awaits the reply. The
engine sends any pending `redraw` first, and messages are ordered, so the UI
always answers against the same text the engine has.

| Method | Returns |
|---|---|
| `layout.move(win, positions, unit, count)` | For each `[line, offset, goal_x]` in `positions`, the position `count` units away, where `unit` is `visual_line` or `page`, and the horizontal goal to pass next time. Takes a list so that vertical motion with many cursors is one round trip. |
| `layout.scroll(win, position, count)` | Scrolls the view by `count` visual rows, towards the end of the buffer when `count` is positive. Returns `[line, offset, goal_x]` for the `position` that was given: unchanged when it is still in view, and otherwise the position at the goal on the nearest row that is in view (7.8). |
| `layout.line_edge(win, line, offset, which)` | The start or end of the visual row containing the position. |
| `layout.viewport(win)` | First and last visible line and lines per page, when the engine cannot wait for the next `view.viewport`. |
| `layout.rect(win, line, offset)` | In view coordinates: the character's left edge and width, and the top and height of the visual row it is on. For the rare extension that needs it. |

Because commands are coroutines (D2), a geometry request is just an `await`
and costs one local round trip.

`layout.move` counts rows that are shown. A hidden line (4.3) has no rows:
moving down from the first line of a closed fold arrives at the line after
the fold, and moving up from there arrives back at its first line. For the
same reason `layout.scroll` never answers with a position on a hidden line.

A page, for `layout.move`, is the number of whole rows of the default face
that fit in the view, less one, so a row of context stays on screen. Rows
that sticky scroll has pinned (4.3) cover text, and are taken off the page
as well. For the same reason the first line of `layout.viewport` and of
`view.viewport` is the first that is not under them, `reveal` shows a line
below them, and `layout.scroll` counts a line under them as out of view. The
goal is the frontend's own business: the engine stores what it is given and
hands it back, and never interprets it.

### 4.5 Clipboard

`which` is `"clipboard"`, or `"primary"` for the X11 selection.

| Method | Direction | Kind | Purpose |
|---|---|---|---|
| `clipboard.set(which, content)` | engine to client | notification | Put this on the system clipboard. |
| `clipboard.get(which, formats)` | engine to client | request | Return the current system clipboard in the first available of `formats`. |
| `ui.context_menu(items)` | engine to client | request | Show a menu at the pointer of `items`, each `{id, label}`, with an optional `key` shown beside it and `enabled: false` for one that cannot be chosen, or `{separator: true}` for a line between groups, and return the `id` of the one chosen, or null. Sent only to a frontend with the capability `context_menu`. |
| `ui.choose_files(options)` | engine to client | request | Show the system's dialog for choosing files, with `options.title`, and return the absolute paths of the files chosen, or null. Sent only to a frontend with the capability `choose_files` (`doc/ACP.md` 31). |
| `input.paste(text, which)` | client to engine | notification | See 4.2. |

`content` and the reply are `{"text": ...}`. `formats` is `["text"]`,
except where an agent's input cell pastes (`doc/ACP.md` AT4): it is then
`["files", "image", "text"]`, and the reply has the first of them that the
clipboard holds: `{"files": [path, ...]}`, the files that were copied in a
file manager; `{"image": {"data": base64, "mime": "image/png"}}`, a picture;
or `{"text": ...}`. A frontend that knows only text answers with text.

The engine never caches the system clipboard. It asks when it needs to
know, which is one awaited round trip, because a frontend cannot reliably
learn that another application has copied something: at a yank, when the
frontend's window regains focus, and when the kill ring's chooser opens.
Section 5.7 and KILLRING.md say how this meets the kill ring.

### 4.6 Resync and reattach

A frame outlives the connection that created it (D19).

- **Resync.** `ui.resync()` on a live connection makes the engine send a full
  state sync. This is for a frontend that has lost its own state, such as an
  Electron renderer reloading while the main process keeps the pipe open, or
  one that received a `lines` splice it could not apply.
- **Detach.** When a connection closes without `ui.detach`, its frame becomes
  detached: it keeps its window tree, selections, jump lists and minibuffers,
  and its buffers keep receiving edits. Requests the engine was awaiting from
  that frontend fail with `FrontendGone`, raised in the awaiting command. A
  command waiting at a prompt in that frame stays waiting.
- **Reattach.** A new connection calls `ui.attach` with the frame id and
  token. The engine binds the frame to it and sends a full state sync.
  Reattaching needs the socket transport; a stdio connection cannot be
  reopened.
- **Expiry.** A frame detached for longer than the `frame_detach_timeout`
  option (default 10 minutes) is deleted and its pending prompts are
  cancelled.

A **full state sync** is one `redraw` batch: `reset`; every `face_define` and
`resource_define` in use; `layout`; for each window `win_info`, `selections`,
`modeline`, and a `reveal` of the first line it was last showing; `title`;
`flush`. Lines are not included. The frontend lays out, reports its viewports
with `view.viewport`, and lines arrive as they would after any scroll.

### 4.7 Key notation

Emacs notation, because it is compact and already familiar: `a`, `C-x`,
`<space>`,
`M-f`, `C-M-s`, `<return>`, `<f5>`, `S-<left>`. Modifier order is fixed
(`C-M-S-s-`). The frontend is responsible for turning platform key events
into this form; `rig.keys.parse("C-x C-f")` turns a string into a key
sequence on the engine side.

### 4.8 Pacing and backpressure

A frontend that paints slower than the engine changes things must see the
display skip ahead, not lag (D23).

**Why messages cannot be discarded.** Some events replace state, and for
those only the latest matters. A `lines` event is a splice relative to what
the frontend already holds; lose one and every later line number is wrong.
So nothing already sent may be dropped. What can be skipped is generating an
update in the first place: an update is computed as the difference between
what the frame was last sent and the current state (8.3), so the next one is
correct however many were skipped.

**The rule.**

1. Every batch ends with `["flush", seq]`.
2. The frontend sends `view.ack(seq)` when it has applied the batch and, if
   its window is visible, painted it. A frontend that is not painting, such
   as a hidden or minimised window, acknowledges as soon as it has applied.
3. The engine keeps at most one unacknowledged batch in flight per frame.
   While one is outstanding, changes only mark state dirty.
4. When the acknowledgement arrives and anything is dirty, the engine sends
   one batch for the current state.

The update rate is therefore whatever the frontend can paint, and pacing is
independent for each frame.

**Sent regardless of pacing:**

- `clipboard.set`, `bell`, and any request awaiting a reply.
- The pending update before a geometry request (4.4). The frontend needs the
  current text to answer, so the engine sends a batch even if one is
  outstanding. It then has two in flight and waits for both acknowledgements
  before sending another.

**Input.** `input.key`, `input.text` and `input.paste` are never dropped or
reordered. `view.viewport`, `view.split_resized` and mouse-drag positions are
"latest wins": when several are queued for the same window, the engine acts
only on the newest.

**Writing never blocks the engine.** Outgoing messages go to a queue drained
by a writer; the main loop does not wait on the socket. With pacing the queue
normally holds at most a batch and a few one-off messages.

**A stalled frontend.** If a batch is unacknowledged for 2 seconds the frame
is marked stalled, which is shown in other frames' modelines. The engine goes
on accumulating dirty state and sending nothing but one-off messages. If the
queue for that connection passes a size limit, the engine closes the
connection; the frame becomes detached and a reattach brings it up to date
with a full state sync (4.6). A full state sync is itself a batch and is
acknowledged like any other.

## 5. Text model

### 5.1 Storage

```python
class TextStore(Protocol):
    def __len__(self) -> int: ...  # code points
    def slice(self, start: int, end: int) -> str: ...
    def replace(self, start: int, end: int, text: str) -> None: ...
    def line_count(self) -> int: ...
    def line_start(self, line: int) -> int: ...  # 1-based line -> position
    def line_of(self, pos: int) -> int: ...
    def snapshot(self) -> str: ...  # whole text, cached until next edit
    def byte_of(self, pos: int) -> int: ...  # UTF-8 byte offset, for tree-sitter
    def pos_of_byte(self, byte: int) -> int: ...
```

The first implementation is a list of string chunks (target 2 to 4 thousand
characters each) with parallel arrays of chunk lengths, newline counts and
UTF-8 byte lengths,
and prefix sums rebuilt lazily after an edit. An edit touches one chunk and
splits or merges as needed. `snapshot()` exists because Python's `re` needs a
`str`; joining a few megabytes is cheap, and the result is cached until the
next edit.

This is adequate for source files. Files of hundreds of megabytes are out of
scope until the store is replaced.

### 5.2 Buffer

```python
class Buffer:
    name: str
    file: Path | None
    store: TextStore
    tick: int  # incremented on every change
    saved_tick: int  # tick at last save; modified = tick != saved_tick
    read_only: bool
    mode: Mode  # major mode instance
    minor_modes: list[Mode]
    options: OptionView  # buffer-local option values (section 6)
    locals: dict[str, Any]  # free-form per-buffer state for extensions
    undo: UndoLog

    def __len__(self) -> int: ...
    def __getitem__(self, s: slice) -> str: ...  # buf[a:b]
    def insert(self, pos: int, text: str) -> None: ...
    def delete(self, start: int, end: int) -> str: ...
    def replace(self, start: int, end: int, text: str) -> None: ...
    def marker(self, pos: int, *, advance: bool = False) -> Marker: ...
    def cursor(self, pos: int = 0) -> Cursor: ...
    def search(
        self,
        pattern: str | re.Pattern,
        start: int = 0,
        end: int | None = None,
        *,
        backward: bool = False,
    ) -> re.Match | None: ...
```

All mutation funnels through `replace`, which, in order: checks `read_only`,
runs `before_change`, records the undo entry, edits the store, adjusts
markers and spans, bumps `tick`, records the changed line range for the
renderer and for incremental parsers, and runs `after_change(start, old_end,
new_end)`.

### 5.3 Markers and cursors

A `Marker` is a position that moves with the text. `advance` says which way
it goes when text is inserted exactly at it. Markers live in a per-buffer
list and are adjusted on every edit; the buffer holds them weakly so
abandoned markers disappear.

A `Cursor` is a marker with movement and editing methods. It replaces the
Emacs idea of point:

```python
cur = buf.cursor(0)
cur.forward_word()
cur.forward_char()  # one grapheme cluster (5.8), not one code point
cur.insert("hello ")  # inserts at the cursor and moves past it
cur.line, cur.column  # derived; column counts clusters from the line start
cur.offset  # code points from the line start, as in the protocol
```

A `Cursor` is the low-level tool for code that works on a buffer directly.
What the user sees and commands act on are a window's selections (5.7).

### 5.4 Annotations

Two mechanisms, deliberately separate:

- **Spans** are stored ranges that track edits, grouped into named layers
  (the equivalent of Emacs overlays and Neovim extmarks). A span has start
  and end markers, a priority and a property dict. Recognised properties
  include `face`, `invisible`, `read_only`, `keymap`, `help`, and
  `before_text`/`after_text` for virtual text, `display` to show an inline
  object such as an image in place of the text, `gutter` to put a mark in a
  gutter column on the span's first line (4.3), and `line` for
  paragraph-level attributes and for blocks drawn below the line (4.3), and
  `plain` for text that the decoration providers below do not colour, such as
  a command that a conversation shows in a buffer of Markdown. Used for
  search matches, diagnostics, clickable text. Stored in a sorted list per
  layer at first; an interval tree if profiling asks for it.
- **Decoration providers** compute faces on demand for a range of lines and
  are not stored as spans. Syntax highlighting is a provider. The renderer
  calls `provider.decorate(buf, first_line, last_line)` for visible lines
  only and caches results per line until the line, or parser state before
  it, changes.

There are no Emacs-style text properties that travel with copied text in the
first version.

### 5.5 Undo

Each change appends `(pos, removed_text, inserted_text)` to
the buffer's log, tagged with the command invocation that made it. A group
is one invocation's changes to the buffer (section 7.1); consecutive single-character inserts are merged into one group up to a size
limit. A group also records the window's selections before and after, so
undo and redo put every cursor back.

**The undo tree.** The groups of a buffer form a tree (ALG-41). Each group is
a node, and its parent is the state of the text that the group changed. The
root is the text as the buffer first held it. The buffer is always at one
node.

- `undo` reverses the group of the current node and moves to its parent.
- `redo` makes again the changes of one child and moves to it. The child is
  the one that the buffer was last at, so `redo` goes back the way that
  `undo` came.
- A new edit after an undo adds a second child to the current node. The
  groups that were undone stay in the tree as another branch, where the
  linear model discarded them.
- `undo.tree` (`C-x u`) lists the nodes in a buffer, one line for each, with
  the time of the change and the beginning of its text. Under a node with
  several children, each child begins a branch with a line that says which
  branch it is and which one `redo` takes. The older branches are indented,
  and the newest continues in the column of its parent, so that a long
  history of trials does not move ever further to the right. The current
  node is marked with `*`. Return on a line (`undo.tree_go`) takes the text
  to that node: it undoes up to the nearest node that the two have in common
  and redoes down from there. `g` draws the list again.

`undo` and `redo` therefore behave as they did in the linear model. The tree
adds only a way back to changes that an edit after an undo used to discard.

**Undo that lasts.** The tree of a file's buffer is written to disk when the
buffer is saved, and read back when the file is next visited, so undo works
across a restart (`rig/undostore.py`).

- The trees are kept in `undo/` in the data directory, beside
  `session.json`. Each file has one JSON file there, named by a hash of its
  path. Directories are created with mode 0700 and files with 0600, as for
  the journal, because a tree holds text of the file.
- A stored tree holds the path of the file, the SHA-256 hash of the bytes of
  the file as it was saved, the nodes, and which node the text was at. A
  node holds its parent, its time, its edits and its selections before and
  after.
- The tree is taken on the owner thread after a save. A worker thread
  hashes the file and writes the tree. The tree is not written if the
  file's stamp is no longer the one that the save left. A save that a
  command makes can change the text itself (trailing whitespace is
  trimmed), and the dispatcher records the selections of that group when
  the command is over. The tree is therefore written at the end of the
  command, with those selections.
- On a visit, the stored tree is used only if the hash of the bytes that
  were read is the stored hash. A file that another program has changed
  since therefore starts with an empty tree, and the stored one is removed.
- The `undo_persist_limit` option (1,000,000) limits the characters of
  removed and inserted text in one stored tree. A longer tree is cut: the
  stored part starts at the node that the text is at and grows by the
  newest neighbouring group until the next one does not fit. What is kept
  is always connected, so every stored node can be reached. The oldest
  changes and the oldest branches are the ones that are left out.
- The `typing_undo_limit` option decides the groups when the text is typed.
  A stored tree holds the groups as they were made, so a later change of
  that option does not regroup stored steps. The limit of the store counts
  characters, not steps.
- A stored tree that has not been written for 90 days is removed when the
  engine starts. The `undo_persist` option turns the storing and the
  reading off.

The tree in memory has no limit, as the linear log had none.

### 5.6 Files

Reading: bytes are decoded as UTF-8 (BOM honoured), falling back to Latin-1
with a warning flag on the buffer; the line ending style is recorded and
normalised to `\n`. Writing reverses this, writes to a temporary file in the
same directory and renames it over the target. `before_save` and
`after_save` hooks run around the write.

### 5.7 Selections

A window's view of its buffer is a set of selections (D16). This replaces
point, mark and region.

```python
class Selection:
    anchor: Marker  # the fixed end
    head: Marker  # the moving end; the cursor is drawn here
    goal_x: float | None  # horizontal goal for vertical motion, from layout

    start, end, empty, text  # derived; start <= end whichever way it faces

    def move_to(self, pos: int) -> None: ...  # move the head (see "Extending")
    def forward_word(self, n: int = 1) -> None: ...  # and the other Cursor motions
    def select(self, anchor: int, head: int) -> None: ...
    def collapse(self) -> None: ...  # anchor := head
    def replace(self, text: str) -> None: ...  # replace selected text, collapse after it
    def insert(self, text: str) -> None: ...  # same as replace
    def delete(self) -> str: ...


class SelectionSet:  # win.selections
    primary: Selection
    extending: bool

    def __iter__(self) -> Iterator[Selection]: ...  # in buffer order
    def __len__(self) -> int: ...
    def add(self, head: int, anchor: int | None = None) -> Selection: ...
    def remove(self, sel: Selection) -> None: ...
    def set(self, ranges: list[tuple[int, int]], primary: int = 0) -> None: ...
    def keep_primary(self) -> None: ...
    def restore_last(self) -> None: ...
```

- **One or many.** A window always has at least one selection. With one, the
  editor behaves like any single-cursor editor. `ed.window.cursor` is
  shorthand for the primary selection's head.
- **Primary.** The primary selection is the one the viewport follows, the one
  `keymap` spans are looked up at, and the one that remains after
  `keep_primary()`.
- **Extending.** Motion methods move the head. The anchor follows it, giving
  an empty selection, unless the set is extending. `set_anchor` (the
  equivalent of setting the mark) turns extending on; any edit, or
  `keyboard_quit`, turns it off. A shifted motion key extends for that one
  command. There is no selection that exists but is not shown.
- **Normalisation.** After every command each end is snapped to a grapheme
  cluster boundary (5.8), the set is sorted, and selections
  that overlap, and empty ones at the same position, are merged. If the
  primary is merged away, the merged selection becomes primary.
- **Editing at several cursors.** Anchors and heads are markers, so an edit
  at one selection moves the others correctly and commands need no
  bookkeeping of their own.
- **Last selection.** When a non-empty set collapses, its ranges are kept so
  `restore_last()` can bring them back.
- **Text inserted at a cursor by something else.** Both ends of a selection
  move past text inserted exactly at them, so an empty selection stays empty
  and ends up after the new text.
- **Per buffer.** A view remembers its selections in each buffer it has
  shown, and comes back to them when it shows that buffer again.
- **Layout-dependent motion.** Moving by visual row or by page is an
  awaitable method on the window, `await ed.window.move_visual(1)`, which
  sends every selection to the frontend in one `layout.move` request (4.4).

**Kill ring and clipboard.** The kill ring is global to the engine and shared
by all frames. Killing or copying with several selections pushes one entry
holding one piece per selection, and sends the pieces joined by newlines to
the invoking frame's frontend with `clipboard.set`. KILLRING.md is the full
design: every kill is its own entry, an entry killed again moves to the top,
and `yank_from_ring` (`M-y`) shows the ring to choose from.

`yank` first awaits `clipboard.get` from the invoking frame. If the text
differs from what the engine last sent to that frontend, another application
has copied something, and it is pushed as a new single-piece entry. Then the
top entry is inserted: into the same number of selections as it has pieces,
piece *i* goes to selection *i*; otherwise every selection gets the pieces
joined by newlines. If the frontend does not answer within 500 ms, or the
command has no frame (a timer, a script), the kill ring is used as it is.

**Jump list.** Separately from selections, each window keeps a bounded
history of positions as markers. Commands that move a long way (search,
go to line, start or end of buffer, go to definition) call
`ed.window.jumps.push()` first; `jump_back` and `jump_forward` walk the list.
This is the navigation half of what the Emacs mark ring did.

### 5.8 Characters and grapheme clusters

A Python string is a sequence of code points, and one visible character is
often several: `é` written as a letter plus a combining accent is 2, a flag
is 2, a family emoji is 5. The design keeps code points for everything
internal and uses grapheme clusters wherever the user is involved (D20).

**Unchanged, in code points:** buffer positions, markers, slicing, the text
store, regular expression search, offsets in the protocol. Code that edits a
buffer programmatically may address any code point.

**In clusters:**

| Operation | Rule |
|---|---|
| `forward_char`, `backward_char` | Move to the next or previous cluster boundary. |
| `delete_char`, `delete_backward_char` | Delete one whole cluster. |
| `delete_backward_codepoint` | Delete a single code point, for removing just an accent. A separate command, unbound by default. |
| `transpose_chars` | Swaps two clusters. |
| Selection ends | Snapped to a boundary after every command (5.7). An end inside a cluster moves to the cluster's start, except the far end of a non-empty selection, which moves to the cluster's end, so a partly selected cluster becomes wholly selected. |
| `cur.column`, the modeline column | Count clusters from the start of the line. |
| Mouse positions from the frontend | Snapped the same way; the frontend's idea of a cluster is not trusted. |

**The boundary functions.**

```python
class Buffer:
    def next_boundary(self, pos: int) -> int: ...
    def prev_boundary(self, pos: int) -> int: ...
    def is_boundary(self, pos: int) -> bool: ...
    def clusters(self, start: int, end: int) -> Iterator[tuple[int, int]]: ...
```

All four are built on `unicodedata.iter_graphemes`, applied to the logical
line that contains the position. A cluster never spans a line: files are
normalised to `\n` on reading (5.6), so there is no `\r\n` pair in a buffer.
Segmenting from the start of the line is what makes the answer correct for
sequences that depend on what came before, such as pairs of flag letters.

Two things keep this cheap:

- If the line is ASCII (`str.isascii()`), every position is a boundary and
  nothing is segmented.
- The boundaries of the most recently segmented line are cached per buffer
  and discarded when the buffer's `tick` changes.

A very long line that is not ASCII is segmented in full on each cache miss.
That is accepted for now.

**Words.** Word motion steps over whole clusters and classifies each by its
first code point, using the mode's syntax table (5.9).

### 5.9 Syntax

Commands need to know what a word is, which brackets pair, where strings and
comments are, and what an expression or a function is. That knowledge comes
from two layers behind one interface (D21).

**Layer 1: the syntax table.** A small, declarative description that every
mode has and that needs no parser.

```python
@dataclass(frozen=True)
class Syntax:
    word_chars: str = "_"  # word characters besides Unicode letters and digits
    symbol_chars: str = ""  # further characters allowed in an identifier, e.g. "-"
    brackets: tuple[tuple[str, str], ...] = (("(", ")"), ("[", "]"), ("{", "}"))
    quotes: tuple[str, ...] = ('"', "'")  # string delimiters, longest first
    escape: str | None = "\\"
    line_comment: str | None = None  # e.g. "#"
    block_comment: tuple[str, str] | None = None  # e.g. ("/*", "*/")
    comment_padding: str = " "
    auto_pairs: tuple[tuple[str, str], ...] | None = None  # default: brackets and quotes


class PythonMode(ProgMode):
    syntax = replace(ProgMode.syntax, line_comment="#", quotes=('"""', "'''", '"', "'"))
```

A code point is a word character if `str.isalnum()` says so or it is in
`word_chars`. The table is inherited along the mode hierarchy, and
`FundamentalMode` supplies the defaults above, so the minibuffer, `*messages*`
and unknown file types all have one.

From the table alone a **scanner** answers structural questions. It walks the
text tracking string, comment and bracket state. The state at the start of
each line is cached and invalidated from the first changed line onward, so a
query costs a scan of one line in the usual case. Outward searches for an
enclosing bracket are bounded.

**Layer 2: tree-sitter.** A mode may name a grammar (`grammar = "python"`).
If the tree-sitter binding and that grammar can be imported, the buffer keeps
a parse tree:

- **Incremental.** `after_change` records each edit; the tree is edited and
  reparsed before the next view update or the next syntax query, whichever
  comes first. The first parse of a large file runs in a worker thread on a
  snapshot, and the scanner answers until it finishes.
- **Offsets.** Tree-sitter addresses text in UTF-8 bytes. The text store
  keeps byte lengths per chunk (5.1), and one adapter module converts in both
  directions; nothing else in the engine sees bytes.
- **Queries.** Each language has query files written for this editor,
  `highlights.scm`, `textobjects.scm` and `indents.scm`, using one fixed
  vocabulary of capture names (`@function`, `@class`, `@parameter`,
  `@statement`, `@comment`, `@string`, ...). That vocabulary is what makes
  "function" mean the same thing in every language. Other editors' query
  files are a starting point only: they follow their own conventions, and
  their licences must be checked before anything is copied (D15).
- **Optional.** If the import fails, the mode works from its table and a
  message says so once. Nothing in the standard commands requires a tree.

**The interface.**

```python
class BufferSyntax:  # buf.syntax
    table: Syntax
    tree: Tree | None

    # words: table only
    def word_at(self, pos: int) -> tuple[int, int] | None: ...
    def next_word_end(self, pos: int) -> int: ...
    def prev_word_start(self, pos: int) -> int: ...

    # structure: tree if there is one, otherwise the scanner
    def kind_at(self, pos: int) -> Literal["code", "string", "comment"]: ...
    def matching_bracket(self, pos: int) -> int | None: ...
    def enclosing(self, start: int, end: int) -> tuple[int, int] | None: ...
    def expression_at(self, pos: int, direction: int) -> tuple[int, int] | None: ...
    def indent_for(self, line: int) -> int | None: ...

    # named units: tree only; None without one
    def unit_at(self, pos: int, name: str) -> tuple[int, int] | None: ...
    def units(self, name: str, start: int, end: int) -> Iterator[tuple[int, int]]: ...

    # the outline: tree if there is one, otherwise indentation and brackets
    def folds(self) -> list[Fold]: ...
    def symbols(self) -> list[Symbol]: ...
```

| Question | With a tree | Without |
|---|---|---|
| Word boundaries | Table | Table |
| In a string or comment? | Node type | Scanner state |
| Matching bracket | Sibling token of the bracket's node | Scanner, skipping strings and comments |
| Enclosing range, for expand-selection | Parent node | Enclosing bracket pair, then the line, then the paragraph |
| Expression forward or backward | Next or previous sibling node | A word, a string, or a bracketed group |
| Function, class, parameter | `textobjects.scm` | None; commands that need it say the mode has no grammar |
| Ranges that can be folded | `folds.scm` | Indentation, and brackets that open on one line and close on a later one |
| Symbols: name, kind, range, parent | `textobjects.scm`, the definitions that capture a `@name` | A line that begins with one of the mode's `definers`, and the block under it |
| Indentation for a line | `indents.scm` | Previous line's indentation, adjusted by bracket depth; a mode may override |
| Comment delimiters, pairs to auto-close | Table | Table |

**Broken code.** When the tree has an error node on or around the line being
edited, `matching_bracket`, `enclosing` and `indent_for` use the scanner for
that query. This is the common case while typing, and the reason the scanner
is not just a fallback for missing grammars.

**Highlighting.** The scanner is also a decoration provider (5.4): any mode
with a table gets string and comment faces, and keyword faces if it lists
keywords. A mode with a tree uses `highlights.scm` instead.

**What a mode says of its language.** Highlighting from the table is how
every language but Python is highlighted, and how Python is where there is
no tree (which, on a free-threaded build, is the default: section 16). A
mode says, as class attributes and in no other way:

| Attribute | What it says |
|---|---|
| `syntax` | The table: comments (`line_comment`, `more_line_comments`, `block_comment`), `quotes`, `escape`, `brackets`, `word_chars`, `symbol_chars`. Also `multiline_quotes` (one-character quotes whose strings run past a line: a backtick), `spaced_comments` (a line comment only at the start of a line or after a space: a shell's `$#` is not one), `escape_in_code` (the escape character before a quote or comment opener makes it ordinary: LaTeX's `50\%`), `raw_quotes` (quotes whose strings have no escape character: Go's backtick, a shell's single quote), `nested_comments` (a block comment may have another inside it: OCaml, Haskell, Rust), `comment_guard` (what, before a block comment's opener, makes it not one: HTML's `<!--` inside an attribute's quotes), and `symbol_start` (a name may begin with a symbol character: a Lisp's `+`). |
| `keywords`, `constants`, `types`, `builtins` | Word lists, shown as `keyword`, `constant`, `type` and `function`. `ignore_case` matches them whatever the case. |
| `definers` | Keywords that introduce a name, and the face that name gets (`{"def": "function"}`). A keyword between the two (`let rec f`) leaves the name still to come. |
| `calls`, `capital_types`, `capital_constants` | What a name is taken to be from how it is written: a function before `(`, a type when it starts with a capital, a constant when all in capitals. |
| `numbers` | Whether what starts with a digit is a number. Off in prose. |
| `decorator` | The character that begins a decorator at the start of a line. |
| `rules` | For what word lists cannot say: each a regular expression with a face for all it matches, or a face for each of its groups. Tried in order on what is not a string or comment; what one matches is not looked at again. |
| `string_rules` | A string that is something else by where it is: the key of a JSON object is a string followed by a colon. |
| `label` | The mode's name to the user where `name` will not do ("C++"). |

`ProgMode` is the parent of modes for code; `MarkupMode` of modes for prose
with marks in it (Markdown, LaTeX) and files of lines that are not a program
(a diff, a CSV file), which are highlighted and otherwise left alone as they
are typed.

**The languages.** One mode each, in `rig/modes/`, chosen by file name
and, where a file may have a `#!` line, by its interpreter:

| Module | Modes |
|---|---|
| `python.py` | Python |
| `web.py` | JavaScript (and JSX), TypeScript (and TSX), HTML, XML, CSS, SCSS, Sass and Less |
| `data.py` | JSON, YAML, TOML, INI, EditorConfig, environment files, CSV |
| `systems.py` | C, C++, Objective-C, Rust, Go, Zig, assembly, Java, Kotlin, Scala, C#, F#, Swift |
| `scripting.py` | Ruby, PHP, Perl, Lua, R, Julia, Elixir, Erlang |
| `functional.py` | Haskell, OCaml, Clojure, Emacs Lisp, Scheme, Common Lisp |
| `shells.py` | Shell (sh, bash, zsh), C shell, fish, PowerShell, Windows batch |
| `docs.py` | Markdown, reStructuredText, LaTeX, Org |
| `tools.py` | Makefile, CMake, Dockerfile, SQL, GraphQL, git's ignore and attribute lists, diffs and patches |

**Which languages have a parse tree** (ALG-6). From their Python packages:
Python, JavaScript, shell, Go, C. From grammars the editor builds for itself
when asked (`doc/GRAMMARS.md`): JSON, TOML, YAML, CSS, HTML, Rust,
TypeScript, TSX, Markdown, and Python again. Markdown's fences and
HTML's scripts and style sheets are highlighted as the languages they hold
(`doc/GRAMMARS.md`, section 9). Each only where the parser is loaded;
every one of them is highlighted from its table otherwise.

**Tree-sitter on this Python, as found on 2026-11-28** (ALG-6; free-threaded
CPython 3.15.2, macOS arm64, `tree-sitter` 0.27.0, the latest):

- **The binding still turns the GIL on.** It has wheels for CPython 3.11 to
  3.15 and none for a free-threaded build; it builds from source, and
  importing it enables the lock for the whole process (`RuntimeWarning: The
  global interpreter lock (GIL) has been enabled to load module
  'tree_sitter._binding'`). With `PYTHON_GIL=0` it loads and parses with the
  lock off, at the user's risk: the module has not declared itself safe.
- **Most grammar packages do not load as published.** Of twelve tried from
  PyPI, each built from source since none has a free-threaded wheel:

  | Grammar | Version | Result |
  |---|---|---|
  | JavaScript, Bash, Go, C | 0.25.0, 0.25.1, 0.25.0, 0.24.2 | Build, import and parse. |
  | Python, CSS, Markdown, YAML | 0.25.0, 0.25.0, 0.5.4, 0.7.2 | Build, and fail to import: the source package leaves out the grammar's external scanner, so a symbol is missing when the module is loaded. |
  | TypeScript, JSON, TOML, Rust, HTML | (latest) | Do not build: they are compiled against the limited API (`Py_LIMITED_API=0x03090000`), which the free-threaded headers reject. |

- **A grammar can be loaded without its package.** `parser.c` (and
  `scanner.c` where there is one) compiled into a shared library with the
  system's C compiler, loaded with `ctypes`, gives a pointer that
  `tree_sitter.Language` takes (as an `int`, which it says is deprecated; a
  capsule is the other way in). Tried with C. It needs the grammar's own
  sources complete, which a source package from PyPI often is not (JSON's has
  no `tree_sitter/parser.h`, and another grammar's does not fit), so the
  sources would have to come from each grammar's repository.

What follows from that:

- **When it is on is unchanged:** the option `tree_sitter` is `auto`, which
  loads the binding only where that does not turn the lock on (the lock is on
  already, or the session was started with `PYTHON_GIL=0`), `always`, or
  `never`. Whether to give up the free-threaded engine for a parse tree is
  not decided here.
- **The four that load are set up** (`grammar` on the mode and a
  `highlights.scm`): JavaScript, shell scripts (the Bash grammar), Go and C.
  With no tree they are highlighted from their tables as before. A mode
  that extends one of them and is another language (TypeScript, C++,
  Objective-C) names no grammar. From a tree they know what the table
  cannot: a regular expression from a division, the text of a
  here-document, and, by the capture `@embedded`, that what is computed
  inside a template string is code again.
- **The rest wait** on one of: their packages being fixed, free-threaded
  wheels being published, or this editor building grammars itself from
  their sources. The last is a design of its own (where the sources come
  from, pinned to what, and a C compiler on the user's machine).

**What this highlighting is not.** It works a line at a time from a table,
word lists and rules, with no grammar. So it does not know a regular
expression literal from a division, a here-document, a string within a
string's interpolation, or one language inside another (a script in HTML,
code in a Markdown fence is shown as one block). A YAML block of text is
highlighted as YAML. Where it guesses from how a name is written it can be
wrong: a capitalised variable looks like a type. These are the limits of
the method, taken for the sake of sixty languages with no parser to load.

**Commands built on this:** word motion and deletion, `forward_expression`,
`backward_expression`, `up_expression`, `expand_selection`,
`shrink_selection`, `goto_matching_bracket`, `toggle_comment`,
`start_of_definition`, `end_of_definition`, `indent_line`, the auto-pair
minor mode, and the highlight on the bracket matching the one at the cursor.

**Limits.** Word motion treats a run of Chinese or Japanese text as one word;
there is no dictionary segmentation. A language embedded in another (code in
Markdown, SQL in a string) is not handled.

**As built (Stage 6).**

- *When the tree is loaded.* The option `tree_sitter` is `auto`, `always` or
  `never`. `auto` loads the binding unless that would turn the global
  interpreter lock back on: on a free-threaded Python whose lock is off and
  was not forced off with `PYTHON_GIL=0`, it does not, and says so once in
  `*messages*`. See the risk row in section 15 for why this is the default.
  `syntax.toggle_tree_sitter` turns the tree off and on for one buffer by
  setting that buffer's value of the option, and asks before a load that
  would turn the lock back on; the status bar has an icon that runs it
  (WORKSPACE 5.7).
- *Reparsing* happens before a view works out what to send, so lines whose
  structure changed go out in the same update as the edit. The lines the
  parser reports as changed are redisplayed though their text is the same.
  The scanner does the equivalent: when an edit changes what the following
  lines are inside (a string opened or closed), it compares states forward
  until they agree again and redisplays that far.
- *A first parse* of more than 200,000 characters runs on another thread on
  a snapshot. Edits made meanwhile are recorded and applied to the tree when
  it arrives.
- *Queries shipped for Python:* `highlights.scm` and `textobjects.scm`,
  written for this editor. There is no `indents.scm`: the line being
  indented has usually not been typed yet and does not parse, so Python
  indentation is a rule in the mode, working from the scanner. A query that
  does not compile against the installed grammar is skipped, not fatal.
- *Highlighting without a tree* gives strings, comments, the mode's
  keywords and constants, numbers, the name after `def` or `class`, and
  decorators. It is cached per line, keyed on the line's text and the
  scanner's state at its start.
- *With a tree,* `enclosing` goes node by node, and a definition is the
  innermost function or class with its decorators. *Without,* a definition
  is the top-level block: from an unindented line to the next.
- *`expression_at`* is the scanner's in both cases; the tree adds nothing
  the commands need there yet.
- *Not done:* languages other than Python; a language embedded in another;
  `indents.scm`; highlighting inside f-string interpolations (they are shown
  as string).

#### Folds and symbols (ALG-38)

A function or a section can be folded away, and the functions, classes and
headings of a buffer can be listed to jump to. Both are answers of
`buf.syntax`, so that every mode has them and a parse tree only makes them
better. What the workbench does with the symbols is in `doc/WORKSPACE.md`
5.6, and the search of them is in `doc/SEARCH.md`.

**Decisions.**

| # | Decision | Reason |
|---|---|---|
| F1 | A hidden line keeps its place in the numbering. It is sent as a line with `hidden` set and no runs (4.3), and a frontend gives it no height. | Every event and request of the protocol counts buffer lines. Numbering the lines on show would put a translation in each of them, and the frontend would have to be sent the numbers that it now works out. |
| F2 | Folds belong to the buffer, as spans do. Two windows on one buffer show the same folds. | A line is built from the buffer alone (8.3). Folds for each view would need a second set of lines for each view. |
| F3 | Only closed folds are stored. The ranges that can be folded are worked out from the text when they are asked for. | A stored list of open ranges would go out of date with every edit. |
| F4 | A cursor is never on a hidden line. Closing a fold moves a cursor that is inside it to the end of the fold's first line. A cursor that arrives inside a closed fold opens it. | A cursor that cannot be seen types into text that cannot be seen. |
| F5 | Only vertical motion steps over a closed fold. Every other way of arriving in one opens it: a search, `goto_line`, a jump, a click in the outline, moving right off the end of the first line. | It is one rule, checked in one place, for commands that were written with no thought of folds. It is also what Vim does by default. |
| F6 | An edit that touches a hidden line opens the fold. | The user must see what an edit changed. Undo is an edit. |
| F7 | The outline is drawn by the frontend from an event, as the file tree and the git panel are. | It is a tree with rows to click and fold, which is a widget and not text. The terminal frontend has no sidebars, and it lists the same symbols in the search. |
| F8 | Symbols and folds have one source for each buffer, which `buf.syntax` answers from. A language server (ALG-42) will replace the symbols while it is running and leave the folds alone. | A server's symbols are better than a query's, and they arrive late and can stop. Folds must answer at once, without a round trip, on every toggle. |

**Where the folds are.** `buf.syntax.folds()` returns every range that can
be folded, in the order of their first lines, an outer range before the
ranges inside it:

```python
@dataclass(frozen=True)
class Fold:
    first: int  # the line that stays on show, from 1
    last: int  # the last line hidden; always greater than `first`
```

| Source | The ranges |
|---|---|
| A parse tree with a `folds.scm` | Each node captured as `@fold` that covers more than one line, from its first line to its last. Where the node's last line begins with a closing token of the node itself (`}`, `)`, `end`), that line stays on show, so the range ends on the line before it. A match that also captures a `@fold.end` ends its range with that node, so that an `if` folds down to its `else` and not past it. Where several matches capture one node, the earliest `@fold.end` among them is used, and it is used before the node's own end: a `try` with a `rescue` and an `after` folds down to its `rescue`. The tree is used even where part of the code did not parse: the ranges of the rest are still right, and changing to indentation and back as a line is typed would make the twists flicker. |
| No tree, or no `folds.scm` | A line followed by lines indented more deeply, down to the last of them. Blank lines inside the block are part of it, and blank lines after it are not. Also a bracket that opens on one line and closes on a later one, from the opening line to the line before the closing one. Brackets in strings and comments are not counted (the scanner's answer). |
| A mode with headings | A heading's line, down to the line before the next heading of the same level or a higher one. Trailing blank lines stay on show. |

Ranges that start on the same line are one range, the longest. A mode gives
its headings with `Mode.headings(buffer)`, a list of `(line, level, title)`,
which is empty by default. Markdown, Org, reStructuredText and LaTeX have
one. Headings are used whether or not there is a tree, and code under a
heading (a fence, say) is not folded on its own.

**Where the symbols are.** `buf.syntax.symbols()` returns the symbols in the
order of the text:

```python
@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str  # function, method, class, type, module, constant, variable, field, section, heading
    start: int  # the whole definition, as positions
    end: int
    at: int  # where the name is: where a jump goes
    parent: int | None  # the index, in the same list, of the symbol that this one is inside
```

| Source | The symbols |
|---|---|
| A parse tree with a `textobjects.scm` | Each match that captures both a unit and a `@name`. The unit's capture is the kind, the unit's node is the range, and the text of `@name` is the name. A unit that is matched twice with one name (a decorated definition and the definition inside it) is one symbol with the wider range. A `@function` whose parent is a `@class` is a `method`. A unit that its match also captures as `@clause` is one clause of a function that may have several: clauses of one name that follow one another are one symbol (Haskell, Erlang, Elixir). |
| No tree | A line of code that has one of the mode's `definers` followed by a name. The range is the fold that starts on that line, or the line alone. The kind comes from the face that the definer gives the name: `function`, or `type` for anything else. |
| A mode with headings | Each heading, with the kind `heading` and the range of its fold. |

The parent of a symbol is the nearest symbol before it whose range holds it.
The unit captures that can be symbols are `@function`, `@class`, `@type`,
`@module`, `@constant`, `@variable`, `@field` and `@section`. This list is
part of the fixed vocabulary of 5.9, so that "class" means the same in the
outline of every language.

**Closed folds.** `rig/folding.py` keeps, for each buffer, the folds that are
closed: two markers each, at the start of the first line and the end of the
last. Markers follow edits, so a closed fold stays on its text. From them it
answers, for a line, whether the line is hidden and whether it is the first
line of a closed fold. The answers are cached until the buffer or the folds
change.

**What is drawn.**

- A hidden line is sent as `[{"hidden": true}, []]` and is not built.
- The first line of a closed fold is built as usual, and then gets a run of
  virtual text at its end, ` … ` in the face `dim`, and `▸` in the gutter
  column `fold`.
- A line that starts a range that can be folded, and is open, gets `▾` in
  that column.
- Closing or opening a fold marks its lines as changed, so they are sent
  again like an edit. The count of lines does not change.
- A window has the column `fold` when the option `fold_gutter` is on (it is
  by default), the buffer's mode is for code or markup, and the buffer has
  a gutter at all: one whose `gutter_columns` is empty, as a prompt's and a
  preview's are, gets none. It is the last column on the left, next to the
  text.
- The lines that the engine fills in around the viewport (4.3) are counted
  as lines on show, so that a long closed fold in view does not leave the
  frontend without the text after it. A fold of very many lines costs one
  short entry for each line it hides.

The twists of open ranges need every range of the buffer. They are worked
out when a window first shows the buffer, and again 0.3 seconds after the
last edit. In between, they keep their lines by counting the lines that
edits add and remove above them. A buffer of more than 50,000 lines gets
twists only on its closed folds.

A large file's first parse runs on another thread (5.9), and until it ends
the tree gives no ranges. The twists and the outline wait for it, because
reading the indentation of every line meanwhile would hold up the thread
that the parse was taken off. Both are worked out when the tree arrives. A
command that is given in that time, such as `fold.toggle` or
`symbol.search`, does not wait, and goes by indentation and brackets.

**Motion.** `layout.move` and `layout.scroll` step over hidden lines in the
frontend (4.4). Where no frontend answers, the engine's own step by logical
lines skips them. Before a view is brought up to date, a closed fold with
the head of a selection on one of its hidden lines is opened (F4, F5). That
is after every command, and after anything else that moves a cursor. An
anchor on a hidden line opens nothing.

**Commands.**

| Command | Key | What it does |
|---|---|---|
| `fold.toggle` | `C-c f f` | Closes the innermost open range that holds the cursor's line, or opens the closed fold that the cursor is on. |
| `fold.close_all` | `C-c f c` | Closes every range, the ranges inside others too. |
| `fold.open_all` | `C-c f o` | Opens every closed fold. |
| `fold.close_to_level` | `C-c f l` | With the prefix argument N (1 without one), closes every range that is N deep or deeper, and opens the ranges above that. `C-u 2 C-c f l` leaves each class open and its methods closed. |
| `mouse.gutter` | `<gutter-mouse-1>` | In the column `fold`, toggles the range that starts on the line that was pressed. |
| `symbol.search` | `M-g i`, `s-O` | Opens the search of everything narrowed to the buffer's symbols (`doc/SEARCH.md`). |

`<gutter-mouse-1>` was the debugger's alone. `mouse.gutter` looks at the
column that was pressed: `fold` toggles a fold, and any other column sets or
removes a breakpoint as before (`debug.toggle_breakpoint_at_mouse`).

**The session.** `session.json` keeps, for each project, the closed folds of
its files: `"folds": {path: [[first, last, text], ...]}`, where `text` is the
first line's text. A fold is closed again at startup only if its first line
still has that text and its last line is still in the file. Folds are not
kept for a buffer without a file.

**A language server.** The client of ALG-42 (LSP.md) does not ask for
symbols yet. When it does, a running server's
`textDocument/documentSymbol` replaces the answer of `symbols()` for its
buffer, through `buffer.locals["symbols"]`, which `rig/outline.py` asks
first. The kinds are mapped onto the ten above. Folds stay with the tree and
the indentation (F8).

**Limits.**

- A command that works on whole lines (`move_line_down`, `duplicate_line`,
  `sort_lines`) treats the first line of a closed fold as one line. It does
  not carry the hidden lines with it.
- Text that is copied from a selection across a closed fold includes the
  hidden lines.
- A fold is not part of undo: undoing an edit does not close a fold that the
  edit opened.
- Symbols and folds of a language inside another (a script in HTML, a fence
  in Markdown) are not listed.

**Stages.** Each ends in something that runs and is committed.

1. `folds()` and `symbols()`: the fallback, the headings, the queries for
   Python.
2. Folding in the engine: the closed folds, hidden lines in `lines`, the
   commands, motion, opening on a jump and on an edit, the session, the
   terminal frontend.
3. Folding in the Electron frontend: hidden lines, the twist, `layout.move`.
4. The symbols in the search, and `symbol.search`.
5. The outline in the options sidebar.
6. `textobjects.scm` with names and `folds.scm` for the other pinned
   grammars.

**As built (stages 1 to 5).**

- *Where things are.* `rig/syntax/outline.py` works out the folds and the
  symbols, and `BufferSyntax.folds` and `symbols` keep the answer until the
  text, the mode or the tree changes. `rig/modes/headings.py` reads the
  headings of Markdown, Org, reStructuredText and LaTeX from their lines.
  `rig/folding.py` keeps the closed folds and decorates lines;
  `rig/std/folding.py` has the commands. `View._lines`, `View._fill` and
  `View.info` in `rig/window.py` send hidden lines, count the margin in
  lines on show, and add the column. In the Electron frontend `folds.ts`
  has the counting of lines on show, and `heights.ts`, `view.ts` and
  `geometry.ts` use it. The terminal frontend gives a hidden line no rows
  (`monolayout.py`).
- *A fold is opened by an edit that reaches one of its hidden lines*, where
  a line is counted as it was numbered before the edit. Typing on the first
  line leaves the fold closed. Joining the first line to the next opens it.
- *The cursor is checked by a display preparer* of the buffer, which runs
  before each view of it is brought up to date, and not by a hook after
  commands. A cursor moved by a timer or by another frame is checked too.
- *The twists of open ranges are worked out only for a buffer that a window
  with the column shows.* A view with no gutter does not ask for them.
- *Headings come from the lines in both cases.* A Markdown buffer with a
  parse tree still takes its headings from `headings.markdown`, which
  passes over fences and front matter. It does not read a heading inside a
  quotation or a list item.
- *Symbols without a tree need the mode's `definers`.* C has only `struct`,
  `union` and `enum` there, so a C function is a symbol only with a tree.
- *Cost.* `rig.tools.bench --keys 2000 --check` passes. A key in a
  10,000-line Python buffer takes about 0.05 ms more than before (0.48 ms
  against 0.43 ms at the median), which is the fold column's lookup for
  each line that is built and the timer that is set again at each edit.
- *Verification.* `tests/test_outline.py` (21 tests): the fallback's folds
  and symbols for indented and bracketed text, and the four kinds of
  heading. `tests/test_folding.py` (25 tests): the closed folds through
  edits, and against a running engine the `lines` that a frontend is sent,
  motion over a fold, `goto_line` and a search that open one, the levels,
  the press on a twist, and a fold of 600 lines with the text after it
  held. `tests/test_session.py` has one test of the folds that are kept.
  `tests/test_tree_languages.py` has one test of Python's two queries.
  `frontend/test/folds.test.ts` (7 tests): heights and counting with hidden
  lines. The smoke test has five checks of folding in a real window.
- *Stage 6: the other grammars.* Every grammar that a mode names has a
  `folds.scm`, and all but HTML and XML have a `textobjects.scm` with
  names: the 42 pinned grammars that are not a document's (Markdown,
  reStructuredText and LaTeX take their headings from the mode), and
  JavaScript, shell, Go and C from their packages. HTML and XML have
  nothing that an outline would name, and fold at their elements. Each
  query was written against the grammar built from its pin, with a sample
  that parses without an error, and `tests/test_tree_languages.py` has one
  test for each: the sample, and every fold and symbol that the two
  queries give for it (47 tests with Python's and one of Elixir's clauses).
- *What the queries capture.* In a language with braces, the brace-delimited
  nodes fold, and the rule for a closing token leaves the `}` line on show.
  In a language that ends a block with a word, the statements fold, with
  `@fold.end` where an `else` or a `rescue` follows. In a data language the
  named sections are symbols of the kind `section`: a TOML table, a
  Makefile rule, a CSS rule set, a JSON or YAML key whose value is a
  mapping or a sequence. The Lisps and Elixir tell a definition by the
  word at its head, with `#any-of?` or `#match?`, because there a
  definition is a call like any other.
- *Limits of the queries*, each from its grammar:
  - A shell or fish `if` has no node for its body. Its query lists the
    kinds of statement that can end a body, so an `if` that ends with a
    kind of statement that is not listed does not fold.
  - Assembly has no node for a routine: a routine is its label's line, and
    only block comments fold. A Dockerfile stage is its `FROM` line.
  - An HTML `<script>` or `<style>`, and an XML element that holds only
    text, hide their end tags when folded. So do a multi-line TOML string
    and an SQL `CASE`, whose closing words are named nodes.
  - A C or C++ function is found through its declarator, so the forms
    that the queries list are the ones found: a function that returns a
    value, a pointer, a pointer to a pointer, and in C++ a reference. One
    that returns a pointer to a function is not listed.
  - A class in Objective-C is listed twice, for its `@interface` and its
    `@implementation`. A Go method is listed beside its type, not under it.
  - A function of a Zig `struct` is a `function` under a `type`, and not a
    `method`: a method is a function whose parent is a `class`.
  - Every JSON key that holds an object or an array is a section, so the
    outline of a large JSON file is long.
  - `textobjects.scm` also answers `start_of_definition`, `end_of_definition`
    and `select_definition`, which now go by the tree's functions and
    classes in these languages where they went by unindented lines.

## 6. Options

Typed, documented, optionally buffer-local settings, replacing Emacs's
`defcustom` plus buffer-local variables.

```python
fill_column = Option("fill_column", int, 80, "Column beyond which lines wrap.")
tab_width = Option(
    "tab_width", int, 8, "Width of a tab stop.", validate=lambda n: n > 0, project=True
)  # may be set by a project file

buf.options.fill_column  # lookup: buffer -> project -> major mode default -> global
buf.options.fill_column = 100  # sets the buffer-local value
ed.options.fill_column = 72  # sets the global value
```

The project layer holds values from the nearest `.rig/settings.toml`
above the buffer's file, and only for options declared with `project=True`
(D31). EXTENSIONS.md section 8.1 has the file format and the rule for which
options may opt in. `ed.projects.of(buffer)` is the project a buffer is in,
and `ed.projects.reload()` reads the files again.

Options are registered by name, so re-evaluating the definition updates the
doc and default without discarding values already set. Each option has an
`on_change` hook. A `describe_option` command lists value, origin and doc.

A value assigned to an option that has not been declared yet is held as
pending and validated when the declaration arrives. This lets an init file
configure an extension that loads lazily (EXTENSIONS.md 6.2).

## 7. Commands, keymaps, modes, hooks

### 7.1 Commands

```python
@command
async def find_file(path: Annotated[Path, Ask.file("Find file: ")]) -> None:
    """Visit PATH in a buffer."""
    buf = await ed.buffers.visit(path)
    ed.window.show(buf)


@command
def forward_word(sel: Selection, n: Annotated[int, Prefix(default=1)]) -> None:
    """Move forward N words."""
    sel.forward_word(n)


@command
def self_insert(sel: Selection, text: Annotated[str, KeyText]) -> None:
    """Insert the character that was typed."""
    sel.replace(text)


@command(background=True)
async def grep(pattern: Annotated[str, Ask.string("Grep for: ")]) -> None:
    """Search the project for PATTERN; results arrive in a buffer."""
    ...
```

- `@command` registers a `Command` record (name, function, doc, parameter
  specs) in `ed.commands`, a flat dictionary. The default name is the
  function name; packages are expected to use a dotted prefix. Registering an
  existing name replaces the function in the record.
- **Every invocation is an asyncio task.** `async def` is the normal form. A
  plain `def` is accepted for commands that never wait, which is most motion
  and editing; it runs inside the task without yielding.
- **Arguments.** Called from Python, arguments are passed normally. Called
  from a key, each parameter that was not supplied is resolved from its
  annotation: `Prefix` and `RawPrefix` from the prefix argument (7.6), `Ask.*` by
  prompting in a minibuffer (7.5), `KeyText` from the key that invoked the command.
- **Once per selection.** A command that declares a `Selection` parameter is
  called once for each selection in the window, in buffer order, and the
  whole pass is one invocation: one undo group, one lane turn. Other
  arguments are resolved once and shared. This is how a command written for
  one cursor works with many. A command without a `Selection` parameter
  runs once and may use `ed.window.selections` as a whole, which is what
  commands such as `add_cursor_below` and `select_all_matches` do.
- **The command lane.** Foreground commands hold the lane one at a time, in
  the order their keys arrived. Keys typed while a command is running are
  queued and resolved against the keymaps when their turn comes. Redisplay,
  timers, process output and background tasks keep running throughout, so
  the editor stays live while a foreground command waits on I/O.
- **Waiting for the user releases the lane.** `await ed.minibuffer.read(...)`
  and `await ed.read_key()` give up the lane, so the keys that answer the
  prompt can run their own commands. When the answer arrives the waiting
  command takes the lane back ahead of any key typed after the answer, so
  `<return>` followed quickly by more keys still applies them in the order
  typed. Nested prompts stack naturally.
- **Background commands.** With `background=True` a command never holds the
  lane. It appears in `ed.tasks` with a name and optional progress, is shown
  in the modeline, and is cancelled individually. Any command can also detach
  part of its work with `ed.start_task(coro, name=...)`.
- **Context.** `ed.view`, `ed.window` and `ed.buffer` are pinned when the
  command starts, so a command keeps its own even if the user focuses
  something else while it waits. Section 7.7 gives the rules for code that
  is not a command. Tests can construct a separate `Editor` and make it
  current with a context manager.
- **Undo.** Every change is tagged with the invocation that made it. An undo
  group is one invocation's changes to one buffer, whatever else interleaved.

Rules for code that awaits:

- Text mutation never awaits (D2), so the edits between two `await`s are
  atomic.
- Across an `await` anything may have changed. Hold a `Marker`, not an
  integer position, and use `buf.changed_since(tick)` to detect edits.

### 7.2 Keymaps

A `Keymap` is a trie from key to either a command name or another keymap.

```python
global_map.bind("C-x C-f", "files.find")
python_mode.keymap.bind("C-c C-c", "python.eval_buffer")
```

Bindings store names, not functions, so a redefined command needs no
rebinding and `describe_key` can report the name. Lookup order for a key
sequence, first match wins:

1. a transient map installed by the running command (e.g. incremental search),
   then the map of a list that is shown at the cursor (`Frame.show_popup`,
   TYPING.md 4.3);
2. the `keymap` property of the highest-priority span at the primary cursor;
3. minor mode maps, most recently enabled first;
4. the buffer's local map;
5. the major mode's map, then its parent modes' maps;
6. the global map.

While a prefix is pending the engine keeps the partial sequence, shows it as a
`keys` message after a short delay, and cancels on `C-g`. The global map binds
printable keys to `self_insert` through a default binding.

A mouse key is looked up in the keymaps of the view that the mouse is over,
which need not be the focused view: steps 2 to 5 are then that view's.

A keymap may also name a command for every key that it does not bind
(`catch_all`). Mouse keys and keys held with Super are not included. The
maps after such a keymap are not consulted for the keys that it takes. The
mode of a terminal uses this to send every key to its program
(`doc/TERMINAL.md` 4.3).

### 7.3 Modes

```python
class PythonMode(ProgMode):
    """Major mode for Python source."""

    name = "python"
    patterns = ["*.py", "*.pyi"]
    keymap = Keymap()
    defaults = {"tab_width": 4, "indent_with_tabs": False}
    syntax = replace(ProgMode.syntax, line_comment="#")  # see 5.9
    grammar = "python"  # optional tree-sitter grammar

    def enable(self, buf: Buffer) -> None: ...
    def disable(self, buf: Buffer) -> None: ...
```

A mode is a class; each buffer gets its own instance, which is where
per-buffer mode state lives. Derived modes are subclasses, and keymaps and
defaults are inherited along the class hierarchy. Minor modes are the same
thing with `minor = True`, may be global or per buffer, and each gets a
generated toggle command. Modes are registered by `name`; the major mode for
a file is chosen from `patterns`, then from the interpreter line.

**As built.** `rig.modes` is a package: `Mode`, `FundamentalMode`,
`TextMode`, `ProgMode`, and `modes/python.py`. Every named mode gets a
command, `NAME_mode`: a major mode's selects it for the buffer, a minor
mode's toggles it. Modes the editor sets itself (minibuffer, help,
traceback, REPL, debug) set `interactive = False` and get none. A minor mode
with `scope = "global"` is on or off for the whole editor. A mode may define
`indent_for(buffer, line)`, and `note()`, a few characters about its
buffer that a modeline shows after a minor mode's name ("conflict:2").
The mode registry survives re-evaluation of its module, and lookups
resolve to the class that live patching kept (9.3): both were found by
Gate D.

### 7.4 Hooks

```python
after_save = Hook("after_save", "Run after a buffer is written to its file.")


@after_save.add
def _refresh_git_status(buf: Buffer) -> None: ...


after_save.add(fn, buffer=buf)  # buffer-local
after_save.run(buf)
```

A hook is a named, documented list with a global part and a per-buffer part.
Adding is idempotent, keyed on the function's module and qualified name, so
re-evaluating a file does not add duplicates and the new definition replaces
the old. Functions that raise are reported through the error wrapper and the
remaining functions still run. `before_change` and `after_change` functions
must be synchronous, because they run inside the mutation. Functions on
other hooks may be coroutines and are awaited in order.

Standard hooks in the core: `before_change`, `after_change`, `pre_command`,
`post_command`, `before_save`, `after_save`, `buffer_created`,
`buffer_killed`, `mode_enabled`, `window_changed`, `ui_attached`.

**Ownership.** Every registry in this section (commands, options, hooks,
keymaps, modes) and the others in the engine (timers, tasks, faces,
placement entries, menu items) records the module that made each
registration (D30), and can list and remove registrations by module. Live
re-evaluation uses it to drop what a module no longer defines; the extension
system uses it to disable and reload (EXTENSIONS.md section 5).

### 7.5 Minibuffers

A minibuffer is any text input that is not a document buffer (D24): the
prompt for a file name, a search field, a commit message box, a rename field
at the cursor, the input line of a REPL. It functions exactly as a buffer:
the same editing commands, selections and multiple cursors, keymaps, modes,
undo, syntax and completion. It differs only in where it is displayed, and in
having no file and no entry in the buffer list.

**Views.** A *view* is a buffer together with a selection set, a jump list
and a viewport. A window is a view placed in the window tree. A minibuffer is
a view placed somewhere else. Everything that works on a view (commands, the
protocol's `lines` and `selections` events, the `layout.*` requests) works on
both without knowing which it has.

```python
class Minibuffer:
    buffer: Buffer  # private; not in ed.buffers
    view: View
    label: str
    multiline: bool
    min_lines: int
    max_lines: int
    width: int | None  # the most columns of an embedded field of several lines
    info: tuple[str, str]  # a row under what is typed in such a field: left, right
    placeholder: str
    masked: bool  # for passwords
    switches: list[Switch]  # what is on or off here, shown by the frontend
    completer: Completer | None
    history: str | None  # name of a history list
    text: str  # the current contents

    def submit(self) -> None: ...
    def cancel(self) -> None: ...
    async def result(self) -> str: ...  # the next submitted text; raises Cancelled

    on_submit: Hook
    on_change: Hook
```

**Where it is shown.**

| Host | How | Use |
|---|---|---|
| The frame's prompt area | `ed.frame.prompt(mb)` | Questions asked by commands. The frontend decides what a prompt area looks like: a strip at the bottom, a centred palette. Prompts stack; the newest has focus. |
| Inline in a buffer | `view.embed(mb, pos)` | A field that is part of a buffer's content and moves with its text: a search box at the top of a results buffer, an input cell. Implemented as a span whose `display` is the minibuffer. |
| A named place | `ed.frame.place(mb, name)` | Any other part of the UI the frontend offers. A frontend lists its place names in the `ui.attach` options; an unknown name falls back to the prompt area. |

**Single-line and multi-line.** In a single-line minibuffer a newline can
never be inserted (pasted newlines become spaces) and `<return>` submits. In
a multi-line one `<return>` inserts a newline and `C-<return>` submits; it
grows from `min_lines` to `max_lines` and then scrolls. A line counts for
as many rows as it is wrapped into, and the row that holds the cursor is kept
in view whenever the text or the cursor changes. These are bindings in
the minibuffer's mode, so they can be changed.

**One-shot and persistent.** A prompt is removed when it is submitted or
cancelled. A minibuffer placed inline or in a named place normally stays, and
`on_submit` runs each time.

**The common case.**

```python
path = await ed.minibuffer.read("Find file: ", completer=files, history="files")
```

`ed.minibuffer.read` creates a minibuffer, shows it in the prompt area,
focuses it, awaits `result()`, removes it and restores focus. The `Ask.*`
parameter annotations (7.1) call it. It takes `initial`, `multiline` and
`masked` as well.

**Focus.** A frame has one focused view, and keys go to it. `ed.view` is the
focused view: a window, a panel tab or a minibuffer. `ed.window` is always a
window of the main area: the focused one, or, when a panel or minibuffer has
focus, the one that had it most recently. A command run from a prompt or from
a help panel can therefore act on the window it was invoked from. Key lookup (7.2) is unchanged: a
minibuffer's buffer has a major mode, `MinibufferMode`, which binds submit,
cancel, history and completion.

**Completion.** A completer supplies candidates asynchronously:

```python
class Completer(Protocol):
    async def candidates(self, text: str, pos: int) -> list[Candidate]: ...
```

It is called after each change, and a call still running when the next change
arrives is cancelled. Candidates are shown with `popup_show` anchored to the
minibuffer, and commands move through and accept them. How candidates are
matched (prefix, substring, fuzzy) is the completer's business; a helper
provides the usual filters. The same mechanism serves completion in ordinary
buffers.

**History.** `history="files"` names a list kept by the engine. Submitted
text is appended, and `history_previous` and `history_next` walk it. The
searches are among these lists (`search`, `replace`).

The lists last across a restart (ALG-41, `rig/history.py`). They are written
to `history.json` in the data directory by the pattern of `session.json`:
looked at every few seconds, written whole when they have changed, taken on
the owner thread and written in a worker thread, and written once more when
the engine stops. The file is read at startup, after the user's code. Each
list holds at most `history_limit` entries (200), and the oldest are dropped
first. A prompt that hides what is typed (`masked`) keeps no history, so no
password reaches the file. The `history_persist` option turns the writing
and the reading off. Two engines that run at once do not merge their lists:
the one that stops last writes the file.

**Messages.** There is no echo area. `ed.message(text, kind="info")` appends
to `*messages*` and sends a `message` event to the frame concerned.

### 7.6 Prefix arguments, repeating and keyboard macros

A prefix argument is typed before a command and modifies it (D25): `C-u 8`
then a motion key moves eight times; a bare `C-u` often selects a variant of
the command.

```python
@dataclass(frozen=True)
class PrefixArg:
    value: int  # 4 per bare universal argument (4, 16, ...), -1 for a bare minus
    explicit: bool  # digits were typed
    universal: int  # how many bare universal arguments were typed
```

- **Declaring.** `Annotated[int, Prefix(default=1)]` receives `value`, or the
  default when no prefix was typed. `Annotated[PrefixArg | None, RawPrefix]`
  receives the whole record, for commands that treat `C-u` differently from
  `4`. A command that declares neither ignores the prefix.
- **Entering.** `universal_argument` (`C-u`), `digit_argument` (`M-0` to
  `M-9`) and `negative_argument` (`M--`) are ordinary commands registered
  with `@command(prefix=True)`. Each updates the frame's pending prefix and
  installs a transient keymap for the next key, in which digits, `-` and
  `C-u` continue the argument.
- **Consuming.** The dispatcher captures the pending prefix when a command
  starts and clears it after any command not marked `prefix=True`, after
  `C-g`, and after an unbound key. The pending prefix is shown as a `keys`
  message, e.g. `C-u 4-`.
- **Scope.** The pending prefix belongs to the frame. With several
  selections it is resolved once and shared by every per-selection call.
- **From code.** Calling a command from Python or through `engine.call`
  passes the argument explicitly; no prefix state is involved.

#### What the dispatcher records

The dispatcher keeps a record of each command that input started: a key, typed
or pasted text, or a call from a frontend. The record is a *step*: the
command's name and the arguments that it ran with.

```python
@dataclass(frozen=True)
class Step:
    name: str  # the command
    args: dict[str, Any]  # its arguments, by parameter name
    extend: bool = False  # a shifted motion key started it


@dataclass(frozen=True)
class Key:
    key: str  # a key that answered `ed.read_key()`
```

- The arguments of a step are the ones that were passed, the answers to its
  `Ask.*` parameters, and the text or the name of its key. A `Prefix` or
  `RawPrefix` value is kept only when a prefix argument was typed.
- A prefix command (`@command(prefix=True)`) has no step of its own. What it
  did is in the arguments of the command that follows it.
- A command that another command calls has no step either. The step of the
  outer command covers it.
- `frame.last_command` is unchanged: the name and the passed arguments of the
  last command that finished. `recenter`, `indent_line` and the yank commands
  go on reading it.

Two parameter annotations exist so that more answers are arguments.
`Ask.char(prompt)` waits for one key and gives its character, which is how a
register is named. `Ask.choice` accepts a function in place of a list, which
is called when the question is asked: the names of the bookmarks are not
known when the command is defined.

A question whose answers are letters, such as `(y or n)`, takes the letter
with no Return. `ed.minibuffer.read(label, keys="yn")` answers the prompt as
soon as its text is one of KEYS, in either case. `rig.std.files.choice`, which
asks the questions of the form `(y yes, n no)`, does so for every letter and
digit: one with no answer is the answer that does nothing.

#### Repeating a command

`repeat` (`C-x z`) runs the last command again with the same arguments.
Pressing `z` straight afterwards repeats once more.

- The frame keeps the steps to repeat in `frame.repeatable`. They are replaced
  when a command that input started finishes, so a command that asked a
  question is repeated with its answer and does not ask again.
- A run of typed characters is one entry, by the rule that makes it one undo
  step (7.1): each character of the run adds its step to the entry.
- A prefix argument given to `repeat` replaces the earlier one. It is put in
  the `Prefix` and `RawPrefix` parameters of the command, whether or not the
  command had a prefix the first time. For a run of typed characters, the
  prefix is the number of times that the run is typed again.
- A question that the command asks in its body, with `ed.minibuffer.read` or
  `ed.read_key`, is asked again. Only the answers to parameters are kept.
- `repeat` does not become the entry, so repeating twice repeats the same
  command twice. A prefix argument given to `repeat` stays in the entry for
  the next time. One use of `repeat` is one undo step.

#### Keyboard macros

A macro is a list of steps. The other choice was to record the keys that were
typed, as Emacs and Vim do, and it was rejected for three reasons.

- Keys depend on the keymaps at the time of the replay. A macro that was
  recorded in a Python buffer would do something else in a buffer with another
  mode, and would break when a key is bound again.
- Keys that are replayed at once reach a prompt before its list of candidates
  is ready. Candidates arrive asynchronously (7.5), and `<return>` in a prompt
  that completes takes the highlighted one, so the replay would depend on
  timing.
- Steps can be written out as Python that a person can read and change.

The cost of steps is that an answer must be an argument. That is already so
for `Ask.*` parameters, which is most prompts. The rest are handled by
recording what answered them:

- While a recorded command waits for an answer to an `Ask.*` parameter, the
  commands and keys that produce the answer are not recorded. The answer is.
- While a recorded command waits in its body, as an incremental search or
  `replace` does, the commands that run meanwhile are recorded as steps after
  it. So are the keys that `ed.read_key()` receives. The replay starts the
  command, and when it waits, runs the next steps, which answer it.

`macro.start` (`<f3>`, `C-x (`) begins recording in its frame, and `macro.end`
(`C-x )`) ends it. The steps become the *last macro*. An empty recording
leaves the last macro as it was. `<f4>` is `macro.end_or_run`: it ends a
recording, and otherwise runs the last macro. Commands that a mouse button or
a drop started are not recorded, because they act where the pointer was.

`macro.run` (`C-x e`) runs the last macro. A prefix argument runs it that many
times, and a prefix argument of zero runs it as `macro.run_to_end` does.
`macro.run_to_end` runs it again and again, and stops when a command fails,
when the cursor is at the end of the buffer after a run, or when a run changed
neither the text nor the selections.

**The replay.** `macro.run` is one foreground command, and it holds the lane
until the macro is over, so keys typed meanwhile wait for it. It runs each
step as a task of its own. It goes on to the next step when every task it
started has finished or is waiting for the user (`Dispatcher.wait`), and no
prompt is still collecting candidates. A step that is waiting when the macro
ends is cancelled, as `C-g` would cancel it. A background command is started
and not waited for, as when it was typed.

**Undo.** Every change of one run has the same invocation (5.5), so one run is
one undo step in each buffer it changed. Three runs are three steps.

**Several cursors.** A step records the command and not the selections. A
command that runs once per selection (7.1) is one step however many cursors
there were, and the replay runs it for every cursor that there is then. A
macro recorded with one cursor therefore works at each of five, and a macro
recorded with five works with one. Commands that add or drop cursors are steps
like any other. A command that acts on the primary selection only, such as a
search, does that in a replay as well.

**Failure.** A step fails when its command raises an error, is cancelled, or
is not defined any more. An incremental search that is accepted with no
match, or with one that it went round the end of the buffer to reach, also
fails a replay, though it does not when typed. Without that, a macro that
searches would never reach an end. The run stops there, the
steps after it are not run, and `macro.run` reports the command and the
reason. What the earlier steps changed stays, and one undo takes it back.

**`C-g`.** While a macro runs, `C-g` cancels `macro.run` as it cancels any
foreground command, and with it the step that is running. While a macro is
recorded, `C-g` cancels the innermost thing. If a command is running or a
prompt is open, that is what is cancelled, and it is taken out of the
recording with the steps that were recorded after it started. Otherwise
`keyboard_quit` stops selecting or drops the extra cursors, as it does
anywhere, and that is recorded. With none of that to do, it abandons the
recording, and the last macro stays as it was.

**An error while recording.** The command that failed is taken out of the
recording in the same way, and recording goes on. A mistyped search does not
have to be recorded again from the start. Emacs ends the definition here.

**The debugger.** A pause (10.2) stops the main loop, and the debug loop has a
dispatcher of its own that never records. Keys typed during a pause are
therefore not in the macro, and recording goes on when the program continues.
A macro that is running is stopped with everything else on the main loop, and
continues with the command that paused. `debug.abort` fails that step.
Starting a recording or running a macro from the debug loop is refused.

**Naming, binding and saving.** `macro.name` makes the last macro a command
with the name given, which then takes a prefix argument as `macro.run` does.
`macro.bind` binds that command to a key sequence in the global map, and
refuses a sequence that is bound already. `macro.save` appends the macro to
the init file (EXTENSIONS 3.3) as Python:

```python
from rig import macros

macros.define(
    "fix_import",
    [
        macros.Step("start_of_line"),
        macros.Step("search_forward"),
        macros.Step("insert_text", {"text": "import"}),
        macros.Step("minibuffer.submit"),
        macros.Step("goto_line", {"line": 3}),
    ],
    key="C-c x",
)
```

`macro.save` replaces what it wrote for the same name before. It refuses
while a buffer that visits the init file has unsaved changes, because saving
that buffer afterwards would overwrite the macro. `macros.define` is what
`macro.name` calls, and the key belongs to the same module as the command, so
both go when the definition is taken out of the file. An argument that has no Python
literal (anything but text, numbers, paths, a `PrefixArg`, and lists and
dictionaries of those) cannot be written, and `macro.save` says which step
holds it.

**Limits.** A step that chooses from a list by position (the kill ring's
chooser, search everything) replays the keys and not the choice, and the list
may be in another order by then. A search of a text so large that it is
searched in a thread (SEARCH 10.2) may be accepted before its answer arrives.
A macro that runs itself is stopped at twenty levels.

#### Registers

A register is a place with a one-character name that holds text or a
position. Registers are the editor's (`ed.registers`) and last until it exits.

| Command | Key | Does |
|---|---|---|
| `register.copy` | `C-x r s` | Copies the selections to a register: a piece for each, as a kill ring entry has (KILLRING 3). |
| `register.insert` | `C-x r i` | Inserts a register's text at every cursor, spread as a yank spreads an entry. |
| `register.save_position` | `C-x r <space>` | Saves the primary cursor's position. |
| `register.jump` | `C-x r j` | Goes to a saved position, leaving a jump-list entry behind. |
| `register.choose` | `C-x r r` | Lists the registers with their contents, in the kill ring's chooser (KILLRING 7). `<return>` inserts or jumps, and `C-d` empties the register. |

Each command asks for the register with `Ask.char`, so the name is an
argument and a macro or `repeat` does not ask again. A position is a marker
(5.3), so it moves with the text. If its buffer has been killed and visited a
file, the jump visits the file again and goes to where the marker last was.

#### Bookmarks

A bookmark is a named position in a file, and it lasts across restarts.

- `bookmark.set` (`C-x r m`), `bookmark.jump` (`C-x r b`) and
  `bookmark.delete` are the commands. A buffer with no file cannot have one.
- Bookmarks are kept in `bookmarks.json` in the data directory, which is
  replaced whole on each change as `apropos.json` is. A change holds a lock
  on the file while it reads it again, changes what it read and writes it, so
  two instances that change it at once both keep their bookmarks.
- **A bookmark stores text near the position**: up to 40 characters before it
  and 40 after it, with the offset and the line. A jump goes to the stored
  offset if that text is still around it. Otherwise it looks for the text
  after the position, then for the text before it, and takes the occurrence
  nearest the stored offset. If neither is found, it goes to the stored line
  and says that the text has changed. A bookmark therefore keeps its place
  when lines are added above it, in this instance or by another program,
  without a marker in a buffer that may not be open.
- `apropos.search` finds bookmarks as the kind `bookmark` (SEARCH 3), and
  choosing one jumps to it.

#### Where things are

`rig/macros.py` has the steps, the recorder, the player and the Python for a
macro. The dispatcher makes the steps and has `Dispatcher.repeat`.
`rig/registers.py` and `rig/bookmarks.py` are the two stores. The commands are
in `rig/std/macros.py`, `rig/std/registers.py` and `rig/std/bookmarks.py`.

### 7.7 Context outside a command

`ed.frame`, `ed.view`, `ed.window` and `ed.buffer` must mean something in
code that no key started (D27).

| Code running as | `ed.frame` | `ed.view`, `ed.window`, `ed.buffer` |
|---|---|---|
| A command | The frame its key came from | Pinned when the command starts |
| A hook function called during a command | The command's | The command's |
| A timer or task started by a command | The command's frame, inherited | Looked up from the frame each time they are read |
| Code with no originating frame: the init file, timers and processes it starts, `engine.eval` from a script | The most recently focused attached frame, or `None` | Looked up likewise; `NoFrame` is raised if there is no frame |

- **Looked up** means the frame's focused view at that moment, and that
  view's buffer. A background task that reads `ed.buffer` twice may get two
  different buffers; one that cares takes the buffer as a value before it
  starts.
- **A deleted frame.** If the inherited frame no longer exists, the last row
  applies.
- **With no frame**, `ed.message` writes only to `*messages*`, and anything
  that needs the user, such as `ed.minibuffer.read`, raises `NoFrame`. A
  frame that is merely detached still counts, and its prompts wait (4.6).
- **Hooks about a buffer receive it.** `after_change`, `after_save` and the
  like are passed the buffer and should not consult `ed.buffer`, since the
  change may come from a task in another frame.
- **Acting on a particular view.** `with ed.using(view):` pins the context
  for a block, for code that was handed a view and wants commands it calls
  to act there.

Mechanically these are context variables. Starting a task or timer copies
the frame and drops the pins.

### 7.8 The small text commands

These are the commands that Emacs, Vim and VS Code all bind by default
(ALG-34). The pure parts are in `rig/text/transform.py`, the commands on
lines are in `rig/std/lines.py`, and the others are in `rig/std/editing.py`
and `rig/std/movement.py`.

| Command | Keys | What it does |
|---|---|---|
| `join_lines` | `M-^` | Joins the cursor's line to the next one, or all the lines of a selection. One space is left at each join, and none after an opening bracket or before a closing one. |
| `move_line_up`, `move_line_down` | `M-S-<up>`, `M-S-<down>` | Moves the cursor's line, or every line that a selection touches, past the line above or below. |
| `duplicate_line` | `s-D`, `C-c d` | Copies the cursor's line, or the lines that a selection touches, below itself. The cursors go to the copy. A prefix argument gives the number of copies. |
| `upcase`, `downcase`, `capitalize` | `M-u`, `M-l`, `M-c` | Changes the selection, which stays selected. With nothing selected it changes the text from the cursor to the end of the word, and moves the cursor there. |
| `sort_lines` | none | Sorts the lines that each selection touches. A prefix argument reverses the order. |
| `sort_lines_ignoring_case`, `sort_lines_by_number`, `sort_lines_unique` | none | The same, comparing without case, comparing the first number on each line, or removing lines that are repeated. |
| `fill_paragraph` | `M-q` | Reflows the paragraph at the cursor, or each paragraph in the selection, to `fill_column`. |
| `delete_trailing_whitespace` | none | Removes spaces and tabs at the ends of the lines of each selection, or of the buffer when nothing is selected. |
| `transpose_words`, `transpose_expressions`, `transpose_lines` | `M-t`, `C-M-t`, `C-x C-t` | Swaps the unit before the cursor with the one after it, and leaves the cursor after both. |
| `scroll_line_down`, `scroll_line_up` | `C-<down>`, `C-<up>` | Scrolls by one visual row. Down is towards the end of the buffer, as in `page_down`. |
| `recenter` | `C-l` | Puts the cursor's line at the middle of the view, then at the top, then at the bottom, on repeated presses. |

**Decisions.**

- **The keys are those of Emacs where Emacs has one.** `M-<up>` and
  `M-<down>` stay with `expand_selection` and `shrink_selection`, so no key
  that exists changes its meaning. The lines are moved with `M-S-<up>` and
  `M-S-<down>`, which are the keys in the JetBrains editors. A shifted key
  that has a binding of its own does not extend the selection (5.7).
- **Commands on lines act once on each line.** A command that takes
  `sel: Selection` runs once for each selection (5.7), so two cursors on one
  line would move or copy that line twice. The commands in `rig/std/lines.py`
  take no selection. They collect the lines of all the selections first,
  merge the blocks that share a line, and then edit from the bottom up.
- **A selection that ends at the start of a line does not touch that line,**
  as in `toggle_comment`.
- **The transposing commands find their pairs first.** Run once for each
  selection, two cursors in one word would swap the same pair twice and put
  it back. The cursors that give the same pair share it, and a pair that
  overlaps one already taken is left alone. `transpose_lines` swaps each
  line once, from the top, so cursors on lines next to one another carry the
  line above past both.
- **`duplicate_line` does not use the kill ring.** The text is in the buffer
  twice afterwards, and that is enough.
- **`fill_paragraph` handles plain paragraphs and line comments at first.**
  A paragraph is a run of lines with no blank line in it. The first line
  keeps its indentation, and the other lines take the indentation of the
  second line. In a `ProgMode` buffer only a comment is reflowed: a run of
  lines that hold nothing but a line comment, with the same indentation and
  the same marker. The marker and the indentation are kept on every line,
  and a comment line with no text ends a paragraph. Markdown lists and
  quotations, block comments and comments after code are not handled yet:
  in a Markdown list, `fill_paragraph` joins the items.
- **Sorting by number compares exact decimal numbers,** not floats, which
  cannot tell one whole number above 2**53 from the next.
- **Width is counted as a terminal counts it.** A grapheme cluster is one
  column, or two when it is wide, and a tab goes to the next tab stop
  (`rig.text.graphemes.text_width`). A word that is longer than the width
  has a line to itself.
- **Case that changes the length.** `ß` becomes `SS`, so the selection is
  set again from the length of the new text. The other cursors are markers
  and move by themselves (5.7).
- **Cleaning on save.** The option `trim_trailing_whitespace` (off by
  default, and settable for a project) removes trailing spaces and tabs on
  `before_save`. The removal belongs to the undo step of the command that
  saved.

**Scrolling without moving the cursor.** The engine cannot see the layout, so
it asks. `View.scroll(count)` sends `layout.scroll(view, position, count)`
(4.4) with the primary cursor. The frontend scrolls by `count` rows and
answers with the place for that cursor: the same position when it is still in
view, and otherwise the position on the nearest row that is in view. Only the
primary cursor is asked about, because it is the one that the view follows
after every command (5.7). A selection keeps its anchor when its cursor is
moved, and the other cursors are left, so they may then be out of view. When the frontend does not answer,
nothing is scrolled and a message says so: the engine has no other way to
scroll by rows.

`View.reveal` takes the alignments `nearest`, `center`, `top` and `bottom`.
All three frontends already drew `bottom`, and it is now a documented
alignment. `View.recenter(align)` reveals the cursor at that alignment and
keeps the reveal that follows every command from replacing it.

## 8. Dispatch and display

### 8.1 Dispatch

For each input event, in arrival order:

1. If the lane is held by a command that is not waiting for input, the event
   stays queued.
2. Feed the event to the key resolver. If the sequence is still a prefix,
   wait for more. If it is unbound, report and reset.
3. Start the command task: take the lane, run `pre_command`, resolve missing
   arguments, call the command, run `post_command`, close the undo group,
   release the lane.
4. Request a view update.

The dispatcher step is a function looked up by name each time, so dispatch
itself can be redefined live.

### 8.2 Windows

A tree of splits, each with ratios, whose leaves are windows. A window is a
view (7.5) placed in that tree: it has a
buffer, a selection set (5.7), a jump list, a wrap setting, a modeline
format function, and the
viewport the frontend last reported (first and last visible line, lines per
page). The viewport is advisory and may be a moment out of date; commands
that need an exact answer ask (4.4).

### 8.3 View updates

The engine does not render. It keeps, for each window, the range of lines the
frontend currently holds and the revision of each line it sent.

A view update is scheduled whenever anything displayed becomes dirty. It
runs at most once per loop turn, and for a given frame only when that frame
has no unacknowledged batch (4.8). It is not tied to the end of a command, so
output from a background task appears as it arrives. An update:

1. For each changed line inside the held range, builds the line: take the
   text, merge decoration providers and spans by priority, leave out
   invisible text, attach inline objects, and emit the result as runs in a
   `lines` splice.
2. Sends insertions and deletions outside the held range as counts.
   Between updates the engine keeps, per view, a short sorted list of the
   ranges of lines that changed, merging ranges that touch, so however many
   edits were skipped an update is a few exact splices. Past 32 separate
   ranges they are folded into one.
3. Sends `selections` and `modeline` if they changed, and `reveal` if a
   command moved the primary cursor.
4. Sends `flush` with the next sequence number.

When the frontend reports a new viewport, the engine sends any lines it is
missing for the visible range plus a margin of about two pages either side,
so ordinary scrolling does not wait on the engine.

**Very long lines** (ALG-41). The unit of display is a logical line, and a
line of several megabytes would be one message and one paragraph. A line
that is longer than the `long_line_limit` option (10,000 characters; 0 for
no limit) is therefore sent a piece at a time.

- The piece is at most `long_line_limit` characters, and it is the one that
  holds the view's primary cursor. With the cursor elsewhere, the piece is
  the one that was last sent, or the start of the line. A run of virtual
  text in the `comment` face at each cut end says how many characters
  precede or follow, for example `[… 1,990,000 characters]`.
- The piece moves in steps of a quarter of the limit. It is chosen so that
  the cursor is between a half and three quarters of the way through it,
  except at the two ends of the line. A cursor that moves along the line
  therefore has the line sent again only at each quarter of the limit.
- Both ends of a piece are moved back to a grapheme cluster boundary (5.8),
  so that no cluster is divided.
- The text in the buffer is whole, and every command acts on all of it. A
  cursor moves through the line as through any other, `end_of_line` goes to
  the real end, and a search finds a match anywhere in the line. Each of
  these moves the cursor, and the piece that is sent follows it. Only the
  primary cursor is followed: another cursor or a selection end that is
  outside the piece is drawn at the nearest end of it.
- Movement by visual line (4.4) is answered by the frontend from the piece
  that it holds. From the first or last row of a piece it goes to the
  neighbouring line of the buffer, not to the rest of the long line.
- Highlighting stops at the limit. The first `long_line_limit` characters
  of a line are highlighted, and the rest are in the default face. The
  scanner (5.9) reads only those characters, so the state that the next
  line starts in is the state at the limit.
- Bracket matching stops at the limit as well. A bracket that is beyond the
  limit in its line is not matched, and is not given as the partner of
  another. The scanner's search for a partner gives up at a line that is
  cut, because a partner in the part that is not read cannot be told from
  one that is missing. A parse tree has read all of every line, so its
  answer across a cut line is right and is given.
- A change of `long_line_limit` discards what the scanner read and has
  every view sent its lines again.
- The user is told once for each buffer, in the frame that shows it, that
  the buffer has such lines and what follows from it.

What is not limited: the store, the journal and a search still handle the
whole line, and finding the grapheme clusters of a line that is not ASCII
takes time in proportion to its length after each change.

Faces are named (`default`, `keyword`, `heading-1`, `selection`, ...) and
defined by the active theme with the attributes listed in 4.3. The view
builder resolves a merged face to an id and sends `face_define` the first
time an id is used or when the theme changes.

A theme is a name and the attributes of every named face. It is a TOML
file: a palette, and faces in terms of it (`doc/THEMES.md`). `dark` and
`light` come with the editor, and a person's own go in `themes/` in the
configuration directory. The `theme` option selects one, for every frame at
once; `theme.select` asks for one by name. Changing it sends `face_define`
for the ids in use and `ui_faces`, and no text: the lines a frontend holds
refer to faces by id. `define_theme(name, faces, base="dark")` in
`rig.display.faces` makes one in code, from an existing one and what
differs. A face the user gave attributes with `ed.faces.define` keeps them
whatever the theme.

### 8.4 Frames

Each attached frontend has a frame (D11). A frame owns a window tree, its
minibuffers, a focused view and a pending prefix argument; each view has its own selections, so
two frames showing the same buffer scroll and move independently while edits
appear in both.

- The engine tracks held lines and viewports per window, hence per frame, and
  a `redraw` batch goes only to the frame whose windows changed.
- A key event belongs to the frame it arrived from. `ed.frame`, `ed.window`
  and `ed.buffer` in the resulting command refer to that frame's selection,
  and its prompts open in that frame's prompt area.
- Geometry requests go to the frame that owns the window.
- A frame exists only because a frontend attached, so the engine cannot
  create one. The `new_frame` command sends the notification
  `ui.open_frame(options)` to the current frontend, which opens a window
  that attaches as a new frame.
- The scale of the interface is one option for every frame,
  `interface_scale`. A frontend that listed the capability `scale` is sent
  the notification `ui.scale(percent)` when it attaches and when the option
  changes (FRONTEND.md section 8.5).
- Display updates are paced separately for each frame (4.8), so a slow
  frontend does not hold back the others.
- There is one command lane for the whole engine, not one per frame, because
  buffers are shared. A slow foreground command started in one frame holds
  back keys in the others; `input.interrupt` from any frame cancels it.
- When a connection closes, its frame is detached and can be reattached
  (4.6). The engine keeps running with no attached frames until told to exit.

### 8.5 Panels and placement

Emacs decides where a buffer appears with a rule engine that few people
fully understand. Here a command states what it is showing, and a table says
where that kind of thing goes (D26).

**Places.** A frame has two kinds:

- The **main area**: the window tree (8.2), for documents.
- **Panels**: named containers beside or over the main area. A panel holds
  one or more views as tabs, exactly one of them active. Its content is real
  buffers in real views, so a help page or a traceback can be searched,
  selected in and copied from like any text.

A panel is either **docked** to a side of the frame, taking space from the
main area, or **floating** over it, anchored to the centre, an edge, or a
position in the text. It can be switched between the two at any time, and
hidden without losing its tabs. A floating panel may be transient, closing
when focus leaves it.

```python
class Panel:
    name: str
    mode: Literal["docked", "floating"]
    side: Literal["left", "right", "top", "bottom"]  # when docked
    anchor: Anchor  # when floating
    transient: bool
    visible: bool
    tabs: list[View]
    active: View | None

    def show(
        self, buf: Buffer, *, focus: bool = False
    ) -> View: ...  # reuses a tab already showing buf
    def close(self, view: View) -> None: ...  # closes the tab; the buffer survives
    def dock(self, side: str) -> None: ...
    def float(self, anchor: Anchor = "center") -> None: ...
    def hide(self) -> None: ...
```

**Roles.** Commands do not choose a place:

```python
view = ed.show(buf, role="help")
```

The `placement` option maps each role to a place:

```python
placement = {
    "document": Main(),
    "help": InPanel("side", dock="right"),
    "traceback": InPanel("bottom", dock="bottom"),
    "debug": InPanel("bottom", dock="bottom"),
    "messages": InPanel("bottom", dock="bottom"),
    "search": InPanel("bottom", dock="bottom"),
    "repl": InPanel("bottom", dock="bottom"),
    "output": InPanel("bottom", dock="bottom"),
    "terminal": InPanel("terminal", dock="bottom", size=0.25),  # doc/TERMINAL.md
    "peek": InPanel("peek", floating="cursor", transient=True),
    "agent": Main(split="h"),  # a conversation with an agent: doc/ACP.md
    "agent-board": Main(),  # the list of the sessions: doc/SUPERVISION.md
}
```

- `InPanel(name, ...)` shows the buffer as a tab of that panel, creating the
  panel with the given docking or floating settings if it does not exist,
  and making it visible. Later changes the user makes to the panel (moving
  it to another side, floating it) are kept; the settings in the table are
  only for creating it.
- `Main()` shows the buffer in the main area: if a window of this frame
  already shows it, that window is used; otherwise it replaces the buffer in
  `ed.window`. `Main(split="h")` or `"v"` splits `ed.window` first.
- An unknown role is treated as `document`.
- `ed.show` gives focus to the new view only if asked (`focus=True`), so
  output appearing in a panel does not steal the keyboard.

Changing where something goes is one entry: `placement["help"] = Main(split="h")`
puts help in an ordinary split, and `InPanel("help", floating="center")`
makes it a floating window.

**Commands.** `panel.toggle`, `panel.focus`, `panel.next_tab`,
`panel.close_tab`, `panel.dock`, `panel.float`, and `other_view`, which
cycles focus through windows and visible panels.

**In the terminal frontend** a docked panel is drawn as a split with a tab
line, and a floating one as a box over the text.

**As built.**

- A frontend says it draws panels and splits by listing the capability
  `panels` when it attaches. For one that does not, every role is shown in
  its one window, as before Stage 6, and the split commands refuse. The
  terminal frontend has it; the Electron frontend gets it in its stage F3.
- Showing something in a panel without focus does not take the place of the
  tab the user is typing in, if that is in the same panel; it becomes a tab
  beside it.
- Closing a panel's last tab hides the panel. `q` in a help, traceback or
  debug buffer closes its tab.
- A view that was in a `layout` event and is not in the next one has been
  closed; frontends drop it. There is no separate event.
- A traceback from evaluating code is now shown in the bottom panel as it
  happens, and the debugger shows the stack and variables there beside the
  source, as sections 9.5 and 10.4 intended.
- In the terminal, a docked panel takes rows or columns from the main area
  and has a tab line; a floating one is a box, under the cursor's row when
  anchored to a position. Spacing before and after a paragraph is not drawn.
- *Not done:* resizing panels and splits from the frontend; remembering the
  arrangement between sessions; `ui.panel` actions arriving from a real
  frontend (the terminal frontend has no mouse; the method is tested
  directly).

### 8.6 Menus

The application menu is data in the engine (D28):

```python
ed.menu.add("File/Open…", "files.find")
ed.menu.add("Git/Status", "git.status", after="Git/Commit…")
```

An item is a path, a command name, and optional placement. The engine fills
in each item's key from the current keymaps and its enabled state from the
command, and sends the whole tree as a `menu` event when a frame attaches
and whenever an item or a relevant binding changes. Choosing an item runs
its command through `engine.call`, so a menu item can do nothing a key
binding could not. The terminal frontend may ignore the event.

## 9. Live evaluation

This is the feature the rest of the design exists to support.

### 9.1 Pipeline

`rig.live.evaluate(source, module, filename, first_line, mode)`:

1. `ast.parse` the source; shift line numbers by `first_line` so they match
   the buffer.
2. If `mode` is `auto` and the last top-level statement is an expression,
   split it off so its value can be returned.
3. Note which top-level names the source defines with `def` or `class`, and
   save their current values from the module.
4. `compile` with top-level `await` allowed, and `exec` in the module's
   `__dict__`; `eval` the split-off expression if any. If the compiled
   code is a coroutine, await it, so `await ed.minibuffer.read("? ")`
   works directly in the scratch buffer.
5. Patch redefinitions in place (9.3).
6. Register the source text in `linecache` under `filename`, with no
   modification time so it is never invalidated against the disk.
7. Return the value, or the exception with its traceback.

Loading a module from disk at startup and evaluating it from a buffer are
the same code path with different sources of text.

### 9.2 Namespace rule

- A buffer visiting a file that belongs to an importable package evaluates
  into that module's `__dict__`. If the module is not loaded yet, an empty
  one is created and registered; the user is expected to evaluate the whole
  buffer first, as in Emacs.
- Any other buffer evaluates into a scratch module that has `ed` and the
  public API pre-imported.

### 9.3 Redefinition

After `exec`, for each name that held a function or class before and holds a
new one now:

- **Function to function:** copy `__code__`, `__defaults__`,
  `__kwdefaults__`, `__annotations__`, `__doc__` and `__dict__` from the new
  object onto the old one, and rebind the name to the old object. Everything
  that held a reference now runs the new code. If the number of closure
  variables differs, `__code__` cannot be assigned; the name is rebound to
  the new object and a warning is shown.
- **Decorated functions:** if both old and new expose `__wrapped__`, patch
  down the chain. Otherwise rebind and warn.
- **Class to class:** update the old class in place: patch or set each
  attribute from the new class, delete attributes that are gone, and keep the
  old class object bound to the name. Existing instances, subclasses and
  `isinstance` checks keep working. Changes to bases, `__slots__` or the
  metaclass cannot be applied in place; the name is rebound and the warning
  says existing instances are stale.

This is the approach IPython's autoreload takes, applied per evaluation
rather than per file. `from m import f` is safe because `f` is still the same
object. References to a replaced module-level value that is neither a
function nor a class are not fixed up. Coroutine functions are patched the
same way; a task that is already running keeps executing the old code
until it finishes.

### 9.4 State across re-evaluation

Evaluating a buffer re-runs its module-level assignments. State that must
survive is declared explicitly:

```python
history = keep("search.history", list)  # created once, returned thereafter
```

`keep` is a keyed registry on the editor; `forget("search.history")` resets
it. Registrations are idempotent by construction: commands and options by
name, key bindings by key, hooks by qualified function name, modes by name.

### 9.5 Commands

| Command | Unit evaluated |
|---|---|
| `eval_last_expression` | The expression ending at the cursor. |
| `eval_definition` | The top-level statement containing the cursor (found from `ast` line ranges). Inside a class, the whole class. |
| `eval_selection`, `eval_buffer` | As named. With several selections, each is evaluated in buffer order. |
| `eval_expression` | Prompted in the minibuffer. |
| `repl` | A buffer whose input is evaluated in the scratch module. |

The value's `repr` is shown as a message, truncated, with the full text
in `*messages*`. An exception shows a `*traceback*` buffer, with the role
`traceback` (8.5), in which each frame is a span that jumps to the line,
including for unsaved code.

### 9.6 Introspection

Built on what Python already records: `describe_command` and
`describe_key` show the signature and docstring; `find_source` uses
`inspect` plus the `linecache` registration to open the definition;
`apropos` searches the command and option registries.

### 9.7 As built

Differences from the sections above, and details they left open:

- **Redefined base classes.** Evaluating a module defines its classes anew,
  so a subclass in the same text names the new base, not the one that is
  kept. The patcher remembers which new object each kept object replaced
  and treats the two as the same base. Without this every subclass in a
  re-evaluated module fell back to rebinding.
- **`super()` in methods that are new.** Methods find their class in a cell
  shared by the whole class body. That cell is pointed at the kept class,
  so a method added by a redefinition can call `super()`.
- **Every generation is patched.** A decorator may have stored an earlier
  function object (the command registry does). All objects a name has held
  are tracked weakly and patched, not only the current one.
- **Classes with a custom metaclass** (enumerations, abstract base classes)
  are rebound with a warning, not patched.
- **What re-evaluating a module removes.** Only registrations made while
  the module was being loaded or evaluated. One made later by a function of
  the module, when called, is left alone: evaluating the module again would
  not have repeated it. (Found by Gate D: the menu, filled by a function in
  `rig.std` at startup, vanished.)
- **The traceback is not shown automatically.** Until panels exist (8.5)
  showing it would replace the buffer being worked on. The error is shown
  as a message and `show_traceback` shows the buffer.
- **`eval_buffer` shows "Evaluated"** when the last expression's value is
  `None`, which is what a trailing call such as `global_map.bind(...)` gives.
- **`engine.eval`** uses the same pipeline, so it accepts top-level `await`.
  Code that does not await still runs before the next message is read.
- **The scratch module** has `ed`, `asyncio`, `command`, `Ask`, `Prefix`,
  `RawPrefix`, `KeyText`, `Selection`, `global_map`, `Keymap`, `Hook`,
  `Option`, `Mode`, `Candidate`, `keep` and `forget`.
- **Code from a buffer with no file** is compiled under the name
  `<rig:BUFFER NAME>`; tracebacks, `inspect` and `find_source` resolve
  that back to the buffer. Renaming the buffer breaks the link.
- **The jump list crosses buffers**, so `jump_back` returns from
  `find_source` or a traceback link.
- **Not done:** loading the standard modules at startup still uses Python's
  import; `rig.live.run.load_file` is the pipeline's entry for files and
  nothing calls it at startup yet (the init file arrives with extensions).
  `eval_definition` on a method evaluates the whole class, as specified;
  nested functions and lambdas held elsewhere are not patched.

## 10. Debugging

A live-coding editor has to be able to stop inside its own commands and
inspect them, using itself as the debugger's interface. A stock `pdb` cannot
do this: it blocks on standard input, and the thread it blocks is the one
that runs the editor.

### 10.1 The problem and the approach

A breakpoint stops execution inside a callback that must not return until the
user says continue. The paused code's stack is on the main thread, so the
main thread cannot go back to its event loop, and asyncio refuses to run a
second loop on a thread that is already running one.

So the editor is serviced from somewhere else while the main thread waits
(D18):

1. The breakpoint callback, on the main thread, marks the engine paused,
   records the frame, hands ownership of editor state to the **debug loop**,
   and blocks on a `threading.Event`.
2. The debug loop is a second asyncio loop on its own thread. While the
   engine is paused, the reader thread routes all input to it. It runs the
   same dispatcher, so every command works: the debugger's own, and ordinary
   ones for looking around.
3. On continue or step, the debug loop finishes the command it is running and
   parks, ownership returns to the main thread, and the callback returns.

At any moment exactly one thread touches editor state, which is all D1
requires. The debug-build assertion in mutators checks "owner thread", not
"main thread".

### 10.2 What is stopped while paused

Everything on the main loop: the paused command, other foreground and
background tasks, timers, and process output handlers. Subprocesses
themselves keep running and their output waits in pipes. This is deliberate.
The world the paused command sees does not change under it.

`C-g` and `input.interrupt` go to the debug loop while paused. They cancel
whatever debugger command is running there and never abort the paused
command; that takes an explicit `debug.abort`.

The paused command still holds the main lane. The debug loop has a lane of
its own. Requests to the frontend made from the debug loop (geometry,
clipboard, prompts) work normally, because the reader thread delivers each
reply to the loop that sent the request.

### 10.3 Breakpoints and stepping

- **Mechanism.** `sys.monitoring`, which enables line events only on the code
  objects that have breakpoints, so undebugged code runs at full speed.
  Stepping turns on line, call and return events for the frames involved.
- **Breakpoints are spans.** A breakpoint is a span in a `debug` layer of the
  source buffer, so it moves with edits, and it carries a `gutter` mark so it is visible
  beside the line and can be toggled by clicking there. It
  resolves to a file and line, and from there to code objects.
- **Re-evaluation.** Patching a function replaces its code object (9.3). The
  evaluation pipeline tells the debugger which code objects it produced for
  which file, and breakpoints are re-applied to them.
- **`breakpoint()`.** `sys.breakpointhook` is set to the same pause, so the
  builtin works in any code.
- **Stepping across `await`.** If a step leaves the coroutine at an `await`,
  the world resumes until the coroutine does, and the pause happens then.
- **Scope.** Callbacks ignore the debug loop's own thread, so a breakpoint in
  code the debugger's interface uses cannot pause the debugger. Breakpoints
  in `in_thread` workers are not supported at first.

### 10.4 Interface

While paused, the frame that issued the command shows the source buffer in
the main area with a span on the current line, and a `*debug*` buffer,
shown with the role `debug` (8.5), listing the stack and the selected
frame's locals.

| Command | Effect |
|---|---|
| `debug.step`, `debug.next`, `debug.out` | Step into, over, or out of the current call. |
| `debug.continue` | Run to the next breakpoint. |
| `debug.up`, `debug.down` | Select a stack frame; the source follows. |
| `debug.abort` | Raise `DebugAbort` in the paused frame, unwinding the command. |
| `debug.toggle_breakpoint` | At the cursor. A condition may be given. |
| `eval_expression` and the other eval commands | While paused, evaluate in the selected frame's globals and locals. Assignments to locals take effect. |

The debugger's keymap is a minor mode enabled on the source buffers while
paused, so its bindings are ordinary and rebindable.

### 10.5 After an error

An uncaught exception in a command already opens `*traceback*` (9.5). From
there `debug.inspect` opens the same interface on the traceback's frames:
stack navigation and evaluation work, stepping and continuing do not, because
the code has already unwound. An option `debug_on_raise` pauses at the point
of raising instead, for a named exception type.

### 10.6 Limits

- Editing a buffer while the paused command is halfway through editing it is
  allowed and can confuse that command when it resumes.
- Re-evaluating a function while paused affects future calls; the paused
  frame continues with the code it entered with.
- A breakpoint inside the text core's mutation path pauses with buffer
  bookkeeping half done. The debug loop will display such a buffer, but
  should not edit it.
- If the debugger itself is broken, the fallback is an external debugger
  attached to the engine process, which is outside this design.

### 10.7 As built

Confirmed on CPython 3.15.2, free-threaded: a `sys.monitoring` line callback
may block while another thread runs a second event loop; an exception raised
in a callback propagates into the monitored frame; assignment through
`frame.f_locals` changes the paused frame's variables.

How the hand-over works, where the sections above left it open:

- **One inbox.** Reader threads no longer schedule lines on a loop. They
  append to one queue on the editor and wake whichever loop is serving, and
  that loop drains it. A lock orders appends against the switch, so no line
  is stranded on the loop that has just stopped. Each line runs in a copy of
  its connection's context, because the context itself may be in use by the
  code that is paused.
- **`ed.loop` and `ed.dispatcher`** are the serving loop and its dispatcher:
  the debugger's while paused. Frames, timers, prompts and tasks therefore
  land on the debug loop during a pause without knowing about it.
- **Only one loop runs at a time.** Between pauses the debug loop is not
  running at all, so nothing left on it can touch the editor. When a pause
  ends, prompts still open on it are dismissed, it is given a second to
  finish, and anything still running is cancelled. Background work started
  while paused is therefore cancelled on resume.
- **Replies** are delivered to the loop whose future is waiting, which may be
  the frozen one; it sees the reply when it runs again. A prompt opened
  before the pause can be answered during it.
- **Typed-ahead input.** Keys typed to the debugger after the key that ended
  the pause are carried to the next pause if the command stops again at
  once, which is what stepping quickly needs, and otherwise to the main
  loop. Keys typed to the main loop before the pause stay there and run
  after the paused command, as they would have without the breakpoint.
- **`engine.idle`** counts "paused" as idle, and is answered by whichever
  loop owns the editor when that becomes true.
- **Stopping the engine while paused** aborts the paused command so the main
  loop can exit. SIGTERM is handled the same way.
- **A view keeps its selections per buffer alive** when it shows another
  buffer, and `SelectionSet.set` moves existing selection objects. Without
  this, showing the source at a pause detached the selections the paused
  command was holding.

Stepping:

- `next` and `out` listen only on the code object of the frame being
  stepped; `step` listens everywhere until that frame suspends at an `await`,
  then narrows to it. When the frame returns, stepping continues in its
  caller, unless the caller is the event loop, where it ends.
- Stepping never stops inside `asyncio` or the debugger. It does stop in the
  rest of the engine: stepping past the end of a command lands in
  `dispatch.py`.
- A line with no breakpoint is switched off with `DISABLE` after its first
  event, so a function with a breakpoint costs nothing on its other lines.

Breakpoints:

- The line a breakpoint stops at is worked out from the buffer's text: the
  start of the statement the line is in, or of the next statement. It is
  applied to every live function compiled from that file or buffer, found by
  walking the heap, and to code as it is compiled by the evaluation pipeline.
- A function that is no longer in the buffer but is still alive keeps its
  old line numbers, and can be stopped at a line that now holds other text.
- The gutter gets a `signs` column in a buffer when it first gets a
  breakpoint. Clicking in the gutter toggles one.

Interface:

- Without panels (Stage 6) the window shows the source and `debug.show`
  shows the `*debug*` buffer in its place.
- The stepping keys work in every buffer while paused, not only in the
  source: `<f5>` continue, `<f10>` next, `<f11>` step, `S-<f11>` out,
  `C-c u`/`C-c d` up and down, `C-c s` the stack, `C-c a` abort. `<f9>`
  toggles a breakpoint at any time.
- A pause takes the focus for the source, including from an open prompt.
- `debug_on_raise` takes type names separated by spaces, and matches
  subclasses. It stops for exceptions that are about to be caught too.

Not done, or known to be wrong:

- A debugger command that computes without awaiting cannot be interrupted:
  the fallback interrupt is aimed at the main thread, which is the paused one.
- Breakpoints do not persist between sessions and exist only for buffers
  that are open.
- A breakpoint in display code, or in code run while a line is being
  handled, pauses with that work half done; nothing guards against the
  debug loop re-entering it.
- Frame timers started during a pause do not fire after it.

### 10.8 The user's programs

This section's debugger pauses the editor's own Python. A program of the
user's is debugged through the Debug Adapter Protocol, which
`doc/DEBUG.md` describes. The two share the commands and the keys of 10.4,
the breakpoints of 10.3 and the `*debug*` buffer.

- A command acts on the editor's own debugger while it is paused or
  inspecting, and otherwise on the session that debugs the user's program.
  While the editor's own code is paused the main loop is frozen (10.2), and
  the adapter is read and written there, so the session cannot be operated
  until the editor resumes.
- The modeline shows `[paused]` or `[inspecting]` for the editor's own
  debugger and `[NAME paused]` for a session. A session pauses another
  process and never stops the editor.
- A breakpoint is sent to the adapter when its file is not the editor's own
  code (`doc/DEBUG.md` section 7).
- `debug.abort` is for the editor's own debugger only. `debug.start`,
  `debug.stop`, `debug.restart` and `debug.pause` are for a session only.

## 11. Asynchronous work

- **Timers:** `ed.after(seconds, fn)`, `ed.every(seconds, fn)`,
  `ed.when_idle(seconds, fn)`; each returns a handle with `cancel()`.
  - `fn` takes no arguments. It may be a coroutine function, which is then
    run as a background task.
  - `when_idle` calls once for each pause in the user's input that lasts
    `seconds`, counted from the last key, mouse event or paste, and from the
    moment the timer is set.
  - `every` keeps to its rhythm; if the loop was held up, the calls that were
    missed are skipped, not made up.
  - Setting a repeating timer (`every`, `when_idle`) for a named function that
    already has one replaces it, as adding a hook function does, so the line
    that sets it can be evaluated twice. `after` is not treated so: it may
    properly be set many times. A function with no name of its own (a
    `lambda`) cannot be told from another and is never replaced.
  - A timer records the module that set it (D30) and is cancelled when that
    module's registrations are released.
  - Timers run on the main loop. While the debugger has a command paused they
    wait (10.2).
- **Processes:** `await ed.run(argv, input=..., cwd=..., env=...,
  check=False, timeout=None)` for one-shot commands: it returns the exit
  status and what was written to standard output and standard error, as
  text. `ed.spawn(argv, on_output=..., on_exit=..., buffer=..., input=False)`
  for long-lived ones: it returns a handle at once, and output is passed to
  `on_output` and added to the end of `buffer` as it arrives. Built on
  asyncio subprocesses. `name` is what its task is called in `ed.tasks`.
  - `argv` is a list. A command line for the shell is run with
    `rig.proc.shell_argv(text)`.
  - `env` is variables added to the engine's own environment.
  - Output is decoded as UTF-8; bytes that are not valid become U+FFFD. A
    spawned program's standard error is merged into its standard output.
  - A view whose cursor is at the end of the output buffer follows the
    output; any other view is left where it is. The buffer is not marked
    modified and keeps no undo history for output. Beyond the
    `process_output_limit` option (2,000,000 characters) the oldest output is
    dropped, whole lines where there are lines.
  - The handle has `pid`, `returncode`, `running`, `write`, `close_input`,
    `interrupt`, `terminate`, `kill` and `await wait()`. A program that could
    not be started sets `error` on the handle and still calls `on_exit`.
  - On Unix a program runs in a process group of its own, and the signals go
    to the group, so killing a shell kills its pipeline. They go to the group
    for as long as the handle is being served, which is until the output is
    closed: a shell may exit and leave a program in the background holding it.
  - Cancelling a command that awaits `ed.run` kills the program. A spawned
    program is a task in `ed.tasks`, and is killed if still running when the
    engine stops.
- **Threads:** `await ed.in_thread(fn, *args)` for CPU-bound work on
  immutable inputs such as a text snapshot. The function must not touch
  editor state (D1); with owner checking on, doing so raises.

- **Tasks:** `ed.start_task(coro, name=...)` for detached work; `ed.tasks`
  lists what is running, with progress and a `cancel()` on each.

All callbacks arrive on the main thread through the error wrapper.

The standard command `shell_command` (`M-!`) runs a command line in the
user's shell, in the directory of the file being edited, and shows its output
as it is written in `*shell output*`, with the role `output`. There,
`C-c C-c` interrupts the program and `C-c C-k` kills it.
Colours in the output are shown, and the places that it names are links
(11.4).

### 11.1 The recovery journal

A crash of the engine must not lose what the user typed (section 15). The
journal keeps the text of every buffer with unsaved changes on disk.

- **Where.** `journal/` in the data directory (DISTRIBUTION 5). Each engine
  has a directory of its own there, named by process id and start time and
  created when it first has something to write. It holds a lock file, on
  which the engine keeps an exclusive lock for as long as it runs, and one
  JSON file for each unsaved buffer. Directories are created with mode 0700
  and files with 0600.
- **What.** A buffer is kept if it is modified and is either visiting a file
  or not one of the editor's own buffers, which are the ones named like
  `*this*`. `*scratch*` is the exception and is kept. A buffer longer than
  the `journal_limit` option (50,000,000 characters) is left out, with one
  warning. `buffer.locals["no_journal"] = True` leaves a buffer out, and the
  `journal` option turns the whole thing off.
- **An entry** is the buffer's name, its file, the time, the whole text, and
  the file's modification time and size when the entry was written. It is
  written to a temporary file and renamed, so what is on disk is always a
  complete entry. It is not synced: the journal protects against the engine
  dying, not against the machine losing power.
- **When.** `journal_delay` seconds (1.0) after a change, all changed buffers
  are written. The text is taken on the owner thread and written in a worker
  thread. Taking the text of a long buffer costs the main loop something, so
  the wait before the next write is at least fifty times what taking it cost
  the last time. Up to that much typing can be lost.
- **An entry is removed** when its buffer is saved or killed.
- **Order.** Writes happen in a worker thread; removals, and the writes made
  when the engine stops, happen on the owner thread. A lock keeps them
  apart, and every step carries a number given when it was decided, so one
  that reaches the disk after a later step for the same entry is dropped.
  An older text cannot replace a newer one or bring back a removed entry.
- **At exit** the engine writes what was waiting and keeps the entries of
  buffers that are still unsaved, which are offered back next time.
- **The question before exit** (ALG-41) is added in front of that, and
  changes nothing in what the journal does. The `engine.exit` command looks
  for buffers that visit a file and have unsaved changes. If there are any,
  it names them and asks: `s` saves all of them and quits, `q` quits and
  leaves them to the journal, and `c` or `C-g` cancels. When the journal
  does not keep one of them (`journal` is off, or the buffer is over
  `journal_limit`), the question says that `q` loses its changes. A buffer
  with no file is not asked about, because "save all" could not save it; the
  journal keeps it as before. "Save all" does not write over a file that
  changed on disk (11.2): the buffers that it could save are saved, the
  others are named, and the editor does not quit. The question gives up the
  command lane while it waits, so a file that it did not name can be changed
  before the answer. The unsaved files are therefore listed again after the
  answer: "save all" saves those, and "quit" does not quit if a file has
  become unsaved meanwhile. The `confirm_exit` option, when off, restores
  quitting without a question.
- **Closing the last window** of the Electron frontend, and its Quit menu
  item, ask the same question. The main process holds the close back and
  asks the engine which buffers are unsaved (`engine.unsaved`). With none,
  the window closes at once. Otherwise the `engine.exit` command is run in
  that window, where the question is shown. A second request to close while
  the question is open closes without an answer, so an engine that does not
  respond cannot keep a window open; the journal still has the text. The
  RPC method `engine.exit`, a SIGTERM and a SIGINT stop the engine without
  a question.
- **At start.** Entries in directories whose lock no running engine holds
  are what earlier engines left. If there are any, the first frame to attach
  is told: "Unsaved text from 2 buffers was kept when the editor last
  stopped." A frontend that draws the workbench shows it as a notice with a
  button, "Recover…", that runs `recover`, and one that dismisses it; it
  stays until one is pressed (`Frame.show_message` with buttons,
  doc/CONSISTENCY.md stage 3). Another frontend is told the message with
  ": M-x recover" after it.
- **`recover`** lists them: name, file, time, length, and whether the file
  has changed on disk since. Return on a line (`recover.take`) puts the text
  in the buffer visiting that file, or one of that name, leaves it unsaved
  and removes the entry; undo there gives back what the file has. `d`
  (`recover.discard`) removes the entry. Nothing is written to the user's
  file until they save.
- **Limits.** Where there are no file locks (Windows), a directory counts as
  held while the process named in its lock file is alive. Two engines started
  after a crash are both offered the same text; the one that takes it second
  is told it has gone. The journal is written by timers, so it waits while
  the debugger has a command paused.

### 11.2 Files that change on disk

A file that another program writes is read again by the buffer that visits
it, so that an open buffer does not keep showing text that the file no
longer holds (ALG-25). `rig/disk.py` does this.

- Each buffer keeps the **stamp** that its file had when the text was last
  read or written: the modification time, the size and the inode
  (`Buffer.disk_stamp`). A file whose stamp is different has changed.
- The editor **polls** the disk, because no dependency is available that
  reports a write. It compares the stamps every `auto_revert_interval`
  seconds (2.0). It also compares them at once when the window gains focus,
  when a frame switches to another project, and after a file or git action.
- Only the files of **the projects that are on screen** are compared, and
  any other file that a window shows. The files of another project are
  compared when a frame switches to that project.
- A buffer **with nothing unsaved** is changed to hold the text of the
  file. Only the lines that differ are replaced, and a changed line keeps
  the characters that it still begins and ends with. A cursor or a first
  visible line in unchanged text therefore stays on the same text, and the
  display keeps the same lines on screen (8). The change is one undo step,
  and the buffer is unmodified after it.
- A buffer **with unsaved changes** is not touched. The user is warned once
  for each change to the file, and `files.revert` reads the file again on
  request. That command discards the unsaved changes, and undo restores
  them.
- A file that **was removed** leaves its buffer as it is, with one warning.
  A file that is found **empty** is not read for one second, because a
  program that writes a file in place truncates it first. Reading the empty
  file would collapse every cursor to the start of the buffer.
- The stamps are taken, and a changed file is read and compared, **in a
  worker thread**. The result is discarded if the buffer changed or the
  file was written again in the meantime, and the next poll tries again.
- Two long texts are **compared in pieces**. Lines that occur once in each
  text divide them, as in a patience diff, and each piece of at most 2,000
  lines is compared line by line. A longer piece is replaced whole, because
  the cost of comparing grows with the square of the length.
- A **media buffer** (MEDIA.md) is not read. Its description is updated,
  and the frontend draws the file again because the view's `version`
  changes.
- The `auto_revert` option turns the polling off. The `after_revert` hook
  runs with the buffer after each rereading.

**A save over a file that changed** stops and asks (ALG-41). `files.save`
compares the file's stamp with the buffer's at the time of the save
(`Buffer.changed_on_disk`), whether or not a poll has seen the change. If
they differ, the question is "overwrite, compare, or cancel":

- `o` writes the buffer over the file.
- `c` writes nothing and runs `diff.with_file`, which shows the file at the
  left and the buffer at the right (WORKSPACE 8.3). A later save asks again,
  because the file is still not the one that the buffer read.
- `q`, any other answer, or `C-g` writes nothing.

A file that was removed is written again without a question, because
nothing is overwritten. A file that appeared where the buffer found none
counts as changed. `files.save_as` does not ask: it names the file that it
writes.

### 11.3 Saving unasked, and backups

**Saving unasked** (`auto_save`, ALG-41, `rig/autosave.py`). The option has
three values. `off` is the default. `focus` saves when the frontend's window
loses focus. `delay` saves `auto_save_delay` seconds (1.0) after the last
change to any buffer. Each time, every buffer is saved that has unsaved
changes, visits a file, and whose file still has the stamp that the buffer
last read or wrote. A file that changed on disk, a file that was removed
and a file that was never written are left to `files.save`, which asks or
creates. A save that fails is reported once for each buffer. The save is an
ordinary one, with the `before_save` and `after_save` hooks, except that it
does not trim trailing whitespace (`trim_trailing_whitespace`): trimming
would remove a space that the user has just typed. A hook can tell such a
save by `buffer.locals["auto_saving"]`.

**Backups** (`backup`, off by default, `rig/backup.py`). With the option on,
a save first copies the file as it is on disk, when this engine did not
write those contents itself. That is the first save over a file in a
session, and any later save over a file that another program wrote in the
meantime. The saves in between replace text that the engine wrote and that
undo still holds, so they are not copied.

- The copies are in `backups/` in the data directory. Each file has a
  directory there, named by a hash of its path, which holds a `path` file
  with the path and one copy for each backup, named by its time in UTC.
  Modes are 0700 and 0600.
- A project's files and other files are treated alike. Nothing is written
  inside a project, so nothing has to be ignored by git, and a copy remains
  when the project's directory is removed.
- Two limits are applied after each copy. Copies older than `backup_days`
  (30) are removed. Then the oldest copies are removed until the total is
  at most `backup_megabytes` (200). A file that is larger than the total is
  not copied, with one warning. Two engines share the store, so pruning
  removes only the copies that it chose, and a file's directory only when
  nothing is left in it: a copy that another engine made in the meantime
  remains.
- `files.restore_backup` asks which copy of the current file, newest first,
  and opens it in a comparison with the buffer: the copy at the left, the
  buffer at the right. Nothing is changed until the user takes text from
  the copy and saves.
- A copy that cannot be made does not stop the save. The user is warned.

### 11.4 Builds, and places in the output of programs

A build is a command line that is run in a project's root, with its output
in a buffer of the bottom panel (ALG-36). Emacs has `compile` and
`next-error` for this, Vim has `:make` and the quickfix list, and VS Code
has tasks and the Problems panel. No pseudo-terminal is involved: a build
is a program started with `ed.spawn`, as `shell_command` is. A program that
needs a terminal is run in the terminal panel (`doc/TERMINAL.md`).

**What was settled.**

| # | Decision | Reason |
|---|---|---|
| B1 | One writer, `rig.output.Writer`, adds a program's output to a buffer. `shell_command` and a build both use it, so both have the colours and the links. | They are the same kind of buffer. A traceback printed by `M-! python x.py` is as useful to follow as one printed by a build. |
| B2 | The patterns are a list in `rig/output.py`, `rig.output.patterns`. `rig.output.add_pattern(name, regex)` adds one, and is what a mode or an extension calls. | A list in one module can be read and tested with no editor. The registration is recorded for its module (D30), so a disabled extension's pattern goes with it. |
| B3 | A place is made a link only if its file exists when the line is written. | The general pattern `file:line` also matches a time of day and a host with a port. Checking for the file removes those, and a link that cannot be followed is of no use. |
| B4 | Colours are not spans. The writer keeps them as runs in a sorted list, and a decoration provider (5.4) gives the display the runs of the lines that it draws. | Each span has two markers, and every edit visits every marker. Coloured output can have a run for each word. |
| B5 | At most `output_place_limit` (2000) places of one buffer are made links. | A place is a span, for `follow_link` and `next_result`, so the cost in B4 applies. The limit is the same as that of a search of the project. |
| B6 | There is one results list at a time (SEARCH T10). A search and a build each call `rig.results.use` when they start. Following a link of another list by hand makes that list the current one. | "The list that was shown last" is then true of both, and the user can go back to the older list with one Return in it. |
| B7 | `shell_command` does not call `rig.results.use`. Its output becomes the results list only when the user follows a link in it. | `M-! ls` must not take `next_result` away from a search. |
| B8 | A command line named in a project's `.rig/settings.toml` is offered by name, and is run only after the user has seen the line and agreed. The agreement is kept for that project, name and line. | A command line is code, and code from a project directory is not run unasked (`doc/EXTENSIONS.md` 8.1). A line that is changed later is asked about again. |
| B9 | `build.run` is `C-c b b` and `s-B`, `build.again` is `C-c b a`, and `build.stop` is `C-c b k`. `next_result` and `previous_result` keep `M-g n` and `M-g p`. | `<f5>` is `debug.continue`. `s-B` is what VS Code has for its build task, beside `s-b`. |

**The writer** (`rig/output.py`). `Writer(buffer, cwd)` has `write(text)`,
which is given to `ed.spawn` as `on_output`, and `close()`, which is called
when the program has exited. Text is added as it arrives, so a line that has
no end yet is shown. A view whose cursor is at the end follows the output,
and the oldest output is dropped beyond `process_output_limit`, as for any
spawned program.

- **Colours.** The SGR sequences (`ESC [ ... m`) set the colours and the
  bold, dim, italic, underlined, reversed and struck-out attributes of the
  text after them. The 16 colours, the 256 colours and 24-bit colours are
  all taken. A run of text has the face that the same attributes have in a
  terminal buffer (`term:FG:BG:FLAGS`, `doc/TERMINAL.md`), so the 16 colours
  follow the theme. The sequence is parsed by the function that the
  terminal's screen uses, `rig.terminal.screen.sgr`.
- **Other sequences are removed**: every other CSI sequence, OSC and the
  other string sequences, the two-character escapes, and the control
  characters other than newline and tab. A sequence that is cut by the end
  of a chunk is held until the rest of it arrives.
- **Carriage return and backspace.** A carriage return before a newline is
  dropped. One that is followed by other text starts the line again: what
  the line held is removed, as a terminal would overwrite it. This is how a
  progress line is written. A backspace removes the character before it
  when that character is in the same chunk.
- **Places.** When a line is complete, each pattern is tried on it, in the
  order of the list. A match gives a file, a line and perhaps a column. A
  relative file is resolved against `cwd`, the directory that the program
  was started in. A file that does not exist is looked for again at each
  later mention, because a step of the build may create it. If the file
  exists, the matched text becomes a span in
  the layer `results` with the face `link`, `jump=(file, line, column)` and
  `result=True`. A match that overlaps an earlier match of the same line is
  dropped. A line of more than 2000 characters is not searched.
  `writer.places` is the count of places found.

**The patterns.** A `Pattern` has a name and a compiled regular expression
with the named groups `file` and `line`, and optionally `column`. A column
in the output is counted from 1, and the column of `jump` from 0.

| Name | Matches | Which is the format of |
|---|---|---|
| `python-traceback` | `File "FILE", line LINE` | Python tracebacks and syntax errors. |
| `file-paren-line` | `FILE(LINE,COLUMN):` and `FILE(LINE):` | `tsc`, and MSVC. |
| `file-line-column` | `FILE:LINE:COLUMN` and `FILE:LINE` | pytest, ruff (the concise form and the `-->` line of the full form), pyright, `tsc --pretty`, `gcc` and `clang` (with `In file included from`), `rustc`, `go`, `grep -n`. |

`add_pattern(name, regex, *, before="file-line-column")` puts a pattern
before the general one, so that a more exact pattern is tried first. Adding
a name that is there already replaces that pattern, so the line that adds
it can be evaluated twice.

**The commands** (`rig/std/build.py`).

- `build.run` asks for a command line. The prompt holds the last line that
  was run for this project, to be accepted or edited, and its history is
  `build`. The named command lines are the candidates. An answer that is a
  name runs the line of that name.
- `build.again` runs the last line of this project without asking. With no
  last line it does what `build.run` does. `g` in a build's buffer is
  `build.again`, and there it runs that buffer's build again for that
  build's project, whichever project the buffer is shown in.
- `build.stop` kills the build of this project, from any window. In the
  build's buffer `C-c C-c` interrupts it and `C-c C-k` kills it, as in
  `*shell output*`.
- A running build is found by its project and not by the name of its
  buffer, so it can be stopped after the project is renamed. Killing the
  buffer of a running program kills the program, for a build and for
  `shell_command` alike.
- The directory is the root of the frame's project. In the `meta` project
  it is the directory of the file being edited, and the project's own
  directory when the buffer has no file.
- The buffer is `*build: NAME*`, with the project's name, and the role
  `output`. Its mode is `build`, which is made from `process`. Its first
  line is the directory and its second the command line. A build is refused
  while the last build of the same project is still running.
- **Saving first** follows the option `build_save`. With `ask`, the default,
  the user is asked when the project has files with unsaved changes: save
  them, build without saving, or cancel. `save` saves them without asking,
  and `no` leaves them. Only buffers that visit a file are saved. A file
  that changed on disk since it was read is not overwritten: the build is
  not started, and the user is told which file. The project's buffers are
  the ones that `ed.workspaces.of` gives it: the files under its root, and
  a file from elsewhere that was opened in it.
- **The status bar** shows the build as the task `build`, with the count of
  places as its progress once there is one. `ed.spawn` takes a `name` for
  this, and the handle has the `task`.
- **The end.** A last line in the buffer and a message say how the build
  ended (finished, exited with a status, stopped by a signal, could not be
  run) and how many places were found. The line is added with
  `writer.note`, which adds text of the editor's own: it is not searched
  for places, and the writer counts what it makes the buffer drop.
- The last command line of a project is kept in its `Workspace` and in the
  session.

**Named command lines.** The option `build_commands` is a table from a name
to a command line, and a project may set it:

```toml
# .rig/settings.toml
[options]
build_commands = { test = "python -m pytest -q", lint = "ruff check ." }
```

It is the one option that a project may set whose value can be run, so it
is treated differently from the rest (B8). The table of the user's own
settings is trusted. The table of the project is read from the file each
time `build.run` asks, and its names are offered with the line beside each.
The first time one is chosen, the whole line is written to the build's
buffer, between two rules, with the file that it is from, and the prompt
asks whether to run what the buffer shows. The build starts only on `y`. A
prompt has one line and cuts what does not fit, so a long line could hide
its end there: the buffer wraps and scrolls. A character that would not be
seen, such as a tab or a zero-width space, is written as its escape. The
answer is kept in `trusted-commands.json` in the data directory, by the
root, the name and the line, so the question comes again only if the line
changes. While the question waits, no other build of the project is
started and no other line of it is asked about, because either would
replace the text that the question is about. A `y` is refused if the buffer
no longer shows that text. A frame that is deleted closes its prompts
(section 4.6), so a question in a window that is closed ends there and does
not hold the project. A name of
the project hides the same name of the user. Nothing in the file is run by
opening the project, and `build.again` runs only a line that `build.run`
has run.

**Going through the places.** A build calls `rig.results.use` on its buffer
when it starts, so `next_result` (`M-g n`) and `previous_result` (`M-g p`)
go through its places from any window, and mark the current one in the
output (`doc/SEARCH.md` 10.6). Places that arrive later are part of the
list at once.

**Not part of this.** A pseudo-terminal for the build, input to it, marks
in the text of the files that the places name, and the directories that a
recursive `make` enters. Diagnostics from a language server are ALG-42.

**Verified.** `tests/test_output.py` has 65 tests with no engine: the
colour sequences, each sequence that is removed, a sequence cut at every
position, carriage return and backspace, a recorded line of each tool in
the table above, lines that name no place, adding a pattern, and resolving
a file. It has 8 tests of the writer in a buffer of a running engine: the
links, the last line, a line that is started again, the limit of
`process_output_limit` with its links and colours, `output_place_limit`, a
file that is made after it is first named, and a note that makes the
buffer drop text. `tests/test_build.py` has 15 tests that run a real small
program through a running engine: the directory, the links, going through
the places, the task in the status bar, a build that is killed and one
that is interrupted, the default line, each value of `build_save`, a named
line of a project with each answer, a long line that is asked about, a
second window that asks while a question waits, a window that is
closed with its question unanswered, a build whose buffer is
killed or whose project is renamed, the builds that are let go once they
have ended, `g` in the
buffer of another project's build, a search and a build sharing the two
commands, and `shell_command`. `npm run smoke` runs one build, checks
that its output is in the bottom panel with the colours of the line and of
the link, and follows the link with a double click.

## 12. Package layout

```
rig/
  __main__.py            start the engine: parse args, open transport, run loop
  editor.py              Editor: registries, lifecycle, `ed` proxy
  keys.py                key notation
  text/store.py          TextStore and the chunked implementation
  text/buffer.py         Buffer, change pipeline, files
  text/marker.py         Marker, Cursor
  selection.py           Selection, SelectionSet, jump list, kill ring
  text/spans.py          span layers
  text/undo.py
  syntax/table.py        Syntax, word classification
  syntax/scan.py         the scanner and its line-state cache
  syntax/tree.py         tree-sitter adapter, byte offsets, queries (optional)
  syntax/buffer.py       BufferSyntax, choosing between the two
  options.py  hooks.py  commands.py  keymap.py  modes.py
  dispatch.py            key resolver, command tasks, the lane, cancellation
  minibuffer.py  completion.py
  snippets/              snippets: the body's parser, the registry, the files (TYPING.md 3)
  words.py               the words of open text that complete a word (TYPING.md 4)
  spell/                 words to check, dictionaries, the Hunspell reader (TYPING.md 5)
  lsp/                   the client of language servers: frames, positions, edits, a server's life (LSP.md)
  window.py              views, the window tree, panels, placement by role
  display/view.py        builds lines of runs from text, spans and providers
  display/faces.py
  rpc/transport.py  rpc/protocol.py  rpc/api.py  rpc/ui.py
  live/evaluate.py  live/patch.py  live/source.py
  debug/pause.py         monitoring callbacks, ownership hand-over, debug loop
  debug/breakpoints.py  debug/ui.py  debug/status.py
  dap/                   the client of debug adapters: a user's program under a debugger (DEBUG.md)
  trust.py               what the user agreed to run from a project's file
  clipboard.py           kill ring, clipboard requests
  macros.py              steps, recording and replaying a macro, Python for one (7.6)
  registers.py           registers: text and positions (7.6)
  bookmarks.py           bookmarks and `bookmarks.json` (7.6)
  proc.py  timers.py     processes and timers (section 11)
  output.py              a program's output: colours, and the places it names (11.4)
  terminal/screen.py     a terminal's screen: the emulator (TERMINAL.md)
  terminal/keys.py       what a terminal sends for keys, pastes and the mouse
  terminal/term.py       a program on a pseudo-terminal, shown in a buffer
  journal.py             the recovery journal (11.1)
  disk.py                files that change on disk are read again (11.2)
  project.py             project settings (section 6)
  startup.py             single-file extensions and the init file
  paths.py               where things are on disk (DISTRIBUTION 5)
  safeio.py              reading small files a project supplies, without waiting
  vcs.py                 the git branch a file is on
  workspace.py           projects: several directories open at once (WORKSPACE.md)
  workbench.py           what a frontend that draws the frame around the main area is told
  ext/                   extensions (EXTENSIONS.md)
    manifest.py  lock.py   extensions.toml and extensions.lock
    environment.py         the extensions environment; resolving and installing with uv
    registry.py            what is installed; lazy loading, disabling, reloading
    wheel.py  cli.py       writing a wheel by hand; `rig ext`
  std/                   standard commands, written only against the public API
    movement.py  editing.py  cursors.py  files.py  windows.py  help.py
    evalcmds.py
  modes/fundamental.py  modes/text.py  modes/python.py
  modes/queries/python/  highlights.scm  textobjects.scm  indents.scm
  frontends/monolayout.py  monospace layout of lines of runs; answers layout.*
  frontends/tui.py         reference terminal frontend, built on monolayout
  testing/               headless client and fixtures (`rig.testing`)
tests/
frontend/                the Electron application (FRONTEND.md)
packaging/               build and signing scripts (DISTRIBUTION.md)
```

Dependencies: none at run time. The protocol uses the standard library's
`json`, and the terminal frontend takes character widths from `unicodedata`.
`tree-sitter`, optionally, from stage 6; `hypothesis`
and `pytest` for tests. Typed throughout and checked in strict mode.

The terminal frontend and its layout module are inside the package because
the wheel ships them (DISTRIBUTION.md 3.1). Development uses `uv` for
environments and locking, `pyright` in strict mode, and `ruff` for linting
and formatting.

Every required dependency with a C extension must ship a free-threaded build
(D13). Importing one that does not makes CPython turn the GIL back on for
the whole process, so CI fails if the GIL is found enabled after startup
with no optional packages loaded. `tree-sitter` is optional (D21). If loading
it re-enables the GIL the engine still runs correctly, loses parallelism in
worker threads, and reports the fact in `*messages*`.

## 13. Implementation stages

The engine has eight stages, 0 to 7. Each ends with something that can be
run and checked using only the terminal frontend, so the engine can be built
and used to completion without any Electron work. The Electron frontend is a
parallel track, described after the stages.

**Stage 0: skeleton and RPC.** Package, `Editor`, reader thread, JSON-RPC
framing, `engine.api_info`, `engine.eval`, the error wrapper, a Python test
client. *Runnable:* start the engine on a socket, connect from a script,
evaluate `1 + 1`, and observe that an exception comes back as an error
without killing the engine.

**Stage 1: text core.** `TextStore`, `Buffer`, markers, `Cursor`, the
grapheme boundary functions, span layers, undo, change hooks, file read and
write. *Runnable:* over `engine.eval`, open a
file, edit it, undo, save. Property tests compare the store, markers and
undo against a naive `str` model under random edits.

**Stage 2: display and the terminal frontend.** One window, the view builder,
faces, `ui.attach`, `redraw` with `lines`, `selections`, `modeline`, `reveal` and
`flush`, viewport reports, the gutter, margins and tab stops, acknowledgement pacing, `reset`, `ui.resync` and reattaching to a frame. `frontends/monolayout.py` lays out lines of runs in
character cells (wrapping, wide characters, scrolling) and answers the
`layout.*` requests; `frontends/tui.py` draws its result. Hard-wired self-insert
and cursor movement. *Runnable:* view and type into a file in a terminal.
The headless test client uses the same layout module, so tests can assert on
what would be displayed.

**Stage 3: the command system.** `@command`, command tasks and the lane,
argument resolution, keymaps and the key resolver, the dispatcher, options,
hooks, the ownership record on every registry (D30), minibuffers (in the
prompt area and inline) with completion and
history, messages, prefix arguments, cancellation and interrupt, the
background task list, `*messages*`, syntax tables and the scanner, the kill ring and clipboard messages,
selection sets with per-selection
dispatch, the jump list, and the standard commands for movement, selecting,
adding and removing cursors, killing and yanking, files, buffers and running
a command by name. `ed.show` with roles, every role placed in the main area
until panels arrive in stage 6. The context rules of 7.7. The remaining
input messages (`input.text`, `input.paste`, `input.mouse`, `input.drop`),
the menu registry and `menu` event, and `new_frame` with `ui.open_frame`.
*Runnable:* a usable minimal editor in which a deliberately slow command
leaves the display live, keeps typed-ahead keys in order, and is cancelled by
`C-g`; typing with three cursors edits three places and undoes in one step.

**Stage 4: live evaluation.** The evaluation pipeline, in-place patching,
`linecache` registration, `keep`, the eval commands, the traceback buffer,
the scratch buffer, `describe_*` and `find_source`. *Runnable:* from the
scratch buffer, redefine a built-in command and rebind a key, and see both
take effect on the next keystroke; jump to the source of any command.

**Stage 5: debugger.** The debug loop and ownership hand-over, reply routing
by loop, `sys.monitoring` breakpoints as spans, `breakpoint()`, stepping
including across `await`, the `*debug*` buffer and commands, evaluation in a
frame, post-mortem inspection. *Runnable:* set a breakpoint in a built-in
command, press its key, step through it while scrolling other buffers, change
a local, continue.

**Stage 6: modes and annotations.** Major and minor modes with their syntax
tables, decoration providers, scanner-based highlighting for
every mode, the tree-sitter layer and Python queries where the binding
loads, the expression, selection-expanding, comment and indentation
commands, incremental search with `add_next_match` and `select_all_matches`, window splits, and panels: docked
and floating, with tabs, and the default placement table. Paragraph
attributes on lines, and resources with inline images. *Runnable:* highlighted Python with
structural selection and search, a cursor on every match of a word, and the
same session with tree-sitter uninstalled.

**Stage 7: processes and startup.** Timers, processes, the user init file,
single-file extensions from the user's directory, project settings (D31),
and the crash-recovery journal for unsaved buffers. *Runnable:* a shell command's
output streamed into a buffer; configuration that survives restart.

### 13.1 Parallel tracks

The other four documents have stages of their own. Each can start once the
engine stage it needs is done, and none of them holds up the next engine
stage.

| After engine stage | Electron frontend (FRONTEND.md) | Other tracks |
|---|---|---|
| 0 | F0: shell and connection | P0: the wheel (DISTRIBUTION.md); then P1, the unsigned app, once F0 exists |
| 1 | | T0: markers and manifest (STABILITY.md) |
| 2 | F1: one view | T1: protocol version |
| 3 | F2: input and geometry | T2: deprecation machinery |
| 6 | F3: frame chrome; F4: the rest of the protocol | |
| 7 | F5: finish | X0 to X4: extensions (EXTENSIONS.md); then T4 |

The remaining distribution stages (P2 to P5) and the release checks and 1.0
freeze (T3, T5) follow once there is something to release.

There is no engine stage for "the Electron frontend". Everything the engine
does for a rich frontend is protocol work that the terminal frontend and the
headless test client also exercise, and it is assigned to stages 2, 3 and 6
above.

## 14. Verification

- **Unit and property tests** for the text core (stage 1 onward).
- **View tests:** a headless client applies `redraw` events and asserts on
  the lines of runs it holds; with the monospace layout module it can also
  assert on rows as displayed, in the manner of Neovim's functional tests.
- **Syntax tests:** every `buf.syntax` method is run against a corpus of
  well-formed files with the tree and with the scanner alone, and the two
  must agree wherever both answer; a second corpus of half-typed code checks
  that bracket matching and indentation stay sensible; byte and code point
  offsets round-trip on non-ASCII text; the whole suite passes with
  tree-sitter not installed.
- **Grapheme tests:** a corpus of combining sequences, flags, joined emoji,
  skin-tone modifiers and Indic syllables: character motion crosses each in
  one step in both directions, deletion removes it whole, and no command
  sequence leaves a selection end inside a cluster. The Unicode
  consortium's `GraphemeBreakTest.txt` for the library's Unicode version is
  run against the boundary functions.
- **Selection tests:** property tests that random command sequences leave
  the set sorted and non-overlapping; every standard editing command run
  with one cursor and with several gives the same text as doing the edits
  one at a time; undo restores every cursor; kill and yank with matching
  and mismatched counts.
- **Concurrency tests:** keys typed during a slow foreground command apply in
  order; a prompt inside a prompt; a background task editing a buffer the
  user is typing in; cancellation at each `await`; the 200 ms fallback
  interrupt for a command that never awaits.
- **Live-patch tests:** redefine a function held by a hook, a timer and a
  `from` import; redefine a class with live instances; redefine a coroutine
  command while an invocation of it is suspended; change a closure's free
  variables and check the fallback warning.
- **Latency benchmark**, `python -m rig.tools.bench`, run in CI from
  stage 3: time from an `input.key` line arriving on the reader thread to
  the `redraw` batch showing its effect being handed to the writer, for
  self-insert in a 10,000-line file. Scenarios: plain typing, typing with
  line breaks, three cursors, a line with highlighting, the top of the file,
  and a 3,000-character line. It also times each key as the client sees it,
  as a cross-check, and checks that the highlighting scenario is in fact
  highlighted. Target: 99th percentile under 5 ms on a development laptop.
  A figure for vertical motion, which includes a geometry round trip, is
  still to be added.
- **Protocol conformance:** the terminal frontend and the headless client are
  both driven by the same recorded sessions.
- **Frame tests:** two headless clients attached at once; edits in one
  appear in the other; each keeps its own cursor and viewport; closing one
  leaves the other working.
- **Placement tests:** each role lands where the table says; showing a
  buffer twice reuses its tab or window; a panel survives hide and show
  with its tabs; docking and floating round-trip; closing a tab leaves the
  buffer alive; `ed.show` does not move focus unless asked; `ed.window`
  stays a main-area window while a panel has focus.
- **Context tests:** a task started by a command reports to that command's
  frame after focus has moved; with that frame deleted it falls back to the
  most recent one; with none attached a prompt raises `NoFrame` and a
  message reaches `*messages*`; `C-g` while paused leaves the paused
  command intact.
- **Minibuffer tests:** the same editing command sequence gives the same
  text in a window and in a minibuffer; single-line never contains a
  newline; nested prompts restore focus in order; cancelling raises in the
  awaiting command; an inline minibuffer moves with edits above it; a
  completer call is cancelled by the next keystroke.
- **Prefix tests:** digits, repeated universal arguments and minus build the
  expected value; the prefix reaches the next command only and is cleared by
  `C-g`; a per-selection command sees the same value at every selection.
- **Pacing tests:** a client that withholds acknowledgements receives no
  second batch however many edits are made, then one batch that brings it
  exactly to the current state; no key is lost or reordered meanwhile;
  a geometry request forces a send; a slow client does not delay a fast
  one; a stalled client is disconnected at the queue limit and recovers by
  reattaching.
- **Reattach tests:** drop a connection mid-session and reattach: layout,
  selections and a pending prompt survive; a request awaiting the lost
  frontend fails with `FrontendGone`; an expired frame is deleted;
  `ui.resync` reproduces the same state as a fresh sync.
- **Clipboard tests:** kill reaches the client; yank prefers newer external
  text; the 500 ms fallback; piece distribution across selections.
- **Debugger tests:** pause in a synchronous and in a coroutine command;
  the display stays live and timers stay stopped while paused; step across
  an `await`; breakpoints survive re-evaluation and edits above them;
  abort unwinds and releases the lane; the owner-thread assertion never
  fires.

## 15. Risks

| Risk | Consequence | Mitigation |
|---|---|---|
| The engine cannot see layout (D5) | Vertical motion, paging and anything else geometric costs a round trip, and the engine's idea of the viewport can be stale | Geometry requests are ordered after the redraw they depend on; the round trip is local and measured by the benchmark; the common cases (`reveal`, mouse hit testing, popup placement) are delegated to the frontend outright. |
| The frontend scrolls past the lines it holds | Blank or placeholder lines during a fast scroll | The engine keeps a margin of lines either side of the viewport; the frontend estimates heights for lines it has not laid out. |
| Two frontends lay out differently | A command behaves differently in the terminal and in Electron | Commands depend on layout only through `layout.*`; the monospace layout module is the tested reference for those calls. |
| Commands interleave at every `await` | Stale positions, edits applied to text that has since changed | The lane keeps foreground commands sequential; mutation is atomic between awaits; markers and `changed_since`; a debug check that warns when a suspended command's buffer changed under it. |
| A command computes without awaiting | The loop stalls: no redisplay, no cancel request delivered | The reader-thread fallback interrupt after 200 ms; `in_thread` for heavy work; a debug warning for any loop turn over 50 ms, naming the command. |
| Pure Python is too slow for the store or the view builder | Typing lag in large or heavily decorated files | Latency benchmark from stage 3; both sit behind narrow interfaces that a native extension can replace. |
| In-place patching has edge cases | A redefinition silently does not take effect | Every fallback to rebinding produces a visible warning naming the object. |
| Interrupt cannot break a blocking C call | A runaway regex freezes the engine | Timeouts on searches started by commands; long work goes to `in_thread`. A pattern that the user types is matched in a worker thread and given up after `search_timeout` (SEARCH.md 10.2, T5). |
| One process holds all state | A crash loses unsaved work | Recovery journal in stage 7. |
| The socket evaluates arbitrary code | Any program of the same user could evaluate code in the engine: a build, a debuggee, an agent | stdio, or a 0600 Unix socket on which a connection must present a token first (4.1). The token is given to the frontend that started the engine and to no program that the engine starts. There is no TCP listener. The token does not stop a program that can read the engine's memory (4.1). |
| `tree-sitter` does not support the free-threaded build | No parse tree, or the GIL is re-enabled when it loads | It is optional (D21); the scanner covers every standard command. Rechecked on 2026-11-27 with free-threaded 3.15.2 on macOS arm64: `tree-sitter` 0.27.0 still has no prebuilt wheel, builds from source, and still re-enables the GIL on import. `tree-sitter-python` 0.25.0 still fails to import as published: its source package leaves out `src/scanner.c`; built with that file added, it loads and parses. So by default the engine does not load the binding on a free-threaded Python (the option `tree_sitter`, 5.9), and a session started with `PYTHON_GIL=0` does. Recheck when either package publishes a free-threaded wheel. Rechecked on 2026-11-28 with eleven more grammars (5.9, "Tree-sitter on this Python"): the binding is unchanged, and four grammars of twelve load as published. |
| The scanner and the tree disagree | A command behaves differently depending on whether a grammar is installed | The agreement tests in section 14; the table is the single source for delimiters in both layers. |
| A required dependency lacks a free-threaded build | The GIL is silently re-enabled, or the package will not install | Startup check in CI. Today there are no required dependencies with C extensions. |
| Free threading exposes races the GIL used to hide | Corruption if a worker thread touches editor state | D1 plus the owner-thread assertion in every mutator, enabled in tests. |
| Ownership hand-over to the debug loop is wrong somewhere | Two threads touch editor state, or neither runs | One hand-over point in one module; the assertion above; debugger tests run under the free-threaded build, where such a bug shows quickly. |
| A long pause at a breakpoint | Subprocess pipes fill and language servers time out, since nothing on the main loop runs | Stated behaviour (10.2); the modeline shows the paused state in every frame. |
| `sys.monitoring` behaves differently across CPython releases or under free threading | Missed breakpoints or wrong stepping | The mechanism is confined to `debug/pause.py`; verify on the chosen release at the start of stage 5. |
| Python and the frontend carry different Unicode versions | They disagree about a very new emoji sequence: the cursor steps through something drawn as one glyph, or the reverse | The engine is the authority for where a cursor may be; affects only sequences newer than the older of the two tables. |
| A detached frame holds a prompt, and so a command, indefinitely | That command's state lingers | Frames expire after `frame_detach_timeout`, cancelling their prompts. |
| A frontend stops acknowledging | Its display freezes while the engine carries on | The frame is marked stalled after 2 seconds and disconnected at a queue limit; reattaching gives a full sync (4.8). |

## 16. Deferred

No open question blocks stage 0. These were considered and put off:

- **Embedded frontend content.** Letting an extension place arbitrary HTML in
  a line or a whole window. Powerful in Electron, impossible in the terminal
  frontend. To be revisited when a concrete feature needs it.
- **Native text store.** Only if the latency benchmark calls for it (D10).
- **Engine lifecycle, remaining part.** Who starts the engine is settled:
  one per app instance (D29, DISTRIBUTION.md section 7). Unsaved buffers are
  kept in the recovery journal when the instance exits and offered back the
  next time, after a question (11.1).
- **Embedded languages and word segmentation** for scripts written without
  spaces (5.9).
- **Normalisation in search.** A composed `é` and a decomposed one are
  different code point sequences and do not match each other. Whether
  search should treat them as equal is a separate question from cluster
  boundaries.
- **Message framing.** Newline-delimited JSON was chosen over LSP-style
  length headers for simplicity; switching is confined to the transport.
