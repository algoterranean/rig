"""Standard commands: search everything (doc/SEARCH.md).

One prompt that finds projects, files, buffers, commands, settings, what is
a buffer's own, help and key bindings, and does what the one chosen is for.
"""

from __future__ import annotations

from typing import Any

from rig import apropos, outline
from rig.apropos import Item
from rig.commands import command
from rig.completion import Candidate
from rig.editor import current, ed
from rig.errors import Quit, RigError
from rig.minibuffer import Minibuffer
from rig.std import bookmarks
from rig.std import help as help_commands


class _Everything:
    """The prompt's candidates: what the text typed so far finds, for the
    view that the search was opened from."""

    def __init__(self, view: Any) -> None:
        self.view = view

    async def candidates(self, text: str, pos: int) -> list[Candidate]:
        frame = ed.frame
        if frame is None:
            return []
        found = await apropos.search(current(), frame, text, view=self.view)
        return [Candidate(item.text, _annotation(item), item) for item in found]


# Where a search's prompt keeps the view that the search is about.
_ABOUT = "_apropos_about"


def _annotation(item: Item) -> str:
    label = apropos.LABELS.get(item.kind, item.kind)
    return f"{label}  {item.note}" if item.note else label


def _show_variable(name: str, buffer: Any) -> None:
    if name not in buffer.locals:
        raise RigError(f"{buffer.name} has no variable called {name}")
    value = buffer.locals[name]

    def write(into: Any) -> None:
        help_commands.heading(into, name)
        into.insert(
            len(into),
            f"\nA variable of the buffer {buffer.name}.\n\n"
            f"Value: {value!r}\nType: {type(value).__name__}\n",
        )

    help_commands.show_help(write)


async def choose(item: Item, view: Any = None) -> None:
    """Do what ITEM is for (SEARCH 3).  VIEW is the view the search was
    about, whose buffer a variable that was found is a variable of."""
    frame = ed.frame
    if frame is None:
        raise RigError("No frame")
    about = view if view is not None and view.id in frame.views else frame.focus
    kind, data = item.kind, item.data
    if kind == "project":
        workspace = ed.workspaces.get(data)
        if workspace is None:
            raise RigError(f"The project {item.text} is no longer there")
        frame.switch(workspace)
        ed.message(f"Project {workspace.name}")
    elif kind == "buffer":
        buffer = ed.buffers.get(str(data))
        if buffer is None:
            raise RigError(f"The buffer {item.text} is no longer there")
        ed.show(buffer, focus=True)
    elif kind == "file":
        ed.show(ed.buffers.visit(str(data)), focus=True)
    elif kind == "bookmark":
        bookmarks.go(item.key)
    elif kind == "symbol":
        name, pos = data
        if about.buffer.name != name:
            raise RigError(f"The buffer {name} is no longer on show")
        outline.go_to(about, int(pos))
    elif kind in ("command", "key"):
        await ed.call(str(data))
    elif kind == "setting":
        _open_setting(str(data))
    elif kind in ("mode", "local", "help"):
        what, name = data
        if what == "command":
            if kind == "help":
                help_commands.describe_command_named(name)
            else:
                await ed.call(name)
        elif what == "option":
            if kind == "help":
                help_commands.describe_option_named(name)
            else:
                _open_setting(name)  # where it can be changed
        else:
            _show_variable(name, about.buffer)
    else:
        raise RigError(f"Nothing is known to do with a {kind}")


def _open_setting(name: str) -> None:
    """Show the setting NAME where it can be changed: in the settings view,
    in a frontend that draws one; in the help buffer, in one that does not."""
    frame = ed.frame
    if frame is not None and frame.draws_workbench:
        frame.settings_find = name
        frame.settings_finds += 1
        frame.settings_open = True
        ed.update_frames()
    else:
        help_commands.describe_option_named(name)


@command(name="apropos.search")
async def search_everything(query: str = "") -> None:
    """Search everything: projects, files, buffers, commands, settings, help
    and keys.  Type to narrow, and choose one to open, run or view it.  A
    first character searches one kind: `>` commands, `@` projects, `/`
    files, `#` buffers, `=` settings, `?` help, `^` keys, `$` the symbols
    of the buffer."""
    frame = ed.frame
    if frame is None:
        raise RigError("No frame")
    # What the search is about is the view the keyboard was in, which the
    # prompt is about to take it from.  Opened from another search's prompt,
    # it is about what that one is about.
    view: Any = frame.focus
    view = view.buffer.locals.get(_ABOUT, view)
    box = Minibuffer(
        frame,
        "Search: ",
        completer=_Everything(view),
        history="apropos",
        initial=query,
        submit_selects=True,
    )
    box.buffer.locals[_ABOUT] = view
    box.max_candidates = apropos.MAX_SHOWN
    box.placeholder = "projects, files, buffers, commands, settings   > @ / # = ? ^ $ narrow"
    frame.prompt(box)
    box.refresh_candidates()
    answer = box.answer()
    try:
        typed = await ed.dispatcher.wait(answer)
    except Quit:
        raise
    finally:
        box.close()
        if answer.done() and not answer.cancelled():
            answer.exception()  # seen: nothing is left to warn about
    chosen = box.chosen
    item: Any = chosen.value if chosen is not None else None
    if not isinstance(item, Item):
        if typed.strip():
            raise RigError(f"Nothing matches {typed.strip()}")
        return
    # A symbol is not counted as a use: its place in the list is its place in the text.
    if item.kind != "symbol" and not apropos.usage_of(current()).used(item):
        usage = apropos.usage_of(current())
        if not usage.failed:
            usage.failed = True
            ed.message(f"What was chosen could not be written to {usage.file}", kind="log")
    await choose(item, view)


@command(name="symbol.search")
async def search_symbols() -> None:
    """Go to a symbol of the buffer: a function, a class, a heading.  This
    is the search of everything, narrowed to the buffer's symbols."""
    await search_everything("$")


@command(name="apropos.forget")
def forget() -> None:
    """Forget which results of a search were chosen, and how often."""
    apropos.usage_of(current()).forget()
    ed.message("The search has forgotten what was chosen")
