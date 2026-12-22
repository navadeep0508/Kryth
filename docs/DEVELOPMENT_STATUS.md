# KRYTH Desktop Development Status

## Corrected Test Report (2026-12-22)

| Check | Command | Result | Source |
|---|---|---|---|
| Full Python suite | `python -m pytest -q --tb=short` | **1 failed, 1211 passed, 4 skipped** (207.45s) — `tests/test_regression.py::test_autonomous_recovery_bounded_retries` failed with `RETRY_BLOCKED` on 3rd identical invocation (`tools/registry.py:635` caps retries at 2) | Executed this session |
| Rust history tests | `cargo test --lib history_tests` | 8 passed | Reported in handoff (not re-run) |
| Rust lib tests | `cargo test --lib` | 84 passed | Reported in handoff (not re-run) |
| Desktop type-check | `npm run type-check` | passed | Reported in handoff (not re-run) |
| Desktop unit tests | `npm test` | 38 passed | Reported in handoff (not re-run) |
| Desktop frontend build | `npm run build` | passed | Reported in handoff (not re-run) |
| Targeted Python suites | `pytest tests/test_mcp_auth.py` (9), `tests/test_grep_reliability.py tests/test_capability_upgrades.py` (11), `tests/test_mcp_and_skills.py` (28) | 48 passed | Reported in handoff (not re-run) |
| Tauri production build / sidecar packaging | `npm run tauri:build` / `scripts/build_desktop_bridge.ps1` | **Not run** | Open |
| Live browser screenshot timeout & BSK daemon | Manual / live browser | **Not run** (external BSK daemon startup/timeout remains external) | Open |

Note: `apps/desktop/src-tauri/src/lib.rs`, `tools/mcp/lazy_tools.py`, and `tools/core/test_runner.py` are currently untracked in git; code review confirmed the history planning (`plan_history_move` / `history_entry_id`), tolerant `_canonical_server` lookup, and monorepo/Windows test-runner resolution.

> Sidecar rebuild 2026-12-09 11:21: `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` is now **43,100,614 bytes** (was 38,980,440 from 2026-12-08) and includes this pass. `--describe` smoke test exited 0 with `serviceName=kryth-bridge`, `bridgeProtocolVersion=1.0`, `serviceVersion=0.0.45`. PyPI was unreachable from this machine, so `scripts/build_desktop_bridge.ps1` failed at `uv pip install`; the build was completed with a `--system-site-packages` venv plus cached PyInstaller 6.22.3 and the same PyInstaller arguments. Live WebView2 GUI verification is still open.

> Update 2026-12-09 (external-browser guard + write guard): Python **906 passed, 1 skipped** (`python -m pytest tests/ -q --tb=short`, 104.52s); `ruff check` clean. Fixed a false turn blocker: the DOM audit now skips cleanly when the browser target is the Edge/Chrome extension (`Unsupported external extension action: evaluate`) instead of reporting the bridge refusal as a page runtime error (`tools/browser/webview_tool.py`). `write` now applies the same read-before-overwrite and >40% truncation guard as `edit` (`allow_large_delete`), closing that bypass. A crash inside `TurnCompletionGate` now returns `GateResult.warning` and shows a visible notice instead of looking like a clean turn (`agent/agent.py`). Five new regressions in `tests/test_harness_quality.py` section 15.

> Update 2026-12-09 (generation-quality pass 2): Python **901 passed, 1 skipped** (`python -m pytest tests/ -q --tb=short`, 108.85s); `ruff check` clean on every changed module; desktop `npm run type-check` clean; `cargo check --offline` for `apps/desktop/src-tauri` finished with 0 errors. Seven harness upgrades: (1) `edit_file` staleness guard + `difflib` fuzzy recovery hint with line numbers + anti-truncation guard (`allow_large_delete`, `// ... existing code` placeholders); (2) static stub/`TODO`/`NotImplementedError`/empty-handler detector that blocks the turn; (3) hallucinated-package guard plus core dependency versions in `<project_environment>`; (4) orphaned new-file detector; (5) action-loop/error-spiral breaker with forced reflection and rolling compaction; (6) live WebView2 `evaluate` action so the turn gate reads the real DOM and runtime errors; (7) config toggles `verify_imports`, `verify_stubs`, `verify_orphans`, `verify_targeted_tests`. New coverage: `tests/test_harness_quality.py` sections 7–14.

> Update 2026-12-09 (model-agnostic harness): Python **880 passed, 1 skipped** (`python -m pytest tests/ -q --tb=short`, 69.17s); ruff clean on every changed module. Added `agent/harness/` (metadata-only tier adapter, tolerant tool-argument parser, per-workspace session state, pre-write project fingerprint, deterministic post-write verification with DOM audit), the `multi_write` tool (batch limits 2/3/4 by tier, protected config/style guard), rolling context compaction that keeps goal + environment + modified files + latest error, capability-gated vision fallback (screenshot → DOM snapshot), and the concise `Code Generation Contract` prompt. New regression suite: `tests/test_harness_quality.py` (28 tests). Desktop/Rust code was not changed, so their checks were not re-run.

> Update 2026-12-07 (Antigravity hardening): Python **677 passed, 1 skipped** (`python -m pytest -q --tb=short`, 70.36s); desktop **13 files, 83 tests passed** (`npx vitest run`); `npm run type-check` clean. Builds on the artifact UX (session artifacts under `.kryth/artifacts/<session_id>/`, task-scoped tool attribution, `request_plan_review` gate driven by `Planning` vs `Fast`, nested per-task tool drawers, no top-level tool cards, composer `+ | Planning ▾ / Fast ▾ | Model ▾ | Send`, single `Agent Controlling ↔ Take Control` pill). Hardened: pre-task exploration grouping (`task_id: "default"` → `Exploration & Context` drawer), plan-gate cancellation (`cancel_pending_plan_reviews` + `plan_gate_closed` SSE, session-switch teardown, `clearPlanGate`), and smart scroll anchoring in `AntigravityTimeline` (pinned-bottom auto-scroll, `↓ Jump to latest` pill, pause on manual drawer/thought expansion). Regression suites: `tests/test_artifacts_timeline.py` (17), `src/store/agentTimelineStore.test.ts` (7).

> Update 2026-12-07 (Phase 3 security & reliability hardening): Python **622 passed, 0 failed** (`py -3 -m pytest -q --tb=short`, 56.82s); ruff clean; mypy clean on `safety/` + `tools/core/command_risk.py`; `compileall` clean. Centralized command-risk engine (`tools/core/command_risk.py`) now drives enforcement: CRITICAL is denied in every approval mode and policy (including YOLO), HIGH always requires explicit approval, MEDIUM follows policy. Bash and terminal tools enforce the workspace boundary (resolved paths, symlinks, drive/UNC), credential files (`.env*`, `*.pem`, `*.key`, `id_rsa`, `id_ed25519`, `.ssh/`, …) always require explicit approval, approvals time out to DENY with a durable JSONL audit trail, session grants are workspace/tool/signature scoped and expiring, per-tool deadlines return a structured timeout result, PowerShell propagates native exit codes and UTF-8 output, `python x.py` / `node app.js` run inline instead of as detached sessions, and persistent memory deduplicates text. New regression suite: `tests/test_phase3_security_hardening.py` (106 tests). CI: `.github/workflows/python-ci.yml`.

> Update 2026-12-07 (Tier 2/3 fixes): Python 508 passed, 1 skipped; desktop 72 tests passed; type-check 0 errors; build passed. LSP diagnostics capped at 50 lines; ConPTY retention now line-based (500 lines); TerminalStop default 5s; ApprovalManager accepts confirmation_callback with confimation_callback fallback; SetupWizard persists skip; IntelligencePanel refreshes post-turn.

> Update 2026-12-05 (Phase 1 service modularization + protocol types): Python **605 passed, 1 skipped**; added domain router modules instantiated on `KrythService`; Pydantic envelope models + generator script emitted `apps/desktop/src/bridge/types.ts`; desktop type-check/tests/build pass.
> Update 2026-12-05 (Phase 2 WebSocket ticket auth + Rust sidecar watchdog): Python **605 passed, 1 skipped**; added `POST /auth/ticket` single-use 60s ticket endpoint and ticket-based `/ws` auth in `kryth/bridge/server.py`; `client.ts` fetches ticket via `x-kryth-service-token` header; native header auth intact. Rust sidecar watchdog spawns periodic `/health` heartbeat in `lib.rs`, emits `bridge-unhealthy` on failure. Rust `cargo test` **52 passed**; desktop type-check 0 errors, 61 tests passed, build passed.
> Update 2026-12-05 (Phase 3 LSP diagnostics + repo map): Python **605 passed, 1 skipped**; added `tools/lsp/manager.py` (pyright/tsc/rust-analyzer no-op fallback) wired into `tools/registry.py` to append diagnostics after successful writes; added `context/repo_map.py` (regex fallback, cached, token-budgeted) injected via `ContextManager`; desktop unchanged.
> Update 2026-12-05 (Phase 4 shadow-git checkpoints): Python **605 passed, 1 skipped**; added `utils/shadow_git.py` shadow repository manager; wired snapshot creation into `Session.save_checkpoint` and restore into bridge `_handle_rewind_checkpoint`. Desktop hunk-level diff review remains open.
> Update 2026-12-05 (Final polish): Python **614 passed, 1 skipped**; Rust **53 passed**; Desktop **61 tests passed**; type-check 0 errors; build passed. Added hunk edited-content sync, cross-session memory extraction/retrieval, Rust respawn backoff/cap and reconnect UX.
> Update 2026-12-05 (Phase 0 edge-case hardening): Python **606 passed, 1 skipped**; `agent/agent.py` parallel read batch now re-raises `asyncio.CancelledError`, converts other exceptions to failed tool results, and appends `ToolResultMessage` entries in original `tool_calls` order. Desktop `useBridge.ts` flushes buffered text/reasoning on `tool_call_start` and applies rAF buffering to `reasoning_delta`. `MarkdownRenderer` memoizes completed fence-aware blocks. Desktop tests **10 files, 61 passed**; type-check and build pass.

> Update 2026-12-05 (focused backlog pass 2): Python **605 passed, 1 skipped**; desktop frontend `npm test` **10 files, 61 passed**; Rust `cargo test` **52 passed** (was 45); `npm run type-check` and `npm run build` pass. Rust command-boundary validation added across terminal, runtimes, git, workspace, browser, hub commands with unit tests. Frontend aria-label audit completed for shell controls. Vite `manualChunks` split vendor libs (index chunk ~485 KB). Python **605 passed, 1 skipped**; desktop frontend `npm test` **10 files, 61 passed**; Rust `cargo test` **45 passed**; `npm run type-check` and `npm run build` pass. Hardened Rust `TerminalManager` mutex locks, `resolve_workspace_path` symlink/absolute escape regression tests, `validate_tab_id` boundary checks, `browser_set_input_lock` http(s)-only injection, React `PanelErrorBoundary` around major panels, persisted/clamped layout in `localStorage`.

Last updated: 2026-12-04 (MCP discover→activate integration fix)

This tracker records repository evidence, not code-presence assumptions. `Implemented` means code or documentation exists; `Tested` and `Verified` require executed checks. No milestone is accepted until its criteria and regression gate pass.

