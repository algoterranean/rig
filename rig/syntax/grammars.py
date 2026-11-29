"""Grammars the editor builds for itself (doc/GRAMMARS.md).

A tree-sitter grammar is C: a generated `parser.c` and, for some, a
hand-written `scanner.c`.  Most grammars' Python packages cannot be loaded on
a free-threaded Python (ENGINE 5.9), so this module does without them: it
fetches a grammar's sources at a pinned release, checks them against a
pinned checksum, compiles them with the system's C compiler into a shared
library, and that library is loaded with `ctypes`.

Nothing here runs unless the user asks for a grammar by name.  Nothing is
fetched when the editor starts, or when a file is opened.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import urllib.request
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from rig import paths

MANIFEST = Path(__file__).with_name("grammars.toml")
MAX_ARCHIVE = 64 * 1024 * 1024  # bytes: no grammar's sources are near this
FETCH_TIMEOUT = 120.0
COMPILE_TIMEOUT = 600.0
# The files of a grammar's source directory that are compiled.  A scanner in
# C++ is not: none of the grammars pinned has one.
SOURCES = ("parser.c", "scanner.c")
RECORD = "installed.json"
NAME = re.compile(r"[a-z0-9][a-z0-9_]*")  # what a grammar may be called


class GrammarError(Exception):
    """A grammar could not be fetched, checked, built or loaded.  What it
    says is for the user to read."""


@dataclass(frozen=True)
class Pin:
    """One grammar as the manifest names it."""

    name: str
    url: str
    sha256: str
    version: str
    source: str  # the directory in the archive that holds parser.c
    symbol: str  # the function the library exports


def pins(manifest: Path = MANIFEST) -> dict[str, Pin]:
    """The grammars that can be built, by name."""
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    found: dict[str, Pin] = {}
    for name, entry in data.items():
        if not NAME.fullmatch(name):
            raise GrammarError(f"{name!r} in {manifest.name} is not a name a grammar may have")
        found[name] = Pin(
            name=name,
            url=str(entry["url"]),
            sha256=str(entry["sha256"]).lower(),
            version=str(entry["version"]),
            source=str(entry["source"]),
            symbol=str(entry.get("symbol", f"tree_sitter_{name}")),
        )
    return found


def directory() -> Path:
    """Where built grammars are kept: `$RIG_GRAMMARS_DIR`, or `grammars`
    in the data directory."""
    named = os.environ.get("RIG_GRAMMARS_DIR")
    return Path(named) if named else paths.data_dir() / "grammars"


def _suffix() -> str:
    return ".dylib" if sys.platform == "darwin" else ".so"


def library_path(pin: Pin, root: Path | None = None) -> Path:
    """Where PIN's library is, built or not.  The version is in the path, so
    a grammar pinned anew is built anew and the old one is not loaded."""
    root = directory() if root is None else root
    return root / pin.name / pin.version / f"{pin.name}{_suffix()}"


def compiler() -> str | None:
    """The C compiler to use: `$CC`, or `cc` if there is one."""
    named = os.environ.get("CC")
    if named:
        return shutil.which(named.split()[0]) and named
    return shutil.which("cc")


# -- fetching and checking ------------------------------------------------------------------


def fetch(pin: Pin) -> bytes:
    """PIN's archive, as it is at its address.  Not yet checked."""
    if not pin.url.startswith("https://"):
        raise GrammarError(f"{pin.name}: its sources are not at an https address")
    request = urllib.request.Request(pin.url, headers={"User-Agent": "rig"})  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=FETCH_TIMEOUT) as response:  # noqa: S310
            data = response.read(MAX_ARCHIVE + 1)
    except OSError as exc:
        raise GrammarError(f"{pin.name}: could not fetch {pin.url}: {exc}") from None
    if len(data) > MAX_ARCHIVE:
        raise GrammarError(f"{pin.name}: its archive is larger than {MAX_ARCHIVE} bytes")
    return data


