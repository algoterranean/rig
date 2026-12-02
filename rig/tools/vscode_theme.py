"""Make a theme file from a VS Code colour theme (doc/THEMES.md, section 17).

python -m rig.tools.vscode_theme THEME.json --name vscode-dark-plus \\
    --title "Dark+" --type dark -o rig/themes/vscode-dark-plus.toml

It is a tool for whoever adds a theme, run by hand.  What it writes is
checked in, and corrected by hand where the mapping falls short: the editor
does not read VS Code themes when it runs.

A VS Code theme is JSON with comments.  `colors` gives the workbench's
colours by name, `tokenColors` the colours of text by TextMate scope, and
`include` names a theme that it is built on.  A theme lists only what it
changes: the rest are VS Code's own defaults for its type (dark, light, or
one of the two high contrast types), which are in `vscode_defaults.json`
beside this file, taken from VS Code's source.  Many of the colours are
partly transparent; each is laid over the ground it is drawn on.
"""

from __future__ import annotations

import argparse
import colorsys
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

DEFAULTS = Path(__file__).with_name("vscode_defaults.json")
# VS Code's `uiTheme`, and what the defaults table calls each type.
TYPES = {"dark": "dark", "light": "light", "hc-dark": "hcDark", "hc-light": "hcLight"}
UI_THEMES = {"vs-dark": "dark", "vs": "light", "hc-black": "hc-dark", "hc-light": "hc-light"}
# The contrast the check asks of a high contrast theme (WCAG's enhanced level).
HIGH_CONTRAST_FLOOR = 7.0

RGBA = tuple[float, float, float, float]  # each from 0 to 1


class ConvertError(Exception):
    """What is wrong with the theme given, or with what was asked."""


# -- JSON with comments -------------------------------------------------------------------


def strip_jsonc(text: str) -> str:
    """TEXT without `//` and `/* */` comments and without the comma that may
    follow the last item of a list or an object.  What is in a string is left."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == "\\" else 1
            out.append(text[i : j + 1])
            i = j + 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        elif ch == ",":
            j = i + 1
            # A comma with nothing but space and comments before the closing bracket.
            rest = strip_jsonc_space(text, j)
            if rest < n and text[rest] in "}]":
                i = j
            else:
                out.append(ch)
                i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def strip_jsonc_space(text: str, i: int) -> int:
    """The index, from I on, of the first character that is not space or in a comment."""
    n = len(text)
    while i < n:
        if text[i].isspace():
            i += 1
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
        elif text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end < 0 else end + 2
        else:
            break
    return i


def parse_jsonc(text: str) -> Any:
    try:
        return json.loads(strip_jsonc(text))
    except json.JSONDecodeError as exc:
        raise ConvertError(f"not a theme: {exc}") from None


# -- colours ------------------------------------------------------------------------------


def parse_colour(value: str) -> RGBA:
    """`#rgb`, `#rgba`, `#rrggbb` or `#rrggbbaa` as four numbers from 0 to 1."""
    text = value.strip()
    if not text.startswith("#"):
        raise ConvertError(f"{value!r} is not a colour")
    digits = text[1:]
    if len(digits) in (3, 4):
        digits = "".join(ch * 2 for ch in digits)
    if len(digits) == 6:
        digits += "ff"
    if len(digits) != 8:
        raise ConvertError(f"{value!r} is not a colour")
    try:
        r, g, b, a = (int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4, 6))
    except ValueError:
        raise ConvertError(f"{value!r} is not a colour") from None
    return (r, g, b, a)


def to_hex(colour: RGBA) -> str:
    """COLOUR as `#rrggbb`: its transparency is not written."""
    return "#{:02x}{:02x}{:02x}".format(*(round(max(0.0, min(1.0, c)) * 255) for c in colour[:3]))


def over(colour: RGBA, ground: RGBA) -> RGBA:
    """COLOUR laid over GROUND, which is taken to be opaque."""
    a = colour[3]
    mixed = tuple(c * a + g * (1 - a) for c, g in zip(colour[:3], ground[:3], strict=True))
    return (mixed[0], mixed[1], mixed[2], 1.0)


def _lightness(colour: RGBA, factor: float) -> RGBA:
    """COLOUR with its lightness (of hue, saturation and lightness) changed by
    FACTOR of itself: what VS Code's `Color.lighten` and `darken` do."""
    h, lightness, s = colorsys.rgb_to_hls(*colour[:3])
    r, g, b = colorsys.hls_to_rgb(h, max(0.0, min(1.0, lightness + lightness * factor)), s)
    return (r, g, b, colour[3])


