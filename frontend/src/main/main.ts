// The Electron main process: one engine per app instance, one connection per window.
// It also holds what a sandboxed page may not: the clipboard, native menus and
// dialogs, and the files behind image resources (FRONTEND 3, 8.4, 9, 10).

import { app, BrowserWindow, clipboard, dialog, ipcMain, Menu, nativeTheme, net as electronNet, protocol, screen, shell as systemShell, type WebContents } from "electron";
import { createReadStream, existsSync, mkdtempSync } from "node:fs";
import { stat } from "node:fs/promises";
import { Readable } from "node:stream";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { Control, type Engine, LineSocket, startEngine } from "./engine.ts";
import { type EngineMenuItem, install as installMenu } from "./menu.ts";
import { contextMenuTemplate } from "./menuitems.ts";
import { DEFAULT as DEFAULT_BOUNDS, fit as fitBounds, read as readBounds, write as writeBounds } from "./bounds.ts";
import { byteRange } from "./range.ts";
import { QuitGuard } from "./closing.ts";
import { zoomFactor } from "./scale.ts";
import { appIconPath, showAppIcon } from "./appicon.ts";
import { ABOUT_HOST, aboutResponse, closeAbout, showAbout } from "./about.ts";
import { runSmoke } from "./smoke.ts";
import { holdsFiles, pathsOfType } from "./clipfiles.ts";

const SCHEME = "rig-app";
const RESOURCES = "rig-resource";
const smoke = process.argv.includes("--smoke");

// The smoke test's engines keep to directories of their own: they neither load
// the configuration of whoever runs the test nor write among their files.
function engineEnvironment(): Record<string, string> {
  if (!smoke) return {};
  const root = mkdtempSync(path.join(os.tmpdir(), "rig-smoke-"));
  return {
    RIG_CONFIG_DIR: path.join(root, "config"),
    RIG_DATA_DIR: path.join(root, "data"),
    RIG_CACHE_DIR: path.join(root, "cache"),
    RIG_META_DIR: path.join(root, "meta"),
    // No language servers but the one that the test brings (doc/LSP.md L16).
    RIG_LSP: "0",
  };
}
const engineEnv = engineEnvironment();

export interface WindowState {
  window: BrowserWindow;
  socket: LineSocket | null;
  frame: number | null;
  token: string | null;
  file: string | null; // to visit once the frame exists
  attachedWaiters: (() => void)[];
  // Files the engine has defined as resources for this window, by id.  Only
  // these are served to the page (FRONTEND 9).
  resources: Map<number, { path: string; mime: string | null }>;
  menu: EngineMenuItem[];
}

/** What the smoke test may look at and poke. */
export interface Shell {
  windows: Map<number, WindowState>;
  engine: () => Engine | null;
  control: () => Control | null;
  appMenu: () => Menu | null;
  /** The About window, opened if it is not open (about.ts). */
  about: () => Promise<BrowserWindow>;
  /** How to answer the "engine has stopped" dialog: true starts a new one. */
  answerEngineGone: ((detail: string) => boolean) | null;
  engineRestarts: number;
  /** How many times an engine has rung the bell (ENGINE 4.3). */
  bells: number;
  lastEngineGoneDetail: string;
  /**
   * How to answer a context menu, in place of showing it: given the items,
   * the id of the one chosen.  A native menu cannot be driven by a test.
   */
  answerContextMenu: ((items: { id: string; label: string }[]) => string | null) | null;
  /** How to answer the dialog of files, in place of showing it: the paths chosen, or null. */
  answerChooseFiles: ((title: string) => string[] | null) | null;
  /**
   * Whether the smoke test wants closing the last window asked about, as it
   * is for a user.  It is not otherwise, so that the test can close windows.
   */
  askBeforeQuit: boolean;
}

let engine: Engine | null = null;
let control: Control | null = null;
let quitting = false;
let restarting = false;
// The question before quitting, about files that are not saved (ENGINE 11.1).
const quitGuard = new QuitGuard();
let appMenu: Menu | null = null;
const windows = new Map<number, WindowState>();
const shell: Shell = {
  windows,
  engine: () => engine,
  control: () => control,
  appMenu: () => appMenu,
  about: () => openAbout(),
  answerEngineGone: null,
  engineRestarts: 0,
  bells: 0,
  lastEngineGoneDetail: "",
  answerContextMenu: null,
  answerChooseFiles: null,
  askBeforeQuit: false,
};

