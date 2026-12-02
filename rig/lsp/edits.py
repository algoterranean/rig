"""Text edits from a language server (doc/LSP.md 9.1): the order in which
the edits of one document are applied, and applying them to a buffer."""

from __future__ import annotations

import difflib
from typing import Any

from rig.errors import RigError
from rig.lsp import positions
from rig.lsp.shape import as_dict, as_list

# An edit, in a text's own positions: [start, end) is replaced by the string.
type Edit = tuple[int, int, str]

# A replacement of more lines than this is not looked into for the lines
# that it leaves as they were.
MAX_COMPARED = 20_000
# Lines that were replaced by others are compared character by character
# if the two together are no longer than this.
MAX_WITHIN = 4000


class EditError(RigError):
    """Edits that cannot be applied as they were sent."""


def ordered(edits: list[Edit]) -> list[Edit]:
    """EDITS in the order in which they are applied: from the end of the
    text to the start, so that no edit moves the place of one that is still
    to be applied.  Edits at the same place are applied in the reverse of the
    order given, which leaves their texts in the order given.  Edits that
    overlap are refused."""
    numbered = sorted(enumerate(edits), key=lambda item: (item[1][0], item[1][1], item[0]))
    for (_, before), (_, after) in zip(numbered, numbered[1:], strict=False):
        if after[0] < before[1]:
            raise EditError("The language server sent edits that overlap")
    return [edit for _, edit in reversed(numbered)]


def apply_to_text(text: str, edits: list[Edit]) -> str:
    """TEXT with EDITS made to it."""
    for start, end, new in ordered(edits):
        text = text[:start] + new + text[end:]
    return text


def narrowed(old: str, new: str, start: int = 0) -> list[Edit]:
    """The replacement of OLD, which is at START, by NEW, as edits of only
    what differs: what the two begin and end with alike is left out, and so
    are the lines between that are the same.  Positions that are not in a
    changed part then stay where they are: a cursor, a mark."""
    if old == new:
        return []
    head = 0
    limit = min(len(old), len(new))
    while head < limit and old[head] == new[head]:
        head += 1
    tail = 0
    while tail < limit - head and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    a, b = old[head : len(old) - tail], new[head : len(new) - tail]
    base = start + head
    a_lines, b_lines = a.splitlines(keepends=True), b.splitlines(keepends=True)
    if len(a_lines) < 2 or len(a_lines) + len(b_lines) > MAX_COMPARED:
        return [(base, base + len(a), b)]
    offsets = [0]
    for line in a_lines:
        offsets.append(offsets[-1] + len(line))
    found: list[Edit] = []
    # An empty line is no place to match two texts at: with only that in
    # common, a line that was formatted would be taken out and put back.
    matcher = difflib.SequenceMatcher(_blank, a_lines, b_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            at = base + offsets[i1]
            found.extend(_within(a[offsets[i1] : offsets[i2]], "".join(b_lines[j1:j2]), at))
    return found


def _blank(line: str) -> bool:
    return not line.strip()


def _within(old: str, new: str, start: int) -> list[Edit]:
    """The replacement of the lines OLD, at START, by the lines NEW, as
    edits of the characters that differ.  A formatter mostly moves spaces:
    a cursor in a word of a line that was formatted then stays in the word."""
    if not old or not new or len(old) + len(new) > MAX_WITHIN:
        return [(start, start + len(old), new)]
    matcher = difflib.SequenceMatcher(None, old, new, autojunk=False)
    return [
        (start + i1, start + i2, new[j1:j2])
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def spans(buffer: Any, edits: list[Any], encoding: str) -> list[Edit]:
    """The `TextEdit`s of the protocol EDITS as edits in BUFFER's positions."""
    found: list[Edit] = []
    for edit in map(as_dict, edits):
        # An edit that offers to insert or to replace (`InsertReplaceEdit`) inserts.
        where = as_dict(edit.get("range") or edit.get("insert"))
        start, end = positions.span(buffer, where, encoding)
        found.append((start, end, str(edit.get("newText", "")).replace("\r\n", "\n")))
    return found


def apply(buffer: Any, edits: list[Any], encoding: str) -> int:
    """Make the protocol's EDITS to BUFFER, and return how many places changed.
    Nothing is changed if the edits overlap."""
    changes: list[Edit] = []
    for start, end, new in ordered(spans(buffer, edits, encoding)):
        changes.extend(reversed(narrowed(buffer[start:end], new, start)))
    for start, end, new in changes:
        buffer.replace(start, end, new)
    return len(changes)


def documents(edit: Any) -> list[tuple[str, int | None, list[Any]]]:
    """The documents that a `WorkspaceEdit` changes: for each its URI, the
    version that the edits are of if the server said, and its `TextEdit`s.
    An edit that creates, renames or deletes a file is refused (L10)."""
    sent = as_dict(edit)
    found: dict[str, tuple[int | None, list[Any]]] = {}
    if "documentChanges" in sent:
        for change in map(as_dict, as_list(sent.get("documentChanges"))):
            if "kind" in change:
                raise EditError(
                    f"The language server asked to {change['kind']} a file, which Rig does not do"
                )
            document = as_dict(change.get("textDocument"))
            uri = str(document.get("uri", ""))
            version = document.get("version")
            before = found.get(uri, (None, []))
            found[uri] = (
                version if isinstance(version, int) else before[0],
                [*before[1], *as_list(change.get("edits"))],
            )
    else:
        for uri, changes in as_dict(sent.get("changes")).items():
            found[uri] = (None, as_list(changes))
    return [(uri, version, changes) for uri, (version, changes) in found.items() if changes]
