"""The Linear panel of the details sidebar (WORKSPACE 5.8): the open tickets
of the project's Linear team, grouped by state.

A project is connected to Linear when its settings name a team in
`linear_team` (W20).  The tickets are read from Linear's GraphQL API in a
thread, so that nothing waits for the network (W25), and what was read is
kept for each project.  The API key is sent to Linear in one header and
nowhere else: it is not put in a message, an error or the log (W21).
"""

from __future__ import annotations

import asyncio
import contextvars
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.timers import Timer
    from rig.window import Frame
    from rig.workspace import Workspace

ENDPOINT = "https://api.linear.app/graphql"
LIMIT = 250  # tickets read at most; the panel says when there are more
PAGE = 100  # tickets asked for in one request
TIMEOUT = 20.0  # seconds that one request may take
TICK = 60.0  # seconds between looks at whether a list is old enough to read again
KEY_VARIABLE = "LINEAR_API_KEY"  # where the key is looked for when the setting is empty
# The types of state, in the order of the work.  A completed or canceled
# ticket is not open, and is not asked for.
ORDER = ("started", "unstarted", "backlog", "triage")
CLOSED = ("completed", "canceled")

QUERY = """
query Tickets($team: TeamFilter, $issues: IssueFilter, $project: ProjectFilter,
              $hasProject: Boolean!, $first: Int, $after: String) {
  teams(filter: $team) { nodes { key name } }
  projects(filter: $project) @include(if: $hasProject) { nodes { name } }
  issues(filter: $issues, first: $first, after: $after) {
    nodes {
      identifier title url priority priorityLabel
      state { name type position }
      assignee { displayName }
    }
    pageInfo { hasNextPage endCursor }
  }
}
"""

# The words of the panel (WORKSPACE 5.8).  The engine says them (INTERFACE P1).
READING = "Reading the tickets…"
NO_KEY = "No Linear API key. Set one in your user settings."
REFUSED = "Linear refused the API key. Set another in your user settings."
NO_TICKETS = "No open tickets."
MORE = "The first {} open tickets are listed."
OPEN_SETTINGS = "Open settings"
TRY_AGAIN = "Try again"


class LinearError(Exception):
    """A read that failed.  The message is what the panel says, and never
    holds the key.  KIND is `key` (the key was refused), `team` (no such
    team or project) or `network` (anything else)."""

    def __init__(self, message: str, kind: str = "network") -> None:
        super().__init__(message)
        self.kind = kind


def post(body: dict[str, Any], key: str) -> dict[str, Any]:
    """Send one GraphQL request to Linear, and give back its answer."""
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:  # noqa: S310 - a fixed https URL
            return cast(dict[str, Any], json.loads(answer.read().decode("utf-8")))
    except urllib.error.HTTPError as error:
        try:
            said = cast(dict[str, Any], json.loads(error.read().decode("utf-8")))
        except ValueError, OSError:
            said = {}
        if error.code in (401, 403) or _refused(said):
            raise LinearError(REFUSED, "key") from None
        if said.get("errors"):
            return said  # what went wrong is in the answer: `fetch` says it
        raise LinearError(f"Linear could not be reached: HTTP {error.code}.") from None
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        reason = getattr(error, "reason", error)
        raise LinearError(f"Linear could not be reached: {_sentence(str(reason))}") from None
    except ValueError:
        raise LinearError("Linear could not be reached: its answer was not JSON.") from None


# How a request is sent.  Tests put another function here (as rig/std/links.py
# has its `opener`), so that nothing goes to the network.
transport: Callable[[dict[str, Any], str], dict[str, Any]] = post


def _sentence(text: str) -> str:
    text = text.strip() or "no reason was given"
    return text if text.endswith(".") else text + "."


def _dict(value: Any) -> dict[str, Any]:
    """VALUE if it is a JSON object, else an empty one: Linear's answer is
    not trusted to have the shape that was asked for."""
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return cast(list[Any], value) if isinstance(value, list) else []


def _refused(said: dict[str, Any]) -> bool:
    for error in _list(said.get("errors")):
        if _dict(_dict(error).get("extensions")).get("code") == "AUTHENTICATION_ERROR":
            return True
    return False


def variables(team: str, project: str, after: str | None) -> dict[str, Any]:
    """What one page of the query asks for: the team by its key or its name,
    and the Linear project by its name when one is given."""
    by_team = {"or": [{"key": {"eqIgnoreCase": team}}, {"name": {"eqIgnoreCase": team}}]}
    issues: dict[str, Any] = {"team": by_team, "state": {"type": {"nin": list(CLOSED)}}}
    if project:
        issues["project"] = {"name": {"eqIgnoreCase": project}}
    return {
        "team": by_team,
        "issues": issues,
        "project": {"name": {"eqIgnoreCase": project}, "accessibleTeams": {"some": by_team}},
        "hasProject": bool(project),
        "first": PAGE,
        "after": after,
    }


