"""The reference terminal frontend.

It draws what `monolayout` lays out, translates terminal input into the
engine's key notation, and acknowledges each batch after painting it.
"""

from __future__ import annotations

import contextlib
import os
import select
import shutil
import signal
import sys
import termios
import tty
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from rig.frontends.session import Session, cut_cells, doc_rows, fit_cells, printable
from rig.testing.client import Client
from rig.text.graphemes import text_width

QUIT_KEY = "C-q"
# The text that a popup shows beside its list, or alone (doc/LSP.md 7): the
# columns that it needs to be drawn at all, the most that it takes, and the
# most rows of it when it is alone.
DOC_MIN = 30
DOC_WIDTH = 62
DOC_ROWS = 12

_CSI_KEYS = {
    "A": "<up>", "B": "<down>", "C": "<right>", "D": "<left>", "H": "<home>", "F": "<end>",
    "1~": "<home>", "2~": "<insert>", "3~": "<delete>", "4~": "<end>", "5~": "<prior>",
    "6~": "<next>", "7~": "<home>", "8~": "<end>", "Z": "S-<tab>",
}  # fmt: skip
_SS3_KEYS = {"A": "<up>", "B": "<down>", "C": "<right>", "D": "<left>", "H": "<home>",
             "F": "<end>", "P": "<f1>", "Q": "<f2>", "R": "<f3>", "S": "<f4>"}  # fmt: skip


def _plain(code: int) -> str:
    """Key notation for one code point with no escape prefix."""
    if code == 0x0D or code == 0x0A:
        return "<return>"
    if code == 0x09:
        return "<tab>"
    if code == 0x7F or code == 0x08:
        return "<backspace>"
    if code == 0x1B:
        return "<escape>"
    if code == 0x20:
        return "<space>"
    if code == 0:
        return "C-<space>"
    if code < 0x20:
        return "C-" + chr(code + 0x60) if code <= 26 else "C-" + chr(code + 0x40).lower()
    return chr(code)


def parse_keys(data: bytes) -> tuple[list[str], bytes]:
    """Translate terminal input into keys.  Returns the keys and any incomplete tail."""
    keys: list[str] = []
    text = data.decode("utf-8", errors="surrogateescape")
    i = 0
    while i < len(text):
        ch = text[i]
        if ch != "\x1b":
            if "\udc80" <= ch <= "\udcff":  # an incomplete UTF-8 sequence at the end
                return keys, text[i:].encode("utf-8", errors="surrogateescape")
            keys.append(_plain(ord(ch)))
            i += 1
            continue
        if i + 1 >= len(text):
            keys.append("<escape>")
            i += 1
        elif text[i + 1] == "[":
            j = i + 2
            while j < len(text) and not ("@" <= text[j] <= "~"):
                j += 1
            if j >= len(text):
                return keys, text[i:].encode("utf-8", errors="surrogateescape")
            body = text[i + 2 : j + 1]
            key = _CSI_KEYS.get(body)
            if key is None and ";" in body:  # modified keys: 1;5C is Control-right
                params, final = body[:-1].split(";"), body[-1]
                base = _CSI_KEYS.get(final) or _CSI_KEYS.get(params[0] + final)
                if base is not None and params[-1].isdigit():
                    bits = int(params[-1]) - 1
                    prefix = ("C-" if bits & 4 else "") + ("M-" if bits & 2 else "")
                    key = prefix + ("S-" if bits & 1 else "") + base
            if key is not None:
                keys.append(key)
            i = j + 1
        elif text[i + 1] == "O" and i + 2 < len(text):
            key = _SS3_KEYS.get(text[i + 2])
            if key is not None:
                keys.append(key)
            i += 3
        else:
            keys.append("M-" + _plain(ord(text[i + 1])))
            i += 2
    return keys, b""


def _rgb(colour: str) -> tuple[int, int, int] | None:
    if len(colour) == 4 and colour[0] == "#":
        colour = "#" + "".join(ch * 2 for ch in colour[1:])
    if len(colour) == 7 and colour[0] == "#":
        try:
            return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)
        except ValueError:
            return None
    return None


