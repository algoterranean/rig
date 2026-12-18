"""Minibuffers (ENGINE 7.5): text inputs that are not document buffers."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from rig.completion import Candidate, Completer, Part
from rig.errors import NoFrame, Quit
from rig.hooks import Hook
from rig.keymap import Keymap
from rig.modes import Mode
from rig.stability import provisional
from rig.text.buffer import Buffer, Change
from rig.window import Frame, View

if TYPE_CHECKING:
    from rig.editor import Editor

MAX_CANDIDATES = 50


# A side of the row of information of an embedded field: a text, or a list of
# items, each a `text` and maybe a `command` that a click on it runs.
InfoSide = str | list[dict[str, Any]]


def _side(side: InfoSide) -> InfoSide:
    if isinstance(side, str):
        return side
    return [dict(item) for item in side]


@provisional("0.1")
class Step(Exception):  # noqa: N818 - not an error: the user moved on
    """A prompt that was read with `steps` was left by a key that goes to
    another of a series of prompts, such as the questions of a form: BY is
    -1 for the one before and 1 for the one after.  TEXT is what had been
    typed, which the series keeps for when it comes back."""

    def __init__(self, by: int, text: str) -> None:
        super().__init__(f"step {by}")
        self.by = by
        self.text = text


class MinibufferMode(Mode):
    """The major mode of a single-line minibuffer."""

    name = "minibuffer"
    interactive = False
    keymap: ClassVar[Keymap | None] = Keymap("minibuffer")


class MultilineMinibufferMode(MinibufferMode):
    """The major mode of a multi-line minibuffer: <return> inserts a newline."""

    name = "minibuffer-multiline"
    keymap: ClassVar[Keymap | None] = Keymap("minibuffer-multiline")


assert MinibufferMode.keymap is not None and MultilineMinibufferMode.keymap is not None
for _key, _command in [
    ("<return>", "minibuffer.submit"),
    ("C-<return>", "minibuffer.submit"),
    ("C-g", "minibuffer.cancel"),
    ("<escape>", "minibuffer.cancel"),
    ("M-p", "minibuffer.history_previous"),
    ("M-n", "minibuffer.history_next"),
    ("<up>", "minibuffer.previous"),
    ("<down>", "minibuffer.next"),
    ("C-p", "minibuffer.previous"),
    ("C-n", "minibuffer.next"),
    ("<tab>", "minibuffer.complete"),
    # Between the prompts of a series, such as the questions of a form.  The
    # arrows go there from the ends of what is typed, and move the cursor
    # elsewhere and in any other prompt.
    ("<left>", "minibuffer.left"),
    ("<right>", "minibuffer.right"),
    ("<prior>", "minibuffer.step_back"),
    ("<next>", "minibuffer.step_forward"),
    ("M-<up>", "minibuffer.step_back"),
    ("M-<down>", "minibuffer.step_forward"),
]:
    MinibufferMode.keymap.bind(_key, _command)
MultilineMinibufferMode.keymap.bind("<return>", "newline")
MultilineMinibufferMode.keymap.bind("<up>", "previous_line")
MultilineMinibufferMode.keymap.bind("<down>", "next_line")
MultilineMinibufferMode.keymap.bind("C-p", "previous_line")
MultilineMinibufferMode.keymap.bind("C-n", "next_line")


class MinibufferView(View):
    """The view of a minibuffer's buffer.  It is not in the window tree."""


# What gives a minibuffer's text its faces: for the whole text, where each
# part starts and ends, and the name of its face.
Faces = Callable[[str], Iterable[tuple[int, int, str]]]
# The layer of a minibuffer's buffer that holds those faces.
FACES = "minibuffer-faces"


@provisional("0.1")
@dataclass
class Switch:
    """Something of a minibuffer's that is on or off, which a frontend shows
    beside it: a search's "match case" (SEARCH 10.3)."""

    name: str
    text: str  # a few characters to show it by: `Aa`
    title: str  # what it is, in words
    command: str  # the command that changes it
    on: Callable[[], bool]


