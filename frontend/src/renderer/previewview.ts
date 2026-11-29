// A buffer drawn as a document, over a view's text (doc/PREVIEW.md).
//
// The engine parses the text and sends a tree of blocks.  This makes an
// element for each, of a kind from a fixed list, and puts text in it as text:
// nothing from the file is ever parsed as markup (FRONTEND 9).  Each piece
// drawn is remembered with the place in the source that it was made from, so
// that a press here is a place in the text, and a place in the text is
// somewhere to scroll to.

import { cpLength } from "./positions.ts";
import { codePlaces, findPlace, headingOf, indexIn, inSourceOrder, linesSeen, sourceOf } from "./preview.ts";
import type { Block, CodeBlock, Inline, Measured, Place, PreviewAction, PreviewDoc } from "./preview.ts";

/** A piece that was drawn, with where it came from. */
interface Piece extends Place {
  node: Text | HTMLElement;
}

/** Where a picture is fetched from, or null if it is not one that may be. */
type UrlOf = (resource: number, version: string) => string | null;

const LINE = 40; // pixels that a key for one line scrolls by

function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string): HTMLElementTagNameMap[K] {
  const made = document.createElement(tag);
  if (className) made.className = className;
  return made;
}

export class PreviewView {
  /** The part that scrolls, over the view's text. */
  readonly root: HTMLDivElement;
  /** Where in the view, in pixels below its top, the mouse was last pressed. */
  lastPress: number | null = null;
  private page: HTMLDivElement;
  private pieces: Piece[] = [];
  private byNode = new WeakMap<Node, Piece>();
  private headings = new Map<string, HTMLElement>();
  private version = -1;
  /** The place last scrolled to, kept there while pictures arrive and change the heights above it. */
  private pinned: { line: number; offset: number; align: string; y: number | null } | null = null;
  private expectedScroll = -1;
  private reportQueued = false;
  private seen: [number, number] = [0, 0];
  private disposed = false;
  private onSeen: (first: number, last: number) => void;

  constructor(onSeen: (first: number, last: number) => void) {
    this.onSeen = onSeen;
    this.root = el("div", "rig-preview");
    this.root.setAttribute("role", "document");
    this.page = el("div", "rig-preview-page");
    this.root.append(this.page);
    this.root.addEventListener("scroll", () => {
      // A scroll that was not asked for here is the user's: the place is theirs now.
      if (Math.abs(this.root.scrollTop - this.expectedScroll) > 1) this.pinned = null;
      this.queueReport();
    });
  }

  dispose(): void {
    this.disposed = true;
    this.root.remove();
  }

  /** Draw `doc`, if it is not what is drawn already. */
  update(doc: PreviewDoc, urlOf: UrlOf): void {
    if (doc.version === this.version) return;
    // A newer state of the same text is shown from where this one was.
    const kept = this.version === -1 ? null : this.topPlace();
    this.version = doc.version;
    this.pieces = [];
    this.byNode = new WeakMap();
    this.headings.clear();
    const fragment = document.createDocumentFragment();
    for (const block of doc.blocks) fragment.append(this.block(block, urlOf));
    // The search for a place needs them in the order of the source.
    this.pieces = inSourceOrder(this.pieces);
    this.page.replaceChildren(fragment);
    if (this.pinned) this.reveal(this.pinned.line, this.pinned.offset, this.pinned.align, this.pinned.y, false);
    else if (kept) this.scrollTo(this.topOf(kept.line, kept.col) - kept.delta);
    this.queueReport();
  }

  /** Do what the engine asked.  `sameY` says where a line of the text is drawn in the view, if it is. */
  act(action: PreviewAction, sameY: (line: number) => number | null): void {
    const page = Math.max(LINE, this.root.clientHeight - LINE);
    switch (action[0]) {
      case "reveal":
        this.reveal(action[1], action[2], action[3], action[3] === "same" ? sameY(action[1]) : null, action[3] === "same");
        return;
      case "page_down":
        return this.scrollBy(page);
      case "page_up":
        return this.scrollBy(-page);
      case "line_down":
        return this.scrollBy(LINE);
      case "line_up":
        return this.scrollBy(-LINE);
      case "top":
        return this.scrollBy(-this.root.scrollHeight);
      case "bottom":
        return this.scrollBy(this.root.scrollHeight);
    }
  }

