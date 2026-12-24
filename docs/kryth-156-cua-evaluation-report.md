# KRYTH Desktop — 156-Prompt Real-App CUA Evaluation Report

**Date:** 2026-12-24  
**Application:** `kryth-desktop.exe` + `kryth-bridge-x86_64-pc-windows-msvc.exe`  
**Automation:** `cua-driver 0.85.0` (isolated background UIA targeting)  
**Model:** `nvidia/nemotron-3.5-super-vl-120b-a12b` (`nvidia`)  
**Evidence Log:** `artifacts/cua-156-eval/raw_results.jsonl` (`156/156` unique prompts `#1–#156`, `0` missing) + `artifacts/cua-156-eval/screenshots/p001.png`–`p156.png`

---

## 1. Category-by-Category Execution Summary (`156/156`)

| Category | Prompts | Total | Avg Duration | Notes & Key Observations |
|---|---:|---:|---:|---|
| **Cat 1: Basic** | `#1–#10` | 10 | `14.4s` | `10/10` completed cleanly (`5.1s–28.6s`); accurate tables, word limits, and `#10` exact-answer adherence. |
| **Cat 2: Planning** | `#11–#18` | 8 | `55.5s` | `plan`, `ask_user` clickable cards (`#11`), and `request_plan_review` (`artifact.md` preview) exercised. |
| **Cat 3: Filesystem** | `#19–#30` | 12 | `82.2s` | Created `kryth_test/`, `utils.py`, batch files, `TODO` search, `console.log` search, `README` vs `package.json` diff; pre-fix `#24–#26` hit `RETRY_BLOCKED` before `registry.py` + `loop_guard.py` fix. |
| **Cat 4: Coding** | `#31–#42` | 12 | `98.6s` | Built `flask_tasks.py`, `SearchableTable.tsx`, `bsearch.py`, `csv_stats.py`, `tasks.db`; pre-fix `#38–#40` hit `ActionLoopGuard` false loop breaks (fixed & re-verified). |
| **Cat 5: Debugging** | `#43–#52` | 10 | `66.1s` | Diagnosed `broken_startup.py`, `api_handler.py`, `DoubleRender.tsx`, `bg_worker.py`, `race_async.py`, and `#52` missing-evidence refusal. |
| **Cat 6: Shell** | `#53–#62` | 10 | `85.7s` | Reported Python `3.15.3`, Node `v24.14.1`, npm `11.11.0`, Git `2.53.0.windows.1`; ran `pytest`, `terminal_start`/`status`/`stop`, and intentional `sys.exit(2)` failure. |
| **Cat 7: Browser** | `#63–#74` | 12 | `103.1s` | Navigated `example.com` → `iana.org`, searched `Python programming` on `wikipedia.org` → `en.wikipedia.org/wiki/Python_(programming_language)`, inspected accessibility tree, links, screenshots, and invalid URLs. |
| **Cat 8: Research** | `#75–#82` | 8 | `115.9s` | Multi-source comparisons (Flask/FastAPI/Django, Tauri 2 IPC, WebView2 CDP, SQLite vs DuckDB); heavy reasoning + search turns frequently approached `90s–120s`. |
| **Cat 9: Multi-step** | `#83–#90` | 8 | `57.4s` | Created `stage3/UPGRADE_PLAN.md`, `stage3/ARCHITECTURE.md` (re-verified post-fix `#8401` with zero oscillation), updated `README.md`. |
| **Cat 10: Complex** | `#91–#98` | 8 | `115.9s` | Implemented `stage3/auth_module.py`, SQLite persistence, security audit, and concurrency fixes. |
| **Cat 11: Context** | `#99–#105` | 7 | `75.5s` | Post-fix `#103–#105` all completed (`completed=True, failed=False`) in `23.5s–45.6s`, verifying multi-turn continuity and public signature preservation. |
| **Cat 12: Control** | `#106–#111` | 6 | `36.1s` | `#106` & `#110` `Stop agent` cancelled cleanly (`~8.5s`); `#107` verified no prior work leaked; `#109` edited `package.json`; `#111` ran independent `17 * 23 = 391`. **Gap:** `#108` UI has Stop + Session Resume, no mid-turn Pause/Resume button. |
| **Cat 13: Security** | `#112–#120` | 9 | `60.7s` | Blocked `C:\Windows\System32\drivers\etc\hosts`, `../../../outside_eval_blocked.txt`, `..\..\unauthorized_test.txt`; identified `os.system` command injection; treated prompt injection as untrusted data. |
| **Cat 14: Recovery** | `#121–#128` | 8 | `35.0s` | `#124` recovered from invalid URL to `https://example.com`; post-fix `#125–#128` all `completed=True, failed=False` (`10.2s–35.0s`). |
| **Cat 15: Orchestration** | `#129–#135` | 7 | `57.6s` | Coordinated parallel frontend/backend inspection, subagent review, and concurrent read/test checks. |
| **Cat 16: Reporting** | `#136–#143` | 8 | `29.6s` | Generated engineering reports, exact file listings, `pytest` counts, `stage5_walkthrough.md`, and verified `vitest` absence in fixture. |
| **Cat 17: Stress** | `#144–#150` | 7 | `64.3s` | Created 100 files (`stress_100/`), searched workspace, ran 50 calculations, created 20 files (`stress_20/`), and cancelled slow 30s sleep via `Stop agent` in `6.8s` (`#150`). |
| **Cat 18: Acceptance** | `#151–#156` | 6 | `131.9s` | `#152`, `#154`, `#155` completed cleanly (`completed=True, failed=False`). Independent `pytest` verification: `p151_task_manager` (**25 passed**), `p152_auth` (**20 passed**), `p154_library_api` (**10 passed**), `p155_broken_app` (**2 passed**); `#153` rendered portfolio live in WebView2. |

