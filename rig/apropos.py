"""Search everything (doc/SEARCH.md): what can be found, in what order, and
how often each thing has been used.

An *item* is one thing that can be found.  A *source* lists the items of
one kind.  `search` asks the sources, keeps the items that match what was
typed, and orders them.  `Usage` counts what was chosen.  Choosing an item
is the business of `rig.std.apropos`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig import commands as commands_module
from rig import keys as keys_module
from rig import options as options_module
from rig import paths
from rig.ownership import ownership
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.text.buffer import Buffer
    from rig.window import Frame

# The kinds, in the order that breaks a tie (SEARCH 5).
KINDS = (
    "project", "buffer", "file", "bookmark", "mode", "command", "local", "setting", "help", "key",
    "symbol",
)  # fmt: skip
# What a line says an item is.
LABELS = {
    "project": "project", "buffer": "buffer", "file": "file", "mode": "mode",
    "command": "command", "setting": "setting", "local": "local", "help": "help", "key": "key",
    "bookmark": "bookmark", "symbol": "symbol",
}  # fmt: skip
# A first character that narrows the search to these kinds (SEARCH 4).
PREFIXES: dict[str, tuple[str, ...]] = {
    ">": ("mode", "command"),
    "@": ("project",),
    "/": ("file",),
    "#": ("buffer",),
    "=": ("setting", "local"),
    "?": ("help",),
    "^": ("key",),
    "$": ("symbol",),
}
# Searched when nothing narrows: help and keys would list most things thrice.
GENERAL = ("project", "buffer", "file", "bookmark", "mode", "command", "setting", "local")
# A query that is written as a key is: `C-x`, `M-`, `s-p`, `<f5>`.
_KEYLIKE = re.compile(r"(?:^|\s)(?:[CMSsAH]-|<)")
_BOUNDARY = " ._-/"

MAX_FILES = 20_000
MAX_SHOWN = 50
HALF_LIFE = 14 * 24 * 3600.0  # seconds in which a use loses half its worth
MAX_REMEMBERED = 2_000
_SKIPPED_DIRECTORIES = frozenset({"node_modules", "__pycache__", ".venv", "venv"})


@provisional("0.1")
@dataclass(frozen=True)
class Item:
    """One thing that can be found."""

    kind: str  # one of KINDS
    key: str  # what it is, among its kind: a command's name, a file's full path
    text: str  # what is matched, and shown
    note: str = ""  # shown beside it, and matched after the text
    data: Any = field(default=None, compare=False)  # what choosing it needs
    # What it is, whichever kind lists it: an option is a setting, or the
    # buffer's own, or its mode's.  Empty when only one kind has such things.
    same: str = field(default="", compare=False)
    # More to match and not to show: what the other kinds' lines for the
    # same thing say of it, when this is the one line kept.
    also: str = field(default="", compare=False)
    # Where it is among its kind, where the kind has an order of its own: a
    # symbol's place in the text.  Things that match equally well are in
    # this order.
    position: int = field(default=0, compare=False)

    @property
    def identity(self) -> str:
        """What use is counted against: the thing, whichever kind listed it."""
        return self.same or f"{self.kind}\t{self.key}"


# -- matching and order (SEARCH 5) ---------------------------------------------------------


def _starts_a_part(text: str, word: str) -> bool:
    at = text.find(word)
    while at >= 0:
        if at == 0 or text[at - 1] in _BOUNDARY:
            return True
        at = text.find(word, at + 1)
    return False


def quality(item: Item, query: str) -> int | None:
    """How well ITEM matches QUERY: 0 is best, None is not at all."""
    words = query.casefold().split()
    if not words:
        return 3
    text = item.text.casefold()
    whole = " ".join(words)
    if text == whole:
        return 0
    if text.startswith(whole):
        return 1
    if all(word in text for word in words):
        return 2 if all(_starts_a_part(text, word) for word in words) else 3
    both = f"{text} {item.note.casefold()} {item.also.casefold()}"
    return 4 if all(word in both for word in words) else None


def split(query: str) -> tuple[tuple[str, ...], str]:
    """The kinds QUERY searches, and what it searches them for."""
    if query[:1] in PREFIXES:
        return PREFIXES[query[0]], query[1:].strip()
    # The kinds an extension has added are searched with the general ones.
    kinds = (*GENERAL, *(kind for kind in sources if kind not in KINDS))
    if _KEYLIKE.search(query):
        kinds = (*kinds, "key")
    return kinds, query.strip()


# Which kind's line is kept when several kinds list one thing (SEARCH S8):
# the nearest to the buffer first.
_PRECEDENCE = ("buffer", "local", "mode", "command", "setting", "file")


def once(items: Iterable[Item]) -> list[Item]:
    """ITEMS with each thing listed once, as the kind nearest the buffer."""

    def nearness(item: Item) -> int:
        kind = item.kind
        return _PRECEDENCE.index(kind) if kind in _PRECEDENCE else len(_PRECEDENCE)

    listed = list(items)
    best: dict[str, int] = {}
    said: dict[str, list[str]] = {}
    for item in listed:
        if item.same:
            best[item.same] = min(best.get(item.same, len(_PRECEDENCE)), nearness(item))
            said.setdefault(item.same, []).append(item.note)
    kept: list[Item] = []
    seen: set[str] = set()
    for item in listed:
        if item.same:
            if nearness(item) != best[item.same] or item.same in seen:
                continue
            seen.add(item.same)
            # What the lines that go said of it is still searched: an option
            # found by its documentation is found whichever line is kept.
            others = " ".join(note for note in said[item.same] if note != item.note)
            if others:
                item = replace(item, also=others)
        kept.append(item)
    return kept


def order(items: Iterable[Item], query: str, score: Callable[[Item], float]) -> list[Item]:
    """The items that match QUERY, best first (SEARCH S6)."""
    found: list[tuple[tuple[Any, ...], Item]] = []
    for item in items:
        how = quality(item, query)
        if how is None:
            continue
        used = score(item)
        rank = KINDS.index(item.kind) if item.kind in KINDS else len(KINDS)
        key = (
            0 if how == 0 else 1, -used, how, rank, item.position, len(item.text),
            item.text.casefold(),
        )  # fmt: skip
        found.append((key, item))
    found.sort(key=lambda pair: pair[0])
    return [item for _, item in found]


# -- use (SEARCH 6) --------------------------------------------------------------------------


@provisional("0.1")
class Usage:
    """How much each item has been chosen, and how lately."""

    def __init__(self, file: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.file = file
        self.clock = clock
        # identity -> (score when last used, when that was)
        self.entries: dict[str, tuple[float, float]] = {}
        self.failed = False  # the file could not be written, and that has been said
        self.load()

    def load(self) -> None:
        self.entries = {}
        if self.file is None:
            return
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return  # no file yet, or not one of ours: start with nothing
        if not isinstance(data, dict):
            return
        raw: Any = cast("dict[str, Any]", data).get("items")
        if not isinstance(raw, dict):
            return
        held = cast("dict[Any, Any]", raw)
        for identity, value in held.items():
            with contextlib.suppress(TypeError, ValueError, IndexError):
                amount, when = float(value[0]), float(value[1])
                if amount > 0 and isinstance(identity, str):
                    self.entries[identity] = (amount, when)

    def score(self, item: Item) -> float:
        held = self.entries.get(item.identity)
        if held is None:
            return 0.0
        amount, when = held
        age = max(0.0, self.clock() - when)
        # Rounded, so that two items used at one moment are not put in an
        # order by the last bits of a float.
        return round(amount * 0.5 ** (age / HALF_LIFE), 6)

    def used(self, item: Item) -> bool:
        """Count a use of ITEM.  True unless the file could not be written."""
        now = self.clock()
        self.entries[item.identity] = (self.score(item) + 1.0, now)
        if len(self.entries) > MAX_REMEMBERED:
            keep = sorted(self.entries, key=lambda i: self._worth(i, now), reverse=True)
            self.entries = {identity: self.entries[identity] for identity in keep[:MAX_REMEMBERED]}
        return self.save()

    def _worth(self, identity: str, now: float) -> float:
        amount, when = self.entries[identity]
        return amount * 0.5 ** (max(0.0, now - when) / HALF_LIFE)

    def forget(self) -> bool:
        self.entries = {}
        return self.save()

    def save(self) -> bool:
        if self.file is None:
            return True
        items = {identity: [round(a, 6), round(w, 3)] for identity, (a, w) in self.entries.items()}
        text = json.dumps({"version": 1, "items": items}, indent=0, sort_keys=True)
        partial = self.file.with_name(f"{self.file.name}.{os.getpid()}.partial")
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(text, encoding="utf-8")
            os.replace(partial, self.file)
        except OSError:
            with contextlib.suppress(OSError):
                partial.unlink()
            return False
        return True


def usage_file() -> Path:
    return paths.data_dir() / "apropos.json"


def usage_of(editor: Editor) -> Usage:
    """The editor's record of what was chosen, read when first asked for."""
    held: Any = getattr(editor, "apropos_usage", None)
    if not isinstance(held, Usage) or held.file != usage_file():
        held = Usage(usage_file())
        editor.apropos_usage = held  # pyright: ignore[reportAttributeAccessIssue]
    return held