  /** The place in the source of a point, given in client coordinates. */
  hit(target: Element | null, x: number, y: number): { line: number; offset: number } | null {
    this.lastPress = y - this.root.getBoundingClientRect().top;
    const caret = document.caretPositionFromPoint?.(x, y) ?? null;
    let node: Node | null = caret?.offsetNode ?? null;
    if (node && !this.page.contains(node)) node = null;
    if (node instanceof Text) {
      const piece = this.byNode.get(node);
      if (piece) return sourceOf(piece, node.data, caret?.offset ?? 0);
    }
    // Not on text: the nearest thing around the point that came from the source.
    for (let at: Node | null = node ?? target; at && at !== this.root; at = at.parentNode) {
      const piece = this.byNode.get(at);
      if (piece) return { line: piece.line, offset: Math.max(0, piece.col) };
    }
    // Between two blocks, or past the last: the block above the point.
    let above: Piece | null = null;
    for (const child of this.page.children) {
      if (child.getBoundingClientRect().top > y) break;
      above = this.byNode.get(child) ?? above;
    }
    above ??= this.pieces[0] ?? null;
    return above ? { line: above.line, offset: Math.max(0, above.col) } : null;
  }

  /** A press on a link to a heading of this document goes there.  Says whether it did. */
  follow(target: Element | null): boolean {
    const link = target?.closest<HTMLElement>(".rig-preview-link");
    const name = link ? headingOf(link.dataset["href"] ?? "") : null;
    const heading = name === null ? undefined : this.headings.get(name);
    if (!heading) return false;
    this.pinned = null;
    this.scrollTo(this.offsetOf(heading.getBoundingClientRect().top) - 8);
    return true;
  }

  // -- scrolling ----------------------------------------------------------------

  /** How far below the top of the whole document a client y coordinate is. */
  private offsetOf(clientY: number): number {
    return clientY - this.root.getBoundingClientRect().top + this.root.scrollTop;
  }

  private scrollTo(top: number): void {
    const limit = Math.max(0, this.root.scrollHeight - this.root.clientHeight);
    const to = Math.round(Math.max(0, Math.min(limit, top)));
    this.expectedScroll = to;
    this.root.scrollTop = to;
    this.queueReport();
  }

  private scrollBy(amount: number): void {
    this.pinned = null;
    this.scrollTo(this.root.scrollTop + amount);
  }

  /** The box of the piece that a place in the source is in, in client coordinates. */
  private boxOf(line: number, offset: number): { piece: Piece; box: DOMRect } | null {
    const piece = this.pieces[findPlace(this.pieces, line, offset)];
    if (!piece) return null;
    const node = piece.node;
    if (node instanceof Text) {
      const range = document.createRange();
      const index = indexIn(piece, node.data, line, offset);
      range.setStart(node, index);
      range.setEnd(node, Math.min(node.data.length, index + 1));
      const box = range.getClientRects()[0] ?? range.getBoundingClientRect();
      // Text that takes no room (the end of a line inside a paragraph) is where its parent is.
      if (box.height > 0) return { piece, box };
      return node.parentElement ? { piece, box: node.parentElement.getBoundingClientRect() } : null;
    }
    return { piece, box: node.getBoundingClientRect() };
  }

  private topOf(line: number, offset: number): number {
    const found = this.boxOf(line, offset);
    return found ? this.offsetOf(found.box.top) : 0;
  }

  /** What is at the top of the window, and how far above the top edge it starts. */
  private topPlace(): { line: number; col: number; delta: number } | null {
    const edge = this.root.getBoundingClientRect().top;
    for (const child of this.page.children) {
      const box = child.getBoundingClientRect();
      const piece = this.byNode.get(child);
      if (box.bottom > edge && piece) return { line: piece.line, col: piece.col, delta: box.top - edge };
    }
    return null;
  }

