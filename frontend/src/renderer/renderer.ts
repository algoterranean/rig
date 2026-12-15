// The renderer's entry point: connect, attach, apply redraw, render, acknowledge,
// send input and answer geometry requests.

import { Chrome } from "./chrome.ts";
import { FaceSheet } from "./faces.ts";
import { overBudget, Perf } from "./perf.ts";
import { applyTheme, themeVariables } from "./theme.ts";
import type { FileEntry } from "./filetree.ts";
import { Workbench } from "./workbench.ts";
import type { Position } from "./geometry.ts";
import { Input } from "./input.ts";
import { type Layout, MainArea } from "./layout.ts";
import { FrameModel, type RedrawEvent, type Run, type ViewModel } from "./model.ts";
import { Mouse } from "./mouse.ts";
import { type Json, RemoteError, Rpc } from "./protocol.ts";
import { ViewElement } from "./view.ts";
import { zoomFactor } from "../main/scale.ts";
import { KeyMenuView } from "./keymenu.ts";
import { SettingsView } from "./settings.ts";
import { MediaOverlay } from "./mediaoverlay.ts";
import { switchesOf, switchesPrefix } from "./searchbox.ts";

const PROTOCOL = 1;
const SEARCH_PLACE = "search";
// A list to choose from with a preview of the highlighted item beside it (KILLRING 7.2).
const CHOOSER_PLACE = "chooser";
const NO_SUCH_FRAME = -32002;

interface ConnectState {
  live: boolean; // the connection the previous page used is still open
  frame: number | null;
  token: string | null;
}

interface Host {
  send(line: string): void;
  onLine(callback: (line: string) => void): void;
  onConnect(callback: (state: ConnectState) => void): void;
  onStatus(callback: (text: string) => void): void;
  attached(frame: number, token: string): void;
  ready(): void;
  clipboardRead(which: string): Promise<string>;
  clipboardWrite(which: string, text: string): void;
  clipboardReadAs(which: string, formats: string[]): Promise<unknown>;
  setMenu(items: unknown): void;
  onMenuCommand(callback: (command: string) => void): void;
  openFrame(options: unknown): void;
  setScale(percent: unknown): void;
  pathsOf(files: File[]): string[];
  chooseDirectory(): Promise<string | null>;
  chooseFiles(title: string): Promise<string[] | null>;
  contextMenu(items: { id: string; label: string; key?: string; enabled?: boolean; separator?: boolean }[]): Promise<string | null>;
  reveal(path: string): void;
  bell(): void;
  platform: string;
}

declare global {
  interface Window {
    rigHost: Host;
    rigDebug: Record<string, unknown>;
  }
}

const host = window.rigHost;
const root = document.getElementById("root") as HTMLDivElement;
const rpc = new Rpc((line) => host.send(line));
const faces = new FaceSheet(document);
const perf = new Perf();
const chrome = new Chrome();
// Views and regions are labelled, and messages announced (FRONTEND 1): enough
// to find one's way with a screen reader, not a full treatment.
root.setAttribute("role", "application");
root.setAttribute("aria-label", "Rig");
let batchSinceRender = false;
let frame = new FrameModel();
// The element for each view the frame has, by the model object it draws.
const elements = new Map<ViewModel, ViewElement>();
let mainElement: ViewElement | null = null;
// Views embedded in the text of another view (FRONTEND 5.6), and those that have been measured.
const inlineElements = new Set<ViewElement>();
const mounted = new WeakSet<ViewElement>();
let generation = 0; // goes up when the view elements are all replaced
let sentMenu: unknown = null;
const blobUrls = new Map<number, string>();
let renderQueued = false;
let pendingAcks: number[] = [];
let batches = 0;
let renders = 0;
let attachedFrame: number | null = null;
let attaches = 0;
let statusEl: HTMLDivElement | null = null;
let shownMessage: { text: string; kind: string } | null = null;
let rungBells = 0; // how many of the engine's bells have been rung here

const mac = /Mac|iPhone|iPad/.test(navigator.platform);
const input = new Input(root, rpc, { mac, optionIsMeta: true }, () => focusedElement(), (ms) => perf.key(ms));

