"""What a conversation says, as lines and spans (doc/ACP.md 10.2).

A `Transcript` is the model: the entries of a conversation in order.  An
update of the protocol is applied to it, and it says which entries changed.
`draw` is a pure function from one entry to its text and the faces of that
text.  Nothing here uses the editor, so all of it is tested with no engine.

The session writes the text of each entry into the conversation's buffer and
remembers how long it is, so that an entry that changes is replaced in place
and nothing else is written again.
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import difflib
import hashlib
import re
import shutil
import tempfile
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path, PurePath
from typing import TYPE_CHECKING, Any, NamedTuple

from rig import modes
from rig.agent import acp, markup
from rig.agent.attention import cut
from rig.syntax.highlight import highlight_text

if TYPE_CHECKING:
    from rig.display.resources import Resources

PLAN = "▍Plan"
QUEUED = "queued"  # what is said of a prompt that waits for the turn to end
STEERED = "steered"  # what is said of a prompt that the running turn took in
# The button at the right of a queued prompt's last line, which takes the
# prompt out of the queue and back into the input cell (doc/ACP.md 9.3).
UNQUEUE_TITLE = "Take this prompt out of the queue (C-c C-u)"
# The mark over a queued prompt: its key in the session's queue.
QUEUED_KEY = "queued_key"
THINKING = "Thinking"
NO_APPROVALS = "no approvals"

# The faces of a conversation (doc/ACP.md 17).  The theme `base` defines
# them, so every theme has them.
# The ground of the user's messages: the theme's colours turned round, so
# that what the user said stands apart from what the agent said.
FACE_USER_MESSAGE = "agent-user-message"
# A command of the agent's and a reference to a file or a selection, in what
# the user typed and in the message it became (doc/ACP.md 10.4).
FACE_REFERENCE = "agent-reference"
FACE_AGENT = "agent-agent"
FACE_THOUGHT = "agent-thought"
FACE_TOOL = "agent-tool"
# The tool of a tool call's line, which is what a reader looks for there:
# its verb, or, for a tool of the kind `other`, the tool's own name; and
# each verb of the line of a group (ALG-234).
FACE_TOOL_NAME = "agent-tool-name"
# What is literal in a conversation, which is otherwise in a font of varying
# widths: a tool's output, and the command or the quoted words of a tool's
# line (doc/ACP.md 10.8).
FACE_LITERAL = "agent-literal"
# The ground of the box of a group of tool calls, and the faces of the
# counts of a change.
FACE_BOX = "agent-tool-box"
# A face of every theme, which makes the pointer over text a hand.
FACE_CLICKABLE = "clickable"
FACE_ADDED = "added"
FACE_REMOVED = "error"
FACE_ASKING = "agent-asking"
FACE_NOTICE = "agent-notice"
FACE_UNGUARDED = "agent-unguarded"
FACE_HEADER = "dim"
FACE_LINK = "link"

# The name, among the properties of a span, of what a click or <return> on
# it does: `("answer", OPTION)`, `("diff",)`, `("output",)`, `("expand",)`,
# `("collapse",)`, `("group",)`, `("tool",)`, `("open",)`, or `("file", FILE,
# LINE, COLUMN)` for a file named in an agent's message.
LINK = "agent_link"

# The plan is one entry, and it is after every other (doc/ACP.md 10.2).
PLAN_SERIAL = 1 << 62

# The key that answers a permission request with the first option of a kind.
ANSWER_KEYS = {"allow_once": "a", "allow_always": "A", "reject_once": "r", "reject_always": "R"}
ASKING = "needs you"  # the status of a tool call that a request waits on
# What a question of a form offers when it may be answered in the user's
# own words (doc/ACP.md 26.3).
OWN_WORDS = "Your own words"
# What is said under a tool call that changed a file under unsaved text.
COLLIDES = "differs from your unsaved text"

# Words in quotes, or in backquotes, in a tool's title.
_QUOTED = re.compile(r'"[^"\n]+"|`[^`\n]+`')

# One scale of room, in ems, that every space of a conversation is a step of
# (doc/CONSISTENCY.md stage 4): inside a small thing, between things, apart.
ROOM_SMALL, ROOM, ROOM_LARGE = 0.25, 0.5, 1.0
# The room above the line below a turn that ended.
TOOK_SPACE = ROOM
# The button at the right of that line, which copies the turn's answer.
COPY = "Copy"
COPY_TITLE = "Copy this answer"
# What begins the line below a tool call whose command still runs (doc/ACP.md 32.6).
RUNNING = "Running"
# What begins the line below a turn that ended, which says how long it took.
TOOK_SIGN = "✻"

# A tool call's kind as the verb of one that has finished.  While it runs it
# is the word of `KINDS`.
DONE = {
    "read": "Read",
    "edit": "Edited",
    "delete": "Deleted",
    "move": "Moved",
    "search": "Searched",
    "execute": "Ran",
    "think": "Thought",
    "fetch": "Fetched",
    "switch_mode": "Changed mode",
    "other": "Used",
}
# What a group of tool calls says of its files, and what it counts.
FILE_KINDS = ("read", "edit", "delete", "move")
# The sign before a line that opens and folds, closed and open, as the file
# tree has it (doc/CONSISTENCY.md stage 2).
CLOSED, OPENED = "▸ ", "▾ "
# The most lines of a change that a tool call's details show.
DIFF_LINES = 40
# The row attributes of the box of a group: a ground, with the text inside it.
BOX = {"face": FACE_BOX, "indent": ROOM, "indent_right": ROOM}

# The sign of an entry of the plan, by its status.
PLAN_SIGNS = {"completed": "✓", "in_progress": "▸", "pending": "·"}

# The mode whose highlighting colours a command that a tool call runs, and
# the longest command that is coloured (doc/ACP.md 10.8).
COMMAND_MODE = "shell"
COMMAND_COLOURS = 10_000
# A line of a tool's output is cut at this many characters while the output
# is folded, and at the second number when it is open.
PREVIEW_WIDTH = 100
OUTPUT_WIDTH = 1000
# A tool call's line is cut at this many characters of its title, about two
# lines of a conversation, until it is opened (INTERFACE T6): a long command
# is read whole in the opened line.
TITLE_WIDTH = 160
# What a conversation shows of a file in its place (doc/ACP.md 10.10): a
# picture, by its type, and a PDF.  SVG is not a picture here: it is a
# document, which may hold scripts.
PICTURES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})
PDF = "application/pdf"
# The same, by the ending of a file's name, for a file that a tool read.
SHOWN_ENDINGS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".pdf": PDF,
}
# The largest file that a tool read whose copy the conversation keeps
# (doc/ACP.md 10.10); a larger one is shown from where it is.
KEPT_COPY_LIMIT = 64 * 1024 * 1024


class Shown(NamedTuple):
    """A picture or a PDF that a conversation shows: the resource that holds
    it (ENGINE 4.3), its name, and its kind, `image` or `pdf`."""

    resource: int
    name: str
    kind: str


# An open output shows at most this many lines.  The rest is in a buffer.
OPEN_LINES = 500
# The link at the end of an open output, which folds it again.
SHOW_LESS = "show less"
# What counting a change may cost: the number of pairs of lines, one from
# each text, among the lines that differ.  A comparison takes time in
# proportion to it, about 30 ms at this many (as in `rig/diff.py`), and it
# is made while an entry is drawn.  A change that would cost more has its
# lines counted and not compared.
COUNT_WORK = 500_000

# A tool call's kind as a word.  A kind that is not here is shown as it came.
KINDS = {
    "read": "Read",
    "edit": "Edit",
    "delete": "Delete",
    "move": "Move",
    "search": "Search",
    "execute": "Run",
    "think": "Think",
    "fetch": "Fetch",
    "switch_mode": "Mode",
    "other": "Tool",
}

# A tool call's status as a sign and a word.  The word is always there, so
# that nothing depends on a sign or a colour alone.  `cancelled` is Rig's
# own: the protocol has no such status, and Rig marks a tool call so when
# its turn is cancelled before it finished.
STATUSES = {
    "pending": ("○", "waiting"),
    "in_progress": ("●", "running"),
    "completed": ("●", "done"),
    "failed": ("✗", "failed"),
    "cancelled": ("⊘", "cancelled"),
}
FINISHED = ("completed", "failed", "cancelled")

# What ends a turn, in words (doc/ACP.md 9.3).  `end_turn` is not shown.
STOP_REASONS = {
    "cancelled": "cancelled",
    "refusal": "refused",
    "max_tokens": "out of tokens",
    "max_turn_requests": "too many requests",
}


def stop_reason(reason: str) -> str:
    """The line that says why a turn stopped, or the empty string for a
    turn that ended as a turn does."""
    if reason == "end_turn":
        return ""
    return f"stopped: {STOP_REASONS.get(reason, reason)}"


@dataclass(eq=False)
class Entry:
    """One thing that a conversation shows.  The kind is `header`, `user`,
    `agent`, `thought`, `tool`, `note`, `form` or `plan`."""

    kind: str
    # Its place in the conversation: a later entry has a larger number.
    serial: int = 0
    # What it comes after, which decides whether a blank line is above it.
    # An entry is only ever added at the end, so this never changes.
    after: str | None = None
    # A message's identifier, or a tool call's.
    ident: str | None = None
    # The text of a message, a note or a header, in the pieces that arrived.
    parts: list[str] = field(default_factory=list[str])
    # A note's severity: `info`, `warning` or `error`.
    severity: str = "info"
    # A tool call.
    title: str = ""
    tool_kind: str = "other"
    status: str = "pending"
    content: tuple[acp.ToolContent, ...] = ()
    locations: tuple[acp.Location, ...] = ()
    # The options of the permission request that waits on a tool call.
    options: tuple[acp.PermissionOption, ...] = ()
    # The plan.
    plan: tuple[acp.PlanEntry, ...] = ()
    # A form that the agent asked to be filled in, which keeps its status:
    # `pending` while it is asked, then `completed` or `cancelled`.  The
    # question that is asked now, by its place, and what the user answered
    # to each question so far, by its field's name, as it is shown.
    form: acp.Elicitation | None = None
    at: int = -1
    replies: dict[str, str] = field(default_factory=dict[str, str])
    # The prompts that wait for the turn to end, which are shown after the
    # plan and are a part of its entry: both stay above the input cell.
    queued: tuple[str, ...] = ()
    # The key of each of them in the session's queue, if it has one.
    queued_keys: tuple[int, ...] = ()
    # A header of a session whose agent does not ask before it acts.
    unguarded: bool = False
    # The files that a tool call changed under a buffer with unsaved text
    # (doc/ACP.md 12.3), as the tool call names them.
    collides: tuple[str, ...] = ()
    # What the command of a tool call wrote to its terminal, and how it
    # exited, as the agent sent them in its updates (`codex-acp`).
    terminal: str = ""
    exit_code: int | None = None
    # The serial numbers at which a permission was asked for a tool call,
    # and the one at which a turn ended whose last entry this is, or 0.
    # Each is a number of its own, which no entry has.  So what happened to
    # an entry that the user had seen already is still after what the user
    # saw (doc/SUPERVISION.md 4).
    asked: tuple[int, ...] = ()
    ended: int = 0
    # When a prompt of the user's was sent, as `time.time()`; 0 for one that
    # was not sent from here, such as one replayed from the agent's history.
    sent: float = 0.0
    # The parts of a prompt of the user's that stand for something: a
    # command of the agent's and a token that names a file or a selection,
    # each by where it starts and ends in the text (doc/ACP.md 10.4).
    marked: tuple[tuple[int, int], ...] = ()
    # An agent's message whose end may not have arrived yet: it is the last
    # entry, and its turn has not ended.  Its Markdown is drawn as if what is
    # open at its end were closed (doc/ACP.md 10.7).
    streaming: bool = False
    # Where the text of an agent's message was cut into chunks when it was
    # drawn last, so that drawing it again looks only at what arrived since.
    chunks: markup.Chunks | None = field(default=None, compare=False, repr=False)
    # The files that the names in an agent's message name, by the name as
    # it was written, without its line; None for a name that names no file.
    # Each is looked for once, away from the loop (doc/ACP.md 10.7, M5).
    files: dict[str, str | None] = field(
        default_factory=dict[str, "str | None"], compare=False, repr=False
    )
    # The last entry of a turn that ended: how long the turn took, in
    # seconds, and when it ended, as `time.time` gives it.  A line below
    # the entry says so; it is drawn, and is not in the text.
    took: tuple[float, float] | None = None
    # A tool call whose command still runs in the background (doc/ACP.md
    # 32.6): the command, as one line, and its figures.  A line below the
    # entry says so while it runs; it is drawn, and is not in the text.
    running: tuple[str, str] | None = None
    # A tool call's group (doc/ACP.md 10.9): the tool call that leads it,
    # which is the first of the tool calls that follow one another, and the
    # leader's list of them all.  Whether the leader's group is open, and
    # whether a tool call's details are.
    group: Entry | None = field(default=None, compare=False, repr=False)
    members: list[Entry] = field(default_factory=list["Entry"], compare=False, repr=False)
    group_open: bool = False
    open: bool = False
    # A tool call whose output the user opened: all of it is shown, and not
    # its first lines (doc/ACP.md 10.2).
    expanded: bool = False
    # The pictures and PDFs that a tool call gave or read, or that an
    # agent's message is (doc/ACP.md 10.10).
    shown: tuple[Shown, ...] = ()
    # A message of the user's that a turn took in while it ran (doc/ACP.md 9.3).
    steered: bool = False
    # The counts of the comparison that was counted last, and what it was.
    _counted: tuple[acp.Diff, int, int] | None = None

    @property
    def text(self) -> str:
        if len(self.parts) > 1:
            self.parts[:] = ["".join(self.parts)]
        return self.parts[0] if self.parts else ""

    @property
    def diff(self) -> acp.Diff | None:
        """The change to a file that a tool call carries, if it carries one."""
        return next((item for item in self.content if isinstance(item, acp.Diff)), None)

    @property
    def counts(self) -> tuple[int, int] | None:
        """The lines that the tool call's change adds and removes."""
        found = self.diff
        if found is None:
            return None
        if self._counted is None or self._counted[0] is not found:
            self._counted = (found, *counts(found.old_text or "", found.new_text))
        return self._counted[1:]

    @property
    def output(self) -> list[str]:
        """The other content of a tool call, as lines."""
        return output_lines(self.content, self.terminal, self.exit_code)


