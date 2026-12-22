/**
 * Central startup lifecycle state machine for KRYTH Desktop.
 *
 * The Agent Workspace may only render when the lifecycle has reached
 * WORKSPACE_READY *and* the bridge readiness contract reports READY.
 * Every transition goes through `reduceLifecycle`, so stale asynchronous
 * events (a late VERIFIED after a disconnect, for example) can never restore
 * readiness on their own.
 */

export type LifecycleState =
  | "BOOTING"
  | "INITIALIZING"
  | "CONNECTING"
  | "VERIFYING"
  | "BRIDGE_ERROR"
  | "BRIDGE_READY"
  | "ONBOARDING"
  | "RESTORING"
  | "WORKSPACE_READY"
  | "DISCONNECTED"
  | "RECOVERING";

export type BridgeReadinessStatus = "UNKNOWN" | "PENDING" | "READY" | "ERROR";

export type BridgeCheckId =
  | "ipc"
  | "runtimeProcess"
  | "handshake"
  | "protocol"
  | "runtimeHealth"
  | "agentService";

export type BridgeCheckState = "pending" | "verified" | "failed";

export interface BridgeCheck {
  id: BridgeCheckId;
  label: string;
  status: BridgeCheckState;
  detail?: string;
}

export interface BridgeReadiness {
  status: BridgeReadinessStatus;
  checks: BridgeCheck[];
}

export const BRIDGE_CHECK_LABELS: Record<BridgeCheckId, string> = {
  ipc: "Native IPC initialized",
  runtimeProcess: "Runtime process available",
  handshake: "Runtime handshake",
  protocol: "Protocol compatibility",
  runtimeHealth: "Runtime health",
  agentService: "Agent service readiness",
};

export const MANDATORY_BRIDGE_CHECKS: BridgeCheckId[] = [
  "ipc",
  "runtimeProcess",
  "handshake",
  "protocol",
  "runtimeHealth",
  "agentService",
];

export type LifecycleEvent =
  | "INITIALIZED"
  | "CONNECT_STARTED"
  | "BRIDGE_CONNECTED"
  | "BRIDGE_FAILED"
  | "VERIFIED"
  | "VERIFY_FAILED"
  | "ONBOARDING_STARTED"
  | "ONBOARDING_COMPLETE"
  | "RESTORE_STARTED"
  | "RESTORED"
  | "DISCONNECTED"
  | "RECOVER_STARTED";

/**
 * Pure lifecycle transition table. An event that is not valid for the current
 * state leaves the state unchanged.
 */
export function reduceLifecycle(state: LifecycleState, event: LifecycleEvent): LifecycleState {
  switch (state) {
    case "BOOTING":
      if (event === "INITIALIZED") return "INITIALIZING";
      if (event === "CONNECT_STARTED") return "CONNECTING";
      if (event === "BRIDGE_FAILED") return "BRIDGE_ERROR";
      return state;
    case "INITIALIZING":
      if (event === "CONNECT_STARTED") return "CONNECTING";
      if (event === "BRIDGE_FAILED") return "BRIDGE_ERROR";
      return state;
    case "CONNECTING":
      if (event === "BRIDGE_CONNECTED") return "VERIFYING";
      if (event === "BRIDGE_FAILED" || event === "DISCONNECTED") return "BRIDGE_ERROR";
      return state;
    case "VERIFYING":
      if (event === "VERIFIED") return "BRIDGE_READY";
      if (event === "VERIFY_FAILED" || event === "BRIDGE_FAILED" || event === "DISCONNECTED") {
        return "BRIDGE_ERROR";
      }
      return state;
    case "BRIDGE_READY":
      if (event === "ONBOARDING_STARTED") return "ONBOARDING";
      if (event === "RESTORE_STARTED") return "RESTORING";
      if (event === "BRIDGE_FAILED" || event === "DISCONNECTED") return "BRIDGE_ERROR";
      return state;
    case "ONBOARDING":
      if (event === "ONBOARDING_COMPLETE") return "RESTORING";
      if (event === "BRIDGE_FAILED" || event === "DISCONNECTED") return "BRIDGE_ERROR";
      return state;
    case "RESTORING":
      if (event === "RESTORED") return "WORKSPACE_READY";
      if (event === "BRIDGE_FAILED" || event === "DISCONNECTED") return "BRIDGE_ERROR";
      return state;
    case "WORKSPACE_READY":
      if (event === "DISCONNECTED" || event === "BRIDGE_FAILED") return "DISCONNECTED";
      return state;
    case "DISCONNECTED":
      if (event === "RECOVER_STARTED" || event === "CONNECT_STARTED") return "RECOVERING";
      if (event === "BRIDGE_CONNECTED") return "VERIFYING";
      return state;
    case "RECOVERING":
      if (event === "BRIDGE_CONNECTED") return "VERIFYING";
      if (event === "BRIDGE_FAILED") return "BRIDGE_ERROR";
      return state;
    case "BRIDGE_ERROR":
      if (event === "RECOVER_STARTED" || event === "CONNECT_STARTED") return "RECOVERING";
      if (event === "BRIDGE_CONNECTED") return "VERIFYING";
      return state;
    default:
      return state;
  }
}

