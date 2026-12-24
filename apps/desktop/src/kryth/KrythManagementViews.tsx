import * as React from "react";
import {
  Activity,
  CalendarClock,
  Check,
  Database,
  Clipboard,
  Eye,
  EyeOff,
  ExternalLink,
  FileDiff,
  History,
  KeyRound,
  Loader2,
  Plug,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Server,
  Shield,
  Sparkles,

  Trash2,
  Wrench,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state-clean";
import { Switch } from "@/components/ui/switch";

import { cn } from "@/lib/utils";
import {
  krythClient,
  krythNative,
  type KrythMcpServer,
  type KrythProviderInfo,
  type KrythProviderModel,
  type KrythSkillItem,
} from "@/services/krythClient";
import {
  MCP_STATUS_LABELS,
  normalizeMcpServer,
  normalizeMcpServers,
  normalizeSkill,
  normalizeSkills,
  type McpStatus,
} from "@/services/krythCatalog";
import { useKrythStore } from "@/services/krythStore";
import { KrythSettingsView } from "./KrythSettingsView";

export function KrythManagementViews({
  initialTab = "settings",
}: {
  activeProvider?: string;
  activeModel?: string;
  onModeChange?: (mode: string) => void;
  onModelChange?: (model: string) => void;
  onRefresh?: () => void;
  initialTab?: "settings" | "skills" | "mcp" | "memory" | "automations";
} = {}) {
  if (initialTab === "skills") return <KrythSkillsView />;
  if (initialTab === "mcp") return <KrythMcpView />;
  if (initialTab === "memory") return <KrythMemoryView />;
  if (initialTab === "automations") {
    return (
      <div className="h-full overflow-y-auto bg-[var(--bg-main)]" data-testid="kryth-automations-view">
        <div className="mx-auto max-w-5xl space-y-5 px-5 py-6 sm:px-7">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="min-w-0">
              <h1 className="text-[18px] font-semibold text-[var(--text-primary)]">Automations</h1>
              <p className="text-[12px] text-[var(--text-secondary)]">
                Scheduled and background runs for KRYTH tasks.
              </p>
            </div>
            <span className="rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-panel)] px-2.5 py-1 text-[11px] font-medium text-[var(--text-secondary)]">
              Not implemented
            </span>
          </div>
          <EmptyState
            icon={<CalendarClock className="size-5" strokeWidth={1.6} />}
            title="Automations are not available yet"
            text="Start tasks from the New Task composer, or run the Python bridge with an external scheduler. No background automation runs silently today."
          />
        </div>
      </div>
    );
  }
  return <KrythSettingsView />;
}

// ── Skills Management ─────────────────────────────────────────────────────────
type SkillSourceName = "builtin" | "global" | "workspace";

const SOURCE_LABELS: Record<SkillSourceName, string> = {
  workspace: "Workspace",
  global: "Global",
  builtin: "Builtin",
};

function skillSourceOf(skill: KrythSkillItem): SkillSourceName {
  if (skill.source === "builtin" || skill.source === "global" || skill.source === "workspace") {
    return skill.source;
  }
  if (skill.scope === "builtin") return "builtin";
  if (skill.scope === "global") return "global";
  return "workspace";
}

function skillKeyOf(skill: KrythSkillItem): string {
  return skill.id ?? `skill:${skillSourceOf(skill)}:${skill.name.trim().toLowerCase()}`;
}

function mcpKeyOf(server: KrythMcpServer): string {
  return server.id ?? `mcp:${server.source ?? "global"}:${server.name.trim().toLowerCase()}`;
}

export function KrythSkillsView() {
  const { skills, refreshCollections } = useKrythStore();
  const [name, setName] = React.useState("");
  const [scope, setScope] = React.useState<"project" | "global">("project");
  const [content, setContent] = React.useState(
    "---\nname: my-skill\ndescription: Custom workflow skill for KRYTH\n---\n\n# Instructions\n",
  );
  const [busy, setBusy] = React.useState<string | null>(null);
  const [feedback, setFeedback] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [rowErrors, setRowErrors] = React.useState<Record<string, string>>({});
  const [search, setSearch] = React.useState("");
  const [sourceFilter, setSourceFilter] = React.useState<"all" | SkillSourceName>("all");
  const [drawerOpen, setDrawerOpen] = React.useState(false);
  const [addMenuOpen, setAddMenuOpen] = React.useState(false);

  React.useEffect(() => {
    if (!drawerOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setDrawerOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerOpen]);

  const clearRowError = (key: string) =>
    setRowErrors((prev) => {
      if (!(key in prev)) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });

  const toggleSkill = async (rawSkill: KrythSkillItem) => {
    const skill = normalizeSkill(rawSkill as unknown as Record<string, unknown>) as unknown as KrythSkillItem;
    const key = skillKeyOf(skill);
    const nextEnabled = !skill.enabled;
    clearRowError(key);
    setBusy(key);
    setError(null);
    const previous = useKrythStore.getState().skills;
    // Optimistic update; rolled back if the backend rejects the change.
    useKrythStore.setState({
      skills: previous.map((item) => {
        if (skillKeyOf(item) !== key) return item;
        const optimistic = { ...item, enabled: nextEnabled };
        return {
          ...optimistic,
          status: optimistic.error ? "error" : nextEnabled ? "ready" : "disabled",
        } as KrythSkillItem;
      }),
    });
    try {
      const res = await krythClient.toggleSkill(skill.name, nextEnabled);
      if (!res.ok) throw new Error(res.message || `Could not update skill "${skill.name}".`);
      await refreshCollections();
    } catch (err) {
      useKrythStore.setState({ skills: previous });
      setRowErrors((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : String(err),
      }));
    } finally {
      setBusy(null);
    }
  };

  const installSkill = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !content.trim()) return;
    setBusy("install");
    setError(null);
    setFeedback(null);
    try {
      const res = await krythClient.installSkill(name.trim(), content, scope);
      if (!res.ok) throw new Error(res.message || `Could not install skill "${name.trim()}".`);
      setFeedback(`Installed skill "${name.trim()}" (${scope}).`);
      setName("");
      await refreshCollections();
      setDrawerOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const removeSkill = async (skill: KrythSkillItem) => {
    const key = skillKeyOf(skill);
    clearRowError(key);
    setBusy(key);
    setError(null);
    try {
      const res = await krythClient.removeSkill(skill.name);
      if (!res.ok) throw new Error(res.message || `Could not remove skill "${skill.name}".`);
      setFeedback(`Removed skill "${skill.name}".`);
      await refreshCollections();
    } catch (err) {
      setRowErrors((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : String(err),
      }));
    } finally {
      setBusy(null);
    }
  };

  const refreshSkills = async () => {
    setError(null);
    try {
      await krythClient.reloadSkills();
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const canonicalSkills = React.useMemo(() => normalizeSkills(skills) as KrythSkillItem[], [skills]);
  const query = search.trim().toLowerCase();
  const visibleSkills = canonicalSkills.filter((skill) => {
    if (query && !`${skill.name} ${skill.description ?? ""}`.toLowerCase().includes(query)) return false;
    if (sourceFilter !== "all" && skillSourceOf(skill) !== sourceFilter) return false;
    return true;
  });
  const groups: SkillSourceName[] = ["workspace", "global", "builtin"];

  return (
    <div className="h-full overflow-y-auto bg-[var(--bg-main)]" data-testid="kryth-skills-view">
      <div className="mx-auto w-full max-w-4xl space-y-5 px-5 py-6 sm:px-7" inert={drawerOpen ? true : undefined}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-[18px] font-semibold text-[var(--text-primary)]">Skills</h1>
            <p className="text-[12px] text-[var(--text-secondary)]">
              Workspace, global and built-in agent skills managed by kryth-bridge.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search skills..."
              aria-label="Search skills"
              className="h-8 w-52 rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-panel)] px-3 text-[12px] text-[var(--text-primary)] outline-none focus:border-[var(--kryth-brand)]"
            />
            <button
              type="button"
              onClick={() => void refreshSkills()}
              className="flex h-8 w-8 items-center justify-center rounded-[6px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
              title="Reload skills"
              aria-label="Reload skills"
            >
              <RefreshCw className="size-3.5" />
            </button>
            <div className="relative">
              <button
                type="button"
                onClick={() => setAddMenuOpen((v) => !v)}
                className="inline-flex h-8 items-center gap-1.5 rounded-[6px] bg-[var(--text-primary)] px-3 text-[12px] font-medium text-white hover:bg-[#1F2937]"
              >
                <Plus className="size-3.5" /> Add
              </button>
              {addMenuOpen ? (
                <div className="kryth-popover absolute right-0 top-full z-30 mt-1 w-44 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-1 shadow-[var(--shadow-popover)]">
                  <button
                    type="button"
                    className="flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-[12px] text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
                    onClick={() => {
                      setAddMenuOpen(false);
                      setDrawerOpen(true);
                    }}
                  >
                    Install Skill
                  </button>
                </div>
              ) : null}
            </div>
          </div>
        </div>

        <div className="flex items-center gap-1.5">
          {(["all", "workspace", "global", "builtin"] as const).map((filter) => (
            <button
              key={filter}
              type="button"
              onClick={() => setSourceFilter(filter)}
              aria-pressed={sourceFilter === filter}
              className={cn(
                "rounded-[6px] px-2.5 py-1 text-[11.5px] font-medium transition-colors",
                sourceFilter === filter
                  ? "bg-[var(--bg-hover)] text-[var(--text-primary)]"
                  : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
              )}
            >
              {filter === "all" ? "All" : SOURCE_LABELS[filter]}
            </button>
          ))}
        </div>

        {error ? (
          <div role="alert" className="rounded-xl border border-[var(--status-error)]/30 bg-[var(--status-error)]/10 px-4 py-2.5 text-[12px] text-[var(--status-error-text)]">
            {error}
          </div>
        ) : null}
        {feedback ? (
          <div className="rounded-xl border border-[var(--status-success)]/30 bg-[var(--status-success)]/10 px-4 py-2.5 text-[12px] text-[var(--status-success-text)]">
            {feedback}
          </div>
        ) : null}

        {visibleSkills.length === 0 ? (
          <EmptyState
            icon={<Sparkles className="size-5" strokeWidth={1.6} />}
            title={
              query
                ? "No skills match this search."
                : sourceFilter !== "all"
                  ? "No skills in this source."
                  : "No skills are installed yet."
            }
            text={
              query || sourceFilter !== "all"
                ? "Change the search or source filter to see more skills."
                : "Use Add to install a workspace or global skill."
            }
          />
        ) : (
          <div className="space-y-6">
            {groups.map((group) => {
              const items = visibleSkills.filter((skill) => skillSourceOf(skill) === group);
              if (items.length === 0) return null;
              return (
                <section key={group} aria-label={`${SOURCE_LABELS[group]} skills`}>
                  <div className="mb-2 text-[13px] font-semibold text-[var(--text-primary)]">
                    {SOURCE_LABELS[group]} ›
                  </div>
                  <div className="divide-y divide-[var(--border-default)]">
                    {items.map((skill) => {
                      const key = skillKeyOf(skill);
                      const source = skillSourceOf(skill);
                      const status =
                        skill.status ?? (skill.error ? "error" : skill.enabled ? "ready" : "disabled");
                      const statusLabel =
                        status === "ready" ? "Enabled" : status === "error" ? "Error" : "Disabled";
                      return (
                        <div key={key} data-skill-id={key} className="flex items-start gap-3.5 py-2.5">
                          <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-[6px] bg-[var(--bg-subtle)]">
                            <Sparkles className="size-4 text-[var(--text-secondary)]" />
                          </div>
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="truncate text-[13px] font-semibold text-[var(--text-primary)]">
                                {skill.name}
                              </span>
                              {status === "error" ? (
                                <span className="rounded bg-[var(--status-error-bg)] px-1.5 py-0.5 text-[10px] font-medium text-[var(--status-error-text)]">
                                  {statusLabel}
                                </span>
                              ) : null}
                            </div>
                            <p className="truncate text-[12px] text-[var(--text-secondary)]">
                              {skill.description || "Skill package"}
                            </p>
                            {skill.error ? (
                              <p className="text-[11px] text-[var(--status-error-text)]">{skill.error}</p>
                            ) : null}
                            {rowErrors[key] ? (
                              <p role="alert" className="text-[11px] text-[var(--status-error-text)]">
                                {rowErrors[key]}
                              </p>
                            ) : null}
                          </div>
                          <div className="flex items-center gap-2">
                            {busy === key ? (
                              <Loader2 className="size-4 animate-spin text-[var(--text-muted)]" />
                            ) : (
                              <Switch
                                checked={Boolean(skill.enabled)}
                                disabled={busy === key}
                                aria-label={`${skill.enabled ? "Disable" : "Enable"} skill ${skill.name}`}
                                onCheckedChange={() => void toggleSkill(skill)}
                              />
                            )}
                            {source !== "builtin" ? (
                              <button
                                type="button"
                                aria-label={`Remove skill ${skill.name}`}
                                disabled={busy === key}
                                onClick={() => void removeSkill(skill)}
                                title="Remove skill"
                                className="flex h-8 w-8 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--status-error-text)] disabled:opacity-50"
                              >
                                <Trash2 className="size-3.5" />
                              </button>
                            ) : null}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </section>
              );
            })}
          </div>
        )}

        {drawerOpen ? (
          <div className="fixed inset-0 z-50 flex justify-end bg-black/30">
            <div
              role="dialog"
              aria-modal="true"
              aria-label="Install Skill"
              className="h-full w-full max-w-md overflow-y-auto bg-[var(--bg-panel)] p-5 shadow-[var(--shadow-popover)]"
            >
              <div className="mb-4 flex items-center justify-between">
                <h2 className="text-[15px] font-semibold text-[var(--text-primary)]">Install Skill</h2>
                <button
                  type="button"
                  onClick={() => setDrawerOpen(false)}
                  className="text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                >
                  Esc
                </button>
              </div>
              <form onSubmit={(e) => void installSkill(e)} className="space-y-3">
                <div className="space-y-1">
                  <label htmlFor="skill-slug" className="text-[11px] text-[var(--text-secondary)]">
                    Skill Slug
                  </label>
                  <input
                    id="skill-slug"
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="code-reviewer"
                    className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 font-mono text-[12px] text-[var(--text-primary)]"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="skill-scope" className="text-[11px] text-[var(--text-secondary)]">
                    Scope
                  </label>
                  <select
                    id="skill-scope"
                    value={scope}
                    onChange={(e) => setScope(e.target.value as "project" | "global")}
                    className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)]"
                  >
                    <option value="project">Workspace</option>
                    <option value="global">Global</option>
                  </select>
                </div>
                <div className="space-y-1">
                  <label htmlFor="skill-content" className="text-[11px] text-[var(--text-secondary)]">
                    SKILL.md Content
                  </label>
                  <textarea
                    id="skill-content"
                    rows={12}
                    value={content}
                    onChange={(e) => setContent(e.target.value)}
                    className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-2 font-mono text-[11px] text-[var(--text-primary)]"
                  />
                </div>
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      setName("my-skill");
                      setContent(
                        "---\nname: my-skill\ndescription: Custom workflow skill for KRYTH\n---\n\n# Instructions\n",
                      );
                    }}
                    className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-[12px] text-[var(--text-primary)]"
                  >
                    Use Template
                  </button>
                  <button
                    type="submit"
                    disabled={busy === "install" || !name.trim()}
                    className="rounded-lg bg-[var(--text-primary)] px-3 py-1.5 text-[12px] font-medium text-[var(--bg-panel)] disabled:opacity-50"
                  >
                    {busy === "install" ? "Installing..." : "Install Skill"}
                  </button>
                </div>
              </form>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}

// ── MCP Servers Management ────────────────────────────────────────────────────
export function KrythMcpView() {
  const { mcpServers, refreshCollections } = useKrythStore();
  const [name, setName] = React.useState("");
  const [transport, setTransport] = React.useState<"stdio" | "http" | "sse">("stdio");
  const [command, setCommand] = React.useState("");
  const [argsText, setArgsText] = React.useState("");
  const [url, setUrl] = React.useState("");
  const [search, setSearch] = React.useState("");
  const [busy, setBusy] = React.useState<string | null>(null);
  const [statusNote, setStatusNote] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [rowErrors, setRowErrors] = React.useState<Record<string, string>>({});
  const [catalogQuery, setCatalogQuery] = React.useState("");
  const [catalog, setCatalog] = React.useState<any[]>([]);
  const [catalogLoading, setCatalogLoading] = React.useState(false);
  const [catalogError, setCatalogError] = React.useState<string | null>(null);
  const [installingId, setInstallingId] = React.useState<string | null>(null);

  const clearRowError = (key: string) =>
    setRowErrors((prev) => {
      if (!(key in prev)) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });

  const loadCatalog = React.useCallback(async (query: string) => {
    setCatalogLoading(true);
    setCatalogError(null);
    try {
      const res = await krythClient.searchMcpCatalog(query.trim() || undefined, 60);
      if (!res.ok) throw new Error(res.message || "Catalog search failed.");
      setCatalog(Array.isArray(res.data?.servers) ? res.data.servers : []);
    } catch (err) {
      setCatalogError(err instanceof Error ? err.message : String(err));
    } finally {
      setCatalogLoading(false);
    }
  }, []);

  React.useEffect(() => {
    const handle = window.setTimeout(() => void loadCatalog(catalogQuery), 300);
    return () => window.clearTimeout(handle);
  }, [catalogQuery, loadCatalog]);

  const installCatalogServer = async (server: any) => {
    const id = String(server.canonicalName || server.id);
    setInstallingId(id);
    setError(null);
    try {
      const res = await krythClient.addMcp({
        name: id,
        transport: server.transport === "stdio" ? "stdio" : server.transport,
        command: server.command || undefined,
        args: Array.isArray(server.args) ? server.args : [],
        url: server.url || undefined,
        enabled: true,
      });
      if (!res.ok) throw new Error(res.message || `Could not install ${server.name}.`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setInstallingId(null);
    }
  };

  const runServerOp = async (
    serverName: string,
    key: string,
    fn: () => Promise<{ ok: boolean; message?: string; data?: unknown }>,
    message?: string,
  ) => {
    clearRowError(key);
    setBusy(key);
    setError(null);
    if (message) setStatusNote(null);
    try {
      const res = await fn();
      if (!res.ok) throw new Error(res.message || `Operation failed for "${serverName}".`);
      if (message) {
        setStatusNote(message);
      } else {
        setStatusNote(
          `${serverName}: ${res.message || JSON.stringify(res.data ?? { ok: res.ok })}`,
        );
      }
      await refreshCollections();
    } catch (err) {
      setRowErrors((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : String(err),
      }));
    } finally {
      setBusy(null);
    }
  };

  const toggleServer = async (rawSrv: KrythMcpServer) => {
    const srv = normalizeMcpServer(rawSrv as unknown as Record<string, unknown>) as unknown as KrythMcpServer;
    const key = mcpKeyOf(srv);
    const nextEnabled = !srv.enabled;
    clearRowError(key);
    setBusy(key);
    setError(null);
    const previous = useKrythStore.getState().mcpServers;
    useKrythStore.setState({
      mcpServers: previous.map((item) =>
        item.name === srv.name
          ? ({
              ...item,
              enabled: nextEnabled,
              status: nextEnabled ? "connecting" : "disconnected",
              connected: false,
            } as KrythMcpServer)
          : item,
      ),
    });
    try {
      const res = await krythClient.toggleMcp(srv.name, nextEnabled);
      if (!res.ok) throw new Error(res.message || `Could not update MCP server "${srv.name}".`);
      await refreshCollections();
    } catch (err) {
      useKrythStore.setState({ mcpServers: previous });
      setRowErrors((prev) => ({
        ...prev,
        [key]: err instanceof Error ? err.message : String(err),
      }));
    } finally {
      setBusy(null);
    }
  };

  const addServer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy("add");
    setError(null);
    setStatusNote(null);
    try {
      const args = argsText
        .split(/\s+/)
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await krythClient.addMcp({
        name: name.trim(),
        transport,
        command: transport === "stdio" ? command.trim() : undefined,
        args: transport === "stdio" ? args : undefined,
        url: transport !== "stdio" ? url.trim() : undefined,
        enabled: true,
      });
      if (!res.ok) throw new Error(res.message || `Could not save MCP server "${name.trim()}".`);
      setStatusNote(`Saved MCP server "${name.trim()}".`);
      setName("");
      setCommand("");
      setArgsText("");
      setUrl("");
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const canonicalServers = React.useMemo(
    () => normalizeMcpServers(mcpServers) as KrythMcpServer[],
    [mcpServers],
  );
  const query = search.trim().toLowerCase();
  const visibleServers = canonicalServers.filter((srv) => {
    if (!query) return true;
    return `${srv.name} ${srv.description ?? ""} ${srv.url ?? ""} ${srv.command ?? ""}`
      .toLowerCase()
      .includes(query);
  });

  return (
    <div className="h-full overflow-y-auto bg-[var(--bg-main)]" data-testid="kryth-mcp-view">
      <div className="mx-auto max-w-5xl space-y-6 px-5 py-6 sm:px-7">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-[18px] font-semibold text-[var(--text-primary)]">MCP Servers</h1>
            <p className="text-[12px] text-[var(--text-secondary)]">
              Local stdio, SSE and Streamable HTTP Model Context Protocol integrations managed by{" "}
              <code className="font-mono">kryth-bridge</code>.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search MCP servers..."
              aria-label="Search MCP servers"
              className="h-8 w-52 rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-panel)] px-3 text-[12px] text-[var(--text-primary)] outline-none focus:border-[var(--kryth-brand)]"
            />
            <Button variant="outline" size="sm" onClick={() => void refreshCollections()}>
              <RefreshCw className="size-3.5 mr-1.5" /> Refresh
            </Button>
          </div>
        </div>

        {error ? (
          <div role="alert" className="rounded-xl border border-[var(--status-error)]/30 bg-[var(--status-error)]/10 px-4 py-2.5 text-[12px] text-[var(--status-error-text)]">
            {error}
          </div>
        ) : null}
        {statusNote ? (
          <div className="rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] px-4 py-2.5 font-mono text-[11px] text-[var(--text-primary)]">
            {statusNote}
          </div>
        ) : null}

        <section className="space-y-3 rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-[13px] font-semibold text-[var(--text-primary)]">Discover MCP Servers</h2>
            <input
              type="text"
              value={catalogQuery}
              onChange={(e) => setCatalogQuery(e.target.value)}
              placeholder="Search registry..."
              aria-label="Search MCP registry"
              className="h-8 w-56 rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 text-[12px] outline-none focus:border-[var(--kryth-brand)]"
            />
          </div>
          {catalogError ? (
            <div role="alert" className="text-[11px] text-[var(--status-error-text)]">{catalogError}</div>
          ) : null}
          {catalogLoading ? (
            <div className="text-[12px] text-[var(--text-secondary)]">Loading registry…</div>
          ) : null}
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {catalog.map((server) => {
              const id = String(server.canonicalName || server.id);
              const installed = canonicalServers.some((item) => item.name === id);
              return (
                <div key={id} className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3">
                  <div className="flex items-start gap-2">
                    {server.logo ? (
                      <img src={server.logo} alt="" className="size-8 rounded-md object-contain" />
                    ) : (
                      <Server className="size-7 text-[var(--text-secondary)]" />
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-[12px] font-semibold text-[var(--text-primary)]">{server.title || server.name}</div>
                      <div className="text-[10px] text-[var(--text-secondary)]">{server.publisher} · {server.official ? "Official" : "Community"}</div>
                    </div>
                  </div>
                  <p className="mt-2 line-clamp-2 text-[11px] text-[var(--text-secondary)]">{server.description}</p>
                  <div className="mt-2 flex items-center justify-between">
                    <span className="text-[10px]  text-[var(--text-muted)]">{server.category}</span>
                    <Button
                      size="xs"
                      variant={installed ? "outline" : "default"}
                      disabled={installingId === id}
                      onClick={() => void installCatalogServer(server)}
                    >
                      {installed ? "Installed" : installingId === id ? "Installing…" : "Install"}
                    </Button>
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        <div className="grid gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2">
            {visibleServers.length === 0 ? (
              <EmptyState
                icon={<Server className="size-5" strokeWidth={1.6} />}
                title={query ? "No MCP servers match this search." : "No MCP servers configured."}
                text={query ? "Try another server name or clear the search." : "Add a stdio, SSE or HTTP server on the right."}
              />
            ) : (
              <div className="divide-y divide-[var(--border-default)] overflow-hidden rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)]">
              {visibleServers.map((srv) => {
                const key = mcpKeyOf(srv);
                const status = srv.status as McpStatus;
                const statusLabel = MCP_STATUS_LABELS[status] ?? status;
                const isBusy = busy === key;
                return (
                  <div
                    key={key}
                    data-mcp-id={key}
                    className="space-y-2 p-4"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <Server className="size-4 text-[var(--text-secondary)]" />
                        <span className="font-mono text-[13px] font-semibold text-[var(--text-primary)]">
                          {srv.name}
                        </span>
                        <span className="rounded bg-[var(--bg-hover)] px-1.5 py-0.5 font-mono text-[10px]  text-[var(--text-secondary)]">
                          {srv.transport}
                        </span>
                        <span className="rounded bg-[var(--bg-hover)] px-1.5 py-0.5 text-[10px]  text-[var(--text-secondary)]">
                          {srv.source ?? "global"}
                        </span>
                        <span
                          className={cn(
                            "rounded px-1.5 py-0.5 text-[10px]",
                            status === "ready"
                              ? "bg-[var(--status-success)]/10 text-[var(--status-success-text)]"
                              : status === "error"
                                ? "bg-[var(--status-error)]/10 text-[var(--status-error-text)]"
                                : status === "auth_required"
                                  ? "bg-[var(--status-warning,var(--status-running))]/10 text-[var(--status-running)]"
                                  : "bg-[var(--bg-hover)] text-[var(--text-secondary)]",
                          )}
                        >
                          {statusLabel} · {srv.tools ?? 0} tools
                          {srv.auth_required || srv.authenticated
                            ? ` · ${srv.authenticated ? "Authenticated" : "Auth required"}`
                            : ""}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <Switch
                          checked={Boolean(srv.enabled)}
                          disabled={isBusy}
                          aria-label={`${srv.enabled ? "Disable" : "Enable"} MCP server ${srv.name}`}
                          onCheckedChange={() => void toggleServer(srv)}
                        />
                        {status === "ready" ? (
                          <Button
                            variant="outline"
                            size="xs"
                            disabled={isBusy}
                            onClick={() =>
                              void runServerOp(
                                srv.name,
                                key,
                                () => krythClient.disconnectMcp(srv.name),
                                `Disconnected "${srv.name}".`,
                              )
                            }
                          >
                            Disconnect
                          </Button>
                        ) : (
                          <Button
                            variant="outline"
                            size="xs"
                            disabled={isBusy || !srv.enabled}
                            onClick={() =>
                              void runServerOp(
                                srv.name,
                                key,
                                () => krythClient.connectMcp(srv.name),
                                `Connected "${srv.name}".`,
                              )
                            }
                          >
                            <Plug className="size-3 mr-1" /> Connect
                          </Button>
                        )}
                        <Button
                          variant="outline"
                          size="xs"
                          disabled={isBusy}
                          onClick={() => void runServerOp(srv.name, key, () => krythClient.testMcp(srv.name))}
                        >
                          Test
                        </Button>
                        <Button
                          variant="ghost"
                          size="icon-xs"
                          disabled={isBusy}
                          aria-label={`Remove MCP server ${srv.name}`}
                          onClick={() =>
                            void runServerOp(
                              srv.name,
                              key,
                              () => krythClient.removeMcp(srv.name),
                              `Removed "${srv.name}".`,
                            )
                          }
                        >
                          <Trash2 className="size-3.5 text-[var(--status-error-text)]" />
                        </Button>
                      </div>
                    </div>
                    <div className="truncate font-mono text-[11px] text-[var(--text-secondary)]">
                      {srv.command ? `${srv.command} ${(srv.args ?? []).join(" ")}` : srv.url || "(no endpoint)"}
                    </div>
                    {srv.error || srv.last_error ? (
                      <div className="text-[11px] text-[var(--status-error-text)]">
                        {srv.error || srv.last_error}
                      </div>
                    ) : null}
                    {rowErrors[key] ? (
                      <div role="alert" className="text-[11px] text-[var(--status-error-text)]">
                        {rowErrors[key]}
                      </div>
                    ) : null}
                  </div>
                );
              })}
              </div>
            )}
          </div>

          <form
            onSubmit={addServer}
            className="space-y-3 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-4 h-fit"
          >
            <h2 className="text-[13px] font-semibold text-[var(--text-primary)]">Add MCP Server</h2>
            <div className="space-y-1">
              <label htmlFor="mcp-name" className="text-[11px] text-[var(--text-secondary)]">
                Name
              </label>
              <input
                id="mcp-name"
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="filesystem"
                className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 font-mono text-[12px]"
              />
            </div>
            <div className="space-y-1">
              <label htmlFor="mcp-transport" className="text-[11px] text-[var(--text-secondary)]">
                Transport
              </label>
              <select
                id="mcp-transport"
                value={transport}
                onChange={(e) => setTransport(e.target.value as "stdio" | "http" | "sse")}
                className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-[12px]"
              >
                <option value="stdio">stdio</option>
                <option value="http">http</option>
                <option value="sse">sse</option>
              </select>
            </div>
            {transport === "stdio" ? (
              <>
                <div className="space-y-1">
                  <label htmlFor="mcp-command" className="text-[11px] text-[var(--text-secondary)]">
                    Command
                  </label>
                  <input
                    id="mcp-command"
                    type="text"
                    value={command}
                    onChange={(e) => setCommand(e.target.value)}
                    placeholder="npx"
                    className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 font-mono text-[12px]"
                  />
                </div>
                <div className="space-y-1">
                  <label htmlFor="mcp-args" className="text-[11px] text-[var(--text-secondary)]">
                    Arguments
                  </label>
                  <input
                    id="mcp-args"
                    type="text"
                    value={argsText}
                    onChange={(e) => setArgsText(e.target.value)}
                    placeholder="-y @modelcontextprotocol/server-filesystem ."
                    className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 font-mono text-[12px]"
                  />
                </div>
              </>
            ) : (
              <div className="space-y-1">
                <label htmlFor="mcp-url" className="text-[11px] text-[var(--text-secondary)]">
                  Server URL
                </label>
                <input
                  id="mcp-url"
                  type="text"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="http://127.0.0.1:8787/mcp"
                  className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 font-mono text-[12px]"
                />
              </div>
            )}
            <Button type="submit" size="sm" className="w-full" disabled={busy === "add" || !name.trim()}>
              <Plus className="size-3.5 mr-1.5" /> Add MCP Server
            </Button>
          </form>
        </div>
      </div>
    </div>
  );
}

// ── Memory & Shadow-Git Checkpoints ───────────────────────────────────────────
export function KrythMemoryView() {
  const { memories, checkpoints, refreshCollections } = useKrythStore();
  const [searchQuery, setSearchQuery] = React.useState("");
  const [filteredMemories, setFilteredMemories] = React.useState(memories);
  const [checkpointLabel, setCheckpointLabel] = React.useState("");
  const [selectedDiff, setSelectedDiff] = React.useState<{
    id: string;
    commit: string;
    stat: string;
    diff: string;
  } | null>(null);
  const [busy, setBusy] = React.useState<string | null>(null);
  const [error, setError] = React.useState<string | null>(null);
  const [statusMessage, setStatusMessage] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (!searchQuery.trim()) {
      setFilteredMemories(memories);
    }
  }, [memories, searchQuery]);

  const runMemorySearch = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("search");
    setError(null);
    try {
      if (!searchQuery.trim()) {
        setFilteredMemories(memories);
      } else {
        const res = await krythClient.searchMemories(searchQuery.trim(), 50);
        if (!res.ok) throw new Error(res.message || "Memory search failed.");
        setFilteredMemories(res.data?.memories ?? []);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const createCheckpoint = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("save_cp");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.saveCheckpoint(checkpointLabel.trim() || undefined);
      if (!res.ok) throw new Error(res.message || "Could not save checkpoint.");
      const savedLabel =
        typeof res.data?.label === "string" && res.data.label
          ? res.data.label
          : checkpointLabel.trim() || "workspace snapshot";
      setCheckpointLabel("");
      setStatusMessage(`Saved Shadow-Git checkpoint "${savedLabel}".`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const inspectCheckpointDiff = async (id: string) => {
    setBusy(`diff-${id}`);
    setError(null);
    try {
      const res = await krythClient.diffCheckpoint(id);
      if (!res.ok) throw new Error(res.message || "Could not load checkpoint diff.");
      if (res.data) {
        setSelectedDiff({
          id,
          commit: res.data.commit,
          stat: res.data.stat,
          diff: res.data.diff,
        });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const rewindCheckpoint = async (id: string) => {
    setBusy(`rewind-${id}`);
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.rewindCheckpoint(id);
      if (!res.ok) throw new Error(res.message || "Could not rewind checkpoint.");
      const restoredFiles = Boolean(res.data?.workspace_restored);
      setStatusMessage(
        restoredFiles
          ? "Rewound conversation and restored workspace files from Shadow-Git."
          : "Rewound conversation transcript.",
      );
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="h-full overflow-y-auto bg-[var(--bg-main)]" data-testid="kryth-memory-view">
      <div className="mx-auto max-w-6xl space-y-6 px-5 py-6 sm:px-7">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <h1 className="text-[18px] font-semibold text-[var(--text-primary)]">
              Memory &amp; Shadow-Git Checkpoints
            </h1>
            <p className="text-[12px] text-[var(--text-secondary)]">
              SQLite FTS5 long-term memory store and non-destructive Shadow-Git workspace snapshots.
            </p>
          </div>
          <Button variant="outline" size="sm" className="shrink-0" onClick={() => void refreshCollections()}>
            <RefreshCw className="size-3.5 mr-1.5" /> Refresh
          </Button>
        </div>

        {error ? (
          <div className="rounded-xl border border-[var(--status-error)]/30 bg-[var(--status-error)]/10 px-4 py-2.5 text-[12px] text-[var(--status-error-text)]">
            {error}
          </div>
        ) : null}
        {statusMessage ? (
          <div className="rounded-xl border border-[var(--status-success)]/30 bg-[var(--status-success)]/10 px-4 py-2.5 text-[12px] text-[var(--status-success-text)]">
            {statusMessage}
          </div>
        ) : null}

        <div className="grid gap-6 lg:grid-cols-2">
          {/* SQLite FTS5 Memory */}
          <section className="space-y-3 rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)] p-4">
            <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
              <Database className="size-4 text-[var(--text-secondary)]" />
              Persistent Memory ({filteredMemories.length})
            </div>
            <p className="text-[11px] text-[var(--text-secondary)]">
              Facts and workspace notes indexed in SQLite FTS5 for recall across sessions.
            </p>
            <form onSubmit={runMemorySearch} className="flex gap-2">
              <div className="relative flex-1">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Full-text search memory..."
                  className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] py-1.5 pl-8 pr-3 text-[12px]"
                />
              </div>
              <Button type="submit" size="sm" disabled={busy === "search"}>
                Search
              </Button>
            </form>
            <div className="max-h-[460px] divide-y divide-[var(--border-default)] overflow-y-auto border-t border-[var(--border-default)]">
              {filteredMemories.length === 0 ? (
                <EmptyState
                  bare
                  icon={<Database className="size-5" strokeWidth={1.6} />}
                  title={searchQuery.trim() ? "No matching memory entries." : "No memories saved yet."}
                  text={searchQuery.trim() ? "Try a broader search term." : "KRYTH saves useful facts here when tasks run."}
                />
              ) : (
                filteredMemories.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-start justify-between gap-2 px-1 py-3 text-[12px]"
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <p className="text-[var(--text-primary)] whitespace-pre-wrap">{item.text}</p>
                      <div className="flex flex-wrap gap-2 text-[10px] text-[var(--text-secondary)]">
                        <span>#{item.id}</span>
                        {item.tags ? <span className="font-mono">{item.tags}</span> : null}
                      </div>
                    </div>
                    <Button
                      variant="ghost"
                      size="icon-xs"
                      disabled={busy === `mem-${item.id}`}
                      title="Delete memory"
                      onClick={async () => {
                        setBusy(`mem-${item.id}`);
                        setError(null);
                        try {
                          const res = await krythClient.deleteMemory(item.id);
                          if (!res.ok) throw new Error(res.message || "Could not delete memory.");
                          setStatusMessage(`Deleted memory #${item.id}.`);
                          await refreshCollections();
                        } catch (err) {
                          setError(err instanceof Error ? err.message : String(err));
                        } finally {
                          setBusy(null);
                        }
                      }}
                    >
                      <Trash2 className="size-3.5 text-[var(--status-error-text)]" />
                    </Button>
                  </div>
                ))
              )}
            </div>
          </section>

          {/* Shadow-Git Checkpoints */}
          <section className="space-y-3 rounded-[8px] border border-[var(--border-default)] bg-[var(--bg-panel)] p-4">
            <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
              <History className="size-4 text-[var(--text-secondary)]" />
              Shadow-Git Checkpoints ({checkpoints.length})
            </div>
            <p className="text-[11px] text-[var(--text-secondary)]">
              Snapshots capture the workspace in Shadow-Git. Rewind restores both the conversation and files.
            </p>

            <form onSubmit={createCheckpoint} className="flex gap-2">
              <input
                type="text"
                value={checkpointLabel}
                onChange={(e) => setCheckpointLabel(e.target.value)}
                placeholder="Optional checkpoint label..."
                className="flex-1 rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1.5 text-[12px]"
              />
              <Button type="submit" size="sm" disabled={busy === "save_cp"}>
                {busy === "save_cp" ? (
                  <Loader2 className="size-3.5 mr-1.5 animate-spin" />
                ) : (
                  <Save className="size-3.5 mr-1.5" />
                )}
                Save Snapshot
              </Button>
            </form>

            <div className="max-h-[260px] divide-y divide-[var(--border-default)] overflow-y-auto border-t border-[var(--border-default)]">
              {checkpoints.length === 0 ? (
                <EmptyState
                  bare
                  icon={<History className="size-5" strokeWidth={1.6} />}
                  title="No checkpoints recorded yet."
                  text="Save a snapshot above or let a task run to create one automatically."
                />
              ) : (
                checkpoints.map((cp) => (
                  <div
                    key={cp.id}
                    className="flex items-center justify-between gap-2 py-3 text-[12px]"
                  >
                    <div className="min-w-0 flex-1">
                      <div className="font-medium text-[var(--text-primary)] truncate">
                        {cp.label || cp.id}
                      </div>
                      <div className="font-mono text-[10px] text-[var(--text-secondary)]">
                        {cp.id} {cp.created_at ? `· ${cp.created_at}` : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button
                        variant="outline"
                        size="xs"
                        disabled={busy === `diff-${cp.id}`}
                        onClick={() => void inspectCheckpointDiff(cp.id)}
                      >
                        <FileDiff className="size-3 mr-1" /> Diff
                      </Button>
                      <Button
                        variant="outline"
                        size="xs"
                        disabled={busy === `rewind-${cp.id}`}
                        onClick={() => void rewindCheckpoint(cp.id)}
                      >
                        <RotateCcw className="size-3 mr-1" /> Rewind
                      </Button>
                    </div>
                  </div>
                ))
              )}
            </div>

            {selectedDiff ? (
              <div className="space-y-1.5 rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3">
                <div className="flex items-center justify-between text-[11px]">
                  <span className="font-mono font-semibold text-[var(--text-primary)]">
                    Checkpoint Diff: {selectedDiff.id} ({selectedDiff.commit.slice(0, 8)})
                  </span>
                  <button
                    type="button"
                    onClick={() => setSelectedDiff(null)}
                    className="text-[var(--text-secondary)] underline"
                  >
                    Close
                  </button>
                </div>
                {selectedDiff.stat ? (
                  <pre className="font-mono text-[10px] text-[var(--text-secondary)] whitespace-pre-wrap">
                    {selectedDiff.stat}
                  </pre>
                ) : null}
                <pre className="max-h-52 overflow-auto font-mono text-[10px] text-[var(--text-primary)]">
                  {selectedDiff.diff || "(No diff from parent)"}
                </pre>
              </div>
            ) : null}
          </section>
        </div>
      </div>
    </div>
  );
}

// ── Settings & Providers ──────────────────────────────────────────────────────
// Legacy settings view kept only as a reference; the redesigned view lives in
// KrythSettingsView.tsx and is imported above.
function KrythSettingsLegacy() {
  const {
    providers,
    provider: activeProvider,
    model: activeModel,
    executionMode,
    thinkingEnabled,
    devMode,
    setDevMode,
    refreshCollections,
    restartBridge,
  } = useKrythStore();

  const [selectedProvider, setSelectedProvider] = React.useState(activeProvider || "nvidia");
  const [apiKey, setApiKey] = React.useState("");
  const [baseUrl, setBaseUrl] = React.useState("");
  const [showApiKey, setShowApiKey] = React.useState(false);
  const [providerSearch, setProviderSearch] = React.useState("");
  const [modelSearch, setModelSearch] = React.useState("");
  const [showCustomProvider, setShowCustomProvider] = React.useState(false);
  const [customProviderName, setCustomProviderName] = React.useState("");
  const [customProviderProtocol, setCustomProviderProtocol] = React.useState<"openai-compat" | "anthropic">("openai-compat");
  const [customProviderUrl, setCustomProviderUrl] = React.useState("");
  const [showCustomModel, setShowCustomModel] = React.useState(false);
  const [customModelId, setCustomModelId] = React.useState("");
  const [customModelName, setCustomModelName] = React.useState("");
  const [fetchedModels, setFetchedModels] = React.useState<string[]>([]);
  const [customModel, setCustomModel] = React.useState(activeModel || "");
  const [diagnosticOutput, setDiagnosticOutput] = React.useState<string>("");
  const [statusMessage, setStatusMessage] = React.useState<string | null>(null);
  const [settingsTab, setSettingsTab] = React.useState<"general" | "models" | "agent" | "advanced">("models");

  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState<string | null>(null);

  React.useEffect(() => {
    if (activeProvider) setSelectedProvider(activeProvider);
    if (activeModel) setCustomModel(activeModel);
  }, [activeProvider, activeModel]);

  React.useEffect(() => {
    if (!providers || providers.length === 0) return;
    const ids = providers.map((p) => p.id ?? p.name);
    if (ids.includes(selectedProvider)) return;
    const connected = providers.find((p) => p.status === "connected");
    const first = connected ?? providers.find((p) => (p.id ?? p.name) === "nvidia") ?? providers[0];
    setSelectedProvider(first.id ?? first.name);
  }, [providers]);

  const currentProviderMeta = React.useMemo(
    () => providers.find((p) => p.name === selectedProvider),
    [providers, selectedProvider],
  );

  React.useEffect(() => {
    setBaseUrl(currentProviderMeta?.base_url ?? "");
    const models = currentProviderMeta?.models ?? [];
    setFetchedModels(models.filter((item): item is string => typeof item === "string"));
  }, [currentProviderMeta]);

  const saveProviderConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy("save_provider");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.providerSaveKey(selectedProvider, apiKey.trim(), {
        baseUrl: baseUrl.trim(),
        protocol: currentProviderMeta?.protocol,
        model: customModel.trim(),
      });
      if (!res.ok || res.data?.ok === false) {
        throw new Error(res.data?.error || res.message || `Could not connect to "${selectedProvider}".`);
      }
      setApiKey(""); // Never hold API keys in frontend state
      setStatusMessage(`Connected · ${res.data?.modelsCount ?? 0} models loaded`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const currentProviderFormConfig = (): Record<string, unknown> => {
    const config: Record<string, unknown> = {};
    if (baseUrl.trim()) config.base_url = baseUrl.trim();
    if (apiKey.trim()) config.api_key = apiKey.trim();
    if (customModel.trim()) config.model = customModel.trim();
    return config;
  };

  const loadModels = async () => {
    setBusy("fetch_models");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.providerRefreshModels(selectedProvider, currentProviderFormConfig());
      if (!res.ok) throw new Error(res.message || `Could not fetch models for "${selectedProvider}".`);
      const models = res.data?.models ?? [];
      setFetchedModels(models.map((model) => model.model_id));
      setStatusMessage(`Fetched ${models.length} model${models.length === 1 ? "" : "s"} from "${selectedProvider}".`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const applyModel = async (modelName: string) => {
    if (!modelName.trim()) return;
    setBusy("set_model");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.setModel(modelName.trim());
      if (!res.ok) throw new Error(res.message || `Could not switch model to "${modelName}".`);
      setCustomModel(modelName.trim());
      useKrythStore.setState({ model: modelName.trim() });
      setStatusMessage(`Active model updated to "${modelName.trim()}".`);
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const testProviderConnection = async () => {
    setBusy("test_conn");
    setError(null);
    setStatusMessage(null);
    try {
      const res = await krythClient.providerTestConnection(selectedProvider, customModel.trim() || undefined);
      if (!res.ok || res.data?.ok === false) {
        throw new Error(
          res.data?.error || res.message || `HTTP ${res.data?.statusCode ?? "unknown"} connection failed`,
        );
      }
      setStatusMessage(`Connected · ${res.data?.latencyMs ?? 0}ms`);
    } catch (err) {
      setError(`Connection failed (${selectedProvider}): ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(null);
    }
  };

  const loadDiagnostics = async (kind: "doctor" | "stats" | "tools") => {
    setBusy(kind);
    setError(null);
    try {
      const res =
        kind === "doctor"
          ? await krythClient.getDoctor()
          : kind === "stats"
            ? await krythClient.getStats()
            : await krythClient.listTools();
      if (!res.ok) throw new Error(res.message || `Diagnostics (${kind}) failed.`);
      setDiagnosticOutput(JSON.stringify(res.data ?? res, null, 2));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const restartSidecar = async () => {
    setBusy("restart");
    setError(null);
    setStatusMessage(null);
    try {
      await restartBridge();
      setStatusMessage("Python sidecar restarted and reconnected.");
      await refreshCollections();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const normalizedProviderModels = React.useMemo<KrythProviderModel[]>(() => {
    const items = currentProviderMeta?.models ?? [];
    return items.filter(
      (item): item is KrythProviderModel => typeof item === "object" && item !== null,
    );
  }, [currentProviderMeta]);

  const filteredProviders = React.useMemo(() => {
    const query = providerSearch.trim().toLowerCase();
    return providers.filter((provider) => {
      if (!query) return true;
      return provider.name.toLowerCase().includes(query) ||
        (provider.id ?? provider.name).toLowerCase().includes(query);
    });
  }, [providers, providerSearch]);

  const filteredModels = React.useMemo(() => {
    const query = modelSearch.trim().toLowerCase();
    if (!query) return normalizedProviderModels;
    return normalizedProviderModels.filter((model) =>
      model.name.toLowerCase().includes(query) ||
      model.model_id.toLowerCase().includes(query),
    );
  }, [normalizedProviderModels, modelSearch]);

  return (
    <div className="flex h-full overflow-hidden bg-[var(--bg-main)]" data-testid="kryth-settings-view">
      <section
        className="flex-1 overflow-y-auto bg-[var(--bg-panel)] p-6"
        data-testid="kryth-settings-content"
      >
        <div className="mx-auto w-full max-w-4xl space-y-6">
        <div className="flex flex-wrap items-center gap-2 border-b border-[var(--border-default)] pb-3">
          {(["general", "models", "agent", "advanced"] as const).map((tab) => (
            <button
              key={tab}
              type="button"
              onClick={() => setSettingsTab(tab)}
              className={cn(
                "rounded-lg px-3 py-1.5 text-[12px] font-medium capitalize transition-colors",
                settingsTab === tab
                  ? "bg-[var(--bg-hover)] text-[var(--text-primary)]"
                  : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
              )}
            >
              {tab === "models" ? "Models & Keys" : tab}
            </button>
          ))}
        </div>

        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-[18px] font-semibold text-[var(--text-primary)]">KRYTH Settings</h1>
            <p className="text-[12px] text-[var(--text-secondary)]">
              Local model providers, execution policy, theme, and Python sidecar diagnostics.
            </p>
          </div>
        </div>

        {error ? (
          <div className="rounded-xl border border-[var(--status-error)]/30 bg-[var(--status-error)]/10 px-4 py-2.5 text-[12px] text-[var(--status-error-text)]">
            {error}
          </div>
        ) : null}
        {statusMessage ? (
          <div className="rounded-xl border border-[var(--status-success)]/30 bg-[var(--status-success)]/10 px-4 py-2.5 text-[12px] text-[var(--status-success-text)]">
            {statusMessage}
          </div>
        ) : null}

        <section className={cn("space-y-2 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5", settingsTab !== "advanced" && "hidden")}>
          <div className="text-[14px] font-semibold text-[var(--text-primary)]">Developer / Debug</div>
          <label className="flex items-center gap-2 text-[12px] text-[var(--text-primary)]">
            <input
              type="checkbox"
              checked={devMode}
              onChange={(e) => setDevMode(e.target.checked)}
            />
            Show raw DOM / ref inspector
          </label>
        </section>

        {/* Provider & Model Config */}
        <section className={cn("hidden h-[calc(100%-1px)] min-h-[520px] overflow-hidden", settingsTab === "models" && "grid grid-cols-[220px_minmax(0,1fr)]")} data-testid="provider-model-settings">
          <aside className="flex min-h-0 flex-col border-r border-[var(--border-default)] pr-3">
            <div className="relative mb-3">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
              <input
                value={providerSearch}
                onChange={(event) => setProviderSearch(event.target.value)}
                placeholder="Search providers"
                className="h-9 w-full rounded-lg bg-[var(--bg-subtle)] pl-8 pr-3 text-[12px] outline-none"
                aria-label="Search providers"
              />
            </div>
            <div className="flex-1 overflow-y-auto">
              {[
                { label: "Connected", predicate: (provider: KrythProviderInfo) => provider.connected === true || provider.status === "connected" || provider.status === "env" },
                { label: "Free / Local", predicate: (provider: KrythProviderInfo) => !(provider.connected === true || provider.status === "connected" || provider.status === "env") && (provider.has_free_tier || provider.is_local) },
                { label: "Available Providers", predicate: (provider: KrythProviderInfo) => !(provider.connected === true || provider.status === "connected" || provider.status === "env") && !provider.has_free_tier && !provider.is_local },
              ].map((group) => {
                const items = filteredProviders.filter(group.predicate);
                if (items.length === 0) return null;
                return (
                  <div key={group.label} className="mb-4">
                    <div className="mb-1 px-2 text-[10px] font-semibold  tracking-wide text-[var(--text-secondary)]">{group.label}</div>
                    <div className="space-y-0.5">
                      {items.map((provider) => {
                        const id = provider.id ?? provider.name;
                        const active = id === selectedProvider;
                        return (
                          <button
                            key={id}
                            type="button"
                            onClick={() => setSelectedProvider(id)}
                            className={cn(
                              "flex h-9 w-full items-center gap-2 rounded-lg px-2 text-left text-[12px]",
                              active ? "bg-[var(--bg-hover)] text-[var(--text-primary)]" : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                            )}
                          >
                            {provider.connected === true || provider.status === "connected" || provider.status === "env" ? (
                              <span className="size-1.5 shrink-0 rounded-full bg-[var(--status-success)]" />
                            ) : (
                              <span className="size-1.5 shrink-0 rounded-full bg-[var(--border-strong)]" />
                            )}
                            <span className="min-w-0 flex-1 truncate">{provider.name}</span>
                            {provider.enabled_model_count ? (
                              <span className="text-[10px] tabular-nums text-[var(--text-secondary)]">{provider.enabled_model_count}</span>
                            ) : null}
                          </button>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
            <button
              type="button"
              onClick={() => setShowCustomProvider(true)}
              className="mt-2 flex h-9 w-full shrink-0 items-center gap-2 rounded-lg px-2 text-left text-[12px] text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
            >
              <Plus className="size-3.5" />
              Custom Provider
            </button>
          </aside>

          <div className="min-w-0 overflow-y-auto pl-5">
            {showCustomProvider ? (
              <div className="mb-5 space-y-3 border-b border-[var(--border-default)] pb-5">
                <div className="text-[13px] font-semibold text-[var(--text-primary)]">Custom Provider</div>
                <div className="grid gap-2 md:grid-cols-2">
                  <input value={customProviderName} onChange={(event) => setCustomProviderName(event.target.value)} placeholder="Provider name" className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 text-[12px] outline-none" />
                  <select value={customProviderProtocol} onChange={(event) => setCustomProviderProtocol(event.target.value as "openai-compat" | "anthropic")} className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 text-[12px] outline-none">
                    <option value="openai-compat">openai-compat</option>
                    <option value="anthropic">anthropic</option>
                  </select>
                  <input value={customProviderUrl} onChange={(event) => setCustomProviderUrl(event.target.value)} placeholder="https://api.example.com/v1" className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 font-mono text-[12px] outline-none md:col-span-2" />
                </div>
                <div className="flex gap-2">
                  <Button size="sm" disabled={!customProviderName.trim() || !customProviderUrl.trim()} onClick={async () => {
                    const slug = customProviderName.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || `custom-${Date.now()}`;
                    setBusy("custom_provider");
                    setError(null);
                    try {
                      const res = await krythClient.providerSaveKey(slug, apiKey.trim(), {
                        name: customProviderName.trim(),
                        protocol: customProviderProtocol,
                        baseUrl: customProviderUrl.trim(),
                        isCustom: true,
                      });
                      if (!res.ok) throw new Error(res.data?.error || res.message || "Could not save custom provider.");
                      setSelectedProvider(slug);
                      setShowCustomProvider(false);
                      await refreshCollections();
                    } catch (err) {
                      setError(err instanceof Error ? err.message : String(err));
                    } finally {
                      setBusy(null);
                    }
                  }}>Add Provider</Button>
                  <Button size="sm" variant="outline" onClick={() => setShowCustomProvider(false)}>Cancel</Button>
                </div>
              </div>
            ) : null}

            {currentProviderMeta ? (
              <form onSubmit={saveProviderConfig}>
                <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="truncate text-[16px] font-semibold text-[var(--text-primary)]">{currentProviderMeta.name}</h2>
                      <span className="rounded-full bg-[var(--bg-subtle)] px-2 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]">{currentProviderMeta.protocol || currentProviderMeta.type || "openai-compat"}</span>
                      {currentProviderMeta.has_free_tier ? <span className="rounded-full bg-[var(--status-success)]/10 px-2 py-0.5 text-[10px] text-[var(--status-success-text)]">Free tier</span> : null}
                    </div>
                    {currentProviderMeta.key_source_label ? (
                      <div className="mt-1 text-[11px] text-[var(--text-secondary)]">{currentProviderMeta.key_source_label}</div>
                    ) : null}
                  </div>
                  <Switch checked={currentProviderMeta.enabled !== false} onCheckedChange={(enabled) => {
                    void krythClient.providerToggleProvider(selectedProvider, enabled).then(() => refreshCollections());
                  }} aria-label={`Enable ${currentProviderMeta.name}`} />
                </div>

                {!currentProviderMeta.is_local ? (
                  <div className="mb-5 space-y-2">
                    <div className="text-[11px] font-medium text-[var(--text-secondary)]">API key</div>
                    <div className="flex min-w-0 items-center gap-2">
                      <div className="relative min-w-0 flex-1">
                        <input
                          type={showApiKey ? "text" : "password"}
                          value={apiKey}
                          onChange={(event) => setApiKey(event.target.value)}
                          placeholder={currentProviderMeta.status === "connected" ? "Configured — leave blank to keep" : "Enter API key"}
                          autoComplete="off"
                          className="h-9 w-full rounded-lg bg-[var(--bg-subtle)] px-3 pr-16 text-[12px] outline-none"
                        />
                        <button type="button" onClick={() => setShowApiKey((value) => !value)} className="absolute right-1.5 top-1/2 flex size-7 -translate-y-1/2 items-center justify-center rounded text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]" aria-label={showApiKey ? "Hide API key" : "Show API key"} title={showApiKey ? "Hide API key" : "Show API key"}>
                          {showApiKey ? <EyeOff className="size-3.5" /> : <Eye className="size-3.5" />}
                        </button>
                      </div>
                      <Button type="button" variant="outline" size="sm" onClick={async () => {
                        try {
                          const value = await navigator.clipboard.readText();
                          setApiKey(value.trim());
                        } catch {
                          setError("Clipboard access was not available.");
                        }
                      }}><Clipboard className="mr-1.5 size-3.5" />Paste</Button>
                      {currentProviderMeta.get_api_key_url ? (
                        <Button type="button" variant="outline" size="sm" onClick={() => void krythNative.openExternalUrl(currentProviderMeta.get_api_key_url!)}>
                          Get API Key <ExternalLink className="ml-1 size-3" />
                        </Button>
                      ) : null}
                      <Button type="submit" size="sm" disabled={busy === "save_provider"}>
                        {busy === "save_provider" ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : null}
                        Test &amp; Save
                      </Button>
                    </div>
                  </div>
                ) : (
                  <div className="mb-5 flex items-center justify-between">
                    <div className="text-[12px] text-[var(--text-secondary)]">{currentProviderMeta.base_url}</div>
                    {currentProviderMeta.get_api_key_url ? (
                      <Button type="button" variant="outline" size="sm" onClick={() => void krythNative.openExternalUrl(currentProviderMeta.get_api_key_url!)}>
                        Download <ExternalLink className="ml-1 size-3" />
                      </Button>
                    ) : null}
                  </div>
                )}

                <div className="border-t border-[var(--border-default)] pt-4">
                  <div className="mb-3 flex flex-wrap items-center gap-2">
                    <div className="relative min-w-[180px] flex-1">
                      <Search className="pointer-events-none absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
                      <input value={modelSearch} onChange={(event) => setModelSearch(event.target.value)} placeholder="Search models" className="h-9 w-full rounded-lg bg-[var(--bg-subtle)] pl-8 pr-3 text-[12px] outline-none" aria-label="Search models" />
                    </div>
                    <Button type="button" variant="outline" size="sm" disabled={busy === "fetch_models"} onClick={() => void loadModels()}>
                      {busy === "fetch_models" ? <Loader2 className="mr-1.5 size-3.5 animate-spin" /> : <RefreshCw className="mr-1.5 size-3.5" />}
                      Refresh Models
                    </Button>
                    <label className="ml-auto flex items-center gap-2 text-[11px] text-[var(--text-secondary)]">
                      Auto-enable new models
                      <Switch checked={currentProviderMeta.auto_enable_new !== false} onCheckedChange={(enabled) => {
                        void krythClient.providerSetAutoEnable(selectedProvider, enabled).then(() => refreshCollections());
                      }} />
                    </label>
                  </div>

                  <div className="max-h-[360px] overflow-y-auto">
                    {filteredModels.map((model) => (
                      <div key={model.model_id} className="flex min-h-12 items-center gap-3 border-b border-[var(--border-default)]/60 py-2 last:border-b-0">
                        <button type="button" onClick={() => void applyModel(model.model_id)} className="min-w-0 flex-1 text-left">
                          <div className="truncate font-mono text-[12px] text-[var(--text-primary)]">{model.name || model.model_id}</div>
                          <div className="truncate font-mono text-[10px] text-[var(--text-secondary)]">{model.model_id}</div>
                        </button>
                        {model.context_limit ? <span className="rounded bg-[var(--bg-subtle)] px-1.5 py-0.5 text-[10px] tabular-nums text-[var(--text-secondary)]">{model.context_limit >= 1000000 ? `${Math.round(model.context_limit / 1000000)}M` : `${Math.round(model.context_limit / 1000)}K`}</span> : null}
                        {model.modalities?.includes("image") ? <span title="Vision" className="text-[10px] text-[var(--text-secondary)]">Vision</span> : null}
                        {model.supports_tools ? <span title="Tools" className="text-[10px] text-[var(--text-secondary)]">Tools</span> : null}
                        {model.is_free ? <span className="text-[10px] text-[var(--status-success-text)]">Free</span> : null}
                        <Switch checked={model.enabled} onCheckedChange={(enabled) => {
                          void krythClient.providerSetModelEnabled(selectedProvider, model.model_id, enabled).then(() => refreshCollections());
                        }} aria-label={`Enable ${model.name || model.model_id}`} />
                      </div>
                    ))}
                    {normalizedProviderModels.length === 0 ? (
                      <div className="py-8 text-center text-[12px] text-[var(--text-secondary)]">No discovered models yet.</div>
                    ) : null}
                  </div>

                  {showCustomModel ? (
                    <div className="mt-3 grid gap-2 sm:grid-cols-[minmax(180px,1fr)_minmax(140px,.7fr)_auto]">
                      <input value={customModelId} onChange={(event) => setCustomModelId(event.target.value)} placeholder="Model ID" className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 font-mono text-[12px] outline-none" />
                      <input value={customModelName} onChange={(event) => setCustomModelName(event.target.value)} placeholder="Display name" className="h-9 rounded-lg bg-[var(--bg-subtle)] px-3 text-[12px] outline-none" />
                      <div className="flex gap-2">
                        <Button size="sm" disabled={!customModelId.trim()} onClick={async () => {
                          await krythClient.providerAddCustomModel(selectedProvider, customModelId.trim(), customModelName.trim() || customModelId.trim());
                          setShowCustomModel(false);
                          setCustomModelId("");
                          setCustomModelName("");
                          await refreshCollections();
                        }}>Add</Button>
                        <Button size="sm" variant="outline" onClick={() => setShowCustomModel(false)}>Cancel</Button>
                      </div>
                    </div>
                  ) : (
                    <button type="button" onClick={() => setShowCustomModel(true)} className="mt-3 flex h-9 items-center gap-2 text-[12px] text-[var(--text-secondary)] hover:text-[var(--text-primary)]">
                      <Plus className="size-3.5" /> Add Custom Model ID
                    </button>
                  )}
                </div>
              </form>
            ) : (
              <div className="py-12 text-center text-[12px] text-[var(--text-secondary)]">Select a provider</div>
            )}
          </div>
        </section>

        {/* Runtime Policy & Theme */}
        <div className="grid gap-6 md:grid-cols-2">
          <section className={cn("space-y-3 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5", settingsTab !== "agent" && "hidden")}>
            <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
              <Shield className="size-4 text-[var(--kryth-brand-link)]" />
              Agent Runtime &amp; Approval Policy
            </div>
            <div className="space-y-2 text-[12px]">
              <div className="space-y-1">
                <label className="text-[11px] text-[var(--text-secondary)]">Execution Mode</label>
                <select
                  value={executionMode}
                  onChange={(e) => {
                    const mode = e.target.value;
                    const previous = useKrythStore.getState().executionMode;
                    useKrythStore.setState({ executionMode: mode });
                    void krythClient
                      .setMode(mode)
                      .then((res) => {
                        if (!res.ok) {
                          useKrythStore.setState({ executionMode: previous });
                          setError(res.message || "Could not change execution mode.");
                        }
                      })
                      .catch((err) => {
                        useKrythStore.setState({ executionMode: previous });
                        setError(err instanceof Error ? err.message : String(err));
                      });
                  }}
                  className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-3 py-1.5"
                >
                  <option value="auto">Autonomous Agent</option>
                  <option value="accept-edits">Code &amp; Diff</option>
                  <option value="plan">Audit &amp; Verify</option>
                  <option value="manual">Manual</option>
                </select>
              </div>
              <div className="flex items-center justify-between pt-2">
                <span className="text-[var(--text-primary)]">Reasoning / Thinking Stream</span>
                <Switch
                  checked={thinkingEnabled}
                  onCheckedChange={(next) => {
                    useKrythStore.setState({ thinkingEnabled: next });
                    void krythClient
                      .setThinking(next)
                      .then((res) => {
                        if (!res.ok) {
                          useKrythStore.setState({ thinkingEnabled: !next });
                          setError(res.message || "Could not update reasoning mode.");
                        }
                      })
                      .catch((err) => {
                        useKrythStore.setState({ thinkingEnabled: !next });
                        setError(err instanceof Error ? err.message : String(err));
                      });
                  }}
                />
              </div>
              <div className="flex items-center justify-between pt-1">
                <span className="text-[var(--text-primary)]">Compact Conversation Context</span>
                <Button
                  variant="outline"
                  size="xs"
                  onClick={() => {
                    setError(null);
                    setStatusMessage(null);
                    void krythClient.compactContext().then((res) => {
                      if (!res.ok) setError(res.message || "Could not compact context.");
                      else setStatusMessage("Conversation context compacted.");
                    }).catch((err) => setError(err instanceof Error ? err.message : String(err)));
                  }}
                >
                  Compact Now
                </Button>
              </div>
            </div>
          </section>

        </div>

        {/* Diagnostics */}
        <section className={cn("space-y-3 rounded-xl border border-[var(--border-default)] bg-[var(--bg-panel)] p-5", settingsTab !== "advanced" && "hidden")}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-[14px] font-semibold text-[var(--text-primary)]">
              <Activity className="size-4 text-[var(--kryth-brand-link)]" />
              Runtime Diagnostics &amp; Tool Registry
            </div>
            <div className="flex gap-2">
              <Button variant="outline" size="xs" onClick={() => void loadDiagnostics("doctor")}>
                Doctor
              </Button>
              <Button variant="outline" size="xs" onClick={() => void loadDiagnostics("stats")}>
                Stats
              </Button>
              <Button variant="outline" size="xs" onClick={() => void loadDiagnostics("tools")}>
                <Wrench className="size-3 mr-1" /> Registered Tools
              </Button>
            </div>
          </div>
          {diagnosticOutput ? (
            <pre className="max-h-64 overflow-auto rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-3 font-mono text-[11px] text-[var(--text-primary)]">
              {diagnosticOutput}
            </pre>
                      ) : (
              <p className="text-[12px] text-[var(--text-secondary)]">
                Run Doctor, Stats, or Registered Tools to inspect live Python backend health.
              </p>
            )}
          <div className="flex items-center justify-between gap-3 border-t border-[var(--border-default)] pt-3">
            <div>
              <div className="text-[12px] font-medium text-[var(--text-primary)]">Python Sidecar</div>
              <div className="text-[11px] text-[var(--text-secondary)]">
                Restart the local bridge process. Active turns are interrupted.
              </div>
            </div>
            <Button variant="outline" size="sm" disabled={busy === "restart"} onClick={() => void restartSidecar()}>
              <RefreshCw className={cn("size-3.5 mr-1.5", busy === "restart" && "animate-spin")} /> Restart Python Sidecar
            </Button>
          </div>
        </section>
      </div>
      </section>
    </div>
  );
}