@dataclass(frozen=True)
class Drawn:
    """An entry as text.  The text is whole lines.  A span is a start and an
    end in that text and the name of a face.  A link is a start, an end and
    the properties of the span that is put there: `LINK` for what a click
    does, `jump` for a place in a file, and a face if it has one."""

    text: str
    spans: tuple[tuple[int, int, str], ...] = ()
    links: tuple[tuple[int, int, Mapping[str, Any]], ...] = ()
    # How the Markdown of an agent's message is drawn: the properties of
    # spans, as `rig.agent.markup` gives them.
    marks: tuple[tuple[int, int, Mapping[str, Any]], ...] = ()


class Transcript:
    """The entries of one conversation, in order.

    TITLE is what the agent is called, which heads each of its messages.
    `show_thoughts` and `output_lines` are the options `agent_show_thoughts`
    and `agent_tool_output_lines`, which the drawing of an entry follows.
    """

    def __init__(self, title: str) -> None:
        self.title = title
        # The label of the session, which the command that copies an answer
        # names; without one, no answer has the button.
        self.owner = ""
        self.show_thoughts = False
        self.output_lines = 10
        self.entries: list[Entry] = []
        # Where the pictures and PDFs are kept that a frontend is sent
        # (ENGINE 4.3), and the ones that this conversation has put there,
        # by a digest of their bytes or by their file, so that one that is
        # sent again is kept once.  A PDF that is sent as bytes is written
        # to a file in a folder of the conversation's own, which goes with it,
        # and so is a copy of each file that a tool read.
        self.resources: Resources | None = None
        self._kept: dict[str, int] = {}
        self._folder: str | None = None
        self._plan: Entry | None = None
        self._compactions: dict[str, Entry] = {}
        self._changed: dict[int, Entry] = {}  # by serial number
        self._serial = 0
        # The serial number that every entry here comes after: that of the
        # conversation that this one took the place of (`follow`), or 0.
        self.base = 0
        # How many times a tool call was announced or changed.  A change
        # takes no serial number, and may give the tool call a file.
        self.tool_changes = 0
        self._tools: dict[str, Entry] = {}
        self._messages: dict[tuple[str, str], Entry] = {}

    @property
    def serial(self) -> int:
        """The serial number that was given last: that of the newest entry,
        or that of something that has happened to an entry since (`_mark`).
        0 if there is none yet."""
        return self._serial

    @property
    def plan(self) -> tuple[acp.PlanEntry, ...]:
        """The steps of the agent's plan, or none if it has sent no plan."""
        return self._plan.plan if self._plan is not None else ()

    def follow(self, earlier: Transcript) -> None:
        """Number what is added from here on after EARLIER, which this
        takes the place of.  A serial number that was noted of EARLIER, such
        as that of what the user saw last, is then before every entry here."""
        self._serial = self.base = earlier.serial
        self.tool_changes = earlier.tool_changes

    def _mark(self) -> int:
        """A serial number for something that happened to an entry that is
        there already.  No entry has the number."""
        self._serial += 1
        return self._serial

    def end_turn(self, took: tuple[float, float] | None = None) -> Entry | None:
        """A turn has ended: the entry that is the last keeps when, and is
        returned.  None if the conversation has no entry that a turn made.
        TOOK is how long the turn took and when it ended, which is said
        below that entry."""
        entry = self._last()
        if entry is None or entry.kind == "header":
            return None
        entry.ended = self._mark()
        self._settled(entry)
        if took is not None:
            entry.took = took
            self.touch(entry)
        return entry

    def _settled(self, entry: Entry | None) -> None:
        """ENTRY is no longer arriving: its Markdown is drawn as it is.  It
        is drawn again only if that differs from how it was drawn."""
        if entry is not None and entry.streaming:
            entry.streaming = False
            if markup.open_at_end(entry.text):
                self.touch(entry)

    # -- what Rig writes itself --------------------------------------------------------

    def header(self, lines: list[str], *, unguarded: bool = False) -> Entry:
        """The lines at the top, which say what the conversation is with.
        There is one header: a second call replaces its lines.  UNGUARDED
        is for an agent that will not ask before it acts."""
        if self.entries and self.entries[0].kind == "header":
            entry = self.entries[0]
        else:
            entry = Entry("header")  # its serial number is 0: it is before everything
            self.entries.insert(0, entry)
            if len(self.entries) > 1:
                # Whatever was first now has something above it.
                self.entries[1].after = "header"
                self.touch(self.entries[1])
        entry.parts[:] = ["\n".join(lines)]
        entry.unguarded = unguarded
        self.touch(entry)
        return entry

    def user(
        self,
        text: str,
        sent: float | None = None,
        shown: Sequence[Shown] = (),
        marked: Sequence[tuple[int, int]] = (),
        *,
        steered: bool = False,
    ) -> Entry:
        """A prompt that was sent, at SENT, or now.  SHOWN are the pictures
        that were attached to it, drawn in miniature under its words
        (doc/ACP.md AT16).  MARKED are the parts of TEXT that are drawn as
        a command or a reference, as they were in the input cell.  A prompt
        that STEERED a turn, which took it in while it ran, says so
        (doc/ACP.md 9.3)."""
        entry = self._add(Entry("user", shown=tuple(shown), marked=tuple(marked), steered=steered))
        entry.parts.append(text)
        entry.sent = time.time() if sent is None else sent
        return entry

    def note(self, text: str, severity: str = "info") -> Entry:
        """A line or more that is neither side's words: why a turn stopped,
        that the agent wants a login, that its process has gone."""
        entry = self._add(Entry("note", severity=severity))
        entry.parts.append(text)
        return entry

    def form(self, form: acp.Elicitation) -> Entry:
        """The agent asks for FORM to be filled in: its questions are shown
        whole, each with its choices, and later with its answer."""
        entry = self._add(Entry("form", form=form))
        entry.at = 0
        return entry

    def form_asks(self, entry: Entry, at: int, replies: Mapping[str, str]) -> None:
        """The form of ENTRY asks its question AT now, and has REPLIES so far."""
        entry.at = at
        entry.replies = dict(replies)
        self.touch(entry)

    def form_ended(self, entry: Entry, answered: bool) -> None:
        """The form of ENTRY was ANSWERED, or else it was left or taken away."""
        entry.status = "completed" if answered else "cancelled"
        if answered:
            entry.at = -1
        self.touch(entry)

    def cancel_tools(self) -> list[Entry]:
        """Mark the tool calls that have not finished as cancelled, which is
        what becomes of them when their turn is cancelled."""
        found = [entry for entry in self._tools.values() if entry.status not in FINISHED]
        for entry in found:
            entry.status = "cancelled"
            entry.options = ()
            self.touch(entry)
        return found

    def ask(self, call: acp.ToolCallUpdate, options: tuple[acp.PermissionOption, ...]) -> Entry:
        """A permission request waits on the tool call CALL: its OPTIONS are
        drawn under it.  The tool call is shown, if it was not already."""
        entry = self.tool_update(call)
        entry.options = options
        entry.asked = (*entry.asked, self._mark())
        return entry

    def answered(self, entry: Entry) -> None:
        """The request that waited on ENTRY waits no longer."""
        if entry.options:
            entry.options = ()
            self.touch(entry)

    def tool(self, ident: str) -> Entry | None:
        """The entry of the tool call IDENT."""
        return self._tools.get(ident)

    def tools(self) -> list[Entry]:
        """The entries of the tool calls, in the order that they came."""
        return list(self._tools.values())

    def turns(self) -> bool:
        """Whether the conversation shows anything that either side said or did."""
        return any(entry.kind in ("user", "agent", "thought", "tool") for entry in self.entries)

    def touch_all(self) -> None:
        """Count every entry as changed, for when what is drawn of each has
        changed: an option was set."""
        for entry in self.entries:
            self.touch(entry)

    # -- what the agent sends ----------------------------------------------------------

    def apply(self, update: acp.Update, *, loading: bool = False) -> Entry | None:
        """Take one update, and give the entry that it made or changed.  An
        update that this stage shows nothing for gives None.

        The agent's copy of the user's message is passed over unless LOADING,
        because Rig wrote that entry itself when the prompt was sent."""
        if isinstance(update, acp.AgentMessageChunk):
            return self._chunk("agent", update.content, update.message_id)
        if isinstance(update, acp.UserMessageChunk):
            return self._chunk("user", update.content, update.message_id) if loading else None
        if isinstance(update, acp.ToolCall):
            return self._tool_call(update)
        if isinstance(update, acp.ToolCallUpdate):
            return self.tool_update(update)
        if isinstance(update, acp.AgentThoughtChunk):
            return self._chunk("thought", update.content, update.message_id)
        if isinstance(update, acp.Plan):
            return self._planned(update)
        if isinstance(update, acp.Notice):
            said = ": ".join(
                piece for piece in map(one_line, (update.title, update.description or "")) if piece
            )
            return self.note(said, update.severity) if said else None
        if isinstance(update, acp.Compaction):
            return self._compacted(update)
        return None

    def _foot(self) -> Entry:
        """The entry that is the last, whatever is added later: it holds the
        plan and the prompts that are queued."""
        entry = self._plan
        if entry is None:
            entry = self._plan = Entry("plan", serial=PLAN_SERIAL)
            entry.after = self.entries[-1].kind if self.entries else None
            self.entries.append(entry)
        return entry

    def _planned(self, plan: acp.Plan) -> Entry:
        """The plan, whole."""
        entry = self._foot()
        entry.plan = plan.entries
        self.touch(entry)
        return entry

    def queue(self, prompts: Sequence[str], keys: Sequence[int] = ()) -> Entry | None:
        """PROMPTS are the prompts that wait for the turn to end, in the
        order in which they will be sent (doc/ACP.md 9.3).  They are shown
        after everything else, because what the turn still says goes above
        them.  KEYS are their keys in the session's queue: each that has one
        has a button that takes it out of the queue."""
        if not prompts and self._plan is None:
            return None
        entry = self._foot()
        entry.queued = tuple(prompts)
        entry.queued_keys = tuple(keys)
        self.touch(entry)
        return entry

    def _compacted(self, found: acp.Compaction) -> Entry:
        """One line for one compaction, which says how it stands."""
        if found.status == "failed":
            text, severity = f"Context not compacted: {found.error or 'it failed'}", "warning"
        elif found.status == "completed":
            text, severity = "Context compacted", "info"
        else:
            text, severity = "Compacting the context", "info"
        entry = self._compactions.get(found.id)
        if entry is None:
            entry = self._compactions[found.id] = self.note(text, severity)
        else:
            entry.parts[:] = [text]
            entry.severity = severity
            self.touch(entry)
        return entry

    def keep(self, content: acp.Content | acp.ToolContent) -> tuple[int, str] | None:
        """The resource that holds CONTENT and its kind, `image` or `pdf`,
        if it is a picture (PNG, JPEG, GIF or WebP) or a PDF, as an image or
        as a resource's bytes.  None for anything else, or with no
        resources."""
        if isinstance(content, acp.Image):
            data, mime = content.data, content.mime_type.lower()
        elif isinstance(content, acp.Resource) and content.blob is not None:
            data, mime = content.blob, (content.mime_type or "").lower()
        else:
            return None
        if self.resources is None or (mime not in PICTURES and mime != PDF):
            return None
        kind = "pdf" if mime == PDF else "image"
        key = hashlib.sha256(data.encode("ascii", "replace")).hexdigest()
        found = self._kept.get(key)
        if found is None:
            try:
                raw = base64.b64decode(data, validate=True)
            except binascii.Error, ValueError:
                return None
            if kind == "image":
                found = self.resources.image(data=raw, mime=mime)
            else:
                # A PDF is shown from a file (doc/MEDIA.md).
                if self._folder is None:
                    self._folder = tempfile.mkdtemp(prefix="rig-agent-")
                path = Path(self._folder) / f"{key[:16]}.pdf"
                try:
                    path.write_bytes(raw)
                except OSError:
                    return None
                found = self.resources.file(path, "pdf", PDF)
            self._kept[key] = found
        return found, kind

    def keep_file(self, path: str) -> tuple[int, str] | None:
        """The resource of the picture or the PDF at PATH, a file that a
        tool read, and its kind; None if it is neither, or is not there.
        What is shown is a copy of the file as it was when it was read, in
        the conversation's own folder: the agent may change or remove the
        file afterwards, and a frontend loads the picture again each time
        that a window shows it afresh, as after a switch of projects."""
        mime = SHOWN_ENDINGS.get(PurePath(path).suffix.lower())
        source = Path(path)
        if mime is None or self.resources is None or not source.is_file():
            return None
        status = source.stat()
        # The file as it is now: one that was written again is kept again.
        key = f"file:{path}:{status.st_size}:{status.st_mtime_ns}"
        kind = "pdf" if mime == PDF else "image"
        found = self._kept.get(key)
        if found is None:
            shown = self._copy(source, key) if status.st_size <= KEPT_COPY_LIMIT else source
            if kind == "pdf":
                found = self.resources.file(shown, "pdf", PDF)
            else:
                found = self.resources.image(shown)
            self._kept[key] = found
        return found, kind

    def _copy(self, source: Path, key: str) -> Path:
        """A copy of SOURCE in the conversation's folder, or SOURCE itself
        if it cannot be copied."""
        if self._folder is None:
            self._folder = tempfile.mkdtemp(prefix="rig-agent-")
        name = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()[:16]
        copy = Path(self._folder) / f"{name}{source.suffix.lower()}"
        try:
            shutil.copyfile(source, copy)
        except OSError:
            return source
        return copy

    def release(self) -> None:
        """Let go of the pictures and PDFs that this conversation keeps: its
        buffer has gone, or it is drawn again from its start."""
        if self.resources is not None:
            for number in self._kept.values():
                self.resources.forget(number)
        self._kept.clear()
        if self._folder is not None:
            shutil.rmtree(self._folder, ignore_errors=True)
            self._folder = None

    def _shown(self, entry: Entry) -> None:
        """Find what the tool call ENTRY shows: the pictures and PDFs in its
        content, or else the picture or PDF that it read, if it read one."""
        found: list[Shown] = []
        for item in entry.content:
            kept = self.keep(item)
            if kept is not None and all(kept[0] != s.resource for s in found):
                found.append(Shown(kept[0], shown_name(entry, item), kept[1]))
        if not found and entry.tool_kind == "read" and entry.locations:
            path = entry.locations[0].path
            kept = None
            with contextlib.suppress(OSError, ValueError):
                kept = self.keep_file(path)
            if kept is not None:
                found.append(Shown(kept[0], PurePath(path).name, kept[1]))
        entry.shown = tuple(found)

    def _chunk(self, kind: str, content: acp.Content, ident: str | None) -> Entry | None:
        pictured = kind == "agent" or (kind == "user" and isinstance(content, acp.Image))
        kept = self.keep(content) if pictured else None
        if kept is not None and kind == "agent":
            # A picture or a PDF in an agent's message is an entry of its
            # own, after what the message said before it.
            shown = Shown(kept[0], shown_name(None, content), kept[1])
            return self._add(Entry("shown", shown=(shown,)))
        if kept is not None:
            # A picture in a message of the user's, as a conversation that
            # is loaded gives it, is drawn in miniature in that message, as
            # it was when it was sent (doc/ACP.md AT16).
            entry = self._message(kind, ident)
            entry.shown = (*entry.shown, Shown(kept[0], shown_name(None, content), kept[1]))
            self.touch(entry)
            return entry
        text = words(content)
        if not text:
            return None
        entry = self._message(kind, ident)
        entry.parts.append(text)
        entry.streaming = kind == "agent" and entry is self._last()
        self.touch(entry)
        return entry

    def _message(self, kind: str, ident: str | None) -> Entry:
        """The message of KIND that a chunk with the identifier IDENT goes
        in, which is made if there is none."""
        entry: Entry | None = None
        if ident is not None:
            # Chunks with one identifier are one message, wherever they arrive.
            entry = self._messages.get((kind, ident))
        elif (last := self._last()) is not None and last.kind == kind and last.ident is None:
            # A chunk with no identifier goes on with the message before it.
            entry = last
        if entry is None:
            entry = self._add(Entry(kind, ident=ident))
            if ident is not None:
                self._messages[(kind, ident)] = entry
        return entry

    def _last(self) -> Entry | None:
        """The entry that was added last.  The plan is after it, if there is one."""
        entries = self.entries
        if entries and entries[-1] is self._plan:
            return entries[-2] if len(entries) > 1 else None
        return entries[-1] if entries else None

    def _tool_call(self, call: acp.ToolCall) -> Entry:
        entry = self._tools.get(call.id)
        if entry is None:
            entry = self._tools[call.id] = self._join(self._add(Entry("tool", ident=call.id)))
        # A second `tool_call` with one identifier says everything again.
        entry.title = call.title
        entry.tool_kind = call.kind
        entry.status = call.status
        entry.content = call.content
        entry.locations = call.locations
        self._shown(entry)
        entry.terminal = call.terminal_output
        entry.exit_code = call.exit_code
        self.tool_changes += 1
        self.touch(entry)
        return entry

    def tool_update(self, change: acp.ToolCallUpdate) -> Entry:
        """Change a tool call.  A field that is absent keeps its value.  A
        change to a tool call that was never announced makes its entry, which
        is how a permission request for one is shown."""
        entry = self._tools.get(change.id)
        if entry is None:
            entry = self._tools[change.id] = self._join(self._add(Entry("tool", ident=change.id)))
        if change.title is not None:
            entry.title = change.title
        if change.kind is not None:
            entry.tool_kind = change.kind
        if change.status is not None:
            entry.status = change.status
        if change.content is not None:
            entry.content = change.content
        if change.locations is not None:
            entry.locations = change.locations
        if change.content is not None or change.locations is not None or change.kind:
            self._shown(entry)
        # What the command wrote comes in pieces, each after the last.
        entry.terminal += change.terminal_output
        if change.exit_code is not None:
            entry.exit_code = change.exit_code
        self.tool_changes += 1
        self.touch(entry)
        return entry

    # -- what changed ------------------------------------------------------------------

    def _add(self, entry: Entry) -> Entry:
        self._settled(self._last())  # what was last has ended, since this comes after it
        plan = self._plan
        place = len(self.entries) - (1 if plan is not None else 0)
        entry.after = self.entries[place - 1].kind if place else None
        self._serial += 1
        entry.serial = self._serial
        self.entries.insert(place, entry)
        self.touch(entry)
        if plan is not None and plan.after != entry.kind:
            # The plan stays the last, and now has this above it.
            plan.after = entry.kind
            self.touch(plan)
        return entry

    def _join(self, entry: Entry) -> Entry:
        """Put the tool call ENTRY in the group of the tool call before it, or
        make it the leader of a group of its own (doc/ACP.md 10.9)."""
        index = self.entries.index(entry)
        before = self.entries[index - 1] if index else None
        follows = before is not None and before.kind == "tool"
        leader = (before.group or before) if follows and before is not None else entry
        entry.group = leader
        leader.members.append(entry)
        self.touch(entry)
        return entry

    def touch(self, entry: Entry) -> None:
        """Count ENTRY as changed.  A writer that has not written all of an
        entry calls this too, so that it is given the entry again.  A tool
        call's group is drawn from all its tool calls, so all are touched."""
        self._changed[entry.serial] = entry
        if entry.kind == "tool":
            for member in group_of(entry):
                self._changed[member.serial] = member

    def toggle_group(self, entry: Entry) -> None:
        """Open the group of the tool call ENTRY, or close it."""
        leader = entry.group or entry
        leader.group_open = not group_open(leader)
        self.touch(leader)

    def toggle_details(self, entry: Entry) -> None:
        """Show the details of the tool call ENTRY, or hide them."""
        entry.open = not details_open(entry)
        self.touch(entry)

    def take_changed(self) -> list[Entry]:
        """The entries that were made or changed since this was last called,
        in the order in which the conversation has them."""
        changed, self._changed = self._changed, {}
        return [changed[serial] for serial in sorted(changed)]

    def drop(self, count: int) -> list[Entry]:
        """Forget the oldest COUNT entries that are not the header, which is
        what a conversation that has grown too long does.  They are returned."""
        first = 1 if self.entries and self.entries[0].kind == "header" else 0
        gone = [entry for entry in self.entries[first : first + count] if entry.kind != "plan"]
        del self.entries[first : first + len(gone)]
        for entry in gone:
            if entry.kind == "tool" and entry.ident is not None:
                self._tools.pop(entry.ident, None)
            elif entry.ident is not None:
                self._messages.pop((entry.kind, entry.ident), None)
        for ident in [i for i, entry in self._compactions.items() if entry in gone]:
            del self._compactions[ident]
        for entry in gone:
            self._changed.pop(entry.serial, None)
        # A group whose leader has gone is led by the first of it that is left.
        for leader in {id(e.group): e.group for e in gone if e.group in gone}.values():
            assert leader is not None
            left = [member for member in leader.members if member not in gone]
            if left:
                left[0].members, left[0].group_open = left, leader.group_open
                for member in left:
                    member.group = left[0]
                self.touch(left[0])
        if gone and len(self.entries) > first:
            # What is first now has the header above it, or nothing.
            after = "header" if first else None
            if self.entries[first].after != after:
                self.entries[first].after = after
                self.touch(self.entries[first])
        return gone

    def draw(self, entry: Entry) -> Drawn:
        copy: tuple[str, ...] = ()
        # Only an entry that a turn can end at says how long it took.
        if self.owner and (entry.took is not None or entry.kind == "tool"):
            if self.answer(entry.serial):
                copy = ("agent.copy_answer", self.owner, str(entry.serial))
        return draw(
            entry,
            self.title,
            show_thoughts=self.show_thoughts,
            output_lines=self.output_lines,
            copy=copy,
            owner=self.owner,
        )

    def answer(self, serial: int) -> str:
        """What the agent said in the turn that the entry SERIAL is in: its
        messages, as the Markdown that it sent, with a blank line between
        each.  The turn begins at a message of the user's and ends before
        the next one."""
        entries = self.entries
        # From the end, where the entries that are drawn most often are.
        at = next((i for i in range(len(entries) - 1, -1, -1) if entries[i].serial == serial), None)
        if at is None:
            return ""
        start = at
        while start > 0 and entries[start].kind != "user":
            start -= 1
        end = at + 1
        while end < len(entries) and entries[end].kind != "user":
            end += 1
        said = (e.text.strip() for e in entries[start:end] if e.kind == "agent")
        return "\n\n".join(text for text in said if text)

    def outline(self) -> list[tuple[Entry, str, str, int | None]]:
        """The turns, the tool calls and the plan, in order (doc/ACP.md
        10.6): for each its entry, its name, its kind as a symbol has one,
        and the place in this list of the turn that it is part of.

        A turn is the first words of what the user said, and, where two turns
        begin alike, the time at which each was sent.  A tool call is the
        words of its line, its verb said once, and its kind is `tool-` and
        the tool's kind, which a frontend draws as the kind's symbol
        (doc/CONSISTENCY.md stage 5)."""
        found: list[tuple[Entry, str, str, int | None]] = []
        turn: int | None = None

        def first_words(entry: Entry) -> str:
            first = next((row for row in entry.text.split("\n") if row.strip()), "")
            return one_line(first)[:80] or "You"

        alike = Counter(first_words(entry) for entry in self.entries if entry.kind == "user")
        for entry in self.entries:
            if entry.kind == "user":
                turn = len(found)
                name = first_words(entry)
                if alike[name] > 1 and entry.sent:
                    name = f"{name} · {clock(entry.sent)}"
                found.append((entry, name, "heading", None))
            elif entry.kind == "tool":
                said = one_line(f"{_verb(entry)} {_target(entry)}")
                kind = entry.tool_kind if entry.tool_kind in DONE else "other"
                found.append((entry, said, f"tool-{kind}", turn))
            elif entry.kind == "plan" and entry.plan:
                found.append((entry, "Plan", "section", None))
        return found


