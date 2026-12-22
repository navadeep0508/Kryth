# Phase 5 — Authentication and Human Handoff

Date: 2026-12-09

## 1. Scope

Phase 5 adds conservative authentication-state detection, typed human handoff
through the existing `BrowserInteractionRegistry`, checkpoint-preserving pause
and resume, and frontend interaction states. No browser backend was rewritten
and no second interaction registry or permission manager was created.

## 2. Architecture

### Detection

New module `tools/browser/authentication.py`:

- `AuthState` enum: `unknown`, `authenticated`, `unauthenticated`,
  `login_required`, `logged_out`, `oauth_authorization`, `otp_required`,
  `mfa_required`, `captcha_required`, `session_expired`, `auth_failed`,
  `auth_complete`.
- `AuthenticationAssessment` dataclass with `state`, `requires_human`,
  `interaction_type`, `confidence`, `reason`, `details`.
- `detect_authentication(observation)` (aliases: `detect_auth_state`,
  `detect_authentication_state`, `classify_authentication`) classifies a
  structured observation using URL, title, headings, visible text, and element
  metadata.
- Conservative heuristics: CAPTCHA requires strong keywords or a captcha URL;
  OTP requires code/passcode phrasing; OAuth requires authorization wording or
  an oauth/authorize URL; login requires a password field plus login wording;
  session expiry and auth failure require explicit phrases.
- `redact_sensitive` / `scrub_secrets` recursively remove secret-like keys.

### Handoff lifecycle

`BrowserAutonomousExecutor.run_task` now calls `detect_authentication` after every
observation. When `requires_human` is true it calls
`_handle_authentication_handoff`, which:

1. Transitions the task to the matching state (`authentication_required`,
   `otp_required`, or `captcha_required`).
2. Creates a typed `BrowserInteractionRequest` (MANUAL_BROWSER_INTERACTION,
   OTP, MFA, GOOGLE_AUTHORIZATION, CAPTCHA, or CLARIFICATION).
3. Pauses automation and releases the browser input lock.
4. Awaits the user completion response (with expiry/cancellation handling).
5. Re-observes the page and verifies the new authentication state.
6. Resumes from the checkpoint on success, or marks the task failed on failed
   verification. Cancellation remains terminal.

The executor remains the owner of all task transitions and resumption. The LLM
does not mark authentication complete.

### Task state

`BrowserTask` already carried `authentication_state` and the required states
(`authentication_required`, `otp_required`, `captcha_required`). These are
preserved and now populated by detection. Checkpoint serialization already
scrubs secret-like keys; no changes were needed.

### Frontend

- `BrowserTaskLifecycleState` now includes `authentication_required`,
  `otp_required`, and `captcha_required`.
- `BrowserTaskStatus` labels and tones cover the new states.
- `useBridge` handles `browser_user_interaction_required` and maps the request
  type to the corresponding browser-task state.

## 3. Security and privacy

- Passwords, OTP codes, tokens, cookies, and other secret-like keys are scrubbed
  from checkpoints and redacted in helper payloads.
- Interaction responses carry user values but are not logged or persisted.
- OAuth permissions are never approved by the agent; the user reviews them.
- CAPTCHA and MFA are never bypassed or solved automatically.
- Permission-manager enforcement and approval requirements are unchanged.
- Cancellation fails closed and prevents subsequent automatic execution.
- Expired or mismatched interaction responses do not resume the task.

## 4. Resume and duplicate-action safety

- Completed consequential actions remain recorded in `executed_action_keys` and
  are skipped on resume.
- A fresh observation is collected before resuming after handoff.
- Stale element references are discarded because a new observation produces new
  refs; old refs are absent and rejected by `validate_plan_action`.
- Failed verification marks the task failed and does not mark auth complete.
- Rejected authorization does not trigger automatic retries (cancellation path).

## 5. Files changed

- `tools/browser/authentication.py` (new)
- `tools/browser/autonomous_executor.py` (detection + handoff integration)
- `apps/desktop/src/types/bridge.ts` (new lifecycle states)
- `apps/desktop/src/components/BrowserTaskStatus.tsx` (labels/tones)
- `apps/desktop/src/hooks/useBridge.ts` (interaction-required handling)
- `docs/PHASE_5_AUTHENTICATION_AND_HUMAN_HANDOFF_REPORT.md` (new)
- `docs/DEVELOPMENT_STATUS.md` (updated)

## 6. Test results

- Python full suite: 933 passed, 4 skipped.
- Rust (`cargo test --offline -q --lib`): 65 passed.
- Frontend Vitest: 126 passed / 17 files.
- TypeScript (`tsc -b`): clean (0 errors).
- Chromium live (`KRYTH_LIVE=1`): 3 passed.

## 7. WebView2 validation status

Not run. No `kryth-desktop.exe` process was driven in this session. Desktop
validation remains open and is not claimed.

## 8. Remaining limitations

- Screenshot-based perception is still not wired (carried from Phase 4).
- OAuth application name is not extracted from the page; only generic
  authorization wording is detected.
- Auth completion detection is heuristic and conservative.
- Real WebView2 smoke tests for the new handoff flow were not run.
- Interaction UI is minimal and reuses the existing status strip.

## 9. Final Git status

No commit was made. The working tree remains dirty with prior changes plus the
Phase 5 edits listed above.