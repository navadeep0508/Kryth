import * as React from "react";
import {
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  Database,
  FolderOpen,
  MessageSquare,
  Pencil,
  Plus,
  Search,
  Settings,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn, normalizeProjectPath, projectPathKey } from "@/lib/utils";
import { krythClient, pickProjectFolder } from "@/services/krythClient";
import { useKrythStore } from "@/services/krythStore";
import { toast } from "sonner";

function isStrictAncestor(parent: string, child: string): boolean {
  const p = projectPathKey(parent);
  const c = projectPathKey(child);
  return Boolean(p) && c !== p && c.startsWith(`${p}/`);
}

interface KrythNavRailProps {
  collapsed: boolean;
  width?: number;
  onToggleCollapsed: () => void;
  view: string;
  setView: (view: string) => void;
  pluginsTab: "skills" | "mcp";
  setPluginsTab: (tab: "skills" | "mcp") => void;
  onOpenSearch: () => void;
  onNewTask: () => void;
  onOpenExecution: () => void;
}

export function KrythNavRail({
  collapsed,
  width = 240,
  onToggleCollapsed,
  view,
  setView,
  pluginsTab,
  setPluginsTab,
  onOpenSearch,
  onNewTask,
  onOpenExecution,
}: KrythNavRailProps) {
  const {
    connected,
    connecting,
    connectionError,
    cwd,
    recentWorkspaces,
    workspaceName,
    sessions,
    sessionId,
    messages,
    agentRunning,
    setWorkspaceCwd,
    resumeSession,
    startNewSession,
    refreshCollections,
    restartBridge,
  } = useKrythStore();

  const [editingSessionId, setEditingSessionId] = React.useState<string | null>(null);
  const [editingTitle, setEditingTitle] = React.useState("");
  const [projects, setProjects] = React.useState<string[]>([]);

  React.useEffect(() => {
    const merged = [cwd, ...recentWorkspaces]
      .map((path) => normalizeProjectPath(path))
      .filter(Boolean);
    const deduped: string[] = [];
    const seen = new Set<string>();
    for (const path of merged) {
      const key = projectPathKey(path);
      if (!key || seen.has(key)) continue;
      seen.add(key);
      deduped.push(path);
    }
    // Show one row per project: hide subfolders (e.g. `repo/src-tauri`)
    // when their workspace root is already listed — except the active
    // project, which must stay visible even under a listed parent.
    setProjects(
      deduped.filter(
        (path) =>
          projectPathKey(path) === projectPathKey(cwd) ||
          !deduped.some((other) => isStrictAncestor(other, path)),
      ),
    );
  }, [cwd, recentWorkspaces]);

  const handleChooseProject = async () => {
    try {
      const chosen = await pickProjectFolder(cwd || undefined);
      if (chosen) {
        await setWorkspaceCwd(chosen);
        openView("guid");
      }
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleRename = async (id: string) => {
    const trimmed = editingTitle.trim();
    setEditingSessionId(null);
    if (!trimmed) return;
    try {
      const res = await krythClient.renameSession(id, trimmed);
      if (!res.ok) throw new Error(res.message || "Could not rename session.");
      await refreshCollections();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDelete = async (id: string) => {
    try {
      const res = await krythClient.deleteSession(id);
      if (!res.ok) throw new Error(res.message || "Could not delete session.");
      if (id === sessionId) await startNewSession();
      else await refreshCollections();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : String(err));
    }
  };

  const openView = (next: string) => {
    setView(next);
    if (next === "skills") setPluginsTab("skills");
    if (next === "mcp") setPluginsTab("mcp");
  };

  const quickItems = [
    { id: "search", label: "Search", Icon: Search, action: onOpenSearch },
    { id: "automations", label: "Automations", Icon: CalendarClock, action: () => openView("automations") },
    {
      id: "skills",
      label: "Skills & Plugins",
      Icon: Sparkles,
      action: () => {
        openView("skills");
        setPluginsTab("skills");
      },
    },
    { id: "memory", label: "Memory & Checkpoints", Icon: Database, action: () => openView("memory") },
  ];

  return (
    <aside
      className="flex shrink-0 flex-col overflow-hidden bg-[var(--bg-sidebar)] transition-colors duration-200"
      style={{ width: collapsed ? 56 : width }}
      data-testid="kryth-nav-rail"
    >
      <div
        className={cn(
          "flex h-12 items-center border-b border-[var(--border-default)]",
          collapsed ? "justify-center px-2" : "justify-end px-3",
        )}
      >
        <button
          type="button"
          onClick={onToggleCollapsed}
          className="t-press flex h-7 w-7 items-center justify-center rounded-lg text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
          title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
          data-testid="sidebar-toggle"
        >
          {collapsed ? <ChevronRight className="size-4" /> : <ChevronLeft className="size-4" />}
        </button>
      </div>

      <div className="px-2 py-2">
        <button
          type="button"
          onClick={onNewTask}
          className={cn(
            "t-press inline-flex h-8 w-full items-center justify-start gap-2 rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-panel)] px-2.5 text-[12.5px] font-medium text-[var(--text-primary)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-hover)]",
            collapsed && "h-8 w-8 justify-center gap-0 px-0",
          )}
          title="New Task"
          aria-label="New Task"
          data-testid="new-task-button"
        >
          <Plus className="size-3.5 shrink-0" />
          {!collapsed ? <span className="whitespace-nowrap">New Task</span> : null}
        </button>
      </div>

      <div className="relative flex min-h-0 flex-1 flex-col">
      <div className="flex-1 min-h-0 overflow-y-auto px-2 pb-8">
        <div className="space-y-0.5 py-1">
          {quickItems.map((item) => {
            const active =
              (item.id === "skills" && (view === "skills" || view === "mcp")) ||
              view === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={item.action}
                title={item.label}
                aria-label={item.label}
                data-testid={`nav-${item.id}`}
                className={cn(
                  "group flex h-8 w-full items-center gap-2.5 rounded-[6px] px-2.5 text-[12.5px] transition-colors",
                  active
                    ? "bg-[var(--bg-selected)] text-[var(--text-primary)] font-medium"
                    : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                  collapsed && "justify-center px-0",
                )}
              >
                <item.Icon className={cn("size-[16px] shrink-0", active ? "text-[var(--kryth-brand)]" : "text-[var(--text-secondary)]")} strokeWidth={active ? 2 : 1.75} />
                {!collapsed ? <span className="truncate">{item.label}</span> : null}
              </button>
            );
          })}
        </div>

        {!collapsed ? (
          <div className="mt-3">
            <div className="flex items-center justify-between px-2 py-1">
              <span className="text-[11px] font-medium text-[var(--text-secondary)]">
                Projects
              </span>
              <button
                type="button"
                onClick={() => void handleChooseProject()}
                className="t-press flex h-5 w-5 items-center justify-center rounded-md text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]"
                title="Add project folder"
                data-testid="projects-add"
              >
                <Plus className="size-3.5" />
              </button>
            </div>
            <div className="space-y-0.5">
              {projects.length === 0 ? (
                <p className="px-2 py-1 text-[11px] text-[var(--text-secondary)]">
                  No project attached.
                </p>
              ) : (
                projects.map((project) => {
                  const projectActive =
                    (view === "guid" || view === "execution") && projectPathKey(project) === projectPathKey(cwd);
                  return (
                  <button
                    key={project}
                    type="button"
                    onClick={async () => {
                      try {
                        await setWorkspaceCwd(project);
                        openView("guid");
                      } catch (err) {
                        toast.error(err instanceof Error ? err.message : String(err));
                      }
                    }}
                    className={cn(
                      "flex h-8 w-full items-center gap-2 rounded-[6px] px-2.5 text-[12px] transition-colors",
                      projectActive
                        ? "bg-[var(--bg-selected)] text-[var(--text-primary)] font-medium"
                        : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
                    )}
                    title={project}
                  >
                    <FolderOpen className={cn("size-3.5 shrink-0", projectActive && "text-[var(--kryth-brand)]")} />
                    <span className="truncate">{project.split(/[\\/]+/).filter(Boolean).pop() || project}</span>
                  </button>
                  );
                })
              )}
            </div>
          </div>
        ) : null}

        {!collapsed &&
        (agentRunning || Boolean(sessionId && messages.length > 0)) &&
        !sessions.some((s) => s.session_id === sessionId) ? (
          <div className="mt-3">
            <div className="px-2 py-1 text-[11px] font-medium text-[var(--text-secondary)]">
              {agentRunning ? "Running" : "Active task"}
            </div>
            <button
              type="button"
              onClick={onOpenExecution}
              className="t-press flex h-8 w-full items-center gap-2 rounded-[6px] border border-[var(--border-default)] bg-[var(--bg-panel)] px-2.5 text-[12px] font-medium text-[var(--text-primary)] hover:border-[var(--border-strong)]"
              data-testid="active-session-indicator"
            >
              {agentRunning ? (
                <span className="size-2 shrink-0 animate-pulse rounded-full bg-[var(--status-running)]" />
              ) : null}
              <span className="truncate">
                {sessions.find((s) => s.session_id === sessionId)?.title || "Current task"}
              </span>
            </button>
          </div>
        ) : null}

        {!collapsed ? (
          <div className="mt-3">
            <div className="px-2 py-1 text-[11px] font-medium text-[var(--text-secondary)]">
              Conversations
            </div>
            <div className="space-y-0.5">
              {sessions.length === 0 && !sessionId ? (
                <p className="px-2 py-1 text-[11px] text-[var(--text-secondary)]">
                  No conversations yet.
                </p>
              ) : null}
              {sessions.length === 0 && sessionId ? (
                <button
                  type="button"
                  onClick={onOpenExecution}
                  className="flex h-8 w-full items-center gap-2 rounded-lg px-2.5 text-left text-[12px] text-[var(--text-primary)] hover:bg-[var(--bg-hover)]"
                  title={sessionId}
                >
                  <span
                    className={cn(
                      "mr-0.5 size-1.5 shrink-0 rounded-full",
                      agentRunning ? "animate-pulse bg-[var(--status-running)]" : "bg-[var(--status-success)]",
                    )}
                  />
                  <span className="truncate">Current task</span>
                </button>
              ) : null}
              {sessions.length > 0 ? (
                sessions.map((session) => {
                  const isEditing = editingSessionId === session.session_id;
                  const isCurrent = session.session_id === sessionId;
                  return (
                    <div
                      key={session.session_id}
                      className={cn(
                        "group relative flex h-8 items-center rounded-lg px-2.5 transition-colors hover:bg-[var(--bg-hover)]",
                        isCurrent && "bg-[var(--bg-selected)]",
                      )}
                    >
                      {isCurrent && agentRunning ? (
                        <span className="mr-2 size-1.5 shrink-0 animate-pulse rounded-full bg-[var(--status-running)]" />
                      ) : null}
                      {isEditing ? (
                        <input
                          autoFocus
                          value={editingTitle}
                          onChange={(event) => setEditingTitle(event.target.value)}
                          onBlur={() => void handleRename(session.session_id)}
                          onKeyDown={(event) => {
                            if (event.key === "Enter") void handleRename(session.session_id);
                            if (event.key === "Escape") setEditingSessionId(null);
                          }}
                          className="h-6 flex-1 rounded border border-[var(--border-default)] bg-[var(--bg-main)] px-1.5 text-[12px]"
                        />
                      ) : (
                        <button
                          type="button"
                          onClick={() => {
                            void resumeSession(session.session_id)
                              .then(() => onOpenExecution())
                              .catch((err) =>
                                toast.error(err instanceof Error ? err.message : String(err)),
                              );
                          }}
                          className="flex-1 truncate text-left text-[12px] text-[var(--text-primary)]"
                          title={session.title || session.session_id}
                        >
                          {session.title || session.short_id || session.session_id.slice(0, 8)}
                        </button>
                      )}
                      <div className="ml-1 flex items-center gap-0.5 opacity-0 transition-opacity group-hover:opacity-100 group-focus-within:opacity-100">
                        <button
                          type="button"
                          onClick={() => {
                            setEditingSessionId(session.session_id);
                            setEditingTitle(session.title || "");
                          }}
                          className="flex h-5 w-5 items-center justify-center rounded text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                          title="Rename"
                        >
                          <Pencil className="size-3" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDelete(session.session_id)}
                          className="flex h-5 w-5 items-center justify-center rounded text-[var(--text-secondary)] hover:text-[var(--status-error-text)]"
                          title="Delete"
                        >
                          <Trash2 className="size-3" />
                        </button>
                      </div>
                    </div>
                  );
                })
              ) : null}
            </div>
          </div>
        ) : null}
      </div>
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 bottom-0 h-8 bg-gradient-to-t from-[var(--bg-sidebar)] to-transparent"
      />
      </div>

      <div className="border-t border-[var(--border-default)] p-2">
        <button
          type="button"
          onClick={() => openView("settings")}
          className={cn(
            "flex h-8 w-full items-center gap-2.5 rounded-[6px] px-2.5 text-[12.5px] transition-colors",
            view === "settings"
                ? "bg-[var(--bg-selected)] text-[var(--text-primary)] font-medium"
                : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)] hover:text-[var(--text-primary)]",
            collapsed && "justify-center px-0",
          )}
          title={collapsed ? `Settings (${connected ? "Connected" : connecting ? "Reconnecting" : "Disconnected"})` : "Settings"}
          aria-label={collapsed ? `Settings, ${connected ? "Connected" : connecting ? "Reconnecting" : "Disconnected"}` : "Settings"}
          data-testid="nav-settings"
        >
          <Settings className={cn("size-[16px] shrink-0", view === "settings" ? "text-[var(--kryth-brand)]" : "text-[var(--text-secondary)]")} strokeWidth={view === "settings" ? 2 : 1.75} />
          {!collapsed ? <span>Settings</span> : null}
        </button>
        {!collapsed ? (
          <div className="mt-1 flex items-center gap-2 px-2.5 py-1">
            <span
              className={cn(
                "size-1.5 rounded-full",
                connected
                  ? "bg-[var(--status-success)]"
                  : connecting
                    ? "animate-pulse bg-[var(--status-warning)]"
                    : "bg-[var(--status-error)]",
              )}
              data-testid="connection-status-dot"
            />
            <span className="text-[11px] text-[var(--text-muted)]">
              {connected ? "Connected" : connecting ? "Reconnecting..." : "Disconnected"}
            </span>
            {!connected ? (
              <button
                type="button"
                onClick={() => {
                  void (connectionError ? restartBridge() : useKrythStore.getState().connect()).catch(
                    (err) => toast.error(err instanceof Error ? err.message : String(err)),
                  );
                }}
                className="ml-auto text-[11px] font-medium text-[var(--kryth-brand)] hover:underline"
              >
                Retry
              </button>
            ) : null}
          </div>
        ) : null}
        {connectionError ? (
          <p className="mt-1 px-2.5 text-[10px] text-[var(--status-error-text)]">{connectionError}</p>
        ) : null}
      </div>
    </aside>
  );
}
