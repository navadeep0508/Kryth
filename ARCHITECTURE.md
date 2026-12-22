# KRYTH Desktop Architecture

## 1. Architectural Overview

```text
REACT 19 + TYPESCRIPT FRONTEND (apps/desktop/src/)
  ├─ kryth-shell/          KRYTH-owned desktop layout, navigation, views
  ├─ components/           Retained OpenWork UI primitives, markdown, chat/tool cards
  └─ services/             krythClient (Bridge WS/Channel), krythStore (Zustand), krythNative (Tauri IPC)
          │
          ▼
TAURI 2 / RUST NATIVE SHELL (apps/desktop/src-tauri/src/)
  ├─ sidecar/              kryth-bridge process supervision, discovery, healthcheck, graceful shutdown
  ├─ bridge/               Authenticated loopback WebSocket + Tauri Channel event relay
  ├─ browser/              WebView2 multi-tab controller, window.__krythDom, visual_selection.js, CDP
  ├─ terminal/             Windows ConPTY pseudo-terminal manager
  ├─ workspace/            Sandboxed workspace file CRUD, search, test runner
  └─ git/                  Git status/diff/stage/commit & worktree management
          │
          ▼
KRYTH PYTHON RUNTIME (kryth/bridge/service.py & server.py)
  ├─ Agent Engine          agent/agent.py, agent/session.py, agent/store.py
  ├─ Model Providers       client/llm_client.py, config/setup_wizard.py, keyring_store.py
  ├─ Tool Registry         tools/registry.py, core/*, lsp/*, network/*, subagents/*
  ├─ Browser Automation    tools/browser/* (observation, autonomous_executor, webview_tool, native_file_picker)
  ├─ Safety & Approvals    safety/approval.py, grants.py, audit.py, command_risk.py
  └─ Persistence           ShadowGitManager (utils/shadow_git.py), PersistentMemoryStore (SQLite FTS5)
```

## 2. Core Boundaries

1. **Single Python Intelligence Engine**: All agent reasoning, prompt turns, tool orchestration, permission enforcement (`[APPROVAL_BACKEND_ONLY]`), checkpoints, memory, MCP, and skills execute inside `KrythService`.
2. **Rust Native Boundary**: Owns OS process supervision (`kryth-bridge`), loopback token security (`[CREDENTIALS_NEVER_LOGGED]`), Windows ConPTY terminals, WebView2/CDP browser tabs, and sandboxed filesystem/Git access.
3. **Zero OpenWork Infrastructure**: No OpenWork server, OpenCode SDK, Den auth, PostHog telemetry, remote workers, or Computer Use (CUA) runtime exists in the startup or execution path.
