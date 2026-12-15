"""Standard commands: the Linear panel of the details sidebar (WORKSPACE 5.8).

A project is connected to Linear when its settings name a team.  The panel
lists the team's open tickets; these commands read them again, open one in
the browser, and give the panel the keyboard.
"""

from __future__ import annotations

from typing import Any

from rig import linear
from rig.commands import command
from rig.editor import current, ed
from rig.errors import RigError
from rig.options import Option


def _changed(_value: Any, buffer: Any) -> None:
    if buffer is None:
        current().update_frames()  # the panel is described again, and read if the team changed


team = Option(
    "linear_team",
    str,
    "",
    "The Linear team whose open tickets the details sidebar lists: its key"
    " (ALG) or its name. Empty: the project is not connected to Linear, and"
    " the panel is not shown.",
    project=True,
    group="Linear",
)
project = Option(
    "linear_project",
    str,
    "",
    "A Linear project of the team, by its name, to list the tickets of alone."
    " Empty: every open ticket of the team is listed.",
    project=True,
    group="Linear",
)
api_key = Option(
    "linear_api_key",
    str,
    "",
    "Your personal Linear API key (Linear's settings, Security & access)."
    " Empty: the variable LINEAR_API_KEY is used. A project's settings may"
    " not set it.",
    group="Linear",
    secret=True,
)
refresh_minutes = Option(
    "linear_refresh_minutes",
    int,
    5,
    "How often, in minutes, the Linear panel reads the tickets again.",
    minimum=1,
    maximum=1440,
    group="Linear",
)
for _option in (team, project, api_key):
    _option.on_change.add(_changed)


@command(name="linear.refresh")
def refresh() -> None:
    """Read the project's Linear tickets again."""
    frame = ed.frame
    if frame is None:
        raise RigError("There is no project")
    held = linear.of(current()).ensure(frame.workspace, force=True)
    if held is None:
        raise RigError("This project is not connected to Linear: set linear_team in its settings")
    current().update_frames()


@command(name="linear.open")
def open_ticket(identifier: str) -> None:
    """Open the Linear ticket IDENTIFIER (ALG-222) of the project's list in
    the browser."""
    frame = ed.frame
    if frame is None:
        raise RigError("There is no project")
    found = linear.of(current()).ticket(frame.workspace, identifier.strip())
    if found is None or not found["url"]:
        raise RigError(f"No open ticket {identifier} in the project's Linear list")
    from rig.std import links

    links.browse(found["url"])


@command(name="view.focus_linear")
def focus_linear() -> None:
    """Move the keyboard to the Linear panel.  Escape gives it back to the text."""
    frame = ed.frame
    if frame is None or not frame.draws_workbench or frame.conn is None:
        raise RigError("This frontend has no Linear panel")
    if linear.describe(frame) is None:
        raise RigError("This project is not connected to Linear: set linear_team in its settings")
    from rig import workbench

    workbench.set_region(frame, "details", True)
    frame.conn.notify("ui.focus", "linear")
