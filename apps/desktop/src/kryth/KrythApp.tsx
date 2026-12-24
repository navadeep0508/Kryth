import * as React from "react";
import { ChevronRight, Loader2, Search as SearchIcon } from "lucide-react";
import { KrythHomeScreen } from "@/kryth/KrythHomeScreen";
import { KrythNavRail } from "@/kryth/KrythNavRail";
import { KrythPanelDivider } from "@/kryth/KrythPanelDivider";
import { KrythExecutionView } from "@/kryth/KrythExecutionView";
const KrythManagementViews = React.lazy(() =>
  import("@/kryth/KrythManagementViews").then((m) => ({ default: m.KrythManagementViews })),
);
const KrythModals = React.lazy(() =>
  import("@/kryth/KrythModals").then((m) => ({ default: m.KrythModals })),
);
import { assistantModeBackend, AssistantModeId } from "@/kryth/KrythComposer";
import { cn } from "@/lib/utils";
import { isTauriEnvironment, krythClient, krythNative, pickProjectFolder, type KrythProviderInfo } from "@/services/krythClient";
import { useKrythStore } from "@/services/krythStore";
import {
  completeOnboardingBridge,
  FIRST_TASK_PROMPT,
  loadStartupPreference,
  ONBOARDING_STEPS,
  resolveInitialOnboardingState,
  saveOnboardingState,
  saveStartupPreference,
  stepAt,
  stepIndexOf,
  type OnboardingState,
  type StartupPreference,
} from "@/services/onboarding";
import {
  classifyProviderError,
  isProviderConnected,
  mergeProviderList,
  providerKey,
} from "@/services/providers.catalog";
import { clampSidebarWidth,
  SIDEBAR_COLLAPSED_WIDTH,
  SIDEBAR_COLLAPSE_SNAP,
  SIDEBAR_DEFAULT_WIDTH,
  SIDEBAR_MAX_WIDTH,
  SIDEBAR_MIN_WIDTH,
} from "@/services/browserLayout";
import { openOverlay, closeOverlay } from "@/services/useBrowserOverlayGuard";
import { KrythSplashScreen } from "@/kryth/KrythSplashScreen";
import { OnboardingShell } from "@/kryth/OnboardingShell";
import { WelcomeStep } from "@/kryth/WelcomeStep";
import { WorkspaceStep } from "@/kryth/WorkspaceStep";
import { ProviderStep } from "@/kryth/ProviderStep";
import { PreferencesStep } from "@/kryth/PreferencesStep";
import { VerificationStep } from "@/kryth/VerificationStep";
import { KrythConnectionScreen } from "@/kryth/KrythConnectionScreen";
import { KrythGuidedTour } from "@/kryth/KrythGuidedTour";
import type { ConnectionState } from "@/kryth/ConnectionStatus";
import { useKrythLifecycle } from "@/services/useKrythLifecycle";
import { useAppUpdater } from "@/services/useAppUpdater";
import { KrythUpdateBanner } from "@/kryth/KrythUpdateBanner";
import { useAutoUpdater } from "@/services/useAutoUpdater";
import { lifecycleStatusLabel } from "@/services/lifecycle";
import { markStartupMilestone, measureStartupSpan } from "@/services/startupTrace";
import { getInitialThemeMode, setThemeMode, type ThemeMode } from "@/app/theme";
import { toast } from "sonner";

export type SearchResultType = "file" | "memory" | "chat" | "skill" | "action";

export interface SearchResultItem {
  id: string;
  type: SearchResultType;
  text: string;
  subtitle?: string;
  score?: number;
  onSelect?: () => void;
}

