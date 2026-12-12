// What a line says of a minibuffer that is embedded in it (ENGINE 4.3), apart
// from which one it is.  A field of several lines says how many lines of it
// are shown.  It may also say the most columns that it takes, and it is then
// drawn narrower than its line and in the middle of it, and two texts for a
// row of information under what is typed.

export interface Field {
  /** The fewest and the most lines shown, for a field of several lines. */
  lines: [number, number] | null;
  /** The most columns that the field takes, when it says so. */
  columns: number | null;
  /** The text at the left of the row of information and the text at its right, when either is there. */
  info: [string, string] | null;
}

/** The field that OBJECT describes.  Only a field of several lines has a width or a row. */
export function fieldOf(object: Record<string, unknown>): Field {
  const given = Array.isArray(object["lines"]) ? (object["lines"] as unknown[]).map(Number) : null;
  if (!given) return { lines: null, columns: null, info: null };
  const fewest = Math.max(1, given[0] || 1);
  const lines: [number, number] = [fewest, Math.max(fewest, given[1] || 1)];
  const width = object["width"];
  const columns = typeof width === "number" && Number.isFinite(width) && width >= 1 ? Math.floor(width) : null;
  const said = Array.isArray(object["info"]) ? (object["info"] as unknown[]) : [];
  const text = (value: unknown) => (typeof value === "string" ? value : "");
  const info: [string, string] = [text(said[0]), text(said[1])];
  return { lines, columns, info: info[0] || info[1] ? info : null };
}
