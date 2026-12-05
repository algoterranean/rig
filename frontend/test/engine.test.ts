import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { Control, listeningToken, tokenLine } from "../src/main/engine.ts";

test("the token is what follows the last space of the line that says the engine is listening", () => {
  assert.equal(listeningToken("RIG-LISTENING /tmp/rig-501/app-1.sock abc\n"), "abc");
  assert.equal(listeningToken("RIG-LISTENING /tmp/a directory/app-1.sock abc\r\n"), "abc");
  assert.equal(listeningToken("a warning\nRIG-LISTENING /tmp/x.sock abc\nmore\n"), "abc");
});

test("a line that has not all arrived has no token yet", () => {
  assert.equal(listeningToken(""), null);
  assert.equal(listeningToken("RIG-LISTENING /tmp/rig-501/app-1.sock ab"), null);
  assert.equal(listeningToken("RIG-LISTENING /tmp/a directory/app-1.sock"), null);
});

test("a line with no token, or another line, has no token", () => {
  assert.equal(listeningToken("RIG-LISTENING /tmp/x.sock\n"), null);
  assert.equal(listeningToken("RIG-LISTENING /tmp/x.sock \n"), null);
  assert.equal(listeningToken("Traceback (most recent call last):\n"), null);
});

test("a connection presents the token before its first message", async () => {
  const dir = mkdtempSync(path.join(os.tmpdir(), "rig-"));
  const sock = path.join(dir, "s");
  const received = new Promise<string>((resolve) => {
    const server = net.createServer((conn) => {
      let got = "";
      conn.setEncoding("utf8");
      conn.on("data", (chunk: string) => {
        got += chunk;
        if (got.split("\n").length > 2) {
          conn.destroy();
          server.close();
          resolve(got);
        }
      });
    });
    server.listen(sock, () => {
      const control = new Control(sock, "the-token");
      control.notify("engine.exit");
    });
  });
  try {
    const lines = (await received).split("\n");
    assert.equal(lines[0], tokenLine("the-token"));
    assert.equal(lines[0], "RIG-TOKEN the-token");
    assert.deepEqual(JSON.parse(lines[1] ?? ""), { jsonrpc: "2.0", method: "engine.exit", params: [] });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});
