"""Check an agent that is installed on this machine (doc/ACP.md 20, stage 1).

    python -m rig.tools.acpcheck                    list the agents and where each is
    python -m rig.tools.acpcheck claude             start it, and print what it says it is
    python -m rig.tools.acpcheck claude --session   also start a session and print what it has

It starts the agent of a profile as Rig does, sends `initialize`, and prints
the agent's name, version, capabilities and ways to sign in.  With
`--session` it also calls `session/new`, and prints the modes, the options
and the commands, and whether the agent wanted a login.

It sends no prompt, so it uses none of a plan.  It answers every question
that an agent asks with a refusal, so it accepts nothing for the user.

`--offer-files` is a trial for doc/ACP.md 22, F7: it offers
`fs/read_text_file`, and prints the files that the agent asked for.
`--tools` is a trial for doc/ACP.md 28.9, F18: with `--session` it names
Rig's MCP server for the buffer tools in `session/new`, and prints the MCP
requests that the agent's server sent.  With no prompt, no tool is called.
`RIG_ACP_LOG=path` writes every message, in both directions, to a file.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import tomllib
from collections import Counter
from collections.abc import Coroutine
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import rig
from rig import paths
from rig.agent import acp, find, lines, profiles, tools
from rig.agent.jsonrpc import Gone, Peer, RemoteError
from rig.agent.profiles import Profile
from rig.lsp.shape import as_dict
from rig.transport import Transport

LOG_LINES = 12  # of the agent's error output that are printed
MAX_FILE = 1024 * 1024  # characters of a file that the trial of `--offer-files` gives
MAX_DESCRIPTION = 100  # characters of a command's description that are printed


class _Host:
    """What a `Transport` asks of an editor.  This tool has no editor."""

    def __init__(self) -> None:
        self.failures: list[str] = []
        self._tasks: list[asyncio.Task[Any]] = []

    def start_task(
        self, coro: Coroutine[Any, Any, Any], *, name: str | None = None, owner: str | None = None
    ) -> Any:
        task = asyncio.get_running_loop().create_task(coro, name=name)
        self._tasks.append(task)
        return SimpleNamespace(task=task)

    def guard(self, where: str, fn: Any, *args: Any) -> Any:
        try:
            return fn(*args)
        except Exception as exc:
            self.failures.append(f"{where}: {type(exc).__name__}: {exc}")
            return None

    def update_frames(self) -> None:
        pass


@dataclass
class Report:
    """What one run found."""

    profile: Profile
    launch: find.Launch
    initialized: acp.Initialized | None = None
    auth_status: Any = None  # the answer to the extension `auth/status`
    session: bool = False  # whether `session/new` was called
    opened: acp.Opened | None = None
    wanted_login: bool = False
    login_message: str = ""
    commands: tuple[acp.Command, ...] | None = None
    # The requests that the agent made, each with its method and parameters.
    asked: list[tuple[str, Any]] = field(default_factory=list[tuple[str, Any]])
    updates: Counter[str] = field(default_factory=Counter[str])  # by kind
    # The notifications that are not `session/update`, by method.  They are
    # extensions, and the client drops them.
    notified: Counter[str] = field(default_factory=Counter[str])
    files: list[str] = field(default_factory=list[str])  # asked for with fs/read_text_file
    tools: bool = False  # whether Rig's MCP server was named in `session/new`
    # The MCP requests that the agent's server sent to Rig's socket, by method.
    tool_requests: list[str] = field(default_factory=list[str])
    received: list[Any] = field(default_factory=list[Any])  # every message, as it arrived
    log: str = ""  # the agent's error output
    returncode: int | None = None
    error: str = ""  # why the run stopped early


def _read_file(cwd: Path, params: Any) -> dict[str, Any]:
    """The answer to `fs/read_text_file`, for a regular file under CWD.  At
    most `MAX_FILE` characters are given.  It waits for the disk, so it is
    called from a worker thread."""
    found = as_dict(params)
    name = found.get("path")
    if not isinstance(name, str):
        raise RemoteError(-32602, "path is missing")
    path = Path(name)
    if not path.is_absolute() or not path.resolve().is_relative_to(cwd):
        raise RemoteError(acp.RESOURCE_NOT_FOUND, "This trial reads files of the session only")
    path = path.resolve()
    # A named pipe or a device would be waited for, perhaps for ever.
    if not path.is_file():
        raise RemoteError(acp.RESOURCE_NOT_FOUND, f"{name} is not a regular file")
    first, count = found.get("line"), found.get("limit")
    start = max(first - 1, 0) if isinstance(first, int) else 0
    end = start + max(count, 0) if isinstance(count, int) else None
    rows: list[str] = []
    size = index = 0
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            while size < MAX_FILE and (end is None or index < end):
                # A line is read in pieces, so that one long line is not read whole.
                row = file.readline(MAX_FILE)
                if not row:
                    break
                if index >= start:
                    rows.append(row)
                    size += len(row)
                if row.endswith("\n"):
                    index += 1
    except OSError as exc:
        raise RemoteError(acp.RESOURCE_NOT_FOUND, str(exc)) from None
    return {"content": "".join(rows)[:MAX_FILE]}


async def check(
    profile: Profile,
    launch: find.Launch,
    cwd: Path,
    *,
    session: bool = False,
    offer_files: bool = False,
    offer_tools: bool = False,
    limit: float = 30.0,
    wait: float = 2.0,
) -> Report:
    """Start the agent of PROFILE in CWD and ask it what it is.  LIMIT is
    the seconds that each answer is given.  WAIT is the seconds after
    `session/new` in which the agent's first updates are collected, because
    an agent sends its commands as an update.  With OFFER_TOOLS the session
    is told of Rig's MCP server for the buffer tools (doc/ACP.md 28)."""
    report = Report(profile, launch, session=session, tools=session and offer_tools)
    cwd = cwd.resolve()
    stopped = False  # whether the agent went before it had answered
    host = _Host()
    log: list[str] = []

    def failed(where: str, exc: BaseException) -> None:
        host.failures.append(f"{where}: {type(exc).__name__}: {exc}")

    def message(found: Any) -> None:
        report.received.append(found)
        method = as_dict(found).get("method")
        if isinstance(method, str) and "id" in as_dict(found):
            report.asked.append((method, as_dict(found).get("params")))
        elif isinstance(method, str) and method != "session/update":
            report.notified[method] += 1
        peer.received(found)

    async def read_file(params: Any) -> dict[str, Any]:
        report.files.append(str(as_dict(params).get("path")))
        return await asyncio.to_thread(_read_file, cwd, params)

    def update(params: Any) -> None:
        found = acp.session_update(params).update
        if isinstance(found, acp.Unknown):
            kind = as_dict(found.raw).get("sessionUpdate", "?")
            report.updates[f"{kind} (not known)"] += 1
        else:
            kind = params["update"]["sessionUpdate"]
            report.updates[kind] += 1
        if isinstance(found, acp.AvailableCommands):
            report.commands = found.commands

    def exited(_: Transport) -> None:
        peer.close()

    transport = Transport(
        host,  # pyright: ignore[reportArgumentType]
        profile.name,
        list(launch.argv),
        cwd,
        on_message=message,
        on_log=log.append,
        on_exit=exited,
        kind="agent",
        environment=launch.environment,
        framing=lines,
    )
    peer = Peer(transport.send, name=profile.name, failed=failed)
    peer.handlers["session/update"] = update
    # Nothing is accepted for the user (doc/ACP.md 4, R7).
    peer.handlers["session/request_permission"] = lambda _: acp.cancelled()
    peer.handlers["elicitation/create"] = lambda _: {"action": "cancel"}
    if offer_files:
        peer.handlers["fs/read_text_file"] = read_file

    servers: list[dict[str, Any]] = []
    tool_server = tools.Server()
    if report.tools:
        # There is no editor, so the session is a stand-in that no tool can
        # work for.  No prompt is sent, so no tool is called.
        stand_in = SimpleNamespace(state="idle", alive=True, has_tools=False)
        tool_server.asked = lambda _, method: report.tool_requests.append(method)
        socket_path = paths.runtime_dir() / f"acpcheck-mcp-{os.getpid()}.sock"
        paths.check_socket_path(socket_path)
        await tool_server.start(socket_path)
        servers = [tools.entry(socket_path, tool_server.add(stand_in))]

    step = "initialize"
    transport.start()
    try:
        async with asyncio.timeout(limit):
            found = await acp.initialize(
                peer,
                version=rig.__version__,
                capabilities=acp.client_capabilities(read_files=offer_files),
            )
        report.initialized = found
        if found.protocol_version != acp.PROTOCOL_VERSION:
            report.error = (
                f"The agent speaks version {found.protocol_version} of the protocol, "
                f"and Rig speaks version {acp.PROTOCOL_VERSION}"
            )
            return report
        if found.capabilities.auth_status:
            step = "auth/status"
            with contextlib.suppress(RemoteError):
                async with asyncio.timeout(limit):
                    report.auth_status = await peer.request("auth/status", {})
        if session:
            step = "session/new"
            try:
                async with asyncio.timeout(limit):
                    report.opened = await acp.new_session(peer, str(cwd), mcp_servers=servers)
            except RemoteError as exc:
                if exc.code != acp.AUTH_REQUIRED:
                    raise
                report.wanted_login = True
                report.login_message = exc.message
            else:
                await asyncio.sleep(wait)
                if found.capabilities.close_session and not peer.closed:
                    step = "session/close"
                    with contextlib.suppress(RemoteError):
                        async with asyncio.timeout(limit):
                            await acp.close_session(peer, report.opened.session_id)
    except TimeoutError:
        report.error = f"The agent did not answer {step} in {limit:g} seconds"
    except Gone:
        stopped = True
        report.error = f"The agent stopped before it answered {step}"
    except RemoteError as exc:
        report.error = f"The agent answered {step} with the error {exc.code}: {exc.message}"
        if exc.data is not None:
            report.error += f" {json.dumps(exc.data, ensure_ascii=False, default=repr)}"
    except acp.Malformed as exc:
        report.error = f"The agent's answer to {step} is not right: {exc}"
    finally:
        # An agent stops when its input closes.  One that does not is killed.
        transport.close_input()
        try:
            async with asyncio.timeout(2.0):
                await transport.wait()
        except TimeoutError:
            transport.kill()
        report.returncode = await transport.wait()
        peer.close()
        tool_server.close()
        report.log = "".join(log)
        # Why the transport gave the program up says more than that it went.
        if transport.error and (stopped or not report.error):
            report.error = f"The agent was given up: {transport.error}"
        if host.failures and not report.error:
            report.error = host.failures[0]
    return report


