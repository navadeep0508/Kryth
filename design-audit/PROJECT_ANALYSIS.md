# KRYTH Desktop — Project Analysis

**Source of truth:** `apps/desktop/` (Tauri 2 + React + TypeScript desktop shell) and `docs/DEVELOPMENT_STATUS.md`.
**Branch:** `feature/desktop` · Last status update: 2026-12-04.
**Desktop viewport target:** 1280×720 to 1920×1080 (Windows).

---

## 1. What KRYTH Desktop is

KRYTH Desktop is a production AI coding IDE built as a Tauri 2 desktop shell around the existing KRYTH Python agent engine, which runs as a sidecar process connected via a bridge protocol (WebSocket in dev; Tauri native Channel/IPC in production). React renders data and requests typed operations; it does not execute arbitrary shell commands or enforce approvals. Rust owns native boundaries and sidecar process supervision. Python remains the intelligence and tool-approval authority.

Key boundaries (from AGENTS.md):
- **[PRESERVE_PYTHON_ENGINE]** — never rewrite or duplicate the Python agent; add desktop adapters at stable public interfaces.
- **[NO_FAKE_TESTS]** — never claim PASSED without executing the test.
- **[APPROVAL_BACKEND_ONLY]** — never implement approval enforcement in frontend code.
- **[NO_ORPHAN_PROCESSES]** — always clean up spawned processes.
- **[CREDENTIALS_NEVER_LOGGED]** — never log, expose, or store service tokens in frontend state.
- **[TAURI_DENY_BY_DEFAULT]** — all Tauri capabilities must be explicitly allowlisted.
- **[CLI_MUST_REMAIN_INTACT]** — the `kryth` CLI and PyPI package must work throughout development.
- **[TESTS_NEVER_REGRESS]** — the recorded Python baseline must not regress (577 passed, 1 skipped as of 2026-12-04).

---

## 2. Technology stack (desktop)

| Layer | Technology | Evidence |
|---|---|---|
| Shell | Tauri 2 | `apps/desktop/src-tauri/` |
| UI framework | React + TypeScript | `apps/desktop/src/` |
| State management | Zustand (`bridgeStore`, `workspaceStore`) | `apps/desktop/src/store/` |
| Styling | CSS custom properties (`tokens.css`) | `apps/desktop/src/styles/tokens.css` |
| Editor | Monaco (`@monaco-editor/react`) | `apps/desktop/src/panels/EditorPanel.tsx` |
| Terminal | xterm.js (`@xterm/xterm`) | `apps/desktop/src/panels/TerminalPanel.tsx` |
| Bridge transport | WebSocket (dev) / Tauri Channel (prod) | `apps/desktop/src/bridge/client.ts`, `apps/desktop/src-tauri/src/bridge/mod.rs` |
| Python sidecar | `kryth-bridge` (PyInstaller) | `apps/desktop/src-tauri/binaries/kryth-bridge-*.exe` |
| Build/test | Vite + Vitest | `apps/desktop/package.json` |

Implemented verification (2026-12-04):
- `tsc -b` — zero errors
- `npm test` — 7 files, 36 tests passed
- `cargo check --offline` — 323 crates, 0 errors
- Full Python regression — 577 passed, 1 skipped

Known frontend install gaps (from DEVELOPMENT_STATUS.md): `node_modules` tree is stale/partial; `npm install` has hit TLS/Arborist errors; clean install unattempted. Vitest execution blocked because installed Vitest/esbuild do not match the lockfile. Real Tauri launch (`tauri dev`) and live sidecar integration remain unverified.

---

## 3. Layout model

The app uses a **4-column resizable desktop layout** (per AGENTS.md summary of App.tsx):
1. **IconRail** — leftmost narrow rail (app brand + navigation icons)
2. **Left Contextual Panel** — explorer, search, git, etc. (~250 px target)
3. **Center Workspace** — editor / browser (flexes; ~full height)
4. **Bottom Panel** — terminal (~220 px target)
5. **Right Agent Conversation Panel** — agent chat (~380 px target)

Target proportions from `docs/UI_UX_SPEC.md`:
- Activity rail ≈ 56 px
- Explorer ≈ 250 px
- Agent ≈ 380 px
- Bottom panel ≈ 220 px
- Editor flexes

Panels collapse/resize and remember user state. `interfaceLayout` supports `focused` (knowledge mode, minimal chrome) and `engineering` (full IDE workspace).

---

## 4. Agent model (backend-facing, rendered by frontend)

Agent modes: `on_request` (ASK), `plan` (PLAN), `auto_edit` (EDIT), `auto` (AUTO).
Approval policies: `on_request`, `on_fail`, `auto`, `auto_edit`, `never`, `yolo`.
Agent states: `idle`, `thinking`, `responding`, `running`, `awaiting_approval`.
Activity phases include: `streaming`, `tool_running`, `waiting_approval`, `completed`, `failed`, `interrupted`.

