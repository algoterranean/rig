"""The workbench (WORKSPACE.md section 5): what a frontend that draws the
frame around the main area is told, beyond the views themselves.

The frontend draws the regions as its own widgets.  What they show comes from
here: which regions are open and how wide, the list of projects, and the
items of the status bar.  Sent only to a frontend that claimed the capability
`workbench` when it attached.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from rig import conflict, vcs
from rig.agent import status as agent_status
from rig.debug import status as debug_status
from rig.options import Option
from rig.window import tab_title

if TYPE_CHECKING:
    from rig.editor import Editor
    from rig.text.buffer import Buffer
    from rig.window import Frame

# Every region that can be shown and hidden, and the width in ems of those
# that have one.  The names are those of CLAUDE.md.
REGIONS = ("meta", "project", "details", "options", "status")
WIDTHS = {"project": 11.0, "details": 17.0, "options": 17.0}
HIDDEN_AT_FIRST = ("options",)  # the outline: asked for when it is wanted (WORKSPACE 5.6)
MIN_WIDTH, MAX_WIDTH = 6.0, 60.0

Option(
    "workbench",
    bool,
    True,
    "Whether a new window shows the meta bar, the sidebars and the status bar. "
    "Each can be shown and hidden in a window afterwards.",
    group="Workbench",
)
Option(
    "tabs",
    bool,
    True,
    "Whether each window has a strip of tabs above it, one for each buffer "
    "that has been shown in it.",
    group="Workbench",
)


Option(
    "modeline",
    bool,
    False,
    "Whether each window has a modeline along its bottom edge, in a frontend "
    "that has a status bar.  (A frontend without one always shows it.)",
    group="Workbench",
)


def default_regions(editor: Editor) -> dict[str, dict[str, Any]]:
    on = bool(editor.options.get("workbench", True))
    regions: dict[str, dict[str, Any]] = {}
    for name in REGIONS:
        region: dict[str, Any] = {"shown": on and name not in HIDDEN_AT_FIRST}
        if name in WIDTHS:
            region["width"] = WIDTHS[name]
        regions[name] = region
    # The outline is folded under its heading, in the options sidebar (WORKSPACE 5.6).
    regions["options"]["outline_folded"] = False
    return regions


def describe_regions(frame: Frame) -> dict[str, dict[str, Any]]:
    described = {name: dict(region) for name, region in frame.regions.items()}
    # The bottom panel is a panel like any other (ENGINE 8.5); it is here so
    # that the frontend's toggle for it can show whether it is open.
    bottom = frame.panels.get("bottom")
    described["bottom"] = {"shown": bottom is not None and bottom.visible and bool(bottom.tabs)}
    return described


# A buffer with one of these locals is listed whatever it holds: a
# conversation, a terminal, and one that names itself for its tab.
_ALWAYS_LISTED = ("agent_session", "terminal", "tab_title")


def _empty_and_internal(buffer: Buffer) -> bool:
    """Whether BUFFER is one of the editor's own, such as `*scratch*` and
    `*messages*`, and holds nothing: it is not listed in the project sidebar
    until it does (doc/CONSISTENCY.md stage 3, Q3).  The rows are worked
    out again at each sync, so one that fills or empties comes or goes."""
    name = buffer.name
    return (
        len(name) > 1
        and name.startswith("*")
        and name.endswith("*")
        and buffer.file is None
        and len(buffer) == 0
        and not any(key in buffer.locals for key in _ALWAYS_LISTED)
    )


def describe_workspaces(frame: Frame) -> list[dict[str, Any]]:
    from rig import filetree

    editor = frame.editor
    workspaces = editor.workspaces
    unsaved: dict[int, int] = {}
    for buffer in editor.buffers:
        if buffer.modified:
            owner = workspaces.of(buffer)
            if owner is not None:
                unsaved[owner.id] = unsaved.get(owner.id, 0) + 1
    # How many of each project's sessions with agents wait for the user
    # (doc/SUPERVISION.md 8).
    waiting = agent_status.waiting(editor)
    showing = frame.window.buffer
    described: list[dict[str, Any]] = []
    for workspace in workspaces:
        # Its buffers, in the order its windows have them as tabs (WORKSPACE 7):
        # the rows under it in the project sidebar.  The editor's own buffers
        # (scratch, messages, help) are under the default project.
        rows: list[dict[str, Any]] = []
        for buffer in workspaces.listed(workspace):
            if buffer is not showing and _empty_and_internal(buffer):
                continue
            row: dict[str, Any] = {
                "name": buffer.name,
                # What its tab says, which the row shows (doc/CONSISTENCY.md stage 3).
                "title": tab_title(buffer),
                "modified": bool(buffer.modified),
                "active": buffer is showing and (workspace is frame.workspace or workspace.meta),
            }
            if "agent_session" in buffer.locals:
                row["kind"] = "agent"  # a conversation, which the sidebar colours
            if buffer.file is not None:
                row["path"] = str(buffer.file)
                state = filetree.state_of(editor, buffer)
                if state is not None:
                    row["git"] = state
            rows.append(row)
        described.append(
            {
                "id": workspace.id,
                "name": workspace.name,
                "root": str(workspace.root) if workspace.root is not None else None,
                "meta": workspace.meta,
                "current": workspace is frame.workspace,
                "unsaved": unsaved.get(workspace.id, 0),
                "waiting": waiting.get(workspace.id, 0),
                "folders": sorted(workspace.folders),
                "git_folded": sorted(workspace.git_folded),
                "pulls_folded": workspace.pulls_folded,
                "details_split": list(workspace.details_split),
                "buffers": rows,
            }
        )
    return described


# Tasks that are the editor's own business.
_QUIET = (
    "timer ",
    "background tasks of agents",
    "clipboard",
    "exit of ",
    "git status",
    "git pull requests",
    "language server ",
    "kernel ",
    "debug adapter ",
    "debuggee ",
    # A session with an agent lasts as long as its conversation (doc/ACP.md 9.2).
    "agent ",
)
_NEWLINES = {"\n": "LF", "\r\n": "CRLF", "\r": "CR"}
LEFT_ITEMS = 5  # the most items at the left of the status bar
TREE_TOGGLE = "syntax.toggle_tree_sitter"


def _item(text: str, command: str | None = None, title: str = "") -> dict[str, Any]:
    item: dict[str, Any] = {"text": text}
    if command:
        item["command"] = command
    if title:
        item["title"] = title
    return item


def _tree_item(buffer: Any) -> dict[str, Any] | None:
    """The tree-sitter item, for a buffer of source code: whether it is read
    from a parse tree, and a click to change that.  A frontend that draws
    pictures draws `icon` in place of the text, in colour if `on`."""
    from rig.modes import ProgMode

    mode = buffer.mode
    # A mode for source code; or one for a document that names a grammar,
    # where there is as much to turn on and off.
    if not isinstance(mode, ProgMode) and not getattr(mode, "grammar", None):
        return None
    state, detail = buffer.syntax.tree_state()
    if state == "on":
        item = _item("TS", TREE_TOGGLE, "Tree-sitter: on. Click to use the mode's syntax table")
    elif state == "off":
        item = _item("TS", TREE_TOGGLE, f"Tree-sitter: off ({detail}). Click to turn it on")
    else:  # nothing to turn on: it is not a button
        item = _item("TS", title=f"Tree-sitter: not available ({detail})")
    item["icon"] = "tree-sitter"
    item["on"] = state == "on"
    return item


def described_view(frame: Frame) -> Any:
    """The view the right-hand end of the status bar is about: the one with
    the keyboard, be it a window or a panel's tab; or, while a prompt has the
    keyboard, the window that last had it."""
    focus = frame.focus
    return frame.window if focus.id in frame.minibuffers else focus


def describe_context(frame: Frame) -> dict[str, Any] | None:
    """What the context panel of the options sidebar shows (doc/ACP.md
    30.5): what the buffer of the window that the status bar describes
    gives through its local `context_info`, which a conversation has.  None
    while the options sidebar is hidden, and for any other buffer."""
    if not frame.draws_workbench or not frame.regions.get("options", {}).get("shown"):
        return None
    give: Any = described_view(frame).buffer.locals.get("context_info")
    found: Any = give() if callable(give) else None
    return cast("dict[str, Any]", found) if isinstance(found, dict) else None


def describe_background(frame: Frame) -> dict[str, Any] | None:
    """What the panel of background tasks shows (doc/ACP.md 32.4): None
    while the options sidebar is hidden, and while no session is alive and
    no task is followed."""
    if not frame.draws_workbench or not frame.regions.get("options", {}).get("shown"):
        return None
    sampler: Any = frame.editor.kept.get("agent background tasks")
    return sampler.describe(frame.workspace) if sampler is not None else None


def describe_connections(frame: Frame) -> dict[str, Any] | None:
    """What the connections panel of the options sidebar shows
    (doc/WORKSPACE.md 5.6): the sign-ins and MCP servers of the agents of
    the current project.  None while the options sidebar is hidden."""
    if not frame.draws_workbench or not frame.regions.get("options", {}).get("shown"):
        return None
    from rig.agent import connections

    return connections.of_project(frame.editor, frame.workspace)


def give_up_questions(frame: Frame) -> None:
    """The user has turned to something else with the mouse: a question that
    was being asked is given up.  A prompt left open with the keyboard
    elsewhere could not be answered or dismissed by typing.  That goes for a
    box in a named place (the search, the kill ring's chooser) as much as for
    one in the prompt area, and for whichever has the keyboard now."""
    for minibuffer in list(frame.minibuffers.values()):
        if minibuffer.host[0] in ("prompt", "place") or minibuffer.view is frame.focus:
            minibuffer.close()


async def run_status_item(frame: Frame, side: str, index: int) -> None:
    """A status item was clicked: run its command in the view the bar describes.

    The frontend says which item, not which command: what it may run is
    what the engine put there."""
    sent = frame.sent_workbench.get("status")
    if sent is None or side not in ("left", "right"):
        return
    items = sent[0] if side == "left" else sent[1]
    if not 0 <= index < len(items):
        return
    command = items[index].get("command")
    if not command:
        return
    target = described_view(frame)
    give_up_questions(frame)
    if target.id in frame.views and frame.focus is not target:
        frame.focus_view(target)  # what is asked next is asked about this view
    await frame.editor.dispatcher.call(frame, command, list(items[index].get("args") or ()))


def describe_status(frame: Frame) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The status bar's items: at the left what is true of the frame, at the
    right what is true of the view `described_view` gives."""
    editor = frame.editor
    workspace = frame.workspace
    window = described_view(frame)
    buffer = window.buffer
    left = [_item(workspace.name, "project.switch", "Switch project")]
    probe = workspace.root / "x" if workspace.root is not None else buffer.file
    branch = vcs.branch(probe)
    if branch:
        text = f"{vcs.BRANCH_SYMBOL} {branch}"
        git = editor.git_states.get(workspace.id)
        if git is not None and git["branch"] == branch:
            # How far it is from the branch it follows, when it follows one.
            text += f" ↑{git['ahead']}" if git["ahead"] else ""
            text += f" ↓{git['behind']}" if git["behind"] else ""
        left.append(_item(text, "view.focus_git", "Branch: go to the git panel"))
    for status in debug_status.statuses(editor):
        # With no modeline to say so, this is where a paused program is told of.
        left.append(_item(f"[{status}]", "debug.show", "Debugger: show what is paused"))
    # The sessions with agents that are not idle: an item for each, which
    # is a link to its conversation (doc/ACP.md 9.1), or one item that
    # counts those of all projects (doc/SUPERVISION.md 5).
    left.extend(agent_status.items(editor, workspace))
    del left[LEFT_ITEMS:]
    for info in editor.tasks:
        if len(left) >= LEFT_ITEMS:
            break
        if info.name.startswith(_QUIET) or info.task.done():
            continue
        text = f"{info.name}: {info.progress}" if info.progress else info.name
        left.append(_item(f"⟳ {text}", title="Running"))
    right: list[dict[str, Any]] = []
    if buffer.mode is None or buffer.mode.positions:
        line, _ = buffer.line_offset(window.cursor.pos)
        right.append(_item(f"Ln {line}, Col {window.cursor.column + 1}", "goto_line", "Go to line"))
    count = len(window.selections)
    if count > 1:
        right.append(_item(f"{count} selections"))
    conflicts = conflict.count(buffer)
    if conflicts:
        text = f"{conflicts} conflict{'s' if conflicts != 1 else ''}"
        right.append(_item(text, "conflict.next", "Merge conflicts left: go to the next"))
    from rig.lsp import diagnostics

    errors, warnings = diagnostics.counts(editor, workspace)
    if errors or warnings:
        # What the project's language servers say is wrong (doc/LSP.md 4).
        text = " ".join(
            f"{sign} {count}" for sign, count in (("✕", errors), ("⚠", warnings)) if count
        )
        right.append(_item(text, "lsp.diagnostics", "Errors and warnings: list them"))
    mode = buffer.mode
    if mode is not None:
        # A window that shows the document and not the text says so.
        shown = f"{mode.display()} Preview" if window.preview else mode.display()
        right.append(_item(shown, title="Mode"))
        # What the mode has to say of the buffer: a notebook's kernel.
        right.extend(editor.guard("the status of a mode", mode.status, buffer) or [])
        tree = _tree_item(buffer)
        if tree is not None:
            right.append(tree)
    right.append(_item(buffer.encoding.upper(), title="Encoding"))
    right.append(_item(_NEWLINES.get(buffer.newline, "LF"), title="Line ending"))
    return left, right


def sync(frame: Frame, body: list[Any]) -> None:
    """Append what the frontend needs to bring its workbench up to date."""
    regions = describe_regions(frame)
    if regions != frame.sent_workbench.get("regions"):
        body.append(["regions", regions])
        frame.sent_workbench["regions"] = regions
    workspaces = describe_workspaces(frame)
    if workspaces != frame.sent_workbench.get("workspaces"):
        body.append(["workspaces", workspaces])
        frame.sent_workbench["workspaces"] = workspaces
    # The file tree asks for its listings; it is told here when to ask again.
    files = (frame.workspace.id, frame.editor.files_generation)
    if files != frame.sent_workbench.get("files"):
        if frame.sent_workbench.get("files") is not None:
            body.append(["files_changed", frame.workspace.id])
        frame.sent_workbench["files"] = files
    # What git says of the project's repository, once it has been asked.
    git = frame.editor.git_states.get(frame.workspace.id)
    if "git" not in frame.sent_workbench or git != frame.sent_workbench["git"]:
        body.append(["git", git])
        frame.sent_workbench["git"] = git
    # The open pull requests on GitHub, once a remote there is known (5.5.2).
    from rig import pulls

    listed = pulls.describe(frame.editor, frame.workspace)
    if "pulls" not in frame.sent_workbench or listed != frame.sent_workbench["pulls"]:
        body.append(["pulls", listed])
        frame.sent_workbench["pulls"] = listed
    # The Linear panel of the details sidebar, when the project names a team (5.8).
    from rig import linear

    tickets = linear.describe(frame)
    if "linear" not in frame.sent_workbench or tickets != frame.sent_workbench["linear"]:
        body.append(["linear", tickets])
        frame.sent_workbench["linear"] = tickets
    # The outline of the options sidebar, while that is shown (section 5.6).
    from rig import outline

    outlined = outline.stamp(frame)
    if "outline" not in frame.sent_workbench or outlined != frame.sent_workbench["outline"]:
        body.append(["outline", outline.describe(frame)])
        frame.sent_workbench["outline"] = outlined
    # The context panel at the top of the options sidebar, while that is shown
    # and the window it is about shows a conversation (doc/ACP.md 30.5).
    context = describe_context(frame)
    if "context" not in frame.sent_workbench or context != frame.sent_workbench["context"]:
        body.append(["context", context])
        frame.sent_workbench["context"] = context
    # The panel of background tasks under the outline (doc/ACP.md 32.4).
    background = describe_background(frame)
    if "background" not in frame.sent_workbench or background != frame.sent_workbench["background"]:
        body.append(["background", background])
        frame.sent_workbench["background"] = background
    # The connections panel at the bottom of the options sidebar (section 5.6).
    connected = describe_connections(frame)
    if (
        "connections" not in frame.sent_workbench
        or connected != frame.sent_workbench["connections"]
    ):
        body.append(["connections", connected])
        frame.sent_workbench["connections"] = connected
    status = describe_status(frame)
    if status != frame.sent_workbench.get("status"):
        body.append(["status", status[0], status[1]])
        frame.sent_workbench["status"] = status
    # The settings view, while it is open: what there is to set, and what
    # each file says (doc/SETTINGS.md 4).
    described = None
    if frame.settings_open:
        from rig import settings

        described = settings.describe(frame)
        if frame.settings_find is not None:
            # A setting the view is to search for (doc/SEARCH.md 7).
            described["find"] = [frame.settings_find, frame.settings_finds]
    if described != frame.sent_workbench.get("settings"):
        body.append(["settings", described])
        frame.sent_workbench["settings"] = described


def set_region(
    frame: Frame, name: str, shown: bool | None = None, width: float | None = None
) -> None:
    """Show, hide or resize a region of FRAME."""
    region = frame.regions.get(name)
    if region is None:
        raise KeyError(f"no region called {name}")
    if shown is not None:
        region["shown"] = bool(shown)
    if width is not None and "width" in region:
        region["width"] = round(max(MIN_WIDTH, min(MAX_WIDTH, float(width))), 2)
    frame.schedule_update()
    if name == "details" and shown:
        from rig import pulls

        pulls.schedule(frame.editor)  # nothing was read while it was hidden
