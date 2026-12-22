import * as React from "react";
import {
  AlertCircle,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Database,
  Eye,
  EyeOff,
  FileCode2,
  FileText,
  FolderOpen,
  Globe,
  ListChecks,
  Loader2,
  PanelRightClose,
  PanelRightOpen,
  Plug,
  RotateCcw,
  Search,
  Sparkles,
  Terminal,
  Wrench,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  clampRightPanelWidth,
  defaultRightPanelWidth,
  RIGHT_PANEL_CHAT_MIN_WIDTH,
  RIGHT_PANEL_COLLAPSE_SNAP,
  RIGHT_PANEL_MIN_WIDTH,
  SIDEBAR_DEFAULT_WIDTH,
} from "@/services/browserLayout";
import { KrythPanelDivider } from "@/kryth/KrythPanelDivider";
import { EmptyState } from "@/components/ui/empty-state-clean";
import { MessageActions } from "@/components/ui/message-actions-clean";
import { ThinkingLoader } from "@/components/ui/thinking-loader-clean";
import { KrythComposer } from "@/kryth/KrythComposer";
import { KrythMarkdown } from "@/kryth/KrythMarkdown";
import { KrythModals } from "@/kryth/KrythModals";
import { KrythRightPanel, RightTab } from "@/kryth/KrythRightPanel";
import { isTauriEnvironment, krythClient, krythNative } from "@/services/krythClient";
import { useKrythStore } from "@/services/krythStore";
import { toast } from "sonner";

