"""Configurations (doc/DEBUG.md 6): what a session runs.

Nothing here knows of an editor or of an adapter's process.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, cast

REQUESTS = ("launch", "attach")
CONSOLES = ("pipes", "terminal")
THIS_FILE = "this file"

# The keys of a configuration, each with the type that its value must have.
_KEYS: dict[str, type | tuple[type, ...]] = {
    "program": str,
    "module": str,
    "args": list,
    "cwd": str,
    "env": dict,
    "adapter": str,
    "request": str,
    "host": str,
    "port": int,
    "pid": int,
    "python": str,
    "console": str,
    "stop_on_entry": bool,
    "extra": dict,
}


class LaunchError(ValueError):
    """A configuration that cannot be run, with the reason."""


@dataclass(frozen=True)
class Launch:
    """One configuration.  `program`, `cwd` and `python` are as they were
    written until `resolved` has made them whole paths."""

    name: str
    request: str = "launch"
    adapter: str = ""
    program: str = ""
    module: str = ""
    args: tuple[str, ...] = ()
    cwd: str = ""
    env: Mapping[str, str] = field(default_factory=dict[str, str])
    python: str = ""
    console: str = "pipes"
    stop_on_entry: bool = False
    host: str = ""
    port: int = 0
    pid: int = 0
    extra: Mapping[str, Any] = field(default_factory=dict[str, Any])
    # The settings file of the project that names it, if one does.
    file: Path | None = None


def parse(name: str, table: Any, file: Path | None = None) -> Launch:
    """The configuration that TABLE describes.  `LaunchError` says what is
    wrong with one that cannot be run."""
    if not isinstance(table, dict):
        raise LaunchError(f"{name}: a configuration is a table")
    given = cast(dict[Any, Any], table)
    for key, value in given.items():
        wanted = _KEYS.get(key) if isinstance(key, str) else None
        if wanted is None:
            raise LaunchError(f"{name}: there is no key {key!r}")
        # A bool is an int to Python, and a port is not true or false.
        if not isinstance(value, wanted) or (wanted is int and isinstance(value, bool)):
            raise LaunchError(f"{name}.{key}: the value has the wrong type")
    args: Any = given.get("args", [])
    if not all(isinstance(arg, str) for arg in args):
        raise LaunchError(f"{name}.args: every argument is a string")
    env: Any = given.get("env", {})
    if not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise LaunchError(f"{name}.env: every variable and every value is a string")
    request = str(given.get("request", "launch"))
    if request not in REQUESTS:
        raise LaunchError(f"{name}.request: it is `launch` or `attach`")
    console = str(given.get("console", "pipes"))
    if console not in CONSOLES:
        raise LaunchError(f"{name}.console: it is `pipes` or `terminal`")
    found = Launch(
        name,
        request=request,
        adapter=str(given.get("adapter", "")),
        program=str(given.get("program", "")),
        module=str(given.get("module", "")),
        args=tuple(args),
        cwd=str(given.get("cwd", "")),
        env=dict(env),
        python=str(given.get("python", "")),
        console=console,
        stop_on_entry=bool(given.get("stop_on_entry", False)),
        host=str(given.get("host", "")),
        port=int(given.get("port", 0)),
        pid=int(given.get("pid", 0)),
        extra=dict(given.get("extra", {})),
        file=file,
    )
    if request == "launch":
        if bool(found.program) == bool(found.module):
            raise LaunchError(f"{name}: it needs a `program` or a `module`, and not both")
    elif not (found.port or found.pid):
        raise LaunchError(f"{name}: to attach it needs a `port` or a `pid`")
    elif not found.adapter:
        raise LaunchError(f"{name}: to attach it needs an `adapter`")
    return found


def valid(value: Any) -> bool:
    """Whether VALUE can be the option `debug_configurations`."""
    if not isinstance(value, dict):
        return False
    for name, table in cast(dict[Any, Any], value).items():
        if not isinstance(name, str) or not name.strip() or name == THIS_FILE:
            return False
        try:
            parse(name, table)
        except LaunchError:
            return False
    return True


def text(table: Any) -> str:
    """TABLE written so that the same configuration always gives the same
    text: what the user is shown, and what their agreement is kept for."""
    return json.dumps(table, indent=2, sort_keys=True, ensure_ascii=True)


def resolved(launch: Launch, root: Path, python: str = "") -> Launch:
    """LAUNCH with its program and its directory as whole paths under ROOT,
    and PYTHON as the Python that runs it if it names none."""
    cwd = (root / Path(launch.cwd).expanduser()) if launch.cwd else root
    program = launch.program
    if program:
        program = str(root / Path(program).expanduser())
    chosen = launch.python
    if chosen:
        # A bare name is a program on PATH; anything else is a path in the project.
        if "/" in chosen or "\\" in chosen or chosen.startswith("~"):
            chosen = str(root / Path(chosen).expanduser())
    else:
        chosen = python
    return replace(launch, cwd=str(cwd), program=program, python=chosen)


def summary(launch: Launch) -> str:
    """One line that says what LAUNCH runs, for the list that `debug.start` offers."""
    if launch.request == "attach":
        where = (
            f"process {launch.pid}" if launch.pid else f"{launch.host or '127.0.0.1'}:{launch.port}"
        )
        return f"attach to {where}"
    what = f"-m {launch.module}" if launch.module else launch.program
    return " ".join([what, *launch.args])


# -- the test at the cursor (doc/DEBUG.md 6.3) -------------------------------------------


def _is_test(name: str) -> bool:
    return name.startswith("test")


def test_at(source: str, line: int) -> str | None:
    """What pytest calls the test that LINE of SOURCE is in: `test_one`,
    `TestThing::test_one`, `TestThing` for a line of a class that is in no
    test, and "" for a line that is in neither.  None if SOURCE is not Python
    that can be parsed."""
    try:
        tree = ast.parse(source)
    except SyntaxError, ValueError:
        return None

    def inside(node: ast.stmt) -> bool:
        decorators: list[ast.expr] = getattr(node, "decorator_list", [])
        start = min([node.lineno, *(found.lineno for found in decorators)])
        return start <= line <= (node.end_lineno or start)

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if inside(node) and _is_test(node.name):
                return node.name
        elif isinstance(node, ast.ClassDef) and inside(node) and node.name.startswith("Test"):
            for member in node.body:
                if (
                    isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and inside(member)
                    and _is_test(member.name)
                ):
                    return f"{node.name}::{member.name}"
            return node.name
    return ""
