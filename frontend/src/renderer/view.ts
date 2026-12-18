// One view in the DOM (FRONTEND 5.1, 5.4): only the lines near the viewport
// exist as elements; the rest is a spacer of estimated height.

import { type BelowAction, type BelowBlock, belowOf, hasBelow, lineButtonOf } from "./below.ts";
import { commandOf, fieldOf, type InfoItem, type Preview } from "./field.ts";
import { isHidden, nearestShown, shownBetween, stepShown } from "./folds.ts";
import { Geometry } from "./geometry.ts";
import { GLIDE_MS, type Point, glides, moved } from "./glide.ts";
import { gridPadding, gridSize, gridTop, wheelTurns } from "./grid.ts";
import { HeightIndex } from "./heights.ts";
import { iconElement, iconFor, SYMBOLS, symbolElement } from "./icons.ts";
import type { FrameModel, Line, Run, ViewModel } from "./model.ts";
import { cpLength } from "./positions.ts";
import { MediaView } from "./media.ts";
import { PreviewView } from "./previewview.ts";
import { type PinnedRow, type Places, pinnedHeight, pinnedRows, rowLimit, topBelowPinned } from "./sticky.ts";
import { mathElement, type Table, tableElement } from "./typeset.ts";

/**
 * What a view reports of where it is: its first and last lines in view, the
 * lines of a page, and whether the last line of its text is in view.  The
 * last says so of the text that the view has now, and is how the engine
 * knows that a view follows the end of a conversation that grows faster
 * than it is drawn (doc/ACP.md 26.2).
 */
export type Viewport = [first: number, last: number, pageLines: number, atEnd: boolean];

/** What a view needs from the page around it. */
export interface ViewHost {
  /** The URL an image resource is loaded from, or null if it is not defined. */
  resourceUrl(id: number): string | null;
  /** Where a file that is looked at is fetched from, at this version of it; null if it is not defined. */
  mediaUrl(id: number, version: string): string | null;
  /** The element of a minibuffer embedded in the text, created if need be.
   *  `lines` is the fewest and the most lines of a multi-line one, and null for one of a single line. */
  inlineRoot(view: number, lines: [number, number] | null): HTMLElement | null;
  /** Something drawn has changed size by itself (an image arrived): lay out again. */
  resized(): void;
  /** The lines of the text that a view's preview now shows (doc/PREVIEW.md). */
  previewSeen(view: number, first: number, last: number): void;
  /** The columns and rows that a view that is a grid has room for (doc/TERMINAL.md 6). */
  gridSized(view: number, cols: number, rows: number): void;
  /** The wheel was turned over a view whose wheel is its program's: up (4) or down (5), at a place in the text. */
  wheel(view: number, button: number, line: number, offset: number): void;
  /** Run a command of the engine, as a click on a choice in a field's row of information does. */
  command(name: string, args: string[]): void;
}

/** What is under a point in a view: where in the text, or which part of the view. */
export interface Hit {
  area: string; // "text", "gutter:<column>", "modeline" or "sticky"
  line: number;
  offset: number;
}

const MAX_IMAGE = 4096; // pixels, either way

/**
 * An inline object standing for buffer text: an image, or an embedded minibuffer (ENGINE 4.3).
 * A minibuffer that is docked is drawn under the text, so its line has an empty
 * span in its place, and the field is made only where `docked` says it is drawn.
 */
function objectSpan(run: Run, host: ViewHost | null, docked = false): HTMLSpanElement {
  const span = document.createElement("span");
  const object = run[1] as unknown as Record<string, unknown>;
  span.className = "rig-object";
  if (run[0] !== null) {
    span.dataset["o"] = String(run[0]);
    span.dataset["n"] = String(object["covers"] ?? 0);
  }
  const image = object["image"];
  const minibuffer = object["minibuffer"];
  if (typeof image === "number") {
    const url = host?.resourceUrl(image) ?? null;
    const alt = typeof object["alt"] === "string" ? object["alt"] : "";
    if (url) {
      const img = document.createElement("img");
      img.className = "rig-image";
      // A picture attached to a prompt is drawn small (doc/ACP.md AT16).
      if (object["miniature"] === true) img.classList.add("rig-image-miniature");
      img.alt = alt;
      img.draggable = false;
      const size = (value: unknown) => (typeof value === "number" && value > 0 ? Math.min(MAX_IMAGE, value) : null);
      const width = size(object["width"]);
      const height = size(object["height"]);
      if (width !== null) img.width = width;
      if (height !== null) img.height = height;
      img.dataset["resource"] = String(image);
      // An image arrives after its line was measured, and may be taller than
      // the line was.  Heights, the scroll range and the cursors are stale until
      // the view is laid out again.
      img.addEventListener("load", () => host?.resized());
      img.addEventListener("error", () => host?.resized());
      img.src = url;
      span.append(img);
    } else {
      span.textContent = alt ? `[${alt}]` : "\u25af";
    }
  } else if (typeof minibuffer === "number" && object["dock"] !== undefined && !docked) {
    // Its place in the line is empty: the field is drawn under the text.
    span.classList.add("rig-docked-place");
  } else if (typeof minibuffer === "number") {
    span.classList.add("rig-inline-minibuffer");
    span.dataset["minibuffer"] = String(minibuffer);
    // A multi-line one says how many lines it may have, and is as wide as its
    // line unless it says how many columns it takes: it is then in the middle.
    const { lines, columns, info, below, above } = fieldOf(object);
    if (lines) span.classList.add("rig-inline-multiline");
    if (columns !== null) {
      span.classList.add("rig-inline-centred");
      span.style.setProperty("--rig-field-columns", String(columns));
    }
    const root = host?.inlineRoot(minibuffer, lines) ?? null;
    if (root) span.append(root);
    else span.textContent = "\u25af";
    if (root && info) {
      // The row of information, inside the field's border and under what is typed.
      const row = document.createElement("div");
      row.className = "rig-inline-info";
      for (const items of info) {
        const part = document.createElement("span");
        part.className = "rig-inline-info-side";
        for (const item of items) part.append(infoPiece(item, host));
        row.append(part);
      }
      span.append(row);
    }
    if (root && above.length > 0) {
      // Over the field's border, at its left: a preview of each file that is
      // attached, with an x that takes it out (doc/ACP.md 31.5).
      const over = document.createElement("div");
      over.className = "rig-inline-above";
      over.setAttribute("role", "list");
      over.setAttribute("aria-label", "Attached files");
      // A press here is not a press in the text, which would move the cursor.
      over.addEventListener("mousedown", (event) => {
        event.stopPropagation();
        event.preventDefault(); // the keyboard stays where it was
      });
      for (const preview of above) over.append(previewTile(preview, host));
      span.classList.add("rig-inline-has-above");
      span.append(over);
    }
    if (root && below.length > 0) {
      // Under the field's border, at its right, such as the ring of a plan's limits.
      const under = document.createElement("div");
      under.className = "rig-inline-below";
      for (const item of below) under.append(infoPiece(item, host));
      span.classList.add("rig-inline-has-below");
      span.append(under);
    }
  } else if (typeof object["pdf"] === "number") {
    // A PDF, in the browser's own viewer (doc/ACP.md 10.10, doc/MEDIA.md M8).
    const name = typeof object["name"] === "string" ? object["name"] : "PDF";
    const url = host?.mediaUrl(object["pdf"], "0") ?? null;
    if (url) {
      span.classList.add("rig-inline-pdf");
      const frame = document.createElement("iframe");
      frame.className = "rig-inline-pdf-frame";
      frame.title = name;
      frame.src = url;
      span.append(frame);
      // A click inside is the viewer's: a button over its corner shows it
      // enlarged, as RET on its line does (doc/ACP.md 10.10, I6).
      const show = commandOf(object["show"]);
      if (show) span.append(enlargeButton(name, show, host));
    } else {
      span.textContent = `[${name}]`;
    }
  } else if (typeof object["math"] === "string") {
    // Maths in TeX, typeset (doc/ACP.md M13): in a line, or a block of its own.
    span.classList.add("rig-typeset");
    span.append(mathElement(object["math"], object["block"] === true));
  } else if (isTable(object["table"])) {
    // A table, typeset (doc/ACP.md M12), in the place of its first line.
    span.classList.add("rig-typeset", "rig-typeset-table");
    span.append(tableElement(object["table"], host));
  } else {
    span.textContent = "\u25af";
  }
  return span;
}

function isTable(value: unknown): value is Table {
  const table = value as Table | null;
  return typeof table === "object" && table !== null && Array.isArray(table.rows) && Array.isArray(table.align);
}

/**
 * A run of a block below a line that a click runs a command on, such as the
 * button that copies a turn's answer, or the button at the right of a line.  It is drawn as its icon, if it has one
 * that is known, and as its text otherwise.  The press is its own: it is
 * not a press in the text, which would move the cursor.
 */
function belowButton(content: string, face: number, does: BelowAction, host: ViewHost | null): HTMLButtonElement {
  const button = document.createElement("button");
  button.type = "button";
  button.className = face !== 0 ? `rig-below-button f${face}` : "rig-below-button";
  button.title = does.title || content;
  button.setAttribute("aria-label", does.title || content);
  // Drawn as a symbol of the chrome's set, where it names one (doc/CONSISTENCY.md stage 5).
  if (SYMBOLS[does.icon]) {
    button.append(symbolElement(does.icon, "rig-below-icon"));
  } else {
    button.textContent = content; // text, never markup
  }
  button.addEventListener("mousedown", (event) => {
    event.stopPropagation();
    event.preventDefault(); // the keyboard stays where it was
  });
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    host?.command(does.command[0] as string, does.command.slice(1));
  });
  return button;
}

