import type { FileDiffAttachment } from "../types/kryth-bridge";
import type { KrythToolCallItem } from "./krythStore";

export type ActivityCategory =
  | "file"
  | "search"
  | "terminal"
  | "analysis"
  | "browser"
  | "plan"
  | "agent"
  | "other";

export type ToolGroupCategory = "explore" | "edit" | "run" | "plan" | "other";

export function basename(path: string): string {
  return path.split(/[\\/]+/).filter(Boolean).pop() || path;
}

export function isEditTool(toolKind: string): boolean {
  return (
    toolKind === "edit" ||
    toolKind === "write" ||
    toolKind === "apply_patch" ||
    toolKind === "multi_write"
  );
}

export function isBrowserTool(name: string, toolKind: string): boolean {
  return toolKind === "browser" || /browser/.test(name.toLowerCase());
}

export function isBackgroundTool(name: string, toolKind: string): boolean {
  const normalized = name.trim().toLowerCase();
  return (
    toolKind === "task" ||
    /subagent|background|terminal_(start|list|output|stop|restart|spawn)|process/.test(normalized)
  );
}

export function extractToolPath(call: Pick<KrythToolCallItem, "arguments" | "diff" | "metadata">): string {
  const args = call.arguments || {};
  return (
    (typeof args.path === "string" && args.path) ||
    (typeof args.file_path === "string" && args.file_path) ||
    (call.diff && call.diff.path) ||
    (typeof call.metadata?.path === "string" && (call.metadata.path as string)) ||
    (typeof call.metadata?.filePath === "string" && (call.metadata.filePath as string)) ||
    ""
  );
}

export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return "";
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

export function classifyToolGroup(call: KrythToolCallItem): ToolGroupCategory {
  if (
    call.toolKind === "read" ||
    call.toolKind === "glob" ||
    call.toolKind === "grep" ||
    call.toolKind === "lsp" ||
    call.name === "list_directories"
  ) {
    return "explore";
  }
  if (isEditTool(call.toolKind)) return "edit";
  if (call.toolKind === "bash") return "run";
  if (call.toolKind === "todowrite" || call.name === "plan") return "plan";
  return "other";
}

export function summarizeToolGroup(
  category: ToolGroupCategory,
  calls: KrythToolCallItem[],
): { summary: string; hints: string[] } {
  const running = calls.some((c) => c.status === "running");
  if (category === "explore") {
    const searchCalls = calls.filter(
      (c) => c.toolKind === "glob" || c.toolKind === "grep" || c.name === "list_directories",
    ).length;
    const readPaths = new Set(
      calls
        .filter((c) => c.toolKind === "read")
        .map((c) => extractToolPath(c))
        .filter(Boolean),
    );
    const readCount = readPaths.size || calls.filter((c) => c.toolKind === "read").length;
    const parts: string[] = [];
    if (readCount > 0) {
      parts.push(`${running ? "Reading" : "Read"} ${readCount} file${readCount === 1 ? "" : "s"}`);
    }
    if (searchCalls > 0) {
      parts.push(`${running ? "Searching" : "Searched"} ${searchCalls} time${searchCalls === 1 ? "" : "s"}`);
    }
    const hints = Array.from(
      new Set(
        Array.from(readPaths)
          .map((p) => basename(p))
          .filter(Boolean),
      ),
    ).slice(0, 3);
    return {
      summary: parts.join(" · ") || `${running ? "Inspecting" : "Inspected"} ${calls.length} items`,
      hints,
    };
  }
  if (category === "edit") {
    const paths = new Set(calls.map((c) => extractToolPath(c)).filter(Boolean));
    const count = paths.size || calls.length;
    return {
      summary: `${running ? "Updating" : "Updated"} ${count} file${count === 1 ? "" : "s"}`,
      hints: Array.from(paths).map(basename).slice(0, 3),
    };
  }
  if (category === "plan") {
    return { summary: running ? "Updating plan" : "Updated plan", hints: [] };
  }
  const failures = calls.filter((c) => c.status === "error").length;
  return {
    summary: `${running ? "Running" : "Ran"} ${calls.length} check${calls.length === 1 ? "" : "s"}${
      failures > 0 ? ` · ${failures} failed` : ""
    }`,
    hints: [],
  };
}

export type ToolActivityGroup =
  | { kind: "single"; call: KrythToolCallItem }
  | { kind: "group"; category: ToolGroupCategory; calls: KrythToolCallItem[]; summary: string; hints: string[] };

export function groupToolActivities(calls: KrythToolCallItem[]): ToolActivityGroup[] {
  const groups: ToolActivityGroup[] = [];
  let index = 0;
  while (index < calls.length) {
    const current = calls[index];
    const category = classifyToolGroup(current);
    if (category === "other") {
      groups.push({ kind: "single", call: current });
      index += 1;
      continue;
    }
    let end = index + 1;
    while (end < calls.length && classifyToolGroup(calls[end]) === category) end += 1;
    const run = calls.slice(index, end);
    if (run.length === 1) {
      groups.push({ kind: "single", call: current });
    } else {
      const { summary, hints } = summarizeToolGroup(category, run);
      groups.push({ kind: "group", category, calls: run, summary, hints });
    }
    index = end;
  }
  return groups;
}

export function formatReadableArgs(args: Record<string, unknown>): Array<{ key: string; value: string }> {
  const entries: Array<{ key: string; value: string }> = [];
  const skip = new Set(["content", "old_string", "new_string", "patch", "diff"]);
  for (const [key, raw] of Object.entries(args || {})) {
    if (skip.has(key) || raw === undefined || raw === null || raw === "") continue;
    const val =
      typeof raw === "string"
        ? raw
        : Array.isArray(raw)
          ? raw.map((item) => (typeof item === "string" ? item : JSON.stringify(item))).join(", ")
          : typeof raw === "object"
            ? JSON.stringify(raw)
            : String(raw);
    if (val) entries.push({ key, value: val });
  }
  return entries;
}

export interface AggregatedFileChange {
  path: string;
  name: string;
  kind: "created" | "modified" | "deleted";
  additions: number;
  deletions: number;
  diff: string;
  attachment: FileDiffAttachment;
}

export function aggregateChangedFiles(
  changedFiles: Record<string, FileDiffAttachment> | undefined,
): AggregatedFileChange[] {
  if (!changedFiles) return [];
  return Object.values(changedFiles)
    .filter((item) => Boolean(item?.path))
    .map((item) => {
      const isDeleted =
        !item.is_new_file &&
        item.modified_content === "" &&
        item.original_content !== "" &&
        item.deletions > 0 &&
        item.additions === 0;
      return {
        path: item.path,
        name: basename(item.path),
        kind: (item.is_new_file ? "created" : isDeleted ? "deleted" : "modified") as
          | "created"
          | "modified"
          | "deleted",
        additions: Number(item.additions ?? 0),
        deletions: Number(item.deletions ?? 0),
        diff: item.diff || "",
        attachment: item,
      };
    })
    .sort((a, b) => a.path.localeCompare(b.path));
}