def shown_name(entry: Entry | None, content: acp.Content | acp.ToolContent) -> str:
    """The name of a picture or a PDF: of the file that it came from, as the
    tool call ENTRY or the content names it, or "image" or "PDF"."""
    uri = getattr(content, "uri", None)
    if isinstance(uri, str) and uri:
        name = PurePath(uri.split("?", 1)[0].rstrip("/")).name
        if name:
            return name
    if entry is not None and entry.locations:
        name = PurePath(entry.locations[0].path).name
        if name:
            return name
    mime = getattr(content, "mime_type", None) or ""
    return "PDF" if mime.lower() == PDF else "image"


def words(content: acp.Content) -> str:
    """One block of content as text, for a message."""
    if isinstance(content, acp.Text):
        return content.text
    if isinstance(content, acp.ResourceLink):
        return f"[{content.title or content.name}]({content.uri})"
    if isinstance(content, acp.Resource):
        return content.text if content.text is not None else f"[{content.uri}]"
    if isinstance(content, acp.Image):
        return "[image]"
    if isinstance(content, acp.Audio):
        return "[audio]"
    return ""


def one_line(text: str) -> str:
    """TEXT with every run of white space, a line break among it, as one space."""
    return " ".join(text.split())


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


def counts(old: str, new: str) -> tuple[int, int]:
    """How many lines NEW adds to OLD, and how many it takes away."""
    a, b = old.splitlines(), new.splitlines()
    # The lines that both begin with and both end with are neither added nor
    # removed, and most of a file is among them.
    start = 0
    while start < len(a) and start < len(b) and a[start] == b[start]:
        start += 1
    end = 0
    while end < len(a) - start and end < len(b) - start and a[-1 - end] == b[-1 - end]:
        end += 1
    a, b = a[start : len(a) - end], b[start : len(b) - end]
    if len(a) * len(b) > COUNT_WORK:
        # Too much to compare: a line counts as kept as often as both have it.
        kept = sum((Counter(a) & Counter(b)).values())
        return len(b) - kept, len(a) - kept
    added = removed = 0
    for what, a1, a2, b1, b2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if what != "equal":
            added += b2 - b1
            removed += a2 - a1
    return added, removed


