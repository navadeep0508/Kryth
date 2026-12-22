import * as React from "react";
import { createPortal } from "react-dom";
import { ArrowUp, AtSign, BookOpen, ChevronDown, ChevronUp, Crosshair, File as FileIcon, FileText, Globe, Image as ImageIcon, Paperclip, Plug, Sparkles, Square, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { krythClient, krythNative, isTauriEnvironment } from "@/services/krythClient";
import { useKrythStore } from "@/services/krythStore";
import { openOverlay, closeOverlay } from "@/services/useBrowserOverlayGuard";
import { useComposerAttachments } from "@/services/useComposerAttachments";
import {
  attachmentTooltip,
  formatFileSize,
  isFileAttachment,
} from "@/services/attachments";
import { toast } from "sonner";
import { listen } from "@tauri-apps/api/event";
import type { KrythProviderInfo, KrythProviderModel } from "@/services/krythClient";

export type AssistantModeId = "autonomous" | "browser" | "code" | "audit";

export interface AssistantModeOption {
  id: AssistantModeId;
  label: string;
  backendMode: string;
}

export const ASSISTANT_MODES: AssistantModeOption[] = [
  { id: "autonomous", label: "Autonomous Agent", backendMode: "auto" },
  { id: "browser", label: "Browser Agent", backendMode: "auto" },
  { id: "code", label: "Code & Diff", backendMode: "accept-edits" },
  { id: "audit", label: "Audit & Verify", backendMode: "plan" },
];

export function assistantModeBackend(id: AssistantModeId): string {
  return ASSISTANT_MODES.find((mode) => mode.id === id)?.backendMode ?? "auto";
}

interface KrythComposerProps {
  value: string;
  onChange: (value: string) => void;
  onSubmit: (text: string) => void;
  onStop?: () => void;
  placeholder?: string;
  agentRunning?: boolean;
  disabled?: boolean;
  variant?: "hero" | "session";
  onChooseProject?: () => void;
  onOpenSettings?: () => void;
  executionPhase?: string;
}

export function KrythComposer({
  value,
  onChange,
  onSubmit,
  onStop,
  placeholder = "Ask anything, @ to mention files, / for actions, or describe a browser/coding task...",
  agentRunning = false,
  disabled = false,
  variant = "hero",
  onChooseProject,
  onOpenSettings,
  executionPhase,
}: KrythComposerProps) {
  const { model, provider, providers, cwd, workspaceName, changedFiles, planSteps, pendingUserInput, submitUserInput, memories, skills, mcpServers, browserTabs, activeBrowserTabId, attachmentTransferBusy } =
    useKrythStore();
  const attachmentsApi = useComposerAttachments();
  const attachments = attachmentsApi.attachments;
  const [mentionQuery, setMentionQuery] = React.useState("");
  const [mentionOpen, setMentionOpen] = React.useState(false);
  const [mentionMemories, setMentionMemories] = React.useState<Array<{ id: number; text: string }>>([]);
  const [files, setFiles] = React.useState<string[]>([]);
  const [summaryExpanded, setSummaryExpanded] = React.useState(false);
  const [dismissed, setDismissed] = React.useState(false);
  const [attachMenuOpen, setAttachMenuOpen] = React.useState(false);
  const [dragOver, setDragOver] = React.useState(false);
  const attachMenuRef = React.useRef<HTMLDivElement | null>(null);
  const [modelPickerOpen, setModelPickerOpen] = React.useState(false);
  const [modelPickerQuery, setModelPickerQuery] = React.useState("");
  const [modelPickerProviders, setModelPickerProviders] = React.useState<KrythProviderInfo[]>([]);
  const [modelPickerPosition, setModelPickerPosition] = React.useState<{
    top: number;
    left: number;
    width: number;
    maxHeight: number;
    placement: "up" | "down";
  } | null>(null);
  const modelPickerButtonRef = React.useRef<HTMLButtonElement | null>(null);
  const modelPickerMenuRef = React.useRef<HTMLDivElement | null>(null);
  const textareaRef = React.useRef<HTMLTextAreaElement | null>(null);

  React.useEffect(() => {
    const onFocus = () => {
      const textarea = textareaRef.current;
      if (!textarea) return;
      textarea.focus();
      const len = textarea.value.length;
      try {
        textarea.setSelectionRange(len, len);
      } catch {
        // ignore
      }
    };
    window.addEventListener("kryth:focus-composer", onFocus);
    return () => window.removeEventListener("kryth:focus-composer", onFocus);
  }, []);
  const fileInputRef = React.useRef<HTMLInputElement | null>(null);

  // Overlay guard: hide the docked WebView2 when composer overlays are open
  // to prevent native z-index collisions.
  React.useEffect(() => {
    if (mentionOpen) openOverlay("mention"); else closeOverlay("mention");
  }, [mentionOpen]);
  React.useEffect(() => {
    if (attachMenuOpen) openOverlay("attach"); else closeOverlay("attach");
  }, [attachMenuOpen]);
  React.useEffect(() => {
    if (modelPickerOpen) openOverlay("model"); else closeOverlay("model");
  }, [modelPickerOpen]);

  // A provider can only serve a chat turn once it has credentials (or is a
  // local runtime). Until then the picker offers the Models & Keys settings.
  const hasConfiguredProvider = providers.some(
    (item) => item.connected === true || item.configured === true || item.is_local === true,
  );

  // Options the dropdown will render (configured providers × enabled models,
  // after the search filter) so we can show a real empty state.
  const modelPickerOptionCount = modelPickerProviders.reduce((total, item) => {
    if (!(item.connected === true || item.configured === true || item.is_local === true)) return total;
    const query = modelPickerQuery.trim().toLowerCase();
    const providerId = item.id ?? item.name;
    return (
      total +
      (item.models ?? [])
        .filter((entry): entry is KrythProviderModel => typeof entry !== "string")
        .filter((entry) => entry.enabled)
        .filter((entry) =>
          query
            ? `${providerId}/${entry.model_id}`.toLowerCase().includes(query) ||
              `${item.name} ${entry.name}`.toLowerCase().includes(query)
            : true,
        ).length
    );
  }, 0);

  React.useEffect(() => {
    if (!modelPickerOpen) return;
    void krythClient.providerList().then((result) => {
      if (result.ok) setModelPickerProviders(result.data?.providers ?? []);
    }).catch(() => setModelPickerProviders([]));
  }, [modelPickerOpen]);

  const updateModelPickerPosition = React.useCallback(() => {
    const trigger = modelPickerButtonRef.current;
    if (!trigger) return;
    const rect = trigger.getBoundingClientRect();
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const gap = 8;
    const width = Math.min(300, Math.max(200, viewportWidth - gap * 2));
    const spaceBelow = Math.max(0, viewportHeight - rect.bottom);
    const spaceAbove = Math.max(0, rect.top);
    // Flip upward only when the area below is cramped and above is larger.
    const openUp = spaceBelow < 280 && spaceAbove > spaceBelow;
    const maxHeight = Math.max(160, Math.min(380, (openUp ? spaceAbove : spaceBelow) - gap));
    const measuredHeight = modelPickerMenuRef.current?.offsetHeight ?? 340;
    const menuHeight = Math.min(measuredHeight, maxHeight);
    let top = openUp ? rect.top - gap - menuHeight : rect.bottom + gap;
    top = Math.min(Math.max(gap, top), Math.max(gap, viewportHeight - menuHeight - gap));
    const left = Math.min(
      Math.max(gap, rect.right - width),
      Math.max(gap, viewportWidth - width - gap),
    );
    setModelPickerPosition((prev) => {
      if (
        prev &&
        prev.top === top &&
        prev.left === left &&
        prev.width === width &&
        prev.maxHeight === maxHeight &&
        prev.placement === (openUp ? "up" : "down")
      ) {
        return prev;
      }
      return { top, left, width, maxHeight, placement: openUp ? "up" : "down" };
    });
  }, []);

  React.useLayoutEffect(() => {
    if (!modelPickerOpen) return;
    updateModelPickerPosition();
  }, [modelPickerOpen, modelPickerQuery, modelPickerProviders, updateModelPickerPosition]);

  React.useEffect(() => {
    if (!modelPickerOpen) {
      setModelPickerPosition(null);
      return;
    }
    updateModelPickerPosition();
    const onPointerDown = (event: MouseEvent) => {
      const target = event.target as Node;
      if (modelPickerButtonRef.current?.contains(target)) return;
      if (modelPickerMenuRef.current?.contains(target)) return;
      setModelPickerOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setModelPickerOpen(false);
    };
    const onReposition = () => updateModelPickerPosition();
    window.addEventListener("mousedown", onPointerDown);
    window.addEventListener("keydown", onKey);
    window.addEventListener("resize", onReposition);
    window.addEventListener("scroll", onReposition, true);
    const raf = window.requestAnimationFrame(updateModelPickerPosition);
    return () => {
      window.cancelAnimationFrame(raf);
      window.removeEventListener("mousedown", onPointerDown);
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onReposition);
      window.removeEventListener("scroll", onReposition, true);
    };
  }, [modelPickerOpen, updateModelPickerPosition]);

  React.useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "0px";
    const minimum = variant === "hero" ? 40 : 76;
    const maximum = variant === "hero" ? 160 : 240;
    textarea.style.height = `${Math.min(maximum, Math.max(minimum, textarea.scrollHeight))}px`;
  }, [value, variant]);

  const changedFileList = React.useMemo(() => Object.values(changedFiles || {}), [changedFiles]);
  const showSummary =
    !dismissed && (agentRunning || changedFileList.length > 0 || (planSteps?.length ?? 0) > 0);
  const createdCount = changedFileList.filter((f) => f.is_new_file).length;
  const modifiedCount = changedFileList.filter((f) => !f.is_new_file).length;
  const summaryCountParts = [
    createdCount > 0 ? `${createdCount} created` : null,
    modifiedCount > 0 ? `${modifiedCount} modified` : null,
  ].filter(Boolean) as string[];
  const summaryCounts = summaryCountParts.join(" · ");
  const summaryStatus = agentRunning
    ? "Running"
    : (planSteps?.length ?? 0) > 0 &&
        (planSteps?.filter((s) => s.status === "completed" || s.status === "done").length ?? 0) < (planSteps?.length ?? 0)
      ? "Partial"
      : executionPhase === "Failed"
        ? "Failed"
        : executionPhase === "Completed"
          ? "Completed"
          : changedFileList.length > 0
            ? "Completed"
            : "Ready";

  const friendlyModelName = (raw: string): string => {
    if (!raw) return "";
    const base = raw.split("/").pop() || raw;
    return base.length > 18 ? `${base.slice(0, 16)}…` : base;
  };

  const modelPickerLabel = model
    ? friendlyModelName(model) || provider
    : provider
      ? provider
      : hasConfiguredProvider
        ? "Select model"
        : "Configure provider";

  React.useEffect(() => {
    if (!mentionOpen) return;
    let cancelled = false;
    const query = mentionQuery.trim();
    const load = async () => {
      try {
        const memRes = query
          ? await krythClient.searchMemories(query, 12)
          : await krythClient.listMemories(12);
        if (cancelled) return;
        setMentionMemories(memRes.data?.memories ?? []);
      } catch {
        if (!cancelled) setMentionMemories([]);
      }
      if (cwd && query) {
        try {
          const matches = await krythNative.searchWorkspace(cwd, query, 12);
          if (!cancelled) setFiles(matches.map((m) => m.path));
        } catch {
          if (!cancelled) setFiles([]);
        }
      } else if (!cancelled) {
        setFiles([]);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [mentionOpen, mentionQuery, cwd]);

  const insertMention = (text: string) => {
    const cleaned = text.replace(/\s+/g, " ").trim().slice(0, 80);
    if (!cleaned) return;
    onChange(`${value}${value.endsWith(" ") || value === "" ? "" : " "}@${cleaned} `);
    setMentionOpen(false);
    setMentionQuery("");
    textareaRef.current?.focus();
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Escape") {
      if (pendingUserInput) {
        event.preventDefault();
        void submitUserInput(pendingUserInput.request_id, "", true);
        return;
      }
      if (mentionOpen) {
        event.preventDefault();
        setMentionOpen(false);
        setMentionQuery("");
      }
      return;
    }
    if (event.key === "ArrowUp" && value.trim() === "") {
      const lastDraft = window.localStorage.getItem("kryth:last-draft");
      if (lastDraft) {
        event.preventDefault();
        onChange(lastDraft);
      }
      return;
    }
    if (pendingUserInput && /^[1-4]$/.test(event.key) && value.trim() === "") {
      const index = Number(event.key) - 1;
      const opt = pendingUserInput.options?.[index];
      if (opt) {
        event.preventDefault();
        void submitUserInput(pendingUserInput.request_id, pendingUserInput.multi_select ? [opt] : opt, false);
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (pendingUserInput) {
        const trimmed = value.trim();
        if (!trimmed) return;
        void submitUserInput(pendingUserInput.request_id, trimmed, false);
        onChange("");
        return;
      }
      const trimmed = value.trim();
      if (!trimmed || agentRunning || attachmentTransferBusy) return;
      window.localStorage.setItem("kryth:last-draft", trimmed);
      onSubmit(trimmed);
    }
  };

  const handleAttachFiles = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const selected = Array.from(event.target.files ?? []);
    if (!selected.length) return;
    const { errors } = await attachmentsApi.addFiles(selected);
    if (errors.length) toast.error(errors.join("\n"));
    event.target.value = "";
    textareaRef.current?.focus();
  };

  const handlePaste = async (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const files = Array.from(event.clipboardData?.files ?? []);
    if (!files.length) return;
    event.preventDefault();
    const { errors } = await attachmentsApi.addFiles(files);
    if (errors.length) toast.error(errors.join("\n"));
  };

  const handleDrop = async (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragOver(false);
    const files = Array.from(event.dataTransfer?.files ?? []);
    if (!files.length) return;
    const { errors } = await attachmentsApi.addFiles(files);
    if (errors.length) toast.error(errors.join("\n"));
  };

  React.useEffect(() => {
    if (!isTauriEnvironment()) return;
    let unlisten: (() => void) | undefined;
    void listen("attachments-dropped", (event) => {
      const payload = event.payload as { attachments?: Array<Record<string, unknown>>; errors?: Array<{ name: string; error: string }> };
      if (payload?.attachments?.length) {
        attachmentsApi.addNativeFiles(
          payload.attachments.map((item) => ({
            id: String(item.id ?? item.sourceId ?? ""),
            name: String(item.name ?? item.label ?? "file"),
            mimeType: String(item.mimeType ?? item.mime_type ?? "application/octet-stream"),
            sizeBytes: Number(item.sizeBytes ?? item.size_bytes ?? 0),
            checksum: String(item.checksum ?? ""),
          })),
        );
      }
      if (payload?.errors?.length) {
        toast.error(payload.errors.map((item) => `${item.name}: ${item.error}`).join("\n"));
      }
    }).then((fn) => {
      unlisten = fn;
    });
    return () => {
      void unlisten?.();
    };
  }, [attachmentsApi]);

  React.useEffect(() => {
    if (!attachMenuOpen) return;
    const onDown = (event: MouseEvent) => {
      if (attachMenuRef.current && !attachMenuRef.current.contains(event.target as Node)) {
        setAttachMenuOpen(false);
      }
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setAttachMenuOpen(false);
    };
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [attachMenuOpen]);

  return (
    <div
      className={cn(
        "kryth-composer-shell w-full min-w-0 rounded-2xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-1.5 shadow-[var(--shadow-composer)]",
        variant === "hero" && "max-w-[620px]",
      )}
      data-testid="kryth-composer"
    >
      {pendingUserInput ? (
        <div className="mb-1 rounded-xl border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-2 text-[11px] text-[var(--text-primary)]" data-testid="composer-ask-user">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2">
              <span className="size-2 shrink-0 rounded-full bg-[var(--kryth-brand)]" />
              <span className="truncate font-medium">{pendingUserInput.question}</span>
              <span className="shrink-0 text-[var(--text-secondary)]">Waiting for reply</span>
              {(planSteps?.length ?? 0) > 0 ? (
                <span className="shrink-0 text-[var(--text-secondary)]">
                  Plan ({planSteps.filter((s) => s.status === "completed" || s.status === "done").length}/{planSteps.length})
                </span>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => void submitUserInput(pendingUserInput.request_id, "", true)}
              className="t-press shrink-0 rounded-md px-2 py-1 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              title="Skip (Esc)"
            >
              Skip (Esc)
            </button>
          </div>
          {pendingUserInput.options?.length ? (
            <div className="mt-2 flex flex-wrap gap-2">
              {pendingUserInput.options.slice(0, 4).map((opt, index) => (
                <button
                  key={`${opt}-${index}`}
                  type="button"
                  onClick={() => void submitUserInput(pendingUserInput.request_id, pendingUserInput.multi_select ? [opt] : opt, false)}
                  className="t-press inline-flex items-center gap-1.5 rounded-full border border-[var(--border-default)] bg-[var(--bg-panel)] px-3 py-1.5 text-left text-[12px] shadow-[var(--shadow-xs)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-subtle)]"
                >
                  <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-[var(--bg-subtle)] text-[10px] font-semibold text-[var(--text-secondary)]">{index + 1}</span>
                  <span className="truncate">{opt}</span>
                </button>
              ))}
            </div>
          ) : null}
        </div>
      ) : null}

      {showSummary && !pendingUserInput ? (
        <div className="mb-1 rounded-xl border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-1.5 text-[11px] text-[var(--text-primary)]" data-testid="composer-summary-row">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2">
              <span className={cn("size-2 rounded-full", agentRunning ? "animate-pulse bg-[var(--status-running)]" : "bg-[var(--status-success)]")} />
              <span className="truncate font-medium">{summaryStatus}</span>
              {(planSteps?.length ?? 0) > 0 ? (
                <span className="text-[var(--text-secondary)]">
                  Plan ({planSteps.filter((s) => s.status === "completed" || s.status === "done").length}/{planSteps.length})
                </span>
              ) : null}
              {!agentRunning && summaryCounts ? <span className="text-[var(--text-secondary)]">{summaryCounts}</span> : null}
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              {!agentRunning ? (
                <button type="button" onClick={() => setSummaryExpanded((v) => !v)} className="t-press flex size-6 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]" aria-label={summaryExpanded ? "Collapse summary" : "Expand summary"} title={summaryExpanded ? "Collapse summary" : "Expand summary"}>
                  {summaryExpanded ? <ChevronUp className="size-3.5" /> : <ChevronDown className="size-3.5" />}
                </button>
              ) : null}
              <button type="button" onClick={() => setDismissed(true)} className="t-press flex size-6 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]" aria-label="Dismiss summary" title="Dismiss summary">
                <X className="size-3.5" />
              </button>
            </div>
          </div>
          {summaryExpanded && !agentRunning ? (
            <div className="mt-2 max-h-40 overflow-y-auto space-y-1.5">
              {changedFileList.length > 0 ? (
                changedFileList.map((file) => (
                  <div key={file.path} className="flex items-center justify-between gap-2 rounded-lg border border-[var(--border-default)] bg-[var(--bg-panel)] px-2 py-1">
                    <span className="truncate font-mono text-[10px]">{file.path}</span>
                    <span className="shrink-0 text-[10px] text-[var(--text-secondary)]">{file.is_new_file ? "created" : "modified"}</span>
                  </div>
                ))
              ) : (
                <p className="text-[10px] text-[var(--text-secondary)]">No file changes.</p>
              )}
              {(planSteps?.length ?? 0) > 0 ? (
                <div className="space-y-1">
                  {planSteps.map((step, index) => (
                    <div key={step.id || index} className="text-[10px] text-[var(--text-secondary)]">
                      {step.status === "completed" || step.status === "done" ? "✓" : step.status === "in_progress" ? "●" : "○"} {step.title}
                    </div>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      <div
        className={cn("relative rounded-xl p-2.5", dragOver && "ring-1 ring-[var(--kryth-brand-link)]")}
        onDragOver={(event) => {
          event.preventDefault();
          setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(event) => void handleDrop(event)}
      >
        {attachments.length > 0 ? (
          <div
            className="mb-2 flex flex-wrap items-center gap-1.5"
            data-testid={attachments.some((item) => item.type === "browser_element") ? "composer-element-chips" : "composer-attachment-chips"}
          >
            {attachments.map((attachment) => {
              const label = attachment.label;
              const icon = (() => {
                if (attachment.type === "image") {
                  if (attachment.preview) {
                    return <img src={attachment.preview} alt="" className="size-3.5 rounded-sm object-cover" />;
                  }
                  return <ImageIcon className="size-3 shrink-0 text-[var(--kryth-brand-link)]" />;
                }
                if (attachment.type === "file") return <FileText className="size-3 shrink-0 text-[var(--text-secondary)]" />;
                if (attachment.type === "browser_element") return <Crosshair className="size-3 shrink-0 text-[var(--kryth-brand)]" />;
                if (attachment.type === "browser_tab") return <Globe className="size-3 shrink-0 text-[var(--kryth-brand-link)]" />;
                if (attachment.type === "memory") return <Sparkles className="size-3 shrink-0 text-[var(--kryth-brand-link)]" />;
                if (attachment.type === "skill") return <BookOpen className="size-3 shrink-0 text-[var(--kryth-brand-link)]" />;
                if (attachment.type === "mcp") return <Plug className="size-3 shrink-0 text-[var(--kryth-brand-link)]" />;
                return <FileIcon className="size-3 shrink-0 text-[var(--text-secondary)]" />;
              })();
              const busyStatus =
                attachment.transferStatus === "preparing" || attachment.transferStatus === "transferring";
              return (
                <span
                  key={attachment.id}
                  title={attachmentTooltip(attachment)}
                  className="inline-flex max-w-[220px] items-center gap-1 rounded-full border border-[var(--border-default)] bg-[var(--bg-subtle)] py-0.5 pl-2 pr-0.5 text-[11px] text-[var(--text-primary)]"
                >
                  {icon}
                  <span className="truncate">{label}</span>
                  {isFileAttachment(attachment) && attachment.sizeBytes ? (
                    <span className="shrink-0 text-[10px] text-[var(--text-muted)]">{formatFileSize(attachment.sizeBytes)}</span>
                  ) : null}
                  {busyStatus ? (
                    <span className="shrink-0 text-[10px] text-[var(--text-secondary)]">
                      {attachment.progress ?? 0}%
                    </span>
                  ) : null}
                  {attachment.transferStatus === "failed" || attachment.transferStatus === "aborted" ? (
                    <button
                      type="button"
                      onClick={() => void attachmentsApi.retryTransfer(attachment.id)}
                      className="flex size-4 shrink-0 items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                      aria-label={`Retry ${label}`}
                      title="Retry transfer"
                    >
                      ↻
                    </button>
                  ) : null}
                  {busyStatus ? (
                    <button
                      type="button"
                      onClick={() => attachmentsApi.cancelTransfer(attachment.id)}
                      className="flex size-4 shrink-0 items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                      aria-label={`Cancel ${label}`}
                      title="Cancel transfer"
                    >
                      <X className="size-3" />
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => attachmentsApi.removeAttachment(attachment.id)}
                      className="flex size-4 shrink-0 items-center justify-center rounded-full text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                      aria-label={`Remove ${label}`}
                    >
                      <X className="size-3" />
                    </button>
                  )}
                </span>
              );
            })}
          </div>
        ) : null}
        {mentionOpen ? (
          <div className="kryth-popover absolute bottom-full left-0 z-50 mb-2 w-full rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-2 shadow-[var(--shadow-popover)]">
            <input
              autoFocus
              value={mentionQuery}
              onChange={(event) => setMentionQuery(event.target.value)}
              placeholder="Search memories or files..."
              className="mb-2 w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)] outline-none placeholder:text-[var(--text-muted)] focus:border-[var(--kryth-brand-link)]"
            />
            <div className="max-h-64 overflow-y-auto space-y-1">
              {mentionMemories.length === 0 && files.length === 0 ? (
                <p className="px-2 py-1 text-[11px] text-[var(--text-secondary)]">
                  No matches. Type more or open a workspace.
                </p>
              ) : null}
              {mentionMemories.map((memory) => (
                <button
                  key={`memory-${memory.id}`}
                  type="button"
                  onClick={() => insertMention(memory.text)}
                  className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                >
                  <Sparkles className="mt-0.5 size-3.5 shrink-0 text-[var(--kryth-brand-link)]" />
                  <span className="line-clamp-2 text-[var(--text-primary)]">{memory.text}</span>
                </button>
              ))}
              {files.map((path) => (
                <button
                  key={`file-${path}`}
                  type="button"
                  onClick={() => insertMention(path)}
                  className="flex w-full items-start gap-2 rounded-lg px-2 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                >
                  <Paperclip className="mt-0.5 size-3.5 shrink-0 text-[var(--text-secondary)]" />
                  <span className="truncate font-mono text-[var(--text-primary)]">{path}</span>
                </button>
              ))}
            </div>
          </div>
        ) : null}

        <textarea
          ref={textareaRef}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          onPaste={(event) => void handlePaste(event)}
          onKeyDown={handleKeyDown}
          disabled={disabled}
          placeholder={pendingUserInput ? "Type a custom answer..." : placeholder}
          className={cn(
            "w-full resize-none bg-transparent text-[13.5px] leading-[1.55] text-[var(--text-primary)] outline-none focus:outline-none focus-visible:outline-none focus:ring-0 placeholder:text-[var(--text-muted)]",
            variant === "hero" ? "min-h-[40px] max-h-[160px] overflow-y-auto" : "min-h-[76px] max-h-[240px] overflow-y-auto",
          )}
        />

        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          <div className="flex min-w-0 items-center gap-1.5">
            <div ref={attachMenuRef} className="relative shrink-0">
              <button
                type="button"
                onClick={() => setAttachMenuOpen((open) => !open)}
                title="Attach files or context"
                aria-label="Attach file"
                className="t-press flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              >
                <Paperclip className="size-4" />
              </button>
              {attachMenuOpen ? (
                <div className="kryth-popover absolute bottom-full left-0 z-50 mb-2 w-64 max-h-80 overflow-y-auto rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-1.5 shadow-[var(--shadow-popover)]">
                  <button
                    type="button"
                    onClick={() => {
                      setAttachMenuOpen(false);
                      if (isTauriEnvironment()) {
                        void attachmentsApi.pickFiles(cwd || undefined).then(({ errors }) => {
                          if (errors.length) toast.error(errors.join("\n"));
                        });
                      } else {
                        fileInputRef.current?.click();
                      }
                    }}
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                  >
                    <Paperclip className="size-3.5 shrink-0 text-[var(--text-secondary)]" />
                    <span>Attach files…</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      attachmentsApi.addBrowserTab(null);
                      setAttachMenuOpen(false);
                    }}
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                  >
                    <Globe className="size-3.5 shrink-0 text-[var(--kryth-brand-link)]" />
                    <span>Browser tab</span>
                  </button>
                  {memories.length > 0 ? (
                    <div className="mt-1 border-t border-[var(--border-default)] pt-1">
                      <p className="px-2.5 py-1 text-[10px] font-medium  tracking-wide text-[var(--text-muted)]">Memory</p>
                      {memories.slice(0, 8).map((memory) => (
                        <button
                          key={memory.id}
                          type="button"
                          onClick={() => {
                            attachmentsApi.addMemory(memory);
                            setAttachMenuOpen(false);
                          }}
                          className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                        >
                          <Sparkles className="size-3.5 shrink-0 text-[var(--kryth-brand-link)]" />
                          <span className="truncate">{memory.text.slice(0, 48)}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                  {skills.filter((skill) => skill.enabled).length > 0 ? (
                    <div className="mt-1 border-t border-[var(--border-default)] pt-1">
                      <p className="px-2.5 py-1 text-[10px] font-medium  tracking-wide text-[var(--text-muted)]">Skill</p>
                      {skills
                        .filter((skill) => skill.enabled)
                        .slice(0, 8)
                        .map((skill) => (
                          <button
                            key={skill.path || skill.name}
                            type="button"
                            onClick={() => {
                              attachmentsApi.addSkill({ slug: skill.slug, name: skill.name });
                              setAttachMenuOpen(false);
                            }}
                            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                          >
                            <BookOpen className="size-3.5 shrink-0 text-[var(--kryth-brand-link)]" />
                            <span className="truncate">{skill.name}</span>
                          </button>
                        ))}
                    </div>
                  ) : null}
                  {mcpServers.filter((server) => server.enabled).length > 0 ? (
                    <div className="mt-1 border-t border-[var(--border-default)] pt-1">
                      <p className="px-2.5 py-1 text-[10px] font-medium  tracking-wide text-[var(--text-muted)]">MCP</p>
                      {mcpServers
                        .filter((server) => server.enabled)
                        .slice(0, 8)
                        .map((server) => (
                          <button
                            key={server.name}
                            type="button"
                            onClick={() => {
                              attachmentsApi.addMcp({ name: server.name });
                              setAttachMenuOpen(false);
                            }}
                            className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] hover:bg-[var(--bg-hover)]"
                          >
                            <Plug className="size-3.5 shrink-0 text-[var(--kryth-brand-link)]" />
                            <span className="truncate">{server.name}</span>
                          </button>
                        ))}
                    </div>
                  ) : null}
                </div>
              ) : null}
            </div>
            <button
              type="button"
              onClick={() => setMentionOpen((open) => !open)}
              title="Mention files or memory"
              aria-label="Mention files or memory"
              className="t-press flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <AtSign className="size-4" />
            </button>
            <button
              type="button"
              onClick={onChooseProject}
              className="t-press inline-flex h-8 min-w-0 max-w-[180px] shrink items-center gap-1.5 rounded-full border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 text-[11px] text-[var(--text-secondary)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-panel)] hover:text-[var(--text-primary)]"
              title={cwd || "Choose project"}
            >
              <span className="truncate">{workspaceName || "Choose project"}</span>
            </button>
          </div>

          <div className="flex min-w-0 shrink-0 items-center gap-1.5">
            <div className="relative shrink-0">
              <button
                ref={modelPickerButtonRef}
                type="button"
                onClick={() => {
                  // Nothing configured yet: send the user straight to
                  // Settings → Models & Keys instead of an empty dropdown.
                  if (!model && !hasConfiguredProvider && onOpenSettings) {
                    onOpenSettings();
                    return;
                  }
                  setModelPickerPosition(null);
                  setModelPickerOpen((open) => !open);
                }}
                className="t-press inline-flex h-8 max-w-[260px] min-w-0 items-center gap-1.5 rounded-full border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 text-[11px] text-[var(--text-primary)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-panel)]"
                title={
                  model
                    ? `${model} (${provider || "provider"})`
                    : hasConfiguredProvider
                      ? "Select model"
                      : "Configure a provider in Settings → Models & Keys"
                }
                aria-haspopup="listbox"
                aria-expanded={modelPickerOpen}
              >
                <Sparkles className="size-3.5 shrink-0 text-[var(--kryth-brand-link)]" />
                <span
                  className={`min-w-0 flex-1 truncate text-left${modelPickerLabel === "Select model" || modelPickerLabel === "Configure provider" ? " text-[var(--text-secondary)]" : ""}`}
                >
                  {modelPickerLabel}
                </span>
                <ChevronDown className="size-3 shrink-0" />
              </button>
              {modelPickerOpen && typeof document !== "undefined"
                ? createPortal(
                    <div
                      ref={modelPickerMenuRef}
                      role="listbox"
                      aria-label="Select model"
                      data-kryth-model-picker
                      data-placement={modelPickerPosition?.placement ?? "down"}
                      className="kryth-popover fixed z-[1000] flex flex-col overflow-hidden rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] shadow-[var(--shadow-popover)]"
                      style={{
                        top: modelPickerPosition?.top ?? 0,
                        left: modelPickerPosition?.left ?? 0,
                        width: modelPickerPosition?.width ?? 300,
                        maxHeight: modelPickerPosition?.maxHeight ?? 380,
                        visibility: modelPickerPosition ? "visible" : "hidden",
                      }}
                    >
                      <div className="shrink-0 border-b border-[var(--border-default)] p-2">
                        <input
                          autoFocus
                          value={modelPickerQuery}
                          onChange={(event) => setModelPickerQuery(event.target.value)}
                          placeholder="Search providers and models"
                          className="h-8 w-full rounded-lg bg-[var(--bg-subtle)] px-2.5 text-[12px] outline-none"
                        />
                      </div>
                      <div className="min-h-0 flex-1 overflow-y-auto p-1">
                        {modelPickerProviders.flatMap((providerInfo) => {
                          const providerId = providerInfo.id ?? providerInfo.name;
                          // Only configured providers (saved key, env key or
                          // local runtime) can actually serve a chat turn.
                          const usable =
                            providerInfo.connected === true ||
                            providerInfo.configured === true ||
                            providerInfo.is_local === true;
                          if (!usable) return [];
                          const rawModels = providerInfo.models ?? [];
                          const models: KrythProviderModel[] = rawModels
                            .filter((item): item is KrythProviderModel => typeof item !== "string")
                            .filter((item) => item.enabled);
                          return models
                            .filter((item) => {
                              const query = modelPickerQuery.trim().toLowerCase();
                              if (!query) return true;
                              return `${providerId}/${item.model_id}`.toLowerCase().includes(query) ||
                                `${providerInfo.name} ${item.name}`.toLowerCase().includes(query);
                            })
                            .map((item) => (
                              <button
                                key={`${providerId}/${item.model_id}`}
                                type="button"
                                role="option"
                                aria-selected={model === item.model_id}
                                onClick={async () => {
                                  // provider.setActive persists provider + model
                                  // and rebuilds the LLM client for the next turn.
                                  const res = await krythClient.providerSetActive(providerId, item.model_id);
                                  if (!res.ok) throw new Error(res.message || "Could not switch model.");
                                  useKrythStore.setState({ provider: providerId, model: item.model_id });
                                  setModelPickerOpen(false);
                                  await useKrythStore.getState().refreshCollections();
                                }}
                                className="flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left hover:bg-[var(--bg-hover)]"
                              >
                                <span className="min-w-0 flex-1">
                                  <span className="block truncate font-mono text-[11px] text-[var(--text-primary)]">{providerId}/{item.model_id}</span>
                                  <span className="block truncate text-[10px] text-[var(--text-secondary)]">{providerInfo.name}</span>
                                </span>
                                {item.is_free ? <span className="text-[9px] text-[var(--status-success-text)]">Free</span> : null}
                                {item.modalities?.includes("image") ? <span className="text-[9px] text-[var(--text-secondary)]">Vision</span> : null}
                              </button>
                            ));
                        })}
                        {modelPickerOptionCount === 0 ? (
                          <div className="flex flex-col items-center gap-2 px-3 py-6 text-center">
                            <p className="text-[11px] text-[var(--text-secondary)]">
                              {hasConfiguredProvider
                                ? modelPickerQuery.trim()
                                  ? "No models match your search."
                                  : "No enabled models yet — refresh models in Settings."
                                : "No provider configured yet."}
                            </p>
                            {onOpenSettings ? (
                              <button
                                type="button"
                                onClick={() => {
                                  setModelPickerOpen(false);
                                  onOpenSettings();
                                }}
                                className="t-press rounded-full border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-1 text-[11px] text-[var(--text-primary)] hover:bg-[var(--bg-panel)]"
                              >
                                Configure provider
                              </button>
                            ) : null}
                          </div>
                        ) : null}
                      </div>
                    </div>,
                    document.body,
                  )
                : null}
            </div>

            {agentRunning ? (
              <button
                type="button"
                onClick={onStop}
                className="t-press flex h-8 w-8 items-center justify-center rounded-full bg-[var(--text-primary)] text-[var(--bg-main)] shadow-[var(--shadow-sm)]"
                title="Stop agent"
              >
                <Square className="size-3 fill-current" />
              </button>
            ) : (
              <button
                type="button"
                onClick={() => {
                  if (pendingUserInput) {
                    const trimmed = value.trim();
                    if (!trimmed || disabled) return;
                    void submitUserInput(pendingUserInput.request_id, trimmed, false);
                    onChange("");
                    return;
                  }
                  const trimmed = value.trim();
                  if (!trimmed || disabled) return;
                  onSubmit(trimmed);
                }}
                disabled={disabled || attachmentTransferBusy || !value.trim()}
                className={cn(
                  "t-press flex h-8 w-8 items-center justify-center rounded-full transition-colors",
                  disabled || attachmentTransferBusy || !value.trim()
                    ? "bg-[var(--bg-hover)] text-[var(--text-muted)] shadow-none"
                    : "bg-[var(--kryth-brand)] text-white shadow-[var(--shadow-sm)] hover:opacity-90",
                )}
                title="Send"
              >
                <ArrowUp className="size-4" strokeWidth={2.25} />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}