"""What a frontend holds: the result of applying `redraw` events (ENGINE 4.3).

This is the reference for how each event changes a frontend's state.  The
terminal frontend and the headless test client use it directly.
"""

from __future__ import annotations

from typing import Any, cast

Line = list[Any]  # [attrs, runs]


class ProtocolError(Exception):
    """The engine sent something a frontend cannot apply."""


class ViewModel:
    def __init__(self, view_id: int) -> None:
        self.id = view_id
        self.info: dict[str, Any] = {"line_count": 1, "wrap": True, "tab_width": 8, "gutter": []}
        self.first = 1  # line number of lines[0]
        self.lines: list[Line] = []
        self.selections: list[list[int]] = []
        self.primary = 0
        self.shape = "block"
        self.modeline: list[Any] | None = None
        self.modeline_right: list[Any] = []  # runs for its right-hand end
        # Scroll position, kept on the same text across splices.
        self.top_line = 1
        self.top_row = 0
        self.pending_reveal: tuple[int, int, str] | None = None
        # The document drawn in place of the text, if one is (doc/PREVIEW.md).
        self.preview: dict[str, Any] | None = None
        # The scopes that sticky scroll pins rows for (ENGINE 4.3), each
        # [first line, last line, depth, the first line as it is drawn].
        self.scopes: list[list[Any]] = []

    @property
    def line_count(self) -> int:
        return int(self.info.get("line_count", 1))

    @property
    def held(self) -> tuple[int, int] | None:
        return (self.first, self.first + len(self.lines) - 1) if self.lines else None

    def line(self, number: int) -> Line | None:
        index = number - self.first
        return self.lines[index] if 0 <= index < len(self.lines) else None

    def hold(self, first: int, last: int) -> None:
        """Keep only lines FIRST..LAST of what is held."""
        if not self.lines or first > last:
            self.lines = []
            return
        lo = max(first, self.first)
        hi = min(last, self.first + len(self.lines) - 1)
        self.lines = self.lines[lo - self.first : hi - self.first + 1] if lo <= hi else []
        self.first = lo

    def splice(self, first: int, removed: int, payload: list[Line] | int) -> None:
        """Replace REMOVED lines starting at FIRST with PAYLOAD (lines, or a count of lines)."""
        if isinstance(payload, int):
            new = payload
            # Never touches held lines: either wholly above them, or below.
            if self.lines and first + removed <= self.first:
                self.first += new - removed
        else:
            new = len(payload)
            if not self.lines:
                self.first, self.lines = first, list(payload)
            elif first < self.first:
                if first + removed < self.first:
                    raise ProtocolError(f"lines at {first} would leave a gap before {self.held}")
                drop = first + removed - self.first
                self.lines = list(payload) + self.lines[drop:]
                self.first = first
            else:
                index = first - self.first
                if index > len(self.lines):
                    raise ProtocolError(f"lines at {first} would leave a gap after {self.held}")
                self.lines[index : index + removed] = payload
        if first + removed <= self.top_line:
            # Lines changed above the viewport: stay on the same text.  The one
            # exception is a viewport at the very top, which stays at the top.
            if not (self.top_line == 1 and self.top_row == 0):
                self.top_line += new - removed
        elif first <= self.top_line:  # the top line itself was replaced
            self.top_line = max(first, min(self.top_line, first + new - 1))
            self.top_row = 0


