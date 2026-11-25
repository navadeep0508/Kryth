import { GLYPHS, THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";
import { clipLines } from "./toolHelpers.ts";

export function BrowserToolView({ tool, expanded }: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const args = tool.arguments || {};
  const goal = typeof args.goal === "string" ? args.goal : undefined;
  const finalUrl = typeof meta.final_url === "string" ? meta.final_url : undefined;
  const verificationStatus =
    typeof meta.verification_status === "string" ? meta.verification_status : undefined;
  const actionsExecuted =
    typeof meta.actions_executed === "number" ? meta.actions_executed : undefined;
  const actionsPlanned =
    typeof meta.actions_planned === "number" ? meta.actions_planned : undefined;
  const stepOutcomes = Array.isArray(meta.step_outcomes)
    ? (meta.step_outcomes as Array<Record<string, unknown>>)
    : [];
  const innerParams =
    args.params && typeof args.params === "object"
      ? (args.params as Record<string, unknown>)
      : {};
  const navUrl =
    finalUrl ||
    (typeof innerParams.url === "string" ? innerParams.url : undefined) ||
    (typeof args.url === "string" ? args.url : undefined);
  const actionLabel = typeof args.action === "string" ? args.action : undefined;

  const summaryParts: string[] = [];
  if (goal) summaryParts.push(goal);
  if (actionLabel) summaryParts.push(`action:${actionLabel}`);
  if (navUrl) summaryParts.push(`page:${navUrl}`);
  if (actionsExecuted !== undefined && actionsPlanned !== undefined) {
    summaryParts.push(`${actionsExecuted}/${actionsPlanned} steps`);
  }
  if (verificationStatus) {
    summaryParts.push(`verify:${verificationStatus}`);
  }

  if (!expanded) {
    return (
      <text fg={THEME.fgMuted}>
        {"  "}
        {summaryParts.join(`  ${GLYPHS.bullet}  `) || "Browser action"}
      </text>
    );
  }

  const { shown, hiddenCount } = clipLines((tool.output || "").trim(), 24);

  return (
    <box flexDirection="column" paddingLeft={2}>
      {navUrl && <text fg={THEME.fgSecondary}>Page: {navUrl}</text>}
      {actionLabel && <text fg={THEME.fgMuted}>Action: {actionLabel}</text>}
      {verificationStatus && (
        <text fg={verificationStatus === "verified" ? THEME.success : THEME.warning}>
          Verification: {verificationStatus}
        </text>
      )}
      {stepOutcomes.map((step, idx) => (
        <text key={idx} fg={THEME.fgMuted}>
          {"  "}
          [{String(step.outcome || "step")}] {String(step.tool || "bsk")}{" "}
          {step.action ? `(${String(step.action)})` : ""}
        </text>
      ))}
      {shown && <text fg={THEME.fgMuted}>{shown}</text>}
      {hiddenCount > 0 && <text fg={THEME.fgDim}>... {hiddenCount} more lines</text>}
    </box>
  );
}
