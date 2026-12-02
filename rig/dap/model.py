"""What an adapter says of a stopped program (doc/DEBUG.md 9), read from its
messages.  An adapter may send anything, so every field has a default."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rig.lsp.shape import as_dict, as_list

# The names on the way to a variable: its scope, then each variable above it.
type VariablePath = tuple[str, ...]


def _int(value: Any, default: int = 0) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else default


def _str(value: Any, default: str = "") -> str:
    return value if isinstance(value, str) else default


@dataclass(frozen=True)
class Thread:
    id: int
    name: str


@dataclass(frozen=True)
class Frame:
    id: int
    name: str
    path: str  # the file, or "" when the adapter names none
    line: int
    column: int
    source_name: str  # what to call the source when there is no file


@dataclass(frozen=True)
class Scope:
    name: str
    reference: int
    expensive: bool


@dataclass(frozen=True)
class Variable:
    name: str
    value: str
    type: str
    reference: int  # not 0 when it has children that can be asked for


def threads(body: Any) -> list[Thread]:
    found: list[Thread] = []
    for item in as_list(as_dict(body).get("threads")):
        entry = as_dict(item)
        if isinstance(entry.get("id"), int):
            number = _int(entry.get("id"))
            found.append(Thread(number, _str(entry.get("name"), f"thread {number}")))
    return found


def frames(body: Any) -> list[Frame]:
    found: list[Frame] = []
    for item in as_list(as_dict(body).get("stackFrames")):
        entry = as_dict(item)
        source = as_dict(entry.get("source"))
        path = _str(source.get("path"))
        found.append(
            Frame(
                _int(entry.get("id")),
                _str(entry.get("name"), "?"),
                path,
                _int(entry.get("line")),
                _int(entry.get("column"), 1),
                _str(source.get("name")) or (path.replace("\\", "/").rsplit("/", 1)[-1]),
            )
        )
    return found


def scopes(body: Any) -> list[Scope]:
    found: list[Scope] = []
    for item in as_list(as_dict(body).get("scopes")):
        entry = as_dict(item)
        found.append(
            Scope(
                _str(entry.get("name"), "Variables"),
                _int(entry.get("variablesReference")),
                entry.get("expensive") is True,
            )
        )
    return found


def variables(body: Any) -> list[Variable]:
    found: list[Variable] = []
    for item in as_list(as_dict(body).get("variables")):
        entry = as_dict(item)
        found.append(
            Variable(
                _str(entry.get("name"), "?"),
                _str(entry.get("value")),
                _str(entry.get("type")),
                _int(entry.get("variablesReference")),
            )
        )
    return found