def fetch(key: str, team: str, project: str = "") -> tuple[list[dict[str, Any]], bool]:
    """The open tickets of TEAM (of PROJECT in it, if given), as Linear has
    them, and whether there were more than `LIMIT`.  It blocks: run it in a
    thread."""
    tickets: list[dict[str, Any]] = []
    after: str | None = None
    while True:
        said = transport({"query": QUERY, "variables": variables(team, project, after)}, key)
        if _refused(said):
            raise LinearError(REFUSED, "key")
        errors = _list(said.get("errors"))
        if errors:
            message = _dict(errors[0]).get("message", "")
            raise LinearError(f"Linear gave an error: {_sentence(str(message))}")
        data = _dict(said.get("data"))
        if after is None:
            if not _list(_dict(data.get("teams")).get("nodes")):
                raise LinearError(f"Linear has no team called {team}.", "team")
            if project and not _list(_dict(data.get("projects")).get("nodes")):
                raise LinearError(f"Linear has no project called {project} in {team}.", "team")
        found = _dict(data.get("issues"))
        tickets.extend(ticket(_dict(node)) for node in _list(found.get("nodes")))
        page = _dict(found.get("pageInfo"))
        if len(tickets) >= LIMIT:
            return tickets[:LIMIT], bool(page.get("hasNextPage")) or len(tickets) > LIMIT
        if not page.get("hasNextPage") or not page.get("endCursor"):
            return tickets, False
        after = str(page["endCursor"])


def ticket(node: dict[str, Any]) -> dict[str, Any]:
    """One ticket, from one node of Linear's answer."""
    state = _dict(node.get("state"))
    assignee = _dict(node.get("assignee"))
    priority = node.get("priority")
    return {
        "id": str(node.get("identifier", "")),
        "title": str(node.get("title", "")),
        "url": str(node.get("url", "")),
        "priority": priority if isinstance(priority, int) else 0,
        "priority_label": str(node.get("priorityLabel") or ""),
        "state": str(state.get("name", "")),
        "state_type": str(state.get("type", "")),
        "state_position": float(state.get("position") or 0),
        "assignee": assignee.get("displayName") if assignee else None,
    }


def _number(identifier: str) -> int:
    _, _, number = identifier.rpartition("-")
    return int(number) if number.isdigit() else 0


