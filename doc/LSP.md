# Language servers

Status: built, 2026-12-02 (ALG-42), all five stages. Section 2 holds the
decisions taken. Section 13 says how what was built differs from what is
described before it, and what has and has not been verified.

Rig is a client of the Language Server Protocol. A *language server* is a
program that understands one language. The client starts it, keeps it told of
the text of each buffer, and asks it questions. The answers give completion,
diagnostics, definitions, references, hover, rename, formatting and code
actions for every language that has a server. This document assumes ENGINE.md
(4.3, 5.2, 5.4, 5.5, 7.2, 7.3, 11) and TYPING.md (3 and 4.3).

## 1. What is there already

- `ed.spawn` runs a long-lived program with pipes (`rig/proc.py`). It joins
  the program's standard error to its standard output and decodes both as
  text.
- A buffer tells its listeners of each change with a `Change`, which holds
  the text that was removed. Positions are counted in code points.
- A span carries `face`, `help` and `gutter` (ENGINE 5.4).
- A frame has one list at a place in a view's text, `Frame.show_popup`
  (TYPING 4.3). Both frontends draw it. It has items and no other text.
- `rig.snippets` reads the snippet syntax that a server sends (TYPING T1).
- `find_source` is on `M-.`, and `jump_back` on `M-,` returns from a jump.
- `rig/results.py` makes any buffer of places the one that `next_result` and
  `previous_result` step through. The project search writes such a buffer.
- A project is a `Workspace` with a root. The status bar is described by
  `rig/workbench.py`.

## 2. Decisions taken

| # | Decision | Reason |
|---|---|---|
| L1 | The client is part of the engine: `rig/lsp/` holds it, and `rig/std/lsp.py` holds its commands. The table of servers is open to extensions. | Every stage needs the popup, the status bar and the frontends, which an extension cannot change. A server for one more language is data, and data is what an extension or an option can add. |
| L2 | The client has a transport of its own on asyncio, and does not use `ed.spawn`. | A frame of the protocol is counted in bytes, so the output must not be decoded before it is split. The server's standard error is a log and must be apart from its answers. The transport uses the process group and the kill of `rig/proc.py`. |
| L3 | One server process runs for each pair of server and project root. A buffer may have several servers. Each question goes to the first of the buffer's servers that can answer it, and diagnostics are taken from all of them. | Python needs two: a type checker, which has no formatter, and `ruff`, which formats and has no definitions. The order of the table says which is asked first. |
| L4 | A server is started when a buffer that it serves is first drawn in a window. It is stopped when its project is closed and when the engine stops. | A session restores many buffers that are never looked at. A server costs seconds of start and hundreds of megabytes. |
| L5 | Positions are sent in UTF-32 where the server offers that encoding, and in UTF-16 otherwise. | UTF-32 units are code points, which a buffer counts in, so nothing is converted. UTF-16 is what every server must accept. |
| L6 | Changes are sent incrementally, where the server accepts that. They are collected, and they are sent before the next question and otherwise once the keys that are waiting have been handled. | One key then costs the making of a small dict. Several changes of one command are one message. A question is never asked of text that the server has not got. |
| L7 | An answer that would change text is dropped if the buffer has changed since the question was sent (`buf.changed_since`). The user is told, and nothing is changed. | The positions of the answer are positions of the old text. Applying half of an edit is worse than applying none. |
| L8 | A command that waits for an answer holds the lane (ENGINE 7.1), so keys typed meanwhile wait. `C-g` gives the question up and sends `$/cancelRequest`. Questions that no command asked (hover by the mouse, completion while typing) are background tasks and hold nothing. | The text cannot change under a waiting command, so its answer applies. A question that the user did not ask must never delay a key. |
| L9 | All the edits of one answer are one undo step in each buffer. They are applied from the end of the text to the start. Selections follow as markers do. | Positions before an edit are not moved by it, so no position has to be recomputed. One step undoes one rename. |
| L10 | A workspace edit changes a file that is not open by opening it in a buffer and leaving the buffer unsaved. The user is told how many buffers are unsaved. Creating, renaming and deleting files is not offered to servers. | An edit to a buffer can be looked at and undone. An edit written to a file can be neither. |
| L11 | `popup_show` gains an optional last argument, a dict with `doc`: text that is drawn beside the list. A popup with no items and a `doc` is text alone, which hover and signature help use. | A frontend that does not look at the argument draws the list as before. One element serves the completion list, its documentation, hover and signatures. |
| L12 | A buffer with a server has the minor mode `lsp`. The mode's keymap has the keys of the client. `M-.` there is `lsp.definition`, and `M-.` elsewhere stays `find_source`. | The keymaps of minor modes are asked before the global one (ENGINE 7.2), so no command chooses between the two. The keys are taken only where they work. |
| L13 | Completions with snippet text are accepted, and are put in the text by `rig.snippets`. | ALG-39 is built and reads the same syntax (TYPING T1). |
| L14 | Documentation is asked for as plain text, and as Markdown only if the server has nothing else. Markdown is shown as its source. | The popup draws text in one face. Rendering Markdown there is a change of its own. |
| L15 | The first table has `basedpyright` or `pyright`, and `ruff`, for Python; `typescript-language-server` for TypeScript and JavaScript; `rust-analyzer`; `gopls`; and `clangd` for C and C++. Rig installs none of them. | These are the ticket's proposal. A server that is missing is reported once, with the command that installs it. |
| L16 | The environment variable `RIG_LSP=0` makes `lsp_enabled` false by default. The engines of the tests and of the smoke test are started with it. | A test must not start whichever servers the machine happens to have. The tests of the client turn the option on, with a server of their own. |

