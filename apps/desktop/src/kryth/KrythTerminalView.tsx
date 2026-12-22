import * as React from "react";
import { listen, type UnlistenFn } from "@tauri-apps/api/event";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { Plus, RotateCcw, TerminalSquare, Trash2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { isTauriEnvironment, krythNative } from "@/services/krythClient";
import { useKrythStore } from "@/services/krythStore";

const LIGHT_TERMINAL_THEME = {
  background: "#FFFFFF",
  foreground: "#0F172A",
  cursor: "#165DFF",
  selectionBackground: "rgba(22, 93, 255, 0.2)",
};

interface TerminalTab {
  id: string;
  label: string;
  cwd: string;
}

interface TerminalPaneProps {
  tab: TerminalTab;
  active: boolean;
  onExit?: (tabId: string) => void;
}

function TerminalInstance({ tab, active }: TerminalPaneProps) {
  const hostRef = React.useRef<HTMLDivElement | null>(null);
  const termRef = React.useRef<Terminal | null>(null);
  const fitRef = React.useRef<FitAddon | null>(null);
  const [status, setStatus] = React.useState<"connecting" | "ready" | "error">("connecting");
  const [errorMessage, setErrorMessage] = React.useState<string | null>(null);

  React.useEffect(() => {
    const container = hostRef.current;
    if (!container) return;

    if (typeof window.matchMedia !== "function" || typeof ResizeObserver === "undefined") {
      setStatus("error");
      setErrorMessage("Terminal rendering requires full desktop WebView2 environment.");
      return;
    }

    const term = new Terminal({
      cursorBlink: true,
      fontSize: 13,
      lineHeight: 1.35,
      fontFamily: "var(--font-mono, ui-monospace, SFMono-Regular, Menlo, Consolas, monospace)",
      theme: LIGHT_TERMINAL_THEME,
      scrollback: 5000,
    });

    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(container);
    fit.fit();

    termRef.current = term;
    fitRef.current = fit;

    if (!isTauriEnvironment()) {
      term.writeln("\x1b[33mKRYTH ConPTY Terminal requires the native Tauri desktop runtime.\x1b[0m");
      term.writeln(`Target working directory: ${tab.cwd || "."}`);
      setStatus("error");
      setErrorMessage("Native Tauri runtime unavailable in browser-only preview.");
      return () => {
        term.dispose();
        termRef.current = null;
        fitRef.current = null;
      };
    }

    let disposed = false;
    let unlistenOut: UnlistenFn | null = null;
    let unlistenExit: UnlistenFn | null = null;

    const cols = Math.max(20, term.cols || 100);
    const rows = Math.max(8, term.rows || 28);

    void (async () => {
      try {
        unlistenOut = await listen<{ id: string; data: string }>("terminal:output", (event) => {
          if (!disposed && event.payload?.id === tab.id && typeof event.payload.data === "string") {
            term.write(event.payload.data);
          }
        });
        unlistenExit = await listen<{ id: string }>("terminal:exit", (event) => {
          if (!disposed && event.payload?.id === tab.id) {
            term.writeln("\r\n\x1b[90m[Process exited]\x1b[0m");
            setStatus("error");
            setErrorMessage("Shell exited");
          }
        });
        await krythNative.terminalSpawn(tab.id, tab.cwd || ".");
        if (!disposed) {
          setStatus("ready");
          setErrorMessage(null);
          void krythNative.terminalResize(tab.id, cols, rows).catch(() => {});
        }
      } catch (err) {
        if (!disposed) {
          const msg = err instanceof Error ? err.message : String(err);
          setStatus("error");
          setErrorMessage(msg);
          term.writeln(`\x1b[31mFailed to start ConPTY shell: ${msg}\x1b[0m`);
        }
      }
    })();

    const dataSub = term.onData((data) => {
      void krythNative.terminalWrite(tab.id, data).catch(() => {});
    });

    const observer = new ResizeObserver(() => {
      if (disposed || !fitRef.current || !termRef.current) return;
      try {
        fitRef.current.fit();
        const nextCols = Math.max(20, termRef.current.cols);
        const nextRows = Math.max(8, termRef.current.rows);
        void krythNative.terminalResize(tab.id, nextCols, nextRows).catch(() => {});
      } catch {
        // Ignore resize race while hidden
      }
    });
    observer.observe(container);

    return () => {
      disposed = true;
      observer.disconnect();
      dataSub.dispose();
      if (unlistenOut) unlistenOut();
      if (unlistenExit) unlistenExit();
      void krythNative.terminalKill(tab.id).catch(() => {});
      term.dispose();
      termRef.current = null;
      fitRef.current = null;
    };
  }, [tab.id, tab.cwd]);

  React.useEffect(() => {
    if (!active || !fitRef.current || !termRef.current) return;
    const id = requestAnimationFrame(() => {
      try {
        fitRef.current?.fit();
        termRef.current?.focus();
        if (isTauriEnvironment() && termRef.current) {
          void krythNative
            .terminalResize(tab.id, Math.max(20, termRef.current.cols), Math.max(8, termRef.current.rows))
            .catch(() => {});
        }
      } catch {
        // Ignore
      }
    });
    return () => cancelAnimationFrame(id);
  }, [active, tab.id]);

  return (
    <div
      className={cn(
        "relative flex-1 min-h-0 overflow-hidden rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)]",
        active ? "flex flex-col" : "hidden",
      )}
    >
      <div className="flex items-center justify-between border-b border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-1.5 text-[11px] text-[var(--text-secondary)]">
        <div className="flex items-center gap-2 min-w-0">
          <span
            className={cn(
              "size-2 rounded-full shrink-0",
              status === "ready"
                ? "bg-[var(--status-success)]"
                : status === "error"
                  ? "bg-[var(--status-error)]"
                  : "bg-[var(--status-warning)]",
            )}
          />
          <span className="truncate font-mono">{tab.cwd || "."}</span>
        </div>
        <div className="flex items-center gap-1.5">
          {errorMessage ? (
            <span className="text-[var(--status-error-text)] truncate max-w-[260px]" title={errorMessage}>
              {errorMessage}
            </span>
          ) : null}
          <button
            type="button"
            onClick={() => termRef.current?.clear()}
            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-[var(--bg-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
            title="Clear terminal buffer"
          >
            <Trash2 className="size-3" /> Clear
          </button>
        </div>
      </div>
      <div ref={hostRef} className="flex-1 min-h-0 p-2" />
    </div>
  );
}

export function KrythTerminalView({ active }: { active: boolean }) {
  const cwd = useKrythStore((s) => s.cwd);
  const [tabs, setTabs] = React.useState<TerminalTab[]>(() => [
    { id: `term-${Date.now()}`, label: "PowerShell 1", cwd: cwd || "." },
  ]);
  const [activeId, setActiveId] = React.useState<string>(() => tabs[0].id);

  const createTab = () => {
    const nextIdx = tabs.length + 1;
    const next: TerminalTab = {
      id: `term-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      label: `PowerShell ${nextIdx}`,
      cwd: cwd || ".",
    };
    setTabs((prev) => [...prev, next]);
    setActiveId(next.id);
  };

  const closeTab = (id: string) => {
    setTabs((prev) => {
      const remaining = prev.filter((t) => t.id !== id);
      if (remaining.length === 0) {
        const replacement: TerminalTab = {
          id: `term-${Date.now()}`,
          label: "PowerShell 1",
          cwd: cwd || ".",
        };
        setActiveId(replacement.id);
        return [replacement];
      }
      if (activeId === id) {
        setActiveId(remaining[remaining.length - 1].id);
      }
      return remaining;
    });
  };

  const respawnActive = () => {
    setTabs((prev) =>
      prev.map((t) =>
        t.id === activeId
          ? {
              ...t,
              id: `term-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
              cwd: cwd || ".",
            }
          : t,
      ),
    );
  };

  React.useEffect(() => {
    if (!tabs.some((t) => t.id === activeId) && tabs.length > 0) {
      setActiveId(tabs[0].id);
    }
  }, [tabs, activeId]);

  return (
    <div className="flex h-full flex-col gap-3 p-4 bg-[var(--bg-main)]" data-testid="kryth-terminal-view">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <TerminalSquare className="size-4 text-[var(--kryth-brand-link)]" />
          <h2 className="text-[14px] font-semibold text-[var(--text-primary)]">Windows ConPTY Terminal</h2>
          <span className="text-[11px] text-[var(--text-secondary)]">
            Native host shell supervised by Tauri ConPTY
          </span>
        </div>

        <div className="flex items-center gap-1.5">
          <Button variant="outline" size="xs" onClick={respawnActive}>
            <RotateCcw className="size-3 mr-1" /> Restart Shell
          </Button>
          <Button size="xs" onClick={createTab}>
            <Plus className="size-3 mr-1" /> New Tab
          </Button>
        </div>
      </div>

      <div className="flex items-center gap-1 overflow-x-auto border-b border-[var(--border-default)] pb-2">
        {tabs.map((tab) => {
          const isCurrent = tab.id === activeId;
          return (
            <div
              key={tab.id}
              className={cn(
                "group inline-flex items-center gap-2 rounded-lg border px-2.5 py-1 text-[12px] cursor-pointer transition-colors",
                isCurrent
                  ? "border-[var(--kryth-brand-link)]/40 bg-[var(--bg-panel)] text-[var(--text-primary)] font-medium shadow-xs"
                  : "border-transparent bg-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]",
              )}
              onClick={() => setActiveId(tab.id)}
            >
              <TerminalSquare className="size-3.5 shrink-0" />
              <span>{tab.label}</span>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  closeTab(tab.id);
                }}
                className="rounded p-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-selected)] hover:text-[var(--text-primary)]"
                aria-label={`Close ${tab.label}`}
              >
                <X className="size-3" />
              </button>
            </div>
          );
        })}
      </div>

      <div className="flex flex-1 min-h-0 flex-col">
        {tabs.map((tab) => (
          <TerminalInstance key={tab.id} tab={tab} active={active && tab.id === activeId} />
        ))}
      </div>
    </div>
  );
}
