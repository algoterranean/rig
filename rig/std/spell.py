"""Spell mode and its commands (doc/TYPING.md 5).

A buffer with the mode on has the words that the dictionary does not have
marked with the face `misspelled`.  The check runs after a pause in typing,
on the lines that are in view first and then, a few milliseconds at a
time, on the rest.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from rig import paths, project, spell
from rig.commands import command
from rig.completion import Candidate, FunctionCompleter, rank
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import mode_enabled, post_command
from rig.modes import Mode, ProgMode
from rig.options import Option, options
from rig.text.buffer import Buffer, Change, after_save, buffer_created
from rig.text.marker import Marker

Option(
    "spell_check",
    bool,
    False,
    "Mark misspelled words in every buffer that has a file.",
    project=True,
    group="Editor",
)
Option(
    "spell_language",
    str,
    "en_US",
    "The dictionary that spelling is checked against, as a Hunspell dictionary is named.",
    # A project may set it, and it becomes the name of a file.
    validate=lambda value: spell.LANGUAGE.fullmatch(value) is not None,
    project=True,
    group="Editor",
)
Option(
    "spell_dictionaries",
    str,
    "",
    "A further directory in which Hunspell dictionaries are looked for.",
    group="Editor",
)

LAYER = "spell"
FACE = "misspelled"
PAUSE = 0.4  # seconds without input before the check runs
SLICE = 0.008  # seconds of checking at a time, once the lines in view are done
STATE = "_spell"


class _State:
    """What spell mode keeps for one buffer."""

    def __init__(self, buffer: Buffer) -> None:
        self.buffer = buffer
        # The ranges that have not been checked, in order, as pairs of markers.
        self.pending: list[tuple[Marker, Marker]] = []
        # Where the last change ended.  The word that ends there is not
        # marked while a cursor is still at its end: it is being typed.
        self.typed: Marker | None = None
        self.deferred = False  # a word was left unmarked for that reason
        self.speller: spell.Speller | None = None
        self.missing = False  # there is no dictionary for the buffer's language

    # -- what is still to check --------------------------------------------------

    def add(self, start: int, end: int) -> None:
        """Note that [START, END) has to be checked."""
        buffer = self.buffer
        kept: list[tuple[Marker, Marker]] = []
        for low, high in self.pending:
            if low.pos <= end and start <= high.pos:
                start, end = min(start, low.pos), max(end, high.pos)
                low.detach()
                high.detach()
            else:
                kept.append((low, high))
        kept.append((buffer.marker(start), buffer.marker(end, advance=True)))
        kept.sort(key=lambda pair: pair[0].pos)
        self.pending = kept

    def take(self, start: int, end: int) -> list[tuple[int, int]]:
        """Remove from what is pending the parts of it inside [START, END],
        and return them.  START and END are the start of a line and the end
        of one: what is left begins on the line after, or ends on the one
        before."""
        taken: list[tuple[int, int]] = []
        kept: list[tuple[Marker, Marker]] = []
        buffer = self.buffer
        for low, high in self.pending:
            a, b = max(low.pos, start), min(high.pos, end)
            if a > b:
                kept.append((low, high))
                continue
            taken.append((a, b))
            if low.pos < a:
                kept.append((buffer.marker(low.pos), buffer.marker(a - 1, advance=True)))
            if b < high.pos:
                kept.append((buffer.marker(b + 1), buffer.marker(high.pos, advance=True)))
            low.detach()
            high.detach()
        self.pending = kept
        return taken

    def release(self) -> None:
        """Stop holding back the word that was being typed: its line is to
        be checked like any other."""
        typed, self.typed = self.typed, None
        deferred, self.deferred = self.deferred, False
        if typed is None:
            return
        if deferred:
            line = self.buffer.line_of(typed.pos)
            self.add(self.buffer.line_start(line), self.buffer.line_end(line))
        typed.detach()

    def clear(self) -> None:
        for low, high in self.pending:
            low.detach()
            high.detach()
        self.pending = []
        if self.typed is not None:
            self.typed.detach()
            self.typed = None

    # -- hearing of changes ------------------------------------------------------

    def changed(self, change: Change) -> None:
        buffer = self.buffer
        if not change.text_changed:
            # Lines that look different though their text is the same: what
            # follows a quote that was just typed is now a string.  (A mark
            # on one character, such as a matching bracket's, is not that.)
            if change.new_end - change.start > 1 and not self.marking:
                self._touched(change.start, change.new_end, typed=False)
            return
        start, end = change.start, change.new_end
        buffer.after_notify(lambda: self._touched(start, end, typed=True))

    marking = False  # the marks are being changed by the check itself

    def _touched(self, start: int, end: int, *, typed: bool) -> None:
        buffer = self.buffer
        start, end = buffer.clamp(start), buffer.clamp(end)
        if typed:
            # The words that the change touched may be right now: their marks
            # go at once, and the check puts back the ones that are not.
            layer = buffer.layer(LAYER)
            self.marking = True
            try:
                for span in layer.overlapping(max(0, start - 1), min(len(buffer), end + 1)):
                    span.remove()
            finally:
                self.marking = False
            if self.typed is not None:
                self.typed.detach()
            self.typed = buffer.marker(end, advance=True)
        first = buffer.line_start(buffer.line_of(start))
        last = buffer.line_end(buffer.line_of(end))
        self.add(first, last)
        _kick()


def _state(buffer: Buffer) -> _State | None:
    found = buffer.locals.get(STATE)
    return found if isinstance(found, _State) else None


class SpellMode(Mode):
    """Misspelled words are marked.  In source code, only those in comments
    and strings."""

    name = "spell"
    minor = True

    def enable(self, buffer: Buffer) -> None:
        state = _State(buffer)
        buffer.locals[STATE] = state
        buffer.add_listener(state.changed)
        _speller(state)
        state.add(0, len(buffer))
        _kick()

    def disable(self, buffer: Buffer) -> None:
        state = _state(buffer)
        if state is not None:
            buffer.remove_listener(state.changed)
            state.clear()
            del buffer.locals[STATE]
        buffer.layer(LAYER).clear()

    def note(self) -> str:
        state = _state(self.buffer) if self.buffer is not None else None
        return "no dictionary" if state is not None and state.missing else ""


# -- the dictionary of a buffer ------------------------------------------------------

# The spellers that have been made, by language, directory and project.
# Evaluating this module again must not lose them.
_spellers: dict[tuple[str, str, Path | None], spell.Speller] = globals().get("_spellers", {})


def user_words() -> Path:
    """The file of the user's own words."""
    return paths.config_dir() / spell.WORDS


