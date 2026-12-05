"""A side-by-side diff: two windows, the lines that differ marked in each
(WORKSPACE 8).

The two sides are ordinary buffers in ordinary windows.  What makes them a
diff is kept here: which lines of one answer which of the other, the marks,
the rule that scrolling one side brings the other along, and the copying of
a block from one side to the other.  The rows are not kept level (W11): a
side scrolls to the line that matches, no more.
"""

from __future__ import annotations

import difflib
import re
import time
from collections import Counter
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from rig.text.buffer import Buffer, Change

if TYPE_CHECKING:
    from rig.window import Frame, Window

LAYER = "diff"
# Above this many lines in the two sides together the marks are not worked
# out: comparing would hold the editor up.
MAX_LINES = 40_000
RECOMPUTE_AFTER = 0.3  # seconds after the last edit
# A side that was just scrolled to keep up says so in a viewport report of
# its own, which must not be taken for the user scrolling it.
FOLLOW_QUIET = 0.3

# Inside a changed block, the characters that differ (WORKSPACE 8.4).  A
# block longer than this is not looked into.
INLINE_FACE = "diff-changed-text"
INLINE_PRIORITY = 10
INLINE_MAX_LINES = 200
INLINE_MAX_CHARS = 20_000
# What a block may cost to look into: the number of pairs, one piece from
# each side, that are the same piece.  Finding what matches takes time in
# proportion to it, about 30 ms at this many, and a text of one word over
# and over has the square of its length.  Every block of one comparison
# together may cost a few times that.
INLINE_MAX_WORK = 500_000
INLINE_MAX_WORK_IN_ALL = 2_000_000
# The least share of a block that must be the same on both sides for the
# characters that differ to be worth marking.
INLINE_LEAST_SAME = 1 / 3
OPTION = "diff_ignore_whitespace"

_FACES = {"delete": "diff-removed", "insert": "diff-added", "replace": "diff-changed"}
_MARKS = {"delete": ("-", "error"), "insert": ("+", "added"), "replace": ("~", "warning")}

# One block of the comparison: (what happened, old lines [a1, a2), new lines
# [b1, b2)), counted from 0.
Block = tuple[str, int, int, int, int]


def compare(old: str, new: str, *, ignore_blanks: bool = False) -> list[Block]:
    """The blocks that make NEW of OLD, line by line, the unchanged ones
    included.  With IGNORE_BLANKS two lines are the same when they differ
    only in their spaces and tabs: at either end, or in how many there are
    between two words."""
    a, b = old.split("\n"), new.split("\n")
    if ignore_blanks:
        a, b = [" ".join(line.split()) for line in a], [" ".join(line.split()) for line in b]
    return list(difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes())


# A word, a run of blanks, or one of anything else (a line's end is one).
_PIECES = re.compile(r"\w+|[^\S\n]+|[\W\n]")

Range = tuple[int, int]


def inline(old: str, new: str) -> tuple[list[Range], list[Range]]:
    """Where OLD and NEW, the two texts of one changed block, differ: the
    ranges of characters of each that the other does not have.  Both lists
    are empty when the texts have too little in common for that to say
    anything, or would take too long to look into."""
    return _inline(old, new, INLINE_MAX_WORK)[0]


def _inline(old: str, new: str, budget: int) -> tuple[tuple[list[Range], list[Range]], int]:
    """What `inline` returns, and what finding it cost.  With a cost above
    BUDGET the texts are not compared, and the cost returned is 0."""
    nothing: tuple[list[Range], list[Range]] = ([], [])
    if len(old) + len(new) > INLINE_MAX_CHARS:
        return nothing, 0
    a: list[str] = _PIECES.findall(old)
    b: list[str] = _PIECES.findall(new)
    in_a, in_b = Counter(a), Counter(b)
    cost = sum(count * in_b[piece] for piece, count in in_a.items() if piece in in_b)
    if cost > budget:
        return nothing, 0
    codes = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    starts_a, starts_b = _starts(a), _starts(b)
    found: tuple[list[Range], list[Range]] = ([], [])
    # How much of the two is the same, in characters.  Blanks are not
    # counted: every line has them, and that two lines both do says nothing
    # of how alike the lines are.
    same = 0
    for tag, a1, a2, b1, b2 in codes:
        mine, theirs = (starts_a[a1], starts_a[a2]), (starts_b[b1], starts_b[b2])
        if tag == "equal":
            same += _inked(old[mine[0] : mine[1]])
            continue
        if tag == "replace":
            # What begins and ends both alike is not what differs.
            one, other = old[mine[0] : mine[1]], new[theirs[0] : theirs[1]]
            least = min(len(one), len(other))
            head = next((i for i in range(least) if one[i] != other[i]), least)
            rest = least - head
            tail = next((i for i in range(rest) if one[-1 - i] != other[-1 - i]), rest)
            same += _inked(one[:head]) + _inked(one[len(one) - tail :])
            mine, theirs = (mine[0] + head, mine[1] - tail), (theirs[0] + head, theirs[1] - tail)
        for ranges, (start, end) in ((found[0], mine), (found[1], theirs)):
            if start < end:
                ranges.append((start, end))
    most = max(_inked(old), _inked(new))
    if most and same < most * INLINE_LEAST_SAME:
        return nothing, cost
    return found, cost


