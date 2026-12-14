"""Completion (ENGINE 7.5): asynchronous sources of candidates."""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from rig.stability import provisional


@provisional("0.1")
@dataclass(frozen=True)
class Candidate:
    text: str  # what accepting the candidate puts in place of the input
    annotation: str = ""  # shown beside it
    # What the candidate stands for, where that is more than its text: two
    # candidates may read the same and be different things.
    value: Any = field(default=None, compare=False)


@provisional("0.1")
@dataclass(frozen=True)
class Part:
    """As the `value` of a candidate: accepting the candidate puts TEXT in
    place of the input from START to END, and leaves the rest of the input
    as it is.  A completer for one word of a longer text gives it, so that
    its candidates read as that word and not as the whole text.  With MORE,
    Return on the candidate puts it in place and the prompt stays open, for
    the next word: an answer of several choices is made so."""

    start: int
    end: int
    text: str
    more: bool = False


@provisional("0.1")
class Completer(Protocol):
    async def candidates(self, text: str, pos: int) -> list[Candidate]: ...


@provisional("0.1")
def matches(candidate: str, text: str, style: str = "substring") -> bool:
    """Whether CANDIDATE matches what was typed: by "prefix", "substring" or "fuzzy"."""
    c, t = candidate.casefold(), text.casefold()
    if style == "prefix":
        return c.startswith(t)
    if style == "fuzzy":
        at = 0
        for ch in t:
            at = c.find(ch, at) + 1
            if at == 0:
                return False
        return True
    return all(part in c for part in t.split())


@provisional("0.1")
def rank(items: Iterable[Candidate], text: str, style: str = "substring") -> list[Candidate]:
    """The items that match TEXT, best first: exact, then prefix, then the rest."""
    folded = text.casefold()

    def key(candidate: Candidate) -> tuple[int, int, str]:
        c = candidate.text.casefold()
        return (0 if c == folded else 1 if c.startswith(folded) else 2, len(c), c)

    return sorted((c for c in items if matches(c.text, text, style)), key=key)


@provisional("0.1")
class FunctionCompleter:
    """A completer from a function of the text typed so far.  The function may be async."""

    def __init__(
        self, fn: Callable[[str], Iterable[Candidate | str] | Awaitable[Iterable[Candidate | str]]]
    ) -> None:
        self._fn = fn

    async def candidates(self, text: str, pos: int) -> list[Candidate]:
        result = self._fn(text)
        if isinstance(result, Awaitable):
            result = await result
        return [c if isinstance(c, Candidate) else Candidate(c) for c in result]


@provisional("0.1")
def choices(items: Iterable[str], style: str = "substring") -> FunctionCompleter:
    """A completer over a fixed set of strings."""
    fixed = [Candidate(item) for item in items]
    return FunctionCompleter(lambda text: rank(fixed, text, style))


def _commands(text: str) -> list[Candidate]:
    from rig.commands import commands

    return rank((Candidate(c.name, c.summary) for c in commands.values()), text)


def _buffers(text: str) -> list[Candidate]:
    """The buffers of the project on show and the editor's own (WORKSPACE 4.3)."""
    from rig.editor import current

    editor = current()
    frame = editor.frame
    here = frame.workspace if frame is not None else None
    found: list[Candidate] = []
    for buffer in editor.buffers:
        owner = editor.workspaces.of(buffer)
        if here is None or owner is None or owner is here:
            found.append(Candidate(buffer.name))
    return rank(found, text)


def _all_buffers(text: str) -> list[Candidate]:
    """Every buffer, with the project of each that is in another."""
    from rig.editor import current

    editor = current()
    frame = editor.frame
    here = frame.workspace if frame is not None else None
    found: list[Candidate] = []
    for buffer in editor.buffers:
        owner = editor.workspaces.of(buffer)
        found.append(Candidate(buffer.name, owner.name if owner not in (None, here) else ""))
    return rank(found, text)


def _files(text: str) -> list[Candidate]:
    expanded = os.path.expanduser(text)
    directory, partial = os.path.split(expanded)
    try:
        entries = sorted(os.scandir(directory or "."), key=lambda e: e.name)
    except OSError:
        return []
    found: list[Candidate] = []
    for entry in entries:
        if entry.name.startswith(".") and not partial.startswith("."):
            continue
        if matches(entry.name, partial, "prefix") or matches(entry.name, partial):
            is_dir = entry.is_dir()
            path = str(Path(directory or ".") / entry.name) if directory else entry.name
            found.append(Candidate(path + ("/" if is_dir else ""), "directory" if is_dir else ""))
    found.sort(key=lambda c: (not os.path.basename(c.text.rstrip("/")).startswith(partial), c.text))
    return found


commands_completer = FunctionCompleter(_commands)
buffers_completer = FunctionCompleter(_buffers)
all_buffers_completer = FunctionCompleter(_all_buffers)
files_completer = FunctionCompleter(_files)
