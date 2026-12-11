// What a row of the project sidebar says of the project's sessions with
// agents (WORKSPACE 5.3, doc/SUPERVISION.md 8).  These functions take the
// number as the engine sent it and no page, so that they can be tested as
// they are; the drawing is in workbench.ts.

/** The most that a row writes as a number.  Above it the row says "99+", so
 *  that it keeps its width; the design is for 10 to 30 sessions (S1), and all
 *  of them can wait in one project, so a count of two digits is written out. */
export const MOST = 99;

/** How many sessions wait, as a whole number: 0 for an engine that sends no
 *  such field (STABILITY 5.2), and for anything that is not a count. */
export function waitingCount(waiting: unknown): number {
  return typeof waiting === "number" && Number.isFinite(waiting) && waiting >= 1 ? Math.floor(waiting) : 0;
}

/** What the row shows at its right: nothing for a project with no session that waits. */
export function waitingText(waiting: unknown): string {
  const count = waitingCount(waiting);
  if (count === 0) return "";
  return count > MOST ? `${MOST}+` : String(count);
}

/** What the number's tooltip says.  It is exact whatever the row shows. */
export function waitingTitle(waiting: unknown): string {
  const count = waitingCount(waiting);
  if (count === 0) return "";
  return count === 1 ? "1 session with an agent waits for you" : `${count} sessions with agents wait for you`;
}
