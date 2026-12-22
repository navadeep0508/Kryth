import { z } from 'zod'

// â”€â”€â”€ Protocol types matching kryth/bridge/protocol.py â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export const BridgeEventSchema = z.object({
  protocol: z.string().optional(),
  type: z.string(),
  seq: z.number().optional(),
  timestamp: z.string().optional(),
  data: z.record(z.string(), z.unknown()).default({}),
  request_id: z.string().nullable().optional(),
  service_epoch: z.string().optional(),
})

export type BridgeEvent = z.infer<typeof BridgeEventSchema>

// â”€â”€â”€ Specific event data types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export type BrowserTarget = 'internal' | 'external' | 'auto'

export interface BrowserExtensionStatusData {
  target: BrowserTarget
  connected: boolean
  version?: string | null
  readiness: string
  message: string
  edge?: {
    connected: boolean
    version?: string | null
    readiness: string
    extension_id?: string
    store_url?: string
  }
}

export interface SessionReadyData {
  session_id: string
  service_epoch: string
  protocol?: string
  cwd?: string
  workspace_name?: string
  git_branch?: string | null
  model?: string
  provider?: string
  execution_mode?: string
  approval_policy?: string
  browser_target?: BrowserTarget
  agent_state?: string
  context_window?: number
  context_tokens?: number
  context_utilization?: number
  turn_tokens?: number
  pending_user_inputs?: UserInputRequestData[]
  in_flight_tool_calls?: Array<{
    call_id: string
    name: string
    arguments?: Record<string, unknown>
  }>
  pending_mcp_auths?: Array<{
    server_name?: string
    server_url?: string
    auth_type?: string
    auth_url?: string | null
    status?: string
    in_chat?: boolean
  }>
  plan?: {
    steps?: Array<{
      id?: string
      title?: string
      content?: string
      status: 'pending' | 'in_progress' | 'completed' | 'cancelled' | 'done' | 'skipped' | 'failed'
    }>
  } | null
}

export type UserInputType = 'text' | 'secret' | 'confirm'

export interface UserInputRequestData {
  session_id: string
  request_id: string
  question: string
  options: string[]
  multi_select: boolean
  input_type: UserInputType
  allow_custom: boolean
  source?: string
  url?: string
}

export interface UserInputSummary {
  request_id: string
  question: string
  summary: string
  skipped: boolean
  isSecret?: boolean
}

export interface ProviderInfo {
  name: string
  label?: string
  configured?: boolean
  models?: string[]
}

export interface TextDeltaData {
  content: string
}

export type ActionVerb =
  | 'Analyzed'
  | 'Updated'
  | 'Created'
  | 'Ran'
  | 'Searched'
  | 'Skipped'
  | 'Asked'

export interface ToolCallStartData {
  call_id: string
  name: string
  arguments: Record<string, unknown>
  raw_arguments?: Record<string, unknown>
  task_id?: string | null
  cycle_id?: string
  cycle_title?: string
  label?: string
  actionVerb?: ActionVerb
  filePath?: string | null
  fileName?: string | null
  fileExt?: string | null
  lineRange?: string | null
  details?: Record<string, unknown>
}

export interface FileDiffAttachment {
  type: 'file_diff'
  path: string
  diff: string
  is_new_file: boolean
  additions: number
  deletions: number
  original_content: string
  modified_content: string
}

export interface ToolCallCompleteData {
  call_id: string
  name: string
  success: boolean
  output: string | null
  error: string | null
  diff: FileDiffAttachment | null
  attachments?: unknown[]
  exit_code: number | null
  metadata: Record<string, unknown>
  truncated: boolean
  execution_status: string | null
  duration_ms?: number | null
  task_id?: string | null
  cycle_id?: string
  cycle_title?: string
  label?: string
  actionVerb?: ActionVerb
  filePath?: string | null
  fileName?: string | null
  fileExt?: string | null
  lineRange?: string | null
  details?: Record<string, unknown>
}

export interface CycleActivityEventData {
  phase: 'start' | 'complete'
  cycle_id: string
  cycle_title?: string
  call_id: string
  name: string
  task_id?: string | null
  label: string
  actionVerb?: ActionVerb
  filePath?: string | null
  fileName?: string | null
  fileExt?: string | null
  lineRange?: string | null
  status?: 'running' | 'complete' | 'error'
  success?: boolean
  exit_code?: number | null
  duration_ms?: number | null
  arguments?: Record<string, unknown>
  details?: Record<string, unknown>
  diff?: FileDiffAttachment | null
}