function formatDuration(ms: number | null): string {
  if (!ms) return "";
  if (ms < 1000) return `${ms}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function basename(path: string): string {
  return path.split(/[\\/]+/).filter(Boolean).pop() || path;
}

function isBackgroundTool(name: string, toolKind: string): boolean {
  const normalized = name.trim().toLowerCase();
  return (
    toolKind === "task" ||
    /subagent|background|terminal_(start|list|output|stop|restart|spawn)|process/.test(normalized)
  );
}

function isBrowserTool(name: string, toolKind: string): boolean {
  return toolKind === "browser" || /browser/.test(name.toLowerCase());
}

function isEditTool(toolKind: string): boolean {
  return toolKind === "edit" || toolKind === "write" || toolKind === "apply_patch" || toolKind === "multi_write";
}

type ToolItem = {
  callId: string;
  name: string;
  toolKind: string;
  arguments: Record<string, unknown>;
  status: "running" | "completed" | "error";
  output: string | null;
  error: string | null;
  diff: { path: string } | null;
  durationMs: number | null;
  metadata: Record<string, unknown>;
};

type ToolCategory = "explore" | "edit" | "run" | "plan" | "other";

function toolCategory(call: ToolItem): ToolCategory {
  if (call.toolKind === "read" || call.toolKind === "glob" || call.toolKind === "grep" || call.toolKind === "lsp") {
    return "explore";
  }
  if (isEditTool(call.toolKind)) return "edit";
  if (call.toolKind === "bash") return "run";
  if (call.toolKind === "todowrite" || call.name === "plan") return "plan";
  return "other";
}

function toolPath(call: ToolItem): string {
  const args = call.arguments || {};
  return (
    (typeof args.path === "string" && args.path) ||
    (typeof args.file_path === "string" && args.file_path) ||
    (call.diff && call.diff.path) ||
    (typeof call.metadata?.path === "string" && (call.metadata.path as string)) ||
    (typeof call.metadata?.filePath === "string" && (call.metadata.filePath as string)) ||
    ""
  );
}

type ToolGroup =
  | { kind: "single"; call: ToolItem }
  | { kind: "group"; category: ToolCategory; calls: ToolItem[]; summary: string; hints: string[] };

function summarizeGroup(category: ToolCategory, calls: ToolItem[]): { summary: string; hints: string[] } {
  if (category === "explore") {
    const searchCalls = calls.filter((c) => c.toolKind === "glob" || c.toolKind === "grep").length;
    const readPaths = new Set(
      calls
        .filter((c) => c.toolKind === "read")
        .map((c) => toolPath(c))
        .filter(Boolean),
    );
    const readCount = readPaths.size || calls.filter((c) => c.toolKind === "read").length;
    const parts: string[] = [];
    if (readCount > 0) parts.push(`Read ${readCount} file${readCount === 1 ? "" : "s"}`);
    if (searchCalls > 0) parts.push(`Searched ${searchCalls} time${searchCalls === 1 ? "" : "s"}`);
    const hints = Array.from(
      new Set(
        Array.from(readPaths)
          .map((p) => {
            const norm = p.replace(/\\/g, "/");
            const idx = norm.indexOf("/");
            return idx > 0 ? `${norm.slice(0, idx)}/` : "";
          })
          .filter(Boolean),
      ),
    ).slice(0, 3);
    return { summary: parts.join(" · ") || `Explored ${calls.length} steps`, hints };
  }
  if (category === "edit") {
    const paths = new Set(calls.map((c) => toolPath(c)).filter(Boolean));
    const count = paths.size || calls.length;
    return { summary: `Updated ${count} file${count === 1 ? "" : "s"}`, hints: [] };
  }
  if (category === "plan") {
    return { summary: "Updated plan", hints: [] };
  }
  const failed = calls.filter((c) => c.status === "error" || (c.diff == null && c.error)).length;
  const total = calls.length;
  const failures = calls.filter((c) => c.status === "error").length;
  return {
    summary: `Ran ${total} check${total === 1 ? "" : "s"}${failures > 0 ? ` · ${failures} failed` : failed > 0 ? ` · ${failed} failed` : ""}`,
    hints: [],
  };
}

function groupToolCalls(calls: ToolItem[]): ToolGroup[] {
  const groups: ToolGroup[] = [];
  let index = 0;
  while (index < calls.length) {
    const current = calls[index];
    const category = toolCategory(current);
    if (category === "other") {
      groups.push({ kind: "single", call: current });
      index += 1;
      continue;
    }
    let end = index + 1;
    while (end < calls.length && toolCategory(calls[end]) === category) end += 1;
    const run = calls.slice(index, end);
    if (run.length === 1) {
      groups.push({ kind: "single", call: current });
    } else {
      const { summary, hints } = summarizeGroup(category, run);
      groups.push({ kind: "group", category, calls: run, summary, hints });
    }
    index = end;
  }
  return groups;
}

function toolDisplayMeta(call: ToolItem): {
  title: string;
  detail: string;
  Icon: React.ComponentType<{ className?: string }>;
} {
  const args = call.arguments || {};
  const path = toolPath(call);
  const name = (call.name || "").toLowerCase();

  if (call.toolKind === "browser" || isBrowserTool(call.name, call.toolKind)) {
    const action =
      typeof args.action === "string"
        ? args.action
        : typeof call.metadata?.action === "string"
          ? String(call.metadata.action)
          : name.replace(/^browser_/, "");
    const url = typeof args.url === "string" ? args.url : typeof args.goal === "string" ? args.goal : "";
    return {
      title: "Browser",
      detail: [action, url].filter(Boolean).join(" · "),
      Icon: Globe,
    };
  }
  if (call.toolKind === "bash" || name.startsWith("terminal_")) {
    const cmd = typeof args.command === "string" ? args.command.replace(/\s+/g, " ").trim() : "";
    const title = name === "test_runner" ? "Tests" : name.startsWith("terminal_") ? "Terminal" : "Shell";
    return {
      title,
      detail: cmd || (Array.isArray(args.files) ? args.files.join(", ") : name),
      Icon: Terminal,
    };
  }
  if (call.toolKind === "read") {
    return { title: "Read", detail: path ? basename(path) : name, Icon: FileText };
  }
  if (isEditTool(call.toolKind)) {
    return {
      title: call.toolKind === "write" ? "Write" : "Edit",
      detail: path ? basename(path) : name,
      Icon: FileCode2,
    };
  }
  if (call.toolKind === "glob" || call.toolKind === "grep") {
    const pat = typeof args.pattern === "string" ? args.pattern : "";
    return {
      title: call.toolKind === "glob" ? "Find files" : "Search",
      detail: pat || (path ? basename(path) : name),
      Icon: Search,
    };
  }
  if (name === "list_directories") {
    return { title: "List dir", detail: path || ".", Icon: FolderOpen };
  }
  if (call.toolKind === "network" || name === "search" || name === "fetch") {
    const detail =
      typeof args.query === "string" ? args.query : typeof args.url === "string" ? args.url : name;
    return { title: name === "fetch" ? "Fetch" : "Web search", detail, Icon: Globe };
  }
  if (name.startsWith("mcp_")) {
    const detail =
      typeof args.server === "string" ? args.server : typeof args.query === "string" ? args.query : name;
    return { title: "MCP", detail, Icon: Plug };
  }
  if (name.startsWith("subagent_") || name === "parallel_subagents" || isBackgroundTool(call.name, call.toolKind)) {
    const detail =
      typeof args.goal === "string"
        ? args.goal.replace(/\s+/g, " ").trim()
        : typeof call.metadata?.label === "string"
          ? String(call.metadata.label)
          : name.replace(/^subagent_/, "");
    return { title: name === "parallel_subagents" ? "Parallel agents" : "Subagent", detail, Icon: Sparkles };
  }
  if (call.toolKind === "todowrite" || name === "plan") {
    const detail = typeof args.action === "string" ? args.action : "plan";
    return { title: "Plan", detail, Icon: ListChecks };
  }
  if (name === "memory") {
    const detail = [typeof args.action === "string" ? args.action : "", typeof args.key === "string" ? args.key : ""]
      .filter(Boolean)
      .join(" ");
    return { title: "Memory", detail: detail || name, Icon: Database };
  }
  if (name.startsWith("skill_") || call.toolKind === "skill") {
    const detail = typeof args.name === "string" ? args.name : typeof args.query === "string" ? args.query : name;
    return { title: "Skill", detail, Icon: BookOpen };
  }
  return { title: call.name, detail: path ? basename(path) : "", Icon: Wrench };
}

function ToolGroupRow({
  group,
  onOpenFile,
  onFocusBrowser,
  onFocusTasks,
}: {
  group: Extract<ToolGroup, { kind: "group" }>;
  onOpenFile: (path: string) => void;
  onFocusBrowser: () => void;
  onFocusTasks: () => void;
}) {
  const [expanded, setExpanded] = React.useState(false);
  const running = group.calls.some((c) => c.status === "running");
  const errorCount = group.calls.filter((c) => c.status === "error").length;
  const failed = errorCount > 0;
  return (
    <div className="my-0.5" data-testid={`tool-group-${group.category}`}>
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        aria-expanded={expanded}
        className="group flex h-[30px] w-full max-w-full items-center gap-2 rounded-md px-1.5 text-left text-[12px] text-[var(--text-secondary)] transition-colors hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
      >
        {running ? (
          <Loader2 className="size-3.5 shrink-0 animate-spin text-[var(--kryth-brand-link)]" />
        ) : failed ? (
          <AlertCircle className="size-3.5 shrink-0 text-[var(--status-error-text)]" />
        ) : (
          <Check className="size-3.5 shrink-0 text-[var(--status-success-text)]" />
        )}
        <span className="truncate font-medium text-[var(--text-primary)]">{group.summary}</span>
        {group.hints.length > 0 ? (
          <span className="hidden truncate text-[11px] text-[var(--text-muted)] sm:inline">
            {group.hints.join(" · ")}
          </span>
        ) : null}
        <span className="ml-auto flex shrink-0 items-center gap-1.5 text-[11px] text-[var(--text-muted)]">
          <span>{group.calls.length} ops</span>
          {failed ? (
            <span className="font-medium text-[var(--status-error-text)]">{errorCount} failed</span>
          ) : null}
          {expanded ? <ChevronDown className="size-3.5 shrink-0" /> : <ChevronRight className="size-3.5 shrink-0" />}
        </span>
      </button>
      {expanded ? (
        <div className="ml-2.5 mt-0.5 space-y-0.5 border-l border-[var(--border-default)] pl-2">
          {group.calls.map((call) => (
            <ActivityRow
              key={call.callId}
              call={call}
              onOpenFile={onOpenFile}
              onFocusBrowser={onFocusBrowser}
              onFocusTasks={onFocusTasks}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}

const ActivityRow = React.memo(function ActivityRow({
  call,
  onOpenFile,
  onFocusBrowser,
  onFocusTasks,
}: {
  call: ToolItem;
  onOpenFile: (path: string) => void;
  onFocusBrowser: () => void;
  onFocusTasks: () => void;
}) {
  const [expanded, setExpanded] = React.useState(false);
  const [copied, setCopied] = React.useState(false);
  const args = call.arguments || {};
  const path = toolPath(call);
  const { title, detail, Icon } = toolDisplayMeta(call);
  const durationLabel = formatDuration(call.durationMs);
  const exitCode =
    call.metadata && typeof call.metadata.exit_code === "number" ? call.metadata.exit_code : null;
  const isBrowser = call.toolKind === "browser" || isBrowserTool(call.name, call.toolKind);
  const isBg = isBackgroundTool(call.name, call.toolKind);
  const hasAction = (isEditTool(call.toolKind) && Boolean(path)) || isBrowser || isBg;
  const hasDetails =
    Boolean(call.output) ||
    Boolean(call.error) ||
    Boolean(path) ||
    Object.keys(args).length > 0 ||
    exitCode !== null;

  const handleCopy = React.useCallback(
    (event: React.MouseEvent) => {
      event.stopPropagation();
      const text = call.error || call.output || JSON.stringify(args, null, 2);
      void navigator.clipboard?.writeText(text).then(() => {
        setCopied(true);
        window.setTimeout(() => setCopied(false), 1200);
      });
    },
    [call.error, call.output, args],
  );

  const meta = call.metadata || {};
  const trimmedOutput = (call.output || "").trim();
  const isRetryBlocked =
    meta.retry_blocked === true ||
    meta.status === "RETRY_BLOCKED" ||
    /\bStatus:\s*RETRY_BLOCKED\b/i.test(call.error || trimmedOutput);
  const isTimedOut = meta.timed_out === true;
  const isBlocked = isRetryBlocked || meta.blocked === true;
  const looksLikeErrorOutput = /^\s*(?:Error:|Verification failed)/i.test(trimmedOutput);
  const isError = call.status === "error" || isBlocked || isTimedOut || looksLikeErrorOutput;
  const errorLabel = isRetryBlocked ? "Blocked" : isTimedOut ? "Timed out" : isBlocked ? "Blocked" : "Failed";
  const showOutput = Boolean(trimmedOutput) && trimmedOutput !== (call.error || "").trim();
  const headerLabel = path ? path : call.name !== title ? call.name : "";
  const hasVisibleDetails =
    Boolean(call.error) ||
    showOutput ||
    Object.keys(args).length > 0 ||
    exitCode !== null;

  return (
    <div className="my-0.5" data-tool-call={call.callId}>
      <div
        className={cn(
          "flex min-h-[30px] items-center gap-1 rounded-md px-1.5 transition-colors",
          isError
            ? "border-l-2 border-[var(--status-error)] bg-[var(--status-error-bg)] hover:bg-[var(--status-error-bg)]"
            : "hover:bg-[var(--bg-hover)]",
        )}
      >
        <button
          type="button"
          onClick={() => hasDetails && setExpanded((v) => !v)}
          aria-expanded={hasDetails ? expanded : undefined}
          className="flex min-w-0 flex-1 items-center gap-2 py-1 text-left text-[12px] leading-snug"
        >
          <Icon
            className={cn(
              "size-3.5 shrink-0",
              isError ? "text-[var(--status-error)]" : "text-[var(--text-muted)]",
            )}
          />
          <span className="shrink-0 font-medium text-[var(--text-primary)]">{title}</span>
          {detail ? (
            <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-[var(--text-secondary)]">
              {detail}
            </span>
          ) : (
            <span className="flex-1" />
          )}
          <span className="flex shrink-0 items-center gap-1.5 text-[11px]">
            {durationLabel ? (
              <span className="tabular-nums text-[var(--text-muted)]">{durationLabel}</span>
            ) : null}
            {call.status === "running" ? (
              <span className="inline-flex items-center gap-1 text-[var(--kryth-brand-link)]">
                <Loader2 className="size-3 animate-spin" />
                <span className="hidden sm:inline">Running</span>
              </span>
            ) : isError ? (
              <span className="inline-flex items-center gap-1 font-medium text-[var(--status-error-text)]">
                <AlertCircle className="size-3 text-[var(--status-error)]" />
                <span className="hidden sm:inline">{errorLabel}</span>
              </span>
            ) : (
              <Check className="size-3.5 text-[var(--status-success)]" aria-label="Completed" />
            )}
            {hasDetails ? (
              expanded ? (
                <ChevronDown className="size-3.5 text-[var(--text-muted)]" />
              ) : (
                <ChevronRight className="size-3.5 text-[var(--text-muted)]" />
              )
            ) : null}
          </span>
        </button>
        {hasAction ? (
          <button
            type="button"
            onClick={() => {
              if (isEditTool(call.toolKind) && path) onOpenFile(path);
              else if (isBrowser) onFocusBrowser();
              else onFocusTasks();
            }}
            className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-[var(--kryth-brand-link)] hover:bg-[var(--bg-selected)]"
          >
            {isEditTool(call.toolKind) ? "Open" : isBrowser ? "Browser" : "Tasks"}
          </button>
        ) : null}
      </div>
      {expanded && hasVisibleDetails ? (
        <div className="ml-3 mt-1 space-y-1.5 border-l border-[var(--border-default)] py-1 pl-3 text-[11px]">
          <div className="flex items-center justify-between gap-2 text-[var(--text-muted)]">
            <span className="truncate font-mono">
              {headerLabel}
              {exitCode !== null ? `${headerLabel ? " · " : ""}exit ${exitCode}` : ""}
            </span>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex shrink-0 items-center gap-1 rounded px-1.5 py-0.5 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              title="Copy output"
            >
              {copied ? <Check className="size-3 text-[var(--status-success-text)]" /> : <Copy className="size-3" />}
              <span>{copied ? "Copied" : "Copy"}</span>
            </button>
          </div>
          {Object.keys(args).length > 0 ? (
            <pre className="max-h-[120px] overflow-auto rounded-md bg-[var(--bg-subtle)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--text-secondary)]">
              {JSON.stringify(args, null, 2)}
            </pre>
          ) : null}
          {call.error ? (
            <pre className="max-h-[200px] overflow-auto rounded-md border border-[var(--status-error)]/30 bg-[var(--status-error-bg)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--status-error-text)] whitespace-pre-wrap break-words">
              {call.error}
            </pre>
          ) : null}
          {showOutput ? (
            <pre className="max-h-[200px] overflow-auto rounded-md bg-[var(--bg-subtle)] px-2.5 py-1.5 font-mono text-[11px] text-[var(--text-primary)] whitespace-pre-wrap break-words">
              {trimmedOutput}
            </pre>
          ) : null}
        </div>
      ) : null}
    </div>
  );
});

interface KrythExecutionViewProps {
  composerValue: string;
  onComposerChange: (value: string) => void;
  onOpenSettings: () => void;
  onChooseProject: () => void;
  leftPanelWidth?: number;
}

export function KrythExecutionView({
  composerValue,
  onComposerChange,
  onOpenSettings,
  onChooseProject,
  leftPanelWidth = SIDEBAR_DEFAULT_WIDTH,
}: KrythExecutionViewProps) {
  const store = useKrythStore();
  const {
    connected,
    cwd,
    workspaceName,
    sessionId,
    sessions,
    model,
    agentRunning,
    messages,
    planSteps,
    sendPrompt,
    interrupt,
    agentCancel,
    resumeSession,
    refreshCollections,
  } = store;

  const [rightPanelOpen, setRightPanelOpen] = React.useState<boolean>(false);
  const userDismissedRef = React.useRef<boolean>(false);
  const seenBrowserCallIdsRef = React.useRef<Set<string>>(new Set());
  const seenArtifactCallIdsRef = React.useRef<Set<string>>(new Set());
  const seenChangedFilePathsRef = React.useRef<Set<string>>(new Set());
  const lastBrowserUrlRef = React.useRef<string>(store.browserUrl || "");
  const lastSessionIdRef = React.useRef<string | null>(sessionId);
  const [rightPanelWidth, setRightPanelWidth] = React.useState<number>(() => {
    if (typeof window === "undefined") return 461;
    try {
      const stored = window.localStorage.getItem("kryth.rightPanelWidth");
      if (stored) {
        const parsed = Number(stored);
        if (Number.isFinite(parsed)) {
          return clampRightPanelWidth(parsed, Math.max(0, window.innerWidth - leftPanelWidth), RIGHT_PANEL_CHAT_MIN_WIDTH);
        }
      }
    } catch {
      // ignore
    }
    return defaultRightPanelWidth(window.innerWidth, leftPanelWidth);
  });
  const layoutRef = React.useRef<HTMLDivElement | null>(null);
  const [rightPanelDragging, setRightPanelDragging] = React.useState(false);
  const rightDragRef = React.useRef<{ startX: number; startWidth: number; layoutWidth: number } | null>(null);

  React.useEffect(() => {
    if (rightPanelDragging) return;
    try {
      window.localStorage.setItem("kryth.rightPanelWidth", String(Math.round(rightPanelWidth)));
    } catch {
      // ignore
    }
  }, [rightPanelWidth, rightPanelDragging]);

  const [browserExpanded, setBrowserExpanded] = React.useState(false);
  const [tabs, setTabs] = React.useState<RightTab[]>([]);
  const [activeTabId, setActiveTabId] = React.useState<string | null>(null);
  const [editingTitle, setEditingTitle] = React.useState("");
  const [showReasoning, setShowReasoning] = React.useState(true);
  const [showSummaryBar, setShowSummaryBar] = React.useState(true);
  const [summaryExpanded, setSummaryExpanded] = React.useState(false);
  const changedFileList = React.useMemo(() => Object.values(store.changedFiles || {}), [store.changedFiles]);
  React.useEffect(() => {
    if (agentRunning || changedFileList.length > 0 || planSteps.length > 0) {
      setShowSummaryBar(true);
    }
  }, [agentRunning, changedFileList.length, planSteps.length]);
  const summaryCounts = `${changedFileList.filter((f) => f.is_new_file).length} created · ${changedFileList.filter((f) => !f.is_new_file).length} modified`;
  const timelineEndRef = React.useRef<HTMLDivElement | null>(null);
  const messagesScrollRef = React.useRef<HTMLDivElement | null>(null);

  const sessionTitle =
    sessions.find((session) => session.session_id === sessionId)?.title ||
    (sessionId ? `Session ${sessionId.slice(0, 8)}` : "New Task");

  const allToolCalls = React.useMemo(
    () => messages.flatMap((message) => message.toolCalls),
    [messages],
  );
  const activeAssistant = [...messages].reverse().find((message) => message.role === "assistant");
  const showWorking =
    agentRunning &&
    (!activeAssistant ||
      (!activeAssistant.text.trim() &&
        !activeAssistant.reasoning.trim() &&
        activeAssistant.toolCalls.length === 0));

  const latestRunningCall = [...allToolCalls].reverse().find((call) => call.status === "running");
  const latestError = [...messages]
    .reverse()
    .find((m) => m.role === "system" || m.toolCalls.some((c) => c.status === "error"));
  const executionPhase = agentRunning
    ? latestRunningCall
      ? latestRunningCall.toolKind === "bash"
        ? "Running checks"
        : latestRunningCall.toolKind === "read" ||
            latestRunningCall.toolKind === "glob" ||
            latestRunningCall.toolKind === "grep" ||
            latestRunningCall.toolKind === "lsp"
          ? "Exploring"
          : isEditTool(latestRunningCall.toolKind)
            ? "Editing"
            : isBrowserTool(latestRunningCall.name, latestRunningCall.toolKind)
              ? "Browsing"
              : "Running tools"
      : activeAssistant?.reasoning && !activeAssistant?.text
        ? "Thinking"
        : "Planning"
    : messages.length === 0
      ? null
      : latestError && (latestError.role === "system" || latestError.toolCalls.some((c) => c.status === "error"))
        ? "Failed"
        : "Completed";
  const summaryStatus = agentRunning ? "Running" : executionPhase === "Failed" ? "Failed" : executionPhase === "Completed" ? "Completed" : "Ready";

  const renderToolCalls = (calls: typeof allToolCalls) =>
    groupToolCalls(calls).map((group) =>
      group.kind === "single" ? (
        <ActivityRow
          key={group.call.callId}
          call={group.call}
          onOpenFile={handleOpenFile}
          onFocusBrowser={handleFocusBrowser}
          onFocusTasks={handleFocusTasks}
        />
      ) : (
        <ToolGroupRow
          key={`group-${group.calls[0].callId}`}
          group={group}
          onOpenFile={handleOpenFile}
          onFocusBrowser={handleFocusBrowser}
          onFocusTasks={handleFocusTasks}
        />
      ),
    );
  const lastMessage = messages[messages.length - 1];
  const lastActivityLength = lastMessage
    ? lastMessage.text.length + lastMessage.reasoning.length + lastMessage.toolCalls.length
    : 0;

  const ensureTab = React.useCallback((tab: RightTab) => {
    setTabs((current) => {
      if (current.some((item) => item.id === tab.id)) return current;
      return [...current, tab];
    });
  }, []);

  const openRightPanel = React.useCallback((tabId?: string, clearDismiss = false) => {
    if (clearDismiss) {
      userDismissedRef.current = false;
    } else if (userDismissedRef.current) {
      return;
    }
    setRightPanelOpen(true);
    if (tabId) setActiveTabId(tabId);
  }, []);

  const closeRightPanel = React.useCallback(() => {
    userDismissedRef.current = true;
    setRightPanelOpen(false);
    setBrowserExpanded(false);
  }, []);

  const finishRightDrag = React.useCallback(() => {
    rightDragRef.current = null;
    setRightPanelDragging(false);
    document.body.classList.remove("kryth-resizing");
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
    window.dispatchEvent(new Event("kryth:layout-resize-end"));
    if (typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => window.dispatchEvent(new Event("kryth:layout-resize-end")));
    }
  }, []);

  React.useEffect(() => {
    if (!rightPanelDragging) return;
    const onMove = (event: PointerEvent) => {
      const drag = rightDragRef.current;
      if (!drag) return;
      const rawWidth = drag.startWidth + (drag.startX - event.clientX);
      if (rawWidth < RIGHT_PANEL_COLLAPSE_SNAP) {
        closeRightPanel();
        finishRightDrag();
        return;
      }
      const layoutWidth = layoutRef.current?.getBoundingClientRect().width ?? drag.layoutWidth;
      setRightPanelWidth(clampRightPanelWidth(rawWidth, layoutWidth, RIGHT_PANEL_CHAT_MIN_WIDTH));
    };
    const onUp = () => finishRightDrag();
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    return () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
    };
  }, [rightPanelDragging, finishRightDrag, closeRightPanel]);

  React.useEffect(() => {
    return () => {
      document.body.classList.remove("kryth-resizing");
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    };
  }, []);

  const startRightDrag = React.useCallback(
    (event: React.PointerEvent<HTMLDivElement>) => {
      event.preventDefault();
      rightDragRef.current = {
        startX: event.clientX,
        startWidth: rightPanelWidth,
        layoutWidth: layoutRef.current?.getBoundingClientRect().width ?? window.innerWidth,
      };
      setRightPanelDragging(true);
      document.body.classList.add("kryth-resizing");
      document.body.style.cursor = "col-resize";
      document.body.style.userSelect = "none";
    },
    [rightPanelWidth],
  );

  const resetRightPanelWidth = React.useCallback(() => {
    const mainWidth = layoutRef.current?.getBoundingClientRect().width ?? Math.max(0, window.innerWidth - leftPanelWidth);
    const target = defaultRightPanelWidth(window.innerWidth, leftPanelWidth);
    setRightPanelWidth(clampRightPanelWidth(target, mainWidth, RIGHT_PANEL_CHAT_MIN_WIDTH));
  }, [leftPanelWidth]);

  const onRightDividerKeyDown = React.useCallback(
    (event: React.KeyboardEvent<HTMLDivElement>) => {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
      event.preventDefault();
      const mainWidth = layoutRef.current?.getBoundingClientRect().width ?? Math.max(0, window.innerWidth - leftPanelWidth);
      const nextRaw = rightPanelWidth + (event.key === "ArrowLeft" ? 24 : -24);
      if (nextRaw < RIGHT_PANEL_COLLAPSE_SNAP) {
        closeRightPanel();
        window.dispatchEvent(new Event("kryth:layout-resize-end"));
        return;
      }
      setRightPanelWidth(clampRightPanelWidth(nextRaw, mainWidth, RIGHT_PANEL_CHAT_MIN_WIDTH));
    },
    [rightPanelWidth, leftPanelWidth, closeRightPanel],
  );

  React.useEffect(() => {
    const closePanel = () => closeRightPanel();
    const toggleExpand = () => setBrowserExpanded((value) => !value);
    window.addEventListener("kryth:close-right-panel", closePanel);
    window.addEventListener("kryth:toggle-right-panel-expand", toggleExpand);
    return () => {
      window.removeEventListener("kryth:close-right-panel", closePanel);
      window.removeEventListener("kryth:toggle-right-panel-expand", toggleExpand);
    };
  }, [closeRightPanel]);

  React.useEffect(() => {
    const syncPanelForLayout = () => {
      const rect = layoutRef.current?.getBoundingClientRect();
      if (!rect || rect.width <= 0) return;
      setRightPanelWidth((width) => clampRightPanelWidth(width, rect.width, RIGHT_PANEL_CHAT_MIN_WIDTH));
    };
    syncPanelForLayout();
    const observer = typeof ResizeObserver !== "undefined" && layoutRef.current
      ? new ResizeObserver(() => syncPanelForLayout())
      : null;
    if (observer && layoutRef.current) observer.observe(layoutRef.current);
    window.addEventListener("resize", syncPanelForLayout);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", syncPanelForLayout);
    };
  }, []);

  React.useEffect(() => {
    const el = messagesScrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [messages.length, agentRunning, lastActivityLength]);

  React.useEffect(() => {
    if (lastSessionIdRef.current === sessionId) return;
    lastSessionIdRef.current = sessionId;
    userDismissedRef.current = false;
    seenBrowserCallIdsRef.current.clear();
    seenArtifactCallIdsRef.current.clear();
    seenChangedFilePathsRef.current.clear();
    lastBrowserUrlRef.current = "";
    setTabs([]);
    setActiveTabId(null);
    setRightPanelOpen(false);
    setBrowserExpanded(false);
  }, [sessionId]);

  React.useEffect(() => {
    const fileTabs = Object.keys(store.changedFiles);
    let latestNewPath: string | null = null;
    for (const path of fileTabs) {
      ensureTab({ id: `file:${path}`, kind: "file", title: basename(path), path });
      if (!seenChangedFilePathsRef.current.has(path)) {
        seenChangedFilePathsRef.current.add(path);
        latestNewPath = path;
      }
    }
    if (latestNewPath) {
      openRightPanel(`file:${latestNewPath}`);
    }
  }, [store.changedFiles, ensureTab, openRightPanel]);

  React.useEffect(() => {
    const artifactCalls = allToolCalls.filter(
      (call) => call.name === "update_artifact" || call.metadata?.artifact_type,
    );
    let latestNewArtifactId: string | null = null;
    for (const call of artifactCalls) {
      const artifactType =
        typeof call.metadata?.artifact_type === "string"
          ? call.metadata.artifact_type
          : "artifact";
      const title =
        typeof call.metadata?.title === "string"
          ? call.metadata.title
          : `${artifactType}.md`;
      const path =
        typeof call.metadata?.relative_path === "string"
          ? call.metadata.relative_path
          : typeof call.metadata?.file_path === "string"
            ? call.metadata.file_path
            : undefined;
      const content =
        typeof call.metadata?.content === "string" ? call.metadata.content : call.output || "";
      const tabId = `artifact:${call.callId}`;
      ensureTab({
        id: tabId,
        kind: "artifact",
        title,
        path,
        content,
        artifactType,
      });
      if (!seenArtifactCallIdsRef.current.has(call.callId)) {
        seenArtifactCallIdsRef.current.add(call.callId);
        latestNewArtifactId = tabId;
      }
    }
    if (latestNewArtifactId) {
      openRightPanel(latestNewArtifactId);
    }
  }, [allToolCalls, ensureTab, openRightPanel]);

  React.useEffect(() => {
    const browserCalls = allToolCalls.filter((call) => isBrowserTool(call.name, call.toolKind));
    if (browserCalls.length === 0) return;
    ensureTab({ id: "live-browser", kind: "browser", title: "Live Browser" });
    let hasNewBrowserCall = false;
    let hasNewAutonomousTask = false;
    for (const call of browserCalls) {
      if (!seenBrowserCallIdsRef.current.has(call.callId)) {
        seenBrowserCallIdsRef.current.add(call.callId);
        hasNewBrowserCall = true;
        if (call.name === "browser_autonomous_task" && call.status === "running") {
          hasNewAutonomousTask = true;
        }
      }
    }
    if (hasNewBrowserCall) {
      openRightPanel("live-browser", hasNewAutonomousTask);
    }
  }, [allToolCalls, ensureTab, openRightPanel]);

  React.useEffect(() => {
    const nextUrl = (store.browserUrl || "").trim();
    if (!nextUrl || nextUrl === lastBrowserUrlRef.current) return;
    lastBrowserUrlRef.current = nextUrl;
    ensureTab({ id: "live-browser", kind: "browser", title: "Live Browser" });
    openRightPanel("live-browser", true);
  }, [store.browserUrl, ensureTab, openRightPanel]);

  React.useEffect(() => {
    if (allToolCalls.some((call) => isBackgroundTool(call.name, call.toolKind))) {
      ensureTab({ id: "background-tasks", kind: "tasks", title: "Background Tasks" });
    }
  }, [allToolCalls, ensureTab]);

  const handleOpenFile = React.useCallback(
    (path: string) => {
      ensureTab({ id: `file:${path}`, kind: "file", title: basename(path), path });
      openRightPanel(`file:${path}`, true);
    },
    [ensureTab, openRightPanel],
  );

  const handleFocusBrowser = React.useCallback(() => {
    ensureTab({ id: "live-browser", kind: "browser", title: "Live Browser" });
    openRightPanel("live-browser", true);
  }, [ensureTab, openRightPanel]);

  const handleFocusTasks = React.useCallback(() => {
    ensureTab({ id: "background-tasks", kind: "tasks", title: "Background Tasks" });
    openRightPanel("background-tasks", true);
  }, [ensureTab, openRightPanel]);

  const handleSend = async (text: string) => {
    if (!text.trim() || agentRunning) return;
    onComposerChange("");
    try {
      await sendPrompt(text);
      const sid = useKrythStore.getState().sessionId;
      if (sid) {
        const current = sessions.find((s) => s.session_id === sid)?.title || "";
        const generic = !current || current === "New Task" || current.startsWith("Session ") || current === "Current task";
        if (generic) {
          const derived = text.trim().slice(0, 60);
          if (derived) {
            try {
              await krythClient.renameSession(sid, derived);
              await refreshCollections();
            } catch {
              // ignore rename failures
            }
          }
        }
      }
    } catch (err) {
      onComposerChange(text);
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleStop = () => {
    void agentCancel();
  };

  const handleCloseTab = (id: string) => {
    const next = tabs.filter((tab) => tab.id !== id);
    setTabs(next);
    if (next.length === 0) {
      closeRightPanel();
      setActiveTabId(null);
    } else if (activeTabId === id) {
      setActiveTabId(next[next.length - 1].id);
    }
  };

  const handleRenameSession = async () => {
    if (!sessionId) return;
    const trimmed = editingTitle.trim();
    setEditingTitle("");
    if (!trimmed) return;
    try {
      await krythClient.renameSession(sessionId, trimmed);
      await refreshCollections();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleToggleRightPanel = () => {
    if (rightPanelOpen) {
      closeRightPanel();
      return;
    }
    userDismissedRef.current = false;
    if (tabs.length === 0) {
      setTabs([
        { id: "live-browser", kind: "browser", title: "Live Browser" },
        { id: "background-tasks", kind: "tasks", title: "Background Tasks" },
      ]);
      setActiveTabId("live-browser");
    }
    setRightPanelOpen(true);
  };

  return (
    <div className="flex h-full w-full min-h-0 flex-col overflow-hidden bg-[var(--bg-main)] text-[var(--text-primary)]" data-testid="kryth-execution-view">
      <div ref={layoutRef} className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
        <div
          data-testid="kryth-chat-pane"
          className={cn(
            rightPanelOpen && browserExpanded
              ? "hidden"
              : "flex min-h-0 min-w-[380px] flex-1 basis-0 flex-col overflow-hidden bg-[var(--bg-main)]",
          )}
        >
          <div className="flex h-12 w-full shrink-0 items-center justify-between border-b border-[var(--border-default)] bg-[var(--bg-main)]/95 px-4 backdrop-blur-sm md:px-6 lg:px-8">
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <FolderOpen className="size-4 shrink-0 text-[var(--text-secondary)]" />
              <span className="hidden max-w-[110px] shrink truncate text-[12px] text-[var(--text-secondary)] sm:inline">
                {workspaceName}
              </span>
              <ChevronRight className="hidden size-3.5 shrink-0 text-[var(--text-secondary)] sm:inline" />
              {editingTitle ? (
                <input
                  autoFocus
                  value={editingTitle}
                  onChange={(event) => setEditingTitle(event.target.value)}
                  onBlur={() => void handleRenameSession()}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") void handleRenameSession();
                    if (event.key === "Escape") setEditingTitle("");
                  }}
                  className="h-7 min-w-[160px] rounded-md border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2 text-[13px] font-medium text-[var(--text-primary)]"
                />
              ) : (
                <button
                  type="button"
                  onClick={() => setEditingTitle(sessionTitle)}
                  className="min-w-0 flex-1 truncate text-left text-[13px] font-medium text-[var(--text-primary)] hover:underline"
                  title={`${sessionTitle} — click to rename`}
                >
                  {sessionTitle}
                </button>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <button
                type="button"
                onClick={() => setShowReasoning((value) => !value)}
                aria-pressed={showReasoning}
                data-testid="reasoning-toggle"
                className={cn(
                  "t-press inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-[11px] transition-colors",
                  showReasoning
                    ? "border-[var(--border-default)] bg-[var(--bg-selected)] text-[var(--kryth-brand-link)]"
                    : "border-transparent text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                )}
                title={showReasoning ? "Hide reasoning" : "Show reasoning"}
              >
                {showReasoning ? <Eye className="size-3.5" /> : <EyeOff className="size-3.5" />}
                <span>Reasoning</span>
              </button>
              <button
                type="button"
                onClick={handleToggleRightPanel}
                className="t-press flex h-8 w-8 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                title={rightPanelOpen ? "Close right panel" : "Open right panel"}
              >
                {rightPanelOpen ? (
                  <PanelRightClose className="size-4" />
                ) : (
                  <PanelRightOpen className="size-4" />
                )}
              </button>
            </div>
          </div>

          <div ref={messagesScrollRef} className="flex-1 min-h-0 overflow-y-auto px-4 py-5 pb-6 md:px-6 lg:px-8">
            <div className="mx-auto w-full min-w-0 max-w-3xl">
            {messages.length === 0 ? (
              <div className="flex min-h-[320px] items-center justify-center py-16">
                <EmptyState
                  bare
                  icon={<FolderOpen className="size-5" strokeWidth={1.6} />}
                  title="No activity yet"
                  text="Start the task to see KRYTH execution details."
                />
              </div>
            ) : (
              <>
                {messages.map((message) => {
                const hasVisibleContent =
                  message.role !== "assistant" ||
                  Boolean(
                    message.text.trim() ||
                      message.reasoning.trim() ||
                      message.toolCalls.length > 0,
                  );
                if (!hasVisibleContent) return null;
                return (
                <div key={message.id} className="mb-6" data-ui-message>
                  {message.role === "user" ? (
                    <div className="ml-auto max-w-[85%] rounded-2xl rounded-br-md border border-[var(--border-default)] bg-[var(--bg-subtle)] px-4 py-3 text-[13px] leading-[1.55] text-[var(--text-primary)]">
                      {message.text}
                    </div>
                  ) : message.role === "system" ? (
                    (() => {
                      const isInternalNotice =
                        /\[failure learning\]|loop breaker|circuit breaker|strategy-pivot|policy block|duplicate invocation|retry_blocked/i.test(
                          message.text,
                        );
                      if (isInternalNotice) {
                        const summaryLabel = /circuit breaker/i.test(message.text)
                          ? "Stopped after repeated attempts"
                          : /failure learning/i.test(message.text)
                            ? "Adjusted approach after a failed step"
                            : "Retrying with a different approach";
                        return (
                          <details className="group rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-1.5 text-[12px] text-[var(--text-secondary)]">
                            <summary className="flex cursor-pointer list-none items-center gap-2 select-none">
                              <RotateCcw className="size-3.5 shrink-0 text-[var(--status-warning-text)]" />
                              <span className="font-medium text-[var(--text-primary)]">{summaryLabel}</span>
                              <ChevronRight className="ml-auto size-3.5 shrink-0 text-[var(--text-muted)] transition-transform group-open:rotate-90" />
                            </summary>
                            <div className="mt-2 border-t border-[var(--border-default)] pt-2 text-[12px] text-[var(--text-secondary)]">
                              <KrythMarkdown content={message.text} onOpenFile={handleOpenFile} />
                            </div>
                          </details>
                        );
                      }
                      return (
                        <div
                          role="alert"
                          className="rounded-lg border-l-2 border-[var(--status-error)] bg-[var(--status-error-bg)] px-3.5 py-2.5 text-[12px] leading-relaxed text-[var(--status-error-text)]"
                        >
                          <KrythMarkdown content={message.text} onOpenFile={handleOpenFile} />
                        </div>
                      );
                    })()
                  ) : (
                    <div className="space-y-2">
                      {showReasoning && message.reasoning ? (
                        <details className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-3 py-2">
                          <summary className="cursor-pointer text-[12px] font-medium text-[var(--text-secondary)]">
                            {message.streaming && !message.text
                              ? "Thinking..."
                              : `Thought for ${formatDuration(message.reasoningDurationMs) || "a moment"}`}
                          </summary>
                          <div className="mt-2 whitespace-pre-wrap text-[12px] text-[var(--text-secondary)]">
                            {message.reasoning}
                          </div>
                        </details>
                      ) : null}

                      {message.toolCalls.length > 0 ? renderToolCalls(message.toolCalls) : null}

                      {message.text ? (
                        <div className="prose prose-sm max-w-none">
                          <KrythMarkdown content={message.text} onOpenFile={handleOpenFile} />
                          {message.streaming ? (
                            <span className="ml-0.5 inline-block h-3 w-1.5 animate-pulse rounded-full bg-[var(--text-secondary)]" />
                          ) : null}
                        </div>
                      ) : null}
                      {message.text && !message.streaming ? (
                        <MessageActions
                          text={message.text}
                          actions={["copy"]}
                          label="Message actions"
                        />
                      ) : null}
                    </div>
                  )}
                </div>
                );
              })}
              </>
            )}

            {executionPhase ? (
              agentRunning && showWorking ? (
                <div className="mb-3 inline-flex" data-testid="execution-phase">
                  <ThinkingLoader size="sm" phases={["Thinking", "Planning"]} />
                </div>
              ) : (
                <div
                  className={cn(
                    "mb-3 inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium",
                    agentRunning
                      ? "bg-[var(--bg-selected)] text-[var(--kryth-brand-link)]"
                      : executionPhase === "Failed"
                        ? "bg-[var(--status-error)]/10 text-[var(--status-error-text)]"
                        : "bg-[var(--status-success)]/10 text-[var(--status-success-text)]",
                  )}
                  data-testid="execution-phase"
                >
                  {agentRunning ? (
                    <Loader2 className="size-3 animate-spin" />
                  ) : executionPhase === "Failed" ? (
                    <span>✕</span>
                  ) : (
                    <Check className="size-3" />
                  )}
                  {showWorking ? "Thinking" : executionPhase}
                </div>
              )
            ) : null}


            <div ref={timelineEndRef} />
            </div>
          </div>

          <div className="shrink-0 border-t border-[var(--border-default)] bg-[var(--bg-main)] px-4 py-3 md:px-6 lg:px-8">
            <div className="mx-auto w-full min-w-0 max-w-3xl">
              <KrythComposer
                value={composerValue}
                onChange={onComposerChange}
                onSubmit={handleSend}
                onStop={handleStop}
                agentRunning={agentRunning}
                variant="session"
                onChooseProject={onChooseProject}
                onOpenSettings={onOpenSettings}
                executionPhase={executionPhase ?? undefined}
              />
            </div>
          </div>
        </div>

        {rightPanelOpen ? (
          <>
            {!browserExpanded ? (
              <KrythPanelDivider
                active={rightPanelDragging}
                label="Resize browser panel"
                testId="browser-resize-handle"
                valueMin={RIGHT_PANEL_MIN_WIDTH}
                valueMax={Math.max(RIGHT_PANEL_MIN_WIDTH, window.innerWidth - leftPanelWidth - RIGHT_PANEL_CHAT_MIN_WIDTH)}
                valueNow={rightPanelWidth}
                onPointerDown={startRightDrag}
                onDoubleClick={resetRightPanelWidth}
                onKeyDown={onRightDividerKeyDown}
              />
            ) : null}
            <div
              data-testid="kryth-browser-pane"
              className={cn(
                "relative box-border flex min-h-0 min-w-0 shrink-0 flex-col overflow-hidden bg-[var(--bg-main)]",
                browserExpanded && "flex-1",
              )}
              style={
                browserExpanded
                  ? { flex: "1 1 0%", minWidth: 0 }
                  : { width: `${rightPanelWidth}px`, minWidth: RIGHT_PANEL_MIN_WIDTH }
              }
            >
              <KrythRightPanel
                tabs={tabs}
                activeTabId={activeTabId}
                onSelectTab={setActiveTabId}
                onCloseTab={handleCloseTab}
              />
            </div>
          </>
        ) : null}
      </div>

      {rightPanelDragging ? (
        <div
          aria-hidden="true"
          data-testid="kryth-resize-overlay"
          className="fixed inset-0 z-[9998] cursor-col-resize"
        />
      ) : null}

      <KrythModals />
    </div>
  );
}
