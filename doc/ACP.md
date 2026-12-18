# Agents (ACP)

Status: stages 1 to 6 of 7 are built (ALG-47 to ALG-52). Stage 7 is cancelled
(ALG-53), because none of the three agents calls the methods that it would
answer (section 16). The buffer tools over MCP (ALG-55) are section 28,
a git worktree for each session (ALG-58) is section 29, and the background
tasks of agents (ALG-227) are section 32.
Section 26 says how what was built differs from what is
described before it, what the vendors' agents did when the tool of stage 1
was run against them, and what stage 2 measured. Section 20 names the ticket
of each stage.
Section 2 holds the decisions that were taken with the user on 2026-12-03,
and section 24 lists the choices that I made by default and that the user
has not confirmed. Section 22 lists the facts that the design depends on and
that nobody has checked yet. The code that this document describes is that
of `main` at `c8a9829`.

The request is an agent mode for Rig that works with the coding agents of
Anthropic, OpenAI and Google, and that lets a person use the subscription
that they already pay for. A subscription is usable only through the vendor's
own agent program, so Rig does not call a model. Rig starts the vendor's
agent as a child process and talks to it in the Agent Client Protocol (ACP),
which is to agents what the Language Server Protocol is to language servers.

## 1. What is there already

- The engine runs background work as tasks on its one loop (`ed.start_task`,
  ENGINE 7.1). A task is listed in `ed.tasks` and can be cancelled by itself.
- `rig.lsp.transport.Transport` starts a program with three separate pipes,
  gives each message that arrives to a function, and writes the program's
  error output to a log (LSP L2). Language servers and debug adapters use
  it. It splits the output into frames with a `Content-Length` header
  (`rig/lsp/framing.py`). ACP has one message to a line and no header.
- The table of language servers names, for each, the command that installs
  it, and Rig installs none (LSP L15). A server that is missing is reported
  with that command.
- The engine has JSON-RPC code for frontends (`rig/rpc/protocol.py`), which
  sends parameters as a list and reads on a thread. The client of language
  servers has its own, inside `rig.lsp.Client`. Neither can be used for ACP
  as it is.
- A mode may add items to the right of the status bar for its buffer
  (`Mode.status`), as a notebook does for its kernel.
- `open_terminal` in `rig/std/terminal.py` runs a given program, with given
  variables, in a new tab of the terminal panel.
- A buffer can be shown in a window, in a panel, or wherever the `placement`
  option says that its role belongs (`rig/panels.py`).
- A minibuffer can be embedded in a buffer's text with `view.embed`, where it
  moves with the text (ENGINE 7.5). No command uses this yet, and one test
  covers it (`tests/test_commands.py`).
- The terminal panel runs any program on a pseudo-terminal (TERMINAL). The
  vendors' own programs `claude`, `codex` and `agy` run there today, with no
  help from Rig and no knowledge of them in Rig.
- A file that changes on disk under a buffer with nothing unsaved is read
  again, as one undo step (`rig/disk.py`, ENGINE 11.2). A buffer with unsaved
  changes is left alone, and the user is warned.
- Two buffers can be compared side by side, and a block can be copied from
  one side to the other (`rig/diff.py`, WORKSPACE 8).
- The engine has no dependencies, opens no network connection of its own
  accord, and stores no secret (ENGINE 12, GRAMMARS G3, DISTRIBUTION P6).

Nothing in the repository mentions agents, ACP or a model. The research
behind this document is in `reports/` and `research_notes/`, which are not
tracked by git. The sources that the rules of section 4 rest on are listed
in section 25.

## 2. Decisions

The first five and the last were answered by the user. The others follow
from them or from the vendors' terms.

| # | Decision | Reason |
|---|---|---|
| A1 | Rig hosts the vendors' own agents. It runs no model loop, makes no request to a model, and needs no API key. | The user requires that a subscription be usable. All three vendors allow a subscription to be used only through their own program (section 4). |
| A2 | The interface is ACP version 1 over the agent's standard input and output. One client serves every agent. | The user's direction. Version 1 is the stable version, and all three agents serve it. Version 2 is a preview that is not frozen. |
| A3 | The code is in the core, in a new package `rig/agent/`. The ACP client is written on the standard library. No dependency is added. | The user's choice. The official Python package depends on Pydantic, and nobody has checked that it has a free-threaded build (ENGINE 12). |
| A4 | A conversation is a buffer shown in an ordinary window of the main area. The role `agent` in the `placement` option says so, and a user may move it to a panel. | The user's choice. No new widget is needed, and both frontends can show it. |
| A5 | A second way to run an agent is planned: the vendor's own program in the terminal panel, which reports to Rig through the vendor's hooks. | The user's choice. If a vendor stops counting ACP as use of a subscription, this way still works. Anthropic announced such a change in May 2026 and then paused it. |
| A6 | Rig never handles a login. It reads no credential, stores none, and shows no sign-in form of its own. A person signs in with the vendor's program, in the terminal panel. | Anthropic and Google forbid a third party to collect, keep or pass on the login. OpenAI permits nothing else in writing. |
| A7 | Rig runs the programs that the user installed. It downloads no agent and no adapter. When a program is missing, Rig says which command installs it. Rig.app brings its own copies of `claude-agent-acp`, `codex-acp`, `claude` and `codex`, unmodified, and a copy runs only where the user has installed none (ALG-239, 2026-12-18; DISTRIBUTION 3.3). | GRAMMARS G3 and EXTENSIONS X10: nothing is fetched unless the user asks. The vendors' terms speak of the unmodified program. |
| A8 | A variable that holds an API key is removed from the environment of an agent that Rig starts, unless the user asks to keep it. | Claude Code uses `ANTHROPIC_API_KEY` whenever it is set, and then bills per token without asking. The other two agents have variables of the same kind. |
| A9 | Each session has its own agent process. Closing a conversation stops its process. | A crash, a sign-in or a restart then affects one conversation. ACP allows several sessions on one process, and section 24 names this as a choice to revisit. |
| A10 | Rig keeps no copy of a conversation on disk. It keeps the session's identifier, and asks the agent for the conversation again. | The vendor's program already stores the conversation. A second copy would hold code and prompts with no more protection than a file mode (ENGINE 11.1). |
| A11 | Rig sends nothing to an agent that the user did not put in the prompt. The open file and the selection are added by a command, not by default. | An agent's prompt leaves the machine. What leaves the machine is the user's decision each time. |
| A12 | Rig gives an agent no tool that evaluates Python in the editor. Until ALG-55 it gave an agent no tools at all: the list of MCP servers that it passed was empty. | Evaluation needs a design for its safety first (section 23). The tools that work on buffers have their design in section 28, and the list of MCP servers now names Rig's server for them. |
| A13 | The same ACP client runs any agent that speaks ACP, not only the three. The three have built-in entries in a table, and the option `agents` adds others. | Nothing in the client is specific to a vendor. Gemini CLI, OpenCode and others then work with no further code. |
| A14 | Every agent view is a buffer, or an item in a region that exists already. No new region is added. | The user's decision of 2026-12-04. Both frontends can then show it, and the three sidebars keep their meaning. |

## 3. Words

- An **agent** is a vendor's program that edits code by talking to a model:
  Claude Code, Codex, the Antigravity CLI. Rig starts it and does not contain
  it.
- An **adapter** is a small program that speaks ACP on one side and a
  vendor's own interface on the other. Claude and Codex are reached through
  adapters. The Antigravity CLI speaks ACP itself.
- A **profile** is what Rig holds about one agent: its name, the command that
  starts it, the variables to remove, and how a person signs in.
- A **session** is one conversation with one agent in one project: a
  `rig.agent.session.Session`. It has a process, a connection and a buffer.
- A **turn** is one prompt and everything that the agent does until it stops.
- The **conversation** is the buffer that shows a session.
- The **input cell** is the field at the end of a conversation in which a
  prompt is typed.
- A **terminal session** is an agent that runs as its own program in the
  terminal panel (A5). An **ACP session** is the other kind.

## 4. What the vendors allow

These rules are constraints on the design. Each is enforced in code where
that is possible. The sentences in quotation marks reached the research
through a tool that summarises pages, so they must be read again on the
vendors' pages before a release (rule R8).

| # | Rule | Where it comes from |
|---|---|---|
| R1 | Run only the vendor's unmodified program, and prefer the one that the user installed. | Anthropic allows a user to sign in "to the unmodified Claude Code binary". Google permits "running the unmodified Antigravity harness through its supported interfaces", and names the agent client protocol as an example. |
| R2 | Never read, store, accept or pass on a login. Rig opens no file and no keychain entry that holds one. | Anthropic: developers "may not collect, store, or intermediate Claude.ai credentials or session tokens". Google forbids the use of its tokens "outside the official Antigravity runtime". |
| R3 | Never call a vendor's service with the user's token, and never use an agent to power a feature that the user did not ask for. | Google forbids "repurposing the Antigravity harness to act as a raw model proxy". |
| R4 | Remove API keys from the environment of an agent (A8), and say on screen how a session is billed when the agent reports it. | The subscription is the requirement, and every way to lose it happens without a warning. |
| R5 | Say truthfully what the client is: `clientInfo.name` is `rig`. | Anthropic's enforcement in January 2026 was against clients that pretended to be Claude Code. |
| R6 | One person, one login, one machine. Rig starts no agent on a schedule and none without a person's action. | Anthropic's limits "assume ordinary, individual usage". Google forbids pooling. |
| R7 | Write to a vendor's settings files only when the user agrees, and never accept a vendor's trust question on the user's behalf. | A hook in Codex must be trusted by the user before it runs. |
| R8 | Before each release, read the three vendors' terms again, run `python -m rig.tools.acpcheck` against the three agents, and record the date and the programs' versions in section 25. | Google's page has no date. Anthropic changed its page twice in 2026. |

Three risks remain whatever Rig does.

- **Anthropic may meter ACP use.** The adapter for Claude is built on the
  Claude Agent SDK. Anthropic's help page of 30 October 2026 says that such
  use "still draw from your subscription limits", and that an announced change
  is paused. If the change returns, A5 is the way that stays on the plan.
- **Google suspends accounts** that it judges to have used a token through
  other software, and its permission for ACP is on an undated page.
- **A Rig that is sold** has no written answer from any vendor. This document
  assumes that Rig is free and open source (section 24, question 6).

## 5. The parts

```
 engine (one loop thread)
 +-----------------------------------------------------------------+
 |  rig/agent/                                                     |
 |    profiles.py   which agents there are, how each is started    |
 |    find.py       where a program is, and its environment        |
 |    lines.py      one JSON message to a line                     |
 |    jsonrpc.py    requests, answers and notifications            |
 |    acp.py        the ACP methods, as typed calls and records    |
 |    session.py    one conversation: process, state, turns        |
 |    transcript.py what a conversation says, as lines and spans   |
 |    hooks.py      the socket that terminal sessions report to    |
 |    hook.py       the program that a vendor's hook runs          |
 |  rig/std/agent.py   the mode, the commands, the options         |
 +---------+---------------------------------------+---------------+
           | stdin and stdout: ACP, one JSON       | Unix socket,
           | message to a line                     | one line each way
 +---------v----------+   +----------------+   +---v---------------+
 | claude-agent-acp   |   | agy acp        |   | python            |
 | codex-acp          |   |                |   | rig/agent/hook.py |
 +---------+----------+   +-------+--------+   +---^---------------+
           |                      |                | run by a hook of
 +---------v----------+   +-------v--------+   +---+---------------+
 | claude, codex      |   | Google's       |   | claude, codex or  |
 | (the user's own)   |   | service        |   | agy in a terminal |
 +--------------------+   +----------------+   +-------------------+
```

`lines.py`, `jsonrpc.py`, `acp.py`, `transcript.py` and `find.py` do not
import the editor. They can be tested with no engine, which is where most of the tests
belong (CLAUDE.md, the test pyramid).

## 6. The ACP client

### 6.1 The connection (`rig/agent/jsonrpc.py`)

`Peer(send)` is JSON-RPC 2.0 with nothing under it: `send` is the function
that takes a message away, and `peer.received(message)` is called with each
message that arrives. It runs on the loop, uses no thread, and does not
import the editor, so a test joins two of them back to back.

`rig/agent/lines.py` is the framing: `encode(message)` gives one line of
UTF-8 with no line break inside it, which is what ACP requires, and
`Decoder.feed(data)` gives the messages that are complete. It has the shape
of `rig/lsp/framing.py`, and `Transport` is given it (section 7.3).

- `json.dumps` is called with `ensure_ascii=False` and compact separators,
  as `rig/rpc/protocol.py` does.
- `await peer.request(method, params)` sends a request and gives its result,
  or raises `RemoteError(code, message, data)`. `peer.notify(method, params)`
  sends a notification.
- `peer.handlers[method]` is the function or coroutine that answers a
  request from the other side. A method with no handler is answered with the
  error -32601. A notification with no handler is dropped.
- Requests from the agent are handled as tasks, so that a permission request
  that waits for a person does not stop the reading of other messages.
- A line may be as long as 32 MiB, because a message may carry a whole file
  or an image. A longer line ends the connection with a message to the
  user, as a header that is not understood ends a language server's.
- A message is parsed on the loop, as a language server's is. A message of
  several megabytes may then take longer than the 50 ms that one turn of
  the loop is allowed (ENGINE 14). Stage 2 measures it with the scripted
  agent, and section 22 lists it.
- `peer.close()` makes every waiting request fail with `Gone`. The session
  calls it when the transport says that the program has exited.
- `RIG_ACP_LOG=path` writes every message to a file, as `RIG_RPC_LOG` does
  for the frontends.

### 6.2 The protocol (`rig/agent/acp.py`)

`acp.py` has a function for each ACP method that Rig calls, a record type for
each thing that an agent sends, and nothing else. The records are data
classes built from the JSON by hand. An unknown field is ignored and an
unknown kind of update becomes `Unknown(raw)`, because agents send extensions
and the protocol is still growing.

Rig calls these methods.

| Method | When | Needs the capability |
|---|---|---|
| `initialize` | Once, when the process has started. | none |
| `authenticate` | When the user chooses a way to sign in that the agent runs itself (section 8). | none |
| `logout` | `agent.logout`. | `auth.logout` |
| `session/new` | For a new conversation. | none |
| `session/load` | To continue a conversation and have it sent again. | `loadSession` |
| `session/resume` | To continue a conversation that cannot be loaded. | `sessionCapabilities.resume` |
| `session/list` | `agent.resume`, to list what can be continued. | `sessionCapabilities.list` |
| `session/close` | When a conversation is closed, before the process is stopped. | `sessionCapabilities.close` |
| `session/prompt` | For each prompt. | none |
| `session/cancel` | `agent.cancel` (a notification). | none |
| `session/set_mode` | `agent.mode`, for an agent that has modes and no options. | the agent sent `modes` |
| `session/set_config_option` | `agent.mode`, `agent.model`, `agent.set`. | the agent sent `configOptions` |

Rig answers these methods.

| Method | What Rig does |
|---|---|
| `session/request_permission` | Asks the user (section 11). |
| `elicitation/create`, form mode | Shows the questions of the form in the conversation, and asks each in the prompt area. Built in stage 3, and shown whole since ALG-228 (section 26.3). |
| `fs/read_text_file`, `fs/write_text_file` | Not answered, because stage 7 is cancelled (section 16). Rig does not offer them, and a request for one gets the error -32601. |

Rig handles the notification `session/update`, with these kinds of update:
`agent_message_chunk`, `agent_thought_chunk`, `user_message_chunk`,
`tool_call`, `tool_call_update`, `plan`, `available_commands_update`,
`current_mode_update`, `config_option_update`, `session_info_update`,
`usage_update`, `notice`, and the two compaction updates. Section 10 says
how each is shown.

`initialize` sends the following.

```json
{"protocolVersion": 1,
 "clientCapabilities": {
   "auth": {"terminal": true},
   "session": {"configOptions": {"boolean": {}}, "notices": {}, "compaction": {}}},
 "clientInfo": {"name": "rig", "title": "Rig", "version": "<rig.__version__>"}}
```

- `fs` and `terminal` are left out, so an agent uses its own tools to read,
  write and run. Stage 7 would have added `fs`, and it is cancelled
  (section 16).
- `subagents` and `plan` are left out at first. An agent then shows the work
  of a subagent as ordinary tool calls and sends its plan as the plain
  `plan` update. Both can be added later without a change to the design.
- Stage 3 added `"elicitation": {"form": {}}` to the capabilities of a
  session that has a frame to ask in.
- If the agent answers with a `protocolVersion` other than 1, Rig stops the
  process and says which version the agent speaks.
- A capability that an agent does not send is treated as absent, which the
  protocol requires.

Two extensions are used when an agent offers them, and are never required.
An agent that advertises `auth.status` is asked `auth/status` after
`initialize`. The result of a prompt may carry `_meta.quota`. Section 13
says what is done with each.

## 7. Profiles, and starting an agent

### 7.1 The profiles (`rig/agent/profiles.py`)

A profile is a frozen data class. Three are built in.

| Field | `claude` | `codex` | `antigravity` |
|---|---|---|---|
| `title` | Claude | Codex | Antigravity |
| `command` | `claude-agent-acp` | `codex-acp` | `agy acp` |
| `needs` | `claude`, 2.1.328 or newer | `codex` | `agy`, a version that has `agy acp` |
| `install` | `npm install -g @agentclientprotocol/claude-agent-acp` | `npm install -g @agentclientprotocol/codex-acp` | `curl -fsSL https://antigravity.google/cli/install.sh \| bash` |
| `needs_install` | `curl -fsSL https://claude.ai/install.sh \| bash` | `npm install -g @openai/codex` | none: `needs` is the program of `command` |
| `env` | `CLAUDE_CODE_EXECUTABLE` is the `claude` that was found: the user's, or else the app's. `CLAUDE_AGENT_ACP_PROTOCOL` is `v1`. | `CODEX_PATH` is the `codex` that was found: the user's, or else the app's. | none |
| `remove` | `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` | `OPENAI_API_KEY`, `CODEX_API_KEY` | `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_AI_API_KEY` |
| `sign_in` | `claude auth login` | `codex login` | `agy acp --login` |
| `sign_out` | `claude auth logout` | `codex logout` | none: `agy` has no such command (26.4) |
| `per_token` | `console-login` | `api-key` | `gemini-api-key` |
| `providers` | `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX`, `CLAUDE_CODE_USE_FOUNDRY` | none | `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_GENAI_USE_ENTERPRISE` |
| `unguarded` | `bypassPermissions` | `agent-full-access` | none: no mode of it asks no permission (26.1) |
| `busy` | `steer` | `steer` | `send` |
| `clears` | `clear` | none | none |

- `command` is the program and its arguments. `needs` names the vendor's own
  program that the adapter runs, and `env` points the adapter at the copy
  that the user installed (R1). The adapter for Claude otherwise uses a copy
  of `claude` that is packed with it.
- `remove` is A8. `sign_in` is the command that section 8 runs in a terminal
  when the agent offers no way of its own. `sign_out` is the command that
  `agent.logout` names, and does not run, when the agent cannot be told to
  sign out.
- `install` says how the program of `command` is installed, and
  `needs_install` how the program of `needs` is. Both are text to show.
- `hooks` names the vendor whose hooks the program of `needs` has, when it
  runs in the terminal panel (section 15): `claude`, `codex` or
  `antigravity`. The three built-in profiles have their own vendor's. It is
  empty for a program that reports nothing.
- `per_token` lists the agent's ways to sign in that are billed per token,
  by their identifiers. `providers` is a table from a variable that selects a
  cloud provider to the provider's name. Section 8 uses both.
- `unguarded` lists the modes in which the agent asks no permission. Rig
  never selects such a mode, and marks a session that is in one (section 13).
- `busy` says what a prompt does while a turn is running (section 9.3):
  `queue`, `steer` or `send`. A profile that does not say has `queue`.
- `clears` names the agent's commands that clear its context, without the
  slash. A prompt that is one of them clears the conversation too (section
  9.3). Claude's adapter does not offer `/clear` among its commands, and runs
  it all the same; it says nothing when the context is cleared, so Rig knows
  it by the prompt.
- The title is plain text. Anthropic does not allow "Claude Code" in the name
  of another product's feature, so no command, option or heading in Rig uses
  it.

The option `agents` holds further profiles and changes to the built-in ones.
It is a table from a name to a table with the same fields. It names programs,
so it is not a project option (EXTENSIONS 8.1): a `.rig/settings.toml` cannot
set it.

```toml
[options.agents.gemini]
title = "Gemini CLI"
command = ["gemini", "--acp"]
remove = ["GEMINI_API_KEY"]

[options.agents.claude]
keep = ["ANTHROPIC_API_KEY"]   # this person does want to pay per token
```

### 7.2 Finding a program (`rig/agent/find.py`)

An application that is started from the Dock does not have the `PATH` of the
user's shell, and the adapters are scripts that need `node` on the `PATH`.

- `find.environment()` gives the environment for agents. It is the engine's
  environment, with `PATH` replaced by the `PATH` of the user's login shell.
  That is read once, by running `$SHELL -lc 'printf %s "$PATH"'` with a limit
  of 5 seconds, and kept until `agent.refresh` is run. If the shell fails,
  the engine's `PATH` is used and a message says so.
- `find.program(name, environment)` is `shutil.which` with that `PATH`. A
  program that is not there is looked for in the directory that
  `npm prefix -g` names, because `npm install -g` puts the adapters there
  and that directory is often on no `PATH`. The user decided this on
  2026-12-04. A program that is in neither place is looked for last in
  `find.bundled_bin()`, which is `share/rig/agents/bin` under the engine's
  `sys.prefix`. Only Rig.app has that directory: it holds the app's own
  `claude-agent-acp`, `codex-acp`, `claude` and `codex` (DISTRIBUTION
  3.3). A copy that the user installed is found first and is the one that
  runs (A7, R1).
- `find.version(program)` runs `program --version` with a limit of 5 seconds
  and reads the first number of the form `1.2.3` from the output.
- `find.cleaned(environment, profile)` removes the variables in
  `profile.remove` that are not in `profile.keep`, and gives the names that
  it removed. It is a pure function.

Before a session starts, Rig checks that the program of `command` and the
program of `needs` exist, and that the version of `needs` is new enough.
When one is missing, the conversation says which, and shows `install` as
text that can be copied. Rig does not run the installation (A7). In
Rig.app nothing that Claude or Codex needs is missing, because the app
brings it.

### 7.3 The process

An agent's process is a `rig.transport.Transport` of the kind `agent`,
which language servers and debug adapters already use. It gives the program
three separate pipes and a process group of its own, kills the group when
the engine stops, and kills a program that has stopped reading. Section 17
lists the two things that it gains: the framing is an argument, and so is a
whole environment.

- The working directory is the root of the session's project.
- The environment is `find.cleaned(find.environment(), profile)` with the
  profile's `env` over it. It is used as it is, in place of the engine's.
- The error output is appended to the buffer `*agent log: NAME*` with
  `rig.proc.append_output`, which drops the oldest text beyond
  `process_output_limit`. `agent.log` shows it. The buffer is not shown
  otherwise.
- No argument that turns off an agent's permission questions is ever passed.

## 8. Signing in, and how a session is billed

A person signs in once, with the vendor's program, and the vendor's program
keeps the login. Rig starts that program and waits (A6).

1. After `initialize`, Rig calls `session/new`. Most of the time the user
   is signed in already and a session starts.
2. If `session/new` fails with the error -32000, the session's state is
   `signed_out`. The conversation says "Not signed in to TITLE", and lists
   the ways to sign in. `agent.login` chooses one.
3. Every method in the agent's `authMethods` of the type `terminal` is a way.
   Rig runs the profile's `command` with the method's `args` added and its
   `env` set, in a new tab of the terminal panel. When that program exits
   with status 0, Rig starts the agent's process again and goes back to
   step 1.
4. Every method of the type `agent` is a way too. Rig calls `authenticate`
   with its `methodId`, and the agent does the rest, which for Codex is to
   open a browser. A method that reads an API key is listed last and is
   marked "billed per token".
5. The profile's `sign_in` command is always the last way listed. It runs in
   the terminal panel as in step 3.
6. `agent.logout` calls `logout` when the agent advertises it, and otherwise
   says which command of the vendor's signs out.

Rig shows what it knows of the billing and does not guess.

- When variables were removed (A8), the conversation's first line names them:
  "Not passed to Claude: ANTHROPIC_API_KEY".
- When the agent answers `auth/status`, the conversation's header shows the
  state and the label that the agent gives for the source of the login.
  Section 22 lists the shape of that answer as unverified.
- A variable that selects a cloud provider, such as
  `CLAUDE_CODE_USE_BEDROCK`, is left alone, because an organisation sets it
  on purpose. The header then says "Billed through Bedrock".
- How much of a plan's limit is used is not in ACP itself. The plan ring of
  the input cell says "Plan: not reported" until an agent reports it, and
  so does the header of a conversation that has no input cell
  (doc/CONSISTENCY.md, stage 1). A terminal session of
  Claude can report it (section 15.4). Section 30 describes the reports
  that the adapters now send, and how Rig is to show them.

## 9. Sessions

### 9.1 States

| State | Meaning | What the status bar shows |
|---|---|---|
| `starting` | The process is starting, or `initialize` and `session/new` are in flight. | `◆ claude: starting` |
| `signed_out` | The agent wants a login (section 8). | `◆ claude: sign in` |
| `idle` | The agent waits for a prompt. | nothing, or `◆ claude: done` while the session is finished: a turn has ended that the user has not looked at (`doc/SUPERVISION.md`, section 3) |
| `working` | A turn is running. | `◆ claude: working` |
| `asking` | A turn is running and a permission request waits for the user. | `◆ claude: needs you` |
| `ended` | The session was closed. | nothing |
| `failed` | The process exited or the connection broke. | `◆ claude: stopped` |

While a form is filled in for the agent, the item says `◆ claude: needs you`
in whatever state the session is. An agent may ask for a form while a turn
runs and while none does.

### 9.2 Lifetime

- `agent.new` makes a `Session`, makes its buffer, shows the buffer, and
  starts the task `agent NAME` with `ed.start_task`. The task starts the
  process, does section 8, and then reads the connection until it closes.
- The task belongs to the module `rig.agent`, so it is cancelled if that
  module is disabled (ENGINE D30).
- A session belongs to the project in which it was started. Its conversation
  is one of that project's buffers, and its process runs in that project's
  root. A project that is removed takes its sessions with it.
- `agent.close`, or killing the conversation's buffer, cancels a running
  turn, calls `session/close` when the agent has it, waits 2 seconds, and
  then terminates the process, and kills it after 2 more.
- If the process exits by itself, the state is `failed`. The conversation
  says so, with the exit status and the last lines of the log, and
  `agent.restart` starts a new process and continues the session by
  section 14.
- Nothing starts a session except a command that a person runs (R6). That
  command is also the user's consent to what the agent sends to its vendor.
  Starting Rig again continues the conversations that it had open, which
  the owner decided on 2026-12-12 (section 14).
  Rig shows no notice on first use, which the user decided on 2026-12-04.
- The first time that an agent is started in a project, Rig asks "Start
  Claude in PATH? It follows the instructions in this project's files." A
  vendor's agent reads the project's rule files, and may run the hooks and
  the MCP servers that the project's own agent settings name. The answer is
  kept by root and agent with `rig.trust`, and the question is not asked
  again. It is a question about the project and not about the vendor. The
  user decided on 2026-12-04 that Rig asks it, and that Rig itself reads
  and sends no rule file.

### 9.3 A turn

1. The user submits the input cell. Its text and its attachments become the
   content blocks of `session/prompt` (section 12).
2. The state becomes `working`. Updates arrive as `session/update`
   notifications and are shown (section 10).
3. The result of `session/prompt` ends the turn. Its `stopReason` is shown
   when it is not `end_turn`: "stopped: cancelled", "stopped: refused",
   "stopped: out of tokens", "stopped: too many requests".
4. The hook `agent_turn_ended` runs, the files of the project are compared
   with the disk at once (section 12.3), and the state becomes `idle`.

A prompt that is submitted while a turn runs depends on the profile's `busy`
field. With `queue`, the prompt is kept and shown as "queued", and is sent
when the turn ends. `agent.unqueue` takes it back into the input cell: the
queued prompt that the cursor is on, or else the one that was queued last.
In the Electron frontend each queued prompt has a button with the sign of
stop at the lower right corner of its ground, on the row that says
"· queued", which runs `agent.unqueue` on that prompt (ALG-219, asked for
by the owner). A prompt that has been sent has no button. The terminal
frontend draws no button, and the key does the same there. With
`send`, the prompt is sent at once, which the Antigravity CLI treats as
steering of the running turn. With `steer`, which Claude and Codex have, the
prompt steers the running turn (ALG-220):

- The agent must offer the extension `_session/steering`, with
  `_meta.steering.supported` in its answer to `initialize`. `claude-agent-acp`
  0.114.0 and `codex-acp` 2.14.1 do. Where an agent does not, the prompt is
  queued.
- The request `_session/steering` carries `sessionId` and `prompt`, with the
  same content blocks as `session/prompt`, attachments included. It asks for
  `_meta.steering.idleBehavior = "promptRequired"`.
- When the answer is `injected`, the turn has taken the prompt in. It is
  shown then, as a message of the user's, in its place among what the turn
  says, with "· steered" after its words, where a queued prompt has
  "· queued". No turn is started for it, and it has no snapshot (27.1).
- When the answer is `promptRequired`, the turn ended before it could take
  the prompt in. The prompt is queued, in the order in which the prompts were
  submitted, and is sent as the next turn's prompt. So Rig starts every turn,
  and each turn has its snapshot. An error queues it too, with a note that
  says so.
- Claude Code takes in a steered prompt only after an open permission request
  is answered.
- `M-<return>` (`agent.queue`) in the input cell queues the prompt whatever
  the profile says. With no turn running, it sends it at once.

A prompt that is a command named by the profile's `clears`, alone and with
nothing attached, such as `/clear` to Claude, clears the agent's context. Rig
clears the conversation when it sends that prompt, if no turn runs: the
header stays, the prompt is the first entry under it, and the outline of the
options sidebar has that one turn. What the agent no longer remembers is not
shown (ALG-233). With words after it, the prompt is sent like any other.

`agent.cancel` sends `session/cancel`. Rig then answers every waiting
permission request of that session with the outcome `cancelled`, which the
protocol requires, and marks the tool calls that have not finished as
cancelled. The agent ends the turn with the stop reason `cancelled`.

## 10. The conversation

### 10.1 The buffer

A conversation is a buffer named `*agent: claude*`, with a number when a
project has several: `*agent: claude<2>*`. Its mode is `agent`, which is
derived from `MarkdownMode`.
The mode has `interactive = False`: a plain key in the conversation is a
command, as in `SpecialMode`.

- Only the session writes to the buffer. The buffer is read-only and has no
  undo history, as a terminal's buffer is (TERMINAL T3).
- The text can be selected, searched and copied as any text can.
- `ed.show(buffer, "agent")` shows it. `PLACEMENT` gains
  `"agent": Main(split="h")`: a window beside the current one the first
  time, and the window that already shows it after that.
- A window may show the conversation as a document, with the preview of
  PREVIEW. That is for reading. The input cell is used in the text view.

```
 Claude · /Users/pls/projects/rig · mode: default · model: opus
 Not passed to Claude: ANTHROPIC_API_KEY

 Why does test_hunk_patch fail on a file with no newline at the end?

 The patch that `hunk_patch` builds leaves out the marker line.

   ● Read   rig/git.py                                         done
   ● Edit   rig/git.py  +3 -1                          needs you
       a allow   A always allow   r reject   R always reject   d diff
   ○ Run    python -m pytest -q tests/test_git.py -k hunk       waiting

 ▍Plan
   ✓ Find where the patch is built
   ▸ Keep the marker line
   · Run the tests of git

 > ▯
```

### 10.2 What is shown for each update (`rig/agent/transcript.py`)

`transcript.py` holds a model of the conversation and a pure function from
the model to lines and spans. The session applies an update to the model and
asks for the lines of the entries that changed. An entry has a marker at its
start and one at its end, so that it can be replaced in place.

