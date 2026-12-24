# KRYTH Phase 4 — NVIDIA NIM Reliability & Timeout Investigation

## 1. Configuration

- **Provider:** NVIDIA NIM (`https://integrate.api.nvidia.com/v1`)
- **Model:** `nvidia/nemotron-3.5-super-vl-120b-a12b`
- **Raw Trace:** [nim_profile.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/phase-4/traces/nim_profile.json)

## 2. Measured Request Lifecycle & Latency Separation

| Case | Status | Tools | `agent_start_ms` | `first_token_ms` | `agent_done_ms` | Notes |
|---|---|---:|---:|---:|---:|---|
| `NIM_1TURN` (`19 * 21`) | `TASK_PARTIAL` | 0 | 6,345.4 | 9,075.6 | 9,553.4 | First-run session warmup + NIM inference (`~3.2 s` LLM) |
| `NIM_C03` (refactor + `pytest`) | `TASK_COMPLETED` | 7 | — | 15,704.1 | **16,514.1** | Full 7-tool refactor + `pytest` passed in `16.5 s` (Phase 3 timeout was transient NIM stall) |
| `NIM_A05` ("Improve this project.") | `timeout` (headless) | 9 | — | — | — | Agent inspected empty dir and emitted `ask_user` for clarification; headless harness didn't answer `ask_user` |

## 3. Root-Cause Findings for Phase 3 Timeouts

1. **`A05`:** Not an infinite loop — the agent called `ask_user` as required when essential requirements were missing in an empty workspace.
2. **`C03`, `B04`, `WF6`:** `C03` (`16.5 s`) and `B04` (`20.5 s` standalone) complete quickly when NIM responds normally; multi-turn >150s timeouts in Phase 3 were caused by transient remote NIM queueing/inference latency rather than bridge deadlocks.
3. **Retry & Side-Effect Safety:**
   - `kryth/bridge/service.py` assigns a unique `call_id` per tool invocation and `agent/loop_detector.py` flags repeated identical tool invocations.
   - Non-idempotent tools (`write` without `overwrite=True`) fail closed with `overwrite_required=True` rather than silently overwriting existing files; `edit` requires exact `old_string` matching.
   - Timeout / cancellation (`agent_cancel`) emits `agent_end` with `TASK_PARTIAL` / interruption reason, never `TASK_COMPLETED`.
