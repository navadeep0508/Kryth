# KRYTH Desktop — Improvement Backlog

Generated from a deep audit of `apps/desktop`, `src-tauri`, and the Python bridge.
Priorities: P0 (correctness/safety), P1 (robustness/UX), P2 (performance), P3 (features).

## P0 — Correctness & Safety

- [x] Replace `.unwrap()` on `Mutex` locks in Rust `terminal` module with `unwrap_or_else(|e| e.into_inner())` (only production-code unwraps); remaining unwraps are confined to `#[cfg(test)]` modules.
- [x] Audit `resolve_workspace_path` for symlink-escape edge cases (absolute candidate + canonicalize) and add regression tests (absolute-outside, inside-root, unix symlink escape).
- [x] Ensure every Tauri command input is validated at the boundary (path, URL, tab id, terminal id, runtime id, installation id, commit message, search query, test filter) before reaching managers; unit tests added (terminal, runtimes, git, workspace, hub).
- [x] Verify sidecar auth token is never logged or persisted in frontend state (`CREDENTIALS_NEVER_LOGGED`) — no token in stores/console; MCP tokens cleared after save.
- [x] Confirm `browser_set_input_lock` cannot be invoked to inject JS into arbitrary frames (validates tab id + http(s) scheme).

## P1 — Robustness & UX

- [ ] Split `App.tsx` (~1200 lines) into feature modules (layout, shortcuts, bridge boot, navigation) to reduce merge conflicts and render cost.
- [x] Add focused domain router modules (`TurnOrchestrator`, `ApprovalCoordinator`, `MCPRouter`, `SkillRouter`, `SessionRouter`, `BrowserRouter`) under `kryth/bridge/` and instantiate them on `KrythService` (public interface/protocol unchanged).
- [x] Add Pydantic `CommandRequestModel`/`BridgeEventModel` in `kryth/bridge/protocol.py` plus `scripts/generate_protocol_types.py`, emitting `apps/desktop/src/bridge/types.ts` and `docs/protocol-schema.json`; `bridge/client.ts` uses the generated envelope types.
- [x] Add React error boundaries around each major panel via reusable `PanelErrorBoundary` (left panels, center browser/editor, bottom panels).
- [ ] Replace `window.addEventListener('resize', ...)` polling in panels with a shared `ResizeObserver` utility to avoid duplicate observers.
- [ ] Throttle/debounce bounds-sync and resize handlers (currently 60 ms / 400 ms timers) and cancel on unmount reliably.
- [ ] Make WebView2 bounds sync deterministic on tab switch/create/editor switch (avoid races between `browser_switch_tab` and `browser_set_bounds`).
- [ ] Remove leftover `as any` / implicit `any` in TS (none found, but keep lint gate `noImplicitAny`).
- [x] Add `aria-label`/role coverage audit for icon-only buttons (Terminal, Browser, TopBar, App.tsx shell controls).
- [x] Persist user layout (left width, agent width, bottom height) to `localStorage` with validation/clamping.
- [x] Add loading/empty/error states for every panel (Git, Search, Tests) instead of silent failures (already present; verified).

## P2 — Performance

- [x] Code-split large chunks: added Vite `manualChunks` splitting vendor-react, vendor-tauri, vendor-monaco, vendor-xterm, vendor-state, vendor-markdown; index chunk reduced to ~485 KB; only monaco remains >500 KB (expected).
- [x] Parallelize read-only tool calls: contiguous runs of non-mutating tools (READ, non-mutating MEMORY/inspect, browser read-only, non-mutating MCP) now execute via `asyncio.gather` in `agent/agent.py` `_agentic_loop`; mutating calls (WRITE, BASH, MCP, GIT, subagents, out-of-workspace reads) remain sequential with approvals intact. Python 605 passed.
- [x] Batch `text_delta` events before Zustand updates on a rAF flush in `useBridge.ts` (streamBufferRef + requestAnimationFrame), flushing before finalizeStream/text_complete/agent_end/agent_error and on `tool_call_start`; reduces state updates on long streamed responses. The same rAF buffering is now applied to `reasoning_delta` (reasoningBufferRef + reasoningRafRef). Memoized Markdown block rendering completed below.
- [x] Memoize completed Markdown blocks in `MarkdownRenderer` (split into paragraph/fence-aware blocks, each wrapped in `React.memo`) so already-streamed paragraphs do not re-parse on new deltas.
- [ ] Virtualize long lists (conversation messages, file tree, git entries, tool calls) with `react-window`/`@tanstack/virtual`.
- [ ] Avoid re-running expensive `useMemo` (webToolCalls filters all messages) on every keystroke; move to store selectors.
- [ ] Reduce WebView2 bounds polling interval cost; switch to event-driven sync where possible.
- [ ] Add React Profiler / Web Vitals capture in dev builds to quantify render regressions.
- [ ] Cache bridge discovery and reuse across restarts to speed cold start.

