"""Standard commands for snippets (doc/TYPING.md 3): expanding one, and
going through its stops.

A snippet that is being filled in is a session.  It belongs to one view and
holds markers for each copy of each stop.  While a view has a session, its
buffer has the minor mode `snippet`, whose keymap takes TAB.
"""

from __future__ import annotations

import datetime
import weakref
from typing import Annotated, Any, ClassVar

from rig import snippets
from rig.commands import Ask, command
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import post_command
from rig.keymap import Keymap
from rig.modes import Mode
from rig.options import Option
from rig.selection import Selection
from rig.snippets import Snippet
from rig.snippets.body import Rendered, render
from rig.text.buffer import Buffer, after_save
from rig.text.marker import Marker

Option(
    "tab_expands_snippets",
    bool,
    True,
    "TAB expands the trigger of a snippet that is before the cursor.",
    project=True,
    group="Editor",
)
Option(
    "auto_snippets",
    bool,
    True,
    "A snippet that is marked automatic expands as soon as its trigger has been typed.",
    project=True,
    group="Editor",
)


class SnippetMode(Mode):
    """On while a snippet is being filled in: TAB goes to its next stop."""

    name = "snippet"
    minor = True
    interactive = False
    keymap: ClassVar[Keymap | None] = Keymap("snippet")


assert SnippetMode.keymap is not None
SnippetMode.keymap.bind("<tab>", "snippet.next_stop")
SnippetMode.keymap.bind("S-<tab>", "snippet.previous_stop")
SnippetMode.keymap.bind("<escape>", "snippet.leave")


class _Copy:
    """One copy of a stop, in a buffer."""

    def __init__(
        self,
        number: int,
        start: Marker,
        end: Marker,
        parent: _Copy | None,
        text: str,
        choices: tuple[str, ...],
    ) -> None:
        self.number = number
        self.start = start
        self.end = end
        self.parent = parent
        self.text = text  # what the copy held when the snippet was put in
        self.choices = choices
        self.dropped = False

    def drop(self) -> None:
        self.dropped = True
        self.start.detach()
        self.end.detach()


class Session:
    """A snippet that is being filled in, in one view."""

    def __init__(self, view: Any, at: int, rendered: Rendered) -> None:
        buffer: Buffer = view.buffer
        self.view = view
        self.buffer = buffer
        # The whole body.  Text typed at either edge of it is inside it.
        self.start = buffer.marker(at)
        self.end = buffer.marker(at + len(rendered.text), advance=True)
        # The undo step that put the body in.  Once that has been undone
        # the body is not in the text, whatever is where it was.
        self.step = buffer.undo.current
        self.copies: list[_Copy] = []
        for place in rendered.places:
            self.copies.append(
                _Copy(
                    place.number,
                    buffer.marker(at + place.start),
                    buffer.marker(at + place.end, advance=True),
                    self.copies[place.parent] if place.parent is not None else None,
                    rendered.text[place.start : place.end],
                    place.choices,
                )
            )
        self.order = rendered.numbers()
        self.current: int | None = None

    def live(self, number: int) -> list[_Copy]:
        return [c for c in self.copies if c.number == number and not c.dropped]

    def numbers(self) -> list[int]:
        """The stops that can still be visited, in order.  The last is 0."""
        return [n for n in self.order if n == 0 or self.live(n)]

    def settle(self) -> None:
        """A stop inside the default text of another is no longer in the
        buffer once that text has been changed: drop it."""
        if self.current is None:
            return
        buffer = self.buffer
        changed = [c for c in self.live(self.current) if buffer[c.start.pos : c.end.pos] != c.text]
        for copy in self.copies:
            parent = copy.parent
            while parent is not None and not copy.dropped:
                if parent in changed:
                    copy.drop()
                parent = parent.parent

    def flags(self) -> None:
        """Say which way each marker goes when text is inserted exactly at
        it (TYPING 3.4).  A copy of the stop that is being filled in takes in
        what is typed at either of its edges, and so does a copy that it is
        inside.  A copy that begins where one of those ends moves along.
        Every other copy stays as it is."""
        active = self.live(self.current) if self.current is not None else []
        around: list[_Copy] = []
        for copy in active:
            parent = copy.parent
            while parent is not None:
                around.append(parent)
                parent = parent.parent
        place = {id(copy): index for index, copy in enumerate(self.copies)}
        for copy in self.copies:
            if copy.dropped:
                continue
            if copy in active or copy in around:
                copy.start.advance, copy.end.advance = False, True
                continue
            pushed = any(
                place[id(a)] < place[id(copy)] and a.end.pos == copy.start.pos for a in active
            )
            copy.start.advance = copy.end.advance = pushed

    def contains(self, start: int, end: int) -> bool:
        return self.start.pos <= start and end <= self.end.pos

    def undone(self) -> bool:
        """Whether the change that put the body in has been undone."""
        node = self.buffer.undo.current
        while node is not None and node.seq > self.step.seq:
            node = node.parent
        return node is not self.step

    def close(self) -> None:
        self.start.detach()
        self.end.detach()
        for copy in self.copies:
            if not copy.dropped:
                copy.drop()


