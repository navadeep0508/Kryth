# KRYTH Repository Audit

> Historical M0 snapshot, retained for audit trail. The statements below describe the original audit moment and are superseded for current state by [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) and this update dated 2026-11-26.

**Date:** 2026-11-26  
**Branch:** feature/desktop  
**Auditor:** Automated — KRYTH Desktop Engineering

---

## 1. Repository Overview

| Field | Value |
|---|---|
| Package name | `kryth` |
| PyPI version | `0.0.45` |
| Python required | `>=3.11, <3.15` |
| Current Python | `3.14.5` |
| Active branch | `feature/desktop` |
| Parent branch | `migrate/kryth-browser` |
| Rust toolchain | `1.96.0` |
| Node.js | `24.14.1` |
| Bun | `1.3.13` |

---

## 2. Baseline Test Results

```
Platform: Windows / Python 3.14.5
Command: python -m pytest -q --tb=short
Result: 496 passed, 1 skipped, 2 warnings in 31.33s
```

The 1 skip is a platform-conditional test. The 2 warnings are asyncio pipe-close warnings in Windows pytest teardown — non-fatal and pre-existing.

---

## 3. Repository Structure

```
kryth/
├── agent/              # Core agent loop, session, store, events
│   ├── agent.py        # Agent class — agentic execution loop
│   ├── session.py      # Session — component wiring (LLM, tools, approval)
│   ├── store.py        # SessionStore — SQLite-backed persistence
│   └── events.py       # AgentEvent / AgentEventType — event bus
├── client/             # LLM provider abstraction
│   ├── llm_client.py   # LLMClient — streams from any configured provider
│   └── response.py     # StreamEventType, TokenUsage, ToolCall, ToolResult
├── config/             # Configuration system
│   ├── config.py       # Config, ModelConfig, ApprovalPolicy, ExecutionMode
│   ├── loader.py       # load_config, get_data_dir
│   ├── credentials.py  # File-based credential storage
│   └── keyring_store.py # OS keyring integration
├── context/            # Context management
│   ├── manager.py      # ContextManager — message window budget
│   ├── compaction.py   # ChatCompactor — summarisation to save tokens
│   ├── project_context.py # Project scanning, language detection
│   └── workspace.py    # Workspace validation
├── hooks/              # Lifecycle hooks
│   └── hook_system.py  # HookSystem — before/after agent triggers
├── kryth/              # Package root with launchers
│   ├── bridge/         # HTTP+WS bridge server for desktop/TUI
│   │   ├── __main__.py # Entry point: --ws, --stdio, --describe
│   │   ├── server.py   # Raw HTTP/WS transport (no stdlib deps beyond json)
│   │   ├── service.py  # KrythService — session management, event routing
│   │   └── protocol.py # BridgeEvent, CommandRequest, FileDiffAttachment
│   └── tui_launcher.py # OpenTUI availability check and launch
├── prompts/            # System prompt builders
│   └── tool_guidelines.py # Tool invocation guidelines for LLM
├── safety/             # Safety and approval systems
│   └── approval.py     # ApprovalManager, ApprovalPolicy, dangerous patterns
├── tools/              # Tool registry
│   ├── base.py         # ToolBase, ToolResult, ToolConfirmation
│   ├── registry.py     # create_default_registry — wires all tools
│   ├── core/           # Edit, Write, Read, Bash, Glob, Search, Memory, etc.
│   ├── browser/        # BrowserManager, browser automation tools
│   └── mcp/            # MCP server client and tool wrappers
├── tui/                # OpenTUI React terminal frontend (Bun/TypeScript)
│   ├── package.json    # Bun project
│   ├── tsconfig.json   # TypeScript config
│   └── src/            # React+OpenTUI components
├── ui/                 # Legacy Rich/prompt-toolkit TUI
│   ├── __init__.py     # TUI, Repl, stream_turn exports
│   ├── components/     # Tool display, logo, diff, etc.
│   └── panels/         # Panel registry and render
├── utils/              # Utilities
│   ├── development_supervisor.py # Task state machine
│   ├── execution_record.py      # Execution recording
│   └── text.py                  # Token estimation
├── tests/              # 496 pytest tests
├── docs/               # Documentation (this directory)
├── assets/             # Static assets
├── main.py             # CLI entry point (click commands)
└── pyproject.toml      # Build config
```

