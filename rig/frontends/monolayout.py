"""Monospace layout of lines of runs, in character cells.

The reference layout: it wraps, measures wide characters, scrolls, and
answers every `layout.*` request (ENGINE 4.4).  The terminal frontend draws
its result, and the headless test client uses it to say what would be
displayed.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, cast

from rig.frontends.model import ViewModel
from rig.text.graphemes import cluster_width

_iter_graphemes: Any = unicodedata.iter_graphemes  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownVariableType]


def text_cells(text: str) -> list[tuple[str, int]]:
    """TEXT as what is drawn in each place, with the columns each takes.
    Clusters that take no column are left out."""
    cells: list[tuple[str, int]] = []
    for g in _iter_graphemes(text):
        cluster = text[g.start : g.end]
        width = cluster_width(cluster)
        if width > 0:
            cells.append((cluster, width))
    return cells


@dataclass(slots=True)
class Cell:
    offset: int | None  # code point offset in the line; None for virtual text
    length: int  # code points of buffer text this cell covers
    text: str
    width: int
    face: int


def below_rows(sent: Any, width: int) -> list[tuple[list[Cell], int]]:
    """The rows of the blocks that are drawn below a line, each (its cells,
    the face of the whole row).  A row of text that is wider than WIDTH is
    wrapped.  An image is one row that says what it is."""
    rows: list[tuple[list[Cell], int]] = []
    blocks: list[Any] = cast("list[Any]", sent) if isinstance(sent, list) else []
    for item in blocks:
        if not isinstance(item, dict):
            continue
        block = cast("dict[str, Any]", item)
        if block.get("t") == "image":
            note = f"[{block.get('alt') or 'image'}]"
            cells = [Cell(None, 0, cluster, wide, 0) for cluster, wide in text_cells(note)]
            rows.append((cells[: max(1, width)], 0))
            continue
        if block.get("t") != "text":
            continue
        face = block.get("face", 0)
        face = face if isinstance(face, int) else 0
        for runs in cast("list[list[list[Any]]]", block.get("rows", [])):
            cells: list[Cell] = []
            col = 0
            for run in runs:
                if len(run) > 2:
                    continue  # a button, such as the one that copies an answer: not a key
                text, run_face = run[0], run[1]
                run_face = run_face if isinstance(run_face, int) else 0
                for cluster, wide in text_cells(str(text)):
                    if cells and col + wide > width:
                        rows.append((cells, face))
                        cells = []
                        col = 0
                    cells.append(Cell(None, 0, cluster, wide, run_face))
                    col += wide
            rows.append((cells, face))
    return rows


def pinned_scopes(
    scopes: Sequence[Sequence[Any]],
    limit: int,
    top: Callable[[int], float],
    bottom: Callable[[int], float],
) -> list[int]:
    """Which of SCOPES sticky scroll pins (FRONTEND 5.7), as indices, in the
    order of their rows.  Each scope begins [first line, last line]; TOP and
    BOTTOM give, in rows below the top of the view, where a line's first row
    is and where the row after its last is.

    A scope is pinned in the next free row when its first line has begun to
    go above that row and its last line reaches below the row's top.  In
    whole rows a row that is pushed out is gone at once."""
    found: list[int] = []
    for index, scope in enumerate(scopes):
        slot = len(found)
        if slot >= limit:
            break
        if top(int(scope[0])) < slot and bottom(int(scope[1])) > slot:
            found.append(index)
    return found


@dataclass(slots=True)
class Row:
    line: int
    index: int  # which row of its line
    cells: list[Cell]
    start: int  # offset of the first buffer character on this row
    end: int  # offset just after the last
    last: bool  # the final row of the line's text
    # A row of a block that is drawn below the line (ENGINE 4.3).  It is not
    # text: no position is on it, and a cursor steps over it.
    below: bool = False
    face: int = 0  # the face of the whole of a row that is BELOW
    # The first line of a scope, pinned at the top of the view by sticky
    # scroll (FRONTEND 5.7).  It is over the text, and no position is on it.
    pinned: bool = False


class MonoView:
    """Layout state for one view at a given size."""

    def __init__(self, model: ViewModel, width: int, height: int) -> None:
        self.model = model
        self.width = width
        self.height = height
        self._cache: dict[int, tuple[int, int, list[Row]]] = {}
        # Lines whose rows were asked for but are not held: the layout guessed.
        self.missing: set[int] = set()

    def resize(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self._cache.clear()

    # -- gutter -------------------------------------------------------------

    def _gutter_columns(self) -> list[tuple[str, str, int]]:
        columns: list[tuple[str, str, int]] = []
        for column in self.model.info.get("gutter", []):
            if column.get("side", "left") != "left":
                continue
            if column.get("kind") == "numbers":
                width = max(2, len(str(self.model.line_count))) + 1
            else:
                width = int(column.get("width", 1)) + 1
            columns.append((column["id"], column.get("kind", "marks"), width))
        return columns

    @property
    def gutter_width(self) -> int:
        return sum(width for _, _, width in self._gutter_columns())

    @property
    def text_width(self) -> int:
        return max(1, self.width - self.gutter_width)

    def gutter_cells(self, row: Row) -> list[tuple[str, int | None]]:
        """The gutter of ROW, a column at a time: (its text, the face of the
        mark in it, or None for the face the gutter has)."""
        parts: list[tuple[str, int | None]] = []
        line = self._scope_line(row.line) if row.pinned else self.model.line(row.line)
        marks: dict[str, Any] = line[0].get("gutter", {}) if line is not None else {}
        for column_id, kind, width in self._gutter_columns():
            if row.index != 0:
                parts.append((" " * width, None))
            elif kind == "numbers":
                parts.append((str(row.line).rjust(width - 1) + " ", None))
            else:
                mark = marks.get(column_id)
                text = (str(mark[0]) if mark else "").ljust(width - 1)[: width - 1] + " "
                face = mark[1] if mark and len(mark) > 1 and isinstance(mark[1], int) else None
                parts.append((text, face))
        return parts

    def gutter_text(self, row: Row) -> str:
        return "".join(text for text, _ in self.gutter_cells(row))

    # -- rows ---------------------------------------------------------------

    def rows(self, number: int) -> list[Row]:
        """The visual rows of line NUMBER.  A line that is not held is one empty row."""
        line = self.model.line(number)
        if line is None:
            if 1 <= number <= self.model.line_count:
                self.missing.add(number)
            return [Row(number, 0, [], 0, 0, True)]
        if line[0].get("hidden"):
            return []  # inside a closed fold (ENGINE 4.3): it has no rows
        cached = self._cache.get(number)
        text_width = self.text_width
        if cached is not None and cached[0] == id(line) and cached[1] == text_width:
            return cached[2]
        rows = self._laid_out(number, line, bool(self.model.info.get("wrap", True)))
        if len(self._cache) > 4096:
            self._cache.clear()
        self._cache[number] = (id(line), self.text_width, rows)
        return rows

    def _laid_out(self, number: int, line: list[Any], wrap: bool) -> list[Row]:
        """The rows of LINE, which is line NUMBER as it was sent."""
        text_width = self.text_width
        tab = max(1, int(self.model.info.get("tab_width", 8)))
        rows: list[Row] = []
        cells: list[Cell] = []
        col = 0
        start = 0
        position = 0  # buffer offset reached so far
        attrs: dict[str, Any] = line[0]
        # Paragraph attributes (ENGINE 4.3).  A terminal can indent and align;
        # spacing before and after a line needs fractions of a row and is not drawn.
        indent = max(0, min(int(attrs.get("indent", 0)), text_width - 1))
        text_width -= indent
        for run in line[1]:
            if len(run) == 2:  # an inline object: its description, or a placeholder
                offset, face = run[0], 0
                # A picture's description, or a PDF's name.
                alt = str(run[1].get("alt") or run[1].get("name") or "")
                text = f"[{alt}]" if alt else "\u25af"
                width = sum(cluster_width(text[g.start : g.end]) for g in _iter_graphemes(text))
                covers = int(run[1].get("covers", 0))
                if wrap and cells and col + width > text_width:
                    rows.append(Row(number, len(rows), cells, start, position, False))
                    cells, col, start = [], 0, position
                cells.append(Cell(offset, covers, text, width, face))
                col += width
                position = offset + covers
                continue
            offset, text, face = run
            at = offset
            for g in _iter_graphemes(text):
                cluster = text[g.start : g.end]
                if cluster == "\t":
                    width = tab - (col % tab)
                    shown = " " * width
                else:
                    width = cluster_width(cluster)
                    shown = cluster
                if wrap and cells and col + width > text_width:
                    rows.append(Row(number, len(rows), cells, start, position, False))
                    cells, col, start = [], 0, position
                    if cluster == "\t":
                        width = tab
                        shown = " " * width
                length = len(cluster) if at is not None else 0
                cells.append(Cell(at, length, shown, width, face))
                col += width
                if at is not None:
                    at += len(cluster)
                    position = at
        rows.append(Row(number, len(rows), cells, start, position, True))
        text_rows = len(rows)
        align = attrs.get("align")
        if indent or align in ("center", "right"):
            for row in rows[:text_rows]:
                used = sum(cell.width for cell in row.cells)
                slack = max(0, text_width - used)
                pad = indent + (
                    slack if align == "right" else slack // 2 if align == "center" else 0
                )
                if pad:
                    row.cells.insert(0, Cell(None, 0, " " * pad, pad, 0))
        for cells, face in below_rows(attrs.get("below"), self.text_width):
            rows.append(Row(number, len(rows), cells, position, position, False, True, face))
        return rows

    def _clamp_top(self) -> None:
        m = self.model
        m.top_line = max(1, min(m.top_line, m.line_count))
        # A hidden line cannot be the one at the top: the line that hides it is.
        while m.top_line > 1 and not self.rows(m.top_line):
            m.top_line -= 1
        m.top_row = max(0, min(m.top_row, len(self.rows(m.top_line)) - 1))

    def _step(self, line: int, row: int, count: int, *, text: bool = False) -> tuple[int, int, int]:
        """Move COUNT rows from (LINE, ROW).  Returns (line, row, rows not moved).

        With TEXT, only rows of text are counted and arrived at, as a cursor
        moves: the rows of a block below a line are stepped over."""
        total = self.model.line_count
        while count > 0:
            if row + 1 < len(self.rows(line)):
                row += 1
            else:
                # The next line that has rows: a hidden line has none.
                below = line + 1
                while below <= total and not self.rows(below):
                    below += 1
                if below > total:
                    break
                line, row = below, 0
            if not (text and self.rows(line)[row].below):
                count -= 1
        while count < 0:
            if row > 0:
                row -= 1
            else:
                above = line - 1
                while above >= 1 and not self.rows(above):
                    above -= 1
                if above < 1:
                    break
                line, row = above, len(self.rows(above)) - 1
            if not (text and self.rows(line)[row].below):
                count += 1
        if text:
            rows = self.rows(line)
            while row > 0 and rows[row].below:
                row -= 1  # the text ended in a block: its last row of text
        return line, row, count

    def visible(self) -> list[Row | None]:
        """Exactly `height` entries: the rows on screen, None past the end of the text."""
        self._clamp_top()
        m = self.model
        out: list[Row | None] = []
        line, row = m.top_line, m.top_row
        while len(out) < self.height and line <= m.line_count:
            rows = self.rows(line)
            out.extend(rows[row : row + self.height - len(out)])
            line, row = line + 1, 0
        out.extend([None] * (self.height - len(out)))
        return out

    # -- sticky scroll (FRONTEND 5.7) ------------------------------------------

    def _scope_line(self, number: int) -> list[Any] | None:
        """Line NUMBER as it came with the scope that starts on it."""
        for scope in self.model.scopes:
            if scope[0] == number:
                return scope[3]
        return None

    def pinned(self) -> list[Row]:
        """The rows that sticky scroll pins over the top of the view: the
        first line of each scope that encloses the first row that they leave
        uncovered.  At most a quarter of the rows of the view are pinned."""
        scopes = self.model.scopes
        limit = min(int(self.model.info.get("sticky", 0)), self.height // 4)
        if limit <= 0 or not scopes:
            return []
        # Where each line that has a row on screen is: (the row of its first
        # row, which is above the screen if it is negative, the row after its last).
        places: dict[int, tuple[int, int]] = {}
        for y, row in enumerate(self.visible()):
            if row is not None and row.line not in places:
                top = y - row.index
                places[row.line] = (top, top + len(self.rows(row.line)))
        if not places:
            return []
        first_line, last_line = min(places), max(places)

        def top_of(line: int) -> float:
            if line in places:
                return places[line][0]
            # A line between them has no rows, and nothing is pinned for it.
            return float("-inf") if line < first_line else float("inf")

        def hidden(line: int) -> bool:
            held = self.model.line(line)
            return held is not None and bool(held[0].get("hidden"))

        def bottom_of(line: int) -> float:
            # A hidden line has no rows: the scope ends, on screen, with the
            # last line before it that has some.  That holds below the last
            # row on screen too, where a closed scope at the end of the text
            # would otherwise seem to go on.
            while line not in places and line > first_line and hidden(line):
                line -= 1
            if line in places:
                return places[line][1]
            return float("inf") if line > last_line else float("-inf")

        found: list[Row] = []
        for index in pinned_scopes(scopes, limit, top_of, bottom_of):
            number, line = int(scopes[index][0]), scopes[index][3]
            row = self._laid_out(number, line, False)[0]
            row.pinned = True
            found.append(row)
        return found

    def shown(self) -> list[Row | None]:
        """The rows as they are drawn: the pinned rows, then the rows of
        `visible` that they do not cover."""
        visible = self.visible()
        pinned = self.pinned()
        return [*pinned, *visible[len(pinned) :]]

    def uncovered(self) -> list[Row | None]:
        """The rows of `visible` that no pinned row is over."""
        visible = self.visible()
        return visible[len(self.pinned()) :]

    def viewport(self) -> tuple[int, int, int]:
        # The first line is the first that can be seen: one under the pinned rows cannot.
        rows = [r for r in self.uncovered() if r is not None]
        first = rows[0].line if rows else 1
        last = rows[-1].line if rows else 1
        return first, last, self.height

    def scroll_rows(self, count: int) -> None:
        self._clamp_top()
        m = self.model
        m.top_line, m.top_row, _ = self._step(m.top_line, m.top_row, count)

    # -- positions ----------------------------------------------------------

    def locate(self, line: int, offset: int) -> tuple[int, int]:
        """(row index within the line, column) of OFFSET in LINE."""
        rows = self.rows(line)
        for row in rows:
            if offset < row.end or row.last:
                col = 0
                for cell in row.cells:
                    if cell.offset is not None and cell.offset >= offset:
                        break
                    col += cell.width
                return row.index, col
        return 0, 0

    def offset_at(self, row: Row, col: float) -> int:
        """The offset of the character at column COL of ROW, or the row's end."""
        x = 0
        last_real: Cell | None = None
        for cell in row.cells:
            if cell.offset is not None:
                if x + cell.width > col:
                    return cell.offset
                last_real = cell
            x += cell.width
        if row.last or last_real is None or last_real.offset is None:
            return row.end
        return last_real.offset  # stay on this row instead of spilling to the next

    def reveal(self, line: int, offset: int, align: str) -> None:
        self._clamp_top()
        m = self.model
        if align == "end":
            # The end of the text in view (a terminal's screen, TERMINAL 6).
            line, offset, align = m.line_count, 0, "bottom"
        line = max(1, min(line, m.line_count))
        row, _ = self.locate(line, offset)
        if align == "nearest":
            uncovered = [shown for shown in self.uncovered() if shown is not None]
            for shown in uncovered:
                if shown.line == line and shown.index == row:
                    return
            # Above the first row that can be seen, which a row under the pinned rows is.
            first = (uncovered[0].line, uncovered[0].index) if uncovered else (line, row)
            align = "top" if (line, row) < first else "bottom"
        back = {"top": 0, "center": self.height // 2, "bottom": self.height - 1}.get(align, 0)
        m.top_line, m.top_row, _ = self._step(line, row, -back)
        # The row must not be left under the pinned rows.  How many are pinned
        # depends on where the view is, so it is moved down until it is clear:
        # `top` is then directly below them.
        for _ in range(self.height):
            covered = len(self.pinned())
            at = next(
                (
                    y
                    for y, shown in enumerate(self.visible())
                    if shown is not None and shown.line == line and shown.index == row
                ),
                None,
            )
            if at is None or at >= covered:
                break
            before = (m.top_line, m.top_row)
            m.top_line, m.top_row, _ = self._step(line, row, -covered)
            if (m.top_line, m.top_row) == before:
                break  # at the top of the text: nothing above it to pin

    def apply_pending_reveal(self) -> None:
        pending = self.model.pending_reveal
        if pending is not None:
            self.model.pending_reveal = None
            self.reveal(*pending)

    def cursor_cell(self, line: int, offset: int) -> tuple[int, int] | None:
        """(screen row, screen column) of a position, or None if it is not on screen."""
        row, col = self.locate(line, offset)
        covered = len(self.pinned())
        for y, shown in enumerate(self.visible()):
            if shown is not None and shown.line == line and shown.index == row:
                # A position under a pinned row is not on screen.
                return (y, self.gutter_width + col) if y >= covered else None
        return None

    # -- layout.* requests (ENGINE 4.4) -------------------------------------

    def move(self, positions: list[list[Any]], unit: str, count: int) -> list[list[Any]]:
        if unit == "page":
            # A page is what can be seen, less a row: the pinned rows cover text.
            count *= max(1, self.height - 1 - len(self.pinned()))
            self.scroll_rows(count)
        results: list[list[Any]] = []
        for line, offset, goal in positions:
            line = max(1, min(int(line), self.model.line_count))
            row, col = self.locate(line, int(offset))
            x = col if goal is None else goal
            new_line, new_row, _ = self._step(line, row, count, text=True)
            results.append([new_line, self.offset_at(self.rows(new_line)[new_row], x), x])
        return results

    def scroll(self, position: list[Any], count: int) -> list[Any]:
        """Scroll COUNT rows.  Returns POSITION, or, if its row is no longer
        on screen, the position at its goal on the nearest row that is."""
        self.scroll_rows(count)
        line, offset, goal = position
        line = max(1, min(int(line), self.model.line_count))
        row, col = self.locate(line, int(offset))
        # A cursor is put on a row of text: the rows of a block are not text.
        # Nor is it put under a pinned row.
        shown = [r for r in self.uncovered() if r is not None and not r.below]
        if not shown or any(r.line == line and r.index == row for r in shown):
            return [line, int(offset), goal]
        x = col if goal is None else goal
        target = shown[0] if (line, row) < (shown[0].line, shown[0].index) else shown[-1]
        return [target.line, self.offset_at(target, x), x]

    def line_edge(self, line: int, offset: int, which: str) -> list[int]:
        row = self.rows(line)[self.locate(line, offset)[0]]
        if which == "start":
            return [line, row.start]
        return [line, self.offset_at(row, float("inf"))]

    def rect(self, line: int, offset: int) -> dict[str, int] | None:
        cell = self.cursor_cell(line, offset)
        if cell is None:
            return None
        return {"x": cell[1], "y": cell[0], "width": 1, "height": 1}

    # -- for tests and the terminal -----------------------------------------

    def render(self) -> list[str]:
        """The rows on screen as plain text, gutter included."""
        out: list[str] = []
        for row in self.shown():
            if row is None:
                out.append("")
                continue
            text = self.gutter_text(row) + "".join(c.text for c in row.cells)
            if row.pinned:
                text = text[: self.width]  # a pinned row is cut at the edge, never wrapped
            out.append(text.rstrip())
        return out
