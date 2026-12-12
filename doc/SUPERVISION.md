# Supervising many sessions with agents (ALG-57)

One person runs 10 to 30 sessions with agents at once, and Rig must keep
that person oriented. This document is the design. It follows `doc/ACP.md`,
which describes one session, and it uses that document's words: session,
turn, conversation, terminal session.

The research behind it is `reports/Visual interfaces for supervising
agents.md`, which is not tracked by git. It found two costs that limit how
many agents one person can supervise: getting oriented again in a session
that was not being watched, and checking its work. A view helps only where
it cuts one of the two. A view that shows state without a way to act on it
raised awareness and not control in the one direct study. Nobody has
measured supervision beyond three or four agents, so section 11 measures
this design at 3, 10 and 30.

## 1. What is there already

- `agent.list` shows every session with its project and state, as a plain
  list with no keys (ACP stage 2).
- The left of the status bar has one item for each session of the frame's
  project that is not idle. All the items at the left share a limit of
  five. A session of another project has no item.
- The bell is rung and a message is shown when a session that is not on
  screen asks for a permission (`agent_notify`).
- `agent.answer` answers the oldest permission request from any buffer, in
  the prompt area.
- `agent.review` lists what a turn changed, and `Review.records` keeps how
  many of a turn's changed files had their comparison opened (ACP 27).
- A terminal session has a state from its hooks, and knows whether the user
  has looked at its tab since its last turn ended (ACP 15).
- Several sessions in one project share one working tree. A snapshot cannot
  tell their changes apart (ACP 27.1).

## 2. Decisions

The owner decided S1 on 2026-12-04, S2 to S5 on 2026-12-05, and S13 to
S15 on 2026-12-10, when the review of stage 2 found the faults that they
answer. The others follow from them, from decision A14 of `doc/ACP.md`, or
from the research.

| # | Decision | Reason |
|---|---|---|
| S1 | The design aims at 10 to 30 sessions of one person, and not at hundreds under an orchestrator. | The owner's decision. Supervising an orchestrator is a different task, and nothing about it has been tested. |
| S2 | A session can have a git worktree of its own, which Rig makes, tracks, brings back and removes. This is a design of its own, and it is built before the views. | The owner's decision. Ten sessions in one repository need ten working trees. |
| S3 | The project sidebar shows on each project how many of its sessions wait. The file tree gets no marks for the files that turns touch. | The owner's decision. Sessions in separate worktrees cannot collide on a file, so the marks would warn of little. |
| S4 | The design is measured in two ways: counts that a test makes, and runs that the owner supervises by hand. | The owner's decision. A count can be checked again at any time, and only a person gives times. |
| S5 | The owner reads this document before the tickets of section 13 are filed. | The owner's decision. The tickets were filed on 2026-12-05. |
| S6 | Every view is a buffer, or an item in a region that exists already. | Decision A14. The count of S3 is an item in the project sidebar. |
| S7 | Rig never reorders the list of sessions. Urgency is a mark on a line. | Air traffic controllers ignored flight strips that sorted themselves, because arranging the strips was how they stayed oriented. |
| S8 | Every summary has a path of one step to what it summarises: the entry of the conversation, or the comparison. | Summaries made reviewers faster and more confident without making them more accurate. |
| S9 | A terminal session is a line of the same list and a member of the same queue. | It waits for the user in the same way, and its hooks give its state. |
| S10 | A subagent is not shown as a session. | ACP sends no identifier for one (ACP 23). |
| S11 | The only sound is the bell. | One small study supports sound for the state of many sessions. That is too little to build on. |
| S12 | A notice interrupts only when an agent can do nothing until the user answers. Every other notice waits for a moment at which the user finishes something. | Operations practice and the interruption studies agree on delivery at the person's own task boundary. |
| S13 | In the queue, a session whose agent asks something comes before a session that needs a sign-in or has stopped. | The owner's decision. A session that has stopped stays blocked until it is closed or started again, and it would keep the front of the queue from every request that came after it. |
| S14 | In the tab of a terminal session, `C-c` begins a key of Rig's, and `C-c C-c` sends the program its `C-c`. | The owner's decision. A terminal sends every key to its program, so the key of `agent.next_waiting` could not go on from a terminal session, and it interrupted the agent there. |
| S15 | The prefix of the keys for agents is `C-c i`, and not `C-c a` as this document first had it. | The owner's decision. While the debugger has paused, `C-c a` is `debug.abort` in every buffer. `C-c a a` in a conversation then abandoned the paused command, and its last `a` allowed the oldest permission request. |

## 3. Words

- A session **waits** when it can do nothing more until the user acts. It
  is **blocked** when its agent asks for a permission or a form, needs a
  sign-in, or has stopped. It is **finished** when a turn has ended and the
  user has not looked at the session since.
- The user has **looked at** a session when its conversation, or the tab of
  its terminal, is on screen in the frame that has the keyboard. This is
  the rule that the bell already uses.
- The **queue** is the sessions that wait, in the order of section 5.
- The **board** is the buffer of `agent.list`.
- A **boundary** is a moment at which the user finishes something: a save,
  the end of a build, a commit, or the sending of a prompt.
- An **interruption** is a bell with a message in the echo area.

## 4. What a session keeps of the user's attention

A new module, `rig/agent/attention.py`, holds what this design adds to a
session. It imports nothing of the editor's, so its parts are pure
functions with unit tests.

- **When the user last looked.** Each session keeps the time, and the
  serial number of the last entry of its conversation at that moment. Both
  are set whenever the session is looked at, by the hook `window_changed`
  and after each command.
- **What changed since.** `since(entries, serial)` counts the entries after
  that serial number: the turns that ended, the tool calls, the files that
  tool calls named, and the questions that were asked. It also gives the
  first entry that was not seen. The board writes it as "2 turns, 14 tools,
  5 files", and `<return>` on the line puts the cursor on that first entry
  (S8).
- **Since when a session waits.** A permission request keeps the time at
  which it arrived. A turn keeps the time at which it ended.
