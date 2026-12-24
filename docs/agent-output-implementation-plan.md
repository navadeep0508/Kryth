# Agent Output Transformation — Implementation Plan

## Status Legend
- `Not started` | `In progress` | `Completed` | `Blocked` | `Verified`

| ID | Work Item | Status | Notes |
|---|---|---|---|
| P1 | Runtime & live `kryth-bridge` discovery | Verified | Connected to `kryth-bridge` on WS port `51710` and Tauri sidecar; inspected `session_ready`, `tool_call_start`, `tool_call_complete`, `plan_updated`, `agent_end` |
| P2 | Fix `krythClient` non-Tauri WS discovery & `restartNativeBridge` | Verified | Added `?port=&token=` URL param support and real reconnect in `krythClient.ts` |
| P3 | Real-world agent UX audit & research docs | Completed | `docs/real-world-agent-ux-audit.md`, `docs/agent-output-design-research.md`, `docs/agent-output-architecture.md` |
| P4 | Backend event normalization in `krythStore.ts` | Verified | Fixed `durationMs` (`metadata.duration_ms`), `tool_call_start` dedup, `text_complete` `agentRunning` flicker, `text_delta` turn separator, and `agent_end` `lastRunSummary` |
| P5 | Create `apps/desktop/src/services/agentActivity.ts` | Verified | Tool classification, semantic labels, grouping, and clean argument formatting (`4/4` vitest tests passing) |
| P6 | Redesign `ActivityRow` & `ToolGroupRow` in `KrythExecutionView.tsx` | Verified | Compact 1-line rows, semantic icons, Layer 2 expandable output preview + full toggle, fixed `Read read` / `list_directories` |
| P7 | Implement unified `KrythPlanChecklist` component | Completed | Compact inline plan/TODO progress (`X/Y completed`) with real status glyphs |
| P8 | Implement `KrythFileChangesSummary` & inline diff preview | Verified | Grouped `Changed N files`, `+A/-D` counts, expandable diff preview, `Open diff` in right panel (`source` default) |
| P9 | Implement concise `KrythRunSummaryFooter` & smart auto-scroll | Verified | `agent_end` summary + usage, smart scroll, fixed duplicate `✓ Completed` pill and false `Failed` status |
| P10 | Live real-world scenario verification & screenshots | Verified | Verified via `cua-driver` inside `kryth-desktop.exe` across 5 resolutions (`1024×768` to `1920×1080`) |
| P11 | Regression suite (`type-check`, `test`, `build`) & final reports | Verified | `docs/cua-driver-e2e-test-report.md`, `docs/cua-driver-visual-ux-audit.md`, `docs/kryth-desktop-production-readiness.md` |