  private reveal(line: number, offset: number, align: string, y: number | null, flash: boolean): void {
    const found = this.boxOf(line, offset);
    if (!found) return;
    this.pinned = { line, offset, align, y };
    const top = this.offsetOf(found.box.top);
    const height = this.root.clientHeight;
    if (align === "top") this.scrollTo(top - 8);
    else if (align === "center") this.scrollTo(top - (height - found.box.height) / 2);
    else this.scrollTo(top - (y ?? height / 3));
    if (!flash) return;
    // Show, for a moment, which block the place is in.
    const node = found.piece.node;
    const block = (node instanceof Text ? node.parentElement : node)?.closest<HTMLElement>("[data-line]");
    if (!block) return;
    block.classList.remove("rig-preview-here");
    void block.offsetWidth; // so that the animation starts again
    block.classList.add("rig-preview-here");
    block.addEventListener("animationend", () => block.classList.remove("rig-preview-here"), { once: true });
  }

  private queueReport(): void {
    if (this.reportQueued) return;
    this.reportQueued = true;
    requestAnimationFrame(() => {
      this.reportQueued = false;
      if (this.disposed) return;
      const edges = this.root.getBoundingClientRect();
      const [first, last] = linesSeen(this.measured(this.page), edges.top, edges.top + this.root.clientHeight);
      // Said once for each change of what is seen.
      if (first === this.seen[0] && last === this.seen[1]) return;
      this.seen = [first, last];
      this.onSeen(first, last);
    });
  }

  /**
   * The pieces directly inside an element, with where each is on the screen:
   * the blocks of the page, the items of a list, the rows of a table, the
   * lines of a block of code, the runs of text of a paragraph.
   */
  private measured(within: Node): Measured[] {
    const found: Measured[] = [];
    const walk = (parent: Node): void => {
      for (const node of parent.childNodes) {
        const piece = this.byNode.get(node);
        if (!piece) {
          // Not from the source itself (the body of a table, the `code` in a `pre`): what is in it may be.
          if (node instanceof HTMLElement) walk(node);
          continue;
        }
        let box: DOMRect;
        if (node instanceof Text) {
          const range = document.createRange();
          range.selectNodeContents(node);
          box = range.getBoundingClientRect();
        } else box = (node as HTMLElement).getBoundingClientRect();
        if (box.height <= 0) continue; // the end of a line inside a paragraph takes no room
        found.push({ line: piece.line, top: box.top, bottom: box.bottom, inside: () => this.measured(node) });
      }
    };
    walk(within);
    return found;
  }

  // -- drawing ------------------------------------------------------------------

  private remember<T extends Text | HTMLElement>(node: T, line: number, col: number, length: number): T {
    const piece: Piece = { node, line, col, length };
    this.pieces.push(piece);
    this.byNode.set(node, piece);
    return node;
  }

  private text(parent: HTMLElement, text: string, line: number, col: number): void {
    parent.append(this.remember(document.createTextNode(text), line, col, cpLength(text)));
  }

