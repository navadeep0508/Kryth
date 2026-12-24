# Installing & Launching KRYTH (Windows)

## 1. System Requirements
- **OS:** Windows 10 or Windows 11 (64-bit / x64)
- **Runtime:** Microsoft Edge WebView2 (pre-installed on Windows 11; installed automatically if missing)
- **Model Provider:** An API key for a supported provider (e.g., NVIDIA NIM, OpenAI, Anthropic, Google Gemini, OpenRouter, Groq, DeepSeek) or a local endpoint (Ollama, LM Studio)

## 2. Download & Verify Checksum
1. Download `KRYTH_0.1.0_x64-setup.exe` and `SHA256SUMS.txt` from the GitHub Release.
2. Verify the installer SHA-256 checksum in PowerShell before running:
   ```powershell
   Get-FileHash .\KRYTH_0.1.0_x64-setup.exe -Algorithm SHA256
   ```
   Confirm it matches `1ea0876d0d0e717e33b7a77404d1fde19128b280784a96c90f3d0c5777f0da99`.

## 3. Install KRYTH
1. Run `KRYTH_0.1.0_x64-setup.exe`.
2. **Windows SmartScreen Note:** KRYTH `0.1.0` binaries are **not** Authenticode code-signed. Windows Defender SmartScreen may display *"Windows protected your PC"*. After verifying the SHA-256 hash above, click **More info** → **Run anyway** if you choose to proceed.
3. Follow the NSIS installer prompts (default per-user install; installation paths containing spaces are supported).
4. Launch **KRYTH** from the Start Menu or Desktop shortcut.

## 4. First Launch, Bridge Connectivity & Provider Setup
1. **Startup Splash:** KRYTH displays its startup splash (`Establishing native connection`) while Rust initializes the window and spawns the packaged Python bridge (`kryth-bridge`). Typical startup takes ~5–6 seconds (`composer_interactive` observed at `6,048 ms` on Phase 6 installed validation).
2. **Confirm Readiness:** Do not expect agent execution until the bottom-left status indicator reads **`Connected`**. KRYTH gates the workspace until IPC, sidecar health, authenticated WebSocket transport, and protocol `1.0` handshakes succeed.
3. **Configure Provider:** Open **Settings → Models & Keys**, select your provider (e.g., **NVIDIA NIM**, **OpenAI**, **Anthropic**, **Gemini**, or **Ollama**), enter your API key (stored in Windows Credential Manager via `keyring` with ACL-hardened TOML fallback), and click **Test & Save**.

## 5. Run Your First Agent Task & Open the Internal Browser
1. Select or add a project folder under **Projects** in the left sidebar.
2. Enter a task in the composer (e.g., `List the files in this workspace and summarize the project.`) and press **Enter** (`Shift+Enter` for a newline).
3. Watch compact tool pills (`List dir`, `Read`, `Edit`, `Shell`, `Browser`), file diffs in the right panel, and the final completion summary.
4. To open the embedded WebView2 browser manually, click **Open right panel** in the top-right toolbar and navigate to a URL in the **Browser URL** bar or ask the agent to open a URL.

## 6. Troubleshooting
See the [Troubleshooting Guide](troubleshooting.md).
