// What the frontend holds: the result of applying `redraw` events (ENGINE 4.3).
// This mirrors rig/frontends/model.py, which is the reference.

// A text run, or an inline object standing for buffer text (an image, a minibuffer).
import type { GitInfo } from "./gitpanel.ts";
import type { PullInfo } from "./pulllines.ts";
import type { BackgroundInfo } from "./backgroundpanel.ts";
import type { ConnectionsInfo } from "./connectionspanel.ts";
import type { LinearInfo } from "./linearpanel.ts";
import type { ContextInfo } from "./contextpanel.ts";
import type { OutlineInfo } from "./outlinerows.ts";
import type { KeyMenuDescription } from "./keymenu.ts";
import type { SettingsDescription } from "./settings.ts";
import type { MediaAction, MediaInfo } from "./media.ts";
import type { PreviewAction, PreviewDoc } from "./preview.ts";
import { type Scope, scopesOf } from "./sticky.ts";

export type Run = [offset: number | null, text: string, face: number];
export type ObjectRun = [
  offset: number | null,
  object: Record<string, unknown>,
];
export type LineAttrs = {
  gutter?: Record<string, [string, number]>;
  hidden?: boolean;
  [key: string]: unknown;
};
export type Line = [attrs: LineAttrs, runs: Run[]];
export type Selection = [
  anchorLine: number,
  anchorOffset: number,
  headLine: number,
  headOffset: number,
];
export type FaceAttrs = Record<string, unknown>;
export type RedrawEvent = [name: string, ...args: unknown[]];

export interface ViewInfo {
  name?: string;
  line_count: number;
  wrap: boolean;
  tab_width: number;
  gutter: {
    id: string;
    kind: string;
    side?: string;
    mode?: string;
    width?: number;
  }[];
  margins?: { left: number; right: number };
  max_width?: number | null;
  /** The same cap in columns of the window's face (`ch`), for a font of varying widths. */
  max_columns?: number | null;
  /** A face for all of the text, under the faces of its runs: absent for the default face. */
  face?: number;
  /** A window's tabs (WORKSPACE 7): absent when the engine has none to draw. */
  tabs?: TabInfo[];
  /** A file drawn in place of the text (doc/MEDIA.md): absent for a view of text. */
  media?: MediaInfo;
  /**
   * The text is a grid of cells, such as a terminal's screen (doc/TERMINAL.md 6):
   * its last `rows` lines are the grid.  With `wheel`, the wheel is the
   * program's and not for scrolling.  Absent for any other view.
   */
  grid?: { rows: number; wheel?: boolean };
  /** The most rows that sticky scroll pins (FRONTEND 5.7): absent when it is off for the view. */
  sticky?: number;
  /**
   * A minibuffer embedded in the text that is drawn at the bottom of the view,
   * under the text, as the input cell of a conversation is (doc/ACP.md 10.4):
   * what its line says of it, which that line then does not draw (ENGINE 4.3).
   */
  dock?: Record<string, unknown>;
}

export interface TabInfo {
  /** What the tab says: the buffer's `tab_title`, or its name. */
  title: string;
  /** The buffer's own name, for the tooltip where it has no file. */
  name?: string;
  modified: boolean;
  active: boolean;
  /** Pinned (WORKSPACE 7): it comes first, and the commands that close many tabs leave it. */
  pinned?: boolean;
  path?: string;
  /** What git says of its file, when it has changed: as its row in the project sidebar has it. */
  git?: string;
}

export class ProtocolError extends Error {}

/** Told about every change to the held lines, so layout state can follow it. */
export interface LineObserver {
  /** Lines [index, index + removed) of the held array were replaced by `added` lines. */
  spliced(index: number, removed: number, added: number): void;
  /** The held array was replaced outright. */
  replaced(): void;
}

