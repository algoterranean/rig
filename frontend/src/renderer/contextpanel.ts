// The context panel at the top of the options sidebar (doc/ACP.md 30.5): how
// full the context of the conversation on show is, from the event `context`.
// `contextRows` works out what the panel says, with nothing of the page, so
// that it can be tested without one.  The engine writes every number of
// tokens, so that the panel says them as the ring and the status bar do
// (doc/CONSISTENCY.md, stage 1).

/** What the engine sends: `null` when the window that the panel is about shows no conversation. */
export interface ContextInfo {
  title: string;
  used: number | null;
  size: number | null;
  /** The parts that the agent reports, each `[name, tokens, its own parts, the tokens as written]`.  No agent reports them yet. */
  parts: [string, number, unknown[], string?][];
  cost: string | null;
  /** What the cost is: the agent's own figure. */
  cost_title?: string;
  /** `used`, `size` and what is free, as the engine writes a number of tokens. */
  used_text?: string;
  size_text?: string;
  free_text?: string;
}

/** A row of the panel's list: a part, or the free space, with its tokens and its share of the window. */
export interface ContextRow {
  name: string;
  tokens: string;
  share: string;
  /** What the pointer is told of the row. */
  title: string;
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
  cost: string | null;
  /** What the pointer is told of the cost. */
  costTitle: string;
}

/** How many colours the parts have (`.rig-context-colour-0` to `-5`); a seventh part has the first's again. */
const COLOURS = 6;

function percent(share: number): string {
  return `${(share * 100).toFixed(1).replace(/\.0$/, "")}%`;
}

/** What the panel says of INFO. */
export function contextRows(info: ContextInfo): ContextView {
  const { used, size } = info;
  const costTitle = info.cost_title ?? "";
  if (used === null || size === null || size <= 0) {
    return { used: `${info.title} has not said how full the context is`, amount: "", bar: [], rows: [], cost: info.cost, costTitle };
  }
  const whole = Math.max(size, used);
  const parts = info.parts.filter((p) => Array.isArray(p) && typeof p[0] === "string" && typeof p[1] === "number" && p[1] >= 0);
  const bar: ContextView["bar"] = parts.map((p, i) => ({ share: p[1] / whole, colour: i % COLOURS }));
  const reported = parts.reduce((sum, p) => sum + p[1], 0);
  // What is used and is in no part that the agent named.
  if (used > reported) bar.push({ share: (used - reported) / whole, colour: "used" });
  const rows: ContextRow[] = parts.map((p, i) => ({
    name: p[0],
    tokens: typeof p[3] === "string" ? p[3] : String(p[1]),
    share: percent(p[1] / whole),
    title: p[0],
    colour: i % COLOURS,
  }));
  const free = Math.max(0, size - used);
  rows.push({
    name: "Free space",
    tokens: info.free_text ?? String(free),
    share: percent(free / whole),
    // With no parts, what the panel cannot say is said where it is asked for.
    title: parts.length === 0 ? `${info.title} does not say what the context holds` : "Free space",
    colour: "free",
  });
  return {
    // Down to a whole percent, as the ring beside the effort says it.
    used: `${Math.floor((used * 100) / size)}% used`,
    amount: `${info.used_text ?? String(used)} / ${info.size_text ?? String(size)}`,
    bar,
    rows,
    cost: info.cost,
    costTitle,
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
    for (const row of view.rows) {
      const line = el("div", "rig-context-row");
      line.title = row.title;
      line.append(
        el("span", `rig-context-square rig-context-colour-${row.colour}`),
        el("span", "rig-context-name", row.name),
        el("span", "rig-context-tokens", row.tokens),
        el("span", "rig-context-share", row.share),
      );
      children.push(line);
    }
    if (view.cost) {
      const cost = el("div", "rig-context-note", `Cost: ${view.cost}`);
      cost.title = view.costTitle;
      children.push(cost);
    }
    this.body.replaceChildren(...children);
  }

  /** What the panel shows, for the smoke test. */
  snapshot(): { hidden: boolean; text: string } {
    return { hidden: this.element.hidden === true, text: this.body.innerText };
  }
}