def project_words(buffer: Buffer) -> Path | None:
    """The file of the words of BUFFER's project, if it is in one."""
    root = project.root_of(buffer)
    return root / project.DIRECTORY / spell.WORDS if root is not None else None


def _speller(state: _State) -> spell.Speller:
    """The dictionary for STATE's buffer, with the user's words and its
    project's added."""
    if state.speller is not None:
        return state.speller
    buffer = state.buffer
    language = str(buffer.options.spell_language)
    extra = str(ed.options.spell_dictionaries)
    root = project.root_of(buffer)
    key = (language, extra, root)
    speller = _spellers.get(key)
    if speller is None:
        dic = spell.find(language, extra)
        own = spell.read_words(user_words())
        if root is not None:
            own |= spell.read_words(root / project.DIRECTORY / spell.WORDS)
        speller = spell.Speller(spell.dictionary(dic) if dic is not None else None, own)
        if dic is None:
            # Said once for each language, when it is first found to have none.
            where = paths.abbreviate(paths.config_dir() / spell.DIRECTORY)
            ed.message(
                f"No dictionary for {language}: put {language}.dic and {language}.aff in {where}",
                kind="warning",
            )
        if len(_spellers) > 32:
            _spellers.clear()
        _spellers[key] = speller
    state.speller = speller
    state.missing = speller.dictionary is None
    return speller