export class ViewModel {
  readonly id: number;
  info: ViewInfo = { line_count: 1, wrap: true, tab_width: 8, gutter: [] };
  first = 1; // line number of lines[0]
  lines: Line[] = [];
  selections: Selection[] = [];
  primary = 0;
  shape = "block";
  modeline: Run[] | null = null;
  /** Runs for the right-hand end of the modeline. */
  modelineRight: Run[] = [];
  // Scroll position, kept on the same text across splices: the first visible
  // line, and how far into it (in pixels) the viewport starts.
  topLine = 1;
  topOffset = 0;
  pendingReveal: [line: number, offset: number, align: string] | null = null;
  /** The scopes that sticky scroll pins rows for, as the engine last sent them (ENGINE 4.3). */
  scopes: Scope[] = [];
  /** The document drawn in place of this view's text, while the engine says to draw one (doc/PREVIEW.md). */
  preview: PreviewDoc | null = null;
  /** Things the engine asked be done to that document, not yet done. */
  pendingPreviewActions: PreviewAction[] = [];
  /** Things the engine asked be done to this view's viewer of a file, not yet done. */
  pendingMediaActions: MediaAction[] = [];
  observer: LineObserver | null = null;

  constructor(id: number) {
    this.id = id;
  }

  get lineCount(): number {
    return this.info.line_count;
  }

  get last(): number {
    return this.first + this.lines.length - 1;
  }

  line(number: number): Line | undefined {
    return this.lines[number - this.first];
  }

  hold(first: number, last: number): void {
    if (this.lines.length === 0 || first > last) {
      this.lines = [];
    } else {
      const lo = Math.max(first, this.first);
      const hi = Math.min(last, this.last);
      this.lines =
        lo <= hi ? this.lines.slice(lo - this.first, hi - this.first + 1) : [];
      this.first = lo;
    }
    this.observer?.replaced();
  }

  splice(first: number, removed: number, payload: Line[] | number): void {
    let added: number;
    if (typeof payload === "number") {
      added = payload;
      // Never touches held lines: either wholly above them, or below.
      if (this.lines.length > 0 && first + removed <= this.first)
        this.first += added - removed;
    } else {
      added = payload.length;
      if (this.lines.length === 0) {
        this.first = first;
        this.lines = payload.slice();
        this.observer?.replaced();
      } else if (first < this.first) {
        if (first + removed < this.first) {
          throw new ProtocolError(
            `lines at ${first} would leave a gap before ${this.first}`,
          );
        }
        const drop = first + removed - this.first;
        this.lines.splice(0, drop, ...payload);
        this.first = first;
        this.observer?.spliced(0, drop, added);
      } else {
        const index = first - this.first;
        if (index > this.lines.length) {
          throw new ProtocolError(
            `lines at ${first} would leave a gap after ${this.last}`,
          );
        }
        const gone = Math.min(removed, this.lines.length - index);
        this.lines.splice(index, removed, ...payload);
        this.observer?.spliced(index, gone, added);
      }
    }
    if (first + removed <= this.topLine) {
      // Lines changed above the viewport: stay on the same text.  The one
      // exception is a viewport at the very top, which stays at the top.
      if (!(this.topLine === 1 && this.topOffset === 0))
        this.topLine += added - removed;
    } else if (first <= this.topLine) {
      // The top line itself was replaced.  Stay on whatever is there now; the
      // offset into it is clamped to its new height when it is laid out.
      this.topLine = Math.max(first, Math.min(this.topLine, first + added - 1));
    }
  }
}

export interface PanelInfo {
  id: number;
  name: string;
  visible: boolean;
  mode: string;
  side?: string;
  size: number;
  tabs: { view: number; title: string }[];
  active: number | null;
  /** Whether the engine has a way to make another tab of it: a button for that is drawn. */
  new_tab?: boolean;
}

/** A region of the workbench (WORKSPACE 5.1): shown or not, and how wide in ems if it has a width. */
export interface RegionState {
  shown: boolean;
  width?: number;
  /** The options sidebar's: whether the outline is folded under its heading (WORKSPACE 5.6). */
  outline_folded?: boolean;
}

