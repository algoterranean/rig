// What a line says of a minibuffer that is embedded in it (ENGINE 4.3), apart
// from which one it is.  A field of several lines says how many lines of it
// are shown.  It may also say the most columns that it takes, and it is then
// drawn narrower than its line and in the middle of it, and two texts for a
// row of information under what is typed.

/** A piece of the row of information: a text, and the command that a click on it runs, if any. */
export interface InfoItem {
  text: string;
  command: [string, ...string[]] | null;
  /** A share from 0 to 1 that a ring shows filled, such as how full a conversation's context is. */
  meter: number | null;
  /** What the pointer over the item shows. */
  title: string | null;
  /** The colour of a meter, when it is not the usual one: `unknown` (grey), `warning` or `error`. */
  tone: "unknown" | "warning" | "error" | null;
  /** An icon of the set (`icons.ts` SYMBOLS), drawn in place of the text, such as the button that attaches files. */
  symbol: string | null;
}

/** A preview of a file that what is typed attaches, over the field's border (doc/ACP.md 31.5). */
export interface Preview {
  /** The file's name, which picks its icon and is shown beside it. */
  name: string;
  /** Its name in the project, which the pointer over it shows. */
  title: string;
  /** The command that takes it out of what is typed: the preview's x runs it. */
  command: [string, ...string[]] | null;
  /** The resource of the picture, where the file is one: the preview is the picture. */
  image: number | null;
  /** The command that shows the picture enlarged: a click on it runs it. */
  show: [string, ...string[]] | null;
}

export interface Field {
  /** The fewest and the most lines shown, for a field of several lines. */
  lines: [number, number] | null;
  /** The most columns that the field takes, when it says so. */
  columns: number | null;
  /** What is at the left of the row of information and what is at its right, when either has anything. */
  info: [InfoItem[], InfoItem[]] | null;
  /** What is under the field's border, at its right. */
  below: InfoItem[];
  /** What is over the field's border, at its left: a preview of each file that is attached. */
  above: Preview[];
}

/** The field that OBJECT describes.  Only a field of several lines has a width or a row. */
export function fieldOf(object: Record<string, unknown>): Field {
  const given = Array.isArray(object["lines"]) ? (object["lines"] as unknown[]).map(Number) : null;
  if (!given) return { lines: null, columns: null, info: null, below: [], above: [] };
  const fewest = Math.max(1, given[0] || 1);
  const lines: [number, number] = [fewest, Math.max(fewest, given[1] || 1)];
  const width = object["width"];
  const columns = typeof width === "number" && Number.isFinite(width) && width >= 1 ? Math.floor(width) : null;
  const said = Array.isArray(object["info"]) ? (object["info"] as unknown[]) : [];
  const info: [InfoItem[], InfoItem[]] = [itemsOf(said[0]), itemsOf(said[1])];
  return { lines, columns, info: info[0].length || info[1].length ? info : null, below: itemsOf(object["below"]), above: previewsOf(object["above"]) };
}

/** A command and its arguments, all strings, or null if GIVEN is not one. */
export function commandOf(given: unknown): [string, ...string[]] | null {
  const run = Array.isArray(given) && given.length > 0 && given.every((part) => typeof part === "string");
  return run ? (given as [string, ...string[]]) : null;
}

/** The previews of the files that are attached; what is not one is left out. */
function previewsOf(given: unknown): Preview[] {
  if (!Array.isArray(given)) return [];
  return given.flatMap((item): Preview[] => {
    const { name, title, command, image, show } = (item ?? {}) as { name?: unknown; title?: unknown; command?: unknown; image?: unknown; show?: unknown };
    if (typeof name !== "string" || !name) return [];
    return [{
      name,
      title: typeof title === "string" && title ? title : name,
      command: commandOf(command),
      image: typeof image === "number" && Number.isInteger(image) ? image : null,
      show: commandOf(show),
    }];
  });
}

/** A side of the row: a text, or a list of items, each a text and a command, a meter, or an icon. */
function itemsOf(side: unknown): InfoItem[] {
  if (typeof side === "string") return side ? [{ text: side, command: null, meter: null, title: null, tone: null, symbol: null }] : [];
  if (!Array.isArray(side)) return [];
  return side.flatMap((item): InfoItem[] => {
    const { text, command, meter, title, tone, symbol } = (item ?? {}) as { text?: unknown; command?: unknown; meter?: unknown; title?: unknown; tone?: unknown; symbol?: unknown };
    const share = typeof meter === "number" && Number.isFinite(meter) ? Math.min(1, Math.max(0, meter)) : null;
    const icon = typeof symbol === "string" && symbol ? symbol : null;
    if (typeof text !== "string" || (!text && share === null && icon === null)) return [];
    const run = Array.isArray(command) && command.length > 0 && command.every((part) => typeof part === "string");
    const toned = tone === "unknown" || tone === "warning" || tone === "error" ? tone : null;
    return [{ text, command: run ? (command as [string, ...string[]]) : null, meter: share, title: typeof title === "string" && title ? title : null, tone: toned, symbol: icon }];
  });
}