export interface MilestoneTextEventData {
  content: string
  cycle_id?: string | null
  task_id?: string | null
}

export interface FileChangeItem {
  path: string
  additions: number
  deletions: number
  is_new_file?: boolean
  diff?: string
  original_content?: string
  modified_content?: string
}

export interface FileChangesSummaryEventData {
  totalFiles: number
  additions: number
  deletions: number
  files: FileChangeItem[]
}

export interface PlanGateClosedEventData {
  request_ids?: string[]
  reason?: string
}

export interface AgentErrorData {
  error?: string
  message?: string
  error_id?: string
  details?: Record<string, unknown>
}

export type BrowserTaskLifecycleState =
  | 'created'
  | 'running'
  | 'paused'
  | 'recovering'
  | 'verifying'
  | 'authentication_required'
  | 'otp_required'
  | 'captcha_required'
  | 'waiting_for_user'
  | 'completed'
  | 'failed'
  | 'cancelled'

export interface ArtifactEventData {
  artifact_type: 'task' | 'implementation_plan' | 'walkthrough'
  title: string
  summary: string
  relative_path: string
  file_path: string
  content: string
  updated_at: string
  tests_passed?: boolean | null
  task_id?: string | null
  active_task_id?: string | null
  active_task_label?: string | null
  done_count?: number
  total_count?: number
  tasks?: Array<{ id?: string; label?: string; text?: string; status?: string }>
}

export interface PlanGateData {
  request_id: string
  summary?: string
  plan_path?: string
  task_path?: string
  plan_content?: string
  call_id?: string
}

export interface ReviewCommentData {
  line: number
  comment: string
  quote?: string
}

export interface AgentEndData {
  response: string | null
  usage: TokenUsage | null
  execution_status: string | null
  task_checkpoint: Record<string, unknown> | null
  interruption_type: string | null
  interruption_reason: string | null
}

export interface TokenUsage {
  input_tokens: number
  output_tokens: number
  total_tokens: number
}

export interface UsageData {
  usage: TokenUsage
  turn_usage: TokenUsage
}

export interface ContextBudgetData {
  context_budget: {
    used?: number
    limit?: number
    utilization?: number
    estimated_input_tokens?: number
    input_budget?: number
    context_window?: number
    reserved_output_tokens?: number
    status?: string
  }
}

// â”€â”€â”€ Command types â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export interface CommandRequest {
  type: string
  id?: string
  payload?: Record<string, unknown>
}

// â”€â”€â”€ Discovery file â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export const BridgeInfoSchema = z.object({
  port: z.number(),
  pid: z.number(),
  service_epoch: z.string(),
  started_at: z.string(),
  protocol: z.string(),
})

export type BridgeInfo = z.infer<typeof BridgeInfoSchema>

export type BridgeTransportMessage =
  | { kind: 'event'; event: unknown }
  | { kind: 'disconnected'; reason: string }

// â”€â”€â”€ Message types for the conversation panel â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export type MessageRole = 'user' | 'assistant' | 'tool' | 'system'

export interface ImageAttachment {
  name: string
  data_url: string
}

export interface ConversationMessage {
  id: string
  role: MessageRole
  content: string
  timestamp: Date
  toolCalls?: ToolCallRecord[]
  images?: ImageAttachment[]
  questionSummary?: UserInputSummary
  isStreaming?: boolean
}

export interface ToolCallRecord {
  call_id: string
  name: string
  arguments: Record<string, unknown>
  result?: ToolCallCompleteData
  status: 'running' | 'complete' | 'error'
  startedAt: Date
  completedAt?: Date
}

// â”€â”€â”€ Session â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

export interface SessionListItem {
  session_id: string
  title: string
  created_at: string
  updated_at: string
  cwd: string
}

export interface ToolInfo {
  name: string
  kind: string
  description: string
}

export interface CheckpointInfo {
  id: string
  label?: string | null
  turn: number
  message_count: number
  created_at: string
  auto: boolean
}

export interface SessionStats {
  session_id: string
  turns: number
  messages: number
  checkpoints: number
  created_at: string
  prompt_tokens: number
  completion_tokens: number
  cached_tokens: number
  total_tokens: number
}