# The sessions of each view that has any, the innermost last.  Evaluating
# this module again must not lose them.
_sessions: weakref.WeakKeyDictionary[Any, list[Session]] = (
    globals().get("_sessions") or weakref.WeakKeyDictionary()
)


def session_of(view: Any) -> Session | None:
    """The snippet that is being filled in in VIEW, if one is."""
    stack = _sessions.get(view)
    return stack[-1] if stack else None


def _mode_off(buffer: Buffer) -> None:
    if not any(s.buffer is buffer for stack in _sessions.values() for s in stack):
        buffer.disable_minor(SnippetMode)


def _pop(view: Any) -> None:
    stack = _sessions.get(view)
    if not stack:
        _sessions.pop(view, None)
        return
    session = stack.pop()
    session.close()
    if not stack:
        _sessions.pop(view, None)
    _mode_off(session.buffer)


def leave(view: Any) -> None:
    """End every snippet that is being filled in in VIEW.  The text stays."""
    while view in _sessions:
        _pop(view)


def _goto(session: Session, number: int) -> None:
    view = session.view
    session.settle()
    copies = session.live(number)
    if number == 0:
        # The final stop: the cursor is left there, and the snippet is done.
        ranges = [(c.start.pos, c.end.pos) for c in copies[:1]] or [
            (session.end.pos, session.end.pos)
        ]
        _pop(view)
        view.selections.set(ranges)
        view.selections.extending = False
        return
    session.current = number
    session.flags()
    view.selections.set([(c.start.pos, c.end.pos) for c in copies], 0)
    view.selections.extending = False


def _variables(view: Any, at: int, selected: str) -> dict[str, str]:
    buffer: Buffer = view.buffer
    line = buffer.line_of(at)
    file = buffer.file
    word = buffer.syntax.word_at(at)
    table = buffer.syntax.table
    now = datetime.datetime.now()
    top = ed.kill_ring.top
    block = table.block_comment or ("", "")
    return {
        "TM_SELECTED_TEXT": selected,
        "TM_CURRENT_LINE": buffer.line_text(line),
        "TM_CURRENT_WORD": buffer[word[0] : word[1]] if word is not None else "",
        "TM_LINE_INDEX": str(line - 1),
        "TM_LINE_NUMBER": str(line),
        "TM_FILENAME": file.name if file is not None else "",
        "TM_FILENAME_BASE": file.stem if file is not None else "",
        "TM_DIRECTORY": str(file.parent) if file is not None else "",
        "TM_FILEPATH": str(file) if file is not None else "",
        "CLIPBOARD": top.text if top is not None else "",
        "CURRENT_YEAR": f"{now:%Y}",
        "CURRENT_YEAR_SHORT": f"{now:%y}",
        "CURRENT_MONTH": f"{now:%m}",
        "CURRENT_DATE": f"{now:%d}",
        "CURRENT_HOUR": f"{now:%H}",
        "CURRENT_MINUTE": f"{now:%M}",
        "CURRENT_SECOND": f"{now:%S}",
        "LINE_COMMENT": table.line_comment or "",
        "BLOCK_COMMENT_START": block[0],
        "BLOCK_COMMENT_END": block[1],
    }


def _rendered(view: Any, snippet: Snippet, at: int, selected: str = "") -> Rendered:
    """SNIPPET's text as it is at position AT of VIEW's buffer: indented as
    the line that AT is on, with a tab of the body as one level."""
    buffer: Buffer = view.buffer
    line_start = buffer.line_start(buffer.line_of(at))
    before = buffer[line_start:at]
    indent = before[: len(before) - len(before.lstrip(" \t"))]
    unit = "\t" if buffer.options.indent_with_tabs else " " * int(buffer.options.tab_width)
    return render(snippet.nodes(), indent, unit, _variables(view, at, selected))


def expand(view: Any, snippet: Snippet, start: int, end: int, selected: str = "") -> None:
    """Put SNIPPET in place of [START, END) of VIEW's buffer, and go to its
    first stop.  SELECTED is the text that the snippet is given as what was
    selected."""
    buffer: Buffer = view.buffer
    rendered = _rendered(view, snippet, start, selected)
    buffer.replace(start, end, rendered.text)
    session = Session(view, start, rendered)
    numbers = session.numbers()
    if numbers == [0]:
        # Nothing to fill in: the cursor goes to where the body leaves it.
        final = session.live(0)[0]
        ranges = [(final.start.pos, final.end.pos)]
        session.close()
        view.selections.set(ranges)
        view.selections.extending = False
        return
    _sessions.setdefault(view, []).append(session)
    buffer.enable_minor(SnippetMode)
    _goto(session, numbers[0])


