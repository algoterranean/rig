// The pane of pull requests (WORKSPACE.md 5.5.2): the lowest pane of the
// details sidebar, below the git panel.  It lists what the engine last said
// of the project's open pull requests on GitHub; a line opens its page in
// the browser through `pulls.open`.  What a line says and what a key does
// is `pulllines.ts`.

import { type Pull, type PullInfo, pointAfter, pullCount, pullKey, pullLabel } from "./pulllines.ts";
import { symbolElement } from "./icons.ts";

export type { PullInfo } from "./pulllines.ts";

export interface PullsPanelHost {
  command(name: string, args?: (string | number | boolean | null)[]): void;
  /** Give the keyboard back to the text. */
  refocus(): void;
  /** Whether the engine is asking something: the keys are then the answer's. */
  prompting(): boolean;
  /** The pane of a project was folded or unfolded, for the engine to keep. */
  folded(workspace: number, folded: boolean): void;
}

/** The project the pane is about: the engine's id for it, and whether it kept the pane folded. */
export interface PullsProject {
  id: number;
  pulls_folded?: boolean;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text?: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  if (text !== undefined) made.textContent = text; // text, never markup
  return made;
}

export class PullsPanel {
  /** The whole pane: its heading and its body. */
  readonly element: HTMLDivElement;
  /** Whether the pane has the keyboard: bare keys are then its own. */
  active = false;
  private host: PullsPanelHost;
  private toggle: HTMLButtonElement;
  private twist: HTMLSpanElement;
  private count: HTMLSpanElement;
  private tools: HTMLDivElement;
  private body: HTMLDivElement;
  private hint: HTMLDivElement;
  private list: HTMLDivElement;
  private info: PullInfo | null = null;
  private project: PullsProject | null = null;
  private pulls: Pull[] = [];
  private rows: HTMLElement[] = [];
  // The line the keys are about, by its number, and where it was.
  private point: number | null = null;
  private pointIndex = 0;
  // Folded or not as the user last said, until the engine says it back.
  private foldedHere: { id: number; folded: boolean } | null = null;
  private drawn = "";

  constructor(host: PullsPanelHost) {
    this.host = host;
    this.element = el("div", "rig-details-pane rig-pulls-pane");
    this.element.setAttribute("aria-label", "Pull requests");
    this.body = el("div", "rig-pane-body rig-pulls-body");
    this.body.id = "rig-pulls-body";
    // The heading folds the pane, as a row that folds does (INTERFACE X2).
    const heading = el("div", "rig-sidebar-heading rig-pane-heading rig-pulls-heading");
    this.toggle = el("button", "rig-pulls-toggle");
    this.toggle.type = "button";
    this.toggle.setAttribute("aria-controls", this.body.id);
    this.twist = el("span", "rig-pulls-twist");
    this.count = el("span", "rig-pulls-count");
    this.toggle.append(this.twist, el("span", "rig-pulls-title", "Pull requests"), this.count);
    this.toggle.addEventListener("click", () => {
      this.fold(!this.folded);
      host.refocus();
    });
    this.tools = el("div", "rig-pane-tools");
    const refresh = el("button", "rig-pane-tool");
    refresh.type = "button";
    refresh.append(symbolElement("refresh"));
    refresh.title = "Ask GitHub again";
    refresh.setAttribute("aria-label", refresh.title);
    refresh.addEventListener("click", () => {
      host.command("pulls.refresh", []);
      host.refocus();
    });
    this.tools.append(refresh);
    heading.append(this.toggle, this.tools);

    this.hint = el("div", "rig-pane-hint");
    this.list = el("div", "rig-pulls-list");
    this.list.setAttribute("role", "listbox");
    this.list.setAttribute("aria-label", "Open pull requests");
    this.body.append(this.hint, this.list);
    this.body.addEventListener("click", (event) => {
      const row = (event.target as Element).closest<HTMLElement>(".rig-pulls-line");
      const index = row ? this.rows.indexOf(row) : -1;
      const pull = this.pulls[index];
      if (pull === undefined) return;
      this.setPoint(index);
      this.setActive(true); // a click in the pane gives it the keyboard
      host.command("pulls.open", [pull.number]);
    });
    this.element.append(heading, this.body);
    this.update(null, null);
  }

  /** Whether the pane is folded to its heading. */
  get folded(): boolean {
    const id = this.project?.id ?? null;
    if (this.foldedHere !== null && this.foldedHere.id === id) return this.foldedHere.folded;
    return this.project?.pulls_folded === true;
  }

  /** Whether the pane is drawn at all: only for a project with a remote on GitHub. */
  get shown(): boolean {
    return this.info !== null;
  }

  /** Show the pull requests as the engine last described them (null: the project has no remote on GitHub). */
  update(info: PullInfo | null, project: PullsProject | null): void {
    if (project?.id !== this.project?.id) {
      this.point = null;
      this.pointIndex = 0;
    }
    this.project = project;
    // The engine has the fold now: what was said here is no longer needed.
    if (this.foldedHere !== null && project !== null && this.foldedHere.id === project.id && this.foldedHere.folded === (project.pulls_folded === true)) {
      this.foldedHere = null;
    }
    const key = JSON.stringify([info, project?.id ?? null, this.folded]);
    if (key === this.drawn) return;
    this.drawn = key;
    this.info = info;
    this.render();
  }

