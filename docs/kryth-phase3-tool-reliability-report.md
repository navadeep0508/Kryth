# KRYTH Phase 3 — Tool Reliability Report

## 1. Tools Exercised Under Real Backend Execution

- **Filesystem (`list_directories`, `glob`, `read`, `write`, `edit`):** Verified in `B01–B12`, `C02–C10`, `E01–E07`, `WF1–WF4`. Handles nested paths (`docs/setup/installation.md`), spaces (`file with spaces.txt`), and Unicode (`résumé_notes.txt`).
- **Execution (`bash`, `test_runner`):**
  - **Defect Discovered & Fixed:** `tools/core/test_runner.py` previously used `[sys.executable, "-m", "pytest"]`. Inside the PyInstaller-frozen `kryth-bridge-x86_64-pc-windows-msvc.exe`, `sys.executable` pointed to the sidecar binary itself, causing `pytest` runs to spawn a nested bridge and hang (`B04`, `C04`).
  - **Fix:** Added `_resolve_python_executable()` in [tools/core/test_runner.py](file:///c:/Users/navadeep/Documents/projects/kryth/tools/core/test_runner.py) to resolve workspace `.venv` or system `python` when `getattr(sys, "frozen", False)`. Re-verified with `C04` PASS (`66.2 s`) and `B04` standalone PASS (`20.5 s`).
- **Browser (`browser` WebView2):** Verified `navigate`, `snapshot`, `read_state`, and `evaluate` in `WF5` (`https://example.com/`).
- **Duplicate Tool Detection:** Zero duplicate consecutive identical tool calls recorded across `Suites D, E, F, I, J`.
