import assert from "node:assert/strict";
import { test } from "node:test";
import { type GitInfo, type Line, PANEL_COMMANDS, applyAction, discardAction, openAction, pointAfter, popAction, sectionsOf, stageAction, tabAction, unfoldedAfter, unfoldedFiles, unstageAction, visibleLines } from "../src/renderer/gitlines.ts";

const commit = (hash: string, subject: string, refs: [string, string][] = []) => ({ hash, subject, refs: refs.map(([name, kind]) => ({ name, kind })) });

const INFO: GitInfo = {
  top: "/work/repo",
  branch: "main",
  head: "198eedb0123456789",
  upstream: "origin/main",
  ahead: 1,
  behind: 0,
  staged: [{ path: "src/a.ts", state: "modified" }],
  changes: [
    { path: "src/a.ts", state: "modified" },
    { path: "gone.txt", state: "deleted" },
  ],
  untracked: [{ path: "new.txt", state: "untracked" }],
  conflicted: [],
  head_subject: "Merge the thing",
  upstream_subject: "The one before",
  recent: [commit("198eedb", "Merge the thing", [["main", "current"]]), commit("faaedb0", "The one before", [["origin/main", "remote-head"]])],
  unpulled: [],
  unpushed: [commit("198eedb", "Merge the thing")],
  stashes: [{ ref: "stash@{0}", subject: "On main: for later" }],
};

const find = (lines: Line[], id: string) => lines.find((line) => line.id === id) as Line;

test("the sections are in Magit's order, and one with nothing in it is left out", () => {
  const sections = sectionsOf(INFO);
  assert.deepEqual(
    sections.map((s) => s.name),
    ["header", "untracked", "changes", "staged", "stashes", "unpushed", "recent"],
  );
  assert.deepEqual(
    sections.slice(1).map((s) => (s.first.kind === "heading" ? `${s.first.title} (${s.first.count})` : "")),
    ["Untracked files (1)", "Unstaged changes (2)", "Staged changes (1)", "Stashes (1)", "Unpushed to origin/main (1)", "Recent commits (2)"],
  );
});

test("the header is the head's line, and the upstream's when there is one", () => {
  const [header] = sectionsOf(INFO);
  assert.deepEqual(header?.first, { id: "head", section: "header", kind: "head", branch: "main", hash: "198eedb", subject: "Merge the thing" });
  assert.deepEqual(header?.rest, [{ id: "merge", section: "header", kind: "merge", upstream: "origin/main", subject: "The one before" }]);
  const alone = sectionsOf({ ...INFO, upstream: null, branch: null })[0];
  assert.equal(alone?.rest.length, 0);
  assert.equal(alone?.first.kind === "head" && alone.first.branch, null);
});

test("an engine that says nothing of the log gives a panel with the files alone", () => {
  const old: GitInfo = { top: "/r", branch: "main", head: null, upstream: null, ahead: 0, behind: 0, staged: [], changes: [{ path: "a", state: "modified" }], untracked: [], conflicted: [] };
  assert.deepEqual(
    sectionsOf(old).map((s) => s.name),
    ["header", "changes"],
  );
});

test("a folded section is its first line alone", () => {
  const sections = sectionsOf(INFO);
  const all = visibleLines(sections, new Set());
  const some = visibleLines(sections, new Set(["header", "recent", "changes"]));
  assert.equal(all.length, 18); // with a line for src/ in each of two sections
  assert.deepEqual(
    some.map((line) => line.id),
    ["head", "heading:untracked", "untracked:new.txt", "heading:changes", "heading:staged", "dir:staged:src", "staged:src/a.ts", "heading:stashes", "stash:stash@{0}", "heading:unpushed", "unpushed:0:198eedb", "heading:recent"],
  );
});

test("every line has an id of its own, though a file and a commit may be listed twice", () => {
  const ids = visibleLines(sectionsOf(INFO), new Set()).map((line) => line.id);
  assert.equal(new Set(ids).size, ids.length);
});

test("the point stays on its line, or at its place when the line has gone", () => {
  const lines = visibleLines(sectionsOf(INFO), new Set());
  assert.equal(pointAfter(lines, "changes:gone.txt", 0), "changes:gone.txt");
  assert.equal(pointAfter(lines, "changes:no-longer.txt", 3), lines[3]?.id);
  assert.equal(pointAfter(lines, "changes:no-longer.txt", 99), lines[lines.length - 1]?.id);
  assert.equal(pointAfter(lines, null, 0), "head");
  assert.equal(pointAfter([], "head", 0), null);
});

