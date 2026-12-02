"""The kernels that are installed (doc/NOTEBOOKS.md section 8): the
`kernel.json` files in the directories that Jupyter uses.  Nothing here
needs a package of Jupyter's, and nothing here starts a process."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

# The names that the specification of an environment's own kernel gives its
# program: the Python that is first on the path of whoever starts it.
_PYTHONS = ("python", "python3")


@dataclass(frozen=True)
class Spec:
    """One kernel that can be started."""

    name: str  # the name of its directory, which a notebook's metadata keeps
    directory: Path
    argv: tuple[str, ...]
    display_name: str
    language: str = ""
    interrupt_mode: str = "signal"
    env: Mapping[str, str] = field(default_factory=dict[str, str])
    metadata: Mapping[str, Any] = field(default_factory=dict[str, Any])
    # The environment that it was found in, if it was found in one.
    prefix: Path | None = None

    @property
    def python(self) -> str | None:
        """The Python that runs the kernel, if a Python does and the
        specification says which."""
        program = self.argv[0] if self.argv else ""
        name = Path(program).name.lower()
        return program if Path(program).is_absolute() and name.startswith("python") else None

    def label(self) -> str:
        """What a list of kernels calls it: its name, and where it is."""
        where = self.prefix if self.prefix is not None else self.directory.parent.parent
        return f"{self.display_name} ({_short(where)})"

    def for_helper(self) -> dict[str, Any]:
        """The specification as the helper is given it."""
        return {
            "name": self.name,
            "dir": str(self.directory),
            "argv": list(self.argv),
            "display_name": self.display_name,
            "language": self.language,
            "interrupt_mode": self.interrupt_mode,
            "env": dict(self.env),
            "metadata": dict(self.metadata),
        }


def _short(path: Path) -> str:
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home) :] if text == home or text.startswith(home + os.sep) else text


def python_of(prefix: Path) -> Path:
    """Where the Python of the environment at PREFIX is."""
    if sys.platform == "win32":
        return prefix / "Scripts" / "python.exe"
    return prefix / "bin" / "python"


def load(directory: Path, prefix: Path | None = None) -> Spec | None:
    """The specification in DIRECTORY, or None if it has none that can be read.

    PREFIX is the environment that the directory is in.  A specification
    there that names its program `python` means that environment's Python,
    and is given it: the engine's own path may lead to another."""
    try:
        raw: Any = json.loads((directory / "kernel.json").read_text(encoding="utf-8"))
    except OSError, ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    found = cast("dict[str, Any]", raw)
    argv: Any = found.get("argv")
    if not isinstance(argv, list) or not argv:
        return None
    words = [str(word) for word in cast("list[Any]", argv)]
    if prefix is not None and words[0].lower() in _PYTHONS:
        own = python_of(prefix)
        if own.exists():
            words[0] = str(own)
    env: Any = found.get("env")
    metadata: Any = found.get("metadata")
    return Spec(
        name=directory.name.lower(),
        directory=directory,
        argv=tuple(words),
        display_name=str(found.get("display_name") or directory.name),
        language=str(found.get("language") or ""),
        interrupt_mode=str(found.get("interrupt_mode") or "signal"),
        env={str(k): str(v) for k, v in cast("dict[Any, Any]", env).items()}
        if isinstance(env, dict)
        else {},
        metadata=cast("dict[str, Any]", metadata) if isinstance(metadata, dict) else {},
        prefix=prefix,
    )


def _user_dir(environ: Mapping[str, str], home: Path) -> Path:
    if environ.get("JUPYTER_DATA_DIR"):
        return Path(environ["JUPYTER_DATA_DIR"])
    if sys.platform == "darwin":
        return home / "Library" / "Jupyter"
    if sys.platform == "win32":
        return Path(environ.get("APPDATA") or home) / "jupyter"
    return Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share") / "jupyter"


def places(
    roots: Sequence[Path] = (),
    *,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
    own: Path | None = None,
) -> list[tuple[Path, Path | None]]:
    """Where specifications are looked for, each (a directory of kernels,
    the environment that it is in), the first to be believed first.

    ROOTS are the directory of the project and that of the notebook, whose
    `.venv` and `venv` are environments that the notebook is likely to want.
    OWN is the environment of the Python that runs the editor.  An editor
    that was started from an environment has no variable that says so."""
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else home
    found: list[tuple[Path, Path | None]] = []
    prefixes: list[Path] = []
    for root in roots:
        prefixes += [root / ".venv", root / "venv"]
    prefixes += [
        Path(environ[name]) for name in ("VIRTUAL_ENV", "CONDA_PREFIX") if environ.get(name)
    ]
    prefixes.append(Path(sys.prefix) if own is None else own)
    for prefix in prefixes:
        found.append((prefix / "share" / "jupyter" / "kernels", prefix))
    for part in (environ.get("JUPYTER_PATH") or "").split(os.pathsep):
        if part:
            found.append((Path(part) / "kernels", None))
    found.append((_user_dir(environ, home) / "kernels", None))
    if sys.platform == "win32":
        if environ.get("PROGRAMDATA"):
            found.append((Path(environ["PROGRAMDATA"]) / "jupyter" / "kernels", None))
    else:
        found.append((Path("/usr/local/share/jupyter/kernels"), None))
        found.append((Path("/usr/share/jupyter/kernels"), None))
    seen: set[Path] = set()
    unique: list[tuple[Path, Path | None]] = []
    for directory, prefix in found:
        if directory not in seen:
            seen.add(directory)
            unique.append((directory, prefix))
    return unique


def find(
    roots: Sequence[Path] = (),
    *,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
    own: Path | None = None,
) -> list[Spec]:
    """Every kernel that is installed, in the order of `places`.  Two
    environments may each have a kernel of one name: both are listed."""
    found: list[Spec] = []
    for directory, prefix in places(roots, environ=environ, home=home, own=own):
        try:
            entries = sorted(entry for entry in directory.iterdir() if entry.is_dir())
        except OSError:
            continue
        for entry in entries:
            spec = load(entry, prefix)
            if spec is not None:
                found.append(spec)
    return found


def choose(specs: list[Spec], name: str) -> list[Spec]:
    """SPECS with those named NAME first: the name is what a notebook's
    metadata says that it was last run with."""
    return sorted(specs, key=lambda spec: spec.name != name.lower()) if name else list(specs)
