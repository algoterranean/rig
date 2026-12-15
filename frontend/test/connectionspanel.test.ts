import { strict as assert } from "node:assert";
import { test } from "node:test";
import { type ConnectionsInfo, connectionItems, dotOf } from "../src/renderer/connectionspanel.ts";

test("each agent is a heading over its rows, and the words are the engine's", () => {
  const info: ConnectionsInfo = {
    empty: "No conversation with an agent in this project",
    groups: [
      {
        title: "Claude",
        rows: [
          { name: "Signed in: Max", state: "signed-in", detail: "", title: "Claude: Signed in: Max" },
          { name: "rig", state: "connected", detail: "Rig · connected · 4 tools", title: "Rig's server" },
          { name: "linear", state: "failed", detail: "project · failed", title: "t", command: "agent.connections", args: ["linear"] },
        ],
      },
    ],
  };
  const items = connectionItems(info);
  assert.deepEqual(items[0], { kind: "agent", text: "Claude" });
  const rows = items.slice(1).map((item) => (item.kind === "row" ? [item.dot, item.label] : null));
  assert.deepEqual(rows, [
    ["added", "Signed in: Max"],
    ["added", "rig, Rig · connected · 4 tools"],
    ["error", "linear, project · failed"],
  ]);
});

test("a state that is not known to work or to fail has a ring", () => {
  assert.equal(dotOf("needs-auth"), "warning");
  assert.equal(dotOf("signed-out"), "warning");
  for (const state of ["configured", "starting", "off", "unknown", "anything new"]) assert.equal(dotOf(state), "ring");
});

test("with no agent the panel says what the engine says", () => {
  assert.deepEqual(connectionItems({ groups: [], empty: "Nothing here" }), [{ kind: "empty", text: "Nothing here" }]);
});
