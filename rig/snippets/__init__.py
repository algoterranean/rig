"""Snippets (doc/TYPING.md 3): what one is, where they come from, and which
of them belong to a buffer.

The standard set is in `rig/snippets/standard`.  An extension adds its own
with `add`.  The user's are files in the configuration directory, and a
project's are files in its `.rig/snippets`.  A project's files are data, as
its settings file is: they are read without asking, and nothing in them
runs.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig import paths, project
from rig.ownership import caller_module, ownership
from rig.safeio import read_regular
from rig.snippets import body as body_module
from rig.stability import provisional

if TYPE_CHECKING:
    from rig.text.buffer import Buffer

STANDARD = Path(__file__).resolve().parent / "standard"
DIRECTORY = "snippets"  # in the configuration directory, and in a project's `.rig`
MAX_SIZE = 1_000_000  # bytes of a snippet file that are read
ALL = "all"  # the name of the file whose snippets are for every mode


@provisional("0.1")
@dataclass(frozen=True)
class Snippet:
    """A template: a name, the text that it gives, and what expands it."""

    name: str
    body: str
    trigger: str = ""  # empty: only `snippet.insert` reaches it
    modes: tuple[str, ...] = ()  # empty: every mode
    description: str = ""
    # Whether it expands as soon as its trigger has been typed (TYPING 3.6).
    auto: bool = False
    source: str = ""  # the file or the module that it came from

    def nodes(self) -> tuple[body_module.Node, ...]:
        return _parsed(self.body)


_parse_cache: dict[str, tuple[body_module.Node, ...]] = {}


def _parsed(text: str) -> tuple[body_module.Node, ...]:
    found = _parse_cache.get(text)
    if found is None:
        if len(_parse_cache) > 2000:
            _parse_cache.clear()
        found = _parse_cache[text] = body_module.parse(text)
    return found


# -- the registry ----------------------------------------------------------------------

# What `add` was given, by (name, modes).  Evaluating this module again must
# not lose what other modules added.
added: dict[tuple[str, tuple[str, ...]], Snippet] = globals().get("added", {})
# The snippets of each directory that has been read, and what was wrong in it.
_read: dict[Path, tuple[list[Snippet], list[str]]] = globals().get("_read", {})
# Bumped whenever the answer of `for_buffer` may have changed.
_generation: list[int] = globals().get("_generation", [0])
_for_mode: dict[Any, _Table] = {}


@dataclass
class _Table:
    """The snippets of one kind of buffer."""

    by_name: dict[str, Snippet]
    triggers: dict[str, Snippet]
    auto: dict[str, Snippet]
    longest: int  # the length of the longest trigger


def _changed() -> None:
    _generation[0] += 1
    _for_mode.clear()


@provisional("0.1")
def add(snippet: Snippet) -> Snippet:
    """Add SNIPPET for the modes that it names.  Adding one with the same
    name and modes again replaces it.  What a module adds is removed when
    the module is unloaded."""
    owner = caller_module()
    if not snippet.source:
        snippet = replace(snippet, source=owner)
    key = (snippet.name, snippet.modes)
    added[key] = snippet
    ownership.record(owner, "snippet", key, lambda: remove(snippet.name, snippet.modes))
    _changed()
    return snippet


@provisional("0.1")
def remove(name: str, modes: tuple[str, ...] = ()) -> None:
    """Remove a snippet that `add` was given."""
    if added.pop((name, modes), None) is not None:
        ownership.forget("snippet", (name, modes))
        _changed()


@provisional("0.1")
def reload() -> None:
    """Forget what was read from files, so that it is read again when it is
    next needed."""
    _read.clear()
    _changed()


def directory(path: Path, *, trusted: bool) -> tuple[list[Snippet], list[str]]:
    """The snippets in the files of the directory PATH, and what was wrong
    with the files.  Read once, until `reload`."""
    found = _read.get(path)
    if found is None:
        snippets: list[Snippet] = []
        wrong: list[str] = []
        try:
            files = sorted(p for p in path.iterdir() if p.suffix in (".toml", ".json"))
        except OSError:
            files = []
        for file in files:
            try:
                read, said = load(file, trusted=trusted)
            except Exception as exc:
                # Whatever a file holds, it is one file that is not read: the
                # others are, and typing goes on.
                read, said = [], [f"{file.name}: {type(exc).__name__}: {exc}"]
            snippets.extend(read)
            wrong.extend(said)
        found = _read[path] = (snippets, wrong)
        if wrong:
            _report(wrong)
    return found


def _report(wrong: list[str]) -> None:
    from rig.editor import _current  # pyright: ignore[reportPrivateUsage]

    editor = _current.get(None)
    if editor is not None:
        shown = "; ".join(wrong[:3]) + (f"; and {len(wrong) - 3} more" if len(wrong) > 3 else "")
        editor.message(f"Snippets: {shown}", kind="warning")


def _mode_names(buffer: Buffer) -> list[str]:
    """The names of BUFFER's major mode and of the modes it is derived from,
    nearest first."""
    mode = buffer.mode
    names: list[str] = []
    for cls in type(mode).__mro__ if mode is not None else ():
        name = vars(cls).get("name")
        if isinstance(name, str) and name:
            names.append(name)
    return names


def _table(buffer: Buffer) -> _Table:
    names = _mode_names(buffer)
    root = project.root_of(buffer)
    key = (tuple(names), root)
    table = _for_mode.get(key)
    if table is not None:
        return table
    sources: list[Iterable[Snippet]] = [
        directory(STANDARD, trusted=True)[0],
        list(added.values()),
        directory(paths.config_dir() / DIRECTORY, trusted=True)[0],
    ]
    if root is not None:
        sources.append(directory(root / ".rig" / DIRECTORY, trusted=False)[0])

    def nearness(snippet: Snippet) -> int:
        """How near to the buffer's own mode the nearest of its modes is."""
        if not snippet.modes:
            return len(names) + 1
        return min(names.index(m) for m in snippet.modes if m in names)

    by_name: dict[str, Snippet] = {}
    for source in sources:
        mine = [s for s in source if not s.modes or any(m in names for m in s.modes)]
        # A later source replaces an earlier one, and within a source the
        # snippet for the nearer mode replaces the one for a parent.
        for snippet in sorted(mine, key=nearness, reverse=True):
            by_name[snippet.name] = snippet
    triggers: dict[str, Snippet] = {}
    for snippet in by_name.values():
        if snippet.trigger:
            triggers[snippet.trigger] = snippet
    table = _Table(
        by_name,
        triggers,
        {t: s for t, s in triggers.items() if s.auto},
        max((len(t) for t in triggers), default=0),
    )
    if len(_for_mode) > 200:
        _for_mode.clear()
    _for_mode[key] = table
    return table


