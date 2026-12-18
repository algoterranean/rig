"""Standard commands: conversations with agents (doc/ACP.md 9 to 11 and 13),
and agents in the terminal panel (doc/ACP.md 15).

A conversation is a buffer in the mode `agent`, shown in a window of the
main area.  Its session (`rig.agent.session.Session`) writes to it.  A
prompt is typed in the input cell at the end of the conversation, or in the
prompt area where a frontend cannot draw the cell.

An agent in the terminal panel is the vendor's own program in a tab there.
It has no conversation: its hooks report its state (`rig.agent.hooks`).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import os
import re
import stat
import time
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, cast
from urllib.parse import quote

from rig import apropos, completion, history, outline, paths, project, trust, vcs
from rig import editor as editor_module
from rig import session as session_file
from rig.agent import (
    acp,
    attention,
    background,
    connections,
    context,
    filelinks,
    find,
    hook,
    hooks,
    login,
    profiles,
    quota,
    status,
    tools,
)
from rig.agent import worktree as worktrees
from rig.agent.context import Prompt, Selection
from rig.agent.jsonrpc import Gone, RemoteError
from rig.agent.markup import FACE_CODE_BLOCK
from rig.agent.profiles import Profile
from rig.agent.session import (
    EFFORT,
    KEPT_OPTIONS,
    LAYER,
    Asking,
    Session,
    agent_session_changed,
)
from rig.agent.transcript import LINK, QUEUED_KEY, Entry, one_line, option_keys
from rig.commands import Ask, command
from rig.completion import Candidate, Part
from rig.editor import ed
from rig.errors import FrontendGone, NoFrame, Quit, RigError, RpcError
from rig.hooks import mouse_hover, window_changed
from rig.keymap import Keymap
from rig.live import keep
from rig.live.run import SpecialMode, finish_special, open_location, special_buffer
from rig.minibuffer import Minibuffer, MultilineMinibufferMode, Step
from rig.modes.docs import MarkdownMode
from rig.options import Option
from rig.panels import Panel
from rig.std import diff as diff_commands
from rig.std import files, links
from rig.std import media as media_commands
from rig.std import mouse as mouse_commands
from rig.std import terminal as terminal_commands
from rig.syntax import highlight
from rig.text.buffer import Buffer, about_to_save, buffer_killed
from rig.window import Frame, View, Window
from rig.workspace import Workspace, workspace_changed, workspaces_changed

ROLE = "agent"
HISTORY = "agent"  # of prompts: kept in memory only (decision A10)
# How many columns of its font a conversation's text takes at most, centred
# in its window: the column that it is read in (doc/CONSISTENCY.md stage 4).
COLUMN = 90
# The input cell (doc/ACP.md 10.4): how many lines it has while it holds
# fewer, and the most columns that it takes: the column's, so that its left
# edge is the text's.
CELL_LINES = 2
CELL_WIDTH = COLUMN
TRUSTED = "trusted-agents.json"  # in the data directory (rig/trust.py)
# What stays at the end of a conversation that has an input cell: a blank
# line, and the line that the cell is in.  The cell has a border of its own,
# so no rule is drawn above it.
TAIL = "\n"
LIST = "*agents*"  # the board (rig/std/agent_board.py)
BOARD_ROLE = "agent-board"  # where the board is shown: the option `placement` says
BOARD = "agent_board"  # in the locals of the board: the session of each line, by its number
HOOKS_BUFFER = "*agent hooks*"  # the lines that a hooks file gains or loses
KIND = "agent"  # of a conversation, in the session file (rig/session.py)
# What a conversation says that was brought back with the windows.
RESTING = "This session stopped when Rig stopped. Press <return> to continue it."
MAX_FILES = 50  # of the project's files that the completer offers at once

# The kinds of answer to a permission request, as the commands name them.
KINDS = {
    "allow_once": "allow",
    "allow_always": "always allow",
    "reject_once": "reject",
    "reject_always": "always reject",
}


def _profiles_are_right(value: Any) -> bool:
    return not profiles.table(value)[1]


Option(
    "agents",
    dict,
    {},
    "Agents beside the built-in ones, and changes to those: a name to a table with the "
    "fields of a profile, such as `command`, `title` and `env`. "
    "A project's settings file cannot set it.",
    validate=_profiles_are_right,
    group="Agents",
)
Option(
    "agent_default",
    str,
    "",
    "The agent that `agent.show` starts without asking which, by its name. Empty to be asked.",
    project=True,
    group="Agents",
)
Option(
    "agent_input",
    str,
    "inline",
    "Where a prompt for an agent is typed: `inline` for the input cell at the end of "
    "the conversation, or `prompt` for the prompt area.",
    choices=("inline", "prompt"),
    group="Agents",
)
Option(
    "agent_context",
    str,
    "none",
    "What every prompt for an agent carries without being asked to: `none`, `file` for a "
    "link to the file of the window that was last used, or `selection` for that and the "
    "text that is selected there. The conversation says what was attached.",
    choices=("none", "file", "selection"),
    group="Agents",
)
Option(
    "agent_unsaved",
    str,
    "ask",
    "What happens when a prompt is sent while buffers of the project have changes that "
    "are not saved, which an agent does not see: `ask`, `save` to save them, or `ignore` "
    "to send the prompt as it is.",
    choices=("ask", "save", "ignore"),
    project=True,
    group="Agents",
)
Option(
    "agent_buffer_tools",
    bool,
    True,
    "Whether the agent of a conversation is given Rig's tools that read and edit buffers. "
    "With them an agent sees the text of the project's files as the editor holds it, with "
    "changes that are not saved, and its edit is one undo step in the buffer. It is read "
    "when an agent is started.",
    group="Agents",
)
Option(
    "agent_follow",
    bool,
    False,
    "Whether the window that was last used shows the file and the line of each tool call "
    "of an agent as it starts.",
    group="Agents",
)


def _restyle(_value: Any = None, _buffer: Any = None) -> None:
    """An option that says how a conversation is drawn was set: every
    conversation is drawn as it says."""
    options = ed.options
    for session in sessions():
        session.style(
            show_thoughts=bool(options.agent_show_thoughts),
            output_lines=int(options.agent_tool_output_lines),
        )


Option(
    "agent_show_thoughts",
    bool,
    False,
    "Whether a conversation shows an agent's reasoning. Off, the reasoning is one line, "
    '"Thinking".',
    group="Agents",
).on_change.add(_restyle)
Option(
    "agent_tool_output_lines",
    int,
    10,
    "How many lines of a tool's output the details of a tool call show. "
    'A click on them, or <return>, shows all of it there; "show less" below it folds it again.',
    validate=lambda value: 0 <= value <= 1000,
    group="Agents",
).on_change.add(_restyle)
Option(
    "agent_notify",
    bool,
    True,
    "Whether the bell is rung when you are told of an agent that is not on screen: one "
    "that asks for a permission or wants an answer in its terminal, or one that has "
    "finished or stopped (`agent_notify_when`). The message is shown either way.",
    group="Agents",
)
Option(
    "agent_claude_status_line",
    bool,
    True,
    "Whether Claude, started in the terminal panel by `agent.terminal`, is given a status "
    "line of Rig's, which tells Rig how much of the plan's 5-hour and 7-day limits is used. "
    "It takes the place of a status line of your own, in those sessions only.",
    group="Agents",
)


# The face of all of a conversation's text, and the room at either side of
# it, in ems (doc/ACP.md 10.8).
FACE_PROSE = "agent-prose"
MARGIN = 1.2


def code_colours(buffer: Buffer, start: int, end: int) -> list[highlight.Decoration]:
    """The colours of the line [START, END) of a conversation: those of the
    Markdown grammar, on a line of a code block of an answer, and none
    elsewhere (doc/ACP.md 10.7).

    The grammar and the scanner parse the whole conversation as one Markdown
    file.  A fence that nothing closes, in a command, a tool's output or a
    prompt, would make all that follows it a code block, in the face
    `string`.  The session's spans draw the Markdown of each answer, and of
    nothing else, so they mark which lines are code."""
    if buffer.syntax.tree is None:
        return []
    for span in buffer.layer(LAYER).overlapping(start, start):
        line: dict[str, Any] = span.get("line") or {}
        if span.start == start and line.get("face") == FACE_CODE_BLOCK:
            return highlight.from_tree(buffer, start, end) or []
    return []


class AgentMode(MarkdownMode):
    """The mode of a conversation with an agent.  The agent's words are
    Markdown.  Only the session writes here, so a plain key is a command."""

    name = "agent"
    positions = False  # nobody goes to a line of a conversation
    label = "Agent"
    interactive = False
    patterns = []  # no file is a conversation
    keymap = Keymap("agent")

    def enable(self, buffer: Buffer) -> None:
        super().enable(buffer)
        highlight.install(buffer, code_colours)
        # The conversation is prose, in a font of varying widths.  What is
        # literal, code and a tool's output, has faces of fixed width
        # (doc/ACP.md 10.8).
        buffer.locals["face"] = FACE_PROSE
        # Room at either side, so that the text does not touch the window's edges.
        buffer.locals["margins"] = {"left": MARGIN, "right": MARGIN}
        # One column, centred, that a line of an answer is at most as wide as.
        buffer.locals["max_columns"] = COLUMN

    def disable(self, buffer: Buffer) -> None:
        buffer.locals.pop("face", None)
        buffer.locals.pop("margins", None)
        buffer.locals.pop("max_columns", None)
        super().disable(buffer)

    def note(self) -> str:
        session = session_of(self.buffer) if self.buffer is not None else None
        return "" if session is None or session.state == "idle" else session.state

    def status(self, buffer: Buffer) -> list[dict[str, Any]]:
        """How much of the context is used, and what it has cost, where
        the agent says (doc/ACP.md 13)."""
        session = session_of(buffer)
        return status.usage_items(session.usage) if session is not None else []


class AgentInputMode(MultilineMinibufferMode):
    """The mode of the input cell: <return> sends, where another
    multi-line field starts a new line."""

    name = "agent-input"
    keymap = Keymap("agent-input")


_keys = cast(Keymap, AgentMode.keymap)
for _key, _name in {
    "i": "agent.prompt",
    "<return>": "agent.open",
    "<mouse-1>": "agent.click",
    "<drag-mouse-1>": "agent.drag",
    # A double click selects a word, as in any text: MarkdownMode's shows the
    # buffer as a preview, which a conversation is not drawn as.
    "<double-mouse-1>": "mouse.select_word",
    "<mouse-3>": "agent.context_menu",
    "S-<tab>": "agent.next_mode",
    "C-c C-c": "agent.cancel",
    "C-c C-u": "agent.unqueue",
    "a": "agent.allow",
    "A": "agent.allow_always",
    "r": "agent.reject",
    "R": "agent.reject_always",
    "d": "agent.diff",
    "v": "agent.review",  # the review of a turn (rig/std/agent_review.py)
    "n": "agent.next",
    "p": "agent.previous",
    "m": "agent.mode",
    "M": "agent.model",
    "q": "quit_window",
    "s-w": "agent.close",
}.items():
    _keys.bind(_key, _name)
_keys = cast(Keymap, AgentInputMode.keymap)
for _key, _name in {
    "<return>": "agent.send",
    # While a turn runs, the prompt waits for it to end, and does not steer it.
    "M-<return>": "agent.queue",
    "S-<return>": "newline",
    "C-j": "newline",
    # Files and pictures on the clipboard are attached (doc/ACP.md AT4).
    "C-y": "agent.yank",
    # The keys of a list of candidates.  With none, they move by a line, and
    # from the first and the last go through the earlier prompts (ALG-232).
    "<up>": "minibuffer.previous",
    "<down>": "minibuffer.next",
    "C-p": "minibuffer.previous",
    "C-n": "minibuffer.next",
    "C-c C-c": "agent.cancel",
    "C-c C-u": "agent.unqueue",
    "C-c C-a": "agent.allow",
    "C-c C-r": "agent.reject",
    "C-c C-d": "agent.diff",
    "s-w": "agent.close",
    "S-<tab>": "agent.next_mode",
}.items():
    _keys.bind(_key, _name)


# -- finding ---------------------------------------------------------------------------


def sessions() -> list[Session]:
    """Every session that has a conversation, oldest first."""
    return keep("agent sessions", list[Session])


def background_tasks() -> background.Sampler:
    """The background tasks of every session (doc/ACP.md 32)."""
    return keep("agent background tasks", background.Sampler)


def _sample_tasks(session: Any, what: str) -> None:
    """A session came, went or changed: the processes are read every two
    seconds while one is alive or a task is followed (ACP 32.2)."""
    sampler = background_tasks()
    if sampler.running or not isinstance(session, Session):
        return
    sampler.running = True
    ed.start_task(_sampling(sampler), name="background tasks of agents")


async def _sampling(sampler: background.Sampler) -> None:
    try:
        while True:
            if await sampler.sample(ed, sessions()):
                ed.update_frames()
            for session, entry in sampler.touched:
                if isinstance(session, Session):
                    session.redraw(entry)
            if not sampler.live and not sampler.tasks:
                return
            await asyncio.sleep(background.EVERY)
    finally:
        sampler.running = False


agent_session_changed.add(_sample_tasks)


def session_of(buffer: Buffer) -> Session | None:
    """The session that BUFFER is the conversation of, or the input cell of."""
    found: Any = buffer.locals.get("agent_session")
    return found if isinstance(found, Session) else None


def _frame() -> Frame:
    frame = ed.frame
    if frame is None:
        raise RigError("There is no window to show a conversation in")
    return frame


def _of_project(workspace: Workspace) -> list[Session]:
    return [session for session in sessions() if session.workspace is workspace]


def board_rows(buffer: Buffer) -> dict[int, Any] | None:
    """The session of each line of BUFFER that has one, by the number of the
    line, if BUFFER is the board (doc/SUPERVISION.md 6).  None if it is not."""
    found: Any = buffer.locals.get(BOARD)
    return cast(dict[int, Any], found) if isinstance(found, dict) else None


def on_line(view: View) -> Session | hooks.TerminalSession | None:
    """The session of the line of the board that the cursor of VIEW is on."""
    rows = board_rows(view.buffer)
    return rows.get(view.buffer.line_of(view.cursor.pos)) if rows else None


def _here() -> Session:
    """The session that a command is about: that of the conversation or the
    input cell that has the keyboard, or else the project's newest.  On the
    board it is the session of the line that the cursor is on."""
    frame = _frame()
    if board_rows(frame.focus.buffer) is not None:
        on_board = on_line(frame.focus)
        if on_board is None:
            raise RigError("No session is on this line")
        if not isinstance(on_board, Session):
            raise RigError(
                f"{on_board.title} runs in a terminal, and is answered there: <return> shows it"
            )
        return on_board
    found = session_of(frame.focus.buffer) or session_of(frame.window.buffer)
    if found is not None:
        return found
    mine = _of_project(frame.workspace)
    if not mine:
        raise RigError("This project has no conversation with an agent: agent.new starts one")
    return mine[-1]


def _table() -> dict[str, Profile]:
    return profiles.table(ed.options.agents)[0]


def _names() -> list[str]:
    return sorted(_table())


def _profile(name: str) -> Profile:
    found = _table().get(name.strip())
    if found is None:
        raise RigError(f"There is no agent {name!r}: the agents are {', '.join(_names())}")
    return found


def _root(frame: Frame) -> Path:
    """The directory that an agent of FRAME's project works in."""
    root = frame.workspace.root
    if root is None or not root.is_dir():
        raise RigError("An agent works in a project's directory: open a project first")
    return root