## P3 — Features & Advanced Improvements

- [ ] Multi-tab editor groups and split views (currently single active editor).
- [ ] Session export/import (markdown/JSON) and checkpoint restore UI.
- [ ] Offline mode with cached models and queued prompts.
- [ ] Plugin/extension marketplace integration hardening (permission scopes, sandbox).
- [ ] Command palette: fuzzy search over files, symbols, commands, sessions.
- [ ] Git: interactive rebase, stash, blame, and conflict resolution UI.
- [ ] Browser: devtools toggle, network/console capture, screenshot annotation.
- [ ] Terminal: multiple shells (bash/pwsh/cmd), search, and link detection.
- [ ] Accessibility: full keyboard navigation, screen-reader announcements, reduced-motion parity.
- [ ] Telemetry/crash reporting (opt-in) with privacy review.
- [ ] Auto-update channel (stable/beta) with rollback.
- [ ] Multi-window support (detach panels).
- [ ] Theming: user-defined themes and high-contrast mode.
- [ ] i18n for all user-facing strings.

## P3 — Frontier-agent features (from architectural audit)

- [x] LSP diagnostics feedback: after each WRITE/edit/apply_patch, append new diagnostics (errors/warnings) from local language servers (pyright, typescript-language-server, rust-analyzer) to the ToolResult; no-op when servers are absent. Implemented in `tools/lsp/manager.py` and `tools/registry.py`.
- [x] Tree-sitter repo map: compact token-budgeted workspace symbol map (regex fallback; tree-sitter optional) cached per workspace and injected into context. Implemented in `context/repo_map.py` and `context/manager.py`.
- [x] Shadow-git filesystem checkpoints: tie each checkpoint_id to a shadow Git snapshot in KRYTH's data dir; rewind restores conversation and tracked file state. Implemented in `utils/shadow_git.py`, wired into `agent/session.py` and `kryth/bridge/service.py`. (Preview UI remains open.)
- [ ] Hunk-level diff review: upgrade EditorPanel to render inline Accept/Reject per hunk, and feed user's manual adjustments back into ContextManager.
- [x] git worktree parallel agents: Python `WorktreeManager` plus Rust-side manager with typed Tauri commands and app-exit cleanup.
- [x] Hunk-level edited-content sync: `ApprovalDialog` sends `modified_content`; backend applies exact content and notes adjustment in `ToolResult.output`.
- [x] Automated cross-session memory: extraction at agent end and retrieval at session start via SQLite FTS5.
- [x] Rust sidecar auto-respawn with exponential backoff/cap and reconnect UX.
- [x] Multi-model tiered routing: optional `fast_model`/`reasoning_model` in `ModelConfig` with `fast_model_name`/`reasoning_model_name` properties; `LLMClient.chat_completion` accepts `model` override; `ChatCompactor` uses fast tier. Implemented in `config/config.py`, `client/llm_client.py`, `context/compaction.py`.
- [x] Persistent cross-session memory: per-workspace SQLite FTS5 store in `tools/memory/store.py` (with `persistent.py` alias), wired into `Session` and injected into memory context. Extraction at agent_end remains a future enhancement.
- [x] WebSocket auth hardening: replace `?token=` in browser/non-native mode with short-lived single-use ticket (POST /auth/ticket with header -> ws ticket); master token never in URL/history/logs. Implemented in `kryth/bridge/server.py` and `apps/desktop/src/bridge/client.ts`.
- [x] Rust sidecar watchdog/auto-recovery: periodic `/health` heartbeat in `SidecarManager`; auto-respawn attempt on unhealthy sidecar, emits `bridge-unhealthy`/recovery event for frontend reconnect; `answer_dangling_tool_calls()` remains available on restored sessions. (Full reconnect is frontend-driven via `bridge_connect`.)
- [ ] Generated protocol types: Pydantic CommandRequest/BridgeEvent -> JSON Schema -> json-schema-to-typescript to auto-generate apps/desktop/src/bridge/types.ts, eliminating manual drift.

## Testing & CI

- [ ] Add Rust integration tests for browser tab visibility/bounds (currently only unit tests for URL validation).
- [ ] Add Playwright/WebDriver e2e smoke for desktop (launch, open folder, run agent, browser glow).
- [x] Remove `benchmark/obscura_repo` from default `pytest` collection via testpaths/norecursedirs (605 passed).
- [ ] Add frontend component tests for tab switching, bounds clamping, and glow hold timer.
- [ ] Add CI matrix: Windows (primary), plus lint/typecheck/test gates on PR.
- [ ] Track bundle size in CI with a budget.

## Documentation

- [x] Keep `docs/DEVELOPMENT_STATUS.md` updated with current test counts after each milestone.
- [x] Add ADRs for WebView2 overlay strategy and glow injection approach (0004, 0005).
- [ ] Document sidecar build/rebuild steps and troubleshooting.
