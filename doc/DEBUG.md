# Debugging the user's programs

Status: built (ALG-43). Section 12 says what was built, what was verified
and what was not.

The ticket: the editor's debugger pauses the editor's own Python and cannot
run a user's program. A client for the Debug Adapter Protocol gives
debugging for every language that has an adapter: `debugpy` for Python,
`lldb-dap` for C, C++ and Rust, and `dlv` for Go. Emacs has GUD, Vim has
Termdebug, and VS Code has its Debug view over this protocol.

## 1. What is there already

- `rig/debug/pause.py` pauses the engine's own code with `sys.monitoring`
  (`doc/ENGINE.md` section 10). This document calls it the *editor's own
  debugger*.
- `rig/debug/breakpoints.py` keeps a breakpoint as a span in the layer
  `debug` of the source buffer, with a mark in the gutter.
- `rig/debug/ui.py` marks the paused line in the layer `debug-line`, and
  lists the stack and the locals in the buffer `*debug*`, which has the role
  `debug` in the bottom panel. Its commands are `debug.step`, `debug.next`,
  `debug.out`, `debug.continue`, `debug.up`, `debug.down`, `debug.abort` and
  `debug.toggle_breakpoint`.
- `rig/lsp/framing.py` and `rig/lsp/transport.py` run a program and exchange
  frames with it. A frame of the Debug Adapter Protocol has the same form.
- `rig/output.py` adds a program's output to a buffer and makes links of the
  places that the output names (ENGINE 11.4).
- `ed.spawn` runs a program on pipes, and `rig/terminal/` runs one on a
  pseudo-terminal (`doc/TERMINAL.md`).

## 2. Words

- An *adapter* is a program that speaks the Debug Adapter Protocol and
  controls a debugger for one language.
- A *session* is one adapter and the one program that it debugs, from
  `debug.start` until the program ends or `debug.stop`.
- A *configuration* says what a session runs: the program, its arguments,
  its directory and its environment.
- The *debuggee* is the user's program under the adapter.

## 3. Decisions

| # | Decision |
|---|---|
| G1 | The client is a package of its own, `rig/dap/`. It shares the framing and the process transport with the language-server client, and nothing else. |
| G2 | The editor has at most one session at a time. `debug.start` refuses while one runs. |
| G3 | The debugger's commands and keys act on the editor's own debugger while it is paused or inspecting, and otherwise on the session. Section 4 gives the reason. |
| G4 | The modeline and the status bar name what is paused. `[paused]` and `[inspecting]` are the editor's own debugger. `[NAME paused]` is the session that runs the configuration NAME. |
| G5 | A session never stops the editor. Only the editor's own debugger hands the editor to the debug loop. |
| G6 | A configuration from a project's file is shown in full and asked about before its first run, and again whenever it changes. |
| G7 | The launch files of VS Code (`.vscode/launch.json`) are not read. Section 6.4 gives the reasons. |
| G8 | `debugpy` is taken from the extensions environment, the engine's own Python or the project's Python, in that order. Every other adapter is found on `PATH`. |
| G9 | The client runs the debuggee itself when the adapter allows it, on pipes by default and on a terminal of the editor when the configuration asks. |
| G10 | A breakpoint is sent to the adapter when its file is not the editor's own code. The option `debug_own_code` sends those of the editor's own files too. |

## 4. Two debuggers, one interface

### 4.1 Which one a command acts on

The *target* of a debugger command is chosen in this order.

1. The editor's own debugger is the target while it is paused or inspecting.
2. Otherwise the session is the target, if there is one.
3. Otherwise the command fails with "Nothing is paused".

The editor's own debugger comes first because nothing else can work while
it is paused. A pause freezes the main loop (ENGINE 10.2), and the session's
adapter is read and written on the main loop. A request to the adapter would
get no answer until the editor's own code resumes. Both can therefore be
paused at once, but only the editor's own debugger can be operated then. When
it resumes, the session is the target again, and its line and its stack are
shown again.