# -- the sources (SEARCH 3) ----------------------------------------------------------------

Source = Callable[["Editor", "Frame"], Iterable[Item] | Awaitable[Iterable[Item]]]
# Kind -> the sources of its items.  An extension adds one with `source`.
sources: dict[str, list[Source]] = globals().get("sources", {})


@provisional("0.1")
def source(kind: str) -> Callable[[Source], Source]:
    """Register a function that lists the items of KIND."""

    def register(fn: Source) -> Source:
        listed = sources.setdefault(kind, [])
        # Evaluating a module again replaces its sources, and does not double them.
        listed[:] = [s for s in listed if _named(s) != _named(fn)]
        listed.append(fn)

        def remove() -> None:
            held = sources.get(kind, [])
            held[:] = [s for s in held if s is not fn]
            if not held:
                sources.pop(kind, None)

        # So that disabling the extension that added it takes it away.
        ownership.record(_named(fn)[0], "apropos source", (kind, *_named(fn)), remove)
        return fn

    return register


def _named(fn: Any) -> tuple[str, str]:
    return getattr(fn, "__module__", ""), getattr(fn, "__qualname__", repr(fn))


# The view a search is about, while its candidates are being found.  Each
# prompt's search is a task of its own, with a value of its own.
about: ContextVar[Any] = ContextVar("apropos_about", default=None)


