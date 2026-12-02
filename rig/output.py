"""The output of a program that is not on a terminal (ENGINE 11.4): its
colours, and the places that it names.

`Ansi` takes the escape sequences out of the text and says which colours
each part has.  `patterns` is the table that finds a file and a line in a
line of output, and `find_places` applies it.  `Writer` adds output to the
end of a buffer with the colours as faces and the places as links.
"""

from __future__ import annotations

import bisect
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig.options import Option
from rig.ownership import caller_module, ownership
from rig.stability import provisional
from rig.terminal.screen import DEFAULT, Attr, sgr

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.text.buffer import Buffer

MAX_LINE = 2000  # characters of a line beyond which it is not searched for places
MAX_HELD = 4096  # characters of an unfinished escape sequence that are waited for
GENERAL = "file-line-column"  # the pattern that matches nearly everything

Option(
    "output_place_limit",
    int,
    2000,
    "The number of places in one program's output that are made links.",
    minimum=1,
    group="Processes",
)


# -- escape sequences ---------------------------------------------------------------

_TOKEN = re.compile(
    r"\x1b\[([0-?]*)[ -/]*([@-~])"  # a CSI sequence: its parameters, and what it is
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"  # an OSC string
    r"|\x1b[PX^_][^\x1b]*\x1b\\"  # the other strings
    r"|\x1b[ -/]+[0-~]"  # an escape with intermediates: a character set
    r"|\x1b(?![\[\]PX^_])[0-~]"  # an escape of two characters
    r"|[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f]"  # a control character, but not tab or newline
)
# The start of a sequence of `_TOKEN` whose end has not arrived.
_PARTIAL = re.compile(r"\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]*\x1b?|[PX^_][^\x1b]*\x1b?|[ -/]*)")
_SGR = re.compile(r"[0-9;:]*")

Piece = tuple[str, Attr]


class Ansi:
    """Takes text with escape sequences in it, a chunk at a time, and gives
    the text without them."""

    def __init__(self) -> None:
        self.attr: Attr = DEFAULT
        self._held = ""  # the start of a sequence that the chunk ended in

    def feed(self, data: str) -> list[Piece]:
        """The text of DATA in pieces, each with the colours it is in.  A
        carriage return is a piece of its own, `"\\r"`.  Every other control
        character but newline and tab is left out, and so is every escape
        sequence; the ones that set colours are acted on."""
        data = self._held + data
        self._held = ""
        pieces: list[Piece] = []
        at = 0
        for found in _TOKEN.finditer(data):
            if found.start() > at:
                self._text(pieces, data[at : found.start()], last=False)
            at = found.end()
            token = found.group()
            if token == "\r":
                pieces.append(("\r", DEFAULT))
            elif token == "\b":
                # What a terminal would write over: the character before it.
                if pieces and pieces[-1][0][-1] not in "\r\n":
                    text, attr = pieces.pop()
                    if len(text) > 1:
                        pieces.append((text[:-1], attr))
            elif found.group(2) == "m" and _SGR.fullmatch(found.group(1)):
                self.attr = sgr(self.attr, found.group(1))
        self._text(pieces, data[at:], last=True)
        return pieces

    def _text(self, pieces: list[Piece], text: str, *, last: bool) -> None:
        """Add TEXT, which no whole sequence is in.  An escape character in
        it starts a sequence that is cut short or is not one."""
        while (at := text.find("\x1b")) >= 0:
            if last and len(text) - at <= MAX_HELD and _PARTIAL.fullmatch(text, at):
                self._held = text[at:]
                text = text[:at]
                break
            text = text[:at] + text[at + 1 :]
        if not text:
            return
        if pieces and pieces[-1][1] == self.attr and pieces[-1][0] != "\r":
            text = pieces.pop()[0] + text
        pieces.append((text, self.attr))


# -- places ---------------------------------------------------------------------


@provisional("0.1")
@dataclass(frozen=True)
class Pattern:
    """What finds a place in a line of output.  REGEX has the named groups
    `file` and `line`, and may have `column`, which is counted from 1."""

    name: str
    regex: re.Pattern[str]


@provisional("0.1")
@dataclass(frozen=True)
class Place:
    """A place that a line of output names: where in the line, and the file
    as it is written there, the line, and the column counted from 0."""

    start: int
    end: int
    file: str
    line: int
    column: int = 0


# The patterns, in the order they are tried.  Evaluating this module again
# must not lose the ones that others added.
patterns: list[Pattern] = globals().get("patterns", [])


def _remove_pattern(name: str) -> None:
    patterns[:] = [pattern for pattern in patterns if pattern.name != name]


