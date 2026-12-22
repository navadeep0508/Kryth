# KRYTH Installation (Windows)

## System Requirements
- **OS:** Windows 10 or Windows 11 (x64)
- **WebView2:** Microsoft Edge WebView2 Runtime (pre-installed on Windows 11)
- **Network:** Required for cloud model providers and `search`/`fetch` tools

## Install from Release Installer
1. Download `KRYTH-Setup-v0.1.0-x64.exe` and `SHA256SUMS.txt`.
2. Verify the checksum:
   ```powershell
   Get-FileHash .\KRYTH-Setup-v0.1.0-x64.exe -Algorithm SHA256
   ```
3. Run the installer (current-user NSIS setup; no administrator rights required).
4. Launch **KRYTH** from the Start Menu or desktop shortcut.

> **Unsigned build notice:** Local builds are unsigned until signed with an Authenticode certificate, so Windows SmartScreen may display an unrecognized-publisher prompt.

## Build from Source
```powershell
npm --prefix apps/desktop run type-check
npm --prefix apps/desktop run build
npm --prefix apps/desktop run tauri:build
```
The output installer is generated at `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe`.
