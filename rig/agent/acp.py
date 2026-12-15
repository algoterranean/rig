"""The Agent Client Protocol, version 1 (doc/ACP.md 6.2).

There is a function for each method that Rig calls, a record for each thing
that an agent sends, and nothing else.  The records are built from the JSON
by hand.  An unknown field is ignored and an unknown kind becomes
`Unknown(raw)`, because agents send extensions and the protocol is still
growing.  A known kind that lacks a field which it must have becomes
`Unknown(raw)` too, so that one bad update does not end a conversation.

The names of the fields are those of the protocol's schema, which is
`schema/v1/schema.json` in `github.com/agentclientprotocol/agent-client-protocol`.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, cast

from rig.agent.jsonrpc import Peer

PROTOCOL_VERSION = 1

# The errors that the protocol adds to those of JSON-RPC.
AUTH_REQUIRED = -32000
RESOURCE_NOT_FOUND = -32002
REQUEST_CANCELLED = -32800


class Malformed(ValueError):
    """What the agent sent does not have the shape that the protocol gives it."""


# -- reading JSON -------------------------------------------------------------------------


def _table(value: Any) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return cast("list[Any]", value) if isinstance(value, list) else []


def _text(raw: Mapping[str, Any], key: str, default: str = "") -> str:
    value = raw.get(key)
    return value if isinstance(value, str) else default


def _maybe(raw: Mapping[str, Any], key: str) -> str | None:
    value = raw.get(key)
    return value if isinstance(value, str) else None


def _need(raw: Mapping[str, Any], key: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str):
        raise Malformed(f"{key} is missing or is not a string")
    return value


def _whole(raw: Mapping[str, Any], key: str) -> int | None:
    value = raw.get(key)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _tables(raw: Mapping[str, Any], key: str) -> list[dict[str, Any]]:
    return [_table(item) for item in _list(raw.get(key)) if isinstance(item, dict)]


def _texts(raw: Mapping[str, Any], key: str) -> tuple[str, ...]:
    return tuple(item for item in _list(raw.get(key)) if isinstance(item, str))


def _offered(raw: Mapping[str, Any], key: str) -> bool:
    """Whether RAW has the capability KEY.  A capability is `true` or an
    object, and one that is absent, `null` or `false` is not there."""
    value = raw.get(key)
    return value is not None and value is not False


# -- anything that is not understood ------------------------------------------------------


@dataclass(frozen=True)
class Unknown:
    """A kind of update, of content or of a tool's content that this client
    does not have a record for, as it arrived."""

    raw: Any


# -- content ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Text:
    text: str


@dataclass(frozen=True)
class Image:
    data: str  # base64
    mime_type: str
    uri: str | None = None


@dataclass(frozen=True)
class Audio:
    data: str  # base64
    mime_type: str


@dataclass(frozen=True)
class ResourceLink:
    """A resource that is named and not sent."""

    uri: str
    name: str
    title: str | None = None
    description: str | None = None
    mime_type: str | None = None
    size: int | None = None


@dataclass(frozen=True)
class Resource:
    """A resource that is sent whole: `text` or `blob` holds it."""

    uri: str
    mime_type: str | None = None
    text: str | None = None
    blob: str | None = None  # base64


Content = Text | Image | Audio | ResourceLink | Resource | Unknown


def content(raw: Any) -> Content:
    """The record of one content block."""
    if not isinstance(raw, dict):
        return Unknown(raw)
    try:
        return _content(_table(raw))
    except Malformed:
        return Unknown(raw)


def _content(raw: dict[str, Any]) -> Content:
    kind = raw.get("type")
    if kind == "text":
        return Text(_need(raw, "text"))
    if kind == "image":
        return Image(_need(raw, "data"), _need(raw, "mimeType"), _maybe(raw, "uri"))
    if kind == "audio":
        return Audio(_need(raw, "data"), _need(raw, "mimeType"))
    if kind == "resource_link":
        return ResourceLink(
            uri=_need(raw, "uri"),
            name=_need(raw, "name"),
            title=_maybe(raw, "title"),
            description=_maybe(raw, "description"),
            mime_type=_maybe(raw, "mimeType"),
            size=_whole(raw, "size"),
        )
    if kind == "resource":
        inner = _table(raw.get("resource"))
        text, blob = _maybe(inner, "text"), _maybe(inner, "blob")
        if text is None and blob is None:
            raise Malformed("a resource with no text and no blob")
        return Resource(_need(inner, "uri"), _maybe(inner, "mimeType"), text, blob)
    return Unknown(raw)


def text_block(text: str) -> dict[str, Any]:
    """TEXT as a content block, for a prompt."""
    return {"type": "text", "text": text}


# -- initialize ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Implementation:
    """The name and the version of a program."""

    name: str
    version: str
    title: str | None = None


@dataclass(frozen=True)
class AuthMethod:
    """One way to sign in.  With the kind `agent` the agent does it when
    `authenticate` is called.  With the kind `terminal` the agent's own
    program is run in a terminal, with `args` added and `env` set."""

    id: str
    name: str
    kind: str = "agent"
    description: str | None = None
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True)
class Capabilities:
    """What an agent says that it can do.  One that it does not send is
    absent, which the protocol requires."""

    load_session: bool = False
    resume_session: bool = False
    list_sessions: bool = False
    close_session: bool = False
    logout: bool = False
    auth_status: bool = False  # the extension `auth/status`
    quota: bool = False  # `quota/status`, the plan's limits (doc/ACP.md 30)
    image: bool = False
    audio: bool = False
    embedded_context: bool = False
    raw: Mapping[str, Any] = field(default_factory=dict[str, Any])


@dataclass(frozen=True)
class Initialized:
    """The answer to `initialize`."""

    protocol_version: int
    agent: Implementation | None = None
    capabilities: Capabilities = field(default_factory=Capabilities)
    auth_methods: tuple[AuthMethod, ...] = ()
    # The extension `_session/steering`, which the answer's own `_meta`
    # offers, and not `agentCapabilities` (doc/ACP.md 9.3).
    steering: bool = False


def _implementation(raw: Any) -> Implementation | None:
    found = _table(raw)
    name = _maybe(found, "name")
    if name is None:
        return None
    return Implementation(name, _text(found, "version"), _maybe(found, "title"))


def _auth_method(raw: dict[str, Any]) -> AuthMethod:
    env = {name: value for name, value in _table(raw.get("env")).items() if isinstance(value, str)}
    return AuthMethod(
        id=_need(raw, "id"),
        name=_text(raw, "name", _need(raw, "id")),
        kind=_text(raw, "type", "agent"),
        description=_maybe(raw, "description"),
        args=_texts(raw, "args"),
        env=env,
    )


def capabilities(raw: Any) -> Capabilities:
    """The record of `agentCapabilities`."""
    found = _table(raw)
    sessions = _table(found.get("sessionCapabilities"))
    auth = _table(found.get("auth"))
    prompt = _table(found.get("promptCapabilities"))
    return Capabilities(
        load_session=found.get("loadSession") is True,
        resume_session=_offered(sessions, "resume"),
        list_sessions=_offered(sessions, "list"),
        close_session=_offered(sessions, "close"),
        logout=_offered(auth, "logout"),
        auth_status=_offered(auth, "status"),
        quota=_offered(found, "quota"),
        image=prompt.get("image") is True,
        audio=prompt.get("audio") is True,
        embedded_context=prompt.get("embeddedContext") is True,
        raw=found,
    )


def initialized(raw: Any) -> Initialized:
    """The record of the answer to `initialize`."""
    found = _table(raw)
    version = _whole(found, "protocolVersion")
    if version is None:
        raise Malformed("the answer to initialize has no protocolVersion")
    methods: list[AuthMethod] = []
    for item in _tables(found, "authMethods"):
        try:
            methods.append(_auth_method(item))
        except Malformed:
            continue
    return Initialized(
        protocol_version=version,
        agent=_implementation(found.get("agentInfo")),
        capabilities=capabilities(found.get("agentCapabilities")),
        auth_methods=tuple(methods),
        steering=_table(_table(found.get("_meta")).get("steering")).get("supported") is True,
    )


# The states of a login, as the extension `auth/status` names them.
AUTH_STATES = ("authenticated", "unauthenticated", "unknown")


@dataclass(frozen=True)
class Account:
    """A login that the agent has, as the agent describes it.  `label` is
    what the agent calls the source of the login, such as the name of a
    plan.  Nothing else of an account is kept: not its address, and not
    its organisation."""

    label: str
    active: bool = False


@dataclass(frozen=True)
class AuthStatus:
    """The answer to the extension `auth/status`, and what the
    notification `auth/status_update` carries."""

    state: str
    accounts: tuple[Account, ...] = ()

    @property
    def label(self) -> str:
        """What the agent calls the login that it uses, or the empty string.
        It is the label of the one account that is in use, or of the only
        account that there is.  Nothing else is taken for it."""
        active = [account for account in self.accounts if account.active]
        if len(active) == 1:
            return active[0].label
        if not active and len(self.accounts) == 1:
            return self.accounts[0].label
        return ""


def auth_status(raw: Any) -> AuthStatus:
    """The record of the answer to `auth/status`."""
    found = _table(raw)
    state = _need(found, "state")
    accounts = tuple(
        Account(_text(item, "label").strip(), item.get("active") is True)
        for item in _tables(found, "accounts")
    )
    return AuthStatus(state if state in AUTH_STATES else "unknown", accounts)


def client_capabilities(*, read_files: bool = False, forms: bool = False) -> dict[str, Any]:
    """What Rig says that it can do.  `fs` and `terminal` are left out, so
    that an agent uses its own tools to read, write and run.  READ_FILES
    offers `fs/read_text_file`, which only a trial does (doc/ACP.md 22, F7).
    FORMS offers `elicitation/create` in the form mode, which a client that
    has someone to ask does."""
    found: dict[str, Any] = {
        "auth": {"terminal": True},
        "session": {"configOptions": {"boolean": {}}, "notices": {}, "compaction": {}},
    }
    if read_files:
        found["fs"] = {"readTextFile": True}
    if forms:
        found["elicitation"] = {"form": {}}
    return found


# -- sessions -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Mode:
    id: str
    name: str
    description: str | None = None


@dataclass(frozen=True)
class Modes:
    """The modes of a session, for an agent that has modes and no options."""

    current: str
    available: tuple[Mode, ...] = ()


@dataclass(frozen=True)
class Choice:
    """One value that an option can have.  `group` is the name of the group
    that the agent lists it under, if it lists its values in groups."""

    value: str
    name: str
    description: str | None = None
    group: str | None = None


@dataclass(frozen=True)
class ConfigOption:
    """One option of a session.  The kind is `select` or `boolean`, and
    `current` is a value of `choices` or a truth value."""

    id: str
    name: str
    kind: str
    current: str | bool
    choices: tuple[Choice, ...] = ()
    category: str | None = None
    description: str | None = None


@dataclass(frozen=True)
class Opened:
    """The answer to `session/new`, `session/load` or `session/resume`."""

    session_id: str
    modes: Modes | None = None
    options: tuple[ConfigOption, ...] = ()


@dataclass(frozen=True)
class SessionInfo:
    """One session that can be continued, from `session/list`."""

    session_id: str
    cwd: str
    title: str | None = None
    updated_at: str | None = None


@dataclass(frozen=True)
class SessionList:
    sessions: tuple[SessionInfo, ...] = ()
    next_cursor: str | None = None  # given to `list_sessions` for the next page


@dataclass(frozen=True)
class PromptResult:
    """How a turn ended.  `meta` is the answer's `_meta`, which may carry an
    agent's extensions."""

    stop_reason: str
    meta: Mapping[str, Any] = field(default_factory=dict[str, Any])


