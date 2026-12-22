import * as React from "react";
import { AlertCircle, Loader2 } from "lucide-react";
import {
  completeOnboardingBridge,
  saveOnboardingState,
  type OnboardingState,
  type StartupPreference,
} from "@/services/onboarding";
import { SummaryCard } from "./SummaryCard";

export function CompletionStep({
  workspace,
  provider,
  providerLabel,
  model,
  theme,
  providerConfigured,
  startup,
  onFinish,
}: {
  workspace: string | null;
  provider: string | null;
  providerLabel?: string | null;
  model: string | null;
  theme: string;
  providerConfigured: boolean;
  startup: StartupPreference;
  onFinish: (state: OnboardingState) => void | Promise<void>;
}) {
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);

  const finish = async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const state: OnboardingState = {
        completed: true,
        version: 1,
        currentStep: null,
        workspaceConfigured: Boolean(workspace),
        modelConfigured: providerConfigured,
        environmentVerified: true,
        tourCompleted: false,
        firstTaskCompleted: false,
        completedAt: new Date().toISOString(),
      };
      const saved = saveOnboardingState(state);
      if (!saved) {
        throw new Error("Could not save setup. Check that local storage is available and try again.");
      }
      await completeOnboardingBridge();
      await onFinish({
        ...state,
        completedAt: state.completedAt,
        currentStep: null,
        version: 1,
        completed: true,
        workspaceConfigured: Boolean(workspace),
        modelConfigured: providerConfigured,
        environmentVerified: true,
        tourCompleted: false,
        firstTaskCompleted: false,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      <header className="space-y-1.5">
        <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
          You&apos;re ready
        </h2>
        <p className="text-[12px] leading-relaxed text-[var(--text-secondary)]">
          Review your setup. Anything left out is optional and can be added later in Settings.
        </p>
      </header>

      <SummaryCard
        workspace={workspace}
        provider={provider}
        providerLabel={providerLabel}
        model={model}
        theme={theme}
        providerConfigured={providerConfigured}
      />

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
          Startup preference: {startup === "empty" ? "Empty workspace" : "Restore previous workspace"}
        </div>
        <button
          type="button"
          onClick={() => void finish()}
          disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[var(--kryth-brand-link)] px-4 py-2 text-[12px] font-medium text-white transition-colors hover:bg-[var(--kryth-brand-hover)] disabled:cursor-not-allowed disabled:opacity-60"
        >
          {busy ? <Loader2 className="size-3.5 animate-spin" /> : null}
          {busy ? "Finishing…" : "Finish Setup & Open KRYTH"}
        </button>
      </div>
    </div>
  );
}