## 3. The client

### 3.1 Framing and transport

`rig/lsp/framing.py` is pure. `encode(message)` gives the bytes of one frame:
a `Content-Length` header counted in bytes, a blank line, and the JSON in
UTF-8. `Decoder.feed(data)` takes bytes as they arrive and returns the
messages that are complete. A frame may arrive in several pieces, and several
frames in one piece. A header that is not understood ends the connection with
an error, since nothing after it can be trusted.

`rig/transport.py` starts the program with three pipes (L2). One task
reads standard output into the decoder, and one reads standard error into the
log. Both are listed in `ed.tasks` under a name that the status bar does not
show. Writes are queued by asyncio and sent in order. A server that leaves
64 MB unread has stopped reading, and is killed.

A debug adapter has the same frames, so the client of `doc/DEBUG.md` uses
the framing and this transport. The transport takes the kind of program as
a parameter, for the names of its tasks and for its messages.

### 3.2 The life of a server

`rig.lsp.Client` is one running server. Its states are `starting`, `running`,
`stopping` and `stopped`.

1. The program is started in the project's root. `initialize` is sent with
   the root, the capabilities of section 3.6 and `processId`.
2. The server's capabilities are kept. `initialized` is sent, and every
   buffer that was waiting is opened.
3. On `lsp.restart`, on `lsp.stop` and on the closing of the project,
   `shutdown` is sent and then `exit`. A server that has not exited two
   seconds later is killed. When the engine stops, its servers are killed
   with it, as every program that it started is.

A buffer that asks for a server while it is starting waits for it. Questions
asked of a server that is not running fail with a message that names it.

**A project that is opened around a file.** A file that is in no project has
servers that run in its own directory. When a project that holds the file is
opened, the file's buffer is moved to servers that run in the project's root,
and the servers that have no buffer left are stopped. A server that already
runs in the directory that is the project's root goes on, and is the
project's from then on: its diagnostics are counted with the project's, and
it is stopped when the project is closed.

**A server that dies.** Its diagnostics are removed and its buffers are no
longer told of. If it had run for half a minute or more, it is started again
once. Otherwise it stays stopped, and the user is told its exit status and
that `lsp.restart` starts it and `lsp.log` shows what it wrote.

