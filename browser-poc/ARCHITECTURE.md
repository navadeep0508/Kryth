# KRYTH Browser Architecture — Phase A: Proof of Concept

## Objective
Build a real, native Chromium browser inside KRYTH's right panel using WebView2, with CDP-based automation that Patchright can attach to.

## Architecture Decision

### Chosen Approach: Rust WebView2 + CDP + Patchright

| Component | Technology | Responsibility |
|-----------|-----------|----------------|
| Visible browser surface | WebView2 (via `webview2-com` Rust crate) | Native Chromium rendering in right panel |
| Automation protocol | Chrome DevTools Protocol (CDP) | Inspection, DOM access, click/type/scroll |
| Automation engine | Patchright (Python) | Connects to CDP, executes agent actions |
| Communication | Tauri IPC commands + CDP WebSocket | Frontend ↔ Rust ↔ Patchright |
| Tab registry | Rust `BrowserManager` | Single authoritative tab/page registry |

### Why Not Alternatives

| Alternative | Rejected Because |
|-------------|-----------------|
| Screenshot-based (current) | Prohibited — not native rendering, poor performance |
| Iframe-only | No CDP access, no automation attachment |
| Separate Chromium process | Violates "one browser" rule |
| Electron-style separate window | Not integrated in right panel |
| Playwright launching its own Chromium | Duplicate instance, not shared with UI |

### Key Challenge: HWND Embedding
Tauri's main window already uses WebView2. Embedding a second WebView2 as a child HWND inside the React panel requires:
1. Creating WebView2 via `webview2-com`
2. Positioning the WebView2 HWND to match the React container
3. Handling resize, focus, z-order

For Phase A PoC, we'll first verify CDP attachment works, then tackle HWND embedding.

## Files to Create/Modify

### Rust (src-tauri)
1. `Cargo.toml` — Add `webview2-com`, `webview2-com-macros`
2. `src/browser/mod.rs` — WebView2 manager, tab registry, CDP client
3. `src/browser/service.rs` — Browser lifecycle, navigation
4. `src/browser/cdp.rs` — CDP WebSocket client
5. `src/lib.rs` — Register browser commands, add browser state

### Frontend (apps/desktop/src)
1. `kryth/KrythManagedBrowser.tsx` — Replace screenshot with native browser
2. `services/krythClient.ts` — Add browser IPC commands
3. `services/krythStore.ts` — Add browser state

### Python
1. `tools/browser/patchright_engine/` — CDP connector (attach to existing WebView2)

## PoC Acceptance Criteria
1. WebView2 renders a real webpage (example.com)
2. JavaScript executes in the WebView2
3. Navigation works (URL changes, page loads)
4. WebView2 exposes CDP WebSocket endpoint
5. Patchright attaches to CDP and controls the page
6. Patchright click → visible page updates
7. Manual interaction reflected in agent observations