def _modes(raw: Any) -> Modes | None:
    found = _table(raw)
    current = _maybe(found, "currentModeId")
    if current is None:
        return None
    available = tuple(
        Mode(item["id"], _text(item, "name", item["id"]), _maybe(item, "description"))
        for item in _tables(found, "availableModes")
        if isinstance(item.get("id"), str)
    )
    return Modes(current, available)


def _choice(raw: dict[str, Any], group: str | None) -> Choice:
    value = _need(raw, "value")
    return Choice(value, _text(raw, "name", value), _maybe(raw, "description"), group)


def _config_option(raw: dict[str, Any]) -> ConfigOption:
    ident = _need(raw, "id")
    kind = _text(raw, "type", "select")
    current = raw.get("currentValue")
    choices: list[Choice] = []
    if kind == "boolean":
        if not isinstance(current, bool):
            raise Malformed("a boolean option with no truth value")
    else:
        if not isinstance(current, str):
            raise Malformed("an option with no current value")
        for item in _tables(raw, "options"):
            if "options" in item:  # a group of values
                name = _text(item, "name", _text(item, "group"))
                choices.extend(_choice(inner, name) for inner in _tables(item, "options"))
            else:
                choices.append(_choice(item, None))
    return ConfigOption(
        id=ident,
        name=_text(raw, "name", ident),
        kind=kind,
        current=current,
        choices=tuple(choices),
        category=_maybe(raw, "category"),
        description=_maybe(raw, "description"),
    )


