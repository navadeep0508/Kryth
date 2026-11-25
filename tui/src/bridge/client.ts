import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import path from "node:path";
import type { BridgeEvent, CommandRequest } from "../protocol/types.ts";

export interface BridgeClientOptions {
  pythonPath?: string;
  repoRoot?: string;
  cwd?: string;
  resume?: string;
  upgradeNotice?: string;
  wsUrl?: string;
  serviceToken?: string;
}

type EventListener = (event: BridgeEvent) => void;
type ExitListener = (code: number | null, signal: string | null) => void;

export class KrythBridgeClient {
  private proc: ChildProcessWithoutNullStreams | null = null;
  private ws: WebSocket | null = null;
  private listeners = new Set<EventListener>();
  private exitListeners = new Set<ExitListener>();
  private pending = new Map<
    string,
    { resolve: (ev: BridgeEvent) => void; reject: (err: Error) => void }
  >();
  private buffer = "";
  private nextId = 1;
  private closed = false;
  public lastSeq = 0;

  constructor(private readonly options: BridgeClientOptions = {}) {}

  onEvent(listener: EventListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  onExit(listener: ExitListener): () => void {
    this.exitListeners.add(listener);
    return () => {
      this.exitListeners.delete(listener);
    };
  }

  async connect(): Promise<void> {
    this.closed = false;
    if (this.options.wsUrl) {
      await this.connectWebSocket(this.options.wsUrl);
      return;
    }
    this.spawnStdio();
  }

  async reconnectWebSocket(): Promise<void> {
    if (!this.options.wsUrl) {
      throw new Error("reconnectWebSocket is only valid in WebSocket mode.");
    }
    await this.connectWebSocket(this.options.wsUrl);
    const res = await this.request("reconnect", { last_seq: this.lastSeq });
    const missed = ((res.data?.data as Record<string, unknown>)?.missed_events ||
      []) as BridgeEvent[];
    for (const ev of missed) {
      this.dispatchEvent(ev);
    }
  }

  private spawnStdio(): void {
    const python =
      this.options.pythonPath || process.env.KRYTH_PYTHON || "python";
    const repoRoot =
      this.options.repoRoot ||
      process.env.KRYTH_REPO_ROOT ||
      path.resolve(import.meta.dir, "..", "..", "..");

    const args = ["-u", "-m", "kryth.bridge", "--stdio"];
    if (this.options.cwd) {
      args.push("--cwd", this.options.cwd);
    }
    if (this.options.resume) {
      args.push("--resume", this.options.resume);
    }
    if (this.options.upgradeNotice) {
      args.push("--upgrade-notice", this.options.upgradeNotice);
    }

    const env = {
      ...process.env,
      PYTHONIOENCODING: "utf-8",
      PYTHONUTF8: "1",
      PYTHONUNBUFFERED: "1",
      PYTHONPATH: process.env.PYTHONPATH
        ? `${repoRoot}${path.delimiter}${process.env.PYTHONPATH}`
        : repoRoot,
    };

    const proc = spawn(python, args, {
      cwd: this.options.cwd || repoRoot,
      env,
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    });
    this.proc = proc;

    proc.stdout.setEncoding("utf8");
    proc.stdout.on("data", (chunk: string) => {
      this.buffer += chunk;
      let idx = this.buffer.indexOf("\n");
      while (idx !== -1) {
        const line = this.buffer.slice(0, idx).trim();
        this.buffer = this.buffer.slice(idx + 1);
        if (line) {
          this.dispatchRawLine(line);
        }
        idx = this.buffer.indexOf("\n");
      }
    });

    proc.stderr.setEncoding("utf8");
    proc.stderr.on("data", (chunk: string) => {
      const text = chunk.trim();
      if (!text) return;
      this.emitSynthetic("notice", {
        level: "warning",
        message: `[bridge] ${text}`,
      });
    });

    proc.on("exit", (code, signal) => {
      this.closed = true;
      for (const entry of this.pending.values()) {
        entry.reject(new Error(`Bridge exited (code=${code ?? "null"})`));
      }
      this.pending.clear();
      for (const listener of this.exitListeners) {
        listener(code, signal);
      }
    });

    proc.on("error", (err) => {
      this.emitSynthetic("notice", {
        level: "error",
        message: `Failed to start Python bridge: ${err.message}`,
      });
    });
  }

  private connectWebSocket(rawUrl: string): Promise<void> {
    return new Promise((resolve, reject) => {
      let targetUrl = rawUrl;
      const token = this.options.serviceToken || process.env.KRYTH_SERVICE_TOKEN;
      if (token && !targetUrl.includes("token=")) {
        const sep = targetUrl.includes("?") ? "&" : "?";
        targetUrl = `${targetUrl}${sep}token=${encodeURIComponent(token)}`;
      }
      const ws = new WebSocket(targetUrl);
      this.ws = ws;
      ws.addEventListener("open", () => resolve());
      ws.addEventListener("message", (msg) => {
        if (typeof msg.data === "string") {
          this.dispatchRawLine(msg.data);
        }
      });
      ws.addEventListener("error", () => {
        reject(new Error(`WebSocket error connecting to ${rawUrl}`));
      });
      ws.addEventListener("close", () => {
        this.closed = true;
        for (const listener of this.exitListeners) {
          listener(0, null);
        }
      });
    });
  }

  private emitSynthetic(type: string, data: Record<string, unknown>): void {
    const ev: BridgeEvent = {
      protocol: "1.0",
      type,
      seq: 0,
      timestamp: new Date().toISOString(),
      data,
    };
    for (const listener of this.listeners) {
      listener(ev);
    }
  }

  private dispatchRawLine(line: string): void {
    let parsed: BridgeEvent;
    try {
      parsed = JSON.parse(line) as BridgeEvent;
    } catch {
      return;
    }
    this.dispatchEvent(parsed);
  }

  private dispatchEvent(parsed: BridgeEvent): void {
    if (typeof parsed.seq === "number" && parsed.seq > this.lastSeq) {
      this.lastSeq = parsed.seq;
    }

    if (parsed.request_id && this.pending.has(parsed.request_id)) {
      const entry = this.pending.get(parsed.request_id)!;
      this.pending.delete(parsed.request_id);
      entry.resolve(parsed);
    }

    for (const listener of this.listeners) {
      listener(parsed);
    }
  }

  send(type: string, payload: Record<string, unknown> = {}): string {
    const id = `req-${this.nextId++}`;
    const cmd: CommandRequest = { protocol: "1.0", id, type, payload };
    const line = JSON.stringify(cmd);
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(line);
    } else if (this.proc && !this.proc.killed && this.proc.stdin.writable) {
      this.proc.stdin.write(line + "\n");
    }
    return id;
  }

