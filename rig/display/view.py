"""The view builder: one buffer line as attributes and styled runs (ENGINE 4.3, 8.3)."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any, cast

from rig.display.faces import FaceTable

if TYPE_CHECKING:
    from rig.text.buffer import Buffer

# A decoration provider computes faces on demand:
#   provider(buffer, start, end) -> iterable of (start, end, face name, priority)
Decoration = tuple[int, int, str, int]
Provider = Callable[["Buffer", int, int], Iterable[Decoration]]

Line = list[Any]  # [attrs, runs]


MARK_FACE = "comment"  # the face of the note at a cut end of a long line


def piece_start(length: int, limit: int, at: int | None, was: int = 0) -> int:
    """Where the piece that is shown of a line of LENGTH characters starts,
    when at most LIMIT are shown (ENGINE 8.3).

    With the cursor AT an offset in the line, the piece is the one that has
    the cursor between a half and three quarters of the way through it, as
    far as the ends of the line allow.  Pieces start at multiples of a
    quarter of the limit, so the piece changes only when the cursor passes
    one.  With no cursor in the line it stays where it WAS."""
    if limit <= 0 or length <= limit:
        return 0
    step = max(1, limit // 4)
    last = -(-(length - limit) // step) * step  # the first start whose piece reaches the end
    if at is None:
        return max(0, min(was - was % step, last))
    return max(0, min((at - limit // 2) // step * step, last))


def piece_of(buffer: Buffer, line: int, limit: int, begin: int) -> tuple[int, int] | None:
    """The piece of LINE that is shown, as positions in BUFFER, when the
    piece is to start BEGIN characters into the line: None if the line is
    within LIMIT.  Both ends are moved back to a grapheme cluster boundary,
    so a cursor that is in the piece as `piece_start` chose it is still in it."""
    start = buffer.line_start(line)
    end = buffer.line_end(line)
    if limit <= 0 or end - start <= limit:
        return None
    first = min(start + begin, end)
    last = min(first + limit, end)
    if first > start and not buffer.is_boundary(first):
        first = buffer.prev_boundary(first)
    if last < end and not buffer.is_boundary(last):
        last = buffer.prev_boundary(last)
    return first, max(last, first)


def _cut_note(count: int, *, before: bool) -> str:
    return f"[{count:,} characters …] " if before else f" [… {count:,} characters]"


def below_blocks(blocks: Iterable[dict[str, Any]], faces: FaceTable) -> list[dict[str, Any]]:
    """The blocks that are drawn below a line (ENGINE 4.3), as they are
    sent: a face that a span named by name is here its id."""

    def face_id(name: Any) -> int:
        return faces.id_for(name) if name else 0

    def run(piece: Sequence[Any]) -> list[Any]:
        # `[text, face]`, or `[text, face, action]` for a piece that a click
        # runs a command on: its `command`, `title` and `icon`.
        made: list[Any] = [piece[0], face_id(piece[1])]
        if len(piece) > 2 and isinstance(piece[2], dict):
            action = cast("dict[str, Any]", piece[2])
            made.append({k: action[k] for k in ("command", "title", "icon") if k in action})
        return made

    sent: list[dict[str, Any]] = []
    for block in blocks:
        if block.get("t") == "text":
            made: dict[str, Any] = {
                "t": "text",
                "rows": [[run(piece) for piece in row] for row in block.get("rows", ())],
            }
            if block.get("face"):
                made["face"] = face_id(block["face"])
            if block.get("space"):
                made["space"] = block["space"]
            sent.append(made)
        elif block.get("t") == "image":
            sent.append(dict(block))
    return sent


def below_uses(blocks: Iterable[dict[str, Any]]) -> tuple[set[int], set[int]]:
    """(the faces, the resources) that the blocks below a line are drawn with."""
    used_faces: set[int] = set()
    resources: set[int] = set()
    for block in blocks:
        if block["t"] == "image":
            resources.add(block["image"])
            continue
        if "face" in block:
            used_faces.add(block["face"])
        for row in block["rows"]:
            used_faces.update(run[1] for run in row)
    return used_faces, resources


def typeset_object(shown: dict[str, Any], faces: FaceTable) -> dict[str, Any]:
    """An inline object as it is sent: the faces of the pieces of a table's
    cells, which a span names by name, are here ids (ENGINE 4.3)."""
    found = shown.get("table")
    if not isinstance(found, dict):
        return dict(shown)
    table = cast("dict[str, Any]", found)

    def piece(made: Any) -> Any:
        if not isinstance(made, list):
            return made  # maths
        names = cast("list[str]", made[1])
        return [made[0], faces.id_for(tuple(names)), *made[2:]]

    rows = cast("list[list[list[Any]]]", table.get("rows", []))
    sent = {**table, "rows": [[[piece(p) for p in cell] for cell in row] for row in rows]}
    return {**shown, "table": sent}


def object_faces(shown: dict[str, Any]) -> set[int]:
    """The faces that an inline object, as it is sent, is drawn with."""
    found = shown.get("table")
    if not isinstance(found, dict):
        return set()
    table = cast("dict[str, Any]", found)
    rows = cast("list[list[list[Any]]]", table.get("rows", []))
    return {p[1] for row in rows for cell in row for p in cell if isinstance(p, list)}


def _outside(
    pieces: list[tuple[int, int, int, dict[str, Any]]], plain: list[tuple[int, int]]
) -> list[tuple[int, int, int, dict[str, Any]]]:
    """PIECES without what of them is inside a range of PLAIN: the faces of
    highlighting, cut away where a span says that its text is plain."""
    for a, b in plain:
        kept: list[tuple[int, int, int, dict[str, Any]]] = []
        for piece in pieces:
            p_start, p_end, priority, props = piece
            if p_end <= a or p_start >= b:
                kept.append(piece)
                continue
            if p_start < a:
                kept.append((p_start, a, priority, props))
            if p_end > b:
                kept.append((b, p_end, priority, props))
        pieces = kept
    return pieces


def build_line(
    buffer: Buffer,
    line: int,
    faces: FaceTable,
    providers: Iterable[Provider],
    *,
    part: tuple[int, int] | None = None,
    limit: int = 0,
    typeset: bool = False,
) -> Line:
    """Build 1-based LINE of BUFFER: ``[attrs, runs]``.

    Each run is ``[offset, text, face_id]``; offset is in code points from the
    start of the line, or None for virtual text that is not in the buffer.

    PART, for a line that is too long to send whole, is the piece of it to
    build, as positions in the buffer: a note of how much is not shown goes
    at each cut end.  Of such a line only the first LIMIT characters are
    highlighted.

    TYPESET is whether the frontend typesets tables and maths (the
    capability `typeset`): a span whose `typeset` is set is used only
    where it is the same.
    """
    line_start = buffer.line_start(line)
    line_end = buffer.line_end(line)
    start, end = (line_start, line_end) if part is None else part
    text = buffer.store.slice(start, end)
    attrs: dict[str, Any] = {}
    gutter: dict[str, tuple[int, list[Any]]] = {}

    # Everything that styles or alters this line, as (start, end, priority, props).
    pieces: list[tuple[int, int, int, dict[str, Any]]] = []
    # What is highlighted: all of the line, or of a long one what is both
    # within the limit and in the piece.
    lit = line_end if part is None else min(end, line_start + limit)
    if lit < end and not buffer.is_boundary(lit):
        lit = buffer.prev_boundary(lit)  # a cluster is all in one face
    if lit > start:
        for provider in providers:
            # A provider is asked from the start of the line: the scanner's
            # state is that of the start of a line (5.9).
            for d_start, d_end, face, priority in provider(buffer, line_start, lit):
                if d_start < lit and d_end > start:
                    pieces.append((max(d_start, start), min(d_end, lit), priority, {"face": face}))
    provided = len(pieces)
    plain: list[tuple[int, int]] = []  # where the providers' faces are not shown
    for layer in buffer.layers:
        for span in layer.overlapping(line_start, line_end):
            props = span.props
            wanted = props.get("typeset")
            if wanted is not None and bool(wanted) != typeset:
                continue
            if props.get("plain"):
                plain.append((span.start, span.end))
            line_props = props.get("line")
            if line_props and span.start >= line_start:
                attrs.update(line_props)
            mark = props.get("gutter")
            if mark and line_start <= span.start <= line_end:
                column = mark.get("column", "signs")
                priority = mark.get("priority", span.priority)
                if column not in gutter or priority >= gutter[column][0]:
                    face_id = faces.id_for(mark["face"]) if mark.get("face") else 0
                    gutter[column] = (priority, [mark.get("text", ""), face_id])
            if span.start <= end and span.end >= start:  # in the piece that is built
                pieces.append((max(span.start, start), min(span.end, end), span.priority, props))
    if plain and provided:
        pieces[:provided] = _outside(pieces[:provided], plain)
    if gutter:
        attrs["gutter"] = {column: mark for column, (_, mark) in gutter.items()}
    if isinstance(attrs.get("face"), str):
        # A face for the whole row, its background from edge to edge.
        attrs["face"] = faces.id_for(attrs["face"])
    if "below" in attrs:
        attrs["below"] = below_blocks(attrs["below"], faces)

    if not pieces and part is None:
        return [attrs, [[0, text, 0]] if text else []]

    # Cut the line wherever something starts or ends, then style each segment.
    cuts = {start, end}
    for p_start, p_end, _, _ in pieces:
        cuts.add(p_start)
        cuts.add(p_end)
    ordered = sorted(cuts)
    runs: list[list[Any]] = []
    if start > line_start:
        runs.append([None, _cut_note(start - line_start, before=True), faces.id_for(MARK_FACE)])

    def emit(offset: int | None, run_text: str, face_id: int) -> None:
        if not run_text:
            return
        last = runs[-1] if runs else None
        if (
            last is not None
            and len(last) == 3
            and last[2] == face_id
            and offset is not None
            and last[0] is not None
            and last[0] + len(last[1]) == offset
        ):
            last[1] += run_text
        else:
            runs.append([offset, run_text, face_id])

    # What starts, ends, or is to be shown at each cut, so that the walk
    # along the line does not look at every piece at every cut: a line of a
    # few thousand characters can have hundreds of pieces.
    starting: dict[int, list[tuple[int, int, int, dict[str, Any]]]] = {}
    ending: dict[int, list[tuple[int, int, int, dict[str, Any]]]] = {}
    virtual_at: dict[tuple[int, str], list[dict[str, Any]]] = {}
    hiding: set[int] = set()  # the pieces, by identity, that hide their text
    for piece in pieces:
        p_start, p_end, _, props = piece
        if p_start < p_end:
            starting.setdefault(p_start, []).append(piece)
            ending.setdefault(p_end, []).append(piece)
        if len(props) == 1 and "face" in props:
            continue  # a face and nothing else, as highlighting gives: the usual case
        if props.get("invisible") or props.get("display"):
            hiding.add(id(piece))
        if props.get("before_text"):
            virtual_at.setdefault((p_start, "before_text"), []).append(props)
        if props.get("after_text"):
            virtual_at.setdefault((p_end, "after_text"), []).append(props)
        if props.get("display"):
            virtual_at.setdefault((p_start, "display"), []).append({**props, "_end": p_end})

    active: list[tuple[int, int, int, dict[str, Any]]] = []
    hidden = 0  # how many active pieces hide their text
    for i, seg_start in enumerate(ordered):
        for piece in ending.get(seg_start, ()):
            active.remove(piece)
            if hiding and id(piece) in hiding:
                hidden -= 1
        for key in ("after_text", "before_text"):
            for props in virtual_at.get((seg_start, key), ()):
                emit(None, props[key], faces.id_for(props["face"]) if props.get("face") else 0)
        for props in virtual_at.get((seg_start, "display"), ()):
            # An inline object stands in place of the text its span covers.
            shown = typeset_object(props["display"], faces)
            runs.append([seg_start - line_start, {**shown, "covers": props["_end"] - seg_start}])
        if i + 1 == len(ordered):
            break
        for piece in starting.get(seg_start, ()):
            active.append(piece)
            if hiding and id(piece) in hiding:
                hidden += 1
        if hidden:
            continue
        seg_end = ordered[i + 1]
        if len(active) > 1:
            active.sort(key=lambda p: p[2])
        names = tuple(props["face"] for _, _, _, props in active if props.get("face"))
        shown = text[seg_start - start : seg_end - start]
        emit(seg_start - line_start, shown, faces.id_for(names))
    if end < line_end:
        runs.append([None, _cut_note(line_end - end, before=False), faces.id_for(MARK_FACE)])
    return [attrs, runs]
