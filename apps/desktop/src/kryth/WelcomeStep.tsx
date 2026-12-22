import * as React from "react";
import { ArrowRight } from "lucide-react";
import { KrythLogoAnimation } from "./KrythLogoAnimation";

export function WelcomeStep({
  hasConfig,
  onGetStarted,
  onContinue,
}: {
  hasConfig: boolean;
  onGetStarted: () => void;
  onContinue: () => void;
}) {
  return (
    <div className="flex flex-col items-center gap-5 text-center">
      <KrythLogoAnimation size="medium" animate />
      <div className="space-y-2.5">
        <h1 className="text-[26px] font-semibold leading-tight tracking-[-0.02em] text-[var(--text-primary)]">
          Welcome to KRYTH
        </h1>
        <p className="text-[13px] font-medium tracking-[0.02em] text-[var(--kryth-brand-link)]">
          Think. Build. Execute. Verify.
        </p>
        <p className="mx-auto max-w-[380px] text-[12px] leading-relaxed text-[var(--text-secondary)]">
          Set up your workspace and AI provider in a few calm steps. Everything is optional and can be changed later.
        </p>
      </div>
      <div className="mt-1 flex flex-col items-center gap-2.5">
        <button
          type="button"
          onClick={onGetStarted}
          className="inline-flex min-w-[180px] items-center justify-center gap-1.5 rounded-lg bg-[var(--kryth-brand-link)] px-5 py-2.5 text-[13px] font-medium text-white transition-colors hover:bg-[var(--kryth-brand-hover)]"
        >
          Get Started
          <ArrowRight className="size-3.5" />
        </button>
        {hasConfig ? (
          <button
            type="button"
            onClick={onContinue}
            className="rounded-lg px-4 py-2 text-[12px] font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            Continue to KRYTH
          </button>
        ) : null}
      </div>
    </div>
  );
}
