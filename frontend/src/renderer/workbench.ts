// The workbench (WORKSPACE.md section 5): the frame around the main area.
//
//   meta bar
//   project sidebar | details sidebar | main area | options sidebar
//   status bar
//
// These are this frontend's own widgets.  What they show is the engine's: the
// regions that are open and how wide, the list of projects, the items of the
// status bar.  Everything a click does is a command sent to the engine, which
// answers with new state; nothing here changes what is shown on its own.

import { type FileEntry, FileTree } from "./filetree.ts";
import { GitPanel } from "./gitpanel.ts";
import { PullsPanel } from "./pullspanel.ts";
import { dragShares, sharesOf } from "./pulllines.ts";
import { LinearPanel } from "./linearpanel.ts";
import { symbolElement } from "./icons.ts";
import { BackgroundPanel } from "./backgroundpanel.ts";
import { ConnectionsPanel } from "./connectionspanel.ts";
import { ContextPanel } from "./contextpanel.ts";
import { Outline } from "./outline.ts";
import type {
  FrameModel,
  RegionState,
  StatusItem,
  WorkspaceInfo,
} from "./model.ts";
import { waitingText, waitingTitle } from "./projectrows.ts";

export interface WorkbenchHost {
  /** Run a command in the engine, as a key would. */
  command(name: string, args?: (string | number | boolean | null)[]): void;
  /** A status item was clicked: the engine runs what it put there. */
  statusItem(side: "left" | "right", index: number): void;
  /** Give the keyboard back to the text: a click elsewhere took the browser's focus. */
  refocus(): void;
  /** Tell the engine a region was shown, hidden or resized. */
  region(name: string, shown: boolean | null, width: number | null): void;
  /** Ask the user for a directory with the system's own dialog. */
  chooseDirectory(): Promise<string | null>;
  /** Show a native context menu and resolve to the id chosen, if any. */
  contextMenu(items: { id: string; label: string }[]): Promise<string | null>;
  /** Show a path in the system's file manager. */
  reveal(path: string): void;
  /** The entries of a directory of a project, for the file tree. */
  listFiles(workspace: number, directory: string): Promise<FileEntry[]>;
  /** Which directories of a project are open in the file tree, for the engine to keep. */
  folders(workspace: number, open: string[]): void;
  /** Which sections of a project's git panel are folded, for the engine to keep. */
  gitFolded(workspace: number, sections: string[]): void;
  gitUnfolded(workspace: number, files: [string, string][]): void;
  /** Whether a project's pane of pull requests is folded, for the engine to keep. */
  pullsFolded(workspace: number, folded: boolean): void;
  /** The shares of the details sidebar's height that a project's panes have, files first, for the engine to keep. */
  detailsSplit(workspace: number, shares: number[]): void;
  /** Whether the engine is asking something in a prompt. */
  prompting(): boolean;
  /** A row of the outline was chosen: the engine goes to that symbol. */
  outline(index: number, name: string): void;
  /** The window's title bar is the meta bar, with the window's buttons at its left. */
  ownTitleBar: boolean;
}

const SIDEBARS = ["project", "details", "options"] as const;
type Sidebar = (typeof SIDEBARS)[number];

// A toggle's icon is the window in outline with the region it shows and hides
// marked off: `pane` is that region's rectangle, filled while it is shown, and
// `lines` are the strokes that mark it off.  All in a 16 by 16 box.
interface ToggleIcon {
  pane: [x: number, y: number, width: number, height: number];
  lines: [x1: number, y1: number, x2: number, y2: number][];
}

const TOGGLES: [
  region: string,
  icon: ToggleIcon,
  title: string,
  command: string,
][] = [
  // The leftmost column.
  [
    "project",
    { pane: [2, 3, 3.5, 10], lines: [[5.5, 3, 5.5, 13]] },
    "Project sidebar",
    "view.toggle_project_sidebar",
  ],
  // The column beside it, with its panes one above the other.
  [
    "details",
    {
      pane: [2, 3, 5, 10],
      lines: [
        [7, 3, 7, 13],
        [2, 8, 7, 8],
      ],
    },
    "Details sidebar",
    "view.toggle_details_sidebar",
  ],
  [
    "bottom",
    { pane: [2, 9.5, 12, 3.5], lines: [[2, 9.5, 14, 9.5]] },
    "Bottom panel",
    "view.toggle_bottom_panel",
  ],
  [
    "options",
    { pane: [9.5, 3, 4.5, 10], lines: [[9.5, 3, 9.5, 13]] },
    "Options sidebar",
    "view.toggle_options_sidebar",
  ],
];

const SVG = "http://www.w3.org/2000/svg";

