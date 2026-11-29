"""Standard commands and the option: how large the interface is drawn (FRONTEND 8.5).

The scale is one number for everything a frontend draws: the text, the bars,
the sidebars and the spaces between them.  A frontend that can draw at a
scale says so with the capability `scale`, and is told the number with
`ui.scale`: when it attaches, and whenever the number changes.
"""

from __future__ import annotations

from typing import Any

from rig.commands import command
from rig.editor import ed
from rig.errors import RigError
from rig.hooks import ui_attached
from rig.options import Option

# The sizes the commands step through, in percent.  They are a browser's zoom
# levels: close together near 100, where a small change is what is wanted.
STEPS = (50, 67, 75, 80, 90, 100, 110, 125, 150, 175, 200, 250, 300)
DEFAULT = 100


def stepped(percent: int, direction: int) -> int:
    """The step after PERCENT (DIRECTION > 0) or before it; PERCENT need not
    be a step.  At either end it is the end."""
    if direction > 0:
        return next((step for step in STEPS if step > percent), STEPS[-1])
    return next((step for step in reversed(STEPS) if step < percent), STEPS[0])


scale = Option(
    "interface_scale",
    int,
    DEFAULT,
    "How large everything is drawn, as a percentage: the text, the bars and the sidebars"
    " together. `view.scale_up` (C-=) and `view.scale_down` (C--) change it by a step.",
    minimum=STEPS[0],
    maximum=STEPS[-1],
    group="Appearance",
)


def _scales(frame: Any) -> bool:
    return frame is not None and "scale" in frame.capabilities and frame.conn is not None


def _tell(frame: Any) -> None:
    if _scales(frame):
        frame.conn.notify("ui.scale", int(ed.options.interface_scale))


def _changed(value: Any, buffer: Any) -> None:
    if buffer is not None:
        return  # the scale is the interface's, not a buffer's
    for frame in list(ed.frames.values()):
        _tell(frame)


scale.on_change.add(_changed)
ui_attached.add(_tell)


def _set(percent: int, end: str = "") -> None:
    """Make PERCENT the scale, and write it to the settings file as the
    settings view would, so that it is the scale the next time too."""
    frame = ed.frame
    if not _scales(frame):
        raise RigError("This frontend cannot change the size of what it draws")
    from rig import settings

    why = end if percent == ed.options.interface_scale else ""
    # Written even where the scale is PERCENT already: the file may say
    # otherwise, where an earlier write of it failed.  A file that says
    # PERCENT is left alone.
    try:
        settings.set_value(frame, settings.USER, "interface_scale", percent)
    except settings.SettingsError as exc:
        why = f" (for now: {exc})"
    if percent != ed.options.interface_scale:
        ed.options.interface_scale = percent  # also where code had set it after the file
    ed.message(f"Scale: {percent}%{why}")


@command(name="view.scale_up")
def scale_up() -> None:
    """Draw everything a step larger: the text, the bars and the sidebars together."""
    _set(stepped(int(ed.options.interface_scale), 1), " (the largest)")


@command(name="view.scale_down")
def scale_down() -> None:
    """Draw everything a step smaller: the text, the bars and the sidebars together."""
    _set(stepped(int(ed.options.interface_scale), -1), " (the smallest)")


@command(name="view.scale_reset")
def scale_reset() -> None:
    """Draw everything at its usual size again."""
    _set(DEFAULT)
