"""What the agents in the terminal panel report, and how (doc/ACP.md 15).

A terminal session is a vendor's own program, `claude`, `codex` or `agy`, in
a tab of the terminal panel.  The program runs `rig/agent/hook.py` at its
events, through the vendor's hooks, and that program sends each event to the
socket that `Server` serves.  The socket takes a report from a hook and
nothing else: it is not the engine's own socket, which can evaluate code
(ENGINE 4.1).

Three things are here, and none of them uses the editor:

- what each vendor's events say of a session (`Vendor`, `advance`);
- the socket, and the sessions that report to it (`Server`,
  `TerminalSession`);
- the hooks as each vendor's settings hold them: the settings file that
  Claude is given for one run (`claude_settings`), and the lines that are
  added to and taken out of a file in the user's home directory for the
  others (`with_hooks`, `without`).
"""

from __future__ import annotations

import asyncio
import atexit
import contextlib
import copy
import difflib
import json
import secrets
import shlex
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from rig.agent import hook, quota
from rig.agent.acp import Meter
from rig.agent.attention import Attention, Place, Waits, now

HOOK = Path(__file__).with_name("hook.py")
# What every command of Rig's has in it, whichever Python and whichever copy
# of Rig wrote it: a hook of Rig's is known by this.
MARK = "rig/agent/hook.py"
TIMEOUT = 3  # seconds that a vendor gives the hook's program, which gives the socket 2
NAME = "rig"  # of Rig's hooks, where a vendor's file names each set of hooks

# The states of a terminal session.
STARTED = "started"  # the program runs, and no turn does
WORKING = "working"
ASKING = "asking"  # the program wants an answer from the user
DONE = "done"  # a turn has ended

# What an event says of its session, in a `Vendor`'s table.  The first four
# are the states.  The others are these.
RESUMED = "resumed"  # a tool has run, so a question was answered
NOTIFIED = "notified"  # Claude's `Notification`, which is of several types
# The types of Claude's notification that are a question for the user.
QUESTIONS = ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog")
# The type that says that Claude has waited for a minute for a prompt.
WAITING = "idle_prompt"


def command(python: str | None = None) -> str:
    """The command that a vendor's hook runs, as a shell reads it.  It is
    the same text every time, because Codex trusts a hook by the hash of its
    definition.  If the Python or the file is no longer there, the command
    still says nothing and still succeeds: a hook that fails with status 2
    stops what the agent was doing."""
    return f"{shlex.join([python or sys.executable, '-I', str(HOOK)])} 2>/dev/null || true"


def ours(text: Any) -> bool:
    """Whether TEXT is a command of Rig's."""
    return isinstance(text, str) and MARK in text


# -- the vendors ------------------------------------------------------------------------


@dataclass(frozen=True)
class Vendor:
    """How one vendor's program reports, and where its hooks are kept."""

    name: str
    # The field of a report that names the event.
    key: str
    # What each event that Rig hooks says of the session.
    events: Mapping[str, str]
    # The hooks file in the user's home directory, as parts of its path.
    # Empty where the program is given its hooks for one run.
    file: tuple[str, ...] = ()
    # A variable that names a directory to use in place of all but the last
    # part of `file`.
    variable: str = ""
    # Whether the file names each set of hooks and holds a plain list of
    # handlers for each event, as the Antigravity CLI's does.  Otherwise the
    # events are under `hooks`, each with a list of groups of handlers.
    named: bool = False
    # Whether the program has a status line command that is told the share
    # of the plan's limits that is used (section 15.4).
    status_line: bool = False
    # What the user must do before the vendor runs hooks that were added.
    trust: str = ""


VENDORS: dict[str, Vendor] = {
    vendor.name: vendor
    for vendor in (
        Vendor(
            name="claude",
            key="hook_event_name",
            events={
                "SessionStart": STARTED,
                "UserPromptSubmit": WORKING,
                "PermissionRequest": ASKING,
                "Notification": NOTIFIED,
                "PostToolUse": RESUMED,
                "Stop": DONE,
            },
            status_line=True,
        ),
        Vendor(
            name="codex",
            key="hook_event_name",
            events={
                "SessionStart": STARTED,
                "UserPromptSubmit": WORKING,
                "PermissionRequest": ASKING,
                "PostToolUse": RESUMED,
                "Stop": DONE,
                # The user stopped the turn, so nothing is announced.
                "Interrupt": STARTED,
            },
            file=(".codex", "hooks.json"),
            variable="CODEX_HOME",
            trust="Codex runs them once you have reviewed them: it asks when it starts, "
            "and /hooks in Codex shows them.",
        ),
        Vendor(
            name="antigravity",
            key="hookEventName",
            # It has no event for a question, so it is working or it is done.
            events={"SessionStart": STARTED, "PreInvocation": WORKING, "Stop": DONE},
            file=(".gemini", "config", "hooks.json"),
            named=True,
        ),
    )
}