export function bridgeReadinessFromChecks(
  states: Partial<Record<BridgeCheckId, BridgeCheckState>>,
  details: Partial<Record<BridgeCheckId, string>> = {},
): BridgeReadiness {
  const checks: BridgeCheck[] = MANDATORY_BRIDGE_CHECKS.map((id) => ({
    id,
    label: BRIDGE_CHECK_LABELS[id],
    status: states[id] ?? "pending",
    detail: details[id],
  }));
  let status: BridgeReadinessStatus = "PENDING";
  if (checks.some((check) => check.status === "failed")) status = "ERROR";
  else if (checks.every((check) => check.status === "verified")) status = "READY";
  return { status, checks };
}

export function pendingChecks(): BridgeCheck[] {
  return MANDATORY_BRIDGE_CHECKS.map((id) => ({
    id,
    label: BRIDGE_CHECK_LABELS[id],
    status: "pending",
  }));
}

export function checksToStates(
  checks: BridgeCheck[],
): Partial<Record<BridgeCheckId, BridgeCheckState>> {
  const states: Partial<Record<BridgeCheckId, BridgeCheckState>> = {};
  for (const check of checks) states[check.id] = check.status;
  return states;
}

/**
 * Rendering invariant. Keep this as the single source of truth for whether the
 * Agent Workspace may mount.
 */
export function canRenderAgentWorkspace(
  state: LifecycleState,
  bridgeStatus: BridgeReadinessStatus,
): boolean {
  return state === "WORKSPACE_READY" && bridgeStatus === "READY";
}

export function isBridgeReady(state: LifecycleState): boolean {
  return (
    state === "BRIDGE_READY" ||
    state === "ONBOARDING" ||
    state === "RESTORING" ||
    state === "WORKSPACE_READY"
  );
}

export function lifecycleStatusLabel(state: LifecycleState): string {
  switch (state) {
    case "BOOTING":
    case "INITIALIZING":
      return "Initializing application";
    case "CONNECTING":
      return "Establishing native connection";
    case "VERIFYING":
      return "Verifying runtime readiness";
    case "RECOVERING":
      return "Reconnecting to KRYTH Runtime";
    case "BRIDGE_ERROR":
      return "Runtime connection unavailable";
    case "BRIDGE_READY":
    case "ONBOARDING":
    case "RESTORING":
    case "WORKSPACE_READY":
      return "Ready";
    case "DISCONNECTED":
      return "Runtime connection lost";
    default:
      return "Initializing application";
  }
}

export interface BrowserLifecycleInput {
  connected: boolean;
  connecting: boolean;
  connectionError: string | null;
  onboardingCompleted: boolean;
}

export interface BrowserLifecycle {
  state: LifecycleState;
  bridgeStatus: BridgeReadinessStatus;
  checks: BridgeCheck[];
  readiness: BridgeReadiness;
}

/**
 * Synchronous derivation for the browser preview (outside the Tauri shell) and
 * for unit tests. The native app always goes through the verified runtime path.
 */
export function deriveBrowserLifecycle(input: BrowserLifecycleInput): BrowserLifecycle {
  let state: LifecycleState;
  if (input.connectionError) state = "BRIDGE_ERROR";
  else if (input.connecting) state = "CONNECTING";
  else if (input.connected) state = input.onboardingCompleted ? "WORKSPACE_READY" : "ONBOARDING";
  else state = "CONNECTING";

  const states: Partial<Record<BridgeCheckId, BridgeCheckState>> = {};
  for (const id of MANDATORY_BRIDGE_CHECKS) {
    if (input.connectionError) states[id] = id === "ipc" ? "failed" : "pending";
    else if (input.connected) states[id] = "verified";
    else states[id] = "pending";
  }
  const readiness = bridgeReadinessFromChecks(states);

  let bridgeStatus: BridgeReadinessStatus;
  if (input.connectionError) bridgeStatus = "ERROR";
  else if (state === "CONNECTING") bridgeStatus = "PENDING";
  else bridgeStatus = readiness.status;

  return { state, bridgeStatus, checks: readiness.checks, readiness };
}
