import assert from "node:assert/strict";
import { test } from "node:test";
import { type Pull, dragShares, pointAfter, pullCount, pullKey, pullLabel, sharesOf } from "../src/renderer/pulllines.ts";

const pull = (number: number, title: string, more: Partial<Pull> = {}): Pull => ({
  number,
  title,
  draft: false,
  url: `https://github.com/owner/repo/pull/${number}`,
  current: false,
  ...more,
});

const PULLS = [pull(9, "Draft work", { draft: true }), pull(8, "This branch", { current: true }), pull(7, "Older")];

test("a line is the number, draft for a draft, and the title", () => {
  assert.deepEqual(pullLabel(PULLS[0] as Pull), { number: "#9", draft: "draft", title: "Draft work" });
  assert.deepEqual(pullLabel(PULLS[1] as Pull), { number: "#8", draft: null, title: "This branch" });
});

test("the heading counts the pull requests, and says nothing in place of a message", () => {
  assert.equal(pullCount({ repository: "owner/repo", pulls: PULLS, message: null }), "3");
  assert.equal(pullCount({ repository: "owner/repo", pulls: [], message: "No open pull requests" }), "");
  assert.equal(pullCount(null), "");
});

test("the keys move between the lines and stop at the ends", () => {
  assert.deepEqual(pullKey("ArrowDown", PULLS, 0), { kind: "move", to: 1 });
  assert.deepEqual(pullKey("n", PULLS, 2), { kind: "move", to: 2 });
  assert.deepEqual(pullKey("p", PULLS, 0), { kind: "move", to: 0 });
  assert.deepEqual(pullKey("ArrowUp", PULLS, 2), { kind: "move", to: 1 });
  assert.deepEqual(pullKey("Home", PULLS, 2), { kind: "move", to: 0 });
  assert.deepEqual(pullKey("End", PULLS, 0), { kind: "move", to: 2 });
  assert.deepEqual(pullKey("ArrowDown", [], 0), { kind: "none" });
});

test("return opens the pull request at the point, and the other keys do what the pane says", () => {
  assert.deepEqual(pullKey("Enter", PULLS, 1), { kind: "open", number: 8 });
  assert.deepEqual(pullKey("Enter", [], 0), { kind: "none" });
  assert.deepEqual(pullKey("g", PULLS, 0), { kind: "refresh" });
  assert.deepEqual(pullKey("Tab", PULLS, 0), { kind: "fold" });
  assert.deepEqual(pullKey("Escape", PULLS, 0), { kind: "leave" });
  assert.deepEqual(pullKey("x", PULLS, 0), { kind: "none" });
});

test("the point stays on its pull request, or at its place when that has gone", () => {
  assert.equal(pointAfter(PULLS, 7, 0), 2);
  assert.equal(pointAfter(PULLS, 42, 1), 1);
  assert.equal(pointAfter(PULLS, 42, 10), 2);
  assert.equal(pointAfter(PULLS, null, 0), 0);
  assert.equal(pointAfter([], 7, 3), 0);
});

test("the shares are a number above nothing for each of the four panes, or the same for each", () => {
  assert.deepEqual(sharesOf([2, 0.5, 0.5, 1]), [2, 0.5, 0.5, 1]);
  assert.deepEqual(sharesOf(undefined), [1, 1, 1, 1]);
  assert.deepEqual(sharesOf([1, 1, 1]), [1, 1, 1, 1]);
  assert.deepEqual(sharesOf([1, 0, 1, 1]), [1, 1, 1, 1]);
  assert.deepEqual(sharesOf([1, Number.NaN, 1, 1]), [1, 1, 1, 1]);
});

test("a drag moves height between the two panes beside the line, and leaves the others", () => {
  // The line below git, up by 100.
  assert.deepEqual(dragShares([1, 1, 1, 1], [300, 300, 300, 300], 1, 2, -100, 60), [1, 0.6667, 1.3333, 1]);
  // The line below the files, down by 150.
  assert.deepEqual(dragShares([1, 1, 1, 1], [300, 300, 300, 300], 0, 1, 150, 60), [1.5, 0.5, 1, 1]);
  // The line above Linear while the pull requests are folded: git gives the height.
  assert.deepEqual(dragShares([1, 1, 1, 1], [300, 300, 20, 300], 1, 3, 150, 60), [1, 1.5, 1, 0.5]);
});

test("a drag leaves each pane at least its least height", () => {
  assert.deepEqual(dragShares([1, 1, 1, 1], [300, 300, 300, 300], 0, 1, 1000, 60), [1.8, 0.2, 1, 1]);
  assert.deepEqual(dragShares([1, 1, 1, 1], [300, 300, 300, 300], 0, 1, -1000, 60), [0.2, 1.8, 1, 1]);
  // Panes too low for the least height share what there is evenly.
  assert.deepEqual(dragShares([1, 1, 1, 1], [40, 40, 300, 300], 0, 1, 30, 60), [1, 1, 1, 1]);
  // A line with no pane below it moves nothing.
  assert.deepEqual(dragShares([1, 1, 1, 1], [300, 300, 300, 300], 3, 4, 30, 60), [1, 1, 1, 1]);
});
