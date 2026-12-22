# WebView2 File Upload Feasibility

Date: 2026-12-09

## 1. Verified APIs

- Tauri 2.12.7 exposes `Webview::controller()` returning
  `ICoreWebView2Controller` on Windows.
- `ICoreWebView2` exposes `CallDevToolsProtocolMethod(methodname, parametersasjson, handler)` via
  `webview2-com-sys` 0.39.1.
- The method is `unsafe` and requires an
  `ICoreWebView2CallDevToolsProtocolMethodCompletedHandler` callback.
- CDP method needed: `DOM.setFileInputFiles` with `files` array and a node id.
- Node discovery requires `DOM.getDocument` and `DOM.querySelector`.

## 2. Minimal proof of concept

Not executed. A standalone experiment would need:
- A Tauri window with WebView2.
- A spawned thread or async callback handling the COM completion.
- CDP calls to get document root, query the file input, then set files.
- Reading back the filename via `Runtime.evaluate` or JS.

## 3. Findings

- The API exists but is unsafe COM with manual callback lifetime.
- Threading and COM apartment requirements must be handled carefully.
- No safe wrapper is provided by Tauri/wry.
- Implementing this correctly is feasible but carries high risk and
  requires substantial unsafe Rust code.

## 4. Security assessment

- CDP file assignment does not expose filesystem access to page JS.
- Paths must be validated in Rust/Python before assignment.
- User authorization and task/tab identity must be enforced outside CDP.

## 5. Decision

Feasible with constraints. The API exists, but implementation requires
unsafe COM code and careful lifetime management. Not implemented in this
phase.

## 6. Limitations

- No proof of concept was built or run.
- No WebView2 acceptance evidence.
- Upload integration remains incomplete.