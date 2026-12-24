import * as React from "react";
import { isTauriEnvironment } from "@/services/krythClient";

export type AppUpdateStatus =
  | "idle"
  | "checking"
  | "downloading"
  | "ready"
  | "installing"
  | "error";

export interface AppUpdaterState {
  status: AppUpdateStatus;
  version: string | null;
  notes: string | null;
  error: string | null;
  dismissed: boolean;
  installAndRestart: () => Promise<void>;
  dismiss: () => void;
}

/**
 * Checks GitHub Releases for a signed KRYTH update on production startup,
 * downloads it in the background, and exposes a UI prompt to restart and install.
 */
export function useAppUpdater(): AppUpdaterState {
  const [status, setStatus] = React.useState<AppUpdateStatus>("idle");
  const [version, setVersion] = React.useState<string | null>(null);
  const [notes, setNotes] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [dismissed, setDismissed] = React.useState(false);

  const pendingUpdateRef = React.useRef<{
    install: () => Promise<void>;
    close: () => Promise<void>;
  } | null>(null);

  React.useEffect(() => {
    // Run only in packaged Tauri production builds, never in Vite dev mode or web browsers.
    if (import.meta.env.DEV || !isTauriEnvironment()) {
      return;
    }

    let cancelled = false;

    const runCheck = async () => {
      try {
        setStatus("checking");
        const { check } = await import("@tauri-apps/plugin-updater");
        const update = await check();
        if (cancelled || !update) {
          if (!cancelled) setStatus("idle");
          return;
        }

        pendingUpdateRef.current = update;
        setVersion(update.version);
        setNotes(update.body ?? null);
        setStatus("downloading");

        await update.download();
        if (cancelled) return;

        setStatus("ready");
      } catch (err) {
        if (!cancelled) {
          setStatus("error");
          setError(err instanceof Error ? err.message : String(err));
        }
      }
    };

    void runCheck();

    return () => {
      cancelled = true;
      const pending = pendingUpdateRef.current;
      pendingUpdateRef.current = null;
      if (pending) {
        void pending.close().catch(() => {});
      }
    };
  }, []);

  const installAndRestart = React.useCallback(async () => {
    const update = pendingUpdateRef.current;
    if (!update) return;
    try {
      setStatus("installing");
      setError(null);
      await update.install();
      const { relaunch } = await import("@tauri-apps/plugin-process");
      await relaunch();
    } catch (err) {
      setStatus("error");
      setError(err instanceof Error ? err.message : String(err));
    }
  }, []);

  const dismiss = React.useCallback(() => {
    setDismissed(true);
  }, []);

  return {
    status,
    version,
    notes,
    error,
    dismissed,
    installAndRestart,
    dismiss,
  };
}
