// The git panel (WORKSPACE.md section 5.5): the lower half of the details
// sidebar, laid out as Magit's status buffer is.  What it shows is what the
// engine last said of the project's repository; everything it does is a
// command sent to the engine, which answers with the repository as it then
// is.  Which lines there are, and what a key does on each, is `gitlines.ts`.

import {
  type Action,
  type GitCommit,
  type GitInfo,
  type Line,
  SECTIONS,
  type HunkSection,
  type Section,
  type SectionName,
  PANEL_COMMANDS,
  applyAction,
  discardAction,
  openAction,
  pointAfter,
  popAction,
  sectionsOf,
  stageAction,
  tabAction,
  unfoldedAfter,
  unfoldedFiles,
  unstageAction,
  visibleLines,
} from "./gitlines.ts";
import { symbolElement } from "./icons.ts";

export type { GitInfo, GitRow } from "./gitlines.ts";

export interface GitPanelHost {
  command(name: string, args?: (string | number | boolean | null)[]): void;
  /** Give the keyboard back to the text. */
  refocus(): void;
  /** Whether the engine is asking something: the keys are then the answer's. */
  prompting(): boolean;
  /** Which sections of a project's panel are folded, for the engine to keep. */
  folded(workspace: number, sections: string[]): void;
  /** Which files of a project's panel are unfolded to their hunks: the engine answers with the hunks. */
  unfolded(workspace: number, files: [string, string][]): void;
}

/** The project the panel is about: the engine's id for it, and the folds it kept. */
export interface GitProject {
  id: number;
  root: string | null;
  git_folded?: string[];
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text?: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  if (text !== undefined) made.textContent = text; // text, never markup
  return made;
}

export class GitPanel {
  /** What goes beside the pane's heading: buttons to commit and to ask git again. */
  readonly tools: HTMLDivElement;
  /** The panel itself, which fills the pane's body. */
  readonly element: HTMLDivElement;
  /** Whether the panel has the keyboard: bare keys are then its own. */
  active = false;
  private host: GitPanelHost;
  private commitButton: HTMLButtonElement;
  private list: HTMLDivElement;
  private hint: HTMLDivElement;
  private info: GitInfo | null = null;
  private project: GitProject | null = null;
  private sections: Section[] = [];
  private lines: Line[] = [];
  private lineEls = new Map<string, HTMLElement>();
  // The line the keys are about, and where it was among the lines: when it
  // goes (its file was staged), the point stays at that place.
  private point: string | null = null;
  private pointIndex = 0;
  // The folded sections of each project seen, by its root.
  private foldedBy = new Map<string, Set<string>>();
  private drawn = "";
  // The unfolded files as the engine was last told them, until it answers:
  // a second TAB before the answer builds on the first.
  private unfoldedSent: [HunkSection, string][] | null = null;

  constructor(host: GitPanelHost) {
    this.host = host;
    this.tools = el("div", "rig-pane-tools");
    this.commitButton = this.tool("check", "Commit what is staged", () => this.run({ command: "git.commit", args: [] }));
    this.commitButton.classList.add("rig-git-commit-button");
    this.tools.append(
      this.commitButton,
      this.tool("refresh", "Ask git again", () => host.command("git.refresh")),
    );

    this.element = el("div", "rig-git-panel");
    this.hint = el("div", "rig-pane-hint");
    this.list = el("div", "rig-git-list");
    this.list.setAttribute("role", "tree");
    this.list.setAttribute("aria-label", "Git status");
    this.element.append(this.hint, this.list);
    this.element.addEventListener("click", (event) => {
      // A click on a hunk's lines is on that hunk: the point goes to it, so
      // that the next key is about the hunk that was clicked.
      const body = (event.target as Element).closest<HTMLElement>(".rig-git-hunk-body");
      const hunk = body?.dataset["id"];
      if (hunk !== undefined && this.lines.some((candidate) => candidate.id === hunk)) {
        this.setPoint(hunk);
        this.setActive(true);
        return;
      }
      const row = (event.target as Element).closest<HTMLElement>(".rig-git-line");
      const line = row ? this.lines.find((candidate) => candidate.id === row.dataset["id"]) : undefined;
      if (!line) return;
      this.setPoint(line.id);
      this.setActive(true); // a click in the panel gives it the keyboard
      // A click on a file's twist unfolds the file; anywhere else on the line it opens the diff.
      const onTwist = (event.target as Element).closest(".rig-git-twist") !== null && line.kind === "file";
      this.run(onTwist ? tabAction(line) : openAction(line, this.info?.top ?? ""));
    });
    this.update(null, null);
  }