protocol.registerSchemesAsPrivileged([
  { scheme: SCHEME, privileges: { standard: true, secure: true, supportFetchAPI: true } },
  { scheme: RESOURCES, privileges: { standard: true, secure: true } },
]);

function rendererDir(): string {
  return path.join(__dirname, "renderer");
}

function openAbout(): Promise<BrowserWindow> {
  return showAbout({ scheme: SCHEME, rendererDir: rendererDir(), control, hidden: smoke });
}

function repoRoot(): string {
  return path.resolve(app.getAppPath(), "..");
}

function pythonPath(): string {
  const fromEnv = process.env["RIG_PYTHON"];
  if (fromEnv) return fromEnv;
  const venv = path.join(repoRoot(), ".venv", "bin", "python");
  return existsSync(venv) ? venv : "python3";
}

function stateOf(contents: WebContents): WindowState | undefined {
  return windows.get(contents.id);
}

/**
 * A file the engine defined, or the part of it that was asked for.  A film
 * is moved about in by asking for parts, and is not read whole to be played.
 */
async function serveFile(file: string, mime: string | null, range: string | null): Promise<Response> {
  let size: number;
  try {
    const found = await stat(file);
    if (!found.isFile()) return new Response("not found", { status: 404 });
    size = found.size;
  } catch {
    return new Response("not found", { status: 404 });
  }
  const headers: Record<string, string> = { "accept-ranges": "bytes", "x-content-type-options": "nosniff", "cache-control": "no-store" };
  if (mime !== null) headers["content-type"] = mime;
  const body = (options?: { start: number; end: number }) => Readable.toWeb(createReadStream(file, options)) as unknown as ReadableStream;
  if (range === null) {
    return new Response(size === 0 ? null : body(), { status: 200, headers: { ...headers, "content-length": String(size) } });
  }
  const part = byteRange(range, size);
  if (part === null) return new Response(null, { status: 416, headers: { ...headers, "content-range": `bytes */${size}` } });
  const [first, last] = part;
  return new Response(body({ start: first, end: last }), {
    status: 206,
    headers: { ...headers, "content-length": String(last - first + 1), "content-range": `bytes ${first}-${last}/${size}` },
  });
}

/**
 * Lines go to the page unparsed, with one exception: a resource definition
 * names a file, and which files the page may load is decided here, from what
 * the engine said, never from anything the page says.
 */
function noteResources(state: WindowState, line: string): void {
  if (!line.includes('"resource_define"') && !line.includes('"resource_forget"') && !line.includes('"reset"')) return;
  let message: { method?: string; params?: unknown[] };
  try {
    message = JSON.parse(line) as typeof message;
  } catch {
    return;
  }
  if (message.method !== "redraw" || !Array.isArray(message.params?.[0])) return;
  for (const event of message.params[0] as unknown[][]) {
    if (event[0] === "reset") state.resources.clear();
    else if (event[0] === "resource_forget") {
      if (typeof event[1] === "number") state.resources.delete(event[1]);
    } else if (event[0] === "resource_define") {
      const source = event[3] as { path?: unknown; mime?: unknown } | undefined;
      if (typeof event[1] === "number" && typeof source?.path === "string") {
        // The type is the engine's to say: what a file is shown as is not left to what is in it.
        const mime = typeof source.mime === "string" && /^[a-z]+\/[a-z0-9.+-]+$/i.test(source.mime) ? source.mime : null;
        state.resources.set(event[1], { path: source.path, mime });
      }
    }
  }
}

