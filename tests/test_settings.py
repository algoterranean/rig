"""The settings editor's engine (doc/SETTINGS.md): what an option says of
itself, the description a frontend is sent, and the writing of one line of a
settings file."""

from __future__ import annotations

import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from rig import settings
from rig.options import Option, options
from rig.settings import REMOVE, SettingsError, edit
from rig.testing import running_engine
from rig.testing.client import RemoteError
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}


# -- the writer --------------------------------------------------------------------------------

COMMENTED = """\
# Mine.

[options]
theme = "light"   # the bright one
# tabs = true
tab_width = 4

# For Python.
[mode.python.options]
tab_width = 2
"""


def test_a_key_is_replaced_added_and_removed_and_the_rest_is_as_it_was() -> None:
    replaced = edit(COMMENTED, "tab_width", 3)
    assert replaced == COMMENTED.replace("tab_width = 4", "tab_width = 3")
    added = edit(COMMENTED, "wrap", False)
    # After the table's last line that says something; not in the next table.
    assert added == COMMENTED.replace("tab_width = 4\n", "tab_width = 4\nwrap = false\n")
    assert tomllib.loads(added)["mode"]["python"]["options"] == {"tab_width": 2}
    removed = edit(COMMENTED, "tab_width", REMOVE)
    assert removed == COMMENTED.replace("tab_width = 4\n", "")
    assert edit(COMMENTED, "wrap", REMOVE) == COMMENTED  # not there: nothing to do
    assert edit(COMMENTED, "tab_width", 4) == COMMENTED


def test_a_file_without_the_table_is_given_one() -> None:
    assert edit("", "tabs", False) == "[options]\ntabs = false\n"
    assert edit("# only a note", "tabs", False) == "# only a note\n\n[options]\ntabs = false\n"
    later = edit("[mode.python.options]\ntab_width = 2\n", "tabs", True)
    assert later == "[mode.python.options]\ntab_width = 2\n\n[options]\ntabs = true\n"
    assert edit("# a note\n", "tabs", REMOVE) == "# a note\n"
    # A table with nothing in it, and one at the end of a file with no newline.
    assert edit("[options]\n# none yet\n", "tabs", True) == "[options]\ntabs = true\n# none yet\n"
    assert edit("[options]\nwrap = true", "tabs", True) == "[options]\nwrap = true\ntabs = true\n"
    assert (
        edit("[options]\r\nwrap = true\r\n", "tabs", True)
        == "[options]\r\nwrap = true\r\ntabs = true\r\n"
    )


def test_a_value_over_several_lines_is_one_statement() -> None:
    text = (
        "[options]\n"
        "gutter_columns = [\n"
        '  "numbers",  # the first\n'
        '  "[signs]",\n'
        "]\n"
        'note = """\n'
        "[options]\n"
        'tabs = "not this one"\n'
        '"""\n'
        "tabs = true\n"
    )
    changed = edit(text, "tabs", False)
    assert changed == text[: -len("tabs = true\n")] + "tabs = false\n"
    listed = edit(text, "gutter_columns", ["signs"])
    assert tomllib.loads(listed)["options"]["gutter_columns"] == ["signs"]
    assert listed.count("\n") == text.count("\n") - 3  # four lines became one
    assert 'tabs = "not this one"' in edit(text, "gutter_columns", REMOVE)


@pytest.mark.parametrize(
    "value",
    [
        True, False, 0, -12, 3.5, 1e-9, 2.0, "", "plain", 'q"uo\\te', "tab\there\nline", "ünï \x7f \x01",
        [], ["a", "b c"], [1, 2.5, True], {"a": 1, "b c": ["x"]},
    ],
)  # fmt: skip
def test_every_kind_of_value_is_read_back_as_it_was_written(value: Any) -> None:
    text = edit("[options]\nother = 1\n", "k", value)
    read = tomllib.loads(text)["options"]
    assert read == {"other": 1, "k": value} and type(read["k"]) is type(value)
    assert tomllib.loads(edit(text, "k", REMOVE)) == {"options": {"other": 1}}


def test_a_key_that_needs_quotes_is_quoted_and_found_again() -> None:
    text = edit("[options]\n", "my.ext option", 1)
    assert text == '[options]\n"my.ext option" = 1\n'
    assert edit(text, "my.ext option", 2) == '[options]\n"my.ext option" = 2\n'
    assert edit("[options]\n'tabs' = true\n", "tabs", False) == "[options]\ntabs = false\n"


