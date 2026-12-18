"""Views, windows and frames (ENGINE 8.2 to 8.4), and what each frontend has been sent."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import secrets
import time
import weakref
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, cast

from rig import folding, sticky, vcs
from rig.debug import status as debug_status
from rig.display.faces import UI_FACES
from rig.display.view import below_uses, build_line, object_faces, piece_of, piece_start
from rig.errors import FrontendGone, NoFrame, RigError, RpcError
from rig.selection import JumpList, SelectionSet
from rig.stability import provisional
from rig.text.buffer import Buffer, Change
from rig.text.marker import Cursor, Marker

if TYPE_CHECKING:
    from rig import keymenu
    from rig.commands import PrefixArg
    from rig.editor import Editor
    from rig.keymap import Keymap
    from rig.macros import Step
    from rig.minibuffer import Minibuffer
    from rig.rpc.protocol import Connection
    from rig.workspace import Workspace

_view_ids = itertools.count(1)
_frame_ids = itertools.count(1)

# An edit that would send more lines than this at once is sent as a count,
# and the lines the frontend then asks to see are filled in afterwards.
SPLICE_LIMIT = 500
_LONG_SAID = "_long_lines_said"  # in a buffer's locals: the user was told that it has long lines
STALL_SECONDS = 2.0
GEOMETRY_TIMEOUT = 2.0


MAX_DIRTY_RANGES = 32


def merge_dirty(
    ranges: list[tuple[int, int, int]], line: int, removed: int, inserted: int
) -> list[tuple[int, int, int]]:
    """Add an edit to a list of changed line ranges.

    Each range is (first line now, lines there before, lines there now); they
    are sorted and do not touch.  The edit replaced REMOVED lines at LINE, in
    current numbering, with INSERTED lines.  Ranges it touches are merged with
    it, taking in the untouched lines between; ranges below it move.
    """
    above: list[tuple[int, int, int]] = []
    touched: list[tuple[int, int, int]] = []
    below: list[tuple[int, int, int]] = []
    for first, old, new in ranges:
        if first + new < line:
            above.append((first, old, new))
        elif first > line + removed:
            below.append((first + inserted - removed, old, new))
        else:
            touched.append((first, old, new))
    start, end = line, line + removed
    if touched:
        start = min(start, touched[0][0])
        end = max(end, touched[-1][0] + touched[-1][2])
    now = end - start
    before = now - sum(new - old for _, old, new in touched)
    merged = [*above, (start, before, now + inserted - removed), *below]
    merged = [r for r in merged if r[1] or r[2]]
    if len(merged) > MAX_DIRTY_RANGES:  # too fragmented to be worth tracking separately
        start = merged[0][0]
        now = merged[-1][0] + merged[-1][2] - start
        merged = [(start, now - sum(new - old for _, old, new in merged), now)]
    return merged


def _noted(mode: Any, name: str) -> str:
    """NAME, the name of a minor mode, with what the mode has to say of its
    buffer after it: "conflict:2"."""
    note = mode.note()
    return f"{name}:{note}" if note else name


@provisional("0.1")
class View:
    """A buffer as shown somewhere: selections, a viewport, and sync state for one frame."""

    def __init__(self, frame: Frame, buffer: Buffer) -> None:
        self.id = next(_view_ids)
        self.frame = frame
        self.shape = "block"
        # (first visible line, last visible line, lines per page), as last reported.
        self.viewport: tuple[int, int, int] | None = None
        # Whether the last line of the text was in view, as the frontend
        # said with that viewport; None if it did not say.  It is true of
        # the text that the frontend had then, which may be some writes
        # behind the buffer: a view that follows the end of a conversation
        # is known by it, however far its frontend lags (doc/ACP.md 26.2).
        self.at_end: bool | None = None
        self.goal_x: float | None = None
        # The columns and rows of the default face that the view has room
        # for, as a frontend last said of a view that is a grid (`view.grid`).
        self.grid: tuple[int, int] | None = None
        self.buffer: Buffer = buffer
        self.selections = SelectionSet(buffer)
        self.jumps = JumpList()
        self._held: tuple[int, int] | None = None  # lines the frontend holds, inclusive
        # Changed line ranges not yet sent: (first line now, lines before, lines now),
        # sorted and disjoint.
        self._dirty: list[tuple[int, int, int]] = []
        # Of the lines too long to send whole: where the piece that was sent
        # starts, by line number (ENGINE 8.3).
        self._pieces: dict[int, int] = {}
        self._drop_held = False
        self._sent_info: dict[str, Any] | None = None
        self._sent_selections: Any = None
        self._sent_modeline: Any = None
        self._reveal: tuple[int, int, str] | None = (1, 0, "top")
        # Whether that reveal puts the cursor at a chosen place on the screen.
        self._reveal_placed = False
        # Things to have done to the viewer of a file that is looked at (doc/MEDIA.md).
        self._media_actions: list[str] = []
        # The buffers that this view shows as a document, not as text
        # (doc/PREVIEW.md): the one it shows now, and its other tabs.
        self._previewed: weakref.WeakSet[Buffer] = weakref.WeakSet()
        self._sent_preview: int | None = None  # the version of the document the frontend has
        # Whether the next document sent is to be shown from a place the
        # frontend is told, not where the one before it was scrolled to.
        self._place_preview = True
        self._preview_actions: list[list[Any]] = []
        # The lines of the source that the frontend's preview shows, as last reported.
        self.preview_viewport: tuple[int, int] | None = None
        # The scopes that the frontend has for sticky scroll (ENGINE 4.3), and
        # the first lines of scopes as they were built, by line number.
        self._sent_scopes: list[list[Any]] = []
        self._scope_lines: dict[int, Any] = {}
        buffer.add_listener(self._on_change)
        frame.views[self.id] = self

    # -- what is shown ------------------------------------------------------

    @provisional("0.1")
    def show(self, buffer: Buffer) -> None:
        """Display BUFFER in this view."""
        if buffer is self.buffer:
            return
        self.buffer.remove_listener(self._on_change)
        # Keep this view's selections in the old buffer, and take up again the
        # ones it had in the new one.  They stay live meanwhile: they follow
        # edits, and code holding one (a command the debugger has paused, say)
        # can go on using it.
        self.buffer.locals.setdefault("_view_selections", {})[self.id] = self.selections
        self.buffer = buffer
        remembered = buffer.locals.get("_view_selections", {}).pop(self.id, None)
        self.selections = remembered if remembered is not None else SelectionSet(buffer)
        buffer.add_listener(self._on_change)
        # The frontend will be at the top of the new buffer.  It reports its
        # viewport only when that changes, so assume the page it had.
        if self.viewport is not None:
            page = self.viewport[2]
            self.viewport = (1, page, page)
        self.at_end = None
        self.goal_x = None
        self._dirty = []
        self._pieces.clear()
        self._scope_lines.clear()
        self._drop_held = self._held is not None
        self._held = None
        self._place_preview = True
        self._preview_actions = []
        self.preview_viewport = None
        line, offset = buffer.line_offset(self.cursor.pos)
        self._reveal = (line, offset, "center") if line > 1 else (1, 0, "top")
        self.frame.schedule_update()

    def forget(self, buffer: Buffer, instead: Buffer) -> None:
        """BUFFER can no longer be shown here (it is being killed, or has
        gone to another project): if this view shows it, show INSTEAD."""
        if self.buffer is buffer:
            self.show(instead)

    @provisional("0.1")
    def reveal(self, pos: int | None = None, align: str = "nearest") -> None:
        """Ask the frontend to scroll so POS (default: the cursor) is visible.

        ALIGN says where its line goes: `nearest` scrolls as little as shows
        it, and `center`, `top` and `bottom` put it at that place in the view.
        """
        line, offset = self.buffer.line_offset(self.cursor.pos if pos is None else pos)
        anchor: Any = self.buffer.locals.get("reveal_anchor")
        if pos is None and align == "nearest" and callable(anchor):
            # The buffer says where its views are put: a terminal's is at its
            # screen when something was typed in it, and is otherwise left.
            place: Any = anchor(self)
            if place is None:
                return
            line, offset, align = int(place[0]), 0, str(place[1])
        if self._reveal_placed and pos is None and align == "nearest":
            # The cursor is to be shown at a place that was chosen for it
            # (`hide_preview`).  The reveal that follows every command would
            # have it anywhere in sight, which that place is.
            if self._reveal is not None and self._reveal[:2] == (line, offset):
                return
        self._reveal_placed = False
        self._reveal = (line, offset, align)
        self.frame.schedule_update()

    @provisional("0.1")
    def recenter(self, align: str = "center") -> None:
        """Put the cursor's line at the `center`, `top` or `bottom` of the
        view.  The reveal that follows every command leaves it there."""
        self.reveal(self.cursor.pos, align)
        self._reveal_placed = True

    @property
    @provisional("0.1")
    def cursor(self) -> Cursor:
        """The primary selection's head."""
        return self.selections.primary.head

    @provisional("0.1")
    def embed(self, minibuffer: Minibuffer, pos: int, *, dock: bool = False) -> None:
        """Show MINIBUFFER inline in this view's buffer at POS; it moves with the text.

        With DOCK, it is drawn at the bottom of each window that shows the
        buffer, under the text and not in it, so that it stays in view as
        the text is scrolled.  POS then only says where it is in the buffer:
        at the end, as the input cell of a conversation is (doc/ACP.md 10.4)."""
        minibuffer.docked = dock
        span = self.buffer.layer("minibuffers").add(pos, pos, display=minibuffer.display())
        minibuffer.host = ("inline", self, span)
        self.frame.minibuffers[minibuffer.view.id] = minibuffer

    def close(self) -> None:
        self.buffer.remove_listener(self._on_change)
        self.selections.detach()
        self.frame.views.pop(self.id, None)

    # -- the buffer as a document (doc/PREVIEW.md) -----------------------------

    @property
    def preview(self) -> bool:
        """Whether this view shows its buffer as a document, in place of the text."""
        if self.buffer not in self._previewed or not self.frame.draws_preview:
            return False
        from rig import preview

        return preview.available(self.buffer)

    def show_preview(self, pos: int | None = None) -> None:
        """Show the buffer as a document, with POS where it was on the
        screen.  Without POS, show what the text view was showing."""
        from rig import preview

        buf = self.buffer
        if not self.frame.draws_preview:
            raise RigError("This frontend cannot draw a preview")
        if not preview.available(buf):
            mode = buf.mode
            raise RigError(f"{mode.display() if mode is not None else buf.name} has no preview")
        line, offset = buf.line_offset(self.cursor.pos if pos is None else pos)
        align = "same"
        seen = self.viewport
        if pos is None and seen is not None and not seen[0] <= line <= seen[1]:
            # The cursor is not what is seen: go by what is.
            line, offset, align = seen[0], 0, "top"
        self._previewed.add(buf)
        self._preview_actions = [["reveal", line, offset, align]]
        self.preview_viewport = None
        self.frame.schedule_update()

    def hide_preview(self, pos: int | None = None) -> None:
        """Show the buffer's text again.  With POS, which is where the
        cursor has been put, show it where it was in the document.  Without,
        show the text that the document was showing, and put the cursor in
        it if it is not there."""
        buf = self.buffer
        seen = self.preview_viewport
        self._previewed.discard(buf)
        self._preview_actions = []
        self.preview_viewport = None
        if pos is None:
            pos, align = self.cursor.pos, "center"
            if seen is not None and not seen[0] <= buf.line_of(pos) <= seen[1]:
                # The cursor is not in what the document was showing.  It is
                # put there, because the text is shown with its cursor in sight.
                pos, align = buf.line_start(max(1, min(seen[0], buf.line_count))), "top"
                self.selections.keep_primary()
                self.selections.primary.select(pos, pos)
        else:
            align = "same"
        self.reveal(pos, align)
        self._reveal_placed = True

    def scroll_preview(self, action: str) -> None:
        """Have the frontend scroll the document: by `page_down`, `page_up`,
        `line_down` or `line_up`, or to `top` or `bottom`."""
        self._preview_actions.append([action])
        self.frame.schedule_update()

    def _sync_preview(self, events: list[Any]) -> None:
        shown = None
        if self.preview:
            from rig import preview

            shown = preview.document(self.frame.editor, self.buffer)
        if shown is None:
            if self._sent_preview is not None:
                events.append(["preview", self.id, None])
                self._sent_preview = None
            self._preview_actions = []
            self._place_preview = True
            return
        if shown.version != self._sent_preview:
            # The frame is told where the pictures are before it is told to draw them.
            for resource in shown.resources:
                self.frame.use_resource(resource)
            events.append(["preview", self.id, {"version": shown.version, "blocks": shown.blocks}])
            self._sent_preview = shown.version
            if self._place_preview and not self._preview_actions:
                # Another tab's document, or a frontend that has just attached.
                seen = self.preview_viewport
                if seen is not None:
                    self._preview_actions = [["reveal", seen[0], 0, "top"]]
                else:
                    line, offset = self.buffer.line_offset(self.cursor.pos)
                    self._preview_actions = [["reveal", line, offset, "center"]]
        self._place_preview = False
        for action in self._preview_actions:
            events.append(["preview_action", self.id, *action])
        self._preview_actions = []

    def _on_change(self, change: Change) -> None:
        if self._pieces and change.lines[1] != change.lines[2]:
            # Lines came or went, so the long lines have other numbers.  The
            # cursor's is sent again; another starts from its beginning.
            self._pieces.clear()
        self._dirty = merge_dirty(self._dirty, *change.lines)
        if self._scope_lines:
            # The first lines of scopes that were built: one that the change
            # touched is built again, and so is every one below a change that
            # added or removed lines, which has another number now.
            first, removed, inserted = change.lines
            last = first + removed - 1 if removed == inserted else None
            self._scope_lines = {
                line: built
                for line, built in self._scope_lines.items()
                if line < first or (last is not None and line > last)
            }
        self.frame.schedule_update()

    # -- geometry -----------------------------------------------------------

    @provisional("0.1")
    async def move_visual(self, count: int, unit: str = "visual_line") -> None:
        """Move every cursor COUNT visual rows or pages, as the frontend lays them out.

        All the selections go to the frontend in one request (ENGINE 4.4).
        """
        buf = self.buffer
        selections = list(self.selections)
        positions = [[*buf.line_offset(s.head.pos), s.goal_x] for s in selections]
        tick = buf.tick
        try:
            reply = await self.frame.request("layout.move", self.id, positions, unit, count)
            if buf.changed_since(tick) or len(reply) != len(selections):
                raise LookupError("the buffer changed while the frontend was answering")
            targets = [
                (buf.position(max(1, min(buf.line_count, int(line))), int(offset)), goal)
                for line, offset, goal in reply
            ]
        except RpcError, FrontendGone, NoFrame, TimeoutError, LookupError, TypeError, ValueError:
            # No usable answer: fall back to logical lines.
            page = self.viewport[2] if self.viewport else 20
            lines = count * (page if unit == "page" else 1)
            folds = folding.existing(buf)
            for s in selections:
                if folds is not None and folds.closed:
                    # Lines inside a closed fold are not stepped onto.
                    line = buf.line_of(s.head.pos)
                    lines_on = folds.step(line, lines) - line
                    s.forward_line(lines_on)
                else:
                    s.forward_line(lines)
            return
        for s, (pos, goal) in zip(selections, targets, strict=True):
            s.move_to(pos if buf.is_boundary(pos) else buf.prev_boundary(pos))
            s.goal_x = goal

    @provisional("0.1")
    async def scroll(self, count: int) -> None:
        """Scroll COUNT visual rows, towards the end of the buffer when COUNT
        is positive.  The cursor stays where it is unless it would leave the
        view: the frontend then says where on the nearest row in view it
        goes (ENGINE 7.8), and a selection keeps its anchor.  Only the
        primary cursor is asked about, because it is the one that the view
        follows."""
        buf = self.buffer
        primary = self.selections.primary
        line, offset = buf.line_offset(primary.head.pos)
        tick = buf.tick
        try:
            reply = await self.frame.request(
                "layout.scroll", self.id, [line, offset, primary.goal_x], count
            )
            if buf.changed_since(tick):
                raise LookupError("the buffer changed while the frontend was answering")
            new_line, new_offset, goal = reply
            pos = buf.position(max(1, min(buf.line_count, int(new_line))), int(new_offset))
        except RpcError, FrontendGone, NoFrame, TimeoutError, LookupError, TypeError, ValueError:
            raise RigError("This frontend did not scroll the view") from None
        if (int(new_line), int(new_offset)) != (line, offset):
            pos = pos if buf.is_boundary(pos) else buf.prev_boundary(pos)
            if primary.empty:
                primary.move_to(pos)
            else:
                # What is selected stays selected up to where the cursor goes:
                # `move_to` would take the anchor along when nothing is extending.
                primary.select(primary.anchor.pos, pos)
            primary.goal_x = goal

    @provisional("0.1")
    async def visual_line_edge(self, which: str) -> int:
        """The position at the start or end of the visual row the cursor is on."""
        buf = self.buffer
        line, offset = buf.line_offset(self.cursor.pos)
        try:
            reply = await self.frame.request("layout.line_edge", self.id, line, offset, which)
            return buf.position(int(reply[0]), int(reply[1]))
        except RpcError, FrontendGone, NoFrame, TimeoutError, LookupError, TypeError, ValueError:
            return buf.line_start(line) if which == "start" else buf.line_end(line)

    # -- what the frontend is told ------------------------------------------

    def info(self) -> dict[str, Any]:
        options = self.buffer.options
        gutter: list[dict[str, Any]] = []
        for column in options.gutter_columns:
            if column == "numbers":
                if options.line_numbers != "off":
                    gutter.append({"id": "numbers", "kind": "numbers", "side": "left",
                                   "mode": options.line_numbers})  # fmt: skip
            else:
                gutter.append({"id": column, "kind": "marks", "side": "left", "width": 1})
        columns = options.gutter_columns
        if columns and folding.COLUMN not in columns and folding.has_column(self.buffer):
            # The twists of what can be folded, next to the text (ENGINE 5.9).
            # A view that was given no gutter (a preview, a prompt) gets none.
            gutter.append({"id": folding.COLUMN, "kind": "marks", "side": "left", "width": 1})
            folding.of(self.buffer).watch()
        info: dict[str, Any] = {
            "name": self.buffer.name,
            "line_count": self.buffer.line_count,
            "wrap": bool(options.wrap),
            "gutter": gutter,
            "margins": self.buffer.locals.get("margins", {"left": 0, "right": 0}),
            "max_width": self.buffer.locals.get("max_width"),
            # The same cap, in columns of the window's face (`ch`), which a font
            # of varying widths needs (doc/CONSISTENCY.md stage 4).
            "max_columns": self.buffer.locals.get("max_columns"),
            "tab_width": int(options.tab_width),
        }
        face = self.buffer.locals.get("face")
        if isinstance(face, str) and face:
            # A face for all of the text, under the faces of its runs: what a
            # conversation is drawn in, which is not the editor's font.
            face_id = self.frame.editor.faces.id_for(face)
            self.frame.use_face(face_id)
            info["face"] = face_id
        docked = self._docked()
        if docked is not None:
            # A minibuffer drawn under the text (`embed` with DOCK): what its
            # line says of it, which that line then does not draw (ENGINE 4.3).
            info["dock"] = docked
        pinned = sticky.limit(self)
        if pinned:
            info["sticky"] = pinned  # the most rows that sticky scroll pins (ENGINE 4.3)
        grid: Any = self.buffer.locals.get("grid")
        if grid is not None:
            # A grid of cells, such as a terminal's screen (doc/TERMINAL.md 6).
            info["grid"] = grid() if callable(grid) else grid
        if self.buffer.media is not None:
            # A file to be drawn in place of the text (doc/MEDIA.md).  The
            # frame is told where it is before it is told to show it.
            from rig import media

            shown = media.current(self.buffer)
            assert shown is not None
            resource = self.frame.editor.resources.file(shown.path, shown.kind, shown.mime)
            self.frame.use_resource(resource)
            info["media"] = {
                "kind": shown.kind,
                "resource": resource,
                "mime": shown.mime,
                "name": shown.path.name,
                "size": media.size_of(shown.path),
                "version": media.version_of(shown.path),
            }
        return info

    def selection_ranges(self) -> list[list[int]]:
        buf = self.buffer
        return [
            [*buf.line_offset(s.anchor.pos), *buf.line_offset(s.head.pos)] for s in self.selections
        ]

    def modeline(self) -> list[list[Any]] | None:
        return None

    def modeline_right(self) -> list[list[Any]]:
        """Runs for the right-hand end of the modeline."""
        return []

    def reset_sync(self) -> None:
        """Forget what the frontend has: it is about to be told everything again."""
        top = self.viewport[0] if self.viewport else 1
        self._held = None
        self._dirty = []
        self._pieces.clear()
        self._drop_held = False
        self._sent_info = None
        self._sent_selections = None
        self._sent_modeline = None
        self._sent_preview = None
        self._sent_scopes = []
        self._scope_lines.clear()
        self._place_preview = True
        self._reveal = (min(top, self.buffer.line_count), 0, "top")
        if self.viewport is None:
            # Never shown yet (a window a session has just made, say): there
            # is no place it was scrolled to, so it is shown with its cursor in view.
            line, offset = self.buffer.line_offset(self.cursor.pos)
            if line > 1:
                self._reveal = (line, offset, "center")

    def _piece(self, number: int, limit: int) -> tuple[int, int] | None:
        """The part of line NUMBER to send, if the line is longer than LIMIT:
        the piece that holds the primary cursor, or else the one that was
        last sent (ENGINE 8.3).  None for a line that is sent whole."""
        buf = self.buffer
        start = buf.line_start(number)
        length = buf.line_end(number) - start
        if length <= limit:
            self._pieces.pop(number, None)
            return None
        cursor = self.cursor.pos
        at = cursor - start if start <= cursor <= start + length else None
        begin = piece_start(length, limit, at, self._pieces.get(number, 0))
        self._pieces[number] = begin
        if not buf.locals.get(_LONG_SAID):
            buf.locals[_LONG_SAID] = True
            self.frame.editor.message(
                f"{buf.name} has lines longer than {limit:,} characters (long_line_limit): "
                "each is shown as the piece around the cursor, and is highlighted "
                "only up to that length",
                frame=self.frame,
            )
        return piece_of(buf, number, limit, begin)

    def _follow(self, limit: int) -> None:
        """Have the cursor's line sent again if it is a long one and the
        piece that holds the cursor is not the piece that was sent."""
        buf = self.buffer
        line = buf.line_of(self.cursor.pos)
        start = buf.line_start(line)
        length = buf.line_end(line) - start
        if length <= limit:
            return
        wanted = piece_start(length, limit, self.cursor.pos - start)
        held = self._held
        if self._pieces.get(line) != wanted and held is not None and held[0] <= line <= held[1]:
            self._dirty = merge_dirty(self._dirty, line, 1, 1)

    def _lines(self, first: int, last: int) -> list[Any]:
        faces = self.frame.editor.faces
        providers = self.buffer.providers
        folds = folding.existing(self.buffer)
        limit = int(self.buffer.options.get("long_line_limit", 0))
        typeset = "typeset" in self.frame.capabilities
        built: list[Any] = []
        for number in range(first, last + 1):
            if folds is not None and folds.hidden(number):
                built.append(folding.hidden_line())  # it has its number, and nothing to show
                continue
            piece = self._piece(number, limit) if limit > 0 else None
            line = build_line(
                self.buffer, number, faces, providers, part=piece, limit=limit, typeset=typeset
            )
            if folds is not None:
                folds.decorate(number, line, faces)
            self._use(line)
            built.append(line)
        return built

    def _use(self, line: Any) -> None:
        """Have the frame define the faces and resources that LINE, as it was
        built, is drawn with."""
        for run in line[1]:
            if len(run) == 3:
                self.frame.use_face(run[2])
            elif "image" in run[1]:
                self.frame.use_resource(run[1]["image"])
            elif "pdf" in run[1]:
                self.frame.use_resource(run[1]["pdf"])
            else:
                for face in object_faces(run[1]):
                    self.frame.use_face(face)
                # The previews of what a field's text attaches (doc/ACP.md 31.5).
                for item in run[1].get("above", ()):
                    if "image" in item:
                        self.frame.use_resource(item["image"])
        for mark in line[0].get("gutter", {}).values():
            self.frame.use_face(mark[1])
        if "face" in line[0]:
            self.frame.use_face(line[0]["face"])
        if "below" in line[0]:
            used, resources = below_uses(line[0]["below"])
            for face in used:
                self.frame.use_face(face)
            for resource in resources:
                self.frame.use_resource(resource)

    def _scope_line(self, number: int) -> Any:
        """Line NUMBER as the pinned row of a scope shows it (ENGINE 4.3): its
        text and marks, without the blocks that are drawn below it.  Of a line
        that is too long to send whole, the piece at its start."""
        built = self._scope_lines.get(number)
        if built is None:
            buf = self.buffer
            limit = int(buf.options.get("long_line_limit", 0))
            piece = piece_of(buf, number, limit, 0) if limit > 0 else None
            built = build_line(
                buf,
                number,
                self.frame.editor.faces,
                buf.providers,
                part=piece,
                limit=limit,
                typeset="typeset" in self.frame.capabilities,
            )
            built[0].pop("below", None)
            folds = folding.existing(buf)
            if folds is not None:
                folds.decorate(number, built, self.frame.editor.faces)
            self._use(built)
        return built

    def _sync_scopes(self, events: list[Any]) -> None:
        """Send the scopes that overlap the lines that the frontend holds, if
        they are not the ones it has (ENGINE 4.3)."""
        found: list[list[Any]] = []
        lines: dict[int, Any] = {}
        held = self._held
        if held is not None and sticky.limit(self):
            folds = folding.existing(self.buffer)
            for first, last, depth in sticky.of(self.buffer).overlapping(*held):
                if folds is not None and folds.hidden(first):
                    continue  # its first line is inside a closed fold
                lines[first] = self._scope_line(first)
                found.append([first, last, depth, lines[first]])
        self._scope_lines = lines  # only those of the scopes that are sent now
        if found != self._sent_scopes:
            events.append(["scopes", self.id, found])
            self._sent_scopes = found

    def _docked(self) -> dict[str, Any] | None:
        """What the line of the minibuffer that is docked in this view's
        buffer says of it, if one is."""
        for layer in self.buffer.layers:
            if layer.name == "minibuffers":
                for span in layer:
                    display = span.get("display")
                    if isinstance(display, dict) and "dock" in display:
                        return cast(dict[str, Any], display)
        return None

    def sync(self, events: list[Any]) -> None:
        """Append the events that bring the frontend's copy of this view up to date."""
        buf = self.buffer
        for prepare in tuple(buf.display_preparers):
            prepare()
        count = buf.line_count
        info = self.info()
        if info != self._sent_info:
            events.append(["win_info", self.id, info])
            self._sent_info = info
        if self._drop_held:
            events.append(["held", self.id, 1, 0])
            self._drop_held = False

        limit = int(self.buffer.options.get("long_line_limit", 0))
        if limit > 0:
            self._follow(limit)
        # Send the changed ranges from the bottom up, so the line numbers of
        # those still to come are the ones the frontend has.
        ranges, self._dirty = self._dirty, []
        shift = sum(new - old for _, old, new in ranges)
        for now, old, new in reversed(ranges):
            shift -= new - old
            self._send_change(events, now - shift, old, new, now)

        self._fill(events, count)
        self._sync_scopes(events)

        selections = [self.selection_ranges(), self.selections.primary_index, self.shape]
        if selections != self._sent_selections:
            events.append(["selections", self.id, selections[1], selections[0], self.shape])
            self._sent_selections = selections
        left = self.modeline()
        modeline = None if left is None else (left, self.modeline_right())
        if modeline != self._sent_modeline:
            if modeline is not None:
                left, right = modeline
                for run in (*left, *right):
                    self.frame.use_face(run[2])
                # The right-hand runs are left out when there are none.
                events.append(["modeline", self.id, left, *([right] if right else [])])
            else:
                events.append(["modeline", self.id, None])  # it had one, and has none now
            self._sent_modeline = modeline
        if self._reveal is not None:
            line, offset, align = self._reveal
            events.append(["reveal", self.id, min(line, count), offset, align])
            self._reveal = None
            self._reveal_placed = False
        for action in self._media_actions:
            events.append(["media_action", self.id, action])
        self._media_actions = []
        self._sync_preview(events)

    def _send_change(self, events: list[Any], first: int, old: int, new: int, now: int) -> None:
        """OLD lines at FIRST, in the frontend's numbering, became NEW lines, which
        are at NOW in the buffer."""
        if self.viewport is not None and first + old <= self.viewport[0] and self.viewport[0] > 1:
            # Lines came or went above what is on screen.  The frontend keeps
            # the same text in view, so its viewport moves by the difference.
            # (A viewport at the very top stays there instead.)
            v1, v2, page = self.viewport
            self.viewport = (v1 + new - old, v2 + new - old, page)
        if self._held is None:
            return
        h1, h2 = self._held
        if first + old <= h1:  # wholly above what is held: just renumber
            events.append(["lines", self.id, first, old, new])
            self._held = (h1 + new - old, h2 + new - old)
        elif first > h2:  # wholly below
            events.append(["lines", self.id, first, old, new])
        elif new > SPLICE_LIMIT:
            # Too much to send unasked.  Keep only what is above it.
            self._held = (h1, first - 1) if first > h1 else None
            events.append(
                ["held", self.id, h1 if first > h1 else 1, first - 1 if first > h1 else 0]
            )
            events.append(["lines", self.id, first, old, new])
        else:
            events.append(["lines", self.id, first, old, self._lines(now, now + new - 1)])
            before = max(0, first - h1)
            after = max(0, h2 - (first + old) + 1)
            start = min(h1, first)
            total = before + new + after
            self._held = (start, start + total - 1) if total > 0 else None

    def _fill(self, events: list[Any], count: int) -> None:
        """Send the lines around the viewport that the frontend does not hold yet."""
        if self.viewport is None:
            return
        v1, v2, page = self.viewport
        margin = max(2 * page, 40)
        want1 = max(1, min(v1, count) - margin)
        want2 = min(count, max(v2, v1) + margin)
        folds = folding.existing(self.buffer)
        if folds is not None and folds.closed:
            # The margin is of lines on show: a long closed fold in it would
            # otherwise leave the frontend without the text beyond the fold.
            want1 = folds.step(max(1, min(v1, count)), -margin)
            want2 = folds.step(min(count, max(v2, v1)), margin)
        if want2 < want1:
            return
        held = self._held
        if held is not None and (want1 > held[1] + 1 or want2 < held[0] - 1):
            events.append(["held", self.id, 1, 0])  # nowhere near: start again
            held = None
        if held is None:
            events.append(["lines", self.id, want1, want2 - want1 + 1, self._lines(want1, want2)])
            self._held = (want1, want2)
            return
        h1, h2 = held
        if want1 < h1:
            events.append(["lines", self.id, want1, h1 - want1, self._lines(want1, h1 - 1)])
            h1 = want1
        if want2 > h2:
            events.append(["lines", self.id, h2 + 1, want2 - h2, self._lines(h2 + 1, want2)])
            h2 = want2
        span = want2 - want1 + 1
        if h2 - h1 + 1 > 4 * span:  # holding far more than is useful: trim
            h1, h2 = max(h1, want1 - span), min(h2, want2 + span)
            events.append(["held", self.id, h1, h2])
        self._held = (h1, h2)

    def __repr__(self) -> str:
        return f"<{type(self).__name__} {self.id} on {self.buffer.name!r}>"


