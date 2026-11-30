"""Standard commands: going through the results buffer (SEARCH 10.6)."""

from __future__ import annotations

from rig import results
from rig.commands import command
from rig.errors import RigError


def _go(delta: int) -> None:
    span = results.step(delta)
    held = results.buffer()
    if held is None:
        raise RigError("No results")
    results.go(span, held)


@command
def next_result() -> None:
    """Go to the next result of the last search of the project, from any window."""
    _go(1)


@command
def previous_result() -> None:
    """Go to the result before the one last visited."""
    _go(-1)
