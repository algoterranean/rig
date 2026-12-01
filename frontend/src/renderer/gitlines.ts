// The lines of the git panel (WORKSPACE.md section 5.5), worked out from
// what the engine said of the repository.  Nothing here touches the page:
// `gitpanel.ts` draws these lines, and the keys move over them.

/** One hunk of a file's changes, as the engine tells it (WORKSPACE.md section 6). */
export interface GitHunk {
  ranges: string; // "@@ -2,7 +2,7 @@": which lines it is of, and its name among the file's hunks
  context: string; // what git wrote after the ranges: the function the hunk is in
  lines: string[]; // each with the character git put first: " ", "+", "-" or "\\"
  more: number; // lines of a very long hunk that were left out
}

export interface GitRow {
  path: string; // relative to the top of the repository, "/" between its parts
  state: string;
  /** There when the file is unfolded to its hunks. */
  hunks?: GitHunk[];
}

export interface GitRef {
  name: string;
  kind: string; // "current", "local", "remote", "remote-head" or "tag"
}

export interface GitCommit {
  hash: string; // abbreviated
  subject: string;
  refs: GitRef[];
}

export interface GitInfo {
  top: string;
  branch: string | null;
  /** The commit HEAD is at; null before the first. */
  head: string | null;
  upstream: string | null;
  ahead: number;
  behind: number;
  staged: GitRow[];
  changes: GitRow[];
  untracked: GitRow[];
  conflicted: GitRow[];
  // What an engine from before the panel was in Magit's style does not send.
  head_subject?: string | null;
  upstream_subject?: string | null;
  recent?: GitCommit[];
  unpulled?: GitCommit[];
  unpushed?: GitCommit[];
  stashes?: { ref: string; subject: string }[];
}

export const SECTIONS = ["header", "conflicted", "untracked", "changes", "staged", "stashes", "unpulled", "unpushed", "recent"] as const;
export type SectionName = (typeof SECTIONS)[number];
export type FileSection = "conflicted" | "untracked" | "changes" | "staged";
/** The sections whose files unfold to their hunks. */
export type HunkSection = "changes" | "staged";

/** One line of the panel.  `id` is its own among the lines of one repository. */
export type Line =
  | { id: string; section: SectionName; kind: "heading"; title: string; count: number; listed: number }
  | { id: string; section: "header"; kind: "head"; branch: string | null; hash: string | null; subject: string }
  | { id: string; section: "header"; kind: "merge"; upstream: string; subject: string }
  | { id: string; section: FileSection; kind: "file"; path: string; state: string; unfolded: boolean }
  | { id: string; section: HunkSection; kind: "hunk"; path: string; hunk: GitHunk }
  | { id: string; section: "stashes"; kind: "stash"; ref: string; subject: string }
  | { id: string; section: "unpulled" | "unpushed" | "recent"; kind: "commit"; commit: GitCommit };

export interface Section {
  name: SectionName;
  /** The line that stands for the section and folds it: a heading, or `Head:`. */
  first: Line;
  rest: Line[];
}

/** The sections of the panel, in Magit's order.  One with nothing in it is left out. */
export function sectionsOf(info: GitInfo): Section[] {
  const out: Section[] = [];
  const header: Line[] = [];
  if (info.upstream) header.push({ id: "merge", section: "header", kind: "merge", upstream: info.upstream, subject: info.upstream_subject ?? "" });
  out.push({
    name: "header",
    first: { id: "head", section: "header", kind: "head", branch: info.branch, hash: info.head ? info.head.slice(0, 7) : null, subject: info.head_subject ?? "" },
    rest: header,
  });
  // TOTAL is how many there are when the engine listed only the first of them.
  const list = (name: SectionName, title: string, lines: Line[], total = 0) => {
    if (lines.length === 0) return;
    // A hunk is a line of its file, not one more thing in the list.
    const listed = lines.filter((line) => line.kind !== "hunk").length;
    const first: Line = { id: `heading:${name}`, section: name, kind: "heading", title, count: Math.max(listed, total), listed };
    out.push({ name, first, rest: lines });
  };
  const files = (name: FileSection, title: string) =>
    list(
      name,
      title,
      info[name].flatMap((row): Line[] => {
        const file: Line = { id: `${name}:${row.path}`, section: name, kind: "file", path: row.path, state: row.state, unfolded: row.hunks !== undefined };
        if (row.hunks === undefined || (name !== "changes" && name !== "staged")) return [file];
        return [file, ...row.hunks.map((hunk): Line => ({ id: `hunk:${name}:${row.path}:${hunk.ranges}`, section: name, kind: "hunk", path: row.path, hunk }))];
      }),
      info[name].length,
    );
  const commits = (name: "unpulled" | "unpushed" | "recent", title: string, total = 0) =>
    list(
      name,
      title,
      (info[name] ?? []).map((commit, index): Line => ({ id: `${name}:${index}:${commit.hash}`, section: name, kind: "commit", commit })),
      total,
    );
  files("conflicted", "Merge conflicts");
  files("untracked", "Untracked files");
  files("changes", "Unstaged changes");
  files("staged", "Staged changes");
  list(
    "stashes",
    "Stashes",
    (info.stashes ?? []).map((stash): Line => ({ id: `stash:${stash.ref}`, section: "stashes", kind: "stash", ref: stash.ref, subject: stash.subject })),
  );
  commits("unpulled", `Unpulled from ${info.upstream ?? "upstream"}`, info.behind);
  commits("unpushed", `Unpushed to ${info.upstream ?? "upstream"}`, info.ahead);
  commits("recent", "Recent commits");
  return out;
}

