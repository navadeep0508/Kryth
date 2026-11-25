import type { SyntaxStyle } from "@opentui/core";
import type { ToolCallRecord } from "../../protocol/types.ts";
import { GLYPHS, THEME, getStatusToken } from "../../theme/monochrome.ts";
import { BrowserToolView } from "./BrowserToolView.tsx";
import { EditToolView } from "./EditToolView.tsx";
import { PatchToolView } from "./PatchToolView.tsx";
import { PlanToolView } from "./PlanToolView.tsx";
import { ReadToolView } from "./ReadToolView.tsx";
import { ResearchToolView } from "./ResearchToolView.tsx";
import { SearchToolView } from "./SearchToolView.tsx";
import { TerminalToolView } from "./TerminalToolView.tsx";
import { WriteToolView } from "./WriteToolView.tsx";
import { clipLines, formatToolDuration, getToolTarget } from "./toolHelpers.ts";

export interface ToolCallItemProps {
  tool: ToolCallRecord;
  expanded: boolean;
  syntaxStyle: SyntaxStyle;
  diffViewMode: "unified" | "split";
}

function displayToolName(name: string): string {
  const labels: Record<string, string> = {
    read: "Read",
    write: "Write",
    edit: "Edit",
    apply_patch: "Patch",
    bash: "Execute",
    terminal_start: "Terminal start",
    terminal_status: "Terminal status",
    terminal_logs: "Terminal logs",
    terminal_input: "Terminal input",
    terminal_stop: "Terminal stop",
    terminal_restart: "Terminal restart",
    terminal_list: "Terminal list",
    grep: "Grep",
    glob: "Glob",
    list_directories: "List",
    search: "Search",
    fetch: "Fetch",
    plan: "Plan",
    memory: "Memory",
    browser_setup: "Browser setup",
    browser_execute_plan: "Browser",
  };
  if (labels[name]) return labels[name];
  if (name.startsWith("browser__")) return `Browser: ${name.slice(9)}`;
  if (name.startsWith("subagent_")) return `Research: ${name.slice(9).replace(/_/g, " ")}`;
  return name.replace(/_/g, " ");
}

export function ToolCallItem({
  tool,
  expanded,
  syntaxStyle,
  diffViewMode,
}: ToolCallItemProps) {
  const statusToken = getStatusToken(tool.status);
  const label = displayToolName(tool.name);
  const target = getToolTarget(tool);
  const duration = formatToolDuration(tool);

  const renderBody = () => {
    if (tool.status === "failed" && tool.error) {
      const { shown, hiddenCount } = clipLines(tool.error.trim(), expanded ? 24 : 3);
      return (
        <box flexDirection="column" paddingLeft={2}>
          <text fg={THEME.error}>
            {GLYPHS.failed} {shown}
          </text>
          {expanded && tool.output && (
            <text fg={THEME.fgMuted}>{clipLines(tool.output.trim(), 24).shown}</text>
          )}
          {hiddenCount > 0 && (
            <text fg={THEME.fgDim}>... {hiddenCount} more lines (Ctrl+O to expand)</text>
          )}
        </box>
      );
    }

    const props = { tool, expanded, syntaxStyle, diffViewMode };

    if (tool.name === "read") return <ReadToolView {...props} />;
    if (tool.name === "write") return <WriteToolView {...props} />;
    if (tool.name === "edit") return <EditToolView {...props} />;
    if (tool.name === "apply_patch") return <PatchToolView {...props} />;
    if (tool.name === "bash" || tool.name.startsWith("terminal_")) {
      return <TerminalToolView {...props} />;
    }
    if (
      tool.name === "browser_setup" ||
      tool.name === "browser_execute_plan" ||
      tool.name.startsWith("browser__")
    ) {
      return <BrowserToolView {...props} />;
    }
    if (
      tool.name === "search" ||
      tool.name === "fetch" ||
      tool.name === "grep" ||
      tool.name === "glob" ||
      tool.name === "list_directories"
    ) {
      return <SearchToolView {...props} />;
    }
    if (tool.name === "plan") return <PlanToolView {...props} />;
    if (tool.name.startsWith("subagent_") || tool.name === "memory") {
      return <ResearchToolView {...props} />;
    }

    const output = (tool.output || "").trim();
    if (!expanded) {
      const lineCount = output ? output.split(/\r?\n/).length : 0;
      return lineCount > 0 ? (
        <text fg={THEME.fgMuted}>
          {"  "}
          {lineCount} lines output
        </text>
      ) : null;
    }

    const { shown, hiddenCount } = clipLines(output, 24);
    return (
      <box flexDirection="column" paddingLeft={2}>
        {shown ? <text fg={THEME.fgSecondary}>{shown}</text> : null}
        {hiddenCount > 0 && <text fg={THEME.fgDim}>... {hiddenCount} more lines</text>}
      </box>
    );
  };

  return (
    <box flexDirection="column" paddingLeft={1}>
      <box flexDirection="row" justifyContent="space-between">
        <text>
          <span fg={statusToken.fg}>{statusToken.glyph} </span>
          <strong fg={THEME.fgPrimary}>{label}</strong>
          {target ? <span fg={THEME.fgSecondary}> {target}</span> : null}
        </text>
        <text>
          <span fg={statusToken.fg}>{statusToken.label}</span>
          {duration ? <span fg={THEME.fgDim}> {duration}</span> : null}
        </text>
      </box>
      {renderBody()}
    </box>
  );
}
