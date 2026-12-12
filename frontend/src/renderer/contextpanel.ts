// The context panel at the top of the options sidebar (doc/ACP.md 30.5): how
// full the context of the conversation on show is, from the event `context`.
// `contextRows` works out what the panel says, with nothing of the page, so
// that it can be tested without one.

/** What the engine sends: `null` when the window that the panel is about shows no conversation. */
export interface ContextInfo {
  title: string;
  used: number | null;
  size: number | null;
  /** The parts that the agent reports, each `[name, tokens, its own parts]`.  No agent reports them yet. */
  parts: [string, number, unknown[]][];
  cost: string | null;
}

/** A row of the panel's list: a part, or the free space, with its tokens and its share of the window. */
export interface ContextRow {
  name: string;
  tokens: string;
  share: string;
  /** Which colour its square has: one of the six of the parts, or `free`. */
  colour: number | "free";
}

export interface ContextView {
  /** "26% used", or what is said when the agent has said nothing. */
  used: string;
  /** "53k / 200k", or nothing. */
  amount: string;
  /** The segments of the bar, each a share of the whole window. */
  bar: { share: number; colour: number | "used" }[];
  rows: ContextRow[];
  /** A line said instead of the parts, when the agent reports none. */
  note: string;
  cost: string | null;
}

/** COUNT tokens as the panel writes them: 950, 53k, 75.8k, 1.2M. */
export function tokens(count: number): string {
  if (count < 1000) return String(Math.round(count));
  if (count < 100_000) return `${(count / 1000).toFixed(1).replace(/\.0$/, "")}k`;
  if (count < 1_000_000) return `${Math.round(count / 1000)}k`;
  return `${(count / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
}

/** How many colours the parts have (`.rig-context-colour-0` to `-5`); a seventh part has the first's again. */
const COLOURS = 6;

function percent(share: number): string {
  return `${(share * 100).toFixed(1).replace(/\.0$/, "")}%`;
}

/** What the panel says of INFO. */
export function contextRows(info: ContextInfo): ContextView {
  const { used, size } = info;
  if (used === null || size === null || size <= 0) {
    return { used: `${info.title} has not said how full the context is`, amount: "", bar: [], rows: [], note: "", cost: info.cost };
  }
  const whole = Math.max(size, used);
  const parts = info.parts.filter((p) => Array.isArray(p) && typeof p[0] === "string" && typeof p[1] === "number" && p[1] >= 0);
  const bar: ContextView["bar"] = parts.map((p, i) => ({ share: p[1] / whole, colour: i % COLOURS }));
  const reported = parts.reduce((sum, p) => sum + p[1], 0);
  // What is used and is in no part that the agent named.
  if (used > reported) bar.push({ share: (used - reported) / whole, colour: "used" });
  const rows: ContextRow[] = parts.map((p, i) => ({ name: p[0], tokens: tokens(p[1]), share: percent(p[1] / whole), colour: i % COLOURS }));
  const free = Math.max(0, size - used);
  rows.push({ name: "Free space", tokens: tokens(free), share: percent(free / whole), colour: "free" });
  return {
    // Down to a whole percent, as the ring beside the effort says it.
    used: `${Math.floor((used * 100) / size)}% used`,
    amount: `${tokens(used)} / ${tokens(size)}`,
    bar,
    rows,
    note: parts.length === 0 ? `${info.title} does not say what the context holds` : "",
    cost: info.cost,
  };
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text = ""): HTMLElementTagNameMap[K] {
  const element = document.createElement(tag);
  element.className = className;
  if (text) element.textContent = text; // text, never markup
  return element;
}

/** The panel: hidden while there is nothing to say. */
export class ContextPanel {
  readonly element: HTMLDivElement;
  private readonly body: HTMLDivElement;
  private shown: string | null = null;

  constructor(heading: HTMLElement) {
    this.element = el("div", "rig-context-pane");
    this.body = el("div", "rig-context-body");
    this.element.append(heading, this.body);
    this.element.hidden = true;
  }

  update(info: ContextInfo | null): void {
    const key = JSON.stringify(info);
    if (key === this.shown) return;
    this.shown = key;
    this.element.hidden = info === null;
    if (info === null) {
      this.body.replaceChildren();
      return;
    }
    const view = contextRows(info);
    const top = el("div", "rig-context-top");
    top.append(el("span", "rig-context-used", view.used), el("span", "rig-context-amount", view.amount));
    const children: HTMLElement[] = [top];
    if (view.bar.length > 0 || view.rows.length > 0) {
      const bar = el("div", "rig-context-bar");
      for (const segment of view.bar) {
        const piece = el("span", `rig-context-segment rig-context-colour-${segment.colour}`);
        piece.style.width = `${(segment.share * 100).toFixed(2)}%`;
        bar.append(piece);
      }
      children.push(bar);
    }
    if (view.note) children.push(el("div", "rig-context-note", view.note));
    for (const row of view.rows) {
      const line = el("div", "rig-context-row");
      line.append(
        el("span", `rig-context-square rig-context-colour-${row.colour}`),
        el("span", "rig-context-name", row.name),
        el("span", "rig-context-tokens", row.tokens),
        el("span", "rig-context-share", row.share),
      );
      children.push(line);
    }
    if (view.cost) children.push(el("div", "rig-context-note", `Cost: ${view.cost}`));
    this.body.replaceChildren(...children);
  }

  /** What the panel shows, for the smoke test. */
  snapshot(): { hidden: boolean; text: string } {
    return { hidden: this.element.hidden === true, text: this.body.innerText };
  }
}