| Command | Editor's own debugger | Session |
|---|---|---|
| `debug.continue` | Resumes the paused command. | Sends `continue` for the chosen thread. |
| `debug.step`, `debug.next`, `debug.out` | Step the paused frame. | Send `stepIn`, `next`, `stepOut`. |
| `debug.up`, `debug.down` | Select a frame. | Select a frame of the chosen thread. |
| `debug.show` | Shows `*debug*`. | Shows `*debug*`. |
| `debug.abort` | Unwinds the paused command. | Refused: `debug.stop` ends a program. |
| `debug.pause` | Refused. | Sends `pause`: the running program stops where it is. |
| `debug.stop`, `debug.restart` | Refused. | End the session, or end it and start it again. |
| `eval_expression` | Evaluates in the selected frame. | Sends `evaluate` for the chosen frame, when the editor's own debugger has no frame. |

While the editor's own code is paused, the commands that only a session has
are refused, and so is `debug.start`. Each needs an answer from the adapter,
which is read on the loop that is paused. They work again when the editor
resumes. While the editor's own debugger is only inspecting an error,
nothing is frozen and they work.

The other evaluation commands (`eval_buffer`, `eval_last_expression` and the
rest) always evaluate in the editor's Python. They are how the editor's own
code is changed, and a session does not redirect them.

### 4.2 What the interface says

- The modeline shows `[paused]` or `[inspecting]` for the editor's own
  debugger, as before, and `[NAME paused]` for a stopped session. Both are
  shown when both are paused, the editor's own first.
- A session is a task named `debug NAME`, so the status bar shows
  `debug NAME: running`, `debug NAME: paused` and so on while the session
  lasts. A running program is therefore visible without the modeline.
- The first line of `*debug*` says which debugger wrote it: `Paused: REASON`
  for the editor's own, and `NAME (ADAPTER) is paused: REASON` for a session.
- The message at a session's stop starts with the configuration's name.
  The message of the editor's own debugger is unchanged.

### 4.3 What stops

The editor's own debugger blocks the main thread, so timers, tasks and the
output of processes wait until it resumes. A session pauses another process.
The editor carries on: timers fire, other buffers can be edited and saved,
and builds run. Three rules follow from this.

- A session's stop marks its line and shows the source in the window of the
  frame that started the session. It takes the focus only when no prompt is
  open in that frame, because the user may be answering one.
- The stepping keys work in every buffer while a session is stopped, as they
  do for the editor's own debugger. No other key changes its meaning.
- A session's stop does not hold the command lane. Any command can run while
  the program is stopped, including `debug.start` of nothing else (G2) and
  `debug.stop`.

## 5. The client (`rig/dap/`)

### 5.1 Transport

A message is a frame with a `Content-Length` header, as for a language
server, so `rig/lsp/framing.py` is used unchanged. An adapter that speaks on
its standard streams is run by `rig/lsp/transport.py`, whose task names and
messages now take the kind of program as a parameter. An adapter that
listens on a port (`dlv dap`) is run by `rig/dap/connection.py`: the client
picks a free port, starts the program with the port in its command line, and
connects to it. Both have the same interface.

To attach to a program that waits on a port, the client starts nothing when
the program has its adapter with it. `python -m debugpy --listen PORT` and a
headless `dlv` speak the protocol on that port themselves, so the client
connects to it. The connection is tried for three seconds. `lldb-dap` is
different: it is started as usual and is given the port in `attach`.

### 5.2 Messages

`rig/dap/client.py` is one adapter. A request has a number (`seq`), and the
answer names it (`request_seq`). An event has no answer. The adapter can ask
the client two things: `runInTerminal`, which section 8 answers, and
`startDebugging`, which is refused because the editor has one session.

A request that is not answered in `debug_timeout` seconds fails. When the
adapter exits, every waiting request fails with what the adapter last wrote
to its standard error.

The log of the adapter is the buffer `*debug log*` (`debug.log`). With the
option `debug_log_messages` it holds every message in both directions.

### 5.3 The life of a session

1. `initialize` is sent, and its answer is what the adapter can do.
2. `launch` or `attach` is sent with the configuration's arguments.
3. When the adapter sends the event `initialized`, the client sends the
   breakpoints of every file, then the exception filters that the adapter
   marks as its defaults, then `configurationDone`.
4. `stopped` fetches the threads, the stack of the stopped thread, and the
   scopes and variables of its first frame. `continued` clears them.
