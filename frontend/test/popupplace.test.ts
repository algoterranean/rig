import assert from "node:assert/strict";
import { test } from "node:test";
import { placePopup } from "../src/renderer/popupplace.ts";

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
