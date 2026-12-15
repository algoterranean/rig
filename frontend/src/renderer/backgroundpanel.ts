// The panel of background tasks under the outline, in the options sidebar
// (doc/ACP.md 32.4): what the agents' commands still run, from the event
// `background`.  The engine writes every word and every figure (INTERFACE
// P1); `backgroundView` works out what is drawn, with nothing of the page, so
// that it can be tested without one.

import { symbolElement } from "./icons.ts";

/** A task, as the engine sends it. */
export interface BackgroundRow {
  /** The process of its shell: what the stop button and a click name. */
  id: number;
  name: string;
  /** The whole command, for the tooltip of its name (INTERFACE T6). */
  title: string;
  /** Its figures: "CPU 140% · 312 MB · 1m 20s · about 40s left". */
  detail: string;
  /** How far it has come, from 0 to 1, or null when that is not known. */
  bar: number | null;
  /** The stop button's name: "Stop npm test". */
  stop: string;
  session: string | null;
  tool: string | null;
}

/** What the engine sends: `null` while no session is alive and no task is followed. */
export interface BackgroundInfo {
  heading: string;
  count: string;
  gpu: string | null;
  gpu_title: string;
  groups: { title: string; rows: BackgroundRow[] }[];
  empty: string | null;
}

export interface BackgroundTask {
  id: number;
  name: string;
  title: string;
  detail: string;
  /** The width of its bar's fill, "42.0%", or null for no bar. */
  bar: string | null;
  stop: string;
}

export interface BackgroundView {
  heading: string;
  count: string;
  gpu: string | null;
  gpuTitle: string;
  groups: { title: string; tasks: BackgroundTask[] }[];
  empty: string | null;
}

/** What the panel draws of INFO. */
export function backgroundView(info: BackgroundInfo): BackgroundView {
  const groups = (Array.isArray(info.groups) ? info.groups : [])
    .map((group) => ({
      title: group.title,
      tasks: (Array.isArray(group.rows) ? group.rows : []).map((row) => ({
        id: row.id,
        name: row.name,
        title: row.title,
        detail: row.detail,
        bar: typeof row.bar === "number" ? `${(Math.min(Math.max(row.bar, 0), 1) * 100).toFixed(1)}%` : null,
        stop: row.stop,
      })),
    }))
    .filter((group) => group.tasks.length > 0);
  return { heading: info.heading, count: info.count, gpu: info.gpu, gpuTitle: info.gpu_title, groups, empty: info.empty };
}

export interface BackgroundHost {
  command(name: string, args?: (string | number | boolean | null)[]): void;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text = ""): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag);
  element.className = className;
  if (text) element.textContent = text; // text, never markup
  return element;
}

/** The panel: hidden while the event is `null`. */
export class BackgroundPanel {
  readonly element: HTMLDivElement;
  private readonly title: HTMLSpanElement;
  private readonly count: HTMLSpanElement;
  private readonly body: HTMLDivElement;
  private readonly host: BackgroundHost;
  private shown: string | null = null;

  constructor(host: BackgroundHost) {
    this.host = host;
    this.element = el("div", "rig-background-pane");
    const heading = el("div", "rig-sidebar-heading rig-pane-heading rig-background-heading");
    this.title = el("span", "rig-background-title");
    this.count = el("span", "rig-background-count");
    heading.append(this.title, this.count);
    this.body = el("div", "rig-background-body");
    this.body.setAttribute("role", "list");
    this.element.append(heading, this.body);
    this.element.hidden = true;
  }

  update(info: BackgroundInfo | null): void {
    const key = JSON.stringify(info);
    if (key === this.shown) return;
    this.shown = key;
    this.element.hidden = info === null;
    if (info === null) {
      this.body.replaceChildren();
      return;
    }
    const view = backgroundView(info);
    this.title.textContent = view.heading;
    this.count.textContent = view.count;
    this.body.setAttribute("aria-label", view.heading);
    const children: HTMLElement[] = [];
    if (view.gpu) {
      const gpu = el("div", "rig-background-gpu", view.gpu);
      gpu.title = view.gpuTitle;
      children.push(gpu);
    }
    for (const group of view.groups) {
      children.push(el("div", "rig-background-session", group.title));
      for (const task of group.tasks) children.push(this.task(task));
    }
    if (view.empty) children.push(el("div", "rig-background-empty", view.empty));
    this.body.replaceChildren(...children);
  }

  private task(task: BackgroundTask): HTMLElement {
    const row = el("div", "rig-background-task");
    row.setAttribute("role", "listitem");
    row.dataset["task"] = String(task.id);
    const line = el("div", "rig-background-line");
    const name = el("button", "rig-background-name", task.name);
    name.type = "button";
    name.title = task.title;
    name.addEventListener("click", () => this.host.command("agent.show_background_task", [task.id]));
    const stop = el("button", "rig-pane-tool rig-background-stop");
    stop.type = "button";
    stop.title = task.stop;
    stop.setAttribute("aria-label", task.stop);
    stop.append(symbolElement("stop"));
    stop.addEventListener("click", () => this.host.command("agent.stop_background_task", [task.id]));
    line.append(name, stop);
    row.append(line, el("div", "rig-background-detail", task.detail));
    if (task.bar !== null) {
      const bar = el("div", "rig-background-bar");
      bar.setAttribute("role", "progressbar");
      bar.setAttribute("aria-label", task.name);
      bar.setAttribute("aria-valuetext", task.detail);
      const fill = el("span", "rig-background-fill");
      fill.style.width = task.bar;
      bar.append(fill);
      row.append(bar);
    }
    return row;
  }

  /** What the panel shows, for the smoke test. */
  snapshot(): { hidden: boolean; text: string; tasks: number[]; bars: number } {
    return {
      hidden: this.element.hidden === true,
      text: this.body.innerText,
      tasks: [...this.body.querySelectorAll<HTMLElement>(".rig-background-task")].map((row) => Number(row.dataset["task"])),
      bars: this.body.querySelectorAll(".rig-background-bar").length,
    };
  }
}