@provisional("0.1")
class Minibuffer:
    def __init__(
        self,
        frame: Frame,
        label: str = "",
        *,
        multiline: bool = False,
        min_lines: int = 1,
        max_lines: int = 10,
        placeholder: str = "",
        masked: bool = False,
        completer: Completer | None = None,
        history: str | None = None,
        initial: str = "",
        submit_selects: bool = False,
        steps: bool = False,
        anchor: int | None = None,
        mode: type[Mode] | None = None,
        width: int | None = None,
        info: tuple[InfoSide, InfoSide] = ("", ""),
        below: InfoSide = "",
        above: list[dict[str, Any]] | None = None,
        faces: Faces | None = None,
    ) -> None:
        self.frame = frame
        self.label = label
        self.multiline = multiline
        self.min_lines = min_lines
        self.max_lines = max_lines
        self.placeholder = placeholder
        # For a field of several lines that is embedded in a buffer's text
        # (`View.embed`).  WIDTH is the most columns that it takes: the
        # frontend then draws it narrower than its line, in the middle.
        # INFO is what a row inside the field says, under what is typed: the
        # first at the left, the second at the right.  Each is a short text,
        # or a list of items, each a `text` and maybe a `command`, a list of
        # its name and its arguments, which a click on the item runs.
        self.width = width
        self._info = (_side(info[0]), _side(info[1]))
        # What is under the field's border, at its right: items, as a side of INFO.
        self._below = _side(below)
        self._above: list[dict[str, Any]] = [dict(item) for item in above or []]
        self.masked = masked
        self.completer = completer
        self.history = history
        # Submitting takes the highlighted candidate rather than the text as typed.
        self.submit_selects = submit_selects
        # One of a series of prompts: `step` leaves it for another (`Step`).
        self.steps = steps
        # The view that a prompt is drawn just above, where a frontend can
        # and the view is on screen: the input cell of a conversation, for
        # the questions of its agent (doc/ACP.md 26.3).
        self.anchor = anchor
        # Embedded at the end of a buffer's text, but drawn at the bottom of
        # each window that shows that text, whatever is scrolled into view
        # (`View.embed` with DOCK): the input cell of a conversation.
        self.docked = False
        self.host: tuple[Any, ...] = ()
        self.candidates: list[Candidate] = []
        # How many candidates are kept of those the completer finds.
        self.max_candidates: int | None = MAX_CANDIDATES
        self.selected = 0
        # The candidate that the last submit took, if it took one.
        self.chosen: Candidate | None = None
        # A view shown beside the minibuffer where the frontend has a place
        # for one: what the highlighted candidate is, at more length.
        self.preview: View | None = None
        # What is on or off here, for the frontend to show (SEARCH 10.3).
        self.switches: list[Switch] = []
        self.on_select = Hook(
            "minibuffer-select",
            "Run with (candidate or None) when the highlighted candidate changes.",
            register=False,
        )
        self.on_submit = Hook(
            "minibuffer-submit", "Run with (text) on each submit.", register=False
        )
        self.on_change = Hook(
            "minibuffer-change", "Run with (text) on each change.", register=False
        )
        self.buffer = Buffer("*minibuffer*", initial)
        self.buffer.undo.clear()
        # MODE is the buffer's mode, for a field whose keys are not the usual
        # ones: the input cell of a conversation sends with <return>, where
        # a multi-line minibuffer starts a new line (doc/ACP.md 10.4).
        if mode is None:
            mode = MultilineMinibufferMode if multiline else MinibufferMode
        self.buffer.set_mode(mode)
        self.buffer.locals["minibuffer"] = self
        self.buffer.option_values["gutter_columns"] = []
        if not multiline:
            self.buffer.text_filter = lambda text: text.replace("\n", " ")
        self.view = MinibufferView(frame, self.buffer)
        self.view.selections.primary.move_to(len(self.buffer))
        self._waiters: list[asyncio.Future[str]] = []
        self._history_index: int | None = None
        # What was typed before the history was stepped into, given back when
        # it is stepped out of at its end.
        self._draft = ""
        self._completion: asyncio.Task[None] | None = None
        # The input and the place of the cursor that the candidates were found for.
        self._completed: tuple[str, int] | None = None
        self._previous_focus: View | None = None
        self.closed = False
        # What parts of the text are drawn in a face of their own, worked
        # out again from the whole text on each change: the commands and
        # the references of a prompt for an agent (doc/ACP.md 10.4).
        self.faces = faces
        self.restyle()
        self.buffer.add_listener(self._changed)

    @staticmethod
    def of(view: View) -> Minibuffer | None:
        """The minibuffer VIEW belongs to, if it is one."""
        found = view.buffer.locals.get("minibuffer")
        return found if isinstance(found, Minibuffer) else None

    @property
    @provisional("0.1")
    def text(self) -> str:
        return self.buffer.text

    @text.setter
    def text(self, value: str) -> None:
        self.buffer.replace(0, len(self.buffer), value)
        self.view.selections.set([(len(self.buffer), len(self.buffer))])

    @property
    @provisional("0.1")
    def info(self) -> tuple[InfoSide, InfoSide]:
        """What the row under what is typed says, in a field of several
        lines that is embedded in a buffer's text: the first at the left,
        the second at the right, each a text or a list of items.  Setting
        it draws the row again."""
        return self._info

    @info.setter
    def info(self, value: tuple[InfoSide, InfoSide]) -> None:
        value = (_side(value[0]), _side(value[1]))
        if value == self._info:
            return
        self._info = value
        if self.host[:1] == ("inline",) and not self.closed:
            self.host[2].set(display=self.display())

    @property
    def below(self) -> InfoSide:
        """What is under the border of a field of several lines that is
        embedded in a buffer's text, at its right: a text or a list of
        items, as a side of `info` is.  Setting it draws it again."""
        return self._below

    @below.setter
    def below(self, value: InfoSide) -> None:
        value = _side(value)
        if value == self._below:
            return
        self._below = value
        if self.host[:1] == ("inline",) and not self.closed:
            self.host[2].set(display=self.display())

    @property
    def above(self) -> list[dict[str, Any]]:
        """What is over the border of a field of several lines that is
        embedded in a buffer's text, at its left: a preview of each file
        that what is typed attaches (doc/ACP.md 31.5).  Each item has a
        `name`, a `title`, a `command` that removes it, and an `image`
        resource where it is a picture.  Setting it draws it again."""
        return self._above

    @above.setter
    def above(self, value: list[dict[str, Any]]) -> None:
        value = [dict(item) for item in value]
        if value == self._above:
            return
        self._above = value
        if self.host[:1] == ("inline",) and not self.closed:
            self.host[2].set(display=self.display())

    def display(self) -> dict[str, Any]:
        """What the line that this is embedded in says of it to a frontend
        (ENGINE 4.3)."""
        display: dict[str, Any] = {"minibuffer": self.view.id}
        if self.docked:
            display["dock"] = "bottom"
        if self.multiline:
            # A frontend is told how many lines a prompt may have when the
            # prompt is shown.  An embedded minibuffer is shown by the line
            # that it is in, so that line says it.
            display["lines"] = [self.min_lines, self.max_lines]
            if self.width is not None:
                display["width"] = self.width
            if any(self._info):
                display["info"] = list(self._info)
            if self._below:
                display["below"] = self._below
            if self._above:
                display["above"] = self._above
        return display

    def options(self) -> dict[str, Any]:
        return {
            "label": [[None, self.label, 0]] if self.label else [],
            "multiline": self.multiline,
            "min_lines": self.min_lines,
            "max_lines": self.max_lines,
            "placeholder": self.placeholder,
            "masked": self.masked,
            **({"preview": self.preview.id} if self.preview is not None else {}),
            **({"anchor": self.anchor} if self.anchor is not None else {}),
            **({"switches": [self._switch(s) for s in self.switches]} if self.switches else {}),
        }

    @staticmethod
    def _switch(switch: Switch) -> dict[str, Any]:
        return {
            "name": switch.name,
            "text": switch.text,
            "title": switch.title,
            "command": switch.command,
            "on": bool(switch.on()),
        }

    # -- submitting -------------------------------------------------------------

    @provisional("0.1")
    def submit(self) -> None:
        text = self.text
        self.chosen = None
        if self.candidates and self.selected >= 0:
            # A candidate is highlighted: because this prompt always has one
            # (commands, buffers), or because the user moved to it.  It is what
            # Return means, unless what was typed is itself a candidate.
            chosen = self.candidates[min(self.selected, len(self.candidates) - 1)]
            # (A candidate that stands for something is chosen by where the
            # highlight is, never by what its text happens to be.)
            exact = (
                self.submit_selects
                and chosen.value is None
                and any(c.text == text for c in self.candidates)
            )
            part = chosen.value
            if isinstance(part, Part):
                # A candidate for one word of the input: the answer is the
                # input with that word replaced.  One that was found for
                # another place of the cursor is no longer what Return means.
                if part.more and self._current():
                    # One of several: it is put in, and the next is chosen.
                    self.accept_candidate()
                    return
                if self._current():
                    text = text[: part.start] + part.text + text[part.end :]
                    self.chosen = chosen
            elif not exact:
                if chosen.annotation == "directory" and not self.submit_selects:
                    # A directory is somewhere to go on from, not an answer.
                    self.text = chosen.text
                    return
                text = chosen.text
                self.chosen = chosen
        # What a prompt hides as it is typed is not kept: the histories are
        # written to a file (rig/history.py).
        if self.history is not None and text and not self.masked:
            editor = self.frame.editor
            entries = editor.histories.setdefault(self.history, [])
            if not entries or entries[-1] != text:
                entries.append(text)
                del entries[: -int(editor.options.history_limit)]
        self._history_index = None
        self.on_submit.run(text)
        waiters, self._waiters = self._waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_result(text)
        self._close_if_reader_is_frozen(waiters)

    @provisional("0.1")
    def step(self, by: int) -> bool:
        """Leave this prompt for the one BY places away in its series, with
        what was typed: the reader gets a `Step`.  False if the prompt is not
        one of a series."""
        if not self.steps:
            return False
        waiters, self._waiters = self._waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_exception(Step(by, self.text))
        self._close_if_reader_is_frozen(waiters)
        return True

    @provisional("0.1")
    def cancel(self) -> None:
        waiters, self._waiters = self._waiters, []
        for waiter in waiters:
            if not waiter.done():
                waiter.set_exception(Quit("cancelled"))
        self._close_if_reader_is_frozen(waiters)

    def _close_if_reader_is_frozen(self, waiters: list[asyncio.Future[str]]) -> None:
        """Normally whoever asked closes the prompt when it has its answer.  If
        that code is on the loop the debugger has frozen, it cannot yet; take
        the prompt off the screen now."""
        if self.closed or not waiters:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            return
        if any(waiter.get_loop() is not running for waiter in waiters):
            self.close()

    def answer(self) -> asyncio.Future[str]:
        """A future for the next submitted text; it fails with Quit on cancel."""
        future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        self._waiters.append(future)
        return future

    @provisional("0.1")
    async def result(self) -> str:
        """The next submitted text.  Raises Quit if the minibuffer is cancelled."""
        return await self.answer()

    @provisional("0.1")
    def close(self) -> None:
        """Remove the minibuffer from wherever it is shown."""
        if self.closed:
            return
        self.closed = True
        self.cancel()
        self.buffer.remove_listener(self._changed)
        if self._completion is not None:
            self._completion.cancel()
        self.frame.remove_minibuffer(self)

    # -- history ------------------------------------------------------------------

    def history_step(self, delta: int) -> bool:
        """Replace the input with the entry DELTA steps on in this prompt's
        history, back when DELTA is negative.  Past the newest entry is what
        was typed before the history was stepped into.  False if there is no
        entry there to go to."""
        entries = self.frame.editor.histories.get(self.history or "", [])
        if not entries:
            return False
        at = len(entries) if self._history_index is None else min(self._history_index, len(entries))
        index = max(0, min(len(entries), at + delta))
        if index == at:
            return False
        if at == len(entries):
            self._draft = self.text
        self._history_index = index
        self.text = entries[index] if index < len(entries) else self._draft
        return True

    @property
    @provisional("0.1")
    def recalled(self) -> bool:
        """Whether the input is an entry of the history that was stepped to,
        as it was brought back."""
        entries = self.frame.editor.histories.get(self.history or "", [])
        index = self._history_index
        return index is not None and index < len(entries) and self.text == entries[index]

    # -- completion ---------------------------------------------------------------

    def restyle(self) -> None:
        """Draw the text again in the faces that `faces` gives it, after the
        text or what `faces` reads has changed."""
        if self.faces is None:
            return
        layer = self.buffer.layer(FACES)
        layer.clear()
        for start, end, face in self.faces(self.text):
            layer.add(start, end, face=face)

    def _changed(self, change: Change) -> None:
        if not change.text_changed:
            return
        self.restyle()
        self.on_change.run(self.text)
        self.refresh_candidates()

    def refresh_candidates(self) -> None:
        if self.completer is None or self.closed:
            return
        if self._completion is not None:
            self._completion.cancel()  # a newer change makes the older question moot
        loop = self.frame.editor.loop
        if loop is None:
            return
        self._completion = loop.create_task(self._complete())
        self.frame.editor.keep_task(self._completion)

    async def _complete(self) -> None:
        completer = self.completer
        assert completer is not None
        while True:
            text, pos = self.text, self.view.cursor.pos
            try:
                found = await completer.candidates(text, pos)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.frame.editor.report_exception("completing", exc)
                found = []
            if self.closed or self.text != text:
                return
            # Candidates for one word are for where the cursor was.  If it
            # moved while they were looked for, they are looked for again.
            if self.view.cursor.pos == pos or not any(isinstance(c.value, Part) for c in found):
                break
        self._completed = (text, pos)
        self.candidates = list(found)[: self.max_candidates]
        # Where Return takes the highlighted candidate, one always is.  Where
        # it takes what was typed (a file name may be a new one), none is
        # until the user moves to one: the highlight says what Return will do.
        self.selected = 0 if self.submit_selects else -1
        self.frame.popup_changed()
        self.on_select.run(self.highlighted)

    @property
    def highlighted(self) -> Candidate | None:
        """The candidate that is highlighted, if one is."""
        if not self.candidates or self.selected < 0:
            return None
        return self.candidates[min(self.selected, len(self.candidates) - 1)]

    def select(self, delta: int) -> None:
        if not self.candidates:
            return
        if self.selected < 0:
            self.selected = 0 if delta > 0 else len(self.candidates) - 1
        else:
            self.selected = (self.selected + delta) % len(self.candidates)
        self.frame.popup_changed()
        self.on_select.run(self.highlighted)

    def _current(self) -> bool:
        """Whether the candidates were found for the input as it is and for
        the cursor where it is.  A candidate for one word of the input (a
        `Part`) names places in the input, and is used only while this holds."""
        return self._completed == (self.text, self.view.cursor.pos)

    def accept_candidate(self) -> bool:
        """Put the highlighted candidate in the minibuffer.  False if there is none."""
        if not self.candidates:
            return False
        chosen = self.candidates[max(0, min(self.selected, len(self.candidates) - 1))]
        part = chosen.value
        if isinstance(part, Part):
            if not self._current():
                # The cursor has moved to another word since these were
                # found: the candidates for that word are looked for.
                self.candidates = []
                self.frame.popup_changed()
                self.refresh_candidates()
                return True
            # A candidate for one word of the input: the rest stays.
            self.buffer.replace(part.start, part.end, part.text)
            end = part.start + len(part.text)
            self.view.selections.set([(end, end)])
        else:
            self.text = chosen.text
        return True