def config_options(raw: Any) -> tuple[ConfigOption, ...]:
    """The records of a list of options.  One that is not understood is left out."""
    found: list[ConfigOption] = []
    for item in _list(raw):
        if not isinstance(item, dict):
            continue
        try:
            found.append(_config_option(_table(item)))
        except Malformed:
            continue
    return tuple(found)


def opened(raw: Any, session_id: str | None = None) -> Opened:
    """The record of the answer to `session/new`.  The answers to
    `session/load` and `session/resume` do not name the session, so
    SESSION_ID is given for them."""
    found = _table(raw)
    ident = session_id if session_id is not None else _maybe(found, "sessionId")
    if ident is None:
        raise Malformed("the answer to session/new has no sessionId")
    return Opened(ident, _modes(found.get("modes")), config_options(found.get("configOptions")))


def session_list(raw: Any) -> SessionList:
    """The record of the answer to `session/list`."""
    found = _table(raw)
    sessions = tuple(
        SessionInfo(
            item["sessionId"], _text(item, "cwd"), _maybe(item, "title"), _maybe(item, "updatedAt")
        )
        for item in _tables(found, "sessions")
        if isinstance(item.get("sessionId"), str)
    )
    return SessionList(sessions, _maybe(found, "nextCursor"))


# -- updates ------------------------------------------------------------------------------


@dataclass(frozen=True)
class UserMessageChunk:
    """A piece of what the user said, which an agent sends when a
    conversation is loaded."""

    content: Content
    message_id: str | None = None


@dataclass(frozen=True)
class AgentMessageChunk:
    """A piece of the agent's answer.  Chunks with one `message_id` are one message."""

    content: Content
    message_id: str | None = None


@dataclass(frozen=True)
class AgentThoughtChunk:
    """A piece of the agent's reasoning."""

    content: Content
    message_id: str | None = None


@dataclass(frozen=True)
class Diff:
    """A change to a file, as a tool's content.  A file that is new has no `old_text`."""

    path: str
    new_text: str
    old_text: str | None = None


@dataclass(frozen=True)
class TerminalOutput:
    """The output of a terminal.  Rig offers no terminal of its own, but
    `codex-acp` names its own command's terminal so, and sends what the
    command writes in the tool call's `_meta` (`terminal_output`)."""

    terminal_id: str


ToolContent = Content | Diff | TerminalOutput


