# Installing & Launching KRYTH (Windows)

## 1. System Requirements
- **OS:** Windows 10 or Windows 11 (x64)
- **Runtime:** Microsoft Edge WebView2 (pre-installed on Windows 11; installed automatically if missing)
- **Model Provider:** An API key for a supported provider (e.g. NVIDIA NIM, OpenAI, Anthropic, Google Gemini, OpenRouter, Groq, DeepSeek) or a local endpoint (Ollama, LM Studio)

## 2. Install KRYTH
1. Download `KRYTH_0.1.0_x64-setup.exe` from the release assets and verify its SHA-256 checksum against `SHA256SUMS.txt`.
2. Run `KRYTH_0.1.0_x64-setup.exe` and follow the installer prompts (default per-user install; paths containing spaces are supported).
3. Launch **KRYTH** from the Start Menu or Desktop shortcut.

## 3. First Launch & Startup Flow
- KRYTH displays its branded startup splash (`Establishing native connection`) while Rust initializes the window and spawns the packaged Python bridge (`kryth-bridge`).
- Typical cold/warm startup takes ~4.9–5.1 seconds (`555 ms` median first frame, `5,115 ms` median to interactive composer) because the single-file sidecar unpacks its Python environment on launch.
- **Honest Readiness Gating:** The main workspace only opens after `useKrythLifecycle` verifies IPC, process health, WebSocket handshake, protocol `1.0`, and agent service readiness.

## 4. Configure Provider & Workspace
1. On first launch (or via **Settings → Models & Keys**), choose your provider (for example **NVIDIA NIM**, **OpenAI**, or **Ollama**), enter your API key (stored in the OS Keyring, with protected TOML fallback), and click **Test & Save**.
2. Select or add a project folder under **Projects** in the left sidebar.

## 5. Run Your First Agent Task
1. Type a task in the composer, e.g.: `List the files in this workspace and summarize the project.`
2. Press **Enter** (`Shift+Enter` inserts a newline).
3. Watch compact tool pills (`List dir`, `Read`, `Edit`, `Bash`, `Browser`) and the final execution summary (`Task completed`).
