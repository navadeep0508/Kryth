/**
 * krythClient — Typed KRYTH Frontend Service Layer connecting directly to:
 * 1. `kryth-bridge` Python runtime (Tauri Channel / authenticated loopback WS)
 * 2. `src-tauri` Rust native shell (Workspace, Git, Worktrees, ConPTY Terminal,
 *    WebView2 + CDP + DOM Selector Browser, OS dialogs & clipboard)
 */

import { Channel, invoke } from "@tauri-apps/api/core";
import { markStartupMilestone } from "./startupTrace";
import { open as openDialog } from "@tauri-apps/plugin-dialog";
import { normalizeProjectPath } from "../lib/utils";
import type {
  BridgeEvent,
  BrowserExtensionStatusData,
  BrowserTarget,
  SessionReadyData,
  ToolCallCompleteData,
  ToolCallStartData,
  UserInputRequestData,
} from "../types/kryth-bridge";

export interface KrythBridgeStatus {
  running: boolean;
  pid: number | null;
  discovery: {
    port: number;
    cwd?: string | null;
    workspace_root?: string | null;
    status?: string | null;
  } | null;
}

export interface KrythCommandResult<T = Record<string, unknown>> {
  command: string;
  ok: boolean;
  message?: string;
  data?: T;
}

export interface KrythSessionSummary {
  session_id: string;
  short_id?: string;
  title?: string;
  cwd?: string;
  updated_at?: string;
  created_at?: string;
  message_count?: number;
}

export interface KrythCheckpoint {
  id: string;
  label?: string;
  turn?: number;
  message_count?: number;
  created_at?: string;
  auto?: boolean;
}

export interface KrythMcpServer {
  id?: string;
  kind?: "mcp";
  source?: "builtin" | "global" | "workspace";
  slug?: string;
  name: string;
  description?: string;
  enabled: boolean;
  transport: string;
  command?: string | null;
  args?: string[];
  url?: string | null;
  status: string;
  raw_status?: string;
  tools: number;
  connected?: boolean;
  error?: string | null;
  last_error?: string | null;
  auth_required?: boolean;
  auth_type?: string | null;
  authenticated?: boolean;
  env_keys?: string[];
  cached?: boolean;
}

export interface KrythSkillItem {
  id?: string;
  kind?: "skill";
  source?: "builtin" | "global" | "workspace";
  slug?: string;
  name: string;
  description?: string;
  scope: "project" | "global" | "builtin";
  enabled: boolean;
  status?: "ready" | "disabled" | "error";
  error?: string | null;
  path: string;
  author?: string | null;
  version?: string | null;
  license?: string | null;
  base_dir?: string;
}

export interface KrythMemoryItem {
  id: number;
  text: string;
  tags?: string | null;
  created_at: number;
  score?: number;
}

export interface KrythProviderInfo {
  id?: string;
  name: string;
  type?: string;
  protocol?: string;
  base_url: string;
  configured?: boolean;
  active?: boolean;
  models?: Array<string | KrythProviderModel>;
  status?: "connected" | "env" | "disconnected" | "untested" | "error";
  connected?: boolean;
  /** True only when a real credential is stored (keyring, env or project). */
  hasKey?: boolean;
  /** Last real `provider.testConnection` / `provider.saveKey` probe outcome. */
  connection?: {
    ok: boolean;
    error?: string | null;
    latency_ms?: number | null;
    model_count?: number | null;
    tested_at?: number | null;
  } | null;
  key_source?: "saved" | "env" | "project" | "none";
  key_source_label?: string;
  masked_api_key?: string;
  active_model?: string;
  env_var?: string | null;
  get_api_key_url?: string | null;
  has_free_tier?: boolean;
  is_local?: boolean;
  enabled?: boolean;
  auto_enable_new?: boolean;
  enabled_model_count?: number;
  is_custom?: boolean;
  providerModels?: KrythProviderModel[];
}

export interface KrythConfigData {
  model?: string;
  provider?: string;
  active_provider?: string;
  active_model?: string;
  base_url?: string;
  api_base?: string;
  masked_api_key?: string;
  [key: string]: unknown;
}

export interface KrythProviderModel {
  model_id: string;
  name: string;
  context_limit?: number | null;
  output_limit?: number | null;
  modalities?: string[];
  supports_tools?: boolean;
  is_free?: boolean;
  enabled: boolean;
  custom?: boolean;
  source?: string;
}

export interface KrythBrowserTabInfo {
  tab_id: string;
  url: string;
  title: string;
  incognito: boolean;
  active: boolean;
}

export interface KrythBrowserActionResult {
  ok: boolean;
  tab_id?: string | null;
  url?: string | null;
  title?: string | null;
  snapshot?: string | null;
  text?: string | null;
  error?: string | null;
  url_changed?: boolean | null;
  dom_mutated?: boolean | null;
  active_modal?: string | null;
  scroll_position?: number | null;
  console_errors?: string[] | null;
  ready_state?: string | null;
  viewport_width?: number | null;
  viewport_height?: number | null;
  headings?: string[] | null;
  landmarks?: string[] | null;
  inaccessible_frames?: number | null;
  outcome?: string | null;
  navigation_observed?: boolean | null;
  screenshot_path?: string | null;
  screenshot_width?: number | null;
  screenshot_height?: number | null;
  screenshot_bytes?: number | null;
}

export interface KrythFileEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size?: number | null;
}

export interface KrythAttachmentInfo {
  id: string;
  name: string;
  mimeType: string;
  sizeBytes: number;
  checksum: string;
}

export interface KrythPickError {
  name: string;
  error: string;
}

export interface KrythPickFilesResult {
  attachments: KrythAttachmentInfo[];
  errors: KrythPickError[];
}

export interface KrythAttachmentValidation {
  valid: boolean;
  error?: string | null;
}

export interface KrythFileChunk {
  offset: number;
  dataBase64: string;
  bytesRead: number;
  eof: boolean;
}

export interface KrythStagedAttachment {
  id: string;
  name: string;
  mimeType: string;
  sizeBytes: number;
}

export interface KrythSearchMatch {
  path: string;
  line: number;
  text: string;
}

export interface KrythGitStatusSummary {
  branch?: string | null;
  ahead?: number;
  behind?: number;
  staged?: Array<{ path: string; status: string }>;
  unstaged?: Array<{ path: string; status: string }>;
  untracked?: string[];
  modified?: string[];
}

type PendingRequest = {
  resolve: (result: KrythCommandResult) => void;
  reject: (error: Error) => void;
  timer: ReturnType<typeof setTimeout>;
};

export type KrythEventListener = (event: BridgeEvent) => void;

export function isTauriEnvironment(): boolean {
  return (
    typeof window !== "undefined" &&
    ("__TAURI_INTERNALS__" in window || "__TAURI__" in window)
  );
}

/**
 * The single project picker used by every "choose project" entry point
 * (onboarding, nav rail, home screen, composer chip).
 *
 * Opens the native folder dialog and returns the normalized absolute path, or
 * `null` when the user cancels. Throws outside the desktop app so callers
 * surface the reason instead of silently doing nothing.
 */
export async function pickProjectFolder(defaultPath?: string): Promise<string | null> {
  if (!isTauriEnvironment()) {
    throw new Error("Folder picking requires the desktop app.");
  }
  const selected = await openDialog({
    directory: true,
    multiple: false,
    defaultPath: defaultPath || undefined,
  });
  const raw = typeof selected === "string" ? selected : null;
  return raw ? normalizeProjectPath(raw) : null;
}

