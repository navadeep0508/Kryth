# Phase 6.4 — WebView2 Acceptance Report

Date: 2026-12-09

## 1. Harness design

A fully automated Windows UI driver for the Tauri/WebView2 desktop app is not
available in this environment. The desktop executable runs, but there is no
automated way to drive its UI, native file chooser, or browser preview here.

Manual procedure:
1. Launch `apps/desktop/src-tauri/target/debug/kryth-desktop.exe`.
2. Open the browser panel and navigate to the controlled local test site.
3. Run a KRYTH browser task with a scripted plan.
4. Observe lifecycle events and verification results in the UI.
5. Inspect downloaded files and uploaded results on the test site.

## 2. Scenarios not automated

- Download verification through real WebView2.
- Native file chooser upload.
- Form validation through real WebView2.
- Navigation recovery through real WebView2.
- Structured verification end-to-end.

Blocker: no automated WebView2 UI driver and no exposed test command channel
in the desktop build. The existing bridge is authenticated and requires a UI
session.

## 3. Test counts

- Python full suite: 962 passed, 4 skipped.
- Rust: 65 passed.
- Frontend Vitest: 126 passed / 17 files.
- TypeScript: clean.
- Chromium live: 3 passed.
- WebView2 desktop: 0 (not run).

## 4. Blunt assessment

What works:
- Python helpers and executor integration compile and pass unit tests.
- Multi-tab actions use the real Rust path.
- Chromium live tests pass.

What does not work or is unverified:
- Rust does not emit native download events.
- Native file chooser is not wired.
- WebView2 desktop acceptance is not automated.
- Download/upload helpers are partially connected.

Phase 6 cannot honestly be called fully production-integrated on WebView2.
It remains partially integrated and unverified on the real desktop runtime.