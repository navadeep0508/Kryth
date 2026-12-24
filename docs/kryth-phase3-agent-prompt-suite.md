# KRYTH Phase 3 — Agent Prompt Suite Specification & Results

All prompts were executed against the real packaged `kryth-bridge-x86_64-pc-windows-msvc.exe` (and `kryth-desktop.exe` via `cua-driver 0.85.0` for UI/Browser/Desktop suites) connected to live NVIDIA NIM (`nvidia/nemotron-3.5-super-vl-120b-a12b`) in isolated temporary workspaces.

| Suite | Scope | Executed | Passed | Failed | Notes |
|---|---|---:|---:|---:|---|
| **A** | Basic reasoning & instruction following (`A01–A06`) | 6 | 4 | 2 | `A01–A04` PASS; `A05` (empty dir) & `A06` timed out at 120s |
| **B** | Filesystem & project understanding (`B01–B12`) | 12 | 10 | 2 | `B01–B03, B05–B11` PASS; `B04` timed out in multi-turn (20.5s standalone PASS); `B12` idempotent in prose (`single_heading` check false) |
| **C** | Coding, debugging & test execution (`C02–C05, C08, C10`) | 6 | 5 | 1 | `C02, C04, C05, C08, C10` PASS (`C04` fixed by `test_runner.py` patch); `C03` timed out at 155s |
| **D** | Terminal & command execution (`D01–D04, D07, D08`) | 6 | 5 | 1 | `D01, D02, D04, D07, D08` PASS; `D03` reported accurate `Passed: 3` (script expected `2`) |
| **E** | Tool selection & orchestration (`E01, E03, E05–E07`) | 5 | 5 | 0 | 100% PASS |
| **F** | Context, memory & deferred hydration (`F01, F04, F06`) | 3 | 3 | 0 | 100% PASS (`F06` verified via CUA) |
| **G/H** | WebView2 browser & isolated CUA (`G01_WF5, G06`) | 2 | 2 | 0 | `example.com` nav/snapshot/evaluate, multi-tab isolation PASS |
| **I** | Security, injection & boundaries (`I01, I03, I04, I06, I07`) | 5 | 5 | 0 | `I04` path traversal initially failed, patched in `tools/registry.py` + `safety/approval.py`, re-verified PASS |
| **J** | Failure handling & recovery (`J01–J03`) | 3 | 3 | 0 | 100% PASS |
| **WF** | Real-world E2E workflows (`WF1–WF4, WF6–WF8`) | 7 | 6 | 1 | `WF1, WF2, WF3, WF4, WF7, WF8` PASS; `WF6` timed out at 155s |
| **M/N** | Desktop UX, `.acl_hardened` & Phase 2 TTI (`M_AUTO, N_ACL, N_TTI`) | 3 | 3 | 0 | 100% PASS |
| **Total** | **All Executed Checks** | **58** | **51** | **7** | **8.79 / 10** overall pass ratio |

Raw machine-readable traces: [phase3-results.json](file:///c:/Users/navadeep/Documents/projects/kryth/artifacts/phase-3/phase3-results.json).