/**
 * Normalize KRYTH tool names into canonical UI tool categories.
 */
export function mapKrythToolToKind(toolName: string): string {
  const normalized = toolName.trim().toLowerCase();
  if (
    normalized === "bash" ||
    normalized === "shell" ||
    normalized.startsWith("terminal_")
  ) {
    return "bash";
  }
  if (normalized === "read_file" || normalized === "read") return "read";
  if (normalized === "write_file" || normalized === "write" || normalized === "multi_write") {
    return "write";
  }
  if (normalized === "edit" || normalized === "edit_file") return "edit";
  if (normalized === "apply_patch") return "apply_patch";
  if (normalized === "glob") return "glob";
  if (normalized === "grep" || normalized === "list_directories") return "grep";
  if (normalized.startsWith("lsp") || normalized === "diagnostics") return "lsp";
  if (normalized === "web_fetch" || normalized === "webfetch") return "webfetch";
  if (normalized === "web_search" || normalized === "websearch") return "websearch";
  if (normalized === "plan" || normalized === "todowrite" || normalized === "update_artifact") {
    return "todowrite";
  }
  if (normalized === "ask_user" || normalized === "question" || normalized === "request_plan_review") {
    return "question";
  }
  if (normalized.startsWith("skill")) return "skill";
  if (normalized === "subagent" || normalized === "subagents" || normalized === "task") {
    return "task";
  }
  if (normalized.includes("browser")) return "browser";
  return normalized;
}

class KrythBridgeClientImpl {
  private ws: WebSocket | null = null;
  private nativeChannel: Channel<Record<string, unknown>> | null = null;
  private nativeConnected = false;
  private listeners = new Set<KrythEventListener>();
  private pending = new Map<string, PendingRequest>();
  private reqCounter = 0;
  private lastSeq = 0;
  private serviceEpoch: string | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private closed = false;
  private port = 0;
  private token = "";
  private connectPromise: Promise<void> | null = null;

  get isConnected(): boolean {
    return isTauriEnvironment()
      ? this.nativeConnected
      : this.ws?.readyState === WebSocket.OPEN;
  }

  get currentSeq(): number {
    return this.lastSeq;
  }

  get currentEpoch(): string | null {
    return this.serviceEpoch;
  }

  subscribe(listener: KrythEventListener): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  private emitEvent(event: BridgeEvent): void {
    if (typeof event.seq === "number" && event.seq > this.lastSeq) {
      this.lastSeq = event.seq;
    }
    if (event.type === "session_ready" || event.type === "state_snapshot") {
      const epoch = event.data?.service_epoch;
      if (typeof epoch === "string" && epoch) {
        this.serviceEpoch = epoch;
      }
    }
    if (event.type === "command_result" && event.request_id) {
      const req = this.pending.get(event.request_id);
      if (req) {
        this.pending.delete(event.request_id);
        clearTimeout(req.timer);
        const data = (event.data ?? {}) as Record<string, unknown>;
        req.resolve({
          command: String(data.command ?? ""),
          ok: Boolean(data.ok),
          message: typeof data.message === "string" ? data.message : undefined,
          data: (data.data as Record<string, unknown> | undefined) ?? data,
        });
      }
    }
    // Some commands (for example get_state) answer with a typed event instead of
    // a command_result frame. Resolve the matching pending request from that event.
    if (event.request_id) {
      const req = this.pending.get(event.request_id);
      if (req) {
        this.pending.delete(event.request_id);
        clearTimeout(req.timer);
        const data = (event.data ?? {}) as Record<string, unknown>;
        req.resolve({
          command: event.type,
          ok: true,
          data,
        });
      }
    }
    for (const listener of this.listeners) {
      try {
        listener(event);
      } catch {
        // Isolate listener failures
      }
    }
  }

  async connect(options?: { port?: number; token?: string; cwd?: string }): Promise<void> {
    if (this.connectPromise) return this.connectPromise;
    this.closed = false;
    this.connectPromise = this._doConnect(options).finally(() => {
      this.connectPromise = null;
    });
    return this.connectPromise;
  }

  private async resolveDefaultWorkspace(): Promise<string> {
    if (!isTauriEnvironment()) return "";
    try {
      const resolved = await invoke<string>("get_default_workspace");
      if (typeof resolved === "string" && resolved.trim()) {
        return resolved.trim();
      }
    } catch {
      // Fall through to bridge discovery metadata.
    }
    try {
      const status = await invoke<KrythBridgeStatus>("get_bridge_status");
      const discovered = status.discovery?.cwd ?? status.discovery?.workspace_root;
      if (typeof discovered === "string" && discovered.trim()) {
        return discovered.trim();
      }
    } catch {
      // No fallback available.
    }
    return "";
  }

  async getDefaultWorkspace(): Promise<string> {
    return this.resolveDefaultWorkspace();
  }