def output_lines(
    content: tuple[acp.ToolContent, ...], terminal: str = "", exit_code: int | None = None
) -> list[str]:
    """The content of a tool call that is not a change to a file, as lines.
    A terminal is what its command wrote, TERMINAL, and its exit status
    when that is not 0; one that has written nothing yet is not shown.
    Blank lines at its start and its end are left out."""
    pieces: list[str] = []
    for item in content:
        if isinstance(item, acp.Diff):
            continue  # shown as its counts, and by `agent.diff`
        if isinstance(item, acp.TerminalOutput):
            pieces.append(terminal.rstrip("\r\n"))
            if exit_code:
                pieces.append(f"Exit status {exit_code}")
            terminal, exit_code = "", None  # one terminal shows it once
        elif isinstance(item, acp.Image) or (
            isinstance(item, acp.Resource)
            and item.blob is not None
            and (item.mime_type or "").lower() in {*PICTURES, PDF}
        ):
            continue  # drawn in its place
        elif not isinstance(item, acp.Unknown):
            pieces.append(words(item))
    text = "\n".join(piece for piece in pieces if piece)
    rows = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while rows and not rows[-1].strip():
        rows.pop()
    while rows and not rows[0].strip():
        rows.pop(0)
    return rows


def tool_line(entry: Entry) -> str:
    """The words of a tool call: what it did, to what, the counts of its
    change, and its status if it has not finished."""
    words = f"{_verb(entry)} {_target(entry)}".strip()
    found = entry.counts
    if found is not None:
        words += f"  +{found[0]} -{found[1]}"
    status = _status(entry)
    return f"{words}  {status}" if status else words


