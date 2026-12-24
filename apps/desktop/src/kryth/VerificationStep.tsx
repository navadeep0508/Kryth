import * as React from "react";
import { AlertCircle, CheckCircle2, ChevronDown, ChevronUp, Circle, Loader2, RefreshCw } from "lucide-react";
import { cn } from "@/lib/utils";
import { isTauriEnvironment, krythClient, krythNative } from "@/services/krythClient";

export type VerificationStatus = "checking" | "ready" | "attention" | "optional";

export interface VerificationCheck {
  id: string;
  label: string;
  status: VerificationStatus;
  detail?: string;
}

const CHECK_DEFINITIONS: Array<{ id: string; label: string }> = [
  { id: "ipc", label: "Native IPC" },
  { id: "runtime", label: "Runtime version" },
  { id: "agent", label: "Agent service" },
  { id: "workspace", label: "Workspace" },
  { id: "provider", label: "AI provider" },
  { id: "credentials", label: "Credential storage" },
  { id: "browser", label: "Browser service" },
  { id: "config", label: "Application configuration" },
];

function initialChecks(): VerificationCheck[] {
  return CHECK_DEFINITIONS.map((definition) => ({
    ...definition,
    status: "checking",
  }));
}

function statusText(status: VerificationStatus): string {
  if (status === "ready") return "Ready";
  if (status === "attention") return "Needs attention";
  if (status === "optional") return "Optional";
  return "Checking";
}

