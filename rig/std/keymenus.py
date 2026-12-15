"""Standard commands and menus: the key menus (doc/KEYMENUS.md).

The menus here are a start and not a catalogue.  The user's settings file and
`init.py` add to them, take from them and replace them.
"""

from __future__ import annotations

from typing import Annotated, Any

from rig import macros
from rig import options as options_module
from rig.commands import Ask, command
from rig.editor import ed
from rig.errors import RigError
from rig.keymenu import KeyMenus

MAIN = "main"

# name -> (title, whether it stays open after a key, {heading: [item, ...]}).
# An item is (key, command, label), or a dictionary as `KeyMenus.define` takes.
MENUS: dict[str, tuple[str, bool, dict[str, list[Any]]]] = {
    MAIN: (
        "Main",
        False,
        {
            "Menus": [
                {"key": "f", "menu": "files"},
                {"key": "b", "menu": "buffers"},
                {"key": "w", "menu": "windows"},
                {"key": "p", "menu": "projects"},
                {"key": "s", "menu": "search"},
                {"key": "g", "menu": "git"},
                {"key": "a", "menu": "agents"},
                {"key": "c", "menu": "code"},
                {"key": "t", "menu": "toggle"},
                {"key": "h", "menu": "help"},
                ("m", "keymenu.mode", "mode"),
            ],
            "Run": [
                ("x", "execute_command", "command"),
                (":", "eval_expression", "evaluate"),
                ("!", "shell_command", "shell command"),
                (";", "terminal.toggle", "terminal"),
                ("z", "repeat", "repeat"),
            ],
            "File/Buffer": [
                ("<space>", "files.find", "find file"),
                (",", "buffers.switch", "buffers"),
                (".", "symbol.search", "symbols"),
            ],
            "Visual": [
                ("T", "theme.select", "themes"),
                {"key": "+", "command": "view.scale_up", "label": "larger", "stay": True},
                {"key": "-", "command": "view.scale_down", "label": "smaller", "stay": True},
                {"key": "=", "command": "view.scale_reset", "label": "usual size", "stay": True},
            ],
        },
    ),
    "files": (
        "Files",
        False,
        {
            "Open": [
                ("f", "files.find", "find"),
                ("n", "files.new_file", "new file"),
                ("d", "files.new_folder", "new folder"),
                ("r", "files.revert", "revert"),
            ],
            "Save": [
                ("s", "files.save", "save"),
                ("w", "files.save_as", "save as"),
            ],
            "File": [
                ("R", "files.rename", "rename"),
                ("D", "files.delete", "delete"),
                ("y", "files.copy_path", "copy path"),
                ("b", "files.restore_backup", "restore backup"),
            ],
            "Configuration": [
                ("i", "init.open", "init.py"),
                (",", "settings.open", "settings"),
                ("S", "settings.open_file", "settings.toml"),
            ],
        },
    ),
    "buffers": (
        "Buffers",
        False,
        {
            "Navigate": [
                ("b", "buffers.switch", "list"),
                {"key": "]", "command": "tabs.next", "label": "next tab", "stay": True},
                {"key": "[", "command": "tabs.previous", "label": "previous tab", "stay": True},
            ],
            "Open": [
                ("m", "show_messages", "messages"),
            ],
            "Edit": [
                ("s", "files.save", "save"),
                ("r", "files.revert", "revert"),
                ("p", "tabs.toggle_pin", "pin or unpin tab"),
            ],
            "Discard": [
                ("k", "buffers.kill", "kill"),
                ("c", "tabs.close", "close tab"),
                ("o", "tabs.close_others", "close other tabs"),
                ("<", "tabs.close_left", "close tabs to the left"),
                (">", "tabs.close_right", "close tabs to the right"),
                ("a", "tabs.close_all", "close all tabs"),
            ],
        },
    ),
    "windows": (
        "Windows",
        True,
        {
            "Split": [
                ("-", "split_window_below", "below"),
                ("|", "split_window_right", "right"),
            ],
            "Delete": [
                ("k", "delete_window", "delete"),
                {"key": "K", "command": "delete_other_windows", "label": "delete all others",
                 "stay": False},
            ],
            "Focus": [
                ("o", "other_view", "other"),
            ],
            "Panels": [
                ("p", "panel.toggle", "bottom panel"),
                {"key": ";", "command": "terminal.toggle", "label": "terminal", "stay": False},
            ],
            "Sidebars": [
                ("1", "view.toggle_project_sidebar", "project"),
                ("2", "view.toggle_details_sidebar", "details"),
                ("3", "view.toggle_options_sidebar", "options"),
            ],
        },
    ),
    "projects": (
        "Projects",
        False,
        {
            "Switch": [
                ("p", "project.switch", "switch"),
                {"key": "]", "command": "project.next", "label": "next", "stay": True},
                {"key": "[", "command": "project.previous", "label": "previous", "stay": True},
            ],
            "Manage": [
                ("a", "project.add", "add"),
                ("r", "project.rename", "rename"),
                ("x", "project.remove", "remove"),
            ],
            "In it": [
                ("f", "view.focus_files", "file tree"),
                ("s", "project_search", "search"),
                ("b", "build.run", "build"),
            ],
        },
    ),
    "search": (
        "Search",
        False,
        {
            "Buffer": [
                ("s", "search_forward", "forward"),
                ("r", "search_backward", "backward"),
                ("w", "search.word", "word at cursor"),
                ("i", "symbol.search", "symbols"),
            ],
            "Replace": [
                ("%", "replace", "replace"),
                ("R", "replace_all", "replace all"),
            ],
            "Project": [
                ("p", "project_search", "search"),
                {"key": "n", "command": "next_result", "label": "next result", "stay": True},
                {"key": "N", "command": "previous_result", "label": "previous result",
                 "stay": True},
            ],
            "Everything": [
                ("/", "apropos.search", "search everything"),
            ],
        },
    ),
    # The keys are those of the prefix `C-c i` (doc/SUPERVISION.md 12).
    "agents": (
        "Agents",
        False,
        {
            "Waiting": [
                ("a", "agent.next_waiting", "next waiting"),
                ("y", "agent.answer", "answer"),
            ],
            "Sessions": [
                ("l", "agent.list", "list"),
                ("n", "agent.new", "new"),
                ("s", "agent.show", "show"),
            ],
            "Changes": [
                ("v", "agent.review", "review"),
            ],
        },
    ),
    "git": (
        "Git",
        False,
        {
            "Stage": [
                ("s", "git.stage", "stage"),
                ("u", "git.unstage", "unstage"),
                ("S", "git.stage_all", "stage all"),
                ("U", "git.unstage_all", "unstage all"),
                ("h", "git.stage_hunk", "stage hunk"),
            ],
            "Commit": [
                ("c", "git.commit", "commit"),
                ("z", "git.stash", "stash"),
                ("Z", "git.stash_pop", "stash pop"),
            ],
            "Look": [
                ("g", "view.focus_git", "status"),
                ("d", "git.diff", "diff"),
                ("l", "git.log", "log"),
                ("L", "git.log_file", "log of file"),
                ("B", "git.blame", "blame"),
                {"key": "n", "command": "diff.next_change", "label": "next change", "stay": True},
                {"key": "p", "command": "diff.previous_change", "label": "previous change",
                 "stay": True},
            ],
            "Branch": [
                ("b", "git.switch_branch", "switch"),
                ("N", "git.create_branch", "create"),
            ],
            "Remote": [
                ("f", "git.fetch", "fetch"),
                ("F", "git.pull", "pull"),
                ("P", "git.push", "push"),
                ("r", "view.focus_pulls", "pull requests"),
            ],
        },
    ),
    "code": (
        "Code",
        False,
        {
            "Go to": [
                ("d", "lsp.definition", "definition"),
                ("D", "lsp.declaration", "declaration"),
                ("i", "lsp.implementation", "implementation"),
                ("t", "lsp.type_definition", "type definition"),
                ("r", "lsp.references", "references"),
            ],
            "Ask": [
                ("h", "lsp.hover", "hover"),
                ("s", "lsp.signature", "signature"),
            ],
            "Change": [
                ("R", "lsp.rename", "rename"),
                ("a", "lsp.code_action", "code action"),
                ("f", "lsp.format", "format"),
                ("/", "toggle_comment", "comment"),
            ],
            "Diagnostics": [
                ("l", "lsp.diagnostics", "list"),
                {"key": "n", "command": "lsp.next_diagnostic", "label": "next", "stay": True},
                {"key": "p", "command": "lsp.previous_diagnostic", "label": "previous",
                 "stay": True},
            ],
            "Debug": [
                ("g", "debug.start", "start"),
                ("b", "debug.toggle_breakpoint", "breakpoint"),
            ],
        },
    ),
    "toggle": (
        "Toggle",
        True,
        {
            "Text": [
                {"key": "w", "command": "option.toggle", "args": ("wrap",), "label": "wrap",
                 "option": "wrap"},
                {"key": "p", "command": "option.toggle", "args": ("auto_pair",),
                 "label": "pair brackets", "option": "auto_pair"},
                {"key": "i", "command": "option.toggle", "args": ("auto_indent",),
                 "label": "indent", "option": "auto_indent"},
                {"key": "c", "command": "option.toggle", "args": ("spell_check",),
                 "label": "spelling", "option": "spell_check"},
                {"key": "g", "command": "option.toggle", "args": ("git_gutter",),
                 "label": "git gutter", "option": "git_gutter"},
            ],
            "Window": [
                {"key": "t", "command": "view.toggle_tabs", "label": "tabs", "option": "tabs"},
                {"key": "m", "command": "view.toggle_modeline", "label": "modelines",
                 "option": "modeline"},
                {"key": "s", "command": "view.toggle_sticky_scroll", "label": "sticky scroll",
                 "option": "sticky_scroll"},
                ("v", "preview.toggle", "preview"),
            ],
            "Interface": [
                ("M", "view.toggle_meta_bar", "meta bar"),
                ("S", "view.toggle_status_bar", "status bar"),
                ("1", "view.toggle_project_sidebar", "project sidebar"),
                ("2", "view.toggle_details_sidebar", "details sidebar"),
                ("3", "view.toggle_options_sidebar", "options sidebar"),
                ("b", "view.toggle_bottom_panel", "bottom panel"),
                ("z", "view.toggle_workbench", "only the text"),
            ],
        },
    ),
    "help": (
        "Help",
        False,
        {
            "Describe": [
                ("k", "describe_key", "key"),
                ("x", "describe_command", "command"),
                ("v", "describe_option", "option"),
            ],
            "Find": [
                ("a", "apropos", "commands"),
                ("s", "find_source", "source"),
                ("m", "keymenu.open", "key menus"),
            ],
            "Look": [
                ("e", "show_messages", "messages"),
                ("t", "show_traceback", "traceback"),
            ],
        },
    ),
    # A mode's own menu is called by the mode's name: `keymenu.mode` opens it.
    "python-mode": (
        "Python",
        False,
        {
            "Evaluate": [
                ("d", "eval_definition", "definition"),
                ("e", "eval_last_expression", "last expression"),
                ("r", "eval_selection", "selection"),
                ("b", "eval_buffer", "buffer"),
                ("i", "repl", "repl"),
            ],
            "Debug": [
                ("g", "debug.start", "start"),
                ("t", "debug.start_test", "test"),
                ("B", "debug.toggle_breakpoint", "breakpoint"),
            ],
            "Navigate": [
                ("s", "symbol.search", "symbols"),
                (".", "lsp.definition", "definition"),
            ],
        },
    ),
}  # fmt: skip


