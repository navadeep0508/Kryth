# KRYTH Desktop Startup Performance Optimization Report

## 1. Executive Summary

- **Baseline Release Startup (`T0 -> WebSocket connected`):** `8,170 ms` median across 6 measured runs (min `7,963 ms`, max `9,981 ms`).
- **Optimized Release Startup (`T0 -> WebSocket connected`):** `6,112.5 ms` median across 6 measured runs (min `6,014 ms`, max `6,615 ms`) — **2,057.5 ms faster (-25.2%)**, with tight variance (`6,014–6,615 ms` vs `7,963–9,981 ms`).
- **Key Driver of Gain:** Eliminating eager `KrythService`/`Agent`/`openai`/`browser` imports from `kryth/bridge/__init__.py` and `agent/__init__.py` (**O1**) and deduplicating Windows `icacls.exe` ACL hardening (**O2**) cut packaged `bridge_bound_ms` from **`3,161 ms` median down to `1,153.55 ms` median (-63.5%)**.
- **Frontend Bundle Reduction:** Lazy-loading `KrythManagementViews`, `KrythModals`, and `KrythRightPanel` (**O4**) reduced the Vite main entry chunk from **`1,091.07 kB` (`318.74 kB` gzip)** to **`962.69 kB` (`288.34 kB` gzip)** (`-128.38 kB` raw / `-30.40 kB` gzip).
- **Remaining Dominant Bottleneck:** PyInstaller `--onefile` self-extraction (`py_extract_to_config_ms`) accounts for **`2,954 ms` median (~48% of total optimized boot time)** on the `82.26 MB` single-file sidecar executable. Moving the sidecar from `--onefile` to `--onedir` inside the NSIS installer is the next highest-leverage optimization (not performed here to preserve the existing single-binary Tauri `externalBin` contract).

---

## 2. Before vs. After Benchmark Comparison

Measurements were parsed from `%LOCALAPPDATA%\com.kryth.desktop\logs\startup.log` across 6 consecutive release launches of `apps/desktop/src-tauri/target/release/kryth-desktop.exe` using [parse_startup.py](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/parse_startup.py).

| Metric | Baseline (6 runs, median) | Optimized (6 runs, median) | Delta |
|---|---:|---:|---:|
| **Total `T0 -> bridge_connect` (`total_to_ws_ms`)** | **8,170 ms** (7,963–9,981) | **6,112.5 ms** (6,014–6,615) | **-2,057.5 ms (-25.2%)** |
| `tauri_setup` | 404 ms | 399 ms | -5 ms |
| `spawn_delay` (`T0 -> T_spawn`) | 542 ms | 538.5 ms | -3.5 ms |
| `py_extract` (`T_spawn -> config_loaded`) | 2,801 ms | 2,954 ms | +153 ms (`--onefile` grew 47.4 -> 82.26 MB) |
| `bridge_bound_ms` | **3,161 ms** | **1,153.55 ms** | **-2,007.45 ms (-63.5%)** |
| `service_ready_ms` | 1,714 ms | 1,580.3 ms | -133.7 ms |

### Optimized Run-by-Run Breakdown (`optimized_launches.json`)

| Run | `total_to_ws_ms` | `tauri_setup_ms` | `spawn_delay_ms` | `py_extract_to_config_ms` | `bridge_bound_ms` | `service_ready_ms` | `agent_open_ms` |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 6,615 ms | 445 ms | 579 ms | 3,017 ms | 1,267.6 ms | 1,815.6 ms | 708.6 ms |
| 2 | 6,419 ms | 396 ms | 551 ms | 3,051 ms | 1,186.5 ms | 1,697.8 ms | 626.3 ms |
| 3 | 6,035 ms | 397 ms | 518 ms | 2,963 ms | 1,036.6 ms | 1,580.1 ms | 486.7 ms |
| 4 | 6,014 ms | 401 ms | 551 ms | 2,945 ms | 1,024.1 ms | 1,565.1 ms | 482.5 ms |
| 5 | 6,029 ms | 383 ms | 508 ms | 2,887 ms | 1,120.6 ms | 1,580.5 ms | 464.1 ms |
| 6 | 6,190 ms | 412 ms | 526 ms | 2,939 ms | 1,254.0 ms | 1,534.6 ms | 459.8 ms |

Raw artifacts:
- [baseline_launches.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/baseline_launches.json)
- [optimized_launches.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/optimized_launches.json)
- [python_importtime_describe.log](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/python_importtime_describe.log)

---

## 3. Implemented Optimizations

