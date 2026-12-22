import * as React from "react";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { cn } from "@/lib/utils";
import { OnboardingProgress } from "./OnboardingProgress";

export function OnboardingShell({
  step,
  total,
  children,
  onBack,
  onNext,
  showBack,
  showNext,
  nextLabel,
  nextDisabled,
  nextBusy,
}: {
  step: number;
  total: number;
  children: React.ReactNode;
  onBack?: () => void;
  onNext?: () => void;
  showBack?: boolean;
  showNext?: boolean;
  nextLabel?: string;
  nextDisabled?: boolean;
  nextBusy?: boolean;
}) {
  const footerVisible = Boolean(showBack || showNext);

  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const tag = target?.tagName?.toLowerCase();
      const inEditable =
        tag === "input" ||
        tag === "textarea" ||
        tag === "select" ||
        Boolean(target?.isContentEditable);

      if (event.key === "Escape" && showBack && onBack) {
        event.preventDefault();
        onBack();
        return;
      }
      if (
        event.key === "Enter" &&
        !inEditable &&
        tag !== "button" &&
        showNext &&
        onNext &&
        !nextDisabled &&
        !nextBusy
      ) {
        event.preventDefault();
        onNext();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [showBack, onBack, showNext, onNext, nextDisabled, nextBusy]);

  return (
    <div
      data-testid="kryth-onboarding-shell"
      className="flex h-[100dvh] w-screen flex-col overflow-hidden bg-[var(--bg-subtle)] text-[var(--text-primary)]"
    >
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="flex min-h-full items-center justify-center px-5 py-8 sm:px-8">
          <div className="w-full max-w-[560px] rounded-2xl border border-[var(--border-default)] bg-[var(--bg-main)] p-6 shadow-[var(--shadow-sm)] sm:p-8">
            <OnboardingProgress current={step} total={total} />

            <div key={step} className="kryth-onboarding-step mt-7">
              {children}
            </div>

            {footerVisible ? (
              <div className="mt-8 flex items-center justify-between gap-3 border-t border-[var(--border-default)] pt-5">
                {showBack ? (
                  <button
                    type="button"
                    onClick={onBack}
                    className="t-press inline-flex items-center gap-1.5 rounded-lg px-3 py-2 text-[12px] font-medium text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                  >
                    <ArrowLeft className="size-3.5" />
                    Back
                  </button>
                ) : (
                  <span />
                )}
                {showNext ? (
                  <button
                    type="button"
                    onClick={onNext}
                    disabled={nextDisabled || nextBusy}
                    className={cn(
                      "t-press inline-flex items-center gap-1.5 rounded-lg bg-[var(--kryth-brand)] px-4 py-2 text-[12px] font-medium text-white shadow-[var(--shadow-xs)] transition-colors hover:bg-[var(--kryth-brand-hover)]",
                      (nextDisabled || nextBusy) && "cursor-not-allowed opacity-50 hover:bg-[var(--kryth-brand)]",
                    )}
                  >
                    {nextLabel || "Continue"}
                    <ArrowRight className="size-3.5" />
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>
        </div>
      </div>
    </div>
  );
}