@dataclass(frozen=True)
class Location:
    """A place in a file that a tool is working at."""

    path: str
    line: int | None = None


@dataclass(frozen=True)
class ToolCall:
    """A tool that the agent has started to use."""

    id: str
    title: str
    kind: str = "other"
    status: str = "pending"
    content: tuple[ToolContent, ...] = ()
    locations: tuple[Location, ...] = ()
    raw_input: Any = None
    raw_output: Any = None
    name: str | None = None
    # What the command wrote since the last update, which `codex-acp` sends
    # in `_meta.terminal_output_delta`, and its exit status.
    terminal_output: str = ""
    exit_code: int | None = None


@dataclass(frozen=True)
class ToolCallUpdate:
    """A change to a tool call.  A field that is None has not changed, and
    `content` and `locations` replace what was there."""

    id: str
    title: str | None = None
    kind: str | None = None
    status: str | None = None
    content: tuple[ToolContent, ...] | None = None
    locations: tuple[Location, ...] | None = None
    raw_input: Any = None
    raw_output: Any = None
    name: str | None = None
    terminal_output: str = ""  # as `ToolCall` has it
    exit_code: int | None = None


@dataclass(frozen=True)
class PlanEntry:
    content: str
    priority: str = "medium"
    status: str = "pending"


@dataclass(frozen=True)
class Plan:
    """The agent's plan, whole.  Each one replaces the one before it."""

    entries: tuple[PlanEntry, ...] = ()


@dataclass(frozen=True)
class Command:
    """A command of the agent's own, which a prompt runs with a slash before
    its name.  `hint` describes what is typed after the name."""

    name: str
    description: str = ""
    hint: str | None = None


@dataclass(frozen=True)
class AvailableCommands:
    commands: tuple[Command, ...] = ()


@dataclass(frozen=True)
class CurrentMode:
    mode_id: str


@dataclass(frozen=True)
class ConfigOptions:
    """All of the session's options, after one of them changed."""

    options: tuple[ConfigOption, ...] = ()


@dataclass(frozen=True)
class SessionInfoChanged:
    """A new title or time for the session.  `changed` names the fields that
    the update carried: a title that is in it and is None was taken away."""

    title: str | None = None
    updated_at: str | None = None
    changed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Cost:
    amount: float
    currency: str


@dataclass(frozen=True)
class Usage:
    """How much of the context window is used, in tokens.  RATE_LIMITS are
    the windows of the plan's limits in Claude's last rate-limit event,
    which its adapter puts in `_meta["_claude/rateLimit"]` (doc/ACP.md
    30.2)."""

    used: int
    size: int
    cost: Cost | None = None
    rate_limits: tuple[Meter, ...] = ()


@dataclass(frozen=True)
class Meter:
    """One window of a limit of the plan, such as five hours or a week, or
    a balance of credits.  `used` is the share used, from 0 to 1, when the
    agent says it.  `window` is a length of ISO 8601, such as `PT5H` or
    `P7D`, and `resets` the time of ISO 8601 at which the window starts
    again."""

    id: str
    label: str | None = None
    used: float | None = None
    remaining: float | None = None
    unit: str | None = None
    window: str | None = None
    resets: str | None = None
    status: str | None = None  # ok, warning or exceeded


@dataclass(frozen=True)
class Pool:
    """One limit of the plan, such as the plan's own or a model's, with
    its windows.  `state` is available, exhausted or unavailable."""

    id: str
    label: str | None = None
    state: str | None = None
    meters: tuple[Meter, ...] = ()


@dataclass(frozen=True)
class Quota:
    """The answer to `quota/status`, and what `quota/status_update` carries."""

    pools: tuple[Pool, ...] = ()


@dataclass(frozen=True)
class Notice:
    """Something that the agent wants the user to see, which is not part of an answer."""

    severity: str
    title: str
    description: str | None = None


@dataclass(frozen=True)
class Compaction:
    """The state of a compaction of the conversation."""

    id: str
    status: str
    summary: tuple[Content, ...] | None = None
    error: str | None = None


@dataclass(frozen=True)
class CompactionSummaryChunk:
    id: str
    content: Content


Update = (
    UserMessageChunk
    | AgentMessageChunk
    | AgentThoughtChunk
    | ToolCall
    | ToolCallUpdate
    | Plan
    | AvailableCommands
    | CurrentMode
    | ConfigOptions
    | SessionInfoChanged
    | Usage
    | Notice
    | Compaction
    | CompactionSummaryChunk
    | Unknown
)


@dataclass(frozen=True)
class SessionUpdate:
    """One `session/update` notification."""

    session_id: str
    update: Update


def _tool_content(raw: dict[str, Any]) -> ToolContent:
    kind = raw.get("type")
    if kind == "content":
        return content(raw.get("content"))
    if kind == "diff":
        try:
            return Diff(_need(raw, "path"), _need(raw, "newText"), _maybe(raw, "oldText"))
        except Malformed:
            return Unknown(raw)
    if kind == "terminal" and isinstance(raw.get("terminalId"), str):
        return TerminalOutput(raw["terminalId"])
    return Unknown(raw)


