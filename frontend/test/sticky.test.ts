import assert from "node:assert/strict";
import { test } from "node:test";
import type { Line } from "../src/renderer/model.ts";
import { type Places, type Scope, pinnedHeight, pinnedRows, rowLimit, scopesOf, topBelowPinned } from "../src/renderer/sticky.ts";

const ROW = 20;

/** Every line one row high. */
const even: Places = { top: (line) => (line - 1) * ROW, bottom: (line) => line * ROW };

const line = (text: string): Line => [{}, [[0, text, 0]]];
const scope = (first: number, last: number, depth: number): Scope => ({ first, last, depth, line: line(`line ${first}`) });

// A class from line 1 to line 30 that holds `f`, lines 2 to 20, and `g`,
// lines 21 to 30: the sample of tests/test_frontends.py.
const A = scope(1, 30, 1);
const F = scope(2, 20, 2);
const G = scope(21, 30, 2);
const SCOPES = [A, F, G];

/** The pinned rows at a scroll offset, as [first line of the scope, top of the row]. */
function pinned(scrollTop: number, limit = 5, scopes = SCOPES, places = even): [number, number][] {
  return pinnedRows(scopes, limit, ROW, scrollTop, places).map((row) => [row.scope.first, row.top]);
}

test("nothing is pinned while the first lines of the scopes are in view", () => {
  assert.deepEqual(pinned(0), []);
});

test("a first line is pinned as soon as it starts to go above its slot", () => {
  // The class's line has gone up by two pixels; the line of `f` is in the second slot by then.
  assert.deepEqual(pinned(2), [[1, 0], [2, ROW]]);
  // A fraction of a pixel is the rounding of a scroll offset, not a place.
  assert.deepEqual(pinned(0.4), []);
});

test("the first line of every enclosing scope is pinned, the outer one first", () => {
  assert.deepEqual(pinned(9 * ROW), [[1, 0], [2, ROW]]);
  assert.deepEqual(pinned(24 * ROW), [[1, 0], [21, ROW]]);
});

test("a scope whose first line is in view below the pinned rows is not pinned", () => {
  // Line 21 is at the top of the third row: under no slot of its own yet.
  assert.deepEqual(pinned(18 * ROW), [[1, 0], [2, ROW]]);
});

test("no more rows are pinned than the limit, and the outer scopes are the ones kept", () => {
  assert.deepEqual(pinned(9 * ROW, 1), [[1, 0]]);
  assert.deepEqual(pinned(9 * ROW, 0), []);
  const deep = [scope(1, 90, 1), scope(2, 80, 2), scope(3, 70, 3), scope(4, 60, 4)];
  assert.deepEqual(pinned(40 * ROW, 3, deep), [[1, 0], [2, ROW], [3, 2 * ROW]]);
});

test("the text below a scope pushes its row up and out", () => {
  // Line 20, the last of `f`, ends 12 pixels below the top of the second slot.
  assert.deepEqual(pinned(18 * ROW + 8), [[1, 0], [2, ROW - 8]]);
  // It ends at the top of the slot: the row is gone, and `def g` is where it was.
  assert.deepEqual(pinned(19 * ROW), [[1, 0]]);
  // `def g` goes on up, and is pinned in the slot.
  assert.deepEqual(pinned(19 * ROW + 6), [[1, 0], [21, ROW]]);
});

test("a row that is pushed is the last one", () => {
  // `f` and a scope inside it end on the same line: both would be pushed, and only the outer is drawn.
  const scopes = [A, F, scope(5, 20, 3)];
  assert.deepEqual(pinned(17 * ROW + 10, 5, scopes), [[1, 0], [2, ROW], [5, ROW + 10]]);
  assert.deepEqual(pinned(18 * ROW + 10, 5, scopes), [[1, 0], [2, ROW - 10]]);
});

test("a scope that ends at the top of the view is pinned until its last line has left", () => {
  // Line 30 is the last of the class and of `g`.
  assert.deepEqual(pinned(29 * ROW), [[1, 0]]);
  assert.deepEqual(pinned(29 * ROW + 15), [[1, -15]]);
  assert.deepEqual(pinned(30 * ROW), []);
});

