<div align="center">
  <img src="assets/brand/kryth-horizontal.svg" alt="KRYTH" width="240" />
  <p><strong>An AI-powered Windows desktop agent designed to plan, execute, observe, and verify real computer workflows.</strong></p>
  <p>Version <code>0.1.0</code> · Windows 10/11 (x64) · Tauri 2 + React + Python Bridge + WebView2</p>
</div>

---

## Overview

KRYTH is a native Windows desktop AI coding and browser-automation agent. Unlike a stateless chat window, KRYTH connects directly to a supervised Python agent runtime, inspects your workspace, executes file edits and terminal commands, drives an isolated internal WebView2 browser, and verifies results before reporting completion.

Every operation is gated by truthful backend readiness: the workspace only unlocks after the Rust shell verifies IPC, sidecar process health, authenticated WebSocket transport, and protocol `1.0` handshakes.

---

## Screenshots

| Main Workspace | Agent Tool Execution |
|---|---|
| ![Main Workspace](assets/screenshots/main-workspace.png) | ![Agent Execution](assets/screenshots/agent-execution.png) |

| Internal WebView2 Browser | Provider & Model Settings |
|---|---|
| ![Internal Browser](assets/screenshots/internal-browser.png) | ![Settings](assets/screenshots/settings.png) |

---

## Core Capabilities

- **Structured Agent Execution:** 3-layer execution view with compact single-line tool pills, expandable arguments/diffs/output, plan checklists, and token/completion summaries.
- **Workspace & Code Workflows:** Canonical path-bounded `read`, `write`, `edit`, `multi_write`, `apply_patch`, `grep`, `glob`, `list_directories`, `bash`, and `test_runner` (`pytest`, `unittest`, `vitest`, `jest`, `cargo`).
- **Internal WebView2 Browser:** Embedded Edge/WebView2 panel with multi-tab isolation, URL navigation, DOM snapshots, evaluation, and isolated virtual-pointer actions without hijacking your physical mouse or keyboard.
- **Non-Blocking Cancellation:** Active generations and long-running tool calls can be cancelled mid-flight via `agent_cancel` (`9.9 ms` median ack in Phase 4 testing) without wedging the session.
- **Provider Flexibility:** Works with OpenAI-compatible APIs (including NVIDIA NIM, OpenRouter, Groq, DeepSeek, Mistral), Anthropic, Google Gemini, and local servers (Ollama, LM Studio).
- **Persistent Sessions & Checkpoints:** Conversation history, workspace selection, and checkpoints persist locally across restarts.

*Experimental / Limited in `0.1.0`:* Automations view is currently a placeholder (`Automations are not available yet`), and Linux/macOS desktop installers are not yet packaged.

---

## Architecture

```text
Tauri 2 / Rust Shell (apps/desktop/src-tauri)
  ├── Native window, ConPTY terminal, scoped workspace/git, WebView2 CDP browser
  └── SidecarManager ──► kryth-bridge (PyInstaller sidecar, loopback WS + token auth)
                           ├── Agent orchestrator, loop detector, session store
                           ├── ApprovalManager & canonical workspace boundary checks
                           └── Tool registry (fs, bash, test_runner, web, browser, MCP)
```

- **Desktop & Native Layer:** Rust + Tauri 2 (`apps/desktop/src-tauri/`)
- **Frontend UI:** React 19, TypeScript, Tailwind CSS, Zustand, `@xterm/xterm`, `@pierre/diffs`, `shiki` (`apps/desktop/src/`)
- **Agent Engine:** Python 3.11+ (`agent/`, `kryth/bridge/`, `tools/`, `safety/`, `config/`)

---

## Installation (Windows x64)

1. Obtain `KRYTH_0.1.0_x64-setup.exe` from the [v0.1.0 Release Notes](docs/release/release-notes-v0.1.0.md) and verify its hash against [`SHA256SUMS.txt`](SHA256SUMS.txt).
2. Run the NSIS installer (per-user install; paths with spaces supported).
3. Launch **KRYTH**, open **Settings → Models & Keys** (or complete first-run setup), add your provider API key, and click **Test & Save**.
4. Select a folder under **Projects** and submit your first task.

See the full [Installation & First-Launch Guide](docs/getting-started/installation.md) and [Troubleshooting](docs/getting-started/troubleshooting.md).

---

## Security & Privacy

- **Workspace Boundary:** Mutating file operations outside the active workspace fail closed at both `ToolRegistry` and `ToolInvocation.resolve_path()` — including `../` traversals, UNC paths, and NTFS junctions.
- **Credential Storage:** API keys are stored in Windows Credential Manager (`keyring`) with user-only ACL-hardened TOML fallback. Keys are never serialized to frontend `BridgeInfo` or logged in startup traces.
- **External Data:** KRYTH collects **no telemetry**. Prompts, workspace context, and tool/browser outputs inspected during a task are sent only to your configured model provider.

See [Security & Privacy Model](docs/architecture/security-and-privacy.md).

---

## Development Setup

```powershell
git clone https://github.com/navadeep0508/Kryth.git
cd kryth
uv venv .venv --python 3.11
uv pip install --python .venv/Scripts/python.exe -e ".[test]"
cd apps/desktop && npm ci
npm run tauri:dev
```

Full build, test, and NSIS packaging instructions are in [Development Setup, Testing & Packaging](docs/development/setup-and-building.md).

---

## Documentation

- [Documentation Index](docs/README.md)
- [Installation & First Launch](docs/getting-started/installation.md)
- [Architecture Overview](docs/architecture/overview.md)
- [Security & Privacy](docs/architecture/security-and-privacy.md)
- [Contributing](CONTRIBUTING.md)
- [Release Candidate Certification (Phase 4)](docs/kryth-phase4-release-candidate-certification.md)

---

## License

**Copyright © 2026 Navadeep Pullagura. All Rights Reserved.**

KRYTH is proprietary software. Public visibility of this repository does **not** grant permission to copy, modify, redistribute, sublicense, or use the KRYTH codebase, in whole or in part, without prior written authorization from the copyright holder. See [`LICENSE`](LICENSE).

### Third-Party Components

All third-party libraries, frameworks, open-source UI components, fonts, icons, and external AI models used or referenced by KRYTH remain the property of their respective owners and retain their own licenses. No ownership is claimed over third-party dependencies. See [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md), [`LICENSE-OPENWORK`](LICENSE-OPENWORK), and [`LICENSE-AIONUI`](LICENSE-AIONUI).
