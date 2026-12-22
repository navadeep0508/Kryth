# Tool Execution & Recovery Lifecycle

```mermaid
flowchart TD
    REQ["Agent Requests Tool"] --> VAL["Validate Schema & Normalize Args"]
    VAL --> CTX["Capture Execution Context\n(cwd, shell, resource IDs)"]
    CTX --> FP["Compute Invocation Fingerprint\n(secrets redacted)"]
    FP --> DUP{"Identical recent failure?"}
    DUP -- Yes --> BLK["Return RETRY_BLOCKED\n(preserve original error)"]
    DUP -- No --> EXEC["Execute Tool in Correct Shell/Runtime"]
    EXEC --> POST{"Postcondition Verified?"}
    POST -- Yes --> OK["Return Verified Result"]
    POST -- No --> CLS["Classify Failure\n(path, shell, timeout, permission, missing dep)"]
    CLS --> SAFE{"Safe to Recover?"}
    SAFE -- No --> FAIL["Return Actionable Error\n(never green checkmark)"]
    SAFE -- Yes --> COR["Adjust Strategy / Args\n(Loop Breaker pill)"]
    COR --> EXEC
```

- Implemented in the centralized Python recovery layer (`tools/core/error_recovery.py`, `tools/core/shells.py`, `tools/registry.py`).
- Successful read-only operations are allowed to repeat; unrelated tools are never blocked by another tool's failure.
