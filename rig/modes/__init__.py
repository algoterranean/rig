"""Modes (ENGINE 7.3): what kind of text a buffer holds, and what that changes.

A mode is a class.  Each buffer gets its own instance, which is where
per-buffer mode state lives.  A derived mode is a subclass: keymaps, option
defaults and the syntax table are inherited along the class hierarchy.  A
minor mode is the same thing with ``minor = True``.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar

from rig.keymap import Keymap
from rig.ownership import ownership
from rig.stability import provisional
from rig.syntax.table import DEFAULT, Syntax

if TYPE_CHECKING:
    from rig.text.buffer import Buffer

# Every mode that has a name, by that name.  Evaluating this module again
# must not empty it: the modes other modules defined would be lost.
modes: dict[str, type[Mode]] = globals().get("modes", {})


# Modes that extensions not yet loaded say they define (EXTENSIONS 6.2): the
# name of each, the file name patterns it is chosen for, and what loads it.
autoload: dict[str, tuple[list[str], Callable[[], None]]] = globals().get("autoload", {})


@provisional("0.1")
def lookup(name: str) -> type[Mode] | None:
    """The mode called NAME.

    When a mode's module is evaluated again its class is updated in place
    (ENGINE 9.3), but the class statement has by then registered the new,
    discarded class.  This gives the one that buffers have instances of.
    """
    from rig.live.patch import kept

    found = modes.get(name)
    if found is None and name in autoload:
        # An extension that has not been loaded yet says it defines this mode.
        _, load = autoload.pop(name)
        load()
        found = modes.get(name)
    return kept(found) if found is not None else None


@provisional("0.1")
class Mode:
    """A major or minor mode.  Each buffer gets its own instance."""

    name: ClassVar[str] = ""
    minor: ClassVar[bool] = False
    # A minor mode with scope "global" is on or off for the whole editor.
    scope: ClassVar[str] = "buffer"
    # File name patterns and interpreter names this major mode is chosen for.
    patterns: ClassVar[list[str]] = []
    interpreters: ClassVar[list[str]] = []
    keymap: ClassVar[Keymap | None] = None
    syntax: ClassVar[Syntax] = DEFAULT
    defaults: ClassVar[dict[str, Any]] = {}
    grammar: ClassVar[str | None] = None  # a tree-sitter grammar, if there is one
    # False for modes the editor sets itself, which get no command of their own.
    interactive: ClassVar[bool] = True
    # Whether the status bar and the modeline say the cursor's line and
    # column: not for a buffer whose lines nobody goes to, such as a
    # conversation, a board or an image (doc/CONSISTENCY.md, stage 1).
    positions: ClassVar[bool] = True
    # Whether strings, comments and keywords are given faces (ENGINE 5.9).
    highlight: ClassVar[bool] = False
    keywords: ClassVar[frozenset[str]] = frozenset()
    constants: ClassVar[frozenset[str]] = frozenset()
    # Names of types the language has built in, and of functions it has.
    types: ClassVar[frozenset[str]] = frozenset()
    builtins: ClassVar[frozenset[str]] = frozenset()
    # Keywords that introduce a name, and the face that name gets.
    definers: ClassVar[dict[str, str]] = {}
    # Whether the word lists above match whatever the case (SQL's `select`).
    ignore_case: ClassVar[bool] = False
    # What a name is taken to be from how it is written, where the language
    # has the convention: one followed by "(" is a function, one that starts
    # with a capital is a type, one all in capitals is a constant.
    calls: ClassVar[bool] = False
    capital_types: ClassVar[bool] = False
    capital_constants: ClassVar[bool] = False
    # Whether what begins with a digit is a number.  (Not in prose, where a
    # year or a page is no more a number than the words around it.)
    numbers: ClassVar[bool] = True
    # A character that begins a decorator or annotation at the start of a line.
    decorator: ClassVar[str] = ""
    # Further things to give faces, each a regular expression and either a
    # face for all it matches or a face for each of its groups (by number).
    # They are tried, in order, on what is not a string or a comment, and
    # what one matches is not looked at again: a rule comes before the word
    # lists.  A face may be "comment" or "string" for what the table cannot say.
    rules: ClassVar[tuple[tuple[str, str | dict[int, str]], ...]] = ()
    # Strings that are something else by where they are: each a regular
    # expression and a face, for a string the expression matches the whole of
    # (the key of a JSON object is a string followed by a colon).
    string_rules: ClassVar[tuple[tuple[str, str], ...]] = ()
    # The commands that are run in a buffer of this mode for what does not
    # come as a key, where they are not the usual ones: "text" (text from an
    # input method), "paste" and "drop".
    input_commands: ClassVar[dict[str, str]] = {}
    # How the mode is named to the user where its `name` will not do ("C++").
    label: ClassVar[str] = ""

    def preview(self, text: str) -> list[dict[str, Any]] | None:
        """TEXT, which is the whole of a buffer in this mode, as the document
        that it describes, for a frontend to draw in place of the text
        (doc/PREVIEW.md).  None, which is what most modes return, means that
        the mode has no such document.  A mode that has one overrides this."""
        return None

    def headings(self, buffer: Buffer) -> list[tuple[int, int, str]]:
        """The headings of BUFFER, which is in this mode, in order: each
        the line it is on, its level from 1, and its text.  A mode for
        documents has them; most modes have none.  The sections under them
        are what can be folded, and they are the buffer's symbols (ENGINE 5.9)."""
        return []

    def status(self, buffer: Buffer) -> list[dict[str, Any]]:
        """What the status bar says of BUFFER, which is in this mode, after
        the mode's name: each item `{"text": ...}`, with `command` for what
        a click runs and `title` for what it is.  Most modes say nothing."""
        return []

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        name = vars(cls).get("name")
        if not isinstance(name, str) or not name:
            return
        modes[name] = cls
        owner = cls.__module__
        ownership.record(owner, "mode", name, lambda: _forget(name, cls))
        if cls.interactive:
            _make_command(cls)

    def __init__(self) -> None:
        self.buffer: Buffer | None = None

    @provisional("0.1")
    def enable(self, buffer: Buffer) -> None:
        """Called when the mode is turned on in BUFFER."""

    @provisional("0.1")
    def disable(self, buffer: Buffer) -> None:
        """Called when the mode is turned off in BUFFER."""

    @provisional("0.1")
    def note(self) -> str:
        """What the mode has to say of its buffer now, in a few characters,
        which a modeline shows after the mode's name.  Most have nothing."""
        return ""

    @classmethod
    def indent_for(cls, buffer: Buffer, line: int) -> int | None:
        """The indentation LINE should have, or None to use the general rule
        (the line before's, adjusted by bracket depth)."""
        return None

    @classmethod
    def keymaps(cls) -> list[Keymap]:
        """This mode's keymap, then its parent modes', nearest first."""
        found: list[Keymap] = []
        for klass in cls.__mro__:
            keymap = vars(klass).get("keymap")
            if isinstance(keymap, Keymap) and keymap not in found:
                found.append(keymap)
        return found

    @classmethod
    def title(cls) -> str:
        return cls.name or cls.__name__

    @classmethod
    def display(cls) -> str:
        """The mode's name as a status bar shows it: "Python", "C++"."""
        return cls.label or cls.title().capitalize()

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"


