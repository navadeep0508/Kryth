import { THEME } from "../../theme/monochrome.ts";
import type { DedicatedToolViewProps } from "./ReadToolView.tsx";
import { clipLines } from "./toolHelpers.ts";

export function SearchToolView({ tool, expanded }: DedicatedToolViewProps) {
  const meta = tool.metadata || {};
  const args = tool.arguments || {};
  const query =
    (typeof args.query === "string" && args.query) ||
    (typeof args.pattern === "string" && args.pattern) ||
    (typeof args.url === "string" && args.url) ||
    (typeof args.path === "string" && args.path) ||
    "";

  const parts: string[] = [];
  if (query) parts.push(query);
  if (typeof meta.results === "number") parts.push(`${meta.results} results`);
  if (typeof meta.matches === "number") parts.push(`${meta.matches} matches`);
  if (typeof meta.files_searched === "number") parts.push(`${meta.files_searched} files`);
  if (typeof meta.entries === "number") parts.push(`${meta.entries} entries`);
  if (typeof meta.status_code === "number") parts.push(`HTTP ${meta.status_code}`);
  if (typeof meta.content_length === "number") parts.push(`${meta.content_length} bytes`);

  const summary = parts.join("  ·  ") || "Search completed";

  if (!expanded) {
    return (
      <text fg={THEME.fgMuted}>
        {"  "}
        {summary}
      </text>
    );
  }

  const { shown, hiddenCount } = clipLines((tool.output || "").trim(), 28);

  return (
    <box flexDirection="column" paddingLeft={2}>
      <text fg={THEME.fgSecondary}>{summary}</text>
      {shown ? <text fg={THEME.fgMuted}>{shown}</text> : <text fg={THEME.fgDim}>(no results)</text>}
      {hiddenCount > 0 && <text fg={THEME.fgDim}>... {hiddenCount} more lines</text>}
    </box>
  );
}
