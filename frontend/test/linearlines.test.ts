import assert from "node:assert/strict";
import { test } from "node:test";
import { type LinearGroup, type LinearTicket, type Line, leftAction, openAction, pointAfter, rightAction, sectionId, tabAction, ticketTitle, visibleLines } from "../src/renderer/linearlines.ts";

const ticket = (id: string, state: string, priority = 0, label = "No priority", assignee: string | null = "sam"): LinearTicket => ({ id, title: `The title of ${id}`, priority, priority_label: label, state, assignee });

const GROUPS: LinearGroup[] = [
  { name: "In Progress", type: "started", tickets: [ticket("ALG-3", "In Progress", 1, "Urgent")] },
  { name: "Backlog", type: "backlog", tickets: [ticket("ALG-2", "Backlog"), ticket("ALG-1", "Backlog", 3, "Medium", null)] },
];

const ids = (lines: Line[]) => lines.map((line) => line.id);

test("each state is a heading with its count, followed by its tickets in the engine's order", () => {
  const lines = visibleLines(GROUPS, new Set());
  assert.deepEqual(ids(lines), ["state:In Progress", "ticket:ALG-3", "state:Backlog", "ticket:ALG-2", "ticket:ALG-1"]);
  const heading = lines[2] as Line & { kind: "heading" };
  assert.equal(heading.kind, "heading");
  assert.equal(heading.title, "Backlog");
  assert.equal(heading.count, 2);
});

test("a folded section is its heading alone, and keeps its count", () => {
  const lines = visibleLines(GROUPS, new Set([sectionId(GROUPS[1] as LinearGroup)]));
  assert.deepEqual(ids(lines), ["state:In Progress", "ticket:ALG-3", "state:Backlog"]);
  assert.equal((lines[2] as Line & { kind: "heading" }).count, 2);
});

test("RET and a click open a ticket in the browser, and fold a section on its heading", () => {
  const [heading, first] = visibleLines(GROUPS, new Set()) as [Line, Line];
  assert.deepEqual(openAction(first), { command: "linear.open", args: ["ALG-3"] });
  assert.deepEqual(openAction(heading), { fold: "state:In Progress" });
  assert.deepEqual(tabAction(first), { fold: "state:In Progress" });
});

test("right unfolds a folded heading, left folds an open one or goes from a ticket to its heading", () => {
  const open = visibleLines(GROUPS, new Set());
  const [heading, first] = open as [Line, Line];
  const folded = new Set(["state:In Progress"]);
  assert.deepEqual(rightAction(heading, folded), { fold: "state:In Progress", open: true });
  assert.equal(rightAction(heading, new Set()), null);
  assert.equal(rightAction(first, new Set()), null);
  assert.deepEqual(leftAction(heading, new Set()), { fold: "state:In Progress", open: false });
  assert.equal(leftAction(heading, folded), null);
  assert.deepEqual(leftAction(first, new Set()), { point: "state:In Progress" });
});

test("a ticket's tooltip gives the whole title, the state, the priority and who has it", () => {
  assert.equal(ticketTitle(ticket("ALG-3", "In Progress", 1, "Urgent")), "ALG-3 The title of ALG-3\nIn Progress · Urgent · sam");
  // No priority and no assignee say nothing.
  assert.equal(ticketTitle(ticket("ALG-1", "Backlog", 0, "No priority", null)), "ALG-1 The title of ALG-1\nBacklog");
});

test("the point stays on its line, or takes the line now at its place when that has gone", () => {
  const lines = visibleLines(GROUPS, new Set());
  assert.equal(pointAfter(lines, "ticket:ALG-2", 3), "ticket:ALG-2");
  assert.equal(pointAfter(lines, "ticket:ALG-9", 3), "ticket:ALG-2");
  assert.equal(pointAfter(lines, "ticket:ALG-9", 99), "ticket:ALG-1");
  assert.equal(pointAfter([], "ticket:ALG-2", 0), null);
});
