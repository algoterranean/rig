"""Which debug adapter serves which mode (doc/DEBUG.md 5.4), and the options."""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, cast

from rig.dap import launch as launch_module
from rig.dap.launch import Launch
from rig.lsp.servers import _mode_names  # pyright: ignore[reportPrivateUsage]
from rig.options import Option
from rig.ownership import caller_module, ownership
from rig.stability import provisional

GROUP = "Debugging"
PYTHON = "{python}"  # in a command line: a Python that has the adapter's module
PORT = "{port}"  # in a command line: the port that the adapter is to listen on


def _generic(launch: Launch) -> dict[str, Any]:
    """The arguments that most adapters take under these names."""
    if launch.request == "attach":
        found: dict[str, Any] = {}
        if launch.pid:
            found["pid"] = launch.pid
        if launch.port:
            found["host"] = launch.host or "127.0.0.1"
            found["port"] = launch.port
        return found
    return {
        "program": launch.program,
        "args": list(launch.args),
        "cwd": launch.cwd,
        "env": dict(launch.env),
        "stopOnEntry": launch.stop_on_entry,
    }


@provisional("0.1")
@dataclass(frozen=True)
class Adapter:
    """A debug adapter that can be run."""

    name: str
    # Command lines, of which the first whose program is found is run.
    commands: Sequence[Sequence[str]]
    # The major modes whose files it debugs.
    modes: Sequence[str]
    # The arguments of `launch` or `attach` for a configuration, whose paths
    # are whole by then.  With none, they are the ones that most adapters
    # take: `program`, `args`, `cwd`, `env` and `stopOnEntry`.
    arguments: Callable[[Launch], dict[str, Any]] | None = None
    install: str = ""  # the command that installs it, to tell the user
    # The Python module that the adapter is, when `{python}` runs it.
    module: str = ""
    # Whether it listens on `{port}` and does not speak on its standard streams.
    listens: bool = False
    # Whether a program that waits on a port for a debugger speaks the
    # protocol there itself.  To attach to one, the client then connects to
    # the port, and starts no adapter.
    attach_connects: bool = False
    # Whether it runs a source file as it is.  "This file" is offered for a
    # file of one that does; one that does not needs a program that was built.
    runs_source: bool = True

    def connects(self, launch: Launch) -> bool:
        """Whether LAUNCH is served by a connection to a port of the
        program's, with no adapter started here."""
        return self.attach_connects and launch.request == "attach" and launch.port > 0

    def launch_arguments(self, launch: Launch) -> dict[str, Any]:
        """What `launch` or `attach` is sent for LAUNCH."""
        return (self.arguments or _generic)(launch)


adapters: dict[str, Adapter] = {}


@provisional("0.1")
def register(adapter: Adapter) -> Adapter:
    """Add ADAPTER to the table, in place of one of the same name if there is one."""
    adapters[adapter.name] = adapter
    name = adapter.name

    def remove() -> None:
        if adapters.get(name) is adapter:
            del adapters[name]

    ownership.record(caller_module(), "debug adapter", name, remove)
    return adapter


@provisional("0.1")
def for_mode(mode: Any, chosen: Mapping[str, Any] | None = None) -> Adapter | None:
    """The adapter for a file in MODE, a mode or its class.  CHOSEN is the
    value of `debug_adapters`, which names the adapter for a mode."""
    names = _mode_names(mode)
    for name in names:
        picked = chosen.get(name) if chosen else None
        if isinstance(picked, str):
            return adapters.get(picked)
    for adapter in adapters.values():
        if any(name in adapter.modes for name in names):
            return adapter
    return None


def command_line(
    adapter: Adapter, commands: Mapping[str, Any] | None = None, python: str = ""
) -> list[str] | None:
    """The command line that runs ADAPTER here, or None if its program is
    not installed.  COMMANDS is the value of `debug_adapter_commands`, and
    PYTHON is what `{python}` stands for."""
    own = commands.get(adapter.name) if commands else None
    candidates: Sequence[Sequence[str]] = [own] if own else adapter.commands
    for argv in candidates:
        if not argv:
            continue
        line = [str(arg).replace(PYTHON, python) for arg in argv]
        if line[0] and shutil.which(os.path.expanduser(line[0])) is not None:
            return line
    return None


# -- options --------------------------------------------------------------------------


def _names(value: Any) -> bool:
    return all(
        isinstance(key, str) and isinstance(item, str)
        for key, item in cast(dict[Any, Any], value).items()
    )


def _command_lines(value: Any) -> bool:
    return all(
        isinstance(key, str)
        and isinstance(item, list)
        and all(isinstance(part, str) for part in cast(list[Any], item))
        for key, item in cast(dict[Any, Any], value).items()
    )


