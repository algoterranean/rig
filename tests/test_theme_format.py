"""ALG-14: a theme as a file (doc/THEMES.md 4), on its own."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from rig.display import themes


@pytest.fixture
def directory(tmp_path: Path) -> Iterator[Path]:
    remove = themes.add_directory(tmp_path, "test_theme_format")
    yield tmp_path
    remove()


def write(directory: Path, name: str, text: str) -> None:
    (directory / f"{name}.toml").write_text(text)
    themes.invalidate()


PLAIN = """
[theme]
appearance = "dark"
[palette]
bg = "#101010"
fg = "#f0f0f0"
"""


def test_a_palette_and_nothing_else_is_a_whole_theme(directory: Path) -> None:
    write(directory, "plain", PLAIN)
    theme = themes.resolve("plain")
    assert theme.faces["default"] == {"fg": "#f0f0f0", "bg": "#101010"}
    # The chrome is worked out from its own colours, not from another theme's.
    assert theme.faces["sidebar"] == {
        "fg": "#f0f0f0",
        "bg": themes.blend("#f0f0f0", "#101010", 0.04),
    }
    assert theme.faces["keyword"] == {"fg": "#c586c0"}  # the dark set of base
    assert theme.defaulted == list(themes.PRIMARIES)
    assert set(theme.faces) == set(themes.raw("base").faces)
    assert theme.repairs == []
    info = themes.info("plain")
    assert (info.title, info.family, info.appearance, info.origin) == (
        "plain", "plain", "dark", "test_theme_format",
    )  # fmt: skip
    assert "plain" in themes.names() and "base" not in themes.names()


def test_the_light_set_of_base_is_under_a_light_theme(directory: Path) -> None:
    write(directory, "pale", PLAIN.replace("dark", "light").replace("#101010", "#fafafa")
          .replace("#f0f0f0", "#202020"))  # fmt: skip
    assert themes.resolve("pale").faces["keyword"] == {"fg": "#a626a4"}


def test_palette_entries_name_each_other_and_the_functions_nest(directory: Path) -> None:
    write(
        directory,
        "sums",
        PLAIN
        + """
"my blue" = "#0000ff"
blue = "my blue"
a = "blend(#ff0000, #0000ff, 0.5)"
b = "darken(#808080, 0.5)"
c = "lighten(my blue, 0.5)"
d = "contrast(bg)"
f = "legible(#ff0000, bg, fg)"
g = "legible(#181818, bg, fg)"
e = "blend(darken(a, 0.5), contrast(#000000), 0.25)"
[faces]
keyword = { fg = "blue", weight = "bold" }
string = { fg = "lighten(blend(bg, fg, 0.5), 0.1)" }
link = { fg = "blue", underline = "a" }
button = { box = "my blue" }
input = { box = true }
""",
    )
    theme = themes.resolve("sums")
    assert theme.palette["blue"] == "#0000ff"
    assert theme.palette["a"] == "#800080"
    assert theme.palette["b"] == "#404040"
    assert theme.palette["c"] == "#8080ff"
    assert theme.palette["d"] == "#ffffff"
    assert theme.palette["f"] == "#ff0000" and theme.palette["g"] == "#f0f0f0"
    assert theme.palette["e"] == themes.blend("#400040", "#ffffff", 0.25)
    assert theme.faces["keyword"] == {"fg": "#0000ff", "weight": "bold"}
    # The colour of an underline or a box is written as any colour is.
    assert theme.faces["link"] == {"fg": "#0000ff", "underline": "#800080"}
    assert theme.faces["button"] == {"box": "#0000ff"} and theme.faces["input"] == {"box": True}
    assert theme.faces["function"] == {"fg": "#0000ff"}  # base's, from this palette
    assert theme.faces["string"] == {"fg": themes.blend("#ffffff", "#808080", 0.1)}
    assert "blue" not in theme.defaulted and "red" in theme.defaulted


def test_a_variant_is_a_palette_and_little_else(directory: Path) -> None:
    write(
        directory,
        "fam",
        """
[theme]
title = "Fam"
abstract = true
[palette]
"fam-edge" = "blend(fam-ink, fam-paper, 0.5)"
bg = "fam-paper"
fg = "fam-ink"
[faces]
keyword = { fg = "fam-edge", weight = "bold" }
comment = "dim"
""",
    )
    write(
        directory,
        "fam-night",
        """
[theme]
title = "Fam Night"
family = "Fam"
appearance = "dark"
extends = "fam"
[palette]
"fam-paper" = "#000000"
"fam-ink" = "#ffffff"
""",
    )
    write(
        directory,
        "fam-day",
        """