/** Open this window's connection to the engine and tell the page how to attach. */
function connect(state: WindowState): void {
  if (!engine || state.window.isDestroyed()) return;
  const contents = state.window.webContents;
  const live = state.socket !== null && !state.socket.closed;
  if (!live) {
    const socket = new LineSocket(engine.socketPath, engine.token);
    state.socket = socket;
    socket.onLine = (line) => {
      noteResources(state, line);
      if (!state.window.isDestroyed()) contents.send("rig:line", line);
    };
    socket.onClose = () => {
      if (quitting || restarting || state.window.isDestroyed() || state.socket !== socket) return;
      // The connection dropped.  Come back and reattach to the same frame.
      setTimeout(() => connect(state), 200);
    };
  }
  contents.send("rig:connect", { live: live && state.frame !== null, frame: state.frame, token: state.token });
}

// The window's size and place are kept from one run to the next.  (Not by the
// smoke test, which wants the same window every time and leaves nothing behind.)
const boundsFile = () => path.join(app.getPath("userData"), "window.json");

function keepBounds(window: BrowserWindow): void {
  if (smoke || window.isDestroyed() || window.isMinimized() || window.isFullScreen()) return;
  try {
    // The size it has when it is not maximized, so that leaving that state finds it.
    writeBounds(boundsFile(), { ...window.getNormalBounds(), ...(window.isMaximized() ? { maximized: true } : {}) });
  } catch (error) {
    console.error("rig: the window's size could not be kept:", error);
  }
}

function createWindow(file: string | null): WindowState {
  const kept = smoke ? { ...DEFAULT_BOUNDS } : fitBounds(readBounds(boundsFile()), screen.getAllDisplays().map((d) => d.workArea));
  // A second window opens at the same size, where the system puts it.
  const first = windows.size === 0;
  const window = new BrowserWindow({
    width: kept.width,
    height: kept.height,
    ...(first && kept.x !== undefined && kept.y !== undefined ? { x: kept.x, y: kept.y } : {}),
    show: !smoke,
    // Before the engine has sent a theme: the ground of the editor's own dark
    // or light one, by what the system is set to.
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#1e1e1e" : "#ffffff",
    // The window's icon on Windows and Linux. macOS has none: its icon is the Dock's (appicon.ts).
    icon: appIconPath(),
    // On macOS the meta bar is the title bar: the window's own is hidden and
    // its buttons sit inset at the bar's left (WORKSPACE 5.2).
    ...(process.platform === "darwin" ? { titleBarStyle: "hiddenInset" as const } : {}),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: false,
      // The browser's own PDF viewer, for a PDF that is looked at (doc/MEDIA.md).
      plugins: true,
      offscreen: smoke,
      backgroundThrottling: !smoke,
    },
  });
  const state: WindowState = {
    window, socket: null, frame: null, token: null, file, attachedWaiters: [], resources: new Map(), menu: [],
  };
  const id = window.webContents.id;
  windows.set(id, state);
  if (first && kept.maximized) window.maximize();
  // Written a moment after the window stops being moved or resized, and as it closes.
  let boundsTimer: NodeJS.Timeout | null = null;
  const boundsChanged = () => {
    if (boundsTimer) clearTimeout(boundsTimer);
    boundsTimer = setTimeout(() => keepBounds(window), 400);
  };
  for (const event of ["resize", "move", "maximize", "unmaximize"] as const) window.on(event as "resize", boundsChanged);
  window.on("close", (event) => {
    // Closing the last window quits, and the engine is asked first whether
    // files are unsaved.  The window stays open while it asks.
    if (windows.size === 1 && holdsQuit(state)) {
      event.preventDefault();
      void askBeforeQuit(state);
      return;
    }
    if (boundsTimer) clearTimeout(boundsTimer);
    keepBounds(window);
  });
  // The page shows only what the engine sends: it never navigates or opens windows.
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event) => event.preventDefault());
  window.on("focus", () => showMenuOf(state));
  window.on("closed", () => {
    windows.delete(id);
    // The About window is not one the application stays open for.
    if (windows.size === 0) closeAbout();
    const socket = state.socket;
    state.socket = null;
    socket?.write(JSON.stringify({ jsonrpc: "2.0", method: "ui.detach", params: [] }));
    setTimeout(() => socket?.destroy(), 100);
  });
  void window.loadURL(`${SCHEME}://app/index.html`);
  return state;
}

