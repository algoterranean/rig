// Which icon a row of the file tree has (WORKSPACE 5.4): by its name alone.

import assert from "node:assert/strict";
import { test } from "node:test";

import { iconFor, SYMBOLS } from "../src/renderer/icons.ts";

const of = (name: string) => {
  const icon = iconFor(name, false);
  return icon.shape === "letters" ? `"${icon.letters}"` : icon.shape;
};

test("a folder is a folder, open or shut, whatever it is called", () => {
  assert.equal(iconFor("src", true).shape, "folder");
  assert.equal(iconFor("src", true, true).shape, "folder-open");
  assert.equal(iconFor("notes.py", true).shape, "folder");
  assert.equal(iconFor("src", true).colour, iconFor("docs", true, true).colour);
});

test("a file of a language has its letters", () => {
  assert.deepEqual(
    ["main.py", "app.js", "app.tsx", "lib.rs", "main.go", "a.c", "a.h", "a.cpp", "A.java", "index.html", "site.css", "data.json", "README.md", "x.rb", "q.sql"].map(of),
    ['"py"', '"js"', '"tsx"', '"rs"', '"go"', '"c"', '"h"', '"c++"', '"jv"', '"<>"', '"css"', '"{}"', '"md"', '"rb"', "database"],
  );
  // The case of a name does not matter.
  assert.equal(of("MAIN.PY"), '"py"');
  assert.equal(of("Photo.JPG"), "image");
  // No more than three characters are written, which is what fits.
  for (const name of ["a.py", "a.tsx", "a.cpp", "a.hpp", "a.xml", "a.graphql", "a.pdf", "a.woff2"]) {
    const icon = iconFor(name, false);
    assert.ok(icon.shape === "letters" && (icon.letters ?? "").length >= 1 && (icon.letters ?? "").length <= 3, name);
    // Its colour is one of the theme's hues (doc/THEMES.md 5.4), not one of its own.
    assert.ok(typeof icon.colour === "string" && /^(var\(--rig-hue-[a-z]+\)|color-mix\(in srgb, var\(--rig-hue-[a-z]+\) \d+%, var\(--rig-hue-[a-z]+\)\))$/.test(icon.colour), name);
  }
});

test("other files have a picture of what they are", () => {
  assert.deepEqual(
    ["a.png", "a.svg", "a.mp3", "a.mp4", "a.zip", "a.tar.gz", "run.sh", "a.csv", "notes.txt", "a.toml", "ci.yml", "Cargo.lock"].map(of),
    ["image", "image", "audio", "video", "archive", "archive", "terminal", "table", "text", "gear", "gear", "lock"],
  );
});

test("some names say more than their endings", () => {
  assert.deepEqual(
    [".gitignore", "Dockerfile", "Dockerfile.dev", "Makefile", "CMakeLists.txt", "LICENSE", "package-lock.json", "go.mod", ".env", ".env.local", "Gemfile"].map(of),
    ["git", '"dk"', '"dk"', '"mk"', '"cm"', "text", "lock", '"go"', "gear", "gear", '"rb"'],
  );
  // `package.json` is JSON; only its lock is a lock.
  assert.equal(of("package.json"), '"{}"');
});

test("what is not known is a file", () => {
  assert.deepEqual(["mystery", "a.xyz", ".bashrc", "trailing.", "no ending at all"].map(of), ["file", "file", "file", "file", "file"]);
  assert.equal(iconFor("mystery", false).colour, null); // the colour of the text around it
});

test("a name that an object has already is a file like any other", () => {
  for (const name of ["constructor", "__proto__", "toString", "hasOwnProperty", "valueOf", "a.constructor", "a.__proto__", "b.toString", "x.valueOf"]) {
    const icon = iconFor(name, false);
    assert.deepEqual(icon, { shape: "file", colour: null }, name);
  }
});

test("every kind of tool call that a conversation's outline names has a symbol of the set", () => {
  // The kinds of `DONE` in rig/agent/transcript.py (doc/CONSISTENCY.md stage 5).
  for (const kind of ["read", "edit", "delete", "move", "search", "execute", "think", "fetch", "switch_mode", "other"]) {
    assert.ok((SYMBOLS[`tool-${kind}`] ?? []).length > 0, kind);
  }
  // And the chrome's own: no tool is left to a glyph of a font.
  for (const name of ["plus", "minus", "close", "check", "refresh", "new-folder", "fold-all", "float", "dock-bottom", "copy", "stop", "search", "conversation"]) {
    assert.ok((SYMBOLS[name] ?? []).every((d) => d.startsWith("M")) && (SYMBOLS[name] ?? []).length > 0, name);
  }
});