function toggleIcon(icon: ToggleIcon): SVGSVGElement {
  const make = (tag: string, attrs: Record<string, string | number>) => {
    const made = document.createElementNS(SVG, tag);
    for (const [name, value] of Object.entries(attrs))
      made.setAttribute(name, String(value));
    return made;
  };
  const svg = make("svg", {
    viewBox: "0 0 16 16",
    width: 16,
    height: 16,
    "aria-hidden": "true",
    class: "rig-toggle-icon",
  }) as SVGSVGElement;
  const [x, y, width, height] = icon.pane;
  // The region, under the outline so that the outline's round corners trim it.
  svg.append(make("rect", { x, y, width, height, class: "rig-toggle-pane" }));
  svg.append(
    make("rect", {
      x: 2,
      y: 3,
      width: 12,
      height: 10,
      rx: 2,
      class: "rig-toggle-frame",
    }),
  );
  for (const [x1, y1, x2, y2] of icon.lines)
    svg.append(make("line", { x1, y1, x2, y2, class: "rig-toggle-line" }));
  return svg;
}

/** A parse tree, for tree-sitter: a root, two branches, and the leaves of
 * one of them.  Drawn here, as the other icons are, and taken from nowhere. */
function treeIcon(): SVGSVGElement {
  const make = (tag: string, attrs: Record<string, string | number>) => {
    const made = document.createElementNS(SVG, tag);
    for (const [name, value] of Object.entries(attrs))
      made.setAttribute(name, String(value));
    return made;
  };
  const svg = make("svg", {
    viewBox: "0 0 16 16",
    width: 16,
    height: 16,
    "aria-hidden": "true",
    class: "rig-status-icon",
  }) as SVGSVGElement;
  // Each node, and the node above it.
  const nodes: [x: number, y: number, parent: number][] = [
    [8, 2.8, -1], [4.2, 8, 0], [11.8, 8, 0], [1.9, 13.2, 1], [6.5, 13.2, 1], [11.8, 13.2, 2],
  ]; // prettier-ignore
  for (const [x, y, parent] of nodes) {
    if (parent < 0) continue;
    const [x1, y1] = nodes[parent] as [number, number, number];
    svg.append(
      make("line", { x1, y1, x2: x, y2: y, class: "rig-status-icon-line" }),
    );
  }
  for (const [cx, cy] of nodes)
    svg.append(
      make("circle", { cx, cy, r: 1.7, class: "rig-status-icon-node" }),
    );
  return svg;
}

/** The pictures a status item may ask for, by the name the engine gives. */
const STATUS_ICONS: Record<string, () => SVGSVGElement> = {
  "tree-sitter": treeIcon,
};

/** A gear: a ring with eight teeth. */
function gearIcon(): SVGSVGElement {
  const svg = document.createElementNS(SVG, "svg");
  for (const [name, value] of Object.entries({
    viewBox: "0 0 16 16",
    width: 16,
    height: 16,
    "aria-hidden": "true",
    class: "rig-toggle-icon rig-gear-icon",
  })) {
    svg.setAttribute(name, String(value));
  }
  const teeth = document.createElementNS(SVG, "g");
  for (let turn = 0; turn < 8; turn++) {
    const tooth = document.createElementNS(SVG, "rect");
    for (const [name, value] of Object.entries({
      x: 7,
      y: 1.6,
      width: 2,
      height: 2.6,
      rx: 0.5,
      transform: `rotate(${turn * 45} 8 8)`,
    })) {
      tooth.setAttribute(name, String(value));
    }
    teeth.append(tooth);
  }
  teeth.setAttribute("class", "rig-gear-teeth");
  const ring = document.createElementNS(SVG, "circle");
  for (const [name, value] of Object.entries({
    cx: 8,
    cy: 8,
    r: 3.1,
    class: "rig-gear-ring",
  }))
    ring.setAttribute(name, String(value));
  svg.append(teeth, ring);
  return svg;
}

function el<K extends keyof HTMLElementTagNameMap>(
  tag: K,
  className: string,
  label?: string,
): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  if (label !== undefined) made.setAttribute("aria-label", label);
  return made;
}

export class Workbench {
  private host: WorkbenchHost;
  private metaBar: HTMLDivElement;
  private centre: HTMLButtonElement;
  private toggles = new Map<string, HTMLButtonElement>();
  private gear: HTMLButtonElement;
  private body: HTMLDivElement;
  private sidebars = new Map<Sidebar, HTMLDivElement>();
  private resizers = new Map<Sidebar, HTMLDivElement>();
  private projectList: HTMLDivElement;
  private statusBar: HTMLDivElement;
  private statusLeft: HTMLDivElement;
  private statusRight: HTMLDivElement;
  private drawn = { regions: "", workspaces: "", status: "", files: "" };
  /** The file tree, at the top of the details sidebar. */
  readonly files: FileTree;
  /** The git panel, below it. */
  readonly git: GitPanel;
  /** The open pull requests on GitHub, below git (WORKSPACE 5.5.2). */
  readonly pulls: PullsPanel;
  /** The panes of the details sidebar, files first, and the lines between them. */
  private readonly detailsPanes: HTMLDivElement[];
  private readonly detailsDividers: HTMLDivElement[];
  /** The project whose shares of the height are drawn, and whether a line between panes is being dragged. */
  private splitProject: WorkspaceInfo | null = null;
  private splitting = false;
  private drawnSplit = "";
  /** The Linear panel, at the bottom while the project is connected to Linear (WORKSPACE 5.8). */
  readonly linear: LinearPanel;
  private readonly linearPane: HTMLDivElement;
  /** The outline, in the options sidebar. */
  readonly outline: Outline;
  /** How full the context of the conversation on show is, above the outline. */
  readonly context: ContextPanel;
  /** What the agents' commands still run, under the outline (ACP 32.4). */
  readonly background: BackgroundPanel;
  /** The agents' sign-ins and MCP servers, at the bottom of the options sidebar. */
  readonly connections: ConnectionsPanel;
  /** The outline's heading folds the outline under it (`view.toggle_outline`). */
  private readonly outlineToggle: HTMLButtonElement;
  private readonly outlineTwist: HTMLSpanElement;
  private readonly outlineBody: HTMLDivElement;
  private dragging: Sidebar | null = null;

