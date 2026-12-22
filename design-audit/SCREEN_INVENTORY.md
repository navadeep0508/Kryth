# KRYTH Desktop — Screen Inventory

**Source of truth:** `apps/desktop/src/` component files read in this session. Every screen below corresponds to a real component in the repository. No screens are invented.

**Layout anchor:** 4-column desktop shell — IconRail + Left Contextual Panel + Center Workspace + Bottom Panel + Right Agent Conversation Panel (`apps/desktop/src/App.tsx`).

---

## A. Shell / chrome screens (always present)

### A1. App shell (root layout)
- **Component:** `apps/desktop/src/App.tsx`
- **Purpose:** Top-level window shell; boots the bridge sidecar (`start_bridge`), manages 4-column resizable layout, keyboard shortcuts, panel tab routing, approval/notification handling.
- **Viewport:** 1280×720 → 1920×1080 Windows; panels collapse/resize and remember user state.
- **Key UI elements:** IconRail (leftmost rail), Left Contextual Panel, Center Workspace (Editor/Browser tabs), Bottom Panel (terminal), Right Agent Conversation Panel, TopBar, StatusBar, CommandPalette, ApprovalDialog, SettingsModal, SplashScreen, WelcomeView.
- **States:** connecting (SplashScreen), connected, offline, error (runtime recovery), settings-open, palette-open, approval-pending.
- **Navigation entry:** App launch; workspace switch resets `bridgeStore` and `bridgePort` to prevent stale `pendingApproval`/`sessionId` carry-over.

### A2. Top bar
- **Component:** `apps/desktop/src/components/TopBar.tsx`
- **Purpose:** Global app chrome spanning the window width.
- **Key UI elements:** Brand + app menu (File/Edit/View/Help), navigation, workspace pill + git branch, status pill, token meter, model selector, extensions button, agent panel toggle, theme toggle, native window chrome (minimize/maximize/close).
- **States:** connected/disconnected status pill; theme light/dark.
- **Navigation entry:** Always visible; clicks open settings, extensions, theme switch, agent panel toggle.

### A3. Status bar
- **Component:** `apps/desktop/src/components/StatusBar.tsx`
- **Purpose:** Bottom-edge status information.
- **Key UI elements:** Connection status, token/context meter, model, agent state, keyboard shortcuts.
- **States:** connected/disconnected/connecting; idle/thinking/responding/running/awaiting_approval agent states.

### A4. Icon rail
- **Component:** `apps/desktop/src/components/IconRail.tsx` (referenced in App.tsx)
- **Purpose:** Narrow leftmost rail with app brand mark and navigation icons.
- **Key UI elements:** KRYTH logo; icon buttons for panel switching (Explorer, Search, Source Control, Agent, Browser, Extensions, History, Settings).
- **States:** collapsed/expanded; active tab highlighted.

---

## B. Onboarding / startup screens

### B1. Splash screen (runtime startup)
- **Component:** `apps/desktop/src/components/SplashScreen.tsx`
- **Purpose:** Initializes the Python bridge; shows connection progress and recovery options on failure.
- **Key UI elements:** KRYTH logo in brand-soft circle, "Starting KRYTH Runtime" heading, "Connecting" spinner (KrythSpinner variant matrix), repo name truncation.
- **Error state:** "Runtime Recovery Required" card with AlertTriangleIcon; connection error message in monospace box; 3-step recovery list (Retry connection / Restart sidecar / Change Folder) with numbered step circles; action buttons: Change Folder, Restart Sidecar, Retry Connection.
- **States:** connecting (spinner), connection-error (retry card).
- **Navigation entry:** App launch; onRetry, onRestartSidecar, onSelectFolder.

### B2. Welcome view
- **Component:** `apps/desktop/src/components/WelcomeView.tsx`
- **Purpose:** No-workspace landing: open a repository, configure AI, or open extensions; lists recent workspaces.
- **Key UI elements:** KRYTH logo; tagline "Think. Build. Execute. Verify."; H1 "Open a repository to start"; three primary action buttons (Open Repository, Configure AI, Extensions & MCP); Recent Projects grid (up to 4) with folder icon + path truncation.
- **States:** no recent workspaces (grid hidden); recent workspaces present (grid shown).
- **Navigation entry:** App launch when no `cwd`; "Open a repository to start" → onOpenFolder.

---

## C. Left Contextual Panel screens

