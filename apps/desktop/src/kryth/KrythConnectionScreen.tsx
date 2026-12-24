import * as React from "react";
import { AlertCircle, CheckCircle2, ChevronDown, ChevronUp, Loader2, RefreshCw } from "lucide-react";
import { cn } from "@/lib/utils";
import type { BridgeCheck, LifecycleState } from "@/services/lifecycle";

function checkLabel(status: BridgeCheck["status"]): string {
  if (status === "verified") return "Verified";
  if (status === "failed") return "Failed";
  return "Waiting";
}

function CheckRow({ check }: { check: BridgeCheck }) {
  return (
    <li
      className="flex items-center justify-between gap-3 px-3.5 py-2.5"
      data-testid={`runtime-check-${check.id}`}
    >
      <span className="min-w-0">
        <span className="block truncate text-[12px] font-medium text-[var(--text-primary)]">
          {check.label}
        </span>
        {check.detail ? (
          <span className="mt-0.5 block truncate text-[11px] text-[var(--text-secondary)]">
            {check.detail}
          </span>
        ) : null}
      </span>
      <span
        className={cn(
          "inline-flex shrink-0 items-center gap-1.5 text-[11px] font-medium",
          check.status === "verified"
            ? "text-[var(--status-success-text)]"
            : check.status === "failed"
              ? "text-[var(--status-error-text)]"
              : "text-[var(--text-secondary)]",
        )}
      >
        {check.status === "verified" ? (
          <CheckCircle2 className="size-3.5" />
        ) : check.status === "failed" ? (
          <AlertCircle className="size-3.5" />
        ) : (
          <Loader2 className="size-3.5 animate-spin" />
        )}
        {checkLabel(check.status)}
      </span>
    </li>
  );
}

export function KrythConnectionScreen({
  state,
  checks,
  error,
  onRetry,
}: {
  state: LifecycleState;
  checks: BridgeCheck[];
  error?: string | null;
  onRetry: () => void;
}) {
  const isError = state === "BRIDGE_ERROR" || state === "DISCONNECTED";
  const [diagnosticsOpen, setDiagnosticsOpen] = React.useState(false);
  const [troubleshootOpen, setTroubleshootOpen] = React.useState(false);

  const heading =
    state === "DISCONNECTED"
      ? "Connection to KRYTH Runtime lost"
      : isError
        ? "Unable to connect to KRYTH Runtime"
        : state === "RECOVERING"
          ? "Reconnecting to KRYTH Runtime"
          : state === "VERIFYING"
            ? "Verifying KRYTH Runtime"
            : "Connecting to KRYTH Runtime";

  const description = isError
    ? "KRYTH could not verify its native runtime connection. Your saved projects and conversations have not been removed."
    : "Establishing a secure local application connection. Please keep the application open.";

  return (
    <div
      data-testid="kryth-connection-screen"
      className="flex h-screen w-screen flex-col items-center justify-center overflow-y-auto bg-[var(--bg-main)] px-6 text-[var(--text-primary)]"
    >
      <div className="w-full max-w-[520px]">
        <div className="mb-6 flex flex-col items-center gap-3 text-center">
          <div
            className={cn(
              "flex size-11 items-center justify-center rounded-xl border",
              isError
                ? "border-[var(--status-error)]/30 bg-[var(--status-error)]/[0.08] text-[var(--status-error-text)]"
                : "border-[var(--border-default)] bg-[var(--bg-panel)] text-[var(--kryth-brand-link)]",
            )}
          >
            {isError ? (
              <AlertCircle className="size-5" />
            ) : (
              <Loader2 className="size-5 animate-spin" />
            )}
          </div>
          <div className="space-y-1.5">
            <h1 className="text-[22px] font-semibold tracking-[-0.02em]">{heading}</h1>
            <p className="mx-auto max-w-[420px] text-[12px] leading-relaxed text-[var(--text-secondary)]">
              {description}
            </p>
          </div>
        </div>

        <div className="mb-5">
          <div className="mb-2 text-[11px] font-medium text-[var(--text-secondary)]">
            Connection checklist
          </div>
          <ul className="divide-y divide-[var(--border-default)] rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)]">
            {checks.map((check) => (
              <CheckRow key={check.id} check={check} />
            ))}
          </ul>
        </div>

        {isError ? (
          <div className="space-y-3">
            {error ? (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-lg border border-[var(--status-error)]/25 bg-[var(--status-error)]/[0.06] px-3 py-2.5 text-[12px] text-[var(--status-error-text)]"
              >
                <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
                <span className="min-w-0 break-words">{error}</span>
              </div>
            ) : null}

            <div className="flex flex-wrap items-center justify-center gap-2">
              <button
                type="button"
                onClick={onRetry}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--kryth-brand-link)] px-4 py-2 text-[12px] font-medium text-white transition-colors hover:bg-[var(--kryth-brand-hover)]"
              >
                <RefreshCw className="size-3.5" />
                Retry connection
              </button>
              <button
                type="button"
                onClick={() => setDiagnosticsOpen((open) => !open)}
                aria-expanded={diagnosticsOpen}
                className="inline-flex items-center gap-1.5 rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-3.5 py-2 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-hover)]"
              >
                View diagnostics
                {diagnosticsOpen ? (
                  <ChevronUp className="size-3.5" />
                ) : (
                  <ChevronDown className="size-3.5" />
                )}
              </button>
              <button
                type="button"
                onClick={() => setTroubleshootOpen((open) => !open)}
                aria-expanded={troubleshootOpen}
                className="rounded-lg px-3 py-2 text-[12px] font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                Open troubleshooting
              </button>
            </div>

            {diagnosticsOpen ? (
              <div
                data-testid="runtime-diagnostics"
                className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 text-[11px] text-[var(--text-secondary)]"
              >
                <div className="mb-1 font-medium text-[var(--text-primary)]">Diagnostics</div>
                <pre className="max-h-40 overflow-auto whitespace-pre-wrap break-words font-mono text-[10.5px]">
                  {JSON.stringify(
                    {
                      state,
                      error: error ?? null,
                      checks: checks.map((check) => ({
                        id: check.id,
                        status: check.status,
                        detail: check.detail ?? null,
                      })),
                    },
                    null,
                    2,
                  )}
                </pre>
              </div>
            ) : null}

            {troubleshootOpen ? (
              <div className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 text-[11.5px] leading-relaxed text-[var(--text-secondary)]">
                <div className="mb-1 text-[12px] font-medium text-[var(--text-primary)]">
                  Troubleshooting
                </div>
                <ol className="list-decimal space-y-1 pl-4">
                  <li>Select Retry connection to restart the local KRYTH runtime.</li>
                  <li>Close other KRYTH windows that may hold the runtime lock.</li>
                  <li>Check that Windows did not block the bundled runtime.</li>
                  <li>If the problem continues, restart KRYTH Desktop.</li>
                </ol>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
