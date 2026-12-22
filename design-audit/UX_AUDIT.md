# KRYTH Desktop — UI/UX Audit

**Method:** Audited against real component source in `apps/desktop/src/` and `docs/UI_UX_SPEC.md` acceptance criteria. Issues are grounded in observed code; each finding names the file and, where applicable, the line. Severity: Critical / High / Medium / Low. No source changes are proposed here — this is an audit only.

---

## Critical

### C1. Terminal panel is a non-functional scaffold (M10 incomplete)
- **File:** `apps/desktop/src/panels/TerminalPanel.tsx`
- **Finding:** The xterm.js panel renders a shell container and wires `terminal_spawn`/`terminal_write`/`terminal_resize`/`terminal_kill`, but DEVELOPMENT_STATUS.md (M10) states the current Rust module uses redirected pipes, not ConPTY; there is no resize implementation or Windows process-tree containment. The panel "cannot meet terminal acceptance yet."
- **Impact:** The bottom panel — a core part of the 4-column IDE layout — does not deliver a usable terminal. Users cannot run shell commands inside the app despite the UI implying the capability.
- **Evidence:** `TerminalPanel.tsx` opens xterm and calls Tauri invoke commands, but `docs/DEVELOPMENT_STATUS.md` milestone M10 ("Interactive terminal") is "In progress" with acceptance unmet; `npm run tauri:dev` / live sidecar launch unverified.
- **Recommendation:** Complete ConPTY-based terminal backend, resize handling, and process-tree containment before shipping the terminal panel as functional. Until then, visually mark the panel as preview/unavailable rather than implying a working shell.

### C2. Approval enforcement lives only in frontend UI, but policy says backend-only — risk of inconsistency
- **File:** `apps/desktop/src/components/ApprovalDialog.tsx`; policy `safety/approval.py`
- **Finding:** `ApprovalDialog.tsx` renders Reject / Trust Session / Approve Once for `pendingApproval` from `bridgeStore`. AGENTS.md rule [APPROVAL_BACKEND_ONLY] states approval enforcement must be in backend code, not frontend. The frontend dialog is the enforcement *surface*, but nothing in the audited frontend files prevents a user from bypassing it.
- **Impact:** If frontend state drifts from the Python `ApprovalManager`, a tool call could be presented as approved without backend authorization.
- **Evidence:** `ApprovalDialog.tsx:15` renders null when `!pendingApproval`; actions call `onApprove`/`onReject` passed from `App.tsx`. No frontend enforcement gate observed in the dialog itself.
- **Recommendation:** Keep all approval decisions in Python `safety/approval.py`; the frontend dialog should only reflect backend decisions and never grant authority. Verify backend is the sole source of truth before any release.

### C3. No visual distinction between connected and disconnected bridge states on shell
- **File:** `apps/desktop/src/components/TopBar.tsx`, `StatusBar.tsx`; `bridgeStore`
- **Finding:** `isConnected` is tracked in `bridgeStore` and used to disable settings actions (e.g., extension check), but no persistent, high-visibility connection indicator is described in TopBar/StatusBar beyond a "status pill."
- **Impact:** Users may attempt agent actions while the bridge is disconnected, leading to silent failures or confusing behavior.
- **Evidence:** `SettingsModal.tsx:143` guards `if (!_client || !isConnected)`; `IntelligencePanel.tsx` disables refresh when `!isConnected`.
- **Recommendation:** Add a persistent connection status indicator in TopBar/StatusBar with offline state (per `UI_UX_SPEC.md` "offline state" requirement) and disable primary agent actions when disconnected.

---

## High

### H1. No theme truly matches the requested warm-neutral/graphite direction
- **File:** `apps/desktop/src/styles/tokens.css`; `SettingsModal.tsx` appearance section
- **Finding:** Current light theme uses cool slate `#F5F7FC` bg / `#315FAD` brand; dark uses `#101827` / `#527DCE`. Settings offers "Crisp Light" (cool slate + cobalt), "Midnight Blue" (deep navy/charcoal), "System Default." None of these is warm-neutral/graphite.
- **Impact:** The visual direction does not match the brand anchor in `docs/brand.md` (Obsidian `#101114`, Graphite `#1D2025`, Surface `#252930`) nor the requested warm-neutral/graphite foundation. The cobalt brand reads as a generic SaaS blue rather than a distinct KRYTH identity.
- **Evidence:** `tokens.css` light/dark token blocks; `SettingsModal.tsx:916-933` theme cards list swatches `['#F5F7FC', '#FFFFFF', '#315FAD']` and `['#101827', '#202F46', '#527DCE']`.
- **Recommendation:** Reorient the design system to warm-neutral/graphite (see `DESIGN_SYSTEM.md`): warm off-white/near-black page backgrounds, graphite panel surfaces, muted warm borders, and a restrained accent drawn from the graphite family. Keep dark + light themes.