  private fold(folded: boolean): void {
    const project = this.project;
    if (project === null) return;
    this.foldedHere = { id: project.id, folded };
    this.host.folded(project.id, folded);
    this.drawn = "";
    this.update(this.info, project);
  }

  private render(): void {
    const info = this.info;
    const folded = this.folded;
    this.element.hidden = info === null;
    this.element.classList.toggle("rig-folded", folded);
    this.twist.textContent = folded ? "▸" : "▾";
    this.toggle.setAttribute("aria-expanded", folded ? "false" : "true");
    this.toggle.title = folded ? "Unfold the pull requests" : "Fold the pull requests";
    const count = pullCount(info);
    this.count.textContent = count === "" ? "" : `(${count})`;
    this.body.hidden = folded;
    this.tools.hidden = folded;
    this.pulls = info?.pulls ?? [];
    this.hint.textContent = info?.message ?? "";
    this.hint.hidden = info === null || info.message === null;
    this.point = this.pulls.length > 0 ? (this.pulls[pointAfter(this.pulls, this.point, this.pointIndex)] as Pull).number : null;
    this.pointIndex = Math.max(
      0,
      this.pulls.findIndex((pull) => pull.number === this.point),
    );
    this.rows = this.pulls.map((pull) => this.line(pull));
    this.list.replaceChildren(...this.rows);
    if (info === null || folded || this.pulls.length === 0) this.setActive(false);
    this.markPoint();
  }

  private line(pull: Pull): HTMLElement {
    const label = pullLabel(pull);
    const row = el("div", pull.current ? "rig-pulls-line rig-current" : "rig-pulls-line");
    row.setAttribute("role", "option");
    if (pull.current) row.setAttribute("aria-current", "true");
    // The whole title in the tooltip and in the accessible name (INTERFACE T6).
    row.title = `${label.number} ${pull.title}`;
    row.setAttribute("aria-label", [label.number, label.draft, pull.title].filter((part) => part !== null).join(" "));
    row.append(el("span", "rig-pulls-number", label.number));
    if (label.draft !== null) row.append(el("span", "rig-pulls-draft", label.draft));
    row.append(el("span", "rig-pulls-name", label.title));
    return row;
  }

  // -- the keyboard -----------------------------------------------------------------

  /** Give the pane the keyboard, or take it away. */
  setActive(active: boolean): void {
    this.active = active && this.info !== null && !this.folded && this.pulls.length > 0;
    this.markPoint();
    if (this.active) this.rows[this.pointIndex]?.scrollIntoView({ block: "nearest" });
  }

  private setPoint(index: number): void {
    const pull = this.pulls[index];
    if (pull === undefined) return;
    this.point = pull.number;
    this.pointIndex = index;
    this.markPoint();
    this.rows[index]?.scrollIntoView({ block: "nearest" });
  }

  private markPoint(): void {
    this.list.classList.toggle("rig-keyboard", this.active);
    this.rows.forEach((row, index) => {
      const here = index === this.pointIndex && this.point !== null;
      row.classList.toggle("rig-point", here);
      row.setAttribute("aria-selected", String(here));
    });
  }

  /**
   * A key pressed while the pane has the keyboard.  True if it was the
   * pane's; false hands it on to the engine.
   */
  key(event: KeyboardEvent): boolean {
    if (!this.active) return false;
    if (this.host.prompting()) return false;
    if (event.ctrlKey || event.metaKey || event.altKey) {
      // A command for the editor: it gets the key, and the keyboard with it.
      this.setActive(false);
      return false;
    }
    const action = pullKey(event.key, this.pulls, this.pointIndex);
    switch (action.kind) {
      case "move":
        this.setPoint(action.to);
        break;
      case "open":
        this.host.command("pulls.open", [action.number]);
        break;
      case "refresh":
        this.host.command("pulls.refresh", []);
        break;
      case "fold":
        this.fold(true);
        this.host.refocus();
        break;
      case "leave":
        this.setActive(false);
        break;
      case "none":
        break;
    }
    return true;
  }

  /** What is drawn, for tests. */
  snapshot(): Record<string, unknown> {
    const style = (element: Element | null | undefined) => (element ? getComputedStyle(element) : null);
    const first = this.rows[0];
    return {
      shown: !this.element.hidden,
      folded: this.folded,
      active: this.active,
      count: this.count.textContent,
      message: this.hint.hidden ? null : this.hint.textContent,
      point: this.point,
      lines: this.rows.map((row) => ({
        text: row.textContent,
        current: row.classList.contains("rig-current"),
        draft: row.querySelector(".rig-pulls-draft") !== null,
        height: row.getBoundingClientRect().height,
      })),
      numberColor: style(first?.querySelector(".rig-pulls-number"))?.color ?? null,
      titleColor: style(first?.querySelector(".rig-pulls-name"))?.color ?? null,
    };
  }
}
