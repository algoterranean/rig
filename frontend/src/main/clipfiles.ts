// The files that a file manager put on the clipboard, read from the text of
// the format that it used (doc/ACP.md AT4).  Each system has its own: a
// property list of paths on a Mac, a list of addresses on Linux, and one
// path in UTF-16 on Windows.  Pure, so that a unit test can read them.

import { fileURLToPath } from "node:url";

/** The paths of a list of addresses (`text/uri-list`), or of the GNOME
 *  format, whose first line says `copy` or `cut`.  Only `file:` addresses
 *  are files; a line that begins with `#` is a comment. */
export function pathsOfUriList(text: string): string[] {
  const found: string[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line.startsWith("file:")) continue;
    try {
      found.push(fileURLToPath(line));
    } catch {
      // not an address of a file on this system
    }
  }
  return found;
}

/** The paths in a property list of strings, as a Mac's file manager puts
 *  them on the clipboard (`NSFilenamesPboardType`). */
export function pathsOfPlist(xml: string): string[] {
  const entities: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'" };
  const unescape = (text: string) =>
    text.replace(/&(#x[0-9a-fA-F]+|#[0-9]+|[a-z]+);/g, (whole, name: string) => {
      if (name.startsWith("#x")) return String.fromCodePoint(Number.parseInt(name.slice(2), 16));
      if (name.startsWith("#")) return String.fromCodePoint(Number.parseInt(name.slice(1), 10));
      return entities[name] ?? whole;
    });
  return [...xml.matchAll(/<string>([^<]*)<\/string>/g)].map((m) => unescape(m[1] ?? "")).filter((path) => path.startsWith("/"));
}

/** The path in Windows's `FileNameW`: UTF-16, ended by a zero. */
export function pathOfFileNameW(bytes: Uint8Array): string | null {
  const text = new TextDecoder("utf-16le").decode(bytes);
  const path = text.split("\0")[0] ?? "";
  return path ? path : null;
}

/** A raw format of the system's clipboard, as Electron names it among a
 *  clipboard item's types. */
const RAW = /^electron application\/osclipboard;format="(.*)"$/;

const FILE_FORMATS = new Set(["NSFilenamesPboardType", "public.file-url", "text/uri-list", "x-special/gnome-copied-files", "FileNameW"]);

/** The format that TYPE names: a raw one's own name, or TYPE itself. */
function formatOf(type: string): string {
  return RAW.exec(type)?.[1] ?? type;
}

/** Whether the clipboard's type TYPE holds copied files. */
export function holdsFiles(type: string): boolean {
  return FILE_FORMATS.has(formatOf(type));
}

/** The paths of copied files that the clipboard's type TYPE holds, given
 *  its BYTES; null for a type that does not hold files.  A Mac has a list
 *  of paths and an address for each file, Linux a list of addresses, and
 *  Windows one path. */
export function pathsOfType(type: string, bytes: Uint8Array): string[] | null {
  const format = formatOf(type);
  const text = () => new TextDecoder().decode(bytes);
  switch (format) {
    case "NSFilenamesPboardType":
      return pathsOfPlist(text());
    case "public.file-url":
    case "text/uri-list":
    case "x-special/gnome-copied-files":
      return pathsOfUriList(text());
    case "FileNameW": {
      const one = pathOfFileNameW(bytes);
      return one ? [one] : [];
    }
    default:
      return null;
  }
}