@provisional("0.1")
class MinibufferAPI:
    """`ed.minibuffer`."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor

    @provisional("0.1")
    async def read(
        self,
        label: str,
        *,
        completer: Completer | None = None,
        history: str | None = None,
        initial: str = "",
        multiline: bool = False,
        masked: bool = False,
        submit_selects: bool = False,
        keys: Collection[str] = (),
        steps: bool = False,
        anchor: int | None = None,
        faces: Faces | None = None,
    ) -> str:
        """Ask the user for text in the frame's prompt area.

        KEYS are answers of one letter, such as `y` and `n`: typing one of
        them, in either case, answers the prompt with no Return.  Other text,
        such as `yes`, is still answered with Return.

        With STEPS the prompt is one of a series: `<left>` at the start of
        the input and `<right>` at its end leave it, as `<prior>` and
        `<next>` (`M-<up>` and `M-<down>`) do anywhere, and raise `Step`
        with what was typed.

        ANCHOR is a view that the prompt is drawn just above, where the
        frontend can and the view is on screen.

        FACES gives parts of what is typed faces of their own, from the
        whole text, each time that it changes (`Minibuffer.faces`).

        Gives up the command lane while waiting, so the keys that answer can
        run their own commands.  Raises Quit if the prompt is cancelled.
        """
        frame = self.editor.frame
        if frame is None:
            raise NoFrame("nothing is attached to ask")
        minibuffer = Minibuffer(
            frame,
            label,
            multiline=multiline,
            masked=masked,
            completer=completer,
            history=history,
            initial=initial,
            submit_selects=submit_selects,
            steps=steps,
            anchor=anchor,
            faces=faces,
        )
        if keys:
            letters = {key.lower() for key in keys}

            def typed(text: str) -> None:
                if text.strip().lower() in letters and not minibuffer.closed:
                    minibuffer.submit()

            minibuffer.on_change.add(typed)
        frame.prompt(minibuffer)
        minibuffer.refresh_candidates()
        answer = minibuffer.answer()
        try:
            return await self.editor.dispatcher.wait(answer)
        finally:
            with contextlib.suppress(Exception):
                minibuffer.close()
            if answer.done() and not answer.cancelled():
                answer.exception()  # seen: nothing is left to warn about