| Update | What it becomes |
|---|---|
| `user_message_chunk` | Its text, on a ground of its own (section 10.8). Rig also writes this entry itself when a prompt is sent, and ignores the agent's copy of it unless a session is being loaded. |
| `agent_message_chunk` | Its text, drawn as Markdown (section 10.7), with no dot before it. Chunks with the same `messageId` are one entry. |
| `agent_thought_chunk` | Text in the face `agent-thought`, folded to one line, "Thinking", unless the option `agent_show_thoughts` is on. |
| `tool_call` | One line: a sign for the status, the `kind` as a word, the `title`, and the status. The `locations` make the line a link to a file and a line. |
| `tool_call_update` | The same entry, drawn again. Fields that are absent keep their value. |
| a `terminal` in a tool call's `content` | What the command wrote, which is the tool call's output, shown when the call is opened. Rig offers no terminal of its own, but `codex-acp` names its command's terminal so, and sends what the command writes in the updates' `_meta`: `terminal_output_delta.data`, each piece after the last, and `terminal_exit.exit_code`. An exit status that is not 0 is the output's last line. Verified with `codex-acp` 2.14.1 on 2026-12-12. |
| a `diff` in a tool call's content | The counts of lines added and removed on the tool call's line. `d` opens the comparison (section 11.2). |
| other content of a tool call | In the tool call's details (section 10.9). Folded, a preview: its first `agent_tool_output_lines` lines that are not blank, each cut at 100 characters, and a line that says how many more there are. A click on the preview, or `RET` on it, opens the output in place: every line, blank ones too, up to 500 of them, and under them a link, "show less", that folds it again. An open output's lines are not links, so that a press there can start a selection. When there are more than 500 lines, a link above "show less" shows all of them in a buffer. An output that opens and folds has the sign of a line that does, ▸ or ▾, over the end of its first line's indent, and a click on it opens or folds it. |
| `plan` | The entry `▍Plan`, which is always just above the input cell and is replaced whole by each update. |
| a prompt that is queued | Its text, drawn as the user's messages are and followed by "· queued", after the plan and in the plan's entry, until it is sent or taken back (section 9.3). |
| `available_commands_update` | Nothing in the text. The commands are offered when `/` is typed (section 13). |
| `current_mode_update`, `config_option_update`, `session_info_update` | The header line, drawn again. A title from the agent becomes the title of the window's tab. |
| `usage_update` | The right of the status bar (section 13). |
| `notice` | A line in the face `agent-notice`, and a message of the same severity. |
| `compaction_update` | One line: "Context compacted", or why it failed. |
| unknown | Nothing. With `RIG_ACP_LOG` set, it is in the log. |

Signs are `●` for a tool call in progress or done, `○` for one that waits,
`✗` for one that failed, and `⊘` for one that was cancelled. The status is
also a word, so that nothing depends on a sign or a colour alone.

### 10.3 Writing without slowing the editor

Chunks arrive faster than a window needs to be drawn. The session collects
updates and writes to the buffer at most once every 30 ms, as a terminal
does every 4 ms (TERMINAL 4.2). One write replaces the lines of the entries
that changed, and nothing else. A view whose last line was in sight stays at
the end. A view that the user scrolled back stays where it is.

### 10.4 The input cell

The input cell is a multi-line `Minibuffer` that is embedded at the end of
the conversation with `view.embed`. It has its own buffer, so it has its own
undo history, and what the session writes above it cannot disturb what is
being typed.

- The cell is two lines tall while it holds fewer, and grows to twelve. It
  is as wide as the conversation's column, 90 columns of its font at most
  (`COLUMN`, sent as the window's `max_columns`), and its left edge is the
  text's (doc/CONSISTENCY.md stage 4).
- A row inside the cell, under what is typed, has the button that attaches
  files and the mode at the left (section 31), and the model and the
  effort at the right. An agent that has no modes has
  nothing at the left, one that names no model has its own name at the
  right, and one whose model offers no choice of effort (an option of the
  category `thought_level`) has no effort. The row follows the session as
  the header does. A press on the row gives the cell the keyboard.
- The mode, the model and the effort are choices. A click on one shows a
  menu of what it can be, with a mark at what it is, and what is chosen is
  set (`agent.choose`; the engine asks the frontend for the menu with
  `ui.context_menu`). A frontend that shows no menus asks in the prompt
  area, as `agent.mode`, `agent.model` and `agent.effort` do. A mode in
  which the agent does not ask before it acts is asked about first, as
  `agent.mode` asks.
- Shift+Tab in the conversation or the cell puts the agent in its next
  mode, and after the last in the first (`agent.next_mode`). A mode in
  which the agent does not ask before it acts is passed over, so that a
  key that goes round the modes never lands there: the menu or
  `agent.mode` chooses it, after asking.
- `<return>` sends the prompt. `S-<return>` and `C-j` start a new line.
  `C-y` attaches files and a picture from the clipboard, and pastes text
  as `yank` does (section 31).
  Section 17 describes the small change to `Minibuffer` that this needs.
- The history list is `agent`, so `M-p` and `M-n` bring back earlier prompts.
  So do the arrows, as at a shell's prompt (ALG-232): `<up>` on the cell's
  first row goes back a prompt, and `<down>` on its last row comes forward
  one. Elsewhere in the cell they move by a row. A prompt that is brought
  back has the cursor at the end of its first line, so that the next `<up>`
  goes on to the one before. Past the newest prompt is what was being typed
  when `<up>` or `M-p` was first pressed, so that a draft is not lost. While
  the cell holds a prompt as it was brought back, the arrows go on through
  the prompts even where it has candidates, as `/compact` does; once it is
  changed, they choose among the candidates again.
  The list is kept in memory only. `rig/history.py` writes every named history to
  `history.json` while `history_persist` is on, which is the default, and a
  prompt is part of a conversation (A10). Section 17 describes the change
  that keeps this list out of the file. The prompt area uses the same list,
  so the same holds there.
- The completer offers the agent's commands after a `/` at the start, and
  the project's files after an `@`.
- A command and a reference are drawn in the face `agent-reference`, bold
  on a tint above the cell's ground, as they are typed (ALG-224). The
  command is a `/` at the very start and the rest of its word, and only a
  command that the agent offers (`available_commands_update`) is drawn so.
  The references are the tokens that name a file or a kept selection,
  read by `Prompt.references`, which is what the content blocks are made
  from: what is drawn is what is sent (section 26.5). A `/` or an `@` that
  names nothing is sent as words, and is drawn as words. The faces are
  worked out again from the whole text on each change (`Minibuffer.faces`),
  and again when the agent's commands change. The prompt area, where there
  is no cell, draws them in the same way, and the user's message in the
  conversation keeps them where they were (`Entry.marked`). The owner chose
  each of these on 2026-12-14.
- `C-c C-c` cancels the turn, and the keys of section 11 answer a permission
  request, so that neither needs the cursor to leave the cell.
- In a frontend that cannot draw an embedded minibuffer, and whenever
  `agent_input` is `prompt`, the conversation has no cell. `i` or `<return>`
  in the conversation then asks for the prompt in the prompt area, with the
  same history and completer. The terminal frontend is such a frontend.

No command of the standard library uses an embedded minibuffer today, and
none uses a multi-line one. Section 22 lists this as the first fact to
verify, and the prompt area is the fallback if it does not hold.

### 10.5 Keys and commands (`rig/std/agent.py`)

| Command | Key in a conversation | What it does |
|---|---|---|
| `agent.new` | `C-c i n` outside a conversation too | Asks which agent, and starts a session in this project. |
| `agent.show` | `C-c i s` outside a conversation too | Shows this project's conversation, asking which when there are several, and starting one when there is none. |
| `agent.next_waiting` | `C-c i a` outside a conversation too | Goes to the session that has waited longest, in whatever project it is (`doc/SUPERVISION.md`, section 5). |
| `agent.send` | `<return>` in the input cell | Sends the prompt. While a turn runs, it steers the turn, is queued or is sent at once, as the profile's `busy` says (9.3). |
| `agent.queue` | `M-<return>` in the input cell | Sends the prompt when the turn that runs has ended. |
| `agent.prompt` | `i` | Moves to the input cell, or asks in the prompt area. |
| `agent.cancel` | `C-c C-c` | Cancels the turn. |
| `agent.unqueue` | `C-c C-u` | Takes a queued prompt back into the input cell: the one that the cursor is on, or else the last. The button of a queued prompt runs it on that prompt. |
| `agent.allow`, `agent.allow_always` | `a`, `A`; `C-c C-a` in the cell | Answers the oldest permission request. |
| `agent.reject`, `agent.reject_always` | `r`, `R`; `C-c C-r` in the cell | Answers the oldest permission request. |
| `agent.answer` | `C-c i y` outside a conversation too | Asks about the oldest permission request in the prompt area, from any buffer. |
| `agent.diff` | `d`; `C-c C-d` in the cell | Compares the before and after of the tool call at the cursor, or of the oldest request. |
| `agent.open` | `<return>` on a tool call | Opens the file of the tool call at its line. |
| `agent.next`, `agent.previous` | `n`, `p` | Moves to the next or previous tool call. |
| `agent.mode`, `agent.model`, `agent.set` | `m`, `M` | Chooses a mode, a model, or any option that the agent offers. |
| `agent.add_file`, `agent.add_selection` | | Attaches a file, or the selection of the window that was last used, to the prompt. |
| `agent.attach` | a click on the button at the start of the cell's row | Attaches the files chosen in the system's dialog (section 31). |
| `agent.yank` | `C-y` in the cell | Attaches the files or the picture on the clipboard, or else pastes text (section 31). |
| `agent.detach` | a click on the x of a preview over the cell | Takes a file out of what is attached, or a token out of the words (section 31.5). |
| `agent.login`, `agent.logout` | | Section 8. |
| `agent.resume` | | Lists the agent's earlier sessions for this project and continues one (section 14). |
| `agent.restart` | | Starts the process again and continues the session. |
| `agent.close` | `q` closes the window; `s-w` ends the session | Ends the session and stops its process. |
| `agent.log` | | Shows the agent's error output. |
| `agent.list` | `C-c i l` outside a conversation too | Shows the board: every session on one line, with keys that act on the session of the line (`doc/SUPERVISION.md`, section 6). |
| `agent.review` | `v`; `C-c i v` outside a conversation too | Lists what the last turn changed, to compare, restore or comment on (section 27). |
| `agent.comment`, `agent.send_comments` | `C-c = c`; `C-c C-c` in the list | Attaches a comment to a line, and sends the comments as a prompt (section 27.6). |
| `agent.refresh` | | Reads the shell's `PATH` and the programs' versions again. |
| `agent.terminal` | | Starts an agent's own program in the terminal panel (section 15). |
| `agent.show_terminal` | a click on the item in the status bar | Shows the tab of an agent that runs in the terminal panel. |
| `agent.install_hooks` | | Adds Rig's hooks to an agent's hooks file, after showing the lines and asking (section 15.3). |
| `agent.remove_hooks` | | Takes Rig's hooks out of that file, after showing the lines and asking. |

The keys that begin with `C-c i` work in every buffer but an ordinary
terminal, where `C-c` is the program's (`doc/TERMINAL.md`, decision T4).
They work in the tab of an agent's terminal session (section 15).

The application menu gains **Tools/Agents** with New Conversation, Show
Conversation, Cancel and Agent in Terminal. Stage 2 of
`doc/SUPERVISION.md` added Sessions and Next Waiting to it, and the keys
outside a conversation, which begin with `C-c i` (section 12 of that
document). Each command and
option needs `python -m rig.tools.manifest --write` (CLAUDE.md).

### 10.6 The outline

The session puts a function in `buffer.locals["symbols"]` (`rig/outline.py`)
that gives the turns, the tool calls and the plan of the conversation as
symbols. The options sidebar then shows them as a tree, as it shows the
outline of any buffer, and the search of everything finds them. The user
decided on 2026-12-04 that stage 3 builds this.

Since doc/CONSISTENCY.md stage 5: a turn is the first words of what the
user said, and, where two turns begin alike, the time at which each was
sent ("run the tests · 8:10 PM"; a prompt replayed from the agent's
history has no time). A tool call is the words of its line in the
conversation ("Ran date"), so that its verb is said once, and its kind is
`tool-` and the tool's kind, which the Electron frontend draws as the
kind's symbol (`SYMBOLS` in `icons.ts`) and not as the "f" of a function.

### 10.7 The agent's Markdown (`rig/agent/markup.py`)

The agent writes Markdown, and the conversation draws it: the markup is
hidden, and what it marks is drawn in a face. Only the agent's messages are
drawn so. What the user wrote, the agent's reasoning, tool calls and notes
are drawn as they are.

| # | Decision | Reason |
|---|---|---|
| M1 | The buffer keeps the text as the agent wrote it. Spans of the layer `agent` lay over it: `invisible` hides the markup, `face` gives what it marks a face, and `before_text` draws a bullet, a bar or a box in the place of a mark. | The text is copied, searched and kept as Markdown. Both frontends draw it with no change, since the engine leaves out hidden text when it sends a line (ENGINE 4.3). A document drawn from blocks, as the preview of a file is (doc/PREVIEW.md), would have no text in which to select, search or put the input cell. |
| M2 | The parser is that of the preview, `rig/markdown.py`. A piece of text that it gives has its line and its offset, so everything on a line of a paragraph or a heading that is not in such a piece is markup, and is hidden. | No second parser to keep. CommonMark's rules for emphasis are not simple, and a parser of its own here would differ from the preview's. |
| M3 | Bold, italic, struck-out text, code, headings, links, lists, task lists, quotes, rules and code blocks are drawn. A table and maths in TeX are typeset by a frontend that can (M12, M13). HTML is left as it was written. | A table whose pipes were hidden would lose its columns, so a table is drawn whole or as written, and never in between. |
| M4 | A list keeps its indent and its numbers. A bullet `-`, `*` or `+` is drawn as `•`, a task's box as `☐` or `☑`, a quote's `>` as `▎`, and a rule as a line of `─`. A heading's `#`s and the fences of a code block are hidden, but for the name of the block's language. | What is hidden takes no room, and what stands for a mark takes one column, so the text stays where it was written in the line. |
| M5 | A link is drawn in the face `link` and its address is hidden. The span has `help`, which is the address, and the pointer over it is a hand (the face `clickable`, which every theme has, sets `pointer`) and shows the address. A click, or `<return>` on it, opens the address in the system's browser (`browse_url`, `rig/std/links.py`) if its scheme is `http` or `https`. A right click shows a menu: open the link in the browser, copy its address, copy its text. A name of a file is a link to the file when the file exists, and is otherwise left as it was written (`rig/agent/filelinks.py`). The names are those in code (`` `doc/ACP.md` ``) and the addresses of Markdown links that are not web addresses (`[the doc](doc/ACP.md)`). A relative name is looked up in the session's directory, the project's root or the session's worktree. An absolute name, or one that begins with `~`, is looked up where it says. A directory is not a link. A name may end in a line, and a column: `rig/window.py:160`, `rig/window.py:160:5`, or `#L160` in an address. Such a link is drawn as a web address is, with the file's path in `help`. A click, or `<return>`, opens the file in Rig at that line, and a right click shows the menu for a file: open the file, copy its path, copy the text. Each item of the two menus is also a command, which acts on the link at the cursor: `agent.open`, `agent.copy_link_address` (the address, or the file's path) and `agent.copy_link_text` (doc/INTERFACE.md X16). A name is looked up once, when its line has ended, away from the loop. The answer is kept with the message, and the message is drawn again when a file is found. Any other address, such as `file:`, `javascript:` or an application's own scheme, is refused with a message. | The user asked for both kinds of link (section 24, question 10). The agent chooses the address, so the system runs nothing that it names: a web address goes to the browser, and a file is only read, into a buffer of the editor. A `file:` address is still refused, because it could name a program. A name is looked up once, because a message is drawn again as each piece of it arrives (M10). A file that the agent makes after it names the file is not linked: the user chose that (section 24, question 10). |
| M6 | A picture is not drawn. Its description is shown between brackets in the face `link`. | As M5: no address is fetched. |
| M7 | A message is cut into **chunks** at blank lines, and each chunk is parsed on its own and remembered, by its text. A blank line in a fenced code block does not cut, nor does one before an indented line, which may go on with the list above it. | A message arrives in pieces and is drawn again for each (10.3). A piece changes the last chunk alone, so the cost of drawing is that of the last chunk, and not of the whole message. |
| M8 | Where a message was cut is kept with its entry (`Entry.chunks`), and only the lines that arrived since are looked at. | A message of megabytes is not looked at whole for each piece (F15). |
| M9 | A chunk longer than 32 KiB is drawn as it was written. | Parsing it takes about 10 ms, and the last chunk is parsed again for each piece. |
| M10 | While a message is arriving (`Entry.streaming`), the last line of its last chunk is parsed as if what is open at its end were closed: a backtick, `**`, `~~`, and the address of a link. The markup that opens is hidden at once, and the text is in its face from its first character. A message has ended when another entry follows it or its turn ends. It is then drawn again if something was open at its end. | Without it, `**bold` shows its stars until the closing pair arrives, and then the line moves by two columns. A single `*` or `_` is not closed: either may be text, as in a list or a name. |
| M11 | A piece that arrives makes again only the spans that are after the place where the text changed. A span before it that the new drawing has too is kept as it was. | Each span that is made or taken away makes the frontend draw its lines again. A long message would otherwise be sent whole for each piece. |
| M12 | A table is typeset by a frontend that claims the capability `typeset` (ENGINE 4.3). Its first line has an object, `{"table": {"align", "rows"}}`, in the place of its text: each row is a list of cells, the first row is the header, and each cell is a list of pieces, `[text, face]` with a third item `{"command", "title"}` for a link, or `{"math": tex}`. The table's other lines are hidden. The frontend draws an HTML table whose columns size themselves and whose cells wrap, with lines of `divider` between the cells and the header in bold. A link in a cell opens as M5 says. Another frontend is shown the table's lines as they were written, in a font of fixed widths. | The owner asked on 2026-12-12 for a real table, in their words "Real table", knowing that the text in it then cannot be selected in place; copying the answer still gives the Markdown. Columns that line up in a font of fixed widths wrap at the column of 90 (T5), and a wrapped row loses its columns. |
| M13 | Maths in TeX is typeset by a frontend that claims `typeset`: `$...$` and `\(...\)` in a line, and `$$...$$` and `\[...\]` as a block, which may go on over lines. It is found before the Markdown is parsed, and is plain text to the parser, so that `_` and `*` in TeX are not emphasis, `|` is not the edge of a cell, and `\[` is not an escaped bracket. Nothing in code is maths. As in Pandoc, a `$` that opens is not before a space, and one that closes is not after a space nor before a digit; maths in a line also has no `$` in it, so that "$5 and $10" is not maths. The maths is an object, `{"math": tex, "block": true}` for a block; maths over several lines is an object on its first line, and its other lines are hidden. The Electron frontend makes MathML of it with KaTeX, which Chromium draws with the system's maths font. TeX that KaTeX cannot read is shown as written, in the face `error`. Another frontend is shown the TeX as it was written. | The owner chose "KaTeX to MathML" on 2026-12-12. KaTeX reads more TeX than a converter written here would, and its MathML needs no fonts or stylesheet of its own. `trust` is off, so that TeX cannot make a link or load anything. |

**Faces.** `bold`, `italic` and `link` are the editor's own. The theme
`base` gains `agent-heading`, `agent-code`, `agent-code-block` (the ground
of the lines of a code block, a `line` face), `agent-quote`,
`agent-strike` and `agent-mark` (a bullet, a bar, a rule, a language).

**Not done.** The text of a typeset table or of typeset maths cannot be
selected or searched in place (M12). A link is not followed (M5).
The code in a code block is coloured by the Markdown grammar's injections
where the grammar is built, and not otherwise. The mode is still derived
from `MarkdownMode`, so the grammar's colours are laid under these faces,
but only on the lines of an answer's code block (`code_colours` in
`rig/std/agent.py`). Nothing else in the conversation has the colours of
the grammar or of the scanner, which parse the whole conversation as one
Markdown file: a fence in a prompt, a command or a tool's output that
nothing closed made all that followed it a code block, in the face
`string` (ALG-225). So code in a line, and a code block where the grammar
is not built, are in `agent-code` and `agent-code-block` alone.

### 10.8 How a conversation looks in the Electron frontend

The conversation is drawn to be read, not as a file is. These were asked
for by the user, after the Markdown of 10.7.

- **Fonts.** The mode gives the buffer a face for all of its text,
  `agent-prose`, whose family is the system's font of varying widths
  (`system-ui`). The view's info carries it as `face` (ENGINE 7), and
  the Electron frontend puts it on the element that holds the lines. What is
  literal is in the editor's font of fixed widths, the face
  `agent-literal` or one with the same family: code in a line and code
  blocks, HTML and a table that is not typeset (M12), which are left as
  written, a tool's output, and
  in a tool's line the command that is run or the words in quotes. A
  face's `family` may name a generic family, such as `system-ui` or
  `monospace`, which is then not quoted.
- **A command is coloured as a shell script.** The command of a tool call
  that runs one is in the faces that the mode `shell` gives it, over
  `agent-literal`: its strings, comments, variables and builtins in the
  theme's faces of syntax, from the parse tree of `bash` where the grammar
  can be loaded and from the mode's table otherwise. The user asked for it
  in ALG-231. A command longer than 10,000 characters is not coloured
  (`COMMAND_COLOURS`). A tool call's line is not Markdown: its span is
  `plain` (ENGINE 5.4), so the colours of the mode's Markdown are not laid
  under it, and the backticks and stars of a command are not code or bold.
- **No headings and no dots.** A message has no line that names who said
  it, and nothing is drawn before it. The user's messages are on a ground
  of their own, which sets them apart. Each message once began with a
  dot; the owner decided on 2026-12-12 that the dot was "no longer
  needed", first before the agent's messages and then before the user's.
- **The user's messages** are on the ground of the face
  `agent-user-message`, a light tint (`bg-raised`) with the text in the
  text's colour, so that a message weighs as much as an answer. The owner
  chose "lighter than the dark bar" (doc/CONSISTENCY.md Q4); the ground
  turned the theme's colours round before. The face is one of
  `[check] text`, held to 4.5:1. Each of their lines has it, and the ground
  of a message is as wide as its longest line, not the column (`fit` of
  ENGINE 4.3): the owner asked on 2026-12-12 not to "extend it to the far
  right". There is a little room above the first line and below the last.
- **The room** of a conversation is a step of one scale, in ems:
  `ROOM_SMALL` 0.25, `ROOM` 0.5 and `ROOM_LARGE` 1 (`rig/agent/transcript.py`).
- **The end of a turn.** Below the last line of a turn that ended, a line
  in the face `dim` says how long it took and when it ended: "✻ Worked for
  1m 5s · done 8:10 PM". It is drawn below the line, as a block of ENGINE
  4.3, and is not in the text. It has `ROOM`, half a line, of room above it. At
  its right is a button with the icon of a copy, which the owner asked for
  on 2026-12-12. A click runs `agent.copy_answer`, which puts what the
  agent said in the turn on the clipboard and the kill ring: its messages,
  as the Markdown that it sent, with a blank line between each. A turn in
  which the agent said nothing has no button. A conversation that was loaded has none for
  its earlier turns.
- **No rule above the input cell.** The cell has a border of its own.
- **Room at the sides.** The buffer has margins of 1.2 ems at the left and
  the right (`margins` in its locals, FRONTEND 5.3).
- **The user's ground has rounded corners.** Its first line has them at the
  top and its last at the bottom (the row attribute `corners`), and its text
  is inset from its edges (`indent` and `indent_right`).
- **A double click selects a word**, as in any text. MarkdownMode's double
  click, which shows the buffer as a preview, is not bound in a
  conversation.

The terminal frontend has one font. It shows the rest as the Electron
frontend does.

### 10.9 Groups of tool calls

Tool calls that follow one another, with nothing between them, are a
group. The user asked for this: "a group of tool calls should only show the
header line, then an arrow that can be clicked to toggle visibility of the
details. child tool calls should be individually accessible in a similar
manner, in a section below the parent".

- **Closed**, which a group is at first, it is one line that says what its
  tool calls did, with the counts of all their changes, and before it a
  sign, ▸, that it opens (▾ when open), as the file tree has it: "▸
  Created, read, and edited demo.txt, ran 3 commands +9". The sign is
  drawn before the text and is not in the buffer; a click on it is a click
  on the line. The line is in the text's colour, as what a click opens is;
  a status after it is dim, as what is only said is (doc/CONSISTENCY.md
  stage 2). Each verb of the line is bold, in the face `agent-tool-name`,
  so that what the tools did is found at a glance: "▸ **Ran** 2 commands".
  The verbs are those of the tool calls that have finished. Where a group
  worked on one file, the line names it; where on several, it counts them.
  Commands, searches, pages fetched and other tools are counted. A status
  that is not `done` is after it: what of the group most wants the user,
  `needs you` before `running`, `waiting`, `failed` and `cancelled`. A
  group of one tool call is that tool call's own line.
- **Open**, with a click on its line or `<return>` there, it is the line
  and under it a box, on the ground of the face `agent-tool-box`, rounded
  at its top and its bottom, with a rule between its rows. Each tool call is
  a row of the box: "▸ Edited demo.txt +2", its verb bold, in the face
  `agent-tool-name`, and the rest in the text's colour. The bold word is
  the tool: its verb, or, for a tool of the kind `other`, whose verb is
  only "Used", the tool's own name, which is its title, and "Used" is dim:
  "Used **ToolSearch**". A command is in the font of
  fixed widths, as are the words in quotes of another title.
- **A long title is cut.** The user asked for this: "I don't need to see
  the full command in the main chat unless I click on it to expand and view
  the entire command; trim the initial displayed command to 1 or 2 lines"
  (ALG-230). A tool call's line, the line of a group of one or a row of a
  box, shows at most 160 characters of its title, about two lines, and
  ends in "…" where it is cut (doc/INTERFACE.md T6). Opened, it shows the
  whole title. A tool call that a request waits on is open, so the whole
  command is read before it is allowed.
- **A tool call's row opens** its details, under it in the box: the
  options of a request that waits on it, the file it worked on (a click
  opens the file at the line), the files it changed under unsaved text,
  the lines its change adds and removes with their numbers and a few
  lines around them (at most 40, and then a link to the comparison), and
  its output, which folds as section 10.2 says. A group of one tool call
  shows its details when it is opened.
- **What wants the user is never hidden.** A tool call that a request
  waits on, or that changed a file under unsaved text, has its group and
  its details open, whatever the user chose. When it no longer does, they
  are as the user left them.
- **The entries.** Each tool call is still an entry of its own. The first
  of a group leads it: it draws the group's line, and while the group is
  closed the others draw nothing. A change to any tool call of a group
  draws all of them again, because the line, the corners of the box and
  what is open depend on all of them. A turn that ended at a tool call of a
  closed group says how long it took under the group's line.
- `n` and `p` go among the lines of tool calls that are shown: a closed
  group is its one line.
- The pointer over what a click follows in a conversation is a hand: a
  group's line and its sign, a tool call's row, an option, a link of the
  output. The session gives each link the face `clickable` as well as its
  own, and the sign has it too.

### 10.10 Pictures and PDFs (`rig/agent/transcript.py`)

The owner asked on 2026-12-12 that "if a file is read by a tool call, the
image" be shown "inline in a chat session", and then "the same for inline
pdfs".

| # | Decision | Reason |
|---|---|---|
| I1 | A tool call shows each picture and each PDF in its content: an image block, or a resource whose bytes are PNG, JPEG, GIF, WebP or PDF. If it has none and it is a `read`, it shows the file that it read, if that is such a file by the ending of its name and is there. A picture in an agent's message is an entry of its own, after what the message said before it. SVG is not shown: it is a document, which may hold scripts. | An agent that reads a picture sends it, and the model sees it. One that reads a PDF often sends its text alone, so the file is the only way to show it. |
| I2 | Each is a row whose text is its name between brackets, `[plot.png]`, and an inline object stands in the place of that text: `{"image": resource, "alt": name}` or `{"pdf": resource, "name": name}` (ENGINE 4.3). A frontend that draws neither shows the name. | The terminal frontend says what is there in the same words (PL2). |
| I3 | The rows are under a closed group's line, for every tool call of the group, and in the box of an open group under each tool call's row. The output's lines say nothing of them. | A picture is what the user wants to see of such a call, so folding the group does not hide it. It is shown once, wherever the group shows its tool calls. |
| I4 | A picture is kept as a resource of the editor, by its bytes, once however often it is sent. A PDF that is sent as bytes is written to a file in a folder of the conversation's own, because a PDF is shown from a file (doc/MEDIA.md). A file that a tool read is kept as a copy in that folder, of the file as it was read, unless it is over 64 MiB, which is shown from where it is. The conversation lets go of them, and its folder is removed, when its buffer is killed or it is drawn again from its start. | A tool call's content is sent again with each update. A frontend loads a picture again whenever a window shows it afresh, as after a switch of projects, and an agent often removes or writes again the pictures that it made and read. |
| I5 | The Electron frontend draws a picture at most as wide as the column and 24 lines tall, and a PDF in the browser's own viewer, as wide as the column and 30 lines tall. Inside the viewer the keyboard and the wheel are the viewer's, as in doc/MEDIA.md M8. | The conversation around it stays in view. |
| I6 | A click on a picture, or `RET` on its row, shows it enlarged: `media.enlarge` has the frontend draw it as large as the window allows, in front of everything, until `<escape>`, `C-g`, its x or a click around it closes it. A PDF has a button over its viewer's bottom right corner, where the viewer has no controls, that does the same, since a click inside the viewer is the viewer's, and a picture attached to a prompt is enlarged by a click on its preview. What is enlarged is in doc/MEDIA.md's viewer, with its sizes and its keys (`+`, `-`, `0`, `1`). A frontend without the capability `show_media` is not asked, and `RET` there opens the tool call's file, as before. | The owner asked on 2026-12-14 that a click on a picture "expand" it "so that it can be read": I5 keeps them small, and a PDF's pages at the width of the column cannot be read. |

## 11. Permission requests

An agent decides when to ask. Rig shows the question and returns the answer,
and adds no question of its own. Rig adds no rules and no sandbox of its
own either: the agent's guard is the only guard, which the user confirmed
on 2026-12-04.

### 11.1 Asking

`session/request_permission` carries a tool call and a list of options. Each
option has an identifier, a name, and one of four kinds: `allow_once`,
`allow_always`, `reject_once`, `reject_always`.

- The handler puts the request in the session's list, changes the state to
  `asking`, draws the options under the tool call, and waits on a future.
- The keys `a`, `A`, `r` and `R` choose the first option of each kind. An
  agent may send several options of one kind, or options with names of its
  own, so each option is also a link that can be clicked or chosen with
  `<return>`.
- The answer is `{"outcome": {"outcome": "selected", "optionId": ID}}`.
- When the conversation is in no window of a frame that has the keyboard,
  the frame's bell is rung and a message says "Claude needs you (rig)". The
  status bar's item is a link to the conversation. `agent.answer` then asks
  in the prompt area with one key for each option, which is `Ask.char`.
- Several requests may wait at once, because tool calls run in parallel.
  They are answered oldest first, and each is shown under its own tool call.
- A request is never answered by a rule of Rig's, and never by a timer. A
  session may wait for as long as the person takes.
- Cancelling the turn, closing the session, or the death of the process
  answers every waiting request with `cancelled` or drops it.
- A switch of project cancels a prompt in the prompt area (WORKSPACE 4.2).
  The request itself is in the session and not in the prompt, so it is still
  waiting when the user comes back.

### 11.2 Seeing the change first

When the tool call of a request has a `diff` in its content, `d` shows it.
Two temporary read-only buffers are made with `rig.std.diff.temporary`, one
with `oldText` and one with `newText`, each in the mode of the file's name,
and `Diff` compares them (WORKSPACE 8). The comparison takes the place of
the frame's last comparison, since a frame shows one at a time. `diff.close`
goes back to the conversation.

After an edit is allowed and made, the agent has written the file. The gutter
marks of `rig/gitmarks.py` and the git panel in the details sidebar then
show the change as they show any change.

### 11.3 Modes that do not ask

Rig cannot make an agent ask. It can show when an agent will not. A session
whose mode is in the profile's `unguarded` list has its header and its item
in the status bar in the face `agent-unguarded`, with the words "no
approvals". The one item that counts the sessions of all projects
(`doc/SUPERVISION.md`, section 5) has the face and the words when any
session that it counts is in such a mode. `agent.mode` asks "Claude will not ask before it acts. Use this
mode?" before it selects such a mode. One confirmation each time is enough,
which the user decided on 2026-12-04.

