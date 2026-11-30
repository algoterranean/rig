"""Standard commands: searching the text of a project's files (SEARCH 10.5)."""

from __future__ import annotations

import asyncio
import functools
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rig import apropos, results
from rig import search as finding
from rig.commands import command
from rig.editor import TaskInfo, current, ed
from rig.errors import RigError
from rig.keymap import Keymap
from rig.live import run as live
from rig.options import Option
from rig.search import Hit, Switches
from rig.std.editing import keyboard_quit
from rig.std.search import read_pattern
from rig.text.buffer import Buffer

BUFFER = "*search*"
GROUP = 40  # files searched in one turn of a worker thread

Option(
    "search_result_limit",
    int,
    2000,
    "The number of matching lines at which a search of the project stops.",
    minimum=1,
    group="Search",
)


class ResultsMode(live.SpecialMode):
    """The mode of the buffer that a search of the project writes to."""

    name = "search-results"
    interactive = False
    keymap = Keymap("search-results")


assert ResultsMode.keymap is not None
ResultsMode.keymap.bind("C-g", "project_search.stop")
ResultsMode.keymap.bind("C-c C-k", "project_search.stop")
ResultsMode.keymap.bind("g", "project_search.again")


@dataclass
class Running:
    """One search of a project, while it runs and after."""

    pattern: str
    switches: Switches
    root: Path
    stop: threading.Event = field(default_factory=threading.Event)
    task: TaskInfo | None = None
    results: int = 0
    files: int = 0
    finished: bool = False


def _state(buffer: Buffer | None) -> Running | None:
    found: Any = buffer.locals.get("search") if buffer is not None else None
    return found if isinstance(found, Running) else None


def _count(number: int, what: str) -> str:
    return f"{number} {what}" if number == 1 else f"{number} {what}s"


def _append(buffer: Buffer, text: str, marks: list[finding.Mark]) -> None:
    """Add TEXT to the end of the results, with its spans."""
    base = len(buffer)
    buffer.read_only = False
    buffer.insert(base, text)
    layer = buffer.layer(results.LAYER)
    for start, end, props in marks:
        layer.add(base + start, base + end, **props)
    live.finish_special(buffer)


def _unsaved(root: Path) -> dict[str, str]:
    """The text of each buffer with unsaved changes that visits a file under
    ROOT, by the file's name from ROOT."""
    texts: dict[str, str] = {}
    roots = {root, root.resolve()}
    for buffer in current().buffers:
        if buffer.file is None or not buffer.modified:
            continue
        for base in roots:
            if buffer.file.is_relative_to(base):
                texts[buffer.file.relative_to(base).as_posix()] = buffer.text
                break
    return texts


async def _run(buffer: Buffer, state: Running, compiled: re.Pattern[str]) -> None:
    editor = current()
    limit = int(editor.options.search_result_limit)
    word = finding.is_word if state.switches.word else None
    searched = 0
    said = ""
    try:
        names = await apropos.files_of(editor, state.root)
        unsaved = _unsaved(state.root)
        for first in range(0, len(names), GROUP):
            work = functools.partial(
                finding.search_files,
                state.root,
                names[first : first + GROUP],
                unsaved,
                compiled,
                word=word,
                limit=limit - state.results,
                stop=state.stop,
            )
            found: list[tuple[str, list[Hit]]] = await editor.in_thread(work)
            if _state(buffer) is not state:
                return  # another search has the buffer now
            searched = min(first + GROUP, len(names))
            for name, lines in found:
                _append(buffer, *finding.group(name, str(state.root / name), lines))
                state.results += len(lines)
                state.files += 1
            if state.task is not None:
                state.task.progress = f"{searched}/{len(names)} files"
            if state.results >= limit:
                said = f"Stopped at {_count(limit, 'result')}: there may be more."
                break
        if not said:
            said = (
                f"{_count(state.results, 'result')} in {_count(state.files, 'file')}."
                if state.results
                else f"No results in {_count(searched, 'file')}."
            )
    except asyncio.CancelledError:
        said = f"Stopped: {_count(state.results, 'result')} so far."
        raise
    finally:
        state.stop.set()  # a thread still at work ends at its next file
        state.finished = True
        if _state(buffer) is state:
            _append(buffer, f"\n{said}\n" if said else "\nThe search failed.\n", [])
            if said:
                editor.message(said)


def _start(pattern: str, switches: Switches, root: Path) -> None:
    compiled = finding.compile_pattern(pattern, switches)
    before = _state(ed.buffers.get(BUFFER))
    if before is not None and not before.finished and before.task is not None:
        before.task.cancel()
    buffer = live.special_buffer(BUFFER, ResultsMode)
    on = finding.describe(switches)
    buffer.insert(0, f"Search: {pattern}" + (f"  [{on}]" if on else "") + "\n\n")
    live.finish_special(buffer)
    state = Running(pattern, switches, root)
    buffer.locals["search"] = state
    results.use(buffer)
    view = ed.show(buffer, "search", focus=True)
    view.selections.set([(0, 0)])
    state.task = ed.start_task(_run(buffer, state, compiled), name="search")


@command
async def project_search() -> None:
    """Search the text of the project's files for a pattern.  The results are
    listed as they are found, each a link to its place.  C-g in the list
    stops the search, and g there searches again."""
    frame = ed.frame
    root = frame.workspace.root if frame is not None else None
    if root is None:
        raise RigError("This project has no directory to search")
    pattern, switches = await read_pattern("Search project: ")
    _start(pattern, switches, root)


@command(name="project_search.stop")
def project_search_stop() -> None:
    """Stop the search of the project that is running."""
    state = _state(ed.buffers.get(BUFFER))
    if state is None or state.finished or state.task is None:
        keyboard_quit()  # nothing to stop: C-g is what it is anywhere else
        return
    state.task.cancel()


@command(name="project_search.again")
def project_search_again() -> None:
    """Search the project again for the pattern that this list is of."""
    state = _state(ed.buffers.get(BUFFER))
    if state is None:
        raise RigError("No search to make again")
    _start(state.pattern, state.switches, state.root)