test("the pinned rows reach as far as the bottom of the last of them", () => {
  const rows = (scrollTop: number) => pinnedRows(SCOPES, 5, ROW, scrollTop, even);
  assert.equal(pinnedHeight(rows(0), ROW), 0);
  assert.equal(pinnedHeight(rows(9 * ROW), ROW), 2 * ROW);
  assert.equal(pinnedHeight(rows(18 * ROW + 8), ROW), 2 * ROW - 8);
  assert.equal(pinnedHeight(rows(29 * ROW + 15), ROW), 5);
});

test("a line is where its pixels are, not where its number would put it", () => {
  // Line 1 is three rows high, as a wrapped line is.
  const tall: Places = {
    top: (n) => (n === 1 ? 0 : (n + 1) * ROW),
    bottom: (n) => (n + 2) * ROW,
  };
  // The class's line is leaving, and the line of `f` is still below the second slot.
  assert.deepEqual(pinned(ROW + 10, 5, SCOPES, tall), [[1, 0]]);
  assert.deepEqual(pinned(2 * ROW + 5, 5, SCOPES, tall), [[1, 0], [2, ROW]]);
});

test("a closed scope pins nothing of its own", () => {
  // `f` is folded: its lines after the first have no height, so it ends where line 2 ends.
  const folded: Places = {
    top: (n) => (n <= 2 ? (n - 1) * ROW : n <= 20 ? 2 * ROW : (n - 19) * ROW),
    bottom: (n) => (n <= 2 ? n * ROW : n <= 20 ? 2 * ROW : (n - 18) * ROW),
  };
  // Its row would be pushed by the next line from the start, and so would
  // never be anywhere but over its own line: it is not drawn at all.
  for (let scrollTop = 0; scrollTop <= 3 * ROW; scrollTop += 5) {
    const lines = pinned(scrollTop, 5, SCOPES, folded).map(([first]) => first);
    assert.ok(!lines.includes(2), `the closed scope is pinned at ${scrollTop}`);
  }
  // The line of `g` follows the line of `f` on the screen, and takes the slot.
  assert.deepEqual(pinned(ROW + 5, 5, SCOPES, folded), [[1, 0], [21, ROW]]);
});

test("a line is revealed directly below the rows that are pinned with it there", () => {
  const to = (n: number) => topBelowPinned(n, SCOPES, 5, ROW, even);
  // Line 11 is inside the class and `f`: two rows are above it.
  assert.equal(to(11), 8 * ROW);
  assert.deepEqual(pinned(to(11)), [[1, 0], [2, ROW]]);
  // Lines 1 to 3 are the first lines themselves and the line after: nothing need be pinned.
  assert.equal(to(1), 0);
  assert.equal(to(2), 0);
  assert.equal(to(3), 0);
  assert.deepEqual(pinned(to(3)), []);
  // Line 35 is in no scope.
  assert.equal(to(35), 34 * ROW);
  // With a limit of one row, one row is left for.
  assert.equal(topBelowPinned(11, SCOPES, 1, ROW, even), 9 * ROW);
});

test("a revealed line is never left under a pinned row", () => {
  for (let n = 1; n <= 40; n++) {
    const target = topBelowPinned(n, SCOPES, 5, ROW, even);
    const height = pinnedHeight(pinnedRows(SCOPES, 5, ROW, target, even), ROW);
    assert.ok(even.top(n) >= target + height, `line ${n} is under the pinned rows`);
  }
});

test("at most a quarter of the rows of a view are pinned", () => {
  assert.equal(rowLimit(5, 40 * ROW, ROW), 5);
  assert.equal(rowLimit(5, 12 * ROW, ROW), 3);
  assert.equal(rowLimit(5, 3 * ROW, ROW), 0);
  assert.equal(rowLimit(undefined, 40 * ROW, ROW), 0); // sticky scroll is off for the view
  assert.equal(rowLimit(0, 40 * ROW, ROW), 0);
});

test("the scopes of an event are read, and what is not a scope is left out", () => {
  const sent = [[4, 11, 1, line("class A:")], [5, 8, 2, line("    def f(self):")], "nonsense", [1, 2, 3], [1, 2, 1, "text"]];
  const scopes = scopesOf(sent);
  assert.deepEqual(scopes.map((s) => [s.first, s.last, s.depth]), [[4, 11, 1], [5, 8, 2]]);
  assert.deepEqual(scopes[0]?.line, line("class A:"));
  assert.deepEqual(scopesOf(null), []);
});
