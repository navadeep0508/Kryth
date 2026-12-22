import * as React from "react";
import { Check, Eye, EyeOff, ExternalLink, KeyRound, Loader2 } from "lucide-react";
import { cn } from "@/lib/utils";
import { isTauriEnvironment, krythNative, type KrythProviderInfo } from "@/services/krythClient";
import {
  isProviderConnected,
  normalizeProviderModels,
  providerKey,
} from "@/services/providers.catalog";
import { ConnectionStatus, type ConnectionState } from "./ConnectionStatus";

export function ProviderSetup({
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
  busy?: boolean;
}) {
  const [showKey, setShowKey] = React.useState(false);
  const meta = React.useMemo(
    () =>
      providers.find((provider) => providerKey(provider) === selected) ??
      providers.find((provider) => provider.name === selected),
    [providers, selected],
  );
  const models = React.useMemo(() => normalizeProviderModels(meta), [meta]);
  const isLocal = Boolean(meta?.is_local);
  const connected = meta ? isProviderConnected(meta) : false;

  React.useEffect(() => {
    setShowKey(false);
  }, [selected]);

  const openKeyUrl = (url: string) => {
    if (isTauriEnvironment()) {
      void krythNative.openExternalUrl(url);
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

  const keyMissing = !isLocal && !apiKey.trim() && !connected;
  const endpointMissing = !(baseUrl.trim() || meta?.base_url);
  const canTest = Boolean(meta) && !keyMissing && !endpointMissing && !busy;

  return (
    <div className="space-y-4">
      <div className="space-y-1.5">
        <div className="text-[11px] font-medium text-[var(--text-secondary)]">Provider</div>
        {providers.length > 0 ? (
          <div
            role="listbox"
            aria-label="AI provider"
            className="grid max-h-[176px] grid-cols-1 gap-1.5 overflow-y-auto pr-1 sm:grid-cols-2"
          >
            {providers.map((provider) => {
              const key = providerKey(provider);
              const active = key === selected;
              const online = isProviderConnected(provider);
              return (
                <button
                  key={key}
                  type="button"
                  role="option"
                  aria-selected={active}
                  onClick={() => onSelect(key)}
                  className={cn(
                    "flex h-9 items-center gap-2 rounded-lg border px-2.5 text-left text-[12px] transition-colors",
                    active
                      ? "border-[var(--kryth-brand-link)] bg-[var(--bg-selected)] text-[var(--text-primary)]"
                      : "border-[var(--border-default)] bg-[var(--bg-panel)] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                  )}
                >
                  <span
                    className={cn(
                      "size-1.5 shrink-0 rounded-full",
                      online ? "bg-[var(--status-success)]" : "bg-[var(--border-strong)]",
                    )}
                  />
                  <span className="min-w-0 flex-1 truncate font-medium">{provider.name}</span>
                  {provider.is_local ? (
                    <span className="shrink-0 text-[9px] font-medium  tracking-wide text-[var(--text-secondary)]">
                      Local
                    </span>
                  ) : provider.has_free_tier ? (
                    <span className="shrink-0 text-[9px] font-medium  tracking-wide text-[var(--status-success-text)]">
                      Free
                    </span>
                  ) : null}
                  {active ? <Check className="size-3.5 shrink-0 text-[var(--kryth-brand-link)]" /> : null}
                </button>
              );
            })}
          </div>
        ) : (
          <p className="text-[12px] text-[var(--text-secondary)]">No providers are available right now.</p>
        )}
      </div>

      {meta ? (
        <div className="space-y-3 rounded-xl border border-[var(--border-default)] bg-[var(--bg-subtle)]/50 p-3.5">
          {!isLocal ? (
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="kryth-onboarding-api-key" className="text-[11px] font-medium text-[var(--text-secondary)]">
                  API key <span className="text-[var(--status-error-text)]">*</span>
                </label>
                {meta.get_api_key_url ? (
                  <button
                    type="button"
                    onClick={() => openKeyUrl(meta.get_api_key_url!)}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--kryth-brand-link)] hover:underline"
                  >
                    Get API key
                    <ExternalLink className="size-3" />
                  </button>
                ) : null}
              </div>
              <div className="relative">
                <KeyRound className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
                <input
                  id="kryth-onboarding-api-key"
                  type={showKey ? "text" : "password"}
                  value={apiKey}
                  onChange={(event) => onApiKey(event.target.value)}
                  spellCheck={false}
                  autoComplete="off"
                  placeholder={connected ? "Configured — leave blank to keep" : "Paste your API key"}
                  className="h-10 w-full rounded-lg border border-transparent bg-[var(--bg-panel)] pl-9 pr-10 text-[12px] text-[var(--text-primary)] outline-none transition-colors focus:border-[var(--kryth-brand-link)]"
                />
                <button
                  type="button"
                  onClick={() => setShowKey((value) => !value)}
                  aria-label={showKey ? "Hide API key" : "Show API key"}
                  title={showKey ? "Hide API key" : "Show API key"}
                  className="absolute right-1.5 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  {showKey ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                </button>
              </div>
            </div>
          ) : null}

          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block space-y-1.5">
              <span className="text-[11px] font-medium text-[var(--text-secondary)]">Base URL</span>
              <input
                value={baseUrl}
                onChange={(event) => onBaseUrl(event.target.value)}
                spellCheck={false}
                placeholder={meta.base_url}
                className="h-10 w-full rounded-lg border border-transparent bg-[var(--bg-panel)] px-3 font-mono text-[11px] text-[var(--text-primary)] outline-none transition-colors focus:border-[var(--kryth-brand-link)]"
              />
            </label>

            <label className="block space-y-1.5">
              <span className="text-[11px] font-medium text-[var(--text-secondary)]">Model</span>
              {models.length > 0 ? (
                <select
                  value={model}
                  onChange={(event) => onModel(event.target.value)}
                  className="h-10 w-full rounded-lg border border-transparent bg-[var(--bg-panel)] px-3 text-[12px] text-[var(--text-primary)] outline-none transition-colors focus:border-[var(--kryth-brand-link)]"
                >
                  <option value="">Provider default</option>
                  {model && !models.some((item) => item.model_id === model) ? (
                    <option value={model}>{model}</option>
                  ) : null}
                  {models.map((item) => (
                    <option key={item.model_id} value={item.model_id}>
                      {item.name || item.model_id}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  value={model}
                  onChange={(event) => onModel(event.target.value)}
                  spellCheck={false}
                  placeholder="Provider default"
                  className="h-10 w-full rounded-lg border border-transparent bg-[var(--bg-panel)] px-3 font-mono text-[11px] text-[var(--text-primary)] outline-none transition-colors focus:border-[var(--kryth-brand-link)]"
                />
              )}
            </label>
          </div>

          <div className="flex flex-wrap items-center gap-3 border-t border-[var(--border-default)] pt-3">
            <button
              type="button"
              onClick={onTest}
              disabled={!canTest}
              className={cn(
                "inline-flex items-center gap-1.5 rounded-lg bg-[var(--kryth-brand-link)] px-4 py-2 text-[12px] font-medium text-white transition-colors hover:bg-[var(--kryth-brand-hover)]",
                !canTest && "cursor-not-allowed opacity-50 hover:bg-[var(--kryth-brand-link)]",
              )}
            >
              {busy || status === "connecting" ? <Loader2 className="size-3.5 animate-spin" /> : null}
              {status === "connecting" ? "Testing…" : "Test & Save"}
            </button>
            <ConnectionStatus status={status} error={error} detail={detail} />
          </div>
          {keyMissing && status === "idle" ? (
            <p className="text-[11px] text-[var(--text-secondary)]">
              Enter an API key to test this provider.
            </p>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