@provisional("0.1")
def for_buffer(buffer: Buffer) -> dict[str, Snippet]:
    """The snippets that belong to BUFFER, by name."""
    return dict(_table(buffer).by_name)


@provisional("0.1")
def trigger_before(buffer: Buffer, pos: int) -> tuple[Snippet, int] | None:
    """The snippet whose trigger ends at POS, and where the trigger starts.
    The longest trigger is taken.  A trigger that begins with a word
    character is one only at the start of a word."""
    table = _table(buffer)
    if not table.triggers:
        return None
    line_start = buffer.line_start(buffer.line_of(pos))
    low = max(line_start, pos - table.longest)
    before = buffer[low:pos]
    is_word = buffer.syntax.table.is_word
    for length in range(len(before), 0, -1):
        snippet = table.triggers.get(before[-length:])
        if snippet is None:
            continue
        start = pos - length
        if is_word(snippet.trigger[0]) and start > 0 and is_word(buffer[start - 1]):
            continue
        return snippet, start
    return None


@provisional("0.1")
def automatic(buffer: Buffer, word: str) -> Snippet | None:
    """The automatic snippet of BUFFER whose trigger is WORD."""
    return _table(buffer).auto.get(word)


def has_automatic(buffer: Buffer) -> bool:
    return bool(_table(buffer).auto)


