import * as React from "react";
import {
  ArrowLeft,
  ArrowRight,
  Crosshair,
  Globe,
  Loader2,
  Maximize2,
  MoreHorizontal,
  PanelRightClose,
  Play,
  Plus,
  RotateCw,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state-clean";
import { cn } from "@/lib/utils";
import { krythClient, isTauriEnvironment } from "@/services/krythClient";
import { useKrythStore, type BrowserElementAttachment } from "@/services/krythStore";
import { listen } from "@tauri-apps/api/event";
import {
  browserSurfaceRectsEqual,
  normalizeBrowserSurfaceRect,
  type BrowserSurfaceRect,
} from "@/services/browserLayout";
import { useBrowserOverlayGuard } from "@/services/useBrowserOverlayGuard";

interface BrowserTab {
  tab_id: string;
  title?: string;
  url?: string;
  active?: boolean;
  favicon?: string;
  isLoading?: boolean;
  canGoBack?: boolean;
  canGoForward?: boolean;
}

const MAX_PICKER_PAYLOAD_BYTES = 64 * 1024;

function asTab(value: unknown): BrowserTab | null {
  if (!value || typeof value !== "object") return null;
  const raw = value as Record<string, unknown>;
  const tabId =
    typeof raw.tabId === "string"
      ? raw.tabId
      : typeof raw.tab_id === "string"
        ? raw.tab_id
        : null;
  if (!tabId) return null;
  return {
    tab_id: tabId,
    title: typeof raw.title === "string" ? raw.title : undefined,
    url: typeof raw.url === "string" ? raw.url : undefined,
    active: typeof raw.active === "boolean" ? raw.active : undefined,
    favicon: typeof raw.favicon === "string" ? raw.favicon : undefined,
    isLoading:
      typeof raw.isLoading === "boolean"
        ? raw.isLoading
        : typeof raw.is_loading === "boolean"
          ? raw.is_loading
          : undefined,
    canGoBack:
      typeof raw.canGoBack === "boolean"
        ? raw.canGoBack
        : typeof raw.can_go_back === "boolean"
          ? raw.can_go_back
          : undefined,
    canGoForward:
      typeof raw.canGoForward === "boolean"
        ? raw.canGoForward
        : typeof raw.can_go_forward === "boolean"
          ? raw.can_go_forward
          : undefined,
  };
}

function asTabs(value: unknown): BrowserTab[] {
  if (!Array.isArray(value)) return [];
  return value.map(asTab).filter((tab): tab is BrowserTab => tab !== null);
}

function normalizeTarget(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "https://example.com";
  try {
    const url = new URL(trimmed);
    if (url.protocol === "http:" || url.protocol === "https:") return url.toString();
  } catch {
    // Not a URL - treat as search query.
  }
  if (/^[a-z0-9.-]+\.[a-z]{2,}(:\d+)?(\/[^\s]*)?$/i.test(trimmed)) {
    return `https://${trimmed}`;
  }
  return `https://duckduckgo.com/?q=${encodeURIComponent(trimmed)}`;
}

function tabTitle(tab: BrowserTab): string {
  const title = (tab.title || "").trim();
  if (title && !/^[0-9a-f]{32}$/i.test(title)) return title;
  if (tab.url && tab.url !== "about:blank") return tab.url;
  return "New tab";
}

function TabFavicon({ tab }: { tab: BrowserTab }) {
  const [failed, setFailed] = React.useState(false);
  const src = React.useMemo(() => {
    if (tab.favicon && /^(https?:|data:)/i.test(tab.favicon)) return tab.favicon;
    try {
      const url = new URL(tab.url || "");
      if (url.protocol === "http:" || url.protocol === "https:") {
        return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(url.hostname)}&sz=32`;
      }
    } catch {
      // ignore invalid URL
    }
    return null;
  }, [tab.favicon, tab.url]);

  React.useEffect(() => {
    setFailed(false);
  }, [src]);

  if (!src || failed) {
    return <Globe className="size-3.5 shrink-0 text-[var(--text-secondary)]" />;
  }
  return (
    <img
      src={src}
      alt=""
      className="size-3.5 shrink-0 rounded-sm object-cover"
      onError={() => setFailed(true)}
    />
  );
}

function validatePickerEnvelope(
  raw: unknown,
  expectedSessionId: string | null,
  expectedTabId: string | null,
): { ok: true; attachment: BrowserElementAttachment } | { ok: false; error: string } {
  if (!raw || typeof raw !== "object") {
    return { ok: false, error: "Ask KRYTH returned an empty element selection." };
  }
  let serializedLength = 0;
  try {
    serializedLength = JSON.stringify(raw).length;
  } catch {
    return { ok: false, error: "Ask KRYTH returned an element payload that cannot be serialized." };
  }
  if (serializedLength > MAX_PICKER_PAYLOAD_BYTES) {
    return { ok: false, error: "The selected element payload is too large to attach." };
  }
  const envelope = raw as Record<string, unknown>;
  if (envelope.type !== "kryth:browser-element-selected") {
    return { ok: false, error: "Unsupported Ask KRYTH message type." };
  }
  if (envelope.version !== 1) {
    return { ok: false, error: "Unsupported Ask KRYTH message version." };
  }
  const browserSessionId = envelope.browserSessionId;
  const tabId = envelope.tabId;
  if (typeof browserSessionId !== "string" || !browserSessionId) {
    return { ok: false, error: "Ask KRYTH message is missing the browser session id." };
  }
  if (typeof tabId !== "string" || !tabId) {
    return { ok: false, error: "Ask KRYTH message is missing the tab id." };
  }
  if (expectedSessionId && browserSessionId !== expectedSessionId) {
    return { ok: false, error: "Ask KRYTH message came from a different browser session." };
  }
  if (expectedTabId && tabId !== expectedTabId) {
    return { ok: false, error: "Ask KRYTH message came from a different tab." };
  }
  const payload = envelope.payload;
  if (!payload || typeof payload !== "object") {
    return { ok: false, error: "Ask KRYTH message is missing the element payload." };
  }
  const p = payload as Record<string, unknown>;
  if (p.type !== "browser_element") {
    return { ok: false, error: "Ask KRYTH payload is not a browser_element." };
  }
  const id = typeof p.id === "string" ? p.id.trim() : "";
  const selector = typeof p.selector === "string" ? p.selector.trim() : "";
  const tagName = typeof p.tagName === "string" ? p.tagName.trim() : typeof p.tag === "string" ? p.tag.trim() : "";
  const comment = typeof p.comment === "string" ? p.comment.trim() : "";
  if (!id) return { ok: false, error: "Ask KRYTH payload is missing the element id." };
  if (!selector) return { ok: false, error: "Ask KRYTH payload is missing the selector." };
  if (!tagName) return { ok: false, error: "Ask KRYTH payload is missing the tag name." };
  if (!comment) return { ok: false, error: "Ask KRYTH payload is missing the comment." };

  const rawRect = (p.rect ?? p.bounds) as Record<string, unknown> | undefined;
  const rectSource = rawRect && typeof rawRect === "object" ? rawRect : {};
  const num = (key: string, fallbackKey?: string): number => {
    const value = rectSource[key] ?? (fallbackKey ? rectSource[fallbackKey] : undefined);
    return typeof value === "number" && Number.isFinite(value) ? value : 0;
  };
  const rect = {
    top: num("top", "y"),
    left: num("left", "x"),
    width: num("width"),
    height: num("height"),
  };
  const bounds = {
    top: rect.top,
    left: rect.left,
    width: rect.width,
    height: rect.height,
    x: rect.left,
    y: rect.top,
    bottom: rect.top + rect.height,
    right: rect.left + rect.width,
  };
  const attrsOut: Record<string, string> = {};
  if (p.attributes && typeof p.attributes === "object") {
    for (const [key, value] of Object.entries(p.attributes as Record<string, unknown>)) {
      if (typeof value === "string") attrsOut[key] = value.slice(0, 240);
    }
  }
  const role = typeof p.role === "string" ? p.role : null;
  const text = typeof p.text === "string" ? p.text.slice(0, 400) : null;
  const accessibleName = typeof p.accessible_name === "string" ? p.accessible_name.slice(0, 240) : null;
  const url = typeof p.url === "string" ? p.url : null;
  const pageTitle = typeof p.pageTitle === "string" ? p.pageTitle : undefined;
  const outerHTML = typeof p.outerHTML === "string" ? p.outerHTML.slice(0, 2000) : undefined;
  const idAttribute = typeof p.idAttribute === "string" ? p.idAttribute : undefined;
  const className = typeof p.className === "string" ? p.className.slice(0, 240) : undefined;
  const createdAt =
    typeof p.createdAt === "number" && Number.isFinite(p.createdAt) ? p.createdAt : Date.now();

  return {
    ok: true,
    attachment: {
      type: "browser_element",
      id,
      ref: typeof p.ref === "string" ? p.ref : null,
      selector,
      tag: tagName,
      role,
      text,
      accessible_name: accessibleName,
      bounds,
      url,
      attributes: attrsOut,
      tabId,
      browserSessionId,
      comment,
      idAttribute,
      className,
      pageTitle,
      outerHTML,
      rect,
      createdAt,
    },
  };
}

export function KrythManagedBrowser({
  active,
  modalOpen,
  onClosePanel,
}: {
  active: boolean;
  modalOpen: boolean;
  onClosePanel?: () => void;
}) {
  const devMode = useKrythStore((state) => state.devMode);
  const workspaceName = useKrythStore((state) => state.workspaceName);
  const addElementAttachment = useKrythStore((state) => state.addElementAttachment);
  const agentRunning = useKrythStore((state) => state.agentRunning);
  const browserActionActive = useKrythStore((state) =>
    state.browserActions.some((action) => action.status === "pending"),
  );

  const [urlInput, setUrlInput] = React.useState("");
  const [tabs, setTabs] = React.useState<BrowserTab[]>([]);
  const [activeTabId, setActiveTabId] = React.useState<string | null>(null);
  const [browserId, setBrowserId] = React.useState<string | null>(null);
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [started, setStarted] = React.useState(false);
  const [inspectMode, setInspectMode] = React.useState(false);
  const [pageTitle, setPageTitle] = React.useState("");
  const [cdpEndpoint, setCdpEndpoint] = React.useState<string | null>(null);
  const [overflowOpen, setOverflowOpen] = React.useState(false);
  const [pickerRestartTick, setPickerRestartTick] = React.useState(0);
  const [pickerRetryAvailable, setPickerRetryAvailable] = React.useState(false);

  const surfaceRef = React.useRef<HTMLDivElement | null>(null);
  const toolbarRef = React.useRef<HTMLDivElement | null>(null);
  const tabBarRef = React.useRef<HTMLDivElement | null>(null);
  const urlInputRef = React.useRef<HTMLInputElement | null>(null);
  const overflowRef = React.useRef<HTMLDivElement | null>(null);
  const lastRectRef = React.useRef({ x: 0, y: 0, width: 0, height: 0 });
  const browserIdRef = React.useRef<string | null>(null);
  const activeTabIdRef = React.useRef<string | null>(null);
  const inspectModeRef = React.useRef(false);
  const urlFocusedRef = React.useRef(false);
  const startingRef = React.useRef(false);
  const surfaceFrameRef = React.useRef<number | null>(null);
  const lastReportedRectRef = React.useRef<BrowserSurfaceRect | null>(null);
  const lastReportedVisibilityRef = React.useRef<boolean | null>(null);
  const surfaceSendingRef = React.useRef(false);
  const pendingSurfaceRef = React.useRef<{ rect: BrowserSurfaceRect; visible: boolean; force: boolean } | null>(null);
  const pendingSurfaceForceRef = React.useRef(false);
  const acceptedPickerIdsRef = React.useRef<Set<string>>(new Set());
  const pendingPickerRef = React.useRef<unknown>(null);
  const [compactToolbar, setCompactToolbar] = React.useState(false);
  const { blocked: overlayBlocked } = useBrowserOverlayGuard();

  React.useEffect(() => {
    browserIdRef.current = browserId;
  }, [browserId]);
  React.useEffect(() => {
    activeTabIdRef.current = activeTabId;
  }, [activeTabId]);
  React.useEffect(() => {
    inspectModeRef.current = inspectMode;
  }, [inspectMode]);

  React.useEffect(() => {
    if (!activeTabId) return;
    const activeElement = Array.from(tabBarRef.current?.querySelectorAll<HTMLElement>("[data-tab-id]") ?? [])
      .find((element) => element.dataset.tabId === activeTabId);
    activeElement?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [activeTabId, tabs.length]);

  React.useEffect(() => {
    if (!overflowOpen) return;
    const onDown = (event: MouseEvent) => {
      if (overflowRef.current && !overflowRef.current.contains(event.target as Node)) {
        setOverflowOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOverflowOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [overflowOpen]);

  const call = React.useCallback(async (action: string, params: Record<string, unknown> = {}) => {
    const res = await krythClient.browserAction(action, params);
    if (!res.ok) throw new Error(res.message || "Browser action failed");
    const data = (res.data ?? {}) as Record<string, unknown>;
    const result = (data.result ?? data) as Record<string, unknown>;
    return { envelope: data, result };
  }, []);

  const syncTabs = React.useCallback(async (bid?: string | null) => {
    const id = bid ?? browserIdRef.current;
    if (!id) return;
    try {
      const list = await krythClient.browserListTabs(id);
      const nextTabs = asTabs(list);
      setTabs(nextTabs);
      const activeTab = nextTabs.find((tab) => tab.active) ?? null;
      const activeId = activeTab?.tab_id ?? null;
      setActiveTabId(activeId);
      activeTabIdRef.current = activeId;
      if (!urlFocusedRef.current) setUrlInput(activeTab?.url ?? "");
      setPageTitle(activeTab?.title ?? "");
      setLoading(!!activeTab?.isLoading);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  const startBrowser = React.useCallback(async (): Promise<string | null> => {
    if (startingRef.current) return browserIdRef.current;
    if (browserIdRef.current && started) return browserIdRef.current;
    if (!isTauriEnvironment()) {
      setError("The managed browser is only available in the KRYTH desktop app.");
      return null;
    }
    startingRef.current = true;
    setBusy("start");
    setError(null);
    setLoading(true);
    try {
      const bid = await krythClient.browserCreate({ headless: false, cdpPort: 9222 });
      browserIdRef.current = bid;
      setBrowserId(bid);
      setStarted(true);
      const cdpWsUrl = await krythClient.browserGetCdpEndpoint(bid);
      if (cdpWsUrl) {
        setCdpEndpoint(cdpWsUrl);
        void call("start", { cdp_ws_url: cdpWsUrl }).catch(() => {});
      }
      let list = asTabs(await krythClient.browserListTabs(bid));
      if (list.length === 0) {
        const tab = await krythClient.browserNewTab(bid, "https://example.com");
        list = [asTab(tab) ?? { tab_id: tab.tabId, url: tab.url, title: tab.title, active: true }];
      }
      setTabs(list);
      const activeTab = list.find((tab) => tab.active) ?? list[0] ?? null;
      if (activeTab) {
        activeTabIdRef.current = activeTab.tab_id;
        setActiveTabId(activeTab.tab_id);
        if (!urlFocusedRef.current) setUrlInput(activeTab.url ?? "");
        setPageTitle(activeTab.title ?? "");
      }
      return bid;
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setStarted(false);
      browserIdRef.current = null;
      setBrowserId(null);
      return null;
    } finally {
      startingRef.current = false;
      setLoading(false);
      setBusy(null);
    }
  }, [call, started]);

  const openOrNavigate = React.useCallback(async (rawUrl?: string) => {
    const targetUrl = normalizeTarget(rawUrl ?? (urlInput || "https://example.com"));
    if (!urlFocusedRef.current) setUrlInput(targetUrl);
    setBusy("navigate");
    setError(null);
    setLoading(true);
    try {
      const bid = browserIdRef.current && started ? browserIdRef.current : await startBrowser();
      if (!bid) return;
      if (activeTabIdRef.current) {
        await krythClient.browserNavigate({ browserId: bid, tabId: activeTabIdRef.current, url: targetUrl });
      } else {
        const tab = await krythClient.browserNewTab(bid, targetUrl);
        const normalized = asTab(tab);
        if (normalized) {
          activeTabIdRef.current = normalized.tab_id;
          setActiveTabId(normalized.tab_id);
        }
      }
      await syncTabs(bid);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setLoading(false);
    } finally {
      setBusy(null);
    }
  }, [urlInput, started, startBrowser, syncTabs]);

  const stopLoading = React.useCallback(async () => {
    const bid = browserIdRef.current;
    if (!bid) return;
    setBusy("stop");
    try {
      await krythClient.browserStop(bid, activeTabIdRef.current);
      setLoading(false);
    } catch {
      // Stop is best-effort
    } finally {
      setBusy(null);
    }
  }, []);

  const switchTab = React.useCallback(async (tabId: string) => {
    const bid = browserIdRef.current;
    if (!bid) return;
    setBusy("switch");
    setError(null);
    setLoading(true);
    try {
      await krythClient.browserSwitchTab(bid, tabId);
      activeTabIdRef.current = tabId;
      setActiveTabId(tabId);
      setStarted(true);
      void call("switch_tab", { tab_id: tabId }).catch(() => {});
      await syncTabs(bid);
      // Verify tab sync: ensure React's activeTabId matches Rust's active_target
      const tabsAfterSync = await krythClient.browserListTabs(bid);
      const rustActiveTab = tabsAfterSync.find((t) => t.active);
      if (rustActiveTab && rustActiveTab.tabId !== tabId) {
        console.warn("[KrythManagedBrowser] Tab sync mismatch after switchTab:", {
          reactActive: tabId,
          rustActive: rustActiveTab.tabId,
        });
        activeTabIdRef.current = rustActiveTab.tabId;
        setActiveTabId(rustActiveTab.tabId);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
      setBusy(null);
    }
  }, [syncTabs, call]);

  const closeTab = React.useCallback(async (tabId: string) => {
    const bid = browserIdRef.current;
    if (!bid) return;
    setBusy("close");
    setError(null);
    if (activeTabIdRef.current === tabId) {
      setLoading(false);
    }
    try {
      // Rust owns neighbor selection and last-tab recovery; refresh from the
      // authoritative snapshot after the close completes.
      await krythClient.browserCloseTab(bid, tabId);
      await syncTabs(bid);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }, [syncTabs]);

  const newTab = React.useCallback(async () => {
    if (busy !== null) return;
    setBusy("new_tab");
    setError(null);
    setLoading(true);
    try {
      const bid = browserIdRef.current && started ? browserIdRef.current : await startBrowser();
      if (!bid) return;
      const tab = await krythClient.browserNewTab(bid, "about:blank");
      const normalized = asTab(tab);
      if (normalized) {
        activeTabIdRef.current = normalized.tab_id;
        setActiveTabId(normalized.tab_id);
        setTabs((prev) => [...prev.filter((t) => t.tab_id !== normalized.tab_id), normalized]);
      }
      setStarted(true);
      await syncTabs(bid);
      // Verify tab sync after new tab creation
      const tabsAfterSync = await krythClient.browserListTabs(bid);
      const rustActiveTab = tabsAfterSync.find((t) => t.active);
      if (rustActiveTab && normalized && rustActiveTab.tabId !== normalized.tab_id) {
        console.warn("[KrythManagedBrowser] Tab sync mismatch after newTab:", {
          reactActive: normalized.tab_id,
          rustActive: rustActiveTab.tabId,
        });
        activeTabIdRef.current = rustActiveTab.tabId;
        setActiveTabId(rustActiveTab.tabId);
      }
      if (!tab || (tab.url ?? "") === "about:blank" || !tab.url) {
        setUrlInput("");
        window.requestAnimationFrame(() => {
          urlInputRef.current?.focus();
        });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
      setBusy(null);
    }
  }, [started, startBrowser, syncTabs, busy]);

  const navigateHistory = React.useCallback(async (kind: "back" | "forward" | "reload") => {
    const bid = browserIdRef.current;
    if (!bid) return;
    setBusy(kind);
    setError(null);
    try {
      if (kind === "back") await krythClient.browserBack(bid, activeTabIdRef.current);
      else if (kind === "forward") await krythClient.browserForward(bid, activeTabIdRef.current);
      else {
        setLoading(true);
        await krythClient.browserReload(bid, activeTabIdRef.current);
      }
      await syncTabs(bid);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }, [syncTabs]);

  const runAction = React.useCallback(async (action: string, params: Record<string, unknown> = {}) => {
    if (!activeTabId || !started) return;
    setBusy(action);
    setError(null);
    try {
      await call(action, { tab_id: activeTabId, ...params });
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  }, [activeTabId, call, started]);

  const sendSurface = React.useCallback(
    (rect: BrowserSurfaceRect, visible: boolean, force: boolean) => {
      const dispatch = (rawRect: BrowserSurfaceRect, nextVisible: boolean, nextForce: boolean) => {
        const bid = browserIdRef.current;
        if (!bid || !isTauriEnvironment()) return;
        // Never ship a zero-size rect to Rust: the hide path still needs a
        // valid (1x1 minimum) bounds call so the WebView2 cannot linger at a
        // stale large rect while hidden.
        const nextRect =
          rawRect.width >= 1 && rawRect.height >= 1
            ? rawRect
            : { x: rawRect.x, y: rawRect.y, width: 1, height: 1 };
        if (surfaceSendingRef.current) {
          const queued = pendingSurfaceRef.current;
          pendingSurfaceRef.current = {
            rect: nextRect,
            visible: nextVisible,
            force: nextForce || Boolean(queued?.force),
          };
          return;
        }
        surfaceSendingRef.current = true;
        void krythClient
          .browserSetSurface({ browserId: bid, rect: nextRect, visible: nextVisible, force: nextForce, scale: window.devicePixelRatio })
          .catch(() => {})
          .finally(() => {
            surfaceSendingRef.current = false;
            const pending = pendingSurfaceRef.current;
            pendingSurfaceRef.current = null;
            if (pending) dispatch(pending.rect, pending.visible, pending.force);
          });
      };
      dispatch(rect, visible, force);
    },
    [],
  );

  const reportSurface = React.useCallback(
    (force = false) => {
      if (!isTauriEnvironment()) return;
      const bid = browserIdRef.current;
      const el = surfaceRef.current;
      if (!bid || !el) return;
      const rect = el.getBoundingClientRect();
      const normalized = normalizeBrowserSurfaceRect({
        x: rect.left,
        y: rect.top,
        width: rect.width,
        height: rect.height,
      });
      setCompactToolbar((current) => {
        const next = normalized.width > 0 && normalized.width < 520;
        return current === next ? current : next;
      });
      lastRectRef.current = normalized;
      // A collapsed (zero-size) surface must never be shown: even at a 1x1
      // fallback bounds it could peek over adjacent panels. Treat it as
      // hidden and let Rust park the WebView2 at minimal bounds.
      const collapsed = normalized.width < 1 || normalized.height < 1;
      const visible = active && !modalOpen && !overlayBlocked && !collapsed;
      const outgoing: BrowserSurfaceRect = collapsed
        ? { x: normalized.x, y: normalized.y, width: 1, height: 1 }
        : normalized;
      if (
        !force &&
        lastReportedRectRef.current &&
        browserSurfaceRectsEqual(lastReportedRectRef.current, outgoing) &&
        lastReportedVisibilityRef.current === visible
      ) {
        return;
      }
      lastReportedRectRef.current = outgoing;
      lastReportedVisibilityRef.current = visible;
      sendSurface(outgoing, visible, force);
    },
    [active, modalOpen, overlayBlocked, sendSurface],
  );

  const scheduleSurfaceReport = React.useCallback(
    (force = false) => {
      if (force) pendingSurfaceForceRef.current = true;
      if (surfaceFrameRef.current !== null) return;
      surfaceFrameRef.current = window.requestAnimationFrame(() => {
        surfaceFrameRef.current = null;
        const mustForce = pendingSurfaceForceRef.current;
        pendingSurfaceForceRef.current = false;
        reportSurface(mustForce);
      });
    },
    [reportSurface],
  );

  React.useEffect(() => {
    if (!started || !browserId) return;
    scheduleSurfaceReport();
    const observer =
      typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => scheduleSurfaceReport()) : null;
    if (observer && surfaceRef.current) {
      // Observe only the dedicated viewport wrapper that sits strictly below
      // the tab bar + toolbar, so the native surface tracks the real render
      // area instead of the outer browser panel container.
      observer.observe(surfaceRef.current);
    }
    const onResize = () => scheduleSurfaceReport();
    const onMove = () => scheduleSurfaceReport();
    const onVisibility = () => scheduleSurfaceReport();
    const onLayoutResizeEnd = () => scheduleSurfaceReport(true);
    window.addEventListener("resize", onResize);
    window.addEventListener("move", onMove);
    window.addEventListener("kryth:layout-resize-end", onLayoutResizeEnd);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", onResize);
      window.removeEventListener("move", onMove);
      window.removeEventListener("kryth:layout-resize-end", onLayoutResizeEnd);
      document.removeEventListener("visibilitychange", onVisibility);
      if (surfaceFrameRef.current !== null) {
        window.cancelAnimationFrame(surfaceFrameRef.current);
        surfaceFrameRef.current = null;
      }
    };
  }, [started, browserId, scheduleSurfaceReport]);

  React.useEffect(() => {
    return () => {
      pendingSurfaceRef.current = null;
      if (!isTauriEnvironment()) return;
      sendSurface(lastRectRef.current, false, true);
    };
  }, [sendSurface]);

  React.useEffect(() => {
    if (!active || modalOpen || started) return;
    void startBrowser();
  }, [active, modalOpen, started, startBrowser]);

  // Single normalized tab-state channel: Rust owns tab ids, active tab,
  // URL/title, loading and back/forward availability.
  React.useEffect(() => {
    if (!isTauriEnvironment()) return;
    let unlisten: (() => void) | undefined;
    void (async () => {
      unlisten = await listen<{
        version?: number;
        browserSessionId?: string;
        activeTabId?: string | null;
        activeGeneration?: number;
        tabs?: Array<{
          id: string;
          url?: string;
          title?: string;
          favicon?: string | null;
          isActive?: boolean;
          isLoading?: boolean;
          canGoBack?: boolean;
          canGoForward?: boolean;
        }>;
      }>("browser:tabs-updated", (event) => {
        const payload = event.payload;
        if (!payload || payload.version !== 1) return;
        const currentBrowserId = browserIdRef.current;
        // Reject stale events from a destroyed/recreated browser session.
        if (!currentBrowserId || payload.browserSessionId !== currentBrowserId) return;
        const nextTabs: BrowserTab[] = (payload.tabs ?? [])
          .filter((tab) => tab && typeof tab.id === "string" && tab.id)
          .map((tab) => ({
            tab_id: tab.id,
            url: typeof tab.url === "string" ? tab.url : "",
            title: typeof tab.title === "string" ? tab.title : "",
            favicon: typeof tab.favicon === "string" ? tab.favicon : undefined,
            active: !!tab.isActive,
            isLoading: !!tab.isLoading,
            canGoBack: !!tab.canGoBack,
            canGoForward: !!tab.canGoForward,
          }));
        const nextActiveId =
          typeof payload.activeTabId === "string" && payload.activeTabId
            ? payload.activeTabId
            : null;
        setTabs(nextTabs);
        setStarted(true);
        activeTabIdRef.current = nextActiveId;
        setActiveTabId(nextActiveId);
        useKrythStore.setState({
          browserTabs: nextTabs.map((tab) => ({
            tab_id: tab.tab_id,
            url: tab.url ?? "",
            title: tab.title ?? "",
            incognito: false,
            active: !!tab.active,
          })),
          activeBrowserTabId: nextActiveId,
        });
        void krythClient
          .send("browser:tabs-updated", {
            tabs: nextTabs.map((tab) => ({
              tab_id: tab.tab_id,
              id: tab.tab_id,
              url: tab.url ?? "",
              title: tab.title ?? "",
              active: !!tab.active,
            })),
            active_tab_id: nextActiveId,
            active_generation:
              typeof payload.activeGeneration === "number"
                ? payload.activeGeneration
                : undefined,
          })
          .catch(() => undefined);
        const activeTab = nextTabs.find((tab) => tab.tab_id === nextActiveId) ?? null;
        if (!urlFocusedRef.current) setUrlInput(activeTab?.url ?? "");
        setPageTitle(activeTab?.title ?? "");
        setLoading(!!activeTab?.isLoading);
      });
    })();
    return () => unlisten?.();
  }, []);

  // Switching tabs re-applies the current native viewport bounds so the
  // selected WebView2 is never shown with stale geometry.
  React.useEffect(() => {
    if (!started || !browserId || !activeTabId) return;
    scheduleSurfaceReport(true);
  }, [activeTabId, started, browserId, scheduleSurfaceReport]);

  // Clear the loading indicator once the active tab finishes loading, and
  // re-arm Ask KRYTH after a navigation or reload replaced the page document.
  React.useEffect(() => {
    if (!isTauriEnvironment()) return;
    let unlisten: (() => void) | undefined;
    void (async () => {
      unlisten = await listen<{
        browserId?: string;
        targetId?: string;
        target_id?: string;
      }>("browser://loaded", (event) => {
        const payload = event.payload;
        if (!payload) return;
        const targetId = payload.targetId ?? payload.target_id;
        if (!targetId || targetId === activeTabIdRef.current) {
          setLoading(false);
          if (inspectModeRef.current) {
            setPickerRestartTick((value) => value + 1);
          }
        }
      });
    })();
    return () => unlisten?.();
  }, []);

  // Ask KRYTH: native WebView2 DOM picker. The injected controller lives in
  // the active page, and its awaited promise returns the selection envelope
  // through the Rust command (one validated transport path).
  React.useEffect(() => {
    if (!inspectMode) return;
    if (!started || !browserId || !activeTabId) {
      setInspectMode(false);
      return;
    }
    // Pause autonomous virtual-cursor & CDP input actions while the user owns
    // interaction via the Ask KRYTH element picker; always restore on cleanup.
    let cancelled = false;
    void krythClient.browserSetInteractionOwner(browserId, activeTabId, "user").catch(() => undefined);
    const run = async () => {
      try {
        const raw = await krythClient.browserPickerStart(browserId, activeTabId);
        if (cancelled) return;
        if (raw === null || raw === undefined) {
          // User cancelled (Escape). Keep inspect mode active and re-arm so
          // they can pick again without toggling off and on.
          setPickerRestartTick((value) => value + 1);
          return;
        }
        const result = validatePickerEnvelope(raw, browserId, activeTabId);
        if (!result.ok) {
          pendingPickerRef.current = raw;
          setPickerRetryAvailable(true);
          setError(result.error);
          return;
        }
        const attachmentId = result.attachment.id || "";
        if (attachmentId && acceptedPickerIdsRef.current.has(attachmentId)) {
          pendingPickerRef.current = raw;
          setPickerRetryAvailable(true);
          setError("This element selection was already attached.");
          return;
        }
        addElementAttachment(result.attachment);
        if (attachmentId) acceptedPickerIdsRef.current.add(attachmentId);
        pendingPickerRef.current = null;
        setPickerRetryAvailable(false);
        setError(null);
        // Keep Ask KRYTH active and re-arm the picker so the user can select
        // another element without toggling off and on.
        setPickerRestartTick((value) => value + 1);
        window.dispatchEvent(new CustomEvent("kryth:focus-composer"));
      } catch (err) {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : String(err);
        // Hard navigation destroys the execution context of the pending
        // promise. Keep Ask KRYTH armed; browser://loaded re-runs this effect.
        if (/execution context|destroyed|navigat|target closed|session|no browser tab/i.test(message)) {
          return;
        }
        setError(message);
        return;
      }
    };
    void run();
    return () => {
      cancelled = true;
      void krythClient.browserPickerCancel(browserId, activeTabId).catch(() => false);
      void krythClient.browserSetInteractionOwner(browserId, activeTabId, "agent").catch(() => undefined);
    };
  }, [inspectMode, started, browserId, activeTabId, pickerRestartTick, addElementAttachment]);

  const retryPickerAttach = React.useCallback(() => {
    const raw = pendingPickerRef.current;
    if (!raw || !browserId || !activeTabId) {
      setPickerRetryAvailable(false);
      return;
    }
    const result = validatePickerEnvelope(raw, browserId, activeTabId);
    if (!result.ok) {
      setError(result.error);
      return;
    }
    const attachmentId = result.attachment.id || "";
    if (attachmentId && acceptedPickerIdsRef.current.has(attachmentId)) {
      setError("This element selection was already attached.");
      return;
    }
    addElementAttachment(result.attachment);
    if (attachmentId) acceptedPickerIdsRef.current.add(attachmentId);
    pendingPickerRef.current = null;
    setPickerRetryAvailable(false);
    setError(null);
    window.dispatchEvent(new CustomEvent("kryth:focus-composer"));
  }, [browserId, activeTabId, addElementAttachment]);

  const activeTab = tabs.find((tab) => tab.tab_id === activeTabId) ?? null;
  const canInteract = started && !!activeTabId;
  const askKrythLabel = inspectMode ? "Exit Ask KRYTH" : "Ask KRYTH";

  return (
    <div
      className="flex h-full min-h-0 min-w-0 flex-col overflow-hidden bg-[var(--bg-main)]"
      data-testid="kryth-managed-browser"
    >
      {/* Top tab bar: workspace label, tab pills, expand + collapse */}
      <div
        className="flex h-10 shrink-0 items-center gap-1.5 overflow-hidden border-b border-[var(--border-default)] bg-[var(--bg-panel)] px-2"
        data-testid="browser-tab-bar"
      >
        <span
          className="max-w-[110px] shrink-0 truncate text-[11px] font-semibold text-[var(--text-primary)]"
          title={workspaceName || "KRYTH"}
        >
          {workspaceName || "KRYTH"}
        </span>
        <span className="h-4 w-px shrink-0 bg-[var(--border-default)]" aria-hidden="true" />
        <div
          ref={tabBarRef}
          className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
        >
          {!started ? (
            <div className="flex min-w-0 items-center gap-1.5 text-[11px] text-[var(--text-secondary)]">
              <span className="size-1.5 shrink-0 rounded-full bg-[var(--border-strong)]" />
              <span className="truncate">Browser not started</span>
            </div>
          ) : (
            <>
              {tabs.map((tab) => {
                const isActiveTab = tab.tab_id === activeTabId;
                const label = tabTitle(tab);
                return (
                  <div
                    key={tab.tab_id}
                    data-tab-id={tab.tab_id}
                    className={cn(
                      "group flex h-7 max-w-[180px] min-w-[64px] shrink-0 items-center gap-0.5 rounded-[6px] border px-1 transition-colors",
                      isActiveTab
                        ? "border-[var(--border-default)] bg-[var(--bg-selected)] text-[var(--text-primary)]"
                        : "border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => void switchTab(tab.tab_id)}
                      disabled={!canInteract}
                      className={cn(
                        "inline-flex h-full min-w-0 flex-1 items-center gap-1.5 rounded-md pl-1 text-[11px] font-medium transition-colors",
                        isActiveTab ? "text-[var(--text-primary)]" : "text-[var(--text-secondary)] group-hover:text-[var(--text-primary)]",
                        !canInteract && "cursor-not-allowed opacity-50",
                      )}
                      data-testid={isActiveTab ? "tab-live-browser" : `tab-browser-${tab.tab_id}`}
                      title={label}
                      aria-label={label}
                    >
                      <TabFavicon tab={tab} />
                      <span className="min-w-0 flex-1 truncate text-left">{label}</span>
                    </button>
                    <button
                      type="button"
                      className="flex size-5 shrink-0 items-center justify-center rounded-md text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-panel)] hover:text-[var(--text-primary)]"
                      aria-label={`Close ${label}`}
                      title={`Close ${label}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        void closeTab(tab.tab_id);
                      }}
                    >
                      <X className="size-3" />
                    </button>
                  </div>
                );
              })}
              {tabs.length === 0 ? (
                <span className="truncate px-1.5 text-[11px] text-[var(--text-secondary)]">No tabs open</span>
              ) : null}
              <button
                type="button"
                onClick={() => void newTab()}
                disabled={busy !== null}
                className="t-press flex size-7 shrink-0 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:opacity-40"
                title="New tab"
                aria-label="New tab"
                data-testid="browser-new-tab"
              >
                <Plus className="size-3.5" />
              </button>
            </>
          )}
        </div>
        <button
          type="button"
          onClick={() => window.dispatchEvent(new Event("kryth:toggle-right-panel-expand"))}
          className="t-press flex size-7 shrink-0 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          title="Expand browser"
          aria-label="Expand browser"
          data-testid="browser-expand"
        >
          <Maximize2 className="size-3.5" />
        </button>
        <button
          type="button"
          onClick={() => {
            if (onClosePanel) onClosePanel();
            else window.dispatchEvent(new Event("kryth:close-right-panel"));
          }}
          className="t-press flex size-7 shrink-0 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          title="Collapse browser panel"
          aria-label="Collapse browser panel"
          data-testid="browser-collapse"
        >
          <PanelRightClose className="size-4" />
        </button>
      </div>

      {/* Navigation toolbar: back, forward, reload, Ask KRYTH, URL, overflow */}
      <div
        ref={toolbarRef}
        className={cn(
          "flex h-10 shrink-0 items-center gap-1 border-b border-[var(--border-default)] bg-[var(--bg-panel)] px-2",
          compactToolbar && "gap-0.5 px-1.5",
        )}
        data-testid="browser-toolbar"
      >
        {!started ? (
          <Button size="sm" onClick={() => void startBrowser()} disabled={busy !== null} className="flex items-center gap-1.5">
            <Play className="size-3.5" />
            <span>Start Browser</span>
          </Button>
        ) : (
          <>
            <button
              type="button"
              onClick={() => void navigateHistory("back")}
              disabled={!canInteract || busy !== null || !(activeTab?.canGoBack ?? false)}
              className="t-press flex size-7 shrink-0 items-center justify-center rounded-md text-[var(--text-primary)]/75 hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:pointer-events-none disabled:opacity-30"
              title="Back"
              aria-label="Back"
            >
              <ArrowLeft className="size-3.5" />
            </button>
            <button
              type="button"
              onClick={() => void navigateHistory("forward")}
              disabled={!canInteract || busy !== null || !(activeTab?.canGoForward ?? false)}
              className="t-press flex size-7 shrink-0 items-center justify-center rounded-md text-[var(--text-primary)]/75 hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:pointer-events-none disabled:opacity-30"
              title="Forward"
              aria-label="Forward"
            >
              <ArrowRight className="size-3.5" />
            </button>
            <button
              type="button"
              onClick={() => void navigateHistory("reload")}
              disabled={!canInteract || busy !== null}
              className="t-press flex size-7 shrink-0 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)] disabled:pointer-events-none disabled:opacity-35"
              title="Reload"
              aria-label="Reload"
            >
              {loading ? <Loader2 className="size-3.5 animate-spin" /> : <RotateCw className="size-3.5" />}
            </button>
            <button
              type="button"
              onClick={() => setInspectMode((value) => !value)}
              disabled={!canInteract || busy !== null}
              aria-label={askKrythLabel}
              aria-pressed={inspectMode}
              data-testid="ask-kryth-toggle"
              title={askKrythLabel}
              className={cn(
                "t-press inline-flex h-7 shrink-0 items-center gap-1 rounded-md border px-2 text-[11px] font-medium transition-colors disabled:pointer-events-none disabled:opacity-40",
                inspectMode
                  ? "border-[#165DFF]/30 bg-[#165DFF]/10 text-[#165DFF] hover:bg-[#165DFF]/15"
                  : "border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
              )}
            >
              <Crosshair className={cn("size-3.5 shrink-0", inspectMode && "text-[#165DFF]")} />
              {!compactToolbar ? <span>Ask KRYTH</span> : null}
              {inspectMode ? <span className="ml-0.5 size-1.5 shrink-0 rounded-full bg-[#165DFF]" /> : null}
            </button>
            <form
              className="flex min-w-0 flex-1 items-center"
              onSubmit={(event) => {
                event.preventDefault();
                void openOrNavigate();
              }}
            >
              <div className="relative flex min-w-0 flex-1 items-center">
                <input
                  ref={urlInputRef}
                  value={urlInput}
                  onChange={(event) => setUrlInput(event.target.value)}
                  onFocus={() => {
                    urlFocusedRef.current = true;
                  }}
                  onBlur={() => {
                    urlFocusedRef.current = false;
                    if (activeTab?.url) setUrlInput(activeTab.url);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      void openOrNavigate();
                    }
                    if (event.key === "Escape") {
                      (event.currentTarget as HTMLInputElement).blur();
                    }
                  }}
                  className="h-7 w-full min-w-0 rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-subtle)] pl-2.5 pr-7 text-[12px] text-[var(--text-primary)] outline-none placeholder:text-[var(--text-muted)] transition-colors focus:border-[var(--kryth-brand)] focus:bg-[var(--bg-main)]"
                  placeholder="Search or enter address"
                  aria-label="Browser URL"
                  disabled={!canInteract}
                />
                {loading ? (
                  <Loader2 className="pointer-events-none absolute right-2.5 size-3.5 animate-spin text-[var(--text-secondary)]" />
                ) : null}
              </div>
            </form>
            <div className="relative shrink-0" ref={overflowRef}>
              <button
                type="button"
                onClick={() => setOverflowOpen((value) => !value)}
                aria-label="Browser menu"
                title="More"
                aria-haspopup="menu"
                aria-expanded={overflowOpen}
                data-testid="browser-overflow"
                className="t-press flex size-7 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <MoreHorizontal className="size-4" />
              </button>
              {overflowOpen ? (
                <div
                  role="menu"
                  className="kryth-popover absolute right-0 top-full z-50 mt-1 w-44 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-1 shadow-[var(--shadow-popover)]"
                >
                  <button
                    type="button"
                    role="menuitem"
                    className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                    onClick={() => {
                      setOverflowOpen(false);
                      void newTab();
                    }}
                  >
                    New tab
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                    onClick={() => {
                      setOverflowOpen(false);
                      void navigateHistory("reload");
                    }}
                  >
                    Reload
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    disabled={!loading}
                    className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)] disabled:pointer-events-none disabled:opacity-40"
                    onClick={() => {
                      setOverflowOpen(false);
                      void stopLoading();
                    }}
                  >
                    Stop loading
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    disabled={!activeTabId}
                    className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)] disabled:pointer-events-none disabled:opacity-40"
                    onClick={() => {
                      setOverflowOpen(false);
                      if (activeTabId) void closeTab(activeTabId);
                    }}
                  >
                    Close tab
                  </button>
                  <button
                    type="button"
                    role="menuitem"
                    className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                    onClick={() => {
                      setOverflowOpen(false);
                      urlInputRef.current?.focus();
                      urlInputRef.current?.select();
                    }}
                  >
                    Focus address bar
                  </button>
                </div>
              ) : null}
            </div>
          </>
        )}
      </div>

      {error ? (
        <div
          role="alert"
          className="flex shrink-0 items-center justify-between gap-2 border-b border-[var(--status-error)]/20 bg-[var(--status-error)]/10 px-3 py-1.5 text-[11px] text-[var(--status-error-text)]"
          data-testid="browser-error-banner"
        >
          <span className="min-w-0 truncate">{error}</span>
          <div className="flex shrink-0 items-center gap-1">
            {pickerRetryAvailable ? (
              <button
                type="button"
                onClick={retryPickerAttach}
                className="rounded-md border border-[var(--status-error)]/30 px-2 py-0.5 text-[11px] font-medium hover:bg-[var(--status-error)]/10"
              >
                Retry
              </button>
            ) : null}
            <button
              type="button"
              onClick={() => setError(null)}
              className="rounded-md px-1.5 py-0.5 text-[11px] hover:bg-[var(--status-error)]/10"
              aria-label="Dismiss browser error"
            >
              ×
            </button>
          </div>
        </div>
      ) : null}

      <div
        className={cn(
          "relative box-border flex min-h-0 min-w-0 flex-1 overflow-hidden bg-[var(--bg-subtle)]",
          started &&
            agentRunning &&
            (busy !== null || browserActionActive) &&
            "kryth-browser-agent-glow",
        )}
        data-testid="managed-browser-surface-host"
        data-agent-control={started && agentRunning ? "true" : undefined}
      >
        <div
          ref={surfaceRef}
          className="absolute inset-0 overflow-hidden"
          data-testid="managed-browser-surface"
          data-kryth-native-surface="true"
          aria-hidden="true"
        />
        {!started ? (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center bg-[var(--bg-subtle)] px-8">
            <div className="mb-3 text-[11px] font-medium text-[var(--text-secondary)]">Managed Chromium Browser</div>
            <EmptyState
              bare
              icon={<Globe className="size-5" strokeWidth={1.6} />}
              title="Open a live browser"
              text="Start the managed browser to preview pages and pick elements for KRYTH."
              action={
                <Button size="sm" onClick={() => void startBrowser()} disabled={busy !== null}>
                  <Play className="mr-1.5 size-3.5" />
                  {busy === "start" ? "Starting browser..." : "Start Browser"}
                </Button>
              }
            />
          </div>
        ) : null}
        {started && agentRunning ? (
          <div
            className="pointer-events-none absolute right-3 top-3 z-20 inline-flex items-center gap-1.5 rounded-[6px] border border-[var(--kryth-brand)]/30 bg-[var(--bg-panel)]/95 px-2.5 py-1 text-[11px] font-medium text-[var(--kryth-brand)] shadow-[var(--shadow-sm)]"
            data-testid="browser-agent-control-indicator"
          >
            <span className="kryth-agent-dot size-1.5 rounded-full bg-[var(--kryth-brand)]" />
            Agent controlling page
          </div>
        ) : null}
      </div>

      {devMode && cdpEndpoint ? (
        <div className="shrink-0 border-t border-[var(--border-default)] bg-[var(--bg-panel)] px-2 py-1">
          <div className="flex items-center gap-2 text-[10px] text-[var(--text-secondary)]">
            <span>CDP: </span>
            <span className="truncate font-mono">{cdpEndpoint}</span>
            <span className="ml-auto">Native WebView2 CDP connected</span>
          </div>
        </div>
      ) : null}

      {devMode ? (
        <div className="flex shrink-0 flex-wrap items-center gap-2 border-t border-[var(--border-default)] bg-[var(--bg-panel)] px-2 py-1">
          <Button size="xs" onClick={() => void runAction("click", { selector: "#go" })} disabled={!canInteract || busy !== null}>Click #go</Button>
          <Button size="xs" onClick={() => void runAction("type", { selector: "#search", text: "hello" })} disabled={!canInteract || busy !== null}>Type</Button>
          <Button size="xs" onClick={() => void runAction("scroll", { delta_y: 300 })} disabled={!canInteract || busy !== null}>Scroll</Button>
          <span className="ml-auto text-[11px] text-[var(--text-secondary)]">Tab {activeTabId ?? "none"}{pageTitle ? ` · ${pageTitle}` : ""}</span>
        </div>
      ) : null}
    </div>
  );
}
