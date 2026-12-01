// The search box's switches and label, apart from the page: what the engine
// sends in a minibuffer's options (doc/SEARCH.md 10.3), made ready to draw.

/** Something of a minibuffer's that is on or off, with the command that changes it. */
export interface Switch {
  name: string;
  text: string;
  title: string;
  command: string;
  on: boolean;
}

/** The switches in a minibuffer's options.  An entry that is not a switch is left out. */
export function switchesOf(options: Record<string, unknown>): Switch[] {
  const sent = options["switches"];
  if (!Array.isArray(sent)) return [];
  const found: Switch[] = [];
  for (const entry of sent as unknown[]) {
    if (typeof entry !== "object" || entry === null) continue;
    const { name, text, title, command, on } = entry as Record<string, unknown>;
    if (typeof name !== "string" || typeof text !== "string" || typeof command !== "string") continue;
    found.push({ name, text, title: typeof title === "string" ? title : name, command, on: on === true });
  }
  return found;
}

/** Whether a search box's label says that the pattern finds nothing, or cannot be used. */
export function failing(label: string): boolean {
  return /^(No match|Bad pattern|Pattern too slow)/.test(label);
}

/** The switches that are on, as text to put before a label where they are
 * not drawn as buttons: `[.* Aa] `.  Empty when none is on. */
export function switchesPrefix(switches: Switch[]): string {
  const on = switches.filter((item) => item.on).map((item) => item.text);
  return on.length > 0 ? `[${on.join(" ")}] ` : "";
}