def check(pin: Pin, data: bytes) -> None:
    """Refuse DATA unless it is the archive PIN was pinned to."""
    found = hashlib.sha256(data).hexdigest()
    if found != pin.sha256:
        raise GrammarError(
            f"{pin.name}: what was fetched is not what was pinned "
            f"(SHA-256 {found}, expected {pin.sha256}); nothing was built"
        )


def unpack(pin: Pin, data: bytes, into: Path) -> Path:
    """Write PIN's source directory, and the headers beside it that its
    sources include, under INTO; return the directory `parser.c` is in.

    Only regular files are written, only from inside the archive's one
    top-level directory, and never outside INTO whatever a name in the
    archive says."""
    source = PurePosixPath(pin.source)
    top = source.parts[0]
    wrote = 0
    with tempfile.TemporaryFile() as raw:
        raw.write(data)
        raw.seek(0)
        try:
            archive = tarfile.open(fileobj=raw, mode="r:gz")  # noqa: SIM115
        except (tarfile.TarError, OSError) as exc:
            raise GrammarError(f"{pin.name}: its archive cannot be read: {exc}") from None
        with archive:
            for member in archive:
                name = PurePosixPath(member.name)
                if not member.isfile() or name.is_absolute() or ".." in name.parts:
                    continue
                if name.parts[:1] != (top,) or name.suffix not in (".c", ".h"):
                    continue  # sources and headers only: no scripts, no binaries
                target = into.joinpath(*name.parts)
                if not target.resolve().is_relative_to(into.resolve()):
                    continue
                body = archive.extractfile(member)
                if body is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body.read())
                wrote += 1
    found = into.joinpath(*source.parts)
    if not (found / "parser.c").is_file():
        raise GrammarError(f"{pin.name}: there is no parser.c at {pin.source} in its archive")
    return found


# -- building ---------------------------------------------------------------------------------


