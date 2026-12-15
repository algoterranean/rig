"""The settings editor's engine (doc/SETTINGS.md): what there is to set, said
in a form a frontend can draw, and the writing of a value into the file it
belongs in.

There is no store here.  A value for everything is a line of the
application's `settings.toml`, and a value for one project a line of that
project's; this module reads those files to say what they give, and changes
one line of one of them when asked.  Reading the file again, which the rest
of the editor does already, is what applies it.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import tempfile
import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from rig import meta, paths, project
from rig import options as options_module
from rig.errors import RigError
from rig.options import Option
from rig.safeio import read_regular

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.text.buffer import Buffer
    from rig.window import Frame

USER, PROJECT = "user", "project"
# Headings in the order they are listed; one not here comes after, by name.
GROUPS = (
    "Editor", "Appearance", "Workbench", "Keys", "Files and session", "Clipboard", "Syntax",
    "Processes", "Debugging", "Extensions", "Other",
)  # fmt: skip
REMOVE: Any = object()  # in place of a value: take the key away
MAX_STATEMENT = 400  # lines one value may run over before the file is given up on
_HEADER = re.compile(r"^\s*(\[\[?)\s*([^\[\]#]*?)\s*\]\]?\s*(?:#.*)?$")
_KEY = re.compile(r"""^\s*(?:([A-Za-z0-9_-]+)|"((?:[^"\\]|\\.)*)"|'([^']*)')\s*=""")


class SettingsError(RigError):
    """A setting could not be written.  What it says is for the user."""


# -- the text of a settings file ---------------------------------------------------------------


