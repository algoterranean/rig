"""ALG-15: making a theme file from a VS Code theme (doc/THEMES.md 17).

The themes here are made up for the tests: a few colours and rules each."""

from __future__ import annotations

import json
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from rig.display import themes
from rig.tools import vscode_theme as vs

# A table of defaults as small as the tests need, in the shape of the real one.
DEFAULTS = {
    "foreground": {"dark": "#cccccc", "light": "#616161", "hcDark": "#ffffff", "hcLight": "#292929"},
    "editor.background": {"dark": "#1e1e1e", "light": "#ffffff", "hcDark": "#000000", "hcLight": "#ffffff"},
    "editor.foreground": {"dark": "#d4d4d4", "light": "#000000", "hcDark": "#ffffff", "hcLight": "#000000"},
    "descriptionForeground": {
        "dark": ["transparent", {"ref": "foreground"}, 0.5], "light": "#717171",
        "hcDark": None, "hcLight": None,
    },
    "sideBar.background": {"dark": "#252526", "light": "#f3f3f3", "hcDark": "#000000", "hcLight": "#ffffff"},
    "contrastBorder": {"dark": None, "light": None, "hcDark": "#6fc3df", "hcLight": "#0f4a85"},
    "tab.activeBackground": {k: {"ref": "editor.background"} for k in ("dark", "light", "hcDark", "hcLight")},
    "tab.activeForeground": {k: "#ffffff" for k in ("dark", "light", "hcDark", "hcLight")},
    "list.hoverBackground": {"dark": "#ffffff20", "light": "#00000010", "hcDark": None, "hcLight": None},
    "focusBorder": {"dark": "#007fd4", "light": "#0090f1", "hcDark": "#f38518", "hcLight": "#006bbd"},
    "button.background": {
        "dark": ["lighten", {"ref": "focusBorder"}, 0.2], "light": ["darken", {"ref": "focusBorder"}, 0.2],
        "hcDark": None, "hcLight": None,
    },
    "button.foreground": {k: "#ffffff" for k in ("dark", "light", "hcDark", "hcLight")},
    "input.background": {
        "dark": ["oneOf", {"ref": "nothing.here"}, "#3c3c3c"], "light": "#ffffff",
        "hcDark": "#000000", "hcLight": "#ffffff",
    },
    "nothing.here": {"dark": None, "light": None, "hcDark": None, "hcLight": None},
    "statusBar.background": {
        k: ["ifDefinedThenElse", "sideBar.background", "#111111", "#007acc"]
        for k in ("dark", "light", "hcDark", "hcLight")
    },
}  # fmt: skip


def test_json_with_comments() -> None:
    text = """
    // a comment
    { "name": "A // B", /* another */ "colors": { "a": "#fff", }, "list": [1, 2, ], // end
      "url": "http://example.invalid/x" }
    """
    assert vs.parse_jsonc(text) == {
        "name": "A // B", "colors": {"a": "#fff"}, "list": [1, 2], "url": "http://example.invalid/x",
    }  # fmt: skip
    assert vs.parse_jsonc('{"a": "x\\"y, }"}') == {"a": 'x"y, }'}
    with pytest.raises(vs.ConvertError, match="not a theme"):
        vs.parse_jsonc("{ nope")


def test_colours() -> None:
    assert vs.parse_colour("#fff") == (1.0, 1.0, 1.0, 1.0)
    assert vs.parse_colour("#00000080")[3] == pytest.approx(128 / 255)
    assert vs.to_hex(vs.parse_colour("#0af")) == "#00aaff"
    # Half of white over black is grey; what is behind an opaque colour is not seen.
    assert vs.to_hex(vs.over(vs.parse_colour("#ffffff80"), vs.parse_colour("#000000"))) == "#808080"
    assert vs.to_hex(vs.over(vs.parse_colour("#123456"), vs.parse_colour("#ffffff"))) == "#123456"
    for bad in ("red", "#12", "#gggggg"):
        with pytest.raises(vs.ConvertError, match="is not a colour"):
            vs.parse_colour(bad)


