import { strict as assert } from "node:assert";
import { test } from "node:test";
import { type ContextInfo, contextRows, tokens } from "../src/renderer/contextpanel.ts";

const info = (over: Partial<ContextInfo>): ContextInfo => ({ title: "Claude", used: null, size: null, parts: [], cost: null, ...over });

test("tokens are written short", () => {
  assert.deepEqual([950, 1000, 53_000, 75_800, 200_000, 1_000_000, 1_250_000].map(tokens), ["950", "1k", "53k", "75.8k", "200k", "1M", "1.3M"]);
});

test("with no parts, the panel says how much is used and what is free, and that the agent does not say more", () => {
  const view = contextRows(info({ used: 53_000, size: 200_000, cost: "$0.12" }));
  assert.equal(view.used, "26% used");
  assert.equal(view.amount, "53k / 200k");
  assert.deepEqual(view.bar, [{ share: 0.265, colour: "used" }]);
  assert.deepEqual(view.rows, [{ name: "Free space", tokens: "147k", share: "73.5%", colour: "free" }]);
  assert.equal(view.note, "Claude does not say what the context holds");
  assert.equal(view.cost, "$0.12");
});

test("each part has a row and a segment, and what no part covers is a segment of its own", () => {
  const view = contextRows(info({ used: 60_000, size: 100_000, parts: [["System prompt", 10_000, []], ["Messages", 40_000, []]] }));
  assert.deepEqual(view.bar.map((s) => [s.colour, Math.round(s.share * 100)]), [[0, 10], [1, 40], ["used", 10]]);
  assert.deepEqual(view.rows.map((r) => [r.name, r.tokens, r.share]), [["System prompt", "10k", "10%"], ["Messages", "40k", "40%"], ["Free space", "40k", "40%"]]);
  assert.equal(view.note, "");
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
  const view = contextRows(info({ used: 210_000, size: 200_000 }));
  assert.equal(view.used, "105% used");
  assert.deepEqual(view.bar, [{ share: 1, colour: "used" }]);
  assert.deepEqual(view.rows[0], { name: "Free space", tokens: "0", share: "0%", colour: "free" });
});
