// The file tree's context menu: what it offers for a file, a folder and the
// empty space, and when a file can be compared with the one selected.

import assert from "node:assert/strict";
import { test } from "node:test";

import { treeMenuItems } from "../src/renderer/treemenu.ts";

const ids = (row: { kind: string } | null, path: string, compare: string | null) => treeMenuItems(row, path, compare).map((item) => item.id);

test("a file can be selected for comparing, and compared once another is selected", () => {
  const file = { kind: "file" };
  assert.deepEqual(ids(file, "/p/a.txt", null), ["new_file", "new_folder", "rename", "delete", "copy", "compare_select", "reveal"]);
  assert.deepEqual(ids(file, "/p/b.txt", "/p/a.txt"), ["new_file", "new_folder", "rename", "delete", "copy", "compare_select", "compare_with", "reveal"]);
  // Not with itself.
  assert.deepEqual(ids(file, "/p/a.txt", "/p/a.txt"), ["new_file", "new_folder", "rename", "delete", "copy", "compare_select", "reveal"]);
  const labels = treeMenuItems(file, "/p/b.txt", "/p/a.txt").map((item) => item.label);
  assert.ok(labels.includes("Select for Compare") && labels.includes("Compare with Selected"));
});

test("a folder and the empty space have nothing to compare", () => {
  assert.deepEqual(ids({ kind: "directory" }, "/p/src", "/p/a.txt"), ["new_file", "new_folder", "rename", "delete", "copy", "reveal"]);
  assert.deepEqual(ids(null, "/p", "/p/a.txt"), ["new_file", "new_folder", "refresh", "reveal"]);
});
