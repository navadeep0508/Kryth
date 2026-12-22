import * as React from "react";
import { Clock, FolderOpen, Loader2 } from "lucide-react";
import { cn, projectPathKey } from "@/lib/utils";
import { pickProjectFolder } from "@/services/krythClient";

export function WorkspaceSetup({
  value,
  onChange,
  recent,
  error,
  disabled,
}: {
  value: string;
  onChange: (path: string) => void;
  recent: string[];
  error?: string | null;
  disabled?: boolean;
}) {
  const [browsing, setBrowsing] = React.useState(false);
  const [browseError, setBrowseError] = React.useState<string | null>(null);

  const browse = async () => {
    setBrowseError(null);
    setBrowsing(true);
    try {
      const chosen = await pickProjectFolder(value || undefined);
      // Cancel returns null; keep the current workspace untouched.
      if (chosen) onChange(chosen);
    } catch (err) {
      setBrowseError(err instanceof Error ? err.message : String(err));
    } finally {
      setBrowsing(false);
    }
  };

  const shownError = error || browseError;
  const recentItems = recent.filter((item) => item.trim().length > 0).slice(0, 5);

  return (
    <div className="space-y-3.5">
      <label className="block space-y-1.5">
        <span className="text-[11px] font-medium text-[var(--text-secondary)]">Project folder</span>
        <div className="flex items-center gap-2">
          <div className="relative min-w-0 flex-1">
            <FolderOpen className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
            <input
              value={value}
              onChange={(event) => onChange(event.target.value)}
              disabled={disabled}
              spellCheck={false}
              placeholder="Choose a folder or paste a path"
              aria-label="Project folder path"
              aria-invalid={shownError ? true : undefined}
              className={cn(
                "h-10 w-full rounded-lg border bg-[var(--bg-subtle)] pl-9 pr-3 font-mono text-[12px] text-[var(--text-primary)] outline-none transition-colors placeholder:font-sans placeholder:text-[var(--text-secondary)] focus:border-[var(--kryth-brand-link)]",
                shownError ? "border-[var(--status-error)]/60" : "border-transparent",
              )}
            />
          </div>
          <button
            type="button"
            onClick={() => void browse()}
            disabled={browsing || disabled}
            className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-3.5 text-[12px] font-medium text-[var(--text-primary)] transition-colors hover:bg-[var(--bg-hover)] disabled:opacity-50"
          >
            {browsing ? <Loader2 className="size-3.5 animate-spin" /> : <FolderOpen className="size-3.5" />}
            Browse
          </button>
        </div>
      </label>

      {shownError ? (
        <p role="alert" className="text-[11px] text-[var(--status-error-text)]">
          {shownError}
        </p>
      ) : null}

      {recentItems.length > 0 ? (
        <div className="space-y-1">
          <div className="flex items-center gap-1.5 px-0.5 text-[10px] font-semibold  tracking-[0.12em] text-[var(--text-secondary)]">
            <Clock className="size-3" />
            Recent projects
          </div>
          <div className="space-y-0.5">
            {recentItems.map((path) => {
              const selected = projectPathKey(path) === projectPathKey(value);
              return (
                <button
                  key={path}
                  type="button"
                  onClick={() => onChange(path)}
                  title={path}
                  className={cn(
                    "flex h-9 w-full items-center gap-2 rounded-lg px-2.5 text-left text-[12px] transition-colors",
                    selected
                      ? "bg-[var(--bg-selected)] text-[var(--kryth-brand-link)]"
                      : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                  )}
                >
                  <FolderOpen className="size-3.5 shrink-0" />
                  <span className="min-w-0 flex-1 truncate font-mono text-[11px]">{path}</span>
                </button>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}
