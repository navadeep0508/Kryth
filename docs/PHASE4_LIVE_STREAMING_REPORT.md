# KRYTH Phase 4 — Live Streaming & Dynamic Terminal Experience Report

## 1. Root Cause Analysis

Tracing `Python Agent Runtime → Event Emitter → Bridge → Transport → TypeScript State → React Components → OpenTUI Renderer` identified the exact sources of static/non-live behavior:

1. **Does the model provider actually return incremental chunks?**
   - **Yes.** `client/llm_client.py` (`chat_completion(..., stream=True)` → `_stream_response`) passes `stream=True` and `stream_options={"include_usage": True}` and yields `StreamEvent(StreamEventType.TEXT_DELTA, ...)` and `StreamEvent(StreamEventType.REASONING_DELTA, ...)` immediately per chunk.
2. **Does the Python runtime emit them immediately?**
   - **Yes for text/reasoning; partially for tool progress.** `agent/agent.py` yields `AgentEvent.text_delta(content)` and `AgentEvent.reasoning_delta(...)` immediately. However, `tools/core/shells.py` passed `progress_callback=None` to `self._pump(process.stderr, ...)` (so stderr never streamed incrementally) and omitted the progress callback on final `decoder.decode(b"", final=True)` tail bytes.
3. **Does the bridge forward them immediately?**
   - **Yes for agent events; thread-safety gap for sync progress.** `kryth/bridge/service.py` emits `text_delta` immediately and `StdioBridgeServer._write_event` in `kryth/bridge/server.py` writes and flushes `sys.stdout` per event. However, `sync_progress` in `KrythService._open_agent` called `self._progress_queue.put_nowait(...)` directly even when invoked from worker threads (e.g. `_execute_windows_fallback` via `asyncio.to_thread`), which does not wake the asyncio event loop.
4. **Does the TypeScript client receive them incrementally?**
   - **Yes.** `tui/src/bridge/client.ts` parses NDJSON lines on each `stdout` `"data"` chunk (`setEncoding("utf8")`) and dispatches events immediately.
5. **Does React update while the stream is active?**
   - **Yes for text deltas, with lifecycle gaps.** `tui/src/state/reducer.ts` appends `text_delta` chunks immediately, but:
     - `tool_call_start` cleared `activeStreamingAssistantId` without setting `streaming: false` on the active assistant entry.
     - `AppState` lacked `activityPhase`, `turnStartedAt`, and `turnCompletedDurationMs` for live lifecycle and elapsed timers.
6. **Does OpenTUI render those updates immediately?**
   - **Partially.** `<markdown streaming={entry.streaming} ... />` renders incrementally, but `StatusBar.tsx`, `ConversationView.tsx`, and `ToolCallItem.tsx` rendered **static** `GLYPHS.running` characters (`◐` / `*`) with no animation scheduler, hid the live activity row during `agentState === "responding"`, and returned `""` from `formatToolDuration` while tools were running. Additionally, `ReadToolView`, `EditToolView`, `BrowserToolView`, `SearchToolView`, and `ResearchToolView` did not surface live running states or `progressLines`.

## 2. Files Changed

