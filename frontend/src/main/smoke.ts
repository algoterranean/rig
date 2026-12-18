// A scripted run of the real app against a real engine: the checks for F0, F1 and Gate A
// (doc/IMPLEMENTATION.md).  Prints one line, `SMOKE-RESULT {json}`, and exits 0 or 1.

import { type BrowserWindow, clipboard, Menu, nativeTheme, net as electronNet } from "electron";
import type { Shell } from "./main.ts";
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";
import type { Control } from "./engine.ts";
import { appIcon, dockIcon } from "./appicon.ts";
import { bodySize } from "./dockicon.ts";
import { GLIDE_MS } from "../renderer/glide.ts";

interface State {
  window: BrowserWindow;
  frame: number | null;
}

interface ViewSnapshot {
  lineCount: number;
  held: [number, number] | null;
  dom: [number, number];
  domElements: number;
  visible: [number, number];
  missingVisible: number;
  scrollTop: number;
  scrollHeight: number;
  clientHeight: number;
  estimate: number;
  firstVisibleText: string | null;
  firstVisibleY: number | null;
  modeline: string | null;
}

interface Snapshot {
  frame: number | null;
  batches: number;
  renders: number;
  resets: number;
  faces: number;
  view: ViewSnapshot | null;
}

const LINES = 100_000;

function bigFile(): string {
  const dir = mkdtempSync(path.join(os.tmpdir(), "rig-smoke-"));
  const file = path.join(dir, "big.txt");
  const parts: string[] = [];
  for (let n = 1; n <= LINES; n++) {
    let line = `line ${n}`;
    if (n % 7 === 0) line += " " + "wrapping words that go on and on ".repeat(12);
    if (n % 11 === 0) line += " — naïve café 中文 👍🏽";
    parts.push(line);
  }
  writeFileSync(file, parts.join("\n"));
  return file;
}

/** A wait that went on past its limit: the run stops there and says where. */
class Stalled extends Error {}

export async function runSmoke(
  state: State,
  engineControl: Control,
  whenAttached: (state: never) => Promise<void>,
  shell: Shell,
): Promise<number> {
  const results: Record<string, unknown> = {};
  const failures: string[] = [];
  const check = (name: string, ok: boolean, detail?: unknown) => {
    results[name] = detail === undefined ? ok : { ok, detail };
    if (!ok) failures.push(name);
  };

  // Every wait on the page or the engine has a limit of its own, and the run
  // remembers which wait it is in.  A run that stops (ALG-12) then fails in
  // seconds and says where, not twenty minutes later without a word.
  const waitLimit = Number(process.env["RIG_SMOKE_WAIT"] ?? "60") * 1000;
  let doing = "starting";
  const within = <T>(ms: number, what: string, promise: Promise<T>): Promise<T> => {
    let timer: NodeJS.Timeout | undefined;
    const late = new Promise<never>((_, reject) => {
      timer = setTimeout(() => reject(new Stalled(`no answer in ${ms / 1000} s: ${what}`)), ms);
    });
    return Promise.race([promise, late]).finally(() => clearTimeout(timer));
  };
  const limited = <T>(what: string, start: () => Promise<T>): Promise<T> => {
    doing = what.replace(/\s+/g, " ").slice(0, 300);
    return within(waitLimit, doing, start());
  };
  const limitedControl = (c: Control) => ({
    call: (method: string, ...params: unknown[]) =>
      limited(`engine ${method} ${JSON.stringify(params)}`, () => c.call(method, ...params)),
    eval: (source: string) => limited(`engine.eval ${source}`, () => c.eval(source)),
    notify: (method: string, ...params: unknown[]) => c.notify(method, ...params),
  });
  const control = limitedControl(engineControl);
  const pageJs = <T>(code: string) => state.window.webContents.executeJavaScript(code, true) as Promise<T>;
  const js = <T>(code: string) => limited(`page ${code}`, () => pageJs<T>(code));
  // The controls that a click hits, of those named, that are shown: each must take a click
  // 11.5 pixels from its middle, each way, so that its target is 24 by 24 (WCAG 2.2, 2.5.8;
  // doc/CONSISTENCY.md stage 6).  Each says which of the classes it has, and where it missed.
  const TARGETS = [".rig-below-button", ".rig-inline-info-button", ".rig-tab-close", ".rig-tab-pin", ".rig-tab-tool", ".rig-meta-toggle", ".rig-pane-tool", ".rig-media-tool", ".rig-settings-close"];
  const targetsShown = () =>
    js<{ kind: string; width: number; height: number; missed: string[] }[]>(
      `(() => { const kinds = ${JSON.stringify(TARGETS)};
        return [...document.querySelectorAll(kinds.join(', '))]
          .filter((el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden')
          .map((el) => { const r = el.getBoundingClientRect(); const x = (r.left + r.right) / 2; const y = (r.top + r.bottom) / 2;
            const points = { left: [x - 11.5, y], right: [x + 11.5, y], up: [x, y - 11.5], down: [x, y + 11.5] };
            // A miss says what was hit in its place, and how tall the element's parent is.
            const missed = Object.entries(points).filter(([, [px, py]]) => !el.contains(document.elementFromPoint(px, py)))
              .map(([way, [px, py]]) => way + ': ' + (document.elementFromPoint(px, py)?.className ?? 'nothing') + ' in ' + Math.round(el.parentElement?.getBoundingClientRect().height ?? 0));
            return { kind: kinds.find((k) => el.matches(k)), width: Math.round(r.width), height: Math.round(r.height), missed }; }); })()`,
    );
  const targetsCheck = async (name: string, wanted: string[]) => {
    const targets = await targetsShown();
    const kinds = new Set(targets.map((t) => t.kind));
    check(name, wanted.every((k) => kinds.has(k)) && targets.every((t) => t.missed.length === 0), {
      short: targets.filter((t) => t.missed.length > 0),
      kinds: [...kinds],
    });
  };
  const snap = () => js<Snapshot>("window.rigDebug.snapshot()");
  const frames = (n: number) => js<void>(`window.rigDebug.frames(${n})`);
  // Keys pressed through Chromium take a while to reach the page.  `settle`
  // first waits until the page has sent as many as were pressed.
  let keysPressed = -1; // -1 until keys are first pressed
  const settle = async () => {
    if (keysPressed >= 0) {
      for (let i = 0; i < 300; i++) {
        const sent = await js<number>("window.rigDebug.snapshot().input.keys");
        if (sent >= keysPressed) break;
        await frames(1);
      }
    }
    // A round is the engine idle and then three frames drawn.  The work is
    // done when a round passes in which the page sent nothing, received
    // nothing and drew nothing.  That is nearly always the second round.
    let before = -1;
    for (let i = 0; i < 5; i++) {
      await control.call("engine.idle", 10);
      await frames(3);
      const now = await js<number>("window.rigDebug.activity()");
      if (i > 0 && now === before) break;
      before = now;
    }
  };
  const view = async () => {
    const s = await snap();
    if (!s.view) throw new Error("no view is mounted");
    return s.view;
  };

  // What can be found out about a run that has stopped: which wait it was in,
  // whether the page and the engine still answer, what each has in hand, and
  // where every thread of the engine is.  Nothing here waits for long, and
  // nothing here is allowed to fail.
  const stalled = async (): Promise<Record<string, unknown>> => {
    const found: Record<string, unknown> = { doing, keysPressed };
    const ask = async (name: string, start: () => Promise<unknown>) => {
      try {
        found[name] = await within(5000, name, start());
      } catch (error) {
        found[name] = `failed: ${String(error)}`;
      }
    };
    await ask("page", () =>
      pageJs(`(() => { const s = window.rigDebug.snapshot(); return { keys: s.input.keys,
        prompt: s.chrome.prompt, promptText: s.chrome.promptText, message: s.chrome.message,
        hidden: document.hidden, focused: document.hasFocus(), active: document.activeElement?.className ?? null }; })()`),
    );
    await ask("pageFrame", () => pageJs("window.rigDebug.frames(1).then(() => true)"));
    const current = shell.control() ?? engineControl;
    await ask("engine", () =>
      current.eval(
        "(ed.dispatcher.busy, {k: f.busy for k, f in ed.frames.items()}, len(ed.idle_requests), ed.debugger.resuming)",
      ),
    );
    await ask("engineIdle", () => current.call("engine.idle", 2));
    const child = shell.engine();
    // Only an engine that has been told what to do with the signal: any other
    // would be ended by it, and say nothing.
    if (child !== null && child === writesStacks && process.platform !== "win32") {
      try {
        child.process.kill("SIGUSR1"); // see `stacksOnSignal` below
        await new Promise((resolve) => setTimeout(resolve, 1000));
      } catch {
        // gone already
      }
    }
    found["engineLog"] = child?.log() ?? null;
    return found;
  };
  // The engine writes where each of its threads is when it is sent SIGUSR1.
  let writesStacks: ReturnType<Shell["engine"]> = null;
  const stacksOnSignal = async (c: { eval: (source: string) => Promise<unknown> }) => {
    const asked = shell.engine();
    await c.eval(
      "import faulthandler as _fh, signal as _sig\n" +
        "if hasattr(_sig, 'SIGUSR1'): _fh.register(_sig.SIGUSR1, all_threads=True)",
    );
    writesStacks = asked;
  };

  const timer = setTimeout(() => {
    void stalled()
      .then((found) => (results["stalled"] = found))
      .finally(() => {
        console.log("SMOKE-RESULT " + JSON.stringify({ ok: false, failures: ["timed out"], results }));
        process.exit(1);
      });
  }, Number(process.env["RIG_SMOKE_TIMEOUT"] ?? "300") * 1000);

  try {
    // Before the first wait, so that a run which stops at once can say where too.
    await stacksOnSignal(control);
    await limited("the first frame to attach", () => whenAttached(state as never));
    const frame = state.frame as number;
    const win = `ed.frames[${frame}].window`;

    // Most of what follows was written when the window was the main area and
    // nothing else, and measures where things are.  Those checks run with the
    // bars and sidebars hidden; the workbench has checks of its own further on.
    await control.eval(
      `ed.options.workbench = False\ned.options.tabs = False\ned.options.modeline = True\n` +
        `for _r in ed.frames[${frame}].regions.values(): _r['shown'] = False\n` +
        `ed.update_frames()`,
    );

    // F0: connected, and the engine is who we think it is.
    const info = (await control.call("engine.api_info")) as { protocol: number; version: string };
    check("f0.api_info", info.protocol === 1, info.version);

    // The application's icon (ALG-23) is read, is square, and has nothing
    // around its picture: a corner is transparent and the middle is not.
    {
      const icon = appIcon();
      const { width, height } = icon.getSize();
      const bitmap = icon.toBitmap();
      const alpha = (x: number, y: number) => bitmap[(y * width + x) * 4 + 3];
      const seen = { empty: icon.isEmpty(), width, height, corner: alpha(0, 0), middle: alpha(width >> 1, height >> 1), edge: alpha(width >> 1, 2) };
      check("app.icon_is_trimmed_and_transparent", !seen.empty && width === height && width >= 256 && seen.corner === 0 && seen.middle === 255 && seen.edge === 255, seen);

      // The Dock's icon is the same picture with a margin around it: nothing
      // is drawn in the margin, and the picture starts where the margin ends.
      const dock = dockIcon();
      const size = dock.getSize();
      const pixels = dock.toBitmap();
      const margin = Math.floor((size.width - bodySize(size.width)) / 2);
      const dockAlpha = (x: number, y: number) => pixels[(y * size.width + x) * 4 + 3];
      const mid = size.width >> 1;
      const drawn = {
        empty: dock.isEmpty(), ...size, margin,
        inMargin: [dockAlpha(mid, margin - 2), dockAlpha(margin - 2, mid), dockAlpha(mid, size.height - margin + 2), dockAlpha(size.width - margin + 2, mid)],
        // Just inside the picture's edge the scaling leaves the alpha a little under 255.
        inPicture: [dockAlpha(mid, margin + 6), dockAlpha(mid, mid), dockAlpha(mid, size.height - margin - 7)],
        // The same place in the flat ground above the drawing, in each: the colours are the same ones.
        ground: [...bitmap.subarray((Math.round(height * 0.08) * width + mid) * 4).subarray(0, 3)],
        dockGround: [...pixels.subarray(((margin + Math.round(bodySize(size.width) * 0.08)) * size.width + mid) * 4).subarray(0, 3)],
      };
      const sameColours = drawn.ground.every((byte, i) => Math.abs(byte - (drawn.dockGround[i] ?? -255)) <= 12);
      check("app.dock_icon_has_a_margin", !drawn.empty && size.width === width && size.height === height && margin > 0 && drawn.inMargin.every((a) => a === 0) && drawn.inPicture.every((a) => (a ?? 0) >= 250) && sameColours, drawn);
    }

    // F1: a large file, in a proportional font, with a second face at a larger size.
    const file = bigFile();
    await control.eval(
      `ed.faces.define('default', family='Helvetica Neue', fg='#d4d4d4', bg='#1e1e1e')\n` +
        `_big = ed.buffers.visit(${JSON.stringify(file)})\n` +
        `${win}.show(_big)\n` +
        `_big.layer('smoke').add(0, _big.line_end(1), face='heading-1')`,
    );
    await settle();
    let v = await view();
    check("f1.line_count", v.lineCount === LINES, v.lineCount);
    check("f1.first_line", v.firstVisibleText === "line 1", v.firstVisibleText);
    check("f1.dom_is_virtual", v.domElements > 5 && v.domElements < 400, v.domElements);
    check("f1.held_is_partial", v.held !== null && v.held[1] < 2000, v.held);
    const fonts = await js<{ family: string; narrow: number; wide: number; base: number; heading: number }>(`(() => {
      const content = document.querySelector('.rig-line .rig-content');
      const measure = (text) => { const s = document.createElement('span'); s.textContent = text;
        content.append(s); const w = s.getBoundingClientRect().width; s.remove(); return w; };
      const heading = document.querySelector('.rig-line .rig-content span[class^="f"]');
      return { family: getComputedStyle(content).fontFamily, narrow: measure('iiiiiiii'), wide: measure('MMMMMMMM'),
               base: parseFloat(getComputedStyle(document.querySelector('.rig-frame')).fontSize),
               heading: heading ? parseFloat(getComputedStyle(heading).fontSize) : 0 };
    })()`);
    check("f1.proportional_font", fonts.wide > fonts.narrow * 1.5, fonts);
    check("f1.larger_face", Math.abs(fonts.heading / fonts.base - 1.6) < 0.05, fonts.heading / fonts.base);

    // Gate A1: scrolling.  The run happens inside the page, one step per frame, and
    // counts frames that left a visible line without an element or part of the
    // viewport uncovered.
    interface Run { step: number; pxPerSecond: number; badFrames: number; longestRun: number; worstBlank: number; worstMissing: number }
    const scrollRun = (step: number, steps: number) => js<Run>(`window.rigDebug.scrollRun(${step}, ${steps})`);
    const speeds: Run[] = [];
    for (const step of [20, 60, 120, 240]) {
      speeds.push(await scrollRun(step, 120));
      await settle();
    }
    results["gateA.scroll_speeds"] = speeds;
    const ordinary = speeds.filter((r) => r.step <= 120);
    check("gateA.scroll_ordinary", ordinary.every((r) => r.longestRun <= 2), ordinary.map((r) => [r.pxPerSecond, r.badFrames, r.longestRun]));
    const fast = await scrollRun(1500, 60);
    results["gateA.scroll_fast"] = fast; // reported, not a pass or fail
    await settle();
    v = await view();
    check("gateA.scroll_settles", v.missingVisible === 0 && v.visible[0] > 100, v.visible);
    const settled = await js<{ missingDom: number; blank: number }>("window.rigDebug.coverage()");
    check("gateA.scroll_settles_fully_drawn", settled.missingDom === 0 && settled.blank <= 1, settled);

    // Gate A1b: scrolling back up over lines whose heights were only estimated.  As
    // they are measured (the wrapped ones are much taller than the estimate) the
    // text must still move by exactly what was scrolled.
    interface Steady { measured: number; worstJump: number }
    const up = await js<Steady>("window.rigDebug.steadyRun(-90, 80)");
    check("gateA.steady_scrolling_up", up.measured > 60 && up.worstJump <= 1, up);
    await settle();
    const down = await js<Steady>("window.rigDebug.steadyRun(90, 80)");
    check("gateA.steady_scrolling_down", down.measured > 60 && down.worstJump <= 1, down);
    await settle();

    // Jump to the end.
    await js<void>("window.rigDebug.scrollTo(1e12)");
    await settle();
    v = await view();
    check("f1.end_of_file", v.visible[1] === LINES && v.missingVisible === 0, v.visible);
    const lastText = await js<string | null>(
      `document.querySelector('.rig-lines [data-line="${LINES}"] .rig-content')?.textContent ?? null`,
    );
    check("f1.last_line_text", lastText !== null && lastText.startsWith(`line ${LINES}`), lastText);

    // Gate A2: edits above the viewport must not move what is on screen.
    await control.eval(`${win}.reveal(_big.line_start(5000), 'top')`);
    await settle();
    await js<void>("window.rigDebug.scrollBy(7)"); // part-way into a line
    await settle();
    const before = await view();
    await control.eval(
      `_big.insert(0, 'three\\nnew\\nlines\\n')\n` +
        `_big.insert(_big.line_start(4000), 'made much longer so that it wraps ' * 20)\n` +
        `_big.delete(_big.line_start(100), _big.line_start(150))`,
    );
    await settle();
    const after = await view();
    check(
      "gateA.edit_above_keeps_view",
      after.firstVisibleText === before.firstVisibleText &&
        before.firstVisibleY !== null &&
        after.firstVisibleY !== null &&
        Math.abs(after.firstVisibleY - before.firstVisibleY) <= 1,
      { before: [before.firstVisibleText, before.firstVisibleY, before.visible], after: [after.firstVisibleText, after.firstVisibleY, after.visible] },
    );
    check("gateA.edit_above_renumbers", after.visible[0] === before.visible[0] + 3 - 50, [before.visible[0], after.visible[0]]);

    // Gate A2b: the harder case.  Change lines that are laid out and measured, just
    // above the viewport: one grows from one row to many, one shrinks, one is
    // inserted directly above the first visible line.
    const base = await view();
    const top = base.visible[0];
    const baseY = await js<number | null>(`window.rigDebug.lineY(${top})`);
    await control.eval(
      `_big.insert(_big.line_start(${top - 3}), 'now a very long line that wraps over several rows ' * 15)\n` +
        `_big.delete(_big.line_start(${top - 6}), _big.line_end(${top - 6}))\n` +
        `_big.insert(_big.line_start(${top}), 'inserted directly above\\n')`,
    );
    await settle();
    const near = await view();
    const nearY = await js<number | null>(`window.rigDebug.lineY(${top + 1})`);
    check(
      "gateA.edit_just_above_keeps_view",
      near.firstVisibleText === base.firstVisibleText && baseY !== null && nearY !== null && Math.abs(nearY - baseY) <= 1,
      { text: [base.firstVisibleText, near.firstVisibleText], y: [baseY, nearY], top: [top, near.visible[0]] },
    );
    const aboveText = await js<string | null>(
      `document.querySelector('.rig-lines [data-line="${top}"] .rig-content')?.textContent ?? null`,
    );
    check("gateA.edit_just_above_is_drawn", aboveText === "inserted directly above", aboveText);

    // Gate A2c: typing inside a wrapped line on screen makes it taller; lines above it,
    // and the top of the viewport, stay put.
    const typedLine = near.visible[0] + 4;
    const topY = await js<number | null>(`window.rigDebug.lineY(${near.visible[0]})`);
    await control.eval(`_big.insert(_big.line_start(${typedLine}), 'typed text that makes this line wrap onto more rows ' * 8)`);
    await settle();
    const topY2 = await js<number | null>(`window.rigDebug.lineY(${near.visible[0]})`);
    check("gateA.edit_in_view_keeps_top", topY !== null && topY2 !== null && Math.abs(topY2 - topY) <= 1, [topY, topY2]);

    // An edit on screen changes just that line.
    const target = after.visible[0] + 2;
    await control.eval(`_big.insert(_big.line_start(${target}), 'EDITED ')`);
    await settle();
    const edited = await js<string | null>(
      `document.querySelector('.rig-lines [data-line="${target}"] .rig-content')?.textContent ?? null`,
    );
    check("f1.edit_on_screen", edited !== null && edited.startsWith("EDITED line"), edited);

    // F1: reload the page; the connection and the frame survive, and the display comes back.
    const beforeReload = await view();
    const resetsBefore = (await snap()).resets;
    state.window.webContents.reload();
    await new Promise((resolve) => setTimeout(resolve, 300));
    for (let i = 0; i < 50 && (await js<boolean>("!!(window.rigDebug && window.rigDebug.snapshot().view)").catch(() => false)) === false; i++) {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    await settle();
    const afterReload = await snap();
    check("f1.reload_same_frame", afterReload.frame === frame, afterReload.frame);
    check(
      "f1.reload_same_display",
      afterReload.view !== null &&
        afterReload.view.firstVisibleText === beforeReload.firstVisibleText &&
        afterReload.view.visible[0] === beforeReload.visible[0],
      { before: [beforeReload.firstVisibleText, beforeReload.visible], after: [afterReload.view?.firstVisibleText, afterReload.view?.visible], resetsBefore },
    );

    // ---------------------------------------------------------------------------
    // Step 6 (F2): keys, cursors and selections, prompts, input-method text.
    // Keys are real key events delivered to the page by Chromium.
    const contents = state.window.webContents;
    contents.focus();
    await js<void>("document.getElementById('root').focus()");
    keysPressed = await js<number>("window.rigDebug.snapshot().input.keys");
    const press = (keyCode: string, modifiers: ("shift" | "control" | "alt" | "meta")[] = []) => {
      keysPressed += 1;
      contents.sendInputEvent({ type: "keyDown", keyCode, modifiers });
      contents.sendInputEvent({ type: "keyUp", keyCode, modifiers });
    };
    const type = (text: string) => {
      for (const ch of text) press(ch === " " ? "Space" : ch);
    };
    const pyText = async (expr: string) => (await control.eval(expr)) as string;
    // A value from the engine as JSON, by way of base64 so no quoting can go wrong.
    const pyJson = async <T>(expr: string): Promise<T> => {
      const repr = (await control.eval(`__import__('base64').b64encode(__import__('json').dumps(${expr}).encode()).decode()`)) as string;
      return JSON.parse(Buffer.from(repr.slice(1, -1), "base64").toString("utf8")) as T;
    };
    interface Ui {
      focus: number | null;
      mainView: number | null;
      selections: [number, number, number, number][];
      view: ViewSnapshot & { cursors: number; selections: number; cursorAnimated: boolean };
      chrome: {
        prompt: string | null; promptText: string | null; popup: string[] | null; popupSelected: string | null; message: string; keys: string;
        promptBox: { palette: number[]; label: number[]; input: number[] } | null;
      };
      input: { keys: number; texts: number; editContext: boolean };
      activeIsRoot: boolean;
    }
    const ui = () => js<Ui>("window.rigDebug.snapshot()");

    await control.eval(`ed.faces.define('default', fg='#d4d4d4', bg='#1e1e1e')\n_k = ed.buffers.new('keys')\n${win}.show(_k)`);
    await settle();
    type("hello world");
    await settle();
    let u = await ui();
    check("f2.focus_is_on_the_page", u.activeIsRoot && u.input.editContext, [u.activeIsRoot, u.input.editContext]);
    check("f2.typing", (await pyText("_k.text")) === "'hello world'", [await pyText("_k.text"), u.input.keys]);
    check("f2.cursor_drawn", u.view.cursors === 1, u.view.cursors);
    // A move shows the cursor at once: its blink starts again, so that the cursor
    // is not left hidden for the rest of a blink that began where it was (ALG-30).
    const blink = () =>
      js<{ now: number; age: number | null }>(
        `(() => { const b = document.querySelector('.rig-window .rig-primary')?.getAnimations().find((a) => a instanceof CSSAnimation);` +
          ` return { now: performance.now(), age: b ? Number(b.currentTime) : null }; })()`,
      );
    const beforeMove = await blink();
    press("Left");
    await settle();
    const afterMove = await blink();
    check("f2.a_move_starts_the_blink_again", afterMove.age !== null && afterMove.age <= afterMove.now - beforeMove.now, { beforeMove, afterMove });
    // A move glides from where the cursor was last put, and a glide that is
    // still running when the next move comes is ended (FRONTEND F12).  Each
    // glide is paused as it starts, so that the first is running at the second.
    const primary = `document.querySelector('.rig-window .rig-primary')`;
    const glideStart = await js<{ transform: string; left: number }>(
      `(() => { const real = Element.prototype.animate; const seen = []; window.__glides = { real, seen };` +
        ` Element.prototype.animate = function (frames, options) { const a = real.call(this, frames, options);` +
        ` if (this.classList.contains('rig-primary')) { seen.push({ a, from: frames[0].transform, to: frames[1].transform, duration: options.duration }); a.pause(); } return a; };` +
        ` const el = ${primary}; return { transform: el.style.transform, left: el.getBoundingClientRect().left }; })()`,
    );
    press("Left");
    await settle();
    press("Left");
    await settle();
    const glideEnd = await js<{ glides: { from: string; to: string; duration: number; state: string }[]; transform: string; left: number }>(
      `(() => { const g = window.__glides; Element.prototype.animate = g.real; delete window.__glides;` +
        ` const glides = g.seen.map((s) => ({ from: s.from, to: s.to, duration: s.duration, state: s.a.playState })); for (const s of g.seen) s.a.finish();` +
        ` const el = ${primary}; return { glides, transform: el.style.transform, left: el.getBoundingClientRect().left }; })()`,
    );
    const translateX = (transform: string) => Number(/translate\((-?[\d.]+)px/.exec(transform)?.[1]);
    // The style of an element has its numbers rounded, and a keyframe has not.
    const sameX = (a: string, b: string) => Math.abs(translateX(a) - translateX(b)) < 0.01;
    const [glide1, glide2] = glideEnd.glides;
    check(
      "f2.a_glide_starts_where_the_cursor_was_last_put",
      glideEnd.glides.length === 2 &&
        sameX(glide1!.from, glideStart.transform) &&
        sameX(glide1!.to, glide2!.from) &&
        sameX(glide2!.to, glideEnd.transform) &&
        !sameX(glide1!.to, glide1!.from) &&
        !sameX(glide2!.to, glide2!.from) &&
        glide1!.duration === GLIDE_MS &&
        glide2!.duration === GLIDE_MS,
      { glideStart, glideEnd },
    );
    check("f2.a_new_move_ends_the_glide_before_it", glideEnd.glides.length === 2 && glide1!.state === "idle" && glide2!.state === "paused", glideEnd.glides);
    check(
      "f2.a_glide_ends_at_the_cursor's_place",
      Math.abs(glideEnd.left - glideStart.left - (translateX(glideEnd.transform) - translateX(glideStart.transform))) < 1 && glideEnd.left < glideStart.left,
      { glideStart, glideEnd },
    );
    press("Home");
    press("f", ["alt"]);
    await settle();
    u = await ui();
    check("f2.meta_key", JSON.stringify(u.selections) === "[[1,5,1,5]]", u.selections);
    press("Right", ["shift"]);
    press("Right", ["shift"]);
    press("Right", ["shift"]);
    await settle();
    u = await ui();
    check("f2.shift_selects_and_is_drawn", JSON.stringify(u.selections) === "[[1,5,1,8]]" && u.view.selections >= 1, [u.selections, u.view.selections]);
    press("q", ["control"]);
    await settle();
    u = await ui();
    check("f2.message_strip", u.chrome.message === "C-q is undefined", u.chrome.message);

    // Step 7: redefine a built-in command and rebind a key from the scratch
    // buffer; both take effect on the next keystroke.
    results["engine.reevaluated"] = await pyJson<number>("ed.reevaluated");
    await control.eval(
      `_sc = ed.buffers.get('*scratch*')\n` +
        `_sc.replace(0, len(_sc), "@command\\ndef end_of_line(sel: Selection) -> None:\\n    sel.start_of_line()\\n\\nglobal_map.bind('<f6>', 'end_of_line')\\n")\n` +
        `${win}.show(_sc)`,
    );
    await settle();
    press("c", ["control"]);
    press("b", ["control"]);
    await settle();
    u = await ui();
    const evaluated = u.chrome.message;
    await control.eval(`${win}.show(_k); ${win}.selections.set([(5, 5)])`);
    await settle();
    press("End");
    await settle();
    const afterEnd = (await ui()).selections;
    await control.eval(`${win}.selections.set([(5, 5)])`);
    press("F6");
    await settle();
    const afterF6 = (await ui()).selections;
    check(
      "live.redefinition_and_binding_take_effect_on_the_next_key",
      evaluated === "Evaluated" && JSON.stringify(afterEnd) === "[[1,0,1,0]]" && JSON.stringify(afterF6) === "[[1,0,1,0]]",
      { evaluated, afterEnd, afterF6 },
    );
    press("x", ["alt"]);
    await settle();
    type("find_source");
    press("Return");
    await settle();
    type("end_of_line");
    press("Return");
    await settle();
    const sourceIn = await pyText(`${win}.buffer.name`);
    // Put the real one back by evaluating its file, found through the same command.
    await control.eval(`import rig.std.movement as _mvmod\n${win}.show(ed.buffers.visit(_mvmod.__file__))`);
    await settle();
    press("c", ["control"]);
    press("b", ["control"]);
    await settle();
    await control.eval(`global_map.unbind('<f6>'); ${win}.show(_k); ${win}.selections.set([(5, 5)])`);
    await settle();
    press("End");
    await settle();
    const restored = (await ui()).selections;
    check(
      "live.find_source_and_restore_from_the_file",
      sourceIn === "'*scratch*'" && JSON.stringify(restored) === "[[1,11,1,11]]" && (await pyText("ed.eval_warnings")) === "[]",
      { sourceIn, restored, warnings: await pyText("ed.eval_warnings") },
    );

    // Step 8: a breakpoint in a command; the window keeps working while it is paused.
    await control.eval(
      `_sc.replace(0, len(_sc), "@command\\ndef dbg_demo() -> None:\\n    first = 1\\n    second = first + 1\\n    ed.message(f'demo {second}')\\n")\n` +
        `${win}.show(_sc)`,
    );
    await settle();
    press("c", ["control"]);
    press("b", ["control"]);
    await settle();
    await control.eval(
      `from rig.debug import breakpoints as _bp\n_bp.toggle(ed.debugger, _sc, 3)\nglobal_map.bind('<f7>', 'dbg_demo')`,
    );
    await settle();
    const markShown = (await js<string>("document.body.innerText")).includes("●");
    await control.eval(`${win}.show(_k)`);
    await settle();
    press("F7");
    await settle();
    const pausedAt = await pyText(`(ed.debugger.status, ed.debugger.stack[0][1], ${win}.buffer.name)`);
    const pausedPage = await js<string>("document.body.innerText");
    check(
      "debug.pauses_and_shows_it",
      pausedAt === "('paused', 3, '*scratch*')" && pausedPage.includes("[paused]") && markShown && pausedPage.includes("▶"),
      { pausedAt, modeline: pausedPage.includes("[paused]"), breakpointMark: markShown, lineMark: pausedPage.includes("▶") },
    );
    press("F10");
    await settle();
    const steppedTo = await pyText("(ed.debugger.status, ed.debugger.stack[0][1])");
    // Other commands run while it is paused: a prompt, and an assignment to a local.
    press(":", ["alt"]);
    await settle();
    const promptWhilePaused = (await ui()).chrome.prompt;
    type("first = 10");
    press("Return");
    await settle();
    press("F10");
    await settle();
    const secondIs = await pyText("ed.debugger.stack[0][0].f_locals.get('second')");
    press("F5");
    await settle();
    u = await ui();
    const resumedPage = await js<string>("document.body.innerText");
    check(
      "debug.step_change_a_local_continue",
      steppedTo === "('paused', 4)" && promptWhilePaused === "Eval: " && secondIs === "11" && u.chrome.message === "demo 11" &&
        !resumedPage.includes("[paused]") && (await pyText(`(ed.debugger.status, ${win}.buffer.name)`)) === "('', 'keys')",
      { steppedTo, promptWhilePaused, secondIs, message: u.chrome.message, stillShown: resumedPage.includes("[paused]") },
    );
    await control.eval(`_bp.toggle(ed.debugger, _sc, 3); global_map.unbind('<f7>'); ${win}.selections.set([(5, 5)])`);
    await settle();

    // Several cursors.
    await control.eval(`_k.replace(0, len(_k), 'aaa\\nbbb\\nccc'); ${win}.selections.set([(0, 0)])`);
    await settle();
    press("n", ["control", "alt"]);
    press("n", ["control", "alt"]);
    type("xy");
    await settle();
    u = await ui();
    check("f2.three_cursors_edit_three_places", (await pyText("_k.text")) === "'xyaaa\\nxybbb\\nxyccc'" && u.view.cursors === 3, [await pyText("_k.text"), u.view.cursors]);
    check("f2.cursor_glides", u.view.cursorAnimated, u.view.cursorAnimated);
    await control.eval(`_k.replace(0, len(_k), '\\n'.join('line' for _ in range(12))); ${win}.selections.set([(n * 5, n * 5) for n in range(12)])`);
    await settle();
    press("Right");
    await settle();
    u = await ui();
    check("f2.many_cursors_do_not_animate", u.view.cursors === 12 && !u.view.cursorAnimated, [u.view.cursors, u.view.cursorAnimated]);
    press("g", ["control"]);
    await settle();

    // A prompt with completion, then the prompt of the command it ran.
    press("x", ["alt"]);
    await settle();
    u = await ui();
    check("f2.prompt_opens", u.chrome.prompt === "M-x " && (u.chrome.popup?.length ?? 0) > 10 && u.focus !== u.mainView, { chrome: u.chrome, focus: u.focus, mainView: u.mainView, engine: await pyText("[(m.label, m.closed) for m in ed.frames[" + frame + "].prompts]") });
    type("goto li"); // two parts, matched in any order: only goto_line has both
    await settle();
    u = await ui();
    check("f2.completion_narrows", JSON.stringify(u.chrome.popup) === '["goto_line"]' && u.chrome.promptText === "goto li", [u.chrome.popup, u.chrome.promptText]);
    press("Return");
    await settle();
    u = await ui();
    check("f2.nested_prompt", u.chrome.prompt === "Go to line: " && u.chrome.popup === null, [u.chrome.prompt, u.chrome.popup]);
    // A short label and the answer are on one line: the answer starts where the label ends.
    const shortBox = u.chrome.promptBox;
    check(
      "f2.short_prompt_is_one_line",
      shortBox !== null && Math.abs(shortBox.input[1]! - shortBox.label[1]!) <= 2 && Math.abs(shortBox.input[0]! - (shortBox.label[0]! + shortBox.label[2]!)) <= 2 &&
        shortBox.input[2]! > 200,
      shortBox,
    );
    type("7");
    press("Return");
    await settle();
    u = await ui();
    check("f2.prompt_answered", u.chrome.prompt === null && JSON.stringify(u.selections) === "[[7,0,7,0]]" && u.focus === u.mainView, [u.chrome.prompt, u.selections]);

    // A question that is longer than the palette is wide, as the one that is asked before an
    // agent starts in a project.  The label wraps inside the palette, and the answer is typed
    // on a line of its own under it.
    const longQuestion = "Start Claude in ~/projects/a-project-with-a-long-name? It follows the instructions in this project's files. (y yes, n no) ";
    await pyText(`setattr(ed.scratch, 'ask_long', lambda: ed.minibuffer.read(${JSON.stringify(longQuestion)})) or 'set'`);
    press(":", ["alt"]);
    await settle();
    type("await ask_long()");
    press("Return");
    await settle();
    await frames(2);
    u = await ui();
    const longBox = u.chrome.promptBox;
    type("y");
    await settle();
    const longAnswer = (await ui()).chrome.promptText;
    check(
      "f2.long_prompt_wraps",
      u.chrome.prompt === longQuestion && longBox !== null && shortBox !== null &&
        longBox.label[0]! + longBox.label[2]! <= longBox.palette[0]! + longBox.palette[2]! &&
        longBox.label[3]! >= 2 * shortBox.label[3]! - 2 &&
        longBox.input[1]! >= longBox.label[1]! + longBox.label[3]! - 2 && longBox.input[2]! > 200 &&
        longBox.palette[3]! < 8 * shortBox.label[3]! && longAnswer === "y",
      { prompt: u.chrome.prompt, longBox, shortBox, longAnswer },
    );
    press("g", ["control"]);
    await settle();
    check("f2.long_prompt_closes", (await ui()).chrome.prompt === null, (await ui()).chrome.prompt);

    // Text committed through the EditContext, as an input method would.
    await contents.insertText("日本語");
    await settle();
    u = await ui();
    check("f2.committed_text", (await pyText("_k.line_text(7)")) === "'日本語line'" && u.input.texts >= 1, [await pyText("_k.line_text(7)"), u.input.texts]);

    // Visual-line motion in wrapped proportional text, across lines of different sizes.
    await control.eval(
      `ed.faces.define('default', family='Helvetica Neue', fg='#d4d4d4', bg='#1e1e1e')\n` +
        `_words = ' '.join(['the quick brown fox jumps over the lazy dog'] * 12)\n` +
        `_m = ed.buffers.new('mixed', '\\n'.join([_words] * 8))\n` +
        `${win}.show(_m)\n` +
        `for _n in (2, 4, 6):\n    _m.layer('h').add(_m.line_start(_n), _m.line_end(_n), face='heading-1')\n` +
        `${win}.selections.set([(40, 40)])`,
    );
    await settle();
    interface CursorX { x: number; line: number; offset: number; height: number }
    const cursorX = () => js<CursorX | null>("window.rigDebug.cursorX()");
    const start = await cursorX();
    press("Down");
    await settle();
    const oneDown = await cursorX();
    check(
      "f2.visual_line_motion_in_a_wrapped_line",
      start !== null && oneDown !== null && oneDown.line === 1 && oneDown.offset > start.offset + 20 && Math.abs(oneDown.x - start.x) <= 24,
      { start, oneDown },
    );

    // Gate C2: the horizontal goal survives rows of different heights and fonts.
    const walk: CursorX[] = [];
    for (let i = 0; i < 24; i++) {
      press("Down");
      await settle();
      const c = await cursorX();
      if (c) walk.push(c);
    }
    const heights = new Set(walk.map((c) => Math.round(c.height)));
    const worstDrift = start ? Math.max(...walk.map((c) => Math.abs(c.x - start.x))) : Infinity;
    check("gateC.rows_differ_in_height", heights.size >= 2 && Math.max(...heights) > 1.4 * Math.min(...heights), [...heights]);
    check("gateC.goal_kept_going_down", walk.length === 24 && new Set(walk.map((c) => c.line)).size >= 4 && worstDrift <= 24, { worstDrift, lines: [...new Set(walk.map((c) => c.line))] });
    for (let i = 0; i < 25; i++) press("Up");
    await settle();
    const back = await cursorX();
    check("gateC.goal_kept_coming_back", start !== null && back !== null && back.line === start.line && back.offset === start.offset, { start, back });

    // Gate C3: what a vertical motion costs, from the key arriving at the engine
    // to its redraw leaving, including the round trip to this frontend.
    await control.eval("ed.latency = []; ed.request_times = []");
    for (let i = 0; i < 240; i++) {
      press(Math.floor(i / 12) % 2 === 0 ? "Down" : "Up");
      await control.call("engine.idle", 10);
    }
    const timings = await pyJson<[number[], number[]]>("[ed.latency, ed.request_times]");
    await control.eval("ed.latency = None; ed.request_times = None");
    const stats = (seconds: number[]) => {
      const ms = seconds.map((s) => s * 1000).sort((a, b) => a - b);
      const at = (q: number) => Math.round((ms[Math.min(ms.length - 1, Math.floor(q * ms.length))] ?? 0) * 100) / 100;
      return { n: ms.length, p50: at(0.5), p90: at(0.9), p99: at(0.99), max: at(1) };
    };
    const keyToFlush = stats(timings[0]);
    const roundTrip = stats(timings[1]);
    results["gateC.round_trip_ms"] = roundTrip;
    // Gate C is about the reference machine: there the 99th percentile is held
    // to the engine's 5 ms.  A shared CI runner (RIG_BUDGET_SCALE above 1)
    // has stalls of tens of milliseconds that are none of the editor's doing,
    // so there only the median is judged.
    const onReference = (Number(process.env["RIG_BUDGET_SCALE"] ?? "1") || 1) <= 1;
    check(
      "gateC.vertical_motion_within_budget",
      keyToFlush.n >= 200 && roundTrip.n >= 200 && (onReference ? keyToFlush.p99 < 5 : keyToFlush.p50 < 5),
      { onReference, ...keyToFlush },
    );

    // Scrolling by rows without the cursor, and recentring (ENGINE 7.8).
    await control.eval(
      `_rows = ed.buffers.new('scroll', '\\n'.join('row %d' % n for n in range(1, 301)))\n${win}.show(_rows)\n` +
        `${win}.selections.set([(_rows.line_start(10) + 2, _rows.line_start(10) + 2)])`,
    );
    await settle();
    const atStart = await view();
    for (let i = 0; i < 3; i++) press("Down", ["control"]);
    await settle();
    v = await view();
    u = await ui();
    check(
      "scroll.rows_scroll_and_the_cursor_stays",
      atStart.firstVisibleText === "row 1" && v.firstVisibleText === "row 4" && JSON.stringify(u.selections) === "[[10,2,10,2]]",
      { before: atStart.firstVisibleText, after: v.firstVisibleText, selections: u.selections },
    );
    for (let i = 0; i < 8; i++) press("Down", ["control"]);
    await settle();
    v = await view();
    u = await ui();
    check(
      "scroll.the_cursor_goes_with_the_row_that_it_would_leave_by",
      v.firstVisibleText === "row 12" && JSON.stringify(u.selections) === "[[12,2,12,2]]",
      { top: v.firstVisibleText, selections: u.selections, scrollTop: v.scrollTop, metrics: await js<unknown>("window.rigDebug.metrics()"), estimate: v.estimate },
    );
    press("Up", ["control"]);
    press("Up", ["control"]);
    await settle();
    v = await view();
    u = await ui();
    check(
      "scroll.rows_scroll_back",
      v.firstVisibleText === "row 10" && JSON.stringify(u.selections) === "[[12,2,12,2]]",
      { top: v.firstVisibleText, selections: u.selections },
    );
    // A command brings the cursor into view first, as a user's cursor is:
    // the lines around it are then laid out, and their heights are known.
    await control.eval(`${win}.selections.set([(_rows.line_start(150), _rows.line_start(150))])`);
    press("Right");
    await settle();
    const placed: [number, number][] = [];
    for (let i = 0; i < 3; i++) {
      press("l", ["control"]);
      await settle();
      placed.push((await view()).visible);
    }
    const [atMiddle, atTop, atBottom] = placed as [[number, number], [number, number], [number, number]];
    check(
      "scroll.recenter_is_the_middle_then_the_top_then_the_bottom",
      Math.abs((atMiddle[0] + atMiddle[1]) / 2 - 150) <= 1 && atTop[0] === 150 && atBottom[1] === 150 && atBottom[0] < 150 && atTop[1] > 150,
      placed,
    );
    await control.eval("ed.buffers.kill(_rows)");
    await settle();

    // Gate C1: with a monospaced face and ASCII text, every answer equals the reference layout's.
    await control.eval(
      `ed.faces.define('default', fg='#d4d4d4', bg='#1e1e1e')\n` +
        `from rig.tools import geometry_check as _gc\n` +
        `_g = ed.buffers.new('geometry', _gc.sample_text())\n${win}.show(_g)\n_geo = None`,
    );
    await settle();
    const metrics = await js<{ charWidth: number; lineHeight: number; rows: number; contentWidth: number }>("window.rigDebug.metrics()");
    const gutterPx = await js<number>(
      "document.querySelector('.rig-line .rig-content').getBoundingClientRect().left - document.querySelector('.rig-scroller').getBoundingClientRect().left",
    );
    const cols = Math.floor(metrics.contentWidth / metrics.charWidth + 1e-6);
    await control.eval(
      `import asyncio\n` +
        `async def _run_geo():\n` +
        `    global _geo\n` +
        `    try:\n` +
        `        _geo = await _gc.compare(ed.frames[${frame}], ${cols}, ${metrics.rows}, ${metrics.charWidth}, ${metrics.lineHeight}, ${gutterPx})\n` +
        `    except Exception as exc:\n` +
        `        _geo = {'error': repr(exc)}\n` +
        `ed.start_task(_run_geo())`,
    );
    interface Geo { error?: string; total?: number; mismatched?: number; checked?: Record<string, number>; mismatches?: unknown[] }
    const waitForGeo = async (): Promise<Geo | null> => {
      for (let i = 0; i < 900; i++) {
        await new Promise((resolve) => setTimeout(resolve, 100));
        const found = await pyJson<Geo | null>("_geo");
        if (found !== null) return found;
      }
      return null;
    };
    const geo = await waitForGeo();
    results["gateC.geometry_metrics"] = { ...metrics, cols, gutterPx };
    check(
      "gateC.answers_equal_the_reference",
      geo !== null && geo.error === undefined && (geo.total ?? 0) > 1000 && geo.mismatched === 0,
      geo === null ? "no result" : { total: geo.total, mismatched: geo.mismatched, checked: geo.checked, error: geo.error, first: geo.mismatches?.slice(0, 6) },
    );

    // A geometry question about a line the frontend does not hold: it has to
    // fetch the line, answer, and leave the view where it was.
    await control.eval(`${win}.show(_big); ${win}.reveal(_big.line_start(200), 'top')`);
    await settle();
    const beforeFar = await view();
    await control.eval(
      `_far = None\n` +
        // Two short lines in a row, far from anything the frontend holds.
        `_far_line = next(n for n in range(60000, 60100) if len(_big.line_text(n)) < 30 and len(_big.line_text(n + 1)) < 30)\n` +
        `async def _ask_far():\n` +
        `    global _far\n` +
        `    try:\n` +
        `        _far = await ed.frames[${frame}].request('layout.move', ${win}.id, [[_far_line, 0, None]], 'visual_line', 1, timeout=5)\n` +
        `    except Exception as exc:\n` +
        `        _far = repr(exc)\n` +
        `ed.start_task(_ask_far())`,
    );
    let far: unknown = null;
    for (let i = 0; i < 60 && far === null; i++) {
      await new Promise((resolve) => setTimeout(resolve, 100));
      far = await pyJson<unknown>("_far");
    }
    await settle();
    const afterFar = await view();
    const farLine = await pyJson<number>("_far_line");
    check(
      "f2.geometry_for_a_line_not_held",
      JSON.stringify(far) === `[[${farLine + 1},0,0]]` && afterFar.visible[0] === beforeFar.visible[0] && afterFar.missingVisible === 0,
      { far, farLine, held: beforeFar.held, visible: [beforeFar.visible, afterFar.visible] },
    );

    // Ten cursors moving a row at once: one request carries all of them.
    await control.eval(`${win}.show(_m); ${win}.selections.set([(n * 37 + 5, n * 37 + 5) for n in range(10)])`);
    await settle();
    await control.eval("ed.latency = []; ed.request_times = []");
    for (let i = 0; i < 60; i++) {
      press(Math.floor(i / 6) % 2 === 0 ? "Down" : "Up");
      await control.call("engine.idle", 10);
    }
    const many = await pyJson<[number[], number[]]>("[ed.latency, ed.request_times]");
    await control.eval("ed.latency = None; ed.request_times = None");
    results["gateC.ten_cursors_ms"] = { keyToFlush: stats(many[0]), roundTrip: stats(many[1]) };

    // Security: hostile text is shown as text.
    await control.eval(
      `_evil = ed.buffers.new('evil', '<img src=x onerror="window.__pwned=1">\\n<script>window.__pwned=2</script>\\n` +
        `<a href="javascript:window.__pwned=3">x</a>\\n<style>body{display:none}</style>')\n${win}.show(_evil)`,
    );
    await settle();
    const hostile = await js<{ pwned: unknown; elements: number; text: string | null; display: string }>(`(() => ({
      pwned: window.__pwned ?? null,
      elements: document.querySelectorAll('.rig-content img, .rig-content script, .rig-content a, .rig-content style').length,
      text: document.querySelector('.rig-lines [data-line="1"] .rig-content')?.textContent ?? null,
      display: getComputedStyle(document.body).display,
    }))()`);
    check(
      "security.hostile_text_is_inert",
      hostile.pwned === null && hostile.elements === 0 && hostile.display !== "none" &&
        hostile.text === '<img src=x onerror="window.__pwned=1">',
      hostile,
    );
    const sandbox = await js<{ node: boolean; require: boolean }>(
      "({ node: typeof process !== 'undefined', require: typeof require !== 'undefined' })",
    );
    check("security.no_node_in_page", !sandbox.node && !sandbox.require, sandbox);

    // ---------------------------------------------------------------------------
    // Step 10 (F3, F4): the whole interface.
    interface TabShown { title: string; active: boolean; modified: boolean; pinned: boolean; rect: number[]; close: number[] }
    interface Shown { id: number; name: string; rect: number[]; focused: boolean; modeline: string; tabs: TabShown[] | null; inPanel: string | null; inline: boolean; text: string }
    interface PanelShown { id: number; name: string; floating: boolean; rect: number[]; tabs: string[]; active: string | null }
    interface Arrangement { views: Shown[]; panels: PanelShown[]; dividers: number[][]; workspace: number[] }
    const arrangement = () => js<Arrangement>("window.rigDebug.arrangement()");
    const fr = `ed.frames[${frame}]`;
    const mouseAt = async (x: number, y: number, clicks = 1, modifiers: ("shift" | "control" | "alt" | "meta")[] = []) => {
      contents.sendInputEvent({ type: "mouseDown", x: Math.round(x), y: Math.round(y), button: "left", clickCount: clicks, modifiers });
      contents.sendInputEvent({ type: "mouseUp", x: Math.round(x), y: Math.round(y), button: "left", clickCount: clicks, modifiers });
      await frames(4);
      await settle();
    };
    const dragFrom = async (x0: number, y0: number, x1: number, y1: number) => {
      contents.sendInputEvent({ type: "mouseDown", x: Math.round(x0), y: Math.round(y0), button: "left", clickCount: 1 });
      for (let i = 1; i <= 6; i++) {
        const t = i / 6;
        contents.sendInputEvent({ type: "mouseMove", x: Math.round(x0 + (x1 - x0) * t), y: Math.round(y0 + (y1 - y0) * t), button: "left", modifiers: ["leftbuttondown"] });
        await frames(2);
      }
      contents.sendInputEvent({ type: "mouseUp", x: Math.round(x1), y: Math.round(y1), button: "left", clickCount: 1 });
      await frames(4);
      await settle();
    };
    const pointAt = (view: number, line: number, offset: number) =>
      js<{ x: number; y: number; width: number } | null>(`window.rigDebug.pointAt(${view}, ${line}, ${offset})`);
    const centre = (rect: number[]) => [(rect[0] as number) + (rect[2] as number) / 2, (rect[1] as number) + (rect[3] as number) / 2] as [number, number];
    // With RIG_SMOKE_SHOTS set to a directory, pictures of the page are saved there to be looked at.
    const shotDir = process.env["RIG_SMOKE_SHOTS"];
    const shot = async (name: string) => {
      if (!shotDir) return;
      await frames(4);
      writeFileSync(path.join(shotDir, `${name}.png`), (await limited(`a picture of the page: ${name}`, () => contents.capturePage())).toPNG());
    };
    check("f3.claims_panels", (await pyText(`${fr}.draws_panels`)) === "True");

    // -- the debugger's layout: source, a bottom panel, breakpoints in the gutter --
    await control.eval(
      `_sc.replace(0, len(_sc), "@command\\ndef dbg_demo() -> None:\\n    first = 1\\n    second = first + 1\\n    ed.message(f'demo {second}')\\n")\n${win}.show(_sc)`,
    );
    await settle();
    press("c", ["control"]);
    press("b", ["control"]);
    await settle();
    await control.eval(`_bp.toggle(ed.debugger, _sc, 3); global_map.bind('<f7>', 'dbg_demo'); ${win}.show(_k)`);
    await settle();
    press("F7");
    await settle();
    let shown = await arrangement();
    const source = shown.views.find((v) => v.name === "*scratch*");
    const stack = shown.views.find((v) => v.name === "*debug*");
    const bottom = shown.panels.find((p) => p.name === "bottom");
    const gutterMarks = await js<string[]>(
      "[...document.querySelectorAll('.rig-window .rig-gutter-col[data-column=\"signs\"]')].map((c) => c.textContent).filter((t) => t)",
    );
    await shot("1-debugger");
    check(
      "f3.debugger_layout",
      source !== undefined && stack !== undefined && bottom !== undefined && source.inPanel === null && stack.inPanel === "bottom" &&
        (bottom.tabs.includes("*debug*")) && stack.text.includes("Stack, innermost first") && stack.text.includes("dbg_demo") &&
        (source.rect[1] as number) + (source.rect[3] as number) <= (bottom.rect[1] as number) + 1 && (bottom.rect[3] as number) > 80 &&
        source.modeline.includes("[paused]") && stack.modeline === "" && gutterMarks.includes("▶") && source.focused,
      { source: source && { rect: source.rect, modeline: source.modeline, focused: source.focused }, bottom, gutterMarks, stackText: stack?.text.slice(0, 60) },
    );
    press("F10");
    await settle();
    shown = await arrangement();
    check("f3.debugger_panel_follows", (shown.views.find((v) => v.name === "*debug*")?.text ?? "").includes("first = 1"), shown.views.find((v) => v.name === "*debug*")?.text.slice(0, 200));
    press("F5");
    await settle();
    await control.eval(`_bp.toggle(ed.debugger, _sc, 3); global_map.unbind('<f7>'); ${fr}.panels.pop('bottom', None); ${win}.show(_k)`);
    await settle();
    shown = await arrangement();
    check("f3.panel_goes_when_the_engine_says", shown.panels.length === 0 && shown.views.length === 1, shown.panels);

    // -- the mouse: click, double click, drag, the gutter --
    await control.eval(`_k.replace(0, len(_k), 'alpha beta gamma\\nsecond line here\\nthird'); ${win}.selections.set([(0, 0)])`);
    await settle();
    const mainId = (await ui()).mainView as number;
    let at = await pointAt(mainId, 2, 7);
    await mouseAt((at?.x ?? 0) + 1, at?.y ?? 0);
    u = await ui();
    check("f4.click_puts_the_cursor", at !== null && JSON.stringify(u.selections) === "[[2,7,2,7]]", { at, selections: u.selections });
    at = await pointAt(mainId, 1, 7);
    await mouseAt((at?.x ?? 0) + 1, at?.y ?? 0, 2);
    check("f4.double_click_selects_the_word", (await pyText(`${win}.selections.primary.text`)) === "'beta'", await pyText(`${win}.selections.primary.text`));
    const from = await pointAt(mainId, 1, 0);
    const to = await pointAt(mainId, 2, 6);
    await dragFrom((from?.x ?? 0), from?.y ?? 0, (to?.x ?? 0), to?.y ?? 0);
    const dragged = await pyText(`${win}.selections.primary.text`);
    check("f4.drag_selects", dragged === "'alpha beta gamma\\nsecond'", dragged);
    // A quick drag: the button comes up before the frame in which the movement would have been sent.
    const q0 = await pointAt(mainId, 3, 0);
    const q1 = await pointAt(mainId, 3, 5);
    contents.sendInputEvent({ type: "mouseDown", x: Math.round(q0?.x ?? 0), y: Math.round(q0?.y ?? 0), button: "left", clickCount: 1 });
    contents.sendInputEvent({ type: "mouseMove", x: Math.round((q1?.x ?? 0) + 2), y: Math.round(q1?.y ?? 0), button: "left", modifiers: ["leftbuttondown"] });
    contents.sendInputEvent({ type: "mouseUp", x: Math.round((q1?.x ?? 0) + 2), y: Math.round(q1?.y ?? 0), button: "left", clickCount: 1 });
    await frames(6);
    await settle();
    const quick = await pyText(`${win}.selections.primary.text`);
    check("f4.a_quick_drag_selects_too", quick === "'third'", quick);
    const gutterBox = await js<number[]>(
      "(() => { const r = document.querySelector('.rig-window .rig-line[data-line=\"3\"] .rig-gutter-col').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()",
    );
    await mouseAt(gutterBox[0] as number, gutterBox[1] as number);
    const afterGutter = (await ui()).chrome.message;
    check("f4.gutter_click", afterGutter.startsWith("Breakpoint at line 3"), afterGutter);
    await mouseAt(gutterBox[0] as number, gutterBox[1] as number);
    const mouseSent = (await js<{ mouse: { sent: number } }>("window.rigDebug.snapshot()")).mouse.sent;
    check("f4.mouse_events_sent", mouseSent >= 8, mouseSent);

    // -- folding: a twist in the gutter, hidden lines, moving over a closed fold (ALG-38) --
    {
      await control.eval(
        `from rig import modes as _modes\n` +
          `_fo = ed.buffers.new('fold.py', 'import os\\n\\ndef f():\\n    a = 1\\n    b = 2\\n    return a + b\\n\\nx = f()\\n')\n` +
          `_fo.options.tree_sitter = 'never'\n_fo.set_mode(_modes.lookup('python'))\n${win}.show(_fo)\n${win}.selections.set([(0, 0)])`,
      );
      await settle();
      interface FoldRow { line: number; top: number; bottom: number; twist: string | null; number: string | null; text: string }
      const foldRows = () =>
        js<FoldRow[]>(
          "[...document.querySelectorAll('.rig-window .rig-line')].map((el) => { const r = el.getBoundingClientRect(); return { line: Number(el.dataset.line), top: r.top, bottom: r.bottom, " +
            "twist: el.querySelector('.rig-gutter-col[data-column=\"fold\"]')?.textContent ?? null, number: el.querySelector('[data-kind=\"numbers\"]')?.textContent ?? null, " +
            "text: el.querySelector('.rig-content')?.textContent ?? '' }; })",
        );
      const rowOf = (rows: FoldRow[], line: number) => rows.find((row) => row.line === line);
      const twistOf = async (line: number) =>
        js<number[]>(
          `(() => { const r = document.querySelector('.rig-window .rig-line[data-line="${line}"] .rig-gutter-col[data-column="fold"]').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`,
        );
      let foldShown = await foldRows();
      check(
        "fold.a_twist_on_the_line_that_can_be_folded",
        rowOf(foldShown, 3)?.twist === "▾" && rowOf(foldShown, 1)?.twist === "" && foldShown.length === 9,
        foldShown.map((row) => [row.line, row.twist]),
      );
      let twist = await twistOf(3);
      await mouseAt(twist[0] as number, twist[1] as number);
      await settle();
      foldShown = await foldRows();
      const first = rowOf(foldShown, 3);
      const after = rowOf(foldShown, 7);
      check(
        "fold.a_click_on_the_twist_hides_the_lines",
        first?.twist === "▸" && first.text.includes("…") &&
          !rowOf(foldShown, 4) && !rowOf(foldShown, 5) && !rowOf(foldShown, 6) &&
          after !== undefined && Math.abs(after.top - first.bottom) <= 1 && first.number === "3" && after.number === "7",
        foldShown,
      );
      check("fold.the_count_of_lines_is_the_buffers", (await view()).lineCount === 9, (await view()).lineCount);
      await shot("8-fold-closed");
      // Down from the fold's first line arrives at the line after the fold, and up comes back.
      await control.eval(`${win}.selections.set([(_fo.line_start(3),) * 2])`);
      await settle();
      press("Down");
      await settle();
      const below = (await ui()).selections;
      press("Up");
      await settle();
      const back = (await ui()).selections;
      check(
        "fold.down_and_up_step_over_a_closed_fold",
        JSON.stringify(below) === "[[7,0,7,0]]" && JSON.stringify(back) === "[[3,0,3,0]]" && (await pyText("len(__import__('rig.folding').folding.of(_fo).closed)")) === "1",
        { below, back },
      );
      twist = await twistOf(3);
      await mouseAt(twist[0] as number, twist[1] as number);
      await settle();
      foldShown = await foldRows();
      check(
        "fold.a_second_click_shows_them_again",
        rowOf(foldShown, 3)?.twist === "▾" && rowOf(foldShown, 5)?.text === "    b = 2" && foldShown.length === 9,
        foldShown.map((row) => [row.line, row.twist, row.text]),
      );
      await control.eval(`${win}.show(_k)\ned.buffers.kill(_fo)`);
      await settle();
    }

    // -- sticky scroll: the first lines of the enclosing scopes, pinned at the top (ALG-45) --
    {
      // A class from line 1 to line 73 that holds `area`, lines 2 to 62, and
      // `edge`, lines 63 to 73, and lines after it to scroll into.
      await control.eval(
        `_stt = 'class Shape:\\n    def area(self):\\n' + ''.join(f'        a{n} = {n}\\n' for n in range(3, 63))` +
          ` + '    def edge(self):\\n' + ''.join(f'        e{n} = {n}\\n' for n in range(64, 74))` +
          ` + '\\n\\n' + ''.join(f'tail{n} = {n}\\n' for n in range(76, 200))\n` +
          `_st = ed.buffers.new('sticky.py', _stt)\n_st.options.tree_sitter = 'never'\n_st.set_mode(_modes.lookup('python'))\n` +
          `${win}.show(_st)\n${win}.selections.set([(0, 0)])`,
      );
      await settle();
      interface Pinned {
        lines: number[];
        text: string[];
        numbers: (string | null)[];
        tops: number[]; // below the top of the view
        heights: number[];
        last: boolean[];
        row: number; // the height of a line of the text
        scrollTop: number;
      }
      const pinnedNow = () =>
        js<Pinned>(
          `(() => { const v = document.querySelector('.rig-window .rig-view'); const s = v.querySelector('.rig-scroller'); const top = s.getBoundingClientRect().top;
            const rows = [...v.querySelectorAll('.rig-sticky-row')].sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
            const line = v.querySelector('.rig-lines .rig-line');
            return { lines: rows.map((el) => Number(el.dataset.stickyLine)), text: rows.map((el) => el.querySelector('.rig-content').textContent),
              numbers: rows.map((el) => el.querySelector('[data-kind="numbers"]')?.textContent ?? null),
              tops: rows.map((el) => el.getBoundingClientRect().top - top), heights: rows.map((el) => el.getBoundingClientRect().height),
              last: rows.map((el) => el.classList.contains('rig-sticky-last')), row: line ? line.getBoundingClientRect().height : 0, scrollTop: s.scrollTop }; })()`,
        );
      // Where a line of the text is drawn, below the top of the view; null if it has no element.
      const lineTop = (line: number) =>
        js<number | null>(
          `(() => { const v = document.querySelector('.rig-window .rig-view'); const el = v.querySelector('.rig-lines .rig-line[data-line="${line}"]');
            return el ? el.getBoundingClientRect().top - v.querySelector('.rig-scroller').getBoundingClientRect().top : null; })()`,
        );
      const scrollTo = async (pixels: number) => {
        await js<void>(`document.querySelector('.rig-window .rig-view .rig-scroller').scrollTop = ${pixels}`);
        await frames(3);
        await settle();
      };
      const near = (a: number | null | undefined, b: number) => typeof a === "number" && Math.abs(a - b) <= 1.5;
      const atTop = await pinnedNow();
      const row = atTop.row;
      check("sticky.nothing_is_pinned_at_the_top_of_the_text", atTop.lines.length === 0 && row > 0, atTop);

      // Into the middle of `area`: the class and the method are pinned, and the cursor's line is in sight below them.
      await control.eval(`${win}.selections.set([(_st.line_start(40),) * 2])\n${win}.reveal(None, 'center')`);
      await settle();
      const inside = await pinnedNow();
      const cursorY = await lineTop(40);
      check(
        "sticky.the_first_lines_of_the_enclosing_scopes_are_pinned",
        JSON.stringify(inside.lines) === "[1,2]" && JSON.stringify(inside.text) === '["class Shape:","    def area(self):"]' &&
          JSON.stringify(inside.numbers) === '["1","2"]' && near(inside.tops[0], 0) && near(inside.tops[1], row) &&
          near(inside.heights[0], row) && near(inside.heights[1], row) && JSON.stringify(inside.last) === "[false,true]" &&
          cursorY !== null && cursorY >= 2 * row - 1.5,
        { inside, cursorY },
      );
      await shot("8-sticky");

      // `top` is directly below the pinned rows, and that line is the first that the engine is told is in view.
      await control.eval(`${win}.reveal(_st.line_start(40), 'top')`);
      await settle();
      const topped = await lineTop(40);
      const firstSeen = await pyText(`${win}.viewport[0]`);
      check("sticky.a_line_revealed_at_the_top_is_below_the_pinned_rows", near(topped, 2 * row) && firstSeen === "40", { topped, row, firstSeen });
      // The cursor goes up a line: the view scrolls a row, and the cursor is not under the pinned rows.
      press("Up");
      await settle();
      const wentUp = { selections: (await ui()).selections, at: await lineTop(39), pinned: (await pinnedNow()).lines };
      check(
        "sticky.a_cursor_that_moves_up_is_not_left_under_them",
        JSON.stringify(wentUp.selections) === "[[39,0,39,0]]" && near(wentUp.at, 2 * row) && JSON.stringify(wentUp.pinned) === "[1,2]",
        wentUp,
      );

      // The last line of `area` is 12 pixels below the second slot's top: its row is pushed up by the line after it.
      await scrollTo(61 * row - 12);
      const pushed = await pinnedNow();
      check(
        "sticky.the_text_below_a_scope_pushes_its_row_out",
        JSON.stringify(pushed.lines) === "[1,2]" && near(pushed.tops[0], 0) && near(pushed.tops[1], 61 * row - pushed.scrollTop) &&
          (pushed.tops[1] as number) < row - 4 && (pushed.tops[1] as number) > 4,
        pushed,
      );
      // `def edge` has gone under the second slot, and is pinned there.
      await scrollTo(62 * row + 6);
      const next = await pinnedNow();
      check("sticky.the_next_scope_takes_the_slot", JSON.stringify(next.lines) === "[1,63]" && near(next.tops[1], row) && next.text[1] === "    def edge(self):", next);
      // Past the end of the class, nothing is pinned.
      await scrollTo(90 * row);
      const past = await pinnedNow();
      check("sticky.nothing_is_pinned_below_the_last_scope", past.lines.length === 0, past);

      // A click on a pinned row goes to its line, at the name, and the place that was left can be gone back to.
      await control.eval(`${win}.selections.set([(_st.line_start(50),) * 2])\n${win}.reveal(None, 'center')`);
      await settle();
      const before = await pinnedNow();
      const target = await js<number[]>(
        `(() => { const r = [...document.querySelectorAll('.rig-window .rig-view .rig-sticky-row')].find((el) => el.dataset.stickyLine === '2').querySelector('.rig-content').getBoundingClientRect(); return [r.left + 60, r.top + r.height / 2]; })()`,
      );
      await mouseAt(target[0] as number, target[1] as number);
      await settle();
      const clicked = { before: before.lines, selections: (await ui()).selections, pinned: (await pinnedNow()).lines, at: await lineTop(2) };
      await control.call("engine.call", "jump_back", []);
      await settle();
      const back = (await ui()).selections;
      check(
        "sticky.a_click_on_a_pinned_row_goes_to_its_line_and_leaves_a_jump",
        JSON.stringify(clicked.before) === "[1,2]" && JSON.stringify(clicked.selections) === "[[2,8,2,8]]" && clicked.at !== null &&
          !clicked.pinned.includes(2) && JSON.stringify(back) === "[[50,0,50,0]]",
        { clicked, back },
      );

      // A drag that begins in the text and goes up over a pinned row goes on selecting: the
      // point is the text under the row, and the view scrolls up to show where the drag has got to.
      await control.eval(`${win}.selections.set([(_st.line_start(50),) * 2])\n${win}.reveal(_st.line_start(40), 'top')`);
      await settle();
      const from = await pointAt(mainId, 44, 10);
      const over = await js<number[]>(
        `(() => { const r = [...document.querySelectorAll('.rig-window .rig-view .rig-sticky-row')].find((el) => el.dataset.stickyLine === '2').querySelector('.rig-content').getBoundingClientRect(); return [r.left + 60, r.top + r.height / 2]; })()`,
      );
      await dragFrom(from?.x ?? 0, from?.y ?? 0, over[0] as number, over[1] as number);
      const dragged = (await ui()).selections[0] ?? [0, 0, 0, 0];
      check(
        "sticky.a_drag_from_the_text_goes_on_over_a_pinned_row",
        from !== null && dragged[0] === 44 && dragged[1] === 10 && dragged[2] < 40 && dragged[2] > 2,
        { from, over, dragged },
      );

      // With the option off nothing is pinned, and the first line in view is the one at the top.
      await control.eval(`${win}.selections.set([(_st.line_start(40),) * 2])\n${win}.reveal(_st.line_start(40), 'top')`);
      await settle();
      await control.call("engine.call", "view.toggle_sticky_scroll", []);
      await settle();
      const off = { pinned: (await pinnedNow()).lines, first: await pyText(`${win}.viewport[0]`) };
      await control.call("engine.call", "view.toggle_sticky_scroll", []);
      await settle();
      const on = (await pinnedNow()).lines;
      check("sticky.the_option_turns_it_off", off.pinned.length === 0 && off.first === "38" && JSON.stringify(on) === "[1,2]", { off, on });
      await control.eval(`${win}.show(_k)\ned.buffers.kill(_st)`);
      await settle();
    }

    // -- search: a box of its own over the corner of the window, not the message strip --
    await control.eval(`_k.replace(0, len(_k), 'alpha beta gamma\\nsecond line here\\nthird beta'); ${win}.selections.set([(0, 0)])`);
    await settle();
    press("s", ["control"]);
    await settle();
    type("beta");
    await settle();
    interface SearchBox { label: string; text: string; rect: number[] }
    const searching = (await js<{ chrome: { search: SearchBox | null; prompt: string | null; keys: string } }>("window.rigDebug.snapshot()")).chrome;
    await shot("7-search");
    const wsNow = (await arrangement()).workspace;
    check(
      "f4.search_box",
      searching.search !== null && searching.search.label === "Search [1/2]: " && searching.search.text === "beta" && searching.prompt === null &&
        searching.keys === "" && (searching.search.rect[0] as number) > (wsNow[2] as number) / 2 && (searching.search.rect[1] as number) < 40 &&
        (await pyText(`${win}.selections.primary.text`)) === "'beta'" && (await ui()).focus !== mainId,
      { searching, selected: await pyText(`${win}.selections.primary.text`) },
    );
    // The three switches of the search are buttons in the box: a click turns
    // one on, the pattern is then a regular expression, and the box stays open.
    interface SearchSwitch { name: string; text: string; on: boolean; rect: number[] }
    const switchesNow = async (): Promise<{ label: string; text: string; failing: boolean; rect: number[]; switches: SearchSwitch[] } | null> =>
      (await js<{ chrome: { search: { label: string; text: string; failing: boolean; rect: number[]; switches: SearchSwitch[] } | null } }>("window.rigDebug.snapshot()")).chrome.search;
    const switchesOff = await switchesNow();
    const regexpSwitch = switchesOff?.switches.find((s) => s.name === "regexp");
    const midOf = (r: number[]): [number, number] => [(r[0] as number) + (r[2] as number) / 2, (r[1] as number) + (r[3] as number) / 2];
    if (regexpSwitch) await mouseAt(...midOf(regexpSwitch.rect));
    await settle();
    type(".");
    await settle();
    const switchesOn = await switchesNow();
    await shot("7b-search-switches");
    const box = switchesOff?.rect ?? [0, 0, 0, 0];
    check(
      "f4.search_switches",
      switchesOff !== null && switchesOn !== null &&
        switchesOff.switches.map((s) => `${s.text}:${s.on}`).join(" ") === ".*:false Aa:false W:false" &&
        switchesOn.switches.map((s) => `${s.text}:${s.on}`).join(" ") === ".*:true Aa:false W:false" &&
        // Inside the box, at its right, on the row of the pattern.
        switchesOff.switches.every((s) => (s.rect[0] as number) > (box[0] as number) + (box[2] as number) / 2 &&
          (s.rect[0] as number) + (s.rect[2] as number) <= (box[0] as number) + (box[2] as number) &&
          (s.rect[1] as number) >= (box[1] as number) && (s.rect[3] as number) > 8 && (s.rect[2] as number) > 8) &&
        switchesOn.text === "beta." && switchesOn.label === "Search [1/1]: " && !switchesOn.failing && (await ui()).focus !== mainId &&
        (await pyText(`${win}.selections.primary.text`)) === "'beta '",
      { switchesOff, switchesOn, selected: await pyText(`${win}.selections.primary.text`) },
    );
    // A pattern that is no regular expression is said in the label, in the colour of an error.
    press("Backspace");
    type("(");
    await settle();
    const badPattern = await switchesNow();
    await shot("7c-search-bad-pattern");
    // The label is long: the switches are still in the box, where they were.
    check(
      "f4.search_bad_pattern",
      badPattern !== null && badPattern.label === "Bad pattern (missing ), unterminated subpattern): " && badPattern.failing &&
        JSON.stringify(badPattern.switches.map((s) => s.rect)) === JSON.stringify(switchesOn?.switches.map((s) => s.rect)) &&
        JSON.stringify(badPattern.rect) === JSON.stringify(box),
      badPattern,
    );
    press("Backspace");
    await settle();
    const regexpOn = (await switchesNow())?.switches.find((s) => s.name === "regexp");
    if (regexpOn) await mouseAt(...midOf(regexpOn.rect));
    await settle();
    const switchedBack = await switchesNow();
    const keptSwitches = await pyText("(lambda s: (s.regexp, s.case, s.word))(__import__('rig.std.search').std.search.switches())");
    check(
      "f4.search_switch_off_again",
      switchedBack !== null && switchedBack.switches.every((s) => !s.on) && switchedBack.label === "Search [1/2]: " && switchedBack.text === "beta",
      { switchedBack, keptSwitches, message: (await ui()).chrome.message },
    );
    press("s", ["control"]);
    await settle();
    const second2 = (await js<{ chrome: { search: SearchBox | null } }>("window.rigDebug.snapshot()")).chrome.search;
    press("Return");
    await settle();
    const afterSearch = (await js<{ chrome: { search: SearchBox | null } }>("window.rigDebug.snapshot()")).chrome.search;
    check(
      "f4.search_box_closes",
      second2?.label === "Search [2/2]: " && afterSearch === null && (await ui()).focus === mainId &&
        (await pyText(`${win}.buffer.line_of(${win}.cursor.pos)`)) === "3",
      { second2, afterSearch },
    );

    // -- splits: two windows, a divider that drags, a click that changes focus --
    press("x", ["control"]);
    press("2");
    await settle();
    shown = await arrangement();
    const twoWindows = shown.views.filter((v) => v.name === "keys");
    check(
      "f3.split_shows_two_windows",
      twoWindows.length === 2 && shown.dividers.length === 1 && twoWindows.every((v) => v.modeline.includes("keys")) &&
        twoWindows.filter((v) => v.focused).length === 1 && Math.abs((twoWindows[0]?.rect[3] ?? 0) - (twoWindows[1]?.rect[3] ?? 99)) <= 8,
      { views: twoWindows.map((v) => ({ id: v.id, rect: v.rect, focused: v.focused })), dividers: shown.dividers },
    );
    await shot("2-split");
    const bar = shown.dividers[0] as number[];
    const [bx, by] = centre(bar);
    await dragFrom(bx, by, bx, by - 120);
    const ratios = await pyJson<number[]>(`${fr}.root.ratios`);
    shown = await arrangement();
    const resized = shown.views.filter((v) => v.name === "keys").sort((a, b) => (a.rect[1] as number) - (b.rect[1] as number));
    check(
      "f3.divider_drag_resizes",
      ratios.length === 2 && (ratios[0] as number) < 0.4 && (resized[0]?.rect[3] ?? 999) + 60 < (resized[1]?.rect[3] ?? 0),
      { ratios, heights: resized.map((v) => v.rect[3]) },
    );
    const unfocused = resized.find((v) => !v.focused);
    const [ux, uy] = centre(unfocused?.rect ?? [0, 0, 0, 0]);
    await mouseAt(ux, uy - 10);
    const focusNow = (await ui()).focus;
    check("f3.click_focuses_the_other_window", unfocused !== undefined && focusNow === unfocused.id, { focusNow, wanted: unfocused?.id });
    press("x", ["control"]);
    press("1");
    await settle();
    check("f3.one_window_again", (await arrangement()).views.length === 1);

    // -- panels: a docked one with tabs, acted on with the mouse --
    await control.eval(
      `_p1 = ed.buffers.new('*one*', 'first tab'); _p2 = ed.buffers.new('*two*', 'second tab')\n` +
        `from rig import panels as _pn\n_v1 = _pn.place(${fr}, _p1, 'help', focus=False); _v2 = _pn.place(${fr}, _p2, 'help', focus=False)`,
    );
    await settle();
    shown = await arrangement();
    let side = shown.panels.find((p) => p.name === "side");
    const mainRect = shown.views.find((v) => v.name === "keys")?.rect ?? [0, 0, 0, 0];
    check(
      "f3.docked_panel_with_tabs",
      side !== undefined && !side.floating && JSON.stringify(side.tabs) === '["*one*","*two*"]' && side.active === "*two*" &&
        (side.rect[0] as number) >= (mainRect[0] as number) + (mainRect[2] as number) - 2 &&
        (shown.views.find((v) => v.name === "*two*")?.text ?? "") === "second tab",
      { side, mainRect },
    );
    await shot("3-side-panel");
    const rebuildsBefore = (await js<{ layoutRebuilds: number }>("window.rigDebug.snapshot()")).layoutRebuilds;
    const tabPoint = await js<number[]>(
      "(() => { const r = [...document.querySelectorAll('.rig-tab')].find((t) => t.textContent.includes('*one*')).getBoundingClientRect(); return [r.left + 12, r.top + r.height / 2]; })()",
    );
    await mouseAt(tabPoint[0] as number, tabPoint[1] as number);
    shown = await arrangement();
    side = shown.panels.find((p) => p.name === "side");
    check(
      "f3.tab_click_asks_the_engine",
      side?.active === "*one*" && (await pyText(`${fr}.panels['side'].active.buffer.name`)) === "'*one*'" &&
        (await js<{ layoutRebuilds: number }>("window.rigDebug.snapshot()")).layoutRebuilds > rebuildsBefore,
      { active: side?.active },
    );
    const floatPoint = await js<number[]>(
      "(() => { const r = document.querySelector('.rig-tab-tool[data-action=\"float\"]').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()",
    );
    await mouseAt(floatPoint[0] as number, floatPoint[1] as number);
    shown = await arrangement();
    side = shown.panels.find((p) => p.name === "side");
    const ws = shown.workspace;
    await shot("4-floating-panel");
    check(
      "f3.floating_panel",
      side !== undefined && side.floating && (await pyText(`${fr}.panels['side'].mode`)) === "'floating'" &&
        (side.rect[0] as number) > (ws[0] as number) + 40 && (side.rect[0] as number) + (side.rect[2] as number) < (ws[0] as number) + (ws[2] as number) - 40 &&
        (shown.views.find((v) => v.name === "keys")?.rect[2] ?? 0) > (ws[2] as number) - 4,
      { side, workspace: ws },
    );
    // Drag its tab strip to the bottom edge: it docks there.
    const stripPoint = await js<number[]>(
      "(() => { const r = document.querySelector('.rig-floating .rig-tabs').getBoundingClientRect(); return [r.left + r.width * 0.6, r.top + r.height / 2]; })()",
    );
    await dragFrom(stripPoint[0] as number, stripPoint[1] as number, (ws[0] as number) + (ws[2] as number) / 2, (ws[1] as number) + (ws[3] as number) - 12);
    shown = await arrangement();
    side = shown.panels.find((p) => p.name === "side");
    check(
      "f3.drag_docks_at_a_side",
      side !== undefined && !side.floating && (await pyText(`(${fr}.panels['side'].mode, ${fr}.panels['side'].side)`)) === "('docked', 'bottom')" &&
        (side.rect[1] as number) > (ws[1] as number) + (ws[3] as number) / 2,
      { side },
    );
    // A tab's × takes a click over 24 by 24 pixels (doc/CONSISTENCY.md stage 6).
    await targetsCheck("a11y.a_tabs_close_button_is_24_by_24", [".rig-tab-close"]);
    const closePoint = await js<number[]>(
      "(() => { const r = document.querySelector('.rig-tab-active .rig-tab-close').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()",
    );
    await mouseAt(closePoint[0] as number, closePoint[1] as number);
    shown = await arrangement();
    check("f3.close_button_closes_a_tab", JSON.stringify(shown.panels.find((p) => p.name === "side")?.tabs) === '["*two*"]', shown.panels);
    await control.eval(`${fr}.panels.pop('side'); ed.buffers.kill(_p1); ed.buffers.kill(_p2)`);
    await settle();

    // -- a terminal (doc/TERMINAL.md): a program on a pseudo-terminal, in a panel at the bottom --
    if (process.platform !== "win32") {
      const terms = "[b for b in ed.buffers if b.locals.get('terminal') is not None]";
      const term = `${terms}[-1].locals['terminal']`;
      // Until the newest terminal's text has WANT in it, which a program writes when it will.
      const termHas = async (want: string) => {
        for (let i = 0; i < 400; i++) {
          if ((await pyText(`${JSON.stringify(want)} in ${term}.buffer.text`)) === "True") return true;
          await frames(2);
        }
        return false;
      };
      // A shell that is the same everywhere, with a prompt that can be waited for.
      await control.eval(
        "_ts = (ed.options.terminal_shell, ed.options.terminal_shell_arguments)\n" +
          "ed.options.terminal_shell = '/bin/sh'; ed.options.terminal_shell_arguments = []\n" +
          "import os as _os; _os.environ['PS1'] = 'ready> '; _os.environ['ENV'] = ''",
      );
      await control.call("engine.call", "terminal.toggle", []);
      const prompted = await termHas("ready> ");
      await settle();
      shown = await arrangement();
      let termPanel = shown.panels.find((p) => p.name === "terminal");
      const termView = shown.views.find((v) => v.inPanel === "terminal");
      const area = shown.workspace;
      const share = termPanel ? (termPanel.rect[3] as number) / (area[3] as number) : 0;
      check(
        "terminal.opens_in_a_panel_at_the_bottom",
        prompted && termPanel !== undefined && !termPanel.floating && JSON.stringify(termPanel.tabs) === '["sh"]' &&
          Math.abs((termPanel.rect[1] as number) + (termPanel.rect[3] as number) - ((area[1] as number) + (area[3] as number))) <= 2 &&
          share > 0.2 && share < 0.3 && termView !== undefined && termView.focused && termView.text.includes("ready> "),
        { prompted, termPanel, area, termView },
      );
      // The screen is as many columns and rows as the view has room for, and the program is told.
      interface Grid { rows: number; cols: number; top: number; scrollerTop: number; atEnd: boolean; cursor: string }
      const grid = () =>
        js<Grid>(
          `(() => { const v = document.querySelector('.rig-panel[data-name="terminal"] .rig-view'); const s = v.querySelector('.rig-scroller');
            const lines = [...v.querySelectorAll('.rig-lines > .rig-line')]; const prompt = lines.findLast((l) => l.textContent.startsWith('ready> '));
            const range = document.createRange(); range.selectNodeContents(prompt.querySelector('.rig-content'));
            const cell = range.getBoundingClientRect().width / prompt.textContent.length; const height = prompt.getBoundingClientRect().height;
            const rows = Math.floor(s.clientHeight / height + 0.01);
            const first = lines.find((l) => Number(l.dataset.line) === Number(lines.at(-1).dataset.line) - rows + 1);
            return { rows, cols: Math.floor(prompt.querySelector('.rig-content').getBoundingClientRect().width / cell + 0.01),
              top: first ? first.getBoundingClientRect().top : -1, scrollerTop: s.getBoundingClientRect().top,
              atEnd: s.scrollTop >= s.scrollHeight - s.clientHeight - 1, cursor: v.querySelector('.rig-cursor')?.className ?? '' }; })()`,
        );
      let cells = await grid();
      const size = await pyText(`(${term}.screen.cols, ${term}.screen.rows)`);
      type("stty size");
      press("Return");
      const told = await termHas(`${cells.rows} ${cells.cols}`);
      await settle();
      check("terminal.screen_is_the_size_of_its_view", size === `(${cells.cols}, ${cells.rows})` && cells.rows >= 3 && cells.cols >= 20 && told, { size, cells, told });
      // What scrolls off is above the screen, and the screen stays where it is: its first row at the top of the view.
      type("seq 1 300");
      press("Return");
      const counted = await termHas("\n300\n");
      await settle();
      await frames(4);
      cells = await grid();
      const kept = await pyText(`(${term}.base > 250, ${term}.buffer.line_count == ${term}.base + ${term}.screen.rows)`);
      check(
        "terminal.follows_what_is_written",
        counted && cells.atEnd && Math.abs(cells.top - cells.scrollerTop) <= 1 && kept === "(True, True)" && cells.cursor.includes("rig-cursor-block"),
        { counted, cells, kept },
      );
      await shot("3b-terminal");
      // Keys that are the editor's elsewhere are the program's here.
      type("cat -v");
      press("Return");
      press("x", ["control"]);
      press("f", ["control"]);
      press("Up");
      press("Return");
      const passed = await termHas("^X^F^[[A");
      await settle();
      check("terminal.keys_go_to_the_program", passed && (await snap()).view !== null && (await js<boolean>("window.rigDebug.snapshot().chrome.prompt === null")), { passed });
      press("c", ["control"]);
      await settle();
      // The button beside the tabs opens another, and a tab's own button closes it and stops its program.
      const toolPoint = await js<number[]>(
        `(() => { const r = document.querySelector('.rig-panel[data-name="terminal"] .rig-tab-tool[data-action="new_tab"]').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`,
      );
      await mouseAt(toolPoint[0] as number, toolPoint[1] as number);
      const second = (await termHas("ready> ")) && (await pyText(`len(${terms})`)) === "2";
      await settle();
      shown = await arrangement();
      termPanel = shown.panels.find((p) => p.name === "terminal");
      check("terminal.button_opens_another", second && JSON.stringify(termPanel?.tabs) === '["sh","sh 2"]' && termPanel?.active === "sh 2", { second, termPanel });
      const termClose = await js<number[]>(
        `(() => { const r = document.querySelector('.rig-panel[data-name="terminal"] .rig-tab-active .rig-tab-close').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`,
      );
      await mouseAt(termClose[0] as number, termClose[1] as number);
      shown = await arrangement();
      termPanel = shown.panels.find((p) => p.name === "terminal");
      check("terminal.close_button_closes_one", JSON.stringify(termPanel?.tabs) === '["sh"]' && (await pyText(`len(${terms})`)) === "1", { termPanel });
      // The wheel over a terminal whose program has the whole screen is that program's, though a window has the keyboard.
      await control.eval(
        `${fr}.focus_view(${fr}.window)\nfrom rig.std.terminal import open_terminal as _ot\n` +
          `_ot(${fr}, ['/bin/sh', '-c', "printf '\\\\033[?1049h'; exec cat -v"], focus=False)`,
      );
      let whole = false;
      for (let i = 0; i < 400 && !whole; i++) {
        whole = (await pyText(`${term}.screen.alternate`)) === "True";
        await frames(2);
      }
      await settle();
      const over = await js<number[]>(
        `(() => { const r = document.querySelector('.rig-panel[data-name="terminal"] .rig-scroller').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`,
      );
      contents.sendInputEvent({ type: "mouseWheel", x: Math.round(over[0] as number), y: Math.round(over[1] as number), deltaX: 0, deltaY: -240, canScroll: true });
      const wheeled = (await termHas("^[[B")) || (await pyText(`'^[[A' in ${term}.buffer.text`)) === "True";
      await settle();
      shown = await arrangement();
      check(
        "terminal.wheel_goes_to_a_program_with_the_whole_screen",
        whole && wheeled && shown.views.some((v) => v.name === "keys" && v.focused),
        { whole, wheeled, text: (await pyText(`${term}.buffer.text[:80]`)) },
      );
      await control.eval(`ed.buffers.kill(${terms}[-1]); ${fr}.focus_view(${fr}.panels['terminal'].active)`);
      await settle();
      // The command hides the panel from inside it, and shows it again with what was in it.
      await control.call("engine.call", "terminal.toggle", []);
      await settle();
      shown = await arrangement();
      const hidden = shown.panels.every((p) => p.name !== "terminal") && shown.views.some((v) => v.name === "keys" && v.focused);
      await control.call("engine.call", "terminal.toggle", []);
      await settle();
      shown = await arrangement();
      const back = shown.views.find((v) => v.inPanel === "terminal");
      check("terminal.is_hidden_and_shown", hidden && back !== undefined && back.focused && back.text.includes("300"), { hidden, back: back?.text.slice(-200) });
      await control.eval(
        `for _t in ${terms}: ed.buffers.kill(_t)\n${fr}.panels.pop('terminal', None); ed.options.terminal_shell, ed.options.terminal_shell_arguments = _ts; ${fr}.focus_view(${fr}.window)`,
      );
      await settle();
      shown = await arrangement();
      check("terminal.goes_when_closed", shown.panels.every((p) => p.name !== "terminal") && shown.views.some((v) => v.name === "keys" && v.focused), shown.panels);
    }

    // -- a build (ENGINE 11.4): its output in the bottom panel, and a click on a place it names --
    // (The command line is one for a POSIX shell.)
    if (process.platform !== "win32") {
      await control.eval(
        "import tempfile as _tf, os as _os\n" +
          "_bd = _os.path.realpath(_tf.mkdtemp())\n" +
          "open(_bd + '/broken.py', 'w').write('one\\ntwo words\\nthree\\n')\n" +
          "_bs = ed.options.build_save; ed.options.build_save = 'no'",
      );
      // The line is in red, as a compiler's is, and names line 2 and column 5 of the file.
      const line = `printf '\\033[31m%s:2:5: E1 bad\\033[0m\\n' "$RIG_SMOKE_FILE"`;
      await control.eval(`_os.environ['RIG_SMOKE_FILE'] = _bd + '/broken.py'`);
      await control.call("engine.call", "build.run", [line]);
      const built = "[b for b in ed.buffers if b.locals.get('build') is not None][-1]";
      for (let i = 0; i < 400; i++) {
        if ((await pyText(`${built}.locals['build'].process.running`)) === "False") break;
        await frames(2);
      }
      await settle();
      shown = await arrangement();
      const buildView = shown.views.find((v) => v.name.startsWith("*build"));
      const buildPanel = shown.panels.find((p) => p.name === buildView?.inPanel);
      const area = shown.workspace;
      const text = buildView?.text ?? "";
      // Where the place is in the output: its line, and its column in that line.
      const where = /\((\d+), (\d+)\)/.exec(await pyText(`${built}.line_offset(${built}.text.index('broken.py:2:5'))`));
      const [row, column] = where ? [Number(where[1]), Number(where[2])] : [0, 0];
      const at = buildView && where ? await pointAt(buildView.id, row, column + 3) : null;
      const after = buildView && where ? await pointAt(buildView.id, row, column + 16) : null;
      // The place has the colour of a link, and the rest of the line the red it was written in.
      const colours =
        at && after
          ? await js<{ link: string; rest: string; body: string }>(
              `(() => { const c = (x, y) => getComputedStyle(document.elementFromPoint(x, y)).color;` +
                ` return { link: c(${at.x + 1}, ${at.y}), rest: c(${after.x + 1}, ${after.y}), body: getComputedStyle(document.body).color }; })()`,
            )
          : null;
      check(
        "build.output_is_in_the_bottom_panel",
        buildView !== undefined && buildPanel !== undefined && !buildPanel.floating && !text.includes("\u001b") && where !== null && text.includes("1 place found") &&
          Math.abs((buildPanel.rect[1] as number) + (buildPanel.rect[3] as number) - ((area[1] as number) + (area[3] as number))) <= 2 &&
          colours !== null && colours.rest !== colours.body && colours.link !== colours.rest,
        { buildView, buildPanel, area, colours },
      );
      await shot("5b-build");
      // A double click, as a hand makes one: the first click of it, then the second.
      await mouseAt(at?.x ?? 0, at?.y ?? 0, 1);
      await mouseAt(at?.x ?? 0, at?.y ?? 0, 2);
      const went = await pyText(`(${fr}.window.buffer.name, ${fr}.window.buffer.line_offset(${fr}.window.cursor.pos), ed.view is ${fr}.window)`);
      check("build.a_click_on_a_place_goes_to_it", went === "('broken.py', (2, 4), True)", { went, at });
      await control.eval(
        `for _b in [${built}, ed.buffers.get('broken.py')]:\n    if _b is not None: ed.buffers.kill(_b)\n${fr}.panels.pop('bottom', None)\n` +
          `${win}.show(_k); ${fr}.focus_view(${fr}.window); ed.options.build_save = _bs; _os.environ.pop('RIG_SMOKE_FILE', None)`,
      );
      await settle();
    }

    // -- margins, a maximum width, paragraph attributes, an embedded minibuffer --
    const plainLeft = await js<number>("document.querySelector('.rig-window .rig-content').getBoundingClientRect().left");
    await control.eval(
      `_k.replace(0, len(_k), 'Title\\nbody')\n_k.locals['margins'] = {'left': 4, 'right': 2}; _k.locals['max_width'] = 30\n` +
        `_al = _k.layer('para').add(0, 5, line={'align': 'center'}); _k.invalidate(0, len(_k))`,
    );
    await settle();
    const laid = await js<{ left: number; width: number; align: string; em: number }>(
      "(() => { const c = document.querySelector('.rig-window .rig-line[data-line=\"1\"] .rig-content'); const r = c.getBoundingClientRect(); return { left: r.left, width: r.width, align: getComputedStyle(c).textAlign, em: parseFloat(getComputedStyle(document.querySelector('.rig-frame')).fontSize) }; })()",
    );
    check(
      "f3.margins_max_width_and_alignment",
      laid.left > plainLeft + 3 * laid.em && Math.abs(laid.width - 30 * laid.em) < 2 && laid.align === "center",
      { plainLeft, ...laid },
    );
    await control.eval(`_al.remove(); _k.locals.pop('margins'); _k.locals.pop('max_width'); _k.invalidate(0, len(_k))`);
    await settle();
    await control.eval(
      `from rig.minibuffer import Minibuffer\n_k.replace(0, len(_k), 'Name: [] end')\n` +
        `_mb = Minibuffer(${fr}, placeholder='type here'); ${win}.embed(_mb, 7); ${fr}.focus_view(_mb.view)`,
    );
    await settle();
    type("hi");
    await settle();
    shown = await arrangement();
    await shot("6-inline-minibuffer");
    const embedded = shown.views.find((v) => v.inline);
    const host = shown.views.find((v) => v.name === "keys");
    check(
      "f3.inline_minibuffer",
      embedded !== undefined && embedded.text === "hi" && (await pyText("_mb.text")) === "'hi'" && host !== undefined &&
        (embedded.rect[0] as number) > (host.rect[0] as number) && (embedded.rect[1] as number) >= (host.rect[1] as number) - 1 &&
        (embedded.rect[3] as number) < 60,
      { embedded, hostRect: host?.rect },
    );
    await control.eval(`_mb.close(); ${fr}.focus_view(${win})`);
    await settle();
    check("f3.inline_minibuffer_goes", (await arrangement()).views.every((v) => !v.inline));

    // -- a conversation with an agent: its input cell (doc/ACP.md 22, F1) --
    // The scripted agent of the engine's tests answers.  The cell is a
    // multi-line minibuffer embedded at the end of the conversation.  The
    // checks before this one leave buffers unsaved, and the question about
    // them (doc/ACP.md 12.2) is the engine's tests' to check: it is not asked here.
    await control.eval(
      `import sys, tempfile, pathlib, rig\nfrom rig.std import agent as _agent\nfrom rig.agent.profiles import Profile as _Profile\n` +
        `_au = ed.options.agent_unsaved\ned.options.agent_unsaved = 'ignore'\n` +
        `_kit = pathlib.Path(rig.__file__).parent.parent / 'tests' / 'acpkit.py'\n_ad = pathlib.Path(tempfile.mkdtemp()).resolve()\n` +
        `_w0 = ${win}\n_as = _agent.open_session(${fr}, _Profile('kit', 'Scripted agent', (sys.executable, str(_kit), 'plain')), _ad) if _kit.exists() else None`,
    );
    if ((await pyText("_as is None")) === "True") {
      check("agent.input_cell", true, "skipped: this checkout has no scripted agent");
    } else {
      const agentState = async (want: string) => {
        for (let i = 0; i < 200 && (await pyText("_as.state")) !== `'${want}'`; i++) await frames(3);
        await control.eval("_as.flush()");
        await settle();
        return pyText("_as.state");
      };
      const started = await agentState("idle");
      const cellOf = async () => (await arrangement()).views.find((v) => v.inline);
      const empty = await cellOf();
      // The cell is narrower than its line and in the middle of it, two lines
      // tall while it holds fewer, and has a row for the mode and the model.
      const field = await js<{ box: number[]; line: number[]; scroller: number; row: number; info: string[]; infoBox: number[] } | null>(
        `(() => {
          const span = document.querySelector('.rig-inline-centred');
          const row = span && span.querySelector(':scope > .rig-inline-info');
          const scroller = span && span.querySelector('.rig-scroller');
          const inner = span && span.querySelector('.rig-view .rig-line');
          if (!span || !row || !scroller || !inner) return null;
          const box = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; };
          return { box: box(span), line: box(span.parentElement), scroller: box(scroller)[3], row: box(inner)[3],
            info: [...row.children].map((el) => [...el.children].map((item) => item.textContent).join(",")), infoBox: box(row) };
        })()`,
      );
      // A press on the row is the cell's: it takes the keyboard from the conversation.
      await control.eval(`${fr}.focus_view(_as.cell.host[1])`);
      await settle();
      const leftCell = await pyText(`${fr}.focus is _as.cell.view`);
      if (field) await mouseAt(...centre(field.infoBox));
      const backInCell = await pyText(`${fr}.focus is _as.cell.view`);
      check(
        "agent.input_cell_is_as_wide_as_its_line",
        // A conversation is a column, and the cell is as wide as it (doc/CONSISTENCY.md stage 4).
        field !== null &&
          Math.abs((field.box[2] as number) - (field.line[2] as number)) <= 1 && Math.abs((field.box[0] as number) - (field.line[0] as number)) <= 1 &&
          Math.abs(field.scroller - 2 * field.row) <= 1 &&
          // First is the button that attaches files, an icon with no text (doc/ACP.md AT1).
          // Last is the plan's grey ring, which has no figure (doc/CONSISTENCY.md stage 4).
          field.info.join("|") === ",Default|Large,Medium," &&
          // The row is inside the cell's box, under what is typed.
          (field.infoBox[1] as number) + (field.infoBox[3] as number) <= (field.box[1] as number) + (field.box[3] as number) &&
          (field.infoBox[1] as number) >= (field.box[1] as number) + field.scroller &&
          leftCell === "False" && backInCell === "True",
        { field, leftCell, backInCell },
      );
      // A click on the model shows a menu of the models, and what is chosen is set (doc/ACP.md 10.4).
      // The menu is native, so the test answers it in place of the user.
      const offeredModels: string[][] = [];
      const chooseModel = async (choose: string) => {
        shell.answerContextMenu = (items) => {
          offeredModels.push(items.map((item) => item.label));
          return choose;
        };
        const at = await js<number[] | null>(
          `(() => { const item = [...document.querySelectorAll('.rig-inline-info-choice')].find((el) => el.textContent === ${JSON.stringify(choose === "small" ? "Large" : "Small")});
            if (!item) return null; const r = item.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`,
        );
        if (at) await mouseAt(Math.round(at[0] ?? 0), Math.round(at[1] ?? 0));
        await frames(6);
        await settle();
        shell.answerContextMenu = null;
        return pyText("_as.model[0]");
      };
      const toSmall = await chooseModel("small");
      const toLarge = await chooseModel("large");
      check(
        "agent.a_click_on_the_model_chooses_it_from_a_menu",
        toSmall === "'small'" && toLarge === "'large'" && offeredModels[0]?.join("|") === "✓  Large|     Small",
        { toSmall, toLarge, offeredModels },
      );
      // The button at the start of the row attaches the files chosen in the system's
      // dialog (doc/ACP.md AT1, AT2).  The dialog is native, so the test answers it.
      await control.eval("(_ad / 'notes.md').write_text('hello')");
      // A real picture, so that its preview can be seen to load: the app's icon.
      await control.eval("(_ad / 'icon.png').write_bytes((pathlib.Path(rig.__file__).parent.parent / 'frontend' / 'assets' / 'icon.png').read_bytes())");
      const titles: string[] = [];
      const notes = await pyJson<string>("str(_ad / 'notes.md')");
      const icon = await pyJson<string>("str(_ad / 'icon.png')");
      shell.answerChooseFiles = (title) => {
        titles.push(title);
        return [notes, icon];
      };
      const button = await js<{ at: number[]; label: string | null; role: string | null; icon: boolean; width: number } | null>(
        `(() => { const item = document.querySelector('.rig-inline-info .rig-inline-info-symbol'); if (!item) return null;
          const r = item.getBoundingClientRect(); const svg = item.querySelector('svg.rig-symbol');
          return { at: [r.left + r.width / 2, r.top + r.height / 2], label: item.getAttribute('aria-label'), role: item.getAttribute('role'),
            icon: !!svg && svg.dataset.symbol === 'plus', width: svg ? svg.getBoundingClientRect().width : 0 }; })()`,
      );
      if (button) await mouseAt(Math.round(button.at[0] ?? 0), Math.round(button.at[1] ?? 0));
      await frames(6);
      await settle();
      shell.answerChooseFiles = null;
      // Nothing is put in the words: each is a preview over the cell (doc/ACP.md 31.6).
      const attached = await pyJson<[string, string[]]>("[_as.cell.text, [p.name for p in _as.attachments]]");
      check(
        "agent.the_button_attaches_the_files_chosen",
        button !== null && button.label === "Attach files" && button.role === "button" && button.icon && button.width > 8 && button.width < 30 &&
          titles.join("|") === "Attach files for Scripted agent" && attached[0] === "" && attached[1].join("|") === "notes.md|icon.png",
        { button, titles, attached },
      );
      // Over the cell's border is a preview of each: the file's icon and name, and the
      // picture itself, each with an x that takes it out (doc/ACP.md 31.5).
      for (let i = 0; i < 50; i++) {
        const loaded = await js<boolean>(`(() => { const img = document.querySelector('.rig-attachment-image'); return !!img && img.complete && img.naturalWidth > 0; })()`);
        if (loaded) break;
        await frames(2);
      }
      await settle();
      const previews = await js<{ names: string[]; titles: string[]; loaded: boolean; above: boolean; height: number; em: number; x: number[] | null; xLabel: string | null } | null>(
        `(() => { const field = document.querySelector('.rig-inline-has-above'); if (!field) return null;
          const box = field.getBoundingClientRect(); const tiles = [...field.querySelectorAll('.rig-attachment')];
          const img = field.querySelector('.rig-attachment-image'); const x = tiles[0] && tiles[0].querySelector('.rig-attachment-remove');
          const xr = x && x.getBoundingClientRect();
          return { names: tiles.map((t) => { const name = t.querySelector('.rig-attachment-name'); return name ? name.textContent : (t.querySelector('img') || {}).alt; }),
            titles: tiles.map((t) => t.title), loaded: !!img && img.naturalWidth > 0,
            above: tiles.every((t) => t.getBoundingClientRect().bottom <= box.top),
            height: tiles[0] ? tiles[0].getBoundingClientRect().height : 0, em: parseFloat(getComputedStyle(field).fontSize),
            x: xr ? [xr.left + xr.width / 2, xr.top + xr.height / 2] : null, xLabel: x && x.getAttribute('aria-label') }; })()`,
      );
      await shot("agent-attachments");
      if (previews?.x) await mouseAt(Math.round(previews.x[0] ?? 0), Math.round(previews.x[1] ?? 0));
      await frames(6);
      await settle();
      const afterX = await pyJson<string[]>("[p.name for p in _as.attachments]");
      const left = await js<number>(`document.querySelectorAll('.rig-attachment').length`);
      await control.eval("_as.attachments.clear()");
      await control.eval("_as.show_previews()");
      await settle();
      const none = await js<number>(`document.querySelectorAll('.rig-attachment').length`);
      check(
        "agent.attached_files_are_previewed_over_the_cell_and_an_x_removes_one",
        previews !== null && previews.names.join("|") === "notes.md|icon.png" && previews.titles.join("|") === "notes.md|icon.png" &&
          previews.loaded && previews.above && Math.abs(previews.height - 3.5 * previews.em) <= 2 && previews.xLabel === "Remove notes.md" &&
          afterX.join("|") === "icon.png" && left === 1 && none === 0,
        { previews, afterX, left, none },
      );
      // A command that the agent offers and a reference to a file are bold, on a tint of
      // their own, as they are typed; an @ that names nothing is drawn as words (doc/ACP.md 10.4).
      await control.eval("_as.cell.text = '/review read @notes.md, not @nothing'");
      await frames(4);
      await settle();
      const tokens = await js<Record<string, [string, string]> | null>(
        `(() => { const view = document.querySelector('.rig-inline-centred .rig-view'); if (!view) return null;
          const found = {}; for (const el of view.querySelectorAll('.rig-line span')) {
            const style = getComputedStyle(el); found[el.textContent.trim()] = [style.fontWeight, style.backgroundColor]; }
          return found; })()`,
      );
      await shot("agent-references");
      await control.eval("_as.cell.text = ''");
      await settle();
      const marked = (name: string) => tokens?.[name]?.[0] === "700" && tokens?.[name]?.[1] !== tokens?.["read"]?.[1];
      check(
        "agent.a_command_and_a_reference_are_drawn_bold_on_a_tint",
        tokens !== null && marked("/review") && marked("@notes.md") && tokens["read"]?.[0] !== "700" && !marked(", not @nothing"),
        tokens,
      );
      // Once the agent says how full the context is, a ring beside the effort fills that far.
      // The update is given to the session as the agent's would be, with no turn: a turn
      // would add lines to the conversation, which the checks below click among.
      await control.eval(
        "_as._update({'sessionId': _as.session_id, 'update': {'sessionUpdate': 'usage_update', 'used': 53000, 'size': 200000}})",
      );
      await settle();
      await frames(2);
      const ring = await js<{ now: string | null; title: string; text: string; after: string; width: number; dash: string | null } | null>(
        `(() => { const item = document.querySelector('.rig-inline-info-meter'); if (!item) return null;
          const svg = item.querySelector('svg'); const fill = item.querySelector('.rig-meter-fill');
          return { now: svg && svg.getAttribute('aria-valuenow'), title: item.title, text: item.textContent,
            after: item.previousElementSibling ? item.previousElementSibling.textContent : '',
            width: svg ? svg.getBoundingClientRect().width : 0, dash: fill && fill.getAttribute('stroke-dasharray') }; })()`,
      );
      await shot("agent-context-ring");
      check(
        "agent.a_ring_beside_the_effort_fills_as_the_context_does",
        // Its percentage beside it (doc/CONSISTENCY.md stage 4).
        ring !== null && ring.now === "27" && ring.title === "Context: 53k of 200k tokens (26%)" && ring.text === "26%" && ring.after === "Medium" &&
          ring.width > 8 && ring.width < 30 && ring.dash === "26.50 100",
        ring,
      );
      // Last in the cell's row, after the context's, a grey ring of the plan's limits: the scripted
      // agent says none.  Nothing is under the cell's border (doc/CONSISTENCY.md stage 4).
      const plan = await js<{ grey: boolean; title: string; text: string; cursor: string; after: boolean; inside: boolean; below: number } | null>(
        `(() => { const item = [...document.querySelectorAll('.rig-inline-info .rig-inline-info-meter')].pop(); if (!item) return null;
          const svg = item.querySelector('svg'); const field = item.closest('.rig-inline-minibuffer');
          const context = field.querySelector('.rig-inline-info .rig-inline-info-meter');
          const cell = field.getBoundingClientRect(); const r = item.getBoundingClientRect(); const c = context.getBoundingClientRect();
          return { grey: svg.classList.contains('rig-meter-unknown'), title: item.title, text: item.textContent, cursor: getComputedStyle(item).cursor,
            after: context !== item && r.left >= c.right, inside: r.left >= cell.left && r.right <= cell.right && r.top >= cell.top && r.bottom <= cell.bottom,
            below: field.querySelectorAll('.rig-inline-below').length }; })()`,
      );
      check(
        "agent.a_grey_ring_of_the_plan_is_last_in_the_cells_row",
        plan !== null && plan.grey && plan.title === "Plan: not reported" && plan.text === "" && plan.cursor === "pointer" &&
          plan.after && plan.inside && plan.below === 0,
        plan,
      );
      // The conversation is one column, at most 90 characters of its font wide, and the cell is as
      // wide as the column and has its left edge (doc/CONSISTENCY.md stage 4).
      const column = await js<{ cap: number; ninety: number; textLeft: number; cellLeft: number; textWidth: number; cellWidth: number } | null>(
        `(() => { const field = document.querySelector('.rig-inline-minibuffer.rig-inline-centred'); if (!field) return null;
          const view = field.closest('.rig-view'); const content = view.querySelector('.rig-line .rig-content'); if (!content) return null;
          const probe = document.createElement('span'); probe.style.cssText = 'display:inline-block;width:90ch'; content.append(probe);
          const ninety = probe.getBoundingClientRect().width; probe.remove();
          const t = content.getBoundingClientRect(); const f = field.getBoundingClientRect();
          return { cap: parseFloat(getComputedStyle(content).maxWidth), ninety, textLeft: t.left, cellLeft: f.left, textWidth: t.width, cellWidth: f.width }; })()`,
      );
      check(
        "agent.the_conversation_is_a_column_of_90_and_the_cell_is_its_width",
        column !== null && Math.abs(column.cap - column.ninety) <= 1 && Math.abs(column.textLeft - column.cellLeft) <= 1 &&
          Math.abs(column.textWidth - column.cellWidth) <= 1,
        column,
      );
      // With the options sidebar shown, the context panel is above the outline and says the same figures.
      await control.call("engine.call", "view.toggle_options_sidebar", []);
      await settle();
      await frames(2);
      const panel = await js<{ hidden: boolean; text: string; free: string; segment: number; aboveOutline: boolean } | null>(
        `(() => { const pane = document.querySelector('.rig-context-pane'); if (!pane) return null;
          const segment = pane.querySelector('.rig-context-segment'); const outline = document.querySelector('.rig-outline-body');
          const free = [...pane.querySelectorAll('.rig-context-row')].find((r) => r.textContent.includes('Free space'));
          return { hidden: pane.hidden, text: pane.innerText, free: free ? free.title : '',
            segment: segment ? Math.round(parseFloat(segment.style.width)) : -1,
            aboveOutline: outline !== null && pane.getBoundingClientRect().bottom <= outline.getBoundingClientRect().top + 1 }; })()`,
      );
      await shot("agent-context-panel");
      check(
        "agent.the_options_sidebar_says_how_full_the_context_is_above_the_outline",
        panel !== null && !panel.hidden && panel.text.includes("26% used") && panel.text.includes("53k / 200k") &&
          // What the agent does not say is the free space's tooltip, and not a line (doc/CONSISTENCY.md, stage 1).
          panel.text.includes("Free space") && !panel.text.includes("does not say") && panel.free.includes("does not say what the context holds") &&
          panel.segment === 27 && panel.aboveOutline,
        panel,
      );
      // At the bottom of the sidebar, under the outline, the agent's sign-in and its MCP servers
      // (WORKSPACE 5.6), each row as tall as a target for a click (INTERFACE K7).
      const connections = await js<{ text: string; atBottom: boolean; belowOutline: boolean; rowHeight: number; dots: number } | null>(
        `(() => { const pane = document.querySelector('.rig-connections-pane'); if (!pane || pane.hidden) return null;
          const side = document.querySelector('.rig-options-sidebar').getBoundingClientRect(); const box = pane.getBoundingClientRect();
          const outline = document.querySelector('.rig-outline-body').getBoundingClientRect();
          const rows = [...pane.querySelectorAll('.rig-connections-row')];
          return { text: pane.innerText, atBottom: Math.abs(box.bottom - side.bottom) <= 1, belowOutline: box.top >= outline.bottom - 1,
            rowHeight: Math.min(...rows.map((r) => r.getBoundingClientRect().height)), dots: pane.querySelectorAll('.rig-connections-dot').length }; })()`,
      );
      check(
        "agent.the_options_sidebar_lists_the_agents_connections_at_its_bottom",
        connections !== null && /connections/i.test(connections.text) && /\brig\b/.test(connections.text) && connections.text.includes("Rig ·") &&
          connections.atBottom && connections.belowOutline && connections.rowHeight >= 24 && connections.dots >= 2,
        connections,
      );
      await control.call("engine.call", "view.toggle_options_sidebar", []);
      await settle();
      // The conversation's row in the project sidebar has the accent's colour.
      const agentRow = await js<{ colour: string; accent: string } | null>(
        `(() => { const row = document.querySelector('.rig-agent-buffer'); const name = row && row.querySelector('.rig-buffer-name'); if (!name) return null;
          // The conversation is on show, so its row is the active one: it is read as it is when it is not.
          const active = row.classList.contains('rig-active'); row.classList.remove('rig-active');
          const probe = document.createElement('span'); probe.style.color = 'var(--rig-accent)'; document.body.append(probe);
          const accent = getComputedStyle(probe).color; probe.remove();
          const colour = getComputedStyle(name).color; if (active) row.classList.add('rig-active');
          return { colour, accent }; })()`,
      );
      check(
        "workbench.a_conversation_in_the_project_sidebar_has_the_accents_colour",
        agentRow !== null && agentRow.colour === agentRow.accent,
        agentRow,
      );
      // Three lines: the cell has two while it holds fewer, and grows for the third.
      type("say one");
      press("Return", ["shift"]);
      type("two");
      press("Return", ["shift"]);
      type("three");
      await settle();
      const filled = await cellOf();
      const typed = await pyText("_as.cell.text");
      await shot("6-agent-input-cell");
      press("Return");
      await settle();
      const ended = await agentState("idle");
      const after = await cellOf();
      const said = await pyText("_as.buffer.text");
      await shot("6-agent-reply");
      check(
        "agent.input_cell",
        started === "'idle'" && empty !== undefined && empty.focused && filled !== undefined && filled.focused &&
          typed === "'say one\\ntwo\\nthree'" && (filled.rect[3] as number) > (empty.rect[3] as number) + 4 &&
          ended === "'idle'" && said.includes("say one\\ntwo\\nthree\\n") && said.includes("\\none\\ntwo\\nthree") &&
          after !== undefined && after.focused && after.text === "" && (await pyText("_as.cell.text")) === "''",
        { started, empty, filled, typed, ended, after, said },
      );
      // The arrows go through the prompts sent before from the cell's first and last
      // rows, as this frontend lays them out, and move by a row inside (ALG-232).
      await control.eval("_hist = list(ed.histories.get('agent', []))\ned.histories['agent'] = ['first', 'say one\\ntwo\\nthree']");
      const cellAt = () => pyJson<[string, number]>("[_as.cell.text, _as.cell.view.cursor.pos]");
      const stepped: [string, number][] = [];
      type("draft");
      for (const key of ["Up", "Up", "Down", "Down"]) {
        press(key);
        await settle();
        stepped.push(await cellAt());
      }
      await control.eval("_as.cell.text = 'word ' * 60");
      await settle();
      press("Up");
      await settle();
      const wrappedUp = await cellAt();
      await control.eval("_as.cell.text = ''\ned.histories['agent'] = _hist");
      check(
        "agent.the_arrows_go_through_the_earlier_prompts",
        JSON.stringify(stepped) ===
          JSON.stringify([["say one\ntwo\nthree", 7], ["first", 5], ["say one\ntwo\nthree", 17], ["draft", 5]]) &&
          wrappedUp[0] === "word ".repeat(60) && wrappedUp[1] < 300,
        { stepped, wrappedUp },
      );
      // One long line that wraps: the cell grows for its rows as for lines, up to
      // its most, and then scrolls so that the cursor's row is in view.
      const cellRows = () =>
        js<{ rows: number; caret: boolean } | null>(
          `(() => { const field = document.querySelector('.rig-inline-minibuffer .rig-scroller'); if (!field) return null;
            const box = field.getBoundingClientRect(); const line = field.querySelector('.rig-line');
            const row = line ? parseFloat(getComputedStyle(line).lineHeight) || 1 : 1;
            const cursor = field.parentElement.querySelector('.rig-cursor.rig-primary'); const c = cursor && cursor.getBoundingClientRect();
            return { rows: Math.round(box.height / row), caret: !!c && c.top >= box.top - 1 && c.bottom <= box.bottom + 1 }; })()`,
        );
      const atEnd = (words: number) =>
        control.eval(`_as.cell.text = 'word ' * ${words}\n_as.cell.view.selections.set([(len(_as.cell.text), len(_as.cell.text))])`);
      await atEnd(60);
      await settle();
      const some = await cellRows();
      await atEnd(1000);
      await settle();
      const many = await cellRows();
      await shot("6-agent-input-wrapped");
      await control.eval("_as.cell.view.selections.set([(0, 0)])");
      await settle();
      const back = await cellRows();
      await control.eval("_as.cell.text = ''");
      await settle();
      const cleared = await cellRows();
      check(
        "agent.a_wrapped_line_in_the_cell_grows_it_and_scrolls_to_the_cursor",
        some !== null && some.rows > 2 && some.rows < 12 && some.caret && many !== null && many.rows === 12 && many.caret &&
          back !== null && back.caret && cleared !== null && cleared.rows === 2,
        { some, many, back, cleared },
      );
      // -- what a conversation shows of the rest (doc/ACP.md 18) --
      // The conversation is in a window beside the file's, and the reply is drawn in it.
      const fileId = Number(await pyText("_w0.id"));
      const talkId = Number(await pyText(`next(w.id for w in ${fr}.windows() if w.buffer is _as.buffer)`));
      const beside = await arrangement();
      const fileView = beside.views.find((v) => v.id === fileId);
      const talk = beside.views.find((v) => v.id === talkId);
      check(
        "agent.beside_the_file",
        fileView !== undefined && talk !== undefined && fileView.id !== talk.id &&
          (talk.rect[0] as number) >= (fileView.rect[0] as number) + (fileView.rect[2] as number) - 2 &&
          Math.abs((talk.rect[1] as number) - (fileView.rect[1] as number)) <= 2,
        { fileView: fileView?.rect, talk: talk?.rect },
      );
      check(
        "agent.reply_is_drawn",
        // No dot begins the user's message or the agent's reply.
        talk !== undefined && talk.text.includes("say one\ntwo") && talk.text.includes("\none\ntwo") &&
          !talk.text.includes("●"),
        { text: talk?.text },
      );
      // The ground of the user's message is as wide as its longest line, the same on each of
      // its rows, and narrower than the column (doc/ACP.md 18).
      const fit = await js<{ widths: number[]; column: number } | null>(
        `(() => { const rows = [...document.querySelectorAll('.rig-content.rig-fit')]; if (rows.length === 0) return null;
          const line = rows[0].parentElement.getBoundingClientRect().width;
          return { widths: rows.slice(0, 3).map((r) => Math.round(r.getBoundingClientRect().width)), column: Math.round(line) }; })()`,
      );
      check(
        "agent.the_user_message_ground_is_as_wide_as_its_text",
        fit !== null && fit.widths.length === 3 && fit.widths.every((w) => w === fit.widths[0]) &&
          fit.widths[0]! > 0 && fit.widths[0]! < fit.column / 2,
        fit,
      );
      // Under the reply, with room above it, the line that says how long the turn took has a
      // button at its right that copies the answer (doc/ACP.md 10.8).
      const copy = await js<{ room: number; right: boolean; middle: number; title: string; icon: boolean } | null>(
        `(() => { const button = document.querySelector('.rig-below-button'); if (!button) return null;
          const row = button.closest('.rig-below-row'); const said = row.querySelector('span');
          const b = button.getBoundingClientRect(); const s = said.getBoundingClientRect();
          return { room: parseFloat(getComputedStyle(row.parentElement).marginTop), right: b.left >= s.right,
            middle: Math.round(Math.abs((b.top + b.bottom) / 2 - (s.top + s.bottom) / 2)), title: button.title,
            icon: button.querySelector('svg') !== null }; })()`,
      );
      await js(`document.querySelector('.rig-below-button')?.click()`);
      await settle();
      const copied = await pyText(`${fr}.last_clipboard`);
      check(
        "agent.a_button_at_the_right_of_the_turns_line_copies_its_answer",
        copy !== null && copy.room > 5 && copy.right && copy.middle <= 3 && copy.title === "Copy this answer" &&
          copy.icon && copied === "'one\\ntwo\\nthree'",
        { copy, copied },
      );
      // The copy button and the rings take a click over 24 by 24 pixels (doc/CONSISTENCY.md stage 6).
      await targetsCheck("a11y.the_cells_controls_are_24_by_24", [".rig-below-button", ".rig-inline-info-button"]);
      // A queued prompt has a button at the lower right corner of its ground, on the row that
      // says that it waits, and a click on it takes the prompt back into the cell (doc/ACP.md 9.3).
      await control.eval(
        "from rig.agent.context import Prompt as _QP\n_as.queued.append(_QP('wait for me'))\n" +
          "_as.queued_keys.append(99)\n_as._show_queue()\n_as.flush()",
      );
      await settle();
      const stop = await js<{ right: number; after: boolean; middle: number; title: string; icon: boolean } | null>(
        `(() => { const button = document.querySelector('.rig-line-button'); const ground = button?.closest('.rig-content.rig-fit');
          if (!button || !ground) return null;
          const said = [...ground.querySelectorAll('span')].find((s) => s.textContent.includes('queued'));
          if (!said) return null;
          const b = button.getBoundingClientRect(); const g = ground.getBoundingClientRect(); const s = said.getBoundingClientRect();
          return { right: Math.round(g.right - b.right), after: b.left >= s.right,
            middle: Math.round(Math.abs((b.top + b.bottom) / 2 - (s.top + s.bottom) / 2)), title: button.title,
            icon: button.querySelector('svg') !== null }; })()`,
      );
      await shot("6-agent-queued-prompt");
      await js(`document.querySelector('.rig-line-button')?.click()`);
      await settle();
      const unqueued = await pyText("(_as.queued, _as.cell.text)");
      await control.eval("_as.cell.text = ''");
      await settle();
      check(
        "agent.a_button_at_the_lower_right_of_a_queued_prompt_takes_it_out_of_the_queue",
        stop !== null && stop.right >= 0 && stop.right <= 16 && stop.after && stop.middle <= 3 &&
          stop.title.startsWith("Take this prompt out of the queue") && stop.icon && unqueued === "([], 'wait for me')",
        { stop, unqueued },
      );
      // A turn that the agent answers with nothing, as Claude does `/clear`, ends at the user's
      // message: the line that says how long it took is under the message, and the message
      // keeps its width, on one row, not a letter to a row (ALG-233).
      await control.eval("_as.send('/clear')");
      const silentTurn = await agentState("idle");
      const silent = await js<{ text: string; rows: number; below: boolean } | null>(
        `(() => { const rows = [...document.querySelectorAll('.rig-content.rig-fit')]; const row = rows[rows.length - 1]; if (!row) return null;
          const range = document.createRange(); range.selectNodeContents(row);
          const tops = new Set([...range.getClientRects()].filter((r) => r.width > 0).map((r) => Math.round(r.top)));
          return { text: row.textContent, rows: tops.size, below: row.parentElement.classList.contains('rig-has-below') }; })()`,
      );
      check(
        "agent.a_turn_that_ends_at_the_users_message_keeps_the_message_on_one_row",
        silentTurn === "'idle'" && silent !== null && silent.text === "/clear" && silent.below && silent.rows === 1,
        silent,
      );
      // The agent's Markdown is drawn: its markup is hidden, and a list has bullets (doc/ACP.md 10.7).
      await control.eval(
        `from rig.agent import acp as _a\n_as.transcript.apply(_a.AgentMessageChunk(_a.Text(` +
          `'**Bold** words, \`code\` and [a link](https://example.com/x).\\n\\n- one\\n- two\\n\\n## A heading'), 'md1'))\n_as.flush()`,
      );
      await settle();
      const drawnMarkdown = (await arrangement()).views.find((v) => v.id === talkId)?.text ?? "";
      const boldRun = await js<{ weight: string; link: string; pointer: string; prose: string; code: string; proseWide: number; codeWide: number } | null>(
        `(() => { const lines = [...document.querySelectorAll('.rig-line .rig-content')];
          const line = lines.find((l) => l.textContent.includes('Bold words,'));
          if (!line) return null;
          const runs = [...line.querySelectorAll('span')];
          const bold = runs.find((r) => r.textContent === 'Bold');
          const link = runs.find((r) => r.textContent === 'a link');
          const code = runs.find((r) => r.textContent === 'code');
          const words = runs.find((r) => r.textContent.includes(' words'));
          // The width of 'i' against that of 'M' in a font: 1 when every character is as wide.
          const ratio = (el) => { const probe = document.createElement('span'); probe.style.font = getComputedStyle(el).font;
            el.append(probe); probe.textContent = 'iiiiiiii'; const i = probe.getBoundingClientRect().width;
            probe.textContent = 'MMMMMMMM'; const m = probe.getBoundingClientRect().width; probe.remove(); return m > 0 ? i / m : 0; };
          return { weight: bold ? getComputedStyle(bold).fontWeight : '', link: link ? getComputedStyle(link).textDecorationLine : '',
            pointer: link ? getComputedStyle(link).cursor : '',
            prose: words ? getComputedStyle(words).fontFamily : '', code: code ? getComputedStyle(code).fontFamily : '',
            proseWide: words ? ratio(words) : 0, codeWide: code ? ratio(code) : 0 };
        })()`,
      );
      await shot("6-agent-markdown");
      check(
        "agent.markdown_is_drawn",
        drawnMarkdown.includes("Bold words, code and a link.") && drawnMarkdown.includes("• one\n• two") &&
          drawnMarkdown.includes("\nA heading") && !drawnMarkdown.includes("**") && !drawnMarkdown.includes("https://example.com") &&
          boldRun !== null && Number(boldRun.weight) >= 600 && boldRun.link.includes("underline") && boldRun.pointer === "pointer",
        { drawnMarkdown: drawnMarkdown.slice(-400), boldRun },
      );
      // The conversation has room at its sides, and the user's ground has rounded corners (doc/ACP.md 10.8).
      const room = await js<{ left: number; right: number; top: string; bottom: string } | null>(
        `(() => { const rows = [...document.querySelectorAll('.rig-line, .rig-line > .rig-content')].filter((l) => l.style.borderRadius);
          const first = rows.find((l) => l.textContent.includes('say one'));
          if (!first) return null;
          const lines = first.closest('.rig-line').parentElement;
          const style = getComputedStyle(lines);
          const last = rows[rows.indexOf(first) + 1];
          return { left: parseFloat(style.paddingLeft), right: parseFloat(style.paddingRight),
            top: first.style.borderRadius, bottom: last ? last.style.borderRadius : '' };
        })()`,
      );
      check(
        "agent.room_at_the_sides_and_rounded_ground",
        room !== null && room.left >= 10 && room.right >= 10 && room.top === "8px 8px 0px 0px" && room.bottom === "0px 0px 8px 8px",
        { room },
      );
      // Tool calls that follow one another are a group: one line, which a click opens into a box (doc/ACP.md 10.9).
      await control.eval(
        `from rig.agent import acp as _a\n_t = _as.transcript\n` +
          `for _gi, (_gkind, _gtitle) in enumerate([('execute', 'date'), ('execute', 'uname -m'), ('read', 'demo.txt')]):\n` +
          `    _t.apply(_a.ToolCall(f'g{_gi}', _gtitle, kind=_gkind, status='completed'))\n_as.flush()`,
      );
      await settle();
      const groupLines = async () =>
        js<{ text: string; rule: boolean; radius: string }[]>(
          `[...document.querySelectorAll('.rig-line')].filter((l) => /Read demo.txt|ran 2 commands|Ran date|Ran uname/.test(l.textContent))
            .map((l) => ({ text: l.textContent, rule: l.classList.contains('rig-rule-top'), radius: l.style.borderRadius }))`,
        );
      const closedGroup = await groupLines();
      // The pointer over the sign that opens a group, before its line, and over its line, is a hand;
      // and the line's verb is bold (ALG-234).
      const signCursor = await js<string[]>(
        `(() => { const l = [...document.querySelectorAll('.rig-line')].find((l) => l.textContent.includes('ran 2 commands'));
          if (!l) return [];
          const spans = [...l.querySelectorAll('.rig-content span')];
          const sign = spans.find((span) => span.textContent === '▸ ');
          const words = spans.find((span) => span.textContent.includes('2 commands'));
          const verb = spans.find((span) => span.textContent === 'ran');
          return [sign ? getComputedStyle(sign).cursor : '', words ? getComputedStyle(words).cursor : '',
            verb ? getComputedStyle(verb).fontWeight : '']; })()`,
      );
      const headAt = await js<number[] | null>(
        `(() => { const l = [...document.querySelectorAll('.rig-line')].find((l) => l.textContent.includes('ran 2 commands'));
          // The sign that it opens, before the text: a click on it is the one that is checked.
          const sign = l && [...l.querySelectorAll('.rig-content span')].find((span) => span.textContent === '▸ ');
          if (!sign) return null; const r = sign.getBoundingClientRect(); return [r.left + 3, r.top + r.height / 2]; })()`,
      );
      if (headAt) await mouseAt(Math.round(headAt[0] ?? 0), Math.round(headAt[1] ?? 0));
      await settle();
      const openGroup = await groupLines();
      await shot("6-agent-tool-group");
      check(
        "agent.a_group_of_tool_calls_opens",
        closedGroup.length === 1 && closedGroup[0]?.text === "▸ Read demo.txt, ran 2 commands" &&
          openGroup.map((l) => l.text).join("|") === "▾ Read demo.txt, ran 2 commands|▸ Ran date|▸ Ran uname -m|▸ Read demo.txt" &&
          openGroup[1]?.radius === "8px 8px 0px 0px" && openGroup[3]?.radius === "0px 0px 8px 8px" &&
          openGroup[2]?.rule === true && openGroup[1]?.rule === false &&
          signCursor.join("|") === "pointer|pointer|700",
        { closedGroup, openGroup, signCursor },
      );
      // The click gave the conversation the keyboard: what is typed next is for the cell.
      await control.eval(`${fr}.focus_view(_as.cell.view)`);
      await settle();
      // Below the last line of a turn is how long it took: under the text, which keeps its width (doc/ACP.md 10.8).
      const turnLine = await js<{ said: string; textHeight: number; rowHeight: number; under: boolean } | null>(
        `(() => { const line = [...document.querySelectorAll('.rig-line.rig-has-below')].find((l) => l.textContent.includes('Worked for'));
          if (!line) return null;
          const content = line.querySelector('.rig-content').getBoundingClientRect();
          const below = line.querySelector('.rig-below').getBoundingClientRect();
          const row = document.querySelector('.rig-line .rig-content').getBoundingClientRect();
          return { said: line.querySelector('.rig-below').textContent, textHeight: content.height, rowHeight: row.height, under: below.top >= content.bottom - 1 };
        })()`,
      );
      check(
        "agent.the_end_of_a_turn_is_said_below_it",
        turnLine !== null && /^✻ Worked for \d+s · done \d{1,2}:\d\d [AP]M$/.test(turnLine.said) &&
          turnLine.under && turnLine.textHeight < turnLine.rowHeight * 1.5,
        { turnLine },
      );
      // Its prose is in a font of varying widths, and its code is not (doc/ACP.md 10.8).
      check(
        "agent.prose_varies_in_width_and_code_does_not",
        boldRun !== null && boldRun.prose.includes("system-ui") && boldRun.proseWide < 0.7 &&
          boldRun.code.includes("monospace") && Math.abs(boldRun.codeWide - 1) < 0.05,
        { boldRun },
      );
      // A permission request: its options are drawn under the tool call, the
      // status bar has an item for the session, and a click on an option answers.
      const agentItems = async () =>
        (await js<{ workbench: { statusLeft: string[] } }>("window.rigDebug.snapshot()")).workbench.statusLeft.filter((t) => t.startsWith("◆"));
      const quiet = await agentItems();
      type("ask");
      press("Return");
      await settle();
      const asking = await agentState("asking");
      const waitingItems = await agentItems();
      // The line of the first option and where it is in that line.
      const place = JSON.parse(
        await pyText(`(lambda t, at: [t.count('\\n', 0, at) + 1, at - t.rfind('\\n', 0, at) - 1])(_as.buffer.text, _as.buffer.text.find('a Allow'))`),
      ) as [number, number];
      const drawnOptions = (await arrangement()).views.find((v) => v.id === talkId)?.text ?? "";
      const option = await pointAt(talkId, place[0], place[1]);
      await shot("6-agent-asks");
      if (option) await mouseAt(option.x + 2, option.y);
      const answered = await agentState("idle");
      const afterAnswer = await pyText("_as.buffer.text");
      let goneItems = await agentItems();
      for (let i = 0; i < 50 && goneItems.length > 0; i++) {
        await frames(3);
        goneItems = await agentItems();
      }
      await shot("6-agent-answered");
      check(
        "agent.request_answered_by_a_click",
        asking === "'asking'" && option !== null && drawnOptions.includes("needs you") &&
          drawnOptions.includes("a Allow   A Always allow   r Reject   Allow for this file") &&
          answered === "'idle'" && afterAnswer.includes("The answer was allow.") && !afterAnswer.includes("A Always allow"),
        { asking, option, place, drawnOptions, answered, afterAnswer },
      );
      check(
        "agent.status_item_comes_and_goes",
        quiet.length === 0 && waitingItems.length === 1 && waitingItems[0] === "◆ kit: needs you" && goneItems.length === 0,
        { quiet, waitingItems, goneItems },
      );
      // The project sidebar says how many of a project's sessions wait, at
      // the right of the project's row (doc/SUPERVISION.md 8).  The number
      // comes when the session asks, and goes when the request is answered.
      type Box = [x: number, y: number, width: number, height: number];
      interface ProjectRow { name: string; current: boolean; rect: Box; waiting: { text: string; colour: string; rect: Box } | null }
      const projectRows = async () => (await js<{ workbench: { projects: ProjectRow[] } }>("window.rigDebug.snapshot()")).workbench.projects;
      const sessionProject = (await pyText("_as.workspace.name")).slice(1, -1);
      const sessionRow = async () => (await projectRows()).find((row) => row.name === sessionProject);
      await control.call("engine.call", "view.toggle_workbench", []);
      await settle();
      const noneWait = (await projectRows()).map((row) => row.waiting);
      await control.eval("_as.send('ask')");
      const askingAgain = await agentState("asking");
      let counted = await projectRows();
      for (let i = 0; i < 50 && !counted.some((row) => row.waiting !== null); i++) {
        await frames(3);
        counted = await projectRows();
      }
      const withCount = counted.find((row) => row.name === sessionProject);
      const itsColour = await js<string>("getComputedStyle(document.documentElement).getPropertyValue('--rig-agent-asking')");
      // The colour that the number is to have: that of the face `agent-asking`, or on the
      // current row that of the row's text, where the theme gives one.
      const colourOf = (property: string) =>
        js<string>(
          `(() => { const probe = document.createElement('span'); probe.style.color = 'var(${property})'; document.body.append(probe); ` +
            `const colour = getComputedStyle(probe).color; probe.remove(); return colour; })()`,
        );
      const rowHasItsOwn = withCount?.current === true && (await js<boolean>("document.documentElement.classList.contains('rig-list-selected-has-fg')"));
      const wantedColour = await colourOf(rowHasItsOwn ? "--rig-list-selected-fg" : "--rig-agent-asking");
      await shot("6-agent-waits-in-the-project-sidebar");
      await control.eval("_as.answer(_as.waiting()[0], 'allow')");
      const answeredAgain = await agentState("idle");
      let afterCount = await sessionRow();
      for (let i = 0; i < 50 && afterCount?.waiting; i++) {
        await frames(3);
        afterCount = await sessionRow();
      }
      const number = withCount?.waiting ?? null;
      const rowRect = withCount?.rect ?? ([0, 0, 0, 0] as Box);
      check(
        "agent.project_row_counts_the_sessions_that_wait",
        noneWait.length > 0 && noneWait.every((waiting) => waiting === null) && askingAgain === "'asking'" &&
          // The number is on the row of the session's project alone, in the right half of it and inside it.
          number !== null && number.text === "1" && counted.filter((row) => row.waiting !== null).length === 1 &&
          number.rect[2] > 0 && number.rect[0] > rowRect[0] + rowRect[2] / 2 && number.rect[0] + number.rect[2] <= rowRect[0] + rowRect[2] &&
          number.rect[1] >= rowRect[1] && number.rect[1] + number.rect[3] <= rowRect[1] + rowRect[3] + 1 &&
          itsColour.trim() !== "" && number.colour === wantedColour &&
          answeredAgain === "'idle'" && afterCount !== undefined && afterCount.waiting === null,
        { sessionProject, noneWait, askingAgain, counted, itsColour, wantedColour, rowHasItsOwn, answeredAgain, afterCount },
      );
      // A conversation in the project sidebar has the agent's sign before its name, beside it and as
      // tall as its text, and the name fills the row (doc/CONSISTENCY.md stage 2, Q2).
      const signed = await js<{ icons: number; before: boolean; middle: number; nameLeft: number; iconRight: number } | null>(
        `(() => { const row = document.querySelector('.rig-project-buffer.rig-agent-buffer'); if (!row) return null;
          const icon = row.querySelector('svg.rig-agent-icon'); const name = row.querySelector('.rig-buffer-name'); if (!icon || !name) return { icons: 0, before: false, middle: 99, nameLeft: 0, iconRight: 0 };
          const i = icon.getBoundingClientRect(); const n = name.getBoundingClientRect();
          return { icons: document.querySelectorAll('.rig-agent-buffer svg.rig-agent-icon').length, before: icon.nextElementSibling === name,
            middle: Math.abs((i.top + i.bottom) / 2 - (n.top + n.bottom) / 2), nameLeft: n.left, iconRight: i.right }; })()`,
      );
      // Its row says what its tab says, the session's title, and its buffer's name is the tooltip
      // (doc/CONSISTENCY.md stage 3).
      const named = await js<{ text: string; tooltip: string } | null>(
        `(() => { const row = document.querySelector('.rig-project-buffer.rig-agent-buffer'); if (!row) return null;
          return { text: row.querySelector('.rig-buffer-name')?.textContent ?? '', tooltip: row.title }; })()`,
      );
      check("consistency.a_conversations_row_says_its_title", named !== null && named.text === "Scripted agent" && named.tooltip === "*agent: kit*", { named });
      check(
        "consistency.a_conversation_in_the_project_sidebar_has_its_sign",
        signed !== null && signed.icons >= 1 && signed.before && signed.middle <= 2 && signed.nameLeft >= signed.iconRight && signed.nameLeft - signed.iconRight <= 10,
        { signed },
      );
      // Last, as it leaves a code block in the conversation: a turn that ends with one: the line under it is not on the block's ground, nor in its font.
      await control.eval(
        `import time as _time\nfrom rig.agent import acp as _a\n_as.transcript.apply(_a.AgentMessageChunk(_a.Text(` +
          `'\`\`\`text\\nSat Dec 12\\n\`\`\`'), 'cb1'))\n_as.transcript.end_turn((4, _time.time()))\n_as.flush()`,
      );
      await settle();
      const underCode = await js<{ ground: string; codeGround: string; font: string; codeFont: string; left: number; textLeft: number; capped: boolean } | null>(
        `(() => { const rows = [...document.querySelectorAll('.rig-below-row')].filter((r) => r.textContent.includes('Worked for'));
          const row = rows[rows.length - 1]; if (!row) return null;
          const line = row.closest('.rig-line'); const content = line.querySelector('.rig-content');
          return { ground: getComputedStyle(line).backgroundColor, codeGround: getComputedStyle(content).backgroundColor,
            font: getComputedStyle(row).fontFamily, codeFont: getComputedStyle(content).fontFamily,
            left: row.getBoundingClientRect().left, textLeft: content.getBoundingClientRect().left,
            capped: !!line.closest('.rig-capped') }; })()`,
      );
      check(
        "agent.the_line_under_a_turn_that_ends_with_code_is_not_drawn_as_code",
        underCode !== null && underCode.codeGround !== "rgba(0, 0, 0, 0)" && underCode.ground === "rgba(0, 0, 0, 0)" &&
          underCode.font !== underCode.codeFont,
        underCode,
      );
      // It begins where the text of the turn does, in the column that the text is in.
      check("agent.the_line_under_a_turn_begins_where_its_text_does", underCode !== null && Math.abs(underCode.left - underCode.textLeft) <= 1, underCode);
      // A table and maths in TeX are typeset (doc/ACP.md M12, M13): the table is an HTML table
      // in the place of its lines, and the maths is MathML, in a line and in a block of its own.
      await control.eval(
        `from rig.agent import acp as _a\n_as.transcript.apply(_a.AgentMessageChunk(_a.Text(` +
          `'| Result | Verdict |\\n|---|---|\\n| Sketch 1 | Valid on paper |\\n| General | $x_1 \\\\vdash y$ |\\n\\n` +
          `So \\\\(g\\\\) holds:\\n\\n\\\\[\\n\\\\mathrm{PV}_1\\\\vdash\\\\neg\\\\lambda_f\\n\\\\]\\n\\nDone.'), 'md2'))\n_as.flush()`,
      );
      await settle();
      const typeset = await js<{ rows: number; head: string; cells: string[]; mathInCell: boolean; inline: number; block: number; source: string[]; wide: number; line: number } | null>(
        `(() => { const table = document.querySelector('.rig-table'); if (!table) return null;
          const shown = [...document.querySelectorAll('.rig-line .rig-content')].map((l) => {
            const copy = l.cloneNode(true); copy.querySelectorAll('.rig-object').forEach((o) => o.remove()); return copy.textContent; });
          const cells = [...table.querySelectorAll('td')];
          return { rows: table.rows.length, head: table.tHead ? table.tHead.textContent : '',
            cells: cells.map((c) => c.querySelector('.rig-math') ? '<math>' : c.textContent),
            mathInCell: cells.some((c) => c.querySelector('.rig-math math') !== null),
            inline: document.querySelectorAll('.rig-math:not(.rig-math-block) math').length,
            block: document.querySelectorAll('.rig-math-block math[display="block"]').length,
            source: shown.filter((t) => t.includes('|---|') || t.includes('Sketch') || t.includes('\\\\mathrm') || t.includes('\\\\[')),
            wide: Math.round(table.getBoundingClientRect().width),
            line: Math.round(table.closest('.rig-content').getBoundingClientRect().width) }; })()`,
      );
      await shot("6-agent-typeset");
      check(
        "agent.a_table_and_maths_are_typeset",
        typeset !== null && typeset.rows === 3 && typeset.head === "ResultVerdict" &&
          typeset.cells.join("|") === "Sketch 1|Valid on paper|General|<math>" && typeset.mathInCell &&
          typeset.inline >= 2 && typeset.block === 1 && typeset.source.length === 0 &&
          typeset.wide > 0 && typeset.wide <= typeset.line,
        typeset,
      );
      // A picture that a tool gave, and a PDF that a tool read, are shown in their places under the
      // group's line, the PDF in the browser's own viewer (doc/ACP.md 10.10).
      await control.eval(
        [
          String.raw`import base64 as _b64, struct as _st, tempfile as _tf, zlib as _z`,
          String.raw`from rig.agent import acp as _a`,
          String.raw`_ck = lambda k, d: _st.pack('>I', len(d)) + k + d + _st.pack('>I', _z.crc32(k + d))`,
          String.raw`_rows = b''.join(b'\x00' + b'\xe0\x80\x30' * 96 for _ in range(64))`,
          String.raw`_png = b'\x89PNG\r\n\x1a\n' + _ck(b'IHDR', _st.pack('>IIBBBBB', 96, 64, 8, 2, 0, 0, 0)) + _ck(b'IDAT', _z.compress(_rows)) + _ck(b'IEND', b'')`,
          String.raw`_objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>', b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] >>']`,
          String.raw`_pdf = b'%PDF-1.4\n'`,
          String.raw`_off = []`,
          String.raw`for _i, _o in enumerate(_objs): _off.append(len(_pdf)); _pdf += b'%d 0 obj\n' % (_i + 1) + _o + b'\nendobj\n'`,
          String.raw`_pdf += b'xref\n0 4\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % _o for _o in _off) + b'trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n' % len(_pdf)`,
          String.raw`_pp = _tf.mkdtemp() + '/page.pdf'`,
          String.raw`open(_pp, 'wb').write(_pdf)`,
          String.raw`_as.transcript.apply(_a.ToolCall('img1', 'Read plot.png', kind='read', status='completed', content=(_a.Image(_b64.b64encode(_png).decode(), 'image/png'),), locations=(_a.Location('/work/plot.png'),)))`,
          String.raw`_as.transcript.apply(_a.ToolCall('pdf1', 'Read page.pdf', kind='read', status='completed', locations=(_a.Location(_pp),)))`,
          String.raw`_as.flush()`,
        ].join("\n"),
      );
      await settle();
      await frames(30);
      const inline = await js<{ image: { width: number; natural: number } | null; pdf: string | null; pdfHeight: number; source: string[] }>(
        `(() => { const img = [...document.querySelectorAll('.rig-line .rig-image')].find((i) => i.alt === 'plot.png');
          const pdf = document.querySelector('.rig-inline-pdf-frame');
          const shown = [...document.querySelectorAll('.rig-line .rig-content')].map((l) => {
            const copy = l.cloneNode(true); copy.querySelectorAll('.rig-object').forEach((o) => o.remove()); return copy.textContent; });
          return { image: img ? { width: Math.round(img.getBoundingClientRect().width), natural: img.naturalWidth } : null,
            pdf: pdf ? pdf.getAttribute('src') : null, pdfHeight: pdf ? Math.round(pdf.getBoundingClientRect().height) : 0,
            source: shown.filter((t) => t.includes('[plot.png]') || t.includes('[page.pdf]')) }; })()`,
      );
      // In view, for the picture of the page.
      await js<void>(`document.querySelector('.rig-inline-pdf-frame')?.scrollIntoView({ block: 'end' })`);
      await frames(30);
      await shot("6-agent-picture-and-pdf");
      check(
        "agent.a_picture_and_a_pdf_are_shown_in_their_places",
        inline.image !== null && inline.image.natural === 96 && inline.image.width === 96 &&
          inline.pdf !== null && inline.pdf.startsWith("rig-resource://") && inline.pdfHeight > 100 && inline.source.length === 0,
        inline,
      );
      // A click on the picture shows it enlarged, in front of everything; its keys change its size,
      // and <escape> closes it.  The PDF's button does the same for the PDF (doc/ACP.md 10.10, I6).
      // The overlay's keys are its own, and the engine is not sent them: they are not counted.
      const ownKey = async (keyCode: string) => {
        contents.sendInputEvent({ type: "keyDown", keyCode });
        contents.sendInputEvent({ type: "keyUp", keyCode });
        await frames(6);
      };
      interface Enlarged { open: boolean; kind: string | null; name: string | null; width: number; height: number; cover: number[] }
      const enlarged = () =>
        js<Enlarged>(`(() => { const o = document.querySelector('.rig-media-overlay');
          const shown = o && !o.hidden ? o.querySelector('.rig-media-image, .rig-media-pdf') : null;
          const box = shown ? shown.getBoundingClientRect() : null; const r = o ? o.getBoundingClientRect() : null;
          return { open: !!o && !o.hidden, kind: shown ? (shown.tagName === 'IMG' ? 'image' : 'pdf') : null,
            name: o ? o.getAttribute('aria-label') : null, width: box ? Math.round(box.width) : 0, height: box ? Math.round(box.height) : 0,
            cover: r ? [r.left, r.top, r.width, r.height].map(Math.round) : [] }; })()`);
      const centreOf = (selector: string) =>
        js<number[] | null>(`(() => { const e = document.querySelector(${JSON.stringify(selector)}); if (!e) return null;
          e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
      // (The first measure scrolls it into view, and the second is where it is then.)
      await centreOf(".rig-line .rig-image[alt='plot.png']");
      await frames(10);
      const pictureAt = await centreOf(".rig-line .rig-image[alt='plot.png']");
      if (pictureAt) await mouseAt(pictureAt[0]!, pictureAt[1]!);
      await frames(20);
      const pictureShown = await enlarged();
      await ownKey("=");
      const larger = await enlarged();
      await shot("6-agent-picture-enlarged");
      await ownKey("Escape");
      const pictureClosed = await enlarged();
      await centreOf(".rig-inline-pdf .rig-inline-enlarge");
      await frames(10);
      const pdfAt = await centreOf(".rig-inline-pdf .rig-inline-enlarge");
      if (pdfAt) await mouseAt(pdfAt[0]!, pdfAt[1]!);
      await frames(30);
      const pdfShown = await enlarged();
      await shot("6-agent-pdf-enlarged");
      const closeAt = await centreOf(".rig-media-overlay-close");
      if (closeAt) await mouseAt(closeAt[0]!, closeAt[1]!);
      const pdfClosed = await enlarged();
      const page = await js<number[]>("[window.innerWidth, window.innerHeight]");
      check(
        "agent.a_click_shows_a_picture_or_a_pdf_enlarged",
        pictureShown.open && pictureShown.kind === "image" && pictureShown.name === "plot.png" && pictureShown.width === 96 &&
          larger.width > pictureShown.width && !pictureClosed.open &&
          pdfShown.open && pdfShown.kind === "pdf" && pdfShown.height > inline.pdfHeight && pdfShown.height > page[1]! * 0.8 &&
          pdfShown.cover.join() === [0, 0, ...page].join() && !pdfClosed.open,
        { pictureShown, larger, pictureClosed, pdfShown, pdfClosed, page, inlinePdf: inline.pdfHeight },
      );
      // A picture attached to a prompt that was sent is in miniature under its words: cut to
      // a square as its preview over the cell was, and a click shows it enlarged (doc/ACP.md AT16, AT17).
      await control.eval(
        [
          String.raw`from rig.agent.transcript import Shown as _Sh`,
          String.raw`_mp = _tf.mkdtemp() + '/shot.png'`,
          String.raw`open(_mp, 'wb').write(_png)`,
          String.raw`_as.transcript.user('look at this', shown=(_Sh(_as.transcript.keep_file(_mp)[0], 'shot.png', 'image'),))`,
          String.raw`_as.flush()`,
        ].join("\n"),
      );
      await settle();
      await frames(30);
      const miniatureSelector = ".rig-line .rig-image.rig-image-miniature[alt='shot.png']";
      await centreOf(miniatureSelector);
      await frames(10);
      const miniature = await js<{ width: number; height: number; em: number; loaded: boolean } | null>(
        `(() => { const img = document.querySelector(${JSON.stringify(miniatureSelector)}); if (!img) return null;
          const r = img.getBoundingClientRect();
          return { width: r.width, height: r.height, em: parseFloat(getComputedStyle(img).fontSize), loaded: img.naturalWidth === 96 }; })()`,
      );
      await shot("6-agent-prompt-miniature");
      const miniatureAt = await centreOf(miniatureSelector);
      if (miniatureAt) await mouseAt(miniatureAt[0]!, miniatureAt[1]!);
      await frames(20);
      const miniatureShown = await enlarged();
      await ownKey("Escape");
      check(
        "agent.a_picture_in_a_sent_prompt_is_a_miniature_that_a_click_enlarges",
        miniature !== null && miniature.loaded && Math.abs(miniature.width - 3.5 * miniature.em) <= 2 &&
          Math.abs(miniature.height - miniature.width) <= 1 &&
          miniatureShown.open && miniatureShown.name === "shot.png" && miniatureShown.width === 96,
        { miniature, miniatureShown },
      );
      // A picture that a tool read arrives after its line was laid out, and is taller than
      // the line was: the conversation, which was at its end, stays there, with its cell in view.
      await control.eval(`next(w for w in ${fr}.windows() if w.buffer is _as.buffer).reveal(len(_as.buffer), 'bottom')`);
      await settle();
      await frames(30);
      await settle();
      const fromEnd = () =>
        js<number | null>(`(() => { const cell = document.querySelector('.rig-docked-field .rig-inline-minibuffer'); const w = cell && cell.closest('.rig-view')?.querySelector(':scope > .rig-scroller'); return w ? w.scrollHeight - w.clientHeight - w.scrollTop : null; })()`);
      const before = await fromEnd();
      const beforeLines = await pyText("(_as.buffer.line_count, _as.state)");
      await control.eval(
        "(_ad / 'tall.png').write_bytes((pathlib.Path(rig.__file__).parent.parent / 'frontend' / 'assets' / 'icon.png').read_bytes())\n" +
          "_as._update({'sessionId': _as.session_id, 'update': {'sessionUpdate': 'tool_call', 'toolCallId': 'tall', 'title': 'Read tall.png', " +
          "'kind': 'read', 'status': 'completed', 'locations': [{'path': str(_ad / 'tall.png')}]}})\n_as.flush()",
      );
      for (let i = 0; i < 50; i++) {
        const loaded = await js<boolean>(`[...document.querySelectorAll('img.rig-image')].some((img) => img.alt === 'tall.png' && img.complete && img.naturalWidth > 0)`);
        if (loaded) break;
        await frames(2);
      }
      await settle();
      const tail = await js<{ cell: boolean; picture: number; scroll: number } | null>(
        `(() => { const cell = document.querySelector('.rig-docked-field .rig-inline-minibuffer'); const view = cell && cell.closest('.rig-view');
          const window = view && view.querySelector(':scope > .rig-scroller'); if (!window) return null;
          const box = view.getBoundingClientRect(); const c = cell.getBoundingClientRect();
          const img = [...document.querySelectorAll('img.rig-image')].find((i) => i.alt === 'tall.png');
          return { cell: c.top >= box.top - 1 && c.bottom <= box.bottom + 1, picture: img ? img.getBoundingClientRect().height : 0,
            scroll: window.scrollHeight - window.clientHeight - window.scrollTop }; })()`,
      );
      await shot("6-agent-tail-picture");
      check(
        "agent.a_picture_that_arrives_keeps_the_conversation_at_its_end",
        tail !== null && tail.picture > 40 && tail.cell && tail.scroll <= 1,
        { tail, before, beforeLines, after: await pyText("(_as.buffer.line_count, _as.state)") },
      );
      // A turn that streams in: thoughts, tool calls and a long answer arrive faster than
      // the frontend draws them. The conversation, which was at its end, follows them, and
      // its cell stays in view at the bottom of the window throughout.
      const cellPlace = () =>
        js<{ cell: boolean; scroll: number } | null>(
          `(() => { const cell = document.querySelector('.rig-docked-field .rig-inline-minibuffer'); const view = cell && cell.closest('.rig-view');
            const window = view && view.querySelector(':scope > .rig-scroller'); if (!window) return null;
            const box = view.getBoundingClientRect(); const c = cell.getBoundingClientRect();
            return { cell: c.top >= box.top - 1 && c.bottom <= box.bottom + 1, scroll: Math.round(window.scrollHeight - window.clientHeight - window.scrollTop) }; })()`,
        );
      await control.eval(
        "def _burst():\n" +
          "    u = lambda kind, **f: _as._update({'sessionId': _as.session_id, 'update': {'sessionUpdate': kind, **f}})\n" +
          "    steps = []\n" +
          "    for n in range(40):\n" +
          "        steps.append(lambda n=n: u('agent_thought_chunk', content={'type': 'text', 'text': f'Weighing route {n}. ' * 6}))\n" +
          "        steps.append(lambda n=n: u('tool_call', toolCallId=f'burst{n}', title=f'Ran rg -n pattern{n} src/', kind='execute', status='completed'))\n" +
          "        steps.append(lambda n=n: u('agent_message_chunk', content={'type': 'text', 'text': f'\\n\\n**Point {n}.** ' + 'The argument extends to this case as well. ' * 8 + '\\n\\n- first\\n- second\\n'}))\n" +
          "    for i, step in enumerate(steps):\n" +
          "        ed.loop.call_later(0.004 * i, step)\n" +
          "    ed.loop.call_later(0.004 * len(steps) + 0.05, _as.flush)\n" +
          "_burst()",
      );
      const during: ({ cell: boolean; scroll: number } | null)[] = [];
      for (let i = 0; i < 12; i++) {
        await frames(4);
        during.push(await cellPlace());
      }
      await new Promise((resolve) => setTimeout(resolve, 800));
      await settle();
      await frames(10);
      await settle();
      const burst = await cellPlace();
      await shot("6-agent-tail-burst");
      check(
        "agent.a_turn_that_streams_in_keeps_the_cell_at_the_bottom",
        burst !== null && burst.cell && burst.scroll <= 1,
        { burst, during, lines: await pyText("_as.buffer.line_count") },
      );
      // The cell is at the bottom of the window, not of the conversation: scrolled to the
      // top, the conversation shows its first lines, and the cell is still in view under
      // them, the last thing in the window (ALG-240, doc/ACP.md 10.4).
      await js<void>(`(() => { const w = document.querySelector('.rig-docked-field .rig-inline-minibuffer')?.closest('.rig-view')?.querySelector(':scope > .rig-scroller'); if (w) w.scrollTop = 0; })()`);
      await frames(6);
      await settle();
      const scrolledUp = await js<{ cell: boolean; under: boolean; last: number; top: number } | null>(
        `(() => { const cell = document.querySelector('.rig-docked-field .rig-inline-minibuffer'); const view = cell && cell.closest('.rig-view');
          const window = view && view.querySelector(':scope > .rig-scroller'); if (!window) return null;
          const box = window.getBoundingClientRect(); const c = cell.getBoundingClientRect(); const v = view.getBoundingClientRect();
          const modeline = view.querySelector(':scope > .rig-modeline'); const end = modeline ? modeline.getBoundingClientRect().top : v.bottom;
          return { cell: c.top >= v.top && c.bottom <= end + 1, under: c.top >= box.bottom - 1, last: Math.round(end - c.bottom), top: Math.round(window.scrollTop) }; })()`,
      );
      await shot("6-agent-cell-docked-scrolled-up");
      check(
        "agent.the_cell_stays_at_the_bottom_of_the_window_when_scrolled_up",
        scrolledUp !== null && scrolledUp.cell && scrolledUp.under && scrolledUp.top <= 1 && scrolledUp.last >= 0 && scrolledUp.last < 60,
        scrolledUp,
      );
      await control.eval(`next(w for w in ${fr}.windows() if w.buffer is _as.buffer).reveal(len(_as.buffer), 'bottom')`);
      await settle();
      // An agent's questions are asked in the prompt: the question, its title and its
      // choices are read as prose, in the system's font (INTERFACE T1, doc/ACP.md 26.3).
      await control.eval("_as.send('questions')");
      for (let i = 0; i < 100 && !(await js<boolean>("!!document.querySelector('.rig-palette:not([hidden]) .rig-popup-item')")); i++) await frames(3);
      await settle();
      const formFonts = await js<{ label: string; labelText: string; choice: string; note: string; typed: string;
        gap: number; left: number; width: number; above: boolean } | null>(
        `(() => { const palette = document.querySelector('.rig-palette:not([hidden])'); if (!palette) return null;
          const f = (sel) => { const el = palette.querySelector(sel); return el ? getComputedStyle(el).fontFamily : ''; };
          const box = palette.getBoundingClientRect(); const cell = document.querySelector('.rig-inline-minibuffer')?.getBoundingClientRect();
          return { label: f('.rig-palette-label'), labelText: palette.querySelector('.rig-palette-label')?.textContent ?? '',
            choice: f('.rig-popup-text'), note: f('.rig-popup-note'), typed: f('.rig-view .rig-line'),
            gap: cell ? Math.round(cell.top - box.bottom) : -1, left: cell ? Math.round(box.left - cell.left) : -1,
            width: cell ? Math.round(box.width - cell.width) : -1, above: palette.classList.contains('rig-palette-above') }; })()`,
      );
      await shot("6-agent-form-question");
      press("g", ["control"]);
      await agentState("idle");
      check(
        "agent.a_question_of_a_form_is_in_the_system_font",
        formFonts !== null && formFonts.labelText.startsWith("Which window") &&
          [formFonts.label, formFonts.choice, formFonts.note].every((family) => family.includes("system-ui")),
        formFonts,
      );
      // It is drawn just above the conversation's input cell, as wide as it (doc/ACP.md 26.3).
      check(
        "agent.a_question_of_a_form_is_just_above_the_input_cell",
        formFonts !== null && formFonts.above && formFonts.gap >= 0 && formFonts.gap <= 10 && Math.abs(formFonts.left) <= 1 && Math.abs(formFonts.width) <= 1,
        formFonts,
      );
      // -- the background tasks, under the outline (doc/ACP.md 32.4) --
      // The agent runs `sleep 30` in a shell and ends its turn: the panel lists it under the
      // outline, and a click on its stop button ends it.
      await control.call("engine.call", "view.toggle_options_sidebar", []);
      await control.eval("_as.send('background 30')");
      await agentState("idle");
      const tasksShown = () =>
        js<{ hidden: boolean; text: string; tasks: number[]; belowOutline: boolean; stop: number[] | null; stopName: string } | null>(
          `(() => { const pane = document.querySelector('.rig-background-pane'); const outline = document.querySelector('.rig-outline-body');
            if (!pane || !outline) return null; const snap = window.rigDebug.snapshot().workbench.background;
            const stop = pane.querySelector('.rig-background-stop'); const r = stop ? stop.getBoundingClientRect() : null;
            return { ...snap, belowOutline: pane.getBoundingClientRect().top >= outline.getBoundingClientRect().bottom - 1,
              stop: r ? [r.left + r.width / 2, r.top + r.height / 2, r.width, r.height] : null, stopName: stop ? stop.getAttribute('aria-label') : '' }; })()`,
        );
      let tasks = await tasksShown();
      for (let i = 0; i < 100 && !(tasks && tasks.tasks.length > 0); i++) {
        await frames(6);
        tasks = await tasksShown();
      }
      await shot("agent-background-tasks");
      check(
        "agent.the_background_tasks_are_listed_under_the_outline_with_a_stop_button",
        tasks !== null && !tasks.hidden && tasks.tasks.length === 1 && tasks.text.includes("sleep 30") && tasks.text.includes("CPU ") &&
          tasks.belowOutline && tasks.stopName === "Stop sleep 30" && tasks.stop !== null && (tasks.stop[2] ?? 0) >= 24 && (tasks.stop[3] ?? 0) >= 24,
        tasks,
      );
      if (tasks?.stop) await mouseAt(tasks.stop[0] ?? 0, tasks.stop[1] ?? 0);
      let stopped = await tasksShown();
      for (let i = 0; i < 100 && !(stopped && stopped.tasks.length === 0); i++) {
        await frames(6);
        stopped = await tasksShown();
      }
      check("agent.a_click_on_its_stop_button_ends_a_background_task", stopped !== null && stopped.tasks.length === 0 && stopped.text.includes("No background tasks"), stopped);
      await control.call("engine.call", "view.toggle_options_sidebar", []);
      await settle();
      await control.call("engine.call", "view.toggle_workbench", []);
      await settle();
      await control.eval(
        `_aw = [w for w in ${fr}.windows() if w.buffer is _as.buffer]\ned.buffers.kill(_as.buffer)\n` +
          `[${fr}.delete_window(w) for w in _aw if len(${fr}.windows()) > 1]\n${fr}.focus_view(_w0)`,
      );
      await settle();
      check("agent.input_cell_goes", (await arrangement()).views.every((v) => !v.inline) && (await pyText("_as.cell")) === "None");
    }
    await control.eval("ed.options.agent_unsaved = _au");

    // -- images, through the private resource scheme --
    // A real picture: 8 by 8, solid orange.
    const makePng = (size: number, rgb: [number, number, number]) => {
      const chunk = (type: string, data: Buffer) => {
        const body = Buffer.concat([Buffer.from(type, "ascii"), data]);
        const length = Buffer.alloc(4);
        length.writeUInt32BE(data.length);
        const crc = Buffer.alloc(4);
        crc.writeUInt32BE(zlib.crc32(body) >>> 0);
        return Buffer.concat([length, body, crc]);
      };
      const header = Buffer.alloc(13);
      header.writeUInt32BE(size, 0);
      header.writeUInt32BE(size, 4);
      header.set([8, 2, 0, 0, 0], 8); // 8 bits a channel, RGB
      const row = Buffer.concat([Buffer.from([0]), Buffer.from(new Array<number[]>(size).fill(rgb).flat())]);
      const pixels = zlib.deflateSync(Buffer.concat(new Array<Buffer>(size).fill(row)));
      return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", header), chunk("IDAT", pixels), chunk("IEND", Buffer.alloc(0))]);
    };
    const png = makePng(8, [255, 140, 0]);
    const pngPath = path.join(os.tmpdir(), `rig-smoke-${process.pid}.png`);
    writeFileSync(pngPath, png);
    const secretPath = path.join(os.tmpdir(), `rig-smoke-secret-${process.pid}.png`);
    writeFileSync(secretPath, png);
    await control.eval(
      `_k.replace(0, len(_k), 'see X and Y here')\n_img = ed.resources.image(${JSON.stringify(pngPath)})\n` +
        `_raw = ed.resources.image(data=__import__('base64').b64decode(${JSON.stringify(png.toString("base64"))}), mime='image/png')\n` +
        `_s1 = _k.layer('img').add(4, 5, display={'image': _img, 'width': 24, 'height': 24, 'alt': 'dot'})\n` +
        `_s2 = _k.layer('img').add(10, 11, display={'image': _raw, 'alt': 'raw'})`,
    );
    await settle();
    await frames(6);
    await shot("5-images");
    const images = await js<{ src: string; complete: boolean; naturalWidth: number; width: number; alt: string }[]>("window.rigDebug.images()");
    check(
      "f4.images_show",
      images.length === 2 && images.every((i) => i.complete && i.naturalWidth === 8) && (images[0]?.src ?? "").startsWith(`rig-resource://frame-${frame}/`) &&
        (images[1]?.src ?? "").startsWith("blob:") && images[0]?.width === 24 && images[0]?.alt === "dot",
      images,
    );
    // Only what the engine defined is served: not another id, and not a path of the page's choosing.
    const refused = await js<string[]>(`Promise.all([
      "rig-resource://frame-${frame}/9999",
      "rig-resource://frame-${frame}/" + encodeURIComponent(${JSON.stringify(secretPath)}),
      "rig-resource://frame-${frame + 1000}/1",
      "file://" + ${JSON.stringify(secretPath)},
    ].map((src) => new Promise((resolve) => { const i = new Image(); i.onload = () => resolve("loaded"); i.onerror = () => resolve("refused"); i.src = src; })))`);
    check("f4.only_defined_resources_are_served", refused.every((r) => r === "refused"), refused);
    await control.eval("_s1.remove(); _s2.remove()");
    await settle();

    // An image with no stated size is taller than its line was when the line was
    // measured.  When it arrives the view lays out again by itself: nothing else
    // happens here to cause a render.
    const tallPath = path.join(os.tmpdir(), `rig-smoke-tall-${process.pid}.png`);
    writeFileSync(tallPath, makePng(60, [0, 160, 255]));
    await control.eval(
      `_k.replace(0, len(_k), 'X tall\\nbelow it'); ${win}.selections.set([(len(_k), len(_k))])\n` +
        `_tall = ed.resources.image(${JSON.stringify(tallPath)}); _s3 = _k.layer('img').add(0, 1, display={'image': _tall, 'alt': 'tall'})`,
    );
    await control.call("engine.idle", 10);
    let late: { loaded: boolean; lineTop: number; cursorTop: number; lineHeight: number } = { loaded: false, lineTop: 0, cursorTop: -1, lineHeight: 0 };
    for (let i = 0; i < 100; i++) {
      await new Promise((resolve) => setTimeout(resolve, 30));
      late = await js(`(() => {
        const img = document.querySelector('img.rig-image');
        const line = document.querySelector('.rig-window .rig-line[data-line="2"]');
        const cursor = document.querySelector('.rig-window .rig-primary');
        return {
          loaded: !!img && img.complete && img.naturalWidth === 60,
          lineTop: line ? line.getBoundingClientRect().top : -1,
          cursorTop: cursor ? cursor.getBoundingClientRect().top : -2,
          lineHeight: document.querySelector('.rig-window .rig-line[data-line="1"]').getBoundingClientRect().height,
        };
      })()`);
      if (late.loaded && Math.abs(late.lineTop - late.cursorTop) < 3) break;
    }
    check("f4.a_late_image_is_laid_out_again", late.loaded && late.lineHeight >= 60 && Math.abs(late.lineTop - late.cursorTop) < 3, late);
    await control.eval("_s3.remove()");
    await settle();

    // -- the clipboard, through the main process --
    const savedClipboard = await clipboard.readText();
    try {
      await control.eval(`_k.replace(0, len(_k), 'copy this text'); ${win}.selections.set([(5, 9)])`);
      await settle();
      press("w", ["alt"]);
      await settle();
      await frames(4);
      const copied = await clipboard.readText();
      clipboard.writeText("from outside");
      await control.eval(`${win}.selections.set([(len(_k), len(_k))])`);
      await settle();
      press("y", ["control"]);
      await settle();
      check("f4.clipboard_both_ways", copied === "this" && (await pyText("_k.text")) === "'copy this textfrom outside'", { copied, text: await pyText("_k.text") });

      // -- the application menu, built from the engine's `menu` event --
      const menu = shell.appMenu();
      const labels = (menu?.items ?? []).map((item) => item.label);
      const find = (top: string, label: string) => menu?.items.find((i) => i.label === top)?.submenu?.items.find((i) => i.label === label);
      const selectAll = find("Edit", "Select All");
      const open = find("File", "Open…");
      selectAll?.click();
      await frames(4);
      await settle();
      const selectedAll = await pyText(`${win}.selections.primary.text`);
      clipboard.writeText(" MENU");
      await control.eval(`${win}.selections.set([(len(_k), len(_k))])`);
      await settle();
      find("Edit", "Paste")?.click();
      await frames(6);
      await settle();
      check(
        "f4.application_menu",
        ["File", "Edit", "Tools", "View", "Help"].every((l) => labels.includes(l)) && selectAll !== undefined &&
          selectedAll === "'copy this textfrom outside'" && (await pyText("_k.text")).endsWith(" MENU'") &&
          (process.platform !== "darwin" || (labels[0] !== "File" && open?.accelerator === "Cmd+O")),
        { labels, selectedAll, text: await pyText("_k.text"), openAccelerator: open?.accelerator },
      );

      // -- the About window (ALG-22): its own, not the system's panel for Electron --
      const aboutItem = process.platform === "darwin" ? menu?.items[0]?.submenu?.items.find((i) => i.label === "About Rig") : find("Help", "About Rig");
      aboutItem?.click();
      // Chosen twice, it is still one window: the second asking is given the first's.
      const about = aboutItem ? await limited("the About window", () => shell.about()) : null;
      const said = about
        ? await limited("the About window's page", () =>
            about.webContents.executeJavaScript(
              `(() => {
                const text = (q) => document.querySelector(q)?.textContent ?? "";
                const notices = document.querySelector(".notices");
                const icon = document.querySelector(".icon");
                return {
                  title: document.title,
                  name: text("h1"),
                  version: text(".version"),
                  copyright: text(".copyright"),
                  runtime: text(".runtime"),
                  titles: [...document.querySelectorAll(".notices h2")].map((h) => h.textContent),
                  gpl: notices.textContent.includes("GNU GENERAL PUBLIC LICENSE"),
                  mit: notices.textContent.includes("Permission is hereby granted, free of charge"),
                  overflow: getComputedStyle(notices).overflowY,
                  noticesHeight: [notices.scrollHeight, notices.clientHeight],
                  pageHeight: [document.documentElement.scrollHeight, innerHeight],
                  noticesBottom: notices.getBoundingClientRect().bottom,
                  icon: [icon.naturalWidth, icon.getBoundingClientRect().width],
                  scripts: document.scripts.length,
                };
              })()`,
              true,
            ) as Promise<{
              title: string; name: string; version: string; copyright: string; runtime: string; titles: string[]; gpl: boolean; mit: boolean;
              overflow: string; noticesHeight: [number, number]; pageHeight: [number, number]; noticesBottom: number; icon: [number, number]; scripts: number;
            }>,
          )
        : null;
      const engineSays = (await control.call("engine.about")) as { version: string; commit: string };
      check("about.opens_from_the_menu", aboutItem !== undefined && about !== null && said?.title === "About Rig" && said.name === "Rig" && said.scripts === 0, {
        item: aboutItem?.label, role: aboutItem?.role, said: said && { title: said.title, name: said.name, scripts: said.scripts },
      });
      check(
        "about.says_rig_version_commit_and_copyright",
        said !== null && /^[0-9a-f]{7,}$/.test(engineSays.commit) && said.version === `Version ${engineSays.version} (${engineSays.commit})` &&
          !said.version.includes(process.versions.electron) && /^© \d{4} algoterranean$/.test(said.copyright) && said.runtime.includes(`Electron ${process.versions.electron}`),
        said && { version: said.version, copyright: said.copyright, runtime: said.runtime, engineSays },
      );
      check(
        "about.notices_are_all_there",
        said !== null && said.gpl && said.mit && said.titles[0] === "Rig" && said.titles[1] === `Electron ${process.versions.electron}` &&
          ["Colour themes", "GNU General Public License, version 3", "Chromium, Node.js and what they contain"].every((t) => said.titles.includes(t)),
        said?.titles,
      );
      check(
        "about.notices_scroll_and_the_page_does_not",
        said !== null && said.overflow === "auto" && said.noticesHeight[0] > said.noticesHeight[1] * 5 && said.noticesHeight[1] > 150 &&
          said.pageHeight[0] <= said.pageHeight[1] && said.noticesBottom <= said.pageHeight[1] && said.icon[0] >= 256 && said.icon[1] > 0,
        said && { overflow: said.overflow, notices: said.noticesHeight, page: said.pageHeight, bottom: said.noticesBottom, icon: said.icon },
      );
      const aboutShots = process.env["RIG_SMOKE_SHOTS"];
      if (about && aboutShots) writeFileSync(path.join(aboutShots, "about.png"), (await limited("a picture of the About window", () => about.webContents.capturePage())).toPNG());
      if (about && process.platform === "darwin") {
        // The window is not shown here, so the focus it would be given is given by hand.
        const top = () => (Menu.getApplicationMenu()?.items ?? []).map((i) => i.label);
        const roles = () => (Menu.getApplicationMenu()?.items ?? []).flatMap((i) => i.submenu?.items ?? []).map((i) => String(i.role ?? "").toLowerCase()).filter((r) => r.length > 0);
        about.emit("focus");
        const whileAbout = { top: top(), roles: roles() };
        state.window.emit("focus");
        const afterwards = top();
        check(
          "about.has_its_own_menu_while_in_front",
          !whileAbout.top.includes("File") && whileAbout.top.includes("Edit") && whileAbout.roles.includes("copy") && whileAbout.roles.includes("selectall") &&
            !whileAbout.roles.includes("cut") && !whileAbout.roles.includes("paste") && afterwards.includes("File") && afterwards.includes("Tools"),
          { whileAbout, afterwards },
        );
      }
      const sameWindow = about !== null && (await limited("the About window again", () => shell.about())) === about;
      const closed = about ? new Promise<void>((resolve) => about.once("closed", () => resolve())) : Promise.resolve();
      about?.close();
      await limited("the About window closing", () => closed);
      check("about.is_one_window_and_closes", sameWindow && about !== null && about.isDestroyed(), { sameWindow });
    } finally {
      clipboard.writeText(savedClipboard);
    }

    // -- a second window on the same buffer --
    await control.eval(`_k.replace(0, len(_k), 'shared text'); ${win}.selections.set([(0, 0)])`);
    await settle();
    const windowsBefore = shell.windows.size;
    press("x", ["control"]);
    press("5");
    press("2");
    await settle();
    let second: { window: BrowserWindow; frame: number | null } | undefined;
    for (let i = 0; i < 100 && (second === undefined || second.frame === null); i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
      second = [...shell.windows.values()].find((w) => w.window !== state.window);
    }
    const js2 = <T>(code: string) =>
      limited(`second window ${code}`, () => (second as { window: BrowserWindow }).window.webContents.executeJavaScript(code, true) as Promise<T>);
    const secondFrame = second?.frame ?? -1;
    await control.eval(`ed.frames[${secondFrame}].window.show(_k)`);
    await control.call("engine.idle", 10);
    await js2<void>("window.rigDebug.frames(4)");
    type("typed in the first, ");
    await settle();
    await js2<void>("window.rigDebug.frames(4)");
    const inSecond = await js2<string>("document.querySelector('.rig-window .rig-content').textContent");
    check(
      "f4.second_window_same_buffer",
      shell.windows.size === windowsBefore + 1 && secondFrame > 0 && secondFrame !== frame &&
        inSecond === "typed in the first, shared text" && (await pyText("len(ed.frames)")) === "2",
      { windows: shell.windows.size, secondFrame, inSecond },
    );
    second?.window.destroy();
    for (let i = 0; i < 60 && (await pyText("len(ed.frames)")) !== "1"; i++) await new Promise((resolve) => setTimeout(resolve, 50));
    check("f4.closing_a_window_removes_its_frame", (await pyText("len(ed.frames)")) === "1" && shell.windows.size === windowsBefore);

    // -- the workbench: regions, the project sidebar, the status bar (WORKSPACE W-2) --
    {
      type Box = [x: number, y: number, width: number, height: number];
      interface Bench {
        meta: Box | null; project: Box | null; details: Box | null; options: Box | null;
        status: Box; statusPlain: boolean; files: Box; git: Box; centre: string;
        toggles: Record<string, boolean>;
        projects: { name: string; current: boolean; unsaved: boolean; rect: Box; buffers: { name: string; active: boolean; modified: boolean; rect: Box }[] }[];
        statusLeft: string[]; statusRight: string[];
      }
      const bench = async () => (await js<{ workbench: Bench }>("window.rigDebug.snapshot()")).workbench;
      const mainRect = () => js<Box>(`(() => { const r = document.querySelector('.rig-main-area').getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; })()`);
      const rectOf = (selector: string) => js<Box>(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()`);
      const plain = await bench();
      const plainMain = await mainRect();
      check(
        "workbench.hidden_it_is_the_main_area_and_a_message_strip",
        plain.meta === null && plain.project === null && plain.details === null && plain.options === null && plain.statusPlain &&
          plainMain[0] === 0 && plainMain[1] === 0 && plainMain[2] === 1000,
        { plain, plainMain },
      );
      await control.eval(
        `import tempfile, pathlib\n_wd = pathlib.Path(tempfile.mkdtemp()).resolve()\n` +
          `for _n in ('alpha', 'beta'):\n    (_wd / _n).mkdir()\n    (_wd / _n / (_n + '.txt')).write_text('in ' + _n + '\\n')\n` +
          `_wf = ed.frames[${frame}]\n_wa = ed.workspaces.add(_wd / 'alpha')\n_wb = ed.workspaces.add(_wd / 'beta')\n` +
          `_wf.switch(_wa)\ned.show(ed.buffers.visit(_wd / 'alpha' / 'alpha.txt'), focus=True)\n` +
          `_wf.switch(_wb)\ned.show(ed.buffers.visit(_wd / 'beta' / 'beta.txt'), focus=True)`,
      );
      await control.call("engine.call", "view.toggle_workbench", []);
      await settle();
      const open = await bench();
      const openMain = await mainRect();
      await shot("14-workbench");
      const none: Box = [0, 0, 0, 0];
      const [mx, my, mw, mh] = open.meta ?? none;
      const [px, py, pw, ph] = open.project ?? none;
      const [dx, dy, dw, dh] = open.details ?? none;
      const [sx, sy, sw, sh] = open.status;
      check(
        "workbench.regions_are_where_they_are_named",
        // The meta bar and the status bar span the frame, top and bottom.
        mx === 0 && my === 0 && mw === 1000 && mh > 20 && sx === 0 && sw === 1000 && Math.abs(sy + sh - 700) <= 1 &&
          // Between them: project sidebar, details sidebar, main area, left to right.
          px === 0 && py === mh && Math.abs(py + ph - sy) <= 1 && pw > 100 &&
          Math.abs(dx - (px + pw)) <= 3 && dy === mh && dh === ph && dw > 150 &&
          Math.abs(openMain[0] - (dx + dw)) <= 3 && Math.abs(openMain[0] + openMain[2] - 1000) <= 1 && openMain[1] === mh &&
          // The options sidebar is there to be shown, and is not at first.
          open.options === null && !open.statusPlain &&
          // With no remote on GitHub, the details sidebar is files above and git below, in equal heights.
          Math.abs((open.files[3] as number) - (open.git[3] as number)) <= 2 && (open.files[1] as number) < (open.git[1] as number) && (open.files[3] as number) > 100,
        { open, openMain },
      );
      check(
        "workbench.project_sidebar_and_bars_show_what_the_engine_says",
        JSON.stringify(open.projects.slice(1).map((p) => [p.name, p.current])) === '[["alpha",false],["beta",true]]' &&
          // The default project is first, called by its directory, which is the test's own.
          open.projects[0]?.current === false && open.projects[0]?.name === (await pyText("ed.workspaces.meta.name")).slice(1, -1) &&
          open.centre === "Search everything" && open.statusLeft[0] === "beta" && open.statusRight[0] === "Ln 1, Col 1" &&
          open.statusRight.includes("UTF-8") && open.statusRight.includes("LF") &&
          JSON.stringify(open.toggles) === '{"project":true,"details":true,"bottom":false,"options":false}',
        open,
      );

      // The status bar has a little room above and below what it shows.
      const statusRoom = await js<number[]>(
        `(() => { const bar = document.querySelector('.rig-status-bar').getBoundingClientRect();
            return [...document.querySelectorAll('.rig-status-bar .rig-status-item')].flatMap((i) => { const r = i.getBoundingClientRect(); return [r.top - bar.top, bar.bottom - r.bottom]; }); })()`,
      );
      check("workbench.status_bar_is_padded", statusRoom.length > 0 && statusRoom.every((room) => room >= 3), statusRoom);

      // A window with no modeline has no bar where one would be: its text has the room.
      const modelineRoom = () =>
        js<number[]>(`[...document.querySelectorAll('.rig-window .rig-view')].map((v) => v.getBoundingClientRect().bottom - v.querySelector('.rig-scroller').getBoundingClientRect().bottom)`);
      const withModeline = await modelineRoom();
      await control.call("engine.call", "view.toggle_modeline", []);
      await frames(6);
      await settle();
      const withoutModeline = await modelineRoom();
      await control.call("engine.call", "view.toggle_modeline", []);
      await frames(6);
      await settle();
      check(
        "workbench.a_hidden_modeline_takes_no_room",
        withModeline.length > 0 && withModeline.every((r) => r > 10) && withoutModeline.every((r) => r === 0) && (await modelineRoom()).every((r) => r > 10),
        { withModeline, withoutModeline },
      );

      // The command field has room above and below it in the meta bar.
      const commandField = await rectOf(".rig-meta-centre");
      const above = (commandField[1] as number) - my;
      const below = my + mh - ((commandField[1] as number) + (commandField[3] as number));
      check("workbench.the_command_field_has_room_around_it", above >= 5 && below >= 5 && Math.abs(above - below) <= 1.5, { commandField, meta: [mx, my, mw, mh], above, below });

      // The field that searches everything looks like one: a magnifier and a placeholder in `dim`
      // (doc/CONSISTENCY.md stage 3).
      const searchField = await js<{ text: string; magnifier: boolean; colour: string; dim: string }>(
        `(() => { const f = document.querySelector('.rig-meta-centre'); const p = f.querySelector('.rig-meta-placeholder');
          const probe = document.createElement('span'); probe.style.color = 'var(--rig-dim)'; document.body.append(probe);
          const dim = getComputedStyle(probe).color; probe.remove();
          return { text: f.textContent, magnifier: f.querySelector('svg.rig-meta-magnifier') !== null, colour: p ? getComputedStyle(p).color : '', dim }; })()`,
      );
      check("consistency.the_search_field_has_its_placeholder", searchField.text === "Search everything" && searchField.magnifier && searchField.colour === searchField.dim, searchField);
      // A message with buttons is a notice, which a click reaches and which stays until it is dismissed.
      await control.eval(`${fr}.show_message('Some text was kept.', 'warning', [('Recover…', 'recover')])`);
      await settle();
      const notice = await js<{ buttons: string[]; reachable: boolean } | null>(
        `(() => { const n = document.querySelector('.rig-notice'); if (!n) return null;
          return { buttons: [...n.querySelectorAll('button')].map((b) => b.textContent), reachable: getComputedStyle(n).pointerEvents !== 'none' }; })()`,
      );
      await js(`document.querySelector('.rig-notice .rig-notice-dismiss')?.click()`);
      await settle();
      const dismissed = await js<boolean>("document.querySelector('.rig-notice') === null");
      check(
        "consistency.a_notice_has_its_buttons_and_is_dismissed",
        notice !== null && notice.buttons.join("|") === "Recover…|Dismiss" && notice.reachable && dismissed,
        { notice, dismissed },
      );
      // The accent's colour is on the keyboard's focus, the selection and the current place only,
      // and on a conversation in the project sidebar, which also has its sign (doc/CONSISTENCY.md stage 2).
      const accented = await js<{ accent: string; found: string[]; agentIcons: number }>(
        `(() => { const probe = document.createElement('span'); probe.style.color = 'var(--rig-accent)'; document.body.append(probe);
          const accent = getComputedStyle(probe).color; probe.remove();
          const allowed = ['.rig-agent-buffer', '.rig-outline-current', '.rig-keymenu', '.rig-searchbox-switch', '.rig-setting', '.rig-settings-tab', '.rig-preview'];
          // The chrome: a buffer's text is in the theme's faces, a link's among them.
          const found = [...document.querySelectorAll('.rig-meta-bar *, .rig-sidebar *, .rig-status-bar *, .rig-tabs *')].filter((el) => el.getClientRects().length > 0 && el.childElementCount === 0 && (el.textContent ?? '').trim() !== '' &&
            getComputedStyle(el).color === accent && !allowed.some((a) => el.closest(a)));
          return { accent, found: found.slice(0, 8).map((el) => el.className + ': ' + (el.textContent ?? '').slice(0, 30)),
            agentIcons: document.querySelectorAll('.rig-agent-buffer > svg.rig-agent-icon').length }; })()`,
      );
      check("consistency.the_accent_is_on_focus_and_selection_only", accented.found.length === 0, accented);
      // The tools of the sidebars are symbols of one set, drawn, and no glyph of a font
      // (doc/CONSISTENCY.md stage 5).
      const tools = await js<{ count: number; glyphs: string[]; widths: string[] }>(
        `(() => { const tools = [...document.querySelectorAll('.rig-pane-tool')].filter((b) => b.getClientRects().length > 0);
          return { count: tools.length, glyphs: tools.filter((b) => b.textContent.trim() !== '' || !b.querySelector('svg.rig-symbol')).map((b) => b.title + ': ' + b.textContent),
            widths: [...new Set(tools.flatMap((b) => [...b.querySelectorAll('svg.rig-symbol')].map((svg) => getComputedStyle(svg).strokeWidth)))] }; })()`,
      );
      check("consistency.the_sidebars_tools_are_drawn_symbols", tools.count >= 5 && tools.glyphs.length === 0 && tools.widths.length === 1, tools);
      // The toggles of the meta bar take a click over 24 by 24 pixels (doc/CONSISTENCY.md stage 6).
      await targetsCheck("a11y.the_meta_bars_toggles_are_24_by_24", [".rig-meta-toggle"]);
      // The toggles at the right of the meta bar are drawn icons, filled for a region that is shown.
      const icons = await js<{ region: string; drawn: boolean; filled: boolean; width: number }[]>(
        `[...document.querySelectorAll('.rig-meta-toggle')].map((b) => ({ region: b.dataset.region, drawn: b.querySelector('svg.rig-toggle-icon rect.rig-toggle-frame') !== null && b.textContent === '',
           filled: getComputedStyle(b.querySelector('.rig-toggle-pane')).fill !== 'none', width: b.querySelector('svg').getBoundingClientRect().width }))`,
      );
      check(
        "workbench.the_toggles_are_icons_filled_when_their_region_is_shown",
        JSON.stringify(icons.map((i) => [i.region, i.filled])) === '[["project",true],["details",true],["bottom",false],["options",false]]' && icons.every((i) => i.drawn && i.width >= 14),
        icons,
      );

      // The button that adds a project is in the Projects heading, at its right.
      const addAt = await rectOf(".rig-project-sidebar .rig-project-add");
      const headingAt = await rectOf(".rig-project-sidebar .rig-sidebar-heading");
      check(
        "workbench.the_add_button_is_at_the_right_of_the_projects_heading",
        (addAt[1] as number) >= (headingAt[1] as number) - 1 && (addAt[1] as number) + (addAt[3] as number) <= (headingAt[1] as number) + (headingAt[3] as number) + 1 &&
          (addAt[0] as number) + (addAt[2] as number) > px + pw - 24 && (addAt[0] as number) > px + pw / 2,
        { addAt, headingAt, sidebar: [px, py, pw, ph] },
      );

      // A click on a project switches the main area to it.
      const alpha = open.projects[1] as { rect: Box }; // meta is first, then the projects in their order
      await mouseAt(centre(alpha.rect)[0], centre(alpha.rect)[1]);
      await settle();
      const switched = await bench();
      const shownText = await js<string>("document.querySelector('.rig-window .rig-content')?.textContent ?? ''");
      check(
        "workbench.a_click_on_a_project_switches_to_it",
        switched.projects[1]?.current === true && switched.centre === "Search everything" && shownText === "in alpha" &&
          (await pyText("_wf.workspace.name")) === "'alpha'" && (await js<string>("document.title")) === "alpha - Rig",
        { projects: switched.projects, shownText, title: await js<string>("document.title") },
      );
      type("x");
      await settle();
      const dirty = await bench();
      check("workbench.unsaved_work_is_marked_on_its_project", dirty.projects[1]?.unsaved === true && dirty.projects[2]?.unsaved === false, dirty.projects);
      // Under each project, a row for each buffer open in it; a click shows that buffer, in its project.
      const underAlpha = dirty.projects[1]?.buffers.map((b) => [b.name, b.active, b.modified]);
      const betaRow = dirty.projects[2]?.buffers.find((b) => b.name === "beta.txt") as { rect: Box };
      await mouseAt(centre(betaRow.rect)[0], centre(betaRow.rect)[1]);
      await settle();
      const viaRow = { project: await pyText("_wf.workspace.name"), buffer: await pyText("_wf.window.buffer.name"), rows: (await bench()).projects[2]?.buffers.map((b) => [b.name, b.active]) };
      check(
        "workbench.a_project_lists_its_buffers_and_a_click_shows_one",
        JSON.stringify(underAlpha) === '[["alpha.txt",true,true]]' && betaRow.rect[1] > (dirty.projects[2]?.rect[1] ?? 9999) &&
          viaRow.project === "'beta'" && viaRow.buffer === "'beta.txt'" && JSON.stringify(viaRow.rows) === '[["beta.txt",true]]',
        { underAlpha, betaRow, viaRow },
      );
      await control.call("engine.call", "project.switch", ["alpha"]);
      await settle();
      press("/", ["control"]);
      await settle();

      // The toggles: a key, and a button in the meta bar.
      press("b", ["meta"]);
      await settle();
      const noDetails = await bench();
      const widerMain = await mainRect();
      const button = await rectOf('.rig-meta-toggle[data-region="project"]');
      await mouseAt((button[0] as number) + (button[2] as number) / 2, (button[1] as number) + (button[3] as number) / 2);
      await settle();
      const noProject = await bench();
      const widestMain = await mainRect();
      // A click on a button must not take the keyboard from the text: the
      // input method works only while the element typed into has the focus.
      const focusKept = await js<boolean>("document.activeElement === document.getElementById('root')");
      check("workbench.a_click_on_the_frame_leaves_the_keyboard_with_the_text", focusKept, focusKept);
      check(
        "workbench.sidebars_hide_and_give_their_room_to_the_main_area",
        noDetails.details === null && noDetails.toggles["details"] === false && Math.abs(widerMain[0] - pw) <= 3 &&
          noProject.project === null && noProject.toggles["project"] === false && widestMain[0] === 0 && widestMain[2] === 1000,
        { widerMain, widestMain, toggles: noProject.toggles },
      );
      await control.call("engine.call", "view.toggle_project_sidebar", []);
      await control.call("engine.call", "view.toggle_details_sidebar", []);
      await control.call("engine.call", "view.toggle_options_sidebar", []);
      await settle();
      const all = await bench();
      const narrowMain = await mainRect();
      check(
        "workbench.options_sidebar_is_at_the_right",
        all.options !== null && Math.abs((all.options[0] as number) + (all.options[2] as number) - 1000) <= 1 &&
          Math.abs(narrowMain[0] + narrowMain[2] - (all.options[0] as number)) <= 3 && all.toggles["options"] === true,
        { options: all.options, narrowMain },
      );
      await control.call("engine.call", "view.toggle_options_sidebar", []);
      await settle();

      // Dragging a sidebar's edge resizes it, and the engine keeps the width.
      const edge = await rectOf('.rig-sidebar-resizer[data-region="project"]');
      const before = (await bench()).project as Box;
      // A press and release with no movement changes nothing.
      const widthBefore = await pyText("_wf.regions['project']['width']");
      await mouseAt((edge[0] as number) + 2, 300);
      await settle();
      const untouched = (await bench()).project as Box;
      check(
        "workbench.pressing_an_edge_without_dragging_changes_nothing",
        untouched[2] === before[2] && (await pyText("_wf.regions['project']['width']")) === widthBefore,
        { before, untouched, widthBefore },
      );
      await dragFrom((edge[0] as number) + 2, 300, (edge[0] as number) + 62, 300);
      const after = (await bench()).project as Box;
      const kept = Number(await pyText("_wf.regions['project']['width']"));
      check(
        "workbench.dragging_an_edge_resizes_a_sidebar",
        // Wider by about what the pointer moved (the first of the moves is spent
        // taking hold), and the engine's width is the width that is drawn.
        (after[2] as number) - (before[2] as number) >= 30 && (after[2] as number) - (before[2] as number) <= 64 &&
          // The engine's width, in the sidebar's own ems (0.9 of the frame's 14 px), is what is drawn.
          Math.abs(kept * 14 * 0.9 - (after[2] as number)) <= 1.5,
        { before, after, kept },
      );

      // The palette field and the position in the status bar are commands.
      const field = await rectOf(".rig-meta-centre");
      await mouseAt((field[0] as number) + (field[2] as number) / 2, (field[1] as number) + (field[3] as number) / 2);
      await settle();
      const palette = (await ui()).chrome.prompt;
      press("g", ["control"]);
      await settle();
      const position = await rectOf(".rig-status-right .rig-status-button");
      await mouseAt((position[0] as number) + (position[2] as number) / 2, (position[1] as number) + (position[3] as number) / 2);
      await settle();
      const goto = (await ui()).chrome.prompt;
      press("g", ["control"]);
      await settle();
      check("workbench.the_search_field_and_status_items_run_commands", palette === "Search: " && goto === "Go to line: ", { palette, goto });

      // A buffer of code has the tree-sitter icon by its mode (ALG-24): in colour
      // while the buffer is read from a parse tree, greyed while it is not.  A
      // click changes which, if there is a parser to change to.
      interface Pictured { icon: string; on: boolean; button: boolean; title: string; colour: string; opacity: number; rect: Box }
      const treeIcon = async () => {
        const all = (await js<{ workbench: { statusIcons: Pictured[] } }>("window.rigDebug.snapshot()")).workbench.statusIcons;
        return all.find((item) => item.icon === "tree-sitter") ?? null;
      };
      const clickIcon = async (item: Pictured) => {
        await mouseAt((item.rect[0] as number) + (item.rect[2] as number) / 2, (item.rect[1] as number) + (item.rect[3] as number) / 2);
        await settle();
      };
      const inText = await treeIcon();
      await control.eval(
        `_tsprev = _wf.window.buffer\n(_wd / 'parsed.py').write_text('import os\\n')\n` +
          `_tsb = ed.buffers.visit(_wd / 'parsed.py')\n_wf.window.show(_tsb)\ned.update_frames()`,
      );
      await settle();
      const hasTree = async () => (await pyText("_tsb.syntax.tree is not None")) === "True";
      const first = await treeIcon();
      const firstTree = await hasTree();
      await shot("14-tree-sitter-icon");
      const barText = await js<string>("getComputedStyle(document.querySelector('.rig-status-bar')).color");
      const modeBox = await js<Box>(
        `(() => { const r = [...document.querySelectorAll('.rig-status-right .rig-status-item')].find((i) => i.textContent === 'Python').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()`,
      );
      let second: Pictured | null = null;
      let third: Pictured | null = null;
      let secondTree = true;
      let thirdTree = false;
      let asked: string | null = null;
      if (first?.on) {
        await clickIcon(first);
        second = await treeIcon();
        secondTree = await hasTree();
        await shot("14-tree-sitter-icon-off");
        if (second) await clickIcon(second);
        third = await treeIcon();
        thirdTree = await hasTree();
      } else if (first) {
        // No tree here: the parser is missing, or loading it would turn the
        // interpreter's lock back on, which a click asks about first.  The
        // answer here is no, so that the rest of this run is as it was.
        await clickIcon(first);
        asked = (await ui()).chrome.prompt;
        if (asked) {
          type("n");
          press("Return");
          await settle();
        }
        second = await treeIcon();
        secondTree = await hasTree();
      }
      await control.eval(`_wf.window.show(_tsprev)\ned.buffers.kill(_tsb)\ned.update_frames()`);
      await settle();
      check(
        "workbench.the_tree_sitter_icon_says_which_parser_and_changes_it",
        // Not in a buffer of plain text; in one of code, just right of its mode.
        inText === null && first !== null && first.on === firstTree &&
          (first.rect[0] as number) >= (modeBox[0] as number) + (modeBox[2] as number) && (first.rect[0] as number) - ((modeBox[0] as number) + (modeBox[2] as number)) < 40 &&
          (first.rect[2] as number) >= 12 && (first.rect[3] as number) >= 12 &&
          (first.on
            ? // In colour and whole; a click greys it and the table takes over; another brings the tree back.
              first.button && first.colour !== barText && first.opacity === 1 &&
              second !== null && !second.on && !secondTree && second.button && second.opacity < 0.6 && second.colour === barText &&
              third !== null && third.on && thirdTree && third.colour === first.colour
            : // Greyed, and still a button: a click tries, and asks before it would bring the lock back.
              first.button && first.opacity < 0.6 && first.colour === barText &&
              (asked === null || asked.startsWith("Loading tree-sitter turns")) &&
              second !== null && !second.on && !secondTree && second.button),
        { inText, first, firstTree, asked, second, secondTree, third, thirdTree, barText, modeBox },
      );

      // The field searches everything (doc/SEARCH.md).  A setting found there opens the
      // settings view with that setting searched for.
      await mouseAt((field[0] as number) + (field[2] as number) / 2, (field[1] as number) + (field[3] as number) / 2);
      await settle();
      type("=wrap");
      await settle();
      let offered = (await ui()).chrome.popup;
      for (let i = 0; i < 100 && (offered === null || offered[0] !== "wrap"); i++) {
        await frames(3); // the candidates are found by a task of the prompt's own
        offered = (await ui()).chrome.popup;
      }
      press("Return");
      await settle();
      await frames(6);
      const atSetting = await js<{ open: boolean; search: string | null; rows: number }>(
        `(() => { const r = document.querySelector('.rig-settings');
          return { open: !!r && !r.hidden, search: document.querySelector('.rig-settings-search')?.value ?? null, rows: document.querySelectorAll('.rig-settings [data-setting]').length }; })()`,
      );
      await shot("14b-search-opens-a-setting");
      await control.call("engine.call", "settings.close", []);
      await frames(6);
      await settle();
      const closedAgain = await js<boolean>("document.querySelector('.rig-settings').hidden");
      check(
        "search.a_setting_found_in_the_field_opens_the_settings_view_at_it",
        offered !== null && offered[0] === "wrap" && atSetting.open && atSetting.search === "wrap" && closedAgain,
        { offered: offered?.slice(0, 4), atSetting, closedAgain },
      );

      // -- the file tree, in the upper half of the details sidebar (WORKSPACE 5.4) --
      {
        interface TreeRow { path: string; kind: string; depth: number; open: boolean; git: string | null; ignored: boolean; selected: boolean; color: string; rect: number[] }
        interface Tree { active: boolean; requests: number; hint: string | null; rows: TreeRow[] }
        const tree = async () => (await js<{ workbench: { tree: Tree } }>("window.rigDebug.snapshot()")).workbench.tree;
        const paths = async () => (await tree()).rows.map((r) => r.path + (r.kind === "directory" ? "/" : ""));
        const rowAt = async (path: string) => (await tree()).rows.find((r) => r.path === path) as TreeRow;
        const clickRow = async (path: string) => {
          const r = (await rowAt(path)).rect;
          await mouseAt((r[0] ?? 0) + 40, (r[1] ?? 0) + (r[3] ?? 0) / 2);
          await frames(4);
          await settle();
        };
        // A key for the tree: the engine is not told of it, so there is nothing of the engine's to wait for.
        const treeKey = async (keyCode: string) => {
          contents.sendInputEvent({ type: "keyDown", keyCode });
          contents.sendInputEvent({ type: "keyUp", keyCode });
          await frames(4);
        };
        const sentKeys = () => js<number>("window.rigDebug.snapshot().input.keys");
        const atFirst = await paths();
        // Files made behind the editor's back are seen when it is told to look again.
        await control.eval(
          `import subprocess\n(_wd / 'alpha' / 'sub' / 'deep').mkdir(parents=True)\n(_wd / 'alpha' / 'sub' / 'inner.txt').write_text('inner\\n')\n` +
            `(_wd / 'alpha' / 'sub' / 'deep' / 'leaf.txt').write_text('leaf\\n')\n(_wd / 'alpha' / 'zeta.txt').write_text('zeta\\n')\n` +
            `(_wd / 'alpha' / '.gitignore').write_text('*.log\\n')\n(_wd / 'alpha' / 'noise.log').write_text('log\\n')\n` +
            `subprocess.run(['git', 'init', '-q'], cwd=_wd / 'alpha', check=True)`,
        );
        const unseen = await paths();
        await control.call("engine.call", "files.refresh", []);
        await frames(6);
        await settle();
        const listed = await tree();
        const filesPane = (await bench()).files;
        const first = listed.rows[0]?.rect ?? [0, 0, 0, 0];
        await shot("16-file-tree");
        check(
          "files.the_tree_lists_the_project_and_reads_it_again_when_told",
          JSON.stringify(atFirst) === '["alpha.txt"]' && JSON.stringify(unseen) === '["alpha.txt"]' &&
            JSON.stringify(listed.rows.map((r) => r.path)) === '["sub",".gitignore","alpha.txt","noise.log","zeta.txt"]' &&
            listed.rows[0]?.kind === "directory" && listed.hint === null &&
            (first[0] ?? -9) >= filesPane[0] - 1 && (first[1] ?? -9) >= filesPane[1] - 1 && (first[1] ?? 0) < filesPane[1] + filesPane[3],
          { atFirst, unseen, rows: listed.rows.map((r) => r.path), first, filesPane },
        );
        // Each row has an icon for what it is, by its name: between the twist and the name (icons.ts).
        {
          interface IconShown { path: string; shape: string | null; letters: string | null; colour: string | null; box: number[]; twistRight: number; nameLeft: number; hidden: string | null }
          const icons = () => js<IconShown[]>(`[...document.querySelectorAll('.rig-file')].map((row) => {
            const svg = row.querySelector('svg.rig-file-icon'); const r = svg ? svg.getBoundingClientRect() : null;
            return { path: row.dataset.path, shape: svg ? svg.dataset.shape : null, letters: svg ? (svg.dataset.letters || null) : null,
              colour: svg ? getComputedStyle(svg).color : null, box: r ? [r.left, r.top, r.width, r.height] : [],
              twistRight: row.querySelector('.rig-file-twist').getBoundingClientRect().right, nameLeft: row.querySelector('.rig-file-name').getBoundingClientRect().left,
              hidden: svg ? svg.getAttribute('aria-hidden') : null };
          })`);
          const kinds = ["main.py", "app.tsx", "lib.rs", "notes.md", "data.json", "photo.png", "song.mp3", "clip.mp4", "bundle.zip", "run.sh", "table.csv", "conf.toml", "Makefile", "mystery"];
          await control.eval(`for _n in ${JSON.stringify(kinds)}: (_wd / 'alpha' / 'icons' / _n).parent.mkdir(exist_ok=True); (_wd / 'alpha' / 'icons' / _n).write_text('x\\n')`);
          await control.call("engine.call", "files.refresh", []);
          await frames(6);
          await settle();
          const shut = (await icons()).find((i) => i.path === "icons");
          await clickRow("icons");
          const drawn = await icons();
          await shot("16b-file-tree-icons");
          const by = (name: string) => drawn.find((i) => i.path === name || i.path === `icons/${name}`);
          const said = (name: string) => { const i = by(name); return i ? (i.letters ?? i.shape) : null; };
          const expected: Record<string, string> = {
            "main.py": "py", "app.tsx": "tsx", "lib.rs": "rs", "notes.md": "md", "data.json": "{}", "photo.png": "image", "song.mp3": "audio",
            "clip.mp4": "video", "bundle.zip": "archive", "run.sh": "terminal", "table.csv": "table", "conf.toml": "gear", "Makefile": "mk", "mystery": "file",
          };
          const wrong = Object.entries(expected).filter(([name, want]) => said(name) !== want).map(([name]) => [name, said(name)]);
          const placed = drawn.every((i) => i.shape !== null && i.hidden === "true" && (i.box[2] ?? 0) >= 12 && Math.abs((i.box[2] ?? 0) - (i.box[3] ?? 1)) < 1 && (i.box[0] ?? 0) >= i.twistRight - 0.5 && (i.box[0] ?? 0) + (i.box[2] ?? 0) <= i.nameLeft + 0.5);
          check(
            "files.each_row_has_an_icon_for_what_it_is",
            wrong.length === 0 && placed && shut?.shape === "folder" && by("icons")?.shape === "folder-open" && said(".gitignore") === "git" && said("alpha.txt") === "text" &&
              // (The colour is the theme's blue: doc/THEMES.md 5.4.)
              by("main.py")?.colour !== by("lib.rs")?.colour && by("main.py")?.colour === "rgb(86, 156, 214)",
            { wrong, placed, shut: shut?.shape, open: by("icons")?.shape, py: by("main.py"), plain: by("mystery") },
          );
          // Put the tree back as the checks that follow expect it.
          await clickRow("icons");
          await control.eval(`import shutil\nshutil.rmtree(_wd / 'alpha' / 'icons')`);
          await control.call("engine.call", "files.refresh", []);
          await frames(6);
          await settle();
        }
        const ignored = listed.rows.find((r) => r.path === "noise.log");
        const fresh = listed.rows.find((r) => r.path === "zeta.txt");
        check(
          "files.rows_take_the_colour_of_their_git_state",
          fresh?.git === "untracked" && fresh.color === "rgb(115, 201, 145)" && listed.rows[0]?.git === "untracked" && ignored?.ignored === true && ignored.git === null,
          { fresh, ignored, sub: listed.rows[0] },
        );

        // A click opens a folder, and a file in the window; the keyboard stays with the text.
        await clickRow("sub");
        const opened = await paths();
        await clickRow("sub/inner.txt");
        const visited = { buffer: await pyText("_wf.window.buffer.name"), activeIsRoot: (await js<{ activeIsRoot: boolean }>("window.rigDebug.snapshot()")).activeIsRoot, active: (await tree()).active };
        check(
          "files.a_click_opens_a_folder_or_a_file",
          JSON.stringify(opened) === '["sub/","sub/deep/","sub/inner.txt",".gitignore","alpha.txt","noise.log","zeta.txt"]' &&
            (await rowAt("sub/inner.txt")).depth === 1 && visited.buffer === "'inner.txt'" && visited.activeIsRoot && !visited.active,
          { opened, visited },
        );

        // The engine is told which folders are open, to keep them for next time; and a
        // project it has folders kept for is shown with them open.
        const kept = await pyText("sorted(_wa.folders)");
        await control.eval(
          `(_wd / 'gamma' / 'inner').mkdir(parents=True)\n(_wd / 'gamma' / 'inner' / 'leaf.txt').write_text('leaf\\n')\n` +
            `_wg = ed.workspaces.add(_wd / 'gamma')\n_wg.folders = {'inner'}\n_wf.switch(_wg)`,
        );
        await frames(8);
        await settle();
        const seeded = await paths();
        await control.eval("_wf.switch(_wa)\ned.workspaces.remove(_wg)");
        await frames(8);
        await settle();
        check("files.open_folders_are_kept_by_the_engine_and_come_back", kept === "['sub']" && JSON.stringify(seeded) === '["inner/","inner/leaf.txt"]', { kept, seeded });

        // With the keyboard, the arrows move through it and the engine hears none of it.
        const keysBefore = await sentKeys();
        const textBefore = await pyText("_wf.window.buffer.text");
        await control.call("engine.call", "view.focus_files", []);
        await frames(4);
        const entered = await tree();
        await treeKey("Home");
        await treeKey("Right"); // sub is open already: into it
        const into = (await tree()).rows.find((r) => r.selected)?.path;
        await treeKey("Right"); // sub/deep: opened
        await frames(6);
        await treeKey("Down");
        const leaf = (await tree()).rows.find((r) => r.selected)?.path;
        await treeKey("Left"); // to the folder it is in
        await treeKey("Left"); // which closes
        const closed = await paths();
        await treeKey("z"); // the first letters of a name
        const typedTo = (await tree()).rows.find((r) => r.selected)?.path;
        const quiet = (await sentKeys()) === keysBefore && (await pyText("_wf.window.buffer.text")) === textBefore;
        await treeKey("Return");
        await frames(4);
        await settle();
        const left = { buffer: await pyText("_wf.window.buffer.name"), active: (await tree()).active };
        type("q");
        await settle();
        const typedInText = await pyText("_wf.window.buffer.text");
        check(
          "files.the_keyboard_moves_through_the_tree",
          entered.active && into === "sub/deep" && leaf === "sub/deep/leaf.txt" &&
            JSON.stringify(closed) === '["sub/","sub/deep/","sub/inner.txt",".gitignore","alpha.txt","noise.log","zeta.txt"]' &&
            typedTo === "zeta.txt" && quiet && left.buffer === "'zeta.txt'" && !left.active && typedInText.includes("q"),
          { entered: entered.active, into, leaf, closed, typedTo, quiet, left, typedInText },
        );

        // -- the outline in the options sidebar (WORKSPACE 5.6, ALG-38) --
        {
          interface OutlineRow { index: number; name: string; kind: string; letter: string; twist: string; current: boolean; selected: boolean; indent: number; rect: number[]; twistAt: number[] }
          interface OutlineShown { active: boolean; hint: string | null; rows: OutlineRow[] }
          const outlineShown = async () => (await js<{ workbench: { outline: OutlineShown; options: number[] | null } }>("window.rigDebug.snapshot()")).workbench;
          const rowNamed = async (name: string) => (await outlineShown()).outline.rows.find((r) => r.name === name) as OutlineRow;
          const marked = async () => (await outlineShown()).outline.rows.filter((r) => r.current).map((r) => r.name);
          const wasShowing = await pyText("_wf.window.buffer.name");
          await control.eval(
            `from rig import modes as _modes\n` +
              `_ob = ed.buffers.new('outline.py', 'import os\\n\\n\\nclass Shape:\\n    def area(self):\\n        return 0\\n\\n    def draw(self):\\n        pass\\n\\n\\ndef main():\\n    return Shape()\\n')\n` +
              `_ob.options.tree_sitter = 'never'\n_ob.set_mode(_modes.lookup('python'))\n_wf.window.show(_ob)\n_wf.window.selections.set([(0, 0)])`,
          );
          await control.call("engine.call", "view.toggle_options_sidebar", []);
          await settle();
          const listed = await outlineShown();
          const shape = listed.outline.rows[0];
          const area = listed.outline.rows[1];
          check(
            "outline.lists_the_symbols_as_a_tree",
            listed.options !== null && JSON.stringify(listed.outline.rows.map((r) => [r.name, r.letter])) === '[["Shape","C"],["area","m"],["draw","m"],["main","f"]]' &&
              shape?.twist === "▾" && area?.twist === "" && (area?.indent ?? 0) > (shape?.indent ?? 0) && (await marked()).length === 0,
            listed,
          );
          // The row of the symbol that holds the cursor is marked, and moving the cursor moves the mark.
          await control.eval(`_wf.window.selections.set([(_ob.line_start(9),) * 2])`);
          await settle();
          const inDraw = await marked();
          await shot("16d-outline");
          // A click on a row goes to the symbol's name, and the window has the keyboard still.
          const mainRow = await rowNamed("main");
          await mouseAt((mainRow.rect[0] ?? 0) + (mainRow.rect[2] ?? 0) / 2, (mainRow.rect[1] ?? 0) + (mainRow.rect[3] ?? 0) / 2);
          await settle();
          const clicked = { selections: (await ui()).selections, marked: await marked(), focus: await pyText("_wf.focus is _wf.window") };
          check(
            "outline.the_row_of_the_cursor_is_marked_and_a_click_goes_to_a_symbol",
            JSON.stringify(inDraw) === '["draw"]' && JSON.stringify(clicked.selections) === "[[12,4,12,4]]" && JSON.stringify(clicked.marked) === '["main"]' && clicked.focus === "True",
            { inDraw, clicked },
          );
          // The twist of a row folds the rows under it; a symbol under a folded row marks that row.
          let twistAt = (await rowNamed("Shape")).twistAt;
          await mouseAt(twistAt[0] ?? 0, twistAt[1] ?? 0);
          await control.eval(`_wf.window.selections.set([(_ob.line_start(9),) * 2])`);
          await settle();
          const foldedRows = (await outlineShown()).outline.rows.map((r) => [r.name, r.twist]);
          const markedFolded = await marked();
          // Another buffer is outlined, and then this one again: what was folded still is.
          await control.eval(`_wf.window.show(ed.buffers.new('*outline elsewhere*'))`);
          await settle();
          await control.eval(`_wf.window.show(_ob)`);
          await settle();
          const foldedAgain = (await outlineShown()).outline.rows.map((r) => [r.name, r.twist]);
          twistAt = (await rowNamed("Shape")).twistAt;
          await mouseAt(twistAt[0] ?? 0, twistAt[1] ?? 0);
          await frames(4);
          const unfolded = (await outlineShown()).outline.rows.map((r) => r.name);
          check(
            "outline.a_twist_folds_the_rows_under_it",
            JSON.stringify(foldedRows) === '[["Shape","▸"],["main",""]]' && JSON.stringify(markedFolded) === '["Shape"]' && JSON.stringify(unfolded) === '["Shape","area","draw","main"]' &&
              JSON.stringify(foldedAgain) === JSON.stringify(foldedRows),
            { foldedRows, markedFolded, foldedAgain, unfolded },
          );
          // The button in the heading folds the rows at the top, and unfolds them once they all are;
          // a click on the heading folds the outline under it, and the engine keeps that (WORKSPACE 5.6).
          interface FoldRows { label: string; title: string; symbol: string; disabled: boolean; at: number[]; size: number[] }
          interface Heading { twist: string; expanded: string; bodyHidden: boolean; toolsHidden: boolean; at: number[]; size: number[] }
          const heading = async () =>
            (await js<{ workbench: { outline: { foldRows: FoldRows; rows: OutlineRow[] }; outlineHeading: Heading } }>("window.rigDebug.snapshot()")).workbench;
          const atFirst = await heading();
          await mouseAt(atFirst.outline.foldRows.at[0] ?? 0, atFirst.outline.foldRows.at[1] ?? 0);
          await settle();
          const topFolded = await heading();
          await shot("16e-outline-rows-folded");
          await mouseAt(topFolded.outline.foldRows.at[0] ?? 0, topFolded.outline.foldRows.at[1] ?? 0);
          await settle();
          const topUnfolded = await heading();
          await mouseAt(atFirst.outlineHeading.at[0] ?? 0, atFirst.outlineHeading.at[1] ?? 0);
          await settle();
          const outlineFolded = await heading();
          const keptFolded = await pyText("_wf.regions['options']['outline_folded']");
          await shot("16f-outline-folded");
          await mouseAt(atFirst.outlineHeading.at[0] ?? 0, atFirst.outlineHeading.at[1] ?? 0);
          await settle();
          const outlineBack = await heading();
          const names = (shown: { outline: { rows: OutlineRow[] } }) => JSON.stringify(shown.outline.rows.map((r) => r.name));
          check(
            "outline.the_heading_folds_the_outline_and_its_button_folds_the_rows_at_the_top",
            atFirst.outlineHeading.twist === "▾" && atFirst.outlineHeading.expanded === "true" &&
              atFirst.outline.foldRows.symbol === "fold-all" && atFirst.outline.foldRows.title === "Fold every row" && !atFirst.outline.foldRows.disabled &&
              (atFirst.outline.foldRows.size[0] ?? 0) >= 24 && (atFirst.outlineHeading.size[1] ?? 0) >= 24 &&
              names(topFolded) === '["Shape","main"]' && topFolded.outline.foldRows.symbol === "unfold-all" && topFolded.outline.foldRows.title === "Unfold every row" &&
              names(topUnfolded) === '["Shape","area","draw","main"]' &&
              outlineFolded.outlineHeading.twist === "▸" && outlineFolded.outlineHeading.expanded === "false" &&
              outlineFolded.outlineHeading.bodyHidden && outlineFolded.outlineHeading.toolsHidden && keptFolded === "True" &&
              !outlineBack.outlineHeading.bodyHidden && names(outlineBack) === '["Shape","area","draw","main"]',
            { atFirst, topFolded: names(topFolded), topUnfolded: names(topUnfolded), outlineFolded: outlineFolded.outlineHeading, keptFolded, outlineBack: names(outlineBack) },
          );
          // With the keyboard: the arrows move over the rows and return goes to one, and the engine hears no key.
          // The sidebar is hidden first: the command shows it, and the keyboard
          // is the outline's once the symbols have arrived, which is after the command.
          await control.call("engine.call", "view.toggle_options_sidebar", []);
          await settle();
          const keysBefore = await sentKeys();
          await control.call("engine.call", "view.focus_outline", []);
          await settle();
          const entered = await outlineShown();
          await treeKey("Up");
          const moved = (await outlineShown()).outline.rows.find((r) => r.selected)?.name;
          await treeKey("Return");
          await frames(4);
          await settle();
          const went = { selections: (await ui()).selections, active: (await outlineShown()).outline.active, quiet: (await sentKeys()) === keysBefore };
          check(
            "outline.the_keyboard_moves_over_the_rows_and_return_goes_to_one",
            entered.options !== null && entered.outline.active && entered.outline.rows.find((r) => r.selected)?.name === "draw" && moved === "area" &&
              JSON.stringify(went.selections) === "[[5,8,5,8]]" && !went.active && went.quiet,
            { entered: entered.outline.active, moved, went },
          );
          await control.call("engine.call", "view.toggle_options_sidebar", []);
          await control.eval(`_wf.window.show(ed.buffers.get(${wasShowing}))\ned.buffers.kill(_ob)`);
          await settle();
          const hiddenAgain = await outlineShown();
          check("outline.goes_with_the_sidebar", hiddenAgain.options === null && hiddenAgain.outline.rows.length === 0, hiddenAgain);
        }

        // Each project has its own tree, and comes back with the folders it had open.
        await control.call("engine.call", "project.switch", ["beta"]);
        await frames(6);
        await settle();
        const beta = await paths();
        await control.call("engine.call", "project.switch", ["alpha"]);
        await frames(6);
        await settle();
        const alphaAgain = await paths();
        check(
          "files.each_project_has_its_own_tree",
          JSON.stringify(beta) === '["beta.txt"]' && JSON.stringify(alphaAgain) === JSON.stringify(closed),
          { beta, alphaAgain },
        );

        // The default project is a project like the rest: its tree is its directory, with the
        // application's settings in it.  And a folder with nothing in it says so.
        await control.eval(`_wf.switch(ed.workspaces.meta)`);
        await frames(8);
        await settle();
        const ofDefault = await paths();
        await control.eval(`(_wd / 'hollow').mkdir()\n_wh = ed.workspaces.add(_wd / 'hollow')\n_wf.switch(_wh)`);
        await frames(8);
        await settle();
        const hollow = await tree();
        await control.eval(`_wf.switch(_wa)\ned.workspaces.remove(_wh)`);
        await frames(8);
        await settle();
        check(
          "files.the_default_project_has_a_tree_and_an_empty_folder_says_so",
          ofDefault.includes("settings.toml") && hollow.rows.length === 0 && hollow.hint === "This folder is empty.",
          { ofDefault, hollow: hollow.hint },
        );

        // The button for a new file asks for its name, and the tree shows it once made.
        await clickRow("sub/deep");
        const plus = await rectOf(".rig-files-pane .rig-pane-tool");
        await mouseAt((plus[0] as number) + (plus[2] as number) / 2, (plus[1] as number) + (plus[3] as number) / 2);
        await frames(4);
        await settle();
        const asked = (await ui()).chrome.prompt;
        type("made.txt");
        press("Return");
        await frames(6);
        await settle();
        const made = { paths: await paths(), buffer: await pyText("_wf.window.buffer.name"), onDisk: await pyText("(_wd / 'alpha' / 'sub' / 'deep' / 'made.txt').is_file()") };
        check(
          "files.the_new_file_button_asks_and_the_tree_shows_it",
          asked === "New file in sub/deep/: " && made.paths.includes("sub/deep/made.txt") && made.buffer === "'made.txt'" && made.onDisk === "True",
          { asked, made },
        );
        // -- two files compared from the tree's context menu (WORKSPACE 8.2, ALG-40) --
        {
          // The menu is native, so the test answers it in place of the user: the
          // right click, the items offered and what choosing one does are real.
          const offered: string[][] = [];
          const menuAt = async (path: string, choose: string) => {
            shell.answerContextMenu = (items) => {
              offered.push(items.map((item) => item.label));
              return items.some((item) => item.id === choose) ? choose : null;
            };
            const r = (await rowAt(path)).rect;
            const [x, y] = [Math.round((r[0] ?? 0) + 40), Math.round((r[1] ?? 0) + (r[3] ?? 0) / 2)];
            contents.sendInputEvent({ type: "mouseDown", x, y, button: "right", clickCount: 1 });
            contents.sendInputEvent({ type: "mouseUp", x, y, button: "right", clickCount: 1 });
            await frames(6);
            await settle();
            shell.answerContextMenu = null;
          };
          await menuAt("alpha.txt", "compare_select");
          const selected = (await js<{ workbench: { tree: { compare: string | null } } }>("window.rigDebug.snapshot()")).workbench.tree.compare;
          await menuAt("zeta.txt", "compare_with");
          await frames(10);
          await settle();
          const sides = await pyText(`(lambda d: None if d is None else (d.old_buffer.name, d.new_buffer.name, d.old_buffer.read_only, len(d.changes()) > 0))(${fr}.diff)`);
          const shown = (await arrangement()).views.filter((v) => v.inPanel === null && !v.inline);
          const left = shown.find((v) => v.name === "alpha.txt");
          const right = shown.find((v) => v.name === "zeta.txt");
          await shot("16c-compare-from-the-tree");
          check(
            "files.two_files_are_compared_from_the_trees_menu",
            offered.length === 2 && offered[0]?.includes("Select for Compare") === true && offered[0]?.includes("Compare with Selected") === false &&
              offered[1]?.includes("Compare with Selected") === true && selected !== null && selected.endsWith("alpha.txt") &&
              sides === "('alpha.txt', 'zeta.txt', False, True)" && left !== undefined && right !== undefined && (left.rect[0] ?? 0) < (right.rect[0] ?? 0),
            { offered, selected, sides, shown: shown.map((v) => [v.name, v.rect]) },
          );
          await control.call("engine.call", "diff.close", []);
          await frames(6);
          await settle();
        }
        await control.eval("ed.show(ed.buffers.visit(_wd / 'alpha' / 'alpha.txt'), focus=True)");
        await settle();
      }

      // -- the Linear panel, below the git panel when the project names a Linear team (WORKSPACE 5.8) --
      {
        interface LinearRow { id: string; text: string; rect: number[]; cut: boolean; point: boolean; priority: string | null; priorityColor: string | null }
        interface LinearSnap { hint: string | null; action: string | null; refreshEnabled: boolean; active: boolean; point: string | null; folded: string[]; rect: number[]; lines: LinearRow[] }
        interface Panes { files: number[]; git: number[]; linear: number[]; linearPanel: LinearSnap }
        const panes = async () => (await js<{ workbench: Panes }>("window.rigDebug.snapshot()")).workbench;
        const waitFor = async (ok: (p: Panes) => boolean) => {
          for (let i = 0; i < 100 && !ok(await panes()); i++) await frames(3);
          return panes();
        };
        const height = (r: number[]) => r[3] ?? 0;
        const unconnected = await panes();
        // Linear is answered here, not over the network: two states, one ticket urgent and one with a long title.
        await control.eval(
          "import rig.linear as _ln, rig.std.links as _lk\n_ln_opened = []\n_ln_was = (_ln.transport, _lk.opener)\n_lk.opener = _ln_opened.append\n" +
            "_ln_node = lambda i, s, k, p, l, t: {'identifier': i, 'title': t, 'url': 'https://linear.example/' + i, 'priority': p, 'priorityLabel': l, 'state': {'name': s, 'type': k, 'position': 0}, 'assignee': None}\n" +
            "_ln_nodes = [_ln_node('ALG-2', 'In Progress', 'started', 1, 'Urgent', 'Fix the thing'), _ln_node('ALG-1', 'Backlog', 'backlog', 0, 'No priority', 'A title long enough that it cannot fit in the narrow details sidebar at all')]\n" +
            "_ln.transport = lambda body, key: {'data': {'teams': {'nodes': [{'key': 'ALG'}]}, 'issues': {'nodes': _ln_nodes, 'pageInfo': {'hasNextPage': False}}}}\n" +
            "ed.options.linear_api_key = 'smoke-key'\ned.options.linear_team = 'ALG'",
        );
        const shown = await waitFor((p) => p.linearPanel.lines.length === 4);
        await shot("17a-linear-panel");
        const lp = shown.linearPanel;
        const [heading, urgent, , long] = lp.lines as [LinearRow, LinearRow, LinearRow, LinearRow];
        const warning = await js<string>("getComputedStyle(document.documentElement).getPropertyValue('--rig-warning').trim()");
        const urgentColour = await js<string>(`(() => { const s = document.createElement('span'); s.style.color = ${JSON.stringify(warning)}; document.body.append(s); const c = getComputedStyle(s).color; s.remove(); return c; })()`);
        const thirds = [height(shown.files), height(shown.git), height(shown.linear)];
        check(
          "linear.the_panel_is_a_third_pane_below_git",
          height(unconnected.linear) === 0 && (unconnected.linearPanel.lines.length === 0) &&
            Math.max(...thirds) - Math.min(...thirds) < 30 && (shown.linear[1] ?? 0) >= (shown.git[1] ?? 0) + height(shown.git) - 1 &&
            heading.text === "▾In Progress 1" && urgent.text === "ALG-2Fix the thingUrgent" && urgent.priorityColor === urgentColour &&
            long.cut && long.priority === null && height(urgent.rect) >= 24 && (urgent.rect[0] ?? 0) + (urgent.rect[2] ?? 0) <= (shown.linear[0] ?? 0) + (shown.linear[2] ?? 0) + 1 &&
            lp.hint === null && lp.refreshEnabled,
          { thirds, unconnected: unconnected.linear, lines: lp.lines.map((l) => [l.text, l.rect, l.cut, l.priorityColor]), urgentColour, hint: lp.hint },
        );
        // A real click on a ticket opens its page; the keys move, fold and open.
        await mouseAt((urgent.rect[0] ?? 0) + 30, (urgent.rect[1] ?? 0) + height(urgent.rect) / 2);
        const clicked = await pyText("list(_ln_opened)");
        const panelKey = async (keyCode: string) => {
          contents.sendInputEvent({ type: "keyDown", keyCode });
          contents.sendInputEvent({ type: "keyUp", keyCode });
          await frames(4);
        };
        await control.call("engine.call", "view.focus_linear", []);
        await frames(4);
        await panelKey("Home");
        await panelKey("Down");
        await panelKey("Down");
        const onHeading = (await panes()).linearPanel.point;
        await panelKey("Tab");
        const folded = (await panes()).linearPanel;
        await panelKey("Right");
        await panelKey("Down");
        await panelKey("Return");
        await settle();
        const opened = await pyText("list(_ln_opened)");
        await panelKey("Escape");
        const after = (await panes()).linearPanel;
        check(
          "linear.a_click_or_return_opens_the_ticket_and_the_keys_fold",
          clicked === "['https://linear.example/ALG-2']" && onHeading === "state:Backlog" &&
            JSON.stringify(folded.folded) === '["state:Backlog"]' && folded.lines.length === 3 &&
            opened === "['https://linear.example/ALG-2', 'https://linear.example/ALG-1']" && !after.active && after.folded.length === 0,
          { clicked, onHeading, folded: folded.folded, opened, after: after.active },
        );
        // Without a key the panel says how to set one, and its button opens the settings at it.
        await control.eval("ed.options.linear_api_key = ''\nimport os\nos.environ.pop('LINEAR_API_KEY', None)");
        const keyless = (await waitFor((p) => p.linearPanel.hint !== null)).linearPanel;
        check(
          "linear.without_a_key_the_panel_says_what_to_set",
          keyless.hint === "No Linear API key. Set one in your user settings." && keyless.action === "Open settings" && keyless.lines.length === 0,
          { keyless },
        );
        await control.eval("ed.options.linear_team = ''\n_ln.transport, _lk.opener = _ln_was");
        await waitFor((p) => height(p.linear) === 0);
        await settle();
      }

      // -- the git panel, in the lower half of the details sidebar, and the diff (WORKSPACE 5.5, 8) --
      {
        interface RefLook { color: string; weight: number; italic: boolean; boxed: boolean; family: string }
        interface PanelRow { id: string; kind: string; path: string | null; state: string; text: string; twist: string; rect: number[]; cut: boolean; point: boolean; refs: { name: string; kind: string; look: RefLook }[]; hash: RefLook | null; heading: RefLook | null; actions: Record<string, number[]>; body: string[] | null; bodyRect: number[] | null; added: string | null; removed: string | null }
        interface PanelGroup { name: string; rect: number[]; lines: PanelRow[] }
        interface Panel { hint: string | null; active: boolean; point: string | null; folded: string[]; commitEnabled: boolean; commitRect: number[]; clean: boolean; sections: PanelGroup[] }
        const panel = async () => (await js<{ workbench: { gitPanel: Panel } }>("window.rigDebug.snapshot()")).workbench.gitPanel;
        // The files of each section, as "state path".
        const shape = async () =>
          Object.fromEntries((await panel()).sections.map((g) => [g.name, g.lines.filter((r) => r.kind === "file").map((r) => `${r.state || "new"} ${r.path}`)]).filter(([, rows]) => (rows as string[]).length > 0));
        const until = async (want: string, what: () => Promise<unknown>) => {
          // What git says comes back when git has been asked: wait for it.
          for (let i = 0; i < 100 && JSON.stringify(await what()) !== want; i++) await frames(3);
          return JSON.stringify(await what());
        };
        const mid = (r: number[]) => [(r[0] ?? 0) + (r[2] ?? 0) / 2, (r[1] ?? 0) + (r[3] ?? 0) / 2] as [number, number];
        const rowOf = async (group: string, path: string) => (await panel()).sections.find((g) => g.name === group)?.lines.find((r) => r.path === path) as PanelRow;
        const gitEnv = `{**__import__('os').environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.invalid', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.invalid'}`;
        // beta is in no repository; alpha's was made above, with nothing committed.
        await control.call("engine.call", "project.switch", ["beta"]);
        await frames(6);
        await settle();
        const noRepo = await until('"This project is not in a git repository."', async () => (await panel()).hint);
        // With no repository there is nothing to commit to: no lines, no Commit button.
        const noBox = await js<number>("document.querySelector('.rig-git-commit-button').getBoundingClientRect().height + document.querySelector('.rig-git-list').getBoundingClientRect().height");
        await control.call("engine.call", "project.switch", ["alpha"]);
        await control.eval(
          `import os\nfor _gk, _gv in ${gitEnv}.items(): os.environ[_gk] = _gv\n` +
            `_g = lambda *a: subprocess.run(['git', *a], cwd=_wd / 'alpha', check=True, capture_output=True, text=True).stdout\n` +
            `_g('checkout', '-q', '-b', 'main')\n(_wd / 'alpha' / 'story.txt').write_text(''.join(f'line {n}\\n' for n in range(1, 121)))\n` +
            `_g('add', 'story.txt', '.gitignore')\n_g('commit', '-q', '-m', 'first')\n` +
            `_gt = (_wd / 'alpha' / 'story.txt').read_text().split('\\n')\n_gt[4] = 'line five'\n_gt[79:79] = ['an added line', 'and another']\n(_wd / 'alpha' / 'story.txt').write_text('\\n'.join(_gt))\n` +
            `for _gb in ed.workspaces.buffers(_wa): _gb.saved_tick = _gb.tick`,
        );
        await control.call("engine.call", "git.refresh", []);
        const first = await until('{"changes":["modified story.txt"]}', async () => ({ changes: (await shape())["changes"] }));
        const opened = await panel();
        const gitPane = (await bench()).git;
        await shot("17-git-panel");
        check(
          "git.the_panel_lists_what_has_changed",
          noRepo === '"This project is not in a git repository."' && noBox === 0 && first === '{"changes":["modified story.txt"]}' && opened.hint === null &&
            opened.sections[0]?.name === "header" && opened.sections[0].lines[0]?.text === "Head:\u2387 main first" &&
            (opened.sections.find((g) => g.name === "untracked")?.lines.length ?? 0) >= 4 && !opened.sections.some((g) => g.name === "staged") &&
            (opened.sections[0].rect[1] ?? 0) >= gitPane[1] - 1 && !opened.commitEnabled,
          { noRepo, noBox, first, head: opened.sections[0]?.lines[0]?.text, groups: await shape(), gitPane, top: opened.sections[0]?.rect },
        );

        // A buffer's name is styled by its state, and the same way on its tab as under its
        // project in the project sidebar: coloured by what git says, slanted while not saved.
        interface Look { color: string; italic: boolean; family: string; size: string }
        const names = async () => {
          const snap = await js<{ workbench: { projects: { name: string; weight: number; buffers: { name: string; look: Look }[] }[] } }>("window.rigDebug.snapshot()");
          const project = snap.workbench.projects.find((p) => p.name === "alpha");
          const strip = ((await arrangement()).views.find((v) => v.tabs !== null && v.inPanel === null)?.tabs ?? []) as unknown as { title: string; look: Look }[];
          return { weight: project?.weight ?? 0, rows: Object.fromEntries((project?.buffers ?? []).map((b) => [b.name, b.look])), tabs: Object.fromEntries(strip.map((t) => [t.title, t.look])) };
        };
        await control.eval(`ed.options.tabs = True\nfor _gn in ('story.txt', '.gitignore', 'zeta.txt'): ed.show(ed.buffers.visit(_wd / 'alpha' / _gn), focus=True)`);
        await control.call("engine.call", "git.refresh", []);
        let styled = await names();
        for (let i = 0; i < 100 && styled.rows["story.txt"]?.color !== "rgb(204, 167, 0)"; i++) {
          await frames(3);
          styled = await names();
        }
        type("q"); // zeta.txt, which git has never seen, now has changes not saved too
        await settle();
        const edited = await names();
        const same = (a: Look | undefined, b: Look | undefined) => JSON.stringify(a) === JSON.stringify(b) && a !== undefined;
        check(
          "names.a_buffers_name_is_styled_by_its_state_alike_on_its_tab_and_in_the_sidebar",
          styled.weight >= 600 &&
            styled.rows["story.txt"]?.color === "rgb(204, 167, 0)" && styled.rows["zeta.txt"]?.color === "rgb(115, 201, 145)" && styled.rows["zeta.txt"]?.italic === false &&
            styled.rows[".gitignore"]?.color !== styled.rows["story.txt"]?.color && styled.rows[".gitignore"]?.color !== styled.rows["zeta.txt"]?.color &&
            edited.rows["zeta.txt"]?.italic === true && edited.rows["zeta.txt"]?.color === "rgb(115, 201, 145)" &&
            ["story.txt", "zeta.txt"].every((n) => same(edited.rows[n], edited.tabs[n])) &&
            // One git has nothing to say of is in the face of where it is: the sidebar's, or its tab's (THEMES 5.4).
            same({ ...(edited.rows[".gitignore"] as Look), color: "" }, { ...(edited.tabs[".gitignore"] as Look), color: "" }),
          { weight: styled.weight, styled: styled.rows, edited },
        );
        await control.eval(`_zb = ed.buffers.get('zeta.txt')\n_zb.replace(0, 1, '')\n_zb.saved_tick = _zb.tick\ned.options.tabs = False\ned.show(ed.buffers.visit(_wd / 'alpha' / 'alpha.txt'), focus=True)`);
        await settle();

        // The buttons on a row stage and unstage it.  (They show when the pointer is on the row.)
        const hover = async (r: number[]) => {
          contents.sendInputEvent({ type: "mouseMove", x: Math.round(mid(r)[0]), y: Math.round(mid(r)[1]) });
          await frames(3);
        };
        let story = await rowOf("changes", "story.txt");
        await hover(story.rect);
        await mouseAt(...mid(story.actions["stage"] as number[]));
        const staged = await until('["modified story.txt"]', async () => (await shape())["staged"] ?? null);
        const stagedInGit = await pyText("_g('diff', '--cached', '--name-only').split()");
        story = await rowOf("staged", "story.txt");
        await hover(story.rect);
        await mouseAt(...mid(story.actions["unstage"] as number[]));
        const unstaged = await until('["modified story.txt"]', async () => (await shape())["changes"] ?? null);
        check(
          "git.a_rows_buttons_stage_and_unstage",
          staged === '["modified story.txt"]' && stagedInGit === "['story.txt']" && unstaged === '["modified story.txt"]' && (await pyText("_g('diff', '--cached', '--name-only')")) === "''",
          { staged, stagedInGit, unstaged },
        );

        // A click on a row opens its diff: two windows, the changed rows coloured from edge to edge.
        await mouseAt((story.rect[0] ?? 0) + 30, mid((await rowOf("changes", "story.txt")).rect)[1]);
        await frames(8);
        await settle();
        const sides = (await arrangement()).views.filter((v) => v.inPanel === null && !v.inline).sort((a, b) => (a.rect[0] ?? 0) - (b.rect[0] ?? 0));
        const rowColours = await js<Record<string, string[]>>(
          `Object.fromEntries([...document.querySelectorAll('.rig-window .rig-view')].map((v, i) => [i, [...new Set([...v.querySelectorAll('.rig-line')].map((l) => getComputedStyle(l).backgroundColor))]]))`,
        );
        const marks = await pyJson<{ old: number[]; fresh: number[] }>(
          `{'old': sorted(_wf.diff.old_buffer.line_offset(s.start)[0] for s in _wf.diff.old_buffer.layer(_wf.diff.layer) if 'line' in s.props), 'fresh': sorted(_wf.diff.new_buffer.line_offset(s.start)[0] for s in _wf.diff.new_buffer.layer(_wf.diff.layer) if 'line' in s.props)}`,
        );
        // Inside the changed row, the characters that differ are marked more strongly (WORKSPACE 8.4).
        const inside = await pyJson<{ old: string[]; fresh: string[] }>(
          `{'old': [_wf.diff.old_buffer[s.start:s.end] for s in _wf.diff.old_buffer.layer(_wf.diff.layer) if s.props.get('face')], 'fresh': [_wf.diff.new_buffer[s.start:s.end] for s in _wf.diff.new_buffer.layer(_wf.diff.layer) if s.props.get('face')]}`,
        );
        const insideColours = await js<string[]>(
          `[...document.querySelectorAll('.rig-window .rig-view .rig-line span')].filter((s) => s.textContent === 'five').map((s) => getComputedStyle(s).backgroundColor)`,
        );
        await shot("18-diff");
        check(
          "git.a_click_on_a_row_opens_its_diff_side_by_side",
          sides.length === 2 && sides[0]?.name === "*story.txt (staged)*" && sides[1]?.name === "story.txt" && (sides[0]?.rect[0] ?? 9) < (sides[1]?.rect[0] ?? 0) &&
            Math.abs((sides[0]?.rect[1] ?? 0) - (sides[1]?.rect[1] ?? 9)) < 2 && sides[1]?.focused === true &&
            JSON.stringify(marks) === '{"old":[5],"fresh":[5,80,81]}' && JSON.stringify(inside) === '{"old":["5"],"fresh":["five"]}' &&
            insideColours.length === 1 && insideColours[0] !== "rgba(0, 0, 0, 0)" && insideColours[0] !== "rgb(59, 58, 28)" &&
            (rowColours["0"] ?? []).includes("rgb(59, 58, 28)") && (rowColours["1"] ?? []).includes("rgb(59, 58, 28)"),
          { sides: sides.map((v) => [v.name, v.rect, v.focused]), marks, inside, insideColours, rowColours },
        );

        // Going to the next change brings both sides to it; scrolling one brings the other.
        press("c", ["control"]);
        press("g");
        press("n");
        await frames(10);
        await settle();
        const visible = async () =>
          pyJson<{ old: [number, number]; fresh: [number, number]; line: number; match: number }>(
            `{'old': list(_wf.diff.old.viewport[:2]), 'fresh': list(_wf.diff.new.viewport[:2]), 'line': _wf.diff.new.buffer.line_offset(_wf.diff.new.cursor.pos)[0], 'match': _wf.diff.matching_line(1, _wf.diff.new.viewport[0])}`,
          );
        const stepped = await visible();
        const newSide = (await arrangement()).views.find((v) => v.name === "story.txt") as Shown;
        await frames(30); // past the moment in which a side is taken to be following the other
        contents.sendInputEvent({ type: "mouseWheel", x: Math.round((newSide.rect[0] ?? 0) + 100), y: Math.round((newSide.rect[1] ?? 0) + 100), deltaX: 0, deltaY: -900, canScroll: true });
        await frames(30);
        await settle();
        const scrolled = await visible();
        check(
          "git.the_two_sides_of_a_diff_keep_together",
          stepped.line === 80 && stepped.fresh[0] <= 80 && 80 <= stepped.fresh[1] && stepped.old[0] <= 80 && 78 <= stepped.old[1] &&
            scrolled.fresh[0] > stepped.fresh[0] + 5 && scrolled.old[0] > stepped.old[0] + 5 && Math.abs(scrolled.old[0] - scrolled.match) <= 1,
          { stepped, scrolled },
        );
        await control.call("engine.call", "diff.close", []);
        await frames(6);
        await settle();
        const afterClose = (await arrangement()).views.filter((v) => v.inPanel === null && !v.inline).map((v) => v.name);

        // A key for the panel: the engine is not told of it, so there is nothing of the engine's to wait for.
        const panelKey = async (keyCode: string) => {
          contents.sendInputEvent({ type: "keyDown", keyCode });
          contents.sendInputEvent({ type: "keyUp", keyCode });
          await frames(4);
        };
        const sentKeys = () => js<number>("window.rigDebug.snapshot().input.keys");
        const foldedInEngine = () => pyText("sorted(_wa.git_folded)");

        // The keyboard is the panel's when it is given it: n and p move over the lines, s and u
        // stage and unstage the file at point, TAB folds, and the engine hears none of the moving.
        press("c", ["control"]);
        press("g");
        press("g");
        await settle();
        await frames(4);
        const given = await panel();
        const keysBefore = await sentKeys();
        const textBefore = await pyText("_wf.window.buffer.text");
        await panelKey("Home");
        await panelKey("n");
        await panelKey("n");
        await panelKey("p");
        const moved = await panel();
        // To the file that has changed, by its line; then s, and it is among the staged.
        const lines = (await panel()).sections.flatMap((g) => g.lines);
        const target = lines.findIndex((r) => r.id === "changes:story.txt");
        await panelKey("Home");
        for (let i = 0; i < target; i++) await panelKey("Down");
        const onStory = (await panel()).point;
        await panelKey("s");
        const keyStaged = await until('["modified story.txt"]', async () => (await shape())["staged"] ?? null);
        // The point stayed at its place, which is now another line; u on the staged file takes it out again.
        const afterStage = (await panel()).sections.flatMap((g) => g.lines);
        const stagedAt = afterStage.findIndex((r) => r.id === "staged:story.txt");
        await panelKey("Home");
        for (let i = 0; i < stagedAt; i++) await panelKey("n");
        await panelKey("u");
        const keyUnstaged = await until('["modified story.txt"]', async () => (await shape())["changes"] ?? null);
        // A key that means nothing to the panel is still the panel's: it deletes nothing behind it.
        await panelKey("Backspace");
        await panelKey("Delete");
        await panelKey("x");
        const quiet = (await sentKeys()) === keysBefore && (await pyText("_wf.window.buffer.text")) === textBefore;
        // TAB on a line of the untracked files folds them away; the engine keeps that; TAB again unfolds.
        // (The first file's line, past the lines of its directories: TAB on a directory folds it alone.)
        const untrackedAt = (await panel()).sections.flatMap((g) => g.lines).findIndex((r) => r.id.startsWith("untracked:"));
        await panelKey("Home");
        for (let i = 0; i < untrackedAt; i++) await panelKey("n"); // onto its first file
        await panelKey("Tab");
        const folded = await panel();
        const keptFold = await until(`"['untracked']"`, foldedInEngine);
        await panelKey("Tab");
        const unfolded = await panel();
        await until(`"[]"`, foldedInEngine);
        await panelKey("Escape");
        const released = await panel();
        const escapeKept = (await sentKeys()) === keysBefore;
        check(
          "git.the_keys_of_the_panel_move_stage_and_fold",
          JSON.stringify(afterClose) === '["story.txt"]' && given.active && given.point === "changes:story.txt" && given.sections.flatMap((g) => g.lines).filter((r) => r.point).length === 1 &&
            moved.point === "heading:untracked" && onStory === "changes:story.txt" &&
            keyStaged === '["modified story.txt"]' && keyUnstaged === '["modified story.txt"]' && quiet &&
            JSON.stringify(folded.folded) === '["untracked"]' && folded.point === "heading:untracked" &&
            folded.sections.find((g) => g.name === "untracked")?.lines.length === 1 && folded.sections.find((g) => g.name === "untracked")?.lines[0]?.twist === "▸" &&
            keptFold === `"['untracked']"` && unfolded.folded.length === 0 && (unfolded.sections.find((g) => g.name === "untracked")?.lines.length ?? 0) >= 5 &&
            !released.active,
          { afterClose, given: [given.active, given.point], moved: moved.point, onStory, keyStaged, keyUnstaged, quiet, folded: [folded.folded, folded.point], keptFold, unfolded: unfolded.folded, released: released.active, escapeKept },
        );

        // TAB on a file's line unfolds it to its hunks; s on a hunk stages that hunk and no
        // other; TAB on a hunk folds the file again (WORKSPACE 5.5.1, ALG-37).
        {
          press("c", ["control"]);
          press("g");
          press("g");
          await settle();
          await frames(4);
          const hunksOf = async (group: string) => ((await panel()).sections.find((g) => g.name === group)?.lines ?? []).filter((r) => r.kind === "hunk");
          const goTo = async (id: string) => {
            const at = (await panel()).sections.flatMap((g) => g.lines).findIndex((r) => r.id === id);
            await panelKey("Home");
            for (let i = 0; i < at; i++) await panelKey("n");
            return (await panel()).point;
          };
          await goTo("changes:story.txt");
          await panelKey("Tab");
          // A hunk's line says its ranges and then the line git names it by; its id ends in the ranges.
          const rangesOf = async () => (await hunksOf("changes")).map((r) => r.id.split(":").slice(3).join(":"));
          const ranges = await until('["@@ -2,7 +2,7 @@","@@ -77,6 +77,8 @@"]', rangesOf);
          const open = await panel();
          const hunks = await hunksOf("changes");
          const fileRow = await rowOf("changes", "story.txt");
          await shot("18b-hunks");
          // A click on a line of a hunk puts the point on that hunk, and opens nothing.
          const body0 = hunks[0]?.bodyRect ?? [0, 0, 0, 0];
          await mouseAt((body0[0] ?? 0) + (body0[2] ?? 0) / 2, (body0[1] ?? 0) + 8);
          await frames(4);
          const clicked = (await panel()).point;
          // n goes from the file to its first hunk and on to the second: s there stages it alone.
          const onSecond = await goTo("hunk:changes:story.txt:@@ -77,6 +77,8 @@");
          await panelKey("s");
          const left = await until('["@@ -2,7 +2,7 @@"]', rangesOf);
          const bothLists = JSON.stringify([(await shape())["staged"], (await shape())["changes"]]);
          const cached = await pyText("_g('diff', '--cached')");
          const pointAfterStage = (await panel()).point;
          // TAB on the hunk that is left folds its file, and the point is on the file.
          await goTo("hunk:changes:story.txt:@@ -2,7 +2,7 @@");
          await panelKey("Tab");
          const shut = await until("[]", rangesOf);
          const closed = await panel();
          await panelKey("Escape");
          await control.call("engine.call", "git.unstage", ["story.txt"]);
          await until("null", async () => (await shape())["staged"] ?? null);
          check(
            "git.a_file_unfolds_to_its_hunks_and_s_stages_one",
            ranges === '["@@ -2,7 +2,7 @@","@@ -77,6 +77,8 @@"]' && open.point === "changes:story.txt" && fileRow.twist === "▾" &&
              (hunks[0]?.body ?? []).includes("-line 5") && (hunks[0]?.body ?? []).includes("+line five") && (hunks[1]?.body ?? []).includes("+an added line") &&
              clicked === "hunk:changes:story.txt:@@ -2,7 +2,7 @@" &&
              hunks[0]?.text === "@@ -2,7 +2,7 @@ line 1" && hunks[0]?.added !== null && hunks[0]?.added !== hunks[0]?.removed &&
              // Each line of a hunk is one row high: the eight lines of the first hunk, none of them wrapped.
              (hunks[0]?.body ?? []).length === 8 && (hunks[0]?.bodyRect?.[3] ?? 999) < 8 * 1.6 * (hunks[0]?.rect[3] ?? 0) &&
              onSecond === "hunk:changes:story.txt:@@ -77,6 +77,8 @@" && left === '["@@ -2,7 +2,7 @@"]' && bothLists === '[["modified story.txt"],["modified story.txt"]]' &&
              cached.includes("+an added line") && !cached.includes("line five") && pointAfterStage !== null &&
              shut === "[]" && closed.point === "changes:story.txt" && (await rowOf("changes", "story.txt")).twist === "▸",
            { ranges, point: open.point, clicked, twist: fileRow.twist, body: hunks[0]?.body, colours: [hunks[0]?.added, hunks[0]?.removed], bodyRect: hunks[0]?.bodyRect, row: hunks[0]?.rect, onSecond, left, bothLists, pointAfterStage, shut, closed: closed.point },
          );
        }

        // The buffer of a file that git tracks has a mark in its gutter beside each line that
        // differs from the index: here a changed line, and none beside its neighbour.
        {
          await control.eval(`ed.show(ed.buffers.visit(_wd / 'alpha' / 'story.txt'), focus=True)\n_wf.focus.selections.set([(0, 0)])\n_wf.focus.reveal(0, 'top')`);
          const rowsOf = () =>
            js<{ text: string; mark: string; colour: string; cell: number[]; numbers: number[] }[]>(
              `[...document.querySelectorAll('.rig-window .rig-line')].map((l) => { const c = l.querySelector('.rig-gutter-col[data-column="changes"]'); const n = l.querySelector('.rig-gutter-col:not([data-column="changes"])'); const r = c?.getBoundingClientRect(); const q = n?.getBoundingClientRect(); return { text: l.textContent ?? '', mark: c?.textContent ?? '', colour: c ? getComputedStyle(c).color : '', cell: r ? [r.left, r.width] : [], numbers: q ? [q.left, q.width] : [] }; })`,
            );
          let rows = await rowsOf();
          for (let i = 0; i < 100 && !rows.some((r) => r.text.includes("line five") && r.mark.trim() !== ""); i++) {
            await frames(3);
            rows = await rowsOf();
          }
          const changed = rows.find((r) => r.text.includes("line five"));
          const same = rows.find((r) => r.text.includes("line 4"));
          const inEngine = await pyText("sorted((ed.buffers.get('story.txt').line_offset(s.start)[0], s.props['gutter']['face']) for s in ed.buffers.get('story.txt').layer('git'))");
          check(
            "git.the_gutter_marks_the_lines_that_differ_from_the_index",
            changed?.mark.trim() === "┃" && same !== undefined && same.mark.trim() === "" && changed.colour !== "" && changed.colour !== same.colour &&
              // The column of the marks is at the right of the line numbers.
              (changed.cell[0] ?? 0) >= (changed.numbers[0] ?? 9999) + (changed.numbers[1] ?? 0) - 1 &&
              inEngine === "[(5, 'warning'), (80, 'added'), (81, 'added')]",
            { changed, same, inEngine },
          );
          await shot("18c-gutter-marks");
        }

        // git.blame shows the file with a note before each line: the commit, its author and
        // the day.  The note is drawn in the row and is not part of the line's text.
        {
          await control.call("engine.call", "git.blame", ["story.txt"]);
          await frames(8);
          await settle();
          const blamed = await js<{ name: string | null; rows: string[]; noteColour: string; textColour: string }>(
            `(() => { const lines = [...document.querySelectorAll('.rig-window .rig-line')]; const row = lines.find((l) => (l.textContent ?? '').includes('line 2')); const spans = row ? [...row.querySelectorAll('span')].filter((e) => e.children.length === 0 && (e.textContent ?? '').trim() !== '') : []; const note = spans.find((e) => (e.textContent ?? '').includes('│')); const text = spans.find((e) => (e.textContent ?? '').includes('line 2')); return { name: null, rows: lines.slice(0, 3).map((l) => l.textContent ?? ''), noteColour: note ? getComputedStyle(note).color : '', textColour: text ? getComputedStyle(text).color : '' }; })()`,
          );
          const head = (await pyText("_g('log', '-1', '--format=%h', '--abbrev=8', '--', 'story.txt').strip()")).replace(/'/g, "");
          const blameBuffer = await pyText("(_wf.focus.buffer.name, _wf.focus.buffer.text.split('\\n')[1])");
          await shot("18d-blame");
          await control.eval(`ed.buffers.kill(ed.buffers.get('*blame story.txt*'))\ned.show(ed.buffers.visit(_wd / 'alpha' / 'story.txt'), focus=True)`);
          await frames(6);
          await settle();
          check(
            "git.blame_puts_the_commit_before_each_line",
            head.length === 8 && (blamed.rows[0] ?? "").includes(`${head} t`) && (blamed.rows[0] ?? "").includes("│ line 1") &&
              // The second line is of the same commit: its note is blank, and the bar still stands.
              !(blamed.rows[1] ?? "").includes(head) && (blamed.rows[1] ?? "").includes("│ line 2") &&
              blamed.noteColour !== "" && blamed.noteColour !== blamed.textColour &&
              blameBuffer === "('*blame story.txt*', 'line 2')",
            { head, blamed, blameBuffer },
          );
        }

        // c asks for the message in a prompt, whose keys are the engine's though the panel has
        // the keyboard; the Commit button does the same, and is there only with something staged.
        await control.call("engine.call", "git.stage", ["story.txt"]);
        await until('["modified story.txt"]', async () => (await shape())["staged"] ?? null);
        const withStaged = await panel();
        await mouseAt(...mid(withStaged.commitRect));
        await frames(6);
        await settle();
        const askedByButton = (await ui()).chrome.prompt;
        press("g", ["control"]);
        await settle();
        press("c", ["control"]);
        press("g");
        press("g");
        await settle();
        await frames(4);
        await panelKey("c");
        await settle();
        const askedByKey = (await ui()).chrome.prompt;
        type("tell the story");
        await settle();
        press("Return", ["control"]);
        await settle();
        const committed = await until('"tell the story"', async () => (await pyText("_g('log', '-1', '--format=%s').strip()")).slice(1, -1));
        await until("null", async () => (await shape())["staged"] ?? null);
        const done = await panel();
        check(
          "git.c_and_the_commit_button_ask_for_a_message_and_commit",
          withStaged.commitEnabled && askedByButton === "Commit message (C-Return commits): " && askedByKey === "Commit message (C-Return commits): " &&
            committed === '"tell the story"' && !done.commitEnabled && done.active && !done.sections.some((g) => g.name === "staged" || g.name === "changes") &&
            done.sections[0]?.lines[0]?.text === "Head:\u2387 main tell the story",
          { enabled: withStaged.commitEnabled, askedByButton, askedByKey, committed, done: await shape(), head: done.sections[0]?.lines[0]?.text, active: done.active },
        );
        await panelKey("Escape");

        // The recent commits, as Magit lists them: a hash, the refs at the commit, the subject on
        // one line that is cut at the panel's edge.  The current branch has a box, a tag its colour.
        await control.eval(
          `_g('tag', 'v1', 'HEAD~1')\n_g('branch', 'side', 'HEAD~1')\n(_wd / 'alpha' / 'story.txt').write_text((_wd / 'alpha' / 'story.txt').read_text() + 'one more line\\n')\n` +
            `_g('commit', '-q', '-am', 'A subject that goes on for a good deal longer than a sidebar is wide, to be cut off at its edge and not wrapped')\n` +
            `(_wd / 'alpha' / 'story.txt').write_text('put away\\n')\n_g('stash', 'push', '-q', '-m', 'for later')\n` +
            `for _gb in ed.workspaces.buffers(_wa): _gb.saved_tick = _gb.tick`,
        );
        await control.call("engine.call", "git.refresh", []);
        await until("3", async () => (await panel()).sections.find((g) => g.name === "recent")?.lines.filter((r) => r.kind === "commit").length ?? 0);
        const magit = await panel();
        const recent = magit.sections.find((g) => g.name === "recent")?.lines ?? [];
        const stash = magit.sections.find((g) => g.name === "stashes")?.lines ?? [];
        const lineHeight = recent[1]?.rect[3] ?? 0;
        await shot("17b-git-panel-magit");
        const refsOf = (row: PanelRow | undefined) => (row?.refs ?? []).map((r) => `${r.kind}:${r.name}`);
        check(
          "git.the_recent_commits_are_listed_as_magit_lists_them",
          JSON.stringify(magit.sections.map((g) => g.name)) === '["header","untracked","stashes","recent"]' &&
            recent[0]?.text === "Recent commits (3)" && (recent[0].heading?.weight ?? 0) >= 600 && recent[0].twist === "▾" &&
            /^[0-9a-f]{7,} main A subject that goes on/.test(recent[1]?.text ?? "") && recent[1]?.cut === true && lineHeight > 0 && lineHeight < 30 &&
            Math.abs((recent[3]?.rect[3] ?? 0) - lineHeight) < 1 && recent[2]?.text.endsWith(" tell the story") === true && recent[2].refs.length === 0 &&
            JSON.stringify(refsOf(recent[1])) === '["current:main"]' && recent[1]?.refs[0]?.look.boxed === true && recent[1].refs[0].look.color === "rgb(108, 182, 217)" &&
            JSON.stringify(refsOf(recent[3])) === '["local:side","tag:v1"]' && recent[3]?.refs[0]?.look.boxed === false && recent[3].refs[1]?.look.color === "rgb(226, 192, 141)" &&
            recent[1]?.hash?.color === "rgb(215, 186, 125)" && /mono/i.test(recent[1].hash.family) &&
            stash[0]?.text === "Stashes (1)" && stash[1]?.text === "stash@{0} On main: for later",
          { sections: magit.sections.map((g) => g.name), recent: recent.map((r) => [r.text.slice(0, 50), r.cut, r.rect[3], refsOf(r)]), looks: [recent[0]?.heading, recent[1]?.hash, recent[1]?.refs[0]?.look, recent[3]?.refs], stash: stash.map((r) => r.text) },
        );

        // A click on a commit shows it in the main area, as git shows it; RET on a stash does the same.
        // (The row is brought into view first: the panel may be longer than its pane.)
        const commitRow = await js<number[] | null>(
          `(() => { const row = [...document.querySelectorAll('.rig-git-line')].find((l) => l.dataset.id === ${JSON.stringify(recent[2]?.id ?? "")});
            if (!row) return null; row.scrollIntoView({ block: 'nearest' }); const r = row.getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()`,
        );
        await mouseAt((commitRow?.[0] ?? 0) + 60, mid(commitRow ?? [])[1]);
        await frames(8);
        await settle();
        const shownCommit = await pyJson<{ name: string; readOnly: boolean; text: string }>(`{'name': _wf.window.buffer.name, 'readOnly': _wf.window.buffer.read_only, 'text': _wf.window.buffer.text[:4000]}`);
        const afterClick = await panel();
        await panelKey("p");
        await panelKey("p"); // from the second commit, up over the first and the heading
        await panelKey("p"); // to the stash
        const onStash = (await panel()).point;
        await panelKey("Return");
        await frames(8);
        await settle();
        const shownStash = await pyJson<{ name: string; text: string }>(`{'name': _wf.window.buffer.name, 'text': _wf.window.buffer.text[:4000]}`);
        check(
          "git.a_commit_or_a_stash_is_shown_in_the_main_area",
          /^\*commit [0-9a-f]{7,}\*$/.test(shownCommit.name) && shownCommit.readOnly && shownCommit.text.includes("tell the story") && shownCommit.text.includes("+line five") &&
            afterClick.active && afterClick.point === recent[2]?.id && onStash === "stash:stash@{0}" &&
            shownStash.name === "*commit stash@{0}*" && shownStash.text.includes("+put away"),
          { commit: [shownCommit.name, shownCommit.readOnly, shownCommit.text.slice(0, 120)], point: [afterClick.active, afterClick.point, onStash], stash: [shownStash.name, shownStash.text.slice(0, 120)] },
        );
        await panelKey("Escape");
        await control.eval(`for _gb in [b for b in ed.buffers if b.name.startswith('*commit ')]: ed.buffers.kill(_gb)\n_g('stash', 'drop', '-q')`);
        await control.eval("ed.show(ed.buffers.visit(_wd / 'alpha' / 'alpha.txt'), focus=True)");
        await settle();
      }

      // Its colours are the theme's, and its regions are labelled.
      const look = () =>
        js<Record<string, string>>(
          `(() => { const c = (s) => getComputedStyle(document.querySelector(s)).backgroundColor;
            return { meta: c('.rig-meta-bar'), sidebar: c('.rig-project-sidebar'), status: c('.rig-status-bar'), modeline: c('.rig-window .rig-modeline') }; })()`,
        );
      const darkLook = await look();
      // (Earlier checks gave the default face colours of their own, which a theme does not override.)
      await control.eval("ed.faces.own.pop('default', None)\ned.options.theme = 'light'");
      await settle();
      const lightLook = await look();
      await shot("14-workbench-light");
      await control.eval("ed.options.theme = 'dark'");
      await settle();
      const labels = await js<(string | null)[]>(
        `['.rig-meta-bar', '.rig-project-sidebar', '.rig-details-sidebar', '.rig-status-bar', '.rig-project-list'].map((s) => document.querySelector(s).getAttribute('aria-label'))`,
      );
      check(
        "workbench.follows_the_theme_and_is_labelled",
        darkLook["sidebar"] === "rgb(37, 37, 38)" && darkLook["meta"] === "rgb(50, 50, 51)" && darkLook["status"] === "rgb(45, 45, 45)" &&
          lightLook["sidebar"] === "rgb(243, 244, 246)" && lightLook["status"] === "rgb(230, 233, 237)" &&
          darkLook["modeline"] === "rgb(51, 51, 52)" && lightLook["modeline"] === "rgb(223, 227, 232)" &&
          JSON.stringify(labels) === '["Meta bar","Project sidebar","Details sidebar","Status bar","Projects"]',
        { darkLook, lightLook, labels },
      );

      // -- the pane of pull requests, below the git panel (WORKSPACE 5.5.2) --
      // GitHub is a fake gh on the engine's PATH, and the browser a list of what it was asked to open.
      {
        interface PullsSnap { shown: boolean; folded: boolean; active: boolean; count: string; message: string | null; point: number | null; lines: { text: string; current: boolean; draft: boolean; height: number }[]; numberColor: string | null; titleColor: string | null }
        interface Panes { files: number[]; git: number[]; pulls: number[]; pullsPanel: PullsSnap }
        const panes = async () => (await js<{ workbench: Panes }>("window.rigDebug.snapshot()")).workbench;
        const tall = (r: number[]) => r[3] ?? 0;
        const top = (r: number[]) => r[1] ?? 0;
        const boxOf = (selector: string, index = 0) => js<number[]>(`(() => { const r = document.querySelectorAll(${JSON.stringify(selector)})[${index}].getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()`);
        const waitPanes = async (done: (p: Panes) => boolean) => {
          let seen = await panes();
          for (let i = 0; i < 100 && !done(seen); i++) {
            await frames(3);
            seen = await panes();
          }
          return seen;
        };
        await control.call("engine.call", "project.switch", ["alpha"]);
        await control.eval(
          `import json, os, subprocess, tempfile, webbrowser\nfrom pathlib import Path\n` +
            `_pg = lambda *a: subprocess.run(['git', *a], cwd=_wd / 'alpha', check=True, capture_output=True, text=True).stdout\n` +
            `_pb = _pg('branch', '--show-current').strip()\n_pd = Path(tempfile.mkdtemp())\n` +
            `_pl = [{'number': 12, 'title': 'A draft whose title is far too long to fit in the pane of the details sidebar', 'isDraft': True, 'headRefName': 'elsewhere'}, ` +
            `{'number': 11, 'title': 'This branch', 'isDraft': False, 'headRefName': _pb}, {'number': 10, 'title': 'From a fork', 'isDraft': False, 'headRefName': _pb, 'isCrossRepository': True}]\n` +
            `for _pr in _pl: _pr['url'] = f"https://github.com/owner/repo/pull/{_pr['number']}"\n` +
            `(_pd / 'answer.json').write_text(json.dumps(_pl))\n(_pd / 'gh').write_text(f"#!/bin/sh\\ncat '{_pd / 'answer.json'}'\\n")\n(_pd / 'gh').chmod(0o755)\n` +
            `_pp = os.environ['PATH']\nos.environ['PATH'] = f'{_pd}{os.pathsep}{_pp}'\n` +
            `_pw = []\n_pwo = webbrowser.open\nwebbrowser.open = lambda url, *a, **k: (_pw.append(url), True)[1]\n` +
            `_pg('remote', 'add', 'github', 'git@github.com:owner/repo.git')\n_wf.regions['details']['shown'] = True\ned.update_frames()`,
        );
        await control.call("engine.call", "pulls.refresh", []);
        const listed = await waitPanes((p) => p.pullsPanel.count === "(3)");
        await shot("19-pull-requests");
        const lp = listed.pullsPanel;
        check(
          "pulls.the_pane_lists_the_open_pull_requests_below_git",
          lp.shown && top(listed.pulls) > top(listed.git) && top(listed.git) > top(listed.files) &&
            Math.abs(tall(listed.files) - tall(listed.git)) <= 3 && Math.abs(tall(listed.git) - tall(listed.pulls)) <= 3 &&
            JSON.stringify(lp.lines.map((l) => [l.text.slice(0, 9), l.current, l.draft])) === '[["#12draftA",false,true],["#11This b",true,false],["#10From a",false,false]]' &&
            lp.lines.every((l) => l.height >= 24) && lp.numberColor !== null && lp.numberColor !== lp.titleColor && lp.message === null,
          listed,
        );

        // A click on the heading folds the pane to its heading, and its room goes to the others.
        await mouseAt(...centre(await boxOf(".rig-pulls-toggle")));
        const folded = await waitPanes((p) => p.pullsPanel.folded && tall(p.pulls) < 40);
        const keptFolded = await pyText("_wf.workspace.pulls_folded");
        await mouseAt(...centre(await boxOf(".rig-pulls-toggle")));
        const unfolded = await waitPanes((p) => !p.pullsPanel.folded && Math.abs(tall(p.git) - tall(p.pulls)) <= 3);
        check(
          "pulls.folding_the_pane_gives_its_room_to_the_others",
          folded.pullsPanel.folded && tall(folded.pulls) < 40 && tall(folded.git) > tall(listed.git) + 50 && keptFolded === "True" && !unfolded.pullsPanel.folded,
          { folded, keptFolded, unfolded },
        );

        // The line between git and the pull requests is dragged up: the height moves, and the engine keeps it.
        const line = await boxOf(".rig-pane-divider", 1);
        const [lx, ly] = centre(line);
        await dragFrom(lx, ly, lx, ly - 60);
        const dragged = await waitPanes((p) => tall(p.git) < tall(unfolded.git) - 30);
        const shares = await pyJson<number[]>("_wf.workspace.details_split");
        check(
          "pulls.a_drag_of_the_line_between_panes_moves_height",
          Math.abs(tall(unfolded.git) - tall(dragged.git) - 60) <= 6 && Math.abs(tall(dragged.pulls) - tall(unfolded.pulls) - 60) <= 6 &&
            Math.abs(tall(dragged.files) - tall(unfolded.files)) <= 2 && (shares[1] ?? 0) < (shares[2] ?? 0),
          { unfolded, dragged, shares },
        );

        // From the keyboard: the line after the first, and Return opens it; a click opens another.
        await control.call("engine.call", "view.focus_pulls", []);
        await frames(4);
        const active = (await panes()).pullsPanel.active;
        // The pane takes these keys, and the page sends none of them to the
        // engine: they are not counted as pressed, or `settle` would wait for them.
        const paneKey = (keyCode: string) => {
          contents.sendInputEvent({ type: "keyDown", keyCode });
          contents.sendInputEvent({ type: "keyUp", keyCode });
        };
        paneKey("Down");
        paneKey("Return");
        await frames(4);
        await settle();
        for (let i = 0; i < 50 && (await pyJson<string[]>("_pw")).length < 1; i++) await frames(3);
        paneKey("Escape");
        await frames(2);
        await mouseAt(...centre(await boxOf(".rig-pulls-line", 2)));
        for (let i = 0; i < 50 && (await pyJson<string[]>("_pw")).length < 2; i++) await frames(3);
        const browsed = await pyJson<string[]>("_pw");
        check(
          "pulls.a_line_opens_its_page_from_the_keyboard_and_the_mouse",
          active && JSON.stringify(browsed) === '["https://github.com/owner/repo/pull/11","https://github.com/owner/repo/pull/10"]',
          { active, browsed },
        );

        // With no remote on GitHub the pane is not drawn, and the other two share the height again.
        await control.eval(
          `_pg('remote', 'remove', 'github')\nos.environ['PATH'] = _pp\nwebbrowser.open = _pwo\n_wf.workspace.details_split = [1.0, 1.0, 1.0]\ned.update_frames()`,
        );
        await control.call("engine.call", "pulls.refresh", []);
        const gone = await waitPanes((p) => !p.pullsPanel.shown && Math.abs(tall(p.files) - tall(p.git)) <= 3);
        check("pulls.no_remote_on_github_no_pane", !gone.pullsPanel.shown && Math.abs(tall(gone.files) - tall(gone.git)) <= 3 && tall(gone.pulls) === 0, gone);
      }

      // Put everything back as the checks before and after expect it.
      await control.eval(
        `_wf.switch(ed.workspaces.none)\nfor _w in (_wa, _wb):\n    for _b in ed.workspaces.buffers(_w): _b.saved_tick = _b.tick\n    ed.workspaces.remove(_w)\n` +
          `for _r in _wf.regions.values(): _r['shown'] = False\ned.update_frames()`,
      );
      await settle();
      const back = await mainRect();
      check("workbench.hidden_again", back[0] === 0 && back[1] === 0 && back[2] === 1000 && (await bench()).projects.length === 1, back);
    }

    // -- the settings view: browse, search and set, for User or the project (doc/SETTINGS.md) --
    {
      interface Row { name: string; modified: boolean; value: string | boolean | null; error: string | null; notes: string[]; reset: boolean }
      interface Settings { open: boolean; rect: number[]; main: number[]; focus: string; search: string; count: string; tabs: string[]; on: string; groups: string[]; rows: Row[]; notice: string | null; gear: boolean }
      const view = () => js<Settings>(`(() => {
        const root = document.querySelector('.rig-settings');
        const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; };
        const active = document.activeElement;
        const value = (row) => {
          const c = row.querySelector('.rig-setting-box, .rig-setting-number, .rig-setting-select, .rig-setting-doc ~ .rig-setting-text');
          if (c) return c.type === 'checkbox' ? c.checked : c.value;
          const items = row.querySelectorAll('.rig-setting-item-text');
          return row.querySelector('.rig-setting-list') ? JSON.stringify([...items].map((i) => i.textContent)) : null;
        };
        return {
          open: !root.hidden, rect: box(root), main: box(document.querySelector('.rig-main')),
          focus: active === document.getElementById('root') ? 'root' : (active && active.className) || '',
          search: root.querySelector('.rig-settings-search').value, count: root.querySelector('.rig-settings-count').textContent,
          tabs: [...root.querySelectorAll('.rig-settings-tab')].map((t) => t.textContent),
          on: (root.querySelector('.rig-settings-tab.rig-on') || {}).textContent || '',
          groups: [...root.querySelectorAll('.rig-settings-toc-name')].map((g) => g.textContent),
          rows: [...root.querySelectorAll('.rig-setting')].map((row) => ({
            name: row.dataset.name, modified: row.classList.contains('rig-modified'), value: value(row),
            error: (row.querySelector('.rig-setting-error') || {}).textContent || null,
            notes: [...row.querySelectorAll('.rig-setting-note')].map((n) => n.textContent),
            reset: row.querySelector('.rig-setting-reset') !== null,
          })),
          notice: root.querySelector('.rig-settings-notice').hidden ? null : root.querySelector('.rig-settings-notice').textContent,
          gear: document.querySelector('.rig-meta-settings').classList.contains('rig-on'),
        };
      })()`);
      const row = async (name: string) => (await view()).rows.find((r) => r.name === name) as Row;
      // Where a control of a setting is, scrolled to if it is out of sight.
      const at = (name: string, selector: string) =>
        js<[number, number]>(`(() => { const e = document.querySelector('.rig-setting[data-name="${name}"] ${selector}'); e.scrollIntoView({ block: 'center' }); const r = e.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
      const centreOf = (selector: string) =>
        js<[number, number]>(`(() => { const r = document.querySelector(${JSON.stringify(selector)}).getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
      // Keys for a control of the page's own: the engine is not sent them, so `press`, which counts what it is sent, is not used.
      const native = async (text: string) => {
        for (const ch of text) {
          contents.sendInputEvent({ type: "keyDown", keyCode: ch === " " ? "Space" : ch });
          contents.sendInputEvent({ type: "char", keyCode: ch });
          contents.sendInputEvent({ type: "keyUp", keyCode: ch === " " ? "Space" : ch });
        }
        await frames(4);
      };
      const nativeKey = async (keyCode: string) => {
        contents.sendInputEvent({ type: "keyDown", keyCode });
        contents.sendInputEvent({ type: "keyUp", keyCode });
        await frames(4);
        await settle();
      };
      // Put a number in a setting's field as a person does: select what is there, type, press Enter.
      const enter = async (name: string, text: string) => {
        const [x, y] = await at(name, ".rig-setting-number");
        await mouseAt(x, y);
        await js<void>(`document.activeElement.select()`);
        await native(text);
        await nativeKey("Enter");
      };

      await control.eval(
        `import tempfile, pathlib, rig.paths\n_sd = (pathlib.Path(tempfile.mkdtemp()) / 'sproj').resolve()\n_sd.mkdir()\n(_sd / 'note.txt').write_text('a note\\n')\n` +
          `_sf = ed.frames[${frame}]\n_sp = ed.workspaces.add(_sd)\n_sf.switch(_sp)\n_sn = ed.buffers.visit(_sd / 'note.txt')\n_sf.window.show(_sn)\n` +
          `_su = rig.paths.settings_file()\n_sbefore = (_su.read_text() if _su.exists() else None, dict(ed.option_store.values))\n` +
          `_sf.regions['meta']['shown'] = True\ned.update_frames()`,
      );
      await settle();
      const closedAtFirst = await view();
      const keysBefore = (await ui()).input.keys;
      press(",", ["meta"]);
      await settle();
      let s = await view();
      await shot("20-settings");
      check(
        "settings.a_key_opens_it_over_the_main_area_with_the_search_ready",
        !closedAtFirst.open && s.open && s.gear && JSON.stringify(s.rect) === JSON.stringify(s.main) && s.focus === "rig-settings-search" &&
          JSON.stringify(s.tabs) === '["User","Project (sproj)"]' && s.on === "User" &&
          s.groups[0] === "Editor" && s.groups.includes("Appearance") && s.rows.length > 20 && s.count === `${s.rows.length} settings` && s.notice === null,
        { closedAtFirst: closedAtFirst.open, open: s.open, gear: s.gear, rect: s.rect, main: s.main, focus: s.focus, tabs: s.tabs, groups: s.groups, count: s.count },
      );
      const labelled = await js<string[]>(
        `[...document.querySelectorAll('.rig-settings input, .rig-settings select, .rig-settings button')].filter((e) => !(e.getAttribute('aria-label') || e.getAttribute('aria-labelledby') || e.textContent.trim() || (e.closest('label') && e.closest('label').textContent.trim()))).map((e) => e.className)`,
      );
      check("settings.every_control_is_labelled", labelled.length === 0 && (await js<string | null>("document.querySelector('.rig-settings').getAttribute('aria-label')")) === "Settings", labelled);

      // Typing is the search field's: the engine is not sent it.
      await native("tab wid");
      s = await view();
      const textUntouched = (await pyText("_sn.text")) === "'a note\\n'" && (await ui()).input.keys === keysBefore + 1;
      check(
        "settings.search_narrows_and_the_keys_are_the_fields",
        s.search === "tab wid" && JSON.stringify(s.rows.map((r) => r.name)) === '["tab_width"]' && /^1 of \d+ found$/.test(s.count) && textUntouched,
        { search: s.search, rows: s.rows.map((r) => r.name), count: s.count, textUntouched },
      );

      // A number: what is typed is written to the User file and is in force.
      await enter("tab_width", "3");
      const userFile = await pyText("_su.read_text()");
      const inForce = await pyText("(ed.options.tab_width, _sn.options.tab_width)");
      let tab = await row("tab_width");
      check(
        "settings.a_number_is_written_and_in_force",
        userFile.includes("tab_width = 3") && inForce === "(3, 3)" && tab.value === "3" && tab.modified && tab.reset && tab.error === null,
        { userFile, inForce, tab },
      );
      // One the engine will not have is said under it, and what is in force is shown again.
      await enter("tab_width", "0");
      tab = await row("tab_width");
      check(
        "settings.a_refused_value_is_said_and_not_written",
        tab.error !== null && tab.error.includes("at least 1") && tab.value === "3" && (await pyText("_su.read_text()")) === userFile,
        tab,
      );
      await shot("21-settings-refused");

      // Escape in the search field clears it, and the view stays.
      await mouseAt(...(await centreOf(".rig-settings-search")));
      await nativeKey("Escape");
      s = await view();
      check("settings.escape_clears_a_search_first", s.open && s.search === "" && s.rows.length > 20 && s.count === `${s.rows.length} settings`, { open: s.open, search: s.search, count: s.count });

      // A tick box.
      await mouseAt(...(await at("wrap", ".rig-setting-box")));
      const wrapNow = await pyText("ed.options.wrap");
      const wrapRow = await row("wrap");
      check("settings.a_tick_box_is_written", wrapNow === "False" && wrapRow.value === false && wrapRow.modified && (await pyText("_su.read_text()")).includes("wrap = false"), { wrapNow, wrapRow });

      // A drop-down.  (Its handler is what is tried: the list a system draws for one is not the page's to click.)
      const choices = await js<string[]>(`[...document.querySelectorAll('.rig-setting[data-name="line_numbers"] option')].map((o) => o.textContent)`);
      await js<void>(`(() => { const e = document.querySelector('.rig-setting[data-name="line_numbers"] select'); e.value = JSON.stringify('relative'); e.dispatchEvent(new Event('change')); })()`);
      await settle();
      const numbers = await pyText("ed.options.line_numbers");
      check("settings.a_choice_is_a_drop_down", JSON.stringify(choices) === '["off","absolute","relative"]' && numbers === "'relative'" && (await row("line_numbers")).value === '"relative"', { choices, numbers });

      // A list: an item added by typing it, one removed by its button, and the whole reset.
      await mouseAt(...(await at("gutter_columns", ".rig-setting-add .rig-setting-text")));
      await native("marks");
      await nativeKey("Enter");
      const added = await pyText("ed.options.gutter_columns");
      await mouseAt(...(await at("gutter_columns", ".rig-setting-remove")));
      const removed = await pyText("ed.options.gutter_columns");
      await mouseAt(...(await at("gutter_columns", ".rig-setting-reset")));
      const gutter = await row("gutter_columns");
      const resetTo = await pyText("(ed.options.gutter_columns, 'gutter_columns' in _su.read_text())");
      check(
        "settings.a_list_is_added_to_removed_from_and_reset",
        added === "['numbers', 'marks']" && removed === "['marks']" && resetTo === "(['numbers'], False)" && gutter.value === '["numbers"]' && !gutter.modified && !gutter.reset,
        { added, removed, resetTo, gutter },
      );
      const other = await js<string>(`document.querySelector('.rig-setting[data-name="placement"] .rig-setting-edit').textContent`);
      check("settings.what_has_no_control_is_sent_to_the_file", other === "Edit in settings.toml", other);

      // The project's tab: only what a project may set; a value there is that project's, in its own file.
      await mouseAt(...(await centreOf('.rig-settings-tab[data-scope="project"]')));
      s = await view();
      // The tab that was clicked was drawn again: the keyboard is still the view's, and a key is not the text's underneath.
      const keysAtTab = (await ui()).input.keys;
      await native("z");
      const tabKept = s.focus.includes("rig-settings-tab") && (await ui()).input.keys === keysAtTab && (await pyText("_sn.text")) === "'a note\\n'";
      check("settings.a_click_on_a_tab_leaves_the_keyboard_with_the_view", tabKept, { focus: s.focus, text: await pyText("_sn.text") });
      const inherited = await row("tab_width");
      await enter("tab_width", "2");
      const projectFile = await pyText("(_sd / '.rig' / 'settings.toml').read_text()");
      const widths = await pyText("(ed.options.tab_width, _sn.options.tab_width)");
      tab = await row("tab_width");
      await shot("22-settings-project");
      check(
        "settings.a_project_has_a_tab_and_a_file_of_its_own",
        // The fifteen of how text is shown and typed, the names of its builds (ENGINE 11.4)
        // and of what it debugs (DEBUG.md 6), whether it is formatted when it is saved (LSP.md 9.3),
        // the agent that it is worked on with, what is done about its unsaved buffers
        // when an agent is sent a prompt (ACP.md 19), and whether a session gets a worktree
        // of its own and what prepares one (ACP.md 29).
        s.on === "Project (sproj)" && s.rows.length === 24 && s.rows.some((r) => r.name === "linear_team") && s.rows.some((r) => r.name === "agent_worktree") && s.rows.some((r) => r.name === "build_commands") && s.rows.some((r) => r.name === "agent_default") && s.rows.some((r) => r.name === "agent_unsaved") && s.rows.some((r) => r.name === "debug_configurations") && s.rows.some((r) => r.name === "lsp_format_on_save") && s.rows.every((r) => !["theme", "tabs"].includes(r.name)) &&
          inherited.value === "3" && !inherited.modified && projectFile === "'[options]\\ntab_width = 2\\n'" && widths === "(3, 2)" &&
          tab.value === "2" && tab.modified && tab.notes.some((n) => n.includes("Also set for User: 3")),
        { on: s.on, rows: s.rows.map((r) => r.name), inherited, projectFile, widths, tab },
      );

      // The file itself is a click away, and takes the view's place.
      await mouseAt(...(await centreOf(".rig-settings-open-file")));
      const shownFile = await pyText(`(str(${win}.buffer.file) == str(_sd / '.rig' / 'settings.toml'), _sf.settings_open)`);
      s = await view();
      check("settings.the_file_is_a_click_away", shownFile === "(True, False)" && !s.open && s.focus === "root", { shownFile, open: s.open, focus: s.focus });

      // The gear opens it too; in the light theme it is light; Escape closes it and the keyboard is the text's again.
      await mouseAt(...(await centreOf(".rig-meta-settings")));
      const byGear = await view();
      const look = () => js<string[]>(`[getComputedStyle(document.querySelector('.rig-settings')).backgroundColor, getComputedStyle(document.querySelector('.rig-settings')).color]`);
      const dark = await look();
      await control.eval("ed.faces.load_theme('light'); ed.update_frames()");
      await settle();
      const light = await look();
      await shot("23-settings-light");
      await control.eval("ed.faces.load_theme('dark'); ed.update_frames()");
      await settle();
      await nativeKey("Escape");
      s = await view();
      await control.eval(`${win}.show(_sn)\n${win}.cursor.pos = 0`);
      await settle();
      type("x");
      await settle();
      const typed = await pyText("_sn.text");
      check(
        "settings.the_gear_opens_it_escape_closes_it_and_it_follows_the_theme",
        byGear.open && byGear.focus === "rig-settings-search" && !s.open && !s.gear && s.focus === "root" && typed === "'xa note\\n'" &&
          dark[0] === "rgb(30, 30, 30)" && light[0] !== dark[0] && light[1] !== dark[1],
        { byGear: byGear.open, open: s.open, focus: s.focus, typed, dark, light },
      );

      // Put everything back as the checks before and after expect it.
      await control.eval(
        `import rig.meta, shutil\n_sn.saved_tick = _sn.tick\n` +
          `[setattr(_b, 'saved_tick', _b.tick) for _b in ed.workspaces.buffers(_sp)]\n_sf.switch(ed.workspaces.none)\ned.workspaces.remove(_sp)\n` +
          `(_su.write_text(_sbefore[0]) if _sbefore[0] is not None else _su.unlink(missing_ok=True))\nrig.meta.load(ed)\n` +
          `ed.option_store.values.clear(); ed.option_store.values.update(_sbefore[1])\nshutil.rmtree(_sd.parent, ignore_errors=True)\n` +
          `_sf.regions['meta']['shown'] = False\ned.update_frames()`,
      );
      await settle();
      check("settings.put_back", (await pyText("(ed.options.tab_width, ed.options.wrap, ed.options.line_numbers, len(ed.workspaces.all()) if hasattr(ed.workspaces, 'all') else 1)")).startsWith("(8, True, 'absolute'"), await pyText("(ed.options.tab_width, ed.options.wrap, ed.options.line_numbers)"));
    }

    // -- a key menu: a panel of keys that floats over the main area (doc/KEYMENUS.md) --
    {
      interface KeyMenuItem { keys: string; label: string; value: string | null; stay: boolean; rect: number[] }
      interface KeyMenu { open: boolean; rect: number[]; main: number[]; title: string; back: string[]; headings: string[]; items: KeyMenuItem[] }
      const keyMenu = () =>
        js<KeyMenu>(`(() => {
          const root = document.querySelector('.rig-keymenu');
          const box = (el) => { const r = el.getBoundingClientRect(); return [r.left, r.top, r.width, r.height].map(Math.round); };
          const text = (el, cls) => (el.querySelector(cls) || {}).textContent || '';
          return {
            open: !root.hidden, rect: box(root), main: box(root.parentElement),
            title: text(root, '.rig-keymenu-title'), back: [...root.querySelectorAll('.rig-keymenu-back')].map((el) => el.textContent),
            headings: [...root.querySelectorAll('.rig-keymenu-heading')].map((el) => el.textContent),
            items: [...root.querySelectorAll('.rig-keymenu-item')].map((el) => ({
              keys: el.dataset.keys, label: text(el, '.rig-keymenu-label'), value: (el.querySelector('.rig-keymenu-value') || {}).textContent ?? null,
              stay: el.classList.contains('rig-keymenu-stay'), rect: box(el) })),
          };
        })()`);
      await control.eval(`${fr}.focus_view(${fr}.window)\ned.options.wrap = True`);
      await settle();
      const closedAtFirst = await keyMenu();
      const windowsBefore = JSON.stringify((await arrangement()).views);
      press("c", ["control"]);
      press("Space");
      await settle();
      const main = await keyMenu();
      await shot("15a-key-menu");
      check(
        "keymenu.a_key_opens_a_panel_that_floats_over_the_main_area",
        !closedAtFirst.open && main.open && main.title === "Main" && main.back.length === 0 && main.headings.includes("Menus") &&
          main.items.some((i) => i.keys === "t" && i.label === "toggle") &&
          // Where the palette is: in the middle of the main area's width, and 12% of its height from its top.
          // (Each number was rounded on its own, so twice a middle may differ by two.)
          Math.abs(2 * (main.rect[0] as number) + (main.rect[2] as number) - 2 * (main.main[0] as number) - (main.main[2] as number)) <= 2 &&
          Math.abs((main.rect[1] as number) - (main.main[1] as number) - 0.12 * (main.main[3] as number)) <= 1.5 &&
          // It floats: narrower than the main area, and its bottom is above the main area's.
          (main.rect[2] as number) > 40 && (main.rect[2] as number) < (main.main[2] as number) &&
          (main.rect[3] as number) > 40 && (main.rect[1] as number) + (main.rect[3] as number) < (main.main[1] as number) + (main.main[3] as number) &&
          // The windows under it are as they were, and the keyboard is still the text's.
          JSON.stringify((await arrangement()).views) === windowsBefore && (await ui()).activeIsRoot,
        { closedAtFirst: closedAtFirst.open, open: main.open, title: main.title, headings: main.headings, rect: main.rect, main: main.main },
      );

      // A key of the menu opens another, and a click on an item is that item's key.
      type("t");
      await settle();
      const toggle = await keyMenu();
      const wrap = toggle.items.find((i) => i.label === "wrap");
      if (wrap) await mouseAt(...centre(wrap.rect));
      await frames(4);
      await settle();
      const clicked = await keyMenu();
      const wrapNow = await pyText("ed.options.wrap");
      await shot("15b-key-menu-toggle");
      if (wrap) await mouseAt(...centre(wrap.rect));
      await settle();
      const again = await keyMenu();
      check(
        "keymenu.a_key_opens_another_menu_and_a_click_runs_an_item",
        toggle.open && toggle.title === "Toggle" && toggle.back.join() === "Main" && wrap !== undefined && wrap.value === "on" && wrap.stay &&
          // That menu stays open, and shows the option's new value each time.
          clicked.open && clicked.items.find((i) => i.label === "wrap")?.value === "off" && wrapNow === "False" &&
          again.open && again.items.find((i) => i.label === "wrap")?.value === "on" && (await pyText("ed.options.wrap")) === "True" &&
          (await ui()).activeIsRoot,
        { title: toggle.title, back: toggle.back, wrap, clicked: clicked.items.find((i) => i.label === "wrap"), wrapNow },
      );

      type("q");
      await settle();
      const closed = await keyMenu();
      check("keymenu.q_closes_it", !closed.open && (await pyText(`${fr}.key_menu`)) === "None", { open: closed.open });

      // C-; opens the menu from a prompt too, over the palette, and closing it leaves the prompt.
      press("x", ["alt"]);
      await settle();
      type("wr");
      await settle();
      press(";", ["control"]);
      await settle();
      const overPrompt = await keyMenu();
      const onTop = await js<boolean>(`(() => {
        const r = document.querySelector('.rig-keymenu').getBoundingClientRect();
        const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        return !!hit && !!hit.closest('.rig-keymenu');
      })()`);
      await shot("15c-key-menu-over-a-prompt");
      press("g", ["control"]);
      await settle();
      const afterMenu = await ui();
      const menuGone = await keyMenu();
      press("g", ["control"]);
      await settle();
      check(
        "keymenu.opens_from_a_prompt_over_its_palette",
        overPrompt.open && overPrompt.title === "Main" && onTop &&
          !menuGone.open && afterMenu.chrome.prompt !== null && afterMenu.chrome.promptText === "wr" &&
          (await ui()).chrome.prompt === null,
        { open: overPrompt.open, title: overPrompt.title, onTop, prompt: afterMenu.chrome.prompt, text: afterMenu.chrome.promptText },
      );
    }

    // -- the scale of everything (FRONTEND 8.5, ALG-29) --------------------------------------------
    // C-= and C-- zoom the page.  In the page's own units nothing changes
    // size, which is what keeps everything in proportion; the page has fewer
    // or more of those units across it, and each is more or fewer pixels.
    {
      await control.eval(
        `import rig.meta, rig.workbench, rig.settings as _zs\n_zu = _zs.user_file()\n_zbefore = _zu.read_text() if _zu.exists() else None\n` +
          `_zf = ed.frames[${frame}]\n_zshown = {n: r['shown'] for n, r in _zf.regions.items()}\n` +
          `[rig.workbench.set_region(_zf, n, True) for n in ('meta', 'project', 'details', 'status')]\ned.update_frames()`,
      );
      await settle();
      interface Sized { ratio: number; inner: number; font: number; char: number; line: number; sidebar: number; status: number; ownTitleBar: boolean; barHeight: number; barInset: number }
      const sized = () =>
        js<Sized>(`(() => {
          const box = (selector) => document.querySelector(selector)?.getBoundingClientRect() ?? { width: 0, height: 0 };
          const m = window.rigDebug.metrics();
          const bar = document.querySelector('.rig-meta-bar');
          return { ownTitleBar: bar.classList.contains('rig-own-title-bar'), barHeight: bar.getBoundingClientRect().height,
                   barInset: parseFloat(getComputedStyle(bar).paddingLeft), ratio: window.devicePixelRatio, inner: window.innerWidth,
                   font: parseFloat(getComputedStyle(document.querySelector('.rig-frame')).fontSize),
                   char: m.charWidth, line: m.lineHeight, sidebar: box('.rig-sidebar').width, status: box('.rig-status-bar').height };
        })()`);
      // The zoom reaches the page a moment after the key: wait for the page to see it.
      const scaledTo = async (factor: number, from: Sized) => {
        for (let i = 0; i < 100; i++) {
          await settle();
          const now = await sized();
          if (Math.abs(contents.getZoomFactor() - factor) < 0.001 && Math.abs(now.ratio / from.ratio - factor) < 0.01) return now;
        }
        return sized();
      };
      const near = (a: number, b: number, within = 0.03) => Math.abs(a / b - 1) < within;
      // Each part is as large as it was in the page's units, and the page is FACTOR times fewer of them wide.
      const inProportion = (now: Sized, from: Sized, factor: number) =>
        near(now.ratio / from.ratio, factor, 0.01) && near(from.inner / now.inner, factor, 0.01) && now.font === from.font &&
        near(now.char, from.char) && near(now.line, from.line) && now.sidebar > 0 && near(now.sidebar, from.sidebar) &&
        now.status > 0 && near(now.status, from.status);
      const usual = await sized();
      press("=", ["control"]);
      const larger = await scaledTo(1.1, usual);
      const saidLarger = (await ui()).chrome.message;
      await shot("23b-scale-larger");
      check(
        "scale.c_equals_draws_everything_larger_in_proportion",
        Math.abs(contents.getZoomFactor() - 1.1) < 0.001 && inProportion(larger, usual, 1.1) && saidLarger === "Scale: 110%",
        { zoom: contents.getZoomFactor(), usual, larger, saidLarger },
      );
      press("-", ["control"]);
      press("-", ["control"]);
      const smaller = await scaledTo(0.9, usual);
      const saidSmaller = (await ui()).chrome.message;
      const keptSmaller = await pyText("ed.options.interface_scale");
      check(
        "scale.c_minus_draws_everything_smaller_in_proportion",
        Math.abs(contents.getZoomFactor() - 0.9) < 0.001 && inProportion(smaller, usual, 0.9) && saidSmaller === "Scale: 90%" && keptSmaller === "90",
        { zoom: contents.getZoomFactor(), usual, smaller, saidSmaller, keptSmaller },
      );
      // On macOS the window's own buttons are over the meta bar's left end, and they are the same size at every
      // scale.  The room left for them is therefore the same in the window's pixels: as wide, and no less tall.
      const room = (now: Sized, factor: number) => ({ wide: now.barInset * factor, tall: now.barHeight * factor });
      const rooms = { usual: room(usual, 1), larger: room(larger, 1.1), smaller: room(smaller, 0.9) };
      check(
        "scale.the_windows_own_buttons_keep_their_room",
        !usual.ownTitleBar ||
          (near(rooms.larger.wide, rooms.usual.wide, 0.01) && near(rooms.smaller.wide, rooms.usual.wide, 0.01) &&
            rooms.larger.tall >= rooms.usual.tall - 0.6 && rooms.smaller.tall >= rooms.usual.tall - 0.6),
        { ownTitleBar: usual.ownTitleBar, rooms },
      );
      press("0", ["control"]);
      const back = await scaledTo(1, usual);
      check(
        "scale.c_zero_is_the_usual_size_again",
        Math.abs(contents.getZoomFactor() - 1) < 0.001 && back.inner === usual.inner && back.char === usual.char && back.line === usual.line,
        { zoom: contents.getZoomFactor(), usual, back },
      );
      // Put everything back as the checks before and after expect it.
      await control.eval(
        `(_zu.write_text(_zbefore) if _zbefore is not None else _zu.unlink(missing_ok=True))\nrig.meta.load(ed)\n` +
          `[rig.workbench.set_region(_zf, n, shown) for n, shown in _zshown.items() if n in rig.workbench.REGIONS]\ned.update_frames()`,
      );
      await settle();
      check("scale.put_back", (await pyText("ed.options.interface_scale")) === "100" && Math.abs(contents.getZoomFactor() - 1) < 0.001);
    }

    // -- files that are looked at: an image, a drawing, a sound, a film, a PDF (doc/MEDIA.md) --
    {
      const dir = mkdtempSync(path.join(os.tmpdir(), "rig-smoke-media-"));
      const file = (name: string) => path.join(dir, name);
      writeFileSync(file("pic.png"), makePng(40, [20, 160, 220]));
      writeFileSync(file("big.png"), makePng(1600, [200, 60, 60]));
      writeFileSync(file("fake.png"), "this is not a picture\n");
      writeFileSync(file("shape.svg"), '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="80"><rect width="120" height="80" fill="#2a9d8f"/><circle cx="60" cy="40" r="25" fill="#e9c46a"/></svg>\n');
      // A second of a tone: 8000 samples a second, 16 bits, one channel.
      const samples = Buffer.alloc(8000 * 2);
      for (let i = 0; i < 8000; i++) samples.writeInt16LE(Math.round(9000 * Math.sin((2 * Math.PI * 440 * i) / 8000)), i * 2);
      const wav = Buffer.alloc(44);
      wav.write("RIFF", 0, "ascii");
      wav.writeUInt32LE(36 + samples.length, 4);
      wav.write("WAVEfmt ", 8, "ascii");
      wav.writeUInt32LE(16, 16);
      wav.writeUInt16LE(1, 20);
      wav.writeUInt16LE(1, 22);
      wav.writeUInt32LE(8000, 24);
      wav.writeUInt32LE(16000, 28);
      wav.writeUInt16LE(2, 32);
      wav.writeUInt16LE(16, 34);
      wav.write("data", 36, "ascii");
      wav.writeUInt32LE(samples.length, 40);
      writeFileSync(file("tone.wav"), Buffer.concat([wav, samples]));
      // Two seconds of a test card, 48 by 32, VP8: made once with ffmpeg and kept here.
      writeFileSync(file("clip.webm"), Buffer.from("GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAA2vEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHYTbuMU6uEElTDZ1OsggElTbuMU6uEHFO7a1Osgg2Z7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsirXsYMPQkBNgI1MYXZmNjIuMTIuMTAyV0GNTGF2ZjYyLjEyLjEwMkSJiECfQAAAAAAAFlSua8iuAQAAAAAAAD/XgQFzxYj9mvSPNq12hpyBACK1nIN1bmSIgQCGhVZfVlA4g4EBI+ODhAvrwgDgkLCBMLqBIJqBAlWwhFW5gQESVMNn/HNzoGPAgGfImkWjh0VOQ09ERVJEh41MYXZmNjIuMTIuMTAyc3PWY8CLY8WI/Zr0jzatdoZnyKFFo4dFTkNPREVSRIeUTGF2YzYyLjI4LjEwMiBsaWJ2cHhnyKFFo4hEVVJBVElPTkSHkzAwOjAwOjAyLjAwMDAwMDAwMAAfQ7Z1S+3ngQCjQ3qBAACA8BgAnQEqMAAgAABHCIWFiIWEiAICAnW6JNzeA/iT+s3wE09+W/cP9btwkIL0C/Afwc3wH9Af41+HPAB/gP8B/pH9u92n+KfwHrAf0N9DPrAf4D/AfSn/aD4Bv2r/Yz3FP5V8+2BB/MfxL/ZXsDeyXqf+1egB+gv0f8bPyJ1Bn9J/FX8gMw3/ePxV1En8ZvcD/AfxzhK/wz9nH+O+yv2C/HPsEfx7+N/3P8kP63///oB6hX9L/awUOVCL2H+7LqvlxXW5ffJkhNK/lMj2u7+/jJD+//8W+uxzTaceSLPngQZ5Cifg8vZNN4JhnKc1/k1GlFMqPiTOhxxdFuUpq9aSsesPRN5+0Bzd7uIX642KHALRBSB2kRLfEV5+cX1W7ef4zkwme22pNEINehj+WzcFa3sU9QPDpPT/+oSCmOrkS8uYMeWmr6f9ORQpeUKGvbFUZH1VbnkcN/kU+0JQeS+KP3HMr2yYU9Pf//POuHqqLcB/OKGjTv0G+chuKJKSWfYJJ0hA7DfTmhpd+0FkDsN9RfYvsMw7BH8flxEFw2W6Kf84Z5siMo0mlk2OYD5e9Bc2/UYDblG0clQHICDtXz9z6KP/FxMbA+x1UfhbGGAkN+1rxDKk13JVTGyIwMMPDZ7rfG2y067If18tXrdrblJvfu+KMXO1k+pr85CbprRY5YMVgKzrfnF98dR+wQW7rkRxk0Z0Z03lKhCX/t3pq7vqmWPq2md6cHmt6Pc5fjplqqxbgF7izxXRJu7DxC7QMPs5wWeSG4rYnQpnYZSXYBHVsdGuiQIlheutrCB8u7ZVI8iVcu2R62t0KNMgyWm97HyF7ITICyqqivZ3F/BuEENiQv4Jwr4g1hvilrtBZvxc//fDgdQKhIgkHaDulxu5sboQ+EnmfYwcFF5OyVPxlqiz4L94YC3PLpd/E8tfbkFUSV0vtHn0vMeiqVgiGk5alM2gVCwP/yzNTYdM1kt/5l09mTNqS/ioBH26GdcUxqbD8M6DC8uX0g+ahjAvlD4rKKkmRAz7NWeKWhKfjTpTrzBDjFeMBNt27chWkKcepNfMAXd/hNojl7SVA//1PeaJOp/f2rQfCBlFQ/k6YaQbdUfkvznS0uqlErp2aXlWCgIU6QMdgJ6+RGg7zr+0UYrQkUfRP7uLTI65cn9lOcXd5WNuSAoX1q9XAKNA+4EAyADxBAAFEBAAGAyYfA3v/gZ+Jni/+owaXBS1mPfpBlgNYBeoP5wYCxh4lQCx15DD6qGZ2yGv4AizgAACBCTWn5HAE++yBqRWpG6wtu0dEPJCJIP/SGl3SuwKYpZVAB5M73ZyQH//2aFcf0d9ucRRGA6TSLVqQK2mfdWjOnnE2+fK9sHLo5eRq7klFwzg7yRVCR4Xw7KZHr3Auh/9pC4I9mOAzQ/sFNr0q3oLsLsqezpK7ALxsEPgJpvzCJRgFOX5uZW8TC4mmzMAqNDg09D0tp4p2o0efTBEoxMluAAQqRpbAIKtsyroiGhVHQCfUcrq4f2rN8He0IAAo0DwgQGQALEDAAUQEAAYBJzf//af97wb4ifP+QBoLCFb7YzxwTf4sdeQw+qhmdjgFaVML78sPHLuoGvl4fXhe53uXJtky8b6iSoRTRQFQWzU1q4Jel5oCh/+dQsC6xKgfEgN6msDT6gP3gnSK/jCyHeCZU4FPJTmCtaZXq/oVol7YLWUzyW3IiaDJroXVOdGPx1G90Hoa8qAD0KVifR8T3UO2OFqbfAQQfrpPe73sD9ylRsvk57Nb0hb+sHdb50ru6fxrjjqcBonUHnpEztWOQVucxIHIDtlrxSPLns8uZe8xiXiPGBC1fmUimSf+1qIWKfQo0ECgQJYALEEAAEQEAAYBI5vz/xwPiu7tmq1Yqrif9bPuQm5CKTGAjddR9uXWijL7Ha+VVbfnLTlQDTZp0sdZW8nSGFt2joh5IPAg7xUZRNwYsem7BchgUlpex//I6QScKPeheIuTqKoL48qqg4/yqaGpsvff5MKnd4RCFVejQyNr61Iws1Wsr5x8MFHMWykOyOOmNlgC5gIEbv9zefXuiYIO7uuSgtI+7VM8Qhuw/ILmbnm/safCKU1+/4C1N6fvZFrCwLN8EzslDS4Cq7h0vU+G4lp/IAxitRdHn0wRbnPpC0x+erlNqfhUFEUIg3Xla/vbpMATDFPyxEGjv+OcCnFwIAAo0DygQMgAPECAAMQEAAYBD5H7QC9oa4KoX9spFEi5BoADa7DM7HAJPL/guJUdfCKYpZVACAHlBORfl3hWi85xQFx0Dyv0+sWhQw+BEhjyRMvXAf//dvUMTWRnwvxf43jQtf1HR4IsWqnoJKQxkk0EZeNxzLEhM2y8id76Tut/b1vF8O3NyKG8n+tWqQcEMhhvyhdggoAZIIMj79XXqDf+jnT0b8pDvIzlkVDIRlysj81OiF50GTzVhnVzDR6nhZ58nTRrnnD2dk1/X5WOZBfDyl+aARKFR6wEu/DUsojyDwBwAN8DoOjwuPZs4oyt2PDOBdmbACjQOmBA+gAcQIAAhAQABgHbABdb11u0fMBH0jIAMvsdr7GMH/5j6oBr4q/5416su1vHmpR+4BTF4C7KfFFF+D2c4gItWv9ceSjOiMYMngdV1IdSdtwOGwqHy98Afa2Go4D7kCcBHSbFF/9fLcGQ+FSD7zpybdi+HZRrJ4hK/bGbqdwE9GfPtzeAQ5wD+ctiwXYyARyYmrMi8AUx8dwjVjE7nQvXmt88pRW/8qfQaWnjKmd4FV8BIsAR59NalDtLhUOky/Av6yjRRbAhJgr4YQ9GhbOkYoUNWjWtIA+yAYZB6nrMZ+B0fARvsjDAKNAx4EEsACRAgAAEBAAGAQisOfFwjLCMaB4J60teMvsdr7GWe5oFsu/M7McsJl36UN6MOopMySkplXzXzkpM//EKIThoi69rOK//5SBWQ1BOsosHq10JM2xDBykAaci6FvrZiAWZ33VbomM7+NUFGlUTdRocHs2UBTB6HenBw+Nvlf8AgpMAKEYGmfqapTc7NZHNW9p8mzceBsmgTyRiUYminHW1uUaWPKJT/cLIYdqSEIEITRVXKaNO/4VGXWL0n5E5vpIHRQzmACjQPKBBXgAkQIAARAQFGABZXt+aGIJ/YBjfK5NvgDL7HUHtTwYodAsxYYAn/N0A6jj7/iDWvWc4glxXVy6ea2sInobH//crLSBrleV2MJ0DBOc7hT6AhC51lXzgXuq84+iCaBJ9SZllxs2j08nfZ/kVZXQt938RGQQIAjecmOKNDhJdMbh3X5u14AAm4d2tteAQQUpgp+i1qHBBDnGhs/ux6ho4f+iaT3rmyDD8UOnrgKBK/4a9lb4MEvOyyahSq5fp1D4W1tfCAqIb58t1MI2TOgSCoATRVZDN5fUDAHmhs7JnBFUDn7B376Ob/MpRkTXdCv8AKNA64EGQADxAgACEBAAGAKRyD5nSu1DA9d8Tk7Po8OrwMvsdQenFK6oKzKmTJ5gJl36fjt67Vxy8aYstHjVojA6E9JA281R9/AzOzlSyRXpyx/ytSlqSzTNsDgvMPV2FXxGBYVcq/6VZcObzqpg00tvSh+hOUaZQ/skNjvK4AxqSWzKL0dvrNxHCMpnKMuKJbYAdPsRqYGc4E2DdoD/5kblIl9cbz6cJgCOvdc9xeyKxmn2002wWVcW5fi8JiUviXrvIGn5rVUXjulJI+t6At0IFfiyaJ1V0ZJxDwjaMXvJEAU8t5i6d0M4FkAynACjQOaBBwgAkQIAABAQABgAKDAv9AHfJ5AzdruVe6DL7HUHE2meVmC9MlzqcytUnyugPYznB6JV/OqFEB7BfDty71n63/7tsyfgBrkKCnVBOmZgNYZc1JhFwkNR6ctYAwhT+bAeOvHT42NWMH7Fplr6ShZlc7pqGxUUYyyX/M3qz72b28eqL+Ro3/Hu6+9wDfJYK0G7xRBmy4yoR4yj/4igzfSveNvjniPphDmGISuyzREJVAfeYxujEz174efbMx1xVWeEj3xZCW8egp9OAES9o8f8RP/DGgQEi0Lr+hq1jnDM5nAzNjuAABxTu2uRu4+zgQC3iveBAfGCAabwgQM=", "base64"));
      // A page that says one thing, written out by hand with its table of where things are.
      const objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        "<< /Length 53 >>\nstream\nBT /F1 24 Tf 40 100 Td (A page of a PDF) Tj ET\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
      ];
      let pdf = "%PDF-1.4\n";
      const offsets: number[] = [];
      objects.forEach((body, index) => {
        offsets.push(pdf.length);
        pdf += `${index + 1} 0 obj\n${body}\nendobj\n`;
      });
      const xref = pdf.length;
      pdf += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n` + offsets.map((at) => `${String(at).padStart(10, "0")} 00000 n \n`).join("");
      pdf += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
      writeFileSync(file("page.pdf"), pdf, "latin1");

      interface Media {
        present: boolean; kind: string | null; label: string | null; rect: number[]; view: number[]; facts: string; zoom: string | null; zoomLabel: string | null;
        image: { natural: number[]; drawn: number[]; complete: boolean } | null;
        player: { ready: number; duration: number; paused: boolean; time: number; size: number[]; controls: boolean } | null;
        frame: string | null; problem: string | null; tools: string[]; scrollable: boolean; activeIsRoot: boolean;
      }
      const media = () => js<Media>(`(() => {
        const root = document.querySelector('.rig-media');
        const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; };
        const none = { present: false, kind: null, label: null, rect: [], view: [], facts: '', zoom: null, zoomLabel: null, image: null, player: null, frame: null, problem: null, tools: [], scrollable: false, activeIsRoot: document.activeElement === document.getElementById('root') };
        if (!root) return none;
        const img = root.querySelector('img'); const player = root.querySelector('audio, video'); const frame = root.querySelector('iframe');
        const stage = root.querySelector('.rig-media-stage'); const problem = root.querySelector('.rig-media-problem'); const zoom = root.querySelector('.rig-media-zoom');
        return { ...none, present: true, kind: root.dataset.kind, label: root.getAttribute('aria-label'), rect: box(root), view: box(root.parentElement.querySelector('.rig-scroller')),
          facts: root.querySelector('.rig-media-facts').textContent, zoom: root.dataset.zoom || null, zoomLabel: zoom ? zoom.textContent : null,
          image: img ? { natural: [img.naturalWidth, img.naturalHeight], drawn: [Math.round(img.getBoundingClientRect().width), Math.round(img.getBoundingClientRect().height)], complete: img.complete } : null,
          player: player ? { ready: player.readyState, duration: player.duration, paused: player.paused, time: player.currentTime, size: [player.videoWidth || 0, player.videoHeight || 0], controls: player.controls } : null,
          frame: frame ? frame.getAttribute('src') : null, problem: problem ? problem.textContent : null,
          tools: [...root.querySelectorAll('.rig-media-tool')].map((b) => b.textContent),
          scrollable: stage.scrollWidth > stage.clientWidth + 1 || stage.scrollHeight > stage.clientHeight + 1 };
      })()`);
      // Wait until what is shown has been fetched and read, or is known not to be readable.
      const loaded = async () => {
        for (let i = 0; i < 200; i++) {
          const m = await media();
          if (m.problem !== null || (m.image?.complete && (m.image.natural[0] ?? 0) > 0) || (m.player && m.player.ready >= 1) || m.frame !== null) return m;
          await frames(3);
        }
        return media();
      };
      const open = async (name: string) => {
        await control.eval(`${win}.show(ed.buffers.visit(${JSON.stringify(file(name))}))`);
        await settle();
        return loaded();
      };
      await control.eval(`_mprev = ${win}.buffer`);

      // An image: drawn over the view, at its own size when it fits, with what it is said along the bottom.
      let m = await open("pic.png");
      await shot("24-media-image");
      const noteUnder = await pyText(`${win}.buffer.text.splitlines()[:2]`);
      check(
        "media.an_image_is_drawn_in_place_of_the_text",
        m.present && m.kind === "image" && m.label === "Image: pic.png" && JSON.stringify(m.image?.natural) === "[40,40]" && JSON.stringify(m.image?.drawn) === "[40,40]" &&
          m.rect[0] === m.view[0] && m.rect[1] === m.view[1] && m.rect[2] === m.view[2] && (m.rect[3] ?? 0) >= (m.view[3] ?? 1) - 1 &&
          /^pic\.png {2}· {2}40 × 40 {2}· {2}\d+ bytes {2}· {2}Image$/.test(m.facts) && m.zoomLabel === "100%" && !m.scrollable &&
          JSON.stringify(m.tools) === '["−","+","Fit","1:1"]' && noteUnder.startsWith("['pic.png', 'Image (image/png), "),
        { ...m, noteUnder },
      );

      // One larger than the window is fitted to it; keys and buttons give it other sizes.
      m = await open("big.png");
      const fitted = m;
      press("1");
      await settle();
      const actual = await media();
      press("0");
      await settle();
      const fitAgain = await media();
      press("=");
      await settle();
      const larger = await media();
      press("-");
      press("-");
      await settle();
      const smaller = await media();
      const oneToOne = await js<[number, number]>(`(() => { const r = document.querySelector('.rig-media-tool[data-action="zoom_actual"]').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()`);
      await mouseAt(...oneToOne);
      const byButton = await media();
      await shot("25-media-image-actual-size");
      check(
        "media.an_image_is_fitted_and_resized_by_key_and_button",
        fitted.zoom === "fit" && (fitted.image?.drawn[0] ?? 0) < 1000 && (fitted.image?.drawn[0] ?? 0) > 200 && !fitted.scrollable && fitted.image?.drawn[0] === fitted.image?.drawn[1] &&
          actual.zoom === "1" && JSON.stringify(actual.image?.drawn) === "[1600,1600]" && actual.scrollable && actual.zoomLabel === "100%" &&
          fitAgain.zoom === "fit" && fitAgain.image?.drawn[0] === fitted.image?.drawn[0] &&
          (larger.image?.drawn[0] ?? 0) > (fitted.image?.drawn[0] ?? 0) && (smaller.image?.drawn[0] ?? 0) < (fitted.image?.drawn[0] ?? 0) &&
          JSON.stringify(byButton.image?.drawn) === "[1600,1600]" && byButton.activeIsRoot,
        { fitted: fitted.image, actual: actual.image, fitAgain: fitAgain.image, larger: larger.image, smaller: smaller.image, byButton: byButton.image, zooms: [fitted.zoom, actual.zoom, larger.zoom, smaller.zoom], focus: byButton.activeIsRoot },
      );

      // A drawing is an image; asked for as text, it is its text, and the viewer goes.
      m = await open("shape.svg");
      await shot("26-media-svg");
      const drawing = m;
      press("c", ["control"]);
      press("c", ["control"]);
      await settle();
      const asText = await media();
      const svgText = await pyText(`(${win}.buffer.mode.name, ${win}.buffer.text[:4])`);
      check(
        "media.a_drawing_is_an_image_and_its_text_when_asked",
        drawing.kind === "image" && JSON.stringify(drawing.image?.natural) === "[120,80]" && !asText.present && svgText === "('xml', '<svg')",
        { drawing: drawing.image, asText: asText.present, svgText },
      );

      // A sound: the browser's player, played and paused by the space bar.
      m = await open("tone.wav");
      await shot("27-media-audio");
      const sound = m;
      press("Space");
      await settle();
      await frames(10);
      const playing = await media();
      press("Space");
      await settle();
      const paused = await media();
      check(
        "media.a_sound_has_a_player_and_space_plays_and_pauses",
        sound.kind === "audio" && sound.player !== null && sound.player.controls && Math.abs(sound.player.duration - 1) < 0.05 && sound.player.paused &&
          sound.facts.includes("0:01") && sound.facts.endsWith("Audio") && playing.player?.paused === false && paused.player?.paused === true,
        { sound: sound.player, facts: sound.facts, playing: playing.player, paused: paused.player },
      );

      // A film: its size and length are known, and it can be moved about in, which is by asking for parts of the file.
      m = await open("clip.webm");
      const film = m;
      const sought = await js<number>(`new Promise((resolve) => { const v = document.querySelector('.rig-media video'); v.addEventListener('seeked', () => resolve(v.currentTime), { once: true }); v.currentTime = 1.4; setTimeout(() => resolve(-1), 5000); })`);
      await shot("28-media-video");
      check(
        "media.a_film_is_played_from_its_file_and_can_be_moved_about_in",
        film.kind === "video" && JSON.stringify(film.player?.size) === "[48,32]" && Math.abs((film.player?.duration ?? 0) - 2) < 0.25 && film.facts.includes("48 × 32") && Math.abs(sought - 1.4) < 0.25,
        { film: film.player, facts: film.facts, sought },
      );
      // The main process answers for a part of a file, and for nothing the engine did not define.
      const filmId = Number(await pyText(`ed.resources.file(${JSON.stringify(file("clip.webm"))}, 'video', 'video/webm')`));
      const part = await electronNet.fetch(`rig-resource://frame-${frame}/${filmId}`, { headers: { Range: "bytes=4-11" } });
      const partBytes = Buffer.from(await part.arrayBuffer());
      const whole = await electronNet.fetch(`rig-resource://frame-${frame}/${filmId}`);
      const wholeLength = (await whole.arrayBuffer()).byteLength;
      const beyond = await electronNet.fetch(`rig-resource://frame-${frame}/${filmId}`, { headers: { Range: "bytes=999999-" } });
      const undefinedOne = await electronNet.fetch(`rig-resource://frame-${frame}/987654`);
      const onDisk = readFileSync(file("clip.webm"));
      check(
        "media.a_part_of_a_file_is_served_and_only_of_a_defined_one",
        part.status === 206 && part.headers.get("content-range") === `bytes 4-11/${onDisk.length}` && partBytes.equals(onDisk.subarray(4, 12)) &&
          whole.status === 200 && wholeLength === onDisk.length && whole.headers.get("content-type") === "video/webm" && whole.headers.get("x-content-type-options") === "nosniff" &&
          beyond.status === 416 && undefinedOne.status === 404,
        { part: [part.status, part.headers.get("content-range"), partBytes.length], whole: [whole.status, wholeLength, whole.headers.get("content-type")], beyond: beyond.status, undefinedOne: undefinedOne.status },
      );

      // A PDF: the browser's own viewer, in a frame from the resource scheme.
      m = await open("page.pdf");
      await frames(60);
      await shot("29-media-pdf");
      check("media.a_pdf_is_given_to_the_browsers_viewer", m.kind === "pdf" && m.frame !== null && m.frame.startsWith(`rig-resource://frame-${frame}/`) && m.facts.endsWith("PDF"), { frame: m.frame, facts: m.facts });

      // What is not what its name says is said to be unshowable.
      m = await open("fake.png");
      check("media.what_cannot_be_shown_says_so", m.problem !== null && m.problem.startsWith("This file cannot be shown") && m.image === null && m.tools.length === 0, m);

      // A file of text after it: the viewer goes, and the keys are the text's.
      await control.eval(
        `${win}.show(_mprev)\nfor _b in list(ed.buffers):\n    if _b.file is not None and str(_b.file).startswith(${JSON.stringify(dir)}): ed.buffers.kill(_b)\ned.update_frames()`,
      );
      await settle();
      const gone = await media();
      check("media.the_viewer_goes_with_its_buffer", !gone.present && (await js<number>("document.querySelectorAll('.rig-has-media').length")) === 0, gone.present);
    }

    // -- a Markdown file drawn as a document, in the same window (doc/PREVIEW.md) --
    {
      const dir = mkdtempSync(path.join(os.tmpdir(), "rig-smoke-preview-"));
      const file = (name: string) => path.join(dir, name);
      writeFileSync(file("dot.png"), makePng(40, [20, 160, 220]));
      const source = [
        "# Preview *Test*",
        "",
        "Intro with **bold**, `code` and a [link](#the-middle).",
        "",
        'Hostile: <img src=x onerror="window.__pwned=11"> <script>window.__pwned=12</script> [bad](javascript:window.__pwned=13)',
        "",
        "<script>window.__pwned=14</script>",
        "",
        "![local](dot.png) ![remote](https://example.invalid/a.png)",
        "",
        "- [x] done",
        "- [ ] todo",
        "",
        "| a | b |",
        "|---|--:|",
        "| 1 | 2 |",
        "",
        "> quoted",
        "",
        "```py",
        "x = 1",
        "```",
        "",
      ];
      const lineOf: Record<string, number> = {};
      for (let n = 1; n <= 60; n++) {
        if (n === 40) source.push("## The Middle", "");
        lineOf[`p${n}`] = source.length + 1;
        source.push(`Paragraph ${n} of the long part.`, "");
      }
      const text = `${source.join("\n")}\n`;
      writeFileSync(file("notes.md"), text);
      const target = lineOf["p20"] as number;
      const back = lineOf["p30"] as number;
      await control.eval(
        `_pvprev = ${win}.buffer\n_pvb = ed.buffers.visit(${JSON.stringify(file("notes.md"))})\n${win}.show(_pvb)\n` +
          `${win}.selections.primary.select(_pvb.position(${target}, 0), _pvb.position(${target}, 0))\n${win}.reveal(_pvb.position(${target}, 0), 'center')\ned.update_frames()`,
      );
      await settle();
      const vid = Number(await pyText(`${win}.id`));

      interface Shown {
        present: boolean; rect: number[]; view: number[]; tags: string[]; scrollTop: number; pwned: unknown; forbidden: number;
        images: { src: string; natural: number }[]; missing: string[]; links: string[]; htmlText: string | null; tops: Record<string, number>; here: number | null; tasks: string[];
      }
      const shown = (lines: number[] = []) =>
        js<Shown>(`(() => {
        const root = document.querySelector('.rig-preview');
        const box = (e) => { const r = e.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)]; };
        const none = { present: false, rect: [], view: [], tags: [], scrollTop: 0, pwned: window.__pwned ?? null, forbidden: 0, images: [], missing: [], links: [], htmlText: null, tops: {}, here: null, tasks: [] };
        if (!root) return none;
        const tops = {};
        for (const line of ${JSON.stringify(lines)}) { const e = root.querySelector('[data-line="' + line + '"]'); if (e) tops[line] = Math.round(e.getBoundingClientRect().top); }
        const here = root.querySelector('.rig-preview-here');
        return { ...none, present: true, rect: box(root), view: box(root.parentElement.querySelector('.rig-scroller')),
          tags: [...new Set([...root.querySelectorAll('*')].map((e) => e.tagName.toLowerCase()))].sort(),
          scrollTop: Math.round(root.scrollTop),
          forbidden: root.querySelectorAll('script, a, iframe, style, [onerror], [href]').length,
          images: [...root.querySelectorAll('img')].map((i) => ({ src: i.src, natural: i.complete ? i.naturalWidth : -1 })),
          missing: [...root.querySelectorAll('.rig-preview-missing')].map((e) => e.textContent), links: [...root.querySelectorAll('.rig-preview-link')].map((e) => e.dataset.href),
          htmlText: root.querySelector('.rig-preview-html')?.textContent ?? null, tops,
          here: here ? Number(here.dataset.line) : null,
          tasks: [...root.querySelectorAll('.rig-preview-box')].map((e) => e.getAttribute('aria-checked')) };
      })()`);
      // Where a character of the first piece of text of a block is, for aiming the mouse.
      const charAt = (line: number, index: number) =>
        js<{ x: number; y: number } | null>(`(() => {
        const e = document.querySelector('.rig-preview [data-line="${line}"]');
        const node = e && e.firstChild;
        if (!node || node.nodeType !== 3) return null;
        const range = document.createRange(); range.setStart(node, ${index}); range.setEnd(node, ${index} + 1);
        const r = range.getBoundingClientRect();
        return { x: r.left + 1, y: (r.top + r.bottom) / 2 };
      })()`);
      const loaded = async (lines: number[]) => {
        for (let i = 0; i < 100; i++) {
          const d = await shown(lines);
          if (d.present && d.images.every((image) => image.natural >= 0)) return d;
          await frames(3);
        }
        return shown(lines);
      };

      // A double click in the text: the document, over the same window, with that place where it was.
      const before = await shown();
      const at = await pointAt(vid, target, 4);
      await mouseAt(at?.x ?? 0, at?.y ?? 0, 1);
      await mouseAt(at?.x ?? 0, at?.y ?? 0, 2);
      let d = await loaded([target]);
      await shot("30-preview-at-the-place-clicked");
      const targetTop = d.tops[target] ?? -999;
      check(
        "preview.a_double_click_in_the_text_shows_the_document_at_that_place",
        !before.present && d.present && (await pyText(`${win}.preview`)) === "True" &&
          d.rect[0] === d.view[0] && d.rect[1] === d.view[1] && d.rect[2] === d.view[2] && (d.rect[3] ?? 0) >= (d.view[3] ?? 1) - 1 &&
          Math.abs(targetTop - (at?.y ?? 0)) <= 20 && d.here === target && (await pyText(`${win}.buffer.line_offset(${win}.cursor.pos)`)) === `(${target}, 4)`,
        { before: before.present, present: d.present, rect: d.rect, view: d.view, targetTop, clickedAt: at?.y, here: d.here, cursor: await pyText(`${win}.buffer.line_offset(${win}.cursor.pos)`) },
      );

      // What is drawn: elements of the document, and nothing that the file's own markup asked for.
      await js<void>("document.querySelector('.rig-preview').scrollTop = 0");
      await frames(4);
      await settle();
      d = await loaded([]);
      await shot("31-preview-top");
      const wanted = ["blockquote", "code", "em", "h1", "h2", "img", "li", "p", "pre", "strong", "table", "td", "th", "ul"];
      check(
        "preview.the_document_is_drawn_and_the_markup_in_the_file_is_inert",
        wanted.every((tag) => d.tags.includes(tag)) && d.pwned === null && d.forbidden === 0 &&
          d.images.length === 1 && (d.images[0]?.src ?? "").startsWith("rig-resource://") && d.images[0]?.natural === 40 &&
          JSON.stringify(d.missing) === '["remote"]' && JSON.stringify(d.links) === '["#the-middle","javascript:window.__pwned=13"]' && d.htmlText === "<script>window.__pwned=14</script>\n" && JSON.stringify(d.tasks) === '["true","false"]',
        { tags: d.tags, pwned: d.pwned, forbidden: d.forbidden, images: d.images, missing: d.missing, links: d.links, htmlText: d.htmlText, tasks: d.tasks },
      );

      // A link to a heading of the document goes there.
      const link = await js<number[]>(`(() => { const r = document.querySelector('.rig-preview-link[data-href="#the-middle"]').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()`);
      await mouseAt(...centre(link), 1);
      const middle = (lineOf["p40"] as number) - 2;
      d = await shown([middle]);
      // The press is the window's as any other is: the cursor in the text is at the link.
      const atLink = await pyText(`${win}.buffer.line_of(${win}.cursor.pos)`);
      check("preview.a_link_to_a_heading_goes_to_it", d.present && Math.abs((d.tops[middle] ?? -999) - (d.rect[1] ?? 0) - 8) <= 2 && atLink === "3", { top: d.tops[middle], rect: d.rect, scrollTop: d.scrollTop, atLink });

      // Keys: what would type is refused, and a key that moves scrolls the document.
      const scrolledTo = d.scrollTop;
      type("x");
      await settle();
      press("v", ["control"]);
      await frames(4);
      await settle();
      d = await shown();
      const untouched = await pyText(`(${win}.buffer.text == ${JSON.stringify(text)}, ${win}.buffer.modified)`);
      check("preview.typing_changes_nothing_and_a_key_that_moves_scrolls", d.present && untouched === "(True, False)" && d.scrollTop > scrolledTo + 100, { untouched, before: scrolledTo, after: d.scrollTop });

      // A double click in the document: the text, with the cursor at that character, where it was clicked.
      await js<void>(`document.querySelector('.rig-preview [data-line="${back}"]').scrollIntoView({ block: 'center' })`);
      await frames(4);
      await settle();
      // The engine has been told which lines of the text the document shows now.
      const seen = ((await pyText(`${win}.preview_viewport`)).match(/\d+/g) ?? []).map(Number);
      const word = await charAt(back, 10);
      await mouseAt(word?.x ?? 0, word?.y ?? 0, 1);
      const afterOne = await pyText(`(${win}.preview, ${win}.buffer.line_offset(${win}.cursor.pos))`);
      await mouseAt(word?.x ?? 0, word?.y ?? 0, 2);
      d = await shown();
      const cursor = await pyText(`${win}.buffer.line_offset(${win}.cursor.pos)`);
      const drawn = await pointAt(vid, back, 10);
      await shot("32-preview-back-to-the-text");
      check(
        "preview.a_double_click_in_the_document_shows_the_text_with_the_cursor_there",
        seen.length === 2 && (seen[0] ?? 0) > 23 && (seen[0] ?? 0) < back && (seen[1] ?? 0) > back && (seen[1] ?? 0) < back + 40 &&
          afterOne === `(True, (${back}, 10))` && !d.present && (await pyText(`${win}.preview`)) === "False" && cursor === `(${back}, 10)` &&
          drawn !== null && Math.abs(drawn.y - (word?.y ?? -999)) <= 20 && (await js<number>("document.querySelectorAll('.rig-has-preview').length")) === 0,
        { seen, afterOne, present: d.present, cursor, drawnAt: drawn?.y, clickedAt: word?.y },
      );

      // By key, there and back.
      press("c", ["control"]);
      press("c", ["control"]);
      await settle();
      const byKey = (await shown()).present;
      press("c", ["control"]);
      press("c", ["control"]);
      await settle();
      check("preview.the_key_changes_between_the_two", byKey && !(await shown()).present, byKey);

      await control.eval(
        `${win}.show(_pvprev)\nfor _b in list(ed.buffers):\n    if _b.file is not None and str(_b.file).startswith(${JSON.stringify(dir)}): ed.buffers.kill(_b)\ned.update_frames()`,
      );
      await settle();
    }

    // -- a Jupyter notebook: cells, and their outputs drawn below them (doc/NOTEBOOKS.md) --
    {
      const dir = mkdtempSync(path.join(os.tmpdir(), "rig-smoke-notebook-"));
      const hostile = '<img src=x onerror="window.__pwned=21"><script>window.__pwned=22</script>';
      const cell = (source: string, id: string, outputs: unknown[], count: number | null) => ({
        cell_type: "code", execution_count: count, id, metadata: {}, outputs, source,
      });
      const notebook = {
        cells: [
          { cell_type: "markdown", id: "m1", metadata: {}, source: "# A *notebook*\n\nWith words." },
          cell("print('one')\nprint('two')", "c1", [{ name: "stdout", output_type: "stream", text: "one\ntwo\n" }], 1),
          cell("show()", "c2", [
            { data: { "image/png": makePng(8, [200, 40, 120]).toString("base64"), "text/plain": "<Figure>" }, metadata: {}, output_type: "display_data" },
            { data: { "text/html": hostile, "text/plain": hostile }, execution_count: 2, metadata: {}, output_type: "execute_result" },
          ], 2),
          cell("1 / 0", "c3", [{ ename: "ZeroDivisionError", evalue: "division by zero", output_type: "error",
            traceback: ["\u001b[31mZeroDivisionError\u001b[0m: division by zero"] }], 3),
          cell("after = True", "c4", [], null),
        ],
        metadata: { language_info: { name: "python" } },
        nbformat: 4,
        nbformat_minor: 5,
      };
      const nbFile = path.join(dir, "smoke.ipynb");
      writeFileSync(nbFile, `${JSON.stringify(notebook, null, 1)}\n`);
      await control.eval(
        `_nbprev = ${win}.buffer\n_nb = ed.buffers.visit(${JSON.stringify(nbFile)})\n${win}.show(_nb)\n` +
          `${win}.selections.primary.select(0, 0)\n${win}.reveal(0, 'top')\ned.update_frames()`,
      );
      await settle();
      await frames(6);
      await shot("notebook");

      interface Drawn {
        mode: string; lines: number; rows: string[]; images: { src: string; natural: number; alt: string }[];
        forbidden: number; pwned: unknown; coloured: number; order: boolean; under: boolean;
      }
      const drawn = () =>
        js<Drawn>(`(() => {
        const lines = [...document.querySelectorAll('.rig-line.rig-has-below')];
        const blocks = lines.map((l) => l.querySelector(':scope > .rig-below'));
        // Each block is under the text of its line, starts where the text starts, and ends above the next line.
        let order = true, under = true;
        for (const line of lines) {
          const content = line.querySelector(':scope > .rig-content').getBoundingClientRect();
          const below = line.querySelector(':scope > .rig-below');
          const box = below.getBoundingClientRect();
          const next = line.nextElementSibling ? line.nextElementSibling.getBoundingClientRect() : null;
          if (box.top < content.bottom - 1 || (next && next.top < box.bottom - 1) || box.height < 4) order = false;
          const first = below.firstElementChild.getBoundingClientRect();
          if (Math.abs(first.left - content.left) > 1.5) under = false;
        }
        return {
          mode: document.querySelector('.rig-status-bar') ? document.querySelector('.rig-status-bar').textContent : '',
          lines: lines.length,
          rows: blocks.flatMap((b) => [...b.querySelectorAll('.rig-below-row')].map((r) => r.textContent)),
          images: blocks.flatMap((b) => [...b.querySelectorAll('img')].map((i) => ({ src: i.src, natural: i.complete ? i.naturalWidth : -1, alt: i.alt }))),
          forbidden: blocks.reduce((n, b) => n + b.querySelectorAll('script, iframe, a, style, [onerror], [href]').length, 0),
          pwned: window.__pwned ?? null,
          coloured: blocks.reduce((n, b) => n + b.querySelectorAll('.rig-below-row span[class^="f"]').length, 0),
          order, under,
        };
      })()`);
      const shownNb = await drawn();
      check(
        "notebook.outputs_are_drawn_below_their_cells",
        (await pyText(`${win}.buffer.mode.name`)) === "'notebook'" && shownNb.lines === 3 &&
          JSON.stringify(shownNb.rows) === JSON.stringify(["one", "two", hostile, "ZeroDivisionError: division by zero"]) &&
          shownNb.order && shownNb.under && shownNb.coloured >= 1,
        shownNb,
      );
      check(
        "notebook.an_image_output_is_drawn_and_hostile_output_is_text",
        shownNb.images.length === 1 && shownNb.images[0]?.natural === 8 && (shownNb.images[0]?.src ?? "").startsWith("blob:") &&
          shownNb.images[0]?.alt === "image/png 8×8" && shownNb.forbidden === 0 && shownNb.pwned === null,
        shownNb,
      );

      // The cursor steps over the rows of an output, down and up, with real keys.
      const cursorAt = () => pyJson<[number, number]>(`list(${win}.buffer.line_offset(${win}.cursor.pos))`);
      const lineOfText = (text: string) => pyJson<number>(`${win}.buffer.text.split('\\n').index(${JSON.stringify(text)}) + 1`);
      const last = await lineOfText("print('two')");
      await control.eval(`_p = ${win}.buffer.position(${last}, 3)\n${win}.selections.primary.select(_p, _p)\ned.update_frames()`);
      await settle();
      press("n", ["control"]);
      await settle();
      const down = await cursorAt();
      press("p", ["control"]);
      await settle();
      const up = await cursorAt();
      check("notebook.the_cursor_steps_over_an_output", down[0] === last + 1 && up[0] === last && up[1] === 3, { last, down, up });

      // A press on an output puts the cursor at the end of the line that it is below.
      const rowPoint = await js<{ x: number; y: number } | null>(`(() => {
        const row = [...document.querySelectorAll('.rig-below-row')].find((r) => r.textContent === 'two');
        if (!row) return null;
        const box = row.getBoundingClientRect();
        return { x: box.left + 6, y: (box.top + box.bottom) / 2 };
      })()`);
      if (rowPoint) await mouseAt(rowPoint.x, rowPoint.y);
      const pressed = await cursorAt();
      check("notebook.a_press_on_an_output_is_the_end_of_its_line", rowPoint !== null && pressed[0] === last && pressed[1] === "print('two')".length, { rowPoint, pressed });

      // A cell is run with a real key.  The kernel is a stand-in that needs
      // no Jupyter: a program that answers as the helper of a kernel does
      // (doc/NOTEBOOKS.md section 8), with a line of text and a picture.
      {
        const helper = path.join(dir, "helper.py");
        writeFileSync(
          helper,
          [
            "import json, sys",
            "def send(**event):",
            "    sys.stdout.write(json.dumps(event) + '\\n')",
            "    sys.stdout.flush()",
            "send(ev='status', state='starting')",
            "send(ev='ready', info={'name': 'python'}, pid=None)",
            "send(ev='status', state='idle')",
            "for line in sys.stdin:",
            "    request = json.loads(line)",
            "    if request['op'] == 'execute':",
            "        send(ev='status', state='busy')",
            "        send(ev='output', id=request['id'], type='stream', content={'name': 'stdout', 'text': 'ran: ' + request['code'] + '\\n'})",
            `        send(ev='output', id=request['id'], type='display_data', content={'data': {'image/png': '${makePng(6, [40, 120, 200]).toString("base64")}'}, 'metadata': {}})`,
            "        send(ev='done', id=request['id'], status='ok', count=5)",
            "        send(ev='status', state='idle')",
            "    elif request['op'] == 'shutdown':",
            "        break",
            "",
          ].join("\n"),
        );
        const specDir = path.join(dir, "kernels", "smoke");
        mkdirSync(specDir, { recursive: true });
        writeFileSync(path.join(specDir, "kernel.json"), JSON.stringify({ argv: ["python"], display_name: "Smoke kernel", language: "python" }));
        await control.eval(
          `from rig.notebook import kernel as _nk, kernelspec as _nks, notebook as _nn\n` +
            `_nkhelper = _nk.HELPER\n_nk.HELPER = __import__('pathlib').Path(${JSON.stringify(helper)})\n` +
            `ed.options.notebook_python = __import__('sys').executable\n` +
            `_nbk = _nn.of(_nb)\n_nbk.runner = _nk.Runner(_nbk)\n_nbk.runner.start(_nks.load(__import__('pathlib').Path(${JSON.stringify(specDir)})))`,
        );
        const target = await lineOfText("after = True");
        await control.eval(`_p = ${win}.buffer.position(${target}, 0)\n${win}.selections.primary.select(_p, _p)\n${win}.reveal(_p, 'center')\ned.update_frames()`);
        await settle();
        press("Return", ["control"]);
        await settle();
        let ran = await drawn();
        for (let i = 0; i < 200 && !ran.rows.includes("ran: after = True"); i++) {
          await frames(3);
          ran = await drawn();
        }
        await frames(6);
        ran = await drawn();
        const marker = await js<string>(
          `(() => { const l = document.querySelector('.rig-line[data-line="${target - 1}"]'); return l ? l.textContent : ''; })()`,
        );
        await shot("notebook-run");
        check(
          "notebook.a_cell_is_run_and_its_outputs_appear",
          ran.rows.includes("ran: after = True") && ran.images.length === 2 && ran.images.every((i) => i.natural > 0) &&
            ran.lines === 4 && marker.includes("[5]") && ran.mode.includes("Smoke kernel: idle"),
          { rows: ran.rows, images: ran.images, lines: ran.lines, marker, status: ran.mode },
        );
        await control.eval(`_nk.HELPER = _nkhelper\ned.options.notebook_python = ''`);
      }

      // A jump to a line whose output is taller than the window, from far
      // enough away that the line has no element: its text is brought into
      // view, not the end of its output.
      const tall = {
        ...notebook,
        cells: [
          { cell_type: "markdown", id: "t1", metadata: {}, source: Array.from({ length: 600 }, (_, n) => `words ${n + 1}`).join("\n") },
          cell("big()", "t2", [{ name: "stdout", output_type: "stream", text: Array.from({ length: 60 }, (_, n) => `row ${n + 1}\n`).join("") }], 1),
          cell("end = True", "t3", [], null),
        ],
      };
      const tallFile = path.join(dir, "tall.ipynb");
      writeFileSync(tallFile, `${JSON.stringify(tall, null, 1)}\n`);
      await control.eval(`_nt = ed.buffers.visit(${JSON.stringify(tallFile)})\n${win}.show(_nt)\ned.update_frames()`);
      await settle();
      const bigLine = await lineOfText("big()");
      const goTo = async (line: number, align: string) => {
        await control.eval(`_p = ${win}.buffer.position(${line}, 0)\n${win}.selections.primary.select(_p, _p)\n${win}.reveal(_p, '${align}')\ned.update_frames()`);
        await settle();
        await frames(4);
      };
      await goTo(bigLine, "center"); // laid out once, so its heights are known
      // Far enough that the line has no element, and near enough that the
      // page still holds the line with the height that was measured.
      await goTo(bigLine - 80, "top");
      const heldNow = (await view()).held;
      const gone =
        (await js<number | null>(`window.rigDebug.lineY(${bigLine})`)) === null &&
        heldNow !== null && heldNow[0] <= bigLine && bigLine <= heldNow[1];
      await goTo(bigLine, "nearest");
      const jumped = await js<{ y: number | null; page: number; row: number; below: number }>(`(() => {
        const m = window.rigDebug.metrics();
        const el = document.querySelector('.rig-line[data-line="${bigLine}"] > .rig-below');
        return { y: window.rigDebug.lineY(${bigLine}), page: m.rows * m.lineHeight, row: m.lineHeight, below: el ? el.getBoundingClientRect().height : 0 };
      })()`);
      check(
        "notebook.a_jump_to_a_line_with_a_tall_output_shows_its_text",
        gone && jumped.y !== null && jumped.y >= -1 && jumped.y + jumped.row <= jumped.page + jumped.row && jumped.below > jumped.page,
        { gone, jumped },
      );

      await control.eval(
        `${win}.show(_nbprev)\nfor _b in list(ed.buffers):\n    if _b.file is not None and str(_b.file).startswith(${JSON.stringify(dir)}): ed.buffers.kill(_b)\ned.update_frames()`,
      );
      await settle();
    }

    // -- editor tabs: a strip above each window (WORKSPACE 7) --
    {
      const mid = (r: number[]) => [(r[0] ?? 0) + (r[2] ?? 0) / 2, (r[1] ?? 0) + (r[3] ?? 0) / 2] as [number, number];
      const windows = async () => (await arrangement()).views.filter((v) => v.inPanel === null && !v.inline && v.tabs !== null);
      const drawn = async (index = 0) => ((await windows())[index]?.tabs ?? []).map((t) => (t.active ? `[${t.title}]` : t.title) + (t.modified ? "*" : ""));
      const tabAt = async (title: string, index = 0) => ((await windows())[index]?.tabs ?? []).find((t) => t.title === title) as TabShown;
      const noStrips = (await windows()).length === 0 && (await js<number>("document.querySelectorAll('.rig-window-tabs:not([hidden])').length")) === 0;
      await control.eval(
        // A project of its own: a window's tabs are its project's open buffers.
        `import tempfile, pathlib\n_td = (pathlib.Path(tempfile.mkdtemp()) / 'tabbed').resolve()\n_td.mkdir()\n_tf = ed.frames[${frame}]\n` +
          `_tp = ed.workspaces.add(_td)\n_tf.switch(_tp)\n_tw = _tf.window\n` +
          `for _n in ('one.txt', 'two.txt', 'three.txt'):\n    (_td / _n).write_text('in ' + _n + '\\n')\n    _tw.show(ed.buffers.visit(_td / _n))\n` +
          `ed.options.tabs = True\ned.update_frames()`,
      );
      await settle();
      const first = (await windows())[0] as Shown;
      const strip = await js<number[]>(`(() => { const r = document.querySelector('.rig-window-tabs').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()`);
      const stripRole = await js<string | null>("document.querySelector('.rig-window-tabs').getAttribute('role')");
      // The buffers shown in it, which with one window are those listed under the project in the project sidebar.
      const listedUnder = async () =>
        ((await js<{ workbench: { projects: { name: string; buffers: { name: string; active: boolean }[] }[] } }>("window.rigDebug.snapshot()")).workbench.projects.find((p) => p.name === "tabbed")?.buffers ?? []).map((b) =>
          b.active ? `[${b.name}]` : b.name,
        );
      const inSidebar = await listedUnder();
      await shot("15-tabs");
      check(
        "tabs.a_strip_above_the_window_names_its_buffers",
        noStrips && JSON.stringify(await drawn()) === '["one.txt","two.txt","[three.txt]"]' && JSON.stringify(inSidebar) === JSON.stringify(await drawn()) && stripRole === "tablist" &&
          (strip[3] ?? 0) > 10 && Math.abs((strip[1] ?? 0) + (strip[3] ?? 0) - (first.rect[1] ?? 0)) < 1.5 && first.text.trim() === "in three.txt",
        { noStrips, drawn: await drawn(), inSidebar, strip, view: first.rect, text: first.text },
      );

      // A click shows the tab; typing marks it; the mark goes when the text is saved.
      await mouseAt(...mid((await tabAt("one.txt")).rect));
      const clicked = { drawn: await drawn(), buffer: await pyText("_tw.buffer.name"), text: ((await windows())[0] as Shown).text };
      type("x");
      await settle();
      const marked = await drawn();
      await control.eval("_tw.buffer.save()");
      await settle();
      check(
        "tabs.a_click_shows_a_tab_and_unsaved_text_marks_it",
        JSON.stringify(clicked.drawn) === '["[one.txt]","two.txt","three.txt"]' && clicked.buffer === "'one.txt'" && clicked.text.trim() === "in one.txt" &&
          JSON.stringify(marked) === '["[one.txt]*","two.txt","three.txt"]' && JSON.stringify(await drawn()) === '["[one.txt]","two.txt","three.txt"]',
        { clicked, marked, saved: await drawn() },
      );

      // With two windows, only the focused one's active tab has the accent's line; the other's
      // has the border's, and its text is not dimmed (doc/CONSISTENCY.md stage 5).
      press("x", ["control"]);
      press("2");
      await settle();
      const marks = await js<{ accent: string; border: string; windows: { focused: boolean; line: string; textOpacity: string }[] }>(
        `(() => { const colour = (v) => { const p = document.createElement('span'); p.style.color = 'var(' + v + ')'; document.body.append(p); const c = getComputedStyle(p).color; p.remove(); return c; };
          const windows = [...document.querySelectorAll('.rig-window')].filter((w) => { const s = w.querySelector('.rig-window-tabs'); return s && !s.hidden; })
            .map((w) => ({ focused: w.querySelector('.rig-view.rig-focused') !== null, line: getComputedStyle(w.querySelector('.rig-window-tabs .rig-tab-active')).borderTopColor,
              textOpacity: getComputedStyle(w.querySelector('.rig-lines') ?? w).opacity }));
          return { accent: colour('--rig-accent'), border: colour('--rig-border'), windows }; })()`,
      );
      // Back to the one window that the checks below use.
      await control.eval("_tf.focus_view(_tw)");
      press("x", ["control"]);
      press("1");
      await settle();
      const focusedWindow = marks.windows.filter((w) => w.focused);
      const otherWindow = marks.windows.filter((w) => !w.focused);
      check(
        "consistency.only_the_focused_windows_tab_has_the_accent",
        marks.windows.length === 2 && focusedWindow.length === 1 && otherWindow.length === 1 &&
          focusedWindow[0]?.line === marks.accent && otherWindow[0]?.line === marks.border && marks.accent !== marks.border &&
          marks.windows.every((w) => w.textOpacity === "1"),
        marks,
      );

      // Pulled along the strip, a tab takes the place it is let go at.
      const from = mid((await tabAt("one.txt")).rect);
      const last = (await tabAt("three.txt")).rect;
      await dragFrom(from[0], from[1], (last[0] ?? 0) + (last[2] ?? 0) - 3, from[1]);
      const pulled = { drawn: await drawn(), engine: await pyText("[b.name for b in _tw.tabs]"), sidebar: await listedUnder() };
      check(
        "tabs.dragging_a_tab_moves_it",
        JSON.stringify(pulled.drawn) === '["two.txt","three.txt","[one.txt]"]' && pulled.engine === "['two.txt', 'three.txt', 'one.txt']" &&
          JSON.stringify(pulled.sidebar) === '["[one.txt]","two.txt","three.txt"]', // the order is the window's: the sidebar keeps its own
        pulled,
      );

      // A right click on a tab shows its menu, which the engine makes; Pin puts the tab
      // first with a pin in place of its ×, and a click on the pin unpins it (WORKSPACE 7).
      // The menu is native, so the test answers it in place of the user.
      const offeredTab: string[][] = [];
      shell.answerContextMenu = (items) => {
        offeredTab.push(items.map((item) => item.label));
        return items.find((item) => item.label === "Pin")?.id ?? null;
      };
      const three = mid((await tabAt("three.txt")).rect);
      contents.sendInputEvent({ type: "mouseDown", x: Math.round(three[0]), y: Math.round(three[1]), button: "right", clickCount: 1 });
      contents.sendInputEvent({ type: "mouseUp", x: Math.round(three[0]), y: Math.round(three[1]), button: "right", clickCount: 1 });
      await frames(6);
      await settle();
      shell.answerContextMenu = null;
      const pinned = { drawn: await drawn(), pinned: (await tabAt("three.txt")).pinned, sidebar: await listedUnder() };
      await targetsCheck("a11y.a_tabs_pin_button_is_24_by_24", [".rig-tab-pin"]);
      const pinAt = await js<number[]>(
        "(() => { const r = document.querySelector('.rig-window-tabs .rig-tab-pinned .rig-tab-pin').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()",
      );
      await mouseAt(...mid(pinAt));
      const unpinned = { drawn: await drawn(), pinned: (await tabAt("three.txt")).pinned };
      check(
        "tabs.a_right_click_shows_the_tabs_menu_and_pin_puts_it_first",
        JSON.stringify(offeredTab[0]) === JSON.stringify(["Close", "Close Others", "Close to the Left", "Close to the Right", "Close Saved", "Close All", "Copy Path", "Copy Relative Path", "Pin"]) &&
          JSON.stringify(pinned.drawn) === '["three.txt","two.txt","[one.txt]"]' && pinned.pinned && JSON.stringify(pinned.sidebar) === JSON.stringify(pinned.drawn) &&
          JSON.stringify(unpinned.drawn) === '["three.txt","two.txt","[one.txt]"]' && !unpinned.pinned,
        { offeredTab, pinned, unpinned },
      );
      // Back to the order that the checks below expect.
      await control.eval("ed.workspaces.move_listed(_tp, ed.buffers.get('three.txt'), 1)");
      await settle();

      // The close button, a middle click, and the key each close a tab, and with it the buffer.
      await mouseAt(...mid((await tabAt("one.txt")).close));
      const closed = await drawn();
      const two = mid((await tabAt("two.txt")).rect);
      contents.sendInputEvent({ type: "mouseDown", x: Math.round(two[0]), y: Math.round(two[1]), button: "middle", clickCount: 1 });
      contents.sendInputEvent({ type: "mouseUp", x: Math.round(two[0]), y: Math.round(two[1]), button: "middle", clickCount: 1 });
      await frames(4);
      await settle();
      const middled = await drawn();
      await control.eval("_tw.show(ed.buffers.visit(_td / 'two.txt'))");
      await settle();
      press("w", ["meta"]);
      await settle();
      const keyed = { drawn: await drawn(), open: await pyText("sorted(b.name for b in ed.buffers if b.file and b.file.parent == _td)"), sidebar: await listedUnder(), alive: !contents.isDestroyed() };
      check(
        "tabs.the_button_a_middle_click_and_the_key_close_a_tab",
        JSON.stringify(closed) === '["two.txt","[three.txt]"]' && JSON.stringify(middled) === '["[three.txt]"]' &&
          JSON.stringify(keyed.drawn) === '["[three.txt]"]' && keyed.open === "['three.txt']" && JSON.stringify(keyed.sidebar) === '["[three.txt]"]' && keyed.alive,
        { closed, middled, keyed },
      );

      // Each window has its own tabs: those shown in it, and a split-off window the one it was split with
      // (WORKSPACE 7, ALG-218).  A click on a tab takes the keyboard there.
      await control.eval("_tw.show(ed.buffers.visit(_td / 'one.txt'))\n_tw2 = _tw.frame.split(_tw, 'h')\n_tw2.show(ed.buffers.visit(_td / 'two.txt'))");
      await settle();
      const both = [await drawn(0), await drawn(1)];
      await mouseAt(...mid((await tabAt("three.txt", 0)).rect));
      const there = { drawn: [await drawn(0), await drawn(1)], focus: await pyText("_tw.frame.focus is _tw"), activeIsRoot: (await js<{ activeIsRoot: boolean }>("window.rigDebug.snapshot()")).activeIsRoot };
      check(
        "tabs.each_window_has_its_own_tabs",
        JSON.stringify(both) === '[["three.txt","[one.txt]"],["one.txt","[two.txt]"]]' &&
          JSON.stringify(there.drawn) === '[["[three.txt]","one.txt"],["one.txt","[two.txt]"]]' && there.focus === "True" && there.activeIsRoot,
        { both, there },
      );

      // Hidden, they give their room back.
      await control.call("engine.call", "view.toggle_tabs", []);
      await settle();
      const hidden = await js<number>("document.querySelectorAll('.rig-window-tabs:not([hidden])').length");
      // Hidden means no room taken: each window's text starts where the window does.
      const room = await js<number[]>(
        `[...document.querySelectorAll('.rig-window')].map((w) => Math.max(w.querySelector('.rig-window-tabs').getBoundingClientRect().height, w.querySelector('.rig-view').getBoundingClientRect().top - w.getBoundingClientRect().top))`,
      );
      await control.eval(
        `_tw.frame.delete_window(_tw2)\n_tf.switch(ed.workspaces.meta)\n` +
          `for _b in ed.workspaces.buffers(_tp): _b.saved_tick = _b.tick\ned.workspaces.remove(_tp)\ned.update_frames()`,
      );
      await settle();
      check("tabs.hidden_again", hidden === 0 && room.length === 2 && room.every((r) => r === 0) && (await pyText("ed.options.tabs")) === "False" && (await arrangement()).views.filter((v) => !v.inline && v.inPanel === null).length === 1, { hidden, room });
    }

    // -- the kill ring chooser: a list with a preview beside it (KILLRING 7) --
    {
      const keptClipboard = await clipboard.readText();
      try {
        await control.eval(
          `_sel13 = ${win}.selections.ranges()\n_kr = ed.buffers.new('ring.py')\n_kr.set_mode('python')\n${win}.show(_kr)\n` +
            `ed.kill_ring.entries.clear()\ned.kill_ring.push(['oldest'])\n` +
            `ed.kill_ring.push(['def chosen(a, b):\\n    return a + b\\n'])\n` +
            // Through the frame, so that the system clipboard holds it and the chooser finds nothing newer there.
            `ed.kill_ring.push(['newest'], ed.frames[${frame}])`,
        );
        await settle();
        await frames(4);
        interface Chooser { preview: string; width: number; previewWidth: number; listWidth: number }
        interface ChooserUi {
          chrome: {
            prompt: string | null; popup: string[] | null; popupSelected: string | null; chooser: Chooser | null;
            promptBox: { palette: number[]; label: number[]; input: number[] } | null;
          };
          focus: number; mainView: number;
        }
        const chooserUi = () => js<ChooserUi>("window.rigDebug.snapshot()");
        press("y", ["alt"]);
        await settle();
        const opened = await chooserUi();
        // The prompt of a chooser has the list's column and no more.  Its label and its answer
        // are still on one line, and the answer ends inside that column.
        const row = opened.chrome.promptBox;
        const column = opened.chrome.chooser?.listWidth ?? 0;
        check(
          "killring.chooser_prompt_is_one_line",
          row !== null && Math.abs(row.input[1]! - row.label[1]!) <= 2 && Math.abs(row.input[0]! - (row.label[0]! + row.label[2]!)) <= 2 &&
            row.input[2]! > 100 && row.input[0]! + row.input[2]! <= row.palette[0]! + column + 1,
          { row, column },
        );
        press("Down");
        await settle();
        const moved = await chooserUi();
        const keyword = await js<string>(
          `(() => { const k = [...document.querySelectorAll('.rig-chooser-preview .rig-content span')].find((e) => e.textContent === 'def'); return k ? getComputedStyle(k).color : ''; })()`,
        );
        await shot("13-kill-ring-chooser");
        press("Return");
        await settle();
        await frames(4);
        const closed = await chooserUi();
        const pasted = await pyText("_kr.text");
        const onClipboard = await clipboard.readText();
        check(
          "killring.chooser_lists_previews_and_pastes",
          opened.chrome.prompt === "Yank: " && JSON.stringify(opened.chrome.popup) === '["newest","def chosen(a, b):","oldest"]' &&
            opened.chrome.chooser !== null && opened.chrome.chooser.preview === "newest" && opened.focus !== opened.mainView &&
            // Side by side: both parts have room, and the preview is the wider.
            opened.chrome.chooser.listWidth > 200 && opened.chrome.chooser.previewWidth > opened.chrome.chooser.listWidth &&
            moved.chrome.popupSelected === "def chosen(a, b):" && moved.chrome.chooser?.preview === "def chosen(a, b):    return a + b" &&
            keyword === "rgb(197, 134, 192)" && // highlighted as the buffer it is going into is
            closed.chrome.prompt === null && closed.chrome.chooser === null && closed.focus === closed.mainView &&
            pasted === "'def chosen(a, b):\\n    return a + b\\n'" && onClipboard === "def chosen(a, b):\n    return a + b\n",
          { opened: opened.chrome, moved: moved.chrome, keyword, closed: closed.chrome, pasted, onClipboard },
        );
        await control.eval(`${win}.show(_k)\n${win}.selections.set(_sel13)\ned.buffers.kill(_kr)`);
        await settle();
      } finally {
        clipboard.writeText(keptClipboard);
      }
    }

    // -- a list at the cursor: `complete_word` (TYPING 4.3) --
    {
      await control.eval(
        `_sel39 = ${win}.selections.ranges()\n_b39 = ${win}.buffer\n_cw = ed.buffers.new('words.py')\n_cw.set_mode('python')\n` +
          `_cw.insert(0, 'configure = 1\\nconfig = 2\\n\\nx = con')\n${win}.show(_cw)\n${win}.selections.set([(len(_cw), len(_cw))])`,
      );
      await settle();
      await frames(4);
      interface Anchored { items: string[]; notes: string[]; selected: string | null; above: boolean; rect: { left: number; top: number; right: number; bottom: number } }
      const lists = async () => (await js<{ chrome: { anchored: Anchored | null; popup: string[] | null } }>("window.rigDebug.snapshot()")).chrome;
      press("/", ["control", "alt"]);
      await settle();
      await frames(2);
      const first = await lists();
      // Where the word starts, which is where the list is to be: line 4, offset 4.
      const word = await js<{ x: number; y: number } | null>(`window.rigDebug.pointAt(${(await ui()).mainView}, 4, 4)`);
      press("/", ["control", "alt"]);
      await settle();
      await frames(2);
      const second = await lists();
      const completed = await pyText("_cw.line_text(4)");
      await shot("14-complete-word");
      type("."); // any other key leaves the word, and the list goes
      await settle();
      await frames(2);
      const after = await lists();
      const left = await pyText("_cw.line_text(4)");
      check(
        "words.list_at_the_cursor",
        first.anchored !== null && JSON.stringify(first.anchored.items) === '["config","configure"]' && first.anchored.selected === "config" &&
          first.popup === null && word !== null &&
          // Under the line of the word, with its left edge at the word's.
          Math.abs(first.anchored.rect.left - (word.x - 1)) <= 2 && !first.anchored.above &&
          first.anchored.rect.top > word.y && first.anchored.rect.top - word.y < 40 && first.anchored.rect.bottom > first.anchored.rect.top + 20 &&
          second.anchored?.selected === "configure" && completed === "'x = configure'" &&
          after.anchored === null && left === "'x = configure.'",
        { first, word, second, completed, after, left },
      );
      await control.eval(`${win}.show(_b39)\n${win}.selections.set(_sel39)\ned.buffers.kill(_cw)`);
      await settle();
    }

    // -- a language server: a diagnostic's mark and the completion popup (doc/LSP.md 4, 8) --
    {
      // The server is the fake one of the engine's tests: a real child
      // process that answers what its script says.
      const script = {
        capabilities: { textDocumentSync: 2, completionProvider: {}, hoverProvider: true },
        after: {
          "textDocument/didOpen": [
            {
              method: "textDocument/publishDiagnostics",
              params: {
                uri: "$uri",
                diagnostics: [{ range: { start: { line: 1, character: 8 }, end: { line: 1, character: 17 } }, severity: 1, message: "undefined is not defined" }],
              },
            },
          ],
        },
        answers: {
          "textDocument/hover": { contents: "what value is" },
          "textDocument/completion": [
            { label: "pathlib", kind: 9, detail: "module", documentation: "Paths as objects." },
            { label: "partial", kind: 3 },
          ],
        },
      };
      await control.eval(
        `import json, pathlib, sys, tempfile, rig\nfrom rig import lsp as _lsp\n` +
          `_sel42 = ${win}.selections.ranges()\n_b42 = ${win}.buffer\n` +
          `_ld = pathlib.Path(tempfile.mkdtemp()).resolve()\n` +
          `(_ld / 'script.json').write_text(${JSON.stringify(JSON.stringify(script))})\n` +
          `(_ld / 'served.py').write_text('import os\\nvalue = undefined\\npa')\n` +
          `_fake = pathlib.Path(rig.__file__).parent.parent / 'tests' / 'data' / 'lsp' / 'fake_server.py'\n` +
          `_lsp.register(_lsp.Server('smoke', commands=[[sys.executable, str(_fake), str(_ld / 'script.json')]], modes={'python': 'python'}))\n` +
          `ed.options.lsp_servers = {'python': ['smoke']}\ned.options.lsp_enabled = True\n` +
          `_lb = ed.buffers.visit(_ld / 'served.py')\n${win}.show(_lb)\n${win}.selections.set([(len(_lb), len(_lb))])`,
      );
      let marked = "0";
      for (let i = 0; i < 200 && marked !== "1"; i++) {
        await settle();
        marked = await pyText("len(_lb.layer('diagnostics'))");
      }
      await settle();
      await frames(3);
      const mark = await js<{ text: string | null; colour: string; line: string | null; underline: string; error: string }>(
        `(() => { const cell = [...document.querySelectorAll('.rig-window .rig-gutter-col[data-column="diagnostics"]')].find((c) => c.textContent);
          const word = [...document.querySelectorAll('.rig-window .rig-line span')].find((e) => e.textContent === 'undefined');
          const probe = document.createElement('span'); probe.style.color = 'var(--rig-error)'; document.body.append(probe);
          const error = getComputedStyle(probe).color; probe.remove();
          return { text: cell?.textContent ?? null, colour: cell ? getComputedStyle(cell).color : '', line: cell?.closest('.rig-line')?.getAttribute('data-line') ?? null,
            underline: word ? getComputedStyle(word).textDecorationLine : '', error }; })()`,
      );
      check(
        "lsp.diagnostic_mark",
        // A mark in the gutter of the line, and the name underlined.
        marked === "1" && mark.text === "●" && mark.line === "2" && mark.underline.includes("underline"),
        { marked, mark },
      );
      interface Listed { items: string[]; notes: string[]; selected: string | null; rect: { left: number; top: number; right: number; bottom: number } }
      interface Doc { text: string | null; rect: { left: number; top: number; right: number; bottom: number } }
      const shown = async () => (await js<{ chrome: { anchored: Listed | null; anchoredDoc: Doc | null } }>("window.rigDebug.snapshot()")).chrome;
      // The pointer rests on a name: what the server knows of it is shown there,
      // and goes when the pointer moves away.  No key is pressed for either.
      const name = await js<{ x: number; y: number } | null>(`window.rigDebug.pointAt(${(await ui()).mainView}, 2, 2)`);
      const pause = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));
      contents.sendInputEvent({ type: "mouseMove", x: Math.round((name?.x ?? 0) + 2), y: Math.round((name?.y ?? 0) + 8) });
      let rested = await shown();
      for (let i = 0; i < 50 && rested.anchoredDoc === null; i++) {
        await pause(100);
        rested = await shown();
      }
      contents.sendInputEvent({ type: "mouseMove", x: Math.round((name?.x ?? 0) + 300), y: Math.round((name?.y ?? 0) + 200) });
      let left = await shown();
      for (let i = 0; i < 50 && left.anchoredDoc !== null; i++) {
        await pause(100);
        left = await shown();
      }
      const cursorStayed = await pyText(`${win}.cursor.pos == len(_lb)`);
      check(
        "lsp.hover_by_the_mouse",
        name !== null && rested.anchoredDoc !== null && rested.anchoredDoc.text === "what value is" && rested.anchored === null &&
          // Under the line of the name, at the start of the name.
          rested.anchoredDoc.rect.top > name.y && rested.anchoredDoc.rect.top - name.y < 40 && Math.abs(rested.anchoredDoc.rect.left - name.x) <= 20 &&
          left.anchoredDoc === null && cursorStayed === "True",
        { name, rested, left, cursorStayed },
      );
      press("i", ["control", "alt"]);
      let listed = await shown();
      for (let i = 0; i < 100 && listed.anchored === null; i++) {
        await settle();
        await frames(2);
        listed = await shown();
      }
      const start = await js<{ x: number; y: number } | null>(`window.rigDebug.pointAt(${(await ui()).mainView}, 3, 0)`);
      press("Down");
      await settle();
      await frames(2);
      const moved = await shown();
      press("Return");
      await settle();
      await frames(2);
      const accepted = await shown();
      const text = await pyText("_lb.line_text(3)");
      check(
        "lsp.completion_popup",
        // In the order of their names, since the server gave no other.
        listed.anchored !== null && JSON.stringify(listed.anchored.items) === '["partial","pathlib"]' && listed.anchored.selected === "partial" &&
          JSON.stringify(listed.anchored.notes) === '["function","module  module"]' && start !== null &&
          // Under the line, at the start of what is being completed.
          Math.abs(listed.anchored.rect.left - (start.x - 1)) <= 2 && listed.anchored.rect.top > start.y &&
          // The first has no documentation.  That of the second is beside the list when it is chosen.
          listed.anchoredDoc === null && moved.anchored?.selected === "pathlib" &&
          moved.anchoredDoc !== null && moved.anchoredDoc.text === "module\n\nPaths as objects." &&
          moved.anchoredDoc.rect.left >= moved.anchored.rect.right && Math.abs(moved.anchoredDoc.rect.top - moved.anchored.rect.top) <= 2 &&
          accepted.anchored === null && accepted.anchoredDoc === null && text === "'pathlib'",
        { listed, start, moved, accepted, text },
      );
      await control.eval(
        `${win}.show(_b42)\n${win}.selections.set(_sel42)\n_lb.saved_tick = _lb.tick\ned.buffers.kill(_lb)\n` +
          `_lsp.manager().stop_all()\ned.options.lsp_enabled = False\ned.options.lsp_servers = {}`,
      );
      await settle();
    }

    // -- a program under a debug adapter: a breakpoint set by a click in the gutter (doc/DEBUG.md) --
    {
      // The adapter is the fake one of the engine's tests: a real child
      // process that answers what its script says.  It stops the "program"
      // at line 2 as soon as it is configured, and at line 3 after a step.
      const frameAt = (line: number) => ({
        stackFrames: [{ id: 100, name: "inner", line, column: 1, source: { name: "prog.txt", path: "$prog" } }],
      });
      const stop = { event: "stopped", body: { reason: "breakpoint", threadId: 1, allThreadsStopped: true } };
      const script = {
        capabilities: { supportsConfigurationDoneRequest: true },
        answers: {
          threads: { threads: [{ id: 1, name: "MainThread" }] },
          stackTrace: [frameAt(2), frameAt(3)],
          scopes: { scopes: [{ name: "Locals", variablesReference: 1, expensive: false }] },
          variables: { variables: [{ name: "count", value: "3", variablesReference: 0 }] },
        },
        after: { initialize: [{ event: "initialized" }], configurationDone: [stop], next: [stop] },
      };
      await control.eval(
        `import json, pathlib, sys, tempfile, rig\nfrom rig import dap as _dap\n` +
          `_sel43 = ${win}.selections.ranges()\n_b43 = ${win}.buffer\n` +
          `_dd = pathlib.Path(tempfile.mkdtemp()).resolve()\n` +
          `(_dd / 'prog.txt').write_text('one\\ntwo\\nthree\\nfour\\n')\n` +
          `_script43 = json.loads(${JSON.stringify(JSON.stringify(script))}.replace('$prog', str(_dd / 'prog.txt')))\n` +
          `_script43['record'] = str(_dd / 'record.jsonl')\n(_dd / 'script.json').write_text(json.dumps(_script43))\n` +
          `_fake43 = pathlib.Path(rig.__file__).parent.parent / 'tests' / 'data' / 'dap' / 'fake_adapter.py'\n` +
          `_dap.register(_dap.Adapter('smoke', commands=[[sys.executable, str(_fake43), str(_dd / 'script.json')]], modes=['text']))\n` +
          // The buffers of the checks above have unsaved changes, which are not this check's to ask about.
          `_save43 = ed.options.build_save\ned.options.build_save = 'no'\n` +
          `_db = ed.buffers.visit(_dd / 'prog.txt')\n${win}.show(_db)\n${win}.selections.set([(0, 0)])\n` +
          `def _sent43():\n    return [json.loads(l) for l in (_dd / 'record.jsonl').read_text().splitlines()] if (_dd / 'record.jsonl').exists() else []`,
      );
      await settle();
      await frames(3);
      const box = await js<number[]>(
        "(() => { const r = document.querySelector('.rig-window .rig-line[data-line=\"2\"] .rig-gutter-col').getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()",
      );
      await mouseAt(box[0] as number, box[1] as number);
      const clicked = (await ui()).chrome.message;
      await control.call("engine.call", "debug.start", ["this file"]);
      // A stop counts once what there is to show of it has been fetched.
      const state = () => pyText("(lambda s: ('fetching' if s.fetching else s.state, s.frames[0].line if s.frames else None) if s else None)(_dap.session())");
      const untilState = async (want: string) => {
        let found = "";
        for (let i = 0; i < 200 && found !== want; i++) {
          await settle();
          found = await state();
        }
        await settle();
        await frames(3);
        return found;
      };
      const signs = () =>
        js<Record<string, string>>(
          "Object.fromEntries([...document.querySelectorAll('.rig-window .rig-gutter-col[data-column=\"signs\"]')].filter((c) => c.textContent).map((c) => [c.closest('.rig-line')?.getAttribute('data-line') ?? '', c.textContent]))",
        );
      const pausedState = await untilState("('paused', 2)");
      const sent = await pyText("[m['arguments']['breakpoints'] for m in _sent43() if m.get('command') == 'setBreakpoints']");
      let shown = await arrangement();
      let page = await js<string>("document.body.innerText");
      const stack = shown.views.find((v) => v.name === "*debug*");
      const pausedSigns = await signs();
      await shot("43-debug-adapter");
      check(
        "dap.gutter_click_breakpoint_stops_the_program",
        clicked === "Breakpoint at line 2" && pausedState === "('paused', 2)" && sent === "[[{'line': 2}]]" && pausedSigns["2"] === "▶" &&
          page.includes("[this file paused]") && stack !== undefined && stack.inPanel === "bottom" &&
          stack.text.includes("this file (smoke) is paused: breakpoint") && stack.text.includes("> inner  prog.txt:2") && stack.text.includes("count = 3"),
        { clicked, pausedState, sent, pausedSigns, named: page.includes("[this file paused]"), stack: stack?.text.slice(0, 200) },
      );
      // The same keys as for the editor's own debugger: a step, then on.
      press("F10");
      const stepped = await untilState("('paused', 3)");
      const steppedSigns = await signs();
      press("F5");
      const running = await untilState("('running', None)");
      page = await js<string>("document.body.innerText");
      const runningSigns = await signs();
      check(
        "dap.step_and_continue_with_the_debuggers_keys",
        stepped === "('paused', 3)" && steppedSigns["3"] === "▶" && steppedSigns["2"] === "●" && running === "('running', None)" &&
          !page.includes("[this file paused]") && runningSigns["2"] === "●" && !Object.values(runningSigns).includes("▶"),
        { stepped, steppedSigns, running, runningSigns, named: page.includes("[this file paused]") },
      );
      await control.call("engine.call", "debug.stop", []);
      let ended = "";
      for (let i = 0; i < 200 && ended !== "True"; i++) {
        await settle();
        ended = await pyText("_dap.session() is None");
      }
      shown = await arrangement();
      const output = shown.views.find((v) => v.name === "*debug output*")?.text ?? (await pyText("ed.buffers.get('*debug output*').text"));
      check("dap.stop_ends_the_session", ended === "True" && output.includes("this file ended"), { ended, output: output.slice(-120) });
      await control.eval(
        `from rig.debug import breakpoints as _bp43\n_bp43.toggle(ed.debugger, _db, 2)\n${win}.show(_b43)\n${win}.selections.set(_sel43)\n` +
          `[ed.buffers.kill(b) for b in (_db, ed.buffers.get('*debug*'), ed.buffers.get('*debug output*')) if b is not None]\n` +
          `${fr}.panels.pop('bottom', None)\n_dap.adapters.adapters.pop('smoke', None)\ned.options.build_save = _save43`,
      );
      await settle();
    }

    // -- step 12, F5: themes, labels, and the performance budgets --
    {
      await control.eval(
        `_sel12 = ${win}.selections.ranges()\n` +
          `ed.faces.own.pop('default', None)\n` + // the tests above gave the default face colours of their own
          `ed.options.theme = 'dark'\n` +
          `_perf = ed.buffers.new('perf.py')\n_perf.set_mode('python')\n` +
          `_perf.insert(0, ''.join(f'def function_{i}(a, b):\\n    return a + b * {i}  # the {i}th\\n\\n' for i in range(120)))\n` +
          `${win}.show(_perf)\n${win}.selections.set([(0, 0)])\n${win}.reveal(0, 'top')`,
      );
      await settle();
      const look = () =>
        js<{ bg: string; fg: string; surface: string; scheme: string; keyword: string }>(
          `(() => { const f = getComputedStyle(document.querySelector('.rig-frame')); const r = getComputedStyle(document.documentElement);
            const k = [...document.querySelectorAll('.rig-content span')].find((e) => e.textContent === 'def');
            return { bg: f.backgroundColor, fg: f.color, surface: r.getPropertyValue('--rig-surface').trim(), scheme: r.getPropertyValue('color-scheme').trim(), keyword: k ? getComputedStyle(k).color : '' }; })()`,
        );
      const dark = await look();
      const before12 = await js<{ resets: number; layoutRebuilds: number }>("window.rigDebug.snapshot()");
      await control.eval("ed.options.theme = 'light'");
      await settle();
      const light = await look();
      const after12 = await js<{ resets: number; layoutRebuilds: number }>("window.rigDebug.snapshot()");
      check(
        "f5.theme_changes_text_and_chrome_without_redrawing",
        dark.bg === "rgb(30, 30, 30)" && dark.surface === "#252526" && dark.scheme === "dark" && dark.keyword === "rgb(197, 134, 192)" &&
          light.bg === "rgb(255, 255, 255)" && light.fg === "rgb(31, 35, 40)" && light.surface === "#f6f8fa" && light.scheme === "light" &&
          light.keyword === "rgb(166, 38, 164)" && after12.resets === before12.resets && after12.layoutRebuilds === before12.layoutRebuilds,
        { dark, light, before12, after12 },
      );
      await shot("12-light-theme");
      await control.eval("ed.options.theme = 'dark'");
      await settle();
      check("f5.theme_goes_back", (await look()).bg === "rgb(30, 30, 30)", await look());

      // Labels on views and regions; messages announced.
      await control.eval("ed.message('something went wrong', kind='error')");
      await settle();
      press("x", ["alt"]);
      await settle();
      const labels = await js<Record<string, unknown>>(
        `(() => { const a = (sel, name) => document.querySelector(sel)?.getAttribute(name) ?? null;
          return { root: [a('#root', 'role'), a('#root', 'aria-label')],
            view: [a('.rig-window .rig-view', 'role'), a('.rig-window .rig-view', 'aria-label')],
            modeline: a('.rig-window .rig-modeline', 'aria-label'),
            message: [a('.rig-message', 'role'), a('.rig-message', 'aria-live'), document.querySelector('.rig-message')?.textContent],
            toast: [...document.querySelectorAll('.rig-toast-error')].map((t) => t.getAttribute('role')).slice(-1),
            palette: [a('.rig-palette', 'role'), a('.rig-palette', 'aria-label')],
            popup: [a('.rig-popup', 'role'), document.querySelectorAll('.rig-popup-item[role=option]').length > 5,
              document.querySelectorAll('.rig-popup-item[aria-selected=true]').length],
            prompt: a('.rig-palette .rig-view', 'aria-label') }; })()`,
      );
      // The prompt's label and its choices are the chrome's, in the system's
      // font, and what is typed is in face 0 (INTERFACE T1).
      const promptFonts = await js<{ label: string; choice: string; typed: string }>(
        `(() => { const f = (sel) => { const el = document.querySelector(sel); return el ? getComputedStyle(el).fontFamily : ''; };
          return { label: f('.rig-palette-label'), choice: f('.rig-palette .rig-popup-item'), typed: f('.rig-palette .rig-view .rig-line') }; })()`,
      );
      await shot("15d-prompt-in-the-system-font");
      check(
        "f5.the_prompt_label_and_choices_are_in_the_system_font",
        promptFonts.label.includes("system-ui") && promptFonts.choice.includes("system-ui") && promptFonts.typed !== "" && !promptFonts.typed.includes("system-ui"),
        promptFonts,
      );
      press("g", ["control"]);
      await settle();
      check(
        "f5.views_and_regions_are_labelled_and_messages_announced",
        JSON.stringify(labels) ===
          JSON.stringify({
            root: ["application", "Rig"],
            view: ["group", "Buffer perf.py"],
            modeline: "Status line",
            message: ["status", "polite", "something went wrong"],
            toast: ["alert"],
            palette: ["dialog", "M-x"],
            popup: ["listbox", true, 1],
            prompt: "Input",
          }),
        labels,
      );

      // The budgets of FRONTEND 11.  A shared CI machine is allowed a multiple.
      const scale = Number(process.env["RIG_BUDGET_SCALE"] ?? "1") || 1;
      await js<void>("window.rigDebug.perfReset()");
      await control.eval("ed.request_times = []");
      for (const ch of "value = function_3(1, 2) + function_4(3, 4)  # typed one key at a time, as a person would") {
        type(ch);
        await settle();
      }
      for (let i = 0; i < 40; i++) {
        press(i < 20 ? "Down" : "Up"); // each is one `layout.move` for one position
        await settle();
      }
      // Where the keys went, for a run in which a count below is short: which
      // view had the keyboard in the engine and in the page, how often the
      // engine asked the page for a move, and what the engine last said.
      const keyboard = {
        engine: await pyText(`(type(${fr}.focus).__name__, ${fr}.focus.buffer.name, ${fr}.window.buffer.name, len(${fr}.prompts), len(${fr}.key_waiters), [p.name for p in ${fr}.panels.values() if p.visible])`),
        page: (await arrangement()).views.filter((v) => v.focused).map((v) => v.name),
        popup: await js<boolean>("document.querySelector('.rig-popup') !== null"),
        asked: await pyText("len(ed.request_times)"),
        cursor: await pyText(`${win}.buffer.line_offset(${win}.cursor.pos)`),
        said: await pyText("ed.messages[-4:]"),
      };
      await control.eval("ed.request_times = None");
      await js<unknown>("window.rigDebug.scrollRun(40, 60)");
      await settle();
      interface PerfReport { summary: Record<string, { n: number; p50: number; p90: number; max: number }>; over: Record<string, [number, number]> }
      const report = await js<PerfReport>(`window.rigDebug.perf(${scale})`);
      const counted = (name: string) => report.summary[name]?.n ?? 0;
      // When the page timed too few moves, ask it for one more and keep
      // what it answers, or the error that the engine got in its place:
      // the engine moves by lines without a word when the page has no answer.
      let probe: string | null = null;
      if (counted("move") < 30) {
        await control.eval(
          `_probe_out = 'no answer yet'\nasync def _probe():\n    global _probe_out\n    try:\n` +
            `        _probe_out = repr(await ${fr}.request('layout.move', ${win}.id, [[1, 0, None]], 'visual_line', 1))\n` +
            `    except BaseException as exc:\n        _probe_out = repr(exc)\n        raise\ned.start_task(_probe(), name='smoke probe')`,
        );
        await settle();
        probe = await pyText("_probe_out");
      }
      check(
        "f5.performance_budgets",
        Object.keys(report.over).length === 0 && counted("apply") >= 80 && counted("render") >= 80 && counted("total") >= 80 &&
          // Enough of each to judge by.  (How many scroll frames a run of
          // sixty steps makes varies by a few with the machine.)
          counted("move") >= 30 && counted("scroll") >= 20,
        { scale, ...report, keyboard, probe },
      );
      await control.eval(`${win}.show(_k)\n${win}.selections.set(_sel12)\ned.buffers.kill(_perf)`);
      await settle();
    }

    // -- ALG-14: every theme on the same sample, and the theme that follows the system (doc/THEMES.md 10.3) --
    {
      // The sample: code in three languages in three windows, a project
      // whose files git has something to say of, and the bars and sidebars.
      const gitEnv = `{**__import__('os').environ, 'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@example.invalid', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@example.invalid'}`;
      await control.eval(
        `import tempfile, pathlib, subprocess, os\nfor _hk, _hv in ${gitEnv}.items(): os.environ[_hk] = _hv\n` +
          `_hd = pathlib.Path(tempfile.mkdtemp()).resolve() / 'sample'\n_hd.mkdir()\n` +
          `(_hd / 'shapes.py').write_text('"""Shapes, and how big they are."""\\n\\nimport math\\nfrom dataclasses import dataclass\\n\\nLIMIT = 3\\n\\n\\n@dataclass\\nclass Circle:\\n    radius: float = 1.0\\n\\n    def area(self) -> float:\\n        # pi r squared\\n        return math.pi * self.radius ** 2\\n\\n\\ndef biggest(shapes: list[Circle]) -> Circle | None:\\n    return max(shapes, key=lambda s: s.area(), default=None) if len(shapes) < LIMIT else None\\n')\n` +
          `(_hd / 'shapes.ts').write_text('// Shapes, and how big they are.\\nexport interface Shape {\\n  readonly name: string;\\n  area(): number;\\n}\\n\\nconst LIMIT = 3;\\n\\nexport class Square implements Shape {\\n  constructor(readonly name: string, private side: number) {}\\n  area(): number {\\n    return this.side ** 2; /* side squared */\\n  }\\n}\\n\\nexport const biggest = (all: Shape[]): Shape | undefined => (all.length < LIMIT ? all.sort((a, b) => b.area() - a.area())[0] : undefined);\\n')\n` +
          `(_hd / 'notes.md').write_text('# Shapes\\n\\nA *circle* and a **square**, in \`two\` languages.\\n\\n- [a link](https://example.invalid)\\n- a second item\\n\\n> Quoted.\\n')\n` +
          `(_hd / 'kept.txt').write_text('kept\\n')\n` +
          `_hg = lambda *a: subprocess.run(['git', *a], cwd=_hd, check=True, capture_output=True, text=True).stdout\n` +
          `_hg('init', '-q')\n_hg('checkout', '-q', '-b', 'main')\n_hg('add', '.')\n_hg('commit', '-q', '-m', 'first')\n` +
          `(_hd / 'kept.txt').write_text('kept, and changed\\n')\n(_hd / 'staged.txt').write_text('staged\\n')\n_hg('add', 'staged.txt')\n(_hd / 'new.txt').write_text('new\\n')\n` +
          `ed.faces.own.pop('default', None)\ned.options.theme = 'dark'\ned.options.workbench = True\ned.options.tabs = True\n` +
          `_hf = ed.frames[${frame}]\n_hw = ed.workspaces.add(_hd)\n_hf.switch(_hw)\n` +
          `_h1 = _hf.window\n_h1.show(ed.buffers.visit(_hd / 'shapes.py'))\n` +
          `_h2 = _hf.split(_h1, 'h')\n_h2.show(ed.buffers.visit(_hd / 'shapes.ts'))\n` +
          `_h3 = _hf.split(_h2, 'v')\n_h3.show(ed.buffers.visit(_hd / 'notes.md'))\n` +
          `for _hr in ('meta', 'project', 'details', 'status'):\n    if _hr in _hf.regions: _hf.regions[_hr]['shown'] = True\n` +
          `ed.update_frames()`,
      );
      await control.call("engine.call", "files.refresh", []);
      await settle();
      await frames(6);
      await settle();
      interface Grounds { frame: string; text: string; sidebar: string; status: string; meta: string; popup: string; keyword: string }
      const grounds = () =>
        js<Grounds>(
          `(() => { const bg = (q) => { const e = document.querySelector(q); return e ? getComputedStyle(e).backgroundColor : ''; };
            const k = [...document.querySelectorAll('.rig-content span')].find((e) => e.textContent === 'import' || e.textContent === 'export');
            return { frame: bg('.rig-frame'), text: getComputedStyle(document.querySelector('.rig-frame')).color, sidebar: bg('.rig-sidebar'), status: bg('.rig-status-bar'), meta: bg('.rig-meta-bar'), popup: bg('.rig-palette'), keyword: k ? getComputedStyle(k).color : '' }; })()`,
        );
      const rgb = (hex: string) => `rgb(${parseInt(hex.slice(1, 3), 16)}, ${parseInt(hex.slice(3, 5), 16)}, ${parseInt(hex.slice(5, 7), 16)})`;
      // What each theme says, from the engine: the page is checked against it.
      const said = await pyJson<Record<string, { frame: string; text: string; sidebar: string; status: string; meta: string; popup: string; keyword: string }>>(
        `{n: (lambda f: {'frame': f['default']['bg'], 'text': f['default']['fg'], 'sidebar': f['sidebar'].get('bg', f['default']['bg']), 'status': f['statusbar'].get('bg', f['default']['bg']), 'meta': f['metabar'].get('bg', f['default']['bg']), 'popup': f['popup'].get('bg', f['default']['bg']), 'keyword': f['keyword'].get('fg', f['default']['fg'])})(__import__('rig.display.themes').display.themes.resolve(n).faces) for n in __import__('rig.display.themes').display.themes.names()}`,
      );
      const names = Object.keys(said);
      // The chooser, open: each theme is shown as the highlight comes to it.
      const beforeThemes = await js<{ resets: number; layoutRebuilds: number }>("window.rigDebug.snapshot()");
      control.notify("engine.call", "theme.select", []);
      await settle();
      const highlighted = () => js<string>("document.querySelector('.rig-popup-item.rig-selected .rig-popup-text')?.textContent ?? ''");
      const opened = { on: await highlighted(), look: await grounds() };
      // With pictures asked for, every theme; without, a few is enough to know that it works.
      const steps = process.env["RIG_SMOKE_SHOTS"] ? names.length : Math.min(names.length, 4);
      const wrong: unknown[] = [];
      const seen: string[] = [];
      for (let i = 0; i < steps; i++) {
        press("Down");
        await settle();
        const name = await highlighted();
        const look = await grounds();
        const want = said[name];
        seen.push(name);
        if (!want || (Object.keys(want) as (keyof Grounds)[]).some((key) => look[key] !== rgb(want[key]))) wrong.push({ name, look, want });
        await shot(`theme-${name}`);
      }
      const afterThemes = await js<{ resets: number; layoutRebuilds: number }>("window.rigDebug.snapshot()");
      press("Escape");
      await settle();
      const cancelled = { look: await grounds(), theme: await pyText("(ed.options.theme, ed.faces.theme)") };
      check(
        "themes.each_is_shown_on_every_surface_as_the_highlight_moves_and_escape_goes_back",
        names.length >= 2 && opened.on === "dark" && opened.look.frame === "rgb(30, 30, 30)" && opened.look.popup === "rgb(37, 37, 38)" &&
          wrong.length === 0 && new Set(seen).size === steps && seen.every((name) => names.includes(name)) &&
          // Nothing was built again: a theme is new rules, and the same elements.
          afterThemes.resets === beforeThemes.resets && afterThemes.layoutRebuilds === beforeThemes.layoutRebuilds &&
          cancelled.look.frame === "rgb(30, 30, 30)" && cancelled.look.sidebar === "rgb(37, 37, 38)" && cancelled.theme === "('dark', 'dark')",
        { themes: names.length, opened, seen, wrong, cancelled, beforeThemes, afterThemes },
      );

      // A pair of themes, one for when the system is set to light and one for dark (THEMES T15).
      const system = async (source: "dark" | "light") => {
        nativeTheme.themeSource = source;
        for (let i = 0; i < 100 && (await pyText("ed.system_appearance")) !== `'${source}'`; i++) await frames(2);
        await settle();
        return { told: await pyText("ed.system_appearance"), ...(await grounds()) };
      };
      await control.eval("ed.options.theme_follows_system = True");
      const whenLight = await system("light");
      const whenDark = await system("dark");
      await control.eval("ed.options.theme_follows_system = False");
      nativeTheme.themeSource = "system";
      await settle();
      check(
        "themes.a_pair_follows_the_system",
        whenLight.told === "'light'" && whenLight.frame === "rgb(255, 255, 255)" && whenLight.sidebar === "rgb(243, 244, 246)" &&
          whenDark.told === "'dark'" && whenDark.frame === "rgb(30, 30, 30)" && whenDark.sidebar === "rgb(37, 37, 38)" && (await grounds()).frame === "rgb(30, 30, 30)",
        { whenLight, whenDark },
      );

      // A theme whose current row is a strong colour with its own text colour (Doom's): what a
      // line of the git panel says in a colour of its own is in the row's text colour while the
      // keyboard is on that line, or a heading in the row's own colour could not be read.
      await control.eval("ed.options.theme = 'doom-one'");
      await settle();
      const onPoint = () =>
        js<{ heading: string; ground: string; row: string; wanted: string } | null>(
          `(() => { const row = document.querySelector('.rig-git-panel.rig-keyboard .rig-git-line.rig-point'); const h = row?.querySelector('.rig-git-heading');
            if (!row || !h) return null; const r = getComputedStyle(row);
            return { heading: getComputedStyle(h).color, ground: r.backgroundColor, row: r.color, wanted: getComputedStyle(document.documentElement).getPropertyValue('--rig-list-selected-fg').trim() }; })()`,
        );
      // A click on a section's heading gives the panel the keyboard, on that line.
      const headingRect = await js<number[]>(
        "(() => { const h = document.querySelector('.rig-git-line .rig-git-heading'); const r = h.closest('.rig-git-line').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()",
      );
      await mouseAt(headingRect[0]! + 30, headingRect[1]! + headingRect[3]! / 2);
      await settle();
      const pointed = await onPoint();
      const apart = await js<string>("getComputedStyle(document.querySelector('.rig-git-line:not(.rig-point) .rig-git-heading')).color");
      // (A press of the mouse in the text takes the keyboard back.)
      const textRect = await js<number[]>("(() => { const r = document.querySelector('.rig-main-area').getBoundingClientRect(); return [r.left, r.top, r.width, r.height]; })()");
      await mouseAt(textRect[0]! + textRect[2]! / 2, textRect[1]! + textRect[3]! - 60);
      await settle();
      await control.eval("ed.options.theme = 'dark'");
      await settle();
      check(
        "themes.a_selected_line_of_the_git_panel_can_be_read",
        pointed !== null && pointed.wanted !== "" && pointed.heading === pointed.row && pointed.heading !== pointed.ground && apart !== pointed.heading,
        { pointed, apart },
      );

      // Put everything back as the checks after this expect it.
      await control.eval(
        `_hf.delete_window(_h3)\n_hf.delete_window(_h2)\n_hf.switch(ed.workspaces.none)\n` +
          `for _hb in ed.workspaces.buffers(_hw): _hb.saved_tick = _hb.tick\ned.workspaces.remove(_hw)\n` +
          `for _hr in _hf.regions.values(): _hr['shown'] = False\n` +
          `ed.options.workbench = False\ned.options.tabs = False\n${win}.show(_k)\ned.update_frames()`,
      );
      await settle();
    }

    // -- the socket is killed: reconnect and reattach to the same frame --
    const beforeDrop = await js<{ attaches: number; resets: number }>("window.rigDebug.snapshot()");
    (state as unknown as { socket: { destroy(): void } }).socket.destroy();
    let afterDrop = beforeDrop as { attaches: number; resets: number; frame?: number | null };
    for (let i = 0; i < 100 && afterDrop.attaches === beforeDrop.attaches; i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
      afterDrop = await js("window.rigDebug.snapshot()");
    }
    await settle();
    type("back ");
    await settle();
    check(
      "f4.socket_killed_and_recovered",
      afterDrop.attaches === beforeDrop.attaches + 1 && state.frame === frame && (await pyText("len(ed.frames)")) === "1" &&
        (await pyText("_k.text")) === "'typed in the first, back shared text'" &&
        (await js<string>("document.querySelector('.rig-window .rig-content').textContent")) === "typed in the first, back shared text",
      { before: beforeDrop.attaches, after: afterDrop.attaches, frame: state.frame, text: await pyText("_k.text") },
    );

    // -- a very long line is shown as the piece around the cursor (ENGINE 8.3) --
    await control.eval(
      "_was = ed.buffer\n_ll = ed.buffers.new('long-line')\n" +
        "_ll.insert(0, ''.join(f'<{n:05d}>' for n in range(7000)) + '\\nend\\n')\n" +
        "ed.show(_ll, focus=True)\ned.view.selections.set([(0, 0)])\ned.view.reveal(0, 'top')",
    );
    await settle();
    const firstLine = "document.querySelector('.rig-window .rig-content').textContent";
    const longHead = await js<string>(firstLine);
    // The end of the line is the real end, and the piece that is drawn follows the cursor there.
    await control.eval("ed.view.selections.set([(49000, 49000)])\ned.view.reveal()");
    await settle();
    const longTail = await js<string>(firstLine);
    const caretShown = await js<boolean>("document.querySelector('.rig-window .rig-cursor') !== null");
    type("z");
    await settle();
    const longTyped = await js<string>(firstLine);
    check(
      "alg41.a_very_long_line_is_drawn_a_piece_at_a_time",
      longHead.startsWith("<00000><00001>") && longHead.endsWith(" [… 39,000 characters]") && longHead.length < 10_100 &&
        longTail.startsWith("[40,000 characters …] ") && longTail.endsWith("<06999>") && longTail.length < 10_100 &&
        longTyped.endsWith("<06999>z") && caretShown && (await pyText("len(_ll)")) === "49006",
      { head: [longHead.slice(0, 20), longHead.slice(-30), longHead.length], tail: [longTail.slice(0, 30), longTail.slice(-20), longTail.length], typed: longTyped.slice(-12), caretShown },
    );
    await control.eval("ed.show(_was, focus=True)\nfrom rig.std.files import kill as _kill\n_kill(_ll)");
    await settle();

    // -- closing the last window asks about files that are not saved (ENGINE 11.1) --
    shell.askBeforeQuit = true;
    await control.eval(
      "import tempfile, pathlib\n_qf = pathlib.Path(tempfile.mkdtemp()) / 'unsaved.txt'\n_qf.write_text('x\\n')\n" +
        "_qb = ed.buffers.visit(_qf)\n_qb.insert(0, 'kept ')",
    );
    state.window.close();
    let question: string | null = null;
    for (let i = 0; i < 100 && question === null; i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
      question = state.window.isDestroyed() ? "closed" : (await ui()).chrome.prompt;
    }
    press("c"); // a letter answers with no Enter; one with no answer cancels
    await settle();
    const afterCancel = state.window.isDestroyed() ? null : (await ui()).chrome;
    check(
      "alg41.closing_the_last_window_asks_about_unsaved_files",
      // (Other files of the test may be unsaved as well, and are named with it.)
      question !== null && /^\d+ files? ha(s|ve) changes that are not saved: .*unsaved\.txt/.test(question) && question.includes("(s save all, q quit") &&
        afterCancel !== null && afterCancel.prompt === null && afterCancel.message === "Not quitting" &&
        (await pyText("(len(ed.frames), _qb.modified)")) === "(1, True)",
      { question, afterCancel },
    );
    // Saved, nothing is asked about, and the test closes windows unasked as before.
    await control.eval("_qb.save()\nfrom rig.std.files import kill as _kill\n_kill(_qb)");
    shell.askBeforeQuit = false;
    await settle();

    // -- the engine dies: say so, start another, attach afresh --
    shell.answerEngineGone = () => true;
    const oldEngine = shell.engine();
    // The buffer "keys" has text that was never saved.  Give the journal its
    // moment to write it before the engine is killed (ENGINE 11.1).
    let journaled = "0";
    for (let i = 0; i < 80 && (journaled === "0" || (await pyText("ed.journal.pending")) === "True"); i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
      journaled = await pyText("len(list(ed.journal.directory.glob('*.json')))");
    }
    oldEngine?.process.kill("SIGKILL");
    for (let i = 0; i < 200 && (shell.engineRestarts === 0 || state.frame === null || shell.engine() === oldEngine); i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    const started = shell.control();
    const fresh = started === null ? null : limitedControl(started);
    if (fresh !== null) await stacksOnSignal(fresh);
    await fresh?.call("engine.idle", 10);
    await frames(6);
    // The new engine found what the dead one left, and said so unasked.
    const offer = (await ui()).chrome.message;
    const left = (await fresh?.eval("[e.text for e in ed.journal.left_behind() if e.name == 'keys']")) as string;
    // It is a notice with a button that recovers (doc/CONSISTENCY.md stage 3).
    const offerButtons = await js<string[]>("[...document.querySelectorAll('.rig-notice button')].map((b) => b.textContent)");
    await js(`document.querySelector('.rig-notice .rig-notice-dismiss')?.click()`);
    check(
      "step11.unsaved_text_is_offered_after_the_engine_dies",
      journaled !== "0" && offer.startsWith("Unsaved text from") && offer.endsWith("was kept when the editor last stopped.") &&
        offerButtons.join("|") === "Recover…|Dismiss" && left === "['typed in the first, back shared text']",
      { journaled, offer, offerButtons, left },
    );
    type("alive");
    for (let i = 0; i < 60; i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
      if (((await fresh?.eval("'alive' in next(iter(ed.frames.values())).focus.buffer.text")) as string) === "True") break;
    }
    // The engine has the text; the page draws it a moment later.
    await fresh?.call("engine.idle", 10);
    await frames(6);
    // (What the window shows is what the session kept, which need not be the scratch buffer.)
    const revived = (await fresh?.eval("(len(ed.frames), 'alive' in next(iter(ed.frames.values())).focus.buffer.text, ed.buffers.get('keys') is None)")) as string;
    check(
      "f4.engine_gone_and_restarted",
      shell.engineRestarts === 1 && shell.engine() !== oldEngine && revived === "(1, True, True)" &&
        shell.lastEngineGoneDetail.includes("The engine stopped (SIGKILL)") &&
        (await js<boolean>("[...document.querySelectorAll('.rig-window .rig-content')].some((c) => c.textContent.includes('alive'))")),
      { restarts: shell.engineRestarts, revived, detail: shell.lastEngineGoneDetail.slice(0, 80) },
    );
  } catch (error) {
    failures.push(`exception: ${String(error)}`);
    if (error instanceof Stalled) results["stalled"] = await stalled();
  }
  clearTimeout(timer);
  console.log("SMOKE-RESULT " + JSON.stringify({ ok: failures.length === 0, failures, results }));
  return failures.length === 0 ? 0 : 1;
}
