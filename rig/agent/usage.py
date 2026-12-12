"""Claude's figures of its plan, from its command `/usage` (doc/ACP.md 30.12).

Claude's adapter does not answer `quota/status`, and it sends its
rate-limit event only during a turn, with one or two windows in it.  Its
command `/usage` gives every window, the models' own among them, and runs
no model: it costs nothing.  So when the first conversation of Claude
starts, and when "Ask again" is chosen, Rig starts the adapter on its own,
out of sight, in a directory of its own, and sends it `/usage`.  The
owner asked for this on 2026-12-12: "run /usage at startup to fill the
plan ring".

The adapter answers with Markdown, which `meters` reads.  A window is one
line of it, such as `**Weekly · all models** — **11%** · Resets Dec 17,
8:00 AM CST`.  A line that is not of that shape is passed over, so that an
answer in another shape gives no figure rather than a wrong one.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import rig
from rig import paths
from rig.agent import acp, lines
from rig.agent.acp import Meter
from rig.agent.jsonrpc import Gone, Peer, RemoteError
from rig.agent.profiles import Profile
from rig.transport import Transport

if TYPE_CHECKING:
    from rig.agent.find import Launch
    from rig.editor import Editor

ADAPTER = "claude-agent-acp"  # the program whose `/usage` this reads
LIMIT = 30.0  # seconds that the whole of it may take

_LINE = re.compile(
    r"^\*\*(?P<label>.+?)\*\* — \*\*(?P<percent>\d+(?:\.\d+)?)%\*\*(?: · Resets (?P<resets>.+))?$"
)
_ESCAPED = re.compile(r"\\(.)")


def runs(profile: Profile) -> bool:
    """Whether PROFILE's agent is Claude's adapter, whose `/usage` this reads."""
    return bool(profile.command) and Path(profile.command[0]).name == ADAPTER


def _window(label: str) -> tuple[str, str]:
    """The identifier of the window that LABEL names, as Claude's rate-limit
    event names it, and the label as Rig says it: "Weekly, Opus"."""
    if label == "5-hour limit":
        return "five_hour", "5-hour"
    head, _, rest = label.partition(" · ")
    if head == "Weekly" and rest:
        if rest == "all models":
            return "seven_day", "Weekly, all models"
        key = re.sub(r"[^a-z0-9]+", "_", rest.lower()).strip("_")
        return f"seven_day_{key}", f"Weekly, {rest}"
    key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    return key, label


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# The adapter writes the time in English, whatever the locale is.
_WHEN = re.compile(
    r"^(?P<month>[A-Z][a-z]{2}) (?P<day>\d{1,2}), "
    r"(?P<hour>\d{1,2}):(?P<minute>\d{2}) (?P<half>AM|PM)\b"
)


def _resets(text: str, now: datetime) -> str | None:
    """When a window resets, from "Dec 17, 8:00 AM CST": a time of this
    machine's zone, which the adapter writes in, in the year that puts it
    nearest after NOW.  None for a time that is not of that shape."""
    match = _WHEN.match(text)
    if match is None or match["month"] not in _MONTHS:
        return None
    hour = int(match["hour"]) % 12 + (12 if match["half"] == "PM" else 0)
    local = now.astimezone()
    try:
        found = datetime(
            local.year,
            _MONTHS.index(match["month"]) + 1,
            int(match["day"]),
            hour,
            int(match["minute"]),
            tzinfo=local.tzinfo,
        )
        if found < local - timedelta(days=1):
            found = found.replace(year=local.year + 1)
    except ValueError:
        return None  # a day that the month does not have
    return found.isoformat()


def meters(text: str, now: datetime | None = None) -> tuple[Meter, ...]:
    """The windows of the plan that the Markdown of `/usage` lists."""
    now = datetime.now().astimezone() if now is None else now
    found: list[Meter] = []
    for line in text.splitlines():
        match = _LINE.match(line.strip())
        if match is None:
            continue
        ident, label = _window(_ESCAPED.sub(r"\1", match["label"]))
        used = min(1.0, max(0.0, float(match["percent"]) / 100))
        resets = _resets(match["resets"], now) if match["resets"] else None
        found.append(Meter(ident, label=label, used=used, resets=resets))
    return tuple(found)


async def ask(editor: Editor, launch: Launch, name: str) -> tuple[Meter, ...]:
    """Start Claude's adapter as LAUNCH says, out of sight, send it
    `/usage`, and read the windows from its answer.  NAME names the process
    in the list of tasks.  An adapter that fails, refuses or takes more than
    LIMIT seconds gives nothing.  The process is stopped in every case."""
    where = paths.cache_dir() / "usage"
    where.mkdir(parents=True, exist_ok=True)
    said: list[str] = []
    peer: Peer | None = None

    def received(message: Any) -> None:
        if peer is not None:
            peer.received(message)

    def exited(_: Transport) -> None:
        if peer is not None:
            peer.close()  # a request that waits fails with `Gone`

    transport = Transport(
        editor,
        f"{name} usage",
        list(launch.argv),
        where,
        on_message=received,
        on_log=lambda _: None,
        on_exit=exited,
        kind="agent",
        environment=launch.environment,
        framing=lines,
    )
    peer = Peer(transport.send, name=f"{name} usage")

    def update(params: Any) -> None:
        with contextlib.suppress(acp.Malformed):
            found = acp.session_update(params).update
            if isinstance(found, acp.AgentMessageChunk) and isinstance(found.content, acp.Text):
                said.append(found.content.text)

    def refuse(_: Any) -> dict[str, Any]:
        return {"outcome": {"outcome": "cancelled"}}  # it asks nothing for `/usage`

    peer.handlers["session/update"] = update
    peer.handlers["session/request_permission"] = refuse
    transport.start()
    try:
        async with asyncio.timeout(LIMIT):
            started = await acp.initialize(peer, version=rig.__version__)
            opened = await acp.new_session(peer, str(where))
            await acp.prompt(peer, opened.session_id, [{"type": "text", "text": "/usage"}])
            if started.capabilities.close_session:
                with contextlib.suppress(RemoteError):
                    await acp.close_session(peer, opened.session_id)
    except RemoteError, acp.Malformed, TimeoutError, Gone, OSError:
        return ()
    finally:
        peer.close()
        transport.terminate()
    return meters("".join(said))