def subject(frame: Frame) -> Any:
    """The view a search is about: the one that had the keyboard when the
    search was opened, not the prompt it is typed in."""
    view: Any = about.get()
    if view is not None and view.id in frame.views:
        return view
    return frame.focus


def _first_line(text: str) -> str:
    return text.strip().split("\n", 1)[0]


def _keys_by_command(frame: Frame) -> dict[str, str]:
    """For each command, a key sequence that runs it where the cursor is: the
    shortest.  A sequence that an earlier keymap gives to another command
    does not run this one, and is not it."""
    runs: dict[tuple[str, ...], str] = {}
    for keymap in frame.editor.dispatcher.active_keymaps(frame, subject(frame)):
        for sequence, name in keymap.bindings():
            runs.setdefault(tuple(sequence), name)
    best: dict[str, tuple[str, ...]] = {}
    for sequence, name in runs.items():
        held = best.get(name)
        rank = (len(sequence), len(" ".join(sequence)), sequence)
        if held is None or rank < (len(held), len(" ".join(held)), held):
            best[name] = sequence
    return {name: keys_module.describe(list(sequence)) for name, sequence in best.items()}


def _modes_of(editor: Editor, buffer: Buffer) -> list[Any]:
    return [buffer.mode, *buffer.minor_modes, *editor.global_modes]


def _mode_things(editor: Editor, buffer: Buffer) -> tuple[dict[str, str], dict[str, str]]:
    """The commands and the options that belong to BUFFER's modes, each with
    the name of the mode: those the mode's module defines, and the commands
    its keymaps run."""
    owned_commands: dict[str, str] = {}
    owned_options: dict[str, str] = {}
    for mode in _modes_of(editor, buffer):
        if mode is None:
            continue
        kind = cast("Any", type(mode))
        name = str(getattr(kind, "name", kind.__name__))
        if name in ("fundamental", "text", "prog"):
            continue  # the modes everything is made from own nothing of their own
        module = str(kind.__module__)
        keymaps: list[Any] = list(kind.keymaps()) if hasattr(kind, "keymaps") else []
        for keymap in keymaps:
            for _, bound in keymap.bindings():
                owned_commands.setdefault(str(bound), name)
        for found in commands_module.commands.values():
            if found.owner == module:
                owned_commands.setdefault(found.name, name)
        for option in options_module.options.values():
            if option.owner == module:
                owned_options.setdefault(option.name, name)
    return owned_commands, owned_options