def compile_library(pin: Pin, source: Path, output: Path) -> None:
    """Compile the grammar whose sources are in SOURCE into the library OUTPUT."""
    cc = compiler()
    if cc is None:
        raise GrammarError(
            f"{pin.name}: a C compiler is needed to build a grammar, and none was found "
            "(looked for `cc`, and for `$CC`)"
        )
    files = [str(source / name) for name in SOURCES if (source / name).is_file()]
    argv = [*cc.split(), "-shared", "-fPIC", "-O2", "-std=c11", "-I", str(source), *files,
            "-o", str(output)]  # fmt: skip
    try:
        done = subprocess.run(  # noqa: S603 - a fixed command line, no shell
            argv, capture_output=True, text=True, timeout=COMPILE_TIMEOUT, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GrammarError(f"{pin.name}: the compiler could not be run: {exc}") from None
    if done.returncode != 0:
        said = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise GrammarError(
            f"{pin.name}: it did not compile: {said[0] if said else 'no reason given'}"
        )


def install(name: str, *, root: Path | None = None, data: bytes | None = None) -> Path:
    """Fetch, check, build and record the grammar called NAME; return its
    library.  DATA is its archive, if the caller has it already."""
    known = pins()
    pin = known.get(name)
    if pin is None:
        raise GrammarError(
            f"no grammar called {name} is pinned (there are: {', '.join(sorted(known))})"
        )
    return install_pin(pin, root=root, data=data)


def install_pin(pin: Pin, *, root: Path | None = None, data: bytes | None = None) -> Path:
    if sys.platform == "win32":
        raise GrammarError("building a grammar is not supported on Windows yet")
    output = library_path(pin, root)
    archive = fetch(pin) if data is None else data
    check(pin, archive)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Built in a file of this build's own, so that two builds of one grammar
    # at once (two shells; a build given up on and asked for again) do not
    # write over each other.
    handle, name = tempfile.mkstemp(dir=output.parent, prefix=f"{pin.name}-", suffix=".partial")
    os.close(handle)
    partial = Path(name)
    try:
        with tempfile.TemporaryDirectory(prefix="rig-grammar-") as scratch:
            source = unpack(pin, archive, Path(scratch))
            compile_library(pin, source, partial)
        # That it was built from the archive pinned, and is the file that was
        # built: a library that does not match its record is not loaded.
        record = {
            "name": pin.name,
            "version": pin.version,
            "archive_sha256": pin.sha256,
            "library_sha256": hashlib.sha256(partial.read_bytes()).hexdigest(),
        }
        _publish(partial, output, json.dumps(record, indent=1) + "\n")
    finally:
        partial.unlink(missing_ok=True)
    return output


def _publish(partial: Path, output: Path, record: str) -> None:
    """Put a library that was built, and its record, where they are looked
    for: both by one build at a time, so that the record there is of the
    library there."""
    import fcntl  # not on Windows, where nothing is built

    written = partial.with_suffix(".record")
    written.write_text(record, encoding="utf-8")
    try:
        with open(output.parent / ".lock", "w", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            os.replace(partial, output)
            os.replace(written, output.parent / RECORD)
    finally:
        written.unlink(missing_ok=True)


def remove(name: str, *, root: Path | None = None) -> bool:
    """Take away every version of the grammar called NAME that was built.
    NAME is a grammar's name and nothing else: not a path, whoever typed it."""
    if not NAME.fullmatch(name):
        raise GrammarError(f"{name!r} is not the name of a grammar")
    top = directory() if root is None else root
    where = top / name
    if where.parent != top or where.is_symlink() or not where.is_dir():
        return False
    shutil.rmtree(where)
    return True


def installed(root: Path | None = None) -> dict[str, str]:
    """The grammars built and fit to load: name -> version."""
    found: dict[str, str] = {}
    for name, pin in pins().items():
        if built(pin, root) is not None:
            found[name] = pin.version
    return found


def built(pin: Pin, root: Path | None = None) -> Path | None:
    """PIN's library, if it has been built from what is pinned now and is
    still the file that was built."""
    library = library_path(pin, root)
    try:
        record = json.loads((library.parent / RECORD).read_text(encoding="utf-8"))
        if record.get("archive_sha256") != pin.sha256:
            return None
        if hashlib.sha256(library.read_bytes()).hexdigest() != record.get("library_sha256"):
            return None
    except OSError, ValueError, AttributeError:
        return None
    return library


# -- loading ----------------------------------------------------------------------------------

_libraries: dict[str, Any] = {}  # kept: a library that is let go takes its grammar with it


def pointer(pin: Pin, root: Path | None = None) -> int | None:
    """The address of PIN's language, from its library, or None if it has
    not been built.  GrammarError if it was built and cannot be loaded."""
    library = built(pin, root)
    if library is None:
        return None
    try:
        loaded = ctypes.CDLL(str(library))
        function = getattr(loaded, pin.symbol)
    except (OSError, AttributeError) as exc:
        raise GrammarError(f"{pin.name}: its library could not be loaded: {exc}") from None
    function.restype = ctypes.c_void_p
    function.argtypes = []
    address = function()
    if not address:
        raise GrammarError(f"{pin.name}: its library gave no language")
    _libraries[pin.name] = loaded
    return int(address)


def capsule(address: int) -> Any:
    """ADDRESS as the tree-sitter binding takes a language: in a capsule."""
    new = ctypes.pythonapi.PyCapsule_New
    new.restype = ctypes.py_object
    new.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
    return new(address, b"tree_sitter.Language", None)


def main(argv: list[str] | None = None) -> int:
    """`rig grammars list|install NAME...|install --all|remove NAME...`"""
    arguments = sys.argv[1:] if argv is None else argv
    action, names = (arguments[0] if arguments else "list"), arguments[1:]
    if action == "install" and names == ["--all"]:
        names = sorted(pins())  # every grammar that is pinned
    if action == "list":
        have = installed()
        for name, pin in sorted(pins().items()):
            print(f"{name:18} {pin.version:10} {'built' if name in have else 'not built'}")
        return 0
    if action not in ("install", "remove") or not names:
        print(main.__doc__, file=sys.stderr)
        return 2
    status = 0
    for name in names:
        try:
            if action == "install":
                print(f"{name}: built at {install(name)}")
            else:
                print(f"{name}: {'removed' if remove(name) else 'was not built'}")
        except GrammarError as exc:
            print(exc, file=sys.stderr)
            status = 1
    return status
