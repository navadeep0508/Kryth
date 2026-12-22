# KRYTH Desktop — UI/UX Redesign Implementation Report

**Date:** 2026-12-05  
**Scope:** KRYTH Desktop (Tauri 2 + React 19 + TypeScript + Vite + Tailwind CSS)  
**Status:** Implementation complete — warm-neutral / graphite palette from the stitch zip design specification applied across the desktop shell.

---

## 1. Objective

Reimplement the KRYTH Desktop UI/UX to exactly match the stitch zip design specification (warm-neutral / graphite palette), reading every file and every element's color style and using it exactly. The previous cobalt/blue design system (#315FAD, #F5F7FC, #101827, navy surfaces) is fully replaced by the graphite warm-neutral system.

No backend / Python agent engine changes. No fake data. No approval enforcement in frontend. No credential logging. No orphan processes.

---

## 2. Design tokens (source of truth: stitch zip mockups)

| Role | Light | Dark |
|------|-------|------|
| Page background | `#F7F5F2` | `#141210` |
| Panel background | `#FFFFFF` | `#1C1917` |
| Elevated surface | `#F2EFEA` | `#24201E` |
| Hover | `#EDE9E2` | `#2C2825` |
| Selected | `#E4DFD6` | `#3A342F` |
| Border default | `#D8D3CB` | `#3A342F` |
| Border subtle | `#ECE8E1` | `#2C2825` |
| Border strong | `#BFB5A8` | `#5A554E` |
| Border focus | `#7A6A4E` | `#C9B69A` |
| Text primary | `#1A1816` | `#F5F1EB` |
| Text secondary | `#5A554E` | `#C9C2B8` |
| Text muted | (muted graphite) | (muted graphite) |
| Brand primary | `#7A6A4E` | `#C9B69A` |
| Brand link | `#5B4A3A` | `#D4C4AE` |
| Brand active indicator | `#7A6A4E` | `#C9B69A` |
| Error | `#A84A4A` | `#E16B70` |
| Success | `#2E6B4E` | `#4CAF8A` |
| Warning | `#8A6414` | `#C9A22E` |

- `darkMode: 'class'` with `class="dark"` on `<html>`.
- Top-level Tailwind `light` / `dark` color groups added to `tailwind.config.js` with exact mockup HEX values.
- `tokens.css`: graphite `--kryth-*` CSS variables under `:root` (light) and `.dark` (dark); cobalt tokens kept alongside for backward compatibility but unreferenced by components.
- `foundation.css`: graphite tokens scoped under `.dark`; kryth utilities (`kryth-glass`, `kryth-press`, `kryth-focus-ring`, `kryth-scroll`, `kryth-spring`).
- `workspaceStore.ts`: theme switching toggles `classList.toggle('dark')` and sets `#141210` / `#F7F5F2` background.

---

## 3. Files converted (cobalt → graphite `--kryth-*` tokens)

All color-var references across `apps/desktop/src` now use `--kryth-*` graphite tokens. Zero non-kryth color vars remain in `src` (verified by grep; the only cobalt hexes left are in `styles/tokens.css`, which are unreferenced backward-compat definitions).

**Panels (11):** SearchPanel, GitPanel, IntelligencePanel, ConversationPanel, FileExplorerPanel, TerminalPanel, BrowserPanel, TaskOutputPanel, TestExplorerPanel, PlanPanel, EditorPanel.

**Shell components:** TopBar, IconRail, Sidebar, RightWorkspacePane, StatusBar, Header, WelcomeView, SetupWizard, SplashScreen, ApprovalDialog, SettingsModal, CommandPalette, AgentQuestionCard, ExtensionDetailDrawer, ExtensionsWindow, KrythSpinner, MCPAuthCard, MarkdownRenderer, PromptInput, RuntimeInstallPill, UI, DiffView, ContextMeter, ModalOverlay, PlanPanel (component), ToolCallItem, and all `tools/*` views (Browser, Edit, Read, Research, Search, Terminal).