@source("project")
def _projects(editor: Editor, frame: Frame) -> list[Item]:
    found: list[Item] = []
    for workspace in editor.workspaces:
        where = paths.abbreviate(workspace.root) if workspace.root is not None else ""
        note = "current" if workspace is frame.workspace else where
        key = str(workspace.root) if workspace.root is not None else f"#{workspace.name}"
        found.append(Item("project", key, workspace.name, note, workspace.id))
    return found


@source("buffer")
def _buffers(editor: Editor, frame: Frame) -> list[Item]:
    found: list[Item] = []
    for buffer in editor.buffers:
        if buffer.locals.get("unlisted"):
            continue  # one side of a diff: not a buffer anybody switches to
        owner = editor.workspaces.of(buffer)
        note = owner.name if owner is not None and owner is not frame.workspace else ""
        # A buffer that visits a file is that file, listed once (SEARCH S8).
        same = f"file\t{buffer.file}" if buffer.file is not None else ""
        found.append(Item("buffer", buffer.name, buffer.name, note, buffer.name, same=same))
    return found


def _walk(root: Path) -> list[str]:
    """The files under ROOT, each from ROOT with `/` between its parts."""
    found: list[str] = []
    for directory, names, files in os.walk(root):
        names[:] = sorted(
            n for n in names if not n.startswith(".") and n not in _SKIPPED_DIRECTORIES
        )
        relative = Path(directory).relative_to(root).as_posix()
        for name in sorted(files):
            found.append(name if relative == "." else f"{relative}/{name}")
            if len(found) >= MAX_FILES:
                return found
    return found


async def files_of(editor: Editor, root: Path) -> list[str]:
    """The files of the project at ROOT, asked for once for each time the
    files are said to have changed (SEARCH 3)."""
    cache: dict[Path, tuple[int, list[str]]] = editor.__dict__.setdefault("apropos_files", {})
    held = cache.get(root)
    generation = editor.files_generation
    if held is not None and held[0] == generation:
        return held[1]
    from rig import git

    listed: list[str] | None = None
    try:
        done = await git.git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
        if done.returncode == 0:
            listed = [name for name in done.stdout.split("\0") if name][:MAX_FILES]
    except Exception:  # noqa: BLE001 - no git, or no answer: look for ourselves
        listed = None
    if listed is None:
        listed = await asyncio.to_thread(_walk, root)
    cache[root] = (generation, listed)
    return listed


@source("file")
async def _files(editor: Editor, frame: Frame) -> list[Item]:
    root = frame.workspace.root
    if root is None:
        return []
    found: list[Item] = []
    for name in await files_of(editor, root):
        full = str(root / name)
        found.append(Item("file", full, name, "", full, same=f"file\t{full}"))
    return found


@source("bookmark")
def _bookmarks(editor: Editor, frame: Frame) -> list[Item]:
    from rig import bookmarks

    return [
        Item("bookmark", mark.name, mark.name, f"{paths.abbreviate(Path(mark.file))}:{mark.line}")
        for mark in bookmarks.of(editor).entries.values()
    ]


@source("command")
def _commands(editor: Editor, frame: Frame) -> list[Item]:
    bound = _keys_by_command(frame)
    found: list[Item] = []
    for item in commands_module.commands.values():
        keys = bound.get(item.name, "")
        note = f"{keys}  {item.summary}" if keys else item.summary
        same = f"command\t{item.name}"
        found.append(Item("command", item.name, item.name, note, item.name, same=same))
    return found


@source("mode")
def _mode(editor: Editor, frame: Frame) -> list[Item]:
    mine, options = _mode_things(editor, subject(frame).buffer)
    bound = _keys_by_command(frame)
    found: list[Item] = []
    for name, mode in mine.items():
        item = commands_module.lookup(name)
        if item is None:
            continue
        keys = bound.get(name, "")
        note = f"{mode} mode  {keys}  {item.summary}" if keys else f"{mode} mode  {item.summary}"
        same = f"command\t{name}"
        found.append(Item("mode", f"command {name}", name, note, ("command", name), same=same))
    for name, mode in options.items():
        option = options_module.options.get(name)
        if option is not None:
            note = f"{mode} mode  {_first_line(option.doc)}"
            same = f"option\t{name}"
            found.append(Item("mode", f"option {name}", name, note, ("option", name), same=same))
    return found


