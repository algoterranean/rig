"""Standard commands: incremental search, replacing, and a cursor on every
match (SEARCH 10)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import TimeoutError as NotYet
from typing import Any

from rig import macros
from rig import search as finding
from rig.commands import command
from rig.editor import current, ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import keep
from rig.minibuffer import Minibuffer, MinibufferMode, Switch
from rig.options import Option
from rig.search import BadPattern, Span, Switches
from rig.text.buffer import Buffer
from rig.window import View

Option(
    "search_timeout",
    float,
    2.0,
    "Seconds that a search of a buffer may take before it is given up as too slow.",
    minimum=0.1,
    group="Search",
)

LAYER = "search"
MAX_MARKED = 400  # matches given a face at once
PLACE = "search"  # the part of a frontend's window the search box goes in, if it has one


class SearchMode(MinibufferMode):
    """The mode of the search box.  What is typed is the pattern; these keys
    move among its matches."""

    name = "search"
    interactive = False
    keymap = Keymap("search")


class PatternMode(MinibufferMode):
    """The mode of a prompt that asks for a pattern to replace or to search a
    project for.  Its keys are the three switches."""

    name = "search-pattern"
    interactive = False
    keymap = Keymap("search-pattern")


SWITCH_KEYS = [
    ("M-r", "search.toggle_regexp"),
    ("M-c", "search.toggle_case"),
    ("M-w", "search.toggle_word"),
]

assert SearchMode.keymap is not None and PatternMode.keymap is not None
search_map = SearchMode.keymap
pattern_map = PatternMode.keymap
for _key, _name in SWITCH_KEYS:
    search_map.bind(_key, _name)
    pattern_map.bind(_key, _name)
for _key, _name in [
    ("C-s", "search.next"),
    ("C-r", "search.previous"),
    ("<down>", "search.next"),
    ("<up>", "search.previous"),
    ("C-w", "search.word"),
    # Not M-n, the key for this outside a search: here it and M-p go through
    # the patterns searched for before.
    ("M-m", "search.add"),
    ("s-d", "search.add"),
    ("M-a", "search.all"),
]:
    search_map.bind(_key, _name)


def switches() -> Switches:
    """The three switches, as they were left: they are kept for the session."""
    return keep("search.switches", Switches)


def switches_shown() -> list[Switch]:
    """The three switches, for a minibuffer to show."""
    now = switches()
    shown = [
        ("regexp", ".*", "Regular expression (M-r)"),
        ("case", "Aa", "Match case (M-c)"),
        ("word", "W", "Whole word (M-w)"),
    ]
    return [
        Switch(name, text, title, f"search.toggle_{name}", lambda name=name: getattr(now, name))
        for name, text, title in shown
    ]


def find_all(
    buffer: Buffer,
    pattern: str,
    *,
    whole_word: bool = False,
    regexp: bool = False,
    case: bool = False,
) -> list[Span]:
    """Every occurrence of PATTERN in BUFFER, without overlaps.  A match of no
    width is not one.  Raises `BadPattern` for a regular expression that `re`
    does not accept.

    The search is made here and now, however long it takes: a command that
    takes a pattern from the user should give it a time limit, as the search
    box does (SEARCH 10.2, T5).
    """
    if not pattern:
        return []
    compiled = finding.compile_pattern(pattern, Switches(regexp, case, whole_word))
    return finding.find(
        buffer.text, compiled, word=buffer.syntax.table.is_word if whole_word else None
    )


MAX_REASON = 40  # characters of what is wrong with a pattern that a label has room for


def _reason(exc: BadPattern) -> str:
    """What is wrong with a pattern, short enough for the label of the box:
    without the position, which the cursor in the box does not show."""
    said = re.sub(r" at position \d+.*", "", str(exc), flags=re.DOTALL)
    return said if len(said) <= MAX_REASON else said[: MAX_REASON - 1] + "…"


async def within_time[T](fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """The result of FN, found in a worker thread.  Raises `RigError` when it
    takes longer than `search_timeout`: the wait ends, though the thread
    cannot be stopped."""
    future = asyncio.wrap_future(finding.in_background(fn, *args, **kwargs))
    try:
        return await asyncio.wait_for(future, ed.options.search_timeout)
    except TimeoutError:
        raise RigError("Pattern too slow") from None


def _mark(buffer: Buffer, matches: list[tuple[int, int]], current: tuple[int, int] | None) -> None:
    layer = buffer.layer(LAYER)
    layer.clear()
    if current is not None:
        layer.add(*current, priority=30, face="match-current")
    near = current[0] if current is not None else 0
    for start, end in sorted(matches, key=lambda m: abs(m[0] - near))[:MAX_MARKED]:
        if (start, end) != current:
            layer.add(start, end, priority=25, face="match")


class Search:
    """One incremental search: a box to type the pattern in, and the view being searched."""

    def __init__(self, view: View, box: Minibuffer, direction: int) -> None:
        self.view = view
        self.buffer = view.buffer
        self.box = box
        self.direction = direction
        self.origin = view.selections.ranges()
        self.origin_primary = view.selections.primary_index
        self.start = view.cursor.pos
        self.pattern = ""
        self.matches: list[tuple[int, int]] = []
        self.current: tuple[int, int] | None = None
        self.added: list[tuple[int, int]] = []  # matches kept selected with `add`
        self.failed = False
        # The match the search is on was reached by going round the end of
        # the buffer, or the start.  A macro's replay stops there (ENGINE 7.6).
        self.wrapped = False
        self._round = False  # the last `locate` went round
        self.error = ""  # why there are no matches, when it is the pattern's fault
        self.tick = self.buffer.tick  # the text the matches were found in
        self.resume = self.start  # where to go on from when not on a match
        self.switches = switches()
        self.serial = 0  # counts the searches made: a late answer to an old one is dropped
        self.waiting = False  # a search is still running in its thread
        self.done = False

    def refresh(self) -> None:
        """Find the matches again if the searched text has changed since they
        were found: the box may be left for the text and come back to.  Called
        before anything uses the matches, and before the text is displayed."""
        buffer = self.buffer
        if not buffer.changed_since(self.tick):
            return
        self.tick = buffer.tick
        view = self.view
        if view.id not in view.frame.views or view.buffer is not buffer:
            return
        size = len(buffer)
        self.origin = [(min(a, size), min(h, size)) for a, h in self.origin]
        self.start = min(self.start, size)

        def placed() -> None:
            found = set(self.matches)
            # The selections moved with the text.  One still on a match is still
            # the match the search is on, or one kept with `add`.
            primary = view.selections.primary
            here = (primary.start, primary.end)
            self.current = here if here in found else None
            self.added = [
                r for s in view.selections if (r := (s.start, s.end)) in found and r != here
            ]
            self.resume = view.cursor.pos
            self.failed = bool(self.pattern) and not self.matches
            self.mark()

        self.find(placed)

    def find(self, then: Callable[[], None]) -> None:
        """Find the matches of the pattern in the text as it is now, and call
        THEN when `matches` has them.

        That is at once for a search that cannot be slow, and for one that is
        done within a moment.  A slower one goes on in its thread: THEN is
        called when it answers, unless the pattern or the text has changed by
        then, and after `search_timeout` it is given up (SEARCH 10.2, T5).
        """
        self.serial += 1
        self.error, self.waiting = "", False
        self.matches = []
        self.tick = self.buffer.tick
        if not self.pattern:
            then()
            return
        try:
            compiled = finding.compile_pattern(self.pattern, self.switches)
        except BadPattern as exc:
            self.error = f"Bad pattern ({_reason(exc)})"
            then()
            return
        text = self.buffer.text
        word = self.buffer.syntax.table.is_word if self.switches.word else None
        if finding.quick(text, self.switches):
            self.matches = finding.find(text, compiled, word=word)
            then()
            return
        future = finding.in_background(finding.find, text, compiled, word=word)
        try:
            self.matches = future.result(finding.GRACE)
        except NotYet:
            pass
        else:
            then()
            return
        # Not yet: the keys are answered meanwhile, with no matches to show.
        self.waiting = True
        self.current, self.failed = None, False
        self.mark()
        serial = self.serial
        editor = current()
        future.add_done_callback(
            lambda done: editor.call_from_thread(self._answered, serial, done, then)
        )
        ed.after(ed.options.search_timeout, lambda: self._too_slow(serial))

    def _answered(self, serial: int, done: Future[list[Span]], then: Callable[[], None]) -> None:
        if serial != self.serial or self.done or not self.waiting:
            return
        self.waiting = False
        if self.buffer.changed_since(self.tick):
            self.refresh()  # the matches are of a text that is no longer there
            return
        self.matches = done.result()
        then()

    def _too_slow(self, serial: int) -> None:
        if serial != self.serial or self.done or not self.waiting:
            return
        self.waiting = False
        self.error = "Pattern too slow"
        self.current, self.failed = None, False
        self.mark()

    def locate(self, from_pos: int, step: int, *, wrap: bool) -> None:
        matches = self.matches
        self._round = False
        if not matches:
            self.current, self.failed = None, bool(self.pattern)
            return
        if step > 0:
            later = [m for m in matches if m[0] >= from_pos]
            self.current = later[0] if later else (matches[0] if wrap else None)
            self._round = not later and wrap
        else:
            earlier = [m for m in matches if m[1] <= from_pos]
            self.current = earlier[-1] if earlier else (matches[-1] if wrap else None)
            self._round = not earlier and wrap
        self.failed = self.current is None

    def changed(self, text: str) -> None:
        """The pattern in the box changed: find it again, from where the search is."""
        if text == self.pattern:
            return
        # A longer pattern goes on from the match it is on.  A longer regular
        # expression may match somewhere else altogether, so it starts again.
        grew = text.startswith(self.pattern) and self.pattern != "" and not self.switches.regexp
        self.refresh()
        self.pattern = text
        self.added.clear()  # they matched the pattern as it was
        if grew and self.current is not None:
            anchor = self.current[0] if self.direction > 0 else self.current[0] + len(text)
            self.search_from(anchor, wrap=False)
        else:
            self.search_from(self.start, wrap=True)

    def search_from(self, from_pos: int, *, wrap: bool) -> None:
        """Find the pattern, and go to the match at or after FROM_POS."""

        def placed() -> None:
            self.locate(from_pos, self.direction, wrap=wrap)
            # From where the search began, this is the whole of how the match
            # was reached.  A longer pattern goes on from a match instead.
            self.wrapped = self._round if wrap else self.wrapped
            self.show()

        self.find(placed)

    def switched(self) -> None:
        """A switch changed: the same pattern means something else now."""
        self.refresh()
        self.added.clear()
        self.search_from(self.start, wrap=True)

    def step(self, direction: int) -> None:
        self.refresh()
        self.direction = direction
        if not self.pattern:
            history: list[str] = keep("search.history", list[str])
            if history:
                self.box.text = history[-1]  # the last thing searched for
            return
        if self.current is not None:
            self.locate(self.current[1] if direction > 0 else self.current[0], direction, wrap=True)
        else:
            self.locate(self.resume, direction, wrap=True)
        self.wrapped = self.wrapped or self._round
        self.show()

    def show(self) -> None:
        view, current = self.view, self.current
        if current is not None:
            # The matches kept with `add`, and the one the search is on now.
            ranges = sorted({*self.added, current})
            view.selections.set(ranges, ranges.index(current))
            view.reveal(current[0], "nearest")
        elif not self.pattern:
            view.selections.set(self.origin, self.origin_primary)
        self.mark()

    def mark(self) -> None:
        """Give the matches their faces, and say in the box's label how the search is going."""
        current = self.current
        _mark(self.buffer, self.matches, current)
        if self.error:
            label = f"{self.error}: "
        elif self.waiting:
            label = "Searching: "
        elif self.failed:
            label = "No match: "
        elif current is not None:
            label = f"Search [{self.matches.index(current) + 1}/{len(self.matches)}]: "
        else:
            label = "Search backward: " if self.direction < 0 else "Search: "
        if self.box.label != label:
            self.box.label = label
        # Always: a switch may have changed, and it is drawn with the label.
        self.box.frame.schedule_update()

    def finish(self, *, restore: bool) -> None:
        self.refresh()
        self.done = True  # an answer still on its way is not wanted
        self.buffer.layer(LAYER).clear()
        view = self.view
        if view.id not in view.frame.views or view.buffer is not self.buffer:
            return
        if restore:
            view.selections.set(self.origin, self.origin_primary)
            view.reveal()
        elif self.pattern:
            history: list[str] = keep("search.history", list[str])
            if not history or history[-1] != self.pattern:
                history.append(self.pattern)
            view.jumps.push(self.buffer, self.start)


