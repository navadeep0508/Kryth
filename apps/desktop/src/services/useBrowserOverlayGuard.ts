// Overlay guard for the docked WebView2 browser pane.
//
// Native WebView2 always renders above HTML regardless of z-index, so when
// Global Search, @ mention popover, + attachment menu or Model/Provider
// dropdowns open, the WebView2 child must be hidden to
// prevent z-index collisions. Overlay state lives across multiple components
// (KrythApp, KrythComposer, KrythModals) so it is kept in a shared module
// with exported open/close functions and a React hook.
import { useCallback, useEffect, useState } from "react";

type OverlayId = "search" | "mention" | "attach" | "model";

/// Set of currently-open overlay ids. The WebView2 should be hidden when
/// this set is non-empty.
const activeOverlays = new Set<OverlayId>();

/// Change listeners (used by the React hook to re-render).
const listeners = new Set<() => void>();

function notify() {
  for (const fn of listeners) {
    fn();
  }
}

/// True when any overlay is open and the WebView2 should be hidden.
export function isOverlayBlocked(): boolean {
  return activeOverlays.size > 0;
}

/// Mark an overlay as open. Idempotent for the same id.
export function openOverlay(id: OverlayId) {
  if (activeOverlays.has(id)) return;
  activeOverlays.add(id);
  notify();
}

/// Mark an overlay as closed. No-op if the id was not open.
export function closeOverlay(id: OverlayId) {
  if (!activeOverlays.has(id)) return;
  activeOverlays.delete(id);
  notify();
}

/// Subscribe to overlay state changes. Returns an unsubscribe function.
export function subscribeToOverlayChanges(fn: () => void): () => void {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

/// React hook: returns whether the WebView2 should be hidden due to an open
/// overlay, plus `open`/`close` helpers for registering overlay state from
/// the consuming component.
export function useBrowserOverlayGuard() {
  const [blocked, setBlocked] = useState<boolean>(isOverlayBlocked());

  const open = useCallback((id: OverlayId) => openOverlay(id), []);
  const close = useCallback((id: OverlayId) => closeOverlay(id), []);

  useEffect(() => {
    const unsub = subscribeToOverlayChanges(() => setBlocked(isOverlayBlocked()));
    return unsub;
  }, []);

  return { blocked, open, close };
}
