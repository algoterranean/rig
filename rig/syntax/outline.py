"""The outline of a buffer (ENGINE 5.9): the ranges that can be folded, and
the symbols.

`BufferSyntax.folds` and `BufferSyntax.symbols` answer from here.  A parse
tree answers through the queries `folds.scm` and `textobjects.scm`; without
one the answer comes from indentation, brackets and the mode's `definers`.
A mode with headings (a document) answers with them either way.

The functions of the first half take lines and numbers, and no buffer, so
that they can be tested as they are.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from rig.stability import provisional
from rig.syntax.scan import CODE, scan_line

if TYPE_CHECKING:
    from rig.syntax.tree import BufferTree
    from rig.text.buffer import Buffer

# What a symbol can be.  The list is fixed, so that "class" means the same in
# the outline of every language.
KINDS = (
    "function", "method", "class", "type", "module", "constant", "variable", "field",
    "section", "heading",
)  # fmt: skip
# The captures of `textobjects.scm` that are a symbol when their match also
# captures a `@name`.  A `@function` inside a `@class` is a method.  A unit
# that its match also captures as `@clause` is joined to the clauses of the
# same name next to it.
UNITS = frozenset(
    {"function", "class", "type", "module", "constant", "variable", "field", "section"}
)
# A line of (line, level, title): what `Mode.headings` returns.
Heading = tuple[int, int, str]

# What a definer's name is, where the face that the mode gives it does not say.
_DEFINER_KINDS = {
    "class": "class",
    "module": "module",
    "namespace": "module",
    "package": "module",
    "mod": "module",
}


@provisional("0.1")
@dataclass(frozen=True)
class Fold:
    """A range that can be folded.  FIRST stays on show; the lines after it,
    down to LAST, are hidden while the fold is closed."""

    first: int
    last: int


@provisional("0.1")
@dataclass(frozen=True)
class Symbol:
    """Something with a name: a function, a class, a heading."""

    name: str
    kind: str  # one of KINDS
    start: int  # the whole of it, as positions
    end: int
    at: int  # where its name is: where a jump goes
    parent: int | None  # the index, in the same list, of the symbol it is inside


# -- from lines alone ------------------------------------------------------------------------


def merge(folds: Iterable[Fold]) -> list[Fold]:
    """FOLDS in the order of their first lines, with one range for each
    first line: the longest.  A range that hides nothing is left out."""
    longest: dict[int, int] = {}
    for fold in folds:
        if fold.last > fold.first:
            longest[fold.first] = max(longest.get(fold.first, 0), fold.last)
    return [Fold(first, longest[first]) for first in sorted(longest)]


def indent_folds(indents: Sequence[int | None]) -> list[Fold]:
    """The blocks of lines that are indented under a line.  INDENTS has the
    indentation of each line, from the first, and None for a line that is
    blank (or is to count as one: the inside of a string).  A block runs to
    the last line that is indented more deeply than the line it is under.
    Blank lines inside it are part of it, and blank lines after it are not."""
    found: list[Fold] = []
    open_: list[tuple[int, int]] = []  # (line, indentation) of lines that may have a block
    last = 0  # the last line that was not blank
    for number, indent in enumerate(indents, start=1):
        if indent is None:
            continue
        while open_ and open_[-1][1] >= indent:
            first, _ = open_.pop()
            found.append(Fold(first, last))
        open_.append((number, indent))
        last = number
    found.extend(Fold(first, last) for first, _ in open_)
    return merge(found)


def bracket_folds(
    lines: Sequence[tuple[str, Sequence[tuple[int, str]]]], pairs: Sequence[tuple[str, str]]
) -> list[Fold]:
    """A range for each bracket that opens on one line and closes on a later
    one.  LINES has, for each line, its text and its brackets as (offset,
    character), those in strings and comments left out.  The closing line
    stays on show when the bracket is the first thing on it."""
    closers = {close: open_ for open_, close in pairs}
    openers = {open_ for open_, _ in pairs}
    found: list[Fold] = []
    pending: list[tuple[str, int]] = []  # (the bracket, its line)
    for number, (text, brackets) in enumerate(lines, start=1):
        for offset, bracket in brackets:
            if bracket in openers:
                pending.append((bracket, number))
            elif bracket in closers and pending and pending[-1][0] == closers[bracket]:
                _, first = pending.pop()
                leads = not text[:offset].strip()
                found.append(Fold(first, number - 1 if leads else number))
    return merge(found)


def heading_folds(
    headings: Sequence[Heading], line_count: int, blank: Sequence[bool] = ()
) -> list[Fold]:
    """A range for each heading: down to the line before the next heading of
    its level or a higher one, less the blank lines at its end.  BLANK says,
    for each line from the first, whether it is blank."""
    found: list[Fold] = []
    for index, (line, level, _title) in enumerate(headings):
        last = line_count
        for other, other_level, _ in headings[index + 1 :]:
            if other_level <= level:
                last = other - 1
                break
        while last > line and last <= len(blank) and blank[last - 1]:
            last -= 1
        found.append(Fold(line, last))
    return merge(found)


def with_parents(found: Iterable[tuple[str, str, int, int, int]]) -> list[Symbol]:
    """Symbols from (name, kind, start, end, at), in the order of the text,
    each with the nearest symbol before it that holds it as its parent.  A
    function whose parent is a class is a method."""
    ordered = sorted(found, key=lambda s: (s[2], -s[3]))
    symbols: list[Symbol] = []
    inside: list[int] = []  # indexes of the symbols that hold the place reached
    for name, kind, start, end, at in ordered:
        while inside and symbols[inside[-1]].end <= start:
            inside.pop()
        parent = inside[-1] if inside else None
        if kind == "function" and parent is not None and symbols[parent].kind == "class":
            kind = "method"
        symbols.append(Symbol(name, kind, start, end, at, parent))
        inside.append(len(symbols) - 1)
    return symbols


def depth_of(symbols: Sequence[Symbol], index: int) -> int:
    """How many symbols the one at INDEX is inside."""
    depth = 0
    parent = symbols[index].parent
    while parent is not None:
        depth += 1
        parent = symbols[parent].parent
    return depth


def symbol_at(symbols: Sequence[Symbol], pos: int) -> int:
    """The index of the innermost symbol that holds POS, or -1."""
    found = -1
    for index, symbol in enumerate(symbols):
        if symbol.start > pos:
            break
        if pos <= symbol.end:
            found = index
    return found


# -- from a buffer ---------------------------------------------------------------------------


def headings_of(buffer: Buffer) -> list[Heading]:
    """The headings that BUFFER's mode finds in it; none for most modes."""
    mode: Any = buffer.mode
    if mode is None:
        return []
    return list(mode.headings(buffer))


