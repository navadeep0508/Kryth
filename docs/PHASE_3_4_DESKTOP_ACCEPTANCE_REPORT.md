# Phase 3.4 — Real Desktop Acceptance

Date: 2026-12-09

## 1. What this phase had to deliver

1. Launch the actual Windows desktop app (debug Tauri build) with the new sidecar.
2. Run a real model-driven browser task against `kryth-local-test-site`.
3. Verify approval rejection, approval acceptance, and critical-risk approval in the real window.
4. Verify cancellation through the real UI and its persisted checkpoint.
5. Verify WebView2 acknowledgment reliability after the ack fix.
6. Inspect the UI (states, themes, browser task strip, layout).
7. Record a final report and Git status without committing.

## 2. Environment

- App: `apps/desktop/src-tauri/target/debug/kryth-desktop.exe` (PID 19444 after restart).
- Sidecar: `kryth-bridge-x86_64-pc-windows-msvc.exe`, version 0.0.45, rebuilt 2026-12-09 14:45.
- Vite dev server: port 1420. CDP: port 9222.
- Test site: `kryth-local-test-site` on `http://127.0.0.1:8901/`.
- Bridge events recorded to `%TEMP%/kryth_events*.jsonl` via a second WebSocket client.

## 3. WebView2 acknowledgment fix

Root cause: async `runWithDelta` replies used a stale sender captured when
`window.__krythDom` was first installed. Fix in `apps/desktop/src-tauri/src/browser/mod.rs`:
store `window.__krythSendResult = __send` per eval and reply through it from
`runWithDelta`. Pending-eval cleanup added. Rust tests: 65 passed.

## 4. Real desktop runs

### Run 1 — form fill + confirmation (session 422232fb)
- Prompt submitted via the real textarea and Send button.
- Agent filled name/email, navigated to confirmation, verified values.
- Screenshot: `kryth_01_start.png`, `kryth_02_sent.png`.

### Run 2 — denial (session 422232fb continued)
- Approval dialog appeared for a browser action; a real `Deny` click resolved it
  with tool result `User rejected the operation`.
- Screenshot: `kryth_03_denied.png`.

### Run 3 — purchase approval (session 88725125)
- Click on `button#purchase-btn` triggered an approval dialog:
  `Approval required`, `HIGH RISK`, `Critical browser action 'click'`,
  `browser click button#purchase-btn`, with `Deny`, `Trust Session`, `Approve Risk`.
- Screenshot: `kryth_04_purchase_dialog.png`.
- After approval the page showed `PURCHASE EXECUTED x1`.
- Acknowledgment: fill acknowledgments succeeded quickly; the click returned
  `dispatched_unconfirmed` because navigation unloads the page before the settle
  timer fires, then the agent re-observed and verified the value.

### Critical-risk UI (verified after backend fix)
A defect was found: critical browser actions sent `risk_level: "high"`, so the
dialog said "Critical browser action" but the badge said "HIGH RISK" and the
critical checkbox / "no Trust Session" UI never rendered. Fix: `tools/browser/webview_tool.py`
`get_confirmation` now sends `risk_level: "critical"` for critical browser actions.
After rebuilding the sidecar and relaunching, a real click on the purchase button
produced a dialog with:
- badge `CRITICAL RISK`,
- acknowledgment checkbox (unchecked, Approve disabled until checked),
- no `Trust Session` button,
- button text `Approve Critical Action`.
Screenshot: `kryth_crit_dialog.png`. After checking the box and approving, the
page showed `PURCHASE EXECUTED x1` (`kryth_crit_done.png`).

## 5. Cancellation (real UI)

- Submitted a long multi-cycle browser task, then clicked the real `Stop` button.
- Events: `command_result` `interrupt` `ok: true` `cancelled: true`;
  `agent_end` `execution_status: TASK_PARTIAL`, `interruption_type: USER_CANCELLED`,
  with a persisted `task_checkpoint` (task_id `701c39ce-...`).
- Verified: agent state `idle`, textarea enabled (input lock released), no pending
  approval, no automatic resume after 8+ seconds.
- Screenshots: `kryth_cancel_01_running.png`, `kryth_cancel_02_after.png`,
  `kryth_cancel_03_final.png`, `kryth_cancel_final.png`.

## 6. UI inspection

- Captured idle state with completed turns, browser task strip, and bridge status
  (`Bridge: Connected`, `Agent: idle`).
- Dark/light theme toggle present (`Theme: system`); not switched to avoid
  changing the user's preference.
- Remaining UI states (paused, failed, waiting) are covered by unit tests
  (`BrowserApproval.test.tsx`, `BrowserTaskStatus`); not all were captured in the
  real window.

## 7. Checks run

- Rust: `cargo test --offline -q --lib` in `apps/desktop/src-tauri`: 65 passed.
- Python: `python -m pytest tests/test_browser_webview_tool.py -q`: 10 passed.
- Sidecar rebuild: `scripts/build_desktop_bridge.ps1` succeeded (39,271,416 bytes,
  smoke test passed).
- Frontend: not re-run this phase (unchanged since Phase 3.3: 126 passed).

## 8. Defects found and fixed

1. WebView2 ack: stale sender in `runWithDelta` (fixed in Rust).
2. Risk mismatch: critical browser actions sent `risk_level: "high"` (fixed in
   `tools/browser/webview_tool.py`).
3. (Open) Planner vocabulary mismatch: `browser_autonomous_task` failed to locate
   the purchase button and fell back to the plain `browser` tool. Not fixed this
   phase.

## 9. Remaining limits

- The LLM planner's action names are still not validated against the internal
  browser tool vocabulary; the autonomous task path did not exercise the critical
  approval.
- Paused/failed/waiting UI states were not all captured in the real window.
- The `cmd` console error (`JSON error: missing field 'cmd'`) source was not
  identified; likely from the browser profile extension, not app code.
- No Phase 4 work was started.