export interface DoctorInfo {
  config_dir: string
  config_exists: boolean
  stored_providers: string[]
  active_provider: string
  model: string
  api_key_set: boolean
  base_url: string
  errors: string[]
}

export interface MCPToolSummary {
  name: string
  description: string
  read_only_hint?: boolean | null
  destructive_hint?: boolean | null
  idempotent_hint?: boolean | null
  mutating?: boolean
}

export interface MCPPoolInfo {
  active_stdio: number
  max_active_mcp_servers: number
  default_idle_timeout_sec: number
}

export interface MCPTestResult {
  name: string
  ok: boolean
  latency_ms: number
  tool_count?: number
  message?: string
  auth_required?: boolean
  auth_type?: string | null
  discovered_tools: MCPToolSummary[]
}

export interface MCPAuthState {
  pendingAuthServer: string | null
  serverUrl?: string | null
  authUrl: string | null
  authType: 'oauth' | 'bearer' | null
  authStatus:
    | 'idle'
    | 'pending'
    | 'waiting_for_browser'
    | 'bearer_required'
    | 'authenticated'
    | 'error'
  inChat?: boolean
  errorMessage?: string | null
}

export interface MCPServerItem {
  name: string
  status: string
  connected?: boolean
  tools: number
  tool_names: string[]
  cached_tools?: MCPToolSummary[]
  discovered_tools?: MCPToolSummary[]
  cached?: boolean
  enabled: boolean
  eager?: boolean
  transport: string
  command: string
  args?: string[]
  url: string
  last_used_at?: number | null
  idle_remaining_sec?: number | null
  idle_timeout_sec?: number
  env_keys?: string[]
  auth_required?: boolean
  auth_type?: 'oauth' | 'bearer' | string | null
  authenticated?: boolean
  last_error?: string | null
}

export interface CatalogItem {
  id: string
  kind: 'mcp' | 'skill' | string
  name: string
  tagline: string
  description: string
  publisher: string
  verified: boolean
  category: string
  runtime_or_scope: string
  required_env: string[]
  default_command?: string | null
  default_args: string[]
  default_url?: string | null
  homepage_url?: string | null
  repository_url?: string | null
  source?: string | null
  installed: boolean
  connected: boolean
}

export interface SkillItem {
  name: string
  description: string
  scope: 'workspace' | 'user' | 'builtin' | string
  path?: string
  base_dir: string
  license?: string | null
  compatibility?: string | null
  allowed_tools?: string[]
  metadata?: Record<string, string>
  resources?: string[]
  enabled: boolean
  // Provenance surfaced from SKILL.md `metadata:` for the Skills Hub.
  author?: string | null
  version?: string | null
  source?: string | null
}

/** A skill name defined in more than one scope root; the higher-precedence copy wins. */
export interface SkillConflict {
  name: string
  kept_scope: string
  kept_path: string
  shadowed: { scope: string; path: string; enabled?: string }[]
}

export interface SkillDetailData extends SkillItem {
  body: string
  resources: string[]
  resource_path?: string | null
  resource_content?: string | null
  truncated?: boolean
}

export interface SkillSearchHit {
  name: string
  source: string
  description?: string
  url?: string | null
}

export interface SkillInspectCandidate {
  name: string
  description: string
  allowed_tools?: string[]
  rel_path?: string
}

export interface SkillLinkInspection {
  parsed: {
    raw: string
    kind: string
    normalized_source: string
    owner?: string | null
    repo?: string | null
    branch?: string | null
    subpath?: string | null
    skill_hint?: string | null
    direct_url?: string | null
    local_path?: string | null
  }
  skills: SkillInspectCandidate[]
  count: number
  error?: string
}

export interface HubExtensionMetadata {
  id: string
  name: string
  description: string
  kind: string
  category: string
  author?: string | null
  version: string
  source_type: string
  source_url?: string | null
  homepage_url?: string | null
  repository_url?: string | null
  tags: string[]
  required_env_vars: string[]
  transport?: string | null
  command?: string | null
  args: string[]
  url?: string | null
  installable: boolean
}



export interface ComputerActionRequestData {
  request_id: string
  action: string
  params: Record<string, unknown>
}

export interface ComputerActionResponseData {
  request_id: string
  ok: boolean
  result?: Record<string, unknown> | null
  error?: string | null
}