/** The button over a PDF's corner that shows it enlarged.  The press is
 *  its own, and the keyboard stays where it was. */
function enlargeButton(name: string, show: [string, ...string[]], host: ViewHost | null): HTMLButtonElement {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "rig-inline-enlarge";
  button.title = `Enlarge ${name} (RET)`;
  button.setAttribute("aria-label", `Enlarge ${name}`);
  button.append(symbolElement("enlarge"));
  button.addEventListener("mousedown", (event) => {
    event.stopPropagation();
    event.preventDefault();
  });
  button.addEventListener("click", (event) => {
    event.stopPropagation();
    host?.command(show[0], show.slice(1));
  });
  return button;
}

/** The preview of a file that is attached: the picture, where it is one, and
 *  otherwise the file's icon and name; and the x that takes it out. */
function previewTile(preview: Preview, host: ViewHost | null): HTMLDivElement {
  const tile = document.createElement("div");
  tile.className = "rig-attachment";
  tile.setAttribute("role", "listitem");
  tile.title = preview.title;
  const url = preview.image !== null ? (host?.resourceUrl(preview.image) ?? null) : null;
  if (url) {
    tile.classList.add("rig-attachment-picture");
    const img = document.createElement("img");
    img.className = "rig-attachment-image";
    img.alt = preview.name;
    img.draggable = false;
    img.src = url;
    tile.append(img);
    // A click on the picture shows it enlarged (doc/ACP.md 10.10, I6).
    const show = preview.show;
    if (show) {
      tile.classList.add("rig-attachment-enlarges");
      img.addEventListener("click", (event) => {
        event.stopPropagation();
        host?.command(show[0], show.slice(1));
      });
    }
  } else {
    tile.append(iconElement(iconFor(preview.name, false)));
    const name = document.createElement("span");
    name.className = "rig-attachment-name";
    name.textContent = preview.name; // text, never markup
    tile.append(name);
  }
  const command = preview.command;
  if (command) {
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "rig-attachment-remove";
    remove.title = `Remove ${preview.name}`;
    remove.setAttribute("aria-label", `Remove ${preview.name}`);
    remove.append(symbolElement("close"));
    remove.addEventListener("click", (event) => {
      event.stopPropagation();
      host?.command(command[0], command.slice(1));
    });
    tile.append(remove);
  }
  return tile;
}

/** One item of a field's row of information: a text, or a meter, either of which a click may run a command on. */
function infoPiece(item: InfoItem, host: ViewHost | null): HTMLSpanElement {
  const piece = document.createElement("span");
  piece.textContent = item.text; // text, never markup
  if (item.title !== null) piece.title = item.title;
  const command = item.command;
  if (item.symbol !== null && item.meter === null) {
    // An icon in place of the text, such as the button that attaches files
    // (doc/ACP.md AT1).  Its title is its name for a screen reader.
    piece.className = "rig-inline-info-symbol";
    piece.prepend(symbolElement(item.symbol));
    if (item.title !== null) piece.setAttribute("aria-label", item.title);
    if (command) {
      piece.classList.add("rig-inline-info-button");
      piece.setAttribute("role", "button");
    }
  } else if (item.meter !== null) {
    piece.className = "rig-inline-info-meter";
    // The ring, then its percentage beside it (doc/CONSISTENCY.md stage 4).
    piece.prepend(meterRing(item.meter, item.tone));
    // A meter that a click opens a menu of, such as the plan's limits: no mark, but a hand.
    if (command) piece.classList.add("rig-inline-info-button");
  } else if (command) {
    // A choice, such as the model of a conversation: a click shows a menu of them.
    piece.className = "rig-inline-info-choice";
  }
  if (command) piece.addEventListener("click", () => host?.command(command[0], command.slice(1)));
  return piece;
}

/** A ring whose arc is SHARE of it, from the top and clockwise: a meter that fills.
 *  TONE gives it another colour: grey when nothing is known, or a warning or an error. */
function meterRing(share: number, tone: InfoItem["tone"] = null): SVGSVGElement {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  svg.setAttribute("class", "rig-meter-ring");
  svg.setAttribute("role", "meter");
  svg.setAttribute("aria-valuemin", "0");
  svg.setAttribute("aria-valuemax", "100");
  svg.setAttribute("aria-valuenow", String(Math.round(share * 100)));
  const circle = (cls: string) => {
    const c = document.createElementNS(ns, "circle");
    c.setAttribute("cx", "8");
    c.setAttribute("cy", "8");
    c.setAttribute("r", "6");
    c.setAttribute("class", cls);
    // A length of 100 along the circle, so that the dash is the share in percent.
    c.setAttribute("pathLength", "100");
    return c;
  };
  const fill = circle("rig-meter-fill");
  fill.setAttribute("stroke-dasharray", `${(share * 100).toFixed(2)} 100`);
  fill.classList.toggle("rig-meter-high", tone === "warning" || (tone === null && share >= 0.8));
  fill.classList.toggle("rig-meter-full", tone === "error");
  svg.classList.toggle("rig-meter-unknown", tone === "unknown");
  // A round end would draw a dot for nothing at all.
  if (share < 0.005) fill.setAttribute("visibility", "hidden");
  svg.append(circle("rig-meter-track"), fill);
  return svg;
}

function runSpan(run: Run, host: ViewHost | null = null): HTMLSpanElement {
  if (typeof run[1] !== "string") return objectSpan(run, host);
  const span = document.createElement("span");
  if (run[2] !== 0) span.className = `f${run[2]}`;
  if (run[0] !== null) {
    // Where this run's text is in the buffer line, in code points (FRONTEND 6).
    span.dataset["o"] = String(run[0]);
    span.dataset["n"] = String(cpLength(run[1]));
  }
  span.textContent = run[1]; // text, never markup
  return span;
}

/** The `corners` of a row (ENGINE 4.3), as a radius. */
const CORNERS: Record<string, string> = { top: "8px 8px 0 0", bottom: "0 0 8px 8px", all: "8px" };

export class ViewElement {
  readonly root: HTMLDivElement;
  readonly scroller: HTMLDivElement;
  readonly model: ViewModel;
  readonly geometry: Geometry;
  /** A minibuffer: no modeline, and as tall as its text within limits. */
  readonly mini: boolean;
  /** Whether this view has the keyboard: its cursor is solid and blinks. */
  focused = false;
  /** Set while a key is auto-repeating: the cursor then moves without animating. */
  repeating = false;
  minLines = 1;
  maxLines = 1;
  /** Where the cursor of a field of several lines was when it was last put in view. */
  private fitted = "";
  private spacer: HTMLDivElement;
  private linesEl: HTMLDivElement;
  private selectionLayer: HTMLDivElement;
  private cursorLayer: HTMLDivElement;
  private preeditEl: HTMLSpanElement;
  private cursorEls: HTMLDivElement[] = [];
  private modelineEl: HTMLDivElement;
  /** The rows that sticky scroll pins (FRONTEND 5.7): at the top of the scroller, over the text. */
  private stickyEl: HTMLDivElement;
  /** Under the scroller: a minibuffer docked at the bottom of the view (`info.dock`), and what it was drawn from. */
  private dockEl: HTMLDivElement;
  private dockKey = "";
  private dockObserver: ResizeObserver | null = null;
  private stickyEls = new Map<Line, HTMLDivElement>();
  private pinnedLines: number[] = [];
  private frame: FrameModel;
  private heights: HeightIndex;
  private charWidth = 8;
  private lineHeight = 20; // of a row in the default face; `heights.estimate` is an average
  private seenStyle = -1;
  private extra: [number, number] | null = null; // lines a geometry request needs laid out
  private batchWaiters: (() => void)[] = [];
  private askedFor = 0; // geometry requests waiting for lines that are not held
  private drawnDomFirst = -1;
  private cursorAt = new WeakMap<HTMLDivElement, Point>(); // where each cursor was last put
  private gliding = new WeakMap<HTMLDivElement, Animation>(); // each cursor's glide, while it runs
  private glided = false; // whether any cursor glided the last time that one moved
  private blinkTurn = 0; // which of the two blink animations the cursors have
  private elements = new Map<Line, HTMLDivElement>();
  /** For a line with blocks below it, the height of its rows of text when it was last measured. */
  private textHeights = new WeakMap<Line, number>();
  private domFirst = 1;
  private domLast = 0;
  private reported: string | null = null;
  /** Whether the last line of the text was in view when the viewport was last reported. */
  private reportedEnd = false;
  private settingScroll = false;
  private knownScrollTop = 0; // the scroll offset the model's position corresponds to
  private lastWidth = 0;
  // A grid (doc/TERMINAL.md 6): whether its last row is in view, which it
  // then stays as lines are added; the size last reported; and what is left
  // of the wheel's movement after the whole turns that were sent.
  private atEnd = true;
  /** The lines that the view had when it was last drawn, for `keepEnd` in `render`. */
  private endLines = -1;
  private reportedGrid = "";
  private wheelPending = 0;
  private onViewport: (viewport: Viewport) => void;
  private requestRender: () => void;

