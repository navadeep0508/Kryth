import * as React from "react";
import { AlertCircle, CheckCircle2, ChevronDown, ChevronRight, Circle, CircleDot, ListChecks, XCircle } from "lucide-react";
import { cn } from "@/lib/utils";
import type { KrythPlanStep } from "@/services/krythStore";

function isDone(status: KrythPlanStep["status"]): boolean {
  return status === "completed" || status === "done";
}

function StepIcon({ status }: { status: KrythPlanStep["status"] }) {
  if (isDone(status)) {
    return <CheckCircle2 className="size-3.5 shrink-0 text-[var(--status-success-text)]" />;
  }
  if (status === "in_progress") {
    return <CircleDot className="size-3.5 shrink-0 text-[var(--kryth-brand)]" />;
  }
  if (status === "failed") {
    return <AlertCircle className="size-3.5 shrink-0 text-[var(--status-error-text)]" />;
  }
  if (status === "cancelled" || status === "skipped") {
    return <XCircle className="size-3.5 shrink-0 text-[var(--text-muted)]" />;
  }
  return <Circle className="size-3.5 shrink-0 text-[var(--border-strong)]" />;
}

export function KrythPlanChecklist({ steps }: { steps: KrythPlanStep[] }) {
  const [expanded, setExpanded] = React.useState(true);

  if (!steps || steps.length === 0) return null;

  const completedCount = steps.filter((s) => isDone(s.status)).length;
  const inProgressStep = steps.find((s) => s.status === "in_progress");

  return (
    <div
      className="mb-4 rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)]"
      data-testid="kryth-plan-checklist"
    >
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex h-9 w-full items-center gap-2 rounded-[8px] px-3 text-left text-[12px] transition-colors hover:bg-[var(--bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--kryth-brand)]"
      >
        <ListChecks className="size-3.5 shrink-0 text-[var(--text-secondary)]" />
        <span className="font-medium text-[var(--text-primary)]">Implementation plan</span>
        <span className="tabular-nums text-[11px] text-[var(--text-muted)]">
          {completedCount}/{steps.length} completed
        </span>
        {!expanded && inProgressStep ? (
          <span className="hidden truncate text-[11px] text-[var(--text-secondary)] sm:inline">
            · {inProgressStep.title}
          </span>
        ) : null}
        <span className="ml-auto text-[var(--text-muted)]">
          {expanded ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        </span>
      </button>

      {expanded ? (
        <ul className="divide-y divide-[var(--border-default)] border-t border-[var(--border-default)]">
          {steps.map((step, index) => (
            <li
              key={step.id || `${index}-${step.title}`}
              className="flex items-start gap-2 px-3 py-1.5 text-[12px]"
            >
              <span className="mt-0.5">
                <StepIcon status={step.status} />
              </span>
              <span
                className={cn(
                  "min-w-0 flex-1 leading-snug",
                  isDone(step.status)
                    ? "text-[var(--text-secondary)]"
                    : step.status === "in_progress"
                      ? "font-medium text-[var(--text-primary)]"
                      : step.status === "cancelled" || step.status === "skipped"
                        ? "line-through text-[var(--text-muted)]"
                        : "text-[var(--text-primary)]",
                )}
              >
                {step.title}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
