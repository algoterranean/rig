// Mouse, and files dropped on a view (FRONTEND 8.3).  Every event is hit-tested
// here and sent as a position in the text; the engine decides what it means.

import type { Rpc } from "./protocol.ts";
import type { ViewElement } from "./view.ts";

export interface MouseHost {
  /** The view an element belongs to, if it is inside one. */
  viewOf(target: Element): ViewElement | null;
  pathsOf(files: File[]): string[];
  /** A middle click: paste the selection (or clipboard) where the click was. */
  middlePaste(): void;
}

/** Milliseconds that the pointer rests on text before the engine is told (doc/LSP.md 6). */
export const HOVER_DELAY = 600;

function mods(event: MouseEvent): string {
  return (event.ctrlKey ? "C" : "") + (event.altKey ? "M" : "") + (event.shiftKey ? "S" : "") + (event.metaKey ? "s" : "");
}

export class Mouse {
  private root: HTMLElement;
  private rpc: Rpc;
  private host: MouseHost;
  private dragging: { view: ViewElement; button: number; mods: string } | null = null;
  private pendingDrag: MouseEvent | null = null;
  private lastDrag = "";
  /** The place that the pointer is at, while it is on text and no button is down. */
  private restKey = "";
  private restTimer: ReturnType<typeof setTimeout> | null = null;
  /** The view that the engine was told the pointer rests in, until it is told that it left. */
  private rested: number | null = null;
  sent = 0;
  drops = 0;
  hovers = 0;

  constructor(root: HTMLElement, rpc: Rpc, host: MouseHost) {
    this.root = root;
    this.rpc = rpc;
    this.host = host;
    root.addEventListener("mousedown", (event) => this.down(event));
    window.addEventListener("mousemove", (event) => this.move(event));
    window.addEventListener("mouseup", (event) => this.up(event));
    // The pointer leaving the window, a key and the wheel each end a rest.
    document.documentElement.addEventListener("mouseleave", () => this.unrest());
    window.addEventListener("keydown", () => this.unrest(), true);
    window.addEventListener("wheel", () => this.unrest(), { capture: true, passive: true });
    root.addEventListener("contextmenu", (event) => event.preventDefault());
    root.addEventListener("dragover", (event) => {
      // Without this the browser would navigate to a dropped file.
      event.preventDefault();
      if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
    });
    root.addEventListener("drop", (event) => this.drop(event));
  }

  private send(view: ViewElement, event: MouseEvent, action: string, button: number, clicks: number, modifiers: string): boolean {
    // A press on a row that sticky scroll has pinned is dealt with in `down`
    // and never arrives here.  A drag or a release over one belongs to a
    // drag that began in the text, and is at the text under the row: the
    // engine then shows that line, so the view scrolls as the drag goes up.
    const hit = view.hit(event.target instanceof Element ? event.target : null, event.clientX, event.clientY, true);
    if (!hit) return false;
    if (action === "drag") {
      // A drag that has not reached another position says nothing new.
      const key = `${view.model.id}:${hit.line}:${hit.offset}`;
      if (key === this.lastDrag) return true;
      this.lastDrag = key;
    }
    this.sent += 1;
    this.rpc.notify("input.mouse", button, action, clicks, modifiers, view.model.id, hit.area, hit.line, hit.offset);
    return true;
  }

  /**
   * The pointer moved with no button down.  When it has stayed at one place
   * in a view's text for a while, the engine is told (`input.hover`), and
   * told again when it leaves that place.
   */
  private rest(event: MouseEvent): void {
    const target = event.target instanceof Element ? event.target : null;
    const view = target ? this.host.viewOf(target) : null;
    const onLine = !!target?.closest(".rig-line") && !target.closest(".rig-media") && !view?.preview;
    const hit = view && onLine ? view.hit(target, event.clientX, event.clientY) : null;
    const key = view && hit && hit.area === "text" ? `${view.model.id}:${hit.line}:${hit.offset}` : "";
    if (key === this.restKey) return;
    this.unrest();
    this.restKey = key;
    if (!key || !view || !hit) return;
    const id = view.model.id;
    this.restTimer = setTimeout(() => {
      this.restTimer = null;
      this.rested = id;
      this.hovers += 1;
      this.rpc.notify("input.hover", id, hit.line, hit.offset);
    }, HOVER_DELAY);
  }

  /** The pointer is no longer resting anywhere. */
  private unrest(): void {
    this.restKey = "";
    if (this.restTimer !== null) {
      clearTimeout(this.restTimer);
      this.restTimer = null;
    }
    if (this.rested !== null) {
      this.rpc.notify("input.hover", this.rested, 0, 0);
      this.rested = null;
    }
  }