TRUECOLOR, INDEXED = "truecolor", "256"
# The six levels of each channel in the 256 colours' cube, and its 24 greys.
_CUBE = (0, 95, 135, 175, 215, 255)
_GREYS = tuple(8 + 10 * step for step in range(24))


def colour_depth(environ: Mapping[str, str]) -> str:
    """What the terminal this process is in can show (doc/THEMES.md T17):
    every colour, or the nearest of 256.  `RIG_COLOURS` says, where it is
    set; otherwise `COLORTERM`, which a terminal with every colour sets."""
    said = environ.get("RIG_COLOURS", "").lower()
    if said in (TRUECOLOR, "24bit"):
        return TRUECOLOR
    if said == INDEXED:
        return INDEXED
    return TRUECOLOR if environ.get("COLORTERM", "").lower() in (TRUECOLOR, "24bit") else INDEXED


def nearest_256(red: int, green: int, blue: int) -> int:
    """The index, of the 256 colours, of the one nearest to a colour.  The
    first sixteen are left out: they are whatever the terminal's user made them."""

    def level(channel: int) -> int:
        return min(range(6), key=lambda index: abs(_CUBE[index] - channel))

    r, g, b = level(red), level(green), level(blue)
    cube = (_CUBE[r], _CUBE[g], _CUBE[b])
    step = min(range(24), key=lambda index: abs(_GREYS[index] - (red + green + blue) / 3))
    grey = (_GREYS[step], _GREYS[step], _GREYS[step])

    def distance(colour: tuple[int, int, int]) -> int:
        return (colour[0] - red) ** 2 + (colour[1] - green) ** 2 + (colour[2] - blue) ** 2

    return 232 + step if distance(grey) < distance(cube) else 16 + 36 * r + 6 * g + b


def _colour_code(which: int, rgb: tuple[int, int, int], depth: str) -> str:
    if depth == INDEXED:
        return f"{which};5;{nearest_256(*rgb)}"
    return "{};2;{};{};{}".format(which, *rgb)


def sgr(attrs: dict[str, Any], base: dict[str, Any], depth: str = TRUECOLOR) -> str:
    """The escape sequence that selects a face, over the default face BASE."""
    merged = {**base, **attrs}
    codes = ["0"]
    fg = _rgb(str(merged.get("fg", "")))
    bg = _rgb(str(merged.get("bg", "")))
    if fg is not None:
        codes.append(_colour_code(38, fg, depth))
    if bg is not None:
        codes.append(_colour_code(48, bg, depth))
    if merged.get("weight") == "bold":
        codes.append("1")
    if merged.get("slant") == "italic":
        codes.append("3")
    if merged.get("underline"):
        codes.append("4")
    if merged.get("strike"):
        codes.append("9")
    return "\x1b[" + ";".join(codes) + "m"


class Terminal:
    """Raw mode and the alternate screen, restored on exit."""

    def __init__(self) -> None:
        self.fd = sys.stdin.fileno()
        self._saved: list[Any] | None = None

    def __enter__(self) -> Terminal:
        self._saved = termios.tcgetattr(self.fd)
        tty.setraw(self.fd)
        self.write("\x1b[?1049h\x1b[?25l")
        return self

    def __exit__(self, *exc: object) -> None:
        self.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        if self._saved is not None:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self._saved)

    def write(self, text: str) -> None:
        data = text.encode("utf-8", errors="replace")
        while data:
            written = os.write(sys.stdout.fileno(), data)
            data = data[written:]

    def size(self) -> tuple[int, int]:
        size = shutil.get_terminal_size((80, 24))
        return size.lines, size.columns