def _verb(entry: Entry) -> str:
    kind = entry.tool_kind
    found = entry.diff
    if kind == "edit" and found is not None and found.old_text is None:
        return "Created" if entry.status == "completed" else "Create"
    if entry.status == "completed":
        return DONE.get(kind, KINDS.get(kind, kind))
    return KINDS.get(kind, kind)


def _target(entry: Entry) -> str:
    """A tool call's title, without the word for its kind that it may begin with."""
    title = one_line(entry.title)
    kind = entry.tool_kind
    for word in (KINDS.get(kind), DONE.get(kind)):
        if word and title.lower().startswith(word.lower() + " "):
            return title[len(word) + 1 :]
    return title


def _status(entry: Entry) -> str:
    """A tool call's status as a word, or nothing for one that is done."""
    if entry.options:
        return ASKING
    if entry.status == "completed":
        return ""
    return STATUSES.get(entry.status, ("●", entry.status))[1]


def group_of(entry: Entry) -> list[Entry]:
    """The tool calls of ENTRY's group, in order."""
    leader = entry.group or entry
    return leader.members or [entry]


def group_open(entry: Entry) -> bool:
    """Whether ENTRY's group shows its tool calls: the user opened it, or one
    of them waits for the user."""
    leader = entry.group or entry
    return leader.group_open or any(_wants(member) for member in group_of(entry))


def details_open(entry: Entry) -> bool:
    """Whether a tool call's details are shown: the user opened them, or
    they want the user: a request waits on it, or it changed a file under
    unsaved text."""
    return entry.open or _wants(entry)


def _wants(entry: Entry) -> bool:
    return bool(entry.options or entry.collides)


def summary(members: Sequence[Entry]) -> str:
    """What a group of tool calls did, in a few words: "Created, read and
    edited demo.txt, ran 3 commands"."""
    return "".join(text for text, _ in summary_pieces(members))


def summary_pieces(members: Sequence[Entry]) -> list[tuple[str, str | None]]:
    """The words of `summary` as pieces, each verb in the face of a tool's
    name and the rest in the text's."""
    files: dict[str, list[str]] = {}
    counted = {"execute": 0, "search": 0, "fetch": 0, "think": 0, "other": 0}
    for member in members:
        kind = member.tool_kind
        found = member.diff
        path = found.path if found is not None else None
        if path is None and member.locations:
            path = member.locations[0].path
        if path is None and kind in FILE_KINDS:
            path = _target(member)  # a file that is named only in the title
        if kind in FILE_KINDS and path:
            verbs = files.setdefault(PurePath(path).name, [])
            verb = _verb(replace(member, status="completed")).lower()
            if verb not in verbs:
                verbs.append(verb)
        else:
            counted[kind if kind in counted else "other"] += 1
    clauses: list[list[tuple[str, str | None]]] = []
    if len(files) == 1:
        [(name, verbs)] = files.items()
        clauses.append([*_and(verbs), (f" {name}", None)])
    elif files:
        order: list[str] = []
        for verbs in files.values():
            order += [verb for verb in verbs if verb not in order]
        for verb in order:
            names = [name for name, verbs in files.items() if verb in verbs]
            said_of = names[0] if len(names) == 1 else f"{len(names)} files"
            clauses.append([(verb, FACE_TOOL_NAME), (f" {said_of}", None)])
    said = {
        "execute": ("ran", "a command", "{} commands"),
        "search": ("searched", "once", "{} times"),
        "fetch": ("fetched", "a page", "{} pages"),
        "other": ("used", "a tool", "{} tools"),
    }
    for kind, (verb, one, many) in said.items():
        number = counted[kind]
        if number:
            what = one if number == 1 else many.format(number)
            clauses.append([(verb, FACE_TOOL_NAME), (f" {what}", None)])
    if not clauses and counted["think"]:
        clauses.append([("thought", FACE_TOOL_NAME)])
    pieces: list[tuple[str, str | None]] = []
    for clause in clauses:
        if pieces:
            pieces.append((", ", None))
        pieces += clause
    if pieces:
        text, face = pieces[0]
        pieces[0] = (text[:1].upper() + text[1:], face)
    return pieces


def _and(verbs: list[str]) -> list[tuple[str, str | None]]:
    """VERBS joined by commas and "and", each in the face of a tool's name."""
    pieces: list[tuple[str, str | None]] = []
    for at, verb in enumerate(verbs):
        if at and at == len(verbs) - 1:
            pieces.append((", and " if at > 1 else " and ", None))
        elif at:
            pieces.append((", ", None))
        pieces.append((verb, FACE_TOOL_NAME))
    return pieces


def _worst(members: Sequence[Entry]) -> str:
    """The status of a group, as a word: what most wants the user."""
    words = [_status(member) for member in members]
    for word in (ASKING, "running", "waiting", "failed", "cancelled"):
        if word in words:
            return word
    return ""