def group(tickets: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """TICKETS in sections, one for each state, as the panel shows them: the
    states in the order of the work, and in each the tickets by priority
    (urgent first, none last) and then by number, newest first."""
    states: dict[str, tuple[tuple[int, float, str], str, list[dict[str, Any]]]] = {}
    for one in tickets:
        name = one["state"]
        if name not in states:
            kind = one["state_type"]
            rank = ORDER.index(kind) if kind in ORDER else len(ORDER)
            states[name] = ((rank, one["state_position"], name), kind, [])
        states[name][2].append(one)
    groups: list[dict[str, Any]] = []
    for _, kind, members in sorted(states.values(), key=lambda held: held[0]):
        members.sort(key=lambda t: (t["priority"] or 5, -_number(t["id"]), t["id"]))
        groups.append(
            {
                "name": members[0]["state"],
                "type": kind,
                "tickets": [
                    {
                        k: t[k]
                        for k in ("id", "title", "priority", "priority_label", "state", "assignee")
                    }
                    for t in members
                ],
            }
        )
    return groups


# -- what is kept, and when it is read --------------------------------------------


@dataclass
class Held:
    """What was read for one project, and how."""

    config: tuple[str, str, str]  # the team, the Linear project and the key it was read with
    tickets: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    groups: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    more: bool = False
    error: LinearError | None = None
    read: bool = False  # whether a read has ended, well or not
    reading: bool = False
    when: float = 0.0  # time.monotonic() at the end of the last read
    asked: int = 0  # how many reads were started: a late answer to an old one is dropped


class Linear:
    """The Linear panels of one editor: what was read for each project."""

    def __init__(self, editor: Editor) -> None:
        self.editor = editor
        self.held: dict[int, Held] = {}
        self.timer: Timer | None = None

    def config(self, workspace: Workspace) -> tuple[str, str, str]:
        """The team, the Linear project and the key that WORKSPACE is read with."""
        team = str(setting(self.editor, workspace, "linear_team") or "").strip()
        project = str(setting(self.editor, workspace, "linear_project") or "").strip()
        return team, project, api_key(self.editor)

    def ensure(self, workspace: Workspace, *, force: bool = False) -> Held | None:
        """What is held for WORKSPACE, after a read was started if it is due:
        never read, read with other settings, older than the refresh
        interval, or FORCE.  None when the project is not connected."""
        team, project, key = config = self.config(workspace)
        if not team:
            return None
        held = self.held.get(workspace.id)
        if held is None or held.config != config:
            held = self.held[workspace.id] = Held(config)
        if not key or held.reading:
            return held
        due = not held.read or force or time.monotonic() - held.when >= refresh_seconds(self.editor)
        if due:
            self._start(workspace.id, held, team, project, key)
        return held

    def _start(self, workspace: int, held: Held, team: str, project: str, key: str) -> None:
        editor = self.editor
        if editor.loop is None:
            return
        self._arm()
        held.reading = True
        held.asked += 1
        asked = held.asked
        # The editor's own housekeeping, as the disk's looks are: not among `ed.tasks`.
        context = contextvars.copy_context()
        work = editor.aguard(
            "reading Linear's tickets", self._read(workspace, held, asked, team, project, key)
        )
        editor.keep_task(editor.loop.create_task(work, context=context))
        editor.update_frames()  # the refresh button is disabled while it reads

    async def _read(
        self, workspace: int, held: Held, asked: int, team: str, project: str, key: str
    ) -> None:
        try:
            tickets, more = await asyncio.to_thread(fetch, key, team, project)
            error = None
        except LinearError as failed:
            tickets, more, error = held.tickets, held.more, failed
        except Exception as failed:  # noqa: BLE001 - said in the panel, as any failure of a read
            tickets, more = held.tickets, held.more
            error = LinearError(f"Linear could not be reached: {_sentence(type(failed).__name__)}")
        finally:
            held.reading = False
        if self.held.get(workspace) is not held or held.asked != asked:
            return  # the settings changed while it read: this answer is not wanted
        if error is None or error.kind == "network":
            # A refused key or a missing team empties the list: it is not that project's.
            held.tickets, held.more = tickets, more
        else:
            held.tickets, held.more = [], False
        held.groups = group(held.tickets)
        held.error = error
        held.read = True
        held.when = time.monotonic()
        self.editor.update_frames()

    def _arm(self) -> None:
        if self.timer is None:
            self.timer = self.editor.timers.add("every", TICK, self.tick, __name__)

    def tick(self) -> None:
        """Read again the lists of the projects on show that are old enough."""
        for frame in list(self.editor.frames.values()):
            if frame.draws_workbench:
                self.ensure(frame.workspace)

    def ticket(self, workspace: Workspace, identifier: str) -> dict[str, Any] | None:
        """The ticket IDENTIFIER of WORKSPACE's list, as it was last read."""
        held = self.held.get(workspace.id)
        for one in held.tickets if held is not None else ():
            if one["id"].casefold() == identifier.casefold():
                return one
        return None


def of(editor: Editor) -> Linear:
    """The editor's Linear panels, made the first time that they are asked for."""
    found = getattr(editor, "linear", None)
    if not isinstance(found, Linear):
        found = Linear(editor)
        editor.linear = found
    return found


def setting(editor: Editor, workspace: Workspace, name: str) -> Any:
    """The value of the option NAME for WORKSPACE: what the project's own
    settings file says, or else the global value."""
    root = workspace.root
    if root is not None:
        values = editor.projects.general(root)
        if name in values:
            return values[name]
    return getattr(editor.options, name)


def api_key(editor: Editor) -> str:
    """The user's API key: the setting, or else the environment's variable."""
    key = str(getattr(editor.options, "linear_api_key", "") or "").strip()
    return key or os.environ.get(KEY_VARIABLE, "").strip()


def refresh_seconds(editor: Editor) -> float:
    try:
        return max(1.0, float(editor.options.linear_refresh_minutes)) * 60.0
    except AttributeError, TypeError, ValueError:
        return 300.0


def describe(frame: Frame) -> dict[str, Any] | None:
    """What the frame's Linear panel shows, for the event `linear`; None when
    its project names no team, and the panel is not shown (WORKSPACE 5.8)."""
    workspace = frame.workspace
    panels = of(frame.editor)
    held = panels.ensure(workspace)
    if held is None:
        return None
    team, _project, key = held.config
    hint: str | None = None
    action: dict[str, Any] | None = None
    groups = held.groups
    if not key:
        hint = NO_KEY
        action = {"label": OPEN_SETTINGS, "command": "settings.open", "args": ["linear_api_key"]}
        groups = []
    elif held.error is not None:
        hint = str(held.error)
        if held.error.kind == "key":
            action = {
                "label": OPEN_SETTINGS,
                "command": "settings.open",
                "args": ["linear_api_key"],
            }
        elif held.error.kind == "team":
            action = {"label": OPEN_SETTINGS, "command": "settings.open", "args": ["linear_team"]}
        else:
            action = {"label": TRY_AGAIN, "command": "linear.refresh", "args": []}
    elif not held.read:
        hint = READING
    elif not held.tickets:
        hint = NO_TICKETS
    elif held.more:
        hint = MORE.format(LIMIT)
    return {
        "team": team,
        "reading": held.reading,
        "hint": hint,
        "action": action,
        "groups": groups,
        "more": held.more,
    }
