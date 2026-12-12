import { strict as assert } from "node:assert";
import { test } from "node:test";
import { type ContextInfo, contextRows } from "../src/renderer/contextpanel.ts";

const info = (over: Partial<ContextInfo>): ContextInfo => ({ title: "Claude", used: null, size: null, parts: [], cost: null, ...over });

test("the numbers are the engine's words, so that the panel says them as the ring and the status bar do", () => {
  const view = contextRows(
    info({ used: 53_000, size: 200_000, used_text: "53k", size_text: "200k", free_text: "147k", cost: "$0.12", cost_title: "Cost, as the agent reports it" }),
  );
  assert.equal(view.used, "26% used");
  assert.equal(view.amount, "53k / 200k");
  assert.deepEqual(view.bar, [{ share: 0.265, colour: "used" }]);
  // With no parts, what the agent does not say is the free space's tooltip, and not a line.
  assert.deepEqual(view.rows, [
    { name: "Free space", tokens: "147k", share: "73.5%", title: "Claude does not say what the context holds", colour: "free" },
  ]);
  // "as reported" is said once, in the cost's tooltip.
  assert.equal(view.cost, "$0.12");
  assert.equal(view.costTitle, "Cost, as the agent reports it");
});

test("each part has a row and a segment, and what no part covers is a segment of its own", () => {
  const view = contextRows(
    info({ used: 60_000, size: 100_000, free_text: "40k", parts: [["System prompt", 10_000, [], "10k"], ["Messages", 40_000, []]] }),
  );
  assert.deepEqual(view.bar.map((s) => [s.colour, Math.round(s.share * 100)]), [[0, 10], [1, 40], ["used", 10]]);
  // A part without its words is written as its number.
  assert.deepEqual(view.rows.map((r) => [r.name, r.tokens, r.share, r.title]), [
    ["System prompt", "10k", "10%", "System prompt"],
    ["Messages", "40000", "40%", "Messages"],
    ["Free space", "40k", "40%", "Free space"],
  ]);
  // A seventh part has the first's colour again.
  const many = contextRows(info({ used: 7, size: 10, parts: Array.from({ length: 7 }, (_, i) => [`p${i}`, 1, []] as [string, number, unknown[]]) }));
  assert.equal(many.rows[6]?.colour, 0);
});

test("before the agent says anything, the panel says so and draws no bar", () => {
  const view = contextRows(info({}));
  assert.equal(view.used, "Claude has not said how full the context is");
  assert.deepEqual([view.amount, view.bar, view.rows], ["", [], []]);
});

test("a context past its size is drawn full, with no free space left", () => {
  const view = contextRows(info({ used: 210_000, size: 200_000, free_text: "0" }));
  assert.equal(view.used, "105% used");
  assert.deepEqual(view.bar, [{ share: 1, colour: "used" }]);
  assert.equal(view.rows[0]?.tokens, "0");
  assert.equal(view.rows[0]?.share, "0%");
});