## 12. Context, and the files that change

### 12.1 What a prompt carries

- The text of the input cell is a `text` block.
- `agent.add_file` attaches a file with no token in the words: a preview
  over the input cell shows it (section 31.6). When the prompt is sent, it
  is a `resource_link` block with a `file://` address, which every agent
  must accept, or a picture (AT3). A token such as `@rig/git.py` that is
  typed becomes such a block in its place in the words.
- `agent.add_selection` attaches the selected text. For an agent with the
  capability `embeddedContext` it is a `resource` block whose address names
  the file and the lines. For any other agent it is a fenced block of text
  after a line that names the file and the lines.
- The option `agent_context` is `none` by default (A11). With `file`, the
  file of the window that was last used is attached to each prompt as a
  link. With `selection`, its selection is attached too. The conversation
  then has a line under the prompt, "Attached: rig/git.py", so that nothing
  is sent that is not shown.

### 12.2 Unsaved buffers

An agent reads files, not buffers. If a buffer of the project has unsaved
changes when a prompt is sent, the agent would work from older text. The
option `agent_unsaved` says what happens: `ask` (the default) asks "3
buffers have changes that Claude will not see: s save all, i ignore, q
cancel", `save` saves them, and `ignore` sends the prompt. The user confirmed
`ask` as the default on 2026-12-04.

The question is not asked for a session whose agent has the buffer tools of
section 28, because that agent reads the unsaved text itself (28.6).

### 12.3 Files that the agent changes

The agent writes files with its own tools. `rig/disk.py` already brings a
buffer with nothing unsaved up to date, as one undo step, and already warns
about a buffer with unsaved changes and leaves it alone. The session calls
`editor.disk.look()` when a tool call of the kind `edit`, `delete`, `move`
or `execute` completes, and when a turn ends, so that the change is seen at
once and not after the next poll. The git panel is refreshed at the same
moments.

An agent may write a file whose buffer has unsaved changes, because the
user typed in it during the turn or chose `ignore`. The buffer is left
alone, as today. The conversation then says "differs from your unsaved
text: rig/git.py" under the tool call, and that line is a link to a
comparison of the buffer with the file on disk, made with
`rig.std.diff.temporary` as in section 11.2. The user decided on 2026-12-04 that stage 5 has this.

With the option `agent_follow` on, the window that was last used shows the
file and line of each tool call as it starts, in the way that Zed's "follow"
does. It is off by default.

## 13. Modes, options, commands and usage

- An agent that sends `configOptions` has its options chosen with
  `session/set_config_option`. `agent.mode` chooses among the values of the
  option whose category is `mode`, `agent.model` among those of the category
  `model`, and `agent.set` asks which option and then which value.
- An agent that sends only `modes` has `agent.mode` call `session/set_mode`.
- The header line of the conversation shows the current mode and model.
- The agent's slash commands are sent as the text of a prompt, which is how
  ACP runs them. The completer of the input cell lists them with their
  descriptions.
- `usage_update` gives the tokens in the context and the size of the context.
  The ring beside the effort in the input cell and the context panel of
  the options sidebar say it; the status bar does not, which the owner
  decided on 2026-12-12 (doc/CONSISTENCY.md, Q1). When the window that the
  status bar describes shows a conversation, the right of the status bar
  has the cost when the agent sends one, "Cost $0.42", whose tooltip says
  that it is the agent's own figure. It has no "Ln, Col": a conversation's
  mode has no positions. The mode gives these items with `Mode.status`.
- The left of the status bar has one item for each session of the frame's
  project that is not `idle`, as section 9.1 lists. The item is a link to
  the conversation. Section 17 describes the change to the status bar that
  this needs.
  Since stage 2 of `doc/SUPERVISION.md`, a session has an item of its own
  only while at most two sessions of all projects are not idle and all of
  them are in this project. Otherwise one item counts the sessions of all
  projects (section 5 of that document).

## 14. Continuing a session

- `agent.resume` starts a process, calls `session/list` with the project's
  root as `cwd`, and offers the sessions by title and date. The chosen one
  is continued on that same process.
- Continuing uses `session/load` when the agent has `loadSession`. The agent
  then sends the whole conversation again as updates, and the buffer is
  filled from them. Otherwise `session/resume` is used, and the conversation
  starts with the line "Earlier messages are kept by Claude and are not
  shown here".
- The session file (`rig/session.py`) keeps, for each conversation that is
  open in a window, the profile's name, the session's identifier, the
  project and the title. It keeps no text (A10). For a session in a
  worktree of its own it keeps the worktree's directory as `root`, and the
  project's root and the worktree's top directory beside it (29.8). It also
  keeps where the user put the session's line on the board, with the pin,
  the note and the group (`doc/SUPERVISION.md`, section 6). It also keeps
  the value of the session's options of the categories `model` and
  `thought_level`, as `model` and `effort`.
- A session that is continued is set back to the model and the effort that
  it had, whether Rig started again or `agent.restart` started its agent
  again. An agent may open it with others: Codex continues a session with
  the model of its own settings, and says that the session was recorded
  with another. Once the session is open, and before it takes a prompt,
  Rig sets each option that differs with `session/set_config_option`, the
  model first, because the efforts that an agent offers depend on its
  model. A line in the conversation says what was set back: "Set the model
  back to GPT-6.3 Astra, as this conversation had it". A value that the
  agent no longer offers is left as the agent has it, and a value that the
  agent refuses is said in a warning. The mode is not set back: a mode in
  which the agent does not ask before it acts is asked about first, each
  time that it is chosen (11.3). The
  owner asked for this on 2026-12-14: "sessions restored should always
  revert/default to the model they used prior to session restore".
- When the engine starts again, such a window shows a conversation with one
  line: "This session stopped when Rig stopped. Press `<return>` to continue
  it." Once the windows are back, Rig continues it with no `<return>`, as
  `agent.restart` would, and gives it its input cell. The cell has the
  keyboard only if the window that has it shows the conversation. A
  conversation in a tab that is not on show, or in a project that is not
  on show, is given its cell when a window shows it: at a click on its
  tab, or when the frame switches to its project. Any conversation whose
  agent runs and that a window shows without a cell is given one then, so
  that a conversation on show is never without its input. A conversation
  is shown in its own project: `agent.show`, `agent.restart` and the other
  commands that show one take the frame there first, as a file is shown
  (doc/WORKSPACE.md 4.1). The view of a cell stays with the frame when it
  switches projects, so that a window of any project that shows the
  conversation draws it. The owner decided this on 2026-12-12: "when
  resuming a session (e.g. when we restart the application), auto-resume
  the conversation. don't require the user to hit enter." Starting Rig is
  the person's action that R6 asks for. A conversation is not continued
  by itself, and keeps its line, when its agent was never agreed to in
  its project, when its directory has gone, or when another Rig holds its
  worktree. `<return>` then asks, or says why.

## 15. Agents in the terminal panel (A5)

`agent.terminal` asks which agent and runs its own program, `claude`,
`codex` or `agy`, in a new tab of the terminal panel. The program is the
vendor's whole interface, signed in as the user. Rig adds one thing: the
program reports what it is doing through the vendor's hooks, so that a
terminal session has a state, an item in the status bar and a notification,
as an ACP session has.

In the tab of a terminal session, `C-c` begins a key of Rig's, as it does
in every other buffer, and `C-c C-c` sends the program its `C-c`. Every
other terminal sends `C-c` to its program. The owner decided this on
2026-12-10 (decision S14 of `doc/SUPERVISION.md`), so that `C-c i a` goes
on from a terminal session to the next session that waits.

### 15.1 The socket (`rig/agent/hooks.py`)

- The first terminal session makes a Unix socket `agent-PID.sock` in the
  runtime directory, with mode 0600, served on the loop with
  `asyncio.start_unix_server`.
- The socket takes one line of JSON and answers with one line. It accepts a
  report from a hook and nothing else. It is not the engine's own socket,
  which can evaluate code (ENGINE 4.1), and it cannot reach it.
- Each terminal session has a token of 16 random bytes. A report with an
  unknown token is dropped.
- The program's environment has `RIG_AGENT_SOCKET` and `RIG_AGENT_TOKEN`, and
  has the API keys removed as in section 7.2. In a terminal that the user
  opened, nothing is removed: that shell is the user's.

### 15.2 The program that a hook runs (`rig/agent/hook.py`)

A hook's command is `PYTHON -I FILE 2>/dev/null || true`. PYTHON is the
engine's own Python, and FILE is the path of `rig/agent/hook.py`. The
program reads the hook's JSON from its input, adds the token, sends one line
to the socket, prints what the answer asks it to print, and exits with
status 0.

- When `RIG_AGENT_SOCKET` is not set, it prints nothing and exits with
  status 0. A hook that is installed for all of a user's sessions therefore
  does nothing in a session that Rig did not start.
- When the socket does not answer within 2 seconds, it does the same. A hook
  of Rig's never blocks an agent and never decides anything for it.
- The command is the same text every time for one installation of Rig,
  because Codex trusts a hook by the hash of its definition.
- The file is run by its path, and not with `-m rig.agent.hook`. With `-m`,
  Python imports the package `rig` first, and that import is the whole
  editor (section 26.6). The file imports nothing from `rig`, so that it
  starts fast.
- The end of the command makes it succeed with no output when the Python or
  the file is no longer there. A Python that cannot open its file exits with
  status 2, and Claude Code and Codex stop what they were doing when a hook
  exits with that status.

### 15.3 What each vendor's hooks give

| | Claude Code | Codex | Antigravity CLI |
|---|---|---|---|
| How the hooks are given | A settings file for this run: `claude --settings FILE`. | `hooks.json` in `$CODEX_HOME`, or `~/.codex/hooks.json`, written by `agent.install_hooks` when the user agrees. | Only `~/.gemini/config/hooks.json`, written by `agent.install_hooks` when the user agrees. |
| Trust | none needed | The user reviews and trusts the hooks. Codex asks when it starts, and `/hooks` shows them. | none for the user's own file |
| Session started | `SessionStart` | `SessionStart` | `SessionStart` |
| Working | `UserPromptSubmit`, and `PostToolUse` after a question | `UserPromptSubmit`, and `PostToolUse` after a question | `PreInvocation` |
| Needs the user | `PermissionRequest`, and a `Notification` of a question | `PermissionRequest` | no event |
| Turn ended | `Stop`, and the `Notification` of a minute with no prompt | `Stop`. `Interrupt` ends a turn without notice. | `Stop` |

- A hook of Rig's returns no decision. The agent's own question appears in
  the terminal, where the user answers it.
- A terminal session has no conversation in Rig. Its item in the status bar
  is a link to its tab in the terminal panel.
- `agent.install_hooks` shows the file and the lines that it will add, and
  asks before it writes (R7). `agent.remove_hooks` shows the lines that it
  will take out, and asks too.
- For the Antigravity CLI the states are only "working" and "done", because
  it has no event for a question.
- Codex cannot be given Rig's hooks for one run (F11, section 26.6).

### 15.4 The plan's limit, for Claude

Claude Code gives its status line command the share of the 5-hour and 7-day
limits that is used. No other interface gives it. When the option
`agent_claude_status_line` is on, the settings file of section 15.3 names
the command of section 15.2 as the status line command. The command reports
the numbers to Rig, which shows `5h 42% · 7d 18%` in the status bar, and
prints a short line of model and context for Claude Code to show. This takes
the place of a status line that the user configured, in sessions that Rig
starts and in no other, so the option can be turned off. The numbers are at
the right of the status bar while the session's terminal has the keyboard.

### 15.5 What is left out

Claude Code can show its edits in an editor's own comparison and can see the
editor's selection, through a local server that the editor runs. That
protocol is not published. It was worked out by the authors of a Neovim
plugin, and a contribution of it to Zed was reportedly closed for wanting
Anthropic's approval. It is not part of this plan.

## 16. Reading and writing through buffers (stage 7, cancelled)

Stage 7 is cancelled, because none of the three agents calls
`fs/read_text_file` or `fs/write_text_file`, even when Rig offers them.
Section 26.7 says how that was found. So `initialize` still leaves `fs` out,
and an agent reads and writes files with its own tools. The question of
section 12.2 is still asked, and section 12.3 still looks at the disk after
an agent's edits.

An ACP client may offer the two methods. An agent that uses them reads what
is in the editor and not what is on disk, and writes through the editor. For
Rig that would have meant that an agent sees unsaved text, and that it edits
the buffer itself, even a buffer with unsaved changes. Without the methods
an agent writes to disk. Rig then reloads a buffer that has nothing unsaved,
and that reload is one undo step (section 12.3), so the user can already
undo such an edit there. A buffer with unsaved changes is left alone. The
buffer tools over MCP (section 28, ALG-55) give every agent unsaved text and
edits in the buffer itself, and they do not use the two methods.

The stage had two conditions. The first was that at least one of the three
agents calls the methods when they are offered, and it does not hold. The
second was that the agents have not moved to ACP version 2, which removes
the methods. The adapters for Claude and for Codex now hold both versions
of the protocol, and Rig asks for version 1.

The design is kept here, because a later version of an agent may start to
call the methods.

- `fs/read_text_file` gives the text of the buffer that visits the path, and
  otherwise reads the file in a worker thread through `rig.safeio`. `line`
  and `limit` select lines.
- `fs/write_text_file` on a path that a buffer visits replaces the lines that
  differ, with the comparison of `rig/disk.py`, inside `buf.undo.group()`,
  and then saves the buffer. On any other path it writes the file as
  `Buffer.save` does: a temporary file in the same directory, renamed over
  the target.
- A path that is not absolute is refused with the error -32602.
- The question of section 12.2 is not asked for an agent that reads through
  buffers.

The design leaves two questions open, and they must be answered before it
is built.

- Whether a write may touch a path outside the project's root. An agent's
  own tools are not held to the root, so a limit here would be new.
- What a write does to a buffer that has unsaved changes of the user's.

## 17. Changes to the rest of the engine

Each of these is general, and the agent mode is its first user.

- `rig.transport.Transport` takes the framing as an argument: a function
  that encodes a message and a class that decodes bytes. The default is
  `rig.lsp.framing`. The module moves to `rig/transport.py`, with the old
  name kept as an alias, because it is no longer only for language servers.
- `Transport` takes `environment`, a whole environment that the program is
  given as it is. `env`, which adds to the engine's environment, stays.
- `Minibuffer` takes a mode, so that a multi-line minibuffer can bind
  `<return>` to submitting. The default stays `C-<return>`.
- The left of the status bar gains the items of the sessions, in the way
  that it has the items of `rig.debug.status`. The five-item limit at the
  left still holds. `_QUIET` gains `"agent "`, so that the long-lived task
  of a session is not shown as running for ever. The right of the status bar
  needs no change: the mode gives its items with `Mode.status`.
- `rig.session` lets a buffer with no file be kept and brought back: a
  buffer may set `locals["session_kind"]` and `locals["session_state"]`, and
  a module registers the function that makes such a buffer again, with
  `rig.session.register`. The state is a table that JSON can hold, or a
  function that gives one.
- `open_terminal` in `rig/std/terminal.py` takes a function to call with the
  exit status when the program exits.
- The mode of a terminal gives the status bar the items of the function
  that is the buffer's `terminal_status`, so whoever started the program can
  say something of it at the right of the status bar.
- The themes gain the faces `agent-user`, `agent-agent`, `agent-thought`,
  `agent-tool`, `agent-asking`, `agent-notice` and `agent-unguarded`, and
  those of an agent's Markdown (10.7). They
  are added to the theme `base` (THEMES 5). Stage 3 checks what a theme that
  does not define them shows.
- `rig.history` lets a history be named as kept in memory only.
  `Histories.take` passes over such a list, as a prompt that hides what is
  typed already keeps no history.
- The hooks `agent_session_started`, `agent_turn_ended` and
  `agent_permission_requested` are added, for extensions.
- The Python interface of the agent mode is marked `@provisional`
  (`rig.stability`), as `rig/outline.py` is: its hooks, and the classes
  `Session` and `Profile`. The user decided this on 2026-12-04.

## 18. The protocol and the frontends

The protocol between the engine and a frontend does not change. A
conversation is a buffer, the input cell is an embedded minibuffer, the
status bar's items are items, and the bell is the bell.

- **Electron** is expected to need no new TypeScript. If stage 2 finds that
  an embedded multi-line minibuffer is not drawn or does not take the
  keyboard, the repair is in `view.ts`, and the smoke test covers it.
- **The terminal frontend** shows a conversation as a buffer in its one
  window and asks for prompts in the prompt area. It has no status bar, so a
  session that needs the user is announced by the bell and a message.
- `npm run smoke` gains checks in stage 3, run against the scripted agent of
  section 20.

## 19. Options

| Option | Default | What it does |
|---|---|---|
| `agents` | `{}` | Profiles, and changes to the built-in ones (section 7.1). Not a project option. |
| `agent_default` | `""` | The agent that `agent.show` starts with no question. A project option. |
| `agent_input` | `inline` | `inline` for the input cell, `prompt` for the prompt area. |
| `agent_unsaved` | `ask` | `ask`, `save` or `ignore` (section 12.2). A project option. |
| `agent_context` | `none` | `none`, `file` or `selection` (section 12.1). |
| `agent_follow` | off | Shows each file that the agent touches. |
| `agent_show_thoughts` | off | Shows the agent's reasoning unfolded. |
| `agent_tool_output_lines` | 10 | How many lines of a tool's output the details of a tool call show while the output is folded (sections 10.2 and 10.9). |
| `agent_notify` | on | Rings the bell when the user is told of a session that is not on screen. When that is, is in `doc/SUPERVISION.md`, section 7. |
| `agent_claude_status_line` | on | Section 15.4. |
| `agent_snapshot` | on | Records the working tree in git when a turn starts (section 27.1). Not a project option. |
| `agent_buffer_tools` | on | Gives the agent of an ACP session the tools that read and edit buffers (section 28). Not a project option. |
| `agent_worktree` | `ask` | When a session gets a git worktree of its own: `ask`, `always` or `never` (section 29.2). A project option. |
| `agent_worktree_setup` | `""` | The command line that prepares a new worktree (section 29.3). A project option, whose line is asked about. |

## 20. Stages

Each stage is one branch and one pull request, ends in something that runs,
and adds its "as built" notes to this document. Every stage runs
`ruff check .`, `ruff format .` and `npx --yes pyright`, and the tests that
it names. A stage that adds a command or an option runs
`python -m rig.tools.manifest --write`.

**The scripted agent.** `tests/acpkit.py` is a program that speaks ACP on its
standard input and output and plays a script that its arguments name. The
scripts cover a turn of text in chunks, tool calls with a comparison, a
permission request, a plan, options and modes, a login that is wanted,
several sessions to list, a load that sends a conversation again, a message
of several megabytes, a line that is not JSON, a crash in the middle of a
turn, and an agent that never answers. Every automated test below uses it. No automated
test uses a vendor's agent, because that needs an account and uses a plan.

The user decided on 2026-12-04 that CI gets one job that runs the engine's
tests on Linux, so that these tests are run before a merge. Ruff, pyright,
the manifest check and the benchmark are still run on the machine that
writes the change.

1. **The client, with no engine** (ALG-47). `lines.py`, `jsonrpc.py`, `acp.py`,
   `find.py`, `profiles.py`, the two arguments that `Transport` gains
   (section 17), and the tool `python -m rig.tools.acpcheck NAME`.
   - The tool starts a profile's agent, sends `initialize`, and prints the
     agent's name, version, capabilities and ways to sign in. With
     `--session` it also calls `session/new` and prints the modes, options
     and commands, and whether the agent wanted a login. It sends no prompt,
     so it uses none of a plan.
   - Unit tests: `tests/test_agent_jsonrpc.py` with two peers joined back
     to back (requests, errors, handlers, closing) and the framing (a
     message in pieces, several in one piece, a bad line, a line that is too
     long), `tests/test_agent_acp.py` (each record from its JSON, unknown
     fields and kinds), `tests/test_agent_find.py` (cleaning an environment,
     reading a version, a profile from the option).
   - `tests/test_lsp.py` and `tests/test_dap.py` are run, because the
     transport that they use has changed.
   - It ends with the tool run against the three real agents by hand. That
     settles F2 to F6, F9 and F16 of section 22 before anything is built on them.
2. **A conversation with the scripted agent** (ALG-48). `session.py`, `transcript.py`, the mode, the buffer, the input cell, and
   the commands `agent.new`, `agent.show`, `agent.send`, `agent.prompt`,
   `agent.cancel`, `agent.close`, `agent.log`, `agent.list`.
   - A permission request is asked in the prompt area with `Ask.char`.
   - `agent.new` asks once for each project and agent before it starts an
     agent (section 9.2).
   - The benchmark gains a run in which the scripted agent streams while
     keys are typed (section 20.1).
   - Unit tests: `tests/test_agent_transcript.py` (the lines and spans for
     each kind of update, an entry replaced in place, chunks joined by
     `messageId`).
   - Integration tests under `HeadlessUI`: `tests/test_agent.py` (a turn that
     streams, cancelling, closing, a process that dies, a login that is
     wanted, an input that is not disturbed while text arrives, two sessions
     in two projects, the process stopped with the engine).
   - It settles F1: whether the input cell works in Electron. If it does
     not, the stage ends with `agent_input = prompt` as the default and a
     note of what `view.ts` lacks.
3. **Everything that an agent sends** (ALG-49). Permission requests under their tool
   calls with keys and links, `agent.diff`, `agent.open`, the plan, modes
   and options, the completer for commands and files, usage, the status
   bar's items, the bell, thoughts, notices, elicitation
   forms, the faces, the menu, and the outline of a conversation (section
   10.6).
   - Integration tests for each, and `tests/test_workbench.py` for the items.
   - `npm run smoke` gains: a conversation opens in a window beside the
     file; typing in the input cell and sending shows the reply; a
     permission request is answered by a click; the status bar shows the
     item and loses it.
4. **The three vendors** (ALG-50). The built-in profiles with what stage 1 found,
   signing in through the terminal panel and through `authenticate`, the
   lines about billing, `agent.login`, `agent.logout`, `agent.refresh`, and
   the checks for missing programs and old versions.
   - Integration tests use the scripted agent for each path of section 8.
   - Items 1 to 5 of section 21 are then done by hand for each vendor and
     written down.
5. **Working with the editor** (ALG-51). `agent.add_file`, `agent.add_selection`,
   `agent_context`, the question about unsaved buffers, looking at the disk
   after edits, the notice of an edit that collides with unsaved text, `agent_follow`, queued prompts and `agent.unqueue`,
   `agent.resume`, `agent.restart`, and keeping conversations in the session
   file.
   - By hand: item 6 of section 21, for each vendor.
6. **Agents in the terminal panel** (ALG-52). `hooks.py`, `hook.py`, `agent.terminal`,
   `agent.install_hooks`, `agent.remove_hooks`, and the plan's limit for
   Claude.
   - Unit tests for the hook's program, with and without a socket.
   - Integration tests run a script in the terminal that calls the hook's
     program as a vendor would, and check the state and the status bar.
   - By hand: each vendor's program once, with section 21's list.
7. **Reading and writing through buffers** (ALG-53). Cancelled, because
   section 16's condition does not hold (26.7).

Stages 1 to 4 give the requirement: all three subscriptions, usable in a
window of Rig. Stages 5 to 7 can be reordered or dropped.

**After stage 4: buffer tools over MCP.** The user decided on 2026-12-04
that this is on the roadmap. Rig runs an MCP server whose tools read and
edit buffers, and names it in the list of MCP servers of `session/new`. An
agent then sees unsaved text and edits through the undo tree, which no
vendor's agent can do by itself. It does not use the `fs` methods that ACP
version 2 removes, so it can take the place of stage 7 for an agent that
does not call them. Its ticket is ALG-55. It has no stage number, and its
design is section 28. The evaluation of Python in the editor is not part of
it (section 23).

**Between stages 5 and 6: the review of a turn.** The user decided on
2026-12-04 that this is on the roadmap, before stage 6. It has three parts.
Rig records the working tree in git at the start of each turn, as a commit
that no branch points to, and touches neither the user's index nor the
user's branches. A buffer lists the files that the turn changed, each line
opens the comparison of the snapshot with the file now, and a key restores
one file or all of them. A comment can be attached to a line of a
comparison, and the comments are sent together as the next prompt. Restoring
files does not change what the agent remembers, so the conversation tells
the agent what was restored. A snapshot belongs to a turn, so it cannot tell
apart two agents that work in one project at once. A project with no git
repository gets no snapshot. Its ticket is ALG-56, and its design is
section 27.

**The supervision of many sessions** (ALG-57) has a design of its own,
`doc/SUPERVISION.md`. The user decided on 2026-12-04 that it aims at 10 to
30 sessions of one person first, and not at hundreds under an orchestrator.
The buffer of `agent.list` is the home of the view of many sessions (A14).
The user decided on 2026-12-05 that a session can have a git worktree of
its own, that the project sidebar shows how many sessions of each project
wait, and that the file tree gets no marks. The research behind it is
`reports/Visual interfaces for supervising agents.md`, which is not tracked
by git.

### 20.1 How success is measured

The user decided these on 2026-12-04. No fixed set of coding tasks is used.
How well an agent solves a task is the doing of the vendor's program, so a
set of tasks would measure the vendors and not Rig.

1. **The requirement is met.** For each of the three vendors, items 1 to 5
   of section 21 pass, and the vendor's own account page shows the turn against
   the plan and not against an API key. It is checked at the end of stage 4.
2. **The editor is not slowed.** `python -m rig.tools.bench` stays within its
   limit while the scripted agent streams text into a conversation in
   another window, and no turn of the loop that agent code causes takes
   longer than 50 ms. Stage 2 adds this run to the benchmark.
3. **The owner chooses it over the terminal.** After stage 5, the owner works
   one of Rig's own tickets from start to merge in the agent mode, once with
   each vendor, and writes down each moment of going back to the vendor's
   program in a terminal. Each is a gap, and the list goes in the "as built"
   notes.

The measures for many sessions wait for the supervision design: the time to
reach the session that needs the user, the interruptions in an hour, and
the share of changes that were accepted without opening the comparison.

## 21. Checking with the vendors' agents, by hand

CI cannot hold an account, so each of these is done by a person who is
signed in, once for each vendor. Items 1 to 5 are done at the end of stage
4, item 6 at the end of stage 5, and item 7 at the end of stage 6, because
each needs what that stage builds. The user has a subscription with each of
the three vendors (2026-12-03), so all three can be checked. The result is
written in the "as built" section with the versions of the programs and the
date.

1. With no login: a new session says "Not signed in", `agent.login` runs the
   vendor's sign-in in the terminal panel, and the session then starts.
2. With an API key in the environment: the key is not passed, the first line
   says so, and the vendor's own account page shows the turn against the
   plan and not against the key.
3. A turn that reads a file, edits it after a permission request, and runs a
   command. The comparison is right, the buffer comes up to date, undo takes
   the edit back in the buffer, and the git panel shows the change. At stage
   4 the buffer comes up to date when `rig/disk.py` next looks at the disk,
   as it does for any file. Stage 5 makes it look at once.
4. Cancelling a turn that is running a command.
5. Changing the mode and the model.
6. For stage 5: closing Rig in the middle of a session, starting it again,
   and continuing the session.
7. For stage 6: the vendor's program in the terminal panel shows its state
   in the status bar, and rings the bell when it wants an answer.

## 22. Facts to verify

| # | Fact that the design assumes | Checked in | If it does not hold |
|---|---|---|---|
| F1 | Electron draws an embedded multi-line minibuffer and gives it the keyboard. | Stage 2: the keyboard held and the drawing did not, and it was repaired (26.2) | The prompt area is the default input until `view.ts` is repaired. |
| F2 | With `CLAUDE_CODE_EXECUTABLE` set to the user's `claude` and no API key in the environment, the adapter for Claude uses the user's subscription login. | Stage 1: it holds (26.1) | The profile's `env` changes, or the adapter's own copy of `claude` is used. |
| F3 | The identifiers and types of each agent's `authMethods`, and which of them is the subscription. None of the adapters' pages states them. | Stage 1: found (26.1) | Section 8 lists every method and marks none. |
| F4 | An agent that is signed out fails `session/new` with -32000. Only Google documents this. | Stage 1: it holds for Antigravity, and was not tried for the others (26.1). Stage 4 built the other case too (26.4) | Rig asks `auth/status` first, where it is offered. |
| F5 | `agy acp` accepts `session/new` with an empty list of MCP servers, and which modes it has. | Stage 1: it holds (26.1) | The profile changes. |
| F6 | Which agents have `loadSession`, `resume`, `list` and `close`. | Stage 1: all three have all four (26.1) | Section 14 offers less for that agent. |
| F7 | Whether any of the three calls `fs/read_text_file` when it is offered. | Stage 7, by reading the installed programs: none of the three calls it (26.7) | Stage 7 is dropped, and it was. |
| F8 | The shape of the answer to `auth/status`, and of `_meta.quota`. | Stage 4: `auth/status` is as stage 1 found it, and `_meta.quota` is open until a turn is run with a vendor's agent (26.4) | The header shows less. |
| F9 | The adapters need Node.js, and which version. No page states it. | Stage 1: found (26.1) | The message about a missing program names `node` too. |
| F10 | `claude --settings FILE` accepts `hooks` and `statusLine`. The page says only that it accepts settings keys. | Stage 6: it holds (26.6) | The hooks for Claude are installed in the user's settings, with consent. |
| F11 | Codex can be given a hook for one run, and how its trust question appears then. | Stage 6: not without the trust question, so it is not used (26.6) | `agent.install_hooks` is the only way for Codex. |
| F12 | The hook's program starts in well under 100 ms on the engine's Python. | Stage 6: it holds for a file that is run by its path, and not for `-m rig.agent.hook` (26.6) | Fewer events are hooked, or the program is written with no imports at all. |
| F13 | The variables in each profile's `remove` are the ones that the agent reads. | Stage 4: the names are in the vendors' programs (26.4). Item 2 of section 21 is still to be done by hand | The list changes. |
| F14 | The sentences quoted in section 4 are on the vendors' pages as quoted. | Stage 4, on 2026-12-04: they are, and one was corrected by one word (26.4) | The rule is rewritten from the page. |
| F15 | Parsing the largest message that an agent sends takes less than the 50 ms of one turn of the loop. | Stage 2: parsing holds, and writing the message to the buffer did not, so it is written in pieces (26.2) | Large lines are parsed in a worker thread, in order. |
| F16 | How each agent's own question about trusting a folder appears over ACP: as a request, not at all, or as a refusal to start. | Stage 1: none of the three asks (26.1) | If an agent skips its question, the question of section 9.2 is the only one that a person gets. |
| F17 | `elicitation/create` has the fields that the protocol's RFD for elicitation gives: `mode`, `message`, `requestedSchema`, and an answer with `action` and `content`. The page of the protocol could not be read in stage 3. | ALG-228, on 2026-12-14, in the code of `claude-agent-acp` 0.114.0 (`askUserQuestionsToCreateRequest` in `dist/elicitation.js`): it sends these fields. Its question tool's form has one field of the kind `string` (or `array`, for several answers) for each question, named `question_N`, whose `title` is the question's short heading and whose `description` is the question. A form of one question has the question as its `message` and no `description`. Each choice is an item of `oneOf` (`anyOf` in `items`) with `const`, `title` and, where Claude gives one, `description`. Each question has a field of text after it, `question_N_custom`, titled "Other", for an answer in the user's own words. No field is `required`. | The record `acp.Elicitation` and the answer are changed to what the agent sends. |

## 23. Not in this plan

- **Evaluating Python in the running editor**, as a tool that Rig gives an
  agent. It is Rig's own idea and needs a design for its safety first: an
  evaluation has no time limit today, and a loop that never awaits cannot be
  interrupted when it arrives over RPC. The tools that read and edit buffers
  are section 28. The user decided on
  2026-12-04 that evaluation stays out, and that the order of work, when it
  is taken up, is this: a time limit and an interrupt for evaluation, then a
  question of Rig's own for every evaluation by an agent, then the tool. The
  tool is not offered in a mode that does not ask. The engine's own socket
  could evaluate code for any program that connected to it, and its only
  protection was its file mode. Since ALG-54 a connection must present a
  token first, and an agent is not given the token (ENGINE.md section 4.1).
  That section also lists what the token does not protect against.
