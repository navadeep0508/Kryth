import type {
  AgentStateValue,
  ApprovalPolicyValue,
  ApprovalRequestPayload,
  BridgeEvent,
  CheckpointListItem,
  ExecutionModeValue,
  McpClientItem,
  PlanSnapshot,
  ProviderListItem,
  ReasoningConfigState,
  SessionListItem,
  SessionSnapshot,
  ToolCallRecord,
  ToolInfoItem,
} from "../protocol/types.ts";

export type FeedEntry =
  | {
      id: string;
      kind: "user";
      text: string;
      timestamp: string;
    }
  | {
      id: string;
      kind: "assistant";
      text: string;
      streaming: boolean;
      reasoning?: string;
      timestamp: string;
    }
  | {
      id: string;
      kind: "tool";
      tool: ToolCallRecord;
      timestamp: string;
    }
  | {
      id: string;
      kind: "notice";
      level: "info" | "warning" | "error" | "success";
      text: string;
      timestamp: string;
    }
  | {
      id: string;
      kind: "turn_summary";
      completed: boolean;
      interrupted: boolean;
      files_inspected: number;
      files_modified: number;
      tests_passed: [number, number] | null;
      interruption_reason?: string | null;
      timestamp: string;
    };

export type ActiveModal =
  | null
  | { kind: "help" }
  | { kind: "palette" }
  | { kind: "modes"; current: ExecutionModeValue }
  | { kind: "approvals"; current: ApprovalPolicyValue }
  | { kind: "sessions"; items: SessionListItem[]; allProjects: boolean }
  | { kind: "checkpoints"; items: CheckpointListItem[] }
  | { kind: "models"; provider: string; models: string[]; current: string }
  | { kind: "providers"; items: ProviderListItem[] }
  | { kind: "cwd"; currentCwd: string }
  | { kind: "info"; title: string; lines: Array<{ label: string; value: string }> }
  | { kind: "tools"; items: ToolInfoItem[] }
  | { kind: "mcp"; items: McpClientItem[] };

export interface AppState {
  connected: boolean;
  sessionId: string;
  shortId: string;
  title: string;
  cwd: string;
  workspaceName: string;
  gitBranch: string | null;
  model: string;
  provider: string;
  executionMode: ExecutionModeValue;
  executionModeLabel: string;
  approvalPolicy: ApprovalPolicyValue;
  approvalPolicyLabel: string;
  contextWindow: number;
  contextTokens: number;
  contextUtilization: number;
  contextState: "ok" | "overflow" | "unavailable" | null;
  turnTokens: number;
  reasoning: ReasoningConfigState;
  turns: number;
  agentState: AgentStateValue;
  activityDescription: string;
  detailExpanded: boolean;
  diffViewMode: "unified" | "split";
  feed: FeedEntry[];
  plan: PlanSnapshot;
  pendingApproval: ApprovalRequestPayload | null;
  modal: ActiveModal;
  promptHistory: string[];
  activeReasoningBuffer: string;
  activeStreamingAssistantId: string | null;
  activeStreamingReasoningId: string | null;
}

export const INITIAL_STATE: AppState = {
  connected: false,
  sessionId: "",
  shortId: "",
  title: "",
  cwd: process.cwd(),
  workspaceName: "",
  gitBranch: null,
  model: "",
  provider: "",
  executionMode: "auto",
  executionModeLabel: "AUTO",
  approvalPolicy: "on_request",
  approvalPolicyLabel: "ask",
  contextWindow: 256000,
  contextTokens: 0,
  contextUtilization: 0,
  contextState: null,
  turnTokens: 0,
  reasoning: { enabled: true, visible: true, effort: null, max_tokens: null },
  turns: 0,
  agentState: "idle",
  activityDescription: "",
  detailExpanded: false,
  diffViewMode: "unified",
  feed: [],
  plan: {},
  pendingApproval: null,
  modal: null,
  promptHistory: [],
  activeReasoningBuffer: "",
  activeStreamingAssistantId: null,
  activeStreamingReasoningId: null,
};

export type UiAction =
  | { type: "bridge_event"; event: BridgeEvent }
  | { type: "user_submitted"; message: string }
  | { type: "toggle_details" }
  | { type: "toggle_diff_view" }
  | { type: "open_modal"; modal: ActiveModal }
  | { type: "close_modal" }
  | { type: "local_notice"; level: "info" | "warning" | "error" | "success"; text: string };

