// The outline in the options sidebar (WORKSPACE 5.6): the symbols of the
// buffer in the focused window, as a tree.  The engine sends the symbols; the
// row that holds the cursor is marked here, from the cursor's line.  Which
// rows are folded is this page's own, kept for each buffer, so that a buffer
// that is outlined again, as when a conversation is gone back to, has the
// same rows folded.

import { SYMBOLS, symbolElement } from "./icons.ts";
import {
  KIND_LETTERS,
  type OutlineInfo,
  type OutlineSymbol,
  currentSymbol,
  foldTop,
  hasChildren,
  keyAction,
  pathOf,
  rowFor,
  shownRows,
  topFolded,
  topParents,
} from "./outlinerows.ts";

export interface OutlineHost {
  /** The user chose a row: the engine goes to that symbol. */
  choose(index: number, name: string): void;
  /** Give the keyboard back to the text. */
  refocus(): void;
  /** Run a command of the engine: the button in the heading runs `view.fold_outline_rows`. */
  command(name: string): void;
}

/** What the button in the heading says, as it folds or unfolds the rows at the top. */
const FOLD_ROWS = "Fold every row";
const UNFOLD_ROWS = "Unfold every row";
const NOTHING_TO_FOLD = "No row has rows under it";

/** How many buffers have what was folded of their outlines kept. */
const FOLDS_KEPT = 64;

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  return made;
}

export class Outline {
  readonly element: HTMLDivElement;
  /** The buttons that go in the outline's heading. */
  readonly tools: HTMLDivElement;
  private readonly foldButton: HTMLButtonElement;
  /** Whether the outline has the keyboard (`view.focus_outline`). */
  active = false;
  /** The rows at the top were asked to fold before the symbols had arrived. */
  private pendingFold = false;
  private host: OutlineHost;
  private info: OutlineInfo | null = null;
  private folded = new Set<string>();
  /** The rows folded in each buffer that was outlined, by its name; the newest last. */
  private foldedBy = new Map<string, Set<string>>();
  private selected = -1; // the row the arrows are on
  /** The keyboard was asked for before the symbols had arrived: it is taken when they do. */
  private pending = false;
  private current = -1; // the symbol that holds the cursor
  private line = 0;
  private drawn = "";
  private rowEls = new Map<number, HTMLDivElement>();

  constructor(host: OutlineHost) {
    this.host = host;
    this.element = el("div", "rig-file-tree rig-outline");
    this.element.setAttribute("role", "tree");
    this.element.setAttribute("aria-label", "Outline");
    this.tools = el("div", "rig-pane-tools");
    this.foldButton = el("button", "rig-pane-tool rig-outline-fold-rows");
    this.foldButton.type = "button";
    this.foldButton.addEventListener("click", (event) => {
      event.stopPropagation(); // not a click on the heading, which folds the outline
      host.command("view.fold_outline_rows");
    });
    this.tools.append(this.foldButton);
    this.drawFoldButton();
  }

  /** The button folds the rows at the top, or unfolds them when they are all folded. */
  private drawFoldButton(): void {
    const symbols = this.symbols;
    const unfold = topFolded(symbols, this.folded);
    const none = topParents(symbols).length === 0;
    const label = none ? NOTHING_TO_FOLD : unfold ? UNFOLD_ROWS : FOLD_ROWS;
    const symbol = unfold ? "unfold-all" : "fold-all";
    if (this.foldButton.dataset["symbol"] !== symbol) {
      this.foldButton.dataset["symbol"] = symbol;
      this.foldButton.replaceChildren(symbolElement(symbol));
    }
    this.foldButton.title = label;
    this.foldButton.setAttribute("aria-label", none ? FOLD_ROWS : label);
    this.foldButton.disabled = none;
  }