def luminance(colour: RGBA) -> float:
    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(c) for c in colour[:3])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


# -- a theme, with what it includes -------------------------------------------------------


@dataclass
class Source:
    """A VS Code theme read from a file, with the themes it includes under it."""

    colors: dict[str, str | None] = field(default_factory=dict[str, "str | None"])
    # (selectors, settings), in the order they apply: a later rule outdoes an earlier.
    rules: list[tuple[list[str], dict[str, str]]] = field(
        default_factory=list[tuple[list[str], dict[str, str]]]
    )
    files: list[Path] = field(default_factory=list[Path])


def read_theme(path: Path, _seen: tuple[Path, ...] = ()) -> Source:
    """The theme in the file PATH: what it includes first, then its own over that."""
    path = path.resolve()
    if path in _seen:
        raise ConvertError(f"{path} includes itself")
    try:
        data = parse_jsonc(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConvertError(f"{path}: {exc}") from None
    if not isinstance(data, dict):
        raise ConvertError(f"{path}: not a theme")
    theme = cast(dict[str, Any], data)
    source = Source()
    included = theme.get("include")
    if isinstance(included, str):
        source = read_theme(path.parent / included, (*_seen, path))
    source.files.append(path)
    colors = theme.get("colors", {})
    if isinstance(colors, dict):
        for key, value in cast(dict[str, Any], colors).items():
            source.colors[key] = value if isinstance(value, str) else None
    tokens = theme.get("tokenColors", [])
    if isinstance(tokens, str):
        raise ConvertError(f"{path}: its tokenColors are in another file ({tokens}), not read here")
    for rule in cast(list[Any], tokens):
        if not isinstance(rule, dict):
            continue
        entry = cast(dict[str, Any], rule)
        settings = entry.get("settings", {})
        if not isinstance(settings, dict):
            continue
        scope = entry.get("scope", "")
        scopes: list[Any] = (
            cast(list[Any], scope) if isinstance(scope, list) else str(scope).split(",")
        )
        selectors = [str(s).strip() for s in scopes if str(s).strip()]
        kept = {
            str(k): str(v)
            for k, v in cast(dict[str, Any], settings).items()
            if isinstance(v, str) and k in ("foreground", "background", "fontStyle")
        }
        source.rules.append((selectors, kept))
    return source


# -- the workbench's colours, with VS Code's defaults -------------------------------------


class Workbench:
    """The colours of a theme by VS Code's names: the theme's own, and for
    what it does not give, VS Code's default for a theme of its type."""

    def __init__(self, colors: dict[str, str | None], kind: str, defaults: dict[str, Any]) -> None:
        if kind not in TYPES:
            raise ConvertError(f"the type must be one of {', '.join(TYPES)}, not {kind!r}")
        self.colors = colors
        self.kind = TYPES[kind]
        self.defaults = defaults
        self._busy: list[str] = []
        self.used_defaults: set[str] = set()

    def defines(self, key: str) -> bool:
        """Whether the theme itself gives KEY a colour."""
        return self.colors.get(key) is not None

    def get(self, key: str) -> RGBA | None:
        """The colour called KEY, transparent where VS Code has it so; None if it has none."""
        own = self.colors.get(key)
        if own is not None:
            return parse_colour(own)
        if key in self.colors:
            return None  # the theme says null: it takes the default away
        entry = self.defaults.get(key)
        if entry is None:
            return None
        if key in self._busy:
            raise ConvertError(f"the defaults go round in a circle at {key}")
        self._busy.append(key)
        try:
            found = self._value(cast(dict[str, Any], entry).get(self.kind))
        finally:
            self._busy.pop()
        if found is not None:
            self.used_defaults.add(key)
        return found

    def _value(self, value: Any) -> RGBA | None:
        if value is None:
            return None
        if isinstance(value, str):
            return parse_colour(value)
        if isinstance(value, dict):
            return self.get(str(cast(dict[str, Any], value)["ref"]))
        if not isinstance(value, list) or not value:
            raise ConvertError(f"a default that cannot be read: {value!r}")
        name, *args = cast(list[Any], value)
        if name == "transparent":
            colour = self._value(args[0])
            return None if colour is None else (*colour[:3], colour[3] * float(args[1]))
        if name in ("darken", "lighten"):
            colour = self._value(args[0])
            sign = -1.0 if name == "darken" else 1.0
            return None if colour is None else _lightness(colour, sign * float(args[1]))
        if name == "oneOf":
            for candidate in args:
                colour = self._value(candidate)
                if colour is not None:
                    return colour
            return None
        if name == "ifDefinedThenElse":
            return self._value(args[1] if self.defines(str(args[0])) else args[2])
        if name == "opaque":
            colour, ground = self._value(args[0]), self._value(args[1])
            if colour is None:
                return None
            return over(colour, ground) if ground is not None else colour
        if name == "lessProminent":
            colour, ground = self._value(args[0]), self._value(args[1])
            if colour is None:
                return None
            factor, transparency = float(args[2]), float(args[3])
            if ground is None:
                return (*colour[:3], colour[3] * factor * transparency)
            # Nearer the ground by a part of FACTOR, as VS Code's
            # getLighterColor and getDarkerColor do it, then partly transparent.
            own, behind = luminance(colour), luminance(ground)
            changed = colour
            if own < behind:
                changed = _lightness(colour, factor * (behind - own) / behind)
            elif own > behind:
                changed = _lightness(colour, -factor * (own - behind) / own)
            return (*changed[:3], changed[3] * transparency)
        raise ConvertError(f"a default uses {name}, which is not known here")

    def flat(self, keys: tuple[str, ...], ground: tuple[str, ...]) -> str | None:
        """The first of KEYS that has a colour, laid over the first of GROUND
        that has one (the text's own ground at the last), as `#rrggbb`."""
        for key in keys:
            colour = self.get(key)
            if colour is None:
                continue
            if colour[3] >= 0.999:
                return to_hex(colour)
            return to_hex(over(colour, self.ground(ground)))
        return None

    def ground(self, keys: tuple[str, ...]) -> RGBA:
        for key in (*keys, "editor.background"):
            colour = self.get(key)
            if colour is not None:
                if colour[3] >= 0.999:
                    return colour
                under = self.get("editor.background") if key != "editor.background" else None
                return over(colour, under or (0.0, 0.0, 0.0, 1.0))
        return (0.0, 0.0, 0.0, 1.0) if self.kind in ("dark", "hcDark") else (1.0, 1.0, 1.0, 1.0)


# -- text: TextMate scopes ----------------------------------------------------------------


def token_style(rules: list[tuple[list[str], dict[str, str]]], scope: str) -> dict[str, str]:
    """What the rules give text of SCOPE: `foreground` and `fontStyle`, each
    from the most particular rule that sets it, and the later of two alike.

    Nothing, if no rule that names a scope matches: the caller then asks of
    another scope, or takes `global_style`.

    A selector matches a scope that it is, or is the start of at a dot
    (`keyword` matches `keyword.control`).  A selector of several scopes (a
    scope inside another) is matched on its last, and counts for less than
    one scope that matches as well."""
    found: list[tuple[int, int, dict[str, str]]] = []
    for index, (selectors, settings) in enumerate(rules):
        best = -1
        for selector in selectors:
            parts = selector.split()
            if not parts:
                continue
            last = parts[-1]
            if scope == last or scope.startswith(last + "."):
                # A scope more: ten per part; a selector that needs a parent: one less.
                score = 10 * len(last.split(".")) - (1 if len(parts) > 1 else 0)
                best = max(best, score)
        if best >= 0:
            found.append((best, index, settings))
    if not found:
        return {}
    # Under them, what the theme gives all text (`global_style`).
    style = global_style(rules)
    for _, _, settings in sorted(found, key=lambda item: (item[0], item[1])):
        style.update({k: v for k, v in settings.items() if k in ("foreground", "fontStyle")})
    return style


def global_style(rules: list[tuple[list[str], dict[str, str]]]) -> dict[str, str]:
    """What the theme gives text of any scope: the settings of its rules that
    name no scope, the later over the earlier."""
    style: dict[str, str] = {}
    for selectors, settings in rules:
        if not selectors:
            style.update({k: v for k, v in settings.items() if k in ("foreground", "fontStyle")})
    return style


# -- the mapping (doc/THEMES.md 17.2 and 17.3) --------------------------------------------

EDITOR = ("editor.background",)
SIDE = ("sideBar.background",)
POPUP = ("quickInput.background", "editorWidget.background")
FIELD = ("input.background",)


@dataclass(frozen=True)
class C:
    """A colour of ours from VS Code's: the first of `keys` that has one,
    laid over `on` where it is partly transparent."""

    keys: tuple[str, ...]
    on: tuple[str, ...] = EDITOR

    def __init__(self, *keys: str, on: tuple[str, ...] = EDITOR) -> None:
        object.__setattr__(self, "keys", keys)
        object.__setattr__(self, "on", on)


@dataclass(frozen=True)
class Mix:
    """`amount` of a colour of VS Code's and the rest of the text's ground."""

    key: str
    amount: float


Spec = C | Mix | str | bool


def G(key: str) -> C:  # noqa: N802 - beside C, which it is a kind of
    """The ground of a region: KEY, or the text's ground where VS Code gives
    the region none (as a high contrast theme does, which draws a line)."""
    return C(key, "editor.background")


# The roles of the palette (THEMES 4.2).
ROLES: list[tuple[str, Spec]] = [
    ("bg", C("editor.background")),
    ("fg", C("editor.foreground")),
    # The hues: the colours VS Code has for coloured things in its workbench
    # (`charts.*`), which are chosen to be read there.  It has no cyan of
    # that kind, and the terminal's is used.
    ("red", C("charts.red", "terminal.ansiRed", on=SIDE)),
    ("orange", C("charts.orange", on=SIDE)),
    ("yellow", C("charts.yellow", "terminal.ansiYellow", on=SIDE)),
    ("green", C("charts.green", "terminal.ansiGreen", on=SIDE)),
    ("cyan", C("terminal.ansiCyan", on=SIDE)),
    ("blue", C("charts.blue", "terminal.ansiBlue", on=SIDE)),
    ("magenta", C("charts.purple", "terminal.ansiMagenta", on=SIDE)),
    ("accent", C("focusBorder")),
    ("bg-alt", C("sideBar.background")),
    ("bg-raised", C("editorWidget.background")),
    ("bg-hover", C("list.hoverBackground", on=SIDE)),
    ("bg-selected", C("list.activeSelectionBackground", on=SIDE)),
    ("fg-dim", C("descriptionForeground")),
    ("fg-faint", C("editorLineNumber.foreground")),
    ("border", C("contrastBorder", "editorWidget.border", "widget.border", "input.border")),
    ("divider", C("contrastBorder", "sideBar.border", "editorGroup.border", "panel.border")),
    ("cursor", C("editorCursor.foreground")),
    ("error", C("editorError.foreground")),
    ("warning", C("editorWarning.foreground")),
    ("success", C("gitDecoration.addedResourceForeground", on=SIDE)),
    ("info", C("editorInfo.foreground")),
    # A window's own strip: VS Code has none, and the strip its tabs are in is the nearest.
    ("modeline-fg", C("tab.activeForeground", "foreground")),
    ("modeline-bg", C("editorGroupHeader.tabsBackground", "editor.background")),
]

# Each face, and where each of its attributes comes from.  The ground of a
# region falls back to the text's: a high contrast theme gives most regions
# none of their own, and tells them apart by a line.
FACES: list[tuple[str, dict[str, Spec]]] = [
    ("default", {"fg": C("editor.foreground"), "bg": C("editor.background")}),
    ("cursor", {"fg": C("editorCursor.background", "editor.background"),
                "bg": C("editorCursor.foreground")}),
    ("selection", {"fg": C("editor.selectionForeground"),
                   "bg": C("editor.selectionBackground")}),
    ("gutter", {"fg": C("editorLineNumber.foreground", on=("editorGutter.background",))}),
    ("placeholder", {"fg": C("input.placeholderForeground", on=FIELD)}),
    ("match", {"fg": C("editor.findMatchHighlightForeground"),
               "bg": C("editor.findMatchHighlightBackground"),
               "box": C("editor.findMatchHighlightBorder")}),
    ("match-current", {"fg": C("editor.findMatchForeground"),
                       "bg": C("editor.findMatchBackground"),
                       "box": C("editor.findMatchBorder")}),
    ("bracket-match", {"bg": C("editorBracketMatch.background"),
                       "box": C("editorBracketMatch.border")}),
    ("error", {"fg": C("editorError.foreground")}),
    ("warning", {"fg": C("editorWarning.foreground")}),
    ("added", {"fg": C("gitDecoration.addedResourceForeground", "editorGutter.addedBackground")}),
    ("info", {"fg": C("editorInfo.foreground")}),
    ("link", {"fg": C("textLink.foreground"), "underline": True}),
    ("dim", {"fg": C("descriptionForeground")}),
    ("sticky", {"bg": G("editorStickyScroll.background")}),
    ("breakpoint", {"fg": C("debugIcon.breakpointForeground")}),
    ("debug-line", {"bg": C("editor.stackFrameHighlightBackground")}),
    ("diff-added", {"bg": C("diffEditor.insertedLineBackground",
                            "diffEditor.insertedTextBackground")}),
    ("diff-removed", {"bg": C("diffEditor.removedLineBackground",
                              "diffEditor.removedTextBackground")}),
    ("diff-changed", {"bg": Mix("editorGutter.modifiedBackground", 0.20)}),
    # The terminal's one-face modeline is the only bar it has: the status bar's colours.
    ("modeline", {"fg": C("statusBar.foreground", on=("statusBar.background",)),
                  "bg": G("statusBar.background")}),
    ("metabar", {"fg": C("titleBar.activeForeground", "foreground"),
                 "bg": G("titleBar.activeBackground")}),
    ("sidebar", {"fg": C("sideBar.foreground", "foreground"), "bg": G("sideBar.background")}),
    ("sidebar-heading", {"fg": C("sideBarSectionHeader.foreground", "sideBarTitle.foreground",
                                 "sideBar.foreground", "foreground", on=SIDE)}),
    ("statusbar", {"fg": C("statusBar.foreground", on=("statusBar.background",)),
                   "bg": G("statusBar.background")}),
    ("tabbar", {"fg": C("tab.inactiveForeground", on=("editorGroupHeader.tabsBackground",)),
                "bg": G("editorGroupHeader.tabsBackground")}),
    ("tab", {"fg": C("tab.inactiveForeground", on=("tab.inactiveBackground",)),
             "bg": G("tab.inactiveBackground"), "box": C("contrastBorder")}),
    ("tab-active", {"fg": C("tab.activeForeground"), "bg": G("tab.activeBackground"),
                    "box": C("contrastActiveBorder", "contrastBorder")}),
    ("hover", {"bg": C("list.hoverBackground", on=SIDE), "box": C("contrastActiveBorder")}),
    ("list-selected", {"fg": C("list.activeSelectionForeground"),
                       "bg": C("list.activeSelectionBackground", on=SIDE),
                       "box": C("contrastActiveBorder")}),
    ("input", {"fg": C("input.foreground", "foreground"), "bg": G("input.background"),
               "box": C("input.border", "contrastBorder", on=FIELD)}),
    ("button", {"fg": C("button.foreground"), "bg": C("button.background"),
                "box": C("button.border", "contrastBorder")}),
    ("accent", {"fg": C("focusBorder")}),
    ("chrome-border", {"fg": C("contrastBorder", "editorWidget.border", "widget.border",
                               "input.border")}),
    ("divider", {"fg": C("contrastBorder", "sideBar.border", "editorGroup.border",
                         "panel.border")}),
    ("scrollbar", {"fg": C("scrollbarSlider.background")}),
    ("git-modified", {"fg": C("gitDecoration.modifiedResourceForeground", on=SIDE)}),
    ("git-staged", {"fg": C("gitDecoration.addedResourceForeground", on=SIDE)}),
    ("git-untracked", {"fg": C("gitDecoration.untrackedResourceForeground", on=SIDE)}),
    ("git-conflicted", {"fg": C("gitDecoration.conflictingResourceForeground", on=SIDE)}),
    ("git-deleted", {"fg": C("gitDecoration.deletedResourceForeground", on=SIDE)}),
    ("git-renamed", {"fg": C("gitDecoration.renamedResourceForeground", on=SIDE)}),
    ("git-ignored", {"fg": C("gitDecoration.ignoredResourceForeground", on=SIDE)}),
    ("hue-red", {"fg": C("charts.red", "terminal.ansiRed", on=SIDE)}),
    ("hue-orange", {"fg": C("charts.orange", on=SIDE)}),
    ("hue-yellow", {"fg": C("charts.yellow", "terminal.ansiYellow", on=SIDE)}),
    ("hue-green", {"fg": C("charts.green", "terminal.ansiGreen", on=SIDE)}),
    ("hue-cyan", {"fg": C("terminal.ansiCyan", on=SIDE)}),
    ("hue-blue", {"fg": C("charts.blue", "terminal.ansiBlue", on=SIDE)}),
    ("hue-magenta", {"fg": C("charts.purple", "terminal.ansiMagenta", on=SIDE)}),
    ("hue-grey", {"fg": C("icon.foreground", "descriptionForeground", on=SIDE)}),
    ("popup", {"fg": C("quickInput.foreground", "editorWidget.foreground", "foreground"),
               "bg": C("quickInput.background", "editorWidget.background",
                       "editor.background")}),
    ("popup-selected", {"fg": C("quickInputList.focusForeground",
                                "list.activeSelectionForeground"),
                        "bg": C("quickInputList.focusBackground",
                                "list.activeSelectionBackground", on=POPUP),
                        "box": C("contrastActiveBorder")}),
    ("popup-note", {"fg": C("descriptionForeground", on=POPUP)}),
    # VS Code's quick input has no label before what is typed: ours is in its text's colour.
    ("prompt", {"fg": C("quickInput.foreground", "editorWidget.foreground", "foreground",
                        on=POPUP), "weight": "bold"}),
    ("toast", {"fg": C("notifications.foreground", "foreground"),
               "bg": G("notifications.background")}),
    ("shadow", {"fg": C("widget.shadow")}),
]  # fmt: skip

# Each face of text, and the scopes it is asked of, the first that a rule matches.
SYNTAX: list[tuple[str, tuple[str, ...]]] = [
    ("keyword", ("keyword.control", "keyword", "storage.type")),
    ("string", ("string",)),
    ("comment", ("comment",)),
    ("function", ("entity.name.function", "support.function")),
    ("type", ("entity.name.type", "support.type", "support.class", "storage.type")),
    ("number", ("constant.numeric",)),
    ("constant", ("constant.language", "constant")),
    ("decorator", ("entity.name.function.decorator", "meta.decorator",
                   "entity.name.function")),
    ("variable", ("variable",)),
    ("builtin", ("support.function", "support")),
    ("preprocessor", ("meta.preprocessor", "keyword.control.directive")),
    ("operator", ("keyword.operator",)),
    ("punctuation", ("punctuation",)),
    ("property", ("variable.other.property", "support.type.property-name",
                  "meta.object-literal.key")),
    ("attribute", ("entity.other.attribute-name",)),
    ("tag", ("entity.name.tag",)),
    ("heading", ("markup.heading", "entity.name.section")),
    ("comment.doc", ("comment.block.documentation", "comment")),
    ("string.escape", ("constant.character.escape",)),
    ("string.regexp", ("string.regexp",)),
]  # fmt: skip


# -- converting ---------------------------------------------------------------------------


@dataclass
class Converted:
    """A theme of ours, as it is about to be written."""

    palette: list[tuple[str, str]]
    faces: list[tuple[str, dict[str, Any]]]
    # "face.attribute" or "role:NAME" -> where in VS Code its colour came from.
    origins: dict[str, str] = field(default_factory=dict[str, str])
    # What could not be given a value, for whoever corrects the file by hand.
    notes: list[str] = field(default_factory=list[str])


def _named(workbench: Workbench, key: str) -> str:
    return f"{key} ({'the theme' if workbench.defines(key) else 'the default of VS Code'})"


def _resolve(workbench: Workbench, spec: Spec) -> tuple[Any, str]:
    """(the value SPEC gives, where in VS Code it came from)."""
    if isinstance(spec, C):
        for key in spec.keys:
            if workbench.get(key) is not None:
                return workbench.flat((key,), spec.on), _named(workbench, key)
        return None, ""
    if isinstance(spec, Mix):
        colour = workbench.get(spec.key)
        if colour is None:
            return None, ""
        ground = workbench.ground(())
        solid = over(colour, ground)
        mixed = to_hex(over((*solid[:3], spec.amount), ground))
        return mixed, f"{spec.amount:g} of {_named(workbench, spec.key)}"
    return spec, ""


def convert(source: Source, kind: str, defaults: dict[str, Any]) -> Converted:
    """SOURCE, a VS Code theme of the type KIND, as a theme of ours."""
    colors = dict(source.colors)
    everywhere = global_style(source.rules).get("foreground")
    if everywhere is not None and colors.get("editor.foreground") is None:
        # The colour the theme gives text of any scope is the colour of its
        # text, where it names no `editor.foreground` (Quiet Light).
        colors["editor.foreground"] = everywhere
    workbench = Workbench(colors, kind, defaults)
    notes: list[str] = []
    palette: list[tuple[str, str]] = []
    origins: dict[str, str] = {}
    for role, spec in ROLES:
        value, origin = _resolve(workbench, spec)
        if isinstance(value, str):
            palette.append((role, value))
            origins[f"role:{role}"] = origin
        else:
            notes.append(f"role {role}: VS Code has no colour for it")
    faces: list[tuple[str, dict[str, Any]]] = []
    for face, attributes in FACES:
        made: dict[str, Any] = {}
        for attribute, spec in attributes.items():
            value, origin = _resolve(workbench, spec)
            if value is not None and value is not False:
                made[attribute] = value
                if origin:
                    origins[f"{face}.{attribute}"] = origin
        # (A high contrast theme may give a face a line around it and no ground.)
        if any(key in made for key in ("fg", "bg", "box")):
            faces.append((face, made))
        else:
            notes.append(f"face {face}: left to base")
    ground = to_hex(workbench.ground(()))
    for face, scopes in SYNTAX:
        style: dict[str, str] = {}
        for scope in scopes:
            style = token_style(source.rules, scope)
            if style:
                origins[f"{face}.fg"] = f"the theme's colour for the scope {scope}"
                break
        if not style:
            # No rule for it: what the theme gives all text, if it says, and
            # otherwise nothing, which is the text's own colour.
            style = global_style(source.rules)
            notes.append(f"face {face}: no rule for {', '.join(scopes)}; the text's own colour")
        made = {}
        if "foreground" in style:
            made["fg"] = to_hex(over(parse_colour(style["foreground"]), parse_colour(ground)))
        words = style.get("fontStyle", "").split()
        if "bold" in words:
            made["weight"] = "bold"
        if "italic" in words:
            made["slant"] = "italic"
        if "underline" in words:
            made["underline"] = True
        if "strikethrough" in words:
            made["strike"] = True
        # A face with nothing is written as nothing: text that the theme
        # says nothing of is in the default colour, not in base's.
        faces.append((face, made))
    return Converted(palette, faces, origins, notes)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return json.dumps(value)


def _key(name: str) -> str:
    return name if name.replace("_", "").isalnum() else json.dumps(name)


def render(
    converted: Converted,
    *,
    title: str,
    kind: str,
    family: str = "VS Code",
    source: dict[str, str] | None = None,
    comment: str = "",
) -> str:
    """The text of the theme file."""
    lines: list[str] = []
    for line in (comment or f"{title}, a colour theme of VS Code's, converted.").split("\n"):
        lines.append(f"# {line}".rstrip())
    lines += ["", "[theme]", f"title = {json.dumps(title)}", f"family = {json.dumps(family)}"]
    lines.append(f'appearance = "{"light" if kind in ("light", "hc-light") else "dark"}"')
    if source:
        lines += ["", "[source]"]
        lines += [f"{_key(k)} = {json.dumps(v, ensure_ascii=False)}" for k, v in source.items()]
    if kind.startswith("hc-"):
        lines += ["", "# A high contrast theme: every text is held to more.", "[check]"]
        lines.append(f"floor = {HIGH_CONTRAST_FLOOR}")
    lines += ["", "[palette]"]
    lines += [f"{_key(role)} = {json.dumps(value)}" for role, value in converted.palette]
    lines += ["", "[faces]"]
    for face, attrs in converted.faces:
        body = ", ".join(f"{key} = {_toml_value(value)}" for key, value in attrs.items())
        lines.append(f"{_key(face)} = {{ {body} }}" if body else f"{_key(face)} = {{}}")
    return "\n".join(lines) + "\n"


def load_defaults(path: Path = DEFAULTS) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConvertError(f"{path}: {exc}") from None
    return cast(dict[str, Any], data["colors"])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m rig.tools.vscode_theme", description=(__doc__ or "").split("\n\n")[0]
    )
    parser.add_argument("theme", type=Path, help="the VS Code theme's JSON file")
    parser.add_argument("--title", required=True, help="its name as VS Code has it")
    parser.add_argument("--type", required=True, choices=sorted(TYPES), dest="kind",
                        help="its uiTheme: vs-dark is dark, vs is light")  # fmt: skip
    parser.add_argument("--family", default="VS Code")
    parser.add_argument("--source", action="append", default=[], metavar="KEY=VALUE",
                        help="an entry of [source]: package, url, version, commit, author, "
                        "copyright, licence, ported, notes")  # fmt: skip
    parser.add_argument(
        "-o", "--output", type=Path, help="the file to write (else standard output)"
    )
    parser.add_argument(
        "--defaults",
        type=Path,
        default=DEFAULTS,  # fmt: skip
        help="a table of VS Code's defaults other than the one beside this tool",
    )
    args = parser.parse_args(argv)
    try:
        source = read_theme(args.theme)
        converted = convert(source, args.kind, load_defaults(args.defaults))
    except ConvertError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    about = dict(item.split("=", 1) for item in args.source if "=" in item)
    text = render(converted, title=args.title, kind=args.kind, family=args.family, source=about)
    if args.output is None:
        sys.stdout.write(text)
    else:
        args.output.write_text(text, encoding="utf-8")
    for note in converted.notes:
        print(f"note: {note}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