5. `output` is added to the output buffer. `terminated` or the adapter's exit
   ends the session.

`debug.stop` sends `disconnect`, which ends a program that the session
launched and leaves running one that it was attached to. The adapter is
killed if it has not answered two seconds later. `debug.restart` stops the
session and starts the same configuration again, so a project's
configuration that has changed is asked about again. When the engine stops,
its tasks are cancelled, and the session's task kills the adapter, its
process group and the debuggee.

### 5.4 The table of adapters

`rig/dap/adapters.py` holds the table. An adapter has a name, its command
lines, the modes whose files it debugs, a function that turns a
configuration into the arguments of `launch` or `attach`, whether it runs a
source file as it is, and the text that says how to install it.

| Adapter | Modes | Command | Transport | Attach to a port |
|---|---|---|---|---|
| `debugpy` | python | `PYTHON -m debugpy.adapter` | standard streams | connects to it |
| `lldb-dap` | c, cpp, rust | `lldb-dap`, or `xcrun lldb-dap` on macOS | standard streams | through the adapter |
| `dlv` | go | `dlv dap --listen=127.0.0.1:PORT` | a port | connects to it |

`rig.dap.register(Adapter(...))` adds one from an extension. The option
`debug_adapters` names the adapter for a mode, and `debug_adapter_commands`
gives the command line for an adapter by its name. Neither option can be set
by a project.

`PYTHON` for `debugpy` is the first of these that has the package: the
extensions environment's Python, the engine's own Python, and the Python
that runs the debuggee. `debugpy` puts itself on the debuggee's path, so the
debuggee's Python does not need it installed. When none has it, the message
names the command that installs it.

## 6. Configurations

### 6.1 The file

The option `debug_configurations` holds the configurations by name. A
project may set it in `.rig/settings.toml`, and the user may set it in their
own settings.

```toml
[options.debug_configurations.server]
module = "myapp.server"
args = ["--port", "8000"]
cwd = "."
env = { MYAPP_DEBUG = "1" }

[options.debug_configurations.attach]
request = "attach"
adapter = "debugpy"
host = "127.0.0.1"
port = 5678
```

| Key | Meaning |
|---|---|
| `program` | The file to run, relative to the directory of the project. |
| `module` | The module to run, for Python, in place of `program`. |
| `args` | The arguments, as a list of strings. |
| `cwd` | The directory to run in, relative to the project. The default is the project's directory. |
| `env` | Variables that are added to the editor's environment. |
| `adapter` | The adapter's name. The default is the adapter for the mode of `program`, and `debugpy` for a `module`. |
| `request` | `launch`, which is the default, or `attach`. |
| `host`, `port`, `pid` | For `attach`: where the program listens, or its process. |
| `python` | The Python that runs the debuggee. Section 6.3 gives the default. |
| `console` | `pipes`, which is the default, or `terminal` (section 8). |
| `stop_on_entry` | Whether the program stops at its first line. |
| `extra` | A table that is added to the arguments of `launch` or `attach` as it is, for what only one adapter has. |

### 6.2 Trust

`doc/EXTENSIONS.md` section 8.1 says that code from a project's directory is
not run. A configuration names a program, so one from a project's file is
treated as a build's command line is (ENGINE 11.4). Before its first run the
whole configuration is shown in the output buffer, and the prompt asks
whether to run it. The answer is kept in `trusted-launches.json` in the data
directory, by the project's root and the configuration's name. A
configuration whose text has changed is asked about again. A configuration
from the user's own settings, "this file" and `debug.start_test` are the
user's own choices and are not asked about.

### 6.3 `debug.start` and `debug.start_test`

`debug.start` (`<f5>` while nothing is paused) offers the configurations by
name, and "this file" when the buffer's mode has an adapter that runs a
source file as it is: `debugpy` and `dlv` do, and `lldb-dap` needs a program
that has been built. "This file" runs the buffer's file in the project's
directory. With nothing typed, what was last debugged in the project is
debugged again. Before a session starts, the unsaved files of the project
are handled as the option `build_save` says.

`debug.start_test` is for Python. It runs `pytest` under `debugpy` on the
test that the cursor is in: the function, or the class when the cursor is in
a class and not in a test, or the whole file otherwise. pytest is given
`-s`, so that what the test prints is shown as it is printed and the test
can be given input.

