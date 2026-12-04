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

from dataclasses import dataclass, field

from rig.agent import acp

USER = "▍You"
BAR = "▍"

# The faces, which are ones that every theme has.  Stage 3 gives a
# conversation faces of its own (doc/ACP.md 17).
FACE_USER = "keyword"
FACE_AGENT = "heading"
FACE_TOOL = "dim"
FACE_NOTICE = "warning"
FACE_HEADER = "dim"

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
    `agent`, `tool` or `note`."""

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

    @property
    def text(self) -> str:
        if len(self.parts) > 1:
            self.parts[:] = ["".join(self.parts)]
        return self.parts[0] if self.parts else ""


@dataclass(frozen=True)
class Drawn:
    """An entry as text.  The text is whole lines.  A span is a start and an
    end in that text and the name of a face."""

    text: str
    spans: tuple[tuple[int, int, str], ...] = ()


class Transcript:
    """The entries of one conversation, in order.

    TITLE is what the agent is called, which heads each of its messages.
    """

    def __init__(self, title: str) -> None:
        self.title = title
        self.entries: list[Entry] = []
        self._changed: dict[int, Entry] = {}  # by serial number
        self._serial = 0
        self._tools: dict[str, Entry] = {}
        self._messages: dict[tuple[str, str], Entry] = {}

    # -- what Rig writes itself --------------------------------------------------------

    def header(self, lines: list[str]) -> Entry:
        """The lines at the top, which say what the conversation is with.
        There is one header: a second call replaces its lines."""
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
            self.touch(entry)
        return found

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
        return None

    def _chunk(self, kind: str, content: acp.Content, ident: str | None) -> Entry | None:
        text = words(content)
        if not text:
            return None
        entry: Entry | None = None
        if ident is not None:
            # Chunks with one identifier are one message, wherever they arrive.
            entry = self._messages.get((kind, ident))
        elif self.entries and self.entries[-1].kind == kind and self.entries[-1].ident is None:
            # A chunk with no identifier goes on with the message before it.
            entry = self.entries[-1]
        if entry is None:
            entry = self._add(Entry(kind, ident=ident))
            if ident is not None:
                self._messages[(kind, ident)] = entry
        entry.parts.append(text)
        self.touch(entry)
        return entry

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
        self.touch(entry)
        return entry

    # -- what changed ------------------------------------------------------------------

    def _add(self, entry: Entry) -> Entry:
        entry.after = self.entries[-1].kind if self.entries else None
        self._serial += 1
        entry.serial = self._serial
        self.entries.append(entry)
        self.touch(entry)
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
        gone = self.entries[first : first + count]
        del self.entries[first : first + count]
        for entry in gone:
            if entry.kind == "tool" and entry.ident is not None:
                self._tools.pop(entry.ident, None)
            elif entry.ident is not None:
                self._messages.pop((entry.kind, entry.ident), None)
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
        return draw(entry, self.title)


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


def tool_line(entry: Entry) -> str:
    """The one line of a tool call: a sign for its status, its kind as a
    word, its title, and its status as a word."""
    sign, status = STATUSES.get(entry.status, ("●", entry.status))
    kind = KINDS.get(entry.tool_kind, entry.tool_kind)
    title = one_line(entry.title)
    return f"  {sign} {kind:<6} {title}  {status}" if title else f"  {sign} {kind:<6} {status}"


def draw(entry: Entry, title: str) -> Drawn:
    """ENTRY as text and faces.  TITLE is what the agent is called.

    The text depends on the entry and on the kind of the entry before it,
    and on nothing else, so an entry that has not changed need not be drawn
    again.  A message has a blank line above it.  Tool calls that follow one
    another have none between them.
    """
    kind = entry.kind
    if kind == "tool":
        gap = "" if entry.after in (None, "tool") else "\n"
        line = tool_line(entry)
        return Drawn(f"{gap}{line}\n", ((len(gap), len(gap) + len(line), FACE_TOOL),))
    gap = "" if entry.after is None else "\n"
    body = entry.text
    if "\r" in body:
        # A buffer makes every line end the same.  It is done here, so that
        # the text is as long in the buffer as it is here.
        body = body.replace("\r\n", "\n").replace("\r", "\n")
    body = body.strip("\n")
    if kind == "header":
        return Drawn(f"{body}\n", ((0, len(body), FACE_HEADER),))
    if kind == "note":
        return Drawn(f"{gap}{body}\n", ((len(gap), len(gap) + len(body), FACE_NOTICE),))
    heading, face = (USER, FACE_USER) if kind == "user" else (f"{BAR}{title}", FACE_AGENT)
    span = (len(gap), len(gap) + len(heading), face)
    return Drawn(f"{gap}{heading}\n{body}\n" if body else f"{gap}{heading}\n", (span,))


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