- **A record of events**, for section 11: a request arrived, its session
  was looked at, it was answered, an interruption was delivered. The record
  is a ring of 1,000 events in memory. Nothing is written to disk (A10).

A terminal session has no conversation that Rig can read. Its line says
only its state and since when, and what changed since is empty.

## 5. The queue of sessions that wait

The queue holds every session that waits, of every project and of both
kinds. Blocked sessions come first, the one that has waited longest at the
front. Among them, a session whose agent asks for a permission or a form
comes before one that needs a sign-in or has stopped (S13). Finished
sessions follow, in the same order.

- **`agent.next_waiting`** goes to the session at the front. It switches
  the frame to the session's project and shows the conversation with the
  cursor at the request, or shows the terminal's tab. The request is then
  answered where it is shown, with the keys that a conversation has. The
  key is `C-c i a` in every buffer but an ordinary terminal, where `C-c`
  is the program's. It works in the tab of a terminal session (S14). So
  going to the oldest request and allowing it is four keys from any of
  those buffers, however many sessions there are.
- **`agent.answer`** stays as it is: the oldest request, in the prompt
  area, without leaving the buffer.
- **The status bar** shows the sessions of the frame's project as items, as
  today, while at most two sessions of all projects are not idle and all of
  them are in this project. Otherwise it shows one item for all projects,
  such as "◆ 2 need you · 3 done · 5 working". A click on it shows the
  board. A count that is zero is left out.
- **The terminal frontend** has no status bar. `agent.next_waiting` and the
  board work there as they do in Electron.

## 6. The board

`agent.list` becomes the view of many sessions. It is a buffer in the mode
`agent-board`, with one line for each session.

```
Sessions: 2 need you, 3 done, 5 working.  Interruptions in the last hour: 4.

*   ! claude      rig         needs you  2m  Run: git push origin main         14 tools, 5 files   3/7
  2 ! codex<2>    rig·alg-61  needs you 40s  Edit rig/window.py                 2 tools, 1 file
    + claude<3>   notes       done       6m  Changed 3 files                    1 turn, 9 tools     5/5  after lunch
  2   agy         rig·alg-62  working    1m  Read rig/dispatch.py                                   1/4
      claude<4>   site        idle
```

| Column | What it holds |
|---|---|
| Pin | `*` on a line that the user pinned. |
| Group | The digit of the line's group, if the user gave it one. |
| Mark | `!` for a session that is blocked and `+` for one that is finished. This is the urgency that Rig computes (S7). |
| Session | The session's label, as its tab has it. |
| Project | The project, and the branch after `·` when the session has a worktree. |
| State | The state as a word, and since when. |
| Now | The title of the request that waits, of the tool call that runs, or of the last one that ended. |
| Since | What changed since the user last looked (section 4). |
| Plan | The steps of the agent's plan that are done, of those that it has. |
| Note | The user's own words about the session. |

The first line counts the sessions by state and gives the interruptions of
the last hour (section 7).

**The keys of the board act on the session of the line.**

| Key | Command | What it does |
|---|---|---|
| `<return>` | `agent.board_open` | Shows the conversation at the first entry that was not seen, or the terminal's tab. |
| `a`, `A`, `r`, `R` | `agent.allow` and the others | Answers the request of the line's session. The echo area shows the whole request first. |
| `d` | `agent.diff` | Compares the before and after of that request. |
| `v` | `agent.review` | Lists what the session's last turn changed. |
| `N` | `agent.next_waiting` | Moves to the line of the session at the front of the queue. |
| `M-<up>`, `M-<down>` | `agent.board_move_up`, `agent.board_move_down` | Moves the line. |
| `*` | `agent.board_pin` | Pins the line, or frees it. Pinned lines are first, in the user's order. |
| `;` | `agent.board_note` | Asks for the note of the line. |
| `G` | `agent.board_group` | Asks for the group of the line, a digit from 1 to 9, or nothing. |
| `1` to `9`, `0` | `agent.board_show_group` | Shows the lines of that group only. `0` shows all. |
| `n`, `p` | `next_line`, `previous_line` | Moves by a line. |
| `g`, `q` | | Writes the board again, and closes the window. |

**The user owns the order (S7).** A new session goes to the end. Rig moves
no line, whatever the state of its session. A group is a digit that the
user gives a line, as a control group of a strategy game is: one key then
shows that group alone.

**Answering from the board** is the way to act that S8 asks for. The line
shows the title of the request, the echo area shows the request in full
when the cursor is on the line, and `d` shows the change before the answer.

**The board is written again** when a session changes state, at most four
times a second, and the Now column at most once a second. The cursor stays
on its session and not on its line number. Thirty lines are one screen, and
the benchmark of ACP 20.1 runs with thirty sessions.

**The order, the pins, the notes and the groups are kept** in the session
file with what continues each session (ACP 14), so they are there after Rig
is started again. Those of a terminal session are kept in memory only,
because a terminal session is not continued.

A sweep of every session is `n` and `<return>` down the board. A session
that has nothing new has an empty Since column, so a sweep can pass over
it.

## 7. The budget for interruptions

Today every permission request of a session that is not on screen rings the
bell. With thirty sessions that is a bell every few seconds. The status bar
and the project sidebar are the quiet marks that are always up to date. The
bell is the loud one, and this section rations it.

- **A session that becomes blocked interrupts at once**, because its agent
  can do nothing until the user answers (S12). Bells are at least a minute
  apart. A request that arrives within that minute changes the counts and
  rings nothing.
- **A session that becomes finished, or stops, is held.** Its notice is
  delivered at the next boundary: a save, the end of a build, a commit made
  with `git.commit`, or the sending of a prompt. Notices that were held
  together are delivered as one message, such as "3 sessions finished, 1
  stopped: C-c i a goes to the oldest", with one bell.
- **A held notice is delivered after 5 minutes at the latest**, so that a
  user who reads for an hour without saving still hears of it. The option
  `agent_hold_minutes` sets the time.
- **A notice is dropped when its session is looked at** before it is
  delivered.
