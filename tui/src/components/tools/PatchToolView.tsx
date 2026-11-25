import { DiffView } from "../DiffView.tsx";
import { THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";
import { countDiffLines } from "./toolHelpers.ts";

export function PatchToolView({
  tool,
  expanded,
  syntaxStyle,
  diffViewMode,
}: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const ops = typeof meta.operations === "number" ? meta.operations : undefined;
  const files = typeof meta.files === "number" ? meta.files : undefined;
  const dryRun = Boolean(meta.dry_run);
  const { added, removed } = countDiffLines(tool.diff);

  const parts: string[] = [];
  if (ops !== undefined) parts.push(`${ops} ops`);
  if (files !== undefined) parts.push(`${files} files`);
  if (dryRun) parts.push("dry run");
  if (tool.diff) parts.push(`+${added} -${removed}`);
  const summary = parts.join("  ·  ") || "Patch applied";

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
      {tool.output && <text fg={THEME.fgMuted}>{tool.output.trim()}</text>}
      {tool.diff && (
        <DiffView
          diff={tool.diff}
          syntaxStyle={syntaxStyle}
          viewMode={diffViewMode}
          maxLines={48}
        />
      )}
    </box>
  );
}
