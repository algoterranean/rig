"""What a language server answers, in the shapes that the commands use
(doc/LSP.md 5 to 9).  Nothing here asks a server anything, or changes a
buffer: every function takes what was sent and gives what it means."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from rig.lsp import client as client_module
from rig.lsp import positions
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


# -- completion (doc/LSP.md 8) ------------------------------------------------------------

KINDS = {
    1: "text", 2: "method", 3: "function", 4: "constructor", 5: "field", 6: "variable",
    7: "class", 8: "interface", 9: "module", 10: "property", 11: "unit", 12: "value",
    13: "enum", 14: "keyword", 15: "snippet", 16: "color", 17: "file", 18: "reference",
    19: "folder", 20: "enum member", 21: "constant", 22: "struct", 23: "event",
    24: "operator", 25: "type parameter",
}  # fmt: skip
SNIPPET = 2  # an `insertTextFormat`
MAX_LISTED = 100  # candidates in the list at once


@dataclass(frozen=True)
class Completion:
    """One candidate that a server offers."""

    label: str
    kind: str
    detail: str
    filter: str  # what is matched against what was typed
    sort: str  # what it is ordered by among those that match as well
    item: dict[str, Any] = field(compare=False)  # as it was sent

    @property
    def note(self) -> str:
        """Its kind and the server's detail, for beside it in the list."""
        return "  ".join(part for part in (self.kind, self.detail) if part)


def completions(result: Any) -> tuple[list[Completion], bool]:
    """The candidates of an answer, and whether the server said that there
    are more than it sent, so that typing on must ask it again."""
    incomplete = False
    items = result
    if isinstance(result, dict):
        answer = as_dict(result)
        incomplete = bool(answer.get("isIncomplete"))
        items = answer.get("items")
    found: list[Completion] = []
    for item in map(as_dict, as_list(items)):
        label = item.get("label")
        if not isinstance(label, str) or not label:
            continue
        described = as_dict(item.get("labelDetails"))
        detail = str(item.get("detail") or described.get("description") or "")
        found.append(
            Completion(
                label + str(described.get("detail") or ""),
                KINDS.get(item.get("kind", 0), ""),
                " ".join(detail.split()),
                str(item.get("filterText") or label),
                str(item.get("sortText") or label),
                item,
            )
        )
    return found, incomplete


def matching(items: list[Completion], typed: str) -> list[Completion]:
    """Those of ITEMS that TYPED could be the start of, the best first: one
    that begins with it as it is written, then one that begins with it
    whatever the case, then one that has its characters in order.  Among
    those that match as well, the server's order is kept."""

    def rank(item: Completion) -> int | None:
        text = item.filter
        if text.startswith(typed):
            return 0
        folded, wanted = text.casefold(), typed.casefold()
        if folded.startswith(wanted):
            return 1
        at = 0
        for ch in wanted:
            at = folded.find(ch, at) + 1
            if at == 0:
                return None
        return 2

    ranked = [(rank(item), item) for item in items]
    kept = [(found, item) for found, item in ranked if found is not None]
    kept.sort(key=lambda pair: (pair[0], pair[1].sort))
    return [item for _, item in kept[:MAX_LISTED]]


def insertion(item: dict[str, Any]) -> tuple[str, bool, dict[str, Any] | None]:
    """What accepting ITEM puts in the text: the text, whether it is a
    snippet, and the range that the server wants replaced, if it named one."""
    edit = as_dict(item.get("textEdit"))
    is_snippet = item.get("insertTextFormat") == SNIPPET
    if edit:
        where = as_dict(edit.get("range") or edit.get("insert"))
        return str(edit.get("newText", "")), is_snippet, where or None
    return str(item.get("insertText") or item.get("label") or ""), is_snippet, None


def documentation(item: dict[str, Any]) -> str:
    """What is shown beside the list for ITEM: its detail, then what the server says of it."""
    detail = str(item.get("detail") or "").strip()
    said = plain(item.get("documentation"))
    return "\n\n".join(part for part in (detail, said) if part)


# -- signature help ---------------------------------------------------------------------


