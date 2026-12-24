# KRYTH Startup Performance Audit (Baseline)

**Measured Binary:** `apps/desktop/src-tauri/target/release/kryth-desktop.exe` (`18,496,512` bytes)  
**Sidecar Binary:** `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` (`47,424,724` bytes, PyInstaller `--onefile`)  
**Sample:** 6 real release launches recorded in `%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log` (1 cold-ish first-of-session + 5 warm launches).

---

## 1. Measured Baseline Summary

| Metric | Run 1 | Run 2 | Run 3 | Run 4 | Run 5 | Run 6 | **Median** |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Total to WS Connected (`total_ws`)** | 9,981 ms | 8,101 ms | 8,865 ms | 8,238 ms | 8,072 ms | 7,963 ms | **8,170 ms** |
| **Tauri Setup (`tauri_setup_ms`)** | 640 ms | 406 ms | 401 ms | 375 ms | 496 ms | 376 ms | **404 ms** |
| **Sidecar Spawn Delay (`spawn_at`)** | 827 ms | 513 ms | 571 ms | 505 ms | 616 ms | 502 ms | **542 ms** |
| **PyInstaller Unpack + Import (`py_extract`)** | 3,816 ms | 2,918 ms | 2,881 ms | 2,666 ms | 2,707 ms | 2,721 ms | **2,801 ms** |
| **Bridge Bind (`bridge_bound_ms`)** | 3,408.4 ms | 3,079.7 ms | 3,825.5 ms | 3,221.9 ms | 3,120.1 ms | 3,083.8 ms | **3,161 ms** |
| **Service Ready (`service_ready_ms`)** | 2,068.9 ms | 1,659.7 ms | 1,689.7 ms | 1,910.3 ms | 1,702.1 ms | 1,726.4 ms | **1,714 ms** |
| **Agent Open (`agent_open_ms`)** | 820.1 ms | 464.4 ms | 447.9 ms | 484.4 ms | 448.8 ms | 466.1 ms | **465 ms** |

- **Desktop Process Memory:** `28.4–41.3 MB` working set (`kryth-desktop.exe`).
- **Python Import Profile (`python -X importtime -m kryth.bridge --describe`):** `2,758.7 ms` total (`kryth.bridge.service` `2,485.6 ms` -> `agent` `2,413.5 ms` -> `openai` `1,384.6 ms` + `tools.browser.manager` `565.5 ms` + `tools.mcp.client` `523.2 ms`).
- **Frontend Initial Bundle:** `dist/assets/index-*.js` = `1,091.07 kB` (`318.74 kB` gzip).

---

## 2. Prioritized Bottlenecks

### P0 — Critical Startup Blockers
1. **PyInstaller `--onefile` Self-Extraction + Defender Scan (`~2,801 ms` median, plus `1,822 ms` on `--describe` alone)**
   - **Location:** `apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe` (`47.4 MB`).
   - **Root cause:** Single-file PyInstaller bundle decompresses into `%TEMP%\_MEI*` on every launch.
   - **Bound:** Disk I/O + CPU decompression + Windows Defender scan.
2. **Eager Python Package Imports (`2,485.6 ms` in `.venv`, `>3s` inside PyInstaller)**
   - **Location:** `kryth/bridge/__init__.py:13` (`from kryth.bridge.service import KrythService`) and `agent/__init__.py:3` (`from agent.agent import Agent`).
   - **Root cause:** Importing `kryth.bridge` or `agent.events` eagerly loads `Agent`, `openai`, `tools.browser.manager`, and `tools.mcp.client` synchronously before the WebSocket server even binds.
   - **Bound:** CPU + filesystem stat/import overhead.

### P1 — Major Startup Delays
3. **Sidecar Spawn Waits for WebView2 + React Mount (`542 ms` median, `827 ms` cold)**
   - **Location:** `apps/desktop/src-tauri/src/lib.rs:3894` (`.setup()` does not spawn sidecar; waits for React `useKrythLifecycle` -> `invoke("start_bridge")`).
   - **Root cause:** Serialized Rust/WebView2/React startup before Python sidecar is even spawned.
   - **Fix:** Spawn `start_bridge_inner` asynchronously in `.setup()` using `detect_workspace_root()` so sidecar startup runs **in parallel** with WebView2 + React mount.
4. **Monolithic Frontend Main Bundle (`1,091.07 kB` / `318.74 kB` gzip)**
   - **Location:** `apps/desktop/src/kryth/KrythApp.tsx` (eagerly imports `KrythSettingsView`, `KrythManagementViews`, `KrythModals`) and `KrythExecutionView.tsx` (eagerly imports `KrythRightPanel` -> `@pierre/diffs`, `mermaid`).
   - **Fix:** `React.lazy` + `Suspense` for deferred views (`KrythSettingsView`, `KrythManagementViews`, `KrythRightPanel`, `KrythModals`, `OnboardingShell` when already onboarded).

### P2 — Noticeable Delays
5. **Sequential Lifecycle Verification RPCs (`useKrythLifecycle.ts:115-160`)**
   - **Location:** `apps/desktop/src/services/useKrythLifecycle.ts`.
   - **Fix:** Run `bridgeStatus()`, `getState()`, and `getConfig()` concurrently via `Promise.all`.
6. **Repeated `icacls.exe` Subprocesses & `100ms` Health Poll (`server.py:139-158`, `sidecar/mod.rs:615`)**
   - **Fix:** Harden `data_root` once with `(OI)(CI)F` inheritance instead of spawning `icacls.exe` 4 times; use `25ms` initial health poll for the first second.