test("s stages a file that is not staged, or all of a section from its heading", () => {
  const lines = visibleLines(sectionsOf(INFO), new Set());
  assert.deepEqual(stageAction(find(lines, "changes:src/a.ts")), { command: "git.stage", args: ["src/a.ts"] });
  assert.deepEqual(stageAction(find(lines, "untracked:new.txt")), { command: "git.stage", args: ["new.txt"] });
  assert.deepEqual(stageAction(find(lines, "heading:untracked")), { command: "git.stage_all", args: ["untracked"] });
  assert.deepEqual(stageAction(find(lines, "heading:changes")), { command: "git.stage_all", args: ["changes"] });
  for (const id of ["staged:src/a.ts", "heading:staged", "head", "recent:0:198eedb", "stash:stash@{0}"]) assert.equal(stageAction(find(lines, id)), null, id);
});

test("u unstages a staged file, or everything from the heading of the staged", () => {
  const lines = visibleLines(sectionsOf(INFO), new Set());
  assert.deepEqual(unstageAction(find(lines, "staged:src/a.ts")), { command: "git.unstage", args: ["src/a.ts"] });
  assert.deepEqual(unstageAction(find(lines, "heading:staged")), { command: "git.unstage_all", args: [] });
  for (const id of ["changes:src/a.ts", "heading:changes", "untracked:new.txt", "merge"]) assert.equal(unstageAction(find(lines, id)), null, id);
});

test("k discards only what is not staged", () => {
  const lines = visibleLines(sectionsOf(INFO), new Set());
  assert.deepEqual(discardAction(find(lines, "changes:gone.txt")), { command: "git.discard", args: ["gone.txt"] });
  assert.deepEqual(discardAction(find(lines, "untracked:new.txt")), { command: "git.discard", args: ["new.txt"] });
  for (const id of ["staged:src/a.ts", "heading:changes", "recent:0:198eedb"]) assert.equal(discardAction(find(lines, id)), null, id);
});

test("RET shows what a line is about, and folds from a heading", () => {
  const lines = visibleLines(sectionsOf(INFO), new Set());
  assert.deepEqual(openAction(find(lines, "changes:src/a.ts"), INFO.top), { command: "git.diff", args: ["src/a.ts", false] });
  assert.deepEqual(openAction(find(lines, "staged:src/a.ts"), INFO.top), { command: "git.diff", args: ["src/a.ts", true] });
  assert.deepEqual(openAction(find(lines, "recent:1:faaedb0"), INFO.top), { command: "git.show_commit", args: ["faaedb0"] });
  assert.deepEqual(openAction(find(lines, "stash:stash@{0}"), INFO.top), { command: "git.show_commit", args: ["stash@{0}"] });
  assert.deepEqual(openAction(find(lines, "heading:recent"), INFO.top), { fold: "recent" });
  assert.deepEqual(openAction(find(lines, "head"), INFO.top), { fold: "header" });
});

test("a conflicted file is visited at its first conflict, by its full path in the repository's own style", () => {
  const info: GitInfo = { ...INFO, conflicted: [{ path: "src/both.ts", state: "conflicted" }] };
  const line = find(visibleLines(sectionsOf(info), new Set()), "conflicted:src/both.ts");
  assert.deepEqual(openAction(line, "/work/repo/"), { command: "conflict.visit", args: ["/work/repo/src/both.ts"] });
  assert.deepEqual(openAction(line, "C:\\work\\repo"), { command: "conflict.visit", args: ["C:\\work\\repo\\src\\both.ts"] });
  assert.deepEqual(stageAction(line), { command: "git.stage", args: ["src/both.ts"] });
});

test("a list of commits that was cut short is counted in full", () => {
  const many: GitInfo = { ...INFO, ahead: 250, unpushed: Array.from({ length: 100 }, (_, n) => commit(`${1000000 + n}`, `commit ${n}`)) };
  const heading = sectionsOf(many).find((s) => s.name === "unpushed")?.first;
  assert.deepEqual(heading, { id: "heading:unpushed", section: "unpushed", kind: "heading", title: "Unpushed to origin/main", count: 250, listed: 100 });
  const whole = sectionsOf(INFO).find((s) => s.name === "unpushed")?.first;
  assert.equal(whole?.kind === "heading" && whole.count === 1 && whole.listed === 1, true);
});

// -- a file unfolded to its hunks (ALG-37) ------------------------------------------

const hunk = (ranges: string, lines: string[], context = "") => ({ ranges, context, lines, more: 0 });
const UNFOLDED: GitInfo = {
  ...INFO,
  changes: [
    { path: "src/a.ts", state: "modified", hunks: [hunk("@@ -2,7 +2,7 @@", [" one", "-two", "+TWO"], "function a() {"), hunk("@@ -40,3 +40,4 @@", [" x", "+y"])] },
    { path: "gone.txt", state: "deleted" },
  ],
};

