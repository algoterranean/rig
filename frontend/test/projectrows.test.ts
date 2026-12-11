import assert from "node:assert/strict";
import { test } from "node:test";
import { MOST, waitingCount, waitingText, waitingTitle } from "../src/renderer/projectrows.ts";

test("a project with no session that waits shows nothing", () => {
  assert.equal(waitingText(0), "");
  assert.equal(waitingTitle(0), "");
});

test("an engine that sends no count is one that has none", () => {
  for (const sent of [undefined, null, "3", Number.NaN, Number.POSITIVE_INFINITY, -2, 0.5]) {
    assert.equal(waitingCount(sent), 0);
    assert.equal(waitingText(sent), "");
    assert.equal(waitingTitle(sent), "");
  }
});

test("the number is written out, with two digits too", () => {
  assert.equal(waitingText(1), "1");
  assert.equal(waitingText(9), "9");
  assert.equal(waitingText(10), "10");
  assert.equal(waitingText(30), "30");
  assert.equal(waitingText(MOST), "99");
});

test("a number that would take three digits is cut, and the tooltip is exact", () => {
  assert.equal(waitingText(MOST + 1), "99+");
  assert.equal(waitingText(1234), "99+");
  assert.equal(waitingTitle(1234), "1234 sessions with agents wait for you");
});

test("the tooltip says what the number counts", () => {
  assert.equal(waitingTitle(1), "1 session with an agent waits for you");
  assert.equal(waitingTitle(3), "3 sessions with agents wait for you");
});
