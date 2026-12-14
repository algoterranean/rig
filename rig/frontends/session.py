"""A frontend's connection: applies `redraw`, lays out, reports viewports, answers requests.

Shared by the terminal frontend and the headless test client.  Everything
that arrives from the engine is handled on the client's reader thread, in
order, under `lock`; a geometry request is therefore always answered against
the redraw that preceded it.

The screen, top to bottom: the window's text, its modeline, and one or more
rows for the prompt or the latest message.
"""

from __future__ import annotations

import base64
import re
import threading
from collections.abc import Callable
from typing import Any

from rig.frontends import keymenu
from rig.frontends.model import FrameModel, ViewModel
from rig.frontends.monolayout import MonoView, text_cells
from rig.frontends.screen import MIN_ROWS, Arrangement, Rect, arrange, tab_line
from rig.rpc.api import PROTOCOL
from rig.testing.client import Client, NotReady
from rig.text.graphemes import text_width


def label_text(options: dict[str, Any]) -> str:
    """A minibuffer's label as text, with the switches that are on before it
    (SEARCH 10.3): `[.* Aa] Search: `."""
    label = "".join(str(run[1]) for run in options.get("label", []))
    on = [str(switch.get("text", "")) for switch in options.get("switches", []) if switch.get("on")]
    return f"[{' '.join(on)}] {label}" if on else label