def _draws_cell(frame: Frame) -> bool:
    """Whether FRAME's frontend draws a minibuffer that is embedded in a
    buffer's text.  The terminal frontend shows a mark in its place, so
    there a prompt is asked in the prompt area.  No capability says this of
    itself: a frontend that draws the workbench is the one that does."""
    return frame.draws_workbench


# -- the window that was last used (doc/ACP.md 12.1) --------------------------------------


def _used() -> dict[int, int]:
    """For each frame, the window that had the keyboard last among those
    that show no conversation."""
    return keep("agent last windows", dict[int, int])


def _window_changed(frame: Frame) -> None:
    window = frame.window
    if session_of(window.buffer) is None:
        _used()[frame.id] = window.id
    _shown_now(frame)


def _shown_now(frame: Frame) -> None:
    """Give an input cell to each conversation that a window of FRAME shows
    and that has none: one that Rig continued at startup while its tab or
    its project was not on show (doc/ACP.md 14), or whose cell went for any
    other reason.  A tab was clicked, or the frame switched to another
    project, which brings its windows back without any view gaining the
    keyboard.  The keyboard stays where it is."""
    for window in frame.windows():
        session = session_of(window.buffer)
        if session is None or session.buffer is not window.buffer:
            continue
        if not session.alive or session.detached or not session.tail:
            continue
        cell = session.cell
        if isinstance(cell, Minibuffer) and not cell.closed:
            continue
        _cell(session, frame, window, focus=False)


window_changed.add(_window_changed)
workspace_changed.add(_shown_now)


def last_window(frame: Frame) -> Window | None:
    """The window of FRAME that was last used for something that is not a
    conversation: what a prompt means by "this file".  None if every window
    shows a conversation."""
    windows = [w for w in frame.windows() if session_of(w.buffer) is None]
    used = _used().get(frame.id)
    return next((w for w in windows if w.id == used), windows[0] if windows else None)


def _selected(window: Window, root: Path) -> Selection | None:
    """The text that is selected in WINDOW, or None if nothing is."""
    buffer, primary = window.buffer, window.selections.primary
    if primary.empty:
        return None
    start, end = primary.start, primary.end
    first, last = buffer.line_of(start), buffer.line_of(end)
    if last > first and end == buffer.line_start(last):
        last -= 1  # the selection ends where that line begins
    file = buffer.file
    if file is not None:
        name, uri = context.name_of(file, root), file.as_uri()
    else:
        name, uri = buffer.name, f"buffer:{quote(buffer.name)}"
    return Selection(name, uri, first, last, buffer[start:end])


def _as_prompt(session: Session, text: str) -> Prompt:
    """TEXT as a prompt of SESSION, with the selections that were attached
    to it and with what the option `agent_context` attaches."""
    kept = {token: found for token, found in session.attached.items() if token in text}
    files: tuple[Path, ...] = ()
    extra: tuple[Selection, ...] = ()
    wanted = ed.options.agent_context
    frame = ed.frame
    window = last_window(frame) if frame is not None and wanted != "none" else None
    if window is not None:
        if window.buffer.file is not None:
            files = (window.buffer.file,)
        found = _selected(window, session.root) if wanted == "selection" else None
        if found is not None:
            extra = (found,)
    return Prompt(
        text, kept, files, extra, attached=tuple(session.attachments), names=session.names
    )


# -- starting ---------------------------------------------------------------------------


async def _agreed(profile: Profile, root: Path) -> bool:
    """Whether the user lets PROFILE's agent be started in ROOT.  An agent
    reads the project's rule files, and may run the hooks and the servers
    that the project's own agent settings name, so the first start in a
    project is asked about.  A yes is kept, by root and agent."""
    if trust.agreed(TRUSTED, "agents", root, profile.name) is not None:
        return True
    answer = await files.choice(
        f"Start {profile.title} in {paths.abbreviate(root)}? "
        "It follows the instructions in this project's files. (y yes, n no) ",
        {"y": "yes"},
    )
    if answer != "yes":
        ed.message(f"{profile.title} was not started")
        return False
    trust.agree(TRUSTED, "agents", root, profile.name, "yes")
    return True


def trusted_root(session: Session) -> Path:
    """The directory that the agreement to start the agent of SESSION is
    kept for: the root of its project, also when it works in a worktree of
    its own, which holds the project's own files (doc/ACP.md 29.1, W4)."""
    root = session.workspace.root
    return root if session.worktree is not None and root is not None else session.root


def _label(name: str) -> str:
    """NAME, with a number if a conversation has it already: `claude<2>`."""
    taken = {session.label for session in sessions()}
    label, number = name, 1
    while label in taken or f"*agent: {label}*" in ed.buffers:
        number += 1
        label = f"{name}<{number}>"
    return label


def open_session(
    frame: Frame,
    profile: Profile,
    root: Path,
    *,
    continues: str | None = None,
    pick: bool = False,
    worktree: Path | None = None,
    start: bool = True,
) -> Session:
    """Make a conversation with PROFILE's agent in ROOT, show it in FRAME,
    and start the agent.  With CONTINUES the agent continues its session of
    that identifier, and with PICK the one that the user chooses among those
    that the agent lists (doc/ACP.md 14).  WORKTREE is the top of the
    worktree that ROOT is in (doc/ACP.md 29).  Without START the agent is
    not started: the caller does that when ROOT is ready."""
    session = make_session(frame, profile, root, continues=continues, pick=pick)
    session.worktree = worktree
    view = ed.show(session.buffer, ROLE, focus=True)
    view.selections.set([(len(session.buffer), len(session.buffer))])
    # Its cell, which showing it may have made already (`_shown_now`).
    cell = _cell(session, frame, view)
    if cell is not None:
        frame.focus_view(cell.view)
    if start:
        session.start()
    return session


def make_session(
    frame: Frame,
    profile: Profile,
    root: Path,
    *,
    continues: str | None = None,
    pick: bool = False,
    workspace: Workspace | None = None,
) -> Session:
    """Make a conversation with PROFILE's agent in ROOT, for FRAME.  It is
    not shown, and its agent is not started."""
    label = _label(profile.name)
    buffer = ed.buffers.new(f"*agent: {label}*")
    buffer.set_mode(AgentMode)
    buffer.option_values.update({"wrap": True, "gutter_columns": [], "line_numbers": "off"})
    buffer.read_only = True
    inline = ed.options.agent_input == "inline" and _draws_cell(frame)
    session = Session(
        ed,
        profile,
        workspace if workspace is not None else frame.workspace,
        root,
        buffer,
        label=label,
        frame=frame,
        tail=TAIL if inline else "",
        requested=_requested,
        elicit=_elicit,
        located=_located,
        continues=continues,
        pick=pick,
        choose=_choose_session,
        servers=_servers,
    )
    session.style(
        show_thoughts=bool(ed.options.agent_show_thoughts),
        output_lines=int(ed.options.agent_tool_output_lines),
    )
    buffer.locals["agent_session"] = session
    # What the context panel of the options sidebar shows (doc/ACP.md 30.5).
    buffer.locals["context_info"] = session.context_info
    # The conversation is its project's: listed under it in the project
    # sidebar, and one of the tabs of its windows.
    ed.workspaces.assign(buffer, session.workspace)
    # The session file keeps what continues the session, and no text (14).
    buffer.locals[session_file.KIND] = KIND
    buffer.locals[session_file.STATE] = session.kept
    # The turns, the tool calls and the plan are the outline (doc/ACP.md 10.6).
    buffer.locals[outline.SOURCE] = session.symbols
    # What a tab says: `Claude`, and `Claude <2>` for a second conversation.
    buffer.locals["tab_title"] = f"{profile.title} {label[len(profile.name) :]}".strip()
    sessions().append(session)
    agent_session_changed.run(session, "state")  # a list of the sessions has one more
    return session


def _brought_back(frame: Frame, state: dict[str, Any]) -> Buffer | None:
    """Make again the conversation that the session file kept as STATE, for
    a window of FRAME.  It has one line, which says how to continue, and no
    process yet: `_wake` continues it once the windows are back."""
    name, ident, where = state.get("agent"), state.get("session"), state.get("root")
    if not isinstance(name, str) or not isinstance(ident, str) or not isinstance(where, str):
        return None
    profile = _table().get(name)
    root = Path(where)
    # A session in a worktree of its own is its project's (doc/ACP.md 29.8).
    home, tree = state.get("project"), state.get("worktree")
    project_root = Path(home) if isinstance(home, str) else root
    workspace = next((w for w in ed.workspaces if w.root == project_root), None)
    if profile is None or workspace is None or not root.is_dir():
        return None  # the agent is no longer defined, or the directory has gone
    session = make_session(frame, profile, root, continues=ident, workspace=workspace)
    # It is set back to the model and the effort that it had (doc/ACP.md 14).
    for key, category in KEPT_OPTIONS:
        value = state.get(key)
        if isinstance(value, str) and value:
            session.wanted[category] = value
    if isinstance(home, str) and isinstance(tree, str):
        session.worktree = Path(tree)
    # Its line on the board is where the user put it (doc/SUPERVISION.md 6).
    # A session that the file has no place for keeps the one that it was
    # made with, which is the last.
    kept = attention.Place.of(state)
    if kept.rank is None:
        kept.rank = session.board.rank
    session.board = kept
    title = state.get("title")
    session.rest(RESTING, title=title if isinstance(title, str) else None)
    from rig.std import agent_worktree

    # No other engine removes the worktree that it is to be continued in (29.4).
    agent_worktree.rests(session)
    ed.after(0, lambda: _wake(session))
    return session.buffer


def _wake(session: Session) -> None:
    """Continue SESSION, which was brought back with the windows, with no
    <return>: the owner decided that a restart of Rig continues the
    conversations that it had open (doc/ACP.md 14).  The person's starting
    Rig is the asking (R6).  A session whose agent was never agreed to in
    its project, or that cannot be continued, keeps its line and waits for
    <return>, which asks or says why."""
    if session.alive or not session.resting or session.detached:
        return
    if not session.root.is_dir():
        return
    if trust.agreed(TRUSTED, "agents", trusted_root(session), session.profile.name) is None:
        return
    from rig.std import agent_worktree

    try:
        agent_worktree.claimed(session)  # refused in a worktree that another Rig uses
    except RigError:
        return
    session.restart(continues=session.session_id)
    # Its input cell, as <return> would have made it, in a window that shows
    # it.  The keyboard goes to the cell only from the conversation itself.
    frame = session.frame
    if frame is None:
        return
    view = next((v for v in frame.windows() if v.buffer is session.buffer), None)
    if view is None:
        return  # its cell is made when its tab is shown (`_shown_now`)
    _cell(session, frame, view, focus=frame.focus.buffer is session.buffer)


session_file.register(KIND, _brought_back)


def _add_cell(
    session: Session, frame: Frame, view: View, initial: str = "", *, focus: bool = True
) -> None:
    """Embed the input cell at the end of the conversation, drawn at the
    bottom of the window so that it stays in view as the conversation is
    scrolled (ALG-240), and give it the keyboard unless FOCUS is false."""
    # Named before anything is put in the list, so that no prompt is written
    # to the file of histories.
    history.in_memory(ed).add(HISTORY)
    cell = Minibuffer(
        frame,
        multiline=True,
        min_lines=CELL_LINES,
        max_lines=12,
        width=CELL_WIDTH,
        info=session.cell_info,
        below=session.cell_below,
        above=session.previews(initial),
        placeholder=f"Ask {session.title}",
        completer=_Completer(session),
        history=HISTORY,
        mode=AgentInputMode,
        initial=initial,
        faces=session.faces,
    )
    cell.buffer.locals["agent_session"] = session
    cell.on_change.add(session.cell_changed)
    view.embed(cell, len(session.buffer), dock=True)
    session.cell = cell
    if focus:
        frame.focus_view(cell.view)


def _cell(session: Session, frame: Frame, view: View, *, focus: bool = True) -> Minibuffer | None:
    """The input cell of SESSION, if it is in FRAME.  A cell goes with its
    frame, so a conversation whose frame has gone is given a new cell here,
    with what the old one held.  A new cell has the keyboard unless FOCUS
    is false."""
    cell = session.cell
    if not session.tail:
        return None  # the prompt is asked in the prompt area
    if isinstance(cell, Minibuffer) and not cell.closed:
        return cell if cell.frame is frame else None
    draft = cell.text if isinstance(cell, Minibuffer) else ""
    session.frame = frame
    _add_cell(session, frame, view, draft, focus=focus)
    return cast(Minibuffer, session.cell)


def _show(session: Session) -> View:
    """Show the conversation of SESSION, and give its input cell the
    keyboard.  This gives the view that shows the conversation.  A
    conversation is shown in its own project, as a file is (WORKSPACE 4.1):
    a window of another would show it with no cell (doc/ACP.md 14)."""
    frame = _frame()
    workspace = session.workspace
    if workspace is not frame.workspace:
        if workspace not in list(ed.workspaces):
            raise RigError(f"The project of {session.title} is no longer there")
        held = form_in(frame)
        if held is not None:
            # A switch of projects closes what is asked in the prompt area,
            # and the agent would be told that its form was left.
            raise RigError(
                f"{held.title} asks for a form in the prompt area, which going to "
                f"{workspace.name} would close: fill it in, or leave it with C-g"
            )
        frame.switch(workspace)
    view = ed.show(session.buffer, ROLE, focus=True)
    cell = _cell(session, frame, view)
    if cell is not None:
        frame.focus_view(cell.view)
    else:
        view.selections.set([(len(session.buffer), len(session.buffer))])
    return view