def _tool_contents(raw: Mapping[str, Any]) -> tuple[ToolContent, ...] | None:
    if not isinstance(raw.get("content"), list):
        return None
    return tuple(_tool_content(item) for item in _tables(raw, "content"))


def _locations(raw: Mapping[str, Any]) -> tuple[Location, ...] | None:
    if not isinstance(raw.get("locations"), list):
        return None
    return tuple(
        Location(item["path"], _whole(item, "line"))
        for item in _tables(raw, "locations")
        if isinstance(item.get("path"), str)
    )


def _terminal(raw: Mapping[str, Any]) -> tuple[str, int | None]:
    """What a command wrote and its exit status, as `codex-acp` sends them
    in a tool call's `_meta`: `terminal_output_delta.data`, which is what
    is new, and `terminal_exit.exit_code`."""
    meta = _table(raw.get("_meta"))
    data = _table(meta.get("terminal_output_delta")).get("data")
    code = _table(meta.get("terminal_exit")).get("exit_code")
    return (
        data if isinstance(data, str) else "",
        code if isinstance(code, int) and not isinstance(code, bool) else None,
    )


def _tool_call(raw: dict[str, Any]) -> ToolCall:
    written, code = _terminal(raw)
    return ToolCall(
        id=_need(raw, "toolCallId"),
        title=_text(raw, "title"),
        kind=_text(raw, "kind", "other"),
        status=_text(raw, "status", "pending"),
        content=_tool_contents(raw) or (),
        locations=_locations(raw) or (),
        raw_input=raw.get("rawInput"),
        raw_output=raw.get("rawOutput"),
        name=_maybe(raw, "name"),
        terminal_output=written,
        exit_code=code,
    )


def tool_call_update(raw: Any) -> ToolCallUpdate:
    """The record of a change to a tool call.  A permission request carries one too."""
    found = _table(raw)
    written, code = _terminal(found)
    return ToolCallUpdate(
        id=_need(found, "toolCallId"),
        title=_maybe(found, "title"),
        kind=_maybe(found, "kind"),
        status=_maybe(found, "status"),
        content=_tool_contents(found),
        locations=_locations(found),
        raw_input=found.get("rawInput"),
        raw_output=found.get("rawOutput"),
        name=_maybe(found, "name"),
        terminal_output=written,
        exit_code=code,
    )


def _chunk(kind: Callable[[Content, str | None], Update]) -> Callable[[dict[str, Any]], Update]:
    def make(raw: dict[str, Any]) -> Update:
        if "content" not in raw:
            raise Malformed("a chunk with no content")
        return kind(content(raw["content"]), _maybe(raw, "messageId"))

    return make


def _whole_list(raw: Mapping[str, Any], key: str) -> None:
    """Raise `Malformed` unless RAW has the list KEY.  An update that
    replaces a whole list must carry it: a missing list is not an empty one,
    and must not take away what was there."""
    if not isinstance(raw.get(key), list):
        raise Malformed(f"{key} is missing or is not a list")


def _plan(raw: dict[str, Any]) -> Plan:
    _whole_list(raw, "entries")
    return Plan(
        tuple(
            PlanEntry(
                item["content"], _text(item, "priority", "medium"), _text(item, "status", "pending")
            )
            for item in _tables(raw, "entries")
            if isinstance(item.get("content"), str)
        )
    )


def _commands(raw: dict[str, Any]) -> AvailableCommands:
    _whole_list(raw, "availableCommands")
    return AvailableCommands(
        tuple(
            Command(
                item["name"], _text(item, "description"), _maybe(_table(item.get("input")), "hint")
            )
            for item in _tables(raw, "availableCommands")
            if isinstance(item.get("name"), str)
        )
    )


def _options_changed(raw: dict[str, Any]) -> ConfigOptions:
    _whole_list(raw, "configOptions")
    return ConfigOptions(config_options(raw["configOptions"]))


def _session_info(raw: dict[str, Any]) -> SessionInfoChanged:
    changed = tuple(
        name for name, key in (("title", "title"), ("updated_at", "updatedAt")) if key in raw
    )
    return SessionInfoChanged(_maybe(raw, "title"), _maybe(raw, "updatedAt"), changed)


def _usage(raw: dict[str, Any]) -> Usage:
    used, size = _whole(raw, "used"), _whole(raw, "size")
    if used is None or size is None:
        raise Malformed("a usage update with no numbers")
    price = _table(raw.get("cost"))
    amount = price.get("amount")
    cost = None
    if isinstance(amount, (int, float)) and not isinstance(amount, bool):
        cost = Cost(float(amount), _text(price, "currency"))
    limit = _table(_table(raw.get("_meta")).get("_claude/rateLimit"))
    return Usage(used, size, cost, _claude_meters(limit))


def _real(raw: Mapping[str, Any], key: str) -> float | None:
    value = raw.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) else None
    return None


def _share(percent: float | None) -> float | None:
    return None if percent is None else min(1.0, max(0.0, percent / 100))


