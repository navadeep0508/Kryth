/**
 * Structured JSON protocol types matching `kryth/bridge/protocol.py`.
 * Shared contract for OpenTUI and Vulcan Code desktop clients.
 */

export const PROTOCOL_VERSION = "1.0";

export type ExecutionModeValue = "auto" | "manual" | "plan" | "accept_edits";
export type ApprovalPolicyValue =
  | "on_request"
  | "on_fail"
  | "auto"
  | "auto_edit"
  | "never"
  | "yolo";

export type ApprovalActionValue =
  | "allow_once"
  | "allow_session"
  | "reject"
  | "cancel";

export type AgentStateValue =
  | "idle"
  | "thinking"
  | "responding"
  | "running"
  | "awaiting_approval";

export interface ReasoningConfigState {
  enabled: boolean;
  visible: boolean;
  effort: "minimal" | "low" | "medium" | "high" | null;
  max_tokens: number | null;
}

export interface PlanStep {
  id: string;
  content: string;
  status: "pending" | "completed" | "failed" | string;
}

export interface BenchmarkPhase {
  id: string;
  description: string;
  status: string;
}

export interface PlanSnapshot {
  steps?: PlanStep[];
  completed?: number;
  total?: number;
  task_id?: string | null;
  task_status?: string;
  pending?: number;
  failed?: number;
  benchmark_phases?: BenchmarkPhase[];
  benchmark_completed?: number;
  benchmark_total?: number;
  benchmark_verified?: number;
}

export interface HistoryPreviewItem {
  role: "user" | "assistant";
  content: string;
  tool_calls?: string[];
}

export interface SessionSnapshot {
  session_id: string;
  short_id: string;
  title: string;
  cwd: string;
  workspace_name: string;
  git_branch: string | null;
  model: string;
  provider: string;
  execution_mode: ExecutionModeValue;
  execution_mode_label: string;
  execution_mode_summary: string;
  approval_policy: ApprovalPolicyValue;
  approval_policy_label: string;
  approval_policy_summary: string;
  approval_policy_risk: string;
  context_window: number;
  context_tokens: number;
  context_utilization: number;
  context_state: "ok" | "overflow" | "unavailable" | null;
  turn_tokens: number;
  reasoning: ReasoningConfigState;
  turns: number;
  message_count: number;
  resumed: boolean;
  requested_resume: string | null;
  history_preview: HistoryPreviewItem[];
  plan: PlanSnapshot;
  agent_state: AgentStateValue;
  upgrade_notice: string | null;
}

export interface ApprovalRequestPayload {
  request_id: string;
  tool_name: string;
  description: string;
  command: string | null;
  affected_paths: string[];
  diff: string | null;
  is_new_file: boolean;
  is_dangerous: boolean;
  risk_level: "low" | "medium" | "high" | "critical" | string;
  shell_type: string;
  params: Record<string, unknown>;
  session_scope: string;
}

export interface ToolCallRecord {
  call_id: string;
  name: string;
  tool_kind: string | null;
  arguments: Record<string, unknown>;
  raw_arguments?: Record<string, unknown>;
  status: "pending" | "running" | "completed" | "failed" | "cancelled" | "awaiting_approval";
  startedAt: number;
  completedAt?: number;
  progressLines: string[];
  success?: boolean;
  output?: string;
  error?: string | null;
  metadata?: Record<string, unknown>;
  diff?: string | null;
  truncated?: boolean;
  exit_code?: number | null;
  execution_status?: string | null;
  verification?: Record<string, unknown>;
}

export interface SessionListItem {
  session_id: string;
  short_id: string;
  title: string;
  cwd: string;
  model: string;
  turns: number;
  message_count: number;
  created_at: string;
  updated_at: string;
  current: boolean;
}

export interface CheckpointListItem {
  id: string;
  label: string;
  turn: number;
  message_count: number;
  created_at: string;
  auto: boolean;
}

export interface ProviderListItem {
  name: string;
  type: string;
  base_url: string;
  active: boolean;
  configured: boolean;
}

export interface ToolInfoItem {
  name: string;
  kind: string;
  description: string;
}

export interface McpClientItem {
  name: string;
  status: string;
  tools: number;
}

export interface BridgeEvent {
  protocol: string;
  type: string;
  seq: number;
  timestamp: string;
  request_id?: string;
  data: Record<string, any>;
}

export interface CommandRequest {
  protocol?: string;
  id?: string;
  type: string;
  payload: Record<string, unknown>;
}