def _killed(buffer: Buffer) -> None:
    """A conversation's buffer is being killed, by whatever means: its
    session ends and its process is stopped."""
    session = session_of(buffer)
    if session is None or session.buffer is not buffer:
        return
    del buffer.locals["agent_session"]
    session.detached = True
    session.transcript.release()  # the pictures that its text showed
    cell = session.cell
    if isinstance(cell, Minibuffer):
        cell.close()
        session.cell = None
    with contextlib.suppress(ValueError):
        sessions().remove(session)
    agent_session_changed.run(session, "state")  # a list of the sessions has one fewer
    session.close()
    from rig.std import agent_worktree

    agent_worktree.ended(session)  # which does nothing for a session in no worktree
    log = session.log
    if log is not None and ed.buffers.get(log.name) is log:
        ed.buffers.kill(log)


def _workspaces_changed() -> None:
    """A project that is no longer there has no conversations."""
    present = list(ed.workspaces)
    for session in list(sessions()):
        if session.workspace not in present:
            ed.buffers.kill(session.buffer)


buffer_killed.add(_killed)
workspaces_changed.add(_workspaces_changed)


# -- permission requests ----------------------------------------------------------------


def _question(session: Session, asking: Asking) -> str:
    request = asking.request
    title = one_line(request.tool_call.title or "") or "use a tool"
    keys = option_keys(request.options)
    answers = "  ".join(f"{key} {option.name}" for key, option in keys.items())
    return f"{session.title} asks: {title}?  {answers}"


def _questions() -> set[int]:
    """The frames in whose prompt area a permission request is being asked."""
    return keep("agent questions", set[int])


async def _ask(session: Session) -> None:
    """Ask about the permission requests of SESSION in the prompt area,
    oldest first and one at a time.  A frame shows one question, and the
    next key answers the question that is on the screen: a request that
    arrives meanwhile waits until the one before it is answered.  C-g leaves
    the requests waiting."""
    frame = _frame()
    questions = _questions()
    if frame.id in questions:
        return  # a question is on the screen, and this one is asked after it
    questions.add(frame.id)
    try:
        while True:
            asking = next(iter(session.waiting()), None)
            if asking is None or not await _ask_one(session, asking, frame):
                return
    finally:
        questions.discard(frame.id)


async def _ask_one(session: Session, asking: Asking, frame: Frame) -> bool:
    """Ask about one request, with one key for each option.  False if the
    user left it waiting."""
    loop = asyncio.get_running_loop()
    choices = option_keys(asking.request.options)
    question = _question(session, asking)
    while not asking.answer.done():
        pressed: asyncio.Future[str] = loop.create_future()
        # The request may be answered while the key is waited for, because
        # its turn was cancelled or a link was clicked: the wait is for
        # whichever comes first.
        either: asyncio.Future[None] = loop.create_future()

        def came(_: Any, either: asyncio.Future[None] = either) -> None:
            if not either.done():
                either.set_result(None)

        pressed.add_done_callback(came)
        asking.answer.add_done_callback(came)
        frame.key_waiters.append(pressed)
        frame.show_keys(question)
        try:
            # A command gives up the lane meanwhile, so that the key can arrive.
            await ed.dispatcher.wait(either)
        finally:
            frame.clear_keys()
            if pressed in frame.key_waiters:
                frame.key_waiters.remove(pressed)
            asking.answer.remove_done_callback(came)
        if not pressed.done() or pressed.cancelled():
            return True  # answered meanwhile
        key = pressed.result()
        if key in ("C-g", "<escape>"):
            ed.message(f"{session.title} still waits for an answer")
            return False
        chosen = choices.get(key)
        if chosen is not None:
            session.answer(asking, chosen.id)
            return True
        question = f"Answer with one of the keys.  {_question(session, asking)}"
    return True


def _on_screen(session: Session, frame: Frame) -> bool:
    """Whether a window or a panel of FRAME shows the conversation of SESSION."""
    return any(view.buffer is session.buffer for view in frame.views_in_order())


def _requested(session: Session, asking: Asking) -> None:
    """The agent of SESSION asks for a permission.  The options are under
    the tool call, and nothing is asked in the prompt area: a key that was
    meant as text is never taken as an answer.  Where the frame that has the
    keyboard shows the conversation, a message says what is asked.  Where it
    does not, `rig/std/agent_budget.py` rings its bell and says who waits
    (doc/ACP.md 11.1 and doc/SUPERVISION.md 7)."""
    frame = asked_frame(session)
    if frame is not None and _on_screen(session, frame):
        title = one_line(asking.request.tool_call.title or "") or "use a tool"
        ed.message(f"{session.title} asks: {title}", frame=frame)


def asked_frame(session: Session) -> Frame | None:
    """The frame that is told of a request of SESSION: the one that has the
    keyboard, or the session's own before any has had it.  None if that
    frame has gone."""
    frame = ed.last_frame if ed.last_frame is not None else session.frame
    return frame if frame is not None and frame.id in ed.frames else None


def _choose(kind: str) -> None:
    """Answer the oldest permission request of this conversation with its
    first option of KIND."""
    session = _here()
    asking = next(iter(session.waiting()), None)
    if asking is None:
        raise RigError(f"{session.title} waits for no answer")
    frame = _frame()
    if board_rows(frame.focus.buffer) is not None:
        from rig.std import agent_board

        # On the board the request is not in sight but for the echo area.
        agent_board.check_shown(frame, session, asking)
    option = next((o for o in asking.request.options if o.kind == kind), None)
    if option is None:
        offered = ", ".join(o.name for o in asking.request.options)
        raise RigError(
            f"{session.title} offers no way to {KINDS[kind]}: it offers {offered} (agent.answer)"
        )
    session.answer(asking, option.id)


def _answer_link(session: Session, entry: Entry, option_id: str) -> None:
    """Answer the request that is drawn under ENTRY with the option that
    was clicked."""
    asking = next((a for a in session.waiting() if a.entry is entry), None)
    if asking is not None and any(o.id == option_id for o in asking.request.options):
        session.answer(asking, option_id)


# -- forms (doc/ACP.md 6.2) ---------------------------------------------------------------


def _forms() -> list[tuple[Session, Frame]]:
    """The forms that are being filled in, oldest first: for each, its
    session and the frame in whose prompt area it is asked."""
    return keep("agent forms", list[tuple[Session, Frame]])


def form_frame(session: Session) -> Frame | None:
    """The frame in whose prompt area a form of SESSION is asked, or None."""
    return next((frame for other, frame in _forms() if other is session), None)


def form_in(frame: Frame) -> Session | None:
    """The session whose form is asked in the prompt area of FRAME, or None.
    The newest, if there are several: its question is the one on top."""
    return next((session for session, other in reversed(_forms()) if other is frame), None)


async def _elicit(session: Session, form: acp.Elicitation) -> dict[str, Any]:
    """Ask the fields of FORM, one after another, in the prompt area of the
    frame of SESSION.  A form that is left is answered as cancelled."""
    frame = ed.last_frame if ed.last_frame is not None else session.frame
    if frame is None or frame.id not in ed.frames:
        return acp.declined()
    info = ed.start_task(
        _fill(session, form), name=f"agent {session.label} form", frame=frame, owner=__name__
    )
    asked = (session, frame)
    _forms().append(asked)
    try:
        answer: Any = await info.task
    except Quit:
        answer = None
    except asyncio.CancelledError:
        if not info.task.done():
            # The form was taken away with its turn: its question goes too.
            info.task.cancel()
            raise
        answer = None  # the task of the form was stopped by something else
    finally:
        _forms().remove(asked)
    # A task that was stopped has no answer: the form was not filled in.
    return cast(dict[str, Any], answer) if isinstance(answer, dict) else acp.declined()


def _choice(field: acp.FormField, word: str) -> str | None:
    """The value of the choice of FIELD that WORD names, by its name or its
    value, or None if it names none."""
    folded = word.casefold()
    for choice in field.choices:
        if folded in (choice.name.casefold(), choice.value.casefold()):
            return choice.value
    return None


def _from_text(field: acp.FormField, typed: str) -> Any:
    """What was TYPED for FIELD, as the value that the form wants.  Raises
    ValueError if it is not one."""

    def one(word: str) -> str:
        if not field.choices:
            return word
        value = _choice(field, word)
        if value is None:
            raise ValueError(f"one of {', '.join(choice.name for choice in field.choices)}")
        return value

    if field.kind == "boolean":
        if typed.casefold() in ("y", "yes", "true", "on"):
            return True
        if typed.casefold() in ("n", "no", "false", "off"):
            return False
        raise ValueError("yes or no")
    if field.kind == "integer":
        return int(typed)
    if field.kind == "number":
        return float(typed)
    if field.kind == "array":
        return [one(word.strip()) for word in typed.split(",") if word.strip()]
    return one(typed)


def _from_answer(question: acp.Question, typed: str) -> dict[str, Any]:
    """The values of the fields of QUESTION for what was TYPED.  A question
    that may be answered in the user's own words takes what names none of
    its choices as those words.  Raises ValueError if nothing fits."""
    field, other = question.field, question.other
    if other is None:
        return {field.name: _from_text(field, typed)}
    found: dict[str, Any] = {}
    if field.kind == "array":
        words = [word.strip() for word in typed.split(",") if word.strip()]
        picked = [value for word in words if (value := _choice(field, word)) is not None]
        own = [word for word in words if _choice(field, word) is None]
        if picked:
            found[field.name] = picked
        if own:
            found[other.name] = ", ".join(own)
    else:
        value = _choice(field, typed)
        found = {field.name: value} if value is not None else {other.name: typed}
    if field.required and field.name not in found:
        raise ValueError(f"one of {', '.join(choice.name for choice in field.choices)}")
    return found


def _as_text(field: acp.FormField) -> str:
    """The default of FIELD, as what would be typed for it."""
    default = field.default
    if default is None:
        return ""
    if isinstance(default, bool):
        return "yes" if default else "no"
    names = {choice.value: choice.name for choice in field.choices}
    if isinstance(default, list):
        return ", ".join(names.get(str(item), str(item)) for item in cast(list[Any], default))
    return names.get(str(default), str(default))


def _form_label(question: acp.Question, at: int, count: int) -> str:
    """The prompt for the question AT of COUNT: its title, which question of
    how many it is, and what it takes.  `_fill_in` puts the question's text
    before it, and the conversation has the question with its choices
    (doc/ACP.md 26.3)."""
    field = question.field
    notes = [f"{at + 1} of {count}"] if count > 1 else []
    if field.kind == "boolean":
        notes.append("yes or no")
    elif field.kind == "array" and not field.choices:
        notes.append("several, with commas")
    if not field.required:
        notes.append("may be empty")
    if field.kind == "array" and field.choices:
        # Near the end, as it says how the answer is made and sent.
        notes.append("several: <return> adds one, <return> again sends")
    if count > 1:
        notes.append("<left> and <right> go between the questions")
    title = field.title or field.name
    return f"{title} ({', '.join(notes)}): " if notes else f"{title}: "


def _completer(field: acp.FormField) -> completion.Completer | None:
    """What completes an answer to FIELD: its choices, each with what the
    agent says of it beside it."""
    if field.kind == "boolean":
        return completion.choices(["yes", "no"])
    if not field.choices:
        return None
    offered = [
        Candidate(choice.name, one_line(choice.description or "")) for choice in field.choices
    ]
    if field.kind == "array":
        return _SeveralCompleter(offered)
    return completion.FunctionCompleter(lambda text: completion.rank(offered, text, "substring"))


class _SeveralCompleter:
    """What completes an answer of several choices, with commas between
    them: the choices for the one that is being typed, which is what is
    after the last comma before the cursor, but for those that were already
    chosen.  A choice that is taken, with `<return>` or `<tab>`, is put in
    that one's place with a comma after it, and the prompt stays open for
    the next: `<return>` with no choice highlighted sends the answer."""

    def __init__(self, offered: list[Candidate]) -> None:
        self.offered = offered

    async def candidates(self, text: str, pos: int) -> list[Candidate]:
        pos = max(0, min(pos, len(text)))
        start = text.rfind(",", 0, pos) + 1
        while start < pos and text[start].isspace():
            start += 1
        rest = text[:start] + text[pos:]
        chosen = {word.strip().casefold() for word in rest.split(",") if word.strip()}
        return [
            Candidate(found.text, found.annotation, Part(start, pos, f"{found.text}, ", more=True))
            for found in completion.rank(self.offered, text[start:pos], "substring")
            if found.text.casefold() not in chosen
        ]


async def _fill(session: Session, form: acp.Elicitation) -> dict[str, Any]:
    try:
        return await _fill_in(session, form)
    except Quit:
        return acp.declined()  # C-g: the form was left


async def _fill_in(session: Session, form: acp.Elicitation) -> dict[str, Any]:
    """Ask the questions of FORM, one after another.  `<prior>` and `<next>`
    go back and forth between them, keeping what was typed, so that an
    answer can be changed before the form is sent (doc/ACP.md 26.3).
    `<return>` on the last question sends the answers, unless a question
    that must be answered has none: that one is asked again."""
    asked = acp.questions(form)
    # The values of each question's fields, by its place, and what was typed
    # for it, by its field's name, as the conversation shows it.
    found: dict[int, dict[str, Any]] = {}
    replies: dict[str, str] = {}
    at = 0
    while True:
        question = asked[at]
        session.form_asks(form, at, replies)
        field = question.field
        # The prompt is where the user looks while answering, so it says the
        # question whole, wherever the conversation is.  Where the frame does
        # not show the conversation, it also says whose form it is, and the
        # form's message stands for a question that has no text of its own.
        frame = form_frame(session)
        away = frame is None or not _on_screen(session, frame)
        said = one_line(question.text or (form.message if away else ""))
        label = _form_label(question, at, len(asked))
        if said:
            label = f"{said}  {label}"
        if away:
            label = f"{session.title}: {label}"
        name = field.title or field.name
        initial = replies.get(field.name, _as_text(field) if at not in found else "")
        by = 1
        # Drawn just above the input cell, where the user's eyes are.
        cell = session.cell
        anchor = cell.view.id if cell is not None and not cell.closed else None
        try:
            typed = await ed.minibuffer.read(
                label,
                initial=initial,
                completer=_completer(field),
                steps=len(asked) > 1,
                anchor=anchor,
            )
            stepped = False
        except Step as step:
            typed, by, stepped = step.text, step.by, True
        typed = typed.strip()
        if not typed:
            if field.required and not stepped:
                ed.message(f"{name} wants something", "warning")
                continue
            found.pop(at, None)
            replies.pop(field.name, None)
        else:
            try:
                found[at] = _from_answer(question, typed)
                replies[field.name] = typed
            except ValueError as exc:
                wanted = "a number" if field.kind in ("integer", "number") else str(exc)
                ed.message(f"{name} wants {wanted}", "warning")
                continue
        if stepped and not 0 <= at + by < len(asked):
            last = by > 0
            ed.message("This is the last question" if last else "This is the first question")
            continue
        if stepped or at + 1 < len(asked):
            at += by
            continue
        # The last question was answered: every one that must be is sent.
        missing = next(
            (n for n, q in enumerate(asked) if q.field.required and n not in found), None
        )
        if missing is None:
            break
        at = missing
        ed.message(f"{asked[at].field.title or asked[at].field.name} wants something", "warning")
    answers: dict[str, Any] = {}
    for n in sorted(found):
        answers.update(found[n])
    session.form_asks(form, -1, replies)
    return acp.accepted(answers)