const workspace = new MainArea({
  viewRoot: (id) => {
    const model = frame.views.get(id);
    return model ? elementFor(model, false).root : null;
  },
  // The engine is the authority: say what was asked and wait for its `layout`.
  panelAction: (panel, action, arg) => {
    void rpc.call("ui.panel", panel, action, arg ?? null).catch((error: unknown) => console.error(error));
  },
  splitResized: (split, ratios) => {
    void rpc.call("view.split_resized", split, ratios).catch((error: unknown) => console.error(error));
  },
  tabsOf: (view) => frame.views.get(view)?.info.tabs,
  tabAction: (view, action, index, to) => {
    rpc.notify("ui.tab", view, action, index, to ?? null);
  },
  positionRect: (view, line, offset) => {
    const model = frame.views.get(view);
    const element = model ? elements.get(model) : undefined;
    const caret = element?.geometry.caret(line, offset);
    return caret ? new DOMRect(caret.left, caret.top, caret.width, caret.bottom - caret.top) : null;
  },
});
chrome.main.prepend(workspace.root, workspace.floatingLayer);

// The frame around the main area (WORKSPACE 5).  A click there is a command
// for the engine; it is sent as a notification, since one that asks the user
// something does not answer until they have.
chrome.onCommand = (name) => rpc.notify("engine.call", name, []);
const workbench = new Workbench(root, chrome.main, chrome.strip, {
  command: (name, args = []) => rpc.notify("engine.call", name, args),
  statusItem: (side, index) => rpc.notify("ui.status", side, index),
  refocus: () => root.focus({ preventScroll: true }),
  region: (name, shown, width) => rpc.notify("ui.region", name, shown, width),
  chooseDirectory: () => host.chooseDirectory(),
  contextMenu: (items) => host.contextMenu(items),
  reveal: (path) => host.reveal(path),
  folders: (workspace, open) => rpc.notify("ui.folders", workspace, open),
  gitFolded: (workspace, sections) => rpc.notify("ui.git_folded", workspace, sections),
  outline: (index, name) => rpc.notify("ui.outline", index, name),
  gitUnfolded: (workspace, files) => rpc.notify("ui.git_unfolded", workspace, files),
  pullsFolded: (workspace, folded) => rpc.notify("ui.pulls_folded", workspace, folded),
  detailsSplit: (workspace, shares) => rpc.notify("ui.details_split", workspace, shares),
  prompting: () => chrome.promptShown,
  listFiles: (workspace, directory) => rpc.call("files.list", workspace, directory) as unknown as Promise<FileEntry[]>,
  ownTitleBar: host.platform === "darwin",
});

// The settings view, over the main area while the engine has it open (doc/SETTINGS.md 5).
const settingsView = new SettingsView({
  set: (scope, name, value) => rpc.call("settings.set", scope, name, value as Json),
  unset: (scope, name) => rpc.call("settings.unset", scope, name),
  command: (name, args = []) => rpc.notify("engine.call", name, args),
  refocus: () => root.focus({ preventScroll: true }),
  prompting: () => frame.minibuffers.size > 0,
});
chrome.main.append(settingsView.root);

// The key menu, floating over the main area like the palette while one is open
// (doc/KEYMENUS.md 6).  A click on an item is that item's keys.
const keyMenuView = new KeyMenuView((keys) => {
  for (const key of keys) rpc.notify("input.key", key);
});
chrome.main.append(keyMenuView.root);
// A picture or a PDF shown enlarged, in front of everything (doc/ACP.md 10.10, I6).
const mediaOverlay = new MediaOverlay();
document.body.append(mediaOverlay.root);

ViewElement.onUserScroll = () => {
  perf.scrolled = true;
};
ViewElement.host = {
  mediaUrl: (id, version) => {
    const resource = frame.resources.get(id);
    if (!resource || typeof resource.source["path"] !== "string" || attachedFrame === null) return null;
    // Through the main process, which serves only what the engine defined for
    // this frame (FRONTEND 9).  The version makes a file written again another address.
    return `rig-resource://frame-${attachedFrame}/${id}?v=${encodeURIComponent(version)}`;
  },
  previewSeen: (view, first, last) => rpc.notify("preview.viewport", view, first, Math.min(last, 2 ** 31 - 1)),
  gridSized: (view, cols, rows) => rpc.notify("view.grid", view, cols, rows),
  wheel: (view, button, line, offset) => rpc.notify("input.mouse", button, "press", 1, "", view, "text", line, offset),
  command: (name, args) => rpc.notify("engine.call", name, args),
  resourceUrl: (id) => {
    const resource = frame.resources.get(id);
    if (!resource || resource.kind !== "image") return null;
    // A file is fetched through the main process, which serves only what the
    // engine defined for this frame (FRONTEND 9).
    if (typeof resource.source["path"] === "string") return attachedFrame === null ? null : `rig-resource://frame-${attachedFrame}/${id}`;
    const data = resource.source["data"];
    const mime = resource.source["mime"];
    if (typeof data !== "string" || typeof mime !== "string" || !/^image\/[a-z0-9.+-]+$/i.test(mime)) return null;
    let url = blobUrls.get(id);
    if (!url) {
      try {
        const bytes = Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
        url = URL.createObjectURL(new Blob([bytes], { type: mime }));
        blobUrls.set(id, url);
      } catch {
        return null;
      }
    }
    return url;
  },
  inlineRoot: (id, lines) => {
    const model = frame.views.get(id);
    if (!model) return null;
    const element = elementFor(model, true);
    element.minLines = lines ? lines[0] : 1;
    element.maxLines = lines ? Math.max(lines[0], lines[1]) : 1;
    inlineElements.add(element);
    return element.root;
  },
  resized: () => queueRender(),
};

