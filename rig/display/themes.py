"""Themes as files (doc/THEMES.md): a palette, and faces in terms of it.

A theme is `<name>.toml` in the package's `themes` directory, in an
extension's, or in the user's.  It extends another, and in the end `base`,
which lists every face.  Nothing here knows of an editor: `FaceTable` asks
`resolve` for a theme's faces, and `rig.std.appearance` listens to
`changed`.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from rig import paths
from rig.display import faces as faces_module
from rig.display.faces import Attrs
from rig.hooks import Hook

# The theme every other extends, directly or not (THEMES T5).
ROOT = "base"
APPEARANCES = ("dark", "light")
MAX_DEPTH = 8
MAX_SIZE = 1 << 20
# Under this, a pair of colours that came from two sources is repaired (T7).
REPAIR_FLOOR = 3.0
# What the check asks of the text of `default`, and of every other face.
DEFAULT_FLOOR = 4.5
FACE_FLOOR = 3.0
# What the faces of `[check] text`, which draw text to read, are held and
# repaired to, in every theme (WCAG 2.2, 1.4.3; doc/CONSISTENCY.md stage 6).
TEXT_FLOOR = 4.5
# The colours of the standard palette that `base` has a dark and a light set of.
PRIMARIES = ("red", "orange", "yellow", "green", "cyan", "blue", "magenta")
FUNCTIONS = ("blend", "darken", "lighten", "contrast", "legible")
BUILTIN = Path(__file__).resolve().parent.parent / "themes"

# What the value of each attribute of a face may be (ENGINE 4.3).  One not
# listed is text.
_VALUES: dict[str, tuple[type, ...]] = {
    "size": (int, float, str),
    "line_height": (int, float),
    "weight": (str, int),
    "underline": (bool, str),
    "strike": (bool,),
    "box": (bool, str),
    "pointer": (bool,),
}
_KINDS: dict[type, str] = {str: "text", int: "a number", float: "a number", bool: "true or false"}

_HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")
_CALL = re.compile(r"([a-z]+)\((.*)\)\Z", re.DOTALL)


class ThemeError(Exception):
    """What is wrong with a theme, said for whoever wrote it."""


class NoTheme(ThemeError):
    """There is no theme of that name."""


@dataclass
class Raw:
    """A theme as it was written: one file, or one call of `define_theme`."""

    name: str
    origin: str  # "rig", "user", "code", or the extension it is from
    path: Path | None = None
    title: str = ""
    family: str = ""
    appearance: str | None = None
    extends: str | None = None
    abstract: bool = False
    source: dict[str, Any] = field(default_factory=dict[str, Any])
    palette: dict[str, str] = field(default_factory=dict[str, str])
    palette_for: dict[str, dict[str, str]] = field(default_factory=dict[str, dict[str, str]])
    faces: dict[str, Attrs | str] = field(default_factory=dict[str, "Attrs | str"])
    not_text: list[str] = field(default_factory=list[str])
    # Faces that draw text to read, held to TEXT_FLOOR.
    text: list[str] = field(default_factory=list[str])
    # Face -> the face whose ground it is drawn on, where that is not the text's.
    drawn_on: dict[str, str] = field(default_factory=dict[str, str])
    # The contrast its text is held to, where that is more than the usual.
    floor: float | None = None
    # A theme made in code: a colour that is not one of ours is passed on as it is.
    lenient: bool = False


@dataclass
class Repair:
    """A pair of colours that could not be read, and what was done (T7)."""

    face: str
    attribute: str
    before: str
    after: str | None  # None: the attribute was dropped
    ratio_before: float
    ratio_after: float
    # "pair": two colours from two sources (T7); "text": a face of `[check] text`
    # under TEXT_FLOOR, which every theme, ported or not, has repaired.
    kind: str = "pair"


@dataclass
class Theme:
    """A theme worked out (THEMES 4.4)."""

    name: str
    title: str
    family: str
    appearance: str
    origin: str
    path: Path | None
    source: dict[str, Any]
    faces: dict[str, Attrs]
    palette: dict[str, str]
    # Face -> the theme of the chain that gave it.
    set_by: dict[str, str]
    chain: list[str]
    # The primaries of the palette that were left to `base`.
    defaulted: list[str]
    repairs: list[Repair]
    not_text: frozenset[str]
    drawn_on: dict[str, str]
    floor: float | None = None
    text: frozenset[str] = frozenset()
    stamps: tuple[tuple[Path, tuple[int, int] | None], ...] = ()


@dataclass
class Info:
    """What the chooser says of a theme, known without working it out."""

    name: str
    title: str
    family: str
    appearance: str
    origin: str
    path: Path | None
    abstract: bool
    error: str = ""


@dataclass
class Report:
    """What the check found in one theme (THEMES 10.1)."""

    name: str
    errors: list[str] = field(default_factory=list[str])
    defaulted: list[str] = field(default_factory=list[str])
    # (face, the theme its value came from), for each face the theme does not set itself.
    inherited: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])
    unknown: list[str] = field(default_factory=list[str])
    repairs: list[Repair] = field(default_factory=list[Repair])
    # (face, its contrast, the floor)
    low: list[tuple[str, float, float]] = field(default_factory=list[tuple[str, float, float]])


# -- state that evaluating this module again must keep ------------------------------------

# Directories of themes that extensions and the user's code added: path -> whose.
_directories: dict[Path, str] = globals().get("_directories", {})
_raw_cache: dict[Path, tuple[tuple[int, int], Raw | ThemeError]] = globals().get("_raw_cache", {})
_listings: dict[Path, tuple[int, dict[str, Path]]] = globals().get("_listings", {})
_resolved: dict[str, Theme] = globals().get("_resolved", {})

changed: Hook = globals().get("changed") or Hook(
    "themes_changed",
    "Run when the themes there are, or what one of them says, may have changed.",
)


# -- colours ------------------------------------------------------------------------------


def is_colour(value: Any) -> bool:
    """Whether VALUE is a colour as a theme's faces have them once worked out."""
    return isinstance(value, str) and _HEX.match(value) is not None