  constructor(
    model: ViewModel,
    frame: FrameModel,
    onViewport: (viewport: Viewport) => void,
    requestRender: () => void,
    mini = false,
  ) {
    this.mini = mini;
    this.model = model;
    this.frame = frame;
    this.onViewport = onViewport;
    this.requestRender = requestRender;
    this.root = document.createElement("div");
    this.root.className = mini ? "rig-view rig-mini" : "rig-view";
    this.root.setAttribute("role", "group");
    this.scroller = document.createElement("div");
    this.scroller.className = "rig-scroller";
    this.spacer = document.createElement("div");
    this.spacer.className = "rig-spacer";
    this.linesEl = document.createElement("div");
    this.linesEl.className = "rig-lines";
    this.modelineEl = document.createElement("div");
    this.modelineEl.className = "rig-modeline";
    this.modelineEl.setAttribute("aria-label", "Status line");
    this.selectionLayer = document.createElement("div");
    this.selectionLayer.className = "rig-layer rig-selections";
    this.selectionLayer.setAttribute("aria-hidden", "true");
    this.cursorLayer = document.createElement("div");
    this.cursorLayer.className = "rig-layer rig-cursors";
    this.preeditEl = document.createElement("span");
    this.preeditEl.className = "rig-preedit";
    this.preeditEl.hidden = true;
    this.cursorLayer.append(this.preeditEl);
    this.stickyEl = document.createElement("div");
    this.stickyEl.className = "rig-sticky";
    // Selections are drawn under the text and cursors over it.  The pinned
    // rows are first and have no height, so they take no room from the text.
    this.scroller.append(this.stickyEl, this.spacer, this.selectionLayer, this.linesEl, this.cursorLayer);
    this.dockEl = document.createElement("div");
    this.dockEl.className = "rig-docked-field";
    this.dockEl.hidden = true;
    this.root.append(this.scroller);
    if (!mini) this.root.append(this.dockEl, this.modelineEl);
    this.geometry = new Geometry(this);
    this.heights = new HeightIndex(model, 20);
    model.observer = this.heights;
    this.scroller.addEventListener("scroll", () => this.scrolled(), { passive: true });
    this.scroller.addEventListener("wheel", (event) => this.wheeled(event), { passive: false });
  }