  /** `main` is where the views go; `messages` is the message strip, which sits in the status bar. */
  constructor(
    root: HTMLElement,
    main: HTMLElement,
    messages: HTMLElement,
    host: WorkbenchHost,
  ) {
    this.host = host;

    // -- meta bar: the field that searches everything (doc/SEARCH.md), and a toggle for each region --
    this.metaBar = el("div", "rig-meta-bar", "Meta bar");
    this.metaBar.setAttribute("role", "toolbar");
    this.metaBar.classList.toggle("rig-own-title-bar", host.ownTitleBar);
    this.centre = el("button", "rig-meta-centre");
    this.centre.type = "button";
    this.centre.title =
      "Search everything: projects, files, buffers, commands, settings, help and keys";
    this.centre.setAttribute("aria-label", "Search everything");
    this.centre.addEventListener("click", () => host.command("apropos.search"));
    // It looks like a field: a magnifier and a placeholder.  The project's name
    // is in the window's title (doc/CONSISTENCY.md stage 3).
    const placeholder = el("span", "rig-meta-placeholder");
    placeholder.textContent = "Search everything";
    this.centre.append(
      symbolElement("search", "rig-meta-magnifier"),
      placeholder,
    );
    const toggles = el("div", "rig-meta-toggles");
    for (const [region, icon, title, command] of TOGGLES) {
      const button = el("button", "rig-meta-toggle", title);
      button.type = "button";
      button.append(toggleIcon(icon));
      button.title = title;
      button.dataset["region"] = region;
      button.addEventListener("click", () => host.command(command));
      this.toggles.set(region, button);
      toggles.append(button);
    }
    // The settings, by the gear every application puts them behind.
    this.gear = el("button", "rig-meta-settings", "Settings");
    this.gear.type = "button";
    this.gear.title = "Settings";
    this.gear.append(gearIcon());
    this.gear.addEventListener("click", () => {
      host.command(
        this.gear.classList.contains("rig-on")
          ? "settings.close"
          : "settings.open",
      );
    });
    toggles.append(this.gear);
    this.metaBar.append(el("div", "rig-meta-left"), this.centre, toggles);

    // -- the sidebars, each with an edge to drag --
    const project = el(
      "div",
      "rig-sidebar rig-project-sidebar",
      "Project sidebar",
    );
    project.setAttribute("role", "navigation");
    this.projectList = el("div", "rig-project-list");
    this.projectList.setAttribute("role", "listbox");
    this.projectList.setAttribute("aria-label", "Projects");
    // The button to add one sits in the heading, at its right, as a pane's buttons do.
    const add = el("button", "rig-pane-tool rig-project-add", "Add a project");
    add.type = "button";
    add.append(symbolElement("plus"));
    add.title = "Add a project";
    add.addEventListener("click", () => {
      void host.chooseDirectory().then((path) => {
        if (path) host.command("project.add", [path]);
      });
    });
    const projectHeading = this.heading("Projects");
    projectHeading.classList.add("rig-pane-heading");
    const projectTools = el("div", "rig-pane-tools");
    projectTools.append(add);
    projectHeading.append(projectTools);
    project.append(projectHeading, this.projectList);

    // The details sidebar: files, git below, the open pull requests below
    // that, and the Linear panel at the bottom, in shares of its height that
    // a drag of the lines between them changes (WORKSPACE 5.5.2).
    const details = el("div", "rig-sidebar rig-details-sidebar", "Details sidebar");
    details.setAttribute("role", "complementary");
    this.files = new FileTree({
      list: (workspace, directory) => host.listFiles(workspace, directory),
      command: (name, args) => host.command(name, args),
      contextMenu: (items) => host.contextMenu(items),
      reveal: (path) => host.reveal(path),
      folders: (workspace, open) => host.folders(workspace, open),
    });
    const files = el("div", "rig-details-pane rig-files-pane", "Files");
    const filesHeading = this.heading("Files");
    filesHeading.classList.add("rig-pane-heading");
    filesHeading.append(this.files.tools);
    const filesBody = el("div", "rig-pane-body");
    filesBody.append(this.files.element);
    files.append(filesHeading, filesBody);
    this.git = new GitPanel({
      command: (name, args) => host.command(name, args),
      refocus: () => host.refocus(),
      prompting: () => host.prompting(),
      folded: (workspace, sections) => host.gitFolded(workspace, sections),
      unfolded: (workspace, files) => host.gitUnfolded(workspace, files),
    });
    const git = el("div", "rig-details-pane rig-git-pane", "Git");
    const gitHeading = this.heading("Git");
    gitHeading.classList.add("rig-pane-heading");
    gitHeading.append(this.git.tools);
    const gitBody = el("div", "rig-pane-body");
    gitBody.append(this.git.element);
    git.append(gitHeading, gitBody);
    this.pulls = new PullsPanel({
      command: (name, args) => host.command(name, args),
      refocus: () => host.refocus(),
      prompting: () => host.prompting(),
      folded: (workspace, folded) => {
        host.pullsFolded(workspace, folded);
        this.drawSplit(this.splitProject); // folded, its room goes to the others at once
      },
    });
    this.linear = new LinearPanel({
      command: (name, args) => host.command(name, args),
      refocus: () => host.refocus(),
      prompting: () => host.prompting(),
    });
    this.linearPane = el("div", "rig-details-pane rig-linear-pane", "Linear");
    const linearHeading = this.heading("Linear");
    linearHeading.classList.add("rig-pane-heading");
    linearHeading.append(this.linear.tools);
    const linearBody = el("div", "rig-pane-body");
    linearBody.append(this.linear.element);
    this.linearPane.append(linearHeading, linearBody);
    this.detailsPanes = [files, git, this.pulls.element, this.linearPane];
    this.detailsDividers = [this.paneDivider(0), this.paneDivider(1), this.paneDivider(2)];
    const [belowFiles, belowGit, belowPulls] = this.detailsDividers as [HTMLDivElement, HTMLDivElement, HTMLDivElement];
    details.append(files, belowFiles, git, belowGit, this.pulls.element, belowPulls, this.linearPane);

    const options = el(
      "div",
      "rig-sidebar rig-options-sidebar",
      "Options sidebar",
    );
    options.setAttribute("role", "complementary");
    // Above the outline, while a conversation is on show: how full its context is (ACP 30.5).
    this.context = new ContextPanel(this.heading("Context"));
    // It holds the outline: the symbols of the buffer in the focused window (WORKSPACE 5.6).
    this.outline = new Outline({
      choose: (index, name) => host.outline(index, name),
      refocus: () => host.refocus(),
      command: (name) => host.command(name),
    });
    this.outlineBody = el("div", "rig-pane-body rig-outline-body");
    this.outlineBody.id = "rig-outline-body";
    this.outlineBody.append(this.outline.element);
    // Its heading has a twist at its left, as a row that folds has (INTERFACE X2):
    // a click on the heading folds the outline under it.  The button at its right
    // folds the rows at the top of the outline.
    const outlineHeading = el(
      "div",
      "rig-sidebar-heading rig-pane-heading rig-outline-heading",
    );
    this.outlineToggle = el("button", "rig-outline-toggle");
    this.outlineToggle.type = "button";
    this.outlineToggle.setAttribute("aria-controls", this.outlineBody.id);
    this.outlineTwist = el("span", "rig-outline-twist");
    this.outlineToggle.append(
      this.outlineTwist,
      el("span", "rig-outline-title"),
    );
    (this.outlineToggle.lastChild as HTMLSpanElement).textContent = "Outline";
    this.outlineToggle.addEventListener("click", () =>
      host.command("view.toggle_outline"),
    );
    outlineHeading.append(this.outlineToggle, this.outline.tools);
    // Under the outline, while an agent's session is alive: its background tasks (ACP 32.4).
    this.background = new BackgroundPanel({
      command: (name, args) => host.command(name, args),
    });
    // At the bottom: the sign-ins and MCP servers of the project's agents (WORKSPACE 5.6).
    this.connections = new ConnectionsPanel(
      this.heading("Connections"),
      (name, args) => host.command(name, args),
    );
    options.append(
      this.context.element,
      outlineHeading,
      this.outlineBody,
      this.background.element,
      this.connections.element,
    );
    this.drawOutlineFolded(false);

    this.sidebars
      .set("project", project)
      .set("details", details)
      .set("options", options);
    for (const name of SIDEBARS) this.resizers.set(name, this.resizer(name));

    main.classList.add("rig-main-area");
    this.body = el("div", "rig-body");
    this.body.append(
      project,
      this.resizers.get("project") as HTMLDivElement,
      details,
      this.resizers.get("details") as HTMLDivElement,
      main,
      this.resizers.get("options") as HTMLDivElement,
      options,
    );

    // -- status bar: the frame at the left, messages, the focused window at the right --
    this.statusBar = el("div", "rig-status-bar", "Status bar");
    this.statusLeft = el("div", "rig-status-items rig-status-left");
    this.statusRight = el("div", "rig-status-items rig-status-right");
    this.statusBar.append(this.statusLeft, messages, this.statusRight);

    root.replaceChildren(this.metaBar, this.body, this.statusBar);

    // A click on any of this takes the browser's focus from the element the
    // text is typed into, and with it the input method.  Nothing here is
    // typed into, so the focus goes straight back.
    for (const region of [
      this.metaBar,
      project,
      details,
      options,
      this.statusBar,
    ]) {
      region.addEventListener("mouseup", (event) => {
        // The one thing here that is typed into keeps the keyboard it was given.
        if (!(event.target instanceof HTMLTextAreaElement)) host.refocus();
      });
      region.addEventListener("dragend", () => host.refocus());
    }
  }

