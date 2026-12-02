"""The scanner: strings, comments and brackets from the syntax table alone.

It walks the text keeping track of whether it is in code, a string or a
comment.  The state at the start of each line is cached and discarded from
the first changed line on, so a question usually costs a scan of one line.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from rig.syntax.table import Syntax

if TYPE_CHECKING:
    from rig.text.buffer import Buffer, Change

# What the scanner is inside at some point: ("code", ""), ("string", closing
# delimiter) or ("comment", closing delimiter; empty for a line comment).
State = tuple[str, str]
CODE: State = ("code", "")

SEARCH_LINES = 5000  # how far a search for a matching bracket goes
RESCAN_LINES = 20000  # how far past an edit the states of lines are compared at once


@dataclass(slots=True)
class LineScan:
    segments: list[tuple[int, int, str]]  # (start, end, "string" or "comment") within the line
    brackets: list[tuple[int, str]]  # (offset, character), in code only
    end: State
    # Whether the line is longer than what was scanned of it (`long_line_limit`).
    cut: bool = False


@functools.cache
def _code_pattern(table: Syntax) -> re.Pattern[str] | None:
    """Matches the next thing in code that the scanner cares about.  Where
    two could start at one place the earlier alternative wins, so a comment
    opener is preferred to a quote and a longer quote to a shorter one."""
    parts: list[str] = []
    # A block comment's opener before a line comment's that it begins with
    # (Lua's "--[[" and "--"), and the longer of two line comments first.
    if table.block_comment:
        parts.append(table.block_comment[0])
    parts.extend(sorted(table.line_comments, key=len, reverse=True))
    parts.sort(key=len, reverse=True)
    parts.extend(sorted(table.quotes, key=len, reverse=True))
    parts.extend(ch for pair in table.brackets for ch in pair)
    return re.compile("|".join(re.escape(part) for part in parts)) if parts else None


@functools.cache
def _string_pattern(escape: str | None, closer: str) -> re.Pattern[str]:
    """Matches the next escaped character, or the end of a string."""
    if escape:
        return re.compile(f"({re.escape(escape)}(?:.|$))|{re.escape(closer)}", re.DOTALL)
    return re.compile(re.escape(closer))


@functools.cache
def _nesting_pattern(opener: str, closer: str) -> re.Pattern[str]:
    """Matches the next opening or closing of a block comment."""
    return re.compile(f"{re.escape(opener)}|{re.escape(closer)}")


@functools.cache
def _guard(source: str) -> re.Pattern[str]:
    """A table's `comment_guard`, to be matched up to a comment's opener."""
    return re.compile(f"(?:{source})\\Z")


def scan_line(text: str, state: State, table: Syntax) -> LineScan:
    """Scan one line (without its newline) starting in STATE."""
    segments: list[tuple[int, int, str]] = []
    brackets: list[tuple[int, str]] = []
    code = _code_pattern(table)
    quotes = set(table.quotes)
    line_comments = table.line_comments
    openers: set[str] = quotes | set(line_comments)
    if table.block_comment:
        openers.add(table.block_comment[0])
    block_open = table.block_comment[0] if table.block_comment else None
    i, n = 0, len(text)
    kind, closer = state
    seg_start = 0
    # Each turn of the loop jumps to the next character that matters, so a
    # long line costs what it has in it, not its length.
    while i < n:
        if kind == "string":
            escape = None if closer in table.raw_quotes else table.escape
            pattern = _string_pattern(escape, closer)
            found = pattern.search(text, i)
            while found is not None and escape and found.group(1):
                found = pattern.search(text, found.end())  # an escaped character: skip it
            if found is None:
                break
            i = found.end()
            segments.append((seg_start, i, "string"))
            kind, closer = "code", ""
        elif kind == "comment" and table.nested_comments and table.block_comment and closer:
            # One may be inside another: it ends when each that was opened has
            # been closed.  How many are open is how many times over the
            # closing mark is in the state, which is all that is carried from
            # line to line.
            opener, mark = table.block_comment
            depth = max(1, len(closer) // len(mark))
            both = _nesting_pattern(opener, mark)
            while depth > 0:
                found = both.search(text, i)
                if found is None:
                    break
                i = found.end()
                depth += 1 if found.group() == opener else -1
            if depth > 0:
                closer = mark * depth
                break
            segments.append((seg_start, i, "comment"))
            kind, closer = "code", ""
        elif kind == "comment":
            at = text.find(closer, i) if closer else -1
            if at == -1:
                break
            i = at + len(closer)
            segments.append((seg_start, i, "comment"))
            kind, closer = "code", ""
        else:
            found = code.search(text, i) if code is not None else None
            if found is None:
                break
            token = found.group()
            at = found.start()
            if table.escape_in_code and table.escape and token in openers:
                # Escaped, if the escape characters before it are odd in number.
                back = at
                while back > 0 and text[back - 1] == table.escape:
                    back -= 1
                if (at - back) % 2 == 1:
                    i = found.end()
                    continue
            if token == block_open and table.block_comment is not None:
                if table.comment_guard and _guard(table.comment_guard).search(text, 0, at):
                    i = found.end()  # where it is, it is not a comment's opener
                    continue
                kind, closer, seg_start = "comment", table.block_comment[1], at
            elif token in line_comments:
                if table.spaced_comments and at > 0 and not text[at - 1].isspace():
                    i = found.end()  # part of a word: not a comment here
                    continue
                segments.append((at, n, "comment"))
                return LineScan(segments, brackets, CODE)
            elif token in quotes:
                kind, closer, seg_start = "string", token, at
            else:
                brackets.append((at, token))
            i = found.end()
    if kind != "code":
        segments.append((seg_start, n, kind))
        # A string with a one-character delimiter does not run past its line.
        if kind == "string" and len(closer) == 1 and closer not in table.multiline_quotes:
            return LineScan(segments, brackets, CODE)
    return LineScan(segments, brackets, (kind, closer))


class Scanner:
    def __init__(self, buffer: Buffer, table: Syntax) -> None:
        self.buffer = buffer
        self.table = table
        self._states: list[State] = [CODE]  # _states[i] is the state at the start of line i + 1
        self._lines: dict[int, tuple[int, LineScan]] = {}
        buffer.add_listener(self._changed)

    def _changed(self, change: Change) -> None:
        if not change.text_changed:
            return
        self._lines.clear()
        first = change.line  # the first line whose text changed
        # The first line the change did not touch, as it was numbered and as
        # it is now.  A change of whole lines leaves the line it ends on alone.
        whole = 0 if change.whole_lines else 1
        old_after = first + change.old_newlines + whole
        new_after = first + change.new_newlines + whole
        before = self._states[old_after - 1] if old_after <= len(self._states) else None
        old_tail = self._states[old_after - 1 :]
        # With a barrier, the state at the start of a line depends on that
        # line's own text too: whether it is the barrier.
        own = 1 if self.table.barrier else 0
        del self._states[max(1, first - 1 + whole - own) :]
        if before is None or new_after > self.buffer.line_count:
            return
        # Did the edit change what the following lines are inside (a string
        # opened or closed, say)?  If so they look different though their text
        # is the same, and whoever shows them has to be told.
        last = None
        for i in range(min(len(old_tail), RESCAN_LINES)):
            number = new_after + i
            if number > self.buffer.line_count:
                break
            if self.state_at(number) == old_tail[i]:
                break
            last = number
        if last is not None:
            through = last
            self.buffer.after_notify(lambda: self.buffer.invalidate_lines(new_after, through))

    def limit(self) -> int:
        """How many characters of a line are read: `long_line_limit`, or 0 for all."""
        return int(self.buffer.options.get("long_line_limit", 0))

    def reset(self) -> None:
        """Forget what was scanned: the limit changed, so the lines that
        were cut are not the same ones, nor the states after them."""
        self._states = [CODE]
        self._lines.clear()

    def _head(self, line: int, limit: int) -> tuple[str, bool]:
        """(the text of LINE that is read, whether that is less than all of
        it).  The rest of a very long line is not looked at (ENGINE 8.3)."""
        buf = self.buffer
        start, end = buf.line_start(line), buf.line_end(line)
        if limit <= 0 or end - start <= limit:
            return buf.store.slice(start, end), False
        return buf.store.slice(start, start + limit), True

    def state_at(self, line: int) -> State:
        """The state at the start of 1-based LINE."""
        if len(self._states) < line:
            limit = self.limit()
            barrier = self.table.barrier
            while len(self._states) < line:
                text, _ = self._head(len(self._states), limit)
                state = scan_line(text, self._states[-1], self.table).end
                if barrier and state != CODE and self._begins(len(self._states) + 1, barrier):
                    state = CODE  # the next line ends whatever was left open
                self._states.append(state)
        return self._states[line - 1]

    def _begins(self, line: int, prefix: str) -> bool:
        """Whether LINE, if there is one, begins with PREFIX."""
        buf = self.buffer
        if line > buf.line_count:
            return False
        start = buf.line_start(line)
        return buf.store.slice(start, min(start + len(prefix), buf.line_end(line))) == prefix

    def line(self, line: int) -> LineScan:
        cached = self._lines.get(line)
        if cached is not None and cached[0] == self.buffer.tick:
            return cached[1]
        text, cut = self._head(line, self.limit())
        scan = scan_line(text, self.state_at(line), self.table)
        scan.cut = cut
        if len(self._lines) > 512:
            self._lines.clear()
        self._lines[line] = (self.buffer.tick, scan)
        return scan

    def kind_at(self, pos: int) -> str:
        line, offset = self.buffer.line_offset(pos)
        for start, end, kind in self.line(line).segments:
            if start <= offset < end:
                return kind
        scan = self.line(line)
        # At the very end of a line that ends inside a string or comment.
        if scan.segments and offset >= scan.segments[-1][1] == len(self.buffer.line_text(line)):
            if scan.end != CODE:
                return scan.end[0]
        return "code"

    def matching_bracket(self, pos: int) -> int | None:
        """The position of the bracket matching the one at POS, if there is one."""
        buf = self.buffer
        if not 0 <= pos < len(buf):
            return None
        ch = buf[pos]
        pair = next(((o, c) for o, c in self.table.brackets if ch in (o, c)), None)
        if pair is None or self.kind_at(pos) != "code":
            return None
        opener, closer = pair
        line, offset = buf.line_offset(pos)
        limit = self.limit()
        if 0 < limit <= offset:
            return None  # beyond what is read of a very long line
        depth = 0
        # The search gives up at a line that was not read to its end: a
        # partner in the rest of it cannot be told from one that is missing.
        if ch == opener:
            for number in range(line, min(buf.line_count, line + SEARCH_LINES) + 1):
                scan = self.line(number)
                for at, bracket in scan.brackets:
                    if number == line and at < offset:
                        continue
                    if bracket == opener:
                        depth += 1
                    elif bracket == closer:
                        depth -= 1
                        if depth == 0:
                            return buf.line_start(number) + at
                if scan.cut:
                    return None
        else:
            for number in range(line, max(1, line - SEARCH_LINES) - 1, -1):
                if number != line and self.line(number).cut:
                    return None
                for at, bracket in reversed(self.line(number).brackets):
                    if number == line and at > offset:
                        continue
                    if bracket == closer:
                        depth += 1
                    elif bracket == opener:
                        depth -= 1
                        if depth == 0:
                            return buf.line_start(number) + at
        return None

    def enclosing_brackets(self, start: int, end: int) -> tuple[int, int] | None:
        """The innermost bracket pair that strictly contains [START, END)."""
        buf = self.buffer
        line, offset = buf.line_offset(start)
        closes = {c: o for o, c in self.table.brackets}
        opens = {o for o, _ in self.table.brackets}
        pending: list[str] = []  # closing brackets seen, awaiting their openers
        limit = self.limit()
        if 0 < limit <= offset:
            return None  # beyond what is read of a very long line
        for number in range(line, max(1, line - SEARCH_LINES) - 1, -1):
            if number != line and self.line(number).cut:
                return None  # what is between is not all read
            for at, bracket in reversed(self.line(number).brackets):
                if number == line and at >= offset:
                    continue
                if bracket in closes:
                    pending.append(bracket)
                elif bracket in opens:
                    if pending:
                        pending.pop()
                        continue
                    open_pos = buf.line_start(number) + at
                    close_pos = self.matching_bracket(open_pos)
                    if close_pos is not None and close_pos >= end:
                        return open_pos, close_pos + 1
                    return None
        return None