  /**
   * Fold every row at the top, or unfold them if they are all folded
   * (`view.fold_outline_rows`).  Asked for before the symbols have arrived, as
   * when the command is what unfolded the outline, it is done when they do.
   */
  foldTopRows(): void {
    if (this.info === null) {
      this.pendingFold = true;
      return;
    }
    const next = foldTop(this.symbols, this.folded);
    // In place: the set is the one kept for this buffer.
    this.folded.clear();
    for (const path of next) this.folded.add(path);
    if (this.selected >= 0) this.selected = rowFor(this.symbols, this.folded, this.selected);
    this.update(this.info, this.line);
  }

  private get symbols(): OutlineSymbol[] {
    return this.info?.symbols ?? [];
  }

  /** The rows that are folded in the buffer NAME, kept for the buffers outlined last. */
  private foldedOf(name: string): Set<string> {
    const folded = this.foldedBy.get(name) ?? new Set<string>();
    this.foldedBy.delete(name);
    this.foldedBy.set(name, folded);
    for (const oldest of this.foldedBy.keys()) {
      if (this.foldedBy.size <= FOLDS_KEPT) break;
      this.foldedBy.delete(oldest);
    }
    return folded;
  }

  /** What the engine last said the outline is, and the line that the cursor of the outlined window is on. */
  update(info: OutlineInfo | null, line: number): void {
    const before = this.info;
    if (info?.view !== before?.view || info?.name !== before?.name) {
      // Another buffer: what was folded of it when it was last outlined is
      // folded again, and no row is selected.
      this.folded = this.foldedOf(info?.name ?? "");
      this.selected = -1;
      if (this.active) this.setActive(false);
    }
    this.info = info;
    this.line = line;
    const key = JSON.stringify([info, [...this.folded]]);
    if (key !== this.drawn) {
      this.drawn = key;
      this.selected = Math.min(this.selected, this.symbols.length - 1);
      this.draw();
    }
    this.mark();
    if (this.pendingFold && info !== null) {
      this.pendingFold = false;
      this.foldTopRows();
    }
    if (this.pending && info !== null) {
      // `view.focus_outline` came before the outline did, as it does when
      // it is what showed the sidebar.  With no symbols there is nothing to
      // have the keyboard, and the text keeps it.
      this.pending = false;
      this.setActive(true);
    }
  }

  private draw(): void {
    const symbols = this.symbols;
    this.rowEls.clear();
    this.drawFoldButton();
    if (this.info === null || symbols.length === 0) {
      const hint = el("div", "rig-pane-hint");
      hint.textContent = this.info === null ? "" : "No symbols";
      this.element.replaceChildren(hint);
      return;
    }
    const made = shownRows(symbols, this.folded).map((index) => {
      const [name, kind, depth] = symbols[index] as OutlineSymbol;
      const item = el("div", "rig-file rig-outline-row");
      item.setAttribute("role", "treeitem");
      item.style.paddingLeft = `${0.3 + depth * 0.9}em`;
      item.title = `${kind} ${name}`;
      const twist = el("span", "rig-file-twist");
      const parent = hasChildren(symbols, index);
      const closed = parent && this.folded.has(pathOf(symbols, index));
      twist.textContent = parent ? (closed ? "▸" : "▾") : "";
      if (parent) {
        item.setAttribute("aria-expanded", closed ? "false" : "true");
        twist.addEventListener("click", (event) => {
          event.stopPropagation();
          this.fold(index, !closed);
        });
      }
      const letter = el("span", `rig-outline-kind rig-outline-${kind}`);
      // A conversation's tool call has the symbol of its kind (doc/CONSISTENCY.md stage 5).
      if (kind.startsWith("tool-")) letter.append(symbolElement(SYMBOLS[kind] ? kind : "tool-other"));
      else letter.textContent = KIND_LETTERS[kind] ?? "·";
      const text = el("span", "rig-file-name");
      text.textContent = name; // text, never markup
      item.append(twist, letter, text);
      item.addEventListener("click", () => {
        this.selected = index;
        this.setActive(false);
        this.host.choose(index, name);
      });
      this.rowEls.set(index, item);
      return item;
    });
    this.element.replaceChildren(...made);
  }

