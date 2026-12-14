// Where a list goes that is shown at a place in the text (doc/TYPING.md 4.3):
// under the line of the place, or above it when there is no room under it.
// All in the coordinates of whatever holds the list.

export interface Anchor {
  left: number;
  top: number;
  bottom: number;
}

export interface Size {
  width: number;
  height: number;
}

export interface Placement {
  left: number;
  top: number;
  /** Whether the list is above its place, not under it. */
  above: boolean;
}

/**
 * Where to put a list of the given size for an anchor in an area of the given
 * size.  Under the anchor if the list fits there, or if there is more room
 * there than above; otherwise above.  Never past the right or the left edge.
 */
export function placePopup(anchor: Anchor, size: Size, area: Size): Placement {
  const below = area.height - anchor.bottom;
  const above = below < size.height && anchor.top > below;
  const top = above ? Math.max(0, anchor.top - size.height) : anchor.bottom;
  const left = Math.max(0, Math.min(anchor.left, area.width - size.width));
  return { left, top, above };
}

export interface Box {
  left: number;
  top: number;
  width: number;
  height: number;
}

/**
 * Where to put the text that is shown beside a list (doc/LSP.md 7): to the
 * right of the list if it fits there, or if there is more room there than to
 * the left; otherwise to the left.  Its top is the list's, moved up as far as
 * is needed for it to end inside the area.
 */
export function placeBeside(list: Box, size: Size, area: Size, gap = 2): { left: number; top: number } {
  const right = area.width - (list.left + list.width) - gap;
  const leftRoom = list.left - gap;
  const onRight = right >= size.width || right >= leftRoom;
  const left = onRight ? list.left + list.width + gap : Math.max(0, list.left - gap - size.width);
  const top = Math.max(0, Math.min(list.top, area.height - size.height));
  return { left, top };
}

/**
 * Where a prompt goes that is drawn just above a box of the page, such as the
 * input cell of a conversation for the questions of its agent (doc/ACP.md
 * 26.3): as wide as the box, and its bottom GAP above the box's top.  Null
 * when the box's top is not in the area, or the prompt has no room above it:
 * the prompt then goes where a prompt goes.
 */
export function placeAbove(box: Box, height: number, area: Size, gap = 6): Box | null {
  if (box.width <= 0 || box.top < 0 || box.top > area.height) return null;
  const top = box.top - gap - height;
  if (top < 0) return null;
  return { left: box.left, top, width: box.width, height };
}