# -- printing -----------------------------------------------------------------------------


def _yes(value: bool) -> str:
    return "yes" if value else "no"


def _engines(program: str) -> str:
    """The versions of Node.js that the package of PROGRAM says it needs, if
    PROGRAM is a script of a package of npm."""
    with contextlib.suppress(OSError, ValueError):
        directory = Path(program).resolve().parent
        for _ in range(4):
            file = directory / "package.json"
            if file.is_file():
                package = as_dict(json.loads(file.read_text(encoding="utf-8")))
                node = as_dict(package.get("engines")).get("node")
                return node if isinstance(node, str) else ""
            directory = directory.parent
    return ""


def describe(profile: Profile, launch: find.Launch) -> list[str]:
    """The lines that say where the programs of PROFILE are."""
    env = launch.environment
    out = [f"{profile.name} ({profile.title})"]
    adapter = launch.argv[0] if Path(launch.argv[0]).is_absolute() else None
    if adapter is None:
        out.append(f"  program   {launch.argv[0]}: not found")
    else:
        version = find.version(adapter, env) or "version not read"
        out.append(f"  program   {' '.join(launch.argv)}  ({version})")
        engines = _engines(adapter)
        if engines:
            out.append(f"  its package needs Node.js {engines}")
    if profile.needs and profile.needs != profile.command[0]:
        if launch.needs is None:
            out.append(f"  needs     {profile.needs}: not found")
        else:
            version = launch.version or find.version(launch.needs, env) or "version not read"
            out.append(f"  needs     {launch.needs}  ({version})")
    node = find.program("node", env)
    out.append(
        f"  node      {node}  ({find.version(node, env)})" if node else "  node      not found"
    )
    for name in sorted(profile.env):
        if name in env:
            # A value that the user's settings gave is not printed: it is the user's own.
            builtin = profiles.BUILTIN.get(profile.name)
            shown = profiles.NEEDS in profile.env[name] or (
                builtin is not None and builtin.env.get(name) == profile.env[name]
            )
            found = f"={env[name]}" if shown else ""
            out.append(f"  set       {name}{found}")
    if launch.removed:
        out.append(f"  not passed to the agent: {', '.join(launch.removed)}")
    if find.problem():
        out.append(f"  {find.problem()}")
    if launch.missing:
        out.append(f"  {launch.missing}")
        if profile.install:
            out.append(f"  to install it: {profile.install}")
    return out