### C1. File Explorer
- **Component:** `apps/desktop/src/panels/FileExplorerPanel.tsx`
- **Purpose:** Workspace file tree navigation; open, create, delete files and folders.
- **Key UI elements:** PanelHeader "Explorer" with New File / New Folder / Refresh icon buttons; Open Editors tab strip (dirty indicator dot); file tree with FolderIcon/FileIcon/ChevronRight/ChevronDown, indentation by depth; inline create input (filename.ts / folder_name) with Create/Cancel; ErrorBanner; EmptyState "Empty workspace".
- **States:** loading (initial refreshRoot), empty, error (ErrorBanner with message + dismiss), populated tree, create-mode (inline input active), dirty tab (dot indicator), selected tab (brand-active-indicator accent).
- **Navigation entry:** Left panel; command palette "Open File Explorer" (Ctrl+Shift+E); click file to open in editor.

### C2. Search
- **Component:** `apps/desktop/src/panels/SearchPanel.tsx`
- **Purpose:** Workspace-wide text/symbol/regex search; open matching files.
- **Key UI elements:** PanelHeader "Search" with result-count Badge; search input (magnifying glass icon, placeholder "Search files, symbols, regex..."); "Find Matches" primary button (loading state, disabled when no cwd/query); results list with file name + L{line} badge + matched text + full path; EmptyState "No matches found" / "Search workspace"; ErrorBanner.
- **States:** idle, searching (spinner/button disabled), results, no matches, error.
- **Navigation entry:** Left panel; command palette "Open Global Search" (Ctrl+Shift+F); Enter in input triggers search.

### C3. Source Control (Git)
- **Component:** `apps/desktop/src/panels/GitPanel.tsx`
- **Purpose:** Git status, stage/unstage/discard, commit; view file diffs.
- **Key UI elements:** PanelHeader "Source Control" with branch subtitle + Refresh icon; commit message textarea + "Commit to {branch}" button; status summary (is_repo, branch, entries); per-file rows with name, staged/untracked/modified badges, index/worktree status chars, Undo/Stage/Unstage action buttons; EmptyState "No workspace open" / "Not a Git repository" / "Working tree clean"; ErrorBanner; success notice (CheckCircleIcon).
- **States:** not a repo, clean tree, modified files, committing, error, notice.
- **Navigation entry:** Left panel; command palette "Open Git Changes" (Ctrl+Shift+G); click a file → `setActiveDiff` opens diff in EditorPanel.

### C4. Intelligence (Context / Checkpoints / Diagnostics)
- **Component:** `apps/desktop/src/panels/IntelligencePanel.tsx`
- **Purpose:** Context budget, session statistics, compaction, checkpoints timeline, system doctor diagnostics.
- **Key UI elements:** SubTab row (Context / History / Doctor) with counts; Refresh diagnostics icon button.
  - **Context sub-tab:** Resource Utilization card (context window % badge + progress bar + tokens used/limit); Session Statistics stat cards (Agent Turns, Total Tokens, Input Cache, Completion); Context Maintenance card (compact focus input + Run button; last compaction message).
  - **Checkpoints sub-tab:** New Checkpoint card (label input + Save button); Timeline list of checkpoints (label, Auto/Manual badge, Turn + msgs, Rewind button); EmptyState "No checkpoints saved".
  - **Diagnostics sub-tab:** System Health card with DoctorRows (Active Provider, Model Identifier, API Connection success/danger, Base Endpoint, Config Directory, Stored Providers); errors list; EmptyState "System diagnostics offline".
- **States:** connected/disconnected (refresh disabled when not connected); agent running (compact/save/rewind disabled); doctor offline; checkpoints empty; errors present.
- **Navigation entry:** Left panel; command palette "Open Intelligence & Diagnostics".

---

## D. Center Workspace screens (editor / browser tabs)

### D1. Editor (Monaco) + diff review
- **Component:** `apps/desktop/src/panels/EditorPanel.tsx`
- **Purpose:** Code editing (Monaco), file diff review, AI change acceptance/rejection.
- **Key UI elements:**
  - **Tab bar:** open tabs (file icon + name + dirty dot + close button), "AI Changes (N)" button, "Save Changes" button (when dirty).
  - **Diff header bar:** status badge (A/D/M) + path + +/- counts; Split/Inline toggle; Reject/Accept/Close Diff buttons.
  - **Multi-file AI changes strip:** scrollable chip list of changes with badge, name, +/− counts; Reject All / Accept All.
  - **Save error banner:** save error + Compare Disk / Reload File buttons.
  - **Breadcrumb + compact editor tools:** path segments, language chip, Find in file / Toggle word wrap / Toggle minimap icon buttons.
  - **Editor canvas:** Monaco DiffEditor (read-only diff mode) or Monaco Editor (editable); font-size/minimap/word-wrap options; "Initializing editor..." / MonacoFallback ("Editor Unavailable" + Retry + raw content).
