# KRYTH Startup Optimization — Phase 2 Report

## 1. Summary of Outcomes

| Benchmark Metric | Phase 0 Baseline | Phase 1 Result | Phase 2 Result | Phase 2 vs. Phase 1 |
|---|---:|---:|---:|---:|
| **First visible frame (`react_mounted`)** | — | — | **555 ms** (P95 `600 ms`) | Meets `< 2 s` goal |
| **Python `bridge_bound_ms`** | 3,161 ms | 1,153.55 ms | **82.6 ms** (P95 `101.5 ms`) | **-92.8%** (`-1,071 ms`) |
| **`ws_connected` median** | 8,170 ms | 6,112.5 ms | **4,924 ms** (P95 `5,045 ms`) | **-19.4%** (`-1,188.5 ms`) |
| **`composer_interactive` (Full TTI)** | — | — | **5,115 ms** (P95 `5,269 ms`) | Cold `4,883 ms` / Warm `5,119 ms` |
| **Vite entry bundle** | 1,091.07 kB | 962.69 kB | **964.43 kB** (`288.92 kB` gzip) | +1.74 kB (`startupTrace.ts` + Suspense fallback) |

## 2. Provisional Goal Assessment

- **First visible frame `< 2 s`:** **PASS** (`555 ms` median, `600 ms` P95).
- **No frozen startup UI / No false readiness:** **PASS** (honest `useKrythLifecycle` verification gates `composer_interactive`).
- **Agent workspace interactive `< 5 s`:** **NEAR TARGET** (`4,883 ms` cold median, `5,115 ms` overall median, `4,801 ms` min).
- **Warm launch `< 3 s`:** **BLOCKED BY `--onefile` EXTRACTION** (`2,954 ms` PyInstaller `--onefile` unpack remains outside the app's Python/Rust/React code). Moving `kryth-bridge` to PyInstaller `--onedir` in NSIS is the recommended Phase 3 step to achieve `< 3 s` warm launches.

## 3. Verification Matrix

| Check | Outcome | Evidence |
|---|---|---|
| Frontend `npm run type-check` & `npm test` | **PASS** | 0 TS errors, 4/4 `vitest` passed |
| Rust `cargo test --lib --target-dir target/rc_check` | **PASS** | 103/103 passed |
| Sidecar rebuild (`scripts/build_desktop_bridge.ps1`) | **PASS** | `82.26 MB` exe, `--describe` passed |
| Release build (`npm run tauri:build`) | **PASS** | `kryth-desktop.exe` + `KRYTH_0.1.0_x64-setup.exe` (`91.81 MiB`) |
| 15-launch benchmark (`5 cold + 10 warm`) | **PASS** | [phase2_benchmark.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/phase-2/phase2_benchmark.json) |
| `cua-driver 0.85.0` E2E (TTI, tool task, lazy panel & Settings) | **PASS** | [workspace_ready.png](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/phase-2/workspace_ready.png), [first_action_tool_completed.png](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/phase-2/first_action_tool_completed.png), [deferred_settings_loaded.png](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/phase-2/deferred_settings_loaded.png) |
