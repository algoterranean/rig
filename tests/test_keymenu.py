"""Key menus (doc/KEYMENUS.md): menus of keys, their settings, and what a frontend is told."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import rig.std  # noqa: F401 - the standard commands, for the check of the standard menus
from rig.commands import commands
from rig.frontends import keymenu as rows_module
from rig.keymenu import Item, KeyMenu, KeyMenus, Open, parse_settings
from rig.std.keymenus import MENUS, install
from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

# -- a menu ----------------------------------------------------------------------


def keys_of(menu: KeyMenu) -> dict[str, list[str]]:
    return {h: [" ".join(i.keys) for i in items] for h, items in menu.columns.items()}


def test_an_item_is_a_key_under_a_heading_with_a_command_or_a_menu() -> None:
    menu = KeyMenu("files")
    assert menu.title == "Files"
    first = menu.add("Open", "f", "files.find")
    assert first == Item(("f",), "find", command="files.find")  # called by the command's name
    menu.add("Open", "g o", "goto_line", "line", stay=True, args=[3])
    menu.add("Menus", "b", menu="buffers")
    assert keys_of(menu) == {"Open": ["f", "g o"], "Menus": ["b"]}
    assert menu.lookup(["f"]) is first
    assert menu.lookup(["g"]) is True  # the start of a longer one
    assert menu.lookup(["x"]) is False
    found = menu.lookup(["g", "o"])
    assert isinstance(found, Item) and found.stay is True and found.args == (3,)
    found = menu.lookup(["b"])
    assert isinstance(found, Item) and found.menu == "buffers" and found.label == "buffers"


def test_an_item_takes_the_place_of_what_its_keys_would_reach() -> None:
    menu = KeyMenu("m")
    menu.add("A", "a", "one")
    menu.add("A", "b", "two")
    menu.add("A", "c", "three")
    menu.add("A", "b", "four")  # the same key, the same heading: where the old one was
    assert [i.command for i in menu.columns["A"]] == ["one", "four", "three"]
    menu.add("B", "a", "five")  # another heading: it moves there
    assert keys_of(menu) == {"A": ["b", "c"], "B": ["a"]}
    menu.add("B", "c x", "six")  # `c` would never be reached again
    assert keys_of(menu) == {"A": ["b"], "B": ["a", "c x"]}
    menu.add("A", "c", "seven")  # and nor would `c x`
    assert keys_of(menu) == {"A": ["b", "c"], "B": ["a"]}
    menu.remove("a")
    assert keys_of(menu) == {"A": ["b", "c"]}  # a heading with nothing under it goes


def test_what_an_item_cannot_be() -> None:
    menu = KeyMenu("m")
    with pytest.raises(ValueError, match="command or a menu"):
        menu.add("A", "a")
    with pytest.raises(ValueError, match="command or a menu"):
        menu.add("A", "a", "one", menu="two")
    with pytest.raises(ValueError, match="always closes"):
        menu.add("A", "C-g", "one")
    with pytest.raises(ValueError, match="not a key"):
        menu.add("A", "nonsense", "one")
    assert keys_of(menu) == {}


# -- the settings file -------------------------------------------------------------


def test_the_menus_table_of_a_settings_file() -> None:
    edits, skipped = parse_settings(
        {
            "main": {
                "title": "Mine",
                "stay": True,
                "remove": ["x", "g o"],
                "columns": {
                    "Files": {
                        "s": "files.save",
                        "w": {"command": "files.save_as", "label": "save as", "stay": False},
                        "b": {"menu": "buffers"},
                        "n": {"command": "goto_line", "args": [3], "option": "wrap"},
                    }
                },
            }
        }
    )
    assert skipped == []
    edit = edits["main"]
    assert (edit.title, edit.stay, edit.replace) == ("Mine", True, False)
    assert edit.remove == [("x",), ("g", "o")]
    assert edit.items == [
        ("Files", "s", "files.save", None, None, None, (), None),
        ("Files", "w", "files.save_as", "save as", None, False, (), None),
        ("Files", "b", None, None, "buffers", None, (), None),
        ("Files", "n", "goto_line", None, None, None, (3,), "wrap"),
    ]


def test_what_is_wrong_in_a_menus_table_is_skipped_and_said() -> None:
    edits, skipped = parse_settings(
        {
            "main": {
                "title": 3,
                "colour": "red",
                "remove": ["not a key at all", "x"],
                "columns": {
                    "A": {
                        "a": 1,
                        "b": {"command": "one", "menu": "two"},
                        "c": {"command": "one", "color": "red"},
                        "d": {"command": "one", "stay": "yes"},
                        "C-g": "one",
                        "ok": {"command": "one"},
                        "e": "one",
                    },
                    "B": "no",
                },
            },
            "other": 4,
        }
    )
    assert skipped == [
        "menus.main.title",
        "menus.main.colour",
        "menus.main.remove ('not a key at all' is not a key)",
        "menus.main.columns.A.a (neither a command's name nor a table)",
        "menus.main.columns.A.b (an item has a command or a menu, and not both)",
        "menus.main.columns.A.c (it has color, which an item does not have)",
        "menus.main.columns.A.d (stay is neither true nor false)",
        "menus.main.columns.A.C-g (C-g always closes a key menu: an item cannot have it)",
        "menus.main.columns.A.ok (not a key: 'ok')",
        "menus.main.columns.B (not a table)",
        "menus.other (not a table)",
    ]
    assert edits["main"].remove == [("x",)]
    assert [item[1] for item in edits["main"].items] == ["e"]  # what is right is kept
    assert parse_settings("no") == ({}, ["menus (not a table)"])


def test_the_settings_are_laid_over_the_menus_that_code_defined() -> None:
    menus = KeyMenus()
    menus.define("main", "Main", columns={"A": [("a", "one"), ("b", "two", "second")]})
    assert menus.names() == ["main"]
    skipped = menus.apply_settings(
        {
            "main": {"title": "Mine", "remove": ["a"], "columns": {"C": {"c": "three"}}},
            "new": {"stay": True, "columns": {"N": {"n": "four"}}},
        }
    )
    assert skipped == []
    assert menus.names() == ["main", "new"]
    main = menus.resolved("main")
    assert main is not None and main.title == "Mine"
    assert keys_of(main) == {"A": ["b"], "C": ["c"]}
    new = menus.resolved("new")
    assert new is not None and new.stay and new.title == "New" and keys_of(new) == {"N": ["n"]}
    # What code defined is as it was: the file is read again and again.
    assert keys_of(menus.menu("main")) == {"A": ["a", "b"]}
    menus.apply_settings({"main": {"replace": True, "columns": {"Z": {"z": "five"}}}})
    main = menus.resolved("main")
    assert main is not None and main.title == "Main" and keys_of(main) == {"Z": ["z"]}
    assert menus.names() == ["main"]
    menus.apply_settings(None)
    main = menus.resolved("main")
    assert main is not None and keys_of(main) == {"A": ["a", "b"]}
    # What `resolved` gives is a copy.
    main.add("A", "q", "six")
    assert keys_of(menus.menu("main")) == {"A": ["a", "b"]}


def test_the_standard_menus_name_commands_and_menus_that_exist() -> None:
    menus = KeyMenus()
    install(menus)
    assert "main" in menus.names()
    for name, (_title, _stay, columns) in MENUS.items():
        menu = menus.resolved(name)
        assert menu is not None
        # No key is there twice: one would have taken the place of the other.
        assert sum(1 for _ in menu.items()) == sum(len(items) for items in columns.values()), name
        for item in menu.items():
            if item.menu is not None:
                assert item.menu in MENUS, (name, item)
            else:
                assert item.command in commands, (name, item)


def test_the_main_menu_has_the_agents_at_a() -> None:
    menus = KeyMenus()
    install(menus)
    main = menus.resolved("main")
    assert main is not None
    opens = {item.keys: item.menu for item in main.items() if item.menu is not None}
    assert opens[("a",)] == "agents"
    assert ("i",) not in opens


# -- as rows of text ---------------------------------------------------------------


def text(rows: list[list[tuple[str, str]]]) -> list[str]:
    return ["".join(piece for piece, _ in row).rstrip() for row in rows]


MENU: dict[str, Any] = {
    "name": "git",
    "title": "Git",
    "back": ["Main"],
    "pending": [],
    "columns": [
        {
            "heading": "Stage",
            "items": [
                {"keys": ["s"], "label": "stage", "kind": "command", "stay": False,
                 "enabled": True},
                {"keys": ["g", "o"], "label": "other", "kind": "menu", "stay": False,
                 "enabled": True},
            ],
        },
        {
            "heading": "Toggle",
            "items": [
                {"keys": ["w"], "label": "wrap", "kind": "command", "stay": True,
                 "enabled": True, "value": "on"},
                {"keys": ["x"], "label": "gone", "kind": "command", "stay": True,
                 "enabled": False},
            ],
        },
    ],
}  # fmt: skip


def test_a_menu_as_rows_of_text() -> None:
    rows = rows_module.rows(MENU, 60, 10)
    assert text(rows) == [
        " Main › Git",
        " Stage          Toggle",
        " s    stage     w  wrap [on]",
        " g o  other ›   x  gone",
    ]
    roles = {piece: role for row in rows for piece, role in row if role}
    assert roles["Main › Git"] == "title" and roles["Stage"] == "heading"
    assert roles["s  "] == "key" and roles["stage"] == "label" and roles["[on]"] == "value"
    assert roles["gone"] == "off" and roles["x"] == "off"  # an item that cannot run
    # Keys typed of a longer sequence are beside the title.
    assert text(rows_module.rows({**MENU, "pending": ["g"]}, 60, 10))[0] == " Main › Git   g-"


def test_columns_that_do_not_fit_go_below_and_rows_that_do_not_fit_are_cut() -> None:
    assert text(rows_module.rows(MENU, 24, 10)) == [
        " Main › Git",
        " Stage",
        " s    stage",
        " g o  other ›",
        " Toggle",
        " w  wrap [on]",
        " x  gone",
    ]
    assert text(rows_module.rows(MENU, 24, 3)) == [" Main › Git", " Stage", " …"]
    assert rows_module.rows(MENU, 24, 0) == []


# -- in an engine ------------------------------------------------------------------


@pytest.fixture(scope="module")
def engine() -> Iterator[Path]:
    with running_engine() as path:
        yield path


@pytest.fixture
def ui(engine: Path, tmp_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine, rows=20, cols=90) as ui:
        ui.eval(f"_f = ed.frames[{ui.frame_id}]")
        ui.open(tmp_path / "text")  # a buffer of this test's own, with nothing in it
        ui.eval("ed.options.key_menu_foreign_keys = 'warn'; ed.options.key_menu_timeout = 0.0")
        yield ui
        ui.eval("ed.key_menus.close(_f)")


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


def shown(ui: HeadlessUI) -> dict[str, Any] | None:
    """The menu as the frontend was last told of it."""
    ui.idle()
    with ui.lock:
        return ui.model.keymenu


def labels(menu: dict[str, Any] | None) -> dict[str, list[str]]:
    assert menu is not None
    return {
        column["heading"]: [f"{' '.join(i['keys'])} {i['label']}" for i in column["items"]]
        for column in menu["columns"]
    }


def test_a_key_opens_the_main_menu_and_its_keys_open_others(ui: HeadlessUI) -> None:
    assert shown(ui) is None
    ui.keys("C-;")
    menu = shown(ui)
    assert menu is not None and (menu["name"], menu["title"], menu["back"]) == ("main", "Main", [])
    assert "f files" in labels(menu)["Menus"]
    files = next(i for i in menu["columns"][0]["items"] if i["keys"] == ["f"])
    assert files == {"keys": ["f"], "label": "files", "kind": "menu", "stay": False,
                     "enabled": True}  # fmt: skip
    ui.keys("f")
    menu = shown(ui)
    assert menu is not None and (menu["name"], menu["back"]) == ("files", ["Main"])
    ui.keys("<backspace>")  # back to where it was opened from
    menu = shown(ui)
    assert menu is not None and (menu["name"], menu["back"]) == ("main", [])
    ui.keys("q")
    assert shown(ui) is None
    for close in ("C-g", "<escape>"):
        ui.keys("C-c", "<space>")  # the binding that a terminal can send
        assert shown(ui) is not None
        ui.keys(close)
        assert shown(ui) is None


def test_a_key_runs_its_command_and_the_menu_closes_unless_it_stays(ui: HeadlessUI) -> None:
    ui.type("abcdef")
    ui.eval(
        "ed.key_menus.define('t', 'Test', columns={'Move': ["
        "('a', 'start_of_line'), {'key': 'f', 'command': 'forward_char', 'stay': True},"
        "{'key': 'g o', 'command': 'end_of_line'}]})"
    )
    ui.call("keymenu.open", "t")
    assert labels(shown(ui)) == {"Move": ["a start of line", "f forward char", "g o end of line"]}
    ui.keys("a")
    assert shown(ui) is None and ui.cursors() == [(1, 0)]
    ui.call("keymenu.open", "t")
    ui.keys("f", "f")
    assert ui.cursors() == [(1, 2)]
    assert shown(ui) is not None  # that item stays
    ui.keys("g")  # the start of a longer one: said with the menu
    menu = shown(ui)
    assert menu is not None and menu["pending"] == ["g"]
    ui.keys("o")
    assert shown(ui) is None and ui.cursors() == [(1, 6)]


def test_a_key_that_the_menu_does_not_have(ui: HeadlessUI) -> None:
    ui.keys("C-;")
    ui.keys("Z")
    assert shown(ui) is not None and "Z is not in this menu" in ui.message
    assert ui.lines_of(ui.view) == [""]
    ui.eval("ed.options.key_menu_foreign_keys = 'run'")
    ui.keys("Z")  # the menu closes, and the key does what it does elsewhere
    assert shown(ui) is None and ui.lines_of(ui.view) == ["Z"]


def test_a_count_goes_to_the_command_that_a_key_runs(ui: HeadlessUI) -> None:
    ui.type("abcdefgh")
    ui.keys("C-a")
    ui.eval(
        "ed.key_menus.define('t', columns={'M': [('f', 'forward_char')]});"
        "ed.key_menus.menu('main').add('Mine', 'F', menu='t')"
    )
    ui.keys("C-u", "3", "C-;", "F", "f")
    assert shown(ui) is None and ui.cursors() == [(1, 3)]
    ui.keys("5")  # and the count is over: a digit is text again
    assert ui.lines_of(ui.view) == ["abc5defgh"]
    ui.eval("ed.key_menus.menu('main').remove('F')")
    ui.keys("C-;")
    assert "Mine" not in labels(shown(ui))


def test_a_menu_that_is_dismissed_takes_the_count_with_it(ui: HeadlessUI) -> None:
    ui.type("abcdefghijklmnopqrstuvwxyz")
    for dismissal in ("q", "C-g", "<escape>"):
        ui.keys("C-a", "C-u", "3", "C-;", dismissal)
        assert shown(ui) is None
        ui.keys("C-f")  # one character, and not three
        assert ui.cursors() == [(1, 1)], dismissal
        ui.keys("5")  # and a digit is text again
        ui.keys("<backspace>")
        assert ui.lines_of(ui.view) == ["abcdefghijklmnopqrstuvwxyz"], dismissal
    # A menu that closes for want of a key is dismissed in the same way.
    ui.eval("ed.options.key_menu_timeout = 0.05")
    ui.keys("C-a", "C-u", "3", "C-;")
    deadline = time.monotonic() + 5
    while shown(ui) is not None:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    ui.keys("C-f")
    assert ui.cursors() == [(1, 1)]


def test_text_from_an_input_method_is_the_menus_as_a_key_is(ui: HeadlessUI) -> None:
    ui.type("abcdef")
    ui.keys("C-a")
    ui.eval(
        "ed.key_menus.define('t', stay=True, columns={'M': [('f', 'forward_char'),"
        "('<space>', 'end_of_line')]})"
    )
    ui.call("keymenu.open", "t")
    ui.client.notify("input.text", "f")  # one character is that key
    ui.idle()
    assert ui.cursors() == [(1, 1)] and ui.lines_of(ui.view) == ["abcdef"]
    ui.client.notify("input.text", "日本")  # more than one is no key of a menu
    ui.idle()
    assert "日本 is not in this menu" in ui.message
    assert shown(ui) is not None and ui.lines_of(ui.view) == ["abcdef"]
    ui.client.notify("input.text", " ")
    ui.idle()
    assert ui.cursors() == [(1, 6)]
    ui.eval("ed.options.key_menu_foreign_keys = 'run'")
    ui.client.notify("input.text", "日本")  # the menu closes, and the text is typed
    ui.idle()
    assert shown(ui) is None and ui.lines_of(ui.view) == ["abcdef日本"]


def test_a_menu_that_stays_is_put_away_while_a_command_waits_for_one_key(ui: HeadlessUI) -> None:
    ui.eval("ed.key_menus.define('t', stay=True, columns={'M': [('r', 'register.copy')]})")
    ui.type("abc")
    ui.keys("C-x", "h")
    ui.call("keymenu.open", "t")
    ui.keys("r")  # the command asks which register, with no prompt
    assert value(ui, "len(_f.key_waiters)") == 1
    assert shown(ui) is None  # a click on an item would have answered the question
    ui.keys("r")  # the answer, and not the menu's key again
    assert value(ui, "len(_f.key_waiters)") == 0
    menu = shown(ui)
    assert menu is not None and menu["name"] == "t"
    assert "Copied to register r" in ui.message


def test_a_menu_that_stays_is_put_away_while_a_prompt_has_the_keys(ui: HeadlessUI) -> None:
    ui.eval("ed.key_menus.define('t', stay=True, columns={'M': [('x', 'execute_command')]})")
    ui.call("keymenu.open", "t")
    ui.keys("x")
    assert ui.prompt is not None and shown(ui) is None
    ui.type("x")  # typed into the prompt, and not a key of the menu
    assert ui.prompt is not None
    ui.keys("C-g")
    assert ui.prompt is None
    menu = shown(ui)
    assert menu is not None and menu["name"] == "t"


def test_a_menu_opens_from_a_prompt_and_has_its_keys(ui: HeadlessUI) -> None:
    ui.keys("M-x")
    ui.type("wr")
    ui.keys("C-;")  # C-; works wherever the keyboard is
    menu = shown(ui)
    assert menu is not None and menu["name"] == "main"
    ui.keys("t")  # a key of the menu, and not typed into the prompt
    menu = shown(ui)
    assert menu is not None and menu["name"] == "toggle" and menu["back"] == ["Main"]
    ui.keys("<backspace>")  # back to the first menu, which still has the keys
    menu = shown(ui)
    assert menu is not None and menu["name"] == "main"
    ui.keys("C-g")  # the menu closes; the prompt is as it was
    assert shown(ui) is None
    assert ui.prompt is not None and ui.prompt.endswith("wr")
    ui.keys("C-g")
    assert ui.prompt is None


def test_the_value_of_an_option_is_beside_its_item(ui: HeadlessUI) -> None:
    ui.eval("ed.options.wrap = True")
    ui.keys("C-;", "t")
    menu = shown(ui)
    assert menu is not None and menu["name"] == "toggle"
    wrap = next(i for c in menu["columns"] for i in c["items"] if i["label"] == "wrap")
    assert wrap["value"] == "on" and wrap["stay"] is True
    ui.keys("w")
    menu = shown(ui)
    assert menu is not None
    wrap = next(i for c in menu["columns"] for i in c["items"] if i["label"] == "wrap")
    assert wrap["value"] == "off" and value(ui, "ed.options.wrap") is False
    ui.keys("w")
    assert value(ui, "ed.options.wrap") is True


def test_an_item_whose_command_or_menu_is_not_there(ui: HeadlessUI) -> None:
    ui.eval(
        "ed.key_menus.define('t', columns={'M': [('a', 'no.such_command'),"
        "{'key': 'b', 'menu': 'nowhere'}]})"
    )
    ui.call("keymenu.open", "t")
    menu = shown(ui)
    assert menu is not None
    assert [i["enabled"] for i in menu["columns"][0]["items"]] == [False, False]
    ui.keys("a")
    assert "a runs no.such_command, which is not defined" in ui.message
    ui.keys("b")
    assert "b opens nowhere, which is not defined" in ui.message
    assert shown(ui) is not None
    ui.keys("q")
    ui.call("keymenu.open", "nowhere")
    assert "There is no key menu called nowhere" in ui.message and shown(ui) is None


def test_the_menu_of_the_buffers_mode(ui: HeadlessUI, tmp_path: Path) -> None:
    ui.call("keymenu.mode")
    assert "No key menu for fundamental mode" in ui.message and shown(ui) is None
    file = tmp_path / "a.py"
    file.write_text("x = 1\n")
    ui.open(file)
    ui.keys("C-;", "m")  # the main menu's key for it
    menu = shown(ui)
    assert menu is not None and (menu["name"], menu["title"]) == ("python-mode", "Python")
    ui.keys("q")
    ui.keys("C-c", "<return>")
    menu = shown(ui)
    assert menu is not None and menu["name"] == "python-mode"


def test_a_macro_holds_the_commands_and_not_the_menu(ui: HeadlessUI) -> None:
    ui.type("abcdefgh")
    ui.keys("C-a")
    ui.eval("ed.key_menus.define('t', columns={'M': [('f', 'forward_char')]})")
    ui.eval("ed.key_menus.menu('main').add('Mine', 'F', menu='t')")
    ui.keys("<f3>", "C-;", "F", "f", "<f4>")
    assert ui.cursors() == [(1, 1)] and shown(ui) is None
    ui.keys("<f4>")
    assert ui.cursors() == [(1, 2)]
    assert shown(ui) is None  # the replay did not open it
    ui.eval("ed.key_menus.menu('main').remove('F')")


def test_an_idle_menu_closes_after_a_time_if_the_option_says(ui: HeadlessUI) -> None:
    ui.eval("ed.options.key_menu_timeout = 0.05")
    ui.keys("C-;")
    deadline = time.monotonic() + 5
    while shown(ui) is not None:
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_the_time_of_an_idle_menu_does_not_run_out_under_a_question(ui: HeadlessUI) -> None:
    ui.eval(
        "ed.key_menus.define('t', stay=True, columns={'M': [('x', 'execute_command'),"
        "('r', 'register.copy')]})"
    )
    ui.type("abc")
    ui.keys("C-x", "h")
    # The time is long, and is made to run out by hand: nothing here depends
    # on how quickly one request follows another.
    ui.eval("ed.options.key_menu_timeout = 300.0")
    out = "ed.key_menus._timed_out(_f, _f.key_menu)"
    ui.call("keymenu.open", "t")
    ui.keys("r")  # the command asks for one key, and says so where keys are shown
    ui.eval(out)
    ui.idle()
    with ui.lock:
        assert "Copy to register" in ui.model.keys  # the question is still there
    assert value(ui, "len(_f.key_waiters)") == 1
    assert value(ui, "_f.key_menu.timer is not None")  # and the time has started again
    ui.keys("r")
    assert "Copied to register r" in ui.message
    ui.keys("x")  # and the same under a prompt
    ui.eval(out)
    ui.idle()
    assert ui.prompt is not None and value(ui, "_f.key_menu.timer is not None")
    ui.keys("C-g")
    assert ui.prompt is None and shown(ui) is not None
    ui.eval(out)  # the keys are the menu's again: now it is dismissed
    assert shown(ui) is None and value(ui, "_f.key_menu is None")


def test_a_timer_does_not_go_on_for_a_frame_that_is_gone() -> None:
    loop = asyncio.new_event_loop()
    try:
        options = SimpleNamespace(key_menu_timeout=300.0)
        editor = SimpleNamespace(frames={}, options=options, loop=loop)
        frame: Any = SimpleNamespace(
            id=1,
            editor=editor,
            key_waiters=[object()],  # a command of the frame's still waits for a key
            focus=SimpleNamespace(id=5),
            minibuffers={},
            key_menu=Open("t"),
        )
        menus = KeyMenus()
        editor.frames[1] = frame
        menus._timed_out(frame, frame.key_menu)  # pyright: ignore[reportPrivateUsage]
        assert frame.key_menu.timer is not None  # under a question: the time starts again
        frame.key_menu.timer.cancel()
        del editor.frames[1]  # the frame is deleted, with the question never answered
        menus._timed_out(frame, frame.key_menu)  # pyright: ignore[reportPrivateUsage]
        assert frame.key_menu.timer is None
    finally:
        loop.close()


def test_a_title_can_be_worked_out_each_time(ui: HeadlessUI) -> None:
    ui.eval("ed.key_menus.define('t', lambda: f'Wrap is {ed.options.wrap}')")
    ui.eval("ed.key_menus.menu('t').add('M', 'w', 'option.toggle', args=('wrap',), stay=True)")
    ui.eval("ed.options.wrap = True")
    ui.call("keymenu.open", "t")
    menu = shown(ui)
    assert menu is not None and menu["title"] == "Wrap is True"
    ui.keys("w")
    menu = shown(ui)
    assert menu is not None and menu["title"] == "Wrap is False"
    ui.keys("w")


def test_the_terminal_frontend_draws_the_menu_over_its_last_rows(ui: HeadlessUI) -> None:
    ui.type("text")
    ui.keys(*["<return>"] * 12)
    before = ui.grid()
    assert ui.cursor_position() is not None
    ui.keys("C-;")  # the main menu is taller than what is above it: the cursor is under it
    assert ui.cursor_position() is None
    ui.keys("q")
    ui.keys("C-;", "b")
    grid = ui.grid()
    assert len(grid) == len(before)
    assert grid[-8:] == [
        " Main › Buffers",
        " Navigate          Open          Edit                  Discard",
        " b  list           m  messages   s  save               k  kill",
        " ]  next tab                     r  revert             c  close tab",
        " [  previous tab                 p  pin or unpin tab   o  close other tabs",
        "                                                       <  close tabs to the left",
        "                                                       >  close tabs to the right",
        "                                                       a  close all tabs",
    ]
    assert grid[0] == before[0]  # the text above it is still there
    ui.keys("q")
    assert ui.grid() == before


# -- the settings file and the init file, in an engine --------------------------------


def said(ui: HeadlessUI, text: str) -> None:
    deadline = time.monotonic() + 5
    while text not in ui.message:
        assert time.monotonic() < deadline, f"not said: {text!r}; the message is {ui.message!r}"
        time.sleep(0.02)
        ui.idle()


SETTINGS = """\
[menus.main]
title = "Mine"
remove = ["g"]