  private tool(symbol: string, title: string, run: () => void): HTMLButtonElement {
    const button = el("button", "rig-pane-tool");
    button.append(symbolElement(symbol));
    button.type = "button";
    button.title = title;
    button.setAttribute("aria-label", title);
    button.addEventListener("click", () => {
      run();
      this.host.refocus();
    });
    return button;
  }

  private get folded(): Set<string> {
    const key = this.project?.root ?? "";
    let set = this.foldedBy.get(key);
    if (!set) {
      // First sight of this project: the folds the engine kept for it, if any.
      set = new Set(this.project?.git_folded ?? []);
      this.foldedBy.set(key, set);
    }
    return set;
  }

  /** Show the repository as the engine last described it, for this project (null when there is none). */
  update(info: GitInfo | null, project: GitProject | null): void {
    const sameProject = (project?.root ?? null) === (this.project?.root ?? null) && project?.id === this.project?.id;
    this.project = project;
    if (!sameProject) {
      this.point = null;
      this.unfoldedSent = null;
    }
    const key = JSON.stringify([info, project?.id ?? null, project?.root ?? null, [...this.folded].sort()]);
    if (key === this.drawn) return;
    this.drawn = key;
    if (info !== this.info) this.unfoldedSent = null; // the engine has answered
    this.info = info;
    this.render();
  }

  private render(): void {
    const info = this.info;
    this.list.hidden = info === null;
    this.hint.hidden = info !== null;
    this.hint.textContent = this.project !== null && this.project.root !== null ? "This project is not in a git repository." : "Add a project to see its changes.";
    const staged = info?.staged.length ?? 0;
    this.commitButton.disabled = staged === 0;
    this.commitButton.hidden = info === null;
    this.commitButton.title = staged > 0 ? "Commit what is staged" : "Nothing is staged";
    this.lineEls.clear();
    if (info === null) {
      this.sections = [];
      this.lines = [];
      this.list.replaceChildren();
      this.setActive(false);
      return;
    }
    const folded = this.folded;
    this.sections = sectionsOf(info);
    this.lines = visibleLines(this.sections, folded);
    this.point = pointAfter(this.lines, this.point, this.pointIndex);
    this.pointIndex = Math.max(
      0,
      this.lines.findIndex((line) => line.id === this.point),
    );
    const made = this.sections.map((section) => {
      const group = el("div", "rig-git-section");
      group.dataset["section"] = section.name;
      group.setAttribute("role", "group");
      const closed = folded.has(section.name);
      const shown = closed ? [section.first] : [section.first, ...section.rest];
      group.append(...shown.flatMap((line) => this.line(line, line === section.first, closed)));
      return group;
    });
    const files = info.staged.length + info.changes.length + info.untracked.length + info.conflicted.length;
    if (files === 0) {
      // Said under the header, where the lists of files would be.
      made.splice(1, 0, el("div", "rig-git-clean", "Nothing has changed."));
    }
    this.list.replaceChildren(...made);
    this.markPoint();
  }

