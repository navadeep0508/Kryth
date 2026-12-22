import * as React from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Clipboard,
  Download,
  Eye,
  EyeOff,
  ExternalLink,
  FolderOpen,
  KeyRound,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  Server,
  Shield,
  Wrench,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state-clean";
import { Switch } from "@/components/ui/switch";
import { cn } from "@/lib/utils";
import { isTauriEnvironment, krythClient, krythNative, pickProjectFolder, type KrythProviderInfo, type KrythProviderModel } from "@/services/krythClient";
import {
  classifyProviderError,
  isProviderConnected,
  mergeProviderList,
  normalizeProviderModels,
  providerKey,
} from "@/services/providers.catalog";
import { useKrythStore } from "@/services/krythStore";
import {
  loadStartupPreference,
  saveStartupPreference,
  type StartupPreference,
} from "@/services/onboarding";

type SettingsTab = "general" | "models" | "agent" | "advanced";

const SETTINGS_TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: "general", label: "General" },
  { id: "models", label: "Models & Keys" },
  { id: "agent", label: "Agent" },
  { id: "advanced", label: "Advanced" },
];

function providerMatches(provider: KrythProviderInfo, value: string): boolean {
  const needle = value.trim().toLowerCase();
  if (!needle) return false;
  return (
    providerKey(provider).toLowerCase() === needle ||
    String(provider.name ?? "").toLowerCase() === needle ||
    String(provider.id ?? "").toLowerCase() === needle
  );
}

function resolveSelectedProvider(providers: KrythProviderInfo[], value: string): string {
  const match = providers.find((provider) => providerMatches(provider, value));
  if (match) return providerKey(match);
  const connected = providers.find(isProviderConnected);
  const fallback =
    connected ??
    providers.find((provider) => providerKey(provider) === "nvidia") ??
    providers[0];
  return fallback ? providerKey(fallback) : "";
}