def _session() -> Search:
    box = Minibuffer.of(ed.view)
    found: Any = box.buffer.locals.get("search") if box is not None else None
    if not isinstance(found, Search):
        raise RigError("Not searching")
    return found


async def _search(direction: int) -> None:
    view = ed.view
    frame = ed.frame
    assert frame is not None
    if Minibuffer.of(view) is not None:
        raise RigError("Cannot search in a prompt")
    # A box of its own to type the pattern in: real text, edited like any other.
    # A frontend with a place for it shows it there; otherwise it is a prompt.
    box = Minibuffer(frame, "Search backward: " if direction < 0 else "Search: ", history="search")
    box.buffer.set_mode(SearchMode)
    box.switches = switches_shown()
    search = Search(view, box, direction)
    box.buffer.locals["search"] = search
    box.on_change.add(search.changed)
    search.buffer.display_preparers.append(search.refresh)
    frame.place(box, PLACE)
    frame.focus_view(box.view)
    answer = box.answer()
    accepted = False
    try:
        await ed.dispatcher.wait(answer)
        accepted = True
    finally:
        box.close()
        # From the buffer searched: the view may be showing another by now.
        if search.refresh in search.buffer.display_preparers:
            search.buffer.display_preparers.remove(search.refresh)
        search.finish(restore=not accepted)
        if answer.done() and not answer.cancelled():
            answer.exception()  # seen: nothing is left to warn about
    if search.pattern and macros.replaying():
        # Typed, a search may find nothing, or go round to the first match
        # again.  In a macro the steps after it were recorded at a match
        # further on, so the run stops (ENGINE 7.6).
        if search.current is None or search.wrapped:
            if view.id in frame.views and view.buffer is search.buffer:
                view.selections.set(search.origin, search.origin_primary)
            raise RigError(f"No match for {search.pattern}")