def _blank(buffer: Buffer) -> list[bool]:
    return [not buffer.line_text(n).strip() for n in range(1, buffer.line_count + 1)]


def fallback_folds(buffer: Buffer) -> list[Fold]:
    """The ranges that indentation and brackets give (no parse tree)."""
    syntax = buffer.syntax
    scanner = syntax.scanner
    table = syntax.table
    indents: list[int | None] = []
    scanned: list[tuple[str, Sequence[tuple[int, str]]]] = []
    for number in range(1, buffer.line_count + 1):
        text = buffer.line_text(number)
        state = scanner.state_at(number)
        # A line that starts inside a string or a comment is not indented
        # under anything: what is at its start is the string's.
        blank = not text.strip() or state != CODE
        indents.append(None if blank else syntax.indentation(number))
        scanned.append((text, scan_line(text, state, table).brackets))
    return merge([*indent_folds(indents), *bracket_folds(scanned, table.brackets)])


def tree_folds(buffer: Buffer, tree: BufferTree) -> list[Fold] | None:
    """The ranges that `folds.scm` captures as `@fold`, or None if the
    grammar has no such query or the tree is not there yet.  A match that
    also captures a `@fold.end` ends its range with that node."""
    matches = tree.matches("folds")
    if matches is None:
        return None
    # Each captured node once, with the end that its matches give it.  A
    # pattern with a `@fold.end` and a plain one may both capture a node, and
    # a node with several later parts is matched once for each: the earliest
    # end is the one meant, and it is used before the node's own end.
    nodes: dict[int, Any] = {}
    ends: dict[int, Any] = {}
    for captured in matches:
        stops = captured.get("fold.end")
        for node in captured.get("fold", ()):
            nodes[node.id] = node
            if stops and (node.id not in ends or stops[0].end_byte < ends[node.id].end_byte):
                ends[node.id] = stops[0]
    found: list[Fold] = []
    for key, node in nodes.items():
        end = ends.get(key, node)
        first, last = node.start_point[0] + 1, end.end_point[0] + 1
        if end.end_point[1] == 0:
            last -= 1  # it ends with the line before: its last line's end is its own
        elif end.child_count:
            # A closing token that begins the last line (`}`, `end`) stays on show.
            closer = end.child(end.child_count - 1)
            if not closer.is_named and closer.start_point[0] + 1 == last:
                before = buffer.store.slice(buffer.line_start(last), tree.pos(closer.start_byte))
                if not before.strip():
                    last -= 1
        found.append(Fold(first, min(last, buffer.line_count)))
    return merge(found)


def folds_of(buffer: Buffer) -> list[Fold]:
    """Every range of BUFFER that can be folded, in the order of their first
    lines, an outer range before the ranges inside it."""
    headings = headings_of(buffer)
    if headings:
        return heading_folds(headings, buffer.line_count, _blank(buffer))
    tree = buffer.syntax.tree
    if tree is not None:
        found = tree_folds(buffer, tree)
        if found is not None:
            return found
    return fallback_folds(buffer)