# -- files -----------------------------------------------------------------------------

_COMMENT = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/', re.DOTALL)
_TRAILING_COMMA = re.compile(r'"(?:\\.|[^"\\])*"|,(\s*[}\]])')


def _strict_json(text: str) -> str:
    """TEXT without the comments and the trailing commas that VS Code allows
    in a file of snippets."""
    text = _COMMENT.sub(lambda m: m.group() if m.group().startswith('"') else "", text)
    return _TRAILING_COMMA.sub(lambda m: m.group() if m.group(1) is None else m.group(1), text)


def _body(value: Any) -> str | None:
    if isinstance(value, str):
        # A body between triple quotes ends with the line break before them.
        return value.removesuffix("\n")
    if isinstance(value, list) and all(isinstance(line, str) for line in cast(list[Any], value)):
        return "\n".join(cast(list[str], value))
    return None


def _strings(value: Any) -> tuple[str, ...] | None:
    """A mode or a list of modes, or a trigger or a list of triggers."""
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in cast(list[Any], value)):
        return tuple(cast(list[str], value))
    return None


def load(file: Path, *, trusted: bool) -> tuple[list[Snippet], list[str]]:
    """The snippets in FILE, and what in it was skipped, each with the
    reason.  A snippet from a file that is not TRUSTED, which is a
    project's, is never automatic (TYPING T4)."""
    wrong: list[str] = []
    snippets: list[Snippet] = []
    try:
        text = read_regular(file, MAX_SIZE).decode("utf-8")
        if file.suffix == ".json":
            data: Any = json.loads(_strict_json(text))
        else:
            data = tomllib.loads(text)
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return [], [f"{file.name}: {exc}"]
    if not isinstance(data, dict):
        return [], [f"{file.name}: not a table of snippets"]
    by_file = () if file.stem == ALL else (file.stem,)
    for name, table in cast(dict[str, Any], data).items():
        where = f"{file.name}: {name}"
        if not isinstance(table, dict):
            wrong.append(f"{where} (not a table)")
            continue
        entry = cast(dict[str, Any], table)
        text_of = _body(entry.get("body"))
        if text_of is None:
            wrong.append(f"{where} (no body)")
            continue
        # VS Code's names are read too: `prefix` and `scope`.
        triggers = _strings(entry.get("trigger", entry.get("prefix", "")))
        modes = _strings(entry["modes"] if "modes" in entry else entry.get("scope", by_file))
        description = entry.get("description", "")
        auto = entry.get("auto", False)
        if triggers is None or modes is None or not isinstance(auto, bool):
            wrong.append(f"{where} (a trigger, a mode or `auto` is not what it should be)")
            continue
        if isinstance(description, list):
            description = " ".join(str(part) for part in cast(list[Any], description))
        nodes, too_deep = body_module.read(text_of)
        if too_deep:
            wrong.append(f"{where} (its stops are nested too deeply)")
            continue
        said = body_module.problems(nodes)
        if said:
            wrong.append(f"{where} ({said[0]})")
        if not trusted and any(
            not isinstance(node, body_module.Text) and node.transform is not None
            for node in body_module.walk(nodes)
        ):
            # A pattern is run on text, and one that is written to can take
            # for ever.  A file that was not written by the user has none.
            wrong.append(f"{where} (a project's snippet may not use a pattern)")
            continue
        if auto and not trusted:
            wrong.append(f"{where} (a project's snippet is not automatic)")
            auto = False
        modes = tuple(m for m in modes if m != ALL)
        for index, trigger in enumerate(triggers or ("",)):
            snippets.append(
                Snippet(
                    name if index == 0 else f"{name} ({trigger})",
                    text_of,
                    trigger,
                    modes,
                    str(description),
                    auto,
                    str(file),
                )
            )
    return snippets, wrong


def is_snippet_file(path: Path) -> bool:
    """Whether PATH is a file that snippets are read from."""
    return path.suffix in (".toml", ".json") and path.parent.name == DIRECTORY
