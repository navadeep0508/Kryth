# KRYTH Desktop — Google Stitch Master Prompt

**Purpose:** Copy this entire prompt (or the category prompts in `STITCH_SCREEN_PROMPTS.md`) directly into Google Stitch to generate KRYTH Desktop screens. Do not paraphrase the constraints — paste them verbatim.

**Source of truth:** `apps/desktop/` (Tauri 2 + React + TypeScript desktop shell around the KRYTH Python agent engine sidecar). `docs/UI_UX_SPEC.md`, `docs/brand.md`, `docs/DEVELOPMENT_STATUS.md`. All screens listed in `SCREEN_INVENTORY.md` are real; do not invent screens or features.

---

## 1. Project identity (paste into Stitch context)

Build KRYTH Desktop: a production AI coding IDE using Tauri 2 + React + TypeScript as the desktop shell, powered by the existing KRYTH Python agent engine as a sidecar via a bridge protocol (WebSocket in dev; Tauri native Channel/IPC in production).

**Hard boundaries (never violate):**
- [PRESERVE_PYTHON_ENGINE] — never rewrite or duplicate the Python agent; add desktop adapters at stable public interfaces.
- [APPROVAL_BACKEND_ONLY] — never implement approval enforcement in frontend code; React only renders data and requests typed operations. Approval authority is Python `safety/approval.py`.
- [CREDENTIALS_NEVER_LOGGED] — never log, expose, or store service tokens in frontend state.
- [TAURI_DENY_BY_DEFAULT] — all Tauri capabilities must be explicitly allowlisted.
- [CLI_MUST_REMAIN_INTACT] — the `kryth` CLI and PyPI package must work throughout development.
- [NO_FAKE_TESTS] — do not claim implementation states not backed by code.
- [NO_ORPHAN_PROCESSES] — always clean up spawned processes.

**Do not:** invent screens, invent features, confuse backend with frontend, or implement source changes. This prompt generates UI designs only.

---

## 2. Layout system (4-column desktop shell)

Viewport: Windows, 1280×720 → 1920×1080.

Columns (left → right):
1. **IconRail** — narrow leftmost rail (~56px), app brand mark + navigation icons.
2. **Left Contextual Panel** — ~250px, collapsible/resizable, remembers state. Holds: File Explorer, Search, Source Control (Git), Intelligence (Context/Checkpoints/Doctor).
3. **Center Workspace** — flexes, fills remaining space. Holds Editor (Monaco), Browser tabs, Diff review.
4. **Bottom Panel** — ~220px, collapsible/resizable. Holds Terminal (xterm).
5. **Right Agent Conversation Panel** — ~380px, collapsible/resizable. Holds agent chat (ConversationPanel).

**Always-present chrome:** TopBar (brand, app menu, workspace pill + git branch, status pill, token meter, model, extensions, agent panel toggle, theme, native window chrome) and StatusBar (connection, token/context meter, model, agent state).

---

## 3. Design system (warm-neutral / graphite)

**Themes:** Light = Crisp Warm; Dark = Midnight Graphite; System Default follows OS.

**Key HEX tokens:**
- `bg-page`: light `#F7F5F2`, dark `#141210`
- `bg-panel`: light `#FFFFFF`, dark `#1C1917`
- `bg-elevated`: light `#F2EFEA`, dark `#24201E`
- `bg-hover`: light `#EDE9E2`, dark `#2C2825`
- `bg-selected`: light `#E4DFD6`, dark `#3A342F`
- `bg-inset`: light `#F7F5F2`, dark `#24201E`
- `border-default`: light `#D8D3CB`, dark `#3A342F`
- `border-subtle`: light `#ECE8E1`, dark `#2C2825`
- `border-strong`: light `#BFB5A8`, dark `#5A554E`
- `border-focus`: light `#7A6A4E`, dark `#C9B69A`
- `text-primary`: light `#1A1816`, dark `#F5F1EB`
- `text-secondary`: light `#5A554E`, dark `#C9C2B8`
- `text-muted`: `#8E887F` (both)
- `brand-primary`: light `#7A6A4E`, dark `#C9B69A`
- `brand-link`: light `#5B4A3A`, dark `#D4C4AE`
- `brand-active-indicator`: light `#7A6A4E`, dark `#C9B69A`
- `status-error`: light `#A84A4A`, dark `#E16B70`; `status-success`: light `#2E6B4E`, dark `#4CAF8A`; `status-warning`: light `#8A6414`, dark `#C9A22E`
- `dialog-backdrop`: light `rgba(26,24,22,0.45)`, dark `rgba(16,14,12,0.6)`

**Typography:** Inter/Geist (UI) + JetBrains Mono/Geist Mono/Cascadia Code/Consolas (code). Scale: 10/11/12/13/14/16/18/20/24px. Section labels: 10px, uppercase, tracking-wider, weight 600. Mono for paths, commands, params JSON, terminal, diff.

**Spacing:** 4px base grid (2/4/6/8/10/12/14/16/20/24/32px). Panel header height 36px. Editor tab bar 36px. Breadcrumb 28px.

**Radius:** 4px (xs), 6px (sm), 8px (md), 12px (lg), 16px (xl). Borders: solid 1px only, no gradients, no emoji navigation, no decorative cards.

**Focus:** `focus-visible:ring-2 focus-visible:ring-[var(--brand-focus-ring)]` on all interactives; Escape closes overlays.

---

## 4. Required states on every async screen

Every screen that loads data or performs actions must show: **loading, empty, error, offline, success.** No screen may omit these states.

---

## 5. What Stitch must NOT generate

- Backend code, Python, Rust, Tauri commands, approval enforcement logic.
- Screens not in `SCREEN_INVENTORY.md`.
- Decorative gradients, emoji navigation, excessive cards.
- Credential handling or token display in UI.

---

## 6. Output expectation

Stitch should produce screen designs (HTML/React mockups) for each screen in `SCREEN_INVENTORY.md`, using the token values above, covering all required states, with concrete dimensions and no vague instructions. Organize output by the 10 prompt categories in `STITCH_SCREEN_PROMPTS.md`.
