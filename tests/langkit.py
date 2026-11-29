"""What the language tests share: highlighting a piece of text in a mode,
in this process, and saying what got which face."""

from __future__ import annotations

from rig import modes
from rig.text.buffer import Buffer


def buffer_in(mode: str, text: str) -> Buffer:
    found = modes.lookup(mode)
    assert found is not None, f"no mode called {mode}"
    buffer = Buffer(f"sample-{mode}", text)
    buffer.set_mode(found)
    return buffer


def faces(mode: str, text: str) -> list[list[tuple[str, str]]]:
    """For each line of TEXT in MODE: the pieces that have a face, with it."""
    buffer = buffer_in(mode, text)
    highlighter = buffer.locals["_highlighter"]
    lines: list[list[tuple[str, str]]] = []
    for line in range(1, buffer.line_count + 1):
        start, end = buffer.line_start(line), buffer.line_end(line)
        found = sorted(highlighter(buffer, start, end))
        lines.append([(buffer[a:b], face) for a, b, face, _ in found])
    return lines


def face_of(mode: str, text: str, piece: str) -> str | None:
    """The face PIECE has in TEXT (its first appearance with one), or None."""
    for line in faces(mode, text):
        for found, face in line:
            if found == piece:
                return face
    return None


def mode_of(filename: str, first_line: str = "") -> str:
    """The name of the mode a file called FILENAME is given."""
    return modes.mode_for(filename, first_line).name
