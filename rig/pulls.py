"""The open pull requests of a project's repository on GitHub, for the pane
below the git panel (WORKSPACE 5.5.2).

GitHub is read with the `gh` program and the user's own sign-in, in a task:
the engine never waits for the network.  The list is read when the pane is
first shown for a project, when the user asks, after a push, and at the
moments the file tree is read again if the last read is a minute old.
Nothing is read for a project whose pane is not on show (INTERFACE L3).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
from typing import TYPE_CHECKING, Any, cast

from rig import git, proc
from rig.hooks import ui_attached
from rig.workspace import workspace_changed

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.window import Frame
    from rig.workspace import Workspace

LIMIT = 100  # pull requests listed at most
TIMEOUT = 30.0  # seconds that gh is given
STALE = 60.0  # seconds after which a read may be done again unasked
FIELDS = "number,title,isDraft,url,headRefName,isCrossRepository"

# The words of the pane, made here and not in a frontend (INTERFACE W1).
ASKING = "Asking GitHub"
NONE = "No open pull requests"
MISSING = "Install gh, GitHub's command line tool, to list pull requests"
SIGNED_OUT = "Sign in with gh auth login in a terminal, then refresh"
FAILED = "GitHub did not answer:"

# Where gh is when the engine's PATH is not the user's shell's: an app
# started from the Finder has only the system's directories.
_PLACES = ("/opt/homebrew/bin", "/usr/local/bin")

# gh never asks, never colours, and never says that it could be newer.
_ENV = {
    "GH_PROMPT_DISABLED": "1",
    "GH_NO_UPDATE_NOTIFIER": "1",
    "GH_SPINNER_DISABLED": "1",
    "NO_COLOR": "1",
    "CLICOLOR": "0",
}

# A remote on github.com, in each form that git takes: `git@github.com:o/r.git`,
# `ssh://git@github.com/o/r`, `https://github.com/o/r.git`.
_GITHUB = re.compile(
    r"^(?:[a-z][a-z0-9+.-]*://)?(?:[^@/\s]+@)?github\.com(?::\d+)?[:/]"
    r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$",
    re.IGNORECASE,
)


def github_repository(url: str) -> str | None:
    """`owner/name` of the repository that URL, a remote's URL, is on GitHub;
    None if it is not on GitHub."""
    found = _GITHUB.match(url.strip())
    if found is None or found.group(2) in (".", ".."):
        return None
    return f"{found.group(1)}/{found.group(2)}"


def choose(remotes: str) -> str | None:
    """The repository on GitHub that the remotes, as `git remote -v` writes
    them, stand for: `origin`'s if it is on GitHub, and otherwise the first
    by name that is.  None when no remote is on GitHub."""
    found: dict[str, str] = {}
    for line in remotes.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] not in found:
            repository = github_repository(parts[1])
            if repository is not None:
                found[parts[0]] = repository
    if "origin" in found:
        return found["origin"]
    return found[min(found)] if found else None


def parse(text: str) -> list[dict[str, Any]]:
    """The pull requests in what `gh pr list --json FIELDS` wrote, each
    `{"number", "title", "draft", "url", "branch"}`, where the branch is None
    for one from a fork."""
    pulls: list[dict[str, Any]] = []
    data: Any = json.loads(text or "[]")
    items: list[Any] = cast(list[Any], data) if isinstance(data, list) else []
    for given in items:
        if not isinstance(given, dict):
            continue
        item = cast(dict[str, Any], given)
        number: Any = item.get("number")
        url: Any = item.get("url")
        if not isinstance(number, int) or not isinstance(url, str):
            continue
        if not url.startswith("https://github.com/"):
            continue  # never anything else to open in a browser
        branch: Any = item.get("headRefName")
        fork = bool(item.get("isCrossRepository"))
        pulls.append(
            {
                "number": number,
                "title": str(item.get("title") or ""),
                "draft": bool(item.get("isDraft")),
                "url": url,
                "branch": None if fork or not isinstance(branch, str) else branch,
            }
        )
    return pulls[:LIMIT]


def failure(done: proc.Completed) -> str:
    """What the pane says when gh did not list the pull requests."""
    said = done.stderr.strip()
    if done.returncode == 4 or "gh auth login" in said:
        return SIGNED_OUT
    last = said.rsplit("\n", 1)[-1].strip() if said else f"gh exited with status {done.returncode}"
    return f"{FAILED} {last}"


def find_gh() -> str | None:
    """Where the program gh is, or None."""
    found = shutil.which("gh")
    if found is not None:
        return found
    for place in _PLACES:
        candidate = os.path.join(place, "gh")
        if os.access(candidate, os.X_OK):
            return candidate
    return None


def shown(frame: Frame) -> bool:
    """Whether FRAME has the pane of pull requests open: a frontend that
    draws the workbench, the details sidebar shown, the pane not folded."""
    if not frame.draws_workbench:
        return False
    if not frame.regions.get("details", {}).get("shown"):
        return False
    return not frame.workspace.pulls_folded


def schedule(editor: Editor, *, now: bool = False) -> None:
    """See that the pull requests of each project whose pane is on show are
    read, if they never were or the last read is STALE; with NOW, whatever
    the age of the last read."""
    frames = [frame for frame in editor.frames.values() if shown(frame)]
    started = time.monotonic()
    for workspace in {frame.workspace.id: frame.workspace for frame in frames}.values():
        if workspace.root is None:
            editor.pulls_states[workspace.id] = None
            continue
        asked = editor.pulls_asked.get(workspace.id)
        if not now and asked is not None and started - asked[1] < STALE:
            continue
        token = (asked[0] + 1) if asked is not None else 1
        editor.pulls_asked[workspace.id] = (token, started)
        task = _read(editor, workspace, token)
        editor.start_task(task, name="git pull requests", frame=frames[0])


def describe(editor: Editor, workspace: Workspace) -> dict[str, Any] | None:
    """The `pulls` event's argument for WORKSPACE (WORKSPACE 6): None when the
    pane is not shown, because there is no remote on GitHub."""
    state = editor.pulls_states.get(workspace.id)
    if state is None:
        return None
    repository = editor.git_states.get(workspace.id) or {}
    branch = repository.get("branch")
    return {
        "repository": state["repository"],
        "pulls": [
            {
                "number": pull["number"],
                "title": pull["title"],
                "draft": pull["draft"],
                "url": pull["url"],
                "current": branch is not None and pull["branch"] == branch,
            }
            for pull in state["pulls"]
        ],
        "message": state["message"],
    }


async def _read(editor: Editor, workspace: Workspace, token: int) -> None:
    root = workspace.root
    if root is None:
        return

    def stale() -> bool:
        # Asked again since: that answer is the one to show, not this.
        asked = editor.pulls_asked.get(workspace.id)
        return asked is None or asked[0] != token

    def put(state: dict[str, Any] | None) -> None:
        if editor.pulls_states.get(workspace.id, 0) != state:
            editor.pulls_states[workspace.id] = state
            editor.update_frames()

    try:
        remotes = await git.git(root, "remote", "-v")
    except OSError, proc.ProcessError:
        remotes = None
    if stale():
        return
    repository = choose(remotes.stdout) if remotes is not None and remotes.returncode == 0 else None
    if repository is None:
        put(None)
        return
    before = editor.pulls_states.get(workspace.id)
    if before is None or before["repository"] != repository:
        put({"repository": repository, "pulls": [], "message": ASKING})
    program = find_gh()
    pulls: list[dict[str, Any]] = []
    message: str | None = MISSING
    if program is not None:
        argv = [program, "pr", "list", "--repo", repository, "--state", "open"]
        argv += ["--limit", str(LIMIT), "--json", FIELDS]
        try:
            done = await proc.run(argv, cwd=root, env=_ENV, timeout=TIMEOUT)
        except proc.ProcessError as error:
            done, message = None, f"{FAILED} {error}"
        except OSError:
            done, message = None, MISSING
        if done is not None:
            if done.returncode != 0:
                message = failure(done)
            else:
                try:
                    pulls = parse(done.stdout)
                    message = None if pulls else NONE
                except ValueError:
                    message = f"{FAILED} what gh wrote was not JSON"
    if stale():
        return
    put({"repository": repository, "pulls": pulls, "message": message})


def _shown(frame: Any) -> None:
    schedule(frame.editor)


workspace_changed.add(_shown)
ui_attached.add(_shown)