def test_a_theme_is_what_it_includes_with_its_own_over_that(tmp_path: Path) -> None:
    (tmp_path / "base.json").write_text(
        '{ "colors": { "editor.background": "#101010", "focusBorder": "#ff0000" },'
        ' "tokenColors": [ { "scope": "comment", "settings": { "foreground": "#008000" } } ] }'
    )
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "top.json").write_text(
        '{ "include": "../base.json", // built on it\n'
        ' "colors": { "focusBorder": "#00ff00", "tab.border": null },'
        ' "tokenColors": [ { "scope": ["comment", "string"], "settings": { "fontStyle": "italic" } },'
        '                  { "settings": { "foreground": "#eeeeee" } } ] }'
    )
    source = vs.read_theme(tmp_path / "sub" / "top.json")
    assert source.colors == {
        "editor.background": "#101010",
        "focusBorder": "#00ff00",
        "tab.border": None,
    }
    assert [selectors for selectors, _ in source.rules] == [["comment"], ["comment", "string"], []]
    assert [path.name for path in source.files] == ["base.json", "top.json"]
    (tmp_path / "loop.json").write_text('{ "include": "./loop.json" }')
    with pytest.raises(vs.ConvertError, match="includes itself"):
        vs.read_theme(tmp_path / "loop.json")
    (tmp_path / "tm.json").write_text('{ "tokenColors": "./x.tmTheme" }')
    with pytest.raises(vs.ConvertError, match="in another file"):
        vs.read_theme(tmp_path / "tm.json")


def test_what_a_theme_does_not_give_is_vs_codes_default_for_its_type() -> None:
    dark = vs.Workbench({"focusBorder": "#ff0000", "nothing.here": None}, "dark", DEFAULTS)
    assert vs.to_hex(dark.get("focusBorder")) == "#ff0000"  # type: ignore[arg-type]
    assert dark.get("contrastBorder") is None
    # A reference, a transparency, the first that is there, and lighter by a part of itself.
    assert vs.to_hex(dark.get("tab.activeBackground")) == "#1e1e1e"  # type: ignore[arg-type]
    assert dark.get("descriptionForeground") == pytest.approx((0.8, 0.8, 0.8, 0.5))
    assert vs.to_hex(dark.get("input.background")) == "#3c3c3c"  # type: ignore[arg-type]
    assert vs.to_hex(dark.get("button.background")) == "#ff3333"  # type: ignore[arg-type]
    # One default depends on whether the theme itself gives another colour.
    assert vs.to_hex(dark.get("statusBar.background")) == "#007acc"  # type: ignore[arg-type]
    given = vs.Workbench({"sideBar.background": "#222222"}, "dark", DEFAULTS)
    assert vs.to_hex(given.get("statusBar.background")) == "#111111"  # type: ignore[arg-type]
    # Each type has its own.
    assert vs.to_hex(vs.Workbench({}, "hc-dark", DEFAULTS).get("contrastBorder")) == "#6fc3df"  # type: ignore[arg-type]
    assert vs.to_hex(vs.Workbench({}, "light", DEFAULTS).get("button.background")) == "#0073c1"  # type: ignore[arg-type]
    # A colour that is partly transparent is laid over what it is drawn on.
    assert dark.flat(("list.hoverBackground",), ("sideBar.background",)) == "#404041"
    assert dark.flat(("nothing.here", "focusBorder"), ()) == "#ff0000"
    assert dark.flat(("nothing.here",), ()) is None
    with pytest.raises(vs.ConvertError, match="the type must be one of"):
        vs.Workbench({}, "sepia", DEFAULTS)