Option(
    "debug_configurations",
    dict,
    {},
    "What `debug.start` can run, each under the name it is offered by: a table "
    "with `program` or `module`, and `args`, `cwd`, `env` and the other keys of "
    "doc/DEBUG.md 6.1. One that a project's settings file names is shown and "
    "asked about before its first run.",
    validate=launch_module.valid,
    project=True,
    group=GROUP,
)
Option(
    "debug_adapters",
    dict,
    {},
    "For a mode, the name of the debug adapter for its files, in place of the one of the table.",
    validate=_names,
    group=GROUP,
)
Option(
    "debug_adapter_commands",
    dict,
    {},
    "For a debug adapter, by its name, the command line to run in place of the usual one.",
    validate=_command_lines,
    group=GROUP,
)
Option(
    "debug_python",
    str,
    "",
    "The Python that runs a program that is debugged, when its configuration "
    "names none. Empty for the project's `.venv`, then `VIRTUAL_ENV`, then `python3`.",
    group=GROUP,
)
Option(
    "debug_timeout",
    (int, float),
    10,
    "Seconds that a debug adapter is given to answer a request.",
    minimum=0.1,
    group=GROUP,
)
Option(
    "debug_log_messages",
    bool,
    False,
    "Keep every message sent to and received from a debug adapter in its log (`debug.log`).",
    group=GROUP,
)
Option(
    "debug_own_code",
    bool,
    False,
    "Send a debug adapter the breakpoints of the files that the editor itself "
    "runs too. Debugging a second copy of the editor needs it.",
    group=GROUP,
)


# -- the first table --------------------------------------------------------------------


def _debugpy(launch: Launch) -> dict[str, Any]:
    if launch.request == "attach":
        if launch.pid:
            return {"processId": launch.pid, "justMyCode": True}
        return {
            "connect": {"host": launch.host or "127.0.0.1", "port": launch.port},
            "justMyCode": True,
        }
    found: dict[str, Any] = {
        "args": list(launch.args),
        "cwd": launch.cwd,
        "env": dict(launch.env),
        "stopOnEntry": launch.stop_on_entry,
        "justMyCode": True,
        # The adapter then asks the client to run the program (doc/DEBUG.md 8).
        "console": "integratedTerminal",
    }
    if launch.module:
        found["module"] = launch.module
    else:
        found["program"] = launch.program
    if launch.python:
        found["python"] = launch.python
    return found


def _lldb(launch: Launch) -> dict[str, Any]:
    if launch.request == "attach":
        if launch.pid:
            return {"pid": launch.pid}
        return {
            "gdb-remote-hostname": launch.host or "127.0.0.1",
            "gdb-remote-port": launch.port,
        }
    return {
        "program": launch.program,
        "args": list(launch.args),
        "cwd": launch.cwd,
        "env": [f"{name}={value}" for name, value in launch.env.items()],
        "stopOnEntry": launch.stop_on_entry,
        "runInTerminal": True,
        "console": "integratedTerminal",
    }


def _dlv(launch: Launch) -> dict[str, Any]:
    if launch.request == "attach":
        if launch.pid:
            return {"mode": "local", "processId": launch.pid}
        return {"mode": "remote", "host": launch.host or "127.0.0.1", "port": launch.port}
    return {
        "mode": "debug",
        "program": launch.program,
        "args": list(launch.args),
        "cwd": launch.cwd,
        "env": dict(launch.env),
        "stopOnEntry": launch.stop_on_entry,
    }


register(
    Adapter(
        "debugpy",
        commands=[[PYTHON, "-m", "debugpy.adapter"]],
        modes=["python"],
        arguments=_debugpy,
        install="pip install debugpy, in the project's environment or the editor's",
        module="debugpy",
        # `python -m debugpy --listen PORT` runs the program with its adapter.
        attach_connects=True,
    )
)
register(
    Adapter(
        "lldb-dap",
        commands=[["lldb-dap"], *([["xcrun", "lldb-dap"]] if sys.platform == "darwin" else [])],
        modes=["c", "cpp", "rust"],
        arguments=_lldb,
        install="it comes with LLVM (brew install llvm, apt install lldb)",
        runs_source=False,
    )
)
register(
    Adapter(
        "dlv",
        commands=[["dlv", "dap", f"--listen=127.0.0.1:{PORT}"]],
        modes=["go"],
        arguments=_dlv,
        install="go install github.com/go-delve/delve/cmd/dlv@latest",
        listens=True,
        attach_connects=True,  # a headless `dlv` speaks the protocol on its port
    )
)