  request(
    type: string,
    payload: Record<string, unknown> = {},
    timeoutMs = 25000,
  ): Promise<BridgeEvent> {
    return new Promise((resolve, reject) => {
      if (this.closed) {
        reject(new Error("Bridge is closed."));
        return;
      }
      const id = this.send(type, payload);
      const timer = setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`Bridge request '${type}' timed out.`));
        }
      }, timeoutMs);
      this.pending.set(id, {
        resolve: (ev) => {
          clearTimeout(timer);
          resolve(ev);
        },
        reject: (err) => {
          clearTimeout(timer);
          reject(err);
        },
      });
    });
  }

  async shutdown(): Promise<void> {
    if (this.closed) return;
    try {
      await this.request("shutdown", {}, 2500);
    } catch {
      // Fall through to clean termination
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
    const proc = this.proc;
    if (proc && !proc.killed) {
      await new Promise<void>((resolve) => {
        const done = () => {
          clearTimeout(killTimer);
          resolve();
        };
        proc.once("exit", done);
        try {
          proc.stdin.end();
        } catch {
          // ignore
        }
        const killTimer = setTimeout(() => {
          if (!proc.killed) {
            try {
              proc.kill();
            } catch {
              // ignore
            }
          }
          resolve();
        }, 1200);
      });
    }
    this.closed = true;
  }
}