# -- the completer of a prompt (doc/ACP.md 10.4) --------------------------------------------


class _Completer:
    """What a prompt for an agent offers: the agent's own commands after a
    `/` at the start, each with what the agent says of it, and the files of
    the project after an `@`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    async def candidates(self, text: str, pos: int) -> list[Candidate]:
        pos = max(0, min(pos, len(text)))
        start = pos
        while start > 0 and not text[start - 1].isspace():
            start -= 1
        word = text[start:pos]
        if start == 0 and word.startswith("/"):
            found: list[Candidate] = []
            for item in self.session.commands:
                if item.name.casefold().startswith(word[1:].casefold()):
                    note = f"{item.description}  ({item.hint})" if item.hint else item.description
                    name = f"/{item.name}"
                    found.append(Candidate(name, note, Part(0, pos, f"{name} ")))
            return found
        if word.startswith("@"):
            listed = await apropos.files_of(ed, self.session.root)
            ranked = completion.rank((Candidate(name) for name in listed), word[1:], "fuzzy")
            # A name with white space in it is put in as a token is written.
            return [
                Candidate(f"@{c.text}", "", Part(start, pos, f"{context.named(c.text)} "))
                for c in ranked[:MAX_FILES]
            ]
        return []


# -- commands ---------------------------------------------------------------------------


@command(name="agent.new")
async def agent_new(
    agent: Annotated[str, Ask.choice("Agent: ", _names)] = "", worktree: str = ""
) -> None:
    """Start a conversation with an agent in this project.  The first time
    that an agent is started in a project, it is asked about.  When another
    session of the project is alive, the new one is offered a git worktree
    of its own, so that the two do not write to the same files: the option
    `agent_worktree` says whether that is asked.  WORKTREE names the branch
    of a worktree to make, and nothing is then asked about it."""
    from rig.std import agent_worktree

    frame = _frame()
    profile = _profile(agent)
    root = _root(frame)
    workspace = frame.workspace
    if await _agreed(profile, root):
        await agent_worktree.open_new(frame, workspace, profile, root, worktree.strip())


def _of_root(root: Path, name: str) -> str:
    """The value of the option NAME, which is text, for the project in
    ROOT: what the project's settings file says, or else what the user set.
    A conversation is no file of the project, so the file is asked here."""
    file = root / project.DIRECTORY / project.FILE
    with contextlib.suppress(OSError):
        if file.is_file():
            found: Any = project.read(root).general.get(name)
            if isinstance(found, str) and found:
                return found
    return str(getattr(ed.options, name))


def _default(root: Path) -> str:
    """The agent that `agent_default` names for the project in ROOT."""
    return _of_root(root, "agent_default")


# -- the buffer tools (doc/ACP.md 28) -------------------------------------------------------


def tool_server() -> tools.Server:
    """The socket that the agents' MCP servers send their requests to."""
    return keep(status.TOOLS, tools.Server)


async def _servers(session: Session) -> list[dict[str, Any]]:
    """The MCP servers that the agent of SESSION is told of: Rig's own, for
    the buffer tools, unless the option `agent_buffer_tools` is off."""
    if not ed.options.agent_buffer_tools:
        return []
    server = tool_server()
    try:
        socket_path = paths.runtime_dir() / f"agent-mcp-{os.getpid()}.sock"
        paths.check_socket_path(socket_path)
        await server.start(socket_path)
    except OSError as exc:
        # A session without the tools is still a session.
        ed.message(f"{session.title} has no buffer tools: {exc}", "warning", frame=session.frame)
        return []
    return [tools.entry(socket_path, server.add(session))]


# -- unsaved buffers (doc/ACP.md 12.2) -------------------------------------------------------


def unsaved(session: Session) -> list[Buffer]:
    """The buffers of the project of SESSION that visit a file and have
    changes that are not saved.  An agent reads files, so it sees none of
    those changes.  A session in a worktree of its own reads that worktree's
    files, and no other session reads them (doc/ACP.md 29.6)."""
    if session.worktree is not None:
        root = session.root.resolve()
        return [
            buffer
            for buffer in ed.buffers
            if buffer.file is not None
            and buffer.modified
            and buffer.file.resolve().is_relative_to(root)
        ]
    # Not the files of a worktree of Rig's that this session does not work
    # in, whether that worktree has a session now or was kept when its
    # session closed.  A session that was started in a project that was made
    # from a worktree works in that worktree, and reads its files.
    root = session.root.resolve()

    def elsewhere(file: Path) -> bool:
        record = worktrees.containing(file.resolve().parent)
        return record is not None and not root.is_relative_to(Path(record.path))

    listed = ed.workspaces.listed(session.workspace)
    return [
        buffer
        for buffer in listed
        if buffer.file is not None and buffer.modified and not elsewhere(buffer.file)
    ]


async def _settled(session: Session) -> bool:
    """Whether a prompt may be sent to the agent of SESSION, as far as
    unsaved buffers go.  The option `agent_unsaved` says what is done about
    them: with `ask`, the user says."""
    if session.has_tools:
        return True  # the agent reads the unsaved text itself (doc/ACP.md 28.6)
    found = unsaved(session)
    if not found:
        return True
    # The settings of the project, and not the copy of them in a worktree,
    # which holds what was committed (doc/ACP.md 29.10).
    wanted = _of_root(trusted_root(session), "agent_unsaved")
    if wanted not in ("save", "ignore"):
        count = "1 buffer has" if len(found) == 1 else f"{len(found)} buffers have"
        wanted = await files.choice(
            f"{count} changes that {session.title} will not see: s save all, i ignore, q cancel ",
            {"s": "save", "i": "ignore"},
        )
        if wanted not in ("save", "ignore"):
            ed.message("The prompt was not sent")
            return False
    if wanted == "ignore":
        return True
    # Those that were saved meanwhile, by whatever means, need nothing.
    for buffer in [buffer for buffer in found if buffer.modified and buffer.file is not None]:
        if buffer.changed_on_disk():
            # Another program wrote the file: a save would write over that.
            raise RigError(
                f"{buffer.name} changed on disk and was not saved. The prompt was not sent"
            )
        try:
            await about_to_save.arun(buffer, buffer=buffer)
            if buffer.changed_on_disk():
                # A formatter may wait for a language server, and the file
                # was written meanwhile: by an agent that is working, perhaps.
                raise RigError(
                    f"{buffer.name} changed on disk and was not saved. The prompt was not sent"
                )
            buffer.save()
        except OSError as exc:
            raise RigError(
                f"{buffer.name} could not be saved: {exc}. The prompt was not sent"
            ) from None
    ed.update_frames()
    return True


@command(name="agent.show")
async def agent_show(conversation: str = "") -> None:
    """Show this project's conversation with an agent.  It asks which when
    there are several, and starts one when there is none.  CONVERSATION
    names one, as an item of the status bar does."""
    frame = _frame()
    named = next((s for s in sessions() if conversation and s.label == conversation), None)
    if named is not None:
        _show(named)
        return
    mine = _of_project(frame.workspace)
    if len(mine) == 1:
        _show(mine[0])
        return
    if mine:
        labels = [session.label for session in mine]
        chosen = await ed.minibuffer.read(
            "Conversation: ", completer=_choices(labels), submit_selects=True
        )
        found = next((session for session in mine if session.label == chosen), None)
        if found is None:
            raise RigError(f"There is no conversation {chosen!r}")
        _show(found)
        return
    root = _root(frame)
    name = _default(root)
    if not name:
        name = await ed.minibuffer.read(
            "Agent: ", completer=_choices(_names()), submit_selects=True
        )
    profile = _profile(name)
    workspace = frame.workspace
    if await _agreed(profile, root):
        from rig.std import agent_worktree

        # In a worktree of its own if the option says so, as `agent.new` does.
        await agent_worktree.open_new(frame, workspace, profile, root)


def _choices(items: list[str]) -> Any:
    from rig import completion

    return completion.choices(items)


@command(name="agent.send")
async def agent_send() -> None:
    """Send the prompt that the input cell holds.  Where there is no input
    cell, ask for the prompt in the prompt area.  While a turn runs, the
    prompt steers it, waits for it to end or is sent at once, as the
    agent's profile says (`busy`)."""
    await _submit(queue=False)


@command(name="agent.queue")
async def agent_queue() -> None:
    """Send the prompt that the input cell holds when the turn that runs
    has ended, and not into that turn.  With no turn running, it is sent
    at once."""
    await _submit(queue=True)


async def _submit(*, queue: bool) -> None:
    session = _here()
    if session.resting:
        await _restart(session)
        return
    cell = session.cell
    if not isinstance(cell, Minibuffer) or cell.closed:
        await _prompt(session, queue=queue)
        return
    if cell.candidates and cell.selected >= 0:
        # A candidate is highlighted: <return> takes it, and sends nothing yet.
        cell.accept_candidate()
        return
    text = cell.text
    if not text.strip() and not session.attachments:
        return
    session.check_ready()
    if not await _settled(session):
        return
    # The question about unsaved buffers may have been open for a while.
    text = cell.text
    if cell.closed or (not text.strip() and not session.attachments):
        return
    session.check_ready()
    prompt = _as_prompt(session, text)
    cell.submit()  # which keeps the prompt in the history
    session.attached.clear()
    session.attachments.clear()
    cell.text = ""
    session.show_previews()
    _send(session, prompt, queue=queue)


def _send(session: Session, prompt: Prompt, *, queue: bool = False) -> None:
    if not session.send(prompt, queue=queue):
        ed.message(f"Queued until {session.title} has finished: agent.unqueue takes it back")
    from rig.std import agent_budget

    # The user has finished something: the notices that were held are said.
    agent_budget.boundary()


async def _prompt(session: Session, *, queue: bool = False) -> None:
    session.check_ready()
    history.in_memory(ed).add(HISTORY)
    text = await ed.minibuffer.read(
        f"{session.title}: ",
        history=HISTORY,
        completer=_Completer(session),
        initial=session.draft,
        faces=session.faces,
    )
    # What was typed is kept until it has been sent or queued: the question
    # about unsaved buffers may be left, and a save may fail.
    session.draft = text if text.strip() else ""
    if (text.strip() or session.attachments) and await _settled(session):
        session.check_ready()
        prompt = _as_prompt(session, text)
        session.attached.clear()
        session.attachments.clear()
        session.draft = ""
        _send(session, prompt, queue=queue)


@command(name="agent.prompt")
async def agent_prompt() -> None:
    """Move to the input cell of the conversation, or ask for a prompt in
    the prompt area where there is no input cell."""
    session = _here()
    if session.resting:
        # The conversation was brought back with the windows: this is the asking.
        await _restart(session)
        return
    frame = _frame()
    view = ed.show(session.buffer, ROLE, focus=True)
    cell = _cell(session, frame, view)
    if cell is not None:
        frame.focus_view(cell.view)
        return
    await _prompt(session)


def _attach(session: Session, *tokens: str) -> None:
    """Put TOKENS in the prompt that is being typed for SESSION: at the
    cursor of the input cell, or, where there is no input cell, at the end
    of what the next prompt begins with."""
    frame = _frame()
    view = ed.show(session.buffer, ROLE, focus=True)
    cell = _cell(session, frame, view)
    token = " ".join(tokens)
    attached = ", ".join(one[1:].strip('"') for one in tokens)  # the names, as they are said
    if cell is None:
        draft = session.draft
        between = "" if not draft or draft[-1].isspace() else " "
        session.draft = f"{draft}{between}{token} "
        ed.message(f"Attached {attached}: agent.prompt asks for the prompt")
        return
    buffer, pos = cell.buffer, cell.view.cursor.pos
    before = "" if pos == 0 or buffer[pos - 1].isspace() else " "
    after = "" if pos < len(buffer) and buffer[pos].isspace() else " "
    added = f"{before}{token}{after}"
    buffer.insert(pos, added)
    cell.view.selections.set([(pos + len(added), pos + len(added))])
    frame.focus_view(cell.view)
    ed.message(f"Attached {attached}")


@command(name="agent.add_file")
def agent_add_file(path: Annotated[Path, Ask.file("Attach file: ")]) -> None:
    """Attach a file to the prompt for this project's agent.  It is shown
    as a preview over the input cell, and the prompt carries it when it is
    sent: a picture as itself, to an agent that takes pictures, and any
    other file as a link, which the agent reads itself (doc/ACP.md 31.6)."""
    session = _here()
    _attach_files(session, [_file(session, path)])


# How long a frontend may take to show its dialog of files is up to the
# person; how long it may take to read a picture from the clipboard is not.
CHOOSE_WAIT = 3600.0
PASTE_WAIT = 5.0


def _file(session: Session, given: str | Path) -> Path:
    """The file GIVEN, read from the project's root when it is not absolute."""
    file = Path(given).expanduser()
    if not file.is_absolute():
        inside = session.root / file
        file = inside if inside.is_file() else file.resolve()
    if not file.is_file():
        raise RigError(f"There is no file {paths.abbreviate(file)}")
    return file


