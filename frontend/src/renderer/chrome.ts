// The frame around the views (FRONTEND 5.6): the prompt palette, the completion
// popup, and the message strip.  Everything shown is text set with textContent.

import { type Anchor, placeAbove, placeBeside, placePopup } from "./popupplace.ts";
import { type Switch, failing } from "./searchbox.ts";

/** The rows of a list of candidates, with one of them highlighted (none, for -1). */
function popupRows(items: [string, string][], selected: number): HTMLDivElement[] {
  return items.map(([text, annotation], index) => {
    const row = document.createElement("div");
    row.className = index === selected ? "rig-popup-item rig-selected" : "rig-popup-item";
    row.setAttribute("role", "option");
    row.setAttribute("aria-selected", index === selected ? "true" : "false");
    const name = document.createElement("span");
    name.className = "rig-popup-text";
    name.textContent = text;
    const note = document.createElement("span");
    note.className = "rig-popup-note";
    note.textContent = annotation;
    row.append(name, note);
    return row;
  });
}

export class Chrome {
  /** Where the main view goes. */
  readonly main: HTMLDivElement;
  private palette: HTMLDivElement;
  private label: HTMLSpanElement;
  private promptSlot: HTMLDivElement;
  private popup: HTMLDivElement;
  private previewSlot: HTMLDivElement;
  /** What the prompt is drawn just above, when that is on screen: the input cell of a conversation. */
  private promptAnchor: HTMLElement | null = null;
  /** The latest message and the keys typed so far.  It sits in the status bar. */
  readonly strip: HTMLDivElement;
  private messageEl: HTMLSpanElement;
  private keysEl: HTMLSpanElement;
  private toasts: HTMLDivElement;
  private popupKey = "";
  /** The list that is shown at a place in a view's text (doc/TYPING.md 4.3). */
  private anchored: HTMLDivElement;
  private anchoredKey = "";
  /** Text beside the anchored list, or in its place (doc/LSP.md 7). */
  private anchoredDoc: HTMLDivElement;
  private searchBox: HTMLDivElement;
  private searchLabel: HTMLSpanElement;
  private searchSlot: HTMLDivElement;
  private searchSwitches: HTMLDivElement;
  private switchesKey = "";
  /** Run a command of the engine's: set by the page, for a click on a switch. */
  onCommand: (command: string) => void = () => {};

  constructor() {
    const div = (className: string) => {
      const el = document.createElement("div");
      el.className = className;
      return el;
    };
    this.main = div("rig-main");
    this.palette = div("rig-palette");
    this.palette.setAttribute("role", "dialog");
    this.palette.hidden = true;
    const row = div("rig-palette-row");
    this.label = document.createElement("span");
    this.label.className = "rig-palette-label";
    this.promptSlot = div("rig-palette-input");
    row.append(this.label, this.promptSlot);
    this.popup = div("rig-popup");
    this.popup.setAttribute("role", "listbox");
    this.popup.setAttribute("aria-label", "Completions");
    this.popup.hidden = true;
    this.previewSlot = div("rig-chooser-preview");
    this.previewSlot.setAttribute("aria-label", "Preview");
    this.previewSlot.hidden = true;
    this.palette.append(row, this.popup, this.previewSlot);
    this.strip = div("rig-strip");
    this.messageEl = document.createElement("span");
    this.messageEl.className = "rig-message";
    // Messages are announced: politely, so that typing is not talked over.
    this.messageEl.setAttribute("role", "status");
    this.messageEl.setAttribute("aria-live", "polite");
    this.strip.setAttribute("aria-label", "Messages");
    this.keysEl = document.createElement("span");
    this.keysEl.className = "rig-keys";
    this.keysEl.setAttribute("aria-label", "Keys typed so far");
    this.strip.append(this.messageEl, this.keysEl);
    this.toasts = div("rig-toasts");
    // The search box: a small window over the top right corner of the main area.
    this.searchBox = div("rig-searchbox");
    this.searchBox.setAttribute("role", "search");
    this.searchBox.hidden = true;
    this.searchLabel = document.createElement("span");
    this.searchLabel.className = "rig-searchbox-label";
    this.searchSlot = div("rig-searchbox-input");
    // The switches of the search (regular expression, match case, whole word):
    // each a button that says whether it is on (doc/SEARCH.md 10.3).
    this.searchSwitches = div("rig-searchbox-switches");
    this.searchSwitches.setAttribute("role", "group");
    this.searchSwitches.setAttribute("aria-label", "Search options");
    // A press here must not take the keyboard from the pattern being typed.
    this.searchSwitches.addEventListener("mousedown", (event) => event.preventDefault());
    this.searchBox.append(this.searchLabel, this.searchSlot, this.searchSwitches);
    this.anchored = div("rig-popup rig-popup-anchored");
    this.anchored.setAttribute("role", "listbox");
    this.anchored.setAttribute("aria-label", "Completions");
    this.anchored.hidden = true;
    this.anchoredDoc = div("rig-popup-doc");
    this.anchoredDoc.setAttribute("role", "note");
    this.anchoredDoc.hidden = true;
    this.main.append(this.palette, this.searchBox, this.anchored, this.anchoredDoc, this.toasts);
    // Where these go in the window is the workbench's business.
  }

