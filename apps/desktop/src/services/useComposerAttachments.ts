import * as React from "react";
import { useKrythStore } from "./krythStore";
import {
  type ComposerAttachment,
  type AttachmentType,
  type AttachmentTransferStatus,
  newAttachmentId,
  attachmentDedupeKey,
  validateAttachmentShape,
  validateAttachmentWithNative,
  nativeInfoToAttachment,
  browserElementLabel,
  formatFileSize,
} from "./attachments";
import { krythNative } from "./krythClient";

export interface UseComposerAttachmentsResult {
  attachments: ComposerAttachment[];
  busy: boolean;
  addAttachment: (attachment: ComposerAttachment) => boolean;
  addAttachments: (attachments: ComposerAttachment[]) => void;
  addFiles: (files: File[] | FileList) => Promise<{ attachments: ComposerAttachment[]; errors: string[] }>;
  addNativeFiles: (infos: Array<{ id: string; name: string; mimeType: string; sizeBytes: number; checksum: string }>) => ComposerAttachment[];
  removeAttachment: (id: string) => void;
  clearAttachments: () => void;
  getAttachments: () => ComposerAttachment[];
  validateAttachment: (attachment: ComposerAttachment) => Promise<{ valid: boolean; error?: string }>;
  pickFiles: (defaultPath?: string) => Promise<{ attachments: ComposerAttachment[]; errors: string[] }>;
  addBrowserElement: (element: Record<string, unknown>) => void;
  addBrowserTab: (tab?: { tab_id?: string; url?: string; title?: string } | null) => void;
  addMemory: (memory: { id: number; text: string; tags?: string | null }) => void;
  addSkill: (skill: { slug?: string; name: string }) => void;
  addMcp: (server: { name: string }) => void;
  cancelTransfer: (id: string) => void;
  retryTransfer: (id: string) => Promise<void>;
}