@provisional("0.1")
def add_pattern(
    name: str, regex: str | re.Pattern[str], *, before: str | None = GENERAL
) -> Pattern:
    """Add a pattern that finds places in the output of programs.

    REGEX is searched for in each line.  Its group `file` is the file, as an
    absolute path or one relative to the directory the program ran in; its
    group `line` is the line; a group `column`, if it has one, is the column
    counted from 1.  The whole match becomes the link.  The pattern is tried
    before the one called BEFORE, which is the general `file:line:column`
    unless another is named, and last of all with None.  Adding a NAME again
    replaces the pattern of that name where it is.
    """
    compiled = re.compile(regex) if isinstance(regex, str) else regex
    missing = {"file", "line"} - set(compiled.groupindex)
    if missing:
        raise ValueError(f"the pattern {name} has no group called {' or '.join(sorted(missing))}")
    made = Pattern(name, compiled)
    names = [pattern.name for pattern in patterns]
    if name in names:
        patterns[names.index(name)] = made
    elif before in names:
        patterns.insert(names.index(before), made)
    else:
        patterns.append(made)
    ownership.record(caller_module(), "output pattern", name, lambda: _remove_pattern(name))
    return made


# A file's name as the general patterns take it: no space, colon, quote,
# bracket or comma in it, with a drive letter before it perhaps.  It starts
# where a name can start, and not in the middle of one.
_FILE = r"""(?<![\w./\\:~-])(?P<file>(?:[A-Za-z]:[\\/])?[\w./~\\-][^\s:"'`()\[\]<>,;]*)"""

add_pattern("python-traceback", r'File "(?P<file>[^"\n]+)", line (?P<line>\d+)', before=None)
add_pattern(
    "file-paren-line", _FILE + r"\((?P<line>\d+)(?:,(?P<column>\d+))?\)(?=\s*:)", before=None
)
add_pattern(GENERAL, _FILE + r":(?P<line>\d+)(?::(?P<column>\d+))?", before=None)


@provisional("0.1")
def find_places(line: str, table: Iterable[Pattern] | None = None) -> list[Place]:
    """The places that LINE names, in the order they are in it.  Where two
    patterns match the same text, the one earlier in the table has it."""
    found: list[Place] = []
    for pattern in patterns if table is None else table:
        for match in pattern.regex.finditer(line):
            start, end = match.span()
            if start == end or any(start < p.end and p.start < end for p in found):
                continue
            groups = match.groupdict()
            try:
                number = int(groups["line"])
                column = int(groups.get("column") or 1)
            except TypeError, ValueError:
                continue  # a pattern of someone's whose group is not a number
            found.append(Place(start, end, str(groups["file"]), number, max(0, column - 1)))
    found.sort(key=lambda place: place.start)
    return found


@provisional("0.1")
def resolve(file: str, cwd: str | Path) -> str:
    """FILE as an absolute path: itself, or under CWD if it is relative."""
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(file)))


# -- writing it to a buffer -------------------------------------------------------


@provisional("0.1")
def forget_colours(buffer: Buffer) -> None:
    """Take from BUFFER the colours that a `Writer` gave its text.  For a
    buffer of output that is emptied and written to by other means."""
    buffer.providers[:] = [
        provider
        for provider in buffer.providers
        if not isinstance(getattr(provider, "__self__", None), Writer)
    ]


