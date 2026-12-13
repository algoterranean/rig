// The About window (ALG-22): the application's name, version, commit and
// copyright, and below them a scrolling field with every licence and notice.
// It is a small window of its own, and its page has no script and no bridge
// to the main process: the page is written here (aboutpage.ts) and served to
// it under the application's own scheme.

import { app, BrowserWindow, Menu, nativeTheme, net as electronNet, shell as systemShell } from "electron";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { appIconPath } from "./appicon.ts";
import type { Control } from "./engine.ts";
import { ABOUT_LABEL, aboutInfo, aboutPage, engineAbout, type EngineAbout, type Notice } from "./aboutpage.ts";
import { aboutMenu } from "./menuitems.ts";

/** The host of the window's addresses: `<scheme>://about/`. */
export const ABOUT_HOST = "about";
const CHROMIUM_PATH = "/chromium-notices";
// How long the engine is given to say what it is.  The window opens without it after that.
const ANSWER_LIMIT = 5000;

export interface AboutOptions {
  scheme: string;
  /** Where the built page's files are: about.css is among them. */
  rendererDir: string;
  control: Control | null;
  /** The smoke test's window is not shown. */
  hidden: boolean;
}

let page = "";
let chromiumNotices: string | null = null;
let shown: Promise<BrowserWindow> | null = null;
let current: BrowserWindow | null = null;

/**
 * The directory of this Electron's own notices: `LICENSE` and
 * `LICENSES.chromium.html`, which are among the resources of an app that
 * was built (packaging/macos/build-app.sh), or beside the program, or beside
 * the bundle the program is in.
 */
function electronNoticesDir(): string | null {
  const resources = process.resourcesPath;
  if (resources && existsSync(path.join(resources, "LICENSES.chromium.html"))) return resources;
  let dir = path.dirname(process.execPath);
  for (let up = 0; up < 5; up++) {
    if (existsSync(path.join(dir, "LICENSES.chromium.html"))) return dir;
    dir = path.dirname(dir);
  }
  return null;
}

/** The notices of what the application is built on. */
function builtOn(scheme: string): Notice[] {
  const versions = process.versions;
  const dir = electronNoticesDir();
  let licence = "";
  try {
    if (dir) licence = readFileSync(path.join(dir, "LICENSE"), "utf8").trim();
  } catch {
    licence = "";
  }
  chromiumNotices = dir ? path.join(dir, "LICENSES.chromium.html") : null;
  const electron: Notice = {
    title: `Electron ${versions.electron}`,
    text: licence || `Electron is under the MIT licence:\nhttps://github.com/electron/electron/blob/v${versions.electron}/LICENSE`,
  };
  const within = `Electron contains Chromium ${versions.chrome}, Node.js ${versions.node} and V8 ${versions.v8}, and the many projects that those are made of.`;
  const chromium: Notice = chromiumNotices
    ? {
        title: "Chromium, Node.js and what they contain",
        text: `${within}\nTheir notices are several megabytes long. They are in a file that comes with Electron:\n${chromiumNotices}`,
        link: { label: "Open that file", href: `${scheme}://${ABOUT_HOST}${CHROMIUM_PATH}` },
      }
    : {
        title: "Chromium, Node.js and what they contain",
        text: `${within}\nElectron comes with a file of their notices, LICENSES.chromium.html. It was not found beside this copy.`,
      };
  return [electron, chromium];
}

async function askEngine(control: Control | null): Promise<{ engine: EngineAbout | null; reason: string }> {
  if (!control) return { engine: null, reason: "it is not running" };
  let timer: NodeJS.Timeout | undefined;
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("no answer in time")), ANSWER_LIMIT);
  });
  try {
    return { engine: engineAbout(await Promise.race([control.call("engine.about"), late])), reason: "" };
  } catch (error) {
    return { engine: null, reason: error instanceof Error ? error.message : String(error) };
  } finally {
    clearTimeout(timer);
  }
}

/** What the application's scheme answers for the About window's addresses. */
export function aboutResponse(url: URL, rendererDir: string): Response | Promise<Response> {
  switch (url.pathname) {
    case "/":
      return new Response(page, { headers: { "content-type": "text/html; charset=utf-8", "cache-control": "no-store" } });
    case "/about.css":
      return electronNet.fetch(pathToFileURL(path.join(rendererDir, "about.css")).toString());
    case "/icon.png":
      return electronNet.fetch(pathToFileURL(appIconPath()).toString());
    default:
      return new Response("not found", { status: 404 });
  }
}

export function aboutWindow(): BrowserWindow | null {
  return current;
}

export function closeAbout(): void {
  if (current && !current.isDestroyed()) current.close();
}

async function open(options: AboutOptions): Promise<BrowserWindow> {
  const { engine, reason } = await askEngine(options.control);
  const runtime = [`Electron ${process.versions.electron}`, `Chromium ${process.versions.chrome}`, `Node.js ${process.versions.node}`];
  page = aboutPage(aboutInfo(engine, { version: app.getVersion(), reason }, runtime, builtOn(options.scheme)));
  const mac = process.platform === "darwin";
  const window = new BrowserWindow({
    width: 620,
    height: 640,
    minWidth: 420,
    minHeight: 360,
    title: ABOUT_LABEL,
    show: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#1e1e1e" : "#f6f6f6",
    icon: appIconPath(),
    webPreferences: { sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false, offscreen: options.hidden },
  });
  current = window;
  // The menu of a window elsewhere than macOS is the window's own, and this one has none.
  // On macOS the one menu is the application's, and while this window is in front it is
  // this window's: the editor's would change the text of the editor behind.  An editor
  // window puts its own back when it has the focus again (main.ts).
  if (mac) window.on("focus", () => Menu.setApplicationMenu(Menu.buildFromTemplate(aboutMenu())));
  else window.removeMenu();
  const contents = window.webContents;
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
  // The page goes nowhere.  Its one link is to Chromium's notices, which the system's browser shows.
  contents.on("will-navigate", (event, address) => {
    event.preventDefault();
    let asked: URL | null = null;
    try {
      asked = new URL(address);
    } catch {
      asked = null;
    }
    if (asked?.protocol === `${options.scheme}:` && asked.hostname === ABOUT_HOST && asked.pathname === CHROMIUM_PATH && chromiumNotices) {
      void systemShell.openPath(chromiumNotices);
    }
  });
  // The few keys a window of text wants are answered here, on every system:
  // only macOS has a menu to give them to.
  contents.on("before-input-event", (event, input) => {
    if (input.type !== "keyDown") return;
    const command = mac ? input.meta : input.control;
    const key = input.key.toLowerCase();
    if (key === "escape" || (command && key === "w")) window.close();
    else if (command && key === "c") contents.copy();
    else if (command && key === "a") contents.selectAll();
    else return;
    event.preventDefault();
  });
  window.on("closed", () => {
    if (current === window) current = null;
    shown = null;
  });
  await contents.loadURL(`${options.scheme}://${ABOUT_HOST}/`);
  if (!options.hidden && !window.isDestroyed()) window.show();
  return window;
}

/** Show the About window.  There is one: asked for again, it comes to the front. */
export function showAbout(options: AboutOptions): Promise<BrowserWindow> {
  if (shown) {
    if (current && !current.isDestroyed() && current.isVisible()) current.focus();
    return shown;
  }
  const opening = open(options);
  shown = opening;
  // One that could not be opened is not kept: the next asking tries again.
  opening.catch(() => {
    if (shown === opening) shown = null;
    if (current && !current.isDestroyed()) current.destroy();
  });
  return opening;
}
