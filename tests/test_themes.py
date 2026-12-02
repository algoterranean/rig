"""Step 12, F5: themes; and ALG-14, themes as files (doc/THEMES.md)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from rig.display import faces, themes
from rig.testing import Client, RemoteError, running_engine
from rig.testing.headless import HeadlessUI


def value(client: Client, expr: str) -> Any:
    return eval(client.eval(expr))  # noqa: S307 - a repr from our own engine


@pytest.fixture
def ui(engine_path: Path) -> Iterator[HeadlessUI]:
    with HeadlessUI(engine_path, rows=10, cols=60) as session:
        session.eval(
            f"_w = ed.frames[{session.frame_id}].window; _b = ed.buffers.new('code.py'); "
            "_b.set_mode('python'); _b.insert(0, 'def f():\\n    return \"s\"\\n'); _w.show(_b)"
        )
        yield session
        session.eval("ed.options.theme = 'dark'; ed.faces.own.clear(); ed.faces.load_theme('dark')")
        session.client.notify("ui.detach")


def colours(ui: HeadlessUI) -> dict[str, Any]:
    """What the frontend has been told: the default face, a keyword's, and the chrome's."""
    model = ui.model
    line = ui.view.line(1)
    assert line is not None
    keyword = next(run[2] for run in line[1] if run[1] == "def")
    return {
        "default": model.faces[0],
        "keyword": model.faces[keyword],
        "popup": model.faces[model.ui_faces["popup"]],
        "modeline": model.faces[model.ui_faces["modeline"]],
    }


def test_both_themes_give_every_face_the_frontend_draws_with() -> None:
    assert faces.themes == {}  # the two that come with the editor are files now
    for name in ("dark", "light"):
        theme = themes.resolve(name).faces
        assert set(faces.UI_FACES) <= set(theme)
        assert all(set(attrs) <= faces.ATTRIBUTES for attrs in theme.values())


def test_selecting_a_theme_recolours_everything_and_sends_no_text_again(ui: HeadlessUI) -> None:
    dark = colours(ui)
    assert dark["default"] == {"fg": "#d4d4d4", "bg": "#1e1e1e"}
    assert dark["keyword"] == {"fg": "#c586c0"} and dark["popup"]["bg"] == "#252526"
    ui.eval("_lines_before = _w._held")
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    assert [name for name in ui.candidates() if name in ("dark", "light")] == ["dark", "light"]
    ui.type("light")
    ui.keys("<return>")
    assert ui.message == "Theme: light"
    light = colours(ui)
    assert light["default"] == {"fg": "#1f2328", "bg": "#ffffff"}
    assert light["keyword"] == {"fg": "#a626a4"}
    assert light["popup"] == {"fg": "#1f2328", "bg": "#f6f8fa"}
    assert light["modeline"] == {"fg": "#1f2328", "bg": "#d0d7de"}
    assert value(ui.client, "(ed.options.theme, ed.faces.theme)") == ("light", "light")
    # The same lines are held, with the same face ids: only the faces were sent.
    assert value(ui.client, "_w._held == _lines_before") is True
    assert ui.text_rows_shown()[0] == " 1 ▾ def f():"


def test_a_second_frame_changes_too_and_a_new_one_starts_in_the_theme(
    ui: HeadlessUI, engine_path: Path
) -> None:
    with HeadlessUI(engine_path, rows=6, cols=40) as second:
        ui.eval("ed.options.theme = 'light'")
        second.idle()
        assert second.model.faces[0] == {"fg": "#1f2328", "bg": "#ffffff"}
    with HeadlessUI(engine_path, rows=6, cols=40) as third:
        assert third.model.faces[0] == {"fg": "#1f2328", "bg": "#ffffff"}


def test_a_face_the_user_defined_keeps_its_attributes_across_themes(ui: HeadlessUI) -> None:
    ui.eval("ed.faces.define('keyword', fg='#ff0000', weight='bold')")
    assert colours(ui)["keyword"] == {"fg": "#ff0000", "weight": "bold"}
    ui.eval("ed.options.theme = 'light'")
    after = colours(ui)
    assert after["keyword"] == {"fg": "#ff0000", "weight": "bold"}
    assert after["default"]["bg"] == "#ffffff"


def test_a_theme_can_be_defined_and_goes_with_whoever_defined_it(ui: HeadlessUI) -> None:
    ui.eval(
        "from rig.display.faces import define_theme\n"
        "define_theme('sepia', {'default': {'fg': '#433422', 'bg': '#f4ecd8'}}, base='light')"
    )
    ui.eval("ed.options.theme = 'sepia'")
    sepia = colours(ui)
    assert sepia["default"] == {"fg": "#433422", "bg": "#f4ecd8"}
    assert sepia["keyword"] == {"fg": "#a626a4"}  # from the theme it was built on
    with pytest.raises(RemoteError, match="unknown face attributes in default"):
        ui.client.eval("define_theme('bad', {'default': {'colour': 'red'}})")
    with pytest.raises(RemoteError, match="no theme called nowhere"):
        ui.client.eval("define_theme('bad', {}, base='nowhere')")
    ui.eval("ed.options.theme = 'dark'")
    ui.eval("__import__('rig.ownership').ownership.ownership.release('rig_scratch')")
    assert (
        value(ui.client, "'sepia' in __import__('rig.display.faces').display.faces.themes") is False
    )


def test_a_theme_that_does_not_exist_is_kept_until_there_is_one(ui: HeadlessUI) -> None:
    # (THEMES T13.)  It may be defined later, by code that has not run yet.
    ui.eval("ed.options.theme = 'no-such-theme'")
    assert ui.message == "There is no theme called no-such-theme"
    assert value(ui.client, "ed.faces.theme") == "dark"
    assert colours(ui)["default"] == {"fg": "#d4d4d4", "bg": "#1e1e1e"}
    ui.eval(
        "from rig.display.faces import define_theme\n"
        "define_theme('no-such-theme', {'default': {'fg': '#111111', 'bg': '#eeeeee'}},"
        " base='light')"
    )
    assert value(ui.client, "ed.faces.theme") == "no-such-theme"
    assert colours(ui)["default"] == {"fg": "#111111", "bg": "#eeeeee"}
    # Taken away while it is shown: the editor goes to the one of the two that it was like.
    ui.eval("__import__('rig.ownership').ownership.ownership.release('rig_scratch')")
    assert colours(ui)["default"] == {"fg": "#1f2328", "bg": "#ffffff"}
    ui.eval("ed.options.theme = 'dark'")
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    ui.type("no-such-theme")
    ui.keys("<return>")
    assert ui.message == "There is no theme called no-such-theme"


def test_a_theme_made_in_code_may_write_its_colours_as_a_file_does(ui: HeadlessUI) -> None:
    ui.eval(
        "from rig.display.faces import define_theme\n"
        "define_theme('roles', {'keyword': {'fg': 'red'}, 'string': {'fg': 'darken(fg, 0.5)'},"
        " 'type': {'fg': 'rebeccapurple'}}, base='light', family='Mine')"
    )
    found = themes_of(ui, "roles")
    assert found["keyword"] == {"fg": "#cf222e"}  # light's red
    assert found["string"] == {"fg": themes.blend("#000000", "#1f2328", 0.5)}
    assert found["type"] == {"fg": "rebeccapurple"}  # not one of ours: passed on as it was
    assert value(ui.client, "[(i.family, i.appearance, i.origin) for i in "
                 "[__import__('rig.display.themes').display.themes.info('roles')]]") == [
        ("Mine", "light", "code")
    ]  # fmt: skip
    ui.eval("__import__('rig.ownership').ownership.ownership.release('rig_scratch')")


def test_a_theme_defined_over_itself_is_what_it_was_with_the_faces_over_it(
    ui: HeadlessUI,
) -> None:
    # `base` is "dark" when it is not given, so this is `dark` over itself.
    ui.eval(
        "from rig.display.faces import define_theme\n"
        "define_theme('dark', {'keyword': {'fg': '#123456'}, 'string': {'fg': 'red'}})"
    )
    found = colours(ui)
    assert found["keyword"] == {"fg": "#123456"}
    assert (
        found["default"] == {"fg": "#d4d4d4", "bg": "#1e1e1e"} and found["popup"]["bg"] == "#252526"
    )
    now = themes_of(ui, "dark")
    assert now["string"] == {"fg": "#f44747"} and now["comment"]["fg"] == "#6a9955"
    # Again over that, and a theme made from it: each has what came before.
    ui.eval(
        "define_theme('dark', {'type': {'fg': '#654321'}})\n"
        "define_theme('darker', {'default': {'fg': '#d4d4d4', 'bg': '#000000'}}, base='dark')"
    )
    now, darker = themes_of(ui, "dark"), themes_of(ui, "darker")
    assert (now["keyword"], now["type"]) == ({"fg": "#123456"}, {"fg": "#654321"})
    assert darker["keyword"] == {"fg": "#123456"} and darker["default"]["bg"] == "#000000"
    # Taken away, the file's own is back.
    ui.eval("__import__('rig.ownership').ownership.ownership.release('rig_scratch')")
    assert themes_of(ui, "dark")["keyword"] == {"fg": "#c586c0"}
    assert colours(ui)["keyword"] == {"fg": "#c586c0"}


def themes_of(ui: HeadlessUI, name: str) -> dict[str, Any]:
    return value(
        ui.client, f"__import__('rig.display.themes').display.themes.resolve({name!r}).faces"
    )


def said(ui: HeadlessUI, text: str) -> None:
    """Wait for a message with TEXT in it: it is said a moment after the save."""
    deadline = time.monotonic() + 5
    while text not in ui.message:
        assert time.monotonic() < deadline, f"not said: {text!r}; the message is {ui.message!r}"
        time.sleep(0.02)
        ui.idle()


MINE = """
[theme]
title = "Mine"
appearance = "dark"