- **Checks after a turn**, with the failures offered to the agent.
- **Subagents** shown as sessions of their own, and plans with identifiers.
- **Several agents at work in one project at once**, each in a git worktree,
  were not in this plan. Section 29 is their design (ALG-58).
- **The Codex App Server** as a second structured interface, which would add
  a reading of the plan's limit for Codex.
- **Claude Code's editor protocol** (section 15.5).
- **ACP version 2**, until it is stable.
- **Windows.** The ACP sessions need nothing that Windows lacks, but Rig on
  Windows is deferred (IMPLEMENTATION step 15), and the terminal panel does
  not exist there (TERMINAL T13).

## 24. Questions for the user

Each has the default that this document was written with.

1. **Sending a prompt.** `<return>` sends and `S-<return>` starts a new line,
   as chat programs do. Rig's other multi-line fields send with
   `C-<return>`. Default: `<return>` sends.
2. **Installing.** Rig never installs an agent or an adapter (A7), though
   Rig.app brings Claude and Codex with it. The
   alternative is a command that installs from the ACP registry after
   asking, as grammars are fetched. Default: never. The user confirmed
   the default on 2026-12-04.
3. **One process for each session** (A9). The alternative is one process for
   each agent, which uses less memory and loses every session of an agent
   when one fails. Default: one each.
4. **No copy of a conversation** (A10). The alternative is a store under the
   data directory, which would let a conversation be read with no agent
   running. Default: no copy.
5. **Nothing attached unasked** (A11). The alternative is to attach the open
   file and the selection to every prompt, as Cursor and Zed do. Default:
   nothing.
6. **Rig is free and open source.** If it is to be sold, each vendor should
   be asked in writing first, because none has answered that question in
   public and Google's forum has one "no".
7. **Claude's status line** (section 15.4) is replaced in terminal sessions
   that Rig starts. Default: on.
8. **API keys.** A user can keep a key with `keep` in a profile, and is then
   billed per token. The alternative is to refuse keys altogether. Default:
   allowed when asked for. The user confirmed the default on 2026-12-04.
9. **Keys outside a conversation**, and whether `agent.show` deserves one of
   the Super keys.
10. **Following a link in an agent's message** (10.7, M5). Decided by the
    user: "clicking on a link provided by the model should open a browser
    to that URL", and "right clicking on a URL should open a context menu
    with some options (like copy URL)". Only `http` and `https` addresses
    are opened. On 2026-12-14 (ALG-223) the user asked that a file named in
    an agent's message be a link: "literal references in model responses
    that refer to a file should be hyperlinked so that the user can click
    on the files and view them. verify the file exists to determine that
    there should be a hyperlink." The user chose the names in code and in
    the addresses of Markdown links, and not bare names in the text. A name
    is looked up in the session's directory, and an absolute name wherever it
    is. It is looked up once, when the message is drawn. A line is part of a
    name. A right click shows a menu for the file. A directory is not a
    link.

## 25. Sources

Read on 2026-12-03, through a tool that summarises pages unless marked.

- ACP version 1: `agentclientprotocol.com/protocol/v1/` (overview,
  initialization, authentication, session-setup, session-list, prompt-turn,
  content, tool-calls, agent-plan, session-modes, session-config-options,
  slash-commands, transports, extensibility, elicitation, error).
- The adapters: `github.com/agentclientprotocol/claude-agent-acp` and
  `github.com/agentclientprotocol/codex-acp`, each with its
  `docs/air-extensions.md`. The registry:
  `cdn.agentclientprotocol.com/registry/v1/latest/registry.json`.
- Antigravity: `antigravity.google/docs/cli/acp.md`,
  `antigravity.google/docs/ide/extensions/acp`,
  `antigravity.google/docs/hooks.md`, and `antigravity.google/terms`, which
  was read as the page's own text.
- Anthropic: `code.claude.com/docs/en/legal-and-compliance`,
  `code.claude.com/docs/en/hooks`, `code.claude.com/docs/en/settings`, and
  the help article 15036540 on the Agent SDK and plans.
- OpenAI: `learn.chatgpt.com/docs/hooks.md`, `learn.chatgpt.com/docs/auth`.
  OpenAI's terms of use were not read.

The vendors' terms were read again on 2026-12-04, for R8 and F14:
`code.claude.com/docs/en/legal-and-compliance`, the help article 15036540 at
`support.claude.com`, and `antigravity.google/terms`. Section 26.4 has what
was found. OpenAI's terms of use were still not read.

The vendors' pages on hooks were read on 2026-12-05, for stage 6, through a
tool that summarises pages: `code.claude.com/docs/en/hooks`,
`code.claude.com/docs/en/statusline`, `code.claude.com/docs/en/settings`,
`learn.chatgpt.com/docs/hooks.md` and `antigravity.google/docs/hooks.md`.
The help of `codex` 0.174.0 and of `agy` 1.5.24 was read on the same day,
and so were the texts that the two programs contain.

The programs that `python -m rig.tools.acpcheck` was run against, for R8:

| Date | Programs |
|---|---|
| 2026-12-04 | `claude-agent-acp` 0.114.0 with `claude` 2.1.334, `codex-acp` 2.13.0 with `codex` 0.174.0, and `agy` 1.5.24. Section 26.1 has what was found. |
| 2026-12-05 | The same three, with `--session --tools`, for F18. Section 28.12 has what was found. |

## 26. As built

### 26.1 Stage 1: the client, with no engine (ALG-47)

Sections 6, 7 and 17 are built as written, with the differences below. The
tool was run against the three vendors' agents on 2026-12-04, with the
owner's instruction. That settled F2, F3, F5, F6, F9 and F16, and F4 for
Antigravity. F7 is open until a turn can be run.

**What the three agents did.** The run was on macOS with Node.js 26.5.0.
No variable that holds an API key was in the environment, so nothing was
removed in these runs.

| Profile | The program that speaks ACP | The vendor's program | Signed in |
|---|---|---|---|
| `claude` | `@agentclientprotocol/claude-agent-acp` 0.114.0 | `claude` 2.1.334 | yes, with a subscription |
| `codex` | `@agentclientprotocol/codex-acp` 2.13.0 | `codex` 0.174.0 | yes, with a subscription |
| `antigravity` | `agy` 1.5.24 | the same program | no for the first run, and yes for the second |

| Fact | What was found |
|---|---|
| F2 | It holds, as far as ACP shows. With `CLAUDE_CODE_EXECUTABLE` set to the user's `claude`, `session/new` succeeded. `auth/status` gave the state `authenticated` and one account, whose `_meta.claudeCode.kind` is `account` and whose label is the name of the plan. The vendor's account page was not looked at, which is item 2 of section 21. |
| F3 | Claude has `claude-ai-login`, which is the subscription, and `console-login`, which is billed per token. Both are of the type `terminal`, with the arguments `--cli auth login --claudeai` and `--cli auth login --console`. Codex has `chat-gpt`, which is the subscription, and `api-key`. Both are of the type `agent`. Antigravity has `oauth-personal`, which is the Google account, `oauth-business`, `gemini-api-key` and `agent-platform`, all of the type `agent`, and `terminal-login` of the type `terminal` with the argument `--login`. |
| F4 | It holds for Antigravity: signed out, it fails `session/new` with -32000, the message "Authentication required" and no data. It was not tried for Claude and Codex, because nobody was signed out for the test. |
| F5 | It holds. Signed in, Antigravity accepts `session/new` with an empty list of MCP servers. Its modes are `default`, `accept-edits`, `auto` and `plan`, and a session starts in `default`. It has the same four as an option of the category `mode`. |
| F6 | All three have `loadSession`, `resume`, `list` and `close`. All three also advertise `fork` and `additionalDirectories`, and Claude and Codex advertise `delete`. |
| F7 | Open. With `--offer-files`, none of the three called `fs/read_text_file` during `initialize` and `session/new`. An agent reads a file during a turn, and the tool sends no prompt, so this says nothing yet. Stage 4 can run a turn by hand. Stage 7 settled it without a turn (26.7). |
| F9 | Both adapters are scripts that `node` runs. The package of `claude-agent-acp` states Node.js 22 or newer, and that of `codex-acp` states no version. Both ran with 26.5.0. `agy` is a native program and needs no Node.js. |
| F16 | None of the three asks anything over ACP in a directory that it has not seen. `session/new` succeeded there, and no agent made a request. The question of section 9.2 is therefore the only one that a person gets. |

**What else the run showed.**

- `npm install -g` put the adapters in a directory that is not on the
  `PATH` of the login shell of this machine, so the built-in profiles did
  not find them. The run gave each profile a `command` with the whole path,
  in the option. `find.program` now also looks in the directory that
  `npm prefix -g` names, so the built-in profiles find an adapter that npm
  installed wherever that directory is. npm is asked once for each
  environment, and again after `find.refresh`. The environment is part of
  what is remembered, because npm's settings may name any variable and two
  profiles may have different environments.
- Claude and Codex send both `modes` and an option of the category `mode`,
  with the same values. Claude's modes are `default`, `acceptEdits`, `plan`,
  `auto` and `bypassPermissions`. Codex's are `read-only`,
  `workspace-write`, `agent` and `agent-full-access`. The `unguarded` mode
  of each profile is among them. Antigravity has no mode that asks no
  permission, so its profile's `unguarded` is empty.
- Claude's `auto`, Codex's `agent`, which Codex calls "Auto review", and
  Antigravity's `auto` decide some permissions with no person. None is in
  `unguarded`.
  Whether a session in such a mode is marked is a question for stage 4.
  Claude started in `auto` because the user's own settings choose it: Rig
  selected nothing.
- Claude sent 71 commands, Codex 54 and Antigravity 11, in one
  `available_commands_update` just after the answer to `session/new`.
  Antigravity also sent a `usage_update` there. Many
  descriptions are several hundred characters long, so whatever lists them
  must cut them.
- Part of F8 is known early. Claude answers `auth/status` with `state` and
  `accounts`, and an account has `label`, `active`, `email`, `organization`
  and `_meta`. Codex answers `{"state": "unknown"}` before a session, and
  sends the rest later. Both agents send the notifications
  `auth/status_update` and `_auth/status_update` when the state is known.
  Stage 4 must handle the notification, and not only ask. Antigravity does
  not advertise `auth/status`.
- The answers of Codex and Antigravity to `session/new` have a field
  `models`, which the protocol does not have. Codex has an option of the
  category `collaboration_mode`, which the schema does not list. Both are
  read without an error.
- Claude advertises `_meta.claudeCode.promptQueueing`, which agrees with
  `busy: queue` in its profile, which was its value until ALG-220 made it
  `steer` (9.3). Antigravity sends its capabilities under
  both `sessionCapabilities` and `session_capabilities`.
- `agy acp` has the flag `--dangerously-skip-permissions`. Rig never passes
  it (section 7.3).
- The three `sign_in` commands exist: `claude auth login`, whose default is
  the subscription, `codex login`, and `agy acp --login`.
- The profile of Antigravity now gives Google's installer as its `install`
  text. No other field of a profile changed.

**What was not checked.**

- The removal of an API key was not seen with a vendor's agent, because the
  environment held none. The tests cover it with the scripted agent, and
  F13 is checked at stage 4.
- The records were written from the protocol's schema and not from the
  pages of section 25. The schema is `schema/v1/schema.json` of
  `github.com/agentclientprotocol/agent-client-protocol`, read as its own
  text on 2026-12-04.

**What the schema says that sections 6 and 8 did not.**

- The two compaction updates are `compaction_update` and
  `compaction_summary_chunk`.
- The schema has five kinds of update that section 6.2 does not list:
  `plan_update`, `plan_removed`, `subagent_update`, `session_message` and
  `session_message_chunk`. Each becomes `Unknown(raw)`.
- A way to sign in that has no `type` is of the type `agent`. Only the type
  `terminal` has `args` and `env`.
- The answers to `session/load` and `session/resume` do not name the
  session, so `acp.opened` is given the name for them.
- `session/set_config_option` carries `type: "boolean"` when the value is a
  truth value.
- `auth/status` is in the unstable schema. An agent advertises it as
  `agentCapabilities.auth.status`, and the answer has `state` and
  `accounts`. This is the shape that F8 asks about, from the schema and not
  yet from an agent.
- The protocol adds three errors to those of JSON-RPC: -32000 when a login
  is wanted, -32002 when a resource is not found, and -32800 when a request
  was cancelled.

**The connection.**

- A line that is not JSON ends the connection, as a line that is too long
  does. The protocol forbids an agent to write anything else to its
  standard output. The messages before the bad line are delivered first.
- `Peer` takes two more arguments, both optional: `name`, for the log, and
  `failed`, which is called when a handler raises an exception.
- A notification's handler is called before `received` returns, so updates
  are handled in the order in which they arrive. A handler that is a
  coroutine function runs as a task.
- A request that Rig stops waiting for is forgotten, and its late answer is
  dropped. Rig does not send `$/cancel_request` for it.
- An update of a known kind that lacks a field which it must have becomes
  `Unknown(raw)` too, so that one bad update does not end a conversation.
  That includes an update that replaces a whole list and does not carry the
  list: a missing list of commands does not take the commands away.

**Profiles, and finding a program.**

- A profile has `needs_version` beside `needs`, and `keep` beside `remove`.
  `{needs}` in a value of `env` is replaced by the path of the program of
  `needs`. That is how `CLAUDE_CODE_EXECUTABLE` and `CODEX_PATH` are given.
- In the option, `command`, `sign_in`, `remove`, `keep` and `unguarded` are
  lists of strings. A field that no profile has is an error, so that a
  misspelt field is reported. An entry that is not right changes nothing,
  and the other entries are still used.
- The option `agents` is not registered yet. `rig/std/agent.py` will
  register it in stage 2, with the other options. Until then the tool reads
  `[options.agents]` from the user's settings file itself, and never from a
  project's.
- The shell is asked to print its `PATH` between two marks, because a login
  shell may print a greeting first.
- `find.launch(profile)` joins the four functions of section 7.2. It gives
  the command line, the whole environment, the variables that were removed,
  and a sentence if a program is missing or too old. A version that cannot
  be read stops nothing. The profile's own variables are set before a
  program is looked for, so a `PATH` in a profile's `env` is the one that is
  searched.
- `find.environment`, `find.version` and `find.launch` run a program and
  wait for it for as long as 5 seconds. Stage 2 must call them from a worker
  thread.

**The transport.**

- `framing` is one argument: a module, or anything else, that has `encode`,
  `Decoder` and `FramingError`. `rig.lsp.framing` and `rig.agent.lines` both
  do.
- With `environment`, the variables of `env` are laid over it.
- The default framing is imported when a transport is made, and not when
  the module is imported. `rig.lsp` imports its client, which imports the
  transport, so the transport must not need `rig.lsp` to be imported.
- The tasks of a transport are owned by `rig.transport`. They were owned by
  `rig.lsp.transport`, which now only gives the old names.

**The tool.**

- With no name, the tool lists the profiles, and says for each where its
  programs are and which versions they have.
- The tool starts the agent with the same `Transport` that a session will
  use. A small object stands in for the editor, of which `Transport` asks
  three things.
- The tool answers `session/request_permission` with `cancelled` and
  `elicitation/create` with `cancel`, and prints every request that the
  agent makes. That is how a question about trusting a folder shows (F16),
  and nothing is accepted for the user (R7).
- The tool calls `auth/status` when the agent advertises it, and
  `session/close` when the agent has it. `--raw` prints every message that
  the agent sent. `--cwd`, `--limit` and `--wait` set the directory, the
  seconds allowed for each answer, and the seconds in which the first
  updates are collected.
- The tool counts the notifications that are not `session/update`, which
  are extensions, and cuts a command's description to one line.
- With `--offer-files` the tool gives only a regular file of the session's
  directory, at most 1 MiB of it, and reads it in a worker thread.

**The scripted agent.** `tests/acpkit.py` has the scripts `plain`, `bare`,
`newer`, `login`, `garbage`, `silent`, `crash` and `asks`. With `--record
FILE` it appends every message that it receives to a file, so that a test
can read what the client sent.

### 26.2 Stage 2: a conversation with the scripted agent (ALG-48)

Sections 9 and 10.1 to 10.5 are built as far as the stage goes, with the
differences below. Every test uses the scripted agent. No vendor's agent was
run in this stage.

**What the stage settled.**

| Fact or question | What was found |
|---|---|
| F1 | The keyboard held and the drawing did not. Electron gave the cell the keyboard, and a prompt of two lines was typed and sent. It drew the cell one line high and 12 characters wide, and showed only the line with the cursor: a frontend learns how many lines a prompt may have from `minibuffer_show`, which is not sent for an embedded minibuffer. The repair is small, so the cell stays the default. The line that holds an embedded multi-line minibuffer now carries `"lines": [fewest, most]`, and `view.ts` draws such a field that many lines high and as wide as its line. The smoke check `agent.input_cell` covers it. The placeholder of an embedded minibuffer is still not drawn. |
| F15 | Parsing holds: reading a message of 4 MB took 6 to 8 ms on the loop. Writing that message to the buffer did not hold: it took 216 ms, because a buffer looks at every line that it is given to find where a fence of code begins. The session therefore puts at most 100,000 characters in the buffer in one write, and the rest 30 ms later. The longest step of a session was then 10 ms for 4 MB. No worker thread was needed. |
| Section 20.1, measure 2 | It holds. `python -m rig.tools.bench --keys 2000 --check --agent "python tests/acpkit.py plain"` passed on macOS. With the scripted agent streaming about 6,000 characters a second into the window beside the file, the 99th percentile of a key was 1.3 ms against the limit of 5 ms, and 0.8 ms in the same run without an agent. The longest step of the session was 0.14 ms against the limit of 50 ms. The other runs gave the same times as on `main`. |
| Section 24, question 1 | `<return>` sends, as the default says. The owner has not confirmed it. |
| Section 24, question 9 | No key outside a conversation is bound, and `agent.show` has no key. The owner decides. |

**The session.**

- The task of a session is `agent NAME`, the tasks of its process are
  `agent NAME process` and `agent NAME process log`, and a turn runs as
  `agent NAME turn`. NAME is the session's label, which is the profile's
  name, with a number for a second conversation with the same agent:
  `claude<2>`. The number is counted over all projects, because the name of
  a buffer must be the only one in the editor.
- A program that is missing or too old leaves the state `failed` before any
  process is started, and the conversation shows the profile's `install` text.
- `initialize` and `session/new` have no time limit. An adapter that `npx`
  fetches may take a minute, and `agent.close` stops a session that is still
  starting.
- A prompt that is sent while a turn runs is refused with a message, and
  stays in the input cell. The `busy` field of a profile is used from
  stage 5.
- When the process exits by itself, the conversation shows the exit status
  or the signal, and the last 8 lines of the log. A tool call that had not
  finished is marked as cancelled.
- Closing sends `session/cancel` if a turn runs and answers the waiting
  requests, calls `session/close` and waits 2 seconds for its answer,
  closes the agent's input and waits 2 seconds, sends SIGTERM and waits
  2 seconds, and then kills the process group. `Transport` gained
  `terminate` for this.
- `agent.close` kills the conversation's buffer, so the session and its
  conversation end together. The conversation of a session that failed stays,
  to be read, until it is closed.
- The name of a conversation's buffer begins with `*`, so
  `ed.workspaces.of` counts it among the editor's own buffers and not among
  a project's. The session holds its project, as a terminal does, and a
  project that is removed takes its conversations with it.
- `agent_session_started` runs with the session when `session/new` has
  succeeded. It does not run for an agent that wants a login.
  `agent_turn_ended` runs with the session and the stop reason of the
  protocol, which is the empty string when the turn ended with an error or
  with the death of the process.
- The files of the project are not compared with the disk when a turn ends.
  That belongs to section 12.3, which stage 5 builds.
- `Session.slowest` holds the longest time that a step of the session took
  on the loop, for each kind of step: `read`, `message` and `write`.

**The conversation.**

- An entry is a header, a message of the user, a message of the agent, a
  tool call or a note. A note is a line that is neither side's words: why a
  turn stopped, that a login is wanted, that the process has gone.
- An entry has no marker. The session keeps the length of each entry that
  the buffer holds, and counts from the end of the buffer to find where an
  entry begins, because an entry that changes is nearly always among the
  last. Only the session writes to the buffer, so the lengths stay right.
- A write replaces only the part of an entry that differs from what the
  buffer holds. Text that arrives at the end of a long message is written as
  an addition.
- The text of an entry depends on the entry and on the kind of the entry
  before it, and on nothing else. A message has a blank line above it, and
  tool calls that follow one another have none between them.
- A conversation that grows beyond `process_output_limit` loses its oldest
  entries, as the output of a program does. The header and the last entry
  stay.
- A view follows the text when the last line of the buffer was in its
  viewport before the write. A frontend that has not sent a viewport is
  judged by its cursor, as `rig.proc.append_output` judges. Writes may
  come faster than a frontend draws them, so that its viewport is of text
  some writes old: a view follows too when its frontend said that the last
  line of its own text was in view (`at_end` of `view.viewport`), and when
  it has not answered since a write took it to the end. Only a viewport that
  is not at its end, as when the user scrolls back, stops it following.
- The faces are `keyword`, `heading`, `dim` and `warning`, which every theme
  has. Stage 3 adds the faces of section 17.
- The modeline shows the state after the mode's name, unless the state is
  `idle`.
- `q` is `quit_window`, as in `SpecialMode`: the window shows the buffer
  that it showed before, and is not removed.
- The header is one line, the agent's title and the project's directory,
  and a second line that names the variables which were not passed on.
  Modes and models are in it from stage 3.

**The input cell.**

- `Minibuffer` takes `mode`. The cell's mode is `agent-input`, which is
  derived from the mode of a multi-line minibuffer.
- `rig.history.in_memory(editor)` gives the set of the names of the
  histories that are not written. `Histories.take` passes over them. The
  set is in `ed.kept`, so it is still there after `rig/history.py` is
  evaluated again.
- A cell belongs to the frame that made the conversation. `Frame.switch`
  closed every minibuffer of the frame, as it must close a prompt. It now
  leaves an embedded minibuffer open, and the cell is put away and brought
  back with its window. When the frame itself has gone, `agent.show` and
  `agent.prompt` make a new cell with the text of the old one.
- No capability says that a frontend draws an embedded minibuffer. A frame
  that draws the workbench is taken to, which holds for Electron and not for
  the terminal frontend.
- In the prompt area the prompt is one line and `<return>` sends it. Many
  terminals cannot tell `C-<return>` from `<return>`, so a multi-line prompt
  there could not be sent.
- `agent.send` in the cell does nothing when the cell is empty.

**Permission requests.**

- A request is asked at once only when the keyboard is in the conversation
  or in its input cell, the cell is empty, and no prompt is open. A key
  that was meant as text is then not taken as an answer. Otherwise a message
  says that the agent waits.
- `agent.answer` is built in this stage. It asks about the oldest request,
  and it is the way back to a question that `C-g` left waiting.
- The keys are `a`, `A`, `r` and `R` for the first option of each kind, and
  the digit of its place for any other option. A key that is no answer asks
  again.
- A request that arrives before the session has started, as the script
  `asks` sends one, is asked in the same way.
- A frame shows one question at a time. Several requests may wait at once,
  because tools run in parallel, and the next key goes to whoever waited
  for a key first. The requests of a session are therefore asked one after
  another, oldest first, and a question is not asked while something else
  waits for a key in that frame.

**Commands and options.**

- The commands are `agent.new`, `agent.show`, `agent.send`, `agent.prompt`,
  `agent.cancel`, `agent.answer`, `agent.close`, `agent.log` and
  `agent.list`. `agent.list` shows the buffer `*agents*`.
- The options are `agents`, `agent_default` and `agent_input`. A value of
  `agents` that does not make profiles is refused when it is set.
- The question about a project keeps a yes in `trusted-agents.json` in the
  data directory, by root and by the profile's name. A no is not kept, so
  the question is asked again.
- A frame that shows no project has no directory for an agent, and
  `agent.new` says so.

**The benchmark.** `python -m rig.tools.bench --agent "COMMAND"` starts the
agent that COMMAND runs, sends it `stream 3600`, and types while the text
arrives in the window beside the file. With `--check` the run fails if the
typing is over its limit, if a step of the session held the loop for more
than 50 ms, or if the agent was not streaming.

**The scripted agent.** A prompt plays the turn that its first word names:
`say`, `tool`, `ask`, `asktwo`, `wait`, `die`, `refuse`, `fail`, `stream`
and `big`.
Any other prompt is said back.

**The protocol and the frontend.** Section 18 expected no change. There is
one: the inline object of an embedded multi-line minibuffer has the key
`lines` (ENGINE 4.3). A frontend that does not know the key draws the field
as it did before. The smoke test has two checks, `agent.input_cell` and
`agent.input_cell_goes`, which start the scripted agent, type a prompt of
two lines in the cell, send it, and look at the reply. Stage 3 adds the
checks that section 18 names.

### 26.3 Stage 3: everything that an agent sends (ALG-49)

Sections 10.2, 10.5, 10.6, 11 and 13 are built, with the differences below.
Every test uses the scripted agent. No vendor's agent was run in this stage.

**Permission requests.**

- The options of a request are drawn on a line under its tool call, and the
  status of the tool call is "needs you" in the face `agent-asking`. The
  first option of each kind has its key before its name. Any other option
  has its name alone, and is chosen with a click or with `<return>`.
- A request is no longer asked in the prompt area when it arrives. Stage 2
  asked there when the keyboard was in the conversation, and a key that was
  meant as text could then be taken as an answer.
- `a`, `A`, `r` and `R` in the conversation run `agent.allow`,
  `agent.allow_always`, `agent.reject` and `agent.reject_always`. `C-c C-a`
  and `C-c C-r` in the input cell run the first and the third. Each answers
  the oldest request that waits. When the request has no option of that
  kind, the command names the options that the agent offers and answers
  nothing.
- A click on an option answers the request that is drawn under that tool
  call, so the second of two requests can be answered before the first.
- `agent.answer` still asks in the prompt area, with a letter for the first
  option of each kind and a digit for any other. It works from any buffer.
- When the frame that was used last shows the conversation, a message says
  what the agent asks. When it does not, the message is "TITLE needs you
  (PROJECT)" and the bell is rung, unless `agent_notify` is off. TITLE is the
  session's title if the agent gave one, and otherwise the agent's name.
  Since `doc/SUPERVISION.md`, section 7, the bell is rung once a minute at
  the most, unless `agent_notify_when` is `at_once`.
- The hook `agent_permission_requested` runs with the session and the
  request. What a function of the hook returns is not used.
- Nothing in the session answers a request. The answer is set by a command,
  by a click, by cancelling the turn, or by the end of the session.

**The bell.** The engine had no bell before this stage, although ENGINE 4.3
lists the event. `Frame.bell()` now sends `["bell"]` with the next redraw.
Electron flashes the status bar and plays the system's sound, and the
terminal frontend writes the terminal's bell character. The smoke test counts
the bells and makes no sound.

**Comparisons and tool calls.**

- The counts of a `diff` are the lines that the new text adds and the lines
  that it removes, as `+3 -1` after the title. The lines that both texts
  begin with and end with are set aside first. If what is left has more
  than 500,000 pairs of lines, one from each text, the lines are counted and
  not compared, because a comparison of that size would hold the loop. A
  line then counts as kept as often as both texts have it.
- `agent.diff` makes the buffers `*NAME: before*` and `*NAME: after*`. When
  the comparison is closed, its window shows the conversation again, and
  the input cell has the keyboard if that window had it. A comparison that
  ends because the user showed another buffer in one of its windows leaves
  that buffer and the keyboard where they are. `rig.diff.Diff` gained
  `on_end` for this, which is told whether the diff was closed.
- `agent.open` is the command of `<return>` in a conversation. On an option
  it answers, on the line that counts the hidden output it shows all of the
  output in `*agent output: NAME*`, and on a tool call it opens the file of
  the first location at its line. Anywhere else it moves to the input cell.
  The file opens in a window that does not show the conversation, when the
  frame has one.
- A click in a conversation runs `agent.click`, which puts the cursor there
  and follows a link if one is there. A click on a tool call's line opens
  nothing: only `<return>` does.
- A line of output that is longer than 200 characters is cut.

**The plan, thoughts, notices and compaction.**

- The plan is one entry whose place is always the last. An entry that is
  added later is written above it. A plan with no entries is not drawn.
- A thought is the one line "Thinking", in the face `agent-thought`. With
  `agent_show_thoughts` on, the reasoning is under that line. Setting
  `agent_show_thoughts` or `agent_tool_output_lines` draws every
  conversation again.
- A notice is one line, its title and its description, and a message of the
  same severity that begins with the agent's name.
- A compaction is one line that changes: "Compacting the context", then
  "Context compacted" or "Context not compacted: WHY".

**Modes, options and the header.**

- The header's first line is the agent's name, the session's title if it
  has one, the directory, the mode, the model, and "no approvals" for a mode
  that is in the profile's `unguarded` list. That line is then in the face
  `agent-unguarded`.
- `agent.mode` takes the mode from the option of the category `mode` when
  the agent has one, and otherwise from `modes`. `agent.model` needs the
  option of the category `model`. `agent.set` asks for an option and then
  for a value, and a boolean option is `on` or `off`. `agent.set` asks the
  question of section 11.3 too, when the option is the one that holds the
  modes and the value is an unguarded mode.
- Each of the three commands takes its choice as an argument too, by
  identifier or by name, so that a key or a script can make it.
- A title from the agent replaces the title of the window's tab. When the
  agent takes the title away, the tab has its first title again.

**The completer.** A candidate may now stand for a part of the input:
its `value` is a `rig.completion.Part`, and accepting it replaces that part
and leaves the rest. The completer of a prompt uses this for a file after an
`@`, so the list shows `@rig/git.py` and not the whole prompt. In the input
cell `<tab>` accepts a candidate, and the arrow keys, `C-n` and `C-p` choose
one. With no candidates those keys move by a line: `minibuffer.next` and
`minibuffer.previous` do that in a field of several lines. At most 50 files
are offered at once. `<return>` on a highlighted candidate takes it in the
input cell and sends nothing, and in the prompt area it answers with the
prompt in which that word is replaced. A candidate for a word is used only
while the cursor is where it was when the candidate was found. If the
cursor has moved, `<tab>` looks for the candidates of the word that it is
now at.

**Usage and the status bar.**

- The right of the status bar has "Cost $0.42" when the agent sends a
  cost, with the tooltip "Cost, as the agent reports it". A cost in another
  currency is shown with the currency's code. The context is not there
  (doc/CONSISTENCY.md, stage 1).
- The left of the status bar has `◆ NAME: STATE` for each session of the
  frame's project that is not idle and has not ended. NAME is the session's
  label, such as `claude<2>`. A session in an unguarded mode also says "no
  approvals", in the face `agent-unguarded`.
- The sessions' items come before the tasks, and the left of the status bar
  never has more than five items.
- An item of the status bar may now carry `args`, which the engine passes
  to the item's command, and `face`. The frontend still sends only the side
  and the place of the item that was clicked.

**Forms.** `elicitation/create` in the form mode asks each field in the
prompt area of the frame that was used last. The first question begins with
the form's message. A field with choices is completed by the names of its
choices, a boolean field takes yes or no, and a field of several values
takes them with commas between them. An answer that is not a value of the
field is asked again. `C-g` answers the form with `cancel`. Cancelling the
turn, the end of the turn and the end of the session take the question away
and answer the form with `cancel`, as they answer a permission request. A
request in the
`url` mode is refused with the error -32602, because that mode is not
offered. The shape of the request is taken from the protocol's RFD for
elicitation, since the page of the protocol could not be read: fact F17
below.

**Forms, since ALG-228.** Until then the prompt showed only each field's
short title, and the questions themselves were lost: a form of several
questions from `claude-agent-acp` carries each question in its field's
description. Now:

- A form is an entry of the conversation, after the agent's words. It has
  the form's message, then each question: "1 of 3" when there are
  several, the question's title in the face `agent-agent`, the question's
  whole text, and its choices, each with what the agent says of it in the
  face `dim`. The question that is asked now says "needs you" in the face
  `agent-asking`, the words of a permission request.
- A question's text is its field's description. The one question of a
  form has the form's message for its text when its field has none, and
  the message is then not said twice.
