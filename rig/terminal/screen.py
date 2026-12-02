"""A terminal's screen: what a program writes to it, kept as a grid of cells
(doc/TERMINAL.md 4).

This is the emulator and nothing else.  It knows no buffer, no process and no
frontend: text goes in through `feed`, and what comes out is the rows, the
cursor, the modes that say how keys are to be sent, and the rows that have
scrolled off the top.  What a program asks to be told (where the cursor is,
what kind of terminal this is) is passed to `reply`.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from typing import Any

# What a cell looks like: (foreground, background, flags).  A colour is None
# for the default, a number from 0 to 255 for one of the palette, or
# "#rrggbb".
Attr = tuple[Any, Any, int]

BOLD, DIM, ITALIC, UNDERLINE, REVERSE, STRIKE, CONCEAL = 1, 2, 4, 8, 16, 32, 64
DEFAULT: Attr = (None, None, 0)

# What a row is drawn from: its text, and the parts of it that are not in
# the default colours, each (start, end, attr) in code points.
Rendered = tuple[str, tuple[tuple[int, int, Attr], ...]]

_GROUND, _ESC, _CSI, _OSC, _STRING, _CHARSET, _SKIP = range(7)

# A run of text with nothing in it that is acted on.
_TEXT = re.compile(r"[^\x00-\x1f\x7f]+")
_CSI_BODY = re.compile(r"[0-?]*[ -/]*")
_OSC_END = re.compile(r"[\x07\x1b\x18\x1a]")
_STRING_END = re.compile(r"[\x1b\x18\x1a]")
MAX_STRING = 4096  # of an OSC or a device control string that is kept

# The DEC special graphics set: the line-drawing characters of `ESC ( 0`.
_GRAPHICS = str.maketrans(
    "`afgjklmnopqrstuvwxyz{|}~",
    "◆▒°±┘┐┌└┼⎺⎻─⎼⎽├┤┴┬│≤≥π≠£·",
)

# The private modes that are only remembered, each with the attribute it sets.
_FLAGS = {
    1: "app_cursor",
    7: "autowrap",
    25: "cursor_visible",
    1004: "focus_events",
    1006: "sgr_mouse",
    2004: "bracketed_paste",
    2026: "synchronized",
}
_MOUSE = {9: "press", 1000: "press", 1002: "drag", 1003: "any"}


def char_width(char: str) -> int:
    """How many cells CHAR takes: 2 for a wide one, 0 for one that joins the
    character before it, otherwise 1."""
    if char < "̀":
        return 1
    if unicodedata.combining(char) or unicodedata.category(char) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


class Row:
    """One row of the screen.  A wide character has its cell and an empty one after it."""

    __slots__ = ("attrs", "chars", "rendered")

    def __init__(self, cols: int, attr: Attr = DEFAULT) -> None:
        self.chars: list[str] = [" "] * cols
        self.attrs: list[Attr] = [attr] * cols
        self.rendered: Rendered | None = None

    def render(self) -> Rendered:
        """The row as text and coloured parts.  Blank cells in the default
        colours at its end are left out."""
        found = self.rendered
        if found is not None:
            return found
        chars, attrs = self.chars, self.attrs
        end = len(chars)
        while end > 0 and chars[end - 1] == " " and _plain(attrs[end - 1]):
            end -= 1
        pieces: list[str] = []
        runs: list[tuple[int, int, Attr]] = []
        offset = 0
        start = 0
        current = DEFAULT
        for index in range(end):
            attr = attrs[index]
            char = chars[index]
            if attr[2] & CONCEAL:
                char = " " if char else ""
            if attr != current:
                if current != DEFAULT and offset > start:
                    runs.append((start, offset, current))
                current, start = attr, offset
            pieces.append(char)
            offset += len(char)
        if current != DEFAULT and offset > start:
            runs.append((start, offset, current))
        found = self.rendered = ("".join(pieces), tuple(runs))
        return found

    def offset_of(self, column: int) -> int:
        """Where the cell at COLUMN starts in the row's text, in code points."""
        return sum(len(char) for char in self.chars[:column])

    def resize(self, cols: int) -> None:
        have = len(self.chars)
        if cols < have:
            del self.chars[cols:]
            del self.attrs[cols:]
        elif cols > have:
            self.chars.extend([" "] * (cols - have))
            self.attrs.extend([DEFAULT] * (cols - have))
        self.rendered = None


