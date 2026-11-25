import { DiffView } from "../DiffView.tsx";
import { GLYPHS, THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";
import { countDiffLines, guessFiletype } from "./toolHelpers.ts";

export function EditToolView({
  tool,
  expanded,
  syntaxStyle,
  diffViewMode,
}: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const filePath = String(tool.arguments.path || meta.path || "file");
  const { added, removed } = countDiffLines(tool.diff);

  if (!expanded) {
    return (
      <text>
        <span fg={THEME.fgMuted}>
          {"  "}
          {filePath}  {GLYPHS.bullet}  {" "}
        </span>
        <span fg={THEME.success}>+{added}</span>
        <span fg={THEME.fgDim}> </span>
        <span fg={THEME.error}>-{removed}</span>
        <span fg={THEME.fgMuted}> lines</span>
      </text>
    );
  }

  return (
    <box flexDirection="column" paddingLeft={2}>
      {tool.diff ? (
        <DiffView
          diff={tool.diff}
          filePath={filePath}
          status="applied"
          filetype={guessFiletype(filePath)}
          syntaxStyle={syntaxStyle}
          viewMode={diffViewMode}
        />
      ) : (
        tool.output && <text fg={THEME.fgMuted}>{tool.output.trim()}</text>
      )}
    </box>
  );
}