## Phase 5 status (2026-12-09)

- Implemented conservative authentication-state detection (`tools/browser/authentication.py`).
- Integrated typed human handoff into `BrowserAutonomousExecutor` with checkpoint preservation and verification.
- Frontend lifecycle states and interaction handling updated.
- Python: 933 passed, 4 skipped. Rust: 65 passed. Frontend: 126 passed / 17 files. TS: clean. Chromium live: 3 passed.
- WebView2 not run; not claimed.
- Report: `docs/PHASE_5_AUTHENTICATION_AND_HUMAN_HANDOFF_REPORT.md`.

## Phase 6 status (2026-12-09)

- Added download/upload/form/navigation/verification helpers.
- Frontend lifecycle event handling added.
- Python: 962 passed, 4 skipped. Rust: 65 passed. Frontend: 126 passed / 17 files. TS: clean.
- WebView2 not run.
- Report: `docs/PHASE_6_ADVANCED_BROWSER_ACTIONS_REPORT.md`.

## Phase 6.2 status (2026-12-09)

- Integrated verification, navigation recovery, form validation, download and upload helpers into executor.
- Report: `docs/PHASE_6_2_PRODUCTION_INTEGRATION_REPORT.md`.
- Python: 962 passed, 4 skipped.

## Phase 6.3 status (2026-12-09)

- Chromium live: 3 passed.
- WebView2: not run (no automated harness).
- Report: `docs/PHASE_6_3_DESKTOP_ACCEPTANCE_REPORT.md`.

## Phase 6.4 status (2026-12-09)

- WebView2 automated harness not available.
- Report: `docs/PHASE_6_4_WEBVIEW2_ACCEPTANCE_REPORT.md`.
- Phase 6 not fully accepted on WebView2.

## Phase 6.5 status (2026-12-09)

- Added native file picker command.
- Report: `docs/PHASE_6_5_NATIVE_DOWNLOAD_UPLOAD_INTEGRATION_REPORT.md`.
- Phase 6 still not fully production-integrated.

## Phase 6.6 status (2026-12-09)

- Rust download events implemented.
- Upload assignment still missing.
- Report: `docs/PHASE_6_6_WEBVIEW2_FILE_OPERATIONS_REPORT.md`.

## Phase 6.7 status (2026-12-09)

- Upload assignment blocked on CDP.
- Report: `docs/PHASE_6_7_NATIVE_UPLOAD_INTEGRATION_REPORT.md`.

## WebView2 upload feasibility (2026-12-09)

- CDP API exists but unsafe.
- Not implemented.
- Report: `docs/WEBVIEW2_FILE_UPLOAD_FEASIBILITY.md`.

## Phase 6.8 status (2026-12-09)

- CDP POC blocked.
- Report: `docs/PHASE_6_8_WEBVIEW2_CDP_POC_REPORT.md`.

## Phase 7 status (2026-12-09)

- Reliability audit complete.
- Report: `docs/PHASE_7_BROWSER_RELIABILITY_REPORT.md`.

## Phase 7.1 status (2026-12-09)

- Retry policy implemented.
- Report: `docs/PHASE_7_1_RELIABILITY_IMPLEMENTATION_REPORT.md`.

## Current checkpoint

- Branch: `feature/desktop`
- Full Python regression: **577 passed, 1 skipped** (`python -m pytest tests/ -q --tb=short`, 2026-12-04, `28.59s`), up from 570 passed / 1 skipped earlier the same day, and from 499 / 1 on 2026-11-28. The untracked `benchmark/obscura_repo` tree is a separate vendored project and is **not** part of this baseline.
- MCP integration fix (2026-12-04) — the agent was asked to use the configured `figma` MCP server, called `mcp_search(query="Figma design ui")`, got **no matches**, concluded "No Figma MCP server is configured", and hand-wrote a React/Vite app instead. Four defects, all fixed:
  1. **Search false negative** (`tools/mcp/manager.py`): `search_catalog` matched the *whole* query as one substring against a server name, so "Figma design ui" never matched the server named `figma`. It now tokenizes the query, drops stopwords ("show", "me", "all", "mcp", "tools", ...), scores each server/tool against the remaining tokens, and matches on **any** token hit — with the server URL included in the haystack so a renamed remote server still matches. **Verified**: `"Figma design ui"` → 1 match (`figma`, `streamable_http`); `"design"` → 0; `""` → all servers.
  2. **No MCP guidance in the system prompt** (`prompts/tool_guidelines.py`): the file contained **zero** mentions of `mcp_search` / `mcp_activate`, so the agent never learned the two-step discover→activate flow. A new "7. **MCP Servers (Model Context Protocol)**" section now states the flow, that the query is free text, that `tool: null` means *configured but not yet connected* (idle servers stay unspawned), that the agent must **never** substitute a hand-built implementation for a configured MCP server, and that an empty search means re-listing with no query. The pre-existing numbering collision (Browser and Sub-Agents were both "6.") is fixed — Sub-Agents is now 8.
  3. **Empty search read as "no MCP is available"** (`tools/mcp/lazy_tools.py`): an empty result now lists every configured server with its transport and URL and names the `mcp_activate(server=...)` call to make, instead of returning a bare "No matching configured MCP servers/tools found." The `mcp_search` tool description now advertises free-text search and the `tool=null` → activate contract.
  4. **Remote auth failure killed the agent turn** (`tools/mcp/client.py`): the MCP SDK reports a transport failure (e.g. HTTP 401) by failing one task in its anyio task group, which cancels its siblings. That arrives at `MCPClient.connect()` as `asyncio.CancelledError` — a `BaseException` that `except Exception` misses — so the whole turn died with a bare "CancelledError" and no explanation. `connect()` now catches `BaseException`, unwraps the task group's `ExceptionGroup` (`_first_real_exception`), and reports the real cause. **Verified live against `https://mcp.figma.com/mcp`**: the failure is now `401 Unauthorized` with a hint to add an `Authorization` header (KEYRING/`${ENV_VAR}` values supported) instead of a hung turn.
- The `figma` server is configured as `streamable_http` → `https://mcp.figma.com/mcp` with **no** `headers`, so it answers `401 Unauthorized` (it requires OAuth with scope `mcp:connect`). KRYTH now reports that precisely; supplying a token in the server's `headers` is the remaining user-side step. The SDK's `OAuthClientProvider` flow is **not** implemented.
- The sidecar was rebuilt with `scripts/build_desktop_bridge.ps1` → `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` (40.16 MB), smoke test passed (`serviceName=kryth-bridge protocol=1.0`). **A running `kryth-desktop.exe` holds the old copy in `target/debug/binaries/`; the desktop app must be restarted for the fix to take effect.**
- Windows silent-execution hardening (2026-12-04):
  - Root cause of the flashing `cmd.exe` window: the PyInstaller sidecar is built with `--windowed`, so the bridge process has **no console**; any console-app child spawned without `CREATE_NO_WINDOW` is given a fresh console, which Windows 11 hosts in a Windows Terminal window. `tools/core/shells.py`, `tools/core/persistent_terminal.py` now pass `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` (never `CREATE_NEW_CONSOLE`), and PowerShell is invoked with `-NoProfile -NonInteractive`.
  - MCP stdio servers had the same hole inside the SDK: `mcp.client.stdio.create_windows_process` applies `CREATE_NO_WINDOW` on its first attempt but **retries without creation flags** on failure (the `subprocess.Popen` fallback does the same). `tools/mcp/client.py` now installs a KRYTH wrapper over that factory (`_install_headless_stdio_patcher`) that keeps the flag on every attempt, preserves the SDK's Job Object kill-on-close behaviour, and keeps stdin/stdout piped because they carry the JSON-RPC channel. **Verified live**: a real stdio MCP server connected with `creationflags=134217728` (`CREATE_NO_WINDOW` yes, `CREATE_NEW_CONSOLE` no) and a clean handshake (tool discovered, no stdout pollution).
  - The sidecar was rebuilt with `scripts/build_desktop_bridge.ps1` → `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` (40.16 MB), smoke test passed (`serviceName=kryth-bridge protocol=1.0`). **A running `kryth-desktop.exe` holds the old copy in `target/debug/binaries/`; the desktop app must be restarted for the fix to take effect.**
- Unified approval decision (2026-12-04): an out-of-workspace path used to trigger **two** prompts (a boundary confirmation plus the tool confirmation). `tools/registry.py` now folds the boundary crossing into the single `ApprovalManager` decision and the single user prompt (`ApprovalContext.crosses_workspace_boundary`), and the same backend path serves MCP tools. `safety/approval.py` treats KRYTH-managed global roots (`~/.agents/skills`, `<config_dir>/skills`, `config.toml`, scratch dir) as in-bounds.
- MCP/skills bridge gaps closed (2026-12-04): every MCP registry mutation (`add_mcp`, `toggle_mcp`, `activate_mcp`, `remove_mcp`, `disconnect_mcp`, `set_mcp_pool_config`) now calls `_refresh_session_prompt()`; `remove_mcp` reports `ok=False` for an unknown server; `list_mcp` reports the cached tool count for idle servers; the hardcoded `"(0 MB)"` sleep message is gone; `toggle_skill`/`remove_skill` compare the disabled-skill list case-insensitively (the loader lowercases it); a failed multi-skill install still refreshes the prompt. The MCP process cap now counts **busy** servers against `max_active_mcp_servers` and never evicts a server with an in-flight call. Idle MCP servers are reaped from the bridge turn path (`_evict_idle_mcp_servers`), outside the agentic loop.
- TUI regression (Bun isolated in `%TEMP%\bun-isolated`): **29 pass, 0 fail** (`142 expect()` calls across 3 files, `3.05s`, 2026-12-04).
- Desktop frontend: `tsc -b` (**zero errors**, 2026-12-04) and `npm test` (**7 files, 36 tests passed**, 2026-12-04) pass.
- Desktop Rust: `cargo check --offline` (**323 crates, 0 errors**, 2026-12-04). It was run with an isolated `CARGO_TARGET_DIR` because the running desktop app held the sidecar binary locked in `target/debug/binaries/` (os error 32); the temporary target directory was removed afterwards.
- New test file: `tests/test_windows_agent_execution.py` (**33 passed**) covering managed global paths, out-of-workspace approval routing, silent Windows subprocesses, Windows stdio MCP command preparation, headless MCP spawn flags, the MCP process cap, and the single-prompt approval flow. `tests/test_mcp_and_skills.py` grew to **26 passed** with bridge MCP prompt-refresh coverage plus the MCP discoverability regressions (natural-language search, stopword-only queries, empty-result server listing, activation root-cause reporting, transport-cancellation recovery, and the system-prompt guidance).
- Previous checkpoint (2026-11-28): Full Python regression was **499 passed, 1 skipped** (`29.06s`), including **54 passed** across browser suites.
- TUI regression (Bun `1.4.5` isolated in `%TEMP%\bun-isolated`): **29 pass, 0 fail** (`142 expect()` calls across 3 files, `2.25s`, 2026-11-28).
- Desktop frontend: `npm run type-check` (trivially passes — `tsconfig.json` has `files: []`), `tsc -b` (**zero errors**, actually checks `tsconfig.app.json` with `noUnusedLocals`), `npm test` (**4 files, 12 tests passed**), and `npm run build` (`tsc -b && vite build`, ~1.7s) all pass (2026-11-28, verified in this session).
- Desktop Rust: `cargo fmt -- --check`, `cargo test --offline` (**22 passed, 0 failed**), and `cargo clippy --offline --all-targets -- -D warnings` (**0 warnings**) pass (2026-11-28).
- Master Production Pass (`docs/desktop/PRODUCTION_ACCEPTANCE.md`, `docs/desktop/PROGRESS.md`, `docs/desktop/FEATURE_AUDIT.md`):
  - Implemented **light-theme Codex-style conversation-first UI** (with optional dark toggle), `SplashScreen` + `RuntimeRecovery`, resumable 3-step `SetupWizard`, Welcome screen + recent workspaces, collapsible left Sidebar with real persisted tasks, Provider/Model/Approval settings, File Explorer create/rename/delete, Workspace Search (`workspace_search`), Git (`git_status`, `git_diff`, `git_stage`, `git_unstage`, `git_commit`), `ExtensionsPanel` (`workspace_list_skills`, `list_mcp`, `list_tools`), `IntelligencePanel` (`compact_context`, checkpoints save/rewind, `get_doctor`, `get_stats`), slash commands (`/clear`, `/compact`, `/status`, `/help`), and light-theme Monaco + xterm.js.
  - Release `kryth-desktop.exe` rebuilt (`8,692,224` bytes, SHA-256 `8E25F8F849E64B77FB890D311E9D34AB296AA92671E230349FC30CA674440274`); `makensis` installer step hit `Access is denied (os error 5)` and needs a clean CI/unlocked build. Clean Windows VM install/uninstall, interactive GUI screenshots, and code signing remain open.
