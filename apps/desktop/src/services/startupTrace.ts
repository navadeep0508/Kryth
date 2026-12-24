import { invoke } from "@tauri-apps/api/core";

export interface StartupTraceEntry {
  milestone: string;
  perfMs: number;
  rustElapsedMs?: number;
  detail?: string;
}

declare global {
  interface Window {
    __KRYTH_STARTUP_TRACE__?: StartupTraceEntry[];
  }
}

const recordedMilestones = new Set<string>();

function isTauriAvailable(): boolean {
  return (
    typeof window !== "undefined" &&
    ("__TAURI_INTERNALS__" in window || "__TAURI__" in window)
  );
}

/**
 * Record a deduplicated startup or first-action milestone.
 * Marks Web Performance timeline (`performance.mark`) and forwards to Rust's
 * monotonic `record_startup_milestone` logger when running inside Tauri.
 */
export function markStartupMilestone(milestone: string, detail?: string): void {
  if (recordedMilestones.has(milestone)) return;
  recordedMilestones.add(milestone);

  const perfMs =
    typeof performance !== "undefined" && typeof performance.now === "function"
      ? Math.round(performance.now())
      : 0;

  if (typeof performance !== "undefined" && typeof performance.mark === "function") {
    try {
      performance.mark(`kryth:${milestone}`);
    } catch {
      // Ignore in restricted environments.
    }
  }

  const entry: StartupTraceEntry = { milestone, perfMs, detail };
  if (typeof window !== "undefined") {
    if (!window.__KRYTH_STARTUP_TRACE__) {
      window.__KRYTH_STARTUP_TRACE__ = [];
    }
    window.__KRYTH_STARTUP_TRACE__.push(entry);
  }

  if (isTauriAvailable()) {
    void invoke<number>("record_startup_milestone", { milestone, detail })
      .then((rustElapsedMs) => {
        entry.rustElapsedMs = rustElapsedMs;
      })
      .catch(() => undefined);
  }
}

export function measureStartupSpan(name: string, startMilestone: string, endMilestone: string): void {
  if (typeof performance === "undefined" || typeof performance.measure !== "function") return;
  const startMark = `kryth:${startMilestone}`;
  const endMark = `kryth:${endMilestone}`;
  if (
    performance.getEntriesByName(startMark, "mark").length === 0 ||
    performance.getEntriesByName(endMark, "mark").length === 0
  ) {
    return;
  }
  try {
    performance.measure(`kryth:${name}`, startMark, endMark);
  } catch {
    // Ignore missing marks.
  }
}