@command
async def search_forward() -> None:
    """Search as you type, in a box of its own.  C-s and C-r go to the next and
    previous match, Return stays there, C-g goes back to where the search began."""
    await _search(1)


@command
async def search_backward() -> None:
    """Search backward as you type."""
    await _search(-1)


@command(name="search.next")
def search_next() -> None:
    """Go to the next match.  With nothing typed yet, search for the last thing again."""
    _session().step(1)


@command(name="search.previous")
def search_previous() -> None:
    """Go to the previous match."""
    _session().step(-1)


@command(name="search.word")
def search_word() -> None:
    """Add the rest of the word after the match to the pattern."""
    search = _session()
    search.refresh()
    at = search.current[1] if search.current is not None else search.view.cursor.pos
    end = search.buffer.syntax.next_word_end(at)
    more = search.buffer[at:end]
    if finding.folds(search.pattern, regexp=search.switches.regexp):
        more = more.lower()
    # In a regular expression the word is taken as the text that it is.
    search.box.text = search.pattern + (re.escape(more) if search.switches.regexp else more)


def _toggle(name: str) -> None:
    box = Minibuffer.of(ed.view)
    if box is None or not box.switches:
        raise RigError("Not searching")
    now = switches()
    setattr(now, name, not getattr(now, name))
    found: Any = box.buffer.locals.get("search")
    if isinstance(found, Search):
        found.switched()
    box.frame.schedule_update()


