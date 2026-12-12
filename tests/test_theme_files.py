"""ALG-14: every theme that comes with the editor (doc/THEMES.md 10.2)."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from rig.display import themes

DATA = Path(__file__).parent / "data"
SHIPPED = sorted(path.stem for path in themes.BUILTIN.glob("*.toml"))
OFFERED = [name for name in SHIPPED if not themes.raw(name).abstract]
# Faces that are under the floor, and are meant to be: theme -> face -> why.
EXCEPTIONS: dict[str, dict[str, Any]] = tomllib.loads((DATA / "theme_contrast.toml").read_text())
LICENCES = themes.BUILTIN / "licences"


def test_the_editors_own_themes_are_there() -> None:
    assert {"base", "dark", "light"} <= set(SHIPPED)
    assert "base" not in OFFERED and {"dark", "light"} <= set(themes.names())


@pytest.mark.parametrize("name", OFFERED)
def test_a_shipped_theme_is_whole_and_can_be_read(name: str) -> None:
    report = themes.check(name)
    assert report.errors == []
    theme = themes.resolve(name)
    expected = themes.raw("base").faces
    assert set(expected) <= set(theme.faces)
    assert report.unknown == []  # a face base does not have is a misspelling here
    for face, attrs in theme.faces.items():
        for which in ("fg", "bg"):
            assert which not in attrs or themes.is_colour(attrs[which]), (face, which)
    # One that comes with the editor gives all its own hues and needs no
    # repair of a pair (T7); its faces of text to read may be raised to 4.5:1.
    assert [repair for repair in theme.repairs if repair.kind != "text"] == []
    low = {face: round(ratio, 2) for face, ratio, _ in report.low}
    allowed = EXCEPTIONS.get(name, {})
    assert set(low) == set(allowed), f"{name}: under the floor {low}, listed {sorted(allowed)}"
    for face, why in allowed.items():
        assert isinstance(why, str) and why, f"{name}.{face} needs its reason"


@pytest.mark.parametrize("name", SHIPPED)
def test_a_shipped_theme_says_its_licence_and_the_text_is_shipped(name: str) -> None:
    source = themes.raw(name).source
    licence = source.get("licence")
    assert isinstance(licence, str) and licence, f"{name} does not say its licence"
    if licence == "MIT" and "package" not in source:
        return  # the editor's own, under the repository's LICENSE
    package = str(source.get("package", ""))
    texts = [LICENCES / f"{licence}.txt", LICENCES / f"{package}.txt"]
    assert any(text.is_file() for text in texts), f"{name}: no text for {licence} is shipped"
    for key in ("package", "url", "author", "copyright", "ported"):
        assert source.get(key), f"{name}: [source] has no {key}"
    assert source.get("version") or source.get("commit"), f"{name}: no version or commit"


def test_dark_and_light_are_what_they_were_before_they_were_files() -> None:
    before = json.loads((DATA / "themes_before_files.json").read_text())
    for name, faces in before.items():
        theme = themes.resolve(name)
        # A face of text to read that was under 4.5:1 has been raised to it since.
        raised = {repair.face for repair in theme.repairs if repair.kind == "text"}
        for face in raised & set(faces):
            assert faces[face]["fg"] == next(r.before for r in theme.repairs if r.face == face)
        now = theme.faces
        assert {face: now[face] for face in faces if face not in raised} == {
            face: attrs for face, attrs in faces.items() if face not in raised
        }
