import type { ToolCallRecord } from "../../protocol/types.ts";

export function guessFiletype(filePath: string | undefined): string | undefined {
  if (!filePath) return undefined;
  const lower = filePath.toLowerCase();
  const ext = lower.includes(".") ? lower.slice(lower.lastIndexOf(".") + 1) : "";
  const map: Record<string, string> = {
    ts: "typescript",
    tsx: "tsx",
    js: "javascript",
    jsx: "jsx",
    py: "python",
    json: "json",
    md: "markdown",
    toml: "toml",
    yaml: "yaml",
    yml: "yaml",
    sh: "bash",
    bash: "bash",
    ps1: "powershell",
    rs: "rust",
    go: "go",
    css: "css",
    html: "html",
    sql: "sql",
  };
  return map[ext];
}

export function countDiffLines(diff: string | null | undefined): { added: number; removed: number } {
  if (!diff) return { added: 0, removed: 0 };
  let added = 0;
  let removed = 0;
  for (const line of diff.split(/\r?\n/)) {
    if (line.startsWith("+++") || line.startsWith("---")) continue;
    if (line.startsWith("+")) added++;
    else if (line.startsWith("-")) removed++;
  }
  return { added, removed };
}

export function extractReadCode(output: string): { startLine: number; code: string } {
  const lines = output.split(/\r?\n/);
  let bodyLines = lines;
  // Strip optional "Showing lines X-Y of Z\n\n" header emitted by ReadFileTool
  if (lines[0]?.startsWith("Showing lines ")) {
    bodyLines = lines.slice(1);
    while (bodyLines.length > 0 && bodyLines[0]?.trim() === "") {
      bodyLines = bodyLines.slice(1);
    }
  }
  let startLine = 1;
  const cleaned: string[] = [];
  for (let i = 0; i < bodyLines.length; i++) {
    const raw = bodyLines[i] ?? "";
    const match = raw.match(/^\s*(\d+)\|(.*)$/);
    if (match) {
      if (i === 0) {
        startLine = Number(match[1]) || 1;
      }
      cleaned.push(match[2] ?? "");
    } else {
      cleaned.push(raw);
    }
  }
  return { startLine, code: cleaned.join("\n") };
}

export function getToolTarget(tool: ToolCallRecord): string {
  const args = tool.arguments || {};
  for (const key of ["path", "url", "command", "pattern", "query", "name", "goal"]) {
    const val = args[key];
    if (typeof val === "string" && val.trim()) {
      return val.trim().split(/\r?\n/)[0]!;
    }
  }
  if (typeof args.action === "string") {
    return args.action;
  }
  return "";
}

export function formatToolDuration(tool: ToolCallRecord): string {
  if (!tool.completedAt) return "";
  const ms = Math.max(1, tool.completedAt - tool.startedAt);
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function clipLines(text: string, maxLines: number): { shown: string; hiddenCount: number } {
  const lines = text.split(/\r?\n/);
  if (lines.length <= maxLines) {
    return { shown: text, hiddenCount: 0 };
  }
  return {
    shown: lines.slice(0, maxLines).join("\n"),
    hiddenCount: lines.length - maxLines,
  };
}
