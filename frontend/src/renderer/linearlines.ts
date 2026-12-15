// The lines of the Linear panel (WORKSPACE.md section 5.8), worked out from
// what the engine said of the project's tickets.  Nothing here touches the
// page: `linearpanel.ts` draws these lines, and the keys move over them.

/** One ticket, as the engine tells it (WORKSPACE.md section 6). */
export interface LinearTicket {
  id: string; // the identifier, "ALG-222"
  title: string;
  priority: number; // 0 for none, then 1 (urgent) to 4 (low)
  priority_label: string; // Linear's word for it
  state: string;
  assignee: string | null;
}

/** The tickets of one state. */
export interface LinearGroup {
  name: string;
  type: string; // "started", "unstarted", "backlog" or "triage"
  tickets: LinearTicket[];
}

/** A button under the panel's hint: a command, with the words to say on it. */
export interface LinearAction {
  label: string;
  command: string;
  args: (string | number | boolean | null)[];
}

export interface LinearInfo {
  team: string;
  reading: boolean;
  hint: string | null;
  action: LinearAction | null;
  groups: LinearGroup[];
  more: boolean;
}

/** One line of the panel.  `id` is its own among the lines of one project. */
export type Line =
  | { id: string; section: string; kind: "heading"; title: string; count: number }
  | { id: string; section: string; kind: "ticket"; ticket: LinearTicket };

/** The priority that is marked as needing attention soon (INTERFACE C4). */
export const URGENT = 1;

/** A section's name: the state's, which is its own among the states of a team. */
export function sectionId(group: LinearGroup): string {
  return `state:${group.name}`;
}

/** The lines on show, top to bottom: a folded section is its heading alone. */
export function visibleLines(groups: LinearGroup[], folded: ReadonlySet<string>): Line[] {
  return groups.flatMap((group): Line[] => {
    const section = sectionId(group);
    const heading: Line = { id: section, section, kind: "heading", title: group.name, count: group.tickets.length };
    if (folded.has(section)) return [heading];
    return [heading, ...group.tickets.map((ticket): Line => ({ id: `ticket:${ticket.id}`, section, kind: "ticket", ticket }))];
  });
}

/** What a ticket's tooltip says: the whole title, its state, its priority and who has it. */
export function ticketTitle(ticket: LinearTicket): string {
  const parts = [ticket.state];
  if (ticket.priority > 0) parts.push(ticket.priority_label);
  if (ticket.assignee) parts.push(ticket.assignee);
  return `${ticket.id} ${ticket.title}\n${parts.join(" · ")}`;
}

/**
 * Where the point goes when the line that it was on has gone (the ticket was
 * closed, its section folded): the line now at the same place, or the last.
 */
export function pointAfter(lines: Line[], was: string | null, index: number): string | null {
  if (lines.length === 0) return null;
  if (was !== null && lines.some((line) => line.id === was)) return was;
  return (lines[Math.max(0, Math.min(lines.length - 1, index))] as Line).id;
}

/** What a key or a click does: run a command, fold or unfold a section, or move the point. */
export type Action = { command: string; args: string[] } | { fold: string; open?: boolean } | { point: string } | null;

/** What `RET` or a click does: open the ticket in the browser, or fold the section. */
export function openAction(line: Line): Action {
  return line.kind === "ticket" ? { command: "linear.open", args: [line.ticket.id] } : { fold: line.section };
}

/** What `TAB` does on any line: fold or unfold its section. */
export function tabAction(line: Line): Action {
  return { fold: line.section };
}

/** What `<right>` does (INTERFACE X3): unfold a folded section. */
export function rightAction(line: Line, folded: ReadonlySet<string>): Action {
  return line.kind === "heading" && folded.has(line.section) ? { fold: line.section, open: true } : null;
}

/** What `<left>` does (INTERFACE X3): fold an open section, or go from a ticket to its heading. */
export function leftAction(line: Line, folded: ReadonlySet<string>): Action {
  if (line.kind === "ticket") return { point: line.section };
  return folded.has(line.section) ? null : { fold: line.section, open: false };
}