  private async _doConnect(options?: { port?: number; token?: string; cwd?: string }): Promise<void> {
    if (isTauriEnvironment()) {
      let cwd = (options?.cwd ?? "").trim();
      if (!cwd) {
        cwd = await this.resolveDefaultWorkspace();
      }
      const status = await invoke<KrythBridgeStatus>("get_bridge_status");
      if (!status.running) {
        const started = await invoke<KrythBridgeStatus["discovery"]>("start_bridge", { cwd });
        if (started?.port) {
          this.port = started.port;
        }
      } else if (status.discovery?.port) {
        this.port = status.discovery.port;
      }
      const channel = new Channel<Record<string, unknown>>();
      this.nativeChannel = channel;
      channel.onmessage = (msg) => {
        if (this.closed || this.nativeChannel !== channel) return;
        if (msg.kind === "event" && msg.event) {
          this.emitEvent(msg.event as BridgeEvent);
        } else if (msg.kind === "disconnected") {
          this.nativeConnected = false;
          this.scheduleReconnect();
        }
      };
      await invoke("bridge_connect", { events: channel });
      markStartupMilestone("ws_connected");
      this.nativeConnected = true;
      await this.initialize();
      markStartupMilestone("session_ready");
      return;
    }

    const searchParams =
      typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
    const queryPort = searchParams ? Number(searchParams.get("port") || 0) : 0;
    const queryToken = searchParams ? (searchParams.get("token") || "").trim() : "";
    const port = options?.port || this.port || (Number.isFinite(queryPort) ? queryPort : 0);
    const token = options?.token || this.token || queryToken;
    if (!port || !token) {
      throw new Error("KRYTH bridge port and token are required outside Tauri.");
    }
    this.port = port;
    this.token = token;

    await new Promise<void>((resolve, reject) => {
      const ws = new WebSocket(`ws://127.0.0.1:${port}/ws`);
      this.ws = ws;
      const timer = setTimeout(() => {
        ws.close();
        reject(new Error("Timed out connecting to kryth-bridge WebSocket"));
      }, 10_000);

      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token }));
        clearTimeout(timer);
        resolve();
      };
      ws.onmessage = (ev) => {
        try {
          const parsed = JSON.parse(String(ev.data)) as BridgeEvent;
          this.emitEvent(parsed);
        } catch {
          // Ignore malformed frame
        }
      };
      ws.onclose = () => {
        clearTimeout(timer);
        if (!this.closed) {
          this.scheduleReconnect();
        }
      };
      ws.onerror = () => {
        clearTimeout(timer);
        reject(new Error("WebSocket error connecting to kryth-bridge"));
      };
    });

    if (this.serviceEpoch && this.lastSeq > 0) {
      await this.reconnect(this.lastSeq, this.serviceEpoch);
    } else {
      await this.initialize();
    }
  }

  async restartNativeBridge(cwd?: string): Promise<void> {
    if (!isTauriEnvironment()) {
      await this.connect({ cwd });
      return;
    }
    let target = (cwd ?? "").trim();
    if (!target) {
      target = await this.resolveDefaultWorkspace();
    }
    await invoke("restart_bridge", { cwd: target });
    this.nativeConnected = false;
    this.closed = false;
    await this.connect({ cwd: target });
  }

  private scheduleReconnect(): void {
    if (this.closed || this.reconnectTimer) return;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      void this.connect().catch(() => {
        this.scheduleReconnect();
      });
    }, 1500);
  }

  disconnect(): void {
    this.closed = true;
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (isTauriEnvironment() && this.nativeConnected) {
      this.nativeConnected = false;
      void invoke("bridge_disconnect").catch(() => {});
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  }

  async send<T = Record<string, unknown>>(
    type: string,
    payload: Record<string, unknown> = {},
    timeoutMs = 30_000,
  ): Promise<KrythCommandResult<T>> {
    const id = `req_${++this.reqCounter}_${Date.now()}`;
    const command = { protocol: "1.0", type, payload, id };

    const resultPromise = new Promise<KrythCommandResult<T>>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`Bridge command '${type}' timed out after ${timeoutMs}ms`));
      }, timeoutMs);
      this.pending.set(id, {
        resolve: resolve as (r: KrythCommandResult) => void,
        reject,
        timer,
      });
    });

    if (isTauriEnvironment()) {
      await invoke("bridge_send", { request: command });
    } else if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(command));
    } else {
      const pending = this.pending.get(id);
      if (pending) {
        clearTimeout(pending.timer);
        this.pending.delete(id);
      }
      throw new Error(`Cannot send '${type}': kryth-bridge is not connected`);
    }

    return resultPromise;
  }

  // ── Managed Patchright browser ─────────────────────────────────────────────
  browserAction(action: string, params: Record<string, unknown> = {}, timeoutMs = 30_000) {
    return this.send<KrythBrowserActionResult>("browser_action", { action, ...params }, timeoutMs);
  }

  // ── Native browser commands (Tauri IPC → Rust CDP → shared Edge) ───────────
  // Rust owns the single Edge instance: these commands drive the same window
  // the user sees (and the same one Patchright attaches to).
  async browserCreate(config?: { headless?: boolean; cdpPort?: number; userDataDir?: string }) {
    return invoke<string>("browser_create", { config: config ?? null });
  }

  /** Lazily create (or reuse) the single shared browser and return its CDP endpoint. */
  async browserEnsureReady() {
    return invoke<{
      browser_id: string;
      cdp_ws_url: string;
      active_tab_id?: string | null;
      active_generation?: number;
    }>("browser_ensure_ready");
  }

  /** Real `webSocketDebuggerUrl` of the shared Edge, or null if not started. */
  async browserGetCdpEndpoint(browserId: string) {
    return invoke<string | null>("browser_get_cdp_endpoint", { browserId });
  }

  async browserNavigate(params: { browserId: string; tabId?: string | null; url: string; _generation?: number }) {
    return invoke<{ ok: boolean; url?: string; title?: string; tabId?: string }>(
      "browser_navigate",
      { params },
    );
  }

  async browserListTabs(browserId: string) {
    return invoke<
      Array<{
        tabId: string;
        url: string;
        title: string;
        active: boolean;
        favicon?: string | null;
        seq?: number;
        isLoading?: boolean;
        canGoBack?: boolean;
        canGoForward?: boolean;
      }>
    >("browser_list_tabs", { browserId });
  }

  async browserNewTab(browserId: string, url?: string) {
    return invoke<{ tabId: string; url: string; title: string; active: boolean }>(
      "browser_new_tab",
      { browserId, url: url ?? null },
    );
  }

  async browserCloseTab(browserId: string, tabId: string) {
    return invoke<{ ok: boolean }>("browser_close_tab", {
      browserId,
      tabId,
    });
  }

  async browserSwitchTab(browserId: string, tabId: string) {
    return invoke<{ ok: boolean }>("browser_switch_tab", { browserId, tabId });
  }

  async browserBack(browserId: string, tabId?: string | null, _generation?: number) {
    return invoke<{ ok: boolean; status?: string; action?: string; message?: string; tab_id?: string; error?: string }>(
      "browser_back",
      { browserId, tabId: tabId ?? null, _generation },
    );
  }

  async browserForward(browserId: string, tabId?: string | null, _generation?: number) {
    return invoke<{ ok: boolean; status?: string; action?: string; message?: string; tab_id?: string; error?: string }>(
      "browser_forward",
      { browserId, tabId: tabId ?? null, _generation },
    );
  }

  async browserReload(browserId: string, tabId?: string | null, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_reload", { browserId, tabId: tabId ?? null, _generation });
  }

  async browserStop(browserId: string, tabId?: string | null, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_stop", { browserId, tabId: tabId ?? null, _generation });
  }

  async browserEvaluate(browserId: string, tabId: string | null, script: string, _generation?: number) {
    return invoke<{ ok: boolean; result?: string; text?: string; tab_id?: string; error?: string }>(
      "browser_evaluate",
      { browserId, tabId: tabId ?? null, script, _generation },
    );
  }

  async browserScreenshot(
    browserId: string,
    tabId?: string | null,
    expectedWidth?: number | null,
    expectedHeight?: number | null,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      screenshot?: string;
      screenshot_path?: string;
      screenshot_width?: number;
      screenshot_height?: number;
      screenshot_bytes?: number;
      capture_timestamp_ms?: number;
      viewport_width?: number;
      viewport_height?: number;
      device_pixel_ratio?: number;
      document_width?: number;
      document_height?: number;
      ready_state?: string;
      url?: string;
      title?: string;
      error?: string;
    }>("browser_screenshot", {
      browserId,
      tabId: tabId ?? null,
      expectedWidth: expectedWidth ?? null,
      expectedHeight: expectedHeight ?? null,
      _generation,
    });
  }

  async browserClick(browserId: string, tabId: string | null, selector: string, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_click", { browserId, tabId: tabId ?? null, selector, _generation });
  }

  async browserType(
    browserId: string,
    tabId: string | null,
    selector: string,
    text: string,
    clear?: boolean,
    _generation?: number,
  ) {
    return invoke<Record<string, unknown> & { ok: boolean; error?: string; code?: string; value?: string; verified?: boolean }>(
      "browser_type",
      { browserId, tabId: tabId ?? null, selector, text, clear: clear ?? null, _generation },
    );
  }

  async browserScroll(browserId: string, tabId: string | null, direction: string, amount: number, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_scroll", { browserId, tabId: tabId ?? null, direction, amount, _generation });
  }

  async browserGetContent(browserId: string, tabId?: string | null, _generation?: number) {
    return invoke<{ ok: boolean; content?: string }>("browser_get_content", { browserId, tabId: tabId ?? null, _generation });
  }

  async browserHover(browserId: string, tabId: string | null, selector: string, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_hover", { browserId, tabId: tabId ?? null, selector, _generation });
  }

  async browserDoubleClick(browserId: string, tabId: string | null, selector: string, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_double_click", { browserId, tabId: tabId ?? null, selector, _generation });
  }

  async browserPress(browserId: string, tabId: string | null, key: string, selector?: string | null, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_press", { browserId, tabId: tabId ?? null, key, selector: selector ?? null, _generation });
  }

  async browserWait(browserId: string, tabId: string | null, ms?: number, _generation?: number) {
    return invoke<{ ok: boolean; waited_ms?: number }>("browser_wait", { browserId, tabId: tabId ?? null, ms: ms ?? null, _generation });
  }

  async browserWaitFor(
    browserId: string,
    tabId: string | null,
    text?: string | null,
    selector?: string | null,
    urlContains?: string | null,
    timeoutMs?: number | null,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; matched?: boolean; url?: string; status?: string; code?: string; error?: string; reason?: string; tab_id?: string; timeout_ms?: number }>(
      "browser_wait_for",
      { browserId, tabId: tabId ?? null, text: text ?? null, selector: selector ?? null, urlContains: urlContains ?? null, timeoutMs: timeoutMs ?? null, _generation },
    );
  }

  async browserSelectOption(browserId: string, tabId: string | null, selector: string, value: string, _generation?: number) {
    return invoke<Record<string, unknown> & { ok: boolean; error?: string; code?: string; value?: string; label?: string; verified?: boolean }>(
      "browser_select_option",
      { browserId, tabId: tabId ?? null, selector, value, _generation },
    );
  }

  async browserFocus(browserId: string, tabId: string | null, selector: string, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_focus", { browserId, tabId: tabId ?? null, selector, _generation });
  }

  async browserGetElements(browserId: string, tabId?: string | null, waitForSelector?: string | null, includeShadowDom?: boolean, _generation?: number) {
    return invoke<{ ok: boolean; elements?: unknown }>("browser_get_elements", { browserId, tabId: tabId ?? null, wait_for_selector: waitForSelector, include_shadow_dom: includeShadowDom, _generation });
  }

  async browserGetAccessibilityTree(browserId: string, tabId?: string | null, _generation?: number) {
    return invoke<{ ok: boolean; nodes?: unknown }>("browser_get_accessibility_tree", { browserId, tabId: tabId ?? null, _generation });
  }

  async browserGetComputedStyles(browserId: string, tabId: string | null, script?: string | null, selector?: string | null, _generation?: number) {
    return invoke<{ ok: boolean; text?: string; selector?: string | null; code?: string; error?: string; computed?: unknown }>(
      "browser_get_computed_styles",
      { browserId, tabId: tabId ?? null, script: script ?? null, selector: selector ?? null, _generation },
    );
  }

  async browserElementScreenshot(browserId: string, tabId: string | null, selector: string, _generation?: number) {
    return invoke<{ ok: boolean; screenshot?: string }>("browser_element_screenshot", { browserId, tabId: tabId ?? null, selector, _generation });
  }

  async browserVerify(browserId: string, tabId: string | null, text?: string | null, selector?: string | null, urlContains?: string | null, _generation?: number) {
    return invoke<{ ok: boolean; verified?: boolean; url?: string }>("browser_verify", { browserId, tabId: tabId ?? null, text: text ?? null, selector: selector ?? null, urlContains: urlContains ?? null, _generation });
  }

  async browserResizeViewport(browserId: string, tabId: string | null, width: number, height: number, _generation?: number) {
    return invoke<{ ok: boolean }>("browser_resize_viewport", { browserId, tabId: tabId ?? null, width, height, _generation });
  }

  async browserUploadFileNative(browserId: string, tabId: string | null, selector: string, path: string, _generation?: number) {
    return invoke<{ ok: boolean; error?: string }>("browser_upload_file_native", { browserId, tabId: tabId ?? null, selector, path, _generation });
  }

  /** Activate the native Ask KRYTH DOM picker in the active WebView2 tab. Resolves with the selection envelope or null on cancel. */
  async browserPickerStart(browserId: string, tabId: string | null, _generation?: number) {
    return invoke<unknown>("browser_picker_start", { browserId, tabId: tabId ?? null, _generation });
  }

  /** Deactivate the native Ask KRYTH DOM picker and clean up its overlay. */
  async browserPickerCancel(browserId: string, tabId: string | null, _generation?: number) {
    return invoke<boolean>("browser_picker_cancel", { browserId, tabId: tabId ?? null, _generation });
  }

  /** Switch interaction ownership between "agent" and "user" (Ask KRYTH picker). */
  async browserSetInteractionOwner(browserId: string, tabId: string | null, owner: "agent" | "user") {
    return invoke<{ ok: boolean; owner: string }>("browser_set_interaction_owner", {
      browserId,
      tabId: tabId ?? null,
      owner,
    });
  }

  /** Structured, compact DOM snapshot via window.__krythElements (Shadow DOM + same-origin iframes). */
  async browserSnapshotStructured(browserId: string, tabId?: string | null, _generation?: number) {
    return invoke<{
      ok: boolean;
      tab_id?: string;
      url?: string;
      title?: string;
      state_id?: string;
      generation?: number;
      viewport?: { width: number; height: number; dpr: number; scroll_x: number; scroll_y: number };
      elements?: Array<{
        id: string;
        ref: string;
        tag: string;
        role: string;
        label: string;
        x_norm: number;
        y_norm: number;
        frame_index: number;
      }>;
      frames?: Array<{
        index: number;
        src: string;
        same_origin: boolean;
        needs_vision: boolean;
      }>;
      error?: string;
    }>("browser_snapshot_structured", { browserId, tabId: tabId ?? null, _generation });
  }

  /** Move the blue SVG virtual cursor and dispatch CDP mouseMoved. */
  async browserMouseMove(
    browserId: string,
    tabId: string | null,
    x: number,
    y: number,
    normalized = true,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; px?: number; py?: number; error?: string }>("browser_mouse_move", {
      browserId,
      tabId: tabId ?? null,
      x,
      y,
      normalized,
      _generation,
    });
  }

  /** Move cursor, ripple, and dispatch CDP mousePressed/mouseReleased. */
  async browserMouseClick(
    browserId: string,
    tabId: string | null,
    x: number,
    y: number,
    button = "left",
    clicks = 1,
    normalized = true,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; px?: number; py?: number; error?: string }>("browser_mouse_click", {
      browserId,
      tabId: tabId ?? null,
      x,
      y,
      button,
      clicks,
      normalized,
      _generation,
    });
  }

  /** Dispatch CDP mouseWheel at CSS viewport coordinates. */
  async browserMouseScroll(
    browserId: string,
    tabId: string | null,
    x: number,
    y: number,
    deltaY: number,
    normalized = true,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; error?: string }>("browser_mouse_scroll", {
      browserId,
      tabId: tabId ?? null,
      x,
      y,
      deltaY,
      normalized,
      _generation,
    });
  }

  /** Drag from (x, y) to (x2, y2) with the blue virtual cursor and CDP mouse events. */
  async browserMouseDrag(
    browserId: string,
    tabId: string | null,
    x: number,
    y: number,
    x2: number,
    y2: number,
    steps = 10,
    normalized = true,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; steps?: number; error?: string }>("browser_mouse_drag", {
      browserId,
      tabId: tabId ?? null,
      x,
      y,
      x2,
      y2,
      steps,
      normalized,
      _generation,
    });
  }

  /** Scroll an @eN ref or CSS selector into view and return refreshed coords. */
  async browserScrollTo(
    browserId: string,
    tabId: string | null,
    selector: string,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      px?: number;
      py?: number;
      x_norm?: number;
      y_norm?: number;
      tag?: string;
      code?: string;
      error?: string;
    }>("browser_scroll_to", {
      browserId,
      tabId: tabId ?? null,
      selector,
      _generation,
    });
  }

  /** Wait until page resources and DOM mutations have been quiet for idleMs. */
  async browserWaitNetworkIdle(
    browserId: string,
    tabId: string | null,
    idleMs = 500,
    timeoutMs = 10_000,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      settled?: boolean;
      elapsed_ms?: number;
      ready_state?: string;
      resource_count?: number;
      url?: string;
    }>("browser_wait_network_idle", {
      browserId,
      tabId: tabId ?? null,
      idleMs,
      timeoutMs,
      _generation,
    });
  }

  /** Probe DOM accessibility (extractor, cross-origin iframes, canvas, DOMSnapshot, AX tree). */
  async browserProbeDom(
    browserId: string,
    tabId: string | null,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      tab_id?: string;
      url?: string;
      recommended_mode?: string;
      reason?: string;
      dom_elements?: number;
      cross_origin_iframes?: number;
      canvas_count?: number;
      ax_nodes?: number;
      dom_snapshot_supported?: boolean;
      dom_snapshot_docs?: number;
      dom_error?: string | null;
    }>("browser_probe_dom", {
      browserId,
      tabId: tabId ?? null,
      _generation,
    });
  }

  /** Insert text via CDP Input.insertText into the currently focused element. */
  async browserTypeText(
    browserId: string,
    tabId: string | null,
    text: string,
    submit = false,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; submitted?: boolean; error?: string }>("browser_type_text", {
      browserId,
      tabId: tabId ?? null,
      text,
      submit,
      _generation,
    });
  }

  /** Press a keyboard key via CDP Input.dispatchKeyEvent. */
  async browserPressKey(
    browserId: string,
    tabId: string | null,
    key: string,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; key?: string; error?: string }>("browser_press_key", {
      browserId,
      tabId: tabId ?? null,
      key,
      _generation,
    });
  }

  /** Click a live @eN reference validated against window.__krythElements. */
  async browserClickRef(
    browserId: string,
    tabId: string | null,
    refId: string,
    expectedGen?: number | null,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      ref_id?: string;
      tag?: string;
      label?: string;
      code?: string;
      error?: string;
      px?: number;
      py?: number;
      generation?: number;
    }>("browser_click_ref", {
      browserId,
      tabId: tabId ?? null,
      refId,
      expectedGen: expectedGen ?? null,
      _generation,
    });
  }

  /** Hover a live @eN reference with blue virtual cursor movement. */
  async browserHoverRef(
    browserId: string,
    tabId: string | null,
    refId: string,
    expectedGen?: number | null,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; ref_id?: string; code?: string; error?: string; px?: number; py?: number; generation?: number }>(
      "browser_hover_ref",
      { browserId, tabId: tabId ?? null, refId, expectedGen: expectedGen ?? null, _generation },
    );
  }

  /** Double-click a live @eN reference with blue virtual cursor ripple. */
  async browserDoubleClickRef(
    browserId: string,
    tabId: string | null,
    refId: string,
    expectedGen?: number | null,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; ref_id?: string; code?: string; error?: string; px?: number; py?: number; generation?: number }>(
      "browser_double_click_ref",
      { browserId, tabId: tabId ?? null, refId, expectedGen: expectedGen ?? null, _generation },
    );
  }

  /** Accept or dismiss a blocking JS alert/confirm/prompt dialog. */
  async browserHandleDialog(
    browserId: string,
    tabId: string | null,
    accept: boolean,
    promptText?: string | null,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; accept?: boolean; code?: string; error?: string }>(
      "browser_handle_dialog",
      { browserId, tabId: tabId ?? null, accept, promptText: promptText ?? null, _generation },
    );
  }

  /** Return compact interactive Accessibility nodes (supports closed Shadow DOM). */
  async browserGetAxElements(
    browserId: string,
    tabId: string | null,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      count?: number;
      elements?: Array<{ backend_node_id: number; role: string; name: string }>;
    }>("browser_get_ax_elements", { browserId, tabId: tabId ?? null, _generation });
  }

  /** Click an AX / closed-Shadow-DOM node directly via backendDOMNodeId. */
  async browserClickAxNode(
    browserId: string,
    tabId: string | null,
    backendNodeId: number,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; backend_node_id?: number; px?: number; py?: number; code?: string; error?: string }>(
      "browser_click_ax_node",
      { browserId, tabId: tabId ?? null, backendNodeId, _generation },
    );
  }

  /** List all frames (main, same-origin, cross-origin) via CDP Page.getFrameTree. */
  async browserListFrames(
    browserId: string,
    tabId: string | null,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      count?: number;
      cross_origin_count?: number;
      frames?: Array<{
        frame_id: string;
        parent_id: string | null;
        url: string;
        origin: string;
        is_main: boolean;
        is_cross_origin: boolean;
        depth: number;
      }>;
    }>("browser_list_frames", { browserId, tabId: tabId ?? null, _generation });
  }

  /** Extract interactive DOM elements inside a cross-origin iframe via an isolated world. */
  async browserExtractFrameElements(
    browserId: string,
    tabId: string | null,
    frameId: string,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      frame_id?: string;
      needs_vision?: boolean;
      count?: number;
      elements?: Array<{
        id: string;
        tag: string;
        role: string;
        label: string;
        x_norm: number;
        y_norm: number;
        frame_id: string;
      }>;
      error?: string;
    }>("browser_extract_frame_elements", { browserId, tabId: tabId ?? null, frameId, _generation });
  }

  /** Click an @eN reference inside a cross-origin iframe at offset viewport coordinates. */
  async browserClickFrameRef(
    browserId: string,
    tabId: string | null,
    frameId: string,
    refId: string,
    expectedGen?: number | null,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      frame_id?: string;
      ref_id?: string;
      px?: number;
      py?: number;
      code?: string;
      error?: string;
    }>("browser_click_frame_ref", {
      browserId,
      tabId: tabId ?? null,
      frameId,
      refId,
      expectedGen: expectedGen ?? null,
      _generation,
    });
  }

  /** Get all cookies for the current page (or all if urls empty). */
  async browserGetCookies(
    browserId: string,
    tabId: string | null,
    urls?: string[],
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; cookies?: unknown }>(
      "browser_get_cookies",
      { browserId, tabId: tabId ?? null, urls: urls ?? null, _generation },
    );
  }

  /** Set cookies for the current page. */
  async browserSetCookies(
    browserId: string,
    tabId: string | null,
    cookies: unknown[],
    _generation?: number,
  ) {
    return invoke<{ ok: boolean }>(
      "browser_set_cookies",
      { browserId, tabId: tabId ?? null, cookies, _generation },
    );
  }

  /** Delete specific cookies. */
  async browserDeleteCookies(
    browserId: string,
    tabId: string | null,
    name: string,
    url: string,
    domain?: string,
    path?: string,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean }>(
      "browser_delete_cookies",
      { browserId, tabId: tabId ?? null, name, url, domain: domain ?? null, path: path ?? null, _generation },
    );
  }

  /** Get all DOM storage (localStorage/sessionStorage) items for an origin. */
  async browserGetStorage(
    browserId: string,
    tabId: string | null,
    origin?: string,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean; items?: unknown }>(
      "browser_get_storage",
      { browserId, tabId: tabId ?? null, origin: origin ?? null, _generation },
    );
  }

  /** Set a DOM storage item (localStorage or sessionStorage). */
  async browserSetStorage(
    browserId: string,
    tabId: string | null,
    origin: string,
    key: string,
    value: string,
    isSession = false,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean }>(
      "browser_set_storage",
      { browserId, tabId: tabId ?? null, origin, key, value, isSession, _generation },
    );
  }

  /** Remove a DOM storage item. */
  async browserRemoveStorage(
    browserId: string,
    tabId: string | null,
    origin: string,
    key: string,
    isSession = false,
    _generation?: number,
  ) {
    return invoke<{ ok: boolean }>(
      "browser_remove_storage",
      { browserId, tabId: tabId ?? null, origin, key, isSession, _generation },
    );
  }

  /** Capture JPEG (quality 75, max width 1280) with optional temporary Set-of-Mark badges. */
  async browserScreenshotSom(
    browserId: string,
    tabId?: string | null,
    withSom = true,
    _generation?: number,
  ) {
    return invoke<{
      ok: boolean;
      tab_id?: string;
      format?: string;
      quality?: number;
      screenshot?: string;
      with_som?: boolean;
      som_warning?: string | null;
      mapping?: Record<string, string>;
      viewport?: { width: number; height: number; scale: number };
      generation?: number;
      state_id?: string;
      url?: string;
      title?: string;
      error?: string;
    }>("browser_screenshot_som", {
      browserId,
      tabId: tabId ?? null,
      withSom,
      _generation,
    });
  }

  /**
   * Report the panel surface rectangle (CSS px, viewport-relative) so the
   * native Edge window can be embedded/resized inside it.
   */
  async browserSetSurface(params: {
    browserId: string;
    rect: { x: number; y: number; width: number; height: number };
    visible: boolean;
    force?: boolean;
    scale?: number;
  }) {
    return invoke<void>("browser_set_surface", { params });
  }

  async browserDestroy(browserId: string) {
    return invoke<void>("browser_destroy", { browserId });
  }

  // ── Core Lifecycle & Session ───────────────────────────────────────────────
  initialize() {
    return this.send<SessionReadyData>("initialize", { protocol_version: "1.0" });
  }
  reconnect(lastSeq: number, serviceEpoch?: string | null) {
    return this.send("reconnect", { last_seq: lastSeq, service_epoch: serviceEpoch ?? null });
  }
  getState() {
    return this.send<SessionReadyData>("get_state");
  }
  submitPrompt(message: string, attachments?: unknown[]) {
    return this.send("submit_prompt", { message, attachments: attachments ?? [] });
  }
  sendMessage(message: string, attachments?: unknown[]) {
    return this.send("send_message", { message, attachments: attachments ?? [] });
  }
  // ── Attachments (chunked over the existing authenticated RPC connection) ──
  attachmentBegin(params: {
    attachmentId: string;
    name: string;
    mimeType?: string;
    sizeBytes: number;
    checksum?: string;
  }) {
    return this.send<{ attachment: Record<string, unknown> }>("attachment.begin", {
      attachmentId: params.attachmentId,
      name: params.name,
      mimeType: params.mimeType ?? "",
      sizeBytes: params.sizeBytes,
      checksum: params.checksum ?? null,
    });
  }
  attachmentChunk(params: { attachmentId: string; offset: number; dataBase64: string }) {
    return this.send<Record<string, unknown>>(
      "attachment.chunk",
      {
        attachmentId: params.attachmentId,
        offset: params.offset,
        dataBase64: params.dataBase64,
      },
      60_000,
    );
  }
  attachmentFinish(params: { attachmentId: string; checksum?: string }) {
    return this.send<{ attachment: Record<string, unknown> }>(
      "attachment.finish",
      { attachmentId: params.attachmentId, checksum: params.checksum ?? null },
      60_000,
    );
  }
  attachmentAbort(params: { attachmentId: string }) {
    return this.send<{ attachmentId: string; aborted: boolean }>("attachment.abort", {
      attachmentId: params.attachmentId,
    });
  }
  attachmentRelease(params: { attachmentId: string }) {
    return this.send<{ attachmentId: string; released: boolean }>("attachment.release", {
      attachmentId: params.attachmentId,
    });
  }
  attachmentStatus(params: { attachmentIds?: string[] } = {}) {
    return this.send<{ attachments: Array<Record<string, unknown>> }>("attachment.status", {
      attachmentIds: params.attachmentIds ?? null,
    });
  }
  agentCancel() {
    return this.send("agent_cancel");
  }
  interrupt() {
    return this.send("interrupt");
  }
  setMode(mode: string) {
    return this.send("set_mode", { mode });
  }
  setThinking(enabled: boolean, option?: string) {
    return this.send("set_thinking", { enabled, option: option ?? (enabled ? "on" : "none") });
  }
  setCwd(cwd: string) {
    return this.send("set_cwd", { cwd });
  }

  // ── User Input & Plan Review ───────────────────────────────────
  submitUserInput(requestId: string, value: string | string[], skipped = false) {
    return this.send("submit_user_input", { request_id: requestId, value, skipped });
  }
  respondPlanReview(requestId: string, decision: "approve" | "reject", feedback?: string) {
    return this.send("plan_review_response", { request_id: requestId, decision, feedback });
  }

  // ── Sessions ──────────────────────────────────────────────────────────────
  listSessions(cwd?: string, all?: boolean) {
    const payload: Record<string, unknown> = {};
    if (cwd) payload.cwd = cwd;
    if (all) payload.all = true;
    return this.send<{ sessions: KrythSessionSummary[]; all?: boolean }>("list_sessions", payload);
  }
  getSessionHistory(sessionId: string, limit = 100, offset = 0) {
    return this.send<{
      items?: Array<Record<string, unknown>>;
      messages?: Array<Record<string, unknown>>;
    }>("get_session_history", {
      session_id: sessionId,
      limit,
      offset,
    });
  }
  sessionHistory(sessionId: string, limit = 100, offset = 0) {
    return this.send<{
      items?: Array<Record<string, unknown>>;
      messages?: Array<Record<string, unknown>>;
    }>("session_history", {
      session_id: sessionId,
      limit,
      offset,
    });
  }
  resumeSession(sessionId: string) {
    return this.send("resume_session", { session_id: sessionId });
  }
  switchSession(sessionId: string) {
    return this.send("switch_session", { session_id: sessionId });
  }
  createSession() {
    return this.send("create_session");
  }
  deleteSession(sessionId: string) {
    return this.send("delete_session", { session_id: sessionId });
  }
  clearSession() {
    return this.send("clear_session");
  }
  renameSession(sessionId: string, title: string) {
    return this.send<{ session_id: string; title: string }>("rename_session", {
      session_id: sessionId,
      title,
    });
  }

  // ── Checkpoints & Context ─────────────────────────────────────────────────
  listCheckpoints() {
    return this.send<{ checkpoints: KrythCheckpoint[] }>("list_checkpoints");
  }
  saveCheckpoint(label?: string) {
    return this.send("save_checkpoint", label ? { label } : {});
  }
  rewindCheckpoint(checkpointId: string) {
    return this.send("rewind_checkpoint", { checkpoint_id: checkpointId });
  }
  diffCheckpoint(checkpointId: string) {
    return this.send<{ checkpoint_id: string; commit: string; stat: string; diff: string }>(
      "diff_checkpoint",
      { checkpoint_id: checkpointId },
    );
  }
  compactContext() {
    return this.send("compact_context");
  }

  // ── SQLite FTS5 Persistent Memory ─────────────────────────────────────────
  listMemories(limit = 50) {
    return this.send<{ memories: KrythMemoryItem[] }>("list_memories", { limit });
  }
  searchMemories(query: string, limit = 20) {
    return this.send<{ memories: KrythMemoryItem[] }>("search_memories", { query, limit });
  }
  deleteMemory(id: number) {
    return this.send<{ id: number }>("delete_memory", { id });
  }

  // ── Providers & Models ────────────────────────────────────────────────────
  listProviders() {
    return this.send<{ providers: KrythProviderInfo[] }>("list_providers");
  }
  setProvider(provider: string, config: Record<string, unknown>) {
    return this.send("set_provider", { provider, ...config });
  }
  removeProvider(provider: string) {
    return this.send("remove_provider", { provider });
  }
  fetchModels(provider: string, config?: Record<string, unknown>) {
    return this.send<{ models: string[] }>("fetch_models", { provider, ...(config ?? {}) });
  }
  providerList() {
    return this.send<{ providers: KrythProviderInfo[] }>("provider.list");
  }
  providerSaveKey(providerId: string, apiKey: string, options?: Record<string, unknown>) {
    return this.send<{
      ok: boolean;
      latencyMs: number;
      modelsCount: number;
      models: KrythProviderModel[];
      maskedApiKey?: string;
      error?: string | null;
      statusCode?: number;
    }>("provider.saveKey", { providerId, apiKey, ...(options ?? {}) }, 45_000);
  }
  providerRefreshModels(providerId: string, options?: Record<string, unknown>) {
    return this.send<{ providerId: string; source: string; models: KrythProviderModel[] }>(
      "provider.refreshModels",
      { providerId, ...(options ?? {}) },
    );
  }
  /** Toggle one model on/off; persists immediately in the provider store. */
  providerSetModelEnabled(providerId: string, modelId: string, enabled: boolean) {
    return this.send<{ providerId: string; modelId: string; enabled: boolean }>(
      "provider.setModelEnabled",
      { providerId, modelId, enabled },
    );
  }
  providerToggleProvider(providerId: string, enabled: boolean) {
    return this.send<{ providerId: string; enabled: boolean }>(
      "provider.toggleProvider",
      { providerId, enabled },
    );
  }
  providerSetAutoEnable(providerId: string, enabled: boolean) {
    return this.send<{ providerId: string; enabled: boolean }>(
      "provider.setAutoEnable",
      { providerId, enabled },
    );
  }
  providerAddCustomModel(providerId: string, modelId: string, name: string, options?: Record<string, unknown>) {
    return this.send<{ providerId: string; models: KrythProviderModel[] }>(
      "provider.addCustomModel",
      { providerId, modelId, name, ...(options ?? {}) },
    );
  }
  /** Remove a user-added custom model id (built-ins are only toggled). */
  providerRemoveCustomModel(providerId: string, modelId: string) {
    return this.send<{ providerId: string; modelId: string; models: KrythProviderModel[] }>(
      "provider.removeCustomModel",
      { providerId, modelId },
    );
  }
  /**
   * Real lightweight credential check (GET {baseUrl}/models). `Connected` may
   * only be shown once this resolves ok.
   */
  providerTestConnection(
    providerId: string,
    modelId?: string,
    options?: { baseUrl?: string; protocol?: string; apiKey?: string },
  ) {
    return this.send<{
      ok: boolean;
      providerId: string;
      modelId: string;
      statusCode: number | null;
      latencyMs: number;
      error?: string | null;
      modelCount?: number | null;
      connection?: { ok: boolean; error?: string | null; latencyMs: number; modelCount?: number | null; testedAt: number } | null;
    }>("provider.testConnection", {
      providerId,
      ...(modelId ? { modelId } : {}),
      ...(options?.baseUrl ? { baseUrl: options.baseUrl } : {}),
      ...(options?.protocol ? { protocol: options.protocol } : {}),
      ...(options?.apiKey ? { apiKey: options.apiKey } : {}),
    });
  }
  /** Make providerId + modelId the active chat target; persisted across restarts. */
  providerSetActive(providerId: string, modelId: string, options?: Record<string, unknown>) {
    return this.send<{
      providerId: string;
      modelId: string;
      baseUrl: string;
      persisted: boolean;
    }>("provider.setActive", { providerId, modelId, ...(options ?? {}) }, 45_000);
  }
  setModel(model: string) {
    return this.send("set_model", { model });
  }
  testConnection(provider?: string, config?: Record<string, unknown>) {
    return this.send<{ ok?: boolean; message?: string; latency_seconds?: number }>(
      "test_connection",
      { ...(provider ? { provider } : {}), ...(config ?? {}) },
    );
  }

  // ── MCP Servers ───────────────────────────────────────────────────────────
  listMcp() {
    return this.send<{ clients: KrythMcpServer[]; pool: Record<string, number> }>("list_mcp");
  }
  addMcp(config: {
    name: string;
    transport?: string;
    command?: string;
    args?: string[];
    env?: Record<string, string>;
    url?: string;
    headers?: Record<string, string>;
    enabled?: boolean;
  }) {
    return this.send("add_mcp", config);
  }
  updateMcp(name: string, patch: Record<string, unknown>) {
    return this.send("update_mcp", { name, ...patch });
  }
  removeMcp(name: string) {
    return this.send("remove_mcp", { name });
  }
  toggleMcp(name: string, enabled: boolean) {
    return this.send("toggle_mcp", { name, enabled });
  }
  testMcp(name: string) {
    return this.send("test_mcp", { name });
  }
  connectMcp(name: string) {
    return this.send("connect_mcp", { name });
  }
  disconnectMcp(name: string) {
    return this.send("disconnect_mcp", { name });
  }
  searchMcpCatalog(query?: string, limit?: number, cursor?: string, refresh?: boolean) {
    return this.send("mcp.catalog.search", { query, limit, cursor, refresh });
  }
  refreshMcpCatalog() {
    return this.send("mcp.catalog.refresh", {});
  }

  // ── AgenticSkills ─────────────────────────────────────────────────────────
  listSkills() {
    return this.send<{ skills: KrythSkillItem[]; enabled: boolean }>("list_skills");
  }
  toggleSkill(name: string, enabled: boolean) {
    return this.send("toggle_skill", { name, enabled });
  }
  installSkill(name: string, content: string, scope: "project" | "global" = "project") {
    return this.send("install_skill", { name, content, scope });
  }
  removeSkill(name: string) {
    return this.send("remove_skill", { name });
  }
  reloadSkills() {
    return this.send<{ skills: KrythSkillItem[]; enabled: boolean }>("reload_skills", {});
  }

  // ── Inbuilt Browser Agent ─────────────────────────────────────────────────
  setBrowserMode(mode: string) {
    return this.send("set_browser_mode", { mode });
  }
  setBrowserPaused(paused: boolean) {
    return this.send("set_browser_paused", { paused });
  }
  setBrowserTarget(target: BrowserTarget) {
    return this.send("set_browser_target", { target });
  }
  setBrowserExtensionConfig(config: Record<string, unknown>) {
    return this.send("set_browser_extension_config", config);
  }
  getBrowserExtensionStatus() {
    return this.send<BrowserExtensionStatusData>("get_browser_extension_status");
  }
  cancelBrowserTask(taskId?: string) {
    return this.send("cancel_browser_task", taskId ? { task_id: taskId } : {});
  }
  pauseBrowserTask(taskId?: string) {
    return this.send("pause_browser_task", taskId ? { task_id: taskId } : {});
  }
  resumeBrowserTask(taskId?: string) {
    return this.send("resume_browser_task", taskId ? { task_id: taskId } : {});
  }
  respondBrowserAction(requestId: string, result: Record<string, unknown>) {
    return this.send("browser_action_response", { request_id: requestId, ...result });
  }
  registerBrowserHost(available = true) {
    return this.send<{ available: boolean }>("register_browser_host", { available });
  }

  // ── Config, Stats, Doctor, Tools, Onboarding ──────────────────────────────
  getConfig() {
    return this.send<KrythConfigData>("get_config");
  }
  getStats() {
    return this.send("get_stats");
  }
  getDoctor() {
    return this.send("get_doctor");
  }
  listTools() {
    return this.send("list_tools");
  }
  getOnboardingState() {
    return this.send("get_onboarding_state");
  }
  completeOnboarding() {
    return this.send("complete_onboarding");
  }
}