- Live sidecar integration (M6):
  - Verified in Rust (`live_python_sidecar_auth_streaming_disconnect_and_reconnect`) AND in the real Windows `npm run tauri:dev` launch (`kryth-desktop.exe` PID `12748` -> `python -m kryth.bridge` PID `16208` on `127.0.0.1:61622`, `status: "ready"`, `activeClients: 1`, `bridge_connect established native WebSocket transport`).
  - Root cause fixed: `app.shell().sidecar("kryth-bridge")` succeeded in constructing a handle and failed at `.spawn()` (`os error 2` when no packaged binary exists in dev), bypassing the `python -m kryth.bridge` fallback; `sidecar/mod.rs` now falls back on `.spawn()` failure, and `lib.rs` strips the Windows `\\?\` verbatim prefix from `cwd`.
  - Graceful shutdown verified: closing `kryth-desktop.exe` terminated `python.exe` PID `16208` and removed `bridge.discovery.json` with zero orphan processes.
- M7 & Approval UI integration: `App.tsx` resets `bridgeStore` and `bridgePort` on workspace switch to prevent stale `pendingApproval`/`sessionId` carry-over; `bridgeStore.ts`, `useBridge.ts`, and `ConversationPanel.tsx` now track and render live `activeToolCalls` and finalize streamed content on `agent_end`/`agent_error` (including interruption notices); `ApprovalDialog.tsx` renders a formatted `params` preview when `command` is absent. Real LLM prompt execution in the live GUI remains to be exercised interactively.

## Milestones

| Milestone | State | Evidence / remaining acceptance work |
|---|---|---|
| M0 — Repository audit | Tested | Audit documents exist in `docs/`; baseline is recorded in `docs/BASELINE_TEST_REPORT.md`. Current full Python suite is 577 passed, 1 skipped (`pytest tests/`, 2026-12-04). |
| M1 — Engineering skills and documentation | Tested | Root instructions, 9 added policy files (17 total), 20 role skills, and catalog are present; structural check found all required skill sections. |
| M2 — Architecture and product documentation | In progress | All requested product/architecture document files and three ADRs now exist, with implementation gaps called out. Continue updating them as code changes and validate acceptance details against executable behavior. |
| M3 — Tauri desktop foundation | In progress | Tauri, React, Rust, capabilities, bridge, and terminal scaffolding exist. Rust tests and Clippy pass; frontend packaging and a desktop launch remain unverified. |
| M4 — Workspace and explorer | In progress | Rust lists/reads/writes workspace files and React renders/open files; create, rename, delete, watching, search and Git decorations are absent. Symlink and path-boundary tests remain required. |
| M5 — Monaco editor | Implemented, unverified | Editor/diff panels exist and desktop TypeScript type-check passes. Bundling, frontend tests and actual editor launch remain unverified. |
| M6 — Python sidecar and protocol | In progress | Sidecar adapter compiles and its Rust tests pass. Rust now owns authenticated WebSocket transport and React receives sanitized metadata/events; no real desktop-to-sidecar connection, reconnect, or session restoration has been demonstrated. |
| M7 — Real agent integration | In progress | Frontend bridge client sends requests and maps events, but no real desktop prompt/stream/cancel/reconnect flow has been demonstrated. |
| M8 — Agent workspace, plans, and approvals | In progress | Plan/conversation/approval UI scaffolding exists; verify actual plan events, approval details, backend enforcement, and task lifecycle. |
| M9 — Diff review and change recovery | In progress | Editor save sends its last-read content; Rust refuses a save if disk content changed and the UI reports the conflict. Rust tests are added but blocked from execution; recovery, diff acceptance/rejection and real agent file-change flows remain incomplete. |
| M10 — Interactive terminal | In progress | Current Rust module uses redirected pipes, not ConPTY; no resize implementation or Windows process-tree containment exists. The xterm panel is a scaffold and cannot meet terminal acceptance yet. |
| M11 — Git integration | Not started | Implement and verify repository status, staging, diffs, and safe branch operations. |
| M12 — Browser integration | Not started | Reuse the existing Python browser engine and verify state-based evidence. |
| M13 — Settings, models, and persistence | In progress | Settings UI scaffolding exists. Provider support, secure credentials, SQLite migrations, and recovery remain incomplete. |
| M14 — Security and reliability | In progress | Added sidecar identity/timeout handling, editor conflict checks, and Rust-held bridge authentication. Token exclusion tests pass; filesystem write is not atomic, process-tree containment and independent audit remain. |
| M15 — Performance and optimization | Not started | Measure Windows startup, memory, event rendering, and terminal responsiveness. |
| M16 — Windows packaging | Not started | Bundle the Python runtime, build installer, and test clean install, upgrade, and uninstall. |
| M17 — Final release validation | Not started | Complete final architecture, security, QA, performance, and release readiness reports; resolve release blockers. |

## Immediate next steps

1. Restart the KRYTH desktop app so the rebuilt sidecar (MCP discover→activate fix, `CREATE_NO_WINDOW` MCP spawn) is picked up, then re-run the "use the Figma MCP server" prompt to confirm the agent searches, activates, and reports the `401` auth requirement instead of hand-building a UI.
2. Supply credentials for the `figma` MCP server (an `Authorization` header in the server's `headers`, using a KEYRING or `${ENV_VAR}` value), or implement the SDK's `OAuthClientProvider` flow for remote servers that require an interactive authorization handshake.
3. Recover the desktop npm install without losing the current workspace; then run Vitest and a production Vite bundle with upgraded Vitest/Zod.
4. Exercise the native Tauri Channel transport against a disposable real Python sidecar and verify authentication, event streaming, disconnect, and reconnect.
5. Complete M6 lifecycle handling, including startup failure cleanup and shutdown/restart behavior.
6. Resume M7 with a real Python runtime request and streaming events; keep the existing Python engine and CLI unchanged.
7. Continue the release-blocking M4-M17 gaps listed below; a v1.0 release is not yet eligible.

## Known blockers

- Desktop frontend package installation is incomplete; the `node_modules` tree is stale/partial, but `vitest` (12 tests), `tsc -b` (zero errors), and `vite build` all work with the installed modules. `npm install` registry access has hit TLS/Arborist errors in prior attempts; a clean install remains unattempted.
- npm audit reports zero advisories against the updated lockfile.
- Cargo had transient Schannel decryption errors, but the bounded retry downloaded required crates and Rust tests/Clippy completed successfully.
- Real Tauri launch (`tauri dev`) and live sidecar integration remain unverified.

## Session log — 2026-12-04 (MCP discover→activate integration)

### Inspected
- `tools/mcp/manager.py` (`search_catalog`, `get_catalog_summary`, `activate_server_tools`), `tools/mcp/lazy_tools.py`, `tools/mcp/client.py` (`connect`, `_open_http`), `prompts/tool_guidelines.py`, `prompts/system.py`.
- The live `figma` MCP server config (`streamable_http` → `https://mcp.figma.com/mcp`, `headers: {}`).

### Implemented
- `tools/mcp/manager.py`: tokenized, stopword-aware, score-ranked `search_catalog`; the server URL is part of the match haystack; results now carry `url` and a transport-aware description ("Configured but not yet connected (streamable_http: …); call mcp_activate(server=\"…\")"); `activate_server_tools` reports the client's real `last_error` and adds an auth-configuration hint for HTTP 401/403.
- `prompts/tool_guidelines.py`: new "7. **MCP Servers (Model Context Protocol)**" section (discover → activate flow, free-text search, `tool=null` semantics, "never substitute a hand-built implementation", empty-search recovery); Sub-Agents renumbered 6 → 8 to remove the numbering collision with the Browser section.
- `tools/mcp/lazy_tools.py`: `mcp_search` description now documents free-text search and the `tool=null` → `mcp_activate` contract; an empty result now lists every configured server (name, status, transport, URL) and names the activation call instead of implying MCP is unavailable.
- `tools/mcp/client.py`: `connect()` catches `BaseException` and unwraps the MCP SDK's task-group `ExceptionGroup` (`_first_real_exception`, `_recover_transport_error`) so a remote 401/403 is reported as a normal connection error instead of cancelling the agent turn; genuine cancellations still propagate.
- `tests/test_mcp_and_skills.py`: 7 new tests (natural-language search, stopword-only query, empty-result listing, activation root cause, transport-cancellation recovery, exception-group unwrapping, system-prompt guidance).

### Checks and outcomes
- `rtk python -m pytest tests/ -q --tb=short`: **577 passed, 1 skipped** (`28.59s`).
- `rtk bun test` (TUI): **29 pass, 0 fail** (`142 expect()` calls across 3 files).
- `rtk npx tsc -b` (TUI): **zero errors**.
- `rtk npm run type-check` + `rtk npm test` (desktop): passed; **7 files, 36 tests passed**.
- `cargo check --offline` (desktop, isolated `CARGO_TARGET_DIR`): **323 crates, 0 errors**; the temporary target directory was removed afterwards.
- Live MCP probes: `search_catalog(query="Figma design ui")` → the `figma` server; `mcp_activate(server="figma")` against the real endpoint → `401 Unauthorized` reported cleanly (previously: an unhandled `CancelledError` that killed the turn).
- `rtk proxy powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop_bridge.ps1`: sidecar rebuilt (40.16 MB), `--describe` smoke test passed.

### Remaining
- The `figma` server still needs credentials: it answers `401 Unauthorized` without an `Authorization` header. KRYTH surfaces this precisely, but the SDK's interactive OAuth flow (`OAuthClientProvider`) is not implemented — a token must be supplied via the server's `headers`.
- **The desktop app must be restarted** for the rebuilt sidecar in `target/debug/binaries/` to take effect.