def _forget(name: str, cls: type[Mode]) -> None:
    if modes.get(name) is cls:
        del modes[name]


def _command_name(cls: type[Mode]) -> str:
    return cls.name.replace("-", "_") + "_mode"


def _make_command(cls: type[Mode]) -> None:
    """Every named mode gets a command: a major mode's selects it for the
    buffer, a minor mode's turns it on or off."""
    from rig import commands

    name = cls.name

    def toggle() -> None:
        from rig.editor import current

        ed = current()
        mode = lookup(name)
        if mode is None:
            ed.message(f"There is no mode called {name} any more", kind="error")
            return
        if not mode.minor:
            ed.buffer.set_mode(mode)
            ed.message(f"{mode.title()} mode")
        elif mode.scope == "global":
            on = ed.toggle_global_mode(mode)
            ed.message(f"{mode.title()} mode {'on' if on else 'off'} everywhere")
        else:
            buffer = ed.buffer
            on = buffer.minor(mode) is None
            if on:
                buffer.enable_minor(mode)
            else:
                buffer.disable_minor(mode)
            ed.message(f"{mode.title()} mode {'on' if on else 'off'}")

    summary = (cls.__doc__ or "").strip().split("\n", 1)[0]
    toggle.__name__ = toggle.__qualname__ = _command_name(cls)
    toggle.__module__ = cls.__module__
    toggle.__doc__ = (
        f"Turn {cls.title()} mode on or off." if cls.minor else f"Use {cls.title()} mode here."
    ) + (f"  {summary}" if summary else "")
    commands.command(toggle)


