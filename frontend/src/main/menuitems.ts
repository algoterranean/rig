// The application menu's items, from the engine's `menu` event (FRONTEND 8.4,
// ENGINE 8.6).  No Electron here, so that it can be tested: menu.ts installs
// what this makes.

import type { MenuItemConstructorOptions } from "electron";
import { accelerator } from "./accelerator.ts";
import { ABOUT_LABEL, APP_NAME } from "./aboutpage.ts";

export interface EngineMenuItem {
  label: string;
  command?: string;
  key?: string;
  enabled?: boolean;
  children?: EngineMenuItem[];
}

export interface MenuHost {
  mac: boolean;
  /** Hands a chosen item's command to the engine. */
  run: (command: string) => void;
  /** Shows the About window (about.ts). */
  about: () => void;
}

/**
 * The items macOS expects of every application, under whatever comes first in
 * its first menu.  Hide and Quit are given their labels here.  Left to their
 * roles they would read Electron's name for the application, which is the
 * `name` of package.json: "Hide rig-frontend" (ALG-21).  That name is not
 * changed to suit the menu, because Electron also names its data directory
 * with it, and "Rig" there would be the engine's own directory
 * (`rig/paths.py`) on a file system that ignores case.
 */
function applicationItems(): MenuItemConstructorOptions[] {
  return [
    { role: "hide", label: `Hide ${APP_NAME}` },
    { role: "hideOthers" },
    { role: "unhide" },
    { type: "separator" },
    { role: "quit", label: `Quit ${APP_NAME}` },
  ];
}

/** The menu template for a window. */
export function template(items: EngineMenuItem[], host: MenuHost): MenuItemConstructorOptions[] {
  const convert = (item: EngineMenuItem): MenuItemConstructorOptions => {
    if (item.children) return { label: item.label, submenu: item.children.map(convert) };
    const shown = accelerator(item.key, host.mac);
    const command = item.command ?? "";
    return {
      label: item.label,
      enabled: item.enabled !== false && command.length > 0,
      // Shown beside the item; the key itself is the engine's to handle.
      ...(shown ? { accelerator: shown, registerAccelerator: false } : {}),
      click: () => host.run(command),
    };
  };
  const menus = items.map(convert);
  // The About window is the frontend's own, not a command of the engine's (ALG-22).
  const about: MenuItemConstructorOptions = { label: ABOUT_LABEL, click: () => host.about() };
  if (host.mac) {
    menus.unshift({ label: APP_NAME, submenu: [about, { type: "separator" }, ...applicationItems()] });
    return menus;
  }
  // Elsewhere there is no application menu, and About is the last item of Help.
  const help = menus.find((menu) => menu.label === "Help" && Array.isArray(menu.submenu));
  if (help) (help.submenu as MenuItemConstructorOptions[]).push({ type: "separator" }, about);
  else menus.push({ label: "Help", submenu: [about] });
  return menus;
}

/**
 * The application menu of macOS while the About window is the one in front.
 * The editor's menu would act on the editor behind it: Cut there would take
 * text out of a buffer.  This one holds only what a window of text to be
 * read can do, and each item acts on the window that has the focus.
 */
export function aboutMenu(): MenuItemConstructorOptions[] {
  return [
    { label: APP_NAME, submenu: applicationItems() },
    { label: "Edit", submenu: [{ role: "copy" }, { role: "selectAll" }] },
    { label: "Window", submenu: [{ role: "close" }] },
  ];
}

/**
 * The template of a menu at the pointer (`rig:context-menu`) from the items
 * the page gives: each an id and a label, with the key of its command and
 * whether it can be chosen now, or a line between groups.  CHOOSE is told the
 * id of the item clicked.
 */
export function contextMenuTemplate(items: unknown[], mac: boolean, choose: (id: string) => void): MenuItemConstructorOptions[] {
  const template: MenuItemConstructorOptions[] = [];
  for (const item of items) {
    const { id, label, key, enabled, separator } = (item ?? {}) as Record<string, unknown>;
    if (separator === true) {
      // No line at the top, and never two together.
      if (template.length > 0 && template[template.length - 1]?.type !== "separator") template.push({ type: "separator" });
      continue;
    }
    if (typeof id !== "string" || typeof label !== "string" || id === "") continue;
    const shown = accelerator(typeof key === "string" ? key : undefined, mac);
    template.push({
      label,
      enabled: enabled !== false,
      // Shown beside the item; the key itself is the engine's to handle.
      ...(shown ? { accelerator: shown, registerAccelerator: false } : {}),
      click: () => choose(id),
    });
  }
  if (template[template.length - 1]?.type === "separator") template.pop();
  return template;
}