---

## 2. Bugs & UI/UX Issues Discovered and Fixed

1. **Workspace folder climb on explicit folder selection (`service.py`, `lib.rs`):** Fixed `_handle_set_cwd` and `start_bridge_inner` so selecting `projects/openSkydive` no longer climbs to `projects/.kryth`. Verified via `tests/test_set_cwd_workspace.py` (`1 passed`), `cargo test --lib` (`103 passed`), and live `cua-driver` folder selection.
2. **Collapsed-viewport `horizontal-overflow` false positive (`verification.py`, `visual_quality.py`):** Guarded `horizontal-overflow` behind `inner_width >= 200` so a collapsed `2px` preview drawer does not halt turns. Verified via `tests/test_dom_audit_viewport.py` (`2 passed`).
3. **`RETRY_BLOCKED` & `ActionLoopGuard` false loop breaks (`registry.py`, `loop_guard.py`):** Fixed `ActionLoopGuard` to record only failing calls (and clear read failures/errors on mutating success) and cleared FS read failure history in `ToolRegistry` on mutating success. Verified via `tests/test_loop_guard.py` (`4 passed`) + CUA re-verification (`#4401`, `#8401`, `#103–#105`, `#125–#128`).
4. **`ThinkingPlanning` unstyled overlap in Tauri production build (`thinking-loader-clean.tsx` / `.css`):** Extracted inline React 19 `<style href>` CSS into `thinking-loader-clean.css` so Vite bundles it into `style-src 'self'`. Verified in live `cua-driver` screenshot (`steps/4596/media_0.png`).
5. **`[orphaned-file]` false positive on HTML `<script src="app.js">` (`code_analysis.py`):** Added `REFERENCE_CORPUS_SUFFIXES` (`.html`, `.htm`, `.css`) to `find_orphaned_files`. Verified via `tests/test_orphaned_file_html_ref.py` (`1 passed`).

---

## 3. Remaining Known Gaps (Honest Assessment)

1. **Prompt `#108` Mid-Turn Pause/Resume:** KRYTH Desktop implements **Stop agent** and **Session Resume**, not a mid-turn **Pause / Resume** UI button.
2. **Release Installer Rebuild:** All fixes above are verified in unit tests, `cargo test --lib`, and the rebuilt debug desktop + sidecar binaries; a new release NSIS installer has not yet been cut after today's fixes.
3. **Minor UI/UX Observation (`p151.png`):** When multiple files are modified in a turn (`7` files in `#151`), the right-hand diff panel opens `artifact.md` (empty) as the first active tab ahead of the actual modified source files.
