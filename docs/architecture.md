# KRYTH Architecture

```mermaid
flowchart TD
    UI["React 19 + TypeScript UI\n(apps/desktop/src/)"] <-->|Tauri IPC| RS["Tauri 2 / Rust Shell\n(apps/desktop/src-tauri/)"]
    UI <-->|WebSocket Bridge| PY["Headless Python Sidecar\n(kryth/bridge/)"]
    RS --> WV2["Embedded WebView2 Browser\n& ConPTY Terminal"]
    PY --> REG["ToolRegistry\n(Validation, DUPLICATE_INVOCATION, Metadata)"]
    REG --> TOOLS["Core Tools\n(fs, bash, test_runner, memory, plan)"]
    REG --> SUB["Subagents & Parallel Orchestration"]
    REG --> EXT["Skills Loader & MCP Manager"]
```

## Key Layers
- **Frontend (`apps/desktop/src/`):** Light-mode React workspace, Zustand store (`krythStore.ts`), dynamic right panel (`KrythExecutionView.tsx`), compact tool rows, Shiki markdown, xterm.js terminal, and Ask KRYTH browser chrome.
- **Native Shell (`apps/desktop/src-tauri/`):** Tauri 2 window management, deny-by-default capabilities (`capabilities/default.json`), ConPTY terminal supervision, and child WebView2 browser panes.
- **Python Runtime (`kryth/`, `agent/`, `tools/`):** WebSocket bridge (`python -m kryth.bridge --ws --gui-launch`), centralized error classification (`tools/core/error_recovery.py`), shell compatibility checking (`tools/core/shells.py`), atomic memory CRUD (`tools/memory/memory.py`), monorepo-aware `test_runner`, and subagent lifecycle tracking (`tools/subagents/subagents.py`).
