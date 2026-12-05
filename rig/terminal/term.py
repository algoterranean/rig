"""A program on a pseudo-terminal, shown in a buffer (doc/TERMINAL.md 4).

The buffer's text is what has scrolled off the top of the screen, a line
for each row, and then the rows of the screen itself.  It is written by
this and by nothing else: what is typed in it goes to the program.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import errno
import os
import signal
import sys
from collections.abc import Callable, Iterable, Iterator, Mapping
from typing import TYPE_CHECKING, Any

from rig.display import faces as faces_module
from rig.display import themes
from rig.terminal.screen import (
    BOLD,
    DIM,
    ITALIC,
    REVERSE,
    STRIKE,
    UNDERLINE,
    Attr,
    Rendered,
    Screen,
)

if TYPE_CHECKING:
    from rig.display.faces import Attrs, FaceTable
    from rig.editor import Editor
    from rig.text.buffer import Buffer
    from rig.window import View

CHUNK = 65536
FLUSH_SECONDS = 0.004  # what is written is shown this long after the first of it
SYNC_SECONDS = 0.15  # the longest a program may hold the screen back (mode 2026)
FACE_PREFIX = "term"

# What is run in place of the program, to give it the terminal as its
# controlling terminal before it starts.  (Doing that in a function called
# between `fork` and `exec` is not safe in a process that has threads.)
_HELPER = (
    "import fcntl, os, sys, termios\n"
    "fcntl.ioctl(0, termios.TIOCSCTTY, 0)\n"
    "os.execvp(sys.argv[1], sys.argv[1:])\n"
)

_CUBE = (0, 95, 135, 175, 215, 255)
# The six colours of the palette that a theme has by name, by their numbers.
_HUES = {1: "red", 2: "green", 3: "yellow", 4: "blue", 5: "magenta", 6: "cyan"}


def supported() -> bool:
    """Whether this system has pseudo-terminals as this module uses them."""
    return sys.platform != "win32"


def palette_colour(table: FaceTable, index: int) -> str:
    """Colour INDEX of the 256, as "#rrggbb".  The first sixteen are the
    theme's: its hues, and greys between its text and its ground."""
    default = table.named.get("default", {})
    fg, bg = str(default.get("fg", "#d4d4d4")), str(default.get("bg", "#1e1e1e"))
    if index >= 232:
        level = 8 + 10 * (index - 232)
        return f"#{level:02x}{level:02x}{level:02x}"
    if index >= 16:
        index -= 16
        r, g, b = _CUBE[index // 36], _CUBE[index // 6 % 6], _CUBE[index % 6]
        return f"#{r:02x}{g:02x}{b:02x}"
    dark = table.appearance != "light"
    base, bright = index % 8, index >= 8
    if base in _HUES:
        hue = str(table.named.get(f"hue-{_HUES[base]}", {}).get("fg", fg))
        # The bright one of each is a step towards the text's own colour.
        return themes.blend(hue, fg, 0.7) if bright else hue
    if base == 0:  # black, and "bright black", which is a grey
        if bright:
            return themes.blend(fg, bg, 0.5)
        return themes.blend(fg, bg, 0.15) if dark else fg
    if bright:  # white
        return fg if dark else themes.blend(fg, bg, 0.25)
    return themes.blend(fg, bg, 0.85) if dark else themes.blend(fg, bg, 0.4)


def face_name(attr: Attr) -> str:
    """The name of the face for a cell's colours and flags."""
    fg, bg, flags = attr
    return f"{FACE_PREFIX}:{'' if fg is None else fg}:{'' if bg is None else bg}:{flags}"


def face_attrs(table: FaceTable, name: str) -> Attrs:
    """What a face named by `face_name` is, under the theme TABLE has."""
    try:
        _, fg_text, bg_text, flag_text = name.split(":")
        flags = int(flag_text)
    except ValueError:
        return {}

    def colour(text: str) -> str | None:
        if not text:
            return None
        if text.startswith("#"):
            return text if themes.is_colour(text) else None
        return palette_colour(table, max(0, min(255, int(text)))) if text.isdigit() else None

    default = table.named.get("default", {})
    fg, bg = colour(fg_text), colour(bg_text)
    if flags & REVERSE:
        fg, bg = bg or default.get("bg"), fg or default.get("fg")
    if flags & DIM:
        ground = bg or default.get("bg")
        if ground:
            fg = themes.blend(str(fg or default.get("fg", "#808080")), str(ground), 0.6)
    attrs: Attrs = {}
    if fg:
        attrs["fg"] = fg
    if bg:
        attrs["bg"] = bg
    if flags & BOLD:
        attrs["weight"] = "bold"
    if flags & ITALIC:
        attrs["slant"] = "italic"
    if flags & UNDERLINE:
        attrs["underline"] = True
    if flags & STRIKE:
        attrs["strike"] = True
    return attrs


faces_module.computed[FACE_PREFIX] = face_attrs


class Terminal:
    """One program, its pseudo-terminal, its screen and the buffer that shows it."""

    def __init__(
        self,
        editor: Editor,
        buffer: Buffer,
        argv: list[str],
        *,
        cwd: str | None = None,
        env: Mapping[str, str] | None = None,
        environment: Mapping[str, str] | None = None,
        cols: int = 80,
        rows: int = 24,
        on_exit: Callable[[Terminal], Any] | None = None,
    ) -> None:
        self.editor = editor
        self.buffer = buffer
        self.argv = argv
        self.cwd = cwd
        self.env = dict(env or {})
        # A whole environment, which the program is given in place of the
        # editor's.  The variables of `env` are laid over either.
        self.environment = None if environment is None else dict(environment)
        self.on_exit = on_exit
        self.screen = Screen(cols, rows)
        self.screen.reply = self.write
        self.screen.colours = self._colours
        self.pid: int | None = None
        self.returncode: int | None = None
        self.error: BaseException | None = None
        self.title = ""
        # Lines of the buffer above the screen: what has scrolled off.
        self.base = 0
        # For each line of the buffer, the parts of it that are not in the
        # default colours.
        self.attrs: list[tuple[tuple[int, int, Attr], ...]] = [()] * self.screen.rows
        # The rows of the screen as the buffer has them.
        self.shown: list[Rendered] = [("", ())] * self.screen.rows
        # Views that are to be put back at the screen: something was typed in them.
        self.snap: set[int] = set()
        # Views in which the mouse is held down: the cursor is the user's
        # until it is let go, so that a drag selects from where it began.
        self.held: set[int] = set()
        self._master: int | None = None
        self._process: asyncio.subprocess.Process | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._unsent = bytearray()
        self._writing = False
        self._closed = False  # `kill` was called: the program is not to run
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._flush: asyncio.TimerHandle | None = None
        self._held_since: float | None = None
        self._eof: asyncio.Event = asyncio.Event()
        self._done: asyncio.Event = asyncio.Event()
        self._names: dict[Attr, str] = {}
        self._write_buffer(0, len(buffer), "\n" * (self.screen.rows - 1))
        buffer.providers.append(self._faces)
        buffer.locals["terminal"] = self
        # Where a view of this is put when a command has been run in it
        # (`View.reveal`), and what a frontend is told of it (`View.info`).
        buffer.locals["reveal_anchor"] = self._anchor
        buffer.locals["grid"] = self._grid_info

    # -- the program -----------------------------------------------------------

    @property
    def running(self) -> bool:
        return not self._done.is_set()

    def start(self) -> None:
        self.editor.start_task(self._serve(), name=f"terminal {self.argv[0]}", owner=__name__)

    async def _serve(self) -> None:
        import pty
        import termios

        loop = self._loop = asyncio.get_running_loop()
        process: asyncio.subprocess.Process | None = None
        try:
            if self._closed:
                return  # closed before its program had been started
            try:
                master, slave = pty.openpty()
            except OSError as exc:
                self._failed(exc)
                return
            self._master = master
            try:
                termios.tcsetwinsize(master, (self.screen.rows, self.screen.cols))
                os.set_blocking(master, False)
                base = os.environ if self.environment is None else self.environment
                process = await asyncio.create_subprocess_exec(
                    sys.executable, "-I", "-S", "-c", _HELPER, *self.argv,
                    stdin=slave, stdout=slave, stderr=slave,
                    cwd=self.cwd, env={**base, **self.env}, start_new_session=True,
                )  # fmt: skip
            except (OSError, ValueError) as exc:
                self._failed(exc)
                return
            finally:
                os.close(slave)
            self._process = process
            self.pid = process.pid
            if self._closed:
                self.kill()  # closed while it was being started
            loop.add_reader(master, self._readable)
            if self._unsent:
                self._send()
            try:
                self.returncode = await process.wait()
                # What it wrote last may not have been read yet.  Something it
                # left running may hold the terminal open: that is not waited for.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._eof.wait(), 0.3)
            except BaseException:
                # The task was cancelled, or the engine is stopping: the program goes too.
                self._signal(signal.SIGHUP)
                self._signal(signal.SIGKILL)
                with contextlib.suppress(BaseException):
                    self.returncode = await asyncio.shield(process.wait())
                raise
        finally:
            self._close()
            if self.returncode is None:
                self.returncode = -1
            self._done.set()
            self.editor.guard("showing what a terminal wrote last", self.flush)
            if self.on_exit is not None:
                self.editor.guard(f"when {self.argv[0]} exited", self.on_exit, self)
            self.editor.update_frames()

    def _failed(self, exc: BaseException) -> None:
        self.error = exc
        self.returncode = 127
        self.screen.feed(f"Could not run {self.argv[0]}: {exc}\r\n")

    def _close(self) -> None:
        master, self._master = self._master, None
        if master is None:
            return
        loop = self._loop
        if loop is not None and not loop.is_closed():
            loop.remove_reader(master)
            loop.remove_writer(master)
        with contextlib.suppress(OSError):
            os.close(master)

    def _signal(self, signum: int) -> None:
        process = self._process
        if process is None:
            return
        with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
            os.killpg(process.pid, signum)

    def kill(self) -> None:
        """Stop the program, as closing a terminal's window does: it is told
        that the terminal has gone, and then made to go.  One whose program
        has not been started yet never starts it."""
        self._closed = True
        self._signal(signal.SIGHUP)
        loop = self._loop
        if loop is not None and self.running:
            loop.call_later(0.5, lambda: self._signal(signal.SIGKILL) if self.running else None)

    async def wait(self) -> int:
        await self._done.wait()
        return self.returncode if self.returncode is not None else -1

    # -- what goes to the program -------------------------------------------------

    def write(self, text: str) -> None:
        """Send TEXT to the program, as if it had been typed."""
        if not self.running:
            return
        self._unsent += text.encode("utf-8", errors="replace")
        if self._master is not None and not self._writing:
            self._send()

    def _send(self) -> None:
        master, loop = self._master, self._loop
        if master is None or loop is None:
            return
        try:
            while self._unsent:
                sent = os.write(master, bytes(self._unsent[:CHUNK]))
                del self._unsent[:sent]
        except BlockingIOError:
            # The program is not reading as fast as this is written: the rest
            # goes when there is room for it.
            if not self._writing:
                self._writing = True
                loop.add_writer(master, self._send)
            return
        except OSError:
            self._unsent.clear()
        if self._writing:
            self._writing = False
            loop.remove_writer(master)

    def resize(self, cols: int, rows: int) -> None:
        """The screen has room for COLS columns and ROWS rows now."""
        cols, rows = max(2, min(1000, cols)), max(1, min(500, rows))
        if (cols, rows) == (self.screen.cols, self.screen.rows):
            return
        self.screen.resize(cols, rows)
        if self._master is not None:
            import termios

            with contextlib.suppress(OSError):
                termios.tcsetwinsize(self._master, (rows, cols))  # the program is told (SIGWINCH)
        self.flush()

    # -- what the program writes ---------------------------------------------------

    def _readable(self) -> None:
        master = self._master
        if master is None:
            return
        try:
            data = os.read(master, CHUNK)
        except BlockingIOError, InterruptedError:
            return
        except OSError as exc:
            # Linux says that the other end has closed with an error.
            data = b""
            if exc.errno != errno.EIO:
                self.editor.message(f"Reading from a terminal: {exc}", kind="log")
        if not data:
            if self._loop is not None:
                self._loop.remove_reader(master)
            self._eof.set()
            return
        self.feed(self._decoder.decode(data))

    def feed(self, text: str) -> None:
        """Take TEXT as written by the program, and show it soon."""
        if not text:
            return
        self.editor.guard("reading what a terminal wrote", self.screen.feed, text)
        self._schedule()

    def _schedule(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            self.flush()
            return
        if self._flush is None:
            self._flush = loop.call_later(FLUSH_SECONDS, self._flush_soon)

    def _flush_soon(self) -> None:
        self._flush = None
        loop = self._loop
        if self.screen.synchronized and loop is not None:
            # The program is part of the way through drawing, and said so.
            now = loop.time()
            if self._held_since is None:
                self._held_since = now
            if now - self._held_since < SYNC_SECONDS:
                self._flush = loop.call_later(FLUSH_SECONDS, self._flush_soon)
                return
        self._held_since = None
        self.editor.guard("showing what a terminal wrote", self.flush)

    def views(self) -> Iterator[View]:
        """Every view of the buffer: those on show, and those put away with
        a project that is not."""
        editor = self.editor
        for frame in list(editor.frames.values()):
            for view in list(frame.views.values()):
                if view.buffer is self.buffer:
                    yield view
        for workspace in editor.workspaces:
            for arrangement in workspace.arrangements.values():
                for view in arrangement.views.values():
                    if view.buffer is self.buffer:
                        yield view

    def flush(self) -> None:
        """Bring the buffer into line with the screen."""
        buffer = self.buffer
        if buffer.locals.get("terminal") is not self:
            return  # the buffer has been killed
        screen = self.screen
        scrolled = screen.take_scrolled()
        new = [row.render() for row in scrolled]
        new.extend(row.render() for row in screen.grid)
        # The cursor's row has text as far as the cursor, so that the cursor
        # has a place in it.
        at = len(scrolled) + screen.y
        offset = screen.cursor_offset()
        text, runs = new[at]
        if len(text) < offset:
            new[at] = (text + " " * (offset - len(text)), runs)

        old = self.shown
        limit = min(len(old), len(new))
        same = 0
        while same < limit and old[same] == new[same]:
            same += 1
        tail = 0
        while tail < limit - same and old[-1 - tail] == new[-1 - tail]:
            tail += 1
        was = old[same : len(old) - tail]
        now = new[same : len(new) - tail]
        if was or now:
            first = self.base + same + 1  # the first line of the buffer that differs
            if [text for text, _ in was] == [text for text, _ in now]:
                self.attrs[first - 1 : first - 1 + len(was)] = [runs for _, runs in now]
                buffer.invalidate_lines(first, first + len(now) - 1)
            else:
                self.attrs[first - 1 : first - 1 + len(was)] = [runs for _, runs in now]
                self._replace_lines(first, len(was), [text for text, _ in now])
        self.base += len(scrolled)
        self.shown = new[len(scrolled) :]
        self._trim()
        # Nothing here is an edit: there is nothing to undo and nothing to save.
        buffer.undo.clear()
        buffer.saved_tick = buffer.tick

        self.place_cursors()
        if screen.title_changed:
            screen.title_changed = False
            self.title = screen.title
        self.editor.update_frames()

    def place_cursors(self) -> None:
        """Put the cursor of each view where the program has its cursor.  A
        view in which something is selected is left: the selection is the
        user's, to copy, until something is typed."""
        screen = self.screen
        buffer = self.buffer
        line = min(buffer.line_count, self.base + screen.y + 1)
        position = min(buffer.line_end(line), buffer.position(line, screen.cursor_offset()))
        shape = "hidden" if not screen.cursor_visible else screen.cursor_shape
        for view in self.views():
            snapped = view.id in self.snap
            if snapped or (view.id not in self.held and all(s.empty for s in view.selections)):
                if view.selections.ranges() != [(position, position)]:
                    view.selections.set([(position, position)])
            if view.shape != shape:
                view.shape = shape
                view.frame.schedule_update()

    def _trim(self) -> None:
        """Drop the oldest of what has scrolled off, past what is kept."""
        screen = self.screen
        limit = max(0, int(self.editor.options.terminal_scrollback))
        cut = 0
        if screen.clear_history:
            screen.clear_history = False
            cut = self.base
        elif self.base > limit + max(50, limit // 10):
            cut = self.base - limit
        if cut > 0:
            self._write_buffer(0, self.buffer.line_start(cut + 1), "")
            del self.attrs[:cut]
            self.base -= cut

    def _replace_lines(self, first: int, count: int, lines: list[str]) -> None:
        """Put LINES in place of the COUNT lines of the buffer from FIRST."""
        buffer = self.buffer
        total = buffer.line_count
        if count and lines:
            start, end = buffer.line_start(first), buffer.line_end(first + count - 1)
            self._write_buffer(start, end, "\n".join(lines))
        elif count:
            if first + count - 1 >= total:  # the last lines: the break before them goes too
                start = buffer.line_end(first - 1) if first > 1 else 0
                self._write_buffer(start, len(buffer), "")
            else:
                self._write_buffer(buffer.line_start(first), buffer.line_start(first + count), "")
        elif first > total:
            self._write_buffer(len(buffer), len(buffer), "\n" + "\n".join(lines))
        else:
            start = buffer.line_start(first)
            self._write_buffer(start, start, "\n".join(lines) + "\n")

    def _write_buffer(self, start: int, end: int, text: str) -> None:
        buffer = self.buffer
        read_only, buffer.read_only = buffer.read_only, False
        try:
            buffer.replace(start, end, text)
        finally:
            buffer.read_only = read_only

    # -- what the display asks -------------------------------------------------------

    def _faces(self, buffer: Buffer, start: int, end: int) -> Iterable[tuple[int, int, str, int]]:
        """The decoration provider of the buffer (ENGINE 5.4): the colours of its cells."""
        first = buffer.line_of(start)
        last = buffer.line_of(end)
        names = self._names
        for line in range(first, last + 1):
            if line > len(self.attrs):
                break
            runs = self.attrs[line - 1]
            if not runs:
                continue
            at = buffer.line_start(line)
            for run_start, run_end, attr in runs:
                name = names.get(attr)
                if name is None:
                    if len(names) > 4096:
                        names.clear()
                    name = names[attr] = face_name(attr)
                yield at + run_start, at + run_end, name, 0

    def _colours(self) -> tuple[str, str] | None:
        default = self.editor.faces.named.get("default", {})
        fg, bg = default.get("fg"), default.get("bg")
        return (str(fg), str(bg)) if fg and bg else None

    def _anchor(self, view: View) -> tuple[int, str] | None:
        """Where VIEW is put after a command: at the screen if something was
        typed, and otherwise where it is."""
        if view.id not in self.snap:
            return None
        self.snap.discard(view.id)
        # "end", and not the line the screen starts at: by the time a
        # frontend hears of it the program may have written more.
        return self.base + 1, "end"

    def _grid_info(self) -> dict[str, Any]:
        """What a frontend is told of a view of this (ENGINE 4.3, `win_info`)."""
        screen = self.screen
        return {"rows": screen.rows, "wheel": bool(screen.mouse or screen.alternate)}

    def cell_at(self, line: int, offset: int) -> tuple[int, int] | None:
        """The column and row of the screen that OFFSET of LINE of the buffer
        is in, or None if that line is not on the screen."""
        row = line - self.base - 1
        if not 0 <= row < self.screen.rows:
            return None
        column = 0
        chars = self.screen.grid[row].chars
        while column < len(chars) - 1 and offset >= len(chars[column]):
            offset -= len(chars[column])
            column += 1
        return column, row