/** Show the picture or the PDF RESOURCE, called NAME, enlarged (`media.enlarge`). */
function showEnlarged(resource: number, name: string): void {
  const defined = frame.resources.get(resource);
  const kind = defined?.kind === "pdf" ? "pdf" : "image";
  const host = ViewElement.host;
  const url = kind === "pdf" ? (host?.mediaUrl(resource, "0") ?? null) : (host?.resourceUrl(resource) ?? null);
  const mime = typeof defined?.source["mime"] === "string" ? defined.source["mime"] : "";
  mediaOverlay.show({ kind, resource, mime, name: name || (kind === "pdf" ? "PDF" : "Picture"), size: null, version: "0" }, url);
}

function viewOf(target: Element): ViewElement | null {
  let root = target.closest(".rig-view");
  if (!root) return null;
  // The border of an embedded field, the room around what is typed in it and
  // its row of information are the field's, and not the text's that it is in.
  const field = target.closest(".rig-inline-minibuffer");
  if (field && root.contains(field)) root = field.querySelector(":scope > .rig-view") ?? root;
  for (const element of elements.values()) if (element.root === root) return element;
  return null;
}

const mouse = new Mouse(root, rpc, {
  viewOf,
  pathsOf: (files) => host.pathsOf(files),
  middlePaste: () => {
    // The click has put the cursor there; now what was selected, or copied, goes in.
    void host.clipboardRead("primary").then((text) => {
      if (text.length > 0) rpc.notify("input.paste", text, "primary");
    });
  },
});

function focusedElement(): ViewElement | null {
  const model = frame.focus !== null ? frame.views.get(frame.focus) : undefined;
  return (model ? elements.get(model) : undefined) ?? mainElement;
}

function status(text: string | null): void {
  statusEl?.remove();
  statusEl = null;
  if (text === null) return;
  statusEl = document.createElement("div");
  statusEl.className = "rig-status";
  statusEl.textContent = text;
  chrome.main.prepend(statusEl);
}

function elementFor(model: ViewModel, mini: boolean): ViewElement {
  let element = elements.get(model);
  if (!element) {
    const id = model.id;
    element = new ViewElement(model, frame, (viewport) => rpc.notify("view.viewport", id, ...viewport), queueRender, mini);
    elements.set(model, element);
  }
  return element;
}

function runsText(runs: unknown): string {
  return Array.isArray(runs) ? (runs as Run[]).map((run) => (typeof run[1] === "string" ? run[1] : "")).join("") : "";
}