let nextFeedSeq = 1;
function uid(prefix: string): string {
  return `${prefix}-${nextFeedSeq++}`;
}

function applySnapshot(state: AppState, snap: SessionSnapshot, rebuildFeed: boolean): AppState {
  const feed: FeedEntry[] = rebuildFeed
    ? (snap.history_preview || []).map((item) => ({
        id: uid(item.role),
        kind: item.role,
        text: item.content,
        streaming: false,
        timestamp: new Date().toISOString(),
      }))
    : state.feed;

  return {
    ...state,
    connected: true,
    sessionId: snap.session_id,
    shortId: snap.short_id,
    title: snap.title,
    cwd: snap.cwd,
    workspaceName: snap.workspace_name,
    gitBranch: snap.git_branch,
    model: snap.model,
    provider: snap.provider,
    executionMode: snap.execution_mode,
    executionModeLabel: snap.execution_mode_label,
    approvalPolicy: snap.approval_policy,
    approvalPolicyLabel: snap.approval_policy_label,
    contextWindow: snap.context_window,
    contextTokens: snap.context_tokens,
    contextUtilization: snap.context_utilization,
    contextState: snap.context_state,
    turnTokens: snap.turn_tokens,
    reasoning: snap.reasoning,
    turns: snap.turns,
    plan: snap.plan || {},
    agentState: snap.agent_state || "idle",
    feed,
  };
}