  private line(line: Line, first: boolean, closed: boolean): HTMLElement[] {
    const row = el("div", `rig-git-line rig-git-${line.kind}`);
    const made: HTMLElement[] = [row];
    row.dataset["id"] = line.id;
    row.dataset["section"] = line.section;
    row.setAttribute("role", "treeitem");
    if (first) row.setAttribute("aria-expanded", String(!closed));
    // A file with hunks to show has a twist of its own, and so has a directory of files.
    const unfolds = line.kind === "file" && (line.section === "changes" || line.section === "staged");
    if (unfolds) row.setAttribute("aria-expanded", String(line.unfolded));
    const shut = line.kind === "dir" && this.folded.has(line.id);
    if (line.kind === "dir") row.setAttribute("aria-expanded", String(!shut));
    const twist = el("span", "rig-git-twist", first ? (closed ? "▸" : "▾") : unfolds ? (line.unfolded ? "▾" : "▸") : line.kind === "dir" ? (shut ? "▸" : "▾") : "");
    // In a tree of files, each is as deep as the directories that it is in (doc/CONSISTENCY.md stage 5).
    const depth = line.kind === "dir" ? line.depth : line.kind === "file" ? (line.depth ?? 0) : 0;
    if (depth > 0) row.style.setProperty("--rig-git-depth", String(depth));
    row.append(twist);
    switch (line.kind) {
      case "heading":
        // A list that was cut short says so: the count is of them all.
        row.append(el("span", "rig-git-heading", line.title), el("span", "rig-git-count", line.count > line.listed ? ` (${line.count}, first ${line.listed} listed)` : ` (${line.count})`));
        if (line.section === "staged") row.append(this.actions(["−", "Unstage all", "unstage_all", unstageAction(line)]));
        if (line.section === "changes") row.append(this.actions(["+", "Stage all changes", "stage_all", stageAction(line)]));
        if (line.section === "untracked") row.append(this.actions(["+", "Stage all new files", "stage_all", stageAction(line)]));
        break;
      case "head":
        row.append(el("span", "rig-git-label", "Head:"));
        // The branch, after its sign, in the text's colour: the accent is for focus
        // and selection only (doc/CONSISTENCY.md stage 2).
        if (line.branch !== null) row.append(el("span", "rig-git-ref rig-git-head-branch", `\u2387 ${line.branch}`));
        else if (line.hash !== null) row.append(el("span", "rig-git-hash", line.hash));
        row.append(el("span", "rig-git-subject", line.hash === null ? " (no commits yet)" : ` ${line.subject}`));
        break;
      case "merge":
        row.append(el("span", "rig-git-label", "Merge:"), el("span", "rig-git-ref rig-git-ref-remote", line.upstream), el("span", "rig-git-subject", ` ${line.subject}`));
        break;
      case "dir":
        row.dataset["path"] = line.path;
        row.title = line.path;
        row.append(cutInTheMiddle(`${line.path.split("/").pop() ?? line.path}/`));
        break;
      case "file": {
        row.classList.add(`rig-git-is-${line.state}`);
        row.dataset["path"] = line.path;
        row.title = `${line.path} (${line.state})`;
        // An untracked file has no state to say beyond the section it is in.
        if (line.section !== "untracked") row.append(el("span", "rig-git-state", line.state));
        // Under its directory's line, a file is its name; a name too long is cut in the middle.
        row.append(cutInTheMiddle((line.depth ?? 0) > 0 ? (line.path.split("/").pop() ?? line.path) : line.path));
        if (line.section === "staged") {
          row.append(this.actions(["−", "Unstage", "unstage", unstageAction(line)]));
        } else {
          const discard: [string, string, string, Action] = ["↶", line.section === "untracked" ? "Delete" : "Discard changes", "discard", discardAction(line)];
          const stage: [string, string, string, Action] = ["+", line.section === "conflicted" ? "Mark as resolved" : "Stage", "stage", stageAction(line)];
          row.append(this.actions(...(line.section === "conflicted" ? [stage] : [discard, stage])));
        }
        break;
      }
      case "hunk": {
        row.dataset["path"] = line.path;
        row.title = `${line.hunk.ranges} ${line.hunk.context}`.trim();
        row.append(el("span", "rig-git-hash", line.hunk.ranges), el("span", "rig-git-subject", line.hunk.context ? ` ${line.hunk.context}` : ""));
        if (line.section === "staged") {
          row.append(this.actions(["−", "Unstage this hunk", "unstage", unstageAction(line)]));
        } else {
          row.append(this.actions(["↶", "Discard this hunk", "discard", discardAction(line)], ["+", "Stage this hunk", "stage", stageAction(line)]));
        }
        // The hunk's lines stand under its heading, and are part of it: the
        // point is on the hunk, not on a line of it.
        const body = el("div", "rig-git-hunk-body");
        body.dataset["id"] = line.id;
        for (const text of line.hunk.lines) {
          const kind = text.startsWith("+") ? "added" : text.startsWith("-") ? "removed" : text.startsWith("\\") ? "note" : "context";
          body.append(el("div", `rig-git-hunk-line rig-git-hunk-${kind}`, text === "" ? " " : text));
        }
        if (line.hunk.more > 0) body.append(el("div", "rig-git-hunk-line rig-git-hunk-note", `[${line.hunk.more} more lines]`));
        made.push(body);
        break;
      }
      case "stash":
        row.title = line.subject;
        row.append(el("span", "rig-git-hash", line.ref), el("span", "rig-git-subject", ` ${line.subject}`));
        break;
      case "commit":
        row.title = line.commit.subject;
        row.append(...this.commit(line.commit));
        break;
    }
    this.lineEls.set(line.id, row);
    return made;
  }