def signature(result: Any, encoding: str = "utf-16") -> str:
    """The text that says which call is being written: the signature that is
    active, with the parameter that is being typed between `[` and `]`; how
    many signatures there are, if there are several; and the documentation of
    the parameter.  Empty if the answer has no signature."""
    answer = as_dict(result)
    found = as_list(answer.get("signatures"))
    if not found:
        return ""
    which = answer.get("activeSignature")
    which = which if isinstance(which, int) and 0 <= which < len(found) else 0
    active = as_dict(found[which])
    label = str(active.get("label", ""))
    parameters = as_list(active.get("parameters"))
    number = active.get("activeParameter", answer.get("activeParameter"))
    number = number if isinstance(number, int) else 0
    said = ""
    if 0 <= number < len(parameters):
        parameter = as_dict(parameters[number])
        named: Any = parameter.get("label")
        start = end = -1
        if isinstance(named, str) and named:
            start = label.find(named)
            end = start + len(named) if start >= 0 else -1
        elif isinstance(named, list) and len(as_list(named)) == 2:
            # Counted in the units of UTF-16, whatever was agreed for positions.
            first, last = as_list(named)
            start = positions.from_units(label, int(first), positions.UTF16)
            end = positions.from_units(label, int(last), positions.UTF16)
        if 0 <= start < end:
            label = f"{label[:start]}[{label[start:end]}]{label[end:]}"
        said = plain(parameter.get("documentation"))
    lines = [label + (f"   ({which + 1} of {len(found)})" if len(found) > 1 else "")]
    said = said or plain(active.get("documentation")).split("\n\n", 1)[0]
    if said:
        lines.append(said)
    return "\n".join(lines)


# -- code actions (doc/LSP.md 9.3) ----------------------------------------------------------

ACTION_KINDS = [
    "", "quickfix", "refactor", "refactor.extract", "refactor.inline", "refactor.rewrite",
    "source", "source.organizeImports", "source.fixAll",
]  # fmt: skip


def actions(result: Any) -> list[tuple[str, str, dict[str, Any]]]:
    """The actions of an answer that can be taken: the title of each, its
    kind, and the action as it was sent.  The one that the server prefers is
    first.  An action that the server has disabled is left out."""
    found: list[tuple[int, str, str, dict[str, Any]]] = []
    for number, item in enumerate(map(as_dict, as_list(result))):
        title = item.get("title")
        if not isinstance(title, str) or not title or item.get("disabled"):
            continue
        preferred = 0 if item.get("isPreferred") else 1
        found.append((preferred * 1000 + number, title, str(item.get("kind") or ""), item))
    found.sort(key=lambda entry: entry[0])
    return [(title, kind, item) for _, title, kind, item in found]


def command_of(action: dict[str, Any]) -> tuple[str, list[Any]] | None:
    """The command that ACTION has the server run, with its arguments.  An
    action may be a command itself, or may carry one."""
    found = action.get("command")
    if isinstance(found, dict):
        action = as_dict(found)
        found = action.get("command")
    if not isinstance(found, str) or not found:
        return None
    return found, as_list(action.get("arguments"))


# -- what the client says it can do (doc/LSP.md 3.6) -------------------------------------


def _capabilities(capabilities: dict[str, Any]) -> None:
    document: dict[str, Any] = capabilities["textDocument"]
    document["hover"] = {"contentFormat": ["plaintext", "markdown"]}
    for name in ("definition", "declaration", "typeDefinition", "implementation"):
        document[name] = {"linkSupport": True}
    document["references"] = {}
    document["completion"] = {
        "contextSupport": True,
        "completionItem": {
            "snippetSupport": True,
            "documentationFormat": ["plaintext", "markdown"],
            "labelDetailsSupport": True,
            "resolveSupport": {"properties": ["documentation", "detail", "additionalTextEdits"]},
        },
        "completionItemKind": {"valueSet": list(KINDS)},
    }
    document["rename"] = {"prepareSupport": True}
    document["formatting"] = {}
    document["rangeFormatting"] = {}
    document["codeAction"] = {
        "codeActionLiteralSupport": {"codeActionKind": {"valueSet": ACTION_KINDS}},
        "resolveSupport": {"properties": ["edit"]},
        "disabledSupport": True,
        "isPreferredSupport": True,
    }
    workspace: dict[str, Any] = capabilities["workspace"]
    workspace["applyEdit"] = True
    workspace["workspaceEdit"] = {"documentChanges": True}
    workspace["executeCommand"] = {}
    document["signatureHelp"] = {
        "contextSupport": True,
        "signatureInformation": {
            "documentationFormat": ["plaintext", "markdown"],
            "parameterInformation": {"labelOffsetSupport": True},
            "activeParameterSupport": True,
        },
    }


if _capabilities not in client_module.capability_makers:
    client_module.capability_makers.append(_capabilities)