Slash commands: `/exit`, `/help`, `/diff`, `/clear`, `/sessions`, `/resume`, `/checkpoint`, `/checkpoints`, `/rewind`, `/compact`, `/model`, `/providers`, `/cwd`, `/mode`, `/approval`, `/thinking`, `/config`, `/stats`, `/tools`, `/mcp`, `/doctor`.

---

## 5. Screens catalogued

(Full detail in `SCREEN_INVENTORY.md`.)

| Screen | Component | Status |
|---|---|---|
| Splash / runtime recovery | `SplashScreen.tsx` | Built |
| Welcome | `WelcomeView.tsx` | Built |
| Settings modal | `SettingsModal.tsx` | Built (general, models, shortcuts, appearance, project overrides) |
| Approval dialog | `ApprovalDialog.tsx` | Built |
| Command palette | `CommandPalette.tsx` | Built |
| File explorer | `FileExplorerPanel.tsx` | Built |
| Editor (Monaco) + diff | `EditorPanel.tsx` | Built |
| Terminal (xterm) | `TerminalPanel.tsx` | Scaffold (ConPTY not yet implemented — M10 in progress) |
| Search | `SearchPanel.tsx` | Built |
| Git / source control | `GitPanel.tsx` | Built |
| Intelligence (context/checkpoints/doctor) | `IntelligencePanel.tsx` | Built |
| Agent conversation | `ConversationPanel.tsx` | Built (referenced in App.tsx) |
| Browser panel | `BrowserPanel.tsx` | Referenced (not yet read in this session) |
| Test explorer | `TestExplorerPanel.tsx` | Referenced |
| Plan panel | `PlanPanel.tsx` | Referenced |
| Extensions window | `ExtensionsWindow.tsx` | Referenced |
| Extension detail drawer | `ExtensionDetailDrawer.tsx` | Referenced |
| Setup wizard | `SetupWizard.tsx` | Referenced |
| Right workspace pane | `RightWorkspacePane.tsx` | Referenced |
| Icon rail / icons / logo / spinner | `IconRail`, `Icons`, `KrythLogo`, `KrythSpinner` | Built |
| Status bar | `StatusBar.tsx` | Built |
| Top bar | `TopBar.tsx` | Built |
| Sidebar | `Sidebar.tsx` | Built |
| Prompt input / composer | `PromptInput.tsx` | Built |
| Markdown renderer | `MarkdownRenderer.tsx` | Referenced |
| MCP auth card | `MCPAuthCard.tsx` | Referenced |

---

## 6. Key state stores

- `bridgeStore` — connection, messages, tool calls, approval, usage, context budget, tools, checkpoints, stats, doctor, MCP, skills, notifications, queued prompts (`apps/desktop/src/store/bridgeStore.ts`)
- `workspaceStore` — cwd, recent workspaces, open tabs, active tab, active diff, AI changes, approval mode, theme, interface layout, editor/terminal settings, tool permissions, network rules, project overrides (`apps/desktop/src/store/workspaceStore.ts`)

---

## 7. Bridge protocol surface (frontend-relevant)

Defined in `apps/desktop/src/types/bridge.ts` (Zod schemas + TS interfaces):
- Bridge events, sessions, approvals, tool calls, MCP, skills, catalog
- `ExecutionModeValue`, `ApprovalPolicyValue`, `AgentStateValue`, `ActivityPhaseValue`
- `SessionSnapshot`, `ApprovalRequestPayload`, `ToolCallRecord`, `BridgeEvent`, `CommandRequest`

---

## 8. Design direction context (for the redesign)

Current `tokens.css` uses a cool slate/cobalt palette:
- Light: bg `#F5F7FC`, brand `#315FAD`
- Dark: bg `#101827`, brand `#527DCE`
- Typography: Inter / Geist + JetBrains Mono; 4px spacing grid

`docs/brand.md` defines a separate terminal/wordmark palette:
- Obsidian `#101114`, Graphite `#1D2025`, Surface `#252930`, Muted `#858B91`, Primary `#ECEDEF`, Secondary `#A1A5AD`, KRYTH lime `#DFFF00` / Acid Gold `#E8FF3A`

`docs/UI_UX_SPEC.md` requires: monochrome black/white/neutral palette, restrained borders, consistent spacing/typography, clear keyboard focus, no decorative gradients/excessive cards/emoji navigation; every async surface needs loading/empty/error/offline/success states.

The redesign (in `DESIGN_SYSTEM.md`) reorients toward a **warm-neutral / graphite foundation** with dark + light themes, while respecting the existing graphite/obsidian brand anchor and the `UI_UX_SPEC.md` constraints.

---

## 9. What this audit does NOT cover

- Python agent engine internals (preserved; not rewritten)
- Backend approval enforcement (backend-only per AGENTS.md)
- Source code changes (this is a design audit, not implementation)
- Screens or features not present in the repository (no fictional screens invented)
- Windows packaging/installer (M16 — not started; makensis step hit `Access is denied`)