- **The interruptions are counted.** The board shows how many were
  delivered in the last hour, and the record of section 4 keeps each.
- The option `agent_notify_when` is `boundary` by default. With `at_once`
  nothing is held, which is what Rig does today. `agent_notify` still turns
  the bell off.

No number of interruptions in an hour is enforced. The research gives a
budget for a plant operator and none for a person who supervises agents, so
the design counts first and section 11 measures.

## 8. The count on each project

The project sidebar shows, at the right of each project's row, how many of
that project's sessions wait. A project with none shows nothing. A session
in a worktree counts for the project that it was started from.

- **The protocol** gains one field. Each project that the engine describes
  to a workbench frontend has `waiting`, a number. The field is new and
  optional, so a frontend that does not read it is not affected.
  `doc/STABILITY.md` says whether such a field needs a new protocol
  version, and the stage follows it.
- **Electron** draws the number in `workbench.ts`. The smoke test checks
  that the number appears and goes.
- **The terminal frontend** has no project sidebar. The board and
  `agent.next_waiting` carry the same information.

## 9. Worktrees for sessions

Decision S2 gives a session a git worktree of its own. That work has its
own ticket and its own design, written as a new section of `doc/ACP.md`
before the code. This section says what the views need from it, and what
its design must settle.

**What the views need.** A session keeps `workspace`, the project that it
was started from, and `root`, the directory that its agent works in. With a
worktree, `root` is the worktree and `workspace` is unchanged. The board
shows the branch, the count of section 8 goes to the project, and the
review of ACP 27 works on the worktree with no change, because a `Review`
is made from the root.

**What its design must settle.**

- Where a worktree is made, and what its branch is called.
- When a session gets one: always, never, or when another session is alive
  in the project. Proposed: `agent.new` asks when another session of the
  project is alive, and the option `agent_worktree` answers for it.
- What a new worktree lacks. It has only what git tracks, so it has no
  `.venv`, no `node_modules` and no `.env`. Proposed: a project's settings
  name the commands that prepare a worktree, and Rig runs them once the
  user has agreed, as it does for builds (ENGINE 11.4).
- How work comes back: a merge into the project's branch, the changes
  applied to the project's working tree without a commit, or a branch that
  is pushed for a pull request. The owner's own practice is the third.
- What the user sees of the files: whether the buffers of a worktree's
  files belong to the project, and how the file tree and the git panel show
  a tree that is not the project's.
- When a worktree is removed. It is never removed while it holds work that
  is in no branch of the project, unless the user says so.
- What happens to a worktree whose session is continued after Rig was
  started again, and to one whose session is gone.

The views do not wait for this. Without a worktree, a session works in the
project's own tree as it does today.

The design is section 29 of `doc/ACP.md`, and it settles each of these
points.

## 10. What is left out, and why

- **A canvas or a graph of sessions.** The evidence for canvases is the
  weakest in the research, and a canvas degrades first as the number of
  sessions grows. A graph earns its place only where agents declare what
  they depend on, and these do not.
- **Marks in the file tree** for the files that turns touch (S3).
- **Voice, sketching and views that an agent generates.** Each has only a
  vendor's claim behind it.
- **Sound that carries state** (S11).
- **Subagents as sessions** (S10).
- **Hundreds of agents under an orchestrator** (S1).
- **A limit on interruptions in an hour** that Rig enforces (section 7).
- **A probe that blanks the screen and asks what each session is doing.**
  The research proposes it. It tests recall and not what a glance finds,
  and it needs a second person to run. Section 11 measures behaviour.
- **Checks that run after a turn**, with the failures offered to the agent
  (ACP 23).

## 11. The measurement

The measures are the three that ACP 20.1 names: the time to reach the
session that waits, the interruptions in an hour, and the share of changes
that were accepted without a comparison being opened.

- **The scripted agent gains a script, `busy`.** A prompt starts work that
  goes on until it is cancelled: tool calls, edits of files in its
  directory, and now and then a permission request or the end of a turn. A
  seed fixes the times, so that a run can be repeated.
- **The counts that a test makes.** With 3, 10 and 30 scripted sessions in
  several projects, of which some wait, a test counts the keys from an
  ordinary buffer to the answer of each request, and the interruptions that
  are delivered and held. The design claims that the keys do not grow with
  the number of sessions. `python -m rig.tools.supervise --count` prints
  the table.
- **The runs by hand.** The command `agent.rehearse` starts that many
  `busy` sessions in temporary projects and asks for the minutes. The owner
  supervises them while doing an ordinary task in another project. At the
  end, `agent.rehearse_report` writes a buffer with the median and the
  ninth decile of the time from a request to its session being looked at,
  the same for the answer, the interruptions in an hour, and the share of
  ACP 27.8. The command exists only in a checkout, because the scripted
  agent is a file of the tests.
- **The numbers go in section 15 of this document**, for 3, 10 and 30
  sessions, with `agent_notify_when` at `boundary` and at `at_once`.

## 12. Options, commands and keys

| Option | Default | What it does |
|---|---|---|
| `agent_notify_when` | `boundary` | `boundary` holds a notice that can wait until the user finishes something. `at_once` holds nothing. |
| `agent_hold_minutes` | 5 | The longest that a notice is held, in minutes. |
| `agent_worktree` | `ask` | When a session gets a worktree of its own: `ask`, `always` or `never` (ACP 29.2). |

| Command | Key | What it does |
|---|---|---|
| `agent.next_waiting` | `C-c i a`; `N` on the board | Goes to the session that has waited longest. |
| `agent.list` | `C-c i l` | Shows the board. |
| `agent.board_open` and the other commands of section 6 | on the board | |
| `agent.rehearse`, `agent.rehearse_report` | | Section 11. They exist only in a checkout. |

The prefix is `C-c i`, which nothing else binds (S15). It also gains
`C-c i n` for `agent.new`, `C-c i s` for `agent.show`, `C-c i v` for
`agent.review` and `C-c i y` for `agent.answer`, and a key menu
(`doc/KEYMENUS.md`). The application menu
gains **Tools/Agents/Sessions** and **Tools/Agents/Next Waiting**.

