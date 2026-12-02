"""Text with ANSI colour codes, as a kernel sends a traceback, turned into
rows of runs (doc/NOTEBOOKS.md section 5).

Only what sets a colour or a weight is understood.  Every other escape
sequence and control character is left out, so that nothing in an output
can reach a terminal as a command.  The faces are the terminal's
(`rig/terminal/term.py`), which take their colours from the theme.
"""

from __future__ import annotations

import re

from rig.terminal.screen import BOLD, DEFAULT, DIM, ITALIC, REVERSE, STRIKE, UNDERLINE, Attr
from rig.terminal.term import face_name

TAB = 8
Run = tuple[str, str]  # (text, the name of its face, or "")

# An escape sequence: one that sets colours (its parameters are group 1), any
# other control sequence, a string that ends with BEL or ST, or two characters.
_ESCAPE = re.compile(
    r"\x1b\[([0-9;:]*)m"
    r"|\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b[\]PX^_].*?(?:\x07|\x1b\\|\Z)"
    r"|\x1b[ -/]*[0-~]?",
    re.DOTALL,
)
_CONTROL = re.compile(r"[\x00-\x07\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_SET = {1: BOLD, 2: DIM, 3: ITALIC, 4: UNDERLINE, 7: REVERSE, 9: STRIKE}
_CLEAR = {22: BOLD | DIM, 23: ITALIC, 24: UNDERLINE, 27: REVERSE, 29: STRIKE}


def _colour(codes: list[int], at: int) -> tuple[object, int]:
    """The colour that the codes after 38 or 48 name, and how many were used."""
    if at < len(codes) and codes[at] == 5 and at + 1 < len(codes):
        return max(0, min(255, codes[at + 1])), 2
    if at < len(codes) and codes[at] == 2 and at + 3 < len(codes):
        red, green, blue = (max(0, min(255, c)) for c in codes[at + 1 : at + 4])
        return f"#{red:02x}{green:02x}{blue:02x}", 4
    return None, len(codes) - at


def _apply(attr: Attr, parameters: str) -> Attr:
    fg, bg, flags = attr
    codes = (
        [int(p) if p.isdigit() else 0 for p in re.split("[;:]", parameters)] if parameters else [0]
    )
    at = 0
    while at < len(codes):
        code = codes[at]
        at += 1
        if code == 0:
            fg, bg, flags = DEFAULT
        elif code in _SET:
            flags |= _SET[code]
        elif code in _CLEAR:
            flags &= ~_CLEAR[code]
        elif 30 <= code <= 37:
            fg = code - 30
        elif 90 <= code <= 97:
            fg = code - 90 + 8
        elif 40 <= code <= 47:
            bg = code - 40
        elif 100 <= code <= 107:
            bg = code - 100 + 8
        elif code == 39:
            fg = None
        elif code == 49:
            bg = None
        elif code in (38, 48):
            colour, used = _colour(codes, at)
            at += used
            if code == 38:
                fg = colour
            else:
                bg = colour
    return fg, bg, flags


class Rows:
    """Rows of runs, built a piece of text at a time."""

    def __init__(self, limit: int = 0, width: int = 0) -> None:
        self.limit = limit  # how many rows are kept; 0 for all
        self.width = width  # how many characters of a row are kept; 0 for all
        self.rows: list[list[Run]] = []
        self.dropped = 0  # rows past the limit
        self._row: list[Run] = []
        self._column = 0
        self._open = False  # whether a row has been started and not ended

    def add(self, text: str, face: str) -> None:
        if not text:
            return
        self._open = True
        if self.width and self._column >= self.width:
            return
        if self.width and self._column + len(text) > self.width:
            text = text[: self.width - self._column] + "…"
        self._column += len(text)
        if self._row and self._row[-1][1] == face:
            self._row[-1] = (self._row[-1][0] + text, face)
        else:
            self._row.append((text, face))

    def tab(self, face: str) -> None:
        self.add(" " * (TAB - self._column % TAB), face)

    def back(self) -> None:
        """Take the last character of the row away: a backspace."""
        if self._row:
            text, face = self._row[-1]
            self._row[-1:] = [(text[:-1], face)] if len(text) > 1 else []
            self._column -= 1

    def restart(self) -> None:
        """Start the row again: a carriage return, as a progress bar sends."""
        self._row, self._column = [], 0

    def end(self, *, empty: bool = False) -> None:
        """End the row.  With EMPTY, a row that nothing was put in is a row too."""
        if not (self._open or empty):
            return
        if self.limit and len(self.rows) >= self.limit:
            self.dropped += 1
        else:
            self.rows.append(self._row)
        self._row, self._column, self._open = [], 0, False

    def finish(self) -> list[list[Run]]:
        self.end()
        return self.rows


def rows(text: str, *, limit: int = 0, width: int = 0) -> Rows:
    """TEXT as rows of runs.  A newline at the very end starts no row."""
    out = Rows(limit, width)
    attr: Attr = DEFAULT
    face = ""
    at = 0
    length = len(text)
    while at < length:
        match = _ESCAPE.search(text, at)
        stop = match.start() if match else length
        if stop > at:
            _plain(out, text[at:stop], face)
        if match is None:
            break
        if match.group(1) is not None:
            attr = _apply(attr, match.group(1))
            face = "" if attr == DEFAULT else face_name(attr)
        at = max(match.end(), stop + 1)
    out.finish()
    return out


def _plain(out: Rows, text: str, face: str) -> None:
    text = text.replace("\r\n", "\n")
    for index, line in enumerate(text.split("\n")):
        if index:
            out.end(empty=True)  # an empty line is a row
        if not line:
            continue
        if "\r" in line or "\t" in line or "\b" in line or _CONTROL.search(line):
            for piece in re.split(r"([\r\t\b])", _CONTROL.sub("", line)):
                if piece == "\r":
                    out.restart()
                elif piece == "\t":
                    out.tab(face)
                elif piece == "\b":
                    out.back()
                else:
                    out.add(piece, face)
        else:
            out.add(line, face)


def strip(text: str) -> str:
    """TEXT with its escape sequences and control characters left out."""
    return _CONTROL.sub("", _ESCAPE.sub("", text.replace("\r\n", "\n"))).replace("\r", "")