**A server that is not installed.** The table gives each server the command
that installs it. The first buffer that needs a missing server causes one
message, such as "rust-analyzer is not installed: rustup component add
rust-analyzer". It is not said again until `lsp.restart`.

**What a server asks of the client.** `workspace/configuration` is answered
with the server's settings from the table. `client/registerCapability` and
`client/unregisterCapability` change what the server is taken to be able to
do. `window/workDoneProgress/create` is accepted. `workspace/applyEdit`
applies a workspace edit (section 9.2). `window/showMessage` is a message to
the user, and `window/logMessage` goes to the log. Any other request is
answered with the error `MethodNotFound`.

### 3.3 Documents

A buffer is *attached* to a client when it has a file, its major mode is one
that the server serves, and its file is under the client's root. A file that
is in no project has servers of its own, which run in the file's directory
and are stopped when the last buffer of that directory is killed. `didOpen` is
sent with the whole text, the language's id and version 1. `didClose` is sent
when the buffer is killed, when its mode changes and when the `lsp` mode is
turned off in it. `didSave` is sent after a save, with the text if the server
asked for it. A buffer whose file is renamed is closed under the old name and
opened under the new one.

Each attached buffer has a listener. For each `Change` it works out the range
of the old text in the server's units, from the text before the change's
start, which the change did not move, and from the text removed. The range
and the new text are added to the document's waiting changes (L6). `flush`
sends them as one `didChange` with the next version. A server that takes only
whole documents is sent the whole text.

### 3.4 Positions

`rig/lsp/positions.py` is pure. A position of the protocol is a line from 0
and a count of units into the line. With UTF-32 the count is the buffer's
offset. With UTF-16 each character outside the Basic Multilingual Plane
counts as two.

- `units(text, encoding)` is the length of a string in units.
- `to_units(line_text, offset, encoding)` and `from_units(line_text, units,
  encoding)` convert within a line. A count that falls inside a surrogate
  pair is moved to the start of the character. A count past the end of the
  line is the end of the line, and a line past the last is the end of the
  text, as the protocol says.

Only the line concerned is read, so a conversion costs the length of a line.

### 3.5 Requests

```python
result = await client.request("textDocument/hover", params, timeout=None)
client.notify("textDocument/didSave", params)
```

`request` flushes the waiting changes of every document first. It raises
`LspError` if the server answers with an error, if it exits, or if it has
not answered within `lsp_timeout` seconds. If the caller is cancelled, the
server is sent `$/cancelRequest`.

### 3.6 What the client says it can do

The capabilities sent are those that are built, and no others. They are added
stage by stage. At the end they are: incremental synchronisation and
`didSave`; `publishDiagnostics` with versions; hover and completion
documentation as plain text then Markdown; completion with snippets, label
details, and `resolve` of documentation and of additional edits; signature
help with the offsets of parameters; definition, declaration, type
definition and implementation with links; references; rename with
`prepareSupport`; formatting and range formatting; code actions with
literals, `resolve` and disabled actions; `workspace/applyEdit`,
`workspace/executeCommand`, `workspaceEdit` with
`documentChanges` and no resource operations; `workspace/configuration`;
`workspaceFolders`; work-done progress; and the position encodings of L5.

### 3.7 The table of servers

```python
from rig import lsp

lsp.register(
    lsp.Server(
        "gopls",
        commands=[["gopls"]],
        modes={"go": "go"},
        install="go install golang.org/x/tools/gopls@latest",
    )
)
```

A `Server` has a name, one or more command lines of which the first whose
program is found is run, the modes that it serves with the language id sent
for each, the command that installs it, and optionally `settings` and
`initialization_options`. `lsp.register` adds or replaces one, and an
extension that registers one is its owner (EXTENSIONS 5). When the owner is
unloaded, the server is taken out of the table and every process of it is
stopped. A server that is registered while buffers of its modes are open is
started when one of them is next drawn.

Three options change the table without code.

