// Blocks that are drawn below a line (ENGINE 4.3): the outputs of a
// notebook's cell (doc/NOTEBOOKS.md section 5).  A line's `attrs.below` is a
// list of them.  They are not text of the buffer: no position is in a block,
// and a cursor steps over it.  This module takes what the engine sent and
// nothing of the page, so that it can be tested without one.

/** What a click on a run does: the command and its arguments, what the pointer is told, and an icon drawn in place of the text. */
export type BelowAction = { command: string[]; title: string; icon: string };
/** A run of a row: its text, its face id, and what a click on it does, if anything. */
export type BelowRun = [string, number] | [string, number, BelowAction];
/** Rows of text.  Each row is runs of [text, face id, action?]; `face` is a face for the whole of each row, or 0.
 *  `space` is the room above the block, in ems: 0 to 4. */
export type BelowText = { t: "text"; rows: BelowRun[][]; face: number; space: number };
/** An image that is a resource of the frame.  A size that the engine did not give is null. */
export type BelowImage = { t: "image"; image: number; width: number | null; height: number | null; alt: string };
export type BelowBlock = BelowText | BelowImage;

const MAX_IMAGE = 4096; // pixels, either way

function face(value: unknown): number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0 ? value : 0;
}

/** The action of a run, if it has one that names a command. */
function action(value: unknown): BelowAction | null {
  if (!value || typeof value !== "object") return null;
  const sent = value as Record<string, unknown>;
  const command = sent["command"];
  if (!Array.isArray(command) || command.length === 0 || !command.every((part) => typeof part === "string")) return null;
  return {
    command: command as string[],
    title: typeof sent["title"] === "string" ? sent["title"] : "",
    icon: typeof sent["icon"] === "string" ? sent["icon"] : "",
  };
}

function size(value: unknown): number | null {
  return typeof value === "number" && value > 0 ? Math.min(MAX_IMAGE, value) : null;
}

/** The blocks below a line with these `attrs`.  What is not a block of a kind that is known is left out. */
export function belowOf(attrs: Record<string, unknown>): BelowBlock[] {
  const sent = attrs["below"];
  if (!Array.isArray(sent)) return [];
  const blocks: BelowBlock[] = [];
  for (const item of sent as unknown[]) {
    if (!item || typeof item !== "object") continue;
    const block = item as Record<string, unknown>;
    if (block["t"] === "text" && Array.isArray(block["rows"])) {
      const rows: BelowRun[][] = [];
      for (const row of block["rows"] as unknown[]) {
        const runs: BelowRun[] = [];
        if (Array.isArray(row)) {
          for (const run of row as unknown[]) {
            if (!Array.isArray(run) || typeof run[0] !== "string") continue;
            const does = action(run[2]);
            runs.push(does ? [run[0], face(run[1]), does] : [run[0], face(run[1])]);
          }
        }
        rows.push(runs);
      }
      const room = block["space"];
      const space = typeof room === "number" && Number.isFinite(room) ? Math.min(4, Math.max(0, room)) : 0;
      blocks.push({ t: "text", rows, face: face(block["face"]), space });
    } else if (block["t"] === "image" && typeof block["image"] === "number") {
      blocks.push({
        t: "image",
        image: block["image"],
        width: size(block["width"]),
        height: size(block["height"]),
        alt: typeof block["alt"] === "string" ? block["alt"] : "",
      });
    }
  }
  return blocks;
}

/** The button at the right of a line with these `attrs`, inside its ground (ENGINE 4.3), such as
 *  the one that takes a queued prompt out of the queue.  Null if it has none that names a command. */
export function lineButtonOf(attrs: Record<string, unknown>): BelowAction | null {
  return action(attrs["button"]);
}

/** Whether a line with these `attrs` has anything drawn below it. */
export function hasBelow(attrs: Record<string, unknown>): boolean {
  return Array.isArray(attrs["below"]) && attrs["below"].length > 0;
}
