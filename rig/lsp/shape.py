"""What a language server sent, taken as the shape that it should have.

A server may send anything.  These give an empty object or list in place of
what is not one, so that the code that reads an answer need not ask at every
step.
"""

from __future__ import annotations

from typing import Any, cast


def as_dict(value: Any) -> dict[str, Any]:
    """VALUE if it is a JSON object, and an empty one otherwise."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def as_list(value: Any) -> list[Any]:
    """VALUE if it is a JSON array, and an empty one otherwise."""
    return cast("list[Any]", value) if isinstance(value, list) else []