- A field of text whose name is a question's name and `_custom`, after a
  question with choices, is where that question is answered in the user's
  own words (`acp.questions`). It is no question of its own: the question
  offers "Your own words" after its choices, and an answer that names no
  choice goes into that field. For several answers, the ones that name no
  choice go into it, with commas between them.
- The prompt has the question's text, on one line that wraps, then the
  question's title, which question of how many it is, and what it takes:
  "Which window should the ring show?  Window (1 of 3, may be empty): ".
  The prompt is where the user looks while answering, and it covers part
  of the conversation, so it says the question even while the conversation
  is on screen: the owner found the question missing there on 2026-12-14.
  Each choice has what the agent says of it beside it in the completion.
  A question of several answers is completed too: the choices are offered
  for the answer after the last comma, but for those already given.
  `<return>` or `<tab>` on a highlighted choice puts it in with a comma
  after it, and the prompt stays open for the next (`Part.more` of
  `rig.completion`). `<return>` with no choice highlighted sends the
  answer, and the prompt says so: "several: <return> adds one, <return>
  again sends". Until 2026-12-14 such a question offered no choices in the
  prompt, and then `<return>` on a choice sent it alone: the owner could
  choose only one.
- The prompt is drawn just above the input cell of the conversation, as
  wide as it, where the frame shows that cell and there is room above it
  (the `anchor` of `minibuffer_show`, ENGINE 4.3). The question is then
  where the user was looking to type, and the conversation's own copy of
  the questions is above it. The owner asked for this on 2026-12-14.
  Elsewhere the prompt is where a prompt goes.
- The prompt's label and its choices are in the system's font, as the
  chrome is (INTERFACE T1), so that a question reads as prose. What is
  typed is in face 0.
  When the frame of the prompt does not show the conversation, the prompt
  begins with the session's title, and the form's message stands for a
  question that has no text of its own.
- `<left>` at the start of what is typed and `<right>` at its end go to
  the question before and after, and the prompt says so while there are
  several. Elsewhere the arrows move the cursor, as in any prompt; the
  owner asked for the arrows on 2026-12-14. `<prior>` and `<next>`
  (`M-<up>` and `M-<down>`) go there from anywhere in what is typed. What
  was typed for a question is kept, and is in the prompt when the question
  is asked again, so that an answer can be changed before the form is
  sent; the conversation shows the question that is asked now. A question
  that must be answered may be passed so. `<return>` on the last question
  sends the form, unless such a question still has no answer: that one is
  asked again, with a message. The owner asked for this on 2026-12-14.
  The keys are the minibuffer's own (`minibuffer.left`,
  `minibuffer.right`, `minibuffer.step_back` and `minibuffer.step_forward`),
  for any series of prompts that is read with `steps`
  (`rig.minibuffer.Step`). In a prompt that is not one of a series
  they say so and do nothing.
- The questions stay in the conversation when the form is answered, which
  the owner decided on 2026-12-14. Each answer is under its question, on
  the ground of the user's words. A form that is left or taken away says
  "cancelled" at the question that was asked.
- The owner decided on 2026-12-14 that the form is shown in the
  conversation and answered in the prompt area, rather than answered by a
  click in the conversation.

**The faces.** Each of the seven faces is, in `base`, the same as a face
that every theme already defines: `agent-user` is `keyword`, `agent-agent`
is `heading`, `agent-thought` is `comment`, `agent-tool` is `dim`,
`agent-asking` and `agent-notice` are `warning`, and `agent-unguarded` is
`error`. The first attempt gave them colours of their own from the palette
of `base`. The check of the shipped themes then found one or more of them
under the contrast floor in about ten themes that define none of them. As
the same as an existing face, each shows what the theme's author chose. The
30 themes whose own `dim`, `comment`, `warning`, `keyword`, `heading` or
`error` is already a listed exception now list the agent face too, in
`tests/data/theme_contrast.toml`. `agent-unguarded` is also one of the
faces that a frontend is sent, for the item of the status bar.

**The outline.** A turn is a symbol of the kind `heading`, named by the
first line of its prompt. A tool call is a `function` inside its turn, named
by its kind and its title. The plan is a `section`.

**The menu.** Tools/Agents has New Conversation, Show Conversation and
Cancel.

**The scripted agent.** It gained the turns `askdiff`, `plan`, `think`,
`notice`, `output`, `usage`, `title` and `form`, the script `options` for an
agent whose modes are an option, and answers to `session/set_mode` and
`session/set_config_option`.

**The protocol and the frontend.** Section 18 expected no change. There are
three small ones: the event `bell` is now sent, an item of the status bar
may have `face`, and `agent-unguarded` is among `ui_faces`. The smoke test
gained `agent.beside_the_file`, `agent.reply_is_drawn`,
`agent.request_answered_by_a_click` and `agent.status_item_comes_and_goes`.

**Not built, or not verified.**

- F17: the fields of `elicitation/create` have not been checked against a
  vendor's agent. No vendor's agent is known to send a form yet. (ALG-228
  checked them against `claude-agent-acp`, which sends a form for Claude's
  questions: see F17 in the table of facts.)
- An option of a form that is a list of several values is typed and not
  chosen from a list.
- The placeholder of the input cell is still not drawn.

### 26.4 Stage 4: the three vendors (ALG-50)

Sections 7.2 and 8 are built, with the differences below. Every automated
test uses the scripted agent. No vendor's agent was started in this stage:
the checks of section 21 need an account, and are still to be done by the
owner.

**Not done: the checks by hand.** Items 1 to 5 of section 21 have not been
done for any vendor. Until they are, the requirement is built and is not
shown to be met: no turn has been run on a subscription from a window of
Rig. Item 2 is also what settles F13, and a turn is what shows the shape of
`_meta.quota` (F8).

**The profiles.** A profile gained four fields, which section 7.1 now lists.

- `needs_install`. A session whose `claude` was missing showed the command
  that installs the adapter. The command that is shown is now the one for
  the program that is missing, or for the program that is too old. A profile
  that does not say how the vendor's program is installed shows no command
  for it.
- `sign_out`, `per_token` and `providers`, which signing out and the lines
  about billing use.
- No other field of a built-in profile changed. `remove` is as it was.

**F13, as far as it can be checked without a turn.** The names of the
variables were looked for in the vendors' programs, with `strings`, on
2026-12-04: `claude` 2.1.334, `codex` 0.174.0 and `agy` 1.5.24.

| Profile | In the program | Not in the program |
|---|---|---|
| `claude` | `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, and the three variables of `providers` | |
| `codex` | `OPENAI_API_KEY`, `CODEX_API_KEY` | |
| `antigravity` | `GEMINI_API_KEY`, `GOOGLE_API_KEY`, and the two variables of `providers` | `GOOGLE_AI_API_KEY`, which stays in `remove` because removing it costs nothing |

`codex` also names `CODEX_ACCESS_TOKEN`. It is not in `remove`: it holds a
login and not an API key, and Rig does not know how a session that uses it
is billed. That a name is in a program does not show that the adapter passes
the variable on, or that a session without it is billed to the plan. Item 2
of section 21 shows that.

**Signing in.**

- `agent.login` works in a session that is `signed_out`. It also works in
  one that is `failed`, with the ways that a terminal runs, because an agent
  that is signed out may stop and not answer (F4 is not checked for Claude
  and Codex).
- The order of the ways is: the agent's ways of the type `terminal`, its
  ways of the type `agent`, the profile's `sign_in` command, and last the
  ways that are billed per token. Section 8 has the `sign_in` command last.
  It is before the ways that are billed per token, so that every way that
  uses a plan is above every way that does not. The question keeps this
  order as it is typed in, where another question puts the shortest
  candidate first.
- A way is billed per token when the profile's `per_token` has its
  identifier, or when its identifier or its name has the words "API key".
  The second rule is for an agent that has no built-in profile.
- With one way that uses a plan and no other, `agent.login` does not ask.
- A way that a terminal runs is given the environment that the agent is
  given, with the method's `env` over it: the `PATH` of the login shell, and
  no API key. `open_terminal` takes `environment` for that, which is a whole
  environment, as `Transport` does. The program of the `sign_in` command is
  the copy that was found for the session.
- When the program exits with status 0, `Session.restart` stops the agent's
  process and starts another, with a new session of the protocol. The
  conversation keeps what it shows. It is not `agent.restart` of section
  10.5, which continues a session and belongs to stage 5.
- With another status, or when the tab is closed, the conversation says so
  and the session stays as it was. The tab of a sign-in that failed stays
  open, as the tab of any program that failed does.
- A way of the type `agent` runs as a task, because the agent may wait for a
  browser for as long as the person takes. After `authenticate`, the same
  process is asked `session/new` again. No other sign-in can be started
  until that has been answered.
- F4, the other case: an agent that answers `auth/status` with
  `unauthenticated` and then refuses `session/new` with another error than
  -32000 is `signed_out` too.
- The conversation lists the ways when a login is wanted, each on a line.

**Signing out.** `agent.logout` calls `logout` when the agent advertises
it, and the session is then `signed_out`. The mode, the options, the
commands and the usage of the session that went with the login are
forgotten, so that the session that the next sign-in opens says its own.
Otherwise a message names the
profile's `sign_out` command. Rig does not run it. `agy` 1.5.24 has no
command that signs out, so for Antigravity the message says that its own
program signs out.

**The lines about billing.** They are the header's lines after the first.

- "Not passed to Claude: ANTHROPIC_API_KEY" is as stage 2 built it.
- "Passed to Claude: ANTHROPIC_API_KEY" is new. It is shown when the
  profile's `keep` names a variable that is set. It says what was done, and
  not how the session is billed, which Rig does not know.
- The last line has what the agent says of its login and then, for a
  conversation that has no input cell, the plan's limit: "Signed in: LABEL
  · Plan: not reported". A conversation with an input cell leaves the plan
  to the cell's ring, and the mode and the model to its row, and its
  header then says only what does not change in a turn: the agent, the
  session's title, the directory and the sign-in (doc/CONSISTENCY.md,
  stage 1). A line with nothing left to say is left out. The label is the
  one that the agent gives for the one account that is in use, or for the
  only account that there is. In any other case no label is shown: an
  account that is not in use is never named. An agent that says nothing of
  its login has "Plan: not reported" alone, where the header says the plan.
- "Billed through Bedrock" takes the place of the plan's limit when a
  variable of `providers` is set to anything but nothing, `0`, `false`, `no`
  or `off`.
- Of an account, only the label and whether it is in use are kept. The
  address and the organisation that Claude's agent sends are dropped when
  the answer is read.
- The notifications `auth/status_update` and `_auth/status_update` change
  the lines as the answer to `auth/status` does. Codex says `unknown` before
  a session, and sends the rest in a notification.
- F8: `_meta.quota` is not read. Its shape is not known, and no page of
  section 25 gives it.

**`open_terminal`** takes `on_exit`, which is called with the exit status,
also when the tab was closed first: the status is then the signal's number,
negative. It also takes `environment`, as above. `rig.terminal.term.Terminal`
takes `environment` too.

**`agent.refresh`** forgets the `PATH` of the login shell and the directory
of npm's programs, looks for every profile's programs again in a worker
thread, and says in one message which agents are ready and what is missing.
A session that has failed is not started again: `agent.new` starts another.

**F14: the vendors' pages, read again on 2026-12-04.** A tool fetched the
three pages and gave their text, and the quoted sentences were looked for in
it.

- Anthropic's page of legal and compliance has the three sentences of R1,
  R2 and R6 as they are quoted. It has no date.
- The help article 15036540 is dated 30 October 2026. Its sentence is "still
  draw from your subscription limits", and section 4 quoted it without
  "your". It also says "We've paused the previously-announced changes to
  Claude Agent SDK usage."
- Google's terms have the three sentences of R1, R2 and R3 as they are
  quoted, in item 6. The example is written "agent client protocol", in
  small letters. The page has no date.
- Anthropic's page also has two sentences that section 4 does not quote, and
  the owner should read them: "Anthropic does not permit third-party
  developers to offer Claude.ai login into their own applications, or to
  route requests through Free, Pro, Max, or Ultra plan credentials on behalf
  of their users", and "Developers building products or services that
  interact with Claude's capabilities, including those using the Agent SDK,
  should use API key authentication through Claude Console or a supported
  cloud provider." Rig offers no login of its own: the vendor's program
  signs in, in a terminal, and keeps the login (R1, R2). The adapter is
  built on the Agent SDK, which is the first of the three risks of section 4.
  Whether that is enough is for the owner to judge, and no rule was
  rewritten.

**The scripted agent.** `tests/acpkit.py` gained the script `signin`. It is
signed in while the file that `ACPKIT_STATE` names is there. `acpkit signin
--login` makes the file and exits, as a vendor's sign-in in a terminal does,
`authenticate` makes it too, and `logout` removes it. It answers
`auth/status` with an account as Claude's agent describes one.

**Not built, or not verified.**

- Items 1 to 5 of section 21, for each vendor, as said above.
- Whether a session in a mode that decides some permissions with no person,
  such as Claude's `auto`, is marked. Stage 1 left the question to this
  stage, the ticket does not ask for it, and it is still open.
- Tools/Agents in the menu has no item for signing in or out.
- OpenAI's terms of use have still not been read.

### 26.5 Stage 5: working with the editor (ALG-51)

Sections 9.3, 12 and 14 are built, with the differences below. Every
automated test uses the scripted agent. No vendor's agent was started in
this stage.

The checks by hand are **not done**. Item 6 of section 21 has not been done
for any vendor, and neither has item 3. The measure of section 20.1, a
ticket that is worked from start to merge once with each vendor, comes after
the merge and is the owner's. The two defaults that the ticket lists as
unconfirmed are built as sections 12.1 and 14 have them: nothing is attached
unasked (A11), and no copy of a conversation is kept (A10).

The content blocks of **a prompt** are made by `rig/agent/context.py`, from
the text, the selections that were kept, and which files exist.

- A token is an `@` at the start of a word, and the rest of the word. A
  token that names a file becomes a `resource_link` block in the place where
  it was. The words before it and after it are `text` blocks, and a piece
  that is only white space is left out.
- A name is read from the project's root, or is absolute. A full stop or a
  comma after a token is not part of the name, for a file and for a
  selection. A token that names no file stays in the words, so an address
  such as `a@b.example` is sent as typed.
- A name with white space in it is written between double quotes, as in
  `@"my notes.txt"`. Both commands and the completer of the input cell write
  it so.
- `Prompt.references` reads the tokens, and the content blocks, the
  previews over the input cell (section 31.5) and the face of a reference in
  the cell (section 10.4) are all made from what it finds.
- `agent.add_selection` puts a token such as `@rig/git.py:10-20` in the
  input cell, and the session keeps the text under that token. The text is
  sent if the token is still in the prompt. A token of that form that was
  typed, with nothing kept under it, stays in the words.
- The address of a selection is `file:///…/rig/git.py#L10-L20`. A buffer
  with no file has the address `buffer:NAME`.
- For an agent without `embeddedContext`, the block is text: a line such as
  "rig/git.py, lines 10 to 20:", and the text in a fence that is longer than
  any fence inside it.
- What `agent_context` attaches comes after the words. A file that the
  prompt already names is linked once. The conversation shows the line
  "Attached: …" under the prompt, which section 12.1 now says.
- "The window that was last used" is the window of the frame that last had
  the keyboard among those that show no conversation. The hook
  `window_changed` keeps it. Before any window was changed to, it is the
  first window that shows no conversation.
- Both commands give the keyboard to the input cell. Where there is no
  input cell, the token goes to `Session.draft`, and the prompt area starts
  with that text when `agent.prompt` asks.

The question about **unsaved buffers** is asked when a prompt is submitted,
and so before a prompt is queued.

- The buffers that count are the listed buffers of the session's project
  that visit a file and are modified.
- Any answer that is not `s` or `i` sends nothing, and the prompt stays in
  the input cell.
- `save` runs the hook `about_to_save` and saves each buffer. A buffer whose
  file changed on disk since it was read is not saved, and the prompt is
  then not sent: a save would write over what another program wrote. The
  file is looked at before the hook and again after it, because a formatter
  may wait for a language server.
- A prompt that was typed in the prompt area stays in `Session.draft` until
  it has been sent or queued. The prompt area starts with it again if the
  question was left or a save failed.
- The project's settings file is read for `agent_unsaved` as it is for
  `agent_default`, because a conversation is no file of the project.

The session calls `rig.filetree.changed` for **the files that an agent
changes**, which looks at the disk and brings the file tree, the git panel
and the marks in the gutter up to date.

- It is called when a tool call of the kind `edit`, `delete`, `move` or
  `execute` becomes `completed` or `failed`, and when a turn ends. It is not
  called for a tool call that was cancelled, or for one that an agent sends
  again while a session is loaded.
- The collision is looked for when the tool call ends, among the files that
  its `locations` and its `diff` content name. A file collides when its
  buffer is modified and `Buffer.changed_on_disk` is true.
- The line is "differs from your unsaved text: NAME", with the name as the
  tool call has it, so that a tool call that changed two files has two lines
  that can be told apart. `<return>` on the line or a click opens the
  comparison of `diff.with_file`: the file on disk at the left of the
  buffer. `rig.std.diff.with_file` was taken out of that command for this.
- A tool call of the kind `execute` names no file, so it has no line. The
  warning of `rig/disk.py` is still shown for the buffer.
- `agent_follow` shows the first place of a tool call when the tool call
  first names one, and again if it names another. The window is the one that
  was last used in the session's frame, and only while that frame shows the
  session's project. The keyboard stays where it is.
- A file that is shown while an agent's tool is writing it may be read half
  written. The look at the disk when the tool call ends reads it again, and
  the cursor may then be at another line than the tool call's. The scripted
  agent replaces a file whole, so the tests do not depend on this.

**Queued prompts** are drawn in the entry that holds the plan, after the
plan. An entry is only ever added at the end of a conversation, and what a
turn still says must go above a prompt that waits.

- Several prompts can be queued. `agent.unqueue` takes back the one that the
  cursor is on in the conversation, or else the one that was queued last,
  and puts it in front of what is typed in the input cell. Each queued
  prompt has a key, which `Session.queued_keys` holds in the order of
  `Session.queued`. The button of a prompt names the conversation and the
  key, not the place in the queue, so a click that arrives after an earlier
  prompt was sent still takes the prompt that it was on; a click on a
  prompt that has been sent says so and takes nothing (ALG-219).
- The prompt is put back into the input cell and is not thrown away, so
  that a click by mistake loses neither the words nor the attachments
  (AT14). P7 asks for this: undo is better than a question.
- The oldest queued prompt is sent when the turn ends, whatever the stop
  reason was, and the others wait for its turn. A turn that the user
  cancelled also ends, so `agent.unqueue` comes before `agent.cancel` for a
  prompt that should not be sent.
- A prompt stays queued when the process stops. It is still shown, and
  `agent.unqueue` takes it back.
- With `busy = send`, the session counts the prompts that have no answer
  yet, and is `idle` when the last one is answered. The line that says why
  the first turn stopped may be written after the first words of the second,
  because an answer is handled one step of the loop later than an update.
- `Session.send` gives False for a prompt that was queued. A prompt that is
  sent while a turn runs is no longer refused, which stage 2 did.

**Continuing a session** is built as section 14 has it, with these
additions.

- `agent.resume` takes the agent and, optionally, the identifier of a
  session. With an identifier nothing is asked. The conversation is made
  before the list is asked for, because only a running process can list.
- The list is asked for with the project's root, for up to 20 pages. A
  session of another directory is left out, because an agent may list every
  project's sessions. The newest is first, and two sessions with one title
  are told apart by a number.
- The conversation is closed, with a message, when the agent does not list
  sessions, when it has none for the project, and when the question is left.
- With `session/load`, the conversation is emptied and is filled from what
  the agent sends. A tool call that is sent again as still running is marked
  as cancelled. Nothing is followed, the disk is not looked at, and a notice
  makes no message while the agent sends the conversation again.
- With `session/resume`, a conversation that shows no turn gets the line
  "Earlier messages are kept by Claude and are not shown here." A
  conversation that still shows its turns, which is the case of
  `agent.restart`, keeps them and gets no line.
- An agent that can do neither is given a new session, and the conversation
  says so.
- A session that the agent does not have leaves the state `failed`, with
  the agent's error. No new session is started in its place.
- `agent.restart` works for a session that is `failed` and for one that was
  brought back with the windows. For a session that is running it is an
  error. The conversation of a process that stopped now says that
  `agent.restart` continues the session.

**The session file** keeps a conversation as a tab of the window that shows
it, which is what section 14 says.

- A tab of a buffer with no file is written as `[{"kind": …, "state": …},
  line, offset]`. A window whose showing tab is such a buffer has
  `active_at`, the place of that tab, because `active` is a file's name.
- The format number is still 1. A version of Rig from before this stage
  that reads such a file opens the projects and the files, and says that the
  windows could not be restored.
- `locals["session_state"]` may be a function, which is called when the
  session is taken. A conversation's function gives None until the session
  has an identifier, so a session that never opened is not kept. A session
  that failed is kept, and can be continued.
- A conversation that is brought back has the state `ended`, and
  `Session.resting` is true. `<return>` in the conversation, `agent.prompt`,
  `agent.send` and `agent.restart` continue it. Nothing else starts its
  process.
- A conversation is not brought back when its agent is no longer among the
  profiles, or when its project has gone.

The scripted agent gained the turn `edit NAME`, which writes a file as an
agent's own tool does and then works until it is cancelled. It answers
`session/list` with three sessions on two pages, one of them of another
directory. It answers `session/load` with a short conversation and
`session/resume` with none. The script `resumes` cannot send a conversation
again, and `forgets` can neither list nor continue.

These parts are not built, or not verified.

- Item 6 and item 3 of section 21, for each vendor, and the measure of
  section 20.1.
- What each vendor's agent makes of a `resource_link`, of a `resource`, and
  of a prompt that arrives while a turn runs. The scripted agent answers the
  second prompt when the first turn has ended.
- Whether each vendor's agent lists its sessions with the `cwd` that they
  were started in. A session is listed for the project when its `cwd` and
  the project's root are one directory, with links followed.
- Tools/Agents in the menu has no item for the commands of this stage.
- Reading and writing through buffers is stage 7, so an agent still does
  not see unsaved text.

### 26.6 Stage 6: agents in the terminal panel (ALG-52)

Section 15 is built, with the differences below. Every automated test uses a
stand-in for a vendor's program, `tests/vendorkit.py`, which finds its hooks
where the vendor's program finds them and runs them with a shell. One
vendor's program was started in this stage: `claude` 2.1.334 ran for twelve
seconds with a settings file and no prompt, to settle F10.

The checks by hand are **not done**: item 7 of section 21 has not been done
for any vendor. Question 7 of section 24 is built with its default, which
the owner has not confirmed: Rig's status line takes the place of the user's
own in the sessions that `agent.terminal` starts.

| Fact | What was found |
|---|---|
| F10 | It holds. `claude --settings FILE` ran the `SessionStart` hook and the status line command of FILE, and asked nothing first. The directory was one that the user had trusted already. No prompt was sent, so the other events were not seen. The status line's input had no `rate_limits`: Anthropic's page says that they are given only for a subscription, and only after the first answer of a session. |
| F11 | Codex is not given hooks for one run. `codex -c` takes any key of `config.toml`, so it may be able to carry hooks, but OpenAI's page does not say so and it was not tried. Hooks from any place but the organisation's settings must be trusted before they run. The one way past that question is the flag `--dangerously-bypass-hook-trust`, which R7 forbids Rig to pass. So `agent.install_hooks` is the only way. When Codex starts with hooks that are new, it shows "Hooks need review", with the choices to review them, to trust all of them, or to go on without them. That text was read in the program and was not seen on screen. |
| F12 | It holds for the command that was built, and not for the command that section 15.2 first named. `PYTHON -I -m rig.agent.hook` took 160 to 250 ms, because `-m` imports the package `rig`, and `rig/__init__.py` imports the editor. The same file run by its path took 10 to 20 ms, which is what `PYTHON -I -c pass` took. The Python was 3.15.2, the free-threaded build, on the machine that this stage was built on. |

**The command of a hook** is `PYTHON -I FILE 2>/dev/null || true`, which
section 15.2 now says.

- Importing the editor only when a name of it is asked for was tried, in
  `rig/__init__.py`. Three modules then failed when they were imported
  first: `rig.live.run`, `rig.debug.ui` and `rig.startup`. Each is part of a
  circle of imports that works only when `rig.editor` is imported before
  it. So the package is as it was.
- A file that is run by its path works however Rig was put on Python's
  path. `-I` leaves out `PYTHONPATH`, so `-m rig.agent.hook` finds no `rig`
  when the engine was started from a checkout that is not installed.
- All three vendors run a hook's command with a shell, so the end of the
  command is read by a shell.
- The command changes when Rig or its Python moves. Codex then asks for its
  trust again, and `agent.install_hooks` replaces the hooks of the older
  command. A command of Rig's is known by `rig/agent/hook.py` in its text.

**The socket** takes one line, `{"token": TOKEN, "report": EVENT}`, where
EVENT is the JSON that the vendor gave the hook.

- The answer to an event is `{}`, and the hook's program prints nothing. The
  answer to the status line command is `{"print": TEXT}`, and the program
  prints TEXT.
- A line that is not such a report, and a report with a token that no
  session has, are not answered: the connection is closed.
- A line of more than 1 MB is dropped, and so is one that takes more than 2
  seconds to arrive.
- The token is 16 random bytes, written as 32 hexadecimal digits. It is in
  the environment of the program and in no file.
- The settings file for Claude is `agent-PID-claude.json` in the runtime
  directory, with mode 0600. It holds the hooks and no token. With
  `agent_claude_status_line` off it is `agent-PID-claude-plain.json`, so the
  file of a program that is running is never written with other settings.
  The files and the socket are removed when the engine exits.

**The states** of a terminal session are `started`, `working`, `asking` and
`done`. The events of each vendor are in `rig.agent.hooks.VENDORS`.

- `PostToolUse` is hooked for Claude and for Codex, which section 15.3 did
  not have. No event says that a question was answered. A tool that has run
  is the first sign of it, and without that sign the item says "needs you"
  until the turn ends. The cost is one run of the hook's program for each
  tool call.
- `SessionEnd` is not hooked. A terminal session ends when its program
  exits, which the terminal panel reports.
- A `SessionStart` whose `source` is `compact` changes nothing, because the
  context is compacted in the middle of a turn.
- Claude's `Notification` is a question when its type is
  `permission_prompt`, `elicitation_dialog` or `elicitation_url_dialog`.
  The type `idle_prompt` comes after a minute with no prompt, and ends a
  turn that the session still has as running.
- Claude has no event for a turn that the user stops, so the item says
  "working" for up to a minute after one. Codex has `Interrupt`, which puts
  the session back to `started` with no notice.
- When the user refuses a question and the agent goes on without a tool,
  the item says "needs you" until the turn ends.

**The status bar** has an item for a session that is `working` or `asking`,
such as `◆ claude: needs you`. The name is the name of the tab.

- A session that is `done` has an item only if its terminal was not on
  screen when the turn ended. The item goes when the terminal is looked
  at: its tab is on screen in the frame that has the keyboard
  (`doc/SUPERVISION.md`, section 3). A message says that the turn has
  ended, and no bell is rung.
- The bell is rung when a session becomes `asking` and its terminal is not
  on screen in the frame that has the keyboard. A message says who waits,
  such as "Claude needs you in its terminal (rig)". With `agent_notify` off
  the message is shown and the bell is not rung. Since `doc/SUPERVISION.md`,
  section 7, the bell is rung once a minute at the most, and a turn that
  ends is said, with a bell, when the user next finishes something. With
  `agent_notify_when` at `at_once` both are as this section has them.
- A click on the item runs `agent.show_terminal`, which shows the tab and
  gives it the keyboard.
- The plan's limit is at the right of the status bar while the session's
  terminal has the keyboard. A run of the status line that has no
  `rate_limits` leaves the numbers as they were.
- `agent.list` lists terminal sessions too. It marked each "(terminal)"
  until the list became the board, which says "in the terminal panel" of
  each (`doc/SUPERVISION.md`, section 6).

**`agent.terminal`** offers the agents whose profile has `needs`.

- It asks the question of section 9.2 the first time that an agent is
  started in a project, as `agent.new` does. One answer serves both
  commands.
- `rig.agent.find.own` finds the program. The adapter is not looked for, so
  this way works without it. The program is given the environment that the
  agent is given: the `PATH` of the login shell, no API key, and the
  profile's `env`, but for the variables that point an adapter at the
  program.
- A message says which variables were not passed on. For Codex and the
  Antigravity CLI it also says when Rig's hooks are not in the vendor's
  file, and names `agent.install_hooks`. The program runs either way.

**The hooks of Codex and of the Antigravity CLI** are added by
`agent.install_hooks` and taken out by `agent.remove_hooks`.

- Codex keeps a list of groups of hooks for each event, under `hooks`. Rig
  adds one group to each of its events, after the groups that are there.
- The Antigravity CLI keeps named sets of hooks. Rig's set is named `rig`.
  What a user adds to that set stays when Rig's hooks are replaced or taken
  out, and the set goes only when nothing else is in it.
- The lines are shown in the buffer `*agent hooks*`, each with `+` or `-`
  before it, and the question is asked in the prompt area. The file keeps
  its own indentation, so the lines that are shown are the lines that
  change.
- The file is read again after the answer. If it changed meanwhile, nothing
  is written. The file is written to a new file beside it, which then takes
  its place. A file that was there keeps its mode, and a file that Rig makes
  has mode 0600.
- A file that is not JSON, or whose `hooks` are not what the vendor reads,
  is left alone, and the command says why.
- `agent.remove_hooks` removes the file when nothing else was in it.

These parts are not built, or not verified.

- Item 7 of section 21, for each vendor.
- Whether Codex and the Antigravity CLI accept a hook that prints nothing.
  OpenAI's page says that `Stop` "expects JSON on stdout when it exits 0".
  Google's page says that hooks "must output their result as a JSON object
  on stdout". Rig's hook prints nothing, as section 15.2 requires. If either
  program reports an error for that, the hook should print `{}` for that
  vendor.
- Claude's events other than `SessionStart`, and `rate_limits` in the status
  line's input. Both need a turn, which is run by hand.
- Whether `codex -c` can carry hooks for one run (F11).
- The smoke test has no check for a terminal session. Nothing in the
  protocol or in the Electron frontend changed.

### 26.7 Stage 7: cancelled (ALG-53)

Nothing was built. Section 16's condition does not hold: none of the three
agents calls `fs/read_text_file` or `fs/write_text_file`. That settles F7,
and the stage is dropped, as section 22 says.

F7 was settled on 2026-12-05 by reading the programs that are installed on
the owner's machine, and not by a turn. They are the versions that stage 1
ran (26.1). A turn uses the owner's plan, and it shows only the tool calls
that the agent made in that turn. The text of a program shows whether the
program can send the request at all.

| Profile | Program | What its text shows |
|---|---|---|
| `claude` | `@agentclientprotocol/claude-agent-acp` 0.114.0 | `dist/v1/acp-agent.js` defines `readTextFile` and `writeTextFile`, which pass a request to the client. Nothing in the package calls either of them. The adapter reads `auth`, `elicitation`, `plan`, `session` and `_meta` from the client's capabilities, and it never reads `fs`. |
| `codex` | `@agentclientprotocol/codex-acp` 2.13.0 | The program is one file, `dist/index.js`. It names the two methods only in the tables of the ACP library that is built into it. No code calls them, and no code reads `fs` from the client's capabilities. |
| `antigravity` | `agy` 1.5.24 | The program is a compiled binary. It holds the text `session/request_permission`, and it holds neither `read_text_file` nor `write_text_file`, so it cannot send either request. |

What follows from it:

- `acp.client_capabilities` still leaves `fs` out for a session, and Rig
  registers no handler for the two methods.
- An agent still does not see unsaved text, and it still writes to disk and
  not to a buffer. Its edit to a file is one undo step in an open buffer
  that has nothing unsaved, because Rig reloads that buffer (section 12.3).
  Its edit does not reach a buffer with unsaved changes, which is left
  alone. The buffer tools over MCP (ALG-55, section 28) are the way for an
  agent to see unsaved text and to edit a buffer directly.
- The flag `--offer-files` of `rig.tools.acpcheck` is kept. It offers
  `fs/read_text_file` and prints the files that an agent asks for before any
  prompt.