def _short(text: str) -> str:
    """The first line of TEXT, cut to a length that fits a line of the report."""
    first = text.strip().split("\n")[0]
    return first if len(first) <= MAX_DESCRIPTION else first[: MAX_DESCRIPTION - 1] + "…"


def _option(option: acp.ConfigOption) -> str:
    category = f", {option.category}" if option.category else ""
    text = f"{option.id} ({option.kind}{category}) = {option.current!r}"
    if option.choices:
        text += ": " + ", ".join(choice.value for choice in option.choices)
    return text


def render(report: Report, *, raw: bool = False) -> list[str]:
    """The lines that say what REPORT found."""
    out: list[str] = []
    found = report.initialized
    if found is not None:
        agent = found.agent
        caps = found.capabilities
        out.append("initialize")
        if agent is not None:
            title = f"  ({agent.title})" if agent.title else ""
            out.append(f"  agent     {agent.name} {agent.version}{title}")
        else:
            out.append("  agent     it did not say")
        out.append(f"  protocol  {found.protocol_version}")
        out.append(
            f"  sessions  load {_yes(caps.load_session)}, resume {_yes(caps.resume_session)}, "
            f"list {_yes(caps.list_sessions)}, close {_yes(caps.close_session)}"
        )
        out.append(
            f"  prompts   image {_yes(caps.image)}, audio {_yes(caps.audio)}, "
            f"embedded context {_yes(caps.embedded_context)}"
        )
        out.append(f"  logout {_yes(caps.logout)}, auth/status {_yes(caps.auth_status)}")
        out.append(f"  capabilities  {json.dumps(caps.raw, ensure_ascii=False, sort_keys=True)}")
        if not found.auth_methods:
            out.append("  ways to sign in: none given")
        for method in found.auth_methods:
            text = f"  sign in   {method.id} ({method.kind}): {method.name}"
            if method.description:
                text += f". {method.description}"
            if method.args:
                text += f"  args {list(method.args)}"
            if method.env:
                text += f"  sets {sorted(method.env)}"
            out.append(text)
        if report.auth_status is not None:
            status = json.dumps(report.auth_status, ensure_ascii=False, sort_keys=True)
            out.append(f"  auth/status  {status}")
    if report.session and (report.opened is not None or report.wanted_login):
        out.append("session/new")
        if report.wanted_login:
            out.append(f"  the agent wanted a login: {report.login_message}")
        opened = report.opened
        if opened is not None:
            out.append("  the agent wanted no login")
            out.append(f"  session   {opened.session_id}")
            if opened.modes is None:
                out.append("  modes     none")
            else:
                names = ", ".join(mode.id for mode in opened.modes.available)
                out.append(f"  modes     {names}  (now {opened.modes.current})")
            if not opened.options:
                out.append("  options   none")
            out.extend(f"  option    {_option(option)}" for option in opened.options)
            if report.commands is None:
                out.append("  commands  none were sent")
            else:
                out.extend(
                    f"  command   /{command.name}  {_short(command.description)}"
                    + (f"  [{command.hint}]" if command.hint else "")
                    for command in report.commands
                )
    for method, params in report.asked:
        text = json.dumps(params, ensure_ascii=False, sort_keys=True, default=repr)
        out.append(f"the agent asked {method}: {text}")
    if report.updates:
        kinds = ", ".join(f"{kind} x{count}" for kind, count in sorted(report.updates.items()))
        out.append(f"updates: {kinds}")
    if report.notified:
        kinds = ", ".join(f"{kind} x{count}" for kind, count in sorted(report.notified.items()))
        out.append(f"other notifications: {kinds}")
    if report.files:
        out.append(f"files asked for with fs/read_text_file: {', '.join(report.files)}")
    if report.tools and report.opened is not None:
        if report.tool_requests:
            sent = ", ".join(report.tool_requests)
            out.append(f"the agent started Rig's MCP server, which sent: {sent}")
        else:
            out.append("the agent did not start Rig's MCP server, or the server sent nothing")
    if raw:
        out.append("every message that the agent sent:")
        out.extend(
            "  " + json.dumps(message, ensure_ascii=False, sort_keys=True, default=repr)
            for message in report.received
        )
    if report.error:
        out.append(f"FAILED: {report.error}")
        out.append(f"  exit status {report.returncode}")
    rows = report.log.splitlines()
    if rows and (report.error or raw):
        out.append("the end of the agent's error output:")
        out.extend(f"  {row}" for row in rows[-LOG_LINES:])
    return out