def _attach_files(session: Session, files: list[Path]) -> None:
    """Attach FILES to the prompt that is being typed for SESSION, with no
    token in its words: each is shown as a preview over the input cell, and
    is sent with the prompt (doc/ACP.md 31.6).  The conversation is shown,
    and its cell has the keyboard."""
    frame = _frame()
    view = ed.show(session.buffer, ROLE, focus=True)
    cell = _cell(session, frame, view)
    session.attach(files)
    names = session.names
    said = ", ".join(names.get(file) or context.name_of(file, session.root) for file in files)
    if cell is None:
        ed.message(f"Attached {said}: agent.prompt asks for the prompt")
        return
    frame.focus_view(cell.view)
    ed.message(f"Attached {said}")


@command(name="agent.attach")
async def agent_attach() -> None:
    """Choose files to attach to the prompt for this project's agent, with
    the system's dialog where the frontend has one, and otherwise in the
    prompt area, as `agent.add_file` asks (doc/ACP.md AT2).  Each is shown
    as a preview over the input cell.  This is the button at the start of
    the input cell's row."""
    session = _here()
    frame = _frame()
    if "choose_files" not in frame.capabilities:
        await ed.call("agent.add_file")
        return
    chosen: Any = await frame.request(
        "ui.choose_files", {"title": f"Attach files for {session.title}"}, timeout=CHOOSE_WAIT
    )
    if not isinstance(chosen, list) or not chosen:
        return  # nothing was chosen
    names = [str(one) for one in cast(list[Any], chosen) if isinstance(one, str) and one]
    files = [_file(session, name) for name in names]
    if files:
        _attach_files(session, files)


@command(name="agent.yank")
async def agent_yank() -> None:
    """Paste into the input cell what is on the system clipboard: files that
    were copied are attached, a picture is attached as a PNG file of the
    session's own, such as `pasted-1.png`, and text is yanked as `yank`
    yanks it (doc/ACP.md AT4).  What is attached is shown as a preview over
    the cell.  `C-y` in the input cell."""
    session = _here()
    frame = ed.frame
    reply: Any = None
    if frame is not None and frame.attached:
        with contextlib.suppress(RpcError, FrontendGone, NoFrame, TimeoutError):
            reply = await frame.request(
                "clipboard.get", "clipboard", ["files", "image", "text"], timeout=PASTE_WAIT
            )
    found = cast(dict[str, Any], reply) if isinstance(reply, dict) else {}
    copied = found.get("files")
    if isinstance(copied, list):
        names = [one for one in cast(list[Any], copied) if isinstance(one, str) and one]
        files = [Path(name) for name in names if Path(name).is_file()]
        if files:
            _attach_files(session, files)
            return
    picture = found.get("image")
    if isinstance(picture, dict):
        data = cast(dict[str, Any], picture).get("data")
        try:
            raw = base64.b64decode(data, validate=True) if isinstance(data, str) else b""
        except binascii.Error, ValueError:
            raw = b""
        if raw:
            try:
                path = session.paste_picture(raw)
            except OSError as error:
                raise RigError(f"Could not keep the pasted picture: {error}") from None
            _attach_files(session, [path])
            return
    await ed.call("yank")


@command(name="agent.detach")
def agent_detach(what: str) -> None:
    """Take WHAT out of the prompt that is being typed for this project's
    agent: a file that is attached, by its path, or a token that names a
    file, from every place in the words where it is written, with the space
    after it.  The small x on a preview over the input cell (doc/ACP.md
    31.5)."""
    session = _here()
    if session.detach(Path(what)):
        ed.message(f"Removed {session.names.get(Path(what)) or Path(what).name}")
        return
    cell = session.cell
    if not isinstance(cell, Minibuffer) or cell.closed:
        return
    buffer = cell.buffer
    text = buffer.text
    # A token is a word of its own, which what ends a sentence may follow.
    ends = re.escape(context.AFTER)
    found = re.finditer(rf"(?<!\S){re.escape(what)}(?=\s|$|[{ends}])[ \t]?", text)
    spans = [match.span() for match in found]
    for start, end in reversed(spans):
        buffer.delete(start, end)
    if spans:
        name = what[1:].strip('"')
        ed.message(f"Removed {name}")


@command(name="agent.add_selection")
def agent_add_selection() -> None:
    """Attach the text that is selected in the window that was last used to
    the prompt for this project's agent.  A token such as `@rig/git.py:10-20`
    is put in the input cell, and the prompt carries the text as it was when
    it was attached."""
    session = _here()
    window = last_window(_frame())
    found = _selected(window, session.root) if window is not None else None
    if found is None:
        where = f" in {window.buffer.name}" if window is not None else ""
        raise RigError(f"Nothing is selected{where}")
    session.attached[found.token] = found
    _attach(session, found.token)


@command(name="agent.unqueue")
def agent_unqueue(conversation: str = "", key: str = "") -> None:
    """Take a queued prompt back into the input cell, in front of what is
    typed there: the one that the cursor is on, or else the one that was
    queued last.  A prompt is queued when it is sent while the agent works,
    and is sent when the turn ends.  The button of a queued prompt names
    its CONVERSATION and its KEY (doc/ACP.md 9.3)."""
    if conversation:
        found = next((s for s in sessions() if s.label == conversation), None)
        if found is None:
            raise RigError(f"There is no conversation {conversation}")
        session = found
    else:
        session = _here()
    if key:
        chosen: int | None = int(key) if key.isdigit() else -1
    else:
        chosen = _queued_at(session)
    prompt = session.unqueue(chosen)
    if prompt is None:
        if chosen is not None:
            raise RigError("That prompt is no longer queued: it has been sent")
        raise RigError(f"No prompt is queued for {session.title}")
    session.attached.update(prompt.selections)
    session.attachments[:0] = [path for path in prompt.attached if path not in session.attachments]
    session.show_previews()
    frame = _frame()
    view = ed.show(session.buffer, ROLE, focus=True)
    cell = _cell(session, frame, view)
    if cell is None:
        session.draft = f"{prompt.text}\n{session.draft}" if session.draft else prompt.text
        ed.message("Taken back: agent.prompt asks for the prompt")
        return
    typed = cell.text
    cell.text = f"{prompt.text}\n{typed}" if typed.strip() else prompt.text
    frame.focus_view(cell.view)


def _queued_at(session: Session) -> int | None:
    """The key of the queued prompt that the cursor is on, in the view of
    the conversation of SESSION that has the keyboard.  None if it is on
    none."""
    view = _conversation(session)
    if view is None:
        return None
    for span in session.buffer.layer("agent").at(view.cursor.pos):
        found = span.get(QUEUED_KEY)
        if isinstance(found, int):
            return found
    return None


@command(name="agent.cancel")
def agent_cancel() -> None:
    """Stop the turn that is running.  The agent is asked to stop, and every
    permission request that waits is answered as cancelled."""
    session = _here()
    if not session.cancel():
        raise RigError(f"{session.title} is not working")
    ed.message(f"Asked {session.title} to stop")


@command(name="agent.allow")
def agent_allow() -> None:
    """Allow what the oldest permission request of this conversation asks for, this once."""
    _choose("allow_once")


@command(name="agent.allow_always")
def agent_allow_always() -> None:
    """Allow what the oldest permission request of this conversation asks
    for, and what the agent takes to be the same from now on."""
    _choose("allow_always")


@command(name="agent.reject")
def agent_reject() -> None:
    """Refuse what the oldest permission request of this conversation asks for, this once."""
    _choose("reject_once")


@command(name="agent.reject_always")
def agent_reject_always() -> None:
    """Refuse what the oldest permission request of this conversation asks
    for, and what the agent takes to be the same from now on."""
    _choose("reject_always")


@command(name="agent.answer")
async def agent_answer() -> None:
    """Answer the oldest permission request of an agent, in the prompt area,
    with one key for each of its options.  It works from any buffer."""
    asked = [session for session in sessions() if session.waiting()]
    if not asked:
        raise RigError("No agent waits for an answer")
    # The conversation that has the keyboard first, and then the oldest.
    frame = _frame()
    here = session_of(frame.focus.buffer)
    await _ask(here if here in asked else asked[0])


# -- tool calls (doc/ACP.md 10.5 and 11.2) -------------------------------------------------


def _conversation(session: Session) -> View | None:
    """The view that has the keyboard, if it shows the conversation of SESSION."""
    view = _frame().focus
    return view if view.buffer is session.buffer else None


def _link_at(session: Session, pos: int) -> tuple[str, ...] | None:
    """What the link at POS of the conversation does, if one is there."""
    for span in session.buffer.layer("agent").at(pos):
        found: Any = span.get(LINK)
        if found is not None:
            return tuple(found)
    return None


@mouse_hover.add
def _said_where_a_link_leads(view: Any, pos: int | None) -> None:
    """The pointer has rested at POS of VIEW: on a link in an agent's
    message, the message area says the address (doc/ACP.md 10.7, M5)."""
    if pos is None or session_of(view.buffer) is None:
        return
    for span in view.buffer.layer("agent").at(pos):
        address = span.get("help")
        if isinstance(address, str) and address:
            ed.message(address, frame=view.frame)
            return


def _address_at(session: Session, pos: int) -> tuple[str, int, int] | None:
    """The address of the link in an agent's message at POS of the
    conversation, and where its text starts and ends.  None if no link is
    there."""
    spans = list(session.buffer.layer("agent"))
    for span in session.buffer.layer("agent").at(pos):
        address = span.get("help")
        if isinstance(address, str) and address:
            # A link's text may be in several spans, one for each face in it,
            # with markup that is hidden between them.
            same = sorted((s for s in spans if s.get("help") == address), key=lambda s: s.start)
            start, end = span.start, span.end
            for other in same:  # forwards
                if other.start >= end and not _shown(session.buffer, end, other.start):
                    end = other.end
            for other in reversed(same):  # and backwards
                if other.end <= start and not _shown(session.buffer, other.end, start):
                    start = other.start
            return address, start, end
    return None


def _follow(session: Session, pos: int) -> bool:
    """Do what the link at POS of the conversation does.  False if no link
    is there.  A link in an agent's message opens its address in the
    browser, if it is a web address, and a file that the message names in
    Rig (doc/ACP.md 10.7, M5)."""
    what = _link_at(session, pos)
    if what is None:
        found = _address_at(session, pos)
        if found is None:
            return False
        links.browse(found[0])
        return True
    if what[0] == filelinks.OPEN:
        _open_named(session, what[1], int(what[2]), int(what[3]))
        return True
    if what[0] == "picture":
        # Shown enlarged where the frontend can (doc/ACP.md 10.10, I6).  In
        # one that cannot, `RET` opens the tool call's file, as before.
        if not media_commands.can_enlarge():
            return False
        media_commands.enlarge(what[1], what[2])
        return True
    entry = session.entry_at(pos)
    if entry is None:
        return False
    if what[0] == "answer":
        _answer_link(session, entry, what[1])
    elif what[0] == "diff":
        _compare(session, entry)
    elif what[0] == "output":
        _show_output(session, entry)
    elif what[0] in ("expand", "collapse"):
        session.open_output(entry, what[0] == "expand")
    elif what[0] == "group":
        session.toggle_group(entry)
    elif what[0] == "tool":
        session.toggle_details(entry)
    elif what[0] == "open":
        _open_tool(session, entry)
    elif what[0] == "unsaved":
        _compare_unsaved(session, what[1])
    return True


def _elsewhere(session: Session) -> None:
    """Give the keyboard to a window that does not show the conversation of
    SESSION, if there is one, so that what is shown next leaves the
    conversation in sight."""
    frame = _frame()
    other = next((w for w in frame.windows() if w.buffer is not session.buffer), None)
    if other is not None:
        frame.focus_view(other)


def _compare(session: Session, entry: Entry, home: Buffer | None = None) -> None:
    """Show the change that the tool call ENTRY carries: what the file held
    at the left of what it will hold (doc/ACP.md 11.2).  HOME is the buffer
    to go back to when the comparison is closed, which is the board when the
    comparison was asked for there, and otherwise the conversation."""
    found = entry.diff
    if found is None:
        raise RigError("This tool call changes no file")
    name = Path(found.path).name
    diff_commands.close_last()  # which frees the names of its buffers
    old = diff_commands.temporary(f"*{name}: before*", found.old_text or "", found.path)
    new = diff_commands.temporary(f"*{name}: after*", found.new_text, found.path)
    shown = diff_commands.open_diff(old, new, title=f"{session.title}: {name}", made=[old, new])
    frame, window = shown.frame, shown.new

    def back(closed: bool) -> None:
        """The comparison was closed: the window that showed the new text
        shows the conversation again, if nothing does, and the conversation
        has the keyboard if that window had it.  A comparison that ended
        because the user showed something else in one of its windows leaves
        what the user showed, and the keyboard, where they are."""
        if not closed or frame.id not in ed.frames or window not in frame.windows():
            return
        if window.buffer is not new:
            return  # the user has put something else there
        there = frame.focus is window
        if home is not None:
            if ed.buffers.get(home.name) is not home:
                return
            shown = next((v for v in frame.views_in_order() if v.buffer is home), None)
            if shown is None:
                window.show(home)
                shown = window
            if there:
                frame.focus_view(shown)
            return
        if session.detached or frame.workspace is not session.workspace:
            return
        if not _on_screen(session, frame):
            window.show(session.buffer)
        if there:
            view = next(w for w in frame.windows() if w.buffer is session.buffer)
            cell = _cell(session, frame, view)
            frame.focus_view(cell.view if cell is not None else view)

    shown.on_end = back


def _compare_unsaved(session: Session, name: str) -> None:
    """Show the file that the agent calls NAME as it is on the disk at the
    left of its buffer, whose unsaved text the agent wrote under
    (doc/ACP.md 12.3)."""
    file = session.path(name)
    buffer = ed.buffers.find_file(file)
    if buffer is None:
        raise RigError(f"No buffer visits {paths.abbreviate(file)} any more")
    _elsewhere(session)
    diff_commands.with_file(buffer)


def _located(session: Session, entry: Entry) -> None:
    """A tool call of the agent of SESSION names a place in a file.  With
    the option `agent_follow`, the window that was last used shows it.  The
    keyboard stays where it is."""
    if not ed.options.agent_follow or not entry.locations:
        return
    frame = session.frame
    if frame is None or frame.id not in ed.frames or frame.workspace is not session.workspace:
        return
    window = last_window(frame)
    place = entry.locations[0]
    file = session.path(place.path)
    if window is None or not file.is_file():
        return
    try:
        buffer = ed.buffers.visit(file)
    except OSError:
        return
    window.show(buffer)
    pos = buffer.line_start(max(1, min(buffer.line_count, place.line or 1)))
    window.selections.set([(pos, pos)])
    window.reveal(pos, "center")
    frame.schedule_update()


