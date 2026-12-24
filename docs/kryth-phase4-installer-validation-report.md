# KRYTH Phase 4 — Final NSIS Installer Validation Report

## 1. Installer Under Test

- **Artifact:** `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` (`91.81 MiB`)
- **Configuration:** `installMode: "currentUser"`, `compression: "zlib"`, `nsis/hooks.nsh`.
- **Isolated Test Target:** `%TEMP%\KRYTH Phase4 Install Test` (path containing spaces).

## 2. Verified Scenarios

| Scenario | Outcome | Evidence |
|---|---|---|
| Fresh silent install (`/S /D=<path with spaces>`) | **PASS** | `install_exit=0`; placed `kryth-desktop.exe`, `uninstall.exe`, and `binaries\kryth-bridge-x86_64-pc-windows-msvc.exe` |
| First launch from installed path with spaces | **PASS** | `1_installed_launch_interactive=True` (`composer_interactive` logged) |
| Upgrade over existing installation with user data | **PASS** | `2_upgrade_exit=0`; `%LOCALAPPDATA%\com.kryth.desktop` preserved |
| Missing sidecar failure handling | **PASS** | `3_missing_sidecar_detected=True`, `workspace_blocked=True` (no false readiness) |
| Silent uninstall & cleanup | **PASS** | `4_uninstall_exit=0`, `exe_gone=True`, `user_data_preserved=True` |
