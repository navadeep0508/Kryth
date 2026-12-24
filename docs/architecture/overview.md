# KRYTH Architecture Overview

```text
+-------------------------------------------------------------------+
| KRYTH Desktop Shell (Tauri 2 + Rust)                              |
|  - Window & Tray Lifecycle      - Sidecar Process Supervision     |
|  - Native WebView2 Browser CDP  - ConPTY Terminal & Attachments   |
+---------------------------------+---------------------------------+
                                  | Tauri IPC + Authenticated Loopback
                                  | WebSocket (ws://127.0.0.1:<port>/ws)
+---------------------------------v---------------------------------+
| KRYTH Python Bridge (kryth-bridge sidecar)                        |
|  - Non-blocking WS Server       - Agent Orchestrator & Turn Loop  |
|  - Tool Registry & ApprovalMgr  - Session, Checkpoint & Memory    |
+---------------------------------+---------------------------------+
                                  |
        +-------------------------+-------------------------+
        v                         v                         v
 Workspace Tools          Internal WebView2          External LLM APIs
 (read/write/edit/        (navigate/snapshot/        (OpenAI-compat,
  bash/test_runner)        evaluate/virtual ptr)      NVIDIA NIM, etc.)
```

## Components
1. **Rust / Tauri 2 Shell (`apps/desktop/src-tauri/`):** Owns native boundaries, spawns and supervises `kryth-bridge`, manages ConPTY terminals, scoped workspace/git operations, and the embedded Edge/WebView2 CDP browser runtime (`browser/*.rs`).
2. **React / TypeScript UI (`apps/desktop/src/`):** Renders the 3-layer agent execution timeline, plan checklist, file-change summary, Monaco diffs, xterm terminal, and browser panel. Never holds API keys or executes arbitrary shell commands directly.
3. **Python Agent Bridge (`kryth/bridge/`, `agent/`, `tools/`, `safety/`):** Authoritative intelligence, tool dispatch, and approval boundary. Dispatches `submit_prompt` turns asynchronously so `agent_cancel`, `get_state`, and `submit_user_input` remain non-blocking.