### H2. Monaco editor error fallback is a dead end with no retry guidance
- **File:** `apps/desktop/src/panels/EditorPanel.tsx`
- **Finding:** `MonacoFallback` shows "Editor Unavailable" with a Retry button and optional raw content, but no path to reset, reload the window, or report the underlying error beyond the message string.
- **Impact:** If Monaco fails to load (a known risk in WebView2/Tauri), the editor — the center of the IDE — is unusable with no recovery flow.
- **Evidence:** `EditorPanel.tsx:142-179` MonacoFallback; retry only calls `setMonacoReady(false)` then re-imports.
- **Recommendation:** Add retry limit, error details surface, and an option to reload the editor/window. Surface the Monaco error to logs (without credentials) for diagnosis.

### H3. Diff review lacks a "compare against disk" entry in normal edit mode
- **File:** `apps/desktop/src/panels/EditorPanel.tsx`
- **Finding:** `handleCompareDisk` exists and is exposed via the save-error banner ("Compare Disk" / "Reload File"), but only appears after a save error. There is no explicit toolbar action to diff the open file against disk during normal editing.
- **Impact:** Users cannot proactively review pending working-tree changes for an open file outside the AI-change diff flow.
- **Evidence:** `EditorPanel.tsx:345-365` `handleCompareDisk`; button only rendered in save-error banner (`:782`).
- **Recommendation:** Add a "Compare with Disk" action to the editor toolbar/breadcrumb so users can diff open files against disk at any time.

### H4. No split-editor affordance outside diff mode
- **File:** `apps/desktop/src/panels/EditorPanel.tsx`
- **Finding:** Split/inline toggle exists only within `activeDiff` mode (`renderSideBySide`). The normal Monaco editor has no split-pane control.
- **Impact:** Users cannot view two files side by side, a core IDE workflow.
- **Evidence:** `EditorPanel.tsx:506-532` Split/Inline buttons are inside the diff header bar, gated on `activeDiff`.
- **Recommendation:** Add split-editor layout control to the center workspace for non-diff editing.

---

## Medium

### M1. Welcome view hides recent workspaces beyond four with no "see more"
- **File:** `apps/desktop/src/components/WelcomeView.tsx:69`
- **Finding:** `recentWorkspaces.slice(0, 4)` caps the recent-projects grid at four items; there is no "View all" or pagination.
- **Impact:** Users with more than four recent workspaces cannot access them from Welcome without using Open Repository.
- **Evidence:** `WelcomeView.tsx:69` `.slice(0, 4)`.
- **Recommendation:** Show all recent workspaces in a scrollable list, or add a "View all projects" action.

### M2. Settings modal has no visible confirmation that model/provider changes applied
- **File:** `apps/desktop/src/components/SettingsModal.tsx`
- **Finding:** `handleSaveProvider` flashes "Model settings saved" for 2.5s via `flashSaved`, but this is a transient toast-like notice inside the modal, not a persistent confirmation. No visual tie-back to the active provider/model in TopBar.
- **Impact:** Users cannot confirm at a glance whether provider/model changes took effect.
- **Evidence:** `SettingsModal.tsx:219-228` `flashSaved('Model settings saved')`.
- **Recommendation:** Persist the saved state briefly and reflect the active provider/model in TopBar status pill.

### M3. Search panel has no regex toggle, case-sensitivity, or scope controls
- **File:** `apps/desktop/src/panels/SearchPanel.tsx`
- **Finding:** Search input has a single query field and "Find Matches" button with `maxResults: 200`; no regex, case-sensitive, whole-word, or exclude/scope options.
- **Impact:** Power users lack precision search controls expected in a code IDE.
- **Evidence:** `SearchPanel.tsx:22-41` `handleSearch` passes only `query.trim()` and `maxResults`.
- **Recommendation:** Add regex/case/scope toggles to the search input row.

