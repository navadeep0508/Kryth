/**
 * krythStore — Central KRYTH desktop Zustand store hydrated directly from
 * `krythClient` (`kryth-bridge`) and `krythNative` (`src-tauri`).
 */

import { create } from "zustand";
import { toast } from "sonner";
import { normalizeProjectPath, projectPathKey } from "../lib/utils";
import {
  normalizeMcpServers,
  normalizeSkills,
} from "./krythCatalog";
import { mergeProviderList, PROVIDER_CATALOG } from "./providers.catalog";
import { loadStartupPreference } from "./onboarding";
import { markStartupMilestone } from "./startupTrace";
import {
  krythClient,
  krythNative,
  isTauriEnvironment,
  mapKrythToolToKind,
  type BridgeEvent,
  type KrythBrowserActionResult,
  type KrythBrowserTabInfo,
  type KrythCheckpoint,
  type KrythMcpServer,
  type KrythMemoryItem,
  type KrythProviderInfo,
  type KrythSessionSummary,
  type KrythSkillItem,
} from "./krythClient";
import type { ComposerAttachment } from "./attachments";
import {
  attachmentDedupeKey,
  browserElementLabel,
  buildAttachmentManifest,
  isFileAttachment,
  transferFileAttachment,
} from "./attachments";
import type {
  BrowserTarget,
  FileDiffAttachment,
  SessionReadyData,
  ToolCallCompleteData,
  ToolCallStartData,
  UserInputRequestData,
} from "../types/kryth-bridge";

export interface KrythToolCallItem {
  callId: string;
  name: string;
  toolKind: string;
  arguments: Record<string, unknown>;
  status: "running" | "completed" | "error";
  output: string | null;
  error: string | null;
  diff: FileDiffAttachment | null;
  exitCode: number | null;
  durationMs: number | null;
  metadata: Record<string, unknown>;
}

export interface KrythTimelineMessage {
  id: string;
  role: "user" | "assistant" | "system";
  text: string;
  reasoning: string;
  reasoningDurationMs: number | null;
  toolCalls: KrythToolCallItem[];
  createdAt: number;
  streaming?: boolean;
}

export interface KrythPlanStep {
  id?: string;
  title: string;
  status: "pending" | "in_progress" | "completed" | "cancelled" | "done" | "skipped" | "failed";
}

export interface KrythRunSummary {
  completed: boolean;
  interrupted: boolean;
  executionStatus: string | null;
  interruptionReason: string | null;
  filesInspected: number;
  filesModified: number;
  testsPassed: boolean | null;
  totalTokens: number | null;
}

export interface KrythPlanReviewRequest {
  requestId: string;
  title?: string;
  plan?: string;
  steps?: KrythPlanStep[];
}

export interface KrythBrowserActionEvent {
  requestId: string;
  action: string;
  url?: string;
  selector?: string;
  outcome?: string;
  error?: string | null;
  screenshotPath?: string | null;
  status: "pending" | "completed" | "error";
  timestamp: number;
}

export interface BrowserElementAttachment {
  type: "browser_element";
  id?: string;
  ref: string | null;
  selector: string;
  tag: string;
  role: string | null;
  text: string | null;
  accessible_name: string | null;
  bounds: { x?: number; y?: number; width?: number; height?: number; top?: number; left?: number; bottom?: number; right?: number };
  url: string | null;
  attributes: Record<string, string>;
  tabId?: string | null;
  browserSessionId?: string | null;
  comment?: string | null;
  idAttribute?: string;
  className?: string;
  pageTitle?: string;
  outerHTML?: string;
  rect?: { top: number; left: number; width: number; height: number };
  createdAt?: number;
}

export interface KrythState {
  connected: boolean;
  connecting: boolean;
  connectionError: string | null;
  sessionId: string | null;
  cwd: string;
  recentWorkspaces: string[];
  workspaceName: string;
  gitBranch: string | null;
  model: string;
  provider: string;
  executionMode: string;
  thinkingEnabled: boolean;
  agentRunning: boolean;
  contextTokens: number;
  contextWindow: number;
  contextUtilization: number;

  messages: KrythTimelineMessage[];
  planSteps: KrythPlanStep[];
  changedFiles: Record<string, FileDiffAttachment>;
  lastRunSummary: KrythRunSummary | null;
  pendingUserInput: UserInputRequestData | null;
  pendingPlanReview: KrythPlanReviewRequest | null;

  sessions: KrythSessionSummary[];
  checkpoints: KrythCheckpoint[];
  memories: KrythMemoryItem[];
  providers: KrythProviderInfo[];
  mcpServers: KrythMcpServer[];
  skills: KrythSkillItem[];

  // Managed Patchright Browser + DOM Selector state
  browserTarget: BrowserTarget;
  browserMode: string;
  browserPaused: boolean;
  browserTabs: KrythBrowserTabInfo[];
  activeBrowserTabId: string | null;
  browserUrl: string;
  browserTitle: string;
  browserSnapshot: string;
  browserScreenshotPath: string | null;
  browserLastAction: KrythBrowserActionResult | null;
  browserActions: KrythBrowserActionEvent[];
  elementAttachments: BrowserElementAttachment[];
  composerAttachments: ComposerAttachment[];
  attachmentTransferBusy: boolean;
  devMode: boolean;
  onboardingCompleted: boolean;
  setOnboardingCompleted: (value: boolean) => void;

  // Actions
  connect: (options?: { port?: number; token?: string; cwd?: string }) => Promise<void>;
  restartBridge: () => Promise<void>;
  handleBridgeEvent: (event: BridgeEvent) => void;
  sendPrompt: (message: string, attachments?: unknown[]) => Promise<void>;
  sendMessage: (message: string, attachments?: unknown[]) => Promise<void>;
  interrupt: () => Promise<void>;
  agentCancel: () => Promise<void>;
  switchSession: (sessionId: string) => Promise<void>;
  createSession: () => Promise<void>;
  submitUserInput: (requestId: string, value: string | string[], skipped?: boolean) => Promise<void>;
  respondPlanReview: (requestId: string, decision: "approve" | "reject", feedback?: string) => Promise<void>;
  setWorkspaceCwd: (cwd: string) => Promise<void>;
  resumeSession: (sessionId: string) => Promise<void>;
  startNewSession: () => Promise<void>;
  refreshCollections: () => Promise<void>;
  setBrowserUrl: (url: string) => void;
  addElementAttachment: (element: BrowserElementAttachment) => void;
  removeElementAttachment: (key: string) => void;
  addComposerAttachment: (attachment: ComposerAttachment) => void;
  addComposerAttachments: (attachments: ComposerAttachment[]) => void;
  removeComposerAttachment: (id: string) => void;
  clearComposerAttachments: () => void;
  patchComposerAttachment: (id: string, patch: Partial<ComposerAttachment>) => void;
  setAttachmentTransferBusy: (value: boolean) => void;
  setDevMode: (value: boolean) => void;
  clearElementAttachments: () => void;
  refreshBrowserTabs: () => Promise<void>;
}

const RECENT_WORKSPACES_KEY = "kryth.desktop.recentWorkspaces.v1";
const WORKSPACE_KEY = "kryth.desktop.workspace.v1";

function loadStoredWorkspace(): string {
  try {
    if (loadStartupPreference() === "empty") return "";
    const raw = window.localStorage.getItem(WORKSPACE_KEY);
    return typeof raw === "string" ? raw.trim() : "";
  } catch {
    return "";
  }
}

function storeWorkspacePath(cwd: string): void {
  const clean = cwd.trim();
  if (!clean) return;
  try {
    window.localStorage.setItem(WORKSPACE_KEY, clean);
  } catch {
    // ignore
  }
}

function workspaceBasename(cwd: string): string {
  const parts = cwd.split(/[\\/]+/).filter(Boolean);
  return parts[parts.length - 1] ?? "";
}

function loadRecentWorkspaces(): string[] {
  try {
    const raw = window.localStorage.getItem(RECENT_WORKSPACES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0) : [];
  } catch {
    return [];
  }
}

function isNestedWorkspace(parent: string, child: string): boolean {
  const parentKey = projectPathKey(parent);
  const childKey = projectPathKey(child);
  return Boolean(parentKey) && childKey !== parentKey && childKey.startsWith(`${parentKey}/`);
}

function collapseNestedWorkspaces(paths: string[]): string[] {
  const seen = new Set<string>();
  const unique: string[] = [];
  for (const raw of paths) {
    const clean = normalizeProjectPath(raw);
    const key = projectPathKey(clean);
    if (!clean || seen.has(key)) continue;
    seen.add(key);
    unique.push(clean);
  }
  // Drop nested subfolders (for example `repo/src-tauri`) when their parent
  // workspace (`repo`) is already present, so one project is listed once —
  // except the newest entry (index 0): the active project must stay visible
  // even when its parent folder also happens to be listed.
  return unique.filter(
    (candidate, index) =>
      index === 0 || !unique.some((other) => isNestedWorkspace(other, candidate)),
  );
}

function recordRecentWorkspace(cwd: string): string[] {
  const clean = normalizeProjectPath(cwd);
  if (!clean) return collapseNestedWorkspaces(loadRecentWorkspaces());
  const next = collapseNestedWorkspaces([
    clean,
    ...loadRecentWorkspaces().filter((w) => projectPathKey(w) !== projectPathKey(clean)),
  ]).slice(0, 10);
  try {
    window.localStorage.setItem(RECENT_WORKSPACES_KEY, JSON.stringify(next));
  } catch {
    // ignore
  }
  return next;
}

