"""One conversation with one agent in one project (doc/ACP.md 9 and 10.3).

A `Session` has one process, one connection and one buffer (decision A9).
The task `agent NAME` starts the process, says what Rig is, opens a session
of the protocol, and then waits until the process has gone.  What the agent
sends is put in a `Transcript`, and the entries that changed are written to
the buffer at most once every 30 ms.

Only a command that a person runs makes a session (rule R6).  The commands
are in `rig/std/agent.py`, which also makes the buffer and its input cell.
"""

from __future__ import annotations

import asyncio
import contextlib
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

import rig
from rig import paths
from rig.agent import (
    acp,
    attention,
    connections,
    filelinks,
    find,
    lines,
    login,
    quota,
    status,
    usage,
)
from rig.agent.context import PICTURES, Prompt, Selection, attached_files, marked, name_of
from rig.agent.jsonrpc import INVALID_PARAMS, Gone, Peer, RemoteError
from rig.agent.profiles import Profile
from rig.agent.review import Review
from rig.agent.transcript import (
    FACE_CLICKABLE,
    FACE_LINK,
    FACE_REFERENCE,
    FINISHED,
    LINK,
    NO_APPROVALS,
    PLAN_SERIAL,
    Entry,
    Shown,
    Transcript,
    difference,
    stop_reason,
)
from rig.errors import RigError
from rig.hooks import Hook
from rig.stability import provisional
from rig.syntax.outline import Symbol
from rig.transport import Transport

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.text.buffer import Buffer
    from rig.text.spans import Span
    from rig.window import Frame, View
    from rig.workspace import Workspace

STATES = ("starting", "signed_out", "idle", "working", "asking", "ended", "failed")
# The states in which the agent's process is running or is being started.
ALIVE = ("starting", "signed_out", "idle", "working", "asking")
# The states in which a session can do nothing until the user acts, and no
# permission request says so (doc/SUPERVISION.md 3).
BLOCKING = ("signed_out", "failed")

WRITE_EVERY = 0.030  # seconds between two writes to the conversation (10.3)
MAX_WRITE = 100_000  # characters that one write puts in the buffer
MIN_PIECE = 4_096  # the least of a long text that a write begins with
GRACE = 2.0  # seconds that an agent is given to stop, at each step of stopping it
LOG_LINES = 8  # of the agent's error output that a conversation shows when it stops
AUTH_LIMIT = 5.0  # seconds that an agent is given to say whether it is signed in
QUOTA_LIMIT = 30.0  # seconds that an agent is given to say what is left of its plan
LIST_PAGES = 20  # of an agent's list of sessions that are asked for
# What a conversation says of a session that is continued without being sent again.
NOT_SHOWN = "Earlier messages are kept by {title} and are not shown here."
LAYER = "agent"  # the faces of a conversation
# The kinds of tool call that may change a file (doc/ACP.md 12.3).
CHANGES = ("edit", "delete", "move", "execute")

agent_session_started = Hook(
    "agent_session_started",
    "Run when a session with an agent is ready for its first prompt, with (session).",
)
agent_turn_ended = Hook(
    "agent_turn_ended",
    "Run when a turn of a session with an agent has ended, with (session, stop_reason). "
    "The stop reason is the protocol's, such as `end_turn` or `cancelled`, and the empty "
    "string if the turn ended with an error.",
)
agent_permission_requested = Hook(
    "agent_permission_requested",
    "Run when an agent asks the user for a permission, with (session, asking). The request "
    "is `asking.request`. Nothing that a function here returns answers it: a person does.",
)

agent_session_changed = Hook(
    "agent_session_changed",
    "Run when what a list of the sessions with agents says of one has changed, with "
    "(session, what). WHAT is `state` when the session's state changed, when it began or "
    "ceased to wait for you, or when it came or went, and `activity` when its agent "
    "started, changed or ended a tool call, or changed its plan. The session is a "
    "conversation's, or that of an agent in the terminal panel.",
)

# A notice's severity, as the kind of a message.
SEVERITIES = {"info": "info", "warning": "warning", "error": "error"}


# The category of the option that says how much an agent thinks (ACP's
# `thought_level`), which the input cell calls its effort.
EFFORT = "thought_level"
# The options that a conversation is given again when it is continued, by
# their key in the session file and their category (doc/ACP.md 14).  The
# model comes first: the efforts that an agent offers depend on its model.
KEPT_OPTIONS = (("model", "model"), ("effort", EFFORT))


@dataclass(eq=False)
class Asking:
    """A permission request that waits for the user.  `entry` is the tool
    call that it is drawn under.  `arrived` is when the request came, on the
    clock of `rig.agent.attention`, and `number` is its session's own number
    for it (doc/SUPERVISION.md 4)."""

    request: acp.PermissionRequest
    answer: asyncio.Future[dict[str, Any]]
    entry: Entry | None = None
    arrived: float = 0.0
    number: int = 0


class _Timed:
    """The framing of `rig.agent.lines`, which also keeps the longest time
    that reading one piece of the agent's output took.  A message of several
    megabytes is parsed on the loop, and this is how that is seen (F15)."""

    FramingError = lines.FramingError

    def __init__(self, session: Session) -> None:
        self._session = session

    def encode(self, message: Any) -> bytes:
        return lines.encode(message)

    def Decoder(self) -> _TimedDecoder:
        return _TimedDecoder(self._session)


class _TimedDecoder:
    def __init__(self, session: Session) -> None:
        self._session = session
        self._decoder = lines.Decoder()

    def feed(self, data: bytes) -> list[Any]:
        started = time.perf_counter()
        try:
            return self._decoder.feed(data)
        finally:
            self._session.took("read", time.perf_counter() - started)


