"""The text of a notebook buffer: the sources of the cells, with a marker
line before each (doc/NOTEBOOKS.md section 3).

    # %% [markdown] k7.1
    # A title
    # %% [code] k7.2
    print(6 * 7)

The text decides which cells there are.  Everything here is a pure function
of text, and lines are numbered from 1 as a buffer numbers them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

KINDS = ("code", "markdown", "raw")
PREFIX = "# %%"
# A handle is what `Notebook` gives a cell: a tag for the notebook, a dot and
# a number.  Any word is taken here, so that a marker that was typed by hand
# starts a cell too.
MARKER = re.compile(r"# %% \[(code|markdown|raw)\](?: ([A-Za-z0-9_.\-]+))?[ \t]*\Z")


@dataclass(frozen=True)
class Cell:
    kind: str
    handle: str  # "" for a marker with none, and for text above the first marker
    marker: int  # the line of the marker, or 0 for text above the first marker
    first: int  # the first line of the source
    last: int  # the last line of the source; less than FIRST when there is none
    source: str

    @property
    def start(self) -> int:
        """The first line that belongs to the cell: its marker, if it has one."""
        return self.marker or self.first

    @property
    def end(self) -> int:
        """The last line that belongs to the cell."""
        return max(self.last, self.start)


def marker(kind: str, handle: str = "") -> str:
    """The marker line of a cell."""
    return f"{PREFIX} [{kind}] {handle}" if handle else f"{PREFIX} [{kind}]"


def is_marker(line: str) -> bool:
    return line.startswith(PREFIX) and MARKER.match(line) is not None


def has_marker(source: str) -> bool:
    """Whether a line of SOURCE would be taken for a marker."""
    return PREFIX in source and any(is_marker(line) for line in source.split("\n"))


def parse(text: str) -> list[Cell]:
    """The cells of TEXT, in order."""
    lines = text.split("\n")
    marks: list[tuple[int, str, str]] = []
    for number, line in enumerate(lines, 1):
        if line.startswith(PREFIX):
            match = MARKER.match(line)
            if match is not None:
                marks.append((number, match.group(1), match.group(2) or ""))
    cells: list[Cell] = []
    first_mark = marks[0][0] if marks else len(lines) + 1
    if first_mark > 1 and (marks or text):
        cells.append(Cell("code", "", 0, 1, first_mark - 1, "\n".join(lines[: first_mark - 1])))
    for index, (number, kind, handle) in enumerate(marks):
        after = marks[index + 1][0] if index + 1 < len(marks) else len(lines) + 1
        cells.append(
            Cell(kind, handle, number, number + 1, after - 1, "\n".join(lines[number : after - 1]))
        )
    return cells


def text_of(cells: list[tuple[str, str, str]]) -> str:
    """The text for cells that are each (kind, handle, source)."""
    lines: list[str] = []
    for kind, handle, source in cells:
        lines.append(marker(kind, handle))
        lines.append(source)
    return "\n".join(lines)


def cell_at(cells: list[Cell], line: int) -> int | None:
    """The index in CELLS of the cell that LINE belongs to."""
    low, high = 0, len(cells) - 1
    while low <= high:
        middle = (low + high) // 2
        cell = cells[middle]
        if line < cell.start:
            high = middle - 1
        elif line > cell.end:
            low = middle + 1
        else:
            return middle
    return None