export function appReducer(state: AppState, action: UiAction): AppState {
  if (action.type === "toggle_details") {
    return { ...state, detailExpanded: !state.detailExpanded };
  }
  if (action.type === "toggle_diff_view") {
    return {
      ...state,
      diffViewMode: state.diffViewMode === "unified" ? "split" : "unified",
    };
  }
  if (action.type === "open_modal") {
    return { ...state, modal: action.modal };
  }
  if (action.type === "close_modal") {
    return { ...state, modal: null };
  }
  if (action.type === "local_notice") {
    return {
      ...state,
      feed: [
        ...state.feed,
        {
          id: uid("notice"),
          kind: "notice",
          level: action.level,
          text: action.text,
          timestamp: new Date().toISOString(),
        },
      ],
    };
  }
  if (action.type === "user_submitted") {
    const history =
      action.message && state.promptHistory[state.promptHistory.length - 1] !== action.message
        ? [...state.promptHistory.slice(-99), action.message]
        : state.promptHistory;
    return {
      ...state,
      promptHistory: history,
      feed: [
        ...state.feed,
        {
          id: uid("user"),
          kind: "user",
          text: action.message,
          timestamp: new Date().toISOString(),
        },
      ],
    };
  }

  const ev = action.event;
  const d = ev.data || {};

  switch (ev.type) {
    case "session_ready": {
      const snap = d as unknown as SessionSnapshot;
      let next = applySnapshot(state, snap, true);
      if (snap.resumed) {
        next = {
          ...next,
          feed: [
            ...next.feed,
            {
              id: uid("notice"),
              kind: "notice",
              level: "success",
              text: `Resumed session ${snap.short_id} (${snap.turns} turns, ${snap.message_count} messages)`,
              timestamp: ev.timestamp,
            },
          ],
        };
      } else if (snap.requested_resume) {
        next = {
          ...next,
          feed: [
            ...next.feed,
            {
              id: uid("notice"),
              kind: "notice",
              level: "warning",
              text: `No saved session matched '${snap.requested_resume}', started a new session.`,
              timestamp: ev.timestamp,
            },
          ],
        };
      }
      if (snap.upgrade_notice) {
        next = {
          ...next,
          feed: [
            ...next.feed,
            {
              id: uid("notice"),
              kind: "notice",
              level: "warning",
              text: snap.upgrade_notice,
              timestamp: ev.timestamp,
            },
          ],
        };
      }
      return next;
    }

    case "state_snapshot": {
      return applySnapshot(state, d as unknown as SessionSnapshot, false);
    }

    case "agent_start": {
      return {
        ...state,
        agentState: "thinking",
        activityDescription: "Analyzing request...",
        turns: typeof d.turn === "number" ? d.turn : state.turns,
        activeReasoningBuffer: "",
        activeStreamingAssistantId: null,
      };
    }

    case "reasoning_delta": {
      const chunk = String(d.content || "");
      return {
        ...state,
        activityDescription: "Reasoning...",
        activeReasoningBuffer: state.activeReasoningBuffer + chunk,
      };
    }

    case "reasoning_complete": {
      return {
        ...state,
        activeReasoningBuffer: String(d.content || state.activeReasoningBuffer),
      };
    }

    case "text_delta": {
      const chunk = String(d.content || "");
      if (!chunk) return state;
      if (state.activeStreamingAssistantId) {
        const feed = state.feed.map((entry) =>
          entry.id === state.activeStreamingAssistantId && entry.kind === "assistant"
            ? { ...entry, text: entry.text + chunk }
            : entry,
        );
        return { ...state, agentState: "responding", activityDescription: "Generating response...", feed };
      }
      const id = uid("assistant");
      return {
        ...state,
        agentState: "responding",
        activityDescription: "Generating response...",
        activeStreamingAssistantId: id,
        feed: [
          ...state.feed,
          {
            id,
            kind: "assistant",
            text: chunk,
            streaming: true,
            reasoning: state.reasoning.visible ? state.activeReasoningBuffer || undefined : undefined,
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "text_complete": {
      const full = String(d.content || "");
      if (state.activeStreamingAssistantId) {
        const feed = state.feed.map((entry) =>
          entry.id === state.activeStreamingAssistantId && entry.kind === "assistant"
            ? { ...entry, text: full || entry.text, streaming: false }
            : entry,
        );
        return {
          ...state,
          activeStreamingAssistantId: null,
          activeReasoningBuffer: "",
          feed,
        };
      }
      if (!full) return state;
      return {
        ...state,
        activeReasoningBuffer: "",
        feed: [
          ...state.feed,
          {
            id: uid("assistant"),
            kind: "assistant",
            text: full,
            streaming: false,
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "tool_call_start": {
      const callId = String(d.call_id || uid("call"));
      const existing = state.feed.some(
        (entry) => entry.kind === "tool" && entry.tool.call_id === callId,
      );
      if (existing) return state;
      const tool: ToolCallRecord = {
        call_id: callId,
        name: String(d.name || "unknown"),
        tool_kind: d.tool_kind ? String(d.tool_kind) : null,
        arguments: (d.arguments as Record<string, unknown>) || {},
        raw_arguments: (d.raw_arguments as Record<string, unknown>) || undefined,
        status: "running",
        startedAt: Date.now(),
        progressLines: [],
      };
      const toolName = String(d.name || "unknown");
      return {
        ...state,
        agentState: "running",
        activityDescription: `Running ${toolName.replace(/_/g, " ")}...`,
        activeStreamingAssistantId: null,
        feed: [
          ...state.feed,
          { id: uid("tool"), kind: "tool", tool, timestamp: ev.timestamp },
        ],
      };
    }

    case "tool_progress": {
      const callId = String(d.call_id || "");
      const chunk = String(d.chunk || "").trim();
      if (!callId || !chunk) return state;
      const feed = state.feed.map((entry) => {
        if (entry.kind !== "tool" || entry.tool.call_id !== callId) return entry;
        const newLines = chunk.split(/\r?\n/).filter((l) => l.trim().length > 0);
        const combined = [...entry.tool.progressLines, ...newLines].slice(-80);
        return { ...entry, tool: { ...entry.tool, progressLines: combined } };
      });
      return { ...state, feed };
    }

    case "tool_call_complete": {
      const callId = String(d.call_id || "");
      const name = String(d.name || "unknown");
      const success = Boolean(d.success);
      const metadata = (d.metadata as Record<string, unknown>) || {};
      const feed = state.feed.map((entry) => {
        if (entry.kind !== "tool" || entry.tool.call_id !== callId) return entry;
        return {
          ...entry,
          tool: {
            ...entry.tool,
            status: success ? ("completed" as const) : ("failed" as const),
            completedAt: Date.now(),
            success,
            output: typeof d.output === "string" ? d.output : "",
            error: d.error ? String(d.error) : null,
            metadata,
            diff: typeof d.diff === "string" ? d.diff : null,
            truncated: Boolean(d.truncated),
            exit_code: typeof d.exit_code === "number" ? d.exit_code : null,
            execution_status: d.execution_status ? String(d.execution_status) : null,
            verification: (d.verification as Record<string, unknown>) || {},
          },
        };
      });
      const nextPlan =
        name === "plan" && Array.isArray(metadata.steps)
          ? (metadata as unknown as PlanSnapshot)
          : state.plan;
      return { ...state, agentState: "thinking", activityDescription: "Processing tool result...", plan: nextPlan, feed };
    }

    case "plan_updated": {
      return { ...state, plan: (d as unknown as PlanSnapshot) || {} };
    }

    case "usage": {
      const turnUsage = (d.turn_usage || d.usage || {}) as Record<string, number>;
      return {
        ...state,
        contextTokens: typeof d.context_tokens === "number" ? d.context_tokens : state.contextTokens,
        contextWindow: typeof d.context_window === "number" ? d.context_window : state.contextWindow,
        contextUtilization:
          typeof d.context_utilization === "number" ? d.context_utilization : state.contextUtilization,
        contextState: (d.context_state as AppState["contextState"]) ?? state.contextState,
        turnTokens: typeof turnUsage.total_tokens === "number" ? turnUsage.total_tokens : state.turnTokens,
      };
    }

    case "compaction_done": {
      const prev = ((d.previous_utilization as number) || 0) * 100;
      const next = ((d.new_utilization as number) || 0) * 100;
      return {
        ...state,
        feed: [
          ...state.feed,
          {
            id: uid("notice"),
            kind: "notice",
            level: "info",
            text: `Context compacted: ${prev.toFixed(1)}% -> ${next.toFixed(1)}% (${d.messages_compacted ?? 0} compacted, ${d.messages_preserved ?? 0} preserved)`,
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "approval_request": {
      const req = d as unknown as ApprovalRequestPayload;
      let matched = false;
      const feed = [...state.feed];
      for (let i = feed.length - 1; i >= 0; i--) {
        const entry = feed[i]!;
        if (
          entry.kind === "tool" &&
          entry.tool.status === "running" &&
          (!req.tool_name || entry.tool.name === req.tool_name)
        ) {
          feed[i] = {
            ...entry,
            tool: { ...entry.tool, status: "awaiting_approval" },
          };
          matched = true;
          break;
        }
      }
      if (!matched) {
        for (let i = feed.length - 1; i >= 0; i--) {
          const entry = feed[i]!;
          if (entry.kind === "tool" && entry.tool.status === "running") {
            feed[i] = {
              ...entry,
              tool: { ...entry.tool, status: "awaiting_approval" },
            };
            break;
          }
        }
      }
      return {
        ...state,
        agentState: "awaiting_approval",
        activityDescription: `Awaiting approval for ${req.tool_name}`,
        pendingApproval: req,
        feed,
      };
    }

    case "approval_resolved": {
      const reqId = String(d.request_id || "");
      const approved = Boolean(d.approved);
      const actionLabel = String(d.action || "");
      const nextPending =
        state.pendingApproval?.request_id === reqId ? null : state.pendingApproval;
      const updatedFeed = state.feed.map((entry) => {
        if (entry.kind === "tool" && entry.tool.status === "awaiting_approval") {
          return {
            ...entry,
            tool: {
              ...entry.tool,
              status: approved ? ("running" as const) : ("cancelled" as const),
            },
          };
        }
        return entry;
      });
      return {
        ...state,
        agentState: nextPending ? "awaiting_approval" : "running",
        activityDescription: approved ? "Executing approved action..." : "Action blocked",
        pendingApproval: nextPending,
        feed: [
          ...updatedFeed,
          {
            id: uid("notice"),
            kind: "notice",
            level: approved ? "success" : "warning",
            text: approved
              ? `Approved (${actionLabel.replace("_", " ")})`
              : actionLabel === "cancel"
                ? "Approval cancelled — no execution performed"
                : "Rejected — operation blocked",
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "agent_end": {
      const summary = (d.summary || {}) as Record<string, any>;
      const interrupted = Boolean(d.interruption_type);
      const completed = Boolean(summary.completed);
      // Close any streaming assistant block cleanly
      let feed = state.feed.map((entry) => {
        if (entry.kind === "assistant" && entry.streaming) {
          return { ...entry, streaming: false };
        }
        if (entry.kind === "tool" && entry.tool.status === "running" && interrupted) {
          return { ...entry, tool: { ...entry.tool, status: "cancelled" as const } };
        }
        return entry;
      });
      feed = [
        ...feed,
        {
          id: uid("summary"),
          kind: "turn_summary",
          completed,
          interrupted,
          files_inspected: Number(summary.files_inspected || 0),
          files_modified: Number(summary.files_modified || 0),
          tests_passed: (summary.tests_passed as [number, number] | null) || null,
          interruption_reason: d.interruption_reason ? String(d.interruption_reason) : null,
          timestamp: ev.timestamp,
        },
      ];
      return {
        ...state,
        agentState: "idle",
        activityDescription: "",
        activeStreamingAssistantId: null,
        activeReasoningBuffer: "",
        pendingApproval: null,
        feed,
      };
    }

    case "agent_error": {
      const feed = state.feed.map((entry) =>
        entry.kind === "assistant" && entry.streaming
          ? { ...entry, streaming: false }
          : entry,
      );
      return {
        ...state,
        agentState: "idle",
        activityDescription: "",
        activeStreamingAssistantId: null,
        activeReasoningBuffer: "",
        feed: [
          ...feed,
          {
            id: uid("notice"),
            kind: "notice",
            level: "error",
            text: String(d.error || "Unknown agent error"),
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "mode_changed": {
      return {
        ...state,
        executionMode: (d.execution_mode as ExecutionModeValue) || state.executionMode,
        executionModeLabel: String(d.label || state.executionModeLabel),
      };
    }

    case "approval_policy_changed": {
      return {
        ...state,
        approvalPolicy: (d.approval_policy as ApprovalPolicyValue) || state.approvalPolicy,
        approvalPolicyLabel: String(d.label || state.approvalPolicyLabel),
      };
    }

    case "model_changed": {
      const model = String(d.model || state.model);
      const warning = d.warning ? String(d.warning) : null;
      const feed = warning
        ? [
            ...state.feed,
            {
              id: uid("notice"),
              kind: "notice" as const,
              level: "warning" as const,
              text: warning,
              timestamp: ev.timestamp,
            },
          ]
        : state.feed;
      return { ...state, model, feed };
    }

    case "thinking_changed": {
      return {
        ...state,
        reasoning: {
          enabled: Boolean(d.enabled),
          visible: Boolean(d.visible),
          effort: (d.effort as ReasoningConfigState["effort"]) ?? null,
          max_tokens: typeof d.max_tokens === "number" ? d.max_tokens : null,
        },
      };
    }

    case "cwd_changed": {
      return {
        ...state,
        cwd: String(d.cwd || state.cwd),
        workspaceName: String(d.workspace_name || state.workspaceName),
        gitBranch: (d.git_branch as string | null) ?? null,
        feed: [
          ...state.feed,
          {
            id: uid("notice"),
            kind: "notice",
            level: "info",
            text: `Working directory switched to ${d.cwd}`,
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "session_switched": {
      const snap = d as unknown as SessionSnapshot & {
        action?: string;
        previous_short_id?: string;
        checkpoint_label?: string;
      };
      const next = applySnapshot(state, snap, true);
      let noticeText = `Switched to session ${snap.short_id}`;
      if (snap.action === "cleared") {
        noticeText = snap.previous_short_id
          ? `Conversation cleared (previous session saved as ${snap.previous_short_id})`
          : "Conversation cleared.";
      } else if (snap.action === "rewound") {
        noticeText = `Rewound to checkpoint '${snap.checkpoint_label || ""}'`;
      } else if (snap.action === "resumed") {
        noticeText = `Resumed ${snap.short_id} — ${snap.title}`;
      }
      return {
        ...next,
        activeStreamingAssistantId: null,
        activeReasoningBuffer: "",
        pendingApproval: null,
        feed: [
          ...next.feed,
          {
            id: uid("notice"),
            kind: "notice",
            level: "info",
            text: noticeText,
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "checkpoint_saved": {
      return {
        ...state,
        feed: [
          ...state.feed,
          {
            id: uid("notice"),
            kind: "notice",
            level: "success",
            text: `Saved checkpoint '${d.label}' (${d.message_count} messages)`,
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    case "notice": {
      const msg = String(d.message || "");
      // Filter noisy startup init step notices once connected if trivial
      if (!msg) return state;
      if (!state.connected && d.level === "info") return state;
      return {
        ...state,
        feed: [
          ...state.feed,
          {
            id: uid("notice"),
            kind: "notice",
            level: (d.level as "info" | "warning" | "error" | "success") || "info",
            text: msg,
            timestamp: ev.timestamp,
          },
        ],
      };
    }

    default:
      return state;
  }
}
