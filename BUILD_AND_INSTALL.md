# KRYTH Desktop — Build & Install Guide (Windows 10/11)

## 1. Prerequisites

- **OS:** Windows 10 or Windows 11 (x64) with Microsoft Edge WebView2 Runtime installed
- **Node.js:** v20+ / npm 10+
- **Rust Toolchain:** Rust `>= 1.85` (`x86_64-pc-windows-msvc` MSVC target) + Visual Studio C++ Build Tools + Windows 10/11 SDK (`mt.exe` included for running Windows library tests)
- **Python Environment:** Local `.venv` at repo root (`C:\Users\navadeep\Documents\projects\kryth\.venv\Scripts\python.exe`) for development mode, or packaged PyInstaller sidecar at `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` for release bundles

## 2. Verification Commands

### Frontend (run inside `apps/desktop`)
```powershell
npm install
npm run type-check
npm test
npm run build
```

### Rust / Tauri (run inside `apps/desktop/src-tauri`)
```powershell
cargo check
cargo test --bin kryth-desktop
```
For full 94-test library verification on Windows (embedding Common Controls v6 for `TaskDialogIndirect` and putting `.venv\Scripts` on `PATH` for the live sidecar test):
```powershell
cargo test --lib --no-run
# Embed CommonControls v6 manifest into target\debug\deps\kryth_desktop_lib-*.exe via mt.exe, then run with .venv\Scripts in PATH
```

### Python Backend (run from repo root)
```powershell
.\.venv\Scripts\python.exe -m kryth.bridge --describe
.\.venv\Scripts\python.exe -m pytest tests/test_visual_quality_tokens.py tests/test_openwork_bridge_rpcs.py tests/test_bridge_service.py tests/test_desktop_bridge_contract.py -q --tb=short
```

## 3. Running in Development

Ensure port `1420` is free (`Get-NetTCPConnection -LocalPort 1420`), then from `apps/desktop`:
```powershell
npm run tauri:dev
```

## 4. Building Windows Production Installer

From `apps/desktop`:
```powershell
npm run tauri:build
```

Generated release artifacts:
- **Executable:** `apps/desktop/src-tauri/target/release/kryth-desktop.exe` (`14,377,984` bytes)
- **Packaged Sidecar:** `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` (`44,382,023` bytes)
- **Windows NSIS Installer:** `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe` (`49,170,168` bytes / `46.89 MiB`)

## 5. Installation Steps

1. Run `apps/desktop/src-tauri/target/release/bundle/nsis/KRYTH_0.1.0_x64-setup.exe`.
2. Complete the Windows NSIS setup wizard to install `KRYTH` alongside its bundled `kryth-bridge` sidecar.
3. Launch **KRYTH**. The desktop shell launches independently without any cloud login, automatically starts `kryth-bridge`, opens your workspace, and lets you configure model providers (such as NVIDIA NIM or Ollama) in **Settings**.