To check a new version of an agent, search its program for the two method
names and for a use of `fs` in the client's capabilities.

What is not checked:

- No turn was run with `fs` offered, so the finding rests on the text of the
  programs.
- Whether `agy` speaks ACP version 2 was not looked at.

## 27. The review of a turn (ALG-56)

Checking an agent's work is what limits how many agents one person can
supervise. Sections 11.2 and 12.3 show one change at a time, and a change
that a shell command made is shown nowhere. This section adds three things:
a list of everything that a turn changed, a way to take any of it back, and
a way to answer by pointing at lines.

### 27.1 The snapshot

Rig records the working tree as a commit when a turn starts. The commit
holds the tracked files as they are on disk, and the untracked files that
git does not ignore. Only git's object store and one reference change in the
repository. The user's index, `HEAD`, branches and stashes stay as they
were.

A snapshot is made with these steps, each of which is one run of git
(`rig/agent/snapshot.py`).

1. The user's index file is copied to a temporary directory. Every later
   step has `GIT_INDEX_FILE` set to the copy. The copy keeps what git knows
   about each file's size and time, so that only the files that changed are
   read again.
2. `git add --update` records the tracked files that changed or were
   deleted.
3. `git ls-files --others --exclude-standard` lists the untracked files.
   Those under 10 MB are added. A larger one is left out, and the list of
   27.3 names the files that were left out.
4. `git write-tree` writes the tree, and `git commit-tree` writes a commit
   whose parent is `HEAD`, where there is one. The author is given as
   `Rig`, so that a repository with no `user.name` still works, and the
   commit is never signed.
5. `git update-ref` points `refs/rig/agent/KEY/NUMBER` at the commit, where
   `KEY` is a random name of the session and `NUMBER` counts the session's
   snapshots. The reference keeps the commit from being collected.

The same steps without the commit give the tree of the working tree as it is
now, which the list compares with a snapshot.

A snapshot has these limits, and the document states each one because the
list cannot show them.

- **A file that git ignores** is in no snapshot. A change to one is not
  listed and cannot be restored.
- **A submodule** is recorded as the commit that it has checked out. The
  list shows that the commit changed, and nothing inside the submodule is
  compared or restored.
- **A tracked file is recorded whatever its size.** The limit of 10 MB is
  for untracked files only.
- **Git's filters run** as `git add` runs them. A changed file that Git LFS
  tracks is therefore stored by LFS, as it would be by a commit.
- **`git log --all`** shows the snapshots, as it shows stashes. `git push
  --mirror` would push them. No branch or tag points to them.
- **A snapshot belongs to a turn and not to an agent.** It holds what every
  program and the user wrote before that moment. When another session works
  in the same project, the list says that it cannot tell the two apart.
  Telling them apart needs a git worktree for each session (section 29).

**A turn waits for its snapshot.** The prompt is sent when the snapshot is
done. A snapshot that takes longer than 5 seconds is given up, the prompt is
sent, and the turn has no snapshot. The steps take about 0.15 seconds in
Rig's own repository and about 0.4 seconds in a repository of a hundred
thousand files, because nothing is read that did not change. `agent.cancel`
during the wait ends the turn before the prompt is sent.

A prompt that is sent while a turn runs (`busy = send`, or `steer` where the
turn took it in) steers that turn, and no snapshot is made for it. The option `agent_snapshot`, which is on by
default, turns the snapshots off. A project's settings file cannot set it:
a repository must not be able to turn off what lets its changes be taken
back.

**A turn has no snapshot** when the project is not in a git repository, when
the option is off, when git failed, or when the snapshot took too long. The
list of 27.3 then holds only the files of the tool calls that sent a `diff`,
and says why. Nothing can be restored in that case, because a `diff` of an
agent may hold a part of a file and not the whole of it.

### 27.2 What a session keeps

Each session has a `rig.agent.review.Review`. It holds the session's
snapshots, the comparisons that were opened, the files that were restored
since the last prompt, and the comments. All of it is in memory (decision
A10). A session that is continued after Rig was started again has no
snapshots of its earlier turns.

A session keeps its last 20 snapshots. The reference of an older one is
removed when a new one is made.

### 27.3 The list (`agent.review`, `v` in a conversation)

`agent.review` shows the buffer `*agent review: LABEL*`, which lists every
file that differs from the snapshot of the session's last turn. The list is
made by `git diff-tree` between the snapshot and the tree of the working
tree as it is now, so it holds untracked files and deleted files too.

```
Claude: changed since turn 3 began (14:02)

  ✓ M  rig/git.py           +12  -3
    A  rig/agent/new.py     +40
    D  old.txt                   -7
    M  logo.png             binary
    M  vendor/lib           submodule

Not recorded, because each is over 10 MB: data/big.bin
```

| Key | Command | What it does |
|---|---|---|
| `<return>` | `agent.review_open` | Opens the comparison of the snapshot with the file now. On a comment, goes to its line. |
| `r` | `agent.review_restore` | Restores the file at the cursor to the snapshot. |
| `R` | `agent.review_restore_all` | Restores every file of the list, after a question. |
| `g` | `agent.review` | Makes the list again. |
| `[`, `]` | `agent.review_earlier`, `agent.review_later` | Shows the list for an earlier or a later snapshot. |
| `k` | `agent.uncomment` | Removes the comment at the cursor. |
| `C-c C-c` | `agent.send_comments` | Sends the comments as a prompt (27.6). |
| `q` | `quit_window` | Closes the window. |

The comparison is the view of WORKSPACE 8. Its left side is a temporary
read-only buffer with the snapshot's text, and its right side is the buffer
that visits the file, so the user can edit the file while reading the
change. A file that was deleted has an empty temporary buffer at the right.
A file that is not text is not compared.

**A line is marked with `✓` once its comparison has been opened.** The mark
is taken away when the file changes again, because the user has not seen
that change. Rig knows this from the file's object name in the tree.

The list is made again when a turn of the session ends and after a restore.
`[` goes to the snapshot of an earlier turn, whose list holds everything
that changed since that turn began.

### 27.4 Restoring

`r` makes the file at the cursor what it was in the snapshot, and `R` does
so for every file of the list.

- **A file that a buffer visits** is restored through the buffer. The lines
  that differ are replaced inside `buf.undo.group()`, with the comparison of
  `rig/disk.py`, and the buffer is saved. One undo takes the restore back,
  and also brings back text of the user's that was not saved.
- **A file that no buffer visits** is written to a temporary file in the
  same directory, which is renamed over the target. It gets the mode that
  the snapshot records.
- **A file that the snapshot does not hold** was made since, and is
  deleted. A buffer that visits it is left as it is.
- **A symbolic link** is made again. A submodule is left alone.
- **A file behind a directory that has become a symbolic link** is not
  restored, and the command says why. The link may lead out of the
  repository, to a file that no snapshot holds. "Restore all" removes such
  a link first, because the snapshot does not hold it, and then writes the
  files of the directory that it replaced.
- **A file that is over 10 MB now** and that the snapshot holds is not
  restored, because the snapshot that a restore makes first could not
  record it. The list shows such a file as changed, with "over 10 MB now",
  and it is not compared.

The text comes from `git cat-file --filters`, so a file gets the line
endings and the filters that a checkout would give it.

**Every restore first records the working tree as a snapshot of its own.**
A snapshot cannot tell the agent's changes from the user's, so "restore all"
also takes back what the user wrote in those files during the turn. The
question of `R` says so. The snapshot that the restore made is the newest
one, and `]` shows it. Its list holds the files that were restored, and
restoring from it undoes the restore. Nothing is lost by a restore, with or
without a buffer.

### 27.5 Telling the agent

Restoring files does not change what the agent remembers. The next prompt
that is sent therefore begins with a text block of this form.

```
I restored these files to an earlier state, so they no longer hold your
changes: rig/git.py, old.txt. Read them again before you change them.
```

The conversation shows "Restored: rig/git.py, old.txt" under the prompt, so
that nothing is sent that is not shown (A11). A prompt that was queued
carries the line when it is sent.

### 27.6 Comments

`agent.comment` attaches a comment to the line of the cursor. It asks for
the words in the prompt area. It works in either side of a comparison that
the list opened, and in any buffer that visits a file of a project with a
session. Run again on the same line, it changes the comment, and an empty
answer removes it. The key is `C-c = c`, beside the other keys of a
comparison.

A comment is a span in the layer `agent-comments` of its buffer, with the
face `agent-comment` over the line. The span moves with the text, so a
comment keeps its line while the file is edited. The list of 27.3 shows the
comments under the files, each with its file, its line and its words. No
TypeScript is needed (A14).

`agent.send_comments` sends them together as one prompt. What the input
cell holds goes first. Each comment has its file and line, the text of that
line, and the words.

```
rig/git.py:42
> return await proc.run(
Why does this not use the timeout?

old.txt:3, before the change
> the third line
This line was still needed.
```

The prompt is sent as any prompt is: the question about unsaved buffers is
asked, and a turn that is running queues it. The comments and their marks
are removed when the prompt has been sent.

### 27.7 Clearing up

When a session is closed, its references are removed with one `git
update-ref --stdin`. A session that was not closed, because Rig was killed,
leaves its references. Each time that a session makes its first snapshot in
a repository, the references under `refs/rig/agent/` whose commits are
older than 7 days are removed. The commits and their files are then
collected by git in its own time.

### 27.8 What is recorded for the supervision design

Section 20.1 wants the share of changes that were accepted without a
comparison being opened. When a turn starts, Rig compares the snapshot of
the turn before it with the new one, and keeps for the earlier turn the
number of files that changed and the number of those whose comparison was
opened. `Review.records` gives these numbers for every turn of the session,
and `rig.agent.review.share_unopened` gives the share. Nothing shows the
number yet: ALG-57 decides where it goes.

### 27.9 Changes elsewhere

- `Session._prompt` waits for the snapshot before it sends the prompt, and
  `Session._send` puts the line of 27.5 before the prompt.
- `rig.agent.context.Prompt` gains `restored`, the names of the files that
  the line names.
- The mode `agent` binds `v` to `agent.review`, and the keys under `C-c =`
  gain `c`. The application menu gains **Tools/Agents/Review Changes**.
- The theme `base` gains the face `agent-comment`.
- The options gain `agent_snapshot`.

### 27.10 How it is checked

- `tests/test_agent_snapshot.py`, with a real git in a temporary directory:
  a snapshot holds untracked files and leaves out ignored and large ones;
  the index, `HEAD`, the branches and the stashes are as they were; the
  list of changes; restoring a changed, a deleted and an added file; the
  references are removed.
- `tests/test_agent_review.py`, unit tests of the pure parts: the parsing
  of git's output, the lines of the list, the text of the comments, the
  share of 27.8.
- `tests/test_agent_review.py`, under `HeadlessUI` with the scripted agent:
  a turn that edits two files and runs a command that changes a third gives
  a list of three; a comparison marks its line; a file that a buffer visits
  is restored as one undo step; a restored file is named in the next
  prompt; two comments become the next prompt.

### 27.11 As built

Everything in 27.1 to 27.8 is built as it is described. These points were
decided while building.

- **The code** is in three files. `rig/agent/snapshot.py` runs git and knows
  nothing of sessions. `rig/agent/review.py` holds what a session keeps and
  the pure parts: the lines of the list, the text of the comments and the
  share of 27.8. `rig/std/agent_review.py` has the commands, the list and
  the option.
- **A file that cannot be read** and that changed gives the turn no
  snapshot. The list says which file git could not read.
- **A repository inside the project that is not a submodule** is left out
  of a snapshot. It has its own history.
- **A prompt that would steer a turn** (`busy = send` or `steer`) is queued while that
  turn still waits for its snapshot, so that the two prompts arrive in
  their order.
- **The list is shown with the role `output`**, as `agent.list` was until
  the board got a role of its own (`doc/SUPERVISION.md`, section 15). A
  comparison that it opens goes in a window of the main area that shows
  neither the list nor the conversation, where there is one.
- **A comment in a file that is no part of a comparison** goes to the
  newest session whose project holds the file.
- **A comment keeps its line and its text when its buffer is killed.** The
  comments and the list of a session go when its conversation is killed.
- **A turn that is cancelled while it waits for its snapshot** keeps the
  names of the restored files for the next prompt, because its own prompt
  was not sent.
- **A session that is closed while a snapshot is being made** removes that
  snapshot's reference when git has finished.
- **The temporary file of a restore** has a random name, and is made in a
  way that fails if the name is taken.
- **The measurement** of 27.1 was made on macOS with git 2.54: 0.13 to 0.15
  seconds for a snapshot of this repository, which has 712 files, and 0.41
  seconds for one of 100,000 small files.

These parts are not built, or not verified.

- No turn was run with a vendor's agent. Whether each agent reads a file
  again after the line of 27.5, and what it makes of the comments of 27.6,
  is checked by hand with the owner.
- The face `agent-comment` was not looked at in the Electron frontend. It
  is the face `match` until a theme says otherwise.
- The conversation does not say that a turn changed files. `v` and
  **Tools/Agents/Review Changes** show the list.
- Nothing shows the numbers of 27.8. ALG-57 decides where they go.
- The smoke test has no check for the list. Nothing in the protocol or in
  the Electron frontend changed.

## 28. Buffer tools over MCP (ALG-55)

Rig gives an agent four tools that work on buffers. With them an agent reads
the text that the editor holds, with the changes that are not saved, and its
edit is a step in the undo tree of the buffer. The tools reach the agent
through the Model Context Protocol (MCP): Rig names an MCP server in
`session/new`, and the agent starts that server and offers its tools to the
model. This section replaces decision A12 for an ACP session. A terminal
session (A5) gets no tools.

### 28.1 What was settled

The ticket left seven questions for the design. The user has confirmed none
of these answers, and 28.10 lists the ones that are choices and not facts.

| Question | Answer | Reason |
|---|---|---|
| How is the server reached? | A program on standard input and output. | ACP requires every agent to accept such a server. A server over HTTP needs the capability `mcpCapabilities.http`, and it would make the engine listen on a network port, which ENGINE 12 excludes. |
| Is an edit saved at once? | It is saved at once if the buffer had nothing unsaved before the edit. Otherwise it stays in the buffer, unsaved, and the agent is told so. | The agent's own tools read the disk, and so do the commands that it runs. An edit that is not on disk is one that its tests do not see. Saving a buffer that held the user's unsaved text would write that text without the user asking. |
| What may a read give? | The text of a file under the root of the session's project, and nothing else. | An agent can already read every file under the root with its own tools. The unsaved text of those files is the only new thing that leaves the machine (A11). |
| Is a path outside the root refused? | Yes, for a read and for an edit. | The agent has its own tools for such a path, and they ask the user as the agent's mode says. |
| Does an agent prefer these tools? | Not known. The descriptions of the tools and the server's `instructions` ask for it. | It is a fact about each vendor's model, and only a turn shows it (F21). |
| Is there a tool for diagnostics? | Yes: `diagnostics`. | The engine holds them already for every open buffer. |
| Is ALG-53 cancelled? | It is cancelled already (26.7). | None of the three agents calls the `fs` methods. These tools do not use them. |

### 28.2 The parts

```
agent ──starts──> rig/agent/mcp.py ──one line for each request──> socket ──> rig/agent/tools.py
       MCP on its input and output        RIG_MCP_SOCKET, RIG_MCP_TOKEN        the engine's loop
```

- **The program** is `rig/agent/mcp.py`. The agent starts it as
  `PYTHON -I /path/to/rig/agent/mcp.py`, where `PYTHON` is the engine's own
  interpreter. It is run by its path and it imports nothing from `rig`, as
  the hook's program is, because `-m rig.agent.mcp` would import the whole
  editor (F12). The ticket proposed `-m`.
- **The program holds no tool.** It reads one MCP message to a line. A
  request is sent to the socket with the session's token, and the line that
  comes back is written out as the answer. A notification is dropped. If
  the socket cannot be reached within 60 seconds, the program answers the
  request with the error -32603 itself.
- **The socket** is `agent-mcp-PID.sock` in the runtime directory, which is
  the user's alone, and its mode is 0600. One socket serves every session of
  an engine. It is opened when the first session with tools starts.
- **The token** is 16 random bytes for each session, as a terminal session
  has (15.2). The agent is given the socket's path and the token in the
  `env` of the server's entry, as `RIG_MCP_SOCKET` and `RIG_MCP_TOKEN`. A
  line with a token that is no live session's is dropped and gets no answer.
- **`rig/agent/tools.py`** has the socket's server, the MCP methods and the
  four tools. It runs on the engine's loop, so a tool changes a buffer as a
  command does.

The entry in `mcpServers` is this, for `session/new`, `session/load` and
`session/resume` alike:

```json
{"name": "rig", "command": "/path/to/python", "args": ["-I", "/path/to/rig/agent/mcp.py"],
 "env": [{"name": "RIG_MCP_SOCKET", "value": "…"}, {"name": "RIG_MCP_TOKEN", "value": "…"}]}
```

### 28.3 What the socket accepts

The socket accepts four MCP requests and nothing else: `initialize`, `ping`,
`tools/list` and `tools/call`. Any other method is answered with the error
-32601. It is not the engine's own socket, and nothing that it accepts
evaluates code or runs a command (ENGINE 4.1, ALG-54). The agent is not
given the engine's token.

The token of a session lets its holder do what the four tools do, for the
files under one root, while the session lives. The agent holds it, and so
does any program that the agent starts and gives its environment to. Such a
program can already read and write those files, so the token gives it one
new thing: the unsaved text of the project's buffers.

`initialize` answers with the protocol version that the agent asked for, if
it is one of `2025-11-25`, `2025-06-18`, `2025-03-26` and `2024-11-05`, and
with the newest of them otherwise. The answer has the capability `tools`,
the name `rig`, and `instructions` that say when to use the tools.

### 28.4 The tools

A path may be absolute, or relative to the project's root. It is resolved,
with its symbolic links, before it is compared with the root. A tool that
fails answers with `isError` and a sentence that says what to do.

| Tool | Arguments | What it gives |
|---|---|---|
| `read_buffer` | `path`, and optionally `line` and `limit` | The text of the buffer that visits the path, and a note that says whether the buffer has unsaved changes and which lines are given. For a path that no buffer visits, the text of the file. |
| `edit_buffer` | `path`, `old_text`, `new_text`, and optionally `replace_all` | Replaces `old_text` with `new_text`, in the buffer if one visits the path, and in the file otherwise. |
| `unsaved_buffers` | none | The files under the root whose buffers have unsaved changes. |
| `diagnostics` | `path` | What the language servers say of the buffer that visits the path: the line, the severity and the message of each. |

**A read** first brings a buffer with nothing unsaved up to date with its
file, as `rig/disk.py` does, so that it never gives text that is older than
the disk. `line` is the first line that is wanted, counted from 1, and
`limit` is the number of lines. With no `limit`, 2,000 lines are given. A
read gives at most 400,000 characters, and the note says which lines were
given and how many the text has. The answer has two blocks: the note, and
the text exactly as the buffer holds it.

**An edit** needs `old_text` to be in the text exactly once. With
`replace_all` every occurrence is replaced. An `old_text` that is not there,
or that is there several times, is refused with the number of times that it
was found. An empty `old_text` is accepted only for a file that does not
exist or is empty: `new_text` is then the whole text, and the file is made.
The line ends of both texts are read as `\n`, which is what a buffer holds.

**An edit of a buffer** is made inside `buf.undo.group()`, with no command
invocation, so one undo takes back the whole edit and nothing else. A
buffer with nothing unsaved is brought up to date with its file first, and
is saved after the edit with `Buffer.save`. The hook `about_to_save`, which
runs formatters, is not run: the agent expects to find the text that it
wrote. A buffer with unsaved changes is edited and is not saved, and the
answer says that the edit is not on disk yet.

**An edit of a file that no buffer visits** reads the file in a worker
thread, replaces the text, and writes it as `Buffer.save` does: to a
temporary file in the same directory, which is renamed over the target. The
encoding, the byte order mark and the line ends of the file are kept.

These are refused, each with a sentence that sends the agent to its own
tools:

- a path outside the project's root;
- a buffer that shows a file and does not hold its text, which is an image,
  a PDF or a notebook shown as cells;
- an edit of a buffer that is read-only;
- a file of more than 8 MiB that no buffer visits, and a directory.

After an edit that reached the disk, the file tree and the git panel are
brought up to date, as they are after an agent's own edit (12.3).

### 28.5 What the conversation shows

Rig draws nothing of its own for these tools. The agent reports a call of
an MCP tool as it reports any tool call, with `tool_call` and
`tool_call_update`, and section 10 draws it. This is how the user sees each
read (A11). Whether each of the three agents reports such a call is F19.

The session does not look at the disk for these calls. `tools.py` has
already put the edit in the buffer, and a saved buffer has the stamp of the
file that it wrote. If the agent gives the call the kind `edit`, the look of
12.3 happens too, and it finds nothing to read.

The agent's own permission rules apply to these tools, as they do to any MCP
tool. Rig asks no question of its own. The tools carry the MCP annotations
`readOnlyHint` for the three that change nothing, and `destructiveHint:
false` for `edit_buffer`.

The review of a turn (section 27) compares the snapshot with the files on
disk. So it shows an edit that was saved, and it does not show an edit that
is still unsaved in a buffer.

### 28.6 The question about unsaved buffers

The question of 12.2 is not asked for a session whose agent has the tools.
An agent has them once its MCP server has asked the engine for `tools/list`
with the session's token. Naming the server in `session/new` is not enough,
because an agent may fail to start it. A session whose process is started
again has the tools once the new process has asked.

An agent that has the tools may still read a file with its own tool, and it
then works from the saved text. The descriptions of the tools ask for the
contrary, and F21 is the check. If an agent does not follow them, the
question must come back for that agent's profile.

### 28.7 The option

| Option | Default | What it does |
|---|---|---|
| `agent_buffer_tools` | on | Gives the agent of a new ACP session the tools of this section. Not a project option. |

It is read when a session's process is started. It is not a project option,
because a project's settings file comes with the project, and this option
decides whether unsaved text can leave the machine.

### 28.8 Changes elsewhere

- `Session` takes `servers`, a function that is called before a session is
  opened and that gives the list of MCP servers. `rig/std/agent.py` gives
  it. `Session.has_tools` says whether the agent has asked for the tools.
- Decision A12 now speaks of the evaluation of Python only.
- `python -m rig.tools.acpcheck NAME --session --tools` names a server of
  the same shape in `session/new`, and prints whether the agent started it
  and which MCP requests it sent. It sends no prompt, so it uses none of a
  plan. It is how F18 is checked.

### 28.9 Facts to verify

| # | Fact that the design assumes | Checked in | If it does not hold |
|---|---|---|---|
| F18 | Each of the three agents accepts a stdio server in `session/new`, starts it with the `env` that it was given, and sends `initialize` and `tools/list`. | `acpcheck --tools`, with no prompt: it holds for all three (28.12) | The option is off for that agent's profile. |
| F19 | Each agent reports a call of an MCP tool as a `tool_call`, with the tool's name and its arguments. | By hand, one turn with each vendor | Rig writes a line in the conversation for each call, from `tools.py`. |
| F20 | Each agent asks for permission before `edit_buffer` in a mode that asks before its own edit, and does not ask before `read_buffer`. | By hand | The annotations change, or the note in the conversation says what the user must allow. |
| F21 | Each agent uses `read_buffer` and `edit_buffer` in place of its own tools for a file of the project. | By hand | The descriptions change. If that is not enough, the question of 12.2 is asked again for that agent. |
| F22 | The program starts in well under 100 ms, as the hook's program does (F12). | It holds: 28 ms (28.12) | Nothing: an agent starts it once for each session. |

### 28.10 Choices that the user has not confirmed

1. **An edit is saved at once** when the buffer had nothing unsaved, and is
   left unsaved otherwise. The alternative is to leave every edit unsaved
   for the user to look at, and the agent's tests would then run on the old
   text.
2. **The option is on by default.** The alternative is off, with the tools
   named in the header of a conversation when they are on.
3. **Formatters are not run** when an agent's edit is saved.
4. **A whole file cannot be replaced** with one call, unless it is empty.
   An agent uses its own tool for that, and Rig then reloads the buffer.
5. **`diagnostics` is one of the tools.** What a language server says of a
   file leaves the machine as the file's text does.

### 28.11 How it is checked

- Unit tests for the program: a request is passed on with the token, a
  notification is dropped, and a socket that is not there gives an error.
- Tests of each tool under `HeadlessUI`: a read of unsaved text, a read with
  lines selected, an edit that is one undo step and is saved, an edit of a
  buffer with unsaved text that is not saved, an edit of a path that no
  buffer visits, a new file, a path outside the project, and a wrong token.
- An integration test starts the program and speaks MCP to it as an agent
  would, against a running engine.
- A test with the scripted agent checks the entry in `session/new`, and that
  the question of 12.2 is not asked once the tools were listed.
- By hand, with the owner: one turn with each vendor's agent that reads a
  buffer with unsaved text and edits it. Undo takes the edit back.

### 28.12 As built

Everything in 28.2 to 28.8 is built as it is described. These points were
decided or found while building.

- **The code** is in two files. `rig/agent/mcp.py` is the program, and it
  imports nothing from `rig`. `rig/agent/tools.py` has the tools, the MCP
  methods and the socket's server. `rig/std/agent.py` has the option, and
  gives a session the function that names the server.
- **All three agents start the server** (F18). `acpcheck NAME --session
  --tools` was run on 2026-12-05 against `claude-agent-acp` 0.114.0,
  `codex-acp` 2.13.0 and `agy` 1.5.24, with no prompt. Each agent started
  the program with the variables that it was given, and the program sent
  `server/discover`, `initialize` and `tools/list` for it, in that order.
- **`server/discover` is not a method that Rig answers.** It is in none of
  the four versions of MCP of 28.3, so the socket answers it with the error
  -32601. Each of the three agents then sent `initialize`.
- **The program starts in 28 ms** (F22), measured on macOS with Python
  3.15.2 as the median of ten runs that each answered one request.
- **A session keeps its token** when its process is started again. A
  session that has ended loses it, and the socket is removed when the
  engine exits.
- **A tool that fails for a reason of Rig's own** gives the JSON-RPC error
  -32603 with the exception's text. A tool that refuses gives a result with
  `isError`, which the model is shown.
- **The scripted agent** has the script `tools`, which starts the servers
  that `session/new` names, and the turn `call NAME ARGUMENTS`, which calls
  a tool. The tests of the whole path use them.

These parts are not built, or not verified.

- No turn was run with a vendor's agent, so F19, F20 and F21 are open. They
  are checked by hand with the owner: one turn with each agent that reads a
  buffer with unsaved text and edits it.
- Rig writes no line of its own in the conversation for a call. If an agent
  does not report its MCP calls (F19), that line is still to be built.
- The header of a conversation does not say that the agent has the tools.
- A terminal session (A5) has no tools. Each vendor's program reads its MCP
  servers from its own settings, which Rig does not write (R7).
- The smoke test was not run, because nothing in the protocol or in the
  Electron frontend changed.

## 29. A worktree for each session (ALG-58)

Two sessions that work in one project write to one working tree, so their
edits collide and a snapshot cannot tell their changes apart (27.1).
Decision S2 of `doc/SUPERVISION.md` gives a session a git worktree of its
own. Rig makes the worktree, records it, shows where its work is, and
removes it. This section is the design that section 9 of that document asks
for, and it settles the seven points that are listed there.

### 29.1 Decisions

The owner decided S2 on 2026-12-05, and proposed W3 and W5 in the ticket.
W6 follows the owner's own practice. The others are choices that I made by
default, and the owner has not confirmed them.

| # | Decision | Reason |
|---|---|---|
| W1 | A worktree is the directory `NAME` inside `.rig/worktrees` in the project's root, and there is no other place for one. For `~/projects/rig` it is `~/projects/rig/.rig/worktrees/NAME`. A file `.gitignore` there, which says `*`, has git ignore all of it. | The owner's decision (2026-12-12): a project's worktrees are with the project. Git's ignoring keeps them out of the project's status, its searches and a session's snapshots, which all ask git which files there are. (It replaced `TOP.worktrees` beside the repository, with an option for another directory.) |
| W2 | A worktree has a branch of the same name, which starts at the commit that the project's tree has checked out. The user is asked for the name, and the default is the agent's name and a number, such as `claude-2`. | The owner pushes a branch that is named for its ticket. Accepting the default costs one key. |
| W3 | The option `agent_worktree` says when a session gets a worktree: `ask`, `always` or `never`. With `ask`, which is the default, `agent.new` asks when another session of the project is alive. | The ticket's proposal. The first session of a project works in the project's own tree, as it does today. |
| W4 | The session's `workspace` is still the project. Its `root` is the directory of the worktree that corresponds to the project's root. The agreement to start an agent (9.2) is kept for the project's root, and covers the project's worktrees. | The views count a session for the project that it was started from. A worktree holds the project's own files, so the question about them is the same question. |
| W5 | The option `agent_worktree_setup` is a command line that Rig runs in a new worktree before the agent starts. A line that a project's settings file names is shown and asked about first, as a build's line is (ENGINE 11.4, B8). | The ticket's proposal. A new worktree has only what git tracks, and only the project can say what else it needs. |
| W6 | Work comes back as the branch of the worktree. Rig merges nothing into the project's branch and writes nothing in the project's tree. | The owner's practice is a branch that is pushed for a pull request. A commit that is made in a worktree is in the project's repository at once, so no step of Rig's is needed. |
| W7 | The file tree and the git panel show the project's own tree and nothing else. A worktree's files are buffers of the project. `agent.worktree_project` makes a worktree a project of its own, which then has the whole interface. | A worktree that is added as a project works today. A details sidebar that changed with the focused window would be a second way to show the same thing. |
| W8 | Rig removes a worktree without being asked only when no session uses it, nothing in it is uncommitted, and the project's branch holds every commit of it. In every other case only `agent.worktree_remove` removes it, and that command asks first when work would be lost. | The ticket's rule: a worktree is never removed while it holds work that is in no branch, unless the user says so. |
| W9 | What Rig records about a worktree is a file in git's own directory for that worktree, `rig.json`. | Git deletes that directory when the worktree is removed, by Rig or by hand. A list that Rig kept elsewhere could name worktrees that are gone. The file also tells Rig's worktrees from the user's own, which Rig never removes. |
| W10 | A terminal session (A5) gets no worktree in this stage. It counts as a session that is alive for the question of W3. | Its program starts when its tab opens, so the worktree and its setup would have to be ready before anything is shown. 29.11 names this as a part that is not built. |

### 29.2 Making a worktree

`agent.new` decides whether the new session gets a worktree before it makes
the conversation. It asks every question first, so that nothing is asked
while git runs.

1. The agreement of 9.2 is asked for the project's root, as today.
2. The option `agent_worktree` is read: the value in the project's settings
   file, or else the user's. With `never` the session works in the
   project's tree. With `ask`, Rig asks only when another session of the
   project is alive, or when another session works in this tree: "claude is
   at work in this project. Give the new session a worktree of its own? (y
   yes, n no)". Any other answer starts no session.
3. Rig asks for the branch: "Branch of the worktree (default claude-2):".
   The default is the agent's name and the lowest number for which neither
   a branch nor a directory exists. A character of the agent's name that a
   branch's name cannot hold, such as a space, is `-` in the default.
4. If the setup line of 29.3 is from the project's settings file and was
   not agreed to, it is shown and asked about.
5. The conversation is made and shown, in the state `starting`. A task then
   makes the worktree, runs the setup, and starts the agent in it.

`agent.new` takes the branch as a second argument, as in `agent.new claude
alg-61-the-board`. With that argument a worktree is made whatever the
option says, and steps 2 and 3 ask nothing.

A worktree is made with one run of git, `git worktree add -b NAME PATH
COMMIT`. These rules decide its details.

- **The name must be a valid branch name**, which `git check-ref-format
  --branch` decides. A name that git reads as another branch, as it reads
  `@{-1}`, is refused. The directory has the same name, with `-` for each
  `/`.
- **A name that is a branch already** is checked out in the new worktree,
  and no branch is made. This is how work on an earlier branch goes on.
  Git refuses a branch that another worktree has checked out, and the
  conversation shows what git said.
- **The branch starts at the project's `HEAD`**, as it is when the worktree
  is made. The questions of steps 2 to 4 may stay open for any length of
  time, so the commit is read after them and not before. Changes in the
  project's tree that are not committed are not in the worktree, and the
  conversation says how many files have such changes. Rig fetches nothing: it opens no
  network connection of its own accord (ENGINE 12).