| Option | Type | What it does |
|---|---|---|
| `lsp_enabled` | bool | Whether servers are started at all. True, but for L16. |
| `lsp_servers` | dict | For a mode, the names of the servers to run in place of the table's, in order. An empty list means none. |
| `lsp_commands` | dict | For a server, the command line to run in place of the table's. |

The servers of a buffer are those of the table that serve its mode, in the
order in which they were registered, unless `lsp_servers` names others.

### 3.8 The log, and the commands of the client

Each client keeps the last 2 000 lines of what its server wrote to standard
error and of its `window/logMessage`s. With the option `lsp_log_messages` it
also keeps every message sent and received, each cut to 2 000 characters.

| Command | What it does |
|---|---|
| `lsp.restart` | Stops the servers of this buffer and starts the servers that the options name now, with the commands that they name now. |
| `lsp.stop` | Stops the servers of this buffer. They start again with `lsp.restart`. |
| `lsp.log` | Shows the log of this buffer's servers in a buffer, which grows as they write. |
| `lsp.status` | Says which servers this buffer has and the state of each. |
| `lsp_mode` | Detaches this buffer from its servers, or attaches it again. |

The modeline shows `lsp`, and after it the name of a server that is starting
or has failed.

## 4. Diagnostics

A server sends `textDocument/publishDiagnostics` for a file, whether or not
the file is open. The client keeps the list for each file of each server.

**In a buffer.** `rig/lsp/diagnostics.py` turns each diagnostic into a span
of the layer `diagnostics`. The pure part gives, for a diagnostic, its range
in the buffer, its severity and its message. A range that is empty is widened
to the word at that place, or to one character, so that it can be seen.

| Severity | Face | Gutter |
|---|---|---|
| error | `diagnostic-error`, an underline in the theme's `error` | `●` in face `error` |
| warning | `diagnostic-warning`, an underline in `warning` | `●` in face `warning` |
| information | `diagnostic-info` | `●` in face `info` |
| hint | `diagnostic-hint` | none |

The span's `help` is the message, with the server's name and the code. The
gutter column is `diagnostics`, placed after the line numbers. A line with
several diagnostics shows the mark of the most severe. Diagnostics that were
sent for a version of the document older than the present one are kept, and
their spans follow the text as markers do, until the server sends the next.

**At the cursor.** After each command, if the primary cursor is on a
diagnostic that was not the one shown last, its message is shown in the
status bar.

**Stepping.** `lsp.next_diagnostic` and `lsp.previous_diagnostic` move in the
buffer. `lsp.diagnostics` writes the buffer `*diagnostics*`, which lists
every diagnostic of the project by file, and makes it the results buffer, so
`next_result` and `previous_result` go through them from any window. The list
is written again when diagnostics arrive while it is shown.

**The status bar.** At the right, before the mode, the counts of the
project's errors and warnings are shown as `✕ 2 ⚠ 5`. A click runs
`lsp.diagnostics`. Nothing is shown when both are zero.

## 5. Definitions and references

`lsp.definition` (`M-.`) asks for the definition of the name at the cursor.
One place is gone to with `open_location`, which leaves an entry in the jump
list, so `M-,` returns. Several places are listed as references are.
`lsp.declaration`, `lsp.type_definition` and `lsp.implementation` are the
same with the other three questions, for a server that answers them.

`lsp.references` (`M-?`) writes the buffer `*references*` in the form of the
project search's results: a heading for each file and a line for each use,
with the text of the line. It becomes the results buffer. The text of a line
is read from the open buffer, or else from the file.

## 6. Hover

`lsp.hover` (`C-c l h`) asks for the documentation of the name at the cursor
and shows it in a popup of text there (L11). Any command closes it.