### M4. Git panel commit flow has no branch selector or push/pull
- **File:** `apps/desktop/src/panels/GitPanel.tsx`
- **Finding:** Commit button says "Commit to {status?.branch || 'main'}" but branch is read-only display; no stage-all, push, pull, or branch switch.
- **Impact:** Git workflow limited to local commit of individual files; no remote or branch operations.
- **Evidence:** `GitPanel.tsx:172` "Commit to {status?.branch || 'main'}"; milestone M11 "Git integration" is "Not started."
- **Recommendation:** Scope Git to status/stage/commit for now (matching M11 state) and visually gate remote/branch operations as "coming soon" rather than omitting them silently.

### M5. Approval dialog shows raw params JSON with no syntax highlighting or collapse
- **File:** `apps/desktop/src/components/ApprovalDialog.tsx:120-129`
- **Finding:** `hasParams` branch renders `JSON.stringify(params, null, 2)` in a plain `<pre>` with no highlighting, copy, or collapse for large payloads.
- **Impact:** Hard to review large parameter payloads before approving tool calls.
- **Recommendation:** Add syntax-highlighted, collapsible params preview with copy action.

---

## Low

### L1. Inconsistent terminology for "sidecar" vs "bridge" across UI
- **File:** `SplashScreen.tsx`, `SettingsModal.tsx`, `IntelligencePanel.tsx`
- **Finding:** SplashScreen says "Python bridge" and "bridge sidecar"; Settings says "Restart Bridge Runtime" and "Browser Execution Target"; Intelligence calls it "doctor" / "System Health." Users see three terms for the same backend process.
- **Impact:** Mild cognitive load when reading error messages and settings.
- **Evidence:** `SplashScreen.tsx:39` "Runtime Recovery Required / The KRYTH Python bridge"; `SettingsModal.tsx:1069` "Restart Bridge Runtime".
- **Recommendation:** Standardize on one term ("bridge sidecar") across all UI copy.

### L2. Empty states lack illustration/illustration variety and action prominence
- **File:** `EmptyState` in `UI.tsx`; used in WelcomeView, FileExplorer, Search, Git, Intelligence
- **Finding:** Empty states use icon + title + description + optional action but no illustration or illustration-like visual weight; action prominence varies (Welcome has three equal buttons, others have none).
- **Impact:** Low-severity polish gap; empty states feel utilitarian.
- **Recommendation:** Apply a consistent empty-state pattern with primary action emphasis per `UI_UX_SPEC.md`.

### L3. No reduced-motion preference reflected in desktop UI
- **File:** `tokens.css`; `UI_UX_SPEC.md`
- **Finding:** `UI_UX_SPEC.md` references `ui.animations = false` and `KRYTH_REDUCED_MOTION=1` for the terminal, but the desktop `tokens.css` motion section and components show no `prefers-reduced-motion` handling.
- **Impact:** Users who need reduced motion get animations anyway.
- **Recommendation:** Add `prefers-reduced-motion: reduce` handling to tokens and disable non-essential motion (spinners can remain as status indicators).

### L4. No per-panel keyboard focus indicator customization beyond focus-visible ring
- **File:** `UI.tsx` components; `tokens.css`
- **Finding:** `focus-visible:ring-2 focus-visible:ring-[var(--brand-focus-ring)]` is used, but no visible focus container or focus-trapping is documented for modals/palette.
- **Impact:** Keyboard-only users may lose focus in overlays.
- **Evidence:** `CommandPalette.tsx`, `ApprovalDialog.tsx`, `SettingsModal.tsx` use focus-visible rings but no explicit focus management described.
- **Recommendation:** Add focus trapping to modals and command palette; ensure focus returns to trigger on close.

### L5. Settings "Projects" list capped at six with no scroll indication
- **File:** `apps/desktop/src/components/SettingsModal.tsx:201-204`
- **Finding:** `projects.slice(0, 6)` limits the project switcher to six items; the nav column is `overflow-y-auto`, but the cap means projects beyond six are unreachable from this list.
- **Impact:** Users with more than six workspaces cannot switch projects from Settings.
- **Evidence:** `SettingsModal.tsx:203` `return list.slice(0, 6)`.
- **Recommendation:** Remove the cap or add scroll/pagination; rely on the existing `overflow-y-auto` nav column.

---

## Severity summary

| Severity | Count | IDs |
|---|---|---|
| Critical | 3 | C1, C2, C3 |
| High | 4 | H1–H4 |
| Medium | 5 | M1–M5 |
| Low | 5 | L1–L5 |

**Top three to address before any visual redesign ships:** C1 (terminal scaffold), C2 (approval backend boundary), H1 (theme direction mismatch with brand + requested warm-neutral/graphite foundation).