def advance(vendor: Vendor, state: str, report: Mapping[str, Any]) -> str:
    """The state of a session of VENDOR that was in STATE, after REPORT.
    A report of an event that says nothing leaves the state as it was."""
    event = report.get(vendor.key)
    says = vendor.events.get(event) if isinstance(event, str) else None
    if says == STARTED:
        # A session that is made again after its context was compacted is
        # in the middle of a turn.
        return state if report.get("source") == "compact" else STARTED
    if says == RESUMED:
        return WORKING if state == ASKING else state
    if says == NOTIFIED:
        kind = report.get("notification_type")
        if kind in QUESTIONS:
            return ASKING
        # No event says that the user stopped a turn.  This one comes a
        # minute later, and is the first sign that nothing is running.
        return DONE if kind == WAITING and state in (WORKING, ASKING) else state
    return says if says is not None else state


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _table(value: Any) -> dict[str, Any]:
    """VALUE if it is a JSON object, and else an empty one."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def limits(report: Mapping[str, Any]) -> dict[str, float] | None:
    """The share of the plan's limits that is used, in percent, by window:
    `5h` and `7d`.  None if REPORT, which is what Claude gives its status
    line command, says nothing of them: it does so only for a subscription,
    and only after the first answer of a session."""
    if not isinstance(report.get("rate_limits"), dict):
        return None
    given = _table(report.get("rate_limits"))
    found: dict[str, float] = {}
    for window, name in (("5h", "five_hour"), ("7d", "seven_day")):
        used = _number(_table(given.get(name)).get("used_percentage"))
        if used is not None:
            found[window] = used
    return found


def limit_text(found: Mapping[str, float]) -> str:
    """FOUND as the status bar writes it: `5h 42% · 7d 18%`."""
    return " · ".join(f"{window} {used:.0f}%" for window, used in found.items())


def status_text(report: Mapping[str, Any]) -> str:
    """The line that Claude shows as its status line: the model, and the
    share of the context that is used."""
    parts: list[str] = []
    model = _table(report.get("model"))
    name: Any = model.get("display_name") or model.get("id")
    if isinstance(name, str) and name:
        parts.append(name)
    used = _number(_table(report.get("context_window")).get("used_percentage"))
    if used is not None:
        parts.append(f"ctx {used:.0f}%")
    return " · ".join(parts)


# -- the sessions and the socket ------------------------------------------------------


@dataclass(eq=False)
class TerminalSession:
    """An agent that runs as its own program in the terminal panel."""

    # 16 random bytes, as text: a report is known by it.  It is not shown
    # where the session is written out, such as a traceback.
    token: str = field(repr=False)
    name: str  # of its profile
    title: str  # what the interface calls the agent
    vendor: Vendor | None  # None for a program whose hooks Rig does not know
    workspace: Any = None  # the project that it was started in
    buffer: Any = None  # of its terminal
    label: str = ""  # what its tab says
    state: str = STARTED
    # When the user last looked at the terminal, and when its last turn
    # ended (doc/SUPERVISION.md 4).
    attention: Attention = field(default_factory=Attention)
    # Where the user put its line on the board, with the pin, the note and
    # the group.  It is in memory only: a terminal session is not continued.
    board: Place = field(default_factory=Place)
    # Since when the program wants an answer, or None while it wants none.
    asked: float | None = None
    # The share of the plan's limits that is used, as `limits` gives it.
    limits: dict[str, float] = field(default_factory=dict[str, float])

    def waits(self) -> Waits | None:
        """Whether this session waits for the user, and since when
        (doc/SUPERVISION.md 3): its program wants an answer, or a turn has
        ended that the user has not looked at."""
        return self.attention.waits(self.asked)

    def take(self, report: Mapping[str, Any]) -> dict[str, Any]:
        """Note what REPORT says, and give the answer for the hook's
        program.  The answer to an event is empty, so that a hook of Rig's
        prints nothing and decides nothing for the agent."""
        vendor = self.vendor
        if vendor is None:
            return {}
        if vendor.key in report:
            before = self.state
            self.state = advance(vendor, before, report)
            if self.state != before:
                at = self.attention.changed = now()
                self.asked = at if self.state == ASKING else None
                self.attention.ended = at if self.state == DONE else None
                if self.state == ASKING:
                    self.attention.requests += 1
            return {}
        if not vendor.status_line:
            return {}
        # What has no event is what the status line command is given.
        found = limits(report)
        if found is not None:
            self.limits = found
            # The same account as the conversations of this profile (doc/ACP.md 30.4).
            for window, used in found.items():
                kind = {"5h": "five_hour", "7d": "seven_day"}[window]
                quota.note(self.name, Meter(kind, used=min(1.0, max(0.0, used / 100))))
        return {"print": status_text(report)}


class Server:
    """The socket that terminal sessions report to, and the sessions."""

    def __init__(self) -> None:
        self.sessions: dict[str, TerminalSession] = {}
        self.path: Path | None = None
        # Files that are removed with the socket, such as the settings file
        # that Claude is given.
        self.files: set[Path] = set()
        # Called with a session and the state that it was in, after a report
        # of an event.
        self.reported: Callable[[TerminalSession, str], Any] | None = None
        self._server: asyncio.Server | None = None

    def add(
        self, name: str, title: str, vendor: Vendor | None, workspace: Any = None
    ) -> TerminalSession:
        """A new session, with a token of its own."""
        session = TerminalSession(secrets.token_hex(16), name, title, vendor, workspace)
        self.sessions[session.token] = session
        return session

    def remove(self, session: TerminalSession) -> None:
        self.sessions.pop(session.token, None)

    def answer(self, line: bytes) -> bytes | None:
        """The line that answers LINE, which the hook's program sent.  None
        if LINE is not a report or its token is not a session's: it is then
        dropped, and nothing is answered."""
        try:
            sent = json.loads(line)
        except ValueError:
            return None
        if not isinstance(sent, dict):
            return None
        token: Any = cast("dict[str, Any]", sent).get("token")
        report: Any = cast("dict[str, Any]", sent).get("report")
        session = self.sessions.get(token) if isinstance(token, str) else None
        if session is None or not isinstance(report, dict):
            return None
        before = session.state
        reply = session.take(cast("dict[str, Any]", report))
        if self.reported is not None:
            self.reported(session, before)
        return json.dumps(reply).encode() + b"\n"

    async def start(self, path: Path) -> None:
        """Serve the socket at PATH, on the loop that is running.  Nothing
        is done if it is served already."""
        if self._server is not None:
            return
        with contextlib.suppress(OSError):
            path.unlink()  # of a process that had this number before
        self._server = await asyncio.start_unix_server(self._serve, path=str(path), limit=hook.MOST)
        # The directory is the user's alone already (`paths.runtime_dir`).
        path.chmod(0o600)
        self.path = path
        atexit.register(self.close)

    def close(self) -> None:
        if self._server is not None:
            # At the end of the process the loop is closed already.
            with contextlib.suppress(RuntimeError):
                self._server.close()
            self._server = None
        for path in (self.path, *self.files):
            if path is not None:
                with contextlib.suppress(OSError):
                    path.unlink()
        self.path = None
        self.files.clear()

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = await asyncio.wait_for(reader.readline(), hook.LIMIT)
            reply = self.answer(line)
            if reply is not None:
                writer.write(reply)
                await writer.drain()
        except TimeoutError, OSError, ValueError:
            pass  # a line that is too long, or a program that went away
        finally:
            writer.close()


# -- the hooks, as a vendor's settings hold them --------------------------------------


class HooksError(ValueError):
    """A vendor's hooks file cannot be changed, with a sentence for the user."""


