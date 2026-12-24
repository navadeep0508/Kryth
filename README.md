<div align="center">
  <img src="assets/brand/kryth-horizontal.svg" alt="KRYTH" width="240" />
  <p><strong>KRYTH — One AI agent for everything.</strong></p>
  <p>A native Windows desktop AI agent for coding, terminal execution, internal WebView2 browser automation, planning, and verified multi-step workflows.</p>
  <p>Version <code>0.1.0</code> · Windows 10/11 (x64) · Tauri 2 + React 19 + Python Bridge + WebView2</p>
</div>

---

## Screenshots

| Main Workspace | Agent Tool Execution |
|---|---|
| ![Main Workspace](assets/screenshots/main-workspace.png) | ![Agent Execution](assets/screenshots/agent-execution.png) |

| Internal WebView2 Browser | Provider & Model Settings |
|---|---|
| ![Internal Browser](assets/screenshots/internal-browser.png) | ![Settings](assets/screenshots/settings.png) |

| Skills & Plugins | Startup Splash |
|---|---|
| ![Skills & Plugins](assets/screenshots/skills-plugins.png) | ![Startup Splash](assets/screenshots/startup-splash.png) |

---

## What KRYTH Does

KRYTH is a native Windows desktop AI agent that connects a Tauri 2 + React 19 interface directly to a supervised Python agent runtime (`kryth-bridge`). Instead of stopping at text chat, KRYTH inspects your workspace, edits files with inline diffs, runs terminal commands and test suites, operates an embedded WebView2 browser, and verifies outcomes before reporting completion.

Every session is gated by truthful backend readiness: the composer only becomes interactive after the Rust shell verifies IPC, sidecar process health, authenticated loopback WebSocket transport, and protocol `1.0` handshakes (`Connected`).

---

## Key Capabilities

- **Coding & Project Modification:** Path-bounded `read`, `write`, `edit`, `multi_write`, `apply_patch`, `grep`, `glob`, and `list_directories` with source-file-first diff viewing in the right panel.
- **Terminal & Process Execution:** Supervised command execution (`bash`) and `test_runner` (`pytest`, `unittest`, `vitest`, `jest`, `cargo`), plus an embedded ConPTY terminal (`@xterm/xterm`).
- **Internal WebView2 Browser Automation:** Multi-tab embedded Edge/WebView2 browser with URL navigation, DOM snapshots, accessibility inspection, and isolated virtual-pointer actions without hijacking your physical mouse or keyboard.
- **Planning & Tool Orchestration:** Structured 3-layer execution view with compact single-line tool pills, expandable arguments/diffs/output, plan checklists, and token/completion summaries.
- **Session-Based Workflows & Safe Cancellation:** Persistent local conversation history and checkpoints, plus non-blocking turn cancellation (`Stop agent` / `agent_cancel`) without wedging the session.
- **Multi-Provider Support:** Works with OpenAI-compatible APIs (NVIDIA NIM, OpenRouter, Groq, DeepSeek, Mistral), Anthropic, Google Gemini, and local servers (Ollama, LM Studio).

---

## How It Works

```text
Tauri 2 / Rust Shell (apps/desktop/src-tauri)
  ├── Native window, ConPTY terminal, scoped workspace/git, WebView2 CDP browser
  └── SidecarManager ──► kryth-bridge (PyInstaller sidecar, loopback WS + token auth)
                           ├── Agent orchestrator, loop detector, session store
                           ├── ApprovalManager & canonical workspace boundary checks
                           └── Tool registry (fs, bash, test_runner, web, browser, MCP)
```

---

## Installation