class Tui:
    def __init__(self, session: Session, terminal: Terminal) -> None:
        self.session = session
        self.terminal = terminal
        # What this terminal can show, which only this process can tell.
        self.depth = colour_depth(os.environ)
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_w, False)
        session.on_redraw = self.wake
        self._bells = 0  # how many of the engine's bells this terminal has rung

    def wake(self) -> None:
        with contextlib.suppress(OSError):
            os.write(self._wake_w, b"x")

    # -- drawing ------------------------------------------------------------

    def draw(self) -> None:
        session = self.session
        with session.lock:
            if session.model.main_view is None:
                return
            base = session.model.faces.get(0, {})
            width = session.cols
            main_rows = session.main_rows
            depth = self.depth
            out: list[str] = ["\x1b[?25l\x1b[H"]
            if session.model.bells != self._bells:
                # The engine rang: the terminal's own bell says so.
                self._bells = session.model.bells
                out.append("\a")
            plain = sgr({}, base, depth)

            def named(name: str, otherwise: str, over: str = "") -> str:
                """The style of the face the engine names NAME; or, from an
                engine that names none, what was drawn before there was one."""
                found = session.named_face(name)
                if found is None:
                    return plain + otherwise
                under = session.named_face(over) if over else None
                return sgr({**(under or {}), **found}, base, depth)

            # The current tab of a panel; its other tabs; the lines around things.
            own = {
                -1: named("tab-active", "\x1b[7m"),
                -2: named("tab", "\x1b[2m"),
                -3: named("chrome-border", "\x1b[2m"),
            }
            for y, cells in enumerate(session.compose()):
                out.append(f"\x1b[{y + 1};1H")
                current: int | None = None
                for text, face in cells:
                    if face != current:
                        current = face
                        style = own.get(face) or sgr(session.face_attrs(face), base, depth)
                        out.append("\x1b[0m" + style)
                    out.append(text)
            out.append("\x1b[0m")

            # Under the main area: the prompt, or the latest message.
            prompt = session.model.prompt
            label = session.prompt_label()
            bottom: list[str] = []
            if prompt is not None:
                rendered = session.layout(prompt[0]).render()
                bottom = [
                    (label if i == 0 else " " * len(label)) + r for i, r in enumerate(rendered)
                ]
                first_style = named("prompt", "")
            else:
                bottom = [session.bottom_text()]
                # A message is in the face of its kind: an error's, a warning's.
                first_style = named(session.bottom_kind(), "") if session.bottom_kind() else plain
            for i in range(session.prompt_rows):
                text = (bottom[i] if i < len(bottom) else "")[:width].ljust(width)
                at = f"\x1b[{main_rows + 1 + i};1H"
                if i == 0 and prompt is not None:
                    cut = min(len(label), width)
                    out.append(at + first_style + text[:cut] + "\x1b[0m" + plain + text[cut:])
                else:
                    out.append(at + (first_style if i == 0 else plain) + text + "\x1b[0m")

            # Completion candidates, drawn over the last rows of the main
            # area: as many as fit, with the one that is highlighted among them.
            popup = session.model.popup
            doc = str(popup.get("doc") or "") if popup is not None else ""
            row_style = named("popup", "")
            if popup is not None and popup["items"]:
                room = max(1, min(8, main_rows - 2))
                selected = int(popup["selected"])
                start = max(0, min(selected - room + 1, len(popup["items"]) - room))
                # What a list holds may come from outside the editor, as a
                # language server's candidates do: it is drawn, and no more.
                items = [
                    (printable(str(item[0])), printable(str(item[1])))
                    for item in popup["items"][start : start + room]
                ]
                first_row = main_rows - len(items) + 1
                column, wide = 1, width
                cell = session.popup_cell()
                if cell is not None:
                    # A list at a place in the text (doc/TYPING.md 4.3): under
                    # that row, or over it when there is no room under it, and
                    # as wide as its longest item.
                    wide = min(width, max(text_width(f" {i[0]}  {i[1]} ") for i in items))
                    under = cell[0] + 2
                    first_row = (
                        under if under + len(items) - 1 <= main_rows else cell[0] + 1 - len(items)
                    )
                    first_row = max(1, first_row)
                    column = max(1, min(cell[1] + 1, width - wide + 1))
                chosen_style = named("popup-selected", "\x1b[7m", over="popup")
                for i, item in enumerate(items):
                    text = cut_cells(f" {item[0]}  ", wide)[0]
                    is_chosen = start + i == selected
                    style = chosen_style if is_chosen else row_style
                    note_style = style if is_chosen else named("popup-note", "", over="popup")
                    note = fit_cells(item[1], wide - text_width(text))
                    at = f"\x1b[{first_row + i};{column}H"
                    out.append(at + style + text + "\x1b[0m" + note_style + note + "\x1b[0m")
                # The documentation of the chosen item, to the right of the
                # list where there is room for it (doc/LSP.md 7).
                beside = width - (column + wide)
                if cell is not None and doc and beside >= DOC_MIN:
                    shown = doc_rows(doc, min(DOC_WIDTH, beside) - 2, main_rows - first_row + 1)
                    doc_wide = max(text_width(line) for line in shown) + 2
                    for i, line in enumerate(shown):
                        at = f"\x1b[{first_row + i};{column + wide + 1}H"
                        out.append(at + row_style + fit_cells(f" {line}", doc_wide) + "\x1b[0m")
            elif popup is not None and doc:
                # Text alone, at a place in the text: what is known of a name.
                cell = session.popup_cell()
                shown = doc_rows(doc, min(DOC_WIDTH, width) - 2, min(DOC_ROWS, main_rows - 1))
                if cell is not None and shown:
                    doc_wide = max(text_width(line) for line in shown) + 2
                    under = cell[0] + 2
                    first_row = (
                        under if under + len(shown) - 1 <= main_rows else cell[0] + 1 - len(shown)
                    )
                    first_row = max(1, first_row)
                    column = max(1, min(cell[1] + 1, width - doc_wide + 1))
                    for i, line in enumerate(shown):
                        at = f"\x1b[{first_row + i};{column}H"
                        out.append(at + row_style + fit_cells(f" {line}", doc_wide) + "\x1b[0m")

            cursor = session.cursor_position()
            if cursor is not None:
                out.append(f"\x1b[{cursor[0] + 1};{cursor[1] + 1}H\x1b[?25h")
        self.terminal.write("".join(out))
        session.ack()

    # -- the loop -----------------------------------------------------------

    def run(self) -> None:
        session = self.session
        client = session.client
        resized = [False]

        def on_resize(signum: int, frame: object) -> None:
            resized[0] = True
            self.wake()

        previous = signal.signal(signal.SIGWINCH, on_resize)
        pending = b""
        try:
            self.draw()
            while not client.closed.is_set():
                try:
                    ready, _, _ = select.select([self.terminal.fd, self._wake_r], [], [], 0.5)
                except InterruptedError:
                    ready = []
                if resized[0]:
                    resized[0] = False
                    session.resize(*self.terminal.size())
                    self.draw()
                if self._wake_r in ready:
                    os.read(self._wake_r, 4096)
                    self.draw()
                if self.terminal.fd in ready:
                    data = os.read(self.terminal.fd, 4096)
                    if not data:
                        return
                    keys, pending = parse_keys(pending + data)
                    for key in keys:
                        if key == QUIT_KEY:
                            return
                        client.notify("input.key", key)
                        if key == "C-g":
                            client.notify("input.interrupt")
        finally:
            signal.signal(signal.SIGWINCH, previous)


def run(socket_path: Path | str, file: str | None = None, *, token: str | None = None) -> None:
    """Attach to the engine at SOCKET_PATH, presenting TOKEN to it (ENGINE
    4.1), and run until the user quits."""
    if not sys.stdin.isatty():
        raise SystemExit("the terminal frontend needs a terminal")
    client = Client(socket_path, token=token)
    with Terminal() as terminal:
        rows, cols = terminal.size()
        session = Session(client, rows, cols, auto_ack=False)
        if file is not None:
            client.call("engine.call", "files.find", [str(Path(file).expanduser().resolve())])
        Tui(session, terminal).run()
    with contextlib.suppress(OSError):
        client.notify("ui.detach")
    client.close()