[menus.main.columns.Extra]
e = "eval_buffer"
k = { command = "buffers.kill", label = "kill this buffer" }
n = { menu = "notes" }

[menus.notes.columns.Notes]
m = "show_messages"
"""

INIT = """\
from rig import ed

ed.key_menus.menu("main").add("From init", "I", "init.open", "the init file")
ed.key_menus.menu("fresh").add("A", "u", "undo")
ed.key_menus.define("mine", "My menu", columns={"A": [("a", "select_all")]})
"""


def test_the_settings_file_and_the_init_file_change_the_menus(tmp_path: Path) -> None:
    meta, config = tmp_path / "home" / ".rig", tmp_path / "config"
    meta.mkdir(parents=True)
    config.mkdir()
    file = meta / "settings.toml"
    file.write_text(SETTINGS)
    (config / "init.py").write_text(INIT)
    env = {"RIG_META_DIR": str(meta), "RIG_CONFIG_DIR": str(config)}
    with running_engine(env=env) as path, HeadlessUI(path, rows=24, cols=100) as ui:
        assert value(ui, "ed.key_menus.names()")[-3:] == ["search", "toggle", "windows"]
        assert {"mine", "notes", "fresh"} <= set(value(ui, "ed.key_menus.names()"))
        # Evaluating the init file again, unchanged, keeps the menu that `menu` made in it.
        ui.open(config / "init.py")
        ui.keys("C-c", "C-b")
        fresh = "[' '.join(i.keys) for i in ed.key_menus.resolved('fresh').items()]"
        assert "fresh" in value(ui, "ed.key_menus.names()") and value(ui, fresh) == ["u"]
        ui.keys("C-c", "C-b")
        assert "fresh" in value(ui, "ed.key_menus.names()") and value(ui, fresh) == ["u"]
        ui.keys("C-;")
        menu = shown(ui)
        assert menu is not None and menu["title"] == "Mine"
        found = labels(menu)
        assert found["Extra"] == ["e eval buffer", "k kill this buffer", "n notes"]
        assert found["From init"] == ["I the init file"]
        assert "g git" not in found["Menus"] and "f files" in found["Menus"]
        ui.keys("n")
        assert labels(shown(ui)) == {"Notes": ["m show messages"]}
        ui.keys("C-g")
        # The file is saved from a buffer: it is read again, and what it said before is gone.
        ui.open(file)
        ui.keys("C-x", "h", "C-w")
        ui.type('[menus.main.columns.Extra]\nz = "undo"\nbad = "undo"\n')
        ui.keys("C-x", "C-s")
        said(ui, "skipped menus.main.columns.Extra.bad (not a key: 'bad')")
        ui.keys("C-;")
        menu = shown(ui)
        assert menu is not None and menu["title"] == "Main"
        found = labels(menu)
        assert found["Extra"] == ["z undo"] and "g git" in found["Menus"]
        assert "notes" not in value(ui, "ed.key_menus.names()")
        assert found["From init"] == ["I the init file"]  # what code did stands


def test_a_projects_settings_file_may_not_change_the_menus(tmp_path: Path) -> None:
    from rig import project

    root = tmp_path / "p"
    (root / ".rig").mkdir(parents=True)
    (root / ".rig" / "settings.toml").write_text('[menus.main.columns.A]\na = "undo"\n')
    found = project.read(root)
    assert found.menus is None
    assert found.skipped == ["menus (not something a project may set)"]
    assert project.read(root, trusted=True).menus == {"main": {"columns": {"A": {"a": "undo"}}}}