  private heading(text: string): HTMLDivElement {
    const heading = el("div", "rig-sidebar-heading");
    heading.textContent = text;
    return heading;
  }

  /** The edge of a sidebar: drag it to change the sidebar's width. */
  private resizer(name: Sidebar): HTMLDivElement {
    const bar = el("div", "rig-sidebar-resizer");
    bar.setAttribute("role", "separator");
    bar.setAttribute("aria-orientation", "vertical");
    bar.dataset["region"] = name;
    bar.addEventListener("pointerdown", (event) => {
      const sidebar = this.sidebars.get(name) as HTMLDivElement;
      // The sidebar's own font size: its width is set in its own ems.
      const em = parseFloat(getComputedStyle(sidebar).fontSize) || 14;
      const startX = event.clientX;
      const startWidth = sidebar.getBoundingClientRect().width;
      const sign = name === "options" ? -1 : 1; // the options sidebar grows to the left
      let width = startWidth;
      this.dragging = name;
      bar.setPointerCapture(event.pointerId);
      let moved = false;
      const move = (e: PointerEvent) => {
        moved = true;
        width = Math.max(
          6 * em,
          Math.min(60 * em, startWidth + sign * (e.clientX - startX)),
        );
        sidebar.style.width = `${width / em}em`;
      };
      const finish = (e: PointerEvent) => {
        bar.removeEventListener("pointermove", move);
        bar.removeEventListener("pointerup", finish);
        bar.removeEventListener("pointercancel", finish);
        this.dragging = null;
        if (e.type === "pointercancel") {
          // Called off: the width is what the engine last said.
          this.drawn.regions = "";
          this.host.refocus();
          return;
        }
        // The engine keeps the width; it comes back in `regions`.  A press
        // and release with no movement is not a resize.
        if (moved)
          this.host.region(name, null, Math.round((width / em) * 100) / 100);
      };
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", finish);
      bar.addEventListener("pointercancel", finish);
      event.preventDefault();
    });
    return bar;
  }

