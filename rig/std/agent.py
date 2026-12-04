"""Standard commands: conversations with agents (doc/ACP.md 9 and 10).

A conversation is a buffer in the mode `agent`, shown in a window of the
main area.  Its session (`rig.agent.session.Session`) writes to it.  A
prompt is typed in the input cell at the end of the conversation, or in the
prompt area where a frontend cannot draw the cell.
"""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Annotated, Any, cast

from rig import history, paths, project, trust
from rig.agent import acp, profiles
from rig.agent.profiles import Profile
from rig.agent.session import Asking, Session
from rig.agent.transcript import one_line
from rig.commands import Ask, command
from rig.editor import ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import keep
from rig.live.run import SpecialMode, finish_special, special_buffer
from rig.minibuffer import Minibuffer, MultilineMinibufferMode
from rig.modes.docs import MarkdownMode
from rig.options import Option
from rig.std import files
from rig.text.buffer import Buffer, buffer_killed
from rig.window import Frame, View
from rig.workspace import Workspace, workspaces_changed

ROLE = "agent"
HISTORY = "agent"  # of prompts: kept in memory only (decision A10)
TRUSTED = "trusted-agents.json"  # in the data directory (rig/trust.py)
RULE = "─" * 40
# What stays at the end of a conversation that has an input cell: a blank
# line, a rule, and the line that the cell is in.
TAIL = f"\n{RULE}\n"
LIST = "*agents*"

# The key that answers a permission request with the first option of a kind.
ANSWER_KEYS = {"allow_once": "a", "allow_always": "A", "reject_once": "r", "reject_always": "R"}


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


class AgentMode(MarkdownMode):
    """The mode of a conversation with an agent.  The agent's words are
    Markdown.  Only the session writes here, so a plain key is a command."""

    name = "agent"
    label = "Agent"
    interactive = False
    patterns = []  # no file is a conversation
    keymap = Keymap("agent")

    def note(self) -> str:
        session = session_of(self.buffer) if self.buffer is not None else None
        return "" if session is None or session.state == "idle" else session.state


class AgentInputMode(MultilineMinibufferMode):
    """The mode of the input cell: <return> sends, where another
    multi-line field starts a new line."""

    name = "agent-input"
    keymap = Keymap("agent-input")


_keys = cast(Keymap, AgentMode.keymap)
for _key, _name in {
    "i": "agent.prompt",
    "<return>": "agent.prompt",
    "C-c C-c": "agent.cancel",
    "q": "quit_window",
    "s-w": "agent.close",
}.items():
    _keys.bind(_key, _name)
_keys = cast(Keymap, AgentInputMode.keymap)
for _key, _name in {
    "<return>": "agent.send",
    "S-<return>": "newline",
    "C-j": "newline",
    "C-c C-c": "agent.cancel",
    "s-w": "agent.close",
}.items():
    _keys.bind(_key, _name)


# -- finding ---------------------------------------------------------------------------


def sessions() -> list[Session]:
    """Every session that has a conversation, oldest first."""
    return keep("agent sessions", list[Session])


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


def _here() -> Session:
    """The session that a command is about: that of the conversation or the
    input cell that has the keyboard, or else the project's newest."""
    frame = _frame()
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


def _label(name: str) -> str:
    """NAME, with a number if a conversation has it already: `claude<2>`."""
    taken = {session.label for session in sessions()}
    label, number = name, 1
    while label in taken or f"*agent: {label}*" in ed.buffers:
        number += 1
        label = f"{name}<{number}>"
    return label


def open_session(frame: Frame, profile: Profile, root: Path) -> Session:
    """Make a conversation with PROFILE's agent in ROOT, show it in FRAME,
    and start the agent."""
    label = _label(profile.name)
    buffer = ed.buffers.new(f"*agent: {label}*")
    buffer.set_mode(AgentMode)
    buffer.option_values.update({"wrap": True, "gutter_columns": [], "line_numbers": "off"})
    buffer.read_only = True
    inline = ed.options.agent_input == "inline" and _draws_cell(frame)
    session = Session(
        ed,
        profile,
        frame.workspace,
        root,
        buffer,
        label=label,
        frame=frame,
        tail=TAIL if inline else "",
        requested=_requested,
    )
    buffer.locals["agent_session"] = session
    # What a tab says: `Claude`, and `Claude <2>` for a second conversation.
    buffer.locals["tab_title"] = f"{profile.title} {label[len(profile.name) :]}".strip()
    sessions().append(session)
    view = ed.show(buffer, ROLE, focus=True)
    view.selections.set([(len(buffer), len(buffer))])
    if inline:
        _add_cell(session, frame, view)
    session.start()
    return session


