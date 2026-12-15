"""Standard commands: inside a minibuffer."""

from __future__ import annotations

from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.minibuffer import Minibuffer


def _minibuffer() -> Minibuffer:
    found = Minibuffer.of(ed.view)
    if found is None:
        raise RigError("Not in a minibuffer")
    return found


@command(name="minibuffer.submit")
def submit() -> None:
    """Accept what has been typed."""
    _minibuffer().submit()


@command(name="minibuffer.cancel")
def cancel() -> None:
    """Dismiss the prompt."""
    _minibuffer().cancel()


@command(name="minibuffer.step_back")
def step_back() -> None:
    """Go to the prompt before this one, in a series of prompts such as the
    questions of a form.  What was typed here is kept."""
    if not _minibuffer().step(-1):
        ed.message("This prompt is not one of several")


@command(name="minibuffer.step_forward")
def step_forward() -> None:
    """Go to the prompt after this one, in a series of prompts such as the
    questions of a form.  What was typed here is kept."""
    if not _minibuffer().step(1):
        ed.message("This prompt is not one of several")


@command(name="minibuffer.left")
async def left() -> None:
    """Move the cursor back a character.  At the start of the input of a
    prompt that is one of a series, go to the prompt before it."""
    minibuffer = _minibuffer()
    if minibuffer.steps and minibuffer.view.cursor.pos == 0:
        minibuffer.step(-1)
    else:
        await ed.call("backward_char")


@command(name="minibuffer.right")
async def right() -> None:
    """Move the cursor on a character.  At the end of the input of a prompt
    that is one of a series, go to the prompt after it."""
    minibuffer = _minibuffer()
    if minibuffer.steps and minibuffer.view.cursor.pos >= len(minibuffer.text):
        minibuffer.step(1)
    else:
        await ed.call("forward_char")


@command(name="minibuffer.history_previous")
def history_previous() -> None:
    """Replace the input with the previous entry of this prompt's history."""
    _minibuffer().history_step(-1)


@command(name="minibuffer.history_next")
def history_next() -> None:
    """Replace the input with the next entry of this prompt's history."""
    _minibuffer().history_step(1)


@command(name="minibuffer.previous")
async def previous() -> None:
    """Highlight the previous candidate.  If there are none, go back in
    history, or up a line where the input has several lines and the cursor
    is not on its first."""
    await _vertical(-1)


@command(name="minibuffer.next")
async def next_() -> None:
    """Highlight the next candidate.  If there are none, go forward in
    history, or down a line where the input has several lines and the cursor
    is not on its last."""
    await _vertical(1)


async def _vertical(delta: int) -> None:
    minibuffer = _minibuffer()
    # An entry brought back from the history may itself have candidates, as
    # an agent's `/compact` does: the keys go on through the history.
    if minibuffer.candidates and not minibuffer.recalled:
        minibuffer.select(delta)
        return
    if minibuffer.multiline:
        view = minibuffer.view
        before = [s.head.pos for s in view.selections]
        await view.move_visual(delta)
        if len(before) > 1 or [s.head.pos for s in view.selections] != before:
            return
        # On the first row or the last: the history, as a shell's prompt has.
    if minibuffer.history_step(delta) and minibuffer.multiline and delta < 0:
        # Back in the history, the cursor goes to the end of the entry's
        # first line, so that the next <up> goes on to the entry before.
        text = minibuffer.text
        end = text.find("\n")
        end = len(text) if end < 0 else end
        minibuffer.view.selections.set([(end, end)])


@command(name="minibuffer.complete")
def complete() -> None:
    """Put the highlighted candidate in the input."""
    if not _minibuffer().accept_candidate():
        ed.message("No completions")
