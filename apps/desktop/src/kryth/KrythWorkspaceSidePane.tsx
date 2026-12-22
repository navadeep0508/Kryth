import * as React from "react";
import {
  Check,
  ChevronRight,
  FileCode2,
  FilePlus,
  Folder,
  FolderPlus,
  GitBranch,
  GitCommit,
  ListChecks,
  Pencil,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Trash2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  isTauriEnvironment,
  krythNative,
  type KrythFileEntry,
  type KrythGitStatusSummary,
  type KrythSearchMatch,
} from "@/services/krythClient";
import { useKrythStore } from "@/services/krythStore";

export function KrythWorkspaceSidePane() {
  const { cwd, workspaceName, planSteps, changedFiles } = useKrythStore();
  const [tab, setTab] = React.useState<"files" | "changes" | "plan">("files");

  // File browser state
  const [relPath, setRelPath] = React.useState(".");
  const [entries, setEntries] = React.useState<KrythFileEntry[]>([]);
  const [dirLoaded, setDirLoaded] = React.useState(false);
  const [selectedFile, setSelectedFile] = React.useState<string | null>(null);
  const [originalContent, setOriginalContent] = React.useState("");
  const [fileContent, setFileContent] = React.useState("");
  const [dirtyFile, setDirtyFile] = React.useState(false);
  const [newEntryName, setNewEntryName] = React.useState("");
  const [creatingKind, setCreatingKind] = React.useState<"file" | "dir" | null>(null);
  const [renamingPath, setRenamingPath] = React.useState<string | null>(null);
  const [renameTarget, setRenameTarget] = React.useState("");
  const [searchQuery, setSearchQuery] = React.useState("");
  const [searchHits, setSearchHits] = React.useState<KrythSearchMatch[]>([]);
  const [fileError, setFileError] = React.useState<string | null>(null);

  // Git state
  const [gitStatus, setGitStatus] = React.useState<KrythGitStatusSummary | null>(null);
  const [gitDiff, setGitDiff] = React.useState<string>("");
  const [commitMessage, setCommitMessage] = React.useState("");
  const [gitBusy, setGitBusy] = React.useState(false);

  const changedFileList = React.useMemo(() => Object.values(changedFiles), [changedFiles]);

  const loadDirectory = React.useCallback(
    async (target = relPath) => {
      if (!isTauriEnvironment() || !cwd) {
        setEntries([]);
        setDirLoaded(false);
        return;
      }
      setFileError(null);
      try {
        const list = await krythNative.listDir(cwd, target);
        const sorted = [...list].sort((a, b) => {
          if (a.is_dir !== b.is_dir) return a.is_dir ? -1 : 1;
          return a.name.localeCompare(b.name);
        });
        setEntries(sorted);
        setRelPath(target);
        setDirLoaded(true);
      } catch (err) {
        setEntries([]);
        setDirLoaded(true);
        setFileError(err instanceof Error ? err.message : String(err));
      }
    },
    [cwd, relPath],
  );

  const loadGit = React.useCallback(async () => {
    if (!isTauriEnvironment() || !cwd) return;
    setGitBusy(true);
    try {
      const [status, diff] = await Promise.all([
        krythNative.gitStatus(cwd),
        krythNative.gitDiff(cwd),
      ]);
      setGitStatus(status);
      setGitDiff(diff);
    } catch {
      setGitStatus(null);
    } finally {
      setGitBusy(false);
    }
  }, [cwd]);

  React.useEffect(() => {
    setSelectedFile(null);
    setDirtyFile(false);
    setDirLoaded(false);
    setRelPath(".");
    void loadDirectory(".");
  }, [cwd]);

  React.useEffect(() => {
    if (tab === "changes") {
      void loadGit();
    }
  }, [tab, loadGit]);

  const openFile = async (path: string) => {
    if (!isTauriEnvironment() || !cwd) return;
    setFileError(null);
    try {
      const content = await krythNative.readFile(cwd, path);
      setSelectedFile(path);
      setOriginalContent(content);
      setFileContent(content);
      setDirtyFile(false);
    } catch (err) {
      setFileError(err instanceof Error ? err.message : String(err));
    }
  };

  const saveFile = async () => {
    if (!isTauriEnvironment() || !cwd || !selectedFile) return;
    setFileError(null);
    try {
      await krythNative.writeFile(cwd, selectedFile, originalContent, fileContent);
      setOriginalContent(fileContent);
      setDirtyFile(false);
    } catch (err) {
      setFileError(err instanceof Error ? err.message : String(err));
    }
  };

  const createWorkspaceEntry = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isTauriEnvironment() || !cwd || !creatingKind) return;
    const raw = newEntryName.trim();
    if (!raw) return;
    const targetPath = relPath === "." ? raw : `${relPath}/${raw}`;
    setFileError(null);
    try {
      if (creatingKind === "file") {
        await krythNative.createFile(cwd, targetPath);
      } else {
        await krythNative.createDir(cwd, targetPath);
      }
      setCreatingKind(null);
      setNewEntryName("");
      await loadDirectory(relPath);
      if (creatingKind === "file") {
        await openFile(targetPath);
      }
    } catch (err) {
      setFileError(err instanceof Error ? err.message : String(err));
    }
  };

  const commitRename = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isTauriEnvironment() || !cwd || !renamingPath) return;
    const next = renameTarget.trim();
    if (!next || next === renamingPath) {
      setRenamingPath(null);
      return;
    }
    setFileError(null);
    try {
      await krythNative.renamePath(cwd, renamingPath, next);
      if (selectedFile === renamingPath) setSelectedFile(next);
      setRenamingPath(null);
      await loadDirectory(relPath);
    } catch (err) {
      setFileError(err instanceof Error ? err.message : String(err));
    }
  };

  const removeEntry = async (targetPath: string) => {
    if (!isTauriEnvironment() || !cwd) return;
    setFileError(null);
    try {
      await krythNative.deletePath(cwd, targetPath);
      if (selectedFile === targetPath) {
        setSelectedFile(null);
        setDirtyFile(false);
      }
      await loadDirectory(relPath);
    } catch (err) {
      setFileError(err instanceof Error ? err.message : String(err));
    }
  };

  const runSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!isTauriEnvironment() || !cwd) return;
    const q = searchQuery.trim();
    if (!q) {
      setSearchHits([]);
      return;
    }
    try {
      const hits = await krythNative.searchWorkspace(cwd, q, 100);
      setSearchHits(hits);
    } catch (err) {
      setFileError(err instanceof Error ? err.message : String(err));
    }
  };

  const goParentDir = () => {
    if (relPath === "." || !relPath) return;
    const parts = relPath.split("/").filter(Boolean);
    parts.pop();
    void loadDirectory(parts.length ? parts.join("/") : ".");
  };

  const gitCommitAll = async () => {
    if (!isTauriEnvironment() || !cwd || !commitMessage.trim()) return;
    setGitBusy(true);
    try {
      const paths = [
        ...(gitStatus?.modified ?? []),
        ...(gitStatus?.untracked ?? []),
        ...(gitStatus?.unstaged?.map((u) => u.path) ?? []),
      ];
      if (paths.length > 0) {
        await krythNative.gitStage(cwd, Array.from(new Set(paths)));
      }
      await krythNative.gitCommit(cwd, commitMessage.trim());
      setCommitMessage("");
      await loadGit();
    } catch (err) {
      setFileError(err instanceof Error ? err.message : String(err));
    } finally {
      setGitBusy(false);
    }
  };

  return (
    <aside
      className="flex h-full w-[340px] shrink-0 flex-col border-l border-[var(--border-default)] bg-[var(--bg-panel)]"
      data-testid="kryth-workspace-sidepane"
    >
      {/* Tab Header */}
      <div className="flex items-center gap-1 border-b border-[var(--border-default)] px-3 py-2">
        <button
          type="button"
          onClick={() => setTab("files")}
          className={cn(
            "inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[12px] transition-colors",
            tab === "files"
              ? "bg-[var(--bg-selected)] text-[var(--text-primary)] font-medium"
              : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]",
          )}
        >
          <Folder className="size-3.5" /> Files
        </button>
        <button
          type="button"
          onClick={() => setTab("changes")}
          className={cn(
            "inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[12px] transition-colors",
            tab === "changes"
              ? "bg-[var(--bg-selected)] text-[var(--text-primary)] font-medium"
              : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]",
          )}
        >
          <GitBranch className="size-3.5" /> Changes
          {changedFileList.length > 0 ? (
            <span className="rounded-full bg-[var(--kryth-brand-link)] px-1.5 text-[10px] text-white">
              {changedFileList.length}
            </span>
          ) : null}
        </button>
        <button
          type="button"
          onClick={() => setTab("plan")}
          className={cn(
            "inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-[12px] transition-colors",
            tab === "plan"
              ? "bg-[var(--bg-selected)] text-[var(--text-primary)] font-medium"
              : "text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]",
          )}
        >
          <ListChecks className="size-3.5" /> Plan
          {planSteps.length > 0 ? (
            <span className="rounded-full bg-[var(--bg-hover)] px-1.5 text-[10px]">
              {planSteps.length}
            </span>
          ) : null}
        </button>
      </div>

      {fileError ? (
        <div className="border-b border-[var(--status-error)]/25 bg-[var(--status-error)]/10 px-3 py-1.5 text-[11px] text-[var(--status-error-text)]">
          {fileError}
        </div>
      ) : null}

      {/* FILES TAB */}
      {tab === "files" ? (
        <div className="flex flex-1 min-h-0 flex-col">
          <form onSubmit={runSearch} className="flex items-center gap-1.5 border-b border-[var(--border-default)] p-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-2 top-1/2 size-3.5 -translate-y-1/2 text-[var(--text-secondary)]" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search workspace..."
                className="w-full rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] py-1 pl-7 pr-2 text-[12px] text-[var(--text-primary)] outline-none focus:border-[var(--kryth-brand-link)]"
              />
            </div>
            <Button variant="ghost" size="icon-xs" onClick={() => void loadDirectory(relPath)} title="Refresh">
              <RefreshCw className="size-3.5" />
            </Button>
          </form>

          {searchHits.length > 0 ? (
            <div className="max-h-44 overflow-y-auto border-b border-[var(--border-default)] bg-[var(--bg-subtle)] p-2 space-y-1">
              <div className="flex items-center justify-between text-[10px] text-[var(--text-secondary)]">
                <span>Search results ({searchHits.length})</span>
                <button type="button" onClick={() => setSearchHits([])} className="underline">
                  Clear
                </button>
              </div>
              {searchHits.map((hit, idx) => (
                <button
                  key={`${hit.path}:${hit.line}:${idx}`}
                  type="button"
                  onClick={() => void openFile(hit.path)}
                  className="block w-full rounded px-2 py-1 text-left text-[11px] hover:bg-[var(--bg-hover)]"
                >
                  <div className="truncate font-mono text-[var(--kryth-brand-link)]">
                    {hit.path}:{hit.line}
                  </div>
                  <div className="truncate text-[var(--text-secondary)]">{hit.text}</div>
                </button>
              ))}
            </div>
          ) : null}

          <div className="flex items-center justify-between border-b border-[var(--border-default)] px-3 py-1 text-[11px] text-[var(--text-secondary)]">
            <span className="truncate font-mono">
              {relPath === "." ? workspaceName || cwd || "." : relPath}
            </span>
            <div className="flex items-center gap-1 shrink-0">
              {isTauriEnvironment() ? (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      setCreatingKind(creatingKind === "file" ? null : "file");
                      setNewEntryName("");
                    }}
                    className="rounded p-0.5 hover:bg-[var(--bg-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    title="New File"
                  >
                    <FilePlus className="size-3.5" />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setCreatingKind(creatingKind === "dir" ? null : "dir");
                      setNewEntryName("");
                    }}
                    className="rounded p-0.5 hover:bg-[var(--bg-hover)] text-[var(--text-secondary)] hover:text-[var(--text-primary)]"
                    title="New Folder"
                  >
                    <FolderPlus className="size-3.5" />
                  </button>
                </>
              ) : null}
              {relPath !== "." ? (
                <button type="button" onClick={goParentDir} className="underline ml-1">
                  Up
                </button>
              ) : null}
            </div>
          </div>

          {creatingKind ? (
            <form
              onSubmit={createWorkspaceEntry}
              className="flex items-center gap-1.5 border-b border-[var(--border-default)] bg-[var(--bg-subtle)] px-2 py-1.5"
            >
              <input
                autoFocus
                type="text"
                value={newEntryName}
                onChange={(e) => setNewEntryName(e.target.value)}
                placeholder={creatingKind === "file" ? "new-file.ts" : "new-folder"}
                className="flex-1 rounded border border-[var(--kryth-brand-link)] bg-[var(--bg-panel)] px-2 py-0.5 font-mono text-[11px] outline-none"
              />
              <Button type="submit" size="xs">
                Add
              </Button>
            </form>
          ) : null}

          <div className="flex-1 min-h-0 overflow-y-auto p-2 space-y-0.5">
            {!isTauriEnvironment() ? (
              <p className="p-2 text-[12px] text-[var(--text-secondary)]">
                Workspace directory listing uses native Tauri file APIs.
              </p>
            ) : !dirLoaded ? (
              <p className="p-2 text-[12px] text-[var(--text-secondary)]">Loading workspace files...</p>
            ) : entries.length === 0 ? (
              <p className="p-2 text-[12px] text-[var(--text-secondary)]">Directory is empty.</p>
            ) : (
              entries.map((entry) => (
                <div
                  key={entry.path}
                  className={cn(
                    "group flex w-full items-center gap-1.5 rounded-lg px-2 py-1 text-[12px] transition-colors hover:bg-[var(--bg-hover)]",
                    selectedFile === entry.path && "bg-[var(--bg-selected)] font-medium",
                  )}
                >
                  {renamingPath === entry.path ? (
                    <form onSubmit={commitRename} className="flex flex-1 items-center gap-1">
                      <input
                        autoFocus
                        type="text"
                        value={renameTarget}
                        onChange={(e) => setRenameTarget(e.target.value)}
                        onBlur={() => setRenamingPath(null)}
                        className="flex-1 rounded border border-[var(--kryth-brand-link)] bg-[var(--bg-panel)] px-1.5 py-0.5 font-mono text-[11px]"
                      />
                    </form>
                  ) : (
                    <>
                      <button
                        type="button"
                        onClick={() =>
                          entry.is_dir ? void loadDirectory(entry.path) : void openFile(entry.path)
                        }
                        className="flex flex-1 min-w-0 items-center gap-2 text-left"
                      >
                        {entry.is_dir ? (
                          <Folder className="size-3.5 shrink-0 text-[var(--kryth-brand-link)]" />
                        ) : (
                          <FileCode2 className="size-3.5 shrink-0 text-[var(--text-secondary)]" />
                        )}
                        <span className="flex-1 truncate text-[var(--text-primary)]">{entry.name}</span>
                        {entry.is_dir ? (
                          <ChevronRight className="size-3 text-[var(--text-secondary)]" />
                        ) : null}
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setRenamingPath(entry.path);
                          setRenameTarget(entry.path);
                        }}
                        className="hidden group-hover:inline-flex rounded p-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-panel)]"
                        title={`Rename ${entry.name}`}
                      >
                        <Pencil className="size-3" />
                      </button>
                      <button
                        type="button"
                        onClick={() => void removeEntry(entry.path)}
                        className="hidden group-hover:inline-flex rounded p-0.5 text-[var(--status-error-text)] hover:bg-[var(--bg-panel)]"
                        title={`Delete ${entry.name}`}
                      >
                        <Trash2 className="size-3" />
                      </button>
                    </>
                  )}
                </div>
              ))
            )}
          </div>

          {selectedFile ? (
            <div className="flex h-[240px] flex-col border-t border-[var(--border-default)] bg-[var(--bg-subtle)]">
              <div className="flex items-center justify-between border-b border-[var(--border-default)] px-2.5 py-1 text-[11px]">
                <span className="truncate font-mono text-[var(--text-primary)]">{selectedFile}</span>
                <div className="flex items-center gap-1">
                  {dirtyFile ? (
                    <Button size="xs" onClick={() => void saveFile()}>
                      <Save className="size-3 mr-1" /> Save
                    </Button>
                  ) : null}
                  <button
                    type="button"
                    onClick={() => setSelectedFile(null)}
                    className="rounded px-1.5 py-0.5 text-[var(--text-secondary)] hover:bg-[var(--bg-hover)]"
                  >
                    Close
                  </button>
                </div>
              </div>
              <textarea
                value={fileContent}
                onChange={(e) => {
                  setFileContent(e.target.value);
                  setDirtyFile(true);
                }}
                spellCheck={false}
                className="flex-1 resize-none bg-transparent p-2 font-mono text-[11px] leading-relaxed text-[var(--text-primary)] outline-none"
              />
            </div>
          ) : null}
        </div>
      ) : null}

      {/* CHANGES & GIT TAB */}
      {tab === "changes" ? (
        <div className="flex flex-1 min-h-0 flex-col overflow-y-auto p-3 space-y-3">
          {changedFileList.length > 0 ? (
            <div className="space-y-2">
              <div className="text-[11px] font-semibold  tracking-wide text-[var(--text-secondary)]">
                Agent File Diffs ({changedFileList.length})
              </div>
              {changedFileList.map((file) => (
                <details
                  key={file.path}
                  open
                  className="rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-2"
                >
                  <summary className="cursor-pointer font-mono text-[11px] font-medium text-[var(--text-primary)]">
                    {file.path}
                  </summary>
                  {file.diff ? (
                    <pre className="mt-2 max-h-44 overflow-auto font-mono text-[10px] leading-relaxed text-[var(--text-primary)]">
                      {file.diff}
                    </pre>
                  ) : null}
                </details>
              ))}
            </div>
          ) : null}

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold  tracking-wide text-[var(--text-secondary)]">
                Git Working Tree {gitStatus?.branch ? `(${gitStatus.branch})` : ""}
              </span>
              <Button variant="ghost" size="icon-xs" onClick={() => void loadGit()} disabled={gitBusy}>
                <RefreshCw className={cn("size-3.5", gitBusy && "animate-spin")} />
              </Button>
            </div>

            {gitStatus ? (
              <div className="space-y-2 text-[11px]">
                <div className="flex gap-1.5">
                  <input
                    type="text"
                    value={commitMessage}
                    onChange={(e) => setCommitMessage(e.target.value)}
                    placeholder="Commit message..."
                    className="flex-1 rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] px-2.5 py-1 text-[12px] outline-none focus:border-[var(--kryth-brand-link)]"
                  />
                  <Button
                    size="xs"
                    disabled={gitBusy || !commitMessage.trim()}
                    onClick={() => void gitCommitAll()}
                  >
                    <GitCommit className="size-3 mr-1" /> Commit
                  </Button>
                </div>

                {gitDiff ? (
                  <pre className="max-h-72 overflow-auto rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-2 font-mono text-[10px] text-[var(--text-primary)]">
                    {gitDiff}
                  </pre>
                ) : (
                  <p className="text-[12px] text-[var(--text-secondary)]">Working tree is clean.</p>
                )}

                {(gitStatus.modified?.length || gitStatus.unstaged?.length) ? (
                  <Button
                    variant="outline"
                    size="xs"
                    disabled={gitBusy}
                    onClick={async () => {
                      const paths = Array.from(
                        new Set([
                          ...(gitStatus.modified ?? []),
                          ...(gitStatus.unstaged?.map((u) => u.path) ?? []),
                        ]),
                      );
                      if (paths.length) {
                        await krythNative.gitDiscard(cwd, paths);
                        await loadGit();
                      }
                    }}
                  >
                    <RotateCcw className="size-3 mr-1" /> Discard Unstaged Changes
                  </Button>
                ) : null}
              </div>
            ) : (
              <p className="text-[12px] text-[var(--text-secondary)]">
                No Git status available for this workspace.
              </p>
            )}
          </div>
        </div>
      ) : null}

      {/* PLAN TAB */}
      {tab === "plan" ? (
        <div className="flex-1 overflow-y-auto p-3 space-y-2">
          {planSteps.length === 0 ? (
            <p className="text-[12px] text-[var(--text-secondary)]">
              Multi-step execution plans emitted by KRYTH will appear here live.
            </p>
          ) : (
            planSteps.map((step, index) => (
              <div
                key={`${step.title}-${index}`}
                className="flex items-start gap-2 rounded-lg border border-[var(--border-default)] bg-[var(--bg-subtle)] p-2.5 text-[12px]"
              >
                <span
                  className={cn(
                    "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border text-[10px]",
                    step.status === "done" || step.status === "completed"
                      ? "border-[var(--status-success)] bg-[var(--status-success)] text-white"
                      : step.status === "in_progress"
                        ? "border-[var(--kryth-brand-link)] text-[var(--kryth-brand-link)]"
                        : "border-[var(--border-default)] text-[var(--text-secondary)]",
                  )}
                >
                  {step.status === "done" || step.status === "completed" ? (
                    <Check className="size-2.5" />
                  ) : (
                    index + 1
                  )}
                </span>
                <div className="min-w-0 flex-1">
                  <div className="font-medium text-[var(--text-primary)]">{step.title}</div>
                  <div className="text-[10px] capitalize text-[var(--text-secondary)]">{step.status}</div>
                </div>
              </div>
            ))
          )}
        </div>
      ) : null}
    </aside>
  );
}
