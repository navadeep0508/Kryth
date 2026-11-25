import { GLYPHS, THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";
import { clipLines } from "./toolHelpers.ts";

export function ResearchToolView({ tool, expanded }: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const args = tool.arguments || {};
  const output = (tool.output || "").trim();
  const lines = output.split(/\r?\n/);

  const objective =
    (typeof args.goal === "string" && args.goal) ||
    (typeof args.query === "string" && args.query) ||
    undefined;
  const terminationLine = lines.find((l) => l.trim().startsWith("Termination:"));
  const toolsLine = lines.find((l) => l.trim().startsWith("Tools called:"));
  const role = tool.name.replace(/^subagent_/, "").replace(/_/g, " ");

  const parts: string[] = [role];
  if (terminationLine) parts.push(terminationLine.split(":").slice(1).join(":").trim());
  if (toolsLine) {
    const called = toolsLine
      .split(":")
      .slice(1)
      .join(":")
      .trim()
      .split(",")
      .map((s) => s.trim())
      .filter((s) => s && s !== "None");
    if (called.length > 0) {
      parts.push(`${called.length} sources/tools`);
    }
  }
  if (typeof meta.action === "string") parts.push(meta.action);
  if (typeof meta.count === "number") parts.push(`${meta.count} entries`);

  if (!expanded) {
    return (
      <box flexDirection="column" paddingLeft={2}>
        <text fg={THEME.fgMuted}>{parts.join(`  ${GLYPHS.bullet}  `)}</text>
        {tool.status === "running" && tool.progressLines.length > 0 && (
          <text fg={THEME.fgDim}>
            {"  "}
            {tool.progressLines[tool.progressLines.length - 1]}
          </text>
        )}
      </box>
    );
  }

  const { shown, hiddenCount } = clipLines(output, 32);

  return (
    <box flexDirection="column" paddingLeft={2}>
      {objective && <text fg={THEME.fgSecondary}>Objective: {objective}</text>}
      <text fg={THEME.fgMuted}>{parts.join(`  ${GLYPHS.bullet}  `)}</text>
      {shown ? <text fg={THEME.fgMuted}>{shown}</text> : <text fg={THEME.fgDim}>(no output)</text>}
      {hiddenCount > 0 && <text fg={THEME.fgDim}>... {hiddenCount} more lines</text>}
    </box>
  );
}