test("an unfolded file is followed by a line for each of its hunks", () => {
  const sections = sectionsOf(UNFOLDED);
  const changes = sections.find((s) => s.name === "changes");
  assert.deepEqual(
    changes?.rest.map((line) => line.id),
    ["dir:changes:src", "changes:src/a.ts", "hunk:changes:src/a.ts:@@ -2,7 +2,7 @@", "hunk:changes:src/a.ts:@@ -40,3 +40,4 @@", "changes:gone.txt"],
  );
  // The heading counts the files, not the hunks.
  assert.deepEqual(changes?.first.kind === "heading" && [changes.first.count, changes.first.listed], [2, 2]);
  const file = changes?.rest[1] as Line; // after the line of src/
  assert.equal(file.kind === "file" && file.unfolded, true);
  const folded = sectionsOf(INFO).find((s) => s.name === "changes")?.rest[1] as Line;
  assert.equal(folded.kind === "file" && folded.unfolded, false);
  // A folded section hides the hunks with the files.
  assert.equal(visibleLines(sections, new Set(["changes"])).filter((line) => line.kind === "hunk").length, 0);
});

test("TAB unfolds a file, folds it from the file or from a hunk, and folds a section elsewhere", () => {
  const lines = visibleLines(sectionsOf(UNFOLDED), new Set());
  const unfoldedFile = find(lines, "changes:src/a.ts");
  const foldedFile = find(lines, "changes:gone.txt");
  const staged = find(lines, "staged:src/a.ts");
  const aHunk = find(lines, "hunk:changes:src/a.ts:@@ -40,3 +40,4 @@");
  assert.deepEqual(tabAction(foldedFile), { unfold: ["changes", "gone.txt"], open: true });
  assert.deepEqual(tabAction(staged), { unfold: ["staged", "src/a.ts"], open: true });
  assert.deepEqual(tabAction(unfoldedFile), { unfold: ["changes", "src/a.ts"], open: false });
  assert.deepEqual(tabAction(aHunk), { unfold: ["changes", "src/a.ts"], open: false });
  // A new file has no hunks, nor has a heading, a commit or a stash.
  assert.deepEqual(tabAction(find(lines, "untracked:new.txt")), { fold: "untracked" });
  assert.deepEqual(tabAction(find(lines, "heading:changes")), { fold: "changes" });
  assert.deepEqual(tabAction(find(lines, "stash:stash@{0}")), { fold: "stashes" });
  // What the engine is told: every file that is unfolded afterwards.
  assert.deepEqual(unfoldedFiles(UNFOLDED), [["changes", "src/a.ts"]]);
  const now = unfoldedFiles(UNFOLDED);
  const two = unfoldedAfter(now, { unfold: ["staged", "src/a.ts"], open: true });
  assert.deepEqual(two, [
    ["changes", "src/a.ts"],
    ["staged", "src/a.ts"],
  ]);
  assert.deepEqual(unfoldedAfter(now, { unfold: ["changes", "src/a.ts"], open: false }), []);
  assert.deepEqual(unfoldedAfter(now, { unfold: ["changes", "src/a.ts"], open: true }), [["changes", "src/a.ts"]]);
  // A second TAB before the engine has answered builds on the first.
  assert.deepEqual(unfoldedAfter(two, { unfold: ["changes", "gone.txt"], open: true }), [
    ["changes", "src/a.ts"],
    ["staged", "src/a.ts"],
    ["changes", "gone.txt"],
  ]);
});

test("the keys on a hunk stage, unstage and discard that hunk", () => {
  const info: GitInfo = { ...UNFOLDED, staged: [{ path: "src/a.ts", state: "modified", hunks: [hunk("@@ -9 +9 @@", ["-a", "+b"])] }] };
  const lines = visibleLines(sectionsOf(info), new Set());
  const unstaged = find(lines, "hunk:changes:src/a.ts:@@ -2,7 +2,7 @@");
  const staged = find(lines, "hunk:staged:src/a.ts:@@ -9 +9 @@");
  assert.deepEqual(stageAction(unstaged), { command: "git.stage_hunk", args: ["src/a.ts", "@@ -2,7 +2,7 @@"] });
  assert.deepEqual(discardAction(unstaged), { command: "git.discard_hunk", args: ["src/a.ts", "@@ -2,7 +2,7 @@"] });
  assert.equal(unstageAction(unstaged), null);
  assert.deepEqual(unstageAction(staged), { command: "git.unstage_hunk", args: ["src/a.ts", "@@ -9 +9 @@"] });
  assert.equal(stageAction(staged), null);
  assert.equal(discardAction(staged), null);
  // RET on a hunk opens the diff of its file, of the index or of what is staged.
  assert.deepEqual(openAction(unstaged, "/work/repo"), { command: "git.diff", args: ["src/a.ts", false] });
  assert.deepEqual(openAction(staged, "/work/repo"), { command: "git.diff", args: ["src/a.ts", true] });
  // When a hunk has been staged, the point is on the line that took its place.
  const after = visibleLines(sectionsOf({ ...info, changes: [{ path: "src/a.ts", state: "modified", hunks: [hunk("@@ -40,3 +40,4 @@", [" x", "+y"])] }] }), new Set());
  assert.equal(pointAfter(after, unstaged.id, lines.indexOf(unstaged)), "hunk:changes:src/a.ts:@@ -40,3 +40,4 @@");
});

