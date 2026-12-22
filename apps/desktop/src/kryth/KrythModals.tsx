import * as React from "react";
import { Button } from "@/components/ui/button";
import { useKrythStore } from "@/services/krythStore";

export function KrythModals() {
  const { pendingPlanReview, respondPlanReview } = useKrythStore();

  const [planFeedback, setPlanFeedback] = React.useState("");

  React.useEffect(() => {
    setPlanFeedback("");
  }, [pendingPlanReview?.requestId]);

  if (!pendingPlanReview) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-lg rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5 shadow-xl space-y-4"
        data-testid="kryth-plan-review-modal"
      >
        <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">
          {pendingPlanReview.title || "Plan Review"}
        </h2>
        {pendingPlanReview.plan ? (
          <pre className="max-h-60 overflow-auto whitespace-pre-wrap rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 font-mono text-[11px]">
            {pendingPlanReview.plan}
          </pre>
        ) : null}
        <textarea
          value={planFeedback}
          onChange={(e) => setPlanFeedback(e.target.value)}
          placeholder="Optional feedback or revision notes..."
          rows={2}
          className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-2.5 text-[12px]"
        />
        <div className="flex justify-end gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void respondPlanReview(pendingPlanReview.requestId, "reject", planFeedback || undefined)}
          >
            Request Changes
          </Button>
          <Button
            size="sm"
            onClick={() => void respondPlanReview(pendingPlanReview.requestId, "approve", planFeedback || undefined)}
          >
            Approve Plan
          </Button>
        </div>
      </div>
    </div>
  );
}