def test_the_most_particular_rule_gives_a_scope_its_colour() -> None:
    rules = [
        ([], {"foreground": "#eeeeee"}),
        (["keyword"], {"foreground": "#0000ff"}),
        (["keyword.control", "keyword.other.unit"], {"foreground": "#ff00ff"}),
        (["comment"], {"foreground": "#008000", "fontStyle": "italic"}),
        (["comment.block.documentation"], {"foreground": "#00aa00"}),
        (["meta.embedded string"], {"foreground": "#111111"}),
        (["string"], {"foreground": "#aa0000"}),
        (["string"], {"fontStyle": "bold"}),
    ]
    assert vs.token_style(rules, "keyword.control") == {"foreground": "#ff00ff"}
    assert vs.token_style(rules, "keyword.operator") == {"foreground": "#0000ff"}
    assert vs.token_style(rules, "keywordish") == {}  # the start of a word is not a scope
    # The colour from the more particular rule, the style from the only one that gives it.
    assert vs.token_style(rules, "comment.block.documentation") == {
        "foreground": "#00aa00", "fontStyle": "italic",
    }  # fmt: skip
    # Of two rules alike the later; one that needs a parent counts for less.
    assert vs.token_style(rules, "string") == {"foreground": "#aa0000", "fontStyle": "bold"}
    assert vs.token_style(rules, "entity.name.function") == {}
    # What a rule with no scope gives is under every rule that matches,
    styled = [
        ([], {"fontStyle": "italic", "foreground": "#eeeeee"}),
        (["keyword"], {"foreground": "#0000ff"}),
    ]
    assert vs.token_style(styled, "keyword") == {"foreground": "#0000ff", "fontStyle": "italic"}
    # and is not itself a match: another scope is asked of first.
    assert vs.token_style(styled, "string") == {}
    assert vs.global_style(styled) == {"fontStyle": "italic", "foreground": "#eeeeee"}
    assert vs.global_style(rules) == {"foreground": "#eeeeee"}


def test_what_a_theme_gives_all_text_is_the_colour_of_its_text() -> None:
    # (Found in review: Quiet Light names its text's colour in a rule with no scope.)
    source = vs.Source(
        colors={"editor.background": "#f5f5f5"},
        rules=[([], {"foreground": "#333333", "fontStyle": "italic"}),
               (["comment"], {"foreground": "#aaaaaa", "fontStyle": ""})],
    )  # fmt: skip
    faces = dict(vs.convert(source, "light", DEFAULTS).faces)
    assert faces["default"] == {"fg": "#333333", "bg": "#f5f5f5"}  # not VS Code's #000000
    # Text with no rule of its own has what the theme gives all text; a rule's own style outdoes it.
    assert faces["string"] == {"fg": "#333333", "slant": "italic"}
    assert faces["comment"] == {"fg": "#aaaaaa"}
    # A theme that names its text's colour keeps it.
    source.colors["editor.foreground"] = "#111111"
    assert dict(vs.convert(source, "light", DEFAULTS).faces)["default"]["fg"] == "#111111"


@pytest.fixture
def directory(tmp_path: Path) -> Iterator[Path]:
    remove = themes.add_directory(tmp_path, "test_vscode_theme")
    yield tmp_path
    remove()


def test_a_converted_theme_is_a_theme_of_ours(directory: Path) -> None:
    source = vs.Source(
        colors={"editor.background": "#101418", "editor.foreground": "#e0e0e0",
                "editor.selectionBackground": "#3399ff80", "sideBar.background": "#0c1014"},
        rules=[(["keyword"], {"foreground": "#ff7700", "fontStyle": "bold italic"}),
               (["comment"], {"foreground": "#80808080"})],
    )  # fmt: skip
    converted = vs.convert(source, "dark", DEFAULTS)
    text = vs.render(converted, title="Made Up", kind="dark",
                     source={"package": "x", "licence": "MIT"})  # fmt: skip
    data = tomllib.loads(text)
    assert data["theme"] == {"title": "Made Up", "family": "VS Code", "appearance": "dark"}
    assert data["source"] == {"package": "x", "licence": "MIT"}
    assert data["palette"]["bg"] == "#101418" and data["palette"]["bg-alt"] == "#0c1014"
    faces = data["faces"]
    assert faces["default"] == {"fg": "#e0e0e0", "bg": "#101418"}
    # Half-transparent blue over the text's ground, and half-transparent grey for a comment.
    assert faces["selection"] == {
        "bg": vs.to_hex(vs.over(vs.parse_colour("#3399ff80"), vs.parse_colour("#101418")))
    }
    assert faces["keyword"] == {"fg": "#ff7700", "weight": "bold", "slant": "italic"}
    assert faces["comment"] == {
        "fg": vs.to_hex(vs.over(vs.parse_colour("#80808080"), vs.parse_colour("#101418")))
    }
    # Text the theme says nothing of is in the text's own colour, not in base's.
    assert faces["string"] == {} and "face string: no rule for string" in "\n".join(converted.notes)
    assert faces["button"] == {"fg": "#ffffff", "bg": "#0098fe"}  # VS Code's default
    # A region VS Code gives no ground of its own has the text's ground.
    assert faces["tab"] == {"bg": "#101418"} and "hover" in faces and "toast" in faces
    assert "git-modified" not in faces  # nothing in this table for it: left to base
    assert "check" not in data
    # And it is a theme: it loads, and every face of base has a value.
    (directory / "made-up.toml").write_text(text)
    themes.invalidate()
    theme = themes.resolve("made-up")
    assert theme.faces["string"] == {} and theme.faces["keyword"]["fg"] == "#ff7700"
    assert set(themes.raw("base").faces) <= set(theme.faces)
    info = themes.info("made-up")
    assert (info.title, info.family, info.appearance) == ("Made Up", "VS Code", "dark")