/** The lines on show, top to bottom: a folded section is its first line alone. */
export function visibleLines(sections: Section[], folded: ReadonlySet<string>): Line[] {
  return sections.flatMap((section) => (folded.has(section.name) ? [section.first] : [section.first, ...section.rest]));
}

/**
 * Where the point goes when the line it was on has gone (a file was staged,
 * a section folded): the line now at the same place, or the last one.
 */
export function pointAfter(lines: Line[], was: string | null, index: number): string | null {
  if (lines.length === 0) return null;
  if (was !== null && lines.some((line) => line.id === was)) return was;
  return (lines[Math.max(0, Math.min(lines.length - 1, index))] as Line).id;
}

export type Action = { command: string; args: (string | boolean)[] } | { fold: SectionName } | { unfold: [HunkSection, string]; open: boolean } | null;

/** The files that are unfolded to their hunks, as the engine is told them. */
export function unfoldedFiles(info: GitInfo): [HunkSection, string][] {
  const of = (section: HunkSection) => info[section].filter((row) => row.hunks !== undefined).map((row): [HunkSection, string] => [section, row.path]);
  return [...of("changes"), ...of("staged")];
}

/** The files unfolded once ACTION has been done to the files in UNFOLDED. */
export function unfoldedAfter(unfolded: [HunkSection, string][], action: { unfold: [HunkSection, string]; open: boolean }): [HunkSection, string][] {
  const [section, path] = action.unfold;
  const others = unfolded.filter(([s, p]) => s !== section || p !== path);
  return action.open ? [...others, action.unfold] : others;
}

/** What `TAB` does on a line: unfold a file to its hunks or fold it again, or fold the section. */
export function tabAction(line: Line): Action {
  if (line.kind === "file" && (line.section === "changes" || line.section === "staged")) return { unfold: [line.section, line.path], open: !line.unfolded };
  if (line.kind === "hunk") return { unfold: [line.section, line.path], open: false };
  return { fold: line.section };
}

/** The repository's own separator: its top is the only full path the panel has. */
function fullPath(top: string, path: string): string {
  const separator = top.includes("\\") && !top.includes("/") ? "\\" : "/";
  return top.replace(/[\\/]+$/, "") + separator + path.split("/").join(separator);
}

/** What `s` does on a line: stage the file or the hunk, or all of an unstaged section from its heading. */
export function stageAction(line: Line): Action {
  if (line.kind === "hunk" && line.section === "changes") return { command: "git.stage_hunk", args: [line.path, line.hunk.ranges] };
  if (line.kind === "file" && line.section !== "staged") return { command: "git.stage", args: [line.path] };
  if (line.kind === "heading" && line.section === "untracked") return { command: "git.stage_all", args: ["untracked"] };
  if (line.kind === "heading" && line.section === "changes") return { command: "git.stage_all", args: ["changes"] };
  return null;
}

/** What `u` does on a line: unstage the file or the hunk, or everything from the heading of Staged. */
export function unstageAction(line: Line): Action {
  if (line.kind === "hunk" && line.section === "staged") return { command: "git.unstage_hunk", args: [line.path, line.hunk.ranges] };
  if (line.kind === "file" && line.section === "staged") return { command: "git.unstage", args: [line.path] };
  if (line.kind === "heading" && line.section === "staged") return { command: "git.unstage_all", args: [] };
  return null;
}

/** What `k` does on a line: discard a file's changes that are not staged, or one hunk of them, or drop a stash (the engine asks first). */
export function discardAction(line: Line): Action {
  if (line.kind === "stash") return { command: "git.stash_drop", args: [line.ref] };
  if (line.kind === "hunk" && line.section === "changes") return { command: "git.discard_hunk", args: [line.path, line.hunk.ranges] };
  if (line.kind === "file" && (line.section === "changes" || line.section === "untracked")) return { command: "git.discard", args: [line.path] };
  return null;
}

/** What `a` does on a line: apply the stash at point, which keeps it. */
export function applyAction(line: Line): Action {
  return line.kind === "stash" ? { command: "git.stash_apply", args: [line.ref] } : null;
}

/** What `A` does on a line: pop the stash at point, which drops it. */
export function popAction(line: Line): Action {
  return line.kind === "stash" ? { command: "git.stash_pop", args: [line.ref] } : null;
}

/** The keys that run one command wherever the point is (WORKSPACE.md section 5.5.1). */
export const PANEL_COMMANDS: Readonly<Record<string, string>> = {
  b: "git.switch_branch",
  f: "git.fetch",
  F: "git.pull",
  P: "git.push",
  l: "git.log",
  z: "git.stash",
};

/** What `RET` or a click does on a line: show what it is about, or fold its section. */
export function openAction(line: Line, top: string): Action {
  switch (line.kind) {
    case "file":
      // Both sides of a conflict are in the file itself, between git's markers:
      // it is visited at the first of them (WORKSPACE 8.6).
      if (line.section === "conflicted") return { command: "conflict.visit", args: [fullPath(top, line.path)] };
      return { command: "git.diff", args: [line.path, line.section === "staged"] };
    case "hunk":
      return { command: "git.diff", args: [line.path, line.section === "staged"] };
    case "commit":
      return { command: "git.show_commit", args: [line.commit.hash] };
    case "stash":
      return { command: "git.show_commit", args: [line.ref] };
    default:
      return { fold: line.section };
  }
}