# -- choosing a major mode ---------------------------------------------------------


def _all() -> list[type[Mode]]:
    from rig.live.patch import kept

    return [kept(mode) for mode in modes.values()]


_SHEBANG = re.compile(r"^#!\s*(?:\S*/)?(?:env\s+(?:-\S+\s+)*)?([A-Za-z_+-]+)")


@provisional("0.1")
def mode_for(filename: str | None, first_line: str = "") -> type[Mode]:
    """The major mode for a file: by its name, then by its interpreter line."""
    if filename:
        base = filename.rsplit("/", 1)[-1]
        for name, (patterns, load) in list(autoload.items()):
            if any(fnmatch.fnmatchcase(base, pattern) for pattern in patterns):
                autoload.pop(name, None)
                load()  # its mode is now among the others, to be chosen or not
        best: tuple[int, type[Mode]] | None = None
        for mode in _all():
            if mode.minor:
                continue
            for pattern in mode.patterns:
                if fnmatch.fnmatchcase(base, pattern) and (best is None or len(pattern) > best[0]):
                    best = (len(pattern), mode)  # the most specific pattern wins
        if best is not None:
            return best[1]
    found = _SHEBANG.match(first_line)
    if found is not None:
        program = found.group(1).rstrip("0123456789.")
        for mode in _all():
            if not mode.minor and program in mode.interpreters:
                return mode
    return lookup("fundamental") or FundamentalMode


# -- the standard major modes -----------------------------------------------------------


@provisional("0.1")
class FundamentalMode(Mode):
    """The mode of a buffer that has no other."""

    name = "fundamental"


@provisional("0.1")
class TextMode(FundamentalMode):
    """For prose: lines wrap at words, and an apostrophe is part of a word."""

    name = "text"
    patterns = ["*.txt", "*.text", "README", "LICENSE", "COPYING"]
    syntax = Syntax(word_chars="_'’", quotes=(), brackets=(("(", ")"), ("[", "]"), ("{", "}")))
    defaults = {"wrap": True}


@provisional("0.1")
class MarkupMode(TextMode):
    """The parent of modes for prose with marks in it (Markdown, LaTeX) and
    for files of lines that are not a program (a diff, a CSV file): what the
    mode's table and rules pick out is shown, and nothing is done to the
    text as it is typed."""

    highlight = True
    numbers = False
    patterns: ClassVar[list[str]] = []

    def enable(self, buffer: Buffer) -> None:
        from rig.syntax.highlight import install

        install(buffer)

    def disable(self, buffer: Buffer) -> None:
        from rig.syntax.highlight import uninstall

        uninstall(buffer)


@provisional("0.1")
class ProgMode(FundamentalMode):
    """The parent of modes for source code: strings, comments and keywords are shown."""

    highlight = True
    keymap = Keymap("prog")
    defaults = {"indent_with_tabs": False, "auto_indent": True}

    def enable(self, buffer: Buffer) -> None:
        from rig.syntax.highlight import install

        install(buffer)
        if buffer.options.get("auto_pair", True):
            from rig.std.structure import AutoPairMode

            buffer.enable_minor(AutoPairMode)

    def disable(self, buffer: Buffer) -> None:
        from rig.syntax.highlight import uninstall

        uninstall(buffer)


assert ProgMode.keymap is not None
ProgMode.keymap.bind("<tab>", "indent_line")
ProgMode.keymap.bind("<return>", "newline_and_indent")

# Importing these registers their modes.
from rig.modes import data as data  # noqa: E402, PLC0414
from rig.modes import docs as docs  # noqa: E402, PLC0414
from rig.modes import functional as functional  # noqa: E402, PLC0414
from rig.modes import media as media  # noqa: E402, PLC0414
from rig.modes import notebook as notebook  # noqa: E402, PLC0414
from rig.modes import python as python  # noqa: E402, PLC0414
from rig.modes import scripting as scripting  # noqa: E402, PLC0414
from rig.modes import shells as shells  # noqa: E402, PLC0414
from rig.modes import systems as systems  # noqa: E402, PLC0414
from rig.modes import tools as tools  # noqa: E402, PLC0414
from rig.modes import web as web  # noqa: E402, PLC0414
