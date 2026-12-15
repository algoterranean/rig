// The Linear panel (WORKSPACE.md section 5.8): the third pane of the details
// sidebar, below the git panel, while the project is connected to Linear.
// It lists the open tickets of the project's Linear team in sections, one for
// each state.  What it shows is what the engine last said; what it does is a
// command sent to the engine.  Which lines there are, and what a key does on
// each, is `linearlines.ts`.

import { type Action, type LinearInfo, type Line, URGENT, leftAction, openAction, pointAfter, rightAction, tabAction, ticketTitle, visibleLines } from "./linearlines.ts";
import { symbolElement } from "./icons.ts";

export type { LinearInfo } from "./linearlines.ts";

export interface LinearPanelHost {
  command(name: string, args?: (string | number | boolean | null)[]): void;
  /** Give the keyboard back to the text. */
  refocus(): void;
  /** Whether the engine is asking something: the keys are then the answer's. */
  prompting(): boolean;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text?: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  if (text !== undefined) made.textContent = text; // text, never markup
  return made;
}

export class LinearPanel {
  /** What goes beside the pane's heading: the button that reads the tickets again. */
  readonly tools: HTMLDivElement;
  /** The panel itself, which fills the pane's body. */
  readonly element: HTMLDivElement;
  /** Whether the panel has the keyboard: bare keys are then its own. */
  active = false;
  private host: LinearPanelHost;
  private refreshButton: HTMLButtonElement;
  private hint: HTMLDivElement;
  private hintText: HTMLDivElement;
  private hintButton: HTMLButtonElement;
  private list: HTMLDivElement;
  private info: LinearInfo | null = null;
  private project: string | null = null;
  private lines: Line[] = [];
  private lineEls = new Map<string, HTMLElement>();
  private point: string | null = null;
  private pointIndex = 0;
  // The folded sections of each project seen, by its root: kept for the session.
  private foldedBy = new Map<string, Set<string>>();
  private drawn = "";

  constructor(host: LinearPanelHost) {
    this.host = host;
    this.tools = el("div", "rig-pane-tools");
    this.refreshButton = el("button", "rig-pane-tool");
    this.refreshButton.type = "button";
    this.refreshButton.append(symbolElement("refresh"));
    this.refreshButton.addEventListener("click", () => {
      host.command("linear.refresh");
      host.refocus();
    });
    this.tools.append(this.refreshButton);

    this.element = el("div", "rig-linear-panel");
    this.hint = el("div", "rig-pane-hint rig-linear-hint");
    this.hint.setAttribute("role", "status");
    this.hintText = el("div", "rig-linear-hint-text");
    this.hintButton = el("button", "rig-linear-hint-button");
    this.hintButton.type = "button";
    this.hintButton.addEventListener("click", () => {
      const action = this.info?.action;
      if (action) host.command(action.command, action.args);
      host.refocus();
    });
    this.hint.append(this.hintText, this.hintButton);
    this.list = el("div", "rig-linear-list");
    this.list.setAttribute("role", "tree");
    this.list.setAttribute("aria-label", "Linear tickets");
    this.element.append(this.hint, this.list);
    this.element.addEventListener("click", (event) => {
      const row = (event.target as Element).closest<HTMLElement>(".rig-linear-line");
      const line = row ? this.lines.find((candidate) => candidate.id === row.dataset["id"]) : undefined;
      if (!line) return;
      this.setPoint(line.id);
      this.setActive(true); // a click in the panel gives it the keyboard
      this.run(openAction(line));
    });
    this.update(null, null);
  }

  private get folded(): Set<string> {
    const key = this.project ?? "";
    let set = this.foldedBy.get(key);
    if (!set) {
      set = new Set();
      this.foldedBy.set(key, set);
    }
    return set;
  }

  /** Show the tickets as the engine last described them, for the project at ROOT. */
  update(info: LinearInfo | null, root: string | null): void {
    if (root !== this.project) this.point = null;
    this.project = root;
    const key = JSON.stringify([info, root, [...this.folded].sort()]);
    if (key === this.drawn) return;
    this.drawn = key;
    this.info = info;
    this.render();
  }

  private render(): void {
    const info = this.info;
    const reading = info?.reading === true;
    this.refreshButton.disabled = reading;
    this.refreshButton.title = reading ? "Reading the tickets" : "Read the tickets again";
    this.refreshButton.setAttribute("aria-label", this.refreshButton.title);
    this.hint.hidden = !info?.hint;
    this.hintText.textContent = info?.hint ?? "";
    this.hintButton.hidden = !info?.action;
    this.hintButton.textContent = info?.action?.label ?? "";
    this.lineEls.clear();
    const groups = info?.groups ?? [];
    this.list.hidden = groups.length === 0;
    const folded = this.folded;
    this.lines = visibleLines(groups, folded);
    this.point = pointAfter(this.lines, this.point, this.pointIndex);
    this.pointIndex = Math.max(
      0,
      this.lines.findIndex((line) => line.id === this.point),
    );
    this.list.replaceChildren(
      ...groups.map((group) => {
        const box = el("div", "rig-linear-section");
        box.setAttribute("role", "group");
        const lines = this.lines.filter((line) => line.section === `state:${group.name}`);
        box.dataset["section"] = group.name;
        box.append(...lines.map((line) => this.line(line, folded)));
        return box;
      }),
    );
    if (this.lines.length === 0) this.setActive(false);
    this.markPoint();
  }

