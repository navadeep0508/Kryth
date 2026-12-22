import * as React from "react";
import { AlertCircle, CheckCircle2, Loader2 } from "lucide-react";

export type ConnectionState = "idle" | "connecting" | "connected" | "error";

export function ConnectionStatus({
  status,
  error,
  detail,
}: {
  status: ConnectionState;
  error?: string | null;
  detail?: string | null;
}) {
  if (status === "connecting") {
    return (
      <span role="status" className="inline-flex items-center gap-1.5 text-[12px] text-[var(--text-secondary)]">
        <Loader2 className="size-3.5 animate-spin" />
        Connecting…
      </span>
    );
  }
  if (status === "connected") {
    return (
      <span role="status" className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[var(--status-success-text)]">
        <CheckCircle2 className="size-3.5" />
        Connected{detail ? ` · ${detail}` : ""}
      </span>
    );
  }
  if (status === "error") {
    return (
      <span role="alert" className="inline-flex items-center gap-1.5 text-[12px] font-medium text-[var(--status-error-text)]">
        <AlertCircle className="size-3.5 shrink-0" />
        {error || "Connection failed"}
      </span>
    );
  }
  return null;
}
