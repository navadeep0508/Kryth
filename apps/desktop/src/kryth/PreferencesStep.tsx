import * as React from "react";
import { FolderOpen, Sparkles } from "lucide-react";
import { cn } from "@/lib/utils";
import type { StartupPreference } from "@/services/onboarding";
import { ThemeSetup } from "./ThemeSetup";

const STARTUP_OPTIONS: Array<{ id: StartupPreference; label: string; description: string }> = [
  {
    id: "restore",
    label: "Restore the previous workspace",
    description: "Reopen the last project and continue where you stopped.",
  },
  {
    id: "empty",
    label: "Start with an empty workspace",
    description: "Open KRYTH without loading a project folder.",
  },
];

export function PreferencesStep({
  theme,
  onTheme,
  startup,
  onStartup,
}: {
  theme: string;
  onTheme: (value: string) => void;
  startup: StartupPreference;
  onStartup: (value: StartupPreference) => void;
}) {
  return (
    <div className="space-y-6">
      <header className="space-y-1.5">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
            Make KRYTH yours
          </h2>
          <span className="shrink-0 text-[10px] font-medium  tracking-[0.12em] text-[var(--text-secondary)]">
            Optional
          </span>
        </div>
        <p className="text-[12px] leading-relaxed text-[var(--text-secondary)]">
          Choose how KRYTH looks and opens. You can change these later in Settings.
        </p>
      </header>

      <section className="space-y-2.5">
        <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
          <Sparkles className="size-3.5" />
          Appearance
        </div>
        <ThemeSetup value={theme} onChange={onTheme} />
      </section>

      <section className="space-y-2.5">
        <div className="flex items-center gap-1.5 text-[11px] font-medium text-[var(--text-secondary)]">
          <FolderOpen className="size-3.5" />
          On startup
        </div>
        <div role="radiogroup" aria-label="Startup behavior" className="space-y-1.5">
          {STARTUP_OPTIONS.map((option) => {
            const selected = startup === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="radio"
                aria-checked={selected}
                onClick={() => onStartup(option.id)}
                className={cn(
                  "flex w-full items-center gap-3 rounded-xl border px-3.5 py-3 text-left transition-colors",
                  selected
                    ? "border-[var(--kryth-brand-link)] bg-[var(--bg-selected)]"
                    : "border-[var(--border-default)] bg-[var(--bg-panel)] hover:bg-[var(--bg-hover)]",
                )}
              >
                <span
                  className={cn(
                    "flex size-4 shrink-0 items-center justify-center rounded-full border",
                    selected
                      ? "border-[var(--kryth-brand-link)]"
                      : "border-[var(--border-strong)]",
                  )}
                >
                  {selected ? <span className="size-2 rounded-full bg-[var(--kryth-brand-link)]" /> : null}
                </span>
                <span className="min-w-0">
                  <span className="block text-[12px] font-medium text-[var(--text-primary)]">{option.label}</span>
                  <span className="block text-[11px] text-[var(--text-secondary)]">{option.description}</span>
                </span>
              </button>
            );
          })}
        </div>
      </section>
    </div>
  );
}