def try_expand(sel: Selection) -> bool:
    """Expand the trigger before SEL's cursor, if TAB may and there is one.
    This is how the commands that TAB runs take a trigger (TYPING 3.5)."""
    buffer = sel.buffer
    if not sel.empty or not buffer.options.tab_expands_snippets:
        return False
    view = ed.view
    if view.buffer is not buffer or len(view.selections) != 1:
        return False
    pos = sel.head.pos
    # Text that is there already is not a trigger that was just typed: with
    # a word after the cursor on its line, TAB is the mode's.
    rest = buffer[pos : buffer.line_end(buffer.line_of(pos))]
    if any(buffer.syntax.table.is_word(ch) for ch in rest):
        return False
    found = snippets.trigger_before(buffer, pos)
    if found is None:
        return False
    expand(view, found[0], found[1], pos)
    return True


def abbreviate(sel: Selection, text: str) -> None:
    """TEXT is about to be typed at SEL.  If it ends a word that is the
    trigger of an automatic snippet, put the snippet's text in place of the
    word (TYPING 3.6).  The stops of the snippet are not visited."""
    if len(text) != 1 or not sel.empty:
        return
    buffer = sel.buffer
    syntax = buffer.syntax
    is_word = syntax.table.is_word
    pos = sel.head.pos
    if is_word(text) or pos == 0 or not is_word(buffer[pos - 1]):
        return
    if "minibuffer" in buffer.locals or not snippets.has_automatic(buffer):
        return
    if not buffer.options.auto_snippets:
        return
    start = syntax.prev_word_start(pos)
    snippet = snippets.automatic(buffer, buffer[start:pos])
    if snippet is None:
        return
    buffer.replace(start, pos, _rendered(ed.view, snippet, start).text)


# -- commands ------------------------------------------------------------------------


def _names() -> list[str]:
    return sorted(snippets.for_buffer(ed.buffer))


def _one_cursor(view: Any) -> Selection:
    if len(view.selections) != 1:
        raise RigError("A snippet is filled in at one cursor")
    return view.selections.primary


@command(name="snippet.insert")
def insert_snippet(
    name: Annotated[str, Ask.choice("Snippet: ", _names, history="snippets")],
) -> None:
    """Insert the snippet called NAME at the cursor and go to its first
    stop.  A selection is replaced, and is what the snippet has as the
    selected text."""
    view = ed.view
    snippet = snippets.for_buffer(view.buffer).get(name)
    if snippet is None:
        raise RigError(f"There is no snippet called {name} for this buffer")
    sel = _one_cursor(view)
    expand(view, snippet, sel.start, sel.end, sel.text)


@command(name="snippet.expand")
def expand_trigger() -> None:
    """Expand the trigger of a snippet that is just before the cursor."""
    view = ed.view
    sel = _one_cursor(view)
    found = snippets.trigger_before(view.buffer, sel.head.pos) if sel.empty else None
    if found is None:
        raise RigError("No snippet's trigger is before the cursor")
    expand(view, found[0], found[1], sel.head.pos)


def _session() -> Session:
    view = ed.view
    session = session_of(view)
    if session is None:
        _mode_off(view.buffer)
        raise RigError("No snippet is being filled in here")
    return session


@command(name="snippet.next_stop")
def next_stop() -> None:
    """Go to the next stop of the snippet that is being filled in.  After
    the last stop the snippet is done."""
    session = _session()
    session.settle()
    numbers = session.numbers()
    at = numbers.index(session.current) if session.current in numbers else -1
    _goto(session, numbers[min(at + 1, len(numbers) - 1)])


@command(name="snippet.previous_stop")
def previous_stop() -> None:
    """Go back to the stop before this one."""
    session = _session()
    session.settle()
    numbers = session.numbers()
    at = numbers.index(session.current) if session.current in numbers else 0
    if at == 0:
        raise RigError("This is the first stop")
    _goto(session, numbers[at - 1])


@command(name="snippet.leave")
def leave_snippet() -> None:
    """Stop filling in the snippet.  Its text stays as it is."""
    leave(ed.view)


@command(name="snippet.reload")
def reload_snippets() -> None:
    """Read the files of snippets again."""
    snippets.reload()
    ed.message(f"{len(snippets.for_buffer(ed.buffer))} snippets for this buffer")


# -- leaving -------------------------------------------------------------------------


@post_command.add
def _watch_sessions(command: Any) -> None:
    """End the snippets that the user has left (TYPING 3.4)."""
    if not _sessions:
        return
    from rig.minibuffer import Minibuffer

    quit_ = getattr(command, "name", "") == "keyboard_quit"
    for view, stack in list(_sessions.items()):
        frame = view.frame
        focus = frame.focus
        if focus is not view and Minibuffer.of(focus) is not None and view.id in frame.views:
            continue  # a question is being answered: the snippet waits
        gone = focus is not view or (quit_ and ed.frame is frame)
        primary = view.selections.primary
        while stack:
            session = stack[-1]
            if not gone and session.buffer is view.buffer:
                if not session.undone() and session.contains(primary.start, primary.end):
                    session.flags()
                    break
            _pop(view)


@after_save.add
def _snippet_file_saved(buffer: Buffer) -> None:
    if buffer.file is not None and snippets.is_snippet_file(buffer.file):
        snippets.reload()