function activeAssistantIndex(messages: KrythTimelineMessage[]): number {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    const role = messages[i].role;
    if (role === "system") continue;
    return role === "assistant" ? i : -1;
  }
  return -1;
}

function updateActiveAssistant(
  messages: KrythTimelineMessage[],
  updater: (message: KrythTimelineMessage) => KrythTimelineMessage,
  createIfMissing = false,
): KrythTimelineMessage[] {
  const msgs = [...messages];
  const idx = activeAssistantIndex(msgs);
  if (idx >= 0) {
    msgs[idx] = updater(msgs[idx]);
    return msgs;
  }
  if (!createIfMissing) return msgs;
  const fresh: KrythTimelineMessage = {
    id: `assistant_${Date.now()}`,
    role: "assistant",
    text: "",
    reasoning: "",
    reasoningDurationMs: null,
    toolCalls: [],
    createdAt: Date.now(),
    streaming: true,
  };
  msgs.push(updater(fresh));
  return msgs;
}

function appendSystemError(messages: KrythTimelineMessage[], text: string): KrythTimelineMessage[] {
  return [
    ...messages,
    {
      id: `err_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
      role: "system",
      text,
      reasoning: "",
      reasoningDurationMs: null,
      toolCalls: [],
      createdAt: Date.now(),
    },
  ];
}

function rawsToTimeline(rawMsgs: Array<Record<string, unknown>>): KrythTimelineMessage[] {
  const out: KrythTimelineMessage[] = [];
  // History stores assistant tool calls as names and tool results as the
  // following role="tool" messages. Pair them in order so reloaded sessions
  // keep their collapsed tool cycles instead of losing the timeline.
  const pendingCalls: KrythToolCallItem[] = [];
  rawMsgs.forEach((m, idx) => {
    const role = String(m.role ?? "");
    if (role === "tool") {
      const target = pendingCalls.shift();
      if (target) {
        target.output = String(m.content ?? m.text ?? "");
      }
      return;
    }
    if (role !== "user" && role !== "assistant" && role !== "system") return;
    const text = String(m.content ?? m.text ?? "");
    const reasoning = String(m.reasoning ?? m.reasoning_content ?? "");
    let toolCalls: KrythToolCallItem[] = [];
    if (role === "assistant") {
      const rawCalls = Array.isArray(m.tool_calls) ? (m.tool_calls as unknown[]) : [];
      toolCalls = rawCalls
        .map((entry, j): KrythToolCallItem | null => {
          const name =
            typeof entry === "string"
              ? entry
              : typeof (entry as { name?: unknown })?.name === "string"
                ? String((entry as { name: string }).name)
                : typeof (entry as { function?: { name?: unknown } })?.function?.name === "string"
                  ? String((entry as { function: { name: string } }).function.name)
                  : "";
          if (!name) return null;
          return {
            callId: `hist_${idx}_${j}`,
            name,
            toolKind: mapKrythToolToKind(name),
            arguments: {},
            status: "completed",
            output: null,
            error: null,
            diff: null,
            exitCode: null,
            durationMs: null,
            metadata: {},
          };
        })
        .filter((item): item is KrythToolCallItem => item !== null);
      pendingCalls.length = 0;
      pendingCalls.push(...toolCalls);
    } else {
      pendingCalls.length = 0;
    }
    if (role === "assistant" && !text.trim() && !reasoning.trim() && toolCalls.length === 0) return;
    if ((role === "user" || role === "system") && !text.trim()) return;
    const rawTs = m.created_at;
    const createdAt =
      typeof rawTs === "number"
        ? rawTs
        : typeof rawTs === "string" && rawTs
          ? Date.parse(rawTs) || Date.now()
          : Date.now();
    out.push({
      id: String(m.id ?? `hist_${idx}`),
      role,
      text,
      reasoning,
      reasoningDurationMs: null,
      toolCalls,
      createdAt,
    });
  });
  return out;
}

function refreshSessionsQuietly(): void {
  void krythClient
    .listSessions()
    .then((res) => {
      if (res.ok && res.data?.sessions) {
        useKrythStore.setState({ sessions: res.data.sessions });
      }
    })
    .catch(() => undefined);
  void krythClient
    .listCheckpoints()
    .then((res) => {
      if (res.ok && res.data?.checkpoints) {
        useKrythStore.setState({ checkpoints: res.data.checkpoints });
      }
    })
    .catch(() => undefined);
}

let unsubClient: (() => void) | null = null;
let connectInFlight: Promise<void> | null = null;


export const useKrythStore = create<KrythState>((set, get) => ({
  connected: false,
  connecting: false,
  connectionError: null,
  sessionId: null,
  cwd: typeof window !== "undefined" ? loadStoredWorkspace() : "",
  recentWorkspaces:
    typeof window !== "undefined" ? collapseNestedWorkspaces(loadRecentWorkspaces()) : [],
  workspaceName: "KRYTH",
  gitBranch: null,
  model: "",
  provider: "",
  executionMode: "auto",
  thinkingEnabled: true,
  agentRunning: false,
  contextTokens: 0,
  contextWindow: 0,
  contextUtilization: 0,

  messages: [],
  planSteps: [],
  changedFiles: {},
  lastRunSummary: null,
  pendingUserInput: null,
  pendingPlanReview: null,

  sessions: [],
  checkpoints: [],
  memories: [],
  providers: PROVIDER_CATALOG.map((p) => ({ ...p })),
  mcpServers: [],
  skills: [],

  browserTarget: "internal",
  browserMode: "autonomous",
  browserPaused: false,
  browserTabs: [],
  activeBrowserTabId: null,
  browserUrl: "",
  browserTitle: "",
  browserSnapshot: "",
  browserScreenshotPath: null,
  browserLastAction: null,
  browserActions: [],
    elementAttachments: [],
  composerAttachments: [],
  attachmentTransferBusy: false,
  devMode:
    typeof window !== "undefined"
      ? window.localStorage.getItem("kryth.devMode") === "true"
      : false,
  onboardingCompleted:
    typeof window !== "undefined"
      ? (() => {
          try {
            return (JSON.parse(window.localStorage.getItem("kryth.onboarding") || "{}") as { completed?: boolean }).completed === true;
          } catch {
            return false;
          }
        })()
      : false,


  connect: async (options) => {
    if (connectInFlight) return connectInFlight;
    if (!unsubClient) {
      unsubClient = krythClient.subscribe((event) => {
        get().handleBridgeEvent(event);
      });
    }
    set({ connecting: true, connectionError: null });
    connectInFlight = (async () => {
      try {
        let targetCwd = (options?.cwd ?? "").trim();
        if (!targetCwd) {
          targetCwd = get().cwd.trim() || (typeof window !== "undefined" ? loadStoredWorkspace() : "");
        }
        if (!targetCwd && isTauriEnvironment() && loadStartupPreference() !== "empty") {
          try {
            targetCwd = (await krythNative.getDefaultWorkspace()).trim();
          } catch {
            targetCwd = "";
          }
        }
        if (targetCwd) {
          set({
            cwd: targetCwd,
            workspaceName: workspaceBasename(targetCwd) || get().workspaceName,
            recentWorkspaces: recordRecentWorkspace(targetCwd),
          });
        }
        await krythClient.connect({ ...options, cwd: targetCwd });
        set({ connected: true, connecting: false });
        // Non-blocking staged post-connect hydration:
        // Stage B (critical for sidebar/model picker): listSessions + providerList
        // Stage C (deferred 800ms): checkpoints, memories, mcp, skills, full refresh
        if (isTauriEnvironment()) {
          void krythClient.registerBrowserHost(true).catch(() => undefined);
        }
        void Promise.allSettled([
          krythClient.listSessions(),
          krythClient.providerList(),
        ]).then(([sessionsRes, providersRes]) => {
          let nextSessions =
            sessionsRes.status === "fulfilled" && sessionsRes.value.ok
              ? sessionsRes.value.data?.sessions ?? []
              : get().sessions;
          if (sessionsRes.status === "fulfilled" && sessionsRes.value.ok && nextSessions.length === 0) {
            void krythClient.listSessions(undefined, true).then((allRes) => {
              if (allRes?.ok && Array.isArray(allRes.data?.sessions) && allRes.data.sessions.length > 0) {
                set({ sessions: allRes.data.sessions });
              }
            }).catch(() => undefined);
          }
          let rpcProviders: KrythProviderInfo[] = [];
          if (providersRes.status === "fulfilled" && providersRes.value.ok) {
            const data = providersRes.value.data;
            if (Array.isArray(data?.providers)) rpcProviders = data.providers;
            else if (Array.isArray(data)) rpcProviders = data as KrythProviderInfo[];
          }
          const activeProvider = get().provider.trim().toLowerCase();
          const providers =
            rpcProviders.length > 0
              ? mergeProviderList(
                  rpcProviders.map((p) => {
                    const key = String(p.id ?? p.name ?? "").trim().toLowerCase();
                    return { ...p, active: p.active ?? (Boolean(activeProvider) && key === activeProvider) };
                  }),
                )
              : get().providers;
          set({ sessions: nextSessions, providers });
          markStartupMilestone("workspace_data_ready");
        });
        if (typeof window !== "undefined") {
          window.setTimeout(() => {
            void get().refreshCollections().catch(() => undefined);
          }, 800);
        }
      } catch (err) {
        set({
          connected: false,
          connecting: false,
          connectionError: err instanceof Error ? err.message : String(err),
        });
      } finally {
        connectInFlight = null;
      }
    })();
    return connectInFlight;
  },

  restartBridge: async () => {
    if (!unsubClient) {
      unsubClient = krythClient.subscribe((event) => {
        get().handleBridgeEvent(event);
      });
    }
    set({ connecting: true, connectionError: null });
    try {
      let targetCwd = get().cwd.trim();
      if (!targetCwd && typeof window !== "undefined") {
        targetCwd = loadStoredWorkspace();
      }
      if (!targetCwd && isTauriEnvironment() && loadStartupPreference() !== "empty") {
        try {
          targetCwd = (await krythNative.getDefaultWorkspace()).trim();
        } catch {
          targetCwd = "";
        }
      }
      if (targetCwd) {
        set({
          cwd: targetCwd,
          workspaceName: workspaceBasename(targetCwd) || get().workspaceName,
          recentWorkspaces: recordRecentWorkspace(targetCwd),
        });
      }
      await krythClient.restartNativeBridge(targetCwd || undefined);
      set({ connected: true, connecting: false });
      if (isTauriEnvironment()) {
        await krythClient.registerBrowserHost(true).catch(() => undefined);
      }
      await get().refreshCollections();
    } catch (err) {
      set({
        connected: false,
        connecting: false,
        connectionError: err instanceof Error ? err.message : String(err),
      });
    }
  },

  handleBridgeEvent: async (event) => {
    const d = (event.data ?? {}) as Record<string, unknown>;
    switch (event.type) {
      case "session_ready":
      case "state_snapshot":
      case "session_switched": {
        const snap = d as unknown as SessionReadyData;
        const steps = (snap.plan?.steps ?? []).map((s) => ({
          id: s.id,
          title: s.title || s.content || "",
          status: s.status,
        }));
        const previousSessionId = get().sessionId;
        const nextSessionId = snap.session_id ?? previousSessionId;
        const sessionChanged = Boolean(
          nextSessionId && previousSessionId && nextSessionId !== previousSessionId,
        );
        const nextCwd = (snap.cwd ?? "").trim() || get().cwd;
        if (nextCwd) {
          storeWorkspacePath(nextCwd);
        }
        const nextProvider = (snap.provider ?? "").trim() || get().provider;
        const nextModel = (snap.model ?? "").trim() || get().model;
        set({
          connected: true,
          connectionError: null,
          sessionId: nextSessionId,
          cwd: nextCwd,
          recentWorkspaces: nextCwd ? recordRecentWorkspace(nextCwd) : get().recentWorkspaces,
          workspaceName:
            snap.workspace_name || workspaceBasename(nextCwd) || get().workspaceName,
          gitBranch: snap.git_branch ?? get().gitBranch,
          model: nextModel,
          provider: nextProvider,
          executionMode: snap.execution_mode ?? get().executionMode,
          browserTarget: snap.browser_target ?? get().browserTarget,
          contextTokens: snap.context_tokens ?? get().contextTokens,
          contextWindow: snap.context_window ?? get().contextWindow,
          contextUtilization: snap.context_utilization ?? get().contextUtilization,
          pendingUserInput: snap.pending_user_inputs?.[0] ?? null,
          messages: sessionChanged ? [] : get().messages,
          changedFiles: sessionChanged ? {} : get().changedFiles,
          lastRunSummary: sessionChanged ? null : get().lastRunSummary,
          pendingPlanReview: sessionChanged ? null : get().pendingPlanReview,
          planSteps: steps.length ? steps : sessionChanged ? [] : get().planSteps,
          // Browser-agent state is session-scoped: stale action history, URL
          // and title from the previous session must not leak into the next.
          browserActions: sessionChanged ? [] : get().browserActions,
          browserUrl: sessionChanged ? "" : get().browserUrl,
          browserTitle: sessionChanged ? "" : get().browserTitle,
        });
        if (
          event.type === "session_switched" &&
          (d.action === "rewound" || d.action === "resumed") &&
          nextSessionId
        ) {
          void krythClient
            .getSessionHistory(nextSessionId, 200, 0)
            .then((hist) => {
              if (!hist.ok) return;
              const raw = Array.isArray(hist.data?.items)
                ? hist.data.items
                : Array.isArray(hist.data?.messages)
                  ? hist.data.messages
                  : [];
              useKrythStore.setState({
                messages: rawsToTimeline(raw as Array<Record<string, unknown>>),
              });
            })
            .catch(() => undefined);
        } else if (
          sessionChanged &&
          nextSessionId &&
          (event.type === "session_ready" || event.type === "state_snapshot")
        ) {
          // Bridge reconnected with a fresh session (e.g. after sidecar restart).
          // Try to restore the new session's history so the conversation area
          // does not appear blank after reconnect.
          void krythClient
            .getSessionHistory(nextSessionId, 200, 0)
            .then((hist) => {
              if (!hist.ok) return;
              const raw = Array.isArray(hist.data?.items)
                ? hist.data.items
                : Array.isArray(hist.data?.messages)
                  ? hist.data.messages
                  : [];
              const mapped = rawsToTimeline(raw as Array<Record<string, unknown>>);
              useKrythStore.setState({ messages: mapped });
            })
            .catch(() => undefined);
        }
        break;
      }

      case "agent_start": {
        markStartupMilestone("agent_start");
        set((state) => {
          const msgs = [...state.messages];
          const idx = activeAssistantIndex(msgs);
          const active = idx >= 0 ? msgs[idx] : null;
          if (
            active &&
            active.streaming &&
            !active.text &&
            !active.reasoning &&
            active.toolCalls.length === 0
          ) {
            return { agentRunning: true, lastRunSummary: null };
          }
          return {
            agentRunning: true,
            lastRunSummary: null,
            messages: [
              ...msgs,
              {
                id: `assistant_${Date.now()}`,
                role: "assistant",
                text: "",
                reasoning: "",
                reasoningDurationMs: null,
                toolCalls: [],
                createdAt: Date.now(),
                streaming: true,
              },
            ],
          };
        });
        break;
      }

      case "reasoning_delta": {
        const delta = String(d.content ?? d.delta ?? d.reasoning ?? "");
        if (!delta) break;
        set((state) => ({
          agentRunning: true,
          messages: updateActiveAssistant(
            state.messages,
            (msg) => ({ ...msg, reasoning: msg.reasoning + delta, streaming: true }),
            true,
          ),
        }));
        break;
      }

      case "text_delta": {
        const delta = String(d.content ?? d.delta ?? d.text ?? "");
        if (!delta) break;
        markStartupMilestone("first_token");
        set((state) => ({
          agentRunning: true,
          messages: updateActiveAssistant(
            state.messages,
            (msg) => {
              const needsSeparator =
                !msg.streaming &&
                msg.text.length > 0 &&
                !/\s$/.test(msg.text) &&
                !/^\s/.test(delta);
              return {
                ...msg,
                text: msg.text + (needsSeparator ? "\n\n" : "") + delta,
                streaming: true,
              };
            },
            true,
          ),
        }));
        break;
      }

      case "text_complete": {
        set((state) => ({
          messages: updateActiveAssistant(state.messages, (msg) => ({
            ...msg,
            streaming: false,
          })),
        }));
        break;
      }

      case "turn_complete": {
        set((state) => ({
          agentRunning: false,
          messages: updateActiveAssistant(state.messages, (msg) => ({
            ...msg,
            streaming: false,
          })),
        }));
        break;
      }

      case "assistant_final": {
        // Authoritative final answer from the bridge. When streaming deltas
        // were dropped or the provider returned a single block, this event
        // still keeps the final response visible.
        const content = String(d.content ?? "");
        if (!content.trim()) break;
        set((state) => ({
          messages: updateActiveAssistant(
            state.messages,
            (msg) => ({
              ...msg,
              text: msg.text.trim() ? (msg.text.includes(content) ? msg.text : content) : content,
              streaming: false,
            }),
            true,
          ),
        }));
        break;
      }

      case "agent_error":
      case "error": {
        const errMsg = String(d.message ?? d.error ?? "Agent error");
        set((state) => {
          const msgs = state.messages
            .map((m) => (m.role === "assistant" ? { ...m, streaming: false } : m))
            .filter(
              (m) =>
                !(
                  m.role === "assistant" &&
                  !m.text &&
                  !m.reasoning &&
                  m.toolCalls.length === 0
                ),
            );
          return {
            agentRunning: false,
            messages: appendSystemError(msgs, errMsg),
          };
        });
        break;
      }

      case "notice": {
        if (d.level === "error" && typeof d.message === "string" && d.message.trim()) {
          set((state) => ({
            messages: appendSystemError(state.messages, d.message as string),
          }));
        }
        break;
      }

      case "tool_call_start": {
        markStartupMilestone("first_tool", String(d.name ?? ""));
        const tc = d as unknown as ToolCallStartData;
        const item: KrythToolCallItem = {
          callId: tc.call_id,
          name: tc.name,
          toolKind: mapKrythToolToKind(tc.name),
          arguments: tc.arguments ?? {},
          status: "running",
          output: null,
          error: null,
          diff: null,
          exitCode: null,
          durationMs: null,
          metadata: tc.details ?? {},
        };
        set((state) => ({
          agentRunning: true,
          messages: updateActiveAssistant(
            state.messages,
            (msg) => {
              const existingIdx = msg.toolCalls.findIndex((t) => t.callId === tc.call_id);
              if (existingIdx >= 0) {
                const nextCalls = [...msg.toolCalls];
                nextCalls[existingIdx] = { ...nextCalls[existingIdx], ...item };
                return { ...msg, streaming: true, toolCalls: nextCalls };
              }
              return {
                ...msg,
                streaming: true,
                toolCalls: [...msg.toolCalls, item],
              };
            },
            true,
          ),
        }));
        break;
      }

      case "tool_call_complete": {
        const tc = d as unknown as ToolCallCompleteData;
        set((state) => {
          const msgs = state.messages.map((m) => {
            if (m.role !== "assistant") return m;
            const idx = m.toolCalls.findIndex((t) => t.callId === tc.call_id);
            if (idx === -1) return m;
            const updated = [...m.toolCalls];
            const nextMeta = (tc.metadata ?? updated[idx].metadata ?? {}) as Record<string, unknown>;
            const outputText = typeof tc.output === "string" ? tc.output : "";
            const isBlockedOrFailed =
              !tc.success ||
              Boolean(tc.error) ||
              nextMeta.retry_blocked === true ||
              nextMeta.blocked === true ||
              nextMeta.timed_out === true ||
              nextMeta.status === "RETRY_BLOCKED" ||
              /\bStatus:\s*RETRY_BLOCKED\b/i.test(outputText) ||
              /^\s*(?:Error:|Verification failed)/i.test(outputText);
            updated[idx] = {
              ...updated[idx],
              status: isBlockedOrFailed ? "error" : "completed",
              output: tc.output,
              error: tc.error || (isBlockedOrFailed && !tc.error ? outputText || "Tool execution failed" : tc.error),
              diff: tc.diff,
              exitCode: tc.exit_code,
              durationMs:
                typeof tc.duration_ms === "number"
                  ? tc.duration_ms
                  : typeof nextMeta.duration_ms === "number"
                    ? nextMeta.duration_ms
                    : null,
              metadata: nextMeta,
            };
            return { ...m, toolCalls: updated };
          });
          const nextChanged = { ...state.changedFiles };
          if (tc.diff && tc.diff.path) {
            nextChanged[tc.diff.path] = tc.diff;
          }
          const attachments = Array.isArray(tc.attachments) ? tc.attachments : [];
          for (const attachment of attachments) {
            if (
              attachment &&
              typeof attachment === "object" &&
              (attachment as { type?: string }).type === "file_diff" &&
              typeof (attachment as { path?: string }).path === "string"
            ) {
              const diff = attachment as unknown as FileDiffAttachment;
              nextChanged[diff.path] = diff;
            }
          }
          return { messages: msgs, changedFiles: nextChanged };
        });
        break;
      }

      case "reasoning_complete": {
        const durationMs =
          typeof d.duration_ms === "number" ? d.duration_ms : null;
        set((state) => ({
          messages: updateActiveAssistant(state.messages, (msg) => ({
            ...msg,
            reasoningDurationMs: durationMs,
          })),
        }));
        break;
      }

      case "agent_end": {
        markStartupMilestone("agent_done");
        const rawSummary = (d.summary && typeof d.summary === "object" ? d.summary : {}) as Record<string, unknown>;
        const rawUsage = (d.usage && typeof d.usage === "object" ? d.usage : {}) as Record<string, unknown>;
        const execStatus = typeof d.execution_status === "string" ? d.execution_status : null;
        const interruptionReason =
          typeof d.interruption_reason === "string" && d.interruption_reason.trim()
            ? d.interruption_reason.trim()
            : null;
        set((state) => {
          const msgs = state.messages
            .map((m) => (m.role === "assistant" ? { ...m, streaming: false } : m))
            .filter(
              (m) =>
                !(
                  m.role === "assistant" &&
                  !m.text &&
                  !m.reasoning &&
                  m.toolCalls.length === 0
                ),
            );
          return {
            agentRunning: false,
            messages: msgs,
            lastRunSummary: {
              completed: rawSummary.completed !== false && !interruptionReason,
              interrupted: Boolean(rawSummary.interrupted || interruptionReason),
              executionStatus: execStatus,
              interruptionReason,
              filesInspected: Number(rawSummary.files_inspected ?? 0),
              filesModified: Number(rawSummary.files_modified ?? Object.keys(state.changedFiles).length),
              testsPassed:
                typeof rawSummary.tests_passed === "boolean" ? rawSummary.tests_passed : null,
              totalTokens:
                typeof rawUsage.total_tokens === "number" ? rawUsage.total_tokens : null,
            },
          };
        });
        refreshSessionsQuietly();
        break;
      }

      case "file_changes_summary": {
        const rawFiles = Array.isArray(d.files) ? (d.files as Array<Record<string, unknown>>) : [];
        set((state) => {
          const nextChanged = { ...state.changedFiles };
          for (const file of rawFiles) {
            const path = typeof file.path === "string" ? file.path : "";
            if (!path) continue;
            const diff = typeof file.diff === "string" ? file.diff : "";
            nextChanged[path] = {
              type: "file_diff",
              path,
              diff,
              is_new_file: Boolean(file.is_new_file),
              additions: Number(file.additions ?? 0),
              deletions: Number(file.deletions ?? 0),
              original_content: String(file.original_content ?? ""),
              modified_content: String(file.modified_content ?? ""),
            };
          }
          return { changedFiles: nextChanged };
        });
        break;
      }

      case "cycle_activity":
      case "milestone_text":
        break;

      case "plan_updated": {
        const rawSteps = Array.isArray(d.steps) ? (d.steps as Array<Record<string, unknown>>) : [];
        set({
          planSteps: rawSteps.map((s) => ({
            id: typeof s.id === "string" ? s.id : undefined,
            title: String(s.title ?? s.content ?? ""),
            status: (s.status as KrythPlanStep["status"]) ?? "pending",
          })),
        });
        break;
      }

      case "plan_review_request": {
        set({
          pendingPlanReview: {
            requestId: String(d.request_id ?? ""),
            title: typeof d.title === "string" ? d.title : "Plan Review",
            plan: typeof d.plan === "string" ? d.plan : undefined,
          },
        });
        break;
      }

      case "plan_gate_closed": {
        set({ pendingPlanReview: null });
        break;
      }

      case "context_budget": {
        set({
          contextTokens: Number(d.context_tokens ?? get().contextTokens),
          contextWindow: Number(d.context_window ?? get().contextWindow),
          contextUtilization: Number(d.utilization ?? get().contextUtilization),
        });
        break;
      }

      case "user_input_required": {
        set({ pendingUserInput: d as unknown as UserInputRequestData });
        break;
      }

      case "user_input_resolved": {
        set({ pendingUserInput: null });
        break;
      }

      case "mode_changed": {
        if (typeof d.execution_mode === "string") set({ executionMode: d.execution_mode });
        else if (typeof d.mode === "string") set({ executionMode: d.mode });
        break;
      }

      case "model_changed": {
        if (typeof d.model === "string") set({ model: d.model });
        break;
      }

      case "thinking_changed": {
        set({ thinkingEnabled: Boolean(d.enabled) && d.visible !== false });
        break;
      }

      case "browser_mode_changed": {
        if (typeof d.mode === "string") set({ browserMode: d.mode });
        break;
      }

      case "browser_paused_changed": {
        set({ browserPaused: Boolean(d.paused) });
        break;
      }

      case "browser_session_request": {
        const reqId = String(d.request_id ?? "");
        let cdpWsUrl = "";
        if (isTauriEnvironment()) {
          try {
            const ready = await krythClient.browserEnsureReady();
            cdpWsUrl = ready?.cdp_ws_url ?? "";
          } catch {
            cdpWsUrl = "";
          }
        }
        try {
          await krythClient.send("browser_session_response", {
            request_id: reqId,
            cdp_ws_url: cdpWsUrl,
          });
        } catch {
          // Bridge not connected; the service falls back to its internal browser.
        }
        break;
      }

      case "browser_action_request": {
        const reqId = String(d.request_id ?? `br_${Date.now()}`);
        const action = String(d.action ?? "snapshot");
        const params = (d.params ?? d) as Record<string, unknown>;
        const url = typeof params.url === "string" ? params.url : typeof d.url === "string" ? d.url : undefined;
        const selector = typeof params.selector === "string" ? params.selector : typeof d.selector === "string" ? d.selector : undefined;

        const snapshot = typeof d.snapshot === "string" ? d.snapshot : undefined;
        const screenshotPath =
          typeof d.screenshot_path === "string"
            ? d.screenshot_path
            : typeof d.screenshot === "string"
              ? d.screenshot
              : undefined;

        set((state) => ({
          browserUrl: url ?? state.browserUrl,
          browserSnapshot: snapshot ?? state.browserSnapshot,
          browserScreenshotPath: screenshotPath ?? state.browserScreenshotPath,
          browserActions: [
            ...state.browserActions.slice(-49),
            {
              requestId: reqId,
              action,
              url,
              selector,
              screenshotPath: screenshotPath ?? null,
              status: "pending",
              timestamp: Date.now(),
            },
          ],
        }));

        // Native WebView2 browser: route the action through Tauri native
        // commands instead of forwarding through the Python bridge/Patchright.
        try {
          let browserId = "";
          let liveActiveTabId: string | null = null;
          let liveGeneration: number | undefined;
          if (isTauriEnvironment()) {
            try {
              const ready = await krythClient.browserEnsureReady();
              browserId = ready?.browser_id ?? "";
              liveActiveTabId =
                typeof ready?.active_tab_id === "string" && ready.active_tab_id
                  ? ready.active_tab_id
                  : null;
              if (typeof ready?.active_generation === "number") {
                liveGeneration = ready.active_generation;
              }
              if (liveActiveTabId) {
                set({ activeBrowserTabId: liveActiveTabId });
              }
            } catch {
              browserId = "";
            }
          }
          if (!browserId) {
            throw new Error("Browser not available: could not ensure native browser session.");
          }

          const explicitTabId = typeof params.tab_id === "string" && params.tab_id ? params.tab_id : null;
          const tabId = explicitTabId ?? liveActiveTabId;
          const generation =
            typeof params._generation === "number"
              ? params._generation
              : explicitTabId
                ? undefined
                : liveGeneration;
          let resultObj: Record<string, unknown> = { ok: true };

          // Route action to the appropriate native Tauri command.
          switch (action) {
            case "navigate": {
              const navUrl = typeof params.url === "string" ? params.url : url ?? "";
              const r = await krythClient.browserNavigate({ browserId, tabId, url: navUrl, _generation: generation });
              resultObj = { ok: r.ok, url: r.url, title: r.title, tab_id: r.tabId };
              break;
            }
            case "back": {
              const r = await krythClient.browserBack(browserId, tabId, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "forward": {
              const r = await krythClient.browserForward(browserId, tabId, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "reload":
            case "refresh": {
              const r = await krythClient.browserReload(browserId, tabId, generation);
              resultObj = { ok: r.ok };
              break;
            }
            case "stop": {
              const r = await krythClient.browserStop(browserId, tabId, generation);
              resultObj = { ok: r.ok };
              break;
            }
            case "click": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              if (/^@e\d+$/i.test(sel.trim())) {
                const expectedGen = typeof params.expected_gen === "number" ? params.expected_gen : null;
                const r = await krythClient.browserClickRef(browserId, tabId, sel.trim(), expectedGen, generation);
                resultObj = { ...r, ok: r.ok !== false };
              } else {
                const r = await krythClient.browserClick(browserId, tabId, sel, generation);
                resultObj = { ok: r.ok };
              }
              break;
            }
            case "click_ref": {
              const refId = typeof params.ref === "string" ? params.ref : (typeof params.selector === "string" ? params.selector : selector ?? "");
              const expectedGen = typeof params.expected_gen === "number" ? params.expected_gen : null;
              const r = await krythClient.browserClickRef(browserId, tabId, refId.trim(), expectedGen, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "mouse_move": {
              const x = typeof params.x === "number" ? params.x : 0;
              const y = typeof params.y === "number" ? params.y : 0;
              const normalized = typeof params.normalized === "boolean" ? params.normalized : true;
              const r = await krythClient.browserMouseMove(browserId, tabId, x, y, normalized, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "mouse_click": {
              const x = typeof params.x === "number" ? params.x : 0;
              const y = typeof params.y === "number" ? params.y : 0;
              const button = typeof params.button === "string" ? params.button : "left";
              const clicks = typeof params.clicks === "number" ? params.clicks : 1;
              const normalized = typeof params.normalized === "boolean" ? params.normalized : true;
              const r = await krythClient.browserMouseClick(browserId, tabId, x, y, button, clicks, normalized, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "mouse_scroll": {
              const x = typeof params.x === "number" ? params.x : 500;
              const y = typeof params.y === "number" ? params.y : 500;
              const deltaY = typeof params.delta_y === "number" ? params.delta_y : (typeof params.amount === "number" ? params.amount : 480);
              const normalized = typeof params.normalized === "boolean" ? params.normalized : true;
              const r = await krythClient.browserMouseScroll(browserId, tabId, x, y, deltaY, normalized, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "drag":
            case "mouse_drag": {
              const x = typeof params.x === "number" ? params.x : 0;
              const y = typeof params.y === "number" ? params.y : 0;
              const x2 = typeof params.x2 === "number" ? params.x2 : x;
              const y2 = typeof params.y2 === "number" ? params.y2 : y;
              const steps = typeof params.steps === "number" ? params.steps : 10;
              const normalized = typeof params.normalized === "boolean" ? params.normalized : true;
              const r = await krythClient.browserMouseDrag(browserId, tabId, x, y, x2, y2, steps, normalized, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "scroll_to": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              const r = await krythClient.browserScrollTo(browserId, tabId, sel, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "wait_network_idle": {
              const idleMs = typeof params.idle_ms === "number" ? params.idle_ms : 500;
              const timeoutMs = typeof params.timeout_ms === "number" ? params.timeout_ms : 10_000;
              const r = await krythClient.browserWaitNetworkIdle(browserId, tabId, idleMs, timeoutMs, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "probe_dom": {
              const r = await krythClient.browserProbeDom(browserId, tabId, generation);
              resultObj = {
                ...r,
                ok: r.ok !== false,
                text: JSON.stringify(r),
              };
              break;
            }
            case "hover": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              if (/^@e\d+$/i.test(sel.trim())) {
                const expectedGen = typeof params.expected_gen === "number" ? params.expected_gen : null;
                const r = await krythClient.browserHoverRef(browserId, tabId, sel.trim(), expectedGen, generation);
                resultObj = { ...r, ok: r.ok !== false };
              } else {
                const r = await krythClient.browserHover(browserId, tabId, sel, generation);
                resultObj = { ok: r.ok };
              }
              break;
            }
            case "double_click":
            case "double-click":
            case "dblclick": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              if (/^@e\d+$/i.test(sel.trim())) {
                const expectedGen = typeof params.expected_gen === "number" ? params.expected_gen : null;
                const r = await krythClient.browserDoubleClickRef(browserId, tabId, sel.trim(), expectedGen, generation);
                resultObj = { ...r, ok: r.ok !== false };
              } else {
                const r = await krythClient.browserDoubleClick(browserId, tabId, sel, generation);
                resultObj = { ok: r.ok };
              }
              break;
            }
            case "handle_dialog": {
              const accept = typeof params.accept === "boolean" ? params.accept : true;
              const promptText = typeof params.prompt_text === "string" ? params.prompt_text : null;
              const r = await krythClient.browserHandleDialog(browserId, tabId, accept, promptText, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "get_ax_elements": {
              const r = await krythClient.browserGetAxElements(browserId, tabId, generation);
              resultObj = {
                ...r,
                ok: r.ok !== false,
                text: JSON.stringify(r.elements ?? []),
              };
              break;
            }
            case "click_ax_node": {
              const backendNodeId = typeof params.backend_node_id === "number" ? params.backend_node_id : 0;
              const r = await krythClient.browserClickAxNode(browserId, tabId, backendNodeId, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "list_frames": {
              const r = await krythClient.browserListFrames(browserId, tabId, generation);
              resultObj = {
                ...r,
                ok: r.ok !== false,
                text: JSON.stringify(r.frames ?? []),
              };
              break;
            }
            case "extract_frame_elements": {
              const frameId = typeof params.frame_id === "string" ? params.frame_id : "";
              const r = await krythClient.browserExtractFrameElements(browserId, tabId, frameId, generation);
              resultObj = {
                ...r,
                ok: r.ok !== false,
                text: JSON.stringify(r.elements ?? []),
              };
              break;
            }
            case "click_frame_ref": {
              const frameId = typeof params.frame_id === "string" ? params.frame_id : "";
              const refId = typeof params.ref === "string" ? params.ref : (typeof params.selector === "string" ? params.selector : selector ?? "");
              const expectedGen = typeof params.expected_gen === "number" ? params.expected_gen : null;
              const r = await krythClient.browserClickFrameRef(browserId, tabId, frameId, refId.trim(), expectedGen, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "get_cookies": {
              const urls = Array.isArray(params.urls) ? params.urls : undefined;
              const r = await krythClient.browserGetCookies(browserId, tabId, urls, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "set_cookies": {
              const cookies = Array.isArray(params.cookies) ? params.cookies : [];
              const r = await krythClient.browserSetCookies(browserId, tabId, cookies, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "delete_cookies": {
              const name = typeof params.name === "string" ? params.name : "";
              const url = typeof params.url === "string" ? params.url : "";
              const domain = typeof params.domain === "string" ? params.domain : undefined;
              const path = typeof params.path === "string" ? params.path : undefined;
              const r = await krythClient.browserDeleteCookies(browserId, tabId, name, url, domain, path, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "get_storage": {
              const origin = typeof params.origin === "string" ? params.origin : undefined;
              const r = await krythClient.browserGetStorage(browserId, tabId, origin, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "set_storage": {
              const origin = typeof params.origin === "string" ? params.origin : "";
              const key = typeof params.key === "string" ? params.key : "";
              const value = typeof params.value === "string" ? params.value : "";
              const isSession = typeof params.is_session === "boolean" ? params.is_session : false;
              const r = await krythClient.browserSetStorage(browserId, tabId, origin, key, value, isSession, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "remove_storage": {
              const origin = typeof params.origin === "string" ? params.origin : "";
              const key = typeof params.key === "string" ? params.key : "";
              const isSession = typeof params.is_session === "boolean" ? params.is_session : false;
              const r = await krythClient.browserRemoveStorage(browserId, tabId, origin, key, isSession, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "press_key": {
              const keyVal = typeof params.key === "string" ? params.key : "";
              const sel = typeof params.selector === "string" ? params.selector : selector ?? null;
              if (sel && sel.trim().length > 0) {
                const r = await krythClient.browserPress(browserId, tabId, keyVal, sel, generation);
                resultObj = { ok: r.ok };
              } else {
                const r = await krythClient.browserPressKey(browserId, tabId, keyVal, generation);
                resultObj = { ...r, ok: r.ok !== false };
              }
              break;
            }
            case "focus": {
              const sel = typeof params.selector === "string" ? params.selector : selector ?? "";
              const r = await krythClient.browserFocus(browserId, tabId, sel, generation);
              resultObj = { ok: r.ok };
              break;
            }
            case "select_option": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              const val = typeof params.value === "string" ? params.value : "";
              const r = await krythClient.browserSelectOption(browserId, tabId, sel, val, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "type":
            case "fill": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              const textVal = typeof params.text === "string" ? params.text : "";
              const clear = action === "fill";
              const shouldSubmit = params.submit === true;
              const r = await krythClient.browserType(browserId, tabId, sel, textVal, clear, generation);
              if (r.ok !== false && shouldSubmit) {
                await krythClient.browserPressKey(browserId, tabId, "Enter", generation);
              }
              resultObj = { ...r, ok: r.ok !== false, submitted: r.ok !== false && shouldSubmit };
              break;
            }
            case "scroll": {
              const dir = typeof params.direction === "string" ? params.direction : "down";
              const amt = typeof params.amount === "number" ? params.amount : 480;
              const r = await krythClient.browserScroll(browserId, tabId, dir, amt, generation);
              resultObj = { ok: r.ok };
              break;
            }
            case "evaluate": {
              const script = typeof params.script === "string" ? params.script : "";
              const r = await krythClient.browserEvaluate(browserId, tabId, script, generation);
              const text = r.result != null ? String(r.result) : r.text != null ? String(r.text) : "";
              resultObj = { ok: r.ok !== false, text, result: text, tab_id: r.tab_id };
              break;
            }
            case "screenshot": {
              const withSom =
                typeof params.with_som === "boolean"
                  ? params.with_som
                  : typeof params.mark_elements === "boolean"
                    ? params.mark_elements
                    : false;
              if (withSom) {
                const r = await krythClient.browserScreenshotSom(browserId, tabId, true, generation);
                resultObj = {
                  ...r,
                  ok: r.ok !== false,
                  screenshot: r.screenshot,
                };
              } else {
                const r = await krythClient.browserScreenshot(browserId, tabId, null, null, generation);
                resultObj = { ok: r.ok, screenshot: r.screenshot };
              }
              break;
            }
            case "capture_screenshot": {
              const ew = typeof params.expected_width === "number" ? params.expected_width : null;
              const eh = typeof params.expected_height === "number" ? params.expected_height : null;
              const r = await krythClient.browserScreenshot(browserId, tabId, ew, eh, generation);
              resultObj = {
                ok: r.ok,
                screenshot: r.screenshot,
                screenshot_path: r.screenshot_path,
                screenshot_width: r.screenshot_width,
                screenshot_height: r.screenshot_height,
                screenshot_bytes: r.screenshot_bytes,
                capture_timestamp_ms: r.capture_timestamp_ms,
                viewport_width: r.viewport_width,
                viewport_height: r.viewport_height,
                device_pixel_ratio: r.device_pixel_ratio,
                document_width: r.document_width,
                document_height: r.document_height,
                ready_state: r.ready_state,
                url: r.url,
                title: r.title,
              };
              break;
            }
            case "snapshot":
            case "read_page":
            case "read_state":
            case "get_page_state": {
              const r = await krythClient.browserSnapshotStructured(browserId, tabId, generation);
              resultObj = {
                ...r,
                ok: r.ok !== false,
                text: JSON.stringify({
                  url: r.url ?? "",
                  title: r.title ?? "",
                  state_id: r.state_id ?? "",
                  generation: r.generation ?? 0,
                  viewport: r.viewport ?? null,
                  elements: r.elements ?? [],
                  frames: r.frames ?? [],
                }),
              };
              break;
            }
            case "get_elements": {
              const r = await krythClient.browserSnapshotStructured(browserId, tabId, generation);
              resultObj = {
                ok: r.ok !== false,
                state_id: r.state_id ?? "",
                generation: r.generation ?? 0,
                url: r.url ?? "",
                title: r.title ?? "",
                frames: r.frames ?? [],
                text: JSON.stringify(r.elements ?? []),
              };
              break;
            }
            case "get_accessibility_tree": {
              const r = await krythClient.browserGetAccessibilityTree(browserId, tabId, generation);
              resultObj = { ok: r.ok, text: JSON.stringify(r.nodes ?? []) };
              break;
            }
            case "get_computed_styles": {
              const script = typeof params.script === "string" ? params.script : null;
              const sel = typeof params.selector === "string" ? params.selector : null;
              const r = await krythClient.browserGetComputedStyles(browserId, tabId, script, sel, generation);
              resultObj = { ...r, ok: r.ok !== false, text: r.text ?? "", error: r.error };
              break;
            }
            case "element_screenshot": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              const r = await krythClient.browserElementScreenshot(browserId, tabId, sel, generation);
              resultObj = { ok: r.ok, screenshot: r.screenshot };
              break;
            }
            case "create_tab": {
              const tabUrl = typeof params.url === "string" ? params.url : url ?? "about:blank";
              const r = await krythClient.browserNewTab(browserId, tabUrl);
              resultObj = { ok: true, tab_id: r.tabId, url: r.url, title: r.title };
              break;
            }
            case "close_tab": {
              const tid = typeof params.tab_id === "string" ? params.tab_id : tabId ?? "";
              const r = await krythClient.browserCloseTab(browserId, tid);
              resultObj = { ok: r.ok };
              break;
            }
            case "switch_tab": {
              const tid = typeof params.tab_id === "string" ? params.tab_id : tabId ?? "";
              const r = await krythClient.browserSwitchTab(browserId, tid);
              resultObj = { ok: r.ok };
              break;
            }
            case "list_tabs": {
              const tabs = await krythClient.browserListTabs(browserId);
              resultObj = { ok: true, tabs };
              break;
            }
            case "wait": {
              const ms = typeof params.ms === "number" ? params.ms : (typeof params.timeout === "number" ? params.timeout : 1000);
              const r = await krythClient.browserWait(browserId, tabId, ms, generation);
              resultObj = { ok: r.ok, waited_ms: r.waited_ms };
              break;
            }
            case "wait_for": {
              const textVal = typeof params.text === "string" ? params.text : null;
              const sel = typeof params.selector === "string" ? params.selector : null;
              const uc = typeof params.url_contains === "string" ? params.url_contains : (typeof params.urlContains === "string" ? params.urlContains : null);
              const to = typeof params.timeout_ms === "number" ? params.timeout_ms : (typeof params.timeout === "number" ? params.timeout : null);
              const r = await krythClient.browserWaitFor(browserId, tabId, textVal, sel, uc, to, generation);
              resultObj = { ...r, ok: r.ok !== false };
              break;
            }
            case "verify": {
              const textVal = typeof params.text === "string" ? params.text : null;
              const sel = typeof params.selector === "string" ? params.selector : null;
              const uc = typeof params.url_contains === "string" ? params.url_contains : (typeof params.urlContains === "string" ? params.urlContains : null);
              const r = await krythClient.browserVerify(browserId, tabId, textVal, sel, uc, generation);
              resultObj = { ok: r.ok, verified: r.verified, url: r.url };
              break;
            }
            case "resize_viewport": {
              const w = typeof params.viewport_width === "number"
                ? params.viewport_width
                : typeof params.width === "number" ? params.width : 1280;
              const h = typeof params.viewport_height === "number"
                ? params.viewport_height
                : typeof params.height === "number" ? params.height : 800;
              const r = await krythClient.browserResizeViewport(browserId, tabId, w, h, generation);
              resultObj = { ok: r.ok };
              break;
            }
            case "upload_file": {
              const sel = typeof params.selector === "string" ? params.selector : (typeof params.ref === "string" ? params.ref : selector ?? "");
              const pathVal = typeof params.path === "string" ? params.path : "";
              const r = await krythClient.browserUploadFileNative(browserId, tabId, sel, pathVal, generation);
              resultObj = { ok: r.ok, error: r.error };
              break;
            }
            default: {
              // Unsupported action — return error.
              resultObj = { ok: false, error: `Unsupported native browser action: ${action}` };
              break;
            }
          }

          const ok = resultObj.ok !== false;
          const resultUrl = typeof resultObj.url === "string" ? resultObj.url : undefined;
          const resultTitle = typeof resultObj.title === "string" ? resultObj.title : undefined;
          const resultSnapshot = typeof resultObj.text === "string" ? resultObj.text : undefined;
          const resultScreenshot = typeof resultObj.screenshot === "string" ? resultObj.screenshot : undefined;
          const resultScreenshotPath =
            typeof resultObj.screenshot_path === "string"
              ? resultObj.screenshot_path
              : resultScreenshot;

          const resultTabId =
            typeof resultObj.tab_id === "string" && resultObj.tab_id
              ? resultObj.tab_id
              : undefined;
          const resultErrorText = typeof resultObj.error === "string" ? resultObj.error : "";

          set((state) => ({
            activeBrowserTabId: resultErrorText.includes("BROWSER_TAB_NOT_FOUND")
              ? null
              : (resultTabId ?? state.activeBrowserTabId),
            browserUrl: resultUrl ?? state.browserUrl,
            browserTitle: resultTitle ?? state.browserTitle,
            browserSnapshot: resultSnapshot ?? state.browserSnapshot,
            browserScreenshotPath: resultScreenshot ?? state.browserScreenshotPath,
            browserActions: state.browserActions.map((a) =>
              a.requestId === reqId
                ? {
                    ...a,
                    status: ok ? "completed" : "error",
                    error: typeof resultObj.error === "string" ? resultObj.error : a.error,
                    screenshotPath: resultScreenshotPath ?? a.screenshotPath,
                  }
                : a,
            ),
          }));
          try {
            await krythClient.send("browser_action_response", {
              request_id: reqId,
              result: { ok, ...resultObj },
            });
          } catch {
            // Bridge not connected; response can't be delivered.
          }
        } catch (err) {
          const message = err instanceof Error ? err.message : String(err);
          set((state) => ({
            browserActions: state.browserActions.map((a) =>
              a.requestId === reqId ? { ...a, status: "error", error: message } : a,
            ),
          }));
          try {
            await krythClient.send("browser_action_response", {
              request_id: reqId,
              result: { ok: false, error: message },
            });
          } catch {
            // Bridge not connected; response can't be delivered.
          }
        }
        break;
      }

      case "browser_navigated": {
        // The agent navigated or changed page state through the managed Patchright
        // browser. Update the store so the visible browser panel can refresh.
        const navData = d as Record<string, unknown>;
        const url = typeof navData.url === "string" ? navData.url : undefined;
        const title = typeof navData.title === "string" ? navData.title : undefined;
        const tabId = typeof navData.tab_id === "string" ? navData.tab_id : undefined;
        const result = navData.result;
        const snapshot =
          result && typeof result === "object" && typeof (result as Record<string, unknown>).snapshot === "string"
            ? (result as Record<string, unknown>).snapshot
            : undefined;

        set((state) => ({
          browserUrl: url ?? state.browserUrl,
          browserTitle: title ?? state.browserTitle,
          browserSnapshot: (snapshot ?? state.browserSnapshot) as string,
        }));
        break;
      }

      case "browser_action_response": {
        const reqId = String(d.request_id ?? "");
        const resultObj =
          d.result && typeof d.result === "object"
            ? (d.result as Record<string, unknown>)
            : d;
        const ok = resultObj.ok !== false && d.ok !== false;
        const snapshot = typeof resultObj.snapshot === "string" ? resultObj.snapshot : undefined;
        const url = typeof resultObj.url === "string" ? resultObj.url : undefined;
        const title = typeof resultObj.title === "string" ? resultObj.title : undefined;
        const screenshotPath =
          typeof resultObj.screenshot_path === "string"
            ? resultObj.screenshot_path
            : typeof resultObj.screenshot === "string"
              ? resultObj.screenshot
              : undefined;

        set((state) => ({
          browserUrl: url ?? state.browserUrl,
          browserTitle: title ?? state.browserTitle,
          browserSnapshot: snapshot ?? state.browserSnapshot,
          browserScreenshotPath: screenshotPath ?? state.browserScreenshotPath,
          browserActions: state.browserActions.map((a) =>
            a.requestId === reqId
              ? {
                  ...a,
                  status: ok ? "completed" : "error",
                  outcome:
                    typeof resultObj.outcome === "string" ? resultObj.outcome : a.outcome,
                  error:
                    typeof resultObj.error === "string" ? resultObj.error : a.error,
                  screenshotPath: screenshotPath ?? a.screenshotPath,
                }
              : a,
          ),
        }));
        break;
      }

      case "attachment_status": {
        const id = String(d.id ?? d.attachmentId ?? d.attachment_id ?? "");
        const transferStatus =
          typeof d.transferStatus === "string" ? d.transferStatus : undefined;
        const processingStatus =
          typeof d.processingStatus === "string" ? d.processingStatus : undefined;
        const lifecycle = typeof d.lifecycle === "string" ? d.lifecycle : undefined;
        const error = typeof d.error === "string" ? d.error : undefined;
        const checksum = typeof d.checksum === "string" ? d.checksum : undefined;
        if (id) {
          set((state) => ({
            composerAttachments: state.composerAttachments.map((attachment) =>
              attachment.sourceId === id || attachment.id === id
                ? {
                    ...attachment,
                    ...(transferStatus
                      ? { transferStatus: transferStatus as ComposerAttachment["transferStatus"] }
                      : {}),
                    ...(processingStatus
                      ? { processingStatus: processingStatus as ComposerAttachment["processingStatus"] }
                      : {}),
                    ...(lifecycle ? { lifecycle } : {}),
                    ...(error ? { error } : {}),
                    ...(checksum ? { checksum } : {}),
                  }
                : attachment,
            ),
          }));
        }
        break;
      }

      case "checkpoint_saved": {
        void krythClient.listCheckpoints().then((res) => {
          if (res.ok && res.data?.checkpoints) {
            set({ checkpoints: res.data.checkpoints });
          }
        });
        break;
      }
    }
  },

  sendMessage: async (message, attachments) => {
    await get().sendPrompt(message, attachments);
  },

  sendPrompt: async (message, attachments) => {
    markStartupMilestone("first_submit");
    const state = get();
    const composer = state.composerAttachments;
    const pendingElements = state.elementAttachments;
    const explicit = Array.isArray(attachments) && attachments.length > 0;

    const legacyKeys = new Set(
      composer
        .filter((item) => item.type === "browser_element")
        .map((item) => item.id || item.sourceId),
    );
    const legacyAttachments = pendingElements
      .filter((el) => {
        const key = el.id ? `id:${el.id}` : el.ref ? `ref:${el.ref}` : `sel:${el.selector}`;
        return !legacyKeys.has(key);
      })
      .map((el) => {
        const key = el.id ? `id:${el.id}` : el.ref ? `ref:${el.ref}` : `sel:${el.selector}`;
        return {
          id: key,
          type: "browser_element" as const,
          label: browserElementLabel({ tag: el.tag, text: el.text, accessible_name: el.accessible_name, label: key }),
          sourceId: key,
          ref: el.ref,
          selector: el.selector,
          tag: el.tag,
          role: el.role,
          text: el.text,
          accessible_name: el.accessible_name,
          bounds: el.bounds,
          url: el.url,
          attributes: el.attributes,
          tabId: el.tabId ?? null,
          browserSessionId: el.browserSessionId ?? null,
          comment: el.comment ?? null,
          idAttribute: el.idAttribute,
          className: el.className,
          pageTitle: el.pageTitle,
          outerHTML: el.outerHTML,
          rect: el.rect,
          createdAt: el.createdAt,
          transferStatus: "attached" as const,
          processingStatus: "idle" as const,
        } satisfies ComposerAttachment;
      });
    const allAttachments = explicit
      ? (attachments as ComposerAttachment[])
      : [...composer, ...legacyAttachments];

    set({ attachmentTransferBusy: true });
    set((current) => ({
      messages: [
        ...current.messages,
        {
          id: `user_${Date.now()}`,
          role: "user",
          text: message,
          reasoning: "",
          reasoningDurationMs: null,
          toolCalls: [],
          createdAt: Date.now(),
        },
      ],
    }));
    try {
      let preparedAttachments = allAttachments;
      if (!explicit) {
        const failed: string[] = [];
        const next = [...allAttachments];
        for (let i = 0; i < next.length; i += 1) {
          const attachment = next[i];
          if (!isFileAttachment(attachment) || attachment.transferStatus === "transferred") {
            continue;
          }
          try {
            const transferred = await transferFileAttachment(attachment, {
              onUpdate: (patch) => get().patchComposerAttachment(attachment.id, patch),
            });
            next[i] = transferred;
            get().patchComposerAttachment(attachment.id, transferred);
          } catch (err) {
            const reason = err instanceof Error ? err.message : String(err);
            const failedAttachment = {
              ...attachment,
              transferStatus: /cancelled/i.test(reason) ? ("aborted" as const) : ("failed" as const),
              lifecycle: "failed",
              error: reason,
            };
            next[i] = failedAttachment;
            get().patchComposerAttachment(attachment.id, failedAttachment);
            failed.push(attachment.label);
          }
        }
        preparedAttachments = next;
        if (failed.length > 0) {
          throw new Error(`Some attachments could not be prepared: ${failed.join(", ")}`);
        }
      }

      const outgoing = explicit
        ? attachments
        : buildAttachmentManifest(preparedAttachments as ComposerAttachment[]);
      const res = await krythClient.sendMessage(message, outgoing);
      if (!res.ok) {
        const reason = res.message || "The agent could not accept this prompt.";
        set((current) => ({
          agentRunning: false,
          messages: appendSystemError(current.messages, reason),
        }));
        throw new Error(reason);
      }
      // Clear attached browser elements only after the bridge accepted the prompt.
      if (!explicit) {
        set({ composerAttachments: [], elementAttachments: [] });
        for (const attachment of preparedAttachments as ComposerAttachment[]) {
          if (isFileAttachment(attachment) && attachment.sourceId) {
            void krythNative.releaseAttachment(attachment.sourceId).catch(() => false);
          }
        }
      } else if (pendingElements.length > 0) {
        set({ elementAttachments: [] });
      }
      // Sync the CONVERSATIONS list as soon as a task exists.
      refreshSessionsQuietly();
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      set((current) => ({
        agentRunning: false,
        messages: appendSystemError(current.messages, reason),
      }));
      throw err instanceof Error ? err : new Error(reason);
    } finally {
      set({ attachmentTransferBusy: false });
    }
  },

  agentCancel: async () => {
    await krythClient.agentCancel();
    set({ agentRunning: false });
  },

  interrupt: async () => {
    await krythClient.interrupt();
    set({ agentRunning: false });
  },

  submitUserInput: async (requestId, value, skipped = false) => {
    await krythClient.submitUserInput(requestId, value, skipped);
    set({ pendingUserInput: null });
  },

  respondPlanReview: async (requestId, decision, feedback) => {
    await krythClient.respondPlanReview(requestId, decision, feedback);
    set({ pendingPlanReview: null });
  },

  setWorkspaceCwd: async (cwd) => {
    const clean = normalizeProjectPath(cwd);
    if (!clean) return;
    const res = await krythClient.setCwd(clean);
    if (!res.ok) {
      throw new Error(res.message || "Could not open project.");
    }
    const applied =
      typeof res.data?.cwd === "string" && res.data.cwd.trim()
        ? res.data.cwd.trim()
        : clean;
    // The engine climbs to the repository root (`.git`/`.kryth`) when a
    // subfolder is picked; say so instead of silently showing a different
    // folder than the one the user chose.
    const requestedKey = projectPathKey(clean);
    const appliedKey = projectPathKey(applied);
    if (appliedKey && requestedKey.startsWith(`${appliedKey}/`)) {
      toast(`Opened project at its root: ${workspaceBasename(applied) || applied}`);
    }
    set({
      cwd: applied,
      workspaceName: workspaceBasename(applied) || get().workspaceName,
      recentWorkspaces: recordRecentWorkspace(applied),
    });
    storeWorkspacePath(applied);
    await get().refreshCollections();
  },

  switchSession: async (sessionId) => {
    await get().resumeSession(sessionId);
  },

  createSession: async () => {
    await get().startNewSession();
  },

  resumeSession: async (sessionId) => {
    const res = await krythClient.resumeSession(sessionId);
    if (!res.ok) {
      throw new Error(res.message || "Could not resume session.");
    }
    const hist = await krythClient.getSessionHistory(sessionId, 200, 0).catch(() => null);
    const rawMsgs: Array<Record<string, unknown>> = hist?.ok
      ? Array.isArray(hist.data?.items)
        ? (hist.data.items as Array<Record<string, unknown>>)
        : Array.isArray(hist.data?.messages)
          ? (hist.data.messages as Array<Record<string, unknown>>)
          : []
      : [];
    const mapped: KrythTimelineMessage[] = rawsToTimeline(rawMsgs);
    set({
      sessionId,
      messages: mapped,
      changedFiles: {},
      pendingUserInput: null,
      pendingPlanReview: null,
      agentRunning: false,
    });
    await get().refreshCollections();
  },

  startNewSession: async () => {
    await krythClient.clearSession();
    set({ messages: [], planSteps: [], changedFiles: {}, elementAttachments: [], composerAttachments: [] });
    await get().refreshCollections();
  },

  refreshCollections: async () => {
    const [sessionsRes, checkpointsRes, memoriesRes, providersRes, mcpRes, skillsRes, configRes] =
      await Promise.allSettled([
        krythClient.listSessions(),
        krythClient.listCheckpoints(),
        krythClient.listMemories(),
        krythClient.providerList(),
        krythClient.listMcp(),
        krythClient.listSkills(),
        krythClient.getConfig(),
      ]);

    const configData =
      configRes.status === "fulfilled" && configRes.value.ok ? configRes.value.data : null;
    const configProviderRaw = String(configData?.active_provider ?? configData?.provider ?? "").trim().toLowerCase();
    const configProvider = configProviderRaw && configProviderRaw !== "none" ? configProviderRaw : "";
    const configModel = String(configData?.active_model ?? configData?.model ?? "").trim();

    let rpcProviders: KrythProviderInfo[] = [];
    if (providersRes.status === "fulfilled" && providersRes.value.ok) {
      const data = providersRes.value.data;
      if (Array.isArray(data?.providers)) {
        rpcProviders = data.providers;
      } else if (Array.isArray(data)) {
        rpcProviders = data as KrythProviderInfo[];
      } else {
        console.error("provider.list returned unexpected shape:", data);
      }
    } else {
      console.error("provider.list failed:", providersRes);
    }
    const providers =
      rpcProviders.length > 0
        ? mergeProviderList(
            rpcProviders.map((provider) => {
              const key = String(provider.id ?? provider.name ?? "").trim().toLowerCase();
              return {
                ...provider,
                active: provider.active ?? (Boolean(configProvider) && key === configProvider),
              };
            }),
          )
        : get().providers;
    let nextProvider = configProvider || get().provider;
    let nextModel = configModel || get().model;
    if (providers.length > 0) {
      const active =
        providers.find((p) => p.active) ??
        providers.find((p) => p.configured) ??
        providers[0];
      if (!nextProvider) nextProvider = active.name;
      if (!nextModel) {
        const meta =
          providers.find((p) => {
            const key = String(p.id ?? p.name ?? "").trim().toLowerCase();
            return key === nextProvider.toLowerCase();
          }) ?? active;
        if (meta.active_model) nextModel = meta.active_model;
        else {
          const first = meta.models?.find((item) => typeof item === "string" || (item && item.enabled));
          nextModel = typeof first === "string" ? first : first?.model_id ?? "";
        }
      }
    }

    let nextSessions =
      sessionsRes.status === "fulfilled" && sessionsRes.value.ok
        ? sessionsRes.value.data?.sessions ?? []
        : get().sessions;
    if (sessionsRes.status === "fulfilled" && sessionsRes.value.ok && nextSessions.length === 0) {
      // Workspace-scoped listing can be empty when sessions were saved under a
      // differently-cased/rooted path. Fall back to all sessions so the
      // CONVERSATIONS sidebar never claims there are none when they exist.
      const allRes = await krythClient.listSessions(undefined, true).catch(() => null);
      if (allRes?.ok && Array.isArray(allRes.data?.sessions) && allRes.data.sessions.length > 0) {
        nextSessions = allRes.data.sessions;
      }
    }

    set({
      sessions: nextSessions,
      checkpoints:
        checkpointsRes.status === "fulfilled" && checkpointsRes.value.ok
          ? checkpointsRes.value.data?.checkpoints ?? []
          : get().checkpoints,
      memories:
        memoriesRes.status === "fulfilled" && memoriesRes.value.ok
          ? memoriesRes.value.data?.memories ?? []
          : get().memories,
      providers,
      provider: nextProvider,
      model: nextModel,
      mcpServers:
        mcpRes.status === "fulfilled" && mcpRes.value.ok
          ? normalizeMcpServers(mcpRes.value.data?.clients ?? [])
          : get().mcpServers,
      skills:
        skillsRes.status === "fulfilled" && skillsRes.value.ok
          ? normalizeSkills(skillsRes.value.data?.skills ?? [])
          : get().skills,
    });
  },

  setBrowserUrl: (url) => set({ browserUrl: url }),

  addElementAttachment: (element) =>
    set((state) => {
      const key = (el: BrowserElementAttachment) =>
        el.id ? `id:${el.id}` : (el.ref ? `ref:${el.ref}` : `sel:${el.selector}`);
      const incomingKey = key(element);
      if (state.elementAttachments.some((existing) => key(existing) === incomingKey)) {
        return state;
      }
      const attachment: ComposerAttachment = {
        id: incomingKey,
        type: "browser_element",
        label: browserElementLabel({ tag: element.tag, text: element.text, accessible_name: element.accessible_name, label: incomingKey }),
        sourceId: incomingKey,
        ref: element.ref,
        selector: element.selector,
        tag: element.tag,
        role: element.role,
        text: element.text,
        accessible_name: element.accessible_name,
        bounds: element.bounds,
        url: element.url,
        attributes: element.attributes,
        tabId: element.tabId ?? null,
        browserSessionId: element.browserSessionId ?? null,
        comment: element.comment ?? null,
        idAttribute: element.idAttribute,
        className: element.className,
        pageTitle: element.pageTitle,
        outerHTML: element.outerHTML,
        rect: element.rect,
        createdAt: element.createdAt,
        transferStatus: "attached",
        processingStatus: "idle",
      };
      return {
        elementAttachments: [...state.elementAttachments, element],
        composerAttachments: state.composerAttachments.some((item) => item.id === attachment.id)
          ? state.composerAttachments
          : [...state.composerAttachments, attachment],
      };
    }),

  removeElementAttachment: (key) =>
    set((state) => ({
      elementAttachments: state.elementAttachments.filter((el) => {
        const elKey = el.id ? `id:${el.id}` : (el.ref ? `ref:${el.ref}` : `sel:${el.selector}`);
        return elKey !== key;
      }),
      composerAttachments: state.composerAttachments.filter((attachment) => {
        if (attachment.type !== "browser_element") return true;
        return attachment.id !== key && attachment.sourceId !== key;
      }),
    })),

  clearElementAttachments: () =>
    set((state) => ({
      elementAttachments: [],
      composerAttachments: state.composerAttachments.filter((attachment) => attachment.type !== "browser_element"),
    })),
  addComposerAttachment: (attachment) =>
    set((state) => {
      const incomingKey = attachmentDedupeKey(attachment);
      if (state.composerAttachments.some((existing) => attachmentDedupeKey(existing) === incomingKey)) {
        return state;
      }
      return { composerAttachments: [...state.composerAttachments, attachment] };
    }),
  addComposerAttachments: (attachments) =>
    set((state) => {
      const existingKeys = new Set(state.composerAttachments.map(attachmentDedupeKey));
      const additions = attachments.filter((attachment) => {
        const key = attachmentDedupeKey(attachment);
        if (existingKeys.has(key)) return false;
        existingKeys.add(key);
        return true;
      });
      if (additions.length === 0) return state;
      return { composerAttachments: [...state.composerAttachments, ...additions] };
    }),
  removeComposerAttachment: (id) =>
    set((state) => ({
      composerAttachments: state.composerAttachments.filter((attachment) => attachment.id !== id),
    })),
  clearComposerAttachments: () => set({ composerAttachments: [] }),
  setAttachmentTransferBusy: (value) => set({ attachmentTransferBusy: value }),
  patchComposerAttachment: (id, patch) =>
    set((state) => ({
      composerAttachments: state.composerAttachments.map((attachment) =>
        attachment.id === id ? { ...attachment, ...patch } : attachment,
      ),
    })),

  setDevMode: (value) => {
    try {
      window.localStorage.setItem("kryth.devMode", String(value));
    } catch {
      // ignore
    }
        set({ devMode: value });
  },
  setOnboardingCompleted: (value) => {
    set({ onboardingCompleted: value });
  },

  refreshBrowserTabs: async () => {
    set({ browserTabs: [], activeBrowserTabId: null });
  },
}));