- **A project whose root is a directory inside its repository** gets a
  worktree of the whole repository. The session's `root` is the same
  directory inside the worktree.
- **A project that is in no repository, or in one with no commit,** gets no
  worktree. The session works in the project's tree, and a message says
  why. With `ask`, the question of step 2 is not asked. The same holds for
  a project whose root is a directory that the last commit does not hold,
  because a worktree would not have that directory. If the commit that is
  checked out when the worktree is made lacks the directory, or the branch
  that was named lacks it, the worktree is not made and the session fails.
- **A worktree that cannot be made** leaves the session in the state
  `failed`, and the conversation shows what git said. No agent is started
  in another directory in its place. `agent.restart` refuses such a
  session, and it counts as working nowhere: the directory at its root, if
  there is one, is another session's.

The directory `.rig/worktrees` is made with the first worktree, with the
file `.gitignore` in it, and it is taken away when the last one is removed.
So is `.rig`, when Rig made it for the worktrees alone and it is then empty.
For a project whose root is a directory inside its repository, the
worktree is of the whole repository, and the session works in the
directory of the worktree that corresponds to the project's root.

### 29.3 What a new worktree lacks

A new worktree has the files that git tracks. It has no `.venv`, no
`node_modules`, no `.env`, and nothing else that git ignores. The option
`agent_worktree_setup` holds one command line that supplies them, such as
this line in `.rig/settings.toml`.

```toml
[options]
agent_worktree_setup = 'ln -s "$RIG_PROJECT/.venv" .venv && cp "$RIG_PROJECT/.env" .env'
```

- **The line is run by the user's shell** in the session's `root`, with two
  more variables: `RIG_PROJECT` is the project's root, and `RIG_WORKTREE`
  is the top directory of the worktree.
- **A line from a project's settings file is code from that directory.**
  It is shown whole in the buffer `*agent worktree setup*` and asked about
  before its first run. The answer is kept for that project and that exact
  line in `trusted-worktree-setup.json` (`rig/trust.py`). A line that is
  changed later is asked about again. A line in the user's own settings is
  not asked about.
- **A line that is refused is not run.** The session starts in the bare
  worktree, and the conversation says that the worktree was not prepared.
- **The agent starts when the line has ended.** The conversation says
  "Preparing the worktree: LINE" meanwhile. A line that fails does not stop
  the session: the conversation shows the exit status and the last 10 lines
  that it wrote, and the agent starts. A line that runs longer than 10
  minutes is killed and counts as failed.
- **Closing the session kills the line.**

### 29.4 The record, and the list (`agent.worktrees`)

Git keeps a directory for each worktree, `.git/worktrees/ID`, which `git
rev-parse --git-dir` names. Rig writes `rig.json` there when it makes a
worktree (W9). The file holds the project's root, the worktree's path, the
session's `root`, the branch and whether Rig made it, the commit that the
worktree started at, and the agent's name. It holds no session identifier
and no text (A10).

An engine holds a lock on the file `rig.lock` beside the record from when
it starts an agent in the worktree until the conversation of that session
is closed. A session whose agent stopped therefore still holds it. A
conversation that was brought back takes the lock when it is brought back,
although it has no agent yet. Another engine therefore does not remove the
worktree that the conversation is to be continued in. If another engine
holds the lock at that moment, the conversation rests without it, and the
lock is asked for again when its agent is started. The system lets go of
the lock when the engine ends, however it ends. An engine that was killed
therefore leaves no claim, and no process is asked whether it is alive.

An engine that asks whether another engine uses a worktree takes the lock
shared, for a moment, and lets it go. The lock of a session refuses a
shared lock, and a shared lock does not refuse another shared lock, so two
engines that ask at the same moment both get the true answer. An engine
that starts a session at that moment is refused once. It therefore waits
0.02 seconds and asks a second time before it says that another Rig has a
session in the worktree. The engine does nothing else during that wait, and
this is intended. The lock is taken between a check and the act that the
check allows, such as starting an agent or marking a worktree as being
removed, and no other task may run between the two. The wait happens only
when another process holds the lock.

`agent.worktrees` shows the buffer `*agent worktrees: PROJECT*`, which lists
the worktrees that Rig made for the frame's project. It reads the records
under `.git/worktrees`, so it also lists a worktree whose session is gone.

```
Worktrees of rig, in ~/projects/rig/.rig/worktrees

  claude-2      claude<2>  working     2 commits, 3 files not committed
  alg-61-board             no session  5 commits, pushed
  codex-1                  no session  nothing of its own
```

A line has the worktree's branch as it is now, its session and that
session's state, and where its work is: the commits that the project's
branch lacks, whether the branch that it follows has them, and the files
with changes that are not committed. The branch is read from git each time,
because an agent may change it. The directory's name follows in brackets
when the branch has another name.

| Key | Command | What it does |
|---|---|---|
| `<return>` | `agent.worktree_show` | Shows the conversation of the line's session. With no session, continues an earlier session of the agent in that worktree, as `agent.resume` does in a project. |
| `s` | `agent.worktree_new` | Starts a new session in the worktree of the line. It refuses while a session has a conversation there. |
| `o` | `agent.worktree_project` | Makes the worktree a project and switches to it (29.6). |
| `k` | `agent.worktree_remove` | Removes the worktree (29.7). |
| `g` | `agent.worktrees` | Makes the list again. |
| `q` | `quit_window` | Closes the window. |

`agent.worktree_project` and `agent.worktree_remove` also work in a
conversation, on the worktree of its session. `agent.list` shows the branch
after the project's name, as `rig·claude-2`, which is what the board of
`doc/SUPERVISION.md` shows.

### 29.5 How work comes back

Work comes back as a branch (W6). A worktree shares the project's
repository, so every commit that an agent makes in it is on the worktree's
branch in the project's repository at once. The user can compare, merge or
push that branch from the project with no step of Rig's.

- **The list of 29.4 says where the work of each worktree is**: how many
  commits the project's branch lacks, whether they are pushed, and how many
  files are not committed.
- **A branch is pushed** by the agent, by the user with git, or from the git
  panel of the worktree's own project (29.6).
- **Rig merges no branch and applies no change to the project's tree.** A
  merge can stop at a conflict in the tree that the user is working in. The
  two other ways that the ticket names are left out for that reason.
- **Changes that are not committed stay in the worktree.** The review of a
  turn (section 27) lists and restores them there, because a `Review` is
  made from the session's `root`.

### 29.6 What the user sees of the files

- **A file of a worktree is a buffer of the project.** The rule of
  WORKSPACE 4.5 gives this with no change: a file that is under no
  project's root belongs to the project that it was opened in. Such a
  buffer is listed under the project and is a tab of its windows.
- **The conversation's header names the worktree's directory.** A link of a
  tool call, the list of `agent.review`, a comparison, a comment and the
  buffer tools of section 28 all work from the session's `root`, so they
  open and edit the worktree's files.
- **The file tree and the git panel show the project's tree** (W7). The
  status bar shows the project's branch.
- **`agent.worktree_project` adds the worktree as a project** and switches
  the frame to it. The file tree, the git panel, a search and a build then
  work on the worktree, as they do for a worktree that the user added by
  hand. Its files are that project's buffers from then on. The session
  still counts for the project that it was started from.
- **Unsaved buffers are asked about by tree** (12.2). A session in a
  worktree is asked about the buffers of its own worktree's files. A
  session in the project's tree is not asked about a worktree's buffers,
  whether that worktree has a session or was kept when its session closed. A
  session that was started in a project that was made from a worktree works
  in that worktree, and is asked about its buffers. The tool
  `unsaved_buffers` of section 28 names the modified buffers under the
  session's root, whichever project they belong to. It does not name a
  buffer that was made for a moment's use, such as a side of a diff.
- **The option `agent_unsaved` is read from the project's settings file**
  for a session in a worktree too. The worktree's copy of that file holds
  what was committed, and a file that is not tracked has no copy there.
- **The note of 27.1 about a shared tree** is shown only when another
  session works in the same directory, and not for every other session of
  the project. A terminal session of the project that a worktree was made
  works in that worktree, and the note is shown for it.

### 29.7 Removing a worktree

A worktree **holds work of its own** when any of these is true.

- A file in it has changes that are not committed, or is untracked and not
  ignored.
- A buffer of one of its files has changes that are not saved.
- Its `HEAD` has a commit that the project's branch lacks. The project's
  branch is the commit that the project's tree has checked out.

Rig removes a worktree in three cases, and in no other.

1. **A worktree that holds no work of its own is removed when its session
   is closed.** A session that did nothing leaves nothing behind.
2. **The same worktrees are removed when a session is started in the
   project**, which is when Rig looks at all of the project's worktrees
   that no session uses. A worktree whose branch has been merged into the
   project's branch goes at that moment.
3. **`agent.worktree_remove` removes the worktree that the user names.** It
   refuses while an agent runs in it. A session whose agent stopped, or
   which waits to be continued, has ended and still has its conversation.
   That conversation is closed with the worktree, and this is when the
   command works in a conversation. When files or buffers in the worktree
   have changes that are not committed, the command names how many and asks
   "Remove it? The changes will be lost. (y yes, n no)". It asks the same
   when `HEAD` is detached at commits that no branch holds. Commits on a
   branch are not lost, so it does not ask about those.

In the first two cases a worktree that was made a project (29.6) is left
alone, because the user may be looking at it.

A worktree is removed with `git worktree remove`, which refuses a tree that
has changed or untracked files. Rig adds `--force` only after the user's
yes. These points follow.

- **Files that git ignores go with the directory**: the `.env` that the
  setup copied, and what a build wrote. They are not work.
- **The branch is kept**, because it is the work. Rig deletes a branch only
  when Rig made it for the worktree, another branch holds every commit of
  it, and no tree has it checked out. The user may have checked it out in
  the project's tree to look at the work, or may have that tree detached at
  its last commit, which is then on no other branch. Rig deletes the branch
  with `git update-ref -d` and the commit that it checked, so a branch that
  moved meanwhile is not deleted.
- **The buffers of the worktree's files are killed**, and so is its project
  if it was made one.
- **`.rig/worktrees` is removed when it is empty**, and `.rig` with it
  when nothing else is in it (29.2).
- **A worktree that another engine uses is left alone.** That engine holds
  the worktree's lock (29.4), and Rig neither removes such a worktree nor
  starts or continues a session in it. An engine takes the lock itself
  before it removes a worktree, and holds it while git runs.
- **Rig looks again before it removes a worktree by itself.** Git is asked
  what the worktree holds, which takes a moment. A session that was started
  there meanwhile, by this engine or by another, keeps the worktree.

### 29.8 After Rig is started again, and a session that is gone

- **A conversation that was open in a window** is brought back by the
  session file (section 14). The file gains the project's root beside the
  session's `root`, so the conversation is in its project again and is
  continued in its worktree. If the worktree's directory has gone, the
  conversation is not brought back.
- **A session that is gone leaves its worktree** when the worktree holds
  work of its own: the conversation was closed, Rig was killed, or the
  conversation was in no window when Rig stopped. The worktree is on the
  list of 29.4 with "no session". `<return>` continues the agent's session
  in it, `s` starts a new one, and `k` removes it.
- **`agent.resume` is unchanged.** It lists the sessions that the agent has
  for the project's root. An agent keeps its sessions by directory, so a
  session of a worktree is continued from the list of 29.4.
- **A worktree that the user removed by hand** has no record any more, and
  is on no list. A session that was working in it fails at its next start,
  and says that its directory has gone.

### 29.9 Options, commands and keys

| Option | Default | What it does |
|---|---|---|
| `agent_worktree` | `ask` | When a session gets a worktree of its own: `ask`, `always` or `never`. A project's settings file may set it. |
| `agent_worktree_setup` | empty | The command line that prepares a new worktree (29.3). A project's settings file may set it, and its line is asked about. |

The commands are `agent.worktrees`, `agent.worktree_show`,
`agent.worktree_new`, `agent.worktree_project` and `agent.worktree_remove`,
with the keys of 29.4 in the list. `agent.new` gains its second argument.
The application menu gains **Tools/Agents/Worktrees**. No key outside the
list is bound, because the prefix for agents and its key menu belong to stage 2
of `doc/SUPERVISION.md`.

### 29.10 Changes elsewhere

- `rig/agent/worktree.py` is new. It runs git, reads and writes the record,
  and holds the pure parts: the names, what a worktree holds, and the lines
  of the list. It imports nothing of the editor's, as `snapshot.py` does.
- `rig/std/agent_worktree.py` is new. It has the options, the commands, the
  list, the task that prepares a worktree, and what happens when a session
  ends.
- `Session` gains `worktree`, the top directory of the worktree that Rig
  made for it, or None. `Session.kept` adds the project's root.
- `rig/std/agent.py`: `agent.new` asks the questions of 29.2, the agreement
  of 9.2 is kept for the project's root, a conversation is brought back
  into its project, `agent.list` shows the branch, and `unsaved` and the
  reading of `agent_unsaved` follow 29.6.
- `rig/agent/tools.py`: `unsaved_buffers` looks at every listed buffer under
  the session's root, and not at the buffers of the session's project alone.
- `rig/std/agent_review.py`: the note about a shared tree follows 29.6.
- Section 23 no longer lists worktrees, and `doc/SUPERVISION.md` names the
  values of `agent_worktree`.

### 29.11 Limits, and what is not in this stage

- **A terminal session has no worktree** (W10).
- **Nothing merges a branch or applies its changes to the project's tree**
  (W6).
- **The file tree and the git panel do not follow a conversation** into its
  worktree (W7).
- **A worktree is under its project's root**, so a file of it that is
  opened is the project's (WORKSPACE 4.5), unless `agent.worktree_project`
  made the worktree a project of its own: a nested root wins. The file
  tree lists `.rig/worktrees`, as ignored.
- **An agent that reads instructions from the directories above its own**
  reads the project's as well as the worktree's. Claude Code reads every
  `CLAUDE.md` from its directory up, so a session in a worktree has the
  project's `CLAUDE.md` twice: the worktree's copy and the project's, which
  may differ by the commits since the worktree was made.
- **A branch that was merged by squashing** has commits that the project's
  branch lacks, so its worktree is not removed by itself. `k` removes it.
- **A system with no file locks** cannot say that another engine uses a
  worktree. This is Windows, where Rig is deferred (section 23), and a
  repository on a file system whose locks do not work. Two engines there
  are not kept apart.
- **An engine that is stopped while it asks about a lock** holds the shared
  lock for longer than the 0.02 seconds that a session waits. A session of
  another engine is then refused with "Another Rig has a session in this
  worktree", and the command works when it is given again.
- **A submodule is not checked out in a new worktree**, as with any `git
  worktree add`. The setup line can do it. Git removes a worktree that has
  submodules only with `--force`, so such a worktree is removed only by
  `agent.worktree_remove`, after a question.
- **A second session in a worktree that was made a project** is asked about
  as in any project, and its worktree is made beside that worktree.

### 29.12 How it is checked

- `tests/test_agent_worktree.py`, the pure parts: the default name, the
  directory of a name, the words for what a worktree holds, and the lines
  of the list.
- The same file, with a real git in a temporary directory and no engine: a
  worktree is made on a new branch at the project's commit; a second one
  gets a second name; a project inside its repository gets the matching
  directory; an existing branch is checked out; the record is read back; a
  commit of the worktree is on its branch in the project's repository; a
  worktree with an uncommitted file, or with a commit that the project's
  branch lacks, is not removed without being asked; a clean and merged one
  is removed with its branch; a worktree of the user's own is never listed;
  a lock that another process holds is seen, and is gone when that process
  is killed.
- The same file, under `HeadlessUI` with the scripted agent: two sessions
  of one project edit the same file and neither sees the other's edit;
  `agent.review` lists each session's own changes; the setup line of a
  project's file is asked about and run; a session that did nothing leaves
  no worktree when it is closed, and one that changed a file leaves its
  worktree; a conversation is brought back into its worktree after a
  restart; the list shows a worktree with no session, and `k` asks before
  it removes one with changes; a worktree whose lock another process holds
  is neither removed, nor given a session, nor continued in.
- By hand, with the owner: two vendors' agents in one repository, each in
  its worktree.
- `ruff check .`, `ruff format .`, `npx --yes pyright`, `python -m
  rig.tools.reevaluate` and `python -m rig.tools.manifest --write`.

### 29.13 As built

Everything in 29.2 to 29.9 is built as it is described. These points were
decided while building.

- **The code** is in two files, as 29.10 says. `rig/agent/worktree.py` runs
  git and imports nothing of the editor's. `rig/std/agent_worktree.py` has
  the options, the commands, the list and the tasks.
- **The record is read again before every command of the list**, because a
  line of the list may be older than its worktree.
- **Which engine uses a worktree is a file lock and not a process number**
  in the record. The rig review found that a number outlives its engine,
  can come to name another process, and cannot be asked about on Windows
  without ending that process. `rig.agent.worktree.lock` takes the lock with
  `flock`, and `rig/std/agent_worktree.py` keeps the descriptors that this
  engine holds.
- **A name is checked before the conversation is made.** A name that cannot
  be a branch, and one whose directory is there already, start no session.
  What only git can refuse, such as a branch that another worktree has
  checked out, leaves the session `failed`, as 29.2 says.
- **A frame that shows another project when the questions have been
  answered** gets no session. A question gives up the command lane, and the
  conversation would be a buffer of the wrong project.
- **Closing a session while its worktree is being made** lets git finish
  and kills the setup line. The worktree then holds nothing of its own, and
  is removed.
- **`agent.worktree_remove` asks a second time when git itself refuses**, as
  it does for a worktree with submodules. A yes removes the worktree with
  `--force`.
- **The list is made again** when a worktree has been made or removed and
  when a session ends. It is not made again when a session changes its state: `g`
  does that.
- **A project that is made from a worktree** is called by the project and
  the directory, as in `rig·claude-2`.
- **The buffer tool that lists unsaved buffers** (section 28) reads every
  buffer and not the project's alone, because the files of a worktree that
  was made a project are that project's buffers.
- **A session uses a worktree when its root is inside it.** This counts a
  session that was started in the project that a worktree was made (29.6),
  which has no worktree of its own, and a terminal session of that project.
  The worktree is then neither removed nor given a second session. The
  engine holds the worktree's lock for such a session too, and starts none
  there while another engine holds it.
- **A preparation that is stopped, or that fails in a way of its own,**
  leaves the session `failed` with the reason, and not in `starting`.
  `agent.restart` then starts the agent in the worktree, without the setup
  line.
- **A session is not started again in a worktree that is being removed.**
  `agent.restart` refuses while git removes the directory.
- **The directory of a worktree is made before git runs**, and it must not
  be there. Of two sessions that ask for one name at the same moment, by
  one engine or by two, one makes the directory and the other is refused.
  Only what a call made itself is taken away when it fails.
- **The lock of a new worktree is taken before its record is written.** A
  worktree with no record is one that no engine lists or removes, so there
  is no moment at which another engine sees a new worktree and finds it
  free. A session whose lock cannot be taken fails with the reason, and its
  worktree is taken away again.
- **A file system with no locks is not read as another engine.** `flock`
  fails there for every file, as on some network mounts. Nothing is held
  then, as on a system with no file locks (29.11).
- **The commit of a new worktree is read when it is made.** The rig review
  found that it was read before the questions of 29.2, so a commit that
  the user made while a question was open was not in the worktree.
  `worktree.add` reads it, and checks again that it holds the project's
  directory.
- **One removal of a worktree runs at a time.** The rig review found that
  `agent.worktree_remove` looked for a removal in progress only before its
  question. A removal that began while the question was open was then
  joined by a second one, which took away the mark of the first while its
  git ran. `_remove` now refuses a worktree that is being removed.
- **A conversation that was brought back holds the lock of its worktree.**
  The rig review found that it held nothing while it rested, so another
  engine removed a worktree with nothing of its own, and the conversation
  could not be continued in place.
- **In a directory for the worktrees of many repositories, each
  repository has its own.** The rig review found that two repositories of
  one name shared `NAME.worktrees` under `agent_worktree_directory`, so
  that a name which one used was refused for the other. The directory's
  name there held a mark of the repository's path. (Since W1 changed,
  each project's worktrees are in its own `.rig/worktrees`, and the
  option is gone.)
- **Asking about a lock keeps no session out.** The rig review found that
  the question took the lock that a session takes, so a session that was
  started during the question of another engine was refused. The question
  now takes a shared lock, and a lock that is refused is asked for a second
  time (29.4).
- **A terminal session takes the lock after it is added to the server**,
  inside the block whose handler lets the lock go. A session that cannot be
  added therefore leaves no lock.
- **A project that cannot be removed with its worktree stays, and the
  message says so.** This happens when a file outside the worktree was
  opened in that project and is not saved.
- **A worktree that was not finished is taken away again**, with the branch
  that was made for it, and the session fails with the reason. This covers
  a `git worktree add` that is killed at its time limit of 5 minutes or
  with its task, and a record that cannot be written. Without its record it
  would be a worktree that Rig never lists.
- **The manifest did not change**, because it lists the public classes and
  no command or option.
- **Making a worktree** of this repository, which has 731 files, took 0.11
  seconds on macOS with git 2.54.

These parts are not built, or not verified.

- No session was run with a vendor's agent. Whether each agent works in a
  worktree as it does in a project, and whether it lists its sessions by
  the worktree's directory, is checked by hand with the owner.
- A terminal session has no worktree (W10).
- Nothing in the protocol or in the Electron frontend changed. The smoke
  test was run because it starts a session with `open_session`, whose
  arguments this stage added to, and because it counts the options that a
  project may set, which are now 22.

## 30. How full the context is, and how much of the plan is left

The owner asked for three things on 2026-12-12:

- "inline with the model dropdown and effort dropdown, show a progress
  wheel that fills as the context for that chat/session fills."
- "there should be another progress wheel below the chat input box,
  right-aligned with it, that shows the amount of tokens left for that
  week's subscription, how much is left for the week total and for each
  model and stuff like that."
- "in the right sidebar, also show context information like this", with a
  picture of a panel that lists what the context holds: MCP tools, system
  tools, messages, the system prompt, skills, the buffer kept for
  compaction and the free space, each with its tokens and its share.

The first is built (30.3). The other two need figures that ACP does not
define, and each vendor's adapter gives a different part of them. This
section says what each adapter gives, what Rig shows of it, and what Rig
shows when a figure is missing.

### 30.1 Decisions

The owner decided U3, U4 and U6 on 2026-12-12 (30.9). The others are the
defaults that this section was written with, and the owner has not
confirmed them.

| # | Decision | Reason |
|---|---|---|
| U1 | Rig shows only figures that an agent reports. It never estimates tokens from the length of text, and it never turns a share of a limit into a number of tokens. | Section 8 already says that Rig shows what it knows of billing and does not guess. No vendor gives the size of a plan's limit in tokens, so "tokens left" can be shown only as a share left. |
| U2 | The plan's limits belong to an account, so Rig keeps them for each profile and not for each session. Every conversation of one profile shows the same plan ring. | Two sessions of Codex draw on one weekly limit. A figure that one session receives is true of the other. |
| U3 | The plan ring shows the limit that is closest to being used up. The menu that a click opens lists every limit. | The owner's decision. One ring cannot show several windows, and the limit that stops work first is the one that matters. |
| U4 | When nothing is known of a plan's limits, the plan ring is grey, and the pointer over it says "Plan: not reported". When something is known but old, the ring is shown with the time of the report. | The owner's decision. A grey ring cannot be taken for a limit that is not used at all, and it shows where the figure will be. |
| U5 | The context panel is at the top of the options sidebar while the focused window shows a conversation, with the outline under it. | The owner asked for the right sidebar, which is the options sidebar. The outline of a conversation (10.6) stays useful beside it. |
| U6 | The parts of the context are shown only when an agent reports them. Until then the panel shows the total, the size and the free space. Rig does not ask the authors of an adapter to send them. | U1, and the owner's decision. No adapter reports the parts today (30.2). |

### 30.2 What each adapter gives

These were read from the code of the adapters that are installed on the
owner's machine on 2026-12-12: `claude-agent-acp` 0.114.0 and `codex-acp`
2.14.1. No figure in this table has yet been seen in a live session.

| Figure | Claude (`claude-agent-acp`) | Codex (`codex-acp`) | Antigravity (`agy acp`) |
|---|---|---|---|
| Tokens in the context, and its size | `usage_update`: `used` and `size`. The size is the window at which Claude Code compacts, which can be smaller than the model's limit. | `usage_update`: `used` and `size`. | Not known. |
| The plan's limits | One window at a time. A `usage_update` can carry `_meta["_claude/rateLimit"]`, Claude Code's last rate-limit event: `rateLimitType` (`five_hour`, `seven_day`, `seven_day_opus`, `seven_day_sonnet` and others), `utilization`, `resetsAt` and `status`. The adapter keeps sending the last one until another replaces it. | All windows. The agent capability `quota` offers the request `quota/status`, and the agent sends the notification `quota/status_update` when the figures change. Both carry `pools`. Each pool is one limit, such as the plan's or a model's own, and has `meters`. Each meter is one window, such as five hours (`PT5H`) or a week (`P7D`), with `usedPercent` and `resetsAt`. A pool of credits has a meter with `remaining`. | Not known. |
| The parts of the context | Not sent. The Claude Agent SDK can give them (`getContextUsage`: categories, each MCP tool, the memory files), but the adapter uses that call only to learn the size of the window. | Not sent. | Not known. |
| The cost | `usage_update`: `cost`, which Rig marks as the agent's own figure in its tooltip (13). | Not sent. | Not known. |

Two more sources exist. A terminal session of Claude reports the share of
its five-hour and seven-day limits through its status line (15.4). The
SDK also has a call that gives every window of the plan at once
(`usage_EXPERIMENTAL_MAY_CHANGE_DO_NOT_RELY_ON_THIS_API_YET`), but the
adapter does not offer it to a client, and its name says that it may
change.

`quota/status` and `quota/status_update` are marked unstable in the ACP
code that `codex-acp` bundles. The adapter sends updates only after the
client has asked for `auth/status`, which Rig already does (8).

### 30.3 The ring of the context, in the input cell

This part is built.

- The row inside the input cell ends with a ring after the effort. The arc
  starts at the top and goes clockwise, as far as the share of the
  context that is used.
- The pointer over the ring shows "Context: 53k of 200k tokens (26%)".
- From 80% the arc has the colour of a warning.
- There is no ring until the agent has sent a `usage_update`.
- The engine gives the ring as an item of the cell's row of information:
  `{"text": "", "meter": 0.265, "title": "..."}`. A `meter` is a share
  from 0 to 1. The Electron frontend draws an item with a `meter` as an
  SVG ring, and the terminal frontend, which draws no cell, ignores it.
- `Session.cell_info` adds the item, and the session sets the cell's
  information again when a `usage_update` arrives.

### 30.4 The ring of the plan, in the input cell's row

The ring is last in the cell's row, after the ring of the context, with
its percentage beside it ("17%"); it was under the cell's border until
doc/CONSISTENCY.md stage 4, where it could be cut off. It shows the share
used of the limit that is closest to being used up (U3). A grey ring has no
figure beside it.

- Its arc is the share used, as the context ring's is. At 80% it has the
  colour of a warning, and when a limit is used up it has the colour of an
  error.
- The pointer over it shows the limit and when it resets: "Weekly limit:
  62% used, resets Thursday 09:00". When the report is older than one
  hour, the time of the report is added: "as of 11:40".
- A click opens a menu with one line for each limit that is known, such as
  "5-hour: 42% used, resets 15:40", "Weekly, all models: 18% used",
  "Weekly, Opus: 62% used" and "Credits: 120 left". The menu also has
  "Ask again", which calls `quota/status` where the agent offers it. A
  frontend that shows no menus prints the same lines as a message.
- With nothing known, the ring is grey, with no arc, and the pointer over
  it says "Plan: not reported" (U4). A click then shows the same
  words, and "Ask again" where the agent offers `quota/status`.

The figures come from these sources, and the newest figure for a window
replaces an older one:

1. `quota/status`, which Rig asks for once after `initialize` when the
   agent offers the capability `quota`, and again on "Ask again".
2. `quota/status_update`, whenever the agent sends it.
3. `_meta["_claude/rateLimit"]` on a `usage_update`. Each window that it
   lists in `unifiedWindows` becomes a meter of the pool `claude`, named by
   its type, and so does the window that it names in `rateLimitType`. The
   adapter sends it only during a turn, so the ring is grey until the
   conversation's first answer.
4. The status line of a terminal session of Claude (15.4), which gives the
   five-hour and the seven-day window.

A new module, `rig/agent/quota.py`, keeps the figures for each profile
(U2). It has no knowledge of a session or of the editor. A `Pool` has an
identifier, a label and its `Meter`s. A `Meter` has an identifier, a label,
a window, the share used, the amount left, the unit and the time it resets.
`acp.py` reads the answer and the notification into these records, as it
reads `auth/status`. The labels are the agent's when it sends them. When
it sends none, Rig names a window by its length, "5-hour" or "Weekly", and
a Claude window by its type, "Weekly, Opus".

The ring is the last item of the right side of the cell's `info`. It has
the same shape as the context ring's item, its percentage as its `text`,
with a `command` that opens the menu (`agent.quota`). The cell's `below`
is empty in a conversation; it stays in the protocol.

### 30.5 The context panel, in the options sidebar

While the focused window shows a conversation, or the conversation's
input cell has the keyboard, the options sidebar is split. The context
panel is at the top, and the outline of the conversation is under it.

The panel shows these rows, from the top:

1. The heading "Context".
2. "26% used" at the left, and "53k / 200k" at the right.
3. A bar of the whole window. Each part that the agent reports has a
   segment in its own colour, and the rest is the free space.
4. One row for each part that the agent reports, with a square of its
   colour, its name, its tokens and its share. A part that has parts of
   its own, such as the MCP tools, can be opened to list them.
5. The free space, with its tokens and its share.
6. The cost, when the agent reports one, with a tooltip that says it is the agent's own figure (doc/CONSISTENCY.md, stage 1).

No adapter reports the parts today (30.2). So, until one does, the panel
has rows 1, 2, 3 and 5. Row 4 is then the line "Claude does not say what
the context holds", with the agent's title in place of "Claude" (U6).

The "Auto-compact at" choice of the owner's picture is shown only when the
agent offers it as an option of a session. No adapter offers it today.

The panel is drawn by the frontend from a new redraw event, `context`, as
the outline is drawn from `outline`:
`["context", {"title", "used", "size", "parts", "cost"} or null]`.
`title` is the agent's, for the line of row 4. `used` and `size` are
`null` until the agent has said them. `parts` is a list of `[name, tokens,
parts]`, where the last item is the list of the part's own parts, which
may be empty. The event is `null` while the options sidebar is hidden,
and while the focused window shows no conversation.

For the parts to appear, an adapter must send them. The least change to
`claude-agent-acp` would put the answer of `getContextUsage` in
`_meta["_claude/contextUsage"]` of a `usage_update`, as it already puts
the rate limit there. The owner decided that Rig does not ask for this
(30.9). If an adapter comes to send the parts, Rig reads them then.

### 30.6 Changes elsewhere

- `rig/agent/acp.py` reads the capability `quota`, the answer to
  `quota/status`, the notification `quota/status_update` and the `_meta`
  of a `usage_update`.
- `rig/agent/hooks.py` gives the figures of the status line to
  `rig/agent/quota.py`, as well as to the status bar.
- The header of a conversation stops saying "Plan limit: not reported"
  once a figure is known. It then says "Plan: 18% of the week used".
- A field's information gains `below` (30.4), and an item gains `meter`
  and `title` (30.3). `doc/ENGINE.md` describes both.
- The protocol gains the redraw event `context` (30.5). `doc/WORKSPACE.md`
  section 5.6 describes the split of the options sidebar.
- The terminal frontend draws neither ring nor panel. Its status bar
  keeps `ctx 53k/200k`, and gains the plan's figure in the same place as
  a terminal session's `5h 42% · 7d 18%`.

### 30.7 Facts to verify