def format_value(value: Any) -> str:
    """VALUE as TOML."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise SettingsError("a number in a settings file must be finite")
        return repr(value)
    if isinstance(value, str):
        # JSON's string is TOML's basic string, but for DEL, which TOML wants escaped.
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007F")
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(format_value(item) for item in cast(list[Any], value)) + "]"
    if isinstance(value, dict):
        items = cast(dict[Any, Any], value).items()
        inner = ", ".join(f"{format_value(str(key))} = {format_value(item)}" for key, item in items)
        return "{" + inner + "}" if inner else "{}"
    raise SettingsError(f"a {type(value).__name__} cannot be written in a settings file")


def _statements(lines: list[str]) -> list[tuple[str, int, int, str | None]]:
    """What a TOML file's lines are: ("blank" | "header" | "key", first line,
    line after the last, and the table's name or the key's).  A key's name is
    None where it is not one plain key (`a.b = 1`)."""
    found: list[tuple[str, int, int, str | None]] = []
    at = 0
    while at < len(lines):
        line = lines[at]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            found.append(("blank", at, at + 1, None))
            at += 1
            continue
        header = _HEADER.match(line)
        if header is not None and stripped.startswith("["):
            name = (
                header.group(2) if header.group(1) == "[" else None
            )  # `[[x]]` is not a table to set in
            found.append(("header", at, at + 1, name))
            at += 1
            continue
        # A statement, over as many lines as it takes to be one.
        end = at + 1
        while True:
            try:
                tomllib.loads("".join(lines[at:end]))
                break
            except tomllib.TOMLDecodeError:
                end += 1
                if end > len(lines) or end - at > MAX_STATEMENT:
                    raise SettingsError(
                        f"line {at + 1} of the file is not something this can read"
                    ) from None
        key = _KEY.match(line)
        name = None
        if key is not None:
            name = key.group(1) or key.group(3)
            if name is None and key.group(2) is not None:
                name = (
                    str(json.loads(f'"{key.group(2)}"')) if "\\" in key.group(2) else key.group(2)
                )
        found.append(("key", at, end, name))
        at = end
    return found


def edit(text: str, name: str, value: Any) -> str:
    """TEXT, a settings file, with the key NAME of its `[options]` table set
    to VALUE, or taken away if VALUE is REMOVE.  Everything else in the file
    is as it was.  SettingsError if the file is not one this can be sure of."""
    try:
        before = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"the file does not parse ({exc}); correct it by hand first") from None
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    statements = _statements(lines)
    # The `[options]` table: from its heading to the next heading.
    start = end = None
    for index, (kind, _first, _last, table) in enumerate(statements):
        if kind == "header":
            if start is not None:
                end = index
                break
            if table == "options":
                start = index + 1
    if start is None:
        if "options" in before:
            raise SettingsError(
                "the file gives its options in a form this does not write "
                "(not an [options] table); edit it by hand"
            )
        if value is REMOVE:
            return text
        if lines and not lines[-1].endswith(("\n", "\r")):
            lines[-1] += newline
        if lines and lines[-1].strip():
            lines.append(newline)
        lines += [f"[options]{newline}", f"{_key(name)} = {format_value(value)}{newline}"]
    else:
        section = statements[start : end if end is not None else len(statements)]
        mine = [s for s in section if s[0] == "key" and s[3] == name]
        if any(s[0] == "key" and s[3] is None for s in section) and not mine:
            # A dotted key in there may be this one under another spelling.
            if name in cast(dict[str, Any], before.get("options", {})):
                raise SettingsError(
                    f"{name} is written in a form this does not change; edit it by hand"
                )
        if value is REMOVE:
            for _kind, first, last, _name in reversed(mine):
                del lines[first:last]
        else:
            new = f"{_key(name)} = {format_value(value)}{newline}"
            if mine:
                _kind, first, last, _name = mine[0]
                for _k, a, b, _n in reversed(mine[1:]):
                    del lines[a:b]
                lines[first:last] = [new]
            else:
                # After the table's last line that says something: before the
                # blank lines and comments that lead to the next table.
                said = [s for s in section if s[0] == "key"]
                at = said[-1][2] if said else statements[start - 1][2]
                if at > 0 and not lines[at - 1].endswith(("\n", "\r")):
                    lines[at - 1] += newline
                lines.insert(at, new)
    after_text = "".join(lines)
    # What was written is read back: it must parse, say what was meant, and
    # say nothing else differently.
    try:
        after = tomllib.loads(after_text)
    except tomllib.TOMLDecodeError as exc:
        raise SettingsError(f"the change would leave a file that does not parse ({exc})") from None
    expected = json.loads(json.dumps(before, default=str))
    table = expected.setdefault("options", {})
    if value is REMOVE:
        table.pop(name, None)
        if not table and "options" not in before:
            del expected["options"]
    else:
        table[name] = json.loads(json.dumps(value))
    if json.loads(json.dumps(after, default=str)) != expected:
        raise SettingsError("the change could not be made without disturbing the rest of the file")
    return after_text


def _key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else format_value(name)


# -- what there is to set ------------------------------------------------------------------------


def title(name: str) -> str:
    """`tab_width` as a heading: Tab Width."""
    return " ".join(word.capitalize() for word in name.replace("-", "_").split("_") if word)


def _plain(value: Any) -> tuple[bool, Any]:
    """(whether VALUE can be sent and written as it is, VALUE or how it reads)."""
    try:
        sent = json.loads(json.dumps(value))
    except TypeError, ValueError:
        return False, repr(value)
    return sent == value, sent if sent == value else repr(value)


def kind_of(option: Option) -> str:
    """Which control suits OPTION (doc/SETTINGS.md 3)."""
    types = option.type if isinstance(option.type, tuple) else (option.type,)
    plain, default = _plain(option.default)
    if option.choices is not None:
        return "choice"
    if types == (bool,):
        return "boolean"
    if types == (int,):
        return "integer"
    if set(types) <= {int, float}:
        return "number"
    if types == (str,):
        return "string"
    if types == (list,) and plain and all(isinstance(item, str) for item in default):
        return "list"
    return "other"


def user_file() -> Path:
    return paths.settings_file()


def project_root(frame: Frame) -> Path | None:
    """The directory whose settings file is the Project scope's, if the
    frame's project has one of its own."""
    root = frame.workspace.root
    if root is None:
        return None
    with contextlib.suppress(OSError):
        if root.resolve() == paths.meta_dir().resolve():
            return None  # the default project: its settings are the application's
    return root


