/**
 * Canonical Skills/MCP records for the desktop UI.
 *
 * Mirrors `kryth/bridge/canonical.py` so the renderer deduplicates and sorts
 * records the same way as the Python backend, even if an older bridge returns
 * duplicate or non-canonical data.
 */

import type { KrythMcpServer, KrythSkillItem } from "./krythClient";

export type CatalogKind = "skill" | "mcp";
export type CatalogSource = "builtin" | "global" | "workspace";
export type McpStatus = "disconnected" | "connecting" | "auth_required" | "ready" | "error";
export type SkillStatus = "ready" | "disabled" | "error";

export interface CanonicalSkill {
  id: string;
  kind: "skill";
  source: CatalogSource;
  slug: string;
  name: string;
  description?: string;
  scope?: string;
  enabled: boolean;
  status: SkillStatus;
  error?: string | null;
  path?: string;
  author?: string | null;
  version?: string | null;
  license?: string | null;
}

export interface CanonicalMcpServer {
  id: string;
  kind: "mcp";
  source: CatalogSource;
  slug: string;
  name: string;
  description?: string;
  enabled: boolean;
  status: McpStatus;
  rawStatus?: string;
  error: string | null;
  transport?: string;
  command?: string | null;
  args?: string[];
  url?: string | null;
  connected?: boolean;
  tools?: number;
  auth_required?: boolean;
  auth_type?: string | null;
  authenticated?: boolean;
  last_error?: string | null;
}

const SLUG_RE = /[^a-z0-9._-]+/g;
const SOURCE_RANK: Record<string, number> = { workspace: 0, global: 1, builtin: 2 };

export function catalogSlug(value: unknown): string {
  const raw = String(value ?? "").trim().toLowerCase();
  const slug = raw.replace(SLUG_RE, "-").replace(/^-+|-+$/g, "");
  return slug || "unnamed";
}

export function canonicalId(kind: CatalogKind, source: CatalogSource, slug: string): string {
  return `${kind}:${source}:${slug}`;
}

function skillSource(scope: unknown): CatalogSource {
  const raw = String(scope ?? "").trim().toLowerCase();
  if (raw === "builtin") return "builtin";
  if (raw === "user" || raw === "global") return "global";
  if (raw === "workspace" || raw === "project") return "workspace";
  return "workspace";
}

function mcpSource(source: unknown): CatalogSource {
  const raw = String(source ?? "").trim().toLowerCase();
  if (raw === "builtin" || raw === "workspace" || raw === "global") return raw;
  return "global";
}

export function normalizeMcpStatus(raw: unknown, enabled: boolean, authRequired: boolean): McpStatus {
  const status = String(raw ?? "").trim().toLowerCase();
  if (authRequired || status === "auth_required" || status === "auth-required" || status === "unauthorized") {
    return "auth_required";
  }
  if (status === "connected" || status === "ready" || status === "ok") return "ready";
  if (status === "connecting" || status === "starting" || status === "initializing") return "connecting";
  if (status === "error" || status === "failed" || status === "failure" || status === "crashed" || status.includes("error")) {
    return "error";
  }
  if (!enabled) return "disconnected";
  return "disconnected";
}

export function normalizeSkill<T extends Record<string, unknown>>(record: T): CanonicalSkill & T {
  const name = String(record.name ?? record.slug ?? "unnamed").trim() || "unnamed";
  const source = skillSource(record.source ?? record.scope);
  const slug = String(record.slug ?? catalogSlug(name));
  const enabled = record.enabled !== false;
  const error = (record.error as string | null | undefined) ?? null;
  const status: SkillStatus = error ? "error" : enabled ? "ready" : "disabled";
  return {
    ...record,
    id: canonicalId("skill", source, slug),
    kind: "skill",
    source,
    slug,
    name,
    enabled,
    status,
    error,
  } as CanonicalSkill & T;
}

export function normalizeMcpServer<T extends Record<string, unknown>>(record: T): CanonicalMcpServer & T {
  const name = String(record.name ?? record.slug ?? "unnamed").trim() || "unnamed";
  const source = mcpSource(record.source);
  const slug = String(record.slug ?? catalogSlug(name));
  const enabled = record.enabled !== false;
  const authRequired = Boolean(record.auth_required);
  const rawStatus = String(record.status ?? "disconnected");
  const status = normalizeMcpStatus(rawStatus, enabled, authRequired);
  const error = (record.error as string | null | undefined) || (record.last_error as string | null | undefined) || null;
  return {
    ...record,
    id: canonicalId("mcp", source, slug),
    kind: "mcp",
    source,
    slug,
    name,
    enabled,
    status,
    rawStatus,
    error,
    connected: status === "ready",
  } as CanonicalMcpServer & T;
}

function dedupeById<T extends { id: string; source: CatalogSource; slug: string }>(items: T[]): T[] {
  const kept = new Map<string, T>();
  for (const item of items) {
    if (!kept.has(item.id)) kept.set(item.id, item);
  }
  return [...kept.values()].sort((a, b) => {
    const rank = (SOURCE_RANK[a.source] ?? 9) - (SOURCE_RANK[b.source] ?? 9);
    if (rank !== 0) return rank;
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  });
}

export function normalizeSkills(items: KrythSkillItem[] | null | undefined): (KrythSkillItem & CanonicalSkill)[] {
  if (!Array.isArray(items)) return [];
  return dedupeById(
    items
      .filter((item): item is KrythSkillItem => Boolean(item) && typeof item === "object")
      .map((item) => normalizeSkill(item as unknown as Record<string, unknown>) as unknown as KrythSkillItem & CanonicalSkill),
  );
}

export function normalizeMcpServers(items: KrythMcpServer[] | null | undefined): (KrythMcpServer & CanonicalMcpServer)[] {
  if (!Array.isArray(items)) return [];
  return dedupeById(
    items
      .filter((item): item is KrythMcpServer => Boolean(item) && typeof item === "object")
      .map((item) => normalizeMcpServer(item as unknown as Record<string, unknown>) as unknown as KrythMcpServer & CanonicalMcpServer),
  );
}

export interface FlexProviderModel {
  modelId: string;
  name: string;
  contextLimit?: number;
  modalities: Array<"text" | "image" | "pdf">;
  supportsTools: boolean;
  isFree: boolean;
  enabled: boolean;
  custom?: boolean;
}

export function mergeFlexProviderModels(
  liveModelIds: string[],
  defaults: string[],
  overrides: FlexProviderModel[] = [],
): FlexProviderModel[] {
  const ids = liveModelIds.length > 0 ? liveModelIds : defaults;
  const overrideById = new Map(overrides.map((model) => [model.modelId, model]));
  const merged = new Map<string, FlexProviderModel>();
  for (const modelId of ids) {
    const override = overrideById.get(modelId);
    merged.set(modelId, override ?? {
      modelId,
      name: modelId,
      modalities: ["text"],
      supportsTools: false,
      isFree: modelId.toLowerCase().includes(":free"),
      enabled: true,
    });
  }
  for (const override of overrides) {
    if (override.custom && !merged.has(override.modelId)) {
      merged.set(override.modelId, override);
    }
  }
  return [...merged.values()];
}

export const MCP_STATUS_LABELS: Record<McpStatus, string> = {
  disconnected: "Disconnected",
  connecting: "Connecting",
  auth_required: "Auth required",
  ready: "Ready",
  error: "Error",
};
