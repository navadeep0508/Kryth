# KRYTH Desktop — Google Stitch Design Workflow

**Purpose:** Step-by-step workflow for using the Stitch prompts (`STITCH_MASTER_PROMPT.md` + `STITCH_SCREEN_PROMPTS.md`) to generate KRYTH Desktop screen designs. No source code is written or changed in this workflow — it produces design output only.

**Source of truth:** `design-audit/` directory (this repo). All screens in `SCREEN_INVENTORY.md` are real; do not invent screens or features.

---

## Prerequisites

1. Google Stitch access.
2. `design-audit/PROJECT_ANALYSIS.md`, `SCREEN_INVENTORY.md`, `UX_AUDIT.md`, `DESIGN_SYSTEM.md`, `STITCH_MASTER_PROMPT.md`, `STITCH_SCREEN_PROMPTS.md` available for reference.
3. The KRYTH repo at `C:\Users\navadeep\Documents\projects\kryth` (branch `feature/desktop`).

---

## Workflow overview

| Step | Action | Output |
|---|---|---|
| 1 | Load master context into Stitch | Master context established |
| 2 | Generate shell & chrome | App shell, TopBar, StatusBar, IconRail designs |
| 3 | Generate onboarding & startup | SplashScreen, WelcomeView designs |
| 4 | Generate left panel | File Explorer, Search, Git, Intelligence designs |
| 5 | Generate center workspace | Editor/Monaco, Terminal, Browser designs |
| 6 | Generate right panel | ConversationPanel design |
| 7 | Generate modals & overlays | ApprovalDialog, SettingsModal, CommandPalette designs |
| 8 | Generate component library | UI primitive designs |
| 9 | Generate states & edge cases | All loading/empty/error/offline/success variants |
| 10 | Generate responsiveness | 1280×720→1920×1080, collapse/resize, both layout modes |
| 11 | Generate design system application | Token reference sheet + annotated screens |
| 12 | Review against UX audit | Verify severity findings addressed |
| 13 | Record visual verification | Per `docs/UI_UX_SPEC.md` review gate |

---

## Step 1 — Load master context

**Action:** Open Google Stitch. Paste the full contents of `STITCH_MASTER_PROMPT.md` as the first message. This establishes:
- Project identity and hard boundaries (PRESERVE_PYTHON_ENGINE, APPROVAL_BACKEND_ONLY, CREDENTIALS_NEVER_LOGGED, TAURI_DENY_BY_DEFAULT, CLI_MUST_REMAIN_INTACT, NO_FAKE_TESTS, NO_ORPHAN_PROCESSES)
- 4-column layout system (IconRail + Left Contextual Panel + Center Workspace + Bottom Panel + Right Agent Conversation Panel; viewport 1280×720→1920×1080)
- Warm-neutral/graphite design system (HEX tokens, typography, spacing, radius, shadows, z-index, motion)
- Required states (loading, empty, error, offline, success on every async screen)
- Prohibited content (no backend code, no invented screens, no gradients, no emoji navigation, no credentials in UI)

**Confirmation:** Stitch acknowledges the constraints and can recite the HEX token values and layout proportions.

---

## Steps 2–11 — Generate screens by category

For each category below, paste the corresponding prompt from `STITCH_SCREEN_PROMPTS.md` into Stitch as a follow-up message (keeping the master context active). Request both light and dark theme variants for every screen.

| Category | Prompt location | Screens |
|---|---|---|
| 1 — Shell & Chrome | `STITCH_SCREEN_PROMPTS.md` §1 | App shell, TopBar, StatusBar, IconRail |
| 2 — Onboarding & Startup | §2 | SplashScreen (incl. error/recovery), WelcomeView |
| 3 — Left Contextual Panel | §3 | File Explorer, Search, Git, Intelligence |
| 4 — Center Workspace | §4 | Editor/Monaco (incl. diff, fallback), Terminal, Browser |
| 5 — Right Agent Conversation Panel | §5 | ConversationPanel |
| 6 — Modals & Overlays | §6 | ApprovalDialog, SettingsModal, CommandPalette |
| 7 — Component Library | §7 | Button, IconButton, Card, Input/Select/Textarea, Badge, Kbd, PanelHeader, EmptyState, ErrorBanner, Spinner |
| 8 — States & Edge Cases | §8 | All loading/empty/error/offline/success variants per screen |
| 9 — Responsiveness & Windows | §9 | 1280×720→1920×1080, collapse/resize, Focused vs Engineering layout modes, keyboard shortcuts, DPI scaling |
| 10 — Design System Application | §10 | Token reference sheet + annotated light/dark screens |

