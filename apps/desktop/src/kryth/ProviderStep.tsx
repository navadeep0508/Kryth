import * as React from "react";
import type { KrythProviderInfo } from "@/services/krythClient";
import { ProviderSetup } from "./ProviderSetup";
import type { ConnectionState } from "./ConnectionStatus";

export function ProviderStep({
  providers,
  selected,
  onSelect,
  apiKey,
  onApiKey,
  baseUrl,
  onBaseUrl,
  model,
  onModel,
  status,
  error,
  detail,
  onTest,
  onSkip,
  busy,
}: {
  providers: KrythProviderInfo[];
  selected: string;
  onSelect: (id: string) => void;
  apiKey: string;
  onApiKey: (value: string) => void;
  baseUrl: string;
  onBaseUrl: (value: string) => void;
  model: string;
  onModel: (value: string) => void;
  status: ConnectionState;
  error?: string | null;
  detail?: string | null;
  onTest: () => void;
  onSkip: () => void;
  busy?: boolean;
}) {
  return (
    <div className="space-y-5">
      <header className="space-y-1.5">
        <div className="flex items-center justify-between gap-3">
          <h2 className="text-[20px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
            Connect an AI provider
          </h2>
          <span className="shrink-0 text-[10px] font-medium  tracking-[0.12em] text-[var(--text-secondary)]">
            Optional
          </span>
        </div>
        <p className="text-[12px] leading-relaxed text-[var(--text-secondary)]">
          Add a key to start using the agent. Keys are stored in Windows secure storage, never in plain text.
        </p>
      </header>

      <ProviderSetup
        providers={providers}
        selected={selected}
        onSelect={onSelect}
        apiKey={apiKey}
        onApiKey={onApiKey}
        baseUrl={baseUrl}
        onBaseUrl={onBaseUrl}
        model={model}
        onModel={onModel}
        status={status}
        error={error}
        detail={detail}
        onTest={onTest}
        busy={busy}
      />

      <div className="border-t border-[var(--border-default)] pt-4">
        <button
          type="button"
          onClick={onSkip}
          className="text-left text-[12px] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
        >
          Skip for now — you can connect a provider later in Settings → Models &amp; Keys.
        </button>
      </div>
    </div>
  );
}