def _show_output(session: Session, entry: Entry) -> None:
    """Show all of what the tool call ENTRY gave, in a buffer."""
    rows = entry.output
    if not rows:
        raise RigError("This tool call has no output")
    buffer = special_buffer(f"*agent output: {session.label}*", SpecialMode)
    buffer.insert(0, "\n".join(rows) + "\n")
    finish_special(buffer)
    ed.show(buffer, "output", focus=True)


def _open_named(session: Session, file: str, line: int, column: int) -> None:
    """Open FILE, which an agent's message names, at LINE and COLUMN, where
    0 is none (doc/ACP.md 10.7, M5).  It was there when the message was
    drawn, and may have gone since."""
    if not Path(file).is_file():
        raise RigError(f"There is no file {paths.abbreviate(Path(file))}")
    _elsewhere(session)
    open_location(file, line or 1, max(0, column - 1))


def _open_tool(session: Session, entry: Entry) -> None:
    """Open the file that the tool call ENTRY works at, at its line."""
    found = entry.diff
    if entry.locations:
        path, line = entry.locations[0].path, entry.locations[0].line or 1
    elif found is not None:
        path, line = found.path, 1
    elif entry.output:
        _show_output(session, entry)
        return
    else:
        raise RigError("This tool call names no file")
    file = Path(path).expanduser()
    if not file.is_absolute():
        file = session.root / file
    if not file.is_file():
        raise RigError(f"There is no file {paths.abbreviate(file)}")
    _elsewhere(session)
    open_location(str(file), line)


def _tool_for_diff(session: Session, *, oldest: bool = False) -> Entry:
    """The tool call that `agent.diff` is about: the one at the cursor, or
    else that of the oldest permission request that carries a change.

    With OLDEST it is the tool call of the oldest request, whatever that
    request carries.  That is for the board, which shows one request of a
    session, and whose keys answer that one: a comparison of another
    request's change would be taken for the change that is being allowed."""
    if oldest:
        asking = next(iter(session.waiting()), None)
        if asking is None:
            raise RigError("There is no change to compare here")
        if asking.entry is None or asking.entry.diff is None:
            title = one_line(asking.request.tool_call.title or "") or "use a tool"
            raise RigError(f"The request that waits changes no file: {title}")
        return asking.entry
    view = _conversation(session)
    at = session.entry_at(view.cursor.pos) if view is not None else None
    if at is not None and at.diff is not None:
        return at
    for asking in session.waiting():
        if asking.entry is not None and asking.entry.diff is not None:
            return asking.entry
    raise RigError("There is no change to compare here")


@command(name="agent.diff")
def agent_diff() -> None:
    """Compare what a file held with what a tool call of the agent makes of
    it: the tool call at the cursor, or else that of the oldest permission
    request.  `diff.close` goes back to the conversation.

    On the list of the sessions it compares the change of the request that
    the keys there answer, which is the oldest of the line's session, and
    `diff.close` goes back to the list."""
    session = _here()
    asked_in = _frame().focus.buffer
    home = asked_in if board_rows(asked_in) is not None else None
    _compare(session, _tool_for_diff(session, oldest=home is not None), home)


@command(name="agent.open")
async def agent_open() -> None:
    """Open what is at the cursor of a conversation: the file of a tool
    call, at its line; an answer to a permission request; all of a tool's
    output; a picture or a PDF, enlarged; a link in an agent's message, in
    the browser, or the file that the message names.  Anywhere else, move to
    the input cell."""
    session = _here()
    view = _conversation(session)
    if view is not None:
        pos = view.cursor.pos
        if _follow(session, pos):
            return
        entry = session.entry_at(pos)
        if entry is not None and entry.kind == "tool":
            _open_tool(session, entry)
            return
    await agent_prompt()


@command(name="agent.click")
def agent_click() -> None:
    """Put the cursor where the mouse was pressed in a conversation, and
    follow the link there, if there is one: an answer to a permission
    request, a comparison, all of a tool's output, a picture enlarged."""
    found = mouse_commands.target()
    mouse_commands.set_cursor()
    if found is None:
        return
    view, pos = found
    _pressed_links().discard(view.id)
    session = session_of(view.buffer)
    if session is not None and session.buffer is view.buffer and _follow(session, pos):
        # What the link did, such as folding a group of tool calls, moves
        # the text under the pointer: the press is not the start of a drag.
        _pressed_links().add(view.id)


def _pressed_links() -> set[int]:
    """The views in which the mouse was last pressed on a link."""
    return keep("agent pressed links", set[int])


@command(name="agent.drag")
def agent_drag() -> None:
    """Extend the selection to where the mouse has been dragged in a
    conversation, unless the press was on a link: the text under the
    pointer has moved, and a selection to it was not asked for."""
    found = mouse_commands.target()
    if found is not None and found[0].id in _pressed_links():
        return
    mouse_commands.drag()


# What the menu of a link in an agent's message offers, and of a file that
# the message names.  Labels are in sentence case (doc/INTERFACE.md W3).
LINK_MENU = [
    {"id": "open", "label": "Open link in browser"},
    {"id": "copy", "label": "Copy link address"},
    {"id": "copy_text", "label": "Copy link text"},
]
FILE_MENU = [
    {"id": "open", "label": "Open file"},
    {"id": "copy", "label": "Copy path"},
    {"id": "copy_text", "label": "Copy link text"},
]


@command(name="agent.context_menu")
async def agent_context_menu() -> None:
    """Show the menu of what is where the mouse was pressed in a
    conversation: for a link in an agent's message, to open it in the
    browser, or to copy its address or its text, and for a file that the
    message names, to open it, or to copy its path or the text."""
    found = mouse_commands.target()
    if found is None:
        return
    view, pos = found
    session = session_of(view.buffer)
    if session is None or session.buffer is not view.buffer:
        return
    link = _address_at(session, pos)
    if link is None:
        return
    named = _link_at(session, pos)
    named = named if named is not None and named[0] == filelinks.OPEN else None
    chosen = await links.menu(view.frame, FILE_MENU if named is not None else LINK_MENU)
    if chosen == "open":
        _follow(session, pos)
    elif chosen in ("copy", "copy_text"):
        _copy_link(session, pos, text=chosen == "copy_text")


def _copy_link(session: Session, pos: int, *, text: bool) -> None:
    """Copy the link in an agent's message at POS of the conversation: its
    address, or the path of the file that it opens, or with TEXT its text as
    it is shown."""
    link = _address_at(session, pos)
    if link is None:
        raise RigError("There is no link here")
    address, start, end = link
    if text:
        links.copy(_shown(session.buffer, start, end))
        return
    named = _link_at(session, pos)
    links.copy(named[1] if named is not None and named[0] == filelinks.OPEN else address)


def _cursor_of(session: Session) -> int:
    view = _conversation(session)
    if view is None:
        raise RigError("The conversation is not shown")
    return view.cursor.pos


@command(name="agent.copy_link_address")
def agent_copy_link_address() -> None:
    """Copy the address of the link at the cursor of a conversation, or the
    path of the file that it opens (doc/ACP.md 10.7, M5)."""
    session = _here()
    _copy_link(session, _cursor_of(session), text=False)


@command(name="agent.copy_link_text")
def agent_copy_link_text() -> None:
    """Copy the text of the link at the cursor of a conversation, as it is
    shown, without its markup (doc/ACP.md 10.7, M5)."""
    session = _here()
    _copy_link(session, _cursor_of(session), text=True)


def _shown(buffer: Buffer, start: int, end: int) -> str:
    """The text from START to END as it is shown: without what is hidden."""
    hidden = sorted(
        (max(span.start, start), min(span.end, end))
        for span in buffer.layer("agent")
        if span.get("invisible") and span.start < end and span.end > start
    )
    parts: list[str] = []
    at = start
    for a, b in hidden:
        if a > at:
            parts.append(buffer[at:a])
        at = max(at, b)
    parts.append(buffer[at:end])
    return "".join(parts)


def _step(direction: int) -> None:
    session = _here()
    view = ed.show(session.buffer, ROLE, focus=True)
    pos = view.cursor.pos
    places = [
        start + 1 if session.buffer[start] == "\n" else start
        for entry, start, end in session.places()
        if entry.kind == "tool" and end > start
    ]
    found = [p for p in places if p > pos] if direction > 0 else [p for p in places if p < pos]
    if not found:
        raise RigError("No more tool calls" if direction > 0 else "No earlier tool calls")
    target = found[0] if direction > 0 else found[-1]
    # A cursor that is inside a tool call's lines goes to the one before it.
    if direction < 0 and len(found) > 1 and session.entry_at(pos) is session.entry_at(target):
        target = found[-2]
    view.selections.set([(target, target)])
    view.reveal(target, "nearest")


# -- background tasks (doc/ACP.md 32) ---------------------------------------------------


async def _task(label: str, given: int) -> background.Task:
    """The background task whose shell is GIVEN, or the one that the user
    chooses, by its line, when GIVEN is 0."""
    sampler = background_tasks()
    if given:
        found = sampler.tasks.get(given)
        if found is None:
            raise RigError("That background task has ended")
        return found
    shown = sampler.shown()
    if not shown:
        raise RigError(background.UNLISTED if sampler.unlisted else background.EMPTY)
    lines = {sampler.line(task): task for task in shown}
    ranked = [Candidate(line) for line in lines]

    def found_lines(text: str) -> list[Candidate]:
        return [c for c in ranked if completion.matches(c.text, text, "substring")]

    chosen = await ed.minibuffer.read(
        label, completer=completion.FunctionCompleter(found_lines), submit_selects=True
    )
    task = lines.get(chosen)
    if task is None:
        raise RigError(f"There is no background task {chosen!r}")
    return task


@command(name="agent.background_tasks")
async def agent_background_tasks() -> None:
    """List what the agents' commands still run, with the CPU, the memory
    and the time of each.  The one chosen is shown in its conversation."""
    task = await _task("Background task: ", 0)
    _show_task(task)


@command(name="agent.show_background_task")
async def agent_show_background_task(task: int = 0) -> None:
    """Show the tool call that started a background task, in its
    conversation.  TASK is the process of its shell."""
    _show_task(await _task("Show background task: ", task))


def _show_task(task: background.Task) -> None:
    session = task.session
    if not isinstance(session, Session) or session not in sessions():
        name = background.first_line(task.command)
        raise RigError(f"The conversation that started {name} has ended")
    _show(session)
    place = session.place_of(task.entry) if task.entry is not None else None
    if place is None:
        return
    view = ed.show(session.buffer, ROLE, focus=True)
    view.selections.set([(place, place)])
    view.reveal(place, "nearest")


@command(name="agent.stop_background_task")
async def agent_stop_background_task(task: int = 0) -> None:
    """Stop a background task of an agent, and every program that it
    started.  TASK is the process of its shell; without it, which is asked."""
    chosen = await _task("Stop background task: ", task)
    loop = asyncio.get_running_loop()
    stopped = background_tasks().stop(chosen.pid, loop.call_later)
    if stopped is None:
        raise RigError("Rig cannot stop processes on Windows")
    ed.message(f"Stopped {background.first_line(stopped.command)}")


@command(name="agent.next")
def agent_next() -> None:
    """Move to the next tool call of the conversation."""
    _step(1)


@command(name="agent.previous")
def agent_previous() -> None:
    """Move to the previous tool call of the conversation."""
    _step(-1)


# -- modes and options (doc/ACP.md 13) -------------------------------------------------------


async def _pick(
    label: str, offered: list[tuple[str, str, str]], given: str = "", *, ordered: bool = False
) -> str:
    """One of OFFERED, each a value, its name and what is said of it: the
    one that GIVEN names, or else the one that the user chooses.  With
    ORDERED the candidates stay in the order of OFFERED, which says something."""
    if not given:
        ranked = [Candidate(name, note) for _, name, note in offered]

        def found(text: str) -> list[Candidate]:
            if not ordered:
                return completion.rank(ranked, text)
            return [c for c in ranked if completion.matches(c.text, text, "substring")]

        given = await ed.minibuffer.read(
            label, completer=completion.FunctionCompleter(found), submit_selects=True
        )
    wanted = given.strip().casefold()
    for value, name, _ in offered:
        if wanted in (value.casefold(), name.casefold()):
            return value
    raise RigError(f"There is no {label.rstrip(': ').lower()} {given!r}")


async def _told(session: Session, telling: Any) -> None:
    """Wait for the agent of SESSION to take a change, and say why if it does not."""
    try:
        await telling
    except RemoteError as exc:
        raise RigError(f"{session.title} refused: {exc.message}") from None
    except Gone:
        raise RigError(f"{session.title} has stopped") from None


@command(name="agent.mode")
async def agent_mode(mode: str = "") -> None:
    """Choose the mode of this conversation's agent, among the modes that
    it offers.  A mode in which the agent does not ask before it acts is
    asked about first."""
    session = _here()
    offered = session.mode_choices()
    if not offered:
        raise RigError(f"{session.title} offers no modes")
    chosen = await _pick("Mode: ", offered, mode)
    if not await _unguarded_agreed(session, chosen):
        return
    await _told(session, session.set_mode(chosen))
    now = session.mode
    ed.message(f"{session.title}: mode {now[1] if now else chosen}")


async def _unguarded_agreed(session: Session, mode: str) -> bool:
    """Whether MODE may be selected.  A mode in which the agent does not ask
    before it acts is asked about first, each time (doc/ACP.md 11.3)."""
    if mode not in session.profile.unguarded:
        return True
    # Rig cannot make an agent ask.  It can say when one will not.
    answer = await files.choice(
        f"{session.title} will not ask before it acts. Use this mode? (y yes, n no) ",
        {"y": "yes"},
    )
    if answer != "yes":
        ed.message("The mode was not changed")
        return False
    return True


@command(name="agent.model")
async def agent_model(model: str = "") -> None:
    """Choose the model of this conversation's agent, among the models that it offers."""
    session = _here()
    option = session.option("model")
    if option is None:
        raise RigError(f"{session.title} offers no choice of model")
    offered = [(c.value, c.name, c.description or "") for c in option.choices]
    chosen = await _pick("Model: ", offered, model)
    await _told(session, session.set_option(option.id, chosen))
    now = session.model
    ed.message(f"{session.title}: model {now[1] if now else chosen}")