  /** A commit's line: its hash, the refs at it, its subject. */
  private commit(commit: GitCommit): HTMLElement[] {
    const out: HTMLElement[] = [el("span", "rig-git-hash", commit.hash)];
    for (const ref of commit.refs) {
      out.push(el("span", "rig-git-gap", " "), el("span", `rig-git-ref rig-git-ref-${ref.kind}`, ref.name));
    }
    out.push(el("span", "rig-git-subject", ` ${commit.subject}`));
    return out;
  }

  /** The buttons at the right of a line, there when the pointer is on it. */
  private actions(...buttons: [text: string, title: string, name: string, action: Action][]): HTMLElement {
    const box = el("span", "rig-git-actions");
    for (const [text, title, name, action] of buttons) {
      const button = el("button", "rig-git-action", text);
      button.type = "button";
      button.title = title;
      button.dataset["action"] = name;
      button.setAttribute("aria-label", title);
      button.addEventListener("click", (event) => {
        event.stopPropagation(); // not a click on the line: the diff is not opened
        this.run(action);
        this.host.refocus();
      });
      box.append(button);
    }
    return box;
  }

  private run(action: Action): void {
    if (action === null) return;
    if ("fold" in action) this.toggle(action.fold);
    else if ("unfold" in action) this.unfold(action);
    else this.host.command(action.command, action.args);
  }

  /** Unfold a file to its hunks, or fold it: the engine is told, and answers with the hunks. */
  private unfold(action: { unfold: [HunkSection, string]; open: boolean }): void {
    if (this.info === null || this.project === null) return;
    // A hunk that is folded away cannot hold the point: its file's line takes it.
    if (!action.open) this.setPoint(`${action.unfold[0]}:${action.unfold[1]}`);
    this.unfoldedSent = unfoldedAfter(this.unfoldedSent ?? unfoldedFiles(this.info), action);
    this.host.unfolded(this.project.id, this.unfoldedSent);
  }