The Python that runs the debuggee is the configuration's `python`, then the
option `debug_python`, then `.venv/bin/python` in the project's directory,
then the environment that `VIRTUAL_ENV` names, then `python3` on `PATH`.

### 6.4 VS Code's launch files

`.vscode/launch.json` is not read. Its entries are arguments for the adapter
of a VS Code extension, which is often not the adapter in the table (`cppdbg`,
`node`). It uses variables (`${workspaceFolder}`, `${command:...}`,
`${input:...}`), tasks that run before a launch, and compound launches,
and a reader that does part of this starts the wrong thing without saying
so. The keys of section 6.1 with `extra` hold what an entry for `debugpy`,
`lldb-dap` or `dlv` holds, so an entry can be copied by hand. A converter
command is the likely next step, and it is not part of this ticket.

## 7. Breakpoints

A breakpoint stays a span in the source buffer, set with `<f9>` or a click
in the gutter. The editor's own debugger still takes every breakpoint,
which costs nothing for a file that the editor does not run.

A file is *the editor's own code* when its buffer visits no file, or when
the engine has loaded a module from the file, or when live code in the
engine was compiled from it. The breakpoints of every other file are sent to
the adapter: all of a file's at once, when a session starts and whenever one
is set or removed during a session. With the option `debug_own_code` the
breakpoints of the editor's own files are sent too, which debugging a
second copy of the editor needs.

A condition is asked for with a prefix argument, as before. A hit count is
set by `debug.breakpoint_hits`. Each is sent only if the adapter says that
it supports it; otherwise the breakpoint is sent without it and a message
says so. The editor's own debugger ignores hit counts.

The adapter answers with what it did with each breakpoint. One that it
could not place has a hollow mark (`○`) in the gutter while the session
lasts, and a message gives the adapter's reason.

A breakpoint set while the editor's own debugger is paused is sent to the
adapter when the editor resumes.

## 8. The debuggee's output, input and terminal

The output buffer is `*debug output*`, in the bottom panel with the role
`output`. A `rig.output.Writer` adds to it, so the places that the output
names are links and `next_result` goes through them.

The protocol has no message that carries input to the debuggee. It has
`runInTerminal`, with which the adapter asks the client to run the
debuggee's command line. That gives three cases.

- With `console = "pipes"`, the default, the client asks the adapter for
  `runInTerminal` and runs the command line itself with `ed.spawn`. The
  output goes to the output buffer. `debug.input` (`i` in the buffer) reads a
  line and writes it to the program's standard input, and
  `debug.close_input` ends the input. The program does not see a terminal.
- With `console = "terminal"`, the command line runs in a terminal of the
  editor (`doc/TERMINAL.md`), for a program that needs one: a prompt for a
  password, or a screen that it draws. The output is in that terminal and has
  no links.
- An adapter that cannot ask for `runInTerminal` runs the debuggee itself
  and sends the output as events. The output buffer shows them, and the
  program can be given no input.

## 9. The paused state

`*debug*` holds, for a stopped session, the threads, the stack of the chosen
thread and the variables of the chosen frame under each scope.

```
tests (debugpy) is paused: breakpoint

Threads:
> MainThread
  worker

Stack of MainThread, innermost first:
> area  shapes.py:12
  main  shapes.py:30

▾ Locals
  ▸ self = <Shape object at 0x1031>
    width = 3
▸ Globals
```

- A line of a thread or a frame is a link that selects it.
- A variable with children has `▸`, and following its line fetches and shows
  them under it, with `▾`. Following it again folds it. What is unfolded
  stays unfolded from one stop to the next, by the names on the way to it.
- A scope is unfolded and folded in the same way. One that the adapter
  calls expensive starts folded, and is fetched only when its line is
  followed.