1. **O1 — Lazy Package Exports in Python ([kryth/bridge/__init__.py](file:///c:/Users/navadeep/Documents/projects/kryth/kryth/bridge/__init__.py), [agent/__init__.py](file:///c:/Users/navadeep/Documents/projects/kryth/agent/__init__.py))**
   - Replaced eager top-level imports of `KrythService` and `Agent` with PEP 562 `__getattr__` lazy imports.
   - `python -X importtime -m kryth.bridge --describe` dropped from `2,758.7 ms` cumulative import time to `~7.7 ms`.
   - `kryth.bridge.server` now binds the WebSocket server before importing `openai`, `tools.browser.manager`, or `tools.mcp.client`.
2. **O2 — Single-ACL Directory Hardening ([kryth/bridge/server.py](file:///c:/Users/navadeep/Documents/projects/kryth/kryth/bridge/server.py))**
   - Added `_HARDENED_DIRS: set[Path]` cache so `icacls.exe` executes once per `data_root` directory (`(OI)(CI)F` inheritance) instead of 3 times per `_write_private_json` call.
3. **O3 — Adaptive Rust Health Poll Interval ([apps/desktop/src-tauri/src/sidecar/mod.rs](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src-tauri/src/sidecar/mod.rs))**
   - Changed `wait_for_health` sleep interval from fixed `100 ms` to `25 ms` for the first 40 attempts and `75 ms` thereafter.
   - Preserved lazy workspace-aware sidecar spawning (avoided blind `.setup()` pre-spawn because `krythStore.ts` may restore a user-selected `cwd` from `localStorage`, which differs from `detect_workspace_root_path()` and would cause kill+respawn).
4. **O4 — Frontend Parallel Lifecycle Checks, Perf Marks, and Code Splitting**
   - [useKrythLifecycle.ts](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/services/useKrythLifecycle.ts): Parallelized `krythNative.bridgeStatus()`, `krythClient.getState()`, and `krythClient.getConfig()` via `Promise.all`.
   - [index.react.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/index.react.tsx) & [KrythApp.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythApp.tsx): Added `performance.mark("kryth:js_boot")`, `performance.mark("kryth:react_mounted")`, `performance.mark("kryth:workspace_ready")`, and `performance.measure("kryth:boot_to_interactive", ...)`.
   - [KrythApp.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythApp.tsx) & [KrythExecutionView.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythExecutionView.tsx): Converted `KrythManagementViews`, `KrythModals`, and `KrythRightPanel` to `React.lazy` + `<React.Suspense fallback={null}>`.

---

## 4. Verification Results

| Check | Command | Outcome | Notes |
|---|---|---|---|
| Frontend Type Check | `npm run type-check` (`apps/desktop`) | **PASS** | 0 errors |
| Frontend Unit Tests | `npm test` (`apps/desktop`) | **PASS** | 4/4 tests passed (`vitest run`) |
| Vite Production Build | `npm run build` (`apps/desktop`) | **PASS** | Entry `index-nsPnoziq.js`: `962.69 kB` (`288.34 kB` gzip) |
| Sidecar Binary Build | `scripts/build_desktop_bridge.ps1` | **PASS** | Built `82.26 MB` exe; `--describe` smoke test passed (`warm_describe_ms=3015` due to `--onefile` extract) |
| Rust Unit Tests | `cargo test --lib --target-dir target/rc_check` (`apps/desktop/src-tauri`) | **PASS** | 103/103 passed |
| Release Desktop + NSIS | `npm run tauri:build` (`apps/desktop`) | **PASS** | Built `kryth-desktop.exe` and `KRYTH_0.1.0_x64-setup.exe` (`91.81 MiB`) |
| `cua-driver 0.85.0` E2E | Launched release `kryth-desktop.exe` | **PASS** | Splash (`optimized_splash.png`) -> Connected Workspace (`optimized_workspace.png`) -> Real agent prompt (`14 * 15` -> `210`) -> Lazy `KrythRightPanel` + WebView2 `about:blank` (`optimized_right_panel.png`); zero orphan processes |

---

## 5. Next-Step Recommendation (Beyond Current Scope)

To push `kryth-desktop.exe` cold/warm startup below `3 seconds`:
- **Switch `kryth-bridge` from PyInstaller `--onefile` to `--onedir`** bundled via Tauri `resources` + NSIS installer. That eliminates the `~2,954 ms` per-launch archive extraction (`py_extract_to_config_ms`) while keeping all Python/Rust/WebView2 behavior identical.
