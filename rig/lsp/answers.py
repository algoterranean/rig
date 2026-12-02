"""What a language server answers, in the shapes that the commands use
(doc/LSP.md 5 to 9).  Nothing here asks a server anything, or changes a
buffer: every function takes what was sent and gives what it means."""

from __future__ import annotations

import re
from typing import Any

from rig.lsp import client as client_module
from rig.lsp.shape import as_dict, as_list

_FENCE = re.compile(r"^\s*(```|~~~)")
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!<>|])")
_BLANKS = re.compile(r"\n{3,}")


def _unfenced(markdown: str) -> str:
    """MARKDOWN as text that can be shown as it is: without the lines that
    fence code, and without the backslashes that escape punctuation."""
    kept: list[str] = []
    fenced = False
    for line in markdown.replace("\r\n", "\n").split("\n"):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        kept.append(line if fenced else _ESCAPED.sub(r"\1", line).replace("&nbsp;", " "))
    return _BLANKS.sub("\n\n", "\n".join(kept)).strip("\n")


def plain(contents: Any) -> str:
    """The text of documentation, however the server sent it: a string of
    Markdown, a `MarkupContent`, a piece of code with its language, or a list
    of these."""
    if isinstance(contents, str):
        return _unfenced(contents)
    if isinstance(contents, list):
        return "\n\n".join(part for part in map(plain, as_list(contents)) if part)
    found = as_dict(contents)
    value = str(found.get("value", "")).replace("\r\n", "\n")
    if "language" in found or found.get("kind") == "plaintext":
        return value.strip("\n")
    return _unfenced(value)


def locations(result: Any) -> list[tuple[str, dict[str, Any]]]:
    """The places that an answer names, each a URI and a range: from a
    `Location`, a list of them, or a list of `LocationLink`s.  A place that
    is named twice is given once."""
    items = as_list(result) if isinstance(result, list) else [result] if result else []
    found: list[tuple[str, dict[str, Any]]] = []
    seen: set[tuple[str, int, int]] = set()
    for item in map(as_dict, items):
        uri = item.get("uri") or item.get("targetUri")
        where = as_dict(
            item.get("range") or item.get("targetSelectionRange") or item.get("targetRange")
        )
        if not isinstance(uri, str) or not where:
            continue
        start = as_dict(where.get("start"))
        key = (uri, int(start.get("line", 0)), int(start.get("character", 0)))
        if key not in seen:
            seen.add(key)
            found.append((uri, where))
    return found


# -- what the client says it can do (doc/LSP.md 3.6) -------------------------------------


def _capabilities(capabilities: dict[str, Any]) -> None:
    document: dict[str, Any] = capabilities["textDocument"]
    document["hover"] = {"contentFormat": ["plaintext", "markdown"]}
    for name in ("definition", "declaration", "typeDefinition", "implementation"):
        document[name] = {"linkSupport": True}
    document["references"] = {}


if _capabilities not in client_module.capability_makers:
    client_module.capability_makers.append(_capabilities)
