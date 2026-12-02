"""The outputs of a cell as blocks that are drawn below a line
(doc/NOTEBOOKS.md section 5), and as plain text.

For each output the richest form that can be drawn is taken: an image, then
text.  HTML and JavaScript are never drawn.  The blocks made here name their
faces by name: `build_line` turns the names into ids.
"""

from __future__ import annotations

import base64
import binascii
import json
from collections.abc import Callable
from typing import Any

from rig.notebook import ansi
from rig.notebook.format import array, obj, text_of

IMAGES = ("image/png", "image/jpeg", "image/svg+xml")
# Forms that are text and are shown as their source when there is no plainer one.
TEXTS = ("text/plain", "text/markdown", "text/latex", "application/json")
ROW_WIDTH = 2000  # the characters of one row that are drawn

OUTPUT, STDERR, ERROR, NOTE = (
    "notebook-output",
    "notebook-stderr",
    "notebook-error",
    "notebook-note",
)

Block = dict[str, Any]
# Registers the bytes of an image of a type and returns the id of the resource.
Images = Callable[[bytes, str], int]


def blocks(outputs: list[Any], *, rows: int, images: Images) -> list[Block]:
    """The blocks for OUTPUTS, with at most ROWS rows of each (0 for all)."""
    found: list[Block] = []
    for item in outputs:
        output = obj(item)
        if output is not None:
            found.extend(_blocks(output, rows, images))
    return found


def _text(text: str, face: str, limit: int) -> list[Block]:
    made = ansi.rows(text, limit=limit, width=ROW_WIDTH)
    if not made.rows:
        return []
    found: list[Block] = [{"t": "text", "rows": made.rows, "face": face}]
    if made.dropped:
        found.append(
            _note(
                f"… {made.dropped} more row{'s' if made.dropped != 1 else ''}: notebook.show_output"
            )
        )
    return found


def _note(text: str) -> Block:
    return {"t": "text", "rows": [[(text, NOTE)]], "face": OUTPUT}


def _blocks(output: dict[str, Any], rows: int, images: Images) -> list[Block]:
    kind = output.get("output_type")
    if kind == "stream":
        face = STDERR if output.get("name") == "stderr" else OUTPUT
        return _text(text_of(output.get("text")), face, rows)
    if kind == "error":
        return _text(_error(output), ERROR, rows)
    if kind in ("execute_result", "display_data"):
        data = obj(output.get("data"))
        if not data:
            return []
        for mime in IMAGES:
            if mime in data:
                block = _image(mime, data[mime], output.get("metadata"), images)
                if block is not None:
                    return [block]
        for mime in TEXTS:
            if mime in data:
                return _text(_as_text(data[mime]), OUTPUT, rows)
        return [_note(f"[{_forms(data)}: not shown]")]
    return []


def _forms(data: dict[str, Any]) -> str:
    """The names of the forms that an output has."""
    return ", ".join(sorted(str(mime) for mime in data))


def _error(output: dict[str, Any]) -> str:
    traceback = array(output.get("traceback"))
    if traceback:
        return "\n".join(line for line in traceback if isinstance(line, str))
    return f"{output.get('ename', 'Error')}: {output.get('evalue', '')}"


def _as_text(value: Any) -> str:
    lines = array(value)
    if isinstance(value, str) or (lines is not None and all(isinstance(v, str) for v in lines)):
        return text_of(value)
    return json.dumps(value, indent=2, ensure_ascii=False, default=float)


def image_bytes(mime: str, value: Any) -> bytes | None:
    """The bytes of an image that an output holds, or None if it holds none."""
    text = text_of(value)
    if not text.strip():
        return None
    if mime == "image/svg+xml":
        return text.encode("utf-8")
    try:
        return base64.b64decode(text, validate=False)
    except binascii.Error, ValueError:
        return None


def png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    return None


def _image(mime: str, value: Any, metadata: Any, images: Images) -> Block | None:
    data = image_bytes(mime, value)
    if not data:
        return None
    block: Block = {"t": "image", "image": images(data, mime)}
    size = png_size(data) if mime == "image/png" else None
    # The size to draw at, when the kernel gave one: an image for a dense
    # screen has more pixels than it is to be drawn with.
    given = obj((obj(metadata) or {}).get(mime))
    if given is not None:
        width, height = _size(given.get("width")), _size(given.get("height"))
        if width and height:
            size = (width, height)
            block["width"], block["height"] = size
    block["alt"] = f"{mime} {size[0]}×{size[1]}" if size else mime
    return block


def _size(value: Any) -> int:
    """VALUE as a number of pixels, or 0 if it is not one."""
    if isinstance(value, int | float) and not isinstance(value, bool) and 0 < value <= 100000:
        return int(value)
    return 0


def plain(outputs: list[Any]) -> str:
    """OUTPUTS as text, with nothing left out but colour: what
    `notebook.show_output` puts in a buffer."""
    parts: list[str] = []
    for item in outputs:
        output = obj(item)
        if output is None:
            continue
        kind = output.get("output_type")
        if kind == "stream":
            parts.append(ansi.strip(text_of(output.get("text"))))
        elif kind == "error":
            parts.append(ansi.strip(_error(output)))
        elif kind in ("execute_result", "display_data"):
            data = obj(output.get("data"))
            if data is None:
                continue
            for mime in TEXTS:
                if mime in data:
                    parts.append(ansi.strip(_as_text(data[mime])))
                    break
            else:
                parts.append(f"[{_forms(data)}]")
    return "\n".join(part.rstrip("\n") for part in parts if part)
