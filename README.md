<p align="center">
  <img src="assets/brand/kryth-banner.png" alt="KRYTH" width="900" />
</p>

<h1 align="center">KRYTH</h1>

<p align="center">
  <strong>Think. Build. Execute. Verify.</strong>
</p>

<p align="center">
  An AI-powered desktop workspace for agent-driven development, built with Tauri 2, React, TypeScript, and the KRYTH Python WebSocket bridge sidecar.
</p>

<p align="center">
  <a href="#features">Features</a> · <a href="#architecture">Architecture</a> · <a href="#installation">Install</a> · <a href="#development-setup">Development</a> · <a href="#security">Security</a> · <a href="CONTRIBUTING.md">Contribute</a>
</p>

---

## Overview

KRYTH connects a language model to a codebase-aware desktop workspace. Give it a task in plain language: it explores your repository, plans multi-step work, reads and edits files, runs shell commands and tests, interacts with the integrated WebView2 browser, tracks checkpoints, and reports verified results inside a cohesive light-mode desktop interface.

## Features

| Area | Capabilities |
| --- | --- |
| **Desktop Workspace** | Tauri 2 native Windows shell with React + TypeScript UI, collapsible navigation rail, dynamic context-aware right panel, and Ctrl/Cmd+K search palette. |
| **Autonomous Agent Execution** | Streaming assistant responses, collapsible reasoning stream, compact expandable tool execution rows, Loop Breaker / Failure Learning notices, and duplicate failed-call prevention (`RETRY_BLOCKED`). |
| **Files & Diffs** | Native `read`, `write`, `edit`, `multi_write`, `apply_patch`, `glob`, `grep`, and `list_directories` tools with workspace boundary enforcement. |
| **Terminal & Test Runner** | Interactive xterm terminal backed by Windows ConPTY, shell-aware command validation (`bash` / PowerShell 5.1 conflict detection), and monorepo-aware `test_runner` (`pytest`, `unittest`, `vitest`, `jest`, `cargo`). |
| **Integrated Browser** | Embedded WebView2 browser pane with tabs, navigation toolbar, Ask KRYTH element picker, and live agent interaction indicator. |
| **Memory & Checkpoints** | Atomic, verified key-value memory (`memory`) with read-after-write / read-after-delete checks, plus Shadow-Git checkpoints and rewind. |
| **Skills & MCP** | Discoverable Open Agent Skills (`skill_search`, `skill_plan`, `skill_load`) and lazy MCP server discovery/activation (`mcp_search`, `mcp_activate`) with clean separation from built-in tools. |
| **Subagents & Orchestration** | Specialized read/write subagents (`codebase_investigator`, `code_reviewer`, `software_architect`, `test_writer`, `debugger`) and `parallel_subagents` with observable lifecycle states and partial-failure preservation. |
| **Configurable Providers** | OpenRouter, OpenAI, Anthropic, Google, Groq, NVIDIA, DeepSeek, Mistral, Together, Fireworks, Cerebras, Ollama, LM Studio, and custom OpenAI-compatible endpoints. |

## Architecture

```mermaid
flowchart TD
    UI[React + TypeScript Desktop UI] <-->|Tauri IPC & WebSocket Bridge| RS[Tauri 2 / Rust Native Shell]
    RS --> PY[Headless Python Agent Sidecar]
    PY --> TOOLS[Tool Registry, Recovery & Subagents]
    PY --> MCP[MCP Manager & Skills Loader]
    RS --> WV2[Embedded WebView2 Browser & ConPTY Terminal]
```

- **Frontend (`apps/desktop/src/`):** React 19, TypeScript, Vite, Tailwind CSS, Zustand, Shiki, xterm.js.
- **Native Shell (`apps/desktop/src-tauri/`):** Tauri 2 + Rust managing native window lifecycle, capabilities (`default.json`), ConPTY terminal, and embedded WebView2 browser panes.
- **Agent Runtime (`kryth/`, `agent/`, `tools/`):** Headless Python WebSocket bridge (`python -m kryth.bridge --ws --gui-launch`), tool execution/recovery layer, error classification, subagents, memory, skills, and MCP integration.

## System Requirements

- **OS:** Windows 10 / 11 (x64)
- **Runtime:** Microsoft Edge WebView2 Runtime (pre-installed on Windows 11)
- **Network:** Required for cloud model providers and web search/fetch (local providers such as Ollama/LM Studio work offline)
- **Model Provider:** API key or local endpoint configured during onboarding or in **Settings → Models & Keys**

## Installation

1. Build or obtain the Windows x64 NSIS installer (`KRYTH_0.1.0_x64-setup.exe`).
2. Run the setup executable (current-user install; administrator rights are not required).
3. Launch **KRYTH**.
4. Complete the first-run onboarding flow to choose a workspace and configure your model provider.

> **Note:** Local builds are unsigned unless signed with your own Authenticode certificate.

## Development Setup

### Prerequisites
- Python 3.11–3.14
- Node.js (with npm)
- Rust & Cargo (for Tauri native builds)

### Common Commands

```powershell
# Run Python test suite
python -m pytest -q --tb=short

# Describe bridge protocol metadata
python -m kryth.bridge --describe

# Start the Python WebSocket bridge for development
python -m kryth.bridge --ws --gui-launch

# Desktop typecheck, tests, and production frontend build
npm --prefix apps/desktop run type-check
npm --prefix apps/desktop test
npm --prefix apps/desktop run build

# Run Tauri desktop app in dev mode
npm --prefix apps/desktop run tauri:dev

# Build Windows NSIS installer
npm --prefix apps/desktop run tauri:build

# Run isolated non-browser agent self-test
python -m tools.core.agent_self_test
```

## Configuration & Security

- API keys and credentials are managed in the backend keyring/config layer and never stored in frontend state or logged in plain text.
- Tauri capabilities follow a deny-by-default allowlist (`apps/desktop/src-tauri/capabilities/default.json`).
- Tool invocations enforce workspace path containment and duplicate failed-call prevention (`RETRY_BLOCKED`).
- Never commit `.env` files, API keys, local databases, or `.kryth/` runtime state.

## Documentation

- [Agent Tools Reliability Audit](docs/agent-tools-reliability-audit.md)
- [Agent Tool Recovery](docs/agent-tool-recovery.md)
- [Agent Self-Test](docs/agent-self-test.md)
- [Subagent Orchestration Reliability](docs/orchestration-reliability.md)
- [Desktop UI/UX Audit](apps/desktop/docs/ui-ux-audit.md)
- [Repository Cleanup Audit](docs/release/repository-cleanup-audit.md)
- [Release Readiness Report](docs/release/release-readiness-report.md)

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Run Python pytest plus desktop `type-check`, `test`, and `build` before opening a pull request.

## License & Acknowledgements

See [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md), [LICENSE-AIONUI](LICENSE-AIONUI), and [LICENSE-OPENWORK](LICENSE-OPENWORK).