- **States:** no file open (EmptyState "No file open"), loading editor, error fallback, normal edit, diff mode (side-by-side/inline), save-error, AI-changes-present.
- **Themes:** `kryth-midnight` (dark) / `kryth-light` (light) Monaco themes registered in `registerKrythMonacoThemes`.
- **Navigation entry:** Left panel file click; command palette "Open Code Editor"; AI change chip in tab bar.

### D2. Terminal (xterm)
- **Component:** `apps/desktop/src/panels/TerminalPanel.tsx`
- **Purpose:** Live ConPTY shell session inside the desktop app.
- **Key UI elements:** xterm terminal container; theme objects `MIDNIGHT_DARK_XTERM` / `CRISP_LIGHT_XTERM` (16-color ANSI palette); font family `JetBrains Mono, Geist Mono, Cascadia Code, Consolas, monospace`; lineHeight 1.35; cursorBlink true.
- **Behavior:** spawns shell via `terminal_spawn`, writes via `terminal_write`, resizes via `terminal_resize`, kills via `terminal_kill` on unmount; listens to `terminal:output` events; handles `kryth:terminal-clear`; defers open past React StrictMode via requestAnimationFrame.
- **States:** initializing, connected, unavailable-in-browser-mode, error message written to terminal.
- **Known gap (DEVELOPMENT_STATUS.md M10):** current Rust module uses redirected pipes, not ConPTY; no resize implementation or Windows process-tree containment; xterm panel is a scaffold.
- **Navigation entry:** Bottom panel; command palette "Open Terminal".

### D3. Browser
- **Component:** `apps/desktop/src/panels/BrowserPanel.tsx` (referenced in CommandPalette `tab-browser`; not read in this session)
- **Purpose:** Built-in WebView2 / Edge extension browser execution target.
- **Navigation entry:** Center workspace tab; command palette "Open Browser"; Settings → Browser & Edge Extension (Internal WebView2 / Auto / Edge Extension Only).

---

## E. Right Agent Conversation Panel screens

### E1. Agent conversation
- **Component:** `apps/desktop/src/components/ConversationPanel.tsx` (referenced in App.tsx; noted read previously, content large)
- **Purpose:** Agent chat: streamed messages, tool calls, approvals, plan.
- **Key UI elements (inferred from bridgeStore + protocol types):** conversation thread, message streaming, activeToolCalls tracking, finalized streamed content on `agent_end`/`agent_error` including interruption notices; agent states idle/thinking/responding/running/awaiting_approval.
- **States:** idle, thinking, responding, running, awaiting_approval, completed, failed, interrupted.
- **Navigation entry:** Right panel; command palette tab routing; toggle via TopBar agent panel button (Ctrl+Shift+B).

---

## F. Modal / overlay screens

### F1. Approval dialog
- **Component:** `apps/desktop/src/components/ApprovalDialog.tsx`
- **Purpose:** Modal approval request for tool calls (Python boundary).
- **Key UI elements:** ShieldIcon (brand link / danger color), `Approval required · {tool_name}` header, badges (Python boundary / Critical risk), tool icon circle, tool name + description, target display (extractApprovalTarget), Command Execution block (`$ {command}`) or Diff Preview or Parameters (JSON), Affected Files list (FileIcon + path), action row: Reject Action (ghost) / Trust Session (secondary) / Approve Once or Approve Risk (primary/danger).
- **States:** pending approval present/absent (renders null when no `pendingApproval`); dangerous vs normal tool; command vs diff vs params content.
- **Navigation entry:** Triggered by `pendingApproval` in bridgeStore; modal overlay (z-50, backdrop-blur).
- **Constraint:** APPROVAL_BACKEND_ONLY — frontend only renders; enforcement is in Python `safety/approval.py`.

