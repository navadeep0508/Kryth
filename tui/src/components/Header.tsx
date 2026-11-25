import { GLYPHS, THEME } from "../theme/monochrome.ts";
import { truncateEnd, truncateMid } from "../utils/format.ts";

export interface HeaderProps {
  model: string;
  provider: string;
  cwd: string;
  gitBranch: string | null;
  shortId: string;
  connected: boolean;
  width: number;
}

export function Header({
  model,
  provider,
  cwd,
  gitBranch,
  shortId,
  connected,
  width,
}: HeaderProps) {
  const isNarrow = width < 72;
  const isWide = width >= 104;

  const modelBudget = isNarrow ? Math.max(12, Math.floor(width * 0.35)) : 42;
  const cwdBudget = isNarrow
    ? Math.max(12, Math.floor(width * 0.36))
    : Math.max(18, Math.floor(width * 0.38));

  const shownModel = truncateEnd(model || "unconfigured", modelBudget);
  const shownCwd = truncateMid(cwd, cwdBudget);

  return (
    <box
      flexDirection="row"
      justifyContent="space-between"
      flexShrink={0}
      paddingX={1}
      border={["bottom"]}
      borderStyle="single"
      borderColor={THEME.border}
      backgroundColor={THEME.bg}
    >
      <text flexShrink={1}>
        <span fg={THEME.accent}>{GLYPHS.brand} </span>
        <strong fg={THEME.fgBright}>KRYTH</strong>
        <span fg={THEME.fgDim}>  {GLYPHS.bullet}  </span>
        <span fg={THEME.fgSecondary}>{shownModel}</span>
        {!isNarrow && provider ? (
          <span fg={THEME.fgDim}> ({provider})</span>
        ) : null}
      </text>
      <text flexShrink={1}>
        <span fg={THEME.fgMuted}>{shownCwd}</span>
        {!isNarrow && gitBranch ? (
          <span fg={THEME.accent}> [{gitBranch}]</span>
        ) : null}
        {isWide && shortId ? (
          <span fg={THEME.fgDim}>  #{shortId}</span>
        ) : null}
        {!connected ? (
          <span fg={THEME.warning}>  {GLYPHS.running} connecting</span>
        ) : null}
      </text>
    </box>
  );
}
