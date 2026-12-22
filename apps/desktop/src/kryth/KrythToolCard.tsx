import * as React from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  FileCode2,
  FolderSearch,
  Globe,
  ListTodo,
  Loader2,
  Search,
  Sparkles,
  Terminal,
  XCircle,
} from "lucide-react";
import type { KrythToolCallItem } from "@/services/krythStore";

function iconForTool(kind: string) {
  switch (kind) {
    case "bash":
      return Terminal;
    case "read":
    case "write":
    case "edit":
    case "apply_patch":
    case "lsp":
      return FileCode2;
    case "glob":
    case "grep":
      return FolderSearch;
    case "websearch":
    case "webfetch":
      return Search;
    case "browser":
      return Globe;
    case "todowrite":
      return ListTodo;
    default:
      return Sparkles;
  }
}

function summarizeArgs(args: Record<string, unknown>): string {
  if (typeof args.command === "string") return args.command;
  if (typeof args.file_path === "string") return args.file_path;
  if (typeof args.path === "string") return args.path;
  if (typeof args.url === "string") return args.url;
  if (typeof args.query === "string") return args.query;
  if (typeof args.pattern === "string") return args.pattern;
  if (typeof args.goal === "string") return args.goal;
  const firstVal = Object.values(args).find((v) => typeof v === "string" && v.trim().length > 0);
  return typeof firstVal === "string" ? firstVal.slice(0, 80) : "";
}

export function KrythToolCard({ tool }: { tool: KrythToolCallItem }) {
  const [expanded, setExpanded] = React.useState(false);
  const Icon = iconForTool(tool.toolKind);
  const summary = summarizeArgs(tool.arguments);

  return (
    <div
      className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] text-[12px]"
      data-testid={`tool-card-${tool.name}`}
    >
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center gap-2 px-3 py-2 text-left hover:bg-[var(--bg-hover)] rounded-lg transition-colors"
      >
        {tool.status === "running" ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin text-[var(--kryth-brand-link)]" />
        ) : tool.status === "completed" ? (
          <CheckCircle2 className="size-3.5 shrink-0 text-[var(--status-success-text)]" />
        ) : (
          <XCircle className="size-3.5 shrink-0 text-[var(--status-error-text)]" />
        )}
        <Icon className="size-3.5 shrink-0 text-[var(--text-secondary)]" strokeWidth={1.6} />
        <span className="font-mono font-medium text-[var(--text-primary)]">{tool.name}</span>
        {summary ? (
          <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-[var(--text-secondary)]">
            {summary}
          </span>
        ) : (
          <span className="flex-1" />
        )}
        {tool.diff ? (
          <span className="shrink-0 font-mono text-[11px] tabular-nums">
            <span className="text-[var(--status-success-text)]">+{tool.diff.additions}</span>{" "}
            <span className="text-[var(--status-error-text)]">-{tool.diff.deletions}</span>
          </span>
        ) : null}
        {tool.exitCode != null ? (
          <span className="shrink-0 rounded bg-[var(--bg-hover)] px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-[var(--text-secondary)]">
            exit {tool.exitCode}
          </span>
        ) : null}
        {tool.durationMs != null ? (
          <span className="shrink-0 font-mono text-[10px] tabular-nums text-[var(--text-muted)]">
            {tool.durationMs}ms
          </span>
        ) : null}
        {expanded ? (
          <ChevronDown className="size-3.5 shrink-0 text-[var(--text-secondary)]" />
        ) : (
          <ChevronRight className="size-3.5 shrink-0 text-[var(--text-secondary)]" />
        )}
      </button>

      {expanded ? (
        <div className="space-y-2 border-t border-[var(--border-default)] px-3 py-2.5">
          {Object.keys(tool.arguments).length > 0 ? (
            <div>
              <div className="mb-1 text-[10px] font-medium text-[var(--text-secondary)]">Arguments</div>
              <pre className="max-h-36 overflow-auto rounded bg-[var(--bg-subtle)] p-2 font-mono text-[11px] text-[var(--text-primary)]">
                {JSON.stringify(tool.arguments, null, 2)}
              </pre>
            </div>
          ) : null}

          {tool.diff?.diff ? (
            <div>
              <div className="mb-1 flex items-center justify-between text-[10px] font-medium text-[var(--text-secondary)]">
                <span>Diff: {tool.diff.path}</span>
                <span className="tabular-nums">
                  +{tool.diff.additions} / -{tool.diff.deletions}
                </span>
              </div>
              <pre className="max-h-60 overflow-auto rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] p-2 font-mono text-[11px]">
                {tool.diff.diff.split("\n").map((line, i) => {
                  const cls = line.startsWith("+") && !line.startsWith("+++")
                    ? "text-[var(--status-success-text)]"
                    : line.startsWith("-") && !line.startsWith("---")
                      ? "text-[var(--status-error-text)]"
                      : line.startsWith("@@")
                        ? "text-[var(--kryth-brand-link)]"
                        : "text-[var(--text-secondary)]";
                  return (
                    <div key={i} className={cls}>
                      {line}
                    </div>
                  );
                })}
              </pre>
            </div>
          ) : null}

          {tool.output ? (
            <div>
              <div className="mb-1 text-[10px] font-medium text-[var(--text-secondary)]">Output</div>
              <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded bg-[var(--bg-subtle)] p-2 font-mono text-[11px] text-[var(--text-primary)]">
                {tool.output}
              </pre>
            </div>
          ) : null}

          {tool.error ? (
            <div>
              <div className="mb-1 text-[10px] font-medium text-[var(--status-error-text)]">Error</div>
              <pre className="max-h-40 overflow-auto whitespace-pre-wrap rounded border border-[var(--status-error)]/30 bg-[var(--status-error)]/5 p-2 font-mono text-[11px] text-[var(--status-error-text)]">
                {tool.error}
              </pre>
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
