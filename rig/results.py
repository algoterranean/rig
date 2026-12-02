"""The results buffer: the list that `next_result` and `previous_result` go
through (SEARCH 10.6).

A command that writes a list of places (a search of the project, a build)
gives each place a span with `jump=(file, line, column)` and `result=True`,
and calls `use(buffer)`.  The two commands then work on that buffer, from
any window.
"""

from __future__ import annotations

from typing import Any

from rig.editor import current
from rig.errors import RigError
from rig.live import keep
from rig.live import run as live
from rig.stability import provisional
from rig.text.buffer import Buffer
from rig.text.spans import Span

LAYER = "results"  # where the spans of a results buffer usually are
CURRENT = "result-current"  # the layer that marks the result last visited


def _kept() -> dict[str, Any]:
    return keep("results", dict[str, Any])


@provisional("0.1")
def use(buffer: Buffer) -> None:
    """Make BUFFER the results buffer, with no result visited yet."""
    _kept()["buffer"] = buffer
    buffer.locals.pop("result_at", None)
    buffer.layer(CURRENT).clear()


@provisional("0.1")
def buffer() -> Buffer | None:
    """The results buffer, if there is one and it has not been killed."""
    found: Any = _kept().get("buffer")
    if isinstance(found, Buffer) and current().buffers.get(found.name) is found:
        return found
    return None


@provisional("0.1")
def results(buffer: Buffer) -> list[Span]:
    """The results of BUFFER, in the order of its text."""
    found = [
        span
        for layer in buffer.layers
        for span in layer
        if span.get("result") and span.get("jump") is not None
    ]
    return sorted(found, key=lambda span: span.start)


def visited(buffer: Buffer, span: Span) -> None:
    """SPAN is the result that was gone to last: the next is the one after
    it.  Its buffer is the results buffer from now on, if another was: a
    link followed by hand in an older list brings that list back."""
    _kept()["buffer"] = buffer
    buffer.locals["result_at"] = span
    mark = buffer.layer(CURRENT)
    mark.clear()
    mark.add(span.start, span.end, priority=5, face="list-selected")


@provisional("0.1")
def step(delta: int) -> Span:
    """The result DELTA after the one visited last, which it then is."""
    held = buffer()
    spans = results(held) if held is not None else []
    if held is None or not spans:
        raise RigError("No results")
    last: Any = held.locals.get("result_at")
    at = next((i for i, span in enumerate(spans) if span is last), None)
    if at is None:
        index = 0 if delta > 0 else -1
    else:
        index = at + delta
    if not 0 <= index < len(spans):
        raise RigError("No more results" if delta > 0 else "No earlier results")
    visited(held, spans[index])
    return spans[index]


@provisional("0.1")
def go(span: Span, held: Buffer) -> None:
    """Show the place that SPAN names, and put the cursor of every view of
    the results buffer HELD on the result."""
    editor = current()
    for frame in editor.frames.values():
        for view in frame.views.values():
            if view.buffer is held:
                view.selections.set([(span.start, span.start)])
                view.reveal(span.start, "nearest")
    jump: Any = span.get("jump")
    live.open_location(str(jump[0]), int(jump[1]), int(jump[2]) if len(jump) > 2 else 0)
