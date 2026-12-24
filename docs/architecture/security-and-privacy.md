# Security & Privacy Model

## 1. Workspace Boundary & Approval Enforcement
- **Canonical Path Resolution:** `utils/paths.py` (`resolve_path`) and `tools/base.py` (`ToolInvocation.resolve_path`) resolve paths canonically (`Path.resolve()`) and reject relative traversals (`../`, `..\`), UNC paths, and NTFS junctions/symlinks pointing outside the active workspace.
- **Fail-Closed Gates:** `tools/registry.py` and `safety/approval.py` do not pre-approve `outside_paths`; unapproved out-of-workspace mutations fail closed even under permissive policies (`AUTO`/`YOLO`).
- **Tauri Capability Model:** Native Tauri commands follow deny-by-default allowlists; service tokens (`serviceToken`) are sent in native Rust headers and never exposed in frontend state or URLs.

## 2. Credential Storage
- Provider API keys are stored in the **OS Keyring** (Windows Credential Manager via `keyring`), with user-only protected TOML fallback (`icacls` `(OI)(CI)F` on Windows, tracked via `.acl_hardened` in `data_root`).

## 3. Data Flow & Privacy
- **Local:** Session history, checkpoints, logs (`%LOCALAPPDATA%\com.kryth.desktop\logs\`), and workspace files remain on your machine. KRYTH includes **no built-in analytics or telemetry**.
- **External Model Providers:** When you submit a prompt, your prompt, conversation context, tool outputs (including file snippets or browser page text inspected by the agent), and tool definitions are sent to the configured model provider API (e.g., NVIDIA NIM, OpenAI, or a local Ollama/LM Studio server).
- **Secrets in Logs:** Startup and error traces redact API keys (`nvapi-...`, `sk-...`), and credentials are never serialized to frontend `BridgeInfo`.
