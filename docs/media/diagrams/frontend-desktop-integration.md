# Frontend & Desktop Integration

```mermaid
flowchart LR
    APP["KrythApp.tsx\n(Light-mode shell)"]
    RAIL["KrythNavRail.tsx\n(Tasks, Search, Settings)"]
    HOME["KrythHomeScreen.tsx\n(What should we build?)"]
    EXEC["KrythExecutionView.tsx\n(Timeline + Context Right Panel)"]
    MGMT["KrythManagementViews.tsx\n(Skills, MCP, Memory, Checkpoints)"]
    SET["KrythSettingsView.tsx\n(General, Workspace, Models, Agent)"]
    STORE["krythStore.ts\n(Zustand session & tool state)"]
    BRW["KrythManagedBrowser.tsx\n(WebView2 chrome + Ask KRYTH)"]
    TERM["KrythTerminalView.tsx\n(xterm.js + ConPTY)"]

    APP --> RAIL
    APP --> HOME
    APP --> EXEC
    APP --> MGMT
    APP --> SET
    APP --- STORE
    EXEC -->|Auto-open on browser/preview| BRW
    EXEC --> TERM
```

- The right panel starts **closed** on plain chat and opens automatically when a browser task, preview, diff, or artifact activates.
- Manual close sets a dismissal flag so minor updates do not force the panel back open until a deliberate new trigger occurs.