def _plain(attr: Attr) -> bool:
    """Whether a blank cell with ATTR looks like nothing at all."""
    return attr[1] is None and not attr[2] & (REVERSE | UNDERLINE | STRIKE)


class Screen:
    """The state of one terminal: two grids (the main one and the alternate),
    a cursor, and the modes."""

    def __init__(self, cols: int = 80, rows: int = 24) -> None:
        self.cols = max(2, cols)
        self.rows = max(1, rows)
        # Called with what the terminal answers a program: the cursor's
        # position, what it is.
        self.reply: Callable[[str], None] = lambda text: None
        self.bell: Callable[[], None] = lambda: None
        # The default colours as "#rrggbb", for a program that asks (OSC 10, 11).
        self.colours: Callable[[], tuple[str, str] | None] = lambda: None
        # Rows that have gone off the top of the main screen, oldest first,
        # until `take_scrolled` is called.
        self.scrolled: list[Row] = []
        self.title = ""
        self.title_changed = False
        self.cwd: str | None = None  # as the shell last said (OSC 7)
        # Set when a program asks for what has scrolled off to be forgotten (`ED 3`).
        self.clear_history = False
        self._state = _GROUND
        self._params = ""
        self._string = ""
        self._string_kind = ""
        self._slot = 0
        self._last = ""  # the last character printed, for REP
        self._reset()

    def _reset(self) -> None:
        self.grid: list[Row] = [Row(self.cols) for _ in range(self.rows)]
        self._other: list[Row] = [Row(self.cols) for _ in range(self.rows)]
        self.alternate = False
        self.x = 0
        self.y = 0
        self.attr: Attr = DEFAULT
        self.wrap_next = False
        self.top = 0
        self.bottom = self.rows - 1
        self.autowrap = True
        self.origin = False
        self.insert = False
        self.newline_mode = False
        self.app_cursor = False
        self.app_keypad = False
        self.cursor_visible = True
        self.cursor_shape = "block"
        self.bracketed_paste = False
        self.focus_events = False
        self.synchronized = False
        self.mouse: str | None = None  # None, "press", "drag" or "any"
        self.sgr_mouse = False
        self._charsets = [False, False]  # whether G0 and G1 are the graphics set
        self._shift = 0
        self._saved: tuple[Any, ...] | None = None
        self._saved_other: tuple[Any, ...] | None = None
        self.tabs: set[int] = set(range(8, self.cols, 8))

    # -- what the owner asks ---------------------------------------------------

    def take_scrolled(self) -> list[Row]:
        """The rows that have scrolled off the top since this was last called."""
        taken, self.scrolled = self.scrolled, []
        return taken

    def resize(self, cols: int, rows: int) -> None:
        """Give the screen another size.  Rows that no longer fit above the
        cursor go the way rows that scroll off do."""
        cols, rows = max(2, cols), max(1, rows)
        if (cols, rows) == (self.cols, self.rows):
            return
        for grid, active in ((self.grid, True), (self._other, False)):
            for row in grid:
                row.resize(cols)
            # The screen that is not on show has its cursor where it was
            # saved when the other took its place (or, if it was not saved,
            # where the cursor is now: the two then share it).
            saved = self._saved if active else self._saved_other
            y = self.y if active or saved is None else int(saved[1])
            y = max(0, min(len(grid) - 1, y))
            excess = len(grid) - rows
            above = 0
            if excess > 0:
                below = min(excess, len(grid) - 1 - y)
                if below > 0:
                    del grid[len(grid) - below :]
                above = excess - below
                if above > 0:
                    if active != self.alternate:  # the main screen: its rows are history
                        self.scrolled.extend(grid[:above])
                    del grid[:above]
            else:
                grid.extend(Row(cols) for _ in range(-excess))
            if above > 0:
                # What moved up takes the cursors that were on it along.
                if active:
                    self.y = max(0, self.y - above)
                if saved is not None:
                    moved = (saved[0], max(0, int(saved[1]) - above), *saved[2:])
                    if active:
                        self._saved = moved
                    else:
                        self._saved_other = moved
        was = self.cols
        self.cols, self.rows = cols, rows
        self.top, self.bottom = 0, rows - 1
        self.x = min(self.x, cols - 1)
        self.y = min(self.y, rows - 1)
        self.wrap_next = False
        self.tabs = {tab for tab in self.tabs if tab < cols} | {
            tab for tab in range(8, cols, 8) if tab >= was
        }

    def cursor_offset(self) -> int:
        """Where the cursor is in the text of its row, in code points."""
        return self.grid[self.y].offset_of(self.x)

    # -- the parser ------------------------------------------------------------

    def feed(self, data: str) -> None:
        """Take what a program wrote."""
        index, size = 0, len(data)
        while index < size:
            state = self._state
            if state == _GROUND:
                match = _TEXT.match(data, index)
                if match is not None:
                    self._print(match.group())
                    index = match.end()
                    continue
                char = data[index]
                index += 1
                if char == "\x1b":
                    self._state = _ESC
                else:
                    self._control(char)
            elif state == _ESC:
                char = data[index]
                index += 1
                self._escape(char)
            elif state == _CSI:
                match = _CSI_BODY.match(data, index)
                assert match is not None
                if len(self._params) < 256:
                    self._params += match.group()
                index = match.end()
                if index >= size:
                    break
                char = data[index]
                index += 1
                if "@" <= char <= "~":
                    self._state = _GROUND
                    self._csi(self._params, char)
                elif char == "\x1b":
                    self._state = _ESC
                elif char in "\x18\x1a":
                    self._state = _GROUND
                elif char < " ":
                    self._control(char)  # a control inside a sequence is acted on
                else:
                    self._state = _GROUND
            elif state in (_OSC, _STRING):
                ends = _OSC_END if state == _OSC else _STRING_END
                match = ends.search(data, index)
                stop = match.start() if match is not None else size
                if len(self._string) < MAX_STRING:
                    self._string += data[index : min(stop, index + MAX_STRING)]
                index = stop
                if match is None:
                    break
                char = data[index]
                index += 1
                text, kind = self._string, self._string_kind
                self._string = ""
                self._state = _ESC if char == "\x1b" else _GROUND
                if kind == "]" and char not in "\x18\x1a":
                    self._osc(text)
            elif state == _CHARSET:
                self._charsets[self._slot] = data[index] == "0"
                index += 1
                self._state = _GROUND
            else:  # _SKIP: the one character that ends a sequence not acted on
                if self._params == "#" and data[index] == "8":
                    self._alignment()
                index += 1
                self._state = _GROUND

    def _control(self, char: str) -> None:
        if char == "\n" or char == "\x0b" or char == "\x0c":
            self._index()
            if self.newline_mode:
                self.x = 0
        elif char == "\r":
            self.x = 0
            self.wrap_next = False
        elif char == "\x08":
            if self.x > 0:
                self.x -= 1
            self.wrap_next = False
        elif char == "\t":
            self._tab(1)
        elif char == "\x07":
            self.bell()
        elif char == "\x0e":
            self._shift = 1
        elif char == "\x0f":
            self._shift = 0

    def _escape(self, char: str) -> None:
        self._state = _GROUND
        if char == "[":
            self._state, self._params = _CSI, ""
        elif char in "]PX^_":
            self._state = _OSC if char == "]" else _STRING
            self._string, self._string_kind = "", char
        elif char in "()":
            self._state, self._slot = _CHARSET, "()".index(char)
        elif char in "*+-./ %#":
            self._state, self._params = _SKIP, char
        elif char == "7":
            self._save_cursor()
        elif char == "8":
            self._restore_cursor()
        elif char == "D":
            self._index()
        elif char == "E":
            self._index()
            self.x = 0
        elif char == "M":
            self._reverse_index()
        elif char == "H":
            self.tabs.add(self.x)
        elif char == "c":
            self._reset()
        elif char == "=":
            self.app_keypad = True
        elif char == ">":
            self.app_keypad = False
        elif char == "\x1b":
            self._state = _ESC
        elif char < " ":
            self._control(char)

    # -- printing --------------------------------------------------------------

    def _print(self, text: str) -> None:
        if self._charsets[self._shift]:
            text = text.translate(_GRAPHICS)
        if text.isascii():
            self._print_narrow(text)
        else:
            start = 0
            for index, char in enumerate(text):
                if char < "̀":
                    continue
                width = char_width(char)
                if width == 1:
                    continue
                if index > start:
                    self._print_narrow(text[start:index])
                start = index + 1
                if width == 0:
                    self._combine(char)
                else:
                    self._print_wide(char)
            if start < len(text):
                self._print_narrow(text[start:])
        self._last = text[-1]

    def _wrap(self) -> None:
        self.wrap_next = False
        self.x = 0
        self._index()

    def _print_narrow(self, text: str) -> None:
        """Write characters that take one cell each."""
        cols = self.cols
        attr = self.attr
        position, size = 0, len(text)
        while position < size:
            if self.wrap_next:
                if self.autowrap:
                    self._wrap()
                else:
                    self.wrap_next = False
            x = self.x
            piece = text[position : position + cols - x]
            count = len(piece)
            row = self.grid[self.y]
            chars = row.chars
            if self.insert:
                chars[x:x] = piece
                row.attrs[x:x] = [attr] * count
                del chars[cols:]
                del row.attrs[cols:]
            else:
                if chars[x] == "" and x > 0:
                    chars[x - 1] = " "  # the first half of a wide character
                if x + count < cols and chars[x + count] == "":
                    chars[x + count] = " "  # the second half of one
                chars[x : x + count] = piece
                row.attrs[x : x + count] = [attr] * count
            row.rendered = None
            position += count
            x += count
            if x >= cols:
                self.x = cols - 1
                self.wrap_next = self.autowrap
            else:
                self.x = x

    def _print_wide(self, char: str) -> None:
        if self.wrap_next or self.x > self.cols - 2:
            if self.autowrap:
                self._wrap()
            else:
                self.wrap_next = False
                self.x = self.cols - 2
        x = self.x
        row = self.grid[self.y]
        chars = row.chars
        if chars[x] == "" and x > 0:
            chars[x - 1] = " "
        if x + 2 < self.cols and chars[x + 2] == "":
            chars[x + 2] = " "
        chars[x], chars[x + 1] = char, ""
        row.attrs[x] = row.attrs[x + 1] = self.attr
        row.rendered = None
        if x + 2 >= self.cols:
            self.x = self.cols - 1
            self.wrap_next = self.autowrap
        else:
            self.x = x + 2

    def _combine(self, char: str) -> None:
        """Add a character that takes no cell of its own to the one before the cursor."""
        row = self.grid[self.y]
        x = self.x if self.wrap_next else self.x - 1
        while x > 0 and row.chars[x] == "":
            x -= 1
        if x >= 0 and len(row.chars[x]) < 8:
            row.chars[x] += char
            row.rendered = None

    # -- moving and scrolling --------------------------------------------------

    def _blank(self) -> Row:
        """A new row, in the background that is set now."""
        return Row(self.cols, (None, self.attr[1], 0) if self.attr[1] is not None else DEFAULT)

    def _scroll_up(self, count: int, *, history: bool = True) -> None:
        """Move the rows of the scrolling region up.  Those that leave the top
        of the main screen are kept as HISTORY, unless they were deleted."""
        top, bottom = self.top, self.bottom
        count = min(count, bottom - top + 1)
        if count <= 0:
            return
        grid = self.grid
        if history and top == 0 and not self.alternate:
            self.scrolled.extend(grid[:count])
        del grid[top : top + count]
        grid[bottom - count + 1 : bottom - count + 1] = [self._blank() for _ in range(count)]

    def _scroll_down(self, count: int) -> None:
        top, bottom = self.top, self.bottom
        count = min(count, bottom - top + 1)
        if count <= 0:
            return
        grid = self.grid
        del grid[bottom - count + 1 : bottom + 1]
        grid[top:top] = [self._blank() for _ in range(count)]

    def _index(self) -> None:
        self.wrap_next = False
        if self.y == self.bottom:
            self._scroll_up(1)
        elif self.y < self.rows - 1:
            self.y += 1

    def _reverse_index(self) -> None:
        self.wrap_next = False
        if self.y == self.top:
            self._scroll_down(1)
        elif self.y > 0:
            self.y -= 1

    def _tab(self, count: int) -> None:
        x = self.x
        for _ in range(count):
            x = min((tab for tab in self.tabs if tab > x), default=self.cols - 1)
        self.x = x

    def _back_tab(self, count: int) -> None:
        x = self.x
        for _ in range(count):
            x = max((tab for tab in self.tabs if tab < x), default=0)
        self.x = x
        self.wrap_next = False

    def _move(self, x: int, y: int, *, within: bool = False) -> None:
        """Put the cursor at column X, row Y.  WITHIN keeps it in the
        scrolling region if it is in it now."""
        low, high = 0, self.rows - 1
        if within or self.origin:
            if self.top <= self.y <= self.bottom or self.origin:
                low, high = self.top, self.bottom
        self.x = max(0, min(self.cols - 1, x))
        self.y = max(low, min(high, y))
        self.wrap_next = False

    def _save_cursor(self) -> None:
        self._saved = (self.x, self.y, self.attr, self.origin, list(self._charsets), self._shift)

    def _restore_cursor(self) -> None:
        if self._saved is None:
            self._move(0, 0)
            self.attr = DEFAULT
            return
        x, y, self.attr, self.origin, charsets, self._shift = self._saved
        self._charsets = list(charsets)
        self.x = max(0, min(self.cols - 1, x))
        self.y = max(0, min(self.rows - 1, y))
        self.wrap_next = False

    def _alignment(self) -> None:
        for row in self.grid:
            row.chars[:] = ["E"] * self.cols
            row.attrs[:] = [DEFAULT] * self.cols
            row.rendered = None

    def _alternate(self, on: bool, *, clear: bool) -> None:
        if on == self.alternate:
            return
        self.grid, self._other = self._other, self.grid
        self._saved, self._saved_other = self._saved_other, self._saved
        self.alternate = on
        self.top, self.bottom = 0, self.rows - 1
        self.wrap_next = False
        if on and clear:
            self._erase_rows(0, self.rows)

    # -- erasing ---------------------------------------------------------------

    def _erase(self, row: Row, start: int, end: int) -> None:
        start, end = max(0, start), min(self.cols, end)
        if start >= end:
            return
        chars = row.chars
        if chars[start] == "" and start > 0:
            chars[start - 1] = " "
        if end < self.cols and chars[end] == "":
            chars[end] = " "
        blank: Attr = (None, self.attr[1], 0) if self.attr[1] is not None else DEFAULT
        chars[start:end] = [" "] * (end - start)
        row.attrs[start:end] = [blank] * (end - start)
        row.rendered = None

    def _erase_rows(self, first: int, last: int) -> None:
        for y in range(max(0, first), min(self.rows, last)):
            self._erase(self.grid[y], 0, self.cols)

    # -- control sequences -----------------------------------------------------

    def _csi(self, body: str, final: str) -> None:
        private = ""
        if body and body[0] in "?>=<":
            private, body = body[0], body[1:]
        end = len(body)
        while end > 0 and " " <= body[end - 1] <= "/":
            end -= 1
        text, between = body[:end], body[end:]
        numbers: list[int] = []
        for part in text.split(";"):
            head = part.split(":", 1)[0]
            numbers.append(min(int(head), 65535) if head.isdigit() else 0)

        def arg(index: int, default: int = 1) -> int:
            value = numbers[index] if index < len(numbers) else 0
            return value or default

        if between:
            if between == " " and final == "q":
                style = arg(0, 0)
                self.cursor_shape = "bar" if style in (5, 6) else "block"
            elif between == "!" and final == "p":
                self._soft_reset()
            elif between == "$" and final == "p" and private == "?":
                self.reply(f"\x1b[?{arg(0, 0)};{self._mode_state(arg(0, 0))}$y")
            return
        if private:
            if private == "?" and final in "hl":
                for number in numbers:
                    self._private_mode(number, final == "h")
            elif private == "?" and final == "n" and arg(0, 0) == 6:
                self.reply(f"\x1b[?{self._row_reported()};{self.x + 1}R")
            elif private == ">" and final == "c":
                self.reply("\x1b[>1;10;0c")
            elif private == "?" and final in "JK":
                self._csi(text, final)  # selective erase: nothing here is protected
            return
        if final == "m":
            self._sgr(text)
        elif final == "H" or final == "f":
            base = self.top if self.origin else 0
            self._move(arg(1) - 1, base + arg(0) - 1)
        elif final == "A":
            self._move(self.x, self.y - arg(0), within=True)
        elif final == "B" or final == "e":
            self._move(self.x, self.y + arg(0), within=True)
        elif final == "C" or final == "a":
            self._move(self.x + arg(0), self.y, within=True)
        elif final == "D":
            self._move(self.x - arg(0), self.y, within=True)
        elif final == "E":
            self._move(0, self.y + arg(0), within=True)
        elif final == "F":
            self._move(0, self.y - arg(0), within=True)
        elif final == "G" or final == "`":
            self._move(arg(0) - 1, self.y, within=True)
        elif final == "d":
            self._move(self.x, (self.top if self.origin else 0) + arg(0) - 1)
        elif final == "J":
            self._erase_display(arg(0, 0))
        elif final == "K":
            which = arg(0, 0)
            row = self.grid[self.y]
            if which == 0:
                self._erase(row, self.x, self.cols)
            elif which == 1:
                self._erase(row, 0, self.x + 1)
            elif which == 2:
                self._erase(row, 0, self.cols)
            self.wrap_next = False
        elif final == "L":
            self._insert_lines(arg(0))
        elif final == "M":
            self._delete_lines(arg(0))
        elif final == "P":
            self._delete_chars(arg(0))
        elif final == "@":
            self._insert_chars(arg(0))
        elif final == "X":
            self._erase(self.grid[self.y], self.x, self.x + arg(0))
            self.wrap_next = False
        elif final == "S":
            self._scroll_up(arg(0))
        elif final == "T":
            self._scroll_down(arg(0))
        elif final == "r":
            top, bottom = arg(0) - 1, arg(1, self.rows) - 1
            if 0 <= top < bottom < self.rows:
                self.top, self.bottom = top, bottom
            else:
                self.top, self.bottom = 0, self.rows - 1
            self._move(0, self.top if self.origin else 0)
        elif final == "s":
            self._save_cursor()
        elif final == "u":
            self._restore_cursor()
        elif final == "h" or final == "l":
            for number in numbers:
                if number == 4:
                    self.insert = final == "h"
                elif number == 20:
                    self.newline_mode = final == "h"
        elif final == "n":
            if arg(0, 0) == 5:
                self.reply("\x1b[0n")
            elif arg(0, 0) == 6:
                self.reply(f"\x1b[{self._row_reported()};{self.x + 1}R")
        elif final == "c":
            if arg(0, 0) == 0:
                self.reply("\x1b[?62;22c")  # a VT220 with colour
        elif final == "g":
            if arg(0, 0) == 0:
                self.tabs.discard(self.x)
            elif arg(0, 0) == 3:
                self.tabs.clear()
        elif final == "I":
            self._tab(arg(0))
        elif final == "Z":
            self._back_tab(arg(0))
        elif final == "b":
            if self._last and char_width(self._last) == 1:
                self._print_narrow(self._last * min(arg(0), self.cols * self.rows))
        elif final == "t":
            if arg(0, 0) == 18:
                self.reply(f"\x1b[8;{self.rows};{self.cols}t")

    def _row_reported(self) -> int:
        return self.y - (self.top if self.origin else 0) + 1

    def _mode_state(self, number: int) -> int:
        """What is said of a private mode that is asked about: 1 set, 2 not, 0 unknown."""
        name = _FLAGS.get(number)
        if name is not None:
            return 1 if getattr(self, name) else 2
        if number == 6:
            return 1 if self.origin else 2
        if number in _MOUSE:
            return 1 if self.mouse == _MOUSE[number] else 2
        if number in (47, 1047, 1049):
            return 1 if self.alternate else 2
        return 0

    def _private_mode(self, number: int, on: bool) -> None:
        name = _FLAGS.get(number)
        if name is not None:
            setattr(self, name, on)
            if number == 7 and not on:
                self.wrap_next = False
        elif number == 6:
            self.origin = on
            self._move(0, self.top if on else 0)
        elif number in _MOUSE:
            self.mouse = _MOUSE[number] if on else None
        elif number in (47, 1047):
            self._alternate(on, clear=False)
        elif number == 1048:
            if on:
                self._save_cursor()
            else:
                self._restore_cursor()
        elif number == 1049:
            if on:
                self._save_cursor()
                self._alternate(True, clear=True)
            else:
                self._alternate(False, clear=False)
                self._restore_cursor()

    def _soft_reset(self) -> None:
        self.attr = DEFAULT
        self.origin = self.insert = False
        self.autowrap = self.cursor_visible = True
        self.app_cursor = self.app_keypad = False
        self.top, self.bottom = 0, self.rows - 1
        self._charsets, self._shift = [False, False], 0
        self._saved = None

    def _erase_display(self, which: int) -> None:
        row = self.grid[self.y]
        if which == 0:
            self._erase(row, self.x, self.cols)
            self._erase_rows(self.y + 1, self.rows)
        elif which == 1:
            self._erase_rows(0, self.y)
            self._erase(row, 0, self.x + 1)
        elif which == 2:
            self._erase_rows(0, self.rows)
        elif which == 3:
            self.clear_history = True
        self.wrap_next = False

    def _insert_lines(self, count: int) -> None:
        if not self.top <= self.y <= self.bottom:
            return
        top, self.top = self.top, self.y
        self._scroll_down(count)
        self.top = top
        self.x = 0
        self.wrap_next = False

    def _delete_lines(self, count: int) -> None:
        if not self.top <= self.y <= self.bottom:
            return
        top, self.top = self.top, self.y
        self._scroll_up(count, history=False)
        self.top = top
        self.x = 0
        self.wrap_next = False

    def _insert_chars(self, count: int) -> None:
        row = self.grid[self.y]
        x = self.x
        count = min(count, self.cols - x)
        blank: Attr = (None, self.attr[1], 0) if self.attr[1] is not None else DEFAULT
        row.chars[x:x] = [" "] * count
        row.attrs[x:x] = [blank] * count
        del row.chars[self.cols :]
        del row.attrs[self.cols :]
        row.rendered = None
        self.wrap_next = False

    def _delete_chars(self, count: int) -> None:
        row = self.grid[self.y]
        x = self.x
        count = min(count, self.cols - x)
        blank: Attr = (None, self.attr[1], 0) if self.attr[1] is not None else DEFAULT
        if row.chars[x] == "" and x > 0:
            row.chars[x - 1] = " "
        del row.chars[x : x + count]
        del row.attrs[x : x + count]
        if x < len(row.chars) and row.chars[x] == "":
            row.chars[x] = " "
        row.chars.extend([" "] * count)
        row.attrs.extend([blank] * count)
        row.rendered = None
        self.wrap_next = False

    def _sgr(self, text: str) -> None:
        self.attr = sgr(self.attr, text)

    def _osc(self, text: str) -> None:
        number, _, rest = text.partition(";")
        if number in ("0", "2"):
            title = "".join(char for char in rest if char >= " ")[:200]
            if title != self.title:
                self.title = title
                self.title_changed = True
        elif number == "7":
            if rest.startswith("file://"):
                path = rest[7:]
                self.cwd = path[path.find("/") :] if "/" in path else None
        elif number in ("10", "11") and rest == "?":
            colours = self.colours()
            if colours is not None:
                value = colours[0 if number == "10" else 1].lstrip("#")
                if len(value) == 6:
                    r, g, b = value[0:2], value[2:4], value[4:6]
                    self.reply(f"\x1b]{number};rgb:{r}{r}/{g}{g}/{b}{b}\x1b\\")


