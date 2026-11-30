// A view that is a grid of cells, such as a terminal's screen
// (doc/TERMINAL.md 6).  What is worked out here is apart from the page, so
// that it can be tested without one.

/** The columns and rows of the default face that a space of a width and a height has room for. */
export function gridSize(width: number, height: number, charWidth: number, lineHeight: number): [cols: number, rows: number] | null {
  if (!(width > 0 && height > 0 && charWidth > 0 && lineHeight > 0)) return null; // not laid out
  // A width that is a hair short of a whole number of characters, as a
  // measured one can be, still has room for them.
  return [Math.max(1, Math.floor(width / charWidth + 0.01)), Math.max(1, Math.floor(height / lineHeight + 0.01))];
}

/** What is left of a height below the whole rows that fit in it, in pixels. */
export function gridPadding(height: number, lineHeight: number): number {
  if (!(height > 0 && lineHeight > 0)) return 0;
  const rows = Math.max(1, Math.floor(height / lineHeight + 0.01));
  return Math.max(0, height - rows * lineHeight);
}

/** The first of the lines that are the grid's rows, when the last of them is the last line of the text. */
export function gridTop(lineCount: number, height: number, lineHeight: number): number {
  const rows = lineHeight > 0 ? Math.max(1, Math.floor(height / lineHeight + 0.01)) : 1;
  return Math.max(1, lineCount - rows + 1);
}

/**
 * The turns of a wheel that a movement amounts to, with what was left over
 * from the movements before it.  A trackpad sends many small movements, and
 * a program is told of whole turns: one for each `unit` pixels.  No more
 * than `most` are told of at once.
 */
export function wheelTurns(pending: number, delta: number, unit: number, most = 5): { turns: number; pending: number } {
  if (!(unit > 0) || !Number.isFinite(delta)) return { turns: 0, pending: 0 };
  // A turn the other way starts again: what was left over was going the other way.
  let total = Math.sign(pending) === -Math.sign(delta) ? delta : pending + delta;
  const turns = Math.trunc(total / unit);
  total -= turns * unit;
  const told = Math.max(-most, Math.min(most, turns));
  return { turns: told === 0 ? 0 : told, pending: total }; // never -0
}