class FrameModel:
    def __init__(self) -> None:
        self.faces: dict[int, dict[str, Any]] = {}
        self.resources: dict[int, tuple[str, dict[str, Any]]] = {}
        # What the viewers of files that are looked at were told to do: (view, action).
        self.media_actions: list[tuple[int, str]] = []
        # (resource, name): what the engine asked to be shown enlarged.
        self.media_shown: list[tuple[int, str]] = []
        # What the engine asked be done to a view's preview: (view, [action, ...]).
        self.preview_actions: list[tuple[int, list[Any]]] = []
        self.ui_faces: dict[str, int] = {}
        self.layout: dict[str, Any] | None = None
        self.views: dict[int, ViewModel] = {}
        self.focus: int | None = None
        self.last_window: int | None = None
        self.title = ""
        self.bells = 0  # how many times the engine has rung
        self.resets = 0
        # The workbench (WORKSPACE 6), for a frontend that claimed it.
        self.regions: dict[str, dict[str, Any]] = {}
        self.workspaces: list[dict[str, Any]] = []
        self.status: tuple[list[dict[str, Any]], list[dict[str, Any]]] = ([], [])
        self.git: dict[str, Any] | None = None  # the project's repository, as last told
        self.pulls: dict[str, Any] | None = None  # its open pull requests on GitHub
        self.files_changed = 0  # times told that file listings may be stale
        self.outline: dict[str, Any] | None = None  # the symbols of the focused buffer
        self.linear: dict[str, Any] | None = None  # the project's Linear tickets (WORKSPACE 5.8)
        self.context: dict[str, Any] | None = None  # how full the conversation on show is
        self.background: dict[str, Any] | None = None  # the agents' background tasks
        self.connections: dict[str, Any] | None = None  # the agents' sign-ins and servers
        self.settings: dict[str, Any] | None = (
            None  # the settings view's contents, while it is open
        )
        # Minibuffers shown outside the text: view id -> (host, options).
        self.minibuffers: dict[int, tuple[dict[str, Any], dict[str, Any]]] = {}
        self.popup: dict[str, Any] | None = None
        self.message: tuple[str, str] | None = None  # (text, kind) of the latest message
        self.buttons: list[list[str]] = []  # the buttons of the latest message, if a notice
        self.keys = ""  # a pending key sequence or prefix argument
        # The key menu that is open, as the engine describes it (doc/KEYMENUS.md 5).
        self.keymenu: dict[str, Any] | None = None
        self.menu: list[Any] = []
        self.messages: list[tuple[str, str]] = []

    def view(self, view_id: int) -> ViewModel:
        view = self.views.get(view_id)
        if view is None:
            view = self.views[view_id] = ViewModel(view_id)
        return view

    @property
    def prompt(self) -> tuple[ViewModel, dict[str, Any]] | None:
        """The minibuffer shown in the prompt area, with its options."""
        for view_id, (host, options) in self.minibuffers.items():
            if host.get("kind") == "prompt":
                return self.view(view_id), options
        return None

    def windows(self) -> list[int]:
        """The ids of the windows in the main area, in reading order."""
        found: list[int] = []

        def walk(node: list[Any]) -> None:
            if node[0] == "win":
                found.append(node[1])
            else:
                for child in node[4]:
                    walk(child)

        if self.layout is not None:
            walk(self.layout["main"])
        return found

    def layout_views(self) -> set[int]:
        """Every view the layout mentions: windows and the tabs of panels."""
        found = set(self.windows())
        if self.layout is not None:
            for panel in self.layout.get("panels", []):
                found.update(tab["view"] for tab in panel.get("tabs", []))
        return found

    @property
    def main_view(self) -> ViewModel | None:
        """The window of the main area that has, or last had, the focus."""
        windows = self.windows()
        if not windows:
            return None
        if self.last_window not in windows:
            self.last_window = windows[0]
        return self.view(self.last_window)

    def panel_of(self, view_id: int) -> dict[str, Any] | None:
        if self.layout is not None:
            for panel in self.layout.get("panels", []):
                if any(tab["view"] == view_id for tab in panel.get("tabs", [])):
                    return panel
        return None

    def apply(self, events: list[list[Any]]) -> list[int]:
        """Apply one batch.  Returns the sequence numbers of the flushes in it."""
        flushed: list[int] = []
        for event in events:
            name, args = event[0], event[1:]
            if name == "flush":
                flushed.append(args[0])
            elif name == "reset":
                self.faces.clear()
                self.resources.clear()
                self.ui_faces = {}
                self.layout = None
                self.views.clear()
                self.focus = None
                self.minibuffers.clear()
                self.popup = None
                self.keys = ""
                self.keymenu = None
                self.resets += 1
            elif name == "face_define":
                self.faces[args[0]] = args[1]
            elif name == "resource_define":
                self.resources[args[0]] = (args[1], args[2])
            elif name == "resource_forget":
                self.resources.pop(args[0], None)
            elif name == "ui_faces":
                self.ui_faces = args[0]
            elif name == "layout":
                before = self.layout_views()
                self.layout = args[0]
                # A view that was in the layout and no longer is has been closed.
                for gone in before - self.layout_views():
                    self.views.pop(gone, None)
                if self.focus in self.windows():
                    self.last_window = self.focus
            elif name == "title":
                self.title = args[0]
            elif name == "bell":
                self.bells += 1
            elif name == "regions":
                self.regions = args[0]
            elif name == "workspaces":
                self.workspaces = args[0]
            elif name == "status":
                self.status = (args[0], args[1])
            elif name == "git":
                self.git = args[0]
            elif name == "pulls":
                self.pulls = args[0]
            elif name == "files_changed":
                self.files_changed += 1
            elif name == "linear":
                self.linear = args[0]
            elif name == "outline":
                self.outline = args[0]
            elif name == "context":
                self.context = args[0]
            elif name == "background":
                self.background = args[0]
            elif name == "connections":
                self.connections = args[0]
            elif name == "settings":
                self.settings = args[0]
            elif name == "keymenu":
                self.keymenu = args[0]
            elif name == "focus":
                self.focus = args[0]
                if self.focus in self.windows():
                    self.last_window = self.focus
            elif name == "win_info":
                self.view(args[0]).info = args[1]
            elif name == "held":
                self.view(args[0]).hold(args[1], args[2])
            elif name == "lines":
                self.view(args[0]).splice(args[1], args[2], args[3])
            elif name == "scopes":
                self.view(args[0]).scopes = args[1]
            elif name == "selections":
                view = self.view(args[0])
                view.primary, view.selections, view.shape = args[1], args[2], args[3]
            elif name == "modeline":
                view = self.view(args[0])
                view.modeline = args[1]
                view.modeline_right = args[2] if len(args) > 2 else []
            elif name == "media_action":
                self.media_actions.append((args[0], args[1]))
            elif name == "media_show":
                self.media_shown.append((args[0], args[1]))
            elif name == "preview":
                self.view(args[0]).preview = args[1]
            elif name == "preview_action":
                self.preview_actions.append((args[0], list(args[1:])))
            elif name == "reveal":
                self.view(args[0]).pending_reveal = (args[1], args[2], args[3])
            elif name == "minibuffer_show":
                self.minibuffers[args[0]] = (args[1], args[2])
            elif name == "minibuffer_hide":
                self.minibuffers.pop(args[0], None)
                self.views.pop(args[0], None)
            elif name == "popup_show":
                self.popup = {"items": args[0], "selected": args[1], "view": args[2],
                              "line": args[3], "offset": args[4]}  # fmt: skip
                if len(args) > 5 and isinstance(args[5], dict):
                    # Text for beside the list, or alone (doc/LSP.md 7).
                    more = cast("dict[str, Any]", args[5])
                    if more.get("doc"):
                        self.popup["doc"] = str(more["doc"])
            elif name == "popup_hide":
                self.popup = None
            elif name == "message":
                text = "".join(str(run[1]) for run in args[0])
                if args[1] == "keys":
                    self.keys = text
                else:
                    self.message = (text, args[1])
                    self.messages.append((text, args[1]))
                    # The buttons of a notice: [label, command] each.
                    self.buttons = [list(b) for b in args[2]] if len(args) > 2 else []
            elif name == "menu":
                self.menu = args[0]
            else:
                raise ProtocolError(f"unknown redraw event: {name}")
        return flushed
