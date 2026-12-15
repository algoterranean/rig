// The settings view (doc/SETTINGS.md section 5): every option, to browse,
// search and set, for everything or for the project.
//
// It is over the main area while the engine says it is open.  What it lists
// is the engine's description; a change is asked of the engine, which writes
// the settings file and sends the description again.  Nothing here decides
// what a value may be: a value the engine refuses is said under its control.

export type SettingValue = string | number | boolean | SettingValue[] | { [key: string]: SettingValue } | null;

export interface SettingEntry {
  name: string;
  title: string;
  group: string;
  doc: string;
  /** Which control suits it. */
  kind: "boolean" | "integer" | "number" | "string" | "choice" | "list" | "other";
  default: SettingValue;
  /** Whether a project's file may set it. */
  project: boolean;
  /** What each scope's file gives it, where it gives it anything. */
  values: Record<string, SettingValue>;
  choices?: SettingValue[];
  /** Beside each choice, where it has more to say than its value: [what it is called, its heading]. */
  choices_shown?: [string, string][];
  minimum?: number;
  maximum?: number;
  /** What code (init.py) set, where that is not what the User file says. */
  code?: SettingValue;
  /** A key or a password: its field hides what is typed. */
  secret?: boolean;
}

export interface SettingsScope {
  label: string;
  file: string;
  /** Why the file cannot be read, if it cannot. */
  error: string | null;
  skipped?: string[];
}

export interface SettingsDescription {
  scopes: Record<string, SettingsScope>;
  groups: string[];
  settings: SettingEntry[];
  /** A setting to search for, and a count that tells one asking from the
   * next: "search everything" opened the view to show it (doc/SEARCH.md 7). */
  find?: [name: string, asked: number];
}

export interface SettingsHost {
  set(scope: string, name: string, value: SettingValue): Promise<unknown>;
  unset(scope: string, name: string): Promise<unknown>;
  command(name: string, args?: (string | number | boolean | null)[]): void;
  /** Give the keyboard back to the text. */
  refocus(): void;
  /** Whether the engine is asking something: the keyboard is then the question's. */
  prompting(): boolean;
}

// -- what is shown, worked out apart from the page -------------------------------------------

/** The settings a scope's tab lists: a project's tab has only what a project may set. */
export function inScope(entries: SettingEntry[], scope: string): SettingEntry[] {
  return scope === "project" ? entries.filter((entry) => entry.project) : entries;
}

/** The tab on which the setting NAME can be seen: SCOPE if it is there,
 * and User if it is not (a setting that a project cannot set). */
export function scopeShowing(entries: SettingEntry[], scope: string, name: string): string {
  return inScope(entries, scope).some((entry) => entry.name === name) ? scope : "user";
}

/** The entries a search finds: every word in the name, title, group or
 * documentation; `@modified` for those the scope's file sets. */
export function search(entries: SettingEntry[], query: string, scope: string): SettingEntry[] {
  const words = query.toLowerCase().split(/\s+/).filter((word) => word.length > 0);
  const modified = words.includes("@modified");
  const rest = words.filter((word) => word !== "@modified");
  return entries.filter((entry) => {
    if (modified && !(scope in entry.values)) return false;
    const text = `${entry.name} ${entry.title} ${entry.group} ${entry.doc}`.toLowerCase();
    return rest.every((word) => text.includes(word) || text.includes(word.replaceAll("_", " ")));
  });
}

/** The value a scope's tab shows for a setting: what its file says, or what
 * the setting has without that. */
export function shown(entry: SettingEntry, scope: string): SettingValue {
  if (scope in entry.values) return entry.values[scope] as SettingValue;
  if (scope === "project") {
    if (entry.code !== undefined) return entry.code;
    if ("user" in entry.values) return entry.values["user"] as SettingValue;
  }
  return entry.default;
}

/** What to say under a setting about where else its value comes from. */
export function notes(entry: SettingEntry, scope: string, scopes: Record<string, SettingsScope>): string[] {
  const said: string[] = [];
  const other = scope === "user" ? "project" : "user";
  if (other in entry.values && other in scopes) {
    said.push(scope === "user" ? "Also set for this project, whose value comes first for its files." : `Also set for User: ${display(entry.values[other] as SettingValue)}.`);
  }
  if (entry.code !== undefined && scope === "user") {
    said.push(`Set by init.py to ${display(entry.code)}, which is the value in force.`);
  }
  return said;
}

