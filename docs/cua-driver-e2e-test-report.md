# CUA-Driver Native Desktop E2E Test Report

**Application:** `kryth-desktop.exe` (Tauri 2 + React + TypeScript + WebView2, `pid 6520`, window `1705426`)  
**Driver:** `cua-driver 0.85.0` (isolated background UIA + virtual cursor overlay)  
**Backend:** `kryth-bridge` (`protocol 1.0`, `nvidia/nemotron-3.5-super-vl-120b-a12b`)

---

## 1. Tests Executed & Results

| Test ID | Scenario | Outcome | Key Observations & Evidence |
|---|---|---|---|
| **T1 — Native Launch & Attachment** | Attached to `kryth-desktop.exe` (`pid 6520`), verified window bounds (`1602×1039`), bridge connected status, zero startup crash | **PASS** | `artifacts/cua-driver/startup/01_initial_attached.png`, `02_new_task_workspace.png` |
| **T2 — UI Navigation & Search Modal** | Tested `New Task`, `Search` (`"youtube"` -> 27 results), `Automations`, `Skills & Plugins` (`Skills` + `MCP Servers`), `Memory & Checkpoints`, `Settings` (`General`, `Models & Keys`, `Agent`, `Advanced` -> `Doctor`) | **PASS** | `artifacts/cua-driver/inventory/01_search_modal.png` through `10_settings_advanced_doctor.png` |
| **T3 — Simple Agent Interaction (Test A)** | Sent `"What is 17 * 23? Reply with just the number and one short sentence."` through visible composer; verified streaming, reasoning (`Thought for 882ms`), answer (`391`), and `Task completed · 26,544 tokens` | **PASS** (2 UI defects fixed) | `artifacts/cua-driver/agent/02_testA_initial_submit_bug.png`, `03_testA_completed.png` |
| **T4 — Multi-File Create, Modify & Verify (Tests C/D/E)** | Created `math_utils.py`, `test_math_utils.py`, and `pyproject.toml` in isolated temp sandbox (`%TEMP%\kryth-e2e-sandbox`), executed `python -m unittest discover` (6 tests OK), inspected grouped `Changed 3 files +33 -1`, expanded inline diff preview, expanded failed intermediate `Write` error, verified `Open diff` in right panel | **PASS** (4 UI/store defects fixed) | `artifacts/cua-driver/agent/04_testCDE_split_diff_and_running.png`, `05_inline_diff_preview.png`, `06_multi_file_edit_and_verify.png`, `07_expanded_error_tool_row.png` |
| **T5 — WebView2 Internal Browser** | Opened Live Browser panel, created new tab (`+`), navigated to `https://example.com`, verified tab switching, `Back`/`Forward`/`Reload` states, closed tab, collapsed panel | **PASS** (1 tab-title defect fixed) | `artifacts/cua-driver/browser/01_browser_open.png`, `02_browser_example_domain_tabs.png` |
| **T6 — Runtime Disconnect & Recovery** | Observed `"Connection to KRYTH Runtime lost"` checklist after Vite HMR reload; clicked `Retry connection` and verified full reconnection to workspace | **PASS** | `artifacts/cua-driver/startup/03_runtime_connection_recovery.png` |
| **T7 — 5-Resolution Responsive Audit** | Resized `kryth-desktop.exe` (`hwnd 1705426`) to `1024×768`, `1280×800`, `1366×768`, `1440×900`, `1920×1080` and verified zero horizontal overflow or clipping | **PASS** | `artifacts/cua-driver/viewports/01_1024x768.png` through `05_1920x1080.png` |

---

## 2. Defects Discovered & Fixed

1. **`KrythMarkdown.tsx`:** `preprocessFileRefs` matched paths inside inline code spans and existing markdown links, rendering `[path] (kryth-file:...)` artifacts. Fixed by skipping `` `...` `` and `[...](...)` segments.
2. **`KrythExecutionView.tsx`:** Duplicate `✓ Completed` pill rendered directly above `KrythRunSummaryFooter`. Fixed by hiding the pill when `!agentRunning && executionPhase === "Completed"`.
3. **`KrythExecutionView.tsx`:** Initial prompt submission flashed `✓ Completed` before `agent_start` arrived. Fixed by requiring `activeAssistant || store.lastRunSummary || lastMsg?.role === "system"` before computing `"Completed"`.
4. **`KrythExecutionView.tsx`:** Intermediate self-corrected tool errors marked the entire final run as `Failed`. Fixed by evaluating final `runFailed` state from `lastRunSummary.interrupted`, terminal `system` errors, or unrecovered terminal tool failures.
5. **`KrythExecutionView.tsx`:** Historical `read` / `edit` calls without `args.path` showed `Read read`; `list_directories` matched `grep`/`glob` first. Fixed in `toolDisplayMeta`.
6. **`krythStore.ts`:** Multi-turn `text_delta` after tool execution concatenated without whitespace (`pass.The root cause`). Fixed by inserting `\n\n` when appending a new non-streaming text turn.
7. **`KrythRightPanel.tsx`:** File/diff tabs defaulted to `"split"` mode, duplicating raw unified diff text in a narrow right column. Fixed to default `"source"` for code/diff tabs.
8. **`KrythApp.tsx`:** Search modal `Esc` badge was a non-clickable `<kbd>`. Fixed to `<button type="button" onClick={closeSearch}>`.
9. **`KrythManagedBrowser.tsx`:** New `about:blank` tab briefly showed raw 32-char hex CDP target ID. Fixed `tabTitle()` to fall back to `"New tab"`.

---

## 3. Regression Checks Executed

- `npm run type-check` (`apps/desktop/`): **Passed** (exit code `0`)
- `npm test` (`vitest run` in `apps/desktop/`): **Passed** (`4/4` tests)
- `npm run build` (`vite build` in `apps/desktop/`): **Passed** (exit code `0`, `21.47s`)
- `python -m kryth.bridge --describe`: **Passed** (exit code `0`, protocol `1.0`)