class _Rows:
    """Text that is built a line at a time, with its spans, links and marks."""

    def __init__(self) -> None:
        self.text: list[str] = []
        self.at = 0
        self.spans: list[tuple[int, int, str]] = []
        self.links: list[tuple[int, int, Mapping[str, Any]]] = []
        self.marks: list[tuple[int, int, Mapping[str, Any]]] = []

    def add(self, text: str) -> None:
        self.text.append(text)
        self.at += len(text)

    def row(
        self,
        pieces: Sequence[tuple[str, str | Sequence[str] | None]],
        *,
        line: Mapping[str, Any] | None = None,
        link: Mapping[str, Any] | None = None,
        sign: str = "",
        plain: bool = False,
    ) -> int:
        """A line of PIECES, each a text and its face or faces.  LINE is the
        row's attributes, LINK what a click on it does, and SIGN is drawn
        before it.  A PLAIN line is not Markdown, and the colours of the
        conversation's mode are not laid under it.  Where it starts is
        returned."""
        start = self.at
        for piece, faces in pieces:
            if piece and faces:
                for face in (faces,) if isinstance(faces, str) else faces:
                    self.spans.append((self.at, self.at + len(piece), face))
            self.add(piece)
        if link is not None and self.at > start:
            # The link is the whole line, and the sign before it, which a
            # click on is at the line's start.
            self.links.append((start, self.at + 1, link))
        if sign:
            # A click on the sign opens what it is before, so the pointer is a hand.
            self.marks.append((start, start, {"before_text": sign, "face": FACE_CLICKABLE}))
        if line is not None:
            self.marks.append((start, start, {"line": dict(line)}))
        if plain and self.at > start:
            self.marks.append((start, self.at, {"plain": True}))
        self.add("\n")
        return start

    def drawn(self) -> Drawn:
        return Drawn("".join(self.text), tuple(self.spans), tuple(self.links), tuple(self.marks))


def _counts(found: tuple[int, int] | None) -> list[tuple[str, str | Sequence[str] | None]]:
    if found is None:
        return []
    added, removed = found
    pieces: list[tuple[str, str | Sequence[str] | None]] = [("  ", None)]
    if added or not removed:
        pieces.append((f"+{added}", FACE_ADDED))
    if removed:
        pieces += [(" " if added else "", None), (f"-{removed}", FACE_REMOVED)]
    return pieces


def _words(entry: Entry, *, whole: bool) -> list[tuple[str, str | Sequence[str] | None]]:
    """The line of a tool call as pieces: its verb, what it worked on, which
    is literal for a command, the counts of its change and its status.
    What it worked on is cut at `TITLE_WIDTH` unless the line is WHOLE.

    The tool is in the face of a tool's name: its verb, or, where the verb
    is only "Used", the tool's own name, which is its title."""
    target = _target(entry)
    if not whole:
        target = cut(target, TITLE_WIDTH)
    named = entry.tool_kind == "other" and bool(target)
    pieces: list[tuple[str, str | Sequence[str] | None]] = [
        (_verb(entry), FACE_TOOL if named else FACE_TOOL_NAME)
    ]
    if target:
        pieces.append((" ", None))
        plain = FACE_TOOL_NAME if named else None
        if entry.tool_kind == "execute":
            pieces += command_pieces(target)
        else:
            # The words in quotes are literal.
            at = 0
            for found in _QUOTED.finditer(target):
                quoted = (FACE_TOOL_NAME, FACE_LITERAL) if named else FACE_LITERAL
                pieces += [(target[at : found.start()], plain), (found.group(), quoted)]
                at = found.end()
            pieces.append((target[at:], plain))
    pieces += _counts(entry.counts)
    status = _status(entry)
    if status:
        pieces += [("  ", None), (status, FACE_ASKING if entry.options else FACE_TOOL)]
    return pieces


def command_pieces(command: str) -> list[tuple[str, str | Sequence[str] | None]]:
    """A command that a tool call runs, as pieces: all of it literal, and in
    the faces of the shell's syntax where the shell's mode gives them
    (doc/ACP.md 10.8).  A command longer than `COMMAND_COLOURS` is not
    coloured."""
    pieces: list[tuple[str, str | Sequence[str] | None]] = []
    mode = modes.lookup(COMMAND_MODE) if len(command) <= COMMAND_COLOURS else None
    at = 0
    if mode is not None:
        for start, end, face in highlight_text(command, mode):
            pieces += [
                (command[at:start], FACE_LITERAL),
                (command[start:end], (FACE_LITERAL, face)),
            ]
            at = end
    pieces.append((command[at:], FACE_LITERAL))
    return [piece for piece in pieces if piece[0]]


def _tool(entry: Entry, output_lines: int) -> Drawn:
    """A tool call, as a part of its group (doc/ACP.md 10.9).

    The first tool call of a group draws a line that says what the group did,
    and a click on it opens the group.  Open, each tool call of the group is
    a line in a box, which a click opens to show its details: the file, the
    change, the output, and the options of a request that waits on it.  A
    tool call of a closed group that does not lead it is drawn as nothing.
    """
    rows = _Rows()
    members = group_of(entry)
    leads = members[0] is entry
    opened = group_open(entry)
    if not leads and not opened:
        return rows.drawn()
    if leads:
        if entry.after not in (None, "tool"):
            rows.add("\n")
        if len(members) == 1:
            pieces = _words(entry, whole=opened)
        else:
            totals = [member.counts for member in members if member.counts is not None]
            found = (sum(a for a, _ in totals), sum(b for _, b in totals)) if totals else None
            # What a click opens is in the text's colour (doc/CONSISTENCY.md stage 2).
            pieces = [*summary_pieces(members), *_counts(found)]
            status = _worst(members)
            if status:
                face = FACE_ASKING if status == ASKING else FACE_TOOL
                pieces += [("  ", None), (status, face)]
        rows.row(pieces, link={LINK: ("group",)}, sign=OPENED if opened else CLOSED, plain=True)
        if not opened:
            # A closed group shows the pictures and PDFs of its tool calls.
            for member in members:
                _show(rows, member.shown)
            return rows.drawn()
    # The box: a line for each tool call, and the details of those that are open.
    before = len(rows.marks)
    if len(members) > 1:
        line: dict[str, Any] = dict(BOX, spacing_before=ROOM_SMALL, spacing_after=ROOM_SMALL)
        if not leads:
            line["rule"] = "top"
        sign = OPENED if details_open(entry) else CLOSED
        rows.row(
            _words(entry, whole=details_open(entry)),
            line=line,
            link={LINK: ("tool",)},
            sign=sign,
            plain=True,
        )
    if len(members) == 1 or details_open(entry):
        _details(entry, rows, output_lines)
    _show(rows, entry.shown, indent="    ", line=BOX)
    # The attributes of the rows as they were stored: the first row of the
    # box and its last have rounded corners and room at their edge.
    box = [mark[2]["line"] for mark in rows.marks[before:] if "line" in mark[2]]
    if box:
        if members[0] is entry:
            box[0]["corners"] = "top"
            box[0]["spacing_before"] = ROOM_SMALL
        if members[-1] is entry:
            box[-1]["corners"] = "all" if box[-1].get("corners") == "top" else "bottom"
            box[-1]["spacing_after"] = ROOM_SMALL
    return rows.drawn()


def _details(entry: Entry, rows: _Rows, output_lines: int) -> None:
    """The details of a tool call, each line in the box: the options of the
    request that waits on it, where it worked, the files it changed under
    unsaved text, its change and its output."""
    indent = "    "
    line = dict(BOX)
    if entry.options:
        # Each option is a link.  The first of each kind also has a key.
        keys = {id(option): key for key, option in option_keys(entry.options).items()}
        choices: list[tuple[str, tuple[str, ...]]] = []
        for option in entry.options:
            key = keys.get(id(option), "")
            label = f"{key} {option.name}" if key.isalpha() else option.name
            choices.append((label, ("answer", option.id)))
        if entry.diff is not None:
            choices.append(("d diff", ("diff",)))
        rows.add(indent)
        start = rows.at - len(indent)
        for index, (label, what) in enumerate(choices):
            if index:
                rows.add("   ")
            rows.links.append((rows.at, rows.at + len(label), {"face": FACE_LINK, LINK: what}))
            rows.add(label)
        rows.marks.append((start, start, {"line": dict(line)}))
        rows.add("\n")
    found = entry.diff
    place = found.path if found is not None else None
    if place is None and entry.locations:
        where = entry.locations[0]
        place = where.path + (f":{where.line}" if where.line else "")
    if place:
        # A click opens the file, so it is in the text's colour (doc/CONSISTENCY.md stage 2).
        start = rows.row([(indent, None), (place, FACE_LITERAL)], line=line)
        rows.links.append(
            (start + len(indent), start + len(indent) + len(place), {LINK: ("open",)})
        )
    for path in entry.collides:
        # The line is a link to a comparison of the buffer with the file.
        label = f"{COLLIDES}: {path}"
        start = rows.row([(indent, None), (label, None)], line=line)
        rows.links.append(
            (
                start + len(indent),
                start + len(indent) + len(label),
                {"face": FACE_LINK, LINK: ("unsaved", path)},
            )
        )
    if found is not None:
        _change(found, rows, indent)
    _output(entry, rows, indent, output_lines)


def _show(
    rows: _Rows,
    shown: Sequence[Shown],
    *,
    indent: str = "",
    line: Mapping[str, Any] | None = None,
) -> None:
    """A row for each picture or PDF: its name between brackets, in whose
    place a frontend draws it (ENGINE 4.3).  One that draws neither shows
    the name.  A click on it, or `RET` on its row, shows it enlarged
    (doc/ACP.md 10.10, I6)."""
    for item in shown:
        label = f"[{item.name}]"
        # The link is the whole row: a click on a picture's right half is a
        # click after it, as on any character.
        link = {LINK: ("picture", item.resource, item.name)}
        start = rows.row([(indent, None), (label, None)], line=line, link=link)
        at = start + len(indent)
        if item.kind == "pdf":
            # A click inside a PDF is its viewer's: a button runs SHOW.
            show = ["media.enlarge", str(item.resource), item.name]
            display: dict[str, Any] = {"pdf": item.resource, "name": item.name, "show": show}
        else:
            display = {"image": item.resource, "alt": item.name}
        rows.marks.append((at, at + len(label), {"display": display}))