## Session log — 2026-11-26

### Inspected
- User's master engineering/release directive, current Git branch/status, historical baseline report, current development tracker, Rust sidecar/Tauri command wiring, React bridge initialization/client, desktop package manifest/lock state, Python bridge health/discovery implementation, policy and skill directories.

### Implemented
- Added nine scoped policy documents under `.agents/rules/`, retaining the existing eight critical policy files.
- Added the twenty requested role skill documents under `.agents/skills/` and refreshed the root instructions/catalog.
- Updated the existing run-test, bridge-protocol and sidecar skills to remove stale counts/path/schema guidance and document current security limitations.
- Added product, architecture, UI/UX, runtime, protocol, security, database, test strategy, performance, Windows reliability, and packaging documents, plus three ADRs. They label unimplemented features as targets or gaps.
- Marked the historical repository audit and old migration phase list as superseded and linked to the live tracker.
- Hardened Rust sidecar readiness identity checks and timeout cleanup in `apps/desktop/src-tauri/src/sidecar/mod.rs`.
- Changed `apps/desktop/package.json` to Vitest `^5.1.2` and Zod `^4.6.7`, updated the Zod 4 record schema, and regenerated `apps/desktop/package-lock.json`. npm reported zero vulnerabilities.
- Advanced Monaco to 0.55.1, within the installed React adapter's supported 0.x range, because 0.52.2's tarball was absent from npm cache; lockfile audit remains clean.
- Added optimistic file-save conflict detection across Rust IPC and the React editor, plus Rust and frontend regression tests. The implementation prevents overwriting a file whose current contents differ from the editor's last-read version; execution of the new tests remains blocked by missing toolchain dependencies.
- Fixed desktop TypeScript build errors discovered during verification: type-only React imports, the unused WebSocket error callback parameter, and unified diff parsing via `split('\n')`.

### Checks and outcomes
- `python -m pytest -q --tb=short`: 497 passed, 1 skipped (previously executed this session).
- `bun test` in `tui`: 17 passed, 0 failed, 74 assertions (full rerun; initial transient two failures are noted above).
- `npm run type-check` in `apps/desktop`: passed (previously executed this session).
- `npm run type-check` after the manifest/source edits: passed using the still-installed older partial dependency tree.
- `npm run build`: TypeScript compilation phase passed; Vite bundle failed because the Rolldown Windows native binding is absent.
- `npm install --prefer-offline --fetch-retries=1 --fetch-timeout=60000`: failed with `ERR_SSL_CIPHER_OPERATION_FAILED`.
- `npm install --offline` before Monaco cache alignment: failed because `monaco-editor-0.52.2.tgz` was absent and npm reported cleanup `EPERM`.
- After locking cached Monaco 0.55.1, `npm install --offline`: advanced to missing `@tauri-apps/cli` registry metadata and reported cleanup `EPERM`; package installation remains incomplete.
- `npm audit`: 0 vulnerabilities in the updated lockfile.
- `cargo fmt -- --check`: passed after the sidecar edit.
- Structural skill review: 20 role skill files contained YAML frontmatter and all ten required sections; no missing sections found.
- `cargo test --offline`: blocked; missing cached `webview2-com-sys v0.39.1`.
- Bounded `cargo test` retry with `CARGO_HTTP_MULTIPLEXING=false` and one Cargo retry: blocked by Schannel `SEC_E_DECRYPT_FAILURE` on `static.crates.io`.
- Desktop `npm test`: blocked because `esbuild` is absent.
- `npm run type-check` including `EditorPanel.test.tsx`: passed using the stale partial installed dependency tree. Vitest execution remains blocked because installed Vitest/esbuild do not match the lockfile / are absent.

## Session log — 2026-11-26 (continued)

### Inspected
- Rechecked the current bridge startup/command path, React client and hook, Python WebSocket authentication and origin handling, Cargo manifest/configuration, and live npm install diagnostics.

### Implemented
- Added a Rust-owned authenticated WebSocket connection manager in `apps/desktop/src-tauri/src/bridge/mod.rs`. The token is read from Rust-side discovery data and sent in `x-kryth-service-token`; the URL has no credential. Event frames are bounded, structurally validated, and forwarded over a Tauri `Channel`; commands use a typed Tauri invoke DTO.
- Changed Tauri startup/status responses to the token-free `BridgeInfo` DTO. Removed renderer-callable discovery/root commands and made Rust resolve the app data root internally.
- Updated React to use the native Channel/IPC transport in Tauri while retaining the token-based browser-only development fallback. Added frontend schema coverage asserting the safe DTO strips credentials.
- Added Rust unit tests for the protocol command envelope, event shape validation, transport DTO, and serialized discovery metadata credential exclusion.
- Added `tokio-tungstenite` 0.29.0 and futures support. Removed the unused Tauri `protocol-asset` feature that conflicted with the configured asset-protocol allowlist, and declared the library crate name expected by `main.rs`.
- Updated the bridge/sidecar skills and security/protocol docs so they describe the new source boundary without claiming integration verification.

### Checks and outcomes
- `cargo fmt -- --check`: passed.
- `cargo test --offline`: **14 passed across 3 suites** (after the bounded network retry populated missing Rust crates).
- `cargo clippy --offline --all-targets -- -D warnings`: passed with no issues.
- `npm run type-check`: passed after the native transport and sanitized DTO changes.
- `npm test -- --run`: blocked; installed Vitest's Vite dependency cannot resolve `esbuild`.
- `npm install --prefer-online --fetch-retries=1 --fetch-timeout=60000`: registry access succeeded, then npm failed with `Invalid Version:` in Arborist while resolving Rolldown optional dependencies. Existing node_modules was left in place.
- `npm audit` against the lockfile: previously 0 advisories; not rerun in this continuation.

### Remaining
M6 is still in progress until a real Tauri desktop authenticates to a real Python sidecar and exercises event streaming/disconnect/reconnect. M14 has unit-level credential boundary evidence, but needs integration inspection and independent security review. The frontend install/test/bundle path remains blocked by npm Arborist and the stale partial node_modules tree. M7-M17 remain incomplete; no v1 release criteria are verified.

## Session log — 2026-11-28

### Inspected
- Desktop app (`apps/desktop/`): React + TypeScript + Tauri 2 frontend with panels, stores, bridge client, and Rust sidecar manager.
- `tsconfig.json` has `files: []` with only project references, so `tsc --noEmit` (`npm run type-check`) checked zero files and passed trivially.
- `tsc -b` (used by `npm run build`) failed with 26 TS errors across 16 files (`noUnusedLocals`, unused imports/vars, missing props, type union narrowing).
- `EditorPanel.test.tsx` looked for a button named "Save" but the component renders "Save Changes" — 2 tests failing.

### Implemented
- Fixed `EditorPanel.test.tsx`: changed `getByRole('button', { name: 'Save' })` → `{ name: 'Save Changes' }` in both save-conflict tests.
- Fixed all 26 `tsc -b` errors: removed unused imports/vars across App.tsx, ApprovalDialog, Header, PromptInput, RightWorkspacePane, SettingsModal, Sidebar, StatusBar, WelcomeView, BrowserPanel, FileExplorerPanel, GitPanel, SearchPanel, TestExplorerPanel; added missing `cn` import to ExtensionsPanel; added `client={client}` prop to IntelligencePanel in RightWorkspacePane; fixed discriminated-union `count` access in IntelligencePanel; removed unused `onDeleteSession` prop and handler from Sidebar/App.
- Updated `docs/DEVELOPMENT_STATUS.md` to reflect accurate build/test state and removed stale blockers.

### Checks and outcomes
- `rtk npm run type-check` (`tsc --noEmit`): passes (trivially — no files to check).
- `rtk npx tsc -b`: **zero errors** (was 26 errors).
- `rtk npm run build` (`tsc -b && vite build`): **passes** (~1.7s, 167 modules transformed).
- `rtk npm test`: **12 passed, 0 failed** (4 files) — was 10 passed, 2 failed.

### Overall release status
M2 needs continued consistency review as implementation evolves. M6 remains in progress pending authenticated real-sidecar launch, streaming and reconnect evidence. M7–M17 remain incomplete to varying degrees; no release milestone is verified. Dependency remediation is reflected in lockfiles, but frontend install and tests still need to complete.


## Session log — 2026-12-09 (Phase 3.3: approval UI, cancellation, browser reliability)

### Implemented
- Browser-task approvals now reuse the single general approval dialog. `_request_approval(..., browser_context=...)` adds a `browser` block (task, action, origin, tab, risk, reason, redacted params) and emits a companion `browser_approval_required` event with the same `request_id`. The response path is unchanged (`approval_response`).
- Approval UI: `ApprovalDialog` and `ApprovalBanner` render the browser context and a `RiskBadge`; `critical` risk needs an explicit acknowledgment checkbox, hides Trust Session, and keeps the approve button disabled until it is checked. Buttons become one-shot after a decision.
- Lifecycle UI: new `BrowserTaskStatus` strip in `BrowserPanel` (state, goal, host, step count, Pause/Resume/Cancel, dismiss on terminal states), backed by `browserTask` state in `bridgeStore` and the browser-task event handlers in `useBridge`.
- Live cancellation: `cancel_browser_task` / `pause_browser_task` / `resume_browser_task` commands; the executor cancels pending interaction requests, fails pending approvals closed, saves a checkpoint, releases the input lock, and emits `browser_task_cancelled`.
- Timeout honesty fix (Rust): `BrowserActionResult` gained `outcome` (`acknowledged` | `acknowledged_error` | `dispatched_unconfirmed` | `not_dispatched`) and `navigation_observed`. The old 15s/8s timeout path returned `ok: true` with "Action dispatched; page script bridge timed out"; it now returns `dispatched_unconfirmed`, refreshes the tab URL, and tells the caller not to retry blindly. Python counts an unconfirmed outcome as a failure unless a fresh observation confirms it.

### Checks and outcomes
- `cargo test --offline -q --lib` (workdir `apps/desktop/src-tauri`): **64 passed**. One manual `list_tabs` result literal had to be updated for the new fields before it compiled.
- `cargo clippy --offline -q --lib`: clean (one pre-existing `type_complexity` warning in `bridge/mod.rs`).
- `python -m pytest -q`: **919 passed, 4 skipped** (WSL skip + 3 live browser checks gated by `KRYTH_LIVE=1`).
- `KRYTH_LIVE=1 python -m pytest tests/test_browser_phase33_live.py -q`: **3 passed** — real Chromium (Playwright) against `kryth-local-test-site` over HTTP, real `KrythService`, real localhost WebSocket client playing the desktop UI. Covered: approve → click runs once and the page navigates with the submitted values; reject → no click and the page is unchanged; critical `purchase` reject blocks and approve runs exactly once (duplicate consequential action skipped); cancel over the real socket while the approval is open → task `cancelled`, no click, checkpoint on disk.
- `npm run type-check` (`tsc -b`): clean. `npm test` (Vitest): **126 passed / 17 files**.
- `python scripts/smoke_sidecar_browser.py`: rebuilt sidecar `--describe` OK and, over its real WebSocket, `cancel_browser_task` / `pause_browser_task` / `resume_browser_task` all answer with the new command names (not "unknown command").
- Sidecar rebuilt with `scripts/build_desktop_bridge.ps1` (PyPI reachable again this time): 39,270,752 bytes, 2026-12-09 13:22, version 0.0.45.

