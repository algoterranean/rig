// The file tree's marks of what git says (doc/CONSISTENCY.md stage 2).

import { test } from "node:test";
import assert from "node:assert/strict";

import { gitMark } from "../src/renderer/filetree.ts";

test("a file's state is a letter, and its tooltip is the git panel's word", () => {
  assert.deepEqual(gitMark("modified", false), { text: "M", title: "Modified" });
  assert.deepEqual(gitMark("staged", false), { text: "S", title: "Staged" });
  assert.deepEqual(gitMark("untracked", false), { text: "U", title: "Untracked" });
  assert.deepEqual(gitMark("conflicted", false), { text: "C", title: "Conflicted" });
});

test("a directory has its dot and the letter of what it holds", () => {
  assert.deepEqual(gitMark("modified", true), { text: "● M", title: "Holds files that are modified" });
  assert.deepEqual(gitMark("untracked", true), { text: "● U", title: "Holds files that are untracked" });
});

test("no state is no mark, and a state not known is said in its own word", () => {
  assert.deepEqual(gitMark(null, false), { text: "", title: "" });
  assert.deepEqual(gitMark("odd", false), { text: "", title: "odd" });
  assert.deepEqual(gitMark("odd", true), { text: "●", title: "Holds files that are odd" });
});