  /**
   * Show a prompt with this label around the given minibuffer view, or hide it.
   * With `preview`, another view, it is a chooser: the list on one side and
   * that view, showing the whole of the highlighted item, on the other.
   */
  setPrompt(label: string | null, view: HTMLElement | null, preview: HTMLElement | null = null, anchor: HTMLElement | null = null): void {
    const shown = label !== null && view !== null;
    this.promptAnchor = shown ? anchor : null;
    this.palette.hidden = !shown;
    this.palette.classList.toggle("rig-chooser", shown && preview !== null);
    this.previewSlot.hidden = !shown || preview === null;
    if (!shown || preview === null) this.previewSlot.replaceChildren();
    else if (this.previewSlot.firstChild !== preview) this.previewSlot.replaceChildren(preview);
    if (!shown) {
      this.promptSlot.replaceChildren();
      return;
    }
    if (this.label.textContent !== label) {
      this.label.textContent = label;
      this.palette.setAttribute("aria-label", label.replace(/[:\s]+$/, "") || "Prompt");
    }
    if (this.promptSlot.firstChild !== view) this.promptSlot.replaceChildren(view);
  }

  /**
   * Put the prompt just above its anchor, as wide as it, where the anchor is
   * on screen and there is room above it (doc/ACP.md 26.3); otherwise where
   * a prompt goes.  Called after each render, once the page is laid out.
   */
  placePrompt(): void {
    const style = this.palette.style;
    const anchor = this.promptAnchor;
    const reset = () => {
      this.palette.classList.remove("rig-palette-above");
      style.left = style.top = style.width = style.transform = style.boxSizing = "";
    };
    if (this.palette.hidden || anchor === null || !anchor.isConnected) {
      reset();
      return;
    }
    const area = this.main.getBoundingClientRect();
    const at = anchor.getBoundingClientRect();
    const box = { left: at.left - area.left, top: at.top - area.top, width: at.width, height: at.height };
    // Its height is measured at its width there, which is the anchor's,
    // border and all.
    style.boxSizing = "border-box";
    style.width = `${box.width}px`;
    const placed = placeAbove(box, this.palette.offsetHeight, { width: area.width, height: area.height });
    if (placed === null) {
      reset();
      return;
    }
    this.palette.classList.add("rig-palette-above");
    style.left = `${placed.left}px`;
    style.top = `${placed.top}px`;
    style.transform = "none";
  }

  /** Show the search box with this label around the given minibuffer view, or hide it. */
  setSearch(label: string | null, view: HTMLElement | null, switches: Switch[] = []): void {
    const shown = label !== null && view !== null;
    this.searchBox.hidden = !shown;
    if (!shown) {
      this.searchSlot.replaceChildren();
      return;
    }
    const key = JSON.stringify(switches);
    if (key !== this.switchesKey) {
      this.switchesKey = key;
      this.searchSwitches.replaceChildren(
        ...switches.map((item) => {
          const button = document.createElement("button");
          button.className = "rig-searchbox-switch";
          button.classList.toggle("rig-on", item.on);
          button.textContent = item.text;
          button.title = item.title;
          button.tabIndex = -1;
          button.dataset["name"] = item.name;
          button.setAttribute("aria-label", item.title);
          button.setAttribute("aria-pressed", String(item.on));
          button.addEventListener("click", () => this.onCommand(item.command));
          return button;
        }),
      );
    }
    if (this.searchLabel.textContent !== label) {
      this.searchLabel.textContent = label;
      this.searchLabel.title = label.trimEnd(); // in full, where the box has cut it
      this.searchBox.setAttribute("aria-label", label.replace(/[:\s]+$/, "") || "Search");
    }
    this.searchBox.classList.toggle("rig-searchbox-failing", failing(label));
    if (this.searchSlot.firstChild !== view) this.searchSlot.replaceChildren(view);
  }