def _claude_meters(raw: Mapping[str, Any]) -> tuple[Meter, ...]:
    """The windows in Claude Code's last rate-limit event, each a meter
    named by its window.  The event names one window, `rateLimitType`, and
    lists the windows whose use it knows in `unifiedWindows`, each with its
    `utilization` from 0 to 1 (doc/ACP.md 30.7, F24).  A window whose use
    is not said is left out unless it is over its limit.  `resetsAt` is in
    seconds since the epoch."""
    windows = _table(raw.get("unifiedWindows"))
    found: dict[str, Meter] = {}
    for kind, window in windows.items():
        if isinstance(window, Mapping):
            found[kind] = _claude_meter(kind, cast("Mapping[str, Any]", window))
    kind = _maybe(raw, "rateLimitType")
    if kind is not None:
        named = _claude_meter(kind, raw)
        known = found.get(kind)
        if known is not None:
            named = replace(
                known,
                used=named.used if named.used is not None else known.used,
                status=named.status or known.status,
            )
        found[kind] = named
    return tuple(m for m in found.values() if m.used is not None or m.status == "exceeded")


def _claude_meter(kind: str, raw: Mapping[str, Any]) -> Meter:
    """One window of a rate-limit event.  A `utilization` past 1 is taken
    for a percentage."""
    used = _real(raw, "utilization")
    if used is not None:
        used = min(1.0, max(0.0, used / 100 if used > 1 else used))
    resets = _real(raw, "resetsAt")
    status = {"allowed": "ok", "allowed_warning": "warning", "rejected": "exceeded"}.get(
        _text(raw, "status")
    )
    return Meter(
        id=kind,
        used=used,
        resets=datetime.fromtimestamp(resets, UTC).isoformat() if resets is not None else None,
        status=status,
    )


def _meter(raw: Mapping[str, Any]) -> Meter:
    return Meter(
        id=_need(raw, "meterId"),
        label=_maybe(raw, "label"),
        used=_share(_real(raw, "usedPercent")),
        remaining=_real(raw, "remaining"),
        unit=_maybe(raw, "unit"),
        window=_maybe(raw, "window"),
        resets=_maybe(raw, "resetsAt"),
        status=_maybe(raw, "status"),
    )


def quota(raw: Any) -> Quota:
    """The record of the answer to `quota/status`, or of what the
    notification `quota/status_update` carries.  A pool or a meter that
    lacks its identifier is left out, as the protocol's own reader does."""
    pools: list[Pool] = []
    for item in _tables(_table(raw), "pools"):
        meters: list[Meter] = []
        for one in _tables(item, "meters"):
            with contextlib.suppress(Malformed):
                meters.append(_meter(one))
        with contextlib.suppress(Malformed):
            pools.append(
                Pool(
                    _need(item, "poolId"),
                    _maybe(item, "label"),
                    _maybe(item, "state"),
                    tuple(meters),
                )
            )
    return Quota(tuple(pools))


def _compaction(raw: dict[str, Any]) -> Compaction:
    summary = raw.get("summary")
    return Compaction(
        id=_need(raw, "compactionId"),
        status=_need(raw, "status"),
        summary=tuple(content(item) for item in _list(summary))
        if isinstance(summary, list)
        else None,
        error=_maybe(raw, "error"),
    )


def _summary_chunk(raw: dict[str, Any]) -> CompactionSummaryChunk:
    if "content" not in raw:
        raise Malformed("a chunk with no content")
    return CompactionSummaryChunk(_need(raw, "compactionId"), content(raw["content"]))


_UPDATES: dict[str, Callable[[dict[str, Any]], Update]] = {
    "user_message_chunk": _chunk(UserMessageChunk),
    "agent_message_chunk": _chunk(AgentMessageChunk),
    "agent_thought_chunk": _chunk(AgentThoughtChunk),
    "tool_call": _tool_call,
    "tool_call_update": tool_call_update,
    "plan": _plan,
    "available_commands_update": _commands,
    "current_mode_update": lambda raw: CurrentMode(_need(raw, "currentModeId")),
    "config_option_update": _options_changed,
    "session_info_update": _session_info,
    "usage_update": _usage,
    "notice": lambda raw: Notice(
        _text(raw, "severity", "info"), _need(raw, "title"), _maybe(raw, "description")
    ),
    "compaction_update": _compaction,
    "compaction_summary_chunk": _summary_chunk,
}


def update(raw: Any) -> Update:
    """The record of one update, which is the `update` of a `session/update`."""
    if not isinstance(raw, dict):
        return Unknown(raw)
    found = _table(raw)
    make = _UPDATES.get(_text(found, "sessionUpdate"))
    if make is None:
        return Unknown(raw)
    try:
        return make(found)
    except Malformed:
        return Unknown(raw)


def session_update(params: Any) -> SessionUpdate:
    """The record of the parameters of a `session/update` notification."""
    found = _table(params)
    return SessionUpdate(_text(found, "sessionId"), update(found.get("update")))


# -- what an agent asks -------------------------------------------------------------------


@dataclass(frozen=True)
class PermissionOption:
    """One answer to a permission request.  The kind is `allow_once`,
    `allow_always`, `reject_once` or `reject_always`."""

    id: str
    name: str
    kind: str


@dataclass(frozen=True)
class PermissionRequest:
    """The parameters of `session/request_permission`."""

    session_id: str
    tool_call: ToolCallUpdate
    options: tuple[PermissionOption, ...] = ()