@provisional("0.1")
class Window(View):
    """A view in the frame's window tree.  It has a modeline, and tabs: the
    buffers of its project that were shown in it, of which it shows one
    (WORKSPACE 7)."""

    def __init__(self, frame: Frame, buffer: Buffer) -> None:
        super().__init__(frame, buffer)
        # Its own tabs, in its own order: each buffer shown in it, and those
        # of its project that no window had (`Frame.place_tabs`).
        self._tabs: list[Buffer] = [buffer]

    def _listed_tabs(self) -> list[Buffer]:
        """Its tabs that are its project's, in its order.  Those that are
        not its project's any more (closed, say) are forgotten."""
        frame = self.frame
        frame.place_tabs(self)
        workspace = frame.workspace_of(self)
        known = {id(b) for b in frame.editor.workspaces.listed(workspace)}
        self._tabs = [b for b in self._tabs if id(b) in known or b is self.buffer]
        if workspace.pinned:
            # The project's pinned tabs come first, in the order they were
            # pinned (WORKSPACE 7); the rest keep this window's order.
            place = {id(b): at for at, b in enumerate(workspace.pinned)}
            self._tabs.sort(key=lambda b: place.get(id(b), len(place)))  # stable
        return [b for b in self._tabs if id(b) in known]

    @property
    @provisional("0.1")
    def tabs(self) -> list[Buffer]:
        """This window's tabs, in its own order: the buffers of its project
        that were shown in it and not closed in it since.  A buffer it shows
        that is not one of its project's (one of the editor's own, in a
        project's window) comes last, and is a tab only while it shows it."""
        found = self._listed_tabs()
        if self.buffer not in found:
            found.append(self.buffer)
        return found

    def show(self, buffer: Buffer) -> None:
        """Display BUFFER here, which makes it one of this window's tabs: the
        last, if it was not one already."""
        if buffer not in self._tabs:
            self._tabs.append(buffer)
        super().show(buffer)

    @provisional("0.1")
    def close_tab(self, buffer: Buffer, instead: Buffer) -> None:
        """Take BUFFER's tab from this window alone: the buffer stays open,
        and is a tab of the other windows that have it.  If this window
        shows it, it shows the tab to the left, or to the right, or INSTEAD
        when there is no other."""
        self.forget(buffer, instead)
        self.frame.schedule_update()

    def forget(self, buffer: Buffer, instead: Buffer) -> None:
        """BUFFER's tab goes from this window: closed here, or the buffer is
        going (killed, or gone to another project).  If this window shows
        it, it shows the tab to its left, or to its right, or INSTEAD when
        there is no other."""
        if self.buffer is buffer:
            tabs = self.tabs
            index = tabs.index(buffer)
            # A neighbour that is the user's: not the log of messages, say, which
            # is a tab in the default project but not what anyone was working on.
            mine = [
                tab
                for tab in tabs
                if tab is buffer or tab.file is not None or not tab.name.startswith("*")
            ]
            if buffer in mine:
                index = mine.index(buffer)
            others = [tab for tab in mine if tab is not buffer]
            self.show(others[max(0, min(index, len(others)) - 1)] if others else instead)
        if buffer in self._tabs:
            self._tabs.remove(buffer)

    @provisional("0.1")
    def move_tab(self, index: int, to: int) -> None:
        """Move the tab at INDEX so that it is at TO.  The order is this
        window's own: the other windows and the project sidebar keep theirs."""
        tabs = self.tabs
        if not (0 <= index < len(tabs) and 0 <= to < len(tabs)):
            raise IndexError(f"no such tab: {index} to {to}")
        mine = self._listed_tabs()
        moving = tabs[index]
        if moving not in mine:
            return  # shown here, but not one of the project's: it has no place to move from
        # A pinned tab moves among the pinned, and any other after them. The
        # order of the pinned is the project's, so a pinned tab's move is
        # made there, and every window of the project follows.
        pinned = self.frame.workspace_of(self).pinned
        pins = sum(1 for b in mine if b in pinned)
        if moving in pinned:
            to = min(to, pins - 1)
            target = mine[to]
            if target is not moving:
                pinned.remove(moving)
                at = pinned.index(target)
                pinned.insert(at + 1 if to > mine.index(moving) else at, moving)
        else:
            to = max(to, pins)
            mine.remove(moving)
            mine.insert(min(to, len(mine)), moving)
            self._tabs = mine + [b for b in self._tabs if b not in mine]
        self.frame.schedule_update()

    def info(self) -> dict[str, Any]:
        info = super().info()
        frame = self.frame
        if frame.draws_workbench and frame.editor.options.get("tabs", True):
            from rig import filetree

            tabs: list[dict[str, Any]] = []
            for buffer in self.tabs:
                tab: dict[str, Any] = {
                    # What it says of itself, and its own name for the tooltip
                    # (doc/CONSISTENCY.md stage 3).
                    "title": tab_title(buffer),
                    "name": buffer.name,
                    "modified": bool(buffer.modified),
                    "active": buffer is self.buffer,
                }
                if frame.editor.workspaces.pinned(buffer):
                    tab["pinned"] = True
                if buffer.file is not None:
                    tab["path"] = str(buffer.file)
                    state = filetree.state_of(frame.editor, buffer)
                    if state is not None:
                        tab["git"] = state  # as its row in the project sidebar has it
                tabs.append(tab)
            info["tabs"] = tabs
        return info

    def modeline(self) -> list[list[Any]] | None:
        if self.frame.draws_workbench:
            # Its status bar says where the cursor is and in what mode, and a
            # tab says which buffer: the modeline is there if it is asked for.
            if not self.frame.editor.options.get("modeline", False):
                return None
            return self._modeline_items()
        buf = self.buffer
        line, _ = buf.line_offset(self.cursor.pos)
        state = "*" if buf.modified else "-"
        text = f" {state} {buf.name}   L{line} C{self.cursor.column} "
        mode = buf.mode
        names = [mode.title()] if mode is not None and mode.name != "fundamental" else []
        if names and self.preview:
            names[0] += " preview"  # the document is shown, not the text (doc/PREVIEW.md)
        names += [_noted(m, m.title()) for m in buf.minor_modes if m.name and m.name != "debug"]
        if names:
            text += f"  ({' '.join(names)}) "
        for status in debug_status.statuses(self.frame.editor):
            text += f"  [{status}] "
        return [[None, text, self.frame.editor.faces.id_for("modeline")]]

    def _modeline_items(self) -> list[list[Any]]:
        """The modeline for a frontend that draws the workbench: a run for each
        thing it says, each in a face of its own, for the frontend to set out
        as it sets out its status bar.  No run pads itself with spaces."""
        buf = self.buffer
        faces = self.frame.editor.faces
        plain = faces.id_for("modeline-bar")
        items: list[list[Any]] = []
        if buf.modified:
            items.append([None, "●", faces.id_for("modeline-modified")])
        items.append([None, buf.name, faces.id_for("modeline-name")])
        if buf.read_only:
            items.append([None, "Read-only", faces.id_for("modeline-dim")])
        if buf.mode is None or buf.mode.positions:
            line, _ = buf.line_offset(self.cursor.pos)
            items.append([None, f"Ln {line}, Col {self.cursor.column + 1}", plain])
        count = len(self.selections)
        if count > 1:
            items.append([None, f"{count} selections", plain])
        mode = buf.mode
        names = [mode.display()] if mode is not None and mode.name != "fundamental" else []
        if names and self.preview:
            names[0] += " Preview"  # the document is shown, not the text (doc/PREVIEW.md)
        names += [_noted(m, m.display()) for m in buf.minor_modes if m.name and m.name != "debug"]
        for name in names:
            items.append([None, name, faces.id_for("modeline-dim")])
        for status in debug_status.statuses(self.frame.editor):
            items.append([None, f"[{status}]", faces.id_for("modeline-alert")])
        return items

    def modeline_right(self) -> list[list[Any]]:
        branch = vcs.branch(self.buffer.file)
        if not branch:
            return []
        if self.frame.draws_workbench:
            face = self.frame.editor.faces.id_for("modeline-bar")
            return [[None, f"{vcs.BRANCH_SYMBOL} {branch}", face]]
        return [
            [None, f" {vcs.BRANCH_SYMBOL} {branch} ", self.frame.editor.faces.id_for("modeline")]
        ]


