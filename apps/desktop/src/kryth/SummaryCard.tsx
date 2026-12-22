import * as React from "react";
import { CheckCircle2, Circle, FolderOpen, KeyRound, Monitor, Sparkles } from "lucide-react";

function SummaryRow({
  icon,
  label,
  value,
  configured,
  placeholder,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  configured: boolean;
  placeholder: string;
}) {
  return (
    <div className="flex items-start gap-3 py-2.5">
      <span className="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-lg bg-[var(--bg-subtle)] text-[var(--text-secondary)]">
        {icon}
      </span>
      <div className="min-w-0 flex-1">
        <div className="text-[10px] font-semibold  tracking-[0.12em] text-[var(--text-secondary)]">
          {label}
        </div>
        <div
          className={
            configured
              ? "mt-0.5 break-words font-mono text-[12px] text-[var(--text-primary)]"
              : "mt-0.5 text-[12px] text-[var(--text-secondary)]"
          }
          title={value}
        >
          {configured ? value : placeholder}
        </div>
      </div>
      {configured ? (
        <CheckCircle2 className="mt-1 size-4 shrink-0 text-[var(--status-success)]" aria-label="Configured" />
      ) : (
        <Circle className="mt-1 size-4 shrink-0 text-[var(--border-strong)]" aria-label="Not configured, optional" />
      )}
    </div>
  );
}

export function SummaryCard({
  workspace,
  provider,
  providerLabel,
  model,
  theme,
  providerConfigured,
}: {
  workspace: string | null;
  provider: string | null;
  providerLabel?: string | null;
  model: string | null;
  theme: string;
  providerConfigured: boolean;
}) {
  const themeLabel = theme === "light" ? "Light" : theme === "dark" ? "Dark" : "System";
  return (
    <div className="divide-y divide-[var(--border-default)] rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] px-4">
      <SummaryRow
        icon={<FolderOpen className="size-3.5" />}
        label="Workspace"
        value={workspace || ""}
        configured={Boolean(workspace)}
        placeholder="Not set — choose a folder later in Settings"
      />
      <SummaryRow
        icon={<KeyRound className="size-3.5" />}
        label="AI provider"
        value={providerLabel || provider || ""}
        configured={providerConfigured}
        placeholder="Not connected — add a key later in Settings → Models & Keys"
      />
      <SummaryRow
        icon={<Sparkles className="size-3.5" />}
        label="Model"
        value={model || ""}
        configured={providerConfigured && Boolean(model)}
        placeholder={providerConfigured ? "Provider default" : "Not set"}
      />
      <SummaryRow
        icon={<Monitor className="size-3.5" />}
        label="Appearance"
        value={themeLabel}
        configured
        placeholder="System"
      />
    </div>
  );
}