[palette]
bg = "#001122"
fg = "#ddeeff"

[faces]
keyword = { fg = "#ff8800" }
"""


def test_a_persons_own_file_is_found_chosen_and_read_again_when_saved(tmp_path: Path) -> None:
    config = tmp_path / "config"
    (config / "themes").mkdir(parents=True)
    file = config / "themes" / "mine.toml"
    file.write_text(MINE)
    (tmp_path / "meta").mkdir()
    (tmp_path / "meta" / "settings.toml").write_text('[options]\ntheme = "mine"\n')
    env = {"RIG_CONFIG_DIR": str(config), "RIG_META_DIR": str(tmp_path / "meta")}
    with running_engine(env=env) as path, HeadlessUI(path, rows=10, cols=70) as ui:
        # Named in the settings, it is the theme from the start.
        assert value(ui.client, "(ed.options.theme, ed.faces.theme)") == ("mine", "mine")
        assert ui.model.faces[0] == {"fg": "#ddeeff", "bg": "#001122"}
        ui.keys("M-x")
        ui.type("theme.select")
        ui.keys("<return>")
        assert {"dark", "light", "mine"} <= set(ui.candidates())
        ui.keys("C-g")
        # Saved with a change, it is read again and the colours change at once.
        ui.open(file)
        ui.eval("_b = ed.buffer; _at = _b.text.index('#001122'); "
                "_b.delete(_at, _at + 7); _b.insert(_at, '#221100'); _b.save()")  # fmt: skip
        said(ui, "Theme mine read again")
        assert ui.model.faces[0] == {"fg": "#ddeeff", "bg": "#221100"}
        # Saved with a mistake, the colours stay, and what is wrong is said.
        ui.eval("_at = _b.text.index('#ff8800'); _b.insert(_at + 1, 'zz'); _b.save()")
        said(ui, "is not a colour")
        assert "mine.toml" in ui.message
        assert ui.model.faces[0] == {"fg": "#ddeeff", "bg": "#221100"}
        assert value(ui.client, "ed.faces.theme") == "mine"
        # Put right, it is taken up again.
        ui.eval("_b.delete(_at + 1, _at + 3); _at = _b.text.index('#ddeeff'); "
                "_b.delete(_at, _at + 7); _b.insert(_at, '#ffffff'); _b.save()")  # fmt: skip
        said(ui, "Theme mine read again")
        assert ui.model.faces[0] == {"fg": "#ffffff", "bg": "#221100"}
        # A new file saved there is a theme that can be chosen.
        other = config / "themes" / "other.toml"
        ui.eval(f"_o = ed.buffers.visit({str(other)!r}); _o.insert(0, {MINE!r}); _o.save()")
        said(ui, "Theme other read again")
        ui.eval("ed.options.theme = 'other'")
        assert value(ui.client, "ed.faces.theme") == "other"
        ui.client.notify("ui.detach")


def test_a_theme_named_in_the_settings_and_defined_by_init_is_shown(tmp_path: Path) -> None:
    config = tmp_path / "config"
    config.mkdir()
    (config / "init.py").write_text(
        "from rig.display.faces import define_theme\n"
        "define_theme('late', {'default': {'fg': '#010203', 'bg': '#fdfeff'}}, base='light')\n"
    )
    (tmp_path / "meta").mkdir()
    (tmp_path / "meta" / "settings.toml").write_text('[options]\ntheme = "late"\n')
    env = {"RIG_CONFIG_DIR": str(config), "RIG_META_DIR": str(tmp_path / "meta")}
    with running_engine(env=env) as path, HeadlessUI(path, rows=6, cols=40) as ui:
        assert value(ui.client, "(ed.options.theme, ed.faces.theme)") == ("late", "late")
        assert ui.model.faces[0] == {"fg": "#010203", "bg": "#fdfeff"}
        assert "no theme" not in ui.message
        ui.client.notify("ui.detach")
    (tmp_path / "meta" / "settings.toml").write_text('[options]\ntheme = "never"\n')
    with running_engine(env=env) as path, HeadlessUI(path, rows=6, cols=40) as ui:
        ui.idle()
        assert ui.message == "There is no theme called never"  # said to whoever attaches
        assert value(ui.client, "ed.faces.theme") == "dark"
        ui.client.notify("ui.detach")


# -- choosing (doc/THEMES.md 7) ------------------------------------------------------------


@pytest.fixture
def own(tmp_path: Path) -> Iterator[HeadlessUI]:
    """An engine of its own, with three themes of a family in the user's
    directory, and its settings file where the test can read it."""
    config = tmp_path / "config"
    (config / "themes").mkdir(parents=True)
    for name, appearance, bg, fg in (
        ("isle-night", "dark", "#101820", "#e0e8f0"),
        ("isle-day", "light", "#f8f4ec", "#20242c"),
        ("isle-dusk", "dark", "#2a2030", "#eadcf0"),
    ):
        (config / "themes" / f"{name}.toml").write_text(
            f'[theme]\nfamily = "Isle"\nappearance = "{appearance}"\n'
            f'[palette]\nbg = "{bg}"\nfg = "{fg}"\n'
        )
    (config / "themes" / "broken.toml").write_text("[theme\n")
    env = {"RIG_CONFIG_DIR": str(config), "RIG_META_DIR": str(tmp_path / "meta")}
    with running_engine(env=env) as path, HeadlessUI(path, rows=16, cols=70) as ui:
        ui.settings_file = tmp_path / "meta" / "settings.toml"  # type: ignore[attr-defined]
        yield ui
        ui.client.notify("ui.detach")


def ground(ui: HeadlessUI) -> str:
    return str(ui.model.faces[0]["bg"])


def test_each_theme_is_shown_as_the_highlight_moves_and_cancelling_goes_back(
    own: HeadlessUI,
) -> None:
    ui = own
    assert ground(ui) == "#1e1e1e"
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    # By family, a family's dark ones first; each says its family and which it is.
    # (Among the themes that come with the editor, whatever those are.)
    six = ["broken", "isle-dusk", "isle-night", "isle-day", "dark", "light"]
    assert [name for name in ui.candidates() if name in six] == six
    notes = {item[0]: item[1] for item in ui.model.popup["items"]}  # type: ignore[index]
    assert notes["isle-day"] == "Isle · light" and notes["dark"] == "Rig · dark"
    assert notes["broken"].endswith("cannot be read")
    # The list opens on the theme in use, and nothing has changed.
    assert ui.candidates()[ui.model.popup["selected"]] == "dark"  # type: ignore[index]
    assert ground(ui) == "#1e1e1e"
    ui.keys("<down>")
    assert ground(ui) == "#ffffff"  # light, shown at once
    assert value(ui.client, "(ed.options.theme, ed.faces.theme)") == ("dark", "light")
    ui.keys("<up>")
    assert ground(ui) == "#1e1e1e"  # and dark again
    # Typing narrows: by family, and by dark or light.
    ui.type("isle dark")
    assert ui.candidates() == ["isle-dusk", "isle-night"] and ground(ui) == "#2a2030"
    ui.keys("<down>")
    assert ground(ui) == "#101820"
    ui.keys("C-g")
    assert ground(ui) == "#1e1e1e"  # cancelled: as it was
    assert value(ui.client, "(ed.options.theme, ed.faces.theme)") == ("dark", "dark")
    assert not ui.settings_file.exists() or "isle" not in ui.settings_file.read_text()  # type: ignore[attr-defined]


def test_return_keeps_the_theme_and_writes_it_to_the_settings(own: HeadlessUI) -> None:
    ui = own
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    ui.type("dusk")
    ui.keys("<return>")
    assert ui.message == "Theme: isle-dusk" and ground(ui) == "#2a2030"
    assert value(ui.client, "(ed.options.theme, ed.faces.theme)") == ("isle-dusk", "isle-dusk")
    assert 'theme = "isle-dusk"' in ui.settings_file.read_text()  # type: ignore[attr-defined]
    # One that cannot be read is listed, shows as nothing, and is not taken.
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    ui.type("broken")
    assert ground(ui) == "#2a2030"
    ui.keys("<return>")
    assert "broken.toml" in ui.message and ground(ui) == "#2a2030"
    assert value(ui.client, "ed.options.theme") == "isle-dusk"
    # With an argument it asks nothing; and the next and the one before, in the same order.
    ui.call("theme.select", "isle-day")
    assert ground(ui) == "#f8f4ec"
    names = value(ui.client, "__import__('rig.display.themes').display.themes.names()")
    after = names[names.index("isle-day") + 1]
    ui.call("theme.next")
    assert ui.message == f"Theme: {after}" and ground(ui) != "#f8f4ec"
    ui.call("theme.previous")
    ui.call("theme.previous")
    assert (ui.message, ground(ui)) == ("Theme: isle-night", "#101820")
    assert 'theme = "isle-day"' in ui.settings_file.read_text()  # type: ignore[attr-defined]
    ui.call("theme.select", "nowhere")
    assert ui.message == "There is no theme called nowhere"


def test_a_pair_of_themes_follows_the_system(own: HeadlessUI, tmp_path: Path) -> None:
    ui = own
    ui.eval("ed.options.theme_dark = 'isle-night'; ed.options.theme_light = 'isle-day'")
    ui.eval("ed.options.theme_follows_system = True")
    # No frontend has said what the system is set to: `theme` is used.
    assert ground(ui) == "#1e1e1e"
    ui.client.notify("ui.appearance", "light")
    ui.idle()
    assert ground(ui) == "#f8f4ec"
    ui.client.notify("ui.appearance", "dark")
    ui.idle()
    assert ground(ui) == "#101820"
    ui.client.notify("ui.appearance", "sepia")  # neither: nothing happens
    ui.idle()
    assert ground(ui) == "#101820"
    # Choosing one while following sets the one of the pair that is in force.
    ui.call("theme.select", "isle-dusk")
    assert ground(ui) == "#2a2030"
    assert value(ui.client, "(ed.options.theme, ed.options.theme_dark, ed.options.theme_light)") == (
        "dark", "isle-dusk", "isle-day",
    )  # fmt: skip
    assert 'theme_dark = "isle-dusk"' in ui.settings_file.read_text()  # type: ignore[attr-defined]
    ui.client.notify("ui.appearance", "light")
    ui.idle()
    assert ground(ui) == "#f8f4ec"
    ui.eval("ed.options.theme_follows_system = False")
    assert ground(ui) == "#1e1e1e"


def test_the_settings_view_is_told_each_themes_family_and_which_it_is(own: HeadlessUI) -> None:
    described = value(
        own.client,
        f"[e for e in __import__('rig.settings').settings.describe(ed.frames[{own.frame_id}])"
        "['settings'] if e['name'] in ('theme', 'theme_dark', 'theme_follows_system')]",
    )
    by_name = {entry["name"]: entry for entry in described}
    theme = by_name["theme"]
    assert theme["kind"] == "choice" and theme["group"] == "Appearance"
    shown = dict(zip(theme["choices"], theme["choices_shown"], strict=True))
    assert shown["isle-day"] == ["isle-day (light)", "Isle"]
    assert shown["dark"] == ["dark (dark)", "Rig"]
    assert by_name["theme_dark"]["choices"] == theme["choices"]
    assert by_name["theme_follows_system"]["kind"] == "boolean"


def test_a_theme_is_found_by_the_name_it_is_known_by(own: HeadlessUI) -> None:
    # (ALG-15: `vscode-dark-plus` is "Dark+" to whoever is used to it.)
    ui = own
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    ui.type("dark+")
    assert ui.candidates() == ["vscode-dark-plus"]
    notes = {item[0]: item[1] for item in ui.model.popup["items"]}  # type: ignore[index]
    assert notes["vscode-dark-plus"] == "Dark+ · VS Code · dark"
    assert ground(ui) == "#1e1e1e"  # Dark+ has the ground the editor's own dark theme has
    ui.keys("C-g")
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    ui.type("high contrast code")
    assert ui.candidates() == ["vscode-hc-dark", "vscode-hc-light"]
    assert ground(ui) == "#000000"
    ui.keys("<return>")
    assert ui.message == "Theme: vscode-hc-dark"
    assert value(ui.client, "ed.faces.theme") == "vscode-hc-dark"
    # A theme whose title says no more than its name is listed as it was.
    ui.keys("M-x")
    ui.type("theme.select")
    ui.keys("<return>")
    ui.type("isle-day")
    notes = {item[0]: item[1] for item in ui.model.popup["items"]}  # type: ignore[index]
    assert notes["isle-day"] == "Isle · light"
    ui.keys("C-g")
