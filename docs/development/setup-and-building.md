# Development Setup, Testing & Packaging

## Prerequisites
- **OS:** Windows 10/11 x64
- **Python:** 3.11–3.14 + [`uv`](https://docs.astral.sh/uv/)
- **Node.js:** 22+ & `npm`
- **Rust:** Stable toolchain (`x86_64-pc-windows-msvc`) + Tauri 2 prerequisites (WebView2, MSVC Build Tools)

## 1. Environment Setup
```powershell
git clone https://github.com/navadeep0508/Kryth.git
cd kryth
uv venv .venv --python 3.11
uv pip install --python .venv/Scripts/python.exe -e ".[test]"
cd apps/desktop && npm ci
```

## 2. Running in Development
```powershell
# Terminal 1 / Tauri dev (starts Vite + Rust shell + Python sidecar)
cd apps/desktop
npm run tauri:dev
```

## 3. Running Tests
```powershell
# Python security regression
.venv\Scripts\python.exe -m pytest tests/agent-reliability/security/test_workspace_security.py -v

# Frontend type-check & unit tests
cd apps/desktop
npm run type-check
npm test

# Rust unit & integration tests
cd apps/desktop/src-tauri
cargo test --lib
```

## 4. Packaging the Release Installer
```powershell
# 1. Build standalone Python sidecar (apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe)
powershell -ExecutionPolicy Bypass -File scripts/build_desktop_bridge.ps1

# 2. Build release executable and NSIS installer (apps/desktop/src-tauri/target/release/bundle/nsis/)
cd apps/desktop
npm run tauri:build
```
