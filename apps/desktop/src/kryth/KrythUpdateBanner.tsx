import { Download, Loader2, RefreshCw, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { AppUpdaterState } from "@/services/useAppUpdater";

interface KrythUpdateBannerProps {
  updater: AppUpdaterState;
}

export function KrythUpdateBanner({ updater }: KrythUpdateBannerProps) {
  if (updater.dismissed) return null;
  if (updater.status !== "ready" && updater.status !== "installing") return null;

  const installing = updater.status === "installing";

  return (
    <div
      role="status"
      aria-live="polite"
      className="flex shrink-0 items-center justify-between gap-3 border-b border-[var(--border-default)] bg-[var(--bg-selected)] px-4 py-2 text-[12px] text-[var(--text-primary)]"
    >
      <div className="flex min-w-0 items-center gap-2">
        <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-[var(--kryth-brand)] text-white">
          <Download className="size-3" aria-hidden="true" />
        </span>
        <span className="truncate font-medium">
          KRYTH {updater.version ? `v${updater.version}` : "update"} is downloaded and ready to install.
        </span>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <Button
          type="button"
          size="xs"
          disabled={installing}
          onClick={() => void updater.installAndRestart()}
          className="bg-[var(--kryth-brand)] text-white hover:bg-[var(--kryth-brand-hover)]"
        >
          {installing ? (
            <>
              <Loader2 className="mr-1.5 size-3 animate-spin" aria-hidden="true" />
              Installing...
            </>
          ) : (
            <>
              <RefreshCw className="mr-1.5 size-3" aria-hidden="true" />
              Restart &amp; Install
            </>
          )}
        </Button>
        {!installing ? (
          <button
            type="button"
            aria-label="Dismiss update notification"
            onClick={updater.dismiss}
            className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          >
            <X className="size-3.5" aria-hidden="true" />
          </button>
        ) : null}
      </div>
    </div>
  );
}