/** Create, place and remove view elements to match the model. */
function syncViews(): void {
  const live = new Set<ViewModel>();
  // The main area and the panels.
  const before = new Map<ViewElement, Element | null>();
  for (const element of elements.values()) before.set(element, element.root.parentElement);
  for (const id of workspace.update(frame.layout as Layout | null, generation)) {
    const model = frame.views.get(id);
    if (model) live.add(model);
  }
  workspace.syncTabs();
  const main = frame.mainView;
  mainElement = (main ? elements.get(main) : undefined) ?? null;
  if (mainElement) status(null);
  // The prompt: the minibuffer the engine put in the prompt area.
  let prompt: ViewElement | null = null;
  let search: ViewElement | null = null;
  let label = "";
  for (const [id, shown] of frame.minibuffers) {
    const model = frame.views.get(id);
    if (!model) continue;
    if (shown.host["kind"] === "place" && shown.host["name"] === SEARCH_PLACE) {
      // The one named place this frontend offers: the search box.
      live.add(model);
      search = elementFor(model, true);
      chrome.setSearch(runsText(shown.options["label"]), search.root, switchesOf(shown.options));
      continue;
    }
    const chooser = shown.host["kind"] === "place" && shown.host["name"] === CHOOSER_PLACE;
    if (shown.host["kind"] !== "prompt" && !chooser) continue;
    live.add(model);
    prompt = elementFor(model, true);
    prompt.minLines = Number(shown.options["min_lines"] ?? 1);
    prompt.maxLines = shown.options["multiline"] ? Number(shown.options["max_lines"] ?? 10) : 1;
    // A prompt has no buttons for its switches: the ones that are on are named.
    label = switchesPrefix(switchesOf(shown.options)) + runsText(shown.options["label"]);
    // The chooser is the prompt with a second view beside its list: the
    // whole of whatever is highlighted.
    const previewModel = chooser ? frame.views.get(Number(shown.options["preview"])) : undefined;
    let preview: ViewElement | null = null;
    if (previewModel) {
      live.add(previewModel);
      preview = elementFor(previewModel, false);
    }
    // A prompt may be drawn just above a view on screen: the questions of an
    // agent's form, above the input cell of its conversation (doc/ACP.md 26.3).
    const anchorId = shown.options["anchor"];
    const anchorModel = typeof anchorId === "number" ? frame.views.get(anchorId) : undefined;
    const anchorElement = anchorModel ? elements.get(anchorModel) : undefined;
    const anchorRoot = anchorElement?.root.isConnected ? (anchorElement.root.closest<HTMLElement>(".rig-inline-minibuffer") ?? anchorElement.root) : null;
    chrome.setPrompt(label, prompt.root, preview ? preview.root : null, anchorRoot);
  }
  if (!prompt) chrome.setPrompt(null, null);
  if (!search) chrome.setSearch(null, null);
  // A minibuffer embedded in a line lives as long as that line is in the page.
  for (const element of inlineElements) {
    if (element.root.isConnected && frame.views.get(element.model.id) === element.model) live.add(element.model);
    else inlineElements.delete(element);
  }
  for (const [model, element] of elements) {
    if (!live.has(model)) {
      element.destroy();
      elements.delete(model);
      if (mainElement === element) mainElement = null;
      continue;
    }
    if (!element.root.isConnected) continue;
    if (!mounted.has(element)) {
      mounted.add(element);
      element.mounted();
    } else if (before.get(element) !== element.root.parentElement) {
      element.reparented();
    }
  }
  const popup = frame.popup;
  const promptModel = prompt ? prompt.model : null;
  chrome.setPopup(popup && promptModel && popup.view === promptModel.id ? popup.items : null, popup?.selected ?? 0);
}

/**
 * Show the engine's list at its place in a view's text, when it is not the
 * list of a prompt (doc/TYPING.md 4.3).  The view has been drawn by now, so
 * the place can be measured.
 */
function placeAnchoredPopup(): void {
  const popup = frame.popup;
  const model = popup && !frame.minibuffers.has(popup.view) ? frame.views.get(popup.view) : undefined;
  const element = model ? elements.get(model) : undefined;
  const caret = popup && element?.root.isConnected ? element.geometry.caret(popup.line, popup.offset) : null;
  chrome.setAnchoredPopup(caret && popup ? popup.items : null, popup?.selected ?? 0, caret, caret && popup ? popup.doc : "");
}

function render(): void {
  const began = performance.now();
  const hadBatch = batchSinceRender;
  batchSinceRender = false;
  renderQueued = false;
  renders += 1;
  syncViews();
  const focused = focusedElement();
  for (const element of elements.values()) {
    element.focused = element === focused;
    if (element.root.isConnected) element.render();
  }
  // A line just drawn may have embedded a minibuffer: measure and draw it now.
  for (const element of inlineElements) {
    if (element.root.isConnected && !mounted.has(element)) {
      mounted.add(element);
      element.mounted();
      element.focused = element === focusedElement();
      element.render();
    }
  }
  workspace.placeFloating();
  chrome.placePrompt();
  placeAnchoredPopup();
  if (frame.menu !== sentMenu) {
    // The application menu is the main process's to build (FRONTEND 8.4).
    sentMenu = frame.menu;
    host.setMenu(frame.menu);
  }
  if (frame.message && frame.message !== shownMessage) {
    shownMessage = frame.message;
    chrome.setMessage(frame.message.text, frame.message.kind, frame.message.buttons);
  }
  chrome.setKeys(frame.keys);
  workbench.update(frame);
  if (frame.bells !== rungBells) {
    // The engine rang: a flash where a message is read, and the system's sound.
    rungBells = frame.bells;
    workbench.flash();
    host.bell();
  }
  for (const asked of frame.pendingMediaShown.splice(0)) showEnlarged(asked.resource, asked.name);
  settingsView.update(frame.settings);
  keyMenuView.update(frame.keymenu);
  input.cursorMoved();
  if (document.title !== frame.title && frame.title) document.title = frame.title;
  // Have the style and layout work done now, so that it is counted here and
  // not in whatever script happens to ask a question next.
  void root.offsetHeight;
  perf.rendered(performance.now() - began, hadBatch);
  const acks = pendingAcks;
  pendingAcks = [];
  if (acks.length === 0) return;
  const send = () => {
    for (const seq of acks) rpc.notify("view.ack", seq);
  };
  // Acknowledge once the frame has been painted; at once if nothing is painting.
  if (document.visibilityState === "hidden") send();
  else requestAnimationFrame(send);
}

