import { DiffView } from "../DiffView.tsx";
import { GLYPHS, THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";
import { countDiffLines, guessFiletype } from "./toolHelpers.ts";

export function WriteToolView({
  tool,
  expanded,
  syntaxStyle,
  diffViewMode,
}: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const filePath = String(tool.arguments.path || meta.path || "file");
  const isNew = Boolean(meta.is_new_file);
  const lineCount = typeof meta.lines === "number" ? meta.lines : undefined;
  const bytes = typeof meta.bytes === "number" ? meta.bytes : undefined;
  const { added, removed } = countDiffLines(tool.diff);

  const actionWord =
    tool.status === "running"
      ? isNew
        ? "Creating"
        : "Writing"
      : isNew
        ? "Created"
        : "Updated";

  const metrics: string[] = [];
  if (lineCount !== undefined) metrics.push(`${lineCount} lines`);
  if (bytes !== undefined) metrics.push(`${bytes}B`);
  if (!isNew && tool.diff) metrics.push(`+${added} -${removed}`);

  const summary = `${actionWord} ${filePath}${metrics.length ? `  ${GLYPHS.bullet}  ${metrics.join(`  ${GLYPHS.bullet}  `)}` : ""}`;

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