  /** Bring the regions into line with what the engine last said. */
  update(frame: FrameModel): void {
    this.updateRegions(frame.regions);
    this.gear.classList.toggle("rig-on", frame.settings !== null);
    this.gear.setAttribute("aria-pressed", String(frame.settings !== null));
    this.updateWorkspaces(frame.workspaces);
    this.updateStatus(frame.statusLeft, frame.statusRight);
    this.updateFiles(frame);
    const current = frame.workspaces.find((w) => w.current) ?? null;
    this.git.update(frame.git, current);
    this.pulls.update(frame.pulls, current);
    // Shown only while the project names a Linear team: the engine says null otherwise.
    this.linearPane.hidden = frame.linear === null;
    this.linear.update(frame.linear, current?.root ?? null);
    this.drawSplit(current);
    // The row that holds the cursor is marked from the cursor's line in the outlined window.
    const outlined =
      frame.outline === null ? undefined : frame.views.get(frame.outline.view);
    this.outline.update(
      frame.outline,
      outlined?.selections[outlined.primary]?.[2] ?? 0,
    );
    this.context.update(frame.context);
    this.background.update(frame.background);
    this.connections.update(frame.connections);
  }

  /** The file tree shows the current project, and reads it again when told it is stale. */
  private updateFiles(frame: FrameModel): void {
    const current = frame.workspaces.find((w) => w.current) ?? null;
    this.files.setWorkspace(current);
    const key = `${frame.resets}:${frame.filesChanged}`;
    if (key === this.drawn.files) return;
    const first = this.drawn.files === "";
    this.drawn.files = key;
    if (!first) this.files.refresh();
  }

  /** Give the keyboard to the file tree (`view.focus_files`). */
  focusFiles(): void {
    this.git.setActive(false);
    this.pulls.setActive(false);
    this.linear.setActive(false);
    this.files.setActive(true);
  }

  /** Give the keyboard to the git panel (`view.focus_git`). */
  focusGit(): void {
    this.files.setActive(false);
    this.pulls.setActive(false);
    this.linear.setActive(false);
    this.git.setActive(true);
  }

  /** Give the keyboard to the Linear panel (`view.focus_linear`). */
  focusLinear(): void {
    this.files.setActive(false);
    this.git.setActive(false);
    this.pulls.setActive(false);
    this.outline.setActive(false);
    this.linear.setActive(true);
  }

  /** Give the keyboard to the outline (`view.focus_outline`). */
  focusOutline(): void {
    this.files.setActive(false);
    this.git.setActive(false);
    this.pulls.setActive(false);
    this.linear.setActive(false);
    this.outline.setActive(true);
  }

