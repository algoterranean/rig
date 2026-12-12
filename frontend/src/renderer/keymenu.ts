// The key menu: a panel of keys that floats over the main area, where the
// prompt palette is, while the engine has a menu open (doc/KEYMENUS.md 6).  The engine handles the
// keys.  This draws what it describes, and a click on an item sends that
// item's keys.

export interface KeyMenuItem {
  /** The keys of the item, in key notation: one, or a sequence. */
  keys: string[];
  label: string;
  /** "command", or "menu" for an item that opens another menu. */
  kind: string;
  /** Whether the menu stays open after the item. */
  stay: boolean;
  /** False when the command or the menu that the item names does not exist. */
  enabled: boolean;
  /** The value of the option that the item shows, when it shows one. */
  value?: string;
}

export interface KeyMenuColumn {
  heading: string;
  items: KeyMenuItem[];
}

export interface KeyMenuDescription {
  name: string;
  title: string;
  /** The titles of the menus that led to this one, the first one first. */
  back: string[];
  /** The keys typed so far of an item that has more than one. */
  pending: string[];
  columns: KeyMenuColumn[];
}

/** Keys as the panel writes them: in key notation, with a space between two. */
export function keyText(keys: string[]): string {
  return keys.join(" ");
}

/** Whether the keys typed so far can still lead to these keys. */
export function reachable(keys: string[], pending: string[]): boolean {
  return pending.length <= keys.length && pending.every((key, index) => keys[index] === key);
}

/**
 * The keys that a click on an item sends: those of the item that have not
 * been typed yet.  `null` for an item that the keys typed so far do not lead
 * to, where a click does nothing.
 */
export function keysToSend(keys: string[], pending: string[]): string[] | null {
  return reachable(keys, pending) ? keys.slice(pending.length) : null;
}

/** What an item is called for a reader that cannot see the panel. */
export function itemName(item: KeyMenuItem): string {
  const parts = [`${keyText(item.keys)}: ${item.label}`];
  if (item.kind === "menu") parts.push("menu");
  if (item.value !== undefined) parts.push(item.value);
  if (!item.enabled) parts.push("not available");
  return parts.join(", ");
}

function element(tag: string, className: string, text = ""): HTMLElement {
  const made = document.createElement(tag);
  made.className = className;
  if (text) made.textContent = text;
  return made;
}

export class KeyMenuView {
  readonly root: HTMLElement;
  private drawn = "";
  private readonly press: (keys: string[]) => void;

  /** `press` is called with the keys to send for an item that was clicked. */
  constructor(press: (keys: string[]) => void) {
    this.press = press;
    this.root = element("div", "rig-keymenu");
    this.root.setAttribute("role", "menu");
    this.root.hidden = true;
    // A press here must not take the keyboard from the text.
    this.root.addEventListener("mousedown", (event) => event.preventDefault());
  }

  update(description: KeyMenuDescription | null): void {
    const key = description === null ? "" : JSON.stringify(description);
    if (key === this.drawn) return;
    this.drawn = key;
    this.root.hidden = description === null;
    if (description === null) {
      this.root.replaceChildren();
      return;
    }
    this.root.setAttribute("aria-label", description.title);
    const head = element("div", "rig-keymenu-head");
    const trail = element("span", "rig-keymenu-trail");
    for (const title of description.back) trail.append(element("span", "rig-keymenu-back", title), element("span", "rig-keymenu-sep", "›"));
    trail.append(element("span", "rig-keymenu-title", description.title));
    const pending = element("span", "rig-keymenu-pending", description.pending.length > 0 ? `${keyText(description.pending)}-` : "");
    head.append(trail, pending);
    const columns = element("div", "rig-keymenu-columns");
    for (const column of description.columns) {
      const box = element("div", "rig-keymenu-column");
      box.setAttribute("role", "group");
      box.setAttribute("aria-label", column.heading);
      box.append(element("div", "rig-keymenu-heading", column.heading));
      for (const item of column.items) box.append(this.item(item, description.pending));
      columns.append(box);
    }
    this.root.replaceChildren(head, columns);
  }

  private item(item: KeyMenuItem, pending: string[]): HTMLElement {
    const row = element("div", "rig-keymenu-item");
    row.setAttribute("role", "menuitem");
    row.setAttribute("aria-label", itemName(item));
    row.dataset["keys"] = keyText(item.keys);
    row.classList.toggle("rig-keymenu-stay", item.stay);
    row.classList.toggle("rig-keymenu-submenu", item.kind === "menu");
    row.classList.toggle("rig-keymenu-off", !item.enabled || !reachable(item.keys, pending));
    if (!item.enabled) row.setAttribute("aria-disabled", "true");
    row.append(element("kbd", "rig-keymenu-key", keyText(item.keys)), element("span", "rig-keymenu-label", item.label));
    if (item.value !== undefined) row.append(element("span", "rig-keymenu-value", item.value));
    row.addEventListener("click", () => {
      const keys = keysToSend(item.keys, pending);
      if (keys !== null && keys.length > 0) this.press(keys);
    });
    return row;
  }
}
