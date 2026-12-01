import assert from "node:assert/strict";
import { test } from "node:test";
import { failing, switchesOf, switchesPrefix } from "../src/renderer/searchbox.ts";

test("the switches of a minibuffer are read from its options", () => {
  const options = {
    label: [[null, "Search: ", 0]],
    switches: [
      { name: "regexp", text: ".*", title: "Regular expression (M-r)", command: "search.toggle_regexp", on: true },
      { name: "case", text: "Aa", command: "search.toggle_case", on: false },
      { name: "word", text: "W", title: "Whole word (M-w)", command: "search.toggle_word" },
    ],
  };
  assert.deepEqual(switchesOf(options), [
    { name: "regexp", text: ".*", title: "Regular expression (M-r)", command: "search.toggle_regexp", on: true },
    { name: "case", text: "Aa", title: "case", command: "search.toggle_case", on: false },
    { name: "word", text: "W", title: "Whole word (M-w)", command: "search.toggle_word", on: false },
  ]);
});

test("options with no switches, or with something else there, give none", () => {
  assert.deepEqual(switchesOf({}), []);
  assert.deepEqual(switchesOf({ switches: "regexp" }), []);
  assert.deepEqual(switchesOf({ switches: [null, 3, { name: "x" }, { name: "x", text: "X", command: 7 }] }), []);
});

test("a label that says the pattern found nothing or is wrong is a failing one", () => {
  assert.equal(failing("No match: "), true);
  assert.equal(failing("Bad pattern (missing ), unterminated subpattern at position 0): "), true);
  assert.equal(failing("Pattern too slow: "), true);
  assert.equal(failing("Search [1/2]: "), false);
  assert.equal(failing("Searching: "), false);
  assert.equal(failing("Search backward: "), false);
});

test("where the switches are not buttons, the ones that are on are named before the label", () => {
  const switches = switchesOf({
    switches: [
      { name: "regexp", text: ".*", command: "search.toggle_regexp", on: true },
      { name: "case", text: "Aa", command: "search.toggle_case", on: false },
      { name: "word", text: "W", command: "search.toggle_word", on: true },
    ],
  });
  assert.equal(switchesPrefix(switches), "[.* W] ");
  assert.equal(switchesPrefix(switches.map((item) => ({ ...item, on: false }))), "");
  assert.equal(switchesPrefix([]), "");
});