  /** Give the keyboard to the pane of pull requests (`view.focus_pulls`). */
  focusPulls(): void {
    this.files.setActive(false);
    this.git.setActive(false);
    this.linear.setActive(false);
    this.outline.setActive(false);
    this.pulls.setActive(true);
  }

  /** The panes of the details sidebar in their shares of its height, as the engine keeps them for the project. */
  private drawSplit(project: WorkspaceInfo | null): void {
    this.splitProject = project;
    if (this.splitting) return;
    this.applyShares(sharesOf(project?.details_split));
  }

  private applyShares(shares: number[]): void {
    // Drawn on every redraw: the styles are set only when something changed.
    const linearShown = !this.linearPane.hidden;
    const key = JSON.stringify([shares, this.pulls.shown, this.pulls.folded, linearShown]);
    if (key === this.drawnSplit) return;
    this.drawnSplit = key;
    const [files, git, pulls, linear] = this.detailsPanes as [HTMLDivElement, HTMLDivElement, HTMLDivElement, HTMLDivElement];
    files.style.flexGrow = String(shares[0]);
    git.style.flexGrow = String(shares[1]);
    // Folded, the pane is its heading alone, and the others share the rest.
    pulls.style.flexGrow = this.pulls.folded ? "0" : String(shares[2]);
    linear.style.flexGrow = String(shares[3]);
    const [, belowGit, belowPulls] = this.detailsDividers as [HTMLDivElement, HTMLDivElement, HTMLDivElement];
    belowGit.hidden = !this.pulls.shown;
    belowGit.classList.toggle("rig-fixed", this.pulls.folded);
    belowPulls.hidden = !linearShown;
  }

  /** Whether the details sidebar's pane at INDEX takes a share of the height: it is shown and not folded. */
  private takesHeight(index: number): boolean {
    if (index === 2) return this.pulls.shown && !this.pulls.folded;
    return !(this.detailsPanes[index]?.hidden ?? true);
  }

  /**
   * The line below the pane at index LINE: drag it to move height between
   * the nearest panes above and below it that take height.
   */
  private paneDivider(line: number): HTMLDivElement {
    const bar = el("div", "rig-pane-divider");
    bar.setAttribute("role", "separator");
    bar.setAttribute("aria-orientation", "horizontal");
    bar.addEventListener("pointerdown", (event) => {
      const project = this.splitProject;
      if (project === null || bar.classList.contains("rig-fixed")) return;
      let above = line;
      while (above > 0 && !this.takesHeight(above)) above -= 1;
      let below = line + 1;
      while (below < this.detailsPanes.length - 1 && !this.takesHeight(below)) below += 1;
      const heights = this.detailsPanes.map((pane) => pane.getBoundingClientRect().height);
      const start = sharesOf(project.details_split);
      const em = parseFloat(getComputedStyle(bar).fontSize) || 14;
      const least = 4.5 * em; // a pane keeps its heading and two lines
      const startY = event.clientY;
      let shares = start;
      let moved = false;
      this.splitting = true;
      bar.setPointerCapture(event.pointerId);
      const move = (e: PointerEvent) => {
        moved = true;
        shares = dragShares(start, heights, above, below, e.clientY - startY, least);
        this.applyShares(shares);
      };
      const finish = (e: PointerEvent) => {
        bar.removeEventListener("pointermove", move);
        bar.removeEventListener("pointerup", finish);
        bar.removeEventListener("pointercancel", finish);
        this.splitting = false;
        // The engine keeps the shares; they come back in `workspaces`.
        if (e.type !== "pointercancel" && moved) this.host.detailsSplit(project.id, shares);
        else this.drawSplit(this.splitProject);
        this.host.refocus();
      };
      bar.addEventListener("pointermove", move);
      bar.addEventListener("pointerup", finish);
      bar.addEventListener("pointercancel", finish);
      event.preventDefault();
    });
    return bar;
  }

  private updateRegions(regions: Record<string, RegionState>): void {
    const key = JSON.stringify(regions);
    if (key === this.drawn.regions) return;
    this.drawn.regions = key;
    const shown = (name: string) => regions[name]?.shown === true;
    this.metaBar.hidden = !shown("meta");
    for (const name of SIDEBARS) {
      const sidebar = this.sidebars.get(name) as HTMLDivElement;
      sidebar.hidden = !shown(name);
      (this.resizers.get(name) as HTMLDivElement).hidden = !shown(name);
      const width = regions[name]?.width;
      if (typeof width === "number" && this.dragging !== name)
        sidebar.style.width = `${width}em`;
    }
    this.drawOutlineFolded(regions["options"]?.outline_folded === true);
    // With the status bar hidden its strip is still where messages are shown.
    this.statusBar.classList.toggle("rig-status-plain", !shown("status"));
    for (const [region, button] of this.toggles) {
      button.classList.toggle("rig-on", shown(region));
      button.setAttribute("aria-pressed", shown(region) ? "true" : "false");
    }
  }

