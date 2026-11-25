import { THEME } from "../theme/monochrome.ts";
import { formatContextShort, formatNumber } from "../utils/format.ts";

export interface ContextMeterProps {
  contextTokens: number;
  contextWindow: number;
  contextState: "ok" | "overflow" | "unavailable" | null;
  turnTokens: number;
}

export function ContextMeter({
  contextTokens,
  contextWindow,
  contextState,
  turnTokens,
}: ContextMeterProps) {
  const ctxLabel =
    contextState === "overflow"
      ? `${formatContextShort(contextTokens, contextWindow)} OVERFLOW`
      : contextTokens > 0
        ? formatContextShort(contextTokens, contextWindow)
        : `0/${formatContextShort(0, contextWindow).split("/")[1] || "256.0k"}`;

  return (
    <text>
      <span fg={THEME.fgMuted}>ctx </span>
      <span fg={contextState === "overflow" ? THEME.fgBright : THEME.fgSecondary}>
        {ctxLabel}
      </span>
      {turnTokens > 0 && (
        <span fg={THEME.fgDim}>  ·  turn {formatNumber(turnTokens)}t</span>
      )}
    </text>
  );
}
