import assert from "node:assert/strict";
import { test } from "node:test";
import type { MenuItemConstructorOptions } from "electron";
import { aboutMenu, contextMenuTemplate, type EngineMenuItem, template } from "../src/main/menuitems.ts";

const items: EngineMenuItem[] = [
  { label: "File", children: [{ label: "Open…", command: "files.find", key: "C-x C-f" }, { label: "Nothing" }] },
  { label: "Help", children: [{ label: "Describe Key…", command: "describe_key" }] },
];

function host(mac: boolean) {
  const ran: string[] = [];
  let about = 0;
  return { mac, run: (command: string) => ran.push(command), about: () => about++, ran, shown: () => about };
}

const submenu = (menu: MenuItemConstructorOptions | undefined) => (menu?.submenu ?? []) as MenuItemConstructorOptions[];
const click = (item: MenuItemConstructorOptions | undefined) => (item?.click as (() => void) | undefined)?.();

test("an item runs its command, and one with no command cannot be chosen", () => {
  const h = host(false);
  const [file] = template(items, h);
  const [open, nothing] = submenu(file);
  click(open);
  assert.deepEqual(h.ran, ["files.find"]);
  assert.equal(open?.enabled, true);
  assert.equal(nothing?.enabled, false);
});

test("on macOS the application menu comes first, and About is its first item", () => {
  const h = host(true);
  const menus = template(items, h);
  assert.deepEqual(menus.map((m) => m.label), ["Rig", "File", "Help"]);
  const about = submenu(menus[0])[0];
  assert.equal(about?.label, "About Rig");
  // Not the system's own panel, which says what Electron is (ALG-22).
  assert.equal(about?.role, undefined);
  click(about);
  assert.equal(h.shown(), 1);
  assert.deepEqual(h.ran, []);
  assert.deepEqual(submenu(menus[2]).map((i) => i.label), ["Describe Key…"]);
});

// Left to their roles, Hide and Quit read Electron's name for the application, which is
// the package's: "Hide rig-frontend" (ALG-21).
const named = (menu: MenuItemConstructorOptions | undefined) =>
  submenu(menu).filter((i) => i.role === "hide" || i.role === "quit").map((i) => [i.role, i.label]);

test("on macOS, Hide and Quit name the application as About does", () => {
  const said = [["hide", "Hide Rig"], ["quit", "Quit Rig"]];
  assert.deepEqual(named(template(items, host(true))[0]), said);
  assert.deepEqual(named(aboutMenu()[0]), said);
});

test("elsewhere About is the last item of Help, after a separator", () => {
  const h = host(false);
  const menus = template(items, h);
  assert.deepEqual(menus.map((m) => m.label), ["File", "Help"]);
  const help = submenu(menus[1]);
  assert.deepEqual(help.map((i) => i.label ?? i.type), ["Describe Key…", "separator", "About Rig"]);
  click(help[2]);
  assert.equal(h.shown(), 1);
});

test("elsewhere, before the engine has sent a menu, Help holds About alone", () => {
  const menus = template([], host(false));
  assert.deepEqual(menus.map((m) => m.label), ["Help"]);
  assert.deepEqual(submenu(menus[0]).map((i) => i.label), ["About Rig"]);
});

test("the About window's menu acts on that window alone: nothing in it runs a command of the editor's", () => {
  const menus = aboutMenu();
  assert.deepEqual(menus.map((m) => m.label), ["Rig", "Edit", "Window"]);
  const all = menus.flatMap(submenu);
  // Every item is a role, which the system gives to the window that has the focus.
  assert.ok(all.every((item) => item.click === undefined && (item.role !== undefined || item.type === "separator")));
  assert.deepEqual(submenu(menus[1]).map((i) => i.role), ["copy", "selectAll"]);
  assert.deepEqual(submenu(menus[2]).map((i) => i.role), ["close"]);
  assert.ok(!all.some((item) => item.role === "cut" || item.role === "paste" || item.role === "about"));
});

test("a menu at the pointer shows each item's key, its lines between groups, and what cannot be chosen", () => {
  const chosen: string[] = [];
  const menu = contextMenuTemplate(
    [
      { separator: true },
      { id: "0", label: "Close", key: "s-w" },
      { id: "1", label: "Close to the Left", enabled: false },
      { separator: true },
      { separator: true },
      { id: "2", label: "Pin", key: "C-x C-p" },
      { label: "No id" },
      { separator: true },
    ],
    true,
    (id) => chosen.push(id),
  );
  // No line at either end, and one where two were asked for.
  assert.deepEqual(
    menu.map((item) => item.type ?? item.label),
    ["Close", "Close to the Left", "separator", "Pin"],
  );
  assert.equal(menu[0]?.accelerator, "Cmd+W");
  assert.equal(menu[0]?.registerAccelerator, false);
  assert.equal(menu[1]?.enabled, false);
  // A key of two chords cannot be shown beside an item.
  assert.equal(menu[3]?.accelerator, undefined);
  click(menu[3]);
  assert.deepEqual(chosen, ["2"]);
});
