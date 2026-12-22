import * as React from "react";

export const ONBOARDING_STEP_LABELS = [
  "Welcome",
  "Workspace",
  "AI provider",
  "Preferences",
  "Verification",
] as const;

export function OnboardingProgress({ current, total }: { current: number; total: number }) {
  const safeTotal = Math.max(1, total);
  const safeCurrent = Math.max(1, Math.min(safeTotal, current));
  const label = ONBOARDING_STEP_LABELS[safeCurrent - 1] ?? "";
  const value = safeCurrent / safeTotal;
  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="text-[11px] font-medium tracking-[0.1em] text-[var(--text-muted)]">
            Step {safeCurrent} of {safeTotal}
          </span>
          <div className="hidden items-center gap-1 sm:flex" aria-hidden="true">
            {Array.from({ length: safeTotal }, (_, idx) => {
              const active = idx + 1 === safeCurrent;
              const done = idx + 1 < safeCurrent;
              return (
                <span
                  key={idx}
                  className={
                    active
                      ? "h-1.5 w-4 rounded-full bg-[var(--kryth-brand)] transition-all"
                      : done
                        ? "size-1.5 rounded-full bg-[var(--kryth-brand)]/45 transition-all"
                        : "size-1.5 rounded-full bg-[var(--border-strong)] transition-all"
                  }
                />
              );
            })}
          </div>
        </div>
        <span className="text-[11px] font-medium text-[var(--text-secondary)]">{label}</span>
      </div>
      <div
        className="t-progress"
        role="progressbar"
        aria-valuemin={1}
        aria-valuemax={safeTotal}
        aria-valuenow={safeCurrent}
        aria-label={`Step ${safeCurrent} of ${safeTotal}`}
        style={{ "--progress-h": "2px" } as React.CSSProperties}
      >
        <span
          className="t-progress-fill"
          style={{ "--value": value, background: "var(--kryth-brand)" } as React.CSSProperties}
        />
      </div>
    </div>
  );
}
