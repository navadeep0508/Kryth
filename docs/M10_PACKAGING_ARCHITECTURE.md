# KRYTH Desktop — M10 Packaging Architecture

Last updated: 2026-11-28  
Target platform: `x86_64-pc-windows-msvc`

---

## 1. Existing Development Startup Flow

1. `kryth-desktop.exe` (Tauri 2) launches and loads the React UI (`apps/desktop/src/App.tsx`).
2. When a workspace `cwd` is selected, React invokes `start_bridge(cwd)` over Tauri IPC.
3. `SidecarManager::start` in `apps/desktop/src-tauri/src/sidecar/mod.rs` attempts `app.shell().sidecar("kryth-bridge")`.
4. In development (`tauri:dev`), no packaged `kryth-bridge-x86_64-pc-windows-msvc.exe` exists, so `.spawn()` returns `os error 2` and falls back to `python -m kryth.bridge --ws --gui-launch --cwd <cwd> --data-root <appLocalDataDir>`.
5. Python writes `bridge.discovery.json` and `bridge.lock` to `<appLocalDataDir>` (`%LOCALAPPDATA%\com.kryth.desktop`).
6. Rust polls `GET /health` with `x-kryth-service-token`, validates `pid`, `serviceEpoch`, and `protocol`, and returns sanitized `BridgeInfo` (no token) to React.
7. React calls `bridge_connect`, and Rust opens the authenticated WebSocket connection (`x-kryth-service-token` header, never in URL) and forwards events over a Tauri `Channel`.

---

## 2. Target Production Startup Flow

1. User installs KRYTH Desktop via the Windows NSIS installer (`perMachine` or per-user configured in `tauri.conf.json`).
2. `kryth-desktop.exe` is installed alongside `kryth-bridge.exe` (bundled from `binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` via `bundle.externalBin`).
3. In release builds (`#[cfg(not(debug_assertions))]`):
   - `SidecarManager::start` resolves and spawns the bundled `kryth-bridge` sidecar via `app.shell().sidecar("kryth-bridge")`.
   - Production builds do **not** silently fall back to system `python`; if the bundled sidecar fails, `SidecarManager::start` returns a clear diagnostic error.
4. In debug builds (`#[cfg(debug_assertions)]`):
   - If the bundled sidecar binary is absent, `SidecarManager::start` continues to fall back to `python -m kryth.bridge` for developer workflows.

---

## 3. PyInstaller Mode Decision: One-File vs One-Folder

| Criterion | `--onefile` | `--onedir` |
|---|---|---|
| Tauri `externalBin` compatibility | **Native** — Tauri 2 `bundle.externalBin` bundles a single `<name>-<target-triple>.exe` directly next to the main executable. | Requires extra `bundle.resources` folder wiring and custom path resolution instead of `app.shell().sidecar(...)`. |
| Startup latency | Unpacks to `%TEMP%\_MEI*` on cold start (adds ~1–3s on Windows). | Faster cold start (already unpacked). |
| Antivirus / Defender | Signed/clean one-file binary is standard for Tauri sidecars; unsigned binaries may trigger SmartScreen regardless of mode. | Many loose `.pyd`/`.dll` files in install dir. |
| Update / Uninstall | Single file replaced/removed cleanly by NSIS. | Hundreds of files to replace/remove. |

**Decision:** Use **PyInstaller `--onefile`** producing `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe`, matching Tauri 2's native `bundle.externalBin: ["binaries/kryth-bridge"]` contract.

---

## 4. Python Dependency Inventory

From `pyproject.toml` (`kryth` `0.0.45`, Python `>=3.11,<3.15`):
- Core runtime & CLI: `click`, `pydantic`, `rich`, `prompt-toolkit`, `packaging`, `platformdirs`, `tomli-w`
- LLM & HTTP: `openai`, `httpx`, `tiktoken`
- Tools & MCP: `ddgs`, `fastmcp`, `mcp`
- Credentials: `keyring` (Windows Credential Locker backend)
- Internal KRYTH packages (`pyproject.toml` `[tool.setuptools.packages.find]`): `agent`, `client`, `config`, `context`, `hooks`, `kryth`, `prompts`, `safety`, `tools`, `ui`, `utils`, plus `main`.

### Native DLLs / Hidden Imports to Verify
- `tiktoken_ext.openai_public` (tiktoken BPE encodings)
- `keyring.backends.Windows` (Windows Credential Manager)
- `pydantic` / `pydantic_core` native extension (`.pyd`)
- `ssl` / `_ssl` / `certifi` CA bundle for HTTPS provider calls

---

## 5. Data & Security Boundaries

- **Installation directory** (`%ProgramFiles%\KRYTH\` or user install dir): Read-only binaries (`kryth-desktop.exe`, `kryth-bridge.exe`). Never store settings, logs, or discovery files here.
- **Runtime & discovery directory** (`%LOCALAPPDATA%\com.kryth.desktop\`): Holds `bridge.discovery.json`, `bridge.lock`, and WebView2 profile (`EBWebView`). Cleaned up on graceful exit.
- **User configuration & sessions** (`%APPDATA%` / `%LOCALAPPDATA%\kryth` via `platformdirs`): Holds `config.toml` and SQLite/JSON session history. API keys are stored via `keyring` where supported and never embedded in the binary, installer, or bridge CLI args.
- **Token boundary**: `serviceToken` is generated per bridge epoch, written with private permissions to `bridge.discovery.json`, read only by Rust, and sent in `x-kryth-service-token`. React never receives it.
