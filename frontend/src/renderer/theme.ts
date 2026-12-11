// The colours of what the frontend draws around the text (FRONTEND 5.2).
//
// The engine names a face for each (`ui_faces`), and the stylesheet reads them
// as custom properties, so a change of theme changes the chrome as it changes
// the text: by rewriting rules, with no element touched.

import { colour } from "./faces.ts";
import type { FaceAttrs } from "./model.ts";

// Custom property -> [the face it comes from, which of its colours].  The
// face "default" is face 0.  The faces are those of doc/THEMES.md 5; the
// stylesheet has no colour of its own, so every one it uses is here.
const SOURCES: [string, string, "fg" | "bg"][] = [
  ["--rig-bg", "default", "bg"],
  ["--rig-fg", "default", "fg"],
  ["--rig-dim", "dim", "fg"],
  ["--rig-sticky", "sticky", "bg"],
  ["--rig-placeholder", "placeholder", "fg"],
  ["--rig-link", "link", "fg"],
  ["--rig-info", "info", "fg"],
  ["--rig-error", "error", "fg"],
  ["--rig-warning", "warning", "fg"],
  ["--rig-added", "added", "fg"],
  ["--rig-surface", "popup", "bg"],
  ["--rig-surface-fg", "popup", "fg"],
  ["--rig-selected", "popup-selected", "bg"],
  ["--rig-selected-fg", "popup-selected", "fg"],
  ["--rig-popup-note", "popup-note", "fg"],
  ["--rig-prompt", "prompt", "fg"],
  ["--rig-prompt-bg", "prompt", "bg"],
  ["--rig-raised", "toast", "bg"],
  ["--rig-raised-fg", "toast", "fg"],
  ["--rig-shadow", "shadow", "fg"],
  ["--rig-border", "chrome-border", "fg"],
  ["--rig-divider", "divider", "fg"],
  ["--rig-accent", "accent", "fg"],
  ["--rig-scroll", "scrollbar", "fg"],
  ["--rig-hover", "hover", "bg"],
  ["--rig-list-selected", "list-selected", "bg"],
  ["--rig-list-selected-fg", "list-selected", "fg"],
  ["--rig-input", "input", "bg"],
  ["--rig-input-fg", "input", "fg"],
  ["--rig-button", "button", "bg"],
  ["--rig-button-fg", "button", "fg"],
  ["--rig-modeline", "modeline-bar", "bg"],
  ["--rig-modeline-fg", "modeline-bar", "fg"],
  ["--rig-meta", "metabar", "bg"],
  ["--rig-meta-fg", "metabar", "fg"],
  ["--rig-sidebar", "sidebar", "bg"],
  ["--rig-sidebar-fg", "sidebar", "fg"],
  ["--rig-sidebar-heading", "sidebar-heading", "fg"],
  ["--rig-status", "statusbar", "bg"],
  ["--rig-status-fg", "statusbar", "fg"],
  ["--rig-agent-unguarded", "agent-unguarded", "fg"],
  ["--rig-agent-asking", "agent-asking", "fg"],
  ["--rig-tabbar", "tabbar", "bg"],
  ["--rig-tabbar-fg", "tabbar", "fg"],
  ["--rig-tab", "tab", "bg"],
  ["--rig-tab-fg", "tab", "fg"],
  ["--rig-tab-active", "tab-active", "bg"],
  ["--rig-tab-active-fg", "tab-active", "fg"],
  ["--rig-git-modified", "git-modified", "fg"],
  ["--rig-git-staged", "git-staged", "fg"],
  ["--rig-git-untracked", "git-untracked", "fg"],
  ["--rig-git-conflicted", "git-conflicted", "fg"],
  ["--rig-git-deleted", "git-deleted", "fg"],
  ["--rig-git-renamed", "git-renamed", "fg"],
  ["--rig-git-ignored", "git-ignored", "fg"],
  // The pieces of a line of the git panel (WORKSPACE 5.5).
  ["--rig-git-heading", "git-heading", "fg"],
  ["--rig-git-hash", "git-hash", "fg"],
  ["--rig-git-local", "git-branch-local", "fg"],
  ["--rig-git-remote", "git-branch-remote", "fg"],
  ["--rig-git-current", "git-branch-current", "fg"],
  ["--rig-git-tag", "git-tag", "fg"],
  ["--rig-hue-red", "hue-red", "fg"],
  ["--rig-hue-orange", "hue-orange", "fg"],
  ["--rig-hue-yellow", "hue-yellow", "fg"],
  ["--rig-hue-green", "hue-green", "fg"],
  ["--rig-hue-cyan", "hue-cyan", "fg"],
  ["--rig-hue-blue", "hue-blue", "fg"],
  ["--rig-hue-magenta", "hue-magenta", "fg"],
  ["--rig-hue-grey", "hue-grey", "fg"],
  ["--rig-media-backdrop", "media-backdrop", "bg"],
];

// Custom property -> the face whose weight it is, where a face may be bold.
const WEIGHTS: [string, string][] = [
  ["--rig-prompt-weight", "prompt"],
  ["--rig-tab-active-weight", "tab-active"],
];

// Custom property -> the face whose box it is the colour of.  A high contrast
// theme tells things apart by a line around them where another tells them
// apart by their ground (doc/THEMES.md 17.4).  A box that is given as true,
// with no colour, is in the colour of the text.
const BOXES: [string, string][] = [
  ["--rig-tab-box", "tab"],
  ["--rig-tab-active-box", "tab-active"],
  ["--rig-hover-box", "hover"],
  ["--rig-list-selected-box", "list-selected"],
  ["--rig-selected-box", "popup-selected"],
  ["--rig-input-box", "input"],
  ["--rig-button-box", "button"],
];

/** Whether a colour is nearer white than black.  Only #rgb and #rrggbb are judged. */
export function isLight(value: string): boolean {
  let hex = value.startsWith("#") ? value.slice(1) : "";
  if (hex.length === 3 || hex.length === 4) hex = [...hex.slice(0, 3)].map((c) => c + c).join("");
  if (hex.length !== 6 && hex.length !== 8) return false;
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16)) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 140;
}

/** The custom properties for these faces.  A colour that is not one is left out. */
export function themeVariables(faces: Map<number, FaceAttrs>, uiFaces: Record<string, number>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [property, face, which] of SOURCES) {
    const id = face === "default" ? 0 : uiFaces[face];
    if (id === undefined) continue;
    const value = colour(faces.get(id)?.[which]);
    if (value) out[property] = value;
  }
  for (const [property, face] of BOXES) {
    const box = faces.get(uiFaces[face] ?? -1)?.box;
    const value = box === true ? "currentColor" : colour(box);
    if (value) out[property] = value;
  }
  for (const [property, face] of WEIGHTS) {
    const weight = faces.get(uiFaces[face] ?? -1)?.weight;
    if (weight === "bold" || weight === "normal") out[property] = weight;
  }
  const background = out["--rig-bg"];
  if (background) out["color-scheme"] = isLight(background) ? "light" : "dark";
  return out;
}

export function applyTheme(target: HTMLElement, variables: Record<string, string>): void {
  for (const [property] of [...SOURCES, ...WEIGHTS, ...BOXES]) {
    const value = variables[property];
    if (value) target.style.setProperty(property, value);
    else target.style.removeProperty(property);
  }
  target.style.setProperty("color-scheme", variables["color-scheme"] ?? "dark");
  // (For a rule that must outdo another only where the theme gives this colour.)
  target.classList.toggle("rig-list-selected-has-fg", "--rig-list-selected-fg" in variables);
}
