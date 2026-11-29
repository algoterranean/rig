"""Standard commands and options: how the editor looks (doc/THEMES.md)."""

from __future__ import annotations

import contextlib
from typing import Any

from rig.commands import command
from rig.completion import Candidate
from rig.display import faces, themes
from rig.editor import Editor, ed
from rig.errors import NoFrame, RigError
from rig.hooks import system_appearance_changed, ui_attached
from rig.minibuffer import Minibuffer
from rig.options import Option
from rig.text.buffer import Buffer, after_save


def wanted() -> str:
    """The theme the options ask for: one of the pair, where the theme
    follows the system and a frontend has said what the system is set to."""
    system = ed.system_appearance
    if ed.options.theme_follows_system and system is not None:
        return str(ed.options.theme_light if system == "light" else ed.options.theme_dark)
    return str(ed.options.theme)


def _show() -> None:
    """Show the theme the options ask for, if there is one of that name.

    One named before it is defined (in `settings.toml`, which is read before
    the code that may define it) is shown when it appears (THEMES T13)."""
    name = wanted()
    try:
        if not themes.exists(name) or ed.faces.theme == name:
            ed.faces.refresh()  # the one in use may have changed, or gone
        else:
            ed.faces.load_theme(name)
    except themes.ThemeError as exc:
        ed.message(str(exc), kind="error")  # and the colours stay as they were


def _apply(value: Any, buffer: Any) -> None:
    if buffer is not None:
        return
    if isinstance(value, str) and not themes.exists(value) and ed.frames:
        ed.message(f"There is no theme called {value}", kind="warning")
    _show()


def _choice(name: Any) -> tuple[str, str]:
    """What a theme is called where it is offered, and the heading it is under."""
    try:
        item = themes.info(str(name))
    except themes.ThemeError:
        return str(name), ""
    return f"{_called(item)} ({item.appearance})", item.family


def _plain(text: str) -> str:
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _called(item: themes.Info) -> str:
    """What a theme is called where it is offered: its title, where that
    says more than its name does (`Dark+` for `vscode-dark-plus`)."""
    return item.name if _plain(item.title) == _plain(item.name) else item.title


_ABOUT = " Your own go in the `themes` directory of the configuration directory, as TOML files."

theme = Option(
    "theme",
    str,
    faces.DEFAULT_THEME,
    "The theme: what colours everything has." + _ABOUT,
    choices=themes.names,
    strict=False,
    choice_info=_choice,
    group="Appearance",
)
theme.on_change.add(_apply)

follows = Option(
    "theme_follows_system",
    bool,
    False,
    "Use one theme while the system is set to dark and another while it is set to light:"
    " `theme_dark` and `theme_light`. In a terminal, which cannot tell, `theme` is used.",
    group="Appearance",
)


def _follows_changed(value: Any, buffer: Any) -> None:
    if buffer is None:
        _show()


follows.on_change.add(_follows_changed)

for _which in ("dark", "light"):
    _one = Option(
        f"theme_{_which}",
        str,
        _which,
        f"The theme while the system is set to {_which}, where the theme follows the system.",
        choices=themes.names,
        strict=False,
        choice_info=_choice,
        group="Appearance",
    )
    _one.on_change.add(_apply)


def _current() -> Editor | None:
    from rig.editor import _current as current  # pyright: ignore[reportPrivateUsage]

    return current.get(None)


def _themes_changed() -> None:
    if _current() is not None:
        _show()


themes.changed.add(_themes_changed)


def _system_changed(which: str) -> None:
    _show()


system_appearance_changed.add(_system_changed)


def _saved(buffer: Buffer) -> None:
    """A theme's file was saved: it is read again (THEMES T16)."""
    editor = _current()
    file = buffer.file
    if editor is None or file is None or not themes.holds(file):
        return
    themes.invalidate(file.resolve())
    name = file.stem
    try:
        themes.resolve(name)
        said, kind = f"Theme {name} read again", "info"
    except themes.ThemeError as exc:
        said, kind = str(exc), "error"
    loop = editor.loop
    if loop is not None:  # after what the command that saved it has to say
        loop.call_later(0.05, lambda: editor.guard("a message", editor.message, said, kind))
    else:
        editor.message(said, kind=kind)


after_save.add(_saved)


def _tell_of_a_missing_theme(frame: Any) -> None:
    name = wanted()
    if not themes.exists(name):
        ed.message(f"There is no theme called {name}", kind="warning", frame=frame)


ui_attached.add(_tell_of_a_missing_theme)


# -- choosing (THEMES 7) -------------------------------------------------------------------