  private down(event: MouseEvent): void {
    this.unrest();
    const view = event.target instanceof Element ? this.host.viewOf(event.target) : null;
    if (!view) return; // a tab, a divider, the palette: not text
    if (event.target instanceof Element && event.target.closest(".rig-media")) {
      // A file that is looked at: the press is its player's or its buttons',
      // and is left to them.  The window it is in is the one to have the keys.
      this.sent += 1;
      this.rpc.notify("input.mouse", 1, "press", 1, "", view.model.id, "text", 1, 0);
      this.rpc.notify("input.mouse", 1, "release", 1, "", view.model.id, "text", 1, 0);
      // The button or the player that was pressed is not left with the
      // browser's focus: what is typed next is the editor's.
      window.addEventListener("mouseup", () => this.root.focus({ preventScroll: true }), { once: true });
      return;
    }
    if (view.preview && event.target instanceof Element && event.target.closest(".rig-preview")) {
      // A buffer drawn as a document (doc/PREVIEW.md).  The press is sent as
      // the place in the text that the point was made from; what a click and
      // a double click do there is the engine's to say.
      event.preventDefault();
      if (event.button !== 0) return;
      const clicks = Math.max(1, Math.min(3, event.detail));
      const place = view.preview.hit(event.target, event.clientX, event.clientY);
      if (!place) return;
      // The press is sent whatever it is on: it is what gives this window the keyboard.
      this.sent += 1;
      this.rpc.notify("input.mouse", 1, "press", clicks, mods(event), view.model.id, "preview", place.line, place.offset);
      this.rpc.notify("input.mouse", 1, "release", clicks, mods(event), view.model.id, "preview", place.line, place.offset);
      if (clicks === 1) view.preview.follow(event.target); // a link to a heading of the document goes there
      return;
    }
    event.preventDefault();
    const button = event.button + 1; // 1 left, 2 middle, 3 right
    const modifiers = mods(event);
    // The operating system's double-click interval is known here, so the count is too.
    const pressed = view.hit(event.target instanceof Element ? event.target : null, event.clientX, event.clientY);
    if (pressed?.area === "sticky") {
      // A row that sticky scroll has pinned (FRONTEND 5.7).  The engine goes
      // to its line, which moves the text under the pointer: the press and
      // the release are sent together, and no drag is started.
      if (button !== 1) return;
      this.sent += 1;
      this.rpc.notify("input.mouse", 1, "press", 1, modifiers, view.model.id, "sticky", pressed.line, 0);
      this.rpc.notify("input.mouse", 1, "release", 1, modifiers, view.model.id, "sticky", pressed.line, 0);
      return;
    }
    if (!this.send(view, event, "press", button, Math.max(1, Math.min(3, event.detail)), modifiers)) return;
    // A drag that ends where it began is a click: nothing more to say.
    this.lastDrag = pressed ? `${view.model.id}:${pressed.line}:${pressed.offset}` : "";
    this.dragging = { view, button, mods: modifiers };
    if (button === 2) this.host.middlePaste();
  }

  private move(event: MouseEvent): void {
    if (!this.dragging && event.buttons === 0) this.rest(event);
    if (!this.dragging || event.buttons === 0) return;
    // At most one drag per frame, for the latest position.
    const first = this.pendingDrag === null;
    this.pendingDrag = event;
    if (!first) return;
    requestAnimationFrame(() => {
      const latest = this.pendingDrag;
      this.pendingDrag = null;
      const dragging = this.dragging;
      if (latest && dragging) this.send(dragging.view, latest, "drag", dragging.button, 1, dragging.mods);
    });
  }

  private up(event: MouseEvent): void {
    const dragging = this.dragging;
    if (!dragging) return;
    // Where the button came up is where the drag ended.  A movement still
    // waiting for its frame would otherwise be lost, and a quick drag with it:
    // the release itself selects nothing.  (A drag to a position already
    // reported is not sent again.)
    if (this.pendingDrag !== null || event.buttons === 0) this.send(dragging.view, event, "drag", dragging.button, 1, dragging.mods);
    this.dragging = null;
    this.pendingDrag = null;
    this.send(dragging.view, event, "release", dragging.button, 1, dragging.mods);
  }

  private drop(event: DragEvent): void {
    event.preventDefault();
    const files = [...(event.dataTransfer?.files ?? [])];
    const paths = this.host.pathsOf(files);
    if (paths.length === 0) return;
    const view = event.target instanceof Element ? this.host.viewOf(event.target) : null;
    const hit = view?.hit(event.target instanceof Element ? event.target : null, event.clientX, event.clientY, true);
    if (!view || !hit) return;
    this.drops += 1;
    this.rpc.notify("input.drop", paths, view.model.id, hit.line, hit.offset);
  }
}
