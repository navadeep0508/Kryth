import type { PlanSnapshot } from "../protocol/types.ts";
import { THEME } from "../theme/monochrome.ts";

export interface PlanPanelProps {
  plan: PlanSnapshot;
}

export function PlanPanel({ plan }: PlanPanelProps) {
  const steps = plan.steps || [];
  const phases = plan.benchmark_phases || [];
  if (steps.length === 0 && phases.length === 0) {
    return null;
  }

  const completed = plan.completed ?? steps.filter((s) => s.status === "completed").length;
  const total = plan.total ?? steps.length;

  return (
    <box
      flexDirection="column"
      flexShrink={0}
      paddingX={1}
      border={["top"]}
      borderStyle="single"
      borderColor={THEME.border}
      backgroundColor={THEME.bgElevated}
    >
      <box flexDirection="row" justifyContent="space-between">
        <text>
          <strong fg={THEME.fgPrimary}>PLAN</strong>
          {total > 0 && (
            <span fg={THEME.fgMuted}>
              {" "}
              {completed}/{total} completed
            </span>
          )}
        </text>
        {plan.task_status && (
          <text fg={THEME.fgDim}>{plan.task_status.toUpperCase()}</text>
        )}
      </box>
      {steps.map((step) => {
        const mark =
          step.status === "completed" ? "[x]" : step.status === "failed" ? "[!]" : "[ ]";
        const fg =
          step.status === "completed"
            ? THEME.fgMuted
            : step.status === "failed"
              ? THEME.fgBright
              : THEME.fgPrimary;
        return (
          <text key={step.id} fg={fg}>
            {"  "}
            {mark} {step.content}
          </text>
        );
      })}
    </box>
  );
}
