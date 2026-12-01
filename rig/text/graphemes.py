"""Grapheme cluster boundaries within a line (ENGINE 5.8)."""

from __future__ import annotations

import unicodedata
from typing import Any

# Added in Python 3.15; the type checker's stubs may not know it yet.
_iter_graphemes: Any = unicodedata.iter_graphemes  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType, reportUnknownVariableType]


def boundaries(line: str) -> list[int] | None:
    """Offsets at which a cluster starts or ends in LINE, including 0 and len(LINE).

    Returns None for ASCII text, where every offset is a boundary.
    """
    if line.isascii():
        return None
    result = [0]
    result.extend(int(g.end) for g in _iter_graphemes(line))
    return result


def cluster_width(cluster: str) -> int:
    """Terminal columns taken by one grapheme cluster."""
    first = cluster[0]
    if first == "\t":
        return 1  # expanded by the caller
    if "️" in cluster or unicodedata.east_asian_width(first) in ("W", "F"):
        return 2
    if unicodedata.category(first) in ("Mn", "Me", "Cf", "Cc"):
        return 0 if len(cluster) == 1 and first != "‍" else 1
    return 1


def text_width(text: str, tab_width: int = 8, start: int = 0) -> int:
    """Columns that TEXT takes when it begins at column START: one for a
    grapheme cluster, two for a wide one, and a tab goes to the next tab stop."""
    if text.isascii() and text.isprintable():
        return len(text)
    col = start
    for g in _iter_graphemes(text):
        cluster = text[g.start : g.end]
        if cluster == "\t":
            col += tab_width - col % tab_width
        else:
            col += cluster_width(cluster)
    return col - start
