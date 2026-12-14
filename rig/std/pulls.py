"""Standard commands: the open pull requests on GitHub (WORKSPACE 5.5.2).

The pane below the git panel runs these, and so can a key or a line of
Python: open a pull request's page in the browser, and read the list again.
"""

from __future__ import annotations

import asyncio
import webbrowser
from typing import Any

from rig import pulls
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError


def _listed() -> dict[str, Any] | None:
    frame = ed.frame
    return pulls.describe(ed, frame.workspace) if frame is not None else None


@command(name="pulls.open")
async def open_pull(number: int = 0) -> None:
    """Open a pull request's page on GitHub in the browser: the one with
    NUMBER, or else the one of the branch that is checked out."""
    listed = _listed()
    if listed is None:
        raise RigError("The project has no remote on GitHub")
    found = [
        pull
        for pull in listed["pulls"]
        if (pull["number"] == int(number) if number else pull["current"])
    ]
    if not found:
        if number:
            raise RigError(f"No open pull request is numbered {int(number)}")
        raise RigError("The branch has no open pull request")
    url = str(found[0]["url"])
    if not url.startswith("https://github.com/"):
        raise RigError("That pull request has no page on GitHub")
    # The browser is started by the system; that can take a moment.
    if not await asyncio.to_thread(webbrowser.open, url):
        raise RigError("No browser could be started")
    ed.message(f"Opened #{found[0]['number']} in the browser")


@command(name="pulls.refresh")
def refresh() -> None:
    """Read the open pull requests again from GitHub."""
    pulls.schedule(ed, now=True)


@command(name="view.focus_pulls")
def focus_pulls() -> None:
    """Move the keyboard to the pane of pull requests.  Escape gives it back
    to the text."""
    frame = ed.frame
    if frame is None or not frame.draws_workbench or frame.conn is None:
        raise RigError("This frontend has no pane of pull requests")
    if pulls.describe(ed, frame.workspace) is None:
        raise RigError("The project has no remote on GitHub")
    from rig import workbench

    workbench.set_region(frame, "details", True)
    if frame.workspace.pulls_folded:
        frame.workspace.pulls_folded = False
        ed.update_frames()
        pulls.schedule(ed)
    frame.conn.notify("ui.focus", "pulls")