class Session:
    def __init__(
        self,
        client: Client,
        rows: int = 24,
        cols: int = 80,
        *,
        auto_ack: bool = True,
        attach: dict[str, Any] | None = None,
    ) -> None:
        self.client = client
        self.rows = rows
        self.cols = cols
        self.auto_ack = auto_ack
        self.lock = threading.RLock()
        self.model = FrameModel()
        self.layouts: dict[int, MonoView] = {}
        self.unacked: list[int] = []
        self.batches = 0
        self.clipboard = ""  # stands in for the system clipboard
        # Files and a picture on that clipboard, which a paste into an
        # agent's input cell asks for before text (doc/ACP.md AT4).
        self.clipboard_files: list[str] = []
        self.clipboard_image: bytes | None = None
        self.open_frame_requests = 0
        self.outline_rows_folded = 0  # how many times `ui.fold_outline_rows` asked
        self.scale: int | None = None  # the last `ui.scale`, in percent
        self.on_redraw: Callable[[], None] | None = None
        self._reported: dict[int, tuple[int, int, int]] = {}
        self.arrangement = Arrangement()
        # Faces laid one over another (`combine`): the ids, and what each stands for.
        self._combined: dict[tuple[int, ...], int] = {}
        self._parts: dict[int, tuple[int, ...]] = {}
        self.placed: dict[int, Rect] = {}
        client.on_notification = self._notified
        client.request_handlers.update(
            {
                "layout.move": self._move,
                "layout.scroll": self._scroll,
                "layout.line_edge": self._line_edge,
                "layout.viewport": self._viewport,
                "layout.rect": self._rect,
                "clipboard.get": self._clipboard_get,
            }
        )
        options: dict[str, Any] = {"protocol": PROTOCOL, "capabilities": ["panels"]}
        options.update(attach or {})
        reply = client.call("ui.attach", options)
        self.frame_id: int = reply["frame"]
        self.token: str = reply["token"]

    # -- size ---------------------------------------------------------------

    def prompt_label(self) -> str:
        prompt = self.model.prompt
        if prompt is None:
            return ""
        return label_text(prompt[1])

    @property
    def prompt_rows(self) -> int:
        """Rows at the bottom for the prompt or a message: one, or more for a multi-line prompt."""
        prompt = self.model.prompt
        if prompt is None or not prompt[1].get("multiline"):
            return 1
        view, options = prompt
        low, high = int(options.get("min_lines", 1)), int(options.get("max_lines", 10))
        return max(1, min(max(low, view.line_count), high, self.rows - 3))

    @property
    def main_rows(self) -> int:
        """Rows above the prompt: the main area and the panels."""
        return max(MIN_ROWS, self.rows - self.prompt_rows)

    @property
    def text_rows(self) -> int:
        """Rows of text in the main view."""
        view = self.model.main_view
        rect = self.arrangement.views.get(view.id) if view is not None else None
        return rect.h if rect is not None else max(1, self.main_rows - 1)

    def _cursor_cell(self, view_id: Any, line: Any, offset: Any) -> tuple[int, int] | None:
        """Where a position is on screen, for a panel that floats beside it."""
        rect = self.placed.get(view_id)
        layout = self.layouts.get(view_id)
        if rect is None or layout is None or line is None:
            return None
        cell = layout.cursor_cell(int(line), int(offset or 0))
        return (rect.y + cell[0], rect.x + cell[1]) if cell is not None else None

    def _arrange(self) -> None:
        self.placed = self.arrangement.views
        self.arrangement = arrange(self.model.layout, self.cols, self.main_rows, self._cursor_cell)
        self.placed = self.arrangement.views

    def _size(self, view: ViewModel) -> tuple[int, int]:
        prompt = self.model.prompt
        if prompt is not None and prompt[0] is view:
            return max(1, self.cols - len(self.prompt_label())), self.prompt_rows
        rect = self.arrangement.views.get(view.id)
        if rect is not None:
            return max(1, rect.w), max(1, rect.h)
        # Not on screen: an inactive tab, a hidden panel, an inline minibuffer.
        return max(1, self.cols // 2), 1

    def resize(self, rows: int, cols: int) -> None:
        with self.lock:
            self.rows, self.cols = rows, cols
            self._relayout()

    # -- from the engine ----------------------------------------------------

    def _notified(self, method: str, params: list[Any]) -> None:
        if method == "clipboard.set":
            self.clipboard = str(params[1].get("text", ""))
            return
        if method == "ui.open_frame":
            self.open_frame_requests += 1
            return
        if method == "ui.fold_outline_rows":
            self.outline_rows_folded += 1
            return
        if method == "ui.scale":
            self.scale = int(params[0])
            return
        if method != "redraw":
            return
        with self.lock:
            flushed = self.model.apply(params[0])
            self.batches += 1
            self._relayout()
            self.client.retry_deferred()  # a question may have been waiting for these lines
            if self.auto_ack:
                for seq in flushed:
                    self.client.notify("view.ack", seq)
            else:
                self.unacked.extend(flushed)
        if self.on_redraw is not None:
            self.on_redraw()

    def _relayout(self) -> None:
        self._arrange()
        for view_id in list(self.layouts):
            if view_id not in self.model.views:
                del self.layouts[view_id]
                self._reported.pop(view_id, None)
        for view in self.model.views.values():
            layout = self.layout(view)
            size = self._size(view)
            if (layout.width, layout.height) != size:
                layout.resize(*size)
            layout.apply_pending_reveal()
        self._report_viewports()

    def layout(self, view: ViewModel) -> MonoView:
        layout = self.layouts.get(view.id)
        if layout is None or layout.model is not view:
            layout = self.layouts[view.id] = MonoView(view, *self._size(view))
        return layout

    def _report_viewports(self) -> None:
        for view in self.model.views.values():
            viewport = self.layout(view).viewport()
            if self._reported.get(view.id) != viewport:
                self._reported[view.id] = viewport
                at_end = viewport[1] >= view.line_count
                self.client.notify("view.viewport", view.id, *viewport, at_end)

    def ack(self) -> None:
        """Acknowledge every batch received so far (when not acknowledging automatically)."""
        with self.lock:
            pending, self.unacked = self.unacked, []
        for seq in pending:
            self.client.notify("view.ack", seq)

    def scroll(self, rows: int) -> None:
        """Scroll the main view, as a wheel would."""
        with self.lock:
            view = self.model.main_view
            if view is not None:
                self.layout(view).scroll_rows(rows)
                self._report_viewports()

    @property
    def focused(self) -> ViewModel | None:
        focus = self.model.focus
        return self.model.views.get(focus) if focus is not None else self.model.main_view

    def compose(self) -> list[list[tuple[str, int]]]:
        """The screen above the prompt rows, as rows of (text, face id) cells.

        A face id below zero is one of the frontend's own: -1 for the active
        tab, -2 for other tabs, -3 for rules and the edges of boxes, and one
        under -100 for faces laid over one another (`combine`).  A wide character is followed by a
        cell with no text.
        """
        with self.lock:
            cols, rows = self.cols, self.main_rows
            grid: list[list[tuple[str, int]]] = [[(" ", 0)] * cols for _ in range(rows)]

            def put(x: int, y: int, text: str, face: int, limit: int) -> int:
                for ch in text:
                    if x >= limit or not 0 <= y < rows or not 0 <= x < cols:
                        break
                    grid[y][x] = (ch, face)
                    x += 1
                return x

            def draw_view(view_id: int, rect: Rect) -> None:
                view = self.model.views.get(view_id)
                if view is None:
                    return
                layout = self.layout(view)
                gutter_face = self.model.ui_faces.get("gutter", 0)
                selection_face = self.model.ui_faces.get("selection", 0)
                sticky_face = self.model.ui_faces.get("sticky", 0)
                # What is selected, as ((line, offset), (line, offset)) pairs.
                selected = [
                    tuple(sorted(((sel[0], sel[1]), (sel[2], sel[3]))))
                    for sel in view.selections
                    if len(sel) >= 4 and (sel[0], sel[1]) != (sel[2], sel[3])
                ]
                right = min(cols, rect.x + rect.w)
                # The rows that sticky scroll pins are drawn over the first rows (FRONTEND 5.7).
                for dy, row in enumerate(layout.shown()[: rect.h]):
                    y = rect.y + dy
                    # A face for the whole row (a row of a diff) is under its text.
                    pinned = row is not None and row.pinned
                    line = view.line(row.line) if row is not None and not pinned else None
                    under = line[0].get("face", 0) if line is not None else 0
                    under = under if isinstance(under, int) else 0
                    if row is not None and row.below:
                        under = row.face  # a row of a block has the block's face
                    if pinned:
                        under = sticky_face  # the ground that tells a pinned row from the text
                    for x in range(rect.x, right):
                        if 0 <= y < rows:
                            grid[y][x] = (" ", 0)
                    if row is None:
                        continue
                    x = rect.x
                    for text, mark_face in layout.gutter_cells(row):
                        face = gutter_face if mark_face is None else mark_face
                        x = put(x, y, text, face, rect.x + rect.w)
                    for cell in row.cells:
                        if x + cell.width > rect.x + rect.w or not 0 <= y < rows:
                            break
                        if cell.width > 0 and x < cols:
                            at = (row.line, cell.offset if cell.offset is not None else -1)
                            chosen = (
                                cell.offset is not None
                                and not pinned
                                and any(low <= at < high for low, high in selected)
                            )
                            face = self.combine(under, cell.face, selection_face if chosen else 0)
                            grid[y][x] = (cell.text, face)
                            for extra in range(1, cell.width):
                                if x + extra < cols:
                                    grid[y][x + extra] = ("", face)
                            x += cell.width
                    if not 0 <= y < rows:
                        continue
                    # The end of a line that is selected is a cell of its own:
                    # an empty line that is selected would otherwise show nothing.
                    if (
                        row.last
                        and not pinned
                        and x < right
                        and any(low <= (row.line, row.end) < high for low, high in selected)
                    ):
                        grid[y][x] = (" ", self.combine(under, selection_face))
                        x += 1
                    if under:
                        for fill in range(x, right):
                            grid[y][fill] = (" ", under)

            arrangement = self.arrangement
            floating = {view_id for _, ids in arrangement.boxes for view_id in ids}
            for view_id, rect in arrangement.views.items():
                if view_id not in floating:
                    draw_view(view_id, rect)
            for view_id, x, y, width in arrangement.modelines:
                view = self.model.views.get(view_id)
                runs = (view.modeline if view is not None else None) or []
                face = runs[0][2] if runs else self.model.ui_faces.get("modeline", 0)
                # Measured in terminal columns: a name may have wide characters in it.
                left = text_cells("".join(str(run[1]) for run in runs))
                right = text_cells(
                    "".join(str(run[1]) for run in view.modeline_right) if view else ""
                )
                right_width = sum(w for _, w in right)
                if right_width >= width:
                    right, right_width = [], 0  # no room: the left-hand text matters more
                room = width - right_width
                shown: list[tuple[str, int]] = []
                for cell in left:
                    if cell[1] > room:
                        break
                    shown.append(cell)
                    room -= cell[1]
                for text, cell_width in (*shown, *([(" ", 1)] * room), *right):
                    if 0 <= y < rows and x + cell_width <= cols:
                        grid[y][x] = (text, face)
                        for extra in range(1, cell_width):
                            grid[y][x + extra] = ("", face)
                    x += cell_width
            for x, y, height in arrangement.rules:
                for dy in range(height):
                    put(x, y + dy, "│", -3, x + 1)
            boxed = {
                id(panel) for panel, *_ in arrangement.tablines if panel.get("mode") != "docked"
            }
            for panel, x, y, width in arrangement.tablines:
                if id(panel) in boxed:
                    continue
                for text, active in tab_line(panel, width):
                    x = put(x, y, text, -1 if active else -2, x + len(text))
            for box, view_ids in arrangement.boxes:
                for dy in range(box.h):
                    y = box.y + dy
                    if dy == 0:
                        line = "┌" + "─" * (box.w - 2) + "┐"
                    elif dy == box.h - 1:
                        line = "└" + "─" * (box.w - 2) + "┘"
                    else:
                        line = "│" + " " * (box.w - 2) + "│"
                    put(box.x, y, line, -3, box.x + box.w)
                for panel, x, y, width in arrangement.tablines:
                    if id(panel) in boxed and panel.get("active") in view_ids:
                        for text, active in tab_line(panel, width):
                            x = put(x, y, text, -1 if active else -2, x + len(text))
                for view_id in view_ids:
                    draw_view(view_id, arrangement.views[view_id])
            # A key menu is over the last rows, the whole width (doc/KEYMENUS.md 6).
            menu = self.key_menu_rows()
            for dy, pieces in enumerate(menu):
                y, x = rows - len(menu) + dy, 0
                ground = self._key_menu_face("")
                grid[y] = [(" ", ground)] * cols
                for text, role in pieces:
                    face = self._key_menu_face(role)
                    for cluster, wide in text_cells(text):
                        if x + wide > cols:
                            break
                        grid[y][x] = (cluster, face)
                        for extra in range(1, wide):
                            grid[y][x + extra] = ("", face)
                        x += wide
            return grid

    def key_menu_rows(self) -> list[list[tuple[str, str]]]:
        """The open key menu as rows of (text, role) pieces; none when none is open."""
        with self.lock:
            menu = self.model.keymenu
            if menu is None:
                return []
            return keymenu.rows(menu, self.cols, max(0, self.main_rows - 1))

    def _key_menu_face(self, role: str) -> int:
        """The face of one part of a key menu: the popup's, with another over it."""
        faces = self.model.ui_faces
        ground = faces.get("popup", 0)
        over = {"title": "popup-selected", "heading": "popup-note", "key": "accent",
                "value": "popup-note", "off": "popup-note"}.get(role)  # fmt: skip
        named = faces.get(over) if over else None
        return ground if named is None else self.combine(ground, named)

    def cursor_position(self) -> tuple[int, int] | None:
        """(row, column) of the focused view's cursor on screen, if it is in view."""
        with self.lock:
            focused = self.focused
            if focused is None or not focused.selections:
                return None
            sel = focused.selections[focused.primary]
            cell = self.layout(focused).cursor_cell(sel[2], sel[3])
            if cell is None:
                return None
            prompt = self.model.prompt
            if prompt is not None and focused is prompt[0]:
                return self.main_rows + cell[0], len(self.prompt_label()) + cell[1]
            rect = self.arrangement.views.get(focused.id)
            if rect is None or cell[0] >= rect.h:
                return None
            if rect.y + cell[0] >= self.main_rows - len(self.key_menu_rows()):
                return None  # under the key menu that is open
            return rect.y + cell[0], rect.x + cell[1]

    def popup_cell(self) -> tuple[int, int] | None:
        """(row, column) on screen of the place in a view's text that the
        popup is shown at.  None for the popup of the prompt, which has its
        own place, and when the place is not in view."""
        with self.lock:
            popup = self.model.popup
            prompt = self.model.prompt
            if popup is None or (prompt is not None and popup["view"] == prompt[0].id):
                return None
            return self._cursor_cell(popup["view"], popup["line"], popup["offset"])

    # -- faces ----------------------------------------------------------------

    def combine(self, *faces: int) -> int:
        """An id that stands for FACES laid one over another, the later over
        the earlier: a row's face, the text's, the selection's.  Ids made
        here are under -100, and mean something to `face_attrs` only."""
        key = tuple(face for face in faces if face)
        if len(key) < 2:
            return key[0] if key else 0
        found = self._combined.get(key)
        if found is None:
            found = self._combined[key] = -100 - len(self._combined)
            self._parts[found] = key
        return found

    def face_attrs(self, face: int) -> dict[str, Any]:
        """The attributes of a face the engine defined, or of one `combine` made."""
        parts = self._parts.get(face)
        if parts is None:
            return self.model.faces.get(face, {})
        merged: dict[str, Any] = {}
        for part in parts:
            merged.update(self.model.faces.get(part, {}))
        return merged

    def named_face(self, name: str) -> dict[str, Any] | None:
        """The attributes of the face the engine names NAME (`ui_faces`), if it names one."""
        face = self.model.ui_faces.get(name)
        return self.model.faces.get(face) if face is not None else None

    def bottom_kind(self) -> str:
        """The face of what the message row shows: "error", "warning", or "" for neither."""
        if self.model.prompt is not None or self.model.keys or not self.model.message:
            return ""
        kind = self.model.message[1]
        return kind if kind in ("error", "warning") else ""

    def bottom_text(self) -> str:
        """What the message row shows when there is no prompt."""
        text = self.model.message[0] if self.model.message else ""
        keys = self.model.keys
        return keys if keys else text

    # -- requests from the engine -------------------------------------------

    def _mono(self, view_id: int) -> MonoView:
        return self.layout(self.model.view(view_id))

    def _answer[T](self, view_id: int, compute: Callable[[MonoView], T]) -> T:
        """Answer a geometry request, but only from lines that are held.

        If the answer depended on a line this frontend does not hold, ask the
        engine for it and raise NotReady; the request is tried again when the
        next batch has been applied (FRONTEND 7).
        """
        with self.lock:
            mono = self._mono(view_id)
            model = mono.model
            top = (model.top_line, model.top_row)
            mono.missing.clear()
            result = compute(mono)
            if mono.missing:
                model.top_line, model.top_row = top  # undo any scrolling: it will be redone
                first, last = min(mono.missing), max(mono.missing)
                mono.missing.clear()
                self._reported.pop(view_id, None)  # the real viewport is reported again after
                # The view has not moved: whether its end is in view is as it was.
                at_end = mono.viewport()[1] >= model.line_count
                self.client.notify("view.viewport", view_id, first, last, mono.height, at_end)
                raise NotReady(f"lines {first} to {last}")
            self._report_viewports()
            return result

    def _move(self, view: int, positions: list[list[Any]], unit: str, count: int) -> Any:
        return self._answer(view, lambda mono: mono.move(positions, unit, count))

    def _scroll(self, view: int, position: list[Any], count: int) -> Any:
        return self._answer(view, lambda mono: mono.scroll(position, count))

    def _line_edge(self, view: int, line: int, offset: int, which: str) -> Any:
        return self._answer(view, lambda mono: mono.line_edge(line, offset, which))

    def _viewport(self, view: int) -> Any:
        with self.lock:
            first, last, page = self._mono(view).viewport()
            return {"first": first, "last": last, "page_lines": page}

    def _rect(self, view: int, line: int, offset: int) -> Any:
        return self._answer(view, lambda mono: mono.rect(line, offset))

    def _clipboard_get(self, which: str, formats: list[str]) -> Any:
        """The clipboard in the first of FORMATS that it holds (ENGINE 4.5)."""
        for wanted in formats:
            if wanted == "files" and self.clipboard_files:
                return {"files": list(self.clipboard_files)}
            if wanted == "image" and self.clipboard_image is not None:
                data = base64.b64encode(self.clipboard_image).decode("ascii")
                return {"image": {"data": data, "mime": "image/png"}}
        return {"text": self.clipboard}


# What is drawn for each character that a terminal would act on and not draw:
# a caret and a letter for those of ASCII, as `^[` for the escape, and the
# replacement character for those of the second set, one of which starts a
# control sequence in some terminals.  Line and paragraph separators are spaces.
_SHOWN = {
    **{code: "^" + chr(code ^ 0x40) for code in (*range(0x20), 0x7F)},
    **{code: "\ufffd" for code in range(0x80, 0xA0)},
    0x2028: " ",
    0x2029: " ",
}


def printable(text: str) -> str:
    """TEXT with each control character in it made visible, so that text
    from elsewhere (a language server's, a file's name) can be written to a
    terminal and do nothing but be shown."""
    return text if text.isprintable() else text.translate(_SHOWN)


def cut_cells(text: str, width: int) -> tuple[str, str]:
    """The start of TEXT that fits in WIDTH columns of a terminal, and the
    rest of it.  A character that takes two columns is not cut in half, and
    what takes no column is left out."""
    if width <= 0:
        return "", text
    if text.isascii():
        return text[:width], text[width:]
    cells = text_cells(text)
    used = 0
    for index, (_, wide) in enumerate(cells):
        if used + wide > width:
            return (
                "".join(cluster for cluster, _ in cells[:index]),
                "".join(cluster for cluster, _ in cells[index:]),
            )
        used += wide
    return "".join(cluster for cluster, _ in cells), ""


def fit_cells(text: str, width: int) -> str:
    """TEXT cut or padded with spaces to exactly WIDTH columns of a terminal."""
    shown = cut_cells(text, max(0, width))[0]
    return shown + " " * (max(0, width) - text_width(shown))


def _wrap_cells(line: str, width: int, indent: str) -> list[str]:
    """LINE as rows of no more than WIDTH columns, broken at its spaces.
    The rows after the first start with INDENT.  A word that is wider than a
    row is cut."""
    lead = line[: len(line) - len(line.lstrip(" "))]
    rows: list[str] = []
    row, used, gap = lead, text_width(lead), ""
    for piece in re.split(r"( +)", line[len(lead) :]):
        if not piece:
            continue
        if piece.isspace():
            gap = piece
            continue
        wide = text_width(piece)
        if used + len(gap) + wide <= width:
            row, used, gap = row + gap + piece, used + len(gap) + wide, ""
            continue
        if row.strip():
            rows.append(row)
            row, used = indent, text_width(indent)
        gap = ""
        while used + wide > width:
            head, piece = cut_cells(piece, width - used)
            if not head:  # not one character fits beside the indentation
                head, piece = cut_cells(piece, max(2, width))
                row = ""
            rows.append(row + head)
            row, used, wide = indent, text_width(indent), text_width(piece)
        row, used = row + piece, used + wide
    if row.strip() or not rows:
        rows.append(row.rstrip())
    return rows


def doc_rows(doc: str, width: int, rows: int) -> list[str]:
    """DOC as rows that are no wider than WIDTH columns, and no more than
    ROWS of them: what a popup shows beside its list, or in place of one
    (doc/LSP.md 7).  A long line is wrapped at its spaces, and what does not
    fit ends with an ellipsis.  Widths are those of a terminal, where some
    characters take two columns, and control characters are made visible."""
    width = max(1, width)
    found: list[str] = []
    for line in doc.replace("\r\n", "\n").replace("\r", "\n").strip("\n").split("\n"):
        line = printable(line.expandtabs(4).rstrip())
        indent = line[: len(line) - len(line.lstrip(" "))][: width // 2]
        found.extend(_wrap_cells(line, width, indent))
    if len(found) > rows > 0:
        found = found[:rows]
        found[-1] = cut_cells(found[-1], width - 1)[0] + "…"
    return found[: max(0, rows)]