  private line(line: Line, folded: ReadonlySet<string>): HTMLElement {
    const row = el("div", `rig-linear-line rig-linear-${line.kind}`);
    row.dataset["id"] = line.id;
    row.id = domId(line.id);
    row.setAttribute("role", "treeitem");
    if (line.kind === "heading") {
      const closed = folded.has(line.section);
      row.setAttribute("aria-expanded", String(!closed));
      row.append(el("span", "rig-linear-twist", closed ? "▸" : "▾"), el("span", "rig-linear-state", line.title), el("span", "rig-linear-count", ` ${line.count}`));
    } else {
      const ticket = line.ticket;
      row.title = ticketTitle(ticket);
      row.append(el("span", "rig-linear-id", ticket.id), el("span", "rig-linear-title", ticket.title));
      if (ticket.priority > 0) {
        const priority = el("span", "rig-linear-priority", ticket.priority_label);
        priority.classList.toggle("rig-linear-urgent", ticket.priority === URGENT);
        row.append(priority);
      }
    }
    this.lineEls.set(line.id, row);
    return row;
  }

  private run(action: Action): void {
    if (action === null) return;
    if ("command" in action) this.host.command(action.command, action.args);
    else if ("point" in action) this.setPoint(action.point);
    else this.toggle(action.fold, action.open);
  }

  /** Fold a section, or unfold it; OPEN says which, or else it is the other of what it is. */
  private toggle(section: string, open?: boolean): void {
    const folded = this.folded;
    const fold = open === undefined ? !folded.has(section) : !open;
    if (fold) folded.add(section);
    else folded.delete(section);
    // A ticket that is folded away cannot hold the point: its heading takes it.
    const at = this.lines.find((line) => line.id === this.point);
    if (fold && at?.section === section) this.point = section;
    this.update(this.info, this.project);
  }

  // -- the keyboard -----------------------------------------------------------------

  /** Give the panel the keyboard, or take it away. */
  setActive(active: boolean): void {
    this.active = active && this.lines.length > 0;
    if (this.active && this.point === null) this.setPoint((this.lines[0] as Line).id);
    this.markPoint();
    if (this.active && this.point !== null) this.lineEls.get(this.point)?.scrollIntoView({ block: "nearest" });
  }

  private setPoint(id: string): void {
    this.point = id;
    this.pointIndex = Math.max(
      0,
      this.lines.findIndex((line) => line.id === id),
    );
    this.markPoint();
    this.lineEls.get(id)?.scrollIntoView({ block: "nearest" });
  }

  private markPoint(): void {
    this.element.classList.toggle("rig-keyboard", this.active);
    for (const [id, row] of this.lineEls) row.classList.toggle("rig-point", id === this.point);
    if (this.active && this.point !== null) this.list.setAttribute("aria-activedescendant", domId(this.point));
    else this.list.removeAttribute("aria-activedescendant");
  }

  /**
   * A key pressed while the panel has the keyboard.  True if it was the
   * panel's; false hands it on to the engine.
   */
  key(event: KeyboardEvent): boolean {
    if (!this.active) return false;
    if (this.host.prompting()) return false;
    if (event.ctrlKey || event.metaKey || event.altKey) {
      // A command for the editor: it gets the key, and the keyboard with it.
      this.setActive(false);
      return false;
    }
    const index = this.lines.findIndex((line) => line.id === this.point);
    const line = index >= 0 ? (this.lines[index] as Line) : null;
    const go = (to: number) => {
      const target = this.lines[Math.max(0, Math.min(this.lines.length - 1, to))];
      if (target) this.setPoint(target.id);
    };
    switch (event.key) {
      case "Escape":
        this.setActive(false);
        return true;
      case "n":
      case "ArrowDown":
        go(index + 1);
        return true;
      case "p":
      case "ArrowUp":
        go(index < 0 ? 0 : index - 1);
        return true;
      case "Home":
        go(0);
        return true;
      case "End":
        go(this.lines.length - 1);
        return true;
      case "ArrowRight":
        if (line) this.run(rightAction(line, this.folded));
        return true;
      case "ArrowLeft":
        if (line) this.run(leftAction(line, this.folded));
        return true;
      case "Tab":
        if (line) this.run(tabAction(line));
        return true;
      case "Enter":
        if (line) this.run(openAction(line));
        return true;
      case "g":
        this.host.command("linear.refresh", []);
        return true;
      default:
        // Any other bare key is the panel's too, and does nothing: a character
        // is not typed into the text behind it.
        return true;
    }
  }

  /** What is drawn, for tests. */
  snapshot(): Record<string, unknown> {
    const rect = (element: Element | null | undefined) => {
      const r = element?.getBoundingClientRect();
      return r ? [r.left, r.top, r.width, r.height] : null;
    };
    return {
      hint: this.hint.hidden ? null : this.hintText.textContent,
      action: this.hintButton.hidden ? null : this.hintButton.textContent,
      refreshEnabled: !this.refreshButton.disabled,
      active: this.active,
      point: this.point,
      folded: [...this.folded].sort(),
      rect: rect(this.element),
      lines: [...this.list.querySelectorAll<HTMLElement>(".rig-linear-line")].map((row) => ({
        id: row.dataset["id"],
        text: row.textContent,
        rect: rect(row),
        cut: (row.querySelector(".rig-linear-title")?.scrollWidth ?? 0) > (row.querySelector(".rig-linear-title")?.clientWidth ?? 0) + 1,
        point: row.classList.contains("rig-point"),
        priority: row.querySelector(".rig-linear-priority")?.textContent ?? null,
        priorityColor: (() => {
          const p = row.querySelector(".rig-linear-priority");
          return p ? getComputedStyle(p).color : null;
        })(),
      })),
    };
  }
}

/** A line's id as the id of its element, which may hold no space. */
function domId(id: string): string {
  return `rig-linear-${id.replace(/[^A-Za-z0-9_-]/g, "_")}`;
}
