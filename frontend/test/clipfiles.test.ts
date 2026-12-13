import assert from "node:assert/strict";
import { test } from "node:test";

import { holdsFiles, pathOfFileNameW, pathsOfPlist, pathsOfType, pathsOfUriList } from "../src/main/clipfiles.ts";

test("a list of addresses gives the paths of its files", () => {
  const list = "# copied\r\nfile:///home/a/notes.md\r\nfile:///home/a/my%20plot.png\r\nhttps://example.com/x.png\r\n";
  assert.deepEqual(pathsOfUriList(list), ["/home/a/notes.md", "/home/a/my plot.png"]);
  // The GNOME format begins with what was done.
  assert.deepEqual(pathsOfUriList("copy\nfile:///tmp/paper.pdf"), ["/tmp/paper.pdf"]);
  assert.deepEqual(pathsOfUriList("just words"), []);
});

test("a Mac's property list gives its paths, with what was escaped put back", () => {
  const xml = `<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<array>
	<string>/Users/a/Desktop/Screenshot 1.png</string>
	<string>/Users/a/R&amp;D/paper.pdf</string>
</array>
</plist>`;
  assert.deepEqual(pathsOfPlist(xml), ["/Users/a/Desktop/Screenshot 1.png", "/Users/a/R&D/paper.pdf"]);
  assert.deepEqual(pathsOfPlist(""), []);
});

test("Windows's FileNameW is one path in UTF-16, ended by a zero", () => {
  const path = "C:\\Users\\a\\notes.md";
  const bytes = new Uint8Array((path.length + 1) * 2);
  for (let i = 0; i < path.length; i++) bytes[i * 2] = path.charCodeAt(i);
  assert.equal(pathOfFileNameW(bytes), path);
  assert.equal(pathOfFileNameW(new Uint8Array(0)), null);
});

test("the paths are read from whichever type holds them, raw or not", () => {
  const bytes = (text: string) => new TextEncoder().encode(text);
  const raw = (format: string) => `electron application/osclipboard;format="${format}"`;
  assert.deepEqual(pathsOfType(raw("public.file-url"), bytes("file:///Users/a/x.png")), ["/Users/a/x.png"]);
  assert.deepEqual(pathsOfType("text/uri-list", bytes("file:///tmp/a.md\n")), ["/tmp/a.md"]);
  assert.deepEqual(pathsOfType(raw("NSFilenamesPboardType"), bytes("<array><string>/a/b.pdf</string></array>")), ["/a/b.pdf"]);
  // A type that holds no files, such as a picture or text, says so.
  assert.equal(pathsOfType("image/png", bytes("")), null);
  assert.equal(pathsOfType(raw("public.utf8-plain-text"), bytes("file:///x")), null);
  assert.equal(holdsFiles(raw("public.file-url")), true);
  assert.equal(holdsFiles("image/png"), false);
});