def permission_request(params: Any) -> PermissionRequest:
    """The record of a permission request.  Raises `Malformed` if it names
    no tool call, because there is then nothing to ask about."""
    found = _table(params)
    options = tuple(
        PermissionOption(
            item["optionId"], _text(item, "name", item["optionId"]), _text(item, "kind")
        )
        for item in _tables(found, "options")
        if isinstance(item.get("optionId"), str)
    )
    return PermissionRequest(
        _text(found, "sessionId"), tool_call_update(found.get("toolCall")), options
    )


@dataclass(frozen=True)
class FormField:
    """One thing that a form asks for.  The kind is `string`, `number`,
    `integer`, `boolean` or `array`.  `choices` are the values that it may
    have, each with what it is called and what the agent says of it, and a
    field of the kind `array` takes several of them."""

    name: str
    kind: str = "string"
    title: str = ""
    description: str | None = None
    default: Any = None
    choices: tuple[Choice, ...] = ()
    required: bool = False


@dataclass(frozen=True)
class Elicitation:
    """The parameters of `elicitation/create`.  The mode is `form` or `url`."""

    mode: str
    message: str
    fields: tuple[FormField, ...] = ()
    session_id: str | None = None
    tool_call_id: str | None = None


# The name of the field in which a question of a form is answered in the
# user's own words is the question's name and this (`claude-agent-acp`).
OTHER = "_custom"


@dataclass(frozen=True)
class Question:
    """One question of a form, as it is shown: the field that is asked, the
    field in which it may be answered in the user's own words instead, and
    the question's whole text, which is empty if the agent gave none."""

    field: FormField
    other: FormField | None = None
    text: str = ""


def _choices(raw: Mapping[str, Any]) -> tuple[Choice, ...]:
    """The values that a field may have: a plain list, or a list of values
    that each have a title and maybe a description."""
    found: list[Choice] = []
    for value in _list(raw.get("enum")):
        if isinstance(value, str):
            found.append(Choice(value, value))
    for key in ("oneOf", "anyOf"):
        for item in _tables(raw, key):
            value = item.get("const")
            if isinstance(value, str):
                found.append(
                    Choice(value, _text(item, "title", value), _maybe(item, "description"))
                )
    return tuple(found)


def questions(form: Elicitation) -> tuple[Question, ...]:
    """The questions of FORM, in order.  A field of text that is named for a
    field with choices, with `OTHER` after the name, is where that question
    is answered in the user's own words: it is a part of the question, and
    not a question of its own.  A question's text is its field's
    description.  The one question of a form has the form's message for its
    text if its field has no description, as `claude-agent-acp` sends it
    (doc/ACP.md, fact F17)."""
    by_name = {item.name: item for item in form.fields}
    others: dict[str, FormField] = {}
    for item in form.fields:
        asked = by_name.get(item.name.removesuffix(OTHER))
        if item.name.endswith(OTHER) and asked is not None and asked.choices:
            if item.kind == "string" and not item.choices:
                others[asked.name] = item
    taken = {other.name for other in others.values()}
    found = [
        Question(item, others.get(item.name), item.description or "")
        for item in form.fields
        if item.name not in taken
    ]
    if len(found) == 1 and not found[0].text:
        found[0] = replace(found[0], text=form.message)
    return tuple(found)


def elicitation(params: Any) -> Elicitation:
    """The record of a request for the user to fill in a form.  Raises
    `Malformed` if a form has no schema of fields."""
    found = _table(params)
    mode = _text(found, "mode", "form")
    fields: list[FormField] = []
    if mode == "form":
        schema = _table(found.get("requestedSchema"))
        if not isinstance(schema.get("properties"), dict):
            raise Malformed("a form with no fields")
        required = set(_texts(schema, "required"))
        for name, raw in _table(schema["properties"]).items():
            if not isinstance(raw, dict):
                continue
            field_ = _table(raw)
            kind = _text(field_, "type", "string")
            choices = _choices(_table(field_.get("items")) if kind == "array" else field_)
            fields.append(
                FormField(
                    name=name,
                    kind=kind,
                    title=_text(field_, "title", name),
                    description=_maybe(field_, "description"),
                    default=field_.get("default"),
                    choices=choices,
                    required=name in required,
                )
            )
    return Elicitation(
        mode=mode,
        message=_text(found, "message"),
        fields=tuple(fields),
        session_id=_maybe(found, "sessionId"),
        tool_call_id=_maybe(found, "toolCallId"),
    )


def accepted(content: Mapping[str, Any]) -> dict[str, Any]:
    """The answer to a form that the user filled in."""
    return {"action": "accept", "content": dict(content)}


def declined(action: str = "cancel") -> dict[str, Any]:
    """The answer to a form that the user did not fill in: `cancel` for one
    that was left, and `decline` for one that was refused."""
    return {"action": action}


def selected(option_id: str) -> dict[str, Any]:
    """The answer to a permission request that chooses the option OPTION_ID."""
    return {"outcome": {"outcome": "selected", "optionId": option_id}}


def cancelled() -> dict[str, Any]:
    """The answer to a permission request whose turn was cancelled."""
    return {"outcome": {"outcome": "cancelled"}}


# -- the methods that Rig calls -----------------------------------------------------------