  get promptShown(): boolean {
    return !this.palette.hidden;
  }

  /** The completion candidates under the prompt.  `null` hides them. */
  setPopup(items: [string, string][] | null, selected: number): void {
    const key = items === null ? "" : JSON.stringify([items, selected]);
    if (key === this.popupKey) return;
    this.popupKey = key;
    this.popup.hidden = items === null || items.length === 0;
    if (!items) {
      this.popup.replaceChildren();
      return;
    }
    this.popup.replaceChildren(...popupRows(items, selected));
    this.popup.querySelector(".rig-selected")?.scrollIntoView({ block: "nearest" });
  }

  /**
   * The candidates at a place in a view's text.  `at` is that place in client
   * coordinates: the list goes under its line, or above it when there is no
   * room under it.  `doc` is text for beside the list; with no items it is
   * shown alone, where the list would be.  Nothing to show, or no place,
   * hides both.
   */
  setAnchoredPopup(items: [string, string][] | null, selected: number, at: Anchor | null, doc = ""): void {
    const list = this.anchored;
    const note = this.anchoredDoc;
    const listed = !!items && items.length > 0;
    if (!listed && !list.hidden) {
      list.hidden = true;
      list.replaceChildren();
      this.anchoredKey = "";
    }
    if (!doc || !at) note.hidden = true;
    if (!at || (!listed && !doc)) return;
    // Measured where it is, then put in its place: the two are in the
    // coordinates of the main area, which the list is a child of.
    const area = this.main.getBoundingClientRect();
    const anchor = { left: at.left - area.left, top: at.top - area.top, bottom: at.bottom - area.top };
    if (doc) {
      if (note.textContent !== doc) note.textContent = doc;
      note.hidden = false;
    }
    if (!listed || !items) {
      const placed = placePopup(anchor, { width: note.offsetWidth, height: note.offsetHeight }, { width: area.width, height: area.height });
      note.style.left = `${placed.left}px`;
      note.style.top = `${placed.top}px`;
      return;
    }
    const key = JSON.stringify([items, selected]);
    if (key !== this.anchoredKey) {
      this.anchoredKey = key;
      list.replaceChildren(...popupRows(items, selected));
    }
    list.hidden = false;
    const placed = placePopup(anchor, { width: list.offsetWidth, height: list.offsetHeight }, { width: area.width, height: area.height });
    list.style.left = `${placed.left}px`;
    list.style.top = `${placed.top}px`;
    list.classList.toggle("rig-above", placed.above);
    if (key !== list.dataset["scrolled"]) {
      list.dataset["scrolled"] = key;
      list.querySelector(".rig-selected")?.scrollIntoView({ block: "nearest" });
    }
    if (doc) {
      const beside = placeBeside(
        { left: placed.left, top: placed.top, width: list.offsetWidth, height: list.offsetHeight },
        { width: note.offsetWidth, height: note.offsetHeight },
        { width: area.width, height: area.height },
      );
      note.style.left = `${beside.left}px`;
      note.style.top = `${beside.top}px`;
    }
  }

