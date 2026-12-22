# Agent Workflow & Execution Lifecycle

```mermaid
flowchart TD
    REQ["User Prompt"] --> PLAN["Agent Loop / Planning"]
    PLAN --> INV["ToolRegistry.invoke()"]
    INV --> VAL["Schema Validation & Workspace Boundary"]
    VAL --> DUP{"Identical Prior Failure?"}
    DUP -->|Yes| BLK["Return RETRY_BLOCKED\n(Preserves Original Error)"]
    DUP -->|No| EXEC["Execute Tool + Timeout Guard"]
    EXEC --> OK{"Succeeded?"}
    OK -->|Yes| VER["Verify Postcondition & Clear Failure Key"]
    OK -->|No| CLS["Classify Failure (ErrorRecoveryEngine)"]
    CLS --> REC["Record Fingerprint & Recovery Guidance"]
```

## Subagent Lifecycle
`CREATED` → `INITIALIZING` → `READY` → `RUNNING` → `COMPLETED` | `FAILED` | `CANCELLED` | `TIMEOUT`
- `parallel_subagents` enforces bounded concurrency, refuses overlapping `allowed_files`, and preserves partial successes even if a sibling worker fails.