A frontend with a mouse sends `input.hover(view, line, offset)` when the
pointer has rested on text for 600 milliseconds, and `input.hover(view, 0,
0)` when it then moves away, a button or a key is pressed, or the wheel
turns. The engine runs the hook `mouse_hover` for both. The client answers
the first with the same popup at that place, as a background task (L8), and
the second by hiding that popup if it is still the one shown. A popup that a
command opened is neither replaced nor hidden by the mouse. Nothing is asked
about a place that has no name and no diagnostic, and the pointer is answered
only in the view that has the keyboard.

The popup starts with what a server says is wrong at the place, if anything
is, so a diagnostic can be read without moving the cursor to it.

## 7. The popup

```python
frame.show_popup(view, pos, items, selected=0, *, keymap=None, on_close=None, doc="")
popup.doc = "..."; frame.popup_changed()
```

`doc` is sent as `{"doc": text}` in the last argument of `popup_show` (L11).

- **Electron.** The documentation is a block beside the list: to its right
  if it fits there or there is more room there, and otherwise to its left. It
  is at most 62 columns wide and 18 lines tall, and the rest is cut. With no
  items it is the whole popup, placed as a list is.
- **Terminal.** The documentation is drawn to the right of the list where
  there are 30 columns for it, and is left out otherwise. With no items it is
  drawn in the list's place, wrapped to the width, at most 12 rows.

## 8. Completion and signature help

`lsp.complete` (`C-M-i`) asks for the completions at the cursor and shows
them in the popup, anchored at the start of what is being completed.

- **Each line** has the candidate's label, and as its note the kind (function,
  class, variable, and so on) and the server's detail.
- **Typing** while the list is shown narrows it. The candidates are matched
  against what is between the anchor and the cursor, by the server's
  `filterText`, and the list closes when none matches or the cursor leaves
  the word. A list that the server called incomplete is asked for again,
  also when nothing of it matches, and the list is hidden until the answer
  comes.
- **The keys** are `<down>`, `<up>`, `C-n` and `C-p` to choose, `<return>` and
  `<tab>` to accept, and `<escape>` and `C-g` to close. Any other command
  that is not typing closes the list and does what it always does.
- **The documentation** of the chosen candidate is beside the list (section
  7). It is asked for with `completionItem/resolve` when the candidate is
  chosen, if the server did not send it.
- **Accepting** applies the candidate's text edit, or puts its text in place
  of the word. Both ends of the edit's range are used, so a candidate that
  is asked for in the middle of a name replaces the rest of the name too.
  Snippet text starts a snippet session (L13). Additional edits, such as an
  import, are applied in the same undo step, after `resolve` if they were
  not sent. If the buffer changed while `resolve` was awaited, the
  additional edits are dropped (L7).
- **The ranges of an answer are places in the text as it was** when the
  server was asked. `positions.Then` follows the buffer from the question
  on. While the only change is what was typed at the place asked about, it
  gives each range its place in the text as it is. After any other change
  the places are not known. The candidate then goes in place of what was
  typed of the name, its additional edits are left out with a message, and
  the next key that is typed asks the server for the list again.
- **With several cursors** the candidate is put at the primary cursor by its
  edit, and its text is put at each other cursor that has the same word
  before it. For a snippet that text is the snippet with its stops filled
  in with their defaults.

With `lsp_complete_while_typing`, which is off, the list opens by itself
after a word character or one of the server's trigger characters is typed.
The question is a background task (L8), and its answer is dropped if the
text or the cursor has moved on, or if any command but typing has run since,
`C-g` among them.

**Signature help.** When one of the server's signature trigger characters is
typed, and on `lsp.signature` (`C-c l s`), the signature of the call at the
cursor is shown in a popup of text, with the parameter that is being typed
between `[` and `]`. It is asked for again as the arguments are typed, and it
closes when the server has no signature for the place. A frame has one popup,
so the completion list takes its place while that is open.

## 9. Rename, formatting and code actions

### 9.1 Text edits

`rig/lsp/edits.py` is pure. `ordered(edits)` gives the edits of one document
in the order in which they are applied: from the last position to the first,
and edits at the same position in the reverse of the order given, which
leaves their texts in the order given. Edits that overlap are refused, and
nothing is applied. `apply(buffer, edits, encoding)` converts and applies
them in one undo step (L9).

