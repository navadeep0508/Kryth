import * as React from "react";
import { ChevronDown, ChevronRight, FileCode2, FileMinus2, FilePlus2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { aggregateChangedFiles, type AggregatedFileChange } from "@/services/agentActivity";
import type { FileDiffAttachment } from "@/types/kryth-bridge";

function ChangeIcon({ kind }: { kind: AggregatedFileChange["kind"] }) {
  if (kind === "created") return <FilePlus2 className="size-3.5 shrink-0 text-[var(--status-success-text)]" />;
  if (kind === "deleted") return <FileMinus2 className="size-3.5 shrink-0 text-[var(--status-error-text)]" />;
  return <FileCode2 className="size-3.5 shrink-0 text-[var(--text-secondary)]" />;
}

function ChangeLabel(kind: AggregatedFileChange["kind"]): string {
  if (kind === "created") return "Created";
  if (kind === "deleted") return "Deleted";
  return "Modified";
}

function InlineDiffPreview({ diff }: { diff: string }) {
  const lines = diff.split(/\r?\n/);
  const preview = lines.slice(0, 60);
  return (
    <pre className="max-h-56 overflow-auto border-t border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 font-mono text-[11px] leading-[1.45]">
      {preview.map((line, i) => {
        const cls =
          line.startsWith("+") && !line.startsWith("+++")
            ? "text-[var(--diff-add-fg)] bg-[var(--diff-add-bg)]/70"
            : line.startsWith("-") && !line.startsWith("---")
              ? "text-[var(--diff-remove-fg)] bg-[var(--diff-remove-bg)]/70"
              : line.startsWith("@@")
                ? "text-[var(--kryth-brand)]"
                : "text-[var(--text-secondary)]";
        return (
          <div key={i} className={cn("whitespace-pre px-1", cls)}>
            {line}
          </div>
        );
      })}
      {lines.length > 60 ? (
        <div className="pt-1 text-[10px] text-[var(--text-muted)]">
          … {lines.length - 60} more lines (open diff in side panel to inspect full file)
        </div>
      ) : null}
    </pre>
  );
}

export function KrythFileChangesSummary({
  changedFiles,
  onOpenFile,
}: {
  changedFiles: Record<string, FileDiffAttachment>;
  onOpenFile: (path: string) => void;
}) {
  const files = React.useMemo(() => aggregateChangedFiles(changedFiles), [changedFiles]);
  const [expanded, setExpanded] = React.useState(false);
  const [expandedFile, setExpandedFile] = React.useState<string | null>(null);

  if (files.length === 0) return null;

  const totalAdditions = files.reduce((sum, f) => sum + f.additions, 0);
  const totalDeletions = files.reduce((sum, f) => sum + f.deletions, 0);

  return (
    <div
      className="mb-4 rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)]"
      data-testid="kryth-file-changes-summary"
    >
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="flex h-9 w-full items-center gap-2 rounded-[8px] px-3 text-left text-[12px] transition-colors hover:bg-[var(--bg-hover)] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--kryth-brand)]"
      >
        <FileCode2 className="size-3.5 shrink-0 text-[var(--text-secondary)]" />
        <span className="font-medium text-[var(--text-primary)]">
          Changed {files.length} file{files.length === 1 ? "" : "s"}
        </span>
        <span className="font-mono text-[11px] tabular-nums">
          <span className="text-[var(--status-success-text)]">+{totalAdditions}</span>{" "}
          <span className="text-[var(--status-error-text)]">-{totalDeletions}</span>
        </span>
        <span className="ml-auto text-[var(--text-muted)]">
          {expanded ? <ChevronDown className="size-3.5" /> : <ChevronRight className="size-3.5" />}
        </span>
      </button>

      {expanded ? (
        <div className="divide-y divide-[var(--border-default)] border-t border-[var(--border-default)]">
          {files.map((file) => {
            const isOpen = expandedFile === file.path;
            return (
              <div key={file.path}>
                <div className="flex h-8 items-center gap-2 px-3 text-[12px] hover:bg-[var(--bg-hover)]">
                  <button
                    type="button"
                    onClick={() => setExpandedFile(isOpen ? null : file.path)}
                    className="flex min-w-0 flex-1 items-center gap-2 text-left"
                    title={file.path}
                  >
                    <ChangeIcon kind={file.kind} />
                    <span className="truncate font-mono text-[11.5px] text-[var(--text-primary)]">
                      {file.name}
                    </span>
                    <span className="shrink-0 text-[11px] text-[var(--text-muted)]">
                      {ChangeLabel(file.kind)}
                    </span>
                    <span className="ml-auto shrink-0 font-mono text-[11px] tabular-nums">
                      <span className="text-[var(--status-success-text)]">+{file.additions}</span>{" "}
                      <span className="text-[var(--status-error-text)]">-{file.deletions}</span>
                    </span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onOpenFile(file.path)}
                    className="shrink-0 rounded-[4px] px-1.5 py-0.5 text-[11px] font-medium text-[var(--kryth-brand)] hover:bg-[var(--bg-selected)]"
                  >
                    Open diff
                  </button>
                </div>
                {isOpen && file.diff ? <InlineDiffPreview diff={file.diff} /> : null}
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
