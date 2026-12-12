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

import difflib
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any

from rig.agent import acp, markup

# What a message begins with, in place of a heading that names who said it.
# It is drawn and is not in the text, so the text of a message is all its
# own (doc/ACP.md 10.2).
DOT = "● "
PLAN = "▍Plan"
QUEUED = "queued"  # what is said of a prompt that waits for the turn to end
THINKING = "Thinking"
NO_APPROVALS = "no approvals"

# The faces of a conversation (doc/ACP.md 17).  The theme `base` defines
# them, so every theme has them.
# The ground of the user's messages: the theme's colours turned round, so
# that what the user said stands apart from what the agent said.
FACE_USER_MESSAGE = "agent-user-message"
# The size of the dot that begins a message, which is smaller than the text.
FACE_DOT = "agent-dot"
FACE_AGENT = "agent-agent"
FACE_THOUGHT = "agent-thought"
FACE_TOOL = "agent-tool"
# What is literal in a conversation, which is otherwise in a font of varying
# widths: a tool's output, and the command or the quoted words of a tool's
# line (doc/ACP.md 10.8).
FACE_LITERAL = "agent-literal"
FACE_ASKING = "agent-asking"
FACE_NOTICE = "agent-notice"
FACE_UNGUARDED = "agent-unguarded"
FACE_HEADER = "dim"
FACE_LINK = "link"

# The name, among the properties of a span, of what a click or <return> on
# it does: `("answer", OPTION)`, `("diff",)`, `("output",)`, `("expand",)`
# or `("collapse",)`.
LINK = "agent_link"

# The plan is one entry, and it is after every other (doc/ACP.md 10.2).
PLAN_SERIAL = 1 << 62

# The key that answers a permission request with the first option of a kind.
ANSWER_KEYS = {"allow_once": "a", "allow_always": "A", "reject_once": "r", "reject_always": "R"}
ASKING = "needs you"  # the status of a tool call that a request waits on
# What is said under a tool call that changed a file under unsaved text.
COLLIDES = "differs from your unsaved text"

# Words in quotes, or in backquotes, in a tool's title.
_QUOTED = re.compile(r'"[^"\n]+"|`[^`\n]+`')

# What begins the line below a turn that ended, which says how long it took.
TOOK_SIGN = "✻"

# The sign of an entry of the plan, by its status.
PLAN_SIGNS = {"completed": "✓", "in_progress": "▸", "pending": "·"}