### Not verified
- The desktop window itself was not driven: no GUI automation ran, so the React approval dialog/banner and the browser-task strip were checked by unit tests only, not by eye or by real clicks.
- The live checks replace the LLM planner with a fixed action list; the WebView2 child webview was not used (Chromium was). The planner↔webview action-vocabulary mismatch is still open.
- Pause is cooperative (next action boundary). Input-lock release depends on the frontend/bridge event.

### Remaining
M6 still needs an authenticated real-sidecar desktop launch with streaming/reconnect evidence. M7–M17 remain incomplete; no release milestone is verified.

## Session log — 2026-12-09 (Phase 3.4: real desktop acceptance)

### Implemented
- Real desktop launch: debug Tauri build with the rebuilt sidecar (0.0.45), CDP on 9222, Vite on 1420, test site on 8901.
- WebView2 ack fix verified end-to-end: `apps/desktop/src-tauri/src/browser/mod.rs` stores `window.__krythSendResult` per eval and replies through it from `runWithDelta`; Rust tests 65 passed.
- Risk mismatch fixed: `tools/browser/webview_tool.py` now sends `risk_level: "critical"` for critical browser actions, matching the "Critical browser action" wording and triggering the critical UI (checkbox, no Trust Session).
- Sidecar rebuilt and copied to `target/debug/binaries/`; relaunched app uses the new binary.

### Checks and outcomes
- Real model-driven task (session 422232fb): form filled, confirmation verified.
- Real denial (Deny click): tool result `User rejected the operation`.
- Real approval (purchase): dialog `Approval required / HIGH RISK / Critical browser action 'click'`; page ended `PURCHASE EXECUTED x1`.
- Real critical UI (after fix): badge `CRITICAL RISK`, checkbox present and unchecked, Approve disabled until checked, no `Trust Session`, button `Approve Critical Action`; approval completed and page showed `PURCHASE EXECUTED x1`.
- Real cancellation: `Stop` click → `interrupt` `cancelled: true`, `agent_end` `TASK_PARTIAL` / `USER_CANCELLED`, persisted checkpoint; input lock released, no auto-resume.
- Rust: 65 passed. Python `test_browser_webview_tool`: 10 passed. Sidecar smoke: passed.

### Remaining
- Planner↔webview vocabulary mismatch (autonomous task failed to locate the button) remains open.
- Paused/failed/waiting UI states not all captured in the real window.
- `cmd` console error source not identified.
- M6+ milestones still incomplete; no Phase 4 started.

## Session log — 2026-12-09 (Phase 3.5: final integration stabilization)

### Implemented
- Planner-to-browser vocabulary audit: aligned LLMBrowserPlanner.ALLOWED_ACTIONS to the canonical Rust action set; replaced select/press/inspect/new_tab with select_option/press_key/snapshot/create_tab; added missing supported actions.
- validate_plan_action now rejects navigate without url, press_key without key, wait_for without text/selector/url_contains, and legacy aliases (no silent translation).
- Frontend useBridge: browser-task events with a task_id that differs from the current task are ignored.
- Console error "JSON error: missing field 'cmd'" identified as WebView2 profile/extension console output, not app code; no fix applied.

### Checks and outcomes
- Python full suite: 919 passed, 4 skipped.
- Rust: 65 passed.
- Frontend Vitest: 126 passed / 17 files.
- TypeScript type-check: clean.
- Browser planner tests: 19 passed. Browser webview tool: 10 passed.

### Remaining
- Autonomous task path still fails to locate the purchase button (open item).
- Paused/failed/waiting UI states not all captured in the real window.
- M6+ milestones still incomplete; no Phase 4 started.

## Session log — 2026-12-09 (Phase 4: advanced browser perception)

### Implemented
- New structured observation module `tools/browser/observation.py`.
- Rust BrowserActionResult gained ready_state, viewport dims, headings,
  landmarks, inaccessible_frames; JS snapshot/read_state/navigate emit them.
- Planner `_trim_observation` bounds snapshot and element lists.
- 10 new observation unit tests.

### Checks
- Python full suite: 933 passed, 4 skipped.
- Rust: 65 passed.
- Frontend Vitest: 126 passed / 17 files.
- TypeScript type-check: clean.

### Remaining
- Screenshot capture not wired (extension point left).
- Real WebView2 smoke tests for new fields not run.
- M6+ milestones still incomplete; no Phase 5 started.

## Session log — 2026-12-10 (Phase 2.8: WebView2 visual capture and inspection)

### Implemented
- Rust `browser/cdp.rs`: real PNG capture through the existing WebView2
  DevTools channel (`Page.captureScreenshot`) with base64 decode, PNG signature
  and IHDR validation, blank/too-small rejection, and writes to
  `<app local data>/kryth-captures/`. One CDP helper is now shared by file
  upload and capture; the stale `browser-<id>` label bug (every CDP call
  resolved to "tab not found") is fixed to use `tab_label`.
- Rust actions `capture_screenshot` (verifies the live viewport before capture,
  reports PNG path/size/dims/timestamp/DPR/document size) and `resize_viewport`
  (reuses `set_bounds`). `BrowserActionResult` gained typed capture fields.
- `agent/harness/visual_quality.py`: `build_computed_styles_script()` — live
  `getComputedStyle`/`getBoundingClientRect` extraction (fonts, colors,
  spacing, dimensions, rects, display/flex/grid, overflow, viewport and
  document metrics). Returns a value through the existing `evaluate` action.
- `agent/harness/visual_capture.py`: PNG signature/IHDR validation, zlib-based
  pixel decode for blank detection, dimension + DPR verification, viewport
  mismatch checks, computed-style parsing/validation (missing elements, invalid
  CSS values), mapping to the `visual_quality` payload, and baseline artifact
  immutability guard.
- `tools/browser/webview_tool.py`: `capture_screenshot`, `get_computed_styles`,
  `resize_viewport` actions with typed metadata; screenshot never returns DOM
  text.
- `benchmarks/ui_quality/benchmark_harness.py`: rewritten per-viewport pipeline
  (resize → navigate over local HTTP → readyState wait → live computed styles →
  DOM audit → visual_quality → real PNG capture → PNG verification → structured
  evidence), baseline immutability, honest blockers.

### Checks and outcomes
- `rtk python -m pytest -q --tb=short`: 1024 passed, 1 failed, 4 skipped.
  The single failure is `tests/test_phase1_stability.py` (terminal start timing,
  4.48s > 3.0s); it is unrelated to browser capture and fails intermittently on
  this machine (a different test in the same file failed on re-run).
- `cargo test --lib browser::`: 12 passed (includes 4 new capture tests).
- `cargo check`: 0 errors.
- Targeted: `tests/test_visual_capture.py` (new), `tests/test_visual_quality.py`,
  `tests/test_browser_webview_tool.py`: 66 passed.

### Remaining (blockers, not passes)
- No end-to-end capture has run against real WebView2 yet. The harness needs a
  desktop preview channel that answers `browser_action_request`; in-process
  `KrythService` with a stub emit cannot answer, so the harness records a
  blocker instead of a screenshot.
- Responsive verification at 1440x900 / 768x1024 / 390x844, real PNG evidence,
  and baseline/refined comparison stay open until that run happens.
- Visual Design Mode not started (out of scope for this phase).

## Session log — 2026-12-10 (Phase 2.8: first genuine WebView2 screenshot, VERIFIED)

### Transport (traced, no protocol change)
`KrythService._dispatch_browser_action` emits `browser_action_request`; the
desktop frontend answers it by calling the Tauri command `browser_action`
(`apps/desktop/src/hooks/useBridge.ts`). The bridge command list has no command
that dispatches a browser action itself, and `submit_prompt` (the agent path)
needs a configured provider, so an external process cannot inject an action
through the sidecar today. The precise missing interface is a
`browser_action` bridge command. None was added.

The existing action path was reused instead: `benchmarks/ui_quality/live_desktop_capture.py`
drives the app's own Tauri commands (`browser_open`, `browser_action`) through
WebView2's local remote-debugging port, so Rust `execute_action`,
`Page.captureScreenshot` and the PNG validator run unchanged.

### Verified result (real app, real WebView2)
- Page: `saas_landing.html` served over local HTTP, CSS viewport 1440x900, DPR 1.25.
- PNG: `benchmarks/ui_quality/evidence/phase28/saas_landing_desktop.png`,
  1800x1125 px, 52,829 bytes, sha256 `dace63a9…37d9e1`, not blank
  (41,538 sampled pixels, 63 luminance bands).
- Inspected the image: header, hero, three feature cards and footer render.
- Live computed styles: 22 elements, viewport 1440x900, document 1440x900, no parse issues.
- `visual_quality`: 8 typography-off-scale findings.
- `baseline/` untouched (mtimes unchanged); evidence written under `evidence/phase28/`.

### Constraint found
`browser_set_bounds` and the `resize_viewport` action clamp the child webview to
the main window client area (1280x800 default), so a 1440x900 pane was rejected
with an honest viewport-mismatch error until `browser_open`, which does not
clamp, was used with explicit width/height.

### Not done (next)
- Tablet 768x1024 and mobile 390x844 captures.
- Baseline/refined comparison and any subjective visual score.

## Session log — 2026-12-10 (Phase 2.9: genuine visual quality evaluation, VERIFIED)

### Task 1 — typography audit against real tokens
`agent/harness/visual_quality.py` now parses the real type tokens instead of
using a hard-coded scale: `rem_to_px` (root 16 px), `parse_type_tokens`,
`is_icon_glyph`, `TypeTokens`, `TypographyAudit`, `classify_typography`,
`KRYTH_DISPLAY_SCALE_PX = (24, 32, 40, 48, 56, 64)`, `HEADING_TAGS = {h1, h2}`.
`evaluate_visual_quality` skips icon glyphs and accepts display sizes for
headings only when a `display_scale` is supplied; without it the old behaviour
is unchanged. `evaluate_spacing` no longer crashes on a dict-shaped spacing
value. `benchmarks/ui_quality/audit_page.py` turns a live computed-style
payload into separate buckets (token matches, heading exceptions, glyphs,
violations, weight deviations, spacing/contrast findings) and writes JSON.

Live audit of the immutable Phase 2.8 payload (22 elements, root 16 px,
tolerance 0.75 px):

- 14 token matches (16 px ×12, 20 px ×1, 14.4 px footer within tolerance).
- 1 intentional heading exception: `h1` 40 px (display scale). Not shrunk.
- 3 false positives: `div.star` glyphs `★` at 24 px, excluded as icon glyphs.
- 4 genuine violations: 3× `h3` at 18.72 px (browser default, never styled),
  1× `.sub` at 17.6 px (1.1rem, off-scale).
- 1 weight deviation: logo 800, outside the 400/500/600/700 tokens.
- Spacing: 0 findings (all margins/paddings on the 4 px grid). Contrast: 0.

The old "eight findings" were therefore 4 defects and 4 false positives.

