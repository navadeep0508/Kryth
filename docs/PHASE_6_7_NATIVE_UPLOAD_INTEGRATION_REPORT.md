# Phase 6.7 — Native Upload Integration Report

Date: 2026-12-09

## 1. API investigation

- Tauri 2.12 exposes `Webview::controller()` (ICoreWebView2Controller) on
  Windows.
- CDP methods are available only through unsafe COM calls
  (`CallDevToolsProtocolMethod`) with async callbacks.
- No safe, supported high-level API for assigning files to
  `<input type="file">` was found in the installed Tauri/wry versions.

Chosen approach: not implemented. The native file picker command exists, but
file assignment to the HTML input is not wired.

## 2. Implemented

- `browser_pick_file` Tauri command (native dialog).
- Python path validation and size limits.
- Executor lifecycle events for upload.

## 3. Not implemented

- Real file assignment to HTML file input.
- Server-side verification of uploaded content.

## 4. Tests

- Rust: 65 passed.
- Python: 962 passed, 4 skipped.
- Frontend: 126 passed / 17 files.
- TypeScript: clean.
- Chromium live: 3 passed.
- WebView2: not run.

## 5. Manual acceptance procedure

1. Launch the desktop app.
2. Open browser and navigate to a local upload test page.
3. Run a browser task that triggers file selection.
4. Select a file via the native dialog.
5. Verify the page shows the selected filename.
6. Submit and verify server-received content.

## 6. Blunt assessment

- Implemented: native dialog command, validation helpers, lifecycle events.
- Verified: unit/helper tests only.
- Blocked: CDP-based file assignment and WebView2 acceptance.

Upload is not fully production-integrated.