def _option_chosen() -> str:
    """The option that choosing a theme sets: `theme`, or the one of the pair in force."""
    system = ed.system_appearance
    if ed.options.theme_follows_system and system is not None:
        return f"theme_{system}"
    return "theme"


def _choose(name: str, *, keep: bool) -> None:
    """Make NAME the theme.  With KEEP, write it to the settings file as the
    settings view would, so that it is the theme the next time too."""
    try:
        themes.resolve(name)
    except themes.ThemeError as exc:
        raise RigError(str(exc)) from None  # there is none, or what is wrong with it
    option = _option_chosen()
    frame = ed.frame
    why = ""
    if keep and frame is not None:
        from rig import settings

        try:
            settings.set_value(frame, settings.USER, option, name)
        except settings.SettingsError as exc:
            why = f" (for now: {exc})"
    setattr(ed.options, option, name)  # also where code had set it after the file
    ed.message(f"Theme: {name}{why}")


class _Themes:
    """The themes that can be chosen, in the order they are offered: by
    family.  What is typed narrows by name, by title (the name a theme is
    known by, where its own is another), by family, and by dark or light."""

    async def candidates(self, text: str, pos: int) -> list[Candidate]:
        words = text.casefold().split()
        found: list[Candidate] = []
        for item in themes.listed():
            about = f"{item.family} · {item.appearance}"
            if _called(item) != item.name:
                about = f"{item.title} · {about}"
            if item.error:
                about += " · cannot be read"
            if all(word in f"{item.name} {about}".casefold() for word in words):
                found.append(Candidate(item.name, about, value=item.title))
        # One whose name or title is what was typed is first, whatever its family.
        typed = text.casefold()
        found.sort(key=lambda c: typed not in (c.text.casefold(), str(c.value).casefold()))
        return found


@command(name="theme.select")
async def select_theme(name: str = "") -> None:
    """Choose a theme.  Every window changes at once.

    Each theme is shown as the highlight moves over it; Return keeps it, and
    C-g goes back to the one before.  Typing narrows the list by name, by
    family, and by `dark` or `light`.  With an argument, that theme is
    chosen without asking."""
    if name:
        _choose(name, keep=True)
        return
    frame = ed.frame
    if frame is None:
        raise NoFrame("nothing is attached to ask")
    before = ed.faces.theme
    box = Minibuffer(frame, "Theme: ", completer=_Themes(), history="themes", submit_selects=True)
    box.max_candidates = None  # every theme can be walked to, however many there are
    opened = False

    def show(candidate: Candidate | None) -> None:
        nonlocal opened
        if not opened:
            # The list opens on the theme in use, and so changes nothing.
            opened = True
            for index, other in enumerate(box.candidates):
                if other.text == before:
                    box.selected = index
                    frame.popup_changed()
                    return
        if candidate is None or candidate.text == ed.faces.theme:
            return
        try:
            ed.faces.load_theme(candidate.text)
        except KeyError, themes.ThemeError:
            pass  # one that cannot be read is listed, and looks like nothing

    def back() -> None:
        if ed.faces.theme != before and themes.exists(before):
            ed.faces.load_theme(before)
        _show()

    box.on_select.add(show)
    frame.prompt(box)
    box.refresh_candidates()
    answer = box.answer()
    try:
        typed = str(await ed.dispatcher.wait(answer))
    except BaseException:
        back()  # cancelled, or stopped any other way: as it was
        raise
    finally:
        with contextlib.suppress(Exception):
            box.close()
        if answer.done() and not answer.cancelled():
            answer.exception()  # seen: nothing is left to warn about
    chosen = box.chosen.text if box.chosen is not None else typed
    try:
        _choose(chosen, keep=True)
    except RigError:
        back()
        raise


def _step(delta: int) -> None:
    names = themes.names()
    if not names:
        return
    at = names.index(ed.faces.theme) if ed.faces.theme in names else -delta
    _choose(names[(at + delta) % len(names)], keep=False)


@command(name="theme.next")
def next_theme() -> None:
    """Show the next theme, in the order `theme.select` lists them.  It is
    not written to the settings: `theme.select` keeps one."""
    _step(1)


@command(name="theme.previous")
def previous_theme() -> None:
    """Show the theme before this one, in the order `theme.select` lists them."""
    _step(-1)


@command(name="theme.check")
async def check_theme() -> None:
    """Say what the theme in use leaves unset, and what in it is hard to read."""
    name = ed.faces.theme
    lines = themes.describe(themes.check(name), verbose=True)
    ed.message("\n".join([f"Theme {name}", *(lines or ["nothing to report"])]))