@command(name="agent.effort")
async def agent_effort(level: str = "") -> None:
    """Choose how much this conversation's agent thinks, among the levels
    that it offers for its model."""
    session = _here()
    option = session.option(EFFORT)
    if option is None:
        raise RigError(f"{session.title} offers no choice of effort")
    offered = [(c.value, c.name, c.description or "") for c in option.choices]
    chosen = await _pick("Effort: ", offered, level, ordered=True)
    await _told(session, session.set_option(option.id, chosen))
    now = session.effort
    ed.message(f"{session.title}: effort {now[1] if now else chosen}")


def _values(session: Session, what: str) -> tuple[list[tuple[str, str, str]], str | None]:
    """The values that WHAT, `mode`, `model` or `effort`, can be set to,
    each a value, its name and what is said of it, and the one it is."""
    if what == "mode":
        mode = session.mode
        return session.mode_choices(), mode[0] if mode is not None else None
    option = session.option("model" if what == "model" else EFFORT)
    if option is None:
        return [], None
    return [(c.value, c.name, c.description or "") for c in option.choices], _chosen_value(option)


def _chosen_value(option: Any) -> str | None:
    current = option.current
    return current if isinstance(current, str) else None


@command(name="agent.choose")
async def agent_choose(what: str) -> None:
    """Choose the mode, the model or the effort of this conversation's
    agent (WHAT is `mode`, `model` or `effort`) from a menu at the pointer,
    which a click on it in the input cell shows (doc/ACP.md 10.4).  Where
    the frontend shows no such menu, it is asked in the prompt area."""
    choose = {"mode": agent_mode, "model": agent_model, "effort": agent_effort}.get(what)
    if choose is None:
        raise RigError(f"There is nothing called {what!r} to choose: mode, model or effort")
    session = _here()
    offered, current = _values(session, what)
    if not offered:
        raise RigError(f"{session.title} offers no choice of {what}")
    frame = _frame()
    if not frame.draws_menus:
        await choose()
        return
    items = [
        {"id": value, "label": f"{'✓' if value == current else '   '}  {name}"}
        for value, name, _ in offered
    ]
    chosen = await links.menu(frame, items)
    if chosen is not None and chosen != current:
        await choose(chosen)


@command(name="agent.quota")
async def agent_quota() -> None:
    """Show what is known of the limits of the plan of this conversation's
    account, one line for each window, in a menu at the pointer, which a
    click on the plan ring under the input cell shows (doc/ACP.md 30.4).
    "Ask again" asks the agent, where it is one that says.  Where the
    frontend shows no such menu, the lines are a message."""
    session = _here()
    name = session.profile.name
    found = quota.plan(name)
    now = time.time()
    said = quota.lines(found, now) if found is not None else []
    if not said:
        said = [quota.NOT_REPORTED]
    frame = _frame()
    asks = found is not None and found.asks
    if not frame.draws_menus:
        ed.message("; ".join(said))
        if asks:
            await session.ask_quota()
        return
    items = [{"id": f"line-{i}", "label": text} for i, text in enumerate(said)]
    if asks:
        items.append({"id": "again", "label": "Ask again"})
    if await links.menu(frame, items) == "again":
        await session.ask_quota()


@command(name="agent.connections")
async def agent_connections(name: str | None = None) -> None:
    """Say how the agents of this project are signed in, and which MCP
    servers they have, as the connections panel of the options sidebar does
    (doc/WORKSPACE.md 5.6): in a menu of lines where the frontend shows one,
    and as a message where it does not.  Given a server's NAME, say what is
    known of that server alone, which is what a click on its row does."""
    frame = _frame()
    described = connections.of_project(frame.editor, frame.workspace)
    said = connections.lines(described, name)
    if not said:
        raise RigError(f"No agent of this project has an MCP server called {name}")
    if name is not None or not frame.draws_menus:
        ed.message("; ".join(said))
        return
    await links.menu(frame, [{"id": f"line-{i}", "label": text} for i, text in enumerate(said)])


def _plan_changed(profile: str) -> None:
    """The figures of PROFILE's plan changed: its conversations show them.
    With no editor in this context, such as a server of terminal sessions
    that a test runs alone, there is no conversation to show them."""
    try:
        editor_module.current()
    except LookupError:
        return
    for session in sessions():
        if session.profile.name == profile:
            session.plan_changed()


quota.listeners[__name__] = _plan_changed


@command(name="agent.next_mode")
async def agent_next_mode() -> None:
    """Put this conversation's agent in its next mode, and after the last in
    the first.  A mode in which the agent does not ask before it acts is
    passed over: `agent.mode` chooses it, after it asks."""
    session = _here()
    offered = [m for m in session.mode_choices() if m[0] not in session.profile.unguarded]
    if not offered:
        raise RigError(f"{session.title} offers no modes")
    mode = session.mode
    values = [value for value, _, _ in offered]
    at = values.index(mode[0]) + 1 if mode is not None and mode[0] in values else 0
    chosen = offered[at % len(offered)]
    await _told(session, session.set_mode(chosen[0]))
    ed.message(f"{session.title}: mode {chosen[1]}")


@command(name="agent.set")
async def agent_set(option: str = "", value: str = "") -> None:
    """Set an option of this conversation's agent: it asks which of the
    options that the agent offers, and then which value."""
    session = _here()
    if not session.options:
        raise RigError(f"{session.title} offers no options")
    named = [(o.id, o.name, o.description or "") for o in session.options]
    ident = await _pick("Option: ", named, option)
    found = next(o for o in session.options if o.id == ident)
    if found.kind == "boolean":
        chosen = await _pick(f"{found.name}: ", [("on", "on", ""), ("off", "off", "")], value)
        await _told(session, session.set_option(ident, chosen == "on"))
    else:
        offered = [(c.value, c.name, c.description or "") for c in found.choices]
        chosen = await _pick(f"{found.name}: ", offered, value)
        # The option that holds the modes is asked about as `agent.mode` asks.
        if found.category == "mode" and not await _unguarded_agreed(session, chosen):
            return
        await _told(session, session.set_option(ident, chosen))
    ed.message(f"{session.title}: {found.name} is {chosen}")


# -- signing in and out (doc/ACP.md 8) -------------------------------------------------------


@command(name="agent.login")
async def agent_login(way: str = "") -> None:
    """Sign in to the agent of this conversation, with the vendor's own
    program.  It asks which way, if the agent has more than one: a way that
    is billed per token is listed last, and says so.  A way that runs in a
    terminal opens a tab of the terminal panel, and the agent is started
    again when the sign-in has finished.  Rig does not see the login."""
    session = _here()
    if session.state not in ("signed_out", "failed"):
        if session.state == "starting":
            raise RigError(f"{session.title} is still starting")
        if session.state == "ended":
            raise RigError(f"This session with {session.title} has ended")
        raise RigError(f"{session.title} is signed in already: agent.logout signs out")
    if session.signing_in:
        raise RigError(f"{session.title} is signing in already")
    launch = session.launch
    if launch is not None and launch.missing:
        # There is nothing to sign in to until it is installed.
        raise RigError(f"{session.title} cannot be started: {launch.missing}")
    offered = session.ways()
    if session.state == "failed":
        # There is no process to tell: only a terminal can sign in.
        offered = [found for found in offered if found.kind == "terminal"]
    if not offered:
        raise RigError(f"{session.title} offers no way to sign in: use its own program")
    if not way and len(offered) == 1 and not offered[0].per_token:
        way = offered[0].ident
    # The order says which way is meant to be used: it is kept.
    named = [(w.ident, w.name, w.note) for w in offered]
    ident = await _pick("Sign in: ", named, way, ordered=True)
    chosen = next(found for found in offered if found.ident == ident)
    if session.state not in ("signed_out", "failed") or session.signing_in:
        return  # it changed while the question was open
    if chosen.kind == "terminal":
        _sign_in_terminal(session, chosen)
    else:
        ed.message(f"{session.title}: signing in with {chosen.name}")
        ed.start_task(
            _sign_in_agent(session, chosen),
            name=f"agent {session.label} sign-in",
            frame=_frame(),
            owner="rig.agent",
        )


def _sign_in_terminal(session: Session, way: login.Way) -> None:
    """Run WAY in a new tab of the terminal panel, and start the agent of
    SESSION again when its program has exited with status 0."""
    launch = session.launch
    assert launch is not None  # a session has no ways before it has one

    def exited(status: int) -> None:
        session.signing_in = False
        if session.detached or session.state not in ("signed_out", "failed"):
            return
        if status == 0:
            session.note(f"The sign-in has finished. {session.title} is starting again.")
            session.restart()
            return
        how = f"was stopped by signal {-status}" if status < 0 else f"exited with status {status}"
        session.note(
            f"The sign-in did not finish: {way.name} {how}. agent.login tries again.", "warning"
        )

    # The program is given what the agent is given: its `PATH`, and no API key.
    terminal_commands.open_terminal(
        _frame(),
        list(way.argv),
        cwd=session.root,
        env=way.env,
        environment=launch.environment,
        on_exit=exited,
    )
    session.signing_in = True


async def _sign_in_agent(session: Session, way: login.Way) -> None:
    """Have the agent of SESSION sign the user in by WAY, and say how it went."""
    try:
        await session.authenticate(way)
    except RemoteError as exc:
        session.note(f"The sign-in did not finish: {exc.message} ({exc.code})", "warning")
        ed.message(f"{session.title} did not sign in: {exc.message}", "error")
    except Gone:
        return  # the process went: the conversation says so
    else:
        if session.state == "idle":
            ed.message(f"Signed in to {session.title}")


@command(name="agent.logout")
async def agent_logout() -> None:
    """Sign out of the agent of this conversation, if the agent can be told
    to.  For an agent that cannot, it says which command of the vendor's
    signs out: Rig does not run it."""
    session = _here()
    try:
        told = await session.logout()
    except RemoteError as exc:
        raise RigError(f"{session.title} refused: {exc.message}") from None
    except Gone:
        raise RigError(f"{session.title} has stopped") from None
    if told:
        ed.message(f"Signed out of {session.title}")
        return
    how = session.profile.sign_out
    if how:
        ed.message(
            f"{session.title} cannot be told to sign out: `{' '.join(how)}` in a terminal signs out"
        )
    else:
        ed.message(f"{session.title} cannot be told to sign out: its own program signs out")


def _look(table: dict[str, Profile]) -> dict[str, find.Launch]:
    return {name: find.launch(profile) for name, profile in table.items()}


@command(name="agent.refresh")
async def agent_refresh() -> None:
    """Read the PATH of your login shell again, and look again for each
    agent's programs and their versions.  Use it after installing an agent
    or changing the shell's settings: a conversation that is started after
    it uses what was found."""
    table = _table()
    find.refresh()
    # The shell and each program are run and waited for.
    found = await ed.in_thread(_look, table)
    said: list[str] = []
    for name, launch in found.items():
        title = table[name].title
        if launch.missing:
            said.append(f"{title}: {launch.missing}")
        elif launch.version is not None:
            said.append(f"{title}: ready, with {table[name].needs} {launch.version}")
        else:
            said.append(f"{title}: ready")
    problem = find.problem()
    ed.message("; ".join(([problem] if problem else []) + said), "warning" if problem else "info")


# -- continuing a session (doc/ACP.md 14) ----------------------------------------------------


def _when(stamp: str | None) -> str:
    """When a session was last used, as an agent's list says it, in the
    time of this machine."""
    if not stamp:
        return ""
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return stamp


def offered_sessions(found: list[acp.SessionInfo]) -> list[tuple[str, str, str]]:
    """The sessions FOUND as they are offered: for each its identifier, its
    title, and when it was last used.  Two that have one title are told
    apart by a number."""
    offered: list[tuple[str, str, str]] = []
    seen: dict[str, int] = {}
    for info in found:
        title = one_line(info.title or "") or "Untitled"
        seen[title] = seen.get(title, 0) + 1
        name = title if seen[title] == 1 else f"{title} ({seen[title]})"
        offered.append((info.session_id, name, _when(info.updated_at)))
    return offered


async def _choose_session(session: Session, found: list[acp.SessionInfo]) -> str | None:
    """Ask which of the sessions FOUND the conversation of SESSION
    continues, in the prompt area.  None if the question was left."""
    frame = ed.last_frame if ed.last_frame is not None else session.frame
    if frame is None or frame.id not in ed.frames:
        return None
    # The newest is first, and the order is kept: it says something.
    asking = _pick(f"Continue {session.title}: ", offered_sessions(found), ordered=True)
    info = ed.start_task(
        asking, name=f"agent {session.label} sessions", frame=frame, owner=__name__
    )
    try:
        chosen: Any = await info.task
    except Quit, RigError:
        return None
    except asyncio.CancelledError:
        if not info.task.done():
            info.task.cancel()  # the session was closed: its question goes too
            raise
        return None
    return chosen if isinstance(chosen, str) else None


@command(name="agent.resume")
async def agent_resume(
    agent: Annotated[str, Ask.choice("Agent: ", _names)] = "", session: str = ""
) -> None:
    """Continue an earlier session of an agent in this project.  The agent
    is started and lists its sessions of the project, newest first, by title
    and date, and the one that is chosen is continued in a new conversation.
    An agent that can send a conversation again fills the conversation with
    it.  SESSION names one by its identifier, and nothing is then asked."""
    frame = _frame()
    profile = _profile(agent)
    root = _root(frame)
    if await _agreed(profile, root):
        from rig.std import agent_worktree

        agent_worktree.open_in(
            frame, profile, root, continues=session.strip() or None, pick=not session
        )


async def _restart(session: Session) -> None:
    """Start the agent of SESSION again, and continue the session that it had."""
    if session.alive:
        raise RigError(f"{session.title} is running: agent.close ends the session")
    if not (session.state == "failed" or session.resting):
        raise RigError(f"This session with {session.title} has ended")
    from rig.std import agent_worktree

    if session.unmade:
        agent_worktree.claimed(session)  # which says why it is not started
    if not session.root.is_dir():
        raise RigError(f"{paths.abbreviate(session.root)}, which this session worked in, has gone")
    if not await _agreed(session.profile, trusted_root(session)):
        return
    if session.alive or not (session.state == "failed" or session.resting):
        return  # it changed while the question was open
    agent_worktree.claimed(session)  # refused in a worktree that another Rig uses
    session.restart(continues=session.session_id)
    _show(session)
    ed.message(f"{session.title} is starting again")


