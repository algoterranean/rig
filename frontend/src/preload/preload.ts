// The only bridge between the sandboxed page and the main process (FRONTEND 3).

import { contextBridge, ipcRenderer, webUtils } from "electron";

contextBridge.exposeInMainWorld("rigHost", {
  send: (line: string) => ipcRenderer.send("rig:line", line),
  onLine: (callback: (line: string) => void) => {
    ipcRenderer.on("rig:line", (_event, line: string) => callback(line));
  },
  onConnect: (callback: (state: unknown) => void) => {
    ipcRenderer.on("rig:connect", (_event, state: unknown) => callback(state));
  },
  onStatus: (callback: (text: string) => void) => {
    ipcRenderer.on("rig:status", (_event, text: string) => callback(text));
  },
  attached: (frame: number, token: string) => ipcRenderer.send("rig:attached", frame, token),
  ready: () => ipcRenderer.send("rig:ready"),

  // What a sandboxed page may not do itself (FRONTEND 8.4, 10).
  clipboardRead: (which: string) => ipcRenderer.invoke("rig:clipboard-read", which) as Promise<string>,
  clipboardWrite: (which: string, text: string) => ipcRenderer.send("rig:clipboard-write", which, text),
  /** The clipboard in the first of FORMATS that it holds: files, a picture or text (ENGINE 4.5). */
  clipboardReadAs: (which: string, formats: string[]) => ipcRenderer.invoke("rig:clipboard-read-as", which, formats) as Promise<unknown>,
  setMenu: (items: unknown) => ipcRenderer.send("rig:menu", items),
  onMenuCommand: (callback: (command: string) => void) => {
    ipcRenderer.on("rig:menu-command", (_event, command: string) => callback(command));
  },
  openFrame: (options: unknown) => ipcRenderer.send("rig:open-frame", options),
  setScale: (percent: unknown) => ipcRenderer.send("rig:scale", percent),
  // The workbench's needs of the system (WORKSPACE 5): a directory dialog,
  // context menus, and the file manager.
  chooseDirectory: () => ipcRenderer.invoke("rig:choose-directory") as Promise<string | null>,
  chooseFiles: (title: string) => ipcRenderer.invoke("rig:choose-files", title) as Promise<string[] | null>,
  contextMenu: (items: { id: string; label: string; key?: string; enabled?: boolean; separator?: boolean }[]) => ipcRenderer.invoke("rig:context-menu", items) as Promise<string | null>,
  reveal: (path: string) => ipcRenderer.send("rig:reveal", path),
  bell: () => ipcRenderer.send("rig:bell"),
  platform: process.platform,
  /** The file-system paths of files dropped on the page. */
  pathsOf: (files: File[]) => files.map((file) => webUtils.getPathForFile(file)).filter((p) => p.length > 0),
});