@provisional("0.1")
class Session:
    """A conversation with an agent.

    BUFFER is the conversation, which only the session writes to.  TAIL is
    text that stays at the end of the buffer, after what the conversation
    says: the line of the input cell is there.  REQUESTED is called with the
    session and an `Asking` when the agent asks for a permission.  ELICIT is
    called with the session and a form that the agent wants filled in, and
    gives the answer of the protocol: a session that has none offers no forms.
    LOCATED is called with the session and a tool call when the tool call
    first names a place in a file, or names another.

    CONTINUES is the identifier of an earlier session of the agent's, which
    this one continues and does not start anew (doc/ACP.md 14).  With PICK
    the agent is asked for its sessions of the project, and CHOOSE is called
    with the session and that list and gives the identifier of the one to
    continue, or None for none.

    SERVERS is called with the session before a session of the protocol is
    opened, and gives the MCP servers that the agent is told of
    (doc/ACP.md 28).  A session that has none tells the agent of none.
    """

    def __init__(
        self,
        editor: Editor,
        profile: Profile,
        workspace: Workspace,
        root: Path,
        buffer: Buffer,
        *,
        label: str | None = None,
        frame: Frame | None = None,
        tail: str = "",
        requested: Callable[[Session, Asking], None] | None = None,
        elicit: Callable[[Session, acp.Elicitation], Awaitable[dict[str, Any]]] | None = None,
        located: Callable[[Session, Entry], None] | None = None,
        continues: str | None = None,
        pick: bool = False,
        choose: Callable[[Session, list[acp.SessionInfo]], Awaitable[str | None]] | None = None,
        servers: Callable[[Session], Awaitable[list[dict[str, Any]]]] | None = None,
    ) -> None:
        self.editor = editor
        self.profile = profile
        self.workspace = workspace
        self.root = root
        # The top directory of the git worktree that Rig made for this
        # session, in which `root` then is (doc/ACP.md 29).  None for a
        # session that works in its project's own tree.
        self.worktree: Path | None = None
        # Whether the worktree that this session was to work in was never
        # made.  `root` then names a directory that is not this session's:
        # it is gone, or another session made it.  Such a session is not
        # started, and counts as working nowhere (doc/ACP.md 29.2).
        self.unmade = False
        self.buffer = buffer
        # What tells this session from another of the same agent: `claude<2>`.
        self.label = label or profile.name
        self.frame = frame
        self.requested = requested
        self.elicit = elicit
        self.located = located
        self.continues = continues
        self.pick = pick
        self.choose = choose
        self.servers = servers
        # Whether the agent has started Rig's MCP server and asked for its
        # tools, so that it can read text that is not saved (doc/ACP.md 28.6).
        self.has_tools = False
        # The MCP servers that Rig passed to the agent, by name, and those
        # that the agent said did not start: name -> (state, what it said),
        # for the connections panel (doc/WORKSPACE.md 5.6).
        self.mcp_names: list[str] = []
        self.mcp_failures: dict[str, tuple[str, str]] = {}
        # The session that the agent is sending again, while it does.
        self._loading: str | None = None
        # The model and the effort, by category, that the session is to be
        # given again once it is open (doc/ACP.md 14).
        self.wanted: dict[str, str] = {}
        self.state = "starting"
        self.transcript = Transcript(profile.title)
        self.transcript.owner = self.label  # which the button that copies an answer names
        self.transcript.resources = editor.resources  # where its pictures are kept
        self.log: Buffer | None = None
        self.launch: find.Launch | None = None
        self.initialized: acp.Initialized | None = None
        self.opened: acp.Opened | None = None
        # What the agent says of its login, if it says (doc/ACP.md 8).
        self.auth: acp.AuthStatus | None = None
        # Whether a sign-in is going on: a terminal runs one, or the agent does.
        self.signing_in = False
        self.requests: list[Asking] = []
        # The forms that are being filled in for the agent, each with the
        # time at which it was asked for, oldest first.
        self._forms: dict[asyncio.Future[dict[str, Any]], float] = {}
        # When the user last looked at this session, and since when it
        # waits (doc/SUPERVISION.md 4).
        self.attention = attention.Attention()
        # Where the user put the line of this session on the board, with the
        # pin, the note and the group (doc/SUPERVISION.md 6).
        self.board = attention.Place()
        # What the agent has said of itself since the session was opened.
        self.modes: acp.Modes | None = None
        self.options: tuple[acp.ConfigOption, ...] = ()
        self.commands: tuple[acp.Command, ...] = ()
        self.usage: acp.Usage | None = None
        self.named: str | None = None  # the session's title, if the agent gave it one
        self._tab_title: Any = None  # what the tab said before the agent named the session
        # The longest that one step of this session's took on the loop, in
        # seconds, by what the step was: `read` for a piece of the agent's
        # output, `message` for handling one message, `write` for one write
        # to the buffer.  The benchmark reads it (doc/ACP.md 20.1).
        self.slowest: dict[str, float] = {}
        self.task: Any = None
        self._peer: Peer | None = None
        self._transport: Transport | None = None
        self._turn: Any = None
        # The input cell, if the conversation has one: a `rig.minibuffer.Minibuffer`.
        self.cell: Any = None
        # The selections that were attached to the prompt that is being
        # typed, each by the token that stands for it (doc/ACP.md 12.1).
        self.attached: dict[str, Selection] = {}
        # The files that are attached to the prompt that is being typed,
        # with no token in its words: each is a preview over the input cell
        # (doc/ACP.md 31.6).  The pictures that were pasted are written to a
        # folder of the session's own, and are called by their names.
        self.attachments: list[Path] = []
        self._pasted: list[Path] = []
        self._pasted_folder: Path | None = None
        # The pictures that the previews above the input cell show, as
        # resources of the editor, by their files (doc/ACP.md 31.5).
        self._previews: dict[Path, int] = {}
        # What the next prompt begins with, where there is no input cell.
        self.draft = ""
        # The prompts that were submitted while a turn ran and wait for it
        # to end, oldest first (doc/ACP.md 9.3).
        self.queued: list[Prompt] = []
        # The key of each queued prompt, in the same order.  A button names
        # its prompt by its key, which stays when an earlier one is sent.
        self.queued_keys: list[int] = []
        self._next_key = 0
        self._turns = 0  # the prompts that the agent has not answered yet
        self._steering = 0  # the prompts sent to steer a turn, with no answer yet
        self._turn_began: float | None = None  # when the turn that runs began (time.monotonic)
        # The snapshots of the turns, the files that were restored and the
        # comments that wait to be sent (doc/ACP.md 27).
        self.review = Review(root, profile.title)
        self.turn = 0  # the turns that were started, which numbers their snapshots
        # Whether a turn waits for its snapshot, and whether it was cancelled
        # while it did, which ends it before the prompt is sent.
        self._recording = False
        self._early = False
        self._before_asking = "working"
        self._closing: asyncio.Task[None] | None = None
        self.tail = tail
        self._drawn: list[Entry] = []  # the entries that the buffer holds, in order
        self._length: dict[int, int] = {}  # by an entry's serial number
        self._spans: dict[int, list[Span]] = {}
        # What each of those spans was made from: (start, end, properties)
        # in the entry's text, in the same order.
        self._marks: dict[int, list[tuple[int, int, Any]]] = {}
        self._timer: asyncio.TimerHandle | None = None
        # The names of files that are being looked for, by the serial number
        # of the message that has them (doc/ACP.md 10.7, M5).
        self._checking: set[tuple[int, str]] = set()
        self._written = 0.0  # when the buffer was last written, on the loop's clock
        # The views that the last write took to the end, each with the
        # viewport that it had before that write, by the view's identifier.
        self._revealed: dict[int, tuple[int, int, int] | None] = {}
        self._log_tail: list[str] = []
        # Whether the buffer has been killed, so that nothing more is written to it.
        self.detached = False
        self._write_header()
        if tail:
            self._unlocked(lambda: buffer.insert(len(buffer), tail))
        self.flush()

    @property
    def title(self) -> str:
        return self.profile.title

    @property
    def session_id(self) -> str | None:
        return self.opened.session_id if self.opened is not None else None

    @property
    def alive(self) -> bool:
        return self.state in ALIVE

    @property
    def pid(self) -> int | None:
        return self._transport.pid if self._transport is not None else None

    def __repr__(self) -> str:
        return f"<Session {self.label} {self.state} in {self.root}>"

    def took(self, step: str, seconds: float) -> None:
        """Note that a STEP of this session's took SECONDS on the loop."""
        if seconds > self.slowest.get(step, 0.0):
            self.slowest[step] = seconds

    # -- the lifetime ------------------------------------------------------------------

    def start(self) -> None:
        """Start the task that starts the agent."""
        self.task = self.editor.start_task(
            self._run(), name=f"agent {self.label}", frame=self.frame, owner="rig.agent"
        )

    async def _run(self) -> None:
        editor = self.editor
        transport: Transport | None = None
        try:
            # Looking for the programs may run a shell and wait for it.
            launch = self.launch = await editor.in_thread(find.launch, self.profile)
            if self.state != "starting":
                return  # closed meanwhile
            self._write_header()
            if launch.missing:
                # The command is text to copy: Rig does not run it (decision A7).
                how = f"\nTo install it: {launch.install}" if launch.install else ""
                self._fail(f"{self.title} cannot be started: {launch.missing}.{how}")
                return

            def received(message: Any) -> None:
                # A process that was started again says nothing more here.
                if self._transport is transport:
                    self._received(message)

            transport = self._transport = Transport(
                editor,
                f"{self.label} process",
                list(launch.argv),
                self.root,
                on_message=received,
                on_log=self._logged,
                on_exit=self._exited,
                kind="agent",
                environment=launch.environment,
                framing=_Timed(self),
            )
            peer = self._peer = Peer(transport.send, name=self.label, failed=self._handler_failed)
            peer.handlers["session/update"] = self._update
            peer.handlers["session/request_permission"] = self._permission
            peer.handlers["elicitation/create"] = self._elicitation
            # The vendors' agents send it under both names (26.1).
            peer.handlers["auth/status_update"] = self._auth_update
            peer.handlers["_auth/status_update"] = self._auth_update
            peer.handlers["quota/status_update"] = self._quota_update
            transport.start()
            found = self.initialized = await acp.initialize(
                peer,
                version=rig.__version__,
                capabilities=acp.client_capabilities(forms=self.elicit is not None),
            )
            if found.protocol_version != acp.PROTOCOL_VERSION:
                self._fail(
                    f"{self.title} speaks version {found.protocol_version} of the protocol, "
                    f"and Rig speaks version {acp.PROTOCOL_VERSION}."
                )
                return
            await self._ask_auth(peer)
            if found.capabilities.quota or usage.runs(self.profile):
                known = quota.plan(self.profile.name)
                # Claude's `/usage` is run for the first of its conversations,
                # and again only when asked (doc/ACP.md 30.12).
                first = known is None or not (known.pools or known.asking)
                quota.offers(self.profile.name)
                if found.capabilities.quota or first:
                    # Not waited for: the session opens while the agent finds its figures.
                    self.editor.start_task(
                        self.ask_quota(), name=f"agent {self.label} quota", owner="rig.agent"
                    )
            await self._open(peer)
            # The connection is read until it closes.  `_exited` says why it did.
            await transport.wait()
        except Gone:
            pass  # the process went before it answered: `_exited` says so
        except (RemoteError, acp.Malformed) as exc:
            self._refused(exc)
        finally:
            if transport is not None and transport.running:
                # The session failed, or its task was cancelled: the module
                # was disabled, or the engine is stopping.
                transport.kill()

    def _refused(self, exc: RemoteError | acp.Malformed) -> None:
        """The agent's answer to a request that a session cannot do without
        is an error, or is not an answer of the protocol."""
        if isinstance(exc, RemoteError):
            self._fail(f"{self.title} answered with an error: {exc.message} ({exc.code})")
        else:
            self._fail(f"The answer of {self.title} is not right: {exc}")

    async def _open(self, peer: Peer) -> None:
        """Open a session of the protocol, which is step 1 of doc/ACP.md 8:
        a new one, or an earlier one that this conversation continues.  An
        agent that wants a login refuses, and the session is then
        `signed_out` until `agent.login` has signed in."""
        try:
            opened = await self._opened(peer)
            if opened is None:
                return  # there was nothing to continue: the conversation has gone
            self.opened = opened
        except RemoteError as exc:
            # An agent that says it is signed out, and then refuses with
            # another error than the protocol's, wants a login too (F4).
            signed_out = self.auth is not None and self.auth.state == "unauthenticated"
            if exc.code != acp.AUTH_REQUIRED and not signed_out:
                raise
            if self.state in ("starting", "signed_out"):
                self._set_state("signed_out")
                self.note(login.signed_out(self.title, self.ways()), "warning")
            return
        # An update that came before the answer has said more than it.
        self.modes = self.modes or opened.modes
        self.options = self.options or opened.options
        await self._set_back()
        self._write_header()
        if self.state in ("starting", "signed_out"):
            self._set_state("idle")
            agent_session_started.run(self)

    # -- continuing a session (doc/ACP.md 14) ------------------------------------------

    async def _opened(self, peer: Peer) -> acp.Opened | None:
        """The answer to the request that opens the session.  None if a
        session was to be chosen and none was."""
        root = str(self.root)
        assert self.initialized is not None
        capabilities = self.initialized.capabilities
        ident = self.continues
        if ident is None and self.pick:
            ident = await self._pick(peer, capabilities)
            if ident is None:
                return None
            # A sign-in that comes between does not ask again.
            self.continues = ident
        # The agent starts the servers when the session is opened, and a
        # process that was started again has not started them yet.
        self.has_tools = False
        servers = await self.servers(self) if self.servers is not None else []
        self.mcp_names = [str(server.get("name")) for server in servers]
        self.mcp_failures = {}
        if ident is None:
            return await acp.new_session(peer, root, mcp_servers=servers)
        if capabilities.load_session:
            # The agent sends the whole conversation again, as updates.
            self._reset()
            self._loading = ident
            try:
                opened = await acp.load_session(peer, ident, root, mcp_servers=servers)
            finally:
                self._loading = None
            # A tool call that the earlier process left running will not finish.
            self.transcript.cancel_tools()
            # What was sent again is not part of the turn that comes next.
            self.transcript.end_turn()
            self._dirty()
        elif capabilities.resume_session:
            opened = await acp.resume_session(peer, ident, root, mcp_servers=servers)
            if not self.transcript.turns():
                self._reset()
                self.note(NOT_SHOWN.format(title=self.title))
        else:
            self.note(f"{self.title} cannot continue a session. This is a new one.", "warning")
            opened = await acp.new_session(peer, root, mcp_servers=servers)
        self.continues, self.pick = None, False
        return opened

    async def _set_back(self) -> None:
        """Give the session that was opened the model and the effort that
        the conversation had before, where the agent opened it with others
        and still offers them, and say so (doc/ACP.md 14).  An agent such
        as Codex continues a session with the model of its own settings."""
        wanted, self.wanted = self.wanted, {}
        said: list[str] = []
        for key, category in KEPT_OPTIONS:
            value = wanted.get(category)
            option = self.option(category)
            if value is None or option is None or str(option.current) == value:
                continue
            if not any(choice.value == value for choice in option.choices):
                continue  # no longer offered: the agent's own stays
            try:
                await self.set_option(option.id, value)
            except (RemoteError, acp.Malformed) as exc:
                message = exc.message if isinstance(exc, RemoteError) else str(exc)
                self.note(
                    f"{self.title} did not set the {key} back: {message}. agent.{key} chooses one",
                    "warning",
                )
                continue
            now = self.option(category)
            if now is not None and str(now.current) == value:
                said.append(f"the {key} back to {_chosen(now)[1]}")
        if said:
            # Above, the agent may have said that it continued with another.
            them = "them" if len(said) > 1 else "it"
            self.note(f"Set {' and '.join(said)}, as this conversation had {them}")

    async def _pick(self, peer: Peer, capabilities: acp.Capabilities) -> str | None:
        """Ask the agent for its sessions of the project, and the user for
        one of them.  With none to choose, or none chosen, the conversation
        is closed: it was opened to continue one."""
        if not capabilities.list_sessions or self.choose is None:
            self._leave(f"{self.title} does not list its earlier sessions", "error")
            return None
        found: list[acp.SessionInfo] = []
        cursor: str | None = None
        for _ in range(LIST_PAGES):
            page = await acp.list_sessions(peer, cwd=str(self.root), cursor=cursor)
            found += page.sessions
            cursor = page.next_cursor
            if cursor is None:
                break
        # An agent may list every project's sessions, whatever it was asked for.
        # A directory that is reached through a link is the same directory.
        root = self.root.resolve()
        same = {cwd: Path(cwd).resolve() == root for cwd in {info.cwd for info in found} if cwd}
        here = [info for info in found if not info.cwd or same[info.cwd]]
        here.sort(key=lambda info: info.updated_at or "", reverse=True)
        if not here:
            self._leave(f"{self.title} has no earlier session in {paths.abbreviate(self.root)}")
            return None
        ident = await self.choose(self, here)
        if self.state != "starting" or self._peer is not peer:
            return None  # closed, or started again, while the question was open
        chosen = next((info for info in here if info.session_id == ident), None)
        if chosen is None:
            self._leave("No session was continued")
            return None
        if chosen.title:
            self._name(chosen.title)
        return chosen.session_id

    def _leave(self, text: str, kind: str = "info") -> None:
        """Close the conversation, and say why."""
        self.editor.message(text, kind, frame=self.frame)
        if not self.detached:
            self.editor.buffers.kill(self.buffer)

    def _reset(self) -> None:
        """Forget what the conversation shows, so that it can be filled
        again.  The header stays, and so do the prompts that are queued."""
        buffer = self.buffer
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        for spans in self._spans.values():
            for span in spans:
                span.remove()
        self._drawn.clear()
        self._length.clear()
        self._spans.clear()
        self._marks.clear()

        def clear() -> None:
            buffer.delete(0, len(buffer) - len(self.tail))

        if not self.detached:
            self._unlocked(clear)
        old = self.transcript
        old.release()  # its pictures were in the text that was cleared
        self.transcript = Transcript(self.profile.title)
        self.transcript.owner = self.label
        self.transcript.resources = self.editor.resources
        # What the user saw of the old entries is not seen of the new ones.
        self.transcript.follow(old)
        self.transcript.show_thoughts = old.show_thoughts
        self.transcript.output_lines = old.output_lines
        self._write_header()
        if self.queued:
            self._show_queue()
        self.flush()

    @property
    def resting(self) -> bool:
        """Whether the session waits to be continued: it was brought back
        with the windows, and nobody has asked for its agent yet."""
        return self.state == "ended" and self._closing is None and not self.detached

    def rest(self, text: str, *, title: str | None = None) -> None:
        """Make this a session that has no process and starts none until it
        is asked to: `restart` then continues the session that `continues`
        names.  TEXT is what the conversation says meanwhile, and TITLE is
        what the agent called the session."""
        self._set_state("ended")
        if title:
            self._name(title)
        self.note(text)
        self.flush()

    def kept(self) -> dict[str, Any] | None:
        """What the session file keeps of the conversation: the agent, the
        session of the protocol, the project and the title, and no text
        (decision A10).  A session in a worktree of its own also keeps the
        project that it was started from (doc/ACP.md 29.8).  With these go
        the place of its line on the board, and the pin, the note and the
        group that the user gave it (doc/SUPERVISION.md 6).  None for a
        session that has nothing to continue."""
        ident = self.session_id or self.continues
        if ident is None or self.detached or self._closing is not None:
            return None
        kept: dict[str, Any] = {
            "agent": self.profile.name,
            "session": ident,
            "root": str(self.root),
            "title": self.named or "",
        }
        if self.worktree is not None and self.workspace.root is not None:
            kept["project"] = str(self.workspace.root)
            kept["worktree"] = str(self.worktree)
        chosen = self.chosen()
        for key, category in KEPT_OPTIONS:
            if category in chosen:
                kept[key] = chosen[category]
        kept.update(self.board.kept())
        return kept

    def chosen(self) -> dict[str, str]:
        """The model and the effort of the conversation, by category: what
        the agent says that they are, or, before it has said, what they are
        to be set back to (doc/ACP.md 14)."""
        found = dict(self.wanted)
        for _, category in KEPT_OPTIONS:
            option = self.option(category)
            if option is not None:
                found[category] = str(option.current)
        return found

    # -- signing in and out (doc/ACP.md 8) ---------------------------------------------

    async def _ask_auth(self, peer: Peer) -> None:
        """Ask the agent whether it is signed in, if it is one that says.
        An agent that does not answer, or answers with an error, stops
        nothing: the header then says less."""
        found = self.initialized
        if found is None or not found.capabilities.auth_status:
            return
        with contextlib.suppress(RemoteError, acp.Malformed, TimeoutError):
            async with asyncio.timeout(AUTH_LIMIT):
                self._set_auth(await acp.get_auth_status(peer))

    async def ask_quota(self) -> None:
        """Ask the agent for the limits of its account's plan (doc/ACP.md
        30.4), if it is one that says: by `quota/status`, or for Claude by
        its `/usage` in a process of its own (30.12).  An agent that does not
        answer, or answers with an error, stops nothing: what was known is
        kept."""
        peer, found = self._peer, self.initialized
        if found is not None and found.capabilities.quota:
            if peer is None or peer.closed:
                return
            with contextlib.suppress(RemoteError, acp.Malformed, TimeoutError, Gone):
                async with asyncio.timeout(QUOTA_LIMIT):
                    quota.take(self.profile.name, await acp.get_quota(peer))
            return
        launch, name = self.launch, self.profile.name
        known = quota.plan(name)
        if not usage.runs(self.profile) or launch is None or launch.missing or known is None:
            return
        if known.asking:
            return  # another conversation of the profile is asking
        known.asking = True
        try:
            windows = await usage.ask(self.editor, launch, self.label)
        finally:
            known.asking = False
        if windows:
            # A full report of Claude's windows: it replaces what was kept.
            quota.take(name, acp.Quota((acp.Pool(quota.CLAUDE, meters=windows),)))

    def _quota_update(self, params: Any) -> None:
        quota.take(self.profile.name, acp.quota(params))

    def _auth_update(self, params: Any) -> None:
        with contextlib.suppress(acp.Malformed):
            self._set_auth(acp.auth_status(params))

    def _set_auth(self, auth: acp.AuthStatus) -> None:
        if auth != self.auth:
            self.auth = auth
            self._write_header()

    def ways(self) -> list[login.Way]:
        """The ways to sign in to the agent, in the order in which they are
        offered.  None before the programs have been looked for."""
        if self.launch is None:
            return []
        methods = self.initialized.auth_methods if self.initialized is not None else ()
        return login.ways(self.profile, methods, self.launch)

    async def authenticate(self, way: login.Way) -> None:
        """Have the agent sign the user in by WAY, which is one that the
        agent does itself, and then open a session.  The agent does the
        signing in: for one it opens a browser.  Raises `RemoteError` if the
        agent refuses, and `Gone` if its process goes."""
        peer = self._peer
        if self.state != "signed_out" or peer is None or peer.closed:
            raise RigError(f"{self.title} is not waiting for a login")
        if self.signing_in:
            raise RigError(f"{self.title} is signing in already")
        # Until the session is open, or is known not to be: the state is
        # `signed_out` for all of that time, and a second sign-in would open
        # a second session.
        self.signing_in = True
        try:
            await acp.authenticate(peer, way.ident)
            if self.state != "signed_out" or self._peer is not peer:
                return  # closed, or started again, meanwhile
            try:
                await self._ask_auth(peer)
                await self._open(peer)
            except (RemoteError, acp.Malformed) as exc:
                self._refused(exc)
        finally:
            self.signing_in = False

    def restart(self, *, continues: str | None = None) -> None:
        """Stop the agent's process and start it again, with a new session
        of the protocol.  A sign-in that ran in a terminal ends with this,
        because an agent reads its login when it starts.  The conversation
        keeps what it shows.

        With CONTINUES, the new process continues the session of that
        identifier (doc/ACP.md 14): an agent that can send a conversation
        again fills the conversation anew."""
        if self.detached or self._closing is not None:
            return
        self.continues = continues if continues is not None else self.continues
        # The new process is given the model and the effort that this one had.
        self.wanted = self.chosen()
        task, peer = self.task, self._peer
        # What the old process still says, and its going, are not this session's.
        self._transport = self._peer = None
        if peer is not None:
            peer.close()
        self._drop_requests()
        if task is not None:
            task.cancel()  # which stops the process: `_run` kills what it started
        self.initialized = self.opened = self.auth = None
        self.modes, self.options, self.commands, self.usage = None, (), (), None
        self.transcript.cancel_tools()
        self._set_state("starting")
        self._write_header()
        self.start()

    async def logout(self) -> bool:
        """Have the agent sign the user out.  False if the agent cannot be
        told to: the vendor's own program then does it."""
        peer, found = self._peer, self.initialized
        if found is None or not found.capabilities.logout or peer is None or peer.closed:
            return False
        if self.state in ("working", "asking"):
            raise RigError(f"{self.title} is still working: agent.cancel stops it")
        await acp.logout(peer)
        # The session of the protocol went with the login.  What it was set
        # to is forgotten, so that the next one says what it is set to.
        self.opened = None
        self.modes, self.options, self.commands, self.usage = None, (), (), None
        self.auth = acp.AuthStatus("unauthenticated")
        self._write_header()
        if self.state == "idle":
            self._set_state("signed_out")
            self.note(f"Signed out of {self.title}. agent.login signs in again.")
        return True

    def _received(self, message: Any) -> None:
        started = time.perf_counter()
        if self._peer is not None:
            self._peer.received(message)
        self.took("message", time.perf_counter() - started)

    def _handler_failed(self, where: str, exc: BaseException) -> None:
        self.editor.report_exception(f"{where} of {self.label}", exc)

    def _logged(self, text: str) -> None:
        """Keep the agent's error output, which `agent.log` shows."""
        from rig.proc import append_output

        if self.detached:
            return  # the conversation was closed, and its log went with it
        if self.log is None:
            log = self.log = self.editor.buffers.new(f"*agent log: {self.label}*")
            log.read_only = True
            log.locals["unlisted"] = True
        append_output(self.editor, self.log, text)
        rows = ("".join(self._log_tail[-1:]) + text).split("\n")
        self._log_tail[-1:] = rows
        del self._log_tail[: -(LOG_LINES + 1)]

    def _exited(self, transport: Transport) -> None:
        """The process has gone, by itself or because it was stopped."""
        if transport is not self._transport:
            return  # the session has started another since
        if self._peer is not None:
            self._peer.close()  # a request that waits fails with `Gone`
        self._drop_requests()
        if self.state in ("ended", "failed"):
            return
        status = transport.returncode
        if transport.error is not None:
            why = transport.error
        elif status is not None and status < 0:
            why = f"its process was stopped by signal {-status}"
        else:
            why = f"its process exited with status {status}"
        said = [row for row in self._log_tail if row.strip()][-LOG_LINES:]
        last = "\nThe last of what it wrote:\n" + "\n".join(said) if said else ""
        again = "\nagent.restart starts it again and continues the session." if self.opened else ""
        self._fail(f"{self.title} stopped: {why}.{last}{again}")

    def _fail(self, text: str) -> None:
        if self.state in ("ended", "failed"):
            return
        self.transcript.cancel_tools()
        self._set_state("failed")
        self.note(text, "error")
        self.flush()
        self.editor.message(text.split("\n", 1)[0], "error", frame=self.frame)

    def give_up(self, text: str) -> None:
        """Say that the session cannot start, with TEXT as the reason: what
        it needs before its agent is started could not be made."""
        self._fail(text)

    def close(self) -> asyncio.Task[None]:
        """End the session and stop its process.  The task that does so is
        returned: it ends when the process has gone."""
        if self._closing is None:
            loop = self.editor.loop
            assert loop is not None
            self._closing = loop.create_task(self._close())
            self.editor.keep_task(self._closing)
        return self._closing

    async def _close(self) -> None:
        was = self.state
        if was not in ("ended", "failed"):
            self._set_state("ended")
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        peer, transport = self._peer, self._transport
        session_id = self.session_id
        if peer is not None and not peer.closed and session_id is not None:
            if was in ("working", "asking"):
                acp.cancel(peer, session_id)
            self._drop_requests(cancelled=True)
            capabilities = self.initialized.capabilities if self.initialized else None
            if capabilities is not None and capabilities.close_session:
                with contextlib.suppress(RemoteError, Gone, TimeoutError):
                    async with asyncio.timeout(GRACE):
                        await acp.close_session(peer, session_id)
        self._drop_requests()
        # The snapshots of the turns are of no use to a session that is gone,
        # and neither are the pictures that were pasted.
        await self.review.close()
        self.forget_pasted()
        self.forget_previews()
        if transport is None:
            # The process has not been started yet: the task stops before it is.
            if self.task is not None:
                self.task.cancel()
            return
        # An agent stops when its input closes.  One that does not is told
        # to, and one that still does not is killed.
        transport.close_input()
        for stop in (transport.terminate, transport.kill):
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(GRACE):
                    await transport.wait()
            if not transport.running:
                break
            stop()
        await transport.wait()

    def paste_picture(self, data: bytes) -> Path:
        """Write DATA, a PNG picture from the clipboard, to the session's
        folder of pasted pictures as `pasted-1.png`, and so on, and return
        its path (doc/ACP.md AT4, AT5)."""
        if self._pasted_folder is None:
            self._pasted_folder = Path(tempfile.mkdtemp(prefix="rig-pasted-"))
        path = self._pasted_folder / f"pasted-{len(self._pasted) + 1}.png"
        path.write_bytes(data)
        self._pasted.append(path)
        return path

    @property
    def names(self) -> dict[Path, str]:
        """What the pictures that were pasted are called: their names,
        and not their paths, which are of no use to anyone."""
        return {path: path.name for path in self._pasted}

    def attach(self, paths: list[Path]) -> list[Path]:
        """Attach PATHS to the prompt that is being typed, each once, and
        return those that were not attached already."""
        added = [path for path in dict.fromkeys(paths) if path not in self.attachments]
        self.attachments += added
        self.show_previews()
        return added

    def detach(self, path: Path) -> bool:
        """Take PATH out of what is attached; False if it was not."""
        if path not in self.attachments:
            return False
        self.attachments.remove(path)
        self.show_previews()
        return True

    def show_previews(self) -> None:
        """Draw the previews over the input cell again."""
        if self.cell is not None and not self.cell.closed:
            self.cell.above = self.previews(self.cell.text)

    def previews(self, text: str) -> list[dict[str, Any]]:
        """What the input cell shows above its border while it holds TEXT:
        a preview of each file that is attached, and then of each that a
        token of TEXT names, with the command that takes it out (doc/ACP.md
        31.5, 31.6).  A picture's preview is the picture, with the command
        that shows it enlarged."""
        names = self.names
        shown = [(path, str(path)) for path in self.attachments]
        shown += [
            (path, token)
            for token, path in attached_files(text, self.root)
            if path not in self.attachments
        ]
        found: list[dict[str, Any]] = []
        for path, what in shown:
            item: dict[str, Any] = {
                "name": path.name,
                "title": names.get(path) or name_of(path, self.root),
                "command": ["agent.detach", what],
            }
            if path.suffix.lower() in PICTURES:
                number = self._previews.get(path)
                if number is None:
                    number = self._previews[path] = self.editor.resources.image(path)
                item["image"] = number
                # A click on the picture shows it enlarged (doc/ACP.md 10.10, I6).
                item["show"] = ["media.enlarge", str(number), path.name]
            found.append(item)
        return found

    def marked(
        self, text: str, selections: Mapping[str, Selection] | None = None
    ) -> list[tuple[int, int]]:
        """The parts of TEXT, a prompt, that stand for something: a command
        that the agent offers, at the start, and each token that names a
        file or one of SELECTIONS, which are the ones attached to the cell
        unless they are given (doc/ACP.md 10.4)."""
        names = {command.name for command in self.commands}
        found = self.attached if selections is None else selections
        return marked(text, self.root, found, names)

    def faces(self, text: str) -> list[tuple[int, int, str]]:
        """The faces of TEXT as it is typed, in the input cell or the
        prompt area: what stands for something is drawn as such, so that
        the user sees what will be sent (`Minibuffer.faces`)."""
        return [(start, end, FACE_REFERENCE) for start, end in self.marked(text)]

    def cell_changed(self, text: str) -> None:
        """The text of the input cell changed: its previews follow it."""
        if self.cell is not None:
            self.cell.above = self.previews(text)

    def forget_previews(self) -> None:
        """Let go of the pictures that the previews showed."""
        for number in self._previews.values():
            self.editor.resources.forget(number)
        self._previews.clear()

    def forget_pasted(self) -> None:
        """Remove the pictures that were pasted, and their folder."""
        self._pasted.clear()
        if self._pasted_folder is not None:
            shutil.rmtree(self._pasted_folder, ignore_errors=True)
            self._pasted_folder = None

    # -- a turn ------------------------------------------------------------------------

    @property
    def busy(self) -> bool:
        """Whether a turn is running."""
        return self.state in ("working", "asking")

    @property
    def steers(self) -> bool:
        """Whether the agent takes a prompt into the turn that runs, with
        the extension `_session/steering` (doc/ACP.md 9.3)."""
        return self.initialized is not None and self.initialized.steering

    def check_ready(self) -> None:
        """Raise an error that says why a prompt cannot be submitted now.
        One that is submitted while a turn runs is queued, steers the turn
        or is sent at once, as the profile's `busy` says."""
        if self.state == "idle" or self.busy:
            return
        if self.state == "starting":
            raise RigError(f"{self.title} is still starting")
        if self.state == "signed_out":
            raise RigError(f"Not signed in to {self.title}: agent.login signs in")
        if self.state == "failed" or self.resting:
            raise RigError(f"{self.title} has stopped: agent.restart starts it again")
        raise RigError(f"This session with {self.title} has ended")

    def send(self, prompt: str | Prompt, *, queue: bool = False) -> bool:
        """Send PROMPT, which starts a turn.  A prompt that is only text
        carries the files that it names, and nothing else.

        While a turn runs, what happens is the profile's `busy`: with
        `queue` the prompt is kept and is sent when the turn ends, with
        `steer` it goes into the turn that runs where the agent offers that
        and is kept where it does not, and with `send` it is sent at once,
        for the agent to make of it what it does.  With QUEUE it is kept
        whatever the profile says.  False if the prompt was queued."""
        if isinstance(prompt, str):
            prompt = Prompt(prompt)
        self.check_ready()
        if not prompt.text.strip() and not prompt.attached:
            raise RigError("There is nothing to send")
        if self.busy:
            way = self.profile.busy
            # A prompt that would steer a turn waits too while that turn's
            # own prompt has not been sent, so that the two arrive in their
            # order.
            if queue or self._recording or (way == "steer" and not self.steers):
                way = "queue"
            if way == "queue":
                self._enqueue(prompt)
                return False
            if way == "steer":
                self._steering += 1
                self.editor.start_task(
                    self._steer(prompt, len(self.queued)),
                    name=f"agent {self.label} steer",
                    frame=self.frame,
                    owner="rig.agent",
                )
                return True
        self._send(prompt)
        return True

    async def _steer(self, prompt: Prompt, ahead: int) -> None:
        """Send PROMPT into the turn that runs, when AHEAD prompts were
        queued.  It is shown when the agent
        has taken it, in its place among what the turn says, marked as a
        prompt that steered.  When the turn has ended meanwhile, the agent
        gives it back, and it is sent as the next turn's prompt: Rig starts
        every turn, so that each has its snapshot (doc/ACP.md 27.1)."""
        peer, session_id = self._peer, self.session_id
        assert peer is not None and session_id is not None
        try:
            outcome = await acp.steer(peer, session_id, self.blocks(prompt))
        except Gone:
            # The process went: the prompt is kept, as a queued one is.
            outcome = acp.PROMPT_REQUIRED
        except RemoteError as exc:
            self.note(
                f"{self.title} did not take the prompt into the turn: {exc.message} "
                f"({exc.code}). It is queued.",
                "error",
            )
            outcome = acp.PROMPT_REQUIRED
        finally:
            self._steering -= 1
        if outcome == acp.PROMPT_REQUIRED:
            # It is queued in the order in which the prompts were submitted:
            # after those that were queued before it, and before the others.
            self._enqueue(prompt, ahead)
            self._send_queued()
            return
        self._entry(prompt, steered=True)
        self.flush()

    def _enqueue(self, prompt: Prompt, at: int | None = None) -> None:
        """Queue PROMPT, with a key of its own: last, or at place AT."""
        at = len(self.queued) if at is None else min(at, len(self.queued))
        self._next_key += 1
        self.queued.insert(at, prompt)
        self.queued_keys.insert(at, self._next_key)
        self._show_queue()

    def unqueue(self, key: int | None = None) -> Prompt | None:
        """Take back the queued prompt whose key is KEY, or the one that was
        queued last.  None if that prompt is not queued: it may have been
        sent."""
        if key is None:
            index = len(self.queued) - 1
        elif key in self.queued_keys:
            index = self.queued_keys.index(key)
        else:
            index = -1
        if index < 0:
            return None
        del self.queued_keys[index]
        prompt = self.queued.pop(index)
        self._show_queue()
        return prompt

    def _show_queue(self) -> None:
        shown = [prompt.shown(self.root) for prompt in self.queued]
        self.transcript.queue(shown, self.queued_keys)
        self._dirty()

    def _send_queued(self) -> None:
        """Send the oldest prompt that waits, if no turn runs.  The others
        wait for its turn.  Nothing is sent while a prompt that was to
        steer a turn has no answer: the agent may give it back, and it
        then comes first."""
        if self.state == "idle" and self.queued and not self._steering:
            prompt = self.queued.pop(0)
            del self.queued_keys[0]
            self._show_queue()
            self._send(prompt)

    def _entry(self, prompt: Prompt, *, steered: bool = False) -> Entry:
        """Show PROMPT in the conversation, as it is sent."""
        # The pictures that were attached are drawn in miniature, each
        # named as its preview over the cell was, and the line under the
        # words names the rest (doc/ACP.md AT16).
        pictured: dict[Path, Shown] = {}
        for path in prompt.pictures():
            kept = self.transcript.keep_file(str(path))
            if kept is not None and kept[1] == "image":
                pictured[path] = Shown(kept[0], path.name, kept[1])
        said = prompt.shown(self.root, pictured=pictured)
        return self.transcript.user(
            said,
            shown=tuple(pictured.values()),
            marked=self.marked(prompt.text, prompt.selections),
            steered=steered,
        )

    def _send(self, prompt: Prompt) -> None:
        restored = self.review.take_restored()
        if restored:
            # The agent still remembers what it wrote in them (doc/ACP.md 27.5).
            prompt = replace(prompt, restored=(*prompt.restored, *restored))
        # A prompt that is sent while a turn runs steers that turn, and
        # starts none.
        starts = self._turns == 0
        if starts and self.clears(prompt):
            # The agent forgets the conversation, so it is not shown either:
            # the prompt that cleared it is the first thing that is left.
            self._reset()
        entry = self._entry(prompt)
        if starts:
            self._turn_began = time.monotonic()
        self._turns += 1
        if self.state == "idle":
            self._set_state("working")
        self.flush()
        self._turn = self.editor.start_task(
            self._prompt(prompt, entry.serial if starts else None),
            name=f"agent {self.label} turn",
            frame=self.frame,
            owner="rig.agent",
        )

    def clears(self, prompt: Prompt) -> bool:
        """Whether PROMPT is a command that clears the agent's context: one
        that the profile's `clears` names, alone, with nothing attached."""
        words = prompt.text.split()
        if len(words) != 1 or not words[0].startswith("/") or prompt.attached:
            return False
        return words[0][1:] in self.profile.clears

    def blocks(self, prompt: Prompt) -> list[dict[str, Any]]:
        """The content blocks that PROMPT is sent as (doc/ACP.md 12.1)."""
        found = self.initialized
        embedded = found is not None and found.capabilities.embedded_context
        images = found is not None and found.capabilities.image
        return prompt.blocks(self.root, embedded=embedded, images=images)

    async def _recorded(self, first: int) -> bool:
        """Record the working tree before a turn whose prompt is the entry
        with the serial number FIRST (doc/ACP.md 27.1).  The prompt waits
        for this.  False if the turn was cancelled meanwhile: its prompt
        is then not sent."""
        self.turn += 1
        self._recording, self._early = True, False
        try:
            await self.review.begin(self.turn, first)
        finally:
            self._recording = False
        return not self._early

    async def _prompt(self, prompt: Prompt, first: int | None = None) -> None:
        """Send PROMPT and wait for its turn to end.  FIRST is the serial
        number of its entry if it starts a turn, and None if it steers one."""
        peer, session_id = self._peer, self.session_id
        assert peer is not None and session_id is not None
        reason = ""
        try:
            if first is None or await self._recorded(first):
                result = await acp.prompt(peer, session_id, self.blocks(prompt))
            else:
                # The prompt was not sent, so the agent was not told of the
                # files that were restored: the next prompt tells it.
                self.review.restored[:0] = prompt.restored
                result = acp.PromptResult("cancelled")
        except Gone:
            # The process went: `_exited` has said so, and the state is `failed`.
            self._turns -= 1
            if self._turns <= 0:
                self.transcript.end_turn()  # the turn is over, though no agent ended it
                # The state changed before this, when the process went: a
                # list of the sessions is told of the turn that it now counts.
                agent_session_changed.run(self, "state")
            agent_turn_ended.run(self, "")
            return
        except RemoteError as exc:
            self.note(f"{self.title} answered with an error: {exc.message} ({exc.code})", "error")
        else:
            reason = result.stop_reason
            words = stop_reason(reason)
            if words:
                self.note(words, "warning")
        self._turns -= 1
        # A prompt that was sent while this one ran is still being answered
        # (`busy = send`): the session works until the last of them ends.
        last = self._turns <= 0
        if last:
            if reason != "end_turn":
                # A tool call that was running when the turn stopped will not finish.
                self.transcript.cancel_tools()
            for asked in list(self._forms):
                asked.cancel()  # a form that outlived its turn has nobody to answer to
            # The last entry keeps that a turn ended at it (doc/SUPERVISION.md
            # 4), and below it is said how long the turn took (doc/ACP.md 10.2).
            began = self._turn_began
            self._turn_began = None
            took = None if began is None else (time.monotonic() - began, time.time())
            self.transcript.end_turn(took)
        self.flush()
        # What the turn wrote is seen now, and not at the next poll (12.3).
        self._look()
        if last and self.busy:
            self._set_state("idle")
        if last and self.state == "idle":
            # Since when the session is finished, until the user looks at it.
            self.attention.ended = attention.now()
            agent_session_changed.run(self, "state")
        agent_turn_ended.run(self, reason)
        self._send_queued()

    def cancel(self) -> bool:
        """Ask the agent to stop the turn.  False if no turn is running.
        Every permission request that waits is answered with `cancelled`,
        which the protocol requires.  The agent then ends the turn itself."""
        peer, session_id = self._peer, self.session_id
        if self.state not in ("working", "asking") or peer is None or session_id is None:
            return False
        if self._recording:
            # The prompt has not been sent, so the agent has nothing to stop.
            self._early = True
            return True
        acp.cancel(peer, session_id)
        self._drop_requests(cancelled=True)
        self.transcript.cancel_tools()
        self._dirty()
        return True

    # -- what the agent sends ----------------------------------------------------------

    def _update(self, params: Any) -> None:
        try:
            found = acp.session_update(params)
        except acp.Malformed:
            return
        expected = self.session_id or self._loading
        if expected is not None and found.session_id != expected:
            return  # of a session that is not this one
        update = found.update
        loading = self._loading is not None
        if isinstance(update, acp.AvailableCommands):
            self.commands = update.commands
            if self.cell is not None and not self.cell.closed:
                self.cell.restyle()  # a command typed already may be one now
        elif isinstance(update, acp.CurrentMode):
            self.modes = replace(self.modes or acp.Modes(update.mode_id), current=update.mode_id)
            self._write_header()
        elif isinstance(update, acp.ConfigOptions):
            self.options = update.options
            self._write_header()
        elif isinstance(update, acp.SessionInfoChanged):
            if "title" in update.changed:
                self._name(update.title)
        elif isinstance(update, acp.Usage):
            self.usage = update
            for meter in update.rate_limits:
                quota.note(self.profile.name, meter)
            if self.cell is not None:
                self.cell.info = self.cell_info  # its ring of the context
            self.editor.update_frames()  # the status bar says it
        elif isinstance(update, (acp.ToolCall, acp.ToolCallUpdate)):
            before = self.transcript.tool(update.id)
            was = (before.status, before.locations[:1]) if before is not None else ("", ())
            entry = self.transcript.apply(update)
            assert entry is not None
            self._dirty()
            if not loading:  # what is sent again happened before
                self._tool_changed(entry, *was)
            agent_session_changed.run(self, "activity")
        elif self.transcript.apply(update, loading=loading) is not None:
            self._dirty()
            if isinstance(update, acp.Plan):
                agent_session_changed.run(self, "activity")
            if isinstance(update, acp.Notice) and not loading:
                kind = SEVERITIES.get(update.severity, "info")
                self.editor.message(f"{self.title}: {update.title}", kind, frame=self.frame)
                failed = connections.failure_of(update.title)
                if failed is not None:
                    self.mcp_failures[failed[0]] = (failed[1], update.description or "")

    def _tool_changed(self, entry: Entry, status: str, place: tuple[acp.Location, ...]) -> None:
        """A tool call was announced or changed.  STATUS and PLACE are what
        it had before: its status, and the first place that it named."""
        if entry.locations and entry.locations[:1] != place and self.located is not None:
            self.editor.guard("following an agent", self.located, self, entry)
        ends = entry.status in FINISHED and status not in FINISHED
        if ends and entry.status != "cancelled" and entry.tool_kind in CHANGES:
            self._look(entry)

    def _look(self, entry: Entry | None = None) -> None:
        """The agent may have changed files: the disk is looked at now, and
        the file tree and the git panel are brought up to date.  A buffer
        with nothing unsaved then holds what its file holds, as one undo
        step (`rig/disk.py`).  ENTRY is the tool call that has just ended."""
        from rig import filetree

        if entry is not None:
            self._collisions(entry)
        filetree.changed(self.editor)

    def path(self, name: str) -> Path:
        """The file that an agent calls NAME, which it may give from the
        project's root."""
        file = Path(name).expanduser()
        return file if file.is_absolute() else self.root / file

    def _collisions(self, entry: Entry) -> None:
        """Note the files that the tool call ENTRY names and that were
        written under a buffer with unsaved text.  The buffer is left alone,
        and the conversation says so under the tool call (doc/ACP.md 12.3)."""
        named = [place.path for place in entry.locations]
        named += [item.path for item in entry.content if isinstance(item, acp.Diff)]
        found: list[str] = []
        for name in dict.fromkeys(named):
            buffer = self.editor.buffers.find_file(self.path(name))
            if buffer is not None and buffer.modified and buffer.changed_on_disk():
                found.append(name)
        if tuple(found) != entry.collides:
            entry.collides = tuple(found)
            self.transcript.touch(entry)
            self._dirty()

    def _name(self, title: str | None) -> None:
        """The agent has given the session a title, or has taken it away.
        It is in the header, and it is what the window's tab says."""
        locals_ = self.buffer.locals
        if self.named is None:
            self._tab_title = locals_.get("tab_title")
        self.named = title.strip() or None if title else None
        if self.named is not None:
            locals_["tab_title"] = self.named
        elif self._tab_title is not None:
            locals_["tab_title"] = self._tab_title
        else:
            locals_.pop("tab_title", None)
        self._write_header()
        self.editor.update_frames()

    async def _permission(self, params: Any) -> dict[str, Any]:
        try:
            request = acp.permission_request(params)
        except acp.Malformed as exc:
            raise RemoteError(INVALID_PARAMS, str(exc)) from None
        if not self.alive or not request.options:
            return acp.cancelled()
        loop = asyncio.get_running_loop()
        # The tool call that it is about is shown, if it was not already,
        # with the options under it.
        entry = self.transcript.ask(request.tool_call, request.options)
        self.attention.requests += 1
        asking = Asking(
            request, loop.create_future(), entry, attention.now(), self.attention.requests
        )
        self.requests.append(asking)
        if self.state != "asking":
            self._before_asking = self.state
            self._set_state("asking")
        else:
            agent_session_changed.run(self, "state")  # it asks one thing more
        self.flush()
        if self.requested is not None:
            self.editor.guard("asking about a permission", self.requested, self, asking)
        agent_permission_requested.run(self, asking)
        try:
            # Only a person answers, and nothing answers for one: no rule of
            # Rig's, and no timer (doc/ACP.md 11.1).
            return await asking.answer
        finally:
            if asking in self.requests:
                self.requests.remove(asking)
            other = next((a for a in self.requests if a.entry is entry), None)
            if other is None:
                self.transcript.answered(entry)
            elif entry.options:
                entry.options = other.request.options
                self.transcript.touch(entry)
            self._dirty()
            if self.state == "asking" and not self.requests:
                self._set_state(self._before_asking)
            else:
                agent_session_changed.run(self, "state")  # it asks one thing fewer

    def waiting(self) -> list[Asking]:
        """The permission requests that wait for the user, oldest first."""
        return [asking for asking in self.requests if not asking.answer.done()]

    def waits(self) -> attention.Waits | None:
        """Whether this session waits for the user, and since when
        (doc/SUPERVISION.md 3).  It is blocked while its agent asks for a
        permission or a form, needs a sign-in or has stopped, and finished
        when a turn has ended that the user has not looked at."""
        asked = [asking.arrived for asking in self.waiting()]
        asked.extend(self._forms.values())
        return self.attention.waits(min(asked) if asked else None)

    async def _elicitation(self, params: Any) -> dict[str, Any]:
        """The agent wants a form filled in (doc/ACP.md 6.2)."""
        try:
            form = acp.elicitation(params)
        except acp.Malformed as exc:
            raise RemoteError(INVALID_PARAMS, str(exc)) from None
        if form.mode != "form" or self.elicit is None:
            # A mode that was not offered: the protocol has this error for it.
            raise RemoteError(INVALID_PARAMS, f"Rig does not offer the mode {form.mode!r}")
        if not self.alive:
            return acp.declined()
        # The questions are shown whole in the conversation, and stay there
        # with their answers (doc/ACP.md 26.3).
        entry = self.transcript.form(form)
        self._dirty()
        answer: dict[str, Any] = acp.declined()
        # The form is asked in a task of its own, so that it can be taken
        # away when its turn is cancelled or ends, as a request is.
        asked = asyncio.ensure_future(self.elicit(self, form))
        self._forms[asked] = attention.now()
        agent_session_changed.run(self, "state")  # it waits for the form
        try:
            answer = await asked
            return answer
        except asyncio.CancelledError:
            if asked.cancelled():
                return answer  # taken away with its turn
            asked.cancel()  # the connection has gone
            raise
        finally:
            del self._forms[asked]
            self.transcript.form_ended(entry, answer.get("action") == "accept")
            self._dirty()
            agent_session_changed.run(self, "state")

    def form_asks(self, form: acp.Elicitation, at: int, replies: Mapping[str, str]) -> None:
        """The form FORM asks its question AT now, and has REPLIES so far,
        each as the user's answer is shown."""
        entry = next((e for e in reversed(self.transcript.entries) if e.form is form), None)
        if entry is not None:
            self.transcript.form_asks(entry, at, replies)
            self._dirty()

    def answer(self, asking: Asking, option_id: str) -> None:
        """Answer a permission request with one of its options."""
        if not asking.answer.done():
            asking.answer.set_result(acp.selected(option_id))

    def _drop_requests(self, *, cancelled: bool = False) -> None:
        """Stop waiting for the user: each request is answered with
        `cancelled`, or, when the agent has gone, with nothing."""
        for asking in list(self.requests):
            if not asking.answer.done():
                if cancelled:
                    asking.answer.set_result(acp.cancelled())
                else:
                    asking.answer.cancel()
        # A form that is being filled in is for work that has stopped.
        for asked in list(self._forms):
            asked.cancel()

    # -- the conversation's buffer -----------------------------------------------------

    def note(self, text: str, severity: str = "info") -> None:
        """Say something in the conversation that is neither side's words."""
        self.transcript.note(text, severity)
        self._dirty()

    def _set_state(self, state: str) -> None:
        changed = state != self.state
        if changed:
            # A session that needs a sign-in or has stopped is blocked from
            # now on.  A turn that ended is no longer the last thing that
            # happened once another starts, or the session stops or starts
            # again.  A sign-in or a permission request between two turns
            # leaves it as it is.
            at = self.attention.changed = attention.now()
            self.attention.blocked = at if state in BLOCKING else None
            if state in ("starting", "working", "ended", "failed"):
                self.attention.ended = None
        self.state = state
        self.editor.update_frames()
        if changed:
            agent_session_changed.run(self, "state")

    # -- modes and options (doc/ACP.md 13) ---------------------------------------------

    def option(self, category: str) -> acp.ConfigOption | None:
        """The option of the session that chooses among the values of
        CATEGORY, which is `mode`, `model` or `thought_level`."""
        return next(
            (o for o in self.options if o.category == category and o.kind == "select"), None
        )

    @property
    def mode(self) -> tuple[str, str] | None:
        """The mode that the session is in, as its identifier and its name."""
        option = self.option("mode")
        if option is not None:
            return _chosen(option)
        modes = self.modes
        if modes is None:
            return None
        name = next((m.name for m in modes.available if m.id == modes.current), modes.current)
        return modes.current, name

    @property
    def model(self) -> tuple[str, str] | None:
        option = self.option("model")
        return _chosen(option) if option is not None else None

    @property
    def effort(self) -> tuple[str, str] | None:
        """How much the agent thinks, where its model offers a choice: the
        option of the category `thought_level`."""
        option = self.option(EFFORT)
        return _chosen(option) if option is not None else None

    def context_info(self) -> dict[str, Any]:
        """What the context panel of the options sidebar shows of this
        conversation (doc/ACP.md 30.5): the agent's title, the tokens in the
        context and its size, the parts of it that the agent reports, and
        the cost that it reports.  `used` and `size` are None until the
        agent has said them.  No agent reports parts yet, so `parts` is
        empty (U6)."""
        usage = self.usage
        found: dict[str, Any] = {
            "title": self.title,
            "used": usage.used if usage is not None else None,
            "size": usage.size if usage is not None else None,
            "parts": [],
            "cost": status.money(usage.cost) if usage and usage.cost else None,
            "cost_title": status.COST_TITLE,
        }
        # The numbers as every part of the interface writes them.
        if usage is not None:
            found["used_text"] = status.short(usage.used)
            found["size_text"] = status.short(usage.size)
            found["free_text"] = status.short(max(0, usage.size - usage.used))
        return found

    @property
    def cell_below(self) -> list[dict[str, Any]]:
        """What is under the input cell's border: nothing, since the ring of
        the plan moved into its row (doc/CONSISTENCY.md stage 4)."""
        return []

    def plan_changed(self) -> None:
        """The figures of the plan of this session's account changed: the
        ring in the cell's row and the header say them again."""
        if self.cell is not None:
            self.cell.info = self.cell_info
        self._write_header()

    @property
    def cell_info(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """What the input cell says in the row under what is typed
        (doc/ACP.md 10.4).  At the left is the mode, where the agent has
        modes.  At the right is the model, or the agent's name where it
        names no model, and the effort, where the model offers a choice.
        A click on each chooses another (`agent.choose`).  Then a ring that
        fills as the context does, once the agent has said how full it is:
        an item with a `meter`, the share from 0 to 1, its percentage as its
        text, and a `title`.  Last is the ring of the plan's limits
        (doc/ACP.md 30.4), so that nothing is under the cell's border
        (doc/CONSISTENCY.md stage 4).  The row begins with the button that
        attaches files (doc/ACP.md AT1)."""
        mode, model, effort, usage = self.mode, self.model, self.effort, self.usage

        def item(text: str, what: str) -> dict[str, Any]:
            return {"text": text, "command": ["agent.choose", what]}

        attach = {
            "text": "",
            "symbol": "plus",
            "title": "Attach files",
            "command": ["agent.attach"],
        }
        left = [attach] + ([item(mode[1], "mode")] if mode is not None else [])
        right = [item(model[1], "model") if model is not None else {"text": self.title}]
        if effort is not None:
            right.append(item(effort[1], "effort"))
        if usage is not None and usage.size > 0:
            share = min(1.0, max(0.0, usage.used / usage.size))
            said = f"{status.short(usage.used)} of {status.short(usage.size)} tokens"
            # Down to a whole percent, as the context panel says it.
            percent = f"{usage.used * 100 // usage.size}%"
            right.append(
                {"text": percent, "meter": round(share, 4), "title": f"Context: {said} ({percent})"}
            )
        right.append(quota.ring(self.profile.name))
        return left, right

    def mode_choices(self) -> list[tuple[str, str, str]]:
        """The modes that the session can be put in: for each its
        identifier, its name and what the agent says of it."""
        option = self.option("mode")
        if option is not None:
            return [(c.value, c.name, c.description or "") for c in option.choices]
        modes = self.modes
        return [(m.id, m.name, m.description or "") for m in modes.available] if modes else []

    @property
    def unguarded(self) -> bool:
        """Whether the agent is in a mode in which it does not ask before
        it acts (doc/ACP.md 11.3)."""
        mode = self.mode
        return mode is not None and mode[0] in self.profile.unguarded

    def _connection(self) -> tuple[Peer, str]:
        peer, session_id = self._peer, self.session_id
        if peer is None or peer.closed or session_id is None or not self.alive:
            raise RigError(f"This session with {self.title} is not running")
        return peer, session_id

    async def set_mode(self, mode_id: str) -> None:
        """Put the session in the mode MODE_ID.  An agent that has options
        is told with the option of the category `mode`, and one that has
        only modes with `session/set_mode`."""
        option = self.option("mode")
        if option is not None:
            await self.set_option(option.id, mode_id)
            return
        if self.modes is None:
            raise RigError(f"{self.title} has no modes")
        peer, session_id = self._connection()
        await acp.set_mode(peer, session_id, mode_id)
        self.modes = replace(self.modes, current=mode_id)
        self._write_header()

    async def set_option(self, ident: str, value: str | bool) -> None:
        """Set the option IDENT of the session to VALUE."""
        peer, session_id = self._connection()
        after = await acp.set_config_option(peer, session_id, ident, value)
        # An agent answers with all its options.  One that answers with none
        # has still set this one.
        self.options = after or tuple(
            replace(o, current=value) if o.id == ident else o for o in self.options
        )
        self._write_header()

    def toggle_group(self, entry: Entry) -> None:
        """Open the group of the tool call ENTRY, or close it (doc/ACP.md 10.9)."""
        self.transcript.toggle_group(entry)
        self._dirty()

    def toggle_details(self, entry: Entry) -> None:
        """Show the details of the tool call ENTRY, or hide them."""
        self.transcript.toggle_details(entry)
        self._dirty()

    def open_output(self, entry: Entry, opened: bool = True) -> None:
        """Show all of the output of the tool call ENTRY in the conversation,
        or, if not OPENED, only its first lines."""
        if entry.kind != "tool" or entry.expanded == opened:
            return
        entry.expanded = opened
        self.transcript.touch(entry)
        self._dirty()

    def style(self, *, show_thoughts: bool, output_lines: int) -> None:
        """What the options say of how a conversation is drawn."""
        transcript = self.transcript
        if (transcript.show_thoughts, transcript.output_lines) == (show_thoughts, output_lines):
            return
        transcript.show_thoughts, transcript.output_lines = show_thoughts, output_lines
        transcript.touch_all()
        self._dirty()

    def _write_header(self) -> None:
        """The header says what does not change in a turn: the agent, the
        session's title, the directory and the sign-in.  The mode, the
        model and the plan are the input cell's to say, and the header says
        them only where there is no cell (doc/CONSISTENCY.md, stage 1)."""
        first = [self.title]
        if self.named:
            first.append(self.named)
        first.append(paths.abbreviate(self.root))
        has_cell = bool(self.tail)
        mode, model = self.mode, self.model
        if mode is not None and not has_cell:
            first.append(f"Mode: {mode[1]}")
        if model is not None and not has_cell:
            first.append(f"Model: {model[1]}")
        unguarded = self.unguarded
        if unguarded:
            first.append(NO_APPROVALS)
        rows = [" · ".join(first)]
        # How the session is billed, as far as Rig knows (rule R4).
        rows += login.billing(
            self.title,
            self.launch,
            self.auth,
            quota.summary(self.profile.name),
            says_plan=not has_cell,
        )
        self.transcript.header(rows, unguarded=unguarded)
        if self.cell is not None:
            self.cell.info = self.cell_info  # the input cell says the mode and the model too
        self._dirty()
        self.editor.update_frames()  # the status bar says what the mode is

    def redraw(self, entry: Entry) -> None:
        """Draw ENTRY again, soon: what is said below it has changed, such as
        the figures of a background task that it started (doc/ACP.md 32.6)."""
        self.transcript.touch(entry)
        self._dirty()

    def _dirty(self) -> None:
        """Have the buffer written soon: at once if it has not been for a
        while, and otherwise when 30 ms have gone since the last write."""
        loop = self.editor.loop
        if self._timer is not None or loop is None:
            return
        wait = max(0.0, WRITE_EVERY - (loop.time() - self._written))
        self._timer = loop.call_later(wait, self.flush)

    def _unlocked(self, write: Callable[[], None]) -> None:
        """Run WRITE, which changes the buffer as the session does and not
        as an edit does: the buffer is read-only and keeps no undo history."""
        buffer = self.buffer
        read_only, buffer.read_only = buffer.read_only, False
        try:
            write()
        finally:
            buffer.read_only = read_only
            buffer.undo.clear()
            buffer.saved_tick = buffer.tick

    def _views(self) -> list[View]:
        buffer = self.buffer
        return [
            view
            for frame in self.editor.frames.values()
            for view in frame.views.values()
            if view.buffer is buffer
        ]

    def flush(self) -> None:
        """Write the entries that changed to the buffer, and nothing else.
        A view whose last line was in sight stays at the end, and a view
        that was scrolled back stays where it is.  Writes may come faster
        than the frontend draws them: a view whose frontend last said that
        it was at the end of its text, though that text was some writes
        ago, stays at the end too, as does one that has not answered since
        the last write took it there."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        loop = self.editor.loop
        if loop is not None:
            self._written = loop.time()
        changed = self.transcript.take_changed()
        if not changed or self.detached:
            return
        started = time.perf_counter()
        buffer = self.buffer
        end, last = len(buffer), buffer.line_count
        following: list[tuple[View, bool]] = []
        awaited: dict[int, tuple[int, int, int] | None] = {}
        for view in self._views():
            seen = view.viewport
            at_end = view.cursor.pos >= end - len(self.tail)
            # A viewport is what the frontend last said.  A view that the
            # last write took to the end, and whose frontend has not
            # answered since, still has the viewport that it had before
            # that write: it is at the end, though the viewport is not.
            unanswered = view.id in self._revealed and self._revealed[view.id] == seen
            if seen is None:
                follows = at_end
            else:
                follows = seen[1] >= last or view.at_end is True or unanswered
            if follows:
                following.append((view, at_end))
                awaited[view.id] = seen
        self._unlocked(lambda: self._write(changed))
        for view, at_end in following:
            if at_end:
                view.selections.set([(len(buffer), len(buffer))])
            view.reveal(len(buffer), "bottom")
        self._revealed = awaited
        self.took("write", time.perf_counter() - started)

    def _write(self, changed: list[Entry]) -> None:
        """Write CHANGED, in order, until `MAX_WRITE` characters have been
        written.  What is left is written 30 ms later: a buffer looks at
        every line that it is given, so a message of megabytes that was
        written at once would hold the loop for longer than a turn of it may
        take (doc/ACP.md 22, F15)."""
        buffer = self.buffer
        layer = buffer.layer(LAYER)
        budget = MAX_WRITE
        for index, entry in enumerate(changed):
            drawn = self.transcript.draw(entry)
            if drawn.marks:
                drawn = replace(drawn, marks=self._file_links(entry, drawn.marks))
            length = self._length.get(entry.serial)
            # The plan is the last entry, and a new entry goes above it.
            plan = self._plan()
            if length is None:
                base = len(buffer) - len(self.tail) if entry.serial else 0
                if plan is not None and entry.serial:
                    base -= self._length[plan.serial]
                old = ""
            else:
                base = self._start(entry)
                old = buffer[base : base + length]
            start, stop, text = difference(old, drawn.text)
            marks: list[tuple[int, int, Any]] = [
                *((a, b, {"face": face}) for a, b, face in drawn.spans),
                *drawn.links,
                # The pointer over what a click follows is a hand.
                *((a, b, {"face": FACE_CLICKABLE}) for a, b, p in drawn.links if LINK in p),
                *drawn.marks,
            ]
            if start == stop and not text and self._marks.get(entry.serial) == marks:
                continue
            whole = len(text) <= budget
            if not whole and budget < MIN_PIECE:
                self._later(changed[index:])
                break
            if not whole:
                # At the end of a line, if a line ends in the part that fits.
                text = text[: text.rfind("\n", 0, budget) + 1 or budget]
            if start != stop or text:
                buffer.replace(base + start, base + stop, text)
            budget -= len(text)
            if length is None:
                if not entry.serial:
                    self._drawn.insert(0, entry)  # the header
                elif plan is not None:
                    self._drawn.insert(len(self._drawn) - 1, entry)
                else:
                    self._drawn.append(entry)
            written = self._length[entry.serial] = len(old) - (stop - start) + len(text)
            self._mark(entry.serial, layer, base, start, written, marks)
            if not whole:
                self._later(changed[index:])
                break
        self._trim()

    def _file_links(
        self, entry: Entry, marks: tuple[tuple[int, int, Mapping[str, Any]], ...]
    ) -> tuple[tuple[int, int, Mapping[str, Any]], ...]:
        """MARKS, of the agent's message ENTRY, with the names of files that
        exist made links (doc/ACP.md 10.7, M5).  A name that has not been
        looked for is looked for once, away from the loop, and the message is
        drawn again when the answer comes."""
        if not any(filelinks.FILE in props for _a, _b, props in marks):
            return marks
        wanted = filelinks.wanted(marks, entry.files)
        if wanted:
            loop = self.editor.loop
            if loop is None:
                entry.files.update(filelinks.check(self.root, wanted))
            else:
                self._check_files(loop, entry, wanted)
        return tuple(filelinks.resolve(marks, entry.files, LINK, FACE_LINK, FACE_CLICKABLE))

    def _check_files(self, loop: asyncio.AbstractEventLoop, entry: Entry, names: list[str]) -> None:
        """Look for the files of NAMES, from the message ENTRY, in a thread."""
        names = [name for name in names if (entry.serial, name) not in self._checking]
        if not names:
            return
        self._checking.update((entry.serial, name) for name in names)

        def done(future: asyncio.Future[dict[str, str | None]]) -> None:
            self._checking.difference_update((entry.serial, name) for name in names)
            found = (
                future.result()
                if not future.cancelled() and future.exception() is None
                else dict.fromkeys(names)
            )
            entry.files.update(found)
            if any(found.values()) and self._length.get(entry.serial) is not None:
                self.transcript.touch(entry)
                self._dirty()

        future = loop.run_in_executor(None, filelinks.check, self.root, names)
        future.add_done_callback(done)

    def _mark(
        self,
        serial: int,
        layer: Any,
        base: int,
        start: int,
        written: int,
        marks: list[tuple[int, int, Any]],
    ) -> None:
        """Put the spans of MARKS over an entry at BASE whose text was
        written from START, and of which WRITTEN characters are there.  A
        span that ends before START, where nothing was written, and that
        the entry has again is kept as it is: a message that grows at its
        end would otherwise have every span of its Markdown made again, and
        every line of it drawn again, each time that a piece arrived."""
        kept: dict[tuple[int, int, str], list[Span]] = {}
        for span, (a, b, props) in zip(
            self._spans.get(serial, ()), self._marks.get(serial, ()), strict=False
        ):
            if a < start and b <= start:
                kept.setdefault((a, b, repr(props)), []).append(span)
        spans: list[Span] = []
        made: list[tuple[int, int, Any]] = []
        for a, b, props in marks:
            if a >= written:
                continue
            same = kept.get((a, b, repr(props)))
            spans.append(
                same.pop() if same else layer.add(base + a, base + min(b, written), **props)
            )
            made.append((a, b, props))
        now = {id(span) for span in spans}
        for span in self._spans.get(serial, ()):
            if id(span) not in now:
                span.remove()
        self._spans[serial] = spans
        self._marks[serial] = made

    def _later(self, entries: list[Entry]) -> None:
        """Have ENTRIES, which this write had no room for, written by the next."""
        for entry in entries:
            self.transcript.touch(entry)
        self._dirty()

    def _start(self, entry: Entry) -> int:
        """Where ENTRY begins in the buffer.  It is counted from the end,
        because an entry that changes is nearly always among the last."""
        position = len(self.buffer) - len(self.tail)
        for other in reversed(self._drawn):
            position -= self._length[other.serial]
            if other is entry:
                return position
        raise KeyError(entry.serial)

    def _plan(self) -> Entry | None:
        """The plan, if the buffer holds it: it is then the last entry."""
        last = self._drawn[-1] if self._drawn else None
        return last if last is not None and last.serial == PLAN_SERIAL else None

    def places(self) -> list[tuple[Entry, int, int]]:
        """Each entry that the buffer holds, with where it begins and ends."""
        found: list[tuple[Entry, int, int]] = []
        position = 0
        for entry in self._drawn:
            length = self._length[entry.serial]
            found.append((entry, position, position + length))
            position += length
        return found

    def entry_at(self, pos: int) -> Entry | None:
        """The entry that the position POS of the buffer is in."""
        return next((entry for entry, start, end in self.places() if start <= pos < end), None)

    def place_of(self, entry: Entry) -> int | None:
        """Where the first line of ENTRY that is not blank begins, or None
        if the buffer does not hold the entry."""
        for other, start, end in self.places():
            if other is entry:
                return start + 1 if end > start and self.buffer[start] == "\n" else start
        return None

    def symbols(self) -> list[Symbol]:
        """The turns, the tool calls and the plan, as the symbols of the
        conversation (doc/ACP.md 10.6).  A tool call is inside its turn."""
        places = {entry.serial: (start, end) for entry, start, end in self.places()}
        every = self.transcript.outline()
        rows = [row for row in every if row[0].serial in places]
        last = len(self.buffer) - len(self.tail)
        turns = [places[e.serial][0] for e, _, kind, _ in rows if not kind.startswith("tool-")]
        index = {id(entry): number for number, (entry, _, _, _) in enumerate(rows)}
        found: list[Symbol] = []
        for entry, name, kind, parent in rows:
            start, end = places[entry.serial]
            if kind == "heading":
                # A turn goes on until the next, or until the plan.
                end = min((turn for turn in turns if turn > start), default=last)
            at = start + 1 if end > start and self.buffer[start] == "\n" else start
            inside = index.get(id(every[parent][0])) if parent is not None else None
            found.append(Symbol(name, kind, at, max(end, at), at, inside))
        return found

    def _trim(self) -> None:
        """Drop the oldest entries of a conversation that has grown beyond
        `process_output_limit`, as the output of a program is dropped."""
        buffer = self.buffer
        limit = int(self.editor.options.process_output_limit)
        if len(buffer) <= limit + limit // 4:
            return
        first = 1 if self._drawn and self._drawn[0].serial == 0 else 0
        base = self._length[0] if first else 0
        count = gone = 0
        # The last entry stays whatever its size: it is what is being read.
        # So does the plan, which is after it.
        keep = 2 if self._plan() is not None else 1
        while first + count < len(self._drawn) - keep and len(buffer) - gone > limit:
            gone += self._length[self._drawn[first + count].serial]
            count += 1
        if not count:
            return
        for entry in self._drawn[first : first + count]:
            del self._length[entry.serial]
            for span in self._spans.pop(entry.serial, ()):
                span.remove()
            self._marks.pop(entry.serial, None)
        del self._drawn[first : first + count]
        self.transcript.drop(count)
        buffer.delete(base, base + gone)
        # What is first now may have lost the blank line above it.
        again = self.transcript.take_changed()
        if again:
            self._write(again)


def _chosen(option: acp.ConfigOption) -> tuple[str, str]:
    """The value that OPTION has, and what the agent calls that value."""
    current = str(option.current)
    return current, next((c.name for c in option.choices if c.value == current), current)
