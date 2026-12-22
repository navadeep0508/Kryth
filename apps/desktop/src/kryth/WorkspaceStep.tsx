import * as React from "react";
import { WorkspaceSetup } from "./WorkspaceSetup";

export function WorkspaceStep({
  value,
  onChange,
  recent,
  error,
  onSkip,
}: {
  value: string;
  onChange: (path: string) => void;
  recent: string[];
  error?: string | null;
  onSkip: () => void;
}) {
  return (
    <div className="space-y-5">
      <header className="space-y-1.5">
        <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
          Choose a project
        </h2>
        <p className="text-[12px] leading-relaxed text-[var(--text-secondary)]">
          This is the project folder KRYTH works in. You can change it at any time.
        </p>
      </header>

      <WorkspaceSetup value={value} onChange={onChange} recent={recent} error={error} />

      <div className="flex items-center justify-between gap-3 border-t border-[var(--border-default)] pt-4">
        <button
          type="button"
          onClick={onSkip}
          className="text-left text-[12px] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
        >
          Skip for now — you can choose a workspace later in KRYTH.
        </button>
        <span className="shrink-0 text-[10px] font-medium  tracking-[0.12em] text-[var(--text-secondary)]">
          Optional
        </span>
      </div>
    </div>
  );
}
