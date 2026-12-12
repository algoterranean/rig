"""Standard commands: addresses on the web, which the system's browser opens,
and the menu that a frontend shows at the pointer (doc/ACP.md 10.7, M5).

Only an address whose scheme is `http` or `https` is opened.  The text that
names it may come from an agent, which is not to be trusted to choose what
the system runs: a `file:` address, a `javascript:` one or an application's
own scheme is refused.
"""

from __future__ import annotations

import webbrowser
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from rig.commands import command
from rig.editor import ed
from rig.errors import RigError

if TYPE_CHECKING:
    from rig.window import Frame

SCHEMES = ("http", "https")
# What opens an address: the system's browser.  A test puts a recorder here.
opener: Callable[[str], Any] = webbrowser.open
# How long a menu waits for the user, in seconds.
MENU_WAIT = 600.0


def web_address(text: str) -> str | None:
    """TEXT, if it is an address that may be opened in a browser."""
    text = text.strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return None
    if parts.scheme.lower() not in SCHEMES or not parts.netloc:
        return None
    return text


def browse(address: str) -> None:
    """Open ADDRESS in the system's browser, if it is a web address."""
    found = web_address(address)
    if found is None:
        raise RigError(f"Not opened: {address} is not a web address")
    opener(found)
    ed.message(f"Opened {found}")


@command(name="browse_url")
def browse_url(url: str) -> None:
    """Open URL, an address on the web, in the system's browser."""
    browse(url)


def copy(text: str) -> None:
    """Put TEXT on the system clipboard and the kill ring, as a copy does."""
    ed.kill_ring.push([text], ed.frame, source="copy")
    ed.message(f"Copied {text}")


async def menu(frame: Frame, items: list[dict[str, str]]) -> str | None:
    """Show ITEMS, each an `id` and a `label`, as a menu at the pointer, and
    give the `id` of the one chosen.  None if none was, or if the frame's
    frontend does not draw such a menu."""
    if not frame.draws_menus:
        return None
    chosen = await frame.request("ui.context_menu", items, timeout=MENU_WAIT)
    return chosen if isinstance(chosen, str) else None
