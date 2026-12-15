"""Names of files in an agent's message, which are links to the files
(doc/ACP.md 10.7, M5).

An agent's message often names a file of the project, in code (`doc/ACP.md`)
or as the address of a Markdown link (`[the doc](doc/ACP.md)`).  Such a name
is a link that opens the file in Rig, when the file exists.  A name may end
in a line, and a column after it: `rig/window.py:160`, `rig/window.py:160:5`,
or `rig/window.py#L160` in an address.

The work is in three parts, so that the disk is not touched as a message is
drawn:

- `rig.agent.markup` marks each name that looks like a file's, with the
  property `FILE`.  That is a pure function of the text.
- `wanted` gives the names of a message that have not been looked for yet,
  and `check` looks for them, away from the loop.  The answers are kept with
  the message, and a name is looked for once (M5).
- `resolve` turns the marks of the names into links, for the files that
  exist, and leaves the other names as they were written.

A relative name is a file under the session's directory, which is the
project's root or the session's worktree.  An absolute name, or one that
begins with `~`, is a file wherever it is.  A directory is not a link.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from rig import paths

# The property of a mark that `rig.agent.markup` puts on a name that may be
# a file's: the name as it was written, with its line if it has one.  A
# mark that has it is never put on the buffer: `resolve` takes it away.
FILE = "file_name"

# What a link to a file is, in the property `LINK` of `rig.agent.transcript`.
OPEN = "file"

# A name longer than this is not looked for.
LONGEST = 1024

# A line and a column at the end of a name: `:160`, `:160:5`, `#L160`,
# `#L160C5` or `#L160-L170`.
_LINE = re.compile(r"(?::(\d{1,9})(?::(\d{1,9}))?|#L(\d{1,9})(?:C(\d{1,9}))?(?:-L?\d{1,9})?)$")
# A name of a file: nothing that code has and a path does not, a space only
# between words, and a `/` or a `.` in it, so that a word in code (`True`)
# is not looked for.
_NAME = re.compile(r"[\w.@+~/-]+(?: [\w.@+~/-]+)*")
_ALL_DOTS = re.compile(r"\.+")


def target(name: str) -> tuple[str, int, int] | None:
    """The file that NAME may name, as it was written, with its line and
    its column (0 for none), or None if NAME does not look like a file's
    name.  A Markdown link's address, `https://...` or `file:///...`, is not
    a file's name: such an address is opened as M5 says."""
    text = name.strip()
    if not text or len(text) > LONGEST:
        return None
    line = column = 0
    found = _LINE.search(text)
    if found is not None:
        line = int(found[1] or found[3])
        column = int(found[2] or found[4] or 0)
        text = text[: found.start()]
    if not _NAME.fullmatch(text) or _ALL_DOTS.fullmatch(text.replace("/", "")):
        return None
    if "/" not in text and "." not in text:
        return None
    if text.endswith("/"):
        return None  # a directory
    return text, line, column


def wanted(
    marks: Iterable[tuple[int, int, Mapping[str, Any]]], known: Mapping[str, Any]
) -> list[str]:
    """The files named in MARKS, without their lines, that KNOWN, the
    answers kept so far, has none for."""
    found: dict[str, None] = {}
    for _start, _end, props in marks:
        named = target(props.get(FILE) or "")
        if named is not None and named[0] not in known:
            found[named[0]] = None
    return list(found)


def check(root: Path, names: Sequence[str]) -> dict[str, str | None]:
    """For each of NAMES, the file that it names, if there is such a file,
    or None.  A relative name is looked for under ROOT.  This touches the
    disk: it is run away from the loop."""
    found: dict[str, str | None] = {}
    for name in names:
        try:
            file = Path(name).expanduser()
            if not file.is_absolute():
                file = root / file
            found[name] = os.path.normpath(file) if file.is_file() else None
        except OSError, ValueError, RuntimeError:
            found[name] = None
    return found


def resolve(
    marks: Sequence[tuple[int, int, Mapping[str, Any]]],
    known: Mapping[str, str | None],
    link: str,
    face_link: str,
    face_clickable: str,
) -> list[tuple[int, int, Mapping[str, Any]]]:
    """MARKS with each name of a file that KNOWN, by the file's name
    without its line, says exists made a link:
    in the face FACE_LINK, with the pointer of FACE_CLICKABLE, the file in
    `help`, and in the property LINK what a click does, `(OPEN, file, line,
    column)`.  A name whose file does not exist, or has not been looked for
    yet, is left as it was drawn without the property FILE."""
    out: list[tuple[int, int, Mapping[str, Any]]] = []
    for start, end, props in marks:
        name = props.get(FILE)
        if name is None:
            out.append((start, end, props))
            continue
        rest = {key: value for key, value in props.items() if key != FILE}
        named = target(name)
        file = known.get(named[0]) if named is not None else None
        if named is None or file is None:
            if rest:
                out.append((start, end, rest))
            continue
        _name, line, column = named
        shown = paths.abbreviate(Path(file)) + (f":{line}" if line else "")
        if "help" not in rest:
            # A name in code: it is drawn as a link, as one in Markdown is.
            out.append((start, end, {"face": face_link}))
        rest.update({"help": shown, "face": face_clickable, link: (OPEN, file, line, column)})
        out.append((start, end, rest))
    return out
