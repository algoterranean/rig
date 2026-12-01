import assert from "node:assert/strict";
import { test } from "node:test";
import { QuitGuard, type QuitHost } from "../src/main/closing.ts";

/** A host whose engine answers `engine.unsaved` with UNSAVED and `engine.call` with EXIT. */
function host(unsaved: () => Promise<unknown>, exit: () => Promise<unknown> = () => Promise.resolve(null)) {
  const log: string[] = [];
  const made: QuitHost = {
    call: (method, ...params) => {
      log.push([method, ...params.map((param) => JSON.stringify(param))].join(" "));
      return method === "engine.unsaved" ? unsaved() : exit();
    },
    show: () => log.push("show"),
    quit: () => log.push("quit"),
  };
  return { made, log };
}

const open = { quitting: false, restarting: false, attached: true };

test("with nothing unsaved the application quits at once", async () => {
  const guard = new QuitGuard();
  const { made, log } = host(() => Promise.resolve([]));
  assert.equal(await guard.ask(made), false);
  assert.deepEqual(log, ["engine.unsaved", "quit"]);
  assert.equal(guard.asking, false);
});

test("with unsaved files the engine asks in the window, and a cancel keeps it open", async () => {
  const guard = new QuitGuard();
  const { made, log } = host(() => Promise.resolve(["a.txt"]));
  assert.equal(await guard.ask(made), true);
  assert.deepEqual(log, ["engine.unsaved", "show", 'engine.call "engine.exit" []']);
  assert.equal(guard.holds(open), true); // the next request to close asks again
});

test("the engine stopping while it asks quits the application", async () => {
  const guard = new QuitGuard();
  const { made, log } = host(
    () => Promise.resolve(["a.txt"]),
    () => Promise.reject(new Error("the engine connection closed")),
  );
  assert.equal(await guard.ask(made), false);
  assert.equal(log.at(-1), "quit");
});

test("an engine that cannot say what is unsaved is not waited for", async () => {
  const failing = host(() => Promise.reject(new Error("no such method")));
  assert.equal(await new QuitGuard().ask(failing.made), false);
  assert.deepEqual(failing.log, ["engine.unsaved", "quit"]);
  const silent = host(() => new Promise(() => undefined));
  assert.equal(await new QuitGuard(10).ask(silent.made), false);
  assert.deepEqual(silent.log, ["engine.unsaved", "quit"]);
});

test("a second request to close while the question is open is not held", async () => {
  const guard = new QuitGuard();
  let answer: (value: unknown) => void = () => undefined;
  const { made } = host(
    () => Promise.resolve(["a.txt"]),
    () => new Promise((resolve) => (answer = resolve)),
  );
  assert.equal(guard.holds(open), true);
  const asked = guard.ask(made);
  assert.equal(guard.holds(open), false);
  await new Promise((resolve) => setTimeout(resolve, 5));
  answer(null);
  assert.equal(await asked, true);
  assert.equal(guard.holds(open), true);
});

test("nothing is held while quitting, restarting the engine, or before a frame is attached", () => {
  const guard = new QuitGuard();
  assert.equal(guard.holds({ ...open, quitting: true }), false);
  assert.equal(guard.holds({ ...open, restarting: true }), false);
  assert.equal(guard.holds({ ...open, attached: false }), false);
});
