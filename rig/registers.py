"""Registers (ENGINE 7.6): places with a one-character name that hold text or a position."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from rig.clipboard import Entry
from rig.errors import RigError
from rig.stability import provisional
from rig.text.marker import Marker

if TYPE_CHECKING:
    from rig.text.buffer import Buffer


@provisional("0.1")
@dataclass(eq=False)
class Position:
    """A place in a buffer.  The marker moves with the text."""

    marker: Marker
    file: Path | None  # the file the buffer visited, to go back to if the buffer is killed

    @property
    def buffer(self) -> Buffer:
        return self.marker.buffer

    @property
    def pos(self) -> int:
        return self.marker.pos


@provisional("0.1")
class Registers:
    """What each register holds: an `Entry` of text, or a `Position`."""

    def __init__(self) -> None:
        self.entries: dict[str, Entry | Position] = {}

    @staticmethod
    def check(name: str) -> str:
        if len(name) != 1 or name.isspace():
            raise RigError("A register is named by one character")
        return name

    def set_text(self, name: str, pieces: list[str]) -> Entry:
        """Put PIECES, the text of each selection, in the register NAME."""
        entry = Entry(list(pieces), source="register")
        self.entries[self.check(name)] = entry
        return entry

    def set_position(self, name: str, buffer: Buffer, pos: int) -> Position:
        position = Position(Marker(buffer, pos), buffer.file)
        self.entries[self.check(name)] = position
        return position

    def get(self, name: str) -> Entry | Position:
        found = self.entries.get(self.check(name))
        if found is None:
            raise RigError(f"Register {name} is empty")
        return found

    def remove(self, name: str) -> None:
        self.entries.pop(name, None)

    def names(self) -> list[str]:
        return sorted(self.entries)
