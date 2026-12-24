export interface RightPanelTabCandidate {
  id: string;
  kind: "file" | "artifact" | "browser" | "tasks";
  title: string;
  path?: string;
  content?: string;
  artifactType?: string;
}

function isArtifactPath(path: string): boolean {
  const normalized = path.replace(/\\/g, "/").toLowerCase();
  return normalized.includes("/.kryth/artifacts/") || normalized.startsWith(".kryth/artifacts/");
}

/**
 * Pick the first genuinely modified source file path from `changedFilePaths`,
 * preferring non-artifact source files over `.kryth/artifacts/*` entries.
 */
export function pickPrimaryModifiedFilePath(changedFilePaths: string[]): string | null {
  if (!changedFilePaths || changedFilePaths.length === 0) return null;
  const nonArtifact = changedFilePaths.find((p) => !isArtifactPath(p));
  return nonArtifact ?? changedFilePaths[0] ?? null;
}

export interface ResolveDiffSelectionInput {
  tabs: RightPanelTabCandidate[];
  activeTabId: string | null;
  changedFilePaths: string[];
  userSelectedTab: boolean;
  latestNewArtifactTabId: string | null;
  latestNewArtifactHasContent: boolean;
}

/**
 * Determine which right-panel tab should be active after file or artifact updates.
 *
 * Rules:
 * 1. If the user explicitly selected an existing tab, preserve their choice.
 * 2. When modified files exist and no file tab is active yet (or an artifact tab
 *    was previously auto-focused), focus the first genuinely modified source file.
 * 3. Never auto-focus an empty artifact when modified files exist (or at all).
 * 4. Preserve null/empty state when no modified files or non-empty artifacts exist.
 */
export function resolveRightPanelSelection(input: ResolveDiffSelectionInput): string | null {
  const {
    tabs,
    activeTabId,
    changedFilePaths,
    userSelectedTab,
    latestNewArtifactTabId,
    latestNewArtifactHasContent,
  } = input;

  const activeTab = activeTabId ? tabs.find((t) => t.id === activeTabId) ?? null : null;

  // 1. Respect explicit user tab selection while that tab still exists.
  if (userSelectedTab && activeTab) {
    return activeTab.id;
  }

  // 2. Modified files take priority over empty/auto-opened artifact tabs.
  const primaryFile = pickPrimaryModifiedFilePath(changedFilePaths);
  if (primaryFile) {
    if (activeTab && activeTab.kind === "file") {
      return activeTab.id;
    }
    return `file:${primaryFile}`;
  }

  // 3. Only auto-focus a newly-created artifact if it actually has content.
  if (latestNewArtifactTabId && latestNewArtifactHasContent) {
    return latestNewArtifactTabId;
  }

  // 4. Preserve current active tab if still valid, otherwise null.
  return activeTab ? activeTab.id : null;
}
