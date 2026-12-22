import * as React from "react";
import { Check, Sun } from "lucide-react";
import { cn } from "@/lib/utils";
import { setThemeMode } from "@/app/theme";

const THEMES = [
  { id: "light", label: "Light", description: "Bright surfaces", icon: Sun },
] as const;

export function ThemeSetup({ value: _value, onChange }: { value: string; onChange: (value: string) => void }) {
  return (
    <div role="radiogroup" aria-label="Appearance" className="grid grid-cols-1 gap-2">
      {THEMES.map((theme) => {
        const Icon = theme.icon;
        const selected = true;
        return (
          <button
            key={theme.id}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => {
              onChange("light");
              setThemeMode("light");
            }}
            className={cn(
              "relative flex items-center gap-2.5 rounded-xl border px-3 py-2.5 text-left transition-colors",
              selected
                ? "border-[var(--kryth-brand-link)] bg-[var(--bg-selected)]"
                : "border-[var(--border-default)] bg-[var(--bg-panel)] hover:bg-[var(--bg-hover)]",
            )}
          >
            <span
              className={cn(
                "flex size-8 shrink-0 items-center justify-center rounded-lg",
                selected
                  ? "bg-[var(--kryth-brand-link)] text-white"
                  : "bg-[var(--bg-subtle)] text-[var(--text-secondary)]",
              )}
            >
              <Icon className="size-4" />
            </span>
            <span className="min-w-0">
              <span className="block text-[12px] font-medium text-[var(--text-primary)]">{theme.label}</span>
              <span className="block truncate text-[10px] text-[var(--text-secondary)]">{theme.description}</span>
            </span>
            {selected ? (
              <Check className="absolute right-2 top-2 size-3.5 text-[var(--kryth-brand-link)]" />
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
