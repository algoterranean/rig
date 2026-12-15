import assert from "node:assert/strict";
import { test } from "node:test";

import { belowOf, hasBelow, lineButtonOf } from "../src/renderer/below.ts";

test("a line with no blocks has none", () => {
  assert.deepEqual(belowOf({}), []);
  assert.deepEqual(belowOf({ below: "text" }), []);
  assert.equal(hasBelow({}), false);
  assert.equal(hasBelow({ below: [] }), false);
});

test("rows of text keep their runs and faces", () => {
  const attrs = { below: [{ t: "text", rows: [[["a", 0], ["b", 7]], []], face: 3 }] };
  assert.equal(hasBelow(attrs), true);
  assert.deepEqual(belowOf(attrs), [{ t: "text", rows: [[["a", 0], ["b", 7]], []], face: 3, space: 0 }]);
});

test("a block of text may have room above it, of at most 4 ems", () => {
  const spaced = (space: unknown) => (belowOf({ below: [{ t: "text", rows: [], space }] })[0] as { space: number }).space;
  assert.equal(spaced(0.4), 0.4);
  assert.equal(spaced(9), 4);
  assert.equal(spaced(-1), 0);
  assert.equal(spaced("1em"), 0);
});

test("an image has its resource, and a size only when one was given", () => {
  assert.deepEqual(belowOf({ below: [{ t: "image", image: 4, alt: "image/png 8×8" }] }), [
    { t: "image", image: 4, width: null, height: null, alt: "image/png 8×8" },
  ]);
  assert.deepEqual(belowOf({ below: [{ t: "image", image: 4, width: 20, height: 99999 }] }), [
    { t: "image", image: 4, width: 20, height: 4096, alt: "" },
  ]);
});

test("what is not a block that is known is left out", () => {
  const sent = [
    null,
    "text",
    { t: "html", html: "<script>alert(1)</script>" },
    { t: "image", image: "4" },
    { t: "text", rows: "no" },
    { t: "text", rows: [[["kept", -2], [5, 1], "x"], "y"] },
  ];
  assert.deepEqual(belowOf({ below: sent }), [{ t: "text", rows: [[["kept", 0]], []], face: 0, space: 0 }]);
});

test("a run that a click runs a command on has its action, and one with no command is plain", () => {
  const copy = { command: ["agent.copy_answer", "kit", "12"], title: "Copy this answer", icon: "copy" };
  const sent = [
    {
      t: "text",
      rows: [
        [
          ["✻ Worked for 4s", 3],
          ["Copy", 3, copy],
          ["no command", 3, { title: "x" }],
          ["bad command", 3, { command: ["a", 1] }],
          ["bare", 3, { command: ["view.redraw"] }],
        ],
      ],
      space: 0.6,
    },
  ];
  assert.deepEqual(belowOf({ below: sent }), [
    {
      t: "text",
      rows: [
        [
          ["✻ Worked for 4s", 3],
          ["Copy", 3, copy],
          ["no command", 3],
          ["bad command", 3],
          ["bare", 3, { command: ["view.redraw"], title: "", icon: "" }],
        ],
      ],
      face: 0,
      space: 0.6,
    },
  ]);
});

test("a line's button names a command, or the line has none", () => {
  const does = { command: ["agent.unqueue", "kit-1", "2"], title: "Take this prompt out of the queue", icon: "stop" };
  assert.deepEqual(lineButtonOf({ button: does }), does);
  assert.deepEqual(lineButtonOf({ button: { command: ["agent.unqueue"] } }), { command: ["agent.unqueue"], title: "", icon: "" });
  assert.equal(lineButtonOf({}), null);
  assert.equal(lineButtonOf({ button: { command: [] } }), null);
  assert.equal(lineButtonOf({ button: { command: ["agent.unqueue", 2] } }), null);
});