def _states() -> list[_State]:
    return [state for buffer in ed.buffers if (state := _state(buffer)) is not None]


def reset() -> None:
    """Forget the dictionaries and the added words that were read, and check
    every buffer again."""
    _spellers.clear()
    for state in _states():
        state.speller = None
        _speller(state)
        state.add(0, len(state.buffer))
    _kick()


# -- the check -----------------------------------------------------------------------


def _checked_parts(buffer: Buffer, line: int) -> list[tuple[int, int]]:
    """The parts of LINE whose words are checked, as positions: all of it,
    or in source code its comments and strings (TYPING T10)."""
    start = buffer.line_start(line)
    if isinstance(buffer.mode, ProgMode):
        segments = buffer.syntax.scanner.line(line).segments
        return [(start + a, start + b) for a, b, _ in segments]
    return [(start, buffer.line_end(line))]


def _cursors(buffer: Buffer) -> set[int]:
    """Where the cursors of the views that show BUFFER are."""
    found: set[int] = set()
    for frame in ed.frames.values():
        for view in frame.views.values():
            if view.buffer is buffer:
                found.update(sel.head.pos for sel in view.selections)
    return found


def _check_lines(state: _State, first: int, last: int, cursors: set[int]) -> None:
    """Make the marks on lines FIRST to LAST what they should be."""
    buffer = state.buffer
    speller = _speller(state)
    layer = buffer.layer(LAYER)
    typed = state.typed.pos if state.typed is not None else -1
    wanted: list[tuple[int, int]] = []
    for line in range(first, last + 1):
        for start, end in _checked_parts(buffer, line):
            if start >= end:
                continue
            for a, b, word in spell.words(buffer[start:end]):
                if speller.check(word):
                    continue
                if start + b == typed and typed in cursors:
                    state.deferred = True  # still being typed: checked when the cursor leaves it
                    continue
                wanted.append((start + a, start + b))
    low, high = buffer.line_start(first), buffer.line_end(last)
    spans = [s for s in layer.overlapping(low, high + 1) if low <= s.start and s.end <= high]
    if [(s.start, s.end) for s in spans] == wanted:
        return
    state.marking = True
    try:
        for span in spans:
            span.remove()
        for start, end in wanted:
            layer.add(start, end, priority=5, face=FACE)
    finally:
        state.marking = False


def _check_range(state: _State, start: int, end: int, deadline: float | None) -> int | None:
    """Check the lines of [START, END].  With a DEADLINE, stop when it has
    passed, and return the position at which the rest begins."""
    buffer = state.buffer
    cursors = _cursors(buffer)
    first, last = buffer.line_of(start), buffer.line_of(end)
    line = first
    while line <= last:
        upto = min(last, line + 19)
        _check_lines(state, line, upto, cursors)
        line = upto + 1
        if deadline is not None and line <= last and time.monotonic() > deadline:
            return buffer.line_start(line)
    return None


def _visible(buffer: Buffer) -> list[tuple[int, int]]:
    """The ranges of BUFFER that its views show."""
    found: list[tuple[int, int]] = []
    count = buffer.line_count
    for frame in ed.frames.values():
        for view in frame.views.values():
            if view.buffer is not buffer:
                continue
            first, last = (view.viewport[0], view.viewport[1]) if view.viewport else (1, 50)
            first = max(1, min(first, count))
            last = max(first, min(last, count))
            found.append((buffer.line_start(first), buffer.line_end(last)))
    return found


@command(name="spell.check_buffer")
def check_buffer() -> None:
    """Check the whole buffer now, without waiting for a pause."""
    state = _need_state()
    check_all(state)
    count = len(state.buffer.layer(LAYER))
    said = {0: "No misspelled words", 1: "1 misspelled word"}
    ed.message(said.get(count, f"{count} misspelled words"))