def project_file(frame: Frame) -> Path | None:
    root = project_root(frame)
    return None if root is None else root / project.DIRECTORY / project.FILE


_read_cache: dict[tuple[str, bool], tuple[tuple[int, int] | None, project.Project | None]] = {}


def _read(file: Path, trusted: bool) -> project.Project | None:
    """FILE as a settings file, or None if there is none.  Read again only
    when the file has changed: the description is asked for often."""
    try:
        status = file.stat()
        stamp = (status.st_mtime_ns, status.st_size)
    except OSError:
        stamp = None
    key = (str(file), trusted)
    cached = _read_cache.get(key)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    found = None if stamp is None else project.read(file.parent, trusted=trusted, file=file)
    if len(_read_cache) > 64:
        _read_cache.clear()
    _read_cache[key] = (stamp, found)
    return found


def _scope(file: Path, label: str, found: project.Project | None) -> dict[str, Any]:
    state: dict[str, Any] = {"label": label, "file": str(file), "error": None}
    if found is not None and found.error is not None:
        state["error"] = f"The file cannot be read: {found.error}"
    elif found is not None and found.skipped:
        state["skipped"] = list(found.skipped)
    return state


def describe(frame: Frame) -> dict[str, Any]:
    """Everything the settings view shows, for FRAME (doc/SETTINGS.md 4)."""
    editor = frame.editor
    user = _read(user_file(), True)
    scopes: dict[str, Any] = {USER: _scope(user_file(), "User", user)}
    file = project_file(frame)
    mine = None
    if file is not None:
        mine = _read(file, False)
        scopes[PROJECT] = _scope(file, f"Project ({frame.workspace.name})", mine)
    user_values = user.general if user is not None and user.error is None else {}
    project_values = mine.general if mine is not None and mine.error is None else {}
    store = editor.option_store
    entries: list[dict[str, Any]] = []
    for name in sorted(options_module.options):
        option = options_module.options[name]
        kind = kind_of(option)
        plain, default = _plain(option.default)
        entry: dict[str, Any] = {
            "name": name,
            "title": title(name),
            "group": option.group,
            "doc": option.doc,
            "kind": kind if plain or kind != "other" else "other",
            "default": default,
            "project": bool(option.project),
            "values": {},
        }
        if option.secret:
            entry["secret"] = True  # its field hides what is typed (S13)
        choices = option.allowed()
        if choices is not None:
            entry["choices"] = [_plain(choice)[1] for choice in choices]
            if option.choice_info is not None:
                # Beside each choice: what it is called, and its heading.
                entry["choices_shown"] = [list(option.choice_info(choice)) for choice in choices]
        if option.minimum is not None:
            entry["minimum"] = option.minimum
        if option.maximum is not None:
            entry["maximum"] = option.maximum
        if name in user_values:
            entry["values"][USER] = _plain(user_values[name])[1]
        if name in project_values and option.project:
            entry["values"][PROJECT] = _plain(project_values[name])[1]
        # What code set, where that is not what the User file says: it is
        # the one in force, and the file's line is not.
        found, value = store.get(name)
        if found and (name not in user_values or user_values[name] != value):
            entry["code"] = _plain(value)[1]
        entries.append(entry)
    order = {group: index for index, group in enumerate(GROUPS)}
    groups = sorted(
        {entry["group"] for entry in entries}, key=lambda g: (order.get(g, len(order)), g)
    )
    return {"scopes": scopes, "groups": groups, "settings": entries}


# -- writing ---------------------------------------------------------------------------------------


def _target(frame: Frame, scope: str, name: str) -> tuple[Option, Path, Path | None]:
    option = options_module.options.get(options_module.resolve(name))
    if option is None:
        raise SettingsError(f"There is no setting called {name}")
    if scope == USER:
        return option, user_file(), None
    if scope != PROJECT:
        raise SettingsError(f"There is no scope called {scope}")
    root = project_root(frame)
    if root is None:
        raise SettingsError("This project has no settings of its own")
    if not option.project:
        raise SettingsError(f"{option.name} is not a setting a project may set; set it for User")
    return option, root / project.DIRECTORY / project.FILE, root