@command(name="search.toggle_regexp")
def search_toggle_regexp() -> None:
    """Take the pattern as a regular expression, or as the text that it is."""
    _toggle("regexp")


@command(name="search.toggle_case")
def search_toggle_case() -> None:
    """Match capitals and small letters exactly, or only when the pattern has a capital."""
    _toggle("case")


@command(name="search.toggle_word")
def search_toggle_word() -> None:
    """Match whole words only, or anywhere."""
    _toggle("word")


@command(name="search.add")
def search_add() -> None:
    """Keep this match selected and go on to the next one."""
    search = _session()
    search.refresh()
    if search.current is None:
        raise RigError("No match to keep")
    search.added.append(search.current)
    search.locate(search.current[1], 1, wrap=True)
    search.show()


@command(name="search.all")
def search_all() -> None:
    """End the search with a selection on every match."""
    search = _session()
    search.refresh()
    matches, current = list(search.matches), search.current
    if not matches:
        raise RigError("No matches")
    search.added = [m for m in matches if m != current]
    if current is None:
        search.current = matches[0]
    search.show()
    search.box.submit()
    ed.message(f"{len(matches)} selection{'s' if len(matches) != 1 else ''}")


def _subject(view: Any) -> tuple[str, bool]:
    """What to look for: the primary selection's text, or the word at the cursor."""
    primary = view.selections.primary
    if not primary.empty:
        return primary.text, False
    word = view.buffer.syntax.word_at(primary.head.pos)
    if word is None:
        raise RigError("No word here")
    return view.buffer[word[0] : word[1]], True