| # | Fact | How |
|---|---|---|
| F23 | `codex-acp` answers `quota/status` for an account that is signed in with ChatGPT, and sends `quota/status_update` after a turn. | It answers: on 2026-12-12, with no session open, it gave the pool `codex` with a five-hour and a weekly window and the pool `credits` with a balance (`tests/test_agent_quota.py` keeps the answer). The update after a turn is not yet seen. |
| F24 | `claude-agent-acp` puts `_claude/rateLimit` on a `usage_update` for a session on a Claude plan, and `utilization` is a share from 0 to 1 and not a percentage. | Verified on 2026-12-12 with 0.114.0 and a Max plan. The event comes during a turn and not before one. It named `seven_day` with no `utilization` of its own, and gave the use in `unifiedWindows.seven_day.utilization`: 0.1, when `/usage` said 11%. It does not answer `quota/status`. `tests/test_agent_quota.py` keeps the event. |
| F25 | Antigravity reports a `usage_update`, or any of the plan's limits. | A session of `agy acp`. |
| F26 | A `usage_update` of `codex-acp` carries a `size` that is the model's window. | The same session as F23. |

### 30.8 Stages

1. The context ring. This is built (30.3).
2. The plan ring, from the four sources of 30.4, with the menu and the
   header. This is built (30.10).
3. The context panel with the total, the size and the free space. This
   is built (30.11).
4. The parts of the context, once an adapter sends them.

### 30.9 The owner's answers

The owner answered three questions on 2026-12-12.

1. Asked whether Rig should ask the authors of `claude-agent-acp` to send
   the parts of the context (30.5), the owner said "no" (U6).
2. Asked which limit the plan ring shows, the owner chose "closest to
   running out" over always the weekly limit (U3).
3. Asked what the plan ring shows with no figure, the owner chose "grey"
   over no ring at all (U4).

### 30.10 As built: the plan ring

- `rig/agent/quota.py` keeps the figures of each profile, names the
  windows, and makes the ring's item and the menu's lines. Its listeners
  are kept by the name of the module that listens, so that a module that
  is loaded again replaces its own; `rig/std/agent.py` listens, and has
  each conversation of the profile show the figures again.
- `rig/agent/acp.py` reads the capability `quota`, the answer to
  `quota/status` and the notification `quota/status_update` into `Quota`,
  `Pool` and `Meter`, and Claude's `_claude/rateLimit` into the `Meter`s
  on the `Usage`, one for each window that it lists in `unifiedWindows`
  and one for the window that it names. A window with no use known is
  left out unless it is over its limit. A share is kept from 0 to 1.
  Claude's `utilization` is a share (F24); a figure over 1 is still taken
  for a percentage.
- A session asks `quota/status` once after `initialize`, as its own task,
  so that the session opens while the agent finds its figures; it waits
  30 seconds at most. `agent.quota` asks again from the menu.
- A terminal session of Claude gives its five-hour and seven-day figures
  to the same store, under its profile's name.
- The cell's `below` row holds the ring. The frontend positions the row
  under the cell's border, out of the flow of the text, and the cell has a
  margin under it to make room. (Since doc/CONSISTENCY.md stage 4 the ring is in
  the cell's row instead, with its percentage, and `below` is empty.)
- The header says "Plan: Weekly 40% used", the window closest to being
  used up, once a figure is known.
- Tests: `tests/test_agent_quota.py` (the reading of the reports, the
  names, the ring and the lines), two tests in `tests/test_agent.py` with
  the scripted agent's script `quota` and its turns `quota` and
  `ratelimit`, `frontend/test/field.test.ts`, and the smoke check that the
  grey ring is under the cell at its right, with a pointer.

### 30.11 As built: the context panel

- `Session.context_info()` gives what the panel shows: the agent's title,
  `used` and `size` from the last `usage_update`, no `parts`, and the
  cost as the status bar writes it, "$0.42" (and since doc/CONSISTENCY.md stage 1, with its tooltip in `cost_title`). A conversation's
  buffer holds it in its local `context_info`.
- `rig/workbench.py` sends the event `context` from that local of the
  buffer of the window that the status bar describes, as it sends
  `outline`, and only when it has changed. A usage update redraws the
  frames, so the panel follows the agent's figures.
- `frontend/src/renderer/contextpanel.ts` draws the panel. Its pure
  function `contextRows` works out the lines: "27% used" and "53k / 200k",
  the bar, a row for each part, what no part covers as a segment in the
  accent's colour, and the free space. With no parts it adds the line
  "Claude does not say what the context holds". Before the agent has said
  anything, its only line is "Claude has not said how full the context
  is". The parts have six colours; a seventh part has the first's again.
- The panel is above the outline in the options sidebar, as tall as what
  it holds, and hidden while the event is `null`.
- Tests: `frontend/test/contextpanel.test.ts`, the test of the event in
  `tests/test_agent.py`, and a smoke check that the panel is shown above
  the outline while a conversation is on show.

### 30.12 Claude's `/usage`

Claude's adapter does not answer `quota/status`, and it sends its
rate-limit event only during a turn, with one or two windows in it (F24).
Until a conversation's first answer, its plan ring was grey. The owner
asked on 2026-12-12: "run /usage at startup to fill the plan ring".

- `/usage` is a command of Claude's that runs no model and costs nothing.
  Its answer lists every window of the plan, the models' own among them,
  as Markdown: `**Weekly · all models** — **11%** · Resets Dec 17, 8:00
  AM CST`.
- `rig/agent/usage.py` starts the adapter on its own, out of sight, in
  the directory `usage` of Rig's cache, and not in a project, so that the
  session is not among the project's sessions to continue. It sends
  `/usage` in a new session, closes the session, and stops the process. It
  gives up after 30 seconds. `meters` reads each line of that shape into a
  meter: "5-hour limit" is `five_hour`, "Weekly · all models" is
  `seven_day`, and "Weekly · Fable" is `seven_day_fable`, labelled
  "Weekly, Fable". The time that a window resets is in this machine's
  zone, in which the adapter writes it. A line of another shape is passed
  over.
- It is run for a profile whose command is `claude-agent-acp`, when the
  first of its conversations starts in an engine. That is at startup for
  the conversations that Rig continues (section 14). It runs again on
  "Ask again" in the menu of the plan ring, and not for the profile's
  other conversations. One run at a time is made for a profile.
- Its answer is a full report of Claude's windows: it replaces those that
  were kept. A rate-limit event during a turn then replaces the window
  that it names, as before.
- This starts an agent without a turn of the user's. It sends no prompt to
  a model, reads no project, and is the owner's decision (R6).
- Verified on 2026-12-12 with `claude-agent-acp` 0.114.0: the windows
  "Weekly, all models" at 11% and "Weekly, Fable" at 17%, as Claude's own
  `/usage` said.
- Tests: `tests/test_agent_usage.py` keeps that answer and reads it, and a
  test in `tests/test_agent.py` runs the scripted agent under the
  adapter's name.


## 31. Attaching files and pictures, and pasting them

The owner asked for two things on 2026-12-13:

- "input box for chat sessions should show a "+" button that allows for
  the attachment of images and files (pdfs, md, etc.)"
- "if an image or file is on the clipboard, allow it to be pasted by C-y
  in the chat session input box"

Both were first built to put tokens in the input cell. The owner then
asked for none (31.6): what is attached is shown as a preview over the
cell, and is sent with the prompt.

### 31.1 Decisions

The owner has not confirmed these. They are the defaults that this section
was written with.

| # | Decision | Reason |
|---|---|---|
| AT1 | The row of the input cell begins with a button that has the icon `plus` and the tooltip "Attach files". A click runs `agent.attach`. It is there whenever the cell is, before the mode. | Where the owner asked for it. The icon is the set's own (INTERFACE I1), and a button with only an icon has a name for a screen reader (INTERFACE 10). |
| AT2 | `agent.attach` asks for files with the system's own dialog, which may choose several, of any kind. A frontend that has no such dialog is asked in the prompt area, with the completion of file names, for one file, as `agent.add_file` asks. To choose nothing does nothing. | The dialog is what the owner expects of a "+" in a chat. The terminal frontend has the prompt area. |
| AT3 | A token that names a picture (PNG, JPEG, GIF or WebP, by the ending of its name) is sent as an `image` block with its bytes and its address, when the agent has the prompt capability `image` and the file is at most 3.75 MiB, which is 5 MiB as base64. Any other file, and a picture that is too big or that the agent does not take, is a `resource_link`, as today. A PDF and a Markdown file are links, and the agent reads them itself. | Every agent must take a link, and one that reads a picture with a tool may scale it down. A picture that is sent is seen by the model at once. 5 MiB is the most that Claude's API takes for one picture. |
| AT4 | `C-y` in the input cell is `agent.yank`. It asks the frontend for the clipboard as files, then as a picture, then as text, and takes the first that it has. Files are attached. A picture is written as a PNG file, `pasted-1.png`, and is attached. Text is yanked as `yank` does, from the kill ring and the clipboard (KILLRING.md). | Files come first, because a file that is copied in a file manager is on the clipboard as its icon and its name too. |
| AT5 | A pasted picture is written to a folder of the session's own, which is removed when the session ends. It is called by its name, `pasted-1.png`, in the conversation and in the block that is sent, and not by its path. | The picture must still be there when a queued prompt is sent. Its path is of no use to anyone. |
| AT6 | The menu's Paste, and `s-v` on a Mac, still paste text only. | The owner asked for `C-y`. A follow-up can send them to `agent.yank` in the cell. |

### 31.2 The protocol (ENGINE 4.3 and 4.5)

- An item of a field's row may have `"symbol"`, the name of an icon of the
  frontend's set, which is drawn in place of its text. Its `"title"` is its
  name, for the pointer and for a screen reader.
- `clipboard.get(which, formats)` may ask for `"files"` and `"image"` as
  well as `"text"`. The reply has the first of `formats` that the clipboard
  holds: `{"files": [path, ...]}`, `{"image": {"data": base64, "mime":
  "image/png"}}`, or `{"text": ...}`. A frontend that knows only text
  answers with text, which the engine takes as it is.
- `ui.choose_files(options)` is a request from the engine to a frontend
  with the capability `choose_files`. `options` has `"title"`. The answer
  is a list of absolute paths, or null when nothing was chosen.

### 31.3 Changes

- `rig/agent/context.py`: `Prompt` has `pasted`, the files that are kept
  under a token, and `blocks` takes `images`, whether the agent takes
  pictures. `file_block` makes an `image` block or a link (AT3).
- `rig/agent/session.py`: the row begins with the button (AT1); the
  session keeps its pasted pictures and their folder (AT5).
- `rig/std/agent.py`: `agent.attach` (AT2) and `agent.yank` (AT4), which
  `C-y` runs in the input cell.
- The Electron frontend: the symbol of a row's item; `ui.choose_files`
  with the system's dialog; `clipboard.get` with files and pictures, read
  in the main process.
- `rig/frontends/session.py`, which the terminal frontend and the tests
  use, answers `clipboard.get` with files and a picture when it has them.

### 31.4 How it is checked

- Unit: `tests/test_agent_context.py` for the image block and its limits,
  and for a pasted token; `frontend/test/field.test.ts` for the symbol;
  `frontend/test/clipfiles.test.ts` for reading the names of copied files.
- Integration: `tests/test_agent.py` attaches with the dialog and without
  it, and pastes files, a picture and text with `C-y`.
- By hand, on a Mac: copy a file in the Finder and a screenshot, and paste
  each into the cell with `C-y`; click the button and choose a PDF and a
  picture.

### 31.5 Previews over the input cell

The owner asked on 2026-12-13: "if the user pastes a file or image or
attaches a file or image, I want a miniature preview of it to be shown
above the input box, with a small x button to remove it".

| # | Decision | Reason |
|---|---|---|
| AT7 | Over the cell's border, at its left, is a preview of each file that is attached (31.6), and then of each file that a token typed in the words names, once each. A selection's token has none. | One glance says everything that will be sent. |
| AT8 | A picture's preview is the picture, cut to a square 3.5em high. Any other file's is its icon from the file tree's set and its name, as high. The pointer over a preview shows the file's name in the project. | One glance says what is attached. A PDF's first page would need the viewer for each preview. |
| AT9 | Each preview has a small x at its top right corner, which runs `agent.detach`: with the path of a file that is attached, it takes the file out; with a typed token, every place that the token is written is taken out of the cell, with the space after it. The x is a button whose name is "Remove notes.md", and its click is 24 pixels square (INTERFACE K7). | What the owner asked for. |
| AT10 | The session registers each picture that it previews as a resource of the editor, once, and lets go of them when it ends. | The cell is drawn again at each key; the picture is sent to a frame once. |

- `rig/agent/context.py`: `attached_files` lists the files that the
  tokens of a text name. `Session.previews` makes the items, and the cell's
  `on_change` sets them as the minibuffer's `above` (ENGINE 4.3).
- The Electron frontend draws them in `view.ts` (`previewTile`); the
  terminal frontend has no cell, and shows the tokens as it did.
- Tests: `tests/test_agent_context.py` for `attached_files`;
  `tests/test_agent.py` for what the frontend is told, the x, and a token
  deleted by hand; `frontend/test/field.test.ts` for reading the
  previews; a smoke check that the previews are over the cell, that the
  picture loads, and that an x removes one.

### 31.6 No tokens for what is attached

The owner said on 2026-12-13, of a picture that was pasted: "I don't need
the "@pasted-1.png" text, just show the image and make it available to
the model".

| # | Decision | Reason |
|---|---|---|
| AT11 | The button, `C-y` and `agent.add_file` put nothing in the words. The session keeps a list of the files that are attached to the prompt that is being typed, and the previews show it. A token that is typed is still read as before (12.1). | The owner's decision, made for a pasted picture and taken for every file that is attached, so that there is one way to attach. |
| AT12 | When the prompt is sent, what is attached comes first in its blocks, in the order that it was attached, and the words after. A file that is attached and named by a typed token too is sent once, and the token stays in the words. | A picture does best before the words about it. The words still read as they were typed. |
| AT13 | A prompt may be only what is attached, with no words. The conversation shows the line "Attached: notes.md" under the prompt's words, or in their place, for each file that it does not draw as a picture (AT16). | Nothing is sent that is not shown (12.1). |
| AT14 | Sending the prompt empties the list. `agent.unqueue` brings back a queued prompt's attachments with its words. `M-p` brings back the words alone: the history is of text. | A queued prompt keeps its files. The history list is shared with the prompt area, which has no previews. |
| AT15 | Where there is no input cell, the list is kept for the next prompt, which the prompt area asks for. | The terminal frontend can attach too, with no previews; the message says what was attached. |

- `Prompt` has `attached` and `names`; `Session` has `attachments`,
  `attach`, `detach` and `show_previews`. `agent.detach` takes a path or a
  token.
- Tests: `tests/test_agent_context.py` for the order of the blocks and the
  line under the words; `tests/test_agent.py` for each way to attach, a
  picture sent with no words, the x, and a prompt taken back.

### 31.7 Pictures in a prompt that was sent

The owner asked on 2026-12-14 to "show the image in miniature instead of
saying 'attached:pasted-1.png'".

| # | Decision | Reason |
|---|---|---|
| AT16 | Each picture that was attached to a prompt (PNG, JPEG, GIF or WebP, by the ending of its name) is drawn in miniature in the prompt's message, on its ground, under its words, all on one line. The "Attached:" line (AT13) names only the other files. Each picture is the row text `[pasted-1.png]`, its file's name between brackets, and an inline object stands in its place: `{"image": resource, "alt": name, "miniature": true}` (ENGINE 4.3). | What the owner asked for. The name is the one that the preview over the cell showed (AT8). |
| AT17 | The Electron frontend draws a miniature as it draws the preview over the cell: cut to a square 3.5em high (`--rig-attachment-size`). A click on it, or `RET` on it, shows it enlarged, as I6 says. The terminal frontend shows the name between brackets. | The picture looks the same before and after it is sent (P3). The terminal frontend shows what is there in the same words (PL2). |
| AT18 | The conversation keeps a copy of each picture, as it keeps a file that a tool read (I4). When a conversation is loaded, a picture in a message of the user's is drawn in miniature in that message too. A queued prompt still names its pictures in its line. | A pasted picture is removed when the session ends, and the copy keeps the conversation whole until then. |

- `rig/agent/context.py`: `Prompt.pictures`, and `Prompt.shown` takes the
  pictures that are drawn and leaves them out of the line.
- `rig/agent/transcript.py`: `Transcript.user` takes the pictures, and
  `_user` draws them. `Session._send` keeps them with `keep_file`.
- The Electron frontend: the class `rig-image-miniature` in `view.ts` and
  `styles.css`.
- Tests: `tests/test_agent_context.py` for the line,
  `tests/test_agent_transcript.py` for the drawing and a loaded prompt,
  and `tests/test_agent.py` for what the frontend is told and for a click
  that enlarges a picture.

## 32. Background tasks of agents

The owner asked on 2026-12-14 (ALG-227): "have the agent mode display a
progress bar for background tasks. preferably with information on their
cpu/gpu/ram consumption and ETA. we need visibility into all background
tasks."

An agent often starts work that goes on after its tool call has ended: a
test suite, a build, the smoke test, a server. Today the conversation shows
such work only as a tool call's line, such as "Ran 2 commands". The user
cannot see what runs, how far it has come, what it costs the machine, or
when it will end.

Status: built (ALG-227), in the four stages of 32.11. 32.13 says how what
was built differs from what is described before it.

### 32.1 Decisions

The owner answered the questions of ALG-227 on 2026-12-14. BT1 to BT5 are
those answers. The others are my defaults, which the owner has not
confirmed.

| # | Decision | Reason |
|---|---|---|
| BT1 | The tasks are listed in a panel of the options sidebar, under the outline. Each task that Rig can tie to a tool call also has a line under that tool call in the conversation. | The owner's answer. The panel is the one place that lists every task. The line is where the user looks while they read the conversation. |
| BT2 | Rig finds the tasks in the processes under each agent's process. It does not offer the ACP capability `terminal`, and does not run the agents' commands itself. | The owner's answer. The agents keep their own tools for commands, and `client_capabilities` is not changed (32.2). |
| BT3 | The time left is guessed from how long the same command took before, when its own output does not say how far it has come. A task whose output says so has a bar from that. | The owner's answer. Most commands print nothing that Rig can read, and most of an agent's commands run many times. |
| BT4 | Each task has a button that stops it. | The owner's answer. |
| BT5 | The GPU is shown as the whole machine's use, once, at the top of the panel. | The owner left the default. The use of the GPU by one process cannot be read on macOS without the rights of the administrator. |
| BT6 | The panel lists the tasks of every session of every project, grouped by session. A group's heading names the session and, when it is not the current project's, the project. | The owner asked for "all background tasks". |
| BT7 | A task is a shell that an agent started with `-c` (`sh`, `bash`, `zsh`, `dash`, `fish`), with every process under it. Its figures are the sums over those processes. A task is listed once it has run for a second. | Claude Code and Codex both run each command in a shell with `-c` (32.2). A command that ends within a second is not worth a row (INTERFACE F5), and a hook of Rig's own ends within that. |
| BT8 | A task that Rig has seen is followed while its process lives, even when it is no longer under the agent's process: after its session has ended, for example. | A server that outlives its session is a task that the user most needs to see. |
| BT9 | Stopping a task asks nothing. The message after it says what was stopped. | A command can be run again, so nothing is lost that cannot be had back (INTERFACE F6, P7). |
| BT10 | Rig reads the processes with `ps`, and the GPU with `ioreg` on macOS and `nvidia-smi` on Linux. It adds no package to its dependencies. On Windows the panel says that Rig cannot list the processes there. | `pyproject.toml` has no dependencies, and `psutil` would be the first, with code that is compiled. `ps -A` takes 40 ms on the owner's machine. |
| BT11 | The word is "background task", added to the glossary of CONSISTENCY 7. The panel's heading is "Background tasks". | The owner's own words. "Command" means a command of Rig's in the interface, and "process" speaks of Rig's workings (INTERFACE W7). |

### 32.2 How Rig finds the tasks

Rig starts each agent as a child process (`Session.pid`). Under it are the
agent's own program, its MCP servers, and a shell for each command that it
runs. On the owner's machine the tree of a Claude session is this:

```
node claude-agent-acp                 Session.pid
└── claude --output-format stream-json …
    ├── /bin/zsh -c source …/snapshot-zsh-….sh … && eval 'npm test' < /dev/null && pwd -P >| …
    │   └── node …/npm test
    │       └── …
    └── node some-mcp-server
```

`codex-acp` runs a command as `bash -lc 'npm test'`, inside `sandbox-exec`
on macOS.

- **Sampling.** Every two seconds, while any session is alive or a task is
  followed (BT8), Rig runs `ps -A -o pid=,ppid=,pcpu=,rss=,etime=,time=,args=`
  in the background and reads its output. A line that does not begin with
  the six numbers continues the line before it, because a command's
  arguments can hold a newline.
- **The tasks.** Under each live session's process, the topmost processes
  that are shells with `-c` are the tasks (BT7). A process under a task is a
  part of it, even when it is a shell too.
- **The command.** The command is read back out of the shell's arguments:
  the word after `eval` for Claude Code, and what follows `-c` (or `-lc`)
  otherwise, unquoted with `shlex`. A task is named by its command.
- **The tool call.** A task is tied to a tool call of its session whose kind
  is `execute` and whose title, without the backticks that
  `claude-agent-acp` puts around it, is the task's command. The latest such
  call is taken. Once a task is tied, it stays tied. A task that is tied to
  no tool call is still listed.
- **Its output.** When the tool call's text says `Output is being written
  to: PATH`, which Claude Code says of a command that it runs in the
  background, Rig reads the last 4 KiB of that file at each sample. For a
  tool call of `codex-acp`, the output is what the tool call's updates sent
  (`Entry.terminal`).
- **The end.** A task ends when its shell is no longer in the table.

### 32.3 The figures

| Figure | How it is worked out | Written |
|---|---|---|
| CPU | The CPU time (`time`) of each process of the task, less what it was at the sample before, over the time between the samples, summed over the task. A process that is new since the last sample counts with its `pcpu`. One core is 100%. | "CPU 140%" |
| Memory | The resident memory (`rss`) of the processes of the task, summed. | "312 MB", "1.2 GB" |
| Time run | The shell's `etime`. | "1m 20s", as `transcript.elapsed` writes the length of a turn. |
| Progress | The last of these in the last five lines of the output: a percentage, `[ 45%]` or `45%`, or else a count between brackets, `[12/40]` or `(12/40)`. A bare `12/40` is not read, because a date or a path has that shape. | "45%" |
| Time left | From the progress, when there is one and the task has run 5 seconds: the time run times (1 − p) / p. Otherwise from the earlier runs (BT3): the median of the last five runs of the same command, less the time run. | "about 40s left" |
| GPU | The whole machine's: `Device Utilization %` of `ioreg -r -d 1 -c IOAccelerator` on macOS; `nvidia-smi --query-gpu=utilization.gpu` on Linux, or `gpu_busy_percent` of a card in `/sys/class/drm`. Read at each sample. | "GPU 23%" |

- **The earlier runs.** When a task ends, its time run is kept under its
  command, with the spaces in the command made single. The last five runs
  of each command are kept, for the 200 commands that ran last, in
  `agent-tasks.json` in Rig's cache directory (`paths.cache_dir()`), which
  is written at most once in ten seconds.
- **The bar.** A task with progress has a bar of that share. A task with
  earlier runs and no progress has a bar of the time run over the median,
  which stops at 99%: the bar is a guess, and the words say so ("about").
  A task that has run longer than the median says "longer than the usual
  2m", and its bar stays at 99%. A task with neither has no bar, and says
  only how long it has run.

### 32.4 The panel

The panel is in the options sidebar, under the outline (WORKSPACE 5.6). It
is shown while any session is alive or any task is followed, and hidden
otherwise. The terminal frontend has no sidebars, and lists the tasks with
`agent.background_tasks` (32.7).

From the top:

1. The heading "Background tasks", with a count of the tasks at its right
   in `dim` while there is one (T3: the count is not bold, because it does
   not need attention).
2. "GPU 23%", at the right of a line of its own, in `dim`, with the tooltip
   "The whole machine's use of the GPU". Left out where the GPU cannot be
   read, and while there is no task.
3. A group for each session that has a task, in the order of the
   sessions: a heading in `dim`, "claude<2>", or "claude<2> · other-project"
   for a session of another project. A task that is followed after its
   session ended (BT8) is in a group "Ended sessions".
4. Two lines for each task:
   - its command, cut at its end, with the whole command in its tooltip
     (T6), and at its right a button with the icon `stop` and the tooltip
     "Stop npm test";
   - its figures in `dim`, small, with tabular figures (T4): "CPU 140% ·
     312 MB · 1m 20s · about 40s left". Under them is its bar, when it has
     one: 3 pixels high, its track in `divider`, its fill in `info`.
5. With no task: "No background tasks" (INTERFACE X5).

On Windows the only line is "Rig cannot list processes on Windows".

A click on a task's command shows its conversation, with the cursor on its
tool call (`agent.show_background_task`). A click on the stop button runs
`agent.stop_background_task` with the task's process (32.5). The panel is
as tall as its rows, up to a third of the sidebar, and scrolls beyond that.

### 32.5 Stopping

`agent.stop_background_task` sends `SIGTERM` to every process of the task,
from the shell down, and `SIGKILL` to those that still live three seconds
later. The message says "Stopped npm test". The engine stops only a process
that is a task in its last sample, so that a frontend cannot name any
other. Given no process, the command asks for a task in the prompt area,
with each task's command as a choice. That is the way from the keyboard and
from the terminal frontend (INTERFACE P2).

The agent sees its command end as if it had failed. Claude Code says so in
its next turn, and the user's message is the place to say why.

### 32.6 The line under a tool call

A tool call that a task is tied to has a line under it while the task
runs: "Running · CPU 140% · 312 MB · 1m 20s · about 40s left". It is drawn
as the line that says how long a turn took (`Entry.took`), above that line
when there is one, and is not in the conversation's text. It goes when the
task ends. Under the line of a group of tool calls that is folded, each
task of the group has a line that names its command: "Running npm test ·
CPU 140% · …".

### 32.7 The protocol and the commands

Engine to frontend, in `redraw`:

`["background", {"heading", "count", "gpu", "gpu_title", "groups", "empty"} or null]`

- `groups` is a list of `{"title", "rows"}`, and a row is `{"id", "name",
  "title", "detail", "bar", "stop", "session", "tool"}`. `id` is the shell's
  process, `name` the command as the row shows it and `title` the whole of
  it, `detail` the line of figures, `bar` a share from 0 to 1 or `null`,
  and `stop` the stop button's tooltip. `session` and `tool` name the
  conversation and the tool call that a click shows, or are `null`.
- `empty` is "No background tasks", or the line for Windows, while there is
  no task, and `null` otherwise.
- The event is `null` while the options sidebar is hidden, and while no
  session is alive and no task is followed. It is sent again when the
  sample changes it, which is at most every two seconds.

Commands:

| Command | Does |
|---|---|
| `agent.background_tasks` | Lists every task, with its figures, as the choices of the prompt area, in both frontends. The one chosen is shown in its conversation. |
| `agent.stop_background_task` | Stops a task (32.5). |
| `agent.show_background_task` | Shows a task's tool call in its conversation: what a click on a row runs. |

### 32.8 Changes elsewhere

- `rig/agent/background.py`, new: the reading of `ps`, `ioreg` and
  `nvidia-smi`, the tasks, the figures, the earlier runs, and the sampler.
  Everything but the sampler is a pure function, tested without a process.
- `rig/std/agent.py`: the commands, and the start of the sampler with the
  first session.
- `rig/workbench.py`: the event `background`.
- `rig/agent/transcript.py` and `rig/agent/session.py`: the line under a
  tool call (32.6).
- The Electron frontend: `backgroundpanel.ts`, with a pure function that
  works out the rows; the symbol `stop` in `icons.ts`, which the set did
  not have.
- `doc/WORKSPACE.md` 5.6 and the table of redraw events,
  `doc/INTERFACE.md` L1 (the options sidebar now holds something of every
  project), and the glossary of `doc/CONSISTENCY.md` 7.

### 32.9 Limits

- A command that an agent runs in some other way than through a shell with
  `-c` is not found. Claude Code's own search (`rg`) is such a command, and
  it ends within a second.
- An MCP server that an agent starts through a shell with `-c` is listed
  as a task. None of the servers that the owner uses starts so.
- A task is tied to its tool call by its command. Two tool calls with the
  same command, of which the earlier still runs, cannot be told apart, and
  the later is taken.
- The figures are two seconds old at most. A task that ends within two
  seconds of its first second may not be seen.
- The time left from earlier runs is wrong for a command whose length
  changes with its input, such as a test run of one file and then of all.
  The command is the same only when its words are.

### 32.10 Facts to verify

| # | Fact | How |
|---|---|---|
| F27 | `claude-agent-acp` titles a Bash tool call with its command in backticks. | A session that runs a command; the log of the session. |
| F28 | Claude Code's answer to a command run in the background names its output file with `Output is being written to:`. | The same session, with a command that runs in the background. |
| F29 | `codex-acp` runs a command in a shell with `-c` that is under its own process. | A Codex session that runs `sleep 30`, and `ps`. |
| F30 | `ps -A -o …,time=,args=` gives the same columns on Linux (procps) as on macOS. | The CI's runner, by the test of the reading of `ps`. |

### 32.11 Stages

1. This design. Changes to WORKSPACE 5.6, INTERFACE L1 and CONSISTENCY 7.
2. The engine: `rig/agent/background.py`, the event, and the commands,
   with unit tests of the reading and the figures, and an integration test
   of the event with a session whose agent runs `sleep`.
3. The panel in the Electron frontend, with its unit test and a smoke
   check that it is under the outline.
4. The line under a tool call (32.6).

### 32.12 How it is checked

- Unit: the reading of `ps` (with a line that a newline split, and the
  formats of `etime` and `time` on both systems), the topmost shells, the
  command read back from Claude Code's and Codex's shells, the progress in
  output, the time left from progress and from earlier runs, the words of
  the figures, and the rows that the frontend draws.
- Integration: a session of the scripted agent that starts `sleep 30` in a
  shell; the event lists it under its session, and
  `agent.stop_background_task` ends it.
- End to end: the smoke test shows the panel under the outline, with a
  task, and a click on its stop button ends it.

### 32.13 As built

- `rig/agent/background.py` holds everything of 32.2 and 32.3. Its pure
  functions are `processes` (the reading of `ps`), `clock`, `children`,
  `subtree`, `shell_command`, `tasks_under`, `progress_of`, `outlook`,
  `memory`, `gpu_of`, `tie` and `output_file`. `Sampler` keeps the tasks:
  `take` brings them up to date from one table of processes, `describe`
  gives the event, `stop` stops a task, and `sample` runs `ps` and reads
  the GPU. A process whose id was a task's, with other arguments, is
  another task, and the earlier one has ended.
- `rig/std/agent.py` keeps one `Sampler` (`background_tasks()`). The hook
  `agent_session_changed` starts its loop, a task of the engine named
  "background tasks of agents", which the status bar does not list. The
  loop ends when no session is alive and no task is followed, and the next
  session starts it again.
- `Entry.running` holds the command and the figures that are said below a
  tool call (32.6). `Session.redraw` draws an entry again; the loop calls
  it for each tool call whose line changed in a sample.
- `rig/workbench.py` sends `background` from the sampler as it sends
  `context`, only when it has changed.
- The Electron frontend draws the panel in `backgroundpanel.ts`. The
  command's name and the stop button are buttons, so that each is a stop of
  the keyboard's focus; the bar has the role `progressbar`. The panel's
  border at its top is `divider` (SH2).
- Tests: `tests/test_agent_background.py` (the reading, the figures, the
  sampler, stopping), `tests/test_agent_transcript.py` (the line below a
  tool call and below a closed group), the test of the panel in
  `tests/test_agent.py` with the scripted agent's turn `background`, which
  runs `sleep` in a shell as Claude Code does, and
  `frontend/test/backgroundpanel.test.ts`. The smoke test checks that the
  panel is under the outline with a stop button of at least 24 pixels, and
  that a click on it ends the task.
- F28 is verified: on 2026-12-14, Claude Code answered a command that it
  ran in the background with "Output is being written to:
  /private/tmp/claude-501/…/tasks/bi0jy2b5b.output". F27, F29 and F30 are
  not verified yet.
- Not built: the terminal panel's agents (doc/ACP.md 15) are not sampled,
  because Rig did not start their processes. Their tasks are not listed.