- `tools/core/shells.py` — stream `stderr` through `progress_callback` in `execute()` and flush decoder `tail` to `callback` in `_pump()`.
- `kryth/bridge/service.py` — make `sync_progress` thread-safe via `loop.call_soon_threadsafe(...)` when called off the event loop thread.
- `tui/src/theme/monochrome.ts` — add `REDUCED_MOTION` detection and `SPINNER_FRAMES` (Unicode quadrants + ASCII `| / - \`).
- `tui/src/state/animation.ts` — pure `getSpinnerGlyph` and `formatElapsedMs` helpers (`DEFAULT_SPINNER_FPS = 8`).
- `tui/src/components/LiveIndicators.tsx` — leaf-level `LiveSpinner` and `LiveElapsedTimer` using OpenTUI's `useAnimationTick(fps, ...)` (passes `fps = undefined` when inactive for zero idle CPU and automatic `useEffect` cleanup).
- `tui/src/protocol/types.ts` — add `ActivityPhaseValue` (`idle`, `thinking`, `streaming`, `tool_running`, `waiting_approval`, `resuming`, `completed`, `failed`, `interrupted`, `cancelled`).
- `tui/src/state/reducer.ts` — track `activityPhase`, `turnStartedAt`, `turnCompletedDurationMs`, and `turn_summary.duration_ms`; close `streaming: false` on `tool_call_start` / `agent_end` / `agent_error`; handle concurrent running tools; preserve received streamed text on interruption/error/empty `text_complete`.
- `tui/src/components/StatusBar.tsx` — render `LiveSpinner` when `thinking`, `responding`, or `running`.
- `tui/src/components/ConversationView.tsx` — render `LiveSpinner` + `activityDescription` + `LiveElapsedTimer` for all active states (including `responding`), and show `COMPLETED in X.Xs` on `turn_summary`.
- `tui/src/App.tsx` — pass `turnStartedAt={state.turnStartedAt}` to `ConversationView`.
- `tui/src/components/tools/ToolCallItem.tsx` — render `LiveSpinner` and `LiveElapsedTimer` while `tool.status === "running"`.
- `tui/src/components/tools/ReadToolView.tsx`, `EditToolView.tsx`, `TerminalToolView.tsx`, `BrowserToolView.tsx`, `SearchToolView.tsx`, `ResearchToolView.tsx` — display live running labels and `tool.progressLines` while executing.
- `tui/tests/phase4_streaming.test.tsx` — Phase 4 regression tests for incremental streaming, lifecycle transitions, interruption/error text preservation, concurrent tools, session switching, and spinner/timer helpers.
- `tests/test_phase4_streaming_bridge.py` — Python tests for thread-safe `KrythService` progress enqueueing and `ShellAdapter` stderr streaming.

## 3. Verification & Test Results

| Check | Result | Notes |
| --- | --- | --- |
| TUI TypeScript (`.\node_modules\.bin\tsc.exe --noEmit` in `tui/`) | **PASS** | Exit code 0 after all Phase 4 edits and tests. |
| Phase 4 & bridge Python tests (`rtk python -m pytest tests/test_phase4_streaming_bridge.py tests/test_desktop_bridge_contract.py -q --tb=short`) | **PASS** | 3 passed in 6.35s. |
| CLI & Bridge metadata (`main.py --help`, `kryth.bridge --describe`) | **PASS** | Exited 0; protocol 1.0 metadata intact. |
| `git diff --check` on Phase 4 paths (`kryth/ tools/ tui/ tests/test_phase4_streaming_bridge.py`) | **PASS** | No whitespace errors in Phase 4 changes (pre-existing `.agents/skills/run-tests/SKILL.md:15` trailing whitespace untouched). |
| Bun TUI tests & 5-iteration streaming benchmarks (`bun test`) | **NOT RUN** | `bun` is not installed/on `PATH` in this environment. |
| Full Python suite (`rtk python -m pytest -q --tb=short`) | **NOT COMPLETED** | Stalled at `............` in this sandboxed environment; targeted Phase 4 + contract tests passed. |
| Live Windows terminal verification | **UNVERIFIED** | No interactive Windows Terminal / `wt.exe` session available here. |

## 4. Acceptance Status

`PARTIAL — STREAMING OR ANIMATION WORK REMAINS`

All Phase 4 source changes, Python bridge/shell streaming fixes, centralized OpenTUI `useAnimationTick` spinner/timer architecture, activity lifecycle state machine, live tool views, and regression tests are implemented and typecheck/pass targeted Python tests. Final sign-off requires running `bun test` (including `tui/tests/phase4_streaming.test.tsx` and the 5-iteration streaming benchmark), the full Python suite, and live interactive terminal verification once `bun` and a Windows Terminal host are available.