@command
def add_next_match() -> None:
    """Select the word at the cursor; then, each time, also select its next occurrence."""
    view = ed.view
    buffer = view.buffer
    primary = view.selections.primary
    if primary.empty:
        word = buffer.syntax.word_at(primary.head.pos)
        if word is None:
            raise RigError("No word here")
        primary.select(*word)
        return
    pattern = primary.text
    taken = {(s.start, s.end) for s in view.selections}
    text = buffer.text
    last = max(end for _, end in taken)
    at = text.find(pattern, last)
    if at == -1:
        at = text.find(pattern)  # wrap to the top
    while at != -1 and (at, at + len(pattern)) in taken:
        at = text.find(pattern, at + len(pattern))
    if at == -1:
        raise RigError("No more matches")
    view.selections.add(at + len(pattern), at)
    view.reveal(at)


@command
def select_all_matches() -> None:
    """Put a selection on every occurrence of the selected text, or of the word at the cursor."""
    view = ed.view
    pattern, whole_word = _subject(view)
    text = view.buffer.text
    found: list[tuple[int, int]] = []
    table = view.buffer.syntax.table
    at = text.find(pattern)
    while at != -1:
        end = at + len(pattern)
        inside = whole_word and (
            (at > 0 and table.is_word(text[at - 1]))
            or (end < len(text) and table.is_word(text[end]))
        )
        if not inside:
            found.append((at, end))
        at = text.find(pattern, end)
    here = view.cursor.pos
    primary = next((i for i, (a, b) in enumerate(found) if a <= here <= b), 0)
    view.selections.set(found, primary)
    ed.message(f"{len(found)} selection{'s' if len(found) != 1 else ''}")


# -- replacing (SEARCH 10.4) -----------------------------------------------------


async def read_pattern(label: str) -> tuple[str, Switches]:
    """Ask for a pattern in a prompt that has the three switches, and give it
    with the switches as they were when it was entered."""
    frame = ed.frame
    if frame is None:
        raise RigError("No frame")
    box = Minibuffer(frame, label, history="search")
    box.buffer.set_mode(PatternMode)
    box.switches = switches_shown()
    frame.prompt(box)
    answer = box.answer()
    try:
        pattern = await ed.dispatcher.wait(answer)
    finally:
        box.close()
        if answer.done() and not answer.cancelled():
            answer.exception()  # seen: nothing is left to warn about
    if not pattern:
        raise RigError("No pattern given")
    return pattern, switches().copy()