### F2. Settings modal
- **Component:** `apps/desktop/src/components/SettingsModal.tsx`
- **Purpose:** App settings with tabs: General, Models, Keybindings, Appearance, plus per-project overrides.
- **Key UI elements:** Left nav column (Settings + Projects list); right content column:
  - **General:** Interface Layout (Focused / Software Engineering cards), Browser & Edge Extension (target select + extension status + Check button + Edge Add-ons link + WebView2 Verify button), Global Permissions (permission preset on_request/plan/auto + Tool permissions + Network rules sub-views), Input Box Behavior (queued messages queue/immediate; send shortcut Enter/Ctrl+Enter), Re-run Setup Wizard button.
  - **Tool permissions sub-view:** File Edits & Writes / Shell Commands each with allow/ask/deny toggle chips.
  - **Network rules sub-view:** allow/deny select + domain input + Add button; Allowed Domains / Denied Domains cards with remove.
  - **Models:** provider select (configured badge), API key password input + provider portal link, Active Model select with [VL] vision badge, Apply Model Configuration button.
  - **Shortcuts:** keybindings table (Ctrl+K palette, Ctrl+, settings, Ctrl+B sidebar, Ctrl+Shift+B agent, Ctrl+` terminal, Ctrl+Shift+X extensions, Ctrl+Shift+E explorer, Ctrl+Shift+F search, Ctrl+Shift+G git, Ctrl+S save, Enter/Ctrl+Enter send).
  - **Appearance:** Color Theme (Crisp Light / Midnight Blue / System Default with swatches), Editor & Terminal (font size +/- toggles, word wrap, minimap, terminal font size), Runtime Diagnostics (session/epoch, Restart Bridge Runtime).
  - **Project overrides:** project path + project instructions override textarea.
- **States:** tab selected/sub-view; saved notice flash (2.5s); extension checking; browser check idle/checking/ready/error.
- **Navigation entry:** TopBar settings (Ctrl+,); Escape closes; Escape in sub-view returns to none.

### F3. Command palette
- **Component:** `apps/desktop/src/components/CommandPalette.tsx`
- **Purpose:** Searchable command palette (Ctrl+K).
- **Key UI elements:** Search input (> prompt, Esc hint), categorized command list (category chip + label + shortcut Kbd), footer count + "↑↓ Navigate · Enter Execute".
- **Categories:** Actions, Appearance, View, Application, Workspace, Recent Tasks.
- **States:** open/closed; query empty (all commands); query filtering; no matches.
- **Navigation entry:** Ctrl+K; Esc closes; Enter executes selected.

### F4. Splash error recovery (included in B1)
Covered under Splash Screen.

---

## G. Supporting / sub-components (not standalone screens)

| Component | Role |
|---|---|
| `UI.tsx` | Shared component library: Button, IconButton, Card, Input, Badge, StatusBadge, Kbd, Chip, ListItem, SectionHeader, PanelHeader, ToggleSwitch, EmptyState, ErrorBanner, Spinner |
| `Icons.tsx` | Icon components (CheckIcon, CloseIcon, CpuIcon, FolderIcon, KeyboardIcon, LayersIcon, SettingsIcon, ShieldIcon, ExternalLinkIcon, AlertTriangleIcon, ChevronDownIcon, ChevronRightIcon, FileIcon, PlusIcon, RefreshIcon, SearchIcon, GitBranchIcon, CheckCircleIcon, ActivityIcon, HistoryIcon, CodeIcon, MapIcon, WrapTextIcon, PlugIcon) |
| `KrythLogo.tsx` | Brand logo mark |
| `KrythSpinner.tsx` | Loading spinner (variant matrix) |
| `MarkdownRenderer.tsx` | Rendered agent message content (referenced) |
| `MCPAuthCard.tsx` | MCP auth card (referenced) |
| `RightWorkspacePane.tsx` | Right panel tab host with `RightPaneTab` type (home/files/editor/git/search/terminal/browser/tests/intelligence) |
| `ApprovalPrompt.tsx` | TUI approval prompt (keyboard y/a/n/esc) — terminal-side, not desktop |
| `DiffView.tsx` | TUI diff view — terminal-side |
| `BrowserToolView.tsx`, `EditToolView.tsx`, `ReadToolView.tsx`, `ResearchToolView.tsx`, `SearchToolView.tsx`, `TerminalToolView.tsx`, `ToolCallItem.tsx` | TUI tool-call renderers — terminal-side |

---

## H. TUI (terminal UI) — out of scope for desktop redesign but shares protocol

- **Component:** `tui/src/App.tsx` — Header, ConversationView, PlanPanel, ApprovalPrompt, PromptInput, StatusBar, ModalOverlay, LiveIndicators, DiffView.
- **Note:** TUI mirrors desktop functionality terminal-side with the same protocol types (`tui/src/protocol/types.ts`). The desktop redesign covers `apps/desktop/` only.

---

## I. States required on every screen (per UI_UX_SPEC.md)

Every async surface must have: **loading, empty, error, offline, and success states.** Observed coverage:
- FileExplorer: loading (implicit refresh), empty (EmptyState), error (ErrorBanner), success (create/delete).
- Search: empty, searching, results, error.
- Git: clean tree, modified, error, success notice.
- Intelligence: offline EmptyState, diagnostics errors, checkpoints empty.
- Editor: initializing, MonacoFallback error, save error, no-file EmptyState.
- ApprovalDialog: pending/none.
- Settings: saved notice flash, extension check error, browser check error.

Keyboard focus: focus-visible rings (`focus-visible:ring-2 focus-visible:ring-[var(--brand-focus-ring)]`) used throughout; Escape closes modals/palette; Arrow navigation in palette.