  /**
   * The wheel over a grid whose program has the whole screen (a pager, an
   * editor): it is sent to the engine as turns of a wheel, and scrolls nothing here.
   */
  private wheeled(event: WheelEvent): void {
    if (!this.model.info.grid?.wheel || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    const pixels = event.deltaMode === 1 ? event.deltaY * this.lineHeight : event.deltaY;
    const state = wheelTurns(this.wheelPending, pixels, 3 * this.lineHeight);
    this.wheelPending = state.pending;
    if (state.turns === 0) return;
    const hit = this.hit(event.target instanceof Element ? event.target : null, event.clientX, event.clientY);
    const line = hit?.line ?? this.model.lineCount;
    for (let turn = 0; turn < Math.abs(state.turns); turn++) ViewElement.host?.wheel(this.model.id, state.turns < 0 ? 4 : 5, line, hit?.offset ?? 0);
  }

  /** Bumped whenever a face is defined or the faces are cleared. */
  static styleVersion = 0;

  /** Called when the user scrolls a view, before the frame that shows it. */
  static onUserScroll: () => void = () => {};

  /** The page's services to every view: image URLs and embedded minibuffers. */
  static host: ViewHost | null = null;

  /**
   * The element was moved to another place in the page.  A detached element
   * forgets its scroll offset; put back the one the model has, rather than
   * reading the reset as the user having scrolled.
   */
  reparented(): void {
    this.knownScrollTop = this.scroller.scrollTop;
    this.lastWidth = -1;
    this.cursorAt = new WeakMap();
  }

  /** Call once the element is in the document. */
  mounted(): void {
    this.measureDefaults();
  }

  /** Measure a row and a character of the default face. */
  private measureDefaults(): void {
    this.seenStyle = ViewElement.styleVersion;
    const probe = document.createElement("div");
    probe.className = "rig-line";
    const content = document.createElement("div");
    content.className = "rig-content";
    content.textContent = "0000000000";
    probe.append(content);
    this.linesEl.append(probe);
    const height = probe.getBoundingClientRect().height;
    const range = document.createRange();
    range.selectNodeContents(content);
    const width = range.getBoundingClientRect().width / 10;
    probe.remove();
    if (height > 0) {
      this.lineHeight = height;
      this.heights.estimate = height;
    }
    if (width > 0) this.charWidth = width;
  }

  destroy(): void {
    if (this.model.observer === this.heights) this.model.observer = null;
    this.dockObserver?.disconnect();
    this.dockObserver = null;
    // A sound that was playing in it stops with it.
    this.media?.dispose();
    this.media = null;
    this.preview?.dispose();
    this.preview = null;
    this.root.remove();
  }

  // -- scrolling ------------------------------------------------------------

  private scrolled(): void {
    if (this.settingScroll) return;
    if (this.adoptScroll()) {
      ViewElement.onUserScroll();
      this.requestRender();
    }
  }

  /**
   * If the scroller is not where this view last put it, the user scrolled: the
   * viewport now starts wherever that left it.  Called for scroll events, and at
   * the start of every render, because a render can run before the event for a
   * scroll that has already happened and must not put the old position back.
   */
  private adoptScroll(): boolean {
    const scrollTop = this.scroller.scrollTop;
    if (Math.abs(scrollTop - this.knownScrollTop) <= 0.5) return false;
    this.knownScrollTop = scrollTop;
    this.atEnd = scrollTop >= this.scroller.scrollHeight - this.scroller.clientHeight - 1;
    const at = this.lineAtScroll(scrollTop);
    this.model.topLine = at.line;
    this.model.topOffset = at.offset;
    return true;
  }

  /**
   * The line at the top of the viewport for a scroll offset the browser reports.
   * Scroll offsets are rounded to device pixels, so one meant to sit exactly on
   * a line's top edge can come back a fraction short of it.
   */
  private lineAtScroll(scrollTop: number): { line: number; offset: number } {
    const at = this.heights.lineAt(scrollTop + 0.5);
    return { line: at.line, offset: Math.max(0, scrollTop - this.heights.top(at.line)) };
  }

  // -- sticky scroll (FRONTEND 5.7) -------------------------------------------

  /** Where the lines are, for the choice of the pinned rows. */
  private places: Places = {
    top: (line) => this.heights.top(Math.max(1, Math.min(line, this.model.lineCount))),
    bottom: (line) => {
      const at = Math.max(1, Math.min(line, this.model.lineCount));
      return this.heights.top(at) + this.heights.height(at);
    },
  };

  /** The most rows that are pinned in this view now: none where something is drawn over the text. */
  private stickyLimit(): number {
    const model = this.model;
    if (this.mini || model.scopes.length === 0 || model.info.grid || model.info.media || model.preview) return 0;
    return rowLimit(model.info.sticky, this.scroller.clientHeight, this.lineHeight);
  }

  /** The rows that are pinned when the view is scrolled to `scrollTop`. */
  private pinnedAt(scrollTop: number): PinnedRow[] {
    const limit = this.stickyLimit();
    return limit > 0 ? pinnedRows(this.model.scopes, limit, this.lineHeight, scrollTop, this.places) : [];
  }

  /** How far below the top of the view the pinned rows reach at `scrollTop`: text above that is covered. */
  private coveredAt(scrollTop: number): number {
    return pinnedHeight(this.pinnedAt(scrollTop), this.lineHeight);
  }

  /** Draw the pinned rows for a scroll offset: each is its line as the engine built it, one row high. */
  private drawSticky(scrollTop: number): void {
    const rows = this.pinnedAt(scrollTop);
    const wanted = new Set<Line>();
    const ordered: HTMLDivElement[] = [];
    rows.forEach((row, index) => {
      const line = row.scope.line;
      wanted.add(line);
      let el = this.stickyEls.get(line);
      if (!el) {
        el = this.buildLine(line);
        // Not a line of the text: nothing that looks for those is to find it.
        el.classList.replace("rig-line", "rig-sticky-row");
        el.setAttribute("aria-hidden", "true"); // the line itself is in the text
        // One row high: the room that a row has above or below its text in
        // the text is left out, or the text would be pushed out of the row.
        const content = el.querySelector<HTMLElement>(".rig-content");
        if (content) content.style.paddingTop = content.style.paddingBottom = "";
        this.stickyEls.set(line, el);
      }
      el.dataset["stickyLine"] = String(row.scope.first);
      const number = el.querySelector<HTMLElement>('[data-kind="numbers"]');
      if (number && number.textContent !== String(row.scope.first)) number.textContent = String(row.scope.first);
      el.style.height = `${this.lineHeight}px`;
      el.style.transform = `translateY(${row.top}px)`;
      // A row that is pushed out slides under the rows above it.
      el.style.zIndex = String(rows.length - index);
      // The margins of the text (FRONTEND 5.3) are those of the rows over it.
      // They are outside the row, as they are outside a line of the text, so
      // that a row's ground (a user's message in a conversation) is no wider.
      el.style.left = this.linesEl.style.paddingLeft || "0";
      el.style.right = this.linesEl.style.paddingRight || "0";
      el.classList.toggle("rig-sticky-last", index === rows.length - 1);
      ordered.push(el);
    });
    for (const [line, el] of this.stickyEls) {
      if (!wanted.has(line)) {
        el.remove();
        this.stickyEls.delete(line);
      }
    }
    let cursor = this.stickyEl.firstElementChild;
    for (const el of ordered) {
      if (el === cursor) cursor = cursor.nextElementSibling;
      else this.stickyEl.insertBefore(el, cursor);
    }
    this.stickyEl.style.tabSize = this.linesEl.style.tabSize;
    this.pinnedLines = rows.map((row) => row.scope.first);
  }

  private reveal(line: number, align: string): void {
    const h = this.heights;
    const page = this.scroller.clientHeight;
    const top = h.top(line);
    // What is revealed is the text of the line: blocks that are drawn below
    // it (ENGINE 4.3) do not have to be in view.
    const height = this.textHeight(line);
    const bottom = top + height;
    const current = h.top(this.model.topLine) + this.model.topOffset;
    let target = current;
    if (align === "top") target = top;
    else if (align === "bottom") target = bottom - page;
    else if (align === "center") target = top - (page - height) / 2;
    else if (align === "same") {
      // Where the place was pressed in the document that was over this text
      // (doc/PREVIEW.md), so that the text arrives under the pointer.
      const y = this.pressedInPreview;
      target = y === null ? top - (page - height) / 2 : top - Math.max(0, Math.min(page - height, y - height / 2));
    }
    // A line under the pinned rows is out of sight, as one above the view is.
    else if (top < current + this.coveredAt(current) - 0.5) target = top;
    else if (bottom > current + page) target = bottom - page;
    else return;
    // The line is not left under the pinned rows, wherever it was asked
    // for: `top` is directly below them.
    target = Math.max(0, target);
    if (align !== "bottom" && top < target + this.coveredAt(target) - 0.5) {
      target = topBelowPinned(line, this.model.scopes, this.stickyLimit(), this.lineHeight, this.places);
    }
    const at = h.lineAt(Math.max(0, target));
    this.model.topLine = at.line;
    this.model.topOffset = at.offset;
  }

  /** Scroll to the end of the text, if it is not there; says whether it moved. */
  private keepAtEnd(): boolean {
    const model = this.model;
    const h = this.heights;
    const target = Math.max(0, h.total - this.scroller.clientHeight);
    const current = h.top(model.topLine) + model.topOffset;
    if (target - current < 0.5) return false;
    const at = h.lineAt(target);
    model.topLine = at.line;
    model.topOffset = at.offset;
    return true;
  }

  /**
   * A field of several lines is as tall as its rows, the rows of a wrapped
   * line counted, between its fewest and its most lines; past those it
   * scrolls.  When its text or its cursor has changed, the row that holds
   * the cursor is put in view, so that what is typed is seen.  Says whether
   * the height or the scrolling changed.
   */
  private fitField(): boolean {
    const model = this.model;
    const h = this.heights;
    const height = this.lineHeight;
    const wanted = Math.max(this.minLines * height, Math.min(this.maxLines * height, h.total));
    let changed = false;
    if (Math.abs(wanted - this.scroller.clientHeight) > 0.5) {
      this.scroller.style.height = `${wanted}px`;
      changed = true;
    }
    const primary = model.selections[model.primary];
    if (!primary) return changed;
    const [, , line, offset] = primary;
    const key = `${line}:${offset}:${model.lineCount}:${h.total}:${wanted}`;
    if (key === this.fitted) return changed;
    this.fitted = key;
    const element = this.lineElement(line);
    const caret = element ? this.geometry.caret(line, offset) : null;
    if (!element || !caret) return changed;
    const page = this.scroller.clientHeight;
    const top = h.top(line) + (caret.top - element.getBoundingClientRect().top);
    const bottom = top + (caret.bottom - caret.top);
    const current = h.top(model.topLine) + model.topOffset;
    let target = current;
    if (top < current) target = top;
    else if (bottom > current + page) target = bottom - page;
    target = Math.max(0, Math.min(target, h.total - page));
    if (Math.abs(target - current) < 0.5) return changed;
    const at = h.lineAt(target);
    model.topLine = at.line;
    model.topOffset = at.offset;
    return true;
  }

  // -- rendering ------------------------------------------------------------

  private gutterColumns(side: string): { id: string; kind: string; width: string }[] {
    const digits = Math.max(2, String(this.model.lineCount).length);
    return this.model.info.gutter
      .filter((c) => (c.side ?? "left") === side)
      .map((c) => ({
        id: c.id,
        kind: c.kind,
        // A numbers column is as wide as the largest number; a marks column's width is in ems.
        width: c.kind === "numbers" ? `${digits + 1}ch` : `${(c.width ?? 1) + 1}ch`,
      }));
  }

  private gutterCell(line: Line, column: { id: string; kind: string; width: string }): HTMLSpanElement {
    const gutterFace = this.frame.uiFaces["gutter"] ?? 0;
    const cell = document.createElement("span");
    cell.className = `rig-gutter-col f${gutterFace}`;
    cell.dataset["column"] = column.id;
    cell.dataset["kind"] = column.kind;
    cell.style.width = column.width;
    if (column.kind !== "numbers") {
      const mark = line[0].gutter?.[column.id] as [unknown, number] | undefined;
      if (mark) {
        if (mark[1] !== 0) cell.className = `rig-gutter-col f${mark[1]}`;
        const what = mark[0];
        if (typeof what === "string") cell.textContent = what;
        else if (what && typeof what === "object" && typeof (what as { image?: unknown }).image === "number") {
          // A mark may be an image resource.
          const url = ViewElement.host?.resourceUrl((what as { image: number }).image);
          if (url) {
            const img = document.createElement("img");
            img.className = "rig-gutter-image";
            img.alt = "";
            img.draggable = false;
            img.addEventListener("load", () => ViewElement.host?.resized());
            img.src = url;
            cell.append(img);
          }
        }
      }
    }
    return cell;
  }

  private buildLine(line: Line): HTMLDivElement {
    const el = document.createElement("div");
    el.className = "rig-line";
    for (const column of this.gutterColumns("left")) el.append(this.gutterCell(line, column));
    const content = document.createElement("div");
    content.className = "rig-content";
    // Paragraph attributes (ENGINE 4.3).  Numbers only, in ems of the default face.
    const attrs = line[0];
    const blocks = belowOf(attrs);
    // A face for the whole row: its background runs from edge to edge (a diff's
    // marks).  The blocks below a row are not of its text, so a row that has
    // them has its face on its text alone: the line under a conversation's
    // turn is not drawn in the face of the code block that the turn ended with.
    // A row whose ground fits its text (`fit`, ENGINE 4.3), such as a line of
    // the user's message, has its face on its text alone, too.
    const fit = attrs["fit"] === true;
    if (fit) content.classList.add("rig-fit");
    if (fit && typeof attrs["corners"] === "string") content.dataset["corners"] = attrs["corners"];
    const ground = blocks.length > 0 || fit ? content : el;
    if (typeof attrs["face"] === "number") ground.classList.add(`f${attrs["face"]}`);
    const em = (value: unknown) => (typeof value === "number" && value >= 0 && value < 200 ? `${value}em` : "");
    if (attrs["align"] === "center" || attrs["align"] === "right") content.style.textAlign = attrs["align"];
    if (em(attrs["indent"])) content.style.paddingLeft = em(attrs["indent"]);
    if (em(attrs["indent_right"])) content.style.paddingRight = em(attrs["indent_right"]);
    // Rounded corners for a row's ground: the first row of a block has them at
    // its top, the last at its bottom, and a block of one row at all four.
    const radius = CORNERS[String(attrs["corners"])];
    if (radius) ground.style.borderRadius = radius;
    // A rule across the top of a row: between the rows of a box.
    if (attrs["rule"] === "top") el.classList.add("rig-rule-top");
    if (em(attrs["spacing_before"])) content.style.paddingTop = em(attrs["spacing_before"]);
    if (em(attrs["spacing_after"])) content.style.paddingBottom = em(attrs["spacing_after"]);
    for (const run of line[1]) content.append(runSpan(run, ViewElement.host));
    // A button at the right of the row, inside its ground, after its text:
    // the one that takes a queued prompt out of the queue (doc/ACP.md 9.3).
    const button = lineButtonOf(attrs);
    if (button) {
      const made = belowButton(button.title, 0, button, ViewElement.host);
      made.classList.add("rig-line-button");
      content.append(made);
    }
    el.append(content);
    for (const column of this.gutterColumns("right")) el.append(this.gutterCell(line, column));
    if (blocks.length > 0) {
      el.classList.add("rig-has-below");
      el.append(this.buildBelow(blocks));
    }
    return el;
  }

  /**
   * The blocks that are drawn below a line (ENGINE 4.3): the outputs of a
   * notebook's cell.  They are inside the line's element, so that its height
   * includes them, and outside its text, so that nothing that measures text
   * finds them.
   */
  private buildBelow(blocks: BelowBlock[]): HTMLDivElement {
    const below = document.createElement("div");
    below.className = "rig-below";
    // Under the text, not under the gutter.
    const gutter = this.gutterColumns("left").map((c) => c.width);
    if (gutter.length > 0) below.style.paddingLeft = `calc(${gutter.join(" + ")})`;
    const host = ViewElement.host;
    // In the column that the text is in, where the text's width is capped.
    const column = document.createElement("div");
    column.className = "rig-below-column";
    below.append(column);
    for (const block of blocks) {
      if (block.t === "text") {
        const text = document.createElement("div");
        text.className = block.face !== 0 ? `rig-below-text f${block.face}` : "rig-below-text";
        if (block.space > 0) text.style.marginTop = `${block.space}em`;
        for (const runs of block.rows) {
          const row = document.createElement("div");
          row.className = "rig-below-row";
          for (const [content, face, does] of runs) {
            if (does) {
              row.append(belowButton(content, face, does, host));
              continue;
            }
            const span = document.createElement("span");
            if (face !== 0) span.className = `f${face}`;
            span.textContent = content; // text, never markup
            row.append(span);
          }
          text.append(row);
        }
        column.append(text);
        continue;
      }
      const url = host?.resourceUrl(block.image) ?? null;
      if (!url) {
        const missing = document.createElement("div");
        missing.className = "rig-below-row";
        missing.textContent = `[${block.alt || "image"}]`;
        column.append(missing);
        continue;
      }
      const img = document.createElement("img");
      img.className = "rig-below-image";
      img.alt = block.alt;
      img.draggable = false;
      if (block.width !== null) img.width = block.width;
      if (block.height !== null) img.height = block.height;
      img.dataset["resource"] = String(block.image);
      // An image arrives after its line was measured: lay the view out again.
      img.addEventListener("load", () => host?.resized());
      img.addEventListener("error", () => host?.resized());
      img.src = url;
      column.append(img);
    }
    return below;
  }

  /**
   * The height of the rows of text of `line`.  This is less than the height
   * of the line when blocks are drawn below it.  It is what was measured
   * when the line was last laid out, kept with the line, because a line
   * that is gone to may have no element: one that scrolled out of the page.
   * For a line with blocks that was never laid out it is one row, as the
   * height of the whole line is then a guess too.
   */
  private textHeight(line: number): number {
    const whole = this.heights.height(line);
    const held = this.model.line(line);
    if (!held || !hasBelow(held[0])) return whole;
    return Math.min(whole, this.textHeights.get(held) ?? this.lineHeight);
  }

  /** Margins and the maximum width of the text column, in ems of the default face (FRONTEND 5.3). */
  private applyPresentation(): void {
    const info = this.model.info;
    const em = (value: unknown) => (typeof value === "number" && value > 0 && value < 500 ? `${value}em` : "0");
    const left = em(info.margins?.left);
    const right = em(info.margins?.right);
    // A cap in columns is in `ch` of the text's face, which `.rig-content` is in
    // (doc/CONSISTENCY.md stage 4); one in ems is the older form.
    const columns = typeof info.max_columns === "number" && info.max_columns > 0 ? `${Math.min(2000, info.max_columns)}ch` : "";
    const max = columns || (typeof info.max_width === "number" && info.max_width > 0 ? `${Math.min(2000, info.max_width)}em` : "");
    // A face for all of the text, under the faces of its runs, such as the
    // font of varying widths that a conversation is in (doc/ACP.md 10.8).
    const face = typeof info.face === "number" && info.face > 0 ? `f${info.face}` : "";
    const key = `${left}|${right}|${max}|${face}|${JSON.stringify(info.gutter)}`;
    if (this.root.dataset["presentation"] === key) return;
    const before = this.linesEl.dataset["face"] ?? "";
    if (before !== face) {
      for (const el of [this.linesEl, this.stickyEl]) {
        if (before) el.classList.remove(before);
        if (face) el.classList.add(face);
      }
      this.linesEl.dataset["face"] = face;
      // Another font: a row and a character have other sizes.
      if (this.root.isConnected) this.measureDefaults();
    }
    if (this.root.dataset["presentation"] !== undefined) {
      // Columns or widths changed: every line is laid out differently.
      for (const el of this.elements.values()) el.remove();
      this.elements.clear();
      for (const el of this.stickyEls.values()) el.remove();
      this.stickyEls.clear();
      this.heights.invalidate();
    }
    this.root.dataset["presentation"] = key;
    this.linesEl.style.paddingLeft = left;
    this.linesEl.style.paddingRight = right;
    this.root.style.setProperty("--rig-max-width", max || "none");
    this.root.classList.toggle("rig-capped", max !== "");
  }

  /**
   * Draw the minibuffer that is docked at the bottom of the view, under the
   * text, in the text's column (doc/ACP.md 10.4): it stays in view however
   * the text is scrolled.  Its height comes out of the scroller's, so a
   * change of it, as the field grows with what is typed, lays the text out again.
   */
  private syncDock(): void {
    const dock = this.mini ? undefined : this.model.info.dock;
    const lines = this.linesEl;
    const key = dock ? `${JSON.stringify(dock)}|${lines.dataset["face"] ?? ""}|${lines.style.paddingLeft}|${lines.style.paddingRight}` : "";
    // Every window that shows the text has the field, and its element is in
    // one of them: the one that drew it last.  It is taken back only when it
    // is in none, as when that window has gone, so that two do not take it in turn.
    const id = dock ? Number(dock["minibuffer"]) : NaN;
    const shown = Number.isFinite(id) && document.querySelector(`.rig-docked-field .rig-inline-minibuffer[data-minibuffer="${id}"] > .rig-view`) !== null;
    if (key === this.dockKey && (!dock || shown)) return;
    this.dockKey = key;
    this.dockEl.hidden = !dock;
    if (!dock) {
      this.dockEl.replaceChildren();
      return;
    }
    const column = document.createElement("div");
    column.className = "rig-docked-field-column";
    const face = lines.dataset["face"];
    if (face) column.classList.add(face);
    // The text's margins are around its column, as they are around the lines,
    // and the scroll bar is beside the lines and not beside this.
    this.dockEl.style.paddingLeft = lines.style.paddingLeft || "0px";
    this.dockEl.style.paddingRight = `calc(${lines.style.paddingRight || "0px"} + var(--rig-scrollbar-width))`;
    column.append(objectSpan([null, dock as unknown as string, 0], ViewElement.host, true));
    this.dockEl.replaceChildren(column);
    if (!this.dockObserver) {
      this.dockObserver = new ResizeObserver(() => this.requestRender());
      this.dockObserver.observe(this.dockEl);
    }
  }

  /** The viewer of a file that is looked at, over the text, while the engine says this view shows one (doc/MEDIA.md). */
  media: MediaView | null = null;

  private syncMedia(): void {
    const info = this.model.info.media;
    if (!info) {
      this.model.pendingMediaActions = [];
      if (this.media) {
        this.media.dispose();
        this.media = null;
        this.root.classList.remove("rig-has-media");
      }
      return;
    }
    if (!this.media) {
      this.media = new MediaView();
      this.root.classList.add("rig-has-media");
      this.root.append(this.media.root);
    }
    this.media.update(info, ViewElement.host?.mediaUrl(info.resource, info.version) ?? null);
    // Over the text and not over the modeline, where there is one.
    const below = this.modelineEl.isConnected && !this.modelineEl.hidden ? this.modelineEl.offsetHeight : 0;
    this.media.root.style.bottom = `${below}px`;
    for (const action of this.model.pendingMediaActions) this.media.act(action);
    this.model.pendingMediaActions = [];
  }

  /** The buffer drawn as a document, over the text, while the engine says this view shows one (doc/PREVIEW.md). */
  preview: PreviewView | null = null;
  /** Where in the document, in pixels below the view's top, the mouse was last pressed before it went away. */
  private pressedInPreview: number | null = null;

  private syncPreview(): void {
    const doc = this.model.preview;
    if (!doc) {
      this.model.pendingPreviewActions = [];
      if (this.preview) {
        this.pressedInPreview = this.preview.lastPress;
        this.preview.dispose();
        this.preview = null;
        this.root.classList.remove("rig-has-preview");
      }
      return;
    }
    if (!this.preview) {
      const id = this.model.id;
      this.preview = new PreviewView((first, last) => ViewElement.host?.previewSeen(id, first, last));
      this.root.classList.add("rig-has-preview");
      this.root.append(this.preview.root);
    }
    this.pressedInPreview = null;
    // Over the text and not over the modeline, where there is one.
    const below = this.modelineEl.isConnected && !this.modelineEl.hidden ? this.modelineEl.offsetHeight : 0;
    this.preview.root.style.bottom = `${below}px`;
    this.preview.update(doc, (resource, version) => ViewElement.host?.mediaUrl(resource, version) ?? null);
    for (const action of this.model.pendingPreviewActions) this.preview.act(action, (line) => this.drawnAt(line));
    this.model.pendingPreviewActions = [];
  }

  /** How far below the top of the view a line of the text is drawn, or null if it is not in sight. */
  private drawnAt(line: number): number | null {
    const h = this.heights;
    if (line < 1 || line > this.model.lineCount) return null;
    const y = h.top(line) - (h.top(this.model.topLine) + this.model.topOffset);
    return y >= 0 && y + h.height(line) <= this.scroller.clientHeight ? y : null;
  }

  /** Bring the DOM into line with the model.  Called once per frame at most. */
  render(): void {
    const model = this.model;
    const h = this.heights;
    const info = model.info;
    this.root.classList.toggle("rig-nowrap", !info.wrap);
    this.root.classList.toggle("rig-focused", this.focused);
    // What this view is, for someone who cannot see where it is.
    const label = this.mini ? "Input" : `Buffer ${info.name ?? ""}`;
    if (this.root.getAttribute("aria-label") !== label) this.root.setAttribute("aria-label", label);
    this.syncMedia();
    this.syncPreview();
    this.root.setAttribute("aria-current", this.focused ? "true" : "false");
    this.linesEl.style.tabSize = String(Math.max(1, info.tab_width));
    this.applyPresentation();
    this.syncDock();

    // A change of width re-wraps everything, and a change of faces can change
    // every size: either way the measured heights are stale.
    const width = this.scroller.clientWidth;
    if (width !== this.lastWidth || this.seenStyle !== ViewElement.styleVersion) {
      this.lastWidth = width;
      h.invalidate();
      if (this.seenStyle !== ViewElement.styleVersion) this.measureDefaults();
    }

    this.adoptScroll();
    const grid = info.grid ?? null;
    // A view whose end was in view keeps it in view when its rows grow by
    // themselves, as when a picture arrives after its line was laid out: the
    // engine asked for no other place, and no line was added.  A conversation
    // that follows its end goes on following it, with its input cell in view.
    // So is one that the engine has just asked to show its end: the lines
    // that were sent with that may be taller than they were guessed to be.
    let keepEnd = this.atEnd && !grid && !this.mini && !model.pendingReveal && model.lineCount === this.endLines;
    this.endLines = model.lineCount;
    if (model.pendingReveal) {
      const [line, , align] = model.pendingReveal;
      model.pendingReveal = null;
      if (!grid && !this.mini && (align === "end" || (align === "bottom" && line >= model.lineCount))) keepEnd = true;
      if (align === "end") {
        // The end of the text, wherever that is by now: the line that came
        // with it was the end when the engine said so, and more may have
        // been written since.
        if (grid) this.atEnd = true;
        else this.reveal(model.lineCount, "bottom");
      } else {
        this.reveal(Math.max(1, Math.min(line, model.lineCount)), align);
        this.atEnd = false; // until this render has seen where that put it
      }
    }
    if (grid && this.atEnd && !this.mini) {
      // A grid whose last row was in view keeps it in view: what a program
      // writes pushes the rows above it up and out, as in any terminal.
      model.topLine = gridTop(model.lineCount, this.scroller.clientHeight, this.lineHeight);
      model.topOffset = 0;
    }
    model.topLine = Math.max(1, Math.min(model.topLine, model.lineCount));

    if (this.mini && !(this.maxLines > 1 && this.fitted)) {
      // A minibuffer is as tall as its text, between its minimum and maximum:
      // a first guess for a field of several lines, which `fitField` makes
      // exact once its rows are measured.
      const lines = Math.max(this.minLines, Math.min(this.maxLines, model.lineCount));
      this.scroller.style.height = `${lines * this.lineHeight}px`;
    }
    const page = Math.max(1, this.scroller.clientHeight);
    // Lay out twice at most: measuring the lines can move them.
    for (let pass = 0; pass < 2; pass++) {
      model.topOffset = Math.max(0, Math.min(model.topOffset, h.height(model.topLine) - 1));
      const scrollTop = h.top(model.topLine) + model.topOffset;
      const firstVisible = model.topLine;
      const lastVisible = h.lineAt(scrollTop + page - 1).line;
      // The margin is of lines on show: a closed fold in view is many lines and few rows.
      const margin = Math.max(10, shownBetween(model, firstVisible, lastVisible));
      let first = Math.max(model.first, stepShown(model, firstVisible, -margin));
      let last = Math.min(model.last, stepShown(model, lastVisible, margin));
      if (this.extra && this.extra[1] - this.extra[0] < 1000) {
        first = Math.max(model.first, Math.min(first, this.extra[0]));
        last = Math.min(model.last, Math.max(last, this.extra[1]));
      }
      this.syncLines(first, last);
      if (!this.measure()) break;
    }
    h.refineEstimate();
    if (keepEnd && this.keepAtEnd()) {
      const scrollTop = h.top(model.topLine) + model.topOffset;
      const lastVisible = h.lineAt(scrollTop + this.scroller.clientHeight - 1).line;
      this.syncLines(Math.max(model.first, stepShown(model, model.topLine, -10)), Math.min(model.last, stepShown(model, lastVisible, 10)));
      this.measure();
    }
    if (this.mini && this.maxLines > 1 && this.fitField()) {
      // It grew, or scrolled to the cursor: draw the lines that are now in view.
      const scrollTop = h.top(model.topLine) + model.topOffset;
      const lastVisible = h.lineAt(scrollTop + this.scroller.clientHeight - 1).line;
      this.syncLines(Math.max(model.first, stepShown(model, model.topLine, -10)), Math.min(model.last, stepShown(model, lastVisible, 10)));
      this.measure();
    }

    // A grid is whole rows: what is left of the height is below the last of
    // them, so that the first is at the very top when the last is in view.
    const total = h.total + (grid ? gridPadding(page, this.lineHeight) : 0);
    this.spacer.style.height = `${total}px`;
    const offset = `translateY(${h.top(this.domFirst)}px)`;
    this.linesEl.style.transform = offset;
    this.selectionLayer.style.transform = offset;
    this.cursorLayer.style.transform = offset;
    const maxScroll = Math.max(0, total - page);
    const scrollTop = Math.min(maxScroll, h.top(model.topLine) + model.topOffset);
    if (Math.abs(this.scroller.scrollTop - scrollTop) > 0.5) {
      this.settingScroll = true;
      this.scroller.scrollTop = scrollTop;
      this.settingScroll = false;
    }
    this.knownScrollTop = this.scroller.scrollTop;
    this.atEnd = this.knownScrollTop >= maxScroll - 1;

    this.drawSticky(scrollTop);
    this.drawSelections();
    if (!this.mini) this.renderModeline();
    this.report(scrollTop, page);
    if (grid) this.reportGrid(page);
  }

  /** Tell the engine how many columns and rows a grid has room for, when that changes. */
  private reportGrid(page: number): void {
    const content = this.linesEl.querySelector<HTMLElement>(".rig-content");
    const width = content ? content.getBoundingClientRect().width : this.linesEl.clientWidth;
    const size = gridSize(width, page, this.charWidth, this.lineHeight);
    if (!size || !this.root.isConnected || this.root.offsetParent === null) return; // not on show
    const key = `${size[0]}x${size[1]}`;
    if (key === this.reportedGrid) return;
    this.reportedGrid = key;
    ViewElement.host?.gridSized(this.model.id, size[0], size[1]);
  }

  // -- selections and cursors (FRONTEND 5.5) ----------------------------------

  private drawSelections(): void {
    const model = this.model;
    const geometry = this.geometry;
    const origin = this.linesEl.getBoundingClientRect();
    const selectionFace = this.frame.uiFaces["selection"] ?? 0;
    const cursorFace = this.frame.uiFaces["cursor"] ?? 0;
    const highlights: HTMLDivElement[] = [];
    const box = (left: number, top: number, width: number, height: number, cls: string) => {
      const el = document.createElement("div");
      el.className = cls;
      el.style.left = `${left - origin.left}px`;
      el.style.top = `${top - origin.top}px`;
      el.style.width = `${width}px`;
      el.style.height = `${height}px`;
      return el;
    };

    let shown = 0;
    const placed: { el: HTMLDivElement; classes: string; at: Point }[] = [];
    model.selections.forEach((selection, index) => {
      const [anchorLine, anchorOffset, headLine, headOffset] = selection;
      const forward = anchorLine < headLine || (anchorLine === headLine && anchorOffset <= headOffset);
      const [startLine, startOffset, endLine, endOffset] = forward
        ? [anchorLine, anchorOffset, headLine, headOffset]
        : [headLine, headOffset, anchorLine, anchorOffset];
      // The selected text, a rectangle per piece of each row.
      for (let n = Math.max(startLine, this.domFirst); n <= Math.min(endLine, this.domLast); n++) {
        const from = n === startLine ? startOffset : 0;
        const to = n === endLine ? endOffset : geometry.lineLength(n);
        const a = geometry.caret(n, from);
        const b = geometry.caret(n, to);
        if (!a || !b) continue;
        if (to > from) {
          const bands = geometry.bands(n);
          const first = geometry.bandOf(bands, a);
          const last = geometry.bandOf(bands, b);
          const content = this.lineElement(n)?.querySelector(".rig-content")?.getBoundingClientRect();
          for (let i = first; i <= last; i++) {
            const band = bands[i];
            if (!band || !content) continue;
            const left = i === first ? a.left : content.left;
            const right = i === last ? b.left : content.right;
            highlights.push(box(left, band.top, Math.max(0, right - left), band.bottom - band.top, `rig-selection f${selectionFace}`));
          }
        }
        if (n < endLine) {
          // The line break is selected too: show it as a sliver at the end of the line.
          highlights.push(box(b.left, b.top, this.charWidth * 0.6, b.bottom - b.top, `rig-selection f${selectionFace}`));
        }
      }
      // The cursor, at the head.
      const caret = headLine >= this.domFirst && headLine <= this.domLast ? geometry.caret(headLine, headOffset) : null;
      if (!caret) return;
      let el = this.cursorEls[shown];
      if (!el) {
        el = document.createElement("div");
        this.cursorEls[shown] = el;
        this.cursorLayer.append(el);
      }
      shown += 1;
      // A cursor that a program has hidden is hidden whoever has the keyboard.
      const shape = model.shape === "hidden" ? "hidden" : this.focused ? model.shape : "hollow";
      const primary = index === model.primary;
      const at = { x: caret.left - origin.left, y: caret.top - origin.top };
      const width = shape === "bar" ? 2 : caret.width || this.charWidth;
      el.style.width = `${width}px`;
      el.style.height = `${caret.bottom - caret.top}px`;
      placed.push({ el, classes: `rig-cursor rig-cursor-${shape} f${cursorFace}${primary ? " rig-primary" : ""}`, at });
    });
    this.placeCursors(placed);
    for (const el of this.cursorEls.splice(shown)) el.remove();
    this.selectionLayer.replaceChildren(...highlights);
    this.drawnDomFirst = this.domFirst;
    if (!this.preeditEl.hidden) this.placePreedit();
  }

  /**
   * Put the cursors where they now are (FRONTEND F12).  When any cursor has
   * moved, the blink starts again, so that the cursors show at once in their
   * new places.  A cursor that has moved glides there unless that would read
   * as lag.  A glide starts from where the cursor was last put, not from
   * where an earlier glide has got to: a cursor is never more than one glide
   * behind the engine.
   */
  private placeCursors(placed: { el: HTMLDivElement; classes: string; at: Point }[]): void {
    const movers = placed.filter(({ el, at }) => moved(this.cursorAt.get(el) ?? null, at));
    if (movers.length > 0) {
      this.blinkTurn = 1 - this.blinkTurn;
      this.glided = false;
    }
    const blink = this.focused ? ` rig-blink-${this.blinkTurn}` : "";
    for (const { el, classes } of placed) el.className = classes + blink;
    const relaid = this.drawnDomFirst !== this.domFirst;
    const translate = (at: Point) => `translate(${at.x}px, ${at.y}px)`;
    for (const { el, at } of movers) {
      const from = this.cursorAt.get(el) ?? null;
      this.cursorAt.set(el, at);
      el.style.transform = translate(at);
      this.gliding.get(el)?.cancel();
      this.gliding.delete(el);
      const glide = glides({
        enabled: ViewElement.cursorAnimation,
        cursors: this.model.selections.length,
        repeating: this.repeating,
        relaid,
        from,
        to: at,
        pageHeight: this.scroller.clientHeight,
      });
      if (!glide || !from) continue;
      this.gliding.set(el, el.animate([{ transform: translate(from) }, { transform: translate(at) }], { duration: GLIDE_MS, easing: "ease-out" }));
      this.glided = true;
    }
  }

  /** The primary cursor's rectangle in client coordinates, for the input method. */
  cursorRect(): DOMRect | null {
    const el = this.cursorLayer.querySelector(".rig-primary");
    return el ? el.getBoundingClientRect() : null;
  }

  /** Show text an input method is composing, at the primary cursor.  Empty hides it. */
  setPreedit(text: string): void {
    this.preeditEl.hidden = text.length === 0;
    this.preeditEl.textContent = text;
    this.placePreedit();
  }

  private placePreedit(): void {
    const selection = this.model.selections[this.model.primary];
    const caret = selection ? this.geometry.caret(selection[2], selection[3]) : null;
    if (!caret) return;
    const origin = this.linesEl.getBoundingClientRect();
    this.preeditEl.style.transform = `translate(${caret.left - origin.left}px, ${caret.top - origin.top}px)`;
  }

  // -- pixels to position (FRONTEND 6, 8.3) -------------------------------------

  /**
   * What is under a point, given in client coordinates, and the element that
   * was hit if there is one.  A point below the last line is the end of it;
   * one above the first is its start.  With `under`, a point on a pinned row
   * is the text under the row: a drag that began in the text goes on in it.
   */
  hit(target: Element | null, x: number, y: number, under = false): Hit | null {
    const primary = this.model.selections[this.model.primary];
    if (target && this.modelineEl.contains(target)) return { area: "modeline", line: primary?.[2] ?? 1, offset: 0 };
    // A pinned row is over the text: a point on it is on the row, not on what is under it.
    const pinned = target?.closest<HTMLElement>(".rig-sticky-row");
    if (pinned && this.stickyEl.contains(pinned)) {
      if (!under) {
        const shown = Number(pinned.dataset["stickyLine"]);
        return Number.isInteger(shown) && shown >= 1 ? { area: "sticky", line: shown, offset: 0 } : null;
      }
      target = null; // the line is found by where the point is
    }
    let lineEl = target?.closest<HTMLElement>(".rig-line") ?? null;
    if (lineEl && !this.linesEl.contains(lineEl)) lineEl = null;
    if (lineEl && lineEl.parentElement !== this.linesEl) {
      // Inside a minibuffer embedded in a line of this view: that view's business.
      return null;
    }
    if (!lineEl) {
      let above: HTMLElement | null = null;
      for (const child of this.linesEl.children) {
        const el = child as HTMLElement;
        const box = el.getBoundingClientRect();
        if (y < box.top) break;
        above = el;
        if (y < box.bottom) break;
      }
      lineEl = above ?? (this.linesEl.firstElementChild as HTMLElement | null);
    }
    if (!lineEl) return null;
    const line = Number(lineEl.dataset["line"]);
    if (!Number.isInteger(line) || line < 1) return null;
    const column = target?.closest<HTMLElement>(".rig-gutter-col");
    if (column && lineEl.contains(column)) return { area: `gutter:${column.dataset["column"] ?? ""}`, line, offset: 0 };
    const geometry = this.geometry;
    // A block below the line is not text: a press on it is at the end of the line.
    const below = target?.closest<HTMLElement>(".rig-below");
    if (below && below.parentElement === lineEl) return { area: "text", line, offset: geometry.lineLength(line) };
    const bands = geometry.bands(line);
    const box = lineEl.getBoundingClientRect();
    if (y >= box.bottom) return { area: "text", line, offset: geometry.lineLength(line) };
    if (y < box.top) return { area: "text", line, offset: 0 };
    const band = geometry.bandOf(bands, { left: x, top: y, bottom: y, width: 0 });
    let offset = geometry.offsetAtX(line, bands, band, x);
    // The nearer edge of the character under the point: a click on its right half goes after it.
    const [, rowEnd] = geometry.rowRange(line, bands, band);
    const caret = geometry.caret(line, offset);
    const length = geometry.lineLength(line);
    if (caret && caret.width > 0 && x > caret.left + caret.width / 2 && offset < length) {
      if (offset < rowEnd || band === bands.length - 1) offset += 1;
    }
    return { area: "text", line, offset: Math.max(0, Math.min(length, offset)) };
  }

  // -- for geometry requests ----------------------------------------------------

  static cursorAnimation = true;

  lineElement(line: number): HTMLDivElement | null {
    const held = this.model.line(line);
    const el = held ? this.elements.get(held) : undefined;
    return el && el.isConnected ? el : null;
  }

  /**
   * Whole rows that fit in the view, less one: what a page motion moves by.
   * The rows that are pinned cover text, and are taken off as well.
   */
  pageRows(): number {
    const h = this.heights;
    const covered = this.coveredAt(h.top(this.model.topLine) + this.model.topOffset);
    const pinned = Math.ceil(covered / this.lineHeight - 0.01);
    return Math.max(1, Math.floor(this.scroller.clientHeight / this.lineHeight) - 1 - pinned);
  }

  /** Scroll by a number of rows of the default height. */
  scrollRows(rows: number): void {
    this.scroller.scrollTop += rows * this.lineHeight;
    this.adoptScroll();
  }

  /**
   * Scroll by a number of rows of the default height, from where the lines
   * are and not from where the scroller is.  The browser rounds a scroll
   * offset to device pixels, and a row's height is often a fraction, so
   * adding rows to the rounded offset would be a little further out at each
   * step.  The next render moves the scroller.
   */
  scrollRowsExactly(rows: number): void {
    this.adoptScroll();
    const h = this.heights;
    const model = this.model;
    const page = Math.max(1, this.scroller.clientHeight);
    // Less than a pixel past the top of a line is that rounding, not a place.
    const from = h.top(model.topLine) + (model.topOffset < 1 ? 0 : model.topOffset);
    const target = Math.max(0, Math.min(from + rows * this.lineHeight, h.total - page));
    const at = h.lineAt(target + 0.5);
    const offset = target - h.top(at.line);
    model.topLine = at.line;
    model.topOffset = offset < 0.5 ? 0 : offset;
  }

  /** Called when a batch from the engine has been applied to the model. */
  batchApplied(): void {
    for (const waiter of this.batchWaiters.splice(0)) waiter();
  }

  /**
   * Make sure lines `first` to `last` are held and laid out, asking the engine
   * for them if need be.  Throws if they have not arrived within 250 ms; the
   * engine then falls back to motion by logical line (FRONTEND 7).
   */
  async ensureLines(first: number, last: number): Promise<void> {
    const deadline = performance.now() + 250;
    first = Math.max(1, first);
    last = Math.min(this.model.lineCount, last);
    const asked = { yes: false };
    try {
      await this.waitForLines(first, last, deadline, asked);
    } finally {
      if (asked.yes) this.askedFor -= 1;
    }
  }

  private async waitForLines(first: number, last: number, deadline: number, asked: { yes: boolean }): Promise<void> {
    for (;;) {
      let held = true;
      for (let n = first; n <= last; n++) if (!this.model.line(n)) held = false;
      if (held) {
        let laidOut = true;
        for (let n = first; n <= last; n++) if (!this.lineElement(n) && !isHidden(this.model.line(n))) laidOut = false;
        if (!laidOut) {
          this.extra = this.extra ? [Math.min(this.extra[0], first), Math.max(this.extra[1], last)] : [first, last];
          this.render();
        }
        return;
      }
      const remaining = deadline - performance.now();
      if (remaining <= 0) throw new Error(`lines ${first} to ${last} are not available`);
      const page = Math.max(1, Math.round(this.scroller.clientHeight / this.heights.estimate));
      // While these lines are awaited, a render must not report what is
      // really in view: the engine would take that as the newer word, and
      // not send them.  Any batch brings a render, and batches come for
      // reasons of their own (the status bar, a task ending).
      if (!asked.yes) {
        asked.yes = true;
        this.askedFor += 1;
      }
      this.reported = null; // the first render afterwards reports the real viewport again
      // The view has not moved: whether its end is in view is as it was.
      this.onViewport([first, last, page, this.reportedEnd]);
      await new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, remaining);
        this.batchWaiters.push(() => {
          clearTimeout(timer);
          resolve();
        });
      });
    }
  }

  /** A geometry request has been answered: its extra lines need not stay laid out. */
  endGeometry(): void {
    this.extra = null;
  }

  viewportInfo(): { first: number; last: number; page_lines: number } {
    const scrollTop = this.scroller.scrollTop;
    const page = Math.max(1, this.scroller.clientHeight);
    return {
      // The first line that can be seen: one under the pinned rows cannot.
      first: this.lineAtScroll(scrollTop + this.coveredAt(scrollTop)).line,
      last: this.heights.lineAt(scrollTop + page - 1).line,
      page_lines: Math.max(1, Math.floor(page / this.lineHeight)),
    };
  }

  /**
   * The first and last lines that are wholly in view, give or take a pixel.
   * Scroll offsets are rounded to device pixels, so after scrolling by rows a
   * line can be cut off by a fraction of a pixel and still be all there to
   * look at.  When no line fits, because one line is taller than the view,
   * both are the line at the top.
   */
  wholeLines(): [number, number] {
    const h = this.heights;
    const page = Math.max(1, this.scroller.clientHeight);
    const top = this.model.topLine;
    const current = h.top(top) + this.model.topOffset;
    // A line that is partly under the pinned rows is not wholly in view.
    const clear = current + this.coveredAt(current);
    let first = h.lineAt(clear + 0.5).line;
    if (h.top(first) < clear - 1 && first < this.model.lineCount) first += 1;
    let last = h.lineAt(current + page - 1).line;
    // A line is all there when its text is: blocks below it may be cut off.
    if (h.top(last) + this.textHeight(last) > current + page + 1 && last > 1) last -= 1;
    // A hidden line is in view in name only: the lines on show are what count.
    first = nearestShown(this.model, first, 1);
    last = nearestShown(this.model, last, -1);
    return first <= last ? [first, last] : [top, top];
  }

  metrics(): { charWidth: number; lineHeight: number; rows: number; contentWidth: number } {
    const content = this.linesEl.querySelector<HTMLElement>(".rig-content");
    return {
      charWidth: this.charWidth,
      lineHeight: this.lineHeight,
      rows: Math.floor(this.scroller.clientHeight / this.lineHeight),
      contentWidth: content ? content.getBoundingClientRect().width : this.scroller.clientWidth,
    };
  }

  private syncLines(first: number, last: number): void {
    const model = this.model;
    const wanted = new Set<Line>();
    const ordered: HTMLDivElement[] = [];
    for (let n = first; n <= last; n++) {
      const line = model.line(n);
      if (!line || isHidden(line)) continue; // a hidden line has its number and no element
      wanted.add(line);
      let el = this.elements.get(line);
      if (!el) {
        el = this.buildLine(line);
        this.elements.set(line, el);
      }
      el.dataset["line"] = String(n);
      const number = el.querySelector<HTMLElement>('[data-kind="numbers"]');
      if (number && number.textContent !== String(n)) number.textContent = String(n);
      ordered.push(el);
    }
    for (const [line, el] of this.elements) {
      if (!wanted.has(line)) {
        el.remove();
        this.elements.delete(line);
      }
    }
    // Put the elements in order, moving only those that are out of place.
    let cursor = this.linesEl.firstElementChild;
    for (const el of ordered) {
      if (el === cursor) cursor = cursor.nextElementSibling;
      else this.linesEl.insertBefore(el, cursor);
    }
    this.fitGrounds(ordered);
    this.domFirst = ordered.length > 0 ? first : model.topLine;
    this.domLast = ordered.length > 0 ? last : this.domFirst - 1;
    if (ordered.length > 0 && !model.line(first)) this.domFirst = Number(ordered[0]?.dataset["line"]);
  }

  /**
   * The rows of one block whose grounds fit their text, such as the lines of
   * one message of the user's, are as wide as the widest of them, so that
   * the block is one rectangle.  A block ends at a row with rounded corners
   * at its bottom.
   */
  private fitGrounds(ordered: HTMLDivElement[]): void {
    let block: HTMLElement[] = [];
    const close = () => {
      if (block.length > 1) {
        for (const content of block) content.style.minWidth = "";
        const widest = Math.max(...block.map((content) => content.getBoundingClientRect().width));
        for (const content of block) content.style.minWidth = `${widest}px`;
      }
      block = [];
    };
    for (const el of ordered) {
      const content = el.querySelector<HTMLElement>(":scope > .rig-content.rig-fit");
      if (!content) {
        close();
        continue;
      }
      const corners = content.dataset["corners"];
      if (corners === "top" || corners === "all") close(); // a block's first row
      block.push(content);
      if (corners === "bottom" || corners === "all") close(); // its last
    }
    close();
  }

  /** Record the heights of the lines in the DOM.  Returns true if any changed. */
  private measure(): boolean {
    let changed = false;
    for (const [held, el] of this.elements) {
      const line = Number(el.dataset["line"]);
      const height = el.getBoundingClientRect().height;
      if (this.heights.measure(line, height)) changed = true;
      if (el.classList.contains("rig-has-below")) {
        // The rows of text alone: what `reveal` brings into view (`textHeight`).
        const below = el.querySelector<HTMLElement>(":scope > .rig-below");
        const taken = below ? below.getBoundingClientRect().height : 0;
        if (height > 0) this.textHeights.set(held, Math.max(0, height - taken));
      }
    }
    return changed;
  }

  private renderModeline(): void {
    const runs = this.model.modeline ?? [];
    // A view in a panel has no modeline: its tab says what it is.
    this.modelineEl.hidden = this.model.modeline === null;
    const rightRuns = this.model.modelineRight;
    const key = JSON.stringify([runs, rightRuns]);
    if (this.modelineEl.dataset["key"] === key) return;
    this.modelineEl.dataset["key"] = key;
    // Two parts: the right-hand one keeps its width and the other is cut short.
    const left = document.createElement("span");
    left.className = "rig-modeline-left";
    left.append(...runs.map((run) => runSpan(run)));
    const right = document.createElement("span");
    right.className = "rig-modeline-right";
    right.append(...rightRuns.map((run) => runSpan(run)));
    this.modelineEl.replaceChildren(left, right);
    // The bar's own colours are the theme's; each run brings its own face.
    this.modelineEl.className = "rig-modeline";
  }

  private report(scrollTop: number, page: number): void {
    if (this.askedFor > 0) return; // a geometry request is waiting for other lines
    // The first line that can be seen: one under the pinned rows cannot.
    const first = this.heights.lineAt(scrollTop + this.coveredAt(scrollTop)).line;
    const last = this.heights.lineAt(scrollTop + page - 1).line;
    const pageLines = Math.max(1, Math.round(page / this.heights.estimate));
    const atEnd = last >= this.model.lineCount;
    const key = `${first},${last},${pageLines},${atEnd}`;
    if (key !== this.reported) {
      this.reported = key;
      this.reportedEnd = atEnd;
      this.onViewport([first, last, pageLines, atEnd]);
    }
  }

  // -- for tests and diagnostics ----------------------------------------------

  /**
   * What is wrong with the viewport as it stands in the DOM right now: visible
   * lines the model does not hold, visible lines with no element, and pixels of
   * the viewport that no line element covers.
   */
  coverage(): { missingModel: number; missingDom: number; blank: number } {
    const scrollTop = this.scroller.scrollTop;
    const page = this.scroller.clientHeight;
    const first = this.lineAtScroll(scrollTop).line;
    const last = this.heights.lineAt(scrollTop + page - 1).line;
    let missingModel = 0;
    let missingDom = 0;
    for (let n = first; n <= last; n++) {
      const line = this.model.line(n);
      if (!line) missingModel += 1;
      if (!line || !this.elements.get(line)?.isConnected) missingDom += 1;
    }
    const box = this.scroller.getBoundingClientRect();
    const firstEl = this.linesEl.firstElementChild;
    const lastEl = this.linesEl.lastElementChild;
    let blank = page;
    if (firstEl && lastEl) {
      const top = firstEl.getBoundingClientRect().top;
      const bottom = lastEl.getBoundingClientRect().bottom;
      const atEnd = Number((lastEl as HTMLElement).dataset["line"]) >= this.model.lineCount;
      blank = Math.max(0, Math.min(page, top - box.top)) + (atEnd ? 0 : Math.max(0, Math.min(page, box.bottom - bottom)));
    }
    return { missingModel, missingDom, blank: Math.round(blank) };
  }

  /** Screen position of a line's element relative to the top of the viewport, if it is in the DOM. */
  lineY(number: number): number | null {
    const el = this.linesEl.querySelector<HTMLElement>(`[data-line="${number}"]`);
    return el ? el.getBoundingClientRect().top - this.scroller.getBoundingClientRect().top : null;
  }

  snapshot(): Record<string, unknown> {
    const scrollTop = this.scroller.scrollTop;
    const page = this.scroller.clientHeight;
    const first = this.lineAtScroll(scrollTop).line;
    const last = this.heights.lineAt(scrollTop + page - 1).line;
    let missing = 0;
    for (let n = first; n <= last; n++) if (!this.model.line(n)) missing += 1;
    const firstEl = this.linesEl.querySelector<HTMLElement>(`[data-line="${first}"]`);
    const scrollerTop = this.scroller.getBoundingClientRect().top;
    return {
      lineCount: this.model.lineCount,
      held: this.model.lines.length > 0 ? [this.model.first, this.model.last] : null,
      dom: [this.domFirst, this.domLast],
      domElements: this.linesEl.childElementCount,
      visible: [first, last],
      missingVisible: missing,
      scrollTop,
      scrollHeight: this.scroller.scrollHeight,
      clientHeight: page,
      estimate: this.heights.estimate,
      firstVisibleText: firstEl?.querySelector(".rig-content")?.textContent ?? null,
      firstVisibleY: firstEl ? firstEl.getBoundingClientRect().top - scrollerTop : null,
      modeline: this.modelineEl.querySelector(".rig-modeline-left")?.textContent ?? "",
      modelineRight: this.modelineEl.querySelector(".rig-modeline-right")?.textContent ?? "",
      sticky: this.pinnedLines,
      stickyText: [...this.stickyEl.children].map((el) => el.querySelector(".rig-content")?.textContent ?? ""),
      cursors: this.cursorEls.length,
      selections: this.selectionLayer.childElementCount,
      cursorAnimated: this.glided,
    };
  }
}
