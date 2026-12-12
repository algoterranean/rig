"""Key menus (doc/KEYMENUS.md): menus of keys, data in the engine, drawn by the frontend.

A key menu is a panel of keys under headings.  While one is open the keys
are its own: a key runs the command beside it, or opens another menu.  It is
what a hydra is in Emacs, and the menus of bitmacs are where the idea is from.

This is not the application menu (`rig/menu.py`), which is the bar of menus
that the frontend draws along the top.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

from rig import commands as commands_module
from rig import keys as keys_module
from rig import options as options_module
from rig.commands import Command
from rig.errors import RigError
from rig.options import Option
from rig.ownership import caller_module, ownership
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.window import Frame

# These close a menu whatever it holds: no item can take them.
QUIT_KEYS = ("C-g", "<escape>")
# These do so unless an item has the key.
CLOSE_KEY = "q"
BACK_KEY = "<backspace>"  # to the menu that this one was opened from

Option(
    "key_menu_foreign_keys",
    str,
    "warn",
    "What a key that an open key menu does not have does: warn and leave the menu "
    "open, or close the menu and run as it would have with no menu.",
    choices=("warn", "run"),
    group="Keys",
)
Option(
    "key_menu_timeout",
    float,
    0.0,
    "Seconds without a key after which an open key menu closes.  0 is never.",
    minimum=0,
    group="Keys",
)


@provisional("0.1")
@dataclass(frozen=True)
class Item:
    """One key of a menu, and what it does: a command, or another menu."""

    keys: tuple[str, ...]
    label: str
    command: str | None = None
    menu: str | None = None
    args: tuple[Any, ...] = ()
    stay: bool | None = None  # whether the menu stays open afterwards; None: as the menu says
    option: str | None = None  # an option whose value is shown beside the label


def default_label(name: str) -> str:
    """What an item is called when nothing says: `git.stage_all` is "stage all"."""
    return name.rpartition(".")[2].replace("_", " ").replace("-", " ")


def default_title(name: str) -> str:
    return name.replace("_", " ").replace("-", " ").capitalize()


def _conflicts(one: tuple[str, ...], other: tuple[str, ...]) -> bool:
    """Whether two key sequences cannot both be in a menu: one begins the other."""
    shorter = min(len(one), len(other))
    return one[:shorter] == other[:shorter]


@provisional("0.1")
class KeyMenu:
    """A menu: a title, and columns of items under headings."""

    def __init__(
        self, name: str, title: str | Callable[[], str] | None = None, *, stay: bool = False
    ) -> None:
        self.name = name
        # What is shown at the top.  A function is called each time the menu is drawn.
        self.title: str | Callable[[], str] = title if title is not None else default_title(name)
        self.stay = stay  # whether the menu stays open after a key, unless the item says
        self.columns: dict[str, list[Item]] = {}  # heading -> items, both in order

    @provisional("0.1")
    def add(
        self,
        column: str,
        key: str,
        command: str | None = None,
        label: str | None = None,
        *,
        menu: str | None = None,
        stay: bool | None = None,
        args: tuple[Any, ...] | list[Any] = (),
        option: str | None = None,
    ) -> Item:
        """Put an item under the heading COLUMN: KEY runs COMMAND, or opens MENU.

        KEY is a key or a sequence of them ("g", "g o").  The item takes the
        place of any that the same keys would reach: one on those keys, or on
        keys that begin as they do.
        """
        item = self._put(column, key, command, label, menu, stay, tuple(args), option)
        name, keys = self.name, item.keys
        ownership.record(caller_module(), "key menu item", (name, keys), lambda: self._drop(keys))
        return item

    def _put(
        self,
        column: str,
        key: str,
        command: str | None,
        label: str | None,
        menu: str | None,
        stay: bool | None,
        args: tuple[Any, ...],
        option: str | None,
    ) -> Item:
        if (command is None) == (menu is None):
            raise ValueError("an item has a command or a menu, and not both")
        keys = keys_module.parse(key)
        if keys[0] in QUIT_KEYS:
            raise ValueError(f"{keys[0]} always closes a key menu: an item cannot have it")
        target = command if command is not None else cast(str, menu)
        item = Item(keys, label or default_label(target), command, menu, args, stay, option)
        place: int | None = None
        for heading, items in self.columns.items():
            kept: list[Item] = []
            for old in items:
                if old.keys == keys and heading == column:
                    place = len(kept)  # the new one goes where the old one was
                if not _conflicts(old.keys, keys):
                    kept.append(old)
            items[:] = kept
        items = self.columns.setdefault(column, [])
        items.insert(len(items) if place is None else place, item)
        self._tidy(keep=column)
        return item

    def _tidy(self, keep: str | None = None) -> None:
        for heading in [h for h, items in self.columns.items() if not items and h != keep]:
            del self.columns[heading]

    def _drop(self, keys: tuple[str, ...]) -> None:
        for items in self.columns.values():
            items[:] = [item for item in items if item.keys != keys]
        self._tidy()

    @provisional("0.1")
    def remove(self, key: str) -> None:
        """Take the item on KEY out of the menu."""
        keys = keys_module.parse(key)
        self._drop(keys)
        ownership.forget("key menu item", (self.name, keys))

    @provisional("0.1")
    def items(self) -> Iterator[Item]:
        for items in self.columns.values():
            yield from items

    def lookup(self, keys: list[str] | tuple[str, ...]) -> Item | bool:
        """The item on KEYS; or True if KEYS begins the keys of one, and False if not."""
        typed = tuple(keys)
        begins = False
        for item in self.items():
            if item.keys == typed:
                return item
            begins = begins or item.keys[: len(typed)] == typed
        return begins

    def copy(self) -> KeyMenu:
        made = KeyMenu(self.name, self.title, stay=self.stay)
        made.columns = {heading: list(items) for heading, items in self.columns.items()}
        return made

    def __repr__(self) -> str:
        return f"<KeyMenu {self.name} ({sum(1 for _ in self.items())} items)>"


@dataclass
class Edit:
    """What the settings file says of one menu (`[menus.NAME]`)."""

    title: str | None = None
    stay: bool | None = None
    replace: bool = False  # start from nothing, not from the menu as code defined it
    remove: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])
    # (column, key, command, label, menu, stay, args, option), as `KeyMenu._put` takes them
    items: list[tuple[Any, ...]] = field(default_factory=list[tuple[Any, ...]])


def _item(column: str, key: str, value: Any) -> tuple[Any, ...]:
    """One item of a settings file, as the arguments of `KeyMenu._put`.
    Raises ValueError with what is wrong with it."""
    if isinstance(value, str):
        value = {"command": value}
    if not isinstance(value, dict):
        raise ValueError("neither a command's name nor a table")
    table = cast(dict[str, Any], value)
    unknown = sorted(set(table) - {"command", "menu", "label", "stay", "args", "option"})
    if unknown:
        raise ValueError(f"it has {', '.join(unknown)}, which an item does not have")
    for name in ("command", "menu", "label", "option"):
        if table.get(name) is not None and not isinstance(table[name], str):
            raise ValueError(f"{name} is not a string")
    stay, args = table.get("stay"), table.get("args", [])
    if stay is not None and not isinstance(stay, bool):
        raise ValueError("stay is neither true nor false")
    if not isinstance(args, list):
        raise ValueError("args is not a list")
    found = (
        column,
        key,
        table.get("command"),
        table.get("label"),
        table.get("menu"),
        stay,
        tuple(cast(list[Any], args)),
        table.get("option"),
    )
    KeyMenu("check")._put(*found)  # pyright: ignore[reportPrivateUsage]
    return found


def parse_settings(table: Any) -> tuple[dict[str, Edit], list[str]]:
    """The `[menus]` table of a settings file, as an edit of each menu that
    it names, and what in it was skipped, each with the reason."""
    edits: dict[str, Edit] = {}
    skipped: list[str] = []
    if not isinstance(table, dict):
        return edits, ["menus (not a table)"]
    for name, section in cast(dict[str, Any], table).items():
        where = f"menus.{name}"
        if not isinstance(section, dict):
            skipped.append(f"{where} (not a table)")
            continue
        edit = edits[str(name)] = Edit()
        for key, value in cast(dict[str, Any], section).items():
            if key == "title" and isinstance(value, str):
                edit.title = value
            elif key in ("stay", "replace") and isinstance(value, bool):
                setattr(edit, key, value)
            elif key == "remove" and isinstance(value, list):
                for entry in cast(list[Any], value):
                    try:
                        edit.remove.append(keys_module.parse(entry))
                    except ValueError, AttributeError:
                        skipped.append(f"{where}.remove ({entry!r} is not a key)")
            elif key == "columns" and isinstance(value, dict):
                for column, items in cast(dict[str, Any], value).items():
                    inner = f"{where}.columns.{column}"
                    if not isinstance(items, dict):
                        skipped.append(f"{inner} (not a table)")
                        continue
                    for item_key, item in cast(dict[str, Any], items).items():
                        try:
                            edit.items.append(_item(str(column), str(item_key), item))
                        except ValueError as exc:
                            skipped.append(f"{inner}.{item_key} ({exc})")
            else:
                skipped.append(f"{where}.{key}")
    return edits, skipped


@dataclass
class Open:
    """The menu that a frame has open."""

    name: str
    back: list[str] = field(default_factory=list[str])  # the menus that led to this one
    pending: list[str] = field(default_factory=list[str])  # keys typed of a longer sequence
    timer: asyncio.TimerHandle | None = None
    # The minibuffer that had the keyboard when the menu was opened, such as
    # a prompt or the input cell of a conversation, or None: in that one the
    # keys are the menu's, and in any other they are not (doc/KEYMENUS.md K7).
    over: int | None = None


class _Pass:
    def __repr__(self) -> str:
        return "PASS"


# What `KeyMenus.feed` answers for a key that is not the menu's after all.
PASS = _Pass()


@provisional("0.1")
class KeyMenus:
    """Every key menu, by name: `ed.key_menus`."""

    def __init__(self, editor: Editor | None = None) -> None:
        self.editor = editor
        self.menus: dict[str, KeyMenu] = {}  # as code defined them
        self.edits: dict[str, Edit] = {}  # what the settings file changes, laid over them

    # -- defining -------------------------------------------------------------

    @provisional("0.1")
    def define(
        self,
        name: str,
        title: str | Callable[[], str] | None = None,
        *,
        stay: bool = False,
        columns: dict[str, list[tuple[Any, ...] | dict[str, Any]]] | None = None,
        owner: str | None = None,
    ) -> KeyMenu:
        """Define the menu NAME, in place of one of that name if there is one.

        COLUMNS gives its items by heading.  An item is `(key, command)`,
        `(key, command, label)`, or a dictionary of the arguments of
        `KeyMenu.add`: `{"key": "b", "menu": "buffers"}`.
        """
        menu = KeyMenu(name, title, stay=stay)
        for heading, items in (columns or {}).items():
            for item in items:
                if isinstance(item, dict):
                    menu._put(  # pyright: ignore[reportPrivateUsage]
                        heading,
                        item["key"],
                        item.get("command"),
                        item.get("label"),
                        item.get("menu"),
                        item.get("stay"),
                        tuple(item.get("args", ())),
                        item.get("option"),
                    )
                else:
                    key, command, *label = item
                    menu._put(  # pyright: ignore[reportPrivateUsage]
                        heading, key, command, label[0] if label else None, None, None, (), None
                    )
        self.menus[name] = menu
        ownership.record(
            owner or caller_module(), "key menu", name, lambda: self._forget(name, menu)
        )
        self._changed()
        return menu

    def _forget(self, name: str, menu: KeyMenu) -> None:
        if self.menus.get(name) is menu:
            del self.menus[name]
            self._changed()

    @provisional("0.1")
    def menu(self, name: str) -> KeyMenu:
        """The menu NAME as code defined it, to add to or take from.  One that
        is not there yet is made, empty."""
        owner = caller_module()
        found = self.menus.get(name)
        if found is None:
            return self.define(name, owner=owner)
        if ownership.owner_of("key menu", name) == owner:
            # The module that made the menu asks for it again: evaluating it
            # a second time must count the menu among what it still registers.
            menu = found
            ownership.record(owner, "key menu", name, lambda: self._forget(name, menu))
        return found

    @provisional("0.1")
    def remove(self, name: str) -> None:
        if self.menus.pop(name, None) is not None:
            ownership.forget("key menu", name)
            self._changed()

    def apply_settings(self, table: Any) -> list[str]:
        """Lay the `[menus]` table of the settings file over the menus, in
        place of what the file said before.  Returns what was skipped."""
        self.edits, skipped = parse_settings(table) if table is not None else ({}, [])
        self._changed()
        return skipped

    def _changed(self) -> None:
        editor = self.editor
        if editor is not None and any(f.key_menu is not None for f in editor.frames.values()):
            editor.update_frames()

    # -- asking ---------------------------------------------------------------

    @provisional("0.1")
    def names(self) -> list[str]:
        """The names of the menus there are, in order."""
        return sorted(self.menus.keys() | self.edits.keys())

    @provisional("0.1")
    def resolved(self, name: str) -> KeyMenu | None:
        """The menu NAME as it is used: as code defined it, with what the
        settings file changes.  A copy: changing it changes nothing."""
        base, edit = self.menus.get(name), self.edits.get(name)
        if edit is None:
            return base.copy() if base is not None else None
        menu = KeyMenu(name) if base is None or edit.replace else base.copy()
        if edit.title is not None:
            menu.title = edit.title
        if edit.stay is not None:
            menu.stay = edit.stay
        for keys in edit.remove:
            menu._drop(keys)  # pyright: ignore[reportPrivateUsage]
        for item in edit.items:
            menu._put(*item)  # pyright: ignore[reportPrivateUsage]
        return menu

    # -- a frame's open menu ----------------------------------------------------

    @provisional("0.1")
    def open(self, frame: Frame, name: str) -> None:
        """Open the menu NAME in FRAME.  From an open menu, that one is where
        the back key leads."""
        if self.resolved(name) is None:
            raise RigError(f"There is no key menu called {name}")
        current = frame.key_menu
        back = [*current.back, current.name] if current is not None else []
        if name in back:
            back = back[: back.index(name)]  # gone round in a circle: back to where it was
        over = frame.focus.id if frame.focus.id in frame.minibuffers else None
        self._set(frame, Open(name, back, over=over))

    @provisional("0.1")
    def takes_keys(self, frame: Frame) -> bool:
        """Whether FRAME's open menu has the keys: one is open, no command
        waits for a key, and the focused view is no minibuffer, or is the one
        the menu was opened from.  A prompt that a command of the menu asked
        has them instead, with the menu put away until it is over."""
        state = frame.key_menu
        if state is None or frame.key_waiters:
            return False
        focus = frame.focus.id
        return focus not in frame.minibuffers or focus == state.over

    @provisional("0.1")
    def close(self, frame: Frame) -> None:
        self._set(frame, None)

    def _set(self, frame: Frame, state: Open | None) -> None:
        current = frame.key_menu
        if current is not None and current.timer is not None:
            current.timer.cancel()
        frame.key_menu = state
        if state is not None:
            self._wait(frame, state)
        frame.schedule_update()

    def _wait(self, frame: Frame, state: Open) -> None:
        """Start again the time after which an idle menu closes, if it does."""
        if state.timer is not None:
            state.timer.cancel()
            state.timer = None
        editor = frame.editor
        seconds = float(editor.options.key_menu_timeout)
        loop = editor.loop
        if seconds > 0 and loop is not None:
            state.timer = loop.call_later(seconds, self._timed_out, frame, state)

    def dismiss(self, frame: Frame) -> None:
        """Close FRAME's menu with nothing run.  A count that was typed for
        the command of one of its keys is over too, and does not pass to the
        next command."""
        self.close(frame)
        frame.prefix = None
        frame.transient = None  # the keys that go on with a count
        frame.clear_keys()

    def _timed_out(self, frame: Frame, state: Open) -> None:
        state.timer = None
        if frame.key_menu is not state or frame.id not in frame.editor.frames:
            return  # closed meanwhile; or the frame is gone, and nothing is owed to it
        if not self.takes_keys(frame):
            # A question has the keyboard, so the keys are not the menu's and
            # neither is a count or a key hint: the time starts again, and
            # the menu is not dismissed under the question.
            self._wait(frame, state)
            return
        self.dismiss(frame)

    def _foreign(self, frame: Frame, typed: str) -> None | _Pass:
        """What was typed is not in the menu: say so; or close the menu and
        answer PASS, when the option says that such a key runs."""
        if frame.editor.options.key_menu_foreign_keys == "run":
            self.close(frame)
            return PASS
        said = f"{typed} is not in this menu ({QUIT_KEYS[0]} closes it)"
        frame.editor.message(said, frame=frame)
        return None

    def feed_text(self, frame: Frame, text: str) -> None | _Pass:
        """Give the menu text that is not one key, such as a word that an
        input method committed.  No item can be on it."""
        state = frame.key_menu
        assert state is not None
        state.pending = []
        self._wait(frame, state)
        frame.schedule_update()
        return self._foreign(frame, text)

    def feed(self, frame: Frame, key: str) -> tuple[Command, Item] | None | _Pass:
        """Give KEY to the menu that FRAME has open.

        A command and the item that named it, when the key runs one; None
        when the menu has dealt with the key; PASS when the menu has closed
        and the key is to do what it does with no menu.
        """
        state = frame.key_menu
        assert state is not None
        editor = frame.editor
        menu = self.resolved(state.name)
        if menu is None:  # removed while it was open
            self.close(frame)
            return PASS
        self._wait(frame, state)
        frame.schedule_update()
        if key in QUIT_KEYS:
            self.dismiss(frame)
            return None
        state.pending.append(key)
        found = menu.lookup(state.pending)
        if found is True:
            return None  # the start of a longer sequence: shown with the menu
        typed = keys_module.describe(state.pending)
        alone = len(state.pending) == 1
        state.pending = []
        if found is False:
            if alone and key == CLOSE_KEY:
                self.dismiss(frame)
            elif alone and key == BACK_KEY and state.back:
                self._set(frame, Open(state.back[-1], state.back[:-1], over=state.over))
            elif alone:
                return self._foreign(frame, typed)
            else:
                said = f"{typed} is not in this menu ({QUIT_KEYS[0]} closes it)"
                editor.message(said, frame=frame)
            return None
        assert isinstance(found, Item)
        if found.menu is not None:
            if self.resolved(found.menu) is None:
                editor.message(f"{typed} opens {found.menu}, which is not defined", frame=frame)
            else:
                self.open(frame, found.menu)
            return None
        assert found.command is not None
        command = commands_module.lookup(found.command)
        if command is None:
            editor.message(f"{typed} runs {found.command}, which is not defined", frame=frame)
            return None
        if not (menu.stay if found.stay is None else found.stay):
            self.close(frame)
        return command, found

    def describe(self, frame: Frame) -> dict[str, Any] | None:
        """What a frontend draws of FRAME's open menu, or None for nothing: no
        menu is open, or the keys are not the menu's for now, because a prompt
        has the keyboard or a command is waiting for one key."""
        state = frame.key_menu
        if state is None or not self.takes_keys(frame):
            return None
        menu = self.resolved(state.name)
        if menu is None:
            return None
        values = frame.focus.buffer.options
        columns: list[dict[str, Any]] = []
        for heading, items in menu.columns.items():
            shown: list[dict[str, Any]] = []
            for item in items:
                entry: dict[str, Any] = {
                    "keys": list(item.keys),
                    "label": item.label,
                    "kind": "menu" if item.menu is not None else "command",
                    "stay": menu.stay if item.stay is None else item.stay,
                    "enabled": (
                        self.resolved(item.menu) is not None
                        if item.menu is not None
                        else item.command in commands_module.commands
                        or item.command in commands_module.aliases
                    ),
                }
                if item.option is not None and item.option in options_module.options:
                    value = values.get(item.option)
                    entry["value"] = (
                        ("on" if value else "off") if isinstance(value, bool) else str(value)
                    )
                shown.append(entry)
            if shown:
                columns.append({"heading": heading, "items": shown})
        return {
            "name": menu.name,
            "title": self._title(menu),
            "back": [self._title(m) for m in map(self.resolved, state.back) if m is not None],
            "pending": list(state.pending),
            "columns": columns,
        }

    def _title(self, menu: KeyMenu) -> str:
        title = menu.title
        if not callable(title):
            return title
        try:
            return str(title())
        except Exception as exc:
            if self.editor is not None:
                self.editor.report_exception(f"the title of the key menu {menu.name}", exc)
            return default_title(menu.name)
