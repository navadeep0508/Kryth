import * as React from "react";
import { motion, useReducedMotion } from "motion/react";
import { AlertCircle, ChevronDown, RotateCw } from "lucide-react";
import { KrythLogoAnimation } from "./KrythLogoAnimation";
import { StartupStatus } from "./StartupStatus";

const SLOW_STARTUP_MS = 6000;

export function KrythSplashScreen({
  status,
  error,
  onRetry,
  onContinue,
  version = "v0.1.0",
}: {
  status: string;
  error?: string | null;
  onRetry?: () => void;
  onContinue?: () => void;
  version?: string;
}) {
  const reduce = useReducedMotion();
  const [slowStartup, setSlowStartup] = React.useState(false);

  React.useEffect(() => {
    if (error) {
      setSlowStartup(false);
      return;
    }
    const timer = window.setTimeout(() => setSlowStartup(true), SLOW_STARTUP_MS);
    return () => window.clearTimeout(timer);
  }, [error]);

  const enter = (delay: number) =>
    reduce
      ? {}
      : {
          initial: { opacity: 0, y: 8 },
          animate: { opacity: 1, y: 0 },
          transition: { duration: 0.45, delay, ease: [0.22, 1, 0.36, 1] as const },
        };

  return (
    <motion.div
      data-testid="kryth-splash-screen"
      initial={reduce ? false : { opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: 0.25 }}
      className="relative flex h-[100dvh] w-screen flex-col overflow-hidden bg-[var(--bg-main)] text-[var(--text-primary)]"
    >
      {/* Subtle 5% ambient accent glow behind the emblem */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            "radial-gradient(ellipse 46% 38% at 50% 42%, rgba(22,93,255,0.055) 0%, rgba(22,93,255,0.015) 48%, transparent 74%)",
        }}
      />

      <div className="relative flex flex-1 flex-col items-center justify-center px-6 pb-16">
        <div className="flex flex-col items-center gap-5 text-center">
          <KrythLogoAnimation size="large" animate />

          <motion.div className="space-y-1.5" {...enter(0.14)}>
            <div className="text-[20px] font-semibold leading-none tracking-[0.26em] text-[var(--text-primary)]">
              KRYTH
            </div>
            <div className="text-[12px] tracking-[0.01em] text-[var(--text-secondary)]">
              Think. Build. Execute. Verify.
            </div>
          </motion.div>

          {error ? (
            <motion.div className="mt-2 w-full max-w-[380px] space-y-3" role="alert" {...enter(0.12)}>
              <details className="group rounded-xl border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3.5 py-2.5 text-left">
                <summary className="flex cursor-pointer list-none items-center gap-2 select-none">
                  <AlertCircle className="size-4 shrink-0 text-[var(--status-error)]" />
                  <span className="min-w-0 flex-1 text-[12px] font-medium text-[var(--text-primary)]">
                    Could not initialize KRYTH
                  </span>
                  <ChevronDown className="size-3.5 shrink-0 text-[var(--text-muted)] transition-transform group-open:rotate-180" />
                </summary>
                <p className="mt-2 border-t border-[var(--border-default)] pt-2 break-words font-mono text-[11px] leading-relaxed text-[var(--text-secondary)]">
                  {error}
                </p>
              </details>
              <div className="flex flex-wrap items-center justify-center gap-2">
                {onRetry ? (
                  <button
                    type="button"
                    onClick={onRetry}
                    className="t-press inline-flex items-center gap-1.5 rounded-lg bg-[var(--kryth-brand)] px-4 py-1.5 text-[12px] font-medium text-white shadow-[var(--shadow-xs)] transition-colors hover:bg-[var(--kryth-brand-hover)]"
                  >
                    <RotateCw className="size-3.5" />
                    Retry
                  </button>
                ) : null}
                {onContinue ? (
                  <button
                    type="button"
                    onClick={onContinue}
                    className="t-press rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-4 py-1.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-hover)]"
                  >
                    Continue anyway
                  </button>
                ) : null}
              </div>
            </motion.div>
          ) : (
            <motion.div className="mt-2 flex flex-col items-center gap-3" {...enter(0.22)}>
              <StartupStatus status={status} />
              {slowStartup && onRetry ? (
                <button
                  type="button"
                  onClick={onRetry}
                  className="t-press inline-flex items-center gap-1.5 rounded-full border border-[var(--border-default)] bg-[var(--bg-panel)] px-3 py-1 text-[11px] font-medium text-[var(--text-secondary)] transition-colors hover:border-[var(--border-strong)] hover:text-[var(--text-primary)]"
                >
                  <RotateCw className="size-3" />
                  Taking longer than usual — Retry
                </button>
              ) : null}
            </motion.div>
          )}
        </div>
      </div>

      <div className="pointer-events-none flex shrink-0 items-center justify-center pb-5">
        <span className="rounded-full border border-[var(--border-default)] bg-[var(--bg-subtle)]/80 px-2.5 py-0.5 font-mono text-[10px] tracking-[0.04em] text-[var(--text-muted)]">
          {version}
        </span>
      </div>
    </motion.div>
  );
}
