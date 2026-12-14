import assert from "node:assert/strict";
import { test } from "node:test";
import { type OutlineSymbol, currentSymbol, foldTop, hasChildren, keyAction, parentOf, pathOf, rowFor, shownRows, topFolded, topParents } from "../src/renderer/outlinerows.ts";

// class Shape (4-9) with area (5-6) and draw (8-9), in which is inner (9-9); then main (12-13).
const SYMBOLS: OutlineSymbol[] = [
  ["Shape", "class", 0, 4, 9],
  ["area", "method", 1, 5, 6],
  ["draw", "method", 1, 8, 9],
  ["inner", "function", 2, 9, 9],
  ["main", "function", 0, 12, 13],
];
const none = new Set<string>();
const folded = (...indexes: number[]) => new Set(indexes.map((index) => pathOf(SYMBOLS, index)));

test("a symbol with deeper symbols after it has children, and each knows its parent", () => {
  assert.deepEqual(SYMBOLS.map((_, i) => hasChildren(SYMBOLS, i)), [true, false, true, false, false]);
  assert.deepEqual(SYMBOLS.map((_, i) => parentOf(SYMBOLS, i)), [-1, 0, 0, 2, -1]);
});

test("a symbol is known among the folded by its name under its parents' names", () => {
  assert.equal(pathOf(SYMBOLS, 3), "Shape\u0000draw\u0000inner");
  assert.equal(pathOf(SYMBOLS, 4), "main");
});

test("the rows under a folded row are not shown", () => {
  assert.deepEqual(shownRows(SYMBOLS, none), [0, 1, 2, 3, 4]);
  assert.deepEqual(shownRows(SYMBOLS, folded(2)), [0, 1, 2, 4]);
  assert.deepEqual(shownRows(SYMBOLS, folded(0)), [0, 4]);
  assert.deepEqual(shownRows(SYMBOLS, folded(0, 2)), [0, 4]);
  assert.deepEqual(shownRows([], none), []);
});

test("the symbol that holds the cursor is the innermost whose lines hold its line", () => {
  assert.equal(currentSymbol(SYMBOLS, 1), -1);
  assert.equal(currentSymbol(SYMBOLS, 4), 0);
  assert.equal(currentSymbol(SYMBOLS, 5), 1);
  assert.equal(currentSymbol(SYMBOLS, 7), 0); // between two methods: the class
  assert.equal(currentSymbol(SYMBOLS, 9), 3);
  assert.equal(currentSymbol(SYMBOLS, 10), -1); // between the class and the function
  assert.equal(currentSymbol(SYMBOLS, 13), 4);
});

test("a symbol under a folded row is stood for by that row", () => {
  assert.equal(rowFor(SYMBOLS, none, 3), 3);
  assert.equal(rowFor(SYMBOLS, folded(2), 3), 2);
  assert.equal(rowFor(SYMBOLS, folded(0, 2), 3), 0); // the outermost that is folded
  assert.equal(rowFor(SYMBOLS, folded(0), 4), 4);
});

test("the arrows move over the rows that are shown", () => {
  assert.deepEqual(keyAction("ArrowDown", SYMBOLS, none, 0), { do: "select", index: 1 });
  assert.deepEqual(keyAction("ArrowDown", SYMBOLS, folded(0), 0), { do: "select", index: 4 });
  assert.deepEqual(keyAction("ArrowDown", SYMBOLS, none, 4), { do: "select", index: 4 }); // the last stays
  assert.deepEqual(keyAction("ArrowUp", SYMBOLS, folded(2), 4), { do: "select", index: 2 });
  assert.deepEqual(keyAction("ArrowUp", SYMBOLS, none, -1), { do: "select", index: 0 });
  assert.deepEqual(keyAction("Home", SYMBOLS, none, 3), { do: "select", index: 0 });
  assert.deepEqual(keyAction("End", SYMBOLS, none, 0), { do: "select", index: 4 });
  assert.equal(keyAction("ArrowDown", [], none, -1), null);
});

test("right unfolds a row or goes into it, and left folds it or goes to its parent", () => {
  assert.deepEqual(keyAction("ArrowRight", SYMBOLS, folded(0), 0), { do: "fold", index: 0, folded: false });
  assert.deepEqual(keyAction("ArrowRight", SYMBOLS, none, 0), { do: "select", index: 1 });
  assert.equal(keyAction("ArrowRight", SYMBOLS, none, 1), null); // nothing under it
  assert.deepEqual(keyAction("ArrowLeft", SYMBOLS, none, 2), { do: "fold", index: 2, folded: true });
  assert.deepEqual(keyAction("ArrowLeft", SYMBOLS, folded(2), 2), { do: "select", index: 0 });
  assert.deepEqual(keyAction("ArrowLeft", SYMBOLS, none, 1), { do: "select", index: 0 });
  assert.equal(keyAction("ArrowLeft", SYMBOLS, none, 4), null); // at the top, with nothing to fold
});

test("return chooses the row, escape leaves, and other keys are not the outline's", () => {
  assert.deepEqual(keyAction("Enter", SYMBOLS, none, 2), { do: "choose", index: 2 });
  assert.equal(keyAction("Enter", SYMBOLS, none, -1), null);
  assert.deepEqual(keyAction("Escape", SYMBOLS, none, 2), { do: "leave" });
  assert.equal(keyAction("x", SYMBOLS, none, 2), null);
});

test("the rows at the top fold together, and unfold together once they are all folded", () => {
  // Only a row with rows under it folds: `main` has none.
  assert.deepEqual(topParents(SYMBOLS), [pathOf(SYMBOLS, 0)]);
  assert.equal(topFolded(SYMBOLS, none), false);
  const all = foldTop(SYMBOLS, none);
  assert.deepEqual(all, folded(0));
  assert.deepEqual(shownRows(SYMBOLS, all), [0, 4]);
  assert.equal(topFolded(SYMBOLS, all), true);
  assert.deepEqual(foldTop(SYMBOLS, all), none);
  // A fold further down is kept both ways.
  assert.deepEqual(foldTop(SYMBOLS, folded(2)), folded(0, 2));
  assert.deepEqual(foldTop(SYMBOLS, folded(0, 2)), folded(2));
  // With nothing to fold, nothing is folded, and they are not said to be.
  const flat: OutlineSymbol[] = [["a", "function", 0, 1, 2], ["b", "function", 0, 3, 4]];
  assert.equal(topFolded(flat, none), false);
  assert.deepEqual(foldTop(flat, none), none);
});