def handler(text: str) -> dict[str, Any]:
    """One hook that runs the command TEXT."""
    return {"type": "command", "command": text, "timeout": TIMEOUT}


def claude_settings(text: str, *, status_line: bool) -> dict[str, Any]:
    """The settings that `claude --settings FILE` is given for one run: a
    hook that runs the command TEXT at each event, and with STATUS_LINE the
    same command as the status line (section 15.4)."""
    events = VENDORS["claude"].events
    settings: dict[str, Any] = {"hooks": {event: [{"hooks": [handler(text)]}] for event in events}}
    if status_line:
        settings["statusLine"] = {"type": "command", "command": text}
    return settings


def hooks_file(vendor: Vendor, environment: Mapping[str, str], home: Path) -> Path | None:
    """The file in which VENDOR's program looks for the user's hooks, or
    None if it is given them for each run."""
    if not vendor.file:
        return None
    directory = environment.get(vendor.variable, "") if vendor.variable else ""
    if directory:
        return Path(directory).expanduser() / vendor.file[-1]
    return home.joinpath(*vendor.file)


def _read(text: str | None, where: str) -> dict[str, Any]:
    if text is None or not text.strip():
        return {}
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise HooksError(f"{where} is not JSON, so it is left alone: {exc}") from None
    if not isinstance(data, dict):
        raise HooksError(f"{where} does not hold a JSON object, so it is left alone")
    return cast("dict[str, Any]", data)


def _written(data: dict[str, Any], like: str | None) -> str:
    """DATA as a file holds it, indented as LIKE is, which is what the file
    held: the lines that a user wrote are then the same lines afterwards."""
    indent = "  "
    for line in (like or "").splitlines():
        rest = line.lstrip(" \t")
        if rest and rest != line:
            indent = line[: len(line) - len(rest)]
            break
    return json.dumps(data, indent=indent, ensure_ascii=False) + "\n"