function showMenuOf(state: WindowState): void {
  if (state.window.isDestroyed()) return;
  const run = (command: string) => {
    if (!state.window.isDestroyed()) state.window.webContents.send("rig:menu-command", command);
  };
  appMenu = installMenu(state.window, state.menu, run, () => {
    openAbout().catch((error: unknown) => console.error(`the About window: ${String(error)}`));
  });
}

ipcMain.on("rig:ready", (event) => {
  const state = stateOf(event.sender);
  if (state) connect(state);
});

ipcMain.on("rig:line", (event, line: string) => {
  stateOf(event.sender)?.socket?.write(line);
});

ipcMain.on("rig:attached", (event, frame: number, token: string) => {
  const state = stateOf(event.sender);
  if (!state) return;
  state.frame = frame;
  state.token = token;
  if (state.file !== null && control) {
    const file = state.file;
    state.file = null;
    // A JSON string is also a Python string literal.
    void control.eval(`ed.frames[${frame}].window.show(ed.buffers.visit(${JSON.stringify(file)}))`).catch(() => {});
  }
  for (const waiter of state.attachedWaiters.splice(0)) waiter();
});

// The clipboard.  On Linux "primary" is the selection; elsewhere there is one clipboard.
const clipboardType = (which: string) => (which === "primary" && process.platform === "linux" ? "selection" : "clipboard");
// The selection type exists on Linux only, and this version's declarations leave it out.
const board = clipboard as unknown as {
  readText(type?: string): string | Promise<string>;
  writeText(text: string, type?: string): void | Promise<void>;
};
ipcMain.handle("rig:clipboard-read", async (event, which: string) => (stateOf(event.sender) ? await board.readText(clipboardType(which)) : ""));
ipcMain.on("rig:clipboard-write", (event, which: string, text: string) => {
  if (stateOf(event.sender) && typeof text === "string") void board.writeText(text, clipboardType(which));
});

// The clipboard in the first of FORMATS that it holds: the files that a file
// manager copied, a picture, or text (ENGINE 4.5, doc/ACP.md AT4).  Files come
// first, because a copied file is on the clipboard as its icon and its name too.
ipcMain.handle("rig:clipboard-read-as", async (event, which: string, formats: unknown) => {
  if (!stateOf(event.sender)) return { text: "" };
  const wanted = Array.isArray(formats) ? formats : ["text"];
  const items = which === "clipboard" ? await clipboard.read().catch(() => []) : [];
  const bytesOf = async (item: Electron.ClipboardItem, type: string) => {
    const blob = await item.getType(type).catch(() => null);
    return blob instanceof Blob ? new Uint8Array(await blob.arrayBuffer()) : null;
  };
  for (const format of wanted) {
    if (format === "files") {
      const files = new Set<string>();
      for (const item of items) {
        for (const type of item.types) {
          if (!holdsFiles(type)) continue;
          const bytes = await bytesOf(item, type);
          for (const one of bytes ? (pathsOfType(type, bytes) ?? []) : []) files.add(one);
        }
      }
      if (files.size > 0) return { files: [...files] };
    }
    if (format === "image") {
      for (const item of items) {
        if (!item.types.includes("image/png")) continue;
        const bytes = await bytesOf(item, "image/png");
        if (bytes && bytes.length > 0) return { image: { data: Buffer.from(bytes).toString("base64"), mime: "image/png" } };
      }
    }
  }
  return { text: await board.readText(clipboardType(which)) };
});

ipcMain.on("rig:menu", (event, items: EngineMenuItem[]) => {
  const state = stateOf(event.sender);
  if (!state || !Array.isArray(items)) return;
  state.menu = items;
  if (smoke || state.window.isFocused() || windows.size === 1) showMenuOf(state);
});

