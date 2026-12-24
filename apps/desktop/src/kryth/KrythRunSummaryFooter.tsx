import { AlertCircle, CheckCircle2 } from "lucide-react";
import type { KrythRunSummary } from "@/services/krythStore";

export function KrythRunSummaryFooter({
  summary,
  changedFileCount,
  onViewChanges,
}: {
  summary: KrythRunSummary | null;
  changedFileCount: number;
  onViewChanges?: () => void;
}) {
  if (!summary) return null;

  const parts: string[] = [];
  if (summary.filesInspected > 0) {
    parts.push(`${summary.filesInspected} file${summary.filesInspected === 1 ? "" : "s"} inspected`);
  }
  const modCount = Math.max(summary.filesModified, changedFileCount);
  if (modCount > 0) {
    parts.push(`${modCount} file${modCount === 1 ? "" : "s"} changed`);
  }
  if (summary.testsPassed === true) parts.push("Checks passed");
  else if (summary.testsPassed === false) parts.push("Checks failed");
  if (summary.totalTokens && summary.totalTokens > 0) {
    parts.push(`${summary.totalTokens.toLocaleString()} tokens`);
  }

  return (
    <div
      className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 text-[11.5px]"
      data-testid="kryth-run-summary"
    >
      <div className="flex min-w-0 items-center gap-2">
        {summary.interrupted ? (
          <AlertCircle className="size-3.5 shrink-0 text-[var(--status-warning-text)]" />
        ) : (
          <CheckCircle2 className="size-3.5 shrink-0 text-[var(--status-success-text)]" />
        )}
        <span className="font-medium text-[var(--text-primary)]">
          {summary.interrupted ? summary.interruptionReason || "Task interrupted" : "Task completed"}
        </span>
        {parts.length > 0 ? (
          <span className="truncate tabular-nums text-[var(--text-secondary)]">
            · {parts.join(" · ")}
          </span>
        ) : null}
      </div>
      {modCount > 0 && onViewChanges ? (
        <button
          type="button"
          onClick={onViewChanges}
          className="shrink-0 rounded-[4px] px-2 py-0.5 text-[11px] font-medium text-[var(--kryth-brand)] hover:bg-[var(--bg-selected)]"
        >
          View changes
        </button>
      ) : null}
    </div>
  );
}
