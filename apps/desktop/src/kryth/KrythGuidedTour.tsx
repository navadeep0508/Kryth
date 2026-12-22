import * as React from "react";
import { ArrowLeft, ArrowRight, X } from "lucide-react";

interface TourStep {
  target: string;
  title: string;
  description: string;
}

const TOUR_STEPS: TourStep[] = [
  {
    target: '[data-testid="kryth-nav-rail"]',
    title: "Workspace navigation",
    description: "Manage projects, conversations, tools and settings from the sidebar.",
  },
  {
    target: '[data-testid="new-task-button"]',
    title: "Start a new task",
    description: "Open a fresh conversation whenever you want to work on something new.",
  },
  {
    target: '[data-testid="kryth-composer"]',
    title: "Describe your task",
    description: "Write instructions and attach files, memory or browser context here.",
  },
  {
    target: '[data-testid="kryth-guid-screen"]',
    title: "Agent activity",
    description: "KRYTH shows its plan, tool activity and verification as the task runs.",
  },
  {
    target: '[data-testid="kryth-right-panel"]',
    title: "Contextual tools",
    description: "Open the browser, preview, files and inspector in the right panel when needed.",
  },
  {
    target: '[data-testid="nav-settings"]',
    title: "Settings and status",
    description: "Manage your model, workspace, permissions and connection status here.",
  },
];

interface MeasuredRect {
  top: number;
  left: number;
  width: number;
  height: number;
}

export function KrythGuidedTour({
  onComplete,
}: {
  onComplete: () => void;
}) {
  const [index, setIndex] = React.useState(0);
  const [rect, setRect] = React.useState<MeasuredRect | null>(null);
  const step = TOUR_STEPS[index];
  const isFirst = index === 0;
  const isLast = index === TOUR_STEPS.length - 1;

  React.useEffect(() => {
    const measure = () => {
      try {
        const element = document.querySelector(step.target);
        if (!element) {
          setRect(null);
          return;
        }
        const box = element.getBoundingClientRect();
        setRect({ top: box.top, left: box.left, width: box.width, height: box.height });
      } catch {
        setRect(null);
      }
    };
    measure();
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => {
      window.removeEventListener("resize", measure);
      window.removeEventListener("scroll", measure, true);
    };
  }, [step.target]);

  const next = React.useCallback(() => {
    if (index >= TOUR_STEPS.length - 1) onComplete();
    else setIndex((value) => value + 1);
  }, [index, onComplete]);

  const previous = React.useCallback(() => {
    setIndex((value) => Math.max(0, value - 1));
  }, []);

  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        onComplete();
      } else if (event.key === "ArrowRight") {
        next();
      } else if (event.key === "ArrowLeft") {
        previous();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [next, previous, onComplete]);

  return (
    <div
      data-testid="kryth-guided-tour"
      className="pointer-events-none fixed inset-0 z-[70]"
    >
      {rect ? (
        <div
          className="absolute rounded-xl border-2 border-[var(--kryth-brand-link)] transition-all duration-200"
          style={{
            top: rect.top - 4,
            left: rect.left - 4,
            width: rect.width + 8,
            height: rect.height + 8,
            boxShadow: "0 0 0 9999px rgba(2, 6, 14, 0.55)",
          }}
        />
      ) : (
        <div className="absolute inset-0 bg-black/45" />
      )}

      <div
        role="dialog"
        aria-modal="false"
        aria-label="Guided tour"
        className="pointer-events-auto absolute bottom-6 left-1/2 w-[min(420px,calc(100vw-32px))] -translate-x-1/2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-4 shadow-[var(--shadow-popover)]"
      >
        <div className="mb-1 flex items-center justify-between gap-3">
          <span className="text-[10px] font-medium tracking-[0.12em] text-[var(--text-secondary)]">
            {index + 1} / {TOUR_STEPS.length}
          </span>
          <button
            type="button"
            onClick={onComplete}
            aria-label="Skip tour"
            className="flex size-6 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <X className="size-3.5" />
          </button>
        </div>
        <div className="text-[13px] font-semibold text-[var(--text-primary)]">{step.title}</div>
        <p className="mt-1 text-[12px] leading-relaxed text-[var(--text-secondary)]">
          {step.description}
        </p>
        <div className="mt-3 flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={onComplete}
            className="rounded-lg px-2.5 py-1.5 text-[11.5px] font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            Skip tour
          </button>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={previous}
              disabled={isFirst}
              className="inline-flex items-center gap-1 rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-2.5 py-1.5 text-[11.5px] font-medium text-[var(--text-primary)] hover:bg-[var(--bg-hover)] disabled:cursor-not-allowed disabled:opacity-40"
            >
              <ArrowLeft className="size-3" />
              Previous
            </button>
            <button
              type="button"
              onClick={next}
              className="inline-flex items-center gap-1 rounded-lg bg-[var(--kryth-brand-link)] px-3 py-1.5 text-[11.5px] font-medium text-white hover:bg-[var(--kryth-brand-hover)]"
            >
              {isLast ? "Done" : "Next"}
              {isLast ? null : <ArrowRight className="size-3" />}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
