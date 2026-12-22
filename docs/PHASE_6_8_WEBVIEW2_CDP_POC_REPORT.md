# Phase 6.8 — WebView2 CDP Proof of Concept

Date: 2026-12-09

## 1. Status

Blocked. No proof of concept was built or executed.

## 2. Reason

Implementing unsafe COM callbacks for `CallDevToolsProtocolMethod` and driving a
real WebView2 window requires a GUI runtime and significant unsafe Rust code.
This environment cannot automate the WebView2 UI, and the COM callback lifetime
handling was not implemented.

## 3. Known APIs

- `Webview::controller()` → `ICoreWebView2Controller`.
- `ICoreWebView2::CallDevToolsProtocolMethod(method, params, handler)` via
  `webview2-com-sys` 0.39.1.
- Required CDP: `DOM.getDocument`, `DOM.querySelector`,
  `DOM.setFileInputFiles`.

## 4. Verdict

Blocked. No real WebView2 execution was performed. No success claim is made.