def _change(found: acp.Diff, rows: _Rows, indent: str) -> None:
    """The lines that a change adds and removes, with a few around them, and
    the number of each line: of the new text for a line that is kept or
    added, and of the old for one that is removed."""
    a, b = (found.old_text or "").splitlines(), found.new_text.splitlines()
    line = dict(BOX)
    if len(a) * len(b) > COUNT_WORK:
        return  # too much to compare here: `d` compares the files
    shown: list[tuple[int, str, str]] = []  # number, sign, text
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for group in matcher.get_grouped_opcodes(2):
        if shown:
            shown.append((0, "", "…"))
        for what, a1, a2, b1, b2 in group:
            if what == "equal":
                shown += [(b1 + n + 1, " ", b[b1 + n]) for n in range(b2 - b1)]
                continue
            shown += [(a1 + n + 1, "-", a[a1 + n]) for n in range(a2 - a1)]
            shown += [(b1 + n + 1, "+", b[b1 + n]) for n in range(b2 - b1)]
    width = len(str(max((number for number, _, _ in shown), default=0)))
    for number, sign, text in shown[:DIFF_LINES]:
        row = f"{number:>{width}} {sign} " if number else " " * (width + 3)
        text = text if len(text) <= OUTPUT_WIDTH else text[: OUTPUT_WIDTH - 1] + "…"
        face = {"+": "diff-added", "-": "diff-removed"}.get(sign)
        pieces: list[tuple[str, str | Sequence[str] | None]] = [
            (indent, None),
            (row, FACE_TOOL),
            (text, (FACE_LITERAL, face) if face else FACE_LITERAL),
        ]
        rows.row(pieces, line=line)
    more = len(shown) - DIFF_LINES
    if more > 0:
        label = f"… {more} more {'line' if more == 1 else 'lines'}: d compares the files"
        start = rows.row([(indent, None), (label, None)], line=line)
        rows.links.append(
            (
                start + len(indent),
                start + len(indent) + len(label),
                {"face": FACE_LINK, LINK: ("diff",)},
            )
        )


def _output(entry: Entry, rows: _Rows, indent: str, output_lines: int) -> None:
    """A tool call's output.  Folded, it is its first lines that are not
    blank, cut short, which a click opens.  Open, it is all of it, up to
    `OPEN_LINES` lines, and a link that folds it again."""
    every = entry.output
    line = dict(BOX)
    shown: list[str]
    if entry.expanded:
        shown, width = every[:OPEN_LINES], OUTPUT_WIDTH
        end = len(shown)
    else:
        shown, width, end = list[str](), PREVIEW_WIDTH, 0
        for row in every:
            if len(shown) >= output_lines:
                break
            end += 1
            if row.strip():
                shown.append(row)
        if not shown:
            end = 0
    more = len(every) - end
    cut = False
    # A click on a line of a folded output opens it; an open one is text,
    # which a press does not change, so that its lines can be selected.
    expand = {LINK: ("expand",)}
    signed: int | None = None  # where the first line that is not blank starts
    for row in shown:
        if len(row) > width:
            row, cut = row[: width - 1] + "…", True
        row = row.rstrip()
        if not row:
            rows.row([], line=line)  # a blank line is blank
            continue
        start = rows.row([(indent, None), (row, (FACE_TOOL, FACE_LITERAL))], line=line)
        if signed is None:
            signed = start
        if not entry.expanded:
            rows.links.append((start + len(indent), start + len(indent) + len(row), expand))
    if signed is not None and (entry.expanded or more or cut):
        # Output that opens and folds has the sign of a line that does, over
        # the end of its first line's indent, and a click on it opens or folds.
        at = signed + len(indent) - len(CLOSED)
        sign = OPENED if entry.expanded else CLOSED
        what = {LINK: ("collapse",) if entry.expanded else ("expand",)}
        rows.marks.append(
            (
                at,
                signed + len(indent),
                {"invisible": True, "before_text": sign, "face": FACE_CLICKABLE},
            )
        )
        rows.links.append((at, signed + len(indent), what))
    labels: list[tuple[str, tuple[str, ...]]] = []
    word = "line" if more == 1 else "lines"
    if entry.expanded:
        if more:
            labels.append((f"… {more} more {word}, in a buffer", ("output",)))
        labels.append((SHOW_LESS, ("collapse",)))
    elif more:
        labels.append((f"… {more} more {word}" if shown else f"… {more} {word}", ("expand",)))
    elif cut:
        labels.append(("… show all", ("expand",)))
    for label, what in labels:
        start = rows.row([(indent, None), (label, None)], line=line)
        rows.links.append(
            (start + len(indent), start + len(indent) + len(label), {"face": FACE_LINK, LINK: what})
        )


def _plan(entry: Entry, owner: str = "") -> Drawn:
    """The plan: a heading and one line for each of its entries.  A plan
    with no entries is nothing.  The prompts that are queued are after it,
    each of which says that it waits.  Of the conversation OWNER, each that
    has a key has a button that runs `agent.unqueue` on it."""
    text: list[str] = []
    spans: list[tuple[int, int, str]] = []
    at = 0
    above = entry.after is not None
    if entry.plan:
        gap = "\n" if above else ""
        rows = [
            f"  {PLAN_SIGNS.get(item.status, '·')} {one_line(item.content)}" for item in entry.plan
        ]
        text.append(f"{gap}{PLAN}\n" + "".join(f"{row}\n" for row in rows))
        spans.append((len(gap), len(gap) + len(PLAN), FACE_AGENT))
        at += len(text[-1])
        above = True
    marks: list[tuple[int, int, Mapping[str, Any]]] = []
    for index, prompt in enumerate(entry.queued):
        gap = "\n" if above else ""
        body = prompt.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        text.append(f"{gap}{body}\n")
        start = at + len(gap)
        key = entry.queued_keys[index] if index < len(entry.queued_keys) else None
        button: dict[str, Any] | None = None
        if key is not None:
            # From its first character to its last line's end: where the
            # cursor is on it (doc/ACP.md 9.3).
            marks.append((start, start + len(body) + 1, {QUEUED_KEY: key}))
            if owner:
                command = ["agent.unqueue", owner, str(key)]
                button = {"command": command, "title": UNQUEUE_TITLE, "icon": "stop"}
        marks += _said(body, start, tag=QUEUED, button=button)
        at += len(text[-1])
        above = True
    return Drawn("".join(text), tuple(spans), marks=tuple(marks))


def _form(entry: Entry) -> Drawn:
    """A form that the agent asked to be filled in (doc/ACP.md 26.3): its
    message, unless that is the text of its one question, and then each
    question, numbered if there are several, under its title.  The question
    that is asked now says that it needs the user, and one that was asked
    when the form was left says so.  Each choice has what the agent says of
    it after it.  What the user answered is under the question, on the
    ground of the user's words."""
    form = entry.form
    rows = _Rows()
    if form is None:
        return rows.drawn()
    if entry.after is not None:
        rows.add("\n")
    asked = acp.questions(form)
    message = form.message.strip()
    if message and not (len(asked) == 1 and asked[0].text == form.message):
        rows.add(f"{message}\n\n")
    for index, question in enumerate(asked):
        if index:
            rows.add("\n")
        field_ = question.field
        pieces: list[tuple[str, str | Sequence[str] | None]] = []
        if len(asked) > 1:
            pieces += [(f"{index + 1} of {len(asked)}", FACE_HEADER), ("  ", None)]
        pieces.append((one_line(field_.title or field_.name), FACE_AGENT))
        if index == entry.at:
            if entry.status == "pending":
                pieces += [("  ", None), (ASKING, FACE_ASKING)]
            elif entry.status == "cancelled":
                pieces += [("  ", None), (STATUSES["cancelled"][1], FACE_TOOL)]
        rows.row(pieces)
        text = question.text.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        if text:
            rows.add(f"{text}\n")
        for choice in field_.choices:
            said: list[tuple[str, str | Sequence[str] | None]] = [(f"  · {choice.name}", None)]
            if choice.description:
                said += [("  ", None), (one_line(choice.description), FACE_HEADER)]
            rows.row(said)
        if question.other is not None:
            rows.row([(f"  · {OWN_WORDS}", FACE_HEADER)])
        reply = entry.replies.get(field_.name, "")
        if reply:
            rows.marks += _said(reply, rows.at)
            rows.add(f"{reply}\n")
    return rows.drawn()


def _user(entry: Entry, body: str, gap: str) -> Drawn:
    """A message of the user's, and under its words, on its ground, a
    miniature of each picture that was attached to it.  Each is its name
    between brackets, in whose place a frontend draws the picture small;
    one that draws none shows the name.  A click on one, or `RET` on it,
    shows it enlarged (doc/ACP.md AT16, I6)."""
    text = body
    links: list[tuple[int, int, Mapping[str, Any]]] = []
    pictures: list[tuple[int, int, Mapping[str, Any]]] = []
    if entry.shown:
        text = f"{body}\n" if body else ""
        for index, item in enumerate(entry.shown):
            if index:
                text += " "
            label = f"[{item.name}]"
            at = len(gap) + len(text)
            text += label
            display = {"image": item.resource, "alt": item.name, "miniature": True}
            pictures.append((at, at + len(label), {"display": display}))
            # A click on a picture's right half is a click after it, on the
            # space or the line's end, which the link takes in too.
            links.append((at, at + len(label) + 1, {LINK: ("picture", item.resource, item.name)}))
    marks = [
        *_said(text, len(gap), tag=STEERED if entry.steered else None),
        *pictures,
        *_references(entry, body, len(gap)),
    ]
    return Drawn(f"{gap}{text}\n", links=tuple(links), marks=tuple(marks))


