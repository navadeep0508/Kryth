import type { PlanStep } from "../../protocol/types.ts";
import { THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";

export function PlanToolView({ tool, expanded }: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const steps = Array.isArray(meta.steps) ? (meta.steps as PlanStep[]) : [];
  const completed = typeof meta.completed === "number" ? meta.completed : 0;
  const total = typeof meta.total === "number" ? meta.total : steps.length;

  const summary = total > 0 ? `${completed}/${total} completed` : "Plan updated";

  if (!expanded) {
    return (
      <text fg={THEME.fgMuted}>
        {"  "}
        {summary}
      </text>
    );
  }

  return (
    <box flexDirection="column" paddingLeft={2}>
      <text fg={THEME.fgSecondary}>{summary}</text>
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