def _name_pattern(buffer: Buffer) -> re.Pattern[str]:
    table = buffer.syntax.table
    extra = re.escape(table.word_chars + table.symbol_chars)
    return re.compile(rf"[\w{extra}]+")


def fallback_symbols(buffer: Buffer, folds: Sequence[Fold]) -> list[Symbol]:
    """A symbol for each line of code that has one of the mode's `definers`
    with a name after it.  Only the mode's keywords may come before the
    definer on the line (`export async function f`), and one may come
    between it and the name (`let rec f`)."""
    mode: Any = buffer.mode
    definers: dict[str, str] = getattr(mode, "definers", {})
    if not definers:
        return []
    keywords: frozenset[str] = getattr(mode, "keywords", frozenset())
    fold_case = bool(getattr(mode, "ignore_case", False))
    scanner = buffer.syntax.scanner
    table = buffer.syntax.table
    names = _name_pattern(buffer)
    ends = {fold.first: fold.last for fold in folds}
    found: list[tuple[str, str, int, int, int]] = []
    for number in range(1, buffer.line_count + 1):
        text = buffer.line_text(number)
        if not text.strip():
            continue
        segments = scan_line(text, scanner.state_at(number), table).segments
        expect: str | None = None
        definer = ""
        for match in names.finditer(text):
            a, b = match.span()
            if any(start < b and end > a for start, end, _ in segments):
                continue  # a word of a string or a comment
            word = match.group()
            key = word.casefold() if fold_case else word
            if key in definers:
                expect, definer = definers[key], key
            elif key in keywords:
                continue
            elif expect is None or word[0].isdigit():
                break  # a line that begins with something else defines nothing here
            else:
                kind = _DEFINER_KINDS.get(definer) or (
                    "function" if expect == "function" else "type"
                )
                start = buffer.line_start(number)
                end = buffer.line_end(ends.get(number, number))
                found.append((word, kind, start, end, start + a))
                break
    return with_parents(found)


def tree_symbols(buffer: Buffer, tree: BufferTree) -> list[Symbol] | None:
    """The definitions that `textobjects.scm` captures with a `@name`, or
    None if the grammar has no such query or the tree is not there yet."""
    matches = tree.matches("textobjects")
    if matches is None:
        return None
    # One symbol for each name: a definition and the same definition with
    # its decorators both capture it, and the wider one is the whole of it.
    widest: dict[int, tuple[str, str, int, int, int]] = {}
    clauses: set[int] = set()  # the names, by where they are, of units that are a clause
    for captured in matches:
        named = captured.get("name")
        if not named:
            continue
        if "clause" in captured:
            clauses.add(tree.pos(named[0].start_byte))
        at, name_end = tree.span(named[0])
        name = " ".join(buffer.store.slice(at, name_end).split())
        if not name:
            continue
        for kind, nodes in captured.items():
            if kind not in UNITS:
                continue
            for node in nodes:
                start, end = tree.span(node)
                held = widest.get(at)
                if held is None or end - start > held[3] - held[2]:
                    widest[at] = (name, kind, start, end, at)
    # A unit that is also captured as `@clause` is one clause of a function
    # that may have several (Haskell, Erlang, Elixir).  Clauses of one name
    # that follow one another, with no other symbol between them, are one symbol.
    joined: list[tuple[str, str, int, int, int]] = []
    last_was_clause = False
    for symbol in sorted(widest.values(), key=lambda s: (s[2], -s[3])):
        is_clause = symbol[4] in clauses
        before = joined[-1] if joined else None
        if (
            is_clause
            and last_was_clause
            and before is not None
            and before[:2] == symbol[:2]
            and before[3] <= symbol[2]
        ):
            joined[-1] = (before[0], before[1], before[2], symbol[3], before[4])
        else:
            joined.append(symbol)
        last_was_clause = is_clause
    return with_parents(joined)


def heading_symbols(
    buffer: Buffer, headings: Sequence[Heading], folds: Sequence[Fold]
) -> list[Symbol]:
    ends = {fold.first: fold.last for fold in folds}
    found: list[tuple[str, str, int, int, int]] = []
    for line, _level, title in headings:
        start = buffer.line_start(line)
        found.append((title, "heading", start, buffer.line_end(ends.get(line, line)), start))
    return with_parents(found)


def symbols_of(buffer: Buffer) -> list[Symbol]:
    """The symbols of BUFFER, in the order of the text."""
    headings = headings_of(buffer)
    if headings:
        folds = heading_folds(headings, buffer.line_count, _blank(buffer))
        return heading_symbols(buffer, headings, folds)
    tree = buffer.syntax.tree
    if tree is not None:
        found = tree_symbols(buffer, tree)
        if found:
            return found
    if not getattr(buffer.mode, "definers", None):
        return []  # nothing to go by; the folds need not be worked out for it
    return fallback_symbols(buffer, buffer.syntax.folds())
