"""The ways to sign in to an agent, and what is said of how a session is
billed (doc/ACP.md 8).

A person signs in with the vendor's own program, and that program keeps the
login.  Nothing here reads a login, stores one or passes one on, and nothing
here opens a file or a keychain entry that holds one (rule R2).  These are
pure functions: `rig/std/agent.py` runs what they describe.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from rig.agent import acp
from rig.agent.find import Launch
from rig.agent.profiles import Profile

# The identifier of the way that runs the profile's `sign_in` command.
COMMAND = "command"

PER_TOKEN = "billed per token"

# A method that no profile names is taken to read an API key when its
# identifier or its name says so.
_KEY = re.compile(r"api[-_ ]?key", re.IGNORECASE)


@dataclass(frozen=True)
class Way:
    """One way to sign in.  With the kind `terminal`, `argv` is run in a
    terminal with `env` set.  With the kind `agent`, the agent is told
    `authenticate` with `ident`."""

    ident: str
    name: str
    kind: str
    argv: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict[str, str])
    description: str | None = None
    # Whether what it signs in to is billed per token and not to a plan.
    per_token: bool = False

    @property
    def note(self) -> str:
        """Where it happens, and how it is billed if that is by the token."""
        where = "in a terminal" if self.kind == "terminal" else "by the agent"
        return f"{where}, {PER_TOKEN}" if self.per_token else where

    @property
    def line(self) -> str:
        return f"{self.name} ({self.note})"


def reads_a_key(profile: Profile, method: acp.AuthMethod) -> bool:
    """Whether METHOD is billed per token: the profile says so, or the
    method's own identifier or name does."""
    if method.id in profile.per_token:
        return True
    return bool(_KEY.search(method.id) or _KEY.search(method.name))


def _command(profile: Profile, launch: Launch) -> tuple[str, ...]:
    """The profile's `sign_in` command, with its program as a path where
    the launch found that program."""
    argv = profile.sign_in
    if argv[0] == profile.needs and launch.needs is not None:
        return (launch.needs, *argv[1:])
    if argv[0] == profile.command[0]:
        return (launch.argv[0], *argv[1:])
    return argv


def ways(profile: Profile, methods: Sequence[acp.AuthMethod], launch: Launch) -> list[Way]:
    """The ways to sign in to PROFILE's agent, in the order in which they
    are offered: the agent's own ways that a terminal runs, its ways that
    the agent itself does, the profile's `sign_in` command, and last the
    ways that are billed per token."""
    plan: list[Way] = []
    keyed: list[Way] = []
    kinds = ("terminal", "agent")
    for method in sorted(
        (m for m in methods if m.kind in kinds), key=lambda m: m.kind != "terminal"
    ):
        way = Way(
            ident=method.id,
            name=method.name,
            kind=method.kind,
            # The agent's own program, with the method's arguments added.
            argv=(*launch.argv, *method.args) if method.kind == "terminal" else (),
            env=dict(method.env),
            description=method.description,
            per_token=reads_a_key(profile, method),
        )
        (keyed if way.per_token else plan).append(way)
    if profile.sign_in and not launch.missing:
        plan.append(
            Way(COMMAND, shlex.join(profile.sign_in), "terminal", _command(profile, launch))
        )
    return plan + keyed


def signed_out(title: str, offered: Sequence[Way]) -> str:
    """What a conversation says when its agent wants a login."""
    if not offered:
        return (
            f"Not signed in to {title}. Sign in with its own program, "
            "and then start a new conversation."
        )
    rows = [f"Not signed in to {title}. agent.login signs in, by one of:"]
    rows += [f"  {way.line}" for way in offered]
    return "\n".join(rows)


def sign_in(auth: acp.AuthStatus | None, launch: Launch | None) -> list[str]:
    """What is known of how the agent is signed in, and what bills it: the
    words of a conversation's header and of the connections panel
    (doc/WORKSPACE.md 5.6).  Never a key."""
    said: list[str] = []
    if auth is not None and auth.state == "authenticated":
        said.append(f"Signed in: {auth.label}" if auth.label else "Signed in")
    elif auth is not None and auth.state == "unauthenticated":
        said.append("Not signed in")
    if launch is not None and launch.provider:
        said.append(f"Billed through {launch.provider}")
    return said


def billing(
    title: str,
    launch: Launch | None,
    auth: acp.AuthStatus | None,
    plan: str | None = None,
    *,
    says_plan: bool = True,
) -> list[str]:
    """The lines of a conversation's header that say how the session is
    billed.  Each says something that Rig knows, and none is a guess.  The
    plan is said unless SAYS_PLAN is false: a conversation whose input cell
    has the plan ring says it there (doc/CONSISTENCY.md, stage 1)."""
    if launch is None or launch.missing:
        return []
    rows: list[str] = []
    if launch.removed:
        # A session is billed to the plan and not to a key (rule R4).
        rows.append(f"Not passed to {title}: {', '.join(launch.removed)}")
    if launch.kept:
        rows.append(f"Passed to {title}: {', '.join(launch.kept)}")
    said = sign_in(auth, launch)
    if launch.provider:
        pass  # `sign_in` said what bills the session
    elif not says_plan:
        pass
    elif plan is not None:
        said.append(plan)  # what the agent reported of the plan's limits (doc/ACP.md 30.4)
    else:
        from rig.agent import quota

        said.append(quota.NOT_REPORTED)
    if said:
        rows.append(" · ".join(said))
    return rows
