// The connections panel at the bottom of the options sidebar (WORKSPACE 5.6):
// each agent of the project, its sign-in and its MCP servers, from the event
// `connections`.  Every word is the engine's (INTERFACE P1); the panel
// chooses only the dot's colour, by the row's state.  `connectionItems`
// works out the panel's items with nothing of the page, so that it can be
// tested without one.

/** A row as the engine sends it. */
export interface ConnectionRow {
  name: string;
  state: string;
  detail: string;
  title: string;
  /** What a click runs, for a row that takes one. */
  command?: string;
  args?: (string | number | boolean | null)[];
}

/** What the engine sends: `null` while the options sidebar is hidden. */
export interface ConnectionsInfo {
  groups: { title: string; rows: ConnectionRow[] }[];
  /** What the panel says when there is no group. */
  empty: string;
}

/** One line of the panel. */
export type ConnectionItem =
  | { kind: "agent"; text: string }
  | { kind: "empty"; text: string }
  | { kind: "row"; row: ConnectionRow; dot: Dot; label: string };

/** The dot's look: a face's colour, or a ring where nothing is known to work or fail. */
export type Dot = "added" | "error" | "warning" | "ring";

const DOTS: Record<string, Dot> = {
  "signed-in": "added",
  connected: "added",
  failed: "error",
  "signed-out": "warning",
  "needs-auth": "warning",
};

/** The dot of a STATE: one that is not known is a ring. */
export function dotOf(state: string): Dot {
  return DOTS[state] ?? "ring";
}

/** The lines of the panel for INFO. */
export function connectionItems(info: ConnectionsInfo): ConnectionItem[] {
  const groups = Array.isArray(info.groups) ? info.groups : [];
  if (groups.length === 0) return [{ kind: "empty", text: info.empty }];
  const items: ConnectionItem[] = [];
  for (const group of groups) {
    items.push({ kind: "agent", text: group.title });
    for (const row of group.rows) {
      // The accessible name has the state in words, as the row does (INTERFACE C2, T6).
      const label = row.detail ? `${row.name}, ${row.detail}` : row.name;
      items.push({ kind: "row", row, dot: dotOf(row.state), label });
    }
  }
  return items;
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text = ""): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag);
  element.className = className;
  if (text) element.textContent = text; // text, never markup
  return element;
}

/** The panel: hidden while the engine sends nothing. */
export class ConnectionsPanel {
  readonly element: HTMLDivElement;
  private readonly body: HTMLDivElement;
  private shown: string | null = null;
  private readonly run: (command: string, args: ConnectionRow["args"]) => void;

  constructor(heading: HTMLElement, run: (command: string, args: ConnectionRow["args"]) => void) {
    this.run = run;
    this.element = el("div", "rig-connections-pane");
    this.body = el("div", "rig-connections-body");
    this.element.append(heading, this.body);
    this.element.hidden = true;
  }

  update(info: ConnectionsInfo | null): void {
    const key = JSON.stringify(info);
    if (key === this.shown) return;
    this.shown = key;
    this.element.hidden = info === null;
    if (info === null) {
      this.body.replaceChildren();
      return;
    }
    this.body.replaceChildren(...connectionItems(info).map((item) => this.draw(item)));
  }

  private draw(item: ConnectionItem): HTMLElement {
    if (item.kind === "agent") return el("div", "rig-connections-agent", item.text);
    if (item.kind === "empty") return el("div", "rig-connections-empty", item.text);
    const { row } = item;
    const command = row.command;
    // A row that takes a click is a button, so that the keyboard reaches it too.
    const line = command ? el("button", "rig-connections-row rig-connections-action") : el("div", "rig-connections-row");
    if (line instanceof HTMLButtonElement) {
      line.type = "button";
      line.addEventListener("click", () => this.run(command as string, row.args ?? []));
    }
    line.title = row.title;
    line.setAttribute("aria-label", item.label);
    line.append(el("span", `rig-connections-dot rig-connections-${item.dot}`), el("span", "rig-connections-name", row.name));
    // The state in words, in `dim`: the faces of state are not held to the floor of text (INTERFACE C6).
    if (row.detail) line.append(el("span", "rig-connections-detail", row.detail));
    return line;
  }

  /** What the panel shows, for the smoke test. */
  snapshot(): { hidden: boolean; text: string } {
    return { hidden: this.element.hidden === true, text: this.body.innerText };
  }
}