  /** Mark the row of the symbol that holds the cursor, and the row the arrows are on. */
  private mark(): void {
    const symbols = this.symbols;
    const holds = currentSymbol(symbols, this.line);
    const current = holds < 0 ? -1 : rowFor(symbols, this.folded, holds);
    const moved = current !== this.current;
    this.current = current;
    for (const [index, item] of this.rowEls) {
      item.classList.toggle("rig-outline-current", index === current);
      item.setAttribute("aria-current", index === current ? "true" : "false");
      const on = this.active && index === this.selected;
      item.classList.toggle("rig-selected", on);
      item.setAttribute("aria-selected", on ? "true" : "false");
    }
    this.element.classList.toggle("rig-keyboard", this.active);
    // The marked row is kept in view, unless the arrows are somewhere else.
    if (moved && !this.active) this.rowEls.get(current)?.scrollIntoView({ block: "nearest" });
  }

  private fold(index: number, folded: boolean): void {
    const path = pathOf(this.symbols, index);
    if (folded) this.folded.add(path);
    else this.folded.delete(path);
    // A row that has gone under the fold gives its place to the folded one.
    if (this.selected >= 0) this.selected = rowFor(this.symbols, this.folded, this.selected);
    this.update(this.info, this.line);
  }

  setActive(active: boolean): void {
    const was = this.active;
    // Asked for with no outline yet: it is on its way (`update`).
    this.pending = active && this.info === null;
    this.active = active && this.symbols.length > 0;
    if (this.active && !was) this.selected = this.current >= 0 ? this.current : (shownRows(this.symbols, this.folded)[0] ?? -1);
    this.mark();
    if (this.active) this.rowEls.get(this.selected)?.scrollIntoView({ block: "nearest" });
    if (was && !this.active) this.host.refocus();
  }

  /** A key while the outline has the keyboard.  True if it was the outline's. */
  key(event: KeyboardEvent): boolean {
    if (!this.active) return false;
    if (event.ctrlKey || event.metaKey || event.altKey) {
      // A command for the editor: it gets the key, and the keyboard with it.
      this.setActive(false);
      return false;
    }
    const action = keyAction(event.key, this.symbols, this.folded, this.selected);
    if (action === null) return true; // any other bare key is not one for the text
    if (action.do === "leave") this.setActive(false);
    else if (action.do === "select") {
      this.selected = action.index;
      this.mark();
      this.rowEls.get(action.index)?.scrollIntoView({ block: "nearest" });
    } else if (action.do === "fold") this.fold(action.index, action.folded);
    else {
      const name = (this.symbols[action.index] as OutlineSymbol)[0];
      this.setActive(false);
      this.host.choose(action.index, name);
    }
    return true;
  }

  /** What is drawn, for tests. */
  snapshot(): Record<string, unknown> {
    const fold = this.foldButton.getBoundingClientRect();
    return {
      active: this.active,
      hint: this.element.querySelector(".rig-pane-hint")?.textContent ?? null,
      foldRows: {
        label: this.foldButton.getAttribute("aria-label"),
        title: this.foldButton.title,
        symbol: this.foldButton.dataset["symbol"] ?? "",
        disabled: this.foldButton.disabled,
        at: [fold.left + fold.width / 2, fold.top + fold.height / 2],
        size: [fold.width, fold.height],
      },
      rows: [...this.rowEls].map(([index, item]) => {
        const r = item.getBoundingClientRect();
        const twist = item.querySelector(".rig-file-twist") as HTMLElement;
        const t = twist.getBoundingClientRect();
        return {
          index,
          name: item.querySelector(".rig-file-name")?.textContent ?? "",
          kind: (this.symbols[index] as OutlineSymbol)[1],
          letter: item.querySelector(".rig-outline-kind")?.textContent ?? "",
          twist: twist.textContent,
          current: item.classList.contains("rig-outline-current"),
          selected: item.classList.contains("rig-selected"),
          indent: parseFloat(item.style.paddingLeft),
          rect: [r.left, r.top, r.width, r.height],
          twistAt: [t.left + t.width / 2, t.top + t.height / 2],
        };
      }),
    };
  }
}