def sgr(attr: Attr, text: str) -> Attr:
    """ATTR as it is after the SGR sequence whose parameters are TEXT (the
    part between `ESC [` and `m`).  A program's output that is not on a
    terminal has its colours from this too (`rig.output`)."""
    fg, bg, flags = attr
    parts = text.split(";") if text else ["0"]
    index = 0
    while index < len(parts):
        part = parts[index]
        index += 1
        sub = part.split(":")
        code = int(sub[0]) if sub[0].isdigit() else 0
        if code == 0:
            fg, bg, flags = None, None, 0
        elif code == 1:
            flags |= BOLD
        elif code == 2:
            flags |= DIM
        elif code == 3:
            flags |= ITALIC
        elif code == 4:
            if len(sub) > 1 and sub[1] == "0":
                flags &= ~UNDERLINE
            else:
                flags |= UNDERLINE
        elif code == 7:
            flags |= REVERSE
        elif code == 8:
            flags |= CONCEAL
        elif code == 9:
            flags |= STRIKE
        elif code == 21:
            flags |= UNDERLINE
        elif code == 22:
            flags &= ~(BOLD | DIM)
        elif code == 23:
            flags &= ~ITALIC
        elif code == 24:
            flags &= ~UNDERLINE
        elif code == 27:
            flags &= ~REVERSE
        elif code == 28:
            flags &= ~CONCEAL
        elif code == 29:
            flags &= ~STRIKE
        elif 30 <= code <= 37:
            fg = code - 30
        elif code == 39:
            fg = None
        elif 40 <= code <= 47:
            bg = code - 40
        elif code == 49:
            bg = None
        elif 90 <= code <= 97:
            fg = code - 90 + 8
        elif 100 <= code <= 107:
            bg = code - 100 + 8
        elif code in (38, 48, 58):
            if len(sub) > 1:
                values = sub[1:]
            else:
                # The older form, with semicolons: the colour is in the parts that follow.
                kind = parts[index] if index < len(parts) else ""
                take = 2 if kind == "5" else 4 if kind == "2" else 1
                values = parts[index : index + take]
                index += take
            colour = _colour(values)
            if colour is not None and code == 38:
                fg = colour
            elif colour is not None and code == 48:
                bg = colour
    return fg, bg, flags


def _colour(values: list[str]) -> Any:
    """The colour that the parts after a 38 or a 48 give: an index or "#rrggbb"."""
    if not values:
        return None
    try:
        if values[0] == "5" and len(values) >= 2:
            return max(0, min(255, int(values[1] or 0)))
        if values[0] == "2" and len(values) >= 4:
            # With colons there may be a colour space before the three numbers.
            r, g, b = (max(0, min(255, int(v or 0))) for v in values[-3:])
            return f"#{r:02x}{g:02x}{b:02x}"
    except ValueError:
        return None
    return None