export function display(value: SettingValue): string {
  return typeof value === "string" ? value : JSON.stringify(value);
}

/** One heading of a drop-down, with the choices under it. */
export interface ChoiceGroup {
  /** "" for choices under no heading. */
  heading: string;
  items: { value: SettingValue; label: string }[];
}

/** The choices of ENTRY as a drop-down lists them: under their headings, in
 *  the order the engine gave, each heading where its first choice was.  What
 *  the file says may not be a choice any more: it is still listed, last. */
export function choiceGroups(entry: SettingEntry, value: SettingValue): ChoiceGroup[] {
  const groups: ChoiceGroup[] = [];
  const under = (heading: string): ChoiceGroup => {
    let group = groups.find((g) => g.heading === heading);
    if (!group) groups.push((group = { heading, items: [] }));
    return group;
  };
  const choices = entry.choices ?? [];
  choices.forEach((choice, index) => {
    const [label, heading] = entry.choices_shown?.[index] ?? [display(choice), ""];
    under(heading).items.push({ value: choice, label });
  });
  if (!choices.some((choice) => choice === value)) under("").items.push({ value, label: display(value) });
  return groups;
}

// -- the view ----------------------------------------------------------------------------------

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text?: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

export class SettingsView {
  readonly root: HTMLDivElement;
  private host: SettingsHost;
  private searchField: HTMLInputElement;
  // The count of the last setting that was asked for by name, and found.
  private found = 0;
  private count: HTMLSpanElement;
  private tabs: HTMLDivElement;
  private notice: HTMLDivElement;
  private toc: HTMLElement;
  private list: HTMLDivElement;
  private description: SettingsDescription | null = null;
  private drawnKey = "";
  private scope = "user";
  /** What the engine said of a value it refused, by setting, until the setting is changed again. */
  private errors = new Map<string, string>();

  constructor(host: SettingsHost) {
    this.host = host;
    this.root = el("div", "rig-settings");
    this.root.setAttribute("role", "dialog");
    this.root.setAttribute("aria-label", "Settings");
    this.root.hidden = true;

    const head = el("div", "rig-settings-head");
    this.searchField = el("input", "rig-settings-search");
    this.searchField.type = "search";
    this.searchField.placeholder = "Search settings";
    this.searchField.setAttribute("aria-label", "Search settings");
    this.searchField.spellcheck = false;
    this.searchField.addEventListener("input", () => {
      this.draw(true);
      this.list.scrollTop = 0; // what was found, from its start
    });
    this.count = el("span", "rig-settings-count");
    this.count.setAttribute("aria-live", "polite");
    head.append(this.searchField, this.count);

    this.tabs = el("div", "rig-settings-tabs");
    this.notice = el("div", "rig-settings-notice");
    this.notice.setAttribute("role", "alert");
    this.notice.hidden = true;

    const body = el("div", "rig-settings-body");
    this.toc = el("nav", "rig-settings-toc");
    this.toc.setAttribute("aria-label", "Groups of settings");
    this.list = el("div", "rig-settings-list");
    body.append(this.toc, this.list);
    this.root.append(head, this.tabs, this.notice, body);
  }

  get open(): boolean {
    return this.description !== null;
  }

  /** The engine's description, or null when the view is closed. */
  update(description: SettingsDescription | null): void {
    const was = this.open;
    this.description = description;
    this.root.hidden = description === null;
    if (description === null) {
      if (was) {
        this.drawnKey = "";
        this.errors.clear();
        this.host.refocus();
      }
      return;
    }
    if (!(this.scope in description.scopes)) this.scope = "user";
    // A setting was asked for by name: it is searched for, once for each asking.
    const find = description.find ?? null;
    const asked = find !== null && find[1] !== this.found;
    if (find !== null) this.found = find[1];
    // A setting that this tab does not have (one that a project cannot set,
    // with the Project tab chosen) is shown where it is: under User.
    if (asked && find !== null) this.scope = scopeShowing(description.settings, this.scope, find[0]);
    this.draw(false);
    if (!was || asked) {
      this.searchField.value = asked && find !== null ? find[0] : "";
      this.draw(true);
      this.searchField.focus({ preventScroll: true });
    }
  }