### 9.2 Workspace edits

A workspace edit names documents and the edits of each. A document that is
open is edited in its buffer. One that is not is opened first (L10). Before
anything is changed, every document's version is checked against the version
that the edit names, and every buffer is checked for being writable. If one
check fails, nothing is changed anywhere.

### 9.3 The commands

| Command | Key | What it does |
|---|---|---|
| `lsp.rename` | `C-c l r`, `<f2>` | Asks for the new name, with the present name as the default, and applies the server's workspace edit. `prepareRename` is asked first where the server has it, so a place that cannot be renamed is refused before the question. |
| `lsp.format` | `C-c l f` | Formats the selection if there is one and the server can, and the buffer otherwise. It uses the buffer's `tab_width` and `indent_tabs`. |
| `lsp.code_action` | `C-c l a` | Lists the server's actions for the selection, or for the cursor and the diagnostics there, in a popup at the cursor. `<return>` applies the chosen one: its edit, then its command. |

With `lsp_format_on_save`, which is off and which a project may set,
`files.save` formats the buffer before it writes. `files.save` runs the hook
`about_to_save` for this, whose functions may be coroutines. A server that
does not answer within two seconds is not waited for, and the file is saved
as it is.

A formatter often answers with one edit that replaces the whole text.
`edits.narrowed` turns a replacement into edits of only the characters that
differ: first by the lines that are the same, and then within the lines that
are not. A cursor or a mark in a line that was formatted then stays in its
word.

## 10. Where things are

| File | Holds |
|---|---|
| `rig/lsp/framing.py` | Frames: pure. |
| `rig/lsp/positions.py` | Positions and ranges: pure. |
| `rig/lsp/edits.py` | The order of text edits: pure. |
| `rig/lsp/diagnostics.py` | Diagnostics as spans, and the list. |
| `rig/transport.py` | The process and its pipes. It was `rig/lsp/transport.py` until agents used it too (ACP 17). |
| `rig/lsp/client.py` | One server: its life, its documents, its requests. |
| `rig/lsp/servers.py` | `Server`, the table, and the options that change it. |
| `rig/lsp/__init__.py` | Which clients run, and which buffers each has. |
| `rig/std/lsp.py` | The mode, the commands and the keys. |
| `tests/lspkit.py`, `tests/data/lsp/fake_server.py` | The fake server of the tests. |

## 11. Stages and verification

1. **The client.** Sections 3.1 to 3.8.
2. **Diagnostics.** Section 4.
3. **Definitions, references and hover.** Sections 5 to 7.
4. **Completion and signature help.** Section 8.
5. **Rename, formatting and code actions.** Section 9.

Unit tests cover the frames, positions with characters outside the Basic
Multilingual Plane, the order of edits, and diagnostics as spans. Tests with
a running engine use a fake server, a Python program run as a real child
process, which follows a script of what to answer and records what it was
sent. They cover start and stop, a server that dies, a server that is
missing, changes kept in step, and each feature. One test runs a real
`pyright` and is skipped where there is none. The smoke test covers a
diagnostic's mark and the completion popup. The latency benchmark is run with
a server attached.

## 12. Risks and open questions

| Risk | What is done |
|---|---|
| A server that is slow delays keys | Only a command that the user ran waits (L8), and `C-g` ends the wait. Changes are written to a queue and never awaited by a key. |
| A server that floods its pipe | The reader takes frames as fast as they come. Diagnostics for a file are applied once for each pass of the loop, the last ones winning. |
| A pause in the debugger | Nothing on the main loop runs, so a server may time out (ENGINE 15). After the pause, a request that timed out is reported like any other. |
| A buffer and its server disagree about the text | Each `didChange` carries a version. `lsp.restart` opens every document again from the buffer's text. |
| A project's settings file could name a program to run | `lsp_commands` and `lsp_servers` are not accepted from a project's `.rig/settings.toml`. |

