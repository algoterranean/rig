"""The lines of `*debug*` for a session (doc/DEBUG.md 9).

A function of the data, with no editor and no adapter, so that unit tests
cover it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from rig.dap.model import Frame, Scope, Thread, Variable, VariablePath

FOLDED = "▸"
UNFOLDED = "▾"
VALUE_WIDTH = 200  # characters of a variable's value that a line shows


@dataclass
class Shown:
    """What a session has to show."""

    title: str
    threads: list[Thread] = field(default_factory=list[Thread])
    thread: int | None = None  # the id of the chosen thread
    frames: list[Frame] = field(default_factory=list[Frame])
    selected: int = 0  # the index of the chosen frame
    scopes: list[Scope] = field(default_factory=list[Scope])
    # The variables that have been fetched, by the path of what holds them:
    # a scope's by `(scope,)`, a variable's children by the path of the variable.
    children: dict[VariablePath, list[Variable]] = field(
        default_factory=dict[VariablePath, list[Variable]]
    )
    # The paths of the scopes and variables that are unfolded.
    unfolded: set[VariablePath] = field(default_factory=set[VariablePath])


@dataclass(frozen=True)
class Line:
    text: str
    # "thread", "frame", "scope" or "variable"; "" for a line that is not a link.
    kind: str = ""
    # The thread's id, the frame's index, or the path of the scope or variable.
    key: Any = None
    # For a variable: the reference of what holds it, which `setVariable` needs.
    holder: int = 0
    variable: Variable | None = None


def _value(text: str) -> str:
    shown = text.replace("\n", "\\n").replace("\r", "\\r")
    return shown if len(shown) <= VALUE_WIDTH else shown[: VALUE_WIDTH - 1] + "…"


def _variables(shown: Shown, path: VariablePath, holder: int, depth: int, into: list[Line]) -> None:
    indent = "  " * depth
    found = shown.children.get(path)
    if found is None:
        into.append(Line(f"{indent}  (not fetched)"))
        return
    if not found:
        into.append(Line(f"{indent}  (nothing)"))
        return
    for variable in found:
        below = (*path, variable.name)
        folds = variable.reference != 0
        opened = folds and below in shown.unfolded
        twist = (UNFOLDED if opened else FOLDED) if folds else " "
        into.append(
            Line(
                f"{indent}{twist} {variable.name} = {_value(variable.value)}",
                "variable",
                below,
                holder,
                variable,
            )
        )
        if opened:
            _variables(shown, below, variable.reference, depth + 1, into)


def render(shown: Shown) -> list[Line]:
    """The lines that say what SHOWN holds, in the order of the buffer."""
    lines = [Line(shown.title)]
    if shown.threads:
        lines += [Line(""), Line("Threads:")]
        for thread in shown.threads:
            mark = ">" if thread.id == shown.thread else " "
            lines.append(Line(f"{mark} {thread.name}", "thread", thread.id))
    if shown.frames:
        name = next((t.name for t in shown.threads if t.id == shown.thread), "")
        of = f" of {name}" if name else ""
        lines += [Line(""), Line(f"Stack{of}, innermost first:")]
        for index, frame in enumerate(shown.frames):
            mark = ">" if index == shown.selected else " "
            where = f"{frame.source_name}:{frame.line}" if frame.source_name else "(no source)"
            lines.append(Line(f"{mark} {frame.name}  {where}", "frame", index))
    if shown.scopes:
        lines.append(Line(""))
        for scope in shown.scopes:
            path = (scope.name,)
            opened = path in shown.unfolded
            twist = UNFOLDED if opened else FOLDED
            lines.append(Line(f"{twist} {scope.name}", "scope", path))
            if opened:
                _variables(shown, path, scope.reference, 1, lines)
    return lines
