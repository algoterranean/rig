"""The file of a Jupyter notebook: JSON read and written so that what was
not changed comes back byte for byte (doc/NOTEBOOKS.md section 4).

Python's `json` module reads the file, with every number kept as the file
wrote it.  The writer is this module's own: it keeps the indentation, the
separators, the order of keys and the line ending that the file has, which
`json.dumps` cannot be asked to do for numbers.  Nothing here knows what a
buffer is.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from json.encoder import encode_basestring, encode_basestring_ascii  # type: ignore[attr-defined]
from typing import Any, cast

# The format this module opens as cells.  Format 3 keeps its cells in
# worksheets and calls a source `input`: Jupyter converts it when it opens one.
FORMAT = 4


class Number(float):
    """A number that is written as the file wrote it: `1e-7` stays `1e-7`,
    where Python would write `1e-07`."""

    raw: str

    def __new__(cls, raw: str) -> Number:
        number = super().__new__(cls, raw)
        number.raw = raw
        return number


def _integer(raw: str) -> Any:
    return Number(raw) if raw.startswith("-0") else int(raw)


@dataclass(frozen=True)
class Style:
    """How a file is laid out."""

    indent: str | None = " "  # what one level is indented by; None for a file on one line
    item_separator: str = ","  # between two items of a file on one line
    key_separator: str = ": "
    ascii: bool = False  # whether a character outside ASCII is written as an escape
    newline: str = "\n"
    final_newline: bool = True
    sorted_keys: bool = True  # whether a new object's keys are put in order


@dataclass
class Document:
    """A notebook file as it was read."""

    top: dict[str, Any]  # the whole of the JSON
    style: Style
    # Whether writing TOP in STYLE gives the file again, byte for byte.
    faithful: bool


class NotANotebook(ValueError):
    """The file cannot be shown as cells.  The message says why."""


def loads(text: str) -> Any:
    """TEXT parsed as JSON, with its numbers kept as they are written."""
    return json.loads(text, parse_float=Number, parse_int=_integer, parse_constant=Number)


def dumps(value: Any, style: Style) -> str:
    """VALUE as JSON in STYLE, with no newline after it."""
    parts: list[str] = []
    _write(value, style, "", parts)
    text = "".join(parts)
    return text if style.newline == "\n" else text.replace("\n", style.newline)


def _write(value: Any, style: Style, indent: str, out: list[str]) -> None:
    if isinstance(value, str):
        out.append(encode_basestring_ascii(value) if style.ascii else encode_basestring(value))
    elif value is None:
        out.append("null")
    elif value is True:
        out.append("true")
    elif value is False:
        out.append("false")
    elif isinstance(value, Number):
        out.append(value.raw)
    elif isinstance(value, int):
        out.append(str(value))
    elif isinstance(value, float):
        out.append(_float(value))
    elif isinstance(value, dict):
        _write_items(value.items(), style, indent, out, "{", "}")
    elif isinstance(value, list | tuple):
        _write_items(value, style, indent, out, "[", "]")
    else:
        raise TypeError(f"{type(value).__name__} cannot be written as JSON")


def _float(value: float) -> str:
    if value != value:
        return "NaN"
    if value in (float("inf"), float("-inf")):
        return "Infinity" if value > 0 else "-Infinity"
    return repr(value)


def _write_items(
    items: Any, style: Style, indent: str, out: list[str], opener: str, closer: str
) -> None:
    if not items:
        out.append(opener + closer)
        return
    pairs = opener == "{"
    if style.indent is None:
        inner, before, between, after = indent, "", style.item_separator, ""
    else:
        inner = indent + style.indent
        before, between, after = "\n" + inner, ",\n" + inner, "\n" + indent
    out.append(opener)
    out.append(before)
    first = True
    for item in items:
        if not first:
            out.append(between)
        first = False
        if pairs:
            key, item = item
            if not isinstance(key, str):
                raise TypeError("a key of a JSON object is a string")
            out.append(encode_basestring_ascii(key) if style.ascii else encode_basestring(key))
            out.append(style.key_separator)
        _write(item, style, inner, out)
    out.append(after)
    out.append(closer)


def _styles(text: str) -> list[Style]:
    """The styles that TEXT may be written in, the likeliest first."""
    newline = "\r\n" if "\r\n" in text else "\n"
    body = text.rstrip("\r\n")
    base = Style(newline=newline, final_newline=len(body) != len(text))
    lines = body.split(newline, 2)
    if len(lines) > 1:
        second = lines[1]
        indent = second[: len(second) - len(second.lstrip(" \t"))]
        if indent:
            found = [replace(base, indent=indent)]
        else:  # an empty object or list at the top, written over two lines
            found = [base]
    else:
        found = [
            replace(base, indent=None, item_separator=",", key_separator=":"),
            replace(base, indent=None, item_separator=", ", key_separator=": "),
        ]
    return found + [replace(style, ascii=True) for style in found]


def obj(value: Any) -> dict[str, Any] | None:
    """VALUE, if it is a JSON object."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else None


