// Sticky scroll (FRONTEND 5.7): which rows are pinned at the top of a view.
//
// The engine sends the scopes of the buffer (ENGINE 4.3): for each, its first
// and last lines and its first line as it is drawn.  The frontend chooses the
// rows, because it scrolls without asking the engine.  These functions take
// the scopes and where the lines are, and no page, so that they can be tested
// as they are.  `rig/frontends/monolayout.py` has the same rule in whole rows.

import type { Line } from "./model.ts";

export interface Scope {
  first: number;
  last: number;
  /** 1 for a scope that is inside no other. */
  depth: number;
  /** Line `first` as it is drawn: it may not be among the lines that the view holds. */
  line: Line;
}

/** Where the lines are, in pixels from the top of the text: a line's top edge, and its bottom edge. */
export interface Places {
  top(line: number): number;
  bottom(line: number): number;
}

export interface PinnedRow {
  scope: Scope;
  /** Where the row's top edge is, in pixels below the top of the view.  Less than its slot when it is pushed out. */
  top: number;
}

// A scroll offset is rounded to device pixels, so an edge that is meant to be
// exactly at a slot can be a fraction of a pixel off it.
const NEAR = 0.5;

/** The scopes of a `scopes` event.  An entry that is not a scope is left out. */
export function scopesOf(sent: unknown): Scope[] {
  if (!Array.isArray(sent)) return [];
  const scopes: Scope[] = [];
  for (const entry of sent) {
    if (!Array.isArray(entry)) continue;
    const [first, last, depth, line] = entry as unknown[];
    if (typeof first !== "number" || typeof last !== "number" || typeof depth !== "number") continue;
    if (!Array.isArray(line) || typeof line[0] !== "object" || line[0] === null || !Array.isArray(line[1])) continue;
    scopes.push({ first, last, depth, line: line as unknown as Line });
  }
  return scopes;
}

/**
 * The most rows that are pinned in a view of `pageHeight` pixels: the number
 * that the engine gave (`win_info.sticky`), and never more than a quarter of
 * the rows of the view, so that a small window keeps its text.
 */
export function rowLimit(sticky: number | undefined, pageHeight: number, rowHeight: number): number {
  if (typeof sticky !== "number" || !(sticky > 0) || !(rowHeight > 0)) return 0;
  return Math.max(0, Math.min(Math.floor(sticky), Math.floor(Math.floor(pageHeight / rowHeight) / 4)));
}

/**
 * The rows that are pinned when the view is scrolled to `scrollTop`.
 *
 * The scopes are in the order of their first lines, an outer scope before the
 * ones inside it.  Row i has the slot that starts i rows below the top of the
 * view.  A scope takes the next free slot when the top of its first line is
 * above the top of the slot and the bottom of its last line is below it.  Its
 * row is in the slot, or higher when the scope ends less than a row below the
 * slot's top: the row then ends where the scope ends, and the text below the
 * scope pushes it out.  A row that is pushed is the last.  A scope that is
 * closed (ENGINE 5.9) ends where its first line ends, and gets no row.
 */
export function pinnedRows(scopes: readonly Scope[], limit: number, rowHeight: number, scrollTop: number, places: Places): PinnedRow[] {
  const rows: PinnedRow[] = [];
  for (const scope of scopes) {
    if (rows.length >= limit) break;
    const slot = rows.length * rowHeight;
    const lineTop = places.top(scope.first) - scrollTop;
    if (!(lineTop < slot - NEAR)) continue;
    const end = places.bottom(scope.last) - scrollTop;
    if (!(end > slot + NEAR)) continue;
    const top = Math.min(slot, end - rowHeight);
    // A row that would be no lower than its own line shows nothing that the
    // line does not: a closed fold, which ends where its first line ends.
    if (top <= lineTop + NEAR) continue;
    rows.push({ scope, top });
    if (top < slot) break;
  }
  return rows;
}

/** How far below the top of the view the pinned rows reach. */
export function pinnedHeight(rows: readonly PinnedRow[], rowHeight: number): number {
  const last = rows[rows.length - 1];
  return last ? Math.max(0, last.top + rowHeight) : 0;
}

/**
 * The scroll offset that puts `line` directly below the rows that are pinned
 * with it there.  How many are pinned depends on the offset, so the offset is
 * moved up until the line is clear of them.
 */
export function topBelowPinned(line: number, scopes: readonly Scope[], limit: number, rowHeight: number, places: Places): number {
  const lineTop = places.top(line);
  let target = lineTop;
  for (let pass = 0; pass <= limit + 1; pass++) {
    const height = pinnedHeight(pinnedRows(scopes, limit, rowHeight, target, places), rowHeight);
    if (lineTop >= target + height - NEAR || target <= 0) break;
    target = Math.max(0, lineTop - height);
  }
  return target;
}
