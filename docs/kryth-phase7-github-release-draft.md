# KRYTH `v0.1.0` — GitHub Release Draft

> **Publication Status:** **DRAFT — NOT PUBLISHED.** Publishing to GitHub, creating/moving tag `v0.1.0`, and uploading assets require explicit maintainer authorization.

---

## Release Metadata

- **Tag:** `v0.1.0`
- **Target Branch / Commit:** `main` (after committing Phase 6/7 changes)
- **Release Title:** `KRYTH 0.1.0 — First Public Release`
- **Assets to Upload (`artifacts/phase-6/rc/`):**
  1. `KRYTH_0.1.0_x64-setup.exe` (`96,277,977` bytes)
  2. `SHA256SUMS.txt` (`285` bytes)

*(Note: `kryth-desktop.exe` and `kryth-bridge-x86_64-pc-windows-msvc.exe` are bundled inside `KRYTH_0.1.0_x64-setup.exe` and are not required as separate user-facing downloads.)*

---

## Release Description (Ready to Paste)

```markdown
**KRYTH — One AI agent for everything.**

KRYTH `0.1.0` is the first public release of KRYTH Desktop for Windows (x64): a Tauri 2 + React 19 desktop AI agent backed by a supervised Python runtime (`kryth-bridge`) and an embedded Edge/WebView2 browser.

### Major Capabilities
- **Coding & Workspace Operations:** Path-bounded file reading, writing, patching, multi-file edits, grep/glob search, and source-file-first diff inspection.
- **Terminal & Test Execution:** Supervised `bash` execution, `test_runner` (`pytest`, `unittest`, `vitest`, `jest`, `cargo`), and an embedded ConPTY terminal.
- **Internal WebView2 Browser Automation:** Multi-tab embedded browser with URL navigation, DOM/accessibility inspection, and isolated virtual-pointer actions.
- **3-Layer Agent Execution View:** Compact tool pills, expandable arguments/diffs/output, plan checklists, and completion summaries.
- **Session Persistence & Non-Blocking Cancellation:** Local conversation history, checkpoints, and responsive turn cancellation (`Stop agent`).
- **Multi-Provider Support:** OpenAI-compatible APIs (NVIDIA NIM, OpenRouter, Groq, DeepSeek, Mistral), Anthropic, Google Gemini, and local servers (Ollama, LM Studio).

### System Requirements & Supported Platforms
- **OS:** Windows 10 or Windows 11 (64-bit / x64 only)
- **Runtime:** Microsoft Edge WebView2 (pre-installed on Windows 11; installed automatically by setup if missing)

### Installation & First-Launch Setup
1. Download `KRYTH_0.1.0_x64-setup.exe` and `SHA256SUMS.txt`.
2. Verify the installer checksum in PowerShell:
   ```powershell
   Get-FileHash .\KRYTH_0.1.0_x64-setup.exe -Algorithm SHA256
   ```
   Expected SHA-256: `1ea0876d0d0e717e33b7a77404d1fde19128b280784a96c90f3d0c5777f0da99`
3. Run `KRYTH_0.1.0_x64-setup.exe` (per-user NSIS installer; paths with spaces supported).
   - *SmartScreen Note:* `0.1.0` binaries are **not** Authenticode code-signed. If Windows SmartScreen warns, verify the SHA-256 hash above before choosing **More info → Run anyway**.
4. Launch **KRYTH**, wait for **`Connected`** in the bottom-left sidebar, then open **Settings → Models & Keys** to configure your API key and click **Test & Save**.

### Known Limitations
- **No Mid-Turn General Agent Pause/Resume:** `Stop agent` and `Session Resume` are supported (plus browser-task-scoped pause/resume), but general mid-turn pause/resume is not implemented in `0.1.0`.
- **Unsigned Windows Installer:** No Authenticode signature in `0.1.0`.
- **External `bsk` Extension:** External `bsk` CLI transport was not verified on the Phase 6 certification host; internal WebView2 browser execution is verified live.
- **MCP & Automations:** MCP activation depends on user-configured MCP servers. Automations view is a placeholder in `0.1.0`.

### Security & Privacy
- Canonical workspace boundary enforcement blocks out-of-workspace mutations (`../`, UNC paths, NTFS junctions) unless explicitly approved.
- API keys are stored in Windows Credential Manager (`keyring`) with ACL-hardened TOML fallback. KRYTH collects **no telemetry**.

### Checksums (`SHA256SUMS.txt`)
```text
1ea0876d0d0e717e33b7a77404d1fde19128b280784a96c90f3d0c5777f0da99  KRYTH_0.1.0_x64-setup.exe
d8b018752df7e3a0781222c7aee8684161825622f55db2a1fe08b47e35d1c8c2  kryth-bridge-x86_64-pc-windows-msvc.exe
25d7de08deab83bcd1d3a2f979e9c387c6a334ccbec4f528fe18ab61b376550c  kryth-desktop.exe
```

### Documentation & Bug Reports
- [Installation Guide](https://github.com/navadeep0508/Kryth/blob/main/docs/getting-started/installation.md) · [Troubleshooting](https://github.com/navadeep0508/Kryth/blob/main/docs/getting-started/troubleshooting.md) · [Security & Privacy](https://github.com/navadeep0508/Kryth/blob/main/docs/architecture/security-and-privacy.md)
- Report issues via [GitHub Issues](https://github.com/navadeep0508/Kryth/issues) using the **Bug Report** template with sanitized logs from `%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log`.
```
