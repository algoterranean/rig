"""A key menu as rows of text (doc/KEYMENUS.md 6): for a frontend with a
grid of cells and no boxes to lay out.

Pure: what the engine sent and a width go in, and rows come out.  Each row
is a list of (text, role) pieces, and the frontend chooses a face for each
role: "title", "heading", "key", "label", "value", "off" (an item that
cannot run), or "" for the ground between them.
"""

from __future__ import annotations

from typing import Any

from rig.text.graphemes import text_width

Piece = tuple[str, str]
GAP = 3  # columns between two columns of the menu
SUBMENU = " ›"  # after the label of an item that opens another menu


def key_text(keys: list[str]) -> str:
    return " ".join(str(key) for key in keys)


def _item(item: dict[str, Any], key_width: int) -> list[Piece]:
    keys = key_text(item.get("keys", []))
    label = str(item.get("label", "")) + (SUBMENU if item.get("kind") == "menu" else "")
    off = not item.get("enabled", True)
    pieces: list[Piece] = [
        (keys + " " * (key_width - text_width(keys)), "off" if off else "key"),
        ("  ", ""),
        (label, "off" if off else "label"),
    ]
    if item.get("value") is not None:
        pieces += [(" ", ""), (f"[{item['value']}]", "value")]
    return pieces


def _width(pieces: list[Piece]) -> int:
    return sum(text_width(text) for text, _ in pieces)


def _pad(pieces: list[Piece], width: int) -> list[Piece]:
    short = width - _width(pieces)
    return [*pieces, (" " * short, "")] if short > 0 else pieces


def rows(menu: dict[str, Any], width: int, height: int) -> list[list[Piece]]:
    """The menu in at most HEIGHT rows of WIDTH columns: the title, then the
    columns side by side, in as many bands as the width makes necessary."""
    if width < 4 or height < 1:
        return []
    title = " › ".join([*(str(t) for t in menu.get("back", [])), str(menu.get("title", ""))])
    head: list[Piece] = [(" ", ""), (title, "title")]
    pending = key_text(menu.get("pending", []))
    if pending:
        head += [("   ", ""), (pending + "-", "key")]
    out: list[list[Piece]] = [head]
    blocks: list[tuple[int, list[list[Piece]]]] = []  # each column: its width and its rows
    for column in menu.get("columns", []):
        items = column.get("items", [])
        key_width = max((text_width(key_text(i.get("keys", []))) for i in items), default=0)
        block = [[(str(column.get("heading", "")), "heading")]]
        block += [_item(item, key_width) for item in items]
        blocks.append((max(_width(row) for row in block), block))
    band: list[tuple[int, list[list[Piece]]]] = []

    def flush() -> None:
        for y in range(max((len(block) for _, block in band), default=0)):
            row: list[Piece] = [(" ", "")]
            for index, (wide, block) in enumerate(band):
                last = index == len(band) - 1
                cells = block[y] if y < len(block) else []
                row += cells if last else _pad(cells, wide + GAP)
            out.append(row)
        band.clear()

    used = 1
    for wide, block in blocks:
        if band and used + wide > width:
            flush()
            used = 1
        band.append((wide, block))
        used += wide + GAP
    flush()
    if len(out) > height:
        out = out[:height]
        out[-1] = [(" …", "label")]
    return out