def _references(entry: Entry, body: str, at: int) -> list[tuple[int, int, Mapping[str, Any]]]:
    """The marks of the commands and the references of ENTRY, a prompt of
    the user's, whose BODY starts at AT.  They are drawn after the message's
    ground, so that their own is on top of it (doc/ACP.md 10.4)."""
    raw = entry.text
    if "\r" in raw:
        return []  # not typed in the cell, whose lines all end the same
    lead = len(raw) - len(raw.lstrip("\n"))  # the lines that BODY does not have
    marks: list[tuple[int, int, Mapping[str, Any]]] = []
    for start, end in entry.marked:
        start, end = max(start - lead, 0), min(end - lead, len(body))
        if start < end:
            marks.append((at + start, at + end, {"face": FACE_REFERENCE}))
    return marks


def _said(
    body: str, at: int, *, tag: str | None = None, button: Mapping[str, Any] | None = None
) -> list[tuple[int, int, Mapping[str, Any]]]:
    """The marks of a message of the user's, BODY, which starts at AT:
    every line on the ground of `FACE_USER_MESSAGE`, with room above its
    first line and below its last.  No dot begins it: the ground sets it
    apart, which the owner decided on 2026-12-12 (doc/ACP.md 10.8).  TAG
    is said after its last line: that the prompt is queued, or that it
    steered a turn.  BUTTON is drawn at the right of its last line, inside
    the ground (ENGINE 4.3)."""
    marks: list[tuple[int, int, Mapping[str, Any]]] = []
    starts = [at]
    for index, char in enumerate(body):
        if char == "\n":
            starts.append(at + index + 1)
    last = len(starts) - 1
    for number, start in enumerate(starts):
        # The ground is a box with rounded corners, and the text is inside it.
        # `fit`: the ground is as wide as the message's longest line, not the
        # column (asked for on 2026-12-12).
        row: dict[str, Any] = {
            "face": FACE_USER_MESSAGE,
            "indent": ROOM,
            "indent_right": ROOM,
            "fit": True,
        }
        if number == 0:
            row["spacing_before"] = ROOM_SMALL
        if number == last:
            row["spacing_after"] = ROOM_SMALL
            if button is not None:
                row["button"] = dict(button)
        if last == 0:
            row["corners"] = "all"
        elif number in (0, last):
            row["corners"] = "top" if number == 0 else "bottom"
        marks.append((start, start, {"line": row}))
    if tag:
        end = at + len(body)
        marks.append((end, end, {"after_text": f"  · {tag}", "face": FACE_HEADER}))
    return marks


def draw(
    entry: Entry,
    title: str,
    *,
    show_thoughts: bool = False,
    output_lines: int = 10,
    copy: Sequence[str] = (),
    owner: str = "",
) -> Drawn:
    """ENTRY as text and faces, as `_draw` gives them, and below its last
    line, if a turn ended at it, how long the turn took.  COPY is the
    command, with its arguments, that copies the turn's answer: it is a
    button at the right of that line.  OWNER is the label of the
    conversation, which the buttons of its queued prompts name."""
    drawn = _draw(entry, title, show_thoughts=show_thoughts, output_lines=output_lines, owner=owner)
    if not drawn.text:
        return drawn
    took = entry.took
    closed = entry.kind == "tool" and entry.group in (None, entry) and not group_open(entry)
    if closed and took is None:
        # A closed group: a turn that ended at one of its tool calls is
        # said below the group's line.
        took = next((m.took for m in reversed(group_of(entry)) if m.took), None)
    rows = running_rows(entry, closed)
    if took is not None:
        row: list[list[Any]] = [[turn_took(*took), FACE_HEADER]]
        if copy:
            action = {"command": list(copy), "title": COPY_TITLE, "icon": "copy"}
            row.append([COPY, FACE_HEADER, action])
        rows.append(row)
    if not rows:
        return drawn
    last = drawn.text.rfind("\n", 0, len(drawn.text) - 1) + 1
    # A little room between the answer and the lines below it.
    below = {"line": {"below": [{"t": "text", "rows": rows, "space": TOOK_SPACE}]}}
    return replace(drawn, marks=(*drawn.marks, (last, last, below)))


def running_rows(entry: Entry, closed: bool) -> list[list[list[Any]]]:
    """The lines below a tool call whose command still runs in the
    background (doc/ACP.md 32.6): "Running · CPU 140% · …".  Below the line
    of a CLOSED group, one for each of its tool calls, which names its
    command: "Running npm test · CPU 140% · …"."""
    if entry.kind != "tool":
        return []
    if closed and len(group_of(entry)) > 1:
        return [
            [[f"{RUNNING} {m.running[0]} · {m.running[1]}", FACE_HEADER]]
            for m in group_of(entry)
            if m.running is not None
        ]
    if entry.running is None:
        return []
    return [[[f"{RUNNING} · {entry.running[1]}", FACE_HEADER]]]


def clock(when: float) -> str:
    """The time of day of WHEN, as a conversation says it: "8:10 PM"."""
    at = datetime.fromtimestamp(when)
    return f"{at.hour % 12 or 12}:{at.minute:02d} {'AM' if at.hour < 12 else 'PM'}"


def turn_took(seconds: float, ended: float) -> str:
    """What is said below a turn that took SECONDS and ended at ENDED."""
    return f"{TOOK_SIGN} Worked for {elapsed(seconds)} · done {clock(ended)}"


def elapsed(seconds: float) -> str:
    """SECONDS as a person says it: 4s, 1m 5s, 2h 3m."""
    whole = max(0, round(seconds))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes}m"
    if minutes:
        return f"{minutes}m {secs}s"
    return f"{secs}s"


def _draw(
    entry: Entry,
    title: str,
    *,
    show_thoughts: bool = False,
    output_lines: int = 10,
    owner: str = "",
) -> Drawn:
    """ENTRY as text and faces.  TITLE is what the agent is called.
    SHOW_THOUGHTS shows the agent's reasoning and not one line for it, and
    OUTPUT_LINES is how many lines of a tool's output are shown.

    The text depends on the entry and on the kind of the entry before it,
    and on nothing else, so an entry that has not changed need not be drawn
    again.  A message has a blank line above it.  Tool calls that follow one
    another have none between them.
    """
    kind = entry.kind
    if kind == "tool":
        return _tool(entry, output_lines)
    if kind == "form":
        return _form(entry)
    if kind == "plan":
        return _plan(entry, owner)
    if kind == "shown":
        rows = _Rows()
        if entry.after is not None:
            rows.add("\n")
        _show(rows, entry.shown)
        return rows.drawn()
    gap = "" if entry.after is None else "\n"
    body = entry.text
    if "\r" in body:
        # A buffer makes every line end the same.  It is done here, so that
        # the text is as long in the buffer as it is here.
        body = body.replace("\r\n", "\n").replace("\r", "\n")
    body = body.strip("\n")
    if kind == "header":
        first = body.split("\n", 1)[0]
        if entry.unguarded:
            # The line that names the mode says that nothing will be asked.
            rest = ((len(first), len(body), FACE_HEADER),) if len(body) > len(first) else ()
            return Drawn(f"{body}\n", ((0, len(first), FACE_UNGUARDED), *rest))
        return Drawn(f"{body}\n", ((0, len(body), FACE_HEADER),))
    if kind == "note":
        return Drawn(f"{gap}{body}\n", ((len(gap), len(gap) + len(body), FACE_NOTICE),))
    if kind == "thought":
        # Folded to one line unless the user wants to read the reasoning.
        shown = f"{THINKING}\n{body}" if show_thoughts and body else THINKING
        return Drawn(f"{gap}{shown}\n", ((len(gap), len(gap) + len(shown), FACE_THOUGHT),))
    at = len(gap)
    if kind == "user":
        return _user(entry, body, gap)
    # The agent's words are Markdown, drawn as such (doc/ACP.md 10.7), with
    # no dot before them, as the user's have none.
    marks: list[tuple[int, int, Mapping[str, Any]]] = []
    if body:
        if entry.chunks is None:
            entry.chunks = markup.Chunks()
        found = markup.marks(body, streaming=entry.streaming, chunks=entry.chunks)
        marks += ((at + a, at + b, props) for a, b, props in found)
    return Drawn(f"{gap}{body}\n", marks=tuple(marks))


def difference(old: str, new: str) -> tuple[int, int, str]:
    """Where OLD differs from NEW: the start and the end of the part of OLD
    to replace, and what replaces it.  The part is as short as leaving the
    common start and the common end alone makes it, so that text which
    arrives at the end of a long message is written as an addition.

    The comparison is of slices, which is fast for a text of megabytes."""
    if old == new:
        return len(old), len(old), ""
    low, high = 0, min(len(old), len(new))
    while low < high:  # the longest common start
        middle = (low + high + 1) // 2
        if old.startswith(new[low:middle], low):
            low = middle
        else:
            high = middle - 1
    start = low
    low, high = 0, min(len(old), len(new)) - start
    while low < high:  # the longest common end, of what is left
        middle = (low + high + 1) // 2
        if old[len(old) - middle : len(old) - low] == new[len(new) - middle : len(new) - low]:
            low = middle
        else:
            high = middle - 1
    return start, len(old) - low, new[start : len(new) - low]