# -- the command line ---------------------------------------------------------------------


def user_agents() -> tuple[Any, str]:
    """The option `agents` of the user's settings, and a sentence if the
    file cannot be read.  A project's settings cannot set this option."""
    file = paths.settings_file()
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, ""
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        return None, f"{file} cannot be read: {exc}"
    return as_dict(data.get("options")).get("agents"), ""


def main(argv: list[str] | None = None, agents: Any = None) -> int:
    """Run the tool.  AGENTS is the option `agents`, which is read from the
    user's settings unless it is given."""
    parser = argparse.ArgumentParser(
        prog="rig.tools.acpcheck", description=(__doc__ or "").split("\n")[0]
    )
    parser.add_argument("name", nargs="?", help="the agent's profile; with none, they are listed")
    parser.add_argument("--session", action="store_true", help="also call session/new")
    parser.add_argument(
        "--offer-files", action="store_true", help="offer fs/read_text_file, as a trial"
    )
    parser.add_argument(
        "--tools",
        action="store_true",
        help="with --session, name Rig's MCP server for the buffer tools, as a trial",
    )
    parser.add_argument("--cwd", type=Path, default=None, help="the session's directory")
    parser.add_argument("--limit", type=float, default=30.0, help="seconds for each answer")
    parser.add_argument(
        "--wait", type=float, default=2.0, help="seconds to collect updates after session/new"
    )
    parser.add_argument("--raw", action="store_true", help="print every message of the agent's")
    args = parser.parse_args(argv)

    problem = ""
    if agents is None:
        agents, problem = user_agents()
    known, problems = profiles.table(agents)
    for text in (problem, *problems):
        if text:
            print(f"note: {text}")
    if args.name is None:
        for profile in known.values():
            print("\n".join(describe(profile, find.launch(profile))))
        return 0
    profile = known.get(args.name)
    if profile is None:
        print(f"No agent is named {args.name}: there are {', '.join(known)}")
        return 2
    launch = find.launch(profile)
    print("\n".join(describe(profile, launch)), flush=True)
    if launch.missing:
        return 2
    cwd = (args.cwd or Path.cwd()).resolve()
    if not cwd.is_dir():
        print(f"{cwd} is not a directory")
        return 2
    report = asyncio.run(
        check(
            profile,
            launch,
            cwd,
            session=args.session,
            offer_files=args.offer_files,
            offer_tools=args.tools,
            limit=args.limit,
            wait=args.wait,
        )
    )
    print("\n".join(render(report, raw=args.raw)))
    return 1 if report.error else 0


if __name__ == "__main__":
    raise SystemExit(main())
