/**
 * Unified attachment model, validation, native-to-backend transfer and
 * manifest construction for all seven KRYTH attachment types.
 */

import { krythClient, krythNative, type KrythAttachmentInfo, type KrythFileChunk } from "./krythClient";

export type AttachmentType =
  | "file"
  | "image"
  | "browser_element"
  | "browser_tab"
  | "memory"
  | "skill"
  | "mcp";

export type AttachmentTransferStatus =
  | "attached"
  | "preparing"
  | "transferring"
  | "transferred"
  | "failed"
  | "aborted";

export type AttachmentProcessingStatus =
  | "idle"
  | "pending"
  | "processing"
  | "ready"
  | "partial"
  | "unsupported"
  | "failed";

export interface ComposerAttachment {
  id: string;
  type: AttachmentType;
  label: string;
  sourceId: string;
  mimeType?: string;
  sizeBytes?: number;
  preview?: string;
  /** Native SHA-256 checksum reported by Rust for file/image attachments. */
  checksum?: string;
  transferStatus?: AttachmentTransferStatus;
  processingStatus?: AttachmentProcessingStatus;
  progress?: number;
  error?: string;
  lifecycle?: string;
  /** Browser element context. */
  ref?: string | null;
  selector?: string;
  tag?: string;
  role?: string | null;
  text?: string | null;
  accessible_name?: string | null;
  bounds?: Record<string, number>;
  url?: string | null;
  attributes?: Record<string, string>;
  tabId?: string | null;
  browserSessionId?: string | null;
  comment?: string | null;
  idAttribute?: string;
  className?: string;
  pageTitle?: string;
  outerHTML?: string;
  rect?: { top: number; left: number; width: number; height: number };
  createdAt?: number;
  title?: string;
  snapshot?: string;
  tags?: string;
  /** Skill/MCP/context metadata. */
  slug?: string;
  enabled?: boolean;
}

export const ATTACHMENT_TYPES: AttachmentType[] = [
  "file",
  "image",
  "browser_element",
  "browser_tab",
  "memory",
  "skill",
  "mcp",
];

export const FILE_ATTACHMENT_TYPES = new Set<AttachmentType>(["file", "image"]);

export const TRANSFER_CHUNK_BYTES = 1024 * 1024;

export function isFileAttachment(attachment: Pick<ComposerAttachment, "type">): boolean {
  return FILE_ATTACHMENT_TYPES.has(attachment.type);
}

export function newAttachmentId(prefix = "att"): string {
  const uuid =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return `${prefix}-${uuid}`;
}