export function KrythApp() {
  const store = useKrythStore();
  const {
    connected,
    connecting,
    connectionError,
    agentRunning,
    cwd,
    recentWorkspaces,
    workspaceName,
    setWorkspaceCwd,
    startNewSession,
    resumeSession,
    refreshCollections,
    connect,
    restartBridge,
    provider,
    model,
  } = store;

  const [view, setView] = React.useState<string>("guid");
  const tauriEnv = isTauriEnvironment();
  const splashMountedAtRef = React.useRef<number>(typeof Date !== "undefined" ? Date.now() : 0);
  const [splashStatus, setSplashStatus] = React.useState<string>("Initializing KRYTH");
  const [splashDone, setSplashDone] = React.useState<boolean>(false);
  const [hasExistingConfig] = React.useState<boolean>(() => {
    const state = useKrythStore.getState();
    return Boolean(state.cwd.trim() || state.provider.trim() || state.model.trim());
  });
  const [onboarding, setOnboarding] = React.useState<OnboardingState>(() =>
    resolveInitialOnboardingState(hasExistingConfig),
  );
  const [onboardingStep, setOnboardingStep] = React.useState<number>(() =>
    stepIndexOf(onboarding.currentStep),
  );
  const lifecycle = useKrythLifecycle(onboarding.completed);
  const updater = useAppUpdater();
  useAutoUpdater(lifecycle.bridgeReady && tauriEnv);
  const initializedProviderRef = React.useRef<string | null>(null);
  const [obWorkspace, setObWorkspace] = React.useState<string>(() => cwd || "");
  const [obProvider, setObProvider] = React.useState<string>(() => provider || "nvidia");
  const [obApiKey, setObApiKey] = React.useState<string>("");
  const [obBaseUrl, setObBaseUrl] = React.useState<string>("");
  const [obModel, setObModel] = React.useState<string>(() => model || "");
  const [obConnStatus, setObConnStatus] = React.useState<ConnectionState>("idle");
  const [obConnError, setObConnError] = React.useState<string | null>(null);
  const [obConnDetail, setObConnDetail] = React.useState<string | null>(null);
  const [obTesting, setObTesting] = React.useState<boolean>(false);
  const [obStartup, setObStartup] = React.useState<StartupPreference>(() => loadStartupPreference());
  const [obTheme, setObTheme] = React.useState<ThemeMode>(() => getInitialThemeMode());
  const [obProviders, setObProviders] = React.useState<KrythProviderInfo[]>(() =>
    mergeProviderList(useKrythStore.getState().providers),
  );
  const [obProvidersLoaded, setObProvidersLoaded] = React.useState<boolean>(false);
  const [obStepError, setObStepError] = React.useState<string | null>(null);
  const [obValidating, setObValidating] = React.useState<boolean>(false);
  const [assistantMode, setAssistantMode] = React.useState<AssistantModeId>("autonomous");
  const [composerValue, setComposerValue] = React.useState("");
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState<boolean>(() => {
    try {
      return window.localStorage.getItem("kryth.sidebarCollapsed") === "true";
    } catch {
      return false;
    }
  });
  const [sidebarWidth, setSidebarWidth] = React.useState<number>(() => {
    if (typeof window === "undefined") return SIDEBAR_DEFAULT_WIDTH;
    try {
      const stored = window.localStorage.getItem("kryth.sidebarWidth");
      if (stored) {
        const parsed = Number(stored);
        if (Number.isFinite(parsed)) return clampSidebarWidth(parsed);
      }
    } catch {
      // ignore
    }
    return SIDEBAR_DEFAULT_WIDTH;
  });
  const [sidebarDragging, setSidebarDragging] = React.useState(false);
  const sidebarDragRef = React.useRef<{ startX: number; startWidth: number; wasCollapsed: boolean } | null>(null);

  React.useEffect(() => {
    if (sidebarDragging) return;
    try {
      window.localStorage.setItem("kryth.sidebarCollapsed", String(sidebarCollapsed));
      window.localStorage.setItem("kryth.sidebarWidth", String(clampSidebarWidth(sidebarWidth)));
    } catch {
      // ignore
    }
  }, [sidebarCollapsed, sidebarWidth, sidebarDragging]);

  const finishSidebarDrag = React.useCallback(() => {
    sidebarDragRef.current = null;
    setSidebarDragging(false);
    document.body.classList.remove("kryth-resizing");
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
    window.dispatchEvent(new Event("kryth:layout-resize-end"));
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => window.dispatchEvent(new Event("kryth:layout-resize-end")));
    }
  }, []);

  React.useEffect(() => {
    if (!sidebarDragging) return;
    const onMove = (event: PointerEvent) => {
      const drag = sidebarDragRef.current;
      if (!drag) return;
      const raw = drag.startWidth + (event.clientX - drag.startX);
      if (drag.wasCollapsed) {
        if (raw >= SIDEBAR_MIN_WIDTH) {
          setSidebarCollapsed(false);
          setSidebarWidth(clampSidebarWidth(raw));
        }
        return;
      }
      if (raw < SIDEBAR_COLLAPSE_SNAP) {
        setSidebarCollapsed(true);
        finishSidebarDrag();
        return;
      }
      setSidebarCollapsed(false);
      setSidebarWidth(clampSidebarWidth(raw));
    };
    const onUp = () => finishSidebarDrag();
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [sidebarDragging, finishSidebarDrag]);

  React.useEffect(() => {
    return () => {
      document.body.classList.remove("kryth-resizing");
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, []);

  const startSidebarDrag = React.useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      event.preventDefault();
      sidebarDragRef.current = {
        startX: event.clientX,
        startWidth: sidebarCollapsed ? SIDEBAR_COLLAPSED_WIDTH : sidebarWidth,
        wasCollapsed: sidebarCollapsed,
      };
      setSidebarDragging(true);
      document.body.classList.add("kryth-resizing");
      document.body.style.cursor = "col-resize";
      document.body.style.userSelect = "none";
    },
    [sidebarCollapsed, sidebarWidth],
  );

  const resetSidebarWidth = React.useCallback(() => {
    setSidebarCollapsed(false);
    setSidebarWidth(SIDEBAR_DEFAULT_WIDTH);
  }, []);

  const onSidebarDividerKeyDown = React.useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      if (event.key === "ArrowRight") {
        if (sidebarCollapsed) setSidebarCollapsed(false);
        else setSidebarWidth(clampSidebarWidth(sidebarWidth + 24));
        return;
      }
      if (sidebarCollapsed) return;
      const next = sidebarWidth - 24;
      if (next < SIDEBAR_COLLAPSE_SNAP) setSidebarCollapsed(true);
      else setSidebarWidth(clampSidebarWidth(next));
    },
    [sidebarCollapsed, sidebarWidth],
  );
  const [searchOpen, setSearchOpen] = React.useState(false);
  const [searchQuery, setSearchQuery] = React.useState("");
  const [searchScope, setSearchScope] = React.useState<"all" | "files" | "memory" | "chats" | "skills">("all");
  const [searchResults, setSearchResults] = React.useState<SearchResultItem[]>([]);
  const [searchLoading, setSearchLoading] = React.useState(false);
  const [searchError, setSearchError] = React.useState<string | null>(null);
  const [searchSelectedIndex, setSearchSelectedIndex] = React.useState(0);
  const searchRequestSeqRef = React.useRef(0);
  const [pluginsTab, setPluginsTab] = React.useState<"skills" | "mcp">("skills");
  const searchInputRef = React.useRef<HTMLInputElement | null>(null);
  const previousFocusRef = React.useRef<HTMLElement | null>(null);

  React.useEffect(() => {
    const syncFromHash = () => {
      if (window.location.hash === "#/guid") setView("guid");
      else if (window.location.hash === "#/execution") setView("execution");
    };
    syncFromHash();
    window.addEventListener("hashchange", syncFromHash);
    return () => window.removeEventListener("hashchange", syncFromHash);
  }, []);

  React.useEffect(() => {
    // Only task views own the URL hash. Global pages (Settings, Memory, etc.)
    // must not rewrite the hash and bounce the user back to the chat view.
    if (view !== "guid" && view !== "execution") return;
    const nextHash = view === "guid" ? "#/guid" : "#/execution";
    if (window.location.hash !== nextHash) {
      window.history.replaceState(null, "", nextHash);
    }
  }, [view]);

  const showExecution = view === "execution" || agentRunning || store.messages.length > 0;

  React.useEffect(() => {
    // In Tauri, `useKrythLifecycle` owns the single startup `connect()` call.
    // Only trigger auto-connect here for non-Tauri browser preview mode.
    if (!tauriEnv && !connected && !connecting && !connectionError) {
      void connect().catch(() => undefined);
    }
  }, [tauriEnv, connected, connecting, connectionError, connect]);

  React.useEffect(() => {
    if (onboarding.completed) return;
    let cancelled = false;
    const load = async () => {
      try {
        const res = await krythClient.providerList();
        if (cancelled) return;
        if (res.ok && Array.isArray(res.data?.providers) && res.data.providers.length > 0) {
          setObProviders(mergeProviderList(res.data.providers));
        } else {
          if (!res.ok) console.error("provider.list failed during onboarding:", res.message);
          setObProviders(mergeProviderList(useKrythStore.getState().providers));
        }
      } catch (err) {
        console.error("provider.list error during onboarding:", err);
        if (!cancelled) setObProviders(mergeProviderList(useKrythStore.getState().providers));
      } finally {
        if (!cancelled) setObProvidersLoaded(true);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [onboarding.completed, connected]);

  // Ensure the selected provider always exists in the live list.
  React.useEffect(() => {
    if (onboarding.completed || obProviders.length === 0) return;
    const keys = obProviders.map(providerKey);
    if (obProvider && keys.includes(obProvider)) return;
    const connectedProvider = obProviders.find(isProviderConnected);
    const fallback =
      connectedProvider ?? obProviders.find((item) => providerKey(item) === "nvidia") ?? obProviders[0];
    setObProvider(providerKey(fallback));
  }, [obProviders, obProvider, onboarding.completed]);

  // Selecting a provider loads its endpoint and resets the connection test.
  // Runs once per provider choice so a later store refresh cannot clear the form.
  React.useEffect(() => {
    if (onboarding.completed) return;
    const meta = obProviders.find((item) => providerKey(item) === obProvider);
    if (!meta) return;
    if (initializedProviderRef.current === obProvider) return;
    initializedProviderRef.current = obProvider;
    setObBaseUrl(meta.base_url ?? "");
    setObModel("");
    setObConnError(null);
    setObConnDetail(null);
    setObConnStatus(isProviderConnected(meta) ? "connected" : "idle");
  }, [obProvider, obProviders, onboarding.completed]);

  // Splash status reflects the real lifecycle state, not a fake progress timer.
  React.useEffect(() => {
    if (lifecycle.state === "BRIDGE_ERROR") setSplashStatus("Initialization failed");
    else if (lifecycle.state === "WORKSPACE_READY" || lifecycle.state === "ONBOARDING") {
      setSplashStatus(obProvidersLoaded ? "Ready" : "Restoring workspace");
    } else {
      setSplashStatus(lifecycleStatusLabel(lifecycle.state));
    }
  }, [lifecycle.state, obProvidersLoaded]);

  // First launch shows onboarding after a brief branded splash.
  React.useEffect(() => {
    if (!tauriEnv) {
      setSplashDone(true);
      return;
    }
    if (onboarding.completed) return;
    const timer = window.setTimeout(() => setSplashDone(true), 450);
    return () => window.clearTimeout(timer);
  }, [tauriEnv, onboarding.completed]);

  // Returning users leave the splash as soon as initialization completes.
  // On failure, keep the splash visible with recovery actions.
  React.useEffect(() => {
    markStartupMilestone("react_mounted");
  }, []);

  React.useEffect(() => {
    if (!tauriEnv || !onboarding.completed || splashDone) return;
    if (connectionError) return;
    if (connected && lifecycle.canRenderWorkspace) {
      setSplashDone(true);
      return;
    }
    const elapsed = Date.now() - splashMountedAtRef.current;
    const safety = window.setTimeout(() => setSplashDone(true), Math.max(0, 8000 - elapsed));
    return () => window.clearTimeout(safety);
  }, [tauriEnv, onboarding.completed, connected, lifecycle.canRenderWorkspace, connectionError, splashDone]);

  React.useEffect(() => {
    if (!lifecycle.canRenderWorkspace || (tauriEnv && !splashDone)) return;
    markStartupMilestone("workspace_ready");
    markStartupMilestone("composer_interactive");
    measureStartupSpan("boot_to_interactive", "js_boot", "workspace_ready");
  }, [lifecycle.canRenderWorkspace, tauriEnv, splashDone]);

  React.useEffect(() => {
    if ((agentRunning || store.messages.length > 0) && (view === "guid" || view === "execution")) {
      setView("execution");
    }
  }, [agentRunning, store.messages.length, view]);

  const handleNewTask = async () => {
    setComposerValue("");
    setView("guid");
    try {
      await startNewSession();
    } catch (err) {
      if (connected) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    }
  };

  const closeSearch = React.useCallback(() => {
    setSearchOpen(false);
    closeOverlay("search");
  }, []);

  const handleOpenSearch = React.useCallback(() => {
    previousFocusRef.current = document.activeElement as HTMLElement | null;
    setSearchQuery("");
    setSearchResults([]);
    setSearchLoading(false);
    setSearchError(null);
    setSearchSelectedIndex(0);
    setSearchOpen(true);
    openOverlay("search");
  }, []);

  React.useEffect(() => {
    const onGlobalKeyDown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && (event.key === "k" || event.key === "K")) {
        event.preventDefault();
        handleOpenSearch();
      }
    };
    window.addEventListener("keydown", onGlobalKeyDown, true);
    return () => window.removeEventListener("keydown", onGlobalKeyDown, true);
  }, [handleOpenSearch]);

  React.useEffect(() => {
    if (!searchOpen) return;
    const focusTimer = window.setTimeout(() => searchInputRef.current?.focus(), 0);
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeSearch();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => {
      window.clearTimeout(focusTimer);
      window.removeEventListener("keydown", onKeyDown);
      previousFocusRef.current?.focus?.();
    };
  }, [searchOpen, closeSearch]);

  const handleOpenExecution = () => {
    setView("execution");
  };

  const handleSendHome = async (text: string) => {
    if (!text.trim() || agentRunning) return;
    try {
      await krythClient.setMode(assistantModeBackend(assistantMode));
      useKrythStore.setState({ executionMode: assistantModeBackend(assistantMode) });
      setComposerValue("");
      await store.sendPrompt(text);
      const sid = useKrythStore.getState().sessionId;
      if (sid) {
        const current = store.sessions.find((s) => s.session_id === sid)?.title || "";
        const generic = !current || current === "New Task" || current.startsWith("Session ") || current === "Current task";
        if (generic) {
          const derived = text.trim().slice(0, 60);
          if (derived) {
            try {
              await krythClient.renameSession(sid, derived);
              await store.refreshCollections();
            } catch {
              // ignore
            }
          }
        }
      }
      setView("execution");
    } catch (err) {
      setComposerValue(text);
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleChooseProject = async () => {
    try {
      const chosen = await pickProjectFolder(cwd || undefined);
      if (chosen) await setWorkspaceCwd(chosen);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleOpenSettings = () => {
    setView("settings");
  };

  const quickActions = React.useMemo<SearchResultItem[]>(
    () => [
      {
        id: "action:new-task",
        type: "action",
        text: "New Task",
        subtitle: "Start a new conversation",
        onSelect: () => {
          closeSearch();
          void startNewSession();
          setComposerValue("");
          setView("guid");
        },
      },
      {
        id: "action:settings",
        type: "action",
        text: "Open Settings",
        subtitle: "Models, providers and agent configuration",
        onSelect: () => {
          closeSearch();
          setView("settings");
        },
      },
      {
        id: "action:skills",
        type: "action",
        text: "Open Skills",
        subtitle: "Manage workspace, global and built-in skills",
        onSelect: () => {
          closeSearch();
          setPluginsTab("skills");
          setView("skills");
        },
      },
      {
        id: "action:mcp",
        type: "action",
        text: "Open MCP Servers",
        subtitle: "Configure Model Context Protocol servers",
        onSelect: () => {
          closeSearch();
          setPluginsTab("mcp");
          setView("mcp");
        },
      },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [startNewSession],
  );

  const insertIntoComposer = (value: string) => {
    setComposerValue(value);
    closeSearch();
  };

  // Initial content: real recent sessions, workspace files, memories and quick actions.
  React.useEffect(() => {
    if (!searchOpen || searchQuery.trim()) return;
    const seq = ++searchRequestSeqRef.current;
    let cancelled = false;
    setSearchLoading(true);
    setSearchError(null);
    const load = async () => {
      const items: SearchResultItem[] = [...quickActions];
      for (const session of store.sessions.slice(0, 5)) {
        items.push({
          id: `chat:${session.session_id}`,
          type: "chat",
          text: session.title || session.session_id,
          subtitle: session.cwd || "Conversation",
          onSelect: () => {
            closeSearch();
            void resumeSession(session.session_id);
            setView("execution");
          },
        });
      }
      for (const memory of store.memories.slice(0, 4)) {
        items.push({
          id: `memory:${memory.id}`,
          type: "memory",
          text: memory.text,
          subtitle: "Memory",
          onSelect: () => insertIntoComposer(memory.text),
        });
      }
      if (isTauriEnvironment() && cwd) {
        try {
          const entries = await krythNative.listDir(cwd, ".");
          for (const entry of entries.filter((item) => !item.is_dir).slice(0, 8)) {
            const target = entry.path;
            items.push({
              id: `file:${target}`,
              type: "file",
              text: target,
              subtitle: "Workspace file",
              onSelect: () => insertIntoComposer(`@${target} `),
            });
          }
        } catch (err) {
          if (!cancelled && seq === searchRequestSeqRef.current) {
            setSearchError(err instanceof Error ? err.message : String(err));
          }
        }
      }
      if (cancelled || seq !== searchRequestSeqRef.current) return;
      setSearchResults(items);
      setSearchLoading(false);
    };
    void load();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchOpen, searchQuery, cwd, quickActions]);

  // Real search across files, memory, chats and skills for the active scope.
  React.useEffect(() => {
    if (!searchOpen) return;
    const query = searchQuery.trim();
    if (!query) return;
    const seq = ++searchRequestSeqRef.current;
    let cancelled = false;
    setSearchLoading(true);
    setSearchError(null);
    const timer = window.setTimeout(() => {
      void (async () => {
        const items: SearchResultItem[] = [];
        const errors: string[] = [];
        const lower = query.toLowerCase();
        const want = (type: string) => searchScope === "all" || searchScope === type;

        if (want("files") && isTauriEnvironment() && cwd) {
          try {
            const fileMatches = await krythNative.searchWorkspace(cwd, query, 20);
            for (const match of fileMatches) {
              const target = match.path;
              items.push({
                id: `file:${target}:${match.line}`,
                type: "file",
                text: `${match.path}:${match.line}`,
                subtitle: match.text,
                onSelect: () => insertIntoComposer(`@${target} `),
              });
            }
          } catch (err) {
            errors.push(err instanceof Error ? err.message : String(err));
          }
        }

        if (want("memory")) {
          try {
            const memoryRes = await krythClient.searchMemories(query, 20);
            if (memoryRes.ok) {
              for (const memory of memoryRes.data?.memories ?? []) {
                items.push({
                  id: `memory:${memory.id}`,
                  type: "memory",
                  text: memory.text,
                  subtitle: "Memory",
                  score: memory.score,
                  onSelect: () => insertIntoComposer(memory.text),
                });
              }
            } else {
              errors.push(memoryRes.message || "Memory search failed.");
            }
          } catch (err) {
            errors.push(err instanceof Error ? err.message : String(err));
          }
        }

        if (want("chats")) {
          for (const session of store.sessions) {
            if (
              `${session.title ?? ""} ${session.session_id} ${session.cwd ?? ""}`
                .toLowerCase()
                .includes(lower)
            ) {
              items.push({
                id: `chat:${session.session_id}`,
                type: "chat",
                text: session.title || session.session_id,
                subtitle: session.cwd || "Conversation",
                onSelect: () => {
                  closeSearch();
                  void resumeSession(session.session_id);
                  setView("execution");
                },
              });
            }
          }
        }

        if (want("skills")) {
          for (const skill of store.skills) {
            if (`${skill.name} ${skill.description ?? ""}`.toLowerCase().includes(lower)) {
              const skillName = skill.name;
              items.push({
                id: `skill:${skill.id ?? skillName}`,
                type: "skill",
                text: skillName,
                subtitle: skill.description || "Skill",
                onSelect: () => {
                  closeSearch();
                  setPluginsTab("skills");
                  setView("skills");
                },
              });
            }
          }
        }

        if (cancelled || seq !== searchRequestSeqRef.current) return;
        setSearchResults(items);
        setSearchError(errors.length > 0 && items.length === 0 ? errors[0] : null);
        setSearchLoading(false);
      })();
    }, 200);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchOpen, searchQuery, searchScope, cwd]);

  const visibleSearchResults = React.useMemo(() => {
    return searchResults.filter((result) => {
      if (searchScope === "all") return true;
      if (searchScope === "files") return result.type === "file";
      if (searchScope === "memory") return result.type === "memory";
      if (searchScope === "chats") return result.type === "chat";
      return result.type === "skill";
    });
  }, [searchResults, searchScope]);

  React.useEffect(() => {
    setSearchSelectedIndex(0);
  }, [searchQuery, searchScope, visibleSearchResults.length]);

  const activateSearchResult = React.useCallback(
    (index: number) => {
      const result = visibleSearchResults[index];
      if (!result) return;
      result.onSelect?.();
    },
    [visibleSearchResults],
  );

  const activeTaskTitle =
    store.sessions.find((session) => session.session_id === store.sessionId)?.title ||
    (store.sessionId ? "Current task" : "");

  const withActiveTaskBreadcrumb = (page: React.ReactNode, label: string) => {
    if (!store.sessionId) return page;
    return (
      <div className="flex h-full min-h-0 flex-col">
        <div
          data-testid="active-task-breadcrumb"
          className="flex h-9 shrink-0 items-center justify-between gap-2 border-b border-[var(--border-default)] bg-[var(--bg-panel)] px-4 text-[12px] text-[var(--text-secondary)]"
        >
          <span className="truncate font-medium text-[var(--text-primary)]">{label}</span>
          <button
            type="button"
            onClick={() => setView("execution")}
            className="inline-flex max-w-[260px] items-center gap-1.5 truncate text-[11.5px] font-medium text-[var(--kryth-brand-link)] hover:underline"
            title={`Return to ${activeTaskTitle}`}
          >
            {agentRunning ? (
              <span className="size-1.5 shrink-0 animate-pulse rounded-full bg-[var(--status-running)]" />
            ) : null}
            <span className="truncate">{activeTaskTitle}</span>
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-hidden">{page}</div>
      </div>
    );
  };

  const managementFallback = (
    <div className="flex h-full items-center justify-center bg-[var(--bg-main)] text-[13px] text-[var(--text-muted)]">
      Loading view…
    </div>
  );

  const renderMain = () => {
    if (view === "settings") {
      return (
        <React.Suspense fallback={managementFallback}>
          <KrythManagementViews
            activeProvider={provider}
            activeModel={model}
            onModeChange={() => undefined}
            onModelChange={(m) => {
              useKrythStore.setState({ model: m });
              void krythClient.setModel(m);
            }}
            onRefresh={() => void refreshCollections()}
          />
        </React.Suspense>
      );
    }

    if (view === "automations") {
      return withActiveTaskBreadcrumb(
        <React.Suspense fallback={managementFallback}>
          <KrythManagementViews
            activeProvider={provider}
            activeModel={model}
            onModeChange={() => undefined}
            onModelChange={() => undefined}
            onRefresh={() => undefined}
            initialTab="automations"
          />
        </React.Suspense>,
        "Automations",
      );
    }

    if (view === "skills" || view === "mcp") {
      const pluginsTabActive: "skills" | "mcp" = view === "mcp" ? "mcp" : "skills";
      const pluginsTabs = [
        { id: "skills" as const, label: "Skills" },
        { id: "mcp" as const, label: "MCP Servers" },
      ];
      return (
        <div className="flex h-full min-h-0 flex-col bg-[var(--bg-main)]">
          <div
            role="tablist"
            aria-label="Plugins"
            className="shrink-0 border-b border-[var(--border-default)]"
          >
            <div className="mx-auto flex h-11 w-full max-w-6xl items-center gap-1 px-5 sm:px-7">
            {pluginsTabs.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={pluginsTabActive === tab.id}
                data-testid={`plugins-tab-${tab.id}`}
                onClick={() => {
                  setPluginsTab(tab.id);
                  setView(tab.id);
                }}
                className={cn(
                  "rounded-[6px] px-3 py-1.5 text-[12px] transition-colors",
                  pluginsTabActive === tab.id
                    ? "bg-[var(--bg-hover)] font-medium text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                )}
              >
                {tab.label}
              </button>
            ))}
            </div>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden">
            <React.Suspense fallback={managementFallback}>
              <KrythManagementViews
                activeProvider={provider}
                activeModel={model}
                onModeChange={() => undefined}
                onModelChange={() => undefined}
                onRefresh={() => undefined}
                initialTab={pluginsTabActive}
              />
            </React.Suspense>
          </div>
        </div>
      );
    }

    if (view === "memory") {
      return withActiveTaskBreadcrumb(
        <React.Suspense fallback={managementFallback}>
          <KrythManagementViews
            activeProvider={provider}
            activeModel={model}
            onModeChange={() => undefined}
            onModelChange={() => undefined}
            onRefresh={() => undefined}
            initialTab="memory"
          />
        </React.Suspense>,
        "Memory & Checkpoints",
      );
    }

    if (showExecution) {
      return (
        <KrythExecutionView
          composerValue={composerValue}
          onComposerChange={setComposerValue}
          onOpenSettings={handleOpenSettings}
          onChooseProject={handleChooseProject}
          leftPanelWidth={sidebarCollapsed ? SIDEBAR_COLLAPSED_WIDTH : sidebarWidth}
        />
      );
    }

    return (
      <KrythHomeScreen
        assistantMode={assistantMode}
        onModeChange={setAssistantMode}
        composerValue={composerValue}
        onComposerChange={setComposerValue}
        onSend={handleSendHome}
        onChooseProject={handleChooseProject}
        onOpenSettings={handleOpenSettings}
        firstTaskPending={onboarding.tourCompleted && !onboarding.firstTaskCompleted}
        onRunFirstTask={() => {
          setOnboarding((prev) => {
            const next = { ...prev, firstTaskCompleted: true };
            saveOnboardingState(next);
            return next;
          });
          void handleSendHome(FIRST_TASK_PROMPT);
        }}
        onSkipFirstTask={() => {
          setOnboarding((prev) => {
            const next = { ...prev, firstTaskCompleted: true };
            saveOnboardingState(next);
            return next;
          });
        }}
      />
    );
  };

  const persistOnboardingPatch = (patch: Partial<OnboardingState>) => {
    setOnboarding((prev) => {
      const next = { ...prev, ...patch };
      saveOnboardingState(next);
      return next;
    });
  };

  const goToOnboardingStep = (index: number) => {
    const clamped = Math.max(0, Math.min(ONBOARDING_STEPS.length - 1, index));
    setOnboardingStep(clamped);
    setObStepError(null);
    persistOnboardingPatch({ currentStep: stepAt(clamped) });
  };

  const handleObSkipWorkspace = () => {
    setObWorkspace("");
    setObStepError(null);
    persistOnboardingPatch({ workspaceConfigured: false });
    goToOnboardingStep(2);
  };

  const handleObSkipProvider = () => {
    setObConnStatus("idle");
    setObConnError(null);
    setObConnDetail(null);
    setObStepError(null);
    persistOnboardingPatch({ modelConfigured: false });
    goToOnboardingStep(3);
  };

  const handleObTestProvider = async () => {
    const meta = obProviders.find((item) => providerKey(item) === obProvider);
    if (!meta) return;
    const isLocal = Boolean(meta.is_local);
    const apiKey = obApiKey.trim();
    const endpoint = obBaseUrl.trim() || meta.base_url || "";
    if (!isLocal && !apiKey && !isProviderConnected(meta)) {
      setObConnStatus("error");
      setObConnError("Authentication failed");
      return;
    }
    if (!endpoint) {
      setObConnStatus("error");
      setObConnError("Invalid configuration");
      return;
    }
    setObTesting(true);
    setObConnStatus("connecting");
    setObConnError(null);
    setObConnDetail(null);
    try {
      const res = await krythClient.providerSaveKey(obProvider, apiKey, {
        baseUrl: endpoint,
        protocol: meta.protocol,
        ...(obModel.trim() ? { model: obModel.trim() } : {}),
      });
      const data = res.data;
      const ok = res.ok && data?.ok !== false;
      if (!ok) {
        setObConnStatus("error");
        setObConnError(classifyProviderError(data?.error || res.message, data?.statusCode ?? null));
        return;
      }
      const count = typeof data?.modelsCount === "number" ? data.modelsCount : 0;
      setObConnStatus("connected");
      setObConnDetail(count > 0 ? `${count} model${count === 1 ? "" : "s"} available` : null);
      setObApiKey("");
      setObProviders((prev) =>
        prev.map((item) =>
          providerKey(item) === obProvider
            ? {
                ...item,
                connected: true,
                configured: true,
                status: item.status === "env" ? "env" : "connected",
              }
            : item,
        ),
      );
      if (obModel.trim()) {
        try {
          await krythClient.setModel(obModel.trim());
        } catch {
          // The provider is saved; model selection can be retried in Settings.
        }
        useKrythStore.setState({ model: obModel.trim(), provider: obProvider });
      } else {
        useKrythStore.setState({ provider: obProvider });
      }
      persistOnboardingPatch({ modelConfigured: true });
      void store.refreshCollections();
    } catch (err) {
      setObConnStatus("error");
      setObConnError(classifyProviderError(err instanceof Error ? err.message : String(err)));
    } finally {
      setObTesting(false);
    }
  };

  const handleObNext = async () => {
    setObStepError(null);
    const current = stepAt(onboardingStep);
    if (current === "workspace") {
      const path = obWorkspace.trim();
      if (path && tauriEnv) {
        setObValidating(true);
        try {
          await krythNative.listDir(path, ".");
        } catch (err) {
          const message = err instanceof Error ? err.message : String(err);
          setObStepError(
            message.includes("system path") || message.includes("system directory")
              ? "That folder is a system directory and can't be used as a project. Choose another folder."
              : "That folder does not exist or is not accessible. Choose another folder.",
          );
          return;
        } finally {
          setObValidating(false);
        }
      }
      if (path) persistOnboardingPatch({ workspaceConfigured: true });
    }
    if (current === "provider") {
      const meta = obProviders.find((item) => providerKey(item) === obProvider);
      const isLocal = Boolean(meta?.is_local);
      const typedKey = obApiKey.trim();
      const alreadyConnected = meta ? isProviderConnected(meta) : false;
      if (!isLocal && typedKey && obConnStatus !== "connected") {
        setObStepError("Test the connection before continuing, or skip this step.");
        return;
      }
      if (!isLocal && !typedKey && !alreadyConnected && obConnStatus !== "connected") {
        // Provider setup is optional. Continue without a configured provider.
        persistOnboardingPatch({ modelConfigured: false });
      }
    }
    goToOnboardingStep(onboardingStep + 1);
  };

  const handleObFinish = async () => {
    const workspace = obWorkspace.trim();
    if (workspace) {
      try {
        await store.setWorkspaceCwd(workspace);
      } catch (err) {
        if (useKrythStore.getState().connected) {
          // The engine rejected the switch (busy turn, system folder, ...).
          // Never fake a project the agent is not actually running in.
          toast.error(err instanceof Error ? err.message : String(err));
        } else {
          // Bridge offline (first launch): keep the path locally so the next
          // launch can restore it.
          const parts = workspace.split(/[\\/]+/).filter(Boolean);
          useKrythStore.setState({
            cwd: workspace,
            workspaceName: parts[parts.length - 1] || store.workspaceName,
          });
          try {
            window.localStorage.setItem("kryth.desktop.workspace.v1", workspace);
          } catch {
            // ignore
          }
        }
      }
    }
    saveStartupPreference(obStartup);
    setThemeMode(obTheme);
    const selectedMeta = obProviders.find((item) => providerKey(item) === obProvider);
    const modelConfigured =
      obConnStatus === "connected" || Boolean(selectedMeta && isProviderConnected(selectedMeta));
    const next: OnboardingState = {
      ...onboarding,
      completed: true,
      version: 1,
      currentStep: null,
      workspaceConfigured: Boolean(workspace),
      modelConfigured,
      environmentVerified: true,
      tourCompleted: onboarding.tourCompleted === true,
      firstTaskCompleted: onboarding.firstTaskCompleted === true,
      completedAt: new Date().toISOString(),
    };
    const saved = saveOnboardingState(next);
    if (!saved) {
      throw new Error("Could not save setup. Check that local storage is available and try again.");
    }
    await completeOnboardingBridge();
    setOnboarding(next);
    store.setOnboardingCompleted(true);
    setView("guid");
    try {
      await refreshCollections();
    } catch {
      // ignore refresh failures after onboarding
    }
  };

  if (tauriEnv && !splashDone) {
    return (
      <KrythSplashScreen
        status={splashStatus}
        error={connected ? null : connectionError}
        onRetry={() => {
          void restartBridge();
        }}
        onContinue={() => setSplashDone(true)}
      />
    );
  }

  // Rendering invariant: no verified bridge means no onboarding or workspace.
  if (!lifecycle.bridgeReady) {
    return (
      <KrythConnectionScreen
        state={lifecycle.state}
        checks={lifecycle.checks}
        error={lifecycle.error}
        onRetry={lifecycle.retry}
      />
    );
  }

  if (!onboarding.completed) {
    const total = ONBOARDING_STEPS.length;
    const selectedMeta = obProviders.find((item) => providerKey(item) === obProvider);
    const providerConfigured = obConnStatus === "connected";
    return (
      <OnboardingShell
        step={onboardingStep + 1}
        total={total}
        showBack={onboardingStep > 0}
        showNext={onboardingStep > 0 && onboardingStep < total - 1}
        onBack={() => goToOnboardingStep(onboardingStep - 1)}
        onNext={() => void handleObNext()}
        nextLabel="Continue"
        nextBusy={obValidating}
      >
        {obStepError && onboardingStep !== 1 ? (
          <div
            role="alert"
            className="mb-5 rounded-lg border border-[var(--status-error)]/25 bg-[var(--status-error)]/[0.06] px-3.5 py-2.5 text-[12px] text-[var(--status-error-text)]"
          >
            {obStepError}
          </div>
        ) : null}
        {onboardingStep === 0 ? (
          <WelcomeStep
            hasConfig={hasExistingConfig}
            onGetStarted={() => goToOnboardingStep(1)}
            onContinue={() => {
              const next: OnboardingState = {
                ...onboarding,
                completed: true,
                currentStep: null,
                workspaceConfigured: Boolean(cwd),
                modelConfigured: Boolean(provider && model),
                completedAt: new Date().toISOString(),
              };
              saveOnboardingState(next);
              setOnboarding(next);
              store.setOnboardingCompleted(true);
            }}
          />
        ) : null}
        {onboardingStep === 1 ? (
          <WorkspaceStep
            value={obWorkspace}
            onChange={(value) => {
              setObWorkspace(value);
              setObStepError(null);
            }}
            recent={recentWorkspaces}
            error={obStepError}
            onSkip={handleObSkipWorkspace}
          />
        ) : null}
        {onboardingStep === 2 ? (
          <ProviderStep
            providers={obProviders}
            selected={obProvider}
            onSelect={(id) => {
              if (id === obProvider) return;
              setObProvider(id);
              setObStepError(null);
              setObApiKey("");
            }}
            apiKey={obApiKey}
            onApiKey={(value) => {
              setObApiKey(value);
              setObStepError(null);
              if (value.trim() && obConnStatus === "connected") {
                setObConnStatus("idle");
                setObConnDetail(null);
              }
            }}
            baseUrl={obBaseUrl}
            onBaseUrl={(value) => {
              setObBaseUrl(value);
              if (obConnStatus === "connected") {
                setObConnStatus("idle");
                setObConnDetail(null);
              }
            }}
            model={obModel}
            onModel={setObModel}
            status={obConnStatus}
            error={obConnError}
            detail={obConnDetail}
            onTest={() => void handleObTestProvider()}
            onSkip={handleObSkipProvider}
            busy={obTesting}
          />
        ) : null}
        {onboardingStep === 3 ? (
          <PreferencesStep
            theme={obTheme}
            onTheme={(_value) => {
              const nextTheme: ThemeMode = "light";
              setObTheme(nextTheme);
              setThemeMode(nextTheme);
            }}
            startup={obStartup}
            onStartup={(value) => {
              setObStartup(value);
              saveStartupPreference(value);
            }}
          />
        ) : null}
        {onboardingStep === 4 ? (
          <VerificationStep
            workspace={obWorkspace.trim() || null}
            provider={obProvider || null}
            providerConfigured={providerConfigured}
            onFinish={handleObFinish}
          />
        ) : null}
      </OnboardingShell>
    );
  }

  if (!lifecycle.canRenderWorkspace) {
    return (
      <KrythConnectionScreen
        state={lifecycle.state}
        checks={lifecycle.checks}
        error={lifecycle.error}
        onRetry={lifecycle.retry}
      />
    );
  }

  return (
    <div className="flex h-screen w-screen min-h-0 min-w-0 flex-col overflow-hidden bg-[var(--bg-main)] text-[var(--text-primary)]">
      <KrythUpdateBanner updater={updater} />
      <div
        className="flex min-h-0 min-w-0 flex-1 overflow-hidden bg-[var(--bg-main)] text-[var(--text-primary)]"
        data-testid="kryth-desktop-root"
      >
      <KrythNavRail
        collapsed={sidebarCollapsed}
        width={sidebarWidth}
        onToggleCollapsed={() => setSidebarCollapsed((value) => !value)}
        view={view}
        setView={setView}
        pluginsTab={pluginsTab}
        setPluginsTab={setPluginsTab}
        onOpenSearch={handleOpenSearch}
        onNewTask={handleNewTask}
        onOpenExecution={handleOpenExecution}
      />
      <KrythPanelDivider
        active={sidebarDragging}
        label="Resize sidebar"
        testId="sidebar-resize-handle"
        valueMin={SIDEBAR_MIN_WIDTH}
        valueMax={SIDEBAR_MAX_WIDTH}
        valueNow={sidebarCollapsed ? SIDEBAR_COLLAPSED_WIDTH : sidebarWidth}
        onPointerDown={startSidebarDrag}
        onDoubleClick={resetSidebarWidth}
        onKeyDown={onSidebarDividerKeyDown}
      />

      <main className="relative flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">{renderMain()}</main>
      {sidebarDragging ? (
        <div
          aria-hidden="true"
          data-testid="kryth-resize-overlay"
          className="fixed inset-0 z-[9998] cursor-col-resize"
        />
      ) : null}
      </div>

      {!onboarding.tourCompleted && view === "guid" && !searchOpen ? (
        <KrythGuidedTour
          onComplete={() => {
            setOnboarding((prev) => {
              const next = { ...prev, tourCompleted: true };
              saveOnboardingState(next);
              return next;
            });
          }}
        />
      ) : null}

      {searchOpen ? (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center bg-black/25 px-4 pt-20 backdrop-blur-[1px]"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeSearch();
          }}
        >
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Search"
            className="w-full max-w-[680px] overflow-hidden rounded-[12px] border border-[var(--border-default)] bg-[var(--bg-panel)] shadow-[var(--shadow-popover)]"
            onMouseDown={(event) => event.stopPropagation()}
            onKeyDown={(event) => {
              if (event.key === "ArrowDown") {
                event.preventDefault();
                if (visibleSearchResults.length > 0) {
                  setSearchSelectedIndex((index) => (index + 1) % visibleSearchResults.length);
                }
              } else if (event.key === "ArrowUp") {
                event.preventDefault();
                if (visibleSearchResults.length > 0) {
                  setSearchSelectedIndex(
                    (index) => (index - 1 + visibleSearchResults.length) % visibleSearchResults.length,
                  );
                }
              } else if (event.key === "Enter") {
                event.preventDefault();
                activateSearchResult(searchSelectedIndex);
              }
            }}
          >
            <div className="flex items-center gap-2 border-b border-[var(--border-default)] px-3 py-2">
              <SearchIcon className="size-4 shrink-0 text-[var(--text-secondary)]" />
              <input
                ref={searchInputRef}
                autoFocus
                value={searchQuery}
                onChange={(event) => setSearchQuery(event.target.value)}
                placeholder="Search files, memory, chats and skills..."
                aria-label="Search"
                className="h-9 flex-1 bg-transparent text-[13px] text-[var(--text-primary)] outline-none placeholder:text-[var(--text-secondary)]"
              />
              <button
                type="button"
                onClick={closeSearch}
                className="rounded border border-[var(--border-default)] bg-[var(--bg-subtle)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                Esc
              </button>
            </div>
            <div className="flex items-center gap-1.5 border-b border-[var(--border-default)] px-3 py-2">
              {(["all", "files", "memory", "chats", "skills"] as const).map((scope) => (
                <button
                  key={scope}
                  type="button"
                  aria-pressed={searchScope === scope}
                  onClick={() => setSearchScope(scope)}
                  className={cn(
                    "rounded-[6px] px-2.5 py-1 text-[11.5px] font-medium transition-colors",
                    searchScope === scope
                      ? "bg-[var(--bg-selected)] text-[var(--kryth-brand)]"
                      : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                  )}
                >
                  {scope === "all" ? "All" : scope.charAt(0).toUpperCase() + scope.slice(1)}
                </button>
              ))}
            </div>
            <div className="max-h-[420px] overflow-y-auto p-2 space-y-3" role="list">
              {searchError ? (
                <div
                  role="alert"
                  className="mx-2 rounded-lg border border-[var(--status-error)]/30 bg-[var(--status-error)]/10 px-3 py-2 text-[11px] text-[var(--status-error-text)]"
                >
                  {searchError}
                </div>
              ) : null}
              {searchLoading ? (
                <div className="flex items-center gap-2 px-3 py-2 text-[12px] text-[var(--text-secondary)]">
                  <Loader2 className="size-3.5 animate-spin" /> Searching...
                </div>
              ) : visibleSearchResults.length === 0 ? (
                <div className="px-2 py-4 text-[12px] text-[var(--text-secondary)]">
                  {searchQuery.trim()
                    ? "No matches."
                    : "No recent items or quick actions available."}
                </div>
              ) : (
                (
                  [
                    ["action", "Quick actions"],
                    ["file", "Files"],
                    ["chat", "Chats"],
                    ["memory", "Memory"],
                    ["skill", "Skills"],
                  ] as const
                ).map(([groupType, label]) => {
                  const items = visibleSearchResults
                    .map((result, index) => ({ result, index }))
                    .filter(({ result }) => result.type === groupType);
                  if (items.length === 0) return null;
                  return (
                    <div
                      key={groupType}
                      role="group"
                      aria-label={label}
                      data-testid={`search-group-${groupType}`}
                    >
                      <div className="px-2 py-1 text-[10px] font-semibold  tracking-wide text-[var(--text-secondary)]">
                        {label} ({items.length})
                      </div>
                      <div className="space-y-0.5">
                        {items.slice(0, 8).map(({ result, index }) => (
                          <button
                            key={result.id}
                            type="button"
                            role="option"
                            aria-selected={searchSelectedIndex === index}
                            onMouseEnter={() => setSearchSelectedIndex(index)}
                            onClick={() => activateSearchResult(index)}
                            className={cn(
                              "flex w-full flex-col items-start rounded-lg px-3 py-1.5 text-left text-[12px]",
                              searchSelectedIndex === index
                                ? "bg-[var(--bg-selected)] text-[var(--text-primary)]"
                                : "text-[var(--text-primary)] hover:bg-[var(--bg-hover)]",
                            )}
                          >
                            <span className="line-clamp-1 w-full font-medium">
                              {(result.text || "").replace(/^\\\\\?\\/, "")}
                            </span>
                            {result.subtitle ? (
                              <span className="line-clamp-1 w-full text-[11px] text-[var(--text-secondary)]">
                                {result.subtitle.replace(/^\\\\\?\\/, "")}
                              </span>
                            ) : null}
                          </button>
                        ))}
                      </div>
                    </div>
                  );
                })
              )}
            </div>
            <div className="flex items-center justify-between border-t border-[var(--border-default)] px-4 py-2 text-[10px] text-[var(--text-secondary)]">
              <span>↑↓ Navigate · ↵ Open · Esc Close</span>
              <span>{visibleSearchResults.length} result{visibleSearchResults.length === 1 ? "" : "s"}</span>
            </div>
          </div>
        </div>
      ) : null}

      <React.Suspense fallback={null}>
        <KrythModals />
      </React.Suspense>
    </div>
  );
}

export default KrythApp;