def install(menus: object) -> None:
    """Define the standard key menus in an editor's registry."""
    assert isinstance(menus, KeyMenus)
    for name, (title, stay, columns) in MENUS.items():
        menus.define(name, title, stay=stay, columns=columns, owner=__name__)


def _names() -> list[str]:
    return ed.key_menus.names()


def _open(name: str) -> None:
    if macros.replaying():
        # A macro holds the commands that the keys of a menu ran, and not
        # the menu: opened by a replay, it would be left open at the end.
        return
    ed.key_menus.open(ed.frame, name)


@command(name="keymenu.open")
def open_menu(
    name: Annotated[str, Ask.choice("Key menu: ", _names, history="key-menus")],
) -> None:
    """Open a key menu: its keys run its commands until it closes."""
    _open(name)


@command(name="keymenu.main", prefix=True)
def open_main() -> None:
    """Open the main key menu.  A count typed first goes to the command that
    a key of the menu runs."""
    _open(MAIN)


@command(name="keymenu.mode", prefix=True)
def open_for_mode() -> None:
    """Open the key menu of the buffer's mode: the one called by the mode's
    name, such as python-mode; or that of the nearest mode it is made from."""
    mode = ed.buffer.mode
    for cls in type(mode).__mro__ if mode is not None else ():
        name = vars(cls).get("name")
        if isinstance(name, str) and name and ed.key_menus.resolved(f"{name}-mode") is not None:
            _open(f"{name}-mode")
            return
    called = getattr(mode, "name", "") or "this"
    raise RigError(f"No key menu for {called} mode: define one called {called}-mode")


@command(name="keymenu.close")
def close_menu() -> None:
    """Close the key menu that is open."""
    ed.key_menus.close(ed.frame)


def _switches() -> list[str]:
    return sorted(name for name, option in options_module.options.items() if option.type is bool)


@command(name="option.toggle")
def toggle_option(
    name: Annotated[str, Ask.choice("Toggle option: ", _switches, history="options")],
) -> None:
    """Turn an option that is on or off the other way, for everything."""
    name = options_module.resolve(name)
    option = options_module.options.get(name)
    if option is None or option.type is not bool:
        raise RigError(f"{name} is not an option that is on or off")
    value = not ed.options.get(name)
    setattr(ed.options, name, value)
    ed.message(f"{name} is {'on' if value else 'off'}")