  /** The outline folded under its heading, or not: its rows and its button go with it. */
  private drawOutlineFolded(folded: boolean): void {
    this.outlineTwist.textContent = folded ? "▸" : "▾";
    this.outlineToggle.setAttribute("aria-expanded", folded ? "false" : "true");
    this.outlineToggle.title = folded
      ? "Unfold the outline"
      : "Fold the outline";
    this.outlineBody.hidden = folded;
    this.outline.tools.hidden = folded;
  }

  private updateWorkspaces(workspaces: WorkspaceInfo[]): void {
    const key = JSON.stringify(workspaces);
    if (key === this.drawn.workspaces) return;
    this.drawn.workspaces = key;
    // In the engine's order: `~/.rig`, then the others by name (WORKSPACE 5.3).
    const rows = workspaces.map((workspace) => {
      const row = el(
        "div",
        workspace.current ? "rig-project rig-current" : "rig-project",
      );
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", workspace.current ? "true" : "false");
      row.dataset["id"] = String(workspace.id);
      row.title = workspace.root ?? "";
      const name = el("span", "rig-project-name");
      name.textContent = workspace.name;
      row.append(name);
      // The dot of unsaved buffers.  A row without one has no empty element
      // in its place, which would put a second gap before the number.
      if (workspace.unsaved > 0) {
        const mark = el("span", "rig-project-unsaved");
        mark.textContent = "●";
        mark.title = `${workspace.unsaved} unsaved`;
        row.append(mark);
      }
      // How many of its sessions with agents wait for the user, at the right
      // of the row (doc/SUPERVISION.md 8).  A project with none has no number.
      const count = waitingText(workspace.waiting);
      if (count !== "") {
        const waiting = el("span", "rig-project-waiting");
        waiting.textContent = count;
        waiting.title = waitingTitle(workspace.waiting);
        row.append(waiting);
      }
      row.addEventListener("click", () =>
        this.host.command("project.switch", [workspace.id]),
      );
      if (workspace.meta) row.classList.add("rig-project-meta");
      if (workspace.root !== null && !workspace.meta) {
        const root = workspace.root;
        row.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          const items = [
            { id: "rename", label: "Rename…" },
            { id: "reveal", label: "Reveal in File Manager" },
            { id: "remove", label: "Remove from the List" },
          ];
          void this.host.contextMenu(items).then((chosen) => {
            if (chosen === "rename")
              this.host.command("project.rename", [workspace.id]);
            else if (chosen === "remove")
              this.host.command("project.remove", [workspace.id]);
            else if (chosen === "reveal") this.host.reveal(root);
          });
        });
      }
      // Under it, a row for each of its open buffers: a click shows that buffer.
      const group = el("div", "rig-project-group");
      group.setAttribute("role", "group");
      group.append(row);
      for (const buffer of workspace.buffers ?? []) {
        // Its name is styled by its state, as its tab is: not saved, and what git says of its file.
        const item = el(
          "div",
          "rig-project-buffer" +
            (buffer.active ? " rig-active" : "") +
            (buffer.modified ? " rig-unsaved" : "") +
            (buffer.git ? ` rig-git-${buffer.git}` : "") +
            (buffer.kind === "agent" ? " rig-agent-buffer" : ""),
        );
        item.setAttribute("role", "option");
        item.setAttribute("aria-selected", buffer.active ? "true" : "false");
        item.dataset["buffer"] = buffer.name;
        item.title = buffer.path ?? buffer.name;
        const label = el("span", "rig-project-buffer-name rig-buffer-name");
        // What its tab says (a conversation's title); its own name is the tooltip.
        label.textContent = buffer.title ?? buffer.name; // text, never markup
        const dot = el("span", "rig-project-unsaved");
        dot.textContent = buffer.modified ? "●" : "";
        if (buffer.modified) dot.title = "Not saved";
        // A conversation has the agent's sign before its name, and keeps the accent's colour.
        if (buffer.kind === "agent")
          item.append(symbolElement("conversation", "rig-agent-icon"));
        item.append(label, dot);
        // Buffer names are the engine's own and distinct; it shows the buffer in its project.
        item.addEventListener("click", () =>
          this.host.command("buffers.switch", [buffer.name]),
        );
        group.append(item);
      }
      return group;
    });
    this.projectList.replaceChildren(...rows);
  }

  private updateStatus(left: StatusItem[], right: StatusItem[]): void {
    const key = JSON.stringify([left, right]);
    if (key === this.drawn.status) return;
    this.drawn.status = key;
    const draw = (items: StatusItem[], side: "left" | "right") =>
      items.map((item, index) => {
        const command = item.command;
        const made = el(
          command ? "button" : "span",
          command ? "rig-status-item rig-status-button" : "rig-status-item",
        );
        const icon = item.icon ? STATUS_ICONS[item.icon] : undefined;
        if (icon) {
          // A picture in place of the text: in colour if on, greyed if not.
          made.append(icon());
          made.classList.add(
            "rig-status-pictured",
            item.on ? "rig-on" : "rig-off",
          );
          made.dataset.icon = item.icon;
          made.setAttribute("aria-label", item.title || item.text);
          if (command) made.setAttribute("aria-pressed", String(!!item.on));
        } else {
          made.textContent = item.text; // text, never markup
        }
        if (item.title) made.title = item.title;
        // An item in a face of its own: the stylesheet has its colour.
        if (item.face) made.dataset.face = item.face;
        if (command) {
          (made as HTMLButtonElement).type = "button";
          // The engine is told which item, and runs what it put there, in the view it describes.
          made.addEventListener("click", () =>
            this.host.statusItem(side, index),
          );
        }
        return made;
      });
    this.statusLeft.replaceChildren(...draw(left, "left"));
    this.statusRight.replaceChildren(...draw(right, "right"));
  }

  /** The engine rang the bell: the status bar flashes, where a message would be read. */
  flash(): void {
    this.statusBar.classList.remove("rig-bell");
    void this.statusBar.offsetWidth; // so that a second bell starts the flash again
    this.statusBar.classList.add("rig-bell");
  }

  /** What is drawn, for tests: where each region is, and what the lists hold. */
  snapshot(): Record<string, unknown> {
    const rect = (element: Element) => {
      const r = element.getBoundingClientRect();
      return [
        Math.round(r.left),
        Math.round(r.top),
        Math.round(r.width),
        Math.round(r.height),
      ];
    };
    const where = (element: HTMLElement) =>
      element.hidden ? null : rect(element);
    // How a name is drawn: what a test compares between a row here and its tab.
    const look = (element: Element | null) => {
      if (!element) return null;
      const style = getComputedStyle(element);
      return {
        color: style.color,
        italic: style.fontStyle === "italic",
        family: style.fontFamily,
        size: style.fontSize,
      };
    };
    return {
      meta: where(this.metaBar),
      project: where(this.sidebars.get("project") as HTMLElement),
      details: where(this.sidebars.get("details") as HTMLElement),
      options: where(this.sidebars.get("options") as HTMLElement),
      status: rect(this.statusBar),
      statusPlain: this.statusBar.classList.contains("rig-status-plain"),
      files: rect(this.body.querySelector(".rig-files-pane") as Element),
      git: rect(this.body.querySelector(".rig-git-pane") as Element),
      pulls: rect(this.pulls.element),
      pullsPanel: this.pulls.snapshot(),
      linear: rect(this.linearPane),
      linearPanel: this.linear.snapshot(),
      tree: this.files.snapshot(),
      gitPanel: this.git.snapshot(),
      outline: this.outline.snapshot(),
      outlineHeading: (() => {
        const r = this.outlineToggle.getBoundingClientRect();
        return {
          twist: this.outlineTwist.textContent,
          expanded: this.outlineToggle.getAttribute("aria-expanded"),
          bodyHidden: this.outlineBody.hidden,
          toolsHidden: this.outline.tools.hidden,
          at: [r.left + r.width / 2, r.top + r.height / 2],
          size: [r.width, r.height],
        };
      })(),
      context: this.context.snapshot(),
      background: this.background.snapshot(),
      centre: this.centre.textContent,
      toggles: Object.fromEntries(
        [...this.toggles].map(([name, button]) => [
          name,
          button.classList.contains("rig-on"),
        ]),
      ),
      projects: [...this.projectList.querySelectorAll(".rig-project")].map(
        (row) => ({
          name: row.querySelector(".rig-project-name")?.textContent ?? "",
          weight: Number(
            getComputedStyle(row.querySelector(".rig-project-name") as Element)
              .fontWeight,
          ),
          current: row.classList.contains("rig-current"),
          unsaved:
            (row.querySelector(".rig-project-unsaved")?.textContent ?? "") !==
            "",
          // The number of its sessions that wait, as it is drawn, and where: null for a row with none.
          waiting: ((count: Element | null) =>
            count
              ? {
                  text: count.textContent ?? "",
                  colour: getComputedStyle(count).color,
                  rect: rect(count),
                }
              : null)(row.querySelector(".rig-project-waiting")),
          rect: rect(row),
          buffers: [
            ...(row.parentElement?.querySelectorAll(".rig-project-buffer") ??
              []),
          ].map((item) => ({
            name:
              item.querySelector(".rig-project-buffer-name")?.textContent ?? "",
            look: look(item.querySelector(".rig-buffer-name")),
            active: item.classList.contains("rig-active"),
            modified:
              (item.querySelector(".rig-project-unsaved")?.textContent ??
                "") !== "",
            rect: rect(item),
          })),
        }),
      ),
      statusLeft: [...this.statusLeft.children].map((item) => item.textContent),
      statusRight: [...this.statusRight.children].map(
        (item) => item.textContent,
      ),
      // The items drawn as pictures: which, whether in colour, and whether a click does anything.
      statusIcons: [
        ...this.statusBar.querySelectorAll<HTMLElement>(".rig-status-pictured"),
      ].map((item) => ({
        icon: item.dataset.icon ?? "",
        on: item.classList.contains("rig-on"),
        button: item.tagName === "BUTTON",
        title: item.title,
        colour: getComputedStyle(item).color,
        opacity: Number(getComputedStyle(item).opacity),
        rect: rect(item),
      })),
    };
  }
}
