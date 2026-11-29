// The viewer of a file that is looked at, not edited (doc/MEDIA.md): an
// image, a PDF, a sound or a film, drawn over a view's text.
//
// The engine says what the file is and where it may be fetched from; the
// browser shows it with its own image, player and PDF viewer.  How large an
// image is drawn is this viewer's to know, and the engine's keys for that
// arrive as actions.

export interface MediaInfo {
  kind: "image" | "pdf" | "audio" | "video";
  resource: number;
  mime: string;
  name: string;
  size: number | null;
  /** Changes when the file is written again: it is then fetched again. */
  version: string;
}

export type MediaAction = "zoom_in" | "zoom_out" | "zoom_fit" | "zoom_actual" | "play_pause";

const KIND_NAMES: Record<string, string> = { image: "Image", pdf: "PDF", audio: "Audio", video: "Video" };
const ZOOM_STEP = 1.25;
const ZOOM_MIN = 0.05;
const ZOOM_MAX = 32;

/** 1536 as "1.5 KiB". */
export function readableSize(size: number | null): string {
  if (size === null) return "";
  if (size < 1024) return `${size} bytes`;
  let amount = size / 1024;
  for (const unit of ["KiB", "MiB"]) {
    if (amount < 1024) return `${amount.toFixed(1)} ${unit}`;
    amount /= 1024;
  }
  return `${amount.toFixed(1)} GiB`;
}

/** 75.4 seconds as "1:15"; an hour and more as "1:02:03". */
export function readableDuration(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const whole = Math.round(seconds);
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const rest = String(whole % 60).padStart(2, "0");
  return hours > 0 ? `${hours}:${String(minutes).padStart(2, "0")}:${rest}` : `${minutes}:${rest}`;
}

/** The scale at which an image of this size fits a space, and is no larger than it is. */
export function fitScale(width: number, height: number, spaceWidth: number, spaceHeight: number): number {
  if (width <= 0 || height <= 0 || spaceWidth <= 0 || spaceHeight <= 0) return 1;
  return Math.min(1, spaceWidth / width, spaceHeight / height);
}

/** The scale after one step larger or smaller, kept within what is sensible. */
export function stepScale(scale: number, larger: boolean): number {
  const next = larger ? scale * ZOOM_STEP : scale / ZOOM_STEP;
  // Past its own size on the way by, it stops there: 100% is always a step.
  if ((scale < 1 && next > 1) || (scale > 1 && next < 1)) return 1;
  return Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, next));
}

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, text?: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

export class MediaView {
  readonly root: HTMLDivElement;
  private stage: HTMLDivElement;
  private bar: HTMLDivElement;
  private facts: HTMLSpanElement;
  private tools: HTMLDivElement;
  private zoomLabel: HTMLSpanElement | null = null;
  private info: MediaInfo | null = null;
  private url: string | null = null;
  private shown: HTMLImageElement | HTMLAudioElement | HTMLVideoElement | HTMLIFrameElement | null = null;
  /** An image's scale: fitted to the window, or a number the user chose. */
  private zoom: "fit" | number = "fit";
  private problem: string | null = null;
  private observer: ResizeObserver | null = null;

  constructor() {
    this.root = el("div", "rig-media");
    this.stage = el("div", "rig-media-stage");
    this.bar = el("div", "rig-media-bar");
    this.facts = el("span", "rig-media-facts");
    this.tools = el("div", "rig-media-tools");
    this.bar.append(this.facts, this.tools);
    this.root.append(this.stage, this.bar);
    // The wheel with Ctrl or Cmd makes an image larger and smaller, as it does everywhere.
    this.stage.addEventListener(
      "wheel",
      (event) => {
        if (this.info?.kind !== "image" || !(event.ctrlKey || event.metaKey)) return;
        event.preventDefault();
        this.act(event.deltaY < 0 ? "zoom_in" : "zoom_out");
      },
      { passive: false },
    );
    if (typeof ResizeObserver !== "undefined") {
      this.observer = new ResizeObserver(() => this.layout());
      this.observer.observe(this.stage);
    }
  }

  /** What the engine says this view shows, and where it is fetched from (null: nowhere yet). */
  update(info: MediaInfo, url: string | null): void {
    const same = this.info !== null && this.info.kind === info.kind && this.url === url;
    this.info = info;
    if (same) {
      this.describe();
      return;
    }
    this.url = url;
    this.problem = null;
    this.zoom = "fit";
    this.build(info, url);
    this.describe();
  }

  /** The viewer is no longer wanted: let go of what it was playing. */
  dispose(): void {
    this.observer?.disconnect();
    this.release();
    this.root.remove();
  }

  /** Let go of what is shown: a player stops, and stops fetching. */
  private release(): void {
    const shown = this.shown;
    this.shown = null;
    if (shown instanceof HTMLMediaElement) {
      shown.pause();
      shown.removeAttribute("src");
      shown.load();
    } else if (shown instanceof HTMLImageElement || shown instanceof HTMLIFrameElement) shown.removeAttribute("src");
  }

  act(action: MediaAction): void {
    const shown = this.shown;
    if (action === "play_pause") {
      if (!(shown instanceof HTMLMediaElement)) return;
      if (shown.paused) void shown.play().catch(() => {});
      else shown.pause();
      return;
    }
    if (!(shown instanceof HTMLImageElement)) return;
    if (action === "zoom_fit") this.zoom = "fit";
    else if (action === "zoom_actual") this.zoom = 1;
    else this.zoom = stepScale(this.scale(), action === "zoom_in");
    this.layout();
  }