- `debug.set_variable` (`s` on a variable's line) asks for a value and sends
  `setVariable`, where the adapter supports it.
- A rewrite of the buffer keeps the cursor of each view on its line.

The commands that only a session has are these.

| Command | Key | What it does |
|---|---|---|
| `debug.start` | `<f5>` | Starts a session (section 6.3). |
| `debug.start_test` | | Debugs the test at the cursor. |
| `debug.stop` | `S-<f5>`; `C-c C-k` in the output | Ends the session. |
| `debug.restart` | `C-S-<f5>`; `g` in the output | Ends it and starts it again. |
| `debug.pause` | | Stops the running program where it is. |
| `debug.input`, `debug.close_input` | `i`, `C-c C-d` in the output | Send a line to the program, or end its input. |
| `debug.set_variable` | `s` in `*debug*` | Gives a variable another value. |
| `debug.breakpoint_hits` | | Sets the hit count of a breakpoint. |
| `debug.log` | | Shows the adapter's log. |

The application menu has them under **Tools/Debug**.

`rig/dap/lines.py` makes the lines from the data, with no editor and no
adapter, so unit tests cover it.

## 10. Where things are

| File | Holds |
|---|---|
| `rig/dap/adapters.py` | The table of adapters and the options. |
| `rig/dap/connection.py` | An adapter that listens on a port. |
| `rig/dap/client.py` | Requests, answers and events of one adapter. |
| `rig/dap/model.py` | Threads, frames, scopes and variables, read from messages. |
| `rig/dap/lines.py` | The lines of `*debug*` for a session. |
| `rig/dap/launch.py` | Configurations, the arguments for each adapter, the test at the cursor. |
| `rig/dap/session.py` | A session: its life, its breakpoints, what is stopped, the debuggee. |
| `rig/std/debugging.py` | What a session shows, and the commands that only a session has. |
| `rig/debug/ui.py` | The commands that both debuggers share, and the choice of target. |
| `rig/debug/status.py` | What the modeline and the status bar say is paused. |
| `rig/trust.py` | What the user agreed to run from a project's file. |

## 11. Verification

- Unit tests cover the messages, the configurations, the arguments for each
  adapter, the test at the cursor, and the lines of `*debug*`.
- Tests against a running engine use `tests/data/dap/fake_adapter.py`, which
  answers from a script and records what it was sent. They cover a
  breakpoint hit, each step, a variable unfolded, a session that dies, the
  trust question, input and output, and both debuggers in use one after the
  other.
- One test runs a real `debugpy` on a small program, and is skipped where
  `debugpy` is not installed.
- `tests/test_debug.py` still passes, because the interface is shared.
- The smoke test covers one session with a breakpoint set by a click in the
  gutter.

## 12. As built

All of sections 4 to 9 is built as written. These points are where the work
found something that the design had not said.

- A stop can arrive in the same read as the answer to the step that caused
  it. The session therefore counts the program as running from before the
  request is sent. If the request fails, the stop that was shown is put
  back.
- Some adapters answer `launch` only after `configurationDone` (`debugpy`),
  and others send `initialized` only after they have answered `launch`. The
  session waits for whichever comes first and does not order them.
- `follow_link` awaits a link whose action is a coroutine. Selecting a
  thread or a frame and unfolding a variable ask the adapter, so they cannot
  be done in one synchronous call.
- The trust store of builds moved to `rig/trust.py`. Builds keep their file,
  `trusted-commands.json`, and launches have `trusted-launches.json`.
- `open_terminal` takes the variables of the program's environment, which
  `runInTerminal` gives.
- The prompt of `debug.start` chooses the selected candidate, because the
  names are all that can be chosen. The default is listed first.
- "This file" is offered only for an adapter that runs a source file as it
  is. `lldb-dap` needs a program that has been built, so a C, C++ or Rust
  program is debugged from a configuration that names it.
- `debug.log` shows the log of the session that ended last when no session
  is running, because the reason for a failed start is there.
- Attaching to a port connects to the program's own adapter for `debugpy`
  and `dlv` (section 5.1). The first version started an adapter and sent it
  the port, and a real `debugpy` then waited for a program that never came.
- `rig.lsp.transport.Transport` takes the kind of program and its
  environment as parameters. Its behaviour for a language server is
  unchanged.
- The tasks of an adapter and of a debuggee on pipes are not shown in the
  status bar. Only the session's task is.

### What the review found

- `debug.restart` found what to run by the configuration's name alone, so
  after "this file" in two projects it ran the first project's file. The
  session now keeps what it was started with.
- A stop whose threads, scopes or variables could not be fetched left the
  session counted as running, so the stopped program could not be stepped
  or let go on. The stop is now recorded before its details are fetched,
  and what was fetched before a failure is kept. `Session.fetching` is true
  until the details have been asked for.
- That change let a frame be chosen while the variables of the first frame
  were still awaited, and the late answer then replaced the chosen frame's
  variables. Each fetch now has a number, and only the newest writes.
- `debug.set_variable` kept the variable's reference across its prompt, in
  which the stepping keys work. After a step the reference was of a stop
  that was over. The stop's number is now read before the prompt, and
  nothing is set at another stop.
- A source buffer that was killed left its breakpoints in the adapter,
  where no mark showed them. The adapter is now told that the file has
  none.
- A program on a terminal has a process group of its own, so it outlived a
  session whose adapter died or did not answer `disconnect`. The session
  now stops the terminal's program when it ends.
- A breakpoint that was set or removed while the adapter was answering the
  first breakpoints was not sent. It is now sent before `configurationDone`.
- The adapter can say that the program has ended before the program's last
  output has been read from its pipe, and that output was dropped. The
  session now waits up to two seconds for the pipe to be read to its end.

### Verified

- `tests/test_dap.py` has 72 tests. The unit tests cover the messages, the
  configurations, the table of adapters and their arguments, the test at the
  cursor, what is read from an adapter's messages, and the lines of
  `*debug*`.
- The tests against a running engine use the fake adapter. They cover a
  breakpoint hit, each step, continuing and pausing, a variable unfolded and
  folded, the choice of frame and thread, evaluation, setting a variable,
  conditions and hit counts, breakpoints that change during a session, a
  breakpoint that cannot be placed, the editor's own files, a session that
  dies, a refused launch, an adapter that is not installed, stopping and
  restarting, a program that ends by itself, input and output on pipes, a
  program on a terminal, the test at the cursor, the trust question, the
  user's own configurations, unsaved files, an adapter on a port, attaching
  to a program on its own port, the log, both debuggers one after the
  other, the engine stopping, and the five points of the review above.
- A real `debugpy` 1.8.22 ran the small program of the last test on
  CPython 3.15 on macOS: a breakpoint from `<f9>`, the stack and the
  locals, evaluation, a step, a caller's frame, a dictionary unfolded,
  continuing, a line of input, and the exit status. The test is skipped
  where `debugpy` is not installed.
- Two more runs of a real `debugpy` were made by hand and are not tests.
  With `console = "terminal"` the program ran in a terminal of the editor,
  stopped at its breakpoint, and read a line typed into the terminal.
  Attaching to `python -m debugpy --listen PORT` stopped the program at a
  breakpoint, and `debug.stop` left it running.
- `tests/test_debug.py`, `tests/test_build.py`, `tests/test_terminal.py`,
  `tests/test_workbench.py`, `tests/test_settings.py` and
  `tests/test_manifest.py` pass.
- The smoke test covers one session in a real window: a breakpoint set by a
  click in the gutter, the stop, a step and a continue with the debugger's
  keys, and `debug.stop`.

### Not verified

- `lldb-dap` could not debug anything on the machine of this work, where
  the developer mode of macOS is off and `lldb` itself cannot start a
  process. A real `lldb-dap` got as far as it can there: it answered
  `initialize`, took `launch`, and sent `runInTerminal`, which the client
  answered. Stops, steps and variables under it were not seen.
- `dlv` was not run. Its launch arguments are written from its
  documentation, and the transport for an adapter on a port is tested with
  the fake adapter only.
- Attaching to a process by its `pid` was not run against a real adapter.
- Nothing was run on Windows or Linux.

### Not done

- VS Code's launch files are not read (section 6.4).
- The source of a frame that has no file (`sourceReference`) is not fetched.
  The message says that the source is not available.
- The exception filters cannot be chosen. The adapter's defaults are used.
- A variable that the adapter removes from the environment in
  `runInTerminal` is left as it is.
- The editor's own debugger does not have hit counts or `debug.set_variable`.
- Watch expressions, data breakpoints, disassembly, several sessions at
  once and a test explorer are outside the ticket.