def _channels(colour: str) -> tuple[int, int, int]:
    return int(colour[1:3], 16), int(colour[3:5], 16), int(colour[5:7], 16)


def blend(a: str, b: str, t: float) -> str:
    """T of A and the rest of B, each channel in sRGB.  It is `doom-blend`."""
    mixed = (round(x * t + y * (1 - t)) for x, y in zip(_channels(a), _channels(b), strict=True))
    return "#{:02x}{:02x}{:02x}".format(*mixed)


def luminance(colour: str) -> float:
    """The relative luminance of COLOUR (WCAG 2)."""

    def linear(channel: int) -> float:
        c = channel / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in _channels(colour))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    """The contrast of two colours, from 1 to 21 (WCAG 2)."""
    la, lb = luminance(a), luminance(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def readable(colour: str) -> str:
    """Black or white, whichever is read better on COLOUR."""
    black, white = "#000000", "#ffffff"
    return black if contrast(black, colour) >= contrast(white, colour) else white


def _arguments(text: str) -> list[str]:
    """TEXT split at the commas that are in no bracket."""
    parts: list[str] = []
    depth = 0
    start = 0
    for index, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif ch == "," and depth == 0:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return parts


class _Palette:
    """The merged palette of a chain, each entry worked out when it is asked for."""

    def __init__(self) -> None:
        # Name -> (what was written, whether a theme other than `base` wrote it).
        self.entries: dict[str, tuple[str, bool]] = {}
        self._values: dict[str, tuple[str, bool]] = {}
        self._busy: list[str] = []

    def value(self, name: str) -> tuple[str, bool]:
        found = self._values.get(name)
        if found is not None:
            return found
        if name not in self.entries:
            raise ThemeError(f"there is no colour called {name!r} in the palette")
        if name in self._busy:
            loop = " -> ".join([*self._busy[self._busy.index(name) :], name])
            raise ThemeError(f"the palette goes round in a circle: {loop}")
        self._busy.append(name)
        try:
            text, own = self.entries[name]
            colour, from_own = self.evaluate(text, own)
        finally:
            self._busy.pop()
        self._values[name] = (colour, own or from_own)
        return self._values[name]

    def evaluate(self, text: str, own: bool) -> tuple[str, bool]:
        """(the colour TEXT says, whether any of it is the theme's own).

        OWN is whether TEXT itself was written by a theme other than `base`,
        which is what a colour written out in full takes after."""
        text = text.strip()
        if _HEX.match(text):
            return text.lower(), own
        call = _CALL.match(text)
        if call is not None and call.group(1) in FUNCTIONS and text not in self.entries:
            return self._call(call.group(1), _arguments(call.group(2)), own)
        if text.startswith("#"):
            raise ThemeError(f"{text!r} is not a colour: a colour is # and six hex digits")
        return self.value(text)

    def _call(self, name: str, arguments: list[str], own: bool) -> tuple[str, bool]:
        wanted = {"blend": 3, "darken": 2, "lighten": 2, "contrast": 1, "legible": 3}[name]
        if len(arguments) != wanted:
            raise ThemeError(f"{name} takes {wanted} arguments, not {len(arguments)}")
        if name == "contrast":
            colour, from_own = self.evaluate(arguments[0], own)
            return readable(colour), from_own
        if name == "legible":
            # The first colour where it can be read on the second; else the third.
            colour, colour_own = self.evaluate(arguments[0], own)
            ground, _ = self.evaluate(arguments[1], own)
            if contrast(colour, ground) >= REPAIR_FLOOR:
                return colour, colour_own
            return self.evaluate(arguments[2], own)
        try:
            amount = float(arguments[-1])
        except ValueError:
            raise ThemeError(f"{arguments[-1]!r} is not a number, in {name}") from None
        if not 0 <= amount <= 1:
            raise ThemeError(f"{name}: {amount} is not between 0 and 1")
        first, first_own = self.evaluate(arguments[0], own)
        if name == "blend":
            second, second_own = self.evaluate(arguments[1], own)
            return blend(first, second, amount), first_own or second_own
        return blend("#000000" if name == "darken" else "#ffffff", first, amount), first_own


# -- reading ------------------------------------------------------------------------------


def _table(data: dict[str, Any], key: str, where: Path) -> dict[str, Any]:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ThemeError(f"{where}: [{key}] is not a table")
    return cast(dict[str, Any], value)


def _colours(table: dict[str, Any], key: str, where: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for name, value in table.items():
        if not isinstance(value, str):
            raise ThemeError(f"{where}: [{key}] {name} is not a colour")
        out[name] = value
    return out


def check_faces(given: dict[str, Any], where: str) -> dict[str, Attrs | str]:
    """GIVEN as the faces of a theme, or ThemeError saying what is not one."""
    out: dict[str, Attrs | str] = {}
    for face, spec in given.items():
        if isinstance(spec, str):
            out[face] = spec
            continue
        if not isinstance(spec, dict):
            raise ThemeError(f"{where}: the face {face} is neither a table nor a face's name")
        attrs = cast(Attrs, spec)
        unknown = set(attrs) - faces_module.ATTRIBUTES
        if unknown:
            raise ThemeError(f"{where}: unknown face attributes in {face}: {sorted(unknown)}")
        for which in ("fg", "bg"):
            if which in attrs and not isinstance(attrs[which], str):
                raise ThemeError(f"{where}: {face}.{which} is not a colour")
        for attribute, value in attrs.items():
            # Only what a frontend can be sent: TOML has dates and tables too.
            wanted = _VALUES.get(attribute, (str,))
            if not isinstance(value, wanted) or (isinstance(value, bool) and bool not in wanted):
                kinds = " or ".join(_KINDS[kind] for kind in wanted)
                raise ThemeError(f"{where}: {face}.{attribute} must be {kinds}, not {value!r}")
        out[face] = dict(attrs)
    return out


def parse(text: str, name: str, origin: str, path: Path) -> Raw:
    """The theme NAME, written as TEXT in the file PATH."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ThemeError(f"{path}: {exc}") from None
    known = {"theme", "source", "palette", "palette-dark", "palette-light", "faces", "check"}
    extra = sorted(set(data) - known)
    if extra:
        raise ThemeError(f"{path}: unknown table {extra[0]}")
    about = _table(data, "theme", path)
    extra = sorted(set(about) - {"title", "family", "appearance", "extends", "abstract"})
    if extra:
        raise ThemeError(f"{path}: [theme] has no key {extra[0]}")
    appearance = about.get("appearance")
    if appearance is not None and appearance not in APPEARANCES:
        raise ThemeError(f'{path}: appearance must be "dark" or "light", not {appearance!r}')
    extends = about.get("extends", None if name == ROOT else ROOT)
    if extends is not None and (not isinstance(extends, str) or not extends):
        raise ThemeError(f"{path}: extends must be a theme's name")
    if name == ROOT:
        extends = None
    title = about.get("title", name)
    family = about.get("family", title)
    abstract = about.get("abstract", False)
    if not isinstance(title, str) or not isinstance(family, str) or not isinstance(abstract, bool):
        raise ThemeError(f"{path}: [theme] title and family are text; abstract is true or false")
    checks = _table(data, "check", path)
    not_text = checks.get("not-text", [])
    if not isinstance(not_text, list):
        raise ThemeError(f"{path}: [check] not-text is not a list")
    text = checks.get("text", [])
    if not isinstance(text, list):
        raise ThemeError(f"{path}: [check] text is not a list")
    drawn_on = checks.get("on", {})
    if not isinstance(drawn_on, dict):
        raise ThemeError(f"{path}: [check] on is not a table")
    floor = checks.get("floor")
    if floor is not None and (isinstance(floor, bool) or not isinstance(floor, (int, float))):
        raise ThemeError(f"{path}: [check] floor is not a number")
    return Raw(
        name=name,
        origin=origin,
        path=path,
        title=title,
        family=family,
        appearance=appearance,
        extends=extends,
        abstract=abstract,
        source=_table(data, "source", path),
        palette=_colours(_table(data, "palette", path), "palette", path),
        palette_for={
            which: _colours(_table(data, f"palette-{which}", path), f"palette-{which}", path)
            for which in APPEARANCES
        },
        faces=check_faces(_table(data, "faces", path), str(path)),
        not_text=[str(face) for face in cast(list[Any], not_text)],
        text=[str(face) for face in cast(list[Any], text)],
        drawn_on={str(k): str(v) for k, v in cast(dict[Any, Any], drawn_on).items()},
        floor=float(floor) if floor is not None else None,
    )


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        status = path.stat()
    except OSError:
        return None
    return status.st_mtime_ns, status.st_size


def _read(path: Path, name: str, origin: str) -> Raw:
    stamp = _stamp(path)
    if stamp is None:
        raise NoTheme(f"There is no theme called {name}")
    kept = _raw_cache.get(path)
    if kept is None or kept[0] != stamp:
        found: Raw | ThemeError
        try:
            if stamp[1] > MAX_SIZE:
                raise ThemeError(f"{path}: too large to be a theme")
            found = parse(path.read_text(encoding="utf-8"), name, origin, path)
        except ThemeError as exc:
            found = exc
        except (OSError, UnicodeDecodeError) as exc:
            found = ThemeError(f"{path}: {exc}")
        kept = _raw_cache[path] = (stamp, found)
    if isinstance(kept[1], ThemeError):
        raise kept[1]
    return kept[1]


# -- the catalogue ------------------------------------------------------------------------


def user_directory() -> Path:
    """Where a person's own themes go."""
    return paths.config_dir() / "themes"


def directories() -> list[tuple[Path, str]]:
    """Every directory themes are looked for in, with whose it is.  A name in
    more than one is taken from the last that has it (THEMES T2)."""
    return [(BUILTIN, "rig"), *_directories.items(), (user_directory(), "user")]


def _listing(directory: Path) -> dict[str, Path]:
    try:
        modified = directory.stat().st_mtime_ns
    except OSError:
        _listings.pop(directory, None)
        return {}
    kept = _listings.get(directory)
    if kept is None or kept[0] != modified:
        try:
            found = {
                entry.stem: entry
                for entry in sorted(directory.iterdir())
                if entry.suffix == ".toml" and entry.is_file() and not entry.name.startswith(".")
            }
        except OSError:
            found = {}
        kept = _listings[directory] = (modified, found)
    return kept[1]


def catalogue() -> dict[str, tuple[str, Path | None]]:
    """Every theme there is: name -> (whose it is, the file it is read from).
    No file is read.  One made in code comes before a file of the same name."""
    found: dict[str, tuple[str, Path | None]] = {}
    for directory, origin in directories():
        for name, path in _listing(directory).items():
            found[name] = (origin, path)
    for name in faces_module.themes:
        found[name] = ("code", None)
    return found


def exists(name: str) -> bool:
    return name in faces_module.themes or any(
        name in _listing(directory) for directory, _ in directories()
    )


def raw(name: str) -> Raw:
    """The theme NAME as it was written."""
    made = faces_module.themes.get(name)
    if made is not None:
        return made
    entry = catalogue().get(name)
    if entry is None or entry[1] is None:
        raise NoTheme(f"There is no theme called {name}")
    return _read(entry[1], name, entry[0])


def _chain(name: str) -> list[Raw]:
    """NAME and what it extends, as far as `base`."""
    chain: list[Raw] = []
    current: str | None = name
    while current is not None:
        if any(link.name == current for link in chain):
            loop = " -> ".join([*(link.name for link in chain), current])
            raise ThemeError(f"the theme {name} extends itself: {loop}")
        if len(chain) >= MAX_DEPTH:
            raise ThemeError(f"the theme {name} extends more than {MAX_DEPTH} themes deep")
        try:
            link = raw(current)
        except NoTheme:
            if not chain:
                raise
            raise ThemeError(
                f"the theme {chain[-1].name} extends {current}, and there is no such theme"
            ) from None
        chain.append(link)
        current = link.extends
    return chain


def info(name: str) -> Info:
    """What is said of NAME where themes are chosen.  One that cannot be read
    is still described, with what is wrong with it."""
    origin, path = catalogue().get(name, ("", None))
    try:
        chain = _chain(name)
    except NoTheme:
        raise
    except ThemeError as exc:
        return Info(name, name, name, "dark", origin, path, False, str(exc))
    first = chain[0]
    appearance = next((link.appearance for link in chain if link.appearance), None)
    return Info(
        name,
        first.title or name,
        first.family or first.title or name,
        appearance or "dark",
        first.origin,
        first.path,
        first.abstract,
        "" if appearance else f"the theme {name} does not say whether it is dark or light",
    )


def listed() -> list[Info]:
    """The themes that can be chosen, in the order they are offered: by
    family, a family's dark ones before its light ones, then by name."""
    found = [info(name) for name in catalogue()]
    shown = [item for item in found if not item.abstract]
    return sorted(shown, key=lambda item: (item.family.lower(), item.appearance, item.name))


def names() -> list[str]:
    """The names of the themes that can be chosen, in the order of `listed`."""
    return [item.name for item in listed()]


# -- working one out ----------------------------------------------------------------------


def _stamps(chain: list[Raw]) -> tuple[tuple[Path, tuple[int, int] | None], ...]:
    return tuple((link.path, _stamp(link.path)) for link in chain if link.path is not None)


def resolve(name: str) -> Theme:
    """The theme NAME worked out, or ThemeError saying why it cannot be."""
    kept = _resolved.get(name)
    if kept is not None and all(_stamp(path) == stamp for path, stamp in kept.stamps):
        if catalogue().get(name, ("", None))[1] == kept.path:
            return kept
    try:
        chain = _chain(name)
        theme = _work_out(chain)
    except NoTheme:
        raise
    except ThemeError as exc:
        where = catalogue().get(name, ("", None))[1]
        said = str(exc)
        if where is not None and str(where) not in said:
            said = f"{where}: {said}"
        raise ThemeError(said) from None
    theme.stamps = _stamps(chain)
    _resolved[name] = theme
    return theme


def _work_out(chain: list[Raw]) -> Theme:
    first = chain[0]
    appearance = next((link.appearance for link in chain if link.appearance), None)
    if appearance is None:
        raise ThemeError(f"the theme {first.name} does not say whether it is dark or light")
    lenient = any(link.lenient for link in chain)

    palette = _Palette()
    given: set[str] = set()
    for link in reversed(chain):
        own = link.name != ROOT
        for table in (link.palette, link.palette_for.get(appearance, {})):
            for key, text in table.items():
                palette.entries[key] = (text, own)
                if own:
                    given.add(key)
    for required in ("bg", "fg"):
        if required not in given and not lenient:
            raise ThemeError(f"the palette of {first.name} gives no {required}")
    values: dict[str, str] = {}
    for key in palette.entries:
        try:
            values[key] = palette.value(key)[0]
        except ThemeError as exc:
            raise ThemeError(f"palette entry {key}: {exc}") from None

    # The faces, each from the outermost theme of the chain that has it.
    written: dict[str, tuple[Attrs | str, Raw]] = {}
    for link in reversed(chain):
        for face, spec in link.faces.items():
            written[face] = (spec, link)

    def followed(face: str, seen: tuple[str, ...] = ()) -> tuple[Attrs, Raw]:
        if face in seen:
            raise ThemeError(f"the faces go round in a circle: {' -> '.join([*seen, face])}")
        if face not in written:
            raise ThemeError(f"the face {seen[-1]} is given as {face}, and there is no such face")
        spec, link = written[face]
        if isinstance(spec, str):
            return followed(spec, (*seen, face))
        return spec, link

    faces: dict[str, Attrs] = {}
    own_colours: dict[str, dict[str, bool]] = {}
    for face in written:
        spec, link = followed(face)
        attrs: Attrs = {}
        owns: dict[str, bool] = {}
        for attribute, value in spec.items():
            if attribute in ("underline", "box") and isinstance(value, str):
                # The colour of the line, written as any colour is.
                try:
                    attrs[attribute] = palette.evaluate(value, link.name != ROOT)[0]
                except ThemeError as exc:
                    if not link.lenient:
                        raise ThemeError(f"face {face}, {attribute}: {exc}") from None
                    attrs[attribute] = value
                continue
            if attribute not in ("fg", "bg"):
                attrs[attribute] = value
                continue
            try:
                colour, from_own = palette.evaluate(value, link.name != ROOT)
            except ThemeError as exc:
                if not link.lenient:
                    raise ThemeError(f"face {face}, {attribute}: {exc}") from None
                colour, from_own = value, True  # as `define_theme` always passed it
            attrs[attribute] = colour
            owns[attribute] = from_own or link.name != ROOT
        faces[face] = attrs
        own_colours[face] = owns

    not_text = frozenset(face for link in chain for face in link.not_text)
    drawn_on: dict[str, str] = {}
    for link in reversed(chain):
        drawn_on.update(link.drawn_on)
    text = frozenset(face for link in chain for face in link.text) - not_text
    repairs = _repair(faces, own_colours, values, not_text, drawn_on)
    repairs += _hold_text(faces, text, drawn_on)
    return Theme(
        name=first.name,
        title=first.title or first.name,
        family=first.family or first.title or first.name,
        appearance=appearance,
        origin=first.origin,
        path=first.path,
        source=dict(first.source),
        faces=faces,
        palette=values,
        set_by={face: link.name for face, (_, link) in written.items()},
        chain=[link.name for link in chain],
        defaulted=[key for key in PRIMARIES if key not in given],
        repairs=repairs,
        not_text=not_text,
        text=text,
        drawn_on=drawn_on,
        floor=next((link.floor for link in chain if link.floor is not None), None),
    )


def background_of(
    faces: dict[str, Attrs], face: str, drawn_on: dict[str, str] | None = None
) -> str | None:
    """What the text of FACE is drawn on: its own background; or that of the
    face it is drawn on (the modeline's, for a buffer's name there), where
    DRAWN_ON says it is drawn on one; or the default's."""
    over = (drawn_on or {}).get(face)
    grounds = [faces.get(face, {}).get("bg")]
    if over is not None:
        grounds.append(faces.get(over, {}).get("bg"))
    grounds.append(faces.get("default", {}).get("bg"))
    for candidate in grounds:
        if is_colour(candidate):
            return cast(str, candidate)
    return None


def _repair(
    faces: dict[str, Attrs],
    own: dict[str, dict[str, bool]],
    palette: dict[str, str],
    not_text: frozenset[str],
    drawn_on: dict[str, str],
) -> list[Repair]:
    """Put right each pair that cannot be read and that the theme did not
    itself write both of (THEMES T7)."""
    repairs: list[Repair] = []
    choices = [palette[key] for key in ("fg", "bg") if is_colour(palette.get(key))]
    for face, attrs in faces.items():
        if face in not_text or not is_colour(attrs.get("fg")):
            continue
        behind = background_of(faces, face, drawn_on)
        if behind is None:
            continue
        before = contrast(attrs["fg"], behind)
        if before >= REPAIR_FLOOR:
            continue
        if not own[face].get("fg", True) and choices:
            better = max(choices, key=lambda colour, on=behind: contrast(colour, on))
            if contrast(better, behind) > before:
                repairs.append(
                    Repair(face, "fg", attrs["fg"], better, before, contrast(better, behind))
                )
                attrs["fg"] = better
        elif "bg" in attrs and not own[face].get("bg", True):
            dropped = attrs.pop("bg")
            under = background_of(faces, face, drawn_on)
            after = contrast(attrs["fg"], under) if under is not None else before
            repairs.append(Repair(face, "bg", dropped, None, before, after))
    return repairs


def toward_legible(colour: str, ground: str, toward: str, floor: float) -> str:
    """COLOUR blended toward TOWARD by the least amount, in hundredths, that
    makes it FLOOR to 1 on GROUND; TOWARD itself where nothing short of it is."""
    for step in range(1, 100):
        mixed = blend(toward, colour, step / 100)
        if contrast(mixed, ground) >= floor:
            return mixed
    return toward


def _hold_text(
    faces: dict[str, Attrs], text: frozenset[str], drawn_on: dict[str, str]
) -> list[Repair]:
    """Bring each face of TEXT that is under TEXT_FLOOR up to it, toward the
    theme's text colour, or toward its ground where the face is drawn on a
    ground that the text colour is not legible on (doc/CONSISTENCY.md stage 6)."""
    default = faces.get("default", {})
    ends = [cast(str, default[key]) for key in ("fg", "bg") if is_colour(default.get(key))]
    repairs: list[Repair] = []
    for face in sorted(text):
        attrs = faces.get(face)
        if attrs is None or not is_colour(attrs.get("fg")) or not ends:
            continue
        behind = background_of(faces, face, drawn_on)
        if behind is None:
            continue
        before = contrast(attrs["fg"], behind)
        if before >= TEXT_FLOOR:
            continue
        toward = max(ends, key=lambda end, on=behind: contrast(end, on))
        better = toward_legible(attrs["fg"], behind, toward, TEXT_FLOOR)
        after = contrast(better, behind)
        if after <= before:
            continue
        repairs.append(Repair(face, "fg", attrs["fg"], better, before, after, "text"))
        attrs["fg"] = better
    return repairs


# -- the check ----------------------------------------------------------------------------


def check(name: str) -> Report:
    """What there is to say of the theme NAME (THEMES 10.1)."""
    report = Report(name)
    try:
        theme = resolve(name)
        expected = raw(ROOT).faces
    except ThemeError as exc:
        report.errors.append(str(exc))
        return report
    report.defaulted = list(theme.defaulted)
    report.repairs = list(theme.repairs)
    for face in expected:
        by = theme.set_by.get(face, ROOT)
        if by != name:
            report.inherited.append((face, by))
    report.unknown = sorted(face for face in theme.faces if face not in expected)
    for face, attrs in theme.faces.items():
        if face in theme.not_text or not is_colour(attrs.get("fg")):
            continue
        behind = background_of(theme.faces, face, theme.drawn_on)
        if behind is None:
            continue
        floor = DEFAULT_FLOOR if face == "default" else FACE_FLOOR
        if face in theme.text:
            floor = TEXT_FLOOR
        if theme.floor is not None:
            floor = max(floor, theme.floor)  # a high contrast theme: every text
        ratio = contrast(attrs["fg"], behind)
        if ratio < floor:
            report.low.append((face, ratio, floor))
    return report


def describe(report: Report, *, verbose: bool = False) -> list[str]:
    """REPORT as lines of text."""
    lines: list[str] = []
    for error in report.errors:
        lines.append(f"error: {error}")
    if report.defaulted:
        lines.append(f"colours left to {ROOT}: {', '.join(report.defaulted)}")
    for repair in report.repairs:
        after = "dropped" if repair.after is None else f"now {repair.after}"
        lines.append(
            f"repaired: {repair.face}.{repair.attribute} was {repair.before} "
            f"({repair.ratio_before:.2f} to 1), {after} ({repair.ratio_after:.2f} to 1)"
        )
    for face, ratio, floor in report.low:
        lines.append(f"low contrast: {face} is {ratio:.2f} to 1, under {floor:g}")
    if report.unknown:
        lines.append(f"faces that {ROOT} does not have: {', '.join(report.unknown)}")
    if report.inherited:
        if verbose:
            for face, by in report.inherited:
                lines.append(f"not set: {face} (from {by})")
        else:
            from_root = sum(1 for _, by in report.inherited if by == ROOT)
            others = len(report.inherited) - from_root
            lines.append(
                f"faces it does not set itself: {len(report.inherited)} "
                f"({from_root} from {ROOT}, {others} from what it extends)"
            )
    return lines


# -- changes ------------------------------------------------------------------------------


def invalidate(path: Path | None = None) -> None:
    """Forget what was kept of the file PATH, or of every file; and say that
    the themes may have changed."""
    if path is None:
        _raw_cache.clear()
        _listings.clear()
    else:
        _raw_cache.pop(path, None)
        _listings.pop(path.parent, None)
    _resolved.clear()
    changed.run()


def add_directory(path: Path, owner: str = "") -> Callable[[], None]:
    """Look for themes in the directory PATH as well.  They are OWNER's: the
    module that calls this, when none is named.  Returns what takes it away."""
    from rig.ownership import caller_module, ownership

    path = Path(path)
    owner = owner or caller_module()

    def remove() -> None:
        if _directories.pop(path, None) is not None:
            invalidate()

    _directories[path] = owner
    ownership.record(owner, "themes", str(path), remove)
    invalidate()
    return remove


def holds(path: Path) -> bool:
    """Whether the file PATH is one a theme would be read from."""
    if path.suffix != ".toml":
        return False
    try:
        parent = path.resolve().parent
        return any(parent == directory.resolve() for directory, _ in directories())
    except OSError:
        return False