@command(name="agent.restart")
async def agent_restart() -> None:
    """Start the agent of this conversation again, and continue the
    session that it had: for a session whose process stopped, and for one
    that stopped when Rig did.  An agent that can send a conversation again
    fills the conversation with it."""
    await _restart(_here())


@command(name="agent.copy_answer")
def agent_copy_answer(label: str, serial: str) -> None:
    """Copy what the agent said in a turn of the conversation LABEL, as the
    Markdown that it sent, to the clipboard and the kill ring.  SERIAL is
    an entry of that turn.  The button at the right of the line that says
    how long the turn took runs this (doc/ACP.md 10.8)."""
    session = next((s for s in sessions() if s.label == label), None)
    if session is None:
        raise RigError(f"There is no conversation {label}")
    try:
        text = session.transcript.answer(int(serial))
    except ValueError:
        text = ""
    if not text:
        raise RigError("This turn has no answer to copy")
    ed.kill_ring.push([text], _frame(), source="copy")
    ed.message("Copied the answer")


@command(name="agent.close")
def agent_close() -> None:
    """End the session of this conversation and stop its agent.  The
    conversation goes with it: the agent keeps its own copy."""
    session = _here()
    ed.buffers.kill(session.buffer)
    ed.message(f"The session with {session.title} has ended")


@command(name="agent.log")
def agent_log() -> None:
    """Show what the agent of this conversation wrote to its error output."""
    session = _here()
    if session.log is None:
        raise RigError(f"{session.title} has written nothing to its error output")
    ed.show(session.log, "output", focus=True)


def project_and_branch(session: Session) -> str:
    """The project of SESSION, and after `·` the branch of its worktree when
    it has one of its own (doc/ACP.md 29.4)."""
    name = session.workspace.name
    if session.worktree is None:
        return name
    branch = vcs.branch(session.worktree / "x")
    return f"{name}·{branch or session.worktree.name}"


# -- agents in the terminal panel (doc/ACP.md 15) -------------------------------------

# The keys of a terminal in which an agent's program runs.  Another terminal
# sends `C-c` to its program.  Here `C-c` begins a key of Rig's, as it does
# in every other buffer, so that `C-c i a` goes on from a session that was
# just shown (doc/SUPERVISION.md 5).  `C-c C-c` sends the program its `C-c`.
_terminal_keys = Keymap("agent-terminal")
_terminal_keys.bind("C-c C-c", "terminal.send_key")


def hook_server() -> hooks.Server:
    """The socket that terminal sessions report to, with the sessions."""
    server = keep(status.SERVER, hooks.Server)
    server.reported = _guarded_report
    return server


def terminal_sessions() -> list[hooks.TerminalSession]:
    """Every agent that runs in the terminal panel, oldest first."""
    server: Any = ed.kept.get(status.SERVER)
    return list(server.sessions.values()) if server is not None else []


def terminal_session_of(buffer: Buffer) -> hooks.TerminalSession | None:
    """The terminal session whose program runs in the terminal of BUFFER."""
    return next((s for s in terminal_sessions() if s.buffer is buffer), None)


def _guarded_report(session: hooks.TerminalSession, before: str) -> None:
    ed.guard("when an agent's hook reported", _reported, session, before)


def _reported(session: hooks.TerminalSession, before: str) -> None:
    """A hook of SESSION's program reported, and SESSION was in the state
    BEFORE.  Where the frame that has the keyboard does not show the
    terminal, its bell is rung when the program wants an answer, and a
    message says who waits.  A turn that ends there is said when the user
    next finishes something (doc/SUPERVISION.md 7).  The question itself is
    the program's, and is answered in its terminal: Rig answers nothing for
    the user."""
    from rig.std import agent_attention, agent_budget

    if session.state != before:
        # The record of its question, and whether its tab is looked at now.
        agent_attention.reported(session, before)
        agent_budget.reported(session, before)
        agent_session_changed.run(session, "state")
    ed.update_frames()  # the item in the status bar, and the plan's limit
    if session.state == before:
        return
    frame = ed.last_frame
    if frame is not None and frame.id not in ed.frames:
        frame = None
    on_screen = frame is not None and any(
        view.buffer is session.buffer for view in frame.views_in_order()
    )
    if on_screen or session.state not in (hooks.ASKING, hooks.DONE):
        return
    project = getattr(session.workspace, "name", "")
    if session.state == hooks.DONE:
        # While no frame has the keyboard the notice is held all the same,
        # as a conversation's is, until somebody is there to be told.
        text = f"{session.title} has ended its turn ({project})"
        held = agent_budget.notify(session, attention.FINISHED, text, frame)
        if not held and frame is not None:
            ed.message(text, frame=frame)  # nothing is held: it is said now, with no bell
        return
    # With no frame, nobody is there to be interrupted, and nothing is done.
    text = f"{session.title} needs you in its terminal ({project})"
    agent_budget.notify(session, attention.NEEDS, text, frame)


def _own_names() -> list[str]:
    """The agents that have a program of their own to run in a terminal."""
    return sorted(name for name, profile in _table().items() if profile.needs)


def _claude_settings() -> Path:
    """Write the settings file that Claude is given for one run, and give
    its path.  It holds Rig's hooks, and nothing of a session's: the token
    is in the environment."""
    status_line = bool(ed.options.agent_claude_status_line)
    # One file for each form, so that the file of a program that is running
    # is never written with other settings.
    name = f"agent-{os.getpid()}-claude{'' if status_line else '-plain'}.json"
    path = paths.runtime_dir() / name
    settings = hooks.claude_settings(hooks.command(), status_line=status_line)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)
    hook_server().files.add(path)
    return path


def _home_hooks(vendor: hooks.Vendor, launch: find.Launch) -> tuple[Path | None, str | None]:
    """The hooks file of VENDOR in the user's home directory, and what it
    holds, which is None if there is no such file."""
    file = hooks.hooks_file(vendor, launch.environment, Path.home())
    if file is None or not file.is_file():
        return file, None
    try:
        return file, file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise RigError(f"{paths.abbreviate(file)} cannot be read: {exc}") from None


@command(name="agent.terminal")
async def agent_terminal(agent: Annotated[str, Ask.choice("Agent: ", _own_names)] = "") -> None:
    """Run an agent's own program in a new tab of the terminal panel.  It
    is the vendor's whole interface, signed in as you are.  Its hooks tell
    Rig when it works, when it wants an answer and when a turn has ended,
    which the status bar shows.  The variables that hold an API key are not
    passed on, so that the session is billed to the plan.  In its tab C-c
    begins a key of Rig's, and C-c C-c sends the program its C-c."""
    frame = _frame()
    profile = _profile(agent)
    root = _root(frame)
    if not terminal_commands.supported():
        raise RigError("Terminals need a pseudo-terminal, which this system does not have")
    if not profile.needs:
        raise RigError(f"{profile.title} has no program of its own to run in a terminal")
    if not await _agreed(profile, root):
        return
    # Looking for the program may run a shell and wait for it.
    launch = await ed.in_thread(find.own, profile)
    if launch.missing:
        # The command is text to copy: Rig does not run it (decision A7).
        how = f" To install it: {launch.install}" if launch.install else ""
        raise RigError(f"{profile.title} cannot be started: {launch.missing}.{how}")
    server = hook_server()
    socket_path = paths.runtime_dir() / f"agent-{os.getpid()}.sock"
    paths.check_socket_path(socket_path)
    await server.start(socket_path)
    vendor = hooks.VENDORS.get(profile.hooks)
    argv = list(launch.argv)
    text: str | None = None
    said = login.billing(profile.title, launch, None)[:-1]
    if launch.provider:
        said.append(f"Billed through {launch.provider}")
    if vendor is not None and not vendor.file:
        argv += ["--settings", str(_claude_settings())]
    elif vendor is not None:
        # A file that cannot be read does not keep the program from starting.
        with contextlib.suppress(RigError):
            text = _home_hooks(vendor, launch)[1]
        if not hooks.has_hooks(text, vendor, hooks.command()):
            said.append(
                f"{profile.title} does not report its state to Rig: "
                "agent.install_hooks adds the hooks"
            )
    from rig.std import agent_worktree

    session = server.add(profile.name, profile.title, vendor, frame.workspace)

    def exited(_status: int) -> None:
        from rig.std import agent_attention

        server.remove(session)
        agent_attention.gone(session)  # the record of a question that it still asked
        agent_session_changed.run(session, "state")  # a list of the sessions has one fewer
        if session.buffer is not None:
            # The tab stays until a key closes it, and every key is one
            # again: `C-c` is no prefix where no program is left to send to.
            session.buffer.keymap = None
        agent_worktree.left(root)
        ed.update_frames()

    try:
        # In a project that was made from a worktree, the lock of the worktree
        # is this engine's while the program runs (doc/ACP.md 29.7).  It is
        # taken here, so that whatever fails after it lets it go.
        agent_worktree.take(root)
        terminal = terminal_commands.open_terminal(
            frame,
            argv,
            cwd=root,
            env={hook.SOCKET: str(socket_path), hook.TOKEN: session.token},
            environment=launch.environment,
            on_exit=exited,
        )
    except BaseException:
        server.remove(session)
        agent_worktree.left(root)
        raise
    session.buffer = terminal.buffer
    terminal.buffer.keymap = _terminal_keys
    session.label = str(terminal.buffer.locals.get("terminal_label", profile.name))
    # The right of the status bar, while this terminal is the one described.
    terminal.buffer.locals["terminal_status"] = lambda: status.limit_items(session)
    agent_session_changed.run(session, "state")  # a list of the sessions has one more
    if said:
        ed.message(". ".join(said))


@command(name="agent.show_terminal")
def agent_show_terminal(terminal: str = "") -> None:
    """Show the tab of the terminal panel in which an agent of this
    project runs, and type in it: the one whose tab says TERMINAL, or else
    the newest."""
    frame = _frame()
    mine = [s for s in terminal_sessions() if s.workspace is frame.workspace]
    wanted = [s for s in mine if s.label == terminal] if terminal else mine
    if not wanted:
        raise RigError(
            f"No agent runs in a terminal {terminal!r} of this project"
            if terminal
            else "No agent runs in a terminal of this project: agent.terminal starts one"
        )
    _show_terminal(frame, wanted[-1])


def _show_terminal(frame: Frame, session: hooks.TerminalSession) -> None:
    """Show the tab of SESSION's terminal in FRAME, and type in it."""
    buffer = session.buffer
    view = next((v for v in frame.views.values() if v.buffer is buffer), None)
    if view is None:
        view = ed.show(buffer, terminal_commands.ROLE, focus=True)
    panel: Any = getattr(view, "panel", None)
    if isinstance(panel, Panel):
        panel.reveal()
        panel.activate(view)
    frame.focus_view(view)


def _hook_names() -> list[str]:
    """The agents whose hooks are kept in a file in the user's home directory."""
    return sorted(
        name
        for name, profile in _table().items()
        if profile.hooks in hooks.VENDORS and hooks.VENDORS[profile.hooks].file
    )


async def _change_hooks(agent: str, *, add: bool) -> None:
    """Add Rig's hooks to the hooks file of AGENT's vendor, or take them
    out.  The file and the lines are shown first, and nothing is written
    until the user agrees (rule R7)."""
    profile = _profile(agent)
    vendor = hooks.VENDORS.get(profile.hooks)
    if vendor is None:
        raise RigError(f"Rig does not know the hooks of {profile.title}")
    if not vendor.file:
        raise RigError(
            f"{profile.title} is given its hooks each time that agent.terminal starts it: "
            "nothing is kept in a file of yours"
        )
    launch = await ed.in_thread(find.own, profile)
    file, old = _home_hooks(vendor, launch)
    assert file is not None  # the vendor has one
    where = paths.abbreviate(file)
    try:
        new = (
            hooks.with_hooks(old, vendor, hooks.command(), where)
            if add
            else hooks.without(old, vendor, where)
        )
    except hooks.HooksError as exc:
        raise RigError(str(exc)) from None
    if new == old:
        ed.message(f"{where} has Rig's hooks already" if add else f"{where} has no hooks of Rig's")
        return
    buffer = special_buffer(HOOKS_BUFFER, SpecialMode)
    head = f"Rig's hooks for {profile.title}, in {where}"
    if old is None:
        head += ", which does not exist yet"
    elif new is None:
        head += ", which will be removed: nothing else is in it"
    buffer.insert(0, "\n".join([head, "", *hooks.changes(old, new), ""]))
    finish_special(buffer)
    ed.show(buffer, "output")
    question = f"Add these lines to {where}?" if add else f"Take these lines out of {where}?"
    if await files.choice(f"{question} (y yes, n no) ", {"y": "yes"}) != "yes":
        ed.message(f"{where} was not changed")
        return
    if _home_hooks(vendor, launch)[1] != old:
        raise RigError(f"{where} changed while you were asked, so nothing was written")
    try:
        if new is None:
            file.unlink()
        else:
            file.parent.mkdir(parents=True, exist_ok=True)
            # A file that was there keeps who may read it, and a new one is
            # the user's alone: a hook's command may hold a secret.
            mode = stat.S_IMODE(file.stat().st_mode) if file.exists() else 0o600
            # Written whole or not at all: the vendor's program reads it.
            scratch = file.with_name(f".{file.name}.rig-{os.getpid()}")
            try:
                with open(
                    os.open(scratch, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w"
                ) as out:
                    out.write(new)
                scratch.chmod(mode)
                os.replace(scratch, file)
            finally:
                scratch.unlink(missing_ok=True)
    except OSError as exc:
        raise RigError(f"{where} cannot be written: {exc}") from None
    if add:
        ed.message(f"Rig's hooks are in {where}" + (f". {vendor.trust}" if vendor.trust else ""))
    else:
        ed.message(f"Rig's hooks are out of {where}")


@command(name="agent.install_hooks")
async def agent_install_hooks(
    agent: Annotated[str, Ask.choice("Agent: ", _hook_names)] = "",
) -> None:
    """Add Rig's hooks to an agent's hooks file in your home directory, so
    that its program reports its state when `agent.terminal` runs it.  The
    file and the lines are shown, and you are asked before anything is
    written.  The hooks do nothing in a session that Rig did not start."""
    await _change_hooks(agent, add=True)


@command(name="agent.remove_hooks")
async def agent_remove_hooks(
    agent: Annotated[str, Ask.choice("Agent: ", _hook_names)] = "",
) -> None:
    """Take Rig's hooks out of an agent's hooks file in your home
    directory.  The lines are shown, and you are asked first."""
    await _change_hooks(agent, add=False)
