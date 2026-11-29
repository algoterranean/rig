"""The meta project and the application's settings (WORKSPACE 4.5): a project
that is always there, at `~/.rig`, and the settings file in that
directory, which is the whole application's."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from rig.testing import running_engine
from rig.testing.headless import HeadlessUI

WORKBENCH = {"capabilities": ["panels", "workbench"]}


def value(ui: HeadlessUI, expr: str) -> Any:
    return eval(ui.client.eval(expr))  # noqa: S307 - a repr from our own engine


@contextmanager
def engine(meta: Path, **env: str) -> Iterator[HeadlessUI]:
    """An engine whose meta project's directory is META."""
    with running_engine(env={"RIG_META_DIR": str(meta), **env}) as path:
        with HeadlessUI(path, rows=14, cols=90, attach=WORKBENCH) as ui:
            ui.eval(f"_f = ed.frames[{ui.frame_id}]")
            yield ui


def said(ui: HeadlessUI, text: str) -> None:
    """Wait for a message with TEXT in it: it is said a moment after the save."""
    deadline = time.monotonic() + 5
    while text not in ui.message:
        assert time.monotonic() < deadline, f"not said: {text!r}; the message is {ui.message!r}"
        time.sleep(0.02)
        ui.idle()


def settings(meta: Path, text: str) -> Path:
    file = meta / "settings.toml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    return file


def test_the_meta_project_is_there_from_the_start_with_a_directory(tmp_path: Path) -> None:
    meta = tmp_path / "home" / ".rig"
    with engine(meta) as ui:
        assert meta.is_dir()  # made when the engine starts
        # With the settings file in it, all of it a note until something is written there.
        made = (meta / "settings.toml").read_text()
        assert made.startswith("# Settings for the whole application.")
        assert all(line.startswith("#") or not line for line in made.splitlines())
        # It is called by its directory.
        assert value(ui, "[(w.name, w.meta, str(w.root)) for w in ed.workspaces]") == [
            (str(meta), True, str(meta)),
        ]
        assert value(ui, "_f.workspace is ed.workspaces.meta") is True
        ui.call("project.remove", str(meta))
        assert "cannot be removed" in ui.message
        ui.call("project.rename", str(meta), "other")
        assert value(ui, "ed.workspaces.meta.name") == str(meta)
        # A file of its own directory is its own, wherever it is opened from.
        (meta / "notes.txt").write_text("notes\n")
        other = tmp_path / "proj"
        other.mkdir()
        ui.call("project.add", str(other))
        ui.eval(f"_b = ed.buffers.visit({str(meta / 'notes.txt')!r})")
        assert value(ui, "ed.workspaces.of(_b) is ed.workspaces.meta") is True