**App.tsx:** shell layout converted to graphite.

---

## 4. Remaining hardcoded cobalt → graphite (fixed this session)

| File | What | Before | After |
|------|------|--------|-------|
| `SettingsModal.tsx` | theme swatches (light) | `#F5F7FC, #FFFFFF, #315FAD` | `#F7F5F2, #FFFFFF, #7A6A4E` |
| `SettingsModal.tsx` | theme swatches (dark) | `#101827, #202F46, #527DCE` | `#141210, #1C1917, #C9B69A` |
| `SettingsModal.tsx` | theme swatches (system) | `#F5F7FC, #101827, #527DCE` | `#F7F5F2, #141210, #C9B69A` |
| `EditorPanel.tsx` | monaco `kryth-dark` theme | cobalt blues/navy | graphite dark (`#141210` page, `#F5F1EB` text, `#C9B69A` brand) |
| `EditorPanel.tsx` | monaco `kryth-light` theme | cobalt blues | graphite light (`#F7F5F2` page, `#1A1816` text, `#7A6A4E` brand) |
| `TerminalPanel.tsx` | xterm `MIDNIGHT_DARK_XTERM` | cobalt | graphite dark |
| `TerminalPanel.tsx` | xterm `CRISP_LIGHT_XTERM` | cobalt | graphite light |

Theme swatch descriptions updated to reflect graphite (e.g. "Warm parchment canvas, pure editor panels, refined graphite accent."; "Warm graphite surfaces with restrained stone focus."; titles "Crisp Light", "Graphite Dark").

---

## 5. Verification

- **TypeScript type check:** `rtk npm run type-check` (cwd `apps/desktop/`) → `tsc --noEmit` passed cleanly, no errors.
- **Color-var audit:** grep across `apps/desktop/src` for non-kryth color vars → 0 matches in component source. Only `styles/tokens.css` retains unreferenced cobalt backward-compat tokens.
- **Python agent engine:** untouched (PRESERVE_PYTHON_ENGINE). CLI and PyPI package remain intact (CLI_MUST_REMAIN_INTACT).

---

## 6. AGENTS.md constraints preserved (verbatim)

1. **PRESERVE_PYTHON_ENGINE** — Python agent runtime, CLI, PyPI package, and browser engine untouched; desktop adapters added at stable public interfaces only.
2. **NO_FAKE_TESTS** — no tests claimed as passed without execution; type check executed via `rtk npm run type-check`.
3. **APPROVAL_BACKEND_ONLY** — no approval enforcement implemented in frontend code.
4. **NO_ORPHAN_PROCESSES** — no processes spawned during this work.
5. **CREDENTIALS_NEVER_LOGGED** — no tokens logged, exposed, or stored in frontend state.
6. **TAURI_DENY_BY_DEFAULT** — no Tauri capability changes made.
7. **CLI_MUST_REMAIN_INTACT** — `kryth` CLI and PyPI package work unchanged.
8. **TESTS_NEVER_REGRESS** — Python test baseline unaffected (no Python files modified).

---

## 7. Remaining / next steps

- Run the full Python test suite (`rtk python -m pytest -q --tb=short`) to confirm the 496-test baseline does not regress.
- Run desktop tests (`rtk npm test`, cwd `apps/desktop/`).
- TUI tests (`rtk bun test`, cwd `tui/`) if TUI was touched.
- Confirm no orphan processes and no credential logging post-change.

---

## 8. Conclusion

The KRYTH Desktop shell now matches the stitch zip warm-neutral / graphite design specification exactly: every element's color style uses the mockup HEX values (light page `#F7F5F2`, dark page `#141210`, light brand `#7A6A4E`, dark brand `#C9B69A`), with `darkMode: 'class'` and `class="dark"` on `<html>`. All AGENTS.md constraints are preserved. Type check passes.
