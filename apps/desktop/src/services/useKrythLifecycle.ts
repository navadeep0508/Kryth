import * as React from "react";
import { isTauriEnvironment, krythClient, krythNative } from "./krythClient";
import { useKrythStore } from "./krythStore";
import {
  bridgeReadinessFromChecks,
  canRenderAgentWorkspace,
  checksToStates,
  deriveBrowserLifecycle,
  isBridgeReady,
  pendingChecks,
  reduceLifecycle,
  type BridgeCheck,
  type BridgeReadinessStatus,
  type LifecycleEvent,
  type LifecycleState,
} from "./lifecycle";

export interface KrythLifecycleResult {
  state: LifecycleState;
  bridgeStatus: BridgeReadinessStatus;
  checks: BridgeCheck[];
  bridgeReady: boolean;
  canRenderWorkspace: boolean;
  error: string | null;
  retry: () => void;
}

/**
 * Single startup lifecycle controller for the KRYTH shell.
 *
 * Inside Tauri the bridge is verified through real native checks before
 * readiness is reported. Outside Tauri (browser preview and tests) the
 * lifecycle derives synchronously from the store connection flags.
 */
export function useKrythLifecycle(onboardingCompleted: boolean): KrythLifecycleResult {
  const connected = useKrythStore((state) => state.connected);
  const connecting = useKrythStore((state) => state.connecting);
  const connectionError = useKrythStore((state) => state.connectionError);
  const connect = useKrythStore((state) => state.connect);
  const restartBridge = useKrythStore((state) => state.restartBridge);
  const tauri = isTauriEnvironment();

  const [state, setState] = React.useState<LifecycleState>("BOOTING");
  const stateRef = React.useRef<LifecycleState>("BOOTING");
  stateRef.current = state;
  const [checks, setChecks] = React.useState<BridgeCheck[]>(() => pendingChecks());
  const verifySeqRef = React.useRef(0);
  const onboardingRef = React.useRef(onboardingCompleted);
  onboardingRef.current = onboardingCompleted;

  const applyEvent = React.useCallback((event: LifecycleEvent) => {
    setState((prev) => reduceLifecycle(prev, event));
  }, []);

  // Boot: initialize then start the connection attempt.
  React.useEffect(() => {
    if (!tauri) return;
    setState((prev) => reduceLifecycle(reduceLifecycle(prev, "INITIALIZED"), "CONNECT_STARTED"));
    if (!connected && !connecting && !connectionError) {
      void connect().catch(() => undefined);
    }
    // Only run once on mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tauri]);

  // Connection success/failure updates.
  React.useEffect(() => {
    if (!tauri) return;
    if (connectionError) {
      verifySeqRef.current++;
      applyEvent("BRIDGE_FAILED");
      return;
    }
    if (connected) {
      const current = stateRef.current;
      if (current === "CONNECTING" || current === "RECOVERING") {
        applyEvent("BRIDGE_CONNECTED");
      } else if (current === "DISCONNECTED" || current === "BRIDGE_ERROR") {
        applyEvent("RECOVER_STARTED");
        applyEvent("BRIDGE_CONNECTED");
      }
    } else if (!connecting) {
      const current = stateRef.current;
      if (current === "WORKSPACE_READY" || current === "ONBOARDING" || current === "RESTORING") {
        verifySeqRef.current++;
        applyEvent("DISCONNECTED");
      }
    }
  }, [tauri, connected, connecting, connectionError, applyEvent]);

  // Reconnect attempt started while disconnected or in error.
  React.useEffect(() => {
    if (!tauri) return;
    if (!connecting) return;
    const current = stateRef.current;
    if (current === "BRIDGE_ERROR" || current === "DISCONNECTED") {
      applyEvent("RECOVER_STARTED");
    }
  }, [tauri, connecting, applyEvent]);

  // Verification: run real native checks before reporting readiness.
  React.useEffect(() => {
    if (!tauri || state !== "VERIFYING") return;
    const seq = ++verifySeqRef.current;
    let cancelled = false;
    setChecks(pendingChecks());

    void (async () => {
      const states: Partial<Record<string, "pending" | "verified" | "failed">> = {};
      const details: Partial<Record<string, string>> = {};

      // Run native status, state handshake, and config checks concurrently.
      const [statusRes, stateRes, configRes] = await Promise.all([
        krythNative.bridgeStatus().then(
          (value) => ({ ok: true as const, value }),
          (err: unknown) => ({ ok: false as const, error: err instanceof Error ? err.message : String(err) }),
        ),
        krythClient.getState().then(
          (value) => ({ ok: true as const, value }),
          (err: unknown) => ({ ok: false as const, error: err instanceof Error ? err.message : String(err) }),
        ),
        krythClient.getConfig().then(
          (value) => ({ ok: true as const, value }),
          (err: unknown) => ({ ok: false as const, error: err instanceof Error ? err.message : String(err) }),
        ),
      ]);

      // 1. Native IPC + 2. runtime process.
      if (statusRes.ok) {
        const status = statusRes.value;
        states.ipc = "verified";
        const running = Boolean(status.running);
        states.runtimeProcess = running ? "verified" : "failed";
        details.runtimeProcess = running
          ? status.discovery?.port
            ? `Port ${status.discovery.port}`
            : "Process alive"
          : "Runtime process is not running";
      } else {
        states.ipc = "failed";
        states.runtimeProcess = "failed";
        details.ipc = statusRes.error;
      }

      // 3-5. Handshake, protocol compatibility, runtime health.
      let commandOk = false;
      if (stateRes.ok) {
        const res = stateRes.value;
        commandOk = res.ok;
        const protocol = res.data?.protocol;
        const protocolCompatible =
          res.ok && (typeof protocol !== "string" || protocol === "1.0");
        states.handshake = res.ok ? "verified" : "failed";
        states.protocol = protocolCompatible ? "verified" : "failed";
        states.runtimeHealth = res.ok ? "verified" : "failed";
        if (!res.ok && res.message) details.handshake = res.message;
        if (!protocolCompatible) details.protocol = `Unsupported protocol: ${String(protocol)}`;
      } else {
        states.handshake = "failed";
        states.protocol = "failed";
        states.runtimeHealth = "failed";
        details.handshake = stateRes.error;
      }

      // 6. Agent service can accept requests.
      if (commandOk) {
        if (configRes.ok) {
          states.agentService = configRes.value.ok ? "verified" : "failed";
          if (!configRes.value.ok && configRes.value.message) {
            details.agentService = configRes.value.message;
          }
        } else {
          states.agentService = "failed";
          details.agentService = configRes.error;
        }
      } else {
        states.agentService = "failed";
      }

      if (cancelled || seq !== verifySeqRef.current) return;

      const readiness = bridgeReadinessFromChecks(
        states as Parameters<typeof bridgeReadinessFromChecks>[0],
        details as Parameters<typeof bridgeReadinessFromChecks>[1],
      );
      setChecks(readiness.checks);

      if (readiness.status !== "READY") {
        applyEvent("VERIFY_FAILED");
        return;
      }

      // Advance through the state machine: never skip verification stages.
      let next = reduceLifecycle("VERIFYING", "VERIFIED");
      if (onboardingRef.current) {
        next = reduceLifecycle(next, "RESTORE_STARTED");
        next = reduceLifecycle(next, "RESTORED");
      } else {
        next = reduceLifecycle(next, "ONBOARDING_STARTED");
      }
      setState(next);
    })();

    return () => {
      cancelled = true;
      if (verifySeqRef.current === seq) verifySeqRef.current++;
    };
  }, [tauri, state, applyEvent]);

  // Onboarding completion moves the user into the workspace.
  React.useEffect(() => {
    if (!tauri) return;
    if (!onboardingCompleted || stateRef.current !== "ONBOARDING") return;
    let next = reduceLifecycle("ONBOARDING", "ONBOARDING_COMPLETE");
    next = reduceLifecycle(next, "RESTORED");
    setState(next);
  }, [tauri, onboardingCompleted]);

  const retry = React.useCallback(() => {
    if (!tauri) {
      void restartBridge().catch(() => undefined);
      return;
    }
    setChecks(pendingChecks());
    applyEvent("RECOVER_STARTED");
    void restartBridge()
      .then(() => {
        // `connected` may have stayed true across a restart, so advance the
        // state machine explicitly once the runtime answers again.
        const snapshot = useKrythStore.getState();
        if (snapshot.connected && !snapshot.connectionError) {
          applyEvent("BRIDGE_CONNECTED");
        }
      })
      .catch(() => undefined);
  }, [tauri, applyEvent, restartBridge]);

  if (!tauri) {
    const derived = deriveBrowserLifecycle({
      connected,
      connecting,
      connectionError,
      onboardingCompleted,
    });
    return {
      state: derived.state,
      bridgeStatus: derived.bridgeStatus,
      checks: derived.checks,
      bridgeReady: isBridgeReady(derived.state) && derived.bridgeStatus === "READY",
      canRenderWorkspace: canRenderAgentWorkspace(derived.state, derived.bridgeStatus),
      error: connectionError,
      retry,
    };
  }

  const readiness = bridgeReadinessFromChecks(checksToStates(checks));
  let bridgeStatus: BridgeReadinessStatus;
  if (state === "BRIDGE_ERROR") bridgeStatus = "ERROR";
  else if (state === "DISCONNECTED") bridgeStatus = "ERROR";
  else if (
    state === "BOOTING" ||
    state === "INITIALIZING" ||
    state === "CONNECTING" ||
    state === "VERIFYING" ||
    state === "RECOVERING"
  ) {
    bridgeStatus = "PENDING";
  } else {
    bridgeStatus = readiness.status;
  }

  return {
    state,
    bridgeStatus,
    checks,
    bridgeReady: isBridgeReady(state) && bridgeStatus === "READY",
    canRenderWorkspace: canRenderAgentWorkspace(state, bridgeStatus),
    error: connectionError,
    retry,
  };
}
