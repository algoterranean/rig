"""Standard commands on whole lines: joining, moving, copying, sorting,
filling and cleaning (ENGINE 7.8).

A command that takes a `Selection` runs once for each selection, and two
cursors on one line would then move or copy that line twice.  These commands
take none: they collect the lines of all the selections first, and then edit
from the bottom up, so that the line numbers above an edit stay right.
"""

from __future__ import annotations

from typing import Annotated, Any

from rig import autosave
from rig.commands import Prefix, RawPrefix, command
from rig.editor import ed
from rig.errors import RigError
from rig.modes import ProgMode
from rig.options import Option
from rig.selection import Selection
from rig.text import transform
from rig.text.buffer import Buffer, before_save

Option(
    "trim_trailing_whitespace",
    bool,
    False,
    "Remove spaces and tabs at the ends of lines when a buffer is saved.",
    project=True,
    group="Editor",
)


def touched(buffer: Buffer, sel: Selection) -> tuple[int, int]:
    """The first and last lines that SEL touches.  A selection that ends at
    the start of a line does not touch that line."""
    first, last = buffer.line_of(sel.start), buffer.line_of(sel.end)
    if last > first and sel.end == buffer.line_start(last):
        last -= 1
    return first, last


def blocks(view: Any, *, adjacent: bool = False) -> list[tuple[int, int]]:
    """The lines that the selections of VIEW touch, as (first, last) pairs in
    buffer order.  Blocks that share a line are one block, and with ADJACENT
    so are blocks with no line between them."""
    buffer = view.buffer
    out: list[tuple[int, int]] = []
    for sel in view.selections:
        first, last = touched(buffer, sel)
        if out and first <= out[-1][1] + (1 if adjacent else 0):
            out[-1] = (out[-1][0], max(out[-1][1], last))
        else:
            out.append((first, last))
    return out


def _place(view: Any, ranges: list[tuple[int, int]], primary: int) -> None:
    """Put the selections of VIEW at RANGES after an edit that replaced the
    text they were in."""
    clamp = view.buffer.clamp
    view.selections.set([(clamp(a), clamp(h)) for a, h in ranges], primary)
    view.selections.extending = False


# -- joining ---------------------------------------------------------------------


@command
def join_lines() -> None:
    """Join the cursor's line to the next one, or all the lines of a
    selection.  One space is left at each join, and none after an opening
    bracket or before a closing one."""
    view = ed.view
    buffer = view.buffer
    brackets = buffer.syntax.table.brackets
    spans: list[tuple[int, int]] = []
    cursors: list[tuple[Selection, int]] = []  # an empty selection, and its line
    for sel in view.selections:
        first, last = touched(buffer, sel)
        if sel.empty:
            cursors.append((sel, first))
        last = min(buffer.line_count, max(last, first + 1))
        if spans and first <= spans[-1][1]:
            spans[-1] = (spans[-1][0], max(spans[-1][1], last))
        else:
            spans.append((first, last))
    joins: dict[int, Any] = {}  # the line that was joined to the next: where they meet
    for first, last in reversed(spans):
        for line in range(last - 1, first - 1, -1):
            left, right = buffer.line_text(line), buffer.line_text(line + 1)
            kept, rest = left.rstrip(" \t"), right.lstrip(" \t")
            start = buffer.line_start(line) + len(kept)
            end = buffer.line_start(line + 1) + len(right) - len(rest)
            buffer.replace(start, end, transform.join_gap(kept, rest, brackets))
            joins[line] = buffer.marker(start)
    for sel, line in cursors:
        if line in joins:
            sel.select(joins[line].pos, joins[line].pos)
    for marker in joins.values():
        marker.detach()
    if not joins:
        ed.message("There is no line below to join")
    view.selections.extending = False


# -- moving and copying ------------------------------------------------------------


