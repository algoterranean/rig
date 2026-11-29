"""What Rig says of itself (ALG-22): `rig.about` and `engine.about`."""

from __future__ import annotations

import asyncio
import os
import subprocess
from pathlib import Path

import pytest

import rig
from rig import about
from rig.testing.client import Client

GIT_ENV = {
    "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
}  # fmt: skip


def run_git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True, capture_output=True, text=True, env={**os.environ, **GIT_ENV},
    )  # fmt: skip
    return done.stdout.strip()


def theme(directory: Path, name: str, body: str) -> None:
    (directory / f"{name}.toml").write_text(body, encoding="utf-8")


SOURCE = """
[theme]
title = "{title}"
{extra}
[source]
package = "{package}"
url = "https://example.invalid/{package}"
copyright = "{copyright}"
licence = "{licence}"
"""


# -- the packages the themes came from ----------------------------------------------------


def test_packages_are_grouped_and_the_editors_own_themes_are_left_out(tmp_path: Path) -> None:
    def write(
        name: str, title: str, package: str, copyright: str, licence: str, extra: str = ""
    ) -> None:
        text = SOURCE.format(
            title=title, package=package, copyright=copyright, licence=licence, extra=extra
        )
        theme(tmp_path, name, text)

    write("b-two", "B Two", "b-themes", "Copyright (c) 2020 B", "MIT")
    write("b-one", "B One", "b-themes", "Copyright (c) 2020 B", "MIT")
    write("b-old", "B Old", "b-themes", "Copyright (c) 2019 B", "MIT")
    write("b-base", "B Base", "b-themes", "Copyright (c) 2020 B", "MIT", extra="abstract = true")
    write("a-theme", "A", "a-theme", "Copyright (C) 2011 A", "GPL-3.0-or-later")
    theme(tmp_path, "dark", '[theme]\ntitle = "Dark"\n[source]\nlicence = "MIT"\n')
    theme(tmp_path, "plain", '[theme]\ntitle = "Plain"\n')
    theme(tmp_path, "broken", "this is not = = toml")

    found = about.packages(tmp_path)

    assert [p.name for p in found] == ["a-theme", "b-themes"]
    a, b = found
    assert (a.licence, a.url, a.themes) == (
        "GPL-3.0-or-later",
        "https://example.invalid/a-theme",
        ["A"],
    )
    # Each distinct copyright line once, in the order of the files; a theme that only
    # others extend is not named.
    assert b.copyright == ["Copyright (c) 2020 B", "Copyright (c) 2019 B"]
    assert b.themes == ["B Old", "B One", "B Two"]


def test_every_shipped_package_is_named_with_its_licence() -> None:
    found = about.packages()
    names = {p.name for p in found}
    assert {"doom-themes", "modus-themes", "cyberpunk-theme", "vscode"} <= names
    for package in found:
        assert package.licence and package.url and package.copyright and package.themes, (
            package.name
        )
    doom = next(p for p in found if p.name == "doom-themes")
    assert "Doom One" in doom.themes and "Doom Base" not in doom.themes


# -- the notices ----------------------------------------------------------------------


def test_the_notices_begin_with_rig_own_licence() -> None:
    first = about.notices()[0]
    assert first["title"] == "Rig"
    assert "MIT License" in first["text"] and "algoterranean" in first["text"]


def test_the_notices_name_every_package_and_show_every_shipped_licence() -> None:
    sections = about.notices()
    themes = next(s["text"] for s in sections if s["title"] == "Colour themes")
    for package in about.packages():
        assert f"{package.name} ({package.licence})" in themes
        assert all(line in themes for line in package.copyright)
    texts = [s["text"] for s in sections]
    shipped = sorted(about.LICENCES.glob("*.txt"))
    assert len(shipped) >= 7
    for path in shipped:
        assert path.read_text(encoding="utf-8").strip("\n") in texts, f"{path.name} is not shown"
    titles = [s["title"] for s in sections]
    assert "GNU General Public License, version 3" in titles
    assert "GNU General Public License, version 2" in titles
    assert len(titles) == len(set(titles))


def test_the_notices_say_the_grammars_are_not_shipped() -> None:
    grammars = next(s["text"] for s in about.notices() if s["title"] == "Tree-sitter grammars")
    assert "not shipped" in grammars
    assert "https://github.com/tree-sitter/tree-sitter-python" in grammars
    assert "/archive/" not in grammars


def test_the_copyright_line_is_the_licences() -> None:
    assert about.copyright_line(about.licence()) == "Copyright (c) 2026 algoterranean"
    assert about.copyright_line("no such line here") == about.COPYRIGHT


# -- the commit -----------------------------------------------------------------------


def checkout_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A repository with a package directory in it, which `about` takes for its own."""
    top = tmp_path / "top"
    package = top / "rig"
    package.mkdir(parents=True)
    (top / "pyproject.toml").write_text("[project]\n")
    run_git(top, "init", "-q", "-b", "main")
    run_git(top, "add", ".")
    run_git(top, "commit", "-q", "-m", "first")
    monkeypatch.setattr(about, "PACKAGE", package)
    monkeypatch.setattr(about, "STAMP", package / "_commit.txt")
    return top


def test_the_commit_of_a_checkout_is_its_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    top = checkout_at(tmp_path, monkeypatch)
    head = run_git(top, "rev-parse", "--short", "HEAD")
    assert head and asyncio.run(about.commit()) == head


def test_the_commit_a_build_wrote_down_comes_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    top = checkout_at(tmp_path, monkeypatch)
    (top / "rig" / "_commit.txt").write_text("abc1234\n")
    assert asyncio.run(about.commit()) == "abc1234"


def test_an_installed_copy_does_not_take_the_commit_of_what_is_around_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # As in a virtual environment kept inside some project's repository.
    top = checkout_at(tmp_path, monkeypatch)
    package = top / ".venv" / "site-packages" / "rig"
    package.mkdir(parents=True)
    monkeypatch.setattr(about, "PACKAGE", package)
    monkeypatch.setattr(about, "STAMP", package / "_commit.txt")
    assert about.checkout() is None
    assert asyncio.run(about.commit()) == ""


# -- over RPC -------------------------------------------------------------------------


def test_engine_about(client: Client) -> None:
    said = client.call("engine.about")
    assert said["name"] == "Rig"
    assert said["version"] == rig.__version__
    assert said["copyright"] == "Copyright (c) 2026 algoterranean"
    assert "Python" in said["python"]
    here = run_git(Path(__file__).parent, "rev-parse", "--short", "HEAD")
    assert said["commit"] == here
    assert said["notices"][0]["title"] == "Rig"
    assert all(set(section) == {"title", "text"} and section["text"] for section in said["notices"])