Open: whether a server's document symbols should replace the outline (ENGINE
F8). It is not part of this ticket's stages, and it is not built.

## 13. As built

All five stages were built as described, with the differences below.

### The client

- **Servers of a file that is in no project.** They run in the file's own
  directory, and are stopped when the last buffer of that directory is
  killed. The servers of a project are stopped only when the project is
  closed.
- **A number for `textDocumentSync`.** A server that describes how it takes
  changes with a number, and not with an object, is told of saves as well as
  of opening and closing. Other clients read the number in the same way.
- **`rig/lsp/shape.py`** is one more file than section 10 lists. It gives an
  empty object or list in place of what a server sent in another shape.
  **`rig/lsp/answers.py`** is another: it holds the pure functions that turn
  an answer into what a command shows.
- **`lsp.status`** and **`lsp.stop`** are two more commands than the ticket
  asks for.
- **The log is one buffer**, `*lsp-log*`, for the servers of the buffer that
  `lsp.log` was run in. Each line has the name of its server.
- **A file that is renamed in the file tree** is closed under its old name
  and opened under its new one, as one that is saved under another name is.

### Diagnostics

- **Tags and related information are not asked for.** A diagnostic that is
  marked as unnecessary or deprecated is drawn like any other of its
  severity.
- **At most 2 000 diagnostics** of one server are marked in one buffer, the
  most severe first.
- **The list is written again** 0.2 seconds after diagnostics arrive, and
  only while a window shows it.

### Definitions, references and hover

- **`lsp.declaration`, `lsp.type_definition` and `lsp.implementation`** are
  on `C-c l D`, `C-c l t` and `C-c l i`.
- **Markdown loses its fences.** Documentation that a server sends as
  Markdown is shown as its source, without the lines that fence code and
  without the backslashes that escape punctuation (L14).
- **Hover by the mouse is in the Electron frontend only.** The terminal
  frontend does not follow the pointer.

### Completion and signature help

- **`insertReplaceSupport` is not declared.** A server that sends both
  ranges all the same has its candidate inserted, and not put in place of
  the text after the cursor.
- **Typing chooses the best candidate again.** The chosen candidate is kept
  only when the server sends a new list for one that was incomplete.
- **A list of one candidate that is typed already is not shown.**
- **At most 100 candidates are listed** at once. Typing brings the others.
- **Accepting waits at most a second** for `completionItem/resolve`. After
  that the candidate is put in without its additional edits.
- **A candidate's `command` is not run.** Most of them are commands of the
  client that sent the server its name, such as one that opens the list
  again.
- **The signature popup is under its line**, as every popup is, and not
  above it.

### Rename, formatting and code actions

- **A file that is opened for an edit and is not changed by it is closed
  again.**
- **Code actions are asked of every server** of the buffer that offers them,
  and the list says which server offers each when there are several.

### What the first run in a window found

- **A capability that is an empty object was read as absent.** A server
  says `"completionProvider": {}` when it completes and has no more to say.
  The smoke test's server did, and no completion was offered. `Client.can`
  now takes anything but nothing and `false` as yes, and a test has it.

### What the review found

Greptile's review of pull request 14 found fourteen faults. Each is fixed,
and each fix has a test in `tests/test_lsp.py` that fails without it. Its
second review found one of the fixes incomplete, and that is fixed too.

- **Accepting used only the start of the candidate's range**, and replaced
  up to the cursor. `foobar` completed after `fo` kept `obar`. Both ends are
  used now.
- **An additional edit at the start of the candidate was deleted** by the
  candidate's own replacement, as an import is when the name starts the
  file. The other edits are now made from the end of the text to its start,
  and the candidate's range is moved by the edits before it.
- **The ranges of a candidate were read in the text as it was when it was
  accepted**, although the server had been asked before more was typed.
  `positions.Then` (section 8) carries them over, or says that they cannot
  be.
