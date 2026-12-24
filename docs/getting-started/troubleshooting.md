# Troubleshooting KRYTH Desktop

## Startup takes 5+ seconds
- **Why:** The packaged `kryth-bridge` sidecar uses PyInstaller `--onefile` (`82.26 MB`), which extracts its Python runtime into `%TEMP%` on launch (`~2.95 s` median).
- **Check:** Inspect `%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log` for `tauri_setup`, `bridge_bound_ms`, `ws_connected`, and `composer_interactive`.

## "Establishing native connection" fails or sidecar is missing
- Verify `binaries\kryth-bridge-x86_64-pc-windows-msvc.exe` exists in your installation directory.
- If the sidecar is missing or corrupted, KRYTH intentionally blocks the workspace rather than showing a broken shell. Reinstall using `KRYTH_0.1.0_x64-setup.exe` (your settings in `%LOCALAPPDATA%\com.kryth.desktop` are preserved during upgrades).

## Provider / API key errors
- Open **Settings → Models & Keys**, verify the **Base URL**, click **Test Connection**, and confirm your selected model is enabled.
- Remote free-tier endpoints (such as NVIDIA NIM) may experience transient queueing on multi-turn tool workflows.

## Workspace boundary / permission errors
- KRYTH blocks mutating file operations (`write`, `edit`, `multi_write`, `apply_patch`) outside the active workspace directory (`PathOutsideWorkspaceError`) unless explicitly approved. Select the intended root folder under **Projects**.

## Installer upgrade issues
- Close any running `kryth-desktop.exe` instances before running the installer.
- Uninstalling removes the application binaries while preserving user data under `%LOCALAPPDATA%\com.kryth.desktop`.