[theme]
family = "Fam"
appearance = "light"
extends = "fam"
[palette]
"fam-paper" = "#ffffff"
"fam-ink" = "#000000"
[faces]
string = { fg = "fam-edge" }
""",
    )
    write(
        directory,
        "fam-day-soft",
        '[theme]\nextends = "fam-day"\n[palette]\n"fam-paper" = "#eeeeee"\n',
    )
    night, day, soft = (themes.resolve(name) for name in ("fam-night", "fam-day", "fam-day-soft"))
    assert night.faces["default"] == {"fg": "#ffffff", "bg": "#000000"}
    assert night.faces["keyword"] == {"fg": "#808080", "weight": "bold"}
    assert night.faces["comment"] == night.faces["dim"]
    assert day.faces["default"] == {"fg": "#000000", "bg": "#ffffff"}
    assert day.faces["string"] == {"fg": "#808080"}
    # Three deep: the appearance, the family and the faces come down the chain.
    assert soft.appearance == "light" and soft.chain == ["fam-day-soft", "fam-day", "fam", "base"]
    assert soft.faces["default"]["bg"] == "#eeeeee" and soft.faces["string"] == {"fg": "#777777"}
    assert soft.set_by["keyword"] == "fam" and soft.set_by["string"] == "fam-day"
    shown = [(item.name, item.family, item.appearance) for item in themes.listed()]
    assert ("fam-night", "Fam", "dark") in shown and ("fam-day", "Fam", "light") in shown
    assert not any(name == "fam" for name, _, _ in shown)  # abstract: not offered
    assert shown.index(("fam-night", "Fam", "dark")) < shown.index(("fam-day", "Fam", "light"))


def test_a_face_replaces_the_one_it_extends_whole(directory: Path) -> None:
    write(directory, "whole", PLAIN + '[faces]\ncomment = { fg = "#aaaaaa" }\nvariable = {}\n')
    theme = themes.resolve("whole")
    assert theme.faces["comment"] == {"fg": "#aaaaaa"}  # base's italic is not kept
    assert theme.faces["variable"] == {} and theme.faces["property"] == {}


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("[theme\n", "Expected"),
        ('[theme]\nappearance = "dim"\n', 'appearance must be "dark" or "light"'),
        ('[theme]\nappearance = "dark"\n[palette]\nbg = "#000000"\n', "gives no fg"),
        ("[palette]\nbg = '#000000'\nfg = '#ffffff'\n", "does not say whether it is dark or light"),
        (PLAIN + 'red = "#f00"\n', "'#f00' is not a colour"),
        (PLAIN + 'red = "crimson"\n', "there is no colour called 'crimson'"),
        (PLAIN + 'red = "green"\ngreen = "red"\n', "goes round in a circle"),
        (PLAIN + 'red = "blend(bg, fg)"\n', "blend takes 3 arguments"),
        (PLAIN + 'red = "darken(bg, 2)"\n', "not between 0 and 1"),
        (PLAIN + "red = 3\n", "red is not a colour"),
        (PLAIN + '[faces]\nkeyword = { colour = "red" }\n', "unknown face attributes in keyword"),
        (PLAIN + '[faces]\nkeyword = { fg = "nope" }\n', "face keyword, fg: there is no colour"),
        (PLAIN + '[faces]\nkeyword = "nowhere"\n', "there is no such face"),
        (PLAIN + '[faces]\nkeyword = { box = "nope" }\n', "face keyword, box: there is no colour"),
        (PLAIN + '[faces]\nkeyword = "string"\nstring = "keyword"\n', "faces go round in a circle"),
        (PLAIN.replace("[palette]", 'extends = "nobody"\n[palette]'), "extends nobody"),
        (PLAIN.replace("[palette]", 'extends = "wrong"\n[palette]'), "extends itself"),
        (PLAIN + "[colours]\n", "unknown table colours"),
        # A value that TOML has and a frontend cannot be sent.
        (PLAIN + "[faces]\nkeyword = { size = 2026-11-29 }\n", "keyword.size must be a number"),
        (
            PLAIN + "[faces]\nkeyword = { underline = [1] }\n",
            "keyword.underline must be true or false",
        ),
        (PLAIN + "[faces]\nkeyword = { strike = 1 }\n", "keyword.strike must be true or false"),
        (PLAIN + "[faces]\nkeyword = { weight = true }\n", "keyword.weight must be text"),
        (PLAIN + "[faces]\nkeyword = { family = 3 }\n", "keyword.family must be text"),
    ],
)
def test_what_is_wrong_with_a_file_is_said(directory: Path, text: str, said: str) -> None:
    write(directory, "wrong", text)
    with pytest.raises(themes.ThemeError, match=said) as raised:
        themes.resolve("wrong")
    assert "wrong.toml" in str(raised.value)
    # It is listed all the same, and the check says the same thing.
    assert "wrong" in themes.catalogue()
    assert re.search(said, themes.check("wrong").errors[0])


def test_a_chain_too_long_is_refused(directory: Path) -> None:
    write(directory, "t0", PLAIN)
    for n in range(1, 9):
        write(directory, f"t{n}", f'[theme]\nextends = "t{n - 1}"\n')
    assert themes.resolve("t6").faces["default"]["bg"] == "#101010"
    with pytest.raises(themes.ThemeError, match="more than 8 themes deep"):
        themes.resolve("t8")


def test_a_pair_from_two_sources_that_cannot_be_read_is_repaired(directory: Path) -> None:
    # A mid-grey background: base's dark hues are hard to read on it.
    write(directory, "grey", PLAIN.replace("#101010", "#9a9a9a").replace("#f0f0f0", "#000000")
          + 'yellow = "#9b9b00"\n[faces]\ncomment = { fg = "#8a8a8a" }\n')  # fmt: skip
    theme = themes.resolve("grey")
    repaired = {repair.face: repair for repair in theme.repairs}
    # base's keyword colour was replaced by the theme's own foreground,
    assert theme.faces["keyword"] == {"fg": "#000000"}
    assert repaired["keyword"].before == "#c586c0" and repaired["keyword"].ratio_before < 3
    assert repaired["keyword"].ratio_after > 3
    # what the theme wrote itself is left as it is, however faint,
    assert theme.faces["comment"] == {"fg": "#8a8a8a"} and "comment" not in repaired
    assert theme.faces["warning"] == {"fg": "#9b9b00"} and "warning" not in repaired
    # and so is a face that is a line or a fill and not text.
    assert theme.faces["shadow"] == {"fg": "#000000"} and "shadow" not in repaired
    report = themes.check("grey")
    assert {"comment", "warning"} <= {face for face, _, _ in report.low}
    assert any("repaired: keyword.fg" in line for line in themes.describe(report))


def test_a_face_of_text_to_read_is_raised_to_4_5_toward_the_text_colour(
    directory: Path,
) -> None:
    # doom-nord-light's colours: its `dim` (base5) is 1.61 to 1 on its bg.
    write(directory, "pale", '[theme]\nappearance = "light"\n[palette]\nbg = "#e5e9f0"\n'
          'fg = "#3b4252"\n[faces]\ndim = { fg = "#aebacf" }\ncomment = { fg = "#aebacf" }\n'
          'gutter = { fg = "#aebacf" }\n')  # fmt: skip
    theme = themes.resolve("pale")
    repaired = {repair.face: repair for repair in theme.repairs}
    # The theme wrote both colours of `dim`, and it is raised all the same,
    assert theme.faces["dim"] == {"fg": "#60687a"}
    assert repaired["dim"].kind == "text" and repaired["dim"].before == "#aebacf"
    assert repaired["dim"].ratio_after >= themes.TEXT_FLOOR
    # by the least blend: a hundredth less is under 4.5,
    nearer = themes.blend("#3b4252", "#aebacf", 0.67)
    assert themes.blend("#3b4252", "#aebacf", 0.68) == "#60687a"
    assert themes.contrast(nearer, "#e5e9f0") < themes.TEXT_FLOOR
    # while a face of the code or of the gutter is the theme's own to choose.
    assert theme.faces["comment"] == {"fg": "#aebacf"} and "comment" not in repaired
    assert theme.faces["gutter"] == {"fg": "#aebacf"} and "gutter" not in repaired
    low = {face: floor for face, _, floor in themes.check("pale").low}
    assert "dim" not in low and low["comment"] == themes.FACE_FLOOR


def test_a_face_of_text_is_raised_no_further_than_the_text_colour(directory: Path) -> None:
    # Solarized's body text is 4.13 to 1: a dim face may come up to it, not past it.
    write(directory, "soft", PLAIN.replace("#101010", "#fdf6e3").replace("#f0f0f0", "#657b83")
          + '[faces]\ndim = { fg = "#93a1a1" }\n')  # fmt: skip
    theme = themes.resolve("soft")
    assert theme.faces["dim"] == {"fg": "#657b83"}
    low = {face: (round(ratio, 2), floor) for face, ratio, floor in themes.check("soft").low}
    assert low["dim"] == (4.13, themes.TEXT_FLOOR)
    write(directory, "odd-list", PLAIN + '[check]\ntext = "dim"\n')
    with pytest.raises(themes.ThemeError, match="text is not a list"):
        themes.resolve("odd-list")


def test_a_background_from_base_under_the_themes_own_text_is_dropped(directory: Path) -> None:
    write(directory, "under", PLAIN + 'accent = "#eeeeee"\n[faces]\nbutton = "odd"\n'
          'odd = { fg = "#f0f0f0", bg = "#f0f0f1" }\ninput = { fg = "#111111" }\n')  # fmt: skip
    theme = themes.resolve("under")
    assert theme.faces["odd"] == {"fg": "#f0f0f0", "bg": "#f0f0f1"}  # its own, both: left
    write(directory, "base-bg", PLAIN + "[faces]\n")
    # `match-current` in base is the theme's bg on base's yellow: readable, so untouched.
    assert themes.resolve("base-bg").faces["match-current"] == {"fg": "#101010", "bg": "#cca700"}


def test_the_check_says_what_a_theme_leaves_unset(directory: Path) -> None:
    write(
        directory, "some", PLAIN + '[faces]\nkeyword = { fg = "#ff80ff" }\nmine = { fg = "fg" }\n'
    )
    report = themes.check("some")
    assert report.errors == [] and report.unknown == ["mine"]
    unset = dict(report.inherited)
    assert "keyword" not in unset and unset["string"] == "base"
    assert report.defaulted == list(themes.PRIMARIES)
    lines = themes.describe(report)
    assert any(line.startswith("colours left to base: red") for line in lines)
    assert any("faces that base does not have: mine" in line for line in lines)
    assert "not set: string (from base)" in themes.describe(report, verbose=True)


def test_a_file_changed_on_disk_is_read_again(directory: Path) -> None:
    write(directory, "plain", PLAIN)
    assert themes.resolve("plain").faces["default"]["bg"] == "#101010"
    (directory / "plain.toml").write_text(PLAIN.replace("#101010", "#202021") + "\n\n")
    assert themes.resolve("plain").faces["default"]["bg"] == "#202021"


def test_the_users_file_comes_before_one_of_the_same_name(directory: Path) -> None:
    write(directory, "dark", PLAIN)  # an extension's: before the package's own
    assert themes.resolve("dark").faces["default"]["bg"] == "#101010"
    mine = themes.user_directory()
    mine.mkdir(parents=True, exist_ok=True)
    try:
        (mine / "dark.toml").write_text(PLAIN.replace("#101010", "#000033"))
        themes.invalidate()
        assert themes.resolve("dark").faces["default"]["bg"] == "#000033"
        assert themes.catalogue()["dark"][0] == "user"
    finally:
        (mine / "dark.toml").unlink()
        themes.invalidate()


def test_colours() -> None:
    assert themes.contrast("#000000", "#ffffff") == pytest.approx(21.0)
    assert themes.contrast("#777777", "#ffffff") == pytest.approx(4.48, abs=0.01)
    assert themes.readable("#ffff00") == "#000000" and themes.readable("#000080") == "#ffffff"
    assert themes.blend("#ffffff", "#000000", 0.5) == "#808080"


def test_a_capture_with_dots_is_shown_in_the_face_of_its_longest_prefix() -> None:
    # (THEMES T10.)
    from rig.syntax.highlight import TREE_FACES, _from_tree, tree_face

    assert tree_face("function") == "function"
    assert tree_face("function.method.call") == "function"
    assert tree_face("string.escape") == "string.escape"
    assert tree_face("string.special.symbol") == "string"
    assert tree_face("comment.doc.block") == "comment.doc"
    assert tree_face("nothing.known") is None and tree_face("spell") is None
    found = _from_tree([(0, 4, "keyword.control", 0), (5, 9, "nonesuch", 1)], 0, 20)
    assert [(a, b, face) for a, b, face, _ in found] == [(0, 4, "keyword")]
    # Every face a capture can be shown in is one that every theme has.
    assert set(themes.raw("base").faces) >= TREE_FACES - {"bold", "italic"}


def test_a_theme_may_hold_its_text_to_more_contrast(directory: Path) -> None:
    # (A high contrast theme: doc/THEMES.md 17.)
    write(
        directory,
        "stark",
        PLAIN + 'red = "#ff5555"\n[check]\nfloor = 7.0\n[faces]\nkeyword = { fg = "red" }\n',
    )
    theme = themes.resolve("stark")
    assert theme.floor == 7.0
    low = {face: floor for face, _, floor in themes.check("stark").low}
    assert low.get("keyword") == 7.0  # 5.9 to 1: enough for another theme, not for this one
    write(directory, "starker", '[theme]\nextends = "stark"\n')
    assert themes.resolve("starker").floor == 7.0  # and so for what extends it
    write(directory, "wrong", PLAIN + '[check]\nfloor = "high"\n')
    with pytest.raises(themes.ThemeError, match="floor is not a number"):
        themes.resolve("wrong")
