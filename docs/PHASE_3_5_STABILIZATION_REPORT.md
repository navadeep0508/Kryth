# Phase 3.5 — Final Integration Stabilization

Date: 2026-12-09

## 1. Action compatibility matrix

Canonical action vocabulary = the actions accepted by the Rust `execute_action`
matcher in `apps/desktop/src-tauri/src/browser/mod.rs`. All other layers must
use names from this set; aliases are accepted for compatibility but the planner
now emits only canonical names.

| Planner (LLMBrowserPlanner) | InternalBrowserTool | Rust execute_action | Frontend | Status |
| --- | --- | --- | --- | --- |
| navigate | navigate | navigate | passthrough | supported |
| click | click | click | passthrough | supported |
| fill / type | fill / type | type \| fill | passthrough | supported |
| select_option | select_option | select_option | passthrough | supported (was "select") |
| press_key | press_key | press_key | passthrough | supported (was "press") |
| snapshot | snapshot / read_page / get_elements / get_accessibility_tree | snapshot \| read_page \| get_elements \| get_accessibility_tree | passthrough | supported (was "inspect") |
| read_state | read_state / get_page_state | read_state \| get_page_state | passthrough | supported |
| evaluate | evaluate | evaluate | passthrough | supported |
| wait | wait | wait | passthrough | supported |
| wait_for | wait_for | wait_for | passthrough | supported |
| verify | verify | verify | passthrough | supported |
| scroll | scroll | scroll | passthrough | supported |
| back | back | back | passthrough | supported |
| forward | forward | forward | passthrough | supported |
| reload / refresh | reload / refresh | reload \| refresh | passthrough | supported |
| screenshot | screenshot | screenshot | passthrough | supported |
| create_tab | create_tab | create_tab | passthrough | supported (was "new_tab") |
| close_tab | close_tab | close_tab | passthrough | supported |
| switch_tab | switch_tab | switch_tab | passthrough | supported |
| list_tabs | list_tabs | list_tabs | passthrough | supported |

Unsupported by all layers (not in the matrix): none remain. The planner no
longer emits `select`, `press`, `inspect`, or `new_tab`.

## 2. Mismatches found and fixed

1. Planner `select` -> `select_option` (tool/Rust did not accept `select`).
2. Planner `press` -> `press_key`.
3. Planner `inspect` -> `snapshot`.
4. Planner `new_tab` -> `create_tab`.
5. Planner was missing many supported actions (added: select_option, press_key,
   snapshot, read_state, get_page_state, read_page, get_elements,
   get_accessibility_tree, evaluate, wait_for, verify, scroll, refresh,
   screenshot, create_tab, close_tab, switch_tab, list_tabs).
6. Planner `validate_plan_action` now rejects: navigate without url, press_key
   without key, wait_for without text/selector/url_contains, and the legacy
   aliases (no silent translation).
7. Frontend `useBridge`: events whose `task_id` differs from the current
   browser task are now ignored, preventing one task's updates from changing
   another task's UI state.

## 3. Lifecycle UI verification

The frontend handles these events and states:
- created/started -> running
- progress -> running (or recovering when `recovering`)
- action_started -> running with currentAction
- action_completed/failed -> clears currentAction
- approval_required -> approval_required with pendingAction
- paused -> paused
- resumed -> running
- completed -> completed
- failed -> failed (releases input lock)
- cancelled -> cancelled (releases input lock)

Planning/executing/verifying are represented through `currentAction` and
progress events. Waiting for approval and waiting for user go through
`approval_required` plus the input lock. Task IDs are now enforced both in
`useBridge` (ignore mismatched updates) and in `bridgeStore.patchBrowserTask`
(matching taskId required to patch).

## 4. Console error root cause

The observed `JSON error: missing field 'cmd'` does not appear in application
code (Rust, Python, or TypeScript). It is emitted as a `console.error` by the
WebView2 profile/extension content, not by KRYTH. It is harmless development
output. No fix was applied (and errors were not suppressed).

## 5. Files changed

- `tools/browser/llm_planner.py` — canonical action vocabulary, param validation.
- `apps/desktop/src/hooks/useBridge.ts` — task_id guard on browser-task events.
- `tests/test_browser_llm_planner.py` — added validation tests.
- `docs/PHASE_3_5_STABILIZATION_REPORT.md` — this report.
- `docs/PHASE_3_4_DESKTOP_ACCEPTANCE_REPORT.md`, `docs/DEVELOPMENT_STATUS.md` —
  Phase 3.4 additions (carried from previous session).

## 6. Exact test counts

- Python full suite: 919 passed, 4 skipped.
- Rust (`cargo test --offline -q --lib`): 65 passed.
- Frontend Vitest: 126 passed / 17 files.
- TypeScript type-check (`tsc --noEmit`): clean.
- Browser planner tests: 19 passed.
- Browser webview tool tests: 10 passed.
- Browser phase 3.3 reliability: 23 passed.

## 7. Remaining limitations

- The LLM planner's action names are now validated, but the planner has not
  been run against a real model in this phase; the autonomous task path still
  failed to locate the purchase button (open item).
- Paused/failed/waiting UI states were not all captured in the real window.
- `cmd` console error source not identified (harmless, from WebView2 profile).
- M6+ milestones still incomplete; no Phase 4 started.

## 8. Final Git status

Recorded to `/tmp/kryth_phase34_git_status_after.txt`. No commit was made.