"""What is paused (doc/DEBUG.md 4): the editor's own debugger, a session, or both."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from rig.editor import Editor

KEY = "debug session"  # as in `rig.dap`, which is not imported here: the display asks often


def _session(editor: Editor) -> Any:
    found = editor.kept.get(KEY)
    return found if found is not None and found.state != "ended" else None


def statuses(editor: Editor) -> list[str]:
    """What a modeline says is paused, one text for each thing: `paused` or
    `inspecting` for the editor's own debugger, and `NAME paused` for a
    session, whose program is what has stopped and not the editor."""
    found: list[str] = []
    own = editor.debugger.status
    if own:
        found.append(own)
    session = _session(editor)
    if session is not None and session.state == "paused":
        found.append(f"{session.name} paused")
    return found


def stepping(editor: Editor) -> bool:
    """Whether the stepping keys apply: something is paused that they can step."""
    return bool(statuses(editor))
