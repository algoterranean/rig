import assert from "node:assert/strict";
import { test } from "node:test";
import { type GitInfo, type Line, discardAction, openAction, pointAfter, sectionsOf, stageAction, unstageAction, visibleLines } from "../src/renderer/gitlines.ts";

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
  assert.equal(all.length, 16);
  assert.deepEqual(
    some.map((line) => line.id),
    ["head", "heading:untracked", "untracked:new.txt", "heading:changes", "heading:staged", "staged:src/a.ts", "heading:stashes", "stash:stash@{0}", "heading:unpushed", "unpushed:0:198eedb", "heading:recent"],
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
