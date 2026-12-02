"""What the user agreed to run from a project's file (EXTENSIONS 8.1).

A project's settings file is data, and a command line or a launch that it
names is code from the project's directory.  Each is run only once the user
has seen all of it and agreed, and what they agreed to is kept here: by the
project's root and the name, the exact text.  A text that has changed since
is not the text that was agreed to.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, cast

from rig import paths

FORMAT = 1


def _table(file: str, key: str) -> dict[str, dict[str, str]]:
    """Root, then name, to the text that the user agreed to."""
    try:
        data = json.loads((paths.data_dir() / file).read_text(encoding="utf-8"))
        table: Any = data[key] if data.get("format") == FORMAT else {}
    except OSError, ValueError, KeyError, AttributeError:
        return {}
    kept: dict[str, dict[str, str]] = {}
    if isinstance(table, dict):
        for root, texts in cast(dict[Any, Any], table).items():
            if isinstance(texts, dict):
                kept[str(root)] = {
                    str(name): str(text) for name, text in cast(dict[Any, Any], texts).items()
                }
    return kept


def agreed(file: str, key: str, root: Path, name: str) -> str | None:
    """The text that the user agreed to run as NAME in ROOT, if any.  FILE
    is the file of the data directory that keeps the answers, and KEY the
    name of its table."""
    return _table(file, key).get(str(root), {}).get(name)


def agree(file: str, key: str, root: Path, name: str, text: str) -> None:
    """Keep that the user agreed to run TEXT as NAME in ROOT."""
    table = _table(file, key)
    table.setdefault(str(root), {})[name] = text
    path = paths.data_dir() / file
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump({"format": FORMAT, key: table}, out, indent=1)
    os.replace(tmp, path)