  /** Fold or unfold a section, and tell the engine, which keeps the folds. */
  /** Fold a section, by its name, or a directory, by its line's id, or open it again. */
  private toggle(name: string): void {
    const folded = this.folded;
    if (folded.has(name)) folded.delete(name);
    else folded.add(name);
    // A line that is folded away cannot hold the point: its section's first line takes it,
    // or the line of the directory that was folded.
    const section = this.sections.find((candidate) => candidate.name === name);
    if (section && section.rest.some((line) => line.id === this.point)) this.point = section.first.id;
    const dir = this.sections.flatMap((candidate) => candidate.rest).find((line) => line.id === name);
    const at = this.lines.find((line) => line.id === this.point);
    if (dir?.kind === "dir" && folded.has(name) && at && (at.kind === "file" || at.kind === "hunk" || at.kind === "dir") && at.path.startsWith(`${dir.path}/`)) this.point = dir.id;
    if (this.project !== null) this.host.folded(this.project.id, SECTIONS.filter((candidate) => folded.has(candidate)));
    this.update(this.info, this.project);
  }

  // -- the keyboard -----------------------------------------------------------------

  /** Give the panel the keyboard, or take it away. */
  setActive(active: boolean): void {
    this.active = active && this.info !== null && this.lines.length > 0;
    if (this.active && this.point === null) this.setPoint((this.lines[0] as Line).id);
    this.markPoint();
    if (this.active && this.point !== null) this.lineEls.get(this.point)?.scrollIntoView({ block: "nearest" });
  }

  private setPoint(id: string): void {
    this.point = id;
    this.pointIndex = Math.max(
      0,
      this.lines.findIndex((line) => line.id === id),
    );
    this.markPoint();
    this.lineEls.get(id)?.scrollIntoView({ block: "nearest" });
  }

  private markPoint(): void {
    this.element.classList.toggle("rig-keyboard", this.active);
    for (const [id, row] of this.lineEls) row.classList.toggle("rig-point", id === this.point);
  }

  /**
   * A key pressed while the panel has the keyboard.  True if it was the
   * panel's; false hands it on to the engine, as any key is when the text
   * has the keyboard.
   */
  key(event: KeyboardEvent): boolean {
    if (!this.active) return false;
    // The engine is asking (whether to discard; for a commit's message): the keys are the answer.
    if (this.host.prompting()) return false;
    if (event.ctrlKey || event.metaKey || event.altKey) {
      // A command for the editor: it gets the key, and the keyboard with it.
      this.setActive(false);
      return false;
    }
    const index = this.lines.findIndex((line) => line.id === this.point);
    const line = index >= 0 ? (this.lines[index] as Line) : null;
    const go = (to: number) => {
      const target = this.lines[Math.max(0, Math.min(this.lines.length - 1, to))];
      if (target) this.setPoint(target.id);
    };
    switch (event.key) {
      case "Escape":
        this.setActive(false);
        return true;
      case "n":
      case "ArrowDown":
        go(index + 1);
        return true;
      case "p":
      case "ArrowUp":
        go(index < 0 ? 0 : index - 1);
        return true;
      case "Home":
        go(0);
        return true;
      case "End":
        go(this.lines.length - 1);
        return true;
      case "Tab":
        if (line) this.run(tabAction(line));
        return true;
      case "s":
        if (line) this.run(stageAction(line));
        return true;
      case "u":
        if (line) this.run(unstageAction(line));
        return true;
      case "S":
        this.host.command("git.stage_all", []);
        return true;
      case "U":
        this.host.command("git.unstage_all", []);
        return true;
      case "k":
        if (line) this.run(discardAction(line));
        return true;
      case "c":
        this.host.command("git.commit", []);
        return true;
      case "g":
        this.host.command("git.refresh", []);
        return true;
      case "Enter":
        if (line) this.run(openAction(line, this.info?.top ?? ""));
        return true;
      case "a":
        if (line) this.run(applyAction(line));
        return true;
      case "A":
        if (line) this.run(popAction(line));
        return true;
      default: {
        // A key that runs one command wherever the point is: b, f, F, P, l, z.
        const command = Object.hasOwn(PANEL_COMMANDS, event.key) ? PANEL_COMMANDS[event.key] : undefined;
        if (command !== undefined) this.host.command(command, []);
        // Any other bare key is the panel's too, and does nothing: a character
        // is not typed into the text behind it, nor does Backspace delete there.
        return true;
      }
    }
  }

