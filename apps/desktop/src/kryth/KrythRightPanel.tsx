import * as React from "react";
import {
  ChevronDown,
  ChevronRight,
  Globe as GlobeIcon,
  Download,
  ExternalLink,
  FileCode2,
  History,
  Loader2,
  Maximize2,
  Monitor,
  MoreHorizontal,
  PanelRightClose,
  Plus,
  RotateCcw,
  Save,
  SplitSquareHorizontal,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { KrythManagedBrowser } from "@/kryth/KrythManagedBrowser";
import { KrythMarkdown } from "@/kryth/KrythMarkdown";
import { krythClient, krythNative, isTauriEnvironment } from "@/services/krythClient";
import { useKrythStore } from "@/services/krythStore";
import { openOverlay, closeOverlay } from "@/services/useBrowserOverlayGuard";
import { toast } from "sonner";

function isBackgroundTool(name: string, toolKind: string): boolean {
  const normalized = name.trim().toLowerCase();
  return (
    toolKind === "task" ||
    /subagent|background|terminal_(start|list|output|stop|restart|spawn)|process/.test(normalized)
  );
}

export interface RightTab {
  id: string;
  kind: "browser" | "file" | "artifact" | "tasks";
  title: string;
  path?: string;
  content?: string;
  artifactType?: string;
}

interface MermaidBlockProps {
  source: string;
}

function MermaidBlock({ source }: MermaidBlockProps) {
  const [svg, setSvg] = React.useState<string>("");
  const [error, setError] = React.useState<string | null>(null);

  React.useEffect(() => {
    let cancelled = false;
    const render = async () => {
      try {
        const mermaid = await import("mermaid");
        mermaid.default.initialize({ startOnLoad: false, theme: "default" });
        const id = `mermaid-${Math.random().toString(36).slice(2)}`;
        const result = await mermaid.default.render(id, source);
        if (!cancelled) {
          setSvg(result.svg);
          setError(null);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      }
    };
    void render();
    return () => {
      cancelled = true;
    };
  }, [source]);

  if (error) {
    return <pre className="overflow-auto p-4 font-mono text-[11px] text-[var(--text-primary)]">{source}</pre>;
  }
  if (!svg) {
    return <p className="p-4 text-[12px] text-[var(--text-secondary)]">Rendering diagram...</p>;
  }
  return <div className="overflow-auto p-4" dangerouslySetInnerHTML={{ __html: svg }} />;
}

function extensionOf(path?: string): string {
  return (path || "").split(".").pop()?.toLowerCase() ?? "";
}

function isMarkdown(path?: string): boolean {
  const ext = extensionOf(path);
  return ext === "md" || ext === "markdown";
}

function isHtml(path?: string): boolean {
  const ext = extensionOf(path);
  return ext === "html" || ext === "htm";
}

function isMermaid(path?: string): boolean {
  const ext = extensionOf(path);
  return ext === "mmd" || ext === "mermaid";
}

function isImage(path?: string): boolean {
  return ["png", "jpg", "jpeg", "gif", "svg", "webp"].includes(extensionOf(path));
}

function formatDuration(ms: number | null): string {
  if (!ms) return "";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

interface DiffLine {
  kind: "context" | "add" | "remove" | "meta";
  oldLine: number | null;
  newLine: number | null;
  text: string;
}

function parseUnifiedDiff(diff: string): DiffLine[] {
  const lines = diff.split(/\r?\n/);
  const result: DiffLine[] = [];
  let oldLine = 0;
  let newLine = 0;
  for (const raw of lines) {
    if (raw.startsWith("@@")) {
      const match = raw.match(/@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@/);
      if (match) {
        oldLine = Number(match[1]);
        newLine = Number(match[2]);
      }
      result.push({ kind: "meta", oldLine: null, newLine: null, text: raw });
      continue;
    }
    if (raw.startsWith("+++ ") || raw.startsWith("--- ") || raw.startsWith("diff ")) {
      result.push({ kind: "meta", oldLine: null, newLine: null, text: raw });
      continue;
    }
    if (raw.startsWith("+")) {
      result.push({ kind: "add", oldLine: null, newLine: newLine++, text: raw.slice(1) });
    } else if (raw.startsWith("-")) {
      result.push({ kind: "remove", oldLine: oldLine++, newLine: null, text: raw.slice(1) });
    } else if (raw.startsWith(" ")) {
      result.push({ kind: "context", oldLine: oldLine++, newLine: newLine++, text: raw.slice(1) });
    } else if (raw !== "") {
      result.push({ kind: "context", oldLine: null, newLine: null, text: raw });
    }
  }
  return result;
}

function LineNumberedSource({ content, diff }: { content: string; diff?: string }) {
  const lines = diff ? parseUnifiedDiff(diff) : content.split(/\r?\n/).map((text, index) => ({
    kind: "context" as const,
    oldLine: index + 1,
    newLine: index + 1,
    text,
  }));

  return (
    <div className="h-full overflow-auto bg-[var(--bg-main)] font-mono text-[11px] leading-[1.5]">
      {lines.map((line, index) => (
        <div
          key={index}
          className={cn(
            "flex min-w-full",
            line.kind === "add" && "bg-[var(--diff-add-bg)]",
            line.kind === "remove" && "bg-[var(--diff-remove-bg)]",
            line.kind === "meta" && "bg-[var(--bg-hover)] text-[var(--text-secondary)]",
          )}
        >
          <span className="w-10 shrink-0 select-none border-r border-[var(--border-default)] px-2 text-right text-[var(--text-secondary)]">
            {line.newLine ?? line.oldLine ?? ""}
          </span>
          <span
            className={cn(
              "min-w-0 flex-1 overflow-x-auto whitespace-pre px-3",
              line.kind === "add" && "text-[var(--diff-add-fg)]",
              line.kind === "remove" && "text-[var(--diff-remove-fg)]",
            )}
          >
            {line.kind === "add" ? "+ " : line.kind === "remove" ? "- " : "  "}
            {line.text}
          </span>
        </div>
      ))}
    </div>
  );
}

interface KrythRightPanelProps {
  tabs: RightTab[];
  activeTabId: string | null;
  onSelectTab: (id: string) => void;
  onCloseTab: (id: string) => void;
}

export function KrythRightPanel({
  tabs,
  activeTabId,
  onSelectTab,
  onCloseTab,
}: KrythRightPanelProps) {
  const {
    connected,
    cwd,
    browserTitle,
    browserUrl,
    browserTabs,
    activeBrowserTabId,
    changedFiles,
    checkpoints,
    messages,
    devMode,
    refreshCollections,
  } = useKrythStore();
  const [viewMode, setViewMode] = React.useState<"source" | "preview" | "split">("split");
  const [menuOpen, setMenuOpen] = React.useState(false);
  const [historyOpen, setHistoryOpen] = React.useState(false);
  const [selectedCheckpoint, setSelectedCheckpoint] = React.useState<string | null>(null);
  const [checkpointDiff, setCheckpointDiff] = React.useState<{
    commit: string;
    stat: string;
    diff: string;
  } | null>(null);
  const [fileContent, setFileContent] = React.useState<string>("");
  const [fileBase64, setFileBase64] = React.useState<string>("");
  const [fileLoading, setFileLoading] = React.useState(false);
  const [selectedTaskId, setSelectedTaskId] = React.useState<string | null>(null);

  React.useEffect(() => {
    const openHistory = () => {
      setHistoryOpen(true);
      void refreshCollections();
    };
    window.addEventListener("kryth:open-history", openHistory);
    return () => window.removeEventListener("kryth:open-history", openHistory);
  }, [refreshCollections]);

  const activeTab = tabs.find((tab) => tab.id === activeTabId) ?? null;
  const activeFileDiff = activeTab?.path ? changedFiles[activeTab.path] : undefined;

  const backgroundTasks = React.useMemo(() => {
    const calls = messages.flatMap((message) => message.toolCalls);
    return calls
      .filter((call) => isBackgroundTool(call.name, call.toolKind))
      .map((call) => ({
        id: call.callId,
        label:
          call.metadata && typeof call.metadata.label === "string"
            ? call.metadata.label
            : call.name,
        status: (call.status === "running"
          ? "running"
          : call.status === "completed"
            ? "completed"
            : "failed") as "running" | "completed" | "failed",
        command:
          typeof call.arguments.command === "string"
            ? call.arguments.command
            : undefined,
        output: call.output || call.error || undefined,
        durationMs: call.durationMs,
      }));
  }, [messages]);

  React.useEffect(() => {
    const canSplitPreview =
      activeTab?.kind !== "browser" &&
      activeTab?.kind !== "tasks" &&
      !activeFileDiff &&
      (isMarkdown(activeTab?.path) || isHtml(activeTab?.path) || isMermaid(activeTab?.path));
    setViewMode(canSplitPreview ? "split" : "source");
    setFileContent("");
    setFileBase64("");
    if (!activeTab?.path) return;
    if (!isTauriEnvironment() || !cwd) return;
    let cancelled = false;
    setFileLoading(true);
    const load = async () => {
      try {
        const content = await krythNative.readFile(cwd, activeTab.path!);
        if (!cancelled) setFileContent(content);
        if (isImage(activeTab.path)) {
          const base64 = await krythNative.readFileBase64(cwd, activeTab.path!);
          if (!cancelled) setFileBase64(base64);
        }
      } catch {
        if (!cancelled) {
          setFileContent("");
          setFileBase64("");
        }
      } finally {
        if (!cancelled) setFileLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [activeTab?.id, activeTab?.path, cwd]);

  const previewContent =
    activeTab?.content ||
    activeFileDiff?.modified_content ||
    fileContent ||
    activeFileDiff?.original_content ||
    activeFileDiff?.diff ||
    "";

  const sourceContent =
    activeFileDiff?.diff || fileContent || activeTab?.content || "";

  const handleSnapshot = async () => {
    try {
      await krythClient.saveCheckpoint("Manual snapshot");
      await refreshCollections();
      toast.success("Checkpoint saved");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleOpenSystemApp = async () => {
    const path = activeTab?.path;
    if (path && isTauriEnvironment()) {
      const fullPath = path.includes(":") || path.startsWith("/") || path.startsWith("\\")
        ? path
        : `${cwd}\\${path.replace(/\//g, "\\")}`;
      try {
        await krythNative.openPath(fullPath);
        return;
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    }
    if (activeTab?.kind === "browser") {
      try {
        await krythNative.openExternalUrl(browserUrl || "https://example.com");
      } catch (err) {
        toast.error(err instanceof Error ? err.message : String(err));
      }
    }
  };

  const handleDownload = () => {
    const content = previewContent || sourceContent || activeTab?.content || "";
    if (!content) {
      toast.error("Nothing to download");
      return;
    }
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = activeTab?.title || "kryth-artifact.txt";
    document.body.appendChild(anchor);
    anchor.click();
    document.body.removeChild(anchor);
    URL.revokeObjectURL(url);
  };

  const handleHistoryDiff = async (checkpointId: string) => {
    setSelectedCheckpoint(checkpointId);
    try {
      const res = await krythClient.diffCheckpoint(checkpointId);
      if (res.data) {
        setCheckpointDiff({
          commit: res.data.commit,
          stat: res.data.stat,
          diff: res.data.diff,
        });
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRewind = async (checkpointId: string) => {
    if (!window.confirm(`Rewind workspace to checkpoint ${checkpointId}?`)) return;
    try {
      await krythClient.rewindCheckpoint(checkpointId);
      await refreshCollections();
      toast.success("Workspace rewound");
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const renderPreview = () => {
    if (fileLoading) {
      return (
        <div className="flex h-full items-center justify-center text-[12px] text-[var(--text-secondary)]">
          <Loader2 className="mr-2 size-4 animate-spin" /> Loading...
        </div>
      );
    }

    if (activeTab?.kind === "browser") {
      return null;
    }

    if (activeTab?.kind === "tasks") {
      return null;
    }

    if (isImage(activeTab?.path)) {
      const src = fileBase64 ? `data:image/${extensionOf(activeTab?.path)};base64,${fileBase64}` : "";
      if (!src) {
        return <div className="p-4 text-[12px] text-[var(--text-secondary)]">No image preview available.</div>;
      }
      return (
        <div className="flex h-full items-center justify-center overflow-auto bg-[var(--bg-main)] p-4">
          <img src={src} alt={activeTab?.title} className="max-h-full max-w-full object-contain" />
        </div>
      );
    }

    if (isHtml(activeTab?.path)) {
      return (
        <iframe
          title={activeTab?.title}
          srcDoc={previewContent}
          className="h-full w-full border-0 bg-white"
          sandbox="allow-scripts"
        />
      );
    }

    if (isMermaid(activeTab?.path)) {
      return <MermaidBlock source={previewContent} />;
    }

    if (isMarkdown(activeTab?.path) || activeTab?.kind === "artifact") {
      return (
        <div className="h-full overflow-auto p-4">
          <KrythMarkdown content={previewContent} />
        </div>
      );
    }

    return (
      <div className="h-full overflow-auto p-4">
        <pre className="whitespace-pre-wrap font-mono text-[11px] text-[var(--text-primary)]">
          {previewContent || "(No preview)"}
        </pre>
      </div>
    );
  };

  return (
    <div className="box-border flex h-full min-w-0 flex-col overflow-hidden bg-[var(--bg-main)]" data-testid="kryth-right-panel">
      {activeTab?.kind === "browser" ? null : (
        <div className="flex h-10 shrink-0 items-center gap-1 border-b border-[var(--border-default)] bg-[var(--bg-panel)] px-2">
          <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
            {tabs.map((tab) => {
              const label = tab.title;
              const isActive = tab.id === activeTabId;
              return (
                <div
                  key={tab.id}
                  className={cn(
                    "group flex h-7 shrink-0 items-center rounded-[6px] transition-colors",
                    isActive ? "bg-[var(--bg-hover)] border border-[var(--border-default)]" : "hover:bg-[var(--bg-hover)]",
                  )}
                >
                  <button
                    type="button"
                    onClick={() => onSelectTab(tab.id)}
                    className={cn(
                      "inline-flex h-7 min-w-0 items-center rounded-l-[6px] pl-2.5 pr-1 text-[11px] font-medium transition-colors",
                      isActive
                        ? "text-[var(--text-primary)]"
                        : "text-[var(--text-secondary)] group-hover:text-[var(--text-primary)]",
                    )}
                    data-testid={`tab-${tab.id}`}
                  >
                    <span className="max-w-[180px] truncate">{label}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => onCloseTab(tab.id)}
                    className="mr-1 flex size-5 shrink-0 items-center justify-center rounded-md text-[var(--text-secondary)] opacity-0 transition-opacity hover:bg-[var(--bg-panel)] hover:text-[var(--text-primary)] group-hover:opacity-100 focus-visible:opacity-100"
                    title={`Close ${label}`}
                    aria-label={`Close ${label}`}
                  >
                    <X className="size-3" />
                  </button>
                </div>
              );
            })}
          </div>
          <button
            type="button"
            onClick={() => window.dispatchEvent(new Event("kryth:close-right-panel"))}
            className="t-press flex size-7 shrink-0 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            title="Close right panel"
            aria-label="Close right panel"
          >
            <PanelRightClose className="size-4" />
          </button>
        </div>
      )}

      {activeTab?.kind === "browser" ? null : (
      <div className="flex h-10 shrink-0 items-center justify-between border-b border-[var(--border-default)] bg-[var(--bg-main)] px-3">
        <div className="flex items-center gap-1">
          {activeTab && activeTab.kind !== "tasks" ? (
            (["source", "preview", "split"] as const).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => setViewMode(mode)}
                className={cn(
                  "t-press rounded-[6px] px-2.5 py-1 text-[11px] font-medium capitalize transition-colors",
                  viewMode === mode
                    ? "bg-[var(--bg-hover)] text-[var(--text-primary)]"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                )}
              >
                {mode}
              </button>
            ))
          ) : (
            <span className="text-[11px] text-[var(--text-secondary)]">
              Background Tasks
            </span>
          )}
        </div>
        <div className="relative">
          <button
            type="button"
            onClick={() => setMenuOpen((v) => !v)}
            className="t-press flex size-7 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            title="More actions"
            aria-label="More actions"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
          >
            <MoreHorizontal className="size-4" />
          </button>
          {menuOpen ? (
            <div role="menu" className="kryth-popover absolute right-0 top-full z-30 mt-1 w-48 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-1 shadow-[var(--shadow-popover)]">
              <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]" onClick={() => { setMenuOpen(false); void handleSnapshot(); }}>Snapshot</button>
              <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]" onClick={() => { setMenuOpen(false); setHistoryOpen(true); void refreshCollections(); }}>History</button>
              <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]" onClick={() => { setMenuOpen(false); void handleOpenSystemApp(); }}>Open in system app</button>
              <button type="button" role="menuitem" className="flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]" onClick={() => { setMenuOpen(false); handleDownload(); }}>Download</button>
            </div>
          ) : null}
        </div>
      </div>
      )}

      <div className="relative min-h-0 min-w-0 flex-1 overflow-hidden">
        {activeTab?.kind === "browser" ? (
          <div className="h-full min-h-0 min-w-0 overflow-hidden">
            <KrythManagedBrowser
              active={true}
              modalOpen={false}
              onClosePanel={() => window.dispatchEvent(new Event("kryth:close-right-panel"))}
            />
          </div>
        ) : null}

        {activeTab?.kind === "tasks" ? (
          <BackgroundTasksPanel
            tasks={backgroundTasks}
            selectedTaskId={selectedTaskId}
            onSelectTask={setSelectedTaskId}
          />
        ) : null}

        {activeTab && activeTab.kind !== "browser" && activeTab.kind !== "tasks" ? (
          <div className="grid h-full min-h-0 grid-cols-1 md:grid-cols-2">
            {viewMode !== "preview" ? (
              <div className="min-h-0 border-r border-[var(--border-default)]">
                <LineNumberedSource content={sourceContent} diff={activeFileDiff?.diff} />
              </div>
            ) : null}
            {viewMode !== "source" ? (
              <div className="min-h-0">{renderPreview()}</div>
            ) : null}
          </div>
        ) : null}

        {historyOpen ? (
          <div className="kryth-panel-in absolute right-0 top-0 z-20 h-full w-[380px] max-w-full border-l border-[var(--border-default)] bg-[var(--bg-panel)] shadow-[var(--shadow-popover)]">
            <div className="flex items-center justify-between border-b border-[var(--border-default)] px-3 py-2">
              <span className="text-[12px] font-semibold text-[var(--text-primary)]">
                Shadow-Git Checkpoints
              </span>
              <button
                type="button"
                onClick={() => setHistoryOpen(false)}
                className="text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
              >
                <X className="size-4" />
              </button>
            </div>
            <div className="h-full overflow-y-auto p-3 space-y-2">
              {checkpoints.length === 0 ? (
                <p className="text-[12px] text-[var(--text-secondary)]">No checkpoints recorded yet.</p>
              ) : (
                checkpoints.map((cp) => (
                  <div
                    key={cp.id}
                    className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 text-[12px]"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate font-medium text-[var(--text-primary)]">
                          {cp.label || cp.id}
                        </div>
                        <div className="font-mono text-[10px] text-[var(--text-secondary)]">
                          {cp.id}
                        </div>
                      </div>
                      <div className="flex gap-1">
                        <button
                          type="button"
                          onClick={() => void handleHistoryDiff(cp.id)}
                          className="rounded border border-[var(--border-default)] px-2 py-1 text-[10px] hover:bg-[var(--bg-hover)]"
                        >
                          Diff
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleRewind(cp.id)}
                          className="rounded border border-[var(--border-default)] px-2 py-1 text-[10px] hover:bg-[var(--bg-hover)]"
                        >
                          Rewind
                        </button>
                      </div>
                    </div>
                  </div>
                ))
              )}
              {checkpointDiff ? (
                <div className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3">
                  <div className="mb-1 text-[10px] font-mono text-[var(--text-secondary)]">
                    {checkpointDiff.commit.slice(0, 8)} {checkpointDiff.stat}
                  </div>
                  <pre className="max-h-72 overflow-auto font-mono text-[10px] text-[var(--text-primary)]">
                    {checkpointDiff.diff || "(No diff from parent)"}
                  </pre>
                </div>
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

interface BackgroundTaskItem {
  id: string;
  label: string;
  status: "running" | "completed" | "failed";
  command?: string;
  output?: string;
  durationMs?: number | null;
}

function BackgroundTasksPanel({
  tasks,
  selectedTaskId,
  onSelectTask,
}: {
  tasks: BackgroundTaskItem[];
  selectedTaskId: string | null;
  onSelectTask: (id: string | null) => void;
}) {
  const selected = tasks.find((task) => task.id === selectedTaskId) ?? tasks[0] ?? null;

  React.useEffect(() => {
    if (!selectedTaskId && tasks.length > 0) {
      onSelectTask(tasks[0].id);
    }
  }, [selectedTaskId, tasks, onSelectTask]);

  return (
    <div className="grid h-full min-h-0 grid-cols-[1fr_240px]">
      <div className="min-h-0 overflow-auto border-r border-[var(--border-default)] bg-[var(--bg-main)] p-4">
        {selected ? (
          <div className="space-y-3">
            <div className="flex items-center gap-2">
              <span
                className={cn(
                  "size-2 rounded-full",
                  selected.status === "running"
                    ? "animate-pulse bg-[var(--status-running)]"
                    : selected.status === "completed"
                      ? "bg-[var(--status-success)]"
                      : "bg-[var(--status-error)]",
                )}
              />
              <span className="text-[13px] font-semibold text-[var(--text-primary)]">
                {selected.label}
              </span>
              {selected.durationMs ? (
                <span className="text-[11px] text-[var(--text-secondary)]">
                  {formatDuration(selected.durationMs)}
                </span>
              ) : null}
            </div>
            {selected.command ? (
              <div className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-3 py-2 font-mono text-[11px] text-[var(--text-primary)]">
                $ {selected.command}
              </div>
            ) : null}
            <pre className="max-h-[70vh] overflow-auto rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] p-3 font-mono text-[11px] text-[var(--text-primary)]">
              {selected.output || "(No output yet)"}
            </pre>
          </div>
        ) : (
          <div className="flex h-full items-center justify-center text-[12px] text-[var(--text-secondary)]">
            No background task selected.
          </div>
        )}
      </div>
      <div className="min-h-0 overflow-y-auto bg-[var(--bg-panel)] p-2">
        {tasks.length === 0 ? (
          <p className="px-2 py-3 text-[11px] text-[var(--text-secondary)]">
            No background tasks yet. Agent sub-tasks and terminal jobs appear here.
          </p>
        ) : (
          <div className="space-y-1">
            {tasks.map((task) => (
              <button
                key={task.id}
                type="button"
                onClick={() => onSelectTask(task.id)}
                className={cn(
                  "flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[12px] transition-colors",
                  selected?.id === task.id
                    ? "bg-[var(--bg-selected)] text-[var(--kryth-brand-link)]"
                    : "text-[var(--text-primary)] hover:bg-[var(--bg-hover)]",
                )}
              >
                <span
                  className={cn(
                    "size-2 shrink-0 rounded-full",
                    task.status === "running"
                      ? "animate-pulse bg-[var(--status-running)]"
                      : task.status === "completed"
                        ? "bg-[var(--status-success)]"
                        : "bg-[var(--status-error)]",
                  )}
                />
                <span className="truncate">{task.label}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