// -- stashes, and the keys that run one command (ALG-37) ------------------------------

test("a, A and k on a stash apply it, pop it and drop it", () => {
  const lines = visibleLines(sectionsOf(INFO), new Set());
  const stash = find(lines, "stash:stash@{0}");
  assert.deepEqual(applyAction(stash), { command: "git.stash_apply", args: ["stash@{0}"] });
  assert.deepEqual(popAction(stash), { command: "git.stash_pop", args: ["stash@{0}"] });
  assert.deepEqual(discardAction(stash), { command: "git.stash_drop", args: ["stash@{0}"] });
  // They are a stash's keys only: on a file a and A do nothing, and k discards the file.
  const file = find(lines, "changes:src/a.ts");
  assert.equal(applyAction(file), null);
  assert.equal(popAction(file), null);
  assert.deepEqual(discardAction(file), { command: "git.discard", args: ["src/a.ts"] });
  assert.equal(applyAction(find(lines, "heading:stashes")), null);
});

test("b, f, F, P, l and z each run one command", () => {
  assert.deepEqual(PANEL_COMMANDS, { b: "git.switch_branch", f: "git.fetch", F: "git.pull", P: "git.push", l: "git.log", z: "git.stash" });
  // None of them is a key that the panel already had.
  for (const key of ["n", "p", "s", "u", "S", "U", "k", "c", "g", "a", "A"]) assert.equal(Object.hasOwn(PANEL_COMMANDS, key), false);
});

test("the files of a section are a tree, as the file tree is, and a directory folds", () => {
  const info: GitInfo = {
    ...INFO,
    changes: [],
    staged: [],
    untracked: [
      { path: "zeta.txt", state: "untracked" },
      { path: "sub/inner.txt", state: "untracked" },
      { path: "sub/deep/leaf.txt", state: "untracked" },
      { path: "alpha.txt", state: "untracked" },
      { path: "sub/deep/made.txt", state: "untracked" },
    ],
  };
  const sections = sectionsOf(info);
  const untracked = sections.find((s) => s.name === "untracked");
  // Directories before files at each level, each line at its depth (doc/CONSISTENCY.md stage 5).
  assert.deepEqual(
    untracked?.rest.map((line) => [line.id, line.kind === "dir" ? line.depth : line.kind === "file" ? line.depth : null]),
    [
      ["dir:untracked:sub", 0],
      ["dir:untracked:sub/deep", 1],
      ["untracked:sub/deep/leaf.txt", 2],
      ["untracked:sub/deep/made.txt", 2],
      ["untracked:sub/inner.txt", 1],
      ["untracked:alpha.txt", 0],
      ["untracked:zeta.txt", 0],
    ],
  );
  // The heading counts the files, not the directories.
  assert.equal(untracked?.first.kind === "heading" ? untracked.first.count : -1, 5);
  // Folded, a directory hides what is in it, and TAB and RET on it fold it.
  const deep = find(visibleLines(sections, new Set()), "dir:untracked:sub/deep");
  assert.deepEqual(tabAction(deep), { fold: "dir:untracked:sub/deep" });
  assert.deepEqual(openAction(deep, INFO.top), { fold: "dir:untracked:sub/deep" });
  const shown = visibleLines(sections, new Set(["dir:untracked:sub/deep"])).filter((line) => line.section === "untracked");
  assert.deepEqual(
    shown.map((line) => line.id),
    ["heading:untracked", "dir:untracked:sub", "dir:untracked:sub/deep", "untracked:sub/inner.txt", "untracked:alpha.txt", "untracked:zeta.txt"],
  );
  // A key that would change files does nothing on a directory: it is only a fold.
  assert.equal(stageAction(deep), null);
  assert.equal(discardAction(deep), null);
});