function openKeyUrl(url: string) {
  if (isTauriEnvironment()) {
    void krythNative.openExternalUrl(url);
  } else {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

function StatusPill({ provider }: { provider: KrythProviderInfo | undefined }) {
  if (!provider) return null;
  if (isProviderConnected(provider)) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-[var(--status-success)]/10 px-2 py-0.5 text-[10px] font-medium text-[var(--status-success-text)]">
        <span className="size-1.5 rounded-full bg-[var(--status-success)]" />
        {provider.key_source === "env" ? "Connected via environment" : "Connected"}
      </span>
    );
  }
  if (provider.status === "error") {
    return (
      <span
        className="inline-flex items-center gap-1 rounded-full bg-[var(--status-error)]/10 px-2 py-0.5 text-[10px] font-medium text-[var(--status-error-text)]"
        title={provider.connection?.error || "The last connection check failed."}
      >
        <span className="size-1.5 rounded-full bg-[var(--status-error)]" />
        Connection failed
      </span>
    );
  }
  if (provider.status === "untested" || provider.hasKey || provider.configured) {
    return (
      <span
        className="inline-flex items-center gap-1 rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 text-[10px] font-medium text-[var(--text-secondary)]"
        title="Credentials saved — run Test Connection to verify them."
      >
        <span className="size-1.5 rounded-full bg-[var(--border-strong)]" />
        Untested
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 text-[10px] font-medium text-[var(--text-secondary)]">
      <span className="size-1.5 rounded-full bg-[var(--border-strong)]" />
      {provider.is_local ? "Local" : "Not connected"}
    </span>
  );
}

export function KrythSettingsView() {
  const {
    providers,
    provider: activeProvider,
    model: activeModel,
    cwd,
    connected,
    executionMode,
    thinkingEnabled,
    devMode,
    setDevMode,
    refreshCollections,
    restartBridge,
  } = useKrythStore();

  const providerList = React.useMemo(() => mergeProviderList(providers), [providers]);

  const [settingsTab, setSettingsTab] = React.useState<SettingsTab>("models");
  const [selectedProvider, setSelectedProvider] = React.useState<string>(() =>
    resolveSelectedProvider(mergeProviderList(useKrythStore.getState().providers), useKrythStore.getState().provider),
  );

  // Models & Keys state
  const [providerSearch, setProviderSearch] = React.useState("");
  const [modelSearch, setModelSearch] = React.useState("");
  const [apiKey, setApiKey] = React.useState("");
  const [baseUrl, setBaseUrl] = React.useState("");
  const [showApiKey, setShowApiKey] = React.useState(false);
  const [refreshedModels, setRefreshedModels] = React.useState<KrythProviderModel[] | null>(null);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [statusMessage, setStatusMessage] = React.useState<string | null>(null);

  // Custom provider / model state
  const [showCustomProvider, setShowCustomProvider] = React.useState(false);
  const [customProviderName, setCustomProviderName] = React.useState("");
  const [customProviderProtocol, setCustomProviderProtocol] = React.useState<"openai-compat" | "anthropic">("openai-compat");
  const [customProviderUrl, setCustomProviderUrl] = React.useState("");
  const [customProviderKey, setCustomProviderKey] = React.useState("");
  const [showCustomModel, setShowCustomModel] = React.useState(false);
  const [customModelId, setCustomModelId] = React.useState("");
  const [customModelName, setCustomModelName] = React.useState("");

  // Hydrated saved provider config (from kryth-bridge) and edit guards so
  // tab switches / refreshes never wipe the selected provider or edits.
  const [hydratedConfig, setHydratedConfig] = React.useState<{
    provider: string;
    base_url: string;
    masked_api_key: string;
    active_model: string;
  } | null>(null);
  const userPickedProviderRef = React.useRef(false);
  const baseUrlTouchedRef = React.useRef(false);

  // Other tabs
  const [startupPref, setStartupPrefState] = React.useState<StartupPreference>(() => loadStartupPreference());
  const [diagnosticOutput, setDiagnosticOutput] = React.useState("");

  const hydrateProviderConfig = React.useCallback(async () => {
    try {
      const [providersRes, configRes] = await Promise.all([
        krythClient.providerList(),
        krythClient.getConfig(),
      ]);
      const cfg = configRes.ok ? configRes.data : null;
      const rawProvider = String(cfg?.active_provider ?? cfg?.provider ?? "").trim().toLowerCase();
      const cfgProvider = rawProvider && rawProvider !== "none" ? rawProvider : "";
      const cfgModel = String(cfg?.active_model ?? cfg?.model ?? "").trim();
      const cfgBase = String(cfg?.base_url ?? cfg?.api_base ?? "").trim();
      const cfgMasked = String(cfg?.masked_api_key ?? "").trim();

      const rpcProviders: KrythProviderInfo[] =
        providersRes.ok && Array.isArray(providersRes.data?.providers)
          ? providersRes.data.providers
          : [];
      let merged = mergeProviderList(useKrythStore.getState().providers);
      if (rpcProviders.length > 0) {
        merged = mergeProviderList(
          rpcProviders.map((provider) => {
            const key = String(provider.id ?? provider.name ?? "").trim().toLowerCase();
            return {
              ...provider,
              active: provider.active ?? (Boolean(cfgProvider) && key === cfgProvider),
            };
          }),
        );
        useKrythStore.setState({ providers: merged });
      }

      setSelectedProvider((current) => {
        if (userPickedProviderRef.current && merged.some((provider) => providerKey(provider) === current)) {
          return current;
        }
        const match = cfgProvider
          ? merged.find(
              (provider) =>
                providerKey(provider).toLowerCase() === cfgProvider ||
                String(provider.id ?? "").toLowerCase() === cfgProvider,
            )
          : undefined;
        if (match) return providerKey(match);
        if (current && merged.some((provider) => providerKey(provider) === current)) return current;
        return resolveSelectedProvider(merged, cfgProvider);
      });

      if (cfgProvider) useKrythStore.setState({ provider: cfgProvider });
      if (cfgModel) useKrythStore.setState({ model: cfgModel });
      setHydratedConfig({
        provider: cfgProvider,
        base_url: cfgBase,
        masked_api_key: cfgMasked,
        active_model: cfgModel,
      });
    } catch {
      // Keep the currently displayed configuration when the bridge is offline.
    }
  }, []);

  // Fetch saved config on app/Settings load and whenever Models & Keys opens.
  React.useEffect(() => {
    if (settingsTab !== "models") return;
    void hydrateProviderConfig();
  }, [settingsTab, hydrateProviderConfig]);

  // Keep the rail selection valid when providers load or change.
  React.useEffect(() => {
    if (providerList.length === 0) return;
    setSelectedProvider((current) => {
      if (current && providerList.some((provider) => providerKey(provider) === current)) {
        return current;
      }
      return resolveSelectedProvider(providerList, activeProvider);
    });
  }, [providerList, activeProvider]);

  const currentProvider = React.useMemo(
    () =>
      providerList.find((provider) => providerKey(provider) === selectedProvider) ??
      providerList.find((provider) => providerMatches(provider, selectedProvider)),
    [providerList, selectedProvider],
  );
  const currentProviderId = currentProvider ? providerKey(currentProvider) : selectedProvider;
  const isLocal = Boolean(currentProvider?.is_local);
  const connectedNow = currentProvider ? isProviderConnected(currentProvider) : false;
  const normalizedModels = React.useMemo(
    () => (refreshedModels ? refreshedModels : normalizeProviderModels(currentProvider)),
    [refreshedModels, currentProvider],
  );

  // Selecting a different provider resets only the per-provider form state.
  const lastProviderRef = React.useRef<string>("");
  React.useEffect(() => {
    if (!currentProvider) return;
    const providerChanged = lastProviderRef.current !== currentProviderId;
    if (providerChanged) {
      lastProviderRef.current = currentProviderId;
      baseUrlTouchedRef.current = false;
      setRefreshedModels(null);
      setApiKey("");
      setShowApiKey(false);
      setModelSearch("");
      setShowCustomModel(false);
      setError(null);
      setStatusMessage(null);
    }
    if (!baseUrlTouchedRef.current) {
      const hydratedBase =
        hydratedConfig && hydratedConfig.provider === currentProviderId ? hydratedConfig.base_url : "";
      setBaseUrl(hydratedBase || currentProvider.base_url || "");
    }
  }, [currentProvider, currentProviderId, hydratedConfig]);

  const activeKey = React.useMemo(() => {
    const marked = providerList.find((provider) => provider.active);
    return marked ? providerKey(marked) : resolveSelectedProvider(providerList, activeProvider);
  }, [providerList, activeProvider]);
  const isActiveProvider = Boolean(currentProvider && currentProviderId === activeKey);
  const maskedKey =
    (hydratedConfig && hydratedConfig.provider === currentProviderId ? hydratedConfig.masked_api_key : "") ||
    currentProvider?.masked_api_key ||
    "";

  const filteredProviders = React.useMemo(() => {
    const query = providerSearch.trim().toLowerCase();
    if (!query) return providerList;
    return providerList.filter(
      (provider) =>
        provider.name.toLowerCase().includes(query) ||
        providerKey(provider).toLowerCase().includes(query),
    );
  }, [providerList, providerSearch]);

  const providerGroups = React.useMemo(
    () => [
      {
        label: "Connected",
        items: filteredProviders.filter(isProviderConnected),
      },
      {
        label: "Free / Local",
        items: filteredProviders.filter(
          (provider) => !isProviderConnected(provider) && (provider.has_free_tier || provider.is_local),
        ),
      },
      {
        label: "Available Providers",
        items: filteredProviders.filter(
          (provider) => !isProviderConnected(provider) && !provider.has_free_tier && !provider.is_local,
        ),
      },
    ],
    [filteredProviders],
  );

  const filteredModels = React.useMemo(() => {
    const query = modelSearch.trim().toLowerCase();
    if (!query) return normalizedModels;
    return normalizedModels.filter(
      (model) =>
        model.name.toLowerCase().includes(query) || model.model_id.toLowerCase().includes(query),
    );
  }, [normalizedModels, modelSearch]);

  const enabledModelCount = normalizedModels.filter((model) => model.enabled).length;

  const saveProviderConfig = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!currentProvider) return;
    const key = apiKey.trim();
    const endpoint = baseUrl.trim() || currentProvider.base_url || "";
    if (!isLocal && !key && !connectedNow) {
      setError("Authentication failed — enter an API key first.");
      return;
    }
    if (!endpoint) {
      setError("Invalid configuration — a base URL is required.");
      return;
    }
    setBusy("save_provider");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.providerSaveKey(currentProviderId, key, {
        baseUrl: endpoint,
        protocol: currentProvider.protocol,
        ...(activeModel && normalizedModels.some((model) => model.model_id === activeModel)
          ? { model: activeModel }
          : {}),
      });
      const data = res.data;
      if (!res.ok || data?.ok === false) {
        throw new Error(classifyProviderError(data?.error || res.message, data?.statusCode ?? null));
      }
      setApiKey("");
      setStatusMessage(
        `Connected · ${data?.modelsCount ?? 0} models loaded${typeof data?.latencyMs === "number" ? ` · ${data.latencyMs}ms` : ""}`,
      );
      if (Array.isArray(data?.models)) {
        setRefreshedModels(normalizeProviderModels({ providerModels: data.models }));
      }
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const testProviderConnection = async () => {
    if (!currentProvider) return;
    setBusy("test_conn");
    setError(null);
    setStatusMessage(null);
    try {
      const modelId =
        activeModel && normalizedModels.some((model) => model.model_id === activeModel)
          ? activeModel
          : undefined;
      const res = await krythClient.providerTestConnection(currentProviderId, modelId, {
        baseUrl: baseUrl.trim() || currentProvider.base_url || "",
        protocol: currentProvider.protocol,
      });
      if (!res.ok || res.data?.ok === false) {
        const detail = res.data?.error || res.message;
        throw new Error(classifyProviderError(detail, res.data?.statusCode ?? null));
      }
      setStatusMessage(`Connected · ${res.data?.latencyMs ?? 0}ms`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const loadModels = async () => {
    if (!currentProvider) return;
    setBusy("fetch_models");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.providerRefreshModels(currentProviderId, {
        baseUrl: baseUrl.trim() || currentProvider.base_url,
        protocol: currentProvider.protocol,
      });
      if (!res.ok) throw new Error(res.message || `Could not fetch models for "${currentProvider.name}".`);
      const list = normalizeProviderModels({ providerModels: res.data?.models ?? [] });
      setRefreshedModels(list);
      setStatusMessage(`Fetched ${list.length} model${list.length === 1 ? "" : "s"} from "${currentProvider.name}".`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const applyModel = async (modelName: string) => {
    const clean = modelName.trim();
    if (!clean) return;
    setBusy(`model:${clean}`);
    setError(null);
    setStatusMessage(null);
    try {
      // Persist provider + model together so the next chat turn routes here
      // even after a restart.
      const res = await krythClient.providerSetActive(currentProviderId, clean);
      if (!res.ok) throw new Error(res.message || `Could not switch model to "${clean}".`);
      useKrythStore.setState({ provider: currentProviderId, model: clean });
      setStatusMessage(`Active model set to "${clean}".`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const toggleModel = async (modelId: string, enabled: boolean) => {
    setError(null);
    try {
      const res = await krythClient.providerSetModelEnabled(currentProviderId, modelId, enabled);
      if (!res.ok) throw new Error(res.message || `Could not update model "${modelId}".`);
      setRefreshedModels((prev) =>
        (prev ?? normalizedModels).map((model) =>
          model.model_id === modelId ? { ...model, enabled } : model,
        ),
      );
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const addCustomModel = async () => {
    const id = customModelId.trim();
    if (!id) return;
    setBusy("add_model");
    setError(null);
    try {
      const res = await krythClient.providerAddCustomModel(
        currentProviderId,
        id,
        customModelName.trim() || id,
      );
      if (!res.ok) throw new Error(res.message || `Could not add model "${id}".`);
      if (Array.isArray(res.data?.models)) {
        setRefreshedModels(normalizeProviderModels({ providerModels: res.data.models }));
      }
      setShowCustomModel(false);
      setCustomModelId("");
      setCustomModelName("");
      setStatusMessage(`Added custom model "${id}".`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const addCustomProvider = async () => {
    const name = customProviderName.trim();
    const url = customProviderUrl.trim();
    if (!name || !url) return;
    const slug =
      name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") ||
      `custom-${Date.now()}`;
    setBusy("custom_provider");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.providerSaveKey(slug, customProviderKey.trim(), {
        name,
        protocol: customProviderProtocol,
        baseUrl: url,
        isCustom: true,
      });
      const data = res.data;
      if (!res.ok || data?.ok === false) {
        throw new Error(classifyProviderError(data?.error || res.message, data?.statusCode ?? null));
      }
      userPickedProviderRef.current = true;
      setSelectedProvider(slug);
      setShowCustomProvider(false);
      setCustomProviderName("");
      setCustomProviderUrl("");
      setCustomProviderKey("");
      setStatusMessage(`Custom provider "${name}" added.`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const loadDiagnostics = async (kind: "doctor" | "stats" | "tools") => {
    setBusy(kind);
    setError(null);
    try {
      const res =
        kind === "doctor"
          ? await krythClient.getDoctor()
          : kind === "stats"
            ? await krythClient.getStats()
            : await krythClient.listTools();
      if (!res.ok) throw new Error(res.message || `Diagnostics (${kind}) failed.`);
      setDiagnosticOutput(JSON.stringify(res.data ?? res, null, 2));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const restartSidecar = async () => {
    setBusy("restart");
    setError(null);
    setStatusMessage(null);
    try {
      await restartBridge();
      setStatusMessage("Python sidecar restarted and reconnected.");
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const canSaveProvider = Boolean(currentProvider) && (isLocal || connectedNow || apiKey.trim().length > 0);

  return (
    <div className="flex h-full overflow-hidden bg-[var(--bg-main)]" data-testid="kryth-settings-view">
      <section
        className="min-w-0 flex-1 overflow-y-auto bg-[var(--bg-main)]"
        data-testid="kryth-settings-content"
      >
        <div className="mx-auto w-full max-w-5xl space-y-5 px-5 py-5 sm:px-7">
          <header className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h1 className="text-[18px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
                KRYTH Settings
              </h1>
              <p className="mt-0.5 text-[12px] text-[var(--text-secondary)]">
                Model providers and keys, agent behavior, and runtime diagnostics.
              </p>
            </div>
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[10px] font-medium",
                connected
                  ? "bg-[var(--status-success)]/10 text-[var(--status-success-text)]"
                  : "bg-[var(--bg-subtle)] text-[var(--text-secondary)]",
              )}
            >
              <span
                className={cn(
                  "size-1.5 rounded-full",
                  connected ? "bg-[var(--status-success)]" : "bg-[var(--border-strong)]",
                )}
              />
              {connected ? "Bridge connected" : "Bridge offline"}
            </span>
          </header>

          <div role="tablist" aria-label="Settings sections" className="flex flex-wrap items-center gap-1 border-b border-[var(--border-default)] pb-2">
            {SETTINGS_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={settingsTab === tab.id}
                onClick={() => setSettingsTab(tab.id)}
                className={cn(
                  "t-press rounded-lg px-3 py-1.5 text-[12px] font-medium transition-colors",
                  settingsTab === tab.id
                    ? "bg-[var(--bg-selected)] text-[var(--kryth-brand-link)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                )}
              >
                {tab.label}
              </button>
            ))}
          </div>

          {error ? (
            <div
              role="alert"
              className="flex items-start gap-2 rounded-lg border border-[var(--status-error)]/25 bg-[var(--status-error)]/[0.06] px-3.5 py-2.5 text-[12px] text-[var(--status-error-text)]"
            >
              <AlertCircle className="mt-0.5 size-3.5 shrink-0" />
              <span className="break-words">{error}</span>
            </div>
          ) : null}
          {statusMessage ? (
            <div
              role="status"
              className="flex items-start gap-2 rounded-lg border border-[var(--status-success)]/25 bg-[var(--status-success)]/[0.06] px-3.5 py-2.5 text-[12px] text-[var(--status-success-text)]"
            >
              <CheckCircle2 className="mt-0.5 size-3.5 shrink-0" />
              <span className="break-words">{statusMessage}</span>
            </div>
          ) : null}

          {settingsTab === "general" ? (
            <section className="space-y-4 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5">
              <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
                <FolderOpen className="size-4 text-[var(--kryth-brand-link)]" />
                Workspace &amp; Startup
              </div>
              <div className="space-y-1.5">
                <div className="text-[11px] font-medium text-[var(--text-secondary)]">Current workspace</div>
                <div className="flex items-center gap-2">
                  <div className="min-w-0 flex-1 truncate rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 font-mono text-[11px] text-[var(--text-primary)]" title={cwd || "No workspace selected"}>
                    {(cwd || "No workspace selected").replace(/^\\\\\?\\/, "")}
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      void pickProjectFolder(cwd || undefined)
                        .then(async (chosen) => {
                          if (chosen) {
                            await useKrythStore.getState().setWorkspaceCwd(chosen);
                            setStatusMessage("Workspace updated");
                          }
                        })
                        .catch((err) => setError(err instanceof Error ? err.message : String(err)));
                    }}
                  >
                    Change
                  </Button>
                </div>
              </div>
              <div className="space-y-1">
                <div className="text-[11px] font-medium text-[var(--text-secondary)]">On startup</div>
                <select
                  value={startupPref}
                  onChange={(event) => {
                    const value: StartupPreference = event.target.value === "empty" ? "empty" : "restore";
                    setStartupPrefState(value);
                    saveStartupPreference(value);
                  }}
                  className="w-full max-w-sm rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 text-[12px] text-[var(--text-primary)]"
                >
                  <option value="restore">Restore the previous workspace</option>
                  <option value="empty">Start with an empty workspace</option>
                </select>
              </div>
            </section>
          ) : null}

          {settingsTab === "models" ? (
            <div
              className="grid grid-cols-1 gap-4 lg:grid-cols-[236px_minmax(0,1fr)]"
              data-testid="provider-model-settings"
            >
              <aside className="flex min-h-0 flex-col rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-2">
                <div className="relative mb-2">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
                  <input
                    value={providerSearch}
                    onChange={(event) => setProviderSearch(event.target.value)}
                    placeholder="Search providers"
                    aria-label="Search providers"
                    className="h-9 w-full rounded-lg bg-[var(--bg-subtle)] pl-8 pr-3 text-[12px] text-[var(--text-primary)] outline-none"
                  />
                </div>
                <div className="max-h-[280px] flex-1 overflow-y-auto lg:max-h-[520px]">
                  {providerGroups.map((group) =>
                    group.items.length === 0 ? null : (
                      <div key={group.label} className="mb-3 last:mb-0">
                        <div className="mb-1 px-2 text-[10px] font-semibold  tracking-[0.1em] text-[var(--text-secondary)]">
                          {group.label}
                        </div>
                        <div className="space-y-0.5">
                          {group.items.map((provider) => {
                            const key = providerKey(provider);
                            const active = key === currentProviderId;
                            return (
                              <button
                                key={key}
                                type="button"
                                onClick={() => {
                                  userPickedProviderRef.current = true;
                                  setSelectedProvider(key);
                                  setError(null);
                                  setStatusMessage(null);
                                }}
                                className={cn(
                                  "flex h-9 w-full items-center gap-2 rounded-lg px-2 text-left text-[12px] transition-colors",
                                  active
                                    ? "bg-[var(--bg-selected)] font-medium text-[var(--kryth-brand-link)]"
                                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                                )}
                              >
                                <span
                                  className={cn(
                                    "size-1.5 shrink-0 rounded-full",
                                    isProviderConnected(provider)
                                      ? "bg-[var(--status-success)]"
                                      : "bg-[var(--border-strong)]",
                                  )}
                                />
                                <span className="min-w-0 flex-1 truncate">{provider.name}</span>
                                {provider.active ? (
                                  <span className="shrink-0 rounded-full bg-[var(--kryth-brand-link)]/10 px-1.5 py-0.5 text-[9px] font-medium text-[var(--kryth-brand-link)]">
                                    Active
                                  </span>
                                ) : provider.configured ?? isProviderConnected(provider) ? (
                                  <span className="shrink-0 rounded-full bg-[var(--status-success)]/10 px-1.5 py-0.5 text-[9px] font-medium text-[var(--status-success-text)]">
                                    Configured
                                  </span>
                                ) : provider.is_local ? (
                                  <span className="shrink-0 text-[9px] font-medium  tracking-wide text-[var(--text-secondary)]">
                                    Local
                                  </span>
                                ) : null}
                                {provider.enabled_model_count ? (
                                  <span className="shrink-0 text-[10px] tabular-nums text-[var(--text-secondary)]">
                                    {provider.enabled_model_count}
                                  </span>
                                ) : null}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ),
                  )}
                  {filteredProviders.length === 0 ? (
                    <EmptyState
                      bare
                      icon={<Search className="size-4" strokeWidth={1.6} />}
                      title={providerSearch.trim() ? "No providers match your search." : connected ? "No providers available." : "Bridge is offline."}
                      text={
                        providerSearch.trim()
                          ? "Try another provider name or clear the search."
                          : connected
                            ? "Add a custom provider below to connect a local or compatible endpoint."
                            : "Check the connection in Advanced, then refresh providers."
                      }
                    />
                  ) : null}
                </div>
                <button
                  type="button"
                  onClick={() => setShowCustomProvider((value) => !value)}
                  className="mt-2 flex h-9 w-full shrink-0 items-center gap-2 rounded-lg border border-dashed border-[var(--border-default)] px-2 text-left text-[12px] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                >
                  <Plus className="size-3.5" />
                  Custom provider
                </button>
              </aside>

              <div className="min-w-0 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)]">
                {showCustomProvider ? (
                  <div className="space-y-3 border-b border-[var(--border-default)] p-4">
                    <div className="text-[13px] font-semibold text-[var(--text-primary)]">Custom provider</div>
                    <div className="grid gap-2 md:grid-cols-2">
                      <input
                        value={customProviderName}
                        onChange={(event) => setCustomProviderName(event.target.value)}
                        placeholder="Provider name"
                        aria-label="Custom provider name"
                        className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 text-[12px] text-[var(--text-primary)] outline-none focus:ring-1 focus:ring-[var(--kryth-brand-link)]"
                      />
                      <select
                        value={customProviderProtocol}
                        onChange={(event) =>
                          setCustomProviderProtocol(event.target.value as "openai-compat" | "anthropic")
                        }
                        aria-label="Custom provider protocol"
                        className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 text-[12px] text-[var(--text-primary)] outline-none"
                      >
                        <option value="openai-compat">openai-compat</option>
                        <option value="anthropic">anthropic</option>
                      </select>
                      <input
                        value={customProviderUrl}
                        onChange={(event) => setCustomProviderUrl(event.target.value)}
                        placeholder="https://api.example.com/v1"
                        aria-label="Custom provider base URL"
                        className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 font-mono text-[11px] text-[var(--text-primary)] outline-none md:col-span-2"
                      />
                      <input
                        type="password"
                        value={customProviderKey}
                        onChange={(event) => setCustomProviderKey(event.target.value)}
                        placeholder="API key (optional for local endpoints)"
                        aria-label="Custom provider API key"
                        autoComplete="off"
                        className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 text-[12px] text-[var(--text-primary)] outline-none md:col-span-2"
                      />
                    </div>
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        disabled={!customProviderName.trim() || !customProviderUrl.trim() || busy === "custom_provider"}
                        onClick={() => void addCustomProvider()}
                      >
                        {busy === "custom_provider" ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : null}
                        Add provider
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => setShowCustomProvider(false)}>
                        Cancel
                      </Button>
                    </div>
                  </div>
                ) : null}

                {currentProvider ? (
                  <>
                    <div className="flex flex-wrap items-start justify-between gap-3 p-5">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="truncate text-[17px] font-semibold tracking-[-0.01em] text-[var(--text-primary)]">
                            {currentProvider.name}
                          </h2>
                          <span className="rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]">
                            {currentProvider.protocol || currentProvider.type || "openai-compat"}
                          </span>
                          {currentProvider.has_free_tier ? (
                            <span className="rounded-full bg-[var(--status-success)]/10 px-2 py-0.5 text-[10px] font-medium text-[var(--status-success-text)]">
                              Free tier
                            </span>
                          ) : null}
                          {isActiveProvider ? (
                            <span className="rounded-full bg-[var(--bg-selected)] px-2 py-0.5 text-[10px] font-medium text-[var(--kryth-brand-link)]">
                              Active provider
                            </span>
                          ) : null}
                          {connectedNow ? (
                            <span className="rounded-full bg-[var(--status-success)]/10 px-2 py-0.5 text-[10px] font-medium text-[var(--status-success-text)]">
                              Configured
                            </span>
                          ) : null}
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center gap-2">
                          <StatusPill provider={currentProvider} />
                          {currentProvider.key_source_label ? (
                            <span className="text-[11px] text-[var(--text-secondary)]">
                              {currentProvider.key_source_label}
                            </span>
                          ) : null}
                          {maskedKey ? (
                            <span
                              data-testid="provider-masked-key"
                              title="Saved API key (masked)"
                              className="rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]"
                            >
                              {maskedKey}
                            </span>
                          ) : null}
                        </div>
                      </div>
                      <label className="flex items-center gap-2 text-[11px] text-[var(--text-secondary)]">
                        Enabled
                        <Switch
                          checked={currentProvider.enabled !== false}
                          onCheckedChange={(enabled) => {
                            setError(null);
                            void krythClient
                              .providerToggleProvider(currentProviderId, enabled)
                              .then((res) => {
                                if (!res.ok) setError(res.message || `Could not update "${currentProvider.name}".`);
                                return refreshCollections();
                              })
                              .catch((err) =>
                                setError(err instanceof Error ? err.message : String(err)),
                              );
                          }}
                          aria-label={`Enable ${currentProvider.name}`}
                        />
                      </label>
                    </div>

                    <form onSubmit={saveProviderConfig} className="space-y-4 border-t border-[var(--border-default)] p-5">
                      <div className="flex items-center gap-2 text-[12px] font-semibold text-[var(--text-primary)]">
                        <KeyRound className="size-3.5 text-[var(--kryth-brand-link)]" />
                        Connection &amp; key
                      </div>

                      {!isLocal ? (
                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <label htmlFor="kryth-settings-api-key" className="text-[11px] font-medium text-[var(--text-secondary)]">
                              API key
                              {maskedKey ? (
                                <span className="ml-2 rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] font-normal text-[var(--text-secondary)]">
                                  {maskedKey}
                                </span>
                              ) : null}
                            </label>
                            {currentProvider.get_api_key_url ? (
                              <button
                                type="button"
                                onClick={() => openKeyUrl(currentProvider.get_api_key_url!)}
                                className="inline-flex items-center gap-1 text-[11px] font-medium text-[var(--kryth-brand-link)] hover:underline"
                              >
                                Get API key
                                <ExternalLink className="size-3" />
                              </button>
                            ) : null}
                          </div>
                          <div className="flex flex-wrap items-center gap-2">
                            <div className="relative min-w-[200px] flex-1">
                              <input
                                id="kryth-settings-api-key"
                                type={showApiKey ? "text" : "password"}
                                value={apiKey}
                                onChange={(event) => setApiKey(event.target.value)}
                                placeholder={
                                  connectedNow
                                    ? maskedKey
                                      ? `Configured (${maskedKey}) — leave blank to keep`
                                      : "Configured — leave blank to keep"
                                    : "Enter API key"
                                }
                                autoComplete="off"
                                spellCheck={false}
                                className="h-9 w-full rounded-lg bg-[var(--bg-subtle)] px-3 pr-10 text-[12px] text-[var(--text-primary)] outline-none focus:ring-1 focus:ring-[var(--kryth-brand-link)]"
                              />
                              <button
                                type="button"
                                onClick={() => setShowApiKey((value) => !value)}
                                className="absolute right-1.5 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                                aria-label={showApiKey ? "Hide API key" : "Show API key"}
                                title={showApiKey ? "Hide API key" : "Show API key"}
                              >
                                {showApiKey ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                              </button>
                            </div>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={async () => {
                                try {
                                  const value = await navigator.clipboard.readText();
                                  setApiKey(value.trim());
                                } catch {
                                  setError("Clipboard access was not available.");
                                }
                              }}
                            >
                              <Clipboard className="mr-1.5 size-3.5" />
                              Paste
                            </Button>
                          </div>
                        </div>
                      ) : null}

                      <div className="space-y-1.5">
                        <label htmlFor="kryth-settings-base-url" className="text-[11px] font-medium text-[var(--text-secondary)]">
                          Base URL
                        </label>
                        <div className="flex flex-wrap items-center gap-2">
                          <input
                            id="kryth-settings-base-url"
                            value={baseUrl}
                            onChange={(event) => {
                              baseUrlTouchedRef.current = true;
                              setBaseUrl(event.target.value);
                            }}
                            spellCheck={false}
                            placeholder={currentProvider.base_url || "https://api.example.com/v1"}
                            className="h-9 min-w-[200px] flex-1 rounded-lg bg-[var(--bg-subtle)] px-3 font-mono text-[11px] text-[var(--text-primary)] outline-none focus:ring-1 focus:ring-[var(--kryth-brand-link)]"
                          />
                          {isLocal && currentProvider.get_api_key_url ? (
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => openKeyUrl(currentProvider.get_api_key_url!)}
                            >
                              <Download className="mr-1.5 size-3.5" />
                              Download
                            </Button>
                          ) : null}
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <Button type="submit" size="sm" disabled={busy === "save_provider" || !canSaveProvider}>
                          {busy === "save_provider" ? (
                            <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                          ) : null}
                          Test &amp; Save
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busy === "test_conn" || !currentProvider}
                          onClick={() => void testProviderConnection()}
                        >
                          {busy === "test_conn" ? (
                            <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                          ) : (
                            <Activity className="mr-1.5 size-3.5" />
                          )}
                          Test Connection
                        </Button>
                        {!canSaveProvider ? (
                          <span className="text-[11px] text-[var(--text-secondary)]">
                            Enter an API key to save this provider.
                          </span>
                        ) : null}
                      </div>
                    </form>

                    <div className="space-y-3 border-t border-[var(--border-default)] p-5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 text-[12px] font-semibold text-[var(--text-primary)]">
                          <Server className="size-3.5 text-[var(--kryth-brand-link)]" />
                          Models
                          <span className="rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 text-[10px] font-medium text-[var(--text-secondary)]">
                            {enabledModelCount} enabled
                          </span>
                        </div>
                        <label className="flex items-center gap-2 text-[11px] text-[var(--text-secondary)]">
                          Auto-enable new models
                          <Switch
                            checked={currentProvider.auto_enable_new !== false}
                            onCheckedChange={(enabled) => {
                              setError(null);
                              void krythClient
                                .providerSetAutoEnable(currentProviderId, enabled)
                                .then((res) => {
                                  if (!res.ok) setError(res.message || "Could not update auto-enable.");
                                  return refreshCollections();
                                })
                                .catch((err) =>
                                  setError(err instanceof Error ? err.message : String(err)),
                                );
                            }}
                          />
                        </label>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <div className="relative min-w-[180px] flex-1">
                          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
                          <input
                            value={modelSearch}
                            onChange={(event) => setModelSearch(event.target.value)}
                            placeholder="Search models"
                            aria-label="Search models"
                            className="h-9 w-full rounded-lg bg-[var(--bg-subtle)] pl-8 pr-3 text-[12px] text-[var(--text-primary)] outline-none"
                          />
                        </div>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={busy === "fetch_models"}
                          onClick={() => void loadModels()}
                        >
                          {busy === "fetch_models" ? (
                            <Loader2 className="mr-1.5 size-3.5 animate-spin" />
                          ) : (
                            <RefreshCw className="mr-1.5 size-3.5" />
                          )}
                          Refresh Models
                        </Button>
                      </div>

                      <div className="max-h-[340px] divide-y divide-[var(--border-default)] overflow-y-auto border-t border-[var(--border-default)]">
                        {busy === "fetch_models" ? (
                          <div className="flex items-center gap-2 px-3 py-4 text-[12px] text-[var(--text-secondary)]" role="status">
                            <Loader2 className="size-3.5 animate-spin" />
                            Refreshing models...
                          </div>
                        ) : null}
                        {filteredModels.length === 0 && busy !== "fetch_models" ? (
                          <EmptyState
                            bare
                            icon={<Server className="size-5" strokeWidth={1.6} />}
                            title={normalizedModels.length === 0 ? "No discovered models yet." : "No models match your search."}
                            text={
                              normalizedModels.length === 0
                                ? "Add a valid API key or refresh models for this provider."
                                : "Try a shorter model name."
                            }
                          />
                        ) : (
                          filteredModels.map((model, index) => {
                            const isActive = model.model_id === activeModel;
                            const applying = busy === `model:${model.model_id}`;
                            return (
                              <div
                                key={model.model_id}
                                className={cn(
                                  "flex min-h-12 items-center gap-3 px-3 py-2",
                                  isActive && "bg-[var(--bg-selected)]/60",
                                )}
                              >
                                <button
                                  type="button"
                                  onClick={() => void applyModel(model.model_id)}
                                  disabled={applying}
                                  className="min-w-0 flex-1 text-left"
                                  title={`Use ${model.model_id}`}
                                >
                                  <div className="flex items-center gap-2">
                                    <span className="truncate font-mono text-[12px] text-[var(--text-primary)]">
                                      {model.name || model.model_id}
                                    </span>
                                    {isActive ? (
                                      <span className="shrink-0 rounded-full bg-[var(--kryth-brand-link)] px-1.5 py-0.5 text-[10px] font-medium text-white">
                                        Active
                                      </span>
                                    ) : null}
                                    {applying ? <Loader2 className="size-3 animate-spin text-[var(--text-secondary)]" /> : null}
                                  </div>
                                  <div className="truncate font-mono text-[10px] text-[var(--text-secondary)]">
                                    {model.model_id}
                                  </div>
                                </button>
                                {model.context_limit ? (
                                  <span className="shrink-0 rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] tabular-nums text-[var(--text-secondary)]">
                                    {model.context_limit >= 1000000
                                      ? `${Math.round(model.context_limit / 1000000)}M`
                                      : `${Math.round(model.context_limit / 1000)}K`}
                                  </span>
                                ) : null}
                                {model.modalities?.includes("image") ? (
                                  <span title="Vision" className="shrink-0 text-[10px] text-[var(--text-secondary)]">
                                    Vision
                                  </span>
                                ) : null}
                                {model.supports_tools ? (
                                  <span title="Tools" className="shrink-0 text-[10px] text-[var(--text-secondary)]">
                                    Tools
                                  </span>
                                ) : null}
                                {model.is_free ? (
                                  <span className="shrink-0 text-[10px] font-medium text-[var(--status-success-text)]">
                                    Free
                                  </span>
                                ) : null}
                                <Switch
                                  checked={model.enabled}
                                  onCheckedChange={(enabled) => void toggleModel(model.model_id, enabled)}
                                  aria-label={`Enable ${model.name || model.model_id}`}
                                />
                              </div>
                            );
                          })
                        )}
                      </div>

                      {showCustomModel ? (
                        <div className="grid gap-2 sm:grid-cols-[minmax(160px,1fr)_minmax(130px,.7fr)_auto]">
                          <input
                            value={customModelId}
                            onChange={(event) => setCustomModelId(event.target.value)}
                            placeholder="Model ID"
                            className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 font-mono text-[12px] text-[var(--text-primary)] outline-none"
                          />
                          <input
                            value={customModelName}
                            onChange={(event) => setCustomModelName(event.target.value)}
                            placeholder="Display name"
                            className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 text-[12px] text-[var(--text-primary)] outline-none"
                          />
                          <div className="flex gap-2">
                            <Button
                              size="sm"
                              disabled={!customModelId.trim() || busy === "add_model"}
                              onClick={() => void addCustomModel()}
                            >
                              Add
                            </Button>
                            <Button size="sm" variant="outline" onClick={() => setShowCustomModel(false)}>
                              Cancel
                            </Button>
                          </div>
                        </div>
                      ) : (
                        <button
                          type="button"
                          onClick={() => setShowCustomModel(true)}
                          className="flex h-8 items-center gap-1.5 text-[12px] text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]"
                        >
                          <Plus className="size-3.5" />
                          Add custom model ID
                        </button>
                      )}
                    </div>
                  </>
                ) : (
                  <div className="p-12 text-center text-[12px] text-[var(--text-secondary)]">
                    Select a provider
                  </div>
                )}
              </div>
            </div>
          ) : null}

          {settingsTab === "agent" ? (
            <section className="space-y-4 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5">
              <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
                <Shield className="size-4 text-[var(--kryth-brand-link)]" />
                Agent Runtime &amp; Approval Policy
              </div>
              <div className="grid gap-4 md:grid-cols-2">
                <div className="space-y-1">
                  <label className="text-[11px] text-[var(--text-secondary)]">Execution Mode</label>
                  <select
                    value={executionMode}
                    onChange={(event) => {
                      const mode = event.target.value;
                      const previous = useKrythStore.getState().executionMode;
                      useKrythStore.setState({ executionMode: mode });
                      void krythClient
                        .setMode(mode)
                        .then((res) => {
                          if (!res.ok) {
                            useKrythStore.setState({ executionMode: previous });
                            setError(res.message || "Could not change execution mode.");
                          }
                        })
                        .catch((err) => {
                          useKrythStore.setState({ executionMode: previous });
                          setError(err instanceof Error ? err.message : String(err));
                        });
                    }}
                    className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 text-[12px] text-[var(--text-primary)]"
                  >
                    <option value="auto">Autonomous Agent</option>
                    <option value="accept-edits">Code &amp; Diff</option>
                    <option value="plan">Audit &amp; Verify</option>
                    <option value="manual">Manual</option>
                  </select>
                  <p className="text-[11px] text-[var(--text-muted)]">
                    Controls how freely KRYTH plans, edits files, and runs tools.
                  </p>
                </div>
              </div>
              <div className="flex items-center justify-between gap-4 border-t border-[var(--border-default)] pt-3">
                <div className="min-w-0">
                  <div className="text-[12px] font-medium text-[var(--text-primary)]">Reasoning / Thinking Stream</div>
                  <p className="text-[11px] text-[var(--text-muted)]">
                    Show collapsible step-by-step model reasoning in responses.
                  </p>
                </div>
                <Switch
                  checked={thinkingEnabled}
                  onCheckedChange={(next) => {
                    useKrythStore.setState({ thinkingEnabled: next });
                    void krythClient
                      .setThinking(next)
                      .then((res) => {
                        if (!res.ok) {
                          useKrythStore.setState({ thinkingEnabled: !next });
                          setError(res.message || "Could not update reasoning mode.");
                        }
                      })
                      .catch((err) => {
                        useKrythStore.setState({ thinkingEnabled: !next });
                        setError(err instanceof Error ? err.message : String(err));
                      });
                  }}
                />
              </div>
              <div className="flex items-center justify-between gap-4 border-t border-[var(--border-default)] pt-3">
                <div className="min-w-0">
                  <div className="text-[12px] font-medium text-[var(--text-primary)]">Compact Conversation Context</div>
                  <p className="text-[11px] text-[var(--text-muted)]">
                    Summarize older turns to free context window space without losing progress.
                  </p>
                </div>
                <Button
                  variant="outline"
                  size="xs"
                  onClick={() => {
                    setError(null);
                    setStatusMessage(null);
                    void krythClient
                      .compactContext()
                      .then((res) => {
                        if (!res.ok) setError(res.message || "Could not compact context.");
                        else setStatusMessage("Conversation context compacted.");
                      })
                      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
                  }}
                >
                  Compact Now
                </Button>
              </div>
            </section>
          ) : null}

          {settingsTab === "advanced" ? (
            <div className="space-y-4">
              <section className="space-y-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5">
                <div className="text-[14px] font-semibold text-[var(--text-primary)]">Developer / Debug</div>
                <label className="flex items-center gap-2 text-[12px] text-[var(--text-primary)]">
                  <input
                    type="checkbox"
                    checked={devMode}
                    onChange={(event) => setDevMode(event.target.checked)}
                  />
                  Show raw DOM / ref inspector
                </label>
              </section>
              <section className="space-y-3 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
                    <Activity className="size-4 text-[var(--kryth-brand-link)]" />
                    Runtime Diagnostics &amp; Tool Registry
                  </div>
                  <div className="flex gap-2">
                    <Button variant="outline" size="xs" onClick={() => void loadDiagnostics("doctor")}>
                      Doctor
                    </Button>
                    <Button variant="outline" size="xs" onClick={() => void loadDiagnostics("stats")}>
                      Stats
                    </Button>
                    <Button variant="outline" size="xs" onClick={() => void loadDiagnostics("tools")}>
                      <Wrench className="mr-1 size-3" /> Registered Tools
                    </Button>
                  </div>
                </div>
                {diagnosticOutput ? (
                  <pre className="max-h-64 overflow-auto rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 font-mono text-[11px] text-[var(--text-primary)]">
                    {diagnosticOutput}
                  </pre>
                ) : (
                  <p className="text-[12px] text-[var(--text-secondary)]">
                    Run Doctor, Stats, or Registered Tools to inspect live Python backend health.
                  </p>
                )}
                <div className="flex items-center justify-between gap-3 border-t border-[var(--border-default)] pt-3">
                  <div>
                    <div className="text-[12px] font-medium text-[var(--text-primary)]">Python Sidecar</div>
                    <div className="text-[11px] text-[var(--text-secondary)]">
                      Restart the local bridge process. Active turns are interrupted.
                    </div>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={busy === "restart"}
                    onClick={() => void restartSidecar()}
                  >
                    <RefreshCw className={cn("mr-1.5 size-3.5", busy === "restart" && "animate-spin")} />
                    Restart Python Sidecar
                  </Button>
                </div>
              </section>
            </div>
          ) : null}
        </div>
      </section>
    </div>
  );
}
