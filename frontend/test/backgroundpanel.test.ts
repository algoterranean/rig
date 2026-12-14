import assert from "node:assert/strict";
import { test } from "node:test";

import { type BackgroundInfo, type BackgroundRow, backgroundView } from "../src/renderer/backgroundpanel.ts";

function row(id: number, bar: number | null): BackgroundRow {
  return {
    id,
    name: "npm test",
    title: "npm test -- --watch=false",
    detail: "CPU 140% · 312 MB · 30s · about 1m 30s left",
    bar,
    stop: "Stop npm test",
    session: "claude",
    tool: "t1",
  };
}

function info(groups: BackgroundInfo["groups"], empty: string | null = null): BackgroundInfo {
  return { heading: "Background tasks", count: "2", gpu: "GPU 23%", gpu_title: "The whole machine's use of the GPU", groups, empty };
}

test("each task keeps the engine's words, and its bar is a width", () => {
  const view = backgroundView(info([{ title: "claude", rows: [row(11, 0.25), row(12, null)] }]));
  assert.equal(view.heading, "Background tasks");
  assert.equal(view.gpu, "GPU 23%");
  assert.equal(view.groups.length, 1);
  const [first, second] = view.groups[0]?.tasks ?? [];
  assert.deepEqual(first, {
    id: 11,
    name: "npm test",
    title: "npm test -- --watch=false",
    detail: "CPU 140% · 312 MB · 30s · about 1m 30s left",
    bar: "25.0%",
    stop: "Stop npm test",
  });
  assert.equal(second?.bar, null);
});

test("a bar beyond its ends is drawn at the end", () => {
  const view = backgroundView(info([{ title: "claude", rows: [row(1, 1.5), row(2, -1)] }]));
  assert.deepEqual(
    view.groups[0]?.tasks.map((t) => t.bar),
    ["100.0%", "0.0%"],
  );
});

test("a group with no task is left out, and an empty panel says so", () => {
  const view = backgroundView(info([{ title: "codex", rows: [] }], "No background tasks"));
  assert.deepEqual(view.groups, []);
  assert.equal(view.empty, "No background tasks");
});
