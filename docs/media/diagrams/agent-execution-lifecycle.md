# Agent Execution Lifecycle

```mermaid
sequenceDiagram
    participant U as User
    participant UI as Desktop UI
    participant WS as Python Bridge
    participant A as Agent Loop
    participant T as Tool Recovery Layer
    participant R as Right Panel (WebView2/Preview)

    U->>UI: Submit task prompt
    UI->>WS: Dispatch task over WebSocket
    WS->>A: Start reasoning & planning
    A-->>UI: Stream tokens & status updates
    A->>T: Invoke validated tool
    T-->>UI: Emit compact tool row (running)
    alt Verification succeeds
        T-->>A: Return verified result
        T-->>UI: Completed (green check)
    else Failure or duplicate call
        T-->>A: Classify error / RETRY_BLOCKED
        T-->>UI: Red error row + collapsed Loop Breaker pill
    end
    opt Browser or preview action starts
        WS-->>UI: Context event
        UI->>R: Auto-open right panel (unless manually dismissed)
    end
    A-->>UI: Final grounded response
```