  /** A key was pressed.  True if it was the view's own and is done with;
   * "native" if it is for the control that has the keyboard; false if the
   * engine is to have it. */
  key(event: KeyboardEvent): boolean | "native" {
    if (!this.open || this.host.prompting()) return false;
    if (!this.root.contains(document.activeElement)) return false;
    if (event.key === "Escape") {
      // Once clears a search; again closes.
      if (this.searchField.value !== "" && document.activeElement === this.searchField) {
        this.searchField.value = "";
        this.draw(true);
      } else this.host.command("settings.close");
      return true;
    }
    // A chord is a command's, but for the ones every text field has.
    if (event.metaKey || event.ctrlKey || event.altKey) {
      const editing = (event.metaKey || event.ctrlKey) && !event.altKey && "acvxz".includes(event.key.toLowerCase());
      return editing ? "native" : false;
    }
    return "native";
  }

  private entries(): SettingEntry[] {
    const description = this.description;
    if (description === null) return [];
    return search(inScope(description.settings, this.scope), this.searchField.value, this.scope);
  }

  private draw(force: boolean): void {
    const description = this.description;
    if (description === null) return;
    const key = JSON.stringify([description, this.scope, this.searchField.value, [...this.errors]]);
    if (!force && key === this.drawnKey) return;
    this.drawnKey = key;
    // What has the keyboard keeps it over a redraw: it is found again by what it is for.
    const active = document.activeElement instanceof HTMLElement && this.root.contains(document.activeElement) && document.activeElement !== this.searchField ? document.activeElement : null;
    const focused = active?.dataset["focus"] ?? null;
    // Text typed in a field and not yet written is kept too: this redraw may
    // be for a change made in another field a moment ago.
    const unfinished =
      active instanceof HTMLInputElement && active.type !== "checkbox" && active.value !== active.dataset["shown"] && active.value !== active.dataset["asked"]
        ? { value: active.value, start: active.type === "text" ? active.selectionStart : null, end: active.type === "text" ? active.selectionEnd : null }
        : null;

    this.drawTabs(description);
    const scope = description.scopes[this.scope] as SettingsScope;
    const problems: string[] = [];
    if (scope.error) problems.push(scope.error);
    if (scope.skipped?.length) problems.push(`Not applied from ${scope.file}: ${scope.skipped.join(", ")}`);
    this.notice.textContent = problems.join("  ");
    this.notice.hidden = problems.length === 0;

    const entries = this.entries();
    const all = inScope(description.settings, this.scope).length;
    this.count.textContent = entries.length === all ? `${all} settings` : `${entries.length} of ${all} found`;
    const groups = description.groups.filter((group) => entries.some((entry) => entry.group === group));

    this.toc.replaceChildren();
    this.list.replaceChildren();
    for (const group of groups) {
      const inGroup = entries.filter((entry) => entry.group === group);
      const heading = el("h2", "rig-settings-group", group);
      const jump = el("button", "rig-settings-toc-item");
      jump.type = "button";
      jump.append(el("span", "rig-settings-toc-name", group), el("span", "rig-settings-toc-count", String(inGroup.length)));
      jump.addEventListener("click", () => heading.scrollIntoView({ block: "start" }));
      this.toc.append(jump);
      this.list.append(heading);
      for (const entry of inGroup) this.list.append(this.row(entry, description));
    }
    if (entries.length === 0) this.list.append(el("div", "rig-settings-empty", "No settings found."));
    if (active !== null) {
      // The keyboard stays in the view, whatever became of what had it: with
      // it gone to nothing, the next key would be the text's underneath.
      const again = focused === null ? undefined : [...this.root.querySelectorAll<HTMLElement>("[data-focus]")].find((node) => node.dataset["focus"] === focused);
      (again ?? this.searchField).focus({ preventScroll: true });
      if (unfinished !== null && again instanceof HTMLInputElement && again.type === active.getAttribute("type")) {
        again.value = unfinished.value;
        if (unfinished.start !== null && unfinished.end !== null) again.setSelectionRange(unfinished.start, unfinished.end);
      }
    }
  }

