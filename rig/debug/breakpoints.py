"""Breakpoints (ENGINE 10.3): spans in the source buffer, resolved to code objects."""

from __future__ import annotations

import ast
import gc
import sys
from types import CodeType, FunctionType
from typing import TYPE_CHECKING

from rig.hooks import Hook
from rig.live import source

if TYPE_CHECKING:
    from rig.debug.pause import Debugger
    from rig.text.buffer import Buffer
    from rig.text.spans import Span

LAYER = "debug"
SET = "●"  # in the gutter: a breakpoint
UNPLACED = "○"  # one that a debug adapter could not place (doc/DEBUG.md 7)

# Called when a breakpoint has been set, removed or given another limit.  A
# session sends its adapter what changed (rig/std/debugging.py).
changed = Hook(
    "debug_breakpoints_changed",
    "A breakpoint was set, removed or given another limit.",
    register=False,
)


def _changed() -> None:
    changed.run()


def _span_on(buffer: Buffer, line: int) -> Span | None:
    start, end = buffer.line_start(line), buffer.line_end(line)
    for span in buffer.layer(LAYER).overlapping(start, max(end, start + 1)):
        if span.get("breakpoint") and buffer.line_of(span.start) == line:
            return span
    return None


def toggle(debugger: Debugger, buffer: Buffer, line: int, condition: str | None = None) -> bool:
    """Set or remove the breakpoint on LINE of BUFFER.  True if one is now set."""
    span = _span_on(buffer, line)
    if span is not None:
        span.remove()
    else:
        columns = list(buffer.options.gutter_columns)
        if "signs" not in columns:
            buffer.options.gutter_columns = ["signs", *columns]
        buffer.layer(LAYER).add(
            buffer.line_start(line),
            buffer.line_end(line),
            breakpoint=True,
            condition=condition,
            hits=None,
            gutter={"column": "signs", "text": SET, "face": "breakpoint"},
        )
    refresh(debugger)
    _changed()
    return span is None


def set_hits(debugger: Debugger, buffer: Buffer, line: int, hits: str | None) -> None:
    """Give the breakpoint on LINE of BUFFER the hit count HITS, as a debug
    adapter takes one, or none.  A line that has no breakpoint gets one."""
    span = _span_on(buffer, line)
    if span is None:
        toggle(debugger, buffer, line)
        span = _span_on(buffer, line)
    if span is not None:
        span.set(hits=hits)
        _changed()


def mark_placed(buffer: Buffer, line: int, placed: bool) -> None:
    """Show whether a debug adapter could place the breakpoint on LINE."""
    span = _span_on(buffer, line)
    if span is not None:
        text = SET if placed else UNPLACED
        gutter = span.get("gutter")
        if isinstance(gutter, dict) and gutter.get("text") != text:  # pyright: ignore[reportUnknownMemberType]
            span.set(gutter={"column": "signs", "text": text, "face": "breakpoint"})


def limits_in(buffer: Buffer) -> dict[int, tuple[str | None, str | None]]:
    """The breakpoints of BUFFER: for each line, the condition and the hit count."""
    found: dict[int, tuple[str | None, str | None]] = {}
    for span in buffer.layer(LAYER):
        if span.get("breakpoint"):
            found[buffer.line_of(span.start)] = (span.get("condition"), span.get("hits"))
    return found


def _module_files() -> set[str]:
    found: set[str] = set()
    for module in list(sys.modules.values()):
        file = getattr(module, "__file__", None)
        if isinstance(file, str):
            found.add(file)
    return found


def own_code(debugger: Debugger, buffer: Buffer, loaded: set[str] | None = None) -> bool:
    """Whether BUFFER holds the editor's own code (doc/DEBUG.md 7): it
    visits no file, or the engine has loaded a module from its file, or live
    code in the engine was compiled from it.  LOADED is the files of the
    modules, for a caller that asks about many buffers."""
    if buffer.file is None:
        return True
    filename = source.filename_for(buffer)
    if debugger.resolved.get(filename):
        return True
    return filename in (loaded if loaded is not None else _module_files())


