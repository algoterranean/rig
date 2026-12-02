"""`complete_word` (doc/TYPING.md 4): finish the word before the cursor from
the text that is open.

The candidate is put in the text at once, and the next press puts the next
one in its place.  A list at the cursor shows the candidates and which of
them is in the text.
"""

from __future__ import annotations

import weakref
from typing import Any

from rig import words
from rig.commands import command
from rig.completion import Candidate
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import post_command
from rig.keymap import Keymap
from rig.text.buffer import Buffer
from rig.text.marker import Marker

# The keys of the list while it is shown.  Any other key leaves the word as
# it is and does what it always does.
keymap = Keymap("complete-word")
for _key, _command in [
    ("<down>", "complete_word"),
    ("C-n", "complete_word"),
    ("<up>", "complete_word.previous"),
    ("C-p", "complete_word.previous"),
    ("<escape>", "complete_word.cancel"),
    ("C-g", "complete_word.cancel"),
]:
    keymap.bind(_key, _command)

COMMANDS = ("complete_word", "complete_word.previous", "complete_word.cancel")


class _Completion:
    """One word that is being completed, at one or more cursors of a view."""

    def __init__(
        self, view: Any, prefix: str, found: list[tuple[str, str]], regions: list[int]
    ) -> None:
        buffer: Buffer = view.buffer
        self.view = view
        self.buffer = buffer
        self.prefix = prefix
        self.words = [word for word, _ in found]
        self.items = [Candidate(word, where) for word, where in found]
        # Where the word is, at each cursor that has it: its start and its end.
        self.regions: list[tuple[Marker, Marker]] = [
            (buffer.marker(end - len(prefix)), buffer.marker(end, advance=True)) for end in regions
        ]
        # Which candidate is in the text.  One past the last is the prefix.
        self.index = len(self.words)
        self.tick = -1
        self.popup: Any = None

    def put(self, index: int) -> None:
        """Put candidate INDEX in the text, at every cursor."""
        self.index = index % (len(self.words) + 1)
        word = self.words[self.index] if self.index < len(self.words) else self.prefix
        for start, end in self.regions:
            self.buffer.replace(start.pos, end.pos, word)
        self.tick = self.buffer.tick

    def close(self) -> None:
        for start, end in self.regions:
            start.detach()
            end.detach()


# The completion of each view that has one.  Evaluating this module again
# must not lose them.
_active: weakref.WeakKeyDictionary[Any, _Completion] = (
    globals().get("_active") or weakref.WeakKeyDictionary()
)


def _others(buffer: Buffer) -> list[tuple[str, Buffer]]:
    """The other buffers that words are taken from: those on show in the
    frame, then the rest of the project's.  Their text is not copied here:
    `words.candidates` takes as much of each as it looks at."""
    frame = ed.frame
    found: list[Buffer] = []
    if frame is not None:
        found.extend(window.buffer for window in frame.windows())
        project = ed.workspaces.of(buffer) or frame.workspace
        found.extend(ed.workspaces.buffers(project))
    others: list[tuple[str, Buffer]] = []
    seen: set[int] = {id(buffer)}
    for other in found:
        if id(other) in seen or other.media is not None or "minibuffer" in other.locals:
            continue
        seen.add(id(other))
        others.append((other.name, other))
    return others


def _begin(view: Any) -> _Completion:
    buffer: Buffer = view.buffer
    syntax = buffer.syntax
    is_word = syntax.table.is_word
    primary = view.selections.primary
    pos = primary.head.pos
    if not primary.empty or pos == 0 or not is_word(buffer[pos - 1]):
        raise RigError("No word before the cursor to complete")
    prefix = buffer[syntax.prev_word_start(pos) : pos]
    found = words.candidates(
        prefix,
        buffer[max(0, pos - words.LIMIT // 2) : pos + words.LIMIT // 2],
        min(pos, words.LIMIT // 2),
        _others(buffer),
        word_chars=syntax.table.word_chars,
    )
    if not found:
        raise RigError(f"Nothing that is open completes {prefix}")
    # Every cursor that has the same word before it is completed in the same
    # way: the copies of a snippet's linked stop, say.
    regions: list[int] = []
    for sel in view.selections:
        end = sel.head.pos
        start = end - len(prefix)
        if not sel.empty or start < 0 or buffer[start:end] != prefix:
            continue
        if start > 0 and is_word(buffer[start - 1]):
            continue
        regions.append(end)
    return _Completion(view, prefix, found, regions)


def _close(view: Any) -> None:
    completion = _active.pop(view, None)
    if completion is None:
        return
    popup, completion.popup = completion.popup, None
    if popup is not None:
        view.frame.hide_popup(popup)
    completion.close()


def _step(delta: int) -> None:
    view = ed.view
    frame = view.frame
    completion = _active.get(view)
    if completion is not None and (
        completion.buffer is not view.buffer
        or completion.tick != view.buffer.tick
        or frame.popup is not completion.popup
    ):
        _close(view)
        completion = None
    if completion is None:
        completion = _begin(view)
        _active[view] = completion
        completion.put(0 if delta > 0 else len(completion.words) - 1)
        anchor = completion.regions[0][0].pos
        primary = view.selections.primary.head.pos
        for start, end in completion.regions:
            if end.pos == primary:
                anchor = start.pos
        completion.popup = frame.show_popup(
            view, anchor, completion.items, completion.index, keymap=keymap
        )
        return
    completion.put(completion.index + delta)
    # With the prefix back in the text, no candidate is highlighted.
    at_prefix = completion.index == len(completion.words)
    completion.popup.selected = -1 if at_prefix else completion.index
    frame.popup_changed()


@command(amalgamate=True)
def complete_word() -> None:
    """Complete the word before the cursor from the words of this buffer,
    the nearest first, and then from the other buffers of the project.
    Repeating the command puts the next candidate in its place."""
    _step(1)


@command(name="complete_word.previous", amalgamate=True)
def complete_word_previous() -> None:
    """Put the candidate before this one in place of the word."""
    _step(-1)


@command(name="complete_word.cancel")
def complete_word_cancel() -> None:
    """Put back what was typed, and close the list of candidates."""
    view = ed.view
    completion = _active.get(view)
    if completion is None:
        return
    if completion.tick == view.buffer.tick and completion.buffer is view.buffer:
        completion.put(len(completion.words))
    _close(view)


@post_command.add
def _watch_completions(command: Any) -> None:
    """Any command but those of the list closes it, and leaves the word."""
    if not _active:
        return
    name = getattr(command, "name", "")
    for view, completion in list(_active.items()):
        frame = view.frame
        if (
            name not in COMMANDS
            or ed.frame is not frame
            or frame.popup is not completion.popup
            or frame.focus is not view
        ):
            _close(view)