  private drawTabs(description: SettingsDescription): void {
    this.tabs.replaceChildren();
    const strip = el("div", "rig-settings-tab-strip");
    strip.setAttribute("role", "tablist");
    for (const [name, scope] of Object.entries(description.scopes)) {
      const tab = el("button", "rig-settings-tab", scope.label);
      tab.type = "button";
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-selected", String(name === this.scope));
      tab.classList.toggle("rig-on", name === this.scope);
      tab.dataset["scope"] = name;
      tab.dataset["focus"] = `tab/${name}`;
      tab.title = scope.file;
      tab.addEventListener("click", () => {
        this.scope = name;
        this.errors.clear();
        this.draw(true);
        this.list.scrollTop = 0;
      });
      strip.append(tab);
    }
    const file = el("button", "rig-settings-link rig-settings-open-file", "Open settings.toml");
    file.type = "button";
    file.title = (description.scopes[this.scope] as SettingsScope).file;
    file.dataset["focus"] = "open-file";
    file.addEventListener("click", () => this.host.command("settings.open_file", [this.scope]));
    const close = el("button", "rig-settings-close", "×");
    close.type = "button";
    close.title = "Close (Escape)";
    close.setAttribute("aria-label", "Close settings");
    close.dataset["focus"] = "close";
    close.addEventListener("click", () => this.host.command("settings.close"));
    this.tabs.append(strip, file, close);
  }

  private row(entry: SettingEntry, description: SettingsDescription): HTMLDivElement {
    const scope = this.scope;
    const modified = scope in entry.values;
    const row = el("div", "rig-setting");
    row.dataset["name"] = entry.name;
    row.classList.toggle("rig-modified", modified);

    const title = el("div", "rig-setting-title");
    title.append(el("span", "rig-setting-group", `${entry.group}: `), el("span", "rig-setting-name", entry.title));
    title.id = `rig-setting-${entry.name}`;
    if (modified) {
      const reset = el("button", "rig-setting-reset", "Reset");
      reset.type = "button";
      reset.title = `Remove ${entry.name} from ${(description.scopes[scope] as SettingsScope).file}`;
      reset.setAttribute("aria-label", `Reset ${entry.title}`);
      reset.dataset["focus"] = `${entry.name}/reset`;
      reset.addEventListener("click", () => this.ask(entry, this.host.unset(scope, entry.name)));
      title.append(reset);
    }
    row.append(title);

    const value = shown(entry, scope);
    const commit = (next: SettingValue) => this.ask(entry, this.host.set(scope, entry.name, next));
    if (entry.kind === "boolean") {
      const label = el("label", "rig-setting-check");
      const box = el("input", "rig-setting-box");
      box.type = "checkbox";
      box.checked = value === true;
      box.dataset["focus"] = entry.name;
      box.setAttribute("aria-labelledby", title.id);
      box.addEventListener("change", () => commit(box.checked));
      label.append(box, el("span", "rig-setting-doc", entry.doc));
      row.append(label);
    } else {
      row.append(el("div", "rig-setting-doc", entry.doc));
      row.append(this.control(entry, value, commit, title.id));
    }
    for (const note of notes(entry, scope, description.scopes)) row.append(el("div", "rig-setting-note", note));
    const error = this.errors.get(entry.name);
    if (error !== undefined) {
      const said = el("div", "rig-setting-error", error);
      said.setAttribute("role", "alert");
      row.append(said);
    }
    return row;
  }

