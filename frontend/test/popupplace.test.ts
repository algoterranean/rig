import assert from "node:assert/strict";
import { test } from "node:test";
import { placeAbove, placeBeside, placePopup } from "../src/renderer/popupplace.ts";

const area = { width: 800, height: 600 };
const list = { width: 200, height: 120 };

test("a list is under the line of its place, at the place's left edge", () => {
  assert.deepEqual(placePopup({ left: 100, top: 40, bottom: 58 }, list, area), { left: 100, top: 58, above: false });
});

test("a list that does not fit under its place goes above it", () => {
  assert.deepEqual(placePopup({ left: 100, top: 540, bottom: 558 }, list, area), { left: 100, top: 420, above: true });
  // Just enough room under it: it stays there.
  assert.equal(placePopup({ left: 100, top: 462, bottom: 480 }, list, area).above, false);
});

test("with room on neither side, a list goes where there is more", () => {
  const tall = { width: 200, height: 500 };
  assert.deepEqual(placePopup({ left: 0, top: 100, bottom: 118 }, tall, area), { left: 0, top: 118, above: false });
  assert.deepEqual(placePopup({ left: 0, top: 400, bottom: 418 }, tall, area), { left: 0, top: 0, above: true });
});

test("a list does not go past the right or the left edge", () => {
  assert.equal(placePopup({ left: 700, top: 40, bottom: 58 }, list, area).left, 600);
  assert.equal(placePopup({ left: 100, top: 40, bottom: 58 }, { width: 900, height: 120 }, area).left, 0);
});

// -- text beside a list (doc/LSP.md 7) --

test("the text beside a list goes to its right, with its top at the list's", () => {
  const box = { left: 100, top: 58, width: 200, height: 120 };
  assert.deepEqual(placeBeside(box, { width: 300, height: 80 }, area), { left: 302, top: 58 });
});

test("with no room to the right, the text goes to the left of the list", () => {
  const box = { left: 560, top: 58, width: 200, height: 120 };
  assert.deepEqual(placeBeside(box, { width: 300, height: 80 }, area), { left: 258, top: 58 });
  // With room on neither side it goes where there is more, and never past the left edge.
  const middle = { left: 250, top: 58, width: 300, height: 120 };
  assert.deepEqual(placeBeside(middle, { width: 400, height: 80 }, area), { left: 552, top: 58 });
  const right = { left: 300, top: 58, width: 300, height: 120 };
  assert.deepEqual(placeBeside(right, { width: 400, height: 80 }, area), { left: 0, top: 58 });
});

test("text that is taller than the room under its top is moved up", () => {
  const box = { left: 100, top: 500, width: 200, height: 60 };
  assert.deepEqual(placeBeside(box, { width: 300, height: 250 }, area), { left: 302, top: 350 });
  assert.equal(placeBeside(box, { width: 300, height: 900 }, area).top, 0);
});

// -- a prompt above a box: the input cell of a conversation (doc/ACP.md 26.3) --

test("a prompt goes just above its box, as wide as it", () => {
  const cell = { left: 120, top: 480, width: 560, height: 90 };
  assert.deepEqual(placeAbove(cell, 150, area), { left: 120, top: 324, width: 560, height: 150 });
  assert.deepEqual(placeAbove(cell, 150, area, 0), { left: 120, top: 330, width: 560, height: 150 });
});

test("a prompt with no room above its box goes where a prompt goes", () => {
  assert.equal(placeAbove({ left: 0, top: 100, width: 560, height: 90 }, 150, area), null);
});

test("a box whose top is out of sight has no prompt above it", () => {
  assert.equal(placeAbove({ left: 0, top: 640, width: 560, height: 90 }, 150, area), null);
  assert.equal(placeAbove({ left: 0, top: -20, width: 560, height: 90 }, 150, area), null);
  assert.equal(placeAbove({ left: 0, top: 480, width: 0, height: 0 }, 150, area), null);
});