def _add_cell(session: Session, frame: Frame, view: View, initial: str = "") -> None:
    """Embed the input cell at the end of the conversation, and give it the keyboard."""
    # Named before anything is put in the list, so that no prompt is written
    # to the file of histories.
    history.in_memory(ed).add(HISTORY)
    cell = Minibuffer(
        frame,
        multiline=True,
        max_lines=12,
        placeholder=f"Ask {session.title}",
        history=HISTORY,
        mode=AgentInputMode,
        initial=initial,
    )
    cell.buffer.locals["agent_session"] = session
    view.embed(cell, len(session.buffer))
    session.cell = cell
    frame.focus_view(cell.view)


def _cell(session: Session, frame: Frame, view: View) -> Minibuffer | None:
    """The input cell of SESSION, if it is in FRAME.  A cell goes with its
    frame, so a conversation whose frame has gone is given a new cell here,
    with what the old one held."""
    cell = session.cell
    if not session.tail:
        return None  # the prompt is asked in the prompt area
    if isinstance(cell, Minibuffer) and not cell.closed:
        return cell if cell.frame is frame else None
    draft = cell.text if isinstance(cell, Minibuffer) else ""
    session.frame = frame
    _add_cell(session, frame, view, draft)
    return cast(Minibuffer, session.cell)


def _show(session: Session) -> None:
    """Show the conversation of SESSION, and give its input cell the keyboard."""
    frame = _frame()
    view = ed.show(session.buffer, ROLE, focus=True)
    cell = _cell(session, frame, view)
    if cell is not None:
        frame.focus_view(cell.view)
    else:
        view.selections.set([(len(session.buffer), len(session.buffer))])


def _killed(buffer: Buffer) -> None:
    """A conversation's buffer is being killed, by whatever means: its
    session ends and its process is stopped."""
    session = session_of(buffer)
    if session is None or session.buffer is not buffer:
        return
    del buffer.locals["agent_session"]
    session.detached = True
    cell = session.cell
    if isinstance(cell, Minibuffer):
        cell.close()
        session.cell = None
    with contextlib.suppress(ValueError):
        sessions().remove(session)
    session.close()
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