## 13. Stages

Each stage is one ticket, one branch and one pull request, ends in
something that runs, and adds its "as built" notes to section 15.

1. **Worktrees for sessions** (ALG-58, section 9). A design first, as a new section
   of `doc/ACP.md`, and then the code. It depends on nothing here, and it
   can be built beside stages 2 to 5.
2. **Attention and the queue** (ALG-59, sections 4 and 5). `rig/agent/attention.py`
   with when the user last looked, since when a session waits, and the
   record of events. `agent.next_waiting`, the summary item in the status
   bar, and the prefix `C-c i` with its key menu. Terminal sessions are in
   the queue.
3. **The board** (ALG-60, section 6, without the user's order). The mode, the
   lines, what changed since, the plan, `<return>` at the first entry that
   was not seen, answering from the line, and writing the board again as
   sessions change. The benchmark runs with thirty sessions.
4. **The user's order on the board** (ALG-61, section 6). Moving, pinning, notes
   and groups, kept in the session file.
5. **The budget for interruptions** (ALG-62, section 7). Holding, boundaries, the
   one message, the count, and the two options.
6. **The count on each project** (ALG-63, section 8). The field of the protocol,
   the TypeScript and the smoke test.
7. **The measurement** (ALG-64, section 11). The script `busy`, the counts, the
   commands for a run by hand, and the numbers in section 15.

Stage 3 needs stage 2, and stage 4 needs stage 3. Stages 5 and 6 need
stage 2 only. Stage 7 needs stages 2 to 5, and measures worktrees too if
stage 1 is merged by then.

## 14. How it is checked

- **Unit tests** for the pure parts of `rig/agent/attention.py`: what
  changed since, the order of the queue, the text of a line of the board,
  the user's order with pins and groups, and which notices are held, joined
  and dropped.
- **Integration tests** under `HeadlessUI` with many scripted sessions: the
  queue across projects and its key, a request answered from the board, the
  board keeping the cursor on its session, the order after a restart, and a
  notice that is held until a save.
- **`tests/test_workbench.py`** covers the summary item in the status bar
  and the field `waiting`.
- **The smoke test** covers the count in the project sidebar, in stage 6
  only.
- **`python -m rig.tools.bench`** runs with thirty sessions in stage 3, and
  stays within its limit (ACP 20.1).
- Every stage runs `ruff check .`, `ruff format .`, `npx --yes pyright`,
  and `python -m rig.tools.reevaluate`, because each adds module-level
  state or hooks. A stage that adds a command or an option runs
  `python -m rig.tools.manifest --write`.

## 15. As built, and as measured

- **Stage 1, worktrees for sessions (ALG-58)** is built. Its design and its
  "as built" notes are section 29 of `doc/ACP.md`. A session has
  `worktree`, the top directory of the worktree that Rig made for it, or
  None. `rig.std.agent.project_and_branch` gives what the board shows in
  its Project column, and `agent.list` shows it already.

- **Stage 2, attention and the queue (ALG-59)** is built as sections 4 and
  5 describe, with these differences and additions.
  - `rig/agent/attention.py` has `Attention`, which a session of either
    kind keeps as `attention`, and the pure functions `queue` and `after`.
    Both kinds of session have `waits()`, which gives `blocked` or
    `finished` and since when, or None. The times are readings of
    `time.monotonic`. `since(entries, serial)` is left to stage 3, which is
    the first to use it.
  - `rig/std/agent_attention.py` notes what the user looks at, keeps the
    record, and has `agent.next_waiting`. A session is looked at after each
    command, when a request arrives and when a turn ends. After the hook
    `window_changed` it is looked at when whatever changed the windows
    lets the event loop run again. No frontend draws anything before
    that, so a conversation that code showed and took away again in one
    step was never on a screen, and was not looked at. For a command that
    waits for nothing, that moment is when it has finished. A command
    that waits for something looks where it first waits. The hook is now
    also run when a click on a tab changes what the focused window shows,
    and when a frame's own window gains the keyboard (`rig/rpc/ui.py`).
    Neither is a command, and neither moved the keyboard to another view.
  - A session whose agent has a form filled in is blocked, as section 3
    says, whatever its state is: an agent may ask for a form while a turn
    runs or while none does. Its item says "needs you". Each form keeps
    the time at which it was asked for, as a permission request does.
  - The item that counts the sessions has the words "no approvals" and
    the face `agent-unguarded` when any session that it counts will not
    ask before it acts (`doc/ACP.md`, section 11.3).
  - A conversation that is finished has an item, "◆ claude: done", as a
    terminal session had already. Without it, a session that the summary
    counted as done had no item once the summary gave way to items.
  - With the rule of section 5, at most two sessions have items of their
    own. Before, as many had items as the limit of five allowed.
  - `agent.next_waiting` steps through the queue. From a session that
    waits and has the keyboard, it goes to the session after it, and from
    the last to the first. From anywhere else it goes to the front. When
    the only session that waits has the keyboard, a message says so.
  - A session that is finished, needs a sign-in or has stopped is shown as
    `agent.show` shows it, with the keyboard in the input cell. Only a
    permission request gets the cursor.
  - The record has four kinds of event: `arrived`, `looked`, `answered`
    and `dropped`. A request is dropped when its turn is cancelled or its
    agent goes. Each event has the label of its session and the session's
    own number for the request. The question of a program in a terminal is
    one request: it arrives when the session becomes `asking`, and it is
    answered when the program goes on or ends its turn. It is dropped when
    the program starts a session anew or exits. The label of a
    terminal session ends in " (terminal)". An interruption is recorded
    since stage 5, as an event of a fifth kind. A form is not recorded: it
    is asked at once in the prompt area of the frame that has the
    keyboard, so there is no way to it that a time could measure.
  - The queue has three groups, as S13 decides: the sessions whose agents
    ask something, then those that need a sign-in or have stopped, then
    the finished ones. `Waits.asks` tells the first group from the second.
  - The tab of a terminal session has a keymap of its own, which binds
    `C-c C-c` to `terminal.send_key` (S14). That makes `C-c` a prefix
    there, so the keys of the global map that begin with it work. The
    keymap is taken away when the program exits, so that any one key
    closes the tab, as in every terminal. An ordinary terminal has no
    such keymap: `C-c` is its program's, and the keys for agents do not
    work in it.
  - The prefix is `C-c i`, as S15 decides. The design had `C-c a`, which
    the debugger's keymap binds to `debug.abort` (`rig/debug/ui.py`). That
    keymap is ahead of the others in every buffer while the debugger has
    paused. The key menu `agents` is at `a` in the main menu. An open menu
    takes its keys before any keymap does, so the debugger does not take
    that `a`.
  - A form is answered where it is asked, which is the prompt area of the
    frame that had the keyboard, in whatever project that frame shows.
    `agent.next_waiting` therefore gives the keyboard to the form's
    prompt and switches to no project. While a form is asked in the
    frame, the command does not go to a session of another project, and
    says why: a switch of projects closes the prompt area, and the agent
    would be told that its form was left. A form that is asked in another
    frame cannot be answered from this one. The command passes over its
    session while another session waits, and says where the form is when
    there is nowhere else to go.
  - `agent.list` says of each session that waits whether it needs you or
    is done, in a column after its state. The summary item links to that
    list, and the state alone does not show which sessions it counts.

- **Stage 3, the board (ALG-60)** is built as section 6 describes, without
  the user's order, and with these differences and additions.
  - `rig/std/agent_board.py` has the mode `agent-board`, `agent.list` and
    `agent.board_open`. What a line says is in `rig/agent/attention.py`:
    `since`, `doing`, `Row`, `line`, `head` and `age` are pure functions.
  - A line has no column for a pin yet, and its note is always empty: both
    are stage 4. The first line counts the sessions by state, and since
    stage 5 the interruptions of the last hour. It also counts the sessions
    that are idle.
  - **What changed since** needs to know what happened to an entry after the
    user saw it. So the end of a turn and each permission request take a
    serial number of their own, which the entry keeps (`Entry.ended` and
    `Entry.asked`). A turn that ended after the user looked is counted even
    when its last entry was on screen already. `since` reads the entries
    from the end, back to the end of a turn that was seen.
  - A turn whose agent went before it ended has an end too, and so has a
    conversation that an agent sent again: neither is part of the turn that
    comes next. The entries of a conversation that is sent again are
    numbered after those that it replaces (`Transcript.follow`), so that
    what the user saw of the old entries is not taken as seen of the new.
    A turn with no snapshot is listed by `agent.review` from its tool
    calls, which it finds by their serial numbers. For a turn of a
    conversation that was sent again since, the list says that its tool
    calls are not known.
  - The board counts what changed once for each state of three numbers: the
    serial number of the conversation, that of the last look, and how many
    times a tool call has changed (`Transcript.tool_changes`). A tool call
    that changes takes no serial number, and may name a file that it did
    not name before. A conversation that is on screen in the frame that has
    the keyboard has nothing new.
  - A session that was on screen at one look is looked at once more at the
    next, though it has left the screen since. Nothing notes a look while
    entries arrive, and what the user watched arrive was seen. Without
    this, a conversation that the board took the window of had everything
    of its running turn counted as new. A frame that has gone is watched by
    nobody, so nothing is looked at while the frame that had the keyboard
    last is not there.
  - **The state** is in the words of the status bar: "needs you", "done",
    "working", "starting", "sign in" and "stopped". A session that neither
    works nor waits is "idle". The time is since when a session waits. For
    a session that works it is since its state last changed
    (`Attention.changed`), and an idle session has none.
  - **The Now column** names the tool call of the request that waits, or
    the newest tool call of the last turn that has not ended, or the newest
    of that turn. It gives the kind as a word and then the title, as in
    "Run: git push", and it is cut at 40 characters. A session whose agent
    asks for a form says "asks for a form", and one that needs a sign-in
    says so. A terminal session says "in the terminal panel".
  - The "Changed 3 files" of the example in section 6 is not built. Only
    the snapshot of a turn has that number, and git has to be asked for it.
    `v` on the line lists those files.
  - The line of a session that is blocked has the face `agent-asking`.
  - **Every command for "this conversation" is about the session of the
    line** while the board has the keyboard, because `_here()` finds that
    session. So `a`, `A`, `r`, `R`, `d` and `v` are the commands that a
    conversation binds to the same keys. On the line of a terminal session
    they say that it is answered in its terminal.
  - The echo area shows the whole request once: after the command that
    brings the cursor to the line, and when the board is written with a
    request that has arrived on that line. It has the keys of the answers,
    as the question of `agent.answer` has.
  - A key of the board answers only the request that the echo area has
    shown there. The board is written a moment after a request arrives, so
    the oldest request of the line's session may be another by the time of
    the key. The key then shows that request and answers nothing, and the
    next key answers it.
  - On the board `d` compares the change of the oldest request of the
    line's session, which is the request that `a` answers and that the echo
    area shows. When that request changes no file, `d` says so, and does
    not show the change of a later request. Closing the comparison goes
    back to the board, and not to the conversation.
  - `<return>` puts the cursor at the first entry that was not seen, at the
    top of the window. When everything was seen, the session is shown as
    `agent.next_waiting` shows it.
  - `N` steps through the queue on the board as `agent.next_waiting` does
    elsewhere: from the line of a session that waits, it goes to the line
    of the next. `g` is `agent.list`.
  - **Writing again** follows the new hook `agent_session_changed`, which
    runs with a session and `state` or `activity`. A change of state is
    written a quarter of a second after the last write, and a change of
    tool call or plan a second after it. The write is always made from the
    event loop, never in the middle of what changed. Only the text that
    differs is replaced. A board that no window or panel shows is never
    written, by a change of a session or by a time that grows old. It is
    written when it is shown again, and `agent.list` shows it before it
    writes it. So the cursor that a window comes back with is on the text
    that the window last showed, and stays on its session.
  - The cursor stays on its session. That holds for every cursor in the
    board: that of a window that shows it, that of a window that was put
    away with a project that is not showing, and the one that a window
    keeps while it shows another buffer. When that session goes, the cursor
    goes to the first line, which has no session. The line that it was on
    may hold another session then, and the next key must not answer that
    one.
  - The times on the lines grow old while nothing else changes. While a
    window or a panel shows the board, it is written again when the text of
    a time would change, which is at most four times a second.
  - The board has a role of its own, `agent-board`, which the option
    `placement` puts in the main area. The owner decided this on
    2026-12-10, "for now". The list was shown with the role `output`, which
    is the panel at the bottom, and that panel shows about ten lines until
    it is made larger. The board takes the place of the buffer in the
    window that has the keyboard, and `q` shows that buffer again. A
    conversation that `<return>` shows goes in a window beside the board.
  - **The benchmark** has the run `with_thirty_sessions_and_the_board` when
    `--agent` is given. Thirty scripted sessions stream text into
    conversations that no window shows, and the board is on screen. On
    macOS, with 2,000 keys, the 99th percentile in the engine was 1.5 ms
    against the limit of 5 ms, and no step of a session held the loop for
    longer than 0.2 ms. Without `--agent` the benchmark starts no agent, so
    the command is `python -m rig.tools.bench --keys 2000 --check --agent
    "python tests/acpkit.py plain"`.

- **Stage 4, the user's order on the board (ALG-61)** is built as section 6
  describes, with these differences and additions.
  - Each session of either kind has `board`, a `Place` of
    `rig/agent/attention.py`: the place of its line in the user's order,
    the pin, the note and the group. The order is three pure functions
    there. `in_order` gives the sessions by their places, `arranged` gives
    the lines of the board with the pinned lines first and one group alone
    if one is shown, and `moved` gives the order after a move.
  - **A place is a number**, and a line with a lower number is above. A
    session gets the number after the highest when it starts, whether the
    board is shown or not. So it goes to the end and stays there whatever
    is started after it, and the sessions of both kinds are in the order
    in which they were started. Before this stage every conversation came
    before every terminal session. A move numbers all the sessions again,
    from 0.
  - **A move is by one line of those that the board shows.** The line goes
    to the other side of the line next to it, and passes the lines between
    the two that a group hides. No other line changes its place among the
    others. A pinned line moves among the pinned lines only, and another
    line among the others. At an end the command says which end, and
    changes nothing.
  - **A pin leaves the place as it is.** The pinned lines are first in the
    order of their places, and a line that is freed is where its place has
    it among the others.
  - **A line shows its group**, which section 6 has no column for: without
    it nothing on the board says which lines `2` will show. The pin, the
    group and the mark of urgency have a column of one character each, in
    that order, before the session's label. The three are there on every
    board, so that no line shifts when the first line is pinned.
  - `;` asks in the prompt area, with the note as it is to change. An empty
    answer takes the note away. A note is kept as one line.
  - `G` asks for one key. A digit from 1 to 9 is the group, and `<return>`,
    `<backspace>`, `<delete>` or `0` is no group.
  - **The group that is shown belongs to the board**, and not to a window
    or a session. It is in memory only. The first line still counts every
    session, and then says "Group 2 only, 3 lines: 0 shows all." A digit
    whose group has no session is refused. Run by its name,
    `agent.board_show_group` has no digit, and asks for one. A line that leaves the group
    that is shown goes from the board, and its cursor goes to the first
    line, as for a session that has gone.
  - `N` steps through the sessions that wait among the lines that are
    shown. When none of them waits and a session of another group does, it
    says how many wait and that `0` shows all. When only one of them waits,
    it says so of the group, and how many other sessions wait.
  - **The session file** keeps `place`, `pin`, `note` and `group` in the
    state of a conversation, beside what continues it (`Session.kept`). A
    value that was never set is left out, and a value of the wrong kind is
    passed over when the file is read. The conversations of a file come
    back in the order of their places, and a session that is started
    afterwards goes to the end.
  - Only a conversation that is a tab of a window is in the session file
    (ACP 14). The board takes the place of the buffer in the window that
    has the keyboard. So a conversation whose place the board has taken is
    not kept while the board is there, and neither is its line. `q` on the
    board shows the conversation again. This was so in stage 3 already,
    for the session itself.

- **Stage 5, the budget for interruptions (ALG-62)** is built as section 7
  describes, with these differences and additions.
  - `Budget` in `rig/agent/attention.py` decides which notices are held,
    joined and dropped. It is given each notice, each boundary and each
    reading of the clock, and it reads no clock and rings no bell.
    `rig/std/agent_budget.py` gives it the sessions and does what it says.
  - **A notice is of one of three kinds**: `needs`, `finished` and
    `stopped`. A session needs the user when its agent asks for a
    permission, or when the program of a terminal session wants an answer.
    Only that kind interrupts at once. The three kinds are the three groups
    of the queue (S13).
  - **A sign-in makes no notice.** A session comes to need one when it
    starts, when a login fails, or when the user signs out. Each follows an
    act of the user's, and the status bar and the queue show the session.
    A form makes none either: it is asked at once in the prompt area.
  - **Every interruption is a minute after the last, at the least**, and
    not only the one of a request. A request that arrives within the minute
    is held until the minute is up, and is then delivered without a
    boundary. Nothing is said when it arrives. A boundary within the minute
    delivers nothing: what is held waits for the next boundary, or for its
    longest time.
  - **An interruption delivers everything that is held**, whatever caused
    it. The user is interrupted already, so a request that rings takes the
    held notices with it, as in "1 session needs you, 2 finished: C-c i a
    goes to the oldest". A notice that is alone has a message of its own,
    such as "Claude has ended its turn (rig)".
  - **A session has one notice**, which says how it waits now. A second
    request of a session whose notice is held changes nothing.
  - **A notice is dropped** when its session is looked at before it is
    delivered. It is also dropped when the session has gone or no longer
    waits as the notice says: its request was answered with `agent.answer`,
    or a prompt that was queued started its next turn. This is checked when
    notices are delivered, and not when the session changes.
  - **A turn that the user cancelled makes no notice.** The session is
    still finished, and the status bar says so.
  - **The boundaries.** A save is one when `files.save` or `files.save_as`
    has written the buffer. The hook `after_save` is not used: it also runs
    for a save that Rig makes unasked (`auto_save`), which with `delay`
    follows every change, and for the save of an agent's own tool
    (`edit_buffer`). The user finished nothing in either. A save that comes
    before a build or a prompt is not a boundary, and what it comes before
    is. Two hooks are new:
    `build_ended` runs when the program of a build has ended, with the
    project and the exit status, and `git_committed` runs when `git.commit`
    has made a commit. A prompt is a boundary when a command sends or
    queues it, and when the program of a terminal session reports that the
    user submitted one.
  - **The notice is said after the boundary's own message.** A save says
    "Wrote FILE" after its hook has run, which would take the place of the
    notice. So the notice is delivered when the command lets the event loop
    run again, and it takes the place of the command's message, which is in
    `*messages*`.
  - **The longest time** is the option `agent_hold_minutes`, a number from
    0.1 to 1440. One timer is set for the time at which the oldest held
    notice is due. When that time comes and no frame has the keyboard, the
    notices stay held and the timer tries again a minute later.
  - **With `agent_notify_when` at `at_once`** a request rings each time,
    with no minute between two. A turn that ends and an agent that stops
    make no notice, as before this stage: a terminal session's end of turn
    is a message with no bell, and a conversation says nothing. When the
    option is set to `at_once` while notices are held, a request among them
    rings at once and the others are dropped.
  - **The count.** Each interruption is an event of the record, of the
    kind `interrupted`. The event has the label of the session if the
    interruption was of one notice, and how many notices it delivered
    (`Event.notices`). It follows the `arrived` of the request that caused
    it. An interruption is counted when `agent_notify` is off and no bell
    rang: the message was shown. The first line of the board says
    "Interruptions in the last hour: 4." after the counts of the sessions,
    and says nothing of them when there were none.

- **Stage 6, the count on each project (ALG-63)** is built as section 8
  describes, with these decisions and additions.
  - **The field needs no new protocol version.** `waiting` is a new
    optional key in the map of a project in the `workspaces` event, which
    `doc/STABILITY.md` 5.2 allows. `protocol` stays at 1, and Electron
    takes a project without the key as one with no session that waits.
  - **The number counts the queue of section 5**: the sessions of both
    kinds that are blocked or finished. `rig.agent.status.waiting` counts
    them for each project. A terminal session that was started in no
    project counts for none. So the number goes down when a request is
    answered and the turn ends on screen, and it stays when the turn ends
    where nobody looks.
  - **Nothing new is sent.** The engine sends the `workspaces` event
    whenever its description of the projects differs from the one that it
    sent last, and the number is part of that description.
  - **The number is bold and in the face `agent-asking`**, which "needs
    you" has in a conversation. The face is now among `ui_faces`, so that
    the page has its colour. The number is the last thing on the row, after
    the dot of unsaved buffers. On the current row of a theme whose
    `list-selected` gives a colour for text, the number is in that colour,
    as a buffer's name is.
  - **A number up to 99 is written out, and a larger one is "99+".** The
    design is for 10 to 30 sessions (S1), and all of them can be in one
    project, so a count of two digits is exact. The tooltip gives the exact
    number in every case, as in "3 sessions with agents wait for you".
  - `frontend/src/renderer/projectrows.ts` holds the text and the tooltip
    as functions that need no page, with unit tests. The smoke test has
    one check, `agent.project_row_counts_the_sessions_that_wait`.

- **Stage 7, the measurement (ALG-64)** is built as section 11 describes,
  with these differences and additions. The counts of a test are below. The
  runs by hand are the owner's to make, and their table is still empty.
  - **The script `busy`** of `tests/acpkit.py` is an agent at work. Whatever
    its prompt says, it takes one step after another until it is cancelled.
    A step is a file that it reads, a command that it runs, a file of its
    own that it edits, some words, or the end of its turn. The next prompt
    goes on from where the turn ended.
  - **A step takes from 2 to 12 seconds.** Of a hundred steps, 30 read, 22
    run a command, 28 edit, 16 say something and 4 end the turn. Of a
    hundred commands and edits, 8 ask for a permission first. So an agent
    asks after about 3 minutes of work and ends a turn after about 3
    minutes, and it waits for the user about every 90 seconds of work.
  - **`--seed NUMBER` fixes the steps and their times**, and `--pace NUMBER`
    multiplies every time. Only `random.Random.random` is used, whose
    numbers for a seed are the same in every version of Python.
    `acpkit.busy_steps` gives the steps of a seed without running anything.
    So each agent makes the same requests in the same order in every run.
    The order in which two agents ask depends on when each process starts
    and on how long each request waits, and no test compares it.
  - **`rig/agent/measure.py` makes the numbers** from the record of events
    and the records of ACP 27.8. It imports nothing of the editor's. A
    request is followed from its arrival to the first look at its session
    and to its answer. The median and the ninth decile are taken between
    two values in proportion when they fall between two.
  - **`agent.rehearse` asks for the sessions and the minutes.** It makes a
    temporary directory with three projects, or one for every five sessions
    if that is more. A run never has more projects than sessions, so one
    of 2 sessions has 2. Each project is a git repository with one commit. The
    projects join the list of projects, and the frame stays where it is.
    Called from code, the command also takes a seed and a pace.
  - **A run uses worktrees.** The first session of each project works in
    the project's own tree, and every other session has a worktree of its
    own, which `agent_worktree.make_in_new` makes without a question. No
    conversation is shown, and nobody is asked whether the agent is
    trusted: it is a file of the checkout.
  - **Each session gets its first prompt when it is ready.** After the end
    of a turn the session waits, as any session does, and a prompt of any
    words starts its next turn. The share of ACP 27.8 counts the turns that
    a later turn followed, so it needs those prompts.
  - **When the minutes are up, every turn is cancelled**, and a message
    says that the rehearsal is over. The sessions stay to be looked at. A
    request that still waited then counts as not answered, and not as
    dropped.
  - **`agent.rehearse_report` can be run at any time.** While the rehearsal
    runs, its numbers are of the run so far. The buffer is `*rehearsal*`.
    It also says how many requests arrived in a conversation that was on
    screen, because their time to a look is zero. It says so when the
    record, which keeps 1,000 events, has lost the first of the run.
  - **An interruption counts whichever session caused it.** A session that
    is not of the rehearsal still rings, so a run is made with no other
    session at work.
  - **`agent.rehearse` with 0 sessions takes the rehearsal away.** Its
    sessions are closed and its projects leave the list. Starting another
    rehearsal does the same, once the repositories of the new one are made:
    if git fails there, the new directory is removed and the last
    rehearsal stays. If a session cannot be made after that, the sessions
    that were made are closed, and the message names the directory. The files stay in the temporary
    directory, which the report names. The worktrees of its sessions stay
    there too, and nothing is said of each: `agent_worktree.leave_tree`
    keeps a session's worktree out of what section 29.7 of `doc/ACP.md`
    does when a session ends. A session of a rehearsal that the user
    closes by hand is treated as any other.
  - **The run begins before its first session is started.** A session that
    is ready is prompted while later sessions still wait for git, and its
    agent may ask at its first step. That request is of the run.
  - **A rehearsal does not outlast the engine, and its projects do.** The
    session file keeps every project of the list, and the rehearsal is in
    memory only. After a restart the projects are in the list again, with
    no sessions. `agent.rehearse` with 0 sessions then takes them out of
    the list, and so does a new rehearsal. They are known by where they
    are: `rehearsal-N` in a directory `rig-rehearsal-*` of the temporary
    directory. Once the system has cleared that directory, the session
    file reports them as missing, as it does any project whose directory
    has gone.
  - **The minutes are counted from before the first session is started**,
    which is also when the timer that ends the run is set.
  - **Both commands exist only in a checkout.** `rig/std/agent_rehearse.py`
    defines them when `tests/acpkit.py` is beside the package.
  - **`python -m rig.tools.supervise --count` prints the table below.** A
    third of the sessions ask for a permission, a third have ended a turn
    that nobody saw, and a third work. The keyboard is in a file of a
    project that has no session. A key is counted only when it did what
    the design says: the tool fails if a key goes anywhere but to the
    request that has waited longest.

  **The counts of a test**, on macOS on 2026-12-11. The four columns of
  keys are the keys from the ordinary buffer to the answer of a request by
  the queue (`C-c i a`, `a`), in the prompt area (`C-c i y`, `a`) and on
  the board (`C-c i l`, `N`, `a`), and the keys to a session that is done
  (`C-c i a`). The last two columns are the interruptions that were
  delivered and the notices that were held once every session was as the
  table says.

  | `agent_notify_when` | Sessions | Projects | Ask | Done | Work | Queue | Prompt area | Board | To done | Delivered | Held |
  |---|---|---|---|---|---|---|---|---|---|---|---|
  | `boundary` | 3 | 3 | 1 | 1 | 1 | 4 | 4 | 4 | 3 | 1 | 1 |
  | `at_once` | 3 | 3 | 1 | 1 | 1 | 4 | 4 | 4 | 3 | 1 | 0 |
  | `boundary` | 10 | 3 | 4 | 3 | 3 | 4 | 4 | 4 to 5 | 3 | 1 | 6 |
  | `at_once` | 10 | 3 | 4 | 3 | 3 | 4 | 4 | 4 to 5 | 3 | 4 | 0 |
  | `boundary` | 30 | 6 | 10 | 10 | 10 | 4 | 4 | 4 to 5 | 3 | 1 | 19 |
  | `at_once` | 30 | 6 | 10 | 10 | 10 | 4 | 4 | 4 to 5 | 3 | 10 | 0 |

  - **The keys of the queue and of the prompt area do not grow.** Each
    request took four keys at 3, 10 and 30 sessions, which is the claim of
    section 5. A session that is done took three.
  - **The keys of the board depend on where its cursor is.** A request took
    four keys when the cursor was on its line already, and five when `N`
    had to go there. `N` steps from the line of the cursor if the session
    of that line waits, and goes to the front of the queue only from
    another line. In these runs the cursor was on the session that was
    answered last, which was then the last of the queue, so one `N` went
    to the front. From the line of a session in the middle of the queue,
    `N` goes to the session after it, and the front is one more press
    away than sessions wait after that line. The count did not measure
    that case.
  - **The budget cut the bells from one for each request to one.** With
    `at_once`, 10 requests of 30 sessions rang 10 times within some
    seconds. With `boundary` the first rang and 19 notices were held: the
    9 other requests, which ring when the minute is up, and the 10 turns
    that ended.

  **The runs by hand** are not made yet. For each row, set
  `agent_notify_when`, open the project of an ordinary task, run
  `agent.rehearse` with the sessions and 10 minutes, and work on the task.
  When the message says that the rehearsal is over, run
  `agent.rehearse_report` and copy its numbers here.

  | `agent_notify_when` | Sessions | Minutes | Requests | To a look: median | ninth decile | To the answer: median | ninth decile | Interruptions in an hour | Accepted without a comparison |
  |---|---|---|---|---|---|---|---|---|---|
  | `boundary` | 3 | | | | | | | | |
  | `at_once` | 3 | | | | | | | | |
  | `boundary` | 10 | | | | | | | | |
  | `at_once` | 10 | | | | | | | | |
  | `boundary` | 30 | | | | | | | | |
  | `at_once` | 30 | | | | | | | | |

  The moments at which the board or the queue did not show what was needed
  go in a list here, one line for each.
