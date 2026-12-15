// The pane of pull requests (WORKSPACE.md 5.5.2) and the heights of the
// details sidebar's panes, as pure functions: what a line says, where a key
// moves to or what it runs, and how a drag shares out the height.  The DOM
// is `pullspanel.ts` and `workbench.ts`; this is what unit tests cover.

/** A pull request, as the engine sends it in `pulls`. */
export interface Pull {
  number: number;
  title: string;
  draft: boolean;
  url: string;
  /** Whether its head is the branch that is checked out. */
  current: boolean;
}

/** The `pulls` event: the repository on GitHub, its open pull requests, and what to say in their place. */
export interface PullInfo {
  repository: string;
  pulls: Pull[];
  message: string | null;
}

/** The parts of a line: the number and `draft` are secondary to the title (INTERFACE C5). */
export interface PullLabel {
  number: string;
  draft: string | null;
  title: string;
}

export function pullLabel(pull: Pull): PullLabel {
  return { number: `#${pull.number}`, draft: pull.draft ? "draft" : null, title: pull.title };
}

/** The heading's count: how many are listed, or nothing while there is a message in their place. */
export function pullCount(info: PullInfo | null): string {
  if (info === null || info.pulls.length === 0) return "";
  return String(info.pulls.length);
}

/** What a key does in the pane while it has the keyboard. */
export type PullAction =
  | { kind: "move"; to: number }
  | { kind: "open"; number: number }
  | { kind: "refresh" }
  | { kind: "fold" }
  | { kind: "leave" }
  | { kind: "none" };

/**
 * What KEY does with the line at POINT of PULLS (INTERFACE X3; WORKSPACE
 * 5.5.2).  Any other bare key is the pane's too, and does nothing: it is not
 * typed into the text behind it.
 */
export function pullKey(key: string, pulls: Pull[], point: number): PullAction {
  const last = pulls.length - 1;
  const at = Math.max(0, Math.min(point, last));
  switch (key) {
    case "Escape":
      return { kind: "leave" };
    case "n":
    case "ArrowDown":
      return last < 0 ? { kind: "none" } : { kind: "move", to: Math.min(last, at + 1) };
    case "p":
    case "ArrowUp":
      return last < 0 ? { kind: "none" } : { kind: "move", to: Math.max(0, at - 1) };
    case "Home":
      return last < 0 ? { kind: "none" } : { kind: "move", to: 0 };
    case "End":
      return last < 0 ? { kind: "none" } : { kind: "move", to: last };
    case "Enter": {
      const pull = pulls[at];
      return pull === undefined ? { kind: "none" } : { kind: "open", number: pull.number };
    }
    case "g":
      return { kind: "refresh" };
    case "Tab":
      return { kind: "fold" };
    default:
      return { kind: "none" };
  }
}

/** Where the point goes when the list changes: to the same pull request if it is still there, else the same place. */
export function pointAfter(pulls: Pull[], number: number | null, index: number): number {
  if (pulls.length === 0) return 0;
  const found = number === null ? -1 : pulls.findIndex((pull) => pull.number === number);
  return found >= 0 ? found : Math.max(0, Math.min(index, pulls.length - 1));
}

/** The shares of the height at first, and for a project that kept none: a third each. */
/** The details sidebar's panes, top to bottom: the file tree, git, the pull requests and Linear. */
export const PANES = 4;
export const EVEN_SPLIT: readonly number[] = Array.from({ length: PANES }, () => 1);

/** SHARES as the engine kept them, or the even split if they are not one number above nothing for each pane. */
export function sharesOf(shares: readonly number[] | undefined): number[] {
  if (shares === undefined || shares.length !== PANES || !shares.every((share) => Number.isFinite(share) && share > 0)) {
    return [...EVEN_SPLIT];
  }
  return [...shares];
}

/**
 * The shares after a line between pane ABOVE and pane BELOW is dragged by
 * DELTA pixels.  The two are the nearest panes on each side of the line that
 * take height: a pane that is folded or not shown between them is passed
 * over.  HEIGHTS are the panes' heights in pixels as they are drawn; the two
 * panes keep their share between them and divide it as the drag says, and
 * neither is made lower than LEAST pixels.  The other panes' shares are left
 * as they were.
 */
export function dragShares(
  shares: readonly number[],
  heights: readonly number[],
  above: number,
  below: number,
  delta: number,
  least: number,
): number[] {
  const out = sharesOf(shares);
  const top = heights[above] ?? 0;
  const bottom = heights[below] ?? 0;
  const both = top + bottom;
  if (above < 0 || below <= above || below >= out.length || both <= 0) return out;
  const floor = Math.min(least, both / 2);
  const moved = Math.max(floor, Math.min(both - floor, top + delta));
  const pair = (out[above] as number) + (out[below] as number);
  out[above] = round((pair * moved) / both);
  out[below] = round(pair - (out[above] as number));
  return out;
}

function round(share: number): number {
  return Math.round(share * 10000) / 10000;
}