def _buffer_of(editor: Editor, file: Path) -> Buffer | None:
    with contextlib.suppress(OSError):
        resolved = file.resolve()
        for buffer in editor.buffers:
            if buffer.file is not None and buffer.file.resolve() == resolved:
                return buffer
    return None


def _write(frame: Frame, scope: str, name: str, value: Any) -> None:
    editor = frame.editor
    option, file, root = _target(frame, scope, name)
    if value is not REMOVE:
        if not _plain(value)[0] or kind_of(option) == "other":
            raise SettingsError(f"{option.name} cannot be set from here; edit the file")
        try:
            value = option.check(value)
        except (TypeError, ValueError) as exc:
            raise SettingsError(_sentence(str(exc), option)) from None
        # An option that takes a value it does not offer (a theme that is yet
        # to be defined) takes it from a file written by hand, not from here.
        allowed = option.allowed()
        if allowed is not None and value not in allowed:
            raise SettingsError(f"{title(option.name)} has no choice called {value}")
    file = _real(file)
    buffer = _buffer_of(editor, file)
    if buffer is not None and buffer.modified:
        raise SettingsError(
            f"{file.name} is open with changes that are not saved; save it or discard them first"
        )
    # What the file says now, whatever a buffer of it says: it may have been
    # changed from outside since the buffer read it.
    try:
        data = read_regular(file, project.MAX_SIZE + 1)
        if len(data) > project.MAX_SIZE:
            raise SettingsError(f"{file} is too large to be a settings file")
        text = data.decode("utf-8")
    except FileNotFoundError:
        text = ""
    except (OSError, UnicodeDecodeError) as exc:
        raise SettingsError(f"{file} cannot be read: {exc}") from None
    text = text.removeprefix("\ufeff")
    if buffer is not None and buffer.text != text.replace("\r\n", "\n"):
        # Changed on disk under an unchanged buffer: the buffer takes the
        # file's text before the one line is changed in it.
        buffer.replace(0, len(buffer), text.replace("\r\n", "\n"))
        buffer.saved_tick = buffer.tick
    changed = edit(text, option.name, value)
    if changed == text:
        return
    try:
        if buffer is not None:
            # The buffer and the file stay one: its saving is what has the
            # file read again, as when it is edited by hand.
            buffer.replace(0, len(buffer), changed.replace("\r\n", "\n"))
            buffer.save()
            return
        _replace(file, changed)
    except OSError as exc:
        raise SettingsError(f"{file} cannot be written: {exc}") from None
    if root is None:
        meta.load(editor)
    else:
        editor.projects.reload()  # every project's: this file may be new, and nearer some buffers
    editor.update_frames()


def _real(file: Path) -> Path:
    """FILE, or what it is a link to: it is the file itself that is read and
    replaced, so that a link to a file kept elsewhere stays a link."""
    with contextlib.suppress(OSError, RuntimeError):
        if file.is_symlink():
            return file.resolve()
    return file


def _replace(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    handle, tmp = tempfile.mkstemp(prefix=f".{file.name}.", dir=file.parent)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="") as out:
            out.write(text)
        with contextlib.suppress(OSError):
            os.chmod(tmp, file.stat().st_mode & 0o7777)
        os.replace(tmp, file)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _sentence(said: str, option: Option) -> str:
    """What an option's check said, as the view says it: about the setting by its title."""
    said = said.replace(f"option {option.name}", title(option.name))
    return said[:1].upper() + said[1:]


def set_value(frame: Frame, scope: str, name: str, value: Any) -> None:
    """Write VALUE for the setting NAME into SCOPE's file, and have it apply."""
    _write(frame, scope, name, value)


def unset(frame: Frame, scope: str, name: str) -> None:
    """Take the setting NAME out of SCOPE's file, and have that apply."""
    _write(frame, scope, name, REMOVE)