function queueRender(): void {
  if (renderQueued) return;
  renderQueued = true;
  if (document.visibilityState === "hidden") queueMicrotask(render);
  else requestAnimationFrame(render);
}

rpc.onNotification("redraw", (events) => {
  const began = performance.now();
  batches += 1;
  const before = frame.resets;
  let restyled = false;
  // Faces go to the stylesheet as they are defined.
  for (const event of events as unknown as RedrawEvent[]) {
    if (event[0] === "reset") {
      faces.clear();
      ViewElement.styleVersion += 1;
      restyled = true;
    } else if (event[0] === "face_define") {
      faces.define(event[1] as number, event[2] as Record<string, unknown>);
      ViewElement.styleVersion += 1; // sizes may have changed: views measure again
      restyled = true;
    } else if (event[0] === "ui_faces") {
      restyled = true;
    }
  }
  try {
    pendingAcks.push(...frame.apply(events as unknown as RedrawEvent[]));
  } catch (error) {
    // Something the frontend could not apply: ask for everything again.
    console.error(error);
    void rpc.call("ui.resync");
    return;
  }
  for (const id of frame.forgotten.splice(0)) {
    const url = blobUrls.get(id);
    if (url) URL.revokeObjectURL(url);
    blobUrls.delete(id);
  }
  if (frame.resets !== before) {
    // The views were replaced: their elements go too.
    dropElements();
  }
  for (const element of elements.values()) element.batchApplied();
  // What is drawn around the text takes its colours from the theme too.
  if (restyled) applyTheme(document.documentElement, themeVariables(frame.faces, frame.uiFaces));
  batchSinceRender = true;
  perf.applied(performance.now() - began);
  queueRender();
});

// -- geometry requests (ENGINE 4.4, FRONTEND 7) ------------------------------

/** Run a geometry request against a view whose DOM is up to date with the model. */
async function withView<T>(id: Json, body: (view: ViewElement) => Promise<T>): Promise<T> {
  // The engine sent any pending update first, and it has been applied to the
  // model; put it in the DOM before measuring anything.
  if (renderQueued) render();
  const model = frame.views.get(id as number);
  const element = model ? elements.get(model) : undefined;
  if (!element) throw new Error(`no such view: ${String(id)}`);
  try {
    return await body(element);
  } finally {
    element.endGeometry();
    queueRender();
  }
}

rpc.onRequest("layout.move", async (view, positions, unit, count) => {
  const began = performance.now();
  const places = positions as unknown as Position[];
  const answer = await withView(view, (v) => v.geometry.move(places, unit as string, count as number));
  perf.add("move", (performance.now() - began) / Math.max(1, places.length));
  return answer;
});
rpc.onRequest("layout.scroll", (view, position, count) =>
  withView(view, (v) => v.geometry.scroll(position as unknown as Position, count as number)),
);
rpc.onRequest("layout.line_edge", (view, line, offset, which) =>
  withView(view, (v) => v.geometry.lineEdge(line as number, offset as number, which as string)),
);
rpc.onRequest("layout.rect", (view, line, offset) => withView(view, (v) => v.geometry.rect(line as number, offset as number)));
rpc.onRequest("layout.viewport", (view) => withView(view, (v) => Promise.resolve(v.viewportInfo())));

// -- what only the main process can do (FRONTEND 8.4, 10) --------------------------

// A menu at the pointer that the engine asks for, such as a link's in a
// conversation or a tab's: its items are an id and a label, with the key that
// runs the same command and whether it can be chosen now, or a line between
// groups.  The answer is the id of the one chosen, or null.
rpc.onRequest("ui.context_menu", (items) => {
  type Item = { id: string; label: string; key?: string; enabled?: boolean; separator?: boolean };
  const offered: Item[] = Array.isArray(items)
    ? (items as unknown[]).flatMap((item): Item[] => {
        const { id, label, key, enabled, separator } = (item ?? {}) as Record<string, unknown>;
        if (separator === true) return [{ id: "", label: "", separator: true }];
        if (typeof id !== "string" || typeof label !== "string") return [];
        return [{ id, label, ...(typeof key === "string" ? { key } : {}), ...(enabled === false ? { enabled: false } : {}) }];
      })
    : [];
  return offered.some((item) => !item.separator) ? host.contextMenu(offered) : Promise.resolve(null);
});

