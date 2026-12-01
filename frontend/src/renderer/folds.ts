// Lines inside a closed fold (ENGINE 4.3, 5.9).  The engine sends such a line
// with its number and nothing in it: `[{"hidden": true}, []]`.  It has no
// height and no element, and counting rows passes over it.  These functions
// take the model alone, so that they can be tested without a page.

import type { Line, ViewModel } from "./model.ts";

export function isHidden(line: Line | undefined): boolean {
  return line !== undefined && line[0].hidden === true;
}

/** How many of the lines `first` to `last` are on show.  A line that is not held counts as shown. */
export function shownBetween(view: ViewModel, first: number, last: number): number {
  let count = 0;
  for (let n = first; n <= last; n++) if (!isHidden(view.line(n))) count += 1;
  return count;
}

/**
 * The line `count` shown lines away from `line`, towards the end when `count`
 * is positive.  It stops at the first and last line of the buffer, and at the
 * last shown line before them if the lines beyond are hidden.
 */
export function stepShown(view: ViewModel, line: number, count: number): number {
  const step = count > 0 ? 1 : -1;
  let left = Math.abs(count);
  let at = line;
  let reached = line;
  while (left > 0) {
    at += step;
    if (at < 1 || at > view.lineCount) break;
    if (isHidden(view.line(at))) continue;
    reached = at;
    left -= 1;
  }
  return reached;
}

/** `line`, or if it is hidden the nearest shown line in the direction `step` (1 or -1), or `line` if there is none. */
export function nearestShown(view: ViewModel, line: number, step: number): number {
  let at = line;
  while (at >= 1 && at <= view.lineCount && isHidden(view.line(at))) at += step;
  return at >= 1 && at <= view.lineCount ? at : line;
}