  /** The latest message.  Warnings and errors also appear as a toast for a while. */
  setMessage(text: string, kind: string, buttons: [string, string][] = []): void {
    this.messageEl.textContent = text;
    this.messageEl.dataset["kind"] = kind;
    if (kind === "warning" || kind === "error" || buttons.length > 0) {
      const toast = document.createElement("div");
      toast.className = `rig-toast rig-toast-${kind}`;
      // Shown as well as the message strip, which is what is read out; an
      // error is said at once.
      toast.setAttribute("role", kind === "error" ? "alert" : "note");
      const said = document.createElement("span");
      said.className = "rig-toast-text";
      said.textContent = text;
      toast.append(said);
      if (buttons.length > 0) {
        // A notice: it stays until a button is pressed or it is dismissed
        // (doc/CONSISTENCY.md stage 3).  Each button runs its command.
        toast.classList.add("rig-notice");
        const row = document.createElement("div");
        row.className = "rig-notice-buttons";
        for (const [label, command] of buttons) {
          const button = document.createElement("button");
          button.className = "rig-notice-button";
          button.textContent = label;
          button.addEventListener("click", () => {
            toast.remove();
            this.onCommand(command);
          });
          row.append(button);
        }
        const dismiss = document.createElement("button");
        dismiss.className = "rig-notice-button rig-notice-dismiss";
        dismiss.textContent = "Dismiss";
        dismiss.addEventListener("click", () => toast.remove());
        row.append(dismiss);
        toast.append(row);
        this.toasts.append(toast);
        return;
      }
      this.toasts.append(toast);
      setTimeout(() => toast.remove(), 6000);
      while (this.toasts.childElementCount > 4) this.toasts.firstElementChild?.remove();
    }
  }

  /** A pending key sequence or prefix argument. */
  setKeys(text: string): void {
    if (this.keysEl.textContent !== text) this.keysEl.textContent = text;
  }

  snapshot(): Record<string, unknown> {
    return {
      prompt: this.palette.hidden ? null : this.label.textContent,
      chooser: this.palette.classList.contains("rig-chooser")
        ? {
            preview: this.previewSlot.querySelector(".rig-lines")?.textContent ?? "",
            width: Math.round(this.palette.getBoundingClientRect().width),
            previewWidth: Math.round(this.previewSlot.getBoundingClientRect().width),
            listWidth: Math.round(this.popup.getBoundingClientRect().width),
          }
        : null,
      promptText: this.palette.hidden ? null : (this.promptSlot.querySelector(".rig-lines")?.textContent ?? ""),
      // Where the prompt's parts are, each as [left, top, width, height].
      promptBox: this.palette.hidden
        ? null
        : (() => {
            const box = (el: Element): number[] => {
              const r = el.getBoundingClientRect();
              return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
            };
            return { palette: box(this.palette), label: box(this.label), input: box(this.promptSlot) };
          })(),
      popup: this.popup.hidden ? null : [...this.popup.querySelectorAll(".rig-popup-text")].map((el) => el.textContent),
      popupSelected: this.popup.querySelector(".rig-selected .rig-popup-text")?.textContent ?? null,
      anchored: this.anchored.hidden
        ? null
        : {
            items: [...this.anchored.querySelectorAll(".rig-popup-text")].map((el) => el.textContent),
            notes: [...this.anchored.querySelectorAll(".rig-popup-note")].map((el) => el.textContent),
            selected: this.anchored.querySelector(".rig-selected .rig-popup-text")?.textContent ?? null,
            above: this.anchored.classList.contains("rig-above"),
            rect: (({ left, top, right, bottom }) => ({ left, top, right, bottom }))(this.anchored.getBoundingClientRect()),
          },
      anchoredDoc: this.anchoredDoc.hidden
        ? null
        : {
            text: this.anchoredDoc.textContent,
            rect: (({ left, top, right, bottom }) => ({ left, top, right, bottom }))(this.anchoredDoc.getBoundingClientRect()),
          },
      message: this.messageEl.textContent,
      messageKind: this.messageEl.dataset["kind"] ?? null,
      keys: this.keysEl.textContent,
      toasts: this.toasts.childElementCount,
      search: this.searchBox.hidden
        ? null
        : {
            label: this.searchLabel.textContent,
            text: this.searchSlot.querySelector(".rig-content")?.textContent ?? "",
            failing: this.searchBox.classList.contains("rig-searchbox-failing"),
            switches: [...this.searchSwitches.querySelectorAll<HTMLElement>(".rig-searchbox-switch")].map((el) => {
              const r = el.getBoundingClientRect();
              return {
                name: el.dataset["name"] ?? "",
                text: el.textContent ?? "",
                on: el.classList.contains("rig-on"),
                rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
              };
            }),
            rect: (() => {
              const r = this.searchBox.getBoundingClientRect();
              return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
            })(),
          },
    };
  }
}