export const krythClient = new KrythBridgeClientImpl();

/**
 * Native Tauri OS / Workspace / Git / ConPTY Terminal / WebView2 + CDP Browser bindings.
 * Every command name and parameter matches `apps/desktop/src-tauri/src/lib.rs` 1:1.
 */
export const krythNative = {
  // Runtime / bridge lifecycle
  bridgeStatus: () => invoke<KrythBridgeStatus>("get_bridge_status"),
  // Workspace
  getDefaultWorkspace: () => invoke<string>("get_default_workspace"),
  listDir: (workspaceRoot: string, path = ".") =>
    invoke<KrythFileEntry[]>("workspace_list_dir", {
      workspaceRoot,
      dirPath: !path || path === "." ? null : path,
    }),
  readFile: (workspaceRoot: string, filePath: string) =>
    invoke<string>("workspace_read_file", { workspaceRoot, filePath }),
  readFileBase64: (workspaceRoot: string, filePath: string) =>
    invoke<string>("workspace_read_file_base64", { workspaceRoot, filePath }),
  writeFile: (
    workspaceRoot: string,
    filePath: string,
    expectedContent: string,
    content: string,
  ) =>
    invoke("workspace_write_file", {
      workspaceRoot,
      filePath,
      expectedContent,
      content,
    }),
  createFile: (workspaceRoot: string, filePath: string) =>
    invoke<string>("workspace_create_file", { workspaceRoot, filePath }),
  createDir: (workspaceRoot: string, dirPath: string) =>
    invoke<string>("workspace_create_dir", { workspaceRoot, dirPath }),
  renamePath: (workspaceRoot: string, oldPath: string, newPath: string) =>
    invoke("workspace_rename", { workspaceRoot, oldPath, newPath }),
  deletePath: (workspaceRoot: string, targetPath: string) =>
    invoke("workspace_delete", { workspaceRoot, targetPath }),
  searchWorkspace: (workspaceRoot: string, query: string, maxResults = 200) =>
    invoke<KrythSearchMatch[]>("workspace_search", { workspaceRoot, query, maxResults }),
  runTests: (workspaceRoot: string, filter?: string) =>
    invoke("workspace_run_tests", { workspaceRoot, filter: filter ?? null }),

  // Git
  gitStatus: (workspaceRoot: string) =>
    invoke<KrythGitStatusSummary>("git_status", { workspaceRoot }),
  gitDiff: (workspaceRoot: string, filePath?: string, staged = false) =>
    invoke<string>("git_diff", { workspaceRoot, filePath: filePath ?? null, staged }),
  gitStage: (workspaceRoot: string, paths: string[]) =>
    invoke("git_stage", { workspaceRoot, paths }),
  gitUnstage: (workspaceRoot: string, paths: string[]) =>
    invoke("git_unstage", { workspaceRoot, paths }),
  gitCommit: (workspaceRoot: string, message: string) =>
    invoke<string>("git_commit", { workspaceRoot, message }),
  gitDiscard: (workspaceRoot: string, paths: string[]) =>
    invoke("git_discard", { workspaceRoot, paths }),

  // Terminal (ConPTY)
  terminalSpawn: (id: string, cwd: string, shell?: string) =>
    invoke<string>("terminal_spawn", { id, cwd, shell: shell ?? null }),
  terminalWrite: (id: string, data: string) => invoke("terminal_write", { id, data }),
  terminalResize: (id: string, cols: number, rows: number) =>
    invoke("terminal_resize", { id, cols, rows }),
  terminalKill: (id: string) => invoke("terminal_kill", { id }),

  // OS
  copyText: (text: string) => invoke("clipboard_write_text", { text }),
  openExternalUrl: (url: string, browser?: string) =>
    invoke("open_external_url", { url, browser: browser ?? null }),
  openPath: (path: string) => invoke("open_path", { path }),
  // Attachments: native picker without extension/MIME filters.
  pickFiles: async (defaultPath?: string): Promise<KrythPickFilesResult> => {
    if (!isTauriEnvironment()) return { attachments: [], errors: [] };
    return invoke<KrythPickFilesResult>("pick_files", {
      defaultPath: defaultPath || null,
    });
  },
  inspectAttachment: (attachmentId: string) =>
    invoke<KrythAttachmentInfo>("inspect_file", { attachmentId }),
  validateAttachment: (attachmentId: string) =>
    invoke<KrythAttachmentValidation>("validate_file", { attachmentId }),
  getAttachmentMetadata: (attachmentId: string) =>
    invoke<KrythAttachmentInfo>("get_file_metadata", { attachmentId }),
  readAttachmentChunk: (attachmentId: string, offset: number, length: number) =>
    invoke<KrythFileChunk>("read_file_chunk", { attachmentId, offset, length }),
  releaseAttachment: (attachmentId: string) =>
    invoke<boolean>("release_attachment", { attachmentId }),
  stageAttachmentBegin: (
    name: string,
    mimeType: string,
    sizeBytes: number,
    checksum?: string | null,
  ) =>
    invoke<KrythStagedAttachment>("attachment_stage_begin", {
      name,
      mimeType,
      sizeBytes,
      checksum: checksum ?? null,
    }),
  stageAttachmentChunk: (attachmentId: string, offset: number, dataBase64: string) =>
    invoke<number>("attachment_stage_chunk", { attachmentId, offset, dataBase64 }),
  stageAttachmentFinish: (attachmentId: string) =>
    invoke<KrythAttachmentInfo>("attachment_stage_finish", { attachmentId }),
  stageAttachmentAbort: (attachmentId: string) =>
    invoke<boolean>("attachment_stage_abort", { attachmentId }),
};

export type {
  BridgeEvent,
  BrowserExtensionStatusData,
  BrowserTarget,
  SessionReadyData,
  ToolCallCompleteData,
  ToolCallStartData,
  UserInputRequestData,
};