rpc.onNotification("clipboard.set", (which, content) => {
  const text = (content as { text?: Json } | null)?.text;
  if (typeof text === "string") host.clipboardWrite(typeof which === "string" ? which : "clipboard", text);
});
rpc.onRequest("clipboard.get", async (which, formats) => {
  const board = typeof which === "string" ? which : "clipboard";
  const wanted = Array.isArray(formats) ? formats.filter((f): f is string => typeof f === "string") : ["text"];
  // Only text, as almost every paste asks for: the main process need not look for more.
  if (wanted.every((f) => f === "text")) return { text: await host.clipboardRead(board) };
  return (await host.clipboardReadAs(board, wanted)) as Json;
});
// The system's dialog of files, for what an agent's prompt attaches (doc/ACP.md AT2).
rpc.onRequest("ui.choose_files", async (options) => {
  const title = (options as { title?: Json } | null)?.title;
  return await host.chooseFiles(typeof title === "string" ? title : "Attach files");
});
rpc.onNotification("ui.open_frame", (options) => host.openFrame(options ?? {}));
// The scale of everything (FRONTEND 8.5).  The main process zooms the page:
// nothing here changes size in the page's own units, and the page is told of
// the zoom as a change of its width and height.
// The page is given the factor too (`--rig-scale`), for the few lengths that are
// the window's and not the page's: the room for the window's own buttons.
rpc.onNotification("ui.scale", (percent) => {
  const factor = zoomFactor(percent);
  if (factor === null) return;
  document.documentElement.style.setProperty("--rig-scale", String(factor));
  host.setScale(percent);
});
// `view.focus_files`, `view.focus_git`: the keyboard goes to the file tree or
// the git panel until it gives it back.
rpc.onNotification("ui.focus", (what) => {
  if (what === "files") workbench.focusFiles();
  if (what === "git") workbench.focusGit();
  if (what === "pulls") workbench.focusPulls();
  if (what === "outline") workbench.focusOutline();
  if (what === "linear") workbench.focusLinear();
});
// `view.fold_outline_rows`: the rows at the top of the outline fold, or unfold.
rpc.onNotification("ui.fold_outline_rows", () => workbench.outline.foldTopRows());
// While the file tree or the git panel has the keyboard, bare keys are its own.
input.intercept = (event) => {
  if (mediaOverlay.key(event)) return true;
  const settingsKey = settingsView.key(event);
  if (settingsKey !== false) return settingsKey;
  return workbench.git.key(event) || workbench.pulls.key(event) || workbench.linear.key(event) || workbench.files.key(event) || workbench.outline.key(event);
};
// A press of the mouse anywhere is the end of both.  (A click in either
// gives it the keyboard again: that comes after the press.)
window.addEventListener(
  "mousedown",
  () => {
    workbench.files.setActive(false);
    workbench.git.setActive(false);
    workbench.pulls.setActive(false);
    workbench.linear.setActive(false);
    workbench.outline.setActive(false);
  },
  true,
);
host.onMenuCommand((command) => {
  if (command === "yank") {
    // The menu's Paste: what is on the clipboard, sent as a paste.
    void host.clipboardRead("clipboard").then((text) => rpc.notify("input.paste", text, "clipboard"));
    return;
  }
  void rpc.call("engine.call", command, []).catch((error: unknown) => console.error(error));
});

// -- attaching -------------------------------------------------------------------

/** Throw away every view element: the views they drew have been replaced. */
function dropElements(): void {
  for (const element of elements.values()) element.destroy();
  elements.clear();
  inlineElements.clear();
  mainElement = null;
  generation += 1;
  for (const url of blobUrls.values()) URL.revokeObjectURL(url);
  blobUrls.clear();
}

// Whether the system is set to dark or to light (doc/THEMES.md T15): said to
// the engine once attached and whenever it changes, for a theme that follows
// it.  The media query is the system's setting, whatever `color-scheme` the
// page itself has been given by the theme.
const systemIsDark = window.matchMedia("(prefers-color-scheme: dark)");

function tellAppearance(): void {
  if (attachedFrame !== null) rpc.notify("ui.appearance", systemIsDark.matches ? "dark" : "light");
}

systemIsDark.addEventListener("change", tellAppearance);