def test_its_settings_are_the_whole_applications(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    settings(
        meta,
        '[options]\ntheme = "light"\ntabs = false\ntab_width = 3\nan_extensions_option = 7\n'
        "[mode.python.options]\ntab_width = 2\nwrap = false\n",
    )
    with engine(meta) as ui:
        # Any option, not only those a project's file may set; in every buffer.
        assert value(ui, "(ed.options.theme, ed.options.tabs, ed.options.tab_width)") == (
            "light", False, 3,
        )  # fmt: skip
        assert value(ui, "ed.options.origin('tabs')[0]") == "global"
        assert "tabs" not in ui.view.info
        # One not declared yet is kept for whoever declares it.
        ui.eval(
            "from rig.options import Option\nOption('an_extensions_option', int, 1, 'For a test.')"
        )
        assert value(ui, "ed.options.an_extensions_option") == 7
        # A mode's table, for every buffer in that mode.
        text, code = tmp_path / "t.txt", tmp_path / "c.py"
        text.write_text("x\n")
        code.write_text("x = 1\n")
        ui.open(text)
        assert value(ui, "(ed.buffer.options.tab_width, ed.buffer.options.wrap)") == (3, True)
        ui.open(code)
        assert value(ui, "(ed.buffer.options.tab_width, ed.buffer.options.wrap)") == (2, False)
        assert value(ui, "ed.buffer.options.origin('tab_width')[0]") == "mode"


def test_a_projects_own_settings_and_the_users_code_come_after_it(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    settings(meta, '[options]\ntab_width = 3\ntheme = "light"\nfill_column = 60\n')
    config = tmp_path / "config"
    config.mkdir()
    (config / "init.py").write_text("from rig import ed\ned.options.theme = 'dark'\n")
    proj = tmp_path / "proj"
    (proj / ".rig").mkdir(parents=True)
    (proj / ".rig" / "settings.toml").write_text("[options]\ntab_width = 6\n")
    (proj / "in.txt").write_text("x\n")
    (tmp_path / "out.txt").write_text("x\n")
    with engine(meta, RIG_CONFIG_DIR=str(config)) as ui:
        assert value(ui, "ed.options.theme") == "dark"  # init.py has the last word
        ui.open(proj / "in.txt")
        # The project's file for what it sets; meta's for the rest.
        assert value(ui, "(ed.buffer.options.tab_width, ed.buffer.options.fill_column)") == (6, 60)
        ui.open(tmp_path / "out.txt")
        assert value(ui, "ed.buffer.options.tab_width") == 3


def test_saving_the_file_applies_it(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    with engine(meta) as ui:
        assert value(ui, "(ed.options.tabs, ed.options.tab_width)") == (True, 8)
        ui.call("settings.open_file")  # made, with a note of what goes in it
        file = meta / "settings.toml"
        assert file.read_text().startswith("# Settings for the whole application.")
        assert value(ui, "(ed.buffer.file.name, ed.workspaces.of(ed.buffer).meta)") == (
            "settings.toml", True,
        )  # fmt: skip
        ui.eval(
            "ed.buffer.replace(0, len(ed.buffer), '[options]\\ntabs = false\\ntab_width = 5\\n')"
        )
        ui.keys("C-x", "C-s")
        assert value(ui, "(ed.options.tabs, ed.options.tab_width)") == (False, 5)
        assert "tabs" not in ui.view.info  # and the frontend is told at once
        # What the file no longer says goes back to what it was.
        ui.eval("ed.buffer.replace(0, len(ed.buffer), '[options]\\ntab_width = 5\\n')")
        ui.keys("C-x", "C-s")
        assert value(ui, "(ed.options.tabs, ed.options.tab_width)") == (True, 5)
        assert "tabs" in ui.view.info
        # But not if something else has set it since: that is not the file's to undo.
        ui.eval("ed.options.tab_width = 9")
        ui.eval("ed.buffer.replace(0, len(ed.buffer), '')")
        ui.keys("C-x", "C-s")
        assert value(ui, "ed.options.tab_width") == 9


def test_a_file_that_cannot_be_read_changes_nothing_and_says_so(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    settings(meta, "[options]\ntab_width = 3\n")
    with engine(meta) as ui:
        ui.call("settings.open_file")
        ui.eval("ed.buffer.replace(0, len(ed.buffer), '[options\\ntab_width = ')")
        ui.keys("C-x", "C-s")
        said(ui, "settings.toml: ")  # what is wrong with it, after "Wrote ..."
        assert not ui.message.startswith("Wrote")
        assert value(ui, "ed.options.tab_width") == 3  # what was applied before stands
        ui.eval(
            "ed.buffer.replace(0, len(ed.buffer), '[options]\\ntab_width = \"wide\"\\nwrap = false\\n')"
        )
        ui.keys("C-x", "C-s")
        said(ui, "skipped options.tab_width")
        assert value(ui, "(ed.options.tab_width, ed.options.wrap)") == (8, False)


def test_the_default_project_is_called_by_its_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from rig import paths

    home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.delenv("RIG_META_DIR")
    assert paths.meta_dir() == home / ".rig"
    assert paths.abbreviate(paths.meta_dir()) == "~/.rig"  # as it is in the sidebar
    assert paths.settings_file() == home / ".rig" / "settings.toml"
    assert paths.abbreviate(home) == "~" and paths.abbreviate(tmp_path) == str(tmp_path)
    assert paths.abbreviate(Path(str(home) + "-other")) == str(home) + "-other"


def test_a_modes_table_tells_the_options_it_changes(tmp_path: Path) -> None:
    """An option is told when a mode's table gives it another value in a
    buffer, as it is told of any change: what the old value set up is set up
    again."""
    meta = tmp_path / "meta"
    code = tmp_path / "c.py"
    code.write_text("x = 1\n")
    with engine(meta) as ui:
        ui.open(code)
        ui.eval(
            "from rig import options as _om\n_seen = []\n"
            "_om.options['wrap'].on_change.add(lambda value, buffer: _seen.append((value, buffer.name if buffer else None)))"
        )
        ui.call("settings.open_file")
        ui.eval("ed.buffer.replace(0, len(ed.buffer), '[mode.python.options]\\nwrap = false\\n')")
        ui.keys("C-x", "C-s")
        # Every buffer in that mode (the scratch buffer is one), and no other.
        assert sorted(value(ui, "_seen")) == [(False, "*scratch*"), (False, "c.py")]
        assert value(ui, "ed.buffers.get('c.py').options.wrap") is False
        ui.eval("ed.buffer.replace(0, len(ed.buffer), '')")  # the entry is taken away again
        ui.keys("C-x", "C-s")
        assert sorted(value(ui, "_seen")[2:]) == [(True, "*scratch*"), (True, "c.py")]


def test_a_modes_value_the_option_does_not_accept_is_passed_over(tmp_path: Path) -> None:
    meta = tmp_path / "meta"
    settings(meta, '[mode.python.options]\nlater_declared = "seven"\ntab_width = 2\n')
    code = tmp_path / "c.py"
    code.write_text("x = 1\n")
    with engine(meta) as ui:
        ui.open(code)
        # Written before the option was declared, and not a value it takes.
        ui.eval("from rig.options import Option\nOption('later_declared', int, 1, 'For a test.')")
        assert value(ui, "ed.buffer.options.later_declared") == 1  # its default, not "seven"
        assert value(ui, "ed.buffer.options.tab_width") == 2  # the rest of the table stands


def test_the_default_projects_directory_is_a_root_like_the_rest(tmp_path: Path) -> None:
    home = tmp_path / "home"
    meta = home / ".rig"
    with engine(meta) as ui:
        ui.eval(f"_s = ed.buffers.visit({str(meta / 'settings.toml')!r})")
        # A project above it does not take its files: its own directory is nearer.
        ui.call("project.add", str(home))
        assert value(ui, "ed.workspaces.of(_s) is ed.workspaces.meta") is True
        # And adding its directory is the project it already is, not another.
        before = value(ui, "len(ed.workspaces)")
        ui.call("project.add", str(meta))
        assert value(ui, "(len(ed.workspaces), _f.workspace is ed.workspaces.meta)") == (
            before,
            True,
        )
