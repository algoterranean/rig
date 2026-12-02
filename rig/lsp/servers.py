"""Which language server runs for which mode (doc/LSP.md 3.7)."""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from rig.options import Option
from rig.ownership import caller_module, ownership
from rig.stability import provisional

GROUP = "Language servers"


@provisional("0.1")
@dataclass(frozen=True)
class Server:
    """A language server that can be run: not a running one, which is a `Client`."""

    name: str
    # Command lines, of which the first whose program is found is run.
    commands: Sequence[Sequence[str]]
    # The major modes it serves, and the language id that it is sent for each.
    modes: Mapping[str, str]
    install: str = ""  # the command that installs it, to tell the user
    settings: Mapping[str, Any] = field(default_factory=dict[str, Any])
    initialization_options: Mapping[str, Any] = field(default_factory=dict[str, Any])


servers: dict[str, Server] = {}


@provisional("0.1")
def register(server: Server) -> Server:
    """Add SERVER to the table, in place of one of the same name if there is one."""
    servers[server.name] = server
    name = server.name
    for added in tuple(added_handlers):
        added(server)

    def remove() -> None:
        if servers.get(name) is server:
            del servers[name]
            for removed in tuple(removed_handlers):
                removed(name)

    ownership.record(caller_module(), "language server", name, remove)
    return server


# What is called with the name of a server that has been taken out of the
# table: the manager stops the ones that run (rig/lsp/__init__.py).
removed_handlers: list[Callable[[str], None]] = []
# What is called with a server that has been put in the table: the manager
# has the buffers that it serves told of it.
added_handlers: list[Callable[[Server], None]] = []


def _mode_names(mode: Any) -> list[str]:
    """The name of MODE, a mode or its class, and of each mode it is made from."""
    cls = mode if isinstance(mode, type) else type(mode)
    names: list[str] = []
    for klass in cls.__mro__:
        name = vars(klass).get("name")
        if isinstance(name, str) and name and name not in names:
            names.append(name)
    return names


@provisional("0.1")
def for_mode(mode: Any, chosen: Mapping[str, Any] | None = None) -> list[tuple[Server, str]]:
    """The servers of a buffer in MODE, in the order in which they are asked,
    each with the language id that it is sent.  CHOSEN is the value of
    `lsp_servers`: for a mode named there, its servers are those named."""
    names = _mode_names(mode)
    picked = next((name for name in names if chosen and name in chosen), None)
    if picked is not None and chosen is not None:
        wanted = [servers[n] for n in chosen[picked] if n in servers]
    else:
        wanted = list(servers.values())
    found: list[tuple[Server, str]] = []
    for server in wanted:
        served = next((n for n in names if n in server.modes), None)
        if served is not None:
            found.append((server, server.modes[served]))
        elif picked is not None:
            # Named by the user for a mode that the table does not give it.
            found.append((server, names[0]))
    return found


def command_line(server: Server, commands: Mapping[str, Any] | None = None) -> list[str] | None:
    """The command line that runs SERVER here, or None if its program is not
    installed.  COMMANDS is the value of `lsp_commands`."""
    own = commands.get(server.name) if commands else None
    candidates: Sequence[Sequence[str]] = [own] if own else server.commands
    for argv in candidates:
        if argv and _which(str(argv[0])) is not None:
            return [str(arg) for arg in argv]
    return None


def _which(program: str) -> str | None:
    return shutil.which(os.path.expanduser(program))


# -- options --------------------------------------------------------------------------


def _lists_of_strings(value: Any) -> bool:
    return isinstance(value, dict) and all(
        isinstance(key, str)
        and isinstance(item, list)
        and all(isinstance(part, str) for part in item)  # pyright: ignore[reportUnknownVariableType]
        for key, item in value.items()  # pyright: ignore[reportUnknownVariableType]
    )


Option(
    "lsp_enabled",
    bool,
    # The engines of the tests are started with RIG_LSP=0, so that a test
    # does not start whichever servers the machine has (doc/LSP.md L16).
    os.environ.get("RIG_LSP", "1") != "0",
    "Whether language servers are started for the buffers that have one.",
    group=GROUP,
)
Option(
    "lsp_servers",
    dict,
    {},
    "For a mode, the names of the language servers to run for it, in the order "
    "in which they are asked.  An empty list means none.  A mode that is not "
    "named has the servers of the table.",
    validate=_lists_of_strings,
    group=GROUP,
)
Option(
    "lsp_commands",
    dict,
    {},
    "For a language server, by its name, the command line to run in place of the usual one.",
    validate=_lists_of_strings,
    group=GROUP,
)
Option(
    "lsp_timeout",
    (int, float),
    10,
    "Seconds that a language server is given to answer a question.",
    minimum=0.1,
    group=GROUP,
)
Option(
    "lsp_log_messages",
    bool,
    False,
    "Keep every message sent to and received from a language server in its log (`lsp.log`).",
    group=GROUP,
)


# -- the first table (doc/LSP.md L15) ---------------------------------------------------

_SCRIPT = {
    "javascript": "javascript",
    "typescript": "typescript",
    "tsx": "typescriptreact",
}

register(
    Server(
        "pyright",
        commands=[["basedpyright-langserver", "--stdio"], ["pyright-langserver", "--stdio"]],
        modes={"python": "python"},
        install="npm install -g pyright (or: pip install basedpyright)",
    )
)
register(
    Server(
        "ruff",
        commands=[["ruff", "server"]],
        modes={"python": "python"},
        install="pip install ruff",
    )
)
register(
    Server(
        "typescript",
        commands=[["typescript-language-server", "--stdio"]],
        modes=_SCRIPT,
        install="npm install -g typescript-language-server typescript",
    )
)
register(
    Server(
        "rust-analyzer",
        commands=[["rust-analyzer"]],
        modes={"rust": "rust"},
        install="rustup component add rust-analyzer",
    )
)
register(
    Server(
        "gopls",
        commands=[["gopls"]],
        modes={"go": "go"},
        install="go install golang.org/x/tools/gopls@latest",
    )
)
register(
    Server(
        "clangd",
        commands=[["clangd"]],
        modes={"c": "c", "cpp": "cpp"},
        install="it comes with LLVM (brew install llvm, apt install clangd)",
    )
)
