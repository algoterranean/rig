// What the key menu's panel shows, worked out apart from the page (doc/KEYMENUS.md 6).

import assert from "node:assert/strict";
import { test } from "node:test";

import { itemName, keysToSend, keyText, type KeyMenuItem, reachable } from "../src/renderer/keymenu.ts";
import { FrameModel } from "../src/renderer/model.ts";

const item = (more: Partial<KeyMenuItem> = {}): KeyMenuItem => ({ keys: ["s"], label: "stage", kind: "command", stay: false, enabled: true, ...more });

test("keys are written in key notation, with a space between two", () => {
  assert.equal(keyText(["s"]), "s");
  assert.equal(keyText(["g", "o"]), "g o");
  assert.equal(keyText(["<space>"]), "<space>");
});

test("an item is reachable while the keys typed so far begin its keys", () => {
  assert.equal(reachable(["g", "o"], []), true);
  assert.equal(reachable(["g", "o"], ["g"]), true);
  assert.equal(reachable(["s"], ["g"]), false);
  assert.equal(reachable(["g"], ["g", "o"]), false);
});

test("a click sends the keys of the item that have not been typed yet", () => {
  assert.deepEqual(keysToSend(["s"], []), ["s"]);
  assert.deepEqual(keysToSend(["g", "o"], []), ["g", "o"]);
  // `g` was typed: a click on `g o` is `o`, and not `g g o`.
  assert.deepEqual(keysToSend(["g", "o"], ["g"]), ["o"]);
  // The keys typed so far do not lead to the item: a click on it does nothing.
  assert.equal(keysToSend(["s"], ["g"]), null);
  assert.equal(keysToSend(["o"], ["g"]), null);
});

test("an item's name says its keys, its label and what else the panel shows of it", () => {
  assert.equal(itemName(item()), "s: stage");
  assert.equal(itemName(item({ keys: ["g", "o"], label: "git", kind: "menu" })), "g o: git, menu");
  assert.equal(itemName(item({ label: "wrap", value: "on" })), "s: wrap, on");
  assert.equal(itemName(item({ enabled: false })), "s: stage, not available");
});

test("the model holds the key menu that the engine last described, until a reset", () => {
  const frame = new FrameModel();
  assert.equal(frame.keymenu, null);
  const menu = { name: "main", title: "Main", back: [], pending: [], columns: [{ heading: "A", items: [item()] }] };
  frame.apply([["keymenu", menu]]);
  assert.deepEqual(frame.keymenu, menu);
  frame.apply([["keymenu", null]]);
  assert.equal(frame.keymenu, null);
  frame.apply([["keymenu", menu], ["reset"]]);
  assert.equal(frame.keymenu, null);
});