class Split:
    """A node of the window tree: its children side by side ("h") or one above
    another ("v"), sharing the space in the given ratios."""

    def __init__(self, direction: str, children: list[Any]) -> None:
        self.id = next(_view_ids)
        self.direction = direction
        self.children: list[Any] = children
        self.ratios: list[float] = [1 / len(children)] * len(children)

    def describe(self) -> list[Any]:
        return [
            "split",
            self.id,
            self.direction,
            [round(r, 4) for r in self.ratios],
            [c.describe() if isinstance(c, Split) else ["win", c.id] for c in self.children],
        ]


@provisional("0.1")
@dataclass(eq=False)
class Popup:
    """A list shown at a place in a view's text: `Frame.show_popup`."""

    view: View
    anchor: Marker  # where in the text the list is shown
    items: list[Any]  # `rig.completion.Candidate`s
    selected: int = 0  # the item that is highlighted, or -1 for none
    keymap: Any = None
    on_close: Callable[[], None] | None = None
    # Text that is shown beside the list, such as the documentation of the
    # item that is highlighted.  With no items it is all that is shown.
    doc: str = ""
    owner: str = ""  # what showed it, for whoever needs to tell its own from another's

    def live(self, focus: View) -> bool:
        """Whether the list can still be shown: its view has the keyboard and
        shows the buffer that the list was made for."""
        return focus is self.view and self.view.buffer is self.anchor.buffer