---

## 4. Untracked Files (Phase 2/3 work, not yet committed)

| Path | Purpose |
|---|---|
| `kryth/bridge/` | HTTP+WS bridge server for desktop |
| `kryth/tui_launcher.py` | OpenTUI launcher helper |
| `tui/` | OpenTUI React terminal frontend |
| `tools/browser/` | Browser automation tools |
| `KRYTH-BROWSER/` | Browser engine |
| `tests/test_bridge_service.py` | Bridge unit tests |
| `tests/test_phase2_reliability.py` | Protocol reliability tests |
| `tests/test_phase3_backend_compat.py` | Desktop compat tests |
| `tests/test_browser_*.py` | Browser tool tests |

---

## 5. Git Status

- **Branch:** `feature/desktop` (new, branched from `migrate/kryth-browser`)
- **Modified files:** 15 core files with bridge/session enhancements
- **Untracked files:** Bridge, TUI, browser tools (from prior phases)
- **No desktop code exists** — `desktop/` was cleaned up

---

## 6. External Dependencies

| Dependency | Version | Purpose |
|---|---|---|
| `click` | `>=8.4,<9` | CLI framework |
| `openai` | `>=2.44,<3` | LLM streaming (OpenAI + OpenRouter) |
| `pydantic` | `>=2.13,<3` | Config and schema validation |
| `rich` | `>=15.0,<16` | Terminal rendering |
| `prompt-toolkit` | `>=3.0,<4` | Interactive REPL |
| `mcp` | `>=1.24.0,<2` | Model Context Protocol client |
| `fastmcp` | `>=3.4,<4` | MCP server framework |
| `httpx` | `>=0.28,<1` | Async HTTP client |
| `keyring` | `>=25.0,<26` | OS credential storage |
| `platformdirs` | `>=4.10,<5` | Platform paths |
| `tiktoken` | `>=0.13,<1` | Token counting |
| `ddgs` | `>=9.14,<10` | Web search |

---

## 7. Issues Found

| Severity | Issue | Location |
|---|---|---|
| LOW | 15 modified core files uncommitted | repo root |
| LOW | Bridge/TUI/browser files untracked | kryth/bridge, tui/, tools/browser/ |
| LOW | `asyncio` pipe-close warning in Windows pytest teardown | tests/ |
| INFO | `desktop/apps/vulcan-code-desktop` removed — confirmed clean | — |

---

## Current checkpoint update — 2026-11-26

- Branch remains `feature/desktop`; existing user modifications and the `KRYTH-BROWSER` submodule state are preserved.
- Desktop scaffold now exists under `apps/desktop/` with React/Vite, Tauri 2, Rust sidecar/workspace/terminal modules, capabilities and icons. It is not a verified release application.
- Latest observed gates: Python 497 passed/1 skipped; TUI 17 passed/0 failed (74 assertions); desktop type-check passed; Rust formatting passed. Full evidence and exact current blockers are in `DEVELOPMENT_STATUS.md`.
- Desktop npm lockfile was generated without installing packages. Vitest remains unloadable because esbuild is missing. Audit reports 4 advisories and the selected Vitest/Vite peer ranges conflict; major remediation is pending approval under dependency policy.
- `cargo test --offline` is blocked by missing `webview2-com-sys v0.39.1`; online downloads previously failed with Windows transport errors.
- Rust tests, real Tauri launch, sidecar lifecycle, and packaged installer remain unverified. Current desktop-specific security gap: discovery token is returned to the renderer.
