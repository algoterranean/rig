// The frame around the views (FRONTEND 5.6): the prompt palette, the completion
// popup, and the message strip.  Everything shown is text set with textContent.

export class Chrome {
  /** Where the main view goes. */
  readonly main: HTMLDivElement;
  private palette: HTMLDivElement;
  private label: HTMLSpanElement;
  private promptSlot: HTMLDivElement;
  private popup: HTMLDivElement;
  private previewSlot: HTMLDivElement;
  /** The latest message and the keys typed so far.  It sits in the status bar. */
  readonly strip: HTMLDivElement;
  private messageEl: HTMLSpanElement;
  private keysEl: HTMLSpanElement;
  private toasts: HTMLDivElement;
  private popupKey = "";
  private searchBox: HTMLDivElement;
  private searchLabel: HTMLSpanElement;
  private searchSlot: HTMLDivElement;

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
    this.searchBox.append(this.searchLabel, this.searchSlot);
    this.main.append(this.palette, this.searchBox, this.toasts);
    // Where these go in the window is the workbench's business.
  }

  /**
   * Show a prompt with this label around the given minibuffer view, or hide it.
   * With `preview`, another view, it is a chooser: the list on one side and
   * that view, showing the whole of the highlighted item, on the other.
   */
  setPrompt(label: string | null, view: HTMLElement | null, preview: HTMLElement | null = null): void {
    const shown = label !== null && view !== null;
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

  /** Show the search box with this label around the given minibuffer view, or hide it. */
  setSearch(label: string | null, view: HTMLElement | null): void {
    const shown = label !== null && view !== null;
    this.searchBox.hidden = !shown;
    if (!shown) {
      this.searchSlot.replaceChildren();
      return;
    }
    if (this.searchLabel.textContent !== label) {
      this.searchLabel.textContent = label;
      this.searchBox.setAttribute("aria-label", label.replace(/[:\s]+$/, "") || "Search");
    }
    this.searchBox.classList.toggle("rig-searchbox-failing", label.startsWith("No match"));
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
    const rows = items.map(([text, annotation], index) => {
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
    this.popup.replaceChildren(...rows);
    this.popup.querySelector(".rig-selected")?.scrollIntoView({ block: "nearest" });
  }

  /** The latest message.  Warnings and errors also appear as a toast for a while. */
  setMessage(text: string, kind: string): void {
    this.messageEl.textContent = text;
    this.messageEl.dataset["kind"] = kind;
    if (kind === "warning" || kind === "error") {
      const toast = document.createElement("div");
      toast.className = `rig-toast rig-toast-${kind}`;
      // Shown as well as the message strip, which is what is read out; an
      // error is said at once.
      toast.setAttribute("role", kind === "error" ? "alert" : "note");
      toast.textContent = text;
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
      popup: this.popup.hidden ? null : [...this.popup.querySelectorAll(".rig-popup-text")].map((el) => el.textContent),
      popupSelected: this.popup.querySelector(".rig-selected .rig-popup-text")?.textContent ?? null,
      message: this.messageEl.textContent,
      messageKind: this.messageEl.dataset["kind"] ?? null,
      keys: this.keysEl.textContent,
      toasts: this.toasts.childElementCount,
      search: this.searchBox.hidden
        ? null
        : {
            label: this.searchLabel.textContent,
            text: this.searchSlot.querySelector(".rig-content")?.textContent ?? "",
            rect: (() => {
              const r = this.searchBox.getBoundingClientRect();
              return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
            })(),
          },
    };
  }
}