def _move_lines(direction: int) -> None:
    view = ed.view
    buffer = view.buffer
    ranges = view.selections.ranges()
    primary = view.selections.primary_index
    moved = False
    # A block changes places with the line beside it, and no two blocks have
    # the same line beside them, so the order of the edits does not matter.
    for first, last in blocks(view, adjacent=True):
        start, end = buffer.line_start(first), buffer.line_end(last)
        if direction < 0:
            if first == 1:
                continue
            above = buffer.line_start(first - 1)
            text = buffer[start:end] + "\n" + buffer[above : start - 1]
            buffer.replace(above, end, text)
            delta = above - start
        else:
            if last == buffer.line_count:
                continue
            below = buffer.line_end(last + 1)
            text = buffer[end + 1 : below] + "\n" + buffer[start:end]
            buffer.replace(start, below, text)
            delta = below - end
        moved = True
        ranges = [
            (a + delta, h + delta) if start <= min(a, h) <= end else (a, h) for a, h in ranges
        ]
    if moved:
        _place(view, ranges, primary)
    else:
        ed.message("There is no line to move past")


@command
def move_line_up() -> None:
    """Move the cursor's line, or every line that a selection touches, above
    the line before it."""
    _move_lines(-1)


@command
def move_line_down() -> None:
    """Move the cursor's line, or every line that a selection touches, below
    the line after it."""
    _move_lines(1)


@command
def duplicate_line(n: Annotated[int, Prefix()] = 1) -> None:
    """Copy the cursor's line, or every line that a selection touches, below
    itself, N times.  The cursors go to the last copy.  The kill ring is not
    changed."""
    view = ed.view
    buffer = view.buffer
    n = max(1, n)
    ranges = view.selections.ranges()
    primary = view.selections.primary_index
    spans = [(buffer.line_start(first), buffer.line_end(last)) for first, last in blocks(view)]
    # From the bottom up, so that the positions of the blocks above stay right.
    for start, end in reversed(spans):
        added = ("\n" + buffer[start:end]) * n
        buffer.insert(end, added)
        ranges = [
            (a + len(added), h + len(added)) if min(a, h) >= start else (a, h) for a, h in ranges
        ]
    _place(view, ranges, primary)


@command
def transpose_lines() -> None:
    """Swap the cursor's line with the line before it, and move to the line
    after both.  On the first line, swap it with the second."""
    view = ed.view
    buffer = view.buffer
    # Each line once, however many cursors are on it, and from the top: with
    # cursors on lines next to one another, the line above is carried past both.
    lines = sorted({max(2, buffer.line_of(sel.head.pos)) for sel in view.selections})
    lines = [line for line in lines if line <= buffer.line_count]
    if not lines:
        return
    cursors = [(sel, max(2, buffer.line_of(sel.head.pos))) for sel in view.selections]
    for line in lines:
        above, start, end = (
            buffer.line_start(line - 1),
            buffer.line_start(line),
            buffer.line_end(line),
        )
        buffer.replace(above, end, buffer[start:end] + "\n" + buffer[above : start - 1])
    # A swap changes no line's number, so the line after each pair is where it was.
    for sel, line in cursors:
        after = buffer.line_start(line + 1) if line < buffer.line_count else len(buffer)
        sel.select(after, after)
    view.selections.extending = False


# -- sorting ---------------------------------------------------------------------


def _sort(prefix: Any, **how: bool) -> None:
    view = ed.view
    buffer = view.buffer
    if all(sel.empty for sel in view.selections):
        raise RigError("Select the lines to sort")
    ranges: list[tuple[int, int]] = []
    found = blocks(view)
    at = buffer.line_of(view.selections.primary.start)
    primary = next((i for i, (first, last) in enumerate(found) if first <= at <= last), 0)
    spans = [(buffer.line_start(first), buffer.line_end(last)) for first, last in found]
    for start, end in reversed(spans):
        old = buffer[start:end]
        new = "\n".join(transform.sort_lines(old.split("\n"), reverse=prefix is not None, **how))
        if new != old:
            buffer.replace(start, end, new)
        shift = len(new) - len(old)
        ranges = [(start, start + len(new))] + [(a + shift, h + shift) for a, h in ranges]
    # One selection for each block of lines, over the whole of the lines.
    _place(view, ranges, primary)