  private control(entry: SettingEntry, value: SettingValue, commit: (next: SettingValue) => void, labelledBy: string): HTMLElement {
    if (entry.kind === "choice") {
      const select = el("select", "rig-setting-select");
      select.dataset["focus"] = entry.name;
      select.setAttribute("aria-labelledby", labelledBy);
      for (const group of choiceGroups(entry, value)) {
        // (Themes are listed by family: doc/THEMES.md 7.)
        const parent = group.heading ? el("optgroup", "") : select;
        if (parent instanceof HTMLOptGroupElement) {
          parent.label = group.heading;
          select.append(parent);
        }
        for (const item of group.items) {
          const option = el("option", "", item.label);
          option.value = JSON.stringify(item.value);
          option.selected = item.value === value;
          parent.append(option);
        }
      }
      select.addEventListener("change", () => commit(JSON.parse(select.value) as SettingValue));
      return select;
    }
    if (entry.kind === "integer" || entry.kind === "number") {
      const field = el("input", "rig-setting-number");
      field.type = "number";
      field.step = entry.kind === "integer" ? "1" : "any";
      if (entry.minimum !== undefined) field.min = String(entry.minimum);
      if (entry.maximum !== undefined) field.max = String(entry.maximum);
      field.value = String(value);
      field.dataset["shown"] = field.value;
      field.dataset["focus"] = entry.name;
      field.setAttribute("aria-labelledby", labelledBy);
      let asked = value;
      const apply = () => {
        const next = Number(field.value);
        if (field.value.trim() === "" || !Number.isFinite(next)) {
          field.value = String(value); // nothing a number: as it was
          return;
        }
        if (next === asked) return;
        asked = next;
        field.dataset["asked"] = field.value;
        commit(next);
      };
      // When the field is left, and at Enter, which need not leave it.
      field.addEventListener("change", apply);
      field.addEventListener("keydown", (event) => {
        if (event.key === "Enter") apply();
      });
      return field;
    }
    if (entry.kind === "string") {
      const field = el("input", "rig-setting-text");
      // A key or a password is not shown as it is typed (doc/SETTINGS.md S13).
      field.type = entry.secret === true ? "password" : "text";
      if (entry.secret === true) field.autocomplete = "off";
      field.spellcheck = false;
      field.value = typeof value === "string" ? value : display(value);
      field.dataset["shown"] = field.value;
      field.dataset["focus"] = entry.name;
      field.setAttribute("aria-labelledby", labelledBy);
      let asked = value;
      const apply = () => {
        if (field.value === asked) return;
        asked = field.value;
        field.dataset["asked"] = field.value;
        commit(field.value);
      };
      field.addEventListener("change", apply);
      field.addEventListener("keydown", (event) => {
        if (event.key === "Enter") apply();
      });
      return field;
    }
    if (entry.kind === "list") {
      const items = Array.isArray(value) ? value.map((item) => display(item)) : [];
      const box = el("div", "rig-setting-list");
      box.setAttribute("role", "group");
      box.setAttribute("aria-labelledby", labelledBy);
      items.forEach((item, index) => {
        const line = el("div", "rig-setting-item");
        const remove = el("button", "rig-setting-remove", "×");
        remove.type = "button";
        remove.title = "Remove";
        remove.setAttribute("aria-label", `Remove ${item}`);
        remove.dataset["focus"] = `${entry.name}/remove/${index}`;
        remove.addEventListener("click", () => commit(items.filter((_, at) => at !== index)));
        line.append(el("span", "rig-setting-item-text", item), remove);
        box.append(line);
      });
      const adder = el("div", "rig-setting-add");
      const field = el("input", "rig-setting-text");
      // A key or a password is not shown as it is typed (doc/SETTINGS.md S13).
      field.type = entry.secret === true ? "password" : "text";
      if (entry.secret === true) field.autocomplete = "off";
      field.spellcheck = false;
      field.placeholder = "Add an item";
      field.setAttribute("aria-label", `Add to ${entry.title}`);
      field.dataset["focus"] = `${entry.name}/add`;
      field.dataset["shown"] = "";
      const add = el("button", "rig-setting-add-button", "Add");
      add.type = "button";
      const push = () => {
        const text = field.value.trim();
        field.dataset["asked"] = field.value;
        if (text !== "") commit([...items, text]);
      };
      add.addEventListener("click", push);
      field.addEventListener("keydown", (event) => {
        if (event.key === "Enter") push();
      });
      adder.append(field, add);
      box.append(adder);
      return box;
    }
    const link = el("button", "rig-settings-link rig-setting-edit", "Edit in settings.toml");
    link.type = "button";
    link.dataset["focus"] = entry.name;
    link.addEventListener("click", () => this.host.command("settings.open_file", [this.scope]));
    const box = el("div", "rig-setting-other");
    box.append(el("code", "rig-setting-value", display(value)), link);
    return box;
  }

  /** Ask the engine for a change.  If it will not, say why under the
   * setting and show again what is in force. */
  private ask(entry: SettingEntry, asked: Promise<unknown>): void {
    this.errors.delete(entry.name);
    asked.then(
      () => this.draw(false),
      (error: unknown) => {
        this.errors.set(entry.name, error instanceof Error ? error.message : String(error));
        this.draw(true);
      },
    );
  }
}