/** A project, as the project sidebar lists it. */
export interface WorkspaceInfo {
  id: number;
  name: string;
  root: string | null;
  current: boolean;
  unsaved: number;
  /** How many of its sessions with agents wait for the user (doc/SUPERVISION.md 8).  An engine from before the field sends none. */
  waiting?: number;
  /** The one project that is always there, first: it cannot be renamed, moved or removed. */
  meta?: boolean;
  /** The directories open in its file tree, from its root, as the engine has them kept. */
  folders?: string[];
  /** The sections folded in its git panel, as the engine has them kept. */
  git_folded?: string[];
  /** Whether its pane of pull requests is folded, and the shares of the details sidebar's height, files first. */
  pulls_folded?: boolean;
  details_split?: number[];
  /** Its open buffers, by name: `active` is the one the focused window shows. */
  /** Its open buffers.  `kind` is `agent` for the conversation of a session with an agent. */
  buffers?: {
    name: string;
    title?: string;
    modified: boolean;
    active: boolean;
    path?: string;
    git?: string;
    kind?: string;
  }[];
}

/** An item of the status bar.  One with a `command` runs it when clicked. */
export interface StatusItem {
  text: string;
  command?: string;
  title?: string;
  /** A picture to draw in place of the text, by name; the text stands if the name is not known. */
  icon?: string;
  /** For an item with an icon: in colour if true, greyed if not. */
  on?: boolean;
  /** The face that the item's text is drawn in, where that is not the status bar's own. */
  face?: string;
}

export class FrameModel {
  // The workbench, as the engine last described it (WORKSPACE 6).
  regions: Record<string, RegionState> = {};
  workspaces: WorkspaceInfo[] = [];
  statusLeft: StatusItem[] = [];
  statusRight: StatusItem[] = [];
  /** How many times the engine has said file listings may be stale. */
  filesChanged = 0;
  /** How many times the engine has rung the bell (ENGINE 4.3). */
  bells = 0;
  /** The pictures and PDFs that the engine asked to be shown enlarged, not yet shown (doc/ACP.md 10.10, I6). */
  pendingMediaShown: { resource: number; name: string }[] = [];
  /** What the settings view shows, while the engine has it open (doc/SETTINGS.md). */
  settings: SettingsDescription | null = null;
  /** The key menu that is open, as the engine describes it (doc/KEYMENUS.md 5.2). */
  keymenu: KeyMenuDescription | null = null;
  /** The current project's repository as git describes it; null when it is in none. */
  git: GitInfo | null = null;
  /** The current project's open pull requests on GitHub; null when it has no remote there (WORKSPACE 5.5.2). */
  pulls: PullInfo | null = null;
  /** The project's open Linear tickets; null when it names no Linear team (WORKSPACE 5.8). */
  linear: LinearInfo | null = null;
  /** The symbols of the buffer in the focused window, while the options sidebar is shown (WORKSPACE 5.6). */
  outline: OutlineInfo | null = null;
  /** How full the context of the conversation on show is, while the options sidebar is shown (ACP 30.5). */
  context: ContextInfo | null = null;
  /** The agents' background tasks, under the outline, while the options sidebar is shown (ACP 32.4). */
  background: BackgroundInfo | null = null;
  /** The agents' sign-ins and MCP servers, while the options sidebar is shown (WORKSPACE 5.6). */
  connections: ConnectionsInfo | null = null;
  faces = new Map<number, FaceAttrs>();
  // Images and other resources by id.  Drawing them is stage F3.
  resources = new Map<
    number,
    { kind: string; source: Record<string, unknown> }
  >();
  // Resources that the engine no longer defines, until the page has let go of what it kept for them.
  forgotten: number[] = [];
  uiFaces: Record<string, number> = {};
  // `main` is ["win", id] or ["split", id, direction, ratios, children].
  layout: { main: unknown[]; panels: PanelInfo[] } | null = null;
  lastWindow: number | null = null;
  views = new Map<number, ViewModel>();
  focus: number | null = null;
  title = "";
  resets = 0;
  // Chrome the engine describes (FRONTEND 5.6).  Drawing it is stage F2 and F3.
  minibuffers = new Map<
    number,
    { host: Record<string, unknown>; options: Record<string, unknown> }
  >();
  /** `doc` is text shown beside the list, or alone when there are no items (doc/LSP.md 7). */
  popup: {
    items: [string, string][];
    selected: number;
    view: number;
    line: number;
    offset: number;
    doc: string;
  } | null = null;
  /** The latest message.  A notice has buttons, each [its label, the command it runs]. */
  message: { text: string; kind: string; buttons: [string, string][] } | null =
    null;
  keys = "";
  menu: unknown[] = [];

