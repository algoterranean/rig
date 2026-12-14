// A picture or a PDF shown enlarged, in front of everything (doc/ACP.md
// 10.10, I6): one in a conversation, or a picture attached to a prompt, is
// drawn small in its place, and `media.enlarge` asks for it here, as large as
// the window allows, so that it can be read.
//
// It is the viewer of doc/MEDIA.md, with its sizes and its bar, in a box over
// a dimmed ground.  While it is open it has the keys; `<escape>`, `C-g`, its
// x and a click on the ground around it close it, and the keyboard is where
// it was before.

import { symbolElement } from "./icons.ts";
import { type MediaAction, type MediaInfo, MediaView } from "./media.ts";

/** What a key does while the overlay is open: closes it, changes an
 *  image's size (the keys of an image's view, doc/MEDIA.md M5), or nothing. */
export function overlayKey(key: { key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean }): "close" | MediaAction | null {
  if (key.key === "Escape") return "close";
  if (key.ctrlKey && !key.metaKey && !key.altKey && key.key.toLowerCase() === "g") return "close";
  if (key.ctrlKey || key.metaKey || key.altKey) return null;
  switch (key.key) {
    case "+":
    case "=":
      return "zoom_in";
    case "-":
      return "zoom_out";
    case "0":
      return "zoom_fit";
    case "1":
      return "zoom_actual";
    default:
      return null;
  }
}

export class MediaOverlay {
  readonly root: HTMLDivElement;
  private box: HTMLDivElement;
  private viewer: MediaView | null = null;
  /** What had the keyboard before the overlay opened: it has it again when it closes. */
  private before: Element | null = null;

  constructor() {
    this.root = document.createElement("div");
    this.root.className = "rig-media-overlay";
    this.root.hidden = true;
    this.root.setAttribute("role", "dialog");
    this.root.setAttribute("aria-modal", "true");
    this.box = document.createElement("div");
    this.box.className = "rig-media-overlay-box";
    const close = document.createElement("button");
    close.type = "button";
    close.className = "rig-media-overlay-close";
    close.title = "Close (Esc)";
    close.setAttribute("aria-label", "Close");
    close.append(symbolElement("close"));
    close.addEventListener("click", () => this.close());
    this.root.append(this.box, close);
    // A press here is the overlay's, and not the text's under it; the
    // keyboard stays where it was.  A press on the ground around the box closes it.
    this.root.addEventListener("mousedown", (event) => {
      event.stopPropagation();
      event.preventDefault();
      if (event.target === this.root) this.close();
    });
  }

  get open(): boolean {
    return !this.root.hidden;
  }

  /** Show INFO, fetched from URL (null: it cannot be reached). */
  show(info: MediaInfo, url: string | null): void {
    this.viewer?.dispose();
    this.viewer = new MediaView();
    this.box.append(this.viewer.root);
    this.root.setAttribute("aria-label", info.name);
    if (!this.open) this.before = document.activeElement;
    this.root.hidden = false;
    this.viewer.update(info, url);
  }

  close(): void {
    if (!this.open) return;
    this.root.hidden = true;
    this.viewer?.dispose();
    this.viewer = null;
    // A click in a PDF gives the keyboard to its viewer (doc/MEDIA.md M8): it comes back.
    if (this.before instanceof HTMLElement && this.before.isConnected) this.before.focus({ preventScroll: true });
    this.before = null;
  }

  /** A key was pressed.  True while the overlay is open: the key is its own. */
  key(event: KeyboardEvent): boolean {
    if (!this.open) return false;
    const does = overlayKey(event);
    if (does === "close") this.close();
    else if (does !== null) this.viewer?.act(does);
    return true;
  }
}