export function VerificationStep({
  workspace,
  provider,
  providerConfigured,
  onFinish,
}: {
  workspace: string | null;
  provider: string | null;
  providerConfigured: boolean;
  onFinish: () => void | Promise<void>;
}) {
  const [checks, setChecks] = React.useState<VerificationCheck[]>(() => initialChecks());
  const [running, setRunning] = React.useState(true);
  const [finishing, setFinishing] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const seqRef = React.useRef(0);
  const workspaceRef = React.useRef(workspace);
  workspaceRef.current = workspace;
  const providerRef = React.useRef(provider);
  providerRef.current = provider;
  const providerConfiguredRef = React.useRef(providerConfigured);
  providerConfiguredRef.current = providerConfigured;

  const runChecks = React.useCallback(async () => {
    const seq = ++seqRef.current;
    setRunning(true);
    setError(null);
    setChecks(initialChecks());

    const results = new Map<string, VerificationCheck>();
    const push = (id: string, status: VerificationStatus, detail?: string) => {
      const def = CHECK_DEFINITIONS.find((item) => item.id === id);
      if (!def) return;
      results.set(id, { id, label: def.label, status, detail });
    };

    const tauri = isTauriEnvironment();
    const ws = workspaceRef.current?.trim() ?? "";
    const providerId = providerRef.current?.trim() ?? "";
    const providerIsConfigured = providerConfiguredRef.current;

    if (!tauri) {
      push("ipc", "ready", "Desktop preview");
      push("runtime", "ready", "Bridge protocol 1.0");
      push("agent", "ready");
      push("credentials", "ready");
      push("config", "ready");
      push("browser", "optional", "Available in the desktop app");
    } else {
      // Native IPC
      try {
        await krythNative.bridgeStatus();
        push("ipc", "ready");
      } catch (err) {
        push("ipc", "attention", err instanceof Error ? err.message : String(err));
      }

      // Runtime, credentials, config via doctor.
      let doctorData: Record<string, unknown> | null = null;
      try {
        const doctor = await krythClient.getDoctor();
        if (doctor.ok) {
          doctorData = (doctor.data ?? null) as Record<string, unknown> | null;
          const activeProvider =
            typeof doctorData?.active_provider === "string"
              ? doctorData.active_provider
              : "none";
          const activeModel = typeof doctorData?.model === "string" ? doctorData.model : "none";
          push("runtime", "ready", `Provider: ${activeProvider} · Model: ${activeModel}`);
          const stored = doctorData?.stored_providers;
          const storedCount = Array.isArray(stored) ? stored.length : 0;
          push(
            "credentials",
            "ready",
            storedCount > 0
              ? `${storedCount} credential${storedCount === 1 ? "" : "s"} in secure storage`
              : "Secure storage available",
          );
          const configErrors = Array.isArray(doctorData?.errors)
            ? (doctorData.errors as unknown[]).filter((item): item is string => typeof item === "string")
            : [];
          push(
            "config",
            configErrors.length === 0 ? "ready" : "attention",
            configErrors.length === 0 ? "Preferences are valid" : configErrors.join("; "),
          );
        } else {
          const message = doctor.message || "Runtime did not answer the health check.";
          push("runtime", "attention", message);
          push("credentials", "attention", message);
          push("config", "attention", message);
        }
      } catch (err) {
        const message = err instanceof Error ? err.message : String(err);
        push("runtime", "attention", message);
        push("credentials", "attention", message);
        push("config", "attention", message);
      }

      // Agent service
      try {
        const stateRes = await krythClient.getState();
        push(
          "agent",
          stateRes.ok ? "ready" : "attention",
          stateRes.ok ? "Agent service accepts requests" : stateRes.message || "Agent service unavailable",
        );
      } catch (err) {
        push("agent", "attention", err instanceof Error ? err.message : String(err));
      }

      // Browser service (optional capability)
      try {
        const browserRes = await krythClient.getBrowserExtensionStatus();
        push(
          "browser",
          "optional",
          browserRes.ok ? "Browser service reachable" : "Browser integration is optional",
        );
      } catch {
        push("browser", "optional", "Browser integration is optional");
      }
    }

    // Workspace access
    if (ws) {
      try {
        await krythNative.listDir(ws, ".");
        push("workspace", "ready", ws);
      } catch (err) {
        push("workspace", "attention", err instanceof Error ? err.message : String(err));
      }
    } else {
      push("workspace", "optional", "No workspace selected");
    }

    // AI provider (test only when configured)
    if (providerIsConfigured && providerId) {
      try {
        const res = await krythClient.providerTestConnection(providerId);
        const ok = res.ok && res.data?.ok !== false;
        push(
          "provider",
          ok ? "ready" : "attention",
          ok
            ? `Connected to ${providerId}`
            : res.data?.error || res.message || "Provider test failed",
        );
      } catch (err) {
        push("provider", "attention", err instanceof Error ? err.message : String(err));
      }
    } else {
      push("provider", "optional", "No provider configured yet");
    }

    if (seq !== seqRef.current) return;
    setChecks(CHECK_DEFINITIONS.map((def) => results.get(def.id) ?? { ...def, status: "attention" }));
    setRunning(false);
  }, []);

  React.useEffect(() => {
    void runChecks();
    return () => {
      seqRef.current++;
    };
  }, [runChecks]);

  const mandatoryReady =
    !running &&
    checks.every(
      (check) => check.status === "optional" || check.status === "ready",
    );

  const finish = async () => {
    if (finishing || !mandatoryReady) return;
    setFinishing(true);
    setError(null);
    try {
      await onFinish();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setFinishing(false);
    }
  };

  return (
    <div className="space-y-5">
      <header className="space-y-1.5">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
            Checking your setup
          </h2>
          <button
            type="button"
            onClick={() => void runChecks()}
            disabled={running}
            className="inline-flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)] disabled:opacity-50"
          >
            {running ? (
              <Loader2 className="size-3 animate-spin" />
            ) : (
              <RefreshCw className="size-3" />
            )}
            Recheck
          </button>
        </div>
        <p className="text-[12px] leading-relaxed text-[var(--text-secondary)]">
          KRYTH verifies the selected configuration before opening the workspace.
        </p>
      </header>

      <ul className="divide-y divide-[var(--border-default)] rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)]" data-testid="verification-checks">
        {checks.map((check) => (
          <li
            key={check.id}
            className="flex items-center justify-between gap-3 px-3.5 py-2"
          >
            <span className="min-w-0">
              <span className="block truncate text-[12px] font-medium text-[var(--text-primary)]">
                {check.label}
              </span>
              {check.detail ? (
                <span
                  className="mt-0.5 line-clamp-1 block text-[11px] text-[var(--text-secondary)]"
                  title={check.detail}
                >
                  {check.detail}
                </span>
              ) : null}
            </span>
            <span
              className={cn(
                "inline-flex shrink-0 items-center gap-1.5 text-[11px] font-medium",
                check.status === "ready"
                  ? "text-[var(--status-success-text)]"
                  : check.status === "attention"
                    ? "text-[var(--status-error-text)]"
                    : "text-[var(--text-secondary)]",
              )}
            >
              {check.status === "checking" ? (
                <Loader2 className="size-3.5 animate-spin" />
              ) : check.status === "ready" ? (
                <CheckCircle2 className="size-3.5" />
              ) : check.status === "attention" ? (
                <AlertCircle className="size-3.5" />
              ) : (
                <Circle className="size-3.5" />
              )}
              {statusText(check.status)}
            </span>
          </li>
        ))}
      </ul>

      {checks.some((check) => check.status === "attention") ? (
        <div className="flex items-start gap-2 rounded-lg border border-[var(--status-error)]/25 bg-[var(--status-error)]/[0.06] px-3 py-2.5 text-[11.5px] text-[var(--status-error-text)]">
          <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
          <span>
            Some mandatory checks need attention. Fix the item above and select Recheck, or go back
            to change your setup.
          </span>
        </div>
      ) : null}

      {error ? (
        <div
          role="alert"
          className="flex items-start gap-2 rounded-lg border border-[var(--status-error)]/25 bg-[var(--status-error)]/[0.06] px-3 py-2.5 text-[12px] text-[var(--status-error-text)]"
        >
          <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
          <span className="break-words">{error}</span>
        </div>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[var(--border-default)] pt-4">
        <div className="text-[11px] text-[var(--text-secondary)]">
          {running
            ? "Running environment checks…"
            : mandatoryReady
              ? "All mandatory checks passed."
              : "Complete the required checks to continue."}
        </div>
        <button
          type="button"
          onClick={() => void finish()}
          disabled={!mandatoryReady || finishing}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-[6px] bg-[var(--kryth-brand)] px-4 py-2 text-[12px] font-medium text-white transition-colors hover:bg-[var(--kryth-brand-hover)]",
            (!mandatoryReady || finishing) && "cursor-not-allowed opacity-50 hover:bg-[var(--kryth-brand)]",
          )}
        >
          {finishing ? <Loader2 className="size-3.5 animate-spin" /> : null}
          {finishing ? "Opening KRYTH…" : "Complete setup → Open KRYTH"}
        </button>
      </div>
    </div>
  );
}