def _inked(text: str) -> int:
    """How many characters of TEXT are not blanks."""
    return sum(1 for char in text if not char.isspace())


def _starts(pieces: list[str]) -> list[int]:
    """Where each of PIECES starts in the text they make, and where the text ends."""
    starts = [0]
    for piece in pieces:
        starts.append(starts[-1] + len(piece))
    return starts


class Diff:
    """OLD in one window beside NEW in another."""

    def __init__(
        self,
        frame: Frame,
        old: Window,
        new: Window,
        *,
        title: str,
        temporary: list[Buffer],
        source: tuple[str, str, bool] | None = None,
    ) -> None:
        self.frame = frame
        self.old = old
        self.new = new
        self.old_buffer: Buffer = old.buffer
        self.new_buffer: Buffer = new.buffer
        self.buffers = (self.old_buffer, self.new_buffer)
        self.title = title
        # Buffers made for this diff, which go when it does.
        self.temporary = temporary
        # For a diff of git's: the top of the repository, the file's path
        # from it, and whether the sides are the last commit and the index
        # (otherwise the index and the file).
        self.source = source
        self.blocks: list[Block] = []
        self.too_big = False
        self._timer: Any = None
        self._followed: dict[int, float] = {}
        self.ended = False
        # Called when the diff ends, before the buffers that were made for it
        # go, by whoever wants to put back what the diff took the place of.
        # It is given whether the diff was closed: it is not when a window of
        # the diff has gone or shows something else.
        self.on_end: Callable[[bool], None] | None = None
        # Marks of this diff only: another frame may be comparing the same file.
        self.layer = f"{LAYER}:{frame.id}"
        for buffer in self.buffers:  # either side may be a buffer that is edited
            buffer.add_listener(self._changed)
        self.compute()

    # -- the comparison ------------------------------------------------------------

    def compute(self) -> None:
        """Compare the two sides as they are now, and mark what differs."""
        old, new = self.old_buffer, self.new_buffer
        self.too_big = old.line_count + new.line_count > MAX_LINES
        old_text, new_text = old.text, new.text
        ignore = bool(self.frame.editor.options.get(OPTION, False))
        self.blocks = [] if self.too_big else compare(old_text, new_text, ignore_blanks=ignore)
        for buffer, side in ((old, 0), (new, 1)):
            layer = buffer.layer(self.layer)
            layer.clear()
            for tag, a1, a2, b1, b2 in self.blocks:
                if tag == "equal":
                    continue
                first, last = (a1, a2) if side == 0 else (b1, b2)
                mark, mark_face = _MARKS[tag]
                for line in range(first + 1, min(last, buffer.line_count) + 1):
                    start = buffer.line_start(line)
                    layer.add(
                        start,
                        buffer.line_end(line),
                        line={"face": _FACES[tag]},
                        gutter={"column": "signs", "text": mark, "face": mark_face},
                    )
        self._mark_inside(old_text.split("\n"), new_text.split("\n"))
        self.frame.editor.update_frames()

    def _mark_inside(self, old_lines: list[str], new_lines: list[str]) -> None:
        """In each changed block, mark the characters that differ (WORKSPACE 8.4)."""
        layers = [buffer.layer(self.layer) for buffer in self.buffers]
        left = INLINE_MAX_WORK_IN_ALL  # of what this comparison may cost
        for tag, a1, a2, b1, b2 in self.blocks:
            if tag != "replace" or (a2 - a1) + (b2 - b1) > INLINE_MAX_LINES:
                continue
            found, cost = _inline(
                "\n".join(old_lines[a1:a2]), "\n".join(new_lines[b1:b2]), min(left, INLINE_MAX_WORK)
            )
            left -= cost
            for buffer, layer, first, ranges in zip(
                self.buffers, layers, (a1, b1), found, strict=True
            ):
                base = buffer.line_start(first + 1)
                for start, end in ranges:
                    layer.add(base + start, base + end, priority=INLINE_PRIORITY, face=INLINE_FACE)

    def changes(self) -> list[Block]:
        """The blocks where the sides differ."""
        return [block for block in self.blocks if block[0] != "equal"]

    def _changed(self, change: Change) -> None:
        if not change.text_changed:
            return  # a redraw, such as the marks themselves ask for
        # Not at every key: once the typing has paused.
        if self._timer is not None:
            self._timer.cancel()
        self._timer = self.frame.editor.after(RECOMPUTE_AFTER, self._recompute)

    def _recompute(self) -> None:
        self._timer = None
        if not self.ended:
            self.compute()

    def fresh(self) -> None:
        """Compare now if an edit has not been looked at yet: for what is
        about to go by the blocks."""
        if self._timer is not None:
            self._timer.cancel()
            self._recompute()

    # -- a block, and copying one across (WORKSPACE 8.3) -------------------------------

    def block_at(self, side: int, line: int) -> Block | None:
        """The changed block that LINE (from 1) of SIDE is in.  A block with
        no lines on that side is between two lines: LINE is in it if it is
        the line after, or the last line when the block is at the very end."""
        at = line - 1
        last = self.buffers[side].line_count - 1
        for block in self.changes():
            first, end = (block[1], block[2]) if side == 0 else (block[3], block[4])
            if first <= at < end:
                return block
            if first == end and (first == at or (first > last and at == last)):
                return block
        return None

    def copy(self, block: Block, to: int) -> int:
        """Make side TO's lines of BLOCK the other side's, as one edit.
        Returns where in TO's buffer the lines now start."""
        source, target = self.buffers[1 - to], self.buffers[to]
        s1, s2 = (block[3], block[4]) if to == 0 else (block[1], block[2])
        t1, t2 = (block[1], block[2]) if to == 0 else (block[3], block[4])
        lines = source.text.split("\n")[s1:s2]
        if t2 < target.line_count:
            # Each line that goes, and each that comes, has its line end after it.
            start, end = target.line_start(t1 + 1), target.line_start(t2 + 1)
            text = "".join(line + "\n" for line in lines)
        elif t1 > 0:
            # To the end of the text, where the last line has none: the line
            # end that goes or comes is the one before each line.
            start, end = target.line_end(t1), len(target)
            text = "".join("\n" + line for line in lines)
        else:
            start, end, text = 0, len(target), "\n".join(lines)
        target.replace(start, end, text)
        self.fresh()
        return target.line_start(min(t1 + 1, target.line_count))

    # -- the two sides keep together ---------------------------------------------------

    def side(self, view: Any) -> int | None:
        """0 if VIEW is the old side, 1 if the new, None if neither."""
        return 0 if view is self.old else 1 if view is self.new else None

    def matching_line(self, side: int, line: int) -> int:
        """The line of the other side that answers LINE (from 1) of SIDE: the
        same line where they agree, the start of the answering block where
        they differ."""
        at = line - 1
        for _, a1, a2, b1, b2 in self.blocks:
            mine, theirs = ((a1, a2), (b1, b2)) if side == 0 else ((b1, b2), (a1, a2))
            if mine[0] <= at < mine[1]:
                inside = at - mine[0]
                return theirs[0] + min(inside, max(0, theirs[1] - theirs[0] - 1)) + 1
        other = self.new_buffer if side == 0 else self.old_buffer
        return max(1, min(other.line_count, line))

    def scrolled(self, view: Any) -> None:
        """VIEW, one of the sides, reports a new first line: if that was the
        user scrolling it, the other side goes to the line that matches."""
        side = self.side(view)
        if side is None or self.ended or view.viewport is None:
            return
        if time.monotonic() - self._followed.get(view.id, 0.0) < FOLLOW_QUIET:
            return  # it moved because the other side did
        other = self.new if side == 0 else self.old
        if other.id not in self.frame.views:
            return
        line = self.matching_line(side, view.viewport[0])
        line = max(1, min(other.buffer.line_count, line))
        if other.viewport is not None and other.viewport[0] == line:
            return
        self._followed[other.id] = time.monotonic()
        other.reveal(other.buffer.line_start(line), "top")

    # -- its life ----------------------------------------------------------------------

    def alive(self) -> bool:
        """Whether both windows are still there, each showing its side."""
        frame = self.frame
        return (
            not self.ended
            and self.old in frame.windows()
            and self.new in frame.windows()
            and self.old.buffer is self.old_buffer
            and self.new.buffer is self.new_buffer
        )

    def end(self, *, close: bool = False) -> None:
        """Stop being a diff: the marks go, and the buffers made for it.  With
        CLOSE the old side's window goes too, if it is still there."""
        if self.ended:
            return
        self.ended = True
        frame = self.frame
        if frame.diff is self:
            frame.diff = None
        if self._timer is not None:
            self._timer.cancel()
        for buffer in self.buffers:
            buffer.remove_listener(self._changed)
            buffer.layer(self.layer).clear()
        on_screen = self.old.id in frame.views and self.old in frame.windows()
        if close and on_screen and len(frame.windows()) > 1 and self.old.buffer is self.old_buffer:
            frame.delete_window(self.old)
        if self.on_end is not None:
            frame.editor.guard("the end of a diff", self.on_end, close)
        for buffer in self.temporary:
            frame.editor.buffers.kill(buffer)
        frame.editor.update_frames()


def check(frame: Frame) -> None:
    """End FRAME's diff if one of its windows has gone or shows something else."""
    diff: Diff | None = frame.diff
    if diff is not None and not diff.alive():
        diff.end()