def for_adapter(
    debugger: Debugger, own: bool = False
) -> dict[str, dict[int, tuple[str | None, str | None]]]:
    """The breakpoints that a debug adapter is sent, by the path of the
    file: those of the files that are not the editor's own code, and with
    OWN those too."""
    found: dict[str, dict[int, tuple[str | None, str | None]]] = {}
    loaded = _module_files()
    for buffer in debugger.editor.buffers:
        if buffer.file is None:
            continue
        lines = limits_in(buffer)
        if lines and (own or not own_code(debugger, buffer, loaded)):
            found[str(buffer.file)] = lines
    return found


def lines_in(buffer: Buffer) -> dict[int, str | None]:
    found: dict[int, str | None] = {}
    for span in buffer.layer(LAYER):
        if span.get("breakpoint"):
            found[buffer.line_of(span.start)] = span.get("condition")
    return found


def any_in(debugger: Debugger, filename: str) -> bool:
    for buffer in debugger.editor.buffers:
        if source.filename_for(buffer) == filename and lines_in(buffer):
            return True
    return filename in debugger.breaks


def _nested(code: CodeType, into: set[CodeType]) -> None:
    if code in into:
        return
    into.add(code)
    for const in code.co_consts:
        if isinstance(const, CodeType):
            _nested(const, into)


def _code_lines(code: CodeType) -> set[int]:
    return {line for _, _, line in code.co_lines() if line is not None}


def codes_for(filenames: set[str]) -> dict[str, set[CodeType]]:
    """Every code object alive that was compiled from one of FILENAMES."""
    found: dict[str, set[CodeType]] = {name: set() for name in filenames}
    for obj in gc.get_objects():
        if isinstance(obj, FunctionType):
            code = obj.__code__
            if code.co_filename in found:
                _nested(code, found[code.co_filename])
    return found


def _statement_line(text: str, line: int) -> int:
    """The line a breakpoint asked for on LINE will stop at: the start of the
    statement LINE is part of, or of the next statement after it."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return line
    best: int | None = None
    following: int | None = None
    for node in ast.walk(tree):
        if not isinstance(node, ast.stmt):
            continue
        simple = not hasattr(node, "body")
        if simple and node.lineno <= line <= (node.end_lineno or node.lineno):
            best = node.lineno
        elif node.lineno >= line and (following is None or node.lineno < following):
            following = node.lineno
    if best is not None:
        return best
    return following if following is not None else line


def refresh(debugger: Debugger, extra: CodeType | None = None) -> None:
    """Rebuild the breakpoint table from the spans, and apply it."""
    table: dict[str, dict[int, str | None]] = {}
    for buffer in debugger.editor.buffers:
        lines = lines_in(buffer)
        if lines:
            text = buffer.text
            entry = table.setdefault(source.filename_for(buffer), {})
            for line, condition in lines.items():
                entry[_statement_line(text, line)] = condition
    codes = codes_for(set(table))
    if extra is not None and extra.co_filename in codes:
        # Code that is about to run once, as a module is evaluated: no
        # function holds it, so it is not found by looking at the heap.
        _nested(extra, codes[extra.co_filename])
    resolved: dict[str, set[CodeType]] = {}
    for filename in table:
        by_code = {code: _code_lines(code) for code in codes[filename]}
        resolved[filename] = {
            code for code, have in by_code.items() if not have.isdisjoint(table[filename])
        }
    debugger.breaks = table
    debugger.resolved = resolved
    debugger.apply()


def codes_with_breaks(debugger: Debugger) -> set[CodeType]:
    resolved = debugger.resolved
    return set[CodeType]().union(*resolved.values()) if resolved else set()


def describe(debugger: Debugger, buffer: Buffer, line: int) -> str:
    """What to tell the user about the breakpoint just set on LINE."""
    if not own_code(debugger, buffer):
        # A file of a program of the user's: a debug adapter says where it
        # stops, when there is a session.
        return f"Breakpoint at line {line}"
    filename = source.filename_for(buffer)
    actual = _statement_line(buffer.text, line)
    where = f"Breakpoint at line {line}"
    if actual != line:
        where += f"; it will stop at line {actual}, where the statement starts"
    loaded = any(actual in _code_lines(code) for code in debugger.resolved.get(filename, ()))
    return where if loaded else where + "; it takes effect when this code is evaluated"