def test_a_high_contrast_theme_has_lines_and_is_held_to_more(directory: Path) -> None:
    converted = vs.convert(vs.Source(), "hc-dark", DEFAULTS)
    text = vs.render(converted, title="Stark", kind="hc-dark")
    data = tomllib.loads(text)
    assert data["theme"]["appearance"] == "dark" and data["check"] == {"floor": 7.0}
    faces = data["faces"]
    # What another theme tells apart by its ground, this one tells apart by a line.
    assert faces["tab-active"] == {"fg": "#ffffff", "bg": "#000000", "box": "#6fc3df"}
    # The current tab has the line that says where the keyboard is, where VS Code has one.
    told = dict(
        DEFAULTS,
        contrastActiveBorder={k: "#f38518" for k in ("dark", "light", "hcDark", "hcLight")},
    )
    lined = dict(vs.convert(vs.Source(), "hc-dark", told).faces)
    assert lined["tab-active"]["box"] == "#f38518" and lined["tab"]["box"] == "#6fc3df"
    assert faces["divider"] == {"fg": "#6fc3df"} and faces["chrome-border"] == {"fg": "#6fc3df"}
    assert faces["input"]["box"] == "#6fc3df"
    (directory / "stark.toml").write_text(text)
    themes.invalidate()
    assert themes.resolve("stark").floor == 7.0
    light = tomllib.loads(
        vs.render(vs.convert(vs.Source(), "hc-light", DEFAULTS), title="S", kind="hc-light")
    )
    assert light["theme"]["appearance"] == "light" and light["faces"]["divider"] == {
        "fg": "#0f4a85"
    }


def test_the_tool_at_a_shell(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    theme = tmp_path / "t.json"
    theme.write_text('{ "colors": { "editor.background": "#000033" } }')
    defaults = tmp_path / "defaults.json"
    defaults.write_text(json.dumps({"colors": DEFAULTS}))
    out = tmp_path / "out.toml"
    code = vs.main([str(theme), "--title", "T", "--type", "dark", "-o", str(out),
                    "--defaults", str(defaults),
                    "--source", "licence=MIT", "--source", "version=1.0"])  # fmt: skip
    assert code == 0
    data = tomllib.loads(out.read_text())
    assert data["source"] == {"licence": "MIT", "version": "1.0"}
    assert "note: " in capsys.readouterr().err
    assert vs.main([str(tmp_path / "missing.json"), "--title", "T", "--type", "dark"]) == 1
    assert "error:" in capsys.readouterr().err


def test_the_table_of_vs_codes_defaults_is_whole() -> None:
    table = vs.load_defaults()
    assert len(table) > 100 and set(table["foreground"]) == {"dark", "light", "hcDark", "hcLight"}
    wanted = {
        key for _, spec in vs.ROLES if isinstance(spec, vs.C) for key in (*spec.keys, *spec.on)
    }
    for _, attributes in vs.FACES:
        for spec in attributes.values():
            if isinstance(spec, vs.C):
                wanted |= {*spec.keys, *spec.on}
            elif isinstance(spec, vs.Mix):
                wanted.add(spec.key)
    # Every colour the mapping asks for is one the table knows, but for the one VS Code leaves to themes.
    assert wanted - set(table) == {"editorCursor.background"}
    # Every default can be worked out, for every type, with no theme at all.
    for kind in vs.TYPES:
        workbench = vs.Workbench({}, kind, table)
        for key in table:
            workbench.get(key)
        assert workbench.get("editor.background") is not None