**Per-category confirmation criteria:**
- Every screen named in the category is present.
- Every screen shows both light and dark theme variants.
- Every async screen shows loading, empty, error, offline, and success states.
- HEX values match `DESIGN_SYSTEM.md` exactly (no approximation).
- Dimensions match (PanelHeader 36px, editor tab bar 36px, breadcrumb 28px, panel widths 56/250/220/380px).
- No decorative gradients, no emoji navigation, no invented screens.
- All interactive elements show focus-visible ring (brand-focus #7A6A4E light / #C9B69A dark).
- Escape closes overlays; all buttons have `type="button"` semantics implied in design.

---

## Step 12 — Review against UX audit

**Action:** Compare generated designs against `UX_AUDIT.md` findings. Confirm the following are addressed in the designs:

| UX Audit ID | Finding | Design check |
|---|---|---|
| C1 | Terminal panel is a scaffold | Terminal design shows realistic xterm container with theme maps; do not imply working ConPTY until backend is complete |
| C2 | Approval enforcement backend-only | ApprovalDialog design renders only; no approval logic in UI |
| C3 | Connection status visibility | TopBar/StatusBar designs show connected/disconnected status pill |
| H1 | Theme direction mismatch | Designs use warm-neutral/graphite tokens (not cool cobalt #315FAD/#527DCE) |
| H2 | Monaco fallback dead end | MonacoFallback design includes Retry + raw content + error message |
| H3 | No compare-against-disk in normal mode | Editor design includes Compare Disk / Reload File affordance |
| H4 | No split-editor | Center Workspace design notes split-editor as future (not invented as present) |
| M1 | Welcome view capped at 4 | WelcomeView design shows all recent workspaces scrollable, or "View all" action |
| M2 | No model/apply confirmation | SettingsModal design shows saved-notice flash + TopBar reflects active provider/model |
| M3 | Search lacks regex/case/scope | Search design shows input row; note regex/case/scope as future (not invented) |
| M4 | Git limited to local commit | Git design shows stage/commit only; remote/branch not invented |
| M5 | Approval params raw JSON | ApprovalDialog design shows params preview; note syntax highlight/collapse as future |
| L1 | Sidecar/bridge terminology | Designs use consistent "bridge sidecar" terminology |
| L2 | Empty state variety | EmptyState designs show icon + title + description + action per screen |
| L3 | Reduced motion | Designs note `prefers-reduced-motion` handling |
| L4 | Focus management | Modal/palette designs show focus trapping and return-to-trigger |
| L5 | Settings projects capped at 6 | SettingsModal design shows scrollable projects list (not capped) |

**Confirmation:** Each finding above is either resolved in the design or explicitly noted as out-of-scope-for-frontend (backend-only) — nothing is marked "fixed" without a corresponding design change.

---

## Step 13 — Record visual verification

**Action:** Per `docs/UI_UX_SPEC.md` review gate, record verification for the generated designs:

- [ ] Inspected target Windows dimensions (1280×720 and 1920×1080)
- [ ] Checked typography against the type scale (10/11/12/13/14/16/18/20/24px)
- [ ] Checked overflow (no horizontal scroll, truncation with `truncate` class pattern)
- [ ] Checked scroll ownership (panels `overflow-y-auto`, modals `max-h-[68vh] overflow-y-auto`)
- [ ] Checked focus (focus-visible ring 2px brand-focus on all interactives)
- [ ] Checked hover/active/disabled states for every variant
- [ ] Checked accessible labels (`aria-label` on icons, `type="button"` on buttons)
- [ ] Checked contrast (text-primary on bg-panel meets WCAG AA for body text)
- [ ] Checked keyboard-only completion (Escape closes overlays; Arrow navigation in palette)

**Output:** A short verification note (e.g., "Verified light + dark variants for all 18 screens; all required states present; contrast AA on body text; focus rings on all interactives") stored alongside the Stitch output. Source-only review is not a visual pass — actual Stitch-generated output must be inspected.

---

## Rules throughout

- Do not generate backend code (Python, Rust, Tauri commands).
- Do not implement approval enforcement in frontend.
- Do not log, expose, or store service tokens in UI.
- Do not invent screens beyond `SCREEN_INVENTORY.md`.
- Do not confuse backend with frontend.
- Record exact test commands and outcomes; "Implemented", "Tested", and "Verified" are distinct states. In this workflow, only "Verified" (design inspected against the audit) is claimed for Stitch output.