def check_all(state: _State) -> None:
    """Check everything of STATE's buffer that has not been checked, the
    word that is being typed included: whoever asks wants all of it."""
    state.release()
    for start, end in state.take(0, len(state.buffer)):
        _check_range(state, start, end, None)


_timer: list[Any] = globals().get("_timer", [None])


def _kick(delay: float = PAUSE) -> None:
    """Have the check run once nothing has been typed for a while."""
    previous = _timer[0]
    if previous is not None:
        previous.cancel()
    _timer[0] = ed.after(delay, _run)


def _run() -> None:
    """One turn of the check: the lines in view of every buffer, and then a
    few milliseconds of the rest.  It runs again until nothing is left."""
    _timer[0] = None
    if ed.dispatcher.busy:
        _kick()  # something is being typed: after the next pause
        return
    states = [state for state in _states() if state.pending]
    for state in states:
        for low, high in _visible(state.buffer):
            for start, end in state.take(low, high):
                _check_range(state, start, end, None)
    deadline = time.monotonic() + SLICE
    for state in states:
        while state.pending and time.monotonic() <= deadline:
            low, high = state.pending[0]
            start, end = low.pos, high.pos
            state.take(start, end)
            rest = _check_range(state, start, end, deadline)
            if rest is not None:
                state.add(rest, end)
    if any(state.pending for state in states):
        _kick(0.0)


# -- commands ------------------------------------------------------------------------


def _need_state() -> _State:
    state = _state(ed.buffer)
    if state is None:
        raise RigError("Spell mode is off in this buffer: turn it on with spell_mode")
    if state.missing:
        raise RigError(f"There is no dictionary for {ed.buffer.options.spell_language}")
    return state


def _misspellings(state: _State) -> list[tuple[int, int]]:
    """Every misspelled word of the buffer, in order, with all of it checked."""
    check_all(state)
    return [(span.start, span.end) for span in state.buffer.layer(LAYER)]


def _go(direction: int) -> None:
    view = ed.view
    state = _need_state()
    found = _misspellings(state)
    if not found:
        raise RigError("No misspelled words")
    pos = view.cursor.pos
    if direction > 0:
        after = [pair for pair in found if pair[0] > pos]
        target, wrapped = (after[0], False) if after else (found[0], True)
    else:
        before = [pair for pair in found if pair[1] < pos]
        target, wrapped = (before[-1], False) if before else (found[-1], True)
    view.selections.set([(target[0], target[0])])
    word = view.buffer[target[0] : target[1]]
    ed.message(f"{word}{' (from the other end of the buffer)' if wrapped else ''}")


@command(name="spell.next")
def next_misspelling() -> None:
    """Go to the next misspelled word."""
    _go(1)


@command(name="spell.previous")
def previous_misspelling() -> None:
    """Go to the misspelled word before the cursor."""
    _go(-1)


def _word_here(state: _State | None = None) -> tuple[int, int, str]:
    """The word at the cursor: the misspelled one there, or else the word
    that the cursor is in or just after."""
    view = ed.view
    buffer = view.buffer
    pos = view.cursor.pos
    if state is not None:
        for start, end in _misspellings(state):
            if start <= pos <= end:
                return start, end, buffer[start:end]
    line = buffer.line_of(pos)
    start = buffer.line_start(line)
    for a, b, word in spell.words(buffer.line_text(line)):
        if start + a <= pos <= start + b:
            return start + a, start + b, word
    raise RigError("No word at the cursor")