  /** The scale an image is drawn at now. */
  scale(): number {
    const shown = this.shown;
    if (!(shown instanceof HTMLImageElement)) return 1;
    if (this.zoom !== "fit") return this.zoom;
    const [width, height] = this.natural(shown);
    // (A little is left around it, so that its edge is seen to be its edge.)
    return fitScale(width, height, this.stage.clientWidth - 24, this.stage.clientHeight - 24);
  }

  private natural(image: HTMLImageElement): [number, number] {
    // A drawing that names no size of its own is given the size browsers give one.
    return image.naturalWidth > 0 && image.naturalHeight > 0 ? [image.naturalWidth, image.naturalHeight] : [300, 150];
  }

  private build(info: MediaInfo, url: string | null): void {
    this.release();
    this.stage.replaceChildren();
    this.tools.replaceChildren();
    this.zoomLabel = null;
    this.root.dataset["kind"] = info.kind;
    this.root.setAttribute("role", "group");
    this.root.setAttribute("aria-label", `${KIND_NAMES[info.kind] ?? info.kind}: ${info.name}`);
    if (url === null) {
      this.fail("This file cannot be reached from here.");
      return;
    }
    const failed = (why?: string) => {
      this.fail(`This file cannot be shown${why ? `: ${why}` : "."}`);
    };
    if (info.kind === "image") {
      const image = el("img", "rig-media-image");
      image.alt = info.name;
      image.draggable = false;
      // (Only while it is the one shown: one replaced meanwhile says nothing of what replaced it.)
      image.addEventListener("load", () => {
        if (this.shown !== image) return;
        this.layout();
        this.describe();
      });
      image.addEventListener("error", () => {
        if (this.shown === image) failed("it is not an image the browser can read.");
      });
      image.src = url;
      this.shown = image;
      this.stage.append(image);
      this.zoomTools();
    } else if (info.kind === "audio" || info.kind === "video") {
      const player = el(info.kind, info.kind === "audio" ? "rig-media-audio" : "rig-media-video");
      player.controls = true;
      player.preload = "metadata";
      player.setAttribute("aria-label", info.name);
      player.addEventListener("loadedmetadata", () => {
        if (this.shown === player) this.describe();
      });
      player.addEventListener("error", () => {
        if (this.shown === player) failed(player.error?.message || "the browser cannot play what is in it.");
      });
      player.src = url;
      this.shown = player;
      if (info.kind === "audio") {
        const card = el("div", "rig-media-card");
        card.append(el("div", "rig-media-card-name", info.name), player);
        this.stage.append(card);
      } else this.stage.append(player);
    } else {
      // The browser's own viewer, in a frame the page's policy lets come from nowhere else.
      const frame = el("iframe", "rig-media-pdf");
      frame.title = info.name;
      frame.src = url;
      this.shown = frame;
      this.stage.append(frame);
    }
  }

  private zoomTools(): void {
    const button = (label: string, title: string, action: MediaAction) => {
      const made = el("button", "rig-media-tool", label);
      made.type = "button";
      made.title = title;
      made.setAttribute("aria-label", title);
      made.dataset["action"] = action;
      made.addEventListener("click", () => this.act(action));
      return made;
    };
    this.zoomLabel = el("span", "rig-media-zoom");
    this.zoomLabel.setAttribute("aria-live", "polite");
    this.tools.append(
      button("−", "Smaller (-)", "zoom_out"),
      this.zoomLabel,
      button("+", "Larger (+)", "zoom_in"),
      button("Fit", "Fit the window (0)", "zoom_fit"),
      button("1:1", "Its own size (1)", "zoom_actual"),
    );
  }

  private fail(message: string): void {
    this.problem = message;
    this.release();
    this.tools.replaceChildren();
    this.zoomLabel = null;
    const said = el("div", "rig-media-problem", message);
    said.setAttribute("role", "alert");
    this.stage.replaceChildren(said);
    this.describe();
  }

  /** Draw an image at the scale it is to have. */
  private layout(): void {
    const shown = this.shown;
    if (!(shown instanceof HTMLImageElement) || !shown.complete || this.problem !== null) return;
    const [width, height] = this.natural(shown);
    if (this.zoom === "fit") {
      // Fitted to the space there is with no scroll bars in it: those of the
      // size it was drawn at before are not to be measured around.
      shown.style.width = "1px";
      shown.style.height = "1px";
    }
    const scale = this.scale();
    shown.style.width = `${Math.max(1, Math.round(width * scale))}px`;
    shown.style.height = `${Math.max(1, Math.round(height * scale))}px`;
    // Drawn larger than it is, each of its dots is a square: nothing is made up between them.
    shown.classList.toggle("rig-media-enlarged", scale > 1);
    this.root.dataset["zoom"] = this.zoom === "fit" ? "fit" : String(scale);
    if (this.zoomLabel) this.zoomLabel.textContent = `${Math.round(scale * 100)}%`;
  }

  /** The line along the bottom: what the file is. */
  private describe(): void {
    const info = this.info;
    if (info === null) return;
    const said = [info.name];
    const shown = this.shown;
    if (shown instanceof HTMLImageElement && shown.naturalWidth > 0) said.push(`${shown.naturalWidth} × ${shown.naturalHeight}`);
    if (shown instanceof HTMLVideoElement && shown.videoWidth > 0) said.push(`${shown.videoWidth} × ${shown.videoHeight}`);
    if (shown instanceof HTMLMediaElement) {
      const length = readableDuration(shown.duration);
      if (length) said.push(length);
    }
    const size = readableSize(info.size);
    if (size) said.push(size);
    said.push(KIND_NAMES[info.kind] ?? info.kind);
    const text = said.join("  ·  ");
    if (this.facts.textContent !== text) this.facts.textContent = text;
  }
}
