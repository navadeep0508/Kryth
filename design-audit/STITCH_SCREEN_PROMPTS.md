# KRYTH Desktop — Google Stitch Screen Prompts (10 categories)

**How to use:** Copy the prompt for a category (or individual screen) directly into Google Stitch. Prepend the `STITCH_MASTER_PROMPT.md` context (project identity, layout, design system, constraints) so Stitch has the full picture. Each prompt below is concrete: it names real screens, files, HEX values, dimensions, and required states. No vague instructions.

**Master context to prepend to every prompt:** see `STITCH_MASTER_PROMPT.md` sections 1–5 (project identity, 4-column layout, warm-neutral/graphite design system, required states, prohibited content).

---

## Category 1 — Shell & Chrome

**Prompt:**

> Design the KRYTH Desktop shell chrome for a Tauri 2 + React desktop app on Windows (1280×720 to 1920×1080). Use the warm-neutral/graphite design system (HEX: bg-page light #F7F5F2 / dark #141210; border-default light #D8D3CB / dark #3A342F; text-primary light #1A1816 / dark #F5F1EB; brand-primary light #7A6A4E / dark #C9B69A).
>
> Screens to design:
> 1. **App shell** (`apps/desktop/src/App.tsx`) — 4-column resizable layout: IconRail (~56px) + Left Contextual Panel (~250px) + Center Workspace (flexes) + Bottom Panel (~220px) + Right Agent Conversation Panel (~380px). Panels collapse/resize and remember user state.
> 2. **TopBar** (`apps/desktop/src/components/TopBar.tsx`) — brand logo, app menu (File/Edit/View/Help), navigation, workspace pill + git branch, status pill, token meter, model selector, extensions button, agent panel toggle, theme toggle, native Windows window chrome (minimize/maximize/close).
> 3. **StatusBar** (`apps/desktop/src/components/StatusBar.tsx`) — connection status, token/context meter, model, agent state (idle/thinking/responding/running/awaiting_approval).
> 4. **IconRail** (`apps/desktop/src/components/IconRail.tsx`) — narrow leftmost rail with KRYTH brand mark and navigation icons for Explorer, Search, Source Control, Agent, Browser, Extensions, History, Settings.
>
> Constraints: no decorative gradients, no emoji navigation, restrained 1px solid borders, focus-visible ring (brand-focus #7A6A4E light / #C9B69A dark, 2px), Escape closes overlays. Show connected and disconnected status states.

---

## Category 2 — Onboarding & Startup

**Prompt:**

> Design KRYTH Desktop startup screens on Windows (1280×720 to 1920×1080), warm-neutral/graphite theme.
>
> Screens to design:
> 1. **SplashScreen** (`apps/desktop/src/components/SplashScreen.tsx`) — KRYTH logo in a brand-soft circle, "Starting KRYTH Runtime" heading, "Connecting" spinner with repo name truncation. Error state: "Runtime Recovery Required" card with alert triangle icon, connection error message in monospace box, 3-step recovery (Retry connection / Restart sidecar / Change Folder) with numbered step circles, buttons: Change Folder, Restart Sidecar, Retry Connection.
> 2. **WelcomeView** (`apps/desktop/src/components/WelcomeView.tsx`) — KRYTH logo, tagline "Think. Build. Execute. Verify.", H1 "Open a repository to start", description, three primary action buttons (Open Repository, Configure AI, Extensions & MCP), Recent Projects grid (up to 4) with folder icon + truncated path. Empty state when no recent workspaces.
>
> Constraints: monochrome black/white/neutral palette, no decorative gradients, no emoji navigation. Required states: connecting, error/recovery, idle. Show the error/recovery variant explicitly.

---

## Category 3 — Left Contextual Panel

**Prompt:**

> Design the KRYTH Desktop Left Contextual Panel (~250px, collapsible/resizable) for Windows, warm-neutral/graphite theme. Each screen must show loading, empty, error, offline, and success states.
>
> Screens to design:
> 1. **File Explorer** (`apps/desktop/src/panels/FileExplorerPanel.tsx`) — PanelHeader "Explorer" with New File / New Folder / Refresh icon buttons; Open Editors tab strip with dirty dot indicator; file tree with FolderIcon/FileIcon and ChevronRight/ChevronDown, indentation by depth; inline create input (placeholder "filename.ts" / "folder_name") with Create/Cancel buttons; EmptyState "Empty workspace"; ErrorBanner. Selected tab shows brand-active-indicator accent; dirty tab shows colored dot.
> 2. **Search** (`apps/desktop/src/panels/SearchPanel.tsx`) — PanelHeader "Search" with result-count Badge; search input (magnifying glass icon, placeholder "Search files, symbols, regex..."); "Find Matches" primary button (loading state, disabled when no query); results list: file name + L{line} badge + matched text + full path; EmptyState "No matches found" / "Search workspace"; ErrorBanner.
> 3. **Source Control / Git** (`apps/desktop/src/panels/GitPanel.tsx`) — PanelHeader "Source Control" with branch subtitle + Refresh icon; commit message textarea + "Commit to {branch}" button; status summary (is_repo, branch, entries); per-file rows: name + staged/untracked/modified badges + index/worktree status chars + Undo/Stage/Unstage buttons; EmptyState "No workspace open" / "Not a Git repository" / "Working tree clean"; ErrorBanner; success notice with CheckCircleIcon.
> 4. **Intelligence** (`apps/desktop/src/panels/IntelligencePanel.tsx`) — SubTab row: Context / History / Doctor. Context sub-tab: context window % badge + progress bar + tokens used/limit; Session Statistics stat cards (Agent Turns, Total Tokens, Input Cache, Completion); Context Maintenance card (compact focus input + Run button; last compaction message). Checkpoints sub-tab: New Checkpoint (label input + Save); Timeline list (label, Auto/Manual badge, Turn + msgs, Rewind button); EmptyState "No checkpoints saved". Diagnostics sub-tab: DoctorRows (Active Provider, Model Identifier, API Connection success/danger, Base Endpoint, Config Directory, Stored Providers); errors list; EmptyState "System diagnostics offline".
>
> Constraints: font-mono for paths/status/status chars; 10px uppercase section labels; PanelHeader height 36px; no decorative gradients.

---

## Category 4 — Center Workspace (Editor / Terminal / Browser)

**Prompt:**

> Design KRYTH Desktop Center Workspace screens (flexes to fill remaining space) for Windows, warm-neutral/graphite theme.
>
> Screens to design:
> 1. **Editor / Monaco** (`apps/desktop/src/panels/EditorPanel.tsx`) — Tab bar: open tabs with file icon + name + dirty dot + close button; "AI Changes (N)" button; "Save Changes" button (when dirty). Diff mode: header bar with status badge (A/D/M) + path + +/- counts; Split/Inline toggle; Reject/Accept/Close Diff buttons. Multi-file AI changes strip: scrollable chip list (badge, name, +/− counts) with Reject All / Accept All. Save error banner: error message + Compare Disk / Reload File buttons. Breadcrumb + tools: path segments, language chip, Find in file / Toggle word wrap / Toggle minimap icon buttons. Editor canvas: Monaco read-only DiffEditor or editable Editor; font JetBrains Mono/Geist Mono/Cascadia Code/Consolas; MonacoFallback error state ("Editor Unavailable" + Retry + raw content). EmptyState "No file open".
> 2. **Terminal** (`apps/desktop/src/panels/TerminalPanel.tsx`) — xterm.js terminal container; dark theme MIDNIGHT_DARK_XTERM (bg #101827, fg #F1F5FC, cursor #86ACF0) and light theme CRISP_LIGHT_XTERM (bg #FFFFFF, fg #17243A, cursor #315FAD); font JetBrains Mono/Geist Mono/Cascadia Code/Consolas, lineHeight 1.35; 16-color ANSI palette.
> 3. **Browser** (`apps/desktop/src/panels/BrowserPanel.tsx`) — built-in WebView2 / Edge extension browser tab (placeholder acceptable; do not invent browser UI beyond a WebView2 container).
>
> Constraints: editor tab bar height 36px; breadcrumb height 28px; no decorative gradients; show error/fallback states for Monaco and terminal-unavailable states.

---

## Category 5 — Right Agent Conversation Panel

**Prompt:**

> Design the KRYTH Desktop Right Agent Conversation Panel (~380px, collapsible/resizable) for Windows, warm-neutral/graphite theme.
>
> Screen to design:
> 1. **ConversationPanel** (`apps/desktop/src/components/ConversationPanel.tsx`) — agent chat thread with streamed messages; agent states: idle / thinking / responding / running / awaiting_approval / completed / failed / interrupted. Show active tool calls and finalized streamed content on agent_end/agent_error including interruption notices.
>
> Constraints: font-mono for tool names and command output; status colors (success #2E6B4E light / #4CAF8A dark; error #A84A4A light / #E16B70 dark); no decorative gradients; show at least the awaiting_approval and interrupted states explicitly.

---

## Category 6 — Modals & Overlays

**Prompt:**

> Design KRYTH Desktop modal and overlay screens for Windows, warm-neutral/graphite theme. All overlays use dialog-backdrop (light rgba(26,24,22,0.45) / dark rgba(16,14,12,0.6)), focus-visible ring (brand-focus #7A6A4E light / #C9B69A dark), Escape to close.
>
> Screens to design:
> 1. **ApprovalDialog** (`apps/desktop/src/components/ApprovalDialog.tsx`) — modal: ShieldIcon (brand link / danger color), header "Approval required · {tool_name}", badges "Python boundary" / "Critical risk", tool icon circle + tool name + description, target display (extractApprovalTarget), Command Execution block ("$ {command}") or Diff Preview or Parameters (JSON), Affected Files list (FileIcon + path), action row: Reject Action (ghost) / Trust Session (secondary) / Approve Once or Approve Risk (primary/danger). Show dangerous-tool and normal-tool variants; show command vs diff vs params content variants.
> 2. **SettingsModal** (`apps/desktop/src/components/SettingsModal.tsx`) — modal (~620px height, max-w-4xl): left nav column (Settings + Projects list up to 6); right content column tabs: General (Interface Layout Focused/Software Engineering cards; Browser & Edge Extension target select + extension status + Check + Verify buttons + Edge Add-ons link; Global Permissions preset on_request/plan/auto + Tool permissions + Network rules sub-views; Input Box Behavior queued messages queue/immediate + send shortcut Enter/Ctrl+Enter; Re-run Setup Wizard button); Models (provider select + API key password + provider portal link + Active Model select with [VL] vision badge + Apply button); Shortcuts keybindings table; Appearance (Color Theme: Crisp Warm / Midnight Graphite / System Default with swatches; Editor & Terminal font size +/- toggles, word wrap, minimap, terminal font size; Runtime Diagnostics session/epoch + Restart Bridge Runtime); per-project overrides (project path + instructions textarea). Show saved-notice flash (2.5s) and extension-check/browser-check error states.
> 3. **CommandPalette** (`apps/desktop/src/components/CommandPalette.tsx`) — Ctrl+K palette: search input (">" prompt, Esc hint), categorized command list (category chip + label + shortcut Kbd), footer count + "↑↓ Navigate · Enter Execute". Categories: Actions, Appearance, View, Application, Workspace, Recent Tasks. Show filtered and no-matches states.
>
> Constraints: no decorative gradients; all buttons type="button"; aria-labels on icons; z-50 backdrop / z-[60] palette layering.

---

## Category 7 — Component Library (UI primitives)

**Prompt:**

> Design the KRYTH Desktop shared component library (`apps/desktop/src/components/UI.tsx`) for Windows, warm-neutral/graphite theme. Provide exact HEX values and dimensions.
>
> Components to design:
> 1. **Button** — sizes xs (h-6, 10px), sm (h-7, 11px), md (h-8/9), lg (h-10); variants: primary (brand-primary #7A6A4E light / #C9B69A dark bg, white text), secondary (bg-elevated #F2EFEA light / #24201E dark), ghost (transparent), subtle (border text-muted), danger (status-error #A84A4A light / #E16B70 dark). States: default, hover (bg-selected #E4DFD6 light / #3A342F dark), disabled (text-muted, 40% opacity), focus-visible ring 2px brand-focus.
> 2. **IconButton** — square touch target shrink-0; active state shows brand-active-indicator accent; focus-visible ring.
> 3. **Card** — variants: default (border #D8D3CB light / #3A342F dark, bg-panel #FFFFFF light / #1C1917 dark), elevated (shadow-lg, dialog border), muted (border-subtle #ECE8E1 light / #2C2825 dark, bg-elevated). Radius md 8px default, lg 12px for dialogs.
> 4. **Input / Select / Textarea** — fill bg-surface #F2EFEA light / #24201E dark, border border-default, text text-primary, placeholder text-muted #8E887F; focus: border-focus #7A6A4E light / #C9B69A dark, ring-2 25% opacity; text-xs; font-mono for code fields (paths, keys, commands), font-sans for prose.
> 5. **Badge** — variants primary/secondary/default/info/warning/danger/success with status colors; 10px font-mono, radius-xs 4px.
> 6. **Kbd** — inline key caps: radius-xs, border border-default, bg-inset, 11px font-mono, px-1.5 py-0.5.
> 7. **PanelHeader** — height 36px, border-b border-subtle, bg-elevated, title 10px uppercase tracking-wider weight 600 text-muted; actions row right.
> 8. **EmptyState** — centered icon + title text-primary + description text-muted + optional action; py-10 to py-12, px-4.
> 9. **ErrorBanner** — border status-error-border, bg status-error-bg (#FBECEC light / #2E1B1C dark), font-mono text-xs text status-error; dismiss action.
> 10. **Spinner** (KrythSpinner) — matrix variant, 16px size, text-muted color.
>
> Constraints: no decorative gradients, no emoji navigation, solid 1px borders only, focus states on every interactive component.

---

## Category 8 — States & Edge Cases

**Prompt:**

> Design KRYTH Desktop state variants for every async screen on Windows, warm-neutral/graphite theme. Per `docs/UI_UX_SPEC.md`, every async surface needs loading, empty, error, offline, and success states. Design each state explicitly (do not omit any).
>
> States to design per screen (File Explorer, Search, Git, Intelligence, Editor, Terminal, Settings, ApprovalDialog):
> 1. **Loading** — spinner (KrythSpinner matrix 16px) + muted label, skeleton where appropriate.
> 2. **Empty** — EmptyState pattern (icon + title + description + action); screen-specific copy (e.g., "Empty workspace", "No matches found", "Working tree clean", "No checkpoints saved", "No file open", "System diagnostics offline").
> 3. **Error** — ErrorBanner (border status-error-border, bg #FBECEC light / #2E1B1C dark, text #A84A4A light / #E16B70 dark) with message + dismiss action; SplashScreen recovery variant with 3-step retry.
> 4. **Offline / disconnected** — bridge disconnected state shown in TopBar/StatusBar status pill; Settings extension check disabled when not connected; Intelligence refresh disabled when not connected.
> 5. **Success** — checkmark (CheckCircleIcon) notice (bg #EAF4EF light / #1B2E25 dark, text #2E6B4E light / #4CAF8A dark), e.g., Git commit notice, Settings "Model settings saved" flash (2.5s).
>
> Additional states: agent states (idle/thinking/responding/running/awaiting_approval/completed/failed/interrupted), approval states (pending/none), Monaco states (initializing/error fallback/normal/diff), terminal states (initializing/connected/unavailable/error).
>
> Constraints: no vague "handle errors" language — show concrete UI for each state with copy and HEX colors.

---

## Category 9 — Responsiveness & Windows Behavior

**Prompt:**

> Design KRYTH Desktop responsiveness for Windows viewports 1280×720 to 1920×1080, warm-neutral/graphite theme.
>
> Requirements:
> 1. **Panel collapse/resize** — IconRail, Left Contextual Panel (~250px), Bottom Panel (~220px), Right Agent Conversation Panel (~380px) all collapse/resize and remember user state. Center Workspace flexes.
> 2. **Layout modes** — Settings Interface Layout: "Focused / Knowledge Mode" (clean conversation thread, minimal chrome) vs "Software Engineering" (full IDE: rail, explorer, editor, agent, terminal). Show both modes side by side.
> 3. **Window chrome** — native Windows minimize/maximize/close in TopBar; theme toggle (light/dark/system).
> 4. **Keyboard shortcuts** — show Kbd key caps: Ctrl+K palette, Ctrl+, settings, Ctrl+B sidebar, Ctrl+Shift+B agent, Ctrl+` terminal, Ctrl+Shift+X extensions, Ctrl+Shift+E explorer, Ctrl+Shift+F search, Ctrl+Shift+G git, Ctrl+S save, Enter/Ctrl+Enter send. Escape closes overlays.
> 5. **DPI scaling** — per `docs/UI_UX_SPEC.md` review gate: inspect typography, overflow, scroll ownership, focus, hover/active/disabled states, accessible labels, contrast at Windows DPI scaling.
>
> Constraints: 4px spacing grid; PanelHeader 36px; editor tab bar 36px; breadcrumb 28px; no horizontal scroll; no decorative gradients.

---

## Category 10 — Design System Application

**Prompt:**

> Apply the KRYTH Desktop warm-neutral/graphite design system across all screens on Windows, warm-neutral/graphite theme. Use exact HEX values:
>
> **Color tokens:**
> - bg-page: light #F7F5F2 / dark #141210
> - bg-panel: light #FFFFFF / dark #1C1917
> - bg-elevated: light #F2EFEA / dark #24201E
> - bg-hover: light #EDE9E2 / dark #2C2825
> - bg-selected: light #E4DFD6 / dark #3A342F
> - bg-inset: light #F7F5F2 / dark #24201E
> - border-default: light #D8D3CB / dark #3A342F
> - border-subtle: light #ECE8E1 / dark #2C2825
> - border-strong: light #BFB5A8 / dark #5A554E
> - border-focus: light #7A6A4E / dark #C9B69A
> - text-primary: light #1A1816 / dark #F5F1EB
> - text-secondary: light #5A554E / dark #C9C2B8
> - text-muted: #8E887F (both themes)
> - brand-primary: light #7A6A4E / dark #C9B69A
> - brand-link: light #5B4A3A / dark #D4C4AE
> - brand-active-indicator: light #7A6A4E / dark #C9B69A
> - status-error: light #A84A4A / dark #E16B70
> - status-success: light #2E6B4E / dark #4CAF8A
> - status-warning: light #8A6414 / dark #C9A22E
> - dialog-backdrop: light rgba(26,24,22,0.45) / dark rgba(16,14,12,0.6)
>
> **Typography:** Inter/Geist UI + JetBrains Mono/Geist Mono/Cascadia Code/Consolas mono. Scale: 10/11/12/13/14/16/18/20/24px. Section labels 10px uppercase tracking-wider weight 600. Headings tracking-tight.
>
> **Spacing:** 4px base grid (2/4/6/8/10/12/14/16/20/24/32px). PanelHeader 36px, editor tab bar 36px, breadcrumb 28px.
>
> **Radius:** xs 4px / sm 6px / md 8px / lg 12px / xl 16px. Solid 1px borders only. No gradients, no emoji navigation.
>
> **Motion:** ease-out cubic-bezier(0.4,0,0.2,1); duration-fast 150ms / duration-base 250ms / duration-slow 400ms. Honor prefers-reduced-motion (disable non-essential animation; keep status spinners).
>
> **Z-index:** base 0 / dropdown 10 / sticky 20 / modal-backdrop 50 / modal 55 / palette 60 / toast 70.
>
> Deliverable: a token reference sheet plus annotated screens showing each token applied, for both light and dark themes. No decorative gradients.

---

## Usage notes

- Prepend `STITCH_MASTER_PROMPT.md` context to any of these prompts.
- Generate light and dark variants for every screen.
- Do not generate backend code, Python, Rust, or approval enforcement logic.
- Do not invent screens beyond `SCREEN_INVENTORY.md`.
- Record visual verification per `docs/UI_UX_SPEC.md` review gate (typography, overflow, scroll ownership, focus, contrast, keyboard-only completion).
