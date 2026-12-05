"""The application's settings (WORKSPACE 4.5): `~/.rig/settings.toml`.

Options for everything, as data.  What the `[options]` table says becomes
the global value of each option, and a `[mode.NAME.options]` table gives
values to every buffer in that mode.  The file is the user's own, so it may
set any option, not only those a project's file may.

It is read before the user's code is loaded, so that what `init.py` sets
has the last word; and a project's own `.rig/settings.toml` still comes
first for that project's buffers, as it always has.

The file is in the directory of the `meta` project, the one that is always
there, which is how it comes to hand: it is a file of that project like any
other.  Nothing about the project makes these settings global; where the
file is does.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from rig import options as options_module
from rig import paths, project
from rig.text.buffer import Buffer, after_save

if TYPE_CHECKING:
    from rig.editor import Editor

TEMPLATE = """\
# Settings for the whole application.
#
# What is set here applies everywhere.  A project's own
# .rig/settings.toml comes first for that project's files, and what
# init.py sets comes after this file.
#
# [options]
# theme = "light"
# tabs = true
# modeline = false
#
# [mode.python.options]
# tab_width = 4
#
# Key menus (C-; opens the main one).  A key under a heading runs a command:
#
# [menus.main.columns.Mine]
# e = "eval_buffer"
# k = { command = "buffers.kill", label = "kill this buffer" }
"""


def settings_file() -> Path:
    return paths.settings_file()


def load(editor: Editor, *, say_later: bool = False) -> project.Project | None:
    """Read the application's settings file and make its values the global ones.

    A value this set before, and that the file no longer gives, is unset
    again, unless something else has changed it meanwhile.  With SAY_LATER,
    what is wrong with the file is said a moment from now: after whatever
    the command that saved it has to say, which would otherwise cover it."""

    def say(text: str, kind: str) -> None:
        loop = editor.loop
        if say_later and loop is not None:
            loop.call_later(0.05, lambda: editor.guard("a message", editor.message, text, kind))
        else:
            editor.message(text, kind=kind)

    file = settings_file()
    store = editor.option_store
    applied: dict[str, Any] = editor.meta_values
    if not file.is_file():
        found = None
        general: dict[str, Any] = {}
        by_mode: dict[str, dict[str, Any]] = {}
        editor.key_menus.apply_settings(None)
    else:
        found = project.read(paths.meta_dir(), trusted=True, file=file)
        if found.error is not None:
            say(f"{file}: {found.error}", "error")
            return found  # what was applied before stands
        # The `[menus]` table is laid over the key menus (doc/KEYMENUS.md).
        found.skipped.extend(editor.key_menus.apply_settings(found.menus))
        if found.skipped:
            say(f"{file}: skipped {', '.join(found.skipped)}", "warning")
        general, by_mode = found.general, found.by_mode
    for name in list(applied):
        if name not in general:
            if store.values.get(name) == applied[name]:
                store.values.pop(name, None)
                _changed(editor, name)
            del applied[name]
    for name, value in general.items():
        if store.values.get(name) != value or name not in applied:
            store.values[name] = value
            _changed(editor, name)
        applied[name] = value
    if store.mode_values != by_mode:
        before, store.mode_values = store.mode_values, by_mode
        _modes_changed(editor, before, by_mode)
    editor.update_frames()
    return found


def _modes_changed(
    editor: Editor, before: dict[str, dict[str, Any]], after: dict[str, dict[str, Any]]
) -> None:
    """The modes' tables are AFTER where they were BEFORE: tell each option
    that now has another value in a buffer, as it is told of any change, so
    that what was set up by the old value is set up again by the new."""
    touched: dict[str, set[str]] = {}  # mode name -> the options whose entry differs
    for mode in before.keys() | after.keys():
        old, new = before.get(mode, {}), after.get(mode, {})
        names = {name for name in old.keys() | new.keys() if old.get(name) != new.get(name)}
        if names:
            touched[mode] = names
    for buffer in editor.buffers:
        mode = buffer.mode
        names: set[str] = set()
        for cls in type(mode).__mro__ if mode is not None else ():
            mode_name = vars(cls).get("name")
            if isinstance(mode_name, str):
                names |= touched.get(mode_name, set())
        for name in sorted(names):
            option = options_module.options.get(name)
            if option is not None:
                option.on_change.run(buffer.options.get(name), buffer, buffer=buffer)
        if names:
            buffer.invalidate(0, len(buffer))


def _changed(editor: Editor, name: str) -> None:
    option = options_module.options.get(name)
    if option is not None:
        found, value = editor.option_store.get(name)
        option.on_change.run(value if found else option.default, None, buffer=None)


def _saved(buffer: Buffer) -> None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    if editor is None or buffer.file is None:
        return
    try:
        same = buffer.file.resolve() == settings_file().resolve()
    except OSError:
        return
    if same:
        load(editor, say_later=True)  # the settings themselves were edited: they apply at once


after_save.add(_saved)
