# Overall Architecture

```mermaid
flowchart TD
    UI["React 19 + TypeScript Desktop UI\n(apps/desktop/src/)"]
    RS["Tauri 2 + Rust Native Shell\n(apps/desktop/src-tauri/)"]
    CAP["Deny-by-Default Capabilities\n(capabilities/default.json)"]
    WV2["Embedded WebView2 Browser\n(On-Demand Right Panel)"]
    PTY["Windows ConPTY Terminal\n(xterm.js frontend)"]
    PY["Headless Python Bridge Sidecar\n(python -m kryth.bridge --ws --gui-launch)"]
    REG["Tool Registry & Error Recovery\n(tools/registry.py, error_recovery.py)"]
    SUB["Subagents & Parallel Orchestration\n(tools/subagents/subagents.py)"]
    MEM["Verified Memory & Shadow-Git\n(tools/memory/memory.py)"]
    EXT["Open Agent Skills & Lazy MCP\n(skill_load, mcp_activate)"]
    LLM["Configured Model Providers\n(Cloud or Local Ollama/LM Studio)"]

    UI <-->|Tauri IPC| RS
    UI <-->|Local WebSocket| PY
    RS --- CAP
    RS --> WV2
    RS --> PTY
    RS -. supervises .-> PY
    PY --> REG
    PY --> SUB
    PY --> MEM
    PY --> EXT
    PY <--> LLM
```

- React renders UI state and requests typed operations; it never runs arbitrary shell commands or bypasses approvals.
- Rust owns native boundaries, ConPTY, embedded WebView2, and sidecar lifecycle supervision.
- Python remains the agent reasoning, tool execution, and approval authority.