@provisional("0.1")
class Writer:
    """Adds a program's output to the end of BUFFER as it arrives.

    Give `write` to `ed.spawn` as `on_output`, and call `close` when the
    program has exited.  CWD is the directory the program runs in, which a
    relative file in its output is taken to be under.  `places` is the count
    of places found so far.
    """

    def __init__(
        self,
        buffer: Buffer,
        cwd: str | Path | None = None,
        *,
        exists: Callable[[str], bool] | None = None,
    ) -> None:
        from rig.editor import current

        self.editor: Editor = current()
        self.buffer = buffer
        self.cwd = str(cwd) if cwd is not None else os.getcwd()
        self.places = 0
        self._exists = exists if exists is not None else os.path.isfile
        self._known: dict[str, str] = {}  # a file as written, to its path, once it is found
        self._ansi = Ansi()
        self._returned = False  # a carriage return came, and nothing after it yet
        # The coloured runs, in order.  A position here is one of the whole
        # output: the buffer's, plus what has been dropped from its start.
        self._dropped = 0
        self._starts: list[int] = []
        self._ends: list[int] = []
        self._faces: list[str] = []
        self._names: dict[Attr, str] = {}
        forget_colours(buffer)  # it may have had another program's output
        buffer.providers.append(self.colours)

    @provisional("0.1")
    def write(self, text: str) -> None:
        """Add TEXT, which is the next of the output."""
        parts: list[str] = []
        runs: list[tuple[int, int, Attr]] = []
        length = 0
        for chunk, attr in self._ansi.feed(text):
            if chunk == "\r":
                self._add("".join(parts), runs)
                parts, runs, length = [], [], 0
                self._returned = True
                continue
            if self._returned:
                self._returned = False
                if not chunk.startswith("\n"):
                    self._erase_line()  # what follows is written over the line
            if attr != DEFAULT:
                runs.append((length, length + len(chunk), attr))
            parts.append(chunk)
            length += len(chunk)
        self._add("".join(parts), runs)

    @provisional("0.1")
    def close(self) -> None:
        """There is no more output.  A last line with no end is given one."""
        buffer = self.buffer
        if buffer.line_start(buffer.line_count) < len(buffer):
            self._add("\n", [])

    @provisional("0.1")
    def note(self, text: str) -> None:
        """Add TEXT that is the editor's own and not the program's, such as
        a last line that says how the program ended.  Nothing in it is taken
        as an escape sequence or as a place."""
        self._add(text, [], link=False)

    def colours(self, buffer: Buffer, start: int, end: int) -> Iterable[tuple[int, int, str, int]]:
        """The decoration provider of the buffer (ENGINE 5.4): the runs of
        colour between START and END."""
        dropped = self._dropped
        starts, ends, faces = self._starts, self._ends, self._faces
        index = bisect.bisect_right(ends, start + dropped)
        while index < len(starts) and starts[index] < end + dropped:
            yield max(0, starts[index] - dropped), ends[index] - dropped, faces[index], 0
            index += 1

    # -- the parts of it -------------------------------------------------------

    def _add(self, text: str, runs: list[tuple[int, int, Attr]], *, link: bool = True) -> None:
        from rig.proc import append_output

        if not text:
            return
        buffer = self.buffer
        unfinished = buffer.line_start(buffer.line_count)  # the line that has no end yet
        dropped = append_output(self.editor, buffer, text)
        self._dropped += dropped
        base = len(buffer) - len(text) + self._dropped
        for start, end, attr in runs:
            self._run(base + start, base + end, attr)
        if dropped:
            gone = bisect.bisect_right(self._ends, self._dropped)
            del self._starts[:gone], self._ends[:gone], self._faces[:gone]
        if link and "\n" in text:
            self._link(max(0, unfinished - dropped), buffer.line_start(buffer.line_count))

    def _run(self, start: int, end: int, attr: Attr) -> None:
        name = self._names.get(attr)
        if name is None:
            from rig.terminal.term import face_name

            if len(self._names) > 4096:
                self._names.clear()
            name = self._names[attr] = face_name(attr)
        if self._ends and self._ends[-1] == start and self._faces[-1] == name:
            self._ends[-1] = end  # more of the run before it
            return
        self._starts.append(start)
        self._ends.append(end)
        self._faces.append(name)

    def _erase_line(self) -> None:
        """Remove what the line that has no end yet holds."""
        buffer = self.buffer
        start = buffer.line_start(buffer.line_count)
        if start >= len(buffer):
            return
        read_only, buffer.read_only = buffer.read_only, False
        try:
            buffer.delete(start, len(buffer))
        finally:
            buffer.read_only = read_only
        buffer.undo.clear()
        buffer.saved_tick = buffer.tick
        at = start + self._dropped
        keep = bisect.bisect_left(self._starts, at)
        del self._starts[keep:], self._ends[keep:], self._faces[keep:]
        if self._ends and self._ends[-1] > at:
            self._ends[-1] = at

    def _path(self, file: str) -> str | None:
        """The path of FILE as the output wrote it, if there is such a file.
        A file that is not there is looked for again the next time: a later
        step of a build may make it."""
        known = self._known.get(file)
        if known is None:
            path = resolve(file, self.cwd)
            if not self._exists(path):
                return None
            if len(self._known) > 4096:
                self._known.clear()
            known = self._known[file] = path
        return known

    def _link(self, start: int, end: int) -> None:
        """Make links of the places in the whole lines from START to END."""
        from rig import results

        buffer = self.buffer
        layer = buffer.layer(results.LAYER)
        limit = int(self.editor.options.output_place_limit)
        at = start
        for line in buffer[start:end].split("\n"):
            if line and len(line) <= MAX_LINE:
                for place in find_places(line):
                    path = self._path(place.file)
                    if path is None:
                        continue
                    self.places += 1
                    if self.places <= limit:
                        jump: Any = (path, place.line, place.column)
                        layer.add(
                            at + place.start,
                            at + place.end,
                            priority=1,
                            face="link",
                            jump=jump,
                            result=True,
                        )
            at += len(line) + 1
