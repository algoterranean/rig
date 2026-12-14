import assert from "node:assert/strict";
import { test } from "node:test";

import { fieldOf } from "../src/renderer/field.ts";

test("a field of one line has no lines, no width and no row", () => {
  assert.deepEqual(fieldOf({ minibuffer: 3, covers: 0 }), { lines: null, columns: null, info: null, below: [], above: [] });
  // What is for a field of several lines is passed over without them.
  assert.deepEqual(fieldOf({ minibuffer: 3, width: 80, info: ["a", "b"] }), { lines: null, columns: null, info: null, below: [], above: [] });
});

test("a field of several lines says how many are shown", () => {
  assert.deepEqual(fieldOf({ minibuffer: 3, lines: [2, 12] }), { lines: [2, 12], columns: null, info: null, below: [], above: [] });
  // At least one line, and never fewer at most than at least.
  assert.deepEqual(fieldOf({ lines: [0, 0] }).lines, [1, 1]);
  assert.deepEqual(fieldOf({ lines: [3, 1] }).lines, [3, 3]);
  assert.deepEqual(fieldOf({ lines: ["x"] }).lines, [1, 1]);
});

test("the width is a whole number of columns, or nothing", () => {
  assert.equal(fieldOf({ lines: [2, 12], width: 80 }).columns, 80);
  assert.equal(fieldOf({ lines: [2, 12], width: 80.7 }).columns, 80);
  for (const width of [0, -4, "80", null, Number.NaN, Number.POSITIVE_INFINITY]) {
    assert.equal(fieldOf({ lines: [2, 12], width }).columns, null);
  }
});

test("the row of information has a left and a right, and is not there when both are empty", () => {
  const plain = (text: string) => ({ text, command: null, meter: null, title: null, tone: null, symbol: null });
  assert.deepEqual(fieldOf({ lines: [2, 12], info: ["Auto", "Large"] }).info, [[plain("Auto")], [plain("Large")]]);
  assert.deepEqual(fieldOf({ lines: [2, 12], info: ["", "Large"] }).info, [[], [plain("Large")]]);
  assert.deepEqual(fieldOf({ lines: [2, 12], info: ["Auto"] }).info, [[plain("Auto")], []]);
  assert.deepEqual(fieldOf({ lines: [2, 12], info: [7, "Large", "more"] }).info, [[], [plain("Large")]]);
  for (const info of [["", ""], [], "Auto", null, [[], []]]) assert.equal(fieldOf({ lines: [2, 12], info }).info, null);
});

test("a side of the row may be items, each a text and the command that a click on it runs", () => {
  const info = [
    [{ text: "Default", command: ["agent.choose", "mode"] }],
    [{ text: "Large", command: ["agent.choose", "model"] }, { text: "High", command: ["agent.choose", "effort"] }, { text: "plain" }],
  ];
  const item = (text: string, command: string[] | null) => ({ text, command, meter: null, title: null, tone: null, symbol: null });
  assert.deepEqual(fieldOf({ lines: [2, 12], info }).info, [
    [item("Default", ["agent.choose", "mode"])],
    [item("Large", ["agent.choose", "model"]), item("High", ["agent.choose", "effort"]), item("plain", null)],
  ]);
  // What is not an item is left out, and a command that is not a list of texts is none.
  const odd = [[{ text: "" }, { command: ["x"] }, 3], [{ text: "a", command: ["x", 1] }, { text: "b", command: [] }]];
  assert.deepEqual(fieldOf({ lines: [2, 12], info: odd }).info, [[], [item("a", null), item("b", null)]]);
});

test("an item may be a meter, a share from 0 to 1, with no text and a title", () => {
  const info = [[], [{ text: "", meter: 0.265, title: "Context: 53k of 200k tokens (26%)" }]];
  assert.deepEqual(fieldOf({ lines: [2, 12], info }).info, [
    [],
    [{ text: "", command: null, meter: 0.265, title: "Context: 53k of 200k tokens (26%)", tone: null, symbol: null }],
  ]);
  // A share past either end is held to it; one that is not a number makes no meter, and with no text no item.
  const meters = (meter: unknown) => fieldOf({ lines: [2, 12], info: ["", [{ text: "", meter }]] }).info?.[1].map((i) => i.meter);
  assert.deepEqual(meters(1.7), [1]);
  assert.deepEqual(meters(-2), [0]);
  assert.equal(meters("half"), undefined);
  assert.equal(meters(Number.NaN), undefined);
});

test("under the field, at its right, may be items, such as a ring of a plan's limits with its colour", () => {
  const ring = { text: "", meter: 0, title: "Plan limits: not reported", tone: "unknown", command: ["agent.quota"] };
  assert.deepEqual(fieldOf({ lines: [2, 12], below: [ring] }).below, [
    { text: "", command: ["agent.quota"], meter: 0, title: "Plan limits: not reported", tone: "unknown", symbol: null },
  ]);
  // A tone that is not known is none; a field of one line has nothing under it.
  assert.equal(fieldOf({ lines: [2, 12], below: [{ ...ring, tone: "red" }] }).below[0]?.tone, null);
  assert.deepEqual(fieldOf({ below: [ring] }).below, []);
});

test("an item may be an icon with no text, such as the button that attaches files", () => {
  const attach = { text: "", symbol: "plus", title: "Attach files", command: ["agent.attach"] };
  assert.deepEqual(fieldOf({ lines: [2, 12], info: [[attach], []] }).info, [
    [{ text: "", command: ["agent.attach"], meter: null, title: "Attach files", tone: null, symbol: "plus" }],
    [],
  ]);
  // A symbol that is not a name is none, and with no text it makes no item.
  assert.equal(fieldOf({ lines: [2, 12], info: [[{ ...attach, symbol: 3 }], []] }).info, null);
  assert.equal(fieldOf({ lines: [2, 12], info: [[{ ...attach, symbol: "" }], []] }).info, null);
});

test("over the field may be a preview of each file that is attached, with what removes it and what enlarges it", () => {
  const above = [
    { name: "notes.md", title: "doc/notes.md", command: ["agent.detach", "@doc/notes.md"] },
    { name: "pasted-1.png", title: "pasted-1.png", command: ["agent.detach", "@pasted-1.png"], image: 7, show: ["media.enlarge", "7", "pasted-1.png"] },
    { title: "no name" },
    "odd",
  ];
  assert.deepEqual(fieldOf({ lines: [2, 12], above }).above, [
    { name: "notes.md", title: "doc/notes.md", command: ["agent.detach", "@doc/notes.md"], image: null, show: null },
    { name: "pasted-1.png", title: "pasted-1.png", command: ["agent.detach", "@pasted-1.png"], image: 7, show: ["media.enlarge", "7", "pasted-1.png"] },
  ]);
  // A title that is missing is the name; a resource that is not a whole number is none; a command that is not strings is none.
  assert.deepEqual(fieldOf({ lines: [2, 12], above: [{ name: "a.pdf", image: 1.5, show: ["media.enlarge", 7] }] }).above, [
    { name: "a.pdf", title: "a.pdf", command: null, image: null, show: null },
  ]);
  // A field of one line has no previews.
  assert.deepEqual(fieldOf({ above }).above, []);
});
