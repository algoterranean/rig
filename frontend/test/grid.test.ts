import assert from "node:assert/strict";
import { test } from "node:test";
import { gridPadding, gridSize, gridTop, wheelTurns } from "../src/renderer/grid.ts";

test("the columns and rows that fit", () => {
  assert.deepEqual(gridSize(800, 400, 8, 20), [100, 20]);
  assert.deepEqual(gridSize(807.9, 419, 8, 20), [100, 20]);
  // A measured width may be a hair short of what it is.
  assert.deepEqual(gridSize(799.96, 399.9, 8, 20), [100, 20]);
  assert.deepEqual(gridSize(3, 5, 8, 20), [1, 1]);
});

test("a view that is not laid out has no size to report", () => {
  assert.equal(gridSize(0, 400, 8, 20), null);
  assert.equal(gridSize(800, 0, 8, 20), null);
  assert.equal(gridSize(800, 400, 0, 20), null);
});

test("what is left below the whole rows", () => {
  assert.equal(gridPadding(400, 20), 0);
  assert.equal(gridPadding(413, 20), 13);
  assert.equal(gridPadding(7, 20), 0);
  assert.equal(gridPadding(0, 20), 0);
});

test("the line the grid starts at when its last row is the last line", () => {
  assert.equal(gridTop(120, 413, 20), 101);
  assert.equal(gridTop(20, 413, 20), 1);
  assert.equal(gridTop(5, 413, 20), 1);
});

test("small movements of a wheel add up to turns", () => {
  let state = wheelTurns(0, 25, 60);
  assert.deepEqual(state, { turns: 0, pending: 25 });
  state = wheelTurns(state.pending, 40, 60);
  assert.deepEqual(state, { turns: 1, pending: 5 });
  assert.deepEqual(wheelTurns(0, -130, 60), { turns: -2, pending: -10 });
});

test("a turn the other way starts again, and a fling is bounded", () => {
  assert.deepEqual(wheelTurns(50, -20, 60), { turns: 0, pending: -20 });
  assert.deepEqual(wheelTurns(0, 6000, 60), { turns: 5, pending: 0 });
  assert.deepEqual(wheelTurns(10, 5, 0), { turns: 0, pending: 0 });
});
