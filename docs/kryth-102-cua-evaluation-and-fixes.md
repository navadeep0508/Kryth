# KRYTH Desktop — CUA Evaluation (#1–#102) & Root-Cause Fixes Report

**Date:** 2026-12-24  
**Scope:** Live `cua-driver` evaluation of Prompts `#1–#102` (Categories 1–11) inside `kryth-desktop.exe` using disposable workspace `fixture-sample-app`, followed by root-cause fixes and CUA re-verification.

---

## 1. Evaluation Summary (Prompts #1–#102)

- **Prompts executed via `cua-driver`:** `102` unique prompts (`#1–#102`, Categories 1–11) + `4` targeted CUA re-verification runs (`#2401`, `#3801`, `#4401`, `#8401`).
- **Category 1 (`#1–#10`):** `10/10` completed cleanly (`5.1s–28.6s`), accurate answers and instruction adherence.
- **Category 2 (`#11–#18`):** `plan` and `ask_user` interactive option cards rendered and worked; `request_plan_review` opened `artifact.md` in the right panel.
- **Categories 3–4 (`#19–#42`):** Created real files (`kryth_test/flask_tasks.py`, `kryth_test/utils.py`, `src/SearchableTable.tsx`, `tasks.db`), but **24 turns across `#24–#99`** were interrupted by `RETRY_BLOCKED` / `ActionLoopGuard` (`repeated_failing_call` / `oscillating_errors`).
- **Categories 5–8 (`#43–#82`):** Debugging, PowerShell checks, and live WebView2 browser automation (`example.com`, `wikipedia.org` search for `Python programming` navigating to `https://en.wikipedia.org/wiki/Python_(programming_language)`, `get_elements`, `click`, `snapshot`) worked in the real embedded browser; several turns hit the runner's `90s` timeout due to model reasoning latency (`~35–40s` thought + multi-tool steps).

---

## 2. Defects Discovered & Fixed

| # | Defect | Root Cause | Fix Applied | Verification |
|---|---|---|---|---|
| 1 | **Explicit project folder climbed to parent `projects/`** | `_handle_set_cwd` (`kryth/bridge/service.py`) and `start_bridge_inner` (`apps/desktop/src-tauri/src/lib.rs`) walked up to parent `.kryth`/`.git` on explicit folder selection. | Removed ancestor climb on explicit valid directories in `_handle_set_cwd` and `start_bridge_inner`. | `tests/test_set_cwd_workspace.py` (`1 passed`), `cargo test --lib` (`103 passed`), live `cua-driver` selection of `openSkydive`. |
| 2 | **`[horizontal-overflow]` false positive (`innerWidth=2`)** | `audit_dom_payload` (`agent/harness/verification.py`) and `evaluate_visual_quality` (`agent/harness/visual_quality.py`) checked `scrollWidth > innerWidth` even when the preview pane was collapsed (`innerWidth=2`). | Guarded `horizontal-overflow` behind `inner_width >= 200`. | `tests/test_dom_audit_viewport.py` (`2 passed`). |
| 3 | **`RETRY_BLOCKED` & `ActionLoopGuard` false loop breaks (`24` turns affected)** | (a) `ToolRegistry` did not clear prior `read`/`list_directories`/`glob`/`grep` failure fingerprints when a mutating tool (`write`, `edit`, etc.) succeeded. (b) `ActionLoopGuard.record_call` appended **all** calls (including successful ones) to `_calls` and `record_result(success=True)` never removed them, causing `repeated_failing_call` on normal re-reads. | Cleared FS read failure history on mutating tool success in `tools/registry.py`; updated `ActionLoopGuard` in `agent/harness/loop_guard.py` to track only failing calls and clear prior read failures/errors on mutating success. | `tests/test_loop_guard.py` + `tests/tool_certification/test_file_and_shell_tools.py` (`9 passed` combined); rebuilt sidecar and re-verified `#4401` and `#8401` via `cua-driver` with zero `RETRY_BLOCKED` / oscillation breaks. |
| 4 | **`ThinkingPlanning` unstyled overlapping text in desktop build** | `ThinkingLoader` (`apps/desktop/src/components/ui/thinking-loader-clean.tsx`) used inline React 19 `<style href=... precedence=...>` which did not apply in the Tauri `tauri.localhost` build, leaving `leaving` and `shown` spans unstyled side-by-side. | Extracted styles to `apps/desktop/src/components/ui/thinking-loader-clean.css` and imported it normally so Vite bundles it into `style-src 'self'`. | `npm run build` + `cargo build --features custom-protocol` succeeded; live `cua-driver` screenshot (`steps/4596/media_0.png`) confirmed styled white pill + blue ray spinner + clean `Planning` label. |

---

## 3. Remaining Scope
- Prompts `#103–#156` (Categories 11–18) have not yet been executed in this evaluation run and are ready to run next if desired (`run_stage3.py`–`run_stage6.py`).