async def initialize(
    peer: Peer, *, version: str, capabilities: Mapping[str, Any] | None = None
) -> Initialized:
    """Say what the client is, and learn what the agent is.  VERSION is
    Rig's own.  The name is `rig`, which is the truth (doc/ACP.md 4, R5)."""
    params = {
        "protocolVersion": PROTOCOL_VERSION,
        "clientCapabilities": client_capabilities() if capabilities is None else dict(capabilities),
        "clientInfo": {"name": "rig", "title": "Rig", "version": version},
    }
    return initialized(await peer.request("initialize", params))


async def authenticate(peer: Peer, method_id: str) -> None:
    """Have the agent sign the user in, by a method of the kind `agent`."""
    await peer.request("authenticate", {"methodId": method_id})


async def logout(peer: Peer) -> None:
    """Have the agent sign the user out.  Only an agent that advertises
    `auth.logout` has this."""
    await peer.request("logout", {})


async def get_quota(peer: Peer) -> Quota:
    """Ask the agent for the plan's limits.  Only an agent that advertises
    `quota` has this."""
    return quota(await peer.request("quota/status", {}))


async def get_auth_status(peer: Peer) -> AuthStatus:
    """Ask the agent whether it is signed in, and how.  Only an agent that
    advertises `auth.status` has this."""
    return auth_status(await peer.request("auth/status", {}))


def _setup(cwd: str, mcp_servers: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    return {"cwd": cwd, "mcpServers": [dict(server) for server in mcp_servers]}


async def new_session(
    peer: Peer, cwd: str, *, mcp_servers: Sequence[Mapping[str, Any]] = ()
) -> Opened:
    """Start a conversation in the directory CWD, which is absolute.  An
    agent that wants a login fails this with the error `AUTH_REQUIRED`."""
    return opened(await peer.request("session/new", _setup(cwd, mcp_servers)))


async def load_session(
    peer: Peer, session_id: str, cwd: str, *, mcp_servers: Sequence[Mapping[str, Any]] = ()
) -> Opened:
    """Continue a conversation, and have the agent send all of it again as updates."""
    params = {"sessionId": session_id, **_setup(cwd, mcp_servers)}
    return opened(await peer.request("session/load", params), session_id)


async def resume_session(
    peer: Peer, session_id: str, cwd: str, *, mcp_servers: Sequence[Mapping[str, Any]] = ()
) -> Opened:
    """Continue a conversation without having it sent again."""
    params = {"sessionId": session_id, **_setup(cwd, mcp_servers)}
    return opened(await peer.request("session/resume", params), session_id)


async def list_sessions(
    peer: Peer, *, cwd: str | None = None, cursor: str | None = None
) -> SessionList:
    """The conversations that can be continued: those of CWD, or all of them."""
    params: dict[str, Any] = {}
    if cwd is not None:
        params["cwd"] = cwd
    if cursor is not None:
        params["cursor"] = cursor
    return session_list(await peer.request("session/list", params))


async def close_session(peer: Peer, session_id: str) -> None:
    await peer.request("session/close", {"sessionId": session_id})


async def prompt(peer: Peer, session_id: str, blocks: Sequence[Mapping[str, Any]]) -> PromptResult:
    """Send a prompt and wait for the turn to end.  The agent's answer
    arrives as `session/update` notifications while this waits."""
    params = {"sessionId": session_id, "prompt": [dict(block) for block in blocks]}
    found = _table(await peer.request("session/prompt", params))
    return PromptResult(_text(found, "stopReason", "end_turn"), _table(found.get("_meta")))


# What `_session/steering` answers: the running turn took the prompt, the
# agent started a turn of its own for it, or there is no turn to take it and
# the client is to send it with `session/prompt`.
INJECTED, STARTED_NEW_TURN, PROMPT_REQUIRED = "injected", "startedNewTurn", "promptRequired"


async def steer(peer: Peer, session_id: str, blocks: Sequence[Mapping[str, Any]]) -> str:
    """Send a prompt into the turn that runs, and give what the agent did
    with it.  Only an agent whose answer to `initialize` offers steering
    has this.  With no turn running, the agent is asked to give the prompt
    back (`promptRequired`) and not to start a turn itself, so that every
    turn is one that Rig started (doc/ACP.md 9.3)."""
    params = {
        "sessionId": session_id,
        "prompt": [dict(block) for block in blocks],
        "_meta": {"steering": {"idleBehavior": PROMPT_REQUIRED}},
    }
    found = _table(await peer.request("_session/steering", params))
    return _text(found, "outcome")


def cancel(peer: Peer, session_id: str) -> None:
    """Ask the agent to stop the turn.  The prompt then ends with the stop
    reason `cancelled`."""
    peer.notify("session/cancel", {"sessionId": session_id})


async def set_mode(peer: Peer, session_id: str, mode_id: str) -> None:
    await peer.request("session/set_mode", {"sessionId": session_id, "modeId": mode_id})


async def set_config_option(
    peer: Peer, session_id: str, config_id: str, value: str | bool
) -> tuple[ConfigOption, ...]:
    """Set one option, and give all the options as they are afterwards."""
    params: dict[str, Any] = {"sessionId": session_id, "configId": config_id, "value": value}
    if isinstance(value, bool):
        params["type"] = "boolean"
    found = _table(await peer.request("session/set_config_option", params))
    return config_options(found.get("configOptions"))