def array(value: Any) -> list[Any] | None:
    """VALUE, if it is a JSON array."""
    return cast("list[Any]", value) if isinstance(value, list) else None


def _sorted(value: Any) -> bool:
    """Whether the keys of every object in VALUE are in order."""
    found, listed = obj(value), array(value)
    if found is not None:
        keys = list(found)
        return keys == sorted(keys) and all(_sorted(item) for item in found.values())
    if listed is not None:
        return all(_sorted(item) for item in listed)
    return True


def read(data: bytes) -> Document:
    """The notebook in DATA, the bytes of a file.

    Raises `NotANotebook` for what is not a notebook of format 4."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise NotANotebook("it is not UTF-8") from error
    if text.startswith("﻿"):
        raise NotANotebook("it starts with a byte order mark")
    try:
        top = loads(text)
    except (ValueError, RecursionError) as error:
        raise NotANotebook(f"it is not JSON ({error})") from error
    check(top)
    styles = _styles(text)
    ordered = _sorted(top)
    for style in styles:
        style = replace(style, sorted_keys=ordered)
        if write_text(top, style) == text:
            return Document(top, style, True)
    return Document(top, replace(styles[0], sorted_keys=ordered), False)


def check(value: Any) -> None:
    """Raise `NotANotebook` unless VALUE has the shape of a notebook of format 4."""
    top = obj(value)
    if top is None:
        raise NotANotebook("it is not a JSON object")
    version: Any = top.get("nbformat")
    if isinstance(version, bool) or version != FORMAT:
        raise NotANotebook(f"its format is {version!r}, and only format {FORMAT} is shown as cells")
    cells = array(top.get("cells"))
    if cells is None:
        raise NotANotebook("it has no list of cells")
    for number, item in enumerate(cells, 1):
        cell = obj(item)
        if cell is None or cell.get("cell_type") not in ("code", "markdown", "raw"):
            raise NotANotebook(f"cell {number} is not a code, Markdown or raw cell")
        source: Any = cell.get("source", "")
        lines = array(source)
        if not (isinstance(source, str) or (lines is not None and _all(lines, str))):
            raise NotANotebook(f"the source of cell {number} is not text")
        outputs = array(cell.get("outputs", []))
        if outputs is None or not _all(outputs, dict):
            raise NotANotebook(f"the outputs of cell {number} are not a list of objects")
        if obj(cell.get("metadata", {})) is None:
            raise NotANotebook(f"the metadata of cell {number} is not an object")
    if obj(top.get("metadata", {})) is None:
        raise NotANotebook("its metadata is not an object")


def _all(found: list[Any], kind: type) -> bool:
    return all(isinstance(item, kind) for item in found)


def write_text(top: Any, style: Style) -> str:
    return dumps(top, style) + (style.newline if style.final_newline else "")


def write(top: Any, style: Style) -> bytes:
    """The bytes of the file for TOP in STYLE."""
    return write_text(top, style).encode("utf-8")


def text_of(value: Any) -> str:
    """The text of a `source`, or of a value in an output: one string, or a
    list of strings that are joined as they are."""
    if isinstance(value, str):
        return value
    return "".join(item for item in array(value) or () if isinstance(item, str))


def in_form_of(old: Any, text: str) -> Any:
    """TEXT in the form that OLD has: a list of lines, each with its newline,
    or one string."""
    if isinstance(old, str):
        return text
    parts = text.split("\n")
    return [part + "\n" for part in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def put(target: dict[str, Any], key: str, value: Any, style: Style) -> None:
    """Set KEY in TARGET.  A key that is new goes where the order of the
    keys puts it, when the file keeps its keys in order."""
    if key in target or not style.sorted_keys:
        target[key] = value
        return
    items = sorted([*target.items(), (key, value)], key=lambda item: item[0])
    target.clear()
    target.update(items)


def minor(top: dict[str, Any]) -> int:
    value = top.get("nbformat_minor", 0)
    return int(value) if isinstance(value, int | float) and not isinstance(value, bool) else 0


def has_ids(top: dict[str, Any]) -> bool:
    """Whether a cell of this notebook must have an `id`: format 4.5 on."""
    return minor(top) >= 5