  private block(block: Block, urlOf: UrlOf): HTMLElement {
    let made: HTMLElement;
    switch (block.t) {
      case "heading": {
        made = el(`h${Math.max(1, Math.min(6, block.level ?? 1))}` as "h1");
        if (block.id) this.headings.set(block.id, made);
        break;
      }
      case "p":
        made = el("p");
        break;
      case "code":
      case "html":
      case "front":
        made = el("pre", `rig-preview-${block.t}`);
        break;
      case "quote":
        made = el("blockquote");
        break;
      case "list": {
        const list = el(block.ordered ? "ol" : "ul");
        if (block.tight) list.classList.add("rig-preview-tight");
        if (list instanceof HTMLOListElement && block.start !== undefined) list.start = block.start;
        made = list;
        break;
      }
      case "item": {
        made = el("li");
        if (block.task !== undefined) {
          made.classList.add("rig-preview-task");
          const box = el("span", "rig-preview-box");
          box.setAttribute("role", "checkbox");
          box.setAttribute("aria-checked", String(block.task));
          if (block.task) box.textContent = "✓";
          made.append(box);
        }
        break;
      }
      case "rule":
        made = el("hr");
        break;
      case "table":
        made = el("table");
        break;
      default:
        // A kind of block that a newer engine has and this does not: nothing, but in its place.
        made = el("div");
    }
    made.dataset["line"] = String(block.line);
    this.remember(made, block.line, -1, 0);
    // The block is remembered before what is in it, as the source has them.
    if (block.t === "heading" || block.t === "p") this.inlines(made, block.c, urlOf);
    else if (block.t === "code" || block.t === "html" || block.t === "front") this.code(made, block);
    else if (block.t === "quote" || block.t === "list" || block.t === "item") {
      for (const child of block.c) made.append(this.block(child, urlOf));
    } else if (block.t === "table") {
      const align = (cell: HTMLElement, index: number): void => {
        const side = block.align[index];
        if (side === "left" || side === "right" || side === "center") cell.style.textAlign = side;
      };
      const head = el("tr");
      block.head.forEach((cell, index) => {
        const th = el("th");
        align(th, index);
        this.inlines(th, cell, urlOf);
        head.append(th);
      });
      const thead = el("thead");
      thead.append(head);
      const tbody = el("tbody");
      for (const row of block.rows) {
        const tr = el("tr");
        tr.dataset["line"] = String(row.line);
        this.remember(tr, row.line, -1, 0);
        row.c.forEach((cell, index) => {
          const td = el("td");
          align(td, index);
          this.inlines(td, cell, urlOf);
          tr.append(td);
        });
        tbody.append(tr);
      }
      made.append(thead, tbody);
    }
    return made;
  }

  private code(pre: HTMLElement, block: CodeBlock): void {
    const code = el("code");
    if (block.lang) pre.dataset["lang"] = block.lang;
    // A line of the block is a line of the source, and is remembered as one.
    for (const { text, place } of codePlaces(block)) {
      code.append(this.remember(document.createTextNode(`${text}\n`), place.line, place.col, place.length));
    }
    pre.append(code);
  }

  private inlines(parent: HTMLElement, inlines: Inline[], urlOf: UrlOf): void {
    for (const inline of inlines) {
      switch (inline[0]) {
        case "t":
          this.text(parent, inline[1], inline[2], inline[3]);
          break;
        case "em":
        case "strong":
        case "del":
        case "code": {
          const made = el(inline[0]);
          this.inlines(made, inline[1], urlOf);
          parent.append(made);
          break;
        }
        case "a": {
          // Not an anchor with an address: nothing in a file is ever navigated to (PREVIEW 6).
          const link = el("span", "rig-preview-link");
          link.dataset["href"] = inline[1];
          link.title = inline[2] ? `${inline[2]}\n${inline[1]}` : inline[1];
          this.inlines(link, inline[3], urlOf);
          parent.append(link);
          break;
        }
        case "img":
          parent.append(this.picture(inline, urlOf));
          break;
        case "br":
          parent.append(el("br"));
          break;
      }
    }
  }

  private picture(inline: Extract<Inline, ["img", ...unknown[]]>, urlOf: UrlOf): HTMLElement {
    const [, source, description, title, line, col, resource, version] = inline;
    const url = resource === null || resource === undefined ? null : urlOf(resource, version);
    if (url === null) {
      // Somewhere else, or not a picture: what it was to show is said in words (PREVIEW P10).
      const missing = el("span", "rig-preview-missing");
      missing.textContent = description || source;
      missing.title = `Not shown: ${source}`;
      return this.remember(missing, line, col, 0);
    }
    const image = el("img");
    image.alt = description;
    if (title) image.title = title;
    image.draggable = false;
    // When it arrives the heights change: what was scrolled to is scrolled to again.
    const settle = (): void => {
      if (this.pinned) this.reveal(this.pinned.line, this.pinned.offset, this.pinned.align, this.pinned.y, false);
      this.queueReport();
    };
    image.addEventListener("load", settle);
    image.addEventListener("error", () => {
      image.classList.add("rig-preview-broken");
      settle();
    });
    image.src = url;
    return this.remember(image, line, col, 0);
  }
}