@command
def sort_lines(prefix: Annotated[Any, RawPrefix] = None) -> None:
    """Sort the lines that each selection touches.  With a prefix argument,
    in reverse order."""
    _sort(prefix)


@command
def sort_lines_ignoring_case(prefix: Annotated[Any, RawPrefix] = None) -> None:
    """Sort the lines that each selection touches, with upper and lower case
    letters as the same.  With a prefix argument, in reverse order."""
    _sort(prefix, ignore_case=True)


@command
def sort_lines_by_number(prefix: Annotated[Any, RawPrefix] = None) -> None:
    """Sort the lines that each selection touches by the first number on
    each.  Lines with no number come first.  With a prefix argument, in
    reverse order."""
    _sort(prefix, numeric=True)


@command
def sort_lines_unique(prefix: Annotated[Any, RawPrefix] = None) -> None:
    """Sort the lines that each selection touches, and remove the lines that
    are repeated.  With a prefix argument, in reverse order."""
    _sort(prefix, unique=True)


# -- filling ---------------------------------------------------------------------


def _split(buffer: Buffer, line: int, comments: bool) -> tuple[str, str, str] | None:
    """LINE as (what begins it, the spaces after that, its text), or None for
    a line that is not part of anything to fill.  What begins a line is its
    indentation, and with COMMENTS also the marker of the line comment that
    is all the line holds."""
    text = buffer.line_text(line)
    body = text.lstrip(" \t")
    indent = text[: len(text) - len(body)]
    if not comments:
        return (indent, "", body.rstrip(" \t")) if body else None
    syntax = buffer.syntax
    for marker in sorted(syntax.table.line_comments, key=len, reverse=True):
        if not body.startswith(marker):
            continue
        if syntax.kind_at(buffer.line_start(line) + len(indent)) != "comment":
            return None  # the marker is inside a string
        end = len(marker)
        while end < len(body) and body[end] == marker[-1]:
            end += 1  # `///` and `;;;` are markers too
        rest = body[end:]
        words = rest.lstrip(" \t")
        return indent + body[:end], rest[: len(rest) - len(words)], words.rstrip(" \t")
    return None


def _paragraph(buffer: Buffer, line: int, comments: bool) -> tuple[int, int] | None:
    """The first and last lines of the paragraph that LINE is in.  A blank
    line ends a paragraph of plain text.  A comment's paragraph ends at a
    line that is not a comment with the same indentation and marker, and at
    a comment with no text."""
    here = _split(buffer, line, comments)
    if here is None or not here[2]:
        return None

    def member(number: int) -> bool:
        found = _split(buffer, number, comments)
        if found is None or not found[2]:
            return False
        return not comments or found[0] == here[0]

    first = last = line
    while first > 1 and member(first - 1):
        first -= 1
    while last < buffer.line_count and member(last + 1):
        last += 1
    return first, last


def _fill(buffer: Buffer, first: int, last: int, comments: bool, places: list[int]) -> list[int]:
    """Reflow lines FIRST to LAST, which are one paragraph.  Returns where
    each of PLACES, which are positions in the paragraph, is afterwards."""
    parts = [_split(buffer, n, comments) or ("", "", "") for n in range(first, last + 1)]
    lead = parts[0][0] + parts[0][1]
    rest = (parts[1][0] + parts[1][1]) if len(parts) > 1 else lead
    old = "\n".join(part[2] for part in parts)
    width = int(buffer.options.fill_column)
    tab = int(buffer.options.tab_width)
    lines = transform.fill(transform.words_of(old), width, lead, rest, tab)
    start, end = buffer.line_start(first), buffer.line_end(last)
    # The words alone, as they were and as they are now: a position is
    # found in the first and then in the second.
    new = "\n".join(text[len(lead if i == 0 else rest) :] for i, text in enumerate(lines))
    targets: list[int] = []
    for at in places:
        line, offset = buffer.line_offset(at)
        part = parts[line - first]
        inside = max(0, min(offset - len(part[0]) - len(part[1]), len(part[2])))
        before = sum(len(p[2]) + 1 for p in parts[: line - first]) + inside
        place = transform.place_after_filling(old, new, before)
        row = new.count("\n", 0, place)
        column = place - (new.rfind("\n", 0, place) + 1)
        targets.append(
            start
            + sum(len(text) + 1 for text in lines[:row])
            + len(lead if row == 0 else rest)
            + column
        )
    filled = "\n".join(lines)
    if filled != buffer[start:end]:
        buffer.replace(start, end, filled)
    return targets


