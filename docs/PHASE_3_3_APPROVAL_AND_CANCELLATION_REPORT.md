# Phase 3.3 — Approval UI, Cancellation, Browser Reliability

Date: 2026-12-09

## 1. What this phase had to deliver

1. Browser-task approvals shown in the existing general approval dialog.
2. Lifecycle UI for a browser task, with pause, resume and cancel.
3. Cancellation that takes effect during a real run.
4. A fix for "Action dispatched; page script bridge timed out", which was
   reported as `ok: true`.
5. A consequential-action (fake purchase) approval test on a local page.
6. Regression tests and full suites.
7. An honest report that separates mocked from live evidence.

## 2. Root cause of the false success

`apps/desktop/src-tauri/src/browser/mod.rs` dispatched an `evaluate` action and
waited for the page's acknowledgement. After the wait expired it returned
`ok: true` with the message "Action dispatched; page script bridge timed out".
Callers and the Python tool read `ok` only, so a page that never confirmed the
action looked like a success.

Fix: `BrowserActionResult` now carries `outcome` (`acknowledged`,
`acknowledged_error`, `dispatched_unconfirmed`, `not_dispatched`) and
`navigation_observed`. The timeout path returns `dispatched_unconfirmed` with
the pre/post URL, and says not to repeat the action blindly. The Python executor
treats `dispatched_unconfirmed` as a failure unless a fresh observation
(`verify_fn`) confirms the effect. `webview_tool` prints "OUTCOME UNCERTAIN"
instead of a success line.

## 3. Approval UI

- One approval system: browser prompts go through
  `KrythService._request_approval(..., browser_context=...)`.
- The `approval_request` payload gains a `browser` block: task id, action,
  origin, tab id, risk level, reason, and sensitive params redacted
  (`card`, `cvv`, passwords, tokens, cookies…).
- A companion `browser_approval_required` event carries the same
  `request_id` for lifecycle tracking.
- `ApprovalDialog` and `ApprovalBanner` show action, origin, tab, task and
  reason plus a `RiskBadge`. `critical` risk requires an explicit
  acknowledgment checkbox, hides "Trust Session", and keeps Approve disabled
  until it is checked. Both surfaces make their buttons one-shot.
- Response path stays `approval_response` → `_handle_approval_response`.

## 4. Lifecycle, pause and cancel

- Bridge commands: `cancel_browser_task`, `pause_browser_task`,
  `resume_browser_task`.
- Cancel fails any pending browser approval closed, cancels pending interaction
  requests, sets the cooperative cancel flag, saves the checkpoint, releases the
  input lock, and emits `browser_task_cancelled`.
- Pause is cooperative: it takes effect at the next action boundary, not in the
  middle of one action.
- UI: `BrowserTaskStatus` inside `BrowserPanel` (state pill, goal, host, steps,
  Pause/Resume/Cancel, dismiss on terminal states). `useBridge` handles every
  lifecycle event and hydrates from `state_snapshot`/`session_ready`.

## 5. Test evidence

| Suite | Command | Result |
| --- | --- | --- |
| Rust unit tests | `cargo test --offline -q --lib` (workdir `apps/desktop/src-tauri`) | 64 passed |
| Rust lint | `cargo clippy --offline -q --lib` | clean (1 pre-existing warning) |
| Python full | `python -m pytest -q` | 919 passed, 4 skipped |
| Python live | `KRYTH_LIVE=1 python -m pytest tests/test_browser_phase33_live.py -q` | 3 passed |
| Frontend types | `npm run type-check` | clean |
| Frontend tests | `npm test` | 126 passed / 17 files |
| Sidecar smoke | `python scripts/smoke_sidecar_browser.py` | passed |

The 4 skips are the WSL-only test plus the three live browser checks, which
need `KRYTH_LIVE=1` and Playwright Chromium.

### What "live" means here

`tests/test_browser_phase33_live.py` does not mock the browser:

- a real `KrythService` runs in-process and emits real bridge events;
- a real localhost WebSocket client plays the desktop UI and answers
  `approval_response` and `cancel_browser_task` over the wire;
- a real Chromium page (Playwright, headless) loads `kryth-local-test-site`
  over HTTP and is actually clicked.

The LLM planner is replaced by a fixed action list so the run is
deterministic. Every step after the plan — permission check, approval payload,
approval decision, dispatch, verification, checkpoint — is production code.

### Results

- Approve: one click, page moves to `confirm.html`, "Welcome, Ada!" is shown,
  one approval dialog, `browser_approval_required` emitted with the same id.
- Reject: no click, page stays on `index.html`, no result text.
- Critical `purchase`: dialog payload has `risk_level: critical` and
  `is_dangerous: true`; reject leaves "Not purchased"; approve shows
  "PURCHASE EXECUTED x1" and the repeated consequential action is skipped.
- Cancel while the dialog is open: task state `cancelled`,
  `browser_task_cancelled` emitted, no click, checkpoint JSON on disk with
  `state: cancelled`.

### What is not live

- The desktop window was not driven by GUI automation. The React approval
  dialog, banner and task strip were checked by Vitest only; no human or
  automated click happened in the real window.
- The browser was Chromium, not the Tauri WebView2 child webview. The Rust
  dispatch path is covered by Rust unit tests (including the new
  `dispatched_unconfirmed` case), not by an end-to-end WebView2 run.
- No LLM-driven browser task was run, so the planner↔webview action-vocabulary
  mismatch cannot be ruled out.

## 6. Packaged sidecar

`scripts/build_desktop_bridge.ps1` succeeded (PyPI reachable this time):
`apps/desktop/src-tauri/binaries/kryth-bridge-x86_64-pc-windows-msvc.exe`,
39,270,752 bytes, 2026-12-09 13:22, version 0.0.45, `--describe` OK.

`scripts/smoke_sidecar_browser.py` starts that binary, authenticates over its
real WebSocket, and confirms the three Phase 3.3 browser-task commands are
registered in the packaged build.

## 7. Remaining limits

1. Planner↔webview vocabulary: the LLM planner's action names are not validated
   against the internal browser tool's vocabulary.
2. Pause is cooperative and only applies at the next action boundary.
3. Input-lock release depends on the frontend/bridge event arriving.
4. The live checks do not use WebView2 or the real model.
5. Desktop milestone M6 still needs an authenticated real-sidecar GUI launch
   with streaming and reconnect evidence.