def _is_ours(entry: Any) -> bool:
    return isinstance(entry, dict) and ours(cast("dict[str, Any]", entry).get("command"))


def _strip(data: dict[str, Any], vendor: Vendor) -> dict[str, Any]:
    """A copy of DATA without Rig's hooks.  What a user wrote stays as it
    is, also where it is empty."""
    data = copy.deepcopy(data)
    if vendor.named:
        entry: Any = data.get(NAME)
        if not isinstance(entry, dict):
            return data
        entry = cast("dict[str, Any]", entry)
        found = False
        for event, items in list(entry.items()):
            if not isinstance(items, list):
                continue
            rest = [item for item in cast("list[Any]", items) if not _is_ours(item)]
            if len(rest) != len(cast("list[Any]", items)):
                found = True
                if rest:
                    entry[event] = rest
                else:
                    del entry[event]
        # What a user added to the set stays, and keeps the set.
        if found and not entry:
            del data[NAME]
        return data
    events: Any = data.get("hooks")
    if not isinstance(events, dict):
        return data
    events = cast("dict[str, Any]", events)
    changed = False
    for event, groups in list(events.items()):
        if not isinstance(groups, list):
            continue
        kept: list[Any] = []
        for group in cast("list[Any]", groups):
            handlers: Any = (
                cast("dict[str, Any]", group).get("hooks") if isinstance(group, dict) else None
            )
            if isinstance(handlers, list):
                rest = [item for item in cast("list[Any]", handlers) if not _is_ours(item)]
                if len(rest) != len(cast("list[Any]", handlers)):
                    changed = True
                    if not rest:
                        continue  # the group was Rig's
                    group = {**cast("dict[str, Any]", group), "hooks": rest}
            kept.append(group)
        if kept:
            events[event] = kept
        elif groups:
            del events[event]
    if changed and not events:
        del data["hooks"]
    return data


def _add(data: dict[str, Any], vendor: Vendor, text: str, where: str) -> dict[str, Any]:
    """DATA, which has no hooks of Rig's, with them."""
    if vendor.named:
        entry: Any = data.setdefault(NAME, {})
        if not isinstance(entry, dict):
            raise HooksError(f"{where} has `{NAME}` that is not a table, so it is left alone")
        for event in vendor.events:
            items: Any = cast("dict[str, Any]", entry).setdefault(event, [])
            if not isinstance(items, list):
                raise HooksError(
                    f"{where} has `{NAME}.{event}` that is not a list, so it is left alone"
                )
            cast("list[Any]", items).append(handler(text))
        return data
    events: Any = data.setdefault("hooks", {})
    if not isinstance(events, dict):
        raise HooksError(f"{where} has `hooks` that are not a table, so it is left alone")
    for event in vendor.events:
        groups: Any = cast("dict[str, Any]", events).setdefault(event, [])
        if not isinstance(groups, list):
            raise HooksError(f"{where} has `hooks.{event}` that is not a list, so it is left alone")
        cast("list[Any]", groups).append({"hooks": [handler(text)]})
    return data


def has_hooks(text: str | None, vendor: Vendor, hook_command: str) -> bool:
    """Whether TEXT, which is what VENDOR's hooks file holds, or None for
    no file, has Rig's hooks as HOOK_COMMAND makes them.  A file that cannot
    be read as hooks has none."""
    try:
        data = _read(text, "the file")
        return bool(data) and _add(_strip(data, vendor), vendor, hook_command, "the file") == data
    except HooksError:
        return False


def with_hooks(text: str | None, vendor: Vendor, hook_command: str, where: str) -> str:
    """What VENDOR's hooks file holds once Rig's hooks are in it.  TEXT is
    what it holds now, or None for no file, and WHERE is its name for a
    message.  Hooks of Rig's that an older command made are replaced.  TEXT
    itself is returned if nothing is to be changed.  Raises `HooksError` if
    the file is not what the vendor's program would read."""
    data = _read(text, where)
    made = _add(_strip(data, vendor), vendor, hook_command, where)
    return text if text is not None and made == data else _written(made, text)


def without(text: str | None, vendor: Vendor, where: str) -> str | None:
    """What VENDOR's hooks file holds once Rig's hooks are out of it: TEXT
    itself if it has none, and None if nothing else was in it, so that the
    file can go."""
    data = _read(text, where)
    made = _strip(data, vendor)
    if made == data:
        return text
    return _written(made, text) if made else None


def changes(old: str | None, new: str | None) -> list[str]:
    """The lines that differ between OLD and NEW, each with `+` or `-`
    before it, among the lines around them."""
    found = difflib.unified_diff(
        (old or "").splitlines(), (new or "").splitlines(), lineterm="", n=2
    )
    return [line for line in found if not line.startswith(("---", "+++", "@@"))]