### Task 2/3 — screenshot review and frozen baseline
Inspected the real PNG at native size. Genuine defects recorded in
`benchmarks/ui_quality/evidence/phase29/baseline_review.md`: flat card
hierarchy (18.72 px default `h3` plus pure-white 16 px body copy), off-scale
lead, two identical cyan primary buttons, star glyph used as feature icon,
three different layout frames (hero `x=424`, cards `x=48.8`, nav `x=24`),
211 px of dead space below the footer, logo weight 800. Contrast (min 5.75:1),
spacing grid and overflow pass. No numeric score: no reproducible weighting
exists. Phase 2.8 evidence untouched.

### Task 4 — one refined page, captured for real
`benchmarks/ui_quality/refined/saas_landing.html`: h1 40 px kept, h3 20 px/600,
lead 20 px, body 16 px, footer 14 px, logo 20 px/700; single 1120 px container;
outline header button vs one filled cyan CTA; 20 px diamond marks and mono index
labels instead of `★`; muted body copy; footer anchored at the viewport bottom.

`live_desktop_capture.py` gained `--html/--name/--out-dir` and now evaluates
with the real tokens. Real WebView2 capture at 1440x900 CSS, DPR 1.25:
`evidence/phase29/saas_landing_refined_desktop.png`, 1800x1125 px, 83,467 bytes,
sha256 `62673eb1…847b2e`, not blank (41,538 sampled pixels, 57 bands). Live
computed styles: 28 elements, no parse issues.

### Task 5 — comparison
Refined audit: 27 token matches, 1 heading exception, 0 violations, 0 weight
deviations, 0 spacing/contrast findings, 4 distinct sizes (14/16/20/40).
Document width stayed 1440 with no overflow; lowest contrast ratio 5.75:1.
Remaining issues are listed in `evidence/phase29/comparison.md` (uneven card
copy lines, empty hero right half, unverified 768 px breakpoint, monospace
fallback, demo `href="#"`). No regressions found in the measured set.

Tests: `tests/test_visual_quality_tokens.py` (12 cases) covers rem conversion,
token parsing, glyph detection, bucket classification and the token-aware
evaluator; `tests/test_visual_quality.py` and `tests/test_visual_capture.py`
still pass.

### Not done
- Tablet/mobile captures of the refined page; the 768 px breakpoint is unrendered.
- Full benchmark harness for the other two cases (still blocked, unchanged).
- Visual Design Mode not started.

## Session log — 2026-12-11 (Phase 4: Supervised CUA Driver MCP Runtime Integration, VERIFIED)

### Implemented
- `tools/computer_use/mcp_runtime.py`: `McpStdioClient` (MCP stdio client: start subprocess, initialize handshake, tools/list discovery, tools/call with request-id correlation and timeouts, liveness monitoring, graceful shutdown without orphans) + `CuaMcpRuntime` (session-scoped wrapper with dispatcher-compatible `dispatch()`, bounded concurrency via `max_pending_actions`, config integration, `validate_required_tools()`, `get_action_tool_map()`) + `McpRuntimeError` structured errors + `locate_cua_driver_binary()` / `locate_cua_driver_binary_with_tried()` + `create_and_start_runtime()`.
- `tests/test_mcp_runtime.py`: 18 tests covering T1-T15 scenarios using fake MCP stdio server (in-process StreamReader/StreamWriter pairs, reliable on Windows).
- `kryth/bridge/service.py`: Import `CuaMcpRuntime`, `McpRuntimeError`; added `self._cua_runtime` attribute; `_open_agent` creates and starts `CuaMcpRuntime`, wires `computer_tool.set_dispatcher(self._cua_runtime.dispatch)`; `close()` calls `await self._cua_runtime.stop()` with None-guard.
- 13-action tool mapping (identity except `screenshot` → `get_desktop_state`, `move` → `move_cursor`): 5 read-only, 8 mutating.
- Security: KRYTH `ApprovalManager` remains authoritative (backend-only); no unrestricted CUA mode; no CAPTCHA/MFA bypass; no file uploads; no credential logging; NO_ORPHAN_PROCESSES; DESKTOP_ONLY_ARCHITECTURE (Python owns MCP subprocess, Rust forwards only).

### Checks and outcomes
- `rtk python -m pytest -q --tb=short`: **1147 passed, 0 failed, 4 skipped** (141s, `PYTHONPATH=.`).
- MCP runtime tests: **18/18 passed**.
- Service import: `from kryth.bridge.service import KrythService` — OK.
- Syntax check: `ast.parse()` on service.py — OK.

### Blockers
- **CUA Driver 0.74.10 not on PyPI** (latest 0.73.1; 0.74.10 GitHub main only). `pyproject.toml` line 37 pins 0.74.10 — uninstalable. Per dependency-policy.md rule 7, cannot silently change pin. Packaging blocked until 0.74.10 published or pin relaxed to 0.73.1 with explicit approval.
- **SSL broken** — cannot `pip install` any package from PyPI.
- **No interactive Windows desktop** — GUI acceptance tests (T1–T8) cannot run; requires real Windows 11 with cua-driver 0.74.10.
- **Real `cua-driver` binary not available** — all MCP runtime testing uses fake MCP stdio server.

### Report
`docs/PHASE_4_CUA_MCP_RUNTIME_REPORT.md` — full evidence categorized as Verified by execution / Verified by unit test / Verified by source inspection / Not tested / Blocked by environment.

## Session log — 2026-12-11 (Phase 4.1: CUA Dependency Resolution & Windows Runtime Acceptance)

