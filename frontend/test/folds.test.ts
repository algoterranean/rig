import assert from "node:assert/strict";
import { test } from "node:test";
import { isHidden, nearestShown, shownBetween, stepShown } from "../src/renderer/folds.ts";
import { HeightIndex } from "../src/renderer/heights.ts";
import { type Line, ViewModel } from "../src/renderer/model.ts";

const shown = (): Line => [{}, []];
const hidden = (): Line => [{ hidden: true }, []];

/** A view of `count` lines that holds all of them, with the lines `from` to `to` hidden. */
function setup(count: number, from: number, to: number, estimate = 10) {
  const view = new ViewModel(1);
  view.info = { line_count: count, wrap: true, tab_width: 8, gutter: [] };
  const index = new HeightIndex(view, estimate);
  view.observer = index;
  const lines = Array.from({ length: count }, (_, i) => (i + 1 >= from && i + 1 <= to ? hidden() : shown()));
  view.splice(1, count, lines);
  return { view, index };
}

test("a line is hidden when the engine says so", () => {
  assert.equal(isHidden(hidden()), true);
  assert.equal(isHidden(shown()), false);
  assert.equal(isHidden(undefined), false); // a line that is not held is taken to be on show
});

test("lines on show are counted without the hidden ones", () => {
  const { view } = setup(20, 5, 10);
  assert.equal(shownBetween(view, 1, 20), 14);
  assert.equal(shownBetween(view, 4, 11), 2);
  assert.equal(shownBetween(view, 6, 9), 0);
});

test("stepping by lines on show passes over a closed fold", () => {
  const { view } = setup(20, 5, 10);
  assert.equal(stepShown(view, 4, 1), 11);
  assert.equal(stepShown(view, 11, -1), 4);
  assert.equal(stepShown(view, 2, 5), 13);
  assert.equal(stepShown(view, 18, 10), 20); // no further than the last line
  assert.equal(stepShown(view, 3, -10), 1);
});

test("stepping stops at the last line on show when the buffer ends in a fold", () => {
  const { view } = setup(20, 15, 20);
  assert.equal(stepShown(view, 12, 5), 14);
  assert.equal(nearestShown(view, 17, -1), 14);
  assert.equal(nearestShown(view, 17, 1), 17); // nothing on show that way: it is left
  assert.equal(nearestShown(view, 3, 1), 3);
});

test("a hidden line has no height, and the lines after it move up", () => {
  const { index } = setup(20, 5, 10);
  assert.equal(index.height(4), 10);
  assert.equal(index.height(5), 0);
  assert.equal(index.top(5), 40);
  assert.equal(index.top(11), 40); // straight after the fold's first line
  assert.equal(index.top(12), 50);
  assert.equal(index.total, 140);
  assert.equal(index.isMeasured(7), true);
  assert.equal(index.measure(7, 12), false); // nothing to measure
});

test("a place on the page is in a line on show, never in a hidden one", () => {
  const { index } = setup(20, 5, 10);
  assert.deepEqual(index.lineAt(35), { line: 4, offset: 5 });
  assert.deepEqual(index.lineAt(40), { line: 11, offset: 0 });
  assert.deepEqual(index.lineAt(45), { line: 11, offset: 5 });
});

test("a fold that is opened gives its lines their height again", () => {
  const { view, index } = setup(20, 5, 10);
  view.splice(5, 6, Array.from({ length: 6 }, shown));
  assert.equal(index.height(5), 10);
  assert.equal(index.top(11), 100);
  assert.equal(index.total, 200);
});
