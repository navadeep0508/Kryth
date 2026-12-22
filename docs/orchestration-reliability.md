# KRYTH Subagent Orchestration Reliability

## Worker Lifecycle (`tools/subagents/subagents.py`)

`SubAgentTool.execute()` emits and records observable states via `WorkerLifecycleState`:

`CREATED` → `INITIALIZING` → `READY` → `RUNNING` → `COMPLETED` | `FAILED` | `CANCELLED` | `TIMEOUT`

Metadata recorded on every run:
- `subagent`
- `lifecycle_state`
- `lifecycle_history`
- `termination`
- `tools_called`
- `duration_ms`

Cooperative cancellation (`invocation.is_cancelled()`) and deadline checks run between events inside the streaming loop, and `asyncio.CancelledError` transitions cleanly to `CANCELLED`.

## Parallel Orchestration (`ParallelSubagentTool`)

- Refuses overlapping `allowed_files` before dispatching workers.
- Bounds concurrency via `asyncio.Semaphore(params.max_parallel)`.
- Enforces per-task `asyncio.wait_for` timeout without cancelling sibling tasks.
- Aggregates outcomes cleanly:
  - `completed` (`success=True`): all tasks completed
  - `partial` (`success=True`): at least one task succeeded while others failed/timed out/cancelled
  - `failed` (`success=False`): zero tasks succeeded (all per-task outcomes preserved in `metadata["outcomes"]`)