1. Download `KRYTH_0.1.0_x64-setup.exe` and `SHA256SUMS.txt` from the [Release Downloads](#release-downloads) section (once published on GitHub Releases).
2. Verify the SHA-256 checksum (`1ea0876d0d0e717e33b7a77404d1fde19128b280784a96c90f3d0c5777f0da99`):
   ```powershell
   Get-FileHash .\KRYTH_0.1.0_x64-setup.exe -Algorithm SHA256
   ```
3. Run the NSIS installer (`KRYTH_0.1.0_x64-setup.exe`). Note that `0.1.0` binaries are unsigned; Windows SmartScreen may prompt before running.
4. Launch **KRYTH**.

## First-Launch Setup

1. Wait for the startup splash (`Establishing native connection`) to complete and confirm **`Connected`** appears in the bottom-left sidebar.
2. Open **Settings → Models & Keys**, choose your provider, enter your API key, and click **Test & Save**.
3. Select or add a folder under **Projects** and submit your first task.

Full walkthrough: [Installation & First-Launch Guide](docs/getting-started/installation.md).

---

## System Requirements & Supported Platforms

- **Supported Platform (`0.1.0`):** Windows 10 / Windows 11 (`x64` only). Linux and macOS installers are not packaged in `0.1.0`.
- **Runtime:** Microsoft Edge WebView2 (pre-installed on Windows 11; installed automatically by the NSIS installer if missing).
- **Provider:** API key for a supported cloud LLM provider or a local OpenAI-compatible server.

---

## Security & Privacy

- **Canonical Workspace Boundary:** Mutating file operations outside the active workspace fail closed at both `ToolRegistry` and `ToolInvocation.resolve_path()` — blocking `../` traversals, UNC paths, and NTFS junctions/symlinks.
- **Credential Storage:** API keys are stored in Windows Credential Manager (`keyring`) with user-only ACL-hardened TOML fallback. Keys are never serialized to frontend `BridgeInfo` or logged in startup traces.
- **No Telemetry:** KRYTH collects **no telemetry**. Prompts, workspace context, and tool/browser outputs inspected during a task are sent only to your configured model provider.

See [Security & Privacy Model](docs/architecture/security-and-privacy.md).

---

## Known Limitations

- **No Mid-Turn General Agent Pause/Resume:** KRYTH supports stopping an active turn (`Stop agent`) and resuming/switching persisted sessions (`Session Resume`), as well as browser-task-scoped pause/resume, but does not support pausing and resuming a general mid-turn agent loop.
- **Unsigned Windows Binaries:** `0.1.0` executables are not Authenticode code-signed; Windows SmartScreen warnings may appear on first run.
- **External `bsk` Browser Extension:** External `bsk` CLI transport was not verified on the Phase 6 certification host; internal WebView2 browser execution is verified live.
- **MCP & Automations:** MCP activation depends on user-configured MCP servers. The Automations view is a placeholder in `0.1.0`.
- **Startup Extraction:** The single-file `kryth-bridge` sidecar extracts on launch (~5–6 s to `composer_interactive`).

---

## Documentation

- [Documentation Index](docs/README.md)
- [Installation & First Launch](docs/getting-started/installation.md)
- [Troubleshooting](docs/getting-started/troubleshooting.md)
- [Architecture Overview](docs/architecture/overview.md)
- [Security & Privacy](docs/architecture/security-and-privacy.md)
- [Development Setup & Packaging](docs/development/setup-and-building.md)
- [Phase 6 Production Certification](docs/kryth-phase6-production-certification.md)

---

## Troubleshooting

- **Slow startup (5+ s) or missing sidecar:** See [Troubleshooting](docs/getting-started/troubleshooting.md) and inspect `%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log`.
- **Provider errors:** Re-test credentials under **Settings → Models & Keys**.

---

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) and [`docs/kryth-post-release-operations.md`](docs/kryth-post-release-operations.md). Note that KRYTH source code is proprietary; contributions require explicit maintainer agreement.

---

## License

**Copyright © 2026 Navadeep Pullagura. All Rights Reserved.**

KRYTH is proprietary software. Public visibility of this repository does **not** grant permission to copy, modify, redistribute, sublicense, or use the KRYTH codebase, in whole or in part, without prior written authorization from the copyright holder. See [`LICENSE`](LICENSE).

### Third-Party Components

All third-party libraries, frameworks, open-source UI components, fonts, icons, and external AI models used or referenced by KRYTH remain the property of their respective owners and retain their own licenses. No ownership is claimed over third-party dependencies. See [`THIRD_PARTY_LICENSES.md`](THIRD_PARTY_LICENSES.md), [`LICENSE-OPENWORK`](LICENSE-OPENWORK), and [`LICENSE-AIONUI`](LICENSE-AIONUI).

---

## Release Downloads

- **Target Release:** `v0.1.0` — `KRYTH_0.1.0_x64-setup.exe` (`96,277,977` bytes) — *Pending maintainer GitHub Release publication*
- **Checksums:** [`SHA256SUMS.txt`](SHA256SUMS.txt)
- **Release Notes:** [v0.1.0 Release Notes](docs/release/release-notes-v0.1.0.md)
