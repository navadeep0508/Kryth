# KRYTH Phase 2 Time-to-Interactive (TTI) Audit

## 1. Scope & Methodology

- **Baseline Reference:** Phase 1 release executable (`6,112.5 ms` median to WebSocket connection; `1,153.55 ms` `bridge_bound_ms`; `962.69 kB` Vite entry chunk).
- **Phase 2 Sample:** 15 release launches (`5 cold` + `10 warm`) of `apps/desktop/src-tauri/target/release/kryth-desktop.exe` using shared `startup_trace_id` + monotonic Rust `elapsed_ms` milestones (`startup.milestone`), plus end-to-end `cua-driver 0.85.0` verification.
- **Raw Data:** [phase2_benchmark.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/startup-performance/phase-2/phase2_benchmark.json).

## 2. Complete Startup Timeline (15 Release Launches)

| Milestone | Median (ms) | P95 (ms) | Min (ms) | Max (ms) | Owner |
|---|---:|---:|---:|---:|---|
| `T0` Process launch | 0 | 0 | 0 | 0 | Windows / Tauri |
| `tauri_setup_ms` | 432 | 478 | 365 | 486 | Rust (`lib.rs`) |
| `react_mounted` (First visible splash frame) | **555** | 600 | 475 | 619 | React (`KrythApp.tsx`) |
| `bridge_bound_ms` (Python WS socket bound) | **82.6** | 101.5 | 77.5 | 1,311.3* | Python (`server.py`) |
| `agent_open_ms` | 449.6 | 465.7 | 437.8 | 470.0 | Python (`service.py`) |
| `service_ready_ms` | 1,518.4 | 1,577.8 | 1,473.4 | 1,586.5 | Python (`server.py`) |
| `start_bridge_ms` | 4,315 | 4,443 | 4,110 | 5,701 | Rust (`sidecar/mod.rs`) |
| `ws_connected` | **4,924** | 5,045 | 4,624 | 6,311 | Rust + TS (`krythClient.ts`) |
| `session_ready` | **4,929** | 5,049 | 4,642 | 6,324 | TS (`krythClient.ts`) |
| `workspace_data_ready` (`listSessions` + `providerList`) | **5,053** | 5,200 | 4,764 | 6,494 | TS (`krythStore.ts`) |
| `workspace_ready` / `composer_interactive` | **5,115** | 5,269 | 4,801 | 6,546 | React (`KrythApp.tsx`) |

\* `1,311.3 ms` on Cold Run 1 was the one-time creation of `.acl_hardened` via `icacls.exe`; all 14 subsequent runs bound in `77.5–101.5 ms`.

### Cold vs. Warm TTI & Resource Footprint

- **Cold launches (5 runs):** `composer_interactive` median **`4,883 ms`** (min `4,801 ms`, max `6,546 ms`).
- **Warm launches (10 runs):** `composer_interactive` median **`5,119.0 ms`** (min `4,905 ms`, max `5,269 ms`).
- **Memory & Processes (settled at `composer_interactive`):**
  - `kryth-desktop.exe`: `28.7–29.0 MB` WS
  - `kryth-bridge-x86_64-pc-windows-msvc.exe`: `138.6–145.5 MB` WS
  - `msedgewebview2.exe`: `12` processes (main shell only; internal browser & terminal stay unloaded until opened).

## 3. Audit Findings & Resolved Bottlenecks

1. **Eager `python-docx` & `tiktoken` imports in `utils/`:** `utils/paths.py` imported `docx` (`110 ms` in `.venv`) and `utils/text.py` imported `tiktoken` (`6.14 ms` in `.venv`) on every `kryth.bridge.server` import. Moved both to lazy function-scope imports (`kryth.bridge.server` `.venv` import dropped from `573.98 ms` to `405.98 ms`, `-29.3%`).
2. **Per-launch `icacls.exe` spawn before socket bind:** `_harden_private_permissions` in [server.py](file:///c:/Users/navadeep/Documents/projects/kryth/kryth/bridge/server.py) previously cached only in-memory per process, spawning `icacls.exe` on every boot before `asyncio.start_server`. Persisting `.acl_hardened` cut `bridge_bound_ms` from `1,153.55 ms` to `82.6 ms` (`-92.8%`).
3. **Artificial `450 ms` splash floor for returning users:** Removed the forced `450 ms` delay in [KrythApp.tsx](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/kryth/KrythApp.tsx) once `connected && lifecycle.canRenderWorkspace`.
4. **Startup RPC storm & duplicate `getConfig()`:** Split `connect()` hydration in [krythStore.ts](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/services/krythStore.ts) into critical (`listSessions` + `providerList`) and deferred (`+800 ms`: checkpoints, memories, MCP, skills, config), and removed the redundant `get_bridge_status` IPC after `start_bridge` in [krythClient.ts](file:///c:/Users/navadeep/Documents/projects/kryth/apps/desktop/src/services/krythClient.ts).
5. **Suspense Fallback Polish:** Replaced `fallback={null}` on `KrythManagementViews` with a light-mode `Loading view…` fallback so lazy-loaded Settings/Automations/Skills/Memory tabs never flash blank.
