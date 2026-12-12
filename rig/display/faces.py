"""Faces: named sets of text attributes, resolved to small integer ids (ENGINE 8.3)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from rig.stability import provisional

Attrs = dict[str, Any]

# Attribute names a face may have (ENGINE 4.3).
ATTRIBUTES = frozenset(
    {
        "family",
        "size",
        "weight",
        "slant",
        "fg",
        "bg",
        "underline",
        "strike",
        "box",
        "line_height",
        "pointer",
    }
)

# Faces that say what text is, not how a theme colours it.  Under every theme.
BASE: dict[str, Attrs] = {
    "heading-1": {"size": 1.6, "weight": "bold"},
    "bold": {"weight": "bold"},
    "italic": {"slant": "italic"},
    "underline": {"underline": True},
    # Text that a click follows, such as a link in an agent's message: the
    # pointer over it is a hand.
    "clickable": {"pointer": True},
}

# The themes made in code, by name: what `define_theme` was given, as a
# `themes.Raw`.  The ones that are files are found by `rig.display.themes`.
# Evaluating this module again must not lose them.
themes: dict[str, Any] = globals().get("themes", {})
DEFAULT_THEME = "dark"

# Faces that are worked out from their names, and are not defined by a theme
# or by anyone: a prefix, and what gives the attributes of a name that begins
# with it and a colon.  It is called with the table, so what it answers may
# follow the theme.  (A terminal's colours are these: there are too many to
# name beforehand.)
computed: dict[str, Callable[[Any, str], Attrs]] = globals().get("computed", {})

# Faces the frontend draws with on its own account, sent as `ui_faces`
# (doc/THEMES.md 5.7): the text's own, then what is around it.
UI_FACES = (
    "selection", "cursor", "gutter", "placeholder", "error", "warning", "added", "info",
    "link", "dim", "sticky",
    "modeline", "modeline-bar",
    "metabar", "sidebar", "sidebar-heading", "statusbar", "tabbar", "tab", "tab-active",
    "hover", "list-selected", "input", "button", "accent", "chrome-border", "divider",
    "scrollbar",
    "git-modified", "git-staged", "git-untracked", "git-conflicted", "git-deleted",
    "git-renamed", "git-ignored",
    "git-heading", "git-hash", "git-branch-local", "git-branch-remote", "git-branch-current",
    "git-tag",
    "hue-red", "hue-orange", "hue-yellow", "hue-green", "hue-cyan", "hue-blue",
    "hue-magenta", "hue-grey",
    "popup", "popup-selected", "popup-note", "prompt", "toast", "shadow",
    "media-backdrop",
    "agent-unguarded", "agent-asking",
)  # fmt: skip


@provisional("0.1")
def define_theme(
    name: str,
    faces: dict[str, Attrs],
    *,
    base: str = "dark",
    appearance: str | None = None,
    family: str | None = None,
    title: str | None = None,
) -> None:
    """Define the theme NAME: BASE's faces, with FACES over them.

    A theme gives every named face its attributes.  A colour may be written
    as a theme file writes it (doc/THEMES.md 4): `#rrggbb`, a name from the
    palette of BASE, or a function of colours.  APPEARANCE is "dark" or
    "light", and is BASE's when it is left out; FAMILY is the heading NAME is
    listed under.  Defining an existing name again replaces it; an editor
    showing that theme takes it up at once.
    """
    from rig.display import themes as themes_module
    from rig.ownership import caller_module, ownership

    if not themes_module.exists(base):
        raise KeyError(f"no theme called {base}")
    if appearance is not None and appearance not in themes_module.APPEARANCES:
        raise ValueError(f'appearance must be "dark" or "light", not {appearance!r}')
    for face, attrs in faces.items():
        unknown = set(attrs) - ATTRIBUTES
        if unknown:
            raise ValueError(f"unknown face attributes in {face}: {sorted(unknown)}")
    made = themes_module.Raw(
        name=name,
        origin="code",
        title=title or name,
        family=family or title or name,
        appearance=appearance,
        extends=base,
        faces={face: dict(attrs) for face, attrs in faces.items()},
        lenient=True,
    )
    if base == name:
        # NAME over itself: what it is now, with FACES over that.  It cannot
        # extend itself, so what it is now is written out: its palette, for
        # FACES to name colours of, and every face as it was worked out.
        now = themes_module.resolve(name)
        made.extends = themes_module.ROOT
        made.appearance = appearance or now.appearance
        made.palette = dict(now.palette)
        made.faces = {face: dict(attrs) for face, attrs in now.faces.items()} | made.faces
        if title is None and family is None:
            made.title, made.family = now.title, now.family
    themes[name] = made

    def remove() -> None:
        if themes.pop(name, None) is not None:
            themes_module.invalidate()

    ownership.record(caller_module(), "theme", name, remove)
    themes_module.invalidate()


@provisional("0.1")
class FaceTable:
    """Named faces, and the ids of the combinations of them that are in use.

    Id 0 is the default face.  Every other id holds only the attributes its
    faces set; the frontend lets the rest come from face 0.
    """

    def __init__(self) -> None:
        self.theme = DEFAULT_THEME
        self.appearance = "dark"  # of the theme whose faces these are
        # Faces defined with `define`.  They stay when the theme changes.
        self.own: dict[str, Attrs] = {}
        self.named: dict[str, Attrs] = {}
        self._compose()
        self.generation = 0
        self.on_change: list[Callable[[], None]] = []
        self._ids: dict[tuple[str, ...], int] = {("default",): 0}
        self._names: list[tuple[str, ...]] = [("default",)]

    @provisional("0.1")
    def define(self, name: str, **attrs: Any) -> None:
        """Define or redefine the face NAME.  Frames are sent the new attributes."""
        unknown = set(attrs) - ATTRIBUTES
        if unknown:
            raise ValueError(f"unknown face attributes: {sorted(unknown)}")
        self.own[name] = dict(attrs)
        self.named[name] = dict(attrs)
        self._changed()

    def _compose(self) -> None:
        from rig.display import themes as themes_module

        chosen: dict[str, Attrs] = {}
        for name in (self.theme, "light" if self.appearance == "light" else DEFAULT_THEME):
            try:
                theme = themes_module.resolve(name)
            except themes_module.ThemeError:
                continue  # it was taken away, or its file is wrong
            chosen, self.appearance = theme.faces, theme.appearance
            break
        self.named = {name: dict(attrs) for name, attrs in (BASE | chosen | self.own).items()}

    def _changed(self) -> None:
        self.generation += 1
        for callback in list(self.on_change):
            callback()

    @provisional("0.1")
    def load_theme(self, name: str) -> None:
        """Give every named face the attributes the theme NAME has for it.
        Faces defined with `define` keep what they were given.  Frames are
        sent the new attributes; no text is sent again."""
        from rig.display import themes as themes_module

        try:
            themes_module.resolve(name)  # one that is wrong raises, and nothing changes
        except themes_module.NoTheme:
            raise KeyError(f"no theme called {name}") from None
        self.theme = name
        self._compose()
        self._changed()

    def refresh(self) -> None:
        """The theme in use may say something else now: take its faces again.
        If it cannot be worked out now, ThemeError says why, and the faces
        stay as they were; if it is no longer there, they are those of
        `dark` or `light`, whichever it was."""
        from rig.display import themes as themes_module

        try:
            themes_module.resolve(self.theme)
        except themes_module.NoTheme:
            pass
        before = self.named
        self._compose()
        if self.named != before:
            self._changed()

    @provisional("0.1")
    def id_for(self, names: tuple[str, ...] | str) -> int:
        """The id for NAMES merged in order, later names winning."""
        key = (names,) if isinstance(names, str) else tuple(names)
        if not key:
            return 0
        found = self._ids.get(key)
        if found is None:
            found = self._ids[key] = len(self._names)
            self._names.append(key)
        return found

    @provisional("0.1")
    def attrs(self, face_id: int) -> Attrs:
        merged: Attrs = {}
        for name in self._names[face_id]:
            found = self.named.get(name)
            if found is None and ":" in name:
                make = computed.get(name.partition(":")[0])
                found = make(self, name) if make is not None else None
            if found:
                merged.update(found)
        return merged

    def __len__(self) -> int:
        return len(self._names)
