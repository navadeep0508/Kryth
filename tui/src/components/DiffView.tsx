import type { SyntaxStyle } from "@opentui/core";
import { GLYPHS, THEME } from "../theme/monochrome.ts";
import { countDiffLines } from "./tools/toolHelpers.ts";

export interface DiffViewProps {
  diff: string;
  syntaxStyle: SyntaxStyle;
  filetype?: string;
  filePath?: string;
  status?: "proposed" | "applied";
  viewMode?: "unified" | "split";
  maxLines?: number;
}

export function DiffView({
  diff,
  syntaxStyle,
  filetype,
  filePath,
  status,
  viewMode = "unified",
  maxLines = 60,
}: DiffViewProps) {
  const lines = diff.split(/\r?\n/);
  const truncated = lines.length > maxLines;
  const displayDiff = truncated ? lines.slice(0, maxLines).join("\n") : diff;
  const { added, removed } = countDiffLines(diff);

  return (
    <box flexDirection="column" paddingLeft={1}>
      {(filePath || status) && (
        <box flexDirection="row" justifyContent="space-between" marginBottom={0}>
          <text>
            {status && (
              <strong fg={status === "proposed" ? THEME.warning : THEME.success}>
                [{status.toUpperCase()}]{" "}
              </strong>
            )}
            {filePath && <span fg={THEME.fgSecondary}>{filePath}</span>}
          </text>
          <text>
            <span fg={THEME.success}>+{added}</span>
            <span fg={THEME.fgDim}> / </span>
            <span fg={THEME.error}>-{removed}</span>
          </text>
        </box>
      )}
      <diff
        diff={displayDiff}
        view={viewMode}
        filetype={filetype}
        syntaxStyle={syntaxStyle}
        showLineNumbers
        fg={THEME.fgPrimary}
        addedBg={THEME.diffAddedBg}
        removedBg={THEME.diffRemovedBg}
        contextBg={THEME.diffContextBg}
        addedSignColor={THEME.success}
        removedSignColor={THEME.error}
        lineNumberFg={THEME.diffLineNumFg}
      />
      {truncated && (
        <text fg={THEME.fgDim}>
          {GLYPHS.bullet} {lines.length - maxLines} more diff lines omitted
        </text>
      )}
    </box>
  );
}
