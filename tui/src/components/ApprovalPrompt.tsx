import type { SyntaxStyle } from "@opentui/core";
import type { ApprovalActionValue, ApprovalRequestPayload } from "../protocol/types.ts";
import { THEME } from "../theme/monochrome.ts";
import { DiffView } from "./DiffView.tsx";

export interface ApprovalPromptProps {
  approval: ApprovalRequestPayload;
  selectedIndex: number;
  expanded: boolean;
  syntaxStyle: SyntaxStyle;
  diffViewMode: "unified" | "split";
}

export const APPROVAL_OPTIONS: Array<{
  key: string;
  label: string;
  action: ApprovalActionValue;
}> = [
  { key: "Y", label: "Allow once", action: "allow_once" },
  { key: "A", label: "Allow for session", action: "allow_session" },
  { key: "N", label: "Reject", action: "reject" },
];

export function ApprovalPrompt({
  approval,
  selectedIndex,
  expanded,
  syntaxStyle,
  diffViewMode,
}: ApprovalPromptProps) {
  const risk = String(approval.risk_level || "medium").toUpperCase();
  const target =
    approval.command ||
    (approval.affected_paths.length > 0 ? approval.affected_paths.join(", ") : approval.description);

  return (
    <box
      flexDirection="column"
      flexShrink={0}
      border
      borderStyle="single"
      borderColor={approval.is_dangerous ? THEME.fgBright : THEME.borderStrong}
      backgroundColor={THEME.bgElevated}
      paddingX={1}
      paddingY={0}
      marginX={1}
    >
      <box flexDirection="row" justifyContent="space-between">
        <text>
          <strong fg={THEME.fgBright}>APPROVAL REQUIRED</strong>
          <span fg={THEME.fgDim}>  |  </span>
          <span fg={THEME.fgPrimary}>{approval.tool_name}</span>
          {approval.shell_type && approval.shell_type !== "unknown" ? (
            <span fg={THEME.fgMuted}> ({approval.shell_type})</span>
          ) : null}
        </text>
        <text>
          <strong fg={THEME.fgBright}>RISK: {risk}</strong>
          {approval.is_dangerous && <span fg={THEME.fgBright}> [DANGEROUS]</span>}
        </text>
      </box>

      <text fg={THEME.fgSecondary}>{approval.description}</text>

      {approval.command ? (
        <box paddingLeft={1}>
          <text fg={THEME.fgBright}>$ {approval.command}</text>
        </box>
      ) : target ? (
        <box paddingLeft={1}>
          <text fg={THEME.fgPrimary}>{target}</text>
        </box>
      ) : null}

      {expanded && (
        <box flexDirection="column" marginTop={1}>
          <text fg={THEME.fgMuted}>Session scope: {approval.session_scope}</text>
          {approval.affected_paths.length > 0 && (
            <text fg={THEME.fgMuted}>Paths: {approval.affected_paths.join(", ")}</text>
          )}
          {approval.diff && (
            <DiffView
              diff={approval.diff}
              syntaxStyle={syntaxStyle}
              viewMode={diffViewMode}
              maxLines={24}
            />
          )}
        </box>
      )}

      <box flexDirection="row" gap={3} marginTop={1}>
        {APPROVAL_OPTIONS.map((opt, idx) => {
          const isSelected = idx === selectedIndex;
          return (
            <text
              key={opt.action}
              fg={isSelected ? THEME.fgBright : THEME.fgMuted}
              bg={isSelected ? THEME.bgSelection : undefined}
            >
              {isSelected ? `> [${opt.key}] ${opt.label} ` : `  [${opt.key}] ${opt.label} `}
            </text>
          );
        })}
      </box>

      <text fg={THEME.fgDim}>
        Up/Down select  ·  Enter confirm  ·  Y/A/N quick key  ·  Ctrl+O details  ·  Esc cancel
      </text>
    </box>
  );
}