export function formatFileSize(bytes?: number): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(bytes < 10 * 1024 * 1024 ? 1 : 0)} MB`;
  return `${(bytes / (1024 * 1024 * 1024)).toFixed(1)} GB`;
}

export function attachmentDedupeKey(attachment: ComposerAttachment): string {
  if (attachment.type === "browser_element") {
    const legacy = attachment as ComposerAttachment & { dataKey?: string };
    return `browser_element:${attachment.selector || attachment.ref || legacy.dataKey || attachment.id}`;
  }
  if (isFileAttachment(attachment)) {
    const identity = attachment.checksum
      ? `sha256:${attachment.checksum}`
      : attachment.sourceId || attachment.id;
    return `${attachment.type}:${attachment.label}:${attachment.sizeBytes ?? ""}:${identity}`;
  }
  return `${attachment.type}:${attachment.sourceId || attachment.id}`;
}

export function attachmentTooltip(attachment: ComposerAttachment): string {
  const parts: string[] = [attachment.label];
  if (attachment.type === "file" || attachment.type === "image") {
    if (attachment.mimeType) parts.push(attachment.mimeType);
    const size = formatFileSize(attachment.sizeBytes);
    if (size) parts.push(size);
    if (attachment.checksum) parts.push(`SHA-256 ${attachment.checksum.slice(0, 16)}…`);
  } else if (attachment.type === "browser_element") {
    if (attachment.selector) parts.push(attachment.selector);
    if (attachment.url) parts.push(attachment.url);
    if (attachment.text) parts.push(attachment.text.slice(0, 80));
    if (attachment.comment) parts.push(`comment: ${attachment.comment}`);
  } else if (attachment.type === "browser_tab") {
    if (attachment.title) parts.push(attachment.title);
    if (attachment.url) parts.push(attachment.url);
  } else if (attachment.type === "memory") {
    if (attachment.tags) parts.push(`tags: ${attachment.tags}`);
  } else if (attachment.type === "skill") {
    parts.push(`Skill: ${attachment.slug || attachment.sourceId}`);
  } else if (attachment.type === "mcp") {
    parts.push(`MCP server: ${attachment.sourceId}`);
  }
  if (attachment.error) parts.push(`Error: ${attachment.error}`);
  return parts.filter(Boolean).join(" · ");
}

export function browserElementLabel(
  element: Pick<ComposerAttachment, "text" | "accessible_name" | "tag" | "label">,
): string {
  const tag = (element.tag || "element").trim();
  const snippetRaw = (element.text || element.accessible_name || "").replace(/\s+/g, " ").trim();
  const snippet = snippetRaw.length > 28 ? `${snippetRaw.slice(0, 27)}…` : snippetRaw;
  const tagLabel = `<${tag}>`;
  return snippet ? `${tagLabel} · ${snippet}` : tagLabel || element.label;
}

export function nativeInfoToAttachment(
  info: KrythAttachmentInfo,
  requestedType?: "file" | "image",
): ComposerAttachment {
  const isImage = /^image\/(png|jpeg|jpg|webp|gif|bmp|svg\+xml|tiff)/i.test(info.mimeType || "");
  const type: AttachmentType = requestedType ?? (isImage ? "image" : "file");
  return {
    id: newAttachmentId(type === "image" ? "img" : "file"),
    type,
    label: info.name,
    sourceId: info.id,
    mimeType: info.mimeType,
    sizeBytes: info.sizeBytes,
    checksum: info.checksum,
    transferStatus: "attached",
    processingStatus: "idle",
    lifecycle: "attached",
  };
}

export function validateAttachmentShape(attachment: ComposerAttachment): { valid: boolean; error?: string } {
  if (!attachment || typeof attachment !== "object") {
    return { valid: false, error: "Invalid attachment." };
  }
  if (!ATTACHMENT_TYPES.includes(attachment.type)) {
    return { valid: false, error: `Unsupported attachment type: ${String(attachment.type)}` };
  }
  if (!attachment.id || !attachment.label || !attachment.sourceId) {
    return { valid: false, error: "Attachment is missing an identifier or label." };
  }
  if (attachment.type === "browser_element") {
    if (!attachment.tag || (!attachment.selector && !attachment.ref)) {
      return { valid: false, error: "Browser element needs a tag and selector/reference." };
    }
  }
  if (attachment.type === "browser_tab") {
    if (!attachment.tabId && !attachment.url) {
      return { valid: false, error: "Browser tab needs a tab id or URL." };
    }
  }
  return { valid: true };
}

export async function validateAttachmentWithNative(
  attachment: ComposerAttachment,
): Promise<{ valid: boolean; error?: string }> {
  const shape = validateAttachmentShape(attachment);
  if (!shape.valid) return shape;
  if (isFileAttachment(attachment)) {
    try {
      const result = await krythNative.validateAttachment(attachment.sourceId);
      if (!result || !result.valid) {
        return { valid: false, error: result?.error || "Attachment file is no longer accessible." };
      }
    } catch (err) {
      return {
        valid: false,
        error: err instanceof Error ? err.message : "Attachment file validation failed.",
      };
    }
  }
  return shape;
}

export function buildAttachmentManifest(attachments: ComposerAttachment[]): Array<Record<string, unknown>> {
  return attachments.map((attachment) => {
    const base: Record<string, unknown> = {
      id: attachment.id,
      type: attachment.type,
      label: attachment.label,
      sourceId: attachment.sourceId,
    };
    if (isFileAttachment(attachment)) {
      base.mimeType = attachment.mimeType || "";
      base.sizeBytes = attachment.sizeBytes ?? 0;
      base.checksum = attachment.checksum || "";
    } else if (attachment.type === "browser_element") {
      base.ref = attachment.ref ?? null;
      base.selector = attachment.selector || "";
      base.tag = attachment.tag || "";
      base.tagName = attachment.tag || "";
      base.role = attachment.role ?? null;
      base.text = attachment.text ?? null;
      base.accessible_name = attachment.accessible_name ?? null;
      base.attributes = attachment.attributes || {};
      base.tabId = attachment.tabId ?? null;
      base.browserSessionId = attachment.browserSessionId ?? null;
      base.url = attachment.url ?? null;
      base.pageTitle = attachment.pageTitle ?? null;
      base.comment = attachment.comment ?? null;
      base.idAttribute = attachment.idAttribute ?? "";
      base.className = attachment.className ?? "";
      base.outerHTML = attachment.outerHTML ?? "";
      base.bounds = attachment.bounds || {};
      base.rect = attachment.rect || attachment.bounds || {};
      base.createdAt = attachment.createdAt ?? null;
    } else {
      for (const key of ["url", "title", "tabId", "snapshot", "selector", "text", "tags"] as const) {
        const value = attachment[key];
        if (typeof value === "string" && value.trim()) base[key] = value;
      }
    }
    return base;
  });
}

// ── Cancellation, staging and transfer ────────────────────────────────────

const controllers = new Map<string, AbortController>();

export function beginAttachmentTransfer(key: string): AbortController {
  controllers.get(key)?.abort();
  const controller = new AbortController();
  controllers.set(key, controller);
  return controller;
}

export function finishAttachmentTransfer(key: string): void {
  controllers.delete(key);
}

export function cancelAttachmentTransfer(key: string): void {
  controllers.get(key)?.abort();
  controllers.delete(key);
}

function throwIfAborted(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new Error("Transfer cancelled.");
  }
}

async function rpcWithRetry<T>(
  action: () => Promise<{ ok: boolean; message?: string; data?: T }>,
  signal: AbortSignal | undefined,
  attempts = 3,
): Promise<{ ok: boolean; message?: string; data?: T }> {
  let last: { ok: boolean; message?: string; data?: T } = {
    ok: false,
    message: "Transfer failed.",
  };
  for (let attempt = 0; attempt < attempts; attempt += 1) {
    throwIfAborted(signal);
    try {
      last = await action();
      if (last.ok) return last;
    } catch (err) {
      last = { ok: false, message: err instanceof Error ? err.message : String(err) };
    }
    if (attempt < attempts - 1) {
      await new Promise((resolve) => setTimeout(resolve, 120 * (attempt + 1)));
      throwIfAborted(signal);
    }
  }
  return last;
}

export interface TransferHooks {
  onUpdate?: (patch: Partial<ComposerAttachment>) => void;
  signal?: AbortSignal;
}

/**
 * Transfer one native file through chunked IPC into the existing Python
 * WebSocket/RPC bridge. Original files are only read through Rust handles.
 */
export async function transferFileAttachment(
  attachment: ComposerAttachment,
  hooks: TransferHooks = {},
): Promise<ComposerAttachment> {
  if (!isFileAttachment(attachment)) return attachment;
  const { onUpdate, signal } = hooks;
  const sourceId = attachment.sourceId;
  throwIfAborted(signal);
  onUpdate?.({ transferStatus: "preparing", progress: 0, error: undefined, lifecycle: "preparing" });

  try {
    const validation = await krythNative.validateAttachment(sourceId);
    if (!validation?.valid) {
      throw new Error(validation?.error || "Attachment file is no longer accessible.");
    }
    const info = await krythNative.inspectAttachment(sourceId);
    if (attachment.checksum && info.checksum && attachment.checksum.toLowerCase() !== info.checksum.toLowerCase()) {
      throw new Error("File changed after selection. Remove and attach it again.");
    }
    if (
      typeof attachment.sizeBytes === "number" &&
      attachment.sizeBytes !== info.sizeBytes
    ) {
      throw new Error("File size changed after selection. Remove and attach it again.");
    }

    onUpdate?.({
      transferStatus: "transferring",
      mimeType: info.mimeType,
      sizeBytes: info.sizeBytes,
      checksum: info.checksum,
      progress: info.sizeBytes === 0 ? 100 : 0,
      lifecycle: "transfer_pending",
    });

    const begin = await rpcWithRetry(
      () =>
        krythClient.attachmentBegin({
          attachmentId: sourceId,
          name: attachment.label,
          mimeType: info.mimeType,
          sizeBytes: info.sizeBytes,
          checksum: info.checksum,
        }),
      signal,
      2,
    );
    if (!begin.ok) {
      throw new Error(begin.message || "The bridge could not start the attachment transfer.");
    }
    const existing = (begin.data as { attachment?: Record<string, unknown> } | undefined)?.attachment;
    if (existing && existing.transferStatus === "transferred") {
      onUpdate?.({
        transferStatus: "transferred",
        progress: 100,
        processingStatus: "pending",
        checksum: String(existing.checksum || info.checksum),
        lifecycle: "transferred",
        error: undefined,
      });
      return { ...attachment, transferStatus: "transferred", progress: 100, checksum: info.checksum };
    }

    let offset = 0;
    while (offset < info.sizeBytes) {
      throwIfAborted(signal);
      const chunk: KrythFileChunk = await krythNative.readAttachmentChunk(
        sourceId,
        offset,
        TRANSFER_CHUNK_BYTES,
      );
      if ((!chunk || chunk.bytesRead <= 0) && !chunk?.eof) {
        throw new Error("Native file read returned no data before the end of the file.");
      }
      if (chunk.bytesRead > 0) {
        const sent = await rpcWithRetry(
          () =>
            krythClient.attachmentChunk({
              attachmentId: sourceId,
              offset,
              dataBase64: chunk.dataBase64,
            }),
          signal,
        );
        if (!sent.ok) {
          throw new Error(sent.message || "The bridge rejected an attachment chunk.");
        }
        offset += chunk.bytesRead;
        const progress = info.sizeBytes > 0 ? Math.min(99, Math.round((offset / info.sizeBytes) * 100)) : 100;
        onUpdate?.({ progress });
      }
      if (chunk.eof && chunk.bytesRead <= 0) break;
    }

    throwIfAborted(signal);
    const finish = await rpcWithRetry(
      () =>
        krythClient.attachmentFinish({
          attachmentId: sourceId,
          checksum: info.checksum,
        }),
      signal,
      2,
    );
    if (!finish.ok) {
      throw new Error(finish.message || "The bridge could not finalize the attachment transfer.");
    }
    const record = (finish.data as { attachment?: Record<string, unknown> } | undefined)?.attachment;
    if (record && record.checksum && String(record.checksum).toLowerCase() !== info.checksum.toLowerCase()) {
      throw new Error("Checksum verification failed after transfer.");
    }
    if (record && typeof record.sizeBytes === "number" && record.sizeBytes !== info.sizeBytes) {
      throw new Error("Transferred size does not match the original file.");
    }
    const next: ComposerAttachment = {
      ...attachment,
      mimeType: info.mimeType,
      sizeBytes: info.sizeBytes,
      checksum: info.checksum,
      transferStatus: "transferred",
      processingStatus: "pending",
      lifecycle: "transferred",
      progress: 100,
      error: undefined,
    };
    onUpdate?.({
      transferStatus: "transferred",
      processingStatus: "pending",
      lifecycle: "transferred",
      progress: 100,
      error: undefined,
    });
    return next;
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    const cancelled = signal?.aborted || /cancelled/i.test(message);
    if (!cancelled) {
      await krythClient.attachmentAbort({ attachmentId: sourceId }).catch(() => undefined);
    } else {
      await krythClient.attachmentAbort({ attachmentId: sourceId }).catch(() => undefined);
    }
    onUpdate?.({
      transferStatus: cancelled ? "aborted" : "failed",
      lifecycle: "failed",
      error: message,
    });
    throw err instanceof Error ? err : new Error(message);
  }
}

function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  const step = 0x8000;
  for (let index = 0; index < bytes.length; index += step) {
    binary += String.fromCharCode(...bytes.subarray(index, index + step));
  }
  return btoa(binary);
}

/**
 * Stage dropped or pasted browser File objects through Rust's temporary
 * staging directory. Only bounded chunks cross the IPC boundary.
 */
export async function stageBrowserFile(
  file: File,
  hooks: TransferHooks = {},
): Promise<ComposerAttachment> {
  const { onUpdate, signal } = hooks;
  const label = file.name || "pasted-file";
  throwIfAborted(signal);
  onUpdate?.({ transferStatus: "preparing", progress: 0, lifecycle: "preparing", error: undefined });
  let stagedId: string | null = null;
  try {
    const staged = await krythNative.stageAttachmentBegin(
      label,
      file.type || "",
      file.size,
      null,
    );
    stagedId = staged.id;
    let offset = 0;
    const chunkSize = 512 * 1024;
    while (offset < file.size) {
      throwIfAborted(signal);
      const buffer = await file.slice(offset, offset + chunkSize).arrayBuffer();
      const bytes = new Uint8Array(buffer);
      const dataBase64 = bytesToBase64(bytes);
      await krythNative.stageAttachmentChunk(staged.id, offset, dataBase64);
      offset += bytes.length;
      if (bytes.length === 0) break;
      onUpdate?.({
        transferStatus: "transferring",
        progress: file.size > 0 ? Math.min(99, Math.round((offset / file.size) * 100)) : 100,
      });
    }
    const info = await krythNative.stageAttachmentFinish(staged.id);
    stagedId = null;
    const preview = /^image\//i.test(info.mimeType || "") ? URL.createObjectURL(file) : undefined;
    const attachment = nativeInfoToAttachment(info);
    attachment.preview = preview;
    onUpdate?.({
      id: attachment.id,
      type: attachment.type,
      label: attachment.label,
      sourceId: attachment.sourceId,
      mimeType: attachment.mimeType,
      sizeBytes: attachment.sizeBytes,
      checksum: attachment.checksum,
      preview: attachment.preview,
      transferStatus: "attached",
      lifecycle: "attached",
      progress: 100,
      error: undefined,
    });
    return attachment;
  } catch (err) {
    if (stagedId) {
      await krythNative.stageAttachmentAbort(stagedId).catch(() => false);
    }
    const message = err instanceof Error ? err.message : String(err);
    onUpdate?.({
      transferStatus: signal?.aborted ? "aborted" : "failed",
      lifecycle: "failed",
      error: message,
    });
    throw err instanceof Error ? err : new Error(message);
  }
}

/** Small helper for tests and contextual pickers. */
export function isAbortError(err: unknown): boolean {
  return err instanceof Error && /cancelled|abort/i.test(err.message);
}