// What the workbench needs of the system (WORKSPACE 5).
ipcMain.handle("rig:choose-directory", async (event) => {
  const state = stateOf(event.sender);
  if (!state) return null;
  const chosen = await dialog.showOpenDialog(state.window, { title: "Add a project", properties: ["openDirectory", "createDirectory"] });
  return chosen.canceled ? null : (chosen.filePaths[0] ?? null);
});
// The system's dialog of files, for what an agent's prompt attaches (doc/ACP.md AT2).
ipcMain.handle("rig:choose-files", async (event, title: unknown) => {
  const state = stateOf(event.sender);
  if (!state) return null;
  const said = typeof title === "string" && title ? title : "Attach files";
  if (shell.answerChooseFiles) return shell.answerChooseFiles(said);
  const chosen = await dialog.showOpenDialog(state.window, { title: said, buttonLabel: "Attach", properties: ["openFile", "multiSelections"] });
  return chosen.canceled || chosen.filePaths.length === 0 ? null : chosen.filePaths;
});
ipcMain.handle("rig:context-menu", (event, items: unknown) => {
  const state = stateOf(event.sender);
  if (!state || !Array.isArray(items)) return null;
  let chosen: string | null = null;
  const template = contextMenuTemplate(items, process.platform === "darwin", (id) => (chosen = id));
  const offered = (items as { id?: unknown; label?: unknown }[])
    .filter((item) => typeof item.id === "string" && typeof item.label === "string" && item.id !== "")
    .map((item) => ({ id: item.id as string, label: item.label as string }));
  if (shell.answerContextMenu) return shell.answerContextMenu(offered);
  return new Promise<string | null>((resolve) => {
    // `callback` runs when the menu closes, whether or not anything was chosen.
    Menu.buildFromTemplate(template).popup({ window: state.window, callback: () => setTimeout(() => resolve(chosen), 0) });
  });
});
ipcMain.on("rig:bell", (event) => {
  // The engine's bell (ENGINE 4.3).  The smoke test counts it and makes no sound.
  if (!stateOf(event.sender)) return;
  shell.bells += 1;
  if (!smoke) systemShell.beep();
});

ipcMain.on("rig:reveal", (event, target: unknown) => {
  if (stateOf(event.sender) && typeof target === "string" && path.isAbsolute(target)) systemShell.showItemInFolder(target);
});

ipcMain.on("rig:open-frame", (event) => {
  if (stateOf(event.sender)) createWindow(null);
});

// `ui.scale` (FRONTEND 8.5): the page is zoomed, so that everything on it is
// scaled by the one factor.
ipcMain.on("rig:scale", (event, percent: unknown) => {
  const factor = zoomFactor(percent);
  if (stateOf(event.sender) && factor !== null) event.sender.setZoomFactor(factor);
});

export function whenAttached(state: WindowState): Promise<void> {
  if (state.frame !== null) return Promise.resolve();
  return new Promise((resolve) => state.attachedWaiters.push(resolve));
}

app.on("window-all-closed", () => app.quit());

function holdsQuit(state: WindowState | null): boolean {
  if (smoke && !shell.askBeforeQuit) return false; // the smoke test closes windows of its own accord
  return state !== null && control !== null && quitGuard.holds({ quitting, restarting, attached: state.frame !== null });
}

/** Ask about unsaved files in STATE's window, and quit unless the user cancels. */
function askBeforeQuit(state: WindowState): Promise<boolean> {
  const engineControl = control;
  return quitGuard.ask({
    call: (method, ...params) => (engineControl ? engineControl.call(method, ...params) : Promise.reject(new Error("no engine"))),
    show: () => {
      if (state.window.isDestroyed()) return;
      if (state.window.isMinimized()) state.window.restore();
      state.window.show();
      state.window.focus();
    },
    quit: () => {
      quitting = true;
      app.quit();
    },
  });
}

/** The window that a question about quitting is shown in: the one in front. */
function frontWindow(): WindowState | null {
  const focused = BrowserWindow.getFocusedWindow();
  const states = [...windows.values()].filter((state) => !state.window.isDestroyed());
  return states.find((state) => state.window === focused) ?? states[0] ?? null;
}

app.on("before-quit", (event) => {
  const front = frontWindow();
  if (front !== null && holdsQuit(front)) {
    // Quit was chosen from the menu: asked about as closing the last window is.
    event.preventDefault();
    void askBeforeQuit(front);
    return;
  }
  quitting = true;
  control?.notify("engine.exit");
  const child = engine?.process;
  setTimeout(() => child?.kill(), 500);
});