async function attach(state: ConnectState): Promise<void> {
  rpc.abandon("reconnected");
  dropElements();
  attaches += 1;
  frame = new FrameModel();
  faces.clear();
  pendingAcks = [];
  if (state.live && state.frame !== null) {
    // The page was reloaded but the connection, and so the frame, survived.
    attachedFrame = state.frame;
    await rpc.call("ui.resync");
    tellAppearance();
    return;
  }
  // "panels": this frontend draws window splits and panels (ENGINE 8.5).
  // "places": the parts of the window a minibuffer can be shown in besides the prompt (ENGINE 7.5).
  const options: { [key: string]: Json } = { protocol: PROTOCOL, capabilities: ["panels", "workbench", "scale", "preview", "context_menu", "typeset", "choose_files", "show_media"], places: [SEARCH_PLACE, CHOOSER_PLACE] };
  let reply: Json;
  try {
    if (state.frame !== null && state.token !== null) {
      reply = await rpc.call("ui.attach", { ...options, frame: state.frame, token: state.token });
    } else {
      reply = await rpc.call("ui.attach", options);
    }
  } catch (error) {
    if (error instanceof RemoteError && error.code === NO_SUCH_FRAME) {
      reply = await rpc.call("ui.attach", options); // it expired: start afresh
    } else {
      status(`Could not attach to the engine: ${String(error)}`);
      return;
    }
  }
  const info = reply as { frame: number; token: string };
  attachedFrame = info.frame;
  host.attached(info.frame, info.token);
  tellAppearance();
}

host.onLine((line) => rpc.handleLine(line));
host.onStatus((text) => status(text));
host.onConnect((state) => void attach(state));
new ResizeObserver(() => queueRender()).observe(root);
// A change of scale is a change of the device's pixels to one of the page's.
// Text is laid out to whole device pixels, so a character's width and a
// line's height may not be quite what they were: views measure again.
let pixelRatio = window.devicePixelRatio;
window.addEventListener("resize", () => {
  if (window.devicePixelRatio === pixelRatio) return;
  pixelRatio = window.devicePixelRatio;
  ViewElement.styleVersion += 1;
  queueRender();
});
document.addEventListener("visibilitychange", () => queueRender());

// -- for tests and diagnostics -----------------------------------------------------

const frames = (count = 2) =>
  new Promise<void>((resolve) => {
    const step = (left: number) => (left <= 0 ? resolve() : requestAnimationFrame(() => step(left - 1)));
    step(count);
  });

