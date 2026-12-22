import { describe, expect, it } from "vitest";
import {
  bridgeReadinessFromChecks,
  canRenderAgentWorkspace,
  deriveBrowserLifecycle,
  MANDATORY_BRIDGE_CHECKS,
  reduceLifecycle,
  type BridgeCheckId,
  type BridgeCheckState,
  type LifecycleEvent,
  type LifecycleState,
} from "./lifecycle";

function allVerified(): Record<BridgeCheckId, BridgeCheckState> {
  const states = {} as Record<BridgeCheckId, BridgeCheckState>;
  for (const id of MANDATORY_BRIDGE_CHECKS) states[id] = "verified";
  return states;
}

function run(events: LifecycleEvent[], start: LifecycleState = "BOOTING"): LifecycleState {
  return events.reduce((state, event) => reduceLifecycle(state, event), start);
}

describe("bridge readiness contract", () => {
  it("is PENDING until every mandatory check is verified", () => {
    const partial = allVerified();
    partial.agentService = "pending";
    expect(bridgeReadinessFromChecks(partial).status).toBe("PENDING");
    expect(bridgeReadinessFromChecks(allVerified()).status).toBe("READY");
  });

  it("is ERROR when any mandatory check fails", () => {
    const failed = allVerified();
    failed.protocol = "failed";
    const readiness = bridgeReadinessFromChecks(failed);
    expect(readiness.status).toBe("ERROR");
    expect(readiness.checks.find((check) => check.id === "protocol")?.status).toBe("failed");
  });
});

describe("workspace rendering invariant", () => {
  it("renders the workspace only when state is WORKSPACE_READY and bridge is READY", () => {
    expect(canRenderAgentWorkspace("WORKSPACE_READY", "READY")).toBe(true);
    expect(canRenderAgentWorkspace("WORKSPACE_READY", "PENDING")).toBe(false);
    expect(canRenderAgentWorkspace("BRIDGE_READY", "READY")).toBe(false);
    expect(canRenderAgentWorkspace("ONBOARDING", "READY")).toBe(false);
    expect(canRenderAgentWorkspace("DISCONNECTED", "READY")).toBe(false);
    expect(canRenderAgentWorkspace("VERIFYING", "READY")).toBe(false);
  });
});

describe("lifecycle transitions", () => {
  it("runs the first-time user path through verified readiness and onboarding", () => {
    const state = run([
      "INITIALIZED",
      "CONNECT_STARTED",
      "BRIDGE_CONNECTED",
      "VERIFIED",
      "ONBOARDING_STARTED",
      "ONBOARDING_COMPLETE",
      "RESTORED",
    ]);
    expect(state).toBe("WORKSPACE_READY");
  });

  it("runs the returning user path to the workspace", () => {
    const state = run([
      "INITIALIZED",
      "CONNECT_STARTED",
      "BRIDGE_CONNECTED",
      "VERIFIED",
      "RESTORE_STARTED",
      "RESTORED",
    ]);
    expect(state).toBe("WORKSPACE_READY");
  });

  it("goes to BRIDGE_ERROR on connection or verification failure", () => {
    expect(run(["INITIALIZED", "CONNECT_STARTED", "BRIDGE_FAILED"])).toBe("BRIDGE_ERROR");
    expect(run(["INITIALIZED", "CONNECT_STARTED", "BRIDGE_CONNECTED", "VERIFY_FAILED"])).toBe(
      "BRIDGE_ERROR",
    );
  });

  it("never restores readiness from a stale event after a disconnect", () => {
    // Disconnect while verifying: a late VERIFIED must not advance the state.
    const verifying = run(["INITIALIZED", "CONNECT_STARTED", "BRIDGE_CONNECTED"]);
    expect(verifying).toBe("VERIFYING");
    const disconnected = reduceLifecycle(verifying, "DISCONNECTED");
    expect(disconnected).toBe("BRIDGE_ERROR");
    expect(reduceLifecycle(disconnected, "VERIFIED")).toBe("BRIDGE_ERROR");

    // Disconnect while ready: a late RESTORED must not mount the workspace.
    const restoring = run([
      "INITIALIZED",
      "CONNECT_STARTED",
      "BRIDGE_CONNECTED",
      "VERIFIED",
      "RESTORE_STARTED",
    ]);
    const lost = reduceLifecycle(restoring, "DISCONNECTED");
    expect(lost).toBe("BRIDGE_ERROR");
    expect(reduceLifecycle(lost, "RESTORED")).toBe("BRIDGE_ERROR");
  });

  it("blocks execution while disconnected and re-verifies before restoring", () => {
    const ready = run([
      "INITIALIZED",
      "CONNECT_STARTED",
      "BRIDGE_CONNECTED",
      "VERIFIED",
      "RESTORE_STARTED",
      "RESTORED",
    ]);
    expect(ready).toBe("WORKSPACE_READY");
    const disconnected = reduceLifecycle(ready, "DISCONNECTED");
    expect(disconnected).toBe("DISCONNECTED");
    expect(canRenderAgentWorkspace(disconnected, "READY")).toBe(false);

    const recovering = reduceLifecycle(disconnected, "RECOVER_STARTED");
    expect(recovering).toBe("RECOVERING");
    // A reconnect must pass through VERIFYING again, never straight to READY.
    expect(reduceLifecycle(recovering, "VERIFIED")).toBe("RECOVERING");
    const verifying = reduceLifecycle(recovering, "BRIDGE_CONNECTED");
    expect(verifying).toBe("VERIFYING");
    const reverified = reduceLifecycle(verifying, "VERIFIED");
    expect(reverified).toBe("BRIDGE_READY");
    const restoring = reduceLifecycle(reverified, "RESTORE_STARTED");
    expect(reduceLifecycle(restoring, "RESTORED")).toBe("WORKSPACE_READY");
  });

  it("keeps BRIDGE_READY distinct from WORKSPACE_READY", () => {
    const connected = run([
      "INITIALIZED",
      "CONNECT_STARTED",
      "BRIDGE_CONNECTED",
      "VERIFIED",
    ]);
    expect(connected).toBe("BRIDGE_READY");
    expect(connected).not.toBe("WORKSPACE_READY");
  });
});

describe("browser lifecycle derivation", () => {
  it("shows the workspace only when connected and onboarding is complete", () => {
    const ready = deriveBrowserLifecycle({
      connected: true,
      connecting: false,
      connectionError: null,
      onboardingCompleted: true,
    });
    expect(ready.state).toBe("WORKSPACE_READY");
    expect(canRenderAgentWorkspace(ready.state, ready.bridgeStatus)).toBe(true);

    const onboarding = deriveBrowserLifecycle({
      connected: true,
      connecting: false,
      connectionError: null,
      onboardingCompleted: false,
    });
    expect(onboarding.state).toBe("ONBOARDING");
    expect(onboarding.bridgeStatus).toBe("READY");
    expect(canRenderAgentWorkspace(onboarding.state, onboarding.bridgeStatus)).toBe(false);
  });

  it("shows an error state when the connection fails", () => {
    const failed = deriveBrowserLifecycle({
      connected: false,
      connecting: false,
      connectionError: "bridge down",
      onboardingCompleted: true,
    });
    expect(failed.state).toBe("BRIDGE_ERROR");
    expect(failed.bridgeStatus).toBe("ERROR");
    expect(canRenderAgentWorkspace(failed.state, failed.bridgeStatus)).toBe(false);
  });
});
