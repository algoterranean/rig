// What the settings view shows, worked out apart from the page (doc/SETTINGS.md 5).

import assert from "node:assert/strict";
import { test } from "node:test";

import { choiceGroups, display, inScope, notes, scopeShowing, search, type SettingEntry, type SettingsScope, shown } from "../src/renderer/settings.ts";

const entry = (name: string, more: Partial<SettingEntry> = {}): SettingEntry => ({
  name,
  title: name.split("_").map((w) => w[0]?.toUpperCase() + w.slice(1)).join(" "),
  group: "Editor",
  doc: "",
  kind: "integer",
  default: 8,
  project: false,
  values: {},
  ...more,
});

const entries = [
  entry("tab_width", { doc: "Width of a tab stop, in columns.", project: true, values: { user: 3 } }),
  entry("wrap", { kind: "boolean", default: true, doc: "Wrap long lines instead of truncating them.", project: true, values: { project: false } }),
  entry("theme", { kind: "choice", default: "dark", group: "Appearance", doc: "The theme." }),
  entry("tabs", { kind: "boolean", default: true, group: "Workbench", doc: "Whether each window has a strip of tabs." }),
];
const names = (found: SettingEntry[]) => found.map((e) => e.name);
const scopes: Record<string, SettingsScope> = {
  user: { label: "User", file: "/home/u/.rig/settings.toml", error: null },
  project: { label: "Project (p)", file: "/p/.rig/settings.toml", error: null },
};

test("a project's tab lists only what a project may set", () => {
  assert.deepEqual(names(inScope(entries, "user")), ["tab_width", "wrap", "theme", "tabs"]);
  assert.deepEqual(names(inScope(entries, "project")), ["tab_width", "wrap"]);
});

test("a search finds every word, in the name, the title, the group or the documentation", () => {
  assert.deepEqual(names(search(entries, "", "user")), ["tab_width", "wrap", "theme", "tabs"]);
  assert.deepEqual(names(search(entries, "tab", "user")), ["tab_width", "tabs"]);
  assert.deepEqual(names(search(entries, "TAB width", "user")), ["tab_width"]);
  assert.deepEqual(names(search(entries, "tab_width", "user")), ["tab_width"]); // as it is written in the file
  assert.deepEqual(names(search(entries, "Tab Width", "user")), ["tab_width"]); // and as it is headed
  assert.deepEqual(names(search(entries, "appearance", "user")), ["theme"]);
  assert.deepEqual(names(search(entries, "lines truncating", "user")), ["wrap"]);
  assert.deepEqual(names(search(entries, "tab nothing", "user")), []);
  assert.deepEqual(names(search(entries, "   ", "user")), ["tab_width", "wrap", "theme", "tabs"]);
});

test("@modified finds what the tab's own file sets", () => {
  assert.deepEqual(names(search(entries, "@modified", "user")), ["tab_width"]);
  assert.deepEqual(names(search(entries, "@modified", "project")), ["wrap"]);
  assert.deepEqual(names(search(entries, "@modified wrap", "user")), []);
});

test("a tab shows what its file says, or what the setting has without that", () => {
  const [tab, wrap, theme] = entries as [SettingEntry, SettingEntry, SettingEntry];
  assert.equal(shown(tab, "user"), 3);
  assert.equal(shown(tab, "project"), 3); // not set for the project: the User value is what its files have
  assert.equal(shown(wrap, "project"), false);
  assert.equal(shown(wrap, "user"), true); // the project's value is not User's
  assert.equal(shown(theme, "user"), "dark");
  // What code set is what a project's files have, over the User file.
  assert.equal(shown({ ...tab, code: 5 }, "project"), 5);
  assert.equal(shown({ ...tab, code: 5 }, "user"), 3);
});

test("what else sets a value is said", () => {
  const [tab, wrap, theme] = entries as [SettingEntry, SettingEntry, SettingEntry];
  assert.deepEqual(notes(theme, "user", scopes), []);
  assert.deepEqual(notes(tab, "project", scopes), ["Also set for User: 3."]);
  assert.deepEqual(notes(wrap, "user", scopes), ["Also set for this project, whose value comes first for its files."]);
  assert.deepEqual(notes(wrap, "user", { user: scopes["user"] as SettingsScope }), []); // no project here to say it of
  assert.deepEqual(notes({ ...tab, code: 5 }, "user", scopes), ["Set by init.py to 5, which is the value in force."]);
  assert.equal(display("plain"), "plain");
  assert.equal(display(["a", 1]), '["a",1]');
});

test("a drop-down lists its choices under their headings", () => {
  // (doc/THEMES.md 7: themes by family, each saying dark or light.)
  const themed: SettingEntry = {
    ...entry("theme", { kind: "choice", default: "dark", group: "Appearance", doc: "The theme." }),
    choices: ["solarized-dark", "dark", "solarized-light", "light"],
    choices_shown: [["solarized-dark (dark)", "Solarized"], ["dark (dark)", "Rig"], ["solarized-light (light)", "Solarized"], ["light (light)", "Rig"]],
  };
  assert.deepEqual(choiceGroups(themed, "dark"), [
    { heading: "Solarized", items: [{ value: "solarized-dark", label: "solarized-dark (dark)" }, { value: "solarized-light", label: "solarized-light (light)" }] },
    { heading: "Rig", items: [{ value: "dark", label: "dark (dark)" }, { value: "light", label: "light (light)" }] },
  ]);
  // One the file names and that is not there (yet) is still shown, under no heading.
  assert.deepEqual(choiceGroups(themed, "mine").at(-1), { heading: "", items: [{ value: "mine", label: "mine" }] });
  // Choices that say no more than their values are under no heading, as before.
  const plain: SettingEntry = { ...entry("line_numbers", { kind: "choice", default: "absolute" }), choices: ["off", "absolute"] };
  assert.deepEqual(choiceGroups(plain, "off"), [{ heading: "", items: [{ value: "off", label: "off" }, { value: "absolute", label: "absolute" }] }]);
});

test("a setting that was asked for by name is shown on a tab that has it", () => {
  // One that a project can set is found on whichever tab is chosen.
  assert.equal(scopeShowing(entries, "project", "wrap"), "project");
  assert.equal(scopeShowing(entries, "user", "wrap"), "user");
  // One that a project cannot set is not on the Project tab: it is shown under User.
  assert.equal(scopeShowing(entries, "project", "theme"), "user");
  assert.equal(scopeShowing(entries, "user", "theme"), "user");
});