# A line of a tool's output is cut at this many characters while the output
# is folded, and at the second number when it is open.
PREVIEW_WIDTH = 100
OUTPUT_WIDTH = 1000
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
    `agent`, `thought`, `tool`, `note` or `plan`."""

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
    # The prompts that wait for the turn to end, which are shown after the
    # plan and are a part of its entry: both stay above the input cell.
    queued: tuple[str, ...] = ()
    # A header of a session whose agent does not ask before it acts.
    unguarded: bool = False
    # The files that a tool call changed under a buffer with unsaved text
    # (doc/ACP.md 12.3), as the tool call names them.
    collides: tuple[str, ...] = ()
    # The serial numbers at which a permission was asked for a tool call,
    # and the one at which a turn ended whose last entry this is, or 0.
    # Each is a number of its own, which no entry has.  So what happened to
    # an entry that the user had seen already is still after what the user
    # saw (doc/SUPERVISION.md 4).
    asked: tuple[int, ...] = ()
    ended: int = 0
    # An agent's message whose end may not have arrived yet: it is the last
    # entry, and its turn has not ended.  Its Markdown is drawn as if what is
    # open at its end were closed (doc/ACP.md 10.7).
    streaming: bool = False
    # Where the text of an agent's message was cut into chunks when it was
    # drawn last, so that drawing it again looks only at what arrived since.
    chunks: markup.Chunks | None = field(default=None, compare=False, repr=False)
    # The last entry of a turn that ended: how long the turn took, in
    # seconds, and when it ended, as `time.time` gives it.  A line below
    # the entry says so; it is drawn, and is not in the text.
    took: tuple[float, float] | None = None
    # A tool call whose output the user opened: all of it is shown, and not
    # its first lines (doc/ACP.md 10.2).
    expanded: bool = False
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
        return output_lines(self.content)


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
        self.show_thoughts = False
        self.output_lines = 3
        self.entries: list[Entry] = []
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

    def user(self, text: str) -> Entry:
        """A prompt that was sent."""
        entry = self._add(Entry("user"))
        entry.parts.append(text)
        return entry

    def note(self, text: str, severity: str = "info") -> Entry:
        """A line or more that is neither side's words: why a turn stopped,
        that the agent wants a login, that its process has gone."""
        entry = self._add(Entry("note", severity=severity))
        entry.parts.append(text)
        return entry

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

    def queue(self, prompts: Sequence[str]) -> Entry | None:
        """PROMPTS are the prompts that wait for the turn to end, in the
        order in which they will be sent (doc/ACP.md 9.3).  They are shown
        after everything else, because what the turn still says goes above
        them."""
        if not prompts and self._plan is None:
            return None
        entry = self._foot()
        entry.queued = tuple(prompts)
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

    def _chunk(self, kind: str, content: acp.Content, ident: str | None) -> Entry | None:
        text = words(content)
        if not text:
            return None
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
        entry.parts.append(text)
        entry.streaming = kind == "agent" and entry is self._last()
        self.touch(entry)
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
            entry = self._tools[call.id] = self._add(Entry("tool", ident=call.id))
        # A second `tool_call` with one identifier says everything again.
        entry.title = call.title
        entry.tool_kind = call.kind
        entry.status = call.status
        entry.content = call.content
        entry.locations = call.locations
        self.tool_changes += 1
        self.touch(entry)
        return entry

    def tool_update(self, change: acp.ToolCallUpdate) -> Entry:
        """Change a tool call.  A field that is absent keeps its value.  A
        change to a tool call that was never announced makes its entry, which
        is how a permission request for one is shown."""
        entry = self._tools.get(change.id)
        if entry is None:
            entry = self._tools[change.id] = self._add(Entry("tool", ident=change.id))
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

    def touch(self, entry: Entry) -> None:
        """Count ENTRY as changed.  A writer that has not written all of an
        entry calls this too, so that it is given the entry again."""
        self._changed[entry.serial] = entry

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
        if gone and len(self.entries) > first:
            # What is first now has the header above it, or nothing.
            after = "header" if first else None
            if self.entries[first].after != after:
                self.entries[first].after = after
                self.touch(self.entries[first])
        return gone

    def draw(self, entry: Entry) -> Drawn:
        return draw(
            entry, self.title, show_thoughts=self.show_thoughts, output_lines=self.output_lines
        )

    def outline(self) -> list[tuple[Entry, str, str, int | None]]:
        """The turns, the tool calls and the plan, in order (doc/ACP.md
        10.6): for each its entry, its name, its kind as a symbol has one,
        and the place in this list of the turn that it is part of."""
        found: list[tuple[Entry, str, str, int | None]] = []
        turn: int | None = None
        for entry in self.entries:
            if entry.kind == "user":
                turn = len(found)
                first = next((row for row in entry.text.split("\n") if row.strip()), "")
                found.append((entry, one_line(first)[:80] or "You", "heading", None))
            elif entry.kind == "tool":
                kind = KINDS.get(entry.tool_kind, entry.tool_kind)
                found.append((entry, f"{kind} {one_line(entry.title)}".strip(), "function", turn))
            elif entry.kind == "plan" and entry.plan:
                found.append((entry, "Plan", "section", None))
        return found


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


def output_lines(content: tuple[acp.ToolContent, ...]) -> list[str]:
    """The content of a tool call that is not a change to a file, as lines.
    Blank lines at its start and its end are left out."""
    pieces: list[str] = []
    for item in content:
        if isinstance(item, acp.Diff):
            continue  # shown as its counts, and by `agent.diff`
        if isinstance(item, acp.TerminalOutput):
            pieces.append(f"[terminal {item.terminal_id}]")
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
    """The one line of a tool call: a sign for its status, its kind as a
    word, its title, the counts of its change, and its status as a word."""
    sign, status = STATUSES.get(entry.status, ("●", entry.status))
    if entry.options:
        status = ASKING
    kind = KINDS.get(entry.tool_kind, entry.tool_kind)
    title = one_line(entry.title)
    found = entry.counts
    if found is not None:
        title = f"{title}  +{found[0]} -{found[1]}".strip()
    return f"  {sign} {kind:<6} {title}  {status}" if title else f"  {sign} {kind:<6} {status}"


def _tool(entry: Entry, output_lines: int) -> Drawn:
    """A tool call: its line, the options of the request that waits on it,
    and its output.  Folded, the output is its first lines that are not
    blank, cut short, which a click opens.  Open, it is all of the output,
    up to `OPEN_LINES` lines, and a link that folds it again."""
    gap = "" if entry.after in (None, "tool") else "\n"
    line = tool_line(entry)
    text = [gap, line, "\n"]
    at = len(gap)
    spans: list[tuple[int, int, str]] = []
    links: list[tuple[int, int, Mapping[str, Any]]] = []
    if entry.options:
        # The status is what the user is wanted for, so it stands out.
        status = at + len(line) - len(ASKING)
        spans += [(at, status, FACE_TOOL), (status, at + len(line), FACE_ASKING)]
    else:
        spans.append((at, at + len(line), FACE_TOOL))
    spans += _literal(entry, line, at)
    if entry.locations:
        place = entry.locations[0]
        links.append((at, at + len(line), {"jump": (place.path, place.line or 1)}))
    at += len(line) + 1
    if entry.options:
        # Each option is a link.  The first of each kind also has a key.
        keys = {id(option): key for key, option in option_keys(entry.options).items()}
        text.append("      ")
        at += 6
        choices: list[tuple[str, tuple[str, ...]]] = []
        for option in entry.options:
            key = keys.get(id(option), "")
            label = f"{key} {option.name}" if key.isalpha() else option.name
            choices.append((label, ("answer", option.id)))
        if entry.diff is not None:
            choices.append(("d diff", ("diff",)))
        for index, (label, what) in enumerate(choices):
            if index:
                text.append("   ")
                at += 3
            text.append(label)
            links.append((at, at + len(label), {"face": FACE_LINK, LINK: what}))
            at += len(label)
        text.append("\n")
        at += 1
    for path in entry.collides:
        # The line is a link to a comparison of the buffer with the file.
        label = f"{COLLIDES}: {path}"
        text += ["      ", label, "\n"]
        links.append((at + 6, at + 6 + len(label), {"face": FACE_LINK, LINK: ("unsaved", path)}))
        at += 6 + len(label) + 1
    rows = entry.output
    shown: list[str]
    if entry.expanded:
        shown, width = rows[:OPEN_LINES], OUTPUT_WIDTH
        end = len(shown)
    else:
        # A preview: the first lines that are not blank, each cut short.
        shown, width, end = list[str](), PREVIEW_WIDTH, 0
        for row in rows:
            if len(shown) >= output_lines:
                break
            end += 1
            if row.strip():
                shown.append(row)
        if not shown:
            end = 0
    more = len(rows) - end
    cut = False
    # A click on a line of a folded output opens it; an open one is text,
    # which a press does not change, so that its lines can be selected.
    expand = {LINK: ("expand",)}
    for row in shown:
        if len(row) > width:
            row, cut = row[: width - 1] + "…", True
        row = f"      {row}".rstrip()
        text += [row, "\n"]
        spans += [(at + 6, at + len(row), FACE_TOOL), (at + 6, at + len(row), FACE_LITERAL)]
        if not entry.expanded and len(row) > 6:
            links.append((at + 6, at + len(row), expand))
        at += len(row) + 1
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
        text += ["      ", label, "\n"]
        links.append((at + 6, at + 6 + len(label), {"face": FACE_LINK, LINK: what}))
        at += 6 + len(label) + 1
    return Drawn("".join(text), tuple(spans), tuple(links))


def _literal(entry: Entry, line: str, at: int) -> list[tuple[int, int, str]]:
    """The spans of what is literal in the LINE of the tool call ENTRY,
    which starts at AT: the title of a command that is run, which is the
    command, and in another title the words in quotes."""
    title = one_line(entry.title)
    start = line.find(title, 4) if title else -1
    if start < 0:
        return []
    if entry.tool_kind == "execute":
        return [(at + start, at + start + len(title), FACE_LITERAL)]
    return [
        (at + start + found.start(), at + start + found.end(), FACE_LITERAL)
        for found in _QUOTED.finditer(title)
    ]


def _plan(entry: Entry) -> Drawn:
    """The plan: a heading and one line for each of its entries.  A plan
    with no entries is nothing.  The prompts that are queued are after it,
    each under a heading that says that it waits."""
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
    for prompt in entry.queued:
        gap = "\n" if above else ""
        body = prompt.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        text.append(f"{gap}{body}\n")
        start = at + len(gap)
        marks += _said(body, start, queued=True)
        at += len(text[-1])
        above = True
    return Drawn("".join(text), tuple(spans), marks=tuple(marks))


def _said(body: str, at: int, *, queued: bool = False) -> list[tuple[int, int, Mapping[str, Any]]]:
    """The marks of a message of the user's, BODY, which starts at AT: a dot
    before it, and every line on the ground of `FACE_USER_MESSAGE`, with
    room above its first line and below its last.  A prompt that is QUEUED
    says so after its last line."""
    marks: list[tuple[int, int, Mapping[str, Any]]] = [
        (at, at, {"before_text": DOT, "face": FACE_DOT})
    ]
    starts = [at]
    for index, char in enumerate(body):
        if char == "\n":
            starts.append(at + index + 1)
    last = len(starts) - 1
    for number, start in enumerate(starts):
        # The ground is a box with rounded corners, and the text is inside it.
        row: dict[str, Any] = {"face": FACE_USER_MESSAGE, "indent": 0.6, "indent_right": 0.6}
        if number == 0:
            row["spacing_before"] = 0.35
        if number == last:
            row["spacing_after"] = 0.35
        if last == 0:
            row["corners"] = "all"
        elif number in (0, last):
            row["corners"] = "top" if number == 0 else "bottom"
        marks.append((start, start, {"line": row}))
    if queued:
        end = at + len(body)
        marks.append((end, end, {"after_text": f"  · {QUEUED}", "face": FACE_HEADER}))
    return marks


def draw(entry: Entry, title: str, *, show_thoughts: bool = False, output_lines: int = 3) -> Drawn:
    """ENTRY as text and faces, as `_draw` gives them, and below its last
    line, if a turn ended at it, how long the turn took."""
    drawn = _draw(entry, title, show_thoughts=show_thoughts, output_lines=output_lines)
    if entry.took is None or not drawn.text:
        return drawn
    last = drawn.text.rfind("\n", 0, len(drawn.text) - 1) + 1
    said = turn_took(*entry.took)
    below = {"line": {"below": [{"t": "text", "rows": [[[said, FACE_HEADER]]]}]}}
    return replace(drawn, marks=(*drawn.marks, (last, last, below)))


def turn_took(seconds: float, ended: float) -> str:
    """What is said below a turn that took SECONDS and ended at ENDED."""
    at = datetime.fromtimestamp(ended)
    clock = f"{at.hour % 12 or 12}:{at.minute:02d} {'AM' if at.hour < 12 else 'PM'}"
    return f"{TOOK_SIGN} Worked for {elapsed(seconds)} · done {clock}"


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


def _draw(entry: Entry, title: str, *, show_thoughts: bool = False, output_lines: int = 3) -> Drawn:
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
    if kind == "plan":
        return _plan(entry)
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
        return Drawn(f"{gap}{body}\n", marks=tuple(_said(body, at)))
    # The agent's words are Markdown, drawn as such (doc/ACP.md 10.7), after
    # a dot in the agent's face.
    marks: list[tuple[int, int, Mapping[str, Any]]] = [
        (at, at, {"before_text": DOT, "face": (FACE_AGENT, FACE_DOT)})
    ]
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
