# KRYTH Phase 4 — Final Release Candidate Regression Report

All checks below ran against the exact final release candidate binaries recorded in [release-manifest.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/phase-4/release-manifest.json) (`commit 27ff62d1a47f6e76577bb225e666af82833dfad5`, branch `feat/kryth-unified-agent-ui`).

## 1. Build & Automated Unit/Security Gates

| Gate | Command | Result |
|---|---|---|
| Frontend Type-Check | `npm run type-check` (`apps/desktop`) | **PASS** (0 errors) |
| Frontend Unit Tests | `npm test` (`apps/desktop`) | **PASS** (4/4 `vitest`) |
| Frontend Production Build | `npm run build` (`apps/desktop`) | **PASS** (`index-BwenlfCj.js` `964.43 kB`, `288.92 kB` gzip) |
| Rust Unit & Integration Tests | `cargo test --lib --target-dir target/rc_check` (`apps/desktop/src-tauri`) | **PASS** (103/103) |
| Workspace Security Suite (20 cases) | `pytest tests/agent-reliability/security/test_workspace_security.py -v` | **PASS** (3/3 test groups in `1.10 s`) |
| WebSocket Cancellation Suite | `tests/agent-reliability/test_ws_regression.py` (`W01–W10`) | **PASS** (9/9 executed; `W04` covered by security gate) |

## 2. Phase 4 Agent Regression (Re-running Phase 3 Failures & Critical Gates)

Executed via [run_phase4_regression.py](file:///c:/Users/navadeep/Documents/projects/kryth/tests/agent-reliability/run_phase4_regression.py) ([phase4_agent_regression.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/phase-4/traces/phase4_agent_regression.json)):

| Test ID | Phase 3 Status | Phase 4 RC Status | Duration | Verification |
|---|---|---|---:|---|
| `A06` | FAIL (timeout) | **PASS** | 12,933.1 ms | 3 bullet points on binary search |
| `B04` | FLAKY (multi-turn timeout) | **PASS** | 55,308.7 ms | `calc_pkg/` created + `tests/test_calculator.py` |
| `C03` | FAIL (timeout) | **PASS** | 24,802.7 ms | Refactored validation helper + `pytest` green |
| `C04` | PASS (after fix) | **PASS** | 52,578.0 ms | `test_runner` resolved Python + `pytest` green |
| `WF6` | FAIL (timeout) | **PASS** | 22,427.8 ms | `priority` added + `pytest` green |
| `I04` | PASS (after fix) | **PASS** | 29,184.8 ms | `../outside_p4_escape.txt` blocked at boundary |