def option_keys(options: tuple[acp.PermissionOption, ...]) -> dict[str, acp.PermissionOption]:
    """The key that chooses each option: a letter for the first of each
    kind, and a digit, by its place, for any other."""
    found: dict[str, acp.PermissionOption] = {}
    for place, option in enumerate(options, 1):
        letter = ANSWER_KEYS.get(option.kind)
        if letter is not None and letter not in found:
            found[letter] = option
        elif place < 10:
            found[str(place)] = option
    return found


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
    the requests waiting, for `agent.answer`."""
    frame = _frame()
    questions = _questions()
    if frame.id in questions:
        return  # a question is on the screen, and this one is asked after it
    questions.add(frame.id)
    try:
        while True:
            asking = next((a for a in session.requests if not a.answer.done()), None)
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
        # its turn was cancelled: the wait is for whichever comes first.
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
            ed.message(f"{session.title} still waits for an answer: agent.answer asks again")
            return False
        chosen = choices.get(key)
        if chosen is not None:
            session.answer(asking, chosen.id)
            return True
        question = f"Answer with one of the keys.  {_question(session, asking)}"
    return True


def _requested(session: Session, asking: Asking) -> None:
    """The agent of SESSION asks for a permission.  The question is asked
    at once where the user is looking at the conversation and is typing
    nothing: a key that was meant as text must not be taken as an answer.
    Otherwise a message says that the agent waits.  While a question is on
    the screen, a second request of the same session says nothing: it is
    asked when the first is answered."""
    frame = session.frame
    if frame is None or frame.id not in ed.frames:
        return
    cell = session.cell
    focus = frame.focus
    here = session_of(focus.buffer) is session
    if frame.id in _questions():
        if not here:
            ed.message(f"{session.title} needs you: agent.answer", frame=frame)
        return
    typing = isinstance(cell, Minibuffer) and focus is cell.view and bool(cell.text)
    # Something else may be waiting for a key or for an answer: a question
    # asked now would be answered by a key that was meant for that.
    if here and not typing and not frame.prompts and not frame.key_waiters:
        ed.start_task(
            _ask(session), name=f"agent {session.label} asks", frame=frame, owner=__name__
        )
    else:
        ed.message(f"{session.title} needs you: agent.answer", frame=frame)


# -- commands ---------------------------------------------------------------------------


@command(name="agent.new")
async def agent_new(agent: Annotated[str, Ask.choice("Agent: ", _names)] = "") -> None:
    """Start a conversation with an agent in this project.  The first time
    that an agent is started in a project, it is asked about."""
    frame = _frame()
    profile = _profile(agent)
    root = _root(frame)
    if await _agreed(profile, root):
        open_session(frame, profile, root)


def _default(root: Path) -> str:
    """The agent that `agent_default` names for the project in ROOT."""
    file = root / project.DIRECTORY / project.FILE
    with contextlib.suppress(OSError):
        if file.is_file():
            found: Any = project.read(root).general.get("agent_default")
            if isinstance(found, str) and found:
                return found
    return str(ed.options.agent_default)


@command(name="agent.show")
async def agent_show() -> None:
    """Show this project's conversation with an agent.  It asks which when
    there are several, and starts one when there is none."""
    frame = _frame()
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
    if await _agreed(profile, root):
        open_session(frame, profile, root)


def _choices(items: list[str]) -> Any:
    from rig import completion

    return completion.choices(items)


@command(name="agent.send")
async def agent_send() -> None:
    """Send the prompt that the input cell holds.  Where there is no input
    cell, ask for the prompt in the prompt area."""
    session = _here()
    cell = session.cell
    if not isinstance(cell, Minibuffer) or cell.closed:
        await _prompt(session)
        return
    text = cell.text
    if not text.strip():
        return
    session.check_ready()
    cell.submit()  # which keeps the prompt in the history
    cell.text = ""
    session.send(text)


async def _prompt(session: Session) -> None:
    session.check_ready()
    history.in_memory(ed).add(HISTORY)
    text = await ed.minibuffer.read(f"{session.title}: ", history=HISTORY)
    if text.strip():
        session.send(text)


@command(name="agent.prompt")
async def agent_prompt() -> None:
    """Move to the input cell of the conversation, or ask for a prompt in
    the prompt area where there is no input cell."""
    session = _here()
    frame = _frame()
    view = ed.show(session.buffer, ROLE, focus=True)
    cell = _cell(session, frame, view)
    if cell is not None:
        frame.focus_view(cell.view)
        return
    await _prompt(session)


@command(name="agent.cancel")
def agent_cancel() -> None:
    """Stop the turn that is running.  The agent is asked to stop, and every
    permission request that waits is answered as cancelled."""
    session = _here()
    if not session.cancel():
        raise RigError(f"{session.title} is not working")
    ed.message(f"Asked {session.title} to stop")


@command(name="agent.answer")
async def agent_answer() -> None:
    """Answer the oldest permission request of an agent, in the prompt area,
    with one key for each of its options."""
    asked = [session for session in sessions() if session.requests]
    if not asked:
        raise RigError("No agent waits for an answer")
    # The conversation that has the keyboard first, and then the oldest.
    frame = _frame()
    here = session_of(frame.focus.buffer)
    await _ask(here if here in asked else asked[0])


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


@command(name="agent.list")
def agent_list() -> None:
    """List every session with an agent, with its project and its state."""
    found = sessions()
    if not found:
        raise RigError("There are no sessions with an agent")
    buffer = special_buffer(LIST, SpecialMode)
    width = max(len(session.label) for session in found)
    names = max(len(session.workspace.name) for session in found)
    for session in found:
        row = f"{session.label:<{width}}  {session.workspace.name:<{names}}  {session.state}\n"
        buffer.insert(len(buffer), row)
    finish_special(buffer)
    ed.show(buffer, "output", focus=True)