@provisional("0.1")
class Frame:
    """One attached frontend: its windows, and the pacing of updates to it (ENGINE 4.8)."""

    def __init__(self, editor: Editor, conn: Connection, capabilities: list[str]) -> None:
        self.id = next(_frame_ids)
        self.token = secrets.token_hex(16)
        self.editor = editor
        self.conn: Connection | None = conn
        self.capabilities = list(capabilities)
        self.views: dict[int, View] = {}
        self.title = "Rig"
        self.stalled = False
        self._faces_sent: set[int] = set()
        self._new_faces: list[int] = []
        self._resources_sent: set[int] = set()
        self._new_resources: list[int] = []
        self._gone_resources: list[int] = []
        self._faces_generation = -1
        self._seq = 0
        self._in_flight: set[int] = set()
        self._scheduled = False
        self._pending_reset = True
        self._sent_layout: Any = None
        self._sent_title: str | None = None
        self._sent_focus: int | None = None
        self._stall_timer: asyncio.TimerHandle | None = None
        self._expiry_timer: asyncio.TimerHandle | None = None
        # Input state (ENGINE 7.2, 7.6).
        self.prefix: PrefixArg | None = None
        self.last_command: tuple[str, tuple[Any, ...]] | None = None
        # What `repeat` runs again: one command's step, or a run of typing's.
        self.repeatable: list[Step] = []
        self.repeat_times = 1  # how many times a run of typing is typed again
        self.transient: Keymap | None = None
        self.pending_keys: list[str] = []
        self.key_waiters: list[asyncio.Future[str]] = []
        self.typing_run: tuple[tuple[int, int], int, int] = ((0, 0), 0, 0)
        self.last_event: Any = None
        self.key_times: list[float] = []  # arrival times of keys not yet shown (benchmark)
        # Minibuffers (ENGINE 7.5): the prompt stack, and every one by view id.
        self.prompts: list[Minibuffer] = []
        self.minibuffers: dict[int, Minibuffer] = {}
        self.places: list[str] = []
        self.last_clipboard: str | None = None
        self._sent_minibuffers: dict[int, Any] = {}
        # (text, kind, buttons): a button is [its label, the command it runs].
        self._messages: list[tuple[str, str, list[list[str]]]] = []
        self._bell = False  # whether the frontend is to be told to ring
        # (resource, name): a picture or a PDF to show enlarged (`show_media`).
        self._media_shown: list[tuple[int, str]] = []
        self._keys_text: str | None = None
        self._sent_keys: str | None = None
        self._keys_timer: asyncio.TimerHandle | None = None
        self._popup_dirty = False
        self._popup_shown = False
        # The list that is shown at a place in a view's text, if one is
        # (doc/TYPING.md 4.3).  A prompt's candidates are not this.
        self.popup: Popup | None = None
        self._sent_menu: Any = None
        # The key menu that is open, if one is (doc/KEYMENUS.md).
        self.key_menu: keymenu.Open | None = None
        self._sent_key_menu: Any = None
        scratch = editor.buffers.get("*scratch*")
        if scratch is None:  # an empty buffer is falsy, so test for None
            scratch = editor.buffers.new("*scratch*")
        self.window: Window = Window(self, scratch)
        self.focus: View = self.window
        # The main area: a tree of splits whose leaves are windows (ENGINE 8.2).
        self.root: Any = self.window
        # Panels by name (ENGINE 8.5).
        self.panels: dict[str, Any] = {}
        # The project this frame is showing (WORKSPACE 4).  The window tree,
        # the panels and the focus above are its; the layouts of the others
        # are kept with them until they are shown again.
        self.workspace: Workspace = editor.workspaces.none
        # The regions around the main area: which are shown, and how wide
        # (WORKSPACE 5.1).  Kept here so that a command or a key can toggle one.
        from rig import workbench

        self.regions: dict[str, dict[str, Any]] = workbench.default_regions(editor)
        self.sent_workbench: dict[str, Any] = {}
        # Whether the settings view is on show in this frame (doc/SETTINGS.md).
        self.settings_open = False
        # A setting for that view to search for, and how many times one has
        # been asked for: the count tells the same name asked for again apart.
        self.settings_find: str | None = None
        self.settings_finds = 0
        # A side-by-side diff on show in this frame, if there is one (WORKSPACE 8).
        self.diff: Any = None
        # Whether the layout a session kept for a frame has been given to this one.
        self.session_applied = False
        editor.frames[self.id] = self
        self.schedule_update()

    @property
    def attached(self) -> bool:
        return self.conn is not None and not self.conn.closed

    @property
    def busy(self) -> bool:
        """True while an update is on its way out or awaiting acknowledgement."""
        return self.attached and not self.stalled and (self._scheduled or bool(self._in_flight))

    # -- focus, minibuffers, messages -----------------------------------------

    @property
    def draws_workbench(self) -> bool:
        """Whether the frontend draws the meta bar, sidebars and status bar."""
        return "workbench" in self.capabilities

    @property
    def draws_preview(self) -> bool:
        """Whether the frontend said it draws a buffer as a document (doc/PREVIEW.md)."""
        return "preview" in self.capabilities

    @property
    def draws_menus(self) -> bool:
        """Whether the frontend said it shows a menu at the pointer when it is
        asked to, with `ui.context_menu`."""
        return "context_menu" in self.capabilities

    @property
    def draws_panels(self) -> bool:
        """Whether the frontend said it draws panels and splits when it attached."""
        return "panels" in self.capabilities

    # -- projects (WORKSPACE 4.2) ------------------------------------------------

    def owns(self, view: View) -> bool:
        """Whether VIEW is one of this frame's: on screen, or kept with a
        project that is not showing.  A command that switches projects still
        has the view it was started in."""
        if view.id in self.views:
            return True
        for workspace in self.editor.workspaces:
            kept = workspace.arrangements.get(self.id)
            if kept is not None and view.id in kept.views:
                return True
        return False

    def workspace_of(self, view: View) -> Workspace:
        """The project VIEW is laid out in: the one showing, or one put away
        that has kept it."""
        if view.id not in self.views:
            for workspace in self.editor.workspaces:
                kept = workspace.arrangements.get(self.id)
                if kept is not None and view.id in kept.views:
                    return workspace
        return self.workspace

    @provisional("0.1")
    def switch(self, workspace: Workspace) -> None:
        """Show another project: put away this one's windows, panels and
        focus as they are, and bring back the other's as they were left."""
        from rig.workspace import Arrangement, workspace_changed

        if workspace is self.workspace:
            return
        # A diff is not put away with its project: its windows would come
        # back with nothing keeping them a diff.
        if self.diff is not None:
            self.diff.end(close=True)
        # A prompt is a question asked in the project being left.  A
        # minibuffer that is embedded in a buffer's text is drawn by every
        # window that shows that text, in whichever project: its view stays
        # with the frame, and is not put away with the project's windows.
        embedded: dict[int, View] = {}
        for minibuffer in list(self.minibuffers.values()):
            if minibuffer.host[:1] != ("inline",):
                minibuffer.close()
            elif minibuffer.view.id in self.views:
                embedded[minibuffer.view.id] = minibuffer.view
        old = self.workspace
        kept = {key: view for key, view in self.views.items() if key not in embedded}
        old.arrangements[self.id] = Arrangement(
            self.root, self.window, self.focus, self.panels, kept
        )
        self.views.clear()
        found = workspace.arrangements.pop(self.id, None)
        if found is None:
            mine = self.editor.workspaces.showable(workspace)
            scratch = self.editor.buffers.get("*scratch*")
            buffer = mine[-1] if mine else scratch
            if buffer is None:
                buffer = self.editor.buffers.new("*scratch*")
            window = Window(self, buffer)  # which puts itself among the views
            self.root, self.window, self.focus, self.panels = window, window, window, {}
        else:
            self.views.update(found.views)
            self.root, self.window, self.focus = found.root, found.window, found.focus
            self.panels = found.panels
        self.views.update(embedded)
        self.workspace = workspace
        self.prefix = None
        self.clear_keys()
        workspace_changed.run(self)
        # Everything on screen is other views now: tell the frontend afresh.
        self.full_sync()

    # -- the window tree (ENGINE 8.2) -------------------------------------------

    def place_tabs(self, asking: Window) -> None:
        """Give each buffer of the project on show that no window of the
        main area has as a tab to the window with the keyboard: one opened
        by a program and shown nowhere, say, or a tab of a window that was
        closed (WORKSPACE 7).  ASKING is the window whose tabs are wanted:
        nothing is done for one that is not on screen."""
        if asking.id not in self.views:
            return  # put away with its project
        windows = self.windows()
        if asking not in windows:
            return  # not in the tree yet
        held = {id(b) for window in windows for b in window._tabs}  # pyright: ignore[reportPrivateUsage]
        lost = [b for b in self.editor.workspaces.listed(self.workspace) if id(b) not in held]
        if lost:
            target = self.window if self.window in windows else windows[0]
            target._tabs.extend(lost)  # pyright: ignore[reportPrivateUsage]

    @provisional("0.1")
    def windows(self) -> list[Window]:
        """The windows of the main area, in reading order."""
        found: list[Window] = []

        def walk(node: Any) -> None:
            if isinstance(node, Split):
                for child in node.children:
                    walk(child)
            else:
                found.append(node)

        walk(self.root)
        return found

    def _parent_of(self, target: Any, node: Any = None) -> Split | None:
        node = self.root if node is None else node
        if isinstance(node, Split):
            for child in node.children:
                if child is target:
                    return node
                found = self._parent_of(target, child)
                if found is not None:
                    return found
        return None

    @provisional("0.1")
    def split(self, window: Window, direction: str = "v", *, focus: bool = True) -> Window:
        """Divide WINDOW in two, the new one below it ("v") or to its right
        ("h"), showing the same buffer at the same place.  That buffer is
        the new window's one tab (WORKSPACE 7)."""
        if direction not in ("h", "v"):
            raise ValueError(f"not a direction: {direction}")
        new = Window(self, window.buffer)
        new.selections.set(window.selections.ranges(), window.selections.primary_index)
        new.viewport = window.viewport
        new.at_end = window.at_end
        parent = self._parent_of(window)
        if parent is not None and parent.direction == direction:
            # Another window in the same row or column: all of them share evenly.
            parent.children.insert(parent.children.index(window) + 1, new)
            parent.ratios = [1 / len(parent.children)] * len(parent.children)
        else:
            node = Split(direction, [window, new])
            if parent is None:
                self.root = node
            else:
                parent.children[parent.children.index(window)] = node
        if focus:
            self.focus_view(new)
        self.schedule_update()
        return new

    @provisional("0.1")
    def delete_window(self, window: Window) -> None:
        """Remove WINDOW from the main area; its neighbours take its space."""
        parent = self._parent_of(window)
        if parent is None:
            raise NoFrame("the only window cannot be removed")
        index = parent.children.index(window)
        parent.children.pop(index)
        if len(parent.children) == 1:
            # A split with one child left is replaced by that child.
            only = parent.children[0]
            above = self._parent_of(parent)
            if above is None:
                self.root = only
            else:
                above.children[above.children.index(parent)] = only
        else:
            parent.ratios = [1 / len(parent.children)] * len(parent.children)
        remaining = self.windows()
        neighbour = remaining[min(index, len(remaining) - 1)]
        if self.window is window:
            self.window = neighbour
        if self.focus is window:
            self.focus = neighbour
            self._popup_dirty = True
        window.close()
        self.schedule_update()

    @provisional("0.1")
    def balance(self) -> None:
        """Share the main area evenly: each window of a row has the same
        width, and each of a column the same height, however the splits
        that hold them are nested."""

        def span(node: Any, direction: str) -> int:
            # How many windows NODE has one after another in DIRECTION.
            if not isinstance(node, Split):
                return 1
            spans = [span(child, direction) for child in node.children]
            return sum(spans) if node.direction == direction else max(spans)

        def even(node: Any) -> None:
            if not isinstance(node, Split):
                return
            spans = [span(child, node.direction) for child in node.children]
            node.ratios = [s / sum(spans) for s in spans]
            for child in node.children:
                even(child)

        even(self.root)
        self.schedule_update()

    @provisional("0.1")
    def views_in_order(self) -> list[View]:
        """The windows, then the active tab of each visible panel, which is
        the order `other_view` steps through."""
        found: list[View] = list(self.windows())
        for panel in self.panels.values():
            if panel.visible and panel.active is not None:
                found.append(panel.active)
        return found

    def layout(self) -> dict[str, Any]:
        root = self.root
        main = root.describe() if isinstance(root, Split) else ["win", root.id]
        return {"main": main, "panels": [p.describe() for p in self.panels.values()]}

    @provisional("0.1")
    def focus_view(self, view: View) -> None:
        """Give VIEW the keyboard."""
        if view.id not in self.views or view is self.focus:
            return
        previous = self.focus
        self.focus = view
        if isinstance(view, Window):
            self.window = view
        panel = getattr(view, "panel", None)
        if panel is not None:
            panel.active = view
            panel.visible = True
        left = getattr(previous, "panel", None)
        if left is not None and left is not panel and left.transient:
            left.visible = False  # a transient panel closes when focus leaves it
        from rig.hooks import window_changed

        window_changed.run(self)
        self._popup_dirty = True
        self.schedule_update()

    @provisional("0.1")
    def prompt(self, minibuffer: Minibuffer) -> None:
        """Show MINIBUFFER in the prompt area and focus it.  Prompts stack."""
        minibuffer.host = ("prompt",)
        minibuffer._previous_focus = self.focus  # pyright: ignore[reportPrivateUsage]
        self.prompts.append(minibuffer)
        self.minibuffers[minibuffer.view.id] = minibuffer
        self.focus_view(minibuffer.view)

    @provisional("0.1")
    def place(self, minibuffer: Minibuffer, name: str) -> None:
        """Show MINIBUFFER in the named part of the UI, or the prompt area if
        the frontend has no such place."""
        if name not in self.places:
            self.prompt(minibuffer)
            return
        minibuffer.host = ("place", name)
        minibuffer._previous_focus = self.focus  # pyright: ignore[reportPrivateUsage]
        self.minibuffers[minibuffer.view.id] = minibuffer
        self.schedule_update()

    def remove_minibuffer(self, minibuffer: Minibuffer) -> None:
        self.minibuffers.pop(minibuffer.view.id, None)
        if minibuffer in self.prompts:
            self.prompts.remove(minibuffer)
        if minibuffer.host[:1] == ("inline",):
            with contextlib.suppress(Exception):
                minibuffer.host[2].remove()
        previous = minibuffer._previous_focus  # pyright: ignore[reportPrivateUsage]
        was_focused = self.focus is minibuffer.view
        minibuffer.view.close()
        if was_focused:
            target = previous if previous is not None and previous.id in self.views else self.window
            self.focus = target
            if isinstance(target, Window):
                self.window = target
        self._popup_dirty = True
        self.schedule_update()

    @provisional("0.1")
    def show_message(
        self, text: str, kind: str = "info", buttons: list[tuple[str, str]] | None = None
    ) -> None:
        """Send a transient message to this frame's frontend.  With BUTTONS,
        each a label and the name of a command, a frontend that draws the
        workbench shows it as a notice that stays until it is dismissed or a
        button is pressed (doc/CONSISTENCY.md stage 3)."""
        self._messages.append((text, kind, [[label, name] for label, name in buttons or ()]))
        del self._messages[:-20]
        self.schedule_update()

    @provisional("0.1")
    def bell(self) -> None:
        """Have this frame's frontend ring its bell (ENGINE 4.3): for
        something that wants the user while they look elsewhere."""
        self._bell = True
        self.schedule_update()

    def show_media(self, resource_id: int, name: str) -> None:
        """Have this frame's frontend show the picture or the PDF
        RESOURCE_ID, called NAME, as large as its window allows, in front of
        everything (doc/ACP.md 10.10, I6).  Only a frontend with the
        capability `show_media` is told."""
        if "show_media" not in self.capabilities:
            return
        self.use_resource(resource_id)
        self._media_shown.append((resource_id, name))
        self.schedule_update()

    def show_keys(self, text: str, *, delay: bool = False) -> None:
        """Show a pending key sequence or prefix argument."""
        if self._keys_timer is not None:
            self._keys_timer.cancel()
            self._keys_timer = None
        loop = self.editor.loop
        if delay and loop is not None and self._keys_text is None:
            wait = float(self.editor.options.key_hint_delay)
            self._keys_timer = loop.call_later(wait, self._set_keys, text)
        else:
            self._set_keys(text)

    def _set_keys(self, text: str | None) -> None:
        self._keys_timer = None
        self._keys_text = text
        self.schedule_update()

    def clear_keys(self) -> None:
        if self._keys_timer is not None:
            self._keys_timer.cancel()
            self._keys_timer = None
        if self._keys_text is not None:
            self._set_keys(None)

    def popup_changed(self) -> None:
        self._popup_dirty = True
        self.schedule_update()

    @provisional("0.1")
    def show_popup(
        self,
        view: View,
        pos: int,
        items: Iterable[Any],
        selected: int = 0,
        *,
        keymap: Any = None,
        on_close: Callable[[], None] | None = None,
        doc: str = "",
        owner: str = "",
    ) -> Popup:
        """Show ITEMS, which are `Candidate`s, as a list at position POS of
        VIEW's text, with the one at SELECTED highlighted (none, if that is
        -1).  A frame has one such list: this replaces the one before.

        DOC is text that is shown beside the list.  With no items, DOC is
        shown alone (doc/LSP.md 7).  OWNER names what showed the list.

        While the list is shown and VIEW has the keyboard, KEYMAP is asked
        for a key before the keymaps of the buffer.  The list goes when it is
        hidden, and when VIEW loses the keyboard or shows another buffer;
        ON_CLOSE is then called.
        """
        self.hide_popup()
        popup = Popup(
            view, view.buffer.marker(pos), list(items), selected, keymap, on_close, doc, owner
        )
        self.popup = popup
        self.popup_changed()
        return popup

    @provisional("0.1")
    def hide_popup(self, popup: Popup | None = None) -> None:
        """Hide the list that `show_popup` showed: POPUP, if that is the one
        on show, or whichever is."""
        current = self.popup
        if current is None or (popup is not None and popup is not current):
            return
        self.popup = None
        current.anchor.detach()
        self.popup_changed()
        if current.on_close is not None:
            self.editor.guard("closing a popup", current.on_close)

    def clipboard_set(self, text: str) -> None:
        """Put TEXT on the frontend's system clipboard (ENGINE 4.5)."""
        self.last_clipboard = text
        if self.attached and self.conn is not None:
            self.conn.notify("clipboard.set", "clipboard", {"text": text})

    def _sync_chrome(self, body: list[Any]) -> None:
        """Minibuffers shown outside the text, the popup, messages and the menu."""
        shown: dict[int, Any] = {}
        top = self.prompts[-1] if self.prompts else None
        for view_id, minibuffer in self.minibuffers.items():
            if minibuffer.host[:1] == ("prompt",):
                if minibuffer is not top:
                    continue  # only the newest prompt is displayed
                shown[view_id] = [{"kind": "prompt"}, minibuffer.options()]
            elif minibuffer.host[:1] == ("place",):
                shown[view_id] = [
                    {"kind": "place", "name": minibuffer.host[1]},
                    minibuffer.options(),
                ]
        for view_id in list(self._sent_minibuffers):
            if view_id not in shown:
                body.append(["minibuffer_hide", view_id])
                del self._sent_minibuffers[view_id]
        for view_id, described in shown.items():
            if self._sent_minibuffers.get(view_id) != described:
                body.append(["minibuffer_show", view_id, *described])
                self._sent_minibuffers[view_id] = described
        if self.popup is not None and not self.popup.live(self.focus):
            # Its view has lost the keyboard, or shows another buffer.  Looked
            # at every time, since neither of those says that a list changed.
            self.hide_popup()
        if self._popup_dirty:
            self._popup_dirty = False
            owner = self.minibuffers.get(self.focus.id)
            own = self.popup
            if owner is not None and owner.candidates:
                line, offset = owner.buffer.line_offset(0)
                items = [[c.text, c.annotation] for c in owner.candidates]
                body.append(["popup_show", items, owner.selected, owner.view.id, line, offset])
                self._popup_shown = True
            elif own is not None and (own.items or own.doc):
                line, offset = own.view.buffer.line_offset(own.anchor.pos)
                items = [[c.text, c.annotation] for c in own.items]
                event: list[Any] = ["popup_show", items, own.selected, own.view.id, line, offset]
                if own.doc:
                    event.append({"doc": own.doc})
                body.append(event)
                self._popup_shown = True
            elif self._popup_shown:
                body.append(["popup_hide"])
                self._popup_shown = False
        for text, kind, buttons in self._messages:
            message: list[Any] = ["message", [[None, text, 0]], kind]
            if buttons:
                message.append(buttons)
            body.append(message)
        self._messages = []
        if self._bell:
            self._bell = False
            body.append(["bell"])
        for resource_id, name in self._media_shown:
            body.append(["media_show", resource_id, name])
        self._media_shown = []
        if self._keys_text != self._sent_keys:
            body.append(["message", [[None, self._keys_text or "", 0]], "keys"])
            self._sent_keys = self._keys_text
        menu = self.editor.menu
        stamp = (menu.generation, self.focus.buffer.mode.__class__)
        if stamp != self._sent_menu:
            self._sent_menu = stamp
            body.append(["menu", menu.tree(self.editor.dispatcher.active_keymaps(self))])
        key_menu = self.editor.key_menus.describe(self)
        if key_menu != self._sent_key_menu:
            self._sent_key_menu = key_menu
            body.append(["keymenu", key_menu])

    # -- updates ------------------------------------------------------------

    @provisional("0.1")
    def schedule_update(self) -> None:
        """Bring the frontend up to date soon, pacing permitting."""
        if self._scheduled or not self.attached:
            return
        loop = self.editor.loop
        if loop is None:
            return
        self._scheduled = True
        loop.call_soon(self._update)

    def reschedule(self) -> None:
        """Schedule an update on the loop that now owns the editor, whatever
        was scheduled on the other one."""
        self._scheduled = False
        self.schedule_update()

    def _update(self, force: bool = False) -> None:
        self._scheduled = False
        if not self.attached or (self._in_flight and not force):
            return  # the acknowledgement will bring us back here
        events = self.editor.guard(f"building an update for frame {self.id}", self._collect)
        if not events:
            return
        conn = self.conn
        assert conn is not None
        self._seq += 1
        events.append(["flush", self._seq])
        self._in_flight.add(self._seq)
        conn.notify("redraw", events)
        latency = self.editor.latency
        if latency is not None and self.key_times and not self.editor.dispatcher.busy:
            now = time.perf_counter()
            latency.extend(now - received for received in self.key_times)
            self.key_times.clear()
        loop = self.editor.loop
        assert loop is not None
        if self._stall_timer is None:
            self._stall_timer = loop.call_later(STALL_SECONDS, self._stall)

    def use_resource(self, resource_id: int) -> None:
        if resource_id not in self._resources_sent:
            self._resources_sent.add(resource_id)
            self._new_resources.append(resource_id)

    def forget_resource(self, resource_id: int) -> None:
        """The resource is no longer defined (`Resources.forget`): a
        frontend that was sent it is told to let go of it."""
        if resource_id not in self._resources_sent:
            return
        self._resources_sent.discard(resource_id)
        if resource_id in self._new_resources:
            self._new_resources.remove(resource_id)  # it was never sent
        else:
            self._gone_resources.append(resource_id)
            self.schedule_update()

    def use_face(self, face_id: int) -> None:
        if face_id not in self._faces_sent:
            self._faces_sent.add(face_id)
            self._new_faces.append(face_id)

    def _collect(self) -> list[Any]:
        faces = self.editor.faces
        prefix: list[Any] = []
        body: list[Any] = []
        if self._pending_reset:
            self._pending_reset = False
            prefix.append(["reset"])
            self._faces_sent.clear()
            self._resources_sent.clear()
            self._sent_layout = self._sent_title = self._sent_focus = None
            self._faces_generation = -1
            self._sent_minibuffers = {}
            self._sent_keys = None
            self._sent_menu = None
            self._sent_key_menu = None
            self._popup_dirty = True
            self._popup_shown = False
            self.sent_workbench = {}
            for view in self.views.values():
                view.reset_sync()
        ui_faces: dict[str, int] | None = None
        if self._faces_generation != faces.generation:
            self._faces_generation = faces.generation
            self._new_faces = sorted(self._faces_sent | {0})
            self._faces_sent.add(0)
            ui_faces = {name: faces.id_for(name) for name in UI_FACES}
            for face_id in ui_faces.values():
                self.use_face(face_id)
        layout = self.layout()
        if layout != self._sent_layout:
            body.append(["layout", layout])
            self._sent_layout = layout
        # The project's name is the first thing in the window's title.
        workspace = self.workspace
        title = f"{workspace.name} - {self.title}" if workspace.removable else self.title
        if title != self._sent_title:
            body.append(["title", title])
            self._sent_title = title
        if self.draws_workbench:
            from rig import workbench

            workbench.sync(self, body)
        self._sync_chrome(body)
        for view in list(self.views.values()):
            view.sync(body)
        if self.focus.id != self._sent_focus:
            body.append(["focus", self.focus.id])
            self._sent_focus = self.focus.id
        for resource_id in self._gone_resources:
            prefix.append(["resource_forget", resource_id])
        self._gone_resources = []
        for resource_id in self._new_resources:
            described = self.editor.resources.describe(resource_id)
            if described is not None:
                prefix.append(["resource_define", resource_id, *described])
        self._new_resources = []
        for face_id in self._new_faces:
            prefix.append(["face_define", face_id, faces.attrs(face_id)])
        self._new_faces = []
        if ui_faces is not None:
            prefix.append(["ui_faces", ui_faces])
        return prefix + body

    def ack(self, seq: int) -> None:
        self._in_flight.discard(seq)
        if not self._in_flight:
            if self._stall_timer is not None:
                self._stall_timer.cancel()
                self._stall_timer = None
            if self.stalled:
                self.stalled = False
                self.editor.message(f"Frame {self.id} is responding again")
            self.schedule_update()

    def _stall(self) -> None:
        self._stall_timer = None
        if self._in_flight and self.attached:
            self.stalled = True
            self.editor.message(f"Frame {self.id} has stopped acknowledging updates")

    @provisional("0.1")
    def full_sync(self) -> None:
        """Send the frontend everything again, starting with `reset` (ENGINE 4.6)."""
        self._pending_reset = True
        self._in_flight.clear()
        self.schedule_update()

    @provisional("0.1")
    async def request(self, method: str, *params: Any, timeout: float = GEOMETRY_TIMEOUT) -> Any:
        """Ask the frontend something.  It is first sent any pending update,
        so it answers against the text the engine has."""
        if not self.attached:
            raise NoFrame(f"frame {self.id} has no frontend attached")
        self._update(force=True)
        conn = self.conn
        assert conn is not None
        times = self.editor.request_times
        if times is None:
            return await conn.request(method, *params, timeout=timeout)
        started = time.perf_counter()
        try:
            return await conn.request(method, *params, timeout=timeout)
        finally:
            times.append(time.perf_counter() - started)

    # -- attachment ---------------------------------------------------------

    def detach(self) -> None:
        """The connection has gone.  Keep the frame so a frontend can come back to it."""
        self.conn = None
        self._in_flight.clear()
        self._scheduled = False
        if self._stall_timer is not None:
            self._stall_timer.cancel()
            self._stall_timer = None
        loop = self.editor.loop
        if loop is not None and self.id in self.editor.frames:
            self._expiry_timer = loop.call_later(self.editor.frame_detach_timeout, self.delete)

    def reattach(self, conn: Connection, capabilities: list[str]) -> None:
        if self._expiry_timer is not None:
            self._expiry_timer.cancel()
            self._expiry_timer = None
        self.conn = conn
        self.capabilities = list(capabilities)
        self.stalled = False
        self.full_sync()

    @provisional("0.1")
    def delete(self) -> None:
        if self._expiry_timer is not None:
            self._expiry_timer.cancel()
            self._expiry_timer = None
        if self.diff is not None:
            self.diff.end()  # or the file's buffer would go on telling it of edits
        for minibuffer in list(self.minibuffers.values()):
            # Nobody can answer it now.  A command that waits for the answer
            # is given Quit, and so ends and lets go of what it holds.
            minibuffer.close()
        for view in list(self.views.values()):
            view.close()
        self.editor.workspaces.forget_frame(self)
        self.editor.frames.pop(self.id, None)
        self.conn = None

    def __repr__(self) -> str:
        state = "attached" if self.attached else "detached"
        return f"<Frame {self.id} {state}>"


def tab_title(buffer: Buffer) -> str:
    """What a tab of BUFFER, and its row in the project sidebar, say: the
    buffer's name, unless it has something better to say of itself in its
    local `tab_title`, a text or a function of the buffer (a conversation
    says its session's title, a terminal its command)."""
    title: Any = buffer.locals.get("tab_title")
    if callable(title):
        return str(title(buffer))
    return str(title) if title else buffer.name