- **An incomplete list was closed when nothing of it matched**, and the
  server was not asked again. It is now hidden and asked for again.
- **A list that typing had asked for could open after `C-g`.** Each such
  question is now given up by any command that is not typing. The
  parameters of a call had the same fault and the same fix.
- **A `file:` URI was unescaped twice**, so `a%2520b` named `a b` and not
  `a%20b`.
- **The terminal frontend wrote a server's text to the terminal as it
  came.** Documentation, labels and details could hold an escape sequence.
  Control characters are now drawn as a caret and a letter.
- **`lsp.restart` started the old command line again**, and kept a server
  that `lsp_servers` no longer named.
- **A file that was open before its project kept the server of its own
  directory.** The second review found the fix incomplete. A server that
  already ran in the directory that became the project's root was still
  counted as the server of no project. It is the project's now.
- **A server whose registration was removed went on running.**
- **The list of diagnostics took a server's count of units as a column.**
  It is converted with the line's text and the client's encoding, as a
  reference's is.
- **`lsp.code_action` asked no server** when it was run while the server
  was starting, and said that nothing was offered.
- **The other cursors got a snippet's source**, such as `range(${1:stop})$0`.
- **The terminal frontend measured documentation in characters.** Rows are
  now wrapped, cut and padded by the columns that a terminal gives each
  character.

### Verified

- `tests/test_lsp.py` passes: 79 tests, most of which run an engine with
  the fake server as a real child process. The fake server works out positions
  with code of its own, and the tests compare the text that it holds with
  the buffer's after typing, undo and edits around characters outside the
  Basic Multilingual Plane.
- With `pyright` 1.1.414 and `ruff` 0.17.6 on the path, the two tests that
  use real servers pass: diagnostics, definition, hover, references,
  completion and rename with `pyright`, and diagnostics, formatting and a
  code action with `ruff`. They are skipped where the servers are not
  installed.
- By hand, Apple `clangd` 21 was started for a C file. It chose UTF-32, and
  its diagnostic, definition and hover were right after a character outside
  the plane.
- The whole suite passes with `-n auto`: 1 733 passed and 111 skipped,
  with `main` merged in after ALG-36 landed and the review's fixes made.
  `test_commands.py::test_c_g_cancels_a_waiting_command_and_discards_typed_ahead`
  fails when it is run alone, on `main` as well as here.
- The frontend's unit tests and `npm run typecheck` pass, with new tests for
  the place of the text beside a list and for the popup's new argument.
- The smoke test passes, with three new checks: `lsp.diagnostic_mark`,
  `lsp.hover_by_the_mouse` and `lsp.completion_popup`. One run of it failed
  in `gateC.vertical_motion_within_budget`, which measures time, while other
  work kept every core busy. The next run, on a quiet machine, passed.
- The latency benchmark has a new option, `--server`, which attaches a
  language server to the file that is typed in. A key takes 0.4 to 0.5 ms at
  the median with no server, with the fake server and with `pyright`, and
  the 99th percentile stays under 3 ms. A burst of 2 000 keys takes 0.30 ms
  a key with no server and 0.35 ms with one.
- Gate D evaluates all 59 modules twice with no fallback to rebinding, and
  its run of the suite on every core passes. An earlier run failed once in
  `test_debug.py::test_an_engine_that_is_paused_still_exits_when_told`,
  which passes when it is run alone against re-evaluated engines.
- `ruff check`, `ruff format` and `pyright` are clean, and the manifest is
  current.

### Not verified

- `typescript-language-server`, `rust-analyzer` and `gopls` have not been
  run. They are not installed on the machine that this was built on.
- The popup of text in the terminal frontend has not been looked at in a
  real terminal. A test covers the rows that it is cut into.
- A server that is started again after it has run for half a minute is
  tested by changing the time that it is taken to have started at.
- A pause in the debugger while a server waits has not been tried.
- The engine's tests are not run by CI at present (ALG-27), so the tests
  above ran on one machine, under macOS.