  view(id: number): ViewModel {
    let view = this.views.get(id);
    if (!view) {
      view = new ViewModel(id);
      this.views.set(id, view);
    }
    return view;
  }

  /** The ids of the windows in the main area, in reading order. */
  windows(): number[] {
    const found: number[] = [];
    const walk = (node: unknown[]): void => {
      if (node[0] === "win") found.push(node[1] as number);
      else for (const child of node[4] as unknown[][]) walk(child);
    };
    if (this.layout) walk(this.layout.main);
    return found;
  }

  /** Every view the layout mentions: windows and the tabs of panels. */
  layoutViews(): Set<number> {
    const found = new Set(this.windows());
    for (const panel of this.layout?.panels ?? [])
      for (const tab of panel.tabs ?? []) found.add(tab.view);
    return found;
  }

  /**
   * The window of the main area that has, or last had, the focus.  Until
   * splits and panels are drawn (stage F3) it is the one view shown.
   */
  get mainView(): ViewModel | null {
    const windows = this.windows();
    if (windows.length === 0) return null;
    if (this.lastWindow === null || !windows.includes(this.lastWindow))
      this.lastWindow = windows[0] ?? null;
    return this.lastWindow === null ? null : this.view(this.lastWindow);
  }

  /** Apply one batch.  Returns the sequence numbers of the flushes in it. */
  apply(events: RedrawEvent[]): number[] {
    const flushed: number[] = [];
    for (const [name, ...a] of events) {
      switch (name) {
        case "flush":
          flushed.push(a[0] as number);
          break;
        case "reset":
          this.faces.clear();
          this.resources.clear();
          this.uiFaces = {};
          this.layout = null;
          this.views.clear();
          this.focus = null;
          this.minibuffers.clear();
          this.popup = null;
          this.keys = "";
          this.keymenu = null;
          this.resets += 1;
          break;
        case "face_define":
          this.faces.set(a[0] as number, a[1] as FaceAttrs);
          break;
        case "regions":
          this.regions = a[0] as Record<string, RegionState>;
          break;
        case "git":
          this.git = a[0] as GitInfo | null;
          break;
        case "pulls":
          this.pulls = a[0] as PullInfo | null;
          break;
        case "linear":
          this.linear = a[0] as LinearInfo | null;
          break;
        case "outline":
          this.outline = a[0] as OutlineInfo | null;
          break;
        case "context":
          this.context = a[0] as ContextInfo | null;
          break;
        case "background":
          this.background = a[0] as BackgroundInfo | null;
          break;
        case "connections":
          this.connections = a[0] as ConnectionsInfo | null;
          break;
        case "files_changed":
          this.filesChanged += 1;
          break;
        case "settings":
          this.settings = a[0] as SettingsDescription | null;
          break;
        case "keymenu":
          this.keymenu = a[0] as KeyMenuDescription | null;
          break;
        case "workspaces":
          this.workspaces = a[0] as WorkspaceInfo[];
          break;
        case "status":
          this.statusLeft = a[0] as StatusItem[];
          this.statusRight = a[1] as StatusItem[];
          break;
        case "ui_faces":
          this.uiFaces = a[0] as Record<string, number>;
          break;
        case "layout": {
          const before = this.layoutViews();
          this.layout = a[0] as FrameModel["layout"];
          // A view that was in the layout and no longer is has been closed.
          const now = this.layoutViews();
          for (const id of before) if (!now.has(id)) this.views.delete(id);
          if (this.focus !== null && this.windows().includes(this.focus))
            this.lastWindow = this.focus;
          break;
        }
        case "title":
          this.title = a[0] as string;
          break;
        case "bell":
          this.bells += 1;
          break;
        case "media_show":
          this.pendingMediaShown.push({
            resource: a[0] as number,
            name: typeof a[1] === "string" ? a[1] : "",
          });
          break;
        case "focus":
          this.focus = a[0] as number;
          if (this.windows().includes(this.focus)) this.lastWindow = this.focus;
          break;
        case "win_info":
          this.view(a[0] as number).info = a[1] as ViewInfo;
          break;
        case "held":
          this.view(a[0] as number).hold(a[1] as number, a[2] as number);
          break;
        case "lines":
          this.view(a[0] as number).splice(
            a[1] as number,
            a[2] as number,
            a[3] as Line[] | number,
          );
          break;
        case "selections": {
          const view = this.view(a[0] as number);
          view.primary = a[1] as number;
          view.selections = a[2] as Selection[];
          view.shape = a[3] as string;
          break;
        }
        case "modeline":
          const view = this.view(a[0] as number);
          view.modeline = a[1] as Run[];
          view.modelineRight = (a[2] as Run[] | undefined) ?? [];
          break;
        case "minibuffer_show":
          this.minibuffers.set(a[0] as number, {
            host: a[1] as Record<string, unknown>,
            options: a[2] as Record<string, unknown>,
          });
          break;
        case "minibuffer_hide":
          this.minibuffers.delete(a[0] as number);
          this.views.delete(a[0] as number);
          break;
        case "popup_show":
          this.popup = {
            items: a[0] as [string, string][],
            selected: a[1] as number,
            view: a[2] as number,
            line: a[3] as number,
            offset: a[4] as number,
            doc: String((a[5] as { doc?: unknown } | undefined)?.doc ?? ""),
          };
          break;
        case "popup_hide":
          this.popup = null;
          break;
        case "message": {
          const text = (a[0] as Run[]).map((run) => run[1]).join("");
          if (a[1] === "keys") this.keys = text;
          else
            this.message = {
              text,
              kind: a[1] as string,
              buttons: Array.isArray(a[2]) ? (a[2] as [string, string][]) : [],
            };
          break;
        }
        case "menu":
          this.menu = a[0] as unknown[];
          break;
        case "scopes":
          this.view(a[0] as number).scopes = scopesOf(a[1]);
          break;
        case "reveal":
          this.view(a[0] as number).pendingReveal = [
            a[1] as number,
            a[2] as number,
            a[3] as string,
          ];
          break;
        case "media_action":
          this.view(a[0] as number).pendingMediaActions.push(
            a[1] as MediaAction,
          );
          break;
        case "preview":
          this.view(a[0] as number).preview = a[1] as PreviewDoc | null;
          break;
        case "preview_action":
          this.view(a[0] as number).pendingPreviewActions.push(
            a.slice(1) as PreviewAction,
          );
          break;
        case "resource_define":
          this.resources.set(a[0] as number, {
            kind: a[1] as string,
            source: a[2] as Record<string, unknown>,
          });
          break;
        case "resource_forget":
          this.resources.delete(a[0] as number);
          this.forgotten.push(a[0] as number);
          break;
        default:
          throw new ProtocolError(`unknown redraw event: ${name}`);
      }
    }
    return flushed;
  }
}