@command
def fill_paragraph() -> None:
    """Reflow the paragraph at the cursor, or each paragraph in the
    selection, so that no line is wider than `fill_column`.  In source code
    only a comment is reflowed, and its marker and indentation are kept on
    every line."""
    view = ed.view
    buffer = view.buffer
    comments = isinstance(buffer.mode, ProgMode)
    ranges = view.selections.ranges()
    primary = view.selections.primary_index
    found: list[tuple[int, int]] = []
    for first, last in blocks(view):
        line = first
        while line <= last:
            paragraph = _paragraph(buffer, line, comments)
            if paragraph is None:
                line += 1
                continue
            if not found or paragraph[0] > found[-1][1]:
                found.append(paragraph)
            line = paragraph[1] + 1
    if not found:
        raise RigError("No comment here to fill" if comments else "No paragraph here to fill")
    for first, last in reversed(found):
        start, end = buffer.line_start(first), buffer.line_end(last)
        before = len(buffer)
        # The ends of selections that are in the paragraph go where their text goes.
        inside = sorted({p for pair in ranges for p in pair if start <= p <= end})
        went = dict(zip(inside, _fill(buffer, first, last, comments, inside), strict=True))
        shift = len(buffer) - before

        def moved(p: int, went: dict[int, int] = went, end: int = end, shift: int = shift) -> int:
            return went.get(p, p + shift if p > end else p)

        ranges = [(moved(a), moved(h)) for a, h in ranges]
    _place(view, ranges, primary)


# -- trailing whitespace -----------------------------------------------------------


def trim(buffer: Buffer, start: int = 0, end: int | None = None) -> int:
    """Remove the spaces and tabs at the ends of the lines of BUFFER between
    START and END.  Returns how many lines were changed."""
    end = len(buffer) if end is None else end
    start, end = buffer.line_start(buffer.line_of(start)), buffer.line_end(buffer.line_of(end))
    runs = transform.trailing_whitespace(buffer[start:end])
    for low, high in reversed(runs):
        buffer.delete(start + low, start + high)
    return len(runs)


@command
def delete_trailing_whitespace() -> None:
    """Remove the spaces and tabs at the ends of the lines of each selection,
    or of the whole buffer when nothing is selected."""
    view = ed.view
    buffer = view.buffer
    if all(sel.empty for sel in view.selections):
        count = trim(buffer)
    else:
        spans = [(buffer.line_start(first), buffer.line_end(last)) for first, last in blocks(view)]
        count = sum(trim(buffer, start, end) for start, end in reversed(spans))
    if count:
        ed.message(f"Cleaned {count} line{'s' if count != 1 else ''}")
    else:
        ed.message("No trailing whitespace")


@before_save.add
def trim_on_save(buffer: Buffer) -> None:
    """Clean the buffer as it is saved, if `trim_trailing_whitespace` is set.
    A save that nobody asked for (`auto_save`) cleans nothing: it would take
    away the space that the user has just typed."""
    if buffer.locals.get(autosave.SAVING):
        return
    if not getattr(buffer.format, "trims", True):
        return  # the format keeps those spaces: a notebook's Markdown cells
    if buffer.options.get("trim_trailing_whitespace", False):
        trim(buffer)
