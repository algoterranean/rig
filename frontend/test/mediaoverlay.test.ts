import assert from "node:assert/strict";
import { test } from "node:test";
import { overlayKey } from "../src/renderer/mediaoverlay.ts";

const key = (name: string, mods: { ctrl?: boolean; meta?: boolean; alt?: boolean } = {}) => ({
  key: name,
  ctrlKey: mods.ctrl ?? false,
  metaKey: mods.meta ?? false,
  altKey: mods.alt ?? false,
});

test("escape and C-g close the enlarged picture", () => {
  assert.equal(overlayKey(key("Escape")), "close");
  assert.equal(overlayKey(key("g", { ctrl: true })), "close");
  assert.equal(overlayKey(key("G", { ctrl: true })), "close");
  // Only C-g: with another modifier it is some other key.
  assert.equal(overlayKey(key("g", { ctrl: true, meta: true })), null);
});

test("the keys of an image's view change its size", () => {
  assert.equal(overlayKey(key("+")), "zoom_in");
  assert.equal(overlayKey(key("=")), "zoom_in");
  assert.equal(overlayKey(key("-")), "zoom_out");
  assert.equal(overlayKey(key("0")), "zoom_fit");
  assert.equal(overlayKey(key("1")), "zoom_actual");
});

test("any other key does nothing, and is not the text's", () => {
  assert.equal(overlayKey(key("a")), null);
  assert.equal(overlayKey(key("Enter")), null);
  assert.equal(overlayKey(key("-", { meta: true })), null);
  assert.equal(overlayKey(key("1", { alt: true })), null);
});