def test_a_file_it_cannot_be_sure_of_is_not_written() -> None:
    with pytest.raises(SettingsError, match="does not parse"):
        edit("[options\ntabs = true\n", "tabs", False)
    for text in (
        "options = { tabs = true }\n",
        "options.tabs = true\n",
        '["options"]\ntabs = true\n',
    ):
        with pytest.raises(SettingsError, match="by hand"):
            edit(text, "wrap", False)
    with pytest.raises(SettingsError, match="finite"):
        edit("", "k", float("nan"))
    with pytest.raises(SettingsError, match="cannot be written"):
        edit("", "k", object())


# -- what an option says of itself ---------------------------------------------------------------


def test_an_option_says_its_choices_limits_and_group() -> None:
    try:
        colour = Option("t_colour", str, "red", "A colour.", choices=("red", "blue"), group="Test")
        assert colour.check("blue") == "blue" and colour.group == "Test"
        with pytest.raises(ValueError, match="must be one of: red, blue"):
            colour.check("green")
        size = Option("t_size", int, 5, "A size.", minimum=1, maximum=9)
        assert size.check(1) == 1 and size.check(9) == 9
        with pytest.raises(ValueError, match="at least 1"):
            size.check(0)
        with pytest.raises(ValueError, match="at most 9"):
            size.check(10)
        assert size.group == "Extensions"  # declared outside the editor, with no group named
        now: list[str] = ["a"]
        moving = Option("t_moving", str, "a", "", choices=lambda: now)
        now.append("b")
        assert moving.allowed() == ["a", "b"] and moving.check("b") == "b"
        assert [settings.kind_of(o) for o in (colour, size, moving)] == [
            "choice",
            "integer",
            "choice",
        ]
    finally:
        for name in ("t_colour", "t_size", "t_moving"):
            options.pop(name, None)
    kinds = {name: settings.kind_of(options[name]) for name in (
        "wrap", "tab_width", "key_hint_delay", "line_numbers", "debug_on_raise", "gutter_columns", "placement",
    )}  # fmt: skip
    assert kinds == {
        "wrap": "boolean", "tab_width": "integer", "key_hint_delay": "number", "line_numbers": "choice",
        "debug_on_raise": "string", "gutter_columns": "list", "placement": "other",
    }  # fmt: skip
    assert all(option.group not in ("Other", "Extensions") for option in options.values()), [
        o.name for o in options.values() if o.group in ("Other", "Extensions")
    ]
    assert settings.title("show_matching_bracket") == "Show Matching Bracket"


# -- the engine ----------------------------------------------------------------------------------


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@contextmanager
def engine(meta: Path) -> Iterator[HeadlessUI]:
    with running_engine(env={"RIG_META_DIR": str(meta)}) as path:
        with HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as ui:
            ui.eval(f"_f = ed.frames[{ui.frame_id}]")
            yield ui


def entry(ui: HeadlessUI, name: str) -> dict[str, Any]:
    ui.idle()
    described = ui.model.settings
    assert described is not None
    return next(e for e in described["settings"] if e["name"] == name)