window.rigDebug = {
  /** Timings of the renderer's work since `perfReset`, and which are over budget. */
  perf: (scale = 1) => ({ summary: perf.summary(), over: overBudget(perf.summary(), scale as number) }),
  perfReset: () => perf.reset(),
  /** A number that grows whenever a line is sent or received or the page is drawn. */
  activity: () => rpc.traffic + renders,
  snapshot: () => ({
    frame: attachedFrame,
    batches,
    renders,
    resets: frame.resets,
    faces: frame.faces.size,
    focus: frame.focus,
    mainView: mainElement?.model.id ?? null,
    view: mainElement?.snapshot() ?? null,
    selections: mainElement?.model.selections ?? [],
    chrome: chrome.snapshot(),
    workbench: workbench.snapshot(),
    input: { keys: input.keysSent, texts: input.textsSent, editContext: input.hasEditContext },
    activeIsRoot: document.activeElement === root,
    attaches,
    mouse: { sent: mouse.sent, drops: mouse.drops },
    layoutRebuilds: workspace.rebuilds,
  }),
  /** The arrangement as drawn: every view on show with its rectangle, and the panels. */
  arrangement: () => {
    const rect = (el: Element) => {
      const r = el.getBoundingClientRect();
      return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)];
    };
    return {
      views: [...elements.values()]
        .filter((e) => e.root.isConnected)
        .map((e) => ({
          id: e.model.id,
          name: e.model.info.name ?? "",
          rect: rect(e.root),
          focused: e.root.classList.contains("rig-focused"),
          modeline: e.snapshot()["modeline"],
          tabs: workspace.tabsDrawn(e.model.id),
          inPanel: e.root.closest(".rig-panel")?.getAttribute("data-name") ?? null,
          inline: e.root.closest(".rig-inline-minibuffer") !== null,
          // The text of its lines, without the gutter.
          text: [...e.root.querySelectorAll(":scope > .rig-scroller > .rig-lines > .rig-line > .rig-content")].map((c) => c.textContent).join("\n"),
        })),
      panels: [...document.querySelectorAll<HTMLElement>(".rig-panel")].map((p) => ({
        id: Number(p.dataset["panel"]),
        name: p.dataset["name"],
        floating: p.classList.contains("rig-floating"),
        rect: rect(p),
        tabs: [...p.querySelectorAll(".rig-tab-title")].map((t) => t.textContent),
        active: p.querySelector(".rig-tab-active .rig-tab-title")?.textContent ?? null,
      })),
      dividers: [...document.querySelectorAll(".rig-divider")].map(rect),
      workspace: rect(workspace.root),
    };
  },
  /** The view showing the buffer of this name, as `snapshot().view` describes the main one. */
  viewNamed: (name: string) => {
    for (const element of elements.values()) if (element.model.info.name === name && element.root.isConnected) return element.snapshot();
    return null;
  },
  /** Where a position is on screen, in client coordinates: for aiming the mouse in tests. */
  pointAt: (view: number, line: number, offset: number) => {
    const model = frame.views.get(view);
    const caret = model ? elements.get(model)?.geometry.caret(line, offset) : null;
    return caret ? { x: caret.left + 1, y: (caret.top + caret.bottom) / 2, width: caret.width } : null;
  },
  images: () =>
    [...document.querySelectorAll<HTMLImageElement>("img.rig-image, img.rig-gutter-image")].map((img) => ({
      src: img.src,
      complete: img.complete,
      naturalWidth: img.naturalWidth,
      width: Math.round(img.getBoundingClientRect().width),
      alt: img.alt,
    })),
  metrics: () => mainElement?.metrics() ?? null,
  coverage: () => mainElement?.coverage() ?? null,
  lineY: (line: number) => mainElement?.lineY(line) ?? null,
  /** The primary cursor's position relative to the left edge of its line's text. */
  cursorX: () => {
    const view = mainElement;
    const selection = view?.model.selections[view.model.primary];
    if (!view || !selection) return null;
    const caret = view.geometry.caret(selection[2], selection[3]);
    const content = view.lineElement(selection[2])?.querySelector(".rig-content")?.getBoundingClientRect();
    return caret && content ? { x: caret.left - content.left, line: selection[2], offset: selection[3], height: caret.bottom - caret.top } : null;
  },
  setCursorAnimation: (on: boolean) => {
    ViewElement.cursorAnimation = on;
  },
  scrollTo: (y: number) => {
    if (mainElement) mainElement.scroller.scrollTop = y;
  },
  scrollBy: (dy: number) => {
    if (mainElement) mainElement.scroller.scrollTop += dy;
  },
  /**
   * Scroll by `step` pixels every frame for `steps` frames, entirely inside the
   * page so nothing but the frame clock paces it.  Each record describes what
   * the previous frame left on screen.
   */
  scrollRun: (step: number, steps: number) =>
    new Promise((resolve) => {
      const records: { missingModel: number; missingDom: number; blank: number }[] = [];
      const started = performance.now();
      const tick = () => {
        const view = mainElement;
        if (!view) return resolve({ error: "no view" });
        if (records.length > 0 || steps === 0) records.push(view.coverage());
        else records.push({ missingModel: 0, missingDom: 0, blank: 0 });
        if (records.length > steps) {
          const bad = records.map((r) => r.missingDom > 0 || r.blank > 1);
          let longest = 0;
          let run = 0;
          for (const b of bad) {
            run = b ? run + 1 : 0;
            longest = Math.max(longest, run);
          }
          const ms = performance.now() - started;
          return resolve({
            step,
            steps,
            ms: Math.round(ms),
            pxPerSecond: Math.round((step * steps * 1000) / ms),
            badFrames: bad.filter(Boolean).length,
            longestRun: longest,
            worstBlank: Math.max(...records.map((r) => r.blank)),
            worstMissing: Math.max(...records.map((r) => r.missingDom)),
          });
        }
        view.scroller.scrollTop += step;
        requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    }),
  /**
   * Scroll by `step` pixels every frame and check that the text moves by exactly
   * that much: corrections to estimated heights must not show as jumps.
   */
  steadyRun: (step: number, steps: number) =>
    new Promise((resolve) => {
      let anchor: number | null = null;
      let expected: number | null = null;
      let worst = 0;
      let measured = 0;
      const tick = (left: number) => {
        const view = mainElement;
        if (!view) return resolve({ error: "no view" });
        if (anchor !== null && expected !== null) {
          const y = view.lineY(anchor);
          if (y !== null) {
            worst = Math.max(worst, Math.abs(y - expected));
            measured += 1;
          }
        }
        if (left <= 0) return resolve({ step, steps, measured, worstJump: Math.round(worst * 100) / 100 });
        const snap = view.snapshot() as { visible: [number, number] };
        anchor = Math.round((snap.visible[0] + snap.visible[1]) / 2);
        const before = view.lineY(anchor);
        const top = view.scroller.scrollTop;
        view.scroller.scrollTop += step;
        const moved = view.scroller.scrollTop - top; // less than `step` at either end
        expected = before === null ? null : before - moved;
        requestAnimationFrame(() => requestAnimationFrame(() => tick(left - 1)));
      };
      requestAnimationFrame(() => tick(steps));
    }),
  frames,
};

status("Connecting to the engine…");
host.ready();
