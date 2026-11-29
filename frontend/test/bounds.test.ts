import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import { DEFAULT, fit, read, write } from "../src/main/bounds.ts";

const screen = { x: 0, y: 25, width: 1512, height: 944 };
const second = { x: 1512, y: 0, width: 1920, height: 1080 };

test("what is written is what is read", () => {
  const file = path.join(mkdtempSync(path.join(os.tmpdir(), "rig-bounds-")), "deep", "window.json");
  assert.equal(read(file), null); // nothing kept yet
  write(file, { x: 40, y: 60, width: 1280, height: 820 });
  assert.deepEqual(read(file), { x: 40, y: 60, width: 1280, height: 820 });
  write(file, { width: 900, height: 600, maximized: true });
  assert.deepEqual(read(file), { width: 900, height: 600, maximized: true });
});

test("a file that is not bounds is passed over", () => {
  const file = path.join(mkdtempSync(path.join(os.tmpdir(), "rig-bounds-")), "window.json");
  for (const text of ["", "not json", "[1, 2]", '{"width": "wide", "height": 3}', '{"width": 1e999, "height": 3}', "null"]) {
    writeFileSync(file, text);
    assert.equal(read(file), null, text);
  }
  writeFileSync(file, '{"width": 800.4, "height": 600, "x": "left", "y": 3}');
  assert.deepEqual(read(file), { width: 800, height: 600 }); // the size, without a place that makes no sense
});

test("with nothing kept the window is the size it always was", () => {
  assert.deepEqual(fit(null, [screen]), DEFAULT);
});

test("size and place are kept when the window is still on a screen", () => {
  assert.deepEqual(fit({ x: 100, y: 80, width: 1200, height: 800 }, [screen]), { x: 100, y: 80, width: 1200, height: 800 });
  assert.deepEqual(fit({ x: 1700, y: 40, width: 1200, height: 800 }, [screen, second]), { x: 1700, y: 40, width: 1200, height: 800 });
  assert.deepEqual(fit({ x: 100, y: 80, width: 1200, height: 800, maximized: true }, [screen]), { x: 100, y: 80, width: 1200, height: 800, maximized: true });
});

test("a place on a screen that has gone is not kept, though the size is", () => {
  // It was on the second monitor, which is no longer plugged in.
  assert.deepEqual(fit({ x: 1700, y: 40, width: 1200, height: 800 }, [screen]), { width: 1200, height: 800 });
  // Nearly all of it off the left edge: not enough left to take hold of.
  assert.deepEqual(fit({ x: -1150, y: 80, width: 1200, height: 800 }, [screen]), { width: 1200, height: 800 });
  // Its title bar above the top of every screen.
  assert.deepEqual(fit({ x: 100, y: -200, width: 1200, height: 800 }, [screen]), { width: 1200, height: 800 });
  // Partly off the right edge, with plenty still showing: kept.
  assert.deepEqual(fit({ x: 1300, y: 80, width: 1200, height: 800 }, [screen]), { x: 1300, y: 80, width: 1200, height: 800 });
});

test("a size is cut down to the screen there is, and is never absurdly small", () => {
  assert.deepEqual(fit({ width: 3000, height: 2000 }, [screen]), { width: 1512, height: 944 });
  assert.deepEqual(fit({ width: 10, height: 10 }, [screen]), { width: 400, height: 300 });
});
