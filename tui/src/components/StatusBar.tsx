import type { AgentStateValue } from "../protocol/types.ts";
import { GLYPHS, THEME } from "../theme/monochrome.ts";
import { truncateEnd } from "../utils/format.ts";
import { ContextMeter } from "./ContextMeter.tsx";

export interface StatusBarProps {
  model?: string;
  provider?: string;
  executionModeLabel: string;
  approvalPolicyLabel: string;
  agentState: AgentStateValue;
  detailExpanded: boolean;
  contextTokens: number;
  contextWindow: number;
  contextState: "ok" | "overflow" | "unavailable" | null;
  turnTokens: number;
  width: number;
}

function getAgentStateDisplay(agentState: AgentStateValue): {
  glyph: string;
  label: string;
  fg: string;
} {
  switch (agentState) {
    case "thinking":
      return { glyph: GLYPHS.running, label: "THINKING", fg: THEME.accent };
    case "responding":
      return { glyph: GLYPHS.running, label: "STREAMING", fg: THEME.accent };
    case "running":
      return { glyph: GLYPHS.running, label: "RUNNING", fg: THEME.accent };
    case "awaiting_approval":
      return { glyph: GLYPHS.awaitingApproval, label: "APPROVAL", fg: THEME.warning };
    default:
      return { glyph: GLYPHS.pending, label: "READY", fg: THEME.fgSecondary };
  }
}

export function StatusBar({
  model,
  executionModeLabel,
  approvalPolicyLabel,
  agentState,
  detailExpanded,
  contextTokens,
  contextWindow,
  contextState,
  turnTokens,
  width,
}: StatusBarProps) {
  const isNarrow = width < 76;
  const stateDisplay = getAgentStateDisplay(agentState);

  const shortcuts =
    width >= 140
      ? "Enter send · Shift+Tab mode · Ctrl+O details · Ctrl+P palette · Esc stop"
      : width >= 106
        ? "Shift+Tab mode · Ctrl+O details · Ctrl+P palette"
        : "";

  return (
    <box
      flexDirection="row"
      justifyContent="space-between"
      flexShrink={0}
      gap={1}
      paddingX={1}
      border={["top"]}
      borderStyle="single"
      borderColor={THEME.border}
      backgroundColor={THEME.bg}
    >
      <text flexShrink={1}>
        <strong fg={stateDisplay.fg}>
          {stateDisplay.glyph} {stateDisplay.label}
        </strong>
        <span fg={THEME.fgDim}> | </span>
        <span fg={THEME.fgPrimary}>mode:{executionModeLabel}</span>
        {!isNarrow && (
          <>
            <span fg={THEME.fgDim}> | </span>
            <span fg={THEME.fgMuted}>approval:{approvalPolicyLabel}</span>
          </>
        )}
        {width >= 96 && model && (
          <>
            <span fg={THEME.fgDim}> | </span>
            <span fg={THEME.fgMuted}>{truncateEnd(model, 22)}</span>
          </>
        )}
        {detailExpanded && <span fg={THEME.accent}> | [DETAILS]</span>}
      </text>
      <box flexDirection="row" gap={2} flexShrink={0}>
        <ContextMeter
          contextTokens={contextTokens}
          contextWindow={contextWindow}
          contextState={contextState}
          turnTokens={turnTokens}
        />
        {shortcuts ? <text fg={THEME.fgDim}>{shortcuts}</text> : null}
      </box>
    </box>
  );
}