# Where a value comes from when it is the buffer's own, and not everybody's.
_OWN = ("buffer", "mode", "project")


def _shown(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 40 else text[:37] + "..."


@source("setting")
def _settings(editor: Editor, frame: Frame) -> list[Item]:
    buffer = subject(frame).buffer
    found: list[Item] = []
    for option in options_module.options.values():
        _, value = buffer.options.origin(option.name)
        note = f"{_shown(value)}  {_first_line(option.doc)}"
        same = f"option\t{option.name}"
        found.append(Item("setting", option.name, option.name, note, option.name, same=same))
    return found


@source("local")
def _locals(editor: Editor, frame: Frame) -> list[Item]:
    buffer = subject(frame).buffer
    found: list[Item] = []
    for option in options_module.options.values():
        origin, value = buffer.options.origin(option.name)
        if origin in _OWN:
            note = f"{_shown(value)}  from the {origin}"
            what = ("option", option.name)
            same = f"option\t{option.name}"
            found.append(Item("local", f"option {option.name}", option.name, note, what, same=same))
    for name in sorted(str(key) for key in buffer.locals):
        if not name.startswith("_"):
            note = f"{_shown(buffer.locals[name])}  a variable of {buffer.name}"
            found.append(Item("local", f"variable {name}", name, note, ("variable", name)))
    return found


@source("help")
def _help(editor: Editor, frame: Frame) -> list[Item]:
    found: list[Item] = []
    for item in commands_module.commands.values():
        found.append(
            Item(
                "help",
                f"command {item.name}",
                item.name,
                f"command  {item.summary}",
                ("command", item.name),
            )
        )
    for option in options_module.options.values():
        note = f"option  {_first_line(option.doc)}"
        found.append(
            Item("help", f"option {option.name}", option.name, note, ("option", option.name))
        )
    return found


@source("key")
def _keys(editor: Editor, frame: Frame) -> list[Item]:
    found: dict[str, Item] = {}
    for keymap in editor.dispatcher.active_keymaps(frame, subject(frame)):
        for sequence, name in keymap.bindings():
            keys = keys_module.describe(list(sequence))
            if keys in found:
                continue  # an earlier keymap's binding is the one that the key runs
            item = commands_module.lookup(name)
            note = f"{name}  {item.summary}" if item is not None else name
            found[keys] = Item("key", keys, keys, note, name)
    return list(found.values())


@source("symbol")
def _symbols(editor: Editor, frame: Frame) -> list[Item]:
    """The symbols of the buffer that the search is about (ENGINE 5.9)."""
    from rig import outline

    buffer: Buffer = subject(frame).buffer
    symbols = outline.symbols_of(buffer)
    return [
        Item(
            "symbol",
            f"{buffer.name}\t{index}",
            symbol.name,
            outline.described(buffer, symbols, index),
            (buffer.name, symbol.at),
            position=index,
        )
        for index, symbol in enumerate(symbols)
    ]


# -- the search ------------------------------------------------------------------------------


async def items_of(editor: Editor, frame: Frame, kinds: Iterable[str]) -> list[Item]:
    """Every item of KINDS.  A source that fails is reported and passed over."""
    found: list[Item] = []
    for kind in kinds:
        for fn in list(sources.get(kind, ())):
            try:
                listed = fn(editor, frame)
                if isinstance(listed, Awaitable):
                    listed = await listed
                found.extend(listed)
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 - one source must not empty the list
                editor.report_exception(f"listing {kind}s to search", error)
    return found


@provisional("0.1")
async def search(
    editor: Editor, frame: Frame, query: str, limit: int = MAX_SHOWN, *, view: Any = None
) -> list[Item]:
    """What QUERY finds, best first (doc/SEARCH.md).  VIEW is the view the
    search is about, where that is not the one with the keyboard."""
    if view is not None:
        about.set(view)  # for this task, and what it awaits
    kinds, wanted = split(query)
    usage = usage_of(editor)
    # Each thing once, among the kinds that were asked for: a kind that was
    # not asked for hides nothing.
    items = once(await items_of(editor, frame, kinds))
    if not wanted and query[:1] not in PREFIXES:
        # Nothing typed: what was used, then the buffers and the projects (SEARCH S4).
        items = [i for i in items if usage.score(i) > 0 or i.kind in ("buffer", "project")]
    return order(items, wanted, usage.score)[:limit]
