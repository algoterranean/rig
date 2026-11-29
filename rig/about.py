"""What Rig says of itself (ALG-22): its version, the commit it is, whose
it is, and the notices of what is in it that is someone else's.

A frontend asks for this with `engine.about` and shows it in its About
dialog.  The engine answers for what the Python package holds: its own
licence, the themes that were ported from other projects, and the grammars
it can fetch.  What a frontend is built on (Electron, say) is the frontend's
to add.
"""

from __future__ import annotations

import platform
import re
import sys
import sysconfig
import tomllib
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any, cast

import rig

PACKAGE = Path(__file__).resolve().parent
# Written by the build (hatch_build.py): the commit a wheel was built from.
STAMP = PACKAGE / "_commit.txt"
THEMES = PACKAGE / "themes"
LICENCES = THEMES / "licences"

# Shown when the licence's own line cannot be read.
COPYRIGHT = "Copyright (c) algoterranean"

# The licences that are shipped once for every package under them.
SHARED = {
    "GPL-3.0-or-later": "GNU General Public License, version 3",
    "GPL-2.0-or-later": "GNU General Public License, version 2",
}


@dataclass
class Package:
    """A project that themes were ported from, as their `[source]` tables say."""

    name: str
    url: str
    licence: str
    copyright: list[str] = field(default_factory=list[str])
    themes: list[str] = field(default_factory=list[str])


def checkout() -> Path | None:
    """The top of the repository this code is run from, or None when it was
    installed.  The package's own parent is the only place looked at: an
    installed copy can lie inside a repository that is something else's."""
    top = PACKAGE.parent
    return top if (top / ".git").exists() and (top / "pyproject.toml").is_file() else None


async def commit() -> str:
    """The short hash of the commit this code is: the one its build wrote
    down, or else where the checkout it is run from is at.  "" when neither
    is known."""
    try:
        stamped = STAMP.read_text(encoding="utf-8").strip()
    except OSError:
        stamped = ""
    if stamped:
        return stamped
    top = checkout()
    if top is None:
        return ""
    from rig import git
    from rig.proc import ProcessError

    try:
        done = await git.git(top, "rev-parse", "--short", "HEAD")
    except OSError, ProcessError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def licence() -> str:
    """The text of Rig's own licence: the repository's `LICENSE`, or the
    copy an installed package keeps with its metadata."""
    top = checkout()
    if top is not None:
        try:
            return (top / "LICENSE").read_text(encoding="utf-8")
        except OSError:
            pass
    try:
        return metadata.distribution("rig").read_text("licenses/LICENSE") or ""
    except metadata.PackageNotFoundError:
        return ""


def copyright_line(text: str) -> str:
    """Whose Rig is, as the first copyright line of its licence has it."""
    found = re.search(r"^Copyright \(c\) .+$", text, flags=re.MULTILINE)
    return found.group(0).strip() if found else COPYRIGHT


def python() -> str:
    """The Python the engine runs on, as it is shown."""
    threads = " (free-threaded)" if sysconfig.get_config_var("Py_GIL_DISABLED") else ""
    return f"{platform.python_implementation()} {platform.python_version()}{threads}"


def _table(data: dict[str, Any], key: str) -> dict[str, Any]:
    value = data.get(key)
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def packages(directory: Path = THEMES) -> list[Package]:
    """The projects the themes in DIRECTORY were ported from, by name.  A
    theme that names no package is the editor's own and is not listed."""
    found: dict[str, Package] = {}
    for path in sorted(directory.glob("*.toml")):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
        except OSError, UnicodeDecodeError, tomllib.TOMLDecodeError:
            continue
        said = _table(data, "source")
        if not said.get("package"):
            continue
        name = str(said["package"])
        package = found.setdefault(
            name, Package(name, str(said.get("url", "")), str(said.get("licence", "")))
        )
        line = str(said.get("copyright", "")).strip()
        if line and line not in package.copyright:
            package.copyright.append(line)
        theme = _table(data, "theme")
        if not theme.get("abstract"):
            package.themes.append(str(theme.get("title") or path.stem))
    return [found[name] for name in sorted(found)]


def _section(title: str, text: str) -> dict[str, str]:
    return {"title": title, "text": text.strip("\n")}


def _themes(found: list[Package]) -> str:
    lines = [
        "The colour themes named below were ported from Emacs packages, or made",
        "from the themes of Visual Studio Code. Each is under the licence of the",
        "project it came from, and is a changed form of it: the colours are the",
        "project's, and the format and the faces they are given to are Rig's.",
        "The texts of those licences follow.",
    ]
    for package in found:
        lines += ["", f"{package.name} ({package.licence})"]
        if package.url:
            lines.append(package.url)
        lines += package.copyright
        if package.themes:
            lines.append("Themes: " + ", ".join(package.themes))
    return "\n".join(lines)


def _texts(found: list[Package], directory: Path) -> list[dict[str, str]]:
    """The licence of each package, once: its own notice where one is
    shipped, and else the text of the licence it names."""
    sections: list[dict[str, str]] = []
    seen: set[str] = set()
    for package in found:
        for stem in (package.name, package.licence):
            path = directory / f"{stem}.txt"
            if not path.is_file():
                continue
            if stem not in seen:
                seen.add(stem)
                title = SHARED.get(stem, f"{stem}: its licence")
                sections.append(_section(title, path.read_text(encoding="utf-8")))
            break
    # The shared texts are long: they go after the short notices.
    return sorted(sections, key=lambda section: section["title"] in SHARED.values())


def _grammars() -> str:
    from rig.syntax import grammars

    lines = [
        "These are not part of Rig and are not shipped with it. When a",
        "grammar is installed, its source is fetched from its own project, at",
        "the release below, and compiled on this machine. Each is under the",
        "licence that its project states.",
        "",
    ]
    try:
        pins = grammars.pins()
    except OSError, grammars.GrammarError, tomllib.TOMLDecodeError:
        return ""
    for name, pin in sorted(pins.items()):
        lines.append(f"{name} {pin.version}  {pin.url.split('/archive/')[0]}")
    return "\n".join(lines)


def notices() -> list[dict[str, str]]:
    """Every notice the engine has to show, in order: each a title and a text."""
    sections = [_section("Rig", licence())]
    found = packages()
    if found:
        sections.append(_section("Colour themes", _themes(found)))
        sections += _texts(found, LICENCES)
    listed = _grammars()
    if listed:
        sections.append(_section("Tree-sitter grammars", listed))
    return [section for section in sections if section["text"]]


async def describe() -> dict[str, Any]:
    """What `engine.about` answers."""
    return {
        "name": "Rig",
        "version": rig.__version__,
        "commit": await commit(),
        "copyright": copyright_line(licence()),
        "python": python(),
        "platform": sys.platform,
        "notices": notices(),
    }