/** Start an engine and watch it.  When it stops unasked, say so and offer another. */
async function launchEngine(): Promise<void> {
  const started = await startEngine(pythonPath(), repoRoot(), engineEnv);
  engine = started;
  control = new Control(started.socketPath, started.token);
  started.process.on("exit", (code, signal) => {
    if (quitting || engine !== started) return;
    if (code === 0 && signal === null) {
      // It stopped because it was told to (C-x C-c, or Cmd-Q on macOS): the
      // user is quitting, and the application goes with it.  Anything else
      // is the engine dying, which is asked about.
      quitting = true;
      app.quit();
      return;
    }
    void engineGone(started, code, signal);
  });
}

async function engineGone(gone: Engine, code: number | null, signal: string | null): Promise<void> {
  restarting = true;
  const tail = gone.log().trim().split("\n").slice(-25).join("\n");
  const detail = `The engine stopped (${signal ?? `exit code ${String(code)}`}).\n\n${tail || "It wrote nothing before stopping."}`;
  shell.lastEngineGoneDetail = detail;
  for (const state of windows.values()) {
    if (!state.window.isDestroyed()) state.window.webContents.send("rig:status", "The engine has stopped.");
  }
  let again: boolean;
  if (shell.answerEngineGone) {
    again = shell.answerEngineGone(detail);
  } else {
    const choice = await dialog.showMessageBox({
      type: "error",
      message: "The Rig engine has stopped",
      // A new engine has none of the old one's state.
      detail: `${detail}\n\nA new engine starts empty: buffers that were not saved are lost.`,
      buttons: ["Start a New Engine", "Quit"],
      defaultId: 0,
      cancelId: 1,
    });
    again = choice.response === 0;
  }
  if (!again) {
    app.quit();
    return;
  }
  try {
    await launchEngine();
  } catch (error) {
    dialog.showErrorBox("Rig could not start its engine", String(error));
    app.exit(1);
    return;
  }
  shell.engineRestarts += 1;
  restarting = false;
  for (const state of windows.values()) {
    // The frames went with the old engine: attach afresh.
    state.socket?.destroy();
    state.socket = null;
    state.frame = null;
    state.token = null;
    state.resources.clear();
    connect(state);
  }
}

async function main(): Promise<void> {
  await app.whenReady();
  showAppIcon();
  const pages = rendererDir();
  protocol.handle(SCHEME, (request) => {
    const url = new URL(request.url);
    // The About window's page is written by the main process, not read from a file.
    if (url.hostname === ABOUT_HOST) return aboutResponse(url, pages);
    const target = path.normalize(path.join(pages, decodeURIComponent(url.pathname)));
    if (!target.startsWith(pages + path.sep)) return new Response("not found", { status: 404 });
    return electronNet.fetch(pathToFileURL(target).toString());
  });
  // rig-resource://frame-<n>/<id>: a file the engine defined for that frame, and nothing else.
  protocol.handle(RESOURCES, (request) => {
    const url = new URL(request.url);
    // The host is "frame-N": a bare number would be read as an address.
    const named = /^frame-(\d+)$/.exec(url.hostname);
    const frame = named ? Number(named[1]) : -1;
    const id = Number(url.pathname.replace(/^\//, ""));
    const state = [...windows.values()].find((w) => w.frame === frame);
    const file = Number.isInteger(id) ? state?.resources.get(id) : undefined;
    if (!file) return new Response("not found", { status: 404 });
    // An image a line shows, of no stated type, asked for whole: as it always was.
    if (file.mime === null && !request.headers.has("range")) return electronNet.fetch(pathToFileURL(file.path).toString());
    return serveFile(file.path, file.mime, request.headers.get("range"));
  });

  try {
    await launchEngine();
  } catch (error) {
    console.error(String(error));
    app.exit(1);
    return;
  }

  const file = process.argv.slice(app.isPackaged ? 1 : 2).find((arg) => !arg.startsWith("-")) ?? null;
  const state = createWindow(file !== null ? path.resolve(file) : null);
  if (smoke) {
    const code = await runSmoke(state, control as Control, whenAttached, shell);
    quitting = true;
    control?.notify("engine.exit");
    setTimeout(() => {
      engine?.process.kill();
      app.exit(code);
    }, 200);
  }
}

void main();