export function useComposerAttachments(): UseComposerAttachmentsResult {
  const attachments = useKrythStore((state) => state.composerAttachments);
  const legacyElements = useKrythStore((state) => state.elementAttachments);
  const busy = useKrythStore((state) => state.attachmentTransferBusy);
  const addComposerAttachment = useKrythStore((state) => state.addComposerAttachment);
  const addComposerAttachments = useKrythStore((state) => state.addComposerAttachments);
  const removeComposerAttachment = useKrythStore((state) => state.removeComposerAttachment);
  const clearComposerAttachments = useKrythStore((state) => state.clearComposerAttachments);
  const patchComposerAttachment = useKrythStore((state) => state.patchComposerAttachment);
  const addElementAttachment = useKrythStore((state) => state.addElementAttachment);
  const removeElementAttachment = useKrythStore((state) => state.removeElementAttachment);
  const memories = useKrythStore((state) => state.memories);
  const skills = useKrythStore((state) => state.skills);
  const mcpServers = useKrythStore((state) => state.mcpServers);
  const browserTabs = useKrythStore((state) => state.browserTabs);
  const activeBrowserTabId = useKrythStore((state) => state.activeBrowserTabId);

  const effective = React.useMemo(() => {
    const existingKeys = new Set(attachments.map(attachmentDedupeKey));
    const legacy = legacyElements
      .map((el) => {
        const key = el.id ? `id:${el.id}` : el.ref ? `ref:${el.ref}` : `sel:${el.selector}`;
        const tag = (el.tag || "element").trim();
        const snippetRaw = (el.text || el.accessible_name || "").replace(/\s+/g, " ").trim();
        const snippet = snippetRaw.length > 28 ? `${snippetRaw.slice(0, 27)}…` : snippetRaw;
        const label = snippet ? `<${tag}> · ${snippet}` : `<${tag}>`;
        return {
          id: key,
          type: "browser_element" as const,
          label,
          sourceId: key,
          ref: el.ref,
          selector: el.selector,
          tag: el.tag,
          role: el.role,
          text: el.text,
          accessible_name: el.accessible_name,
          bounds: el.bounds,
          url: el.url,
          attributes: el.attributes,
          tabId: el.tabId ?? null,
          browserSessionId: el.browserSessionId ?? null,
          comment: el.comment ?? null,
          idAttribute: el.idAttribute,
          className: el.className,
          pageTitle: el.pageTitle,
          outerHTML: el.outerHTML,
          rect: el.rect,
          createdAt: el.createdAt,
          transferStatus: "attached" as AttachmentTransferStatus,
          processingStatus: "idle" as ComposerAttachment["processingStatus"],
        } satisfies ComposerAttachment;
      })
      .filter((attachment) => !existingKeys.has(attachmentDedupeKey(attachment)));
    return [...attachments, ...legacy];
  }, [attachments, legacyElements]);

  const addAttachment = React.useCallback(
    (attachment: ComposerAttachment) => {
      const shape = validateAttachmentShape(attachment);
      if (!shape.valid) return false;
      addComposerAttachment(attachment);
      return true;
    },
    [addComposerAttachment],
  );

  const addAttachments = React.useCallback(
    (items: ComposerAttachment[]) => {
      addComposerAttachments(items.filter((item) => validateAttachmentShape(item).valid));
    },
    [addComposerAttachments],
  );

  const addFiles = React.useCallback(
    async (files: File[] | FileList) => {
      const list = Array.from(files);
      const added: ComposerAttachment[] = [];
      const errors: string[] = [];
      for (const file of list) {
        try {
          const { stageBrowserFile } = await import("./attachments");
          const attachment = await stageBrowserFile(file, {
            onUpdate: (patch) => {
              // Patching by id is not available until staging finishes; store
              // updates happen after the staged handle exists.
              void patch;
            },
          });
          added.push(attachment);
          addComposerAttachment(attachment);
        } catch (err) {
          errors.push(`${file.name}: ${err instanceof Error ? err.message : String(err)}`);
        }
      }
      return { attachments: added, errors };
    },
    [addComposerAttachment],
  );

  const addNativeFiles = React.useCallback(
    (infos: Array<{ id: string; name: string; mimeType: string; sizeBytes: number; checksum: string }>) => {
      const added = infos.map((info) => nativeInfoToAttachment(info));
      addComposerAttachments(added);
      return added;
    },
    [addComposerAttachments],
  );

  const removeAttachment = React.useCallback(
    (id: string) => {
      const attachment = effective.find((item) => item.id === id);
      if (attachment?.type === "browser_element") {
        removeElementAttachment(id);
      }
      if (attachment && (attachment.type === "file" || attachment.type === "image")) {
        void krythNative.releaseAttachment(attachment.sourceId).catch(() => false);
      }
      removeComposerAttachment(id);
    },
    [effective, removeElementAttachment, removeComposerAttachment],
  );

  const clearAttachments = React.useCallback(() => {
    for (const attachment of effective) {
      if (attachment.type === "file" || attachment.type === "image") {
        void krythNative.releaseAttachment(attachment.sourceId).catch(() => false);
      }
    }
    clearComposerAttachments();
    useKrythStore.getState().clearElementAttachments();
  }, [effective, clearComposerAttachments]);

  const getAttachments = React.useCallback(() => effective, [effective]);

  const validateAttachment = React.useCallback(
    async (attachment: ComposerAttachment) => {
      const result = await validateAttachmentWithNative(attachment);
      patchComposerAttachment(attachment.id, {
        error: result.error,
        transferStatus: result.valid ? attachment.transferStatus : "failed",
      });
      return result;
    },
    [patchComposerAttachment],
  );

  const pickFiles = React.useCallback(
    async (defaultPath?: string) => {
      const result = await krythNative.pickFiles(defaultPath);
      const added = addNativeFiles(result.attachments);
      return { attachments: added, errors: result.errors.map((err) => `${err.name}: ${err.error}`) };
    },
    [addNativeFiles],
  );

  const addBrowserElement = React.useCallback(
    (element: Record<string, unknown>) => {
      addElementAttachment(element as never);
    },
    [addElementAttachment],
  );

  const addBrowserTab = React.useCallback(
    (tab?: { tab_id?: string; url?: string; title?: string } | null) => {
      const target = tab ?? browserTabs.find((item) => item.tab_id === activeBrowserTabId) ?? browserTabs[0];
      if (!target) return;
      const id = `browser-tab-${target.tab_id || target.url || Date.now()}`;
      const label = `Browser: ${target.title || target.url || target.tab_id || "tab"}`;
      addComposerAttachment({
        id,
        type: "browser_tab",
        label,
        sourceId: target.tab_id || target.url || id,
        url: target.url,
        title: target.title,
        tabId: target.tab_id || null,
        transferStatus: "attached",
        processingStatus: "idle",
      });
    },
    [addComposerAttachment, browserTabs, activeBrowserTabId],
  );

  const addMemory = React.useCallback(
    (memory: { id: number; text: string; tags?: string | null }) => {
      const label = `Memory: ${memory.text.slice(0, 48)}`;
      addComposerAttachment({
        id: `memory-${memory.id}`,
        type: "memory",
        label,
        sourceId: String(memory.id),
        text: memory.text,
        tags: memory.tags ?? undefined,
        transferStatus: "attached",
        processingStatus: "idle",
      });
    },
    [addComposerAttachment],
  );

  const addSkill = React.useCallback(
    (skill: { slug?: string; name: string }) => {
      const slug = skill.slug || skill.name;
      addComposerAttachment({
        id: `skill-${slug}`,
        type: "skill",
        label: `Skill: ${skill.name}`,
        sourceId: slug,
        slug,
        transferStatus: "attached",
        processingStatus: "idle",
      });
    },
    [addComposerAttachment],
  );

  const addMcp = React.useCallback(
    (server: { name: string }) => {
      addComposerAttachment({
        id: `mcp-${server.name}`,
        type: "mcp",
        label: `MCP: ${server.name}`,
        sourceId: server.name,
        transferStatus: "attached",
        processingStatus: "idle",
      });
    },
    [addComposerAttachment],
  );

  const cancelTransfer = React.useCallback((id: string) => {
    const attachment = effective.find((item) => item.id === id);
    if (attachment?.type === "file" || attachment?.type === "image") {
      patchComposerAttachment(id, { transferStatus: "aborted", error: "Transfer cancelled." });
    }
  }, [effective, patchComposerAttachment]);

  const retryTransfer = React.useCallback(
    async (id: string) => {
      const attachment = effective.find((item) => item.id === id);
      if (!attachment || (attachment.type !== "file" && attachment.type !== "image")) return;
      patchComposerAttachment(id, {
        transferStatus: "preparing",
        error: undefined,
        progress: 0,
      });
      try {
        const { transferFileAttachment } = await import("./attachments");
        const transferred = await transferFileAttachment(attachment, {
          onUpdate: (patch) => patchComposerAttachment(id, patch),
        });
        patchComposerAttachment(id, transferred);
      } catch (err) {
        patchComposerAttachment(id, {
          transferStatus: /cancelled/i.test(err instanceof Error ? err.message : String(err))
            ? "aborted"
            : "failed",
          error: err instanceof Error ? err.message : String(err),
        });
      }
    },
    [effective, patchComposerAttachment],
  );

  return {
    attachments: effective,
    busy,
    addAttachment,
    addAttachments,
    addFiles,
    addNativeFiles,
    removeAttachment,
    clearAttachments,
    getAttachments,
    validateAttachment: validateAttachmentWithNative,
    pickFiles,
    addBrowserElement,
    addBrowserTab,
    addMemory,
    addSkill,
    addMcp,
    cancelTransfer,
    retryTransfer,
  };
}

// Re-export helper for convenience.
export { browserElementLabel, formatFileSize };
export type { ComposerAttachment, AttachmentType };