ANSWERS = {
    "y": "replace", "<space>": "replace",
    "n": "skip", "<backspace>": "skip", "<delete>": "skip",
    "!": "all",
    ".": "last",
    "q": "stop", "<return>": "stop", "<escape>": "stop", "C-g": "stop",
}  # fmt: skip
HOW_TO_ANSWER = (
    "y replaces, n skips, ! replaces all the rest, . replaces this one and stops, q stops"
)


async def _replace(*, ask: bool) -> None:
    view = ed.view
    buffer: Buffer = view.buffer
    if Minibuffer.of(view) is not None:
        raise RigError("Cannot replace in a prompt")
    buffer.check_writable()
    pattern, on = await read_pattern("Replace: ")
    compiled = finding.compile_pattern(pattern, on)
    new = await ed.minibuffer.read(f"Replace {pattern} with: ", history="replace")
    expand = finding.expander(compiled, new, on)
    # A selection of more than one line is all that is searched.
    primary = view.selections.primary
    text = buffer.text
    within = "\n" in primary.text
    start, end = (primary.start, primary.end) if within else (view.cursor.pos, len(text))
    word = buffer.syntax.table.is_word if on.word else None
    tick = buffer.tick
    # Every match is found first, in the text as it is: what is put in is
    # not searched again, so no replacement can loop.
    found = await within_time(
        finding.replacements, text, compiled, expand, word=word, start=start, end=end
    )
    if buffer.changed_since(tick):
        raise RigError("The text changed during the search")
    if not found:
        raise RigError("No match in the selection" if within else "No match after the cursor")
    if not ask:
        for first, last, by in reversed(found):
            buffer.replace(first, last, by)
        _replaced(len(found), len(found))
        return
    done = 0
    shift = 0  # how far the text after the last replacement has moved
    everything = False
    layer = buffer.layer(LAYER)
    try:
        for index, (first, last, by) in enumerate(found):
            first, last = first + shift, last + shift
            answer = "replace"
            if not everything:
                later = [(a + shift, b + shift) for a, b, _ in found[index + 1 :][:MAX_MARKED]]
                _mark(buffer, later, None)
                view.selections.set([(first, last)])
                view.reveal(first, "nearest")
                count = f"[{index + 1}/{len(found)}]"
                question = f"Replace with {by}? (y, n, !, ., q) {count}"
                answer = ""
                while not answer:
                    ed.message(question)
                    answer = ANSWERS.get(await ed.read_key(), "")
                    question = f"{HOW_TO_ANSWER} {count}"  # for a key that is no answer
                if buffer.changed_since(tick):
                    raise RigError("The text changed while replacing")
            if answer == "stop":
                break
            if answer == "skip":
                continue
            size = len(buffer)
            buffer.replace(first, last, by)
            tick = buffer.tick
            # By how much the text grew, and not by the length of what was
            # asked for: a buffer changes the line ends of what goes into it.
            shift += len(buffer) - size
            done += 1
            if not everything:
                after = last + len(buffer) - size
                view.selections.set([(after, after)])
            if answer == "last":
                break
            if answer == "all":
                everything = True
    finally:
        layer.clear()
        _replaced(done, len(found))


def _replaced(done: int, of: int) -> None:
    matches = "match" if of == 1 else "matches"
    ed.message(f"Replaced {done} {matches}" if done == of else f"Replaced {done} of {of} {matches}")


@command
async def replace() -> None:
    """Replace a pattern, asking at each match.  y replaces it, n skips it,
    ! replaces all the rest, . replaces it and stops, q stops.  With a
    selection of more than one line, only the selection is searched."""
    await _replace(ask=True)


@command
async def replace_all() -> None:
    """Replace every match of a pattern from the cursor on, without asking.
    With a selection of more than one line, only the selection is searched."""
    await _replace(ask=False)
