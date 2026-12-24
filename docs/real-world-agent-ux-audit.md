# KRYTH Real-World Agent UX Audit (Backend-Connected)

**Scope:** Live `kryth-bridge` WebSocket runtime (`protocol: "1.0"`, provider `nvidia`, model `nvidia/nemotron-3.5-super-vl-120b-a12b`) + `apps/desktop/src/services/krythStore.ts`, `krythClient.ts`, `KrythExecutionView.tsx`, `KrythComposer.tsx`, and `KrythToolCard.tsx`.

---

## 1. Live Backend & Event Stream Observations

During real-world WebSocket execution against `kryth-bridge`:
- `session_ready` delivers `session_id`, `cwd`, `workspace_name`, `git_branch`, `model`, `provider`, `execution_mode`, `approval_policy`, `context_window`, `plan`, and `seq`.
- `agent_start` fires with `{ message, turn }`, followed by `context_budget`, `reasoning_delta` chunks, `reasoning_complete` (`{ content, duration_ms }`), `cycle_activity`, `tool_call_start`, `tool_call_complete`, `text_delta` chunks, `text_complete`, `assistant_final`, and `agent_end`.
- `tool_call_complete` includes `call_id`, `name`, `tool_kind`, `success`, `output`, `error`, `diff`, `exit_code`, `execution_status`, `action_executed`, `state_changed`, `verification`, and `metadata` (which contains `duration_ms`, `execution_id`, `started_at`, `completed_at`, `total_lines`, `shown_start`, `shown_end`).
- `agent_end` includes `response`, `usage` (`prompt_tokens`, `completion_tokens`, `total_tokens`, `cached_tokens`, `reasoning_tokens`), `execution_status`, `task_checkpoint`, `interruption_type`, `interruption_reason`, and `summary` (`completed`, `interrupted`, `files_inspected`, `files_modified`, `tests_passed`).

---

## 2. Critical & High-Impact Findings

### A. Streaming & State Synchronization
1. **`text_complete` prematurely sets `agentRunning: false` (`krythStore.ts:734-744`)**
   - In multi-turn tool loops, `text_complete` fires at the end of an intermediate text block before `agent_end`. Setting `agentRunning: false` on `text_complete` causes the Stop/Send button and phase indicator to flicker back to idle mid-run.
   - **Fix:** Only clear `agentRunning` on `agent_end`, `agent_error`, `error`, or `turn_complete`.
2. **Auto-scroll fights the user (`KrythExecutionView.tsx:791-796`)**
   - `el.scrollTop = el.scrollHeight` runs unconditionally on every `text_delta` / `reasoning_delta`, snapping the viewport back to the bottom if the user scrolls up to inspect earlier code or tool output.
   - **Fix:** Track `isNearBottom` (`scrollHeight - scrollTop - clientHeight < 96`) and only auto-scroll when anchored near the bottom; show a subtle `"Jump to latest"` button when scrolled up during streaming.
3. **`restartNativeBridge` silently succeeds outside Tauri (`krythClient.ts:535-536`)**
   - Previously returned `undefined` outside Tauri, causing `krythStore.restartBridge()` to set `connected: true` even when no WebSocket connection existed. (Fixed in `krythClient.ts` to call `this.connect({ cwd })` and read `?port=&token=` when present.)

### B. Tool Execution & Event Normalization
4. **`durationMs` dropped on `tool_call_complete` (`krythStore.ts:854`)**
   - Live `kryth-bridge` emits `metadata.duration_ms` (e.g. `5`), while `tc.duration_ms` is `undefined`. `krythStore.ts` read only `tc.duration_ms ?? null`, so tool rows never showed real execution durations.
   - **Fix:** Normalize `durationMs` from `tc.duration_ms ?? nextMeta.duration_ms ?? null`.
5. **Duplicate `tool_call_start` protection missing**
   - Reconnects or replayed frames can emit duplicate `call_id` entries if `toolCalls` appends unconditionally (`[...msg.toolCalls, item]`).
   - **Fix:** Deduplicate by `callId` on `tool_call_start` (upsert instead of append).
6. **Raw JSON argument dumps in expanded tool details (`KrythExecutionView.tsx:481-485`)**
   - Expanding a tool row always dumps raw `JSON.stringify(args, null, 2)` above the output even for simple single-path reads or commands.
   - **Fix:** Format key parameters cleanly (path/line range, command, pattern, URL) and keep raw JSON behind a secondary toggle or omit redundant single-field JSON.

### C. Information Architecture (Plans, TODOs, File Changes, Summaries)
7. **Plan / TODOs buried inside Composer summary bar**
   - `planSteps` is only visible inside a small collapsible row inside `KrythComposer`, not as a first-class, unified inline plan block in the execution workspace.
   - **Fix:** Render a compact, collapsible `KrythPlanCard` in Layer 3 (Task-level overview) showing `Implementation plan · X/Y completed` with real step statuses (`pending`, `in_progress`, `completed`, `failed`, `cancelled`).
8. **File changes & diffs lack grouped inline summary**
   - `changedFiles` is only surfaced as right-panel tabs or a tiny line inside the composer summary row.
   - **Fix:** Render a compact `KrythFileChangesCard` (`Changed N files · +A / -D`) with per-file `Modified / Created / Deleted` badges, expandable inline diff preview, and one-click `Open diff` in the right panel.
9. **`agent_end` summary & token/verification metadata discarded (`krythStore.ts:892-909`)**
   - `krythStore.ts` drops `summary`, `execution_status`, `usage`, and `interruption_reason` from `agent_end`.
   - **Fix:** Store `lastRunSummary` on `KrythState` and render a concise completion footer (`Completed · N files inspected · M files modified · Tests passed/failed`) when a turn finishes.

### D. Error Handling & Recovery
10. **Generic error banners & unmasked internal tags**
    - Some tool or model errors surface raw strings or stack fragments; recovery actions (Retry / Open Settings) are missing inline.
    - **Fix:** Present concise, actionable error messages with safe copy-details toggle and recovery actions where applicable, never exposing credentials or tokens.
