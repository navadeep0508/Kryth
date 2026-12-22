# KRYTH Desktop — Windows Installation Guide

## Prerequisites

- **OS**: Windows 10/11 (64-bit, `x86_64`)
- **WebView2 Runtime**: Pre-installed on Windows 11 and most Windows 10 systems.
- **No developer tools required**: The packaged NSIS installer bundles `kryth-desktop.exe` and `kryth-bridge.exe` (standalone Python bridge).

## Building from Source (Maintainers)

1. Build the standalone Python sidecar:
   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop_bridge.ps1
   ```
   This produces `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` inside an isolated `uv` virtual environment.

2. Build the Tauri release & NSIS installer:
   ```powershell
   cd apps/desktop
   npm ci
   npm run tauri:build
   ```
   Output: `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe`.

## Installing

1. Run `KRYTH_0.1.0_x64-setup.exe` (`installMode: "currentUser"` — no Administrator elevation required).
2. Launch **KRYTH** from the Start Menu.
3. Click **Open Folder...** to select a repository workspace.

## Data & Log Locations

- **Application installation**: `%LOCALAPPDATA%\Programs\KRYTH\` (read-only binaries; no user settings or project files are stored here).
- **Bridge discovery & WebView2 state**: `%LOCALAPPDATA%\com.kryth.desktop\` (`bridge.discovery.json`, `bridge.lock`, `EBWebView`).
- **KRYTH configuration & session history**: `%APPDATA%\kryth\` / `%LOCALAPPDATA%\kryth\` (`config.toml`, sessions).

## Troubleshooting

- **Status bar shows `Disconnected` with an error**: Hover the error message in the status bar and click **Retry**. In production builds, KRYTH Desktop requires the bundled `kryth-bridge.exe` sidecar and does not fall back to system Python.
- **Stale lock or discovery file after crash**: Closing KRYTH cleans up `bridge.discovery.json`. If a previous instance crashed, relaunching automatically recovers stale locks.
- **Uninstall**: Use Windows **Installed Apps** / **Add or Remove Programs** to uninstall KRYTH. User workspace repositories and configuration in `%LOCALAPPDATA%\kryth\` are preserved.