  /** What is drawn, for tests. */
  snapshot(): Record<string, unknown> {
    const rect = (element: Element | null | undefined) => {
      const r = element?.getBoundingClientRect();
      return r ? [r.left, r.top, r.width, r.height] : null;
    };
    const look = (element: Element | null | undefined) => {
      if (!element) return null;
      const style = getComputedStyle(element);
      return { color: style.color, weight: Number(style.fontWeight), italic: style.fontStyle === "italic", boxed: parseFloat(style.borderTopWidth) > 0, family: style.fontFamily };
    };
    return {
      hint: this.hint.hidden ? null : this.hint.textContent,
      active: this.active,
      point: this.point,
      folded: [...this.folded].sort(),
      commitEnabled: !this.commitButton.disabled && !this.commitButton.hidden,
      commitRect: rect(this.commitButton),
      clean: this.list.querySelector(".rig-git-clean") !== null,
      sections: [...this.list.querySelectorAll<HTMLElement>(".rig-git-section")].map((group) => ({
        name: group.dataset["section"],
        rect: rect(group),
        lines: [...group.querySelectorAll<HTMLElement>(".rig-git-line")].map((row) => ({
          id: row.dataset["id"],
          kind: [...row.classList].find((name) => name !== "rig-git-line" && name.startsWith("rig-git-") && !name.startsWith("rig-git-is-"))?.slice("rig-git-".length),
          path: row.dataset["path"] ?? null,
          state: row.querySelector(".rig-git-state")?.textContent ?? "",
          text: [...row.children]
            .filter((child) => !child.classList.contains("rig-git-actions") && !child.classList.contains("rig-git-twist"))
            .map((child) => child.textContent)
            .join(""),
          twist: row.querySelector(".rig-git-twist")?.textContent ?? "",
          rect: rect(row),
          // Wider than the panel means cut at its edge, not wrapped.
          cut: row.scrollWidth > row.clientWidth + 1,
          point: row.classList.contains("rig-point"),
          refs: [...row.querySelectorAll<HTMLElement>(".rig-git-ref")].map((ref) => ({ name: ref.textContent, kind: [...ref.classList].find((name) => name.startsWith("rig-git-ref-"))?.slice("rig-git-ref-".length), look: look(ref) })),
          hash: look(row.querySelector(".rig-git-hash")),
          heading: look(row.querySelector(".rig-git-heading")),
          actions: Object.fromEntries([...row.querySelectorAll<HTMLElement>(".rig-git-action")].map((b) => [b.dataset["action"], rect(b)])),
          // Of a hunk: the lines under its heading, and whether an added one is in a colour of its own.
          body: row.nextElementSibling?.classList.contains("rig-git-hunk-body") ? [...row.nextElementSibling.children].map((child) => child.textContent ?? "") : null,
          bodyRect: row.nextElementSibling?.classList.contains("rig-git-hunk-body") ? rect(row.nextElementSibling) : null,
          added: look(row.nextElementSibling?.querySelector(".rig-git-hunk-added"))?.color ?? null,
          removed: look(row.nextElementSibling?.querySelector(".rig-git-hunk-removed"))?.color ?? null,
        })),
      })),
    };
  }
}

/**
 * A path or a name, as two spans: what is cut short is the start, so that
 * its end, the name and its extension, shows (doc/CONSISTENCY.md stage 5).
 * The text of the two is the whole, as a test reads it.
 */
function cutInTheMiddle(text: string): HTMLSpanElement {
  const span = el("span", "rig-git-path");
  const keep = Math.min(text.length, 10);
  span.append(el("span", "rig-git-path-start", text.slice(0, text.length - keep)), el("span", "rig-git-path-end", text.slice(text.length - keep)));
  return span;
}