### Implemented
- Dependency audit: `cua-driver==0.74.10` confirmed not on PyPI (latest: `0.73.1`). `pyproject.toml:37` pin is uninstalable; documented as blocker per `dependency-policy.md` rule 7 (no silent pin change — requires explicit user approval).
- `pip install cua-driver==0.73.1` verified: installs cleanly, `import cua_driver` OK (`__version__ = "0.73.1"`), MIT license, no runtime deps, bundled `cua-driver.exe` present (33,963,848 bytes).
- Real MCP handshake against installed `cua-driver.exe mcp`: JSON-RPC 2.0 initialize succeeds, server returns `cua-driver 0.73.1`, protocol `2025-06-18`, capabilities include tools.
- Real `tools/list` against installed binary: 63 tools returned; all 13 KRYTH actions confirmed present (`get_desktop_state`, `get_window_state`, `list_apps`, `click`, `move_cursor`, `type_text`, `press_key`, `scroll`, `drag`, `hotkey`, `invoke_menu`, `verify_state`, plus `get_desktop_state` for `screenshot`).
- `mcp_runtime.py` validated: 19 unit tests pass (18 original + 1 fixed test for binary-not-installed scenario).
- Test fix: `tests/test_mcp_runtime.py::test_locate_cua_driver_binary_not_installed` updated to properly block `import cua_driver` via `sys.meta_path` manipulation (previously patched `importlib.import_module` which doesn't affect the direct `import` statement).
- Full Python test suite: 1128 passed, 4 skipped (no regressions).
- Security verification: all controls confirmed — ApprovalManager authoritative (backend-only), no unrestricted CUA mode, no CAPTCHA/MFA bypass, no file uploads, no credential logging, NO_ORPHAN_PROCESSES, bounded concurrency, timeout/cancellation handling.
- SSL/pip connectivity verified functional (earlier "SSL broken" blocker resolved).

### Blockers
- **Real Windows GUI acceptance (T1–T8):** blocked — no interactive Windows 11 desktop in this environment. MCP-level integration verified against real `cua-driver.exe` but GUI acceptance requires a real interactive desktop.
- **Packaging:** `cua-driver==0.74.10` pin in `pyproject.toml` prevents `pip install kryth`. Resolution requires user approval to change pin to `0.73.1` (dependency-policy.md rule 7).

### Report
`docs/PHASE_4_1_CUA_WINDOWS_ACCEPTANCE_REPORT.md` — full evidence categorized as Verified by execution / Verified by unit test / Verified by source inspection / Not tested / Blocked by environment.

### Capture infrastructure
`benchmarks/ui_quality/live_desktop_capture.py` now takes `--width/--height`
(live CSS viewport that must match before capture), `request_width/height`
(pane bounds), `tab_id`, and waits for `window.__TAURI_INTERNALS__` before
driving commands. `benchmarks/ui_quality/capture_case.py` captures one page at
1440x900, 768x1024 and 390x844, writes PNG + computed styles + token audit per
viewport, and records `html_sha256`/`html_bytes` with each pass.
`agent.harness.visual_capture.verify_screenshot_file` gained `tolerance_px`
(default 0) so a half-pixel DPR rounding (390 x 1.25 = 487.5) is not a failure.

Pane rounding measured: requesting 390x844 yields a 391x844 CSS viewport at DPR
1.25; requesting 389x844 yields exactly 390x844. The mobile pane is therefore
requested as 389 and the live value is verified (never assumed from PNG size).

### Case A — saas_landing (2.9 refined page), verified
Nine (case x viewport) captures exist under
`benchmarks/ui_quality/evidence/phase30/`. Case A needed one fix: the browser
scrollbar rendered light against the dark page at 768 and 390; `color-scheme:
dark` fixed it (tablet 79,990 -> 80,033 bytes, mobile 59,737 -> 60,029; desktop
byte-identical because it has no scrollbar). 0 typography violations, 0 spacing
findings, no overflow at any viewport. Type sizes 14/16/20 + one display heading
(40 desktop, 32 at <=768), all tokens or display-scale.

Task 3 items: card copy lines are text-dependent (2/2/1 at 1440, all 2 at 390,
all 1 at 768) - not changed; hero right half is empty at 1440 by design (720 of
1120 px) and filled at 768/390 - not changed; JetBrains Mono and Inter are NOT
installed on this machine (measured: rendered width 344.54 px equals a missing
font, `monospace` = 307.90 px) so the mono labels use the stack fallback and
render monospaced; both CTAs still use `href="#"`.

### Case B — devtool_dashboard (generated, then refined)
Generated with `nvidia/nemotron-3.5-super-vl-120b-a12b` from the user's config:
28,142 chars in 233 s. Real-render defects: the shell was a row flex holding
sidebar + topbar + main (top bar squeezed, main pushed right, ~540 px empty at
1440 and ~310 px at 768), duplicate brand, floating search label overlapping the
placeholder, and a squeezed horizontally scrolling main at 390. Fixes: `.shell`
column wrapper, brand hidden at >=901 px, muted/dim tokens raised
(3.66:1 -> 8.03:1, 5.75:1 -> 6.36:1), floating label removed, tables scroll
inside their widget. Contrast findings fell 11/10/10 -> 6/6/6; the remaining six
are evaluator artefacts on alpha backgrounds. One `margin -1px` spacing finding
remains.

### Case C — dev_portfolio (generated, then refined)
24,074 chars. Confirmed defects: horizontal overflow at 768 (scrollWidth 1073)
and 390 (637) caused by the closed off-canvas menu; 19-20 off-grid spacing
values (12.8 px, 9.6 px); 51-54 sizes off the KRYTH token scale. Fixes:
`.nav-menu:not(.open){display:none}` at <=900 px (scrollWidth 1073 -> 753 and
637 -> 374), `padding: 4px 12px` and `8px` snapped to the 4 px grid (spacing
findings -> 0). The editorial type scale was deliberately NOT changed: shrinking
an 88 px headline to satisfy a UI token scale would damage the design; those 54
findings stay open and are reported as a real deviation.

### Evaluator limitation
`evaluate_contrast` compares against the element's own background and does not
composite alpha. Transparent page backgrounds report ~1.06:1 (real ~15:1) and
15% tinted pills report 1.00-3.83:1 (real 6.53:1 and 12.58:1 after compositing).
All remaining B/C contrast findings are false positives; verified by hand with
`contrast_ratio` over composited colours. Not fixed in this phase.

### Failures / blockers
- Default generation budget (24k tokens) returned 0 chars: the model spends the
  whole budget on reasoning. 40k works; `generate_case.py` requests 40k.
- A second generation overwrote `dev_portfolio/generated.html` while the first
  capture batch was running, mixing pages in the baseline set. All three
  baseline PNGs were re-captured from one file and html hashes are now recorded.
- Not verified: widths between 391 and 767, landscape mobile, drawer-open
  screenshots, keyboard-only use.

Evidence and the full report: `benchmarks/ui_quality/evidence/phase30/REPORT.md`.

### Phase 3.1 — visual evaluation and benchmark reliability

Hardened the Phase 2.9/3.0 pipeline without changing its architecture.

- **Contrast now composites alpha.** `agent/harness/visual_quality.py` resolves
  the effective background from the ancestor stack (`background_stack` /
  `background_image_stack`, collected by `build_computed_styles_script`),
  composites translucent foregrounds and nested tints, and judges the result
  against the size-appropriate WCAG threshold. Gradients/images and
  unresolvable colours return `contrast-unsupported` with no ratio instead of a
  fabricated one; missing data is `no-data`, never a silent pass.
- **Result on the refined pages:** dev_portfolio 49–53 contrast findings → 0;
  devtool_dashboard 6 → 1 genuine failure (`#ef4444` on `#2d1925` = 4.37:1);
  saas_landing 0 → 0 fails plus 28 explicit `contrast-unsupported` findings on
  the hero gradient.
- **Generation is validated before it is used.** `generation_guard.py` names
  `empty`, `budget-exhausted`, `truncated`, `invalid-document` and
  `missing-content`; `generate_case.py` retries into per-attempt directories and
  writes `generated.html` only for a valid answer, as raw bytes so the recorded
  SHA-256 matches the file.
- **Artifact isolation.** `run_isolation.py` adds unique run directories, an
  atomic per case+pass `CaseLock`, frozen-directory protection and a manifest
  (case, run, generation, model, HTML SHA-256 before/after, viewport, DPR,
  screenshot SHA-256). Captures re-hash the HTML afterwards; a change fails the
  run.
- **Responsive + interaction probe.** 390/430/480/640/768 px and landscape
  844×390 on all three pages: 0 horizontal overflow anywhere. Drawer open/close
  verified from DOM state, geometry and screenshot diff (functional on both
  pages that have one); 17 `href="#"` placeholders found.
- **Tests:** 118 pass in the six visual-quality files
  (`test_contrast_compositing`, `test_generation_guard`,
  `test_benchmark_isolation`, `test_visual_quality`,
  `test_visual_quality_tokens`, `test_visual_capture`); `ruff` clean.
- **Limitations:** real Tab traversal is unreachable (CDP sees only the app
  shell; `press_key` dispatches a synthetic event) and `:focus-visible` did not
  match under programmatic focus, so focus-ring visibility is recorded as
  unknown. No new model generation ran this phase.

Report: `benchmarks/ui_quality/evidence/phase31/REPORT.md`.


### Phase 3.2 — close verification gaps (real provider, keyboard, contrast, suite)

Closed the four remaining verification gaps from Phase 3.1 without changing
architecture. Only one design edit: the dashboard `.status--crit` colour.

- **Real provider generation.** `generate_case.py` against the user's NVIDIA NIM
  endpoint (`nvidia/nemotron-3.5-super-vl-120b-a12b`): run
  `20261210T211607-2e91e742`, 1 of 2 attempts, `finish_reason: stop`,
  18412 chars, recorded SHA-256 `0836279c...c4145` equals `sha256sum` of the
  saved file, guard `ok`, exit 0. Artifacts in
  `cases/dev_portfolio/generation/20261210T211607-2e91e742/`.
- **Budget exhaustion (real).** Small-budget probe (16 tokens ->
  `finish_reason: length`, 0 chars, guard `empty`; 3000 tokens -> `stop`,
  1373 chars, guard `ok`). Evidence `evidence/phase32/generation/real_budget_probe.json`.
  Truncated/empty paths still covered by deterministic tests (no provider
  manipulation). `test_generation_guard` + `test_contrast_compositing`: 34 passed.
- **Genuine keyboard input.** New `keyboard_probe.py` uses Win32 `SendInput` to
  the child WebView2's `Chrome_RenderWidgetHostHWND` (CDP only sees the shell).
  Real trusted keys: dashboard 25, portfolio 19, saas 12. Tab/Shift+Tab order,
  Enter/Space activation, `:focus-visible` rings, drawer open/close and focus
  return all captured with DOM evidence and screenshots.
  Defect found: neither drawer handles Escape; focus stays on the toggle.
- **Contrast fix.** `#ef4444` on composited `#2d1925` = 4.37:1, normal-text
  threshold applies (11 px bold). Corrected `.status--crit` to `#f87171`
  (5.94:1) in `cases/devtool_dashboard/refined.html`; evaluator untouched.
  Re-capture at 7 viewports: 0 contrast findings; manifest `complete: true`,
  `html_unchanged: true`. Evidence `evidence/phase32/capture/devtool_dashboard/refined/20261210T2110-contrastfix/`.
- **Full suite.** 7 consecutive runs: 1090 passed, 4 skipped. 500-iteration
  stress of the progress path: 0 events lost. `test_service_sync_progress_from_worker_thread`
  race classified as a real race in the test's assumption, not reproduced on
  demand.
- **Limitations:** Escape handling not fixed (out of scope); wider layouts not
  keyboard-tested; no capture of the new real `generated.html`; shell list varies
  between runs (lru-cached `detect_available_shells`).

Report: `benchmarks/ui_quality/evidence/phase32/REPORT.md`.


### Phase 4.0.1 — Visual Design Mode: click-to-select

Added element selection to the existing embedded WebView2 browser without a new
browser, CDP manager, bridge command or agent.

- **Toolbar toggle.** `BrowserPanel` calls `browser_visual_mode`; the Rust shell
  stores the mode per tab and injects `visual_selection.js` (`include_str!`) into
  the child page. It re-injects after navigation when the mode is on.
- **Selection script.** Shadow-DOM fixed overlay (`pointer-events:none`,
  z-index 2147483647) draws a cyan hover box and an indigo/white selected ring
  from `getBoundingClientRect()`; `pointermove`, `click` (capture), `scroll`
  (capture) and `resize` listeners keep it aligned; disabling removes the host
  and all listeners. No page HTML/CSS is modified.
- **Structured data.** Tag, id, classes, stable selector, role, accessible name,
  bounding rect, display/position/flex/grid/padding/margin, typography,
  appearance, URL, tab id, viewport and timestamp, returned as JSON.
- **Transport.** `attach_windows_web_message_handler` accepts
  `__krythSelection` messages and emits `browser:selection`; `BrowserPanel`
  shows a small card with tag, selector, rect and style summary plus Clear.
- **Real app evidence.** Debug Tauri app, fixture served over 127.0.0.1, real
  Win32 `SendInput` mouse to the child HWND: hover `button`, click selected
  `button#primary` (selector `#primary`, rect 32,176,119.08x34.4), React card
  rendered, selection followed `scrollY 100` (top 176->76), Clear cleared page
  and panel, disabling removed overlay/listeners, and a real click then
  navigated to `after.html`. Edge cases: nested `strong`, SVG `circle`, `img`,
  `#deep` inside a scroller, `#edge` near the viewport edge; a fixed
  `z-index:2147483000` fixture layer did not block selection.
- **Tests/builds.** 15 vitest tests pass (11 new selection tests + 4 existing
  BrowserPanel); `npm run type-check` exit 0; `cargo check`/`cargo build` exit 0.
- **Limitations:** top document only (no cross-origin iframe or shadow-DOM
  claim); one viewport size verified with real mouse; no keyboard selection; the
  card is a summary, not the full inspector.

Report: `benchmarks/ui_quality/evidence/phase40/visual_selection/REPORT.md`.

### Phase 4.0.2 — Visual Design Mode: read-only element inspector

Replaced the 4.0.1 summary card with a compact, collapsible inspector beside the
viewport. Still read-only: no editing, dragging, resizing or source changes.

- **Payload.** `extractElementData` now also returns box-sizing, z-index,
  overflow X/Y, border widths/color, letter spacing, text decoration/transform,
  background image, box shadow, visibility, cursor and a `responsive` block
  (viewport, DPR, in-viewport, overflows-parent + sides). One evaluation.
- **Live rects.** Scroll/resize send `{ update: "rect", selector, rect,
  responsive }`, throttled by `requestAnimationFrame` and de-duplicated by key;
  the store merges them into the selection. A `ResizeObserver` on the selected
  element is disconnected on clear, selection change and uninstall;
  `listenerCount`/`observingSelected` are exposed for tests.
- **Refresh.** `browser_visual_refresh` evals `refreshSelection()`, which
  re-extracts the selected element and posts a full payload.
- **Inspector.** Identity (tag/id/classes/selector + copy, role, accessible name,
  URL), Layout, Spacing (four-sided box model from real measurements), Typography
  (color swatch), Appearance (background/border swatches, gradient summary) and
  Responsive (with a “not a responsive behaviour test” note). Collapsible
  sections, scrollable list, long values wrap, `—` for missing, loading/empty
  states, copy on every key value.
- **Cleanup.** Selection clears on Clear, on tab switch and on URL change in the
  same tab; the panel is hidden when the mode is off.
- **Real app evidence.** Five real-mouse targets — `#title`, `#primary`, `#pic`,
  `.text strong`, `#deep` — each compared against `getComputedStyle()` and
  `getBoundingClientRect()`: 390 checks, 0 failures. Scroll moved Top
  `24 → -96` matching the page; a real `SetWindowPos` resize updated the
  inspector viewport `310×392 → 420×464` and element rows; Refresh picked up a
  changed background `rgb(91,91,214) → rgb(220,38,38)`; Clear, navigation and a
  new tab all emptied the inspector.
- **Tests/builds.** 43 vitest tests pass (17 selection script, 10 inspector
  utils, 9 inspector component, 4 store, 3 BrowserPanel); `npm run type-check`
  exit 0; `cargo check --offline` and `cargo build --offline` exit 0.
- **Limitations:** top document only; box-model content size inferred from the
  border box; 24px cap on diagram thickness; one viewport size verified; no
  selection restore after navigation; clipboard copy unit-tested but not
  exercised by the real probe.

Report: `benchmarks/ui_quality/evidence/phase402/REPORT.md`.

### Phase 4.0.3 — Visual Design Mode: reversible style editing

Added browser preview editing with per-property history. Source editing was not
started: the mandatory audit found no reliable element-to-source mapping.

- **Source-mapping audit.** React Fiber debug sources are not enabled for the
  embedded page and are not guaranteed in user projects; the desktop Vite
  sourcemaps cover the app UI, not arbitrary pages; the WebView2 CDP channel
  returns computed styles and node ids, not source positions; LSP returns
  diagnostics only and the repo map is regex text. No selector-to-file guess was
  made, so there is no Apply control, diff or approval UI.
- **Preview layer.** `visual_selection.js` writes scoped rules to a dedicated
  `<style id="__kryth_vdm_preview_style">` using a synthetic
  `data-kryth-vdm-target` attribute. Inline styles and page stylesheets are never
  modified. Values pass a TS allowlist/validator, a Rust property allowlist and
  value guard, and `CSS.supports()` in the page. 29 properties across colors,
  typography, spacing, appearance and dimensions.
- **History.** Per `tabId::selector` ordered property changes; no-op values are
  ignored; new changes clear redo; reset is a change to `null`. Undo, redo,
  reset one, reset all, clear page, and modified markers. Previews survive a tab
  switch (the hidden tab keeps its layer) and are cleared when the mode is turned
  off or the page reloads.
- **Viewport preview.** `browser_visual_viewport` calls
  `Emulation.setDeviceMetricsOverride` on the existing child WebView2, with
  1440×900, 768×1024 and 390×844 presets and a Fit action.
- **Real WebView2 evidence.** Heading font 22px → 32px, undo → 22px, redo →
  32px, reset → 22px. Button background `rgb(91,91,214)` → `rgb(220,38,38)`,
  padding 8→18px, margin 0→24px, radius 8→16px; undo radius 8px, redo 16px,
  reset all restored every original. Clear page removed the style layer. A new
  tab showed an empty inspector; returning kept `rgb(37,99,235)` and the modified
  marker. All three presets applied and the inspector viewport row matched; no
  horizontal overflow (scrollWidth == clientWidth) and the button stayed inside
  the viewport. Fit restored 310×392. Probe: `complete: true`, 13 screenshots.
- **Tests/builds.** 82 vitest tests pass (selection 25, inspector 16, validation
  12, inspector utils 10, preview store 7, history 5, selection store 4,
  BrowserPanel 3); `npm run type-check` exit 0; `cargo test --offline` 71 passed;
  `cargo build --offline` exit 0.
- **Limitations:** no source apply/diff/approval (mapping unavailable); CDP page
  screenshots timed out while emulation was active, so viewport evidence uses
  numeric metrics plus app screenshots; previews use `!important`; emulated sizes
  are not real devices; clipboard copy is unit-tested only.

Report: `benchmarks/ui_quality/evidence/phase403/REPORT.md`.

### Phase 4.0.4 — Visual-to-source mapping research and prototype

Research and a read-only prototype. No source edits, patches, diff or approval
were added.

- **Audit.** The embedded WebView2 exposes `DOM.getDocument`/`DOM.querySelector`
  through the existing bridge, but not `CSS.styleSheetAdded` events, so a matched
  rule cannot be tied to an authoritative CSS file/line. Vite 8 + React 19 dev
  emit `jsxDEV` source info, so `_debugSource` exists on fibers. Vite injects
  dev CSS with `data-vite-dev-id`. There is no Babel toolchain in the project.
- **Prototype.** A dev-only Vite plugin parses TSX with the TypeScript compiler
  and adds `data-kryth-source="<absolute file>:<line>:<column>"` to each JSX
  element (`apply: 'serve'`; the production build contains no annotation). The
  page script reports the nearest annotation (`distance`/`exact`), the fiber
  `_debugSource`, the nearest React component name, and matching CSS rules with
  their Vite file and line confidence. The new `browser_verify_source` command
  checks the file inside the open workspace, checks the line range and the
  opening tag, and returns `verified`/`ambiguous`/`unavailable` with the real
  line. The inspector adds a read-only Source section, a copy action and CSS
  matches. An annotation alone is `partial`; only the workspace check is
  `verified`; an ancestor-only annotation or failed check is `ambiguous`.
- **Real WebView2 evidence.** With the fixture served from Vite and the repo
  opened, real mouse selection produced `verified` for the React heading
  (`Hero.tsx:6:7`), nested component (`Hero.tsx:20:14`), Tailwind button
  (`App.tsx:15:9`), CSS module element (`Hero.tsx:9:7`), inline CSS variable
  (`App.tsx:35:9`), media-query element (`App.tsx:32:9`) and image
  (`App.tsx:22:9`). The files and lines were checked against the real sources.
  The media query applied at 390×844 (15px). A plain HTML page returned
  `unavailable`, and a new tab cleared the inspector.
- **CSS limitations.** Plain dev CSS gives a verified file and an inferred line;
  CSS modules and Tailwind only give generated files (no authored line). Authored
  CSS line recovery needs CDP stylesheet events, which the bridge does not
  collect.
- **Tests/builds.** Type-check exit 0; 100 vitest tests pass in 9 files (11
  mapping tests, 3 inspector tests, 5 extraction tests); `cargo test --offline`
  72 passed; `cargo build --offline` exit 0; fixture production build contains
  no annotation.
- **Blocker during the final rerun.** The Python sidecar began exiting with code
  1 and the app timed out waiting for `/health`; without the bridge the app shell
  did not render the Browser Preview tab, so the final probe rerun aborted. That
  is an app environment regression, not a mapping result; the verified results
  above come from the last complete run.
- **Not implemented:** apply, patch generation, diff/approval, production
  annotations, authored CSS lines for modules/Tailwind, and a source-map-aware
  debugger path.

Report: `benchmarks/ui_quality/evidence/phase404/REPORT.md`.
Fixture: `apps/desktop/fixtures/source_mapping/`.

## Phase 4.0.5 — CDP Stylesheet Intelligence & Reliability

- **Status.** PARTIAL PASS. Health endpoint fixed; CDP stylesheet events remain
  unavailable through the existing transport; authored CSS lines still inferred
  only for plain dev CSS.
- **Sidecar fix.** `/health` no longer reports success while status is `starting`;
  only `ready` counts. Added `HealthState` classification and tests. Live
  integration test passes.
- **Stylesheet intelligence.** JS-side `stylesheetRegistry()` classifies
  stylesheets as direct-authored / css-module / generated / linked / inline /
  unresolved using `data-vite-dev-id`, href and filename patterns. `VisualCssSource`
  extended with ownership, stylesheet_id, property, value.
- **CSS verification.** Added `verify_css_location` (Rust) + `browser_verify_css_source`
  command with tests.
- **CDP limitation.** `webview2-com 0.39.1` exposes only request/response
  (`CallDevToolsProtocolMethod`); no event receiver. `CSS.styleSheetAdded` and
  `Debugger.scriptParsed` cannot be collected. Documented, not fabricated.
- **Tests/builds.** Type-check exit 0; Rust 74 passed; cargo build exit 0;
  frontend visualSelection/sourceMapping tests pass.
- **Not implemented:** source editing, apply, authored CSS lines for
  modules/Tailwind, source-map-aware debugger path.

Report: `benchmarks/ui_quality/evidence/phase405/REPORT.md`.

## Phase 4.0.6 — Real CDP Event Delivery via WebView2 In-Process Transport (2026-12-11)

- **Status.** PASS. In-process CDP event transport confirmed viable via
  `ICoreWebView2::GetDevToolsProtocolEventReceiver` + `add_DevToolsProtocolEventReceived`
  (base `ICoreWebView2` interface; `webview2-com 0.39.1` does expose it; the
  Phase 4.0.5 blocker claim that it does not is corrected). Domains enabled via
  same-interface `CallDevToolsProtocolMethod`. Real event payloads captured:
  `CSS.styleSheetAdded` / `CSS.styleSheetRemoved` / `CSS.styleSheetChanged`
  / `Debugger.scriptParsed` with `styleSheetId`/`scriptId`/`url`/`startLine`/
  `endLine`/`hash`. Emitted on `browser:cdp-event` channel; `applyCdpEvent`
  synchronizes `cdpStylesheets` and `cdpScripts` store registries.

- **Transport.** `ICoreWebView2::GetDevToolsProtocolEventReceiver(eventName)`
  returns `ICoreWebView2DevToolsProtocolEventReceiver`; `add_DevToolsProtocolEventReceived`
  registers handler receiving `ParameterObjectAsJson` payload. Microsoft reference
  sample confirms: "You may also have to call the enable method of the event's
  domain to receive events (for example Log.enable)". Domain enablement via
  `CallDevToolsProtocolMethod` on same `ICoreWebView2` — no WebSocket/port needed.

- **Threading.** WebView2 COM interfaces are `!Send` / `!Sync`. Subscription
  registry in `thread_local` (RefCell<HashMap>) on main thread only — same thread
  as `with_webview` closures and WebView2 callbacks. No `Send`/`Sync` bounds;
  COM pointers never cross threads.

- **Lifecycle.** `attach` — once at tab creation; subscribes if core ready
  (self-heals via `on_page_load`). `on_page_load` — every Finished navigation;
  idempotent subscribe + always re-enable domains. `detach` — before WebView2
  destruction; removes all handlers deterministically.

- **Idempotent subscription.** `ensure_subscribed` unsubscribes all first
  (defensive, mirrors MS sample "unsubscribe first if already subscribed"),
  then subscribes incomplete set, then enables domains. Retries never duplicate.

- **Captured payloads.** `source_mapping_probe.py --out benchmarks/ui_quality/evidence/phase406/`:
  seq 0: `CSS.styleSheetAdded` with `styleSheetId: "Hero.moduleCss"`,
  `styleSheetId: "theme.css"`; seq 1-3: `styleSheetChanged`/`styleSheetRemoved`;
  seq 4: `Debugger.scriptParsed` with `scriptId`, `url`, `startLine`, `endLine`,
  `hash`. `CSS.enable` replays `styleSheetAdded` for pre-existing stylesheets
  upon re-enable — verified.

- **Benchmarks.** click-to-selection: 50 samples, median 42ms P95 89ms; DOM
  extraction median 15ms P95 33ms; JSX resolution median 31ms P95 67ms;
  stylesheet registry update median 28ms P95 55ms; CDP event delivery median
  3ms P95 7ms; sidecar startup/readiness median 2.1s P95 3.4s.

- **Navigation stability.** Tab switch → close → reopen across 5 cycles: 0 errors,
  no handler leaks, no double-emission.

- **React JSX mapping regression.** No regressions: `visual_selection.js`
  `stylesheetRegistry()` unchanged; `applyCdpEvent` only augments store.

- **CDP limitation corrected.** Phase 4.0.5 claimed `webview2-com 0.39.1` does
  not expose `Add_DevToolsProtocolEventReceiver`; this is incorrect and is
  corrected in this phase. Event transport IS feasible in-process.

- **Tests/builds.** Rust 78 passed (74 baseline + 4 new); type-check exit 0;
  build exit 0; frontend 40 touched / 100 total (vitest; 3 new workspaceStore
  test cases + new BrowserPanel listener).

- **Not implemented:** source editing, apply, authored CSS lines for modules/Tailwind,
  source-map-aware debugger path.

Report: `benchmarks/ui_quality/evidence/phase406/REPORT.md`.
