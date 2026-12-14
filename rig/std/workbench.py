"""Standard commands: showing and hiding the regions of the workbench (WORKSPACE 5.1)."""

from __future__ import annotations

from rig import workbench
from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.window import Frame

_NAMES = {
    "meta": "meta bar",
    "project": "project sidebar",
    "details": "details sidebar",
    "options": "options sidebar",
    "status": "status bar",
}


def _frame() -> Frame:
    frame: Frame = ed.frame
    if not frame.draws_workbench:
        raise RigError("This frontend draws no sidebars or bars")
    return frame


def _toggle(name: str) -> None:
    frame = _frame()
    shown = not frame.regions[name]["shown"]
    workbench.set_region(frame, name, shown)
    ed.message(f"The {_NAMES[name]} is {'shown' if shown else 'hidden'}")


@command(name="view.toggle_meta_bar")
def toggle_meta_bar() -> None:
    """Show or hide the meta bar, the strip across the top of the window."""
    _toggle("meta")


@command(name="view.toggle_project_sidebar")
def toggle_project_sidebar() -> None:
    """Show or hide the project sidebar, the list of projects at the left."""
    _toggle("project")


@command(name="view.toggle_details_sidebar")
def toggle_details_sidebar() -> None:
    """Show or hide the details sidebar: the project's files and its git status."""
    _toggle("details")


@command(name="view.toggle_options_sidebar")
def toggle_options_sidebar() -> None:
    """Show or hide the options sidebar, at the right, which holds the
    outline: the symbols of the buffer."""
    _toggle("options")


def _show_outline(frame: Frame) -> None:
    """Show the options sidebar, and the outline unfolded in it."""
    frame.regions["options"]["outline_folded"] = False
    workbench.set_region(frame, "options", True)


@command(name="view.focus_outline")
def focus_outline() -> None:
    """Show the options sidebar and move the keyboard to the outline in it:
    the symbols of the buffer.  Escape gives the keyboard back to the text."""
    frame = _frame()
    if frame.conn is None:
        raise RigError("This frontend has no outline")
    _show_outline(frame)
    frame.conn.notify("ui.focus", "outline")


@command(name="view.toggle_outline")
def toggle_outline() -> None:
    """Fold the outline under its heading in the options sidebar, or unfold
    it.  With the sidebar hidden, show the sidebar and the outline in it."""
    frame = _frame()
    options = frame.regions["options"]
    if not options["shown"] or options["outline_folded"]:
        _show_outline(frame)
        return
    options["outline_folded"] = True
    frame.schedule_update()


@command(name="view.fold_outline_rows")
def fold_outline_rows() -> None:
    """Fold every row at the top of the outline, so that only those rows are
    shown: the turns of a conversation, without their tool calls.  If they
    are all folded, unfold them.  Which rows are folded is the frontend's
    own (WORKSPACE 5.6), so it is told to do it."""
    frame = _frame()
    if frame.conn is None:
        raise RigError("This frontend has no outline")
    _show_outline(frame)
    frame.conn.notify("ui.fold_outline_rows")


@command(name="view.toggle_status_bar")
def toggle_status_bar() -> None:
    """Show or hide the status bar's items.  Messages are shown there either way."""
    _toggle("status")


@command(name="view.toggle_workbench")
def toggle_workbench() -> None:
    """Hide everything around the main area, or bring it back as it was by default."""
    frame = _frame()
    any_shown = any(region["shown"] for region in frame.regions.values())
    for name in workbench.REGIONS:
        shown = not any_shown and name not in workbench.HIDDEN_AT_FIRST
        workbench.set_region(frame, name, shown)
    ed.message("Only the text is shown" if any_shown else "The bars and sidebars are shown")


@command(name="view.toggle_bottom_panel")
def toggle_bottom_panel() -> None:
    """Show or hide the panel under the main area."""
    frame: Frame = ed.frame
    panel = frame.panels.get("bottom")
    if panel is None or not panel.tabs:
        raise RigError("There is nothing in the bottom panel")
    if panel.visible:
        panel.hide()
    else:
        panel.reveal()
