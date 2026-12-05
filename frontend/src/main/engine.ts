// Starting the engine and talking to it from the main process (FRONTEND 3, DISTRIBUTION 7).

import { type ChildProcess, spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import net from "node:net";
import os from "node:os";
import path from "node:path";

const MAX_SOCKET_PATH = 100;

/** A short, private path for this app instance's engine socket. */
export function socketPath(): string {
  const uid = typeof process.getuid === "function" ? process.getuid() : 0;
  const candidates = [path.join(os.tmpdir(), `rig-${uid}`), `/tmp/rig-${uid}`];
  for (const dir of candidates) {
    const candidate = path.join(dir, `app-${process.pid}.sock`);
    if (Buffer.byteLength(candidate) > MAX_SOCKET_PATH) continue;
    try {
      mkdirSync(dir, { recursive: true, mode: 0o700 });
      return candidate;
    } catch {
      continue;
    }
  }
  throw new Error("no usable directory for the engine socket");
}

export interface Engine {
  process: ChildProcess;
  socketPath: string;
  /**
   * The socket's token, which each connection presents first (ENGINE 4.1).
   * It stays in the main process: no renderer and no child process is given it.
   */
  token: string;
  /** The last of what the engine wrote to its standard error. */
  log: () => string;
}

/**
 * The token on the line that the engine prints when its socket is ready,
 * `RIG-LISTENING <path> <token>`, or null while OUT has no such whole line.
 * The path may have spaces in it and the token has none, so the token is
 * what follows the last space.
 */
export function listeningToken(out: string): string | null {
  const lines = out.split("\n");
  // What follows the last newline is a line that has not all arrived.
  for (const line of lines.slice(0, -1)) {
    const words = line.replace(/\r$/, "").split(" ");
    const token = words[words.length - 1];
    if (words[0] === "RIG-LISTENING" && words.length >= 3 && token) return token;
  }
  return null;
}

/** The first line of a connection: it presents the socket's token (ENGINE 4.1). */
export function tokenLine(token: string): string {
  return `RIG-TOKEN ${token}`;
}

/** Start the engine as a child and resolve once it is listening. */
export function startEngine(python: string, cwd: string, env: Record<string, string> = {}): Promise<Engine> {
  const sock = socketPath();
  const child = spawn(python, ["-m", "rig", "--listen", sock, "--exit-with-parent"], {
    cwd,
    env: { ...process.env, ...env },
    stdio: ["ignore", "pipe", "pipe"],
  });
  return new Promise((resolve, reject) => {
    let out = "";
    let err = "";
    let listening = false;
    child.stdout?.on("data", (chunk: Buffer) => {
      if (listening) return;
      out += chunk.toString();
      const token = listeningToken(out);
      if (token === null) return;
      listening = true;
      out = "";
      resolve({ process: child, socketPath: sock, token, log: () => err });
    });
    child.stderr?.on("data", (chunk: Buffer) => {
      err = (err + chunk.toString()).slice(-24000);
    });
    child.on("error", reject);
    child.on("exit", (code) => reject(new Error(`the engine exited (${code}) before listening\n${err}`)));
  });
}

/** A socket carrying newline-delimited messages.  It presents TOKEN before any of them. */
export class LineSocket {
  private socket: net.Socket;
  private buffer = "";
  closed = false;
  onLine: (line: string) => void = () => {};
  onClose: () => void = () => {};

  constructor(sock: string, token: string) {
    this.socket = net.createConnection(sock);
    this.socket.setEncoding("utf8");
    // Written before the connection is made, so it is sent first.
    this.socket.write(tokenLine(token) + "\n");
    this.socket.on("data", (chunk: string) => {
      this.buffer += chunk;
      let newline: number;
      while ((newline = this.buffer.indexOf("\n")) >= 0) {
        const line = this.buffer.slice(0, newline);
        this.buffer = this.buffer.slice(newline + 1);
        if (line.length > 0) this.onLine(line);
      }
    });
    const done = () => {
      if (this.closed) return;
      this.closed = true;
      this.onClose();
    };
    this.socket.on("close", done);
    this.socket.on("error", done);
  }

  write(line: string): void {
    if (!this.closed) this.socket.write(line + "\n");
  }

  destroy(): void {
    this.socket.destroy();
  }
}

/** The main process's own connection, for the few things it asks the engine itself. */
export class Control {
  private socket: LineSocket;
  private nextId = 1;
  private pending = new Map<number, { resolve: (v: unknown) => void; reject: (e: Error) => void }>();

  constructor(sock: string, token: string) {
    this.socket = new LineSocket(sock, token);
    this.socket.onLine = (line) => {
      const msg = JSON.parse(line) as { id?: number; result?: unknown; error?: { message?: string } };
      if (typeof msg.id !== "number") return;
      const waiting = this.pending.get(msg.id);
      if (!waiting) return;
      this.pending.delete(msg.id);
      if (msg.error) waiting.reject(new Error(msg.error.message ?? "error"));
      else waiting.resolve(msg.result);
    };
    this.socket.onClose = () => {
      for (const { reject } of this.pending.values()) reject(new Error("the engine connection closed"));
      this.pending.clear();
    };
  }

  call(method: string, ...params: unknown[]): Promise<unknown> {
    const id = this.nextId++;
    const promise = new Promise<unknown>((resolve, reject) => this.pending.set(id, { resolve, reject }));
    this.socket.write(JSON.stringify({ jsonrpc: "2.0", id, method, params }));
    return promise;
  }

  notify(method: string, ...params: unknown[]): void {
    this.socket.write(JSON.stringify({ jsonrpc: "2.0", method, params }));
  }

  eval(source: string): Promise<unknown> {
    return this.call("engine.eval", source);
  }
}