@command(name="spell.correct")
async def correct(replacement: str = "") -> None:
    """Put another word in place of the misspelled word at the cursor.  Asked
    for is which, with the dictionary's suggestions as the candidates."""
    state = _need_state()
    view = ed.view
    buffer = view.buffer
    start, end, word = _word_here(state)
    low, high = buffer.marker(start), buffer.marker(end, advance=True)
    try:
        if not replacement:
            speller = _speller(state)
            if speller.check(word):
                raise RigError(f"{word} is spelled as the dictionary has it")
            offered = [Candidate(text) for text in speller.suggest(word)]
            replacement = await ed.minibuffer.read(
                f"Replace {word} with: ",
                completer=FunctionCompleter(lambda text: rank(offered, text) if text else offered),
                history="spelling",
                submit_selects=True,
            )
        if not replacement.strip():
            raise RigError("Nothing was given to put in its place")
        buffer.replace(low.pos, high.pos, replacement)
        view.selections.set([(low.pos + len(replacement), low.pos + len(replacement))])
    finally:
        low.detach()
        high.detach()


def _add(file: Path, word: str) -> None:
    spell.add_word(file, word)
    reset()
    for state in _states():
        check_all(state)
    ed.message(f"{word} is in {paths.abbreviate(file)}")


@command(name="spell.add_word")
def add_word() -> None:
    """Add the word at the cursor to your own dictionary, so that it is not
    marked in any buffer."""
    _add(user_words(), _word_here(_state(ed.buffer))[2])


@command(name="spell.add_word_to_project")
def add_word_to_project() -> None:
    """Add the word at the cursor to the project's dictionary, which is the
    file `.rig/dictionary.txt` in the project."""
    file = project_words(ed.buffer)
    if file is None:
        raise RigError("This buffer is not in a project")
    _add(file, _word_here(_state(ed.buffer))[2])


# -- turning the mode on, and keeping up -------------------------------------------------


def _wanted(buffer: Buffer) -> bool:
    return (
        buffer.file is not None
        and buffer.media is None
        and "minibuffer" not in buffer.locals
        and bool(buffer.options.get("spell_check", False))
    )


@mode_enabled.add
def _major_mode_set(buffer: Buffer, mode: Any) -> None:
    """A buffer has its major mode: turn spell mode on in it if the option
    says so, and check it again if the mode was on, since what is a comment
    may have changed."""
    if getattr(mode, "minor", False):
        return
    state = _state(buffer)
    if state is not None:
        state.add(0, len(buffer))
        _kick()
    elif _wanted(buffer):
        buffer.enable_minor(SpellMode)


@buffer_created.add
def _file_opened(buffer: Buffer) -> None:
    """A file has been opened, and its project's settings are known by now:
    the project may be what turns the mode on."""
    if _wanted(buffer) and buffer.minor(SpellMode) is None:
        buffer.enable_minor(SpellMode)


def _check_option_changed(value: Any, buffer: Any = None) -> None:
    targets = [buffer] if buffer is not None else list(ed.buffers)
    for target in targets:
        on = target.minor(SpellMode) is not None
        if _wanted(target) and not on:
            target.enable_minor(SpellMode)
        elif on and not target.options.get("spell_check", False) and buffer is None:
            target.disable_minor(SpellMode)


def _dictionary_option_changed(value: Any, buffer: Any = None) -> None:
    reset()


options["spell_check"].on_change.add(_check_option_changed)
options["spell_language"].on_change.add(_dictionary_option_changed)
options["spell_dictionaries"].on_change.add(_dictionary_option_changed)


@post_command.add
def _cursor_left_a_word(command: Any) -> None:
    """The word that was being typed is checked once the cursor has left it."""
    frame = ed.frame
    if frame is None:
        return
    state = _state(frame.focus.buffer)
    if state is None or not state.deferred or state.typed is None:
        return
    at = state.typed.pos
    if at in _cursors(state.buffer):
        return
    state.release()
    _kick()


@after_save.add
def _words_file_saved(buffer: Buffer) -> None:
    """A file of words was edited by hand: read the words again."""
    if buffer.file is not None and buffer.file.name == spell.WORDS:
        reset()
