"""A client for the Debug Adapter Protocol (doc/DEBUG.md): the user's
programs, run under a debugger that has an adapter.

The editor's own debugger, which pauses the editor's own Python, is
`rig.debug`.  The commands that both share are in `rig/debug/ui.py`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rig.dap import adapters
from rig.dap.adapters import Adapter, for_mode, register
from rig.dap.client import DapError
from rig.dap.launch import Launch, LaunchError
from rig.dap.session import Hooks, Session
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.editor import Editor

__all__ = [
    "Adapter",
    "DapError",
    "Hooks",
    "Launch",
    "LaunchError",
    "Session",
    "adapters",
    "for_mode",
    "register",
    "session",
]

KEY = "debug session"  # in `ed.kept`: the session, while there is one


@provisional("0.1")
def session(editor: Editor | None = None) -> Session | None:
    """The session of the editor, if it has one that has not ended."""
    if editor is None:
        from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

        # A hook may ask where no editor runs: a buffer of a test's own.
        editor = _current.get(None)
        if editor is None:
            return None
    found = editor.kept.get(KEY)
    return found if isinstance(found, Session) and not found.ended else None