def test_the_view_is_described_while_it_is_open(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    with engine(meta) as ui:
        ui.idle()
        assert ui.model.settings is None
        ui.keys("s-,")
        ui.idle()
        described = ui.model.settings
        assert described is not None and list(described["scopes"]) == [
            "user"
        ]  # the default project
        assert described["scopes"]["user"]["file"] == str(meta / "settings.toml")
        assert described["groups"][:3] == ["Editor", "Appearance", "Workbench"]
        tab = entry(ui, "tab_width")
        assert tab == {
            "name": "tab_width", "title": "Tab Width", "group": "Editor", "kind": "integer", "default": 8,
            "doc": "Width of a tab stop, in columns.", "project": True, "values": {},
            "minimum": 1, "maximum": 64,
        }  # fmt: skip
        assert {"dark", "light"} <= set(entry(ui, "theme")["choices"])
        assert entry(ui, "placement")["kind"] == "other"
        ui.call("settings.close")
        ui.idle()
        assert ui.model.settings is None


def test_a_value_set_for_user_is_in_the_file_and_in_force(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    with engine(meta) as ui:
        ui.call("settings.open")
        file = meta / "settings.toml"
        before = file.read_text() if file.exists() else ""
        ui.client.call("settings.set", "user", "tab_width", 3)
        assert tomllib.loads(file.read_text())["options"] == {"tab_width": 3}
        assert file.read_text().startswith(before)  # what was there is there still
        assert value(ui, "ed.options.tab_width") == 3
        assert entry(ui, "tab_width")["values"] == {"user": 3}
        ui.client.call("settings.set", "user", "theme", "light")
        assert value(ui, "(ed.options.theme, ed.faces.theme)") == ("light", "light")
        ui.client.call("settings.set", "user", "gutter_columns", [])
        assert value(ui, "ed.options.gutter_columns") == []
        ui.client.call("settings.unset", "user", "tab_width")
        assert value(ui, "ed.options.tab_width") == 8 and entry(ui, "tab_width")["values"] == {}
        assert "tab_width" not in tomllib.loads(file.read_text())["options"]
        # What the engine will not have is said, and nothing is written.
        text = file.read_text()
        for name, bad, why in [
            ("tab_width", 0, "Tab Width must be at least 1"),
            ("tab_width", "wide", "Tab Width must be int"),
            ("theme", "mauve", "Theme has no choice called mauve"),
            ("no_such", 1, "no setting called no_such"),
            ("placement", {"a": 1}, "cannot be set from here"),
        ]:
            with pytest.raises(RemoteError, match=why):
                ui.client.call("settings.set", "user", name, bad)
        with pytest.raises(RemoteError, match="no settings of its own"):
            ui.client.call("settings.set", "project", "tab_width", 2)
        assert file.read_text() == text


def test_what_code_set_over_the_file_is_said(tmp_path: Path) -> None:
    with engine(tmp_path / "meta") as ui:
        ui.call("settings.open")
        ui.client.call("settings.set", "user", "fill_column", 70)
        assert "code" not in entry(ui, "fill_column")
        ui.eval("ed.options.fill_column = 99")  # as init.py does
        ui.eval("ed.update_frames()")
        assert entry(ui, "fill_column")["values"] == {"user": 70}
        assert entry(ui, "fill_column")["code"] == 99


def test_a_value_set_for_a_project_is_that_projects_only(tmp_path: Path) -> None:
    meta, root, other = tmp_path / "meta", tmp_path / "proj", tmp_path / "other"
    for directory in (root, other):
        directory.mkdir()
        (directory / "a.txt").write_text("x\n")
    with engine(meta) as ui:
        ui.call("project.add", str(root))
        ui.open(root / "a.txt")
        ui.open(other / "a.txt")
        ui.call("settings.open")
        ui.idle()
        described = ui.model.settings
        assert described is not None and described["scopes"]["project"] == {
            "label": "Project (proj)", "file": str(root / ".rig" / "settings.toml"), "error": None,
        }  # fmt: skip
        ui.client.call("settings.set", "project", "tab_width", 2)
        ui.client.call("settings.set", "user", "tab_width", 5)
        assert (root / ".rig" / "settings.toml").read_text() == "[options]\ntab_width = 2\n"
        widths = "{b.file.parent.name: b.options.tab_width for b in ed.buffers if b.file and b.file.name == 'a.txt'}"
        assert value(ui, widths) == {"proj": 2, "other": 5}
        assert entry(ui, "tab_width")["values"] == {"user": 5, "project": 2}
        # A project may set how its text is shown, typed and formatted, and
        # nothing else but the names of its builds, of what it debugs and of
        # the agent that it is worked on with, each of which is run only
        # once the user has agreed to it (ENGINE 11.4, doc/DEBUG.md 6.2,
        # doc/ACP.md 9.2).  It may also say what is done about its unsaved
        # buffers when an agent is sent a prompt (doc/ACP.md 12.2), whether a
        # session gets a worktree of its own, and the line that prepares
        # one, which is also run only once the user has agreed (doc/ACP.md 29.3).
        assert [e["name"] for e in described["settings"] if e["project"]] == [
            "agent_default", "agent_unsaved", "agent_worktree", "agent_worktree_setup",
            "auto_indent", "auto_pair", "auto_snippets",
            "build_commands",
            "debug_configurations", "fill_column",
            "indent_with_tabs", "line_numbers", "linear_project", "linear_team",
            "lsp_format_on_save", "show_matching_bracket",
            "spell_check", "spell_language", "sticky_scroll", "sticky_scroll_lines",
            "tab_expands_snippets", "tab_width", "trim_trailing_whitespace", "wrap",
        ]  # fmt: skip
        with pytest.raises(RemoteError, match="not a setting a project may set"):
            ui.client.call("settings.set", "project", "theme", "light")
        ui.client.call("settings.unset", "project", "tab_width")
        assert value(ui, widths) == {"proj": 5, "other": 5}


def test_a_file_open_in_a_buffer_stays_one_with_it(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    with engine(meta) as ui:
        ui.call("settings.open_file")
        file = meta / "settings.toml"
        ui.client.call("settings.set", "user", "wrap", False)
        # The buffer was changed and saved: it says what the file says.
        assert value(ui, "(ed.buffer.text == ed.buffer.file.read_text(), ed.buffer.modified)") == (
            True,
            False,
        )
        assert tomllib.loads(file.read_text())["options"] == {"wrap": False}
        assert value(ui, "ed.options.wrap") is False
        # With changes of the user's not saved, nothing is written for them.
        ui.type("# mine\n")
        text = file.read_text()
        with pytest.raises(RemoteError, match="changes that are not saved"):
            ui.client.call("settings.set", "user", "wrap", True)
        assert file.read_text() == text and value(ui, "ed.buffer.modified") is True


def test_a_file_that_does_not_parse_is_said_and_left(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    meta.mkdir()
    (meta / "settings.toml").write_text("[options\ntabs = false\n")
    with engine(meta) as ui:
        ui.call("settings.open")
        ui.idle()
        described = ui.model.settings
        assert described is not None and "cannot be read" in described["scopes"]["user"]["error"]
        with pytest.raises(RemoteError, match="does not parse"):
            ui.client.call("settings.set", "user", "tabs", True)
        assert (meta / "settings.toml").read_text() == "[options\ntabs = false\n"


def test_a_frontend_that_draws_no_view_is_shown_the_file(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    with (
        running_engine(env={"RIG_META_DIR": str(meta)}) as path,
        HeadlessUI(path, rows=14, cols=90) as ui,
    ):
        ui.call("settings.open")
        ui.idle()
        assert ui.model.settings is None
        assert value(ui, "ed.buffer.file.name") == "settings.toml"


def test_a_file_changed_from_outside_under_an_open_buffer_is_not_written_over(
    tmp_path: Path,
) -> None:
    meta = tmp_path / "meta"
    with engine(meta) as ui:
        ui.call("settings.open_file")
        file = meta / "settings.toml"
        file.write_text(
            "# from a dotfiles tool\n[options]\nfill_column = 72\n"
        )  # behind the buffer's back
        ui.client.call("settings.set", "user", "wrap", False)
        assert (
            file.read_text()
            == "# from a dotfiles tool\n[options]\nfill_column = 72\nwrap = false\n"
        )
        assert value(ui, "(ed.buffer.text == ed.buffer.file.read_text(), ed.buffer.modified)") == (
            True,
            False,
        )
        assert value(ui, "(ed.options.fill_column, ed.options.wrap)") == (72, False)


def test_a_link_to_a_settings_file_stays_a_link(tmp_path: Path) -> None:
    meta, dotfiles = tmp_path / "meta", tmp_path / "dotfiles"
    meta.mkdir()
    dotfiles.mkdir()
    (dotfiles / "rig.toml").write_text("[options]\ntabs = true\n")
    (meta / "settings.toml").symlink_to(dotfiles / "rig.toml")
    with engine(meta) as ui:
        ui.call("settings.open")
        ui.client.call("settings.set", "user", "tab_width", 3)
        assert (meta / "settings.toml").is_symlink()
        assert (dotfiles / "rig.toml").read_text() == "[options]\ntabs = true\ntab_width = 3\n"
        assert value(ui, "ed.options.tab_width") == 3


@pytest.mark.skipif(not hasattr(__import__("os"), "mkfifo"), reason="needs named pipes")
def test_what_is_not_a_file_is_not_waited_on(tmp_path: Path) -> None:
    import os

    meta, root = tmp_path / "meta", tmp_path / "proj"
    (root / ".rig").mkdir(parents=True)
    os.mkfifo(root / ".rig" / "settings.toml")  # nothing will ever write to it
    with engine(meta) as ui:
        ui.call("project.add", str(root))
        ui.call("settings.open")
        with pytest.raises(RemoteError, match="cannot be read"):
            ui.client.call("settings.set", "project", "tab_width", 2)
        assert value(ui, "1 + 1") == 2  # and the engine answers still
