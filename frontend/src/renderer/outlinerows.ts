// The rows of the outline (WORKSPACE 5.6): which are shown, which one holds
// the cursor, and what a key does.  These functions take the symbols as the
// engine sent them and no page, so that they can be tested as they are; the
// drawing is in outline.ts.

/** A symbol as the `outline` event has it: `depth` is 0 for one with no parent. */
export type OutlineSymbol = [name: string, kind: string, depth: number, first: number, last: number];

export interface OutlineInfo {
  view: number;
  name: string;
  symbols: OutlineSymbol[];
}

/** A letter for each kind of symbol, shown before its name. */
export const KIND_LETTERS: Record<string, string> = {
  function: "f",
  method: "m",
  class: "C",
  type: "T",
  module: "M",
  constant: "c",
  variable: "v",
  field: "p",
  section: "§",
  heading: "#",
};

const depth = (symbols: OutlineSymbol[], index: number) => (symbols[index] as OutlineSymbol)[2];

/** Whether the symbol at `index` has others under it. */
export function hasChildren(symbols: OutlineSymbol[], index: number): boolean {
  return index + 1 < symbols.length && depth(symbols, index + 1) > depth(symbols, index);
}

/** The index of the symbol that the one at `index` is under, or -1. */
export function parentOf(symbols: OutlineSymbol[], index: number): number {
  const own = depth(symbols, index);
  for (let i = index - 1; i >= 0; i--) if (depth(symbols, i) < own) return i;
  return -1;
}

/**
 * What a symbol is called among the folded ones: its name under its parents'
 * names.  The fold of a row is kept by this and not by its place, so that it
 * stays with the symbol when symbols are added above it.
 */
export function pathOf(symbols: OutlineSymbol[], index: number): string {
  const names: string[] = [];
  for (let i = index; i >= 0; i = parentOf(symbols, i)) names.unshift((symbols[i] as OutlineSymbol)[0]);
  return names.join("\u0000");
}

/** The paths of the rows at the top of the outline that have rows under them. */
export function topParents(symbols: OutlineSymbol[]): string[] {
  const found: string[] = [];
  for (let i = 0; i < symbols.length; i++) {
    if (depth(symbols, i) === 0 && hasChildren(symbols, i)) found.push(pathOf(symbols, i));
  }
  return found;
}

/** Whether every row at the top that has rows under it is folded.  False when there is none. */
export function topFolded(symbols: OutlineSymbol[], folded: ReadonlySet<string>): boolean {
  const top = topParents(symbols);
  return top.length > 0 && top.every((path) => folded.has(path));
}

/**
 * What is folded once the rows at the top are folded together
 * (`view.fold_outline_rows`): every one of them that has rows under it, or,
 * if they all were folded, none of them.  The folds of rows further down are
 * kept, as they are when a row is unfolded by hand.
 */
export function foldTop(symbols: OutlineSymbol[], folded: ReadonlySet<string>): Set<string> {
  const next = new Set(folded);
  const unfold = topFolded(symbols, folded);
  for (const path of topParents(symbols)) {
    if (unfold) next.delete(path);
    else next.add(path);
  }
  return next;
}

/** The indexes of the symbols on show: those not under a folded one. */
export function shownRows(symbols: OutlineSymbol[], folded: ReadonlySet<string>): number[] {
  const shown: number[] = [];
  let under = -1; // the depth of the folded row whose children are being passed over
  for (let i = 0; i < symbols.length; i++) {
    const own = depth(symbols, i);
    if (under >= 0 && own > under) continue;
    under = -1;
    shown.push(i);
    if (hasChildren(symbols, i) && folded.has(pathOf(symbols, i))) under = own;
  }
  return shown;
}

/** The index of the innermost symbol whose lines hold `line`, or -1. */
export function currentSymbol(symbols: OutlineSymbol[], line: number): number {
  let found = -1;
  for (let i = 0; i < symbols.length; i++) {
    const [, , , first, last] = symbols[i] as OutlineSymbol;
    if (first > line) break;
    if (line <= last) found = i;
  }
  return found;
}

/** The row that stands for the symbol at `index`: itself, or the folded row that it is under. */
export function rowFor(symbols: OutlineSymbol[], folded: ReadonlySet<string>, index: number): number {
  let row = index;
  for (let i = parentOf(symbols, index); i >= 0; i = parentOf(symbols, i)) {
    if (folded.has(pathOf(symbols, i))) row = i;
  }
  return row;
}

/** What a key does while the outline has the keyboard. */
export type OutlineAction =
  | { do: "select"; index: number }
  | { do: "fold"; index: number; folded: boolean }
  | { do: "choose"; index: number }
  | { do: "leave" };

/**
 * What `key` does with the row at `selected` selected (-1 for none), or null
 * if the key is not one of the outline's.
 */
export function keyAction(key: string, symbols: OutlineSymbol[], folded: ReadonlySet<string>, selected: number): OutlineAction | null {
  const rows = shownRows(symbols, folded);
  const at = rows.indexOf(selected);
  const go = (to: number): OutlineAction | null => {
    const index = rows[Math.max(0, Math.min(rows.length - 1, to))];
    return index === undefined ? null : { do: "select", index };
  };
  switch (key) {
    case "Escape":
      return { do: "leave" };
    case "ArrowDown":
      return go(at + 1);
    case "ArrowUp":
      return go(at < 0 ? 0 : at - 1);
    case "Home":
      return go(0);
    case "End":
      return go(rows.length - 1);
    case "ArrowRight":
      if (at < 0 || !hasChildren(symbols, selected)) return null;
      if (folded.has(pathOf(symbols, selected))) return { do: "fold", index: selected, folded: false };
      return go(at + 1);
    case "ArrowLeft": {
      if (at < 0) return null;
      if (hasChildren(symbols, selected) && !folded.has(pathOf(symbols, selected))) return { do: "fold", index: selected, folded: true };
      const parent = parentOf(symbols, selected);
      return parent >= 0 ? { do: "select", index: parent } : null;
    }
    case "Enter":
      return at >= 0 ? { do: "choose", index: selected } : null;
    default:
      return null;
  }
}
