import * as React from "react";
import { toast } from "sonner";

export function useAutoUpdater(enabled = true) {
  const checkedRef = React.useRef(false);

  React.useEffect(() => {
    if (!enabled || checkedRef.current) return;
    if (import.meta.env.DEV) return; // Never run in dev mode
    if (typeof window === "undefined") return;

    checkedRef.current = true;
    let cancelled = false;

    (async () => {
      try {
        const { check } = await import("@tauri-apps/plugin-updater");
        const { relaunch } = await import("@tauri-apps/plugin-process");

        const update = await check();
        if (!update || cancelled) return;

        // Download and stage in the background without interrupting startup
        await update.downloadAndInstall();
        if (cancelled) return;

        toast.success(`KRYTH ${update.version} is ready to install`, {
          description: "Restart KRYTH to finish applying the update.",
          duration: Infinity,
          action: {
            label: "Restart now",
            onClick: () => {
              void relaunch();
            },
          },
        });
      } catch (err) {
        // Fail silently on offline/rate-limit so startup is never blocked
        console.debug("[updater] check skipped/failed:", err);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [enabled]);
}
