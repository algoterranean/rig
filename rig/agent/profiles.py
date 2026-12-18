"""Which agents there are, and how each is started (doc/ACP.md 7.1).

A profile is data: it starts nothing.  `rig.agent.find` looks for its
programs and makes its environment.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, cast

from rig.stability import provisional

# In a value of `env`, this is replaced by the path of the program of `needs`.
NEEDS = "{needs}"

BUSY = ("queue", "send", "steer")
# The vendors whose hooks Rig knows (`rig.agent.hooks.VENDORS`).
HOOKS = ("claude", "codex", "antigravity")


class ProfileError(ValueError):
    """An entry of the option `agents` cannot be made into a profile."""


@provisional("0.1")
@dataclass(frozen=True)
class Profile:
    """An agent that can be started: not a running one."""

    name: str
    # What the interface calls it.  It is plain text and never "Claude Code":
    # Anthropic does not allow that in the name of another product's feature.
    title: str
    # The program that speaks ACP, and its arguments.
    command: tuple[str, ...]
    # The vendor's own program that the adapter runs, and the oldest version
    # of it that will do.  Empty if there is none or if no version is known.
    needs: str = ""
    needs_version: str = ""
    # How it is installed, as text to show.  Rig does not run it (decision A7).
    # `install` is for the program of `command`, and `needs_install` for the
    # program of `needs` where that is another program.
    install: str = ""
    needs_install: str = ""
    # Variables that the program is given.  `{needs}` in a value is the path
    # of the copy of `needs` that was found, which the adapter is pointed at:
    # the user's own, or else the one that Rig.app brings (R1).
    env: Mapping[str, str] = field(default_factory=dict[str, str])
    # Variables that hold an API key.  They are removed, so that a session
    # is billed to the subscription (decision A8), unless `keep` names them.
    remove: tuple[str, ...] = ()
    keep: tuple[str, ...] = ()
    # The vendor's command that signs in, to run in a terminal.
    sign_in: tuple[str, ...] = ()
    # The vendor's command that signs out, as text to show where the agent
    # cannot be told to sign out.  Rig does not run it.
    sign_out: tuple[str, ...] = ()
    # The agent's ways to sign in that are billed per token and not to a
    # plan, by their identifiers.  They are listed last, and marked.
    per_token: tuple[str, ...] = ()
    # Variables that select a cloud provider, each with the provider's name.
    # They are left alone, because an organisation sets one on purpose, and
    # a session that has one says how it is billed.
    providers: Mapping[str, str] = field(default_factory=dict[str, str])
    # The modes in which the agent asks no permission.  Rig never selects one.
    unguarded: tuple[str, ...] = ()
    # What a prompt does while a turn is running: `queue`, `send`, or
    # `steer`, which steers the turn where the agent offers it and queues
    # the prompt where it does not (doc/ACP.md 9.3).
    busy: str = "queue"
    # The agent's commands that clear its context, by name and without the
    # slash.  A prompt that is one of them clears the conversation too.
    clears: tuple[str, ...] = ()
    # Whose hooks the program of `needs` has, when it runs in the terminal
    # panel (section 15): one of `HOOKS`, or empty if it reports nothing.
    hooks: str = ""


BUILTIN: dict[str, Profile] = {
    profile.name: profile
    for profile in (
        Profile(
            name="claude",
            title="Claude",
            command=("claude-agent-acp",),
            needs="claude",
            needs_version="2.1.328",
            install="npm install -g @agentclientprotocol/claude-agent-acp",
            needs_install="curl -fsSL https://claude.ai/install.sh | bash",
            env={"CLAUDE_CODE_EXECUTABLE": NEEDS, "CLAUDE_AGENT_ACP_PROTOCOL": "v1"},
            remove=("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
            sign_in=("claude", "auth", "login"),
            sign_out=("claude", "auth", "logout"),
            per_token=("console-login",),
            providers={
                "CLAUDE_CODE_USE_BEDROCK": "Bedrock",
                "CLAUDE_CODE_USE_VERTEX": "Vertex AI",
                "CLAUDE_CODE_USE_FOUNDRY": "Foundry",
            },
            unguarded=("bypassPermissions",),
            busy="steer",
            clears=("clear",),
            hooks="claude",
        ),
        Profile(
            name="codex",
            title="Codex",
            command=("codex-acp",),
            needs="codex",
            install="npm install -g @agentclientprotocol/codex-acp",
            needs_install="npm install -g @openai/codex",
            env={"CODEX_PATH": NEEDS},
            remove=("OPENAI_API_KEY", "CODEX_API_KEY"),
            sign_in=("codex", "login"),
            sign_out=("codex", "logout"),
            per_token=("api-key",),
            unguarded=("agent-full-access",),
            busy="steer",
            hooks="codex",
        ),
        Profile(
            name="antigravity",
            title="Antigravity",
            command=("agy", "acp"),
            needs="agy",
            install="curl -fsSL https://antigravity.google/cli/install.sh | bash",
            remove=("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_AI_API_KEY"),
            sign_in=("agy", "acp", "--login"),
            # `agy` has no command that signs out (1.5.24).
            per_token=("gemini-api-key",),
            providers={
                "GOOGLE_GENAI_USE_VERTEXAI": "Vertex AI",
                "GOOGLE_GENAI_USE_ENTERPRISE": "Gemini Enterprise",
            },
            busy="send",
            hooks="antigravity",
        ),
    )
}

_TEXTS = ("title", "needs", "needs_version", "install", "needs_install")
_LISTS = (
    "command",
    "remove",
    "keep",
    "sign_in",
    "sign_out",
    "per_token",
    "unguarded",
    "clears",
)
_TABLES = ("env", "providers")
FIELDS = (*_TEXTS, *_LISTS, *_TABLES, "busy", "hooks")


def from_option(name: str, entry: Any, base: Profile | None = None) -> Profile:
    """The profile NAME that ENTRY makes, which is one entry of the option
    `agents`: a table with the fields of a profile.  With BASE, which is the
    built-in profile of that name, ENTRY changes the fields that it gives and
    leaves the others.  Raises `ProfileError` with a sentence for the user."""
    if not isinstance(entry, Mapping):
        raise ProfileError(f"agents.{name} must be a table")
    entry = cast("Mapping[Any, Any]", entry)
    unknown = sorted(str(key) for key in entry if key not in FIELDS)
    if unknown:
        raise ProfileError(
            f"agents.{name} has no field {unknown[0]}: the fields are {', '.join(FIELDS)}"
        )
    changes: dict[str, Any] = {}
    for key in _TEXTS:
        if key in entry:
            if not isinstance(entry[key], str):
                raise ProfileError(f"agents.{name}.{key} must be a string")
            changes[key] = entry[key]
    for key in _LISTS:
        if key in entry:
            value = entry[key]
            if not isinstance(value, (list, tuple)):
                raise ProfileError(f"agents.{name}.{key} must be a list of strings")
            items = cast("Sequence[Any]", value)
            if not all(isinstance(item, str) for item in items):
                raise ProfileError(f"agents.{name}.{key} must be a list of strings")
            changes[key] = tuple(items)
    for key in _TABLES:
        if key in entry:
            if not isinstance(entry[key], Mapping):
                raise ProfileError(f"agents.{name}.{key} must be a table of strings")
            pairs = cast("Mapping[Any, Any]", entry[key])
            if not all(isinstance(k, str) and isinstance(v, str) for k, v in pairs.items()):
                raise ProfileError(f"agents.{name}.{key} must be a table of strings")
            changes[key] = dict(pairs)
    if "busy" in entry:
        if entry["busy"] not in BUSY:
            raise ProfileError(f"agents.{name}.busy must be one of {', '.join(BUSY)}")
        changes["busy"] = entry["busy"]
    if "hooks" in entry:
        if entry["hooks"] not in ("", *HOOKS):
            raise ProfileError(f"agents.{name}.hooks must be one of {', '.join(HOOKS)}, or empty")
        changes["hooks"] = entry["hooks"]
    if base is not None:
        made = replace(base, **changes)
    elif "command" not in changes:
        raise ProfileError(f"agents.{name} must have a command, because it is not a built-in agent")
    else:
        changes.setdefault("title", name)
        made = Profile(name=name, **changes)
    if not made.command or not made.command[0]:
        raise ProfileError(f"agents.{name}.command must name a program")
    return made


def table(agents: Any = None) -> tuple[dict[str, Profile], list[str]]:
    """The profiles by name: the built-in ones, with the option AGENTS over
    them.  The second value is a sentence for each entry that is not right,
    and such an entry changes nothing."""
    found = dict(BUILTIN)
    problems: list[str] = []
    if agents is None:
        return found, problems
    if not isinstance(agents, Mapping):
        return found, ["agents must be a table from a name to a table"]
    for name, entry in cast("Mapping[Any, Any]", agents).items():
        try:
            found[str(name)] = from_option(str(name), entry, BUILTIN.get(str(name)))
        except ProfileError as exc:
            problems.append(str(exc))
    return found, problems
